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
r = o.post('/app/ai/identity/create/email_signature/', {'tier': 'standard', 'name': 'سارة', 'title': 'مديرة', 'phone': '1', 'email': 's@a.kt'})
a = wait(int(r.headers['Location'].rstrip('/').split('/')[-1])); from apps.brand.models import BrandFile; names = list(BrandFile.all_companies.filter(asset_id=a.pk).values_list('name', flat=True))
sig = next(n for n in names if n.startswith('signature-') and n.endswith('.html') and 'embedded' not in n)
r = o.post(f'/app/ai/identity/{a.pk}/signature/', {'name': sig}); connection.close()
t = MailTemplate.all_companies.filter(company=A).order_by('-pk').first()
print('PASS' if t and '{{body}}' in t.html and '{{logo}}' in t.html else 'FAIL', 'signature -> mail template', r.status_code, r.headers.get('Location'))
r = o.post('/app/ai/identity/create/invoice/', {'tier': 'standard'}); a = wait(int(r.headers['Location'].rstrip('/').split('/')[-1]))
r = o.post(f'/app/ai/identity/{a.pk}/template/', {'name': 'invoice.pdf'}); connection.close()
job = Job.objects.order_by('-pk').first()
print('PASS' if 'working' in (r.headers.get('Location') or '') and job.params.get('record_id') else 'FAIL', 'invoice -> template import queued', r.headers.get('Location'))
p = o.get('/app/ai/result/2/download/pdf/')
print('INFO result 2 pdf', p.status_code, p.headers.get('Content-Type'))
