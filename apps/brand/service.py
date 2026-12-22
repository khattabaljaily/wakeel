"""The brand studio: the elements, their prices, and the paid job that designs one.

Every element comes from enjaz-docai (brand.py): only the logo uses the AI model, the rest is designed from the brand kit with real
fonts and layouts. Prices are fixed values set by the owner (credits/pricing_v1.json `price_overrides`), charged when the job is
queued at the quote shown and given back if it fails. A discount on a whole kit comes from
`brand_kit_discount` in the same file (0 = none)."""
import base64
import io
import logging
from decimal import ROUND_DOWN, Decimal

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import close_old_connections, transaction
from django.urls import reverse
from django.utils.translation import gettext as _
from enjaz_docai import brand
from PIL import Image

from apps.ai import client
from apps.ai.client import AIError
from apps.companies.logo import remove_background
from apps.core.tenancy import company_context
from apps.credits import catalog
from apps.credits import quote as quotes
from apps.docops import ops
from apps.jobs.models import Job

from . import deck, designer, inuse, marks
from .models import BrandAsset, BrandFile, BrandKit

logger = logging.getLogger(__name__)
FUNC = 'apps.brand.service.run_asset'
GROUPS = brand.GROUPS
ELEMENTS = brand.ELEMENTS
PERSON_ELEMENTS = ('business_card', 'email_signature')
NEEDS_SYMBOL = ('logo_variants',)
KIT_DISCOUNT = Decimal(str(catalog.load().get('brand_kit_discount', 0.2)))
MAX_FILE = 25 * 1024 * 1024


def option_key(element, tier):
    return brand.option_key(element, tier)


def units(element, tier, bundle=False):
    """The share of the piece's own price that is paid: 1, less for a piece ordered with the rest of the kit (its price there
    is in `brand_kit_prices`, or the kit discount when it has none)."""
    if not bundle:
        return Decimal(1)
    in_kit = (catalog.load().get('brand_kit_prices') or {}).get(tier, {}).get(element)
    alone = catalog.service(option_key(element, tier)).get('price')
    if in_kit is None or not alone:
        return Decimal(1) - KIT_DISCOUNT
    return (Decimal(str(in_kit)) / Decimal(str(alone))).quantize(Decimal('0.000001'), ROUND_DOWN)     # the price rounds up to the whole riyal


def quote(element, tier, bundle=False):
    """The quote of one design: the screen and the charge use this same function."""
    return quotes.make(option_key(element, tier), str(units(element, tier, bundle)), 1)


def kit_total(tier):
    """What the whole kit costs in a tier, with the discount (points)."""
    return sum(quote(e, tier, True).total for e in ELEMENTS)


def get_kit(create=True):
    """The company's brand kit. Pages that only show it pass create=False: opening a page never writes (Khattab Test KT-15)."""
    kit = BrandKit.objects.first()
    if kit is None:
        kit = BrandKit.objects.create() if create else BrandKit()
    return kit


def _logo_png(company):
    """The company's own uploaded logo as PNG bytes, or b'' (it carries the other pieces when no symbol was designed)."""
    if not company.logo:
        return b''
    try:
        with company.logo.open('rb') as handle, Image.open(handle) as im:
            out = io.BytesIO()
            im.convert('RGBA').save(out, 'PNG')
            return out.getvalue()
    except Exception:
        return b''


# The studio's font pairings name their Arabic fonts; the company's identity has its own list (Company.Font). The ones both know:
STUDIO_TO_COMPANY_FONT = {'cairo': 'cairo', 'tajawal': 'tajawal', 'almarai': 'almarai', 'plex': 'plex', 'amiri': 'amiri',
                          'elmessiri': 'messiri', 'notokufi': 'kufi'}


def fonts_of(pairing):
    """(heading, body) of a studio pairing as the company's font choices; None for a font the company list does not have."""
    from enjaz_docai import brand_fonts
    arabic = (brand_fonts.PAIRINGS.get(pairing) or {}).get('arabic') or {}
    return tuple(STUDIO_TO_COMPANY_FONT.get((arabic.get(part) or ('',))[0]) for part in ('heading', 'body'))


