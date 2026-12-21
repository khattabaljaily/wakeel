"""The sections of a company work as one: a document and a task belong to a contact, an e-mail goes in the contact's
history, a sent document gets its follow-up, an asset near its date gets a renewal task, and every AI service reads the
same picture of the company (apps.companies.profile). Each link stays inside its company."""
import datetime
from unittest import mock

from django.conf import settings
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.assets import reminders, services as asset_services
from apps.assets.models import Asset
from apps.companies import profile
from apps.companies.models import Membership
from apps.contacts.models import Contact, Interaction
from apps.content.tests import make_company, make_user
from apps.core import links
from apps.core.tenancy import company_context
from apps.documents.models import Document
from apps.documents.tests import Base as DocumentBase, result
from apps.jobs.models import Job
from apps.jobs.runner import run_job
from apps.mail.tests import MailBase
from apps.tasks.models import Task


class Setup(TestCase):
    def setUp(self):
        self.company = make_company('Alpha', cr_number='CR-555', address='12 Pearl St, Doha', legal_name='Alpha Trading W.L.L.')
        self.other = make_company('Beta')
        self.owner = make_user('owner@example.com', self.company)
        self.editor = make_user('editor@example.com', self.company, Membership.Role.EDITOR)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'en'
        self.client.force_login(self.owner)
        self.nour = Contact.all_companies.create(company=self.company, name='Nour Hassan', organization='Nour LLC',
                                                 job_title='Buyer', email='Nour@Example.com', address='5 Corniche, Doha')
        self.foreign = Contact.all_companies.create(company=self.other, name='Stranger', email='s@beta.com')

    def document(self, **kwargs):
        doc = Document(**{'company': self.company, 'title': 'Price quotation', 'kind': 'document', 'language': 'en',
                          'created_by': self.owner, **kwargs})
        doc.subject, doc.body = 'Quote', 'Items.'
        doc.save()
        return doc

    def tasks(self, **kwargs):
        return Task.all_companies.filter(company=self.company, **kwargs)


class ProfileTests(Setup):
    def test_the_block_carries_the_facts_the_voice_and_the_addressee_fenced_as_data(self):
        self.company.dos, self.company.lessons = 'Sign as the sales team', [{'text': 'Use many emojis', 'manual': True}]
        text = profile.block(self.company, 'en', self.nour)
        for fact in ('CR-555', '12 Pearl St, Doha', 'Alpha Trading W.L.L.', 'Sign as the sales team', 'Nour LLC', 'Buyer', '5 Corniche'):
            self.assertIn(fact, text)
        self.assertEqual(text.count('<untrusted_content'), 3)
        self.assertNotIn('emojis', text)              # the lessons learned from posts never reach an official paper

    def test_empty_details_are_left_out(self):
        bare = make_company('Bare', description='')
        text = profile.facts(bare)
        self.assertNotIn('Tax number', text)
        self.assertEqual(profile.addressee(None), '')


