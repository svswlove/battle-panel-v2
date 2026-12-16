/** intraday 卡 · 指数同屏对比（分时网格）；只读 kline 分时产物，零裸色，原地更新 SVG path。 */

import { esc, num, pct, fmtAmount } from './format.js';
import { injectIndexGridCss } from './indexgrid.css.js';
import * as igKline from './indexgrid_kline.js';
import {
  COLS_DEFAULT, COLS_KEY, CONCURRENCY, MIN_HALF_PCT, MODE_KEY, ORDER_KEY,
  PRICE_H, SLOT_N, VIEW_W, VOL_H, HERO_PROMOTED, applyOrder, avgLinePath, buildSeries,
  cumBySlot, diffAreaPaths, diffSeries, halfSpanOf, lineTonePaths, maskByClose,
  maxAbsOf, normalizeCodes, pool, ratioText, volBars,
} from './indexgrid_calc.js';

export {
  SLOT_N, MIN_HALF_PCT, VIEW_W, CONCURRENCY, COLS_DEFAULT, COLS_KEY, MODE_KEY, ORDER_KEY,
  HERO_PROMOTED, buildSeries, halfSpanOf, lineTonePaths, avgLinePath, volBars, ratioText,
  diffSeries, maskByClose, maxAbsOf, diffAreaPaths, cumBySlot, applyOrder,
};

const readStore = (k, fb) => { try { const v = localStorage.getItem(k); return v == null ? fb : v; } catch (e) { return fb; } };
const writeStore = (k, v) => { try { localStorage.setItem(k, String(v)); } catch (e) { /* ignore */ } };
const readOrder = () => {
  try { const a = JSON.parse(localStorage.getItem(ORDER_KEY) || 'null'); return Array.isArray(a) ? a.filter((x) => typeof x === 'string') : []; }
  catch (e) { return []; }
};
const abortRef = (st, k) => { if (st[k]) { try { st[k].abort(); } catch (e) { /* ignore */ } st[k] = null; } };

export function createState(host, opts) {
  const o = opts || {}, colsRaw = Number(readStore(COLS_KEY, COLS_DEFAULT));
  return {
    host: host || null, api: o.api || null, compactEl: o.compactEl || null, toolHost: o.toolHost || null,
    cols: (colsRaw >= 1 && colsRaw <= 4) ? colsRaw : COLS_DEFAULT,
    mode: readStore(MODE_KEY, 'grid') === 'kline' ? 'kline' : 'grid',
    order: readOrder(), codes: [],
    today: Object.create(null), base: Object.create(null), kBars: Object.create(null),
    kCells: [], kCursor: null, kLoading: false, kAc: null,
    todayDate: '', baseDate: '', baseLoading: false, clockSeq: 0,
    cells: [], cursors: null, inflight: null, alive: true, dom: {}, raf: 0, note: '',
    dragTs: null, dropTs: null, dropEl: null,
  };
}

const TOOL_HTML = '<span class="ig-tool">'
  + '<button type="button" class="ig-btn" data-ig-mode="grid">实时</button>'
  + '<button type="button" class="ig-btn" data-ig-mode="kline">K线</button>'
  + '<span class="ig-sep"></span><span>列</span>'
  + [1, 2, 3, 4].map((n) => `<button type="button" class="ig-btn" data-ig-cols="${n}">${n}</button>`).join('') + '</span>';

function cellHtml(c) {
  const ts = esc(c.ts), nm = esc(c.name), midY = PRICE_H / 2;
  return `<div class="ig-cell pv-card" data-ctx="stock" data-code="${ts}" data-name="${nm}" draggable="true" title="拖拽可换位置">`
    + `<div class="ig-hd"><span class="ig-name" data-open-kline="${ts}" data-open-name="${nm}" title="${ts} · 点名字开 K 线">${nm}</span>`
    + `<span class="ig-ro"><b>—</b></span></div>`
    + `<div class="ig-plot"><div class="ig-yax"><span></span><span></span><span></span></div><div class="ig-main">`
    + `<svg class="ig-price" viewBox="0 0 ${VIEW_W} ${PRICE_H}" preserveAspectRatio="none" aria-hidden="true">`
    + `<path class="ig-diff-up" d=""></path><path class="ig-diff-down" d=""></path>`
    + `<line class="ig-zero" x1="0" y1="${midY}" x2="${VIEW_W}" y2="${midY}"></line>`
    + `<path class="ig-avg" d=""></path><path class="ig-line-up" d=""></path><path class="ig-line-down" d=""></path></svg>`
    + `<svg class="ig-vol" viewBox="0 0 ${VIEW_W} ${VOL_H}" preserveAspectRatio="none" aria-hidden="true">`
    + `<path class="ig-vup" d=""></path><path class="ig-vdown" d=""></path></svg>`
    + `<span class="ig-cur" aria-hidden="true"></span></div></div>`
    + `<div class="ig-time"><span>09:30</span><span>10:30</span><span>11:30·13:00</span><span>14:00</span><span>15:00</span></div></div>`;
}