def pairing_for(company, chosen):
    """The pairing the studio draws in: the chosen one while its headings are still the company's heading font; after the owner
    picked another heading font on the company page, a pairing with that font (the company's identity wins)."""
    from enjaz_docai import brand_fonts
    if fonts_of(chosen)[0] in (None, company.heading_font) and chosen:
        return chosen
    return next((key for key in brand_fonts.PAIRINGS if fonts_of(key)[0] == company.heading_font), chosen)


def kit_dict(company, kit) -> dict:
    """What enjaz-docai is told about the brand: who it is, and what is already decided."""
    language = company.main_language or 'en'
    alt = next((v.get('name') for v in (company.other_names or {}).values() if v.get('name')), '')
    logo_b64 = ''
    if not kit.symbol:
        png = _logo_png(company)
        logo_b64 = base64.b64encode(png).decode() if png and len(png) < 280_000 else ''
    return {'logo_png_b64': logo_b64, 'name': company.name_for(language) or company.name, 'name_alt': alt, 'language': language,
            'tone': company.tone, 'primary': company.primary_color, 'secondary': company.secondary_color,
            # The company's identity is the one source: choosing a logo writes its colours and fonts there, and a colour the owner
            # changes later on the company page is the one every new piece is made in (Khattab Test KT-13).
            'palette': {'primary': company.primary_color, 'secondary': company.secondary_color, 'accent': company.accent_color},
            'pairing': pairing_for(company, kit.pairing), 'symbol': kit.symbol, 'keywords': kit.keywords, 'personality': kit.personality,
            'currency': company.currency or '',                      # printed on the receipt (never a guessed one)
            'contacts': {'phone': company.phone, 'email': company.official_email or company.email, 'website': company.website,
                         'address': company.address_for(language), 'cr': company.cr_number, 'tax': company.tax_number}}


def latest(element):
    """The newest finished purchase of an element (any tier), or None."""
    return BrandAsset.objects.filter(element=element, status=BrandAsset.DONE).first()


# studio element -> the designer's group of pieces
AI_PIECES = {'business_card': 'card', 'letterhead': 'letterhead', 'envelope': 'envelope', 'invoice': 'invoice',
             'receipt': 'receipt', 'file_jacket': 'jacket', 'email_signature': 'signature', 'social_kit': 'social',
             'pattern': 'pattern', 'guidelines': 'guide', 'deck_template': 'deck'}
CODE_PIECES = ('logo_variants', 'favicon')          # made from the logo by code (apps.brand.marks): exact, no AI call


def by_designer(element):
    return settings.BRAND_AI_PIECES and element in AI_PIECES


def by_code(element):
    return settings.BRAND_AI_PIECES and element in CODE_PIECES


def on_sale(element):
    return element == 'logo' or settings.BRAND_TEMPLATE_SALES or by_designer(element) or by_code(element)


def locked(company, element, kit):
    """Waits for the logo to be chosen: not when the piece is made straight from the company's own logo file."""
    if by_code(element):
        return not company.logo
    return element in NEEDS_SYMBOL and not kit.symbol


def refusal(company, element, tier):
    """Why this cannot start now (a message), or ''. Nothing is charged here."""
    if not on_sale(element) or not catalog.is_launched(option_key(element, tier)):
        return _('This option is not available yet.')
    if not company.name:
        return _('Add your company name in the company details first.')
    if (by_designer(element) or by_code(element)) and not company.logo:
        return _('Add your logo first: the design is made from it.')
    if locked(company, element, get_kit(create=False)):
        return _('Create and choose your logo first: its versions are made from it.')
    return ''


def start(company, user, element, tier, expected_points=None, person=None, note='', bundle=False, style=''):
    """Save the request and queue its paid job (charged here at the quote shown: a refused payment raises, and nothing is kept).
    Returns the asset."""
    with transaction.atomic():
        asset = BrandAsset.objects.create(company=company, element=element, tier=tier, person=person or {}, note=(note or '')[:500],
                                          bundled=bundle, created_by=user,
                                          design={'style': style} if style in designer.STYLES else {})
        job = Job.enqueue(company, Job.Kind.CALL, user, expected_points=expected_points, func=FUNC, service=option_key(element, tier),
                          units=str(units(element, tier, bundle)), pages=1, asset_id=asset.pk, result_url=reverse('brand:detail', args=[asset.pk]))
        asset.job_id = job.pk
        asset.save(update_fields=['job_id'])
    return asset


