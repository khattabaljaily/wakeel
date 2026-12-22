import io
import re
import zipfile

from django.conf import settings as django_settings
from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.http import content_disposition_header
from django.utils.translation import get_language, gettext as _, gettext_lazy
from django.views.decorators.http import require_POST

from apps.audit import log as audit
from apps.companies.decorators import company_required
from apps.companies.models import Company
from apps.credits.charging import get_wallet
from apps.credits import quote as quotes
from apps.credits.catalog import money
from apps.credits.jobs import expected_points
from apps.identity.models import LetterheadVariant

from . import inuse, samples, service
from .models import BrandAsset, BrandFile

NAMES = {
    'logo': gettext_lazy('Logo'), 'logo_variants': gettext_lazy('Logo versions'), 'colors': gettext_lazy('Colour palette'),
    'typography': gettext_lazy('Typography'), 'letterhead': gettext_lazy('Letterhead'), 'business_card': gettext_lazy('Business card'),
    'envelope': gettext_lazy('Envelope'), 'invoice': gettext_lazy('Invoice'), 'receipt': gettext_lazy('Receipt'),
    'file_jacket': gettext_lazy('File jacket'), 'email_signature': gettext_lazy('E-mail signature'),
    'social_kit': gettext_lazy('Social media kit'), 'favicon': gettext_lazy('Favicon and app icons'),
    'pattern': gettext_lazy('Pattern and graphics'), 'deck_template': gettext_lazy('Presentation template'),
    'guidelines': gettext_lazy('Brand guidelines')}
STYLE_NAMES = {'clean': gettext_lazy('Executive'), 'band': gettext_lazy('Edge'), 'elegant': gettext_lazy('Classic')}   # the three families (enjaz-docai 0.8.0)
GROUP_NAMES = {'foundation': gettext_lazy('Foundation'), 'stationery': gettext_lazy('Stationery and documents'),
               'digital': gettext_lazy('Digital'), 'reference': gettext_lazy('Reference')}
NOTES = {
    'logo': (gettext_lazy('One logo concept, drawn for your company.'),
             gettext_lazy('Three different concepts; an art director checks each one by eye and corrects it. You choose.')),
    'default': (gettext_lazy('One design that suits your brand.'), gettext_lazy('Three designs to choose from, with finer details and more formats.')),
}
DESCRIPTIONS = {
    'logo': gettext_lazy('The mark people remember you by.'),
    'logo_variants': gettext_lazy('Your logo for dark, light and small places.'),
    'colors': gettext_lazy('The palette with its codes for print and screen.'), 'typography': gettext_lazy('The fonts of your headings and text.'),
    'letterhead': gettext_lazy('The paper your letters are printed on.'), 'business_card': gettext_lazy('A card for each member of the team.'),
    'envelope': gettext_lazy('For the letters you send by post.'), 'invoice': gettext_lazy('A ready invoice in your identity.'),
    'receipt': gettext_lazy('A payment receipt in your identity.'), 'file_jacket': gettext_lazy('A cover for your files.'),
    'email_signature': gettext_lazy('The end of every e-mail you send.'), 'social_kit': gettext_lazy('Covers and posts for your accounts.'),
    'favicon': gettext_lazy('The icon of your website and app.'), 'pattern': gettext_lazy('Shapes and patterns for your designs.'),
    'deck_template': gettext_lazy('A presentation template in your identity.'), 'guidelines': gettext_lazy('How to use your identity, page by page.')}
GROUP_DESCRIPTIONS = {
    'foundation': gettext_lazy('Who you are at a glance: the logo, its colours and its fonts.'),
    'stationery': gettext_lazy('The papers you print and hand over.'),
    'digital': gettext_lazy('Where people meet you online.'),
    'reference': gettext_lazy('The rules that keep everything consistent.')}
ICONS = {'logo': 'bi-bezier2', 'logo_variants': 'bi-bezier2', 'colors': 'bi-palette', 'typography': 'bi-fonts', 'letterhead': 'bi-file-earmark-richtext',
         'business_card': 'bi-person-vcard', 'envelope': 'bi-envelope', 'invoice': 'bi-receipt', 'receipt': 'bi-receipt-cutoff', 'file_jacket': 'bi-folder2',
         'email_signature': 'bi-envelope-paper', 'social_kit': 'bi-megaphone', 'favicon': 'bi-app', 'pattern': 'bi-grid-3x3-gap', 'deck_template': 'bi-easel',
         'guidelines': 'bi-journal-richtext'}
