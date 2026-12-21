import logging

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone, translation
from django.utils.html import escape
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from apps.audit import log as audit
from apps.audit.models import AuditEvent
from apps.brand import inuse as brand_inuse
from apps.brand.models import BrandKit
from apps.companies.decorators import company_required
from apps.core import links, throttle
from apps.credits.jobs import expected_points
from apps.identity import letterheads
from apps.studio.designs import FONT_FAMILIES
from apps.jobs.models import Job
from apps.library.models import Record
from apps.notifications.services import notify_event, notify_managers_event, who

from . import blanks, generate, jobs, qr, safehtml, studio_page
from . import pdf as pdf_tools
from .forms import AIDocumentForm, DocumentForm
from .models import Document, DocumentTemplate

logger = logging.getLogger(__name__)
member = company_required
editor = company_required(edit=True)
manager = company_required(manage=True)


@member
def issued(request):
    """The log of the documents issued from the templates: type, date, addressee, who wrote it, status. It never shows
    the text: that is opened one document at a time (Open or Print) and each opening is written to the activity log."""
    documents = Document.objects.select_related('created_by')
    category = request.GET.get('cat', '')
    if category in dict(Record.CATEGORIES):
        documents = documents.filter(category=category)
    else:
        category = ''
    status = request.GET.get('status', '')
    if status in dict(Document.STATUSES):
        documents = documents.filter(status=status)
    elif status == 'unpaid':                            # invoices issued and not paid yet
        documents = documents.filter(Document.invoices_q(), status=Document.APPROVED, revoked_at__isnull=True, paid_at__isnull=True)
    else:
        status = ''
    query = (request.GET.get('q') or '').strip()[:100]
    if query:
        documents = documents.filter(Q(title__icontains=query) | Q(doc_type__icontains=query) | Q(recipient__icontains=query))
    page = Paginator(documents, 30).get_page(request.GET.get('page'))
    return render(request, 'documents/issued.html', {
        'page': page, 'cat': category, 'q': query, 'categories': Record.CATEGORIES, 'pdf_available': pdf_tools.available(),
        'status': status, 'statuses': [*Document.STATUSES, ('unpaid', _('Invoices not paid'))]})


def _needs_approval(request):
    """True when the company asks for approval and the writer is not who gives it."""
    return request.company.documents_need_approval and not request.membership.can_manage


def _status_for_new(request):
    return Document.DRAFT if _needs_approval(request) else Document.APPROVED


def _blocked_until_approved(request, document):
    """A response when the document is not yet allowed out (printed, downloaded, sent); None when it is."""
    if document.is_approved or not request.company.documents_need_approval:
        return None
    return render(request, 'documents/not_approved.html', {'document': document}, status=403)


def _log_opened(request, doc):
    """Reading the text of an issued document is written to the activity log (who, when, from where)."""
    audit.record(request, AuditEvent.DOC_OPENED, f'Document {doc.pk}', title=doc.title[:100])


def _log_qr(request, doc, before):
    """Putting the verification QR on a document (or taking it off) is written to the activity log."""
    if doc.include_qr != before:
        audit.record(request, AuditEvent.DOC_QR_CHANGED, f'Document {doc.pk}', title=doc.title[:100], qr=doc.include_qr)


# --- Writing a document ---------------------------------------------------------------------------------------------

def _editor(request, document):
    """The form to type or review a document: a new one typed by hand, or any existing one (also what the AI wrote)."""
    qr_before = document.include_qr
    can_add_qr = request.membership.can_manage          # the QR says the company stands behind the paper: owners and admins
    if request.method == 'POST' and document.pk and document.is_locked:
        messages.error(request, _('This document carries a verification code, so its text is locked: a printed copy may exist. To change it, cancel it and write a new one.'))
        return redirect('documents:edit', pk=document.pk)
    before = (document.subject, document.body) if document.pk else None     # what the AI wrote, to learn from the edit
    form = DocumentForm(request.POST or None, instance=document)
    if request.method == 'POST' and form.is_valid():
        doc = form.save(commit=False)
        doc.company = request.company
        if not can_add_qr:
            doc.include_qr = qr_before
        if doc.is_studio:
            doc.include_qr = False                      # the studio's page has no place for the verification code
        if doc.created_by_id is None:
            doc.created_by = request.user
            doc.status = _status_for_new(request)
        elif _needs_approval(request) and doc.status != Document.DRAFT:
            doc.status = Document.DRAFT                    # a member changed an approved text: it must be approved again
        doc.save()
        _log_qr(request, doc, qr_before)
        if before:
            from apps.companies import corrections
            corrections.record(request.company, doc, *before)
        messages.success(request, _('Saved.'))
        return redirect('documents:edit', pk=doc.pk)
    value_fields = [(i, name, document.values.get(name, '')) for i, name in enumerate(studio_page.names(document.fields_source))] if document.has_fields else []
    quote = jobs.quote_for([generate.FILL_SERVICE if document.has_fields else generate.CONTENT_SERVICE])
    return render(request, 'documents/edit.html', {
        'value_fields': value_fields, 'form': form, 'document': document, 'can_add_qr': can_add_qr,
        'pdf_available': pdf_tools.available(), 'rewrite_quote': quote, 'tools': _insert_tools(),
        'linked_tasks': list(document.tasks.order_by('-created_at')[:6]) if document.pk else [],
        'send_to': _send_to(request, document)})


