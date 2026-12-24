/** intraday 卡 · 日内演化（每实例状态 + AbortController，容器内查询，data-act 委托）。 */
import { clsUp, esc, num } from './format.js';
import {
  EVO_IDX, MODE_TITLE, SESS_AFTER, SESS_CLOSE, SESS_MIN, SESS_NOON, SESS_OPEN,
  chartSvgs, evoCardEl, evoSnaps, fmtVal, idxAt, paneLEl, pxOf, rankVal, toGlobal, toLocal, unitOf,
} from './evo_calc.js';
import { buildEvoHtml, cursorRows, rangeRows } from './evo_render.js';

/** 贡献图 10 色 / 六指数 6 色（theme-lint-allow: 折线多色区分） */
export const EVO_PAL = ['#CB5A48', '#2F6FEB', '#129D6B', '#B8791A', '#8B5CF6', '#D6336C', '#0E8F9E', '#7A8B1F', '#4C6EF5', '#C2600F'];
export const EVO_IDX_PAL = ['#bc94e8', '#61c8c0', '#e387ac', '#74a8ed', '#a6ce72', '#e88174'];
export const EVO_CHART_H = 330;
export { EVO_IDX, SESS_OPEN, SESS_NOON, SESS_AFTER, SESS_CLOSE, SESS_MIN, MODE_TITLE };

const EVO_CFG = { EVO_PAL, EVO_IDX_PAL, EVO_CHART_H };
const VIEW = { dir: 'pos', mode: 'amv', srt: 'contrib', idxOn: {} };

export function createState(cardEl, bodyEl, hooks) {
  return {
    el: cardEl, body: bodyEl, hooks: hooks || {}, alive: true, dir: VIEW.dir, mode: VIEW.mode, srt: VIEW.srt,
    boardOnly: !!hooks?.boardOnly, extHover: null,
    sel: null, hover: null, cursor: null, idxOn: { ...VIEW.idxOn }, range: null, rangeDrag: false, drag: null,
    rangeBase: null, win: null, mouse: { x: 0, y: 0 }, bfState: '', bfTimer: null, bfTimers: [], ac: new AbortController(),
  };
}

export const html = (st) => buildEvoHtml(st, EVO_CFG);
const hasRange = (st) => !!(st.range && st.range.a != null && st.range.b != null);
const fitH = function fitH() {};
const hitCode = (st, t) => ((t?.closest && st.body?.contains(t)) ? (t.closest('[data-code]')?.dataset.code || null) : null);

function emitHover(st) {
  if (typeof st.hooks?.onHoverBoard === 'function') st.hooks.onHoverBoard(st.hover || null);
}

function emitRange(st) {
  const fn = st.hooks?.onRangeChange;
  if (typeof fn !== 'function') return;
  if (!hasRange(st)) { fn(null); return; }
  const snaps = evoSnaps(st);
  const s0 = snaps[Math.min(st.range.a, st.range.b)] || {}, s1 = snaps[Math.max(st.range.a, st.range.b)] || {};
  const boards = s1.boards || {};
  const movers = Object.keys(boards).map((c) => {
    const v0 = rankVal(st, c, s0), v1 = rankVal(st, c, s1);
    return { c, dv: (v0 == null || v1 == null) ? null : Math.abs(v1 - v0) };
  }).filter((x) => x.dv != null).sort((a, b) => b.dv - a.dv).slice(0, 5).map((x) => x.c);
  fn({ fromHm: String(s0.ts || '').slice(11, 16), toHm: String(s1.ts || '').slice(11, 16), codes: movers });
}

export function setExternalHover(st, code) {
  if (!st) return;
  const next = code || null;
  if (st.extHover === next) return;
  st.extHover = next; applyHl(st);
}

function applyHl(st) {
  if (!st.body) return;
  const hov = st.hover || st.extHover, any = st.sel != null || hov != null;
  st.body.querySelectorAll('.evo-line').forEach((p) => {
    const k = p.dataset.code, on = st.sel === k || hov === k;
    p.style.opacity = on ? '1' : (any ? '0.18' : '0.92');
    p.setAttribute('stroke-width', st.sel === k ? '2.6' : (on ? '2.1' : '1.5'));
  });
  st.body.querySelectorAll('.evo-rank-row').forEach((r) => {
    const k = r.dataset.code, on = st.sel === k || hov === k;
    r.classList.toggle('sel', st.sel === k); r.classList.toggle('hi', on && st.sel !== k);
    r.style.opacity = (any && !on) ? '0.45' : '1';
  });
}

