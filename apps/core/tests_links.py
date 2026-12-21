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
