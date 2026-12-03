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
    """Khattab Test KT-01: password guessing is braked per account and per address, and the owner is not locked out for ever."""

    def setUp(self):
        from django.core.cache import caches
        caches['counters'].clear()
        self.user = User.objects.create_user(username='g@x.com', email='g@x.com', password='Right-pass-77x')

    def _try(self, password, email='g@x.com', ip='203.0.113.5'):
        return self.client.post(reverse('accounts:login'), {'username': email, 'password': password}, REMOTE_ADDR=ip)

    def test_account_is_braked_after_wrong_tries_even_with_the_right_password(self):
        from .views import LOGIN_PER_ACCOUNT
        for i in range(LOGIN_PER_ACCOUNT[0]):
            self.assertEqual(self._try(f'wrong-{i}').status_code, 200)
        response = self._try('Right-pass-77x')
        self.assertEqual(response.status_code, 429)
        self.assertNotIn('_auth_user_id', self.client.session)
        # from another address too: the brake is on the account
        self.assertEqual(self._try('Right-pass-77x', ip='198.51.100.9').status_code, 429)

    def test_the_brake_opens_when_the_window_passes(self):
        from django.core.cache import caches
        from .views import LOGIN_PER_ACCOUNT
        for i in range(LOGIN_PER_ACCOUNT[0]):
            self._try(f'wrong-{i}')
        caches['counters'].clear()                                  # the window has passed
        self.assertEqual(self._try('Right-pass-77x').status_code, 302)

    def test_success_clears_the_account_count(self):
        from .views import LOGIN_PER_ACCOUNT
        for i in range(LOGIN_PER_ACCOUNT[0] - 1):
            self._try(f'wrong-{i}')
        self.assertEqual(self._try('Right-pass-77x').status_code, 302)
        self.client.logout()
        for i in range(LOGIN_PER_ACCOUNT[0] - 1):
            self._try(f'again-{i}')
        self.assertEqual(self._try('Right-pass-77x').status_code, 302)

    def test_one_address_guessing_many_accounts_is_braked(self):
        from .views import LOGIN_PER_ADDRESS
        for i in range(LOGIN_PER_ADDRESS[0]):
            self._try('x', email=f'u{i}@x.com')
        self.assertEqual(self._try('Right-pass-77x').status_code, 429)
        self.assertEqual(self._try('Right-pass-77x', ip='198.51.100.9').status_code, 302)

    def test_reset_mail_cannot_flood_a_mailbox(self):
        from .views import RESETS_PER_HOUR
        for _ in range(RESETS_PER_HOUR[0] + 3):
            response = self.client.post(reverse('accounts:password_reset'), {'email': 'g@x.com'})
            self.assertRedirects(response, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), RESETS_PER_HOUR[0])
