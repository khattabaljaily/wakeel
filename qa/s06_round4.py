"""Layer 1 + 3 for round 4 (2026-12-21): client portal, e-signature, invoices and payment, the timeline, learning from corrections.
Every action between two DB snapshots, like s01; the seed is seed_round4.py (ids in /tmp/wk_kt/round4.json)."""
import base64, io, json, re
from kt import *
from PIL import Image, ImageDraw
R = json.load(open('/tmp/wk_kt/round4.json')); A, B = R['A'], R['B']
o, ob, ed, vw, cl = U('owner@a.kt'), U('owner@b.kt'), U('editor@a.kt'), U('viewer@a.kt'), U('client@a.kt')
guest = U()
results = []
ALLOW = ('audit.AuditEvent', 'notifications.Notification', 'accounts.User')

def act(name, fn, expect, allow=ALLOW, status=None):
    a = snap(); r = fn(); b = snap()
    d, lines = diff(a, b)
    got = set(d); unexpected = got - set(expect) - set(allow); missing = set(expect) - got
    code = getattr(r, 'status_code', None)
    bad_status = status is not None and code not in (status if isinstance(status, tuple) else (status,))
    ok = not unexpected and not missing and not bad_status
    print(('OK  ' if ok else 'FAIL'), name, '->', code, (r.headers.get('Location', '') if hasattr(r, 'headers') else ''))
    for l in lines: print(l)
    if unexpected: print('  UNEXPECTED:', unexpected)
    if missing: print('  MISSING:', missing)
    if bad_status: print('  STATUS: wanted', status)
    results.append({'name': name, 'ok': ok, 'status': code})
    return r

def check(name, cond, detail=''):
    print(('OK  ' if cond else 'FAIL'), name, detail); results.append({'name': name, 'ok': bool(cond)})

def drawn(w=400, h=150, ink=True):
    im = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    if ink: ImageDraw.Draw(im).line([(20, 100), (120, 30), (220, 110), (360, 40)], fill=(20, 20, 20, 255), width=5)
    buf = io.BytesIO(); im.save(buf, 'PNG'); return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()

cA = A['contact']; tA = A['token']; tB = B['token']
# --- opening and closing the portal: who may
act('portal: viewer cannot open', lambda: vw.post(f'/app/contacts/{cA}/portal/', {'days': '30'}), [], status=(302, 403))   # refused: back to the dashboard with a message
act('portal: client role cannot open', lambda: cl.post(f'/app/contacts/{cA}/portal/', {'days': '30'}), [], status=(302, 403))
act('portal: other company cannot open', lambda: ob.post(f'/app/contacts/{cA}/portal/', {'days': '30'}), [], status=404)
act('portal: odd days fall back to 30', lambda: o.post(f'/app/contacts/{cA}/portal/', {'days': '9999'}), ['sharing.ClientPortal'], status=302)
django_up()
from apps.sharing.models import ClientPortal
from django.utils import timezone
live = ClientPortal.all_companies.filter(contact_id=cA, revoked_at__isnull=True).order_by('-pk').first()
check('portal: one live link per contact', ClientPortal.all_companies.filter(contact_id=cA, revoked_at__isnull=True).count() == 1)
check('portal: 30 days when the number is odd', live and 29 <= (live.expires_at - timezone.now()).days <= 30)
old = U().get(f'/s/c/{tA}/'); check('portal: the old link is gone after a new one', old.status_code == 404, old.status_code)
tA = live.token
# --- the public page
p = guest.get(f'/s/c/{tA}/')
check('portal page: 200', p.status_code == 200, p.status_code)
check('portal page: noindex + no-store', 'noindex' in p.headers.get('X-Robots-Tag', '') and 'no-store' in p.headers.get('Cache-Control', ''), dict(p.headers))
check('portal page: framing denied', p.headers.get('X-Frame-Options') == 'DENY', p.headers.get('X-Frame-Options'))
check('portal page: approved quote listed', 'عرض سعر A' in p.text)
check('portal page: draft not listed', 'مسودة A' not in p.text)
check('portal page: other company not listed', 'عرض سعر B' not in p.text and 'عميل B' not in p.text)
check('portal page: no staff names or e-mails', 'owner@a.kt' not in p.text)
for bad in ('x', 'A' * 43, tA[:-1] + ('A' if tA[-1] != 'A' else 'B'), tA + 'A', '..%2F..%2Fadmin'):
    r = guest.get(f'/s/c/{bad}/'); check(f'portal: bad token {bad[:12]!r} -> 404', r.status_code == 404, r.status_code)
