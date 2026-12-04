import io
import shutil
import tempfile

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.companies.models import Company, MediaAsset, Membership
from apps.content.models import ContentPlan, Post

MEDIA = tempfile.mkdtemp()
def _png():
    buf = io.BytesIO()
    Image.new('RGB', (4, 4), '#6d5ef8').save(buf, 'PNG')
    return buf.getvalue()


PNG = _png()


@override_settings(MEDIA_ROOT=MEDIA)
class DeletionTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.company = Company.objects.create(name='إنجاز', industry='برمجيات', country='السودان', description='و')
        self.owner = User.objects.create_user(username='o@x.test', email='o@x.test', password='Strong-pass-123')
        self.editor = User.objects.create_user(username='e@x.test', email='e@x.test', password='Strong-pass-123')
        Membership.objects.create(company=self.company, user=self.owner, role=Membership.Role.OWNER)
        Membership.objects.create(company=self.company, user=self.editor, role=Membership.Role.EDITOR)
        plan = ContentPlan.objects.create(company=self.company, month='2026-10-01', platforms=['facebook'])
        self.post = Post.objects.create(company=self.company, plan=plan, title='م', platforms=['facebook'])
        self.post.image.save('p.png', ContentFile(PNG))
        self.asset = MediaAsset.objects.create(company=self.company, file=SimpleUploadedFile('a.png', PNG, 'image/png'))
        self.files = [self.post.image, self.asset.file]

    def assertFilesGone(self):
        for f in self.files:
            self.assertFalse(f.storage.exists(f.name), f.name)

    def test_owner_deletes_company_with_everything(self):
        self.client.force_login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse('companies:delete'), {'confirm_name': 'إنجاز'})
        self.assertRedirects(r, reverse('core:dashboard'), fetch_redirect_response=False)
        self.assertFalse(Company.objects.exists())
        self.assertFalse(Post.objects.exists())
        self.assertFalse(ContentPlan.objects.exists())
        self.assertFilesGone()

    def test_company_delete_needs_exact_name_and_owner(self):
        self.client.force_login(self.owner)
        self.client.post(reverse('companies:delete'), {'confirm_name': 'اسم خطأ'})
        self.client.force_login(self.editor)
        self.assertEqual(self.client.post(reverse('companies:delete'), {'confirm_name': 'إنجاز'}).status_code, 403)
        self.assertTrue(Company.objects.exists())

    def test_editor_leaves_owner_cannot(self):
        self.client.force_login(self.editor)
        self.client.post(reverse('companies:leave'))
        self.assertFalse(Membership.objects.filter(user=self.editor).exists())
        self.client.force_login(self.owner)
        self.client.post(reverse('companies:leave'))
        self.assertTrue(Membership.objects.filter(user=self.owner).exists())

    def test_bulk_delete_posts(self):
        other = Post.objects.create(company=Company.objects.create(name='غير', industry='x', country='y', description='z'),
                                    title='لا', platforms=['facebook'])
        self.client.force_login(self.editor)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse('api:posts_bulk_delete'), {'ids': [self.post.pk, other.pk]}, content_type='application/json')
        self.assertEqual(r.json()['deleted'], 1)
        self.assertTrue(Post.objects.filter(pk=other.pk).exists())
        self.assertFalse(self.post.image.storage.exists(self.post.image.name))

    def test_account_delete_requires_password_and_removes_owned_companies(self):
        self.client.force_login(self.owner)
        self.client.post(reverse('accounts:delete'), {'password': 'wrong'})
        self.assertTrue(User.objects.filter(pk=self.owner.pk).exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('accounts:delete'), {'password': 'Strong-pass-123'})
        self.assertFalse(User.objects.filter(pk=self.owner.pk).exists())
        self.assertFalse(Company.objects.exists())
        self.assertTrue(User.objects.filter(pk=self.editor.pk).exists())
        self.assertFilesGone()