function drawCross(st, svg, gidx) {
  const g = svg.querySelector('.evo-cross');
  if (!g) return;
  const N = +svg.dataset.n, idx = toLocal(svg, gidx);
  if (idx == null || idx < 0 || idx > N - 1) { g.setAttribute('display', 'none'); g.innerHTML = ''; return; }
  if (!(N > 0)) return;
  const px = pxOf(st, svg, gidx).toFixed(1), H = svg.viewBox?.baseVal?.height || Number((svg.getAttribute('viewBox') || '').split(/\s+/)[3]) || EVO_CHART_H;
  g.innerHTML = `<line x1="${px}" y1="0" x2="${px}" y2="${H}" class="evo-cross-v"/>`;
  g.setAttribute('display', 'inline');
}

function drawRange(st, svg, ga, gb) {
  const g = svg.querySelector('.evo-range');
  if (!g) return;
  const N = +svg.dataset.n, a = toLocal(svg, ga), b = toLocal(svg, gb);
  if (ga == null || !(N > 0) || (a < 0 && b < 0) || (a > N - 1 && b > N - 1)) { g.setAttribute('display', 'none'); g.innerHTML = ''; return; }
  const a2 = Math.max(0, Math.min(N - 1, a ?? 0)), b2 = Math.max(0, Math.min(N - 1, b ?? a2));
  const X = (i) => pxOf(st, svg, toGlobal(svg, i)), H = svg.viewBox?.baseVal?.height || Number((svg.getAttribute('viewBox') || '').split(/\s+/)[3]) || EVO_CHART_H;
  const x1 = Math.min(X(a2), X(b2)), x2 = Math.max(X(a2), X(b2)), s1 = x1.toFixed(1), s2 = x2.toFixed(1);
  g.innerHTML = `<rect class="evo-range-band" x="${s1}" y="0" width="${Math.max(1, x2 - x1).toFixed(1)}" height="${H}"/>`
    + `<line class="evo-range-edge" x1="${s1}" y1="0" x2="${s1}" y2="${H}"/><line class="evo-range-edge" x1="${s2}" y1="0" x2="${s2}" y2="${H}"/>`;
  g.setAttribute('display', 'inline');
}

const applyRange = (st) => { if (st.body) chartSvgs(st).forEach((svg) => drawRange(st, svg, st.range?.a ?? null, st.range?.b ?? null)); };

function placeCard(card, pane, ev) {
  const pr = pane.getBoundingClientRect(), cw = card.offsetWidth || 150, ch = card.offsetHeight || 120;
  const x = (ev ? ev.clientX : pr.left + 40) - pr.left + 14, y = (ev ? ev.clientY : pr.top + 20) - pr.top + 12;
  card.style.left = Math.max(4, Math.min(x, Math.max(4, pr.width - cw - 4))).toFixed(0) + 'px';
  card.style.top = Math.max(4, Math.min(y, Math.max(4, pr.height - ch - 4))).toFixed(0) + 'px';
}

const cardRowsHtml = (rows, lbl) => rows.map((r) =>
  `<div class="evo-card-r"><span class="evo-card-k" style="color:${r.c}">${esc(r.k)}：</span><span class="evo-card-l">${lbl}</span><span class="evo-card-v ${clsUp(r.v)}">${r.v == null ? '—' : `${r.v > 0 ? '+' : ''}${num(r.v, 2)}%`}</span></div>`
).join('');

function cardUpdate(st, idx, ev) {
  const card = evoCardEl(st), pane = paneLEl(st), snaps = evoSnaps(st);
  if (!card || !pane) return;
  if (!snaps.length) { card.hidden = true; return; }
  const inRange = hasRange(st);
  if (idx == null && !inRange) { card.hidden = true; card.innerHTML = ''; return; }
  if (inRange) {
    const s0 = snaps[Math.min(st.range.a, st.range.b)] || {}, s1 = snaps[Math.max(st.range.a, st.range.b)] || {};
    card.innerHTML = `<div class="evo-card-t">${esc(String(s0.ts || '').slice(11, 16))} — ${esc(String(s1.ts || '').slice(11, 16))}<span class="evo-card-x" data-act="evo-clear" title="恢复全区间">×</span></div>${cardRowsHtml(rangeRows(st, s0, s1, EVO_IDX_PAL), '区间涨幅')}`;
    card.hidden = false; card.style.left = '8px'; card.style.top = '8px'; return;
  }
  const s = snaps[idx] || {}, rows = cursorRows(st, s, EVO_IDX_PAL);
  if (!rows.length) { card.hidden = true; return; }
  card.innerHTML = `<div class="evo-card-t">${esc(String(s.ts || '').slice(11, 19) || '—')}</div>${cardRowsHtml(rows, '区间涨跌')}`;
  card.hidden = false; placeCard(card, pane, ev);
}

