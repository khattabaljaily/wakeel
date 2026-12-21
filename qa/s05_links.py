"""Live check of the studio links: signature -> mail template, invoice -> document template, AI service PDF in the company's name."""
import time
from kt import *
django_up()
from django.db import connection
from apps.companies.models import Company
from apps.brand.models import BrandAsset
from apps.mail.models import MailTemplate
from apps.jobs.models import Job
A = Company.objects.get(name='شركة ألف'); o = U('owner@a.kt')
open('/tmp/wk_kt/mock_mode', 'w').write('good')
def wait(pk):
    for _ in range(90):
        connection.close(); a = BrandAsset.all_companies.get(pk=pk)
        if a.status in ('done', 'failed'): return a
        time.sleep(2)
# the designer needs the real AI: the finished signature comes from seed_brand_pieces.py
a = BrandAsset.all_companies.filter(company=A, element='email_signature', status='done').order_by('-pk').first()
from apps.brand.models import BrandFile; names = list(BrandFile.all_companies.filter(asset_id=a.pk).values_list('name', flat=True))
sig = next(n for n in names if n.startswith('signature-') and n.endswith('.html'))
r = o.post(f'/app/ai/identity/{a.pk}/signature/', {'name': sig}); connection.close()
from apps.brand.models import BrandKit
kit = BrandKit.all_companies.get(company=A)
print('PASS' if (kit.adopted or {}).get('email_signature', {}).get('file') == sig else 'FAIL', 'signature -> the mailbox signature', r.status_code, r.headers.get('Location'))
from apps.core.tenancy import company_context
from apps.brand import inuse
with company_context(A): out = inuse.signature_html()
print('PASS' if 'سارة' in out and '<script' not in out else 'FAIL', 'the signature sent with messages is cleaned', repr(out[:120]))
# invoice -> document template: the studio designer needs the real AI (not live-tested here; unit tests in apps/brand)
p = o.get('/app/ai/result/2/download/pdf/')
print('INFO result 2 pdf', p.status_code, p.headers.get('Content-Type'))
