/* Marid: the orange genie of the assistant.
   He lives in the top bar; once a minute (the first time 5 seconds after the page opens) he hops about his place, never
   further than a centimetre, and greets the person. Rules that keep him friendly:
   - he never takes clicks while flying (pointer-events: none), so nothing is ever covered or blocked;
   - he does not fly while someone types, while a dialog is open, while the tab is hidden, or for anyone who asked for less
     motion; a person can send him to sleep from his speech bubble (remembered in this browser);
   - the minute is kept across pages: moving between pages does not make him fly again. */
(() => {
  'use strict';
  const root = document.getElementById('marid');
  const bubble = document.getElementById('marid-bubble');
  const dataEl = document.getElementById('marid-data');
  if (!root || !bubble || !dataEl) return;

  const T = JSON.parse(dataEl.textContent);
  const OFF_KEY = 'wk-marid-off', LAST_KEY = 'wk-marid-last', GREETED_KEY = 'wk-marid-greeted';
  const FIRST_DELAY = 5000, EVERY = 60000, W = 64, H = 70, HOME_SCALE = 0.62;
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)');
  const line = bubble.querySelector('.marid-line');
  const toggle = bubble.querySelector('.marid-switch');
  const openBar = bubble.querySelector('.marid-bar');
  const slot = document.querySelector('[data-marid-home]');
  const store = {
    get: (area, key) => { try { return area.getItem(key); } catch (e) { return null; } },
    set: (area, key, value) => { try { area.setItem(key, value); } catch (e) { /* private mode */ } },
  };

  let off = store.get(localStorage, OFF_KEY) === '1';
  let busy = false, lastLine = -1, bubbleTimer = 0, anim = null;

  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const pose = (c, sx, sy, rot) => `translate(${c.x - W / 2}px, ${c.y - H / 2}px) rotate(${rot || 0}deg) scale(${sx}, ${sy === undefined ? sx : sy})`;

  /* where he settles: the slot in the command bar. With no room for him there, he stays out. */
  const homePoint = () => {
    if (!slot || !slot.offsetParent) return null;
    const r = slot.getBoundingClientRect();
    if (r.width < 30) return null;                              // squeezed out by the buttons
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 + 2 };
  };

  const setAsleep = () => root.classList.toggle('is-asleep', off);

  const rest = () => {
    const home = homePoint();
    setAsleep();
    if (!home) { root.dataset.state = 'hidden'; return; }
    root.style.transform = pose(home, HOME_SCALE);
    root.dataset.state = 'home';
  };

  /* ── the speech bubble ─────────────────────────────────────────────────────────────────────────────────── */
  const placeBubble = (point) => {
    const vw = window.innerWidth;
    bubble.style.left = '0px'; bubble.style.top = '0px';
    const b = bubble.getBoundingClientRect();
    bubble.style.left = clamp(point.x - b.width / 2, 8, vw - b.width - 8) + 'px';
    bubble.style.top = (point.y + 30) + 'px';
  };

  const say = (text, point, withSwitch, ms) => {
    window.clearTimeout(bubbleTimer);
    line.textContent = text;
    toggle.hidden = !withSwitch;
    openBar.hidden = !(withSwitch && window.innerWidth <= 700);      // on a phone there is no bar to click: he offers it
    toggle.textContent = off ? T.wake : T.stop;
    bubble.classList.remove('is-in');                          // measured at its real size, not mid-animation
    bubble.hidden = false;
    placeBubble(point);
    void bubble.offsetWidth; bubble.classList.add('is-in');
    if (ms) bubbleTimer = window.setTimeout(hideBubble, ms);
  };
  const hideBubble = () => { window.clearTimeout(bubbleTimer); bubble.hidden = true; };

  const nextLine = () => {
    let i;
    do { i = Math.floor(Math.random() * T.lines.length); } while (T.lines.length > 1 && i === lastLine);
    lastLine = i;
    return T.lines[i];
  };
  const greeting = () => (T.name ? T.greeting.replace('%(name)s', T.name) : nextLine());

  /* ── the flight ───────────────────────────────────────────────────────────────────────────────────────── */
  const spline = (p0, p1, p2, p3, t) => {
    const t2 = t * t, t3 = t2 * t;
    const f = (a, b, c, d) => 0.5 * ((2 * b) + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (-a + 3 * b - 3 * c + d) * t3);
    return { x: f(p0.x, p1.x, p2.x, p3.x), y: f(p0.y, p1.y, p2.y, p3.y) };
  };

  /* He stays by his field: the owner found the flight across the screen distracting (2026-12-22). A short hop, never more
     than about a centimetre from his place (a CSS centimetre is 38px). */
  const REACH = 26;

  const frames = (home) => {
    const N = 90, out = [];
    for (let i = 0; i < N; i++) {
      const u = i / (N - 1);
      const env = Math.sin(Math.PI * u);                          // leaves and returns softly
      const a = u * Math.PI * 4;                                  // two small circles
      const c = { x: home.x + Math.sin(a) * REACH * env, y: home.y - Math.sin(a / 2) * 8 * env };
      const size = HOME_SCALE + 0.1 * env;
      out.push({ transform: pose(c, size, size, Math.sin(a) * 10 * env), offset: u });
    }
    return out;
  };

  const finish = (home) => {
    if (anim) { anim.cancel(); anim = null; }
    root.classList.remove('is-flying');
    root.style.transform = pose(home, HOME_SCALE);
    root.dataset.state = 'home';
    root.classList.add('is-waving');
    window.setTimeout(() => root.classList.remove('is-waving'), 3000);
    const first = store.get(sessionStorage, GREETED_KEY) !== '1';
    store.set(sessionStorage, GREETED_KEY, '1');
    say(first ? greeting() : nextLine(), home, false, 5200);
    busy = false;
  };

  const fly = () => {
    if (busy) return;
    const home = homePoint();
    if (!home) return;                                            // no place in the bar: nothing to hop around
    busy = true;
    hideBubble();
    store.set(localStorage, LAST_KEY, String(Date.now()));
    root.dataset.state = 'fly';
    root.classList.add('is-flying');
    anim = root.animate(frames(home), { duration: 3200, easing: 'linear', fill: 'forwards' });
    anim.onfinish = () => finish(home);
    anim.oncancel = () => { busy = false; };
  };

  /* may he fly now? */
  const canFly = () => {
    if (off || reduce.matches || busy || document.hidden) return false;
    const a = document.activeElement;
    if (a && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable)) return false;
    return !document.querySelector('dialog[open], .modal.show');
  };

  let retries = 0;
  const attempt = () => {
    if (canFly()) { retries = 0; fly(); return; }
    if (off || reduce.matches) return;
    if (retries++ < 6) window.setTimeout(attempt, 8000);       // try again shortly, then give up until the next minute
    else retries = 0;
  };

  /* ── clicking him ─────────────────────────────────────────────────────────────────────────────────────── */
  root.addEventListener('click', () => {
    if (busy || root.dataset.state !== 'home') return;
    const home = homePoint();
    if (!home) return;
    if (!bubble.hidden) { hideBubble(); return; }
    say(off ? T.asleep : nextLine(), home, true, 9000);
    if (!off && !reduce.matches) { root.classList.add('is-waving'); window.setTimeout(() => root.classList.remove('is-waving'), 3000); }
  });
  openBar.addEventListener('click', () => {
    hideBubble();
    const trigger = document.querySelector('[data-marid-open]');
    if (trigger) trigger.click();
  });
  toggle.addEventListener('click', () => {
    off = !off;
    store.set(localStorage, OFF_KEY, off ? '1' : '0');
    hideBubble();
    rest();
    if (!off) window.setTimeout(attempt, 1200);
  });
  document.addEventListener('click', (ev) => {
    if (!bubble.hidden && !bubble.contains(ev.target) && !root.contains(ev.target)) hideBubble();
  });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') hideBubble(); });
  window.addEventListener('resize', () => { if (!busy) { rest(); hideBubble(); } });

  /* ── the minute ───────────────────────────────────────────────────────────────────────────────────────── */
  rest();
  if (root.dataset.state === 'hidden' && !slot) return;
  const last = Number(store.get(localStorage, LAST_KEY)) || 0;
  const wait = last ? clamp(EVERY - (Date.now() - last), FIRST_DELAY, EVERY) : FIRST_DELAY;
  window.setTimeout(() => { attempt(); window.setInterval(attempt, EVERY); }, wait);
})();