PREVIEWS = ('guide-cover.png', 'slide-cover.png', 'pattern-wide.png', 'icon-512.png', 'business-card-front.png', 'social-cover.png', 'signature-1-design.png', 'envelope.png', 'invoice.png', 'receipt.png', 'jacket-front.png', 'preview-on-white.png', 'c1_preview-on-white.png', 'logo-horizontal.png', 'colors.png', 'typography.png', 'letterhead.png')


_editors = company_required(edit=True)         # owners, administrators and editors make single pieces (it spends the company's balance)
# What decides the company's identity, or spends on the whole kit, or throws a paid design away, is for owners and administrators:
# the company's own identity page is theirs too (owner's decision, Khattab Test 2026-12-03).
_managers = company_required(manage=True)


AI_NOTES = (gettext_lazy('Designed for your company from your logo, then reviewed and improved once.'),
            gettext_lazy('Designed for your company from your logo, then reviewed and improved twice.'))


CODE_NOTES = (gettext_lazy('The essential sizes and versions, made exactly from your logo.'),
              gettext_lazy('More versions and sizes, made exactly from your logo.'))


EXAMPLES = ('business_card', 'letterhead', 'envelope', 'invoice')       # static/img/studio-examples: designed for Banan


def preview_of(asset):
    files = list(asset.files.all())
    by_name = {f.name: f for f in files}
    for name in PREVIEWS:
        if name in by_name:
            return by_name[name]
    return next((f for f in files if f.name.endswith('.png')), None)


def owned_by(company):
    """What the company already has of its identity, uploaded or chosen by itself: shown on that element's card, so nobody
    is offered to buy something without seeing what they have. A colour or font nobody changed is not theirs yet."""
    owned = {}
    if company.logo:
        owned['logo'] = {'image': company.logo.url, 'url': reverse('companies:brand')}
    if company.letterhead:
        owned['letterhead'] = {'image': reverse('identity:letterhead_main'), 'url': reverse('identity:letterheads')}
    elif (variant := LetterheadVariant.objects.first()):
        owned['letterhead'] = {'image': reverse('identity:letterhead_file', args=[variant.language]), 'url': reverse('identity:letterheads')}
    changed = lambda *names: any(getattr(company, n) != company._meta.get_field(n).default for n in names)
    if changed('primary_color', 'secondary_color', 'accent_color'):
        owned['colors'] = {'colors': [company.primary_color, company.secondary_color, company.accent_color], 'url': reverse('companies:brand')}
    if changed('heading_font', 'body_font'):
        owned['typography'] = {'fonts': [company.get_heading_font_display(), company.get_body_font_display()], 'url': reverse('companies:brand')}
    return owned


