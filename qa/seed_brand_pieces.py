"""The studio's designer needs the real AI, so the test copy gets finished pieces directly (2026-12-21): a letterhead and an e-mail
signature for company A, with the files the adopt actions read. s04 (KT-11) and s05 then test adopting them."""
from django.core.files.base import ContentFile
from apps.brand.models import BrandAsset, BrandFile
from apps.companies.models import Company
from apps.core.tenancy import company_context
A = Company.objects.get(name='شركة ألف')
png = open('/tmp/wk_kt/files/letterhead.png', 'rb').read()
sig = '<table><tr><td style="color:#123456">سارة — مديرة<br>s@a.kt<script>alert(1)</script></td></tr></table>'
with company_context(A):
    for element, files in (('letterhead', {'letterhead.png': png}), ('email_signature', {'signature-1-classic.html': sig.encode()})):
        a = BrandAsset.objects.create(company=A, element=element, tier='standard', status=BrandAsset.DONE)
        for name, data in files.items():
            BrandFile.objects.create(company=A, asset=a, name=name, size=len(data), file=ContentFile(data, name=name))
        print(element, a.pk)
