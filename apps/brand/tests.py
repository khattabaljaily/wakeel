"""The brand studio: price shown = price charged (per element, tier and kit discount), refunds, choosing the logo, isolation."""
import io
from decimal import Decimal
from unittest import mock

from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
import pymupdf
from PIL import Image
from pptx import Presentation

from apps.ai import client as ai_client
from apps.ai.client import AIResult
from apps.companies.models import Membership
from apps.core.tenancy import company_context
from apps.documents import studio_page
from apps.documents.models import Document, DocumentTemplate
from apps.content.tests import make_company, make_user
from apps.credits.models import Wallet
from apps.mail.models import MailTemplate
from apps.presentations import studio_deck
from apps.jobs.models import Job
from apps.jobs.runner import claim_next, run_job

from . import designer, inuse, service
from .models import BrandAsset, BrandFile, BrandKit


def png(color='white'):
    out = io.BytesIO()
    Image.new('RGB', (30, 20), color).save(out, 'PNG')
    return out.getvalue()


LOGO_RESULT = {
    'ok': True, 'files': {'c1_preview-on-white.png': png(), 'c1_logo-horizontal.png': png('red'), 'c2_preview-on-white.png': png()},
    'concepts': [{'n': 1, 'name': 'Orbit', 'idea': 'round', 'symbol': '<svg viewBox="0 0 1 1"/>'},
                 {'n': 2, 'name': 'Arrow', 'idea': 'forward', 'symbol': '<svg viewBox="0 0 2 2"/>'}],
    'palette': {'primary': '#112233', 'secondary': '#445566', 'accent': '#778899'}, 'pairing': 'modern', 'keywords': ['bold'],
    'personality': 'Confident.'}


class Base(TestCase):
    def setUp(self):
        self.company = make_company('Alpha')
        self.other = make_company('Beta')
        self.owner = make_user('o@example.com', self.company)
        self.viewer = make_user('v@example.com', self.company, Membership.Role.VIEWER)
        self.stranger = make_user('s@example.com', self.other)
        self.client.force_login(self.owner)

    def balance(self):
        return Wallet.objects.get(company=self.company).balance

    def create(self, element='colors', tier='standard', shown=None, **extra):
        data = {'tier': tier, 'expected_points': service.quote(element, tier).total if shown is None else shown}
        data.update(extra)
        return self.client.post(reverse('brand:create', args=[element]), data)

    def work(self, build):
        job = Job.objects.order_by('-pk').first()
        with mock.patch('apps.brand.service.brand.build', return_value=build):
            run_job(job)
        job.refresh_from_db()
        return job


class PriceTests(Base):
    def test_the_studio_shows_the_points_each_option_will_charge(self):
        page = self.client.get(reverse('brand:studio'))
        self.assertContains(page, f'data-points="{service.quote("logo", "premium").total}"')
        self.assertContains(page, f'data-points="{service.quote("colors", "standard").total}"')

    def test_every_element_in_every_tier_is_charged_exactly_what_is_shown(self):
        BrandKit.all_companies.create(company=self.company, symbol='<svg viewBox="0 0 1 1"/>')          # unlocks the dependent pieces
        for element in service.ELEMENTS:
            for tier in ('standard', 'premium'):
                with self.subTest(element=element, tier=tier):
                    Job.objects.all().delete()
                    BrandAsset.all_companies.all().delete()
                    before = self.balance()
                    shown = service.quote(element, tier)
                    self.create(element, tier)
                    self.assertEqual(before - self.balance(), shown.total)
                    self.assertEqual(Job.objects.get().charge_txn.delta, -shown.total)
                    Wallet.objects.filter(company=self.company).update(balance=before)

    def test_what_the_company_already_has_is_shown_on_its_card(self):
        url = reverse('brand:studio')
        self.assertNotContains(self.client.get(url), 'data-owned=')            # default colours and fonts are not "theirs"
        self.company.primary_color, self.company.logo = '#123456', 'logos/mine.png'
        self.company.save()
        page = self.client.get(url)
        self.assertContains(page, 'data-owned="logo"')
        self.assertContains(page, 'data-owned="colors"')
        self.assertContains(page, self.company.logo.url)
        self.assertNotContains(page, 'data-owned="typography"')

    def test_every_price_is_on_the_page_before_anything_is_pressed(self):
        page = self.client.get(reverse('brand:studio'), headers={'accept-language': 'en'}).content.decode()
        for element in service.ELEMENTS:
            card = page.split(f'data-card-prices="{element}"')[1].split('</div>')[0]
            for tier in ('standard', 'premium'):
                self.assertIn(service.quote(element, tier).amount, card)
        for _value, _label, total, _logo, later, _now in self.client.get(reverse('brand:studio')).context['totals']:
            self.assertIn(total, page)
            self.assertIn(later, page)
        self.assertGreater(sum(service.quote(e, 'standard').total for e in service.ELEMENTS), service.kit_total('standard'))      # together costs less (2026-12-22)

    def test_the_owner_prices_are_the_ones_charged(self):
        self.assertEqual(service.quote('logo', 'standard').total, 5000)
        self.assertEqual(service.quote('logo', 'premium').total, 12000)
        self.assertEqual(service.quote('logo', 'standard', bundle=True).total, 5000)           # no kit discount

    def test_a_wrong_price_is_refused_without_charging_or_keeping_an_asset(self):
        before = self.balance()
        self.create('colors', shown=1)
        self.assertEqual((self.balance(), Job.objects.count(), BrandAsset.all_companies.count()), (before, 0, 0))

    def test_not_enough_balance_keeps_nothing(self):
        Wallet.objects.filter(company=self.company).update(balance=0)
        self.create('colors')
        self.assertEqual((Job.objects.count(), BrandAsset.all_companies.count()), (0, 0))

    def test_logo_versions_need_the_logo_first_and_a_name_is_needed(self):
        before = self.balance()
        self.create('logo_variants')
        self.assertEqual((self.balance(), Job.objects.count()), (before, 0))
        self.company.name = ''
        self.company.save()
        self.create('colors')
        self.assertEqual(Job.objects.count(), 0)

    def test_viewers_cannot_build(self):
        self.client.force_login(self.viewer)
        before = self.balance()
        self.create('colors')
        self.assertEqual((Job.objects.count(), self.balance()), (0, before))


