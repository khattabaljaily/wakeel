"""Retest of the Enjaz Comprehensive Test findings on the live isolated server (after the fixes). Each line: PASS/FAIL, the finding, what was seen."""
import re, time
from kt import *
django_up()
from django.db import connection
from apps.companies.models import Company
from apps.documents.models import Document
from apps.audit.models import AuditEvent
from apps.brand.models import BrandAsset
A = Company.objects.get(name='شركة ألف')
res = []
def check(kt, ok, seen):
    res.append((kt, ok)); print('PASS' if ok else 'FAIL', kt, '·', seen)

# KT-01 login brake
u = U(); codes = [u.login('viewer@a.kt', f'bad-{i}').status_code for i in range(10)]
right = U().login('viewer@a.kt').status_code
check('KT-01', 429 in codes and right == 429, f'wrong tries {codes}, then the right password -> {right}')

# KT-04 share link brake is per visitor (CLIENT_IP_HEADER=X-Forwarded-For in this copy)
o = U('owner@a.kt')
r = o.get('/app/documents/share/new/record/1/'); v, _ = form_values(r.text, contains='days'); v['password'] = 'Secret-123'
r = o.post('/app/documents/share/new/record/1/', v); tok = re.findall(r'/s/([A-Za-z0-9_-]{20,43})/', o.get(r.headers['Location']).text)[0]
att = U(); a_codes = [att.s.post(BASE + f'/s/{tok}/', data={'password': f'x{i}', 'csrfmiddlewaretoken': att.csrf()}, headers={'X-Forwarded-For': '6.6.6.6'}, allow_redirects=False).status_code for i in range(8)]
vic = U(); vic.s.get(BASE + f'/s/{tok}/', headers={'X-Forwarded-For': '7.7.7.7'})
vr = vic.s.post(BASE + f'/s/{tok}/', data={'password': 'Secret-123', 'csrfmiddlewaretoken': vic.csrf()}, headers={'X-Forwarded-For': '7.7.7.7'}, allow_redirects=False)
check('KT-04', 429 in a_codes and vr.status_code in (200, 302) and 'blocked' not in vr.text and 'lock' not in vr.url, f'attacker {a_codes}; visitor with the right password -> {vr.status_code}')

# KT-02 editor cannot change the company identity through the studio
connection.close()
from apps.core.tenancy import company_context
with company_context(A):
    from django.core.files.base import ContentFile
    import io
    from PIL import Image
    from apps.brand.models import BrandFile
    asset = BrandAsset.objects.create(company=A, element='logo', tier='standard', status='done',
        design={'concepts': [{'n': 1, 'name': 'مفهوم', 'idea': 'x', 'symbol': '<svg xmlns="http://www.w3.org/2000/svg"/>'}],
                'palette': {'primary': '#AA0000', 'secondary': '#00AA00', 'accent': '#0000AA'}, 'pairing': 'classic-elegant', 'keywords': [], 'personality': ''})
    b = io.BytesIO(); Image.new('RGB', (300, 100), 'blue').save(b, 'PNG')
    f = BrandFile(company=A, asset=asset, name='c1_logo-horizontal.png', size=1); f.file.save('c1_logo-horizontal.png', ContentFile(b.getvalue()), save=False); f.save()
e = U('editor@a.kt')
before = Company.objects.values_list('primary_color', 'logo').get(pk=A.pk)
codes = [e.post(f'/app/ai/identity/{asset.pk}/choose/1/').status_code, e.post('/app/ai/identity/kit/start/', {'tier': 'standard'}).status_code,
         e.post(f'/app/ai/identity/{asset.pk}/delete/').status_code]
connection.close(); after = Company.objects.values_list('primary_color', 'logo').get(pk=A.pk)
check('KT-02', before == after and BrandAsset.all_companies.filter(pk=asset.pk).exists(), f'editor choose/kit/delete -> {codes}; identity unchanged={before == after}')

# KT-12 owner chooses: three colours and fonts
o.post(f'/app/ai/identity/{asset.pk}/choose/1/'); connection.close(); c = Company.objects.get(pk=A.pk)
check('KT-12', (c.primary_color, c.secondary_color, c.accent_color, c.heading_font, c.body_font) == ('#AA0000', '#00AA00', '#0000AA', 'amiri', 'amiri'),
      f'{c.primary_color} {c.secondary_color} {c.accent_color} {c.heading_font}/{c.body_font}')

# KT-13 a colour changed on the company page is the one the studio uses
vals, _ = form_values(o.get('/company/brand/').text, contains='primary_color'); vals['primary_color'] = '#00FF00'
o.post('/company/brand/', vals); connection.close()
from apps.brand import service
with company_context(A):
    kd = service.kit_dict(Company.objects.get(pk=A.pk), service.get_kit())