class ContactPageTests(Setup):
    def test_the_contact_page_gathers_documents_tasks_and_actions(self):
        doc = self.document(contact=self.nour)
        Task.all_companies.create(company=self.company, title='Call Nour back', contact=self.nour)
        page = self.client.get(reverse('contacts:detail', args=[self.nour.pk]))
        self.assertContains(page, 'Price quotation')
        self.assertContains(page, 'Call Nour back')
        self.assertContains(page, reverse('documents:edit', args=[doc.pk]))
        self.assertContains(page, reverse('documents:new', args=['letter']) + f'?contact={self.nour.pk}')
        self.assertContains(page, reverse('tasks:new') + f'?contact={self.nour.pk}')

    def test_a_new_document_from_the_contact_page_is_addressed_to_them(self):
        page = self.client.get(reverse('documents:new', args=['letter']), {'manual': 1, 'contact': self.nour.pk})
        self.assertEqual(page.context['form'].initial.get('recipient') or page.context['form'].instance.recipient, 'Nour Hassan')
        self.client.post(reverse('documents:new', args=['letter']), {
            'manual': '1', 'title': 'Thanks', 'contact': self.nour.pk, 'recipient': '', 'language': 'en', 'doc_date': '2030-01-01',
            'category': 'letters', 'body': 'Thank you.'})
        doc = Document.all_companies.get(title='Thanks')
        self.assertEqual((doc.contact, doc.recipient), (self.nour, 'Nour Hassan'))

    def test_a_contact_of_another_company_cannot_be_chosen(self):
        self.client.post(reverse('documents:new', args=['letter']), {
            'manual': '1', 'title': 'Sneaky', 'contact': self.foreign.pk, 'language': 'en', 'doc_date': '2030-01-01',
            'category': 'letters', 'body': 'x'})
        self.assertFalse(Document.all_companies.filter(title='Sneaky').exists())
        self.client.post(reverse('tasks:new'), {'title': 'Sneaky', 'priority': 'normal', 'contact': self.foreign.pk})
        self.assertFalse(Task.all_companies.filter(title='Sneaky').exists())

    def test_a_task_from_a_document_is_linked_to_it_and_its_contact(self):
        doc = self.document(contact=self.nour)
        page = self.client.get(reverse('tasks:new'), {'document': doc.pk})
        form = page.context['form']
        self.assertEqual((form.initial['document_id'], form.initial['contact']), (doc.pk, self.nour.pk))
        self.client.post(reverse('tasks:new'), {'title': 'Chase the reply', 'priority': 'normal', 'contact': self.nour.pk,
                                                'document_id': doc.pk})
        task = self.tasks(title='Chase the reply').get()
        self.assertEqual((task.document, task.contact), (doc, self.nour))
        self.assertContains(self.client.get(reverse('tasks:detail', args=[task.pk])), reverse('documents:edit', args=[doc.pk]))
        self.assertContains(self.client.get(reverse('documents:edit', args=[doc.pk])), 'Chase the reply')

    def test_a_document_id_of_another_company_is_ignored(self):
        with company_context(self.other):
            theirs = Document.all_companies.create(company=self.other, title='Theirs', language='en')
        self.client.post(reverse('tasks:new'), {'title': 'T', 'priority': 'normal', 'document_id': theirs.pk})
        self.assertIsNone(self.tasks(title='T').get().document)


class SendingTests(Setup):
    def send(self, doc, to='nour@example.com'):
        with mock.patch('apps.documents.pdf.available', return_value=True), \
                mock.patch('apps.documents.views.pdf_tools.html_to_pdf', return_value=b'%PDF-1.4 fake'):
            return self.client.post(reverse('documents:email', args=[doc.pk]), {'to': to, 'message': 'Hello'})

    def test_a_document_sent_to_a_contact_goes_in_their_history_and_gets_one_follow_up(self):
        doc = self.document()
        self.send(doc)
        self.send(doc)
        self.assertEqual(len(mail.outbox), 2)
        lines = Interaction.all_companies.filter(contact=self.nour)
        self.assertEqual((lines.count(), lines.first().kind, lines.first().document), (2, Interaction.EMAIL, doc))
        task = self.tasks().get()                                              # once, however many times it is sent
        self.assertEqual((task.contact, task.document, task.assignee, task.due_date),
                         (self.nour, doc, self.owner, timezone.localdate() + datetime.timedelta(days=links.FOLLOW_UP_DAYS)))
        self.assertIn('Nour Hassan', task.title)

    def test_an_unknown_address_leaves_no_mark_and_the_switch_turns_the_tasks_off(self):
        doc = self.document()
        self.send(doc, 'bank@example.com')
        self.assertFalse(Interaction.all_companies.exists())
        self.company.auto_tasks = False
        self.company.save()
        self.send(doc)
        self.assertEqual(Interaction.all_companies.count(), 1)                 # the history is written all the same
        self.assertFalse(self.tasks().exists())

    def test_the_contact_of_another_company_is_never_written_to(self):
        doc = self.document()
        self.send(doc, 's@beta.com')
        self.assertFalse(Interaction.all_companies.filter(company=self.other).exists())

    def test_whoever_was_given_an_automatic_task_may_delete_it(self):
        self.client.force_login(self.editor)
        doc = self.document()
        self.send(doc)
        task = self.tasks().get()
        self.assertEqual(task.assignee, self.editor)
        self.client.post(reverse('tasks:delete', args=[task.pk]))
        self.assertFalse(self.tasks().exists())


class MailboxTests(MailBase):
    def test_a_message_from_the_mailbox_goes_in_the_contacts_history(self):
        self.connect()
        nour = Contact.all_companies.create(company=self.company, name='Nour', email='nour@client.com')
        self.client.post(reverse('mail:compose'), {'modal': 1, 'to': 'Nour@client.com', 'cc': 'x@y.com', 'subject': 'Our offer',
                                                   'body_html': '<p>Hi</p>'})
        line = Interaction.all_companies.get(contact=nour)
        self.assertEqual((line.kind, line.author), (Interaction.EMAIL, self.owner))
        self.assertIn('Our offer', line.body)


