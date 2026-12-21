"""Layer 1.10 + money: every paid AI job of the identity / documents / AI studio sections, with the AI answering well and failing.
Rule checked from the ledger (independent of the app's own screens): a job that ends DONE is charged once; a job that ends FAILED
(or cancelled) is charged and refunded (net 0); the balance always equals the sum of the ledger."""
import json, sys, time
from kt import *
django_up()
from apps.jobs.models import Job
from apps.credits.models import Wallet, WalletTransaction
from apps.companies.models import Company
from django.db import connection
A = Company.objects.get(name='شركة ألف')
o = U('owner@a.kt')
def mode(m): open('/tmp/wk_kt/mock_mode', 'w').write(m)
def wait_jobs(t0, timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        connection.close()
        js = list(Job.objects.filter(pk__gt=t0))
        if js and all(j.status in ('done', 'failed', 'cancelled') for j in js): return js
        if not js and time.time() > end - timeout + 20: return []   # the action made no job at all
        time.sleep(2)
    connection.close(); return list(Job.objects.filter(pk__gt=t0))
def ledger_ok(c):
    connection.close()
    w = Wallet.objects.get(company=c); s = sum(WalletTransaction.objects.filter(company=c).values_list('delta', flat=True))
    return w.balance, s
START = 5_000_000
out = []
def run(name, fn, m='good'):
    mode(m); connection.close()
    last = Job.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    tx0 = WalletTransaction.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    a = snap(); r = fn(); js = wait_jobs(last); b = snap()
    d, lines = diff(a, b)
    connection.close()
    txs = list(WalletTransaction.objects.filter(pk__gt=tx0).values('delta', 'action', 'service_key', 'reference'))
    bal, s = ledger_ok(A)
    net = sum(t['delta'] for t in txs)
    status = [(j.pk, j.status, (j.error or '')[:90], (j.error_detail or '')[:60]) for j in js]
    rule = 'n/a'
    if js:
        if all(j.status == 'done' for j in js): rule = 'OK' if net < 0 and not any(t['action'] == 'refund' for t in txs) else 'CHECK'
        elif all(j.status in ('failed', 'cancelled') for j in js): rule = 'OK' if net == 0 else 'MONEY-BUG'
        else: rule = 'MIXED/TIMEOUT'
    print(f'[{rule}] {name} mode={m} http={r.status_code} {r.headers.get("Location","")} jobs={status} ledger={txs} balance={bal} sum={s} {"BAL!=LEDGER" if bal != START + s else ""}')
    for l in lines: print(l)
    out.append({'name': name, 'mode': m, 'rule': rule, 'jobs': status, 'txs': txs, 'diff': d})
    return r, js

if __name__ == '__main__':
    which = sys.argv[1:] or ['all']
    rec = 1
    import re
    EXPECTED = dict(re.findall(r'name="(expected_points_\w+)"[^>]*value="([^"]*)"', o.get('/app/documents/d/new/letter/').text))
    tests = [
        ('docops: translate record (standard)', lambda: o.post(f'/app/ai/{rec}/run/translate/', {'language': 'en', 'tier': 'standard'})),
        ('docops: summarise record', lambda: o.post(f'/app/ai/{rec}/run/summarize/', {'language': 'ar', 'length': 'short', 'tier': 'standard'})),
        ('library: AI read details', lambda: o.post(f'/app/documents/{rec}/read/', {})),
        ('identity: AI letterhead fr', lambda: o.post('/company/letterheads/create/', {'language': 'en', 'note': 'بسيط'})),
        ('presentation: new from brief', lambda: o.post('/app/ai/presentations/new/', {'title': 'عرض الشركة', 'brief': 'عرض تعريفي عن الشركة وخدماتها', 'language': 'ar', 'slides': '5', 'tier': 'standard', 'audience': 'عملاء', 'tone': 'رسمي', 'confirm': '1', 'expected_points': '1000'})),
        ('document: AI write letter', lambda: o.post('/app/documents/d/new/letter/', {'action': 'write_letterhead', **EXPECTED, 'doc_type': 'خطاب تعريف بالراتب', 'category': 'letters', 'language': 'ar', 'recipient': 'البنك', 'instructions': 'خطاب تعريف براتب الموظف أحمد'})),
        ('brand: logo standard', lambda: o.post('/app/ai/identity/create/logo/', {'tier': 'standard', 'note': 'شعار بسيط'})),
        ('brand: colours standard', lambda: o.post('/app/ai/identity/create/colors/', {'tier': 'standard'})),
        ('brand: business card', lambda: o.post('/app/ai/identity/create/business_card/', {'tier': 'standard', 'name': 'أحمد', 'title': 'مدير', 'phone': '1', 'email': 'a@x.kt'})),
        ('brand: letterhead element', lambda: o.post('/app/ai/identity/create/letterhead/', {'tier': 'standard'})),
    ]
    for m in (['good', '500'] if which == ['all'] else which):
        for name, fn in tests:
            try: run(name, fn, m)
            except Exception as e: print('ERROR', name, m, repr(e)[:300])
    json.dump(out, open(f'/tmp/wk_kt/out/s02_{"_".join(which)}.json', 'w'), ensure_ascii=False, indent=1, default=str)