class RunTests(Base):
    def test_a_finished_design_keeps_its_files_and_charges_once(self):
        self.create('colors')
        job = self.work({'ok': True, 'files': {'colors.png': png(), 'colors.json': b'{}'}})
        asset = BrandAsset.all_companies.get()
        self.assertEqual((job.status, asset.status, sorted(BrandFile.all_companies.filter(asset=asset).values_list('name', flat=True))), (Job.Status.DONE, BrandAsset.DONE, ['colors.json', 'colors.png']))
        self.assertEqual(job.params['result_url'], reverse('brand:detail', args=[asset.pk]))

    def test_a_failed_design_is_refunded_and_keeps_no_files(self):
        before = self.balance()
        self.create('colors')
        job = self.work({'ok': False, 'code': 'x'})
        self.assertEqual((job.status, BrandAsset.all_companies.get().status, self.balance()), (Job.Status.FAILED, BrandAsset.FAILED, before))
        self.assertEqual(BrandFile.all_companies.count(), 0)

    def test_the_logo_uses_the_ai_chat_and_counts_its_tokens(self):
        self.create('logo', 'premium', note='bold')
        from apps.ai import client as ai
        with mock.patch('apps.docops.ops.client.complete_text', return_value=ai.AIResult({'text': 'x'}, 100, 50, 0, 'claude-opus-5-5')):
            def build(element, tier, data, chat, **options):
                chat('s', 'u', task='logo')               # the logo is the one element that asks the model
                self.assertEqual((data['name'], options['note']), ('Alpha', 'bold'))
                return LOGO_RESULT
            with mock.patch('apps.brand.service.brand.build', side_effect=build):
                job = Job.objects.get()
                run_job(job)
        job.refresh_from_db()
        self.assertEqual((job.status, job.input_tokens), (Job.Status.DONE, 100))

    def test_choosing_a_concept_sets_the_kit_the_logo_and_the_colours(self):
        self.create('logo', 'standard')
        self.work(LOGO_RESULT)
        asset = BrandAsset.all_companies.get()
        self.client.post(reverse('brand:choose', args=[asset.pk, 2]))
        kit = BrandKit.all_companies.get()
        self.assertEqual((kit.chosen_name, kit.palette['primary']), ('Arrow', '#112233'))
        self.company.refresh_from_db()
        self.assertEqual(self.company.primary_color, '#112233')
        self.client.post(reverse('brand:choose', args=[asset.pk, 1]))
        self.company.refresh_from_db()
        self.assertTrue(self.company.logo)                      # the horizontal logo of the chosen concept
        self.client.post(reverse('brand:choose', args=[asset.pk, 9]))                       # not a concept: nothing changes
        self.assertEqual(BrandKit.all_companies.get().chosen_name, 'Orbit')


class KitTests(Base):
    def kit_with_logo(self):
        BrandKit.all_companies.create(company=self.company, symbol='<svg viewBox="0 0 1 1"/>')

    def test_the_kit_starts_with_the_logo_at_the_discount(self):
        shown = service.quote('logo', 'standard', bundle=True).total
        before = self.balance()
        self.client.post(reverse('brand:kit_start'), {'tier': 'standard', 'expected_points': shown})
        self.assertEqual(before - self.balance(), shown)
        self.assertTrue(BrandAsset.all_companies.get().bundled)

    def test_the_rest_of_the_kit_is_one_payment_all_or_nothing(self):
        self.kit_with_logo()
        todo = [e for e in service.ELEMENTS if e != 'logo']
        total = sum(service.quote(e, 'standard', True).total for e in todo)
        page = self.client.get(reverse('brand:studio'))
        self.assertContains(page, f'data-points="{total}"')
        before = self.balance()
        self.client.post(reverse('brand:kit_rest'), {'tier': 'standard', 'expected_points': total})
        self.assertEqual((before - self.balance(), BrandAsset.all_companies.count()), (total, len(todo)))
        self.assertEqual(Job.objects.exclude(params__func='apps.brand.samples.run').count(), len(todo))     # the studio's free sample job is not a piece

    def test_a_kit_is_never_half_bought(self):
        self.kit_with_logo()
        todo = [e for e in service.ELEMENTS if e != 'logo']
        total = sum(service.quote(e, 'standard', True).total for e in todo)
        Wallet.objects.filter(company=self.company).update(balance=total - 1)
        self.client.post(reverse('brand:kit_rest'), {'tier': 'standard', 'expected_points': total})
        self.assertEqual((self.balance(), BrandAsset.all_companies.count(), Job.objects.count()), (total - 1, 0, 0))

    def test_a_short_balance_is_told_with_the_whole_total_and_the_real_balance(self):
        # The owner's photos (2026-12-22): the order showed 96, the refusal said «needs 8, your balance 6.96» while the wallet
        # held 11.96. The pieces were charged one by one and refused halfway.
        from apps.credits import catalog
        self.kit_with_logo()
        total = sum(service.quote(e, 'standard', True).total for e in service.ELEMENTS if e != 'logo')
        first = service.quote(next(e for e in service.ELEMENTS if e != 'logo'), 'standard', True).total
        short = first + 1                                    # enough for the first piece only
        Wallet.objects.filter(company=self.company).update(balance=short)
        self.client.cookies['wakeel_lang'] = 'en'
        r = self.client.post(reverse('brand:kit_rest'), {'tier': 'standard', 'expected_points': total}, follow=True)
        self.assertRedirects(r, f"{reverse('credits:wallet')}?need={total}")
        self.assertContains(r, f'this needs {catalog.money(total)} and your balance is {catalog.money(short)}')
        self.assertEqual(self.balance(), short)
        Wallet.objects.filter(company=self.company).update(balance=total)      # topped up: the old warning is not repeated
        self.assertNotContains(self.client.get(f"{reverse('credits:wallet')}?need={total}"), 'Your balance is not enough')

    def test_the_whole_kit_costs_what_the_owner_set(self):
        # 2026-12-22: 96-104 was too much for the premium kit: 60 for all the pieces, 35 standard. A piece alone keeps its price.
        rest = [e for e in service.ELEMENTS if e not in ('logo', 'colors', 'typography')]
        for tier, price in (('premium', 60), ('standard', 35)):
            with self.subTest(tier=tier):
                self.assertEqual(sum(service.quote(e, tier, True).total for e in rest), price * 1000)
                for e in rest:
                    self.assertLessEqual(service.quote(e, tier, True).total, service.quote(e, tier).total)
        self.assertEqual(service.quote('letterhead', 'premium').total, 8000)

    def test_a_wrong_total_buys_nothing(self):
        self.kit_with_logo()
        before = self.balance()
        self.client.post(reverse('brand:kit_rest'), {'tier': 'standard', 'expected_points': 5})
        self.assertEqual((self.balance(), BrandAsset.all_companies.count()), (before, 0))


