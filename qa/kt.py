"""Small HTTP user for the Enjaz Comprehensive Test of Wakeel (requests, multipart uploads, no redirects followed unless asked)."""
import re, requests
BASE = 'http://127.0.0.1:8765'
PW = 'Kt-Strong-pass-2026'
CSRF = 'wakeel_csrftoken'

class U:
    def __init__(self, email=None, lang='ar'):
        self.s = requests.Session(); self.s.headers['Referer'] = BASE + '/'; self.email = email
        self.s.cookies.set('wakeel_lang', lang)
        if email: self.login(email)
    def login(self, email, pw=PW):
        self.s.get(BASE + '/accounts/login/')
        r = self.s.post(BASE + '/accounts/login/', data={'username': email, 'password': pw, 'csrfmiddlewaretoken': self.csrf()}, allow_redirects=False)
        self.login_status = r.status_code
        return r
    def csrf(self):
        if not self.s.cookies.get(CSRF): self.s.get(BASE + '/accounts/login/')
        return self.s.cookies.get(CSRF)
    def get(self, path, **kw):
        kw.setdefault('allow_redirects', False); return self.s.get(BASE + path, timeout=120, **kw)
    def post(self, path, data=None, files=None, csrf=True, **kw):
        data = dict(data or {})
        if csrf: data['csrfmiddlewaretoken'] = self.csrf()
        kw.setdefault('allow_redirects', False)
        return self.s.post(BASE + path, data=data, files=files, timeout=120, headers={'X-CSRFToken': self.csrf() if csrf else ''}, **kw)
    def form_fields(self, path):
        html = self.get(path, allow_redirects=True).text
        return re.findall(r'name="([^"]+)"', html)

def form_values(html, form_index=None, contains=None):
    """The current values of a form on the page (inputs, selects, textareas), as the browser would send them."""
    import lxml.html
    doc = lxml.html.fromstring(html)
    forms = doc.forms
    if contains:
        forms = [f for f in forms if f.xpath(f'.//*[@name="{contains}"]')]
    f = forms[form_index or 0]
    out = {}
    for el in f.inputs:
        n = el.name
        if not n or n == 'csrfmiddlewaretoken': continue
        t = (el.get('type') or '').lower()
        if t == 'file': continue
        if t in ('checkbox', 'radio'):
            if el.checked: out.setdefault(n, el.get('value', 'on'))
            continue
        if el.tag == 'select':
            v = el.value
            if v is None:
                opts = el.value_options
                v = opts[0] if opts else ''
            out[n] = v if not isinstance(v, set) else list(v)
        else:
            out[n] = el.value or ''
    return out, f.get('action')


# ---- in-process DB snapshots (the Enjaz-Comprehensive-Test dbdiff idea, without a subprocess per action) ----
_django = None
def django_up():
    global _django
    if _django: return
    import os, sys
    sys.path[:0] = ['/tmp/wk_kt/src', '/tmp/wk_kt']
    os.environ['DJANGO_SETTINGS_MODULE'] = 'kt_live'
    import django; django.setup(); _django = True

IGNORE = {'sessions.Session', 'admin.LogEntry', 'contenttypes.ContentType', 'auth.Permission'}
def snap():
    django_up()
    from django.apps import apps
    from django.db import connection
    connection.close()
    data = {}
    for m in apps.get_models():
        if m._meta.label in IGNORE or m._meta.proxy or not m._meta.managed: continue
        data[m._meta.label] = {str(r[m._meta.pk.attname]): {k: (v if isinstance(v, (int, float, bool, type(None), str)) else str(v)) for k, v in r.items()}
                               for r in m._base_manager.all().values()}
    return data

def diff(a, b, quiet=('updated_at', 'last_login', 'modified')):
    """{'Model': {'+': n, '-': n, '~': {field: n}}} and printable lines."""
    out, lines = {}, []
    for label in sorted(set(a) | set(b)):
        x, y = a.get(label, {}), b.get(label, {})
        add, rem = set(y) - set(x), set(x) - set(y)
        ch = {}
        for k in set(x) & set(y):
            for f in y[k]:
                if x[k].get(f) != y[k].get(f) and f not in quiet:
                    ch[f] = ch.get(f, 0) + 1
        if add or rem or ch:
            out[label] = {'+': len(add), '-': len(rem), '~': ch}
            lines.append(f'  {label}: +{len(add)} -{len(rem)} ~{ch}' + (f'  new={[{kk: vv for kk, vv in y[i].items() if kk in ("id","status","company_id","delta","action","balance","kind","element","title","name")} for i in list(add)[:3]]}' if add else ''))
    return out, lines