@_editors
def studio(request):
    kit = service.get_kit(create=False)
    company = request.company
    sections, made = [], 0
    owned = owned_by(company)
    if not request.membership.can_manage:      # the company details page is for owners and admins (KT-16): no link to it
        brand = reverse('companies:brand')
        owned = {k: {**v, 'url': ''} if v.get('url') == brand else v for k, v in owned.items()}
    for group in service.GROUPS:
        cards = []
        for key, (g, _en, _ar, _ai) in service.ELEMENTS.items():
            if g != group:
                continue
            done = service.latest(key)
            working = BrandAsset.objects.filter(element=key, status__in=[BrandAsset.QUEUED, BrandAsset.RUNNING]).first()
            made += 1 if done else 0
            cards.append({'key': key, 'icon': ICONS[key], 'name': NAMES[key], 'desc': DESCRIPTIONS.get(key, ''), 'asset': done, 'preview': preview_of(done) if done else None, 'working': working,
                          'locked': service.locked(company, key, kit),
                          'prices': [(t, label, service.quote(key, t), n) for (t, label), n in zip(BrandAsset.TIERS, AI_NOTES if service.by_designer(key) else CODE_NOTES if service.by_code(key) else NOTES.get(key, NOTES['default']))],
                          'soon': not service.on_sale(key), 'person': key in service.PERSON_ELEMENTS, 'note': key == 'logo' or service.by_designer(key), 'styled': service.by_designer(key), 'owned': None if done else owned.get(key)})
        sections.append((GROUP_NAMES[group], GROUP_DESCRIPTIONS[group], sum(1 for c in cards if c['asset'] or c['owned']), cards))
    fp, have = samples.status(company, kit)
    pending = samples.ensure(company, request.user, fp, have)
    for _title, _desc, _ready, group_cards in sections:
        for card in group_cards:
            if service.by_designer(card['key']) or service.by_code(card['key']):      # a real design as an example of the level; the old template drawings would mislead
                card['example'] = static(f"img/studio-examples/{card['key']}.png") if card['key'] in EXAMPLES else ''
                card['sample'] = ''
                continue
            card['sample'] = f"{reverse('brand:sample', args=[card['key']])}?v={fp}" if have.get(card['key']) else ''
    from apps.studio.designs import FONT_FAMILIES
    palette = [('primary', company.primary_color), ('secondary', company.secondary_color), ('accent', company.accent_color)] if kit.symbol else []   # the company's colours: the one source
    remaining = [e for e in service.ELEMENTS if e != 'logo' and service.on_sale(e) and not BrandAsset.objects.filter(element=e, status__in=['done', 'queued', 'running']).exists()]
    kit_logo = {t: service.quote('logo', t, True) for t, _label in BrandAsset.TIERS}          # the logo at the kit's discount: the kit starts with it
    # what starting the kit costs: the logo now, then the pieces not made yet; the total is their sum
    totals = []
    for t, label in BrandAsset.TIERS:
        later = sum(service.quote(e, t, True).total for e in remaining)
        whole = lambda points: money(points).replace(' ', '\xa0')      # a number never wraps away from its currency
        totals.append((t, label, whole(kit_logo[t].total + later), kit_logo[t], whole(later), whole(kit_logo[t].total)))
    rest = [(t, label, service.quotes.bundle(*[service.quote(e, t, True) for e in remaining])) for t, label in BrandAsset.TIERS] if remaining else []
    identity_colors = [('primary', company.primary_color), ('secondary', company.secondary_color), ('accent', company.accent_color)]
    return render(request, 'brand/studio.html', {
        'shown_name': company.name_for(get_language().split('-')[0]),        # the name in the language the page is read in
        'company': company, 'company_logo': company.logo.url if company.logo else '', 'identity_colors': identity_colors,
        'heading_font': company.get_heading_font_display(), 'body_font': company.get_body_font_display(),
        'heading_family': FONT_FAMILIES.get(company.heading_font, 'Cairo'), 'body_family': FONT_FAMILIES.get(company.body_font, 'Tajawal'),
        'samples_pending': pending,
        'in_use': inuse.status(company), 'fonts': Company.Font.choices,
        'sections': sections, 'kit': kit, 'palette': palette, 'made': made, 'total': len(service.ELEMENTS), 'has_name': bool(company.name),
        'totals': totals, 'rest': rest, 'remaining': len(remaining), 'balance': money(get_wallet(company).balance),
        'kit_on_sale': django_settings.BRAND_TEMPLATE_SALES, 'ai_kit': bool(django_settings.BRAND_AI_PIECES and company.logo), 'discount': int(service.KIT_DISCOUNT * 100), 'symbol_data': kit.symbol})


@_editors
@require_POST
def create(request, element):
    if element not in service.ELEMENTS:
        raise Http404
    tier = request.POST.get('tier') if request.POST.get('tier') in dict(BrandAsset.TIERS) else BrandAsset.STANDARD
    if (reason := service.refusal(request.company, element, tier)):
        messages.error(request, reason)
        return redirect('brand:studio')
    person = {k: request.POST.get(k, '').strip()[:120] for k in ('name', 'title', 'phone', 'email')} if element in service.PERSON_ELEMENTS else {}
    asset = service.start(request.company, request.user, element, tier, expected_points(request.POST), person,
                          request.POST.get('note', '') if element == 'logo' or service.by_designer(element) else '',
                          style=request.POST.get('style', '') if service.by_designer(element) else '')
    audit.record(request, 'brand.created', f'{element}:{tier}')
    messages.info(request, _('Working on it. This page shows the result as soon as it is ready.'))
    return redirect('brand:detail', pk=asset.pk)