def _send_to(request, document):
    """The address Marid was asked to send this document to (?send_to=), when it can be sent from here."""
    to = (request.GET.get('send_to') or '').strip()[:254]
    if not to or not document.pk or document.revoked_at or not pdf_tools.available():
        return ''
    try:
        validate_email(to)
    except ValidationError:
        return ''
    return to


def _insert_tools():
    """The buttons above the text of a typed document: what each inserts (the line marks drawn by doc_tags)."""
    label, value, item, qty, amount, option = _('Label'), _('Value'), _('Item'), _('Qty'), _('Amount'), _('Option')
    return [(_('Title'), '## '), (_('Section'), '# '), (_('Bullet'), '- '),
            (_('Form table'), f'{label} | {value}\n{label} | {value}'),
            (_('Items table'), f'{item} | {qty} | {amount}\n---\n{item} | 1 | 0.00'),
            (_('Choices'), f'[ ] {option} [ ] {option}'), (_('Note'), '> ')]


def _find_template(doc_type, language):
    return DocumentTemplate.objects.filter(key=DocumentTemplate.make_key(doc_type), language=language).first()


def _contact_from(request):
    """The contact a new document is for when it is started from the contact's page (?contact=<id>)."""
    from apps.contacts.models import Contact
    value = request.GET.get('contact', '')
    return Contact.objects.filter(pk=int(value)).first() if value.isdigit() else None


def _ai_new(request, kind):
    """Create a document with the AI: only the request is asked (type, category, language, what it should say). The
    company's template of the type is used when there is one; else the member is asked before one is made. The price of
    each action is shown on its own button and is what is charged (`expected_points_*`)."""
    form = AIDocumentForm(request.POST or None, initial={
        'doc_type': (request.GET.get('type') or '')[:200], 'category': request.GET.get('cat'),
        'language': request.GET.get('lang') or request.LANGUAGE_CODE, 'contact': _contact_from(request)})
    needs_template = ''
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        category = data['category'] if data['category'] in dict(Record.CATEGORIES) else Document.DEFAULT_CATEGORY[kind]
        language = data['language'] if data['language'] in dict(settings.LANGUAGES) else request.LANGUAGE_CODE
        doc_type = data['doc_type'].strip()
        template = _find_template(doc_type, language)
        action = request.POST.get('action')
        details = dict(doc_kind=kind, category=category, language=language, doc_type=doc_type, recipient=data['recipient'],
                       contact_id=data['contact'].pk if data.get('contact') else None,
                       instructions=data['instructions'], status=_status_for_new(request))
        if action == 'write_letterhead':
            job = jobs.queue_letterhead(request.company, request.user, expected_points(
                {'expected_points': request.POST.get('expected_points_letterhead')}), **details)
            return redirect('documents:working', pk=job.pk)
        if template is not None and action == 'write':
            job = jobs.queue_write(request.company, request.user, expected_points(request.POST.get('expected_points_write') and
                                                                                   {'expected_points': request.POST['expected_points_write']}),
                                   template, False, **details)
            return redirect('documents:working', pk=job.pk)
        if template is None and action == 'write_new_template':
            job = jobs.queue_write(request.company, request.user, expected_points(
                {'expected_points': request.POST.get('expected_points_template')}), None, True, **details)
            return redirect('documents:working', pk=job.pk)
        if template is None:
            needs_template = doc_type          # ask first: making a template is paid
    language = form['language'].value() or request.LANGUAGE_CODE
    write_quote = jobs.quote_for([generate.FILL_SERVICE])
    first_quote = jobs.quote_for([generate.TEMPLATE_SERVICE, generate.FILL_SERVICE])
    letterhead_quote = jobs.quote_for([generate.CONTENT_SERVICE])
    return render(request, 'documents/ai_new.html', {
        'form': form, 'kind': kind, 'needs_template': needs_template, 'from_studio': bool(brand_inuse.design_reference(request.company)), 'write_quote': write_quote, 'first_quote': first_quote, 'letterhead_quote': letterhead_quote,
        'has_letterhead': bool(request.company.letterhead),
        'template_names': DocumentTemplate.objects.filter(language=language).values_list('name', flat=True)})


