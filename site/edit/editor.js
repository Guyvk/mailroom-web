// The site editor, running on top of a page. Click text to type, click a picture to
// replace it, hover a list item to move, copy or remove it, then Save.
(() => {
  const S = window.SITE_EDITOR;
  const changed = { texts: new Set(), lists: new Set(), links: {}, images: {}, embeds: {} };
  let version = S.version;

  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'on') for (const [ev, fn] of Object.entries(v)) n.addEventListener(ev, fn);
      else if (k === 'text') n.textContent = v;
      else n.setAttribute(k, v);
    }
    kids.forEach(k => n.append(k));
    return n;
  };
  const isDirty = () => changed.texts.size || changed.lists.size ||
    Object.keys(changed.links).length || Object.keys(changed.images).length || Object.keys(changed.embeds).length;

  document.body.classList.add('ed-on');

  // --- Top bar ---
  const status = el('span', { class: 'ed-status', text: 'Click any text to change it.' });
  const saveBtn = el('button', { class: 'ed-save', text: 'Save', disabled: '', on: { click: save } });
  const pageSelect = el('select', { 'aria-label': 'Page', on: { change: e => go('page.php?p=' + e.target.value) } });
  for (const [key, label] of Object.entries(S.pages)) {
    const o = el('option', { value: key, text: label });
    if (key === S.page) o.selected = true;
    pageSelect.append(o);
  }
  const bar = el('div', { class: 'ed-bar', role: 'toolbar' },
    el('a', { href: 'edit/', class: 'ed-home-link', text: '← Editor' }),
    pageSelect, status,
    el('a', { href: S.live, target: '_blank', rel: 'noopener', class: 'ed-view', text: 'View live' }),
    saveBtn);
  document.body.prepend(bar);

  function go(url) {
    if (isDirty() && !confirmLeave()) { pageSelect.value = S.page; return; }
    location.href = 'edit/' + url;
  }
  let leaving = false;
  function confirmLeave() {
    // An in-page question, so the browser never shows a blocking dialog.
    if (leaving) return true;
    say('You have unsaved changes. Save first, or click again to leave without saving.', 'warn');
    leaving = true;
    setTimeout(() => { leaving = false; }, 4000);
    return false;
  }
  window.addEventListener('beforeunload', e => { if (isDirty()) { e.preventDefault(); e.returnValue = ''; } });

  function say(text, kind = '') {
    status.textContent = text;
    status.className = 'ed-status' + (kind ? ' ed-s-' + kind : '');
  }
  function markDirty() {
    saveBtn.disabled = false;
    say('Unsaved changes', 'warn');
  }

  // --- Text you can type in ---
  const textParts = [...document.querySelectorAll('[data-e]')].filter(n => !['IMG', 'IFRAME'].includes(n.tagName));
  textParts.forEach(n => {
    n.contentEditable = 'true';
    n.spellcheck = true;
    n.addEventListener('input', () => { changed.texts.add(n.dataset.e); markDirty(); });
  });

  const lists = [...document.querySelectorAll('[data-list]')];
  const INLINE = new Set(['A', 'EM', 'STRONG', 'B', 'I', 'BR', 'SPAN', 'SMALL', 'S']);
  function makeListEditable(list) {
    // Every piece of text inside an item becomes typeable; the item's layout stays fixed.
    const isLeaf = n => [...n.childNodes].every(c => c.nodeType === 3 || INLINE.has(c.nodeName));
    list.querySelectorAll('*').forEach(n => {
      if (!isLeaf(n) || !n.textContent.trim()) return;
      // Inline text is typed in through its block, unless it stands on its own
      // (a number above a heading, a chip in a row).
      if (INLINE.has(n.tagName) && n.parentNode !== list && isLeaf(n.parentNode)) return;
      n.contentEditable = 'true';
    });
  }
  lists.forEach(list => {
    makeListEditable(list);
    list.addEventListener('input', () => { changed.lists.add(list.dataset.list); markDirty(); });
  });

  // FAQ questions are <summary> elements: keep every answer open and stop clicks and the
  // space bar from folding them while typing.
  document.querySelectorAll('details').forEach(d => { d.open = true; });
  document.querySelectorAll('summary').forEach(sm => {
    sm.addEventListener('click', e => e.preventDefault());
    sm.addEventListener('keyup', e => { if (e.key === ' ') e.preventDefault(); });
    sm.addEventListener('keydown', e => {
      if (e.key === ' ') { e.preventDefault(); document.execCommand('insertText', false, ' '); }
    });
  });

  // Paste plain text only, so no outside styling comes along.
  document.addEventListener('paste', e => {
    if (!e.target.closest || !e.target.closest('[contenteditable="true"]')) return;
    e.preventDefault();
    const text = (e.clipboardData || window.clipboardData).getData('text/plain');
    document.execCommand('insertText', false, text);
  });
  // Enter in a heading or a single line adds a line break, not a new block.
  document.addEventListener('keydown', e => {
    const n = e.target.closest && e.target.closest('[contenteditable="true"]');
    if (!n || e.key !== 'Enter') return;
    e.preventDefault();
    document.execCommand('insertLineBreak');
  });
  // Links and buttons on the page do nothing while editing.
  document.addEventListener('click', e => {
    const a = e.target.closest('a');
    if (a && !a.closest('.ed-bar, .ed-pop, .ed-tools')) e.preventDefault();
  }, true);

  // --- Formatting buttons above selected text ---
  const fmt = el('div', { class: 'ed-tools ed-fmt', hidden: '' });
  const fmtBtn = (label, title, fn) => fmt.append(el('button', { type: 'button', title, text: label, on: { mousedown: e => { e.preventDefault(); fn(); } } }));
  fmtBtn('B', 'Bold', () => exec('bold'));
  fmtBtn('I', 'Italic', () => exec('italic'));
  fmtBtn('Link', 'Make a link', () => linkFromSelection());
  fmtBtn('Clear', 'Remove formatting', () => exec('removeFormat'));
  document.body.append(fmt);

  function exec(cmd) { document.execCommand(cmd); noteChangeAtSelection(); }
  function noteChangeAtSelection() {
    const sel = getSelection();
    if (!sel.rangeCount) return;
    let n = sel.getRangeAt(0).commonAncestorContainer;
    if (n.nodeType === 3) n = n.parentNode;
    const part = n.closest('[data-e]');
    const list = n.closest('[data-list]');
    if (list) changed.lists.add(list.dataset.list);
    else if (part) changed.texts.add(part.dataset.e);
    markDirty();
  }
  document.addEventListener('selectionchange', () => {
    const sel = getSelection();
    if (!sel.rangeCount || sel.isCollapsed) { fmt.hidden = true; return; }
    let n = sel.anchorNode;
    if (n && n.nodeType === 3) n = n.parentNode;
    if (!n || !n.closest('[contenteditable="true"]')) { fmt.hidden = true; return; }
    const rect = sel.getRangeAt(0).getBoundingClientRect();
    fmt.hidden = false;
    fmt.style.top = (window.scrollY + rect.top - fmt.offsetHeight - 8) + 'px';
    fmt.style.left = Math.max(8, window.scrollX + rect.left) + 'px';
  });

  // --- Small panel for links, pictures and players ---
  const pop = el('div', { class: 'ed-pop', hidden: '' });
  document.body.append(pop);
  function openPop(anchor, title, fields, onApply) {
    pop.innerHTML = '';
    pop.append(el('strong', { text: title }));
    const inputs = fields.map(f => {
      const i = el('input', { type: 'text', value: f.value || '', placeholder: f.placeholder || '' });
      pop.append(el('label', {}, f.label, i));
      return i;
    });
    const row = el('div', { class: 'ed-pop-row' });
    row.append(el('button', { type: 'button', text: 'Apply', on: { click: () => { onApply(inputs.map(i => i.value)); pop.hidden = true; } } }));
    row.append(el('button', { type: 'button', class: 'ed-link', text: 'Cancel', on: { click: () => { pop.hidden = true; } } }));
    pop.append(row);
    const r = anchor.getBoundingClientRect();
    pop.hidden = false;
    pop.style.top = (window.scrollY + r.bottom + 8) + 'px';
    pop.style.left = Math.min(window.scrollX + r.left, window.scrollX + document.documentElement.clientWidth - pop.offsetWidth - 8) + 'px';
    inputs[0].focus();
    inputs.forEach(i => i.addEventListener('keydown', e => { if (e.key === 'Enter') row.firstChild.click(); if (e.key === 'Escape') pop.hidden = true; }));
  }
  document.addEventListener('mousedown', e => {
    if (!pop.hidden && !e.target.closest('.ed-pop')) pop.hidden = true;
  });

  // Click a link while editing: change where it goes.
  document.addEventListener('click', e => {
    const a = e.target.closest('a');
    if (!a || a.closest('.ed-bar, .ed-pop, .ed-tools')) return;
    if (!a.closest('[contenteditable="true"]') && !a.matches('[data-e]')) return;
    openPop(a, 'Link', [{ label: 'Goes to', value: a.getAttribute('href') || '', placeholder: 'https://… or mailto:…' }], ([href]) => {
      href = href.trim();
      if (!href) {
        if (a.matches('[data-e]')) return;
        a.replaceWith(...a.childNodes); // an empty address removes the link, keeps the words
      } else {
        a.setAttribute('href', href);
      }
      if (a.matches('[data-e]')) changed.links[a.dataset.e] = href;
      const list = a.closest('[data-list]');
      const part = a.closest('[data-e]');
      if (list) changed.lists.add(list.dataset.list);
      else if (part && part !== a) changed.texts.add(part.dataset.e);
      markDirty();
    });
  });
  function linkFromSelection() {
    const sel = getSelection();
    if (!sel.rangeCount || sel.isCollapsed) return;
    const range = sel.getRangeAt(0).cloneRange();
    const anchor = sel.anchorNode.parentNode;
    openPop(anchor, 'New link', [{ label: 'Goes to', placeholder: 'https://… or mailto:…' }], ([href]) => {
      if (!href.trim()) return;
      sel.removeAllRanges();
      sel.addRange(range);
      document.execCommand('createLink', false, href.trim());
      noteChangeAtSelection();
    });
  }

  // --- Pictures ---
  const picker = el('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp,image/gif', hidden: '' });
  document.body.append(picker);
  let pickingFor = null;
  picker.addEventListener('change', async () => {
    const file = picker.files[0];
    const img = pickingFor;
    picker.value = '';
    if (!file || !img) return;
    say('Uploading picture…');
    const body = new FormData();
    body.append('image', file);
    const res = await call('upload', body);
    if (!res) return;
    img.src = res.src;
    img.removeAttribute('srcset');
    changed.images[img.dataset.e] = { ...(changed.images[img.dataset.e] || {}), src: res.src };
    markDirty();
    if (res.trimmed) say('Unsaved changes (the white frame around the photo was cut off)', 'warn');
  });

  document.querySelectorAll('img[data-e]').forEach(img => addOverlay(img, [
    ['Replace photo', () => { pickingFor = img; picker.click(); }],
    ['Description', b => openPop(b, 'Description for screen readers and search engines',
      [{ label: 'What is in the photo', value: img.alt }], ([alt]) => {
        img.alt = alt;
        changed.images[img.dataset.e] = { ...(changed.images[img.dataset.e] || {}), alt };
        markDirty();
      })],
  ]));

  // --- SoundCloud players ---
  document.querySelectorAll('iframe[data-e]').forEach(frame => addOverlay(frame, [
    ['Change track', b => {
      const now = decodeURIComponent((frame.src.match(/[?&]url=([^&]+)/) || [])[1] || '');
      openPop(b, 'SoundCloud track or playlist', [{ label: 'Link from SoundCloud', value: now, placeholder: 'https://soundcloud.com/…' }], ([url]) => {
        url = url.trim().replace(/\?.*$/, '');
        if (!/^https:\/\/(www\.|on\.|m\.)?soundcloud\.com\//.test(url)) { say('That is not a SoundCloud link.', 'bad'); return; }
        frame.src = 'https://w.soundcloud.com/player/?url=' + encodeURIComponent(url) + '&color=%237cf68c&show_comments=false&show_reposts=false';
        changed.embeds[frame.dataset.e] = url;
        markDirty();
      });
    }],
  ]));

  function addOverlay(target, actions) {
    const tools = el('div', { class: 'ed-tools ed-media' });
    actions.forEach(([label, fn]) => tools.append(el('button', { type: 'button', text: label, on: { click: e => { e.preventDefault(); fn(e.currentTarget); } } })));
    document.body.append(tools);
    const place = () => {
      const r = target.getBoundingClientRect();
      tools.style.top = (window.scrollY + r.top + 10) + 'px';
      tools.style.left = (window.scrollX + r.left + 10) + 'px';
    };
    place();
    window.addEventListener('scroll', place, { passive: true });
    window.addEventListener('resize', place);
    new ResizeObserver(place).observe(target);
    target.addEventListener('load', place);
  }

  // --- List items: move, copy, remove ---
  const itemTools = el('div', { class: 'ed-tools ed-item', hidden: '' });
  let current = null;
  const itemBtn = (label, title, fn) => itemTools.append(el('button', { type: 'button', title, text: label, on: { mousedown: e => e.preventDefault(), click: () => { if (current) { fn(current); listChanged(current.parentNode); placeItemTools(); } } } }));
  itemBtn('↑', 'Move up', n => n.previousElementSibling && n.parentNode.insertBefore(n, n.previousElementSibling));
  itemBtn('↓', 'Move down', n => n.nextElementSibling && n.parentNode.insertBefore(n.nextElementSibling, n));
  itemBtn('Copy', 'Add a copy below, to fill in', n => {
    const copy = n.cloneNode(true);
    n.after(copy);
    current = copy;
  });
  itemBtn('Remove', 'Remove this item', n => {
    const list = n.parentNode;
    if (list.children.length <= 1) { say('A list needs at least one item.', 'bad'); return; }
    n.remove();
    current = null;
    itemTools.hidden = true;
    listChanged(list);
  });
  document.body.append(itemTools);
  function listChanged(list) { changed.lists.add(list.dataset.list); markDirty(); }
  function placeItemTools() {
    if (!current || !current.isConnected) { itemTools.hidden = true; return; }
    const r = current.getBoundingClientRect();
    itemTools.hidden = false;
    itemTools.style.top = (window.scrollY + r.top - itemTools.offsetHeight - 4) + 'px';
    itemTools.style.left = (window.scrollX + r.right - itemTools.offsetWidth) + 'px';
  }
  document.addEventListener('mouseover', e => {
    if (e.target.closest('.ed-item')) return;
    const item = e.target.closest('[data-list] > *');
    if (item && item !== current) { current = item; placeItemTools(); }
  });
  window.addEventListener('scroll', placeItemTools, { passive: true });

  // --- Saving ---
  async function call(action, body, json) {
    try {
      const res = await fetch('edit/' + S.api + '?action=' + action, {
        method: 'POST', body, credentials: 'same-origin',
        headers: Object.assign({ 'X-CSRF': S.csrf }, json ? { 'Content-Type': 'application/json' } : {}),
      });
      const data = await res.json().catch(() => ({ error: 'The server sent an unexpected answer (' + res.status + ').' }));
      if (!res.ok || data.error) { say(data.error || 'Something went wrong.', 'bad'); return null; }
      return data;
    } catch (err) {
      say('No connection to the server. Your changes are still here; try Save again.', 'bad');
      return null;
    }
  }

  function cleanCopy(node) {
    const c = node.cloneNode(true);
    c.querySelectorAll('[contenteditable]').forEach(n => n.removeAttribute('contenteditable'));
    c.removeAttribute && c.removeAttribute('contenteditable');
    return c.innerHTML;
  }

  async function save() {
    if (!isDirty()) return;
    saveBtn.disabled = true;
    say('Saving…');
    const payload = { page: S.page, version, texts: {}, lists: {}, links: changed.links, images: changed.images, embeds: changed.embeds };
    changed.texts.forEach(id => { const n = document.querySelector(`[data-e="${id}"]`); if (n) payload.texts[id] = cleanCopy(n); });
    changed.lists.forEach(id => { const n = document.querySelector(`[data-list="${id}"]`); if (n) payload.lists[id] = cleanCopy(n); });
    const res = await call('save', JSON.stringify(payload), true);
    if (!res) { saveBtn.disabled = false; return; }
    version = res.version;
    changed.texts.clear(); changed.lists.clear();
    changed.links = {}; changed.images = {}; changed.embeds = {};
    say('Saved. It is live now.', 'good');
  }
  document.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
  });
})();
