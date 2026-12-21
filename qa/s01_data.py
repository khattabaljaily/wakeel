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
    vals.update(chg); return vals

# --- company details / identity
act('company: upload logo', lambda: o.post('/company/brand/', brand_post(o), files={'logo': open(F + 'logo.png', 'rb')}), ['companies.Company'])
act('company: change colours and fonts', lambda: o.post('/company/brand/', brand_post(o, primary_color='#123456', secondary_color='#654321', accent_color='#ABCDEF', heading_font='amiri', body_font='plex')), ['companies.Company'])
act('letterhead: upload main (ar)', lambda: o.post('/company/letterheads/add/', {'language': 'ar'}, files={'file': open(F + 'letterhead.png', 'rb')}), ['companies.Company'])
act('letterhead: upload en variant (PDF)', lambda: o.post('/company/letterheads/add/', {'language': 'en'}, files={'file': open(F + 'doc.pdf', 'rb')}), ['identity.LetterheadVariant'])
act('letterhead: hostile HTML as png', lambda: o.post('/company/letterheads/add/', {'language': 'fr'}, files={'file': open(F + 'fake.png', 'rb')}), [])
act('letterhead: SVG upload', lambda: o.post('/company/letterheads/add/', {'language': 'de'}, files={'file': open(F + 'evil.svg', 'rb')}), [])
# --- library
act('library: upload pdf (no AI read)', lambda: o.post('/app/documents/upload/', {'title': 'سجل تجاري', 'category': 'company', 'expiry_date': '2027-01-15'}, files={'file': open(F + 'doc.pdf', 'rb')}), ['library.Record'])
act('library: upload image', lambda: o.post('/app/documents/upload/', {'title': 'صورة هوية', 'category': 'company'}, files={'file': open(F + 'photo.jpg', 'rb')}), ['library.Record'])
act('library: empty file', lambda: o.post('/app/documents/upload/', {'title': 'فارغ', 'category': 'company'}, files={'file': open(F + 'empty.pdf', 'rb')}), [])
act('library: html disguised as png', lambda: o.post('/app/documents/upload/', {'title': 'خبيث', 'category': 'company'}, files={'file': open(F + 'fake.png', 'rb')}), [])
act('library B: upload pdf', lambda: ob.post('/app/documents/upload/', {'title': 'ملف باء', 'category': 'company'}, files={'file': open(F + 'doc.pdf', 'rb')}), ['library.Record'])
# --- documents typed by hand
doc = lambda u, t, extra={}: u.post('/app/documents/d/new/letter/', {'manual': '1', 'title': t, 'recipient': 'السيد المدير', 'language': 'ar',
        'doc_date': '2026-12-03', 'body': 'نص الخطاب <script>alert(1)</script> {{7*7}}', 'category': 'letters', 'doc_type': 'خطاب تعريف', 'subject': 'تعريف', **extra})
act('document: typed letter with QR', lambda: doc(o, 'خطاب تعريف', {'include_qr': 'on'}), ['documents.Document', 'documents.DocumentContent'])
act('document B: typed letter', lambda: doc(ob, 'خطاب باء'), ['documents.Document', 'documents.DocumentContent'])
# --- workspace
act('task: create', lambda: o.post('/app/tasks/new/', {'title': 'مهمة <b>1</b>', 'priority': 'normal', 'description': 'x', 'due_date': '2026-12-10'}), ['tasks.Task'])
act('contact: create', lambda: o.post('/app/contacts/new/', {'name': 'جهة <img src=x onerror=alert(1)>', 'kind': 'client', 'email': 'c@x.kt', 'phone': '123'}), ['contacts.Contact'])
act('note: create', lambda: o.post('/app/notes/new/', {'title': 'ملاحظة', 'body': 'نص'}), ['notes.Note'])
act('announcement: create', lambda: o.post('/app/announcements/new/', {'title': 'إعلان', 'body': 'نص', 'kind': 'notice'}), ['announcements.Announcement'])
act('asset: create domain', lambda: o.post('/app/assets/new/', {'name': 'example.com', 'kind': 'domain', 'provider': 'x', 'expiry_date': '2027-01-01', 'cycle': 'yearly', 'cost': '50', 'currency': 'QAR'}), ['assets.Asset'])
json.dump(results, open('/tmp/wk_kt/out/s01.json', 'w'), ensure_ascii=False, indent=1)