@editor
def new(request, kind):
    if kind not in generate.SERVICES:
        return redirect('library:list')
    if request.GET.get('manual') != '1' and request.POST.get('manual') != '1':
        return _ai_new(request, kind)
    category = request.GET.get('cat')
    if category not in dict(Record.CATEGORIES):
        category = Document.DEFAULT_CATEGORY[kind]
    contact = _contact_from(request)
    return _editor(request, Document(kind=kind, category=category, language=request.LANGUAGE_CODE, contact=contact,
                                     recipient=contact.name[:200] if contact else ''))


@editor
def edit(request, pk):
    document = get_object_or_404(Document, pk=pk)
    if request.method == 'GET':
        _log_opened(request, document)
    return _editor(request, document)


@member
def working(request, pk):
    """The page of a paid AI job of this section: it shows the progress and opens the result when the job is done."""
    job = get_object_or_404(Job, pk=pk, company=request.company, kind=Job.Kind.CALL)
    back = request.GET.get('back', '')
    if not (back.startswith('/') and url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()})):
        back = reverse('library:list')                 # only a page of this site: never javascript: or another site
    return render(request, 'documents/working.html', {'job': job, 'back': back})


# --- The page of a document: print, PDF, Word, e-mail ---------------------------------------------------------------

def _chosen_font(company, language, pdf):
    """The font the company chose for its Arabic documents instead of Almohanad: its family, and where the page gets it."""
    if language != 'ar':
        return {}
    kit = BrandKit.objects.for_company(company).first()
    if not kit or kit.document_font not in FONT_FAMILIES:
        return {}
    return {'doc_font': FONT_FAMILIES[kit.document_font], 'doc_font_css': pdf_tools.fonts_css() if pdf else ''}


def _paper_context(request, document, embed=False, pdf=False, company=None):
    """Everything the page of a document needs. With `pdf` the images and the font are embedded as data URIs, so the
    page can be printed to a file without any request back to the app (and shown to a visitor who is not signed in:
    the verification page passes the document's own `company`)."""
    company = company or request.company
    # The addressee and the date above the text: for letters, and for other documents that have an addressee. A form
    # keeps its own header lines in its text.
    show_meta = document.kind == Document.LETTER or (document.kind == Document.GENERAL and bool(document.recipient))
    letterhead = letterheads.for_document(company, document.language)
    designed = safehtml.render_design(document.design, document.values) if document.is_designed else ''
    context = {'designed_html': designed, 'show_meta': show_meta, 'document': document, 'profile': company,
               'company_name': company.name_for(document.language), 'letterhead': letterhead, 'embed': embed, 'heads': company.heads(),
               'signatures': document.valid_signatures() if isinstance(document, Document) else []}   # only those that match the text
    context.update(_chosen_font(company, document.language, pdf))
    if pdf:
        context['pdf'] = True
        context['font_src'] = pdf_tools.font_uri()
        if letterhead:
            context['letterhead'] = {**letterhead, 'src': pdf_tools.file_uri(letterhead['field'])}
        if company.logo and not letterhead:
            context['logo_src'] = pdf_tools.file_uri(company.logo)
    return context


def _verify_block(request, document, context, log):
    """A document with the verification option carries a code and a QR that open the public verification page."""
    if document.is_verifiable:
        code = document.ensure_code()
        context.update(verify_code=code, qr=qr.svg(request.build_absolute_uri(reverse('verify', args=[code]))))
        if log:
            audit.record(request, AuditEvent.DOC_PRINTED_VERIFIABLE, f'Document {document.pk}', title=document.title[:100])