@_managers
@require_POST
def kit_start(request):
    """Begin a whole kit: the logo now at the kit's discount; after the owner chooses it, 'make the rest' orders everything else."""
    tier = request.POST.get('tier') if request.POST.get('tier') in dict(BrandAsset.TIERS) else BrandAsset.STANDARD
    reason = service.refusal(request.company, 'logo', tier) or ('' if django_settings.BRAND_TEMPLATE_SALES else _('This option is not available yet.'))
    if reason:
        messages.error(request, reason)
        return redirect('brand:studio')
    kit = service.get_kit()
    kit.bundle_tier = tier
    kit.save(update_fields=['bundle_tier'])
    asset = service.start(request.company, request.user, 'logo', tier, expected_points(request.POST), {}, request.POST.get('note', ''), bundle=True)
    audit.record(request, 'brand.kit_started', tier)
    messages.info(request, _('Working on it. This page shows the result as soon as it is ready.'))
    return redirect('brand:detail', pk=asset.pk)


@_managers
@require_POST
def kit_rest(request):
    tier = request.POST.get('tier') if request.POST.get('tier') in dict(BrandAsset.TIERS) else BrandAsset.STANDARD
    assets, reason = service.rest_of_kit(request.company, request.user, tier, expected_points(request.POST), request.POST.get('style', ''))
    if reason:
        messages.error(request, reason)
    else:
        audit.record(request, 'brand.kit_rest', f'{tier}:{len(assets)}')
        messages.info(request, _('The rest of your kit is being designed. Each piece appears in the studio as soon as it is ready.'))
    return redirect('brand:studio')


def _asset(pk):
    return get_object_or_404(BrandAsset, pk=pk)


@_editors
def detail(request, pk):
    asset = _asset(pk)
    files = list(asset.files.all())
    concepts = []
    for c in (asset.design or {}).get('concepts', []):
        n = c['n']
        concepts.append({**c, 'white': next((f for f in files if f.name == f'c{n}_preview-on-white.png'), None),
                         'dark': next((f for f in files if f.name == f'c{n}_preview-on-primary.png'), None)})
    shown = [f for f in files if not re.match(r'^c\d+_', f.name)] if concepts else files
    groups = {}
    for f in shown:        # premium stationery and digital pieces come in three designs: file-<n>-<style>[-page].png / .pdf
        m = re.match(r'^.*-(\d)-(clean|band|elegant)(?:-\d+)?\.(png|pdf)$', f.name)
        if m:
            groups.setdefault((int(m.group(1)), m.group(2)), []).append(f)
    designs = [{'n': n, 'style': STYLE_NAMES[style], 'images': [f for f in fs if f.name.endswith('.png')], 'pdf': next((f for f in fs if f.name.endswith('.pdf')), None)}
               for (n, style), fs in sorted(groups.items())] if len(groups) > 1 else []
    grouped = {f.pk for d in designs for f in d['images'] + ([d['pdf']] if d['pdf'] else [])}
    shown = [f for f in shown if f.pk not in grouped]
    from django.conf import settings
    done_manager = asset.status == BrandAsset.DONE and request.membership.can_manage
    adopt = asset.element == 'letterhead' and done_manager
    signatures = [f for f in files if inuse.SIGNATURE_FILE.match(f.name)] if asset.element == 'email_signature' and done_manager else []
    as_template = [f for f in files if f.name.endswith('.pdf') and not f.name.endswith('-print.pdf')][:3] if asset.element in TEMPLATE_ELEMENTS and done_manager and not inuse.form_body(asset) else []
    return render(request, 'brand/detail.html', {'revise_quote': quotes.make(service.REVISE) if service.can_revise(asset) else None, 'adopt': adopt, 'signatures': signatures, 'as_template': as_template, 'as_form': bool(done_manager and inuse.form_body(asset)), 'languages': settings.LANGUAGES, 'main_language': request.company.main_language,
                                                  'a': asset, 'name': NAMES[asset.element], 'files': shown, 'concepts': concepts, 'designs': designs,
                                                  'images': [f for f in shown if f.name.endswith('.png')], 'others': [f for f in shown if not f.name.endswith('.png')]})


@_managers
@require_POST
def choose(request, pk, n):
    asset = _asset(pk)
    if (reason := service.choose_concept(request.company, asset, n)):
        messages.error(request, reason)
        return redirect('brand:detail', pk=pk)
    audit.record(request, 'brand.logo_chosen', asset.design.get('concepts', [{}])[n - 1].get('name', ''))
    messages.success(request, _('This is now your logo. Its colours are your brand colours, and everything you make next is built from it.'))
    return redirect('brand:studio')


