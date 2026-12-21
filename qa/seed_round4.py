"""Round 4 seed (2026-12-21): contacts in A and B, approved documents for the client, an invoice, a portal link for each company."""
from apps.accounts.models import User
from apps.companies.models import Company
from apps.contacts.models import Contact, Interaction
from apps.documents.models import Document
from apps.sharing.models import ClientPortal
from apps.core.tenancy import company_context
A = Company.objects.get(name='شركة ألف'); B = Company.objects.get(name='شركة باء')
oa = User.objects.get(email='owner@a.kt'); ob = User.objects.get(email='owner@b.kt')
out = {}
for co, owner, tag in ((A, oa, 'A'), (B, ob, 'B')):
    with company_context(co):
        c, _ = Contact.objects.get_or_create(company=co, name=f'عميل {tag}', defaults=dict(email=f'client{tag.lower()}@x.kt', created_by=owner))
        d = Document.objects.filter(company=co, contact=c, title=f'عرض سعر {tag}').first() or Document.objects.create(
            company=co, contact=c, title=f'عرض سعر {tag}', recipient=c.name, language='ar', subject='عرض سعر خدمات',
            body='نتشرف بتقديم عرض السعر التالي.\nالمبلغ: ١٠٠٠ ريال.', created_by=owner, status=Document.APPROVED)
        inv = Document.objects.filter(company=co, origin=d).first() or Document.objects.create(
            company=co, contact=c, title=f'فاتورة {tag}', doc_type='فاتورة', category='finance', recipient=c.name, language='ar',
            subject='فاتورة', body='المبلغ المستحق: ١٠٠٠ ريال.', created_by=owner, status=Document.APPROVED, origin=d)
        draft = Document.objects.filter(company=co, contact=c, title=f'مسودة {tag}').first() or Document.objects.create(
            company=co, contact=c, title=f'مسودة {tag}', language='ar', subject='مسودة', body='لم تعتمد بعد.', created_by=owner, status=Document.DRAFT)
        Interaction.objects.get_or_create(company=co, contact=c, body=f'ملاحظة أولى {tag}', defaults=dict(author=owner))
        p = ClientPortal.open_for(c, owner, 30)
        out[tag] = dict(contact=c.pk, doc=d.pk, invoice=inv.pk, draft=draft.pk, token=p.token)
import json; json.dump(out, open('/tmp/wk_kt/round4.json', 'w')); print(out.keys(), {k: {kk: vv for kk, vv in v.items() if kk != 'token'} for k, v in out.items()})