class AccessTests(Base):
    def test_another_company_sees_no_design_and_no_file(self):
        self.create('colors')
        self.work({'ok': True, 'files': {'colors.png': png()}})
        asset = BrandAsset.all_companies.get()
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse('brand:detail', args=[asset.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('brand:file', args=[asset.pk, 'colors.png'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('brand:zip', args=[asset.pk])).status_code, 404)

    def test_files_are_served_resized_and_zipped_and_encrypted_on_disk(self):
        self.create('colors')
        self.work({'ok': True, 'files': {'colors.png': png()}})
        asset = BrandAsset.all_companies.get()
        small = self.client.get(reverse('brand:file', args=[asset.pk, 'colors.png']) + '?w=64')
        self.assertEqual(small['Content-Type'], 'image/png')
        self.assertEqual(self.client.get(reverse('brand:zip', args=[asset.pk]))['Content-Type'], 'application/zip')
        with open(BrandFile.all_companies.get().file.path, 'rb') as raw:
            self.assertNotIn(b'PNG', raw.read(16))
        self.client.post(reverse('brand:delete', args=[asset.pk]))
        self.assertEqual((BrandAsset.all_companies.count(), BrandFile.all_companies.count()), (0, 0))


class IdentityLinkTests(Base):
    """Khattab Test 2026-12-03: what the studio decides belongs to the company's identity, and only its managers decide it."""

    def logo_asset(self):
        self.create('logo', 'standard')
        self.work({**LOGO_RESULT, 'pairing': 'classic-elegant'})
        return BrandAsset.all_companies.get(element='logo')

    def test_kt02_an_editor_cannot_change_the_company_identity_or_order_the_kit(self):
        asset = self.logo_asset()
        editor = make_user('e@example.com', self.company, Membership.Role.EDITOR)
        self.client.force_login(editor)
        before = (self.company.primary_color, self.company.logo.name)
        for url in [reverse('brand:choose', args=[asset.pk, 1]), reverse('brand:kit_start'), reverse('brand:kit_rest'),
                    reverse('brand:delete', args=[asset.pk])]:
            self.assertIn(self.client.post(url, {'tier': 'standard'}).status_code, (302, 403))
        self.company.refresh_from_db()
        self.assertEqual((self.company.primary_color, self.company.logo.name), before)
        self.assertTrue(BrandAsset.all_companies.filter(pk=asset.pk).exists())
        self.assertEqual(BrandAsset.all_companies.count(), 1)
        page = self.client.get(reverse('brand:detail', args=[asset.pk]))
        self.assertNotContains(page, reverse('brand:choose', args=[asset.pk, 1]))
        # a single piece is still the editor's to make
        self.assertEqual(self.create('colors').status_code, 302)
        self.assertEqual(BrandAsset.all_companies.count(), 2)

    def test_kt12_choosing_the_logo_brings_all_three_colours_and_the_fonts(self):
        asset = self.logo_asset()
        self.client.post(reverse('brand:choose', args=[asset.pk, 1]))
        self.company.refresh_from_db()
        self.assertEqual((self.company.primary_color, self.company.secondary_color, self.company.accent_color), ('#112233', '#445566', '#778899'))
        self.assertEqual((self.company.heading_font, self.company.body_font), ('amiri', 'amiri'))

    def test_kt13_a_colour_changed_on_the_company_page_is_the_one_new_pieces_use(self):
        asset = self.logo_asset()
        self.client.post(reverse('brand:choose', args=[asset.pk, 1]))
        self.company.refresh_from_db()
        self.company.primary_color, self.company.heading_font = '#00AA00', 'cairo'
        self.company.save()
        data = service.kit_dict(self.company, BrandKit.all_companies.get())
        self.assertEqual(data['palette']['primary'], '#00AA00')
        self.assertEqual(service.fonts_of(data['pairing'])[0], 'cairo')

    def test_kt11_a_studio_letterhead_becomes_the_company_letterhead(self):
        self.create('letterhead')
        self.work({'ok': True, 'files': {'letterhead.png': png('blue'), 'letterhead.pdf': b'%PDF-1.4'}})
        asset = BrandAsset.all_companies.get(element='letterhead')
        self.assertContains(self.client.get(reverse('brand:detail', args=[asset.pk])), reverse('brand:adopt_letterhead', args=[asset.pk]))
        self.client.post(reverse('brand:adopt_letterhead', args=[asset.pk]), {'name': 'letterhead.png', 'language': self.company.main_language})
        self.company.refresh_from_db()
        self.assertTrue(self.company.letterhead)
        self.assertEqual(self.company.asset_sources.get('letterhead'), 'created')
        from apps.identity import letterheads
        self.assertTrue(letterheads.for_document(self.company, self.company.main_language)['exact'])
        # another language becomes a variant; a file that is not a page of this design is refused
        self.client.post(reverse('brand:adopt_letterhead', args=[asset.pk]), {'name': 'letterhead.png', 'language': 'en'})
        from apps.identity.models import LetterheadVariant
        self.assertTrue(LetterheadVariant.all_companies.filter(company=self.company, language='en').exists())
        self.assertEqual(self.client.post(reverse('brand:adopt_letterhead', args=[asset.pk]), {'name': 'letterhead.pdf'}).status_code, 404)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(reverse('brand:adopt_letterhead', args=[asset.pk]), {'name': 'letterhead.png'}).status_code, 404)


class StudioHygieneTests(Base):
    def test_kt16_viewers_do_not_see_the_studio_in_the_menu(self):
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get(reverse('core:dashboard')), reverse('brand:studio'))
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse('core:dashboard')), reverse('brand:studio'))

    def test_kt18_the_old_logo_file_is_removed_when_another_is_chosen(self):
        self.create('logo', 'standard')
        self.work(LOGO_RESULT)
        asset = BrandAsset.all_companies.get()
        self.client.post(reverse('brand:choose', args=[asset.pk, 1]))
        self.company.refresh_from_db()
        storage = self.company.logo.storage
        folder = self.company.logo.name.rsplit('/', 1)[0]
        before = set(storage.listdir(folder)[1])
        for n in (2, 1, 2):                                     # choosing again and again leaves one file, not one per choice
            self.client.post(reverse('brand:choose', args=[asset.pk, n]))
        self.company.refresh_from_db()
        after = set(storage.listdir(folder)[1])
        self.assertLessEqual(len(after), len(before))
        self.assertTrue(storage.exists(self.company.logo.name))
        storage.delete(self.company.logo.name)