@xframe_options_sameorigin
@member
def print_view(request, pk):
    """The document on the letterhead. With ?embed=1 it is drawn without the toolbar, for the preview pane."""
    document = get_object_or_404(Document, pk=pk)
    embed = request.GET.get('embed') == '1'
    if not embed and (blocked := _blocked_until_approved(request, document)):
        return blocked
    if not embed and request.GET.get('html') != '1' and pdf_tools.available():
        return redirect(reverse('documents:pdf', args=[document.pk]) + '?inline=1')     # the real pages, with the viewer's Print
    if document.is_studio:
        if not pdf_tools.available():
            raise Http404
        return redirect(reverse('documents:pdf', args=[document.pk]) + '?inline=1')
    context = _paper_context(request, document, embed)
    context['pdf_available'] = pdf_tools.available()
    if not embed:
        _log_opened(request, document)
    _verify_block(request, document, context, log=not embed)
    with translation.override(document.language):         # a paper speaks its own language, whatever the screen's
        return render(request, 'documents/print.html', context)


def _make_pdf(request, document, preview=False):
    """The document as PDF bytes. Opening the text and printing a document with a QR are written to the activity log
    (a preview, the pane beside the form, is not: it is the same as the form's own text)."""
    if document.is_studio:
        if not preview:
            _log_opened(request, document)
        return studio_page.to_pdf(request.company, document.studio, document.values)
    context = _paper_context(request, document, pdf=True)
    if not preview:
        _log_opened(request, document)
    _verify_block(request, document, context, log=not preview)
    return _paper_pdf(request, document.language, context)


def _paper_pdf(request, language, context):
    """The page as a PDF; on a letterhead the text is printed alone between its margins and the letterhead laid behind."""
    letterhead = context.get('letterhead')
    context['underlay'] = bool(letterhead)
    with translation.override(language):
        html = render_to_string('documents/print.html', context, request=request)
    content = pdf_tools.html_to_pdf(html)
    return pdf_tools.underlay(content, letterhead['src']) if letterhead else content


def _pdf_name(document):
    return (slugify(document.title, allow_unicode=True) or 'document') + '.pdf'


def _cached_pdf(request, key, make):
    """A PDF kept for ten minutes per company (the page is the same until the document or the letterhead changes)."""
    full = f'{key}:{request.company.pk}'
    content = cache.get(full)
    if content is None:
        content = make()
        cache.set(full, content, 600)
    return content


@xframe_options_sameorigin
@member
def download_pdf(request, pk):
    """The document as a PDF file to keep or send."""
    document = get_object_or_404(Document, pk=pk)
    if not pdf_tools.available():
        raise Http404
    preview = request.GET.get('preview') == '1'                 # the pane beside the form: shown, not downloaded
    if not preview and (blocked := _blocked_until_approved(request, document)):
        return blocked
    try:
        if preview:
            content = _cached_pdf(request, f'pdf-preview:{document.pk}:{document.updated_at.timestamp()}:{document.status}',
                                  lambda: _make_pdf(request, document, preview=True))
        else:
            content = _make_pdf(request, document)
    except pdf_tools.PdfError:
        if preview:
            raise Http404
        messages.error(request, _('The PDF could not be made. Use Preview and print instead.'))
        return redirect('documents:edit', pk=document.pk) if request.membership.can_edit else redirect('documents:issued')
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'{"inline" if preview or request.GET.get("inline") == "1" else "attachment"}; filename="{_pdf_name(document)}"'
    response['X-Frame-Options'] = 'SAMEORIGIN'
    response['Cache-Control'] = 'private, no-store'
    return response


def _docx_bytes(request, document):
    """The document as a Word file to edit: the same page as the PDF (a designed page with its CSS, or the text of the document),
    without the letterhead, which the company's own Word template carries. Opening it is written to the activity log
    like a print."""
    from . import docx_export
    from .templatetags import doc_tags
    with translation.override(document.language):
        if document.is_designed:
            html = safehtml.render_design(document.design, document.values)
        else:
            html = ''
            if document.kind == Document.LETTER or (document.kind == Document.GENERAL and document.recipient):
                html += f'<p dir="auto">{escape(document.addressed_to)}</p><p dir="ltr">{document.doc_date:%Y-%m-%d}</p>' if document.doc_date else f'<p dir="auto">{escape(document.addressed_to)}</p>'
            if document.subject and not doc_tags.has_title(document.body):
                prefix = (_('Subject:') + ' ') if document.kind == Document.LETTER else ''
                html += f'<h2 dir="auto">{escape(prefix + document.subject)}</h2>'
            html += str(doc_tags.document_body(document.body))
            if document.kind == Document.CERTIFICATE and document.doc_date:
                html += f'<p dir="ltr">{document.doc_date:%Y-%m-%d}</p>'
        if document.is_verifiable:
            code = document.ensure_code()
            html += '<p>' + escape(_('Verify this document')) + f': <span dir="ltr">{escape(request.build_absolute_uri(reverse("verify", args=[code])))}</span></p>'
    _log_opened(request, document)
    _verify_block(request, document, {}, log=True)
    return docx_export.build(html, rtl=document.language in ('ar', 'fa'), title=document.title)


