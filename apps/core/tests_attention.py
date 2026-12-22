"""The dashboard's "waiting for you" panel: both halves of the product in one list, shaped by role, isolated by company."""
import datetime

from django.conf import settings
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.companies.models import Membership
from apps.content.models import Post
from apps.content.tests import make_company, make_user
from apps.documents.models import Document
from apps.library.models import Record
from apps.library.tests import PDF
from apps.tasks.models import Task


class Waiting(TestCase):
    def setUp(self):
        self.company, self.other = make_company('Alpha'), make_company('Beta')
        self.owner = make_user('o@example.com', self.company)
        self.editor = make_user('e@example.com', self.company, Membership.Role.EDITOR)
        self.viewer = make_user('v@example.com', self.company, Membership.Role.VIEWER)
        self.client_user = make_user('c@example.com', self.company, Membership.Role.CLIENT)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'en'
        self.client.force_login(self.owner)

    def groups(self, user=None):
        if user:
            self.client.force_login(user)
        return {g['icon']: {i['url']: i['count'] for i in g['items']} for g in self.client.get(reverse('core:dashboard')).context['waiting']}

    def post(self, company, status, late=False):
        when = timezone.now() + datetime.timedelta(days=-2 if late else 2)
        return Post.objects.create(company=company, title='p', platforms=['facebook'], status=status, scheduled_at=when)

    def document(self, company, status):
        return Document.all_companies.create(company=company, title='d', category='letters', status=status)

    def record(self, company, days):
        r = Record(company=company, title='r', category='company', content_type='application/pdf',
                   expiry_date=timezone.localdate() + datetime.timedelta(days=days))
        r.file.save('r.pdf', ContentFile(PDF), save=False)
        r.save()

    def test_nothing_waiting_says_so(self):
        page = self.client.get(reverse('core:dashboard'))
        self.assertEqual(page.context['waiting'], [])
        self.assertContains(page, 'Nothing is waiting for you')

    def test_both_halves_appear_together(self):
        self.post(self.company, Post.Status.REVIEW)
        self.document(self.company, Document.PENDING)
        self.record(self.company, 5)
        Task.all_companies.create(company=self.company, title='t', assignee=self.owner, due_date=timezone.localdate() - datetime.timedelta(days=1))
        groups = self.groups()
        self.assertEqual(set(groups), {'bi-stars', 'bi-layers', 'bi-people'})
        self.assertEqual(groups['bi-layers'][reverse('documents:issued') + '?status=pending'], 1)
        self.assertEqual(groups['bi-layers'][reverse('library:list') + '?status=soon'], 1)
        self.assertEqual(groups['bi-people'][reverse('tasks:list') + '?show=mine'], 1)
        self.assertContains(self.client.get(reverse('core:dashboard')), 'Documents waiting for your approval')

    def test_late_posts_link_to_the_overdue_list(self):
        self.post(self.company, Post.Status.APPROVED, late=True)
        self.assertEqual(self.groups()['bi-stars'], {reverse('content:post_list') + '?overdue=1': 1})

    def test_only_the_owner_or_an_admin_is_asked_to_approve(self):
        self.document(self.company, Document.PENDING)
        self.assertIn('bi-layers', self.groups(self.owner))
        for user in (self.editor, self.viewer, self.client_user):
            self.assertNotIn('bi-layers', self.groups(user))

    def test_a_viewer_sees_no_review_work_and_a_client_no_internal_work(self):
        self.post(self.company, Post.Status.REVIEW)
        self.record(self.company, 3)
        Task.all_companies.create(company=self.company, title='t', assignee=self.client_user)
        self.assertEqual(self.groups(self.viewer).get('bi-stars'), None)
        self.assertEqual(self.groups(self.client_user), {})

    def test_my_tasks_only_and_done_ones_do_not_count(self):
        Task.all_companies.create(company=self.company, title='mine', assignee=self.editor)
        Task.all_companies.create(company=self.company, title='done', assignee=self.editor, status=Task.DONE)
        Task.all_companies.create(company=self.company, title='theirs', assignee=self.owner)
        self.assertEqual(self.groups(self.editor)['bi-people'], {reverse('tasks:list') + '?show=mine': 1})

    def test_another_companys_work_never_counts(self):
        self.post(self.other, Post.Status.REVIEW)
        self.document(self.other, Document.PENDING)
        self.record(self.other, 1)
        Task.all_companies.create(company=self.other, title='t', assignee=self.owner)
        self.assertEqual(self.groups(), {})

    def test_the_arabic_page_shows_the_panel_too(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'ar'
        self.post(self.company, Post.Status.REVIEW)
        self.post(self.company, Post.Status.APPROVED)
        self.document(self.company, Document.PENDING)
        page = self.client.get(reverse('core:dashboard'))
        self.assertContains(page, 'ينتظرك')
        self.assertContains(page, 'المستندات والملفات')                  # the group titles are translated too
        self.assertNotContains(page, 'Documents and files')


class StartButtons(TestCase):
    """Comprehensive Test 2026-12-22 (R2-1): the viewer and client dashboards offered «منشور جديد» and «خطة محتوى جديدة»,
    which only answer 403 for them. Every button on the dashboard must be one the role may press."""

    def setUp(self):
        self.company = make_company('Alpha')
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'en'

    def page(self, role):
        self.client.force_login(make_user(f'{role}@example.com', self.company, role))
        return self.client.get(reverse('core:dashboard'))

    def test_readers_get_no_create_buttons(self):
        for role in (Membership.Role.VIEWER, Membership.Role.CLIENT):
            with self.subTest(role=role):
                page = self.page(role)
                self.assertEqual(page.status_code, 200)
                self.assertNotContains(page, reverse('content:post_create'))
                self.assertNotContains(page, reverse('content:plan_create'))

    def test_readers_get_no_empty_start_card_and_no_call_to_plan(self):
        # The re-test on fb498bf: the «Start here» card stayed on the page with nothing in it, and «No content plan for this
        # month yet» still invited a reader to prepare one.
        for role in (Membership.Role.VIEWER, Membership.Role.CLIENT):
            with self.subTest(role=role):
                page = self.page(role)
                self.assertNotContains(page, 'id="quickTitle"')
                self.assertNotContains(page, 'wk-hero')

    def test_every_link_on_the_dashboard_opens_for_the_role_that_sees_it(self):
        # The re-test on 2eb58bd (KT-16): «تعديل» on the brand identity card sent editors, viewers and clients to a page
        # that answers 403. A link the role may not follow is not shown, whatever card it sits on.
        import re
        exits = ('/accounts/logout/', '/accounts/exit-impersonation/', '/accounts/delete/', '/company/delete/', '/company/leave/')
        from apps.content.models import ContentPlan
        today = timezone.localdate()
        ContentPlan.objects.create(company=self.company, month=today.replace(day=1), platforms=['facebook'])
        type(self.company).objects.filter(pk=self.company.pk).update(primary_color='#123456')   # an identity card that links to the company details
        Post.objects.create(company=self.company, title='p', platforms=['facebook'], status=Post.Status.REVIEW,
                            scheduled_at=timezone.now() + datetime.timedelta(hours=2))   # an upcoming post card and its link
        for role in Membership.Role.values:
            with self.subTest(role=role):
                self.client.logout()
                page = self.page(role)
                self.assertEqual(page.status_code, 200)
                def links(html):
                    return {h.replace('&amp;', '&').split('#')[0] for h in re.findall(r'href="(/[^"]*)"', html)
                            if not h.startswith(('/static/', '/media/')) and not h.startswith(exits)}
                # the dashboard, and every page it links to (two levels: the menu reaches every section)
                shown = {h: '/app/' for h in links(page.content.decode())}
                self.assertTrue(shown)
                for first in sorted(shown):
                    r = self.client.get(first)
                    if r.status_code == 200 and 'text/html' in r.get('Content-Type', ''):
                        for h in links(r.content.decode()):
                            shown.setdefault(h, first)
                refused = sorted(f'{h} (on {where})' for h, where in shown.items() if self.client.get(h).status_code == 403)
                self.assertEqual(refused, [], f'{role} sees links that answer 403')

    def test_editors_keep_them(self):
        for role in (Membership.Role.OWNER, Membership.Role.EDITOR):
            with self.subTest(role=role):
                page = self.page(role)
                self.assertContains(page, reverse('content:post_create'))
                self.assertContains(page, reverse('content:plan_create'))
                self.assertContains(page, 'id="quickTitle"')


class PriceOnLightButtons(TestCase):
    """KT-17 (2026-12-22): the price on «اقرأه لي» was a white badge on a light button, so it could not be read before paying.
    A white badge belongs only on a dark button."""

    def test_no_white_badge_inside_a_light_button(self):
        import re
        bad = []
        for path in settings.BASE_DIR.joinpath('templates').rglob('*.html'):
            for element in re.findall(r'<(?:button|a)\b.*?</(?:button|a)>', path.read_text(encoding='utf-8'), re.S):
                if re.search(r'\bbtn-(soft|light|outline-\w+)\b', element) and re.search(r'badge[^"]*\bbg-white\b', element):
                    bad.append(str(path.relative_to(settings.BASE_DIR)))
        self.assertEqual(bad, [])


class PriceSeparator(TestCase):
    """KT-18 (2026-12-22): «·» inside the left-to-right price span showed after the price in Arabic. It belongs before it."""

    def test_separator_is_outside_the_price_span(self):
        import re
        bad = [str(p.relative_to(settings.BASE_DIR)) for p in settings.BASE_DIR.joinpath('templates').rglob('*.html')
               if re.search(r'<span dir="ltr"[^>]*>\s*·', p.read_text(encoding='utf-8'))]
        self.assertEqual(bad, [])


class AutoDirectionFields(TestCase):
    """2026-12-22 (owner's photos): an empty dir="auto" field is left-to-right to the browser, so Arabic hints sat at the far
    left. Every page shell that carries such fields loads js/fields.js (qa/probe_fields.py measures the result)."""

    def test_page_shells_load_the_script(self):
        for shell in ('base.html', 'forms/public_base.html', 'sharing/portal.html'):
            with self.subTest(shell=shell):
                self.assertIn('js/fields.js', settings.BASE_DIR.joinpath('templates', shell).read_text(encoding='utf-8'))