class DashboardMonthTests(TestCase):
    """The stat cards follow the plan being worked on, even when it is next month's."""

    def setUp(self):
        import datetime
        from unittest import mock
        from django.utils import timezone

        self.company = Company.objects.create(name='إنجاز', industry='برمجيات', country='قطر', description='و',
                                              timezone='Asia/Qatar')
        self.owner = User.objects.create_user(username='o@d.test', email='o@d.test', password='Strong-pass-123')
        Membership.objects.create(company=self.company, user=self.owner, role=Membership.Role.OWNER)
        self.client.force_login(self.owner)
        # Pretend today is 30 September; the team already planned October.
        now = datetime.datetime(2026, 9, 30, 20, 0, tzinfo=self.company.tzinfo)
        patcher = mock.patch.object(timezone, 'now', return_value=now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.datetime, self.now = datetime, now

    def plan(self, month):
        plan = ContentPlan.objects.create(company=self.company, month=month, platforms=['facebook'], status='ready')
        for day in (3, 9):
            Post.objects.create(company=self.company, plan=plan, title='م', platforms=['facebook'], status='review',
                                scheduled_at=self.datetime.datetime(month.year, month.month, day, 19, tzinfo=self.company.tzinfo))
        return plan

    def test_counts_next_months_plan_when_this_month_has_none(self):
        self.plan(self.datetime.date(2026, 10, 1))
        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.context['counts']['total'], 2)
        self.assertContains(response, 'منشورات أكتوبر<')
        self.assertIsNone(response.context['plan_reminder'])

    def test_reminds_late_in_month_when_next_month_is_unplanned(self):
        self.plan(self.datetime.date(2026, 9, 1))
        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.context['plan_reminder'], 'أكتوبر 2026')
        self.assertContains(response, 'لم تُعدّ خطة')


class DeleteUserTests(TestCase):
    """Deleting a user (from the Django admin or anywhere) deletes the companies they own, with everything in them."""

    def setUp(self):
        self.owner = User.objects.create_user(username='o@del.test', email='o@del.test', password='Strong-pass-123')
        self.member = User.objects.create_user(username='m@del.test', email='m@del.test', password='Strong-pass-123')
        self.mine = Company.objects.create(name='شركتي', industry='ت', country='قطر', description='و')
        self.theirs = Company.objects.create(name='شركة أخرى', industry='ت', country='قطر', description='و')
        Membership.objects.create(company=self.mine, user=self.owner, role=Membership.Role.OWNER)
        Membership.objects.create(company=self.mine, user=self.member, role=Membership.Role.EDITOR)
        Membership.objects.create(company=self.theirs, user=self.owner, role=Membership.Role.EDITOR)
        plan = ContentPlan.objects.create(company=self.mine, month='2026-10-01', platforms=['facebook'])
        Post.objects.create(company=self.mine, plan=plan, title='م', platforms=['facebook'])

    def test_owned_companies_go_with_the_user(self):
        self.owner.delete()
        self.assertFalse(Company.objects.filter(pk=self.mine.pk).exists())
        self.assertFalse(Post.objects.exists())
        self.assertTrue(Company.objects.filter(pk=self.theirs.pk).exists())  # only a member there
        self.assertTrue(User.objects.filter(pk=self.member.pk).exists())

    def test_django_admin_delete_lists_and_removes_the_companies(self):
        admin = User.objects.create_superuser(username='root@del.test', email='root@del.test', password='Strong-pass-123')
        self.client.force_login(admin)
        url = reverse('admin:accounts_user_delete', args=[self.owner.pk])
        self.assertContains(self.client.get(url), 'شركتي')
        self.client.post(url, {'post': 'yes'})
        self.assertFalse(User.objects.filter(pk=self.owner.pk).exists())
        self.assertFalse(Company.objects.filter(pk=self.mine.pk).exists())