@member
def download_docx(request, pk):
    """The document as a Word file."""
    document = get_object_or_404(Document, pk=pk)
    if blocked := _blocked_until_approved(request, document):
        return blocked
    if document.is_studio:
        messages.info(request, _('A studio design is kept exactly as designed, so it is a PDF only.'))
        return redirect('documents:edit', pk=document.pk)
    response = HttpResponse(_docx_bytes(request, document),
                            content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    response['Content-Disposition'] = f'attachment; filename="{_pdf_name(document)[:-4]}.docx"'
    response['Cache-Control'] = 'private, no-store'
    return response


EMAILS_PER_HOUR = 10


def send_by_email(request, document, to, note=''):
    """Send the document as a PDF to `to` with a short note, from Wakeel with the member as the reply address; logged, and
    written in the history of the contact it went to (apps.core.links). Returns '' when sent, else what went wrong. Used by
    the page and by Marid's approved card, so both obey the same rules (approval, revocation, the hourly brake)."""
    if document.revoked_at or (request.company.documents_need_approval and not document.is_approved):
        return _('“%(title)s” is not approved yet, so it cannot be sent.') % {'title': document.title}
    try:
        validate_email(to)
    except ValidationError:
        return _('Enter a valid e-mail address.')
    if not pdf_tools.available():
        return _('PDF files cannot be made on this server right now, so documents cannot be attached.')
    if throttle.hit(throttle.key('doc-mail', request.user.pk), 3600) > EMAILS_PER_HOUR:
        return _('You have sent many documents in the last hour. Try again later.')
    try:
        content = _make_pdf(request, document)
    except pdf_tools.PdfError:
        return _('The PDF could not be made. Use Preview and print instead.')
    company = request.company.name_for(document.language)
    with translation.override(document.language):
        subject = _('%(company)s: %(title)s') % {'company': company, 'title': document.title}
        body = (note + '\n\n' if note else '') + _('The document is attached as a PDF file.') + f'\n\n{company}'
    mail = EmailMessage(subject, body, to=[to], reply_to=[request.user.email])
    mail.attach(_pdf_name(document), content, 'application/pdf')
    try:
        mail.send()
    except Exception:
        logger.warning('Could not e-mail document %s', document.pk, exc_info=True)
        return _('The e-mail could not be sent. Try again later.')
    audit.record(request, AuditEvent.DOC_EMAILED, f'Document {document.pk}', title=document.title[:100], to=to)
    links.send_document(request.company, request.user, document, [to])
    return ''


@editor
@require_POST
def to_invoice(request, pk):
    """An invoice made from a quotation (or any document with items): the same text, addressee and contact, as a new
    document to review. It remembers the quotation, and the quotation's page links to it."""
    source = get_object_or_404(Document, pk=pk)
    if source.revoked_at or source.is_invoice:
        raise Http404
    with translation.override(source.language):
        doc_type = _('Invoice')
    invoice = Document(company=request.company, kind=Document.GENERAL, category='finance', language=source.language, doc_type=doc_type,
                       title=f'{doc_type} · {source.title}'[:200], recipient=source.recipient, contact=source.contact, origin=source,
                       created_by=request.user, status=_status_for_new(request))
    invoice.subject, invoice.body = source.subject, source.body
    if source.has_fields:
        invoice.design, invoice.values, invoice.studio = source.design, source.values, source.studio
    invoice.save()
    audit.record(request, AuditEvent.DOC_INVOICED, f'Document {invoice.pk}', title=invoice.title[:100], origin=source.pk)
    messages.success(request, _('The invoice was made from “%(title)s”. Check the items, the amounts and the invoice number, then issue it.')
                     % {'title': source.title})
    return redirect('documents:edit', pk=invoice.pk)


@editor
@require_POST
def mark_paid(request, pk):
    """An invoice paid (or not paid after all). The contact's history says so."""
    document = get_object_or_404(Document, pk=pk)
    if not document.is_invoice or document.revoked_at:
        raise Http404
    paid = request.POST.get('paid') == '1'
    with transaction.atomic():
        # Locked and read again: a second click (or a colleague at the same moment) finds it already so and changes nothing,
        # so the payment date and the history keep the first answer.
        current = Document.objects.select_for_update().get(pk=document.pk)
        if bool(current.paid_at) == paid:
            messages.info(request, _('It was already marked as paid.') if paid else _('It was already marked as not paid.'))
            return redirect('documents:edit', pk=document.pk)
        document.paid_at = timezone.now() if paid else None
        document.save(update_fields=['paid_at'])
        if document.contact_id:          # the contact's history says it both ways, so it never shows a payment taken back
            from apps.contacts.models import Interaction
            body = _('Paid: %(title)s') if paid else _('Marked as not paid after all: %(title)s')
            Interaction.objects.create(company=request.company, contact=document.contact, kind=Interaction.NOTE, author=request.user,
                                       document=document, body=body % {'title': document.title})
    audit.record(request, AuditEvent.DOC_PAID if paid else AuditEvent.DOC_UNPAID, f'Document {document.pk}', title=document.title[:100])
    messages.success(request, _('Marked as paid.') if paid else _('Marked as not paid.'))
    return redirect('documents:edit', pk=document.pk)


@editor
@require_POST
def email_document(request, pk):
    """Send the document as a PDF to an address (the member's choice), with a short message."""
    document = get_object_or_404(Document, pk=pk)
    if blocked := _blocked_until_approved(request, document):
        return blocked
    to = (request.POST.get('to') or '').strip()
    if not pdf_tools.available():
        raise Http404
    problem = send_by_email(request, document, to, (request.POST.get('message') or '').strip()[:1000])
    if problem:
        messages.error(request, problem)
    else:
        messages.success(request, _('The document was sent to %(to)s.') % {'to': to})
    return redirect('documents:edit', pk=document.pk)


@manager
@require_POST
def delete(request, pk):
    """A document that was never issued (a draft, one waiting or refused): owners and administrators. An issued one is cancelled."""
    document = get_object_or_404(Document, pk=pk)
    if document.is_issued:
        messages.error(request, _('An issued document is not deleted: cancel it instead, so whoever holds it can still check it.'))
        return redirect('documents:edit', pk=document.pk)
    audit.record(request, AuditEvent.DOC_DELETED, f'Document {document.pk}', title=document.title[:100], status=document.status)
    document.delete()
    messages.success(request, _('Deleted.'))
    return redirect('documents:issued')


@manager
@require_POST
def revoke(request, pk):
    """Cancel a document that was issued (the owner or an admin), or reinstate it. The QR keeps working but says so."""
    document = get_object_or_404(Document, pk=pk)
    if request.POST.get('undo'):
        document.revoked_at = None
        event, message = AuditEvent.DOC_REINSTATED, _('The document is valid again.')
    else:
        document.revoked_at = document.revoked_at or timezone.now()
        event, message = AuditEvent.DOC_REVOKED, _('The document was cancelled. Its verification page now says so.')
    document.save(update_fields=['revoked_at'])
    audit.record(request, event, f'Document {document.pk}', title=document.title[:100])
    messages.success(request, message)
    return redirect('documents:edit', pk=document.pk)


# --- Revising a written document (paid), the blanks of a designed one ----------------------------------------------------

@editor
@require_POST
def rewrite(request, pk):
    """Ask the AI to revise the saved text as told (the writing price, shown on the button and charged as shown)."""
    document = get_object_or_404(Document, pk=pk)
    if document.is_locked:
        messages.error(request, _('This document carries a verification code, so its text is locked: a printed copy may exist. To change it, cancel it and write a new one.'))
        return redirect('documents:edit', pk=document.pk)
    notes = (request.POST.get('notes') or '').strip()
    if not notes:
        messages.error(request, _('Tell the AI what should change.'))
        return redirect('documents:edit', pk=document.pk)
    job = jobs.queue_rewrite(request.company, request.user, expected_points(request.POST), document, notes)
    return redirect('documents:working', pk=job.pk)


@editor
@require_POST
def values(request, pk):
    """Save the values of the blanks of a designed document (the page is made again from them)."""
    document = get_object_or_404(Document, pk=pk)
    if document.is_locked:
        messages.error(request, _('This document carries a verification code, so its text is locked: a printed copy may exist. To change it, cancel it and write a new one.'))
        return redirect('documents:edit', pk=document.pk)
    if document.has_fields:
        names = studio_page.names(document.fields_source)
        document.values = {name: (request.POST.get(f'v-{i}') or '').strip()[:blanks.MAX_VALUE] for i, name in enumerate(names)}
        if _needs_approval(request) and document.status != Document.DRAFT:
            document.status = Document.DRAFT
        document.save()
        messages.success(request, _('Saved.'))
    return redirect('documents:edit', pk=document.pk)


# --- Approval -------------------------------------------------------------------------------------------------------

@editor
@require_POST
def submit(request, pk):
    """The writer sends a draft to the owner or an administrator for approval."""
    document = get_object_or_404(Document, pk=pk)
    if document.status in (Document.DRAFT, Document.REJECTED):
        document.status = Document.PENDING
        document.save(update_fields=['status'])
        audit.record(request, AuditEvent.DOC_SUBMITTED, f'Document {document.pk}', title=document.title[:100])
        # In the notification centre and by e-mail; the text of the document is never in either.
        notify_managers_event(request.company, 'document_pending', exclude=request.user, email=True,
                              url=reverse('documents:edit', args=[document.pk]), who=who(request.user), title=document.title)
        messages.success(request, _('The document was sent for approval.'))
    return redirect('documents:edit', pk=document.pk)


@manager
@require_POST
def review(request, pk):
    """The owner or an administrator approves or rejects a document that waits for approval."""
    document = get_object_or_404(Document, pk=pk)
    decision = request.POST.get('decision')
    if document.status == Document.PENDING and decision in ('approve', 'reject'):
        approved = decision == 'approve'
        document.status = Document.APPROVED if approved else Document.REJECTED
        document.reviewed_by, document.reviewed_at = request.user, timezone.now()
        document.review_note = (request.POST.get('note') or '').strip()[:300]
        document.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'review_note'])
        audit.record(request, AuditEvent.DOC_APPROVED if approved else AuditEvent.DOC_REJECTED,
                     f'Document {document.pk}', title=document.title[:100], note=document.review_note)
        if document.created_by_id and document.created_by_id != request.user.pk:
            notify_event(document.created_by, 'document_approved' if approved else 'document_rejected', company=request.company,
                         url=reverse('documents:edit', args=[document.pk]), title=document.title)
        messages.success(request, _('The document was approved.') if approved else _('The document was rejected.'))
    return redirect('documents:edit', pk=document.pk)


