/** intraday 卡 · 指数同屏对比（分时网格）；只读 kline 分时产物，零裸色，原地更新 SVG path。 */
import { esc, num, pct, fmtAmount } from './format.js';
import { injectIndexGridCss } from './indexgrid.css.js';
import * as igKline from './indexgrid_kline.js';
import * as indexAmv from './index_amv.js';
import {
  COLS_DEFAULT, COLS_KEY, CONCURRENCY, MIN_HALF_PCT, MODE_KEY, ORDER_KEY, PRICE_H, SLOT_N, VIEW_W, VOL_H, HERO_PROMOTED,
  amvDotPoint, amvOverlayPath, applyOrder, avgLinePath, buildAmvSlotSeries, buildSeries, cumBySlot, diffAreaPaths, diffSeries, finite, halfSpanOf, lineTonePaths, maskByClose, maxAbsOf, mergeAmvSeries, normalizeCodes, pool, ratioText, volBars,
} from './indexgrid_calc.js';

export {
  SLOT_N, MIN_HALF_PCT, VIEW_W, CONCURRENCY, COLS_DEFAULT, COLS_KEY, MODE_KEY, ORDER_KEY, HERO_PROMOTED,
  buildSeries, buildAmvSlotSeries, mergeAmvSeries, halfSpanOf, lineTonePaths, avgLinePath, volBars, ratioText, diffSeries, maskByClose, maxAbsOf, diffAreaPaths, cumBySlot, applyOrder,
};

const readStore = (k, fb) => { try { const v = localStorage.getItem(k); return v == null ? fb : v; } catch (e) { return fb; } };
const writeStore = (k, v) => { try { localStorage.setItem(k, String(v)); } catch (e) {} };
const readOrder = () => { try { const a = JSON.parse(localStorage.getItem(ORDER_KEY) || 'null'); return Array.isArray(a) ? a.filter((x) => typeof x === 'string') : []; } catch (e) { return []; } };
const abortRef = (st, k) => { if (st[k]) { try { st[k].abort(); } catch (e) {} st[k] = null; } };

export function createState(host, opts) {
  const o = opts || {}, colsRaw = Number(readStore(COLS_KEY, COLS_DEFAULT));
  const rawMode = readStore(MODE_KEY, 'grid');
  const initMode = (rawMode === 'kline' || rawMode === 'amv') ? rawMode : 'grid';
  return {
    host: host || null, api: o.api || null, compactEl: o.compactEl || null, toolHost: o.toolHost || null,
    getSpark: typeof o.getSpark === 'function' ? o.getSpark : null,
    getAmvLive: typeof o.getAmvLive === 'function' ? o.getAmvLive : null,
    getQuotes: typeof o.getQuotes === 'function' ? o.getQuotes : null,
    cols: (colsRaw >= 1 && colsRaw <= 4) ? colsRaw : COLS_DEFAULT, mode: initMode,
    order: readOrder(), codes: [], today: Object.create(null), base: Object.create(null), kBars: Object.create(null),
    amvTrace: Object.create(null), amvTraceDate: '', amvSummary: null,
    kCells: [], kCursor: null, kLoading: false, kAc: null, todayDate: '', baseDate: '', baseLoading: false, clockSeq: 0,
    cells: [], cursors: null, inflight: null, alive: true, dom: {}, raf: 0, note: '', dragTs: null, dropTs: null, dropEl: null, amv: null,
  };
}

const TOOL_HTML = '<span class="ig-tool"><button type="button" class="ig-btn" data-ig-mode="grid">实时分时</button><button type="button" class="ig-btn" data-ig-mode="kline">日K趋势</button><button type="button" class="ig-btn" data-ig-mode="amv">AMV迁移</button>'
  + '<span class="ig-cols-grp"><span class="ig-sep"></span><span>列</span>'
  + [1, 2, 3, 4].map((n) => `<button type="button" class="ig-btn" data-ig-cols="${n}">${n}</button>`).join('') + '</span>'
  + '<span class="ig-amv-bar ig-off"><span class="ig-sep"></span><span class="ig-amv-periods">'
  + indexAmv.AMV_PERIODS.map((n) => `<button type="button" class="ig-btn" data-ig-amv-win="${n}" aria-pressed="${n === indexAmv.AMV_DEFAULT_WIN ? 'true' : 'false'}">${n}天</button>`).join('')
  + '</span><span class="ig-amv-regime"></span></span></span>';

