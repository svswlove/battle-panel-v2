// v2 页面标注（元素级）· DOM 选取 / 稳定 selector / 高亮 / 悬浮入口按钮
const OWN_ATTR = 'data-un';
const PATH_DEPTH = 6;
const SHELL_UI = '[data-un], .rail, .drawer, .scrim, .s-panel, .ctx-menu, .toast, .ai-ask-drawer';
const FAB_POS_KEY = 'v2_note_fab_pos_v1';
const OVERLAY_RATIO = 0.25;
const INK_TTL = 800;
const STYLE_ID = 'v2-note-craft-css';
const inkCache = new WeakMap();

const CRAFT_CSS = `
@keyframes unPopIn{from{opacity:.65;transform:translateY(4px) scale(.985)}to{opacity:1;transform:none}}
.un-tip,.un-hud,.un-box,button.un-fab{backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);box-shadow:var(--shadow-pop),var(--card-hairline)}
.un-hi{border:1.5px solid color-mix(in srgb,var(--accent) 88%,transparent);border-radius:var(--radius-sm);background:color-mix(in srgb,var(--accent-bg) 72%,transparent);box-shadow:0 0 0 1px color-mix(in srgb,var(--accent) 18%,transparent);transition:opacity var(--fx-fast) var(--ease-out)}
.un-tip{padding:3px 8px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card2) 86%,transparent);border:1px solid color-mix(in srgb,var(--line) 85%,transparent);color:var(--fg-strong);font-size:0.68rem}
.un-hud{padding:6px 12px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 84%,transparent);border:1px solid color-mix(in srgb,var(--accent) 46%,var(--line));color:var(--fg);font-size:0.72rem;animation:unPopIn var(--fx-base) var(--ease-out)}
.un-box{width:21rem;max-width:calc(100vw - 16px);padding:10px 11px;background:color-mix(in srgb,var(--card) 90%,transparent);border:1px solid color-mix(in srgb,var(--line) 85%,transparent);border-radius:var(--radius-md);color:var(--fg);animation:unPopIn var(--fx-base) var(--ease-out)}
.un-box .un-edit{display:inline-flex;align-items:center;gap:4px;padding:1px 7px;margin-bottom:6px;border-radius:var(--radius-pill);background:var(--accent-bg);color:var(--accent-ink);font-size:0.68rem;font-weight:600}
.un-box .un-sel{padding:4px 7px;margin-bottom:7px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card2) 72%,var(--bg));border:1px solid var(--line-soft);color:var(--dim);font-size:0.68rem;line-height:1.45;max-height:3.1em}
.un-box .un-nav{gap:6px;margin-bottom:7px}
.un-box textarea{height:4.4rem;min-height:3.4rem;padding:7px 9px;background:color-mix(in srgb,var(--bg) 52%,var(--card2));border:1px solid var(--line);border-radius:var(--radius-sm);color:var(--fg);font-size:0.78rem;line-height:1.5;transition:border-color var(--fx-base) var(--ease-out),box-shadow var(--fx-base) var(--ease-out),background var(--fx-base) var(--ease-out)}
.un-box textarea:focus{border-color:var(--accent);background:color-mix(in srgb,var(--bg) 72%,var(--card));box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 18%,transparent)}
.un-box textarea::placeholder{color:var(--dim);opacity:.78}
.un-box .un-act{gap:6px;margin-top:8px}
.un-box button{height:25px;padding:0 10px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card2) 82%,transparent);border:1px solid var(--line);color:var(--fg);font-size:0.72rem;transition:background var(--fx-fast) var(--ease-out),border-color var(--fx-fast) var(--ease-out),color var(--fx-fast) var(--ease-out),transform var(--fx-fast) var(--ease-out)}
.un-box button:hover:not(:disabled){background:var(--card2);border-color:color-mix(in srgb,var(--accent) 44%,var(--line));color:var(--fg-strong)}
.un-box button:active:not(:disabled){transform:scale(.97)}
.un-box button.un-pri{background:var(--accent-solid);border-color:var(--accent-solid);color:var(--accent-on);font-weight:600}
.un-box button.un-pri:hover:not(:disabled){background:var(--accent);border-color:var(--accent);color:var(--accent-on);box-shadow:0 2px 8px color-mix(in srgb,var(--accent) 28%,transparent)}
.un-box .un-err{margin-top:6px;padding:4px 7px;border-radius:var(--radius-sm);background:var(--danger-bg);border:1px solid color-mix(in srgb,var(--danger) 42%,transparent);color:var(--danger-ink);font-size:0.7rem;line-height:1.45}
.un-pin{background:color-mix(in srgb,var(--accent-solid) 92%,transparent);border:1px solid color-mix(in srgb,var(--card) 75%,transparent);box-shadow:var(--shadow-card),var(--card-hairline);font-family:var(--font-num);font-weight:700;font-size:0.62rem;transition:transform var(--fx-fast) var(--ease-out),background var(--fx-fast) var(--ease-out),box-shadow var(--fx-fast) var(--ease-out)}
.un-pin:hover{transform:scale(1.14);background:var(--accent);box-shadow:var(--shadow-pop),0 0 0 3px var(--accent-bg)}
button.un-fab{right:10px;bottom:8px;height:24px;gap:4px;padding:0 8px;background:color-mix(in srgb,var(--card) 72%,transparent);color:var(--dim);border:1px solid color-mix(in srgb,var(--line) 72%,transparent);border-radius:var(--radius-pill);box-shadow:var(--shadow-card),var(--card-hairline);font-size:0.68rem;font-weight:500;letter-spacing:.01em;opacity:.52;transition:opacity var(--fx-base) var(--ease-out),background var(--fx-base) var(--ease-out),border-color var(--fx-base) var(--ease-out),color var(--fx-base) var(--ease-out),box-shadow var(--fx-base) var(--ease-out),transform var(--fx-fast) var(--ease-out)}
button.un-fab svg{width:12px;height:12px;flex:0 0 auto;opacity:.88}
button.un-fab:has(.un-fab-n:not([hidden])){opacity:.84}
button.un-fab:hover,button.un-fab:focus-visible{opacity:1;background:color-mix(in srgb,var(--card) 92%,var(--card2));border-color:color-mix(in srgb,var(--accent) 48%,var(--line));color:var(--fg-strong);box-shadow:var(--shadow-pop),var(--card-hairline);transform:translateY(-1px);outline:none}
button.un-fab.is-drag{cursor:grabbing;opacity:1;transform:scale(1.02);transition:none !important;background:color-mix(in srgb,var(--card) 94%,var(--card2));border-color:var(--accent);color:var(--fg-strong)}
button.un-fab.is-on{opacity:1;background:color-mix(in srgb,var(--accent-bg) 82%,var(--card));border-color:var(--accent);color:var(--accent-ink);font-weight:600;box-shadow:var(--shadow-pop),var(--card-hairline),0 0 0 1px color-mix(in srgb,var(--accent) 34%,transparent)}
button.un-fab.is-on:hover{background:color-mix(in srgb,var(--accent-bg) 94%,var(--card2));color:var(--fg-strong)}
.un-fab-n{top:-4px;right:-4px;min-width:13px;height:13px;padding:0 3px;font-size:0.56rem;line-height:13px;box-shadow:0 0 0 1.5px var(--bg)}
body:has(.drawer.on) button.un-fab,body:has(.np-drawer.on) button.un-fab{opacity:0;pointer-events:none}
html[data-userfx="off"] .un-hi,html[data-userfx="off"] .un-hud,html[data-userfx="off"] .un-box,html[data-userfx="off"] .un-box textarea,html[data-userfx="off"] .un-box button,html[data-userfx="off"] .un-pin,html[data-userfx="off"] button.un-fab{animation:none !important;transition:none !important}
@media (prefers-reduced-motion:reduce){.un-hi,.un-hud,.un-box,.un-box textarea,.un-box button,.un-pin,button.un-fab{animation:none !important;transition:none !important}}
`;

