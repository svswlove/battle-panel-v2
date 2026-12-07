// v2 页面标注（元素级）· DOM 选取 / 稳定 selector / 高亮 / 悬浮入口按钮。
const OWN_ATTR = 'data-un';
const PATH_DEPTH = 6;
const SHELL_UI = '[data-un], .rail, .drawer, .scrim, .s-panel, .ctx-menu, .toast';
const FAB_POS_KEY = 'v2_note_fab_pos_v1';
const OVERLAY_RATIO = 0.25;
const INK_TTL = 800;
const inkCache = new WeakMap();

function mk(tag, cls) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.setAttribute(OWN_ATTR, '1');
  return node;
}

function isOwn(node) {
  return !!(node && node.closest && node.closest('[' + OWN_ATTR + ']'));
}

function isShellUi(node) {
  return !!(node && node.closest && node.closest(SHELL_UI));
}

function styleOf(node) {
  const raw = node.getAttribute ? (node.getAttribute('class') || '') : (node.className || '');
  return String(raw).split(/\s+/).filter(Boolean).slice(0, 2).join('.');
}

// 短描述：tag#id.cls1.cls2（与旧父页 describe / ui_note.js describe 同口径，便于对照）
function describe(node) {
  if (!node) return '';
  const cls = styleOf(node);
  return node.tagName.toLowerCase() + (node.id ? '#' + node.id : '') + (cls ? '.' + cls : '');
}

// 完整路径：根 → 该元素，tag[.cls]:nth-child(n) 链，最多 PATH_DEPTH 层，遇 id 提前截断。
function path(node) {
  const parts = [];
  let n = node;
  while (n && n.nodeType === 1 && parts.length < PATH_DEPTH) {
    let s = n.tagName.toLowerCase();
    if (n.id) { s += '#' + n.id; parts.unshift(s); break; }
    const cls = styleOf(n);
    if (cls) s += '.' + cls;
    const parent = n.parentElement;
    let idx = 0;
    if (parent) {
      for (let i = 0; i < parent.children.length; i++) {
        if (parent.children[i] === n) { idx = i; break; }
      }
    }
    s += ':nth-child(' + (idx + 1) + ')';
    parts.unshift(s);
    n = parent;
  }
  return parts.join(' > ');
}

function cssEsc(name) {
  return String(name || '').replace(/[^a-zA-Z0-9_-]/g, function (ch) { return '\\' + ch; });
}

function qsaCount(sel) {
  try { return document.querySelectorAll(sel).length; } catch (err) { return -1; }
}

function uniqueSel(el) {
  if (!el || el.nodeType !== 1) return '';
  if (el.id) {
    const byId = '#' + cssEsc(el.id);
    if (qsaCount(byId) === 1) return byId;
  }
  const chain = [];
  let n = el;
  for (let depth = 0; n && n.nodeType === 1 && depth < PATH_DEPTH; depth++) {
    chain.unshift(segOf(n));
    const sel = chain.join(' > ');
    if (qsaCount(sel) === 1) return sel;
    if (n.id) {
      const rest = chain.slice();
      rest[0] = '#' + cssEsc(n.id);
      const anchored = rest.join(' > ');
      if (qsaCount(anchored) === 1) return anchored;
      break;
    }
    n = n.parentElement;
  }
  return path(el);
}

function segOf(n) {
  const tag = n.tagName.toLowerCase();
  const cls = styleOf(n);
  let seg = tag + (cls ? '.' + cls.split('.').map(cssEsc).join('.') : '');
  const parent = n.parentElement;
  if (parent) {
    let idx = 0;
    for (let i = 0; i < parent.children.length; i++) {
      if (parent.children[i] === n) { idx = i + 1; break; }
    }
    if (idx) seg += ':nth-child(' + idx + ')';
  }
  return seg;
}

function stripNth(sel) {
  return String(sel || '').replace(/:nth-child\(\d+\)/g, '');
}

function anchorCandidates(sel) {
  const out = [];
  const s = String(sel || '').trim();
  if (!s) return out;
  const push = function (x) {
    const v = String(x || '').trim();
    if (v && out.indexOf(v) < 0) out.push(v);
  };
  push(s);
  push(stripNth(s));
  const parts = s.split('>').map(function (p) { return p.trim(); }).filter(Boolean);
  for (let i = 1; i < parts.length; i++) {
    const tail = parts.slice(i).join(' > ');
    push(tail);
    push(stripNth(tail));
  }
  return out;
}

