"""The one list of what is waiting for this person, across both halves of the product (marketing and documents/work).

Each item is a count, a sentence and the page that deals with it; an item with nothing waiting is left out, and a person only
sees what their role can act on (a viewer sees nothing to approve, a client sees only what concerns them)."""
import datetime

from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from apps.companies.models import Membership


NEW_LEAD_DAYS = 14


def _item(icon, tone, count, label, url):
    # The count is shown large and the label names what is counted ("5 | posts waiting for review"), so one wording serves 1 and 5.
    return {'icon': icon, 'tone': tone, 'count': count, 'label': _(label), 'url': url}


def waiting(company, user, membership):
    """[{'title', 'icon', 'items': [...]}] for the groups that have something waiting."""
    from apps.content.models import Post
    from apps.documents.models import Document
    from apps.inbox.models import InboxItem
    from apps.library.models import SOON_DAYS, Record
    from apps.tasks.models import Task

    now = timezone.now()
    is_client = membership.role == Membership.Role.CLIENT
    groups = []

    marketing = []
    posts = Post.objects.filter(company=company)
    if membership.can_edit:
        review = posts.filter(status=Post.Status.REVIEW).count()
        if review:
            marketing.append(_item('bi-hourglass-split', 'review', review, 'منشورات بانتظار المراجعة',
                                   reverse('content:post_list') + '?status=review'))
        late = posts.filter(scheduled_at__lt=now, status__in=[Post.Status.APPROVED, Post.Status.REVIEW]).count()
        if late:
            marketing.append(_item('bi-alarm', 'late', late, 'منشورات تجاوزت موعد نشرها',
                                   reverse('content:post_list') + '?overdue=1'))
        replies = InboxItem.objects.filter(company=company, status=InboxItem.Status.NEW).exclude(category=InboxItem.Category.SPAM).count()
        if replies:
            marketing.append(_item('bi-chat-dots', 'primary', replies, 'تعليقات بانتظار الرد', reverse('inbox:inbox')))
    if marketing:
        groups.append({'title': _('التسويق'), 'icon': 'bi-stars', 'items': marketing})

    docs = []
    if membership.can_manage:
        pending = Document.objects.filter(status=Document.PENDING).count()
        if pending:
            docs.append(_item('bi-patch-check', 'review', pending, 'Documents waiting for your approval',
                              reverse('documents:issued') + '?status=pending'))
    if membership.can_edit:
        unpaid = Document.objects.filter(Document.invoices_q(), status=Document.APPROVED, revoked_at__isnull=True,
                                         paid_at__isnull=True).count()
        if unpaid:
            docs.append(_item('bi-receipt', 'late', unpaid, 'Invoices not paid yet', reverse('documents:issued') + '?status=unpaid'))
    if not is_client:
        soon = timezone.localdate() + datetime.timedelta(days=SOON_DAYS)
        expiring = Record.objects.filter(expiry_date__isnull=False, expiry_date__lte=soon).count()
        if expiring:
            docs.append(_item('bi-hourglass-bottom', 'late', expiring, 'Papers expired or expiring within 30 days', reverse('library:list') + '?status=soon'))
    if not is_client:
        from apps.assets.models import SOON_DAYS as ASSET_SOON_DAYS, Asset
        due = Asset.objects.filter(expiry_date__isnull=False,
                                   expiry_date__lte=timezone.localdate() + datetime.timedelta(days=ASSET_SOON_DAYS)).count()
        if due:
            docs.append(_item('bi-hdd-network', 'late', due, 'Digital assets due for renewal within 30 days', reverse('assets:list') + '?status=soon'))
    if docs:
        groups.append({'title': pgettext('menu section', 'Documents and files'), 'icon': 'bi-layers', 'items': docs})

    work = []
    if not is_client:
        mine = Task.objects.filter(assignee=user).exclude(status=Task.DONE)
        today = timezone.localdate()
        overdue = mine.filter(due_date__lt=today).count()
        if overdue:
            work.append(_item('bi-alarm', 'late', overdue, 'Tasks of yours are overdue', reverse('tasks:list') + '?show=mine'))
        rest = mine.count() - overdue
        if rest:
            work.append(_item('bi-check2-square', 'primary', rest, 'Tasks assigned to you', reverse('tasks:list') + '?show=mine'))
    if not is_client:
        from apps.contacts.models import Contact
        since = now - datetime.timedelta(days=NEW_LEAD_DAYS)
        leads = Contact.objects.for_company(company).filter(kind=Contact.LEAD, created_at__gte=since).count()
        if leads:
            work.append(_item('bi-person-plus', 'review', leads, 'New leads in the last 14 days',
                              reverse('contacts:list') + '?kind=lead'))
    if work:
        groups.append({'title': pgettext('menu section', 'Team workspace'), 'icon': 'bi-people', 'items': work})
    return groups


def overview(company, user, membership):
    """The company's whole product at a glance (not only marketing): money, papers, documents, tasks. None for a client."""
    if membership.role == Membership.Role.CLIENT:
        return None
    from apps.assets.models import Asset
    from apps.credits import catalog, charging
    from apps.documents.models import Document
    from apps.library.models import SOON_DAYS, Record
    from apps.tasks.models import Task
    today = timezone.localdate()
    wallet = charging.get_wallet(company)
    month = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    spent = catalog.money(charging.revenue(since=month, company=company)[2])
    low = not wallet.is_exempt and wallet.balance < catalog.LOW_BALANCE
    return {
        'balance': catalog.money(wallet.balance), 'balance_points': wallet.balance, 'exempt': wallet.is_exempt, 'low': low, 'spent_month': spent,
        'records': Record.objects.count(),
        'expiring': Record.objects.filter(expiry_date__isnull=False, expiry_date__lte=today + datetime.timedelta(days=SOON_DAYS)).count(),
        'assets': Asset.objects.count(),
        'assets_due': Asset.objects.filter(expiry_date__isnull=False, expiry_date__lte=today + datetime.timedelta(days=30)).count(),
        'issued_month': Document.objects.filter(created_at__gte=month).count(),
        'drafts': Document.objects.filter(status=Document.DRAFT, created_by=user).count(),
        'my_tasks': Task.objects.filter(assignee=user).exclude(status=Task.DONE).count(),
    }
