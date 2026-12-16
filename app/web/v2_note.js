// v2_note.js — 面板 v2 壳元素级页面标注（直连 /api/ui_notes/*）
'use strict';

import {
  mk, isShellUi, describe, path, uniqueSel, resolveTarget, pickAt,
  ensureDom, paintHi, paintTip, paintButton, closeBox, boxErr, setBusy,
  openBox as openBoxView, clearPins, setBadge, applyFabPos, ensureButton, bindFabDrag,
} from './v2_note_dom.js';

const API_ADD = '/api/ui_notes/add', API_UPDATE = '/api/ui_notes/update', API_LIST = '/api/ui_notes/list';
const PAGE_PREFIX = 'v2:', DRAFT_KEY = 'v2_note_draft_v1';
const MSG_SET_MODE = 'uiNote:setMode', MSG_LIST = 'uiNote:list', MSG_HELLO = 'uiNote:hello';
const HTML_MAX = 700, STYLE_MAX = 400;

const st = {
  on: false, inited: false, btn: null, fab: false, fabBtn: null, hud: null, hi: null, tip: null,
  box: null, cur: null, deepest: null, editing: null, notes: [], onMode: null, cardKey: null,
  boundBtn: null, givenBtn: null, noClickUntil: 0,
};

function pageKey() {
  let card = '';
  if (typeof st.cardKey === 'function') { try { card = String(st.cardKey() || '').trim(); } catch {} }
  if (!card) { try { card = (new URLSearchParams(location.search).get('card') || '').trim(); } catch {} }
  return PAGE_PREFIX + (card ? 'card:' + card : (location.pathname || '/v2/'));
}

const draftId = (sel) => `${DRAFT_KEY}|${pageKey()}|${sel}`;
const draftSave = (sel, txt) => { try { if (!txt) localStorage.removeItem(draftId(sel)); else localStorage.setItem(draftId(sel), txt); } catch {} };
const draftGet = (sel) => { try { return localStorage.getItem(draftId(sel)) || ''; } catch { return ''; } };
const draftClear = (sel) => { try { localStorage.removeItem(draftId(sel)); } catch {} };
const emit = (type, detail) => { try { document.dispatchEvent(new CustomEvent(type, { detail: detail || {} })); } catch {} };
const isSimReplay = () => !!(typeof window !== 'undefined' && window.__v2SimShell?.isReplay?.());
const stopEvt = (e) => { e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation?.(); };
const openBox = (x, y, el, editing) => openBoxView(st, x, y, el, editing, { draftGet, draftSave, submit });

function buildBody(el, text) {
  const r = el.getBoundingClientRect();
  let cs = null;
  try { cs = getComputedStyle(el); } catch {}
  const style = cs
    ? `font-size:${cs.fontSize};color:${cs.color};background:${cs.backgroundColor};display:${cs.display};width:${Math.round(r.width)}px;height:${Math.round(r.height)}px;padding:${cs.padding};margin:${cs.margin};gap:${cs.gap || '-'};font-weight:${cs.fontWeight}`
    : '';
  return {
    selector: uniqueSel(el), text, page: pageKey(),
    elem: (el.tagName + ' ' + String(el.textContent || '').trim().slice(0, 30)).trim(),
    html: String(el.outerHTML || '').slice(0, HTML_MAX),
    style: style.slice(0, STYLE_MAX), x: Math.round(r.left), y: Math.round(r.top),
  };
}

async function postJson(url, body) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(body) });
  let data = null;
  try { data = await res.json(); } catch {}
  if (!res.ok) throw new Error(String(data?.detail || ('HTTP ' + res.status)));
  return data || {};
}

async function submit() {
  if (!st.box || !st.cur) return;
  const ta = st.box.querySelector('textarea'), text = String(ta?.value || '').trim();
  if (!text) { boxErr(st, '先写点什么再保存'); ta?.focus(); return; }
  boxErr(st, ''); setBusy(st, true);
  try {
    if (st.editing?.id) {
      const out = await postJson(API_UPDATE, { id: st.editing.id, text });
      emit('v2:note-saved', { id: st.editing.id, edit: true, open: out.open });
    } else {
      const body = buildBody(st.cur, text);
      const out = await postJson(API_ADD, body);
      draftClear(body.selector);
      emit('v2:note-saved', { id: out.note?.id || '', open: out.open });
    }
    closeBox(st); refreshNotes();
  } catch (err) {
    const message = err?.message || String(err);
    boxErr(st, `保存失败：${message}（可再点保存重试）`); setBusy(st, false); emit('v2:note-error', { message });
  }
}

function renderPins() {
  clearPins();
  if (isSimReplay()) { setBadge(st, 0); return; }
  ensureDom(st);
  let seq = 0, lost = 0;
  for (const note of st.notes) {
    if (!note) continue;
    const target = resolveTarget(note);
    if (!target) { lost += 1; continue; }
    const r = target.getBoundingClientRect();
    if ((!r.width && !r.height) || r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) continue;
    const pin = mk('div', 'un-pin');
    pin.textContent = String(++seq);
    pin.title = String(note.id || '') + (note.text ? ' · ' + note.text : '');
    Object.assign(pin.style, { left: Math.max(2, r.left - 9) + 'px', top: Math.max(2, r.top - 9) + 'px' });
    pin.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); openBox(r.left, r.top, target, note); });
    document.body.append(pin);
  }
  setBadge(st, lost);
}