class MoneyFormatTests(TestCase):
    def test_amounts(self):
        from apps.core.templatetags.wakeel import money
        self.assertEqual(money(1234.5), '1,234.50')
        self.assertEqual(money(1000), '1,000.00')
        self.assertEqual(money(0), '0.00')
        self.assertEqual(money(0.1746), '0.17')
        self.assertEqual(money(0.0022), '0.0022')  # a fraction of a cent isn't shown as zero
        self.assertEqual(money(0.022, 4), '0.022')


class StylesheetTests(TestCase):
    def test_braces_balance(self):
        """A stray brace makes browsers drop the rule after it, silently."""
        from django.conf import settings
        depth = 0
        for line_no, line in enumerate((settings.BASE_DIR / 'static/css/app.css').read_text().splitlines(), 1):
            depth += line.count('{') - line.count('}')
            self.assertGreaterEqual(depth, 0, f'stray "}}" at app.css line {line_no}')
        self.assertEqual(depth, 0, 'unclosed "{" in app.css')


class LegalPagesTests(TestCase):
    def test_public_in_both_languages(self):
        for name, ar, en in (('core:terms', 'شروط الاستخدام', 'Terms of use'), ('core:privacy', 'سياسة الخصوصية', 'Privacy policy')):
            page = self.client.get(reverse(name))
            self.assertContains(page, ar)
            self.assertContains(page, 'mailto:')
            self.client.post(reverse('core:set_language'), {'language': 'en'})
            self.assertContains(self.client.get(reverse(name)), en)
            self.client.post(reverse('core:set_language'), {'language': 'ar'})

    def test_linked_from_landing_and_sign_in(self):
        for url in (reverse('core:home'), reverse('accounts:login')):
            page = self.client.get(url)
            self.assertContains(page, reverse('core:terms'))
            self.assertContains(page, reverse('core:privacy'))


@override_settings(SUPPORT_EMAIL='help@wakeel.example', LEGAL_ENTITY='', LEGAL_ENTITY_AR='')
class LegalPagesTests(TestCase):
    def test_public_in_both_languages(self):
        for name, ar, en in (('core:terms', 'شروط الاستخدام', 'Terms of use'), ('core:privacy', 'سياسة الخصوصية', 'Privacy policy')):
            page = self.client.get(reverse(name))
            self.assertContains(page, ar)
            self.assertContains(page, 'mailto:help@wakeel.example')
            self.client.post(reverse('core:set_language'), {'language': 'en'})
            self.assertContains(self.client.get(reverse(name)), en)
            self.client.post(reverse('core:set_language'), {'language': 'ar'})

    def test_the_provider_is_the_default_operator_unless_the_owner_sets_another(self):
        page = self.client.get(reverse('core:privacy'))
        self.assertContains(page, 'طوّرتها وتشغّلها بنان لتقنية المعلومات ذ.م.م')
        self.assertNotContains(page, 'جوفيا')
        with self.settings(LEGAL_ENTITY='Example Co', LEGAL_ENTITY_AR='شركة المثال'):
            self.assertContains(self.client.get(reverse('core:privacy')), 'وتشغّلها شركة المثال')
            self.client.post(reverse('core:set_language'), {'language': 'en'})
            self.assertContains(self.client.get(reverse('core:privacy')), 'operated by Example Co')

    def test_linked_from_landing_and_sign_in(self):
        for url in (reverse('core:home'), reverse('accounts:login')):
            page = self.client.get(url)
            self.assertContains(page, reverse('core:terms'))
            self.assertContains(page, reverse('core:privacy'))


class AboutPageTests(TestCase):
    def test_public_bilingual_and_linked(self):
        with self.settings(LEGAL_ENTITY='Enjaz Information Technology', LEGAL_ENTITY_AR='إنجاز لتقنية المعلومات'):
            page = self.client.get(reverse('core:about'))
            self.assertContains(page, 'ماذا يفعل وكيل؟')
            self.assertContains(page, 'من تطوير بنان لتقنية المعلومات ذ.م.م وتشغيل إنجاز لتقنية المعلومات')
            self.client.post(reverse('core:set_language'), {'language': 'en'})
            self.assertContains(self.client.get(reverse('core:about')), 'developed by Banan for Information Technology W.L.L. and operated by Enjaz Information Technology')
        self.assertContains(self.client.get(reverse('core:privacy')), reverse('core:about'))


