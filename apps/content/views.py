import datetime

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import CharField, Q
from django.db.models.functions import Cast
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from apps.ai.planner import posts_count
from apps.companies.decorators import company_required
from apps.companies.models import MediaAsset
from apps.credits import catalog, charging, jobs as credit_jobs, quote as quotes
from apps.jobs.models import Job
from apps.jobs.runner import worker_alive
from apps.studio.designs import MOTIFS, SCHEMES, SIZES, TEMPLATES, V2_LAYOUTS
from apps.studio.render import palette

from apps.whatsapp.services import available as whatsapp_available

from .copies import variant_choices
from .forms import ARABIC_MONTHS, PlanForm, PostForm
from . import learning
from .models import ContentPlan, Platform, Post
from .occasions import between as in_range
from apps.social.services import PUBLISHABLE_FORMATS, targets as publish_targets
from apps.audit import log as audit
from apps.audit.models import AuditEvent
from apps.core.redirects import safe_next

from .review import share_url
from .services import default_size, start_post_from_document

WEEKDAYS = [_('الأحد'), _('الإثنين'), _('الثلاثاء'), _('الأربعاء'), _('الخميس'), _('الجمعة'), _('السبت')]


# --- Plans ------------------------------------------------------------------

@company_required
def plan_list(request):
    plans = ContentPlan.objects.filter(company=request.company).prefetch_related('posts')
    return render(request, 'content/plan_list.html', {'plans': plans})


@company_required(edit=True)
def plan_create(request):
    form = PlanForm(request.POST or None, initial={'source': request.GET.get('source')})
    if request.method == 'POST' and form.is_valid():
        plan = form.save(commit=False)
        plan.company, plan.created_by = request.company, request.user
        plan.source = form.cleaned_data.get('source')
        quote = quotes.make('generate_plan', posts_count(plan))
        charging.ensure_can_afford(request.company, request.user, quote, credit_jobs.expected_points(request.POST))
        with transaction.atomic():   # a refused payment leaves no plan stuck in "generating"
            plan.save()
            job = Job.enqueue(request.company, Job.Kind.GENERATE_PLAN, request.user, expected_points=quote.total, plan_id=plan.pk)
        return redirect(f'{plan.get_absolute_url()}?job={job.pk}')
    return render(request, 'content/plan_form.html', {
        'form': form, 'plan_prices': credit_jobs.price_table('generate_plan'),
        'wallet': charging.get_wallet(request.company), 'wallet_amount': catalog.money(charging.get_wallet(request.company).balance)})


@company_required
def plan_detail(request, pk):
    plan = get_object_or_404(ContentPlan, pk=pk, company=request.company)
    job = None
    if plan.status == ContentPlan.Status.GENERATING:
        job = Job.objects.filter(company=request.company, kind=Job.Kind.GENERATE_PLAN,
                                 params__plan_id=plan.pk).order_by('-created_at').first()
    render_job = (Job.objects.filter(company=request.company, kind=Job.Kind.RENDER_PLAN, params__plan_id=plan.pk,
                                     status__in=[Job.Status.PENDING, Job.Status.RUNNING]).first())
    posts = plan.posts.select_related('background').order_by('scheduled_at')
    return render(request, 'content/plan_detail.html', {
        'review_ids': [p.pk for p in posts if p.status == Post.Status.REVIEW],
        'regen_quote': quotes.make('generate_plan', posts_count(plan)),
        'plan': plan, 'posts': posts, 'job': job, 'render_job': render_job, 'worker_alive': worker_alive(),
        'month_name': ARABIC_MONTHS[plan.month.month - 1],
        'month_label': f'{ARABIC_MONTHS[plan.month.month - 1]} {plan.month.year}',
        'share_url': share_url(plan),
        'whatsapp_ready': request.membership.can_manage and plan.status == ContentPlan.Status.READY and whatsapp_available(request.company),
    })


@company_required(edit=True)
@require_POST
def plan_regenerate(request, pk):
    plan = get_object_or_404(ContentPlan, pk=pk, company=request.company)
    quote = quotes.make('generate_plan', posts_count(plan))
    charging.ensure_can_afford(request.company, request.user, quote, credit_jobs.expected_points(request.POST))
    with transaction.atomic():
        plan.status, plan.error = ContentPlan.Status.GENERATING, ''
        plan.save(update_fields=['status', 'error'])
        job = Job.enqueue(request.company, Job.Kind.GENERATE_PLAN, request.user, expected_points=quote.total, plan_id=plan.pk)
    return redirect(f'{plan.get_absolute_url()}?job={job.pk}')


@company_required(manage=True)
@require_POST
def plan_delete(request, pk):
    plan = get_object_or_404(ContentPlan, pk=pk, company=request.company)
    audit.record(request, AuditEvent.PLAN_DELETED, f'Plan {plan.pk}', title=str(plan)[:100], posts=plan.posts.count())
    plan.posts.all().delete()
    plan.delete()
    messages.success(request, _('تم حذف الخطة ومنشوراتها.'))
    return redirect('content:plan_list')


# --- Calendar ---------------------------------------------------------------