function cellHtml(c) {
  const ts = esc(c.ts), nm = esc(c.name), midY = PRICE_H / 2;
  return `<div class="ig-cell pv-card" data-ctx="stock" data-code="${ts}" data-name="${nm}" draggable="true" title="拖拽可换位置">`
    + `<div class="ig-hd"><span class="ig-name" data-open-kline="${ts}" data-open-name="${nm}" title="${ts} · 点名字开 K 线">${nm}</span><span class="ig-ro"><b>—</b></span></div>`
    + `<div class="ig-plot"><div class="ig-yax"><span></span><span></span><span></span></div><div class="ig-main">`
    + `<svg class="ig-price" viewBox="0 0 ${VIEW_W} ${PRICE_H}" preserveAspectRatio="none" aria-hidden="true">`
    + `<path class="ig-diff-up" d=""></path><path class="ig-diff-down" d=""></path><line class="ig-zero" x1="0" y1="${midY}" x2="${VIEW_W}" y2="${midY}"></line>`
    + `<path class="ig-avg" d=""></path><path class="ig-line-up" d=""></path><path class="ig-line-down" d=""></path><path class="ig-amv-line" d=""></path><circle class="ig-amv-dot" cx="0" cy="0" r="2.6" hidden></circle></svg>`
    + `<svg class="ig-vol" viewBox="0 0 ${VIEW_W} ${VOL_H}" preserveAspectRatio="none" aria-hidden="true"><path class="ig-vup" d=""></path><path class="ig-vdown" d=""></path></svg>`
    + `<span class="ig-cur" aria-hidden="true"></span></div></div>`
    + `<div class="ig-time"><span>09:30</span><span>10:30</span><span>11:30·13:00</span><span>14:00</span><span>15:00</span></div></div>`;
}

function applyMode(st) {
  const isKline = st.mode === 'kline', isAmv = st.mode === 'amv';
  st.dom.grid?.classList.toggle('ig-off', isKline || isAmv);
  if (st.dom.kgrid) { st.dom.kgrid.classList.toggle('ig-off', !isKline); st.dom.kgrid.setAttribute('data-cols', String(st.cols)); }
  st.dom.amvHost?.classList.toggle('ig-off', !isAmv);
  st.dom.note?.classList.toggle('ig-off', isAmv || !st.note);
  st.compactEl?.classList.add('ig-off');
  if (st.dom.tool) {
    st.dom.colsGrp?.classList.toggle('ig-off', isAmv);
    st.dom.amvBar?.classList.toggle('ig-off', !isAmv);
    [['[data-ig-mode]', (b) => b.getAttribute('data-ig-mode') === st.mode],
      ['[data-ig-cols]', (b) => Number(b.getAttribute('data-ig-cols')) === st.cols],
      ['[data-ig-amv-win]', (b) => Number(b.getAttribute('data-ig-amv-win')) === (st.amv?.winN ?? indexAmv.AMV_DEFAULT_WIN)]]
      .forEach(([sel, fn]) => st.dom.tool.querySelectorAll(sel).forEach((b) => b.setAttribute('aria-pressed', fn(b) ? 'true' : 'false')));
  }
  if (isKline) igKline.loadKline(st);
  if (isAmv && st.amv) indexAmv.load(st.amv, false);
}

function setNote(st, text) {
  const t = text || '';
  if (st.dom.note && st.note !== t) { st.note = t; st.dom.note.textContent = t; st.dom.note.classList.toggle('ig-off', st.mode === 'amv' || !t); }
}

