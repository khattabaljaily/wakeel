"""One search box for the whole company: contacts, issued documents, the library, tasks, posts, digital assets, forms,
presentations and the person's own notes, each group with the few best matches and a link to the page that shows it.

Every word of the query must be found (in any of the fields of a group), so a longer query narrows the results; an Arabic
word is also tried without its article ("العقد" finds "عقد"). Only what the person's role may open is searched: forms and
presentations are for editors, notes are each person's own, and the text of a document is sealed so only its name, type and
addressee are searched. The managers are company-scoped, so nothing of another company can come back."""
from functools import reduce
from urllib.parse import quote
from operator import and_, or_

from django.db.models import Q
from django.urls import reverse
from django.utils.translation import gettext as _

MAX_QUERY = 100
PER_GROUP = 6
MAX_WORDS = 6


def words(query):
    out = []
    for word in str(query or '').split()[:MAX_WORDS]:
        word = word.strip('.,;:!?؟،"\'()').lower()
        if len(word) < 2:
            continue
        forms = {word}
        if word.startswith('ال') and len(word) > 4:
            forms.add(word[2:])
        out.append(forms)
    return out


def _match(queryset, fields, terms):
    """Every word (in one of its forms) in at least one of the fields."""
    if not terms:
        return queryset.none()
    each = [reduce(or_, [Q(**{f'{field}__icontains': form}) for field in fields for form in forms]) for forms in terms]
    return queryset.filter(reduce(and_, each))


def _date(value):
    return f'{value:%Y-%m-%d}' if value else ''


def _group(key, title, icon, rows, more_url=''):
    rows = list(rows)
    return {'key': key, 'title': title, 'icon': icon, 'items': rows[:PER_GROUP], 'more': len(rows) > PER_GROUP,
            'more_url': more_url} if rows else None


def search(request, query):
    """[group, ...] with at least one match each, in a fixed order."""
    from apps.assets.models import Asset
    from apps.contacts.models import Contact
    from apps.content.models import Post
    from apps.documents.models import Document
    from apps.forms.models import Form
    from apps.library.models import Record
    from apps.notes.models import Note
    from apps.presentations.models import Presentation
    from apps.tasks.models import Task

    terms = words(query)
    if not terms:
        return []
    can_edit = request.membership.can_edit
    limit = PER_GROUP + 1
    q = quote(str(query).strip()[:MAX_QUERY])
    groups = []

    contacts = _match(Contact.objects.all(), ('name', 'organization', 'job_title', 'email', 'phone', 'notes'), terms)[:limit]
    groups.append(_group('contacts', _('Contacts'), 'bi-person-lines-fill', [
        {'id': c.pk, 'title': c.name, 'meta': ' · '.join(v for v in (c.get_kind_display(), c.organization, c.email or c.phone) if v),
         'url': reverse('contacts:detail', args=[c.pk])} for c in contacts], reverse('contacts:list') + f'?q={q}'))

    documents = _match(Document.objects.select_related('contact'),
                       ('title', 'doc_type', 'recipient', 'contact__name', 'contact__organization'), terms)[:limit]
    groups.append(_group('documents', _('Issued documents'), 'bi-file-earmark-text', [
        {'id': d.pk, 'title': d.title, 'meta': ' · '.join(v for v in (d.recipient, _date(d.doc_date),
                                                           _('Cancelled') if d.revoked_at else '') if v),
         'url': reverse('documents:edit' if can_edit else 'documents:print', args=[d.pk])} for d in documents],
        reverse('documents:issued') + f'?q={q}'))

    records = _match(Record.objects.all(), ('title', 'doc_type', 'issuer', 'reference', 'notes'), terms)[:limit]
    groups.append(_group('library', _('Document management'), 'bi-folder2-open', [
        {'id': r.pk, 'title': r.title, 'meta': ' · '.join(v for v in (r.doc_type, r.issuer, _('expires %(date)s') % {'date': _date(r.expiry_date)}
                                                           if r.expiry_date else '') if v),
         'url': reverse('library:edit', args=[r.pk]) if can_edit else reverse('library:list') + f'?rec={r.pk}'} for r in records]))

    tasks = _match(Task.objects.select_related('assignee', 'contact'), ('title', 'description', 'contact__name'), terms)
    tasks = tasks.order_by('-created_at')[:limit]
    groups.append(_group('tasks', _('Tasks'), 'bi-check2-square', [
        {'id': t.pk, 'title': t.title, 'meta': ' · '.join(v for v in (t.get_status_display(), _date(t.due_date),
                                                           t.contact.name if t.contact else '') if v),
         'done': t.is_done, 'url': reverse('tasks:detail', args=[t.pk])} for t in tasks]))

    posts = _match(Post.objects.filter(company=request.company), ('title', 'caption', 'pillar', 'headline'), terms)
    posts = posts.order_by('-scheduled_at', '-id')[:limit]
    groups.append(_group('posts', _('المنشورات'), 'bi-megaphone', [
        {'id': p.pk, 'title': p.title, 'meta': ' · '.join(v for v in (p.get_status_display(),
                                                           _date(p.scheduled_at.date()) if p.scheduled_at else '') if v),
         'url': reverse('content:post_edit', args=[p.pk])} for p in posts]))

    assets = _match(Asset.objects.all(), ('name', 'provider', 'identifier', 'account', 'notes'), terms)[:limit]
    groups.append(_group('assets', _('Digital assets'), 'bi-hdd-network', [
        {'id': a.pk, 'title': a.name, 'meta': ' · '.join(v for v in (a.get_kind_display(), a.provider, _date(a.expiry_date)) if v),
         'url': reverse('assets:edit', args=[a.pk]) if can_edit else reverse('assets:list')} for a in assets]))

    if can_edit:
        forms = _match(Form.objects.all(), ('title', 'description'), terms)[:limit]
        groups.append(_group('forms', _('Forms and surveys'), 'bi-ui-checks', [
            {'id': f.pk, 'title': f.title, 'meta': _date(f.created_at), 'url': reverse('forms:detail', args=[f.pk])} for f in forms]))
        decks = _match(Presentation.objects.all(), ('title', 'brief', 'audience'), terms)[:limit]
        groups.append(_group('presentations', _('Smart presentations'), 'bi-easel', [
            {'id': p.pk, 'title': p.title, 'meta': _date(p.created_at), 'url': reverse('presentations:detail', args=[p.pk])} for p in decks]))

    notes = _match(Note.objects.filter(owner=request.user), ('title', 'body'), terms)[:limit]
    groups.append(_group('notes', _('Personal notes'), 'bi-journal-text', [
        {'id': n.pk, 'title': n.title, 'meta': _date(n.created_at), 'url': reverse('notes:edit', args=[n.pk])} for n in notes]))
    return [g for g in groups if g]