# --- Templates --------------------------------------------------------------------------------------------------------

@member
def template_list(request):
    return render(request, 'documents/templates.html', {
        'templates': DocumentTemplate.objects.all(), 'contact': _contact_from(request), 'write_quote': jobs.quote_for([generate.FILL_SERVICE]),
        'design_quote': jobs.quote_for([generate.TEMPLATE_SERVICE])})


@editor
@require_POST
def template_save(request, pk):
    """Keep a document as a template. The stamp and the signature are not kept."""
    document = get_object_or_404(Document, pk=pk)
    name = (request.POST.get('name') or '').strip()[:200] or document.title
    if DocumentTemplate.objects.filter(key=DocumentTemplate.make_key(name), language=document.language).exists():
        messages.error(request, _('You already have a template of this type. Choose another name, or redesign the existing one.'))
        return redirect('documents:edit', pk=document.pk)
    DocumentTemplate.objects.create(
        company=request.company, kind=document.kind, name=name, recipient=document.recipient, subject=document.subject,
        body=document.body, category=document.category, language=document.language, created_by=request.user)
    messages.success(request, _('Saved as a template. Write {{like this}} for a blank to fill each time.'))
    return redirect('documents:templates')


@editor
def template_use(request, pk):
    """Ask for each blank of the template, then make a new document from it (free: no AI)."""
    template = get_object_or_404(DocumentTemplate, pk=pk)
    names = studio_page.names(template.fields_source) if template.has_fields else blanks.blanks(template.recipient, template.subject, template.body)
    contact = _contact_from(request)                   # started from a contact's page: their details fill the blanks
    values = links.blank_values(names, contact)
    if request.method == 'POST':
        values = {name: (request.POST.get(f'blank-{i}') or '').strip()[:blanks.MAX_VALUE] for i, name in enumerate(names)}
        if template.has_fields:                        # a designed page may keep blanks empty: they print as dotted lines
            document = Document.objects.create(
                company=request.company, kind=template.kind, title=template.name, doc_type=template.name, category=template.category,
                language=template.language, created_by=request.user, status=_status_for_new(request))
            document.design, document.values, document.subject = template.html, values, template.subject
            document.studio, document.contact = template.studio, contact
            document.save()
            messages.success(request, _('Document created from the template.'))
            return redirect('documents:edit', pk=document.pk)
        if all(values.values()):
            document = Document.objects.create(
                company=request.company, kind=template.kind, title=template.name, language=template.language,
                category=template.category, recipient=blanks.fill(template.recipient, values), created_by=request.user,
                status=_status_for_new(request))
            document.subject, document.body = blanks.fill(template.subject, values), blanks.fill(template.body, values)
            document.contact = contact
            document.save()
            messages.success(request, _('Document created from the template.'))
            return redirect('documents:edit', pk=document.pk)
        messages.error(request, _('Fill in every blank.'))
    return render(request, 'documents/template_use.html', {
        'template': template, 'fields': [(i, name, values.get(name, '')) for i, name in enumerate(names)], 'contact': contact})