function ensureCells(st) {
  if (!st.dom.grid || (st.cells.length === st.codes.length && st.cells.every((c, i) => c.ts === st.codes[i].ts))) return;
  st.dom.grid.innerHTML = st.codes.map(cellHtml).join('');
  st.cells = Array.from(st.dom.grid.querySelectorAll('.ig-cell')).map((el, i) => {
    const q = (s) => el.querySelector(s);
    return {
      ts: st.codes[i].ts, name: st.codes[i].name, el, ro: q('.ig-ro'), cur: q('.ig-cur'), main: q('.ig-main'),
      yax: Array.from(el.querySelectorAll('.ig-yax span')), lup: q('.ig-line-up'), ldown: q('.ig-line-down'), lavg: q('.ig-avg'),
      lamv: q('.ig-amv-line'), damv: q('.ig-amv-dot'), amvMerged: null,
      dup: q('.ig-diff-up'), ddown: q('.ig-diff-down'), vup: q('.ig-vup'), vdown: q('.ig-vdown'), sig: '', roSig: '',
    };
  });
  st.cursors = null;
}

function amvLiveMap(st) {
  const doc = st.getAmvLive?.();
  const map = Object.create(null);
  if (!doc || typeof doc !== 'object') return { date: '', map, asof: '' };
  const date = String(doc.trade_date || doc.asof || '').replace(/\D/g, '').slice(0, 8);
  const asof = String(doc.asof || '');
  (Array.isArray(doc.indices) ? doc.indices : []).forEach((it) => {
    const c = it?.code ? String(it.code).trim().toUpperCase() : '';
    const v = finite(it?.amv_pct);
    if (c && v != null) map[c] = v;
  });
  return { date, map, asof };
}

function slotOfAsof(asof, slotCount) {
  const m = /(\d{2}):(\d{2})/.exec(String(asof || ''));
  if (!m) return Math.max(0, (slotCount || SLOT_N) - 1);
  const mins = Number(m[1]) * 60 + Number(m[2]);
  if (mins <= 570) return 0;
  if (mins <= 690) return mins - 570;
  if (mins < 780) return 120;
  if (mins <= 900) return 120 + (mins - 780);
  return Math.max(0, (slotCount || SLOT_N) - 1);
}

function lookupMergedAmv(merged, at) {
  if (!Array.isArray(merged) || !merged.length) return null;
  if (at == null) {
    for (let i = merged.length - 1; i >= 0; i -= 1) {
      const v = finite(merged[i]);
      if (v != null) return v;
    }
    return null;
  }
  const exact = finite(merged[at]);
  if (exact != null) return exact;
  for (let d = 1; d <= 2; d += 1) {
    if (at - d >= 0 && finite(merged[at - d]) != null) return finite(merged[at - d]);
    if (at + d < merged.length && finite(merged[at + d]) != null) return finite(merged[at + d]);
  }
  return null;
}

function lastMergedPoint(merged) {
  if (!Array.isArray(merged)) return null;
  for (let i = merged.length - 1; i >= 0; i -= 1) {
    const v = finite(merged[i]);
    if (v != null) return { idx: i, val: v };
  }
  return null;
}

function setReadout(st, cell, at, liveAmv) {
  const s = st.today[cell.ts], base = st.base[cell.ts];
  let html = '<b>—</b>';
  if (s?.ok) {
    const isLive = at == null, c = isLive ? s.lastClose : s.close[at];
    if (!isLive && c == null) html = `<b>${esc(s.slots[at] || '')}</b><i>—</i>`;
    else {
      const v = isLive ? s.lastPct : s.pct[at], tone = v > 0 ? 'it-up' : (v < 0 ? 'it-down' : '');
      const bIdx = isLive ? (s.filled > 0 ? s.filled - 1 : 0) : at, cumV = isLive ? s.lastCum : s.cum?.[at];
      const amvShow = isLive ? (liveAmv != null ? liveAmv : lookupMergedAmv(cell.amvMerged, null)) : lookupMergedAmv(cell.amvMerged, at);
      const amvTag = amvShow != null ? `<span class="ig-amv-tag">AMV ${esc(pct(amvShow, 2))}</span>` : '';
      html = (isLive ? `<b>${esc(num(c, 2))}</b>` : `<b>${esc(s.slots[at] || '')}</b><span>${esc(num(c, 2))}</span>`)
        + `<i class="ig-pct ${tone}">${esc(pct(v, 2))}</i>`
        + amvTag
        + (isLive ? `<span class="ig-amt">${esc(fmtAmount(s.lastCum))}</span>` : '')
        + (base ? `<span class="ig-rat">${isLive ? '较昨 ' : ''}${esc(ratioText(cumV, base[bIdx]))}</span>` : '');
    }
  }
  const sig = `${at == null ? 'L' : 'C' + at}|${html}`;
  if (cell.roSig !== sig) { cell.roSig = sig; cell.ro.innerHTML = html; }
}

