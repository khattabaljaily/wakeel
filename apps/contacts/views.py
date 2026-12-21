from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.audit import log as audit
from apps.companies.decorators import company_required
from apps.companies.models import Membership
from apps.audit.models import AuditEvent

from . import timeline
from .forms import ContactForm, InteractionForm
from .models import Contact, Interaction


def _member(view):
    """The company's own people read the book; an outside client of the company does not see its clients and suppliers."""
    @company_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.membership.role == Membership.Role.CLIENT:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


_editor = company_required(edit=True)        # viewers read; owners, administrators and editors change things


def _list_context(request, form):
    kind = request.GET.get('kind', '')
    q = request.GET.get('q', '').strip()[:100]
    everyone = Contact.objects.all()
    per_kind = dict(everyone.order_by().values_list('kind').annotate(n=Count('id')))
    contacts = everyone.filter(kind=kind) if kind in dict(Contact.KINDS) else everyone
    if q:
        contacts = contacts.filter(Q(name__icontains=q) | Q(organization__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q))
    return {'contacts': contacts, 'kind': kind if kind in dict(Contact.KINDS) else '', 'q': q,
            'kinds': [(k, label, per_kind.get(k, 0)) for k, label in Contact.KINDS], 'total': sum(per_kind.values()),
            'can_edit': request.membership.can_edit, 'form': form}


@_member
def contact_list(request):
    kind = request.GET.get('kind', '')
    form = ContactForm(initial={'kind': kind if kind in dict(Contact.KINDS) else Contact.CLIENT})
    return render(request, 'contacts/list.html', _list_context(request, form))


def _duplicate_of(company, data):
    """A contact already in the book for the same person: same e-mail or phone, or else the same name."""
    from apps.core import links
    return (links.find_contact(company, data.get('email', ''), data.get('phone', ''))
            or Contact.objects.filter(name__iexact=data['name'].strip()).first())


@_editor
@require_POST
def portal_open(request, pk):
    """A new private link to the contact's portal (the earlier one stops working)."""
    from apps.sharing.models import PORTAL_DAYS, ClientPortal
    contact = get_object_or_404(Contact, pk=pk)
    days = int(request.POST.get('days', 0)) if str(request.POST.get('days', '')).isdigit() else 0
    ClientPortal.open_for(contact, request.user, days if days in PORTAL_DAYS else 30)
    audit.record(request, AuditEvent.PORTAL_OPENED, contact.name)
    messages.success(request, _('The link to their page is ready. Copy it and send it to them.'))
    return redirect('contacts:detail', pk=contact.pk)


@_editor
@require_POST
def portal_close(request, pk):
    from django.utils import timezone
    from apps.sharing.models import ClientPortal
    contact = get_object_or_404(Contact, pk=pk)
    ClientPortal.objects.filter(contact=contact, revoked_at__isnull=True).update(revoked_at=timezone.now())
    audit.record(request, AuditEvent.PORTAL_CLOSED, contact.name)
    messages.success(request, _('The link to their page no longer works.'))
    return redirect('contacts:detail', pk=contact.pk)


@_editor
@require_POST
def make_client(request, pk):
    """A lead who bought: they become a client, and the day is written in their history."""
    contact = get_object_or_404(Contact, pk=pk, kind=Contact.LEAD)
    contact.kind = Contact.CLIENT
    contact.save(update_fields=['kind'])
    Interaction.objects.create(company=request.company, contact=contact, author=request.user, kind=Interaction.NOTE,
                               body=_('Became a client.'))
    audit.record(request, 'contact.updated', contact.name)
    messages.success(request, _('%(name)s is now a client.') % {'name': contact.name})
    return redirect('contacts:detail', pk=contact.pk)


@_editor
def new(request):
    form = ContactForm(request.POST or None, initial={'kind': request.GET.get('kind', Contact.CLIENT)})
    duplicate = None
    if request.method == 'POST' and form.is_valid():
        duplicate = _duplicate_of(request.company, form.cleaned_data)
        if duplicate and not request.POST.get('anyway'):    # one person, two cards: say so before it happens
            return render(request, 'contacts/list.html', {**_list_context(request, form), 'open_form': True, 'duplicate': duplicate})
        contact = form.save(commit=False)
        contact.company, contact.created_by = request.company, request.user
        contact.save()
        audit.record(request, 'contact.created', contact.name)
        messages.success(request, _('The contact was added.'))
        return redirect('contacts:detail', pk=contact.pk)
    return render(request, 'contacts/list.html', {**_list_context(request, form), 'open_form': True})


