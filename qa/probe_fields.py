"""Field direction and control height, on every page (owner's photos, 2026-12-22: placeholders at the far left in the Arabic
UI, and a field and its button with different heights). Reads /tmp/wk_kt/sweep_run.json (make_sweep.py).

    python probe_fields.py [ar|en]

direction: an empty text field must start on the side of the page's language (e-mail, address, phone and code fields are
           left-to-right by nature and are right-aligned in Arabic by the stylesheet).
height:    controls standing side by side in one row (field, select, button) must be equally tall (2px tolerance)."""
import json, sys
from collections import defaultdict
from playwright.sync_api import sync_playwright

cfg = json.load(open('/tmp/wk_kt/sweep_run.json')); base = cfg['base']
lang = sys.argv[1] if len(sys.argv) > 1 else 'ar'
JS = r"""() => {
  const rtl = document.documentElement.dir === 'rtl', out = [];
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 4 && r.height > 4 && s.visibility !== 'hidden' && s.opacity !== '0'; };
  const name = e => (e.tagName.toLowerCase() + (e.name ? '[' + e.name + ']' : '') + ' "' + (e.placeholder || e.innerText || e.value || e.getAttribute('aria-label') || '').trim().slice(0, 30) + '"');
  for (const e of document.querySelectorAll('textarea, input:not([type]), input[type=text], input[type=search], input[type=password], input[type=email], input[type=url], input[type=tel], input[type=number]')) {
    if (!seen(e) || e.value) continue;
    if (e.lang && e.lang !== document.documentElement.lang) continue;          // a field for the company's other language
    const s = getComputedStyle(e);
    let side = s.textAlign === 'left' || s.textAlign === 'right' ? s.textAlign : ((s.textAlign === 'end') === (s.direction === 'rtl') ? 'left' : 'right');
    if (side !== (rtl ? 'right' : 'left')) out.push(['direction', name(e) + ' dir=' + e.getAttribute('dir') + ' starts ' + side]);
  }
  const controls = [...document.querySelectorAll('input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=color]):not([type=range]), select, button.btn, a.btn, .input-group-text')].filter(seen);
  const done = new Set();
  for (const a of controls) {
    if (!a.matches('input, select')) continue;
    const ra = a.getBoundingClientRect();
    for (const b of controls) {
      if (a === b) continue;
      const rb = b.getBoundingClientRect();
      const overlap = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      const gap = Math.max(rb.left - ra.right, ra.left - rb.right);
      if (overlap < Math.min(ra.height, rb.height) * .5 || gap > 24 || gap < -2) continue;
      if (Math.abs(ra.height - rb.height) <= 2) continue;
      const key = name(a) + '|' + name(b); if (done.has(key)) continue; done.add(key);
      out.push(['height', name(a) + ' ' + Math.round(ra.height) + 'px  beside  ' + name(b) + ' ' + Math.round(rb.height) + 'px']);
    }
  }
  return out;
}"""
found = defaultdict(set)
with sync_playwright() as p:
    b = p.chromium.launch()
    for width, height in ((1366, 768), (390, 844)):
        for role, pages in cfg['pages'].items():
            ctx = b.new_context(viewport={'width': width, 'height': height})
            cookies = dict(cfg['sessions'].get(role, {}), wakeel_lang=lang)
            ctx.add_cookies([{'name': k, 'value': v, 'url': base} for k, v in cookies.items()])
            pg = ctx.new_page()
            for name, url in pages:
                try:
                    pg.goto(base + url, wait_until='load', timeout=20000); pg.wait_for_timeout(250)
                    for kind, what in pg.evaluate(JS):
                        found[(kind, what)].add(f'{role}/{name}@{width}')
                except Exception:
                    pass        # downloads and binary files have no fields
            ctx.close()
    b.close()
for kind in ('direction', 'height'):
    items = sorted((w, s) for (k, w), s in found.items() if k == kind)
    print(f'== {kind}: {len(items)}')
    for what, where in items:
        print(f'  {what}   [{len(where)}] {sorted(where)[0]}')
sys.exit(1 if found else 0)