class StudioLinksTests(Base):
    """Linking the studio to the rest of the product (2026-12-03): the e-mail signature closes the company's messages,
    an invoice or a receipt becomes a document template, and opening the studio writes nothing (KT-15)."""

    def test_kt15_opening_the_studio_writes_nothing(self):
        self.client.get(reverse('brand:studio'))
        self.assertFalse(BrandKit.all_companies.exists())

    SIG = ('<table dir="rtl"><tr><td><img src="https://YOUR-SITE/logo-for-email.png" width="96" alt="x"></td>'
           '<td><div style="color:#123456">Sara</div><script>alert(1)</script></td></tr></table>')

    def make_signature(self, text='Sara'):
        self.create('email_signature', name=text, title='CEO', phone='1', email='s@x.test')
        sig = self.SIG.replace('Sara', text)
        self.work({'ok': True, 'files': {'signature-1-classic.html': sig.encode(), 'signature-1-classic.png': png(), 'HOW-TO.txt': b'x'}})
        return BrandAsset.all_companies.filter(element='email_signature').order_by('-pk').first()

    def in_use(self):
        with company_context(self.company):
            return inuse.signature_html()

    def test_the_first_signature_is_used_by_itself_and_a_newer_one_asks(self):
        first = self.make_signature()
        html = self.in_use()
        self.assertIn('Sara', html)
        self.assertIn('src="{{logo}}"', html)
        self.assertNotIn('script', html)
        self.assertFalse(MailTemplate.all_companies.exists())
        second = self.make_signature('Omar')
        self.assertIn('Sara', self.in_use())                                   # the newer one waits for a yes
        self.assertContains(self.client.get(reverse('brand:studio')), reverse('brand:adopt_signature', args=[second.pk]))
        self.client.post(reverse('brand:adopt_signature', args=[second.pk]), {'name': 'signature-1-classic.html'})
        self.assertIn('Omar', self.in_use())
        self.client.post(reverse('brand:stop_signature'))
        self.assertEqual(self.in_use(), '')
        self.assertEqual(self.client.post(reverse('brand:adopt_signature', args=[first.pk]), {'name': 'HOW-TO.txt'}).status_code, 404)

    def test_the_signature_closes_a_message_with_and_without_a_template(self):
        from apps.mail.views import compose_message
        self.company.logo.save('l.png', ContentFile(png('black')), save=True)
        self.make_signature()
        request = type('R', (), {'company': self.company})()
        template = MailTemplate(company=self.company, name='t', language='en', html='<div><img src="{{logo}}">{{body}}</div>')
        for chosen in (None, template):
            with company_context(self.company):
                text, page, _rtl, logo = compose_message(request, 'Hi', '<p>Hello</p>', chosen)
            self.assertEqual(page.count('Sara'), 1)
            self.assertIn('Sara', text)
            self.assertIn('src="cid:logo"', page)
            self.assertNotIn('{{logo}}', page)
            self.assertTrue(logo)

    def test_the_signature_stands_before_a_quoted_message(self):
        from apps.mail.render import with_signature
        out = with_signature('<p>Yes.</p><p>On Monday, A wrote:</p><blockquote><p>Q?</p></blockquote>', '<div>SIG</div>')
        self.assertLess(out.index('SIG'), out.index('On Monday'))
        self.assertGreater(out.index('SIG'), out.index('Yes.'))

    def test_the_first_letterhead_is_used_and_an_uploaded_or_newer_one_is_not_overwritten(self):
        self.create('letterhead')
        self.work({'ok': True, 'files': {'letterhead.png': png('blue')}})
        self.company.refresh_from_db()
        first = self.company.letterhead.name
        self.assertTrue(first)
        self.create('letterhead')
        self.work({'ok': True, 'files': {'letterhead.png': png('red')}})
        self.company.refresh_from_db()
        self.assertEqual(self.company.letterhead.name, first)
        newer = BrandAsset.all_companies.filter(element='letterhead').order_by('-pk').first()
        self.assertContains(self.client.get(reverse('brand:studio')), reverse('brand:adopt_letterhead', args=[newer.pk]))
        with company_context(self.company):
            self.assertIsNotNone(inuse.current(self.company, 'letterhead'))
            self.company.letterhead.save('own.png', ContentFile(png('green')), save=True)
            self.assertIsNone(inuse.current(self.company, 'letterhead'))       # the company's own upload took its place

    def test_the_arabic_documents_font_is_the_company_choice(self):
        from apps.documents.views import _chosen_font
        with company_context(self.company):
            self.assertEqual(_chosen_font(self.company, 'ar', False), {})
        self.client.post(reverse('brand:document_font'), {'font': 'cairo'})
        with company_context(self.company):
            self.assertEqual(_chosen_font(self.company, 'ar', False)['doc_font'], 'Cairo')
            self.assertIn('@font-face', _chosen_font(self.company, 'ar', True)['doc_font_css'])
            self.assertEqual(_chosen_font(self.company, 'en', False), {})
        self.assertEqual(self.client.post(reverse('brand:document_font'), {'font': 'comic'}).status_code, 404)
        self.client.force_login(self.viewer)
        self.client.post(reverse('brand:document_font'), {'font': 'amiri'})
        self.assertEqual(BrandKit.all_companies.get(company=self.company).document_font, 'cairo')

    def test_an_invoice_becomes_a_document_template(self):
        from apps.library.models import Record
        self.create('invoice')
        self.work({'ok': True, 'files': {'invoice.pdf': b'%PDF-1.4 invoice', 'invoice.png': png()}})
        asset = BrandAsset.all_companies.get(element='invoice')
        response = self.client.post(reverse('brand:adopt_template', args=[asset.pk]), {'name': 'invoice.pdf'})
        record = Record.all_companies.get(company=self.company)
        self.assertEqual(record.category, 'finance')
        job = Job.objects.order_by('-pk').first()
        self.assertEqual(job.params.get('record_id'), record.pk)
        self.assertRedirects(response, reverse('documents:working', args=[job.pk]), fetch_redirect_response=False)

    def test_editors_and_strangers_cannot_adopt(self):
        self.create('invoice')
        self.work({'ok': True, 'files': {'invoice.pdf': b'%PDF-1.4', 'invoice.png': png()}})
        asset = BrandAsset.all_companies.get(element='invoice')
        self.client.force_login(make_user('e2@example.com', self.company, Membership.Role.EDITOR))
        self.assertEqual(self.client.post(reverse('brand:adopt_template', args=[asset.pk]), {'name': 'invoice.pdf'}).status_code, 403)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(reverse('brand:adopt_template', args=[asset.pk]), {'name': 'invoice.pdf'}).status_code, 404)


class WorkingPieceTests(Base):
    def test_a_piece_being_made_cannot_be_deleted(self):
        self.create('colors')
        asset = BrandAsset.all_companies.get()
        self.assertEqual(asset.status, BrandAsset.QUEUED)
        self.client.post(reverse('brand:delete', args=[asset.pk]))
        self.assertTrue(BrandAsset.all_companies.filter(pk=asset.pk).exists())


class LiveSampleTests(Base):
    """The studio shows every piece as a sample drawn from the company's own identity, free of charge, drawn once in the background."""

    def status(self):
        from apps.core.tenancy import company_context
        from . import samples
        with company_context(self.company):
            return samples.status(self.company, service.get_kit(create=False))

    def drawn(self):
        """Run the sample job the studio queued, with the drawing mocked (a real one is tested below)."""
        from . import samples
        self.client.get(reverse('brand:studio'))
        job = Job.objects.filter(params__func=samples.FUNC).order_by('-pk').first()
        with mock.patch('apps.brand.samples.render', return_value=png('white')):
            run_job(job)
        job.refresh_from_db()
        return job

    def test_opening_the_studio_queues_one_free_job_and_the_samples_appear(self):
        from . import samples
        before = self.balance()
        self.client.get(reverse('brand:studio'))
        self.client.get(reverse('brand:studio'))
        self.assertEqual(Job.objects.filter(params__func=samples.FUNC).count(), 1)        # not one per visit
        self.assertEqual(self.balance(), before)                                         # free
        job = self.drawn()
        self.assertEqual(job.status, Job.Status.DONE)
        page = self.client.get(reverse('brand:studio'))
        self.assertContains(page, 'st-paper--sample')
        self.assertContains(page, 'نموذج من هويتك')
        self.assertEqual(Job.objects.filter(params__func=samples.FUNC, status=Job.Status.PENDING).count(), 0)   # nothing left to draw

    def test_a_sample_is_served_to_the_company_only_and_only_for_its_own_fingerprint(self):
        from . import samples
        self.drawn()
        fp, have = self.status()
        self.assertTrue(all(have.values()))
        url = reverse('brand:sample', args=['letterhead']) + f'?v={fp}'
        response = self.client.get(url)
        self.assertEqual((response.status_code, response['Content-Type']), (200, 'image/png'))
        self.assertEqual(self.client.get(reverse('brand:sample', args=['letterhead']) + '?v=' + '0' * 16).status_code, 404)
        self.assertEqual(self.client.get(reverse('brand:sample', args=['nothing']) + f'?v={fp}').status_code, 404)
        self.assertEqual(self.client.get(reverse('brand:sample', args=['letterhead']) + '?v=../../x').status_code, 404)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(url).status_code, 404)                           # another company has no such file
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(url).status_code, 302)                           # a viewer does not use the studio

    def test_a_new_colour_makes_the_samples_again_and_the_old_ones_go(self):
        from . import samples
        self.drawn()
        old = self.status()[0]
        self.company.primary_color = '#123456'
        self.company.save()
        self.client.get(reverse('brand:studio'))
        self.assertNotContains(self.client.get(reverse('brand:studio')), f'?v={old}')
        self.drawn()
        new = self.status()[0]
        self.assertNotEqual(old, new)
        storage = samples.private_storage()
        self.assertFalse(storage.exists(samples.path(self.company.pk, old, 'letterhead')))
        self.assertTrue(storage.exists(samples.path(self.company.pk, new, 'letterhead')))

    def test_a_piece_that_cannot_be_drawn_does_not_queue_a_job_on_every_visit(self):
        from . import samples
        for _ in range(6):
            self.client.get(reverse('brand:studio'))
            job = Job.objects.filter(params__func=samples.FUNC, status=Job.Status.PENDING).first()
            if job:
                with mock.patch('apps.brand.samples.render', side_effect=RuntimeError('no')):
                    run_job(job)
        self.assertLessEqual(Job.objects.filter(params__func=samples.FUNC).count(), 3)

    def test_a_real_sample_is_a_small_png_of_the_company_identity(self):
        from . import samples
        from apps.core.tenancy import company_context
        with company_context(self.company):
            data = service.kit_dict(self.company, service.get_kit(create=False))
        raw = samples.render('envelope', data)
        image = Image.open(io.BytesIO(raw))
        self.assertEqual(image.format, 'PNG')
        self.assertLessEqual(max(image.size), samples.WIDTH)