REVISE = 'brand_revise'


def can_revise(asset):
    return asset.status == BrandAsset.DONE and by_designer(asset.element) and bool((asset.design or {}).get('body'))


def revise(company, user, source, note, expected_points=None):
    """A paid change to a finished design: a new design beside the old one, which stays. Returns the new asset."""
    with transaction.atomic():
        asset = BrandAsset.objects.create(company=company, element=source.element, tier=source.tier, person=source.person,
                                          note=note[:500], created_by=user, design={'revise_of': source.pk})
        job = Job.enqueue(company, Job.Kind.CALL, user, expected_points=expected_points, func=FUNC, service=REVISE,
                          units='1', pages=1, asset_id=asset.pk, result_url=reverse('brand:detail', args=[asset.pk]))
        asset.job_id = job.pk
        asset.save(update_fields=['job_id'])
    return asset


# ── the job ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _run(asset, company, job):
    """The work: saves the files (and for the logo its concepts) on the asset; raises AIError on failure."""
    if by_designer(asset.element):
        return _design(asset, company, job)
    if by_code(asset.element):
        logo = designer.prepare_logo(_logo_png(company))[0]
        colours = [company.primary_color, company.secondary_color, company.accent_color]
        premium = asset.tier == 'premium'
        return _save_files(asset, company, marks.variants(logo, colours, premium) if asset.element == 'logo_variants'
                           else marks.icons(logo, company.name, colours, premium))
    kit = get_kit()
    data = kit_dict(company, kit)
    usage = ops._usage_collector()
    chat = ops._make_chat(usage) if asset.element == 'logo' else None
    try:
        res = brand.build(asset.element, asset.tier, data, chat, workers=3, thread_cleanup=close_old_connections,
                          person=asset.person or None, note=asset.note)
    finally:
        ops._record_usage(job, usage)
    if not res.get('ok') or not res.get('files'):
        logger.error('A brand element failed (%s)', res.get('code'))
        raise AIError(_('The service had a problem. You were not charged; please try again.'), str(res.get('code')))
    asset.design = {k: res[k] for k in ('concepts', 'palette', 'pairing', 'keywords', 'personality') if k in res}
    asset.save(update_fields=['design'])
    _save_files(asset, company, res['files'])


def family_of(company, asset):
    """(HTML of up to two other pieces whose identity the new design keeps, directions already tried for this piece). A piece
    ordered again is a wish for something else: it is tied to nothing. Never the old tries of the same piece."""
    done = BrandAsset.objects.filter(status=BrandAsset.DONE, element__in=AI_PIECES).exclude(pk=asset.pk)
    again = list(done.filter(element=asset.element))
    tried = [a.design['direction'] for a in again if (a.design or {}).get('direction')]
    if again:
        return '', tried
    others = [a for a in done.order_by('-created_at', '-pk') if (a.design or {}).get('body')]
    used = {a.pk for a in (inuse.current(company, element) for element in inuse.PIECES) if a}
    others.sort(key=lambda a: a.pk not in used)                      # the identity in use first, then the newest
    style = (asset.design or {}).get('style') or (others[0].design.get('direction') if others else '')
    return '\n'.join([a.design['body'] for a in others if not style or a.design.get('direction') in (style, None, '')][:2]), tried


def taste_of(asset):
    """What this company wrote to the designer before, the newest first: its own taste, never another company's."""
    notes = (BrandAsset.objects.filter(element__in=AI_PIECES).exclude(pk=asset.pk).exclude(note='')
             .order_by('-created_at', '-pk').values_list('note', flat=True)[:5])
    return list(notes)