function rankSync(st, idx) {
  const snaps = st.body ? evoSnaps(st) : [];
  if (!snaps.length) return;
  const inRange = hasRange(st), s = idx == null ? snaps[snaps.length - 1] : (snaps[idx] || {});
  const s0 = inRange ? (snaps[Math.min(st.range.a, st.range.b)] || {}) : null;
  const rows = Array.from(st.body.querySelectorAll('.evo-rank-row'));
  const vals = rows.map((r) => {
    const v1 = rankVal(st, r.dataset.code, s);
    if (!inRange) return v1;
    const v0 = rankVal(st, r.dataset.code, s0);
    return (v0 == null || v1 == null) ? null : v1 - v0;
  });
  const maxAbs = Math.max(0.01, ...vals.map((x) => (x == null ? 0 : Math.abs(x))));
  rows.forEach((r, i) => {
    const v = vals[i], el = r.querySelector('.evo-rank-val'), bar = r.querySelector('.evo-bar-fill');
    if (el) { el.textContent = v == null ? '—' : fmtVal(v) + unitOf(st); el.className = 'evo-rank-val ' + clsUp(v); }
    if (bar) {
      const nv = v == null ? 0 : Number(v), w = Math.min(50, (Math.abs(nv) / maxAbs) * 50);
      bar.style.left = (nv >= 0 ? 50 : 50 - w).toFixed(1) + '%'; bar.style.width = w.toFixed(1) + '%'; bar.className = 'evo-bar-fill ' + clsUp(nv);
    }
  });
}

function applyCursor(st, idx, ev) {
  st.cursor = idx;
  if (!st.body) return;
  chartSvgs(st).forEach((svg) => drawCross(st, svg, idx));
  cardUpdate(st, idx, ev); rankSync(st, idx);
}

export function paint(st) {
  if (!st?.body) return;
  st.cursor = null; st.body.innerHTML = html(st);
  if (st.hover) {
    const t = st.el?.ownerDocument?.elementFromPoint(st.mouse.x, st.mouse.y) || null;
    if (hitCode(st, t) !== st.hover) st.hover = null;
  }
  if (hasRange(st)) { applyRange(st); cardUpdate(st, null, null); rankSync(st, null); }
  applyHl(st); fitH();
}
export const repaint = paint;

function bfMark(st, s, ms) {
  if (!st.alive) return;
  st.bfState = s; paint(st);
  if (!ms) return;
  const id = setTimeout(() => {
    st.bfTimers = (st.bfTimers || []).filter((t) => t !== id);
    if (st.bfState === s) { st.bfState = ''; paint(st); }
  }, ms);
  st.bfTimers.push(id);
}
async function reloadTrack(st) { if (st.hooks?.reloadTrack) await st.hooks.reloadTrack(); paint(st); }

export async function backfill(st) {
  if (st.bfState === 'checking' || st.bfState === 'running') return;
  bfMark(st, 'checking');
  let r = null;
  try { r = await st.hooks.api.post('/api/sector_track_backfill'); } catch (e) { r = null; }
  if (!r) return bfMark(st, 'err', 4000);
  if (r.status === 'ok') { bfMark(st, 'ok', 2500); return reloadTrack(st); }
  if (r.status === 'started' || r.status === 'busy') { st.bfState = 'running'; paint(st); return bfPoll(st); }
  bfMark(st, 'err', 4000);
}

function bfPoll(st) {
  if (st.bfTimer) clearInterval(st.bfTimer);
  st.bfTimer = setInterval(async () => {
    let s = null;
    try { s = await st.hooks.api.get('/api/p/sector/track_backfill_status'); } catch (e) { return; }
    const sf = s?.status_file || {};
    if (sf.status === 'done' || sf.status === 'error') {
      clearInterval(st.bfTimer); st.bfTimer = null;
      if (sf.status === 'done') { bfMark(st, 'done:' + (sf.filled || 0), 4000); await reloadTrack(st); } else bfMark(st, 'err', 6000);
    }
  }, 6000);
}

export function setMode(st, m) { VIEW.mode = st.mode = m; st.hover = null; paint(st); }
export function setDir(st, d) { VIEW.dir = st.dir = d; st.sel = st.hover = null; paint(st); }
export function setSrt(st, s) { VIEW.srt = st.srt = s; st.sel = st.hover = null; paint(st); }
export function toggleIdx(st, c) { st.idxOn[c] = !st.idxOn[c]; VIEW.idxOn = { ...st.idxOn }; paint(st); }
export function togglePin(st, code) { if (code) { st.sel = st.sel === code ? null : code; paint(st); } }
export function gotoBoard(st, code) { if (!code) return; if (st.sel !== code) { st.sel = code; paint(st); } const fn = st.hooks && st.hooks.pickBoard; if (typeof fn === 'function') fn(code); }
export function clearRange(st) {
  st.range = st.rangeBase = st.cursor = null; st.rangeDrag = false;
  const card = evoCardEl(st); if (card) { card.hidden = true; card.innerHTML = ''; }
  applyRange(st); emitRange(st); paint(st);
}

