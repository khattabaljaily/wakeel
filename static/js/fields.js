/* A field with dir="auto" follows what is typed in it, but an EMPTY one is taken as left-to-right by the browser, so the
   hint of an Arabic screen sat at the far left. While it is empty it follows the page; once it has text, the text decides. */
(() => {
  'use strict';
  const page = () => document.documentElement.getAttribute('dir') || 'ltr';
  const sync = (field) => {
    const want = field.value ? 'auto' : page();
    if (field.getAttribute('dir') !== want) field.setAttribute('dir', want);
  };
  const SEL = 'input[dir="auto"], textarea[dir="auto"], [data-autodir]';
  const adopt = (root) => {
    const found = root.matches && root.matches(SEL) ? [root] : [];
    found.concat(Array.from(root.querySelectorAll ? root.querySelectorAll(SEL) : [])).forEach((f) => { f.setAttribute('data-autodir', ''); sync(f); });
  };
  const all = () => document.querySelectorAll('[data-autodir]').forEach(sync);
  adopt(document);
  ['input', 'change', 'focusin', 'focusout'].forEach((type) => document.addEventListener(type, (ev) => {
    if (ev.target.hasAttribute && ev.target.hasAttribute('data-autodir')) sync(ev.target);
  }));
  document.addEventListener('reset', () => window.setTimeout(all, 0));
  document.addEventListener('click', () => window.setTimeout(all, 0));       // buttons that fill or clear a field
  new MutationObserver((list) => list.forEach((m) => m.addedNodes.forEach((n) => { if (n.nodeType === 1) adopt(n); })))
    .observe(document.documentElement, { childList: true, subtree: true });
})();