@company_required
def calendar_view(request):
    today = timezone.localdate()
    try:
        month = datetime.date.fromisoformat(request.GET.get('month', '') + '-01')
    except ValueError:
        month = today.replace(day=1)
    prev_month = (month - datetime.timedelta(days=1)).replace(day=1)
    next_month = (month + datetime.timedelta(days=32)).replace(day=1)

    # Weeks start on Sunday; pad the grid to whole weeks.
    start = month - datetime.timedelta(days=(month.weekday() + 1) % 7)
    end = next_month + datetime.timedelta(days=(6 - (next_month.weekday() + 1) % 7) % 7)
    tz = request.company.tzinfo
    posts = Post.objects.filter(
        company=request.company,
        scheduled_at__gte=datetime.datetime.combine(start, datetime.time.min, tzinfo=tz),
        scheduled_at__lt=datetime.datetime.combine(end + datetime.timedelta(days=1), datetime.time.min, tzinfo=tz),
    ).order_by('scheduled_at')
    by_day = {}
    now = timezone.now()
    for post in posts:
        post.is_overdue = post.status in OVERDUE_STATUSES and post.scheduled_at < now
        by_day.setdefault(timezone.localtime(post.scheduled_at).date(), []).append(post)

    weeks, day = [], start
    while day <= end:
        weeks.append([{'date': d, 'posts': by_day.get(d, []), 'in_month': d.month == month.month, 'today': d == today}
                      for d in (day + datetime.timedelta(days=i) for i in range(7))])
        day += datetime.timedelta(days=7)

    occasions = {}
    for o in in_range(request.company, start, end):
        occasions.setdefault(o['date'], []).append(o)
    for week in weeks:
        for cell in week:
            cell['occasions'] = occasions.get(cell['date'], [])

    unscheduled = Post.objects.filter(company=request.company, scheduled_at__isnull=True).count()
    return render(request, 'content/calendar.html', {
        'weeks': weeks, 'weekdays': WEEKDAYS, 'month': month,
        'month_label': f'{ARABIC_MONTHS[month.month - 1]} {month.year}',
        'prev_month': prev_month, 'next_month': next_month, 'unscheduled': unscheduled,
    })


# --- Posts ------------------------------------------------------------------

# Posts that should already have gone out: approved or still in review past their time.
OVERDUE_STATUSES = [Post.Status.APPROVED, Post.Status.REVIEW]


@company_required
def post_list(request):
    posts = Post.objects.filter(company=request.company).select_related('plan')
    status = request.GET.get('status', '')
    platform = request.GET.get('platform', '')
    q = request.GET.get('q', '').strip()
    overdue = request.GET.get('overdue') == '1'
    if status in Post.Status.values:
        posts = posts.filter(status=status)
    if overdue:
        posts = posts.filter(scheduled_at__lt=timezone.now(), status__in=OVERDUE_STATUSES)
    if platform in Platform.values:
        # JSON "contains" isn't available on every backend; match the serialized list instead.
        posts = posts.annotate(platforms_text=Cast('platforms', CharField())).filter(platforms_text__icontains=f'"{platform}"')
    if q:
        posts = posts.filter(Q(title__icontains=q) | Q(caption__icontains=q))
    posts = posts.order_by('-scheduled_at', '-pk')
    page = Paginator(posts, 24).get_page(request.GET.get('page'))
    return render(request, 'content/post_list.html', {
        'page': page, 'status': status, 'platform': platform, 'q': q, 'overdue': overdue,
        'statuses': Post.Status.choices, 'platforms': Platform.choices,
    })


@company_required(edit=True)
@require_POST
def post_create(request):
    date = request.POST.get('date', '')
    try:
        day = datetime.date.fromisoformat(date)
    except ValueError:
        day = timezone.localdate() + datetime.timedelta(days=1)
    platforms = [Platform.FACEBOOK, Platform.INSTAGRAM]
    post = Post.objects.create(
        company=request.company, created_by=request.user, title=_('منشور جديد'), platforms=platforms,
        status=Post.Status.DRAFT, size=default_size(Post.Format.IMAGE, platforms),
        scheduled_at=datetime.datetime.combine(day, datetime.time(19, 0), tzinfo=request.company.tzinfo),
        headline=request.company.name,
    )
    return redirect('content:post_edit', pk=post.pk)


@company_required(edit=True)
@require_POST
def post_from_document(request, pk):
    """A new draft post written from a document of the library: one paid rewrite at the price on the button (the AI reads the
    document for free). A refused payment keeps no draft."""
    from apps.library.models import Record
    record = get_object_or_404(Record, pk=pk)
    post, _job = start_post_from_document(request.company, request.user, record, credit_jobs.expected_points(request.POST))
    messages.info(request, _('وكيل يكتب المنشور من المستند، وسيظهر النص هنا خلال لحظات. حدّث الصفحة.'))
    return redirect('content:post_edit', pk=post.pk)


