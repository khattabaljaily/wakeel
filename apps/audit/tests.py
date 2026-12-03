from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.companies.models import Company, Membership
from apps.core.tenancy import company_context

from . import log
from .models import AuditEvent


class Base(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name='Alpha', industry='x', country='Qatar')
        self.owner = self.member('owner@example.com', 'owner')
        self.admin = self.member('admin@example.com', 'admin')
        self.editor = self.member('editor@example.com', 'editor')
        self.viewer = self.member('viewer@example.com', 'viewer')
        self.client.force_login(self.owner)

    def member(self, email, role, company=None):
        user = User.objects.create_user(email, email, 'a-Strong-pass-77')
        Membership.objects.create(company=company or self.company, user=user, role=role)
        return user

    def events(self, action=None):
        rows = AuditEvent.all_companies.filter(company=self.company)
        return rows.filter(action=action) if action else rows


class AuditLogTests(Base):
    def test_an_event_is_never_changed_or_deleted(self):
        event = AuditEvent.all_companies.create(company=self.company, action='x', target='t')
        event.target = 'changed'
        with self.assertRaises(PermissionError):
            event.save()
        with self.assertRaises(PermissionError):
            event.delete()
        self.assertEqual(AuditEvent.all_companies.get(pk=event.pk).target, 't')

    def test_record_keeps_who_and_from_where_and_never_raises(self):
        request = RequestFactory().get('/', REMOTE_ADDR='203.0.113.9')
        request.user, request.company = self.owner, self.company
        log.record(request, 'document.opened', 'Letter', replaced=True)
        event = self.events().get()
        self.assertEqual((event.user_email, event.ip, event.detail), ('owner@example.com', '203.0.113.9', {'replaced': True}))
        request.company = None
        log.record(request, 'document.opened', 'Letter')            # no company: logged as an error, not raised
        self.assertEqual(self.events().count(), 1)

    def test_a_forged_forwarding_header_is_not_trusted_without_a_proxy(self):
        request = RequestFactory().get('/', REMOTE_ADDR='198.51.100.1', HTTP_X_FORWARDED_FOR='1.2.3.4')
        self.assertEqual(log.client_ip(request), '198.51.100.1')
        with override_settings(USE_X_FORWARDED_HOST=True):
            self.assertEqual(log.client_ip(request), '1.2.3.4')

    def test_only_owners_and_admins_read_the_log_and_only_their_own_company(self):
        AuditEvent.all_companies.create(company=self.company, action='document.opened', target='Letter', user_email='o@example.com')
        beta = Company.objects.create(name='Beta', industry='x', country='Qatar')
        AuditEvent.all_companies.create(company=beta, action='document.opened', target='beta-letter')
        url = reverse('audit:activity')
        for user, status in ((self.owner, 200), (self.admin, 200), (self.editor, 403), (self.viewer, 403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, status, user.email)
        self.client.force_login(self.owner)
        self.client.cookies['wakeel_lang'] = 'en'
        page = self.client.get(url).content.decode()
        self.assertIn('Opened the text of a document', page)
        self.assertNotIn('beta-letter', page)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)


class ClientIpBehindProxyTests(TestCase):
    """Khattab Test KT-04: behind the proxy the visitor's own address is used, so one visitor's tries never block another."""

    def test_header_named_in_settings_is_the_address(self):
        from django.test import RequestFactory, override_settings
        from .log import client_ip
        request = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', HTTP_CF_CONNECTING_IP='203.0.113.7')
        self.assertEqual(client_ip(request), '127.0.0.1')               # no proxy configured: the header is not trusted
        with override_settings(CLIENT_IP_HEADER='CF-Connecting-IP'):
            self.assertEqual(client_ip(request), '203.0.113.7')
            bad = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', HTTP_CF_CONNECTING_IP='not-an-ip')
            self.assertEqual(client_ip(bad), '127.0.0.1')

    def test_shared_link_brake_is_per_visitor_behind_the_proxy(self):
        from django.core.cache import caches
        from django.test import override_settings
        from apps.core import throttle
        from django.test import RequestFactory
        caches['counters'].clear()
        with override_settings(CLIENT_IP_HEADER='CF-Connecting-IP'):
            attacker = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', HTTP_CF_CONNECTING_IP='203.0.113.66')
            visitor = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', HTTP_CF_CONNECTING_IP='203.0.113.77')
            for _ in range(10):
                throttle.over(attacker, 'share', (5, 60))
            self.assertTrue(throttle.over(attacker, 'share', (5, 60)))
            self.assertFalse(throttle.over(visitor, 'share', (5, 60)))


class EveryDeleteIsLoggedTests(TestCase):
    """Khattab Test KT-05: every view that deletes something of a company writes it to the activity log."""

    def test_each_delete_view_records_an_audit_event(self):
        import glob
        import re
        missing = []
        for path in sorted(glob.glob('apps/*/views.py') + ['apps/identity/letterheads.py']):
            src = open(path, encoding='utf-8').read()
            for m in re.finditer(r'\ndef ((?!_)\w*delete\w*)\(request[^\n]*\n(.*?)(?=\n(?:@|def |class )|\Z)', src, re.S):
                name, body = m.groups()
                if path.startswith(('apps/accounts/', 'apps/ops/', 'apps/notes/')) or name == 'delete_company':
                    continue            # the account itself, the platform console (its own log), personal notes (private to their
                                        # writer), and the company itself (its log goes with it; the server log keeps the line)
                if 'audit' not in body and 'AuditEvent' not in body:
                    missing.append(f'{path}:{name}')
        self.assertEqual(missing, [])
