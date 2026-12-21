"""Pick up queued jobs and run them, one at a time in each of two lanes: studio designs, and everything else.

The loop runs either as `manage.py run_worker` (production) or, in local
development, as a thread inside `runserver` (see JobsConfig.ready). A lock
file makes sure only one of them works at a time, and a heartbeat file lets
the web pages tell whether any worker is alive.
"""
import fcntl
import logging
import os
import threading
import time
import traceback

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import close_old_connections, transaction
from django.db.models import Q
from django.utils import timezone, translation
from django.utils.translation import gettext_lazy as _

from apps.ai.client import AIError
from apps.ads import services as ads
from apps.content import autopilot, copies, services
from apps.inbox import services as inbox
from apps.insights import competitors, tasks as insights
from apps.social import services as social

from .models import Job

logger = logging.getLogger(__name__)

HANDLERS = {
    Job.Kind.GENERATE_PLAN: services.run_generate_plan,
    Job.Kind.REWRITE_POST: services.run_rewrite_post,
    Job.Kind.RENDER_POST: services.run_render_post,
    Job.Kind.RENDER_PLAN: services.run_render_plan,
    Job.Kind.PUBLISH_POST: social.run_publish_post,
    Job.Kind.LEARN: services.run_learn,
    Job.Kind.FETCH_INSIGHTS: insights.run_fetch_insights,
    Job.Kind.GENERATE_REPORT: insights.run_generate_report,
    Job.Kind.VARIANT_POST: copies.run_variant,
    Job.Kind.REPOST: copies.run_repost,
    Job.Kind.ANALYZE_COMPETITORS: competitors.run_analysis,
    Job.Kind.FETCH_INBOX: inbox.run_fetch_inbox,
    Job.Kind.AD_SUGGEST: ads.run_suggest,
}


def run_call(job):
    """Run the function a generic job names. Only functions inside this project's apps can be named."""
    from django.utils.module_loading import import_string
    path = job.params.get('func', '')
    if not path.startswith('apps.'):
        raise ValueError(f'Not an allowed job function: {path!r}')
    return import_string(path)(job)


HANDLERS[Job.Kind.CALL] = run_call


# Studio designs take minutes each: they have a lane of their own, so nobody's translation or post waits behind them.
DESIGN_FUNC = 'apps.brand.service.run_asset'


def claim_next(lane=None):
    """The oldest waiting job: any (lane None), a studio design ('design'), or anything else ('other')."""
    with transaction.atomic():
        waiting = Job.objects.select_for_update(skip_locked=True).filter(status=Job.Status.PENDING)
        if lane == 'design':
            waiting = waiting.filter(params__func=DESIGN_FUNC)
        elif lane == 'other':
            # not exclude(): in a JSON column that also drops every job whose params hold no 'func' at all
            waiting = waiting.filter(~Q(params__has_key='func') | ~Q(params__func=DESIGN_FUNC))
        job = waiting.order_by('created_at').first()
        if job is None:
            return None
        job.status = Job.Status.RUNNING
        job.started_at = timezone.now()
        job.save(update_fields=['status', 'started_at'])
        return job


def run_job(job):
    from apps.core import language
    with translation.override(language.of_user(job.created_by) if job.created_by_id else language.of_team(job.company)):
        return _run(job)


def _run(job):
    try:
        message = HANDLERS[job.kind](job)
        if job.was_cancelled():
            job.status = Job.Status.CANCELLED
            job.settle()
            return job
    except (AIError, social.PublishError) as exc:  # messages written for the user
        job.status, job.error = Job.Status.FAILED, str(exc)
        job.error_detail = getattr(exc, 'detail', '')
    except ObjectDoesNotExist:
        # What the work was for (a file, a post, a plan...) was deleted while it waited: a plain failure, refunded below,
        # not an error for the support team. The detail stays on the job for whoever looks.
        logger.warning('Job %s: what it was for no longer exists', job.pk)
        job.status, job.error = Job.Status.FAILED, _('What this work was for was deleted before it finished. You were not charged.')
        job.error_detail = traceback.format_exc()[-4000:]
    except Exception as exc:  # the worker must survive any single job
        logger.exception('Job %s failed', job.pk)
        job.status, job.error = Job.Status.FAILED, _('حدث خطأ غير متوقع، وأُبلغ فريق الدعم. حاول مرة أخرى.')
        job.error_detail = traceback.format_exc()[-4000:]
    else:
        job.status, job.progress, job.message = Job.Status.DONE, 100, (message or '')[:255]
    if job.was_cancelled():  # cancelled while running: keep it that way
        job.status = Job.Status.CANCELLED
        job.settle()
        return job
    job.finished_at = timezone.now()
    job.save()
    job.settle()  # a failed job gives its charge back
    return job


def recover_stale():
    """Jobs left 'running' by a worker that died are re-queued on startup."""
    return Job.objects.filter(status=Job.Status.RUNNING).update(status=Job.Status.PENDING, started_at=None)


HEARTBEAT = settings.BASE_DIR / '.worker_heartbeat'
SCHEDULE_EVERY = 30  # seconds between checks for posts due to be published
LOCK = settings.BASE_DIR / '.run_worker.lock'


def beat():
    HEARTBEAT.touch()


def worker_alive(max_age=45):
    try:
        return time.time() - os.path.getmtime(HEARTBEAT) < max_age
    except OSError:
        return False


def acquire_lock():
    """Returns the open lock file, or None if another worker holds it."""
    lock = open(LOCK, 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    return lock


def _heartbeat_loop():
    while True:
        beat()
        time.sleep(10)


def _design_loop(log):
    while True:
        try:
            close_old_connections()
            job = claim_next('design')
            if job is None:
                time.sleep(settings.WORKER_POLL_SECONDS)
                continue
            log(f'Design job #{job.pk}')
            run_job(job)
        except Exception:               # the lane must survive anything
            logger.exception('The design lane hit an error')
            time.sleep(settings.WORKER_POLL_SECONDS)


def work_forever(log=logger.info, once=False):
    # A separate beat keeps the worker 'alive' while one job runs for minutes.
    threading.Thread(target=_heartbeat_loop, name='wakeel-heartbeat', daemon=True).start()
    if recovered := recover_stale():
        log(f'Re-queued {recovered} interrupted job(s).')
    log('Worker started.')
    if not once:
        threading.Thread(target=_design_loop, args=(log,), name='wakeel-designs', daemon=True).start()
    next_schedule_check = 0
    while True:
        beat()
        close_old_connections()
        if time.monotonic() >= next_schedule_check:
            next_schedule_check = time.monotonic() + SCHEDULE_EVERY
            try:
                if queued := social.enqueue_due():
                    log(f'Queued {queued} scheduled post(s) for publishing.')
            except Exception:  # never let scheduling take the worker down
                logger.exception('Could not queue scheduled posts')
            try:
                if started := autopilot.run_due():
                    log(f'Autopilot started {started} plan(s).')
            except Exception:
                logger.exception('Autopilot check failed')
            try:
                if queued := insights.run_due():
                    log(f'Queued {queued} insight job(s).')
            except Exception:
                logger.exception('Insights schedule failed')
            try:
                if queued := inbox.run_due():
                    log(f'Queued {queued} inbox check(s).')
            except Exception:
                logger.exception('Inbox schedule failed')
        job = claim_next(None if once else 'other')
        if job is None:
            if once:
                return
            time.sleep(settings.WORKER_POLL_SECONDS)
            continue
        log(f'Running {job}…')
        job = run_job(job)
        log(f'  -> {job.status} {job.error or job.message}')
