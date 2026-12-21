import datetime

from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.companies.decorators import company_required
from apps.content.forms import ARABIC_MONTHS
from apps.content.models import ContentPlan, Post
from apps.core.attention import overview as product_overview, waiting
from apps.jobs.models import Job


# The date the terms and privacy texts last changed; update it with them.
LEGAL_UPDATED = datetime.date(2026, 11, 19)


def _legal_entity(lang):
    """Who provides the service, as the public pages name it: the owner's setting if there is one, else the product's default
    operator. Enjaz develops Wakeel and the operator runs it for the company (the same model as the other Enjaz products)."""
    from django.conf import settings
    from apps.companies import operators
    configured = settings.LEGAL_ENTITY if lang == 'en' else settings.LEGAL_ENTITY_AR
    return configured or operators.registry.default(operators.PRODUCT).name(lang)


def _developer(lang):
    from apps.companies import operators
    return operators.registry.developer(lang, operators.PRODUCT)['name']


def _public_page(request, template, page, **context):
    """A public page whose text lives in one template per language (core/legal/<page>_<ar|en>.html)."""
    from django.conf import settings
    from django.utils.translation import get_language
    lang = 'en' if (get_language() or '').startswith('en') else 'ar'
    return render(request, template, {
        'body_template': f'core/legal/{page}_{lang}.html', 'updated': LEGAL_UPDATED,
        'support_email': settings.SUPPORT_EMAIL, 'site_url': settings.SITE_URL,
        'legal_entity': _legal_entity(lang), 'developer': _developer(lang), **context,
    })


def terms(request):
    return _public_page(request, 'core/legal.html', 'terms', page_title=_('شروط الاستخدام'), page_icon='bi-file-earmark-text',
                        page_lead=_('القواعد التي تنظّم استخدامك لوكيل، وما لك وما عليك.'))


def privacy(request):
    return _public_page(request, 'core/legal.html', 'privacy', page_title=_('سياسة الخصوصية'), page_icon='bi-shield-lock',
                        page_lead=_('ما البيانات التي نجمعها، ولماذا، وكيف تتحكم بها وتحذفها.'))


def about(request):
    return _public_page(request, 'core/about.html', 'about', page_title=_('عن وكيل'))


def home(request):
    if request.user.is_authenticated:
        return redirect('ops:overview' if request.user.is_superuser else 'core:dashboard')
    return render(request, 'core/home.html')


@company_required(client=True)
def dashboard(request):
    company = request.company
    now = timezone.localtime()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = (month_start + datetime.timedelta(days=32)).replace(day=1)
    plans = ContentPlan.objects.filter(company=company)
    current_plan = plans.filter(month=month_start.date()).first()
    if current_plan is None:
        # Plans are usually prepared ahead, so near a month's end the one worth showing is next month's.
        current_plan = plans.filter(month=next_month.date()).first()
        if current_plan is not None:
            month_start = next_month
            next_month = (month_start + datetime.timedelta(days=32)).replace(day=1)
    # Late in the month, nudge the team to prepare the next one before it starts.
    upcoming_month = (now.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
    plan_reminder = None
    if now.day >= 20 and not plans.filter(month=upcoming_month.date()).exists():
        plan_reminder = f'{ARABIC_MONTHS[upcoming_month.month - 1]} {upcoming_month.year}'
    month_posts = Post.objects.filter(company=company, scheduled_at__gte=month_start, scheduled_at__lt=next_month)
    counts = month_posts.aggregate(
        total=Count('pk'),
        review=Count('pk', filter=Q(status=Post.Status.REVIEW)),
        approved=Count('pk', filter=Q(status=Post.Status.APPROVED)),
        published=Count('pk', filter=Q(status=Post.Status.PUBLISHED)),
    )
    upcoming = (Post.objects.filter(company=company, scheduled_at__gte=now)
                .exclude(status=Post.Status.PUBLISHED).order_by('scheduled_at')[:6])
    overdue = Post.objects.filter(company=company, scheduled_at__lt=now,
                                  status__in=[Post.Status.APPROVED, Post.Status.REVIEW]).count()
    return render(request, 'core/dashboard.html', {
        'counts': counts,
        'upcoming': upcoming,
        'overdue': overdue,
        'current_plan': current_plan,
        'month_label': f'{ARABIC_MONTHS[month_start.month - 1]} {month_start.year}',
        'month_name': ARABIC_MONTHS[month_start.month - 1],
        'plans': plans[:4],
        'plan_reminder': plan_reminder,
        'waiting': waiting(company, request.user, request.membership),
        'overview': product_overview(company, request.user, request.membership),
        'running_jobs': Job.objects.filter(company=company, status__in=[Job.Status.PENDING, Job.Status.RUNNING]).count(),
        'now': now,
    })


@company_required
def search(request):
    """One search over the whole company (apps.core.search). Not for an outside client of the company."""
    from apps.core import search as finder
    query = (request.GET.get('q') or '').strip()[:finder.MAX_QUERY]
    groups = finder.search(request, query) if query else []
    return render(request, 'core/search.html', {'q': query, 'groups': groups, 'total': sum(len(g['items']) for g in groups)})


# --- Installable app (PWA) ---------------------------------------------------

def _asset_version():
    """Changes whenever the app's own CSS/JS change, so the service worker refreshes its cache."""
    import os
    from django.conf import settings as s
    stamps = [int(os.path.getmtime(s.BASE_DIR / 'static' / p)) for p in ('css/app.css', 'js/app.js')]
    return str(max(stamps))


def manifest(request):
    from django.http import JsonResponse
    from django.templatetags.static import static
    return JsonResponse({
        'name': _('وكيل · عمل شركتك في مكان واحد'),
        'short_name': _('وكيل'),
        'description': _('يخطط لمحتوى شركتك، ويكتبه، ويصممه، وينشره.'),
        'lang': 'ar', 'dir': 'rtl',
        'start_url': '/app/?source=pwa', 'scope': '/', 'id': '/app/',
        'display': 'standalone', 'orientation': 'portrait',
        'background_color': '#f5f6fb', 'theme_color': '#12112a',
        'icons': [
            {'src': static('img/icon-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('img/icon-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('img/icon-maskable-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
        'shortcuts': [
            {'name': _('التقويم'), 'url': '/app/calendar/'},
            {'name': _('المنشورات'), 'url': '/app/posts/'},
            {'name': _('خطة جديدة'), 'url': '/app/plans/new/'},
        ],
    }, content_type='application/manifest+json', json_dumps_params={'ensure_ascii': False})


def service_worker(request):
    response = render(request, 'core/sw.js', {'version': _asset_version()}, content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response


def offline(request):
    return render(request, 'core/offline.html')


def set_language(request):
    """Switch the interface language: remembered on the account (or in a cookie before signing in)."""
    from django.conf import settings
    from django.http import HttpResponseNotAllowed
    from django.utils.http import url_has_allowed_host_and_scheme

    from .middleware import SUPPORTED

    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    language = request.POST.get('language')
    target = request.POST.get('next') or request.META.get('HTTP_REFERER') or '/'
    if not url_has_allowed_host_and_scheme(target, {request.get_host()}, require_https=request.is_secure()):
        target = '/'
    response = redirect(target)
    if language in SUPPORTED:
        if request.user.is_authenticated:
            request.user.language = language
            request.user.save(update_fields=['language'])
        response.set_cookie(settings.LANGUAGE_COOKIE_NAME, language, max_age=settings.LANGUAGE_COOKIE_AGE,
                            samesite='Lax', secure=request.is_secure())
    return response
