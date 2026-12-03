import io
from django.core.files.base import ContentFile
from PIL import Image
from apps.companies.models import Company
from apps.core.tenancy import company_context
from apps.brand.models import BrandAsset, BrandFile
A = Company.objects.get(name='شركة ألف')
with company_context(A):
    a = BrandAsset.objects.create(company=A, element='logo', tier='standard', status='done',
        design={'concepts': [{'n': 1, 'name': 'مفهوم', 'idea': 'x', 'symbol': '<svg xmlns="http://www.w3.org/2000/svg"/>'}],
                'palette': {'primary': '#AA0000', 'secondary': '#00AA00', 'accent': '#0000AA'}, 'pairing': 'x', 'keywords': [], 'personality': ''})
    b = io.BytesIO(); Image.new('RGB', (300, 100), 'blue').save(b, 'PNG')
    f = BrandFile(company=A, asset=a, name='c1_logo-horizontal.png', size=len(b.getvalue())); f.file.save('c1_logo-horizontal.png', ContentFile(b.getvalue()), save=False); f.save()
    print('asset', a.pk, 'company colours', A.primary_color, A.secondary_color, A.logo.name)
