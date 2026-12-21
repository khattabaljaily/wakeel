import io
import json
import logging
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.files.storage import default_storage
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST
from PIL import Image

from apps.ai.brand import BRAND_SCHEMA, draft_brand
from apps.ai.client import AIError
from apps.audit import log as audit
from apps.core import throttle
from apps.audit.models import AuditEvent
from apps.core.redirects import safe_next

from .logo import remove_background
from . import tables
from .decorators import company_required
from .forms import AutopilotForm, CompanyForm, MediaUploadForm, MemberAddForm
from .middleware import SESSION_KEY
from .models import Company, MediaAsset, Membership
from .scrape import FetchError, read_site, safe_get
from .visual import look_at
from .forms import BILINGUAL_FIELDS
from .suggest import suggest_details

AUTOFILL_LOGO_DIR = 'tmp/autofill'
AUTOFILL_LOGO_RE = re.compile(r'^' + re.escape(settings.MEDIA_URL) + AUTOFILL_LOGO_DIR + r'/([0-9a-f]{32})\.png$')

logger = logging.getLogger(__name__)


def _attach_logo(request, company, form):
    """Download the logo found by the website autofill, unless the user uploaded one."""
    url = form.cleaned_data.get('logo_url')
    if not url or 'logo' in request.FILES:
        return
    try:
        local = AUTOFILL_LOGO_RE.match(urlparse(url).path)
        if local:  # captured from the site by the visual probe and kept on our side
            with default_storage.open(f'{AUTOFILL_LOGO_DIR}/{local.group(1)}.png', 'rb') as f:
                data = f.read()
        else:
            _url, _type, data = safe_get(url, accept='image/*', max_bytes=2 * 1024 * 1024)
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
            ext = (im.format or 'png').lower()
    except (FetchError, OSError, SyntaxError, ValueError) as exc:
        logger.info('Could not use logo %s: %s', url, exc)
        return
    clean = remove_background(data)
    if clean is not data:
        data, ext = clean, 'png'
    company.logo.save(f'{company.slug}.{ext}', ContentFile(data), save=True)


@login_required
def create(request):
    form = CompanyForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            company = form.save()
            Membership.objects.create(company=company, user=request.user, role=Membership.Role.OWNER)
        _attach_logo(request, company, form)
        request.session[SESSION_KEY] = company.pk
        messages.success(request, _('تم إنشاء مساحة عمل «%(name)s». ابدأ الآن بإعداد خطة المحتوى الأولى.') % {'name': company.name})
        return redirect('content:plan_create')
    return render(request, 'companies/create.html', {'form': form, 'first_company': request.company is None})


@login_required
def status(request):
    """Shown instead of the app while the company awaits approval, or is suspended or expired."""
    company = request.company
    if company is None:
        return redirect('companies:create')
    if company.is_usable or request.user.is_superuser:
        return redirect('core:dashboard')
    return render(request, 'companies/status.html', {'target': company})


@company_required(manage=True)
def brand(request):
    form = CompanyForm(request.POST or None, request.FILES or None, instance=request.company)
    if request.method == 'POST' and form.is_valid():
        company = form.save()
        _attach_logo(request, company, form)
        # Every design uses the brand kit, so mark all images for re-rendering.
        company.posts.update(image_stale=True)
        messages.success(request, _('تم حفظ هوية العلامة. أعد تصميم الصور لتطبيق التغييرات.'))
        return redirect('companies:brand')
    from apps.content import learning
    return render(request, 'companies/brand.html', {'form': form, 'lessons': request.company.lessons,
                                                    'pending_signals': learning.pending(request.company).count()})


@login_required
@require_POST
def switch(request, pk):
    membership = get_object_or_404(Membership, company_id=pk, user=request.user)
    request.session[SESSION_KEY] = membership.company_id
    return safe_next(request, 'core:dashboard')


@company_required
def team(request):
    company = request.company
    form = MemberAddForm(request.POST or None, company=company)
    if request.method == 'POST':
        if not request.membership.can_manage:
            messages.error(request, _('إدارة الفريق متاحة للمالك والمديرين فقط.'))
            return redirect('companies:team')
        if form.is_valid():
            Membership.objects.create(company=company, user=form.user, role=form.cleaned_data['role'])
            messages.success(request, _('تمت إضافة العضو.'))
            return redirect('companies:team')
    members = list(company.memberships.select_related('user').order_by('created_at'))
    table = tables.members()
    return render(request, 'companies/team.html', {
        'form': form, 'members': members, 'roles': Membership.Role.choices,
        'table': table, 'rows': table.rows(members, request, {'roles': Membership.Role.choices}),
    })


