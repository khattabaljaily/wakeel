from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.forms.utils import ErrorDict
from django.contrib.auth.decorators import login_required
from django.contrib.auth import views as auth_views
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST
from urllib.parse import urlsplit

from apps.core import throttle

from . import approval
from .forms import LoginForm, PasswordResetForm, RegisterForm
from .models import User


# Brakes against guessing passwords (Khattab Test 2026-12-03, reviewed 2026-12-04):
# - per account AND address: 8 wrong tries in 15 minutes refuse that address for that account, even with the right password. A
#   stranger elsewhere cannot lock the real owner out this way;
# - per address: 30 wrong tries in 15 minutes, whatever accounts were tried (an IPv6 visitor counts per /64);
# - per account from everywhere: 100 in 15 minutes, the cap on an attack spread over many addresses.
# The account is the one the sign-in would find (the same lookup as the backend), so writing its address with other accents or
# letter case is still the same account. A successful sign-in clears its count for that address, and a password reset clears all.
LOGIN_PER_ACCOUNT_ADDRESS = (8, 15 * 60)
LOGIN_PER_ADDRESS = (30, 15 * 60)
LOGIN_PER_ACCOUNT = (100, 15 * 60)
RESETS_PER_HOUR = (3, 20)          # per e-mail address, per visitor


def _account_of(username):
    username = (username or '').strip()[:254]
    user = User.objects.filter(email__iexact=username).only('pk').first() or User.objects.filter(username=username).only('pk').first()
    return f'user{user.pk}' if user else 'unknown:' + username.lower()


def _login_keys(request, username=None):
    account = _account_of(request.POST.get('username') if username is None else username)
    where = throttle.address(request)
    return (throttle.key('login-account-address', account, where), throttle.key('login-ip', where),
            throttle.key('login-account', account))


def clear_account_brakes(request, user):
    """After a password reset the person proved who they are: their account is open again from where they are."""
    pair, _where, account = _login_keys(request, user.email)
    throttle.clear(pair)
    throttle.clear(account)


class LoginView(auth_views.LoginView):
    template_name = 'accounts/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        pair, where, account = _login_keys(request)
        if (throttle.count(pair) >= LOGIN_PER_ACCOUNT_ADDRESS[0] or throttle.count(where) >= LOGIN_PER_ADDRESS[0]
                or throttle.count(account) >= LOGIN_PER_ACCOUNT[0]):
            form = self.get_form()
            form._errors, form.cleaned_data = ErrorDict(), {}      # not validated: the password is never checked while blocked
            form.add_error(None, _('محاولات دخول خاطئة كثيرة. انتظر ربع ساعة ثم حاول مرة أخرى، أو استعد كلمة المرور.'))
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        pair, where, account = _login_keys(self.request)
        throttle.hit(pair, LOGIN_PER_ACCOUNT_ADDRESS[1])
        throttle.hit(where, LOGIN_PER_ADDRESS[1])
        throttle.hit(account, LOGIN_PER_ACCOUNT[1])
        return super().form_invalid(form)

    def form_valid(self, form):
        throttle.clear(_login_keys(self.request)[0])
        return super().form_valid(form)


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = 'accounts/password_change.html'
    success_url = reverse_lazy('core:dashboard')

    def form_valid(self, form):
        messages.success(self.request, _('تم تغيير كلمة المرور.'))
        return super().form_valid(form)


class PasswordResetView(auth_views.PasswordResetView):
    template_name = 'accounts/password_reset.html'
    form_class = PasswordResetForm
    email_template_name = 'accounts/emails/password_reset.txt'
    subject_template_name = 'accounts/emails/password_reset_subject.txt'
    success_url = reverse_lazy('accounts:password_reset_done')

    def form_valid(self, form):
        # A few reset e-mails per address and per visitor an hour, so the form cannot flood anyone's mailbox. The page looks the
        # same either way (it never says whether an account exists).
        email = form.cleaned_data['email'].strip().lower()
        if (throttle.hit(throttle.key('reset-mail', email), 3600) > RESETS_PER_HOUR[0]
                or throttle.hit(throttle.key('reset-ip', throttle.address(self.request)), 3600) > RESETS_PER_HOUR[1]):
            return redirect(self.success_url)
        # Emails link back to the public site address, not whatever host the request came in on.
        site = urlsplit(settings.SITE_URL)
        form.save(
            domain_override=site.netloc, use_https=site.scheme == 'https', request=self.request,
            email_template_name=self.email_template_name, subject_template_name=self.subject_template_name,
            token_generator=self.token_generator, extra_email_context={'site_name': _('وكيل')},
        )
        return redirect(self.success_url)


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = 'accounts/password_reset_confirm.html'
    success_url = reverse_lazy('accounts:password_reset_complete')

    def form_valid(self, form):
        response = super().form_valid(form)
        clear_account_brakes(self.request, form.user)
        return response


def register(request):
    if request.user.is_authenticated:
        return redirect('core:dashboard')
    if not settings.ALLOW_REGISTRATION:
        messages.info(request, _('التسجيل مغلق حالياً.'))
        return redirect('accounts:login')
    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        approval.signed_up(user)  # system admins are emailed
        login(request, user, backend='apps.accounts.backends.EmailOrUsernameBackend')
        return redirect('accounts:pending')
    return render(request, 'accounts/register.html', {'form': form})


@login_required
def pending(request):
    """Shown to a new account until a system admin approves it."""
    if request.user.is_approved or request.user.is_superuser:
        return redirect('core:dashboard')
    return render(request, 'accounts/pending.html')


@login_required
@require_POST
def exit_impersonation(request):
    """Leave a subscriber's workspace entered from the console and return to the system admin account."""
    from apps.ops.views import IMPERSONATOR_KEY

    admin = User.objects.filter(pk=request.session.get(IMPERSONATOR_KEY), is_superuser=True, is_active=True).first()
    if admin is None:
        logout(request)
        return redirect('accounts:login')
    login(request, admin, backend='apps.accounts.backends.EmailOrUsernameBackend')
    return redirect('ops:subscriptions')


@login_required
@require_POST
def email_preferences(request):
    request.user.email_notifications = request.POST.get('email_notifications') == 'on'
    request.user.save(update_fields=['email_notifications'])
    messages.success(request, _('تم تفعيل إشعارات البريد.') if request.user.email_notifications else _('تم إيقاف إشعارات البريد.'))
    return redirect('accounts:password_change')


@login_required
def delete_account(request):
    """Delete the user's account, and the companies they own (with everything in them)."""
    from apps.companies.models import Membership

    owned = [m.company for m in request.user.memberships.select_related('company').filter(role=Membership.Role.OWNER)]
    error = ''
    if request.method == 'POST':
        if request.user.check_password(request.POST.get('password', '')):
            user = request.user
            logout(request)
            user.delete()  # its owned companies go with it (core.signals)
            messages.success(request, _('تم حذف حسابك وكل بياناته نهائياً.'))
            return redirect('core:home')
        error = _('كلمة المرور غير صحيحة.')
    return render(request, 'accounts/delete.html', {'owned': owned, 'error': error})