function ensureNoteStyle() {
  const host = typeof document !== 'undefined' && (document.head || document.documentElement);
  if (!host || document.getElementById(STYLE_ID)) return;
  const style = Object.assign(document.createElement('style'), { id: STYLE_ID, textContent: CRAFT_CSS });
  style.setAttribute(OWN_ATTR, '1');
  host.appendChild(style);
}

const mk = (tag, cls) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.setAttribute(OWN_ATTR, '1');
  return node;
};
const isOwn = (n) => !!n?.closest?.(`[${OWN_ATTR}]`);
const isShellUi = (n) => !!n?.closest?.(SHELL_UI);
const cssEsc = (s) => String(s || '').replace(/[^a-zA-Z0-9_-]/g, (c) => '\\' + c);
const qsaCount = (sel) => { try { return document.querySelectorAll(sel).length; } catch { return -1; } };
const stripNth = (sel) => String(sel || '').replace(/:nth-child\(\d+\)/g, '');
const childIdx = (n) => (n.parentElement ? Array.prototype.indexOf.call(n.parentElement.children, n) + 1 : 0);
const styleOf = (n) => String(n.getAttribute ? (n.getAttribute('class') || '') : (n.className || '')).split(/\s+/).filter(Boolean).slice(0, 2).join('.');
const describe = (n) => (!n ? '' : n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + (styleOf(n) ? '.' + styleOf(n) : ''));