@company_required(manage=True)
@require_POST
def member_update(request, pk):
    member = get_object_or_404(Membership, pk=pk, company=request.company)
    if member.role == Membership.Role.OWNER:
        messages.error(request, _('لا يمكن تعديل صلاحيات مالك الشركة أو إزالته.'))
    elif request.POST.get('action') == 'remove':
        member.delete()
        messages.success(request, _('تمت إزالة العضو.'))
    elif request.POST.get('role') in (Membership.Role.ADMIN, Membership.Role.EDITOR, Membership.Role.VIEWER, Membership.Role.CLIENT):
        member.role = request.POST['role']
        member.save(update_fields=['role'])
        messages.success(request, _('تم تحديث الدور.'))
    return redirect('companies:team')


@company_required
def media(request):
    form = MediaUploadForm(request.POST or None, request.FILES or None)
    if request.method == 'POST':
        if not request.membership.can_edit:
            messages.error(request, _('صلاحيتك في هذه الشركة للمشاهدة فقط.'))
            return redirect('companies:media')
        files = request.FILES.getlist('file')
        if files:
            added = 0
            for f in files:
                single = MediaUploadForm({'title': request.POST.get('title', ''), 'tags': request.POST.get('tags', '')}, {'file': f})
                if single.is_valid():
                    asset = single.save(commit=False)
                    asset.company, asset.uploaded_by = request.company, request.user
                    asset.save()
                    added += 1
            messages.success(request, _('تم رفع %(count)s صورة.') % {'count': added})
            return redirect('companies:media')
    assets = MediaAsset.objects.filter(company=request.company)
    return render(request, 'companies/media.html', {'form': form, 'assets': assets})


@company_required(edit=True)
@require_POST
def media_delete(request, pk):
    media = get_object_or_404(MediaAsset, pk=pk, company=request.company)
    audit.record(request, AuditEvent.MEDIA_DELETED, f'Photo {media.pk}', title=(media.title or media.file.name)[:100])
    media.delete()
    messages.success(request, _('تم حذف الصورة.'))
    return redirect('companies:media')


@login_required
@require_POST
def autofill(request):
    """Read a website and return a draft brand kit for the form to fill in."""
    try:
        url = json.loads(request.body or b'{}').get('url', '')
    except json.JSONDecodeError:
        url = ''
    if not url.strip():
        return JsonResponse({'error': _('أدخل رابط الموقع أولاً.')}, status=400)
    try:
        site = read_site(url)
    except FetchError as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    if len(site['text']) < 200:
        return JsonResponse({'error': _('لم نجد نصوصاً كافية في الموقع لفهم نشاط الشركة. املأ الحقول يدوياً.')}, status=400)
    # The visual probe (logo + colours through headless Chrome) runs while the AI reads the text.
    with ThreadPoolExecutor(max_workers=1) as pool:
        visuals = pool.submit(look_at, site['url'])
        try:
            from apps.core import language
            result = draft_brand(site, language.name(request.LANGUAGE_CODE))
        except AIError as exc:
            return JsonResponse({'error': str(exc)}, status=400)
        visuals = visuals.result()

    enums = {k: v['enum'] for k, v in BRAND_SCHEMA['properties'].items() if 'enum' in v}
    fields = {}
    for key, value in result.data.items():
        value = str(value or '').strip()
        if key in BRAND_SCHEMA['properties'] and value and (key not in enums or value in enums[key]):
            fields[key] = value
    fields.update(site['contacts'])
    fields['website'] = site['url'].rstrip('/')
    tz = guess_timezone(fields.get('country'), [fields.get('phone'), fields.get('whatsapp')])
    if tz:
        fields['timezone'] = tz
        fields.setdefault('country', TIMEZONE_COUNTRY[tz])
    logo_url = _keep_logo(visuals['logo_png']) if visuals['logo_png'] else site['logo_url']
    return JsonResponse({'fields': fields, 'colors': visuals['colors'] or site['colors'], 'logo_url': logo_url})


SUGGEST_LIMIT = (30, 3600)      # free for the subscriber, so each account has a ceiling