function resolveTarget(note) {
  if (!note) return null;
  const cands = anchorCandidates(note.selector);
  for (let i = 0; i < cands.length; i++) {
    let hit = null;
    try { hit = document.querySelectorAll(cands[i]); } catch (err) { continue; }
    if (!hit || hit.length !== 1) continue;
    if (hit[0] && hit[0].isConnected) return hit[0];
  }
  return null;
}

function canvasInkRatio(el, force) {
  const now = Date.now();
  const hit = inkCache.get(el);
  if (!force && hit && now - hit.t < INK_TTL) return hit.v;
  let v = -1;
  try {
    const w = el.width, h = el.height;
    if (w && h) {
      const ctx = el.getContext('2d');
      if (ctx) {
        const data = ctx.getImageData(0, 0, w, h).data;
        let nz = 0;
        for (let i = 3; i < data.length; i += 4) if (data[i] !== 0) nz++;
        v = nz / (w * h);
      }
    }
  } catch (err) { v = -1; }
  inkCache.set(el, { t: now, v: v });
  return v;
}

function canvasOverlay(el, force) {
  const parent = el.parentElement;
  if (!parent) return false;
  let sibs = null;
  try { sibs = parent.querySelectorAll('canvas'); } catch (err) { sibs = null; }
  if (!sibs || sibs.length < 2) return false;
  const mine = canvasInkRatio(el, force);
  if (!(mine >= 0)) return false;
  let best = 0;
  for (let i = 0; i < sibs.length; i++) {
    if (sibs[i] === el) continue;
    const v = canvasInkRatio(sibs[i], force);
    if (v > best) best = v;
  }
  return best > 0 && mine < best * OVERLAY_RATIO;
}

// 光标处**最内层**可标注元素（force=true 时强制重算绘制层，mousemove 走 800ms 缓存）
function pickAt(x, y, force) {
  let list = [];
  try { list = document.elementsFromPoint(x, y) || []; } catch (err) { list = []; }
  if (!list.length) {
    let one = null;
    try { one = document.elementFromPoint(x, y); } catch (err) { one = null; }
    if (one) list = [one];
  }
  let fallback = null;
  for (let i = 0; i < list.length; i++) {
    const el = list[i];
    if (!el || el.nodeType !== 1) continue;
    if (isOwn(el) || isShellUi(el)) continue;
    if (el === document.body || el === document.documentElement) continue;
    if (!fallback) fallback = el;
    if (el.tagName === 'CANVAS' && canvasOverlay(el, force)) continue;
    return el;
  }
  return fallback;
}

function ensureDom(st) {
  if (st.hi && st.hi.isConnected) return;
  st.hi = mk('div', 'un-hi');
  st.tip = mk('div', 'un-tip');
  st.hud = mk('div', 'un-hud');
  st.hud.innerHTML = '<b>标注模式</b> · 点任意元素写意见 · <b>ESC / 右键退出</b>';
  st.hi.hidden = true;
  st.tip.hidden = true;
  st.hud.hidden = true;
  document.body.append(st.hi, st.tip, st.hud);
}

function paintHi(st, el) {
  if (!st.hi) return;
  if (!el || !el.isConnected) { st.hi.hidden = true; return; }
  const r = el.getBoundingClientRect();
  if (!r.width && !r.height) { st.hi.hidden = true; return; }
  st.hi.hidden = false;
  st.hi.style.left = r.left + 'px';
  st.hi.style.top = r.top + 'px';
  st.hi.style.width = r.width + 'px';
  st.hi.style.height = r.height + 'px';
}

function paintTip(st, x, y, text) {
  if (!st.tip) return;
  if (!text) { st.tip.hidden = true; return; }
  st.tip.hidden = false;
  st.tip.textContent = text;
  const w = st.tip.offsetWidth || 160;
  const left = Math.min(x + 14, Math.max(8, window.innerWidth - w - 10));
  const top = Math.min(y + 16, Math.max(8, window.innerHeight - 40));
  st.tip.style.left = left + 'px';
  st.tip.style.top = top + 'px';
}

function paintButton(st) {
  if (!st.btn) return;
  st.btn.classList.toggle('is-on', st.on);
  st.btn.setAttribute('aria-pressed', st.on ? 'true' : 'false');
  st.btn.title = st.on ? '退出标注模式（ESC）' : '标注模式：点任意元素写意见';
}

function placeBox(box, x, y) {
  const w = box.offsetWidth || 320;
  const h = box.offsetHeight || 200;
  box.style.left = Math.min(Math.max(8, x), Math.max(8, window.innerWidth - w - 10)) + 'px';
  box.style.top = Math.min(Math.max(8, y + 12), Math.max(8, window.innerHeight - h - 10)) + 'px';
}