function path(node) {
  const parts = [];
  for (let n = node; n?.nodeType === 1 && parts.length < PATH_DEPTH; n = n.parentElement) {
    let s = n.tagName.toLowerCase();
    if (n.id) { parts.unshift(s + '#' + n.id); break; }
    const cls = styleOf(n);
    parts.unshift(`${s}${cls ? '.' + cls : ''}:nth-child(${childIdx(n) || 1})`);
  }
  return parts.join(' > ');
}

function segOf(n) {
  const cls = styleOf(n), idx = childIdx(n);
  return n.tagName.toLowerCase() + (cls ? '.' + cls.split('.').map(cssEsc).join('.') : '') + (idx ? `:nth-child(${idx})` : '');
}

function uniqueSel(el) {
  if (!el || el.nodeType !== 1) return '';
  if (el.id && qsaCount('#' + cssEsc(el.id)) === 1) return '#' + cssEsc(el.id);
  const chain = [];
  for (let n = el, d = 0; n?.nodeType === 1 && d < PATH_DEPTH; d++, n = n.parentElement) {
    chain.unshift(segOf(n));
    const sel = chain.join(' > ');
    if (qsaCount(sel) === 1) return sel;
    if (n.id) {
      const anchored = ['#' + cssEsc(n.id), ...chain.slice(1)].join(' > ');
      if (qsaCount(anchored) === 1) return anchored;
      break;
    }
  }
  return path(el);
}

function anchorCandidates(sel) {
  const out = [], s = String(sel || '').trim();
  if (!s) return out;
  const push = (x) => { const v = String(x || '').trim(); if (v && !out.includes(v)) out.push(v); };
  push(s); push(stripNth(s));
  const parts = s.split('>').map((p) => p.trim()).filter(Boolean);
  for (let i = 1; i < parts.length; i++) { const tail = parts.slice(i).join(' > '); push(tail); push(stripNth(tail)); }
  return out;
}

function resolveTarget(note) {
  if (!note) return null;
  for (const cand of anchorCandidates(note.selector)) {
    try { const hit = document.querySelectorAll(cand); if (hit?.length === 1 && hit[0]?.isConnected) return hit[0]; } catch {}
  }
  return null;
}

function canvasInkRatio(el, force) {
  const now = Date.now(), hit = inkCache.get(el);
  if (!force && hit && now - hit.t < INK_TTL) return hit.v;
  let v = -1;
  try {
    const { width: w, height: h } = el, ctx = w && h && el.getContext('2d');
    if (ctx) {
      const data = ctx.getImageData(0, 0, w, h).data;
      let nz = 0;
      for (let i = 3; i < data.length; i += 4) if (data[i] !== 0) nz++;
      v = nz / (w * h);
    }
  } catch { v = -1; }
  inkCache.set(el, { t: now, v });
  return v;
}

function canvasOverlay(el, force) {
  const sibs = el.parentElement?.querySelectorAll?.('canvas');
  if (!sibs || sibs.length < 2) return false;
  const mine = canvasInkRatio(el, force);
  if (!(mine >= 0)) return false;
  let best = 0;
  for (const s of sibs) if (s !== el) best = Math.max(best, canvasInkRatio(s, force));
  return best > 0 && mine < best * OVERLAY_RATIO;
}

function pickAt(x, y, force) {
  let list = [];
  try { list = document.elementsFromPoint(x, y) || []; } catch {}
  if (!list.length) { try { const one = document.elementFromPoint(x, y); if (one) list = [one]; } catch {} }
  let fallback = null;
  for (const el of list) {
    if (!el || el.nodeType !== 1 || isOwn(el) || isShellUi(el) || el === document.body || el === document.documentElement) continue;
    if (!fallback) fallback = el;
    if (el.tagName === 'CANVAS' && canvasOverlay(el, force)) continue;
    return el;
  }
  return fallback;
}