function applyCursor(st) {
  const at = st.cursors, lv = amvLiveMap(st).map;
  st.cells.forEach((cell) => {
    const s = st.today[cell.ts], on = at != null && !!s?.ok;
    cell.el.classList.toggle('ig-on', on);
    if (on) cell.cur.style.left = (s.slots.length > 1 ? (at * 100) / (s.slots.length - 1) : 0).toFixed(2) + '%';
    setReadout(st, cell, on ? at : null, lv[cell.ts] ?? null);
  });
}

export function paint(st) {
  if (!st?.alive || !st.dom.grid) return;
  ensureCells(st);
  const liveInfo = amvLiveMap(st);
  if (liveInfo.date && st.amvTraceDate && liveInfo.date !== st.amvTraceDate) st.amvTrace = Object.create(null);
  if (liveInfo.date) st.amvTraceDate = liveInfo.date;
  st.cells.forEach((cell) => {
    const s = st.today[cell.ts], ok = !!s?.ok, nSlots = ok ? s.slots.length : SLOT_N;
    const sDate8 = s ? String(s.date || '').replace(/\D/g, '').slice(0, 8) : '';
    const dateMatch = !liveInfo.date || !sDate8 || liveInfo.date === sDate8;
    const amvVal = liveInfo.map[cell.ts] ?? null;
    const curSlot = ok ? Math.max(0, Math.min(nSlots - 1, s.filled > 0 ? s.filled - 1 : slotOfAsof(liveInfo.asof, nSlots))) : slotOfAsof(liveInfo.asof, nSlots);
    const hist = ok ? buildAmvSlotSeries(st.amvSummary, cell.ts, s.slots, sDate8) : null;
    let trace = st.amvTrace[cell.ts];
    if (amvVal != null && ok && dateMatch) {
      if (!Array.isArray(trace) || trace.length !== nSlots) trace = st.amvTrace[cell.ts] = new Array(nSlots).fill(null);
      trace[curSlot] = amvVal;
    }
    const merged = ok ? mergeAmvSeries(hist, trace, nSlots) : null;
    cell.amvMerged = merged;
    const spanArr = (s ? s.pct.concat(s.avg) : []).concat(Array.isArray(merged) ? merged : [], (amvVal != null && dateMatch) ? [amvVal] : []);
    const half = halfSpanOf(spanArr);
    const lp = ok ? lineTonePaths(s.pct, half, PRICE_H) : { up: '', down: '' }, ap = ok ? avgLinePath(s.avg, half, PRICE_H) : '';
    const amvD = (ok && merged) ? amvOverlayPath(merged, half, PRICE_H) : '';
    const lastPt = (ok && merged) ? lastMergedPoint(merged) : null;
    const dot = ok
      ? ((amvVal != null && dateMatch)
        ? amvDotPoint(curSlot, amvVal, half, PRICE_H, nSlots)
        : (lastPt ? amvDotPoint(lastPt.idx, lastPt.val, half, PRICE_H, nSlots) : null))
      : null;
    const bars = ok ? volBars(s.amt, s.close, s.maxAmt, VOL_H) : { up: '', down: '' }, base = st.base[cell.ts];
    const diffs = (ok && base) ? maskByClose(diffSeries(s.cum, base), s.close) : [], dp = diffAreaPaths(diffs, maxAbsOf(diffs), PRICE_H);
    const sig = [s ? s.date : '', s ? s.filled : 0, half, lp.up.length, lp.down.length, ap.length, amvD.length, dot ? `${dot.x.toFixed(1)},${dot.y.toFixed(1)}` : '', bars.up.length, bars.down.length, dp.up.length, dp.down.length].join('|');
    if (sig !== cell.sig) {
      cell.sig = sig;
      [['lup', lp.up], ['ldown', lp.down], ['lavg', ap], ['lamv', amvD], ['dup', dp.up], ['ddown', dp.down], ['vup', bars.up], ['vdown', bars.down]]
        .forEach(([k, d]) => cell[k]?.setAttribute('d', d));
      if (cell.damv) {
        if (dot) { cell.damv.setAttribute('cx', dot.x.toFixed(1)); cell.damv.setAttribute('cy', dot.y.toFixed(1)); cell.damv.removeAttribute('hidden'); }
        else cell.damv.setAttribute('hidden', '');
      }
      const sign = half.toFixed(2);
      [`+${sign}%`, '0.00%', `-${sign}%`].forEach((txt, i) => { cell.yax[i].textContent = txt; });
    }
    setReadout(st, cell, st.cursors, dateMatch ? amvVal : null);
  });
}

