"""A refused payment becomes a clear answer, wherever the paid action was started: a 402 with the message for the pages
that ask with JSON (the API), a message and the wallet page for the others."""
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse
from django.utils.translation import gettext as _

from . import catalog
from .charging import InsufficientCredits, PriceChanged


def refusal_message(exc) -> str:
    if isinstance(exc, PriceChanged):
        return _('The price changed to %(now)s (you were shown %(shown)s). Nothing was charged: check it and try again.') % {
            'now': catalog.money(exc.now), 'shown': catalog.money(exc.shown)}
    if getattr(exc, 'code', '') == 'budget_exhausted':
        return _('This service is paused for now and will be back soon. Nothing was charged.')
    if getattr(exc, 'code', '') == 'rate_limited':
        return _('Too many requests in a short time. Wait a little and try again. Nothing was charged.')
    return _('Your balance is not enough: this needs %(cost)s and your balance is %(balance)s. Top up to continue.') % {
        'cost': catalog.money(exc.cost), 'balance': catalog.money(exc.balance)}


class PaymentRefusedMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not isinstance(exception, (InsufficientCredits, PriceChanged)):
            return None
        text = refusal_message(exception)
        wallet_url = reverse('credits:wallet')
        if request.path.startswith('/api/') or request.headers.get('x-requested-with') == 'XMLHttpRequest' \
                or 'application/json' in request.headers.get('accept', ''):
            body = {'error': text, 'code': getattr(exception, 'code', 'price_changed'), 'wallet_url': wallet_url}
            if isinstance(exception, InsufficientCredits):
                body.update(needed=exception.cost, balance=exception.balance)
            else:
                body.update(shown=exception.shown, now=exception.now)
            return JsonResponse(body, status=402)
        if isinstance(exception, InsufficientCredits) and exception.code == 'insufficient_credits':
            # Only the price travels: the wallet page words the shortage from the balance it is showing, so the two figures
            # can never disagree (a stored message kept the balance of the moment it was refused).
            return redirect(f'{wallet_url}?need={exception.cost}')
        messages.error(request, text)
        back = request.META.get('HTTP_REFERER') or ''
        if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            back = wallet_url                       # only a page of this site (KT-09 family, second reviewer 2026-12-04)
        return redirect(wallet_url if isinstance(exception, InsufficientCredits) else back)
