"""The client portal: what a contact of the company sees through their private link (apps.sharing.models.ClientPortal).
No sign-in: the link is the key, so it is long and random and stops working on its date or when cancelled. They see only
what is theirs: the approved documents issued for them (not cancelled) and the finished presentations made for them; they
can approve a document or answer about it, and the company hears of it (apps.core.links.portal_reply). Kept out of search
engines, never cached, never framed by another site."""
import re

from django.core.cache import cache
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core import links, throttle
from apps.core.tenancy import company_context
from apps.documents import pdf as pdf_tools
from apps.documents import views as document_views
from apps.documents.models import Document

from .models import ClientPortal
from .public import PER_IP_MINUTE, _headers

REPLIES_PER_HOUR = (20, 60 * 60)      # per portal: enough for a real client, not for a flood
SIGNATURE_MAX_BYTES = 150 * 1024


def _portal(request, token):
    """The portal if its link works right now, else None (one answer for unknown, expired and cancelled links)."""
    if throttle.over(request, 'portal', PER_IP_MINUTE):
        raise Http404
    if not 40 <= len(token) <= 43:
        return None
    portal = ClientPortal.all_companies.select_related('company', 'contact').filter(token=token).first()
    return portal if portal is not None and portal.active else None


def _gone(request):
    return _headers(render(request, 'sharing/gone.html', status=404))


def _documents(portal):
    return (Document.all_companies.filter(company=portal.company, contact=portal.contact, status=Document.APPROVED,
                                          revoked_at__isnull=True).order_by('-doc_date', '-pk'))


def _presentations(portal):
    from apps.presentations.models import Presentation
    return Presentation.all_companies.filter(company=portal.company, contact=portal.contact, status=Presentation.DONE).order_by('-created_at')


def _approved_lines():
    """The first line of a portal approval in every interface language (it is written in the company's language)."""
    from django.conf import settings
    from django.utils import translation
    lines = set()
    for code, _name in getattr(settings, 'INTERFACE_LANGUAGES', settings.LANGUAGES):
        with translation.override(code):
            lines.add(_('Approved in the client portal.'))
    return lines


def _answers(portal):
    """What the client last said about each document here: {document id: {'approved': bool, 'text': their words}}."""
    from apps.contacts.models import Interaction
    approved = _approved_lines()
    notes = (Interaction.all_companies.filter(company=portal.company, contact=portal.contact, author__isnull=True,
                                              document__isnull=False).order_by('created_at', 'pk'))
    answers = {}
    for note in notes:
        head, _sep, text = note.body.partition('\n')
        if head in approved or text.strip():            # an approval or an answer (a signature note is neither)
            answers[note.document_id] = {'approved': head in approved, 'text': text.strip()}
    return answers


def _signature_png(data_url):
    """The drawn signature as a checked data URL, or '' when it is not a small, real PNG with some ink on it."""
    import base64
    import io

    from PIL import Image
    prefix = 'data:image/png;base64,'
    if not data_url.startswith(prefix) or len(data_url) > SIGNATURE_MAX_BYTES * 4 // 3 + len(prefix):
        return ''
    try:
        raw = base64.b64decode(data_url[len(prefix):], validate=True)
        image = Image.open(io.BytesIO(raw))
        image.verify()
        image = Image.open(io.BytesIO(raw))
    except Exception:
        return ''
    if image.format != 'PNG' or not (50 <= image.width <= 2000 and 20 <= image.height <= 1000):
        return ''
    alpha = image.convert('RGBA').getchannel('A')
    if alpha.getbbox() is None:                                   # nothing drawn
        return ''
    return prefix + base64.b64encode(raw).decode()