function clearDrag(st) {
  st.dropEl?.classList.remove('ig-drop'); st.dropEl = st.dropTs = null;
  if (!st.dragTs) return;
  st.dom.grid?.querySelector('.ig-cell.ig-dragging')?.classList.remove('ig-dragging');
  st.dragTs = null;
}

export function bind(st) {
  if (!st?.host) return;
  injectIndexGridCss();
  const extTool = st.toolHost?.nodeType === 1;
  if (extTool) st.toolHost.insertAdjacentHTML('beforeend', TOOL_HTML);
  st.host.innerHTML = (extTool ? '' : TOOL_HTML) + `<div class="ig-grid" data-cols="${st.cols}"></div><div class="ig-grid ig-kgrid ig-off" data-cols="${st.cols}"></div><div class="ig-amv-host ig-off"></div><div class="ig-note ig-off"></div>`;
  const toolEl = (extTool ? st.toolHost : st.host).querySelector('.ig-tool');
  st.dom = {
    tool: toolEl, colsGrp: toolEl?.querySelector('.ig-cols-grp') || null, amvBar: toolEl?.querySelector('.ig-amv-bar') || null,
    regimeEl: toolEl?.querySelector('.ig-amv-regime') || null,
    grid: st.host.querySelector('.ig-grid:not(.ig-kgrid)'), kgrid: st.host.querySelector('.ig-kgrid'),
    amvHost: st.host.querySelector('.ig-amv-host'), note: st.host.querySelector('.ig-note'),
  };
  st.amv = indexAmv.createState(st.dom.amvHost, { api: st.api, regimeEl: st.dom.regimeEl, getSpark: st.getSpark, getAmvLive: st.getAmvLive, getQuotes: st.getQuotes });
  indexAmv.bind(st.amv);
  st.note = ''; st.kAc = typeof AbortController === 'function' ? new AbortController() : null;
  const sig = st.kAc ? { signal: st.kAc.signal } : undefined;
  const cellOf = (ev) => ev.target?.closest?.('.ig-cell') || null;
  igKline.bindKlineEvents(st, sig);

  st.dom.tool.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t?.closest) return;
    const mb = t.closest('[data-ig-mode]'), cb = t.closest('[data-ig-cols]'), wb = t.closest('[data-ig-amv-win]');
    if (mb) {
      const m = mb.getAttribute('data-ig-mode');
      st.mode = (m === 'kline' || m === 'amv') ? m : 'grid'; writeStore(MODE_KEY, st.mode); applyMode(st);
    } else if (cb) { const n = Number(cb.getAttribute('data-ig-cols')); if (n >= 1 && n <= 4) { st.cols = n; writeStore(COLS_KEY, n); st.dom.grid.setAttribute('data-cols', String(n)); applyMode(st); } }
    else if (wb && st.amv) {
      const n = Number(wb.getAttribute('data-ig-amv-win'));
      if (indexAmv.AMV_PERIODS.includes(n)) {
        st.dom.tool.querySelectorAll('[data-ig-amv-win]').forEach((b) => b.setAttribute('aria-pressed', Number(b.getAttribute('data-ig-amv-win')) === n ? 'true' : 'false'));
        indexAmv.setWindow(st.amv, n);
      }
    }
  }, sig);

  st.dom.grid.addEventListener('pointermove', (ev) => {
    const el = cellOf(ev), cell = el && st.cells.find((c) => c.el === el), rect = cell?.main?.getBoundingClientRect();
    if (!rect || !(rect.width > 0)) return;
    const n = st.today[cell.ts]?.slots.length || SLOT_N;
    const at = Math.round(Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width)) * (n - 1));
    if (at === st.cursors) return;
    st.cursors = at;
    if (st.raf) return;
    const raf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 16);
    st.raf = raf(() => { st.raf = 0; applyCursor(st); });
  }, sig);
  st.dom.grid.addEventListener('pointerleave', () => { if (st.cursors != null) { st.cursors = null; applyCursor(st); } }, sig);

  let unlockedCell = null, suppressClickUntil = 0;
  const markDragClickGuard = () => { suppressClickUntil = Math.max(suppressClickUntil, Date.now() + 250); };
  st.dom.grid.addEventListener('click', (ev) => {
    if (Date.now() < suppressClickUntil) { suppressClickUntil = 0; ev.preventDefault(); ev.stopPropagation(); ev.stopImmediatePropagation?.(); }
  }, { ...sig, capture: true });
  const restoreCellDrag = () => { if (unlockedCell) { unlockedCell.setAttribute('draggable', 'true'); unlockedCell = null; } };
  st.dom.grid.addEventListener('pointerdown', (ev) => {
    restoreCellDrag();
    if (ev.target?.closest?.('.ig-name')) { const c = cellOf(ev); if (c) { unlockedCell = c; c.setAttribute('draggable', 'false'); } }
  }, sig);
  st.dom.grid.addEventListener('pointerup', restoreCellDrag, sig);
  st.dom.grid.addEventListener('pointercancel', restoreCellDrag, sig);

  st.dom.grid.addEventListener('dragstart', (ev) => {
    const cell = cellOf(ev);
    if (!cell || ev.target?.closest?.('.ig-name') || cell.getAttribute('draggable') === 'false') { ev.preventDefault(); restoreCellDrag(); return; }
    st.dragTs = cell.getAttribute('data-code'); cell.classList.add('ig-dragging');
    if (ev.dataTransfer) { ev.dataTransfer.effectAllowed = 'move'; try { ev.dataTransfer.setData('text/plain', st.dragTs || ''); } catch (e) {} }
  }, sig);
  st.dom.grid.addEventListener('dragover', (ev) => {
    const cell = st.dragTs && cellOf(ev);
    if (!cell) return;
    ev.preventDefault(); if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move';
    const ts = cell.getAttribute('data-code');
    if (st.dropTs === ts) return;
    st.dropEl?.classList.remove('ig-drop'); st.dropTs = ts; st.dropEl = cell;
    if (ts !== st.dragTs) cell.classList.add('ig-drop');
  }, sig);
  st.dom.grid.addEventListener('drop', (ev) => {
    if (!st.dragTs) return;
    ev.preventDefault();
    const to = cellOf(ev)?.getAttribute('data-code');
    if (to && to !== st.dragTs) {
      const order = st.codes.map((c) => c.ts), from = order.indexOf(st.dragTs), at = order.indexOf(to);
      if (from >= 0 && at >= 0) {
        order.splice(from, 1); order.splice(at, 0, st.dragTs); st.order = order; writeStore(ORDER_KEY, JSON.stringify(order));
        st.codes = applyOrder(st.codes, st.order); ensureCells(st); paint(st);
        if (st.mode === 'kline') igKline.paintKline(st);
      }
    }
    clearDrag(st);
    markDragClickGuard();
  }, sig);
  st.dom.grid.addEventListener('dragend', () => { const hadDrag = Boolean(st.dragTs); clearDrag(st); if (hadDrag) markDragClickGuard(); }, sig);
  applyMode(st);
}

