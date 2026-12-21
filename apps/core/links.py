"""What ties the sections of a company together: an event in one section leaves its mark in the others.

- An e-mail sent to an address of the contacts book (from the mailbox, or a document sent by e-mail) is written in that
  contact's history, with the document it carried.
- A document sent to a contact gets a follow-up task a few days later, for the person who sent it.
- An asset that does not renew by itself gets a renewal task for its responsible person when its date comes near, and the
  task is closed by itself once the asset has a later date.

The tasks are made only when the company keeps "automatic tasks" on (Company.auto_tasks, on by default), and each event
makes its task once (`Task.auto_key`): sending the same document again does not add a second follow-up. Nothing here may
break what called it: a failure is logged and the e-mail, the reminder or the document goes on as before."""
import datetime
import logging

from django.utils import timezone, translation
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)

FOLLOW_UP_DAYS = 3
RENEWAL_TASK_DAYS = 30            # a renewal task appears 30 days before the date (the reminders start at 90)


def _quietly(func):
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception:
            logger.exception('links: %s failed', func.__name__)
            return None
    wrapper.__name__ = func.__name__
    wrapper.__doc__ = func.__doc__
    return wrapper


def _language_for(company, user=None):
    """The language of what Wakeel writes on its own: the person's when the interface has it, else the company's main
    language when the interface has it, else Arabic."""
    from django.conf import settings
    codes = {code for code, _name in getattr(settings, 'INTERFACE_LANGUAGES', settings.LANGUAGES)}
    for code in (getattr(user, 'language', ''), company.main_language):
        if code in codes:
            return code
    return 'ar'


def contacts_by_address(company, addresses):
    from apps.contacts.models import Contact
    wanted = {a.strip().lower() for a in addresses if a and '@' in a}
    if not wanted:
        return []
    return [c for c in Contact.objects.for_company(company).exclude(email='') if c.email.strip().lower() in wanted]


@_quietly
def log_email(company, user, addresses, subject, documents=()):
    """Write the e-mail in the history of every contact it went to. Returns those contacts."""
    from apps.contacts.models import Interaction
    found = contacts_by_address(company, addresses)
    documents = list(documents)
    lines = [subject.strip() or _('(no subject)')]
    if documents:
        lines.append(_('Attached: %(titles)s') % {'titles': ', '.join(d.title for d in documents)})
    for contact in found:
        Interaction.all_companies.create(company=company, contact=contact, kind=Interaction.EMAIL, author=user,
                                   body='\n'.join(lines)[:2000], document=documents[0] if documents else None)
    return found


@_quietly
def follow_up(company, user, document, contact):
    """A task to follow a document up with the contact it was sent to. Returns the task, or None when the company keeps
    automatic tasks off or the same follow-up is already there."""
    from apps.tasks.models import Task
    if not company.auto_tasks or contact is None:
        return None
    key = f'doc:{document.pk}:{contact.pk}'
    if Task.objects.for_company(company).filter(auto_key=key).exists():
        return None
    assignee = user if user is not None and user.is_active else None
    return Task.all_companies.create(
        company=company, auto_key=key, contact=contact, document=document, assignee=assignee, created_by=None,
        title=(_('Follow up “%(title)s” with %(name)s') % {'title': document.title, 'name': contact.name})[:200],
        description=_('Wakeel added this task when the document was sent by e-mail. Close it when the reply comes, or delete it if no follow-up is needed.'),
        due_date=timezone.localdate() + datetime.timedelta(days=FOLLOW_UP_DAYS))


@_quietly
def send_document(company, user, document, addresses):
    """Everything that follows a document sent by e-mail: its contacts' history and the follow-up tasks."""
    found = log_email(company, user, addresses, document.title, [document]) or []
    if document.contact_id and document.contact not in found and document.contact.email.strip().lower() in {
            a.strip().lower() for a in addresses}:
        found.append(document.contact)
    for contact in found:
        follow_up(company, user, document, contact)
    return found


@_quietly
def renewal_task(asset, today=None):
    """The task to renew an asset whose date is near (once per renewal date). None when it is not needed."""
    from apps.tasks.models import Task
    today = today or timezone.localdate()
    company = asset.company
    if (not company.auto_tasks or asset.auto_renew or asset.expiry_date is None
            or (asset.expiry_date - today).days > RENEWAL_TASK_DAYS):
        return None
    key = f'asset:{asset.pk}:{asset.expiry_date:%Y-%m-%d}'
    if Task.objects.for_company(company).filter(auto_key=key).exists():
        return None
    responsible = asset.responsible if asset.responsible_id and asset.responsible.is_active else None
    with translation.override(_language_for(company, responsible)):
        task = Task.all_companies.create(
            company=company, auto_key=key, asset=asset, assignee=responsible, created_by=None,
            priority=Task.HIGH if (asset.expiry_date - today).days <= 7 else Task.NORMAL,
            title=(_('Renew “%(name)s”') % {'name': asset.name})[:200], due_date=asset.expiry_date,
            description=_('Wakeel added this task because the renewal date is near. Once renewed, enter the new date on the asset and this task closes by itself.'))
    return task


@_quietly
def close_renewal_tasks(asset):
    """The renewal tasks of earlier dates are done once the asset carries a later date (it was renewed), and all of them
    once it renews by itself or has no date any more."""
    from apps.tasks.models import Task
    if asset.expiry_date is None or asset.auto_renew:              # no date to renew by hand any more: nothing left to do
        current = None
    else:
        current = f'asset:{asset.pk}:{asset.expiry_date:%Y-%m-%d}'
    done = 0
    for task in Task.objects.for_company(asset.company).filter(asset=asset, auto_key__startswith=f'asset:{asset.pk}:').exclude(
            status=Task.DONE):
        if current is None or task.auto_key[len(f'asset:{asset.pk}:'):] < f'{asset.expiry_date:%Y-%m-%d}':
            task.set_status(Task.DONE)
            task.save(update_fields=['status', 'completed_at', 'updated_at'])
            done += 1
    return done