@_editor
def edit(request, pk):
    contact = get_object_or_404(Contact, pk=pk)
    form = ContactForm(request.POST or None, instance=contact)
    if request.method == 'POST' and form.is_valid():
        form.save()
        audit.record(request, 'contact.updated', contact.name)
        messages.success(request, _('Saved.'))
        return redirect('contacts:detail', pk=contact.pk)
    return render(request, 'contacts/form.html', {'form': form, 'contact': contact})


def _can_delete(request, contact):
    return request.membership.can_manage or (request.membership.can_edit and contact.created_by_id == request.user.pk)


def _portal_of(request, contact):
    """The contact's working portal link with its full address, or None."""
    from django.utils import timezone
    from apps.sharing.models import PORTAL_DAYS, ClientPortal
    portal = ClientPortal.objects.filter(contact=contact, revoked_at__isnull=True, expires_at__gt=timezone.now()).first()
    url = request.build_absolute_uri(reverse('shared:portal', args=[portal.token])) if portal else ''
    return {'link': portal, 'url': url, 'days': PORTAL_DAYS,
            'subject': _('Your page at %(company)s') % {'company': request.company.name},
            'body': _('Hello %(name)s,\n\nThe documents and presentations we prepared for you are on your private page, where you can also approve them or send us your notes:\n%(url)s') % {'name': contact.name, 'url': url}}


@_member
def detail(request, pk):
    contact = get_object_or_404(Contact, pk=pk)
    from apps.mail.models import MailAccount
    from apps.tasks.models import Task
    tasks = contact.tasks.select_related('assignee')
    open_tasks = sorted(tasks.exclude(status=Task.DONE), key=lambda t: (t.due_date is None, t.due_date, t.created_at))
    return render(request, 'contacts/detail.html', {
        'contact': contact, 'interactions': contact.interactions.select_related('author', 'document'), 'form': InteractionForm(),
        'documents': list(contact.documents.order_by('-created_at')[:12]), 'documents_total': contact.documents.count(),
        'presentations': list(contact.presentations.order_by('-created_at')[:6]),
        'portal': _portal_of(request, contact), 'timeline': timeline.events(contact),
        'ask_marid': _('Where do we stand with %(name)s (contact id %(id)s)? Answer in two sentences, then suggest the next step.')
                     % {'name': contact.name, 'id': contact.pk},
        'open_tasks': open_tasks, 'done_tasks': list(tasks.filter(status=Task.DONE).order_by('-completed_at')[:5]),
        'has_mailbox': MailAccount.objects.exists(),
        'can_edit': request.membership.can_edit, 'can_manage': request.membership.can_manage,
        'can_delete': _can_delete(request, contact)})


@_editor
@require_POST
def delete(request, pk):
    contact = get_object_or_404(Contact, pk=pk)
    if not _can_delete(request, contact):
        raise PermissionDenied
    name = contact.name
    contact.delete()
    audit.record(request, 'contact.deleted', name)
    messages.success(request, _('Deleted.'))
    return redirect('contacts:list')


@_editor
@require_POST
def interaction_add(request, pk):
    contact = get_object_or_404(Contact, pk=pk)
    form = InteractionForm(request.POST)
    if form.is_valid() and form.cleaned_data['body'].strip():
        item = form.save(commit=False)
        item.company, item.contact, item.author = request.company, contact, request.user
        item.save()
    else:
        messages.error(request, _('Write what happened.'))
    return redirect('contacts:detail', pk=contact.pk)


@_editor
@require_POST
def interaction_delete(request, pk):
    item = get_object_or_404(Interaction, pk=pk)
    if not (request.membership.can_manage or item.author_id == request.user.pk):
        raise PermissionDenied
    contact_pk = item.contact_id
    audit.record(request, AuditEvent.CONTACT_LOG_DELETED, f'Contact {contact_pk}', kind=item.kind)
    item.delete()
    return redirect('contacts:detail', pk=contact_pk)
