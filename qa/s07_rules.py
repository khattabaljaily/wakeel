"""The gate's business rules not tried elsewhere (2026-12-21): negative and absurd numbers posted straight to the server, and a
cancelled document that must not be invoiced, marked paid, shown or signed in the client portal. Fresh seed (rebuild.sh)."""
import json, sys
sys.path.insert(0, '/home/khattab/LocalServer/Enjaz-Comprehensive-Test/tools')
from http_driver import BAD_NUMBERS
from kt import *
R = json.load(open('/tmp/wk_kt/round4.json')); A = R['A']
o = U('owner@a.kt'); guest = U()
django_up()
from django.db import connection
from apps.assets.models import Asset
from apps.documents.models import Document, DocumentSignature
from apps.presentations.models import Presentation
from apps.sharing.models import ClientPortal
results = []
def check(name, cond, detail=''):
    print(('OK  ' if cond else 'FAIL'), name, detail); results.append({'name': name, 'ok': bool(cond)})

# --- negative / absurd numbers
for value in BAD_NUMBERS:
    before = Asset.all_companies.count()
    r = o.post('/app/assets/new/', {'name': f'n {value!r}', 'kind': 'domain', 'expiry_date': '2027-01-01', 'cycle': 'yearly', 'cost': value, 'currency': 'QAR'})
    connection.close(); made = Asset.all_companies.order_by('-pk').first() if Asset.all_companies.count() > before else None
    sane = made is None or made.cost is None or (0 <= made.cost < 10 ** 9)
    check(f'asset cost {value!r}', r.status_code in (200, 302) and sane, f'{r.status_code} saved={made and made.cost}')
for value in ('-1', '0', '1000', '1e3', 'abc', '9' * 30):
    before = Presentation.all_companies.count()
    r = o.post('/app/ai/presentations/new/', {'title': 't', 'brief': 'b', 'language': 'ar', 'slides': value, 'tier': 'standard'})
    connection.close()
    check(f'slides {value!r} refused before any price', Presentation.all_companies.count() == before and r.status_code == 200 and 'name="confirm"' not in r.text, r.status_code)
for value in ('-30', '0', '100000', 'x'):
    r = o.post(f'/app/contacts/{A["contact"]}/portal/', {'days': value}); connection.close()
    p = ClientPortal.all_companies.filter(contact_id=A['contact'], revoked_at__isnull=True).order_by('-pk').first()
    from django.utils import timezone
    check(f'portal days {value!r} falls back to a listed length', p and 6 <= (p.expires_at - timezone.now()).days <= 366, p and p.expires_at)

# --- a cancelled document is closed
portal = ClientPortal.open_for(__import__('apps.contacts.models', fromlist=['Contact']).Contact.all_companies.get(pk=A['contact']),
                               __import__('apps.accounts.models', fromlist=['User']).User.objects.get(email='owner@a.kt'), 30)
o.post(f'/app/documents/d/{A["doc"]}/revoke/'); o.post(f'/app/documents/d/{A["invoice"]}/revoke/'); connection.close()
check('cancelled: both cancelled', Document.all_companies.filter(pk__in=[A['doc'], A['invoice']], revoked_at__isnull=False).count() == 2)
n = Document.all_companies.count()
r = o.post(f'/app/documents/d/{A["doc"]}/invoice/'); connection.close()
check('cancelled quote: no invoice made from it', Document.all_companies.count() == n, r.status_code)
r = o.post(f'/app/documents/d/{A["invoice"]}/paid/', {'paid': '1'}); connection.close()
check('cancelled invoice: cannot be marked paid', r.status_code == 404 and Document.all_companies.get(pk=A['invoice']).paid_at is None, r.status_code)
page = guest.get(f'/s/c/{portal.token}/')
check('cancelled: not offered in the client portal', f'/d/{A["doc"]}/' not in page.text and f'/d/{A["invoice"]}/' not in page.text, page.status_code)
# a fresh approved document for the contact, cancelled before anyone signs it
fresh = Document.all_companies.create(company_id=Document.all_companies.get(pk=A['doc']).company_id, contact_id=A['contact'], title='للتوقيع',
                                      language='ar', subject='s', body='b', status=Document.APPROVED)
check('fresh: offered before it is cancelled', f'/d/{fresh.pk}/' in guest.get(f'/s/c/{portal.token}/').text)
o.post(f'/app/documents/d/{fresh.pk}/revoke/'); connection.close()
r = guest.post(f'/s/c/{portal.token}/d/{fresh.pk}/sign/', {'name': 'نور', 'signature': 'x', 'agree': '1'}); connection.close()
check('cancelled: cannot be signed', r.status_code == 404 and not DocumentSignature.all_companies.filter(document_id=fresh.pk).exists(), r.status_code)
r = guest.get(f'/s/c/{portal.token}/d/{A["doc"]}/')
check('cancelled: its file is not served', r.status_code == 404, r.status_code)
json.dump(results, open('/tmp/wk_kt/out/s07.json', 'w'), ensure_ascii=False, indent=1)
print('TOTAL', len(results), 'FAIL', sum(1 for x in results if not x['ok']))
