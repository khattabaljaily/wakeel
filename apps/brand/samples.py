"""Live samples: what each piece of the identity studio looks like, drawn from the company's own identity before anything is bought.

A card with an empty icon sells nothing, so the studio shows every piece as a small sample made from the company's logo, colours, fonts
and details. The samples are made by enjaz-docai without the AI model (only the logo uses it), so they cost nothing: a free background job
draws them once, and they are kept (encrypted, like every private file) under a fingerprint of the identity. When the identity changes
(a new logo, colour, font, name or detail, or a new design library) the fingerprint changes and the samples are drawn again."""
import hashlib
import io
import json
import logging
import re
from importlib import metadata

from django.core.files.base import ContentFile
from enjaz_docai import brand
from PIL import Image

from apps.core import throttle
from apps.core.storage import private_storage
from apps.core.tenancy import company_context
from apps.jobs.models import Job

from . import service

logger = logging.getLogger(__name__)
FUNC = 'apps.brand.samples.run'
VERSION = '1'                         # raise it to draw every sample again
WIDTH = 720                           # the longest side of a sample, in pixels
# The element of the studio -> the file of its build that stands for it (a regular expression on the file's name)
PICK = {
    'letterhead': r'^letterhead\.png$', 'business_card': r'^business-card-1\.png$', 'envelope': r'^envelope\.png$', 'invoice': r'^invoice\.png$',
    'receipt': r'^receipt\.png$', 'file_jacket': r'^file-jacket-1\.png$', 'email_signature': r'^signature-1-[a-z]+\.png$',
    'social_kit': r'^facebook-cover-\d+x\d+\.png$', 'pattern': r'^pattern-1-half-drop-on-light\.png$', 'guidelines': r'^brand-guidelines-1\.png$',
    'colors': r'^colors\.png$', 'typography': r'^typography\.png$', 'favicon': None, 'deck_template': None}
ELEMENTS = tuple(PICK)


def fingerprint(company, kit):
    data = service.kit_dict(company, kit)
    blob = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f'{VERSION}|{metadata.version("enjaz-docai")}|{blob}'.encode()).hexdigest()[:16]


def path(company_id, fp, element):
    return f'{company_id}/brand-samples/{fp}/{element}.png'


def status(company, kit):
    """(fingerprint, {element: True when its sample exists})"""
    fp, storage = fingerprint(company, kit), private_storage()
    return fp, {element: storage.exists(path(company.pk, fp, element)) for element in ELEMENTS}


def ensure(company, user, fp, have):
    """Queue the free job that draws the missing samples, unless one is already waiting or running, or it has been tried too often for
    this identity (a piece that cannot be drawn must not queue a job on every visit). Returns True when samples are still to come."""
    if all(have.values()):
        return False
    if Job.objects.filter(company=company, kind=Job.Kind.CALL, params__func=FUNC,
                          status__in=[Job.Status.PENDING, Job.Status.RUNNING]).exists():
        return True
    if throttle.hit(throttle.key('brand-samples', company.pk, fp), 3600) > 3:
        return False
    Job.enqueue(company, Job.Kind.CALL, user, func=FUNC)
    return True


def _pick(element, files):
    if element == 'favicon':
        sizes = [(int(m.group(1)), name) for name in files if (m := re.match(r'^icon-(\d+)\.png$', name))]
        return max(sizes)[1] if sizes else None
    if element == 'deck_template':
        return next((name for name in files if name.endswith('.pdf')), None)
    pattern = re.compile(PICK[element])
    return next((name for name in sorted(files) if pattern.match(name)), None)


def render(element, data):
    """The PNG bytes of one sample, drawn from the identity `data` (service.kit_dict)."""
    result = brand.build(element, 'standard', data, None, workers=1)
    if not result.get('ok'):
        raise RuntimeError(f'{element}: {result.get("code")}')
    files = result['files']
    name = _pick(element, files)
    if name is None:
        raise RuntimeError(f'{element}: nothing to show')
    raw = files[name]
    if name.endswith('.pdf'):
        from enjaz_docai.brand_ctx import pdf_pages_png
        raw = pdf_pages_png(raw, 1000)[0]
    with Image.open(io.BytesIO(raw)) as image:
        image = image.convert('RGBA') if image.mode in ('RGBA', 'LA', 'P') else image.convert('RGB')
        image.thumbnail((WIDTH, WIDTH))
        out = io.BytesIO()
        image.save(out, 'PNG', optimize=True)
    return out.getvalue()


def run(job):
    """The free job: draw the samples that are missing for the identity as it is now, and drop the samples of older identities."""
    company, storage, made = job.company, private_storage(), 0
    with company_context(company):
        kit = service.get_kit(create=False)
        data, fp = service.kit_dict(company, kit), fingerprint(company, kit)
        for element in ELEMENTS:
            name = path(company.pk, fp, element)
            if storage.exists(name):
                continue
            try:
                storage.save(name, ContentFile(render(element, data)))
                made += 1
            except Exception:                       # one piece that cannot be drawn must not stop the others
                logger.warning('Brand sample %s could not be drawn for company %s', element, company.pk, exc_info=True)
        _prune(storage, company.pk, fp)
    return f'{made} samples'


def _prune(storage, company_id, keep):
    try:
        folders, _files = storage.listdir(f'{company_id}/brand-samples')
        for folder in folders:
            if folder != keep:
                for old in storage.listdir(f'{company_id}/brand-samples/{folder}')[1]:
                    storage.delete(f'{company_id}/brand-samples/{folder}/{old}')
    except (FileNotFoundError, OSError):
        pass