def _design(asset, company, job):
    """A piece designed by the AI from the company's logo: Claude looks at its own render and improves it (twice for premium).
    It keeps the identity of the pieces already designed this way. Spending is capped; every call's cost is recorded on the job."""
    names = designer.GROUPS[AI_PIECES[asset.element]]
    # Every paid reply is kept the moment it arrives: a job cut by a restart takes up where it stopped and pays for no call twice.
    kept = dict(asset.design or {})
    replies = list(kept.get('replies') or [])
    asked = []

    def chat(system, content, max_tokens):
        asked.append(1)
        if len(asked) <= len(replies):
            return tuple(replies[len(asked) - 1])
        result = client.complete_text(system, content, max_tokens=max_tokens, effort='high', tier='premium')
        job.add_usage(result)
        replies.append([result.data['text'], result.input_tokens, result.output_tokens])
        BrandAsset.objects.filter(pk=asset.pk).update(design={**kept, 'replies': replies})
        return tuple(replies[-1])

    source = BrandAsset.objects.filter(pk=kept['revise_of']).first() if kept.get('revise_of') else None
    previous = (source.design or {}).get('body', '') if source else ''
    if kept.get('revise_of') and not previous:
        raise AIError(_('The design to edit is no longer there. You were not charged.'))
    family, tried = ('', []) if previous else family_of(company, asset)
    style = kept.get('style') or ''
    logo = _logo_png(company)
    facts = designer.facts_of(company, asset.person)
    if asset.element in ('guidelines', 'pattern', 'deck_template'):
        facts['colors'] = [company.primary_color, company.secondary_color, company.accent_color]
        facts['fonts'] = [company.get_heading_font_display(), company.get_body_font_display()]
    try:
        res = designer.design(chat, facts, logo, settings.BRAND_AI_CAP_USD, names=names,
                              family=family, note=asset.note, previous=previous, style=style, tried=tried, taste=taste_of(asset),
                              rounds=0 if previous else 2 if asset.tier == 'premium' else 1, log=logger.info)
        files = {'design.html': res['html'].encode()}
        if asset.element == 'email_signature':      # the names the studio's "use as my signature" button reads
            files['signature-1-design.html'] = designer.signature_html(res['body']).encode()
            files['signature-1-design.png'] = res['shots']['signature']
            files['logo-for-email.png'] = designer.email_logo(designer.prepare_logo(logo)[0])
        elif asset.element == 'deck_template':
            files.update({f'{name}.png': res['shots'][name] for name in names})
            files['presentation-template.pptx'] = deck.build(res['shots'], (company.main_language or 'ar') in ('ar', 'fa', 'ur'),
                                                             company.get_heading_font_display())
        elif asset.element == 'guidelines':
            files.update({f'{name}.png': res['shots'][name] for name in names})
            files['brand-guidelines.pdf'] = designer.join_pdfs([designer.pdf(res['html'], name) for name in names])
        else:
            for name in names:
                stem = name.replace('card-', 'business-card-')
                files[f'{stem}.png'] = res['shots'][name]
                if name in designer.PIECES:             # printed pieces only
                    files[f'{stem}.pdf'] = designer.pdf(res['html'], name)
                    files[f'{stem}-print.pdf'] = designer.print_ready(files[f'{stem}.pdf'])
    except designer.DesignError as exc:
        logger.error('The designer failed: %s', exc)
        raise AIError(_('The service had a problem. You were not charged; please try again.'), str(exc))
    asset.design = {'body': res['body'], 'problems': res['problems'],
                    'direction': res.get('direction') or (source.design.get('direction', '') if source else '')}
    asset.save(update_fields=['design'])
    _save_files(asset, company, files)


def _save_files(asset, company, files):
    for name, content in files.items():
        if len(content) <= MAX_FILE:
            f = BrandFile(company=company, asset=asset, name=name, size=len(content))
            f.file.save(name, ContentFile(content), save=False)
            f.save()


def run_asset(job):
    """The paid job: design one saved element, and record how it ended. A failure raises (the charge is given back)."""
    with company_context(job.company):
        asset = BrandAsset.objects.get(pk=job.params['asset_id'])
        BrandAsset.objects.filter(pk=asset.pk).update(status=BrandAsset.RUNNING)
        try:
            _run(asset, job.company, job)
        except Exception as exc:
            BrandFile.objects.filter(asset_id=asset.pk).delete()
            BrandAsset.objects.filter(pk=asset.pk).update(
                status=BrandAsset.FAILED, error=(str(exc) if isinstance(exc, AIError) else
                                                 _('The service had a problem. You were not charged; please try again.'))[:300])
            raise
        BrandAsset.objects.filter(pk=asset.pk).update(status=BrandAsset.DONE, error='')
        asset.status = BrandAsset.DONE
        inuse.adopt_first(asset, job.company)
    return _('Done.')