async function loadBase(st, list) {
  if (st.baseLoading || !st.api || !st.todayDate) return;
  const missing = list.filter((c) => !st.base[c.ts]);
  if (!missing.length && st.baseDate === st.todayDate) return;
  const seq = st.clockSeq || 0; st.baseLoading = true;
  try {
    const rows = await pool(missing, 2, (c) => st.api.get('/api/p/kline/intraday_multi/' + encodeURIComponent(c.ts) + '?days=2').catch(() => null));
    if (!st.alive || (st.clockSeq || 0) !== seq) return;
    rows.forEach((r, i) => {
      const prev = (Array.isArray(r?.days) ? r.days : []).filter((d) => d?.date && String(d.date) !== st.todayDate).pop();
      if (prev?.points?.length) st.base[missing[i].ts] = cumBySlot(prev);
    });
    st.baseDate = st.todayDate;
  } finally { if ((st.clockSeq || 0) === seq) st.baseLoading = false; }
}

export async function load(st, quotes, force = false) {
  if (!st?.alive || !st.api) return;
  st.codes = normalizeCodes(quotes, st.order); ensureCells(st);
  if (st.mode === 'kline') igKline.loadKline(st);
  const pAmv = (st.mode === 'amv' && st.amv) ? indexAmv.load(st.amv, !!force) : null;
  if (!st.codes.length) { paint(st); setNote(st, '行情未就绪（market_quotes 为空），暂无可对比的指数'); if (pAmv) await pAmv; return; }
  if (typeof document !== 'undefined' && document.hidden) { if (pAmv) await pAmv; return; }
  const ac = new AbortController();
  if (st.inflight) st.inflight.abort();
  st.inflight = ac;
  const seq = st.clockSeq || 0, list = st.codes.slice();
  const rows = await pool(list, CONCURRENCY, (c) => st.api.get('/api/p/kline/intraday/' + encodeURIComponent(c.ts)).catch(() => null));
  if (!st.alive || ac.signal.aborted || (st.clockSeq || 0) !== seq) return;
  st.inflight = null;
  let okCount = 0, errCount = 0;
  rows.forEach((r, i) => { const s = r ? buildSeries(r) : null; if (s?.ok) { st.today[list[i].ts] = s; okCount += 1; } else errCount += 1; });
  if (okCount) { const f = list.find((c) => st.today[c.ts]); st.todayDate = f ? st.today[f.ts].date : ''; }
  paint(st);
  setNote(st, errCount ? `${errCount} 个指数分时取数失败（保留上一拍，未编造）` : '');
  if (okCount) loadBase(st, list).then(() => { if (st.alive && !ac.signal.aborted) paint(st); }).catch(() => {});
  if (pAmv) await pAmv;
}