function clearPins() {
  const list = document.querySelectorAll('.un-pin');
  for (let i = 0; i < list.length; i++) {
    if (list[i].parentNode) list[i].parentNode.removeChild(list[i]);
  }
}

function closeBox(st) {
  if (st.box && st.box.parentNode) st.box.parentNode.removeChild(st.box);
  st.box = null;
  st.editing = null;
  st.cur = null;
  st.deepest = null;
  if (st.hi) st.hi.hidden = true;
}

function paintSel(st) {
  if (!st.box || !st.cur) return;
  const node = st.box.querySelector('.un-sel');
  if (node) node.textContent = describe(st.cur) + '  ·  ' + uniqueSel(st.cur);
  const up = st.box.querySelector('[data-un-act="up"]');
  if (up) {
    const p = st.cur.parentElement;
    up.disabled = !(p && p !== document.body && p !== document.documentElement && !isOwn(p));
  }
  const deep = st.box.querySelector('[data-un-act="deep"]');
  if (deep) deep.disabled = (st.cur === st.deepest);
}

function boxErr(st, msg) {
  if (!st.box) return;
  const node = st.box.querySelector('.un-err');
  if (!node) return;
  node.hidden = !msg;
  node.textContent = msg || '';
}

function setBusy(st, busy) {
  if (!st.box) return;
  const btn = st.box.querySelector('[data-un-act="save"]');
  if (!btn) return;
  btn.disabled = !!busy;
  btn.textContent = busy ? '保存中…' : '保存';
}

function openBox(st, x, y, el, editing, hooks) {
  closeBox(st);
  ensureDom(st);
  st.cur = el;
  if (!editing) st.deepest = el;
  st.editing = editing || null;

  const box = mk('div', 'un-box');
  box.innerHTML =
    (editing ? '<div class="un-edit"></div>' : '') +
    '<div class="un-sel"></div>' +
    (editing ? '' :
      '<div class="un-nav">' +
        '<button type="button" data-un-act="up" title="选父元素（放大粒度）">↑ 上一层</button>' +
        '<button type="button" data-un-act="deep" title="回到最初命中的最内层元素">↓ 最内层</button>' +
      '</div>') +
    '<textarea placeholder="这里要怎么改？" spellcheck="false"></textarea>' +
    '<div class="un-act">' +
      '<button type="button" data-un-act="cancel">取消</button>' +
      '<button type="button" class="un-pri" data-un-act="save">保存</button>' +
    '</div>' +
    '<div class="un-err" hidden></div>';
  document.body.append(box);
  st.box = box;

  if (editing) {
    const hint = box.querySelector('.un-edit');
    if (hint) hint.textContent = '编辑标注 #' + String(editing.id || '');
  }
  paintSel(st);

  const ta = box.querySelector('textarea');
  if (editing) {
    ta.value = String(editing.text || '');
  } else {
    const pre = hooks.draftGet(uniqueSel(el));
    if (pre) ta.value = pre;
  }
  placeBox(box, x, y);
  setTimeout(function () { try { ta.focus(); } catch (err) { /* 忽略 */ } }, 20);

  ta.addEventListener('input', function () {
    if (st.editing) return;
    hooks.draftSave(uniqueSel(st.cur), ta.value);
  });
  ta.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      hooks.submit();
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeBox(st);
    }
  });
  box.addEventListener('click', function (event) {
    const act = event.target && event.target.getAttribute ? event.target.getAttribute('data-un-act') : '';
    if (!act) return;
    event.preventDefault();
    event.stopPropagation();
    if (act === 'cancel') { closeBox(st); return; }
    if (act === 'up') {
      const p = st.cur && st.cur.parentElement;
      if (p && p !== document.body && p !== document.documentElement && !isOwn(p)) {
        st.cur = p;
        paintSel(st);
        paintHi(st, st.cur);
      }
      return;
    }
    if (act === 'deep') {
      if (st.deepest && st.deepest.isConnected) { st.cur = st.deepest; paintSel(st); paintHi(st, st.cur); }
      return;
    }
    if (act === 'save') hooks.submit();
  });
}

function setBadge(st, n) {
  const btn = st.fabBtn;
  if (!btn) return;
  const el = btn.querySelector('.un-fab-n');
  if (!el) return;
  el.textContent = n ? String(n) : '';
  el.hidden = !n;
}