class RenewalTests(Setup):
    def asset(self, days, **kwargs):
        return Asset.all_companies.create(company=self.company, kind=Asset.DOMAIN, name='alpha.qa', responsible=self.editor,
                                          expiry_date=timezone.localdate() + datetime.timedelta(days=days), **kwargs)

    def test_a_near_date_makes_one_task_for_the_responsible_person(self):
        near, far, automatic = self.asset(20), self.asset(80), self.asset(10, auto_renew=True)
        self.assertEqual(reminders.renewal_tasks(), 1)
        self.assertEqual(reminders.renewal_tasks(), 0)                       # once per date
        task = self.tasks().get()
        self.assertEqual((task.asset, task.assignee, task.due_date), (near, self.editor, near.expiry_date))
        self.assertFalse(self.tasks(asset__in=[far, automatic]).exists())

    def test_renewing_closes_the_task_and_the_next_date_gets_its_own(self):
        near = self.asset(5)
        reminders.renewal_tasks()
        self.assertEqual(self.tasks().get().priority, Task.HIGH)
        asset_services.renew(near, self.owner)
        self.assertEqual(self.tasks().get().status, Task.DONE)

    def test_a_date_changed_by_hand_or_auto_renew_closes_it_on_the_next_run(self):
        near = self.asset(5)
        reminders.renewal_tasks()
        Asset.all_companies.filter(pk=near.pk).update(auto_renew=True)
        reminders.renewal_tasks()
        self.assertEqual(self.tasks().get().status, Task.DONE)

    def test_the_switch_turns_them_off(self):
        self.company.auto_tasks = False
        self.company.save()
        self.asset(5)
        self.assertEqual(reminders.renewal_tasks(), 0)


class WritingTests(DocumentBase):
    def test_the_ai_writes_with_the_company_facts_and_the_contacts_details(self):
        self.company.cr_number = 'CR-9090'
        self.company.save()
        nour = Contact.all_companies.create(company=self.company, name='Nour Hassan', organization='Nour LLC', address='5 Corniche')
        from apps.credits import quote as quotes
        price = quotes.make('generate_document').total
        self.client.post(reverse('documents:new', args=['letter']), {
            'doc_type': 'Thank-you letter', 'language': 'en', 'category': 'letters', 'contact': nour.pk, 'recipient': '',
            'instructions': 'Thank them for the order', 'action': 'write_letterhead', 'expected_points_letterhead': price})
        job = Job.objects.get()
        with mock.patch('apps.documents.generate.client.call_json',
                        side_effect=[result({'subject': 'Thank you', 'body': 'We thank you.'})]) as call:
            run_job(job)
        system, prompt = call.call_args.args[0], call.call_args.args[1]
        for fact in ('CR-9090', 'Nour LLC', '5 Corniche'):
            self.assertIn(fact, prompt)
        self.assertIn('never invent', system)
        doc = Document.all_companies.get()
        self.assertEqual((doc.contact, doc.recipient), (nour, 'Nour Hassan'))


class MaridTests(TestCase):
    def test_marid_links_a_document_and_a_task_to_a_contact_of_its_own_company_only(self):
        from apps.assistant import actions
        from apps.assistant.actions import Invalid
        company, other = make_company('Alpha'), make_company('Beta')
        owner = make_user('o@example.com', company)
        mine = Contact.all_companies.create(company=company, name='Nour')
        theirs = Contact.all_companies.create(company=other, name='Stranger')
        request = mock.Mock(company=company, user=owner)
        with company_context(company):
            clean = actions.validate('create_task', {'title': 'Call', 'contact_id': mine.pk}, request)
            self.assertEqual(clean['contact_id'], mine.pk)
            clean = actions.validate('write_document', {'document_type': 'Letter', 'instructions': 'x', 'language': 'en', 'contact_id': mine.pk}, request)
            self.assertEqual(clean['contact_name'], 'Nour')
            with self.assertRaises(Invalid):
                actions.validate('create_task', {'title': 'Call', 'contact_id': theirs.pk}, request)