let repaintTimer = 0, _lastPage = '';
function repaint() {
  if (repaintTimer) return;
  repaintTimer = setTimeout(() => {
    repaintTimer = 0;
    if (st.on) { if (st.box) { if (st.cur) paintHi(st, st.cur); return; } if (st.hi) st.hi.hidden = true; }
    renderPins();
  }, 100);
}

async function refreshNotes() {
  const mine = pageKey();
  if (mine !== _lastPage) { _lastPage = mine; st.notes = []; renderPins(); }
  try {
    const res = await fetch(API_LIST + '?status=open', { cache: 'no-store', headers: { Accept: 'application/json' } });
    if (!res.ok) return;
    const data = await res.json();
    st.notes = (Array.isArray(data?.notes) ? data.notes : []).filter((n) => n && String(n.page || '') === mine);
    renderPins(); setTimeout(renderPins, 120);
  } catch {}
}

function setMode(next) {
  const on = !!next;
  if (on && isSimReplay()) { emit('panel:toast', { text: '🔒 全景模拟模式下已锁定标注功能' }); return; }
  if (st.on === on) { paintButton(st); return; }
  st.on = on; ensureDom(st);
  document.documentElement.style.cursor = on ? 'crosshair' : '';
  st.hud.hidden = !on; paintButton(st);
  if (!on) { st.hi.hidden = st.tip.hidden = true; closeBox(st); renderPins(); } else refreshNotes();
  try { st.onMode?.(on); } catch {}
  emit('v2:note-mode', { on });
}
const toggle = () => setMode(!st.on);

function bindEvents() {
  document.addEventListener('mousemove', (e) => {
    if (!st.on || st.box) return;
    const el = isShellUi(e.target) ? null : pickAt(e.clientX, e.clientY, false);
    if (!el) { st.hi.hidden = st.tip.hidden = true; return; }
    paintHi(st, el); paintTip(st, e.clientX, e.clientY, describe(el));
  }, true);
  document.addEventListener('click', (e) => {
    if (!st.on || isShellUi(e.target)) return;
    stopEvt(e);
    const el = pickAt(e.clientX, e.clientY, true);
    if (el) openBox(e.clientX, e.clientY, el, null);
  }, true);
  document.addEventListener('dblclick', (e) => { if (st.on && !isShellUi(e.target)) stopEvt(e); }, true);
  document.addEventListener('contextmenu', (e) => {
    if (!st.on || e.target?.tagName === 'TEXTAREA' || st.box?.contains?.(e.target)) return;
    stopEvt(e); setMode(false);
  }, true);
  document.addEventListener('keydown', (e) => {
    if (!st.on || e.key !== 'Escape') return;
    stopEvt(e); if (st.box) closeBox(st); else setMode(false);
  }, true);
  window.addEventListener('scroll', repaint, true);
  window.addEventListener('resize', () => { applyFabPos(st.fabBtn); repaint(); });
  window.addEventListener('panel:sim-clock-change', () => {
    if (isSimReplay()) { if (st.on) setMode(false); clearPins(); setBadge(st, 0); } else renderPins();
  });
}

function bindParentMessages() {
  if (window.parent === window) return;
  let origin = '*';
  try { if (document.referrer) { const u = new URL(document.referrer); if (u.origin && u.origin !== 'null') origin = u.origin; } } catch {}
  const hello = () => { try { window.parent.postMessage({ type: MSG_HELLO, page: pageKey() }, origin); } catch {} };
  window.addEventListener('message', (e) => {
    if (e.source !== window.parent) return;
    const d = e.data || {};
    if (d.type === MSG_SET_MODE) setMode(d.on);
    else if (d.type === MSG_LIST) {
      const mine = pageKey();
      st.notes = (Array.isArray(d.notes) ? d.notes : []).filter((n) => n && String(n.page || '') === mine);
      renderPins();
    }
  });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hello); else hello();
}

function syncEntry() {
  const next = ensureButton(st);
  if (next !== st.btn) st.btn = next;
  bindFabDrag(st, st.btn, toggle); paintButton(st);
  return st.btn;
}

function init(options) {
  const opts = options || {};
  if (typeof opts.onMode === 'function') st.onMode = opts.onMode;
  if (typeof opts.cardKey === 'function') st.cardKey = opts.cardKey;
  syncEntry();
  if (st.inited) { paintButton(st); return api; }
  st.inited = true; bindEvents(); bindParentMessages(); paintButton(st); refreshNotes();
  return api;
}

const api = { init, setMode, toggle, isOn: () => st.on, pageKey, refresh: refreshNotes, syncEntry, describe, path };
if (typeof window !== 'undefined') window.__v2Note = api;
export default api;