@manager
@require_POST
def template_delete(request, pk):
    template = get_object_or_404(DocumentTemplate, pk=pk)
    audit.record(request, AuditEvent.TEMPLATE_DELETED, f'Template {template.pk}', title=template.name[:100])
    template.delete()
    messages.success(request, _('Deleted.'))
    return redirect('documents:templates')


@editor
@require_POST
def template_redesign(request, pk):
    """Make the template again (what to change may be told): the design price is charged as shown, and the documents
    already written from the old one are left as they are."""
    template = get_object_or_404(DocumentTemplate, pk=pk)
    if template.is_studio:
        messages.info(request, _('This design is changed in the identity studio.'))
        return redirect('documents:templates')
    job = jobs.queue_redesign(request.company, request.user, expected_points(request.POST), template,
                              (request.POST.get('notes') or '').strip())
    return redirect('documents:working', pk=job.pk)


@editor
@require_POST
def template_import(request, pk):
    """Make a template from an uploaded paper: free for the customer (the platform pays, a few a day)."""
    record = get_object_or_404(Record, pk=pk)
    if jobs.imports_left(request.company) <= 0:
        messages.error(request, _('You have imported the free templates allowed for today. Try again tomorrow.'))
        return redirect(f"{reverse('library:list')}?rec={record.pk}")
    job = jobs.queue_import(request.company, request.user, record)
    return redirect('documents:working', pk=job.pk)


