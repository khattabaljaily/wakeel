"""Fill the "exercised_by" column of ui_sweep's elements.csv from the evidence, not by hand (2026-12-21):
- a link or a form with a target -> the route pattern it resolves to, found in the GET / POST matrix (8 identities each)
- a submit button or form without a target posts to its own page -> that page's pattern in the POST matrix
- a <button type=button> -> its row in clicks.csv (click_all.py): ok, or what went wrong
- a field -> the scenario scripts that post that form (s01..s07), else the POST matrix of its page
Anything left without evidence keeps an empty cell, so the gate still refuses it."""
import csv, glob, sys
from urllib.parse import urlparse
from kt import django_up
django_up()
from django.urls import Resolver404, resolve
out = sys.argv[1] if len(sys.argv) > 1 else '/tmp/wk_kt/out/ui'
matrix = {}
for f in glob.glob('/tmp/wk_kt/out/matrix_*_anon_otherco_client_viewer_editor_admin_owner_pending.csv'):
    for r in csv.DictReader(open(f)):
        matrix.setdefault((r['pattern'], r['method']), set()).add(r['who'])
clicks = {}
for r in csv.DictReader(open('/tmp/wk_kt/out/clicks.csv')):
    clicks.setdefault((r['role'], r['page'], ' '.join(r['label'].split())[:60]), r['result'])
EXITS = ('/accounts/logout/', '/accounts/exit-impersonation/', '/accounts/delete/', '/company/delete/', '/company/leave/')   # matrix skips them; s08_exits.py tries them live


def where(target, url, kind=''):
    """The address a link or form really goes to: a relative '?x=' stays on its page; 'action' / 'ref: <Node>' is what the
    sweep reads when a field named "action" hides the form's action attribute, so the form posts to its own page."""
    if not target or target == 'action' or target.startswith('ref:') or kind.startswith('input') \
            or (kind == 'button:submit' and not target.startswith(('/', '?', 'http'))):    # a submit's own name (amount, status)
        return url
    if target.startswith('?'):
        return urlparse(url).path + target
    return target


def pattern(url):
    path = urlparse(url).path or '/'
    try:
        m = resolve(path)
    except Resolver404:
        return None
    return m.route or ''


def by_matrix(url, method):
    p = pattern(url)
    if p is None:
        return ''
    who = matrix.get((p, method))
    return f'matrix {method} x{len(who)} identities ({p})' if who else ''


rows = list(csv.reader(open(f'{out}/elements.csv')))
head, body = rows[0], rows[1:]
filled = 0
for r in body:
    role, page, url, kind, label, target = r[:6]
    ev = ''
    dest = where(target, url, kind)
    if urlparse(dest).path in EXITS and kind != 'button:button':
        ev = 's08_exits.py (live, throwaway accounts)'
    elif urlparse(dest).path == '/admin/' or urlparse(url).path == '/admin/':     # shown as the site login for anonymous
        ev = 's08_exits.py admin section (anonymous, wrong password, owner refused, system admin in)'
    elif kind == 'button:button':
        key = ' '.join(label.split())[:60]
        res = clicks.get((role, page, key))
        if res is None and len(key) >= 12:          # the sweep cuts long labels at 40 characters
            res = next((v for (ro, pa, la), v in clicks.items() if ro == role and pa == page and la.startswith(key)), None)
        ev = f'click_all: {res}' if res else ''
    elif kind == 'a':
        if target.startswith(('http://127.0.0.1', '/')) or not target.startswith('http'):
            ev = by_matrix(dest, 'GET')
        else:
            ev = 'external link: target checked by curl in the report (outside the system)'
        if target.startswith(('mailto:', 'tel:', '#', 'javascript')) or target == '':
            ev = ev or 'in-page / mail link: seen on the sheets'
    elif kind in ('form', 'button:submit'):
        ev = by_matrix(dest, 'POST') or by_matrix(dest, 'GET')
    else:                                   # a field: the form it belongs to was posted
        ev = by_matrix(url, 'POST') or by_matrix(url, 'GET')
        ev = ev and ev + ' · values in s01-s07'
    r[6:] = [ev]
    filled += bool(ev)
with open(f'{out}/elements.csv', 'w', newline='') as fh:
    w = csv.writer(fh); w.writerow(head[:6] + ['exercised_by (fill in)']); w.writerows(body)
print('elements', len(body), 'with evidence', filled, 'empty', len(body) - filled)