class ErrorPagesTests(TestCase):
    """Khattab Test KT-07: 404, 403, 400, 500 and a failed CSRF check show Wakeel's own page in the visitor's language, never
    Django's English page or a technical detail."""

    def test_each_error_page_is_ours(self):
        from django.test import Client
        from django.test.utils import override_settings
        from django.template.loader import render_to_string
        with override_settings(DEBUG=False):
            response = self.client.get('/no-such-page/')
            self.assertEqual(response.status_code, 404)
            self.assertContains(response, 'الصفحة غير موجودة', status_code=404)
            self.assertNotContains(response, 'Not Found', status_code=404)
            self.client.cookies['wakeel_lang'] = 'en'
            response = self.client.get('/no-such-page/')
            self.assertNotContains(response, 'الصفحة غير موجودة', status_code=404)
            csrf = Client(enforce_csrf_checks=True).post('/accounts/login/', {'username': 'x', 'password': 'y'})
            self.assertEqual(csrf.status_code, 403)
            self.assertContains(csrf, 'انتهت صلاحية الصفحة', status_code=403)
            self.assertNotContains(csrf, 'CSRF', status_code=403)
        for name in ('400.html', '403.html', '500.html'):
            page = render_to_string(name)
            self.assertIn('وكيل', page)
            self.assertNotIn('Traceback', page)


class SafeNextTests(TestCase):
    """Khattab Test KT-09: after an action, `next` may only lead to a page of this site."""

    def test_next_never_leaves_the_site(self):
        from apps.content.tests import make_company, make_user
        company = make_company('A')
        self.client.force_login(make_user('o@example.com', company))
        for url in (reverse('notifications:read_all'), reverse('companies:switch', args=[company.pk])):
            for bad in ('https://evil.example/x', '//evil.example/x', 'javascript:alert(1)'):
                response = self.client.post(url, {'next': bad})
                self.assertEqual(response.status_code, 302)
                self.assertFalse(response['Location'].startswith(('http', '//', 'javascript')), (url, bad, response['Location']))
            self.assertEqual(self.client.post(url, {'next': '/app/tasks/'})['Location'], '/app/tasks/')


class ReaderLanguageTests(TestCase):
    """Khattab Test KT-25: a failure reason saved in Arabic reads in English for an English reader."""

    def test_saved_message_follows_the_reader(self):
        from django.utils import translation
        from apps.core.templatetags.wakeel import in_reader_language
        source = 'The service had a problem. You were not charged; please try again.'
        with translation.override('ar'):
            arabic = translation.gettext(source)
        self.assertNotEqual(arabic, source)
        with translation.override('en'):
            self.assertEqual(in_reader_language(arabic), source)
        with translation.override('ar'):
            self.assertEqual(in_reader_language(arabic), arabic)
            self.assertEqual(in_reader_language('نص لا يعرفه الفهرس'), 'نص لا يعرفه الفهرس')


class SecurityHeadersTests(TestCase):
    """Khattab Test KT-17: every page carries a Content-Security-Policy, and the admin can live at a secret address."""

    def test_pages_have_a_csp_and_files_keep_their_own(self):
        response = self.client.get(reverse('accounts:login'))
        csp = response['Content-Security-Policy']
        self.assertIn("object-src 'self'", csp)
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertIn('https://cdn.jsdelivr.net', csp)
        self.assertIn('https://static.cloudflareinsights.com', csp)        # Cloudflare's analytics beacon (found live, 2026-12-04)

    def test_the_admin_address_comes_from_settings(self):
        from django.conf import settings
        from django.urls import reverse as rev
        self.assertEqual(rev('admin:index'), '/' + settings.ADMIN_URL)