@require_POST
def sign(request, token, pk):
    """The client signs a document: the name typed, the signature drawn, and their consent to sign electronically."""
    from apps.audit.log import client_ip
    from apps.documents.models import DocumentSignature
    portal = _portal(request, token)
    document = _documents(portal).filter(pk=pk).first() if portal else None
    if document is None:
        return _gone(request)
    key = throttle.key('portal-reply', portal.pk)
    if throttle.count(key) >= REPLIES_PER_HOUR[0]:
        return _headers(HttpResponse(_('Too many answers for now. Try again in an hour.'), status=429))
    name = ' '.join((request.POST.get('name') or '').split())[:200]
    image = _signature_png(request.POST.get('signature') or '')
    if len(name) < 2 or not image or request.POST.get('agree') != '1':
        return redirect(reverse('shared:portal', args=[token]) + '?unsigned=1')
    with transaction.atomic():
        # The document row is locked first: two sign requests at the same moment cannot both find it unsigned.
        Document.all_companies.select_for_update().filter(pk=document.pk).first()
        if document.valid_signatures():
            return redirect(reverse('shared:portal', args=[token]) + '?unsigned=1')
        throttle.hit(key, REPLIES_PER_HOUR[1])
        signature = DocumentSignature.all_companies.create(
            company=portal.company, document=document, contact=portal.contact, name=name, image=image,
            fingerprint=document.fingerprint(), ip=client_ip(request), agent=request.META.get('HTTP_USER_AGENT', '')[:200])
    links.portal_signed(portal, signature)
    return redirect(reverse('shared:portal', args=[token]) + '?signed=1')


def open_portal(request, token):
    portal = _portal(request, token)
    if portal is None:
        return _gone(request)
    if portal.last_seen_at is None or (timezone.now() - portal.last_seen_at).total_seconds() > 300:
        ClientPortal.all_companies.filter(pk=portal.pk).update(last_seen_at=timezone.now())
    company = portal.company
    answers = _answers(portal)
    documents = [(d, answers.get(d.pk), d.valid_signatures()) for d in _documents(portal)]
    return _headers(render(request, 'sharing/portal.html', {
        'portal': portal, 'contact': portal.contact, 'company': company.name_for(request.LANGUAGE_CODE),
        'logo': company.logo.url if company.logo else '', 'documents': documents, 'presentations': list(_presentations(portal)),
        'sent': request.GET.get('sent') == '1', 'signed': request.GET.get('signed') == '1',
        'unsigned': request.GET.get('unsigned') == '1'}))


def _pdf_response(content, title, download=False):
    response = HttpResponse(content, content_type='application/pdf')
    name = re.sub(r'[\\/:*?"<>|\r\n]+', ' ', title).strip() or 'document'
    response['Content-Disposition'] = content_disposition_header(download, f'{name}.pdf')
    response['X-Frame-Options'] = 'SAMEORIGIN'
    return _headers(response)


def document_file(request, token, pk):
    portal = _portal(request, token)
    document = _documents(portal).filter(pk=pk).first() if portal else None
    if document is None or not pdf_tools.available():
        raise Http404
    key = f'portal-pdf:{document.pk}:{document.updated_at.timestamp()}'
    content = cache.get(key)
    if content is None:
        request.company = portal.company                  # drawn for the company that issued it
        with company_context(portal.company):
            try:
                content = document_views._make_pdf(request, document, preview=True)
            except pdf_tools.PdfError:
                raise Http404
        cache.set(key, content, 600)
    return _pdf_response(content, document.title, download=request.GET.get('download') == '1')


def presentation_file(request, token, pk, kind):
    portal = _portal(request, token)
    deck = _presentations(portal).filter(pk=pk).first() if portal else None
    if deck is None or kind not in ('pptx', 'pdf'):
        raise Http404
    field = deck.pptx if kind == 'pptx' else deck.preview
    if not field:
        raise Http404
    with field.storage.open(field.name, 'rb') as handle:
        data = handle.read()
    if kind == 'pdf':
        return _pdf_response(data, deck.title, download=request.GET.get('download') == '1')
    from apps.presentations.views import PPTX
    response = HttpResponse(data, content_type=PPTX)
    name = re.sub(r'[\\/:*?"<>|\r\n]+', ' ', deck.title).strip() or 'presentation'
    response['Content-Disposition'] = content_disposition_header(True, f'{name}.pptx')
    return _headers(response)


@require_POST
def reply(request, token, pk):
    portal = _portal(request, token)
    document = _documents(portal).filter(pk=pk).first() if portal else None
    if document is None:
        return _gone(request)
    key = throttle.key('portal-reply', portal.pk)
    if throttle.count(key) >= REPLIES_PER_HOUR[0]:
        return _headers(HttpResponse(_('Too many answers for now. Try again in an hour.'), status=429))
    approved = request.POST.get('action') == 'approve'
    text = (request.POST.get('text') or '').strip()
    if not approved and not text:
        return redirect('shared:portal', token=token)
    throttle.hit(key, REPLIES_PER_HOUR[1])
    links.portal_reply(portal, document, approved, text)
    return redirect(reverse('shared:portal', args=[token]) + '?sent=1')