export function bind(st) {
  const host = st.el, opt = { signal: st.ac.signal };
  const inEvo = (t) => !!(t && st.body?.contains(t)), findSvg = (t) => t?.closest?.('svg.st-chart[data-evo]');

  host.addEventListener('mousemove', (ev) => {
    const inside = inEvo(ev.target);
    if (st.rangeDrag && st.range) {
      const svg = findSvg(ev.target) || st.body?.querySelector('svg.st-chart[data-evo]'), i = svg ? idxAt(st, svg, ev.clientX) : null;
      if (i != null) { st.range.b = i; applyRange(st); cardUpdate(st, null, ev); rankSync(st, null); }
    }
    if (!inside) return;
    st.mouse = { x: ev.clientX, y: ev.clientY };
    const svg = findSvg(ev.target);
    if (!svg) { if (st.cursor != null) applyCursor(st, null, ev); return; }
    const box = svg.getBoundingClientRect();
    if (!box.width) return;
    const vx = (ev.clientX - box.left) * (+svg.dataset.w / box.width);
    if (vx < +svg.dataset.ml - 2 || vx > +svg.dataset.w - +svg.dataset.mr + 2) { if (st.cursor != null) applyCursor(st, null, ev); return; }
    const idx = idxAt(st, svg, ev.clientX);
    if (idx !== st.cursor) applyCursor(st, idx, ev); else cardUpdate(st, idx, ev);
  }, opt);

  host.addEventListener('mouseover', (ev) => { const k = inEvo(ev.target) ? hitCode(st, ev.target) : st.hover; if (k !== st.hover) { st.hover = k || null; applyHl(st); emitHover(st); } }, opt);
  host.addEventListener('mouseout', (ev) => { const k = inEvo(ev.target) ? hitCode(st, ev.target) : null; if (k && hitCode(st, ev.relatedTarget) !== k && st.hover === k) { st.hover = null; applyHl(st); emitHover(st); } }, opt);
  host.addEventListener('mouseleave', () => {
    if (st.hover) { st.hover = null; applyHl(st); emitHover(st); }
    if (st.cursor != null) applyCursor(st, null, null);
    const card = evoCardEl(st); if (card && !hasRange(st)) { card.hidden = true; card.innerHTML = ''; }
  }, opt);
  window.addEventListener('blur', () => { if (st.hover) { st.hover = null; applyHl(st); emitHover(st); } }, { passive: true, signal: st.ac.signal });

  host.addEventListener('click', (ev) => {
    if (!inEvo(ev.target)) return;
    const act = ev.target.closest?.('[data-act]');
    if (act) {
      const a = act.dataset.act;
      if (a === 'evo-mode') { setMode(st, act.dataset.v); return; }
      if (a === 'evo-dir') { setDir(st, act.dataset.v); return; }
      if (a === 'evo-srt') { setSrt(st, act.dataset.v); return; }
      if (a === 'evo-idx') { toggleIdx(st, act.dataset.code); return; }
      if (a === 'evo-bf') { backfill(st); return; }
      if (a === 'evo-clear') { clearRange(st); return; }
      if (a === 'evo-goto') { gotoBoard(st, act.dataset.goto || act.dataset.code); return; }
    }
    const hit = ev.target.closest?.('.evo-hit');
    if (hit?.dataset.code) togglePin(st, hit.dataset.code);
  }, opt);

  host.addEventListener('contextmenu', (ev) => { if (inEvo(ev.target) && findSvg(ev.target)) ev.preventDefault(); }, opt);
  host.addEventListener('mousedown', (ev) => {
    const svg = (inEvo(ev.target) && ev.button === 2) ? findSvg(ev.target) : null;
    if (!svg) return;
    ev.preventDefault();
    const i = idxAt(st, svg, ev.clientX);
    if (i != null) { st.rangeDrag = true; st.range = { a: i, b: i }; applyRange(st); cardUpdate(st, null, ev); }
  }, opt);
  host.addEventListener('mouseup', (ev) => {
    if (ev.button === 2 && st.rangeDrag) {
      st.rangeDrag = false;
      if (hasRange(st) && Math.abs(st.range.b - st.range.a) < 1) { st.range = null; applyRange(st); emitRange(st); paint(st); }
      else { paint(st); emitRange(st); }
      return;
    }
    if (st.drag) st.drag = null;
  }, opt);
  window.addEventListener('keydown', (ev) => { if (!st.body?.closest?.('[hidden]') && ev.key === 'Escape' && st.range) clearRange(st); }, opt);
}

export function unbind(st) {
  if (!st) return;
  st.alive = false; if (st.bfTimer) { clearInterval(st.bfTimer); st.bfTimer = null; }
  (st.bfTimers || []).forEach(clearTimeout); st.bfTimers = [];
  try { st.ac.abort(); } catch (e) {}
}
