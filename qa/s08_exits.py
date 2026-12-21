"""The ways out that the matrix skips on purpose (they would end its own sessions or delete the seed), tried live with throwaway
accounts (2026-12-22): log out, the console's enter-as-owner and its exit, leave a company, delete a company, delete an account."""
import json, sys
from kt import *
django_up()
from django.db import connection
from apps.accounts.models import User
from apps.companies.models import Company, Membership
from apps.credits.models import Wallet
results = []
def check(name, cond, detail=''):
    print(('OK  ' if cond else 'FAIL'), name, detail); results.append({'name': name, 'ok': bool(cond)})

def fresh_user(email, **kw):
    User.objects.filter(email=email).delete()
    return User.objects.create_user(email, email, PW, first_name=email.split('@')[0], is_approved=True, **kw)
X = Company.objects.create(name='شركة مؤقتة', industry='تقنية', country='قطر', description='للحذف', city='الدوحة', phone='+97455550001')
Wallet.objects.get_or_create(company=X, defaults={'balance': 1000})
x, y = fresh_user('x@x.kt'), fresh_user('y@x.kt')
Membership.objects.create(company=X, user=x, role='owner'); Membership.objects.create(company=X, user=y, role='editor')
connection.close()

# --- log out
u = U('x@x.kt')
check('x can open the dashboard', u.get('/app/').status_code == 200)
check('log out by GET is refused (needs POST)', u.get('/accounts/logout/').status_code == 405)
r = u.post('/accounts/logout/')
check('log out by POST', r.status_code == 302, r.headers.get('Location'))
r = u.get('/app/')
check('after log out the dashboard asks to log in', r.status_code == 302 and '/accounts/login/' in r.headers.get('Location', ''), r.headers.get('Location'))

# --- console: enter as the owner, then exit
root = U('root@kt.kt')
r = root.post(f'/ops/subscriptions/{X.pk}/login-as/', {'password': 'wrong'})
check('enter-as with a wrong admin password stays root', root.get('/ops/').status_code == 200)
r = root.post(f'/ops/subscriptions/{X.pk}/login-as/', {'password': PW})
page = root.get('/app/', allow_redirects=True).text
check('enter-as with the password lands in the company as its owner', r.status_code == 302 and 'شركة مؤقتة' in page)
check('while inside, the console is closed', root.get('/ops/').status_code in (302, 403, 404))
check('exit by GET refused', root.get('/accounts/exit-impersonation/').status_code == 405)
r = root.post('/accounts/exit-impersonation/')
check('exit returns to the console as root', r.status_code == 302 and '/ops/subscriptions/' in r.headers.get('Location', '') and root.get('/ops/').status_code == 200)
plain = U('x@x.kt')
r = plain.post('/accounts/exit-impersonation/')
check('exit without having entered just logs out', r.status_code == 302 and plain.get('/app/').status_code == 302)

# --- leave a company
ou, yu = U('x@x.kt'), U('y@x.kt')
r = ou.post('/company/leave/')
connection.close()
check('the owner cannot leave', Membership.objects.filter(company=X, user=x).exists())
r = yu.post('/company/leave/')
connection.close()
check('an editor leaves', r.status_code == 302 and not Membership.objects.filter(company=X, user=y).exists())
check('after leaving the company pages are closed', yu.get('/app/contacts/').status_code == 302)

# --- delete the company
Membership.objects.create(company=X, user=y, role='admin'); connection.close()
yu = U('y@x.kt')
yu.post('/company/delete/', {'confirm_name': 'شركة مؤقتة'})
connection.close()
check('an admin (not owner) cannot delete the company', Company.objects.filter(pk=X.pk).exists())
ou.post('/company/delete/', {'confirm_name': 'شركة أخرى'})
connection.close()
check('a wrong name deletes nothing', Company.objects.filter(pk=X.pk).exists())
r = ou.post('/company/delete/', {'confirm_name': ' شركة مؤقتة '})
connection.close()
check('the owner with the right name deletes it and all in it', r.status_code == 302 and not Company.objects.filter(pk=X.pk).exists()
      and not Wallet.objects.filter(company_id=X.pk).exists() and not Membership.objects.filter(company_id=X.pk).exists())
check('other companies untouched', Company.objects.filter(name__in=['شركة ألف', 'شركة باء']).count() == 2)

# --- delete the account
r = ou.post('/accounts/delete/', {'password': 'wrong'})
connection.close()
check('a wrong password keeps the account', r.status_code == 200 and User.objects.filter(email='x@x.kt').exists())
r = ou.post('/accounts/delete/', {'password': PW})
connection.close()
check('the right password deletes it and logs out', r.status_code == 302 and not User.objects.filter(email='x@x.kt').exists() and ou.get('/app/').status_code == 302)
check('the deleted account cannot log in', U('x@x.kt').login_status == 200)
User.objects.filter(email='y@x.kt').delete()

# --- the database admin (the matrix leaves it out; the console links to it)
a = U()
r = a.get('/admin/')
check('admin asks anonymous to log in', r.status_code == 302 and 'login' in r.headers.get('Location', ''))
r = a.get('/admin/login/')
check('admin login is the site login page (one way in)', r.status_code == 302 and r.headers.get('Location', '').startswith('/accounts/login/?next=/admin/'))
page = a.get('/accounts/login/?next=/admin/').text
check('that page has the show-password button', 'إظهار كلمة المرور' in page or 'Show password' in page)
a = U(); r = a.login('root@kt.kt', 'wrong')
check('a wrong password does not open admin', r.status_code == 200 and a.get('/admin/').status_code == 302)
a = U('owner@a.kt')
check('a company owner (not staff) cannot open admin', a.get('/admin/').status_code in (302, 403))
a = U('root@kt.kt')
check('the system admin opens admin', a.get('/admin/').status_code == 200)

bad = [c for c in results if not c['ok']]
print(f'{len(results) - len(bad)} of {len(results)} passed')
json.dump(results, open('/tmp/wk_kt/out/s08.json', 'w'), ensure_ascii=False, indent=1)
sys.exit(1 if bad else 0)
