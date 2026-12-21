"""Press every <button type=button> on every swept page (Chromium, 1366x768, Arabic) and record what happened: a JS error,
a console error, or nothing. These buttons open menus, dialogs and panels; the HTTP matrix cannot reach them.
Reads /tmp/wk_kt/sweep_run.json (make_sweep.py); writes /tmp/wk_kt/out/clicks.csv (role, page, label, result)."""
import csv, json, sys
ONLY = sys.argv[2] if len(sys.argv) > 2 else None    # optional file of 'role,page' lines to redo
OUT = sys.argv[1] if len(sys.argv) > 1 else '/tmp/wk_kt/out/clicks.csv'
from playwright.sync_api import sync_playwright
cfg = json.load(open('/tmp/wk_kt/sweep_run.json'))
base = cfg['base']
fh = open(OUT, 'w', newline=''); out = csv.writer(fh); out.writerow(['role', 'page', 'label', 'result'])
bad = 0
with sync_playwright() as p:
    browser = p.chromium.launch()
    for role, pages in cfg['pages'].items():
        ctx = browser.new_context(viewport={'width': 1366, 'height': 768}, accept_downloads=True)
        ctx.grant_permissions(['clipboard-read', 'clipboard-write'], origin=base)   # the copy buttons need it; a real browser asks the user
        cookies = [{'name': k, 'value': v, 'url': base} for k, v in cfg['sessions'][role].items()] + [{'name': 'wakeel_lang', 'value': 'ar', 'url': base}]
        ctx.add_cookies(cookies)
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append('js: ' + str(e)[:120]))
        page.on('console', lambda m: errors.append('console: ' + m.text[:120]) if m.type == 'error' and 'favicon' not in m.text and 'Failed to load resource' not in m.text else None)
        page.on('dialog', lambda d: d.dismiss())
        only = set(filter(None, open(ONLY).read().split())) if ONLY else None
        for name, url in pages:
            if only is not None and f'{role},{name}' not in only: continue
            try:
                page.goto(base + url, wait_until='load', timeout=30000)
            except Exception as e:
                if 'Download is starting' in str(e):
                    out.writerow([role, name, '(page)', 'a file download, no buttons']); continue
                try:      # a download from the page before can abort the next navigation; one fresh try
                    page.close(); page = ctx.new_page(); page.on('pageerror', lambda e: errors.append('js: ' + str(e)[:120])); page.on('dialog', lambda d: d.dismiss())
                    page.goto(base + url, wait_until='load', timeout=30000)
                except Exception as e2:
                    kind = 'a file download, no buttons' if 'Download is starting' in str(e2) else 'not opened: ' + str(e2)[:80]
                    out.writerow([role, name, '(page)', kind]); continue
            if not page.url.startswith(base + url.split('?')[0]):
                out.writerow([role, name, '(page)', 'redirected to ' + page.url[len(base):]]); continue
            count = page.locator('button[type=button]').count()
            if not count:
                out.writerow([role, name, '(page)', 'opened, no buttons on it'])
            for i in range(count):
                b = page.locator('button[type=button]').nth(i)
                try:
                    label = (b.inner_text(timeout=1000) or b.get_attribute('aria-label') or b.get_attribute('title') or '').strip().replace('\n', ' ')[:60]
                    if not b.is_visible():
                        out.writerow([role, name, label, 'hidden at this size (opened by another control)']); continue
                    errors.clear()
                    b.click(timeout=3000)
                    page.wait_for_timeout(250)
                    result = '; '.join(sorted(set(errors))) or 'ok'
                    if errors: bad += 1
                    out.writerow([role, name, label, result])
                    if not page.url.startswith(base + url.split('?')[0]):
                        page.goto(base + url, wait_until='load', timeout=30000)
                    else:
                        page.keyboard.press('Escape')
                except Exception as e:
                    out.writerow([role, name, label if 'label' in dir() else '?', 'not clickable: ' + str(e).splitlines()[0][:80]])
        ctx.close()
    browser.close()
fh.close()    # without this the last rows stayed in the buffer and were lost (2026-12-22)
print('buttons with errors:', bad)