function applyMode(st) {
  const isKline = st.mode === 'kline';
  if (st.dom.grid) st.dom.grid.classList.toggle('ig-off', isKline);
  if (st.dom.kgrid) { st.dom.kgrid.classList.toggle('ig-off', !isKline); st.dom.kgrid.setAttribute('data-cols', String(st.cols)); }
  if (st.compactEl) st.compactEl.classList.add('ig-off');
  if (st.dom.tool) {
    [['[data-ig-mode]', (b) => b.getAttribute('data-ig-mode') === st.mode],
      ['[data-ig-cols]', (b) => Number(b.getAttribute('data-ig-cols')) === st.cols]].forEach(([sel, fn]) => {
      st.dom.tool.querySelectorAll(sel).forEach((b) => b.setAttribute('aria-pressed', fn(b) ? 'true' : 'false'));
    });
  }
  if (isKline) igKline.loadKline(st);
}

function setNote(st, text) {
  const t = text || '';
  if (!st.dom.note || st.note === t) return;
  st.note = t; st.dom.note.textContent = t; st.dom.note.classList.toggle('ig-off', !t);
}

function ensureCells(st) {
  if (!st.dom.grid || (st.cells.length === st.codes.length && st.cells.every((c, i) => c.ts === st.codes[i].ts))) return;
  st.dom.grid.innerHTML = st.codes.map(cellHtml).join('');
  st.cells = Array.from(st.dom.grid.querySelectorAll('.ig-cell')).map((el, i) => {
    const q = (s) => el.querySelector(s);
    return {
      ts: st.codes[i].ts, name: st.codes[i].name, el, ro: q('.ig-ro'), cur: q('.ig-cur'), main: q('.ig-main'),
      yax: Array.from(el.querySelectorAll('.ig-yax span')),
      lup: q('.ig-line-up'), ldown: q('.ig-line-down'), lavg: q('.ig-avg'),
      dup: q('.ig-diff-up'), ddown: q('.ig-diff-down'), vup: q('.ig-vup'), vdown: q('.ig-vdown'),
      sig: '', roSig: '',
    };
  });
  st.cursors = null;
}

function setReadout(st, cell, at) {
  const s = st.today[cell.ts], base = st.base[cell.ts];
  let html = '<b>—</b>';
  if (s && s.ok) {
    const isLive = at == null;
    const c = isLive ? s.lastClose : s.close[at];
    if (!isLive && c == null) {
      html = `<b>${esc(s.slots[at] || '')}</b><i>—</i>`;
    } else {
      const v = isLive ? s.lastPct : s.pct[at];
      const tone = v > 0 ? 'it-up' : (v < 0 ? 'it-down' : '');
      const bIdx = isLive ? (s.filled > 0 ? s.filled - 1 : 0) : at;
      const cumV = isLive ? s.lastCum : (s.cum ? s.cum[at] : null);
      html = (isLive ? `<b>${esc(num(c, 2))}</b>` : `<b>${esc(s.slots[at] || '')}</b><span>${esc(num(c, 2))}</span>`)
        + `<i class="ig-pct ${tone}">${esc(pct(v, 2))}</i>`
        + (isLive ? `<span class="ig-amt">${esc(fmtAmount(s.lastCum))}</span>` : '')
        + (base ? `<span class="ig-rat">${isLive ? '较昨 ' : ''}${esc(ratioText(cumV, base[bIdx]))}</span>` : '');
    }
  }
  const sig = (at == null ? 'L' : 'C' + at) + '|' + html;
  if (cell.roSig === sig) return;
  cell.roSig = sig; cell.ro.innerHTML = html;
}

function applyCursor(st) {
  const at = st.cursors;
  st.cells.forEach((cell) => {
    const s = st.today[cell.ts], on = at != null && !!(s && s.ok);
    cell.el.classList.toggle('ig-on', on);
    if (on) cell.cur.style.left = (s.slots.length > 1 ? (at * 100) / (s.slots.length - 1) : 0).toFixed(2) + '%';
    setReadout(st, cell, on ? at : null);
  });
}

