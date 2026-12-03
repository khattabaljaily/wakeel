"""Layer 3.4: every route x GET/POST x identity (anonymous, another company's owner, client, viewer, editor, admin, owner, pending
company owner) with company A's real ids. Each request is bracketed by a checksum of every table (sessions, audit, notifications and
jobs' heartbeat excluded), so a request that changes data is seen. Output: /tmp/wk_kt/out/matrix.csv"""
import csv, re, sys
from kt import *
django_up()
from django.db import connection
SKIP_TABLES = {'django_session', 'audit_auditevent', 'notifications_notification', 'django_admin_log', 'accounts_user'}
def checksum():
    connection.close()
    with connection.cursor() as c:
        c.execute('show tables'); ts = [r[0] for r in c.fetchall() if r[0] not in SKIP_TABLES]
        c.execute('CHECKSUM TABLE ' + ','.join(f'`{t}`' for t in ts)); return dict(c.fetchall())
def changed(a, b): return sorted(k.split('.')[-1] for k in a if a[k] != b.get(k))
IDS = {'identity/create/': 'colors', 'identity/<int:pk>/choose': None}
def fill(p):
    p = p.replace('<int:pk>/choose/<int:n>', '2/choose/1')
    rules = [('app/ai/identity/<int:pk>/file/<path:name>', 'app/ai/identity/2/file/colors.png'), ('<str:element>', 'colors'), ('<str:kind>/<int:pk>', 'translate/1'),
             ('<int:pk>/run/<str:kind>', '1/run/translate'), ('new/<str:kind>/<int:pk>', 'new/document/1'), ('<str:kind>', 'translate' if p.startswith('app/ai/') else ('letter' if 'documents/d/new' in p else ('pptx' if 'presentations' in p else 'document'))),
             ('<str:fmt>', 'pdf'), ('<str:language>', 'en'), ('<int:qid>', '1'), ('<int:rid>', '1'), ('<int:n>', '1'), ('<str:token>', 'x' * 32), ('<str:code>', 'ABCDEF123456'),
             ('<uidb64>', 'MQ'), ('<token>', 'abc-def'), ('<str:operator>', 'banan'), ('<int:post_pk>', '1'), ('<int:uid>', '1'), ('<int:index>', '0'), ('<str:name>', 'x.pdf')]
    for a, b in rules: p = p.replace(a, b)
    if 'working/<int:pk>' in p: p = p.replace('<int:pk>', '10')
    if 'app/ai/identity/<int:pk>' in p: p = p.replace('<int:pk>', '2')
    if p.startswith('company/team/'): p = p.replace('<int:pk>', '3')
    p = re.sub(r'<int:\w+>', '1', p); p = re.sub(r'<(?:str|slug|path):\w+>', 'x', p)
    return '/' + p
rows = [r for r in csv.DictReader(open('/tmp/wk_kt/out/inv/urls.csv')) if not r['pattern'].startswith(('admin/', '^media', 'static/', 'jsi18n'))]
who = {'anon': None, 'otherco': 'owner@b.kt', 'client': 'client@a.kt', 'viewer': 'viewer@a.kt', 'editor': 'editor@a.kt', 'admin': 'admin@a.kt',
       'owner': 'owner@a.kt', 'pending': 'owner@p.kt'}
methods = sys.argv[1].split(',') if len(sys.argv) > 1 else ['GET']
idents = sys.argv[2].split(',') if len(sys.argv) > 2 else list(who)
sess = {k: U(v) if v else U() for k, v in who.items() if k in idents}
out = csv.writer(open(f'/tmp/wk_kt/out/matrix_{"_".join(methods)}_{"_".join(idents)}.csv', 'w')); out.writerow(['url', 'pattern', 'method', 'who', 'code', 'location', 'db_changed'])
n = 0
for r in rows:
    url = fill(r['pattern'])
    if 'logout' in url or 'exit-impersonation' in url or 'accounts/delete' in url or 'company/delete' in url or 'company/leave' in url: continue
    for m in methods:
        if m == 'POST' and 'POST' not in r['methods'] and r['methods'] not in ('', 'ANY', 'GET,POST'): pass
        for k, u in sess.items():
            a = checksum()
            try:
                resp = u.get(url) if m == 'GET' else u.post(url, {})
                code, loc = resp.status_code, resp.headers.get('Location', '')
            except Exception as e:
                code, loc = 'EXC', repr(e)[:80]
            b = checksum(); ch = changed(a, b)
            out.writerow([url, r['pattern'], m, k, code, loc[:90], ' '.join(ch)]); n += 1
print('requests', n)
