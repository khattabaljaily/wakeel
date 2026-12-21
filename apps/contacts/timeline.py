"""Everything that happened with one contact, newest first, in one list: what the team wrote in the history (calls,
meetings, notes, e-mails, answers from forms and the client portal), the documents issued for them, the presentations made
for them, and the tasks about them (opened and done). The contact's page shows it; Marid reads it to say where things stand."""
import datetime

from django.utils import timezone

LIMIT = 40


def _day(value):
    """A date or a datetime as the local day, for sorting and showing."""
    return timezone.localdate(value) if isinstance(value, datetime.datetime) else value


def events(contact, limit=LIMIT):
    """[{'day', 'at', 'type', 'obj'}] newest first. type: note | document | presentation | task | task_done."""
    from apps.tasks.models import Task
    rows = [{'day': i.date, 'at': i.created_at, 'type': 'note', 'obj': i}
            for i in contact.interactions.select_related('author', 'document').order_by('-date', '-created_at')[:limit]]
    rows += [{'day': _day(d.created_at), 'at': d.created_at, 'type': 'document', 'obj': d}
             for d in contact.documents.order_by('-created_at')[:limit]]
    rows += [{'day': _day(p.created_at), 'at': p.created_at, 'type': 'presentation', 'obj': p}
             for p in contact.presentations.order_by('-created_at')[:limit]]
    for t in contact.tasks.select_related('assignee').order_by('-created_at')[:limit]:
        rows.append({'day': _day(t.created_at), 'at': t.created_at, 'type': 'task', 'obj': t})
        if t.status == Task.DONE and t.completed_at:
            rows.append({'day': _day(t.completed_at), 'at': t.completed_at, 'type': 'task_done', 'obj': t})
    rows.sort(key=lambda r: (r['day'], r['at']), reverse=True)
    return rows[:limit]


def as_text(contact, limit=25):
    """The same story as plain lines for the AI (the caller fences it as data)."""
    from apps.tasks.models import Task
    lines = [f'{contact.name} ({contact.get_kind_display()}{", " + contact.organization if contact.organization else ""})'
             + (f'; source: {contact.source}' if contact.source else '')]
    for row in events(contact, limit):
        obj, day = row['obj'], row['day'].isoformat()
        if row['type'] == 'note':
            who = (obj.author.first_name or obj.author.email) if obj.author else 'the contact / Wakeel'
            extra = f' [document: {obj.document.title}]' if obj.document_id else ''
            lines.append(f'{day} {obj.get_kind_display()} by {who}: {obj.body[:400]}{extra}')
        elif row['type'] == 'document':
            lines.append(f'{day} document issued: {obj.title} ({obj.get_status_display()}{", cancelled" if obj.revoked_at else ""})')
        elif row['type'] == 'presentation':
            lines.append(f'{day} presentation made: {obj.title}')
        elif row['type'] == 'task':
            state = 'open' if obj.status != Task.DONE else 'done'
            due = f', due {obj.due_date.isoformat()}' if obj.due_date else ''
            lines.append(f'{day} task opened: {obj.title} ({state}{due})')
        else:
            lines.append(f'{day} task done: {obj.title}')
    return '\n'.join(lines)
