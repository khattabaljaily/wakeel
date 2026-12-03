"""`record(request, action, target, **detail)`: write one audit event for the active company."""
import ipaddress
import logging

from django.conf import settings

from .models import AuditEvent

logger = logging.getLogger(__name__)


def client_ip(request):
    """The visitor's address. Behind our proxy (Cloudflare and Nginx) every request comes from the proxy, so the real address is
    read from the header the proxy sets (settings.CLIENT_IP_HEADER, e.g. "CF-Connecting-IP"). Without a proxy that header could
    be forged by the visitor, so it is read only when secrets.json names it."""
    header = getattr(settings, 'CLIENT_IP_HEADER', '')
    if header:
        value = request.META.get('HTTP_' + header.upper().replace('-', '_'), '').split(',')[0].strip()
        if _is_ip(value):
            return value
    elif getattr(settings, 'USE_X_FORWARDED_HOST', False):      # the older switch, still honoured
        forwarded = request.META.get('HTTP_CF_CONNECTING_IP') or request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0]
        if _is_ip(forwarded.strip()):
            return forwarded.strip()
    return request.META.get('REMOTE_ADDR') or None


def _is_ip(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def record(request, action, target='', company=None, **detail):
    """Never raises: the log must not break the action it describes."""
    try:
        user = request.user if request.user.is_authenticated else None
        AuditEvent.all_companies.create(
            company=company or request.company, user=user, user_email=getattr(user, 'email', '') or '',
            action=action, target=str(target)[:200], detail=detail, ip=client_ip(request))
    except Exception:
        logger.exception('Could not write the audit event %s', action)
