"""Layer 1.2: every action of the documents / identity / workspace sections, one at a time, between two DB snapshots.
Each action states what it must change; anything else (or anything missing) is printed as UNEXPECTED / MISSING."""
import json, sys
from kt import *
F = '/tmp/wk_kt/files/'
o = U('owner@a.kt'); ob = U('owner@b.kt')
results = []
def act(name, fn, expect, allow=('audit.AuditEvent', 'notifications.Notification', 'accounts.User')):
    a = snap(); r = fn(); b = snap()
    d, lines = diff(a, b)
    exp = set(expect); got = set(d)
    unexpected = got - exp - set(allow); missing = exp - got
    ok = not unexpected and not missing
    print(('OK  ' if ok else 'FAIL'), name, '->', getattr(r, 'status_code', r), getattr(r, 'headers', {}).get('Location', '') if hasattr(r, 'headers') else '')
    for l in lines: print(l)
    if unexpected: print('  UNEXPECTED:', unexpected)
    if missing: print('  MISSING:', missing)
    results.append({'name': name, 'ok': ok, 'status': getattr(r, 'status_code', None), 'diff': d})
    return r

def brand_post(u, **chg):
    vals, action = form_values(u.get('/company/brand/').text, contains='primary_color')