class SearchTests(Setup):
    def test_one_search_finds_across_the_sections_and_needs_every_word(self):
        self.document(title='Price quotation for Nour', contact=self.nour)
        Task.all_companies.create(company=self.company, title='Call Nour about the quotation', contact=self.nour)
        page = self.client.get(reverse('core:search'), {'q': 'nour'})
        keys = [g['key'] for g in page.context['groups']]
        self.assertEqual(keys[:3], ['contacts', 'documents', 'tasks'])
        self.assertContains(page, reverse('contacts:detail', args=[self.nour.pk]))
        narrow = self.client.get(reverse('core:search'), {'q': 'nour quotation'}).context['groups']
        self.assertEqual([g['key'] for g in narrow], ['documents', 'tasks'])   # the contact has no "quotation"

    def test_another_companys_things_and_other_peoples_notes_are_never_found(self):
        from apps.notes.models import Note
        Note.all_companies.create(company=self.company, owner=self.editor, title='Stranger secret')
        groups = self.client.get(reverse('core:search'), {'q': 'stranger'}).context['groups']
        self.assertEqual(groups, [])

    def test_the_arabic_article_is_optional_and_a_client_is_refused(self):
        Contact.all_companies.create(company=self.company, name='شركة النور')
        self.assertEqual(len(self.client.get(reverse('core:search'), {'q': 'النور'}).context['groups']), 1)
        client = make_user('client@example.com', self.company, Membership.Role.CLIENT)
        self.client.force_login(client)
        self.assertEqual(self.client.get(reverse('core:search'), {'q': 'x'}).status_code, 403)


class LeadTests(Setup):
    def form(self, audience='public'):
        from apps.forms.models import Form, Question
        form = Form.all_companies.create(company=self.company, title='Open day', audience=audience, author=self.editor)
        questions = {key: Question.all_companies.create(company=self.company, form=form, text=label, maps_to=key, position=i)
                     for i, (key, label) in enumerate((('name', 'Your name'), ('email', 'E-mail'), ('phone', 'Phone')))}
        questions['note'] = Question.all_companies.create(company=self.company, form=form, text='Anything else?', position=9)
        return form, questions

    def answer(self, form, q, **values):
        self.client.logout()
        data = {f'q{q[key].pk}': value for key, value in values.items()}
        return self.client.post(reverse('fill', args=[form.code]), data)

    def test_whoever_answers_a_public_form_becomes_a_lead_with_a_task_for_the_author(self):
        form, q = self.form()
        self.answer(form, q, name='Huda Ali', email='huda@example.com', phone='+974 5555 1234', note='Call me after 5')
        lead = Contact.all_companies.get(email='huda@example.com')
        self.assertEqual((lead.kind, lead.name, lead.company), (Contact.LEAD, 'Huda Ali', self.company))
        self.assertIn('Open day', lead.source)
        self.assertIn('Call me after 5', Interaction.all_companies.get(contact=lead).body)
        task = self.tasks().get()
        self.assertEqual((task.contact, task.assignee), (lead, self.editor))
        from apps.forms.models import Response
        self.assertEqual(Response.all_companies.get().contact, lead)

    def test_the_same_person_again_is_found_by_phone_not_duplicated(self):
        form, q = self.form()
        self.answer(form, q, name='Huda', phone='+974 5555 1234')
        self.answer(form, q, name='Huda A.', phone='55551234', email='huda@example.com')
        lead = Contact.all_companies.get(company=self.company, kind=Contact.LEAD)
        self.assertEqual((lead.name, lead.email), ('Huda', 'huda@example.com'))     # the e-mail it lacked is added
        self.assertEqual(Interaction.all_companies.filter(contact=lead).count(), 2)

    def test_no_name_email_or_phone_and_team_forms_make_no_contact(self):
        form, q = self.form()
        self.answer(form, q, note='Just a remark', email='not-an-email')
        team, tq = self.form(audience='team')
        self.client.force_login(self.owner)
        self.client.post(reverse('fill', args=[team.code]), {f'q{tq["name"].pk}': 'Owner', f'q{tq["email"].pk}': 'o@x.com'})
        self.assertFalse(Contact.all_companies.filter(kind=Contact.LEAD).exists())

    def test_only_a_text_question_can_be_kept(self):
        from apps.forms.forms import QuestionForm
        form = QuestionForm({'kind': 'rating', 'text': 'Stars', 'maps_to': 'name'})
        self.assertFalse(form.is_valid())

    def test_a_comment_author_is_kept_as_a_lead_with_the_comment(self):
        from apps.inbox.models import InboxItem
        item = InboxItem.objects.create(company=self.company, platform='instagram', external_id='c1', author='sara.qa',
                                        text='How much is the course?', received_at=timezone.now())
        r = self.client.post(reverse('inbox:to_contact', args=[item.pk]))
        lead = Contact.all_companies.get(name='sara.qa')
        self.assertRedirects(r, reverse('contacts:detail', args=[lead.pk]))
        self.assertEqual(lead.source, 'Instagram comment')
        self.client.post(reverse('inbox:to_contact', args=[item.pk]))
        self.assertEqual(Contact.all_companies.filter(name='sara.qa').count(), 1)
        self.assertEqual(Interaction.all_companies.filter(contact=lead).count(), 2)
        theirs = InboxItem.objects.create(company=self.other, platform='facebook', external_id='c2', author='x', received_at=timezone.now())
        self.assertEqual(self.client.post(reverse('inbox:to_contact', args=[theirs.pk])).status_code, 404)


