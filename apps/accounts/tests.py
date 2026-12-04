import re

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import User


@override_settings(SITE_URL='https://app.wakeel.example')
class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='a@x.com', email='a@x.com', password='OldPass123!x', first_name='أحمد')

    def test_full_reset_flow(self):
        response = self.client.post(reverse('accounts:password_reset'), {'email': 'A@x.com'})
        self.assertRedirects(response, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn('أحمد', body)
        link = re.search(r'https://app\.wakeel\.example(/accounts/password/reset/\S+/)', body).group(1)

        # Django swaps the token for a session marker and redirects to the "set-password" URL.
        form_url = self.client.get(link, follow=True).redirect_chain[-1][0]
        response = self.client.post(form_url, {'new_password1': 'NewPass456!y', 'new_password2': 'NewPass456!y'})
        self.assertRedirects(response, reverse('accounts:password_reset_complete'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NewPass456!y'))

    def test_unknown_email_sends_nothing_but_looks_the_same(self):
        response = self.client.post(reverse('accounts:password_reset'), {'email': 'nobody@x.com'})
        self.assertRedirects(response, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), 0)

    def test_login_page_links_to_reset(self):
        self.assertContains(self.client.get(reverse('accounts:login')), reverse('accounts:password_reset'))


class LoginThrottleTests(TestCase):
    """Khattab Test KT-01 (and the second reviewer, 2026-12-04): password guessing is braked per account and address, per address
    and per account; the brake cannot be dodged with another spelling of the e-mail or through the admin; nobody else can lock the
    owner out for good; and the windows really last as long as they say."""

    def setUp(self):
        from django.core.cache import caches
        caches['counters'].clear()
        self.user = User.objects.create_user(username='g@x.com', email='g@x.com', password='Right-pass-77x')

    def _try(self, password, email='g@x.com', ip='203.0.113.5'):
        return self.client.post(reverse('accounts:login'), {'username': email, 'password': password}, REMOTE_ADDR=ip)

    def test_an_address_guessing_one_account_is_braked_even_with_the_right_password(self):
        from .views import LOGIN_PER_ACCOUNT_ADDRESS
        for i in range(LOGIN_PER_ACCOUNT_ADDRESS[0]):
            self.assertEqual(self._try(f'wrong-{i}').status_code, 200)
        self.assertEqual(self._try('Right-pass-77x').status_code, 429)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_a_stranger_cannot_lock_the_owner_out(self):
        from .views import LOGIN_PER_ACCOUNT_ADDRESS
        for i in range(LOGIN_PER_ACCOUNT_ADDRESS[0] + 3):
            self._try(f'wrong-{i}', ip='198.51.100.66')
        self.assertEqual(self._try('Right-pass-77x', ip='203.0.113.5').status_code, 302)

    def test_another_spelling_of_the_email_is_the_same_account(self):
        from .views import LOGIN_PER_ACCOUNT_ADDRESS
        for i, spelling in enumerate(['G@X.com', ' g@x.com ', 'g@x.COM', 'G@x.com', 'g@X.com', 'g@x.Com', 'G@X.COM', 'g@x.cOm']):
            self._try(f'wrong-{i}', email=spelling)
        self.assertEqual(self._try('Right-pass-77x', email='g@x.com').status_code, 429)
        from .views import _account_of
        self.assertEqual(_account_of('G@X.COM'), _account_of('g@x.com'))

    def test_the_admin_has_no_password_page_of_its_own(self):
        from django.conf import settings
        url = '/' + settings.ADMIN_URL + 'login/'
        response = self.client.post(url, {'username': 'g@x.com', 'password': 'Right-pass-77x'}, REMOTE_ADDR='203.0.113.5')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(reverse('accounts:login')))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_the_brake_opens_when_the_window_passes_and_a_reset_clears_it(self):
        from django.core.cache import caches
        from .views import LOGIN_PER_ACCOUNT_ADDRESS
        for i in range(LOGIN_PER_ACCOUNT_ADDRESS[0]):
            self._try(f'wrong-{i}')
        caches['counters'].clear()                                  # the window has passed
        self.assertEqual(self._try('Right-pass-77x').status_code, 302)
        self.client.logout()
        for i in range(LOGIN_PER_ACCOUNT_ADDRESS[0]):
            self._try(f'again-{i}')
        from django.test import RequestFactory
        from .views import clear_account_brakes
        request = RequestFactory().post('/', REMOTE_ADDR='203.0.113.5')
        clear_account_brakes(request, self.user)                    # what a finished password reset does
        self.assertEqual(self._try('Right-pass-77x').status_code, 302)

    def test_one_address_guessing_many_accounts_is_braked_and_ipv6_counts_per_64(self):
        from .views import LOGIN_PER_ADDRESS
        for i in range(LOGIN_PER_ADDRESS[0]):
            self._try('x', email=f'u{i}@x.com', ip=f'2001:db8:1:2::{i + 1:x}')     # a new address each time, the same /64
        self.assertEqual(self._try('Right-pass-77x', ip='2001:db8:1:2::ffff').status_code, 429)
        self.assertEqual(self._try('Right-pass-77x', ip='2001:db8:9:9::1').status_code, 302)

    def test_reset_mail_cannot_flood_a_mailbox(self):
        from .views import RESETS_PER_HOUR
        for _ in range(RESETS_PER_HOUR[0] + 3):
            response = self.client.post(reverse('accounts:password_reset'), {'email': 'g@x.com'})
            self.assertRedirects(response, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), RESETS_PER_HOUR[0])


class CounterWindowTests(TestCase):
    """The second reviewer, 2026-12-04: the shared file cache reset each count's lifetime to 5 minutes. The real backend is used here."""

    def test_a_window_keeps_its_length_in_the_file_cache(self):
        import tempfile
        import time
        from django.core.cache import caches
        from django.test import override_settings
        from apps.core import throttle
        folder = tempfile.mkdtemp(prefix='kt-counters-')
        with override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
                                       'counters': {'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache', 'LOCATION': folder}}):
            caches['counters'].clear()
            key = throttle.key('window-test', 1)
            for _ in range(5):
                throttle.hit(key, 3600)
            self.assertEqual(throttle.count(key), 5)
            count, ends = caches['counters'].get(key)
            self.assertGreater(ends - time.time(), 3500)          # an hour, not the cache's 5-minute default
            with open(caches['counters']._key_to_file(key), 'rb') as handle:
                import pickle
                self.assertGreater(pickle.load(handle) - time.time(), 3500)   # the file itself lives as long