# ── choosing the logo, and the rest of the kit ───────────────────────────────────────────────────────────────────────
def choose_concept(company, asset, n):
    """The owner chooses one of the logo concepts: its symbol, colours and fonts become the brand kit, and the logo and the colours go to the
    company's identity (what letters, documents and presentations are built from): the logo, the three colours and the fonts.
    Returns '' or an error message."""
    concepts = {c['n']: c for c in (asset.design or {}).get('concepts', [])}
    if asset.element != 'logo' or asset.status != BrandAsset.DONE or n not in concepts:
        return _('This logo cannot be chosen.')
    design = asset.design
    kit = get_kit()
    palette = design.get('palette') or {}
    kit.symbol, kit.chosen_name = concepts[n]['symbol'], concepts[n].get('name', '')
    kit.palette = {k: palette.get(k) for k in ('primary', 'secondary', 'accent') if palette.get(k)}
    kit.pairing, kit.keywords, kit.personality = design.get('pairing', ''), design.get('keywords') or [], design.get('personality', '')
    kit.save()
    old_logo = company.logo.name if company.logo else ''
    logo = BrandFile.objects.filter(asset=asset, name=f'c{n}_logo-horizontal.png').first()
    if logo:
        with logo.file.storage.open(logo.file.name, 'rb') as handle:
            data = handle.read()
        company.logo.save('logo.png', ContentFile(remove_background(data)), save=False)     # the new file first: a failure never leaves the company without
    company.primary_color = kit.palette.get('primary') or company.primary_color
    company.secondary_color = kit.palette.get('secondary') or company.secondary_color
    company.accent_color = kit.palette.get('accent') or company.accent_color
    heading, body = fonts_of(kit.pairing)
    company.heading_font, company.body_font = heading or company.heading_font, body or company.body_font
    company.save()
    if old_logo and old_logo != company.logo.name:
        company.logo.storage.delete(old_logo)          # only once the company points at the new one
    BrandAsset.objects.filter(pk=asset.pk).update(chosen=n)
    return ''


def rest_of_kit(company, user, tier, expected_points, style=''):
    """Order every element that is not made yet, at the kit's discount. The whole order is one payment: the total shown is checked
    and the balance are checked first, and each piece is then charged its own quote (so a kit is never half-bought). Returns (assets, '' or an error message)."""
    kit = get_kit()
    if not kit.symbol and not (settings.BRAND_AI_PIECES and company.logo):      # the designer works from the uploaded logo
        return [], _('Choose your logo first.')
    with transaction.atomic():              # all or nothing: if one payment is refused none is kept
        # The kit row is locked while the missing pieces are counted and paid: two tabs (or a replay) ordering the rest at the same
        # moment are served one after the other, and the second finds nothing left to buy (second reviewer, 2026-12-04).
        BrandKit.objects.select_for_update().filter(pk=kit.pk).first()
        todo = [e for e in ELEMENTS if e != 'logo' and on_sale(e) and not BrandAsset.objects.filter(
            element=e, status__in=[BrandAsset.DONE, BrandAsset.QUEUED, BrandAsset.RUNNING]).exists()]
        if not todo:
            return [], _('Every element of the kit is already made.')
        for e in todo:
            if (reason := refusal(company, e, tier)):
                return [], reason
        # The whole order is checked against the balance before the first piece is charged: refused halfway, the person was
        # told the price of one piece and a balance that only existed inside the rolled-back order (owner, 2026-12-22).
        from apps.credits.charging import ensure_can_afford
        ensure_can_afford(company, user, quotes.bundle(*[quote(e, tier, True) for e in todo]), expected_points)
        assets = [start(company, user, e, tier, quote(e, tier, True).total, bundle=True, style=style) for e in todo]
    return assets, ''