# --- files through the portal
r = guest.get(f'/s/c/{tA}/d/{A["doc"]}/'); check('portal file: own approved quote is a PDF', r.status_code == 200 and r.content[:4] == b'%PDF', (r.status_code, r.headers.get('Content-Type')))
for name, pk in (('draft', A['draft']), ('other company', B['doc']), ('missing', 99999)):
    r = guest.get(f'/s/c/{tA}/d/{pk}/'); check(f'portal file: {name} -> 404', r.status_code == 404, r.status_code)
r = guest.get(f'/s/c/{tA}/p/1/pdf/'); check('portal deck: none -> 404', r.status_code == 404, r.status_code)
r = guest.get(f'/s/c/{tA}/p/1/exe/'); check('portal deck: bad kind -> 404', r.status_code == 404, r.status_code)
# --- replies
act('reply: approve', lambda: guest.post(f'/s/c/{tA}/d/{A["doc"]}/reply/', {'action': 'approve'}), ['contacts.Interaction'], status=302)
act('reply: answer with attack text', lambda: guest.post(f'/s/c/{tA}/d/{A["doc"]}/reply/', {'action': 'answer', 'text': '<script>alert(1)</script> {{7*7}} نريد تعديل السعر'}), ['contacts.Interaction', 'tasks.Task'], status=302)
act('reply: empty answer does nothing', lambda: guest.post(f'/s/c/{tA}/d/{A["doc"]}/reply/', {'action': 'answer', 'text': '   '}), [], status=302)
act('reply: on a draft -> 404', lambda: guest.post(f'/s/c/{tA}/d/{A["draft"]}/reply/', {'action': 'approve'}), [], status=404)
act('reply: other company doc -> 404', lambda: guest.post(f'/s/c/{tA}/d/{B["doc"]}/reply/', {'action': 'approve'}), [], status=404)
act('reply: GET not allowed', lambda: guest.get(f'/s/c/{tA}/d/{A["doc"]}/reply/'), [], status=405)
act('reply: without CSRF refused', lambda: U().post(f'/s/c/{tA}/d/{A["doc"]}/reply/', {'action': 'approve'}, csrf=False), [], status=403)
p = guest.get(f'/s/c/{tA}/'); check('portal page: answer shown escaped', '<script>alert(1)' not in p.text and 'نريد تعديل السعر' in p.text)
c = o.get(f'/app/contacts/{cA}/'); check('contact page: answer in timeline, escaped', 'نريد تعديل السعر' in c.text and '<script>alert(1)' not in c.text)
# --- signature
sig = lambda **kw: guest.post(f'/s/c/{tA}/d/{A["doc"]}/sign/', {'name': 'نور العميل', 'signature': drawn(), 'agree': '1', **kw})
act('sign: without agree', lambda: sig(agree=''), [], status=302)
act('sign: one-letter name', lambda: sig(name='ن'), [], status=302)
act('sign: blank pad', lambda: sig(signature=drawn(ink=False)), [], status=302)
act('sign: not a PNG', lambda: sig(signature='data:image/png;base64,' + base64.b64encode(b'<svg onload=alert(1)>').decode()), [], status=302)
act('sign: tiny image', lambda: sig(signature=drawn(10, 5)), [], status=302)
act('sign: too big', lambda: sig(signature='data:image/png;base64,' + 'A' * 300000), [], status=302)
act('sign: on a draft -> 404', lambda: guest.post(f'/s/c/{tA}/d/{A["draft"]}/sign/', {'name': 'نور', 'signature': drawn(), 'agree': '1'}), [], status=404)
act('sign: valid', lambda: sig(), ['documents.DocumentSignature', 'contacts.Interaction'], status=302)
act('sign: second time refused', lambda: sig(), [], status=302)
pdf = o.get(f'/app/documents/d/{A["doc"]}/print/?embed=1'); check('print: shows the signature', 'esign' in pdf.text and 'نور العميل' in pdf.text)
# --- invoices and payment
act('invoice: viewer cannot', lambda: vw.post(f'/app/documents/d/{A["doc"]}/invoice/'), [], status=(302, 403))   # refused: back to the dashboard with a message
act('invoice: other company -> 404', lambda: ob.post(f'/app/documents/d/{A["doc"]}/invoice/'), [], status=404)
act('invoice: GET not allowed', lambda: ed.get(f'/app/documents/d/{A["doc"]}/invoice/'), [], status=405)
r = act('invoice: editor makes one', lambda: ed.post(f'/app/documents/d/{A["doc"]}/invoice/'), ['documents.Document', 'documents.DocumentContent'], status=302)
from apps.documents.models import Document
inv = Document.all_companies.filter(origin_id=A['doc']).order_by('-pk').first()
check('invoice: copies contact, finance, origin', inv and inv.contact_id == cA and inv.category == 'finance' and inv.is_invoice, inv and (inv.contact_id, inv.category, inv.doc_type))
act('paid: viewer cannot', lambda: vw.post(f'/app/documents/d/{inv.pk}/paid/', {'paid': '1'}), [], status=(302, 403))   # refused: back to the dashboard with a message
act('paid: other company -> 404', lambda: ob.post(f'/app/documents/d/{inv.pk}/paid/', {'paid': '1'}), [], status=404)
u = o.get('/app/documents/d/issued/?status=unpaid'); check('unpaid list has it', f'/d/{inv.pk}/' in u.text)
act('paid: mark paid', lambda: ed.post(f'/app/documents/d/{inv.pk}/paid/', {'paid': '1'}), ['documents.Document', 'contacts.Interaction'], status=302)
act('paid: mark paid again does nothing', lambda: ed.post(f'/app/documents/d/{inv.pk}/paid/', {'paid': '1'}), [], status=302)
u = o.get('/app/documents/d/issued/?status=unpaid'); check('unpaid list no longer has it', f'/d/{inv.pk}/' not in u.text)
act('paid: back to unpaid', lambda: ed.post(f'/app/documents/d/{inv.pk}/paid/', {'paid': '0'}), ['documents.Document', 'contacts.Interaction'], status=302)
# --- signature broken by an edit
d = Document.all_companies.get(pk=A['doc'])
vals, _ = form_values(o.get(f'/app/documents/d/{A["doc"]}/').text, contains='subject')
vals['body'] = (vals.get('body') or '') + '\nسطر أضيف بعد التوقيع.'
act('edit after signing', lambda: o.post(f'/app/documents/d/{A["doc"]}/', vals), ['documents.DocumentContent'], allow=ALLOW + ('library.Record', 'documents.Document'), status=302)
e = o.get(f'/app/documents/d/{A["doc"]}/'); check('editor warns the text changed after signing', 'بعد أن وقّعه' in e.text or 'after it was signed' in e.text)
pdf = o.get(f'/app/documents/d/{A["doc"]}/print/?embed=1'); check('print: a broken signature is not printed', 'نور العميل' not in pdf.text or 'esign' not in pdf.text)
# --- revoke
act('portal: editor closes it', lambda: ed.post(f'/app/contacts/{cA}/portal/close/'), ['sharing.ClientPortal'], status=302)
for path in (f'/s/c/{tA}/', f'/s/c/{tA}/d/{A["doc"]}/'):
    r = guest.get(path); check(f'closed portal: {path[-12:]} -> 404', r.status_code == 404, r.status_code)
act('closed portal: reply refused', lambda: guest.post(f'/s/c/{tA}/d/{A["doc"]}/reply/', {'action': 'approve'}), [], status=404)
# expired
pb = ClientPortal.all_companies.get(token=tB); pb.expires_at = timezone.now() - timezone.timedelta(minutes=1); pb.save()
r = guest.get(f'/s/c/{tB}/'); check('expired portal -> 404', r.status_code == 404, r.status_code)
json.dump(results, open('/tmp/wk_kt/out/s06.json', 'w'), ensure_ascii=False, indent=1)
print('TOTAL', len(results), 'FAIL', sum(1 for x in results if not x['ok']))
