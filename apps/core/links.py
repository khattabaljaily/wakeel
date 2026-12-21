"""What ties the sections of a company together: an event in one section leaves its mark in the others.

- An e-mail sent to an address of the contacts book (from the mailbox, or a document sent by e-mail) is written in that
  contact's history, with the document it carried.
- A document sent to a contact gets a follow-up task a few days later, for the person who sent it.
- An asset that does not renew by itself, or a paper of the library that expires, gets a renewal task when its date comes
  near, closed by itself once it carries a later date.
- Whoever answers a form with name / e-mail / phone questions, or comments on a post (on request), becomes a lead in the
  contacts book, with what they said in their history.

The tasks are made only when the company keeps "automatic tasks" on (Company.auto_tasks, on by default), and each event
makes its task once (`Task.auto_key`): sending the same document again does not add a second follow-up. Nothing here may
break what called it: a failure is logged and the e-mail, the reminder or the document goes on as before."""
import datetime
import logging

from django.urls import reverse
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


# --- Leads: whoever answers a form, or comments on a post, can become a contact ------------------------------------

def _digits(phone):
    return ''.join(ch for ch in str(phone or '') if ch.isdigit())


def _same_phone(a, b):
    a, b = _digits(a), _digits(b)
    return len(a) >= 8 and len(b) >= 8 and a[-8:] == b[-8:]          # +974 5555 1234 and 55551234 are the same person


def find_contact(company, email='', phone=''):
    """The contact of this company with this e-mail, or else with this phone number. None when there is none."""
    from apps.contacts.models import Contact
    book = Contact.objects.for_company(company)
    if email and (found := book.filter(email__iexact=email.strip()).first()):
        return found
    if _digits(phone):
        return next((c for c in book.exclude(phone='') if _same_phone(c.phone, phone)), None)
    return None


def _worker(company, user):
    """`user` when they can be given a task in this company (owner, admin or editor, active), else None."""
    from apps.companies.models import Membership
    if user is None or not user.is_active:
        return None
    working = (Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.EDITOR)
    return user if Membership.objects.filter(company=company, user=user, role__in=working).exists() else None


@_quietly
def lead_from_response(form, response, answers):
    """Keep whoever answered `form` in the contacts book, from the questions marked "keep in the contacts as" (name, e-mail,
    phone, company): an existing contact (same e-mail or phone) gets the answer in their history and any detail they lacked;
    anyone else becomes a new lead. The form's author gets a task to get in touch (automatic tasks on). Returns the contact."""
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email

    from apps.contacts.models import Contact, Interaction
    from apps.tasks.models import Task
    found = {}
    for question, value, values in answers:
        text = (value or ', '.join(values or [])).strip()
        if question.maps_to and text:
            found.setdefault(question.maps_to, text[:200])
    email = found.get('email', '')
    try:
        validate_email(email) if email else None
    except ValidationError:
        email = ''
    name, phone, firm = found.get('name', ''), found.get('phone', '')[:40], found.get('organization', '')
    if not (name or email or _digits(phone)):
        return None
    company = form.company
    with translation.override(_language_for(company, form.author)):
        contact = find_contact(company, email, phone)
        if contact is None:
            contact = Contact.all_companies.create(
                company=company, kind=Contact.LEAD, name=(name or email or phone)[:200], email=email, phone=phone,
                organization=firm, source=(_('Form: %(title)s') % {'title': form.title})[:200])
        else:
            changed = [field for field, value in (('email', email), ('phone', phone), ('organization', firm))
                       if value and not getattr(contact, field)]
            for field in changed:
                setattr(contact, field, dict(email=email, phone=phone, organization=firm)[field])
            if changed:
                contact.save(update_fields=changed + ['updated_at'])
        lines = [_('Answered the form “%(title)s”:') % {'title': form.title}]
        lines += [f'- {q.text}: {(v or ", ".join(vs or [])).strip()}' for q, v, vs in answers if (v or vs)]
        Interaction.all_companies.create(company=company, contact=contact, kind=Interaction.NOTE, body='\n'.join(lines)[:4000])
        type(response).all_companies.filter(pk=response.pk).update(contact=contact)
        if company.auto_tasks:
            Task.all_companies.create(
                company=company, auto_key=f'lead:{response.pk}', contact=contact, assignee=_worker(company, form.author),
                title=(_('Get in touch with %(name)s') % {'name': contact.name})[:200],
                description=_('%(name)s answered the form “%(title)s”. Their answers are in their history.') % {
                    'name': contact.name, 'title': form.title},
                due_date=timezone.localdate() + datetime.timedelta(days=1))
    return contact


def contact_from_comment(company, user, item):
    """Keep the author of a comment on a post in the contacts book as a lead (or find them, by name and platform), with the
    comment in their history. Returns the contact."""
    from apps.contacts.models import Contact, Interaction
    platform = (item.platform or '').capitalize()
    source = (_('%(platform)s comment') % {'platform': platform})[:200]
    name = (item.author or '').strip()[:200] or (_('Someone on %(platform)s') % {'platform': platform})[:200]
    contact = Contact.objects.for_company(company).filter(name__iexact=name, source__icontains=platform).first()   # any language
    if contact is None:
        contact = Contact.all_companies.create(company=company, kind=Contact.LEAD, name=name, source=source, created_by=user)
    post = item.post.title if item.post_id else ''
    body = (_('Comment on “%(post)s”:') % {'post': post} if post else _('Comment:')) + '\n' + (item.text or '')
    Interaction.all_companies.create(company=company, contact=contact, kind=Interaction.NOTE, author=user, body=body[:4000])
    return contact


# --- Papers of the library that expire --------------------------------------------------------------------------------