function ensureDom(st) {
  ensureNoteStyle();
  if (st.hi?.isConnected) return;
  st.hi = mk('div', 'un-hi'); st.tip = mk('div', 'un-tip'); st.hud = mk('div', 'un-hud');
  st.hud.innerHTML = '<b>标注模式</b> · 点任意元素写意见 · <b>ESC / 右键退出</b>';
  st.hi.hidden = st.tip.hidden = st.hud.hidden = true;
  document.body.append(st.hi, st.tip, st.hud);
}

function paintHi(st, el) {
  if (!st.hi) return;
  const r = el?.isConnected ? el.getBoundingClientRect() : null;
  if (!r || (!r.width && !r.height)) { st.hi.hidden = true; return; }
  st.hi.hidden = false;
  Object.assign(st.hi.style, { left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', height: r.height + 'px' });
}

function paintTip(st, x, y, text) {
  if (!st.tip) return;
  if (!text) { st.tip.hidden = true; return; }
  st.tip.hidden = false; st.tip.textContent = text;
  const w = st.tip.offsetWidth || 160;
  Object.assign(st.tip.style, { left: Math.min(x + 14, Math.max(8, window.innerWidth - w - 10)) + 'px', top: Math.min(y + 16, Math.max(8, window.innerHeight - 40)) + 'px' });
}

function paintButton(st) {
  if (!st.btn) return;
  st.btn.classList.toggle('is-on', st.on);
  st.btn.setAttribute('aria-pressed', st.on ? 'true' : 'false');
  st.btn.title = st.on ? '退出标注模式（ESC / 右键）' : '标注模式：点任意元素写意见（可拖动）';
}

const clearPins = () => document.querySelectorAll('.un-pin').forEach((n) => n.remove());
function closeBox(st) { st.box?.remove(); st.box = st.editing = st.cur = st.deepest = null; if (st.hi) st.hi.hidden = true; }
function boxErr(st, msg) { const n = st.box?.querySelector('.un-err'); if (n) { n.hidden = !msg; n.textContent = msg || ''; } }
function setBusy(st, busy) { const b = st.box?.querySelector('[data-un-act="save"]'); if (b) { b.disabled = !!busy; b.textContent = busy ? '保存中…' : '保存'; } }
function setBadge(st, n) { const el = st.fabBtn?.querySelector('.un-fab-n'); if (el) { el.textContent = n ? String(n) : ''; el.hidden = !n; } }

function paintSel(st) {
  if (!st.box || !st.cur) return;
  const node = st.box.querySelector('.un-sel'), up = st.box.querySelector('[data-un-act="up"]'), deep = st.box.querySelector('[data-un-act="deep"]');
  if (node) node.textContent = `${describe(st.cur)}  ·  ${uniqueSel(st.cur)}`;
  if (up) { const p = st.cur.parentElement; up.disabled = !(p && p !== document.body && p !== document.documentElement && !isOwn(p)); }
  if (deep) deep.disabled = st.cur === st.deepest;
}

function openBox(st, x, y, el, editing, hooks) {
  closeBox(st); ensureDom(st);
  st.cur = el; if (!editing) st.deepest = el; st.editing = editing || null;
  const box = mk('div', 'un-box');
  box.innerHTML = (editing ? '<div class="un-edit"></div>' : '') + '<div class="un-sel"></div>'
    + (editing ? '' : '<div class="un-nav"><button type="button" data-un-act="up" title="选父元素（放大粒度）">↑ 上一层</button><button type="button" data-un-act="deep" title="回到最初命中的最内层元素">↓ 最内层</button></div>')
    + '<textarea placeholder="这里要怎么改？" spellcheck="false"></textarea>'
    + '<div class="un-act"><button type="button" data-un-act="cancel">取消</button><button type="button" class="un-pri" data-un-act="save">保存</button></div><div class="un-err" hidden></div>';
  document.body.append(box); st.box = box;
  if (editing) { const h = box.querySelector('.un-edit'); if (h) h.textContent = '编辑标注 #' + String(editing.id || ''); }
  paintSel(st);
  const ta = box.querySelector('textarea');
  ta.value = editing ? String(editing.text || '') : (hooks.draftGet(uniqueSel(el)) || '');
  const w = box.offsetWidth || 320, h = box.offsetHeight || 200;
  Object.assign(box.style, { left: Math.min(Math.max(8, x), Math.max(8, window.innerWidth - w - 10)) + 'px', top: Math.min(Math.max(8, y + 12), Math.max(8, window.innerHeight - h - 10)) + 'px' });
  setTimeout(() => { try { ta.focus(); } catch {} }, 20);
  ta.addEventListener('input', () => { if (!st.editing) hooks.draftSave(uniqueSel(st.cur), ta.value); });
  ta.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); hooks.submit(); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeBox(st); }
  });
  box.addEventListener('click', (e) => {
    const act = e.target?.getAttribute?.('data-un-act') || '';
    if (!act) return;
    e.preventDefault(); e.stopPropagation();
    if (act === 'cancel') closeBox(st);
    else if (act === 'up') {
      const p = st.cur?.parentElement;
      if (p && p !== document.body && p !== document.documentElement && !isOwn(p)) { st.cur = p; paintSel(st); paintHi(st, st.cur); }
    } else if (act === 'deep') { if (st.deepest?.isConnected) { st.cur = st.deepest; paintSel(st); paintHi(st, st.cur); } }
    else if (act === 'save') hooks.submit();
  });
}

