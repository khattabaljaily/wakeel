"""Money edges: 6 simultaneous paid requests on a balance that pays for one; a stale price; another company's record; zero balance."""
import threading, time
from kt import *
django_up()
from apps.credits.models import Wallet, WalletTransaction
from apps.companies.models import Company
from apps.jobs.models import Job
from django.db import connection
B = Company.objects.get(name='شركة باء')
open('/tmp/wk_kt/mock_mode', 'w').write('good')
def bal():
    connection.close(); w = Wallet.objects.get(company=B); return w.balance, sum(WalletTransaction.objects.filter(company=B).values_list('delta', flat=True))
Wallet.objects.filter(company=B).update(balance=1500)
WalletTransaction.objects.create(company=B, delta=1500 - 5_000_000, action='admin_grant', description='kt: set balance to 1500')
print('before', bal())
us = [U('owner@b.kt') for _ in range(6)]
for u in us: u.csrf()
res = [None] * 6; gate = threading.Barrier(6)
def go(i):
    gate.wait(); res[i] = us[i].post('/app/ai/3/run/translate/', {'language': 'en', 'tier': 'standard'})
ts = [threading.Thread(target=go, args=(i,)) for i in range(6)]; [t.start() for t in ts]; [t.join() for t in ts]
print('codes', [(r.status_code, r.headers.get('Location')) for r in res])
time.sleep(20)
connection.close()
print('after', bal(), 'jobs B', list(Job.objects.filter(company=B).values_list('status', flat=True)))
w, s = bal(); print('NEGATIVE BALANCE' if w < 0 else 'balance not negative', 'LEDGER MISMATCH' if w != 5_000_000 + s else 'ledger matches')
o = U('owner@b.kt')
r = o.post('/app/ai/1/run/translate/', {'language': 'en', 'tier': 'standard'}); print('B on A record ->', r.status_code, r.headers.get('Location'))
gap = 5_000_000 - bal()[0]; Wallet.objects.filter(company=B).update(balance=5_000_000); WalletTransaction.objects.create(company=B, delta=gap, action='admin_grant', description='kt: reset')
r = o.post('/app/ai/3/run/translate/', {'language': 'en', 'tier': 'standard', 'expected_points': '1'}); print('stale price ->', r.status_code, r.headers.get('Location'))
time.sleep(3); print('after stale', bal())