class DesignerTests(SimpleTestCase):
    """The identity designer's guards, with no AI call and no browser."""

    def test_the_reply_is_stripped_and_closed(self):
        body = ''.join(f'<section class="piece" data-piece="{n}"><script>x()</script></section>' for n in designer.PIECES)
        clean = designer.extract(f'```html\n{body}\n```')
        self.assertNotIn('<script', clean)
        self.assertIn(designer.CSP, designer.assemble(clean, b'a', b'b'))

    def test_no_call_is_made_past_the_cap(self):
        out = io.BytesIO()
        Image.new('RGBA', (20, 20), (0, 0, 0, 255)).save(out, 'PNG')
        calls = []
        with self.assertRaises(designer.DesignError):
            designer.design(lambda *a: calls.append(a), {}, out.getvalue(), 0.01, log=lambda *a: None)
        self.assertEqual(calls, [])


@override_settings(BRAND_TEMPLATE_SALES=False)
class TemplateSalesOffTests(SimpleTestCase):
    def test_only_the_logo_is_on_sale(self):
        self.assertTrue(service.on_sale('logo'))
        self.assertFalse(service.on_sale('business_card'))


@override_settings(BRAND_AI_PIECES=True, BRAND_TEMPLATE_SALES=False)
class DesignerButtonTests(TestCase):
    """The studio's create button for a piece the AI designs, with the model and the browser replaced."""

    def setUp(self):
        self.company = make_company('Designer Co')
        self.user = make_user('designer@example.com', self.company)
        self.company.logo.save('l.png', ContentFile(png('black')), save=True)
        self.client.force_login(self.user)

    def test_the_card_is_designed_saved_and_charged(self):
        result = {'html': '<html></html>', 'body': '<section/>', 'problems': [], 'spent': 0.1,
                  'shots': {'card-front': png(), 'card-back': png()}}
        self.client.post(reverse('brand:create', args=['business_card']), {'tier': 'standard'})
        with mock.patch.object(designer, 'design', return_value=result), mock.patch.object(designer, 'pdf', return_value=b'%PDF'), mock.patch.object(designer, 'print_ready', return_value=b'%PDF'):
            run_job(Job.objects.get(params__func=service.FUNC))
        asset = BrandAsset.all_companies.get(element='business_card')
        self.assertEqual(asset.status, BrandAsset.DONE)
        self.assertEqual(sorted(BrandFile.all_companies.filter(asset=asset).values_list('name', flat=True)),
                         ['business-card-back-print.pdf', 'business-card-back.pdf', 'business-card-back.png', 'business-card-front-print.pdf',
                          'business-card-front.pdf', 'business-card-front.png', 'design.html'])
        self.assertContains(self.client.get(reverse('brand:detail', args=[asset.pk])), 'business-card-front.png')
        self.assertLess(Wallet.objects.get(company=self.company).balance, 10_000_000)

    def work(self, element, result):
        self.client.post(reverse('brand:create', args=[element]), {'tier': 'standard', 'name': 'Sara', 'phone': '1'})
        with mock.patch.object(designer, 'design', return_value=result), mock.patch.object(designer, 'pdf', return_value=b'%PDF'), mock.patch.object(designer, 'print_ready', return_value=b'%PDF'):
            run_job(Job.objects.get(params__func=service.FUNC))
        asset = BrandAsset.all_companies.get(element=element)
        self.assertEqual(asset.status, BrandAsset.DONE, asset.error)
        return asset, sorted(BrandFile.all_companies.filter(asset=asset).values_list('name', flat=True))

    def test_a_designed_signature_can_become_the_mail_signature(self):
        body = ('<section class="piece" data-piece="signature"><table><tr><td style="color:#112233"><img src="{{logo}}" width="90">'
                'Sara</td></tr></table></section>')
        asset, names = self.work('email_signature', {'html': '<html></html>', 'body': body, 'problems': [], 'spent': 0.1,
                                                     'shots': {'signature': png()}})
        self.assertEqual(names, ['design.html', 'logo-for-email.png', 'signature-1-design.html', 'signature-1-design.png'])
        with company_context(self.company):                # the first signature is taken into use by itself
            self.assertIn('{{logo}}', inuse.signature_html())
            self.assertIn('Sara', inuse.signature_html())

    def test_the_social_kit_is_images_only(self):
        shots = {n: png() for n in designer.GROUPS['social']}
        _asset, names = self.work('social_kit', {'html': '<html></html>', 'body': '<section/>', 'problems': [], 'spent': 0.1, 'shots': shots})
        self.assertEqual(names, ['design.html', 'social-avatar.png', 'social-cover.png', 'social-post.png', 'social-story.png'])

    def test_versions_and_icons_come_from_the_uploaded_logo_with_no_ai_call(self):
        with mock.patch.object(designer, 'design', side_effect=AssertionError('no AI call')):
            for element, expected in (('logo_variants', {'preview-on-white.png', 'logo-white.png', 'logo-on-dark.png'}),
                                      ('favicon', {'favicon.ico', 'icon-512.png', 'site.webmanifest'})):
                self.client.post(reverse('brand:create', args=[element]), {'tier': 'standard'})
                asset = BrandAsset.all_companies.get(element=element)
                run_job(Job.objects.get(pk=asset.job_id))
                asset.refresh_from_db()
                self.assertEqual(asset.status, BrandAsset.DONE, asset.error)
                self.assertLessEqual(expected, set(BrandFile.all_companies.filter(asset=asset).values_list('name', flat=True)))

    def test_the_guidelines_come_as_pages_and_one_pdf(self):
        shots = {n: png() for n in designer.GROUPS['guide']}
        with mock.patch.object(designer, 'join_pdfs', return_value=b'%PDF'):
            _asset, names = self.work('guidelines', {'html': '<html></html>', 'body': '<section/>', 'problems': [], 'spent': 0.1, 'shots': shots})
        self.assertIn('brand-guidelines.pdf', names)
        self.assertIn('guide-colors.png', names)

    def test_the_presentation_is_a_powerpoint_with_text_to_type_into(self):
        shots = {n: png('black') for n in designer.GROUPS['deck']}
        asset, names = self.work('deck_template', {'html': '<html></html>', 'body': '<section/>', 'problems': [], 'spent': 0.1, 'shots': shots})
        self.assertIn('presentation-template.pptx', names)
        stored = BrandFile.all_companies.get(asset=asset, name='presentation-template.pptx')
        with stored.file.open('rb') as handle:
            slides = Presentation(io.BytesIO(handle.read())).slides
        self.assertEqual(len(slides), 4)
        self.assertTrue(all(any(s.has_text_frame and s.text_frame.text for s in slide.shapes) for slide in slides))

    def test_a_design_cut_half_way_pays_for_no_call_twice(self):
        self.client.post(reverse('brand:create', args=['letterhead']), {'tier': 'premium', 'note': 'calm'})
        job = Job.objects.get(params__func=service.FUNC)
        body = '```html\n<section class="piece" data-piece="letterhead">x</section>\n```'
        calls = []

        def reply(*args, **kwargs):
            if len(calls) == 1 and not getattr(self, 'restarted', False):
                self.restarted = True
                raise KeyboardInterrupt                         # the server dies during the second call
            calls.append(args[1])
            return AIResult({'text': body}, 100, 100, 0, 'fake')

        page = ({'letterhead': png()}, {'letterhead': ''}, [])
        with mock.patch.object(ai_client, 'complete_text', side_effect=reply), mock.patch.object(designer, 'pdf', return_value=b'%PDF'), mock.patch.object(designer, 'print_ready', return_value=b'%PDF'), \
                mock.patch.object(designer, 'render', return_value=page):
            with self.assertRaises(KeyboardInterrupt):
                run_job(job)
            run_job(Job.objects.get(pk=job.pk))
        self.assertEqual(len(calls), 3)                          # three calls in all for premium, none repeated
        self.assertIn('calm', str(calls[0]))
        self.assertEqual(BrandAsset.all_companies.get(element='letterhead').status, BrandAsset.DONE)