function fabPosGet() {
  try {
    const raw = localStorage.getItem(FAB_POS_KEY);
    const o = raw ? JSON.parse(raw) : null;
    return (o && isFinite(o.x) && isFinite(o.y)) ? o : null;
  } catch (err) { return null; }
}

function fabPosSave(x, y) {
  try { localStorage.setItem(FAB_POS_KEY, JSON.stringify({ x: Math.round(x), y: Math.round(y) })); } catch (err) { /* 忽略 */ }
}

function applyFabPos(btn) {
  if (!btn) return;
  const p = fabPosGet();
  if (!p) return;
  const w = btn.offsetWidth || 64;
  const h = btn.offsetHeight || 32;
  const x = Math.min(Math.max(4, p.x), Math.max(4, window.innerWidth - w - 4));
  const y = Math.min(Math.max(4, p.y), Math.max(4, window.innerHeight - h - 4));
  btn.style.left = x + 'px';
  btn.style.top = y + 'px';
  btn.style.right = 'auto';
  btn.style.bottom = 'auto';
}

function embedded() {
  return window.parent !== window;
}

function ensureButton(st) {
  if (embedded()) {
    if (st.fabBtn) st.fabBtn.hidden = true;
    st.fab = false;
    return null;
  }
  if (st.fabBtn && st.fabBtn.isConnected) {
    st.fab = true;
    st.fabBtn.hidden = false;
    applyFabPos(st.fabBtn);
    return st.fabBtn;
  }
  const btn = mk('button', 'un-fab');
  btn.type = 'button';
  btn.setAttribute('aria-label', '标注模式');
  btn.title = '标注模式：点任意元素写意见（可拖动）';
  btn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
    + 'stroke-linecap="round" stroke-linejoin="round"><path d="M4 20l4.5-1.2L20 7.3 16.7 4 5.2 15.5z"/>'
    + '<path d="M14.5 6.2l3.3 3.3"/></svg><span class="un-fab-t">标注</span>'
    + '<span class="un-fab-n" hidden></span>';
  document.body.append(btn);
  st.fabBtn = btn;
  st.fab = true;
  applyFabPos(btn);
  setTimeout(function () { applyFabPos(btn); }, 0);
  return btn;
}

function bindFabDrag(st, btn, onToggle) {
  if (!btn || st.boundBtn === btn) return;
  st.boundBtn = btn;
  let down = null;
  let moved = false;
  btn.addEventListener('pointerdown', function (event) {
    if (event.button != null && event.button !== 0) return;
    const r = btn.getBoundingClientRect();
    down = { x: event.clientX, y: event.clientY, left: r.left, top: r.top };
    moved = false;
    try { btn.setPointerCapture(event.pointerId); } catch (err) { /* 忽略 */ }
    event.preventDefault();
  });
  btn.addEventListener('pointermove', function (event) {
    if (!down) return;
    const dx = event.clientX - down.x;
    const dy = event.clientY - down.y;
    if (!moved && Math.abs(dx) + Math.abs(dy) < 4) return;
    moved = true;
    btn.classList.add('is-drag');
    const w = btn.offsetWidth || 64;
    const h = btn.offsetHeight || 32;
    const x = Math.min(Math.max(4, down.left + dx), Math.max(4, window.innerWidth - w - 4));
    const y = Math.min(Math.max(4, down.top + dy), Math.max(4, window.innerHeight - h - 4));
    btn.style.left = x + 'px';
    btn.style.top = y + 'px';
    btn.style.right = 'auto';
    btn.style.bottom = 'auto';
  });
  btn.addEventListener('pointerup', function (event) {
    if (!down) return;
    const was = moved;
    down = null;
    btn.classList.remove('is-drag');
    try { btn.releasePointerCapture(event.pointerId); } catch (err) { /* 忽略 */ }
    if (was) {
      fabPosSave(btn.offsetLeft, btn.offsetTop);
      st.noClickUntil = Date.now() + 250;
    }
  });
  btn.addEventListener('pointercancel', function () {
    down = null;
    moved = false;
    btn.classList.remove('is-drag');
  });
  btn.addEventListener('click', function (event) {
    event.preventDefault();
    event.stopPropagation();
    if (Date.now() < (st.noClickUntil || 0)) return;
    onToggle();
  });
}

export {
  mk, isOwn, isShellUi, describe, path, uniqueSel, anchorCandidates, resolveTarget,
  canvasInkRatio, canvasOverlay, pickAt,
  ensureDom, paintHi, paintTip, paintButton, closeBox, boxErr, setBusy, openBox,
  clearPins, setBadge, applyFabPos, ensureButton, bindFabDrag,
};