# Where to finish a post by hand on each platform (the manual "publish it yourself" card of the post page).
MANUAL_PUBLISH_LINKS = {
    'facebook': 'https://business.facebook.com/latest/composer',
    'instagram': 'https://business.facebook.com/latest/composer',
    'tiktok': 'https://www.tiktok.com/tiktokstudio/upload',
}


def manual_publish_links(post):
    """(platform label, icon, url) for each platform of the post that has a place to finish it by hand."""
    from .models import PLATFORM_ICONS
    return [(Platform(k).label, PLATFORM_ICONS[k], MANUAL_PUBLISH_LINKS[k])
            for k in post.platforms if k in MANUAL_PUBLISH_LINKS and k in Platform.values]


@company_required
def post_edit(request, pk):
    post = get_object_or_404(Post.objects.select_related('background', 'plan'), pk=pk, company=request.company)
    if request.method == 'POST':
        if not request.membership.can_edit:
            return JsonResponse({'ok': False, 'error': _('صلاحيتك للمشاهدة فقط.')}, status=403)
        before = {f: getattr(post, f) for f in Post.DESIGN_FIELDS}
        texts_before = {f: getattr(post, f) for f in learning.LEARNED_FIELDS}
        scheduled_before = post.scheduled_at
        form = PostForm(request.POST, instance=post, company=request.company)
        if not form.is_valid():
            return JsonResponse({'ok': False, 'errors': form.errors}, status=400)
        post = form.save(commit=False)
        design_changed = any(getattr(post, f) != v for f, v in before.items())
        if design_changed:
            post.image_stale = True
        if post.scheduled_at != scheduled_before:
            post.publish_attempted_at = None  # a new time is a new chance to auto-publish
        post.save()
        learning.record_edits(post, texts_before)
        job = None
        if (design_changed or not post.image) and not post.is_video:
            job = Job.enqueue(request.company, Job.Kind.RENDER_POST, request.user, post_id=post.pk)
        return JsonResponse({'ok': True, 'render_job': job.pk if job else None, 'saved_at': timezone.localtime().strftime('%H:%M')})

    form = PostForm(instance=post, company=request.company)
    return render(request, 'content/post_edit.html', {
        'post': post, 'form': form,
        # New layouts only; a post that still uses an older one keeps it in the list so the choice stays visible.
        'templates': {**V2_LAYOUTS, **({post.template: TEMPLATES[post.template]} if post.template in TEMPLATES else {})},
        'sizes': SIZES, 'motifs': MOTIFS,
        'variants': variant_choices(), 'copies': post.copies.order_by('created_at')[:10],
        'schemes': [{'key': key, 'name': v['name'], **palette(key, request.company.primary_color, request.company.secondary_color,
                                                              request.company.accent_color)} for key, v in SCHEMES.items()],
        'assets': MediaAsset.objects.filter(company=request.company)[:60],
        'statuses': Post.Status, 'manual_links': manual_publish_links(post),
        'comments': post.comments.select_related('user'),
        'publish_targets': [a.get_platform_display() for a in publish_targets(post)] if post.format in PUBLISHABLE_FORMATS else [],
        'plan_posts': list(post.plan.posts.order_by('scheduled_at').values_list('pk', flat=True)) if post.plan else [],
        # What each AI action on a post costs: shown on its button and posted back, to be compared at the charge.
        'ai_prices': {'rewrite': quotes.make('rewrite_post').total, 'variant': quotes.make('variant_post').total,
                      'repost': quotes.make('repost').total},
        'quick_rewrites': [
            _('اجعل النص أقصر وأكثر تركيزاً'),
            _('اجعل الأسلوب أكثر حماساً وجاذبية'),
            _('اكتب عنواناً أقوى يلفت الانتباه'),
            _('أضف دعوة أوضح لاتخاذ إجراء'),
            _('اكتب فكرة مختلفة تماماً لنفس المحور'),
        ],
    })


@company_required(edit=True)
@require_POST
def post_delete(request, pk):
    post = get_object_or_404(Post, pk=pk, company=request.company)
    audit.record(request, AuditEvent.POST_DELETED, f'Post {post.pk}', title=(post.title or '')[:100])
    post.delete()
    messages.success(request, _('تم حذف المنشور.'))
    return safe_next(request, 'content:post_list')


@company_required
def post_download(request, pk):
    post = get_object_or_404(Post, pk=pk, company=request.company)
    if not post.image:
        raise Http404
    return FileResponse(post.image.open('rb'), as_attachment=True, filename=f'wakeel-post-{post.pk}.png')


@company_required
def post_captions_export(request, pk):
    """All captions of a plan as a single text file, handy for manual publishing."""
    plan = get_object_or_404(ContentPlan, pk=pk, company=request.company)
    lines = []
    for post in plan.posts.order_by('scheduled_at'):
        when = timezone.localtime(post.scheduled_at).strftime('%Y-%m-%d %H:%M') if post.scheduled_at else '—'
        lines += [f'### {when} | {", ".join(post.platforms)} | {post.title}', post.full_caption]
        if post.video_script:
            lines += ['', _('[سيناريو الفيديو]'), post.video_script]
        lines.append('\n')
    response = HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="wakeel-plan-{plan.month:%Y-%m}.txt"'
    return response