class DesignLaneTests(TestCase):
    def test_designs_and_other_work_are_claimed_apart(self):
        company = make_company('Lane Co')
        design = Job.objects.create(company=company, kind=Job.Kind.CALL, params={'func': service.FUNC})
        other = Job.objects.create(company=company, kind=Job.Kind.CALL, params={'func': 'apps.brand.samples.run'})
        bare = Job.objects.create(company=company, kind=Job.Kind.LEARN, params={})
        self.assertEqual(claim_next('other').pk, other.pk)
        self.assertEqual(claim_next('other').pk, bare.pk)
        self.assertIsNone(claim_next('other'))
        self.assertEqual(claim_next('design').pk, design.pk)


@override_settings(BRAND_AI_PIECES=True, BRAND_TEMPLATE_SALES=False)
class ReviseTests(TestCase):
    def setUp(self):
        self.company = make_company('Edit Co')
        self.client.force_login(make_user('edit@example.com', self.company))
        self.company.logo.save('l.png', ContentFile(png('black')), save=True)

    def test_a_change_is_charged_as_shown_runs_once_and_keeps_the_original(self):
        source = BrandAsset.all_companies.create(company=self.company, element='letterhead', status=BrandAsset.DONE, design={'body': 'OLD-BODY'})
        shown = self.client.get(reverse('brand:detail', args=[source.pk])).context['revise_quote'].total
        before = Wallet.objects.get(company=self.company).balance
        self.client.post(reverse('brand:revise', args=[source.pk]), {'note': 'bigger logo', 'expected_points': shown})
        self.assertEqual(before - Wallet.objects.get(company=self.company).balance, shown)
        result = {'html': '<html></html>', 'body': 'NEW-BODY', 'problems': [], 'spent': 0.1, 'shots': {'letterhead': png()}}
        with mock.patch.object(designer, 'design', return_value=result) as design, mock.patch.object(designer, 'pdf', return_value=b'%PDF'), mock.patch.object(designer, 'print_ready', return_value=b'%PDF'):
            run_job(Job.objects.get(params__service=service.REVISE))
        self.assertEqual((design.call_args.kwargs['previous'], design.call_args.kwargs['rounds'], design.call_args.kwargs['note']),
                         ('OLD-BODY', 0, 'bigger logo'))
        self.assertEqual(BrandAsset.all_companies.filter(element='letterhead', status=BrandAsset.DONE).count(), 2)

    def test_an_empty_wish_costs_nothing(self):
        source = BrandAsset.all_companies.create(company=self.company, element='letterhead', status=BrandAsset.DONE, design={'body': 'x'})
        self.client.post(reverse('brand:revise', args=[source.pk]), {'note': ' '})
        self.assertFalse(Job.objects.filter(params__service=service.REVISE).exists())


@override_settings(BRAND_AI_PIECES=True, BRAND_TEMPLATE_SALES=False)
class AllRemainingTests(TestCase):
    def test_one_order_makes_every_piece_on_sale_for_the_total_shown(self):
        company = make_company('Kit Co')
        self.client.force_login(make_user('kit@example.com', company))
        company.logo.save('l.png', ContentFile(png('black')), save=True)
        page = self.client.get(reverse('brand:studio'))
        self.assertContains(page, 'id="restModal"')
        total = next(quote.total for value, _label, quote in page.context['rest'] if value == 'standard')
        before = Wallet.objects.get(company=company).balance
        self.client.post(reverse('brand:kit_rest'), {'tier': 'standard', 'expected_points': total})
        made = set(BrandAsset.all_companies.filter(company=company).values_list('element', flat=True))
        self.assertEqual(made, set(service.AI_PIECES) | set(service.CODE_PIECES))
        self.assertEqual(before - Wallet.objects.get(company=company).balance, total)

    def test_a_piece_not_made_yet_shows_a_real_example(self):
        company = make_company('Example Co')
        self.client.force_login(make_user('example@example.com', company))
        self.assertContains(self.client.get(reverse('brand:studio')), 'img/studio-examples/letterhead')


class PrintReadyTests(SimpleTestCase):
    def test_the_piece_keeps_its_size_inside_bleed_and_marks(self):
        import pymupdf
        with pymupdf.open() as doc:
            page = doc.new_page(width=255, height=142)
            page.draw_rect(page.rect, fill=(1, 0.6, 0))
            data = doc.tobytes()
        with pymupdf.open(stream=designer.print_ready(data), filetype='pdf') as out:
            page = out[0]
            self.assertAlmostEqual(page.trimbox.width, 255, delta=0.5)
            self.assertAlmostEqual(page.bleedbox.width - page.trimbox.width, 6 * 72 / 25.4, delta=0.5)
            colour = page.get_pixmap().pixel(int(page.trimbox.x0) - 4, int(page.rect.height / 2))
            self.assertGreater(colour[0] - colour[2], 150)                # the orange reaches into the bleed


FORM_BODY = ('<style>.t{position:absolute;top:20mm;right:20mm;font-size:6mm}</style><section class="piece" data-piece="invoice" dir="rtl">'
             '<img src="{{logo}}" style="width:30mm"><div class="t">Invoice {{Number}} / {{Client}}</div></section>')