export function unbind(st) {
  if (!st) return;
  st.alive = false; abortRef(st, 'inflight'); abortRef(st, 'kAc');
  if (st.amv) { indexAmv.unbind(st.amv); st.amv = null; }
  st.kCells = []; st.cells = []; st.kCursor = st.cursors = null; st.dom = {};
}

export function setAmvSummary(st, summary) {
  if (!st) return;
  st.amvSummary = summary?.ok ? summary : null;
  (st.cells || []).forEach((c) => { c.sig = ''; c.roSig = ''; });
}

export function resetForClockChange(st, dateChanged) {
  if (!st || !dateChanged) return;
  st.clockSeq = (st.clockSeq || 0) + 1; abortRef(st, 'inflight');
  st.today = Object.create(null); st.base = Object.create(null); st.kBars = Object.create(null);
  st.amvTrace = Object.create(null); st.amvTraceDate = ''; st.amvSummary = null;
  st.todayDate = st.baseDate = ''; st.baseLoading = st.kLoading = false; st.cursors = st.kCursor = null;
  if (st.amv) indexAmv.resetCache(st.amv);
  (st.cells || []).forEach((c) => { c.sig = c.roSig = ''; c.amvMerged = null; }); (st.kCells || []).forEach((c) => { c.sig = ''; });
}

export const syncMode = (st) => { if (st?.alive && st.dom.tool) applyMode(st); };