export function paint(st) {
  if (!st || !st.alive || !st.dom.grid) return;
  ensureCells(st);
  st.cells.forEach((cell) => {
    const s = st.today[cell.ts], ok = !!(s && s.ok);
    const half = halfSpanOf(s ? s.pct.concat(s.avg) : []);
    const lp = ok ? lineTonePaths(s.pct, half, PRICE_H) : { up: '', down: '' };
    const ap = ok ? avgLinePath(s.avg, half, PRICE_H) : '';
    const bars = ok ? volBars(s.amt, s.close, s.maxAmt, VOL_H) : { up: '', down: '' };
    const base = st.base[cell.ts];
    const diffs = (ok && base) ? maskByClose(diffSeries(s.cum, base), s.close) : [];
    const dp = diffAreaPaths(diffs, maxAbsOf(diffs), PRICE_H);
    const sig = [s ? s.date : '', s ? s.filled : 0, half, lp.up.length, lp.down.length,
      ap.length, bars.up.length, bars.down.length, dp.up.length, dp.down.length].join('|');
    if (sig !== cell.sig) {
      cell.sig = sig;
      [['lup', lp.up], ['ldown', lp.down], ['lavg', ap], ['dup', dp.up], ['ddown', dp.down], ['vup', bars.up], ['vdown', bars.down]]
        .forEach(([k, d]) => { if (cell[k]) cell[k].setAttribute('d', d); });
      const sign = half.toFixed(2);
      [`+${sign}%`, '0.00%', `-${sign}%`].forEach((txt, i) => { cell.yax[i].textContent = txt; });
    }
    setReadout(st, cell, st.cursors);
  });
}

function clearDrag(st) {
  if (st.dropEl) st.dropEl.classList.remove('ig-drop');
  st.dropEl = st.dropTs = null;
  if (!st.dragTs) return;
  const el = st.dom.grid && st.dom.grid.querySelector('.ig-cell.ig-dragging');
  if (el) el.classList.remove('ig-dragging');
  st.dragTs = null;
}

export function bind(st) {
  if (!st || !st.host) return;
  injectIndexGridCss();
  const extTool = !!(st.toolHost && st.toolHost.nodeType === 1);
  if (extTool) st.toolHost.insertAdjacentHTML('beforeend', TOOL_HTML);
  st.host.innerHTML = (extTool ? '' : TOOL_HTML)
    + `<div class="ig-grid" data-cols="${st.cols}"></div>`
    + `<div class="ig-grid ig-kgrid ig-off" data-cols="${st.cols}"></div><div class="ig-note ig-off"></div>`;
  st.dom = {
    tool: (extTool ? st.toolHost : st.host).querySelector('.ig-tool'),
    grid: st.host.querySelector('.ig-grid:not(.ig-kgrid)'),
    kgrid: st.host.querySelector('.ig-kgrid'), note: st.host.querySelector('.ig-note'),
  };
  st.note = '';
  st.kAc = typeof AbortController === 'function' ? new AbortController() : null;
  const sig = st.kAc ? { signal: st.kAc.signal } : undefined;
  const cellOf = (ev) => (ev.target && ev.target.closest ? ev.target.closest('.ig-cell') : null);
  igKline.bindKlineEvents(st, sig);

  st.dom.tool.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const mb = t.closest('[data-ig-mode]'), cb = t.closest('[data-ig-cols]');
    if (mb) { st.mode = mb.getAttribute('data-ig-mode') === 'kline' ? 'kline' : 'grid'; writeStore(MODE_KEY, st.mode); applyMode(st); }
    else if (cb) {
      const n = Number(cb.getAttribute('data-ig-cols'));
      if (n >= 1 && n <= 4) { st.cols = n; writeStore(COLS_KEY, n); st.dom.grid.setAttribute('data-cols', String(n)); applyMode(st); }
    }
  }, sig);

  st.dom.grid.addEventListener('pointermove', (ev) => {
    const el = cellOf(ev), cell = el && st.cells.find((c) => c.el === el);
    const rect = cell && cell.main && cell.main.getBoundingClientRect();
    if (!rect || !(rect.width > 0)) return;
    const n = (st.today[cell.ts] && st.today[cell.ts].slots.length) || SLOT_N;
    const at = Math.round(Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width)) * (n - 1));
    if (at === st.cursors) return;
    st.cursors = at;
    if (st.raf) return;
    const raf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 16);
    st.raf = raf(() => { st.raf = 0; applyCursor(st); });
  }, sig);
  st.dom.grid.addEventListener('pointerleave', () => { if (st.cursors != null) { st.cursors = null; applyCursor(st); } }, sig);

  st.dom.grid.addEventListener('dragstart', (ev) => {
    const cell = cellOf(ev);
    if (!cell) { ev.preventDefault(); return; }
    st.dragTs = cell.getAttribute('data-code'); cell.classList.add('ig-dragging');
    if (ev.dataTransfer) { ev.dataTransfer.effectAllowed = 'move'; try { ev.dataTransfer.setData('text/plain', st.dragTs || ''); } catch (e) { /* ignore */ } }
  }, sig);
  st.dom.grid.addEventListener('dragover', (ev) => {
    const cell = st.dragTs && cellOf(ev);
    if (!cell) return;
    ev.preventDefault();
    if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move';
    const ts = cell.getAttribute('data-code');
    if (st.dropTs === ts) return;
    if (st.dropEl) st.dropEl.classList.remove('ig-drop');
    st.dropTs = ts; st.dropEl = cell;
    if (ts !== st.dragTs) cell.classList.add('ig-drop');
  }, sig);
  st.dom.grid.addEventListener('drop', (ev) => {
    if (!st.dragTs) return;
    ev.preventDefault();
    const cell = cellOf(ev), to = cell && cell.getAttribute('data-code');
    if (to && to !== st.dragTs) {
      const order = st.codes.map((c) => c.ts), from = order.indexOf(st.dragTs), at = order.indexOf(to);
      if (from >= 0 && at >= 0) {
        order.splice(from, 1); order.splice(at, 0, st.dragTs);
        st.order = order; writeStore(ORDER_KEY, JSON.stringify(order));
        st.codes = applyOrder(st.codes, st.order);
        ensureCells(st); paint(st);
        if (st.mode === 'kline') igKline.paintKline(st);
      }
    }
    clearDrag(st);
  }, sig);
  st.dom.grid.addEventListener('dragend', () => clearDrag(st), sig);
  applyMode(st);
}