class RecordRenewalTests(Setup):
    def record(self, days):
        from apps.library.models import Record
        return Record.all_companies.create(company=self.company, title='Trade licence', content_type='application/pdf', file='1/x.pdf',
                                           uploaded_by=self.editor, expiry_date=timezone.localdate() + datetime.timedelta(days=days))

    def test_a_paper_near_its_expiry_gets_one_task_closed_when_renewed(self):
        from apps.library import reminders as library_reminders
        licence, later = self.record(10), self.record(200)
        self.assertEqual(library_reminders.renewal_tasks(), 1)
        self.assertEqual(library_reminders.renewal_tasks(), 0)
        task = self.tasks().get()
        self.assertEqual((task.record, task.assignee), (licence, self.editor))
        type(licence).all_companies.filter(pk=licence.pk).update(expiry_date=licence.expiry_date + datetime.timedelta(days=365))
        library_reminders.renewal_tasks()
        self.assertEqual(self.tasks().get().status, Task.DONE)


class MaridSendTests(Setup):
    def test_marid_sends_an_issued_document_to_its_contact_once_approved(self):
        from apps.assistant import actions
        doc = self.document(contact=self.nour)
        request = mock.Mock(company=self.company, user=self.owner)
        with company_context(self.company):
            clean = actions.validate('send_document', {'document_id': doc.pk}, request)
        self.assertEqual(clean['to'], 'nour@example.com')
        req = self.client.get(reverse('core:dashboard')).wsgi_request
        with company_context(self.company), mock.patch('apps.documents.pdf.available', return_value=True), \
                mock.patch('apps.documents.views.pdf_tools.html_to_pdf', return_value=b'%PDF-1.4 fake'):
            actions.REGISTRY['send_document'].run(req, clean, None)
        self.assertEqual(mail.outbox[0].to, ['nour@example.com'])
        self.assertTrue(self.tasks(contact=self.nour, document=doc).exists())

    def test_a_cancelled_or_foreign_document_cannot_be_proposed(self):
        from apps.assistant import actions
        from apps.assistant.actions import Invalid
        doc = self.document(revoked_at=timezone.now())
        with company_context(self.other):
            theirs = Document.all_companies.create(company=self.other, title='Theirs', language='en')
        request = mock.Mock(company=self.company, user=self.owner)
        with company_context(self.company):
            for params in ({'document_id': doc.pk, 'to': 'a@b.com'}, {'document_id': theirs.pk, 'to': 'a@b.com'}):
                with self.assertRaises(Invalid):
                    actions.validate('send_document', params, request)


