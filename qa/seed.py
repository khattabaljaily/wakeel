"""Enjaz Comprehensive Test seed: two companies (A, B), every role, a pending company, a suspended user, a superuser. Passwords are fake."""
from apps.accounts.models import User
from apps.companies.models import Company, Membership
from apps.credits.models import Wallet
from apps.companies import operators
PW = 'Kt-Strong-pass-2026'
def user(email, **kw):
    u = User.objects.filter(email=email).first() or User.objects.create_user(email, email, PW, first_name=email.split('@')[0], **kw)
    return u
def company(name, **kw):
    d = dict(industry='تقنية المعلومات', country='قطر', description='شركة تجريبية لاختبار إنجاز الشامل', city='الدوحة', phone='+97455550000',
             website='https://example.com', official_email='info@example.com', legal_name=name + ' ذ.م.م', address='الدوحة، قطر',
             cr_number='12345', tax_number='999')
    d.update(kw)
    c = Company.objects.filter(name=name).first() or Company.objects.create(name=name, **d)
    try: operators.assign(c, 'QA'); c.save()
    except Exception as e: print('operator', e)
    Wallet.objects.get_or_create(company=c, defaults={'balance': 5_000_000})
    return c
A = company('شركة ألف'); B = company('شركة باء')
P = company('شركة معلّقة', is_approved=False)
for role in ['owner', 'admin', 'editor', 'viewer', 'client']:
    Membership.objects.get_or_create(company=A, user=user(f'{role}@a.kt'), defaults={'role': role})
Membership.objects.get_or_create(company=B, user=user('owner@b.kt'), defaults={'role': 'owner'})
Membership.objects.get_or_create(company=P, user=user('owner@p.kt'), defaults={'role': 'owner'})
s = user('suspended@a.kt'); s.is_active = False; s.save(); Membership.objects.get_or_create(company=A, user=s, defaults={'role': 'editor'})
r = user('root@kt.kt', is_superuser=True, is_staff=True)
print('A', A.pk, A.operator, A.currency, 'B', B.pk, 'P', P.pk, 'users', User.objects.count())
