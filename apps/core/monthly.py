"""The month of a company in one e-mail, to its owner and administrators, on the first day of the next month: new leads and
clients, documents issued and signed, invoices still unpaid, tasks done and late, papers and digital assets due, posts
published. It reads what is already in Wakeel (no AI, no charge). Run it on the 1st of each month
(`manage.py send_monthly_summary`, from cron). A company that cannot work now (awaiting approval, suspended, expired) and a
person who turned the e-mails off get nothing."""
import datetime
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from apps.companies.models import Company
from apps.notifications.services import managers

logger = logging.getLogger(__name__)


def month_before(today=None):
    """(first day, first day of the next month) of the month before `today`."""
    today = today or timezone.localdate()
    end = today.replace(day=1)
    return (end - datetime.timedelta(days=1)).replace(day=1), end


def collect(company, start, end):
    """{name: number} for the month [start, end), and the open matters as of now."""
    from apps.assets.models import SOON_DAYS as ASSET_DAYS, Asset
    from apps.contacts.models import Contact, Interaction
    from apps.content.models import Post
    from apps.documents.models import Document, DocumentSignature
    from apps.library.models import SOON_DAYS, Record
    from apps.tasks.models import Task
    tz = timezone.get_current_timezone()
    since = datetime.datetime.combine(start, datetime.time.min, tz)
    until = datetime.datetime.combine(end, datetime.time.min, tz)
    in_month = {'created_at__gte': since, 'created_at__lt': until}
    today = timezone.localdate()
    contacts = Contact.all_companies.filter(company=company)
    documents = Document.all_companies.filter(company=company)
    tasks = Task.all_companies.filter(company=company)
    return {
        'leads': contacts.filter(kind=Contact.LEAD, **in_month).count(),
        'contacts': contacts.filter(**in_month).count(),
        'clients_won': Interaction.all_companies.filter(company=company, body__in=_became_client(), **in_month).count(),
        'documents': documents.filter(revoked_at__isnull=True, **in_month).count(),
        'signed': DocumentSignature.all_companies.filter(company=company, signed_at__gte=since, signed_at__lt=until).count(),
        'invoices_paid': documents.filter(paid_at__gte=since, paid_at__lt=until).count(),
        'tasks_done': tasks.filter(status=Task.DONE, completed_at__gte=since, completed_at__lt=until).count(),
        'posts': Post.objects.filter(company=company, status=Post.Status.PUBLISHED, scheduled_at__gte=since, scheduled_at__lt=until).count(),
        # open now, whatever month they started
        'unpaid': documents.filter(Document.invoices_q(), status=Document.APPROVED, revoked_at__isnull=True, paid_at__isnull=True).count(),
        'late_tasks': tasks.exclude(status=Task.DONE).filter(due_date__lt=today).count(),
        'papers_due': Record.all_companies.filter(company=company, expiry_date__isnull=False,
                                                  expiry_date__lte=today + datetime.timedelta(days=SOON_DAYS)).count(),
        'assets_due': Asset.all_companies.filter(company=company, expiry_date__isnull=False,
                                                 expiry_date__lte=today + datetime.timedelta(days=ASSET_DAYS)).count(),
    }


def _became_client():
    """The history line of a lead who became a client, in every interface language (contacts.views.make_client)."""
    lines = set()
    for code, _name in getattr(settings, 'INTERFACE_LANGUAGES', settings.LANGUAGES):
        with translation.override(code):
            lines.add(_('Became a client.'))
    return lines


def _link(name, query=''):
    return settings.SITE_URL.rstrip('/') + reverse(name) + query


def compose(company, start, numbers):
    """(subject, body) in the current language, or None when the month had nothing and nothing is open."""
    if not any(numbers.values()):
        return None
    month = start.strftime('%Y-%m')
    lines = [
        (_('New leads'), numbers['leads'], _link('contacts:list', '?kind=lead')),
        (_('New contacts'), numbers['contacts'], ''),
        (_('Leads who became clients'), numbers['clients_won'], ''),
        (_('Documents issued'), numbers['documents'], _link('documents:issued')),
        (_('Documents signed by clients'), numbers['signed'], ''),
        (_('Invoices paid'), numbers['invoices_paid'], ''),
        (_('Tasks done'), numbers['tasks_done'], ''),
        (_('Posts published'), numbers['posts'], ''),
    ]
    still = [
        (_('Invoices not paid yet'), numbers['unpaid'], _link('documents:issued', '?status=unpaid')),
        (_('Late tasks'), numbers['late_tasks'], _link('tasks:list')),
        (_('Papers expired or expiring within 30 days'), numbers['papers_due'], _link('library:list', '?status=soon')),
        (_('Digital assets due for renewal within 30 days'), numbers['assets_due'], _link('assets:list', '?status=soon')),
    ]
    subject = _('%(company)s: your month %(month)s in Wakeel') % {'company': company.name, 'month': month}
    body = [_('What happened at %(company)s in %(month)s:') % {'company': company.name, 'month': month}, '']
    body += [f'- {label}: {n}' + (f'  {url}' if url and n else '') for label, n, url in lines]
    if any(n for _label, n, _url in still):
        body += ['', _('Still open today:')] + [f'- {label}: {n}  {url}' for label, n, url in still if n]
    body += ['', _('Open Wakeel:') + ' ' + _link('core:dashboard'), '',
             _('You receive this summary on the first day of each month because you manage the company.')]
    return subject, '\n'.join(body)


def send_all(today=None):
    """Send the summaries of last month. Returns the number of e-mails sent."""
    start, end = month_before(today)
    sent = 0
    for company in Company.objects.all():
        if not company.is_usable:
            continue
        numbers = collect(company, start, end)
        for user in managers(company):
            if not (user.is_active and user.email and user.email_notifications):
                continue
            with translation.override(user.language or settings.LANGUAGE_CODE):
                message = compose(company, start, numbers)
            if message is None:
                break                               # nothing to say to anyone of this company
            try:
                send_mail(message[0], message[1], None, [user.email])
            except Exception:                       # one mailbox must not stop the others
                logger.exception('Could not e-mail the monthly summary of company %s to user %s', company.pk, user.pk)
            else:
                sent += 1
    return sent