class StudioFormTests(TestCase):
    """An invoice designed in the studio is filled in and printed with its own design, through the documents section."""

    def setUp(self):
        self.company = make_company('Form Co')
        self.company.main_language = 'en'
        self.company.logo.save('l.png', ContentFile(png('black')), save=False)
        self.company.save()
        self.user = make_user('form@example.com', self.company)
        self.client.force_login(self.user)

    def design(self, body=FORM_BODY):
        asset = BrandAsset.all_companies.create(company=self.company, element='invoice', status=BrandAsset.DONE, design={'body': body})
        with company_context(self.company):
            inuse.adopt_first(asset, self.company)
        return asset

    def test_the_first_design_becomes_the_template_and_a_newer_one_asks(self):
        self.design()
        template = DocumentTemplate.all_companies.get(company=self.company)
        self.assertEqual((template.name, template.studio, template.html), ('Invoice', FORM_BODY, ''))
        newer = self.design(FORM_BODY.replace('Invoice', 'Bill'))
        self.assertNotIn('Bill', DocumentTemplate.all_companies.get(company=self.company).studio)
        self.assertContains(self.client.get(reverse('brand:studio')), reverse('brand:adopt_form', args=[newer.pk]))
        self.client.post(reverse('brand:adopt_form', args=[newer.pk]))
        self.assertIn('Bill', DocumentTemplate.all_companies.get(company=self.company).studio)

    def test_an_old_design_without_places_to_fill_is_not_offered(self):
        asset = self.design('<section class="piece" data-piece="invoice"><img src="{{logo}}">Invoice</section>')
        self.assertFalse(DocumentTemplate.all_companies.exists())
        self.assertEqual(self.client.post(reverse('brand:adopt_form', args=[asset.pk])).status_code, 404)

    def test_a_template_the_company_made_is_not_overwritten(self):
        DocumentTemplate.all_companies.create(company=self.company, name='Invoice', language='en', body='mine')
        self.design()
        self.assertEqual(DocumentTemplate.all_companies.get(name='Invoice').body, 'mine')
        self.assertTrue(DocumentTemplate.all_companies.exclude(studio='').exists())

    def test_values_are_escaped_and_cannot_become_blanks(self):
        out = studio_page.fill(FORM_BODY, {'Number': '<script>x</script>', 'Client': '{{logo}}'})
        self.assertNotIn('<script>', out)
        self.assertEqual(out.count('{{logo}}'), 1)
        self.assertEqual(studio_page.names(FORM_BODY), ['Number', 'Client'])

    def test_a_document_is_filled_and_printed_as_a_pdf_only(self):
        self.design()
        template = DocumentTemplate.all_companies.get()
        self.client.post(reverse('documents:template_use', args=[template.pk]), {'blank-0': 'INV-77', 'blank-1': 'Acme'})
        document = Document.all_companies.get()
        with company_context(self.company):
            self.assertEqual((document.values, document.is_studio), ({'Number': 'INV-77', 'Client': 'Acme'}, True))
        self.client.post(reverse('documents:values', args=[document.pk]), {'v-0': 'INV-78', 'v-1': 'Acme'})
        page = self.client.get(reverse('documents:edit', args=[document.pk]))
        self.assertContains(page, 'INV-78')
        self.assertNotContains(page, reverse('documents:docx', args=[document.pk]))
        self.assertEqual(self.client.get(reverse('documents:docx', args=[document.pk])).status_code, 302)
        response = self.client.get(reverse('documents:pdf', args=[document.pk]))
        self.assertEqual(response.status_code, 200)
        with pymupdf.open(stream=response.content, filetype='pdf') as pdf:
            text = pdf[0].get_text()
            self.assertEqual(len(pdf), 1)
            self.assertAlmostEqual(pdf[0].rect.width, 595, delta=2)
        self.assertIn('INV-78', text)
        self.assertNotIn('{{', text)
        self.assertEqual(self.client.get(reverse('documents:template_pdf', args=[template.pk])).status_code, 200)

    def test_the_ai_fill_of_a_studio_template_keeps_the_design_and_the_values(self):
        from apps.documents import generate
        self.design()
        template = DocumentTemplate.all_companies.get()
        answer = {'values': [{'name': 'Number', 'value': 'A-1'}, {'name': 'Client', 'value': 'Acme'}]}
        with company_context(self.company), mock.patch.object(generate, '_call', return_value=answer):
            document = Document(company=self.company, language='en', title='x', include_qr=True)
            generate.fill_design(None, document, template, self.company, 'invoice for Acme')
            self.assertEqual((document.studio, document.values['Client'], document.include_qr), (FORM_BODY, 'Acme', False))
            generate.rewrite_values(None, document, 'same')
            self.assertEqual(document.values['Number'], 'A-1')


class AIDesignsFollowTheIdentityTests(TestCase):
    """Documents and e-mail templates the AI designs are told the company's colours, fonts and studio designs."""

    def setUp(self):
        self.company = make_company('Ref Co')
        self.company.accent_color = '#ABCDEF'
        self.company.save()
        self.other = make_company('Other Ref Co')
        self.user = make_user('ref@example.com', self.company)
        self.client.force_login(self.user)

    def briefs(self, company):
        from apps.documents import generate as documents
        from apps.mail import generate as mail
        with company_context(company):
            return documents._identity_brief(company, 'en'), mail.brief(company, 'en', 'classic')

    def test_the_studio_designs_are_the_reference_and_only_the_company_own(self):
        for text in self.briefs(self.company):
            self.assertIn('#ABCDEF', text)
            self.assertNotIn('studio designs', text)
        body = ('<section data-piece="letterhead"><div class="ribbon-mark">{{logo}}</div>'
                '<img src="data:image/png;base64,AAAA"></section>')
        BrandAsset.all_companies.create(company=self.company, element='letterhead', status=BrandAsset.DONE, design={'body': body})
        for text in self.briefs(self.company):
            self.assertIn('ribbon-mark', text)
            self.assertNotIn('base64', text)
            self.assertNotIn('{{logo}}', text)
        for text in self.briefs(self.other):
            self.assertNotIn('ribbon-mark', text)
        self.assertTrue(self.client.get(reverse('mail:template_new')).context['from_studio'])

    def test_the_reference_stays_small(self):
        for element in ('letterhead', 'business_card', 'envelope'):
            BrandAsset.all_companies.create(company=self.company, element=element, status=BrandAsset.DONE, design={'body': 'x' * 90000})
        with company_context(self.company):
            self.assertLessEqual(len(inuse.design_reference(self.company)), 2 * inuse.REFERENCE_CHARS + 1)


class StudioDeckTests(TestCase):
    """A presentation is drawn on the studio's template: its backgrounds behind the library's slides, in both directions."""

    DECK = {'title': 'Plan', 'slides': [
        {'layout': 'title', 'title': 'Our plan', 'subtitle': 'Next year', 'notes': ''},
        {'layout': 'bullets', 'title': 'What we do', 'bullets': ['One thing', 'Another thing'], 'notes': ''},
        {'layout': 'section', 'title': 'Money', 'subtitle': '', 'notes': ''},
        {'layout': 'table', 'title': 'Figures', 'columns': ['a', 'b'], 'rows': [['1', '2']], 'notes': ''},
        {'layout': 'closing', 'title': 'Thank you', 'text': 'Say yes', 'notes': ''}]}

    def art(self, content=(250, 250, 250)):
        def picture(color):
            out = io.BytesIO()
            Image.new('RGB', (960, 540), color).save(out, 'PNG')
            return out.getvalue()
        return {'slide-cover': picture((10, 20, 60)), 'slide-section': picture((10, 20, 60)),
                'slide-content': picture(content), 'slide-closing': picture((10, 20, 60))}

    def test_every_slide_stands_on_the_company_background(self):
        art = self.art()
        for language in ('ar', 'en'):
            files = studio_deck.render(self.DECK, language=language, identity={'name': 'X', 'primary': '#112233'}, author='X', art=art)
            deck = Presentation(io.BytesIO(files['pptx']))
            self.assertEqual(len(deck.slides), 5)
            for slide in deck.slides:
                first = list(slide.shapes)[0]
                self.assertEqual((first.shape_type, first.width), (13, deck.slide_width))
                for shape in list(slide.shapes)[1:]:
                    self.assertLessEqual(shape.top + shape.height, 470 * 12700)
            with pymupdf.open(stream=files['pdf'], filetype='pdf') as pdf:
                self.assertEqual(len(pdf), 5)

    def test_a_dark_content_design_leaves_the_content_slides_readable(self):
        files = studio_deck.render(self.DECK, language='en', identity={'name': 'X'}, author='X', art=self.art(content=(5, 5, 5)))
        shapes = list(Presentation(io.BytesIO(files['pptx'])).slides[1].shapes)
        self.assertNotEqual(shapes[0].shape_type, 13)

    def test_the_first_template_is_used_and_a_newer_one_asks(self):
        company = make_company('Deck Co')
        user = make_user('deck@example.com', company)
        made = []
        for _n in range(2):
            asset = BrandAsset.all_companies.create(company=company, element='deck_template', status=BrandAsset.DONE)
            with company_context(company):
                for name, data in self.art().items():
                    f = BrandFile(company=company, asset=asset, name=f'{name}.png', size=len(data))
                    f.file.save(f.name, ContentFile(data), save=False)
                    f.save()
                inuse.adopt_first(asset, company)
            made.append(asset)
        with company_context(company):
            self.assertEqual(inuse.current(company, 'deck_template').pk, made[0].pk)
            self.assertEqual(len(inuse.deck_art(company)), 4)
        self.client.force_login(user)
        self.client.post(reverse('brand:adopt_deck', args=[made[1].pk]))
        with company_context(company):
            self.assertEqual(inuse.current(company, 'deck_template').pk, made[1].pk)