CONTENT = {'png': 'image/png', 'svg': 'image/svg+xml', 'pdf': 'application/pdf', 'ico': 'image/x-icon', 'zip': 'application/zip',
           'html': 'text/plain; charset=utf-8', 'txt': 'text/plain; charset=utf-8', 'json': 'application/json', 'css': 'text/plain; charset=utf-8',
           'webmanifest': 'application/manifest+json', 'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation'}


def _attachment(data, name, content_type, inline):
    response = HttpResponse(data, content_type=content_type)
    response['Content-Disposition'] = content_disposition_header(not inline, re.sub(r'[\r\n"]+', ' ', name))
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    if content_type == 'image/svg+xml':
        response['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"       # a drawing may draw, never run anything
    return response


@_editors
def file(request, pk, name):
    """One file of a design: shown in the page (images, PDF) or downloaded (?download=1); ?w=480 gives a small PNG for the gallery."""
    f = get_object_or_404(BrandFile, asset_id=pk, name=name)
    with f.file.storage.open(f.file.name, 'rb') as handle:
        data = handle.read()
    ext = name.rsplit('.', 1)[-1].lower()
    width = request.GET.get('w', '')
    if ext == 'png' and width.isdigit() and 64 <= int(width) <= 1600:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            im.thumbnail((int(width), int(width) * 4))
            out = io.BytesIO()
            im.save(out, 'PNG', optimize=True)
            data = out.getvalue()
    inline = request.GET.get('download') != '1' and ext in ('png', 'svg', 'pdf', 'ico')
    return _attachment(data, name, CONTENT.get(ext, 'application/octet-stream'), inline)


@_editors
def zip_all(request, pk):
    asset = _asset(pk)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in asset.files.all():
            with f.file.storage.open(f.file.name, 'rb') as handle:
                z.writestr(f.name, handle.read())
    return _attachment(out.getvalue(), f'{NAMES[asset.element]}.zip'.replace('/', ' '), 'application/zip', False)


@_editors
def sample(request, element):
    """The sample of a piece, drawn from this company's own identity (apps.brand.samples). The fingerprint in `?v=` names the identity it was
    drawn from; only this company's own file of that name can be served."""
    fp = request.GET.get('v', '')
    if element not in samples.ELEMENTS or not re.fullmatch(r'[0-9a-f]{16}', fp):
        raise Http404
    name = samples.path(request.company.pk, fp, element)
    storage = samples.private_storage()
    if not storage.exists(name):
        raise Http404
    with storage.open(name, 'rb') as handle:
        data = handle.read()
    response = HttpResponse(data, content_type='image/png')
    response['Cache-Control'] = 'private, max-age=86400'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@_editors
@require_POST
def revise(request, pk):
    source = _asset(pk)
    note = request.POST.get('note', '').strip()
    reason = '' if service.can_revise(source) else _('This option is not available yet.')
    reason = reason or ('' if note else _('Write what you want changed.')) or service.refusal(request.company, source.element, source.tier)
    if reason:
        messages.error(request, reason)
        return redirect('brand:detail', pk=pk)
    asset = service.revise(request.company, request.user, source, note, expected_points(request.POST))
    audit.record(request, 'brand.revised', f'{source.pk}:{asset.pk}')
    messages.info(request, _('Working on it. This page shows the result as soon as it is ready.'))
    return redirect('brand:detail', pk=asset.pk)


@_managers
@require_POST
def adopt_letterhead(request, pk):
    """A letterhead designed in the studio becomes the company's letterhead in a language: the one documents are printed on
    (Khattab Test KT-11). Only a PNG page of this design can be chosen."""
    from django.conf import settings
    asset = _asset(pk)
    name = request.POST.get('name', '')
    f = next((f for f in inuse.choices(asset) if f.name == name), None) if asset.element == 'letterhead' else None
    language = request.POST.get('language') or request.company.main_language
    if f is None or language not in dict(settings.LANGUAGES):
        raise Http404
    inuse.use_letterhead(request.company, f, language)
    audit.record(request, 'brand.letterhead_adopted', f'{asset.pk}:{name}', language=language)
    messages.success(request, _('This is now your letterhead: documents in this language are printed on it.'))
    return redirect('identity:letterheads')


@_managers
@require_POST
def adopt_signature(request, pk):
    """An e-mail signature designed in the studio becomes the company's signature: it closes every message written in the
    company mailbox, with or without a template, and the logo travels inside the message."""
    asset = _asset(pk)
    name = request.POST.get('name', '')
    f = next((f for f in inuse.choices(asset) if f.name == name), None) if asset.element == 'email_signature' else None
    if f is None:
        raise Http404
    inuse.use_signature(f)
    audit.record(request, 'brand.signature_adopted', f'{asset.pk}:{name}')
    messages.success(request, _('This signature now closes every message you write in the company e-mail.'))
    return redirect('brand:studio')


@_managers
@require_POST
def stop_signature(request):
    inuse.stop_signature()
    audit.record(request, 'brand.signature_stopped', '')
    messages.success(request, _('The designed signature is no longer added to your messages.'))
    return redirect('brand:studio')


@_managers
@require_POST
def document_font(request):
    font = request.POST.get('font', '')
    if font and font not in Company.Font.values:
        raise Http404
    kit = service.get_kit()
    kit.document_font = font
    kit.save(update_fields=['document_font', 'updated_at'])
    audit.record(request, 'brand.document_font', font or 'almohanad')
    messages.success(request, _('Saved.'))
    return redirect('brand:studio')


@_managers
@require_POST
def adopt_form(request, pk):
    """An invoice or a receipt becomes a document template with the very design of the studio."""
    asset = _asset(pk)
    if not inuse.form_body(asset):
        raise Http404
    template = inuse.use_form(request.company, asset)
    audit.record(request, 'brand.template_adopted', str(asset.pk), template=template.pk)
    messages.success(request, _('It is now a document template, with this design: fill it in from the documents section.'))
    return redirect('documents:templates')


@_managers
@require_POST
def adopt_deck(request, pk):
    """A presentation template of the studio: the company's presentations are drawn on it."""
    asset = _asset(pk)
    if not inuse.deck_files(asset):
        raise Http404
    inuse.use_deck(asset)
    audit.record(request, 'brand.deck_adopted', str(asset.pk))
    messages.success(request, _('Your new presentations are now drawn on this template.'))
    return redirect('brand:studio')


TEMPLATE_ELEMENTS = {'invoice': 'finance', 'receipt': 'finance'}       # studio pieces that become document templates, and their folder


@_managers
@require_POST
def adopt_template(request, pk):
    """An invoice or a receipt designed in the studio becomes a document template: the PDF is kept in the library and read into a
    template with blanks (the same free reading as any uploaded paper)."""
    from django.core.files.base import ContentFile
    from apps.documents import jobs as doc_jobs
    from apps.library.models import Record
    asset = _asset(pk)
    name = request.POST.get('name', '')
    f = asset.files.filter(name=name).first() if asset.element in TEMPLATE_ELEMENTS and asset.status == BrandAsset.DONE and name.endswith('.pdf') else None
    if f is None:
        raise Http404
    if doc_jobs.imports_left(request.company) <= 0:
        messages.error(request, _('You have imported the free templates allowed for today. Try again tomorrow.'))
        return redirect('brand:detail', pk=pk)
    with f.file.storage.open(f.file.name, 'rb') as handle:
        data = handle.read()
    title = str(NAMES[asset.element])
    record = Record(company=request.company, title=title, doc_type=title, category=TEMPLATE_ELEMENTS[asset.element],
                    content_type='application/pdf', size=len(data), uploaded_by=request.user,
                    notes=str(_('Designed in the company identity studio.')))
    record.file.save('design.pdf', ContentFile(data), save=False)
    record.save()
    job = doc_jobs.queue_import(request.company, request.user, record)
    audit.record(request, 'brand.template_adopted', f'{asset.pk}:{name}', record=record.pk)
    return redirect('documents:working', pk=job.pk)


@_managers
@require_POST
def delete(request, pk):
    asset = _asset(pk)
    if asset.status in (BrandAsset.QUEUED, BrandAsset.RUNNING):        # its paid job would fail half-way: wait for it
        messages.error(request, _('This design is still being made. Delete it when it is ready.'))
        return redirect('brand:detail', pk=pk)
    for f in asset.files.all():
        f.file.delete(save=False)
    audit.record(request, 'brand.deleted', f'{asset.element}:{asset.tier}')
    asset.delete()
    messages.success(request, _('Deleted.'))
    return redirect('brand:studio')
