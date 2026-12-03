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

from apps.audit.log import client_ip
from apps.core import throttle

from . import approval
from .forms import LoginForm, PasswordResetForm, RegisterForm
from .models import User


# Brakes against guessing passwords: wrong tries are counted per account and per address, and over the limit the form is refused
# (even with the right password) until the window has passed. A successful sign-in clears the account's count.
LOGIN_PER_ACCOUNT = (8, 15 * 60)
LOGIN_PER_ADDRESS = (30, 15 * 60)
RESETS_PER_HOUR = (3, 20)          # per e-mail address, per visitor


def _login_keys(request):
    email = (request.POST.get('username') or '').strip().lower()[:254]
    return throttle.key('login-user', email), throttle.key('login-ip', client_ip(request) or 'none')


class LoginView(auth_views.LoginView):
    template_name = 'accounts/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        account, address = _login_keys(request)
        if throttle.count(account) >= LOGIN_PER_ACCOUNT[0] or throttle.count(address) >= LOGIN_PER_ADDRESS[0]:
            form = self.get_form()
            form._errors, form.cleaned_data = ErrorDict(), {}      # not validated: the password is never checked while blocked
            form.add_error(None, _('محاولات دخول خاطئة كثيرة. انتظر ربع ساعة ثم حاول مرة أخرى، أو استعد كلمة المرور.'))
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        account, address = _login_keys(self.request)
        throttle.hit(account, LOGIN_PER_ACCOUNT[1])
        throttle.hit(address, LOGIN_PER_ADDRESS[1])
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
                or throttle.hit(throttle.key('reset-ip', client_ip(self.request) or 'none'), 3600) > RESETS_PER_HOUR[1]):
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