def _template_document(request, template):
    document = Document(kind=template.kind, language=template.language, title=template.name, category=template.category,
                        company=request.company)
    document.subject, document.body = template.subject, template.body
    return document


@xframe_options_sameorigin
@member
def template_pdf(request, pk):
    """A template as the PDF it would print as (blanks highlighted): the real pages, for the pane in the library."""
    template = get_object_or_404(DocumentTemplate, pk=pk)
    if not pdf_tools.available():
        raise Http404
    document = _template_document(request, template)

    def make():
        if template.is_studio:
            return studio_page.to_pdf(request.company, template.studio, marks=True)
        context = _paper_context(request, document, pdf=True)
        context.update(template_mode=True, show_meta=template.kind == Document.LETTER,
                       designed_html=safehtml.render_design(template.html, marks=True) if template.is_designed else '')
        return _paper_pdf(request, template.language, context)
    key = f'pdf-template:{template.pk}:{hash((template.subject, template.body, template.fields_source, template.language))}'
    try:
        content = _cached_pdf(request, key, make)
    except pdf_tools.PdfError:
        raise Http404
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="template.pdf"'
    response['X-Frame-Options'] = 'SAMEORIGIN'
    response['Cache-Control'] = 'private, no-store'
    return response


@xframe_options_sameorigin
@member
def template_preview(request, pk):
    """A template drawn as a document on the company's letterhead, its blanks highlighted: what every document of the
    type will look like. No codes: it is not a document."""
    template = get_object_or_404(DocumentTemplate, pk=pk)
    if template.is_studio:
        return redirect('documents:template_pdf', pk=template.pk)
    document = _template_document(request, template)
    company = request.company
    with translation.override(template.language):
        return render(request, 'documents/print.html', {
            'document': document, 'profile': company, 'company_name': company.name_for(template.language),
            'letterhead': letterheads.for_document(company, template.language), 'embed': True, 'template_mode': True,
            'show_meta': template.kind == Document.LETTER,
            'designed_html': safehtml.render_design(template.html, marks=True) if template.is_designed else ''})
