"""Small phones (320 / 360 px), every page in /tmp/wk_kt/sweep_run.json, in English and Arabic.

Fails on (R2-4) a page title wider than its box, (R2-5) a stat value (.wk-stat__value) broken over two lines or wider
than its card, (R2-2) a table cell whose content runs past the table's scroll box, and (KT-15) any control, heading
or card that runs past the left or right edge of the screen. Run after make_sweep.py:
    PYTHONPATH=/tmp/wk_kt/pylib ../.env/bin/python probe_narrow.py
"""
import json, sys
from playwright.sync_api import sync_playwright

cfg = json.load(open('/tmp/wk_kt/sweep_run.json')); base = cfg['base']
JS = r"""() => {
  const bad = [];
  const h1 = document.querySelector('.wk-topbar h1');
  if (h1 && h1.scrollWidth > h1.clientWidth + 1) bad.push('h1 overflows: ' + h1.textContent.trim().slice(0, 40));
  if (h1) {   // the title must not sit under the top bar's tools (Marid, language, bell)
    const r = h1.getBoundingClientRect();
    for (const t of document.querySelectorAll('.wk-topbar .genie, .wk-topbar .wk-langtog, .wk-topbar .wk-bell')) {
      const q = t.getBoundingClientRect();
      if (q.width && r.width && !(q.right <= r.left + 1 || q.left >= r.right - 1 || q.bottom <= r.top + 1 || q.top >= r.bottom - 1))
        bad.push('h1 under ' + t.className.split(' ')[0]);
    }
  }
  for (const v of document.querySelectorAll('.wk-stat__value')) {
    if (!v.offsetParent) continue;
    const line = parseFloat(getComputedStyle(v).lineHeight) || 20;
    if (v.getBoundingClientRect().height > line * 1.5) bad.push('stat value wraps: ' + v.textContent.trim());
    const card = v.closest('.wk-stat');
    if (card && v.getBoundingClientRect().right > card.getBoundingClientRect().right + 1 && getComputedStyle(document.documentElement).direction === 'ltr')
      bad.push('stat value past card: ' + v.textContent.trim());
    if (card && v.getBoundingClientRect().left < card.getBoundingClientRect().left - 1) bad.push('stat value past card: ' + v.textContent.trim());
  }
  for (const c of document.querySelectorAll('.table-responsive td code')) {
    const box = c.closest('td').getBoundingClientRect(), r = c.getBoundingClientRect();
    if (r.width > box.width + 1) bad.push('cell code wider than its cell: ' + c.textContent.trim());
  }
  if (document.documentElement.scrollWidth > innerWidth + 1) bad.push('page scrolls sideways ' + document.documentElement.scrollWidth);
  // Past either edge (an overflow to the left is not in scrollWidth): every visible control, heading and card, except the
  // off-screen sidebar and what sits inside a box that scrolls or clips sideways on purpose.
  const clipped = el => {      // inside a box that scrolls or clips sideways on purpose (a tab strip, a wide table)
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement)
      if (getComputedStyle(p).overflowX !== 'visible') return true;
    return false;
  };
  for (const el of document.querySelectorAll('.btn, a, input, select, textarea, h1, h2, h3, .wk-card')) {
    if (!el.offsetParent || el.closest('.wk-sidebar, .offcanvas, .offcanvas-lg, .dropdown-menu, .modal, [hidden]') || clipped(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width && (r.left < -1 || r.right > innerWidth + 1))
      bad.push('past the edge: ' + (el.textContent || el.tagName).trim().replace(/\s+/g, ' ').slice(0, 40));
  }
  return bad;
}"""
fails = n = 0
with sync_playwright() as p:
    b = p.chromium.launch()
    for width in (320, 360):
        for lang in ('en', 'ar'):
            for role, pages in cfg['pages'].items():
                ctx = b.new_context(viewport={'width': width, 'height': 740}, is_mobile=True, has_touch=True)
                ctx.add_cookies([{'name': 'wakeel_lang', 'value': lang, 'url': base}] +
                                [{'name': k, 'value': v, 'url': base} for k, v in cfg['sessions'][role].items()])
                pg = ctx.new_page(); pg.on('dialog', lambda d: d.dismiss())
                for name, url in pages:
                    try:
                        pg.goto(base + url, wait_until='load'); pg.wait_for_timeout(250)
                        bad = pg.evaluate(JS)
                    except Exception as e:     # a download link, not a page
                        if 'Download is starting' in str(e): continue
                        bad = ['error ' + str(e).splitlines()[0][:100]]
                        pg.close(); pg = ctx.new_page(); pg.on('dialog', lambda d: d.dismiss())
                    n += 1
                    for x in bad:
                        fails += 1; print('FAIL', width, lang, role, name, url, '|', x)
                ctx.close()
    b.close()
print(f'{n} page loads, {fails} problems'); sys.exit(1 if fails else 0)