check('KT-13', kd['palette']['primary'] == '#00FF00', f"studio palette primary = {kd['palette']['primary']}")

# KT-11 studio letterhead becomes the company letterhead
lh = BrandAsset.all_companies.filter(company=A, element='letterhead', status='done').first()
before = Company.objects.get(pk=A.pk).letterhead.name
r = o.post(f'/app/ai/identity/{lh.pk}/letterhead/', {'name': 'letterhead.png', 'language': 'ar'}); connection.close()
after = Company.objects.get(pk=A.pk); 
check('KT-11', after.letterhead.name != before and after.asset_sources.get('letterhead') == 'created', f'{r.status_code} -> letterhead {before} => {after.letterhead.name}')

# KT-03 issued documents: editor cannot delete, manager cannot delete an issued one, QR still answers
r = o.post('/app/documents/d/new/letter/', {'manual': '1', 'title': 'خطاب صادر', 'recipient': 'x', 'language': 'ar', 'doc_date': '2026-12-03', 'body': 'نص',
                                            'category': 'letters', 'doc_type': 'خطاب', 'subject': 's', 'include_qr': 'on'})
pk = int(r.headers['Location'].rstrip('/').split('/')[-1]); o.get(f'/app/documents/d/{pk}/pdf/'); connection.close()
code = Document.all_companies.get(pk=pk).verify_code
c1 = e.post(f'/app/documents/d/{pk}/delete/').status_code; c2 = o.post(f'/app/documents/d/{pk}/delete/').status_code
connection.close(); exists = Document.all_companies.filter(pk=pk).exists(); qr = U().get(f'/v/{code}/').status_code
check('KT-03', exists and qr == 200, f'editor delete -> {c1}, owner delete -> {c2}, still there={exists}, QR page -> {qr}')

# KT-05 a draft deleted by a manager leaves a line
with company_context(A):
    d = Document.objects.create(company=A, title='مسودة', kind='letter', language='ar', status='draft'); d.subject = 's'; d.body = 'b'; d.save()
o.post(f'/app/documents/d/{d.pk}/delete/'); connection.close()
check('KT-05', AuditEvent.all_companies.filter(action='document.deleted', target=f'Document {d.pk}').exists(), 'document.deleted in the activity log')

# KT-06 ads account without Facebook
r = o.post('/app/ads/account/', {'account': 'act_1'}); check('KT-06', r.status_code == 302, f'-> {r.status_code}')

# KT-07 error pages
r = U().get('/no-such-page/'); r2 = U(lang='en').get('/no-such-page/')
check('KT-07', 'الصفحة غير موجودة' in r.text and 'Page not found' in r2.text, f'404 ar/en ours: {"الصفحة غير موجودة" in r.text}/{"Page not found" in r2.text}')
x = U(); x.s.get(BASE + '/accounts/login/'); r = x.s.post(BASE + '/accounts/login/', data={'username': 'a', 'password': 'b'})
check('KT-07b', r.status_code == 403 and 'انتهت صلاحية الصفحة' in r.text, f'CSRF failure -> {r.status_code}')

# KT-09 next never leaves the site
locs = [o.post(p, {'next': 'https://evil.example/x'}).headers.get('Location') for p in ('/notifications/read-all/', f'/company/switch/{A.pk}/', '/app/inbox/1/dismiss/')]
check('KT-09', not any((l or '').startswith(('http', '//')) for l in locs), f'{locs}')

# KT-10 no dead button
r = o.post('/app/documents/d/new/letter/', {'action': 'write', 'doc_type': 'نوع جديد تماماً', 'category': 'letters', 'language': 'ar', 'recipient': 'x', 'instructions': 'x'})
check('KT-10', 'value="write_new_template"' in r.text and 'value="write"' not in r.text, 'only the template action is offered')

# KT-14 / KT-20 / KT-21 texts
r = o.get('/app/documents/d/new/letter/', ); en = U('owner@a.kt', lang='en')
o.post('/i18n/set/', {'language': 'ar'})
eo = U('owner@a.kt'); eo.post('/i18n/set/', {'language': 'en'}); page = eo.get('/company/brand/').text
check('KT-20', 'املأ من الورقة' not in page and 'Fill from the paper' in page, 'English company page has no Arabic button text')
eo.post('/i18n/set/', {'language': 'ar'})
lhp = o.get('/company/letterheads/').text
check('KT-21', '>AI<' not in lhp and 'مروس' not in o.get('/app/ai/identity/').text, 'one name, no Latin badge')

# KT-16 viewer menu
check('KT-16', '/app/ai/identity/' not in U('viewer@a.kt').get('/app/').text, 'viewer menu has no studio link')
print('\nPASS', sum(ok for _, ok in res), '/', len(res))
import shutil; shutil.rmtree('/tmp/wk_kt/counters', ignore_errors=True)      # the brakes this script set must not hold the next scripts back
