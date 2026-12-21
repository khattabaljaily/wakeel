import json, sys
from playwright.sync_api import sync_playwright
cfg = json.load(open('/tmp/wk_kt/sweep_run.json')); base = cfg['base']
role, want = sys.argv[1], sys.argv[2:]
rows = []
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(viewport={'width': 1366, 'height': 768}, accept_downloads=True)
    ctx.add_cookies([{'name': k, 'value': v, 'url': base} for k, v in cfg['sessions'][role].items()])
    pg = ctx.new_page(); pg.on('dialog', lambda d: d.dismiss())
    for name, url in cfg['pages'][role]:
        if name not in want: continue
        pg.goto(base + url)
        btns = pg.locator('button[type=button]')
        for i in range(btns.count()):
            pg.close(); pg = ctx.new_page(); pg.on('dialog', lambda d: d.dismiss())     # a fresh page each time: a download can abort the next goto
            pg.goto(base + url); x = pg.locator('button[type=button]').nth(i)
            if not x.is_visible(): continue
            lab = (x.inner_text() or x.get_attribute('aria-label') or x.get_attribute('title') or '').strip()[:60]
            dis = x.is_disabled()
            try:
                x.click(timeout=2000); r = 'clicked'
            except Exception as e:
                r = 'FAIL ' + [l for l in str(e).splitlines() if 'intercepts' in l or 'disabled' in l or 'not stable' in l or 'outside' in l][-1:].__str__()[:160]
            print(name, i, lab, 'disabled' if dis else '', r)
            rows.append([role, name, ' '.join(lab.split()), ('ok (alone, probe_click.py)' if r == 'clicked' else ('disabled by design' if dis else r))])
    b.close()
import csv
csv.writer(open('/tmp/wk_kt/out/clicks.csv', 'a', newline='')).writerows(rows)   # added after click_all's own rows
