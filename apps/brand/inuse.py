"""The identity in use: the studio pieces the other sections of the product work with (the letterhead of the documents, the signature
of the company e-mail, the font of the Arabic documents). The first finished design of a piece is taken into use by itself; a newer one
waits until an owner or administrator says so (owner's decision, 2026-12-04)."""
import logging
import re

from django.core.files.base import ContentFile

from apps.companies.models import Company
from apps.identity import letterheads

from .models import BrandAsset, BrandKit

logger = logging.getLogger(__name__)
PIECES = ('letterhead', 'email_signature')
LETTERHEAD_FILE = re.compile(r'^letterhead(-\d-[a-z]+)?\.png$')
SIGNATURE_FILE = re.compile(r'^signature-\d-[a-z]+\.html$')
FILE_OF = {'letterhead': LETTERHEAD_FILE, 'email_signature': SIGNATURE_FILE}


def _kit():
    return BrandKit.objects.first() or BrandKit()


def _remember(element, entry):
    kit = BrandKit.objects.first() or BrandKit.objects.create()
    kit.adopted = {**(kit.adopted or {}), element: entry}
    kit.save(update_fields=['adopted', 'updated_at'])


def choices(asset):
    """The files of a finished design that can be taken into use (more than one: the person chooses)."""
    pattern = FILE_OF.get(asset.element)
    if not pattern or asset.status != BrandAsset.DONE:
        return []
    return [f for f in asset.files.all() if pattern.match(f.name)]


def _read(f):
    with f.file.storage.open(f.file.name, 'rb') as handle:
        return handle.read()


def use_letterhead(company, f, language):
    letterheads.save(company, language, ContentFile(_read(f)), 'letterhead.png', 'created')
    if language == company.main_language:
        # the stored file name tells later whether this design is still the one printed on (an upload replaces it)
        _remember('letterhead', {'asset': f.asset_id, 'file': company.letterhead.name})


def use_signature(f):
    _remember('email_signature', {'asset': f.asset_id, 'file': f.name})


def stop_signature():
    kit = BrandKit.objects.first()
    if kit and 'email_signature' in (kit.adopted or {}):
        kit.adopted = {k: v for k, v in kit.adopted.items() if k != 'email_signature'}
        kit.save(update_fields=['adopted', 'updated_at'])


def current(company, element):
    """The studio design in use for a piece, or None (nothing, or the company uploaded its own file since)."""
    entry = (_kit().adopted or {}).get(element)
    if not entry:
        return None
    if element == 'letterhead' and (not company.letterhead or company.letterhead.name != entry.get('file')):
        return None
    return BrandAsset.objects.filter(pk=entry.get('asset'), status=BrandAsset.DONE).first()


def adopt_first(asset, company):
    """Called when a design is finished: taken into use only when nothing holds its place yet. Never fails the paid job."""
    try:
        found = choices(asset)
        if len(found) != 1:
            return
        company = Company.objects.get(pk=company.pk)
        if asset.element == 'letterhead' and not company.letterhead:
            use_letterhead(company, found[0], company.main_language)
        elif asset.element == 'email_signature' and not (_kit().adopted or {}).get('email_signature'):
            use_signature(found[0])
    except Exception:
        logger.warning('Design %s could not be taken into use', asset.pk, exc_info=True)


def signature_html():
    """The signature in use, safe for a message, its logo written {{logo}}; '' when there is none."""
    from apps.mail import htmlsafe
    entry = (_kit().adopted or {}).get('email_signature')
    if not entry:
        return ''
    asset = BrandAsset.objects.filter(pk=entry.get('asset'), status=BrandAsset.DONE).first()
    f = asset.files.filter(name=entry.get('file')).first() if asset else None
    if f is None:
        return ''
    html = re.sub(r'src="[^"]*logo-for-email\.png"', 'src="{{logo}}"', _read(f).decode('utf-8', 'replace'))
    return htmlsafe.clean(html, template=True)[0]


def status(company):
    """One row per piece for the studio's "in use" panel."""
    rows = []
    for element in PIECES:
        used = current(company, element)
        latest = BrandAsset.objects.filter(element=element, status=BrandAsset.DONE).first()
        newer = latest if latest and (used is None or latest.pk != used.pk) else None
        found = choices(newer) if newer else []
        rows.append({'element': element, 'used': used, 'newer': newer, 'file': found[0] if len(found) == 1 else None,
                     'own_file': element == 'letterhead' and used is None and bool(company.letterhead)})
    return rows
