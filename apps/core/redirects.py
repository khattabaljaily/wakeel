"""Where to go after an action: the page the person came from (`next`), only when it is a page of this site. A link that sends a
signed-in person to another site after a click is how phishing pages borrow a trusted address (Khattab Test KT-09)."""
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme


def safe_next(request, default, *args):
    target = request.POST.get('next') or request.GET.get('next') or ''
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(target)
    return redirect(default, *args)