@login_required
@require_POST
def suggest(request):
    """Fill the details of one language from the other (free). The person reviews them before saving."""
    try:
        body = json.loads(request.body or b'{}')
        target, values = body['to'], body['values']
        values = {key: str(values.get(key) or '').strip()[:400] for key in BILINGUAL_FIELDS}
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        return JsonResponse({'error': _('The request is not valid.')}, status=400)
    values = {key: value for key, value in values.items() if value}
    if target not in ('ar', 'en') or not values:
        return JsonResponse({'error': _('Fill in the details in one language first.')}, status=400)
    limit, window = SUGGEST_LIMIT
    if throttle.hit(throttle.key('suggest', request.user.pk), window) > limit:
        return JsonResponse({'error': _('You have asked for many suggestions. Please try again in an hour.')}, status=429)
    try:
        result = suggest_details(values, target)
    except AIError as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    return JsonResponse({'values': {key: str(result.data.get(key) or '').strip()[:400] for key in values}})


# Country (as the AI or the user writes it, Arabic or English) or phone prefix -> timezone choice.
# These names are matched against data, so they are not translated.
COUNTRY_TIMEZONES = {
    'Africa/Khartoum': ('السودان', 'sudan'),
    'Asia/Qatar': ('قطر', 'qatar'),
    'Asia/Riyadh': ('السعودية', 'saudi'),
    'Asia/Dubai': ('الإمارات', 'emirates', 'uae'),
    'Africa/Cairo': ('مصر', 'egypt'),
    'Asia/Kuwait': ('الكويت', 'kuwait'),
    'Asia/Muscat': ('عمان', 'عُمان', 'oman'),
    'Asia/Bahrain': ('البحرين', 'bahrain'),
    'Asia/Amman': ('الأردن', 'jordan'),
    'Europe/London': ('المملكة المتحدة', 'بريطانيا', 'united kingdom', 'england', 'britain'),
}
PHONE_TIMEZONES = {'249': 'Africa/Khartoum', '974': 'Asia/Qatar', '966': 'Asia/Riyadh', '971': 'Asia/Dubai',
                   '965': 'Asia/Kuwait', '968': 'Asia/Muscat', '973': 'Asia/Bahrain', '962': 'Asia/Amman',
                   '20': 'Africa/Cairo', '44': 'Europe/London'}
TIMEZONE_COUNTRY = {'Africa/Khartoum': _('السودان'), 'Asia/Qatar': _('قطر'), 'Asia/Riyadh': _('السعودية'), 'Asia/Dubai': _('الإمارات'),
                    'Africa/Cairo': _('مصر'), 'Asia/Kuwait': _('الكويت'), 'Asia/Muscat': _('عُمان'), 'Asia/Bahrain': _('البحرين'),
                    'Asia/Amman': _('الأردن'), 'Europe/London': _('المملكة المتحدة')}


def guess_timezone(country, phones):
    """Timezone from the country name, else from the international prefix of a phone number."""
    name = (country or '').strip().lower()
    for tz, names in COUNTRY_TIMEZONES.items():
        if name and any(n in name for n in names):
            return tz
    for phone in phones:
        digits = re.sub(r'\D', '', phone or '').lstrip('0')
        for prefix in sorted(PHONE_TIMEZONES, key=len, reverse=True):
            if digits.startswith(prefix) and len(digits) > 8:
                return PHONE_TIMEZONES[prefix]
    return ''


def _keep_logo(png):
    """Store a captured logo until the form is saved; clears captures older than a day."""
    try:
        _dirs, names = default_storage.listdir(AUTOFILL_LOGO_DIR)
    except FileNotFoundError:
        names = []
    for name in names:
        path = f'{AUTOFILL_LOGO_DIR}/{name}'
        if time.time() - default_storage.get_modified_time(path).timestamp() > 86400:
            default_storage.delete(path)
    name = default_storage.save(f'{AUTOFILL_LOGO_DIR}/{uuid.uuid4().hex}.png', ContentFile(png))
    return default_storage.url(name)


