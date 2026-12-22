"""Write /tmp/wk_kt/sweep_run.json for Enjaz-Comprehensive-Test/tools/ui_sweep.py from the test database's real ids
(2026-12-21: 3 engines x 6 screens x ar/en, the round-4 pages included). Sessions come from fresh sign-ins."""
import json
from kt import *
django_up()
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.documents.models import Document
from apps.library.models import Record
from apps.sharing.models import ClientPortal
from apps.tasks.models import Task
A = Company.objects.get(name='شركة ألف')
first = lambda qs: qs.order_by('pk').values_list('pk', flat=True).first()
contact = first(Contact.all_companies.filter(company=A))
doc = first(Document.all_companies.filter(company=A, status=Document.APPROVED, origin__isnull=True, contact__isnull=False))
invoice = first(Document.all_companies.filter(company=A, origin__isnull=False))
record = first(Record.all_companies.filter(company=A))
task = first(Task.all_companies.filter(company=A))
portal = ClientPortal.all_companies.filter(company=A, revoked_at__isnull=True).order_by('-pk').first()
owner = [['dashboard', '/app/'], ['company', '/company/brand/'], ['identity-studio', '/app/ai/identity/'], ['letterheads', '/company/letterheads/'],
         ['library', '/app/documents/'], ['library-upload', '/app/documents/upload/'], ['library-edit', f'/app/documents/{record}/'],
         ['issued', '/app/documents/d/issued/'], ['issued-unpaid', '/app/documents/d/issued/?status=unpaid'],
         ['doc-new-ai', '/app/documents/d/new/letter/'], ['doc-new-manual', '/app/documents/d/new/letter/?manual=1'],
         ['doc-edit', f'/app/documents/d/{doc}/'], ['invoice-edit', f'/app/documents/d/{invoice}/'], ['doc-print', f'/app/documents/d/{doc}/print/?embed=1'],
         ['doc-templates', '/app/documents/d/templates/'], ['ai-hub', '/app/ai/'], ['ai-translate', '/app/ai/translate/'],
         ['presentations', '/app/ai/presentations/'], ['presentation-new', '/app/ai/presentations/new/'], ['marid', '/app/ai/marid/'],
         ['marid-ask', f'/app/ai/marid/?ask=x'], ['share-list', '/app/documents/share/'], ['wallet', '/company/wallet/'], ['team', '/company/team/'],
         ['tasks', '/app/tasks/'], ['task', f'/app/tasks/{task}/'], ['contacts', '/app/contacts/'], ['contact', f'/app/contacts/{contact}/'],
         ['plans', '/app/plans/'], ['posts', '/app/posts/'], ['calendar', '/app/calendar/'], ['mail', '/app/mail/'], ['mail-compose', '/app/mail/compose/'],
         ['forms', '/app/forms/'], ['assets', '/app/assets/'], ['notes', '/app/notes/'], ['announcements', '/app/announcements/'],
         ['activity', '/company/activity/'], ['notifications', '/notifications/'], ['account', '/accounts/password/'],
         ['missing-page', '/app/no-such-page/']]
pages = {
    'owner': owner,
    'editor': [['dashboard', '/app/'], ['contact', f'/app/contacts/{contact}/'], ['doc-edit', f'/app/documents/d/{doc}/'], ['library', '/app/documents/']],
    'viewer': [['dashboard', '/app/'], ['contact', f'/app/contacts/{contact}/'], ['forbidden', '/company/brand/']],
    'client': [['dashboard', '/app/'], ['forbidden', '/app/documents/']],
    'root': [['ops', '/ops/'], ['ops-subs', '/ops/subscriptions/']],
    'anon': [['home', '/'], ['login', '/accounts/login/'], ['register', '/accounts/register/'], ['reset', '/accounts/password/reset/'],
             ['about', '/about/'], ['terms', '/terms/'], ['privacy', '/privacy/'], ['portal', f'/s/c/{portal.token}/'],
             ['portal-bad', '/s/c/' + 'x' * 43 + '/'], ['share-bad', '/s/' + 'x' * 32 + '/'], ['verify-bad', '/v/ABCDEF123456/']],
}
# Every page a swept page links to is planned too (the gate refuses unplanned ones): the list found by the first sweep of
# 2026-12-21 is kept in sweep_discovered.txt. Ids are stable on a fresh seed; a portal token is today's.
import os, re
planned = {u for v in pages.values() for _n, u in v}
# A public form's code is random per seed too (2026-12-22: the list kept round 2's code, so later sweeps shot a 404
# "no such form" while the gate's discovered.txt named the real one): it is today's form, under a stable page name.
from apps.forms.models import Form
form_code = Form.all_companies.filter(audience='public').order_by('pk').values_list('code', flat=True).first()
assert form_code, 'the seed has no public form'
for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sweep_discovered.txt')):
    path = re.sub(r'^/s/c/[^/]+/', f'/s/c/{portal.token}/', line.strip())
    if path.startswith('/f/'):
        if f'/f/{form_code}/' not in planned:
            pages['anon'].append(['form-public', f'/f/{form_code}/']); planned.add(f'/f/{form_code}/')
        continue
    if not path or path in planned:
        continue
    role = 'root' if path.startswith('/ops/') else 'anon' if path.startswith(('/s/', '/admin/', '/meta/', '/f/')) else 'owner'
    pages[role].append([re.sub(r'[^a-z0-9]+', '-', path.strip('/').replace(portal.token, 'token')) or 'root-page', path])
    planned.add(path)
who = {'owner': 'owner@a.kt', 'editor': 'editor@a.kt', 'viewer': 'viewer@a.kt', 'client': 'client@a.kt', 'root': 'root@kt.kt'}
sessions = {k: {'wakeel_sessionid': U(v).s.cookies.get('wakeel_sessionid')} for k, v in who.items()}
sessions['anon'] = {}
assert all(s.get('wakeel_sessionid') for k, s in sessions.items() if k != 'anon'), sessions.keys()
cfg = {'base': BASE, 'engines': ['chromium', 'webkit', 'firefox'],
       'screens': ['desktop', 'laptop', 'tablet-land', 'tablet', 'mobile', 'mobile-small'],
       'variants': [{'name': 'ar', 'lang': 'ar', 'cookies': {'wakeel_lang': 'ar'}}, {'name': 'en', 'lang': 'en', 'cookies': {'wakeel_lang': 'en'}}],
       'sessions': sessions, 'pages': pages,
       'expect_status': {'missing-page': 404, 'forbidden': 403, 'share-bad': 404, 'verify-bad': 404, 'portal-bad': 404},
       'ignore_console': ['favicon'], 'settle_ms': 700, 'allow_text': ['English', 'العربية', 'Wakeel', '.kt', 'QAR']}
json.dump(cfg, open('/tmp/wk_kt/sweep_run.json', 'w'), ensure_ascii=False, indent=1)
print('pages', sum(len(v) for v in pages.values()), 'ids', dict(contact=contact, doc=doc, invoice=invoice, record=record, task=task))
