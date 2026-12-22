"""Every link a role is shown must open for that role (KT-16, 2026-12-22).

    python crawl_links.py [roles...]        (default: editor viewer client; sessions from /tmp/wk_kt/sweep_run.json)

From the dashboard, follow every internal GET link a page shows (breadth first, read-only: exits, downloads and anything that
changes data on GET are skipped), and report each link that answers 403 together with the page that shows it. Exit code 1 if
any. Run after `make_sweep.py` on a fresh database; it only reads."""
import json, re, sys
from collections import deque
from urllib.parse import urljoin, urlparse
import requests

cfg = json.load(open('/tmp/wk_kt/sweep_run.json')); base = cfg['base']
roles = sys.argv[1:] or ['editor', 'viewer', 'client']
SKIP = ('/accounts/logout/', '/accounts/exit-impersonation/', '/accounts/delete/', '/company/delete/', '/company/leave/',
        '/static/', '/media/', '/admin/', '/i18n/')
DOWNLOAD = re.compile(r'/(pdf|docx|zip|download|file|export|template)/?$|\.(html|csv|xlsx|png|jpg|svg)$')
bad = []
for role in roles:
    s = requests.Session()
    for k, v in cfg['sessions'][role].items():
        s.cookies.set(k, v)
    s.cookies.set('wakeel_lang', 'ar')
    seen, todo, shown = set(), deque(['/app/']), {}
    while todo and len(seen) < 3000:
        path = todo.popleft()
        if path in seen:
            continue
        seen.add(path)
        r = s.get(base + path, allow_redirects=False, timeout=30)
        shown.setdefault(path, set())
        if r.status_code != 200 or 'text/html' not in r.headers.get('content-type', ''):
            continue
        for href in re.findall(r'<a\b[^>]*\bhref="([^"#]+)', r.text):
            u = urlparse(urljoin(base + path, href.replace('&amp;', '&')))
            if u.netloc != urlparse(base).netloc:
                continue
            link = u.path + ('?' + u.query if u.query else '')
            if link.startswith(SKIP) or DOWNLOAD.search(u.path):
                continue
            shown.setdefault(link, set()).add(path)
            if link not in seen:
                todo.append(link)
    refused = []
    for link, pages in shown.items():
        if link in seen:
            r = s.get(base + link, allow_redirects=False, timeout=30)
            # 403, or an edit page sending a reader back to the dashboard («view only»): either way the link is a dead end
            back = r.status_code == 302 and urlparse(r.headers.get('Location', '')).path == '/app/' and link != '/app/'
            if (r.status_code == 403 or back) and pages:
                refused.append((link + ('  (back to the dashboard)' if back else ''), sorted(pages)[:3]))
    print(f'{role}: {len(seen)} pages opened, {len(refused)} links lead nowhere for this role')
    for link, pages in sorted(refused):
        print(f'   {link}   shown on {", ".join(pages)}')
        bad.append((role, link))
sys.exit(1 if bad else 0)