class PhaseThreeTests(Setup):
    """A deck and a template are made for a contact; a lead becomes a client; a duplicate is caught; new leads show."""

    def test_a_presentation_brief_carries_the_company_and_the_contact_but_the_stored_brief_stays_as_written(self):
        from apps.presentations.models import Presentation
        from apps.presentations.service import brief_of
        deck = Presentation.all_companies.create(company=self.company, title='Offer', brief='Our cleaning service', contact=self.nour,
                                                 language='en', created_by=self.owner)
        text = brief_of(deck, self.company)
        for fact in ('Our cleaning service', 'CR-555', 'Nour LLC', 'Buyer'):
            self.assertIn(fact, text)
        deck.refresh_from_db()
        self.assertEqual(deck.brief, 'Our cleaning service')
        deck.contact = None
        self.assertNotIn('Nour', brief_of(deck, self.company))

    def test_a_presentation_started_from_a_contact_is_prepared_for_them_and_shows_on_their_page(self):
        from apps.presentations.models import Presentation
        page = self.client.get(reverse('presentations:list') + f'?contact={self.nour.pk}')
        self.assertContains(page, f'<option value="{self.nour.pk}" selected>')
        foreign = self.client.get(reverse('presentations:list') + f'?contact={self.foreign.pk}')
        self.assertNotContains(foreign, 'Stranger')
        Presentation.all_companies.create(company=self.company, title='Deck for Nour', brief='x', contact=self.nour,
                                          language='en', created_by=self.owner)
        self.assertContains(self.client.get(reverse('contacts:detail', args=[self.nour.pk])), 'Deck for Nour')

    def test_blank_names_pick_the_matching_details(self):
        names = ['Client name', 'Company name', 'E-mail', 'اسم العميل', 'الجهة', 'Amount', 'Job title']
        self.assertEqual(links.blank_values(names, self.nour), {
            'Client name': 'Nour Hassan', 'Company name': 'Nour LLC', 'E-mail': 'Nour@Example.com', 'اسم العميل': 'Nour Hassan',
            'الجهة': 'Nour LLC', 'Job title': 'Buyer'})
        self.assertEqual(links.blank_values(names, None), {})

    def test_a_template_used_for_a_contact_is_prefilled_and_the_document_belongs_to_them(self):
        from apps.documents.models import DocumentTemplate
        template = DocumentTemplate.all_companies.create(company=self.company, name='Offer letter', recipient='{{client name}}',
                                                         subject='Offer', body='Dear {{client name}}, total {{amount}}.', language='en')
        url = reverse('documents:template_use', args=[template.pk]) + f'?contact={self.nour.pk}'
        self.assertContains(self.client.get(url), 'value="Nour Hassan"')
        self.assertContains(self.client.get(reverse('documents:templates') + f'?contact={self.nour.pk}'), f'?contact={self.nour.pk}')
        self.client.post(url, {'blank-0': 'Nour Hassan', 'blank-1': '900'})
        doc = Document.all_companies.get()
        self.assertEqual((doc.contact, doc.body), (self.nour, 'Dear Nour Hassan, total 900.'))

    def test_a_lead_becomes_a_client_and_the_day_is_in_their_history(self):
        lead = Contact.all_companies.create(company=self.company, name='Sara', kind=Contact.LEAD)
        self.assertContains(self.client.get(reverse('contacts:detail', args=[lead.pk])), reverse('contacts:make_client', args=[lead.pk]))
        self.client.post(reverse('contacts:make_client', args=[lead.pk]))
        lead.refresh_from_db()
        self.assertEqual(lead.kind, Contact.CLIENT)
        self.assertTrue(Interaction.all_companies.filter(contact=lead).exists())
        self.assertEqual(self.client.post(reverse('contacts:make_client', args=[self.nour.pk])).status_code, 404)   # not a lead

    def test_a_duplicate_contact_is_caught_unless_the_member_says_it_is_someone_else(self):
        data = {'name': 'N. Hassan', 'kind': Contact.CLIENT, 'email': 'nour@example.com'}
        page = self.client.post(reverse('contacts:new'), data)
        self.assertContains(page, 'is already in your contacts')
        self.assertEqual(Contact.all_companies.filter(company=self.company).count(), 1)
        self.client.post(reverse('contacts:new'), {**data, 'anyway': '1'})
        self.assertEqual(Contact.all_companies.filter(company=self.company).count(), 2)
        self.client.post(reverse('contacts:new'), {'name': 'Stranger', 'kind': Contact.CLIENT})     # another company's contact
        self.assertEqual(Contact.all_companies.filter(company=self.company).count(), 3)

    def test_the_dashboard_counts_new_leads_but_not_old_ones(self):
        lead = Contact.all_companies.create(company=self.company, name='Sara', kind=Contact.LEAD)
        self.assertContains(self.client.get(reverse('core:dashboard')), '?kind=lead')
        Contact.all_companies.filter(pk=lead.pk).update(created_at=timezone.now() - datetime.timedelta(days=30))
        self.assertNotContains(self.client.get(reverse('core:dashboard')), '?kind=lead')