@_quietly
def record_renewal_task(record, today=None):
    """The task to renew a paper of the library (a licence, a registration) whose expiry date is near, once per date, for
    the member who uploaded it when they can still do tasks. None when it is not needed."""
    from apps.tasks.models import Task
    today = today or timezone.localdate()
    company = record.company
    if not company.auto_tasks or record.expiry_date is None or (record.expiry_date - today).days > RENEWAL_TASK_DAYS:
        return None
    key = f'record:{record.pk}:{record.expiry_date:%Y-%m-%d}'
    if Task.objects.for_company(company).filter(auto_key=key).exists():
        return None
    assignee = _worker(company, record.uploaded_by)
    with translation.override(_language_for(company, assignee)):
        return Task.all_companies.create(
            company=company, auto_key=key, record=record, assignee=assignee, created_by=None,
            priority=Task.HIGH if (record.expiry_date - today).days <= 7 else Task.NORMAL,
            title=(_('Renew “%(name)s”') % {'name': record.title})[:200], due_date=record.expiry_date,
            description=_('Wakeel added this task because the paper expires soon. Once renewed, upload the new copy or enter its new expiry date, and this task closes by itself.'))


@_quietly
def close_record_tasks(record):
    """The renewal tasks of earlier dates are done once the paper carries a later date (or none)."""
    from apps.tasks.models import Task
    prefix = f'record:{record.pk}:'
    done = 0
    for task in Task.objects.for_company(record.company).filter(record=record, auto_key__startswith=prefix).exclude(status=Task.DONE):
        if record.expiry_date is None or task.auto_key[len(prefix):] < f'{record.expiry_date:%Y-%m-%d}':
            task.set_status(Task.DONE)
            task.save(update_fields=['status', 'completed_at', 'updated_at'])
            done += 1
    return done


# ---- a template filled for a contact --------------------------------------------------------------------------------
# A blank is named freely ({{client name}}, {{اسم العميل}}); these words say which of the contact's details it asks for.
# The more specific kinds come first: "company e-mail" is an e-mail, "client company" an organization.
_BLANK_WORDS = [
    ('email', ('email', 'e-mail', 'mail', 'بريد', 'ايميل', 'إيميل')),
    ('phone', ('phone', 'mobile', 'tel', 'هاتف', 'جوال', 'موبايل', 'تلفون', 'رقم الهاتف', 'رقم الجوال')),
    ('address', ('address', 'عنوان')),
    ('job_title', ('job', 'position', 'وظيفة', 'المسمى الوظيفي', 'منصب')),
    ('organization', ('company', 'organization', 'organisation', 'firm', 'شركة', 'الشركة', 'جهة', 'الجهة', 'مؤسسة', 'المؤسسة')),
    ('name', ('name', 'client', 'customer', 'recipient', 'اسم', 'الاسم', 'عميل', 'العميل', 'المستلم', 'السيد')),
]


def blank_values(names, contact):
    """Pre-fill the blanks of a template from a contact: {blank: value} for the blanks whose name says what they ask for
    and whose detail the contact has. The member still sees and can change every value before the document is made."""
    if not contact:
        return {}
    values = {}
    for name in names:
        low = name.lower()
        for field, words in _BLANK_WORDS:
            if any(word in low for word in words):
                value = getattr(contact, field, '') or ''
                if value:
                    values[name] = value
                break
    return values


# ---- the client portal ----------------------------------------------------------------------------------------------
@_quietly
def portal_reply(portal, document, approved, text=''):
    """A client answered about a document in their portal: it goes in their history, the document's author and the
    managers are told, and an answer asking for changes becomes a task for the author (when automatic tasks are on).
    Returns the interaction."""
    from apps.contacts.models import Interaction
    from apps.notifications import services as notifications
    from apps.tasks.models import Task
    company, contact = portal.company, portal.contact
    text = (text or '').strip()[:2000]
    author = document.created_by if document.created_by_id and document.created_by.is_active else None
    with translation.override(_language_for(company, author)):       # written for the company, not in the client's language
        body = _('Approved in the client portal.') if approved else _('Answered in the client portal.')
        title = (_('%(name)s answered about “%(title)s”') % {'name': contact.name, 'title': document.title})[:200]
        description = text or _('The client answered in their portal.')
    interaction = Interaction.all_companies.create(company=company, contact=contact, kind=Interaction.NOTE, document=document,
                                                   body=f'{body}\n{text}'.strip())
    url = reverse('contacts:detail', args=[contact.pk])
    people = notifications.members(company, [document.created_by]) + notifications.managers(company)
    notifications.notify_event(people, 'portal_approved' if approved else 'portal_reply', company=company, url=url,
                               who=contact.name, title=document.title)
    if not approved and company.auto_tasks:
        Task.all_companies.create(company=company, auto_key=f'portal:{interaction.pk}', contact=contact, document=document,
                                  assignee=author, title=title, description=description,
                                  due_date=timezone.localdate() + datetime.timedelta(days=1))
    return interaction


@_quietly
def portal_signed(portal, signature):
    """A client signed a document in their portal: their history and the people of the document hear of it."""
    from apps.contacts.models import Interaction
    from apps.notifications import services as notifications
    company, contact, document = portal.company, portal.contact, signature.document
    author = document.created_by if document.created_by_id and document.created_by.is_active else None
    with translation.override(_language_for(company, author)):
        body = _('Signed electronically in the client portal as “%(name)s”.') % {'name': signature.name}
    Interaction.all_companies.create(company=company, contact=contact, kind=Interaction.NOTE, document=document, body=body)
    people = notifications.members(company, [document.created_by]) + notifications.managers(company)
    notifications.notify_event(people, 'portal_signed', company=company, url=reverse('documents:edit', args=[document.pk]),
                               who=contact.name, title=document.title)