function placeFab(btn, x, y) {
  const w = btn.offsetWidth || 54, h = btn.offsetHeight || 24;
  Object.assign(btn.style, {
    left: Math.min(Math.max(4, x), Math.max(4, window.innerWidth - w - 4)) + 'px',
    top: Math.min(Math.max(4, y), Math.max(4, window.innerHeight - h - 4)) + 'px', right: 'auto', bottom: 'auto',
  });
}

function applyFabPos(btn) {
  if (!btn) return;
  try {
    const o = JSON.parse(localStorage.getItem(FAB_POS_KEY) || 'null');
    if (o && isFinite(o.x) && isFinite(o.y)) placeFab(btn, o.x, o.y);
  } catch {}
}

function ensureButton(st) {
  ensureNoteStyle();
  if (window.parent !== window) { if (st.fabBtn) st.fabBtn.hidden = true; st.fab = false; return null; }
  if (st.fabBtn?.isConnected) { st.fab = true; st.fabBtn.hidden = false; applyFabPos(st.fabBtn); return st.fabBtn; }
  const btn = Object.assign(mk('button', 'un-fab'), { type: 'button', title: '标注模式：点任意元素写意见（可拖动）' });
  btn.setAttribute('aria-label', '标注模式');
  btn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20l4.5-1.2L20 7.3 16.7 4 5.2 15.5z"/><path d="M14.5 6.2l3.3 3.3"/></svg><span class="un-fab-t">标注</span><span class="un-fab-n" hidden></span>';
  document.body.append(btn); st.fabBtn = btn; st.fab = true;
  applyFabPos(btn); setTimeout(() => applyFabPos(btn), 0);
  return btn;
}

function bindFabDrag(st, btn, onToggle) {
  if (!btn || st.boundBtn === btn) return;
  st.boundBtn = btn;
  let down = null, moved = false;
  btn.addEventListener('pointerdown', (e) => {
    if (e.button != null && e.button !== 0) return;
    const r = btn.getBoundingClientRect();
    down = { x: e.clientX, y: e.clientY, left: r.left, top: r.top }; moved = false;
    try { btn.setPointerCapture(e.pointerId); } catch {}
    e.preventDefault();
  });
  btn.addEventListener('pointermove', (e) => {
    if (!down) return;
    const dx = e.clientX - down.x, dy = e.clientY - down.y;
    if (!moved && Math.abs(dx) + Math.abs(dy) < 4) return;
    moved = true; btn.classList.add('is-drag'); placeFab(btn, down.left + dx, down.top + dy);
  });
  btn.addEventListener('pointerup', (e) => {
    if (!down) return;
    const was = moved; down = null; btn.classList.remove('is-drag');
    try { btn.releasePointerCapture(e.pointerId); } catch {}
    if (was) {
      try { localStorage.setItem(FAB_POS_KEY, JSON.stringify({ x: Math.round(btn.offsetLeft), y: Math.round(btn.offsetTop) })); } catch {}
      st.noClickUntil = Date.now() + 250;
    }
  });
  btn.addEventListener('pointercancel', () => { down = null; moved = false; btn.classList.remove('is-drag'); });
  btn.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); if (Date.now() >= (st.noClickUntil || 0)) onToggle(); });
}

export {
  mk, isOwn, isShellUi, describe, path, uniqueSel, anchorCandidates, resolveTarget, canvasInkRatio, canvasOverlay,
  pickAt, ensureDom, paintHi, paintTip, paintButton, closeBox, boxErr, setBusy, openBox, clearPins, setBadge, applyFabPos, ensureButton, bindFabDrag,
};