async function loadBase(st, list) {
  if (st.baseLoading || !st.api || !st.todayDate) return;
  const missing = list.filter((c) => !st.base[c.ts]);
  if (!missing.length && st.baseDate === st.todayDate) return;
  const seq = st.clockSeq || 0;
  st.baseLoading = true;
  try {
    const rows = await pool(missing, 2, (c) => st.api.get(
      '/api/p/kline/intraday_multi/' + encodeURIComponent(c.ts) + '?days=2').catch(() => null));
    if (!st.alive || (st.clockSeq || 0) !== seq) return;
    rows.forEach((r, i) => {
      const prev = ((r && Array.isArray(r.days)) ? r.days : []).filter((d) => d && d.date && String(d.date) !== st.todayDate).pop();
      if (prev && Array.isArray(prev.points) && prev.points.length) st.base[missing[i].ts] = cumBySlot(prev);
    });
    st.baseDate = st.todayDate;
  } finally { if ((st.clockSeq || 0) === seq) st.baseLoading = false; }
}

export async function load(st, quotes) {
  if (!st || !st.alive || !st.api) return;
  st.codes = normalizeCodes(quotes, st.order);
  ensureCells(st);
  if (st.mode === 'kline') igKline.loadKline(st);
  if (!st.codes.length) { paint(st); setNote(st, '行情未就绪（market_quotes 为空），暂无可对比的指数'); return; }
  if (typeof document !== 'undefined' && document.hidden) return;
  const ac = new AbortController();
  if (st.inflight) st.inflight.abort();
  st.inflight = ac;
  const seq = st.clockSeq || 0, list = st.codes.slice();
  const rows = await pool(list, CONCURRENCY, (c) => st.api.get('/api/p/kline/intraday/' + encodeURIComponent(c.ts)).catch(() => null));
  if (!st.alive || ac.signal.aborted || (st.clockSeq || 0) !== seq) return;
  st.inflight = null;
  let okCount = 0, errCount = 0;
  rows.forEach((r, i) => {
    const s = r ? buildSeries(r) : null;
    if (s && s.ok) { st.today[list[i].ts] = s; okCount += 1; } else { errCount += 1; }
  });
  if (okCount) { const f = list.find((c) => st.today[c.ts]); st.todayDate = f ? st.today[f.ts].date : ''; }
  paint(st);
  setNote(st, errCount ? `${errCount} 个指数分时取数失败（保留上一拍，未编造）` : '');
  if (okCount) loadBase(st, list).then(() => { if (st.alive && !ac.signal.aborted) paint(st); }).catch(() => {});
}

export function unbind(st) {
  if (!st) return;
  st.alive = false;
  abortRef(st, 'inflight'); abortRef(st, 'kAc');
  st.kCells = []; st.cells = []; st.kCursor = st.cursors = null; st.dom = {};
}

export function resetForClockChange(st, dateChanged) {
  if (!st || !dateChanged) return;
  st.clockSeq = (st.clockSeq || 0) + 1;
  abortRef(st, 'inflight');
  st.today = Object.create(null); st.base = Object.create(null); st.kBars = Object.create(null);
  st.todayDate = st.baseDate = ''; st.baseLoading = st.kLoading = false; st.cursors = st.kCursor = null;
  (st.cells || []).forEach((c) => { c.sig = c.roSig = ''; });
  (st.kCells || []).forEach((c) => { c.sig = ''; });
}

export const syncMode = (st) => { if (st && st.alive && st.dom.tool) applyMode(st); };