@company_required(manage=True)
@require_POST
def delete_company(request):
    """Delete the current company and everything in it. Owner only; the name must be typed to confirm."""
    company = request.company
    if request.membership.role != Membership.Role.OWNER:
        messages.error(request, _('حذف الشركة متاح لمالكها فقط.'))
        return redirect('companies:brand')
    if request.POST.get('confirm_name', '').strip() != company.name.strip():
        messages.error(request, _('الاسم المكتوب لا يطابق اسم الشركة، فلم يُحذف شيء.'))
        return redirect('companies:brand')
    name = company.name
    logger.warning('Company %s (%s) deleted by its owner %s', company.pk, name, request.user.email)    # its own log goes with it
    company.delete()
    request.session.pop(SESSION_KEY, None)
    messages.success(request, _('تم حذف «%(name)s» وكل بياناتها نهائياً.') % {'name': name})
    return redirect('core:dashboard')


@company_required
@require_POST
def leave_company(request):
    if request.membership.role == Membership.Role.OWNER:
        messages.error(request, _('لا يمكن لمالك الشركة مغادرتها. يمكنك حذف الشركة من صفحة هوية العلامة.'))
        return redirect('companies:team')
    name = request.company.name
    request.membership.delete()
    request.session.pop(SESSION_KEY, None)
    messages.success(request, _('غادرت «%(name)s».') % {'name': name})
    return redirect('core:dashboard')



@company_required(manage=True)
@require_POST
def lessons(request):
    """The brand page's "what Wakeel learned" list: add or delete a lesson, or learn from pending feedback now."""
    from apps.content import learning
    from apps.jobs.models import Job

    company, action = request.company, request.POST.get('action')
    if action == 'add':
        text = request.POST.get('text', '').strip()[:300]
        if text and len(learning.manual_lessons(company)) < learning.MANUAL_MAX:
            company.lessons = [{'text': text, 'manual': True}] + list(company.lessons)
            company.save(update_fields=['lessons'])
            messages.success(request, _('أضيفت القاعدة، وسيلتزم بها وكيل من الآن.'))
    elif action == 'delete':
        try:
            index = int(request.POST.get('index', ''))
            lessons = list(company.lessons)
            lessons.pop(index)
        except (ValueError, IndexError):
            return redirect(reverse('companies:brand') + '#lessons')
        company.lessons = lessons
        company.save(update_fields=['lessons'])
        messages.success(request, _('حُذفت القاعدة.'))
    elif action == 'paper_delete':                    # a correction of a document Wakeel should not learn from
        try:
            index = int(request.POST.get('index', ''))
            rows = list(company.paper_corrections)
            rows.pop(index)
        except (ValueError, IndexError):
            return redirect(reverse('companies:brand') + '#paper-lessons')
        company.paper_corrections = rows
        company.save(update_fields=['paper_corrections'])
        messages.success(request, _('Deleted.'))
        return redirect(reverse('companies:brand') + '#paper-lessons')
    elif action == 'learn' and learning.pending(company).exists():
        if not Job.objects.filter(company=company, kind=Job.Kind.LEARN, status__in=[Job.Status.PENDING, Job.Status.RUNNING]).exists():
            Job.enqueue(company, Job.Kind.LEARN, request.user)
        messages.info(request, _('يراجع وكيل ملاحظاتكم الآن؛ حدّث الصفحة بعد دقيقة لترى ما تعلّمه.'))
    return redirect(reverse('companies:brand') + '#lessons')


@company_required(manage=True)
def autopilot(request):
    from apps.content.autopilot import _defaults, next_month
    from apps.content.models import ContentPlan

    company = request.company
    if request.method == 'GET' and not company.autopilot_platforms:
        company.autopilot_platforms, company.autopilot_posts_per_week = _defaults(company)
    form = AutopilotForm(request.POST or None, instance=company)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('تم تشغيل المخطط الآلي.') if company.autopilot else _('تم إيقاف المخطط الآلي.'))
        return redirect('companies:autopilot')
    from apps.social.views import meta_open
    today = timezone.localdate()
    upcoming = next_month(today)
    run_on = today.replace(day=company.autopilot_day) if today.day <= company.autopilot_day else \
        upcoming.replace(day=company.autopilot_day)
    return render(request, 'companies/autopilot.html', {
        'form': form, 'run_on': run_on, 'upcoming': upcoming,
        'upcoming_plan': ContentPlan.objects.filter(company=company, month=upcoming).first(),
        'auto_publish': company.auto_publish,
        'publish_soon': settings.META_ENABLED and not meta_open(request.user),     # Facebook/Instagram publishing is not open to everyone yet
    })