class EnvelopeAndFormPageTests(TestCase):
    def setUp(self):
        self.company = make_company('Post Co')
        self.company.main_language = 'en'
        self.company.primary_color = '#123456'
        self.company.logo.save('l.png', ContentFile(png('black')), save=False)
        self.company.save()

    def test_a_file_jacket_prints_both_covers(self):
        body = ('<section class="piece" data-piece="jacket-front"><img src="{{logo}}">{{Client}}</section>'
                '<section class="piece" data-piece="jacket-back"><img src="{{logo}}">{{Number}}</section>')
        with company_context(self.company):
            out = studio_page.to_pdf(self.company, body, {'Client': 'Acme', 'Number': '12'})
        with pymupdf.open(stream=out, filetype='pdf') as pdf:
            self.assertEqual(len(pdf), 2)
            self.assertIn('Acme', pdf[0].get_text())
            self.assertIn('12', pdf[1].get_text())

    def test_the_public_form_wears_the_company_identity(self):
        from apps.forms.models import Form
        form = Form.all_companies.create(company=self.company, title='Ask', code='abcdefghijkl', audience=Form.PUBLIC)
        from apps.forms.public import _identity
        page = self.client.get(f'/f/{form.code}/')
        self.assertContains(page, '--accent: #123456')
        self.assertContains(page, 'class="vp-logo"')
        found = _identity(self.company)
        self.assertEqual(found['brand_color'], '#123456')
        self.assertTrue(found['brand_logo'].startswith('data:image/png;base64,'))
        self.company.primary_color = '#FFFF99'                      # white text would not read on it
        self.assertNotIn('brand_color', _identity(self.company))


@override_settings(BRAND_AI_PIECES=True, BRAND_TEMPLATE_SALES=False)
class DesignDirectionTests(TestCase):
    """A weak logo part must not be forced on the stationery, and a piece ordered again is not tied to the rejected try."""

    def setUp(self):
        self.company = make_company('Direction Co')
        self.user = make_user('direction@example.com', self.company)

    def made(self, element, direction, body):
        return BrandAsset.all_companies.create(company=self.company, element=element, tier='standard', status=BrandAsset.DONE,
                                               design={'body': body, 'direction': direction})

    def family(self, element, style=''):
        asset = BrandAsset.all_companies.create(company=self.company, element=element, tier='standard',
                                                design={'style': style} if style else {})
        with company_context(self.company):
            return service.family_of(self.company, asset)

    def test_a_piece_ordered_again_takes_a_new_direction(self):
        self.made('letterhead', 'logo', 'OLD-ARROW')
        self.made('business_card', 'logo', 'CARD-ARROW')
        self.assertEqual(self.family('letterhead'), ('', ['logo']))

    def test_another_piece_keeps_the_family_unless_another_style_is_chosen(self):
        self.made('letterhead', 'logo', 'LETTER')
        self.assertEqual(self.family('envelope')[0], 'LETTER')
        self.assertEqual(self.family('invoice', 'minimal')[0], '')

    def test_the_chosen_style_and_the_tried_ones_reach_the_designer(self):
        out = io.BytesIO()
        Image.new('RGBA', (20, 20), (0, 0, 0, 255)).save(out, 'PNG')
        asked = []
        reply = 'DIRECTION: geometry - clean\n```html\n<section class="piece" data-piece="letterhead"></section>\n```'

        def chat(system, content, max_tokens):
            asked.append(content[-1]['text'])
            return reply, 10, 10
        run = lambda **kw: designer.design(chat, {}, out.getvalue(), 5, names=('letterhead',), rounds=0, log=lambda *a: None,
                                           renderer=lambda html: ({'letterhead': png()}, {'letterhead': ''}, []), **kw)
        with mock.patch.object(designer, 'writing_area_problems', return_value=[]):
            self.assertEqual(run(style='minimal')['direction'], 'geometry')
            run(tried=['logo'])
        self.assertIn('chose the direction "minimal"', asked[0])
        self.assertIn('clearly different', asked[1])

    def test_the_order_keeps_the_chosen_style(self):
        self.company.logo.save('l.png', ContentFile(png('black')), save=True)
        self.client.force_login(self.user)
        self.client.post(reverse('brand:create', args=['letterhead']), {'tier': 'standard', 'style': 'geometry'})
        self.assertEqual(BrandAsset.all_companies.get().design, {'style': 'geometry'})


class LearningTests(TestCase):
    def test_the_lessons_reach_the_designer_and_hold_no_empty_file(self):
        from apps.ai.lessons import lessons
        for area in ('design', 'documents', 'marid'):
            self.assertIn('\n- ', lessons(area))
        self.assertEqual(lessons('nothing'), '')

    def test_a_company_taste_is_remembered_and_never_another_company_s(self):
        mine, other = make_company('Taste Co'), make_company('Other Co')
        BrandAsset.all_companies.create(company=mine, element='letterhead', tier='standard', note='calm colours')
        BrandAsset.all_companies.create(company=other, element='letterhead', tier='standard', note='SECRET WISH')
        new = BrandAsset.all_companies.create(company=mine, element='envelope', tier='standard')
        with company_context(mine):
            self.assertEqual(service.taste_of(new), ['calm colours'])


class SheetUseTests(SimpleTestCase):
    """2026-12-22 (owner's photo): the header and footer floated far inside the page, with empty paper outside them. The render
    measures how far the content stands from the edges, and the designer is told."""

    def problems(self, name, css, text='نص', size='4mm'):
        body = (f'<style>.c{{position:absolute;font-size:{size};line-height:1;{css}}}</style><section class="piece" data-piece="{name}" dir="rtl">'
                f'<img src="{{{{logo}}}}" style="position:absolute;top:10mm;right:12mm;width:20mm"><div class="c">{text}</div></section>')
        logo, white = designer.prepare_logo(png('blue'))
        return designer.render(designer.assemble(body, logo, white))[2]

    def test_a_footer_far_from_the_edge_is_named_and_a_good_one_is_not(self):
        self.assertTrue(any('from the bottom edge and empty paper' in p for p in self.problems('letterhead', 'bottom:33mm;right:12mm')))
        self.assertEqual(self.problems('letterhead', 'bottom:8mm;right:12mm'), [])

    def test_tiny_text_and_squeezed_fields_are_named(self):
        self.assertTrue(any('too small to read' in p for p in self.problems('letterhead', 'bottom:8mm;right:12mm', size='2mm')))
        self.assertTrue(any('hold no field' in p for p in self.problems('receipt', 'bottom:10mm;right:12mm')))

    def test_the_web_address_is_printed_without_its_scheme(self):
        from types import SimpleNamespace
        company = SimpleNamespace(main_language='ar', name_for=lambda l: 'x', name='x', phone='', official_email='', email='', website='https://www.example.com/',
                                  address_for=lambda l: '', currency='', cr_number='', tax_number='')
        self.assertEqual(designer.facts_of(company)['website'], 'example.com')
