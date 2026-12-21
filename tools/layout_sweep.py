"""Layout sweep (LESSONS L70, L71): open every page of the side menu (plus any paths given) at five widths and report a page
title or a card head squeezed onto too many lines, a button whose words wrap, and a page wider than the screen.

    WAKEEL_SESSION=<session key of a signed-in member> python tools/layout_sweep.py ar [/extra/path/ ...]

Run the local server first (manage.py runserver 127.0.0.1:8765). Nothing reported = nothing found. Long sentences on
suggestion buttons (Marid's ideas) are expected to wrap."""
import json
import os
import sys

from playwright.sync_api import sync_playwright

B = os.environ.get('WAKEEL_URL', 'http://127.0.0.1:8765')
key = os.environ['WAKEEL_SESSION']
WIDTHS = [1440, 1280, 1100, 900, 390]
CHECK = """() => {
  const out = [];
  const lines = el => { const cs = getComputedStyle(el); const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4;
                        return Math.round(el.getBoundingClientRect().height / lh); };
  const visible = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'; };
  const h1 = document.querySelector('.wk-topbar h1');
  if (h1 && visible(h1)) { const n = lines(h1), words = h1.innerText.trim().split(/\\s+/).length;
    if (n > 1 && n >= Math.min(words, 3)) out.push(['title', n, h1.innerText.trim().slice(0, 60)]); }
  document.querySelectorAll('.wk-card-head h2, .wk-card-head h3').forEach(h => { if (!visible(h)) return;
    const n = lines(h), words = h.innerText.trim().split(/\\s+/).length; if (n > 2 || (n > 1 && words <= 3)) out.push(['card-head', n, h.innerText.trim().slice(0, 50)]); });
  document.querySelectorAll('.btn, .badge').forEach(b => { if (!visible(b) || b.closest('.dropdown-menu,.modal,.offcanvas:not(.show)')) return;
    const words = b.innerText.trim().split(/\\s+/).length; if (words < 2) return;
    const cs = getComputedStyle(b); const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.5;
    const pad = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + parseFloat(cs.borderTopWidth) * 2;
    if ((b.getBoundingClientRect().height - pad) > lh * 1.6) out.push(['wrapped-button', 0, b.innerText.trim().slice(0, 40)]); });
  if (document.documentElement.scrollWidth > window.innerWidth + 2) out.push(['page-overflows', document.documentElement.scrollWidth, '']);
  return out;
}"""
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={'width': 1280, 'height': 900})
    ctx.add_cookies([{'name': 'wakeel_sessionid', 'value': key, 'url': B}, {'name': 'django_language', 'value': sys.argv[1] if len(sys.argv) > 1 else 'ar', 'url': B}])
    pg = ctx.new_page(); pg.goto(B + '/app/')
    urls = sorted({h for h in pg.eval_on_selector_all('.wk-sidebar a[href^="/"]', 'els => els.map(e => e.getAttribute("href"))')
                   if not h.startswith('/accounts/logout')} | {'/app/', '/app/search/?q=a'} | set(sys.argv[2:]))
    report = []
    for url in urls:
        for w in WIDTHS:
            pg.set_viewport_size({'width': w, 'height': 900})
            try:
                pg.goto(B + url, wait_until='networkidle', timeout=20000); pg.wait_for_timeout(250)
            except Exception as e:
                report.append((url, w, [['load-error', 0, str(e)[:60]]])); continue
            found = pg.evaluate(CHECK)
            if found: report.append((url, w, found))
    b.close()
print(len(urls), 'pages')
for url, w, found in report:
    print(url, w, json.dumps(found, ensure_ascii=False))
