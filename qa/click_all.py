"""Press every <button type=button> on every swept page (Chromium, 1366x768, Arabic) and record what happened: a JS error,
a console error, or nothing. These buttons open menus, dialogs and panels; the HTTP matrix cannot reach them.
Reads /tmp/wk_kt/sweep_run.json (make_sweep.py); writes /tmp/wk_kt/out/clicks.csv (role, page, label, result)."""
import csv, json
from playwright.sync_api import sync_playwright
cfg = json.load(open('/tmp/wk_kt/sweep_run.json'))
base = cfg['base']
out = csv.writer(open('/tmp/wk_kt/out/clicks.csv', 'w')); out.writerow(['role', 'page', 'label', 'result'])
bad = 0
with sync_playwright() as p:
    browser = p.chromium.launch()
    for role, pages in cfg['pages'].items():
        ctx = browser.new_context(viewport={'width': 1366, 'height': 768})
        cookies = [{'name': k, 'value': v, 'url': base} for k, v in cfg['sessions'][role].items()] + [{'name': 'wakeel_lang', 'value': 'ar', 'url': base}]
        ctx.add_cookies(cookies)
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append('js: ' + str(e)[:120]))
        page.on('console', lambda m: errors.append('console: ' + m.text[:120]) if m.type == 'error' and 'favicon' not in m.text and 'Failed to load resource' not in m.text else None)
        page.on('dialog', lambda d: d.dismiss())
        for name, url in pages:
            try:
                page.goto(base + url, wait_until='load', timeout=30000)
            except Exception as e:
                out.writerow([role, name, '(page)', 'not opened: ' + str(e)[:80]]); continue
            if not page.url.startswith(base + url.split('?')[0]):
                out.writerow([role, name, '(page)', 'redirected to ' + page.url[len(base):]]); continue
            count = page.locator('button[type=button]').count()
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
print('buttons with errors:', bad)
