/** K线 v2 · 多股并列对比视图 + 高分屏迷你蜡烛画布。 */
import { CMP_PAD, CONCURRENCY, GRID_MAX_COLS, GRID_MAX_ROWS, SORTS, alignFromRight, buildIntradayIndex, candlePct, comboCellAt, comboLabel, comboOf, comboRect, dedupCodes, esc, finite, formatDateLabel, indexFromX, latestGate, normalizeCombo, normalizePeriod, pool, readCap, readCols, readPeriod, readSort, sortCodes, tiUnsupportedReason, toChartBars, writeCap, writeCols, writePeriod, writeSort, xForIndex, zoomView } from '../compare_model.js?v=0.9.72';
import { fmt as fmtNum, fmtPct, rafRun, rafStop, readPalette, watchTheme, withCanvasAlpha } from './theme.js?v=0.9.72';
import { buildIntradayVolSeries, computeVolDiff, isTradingHours, ratioText, sharedCache } from './data_cache.js?v=0.9.72';
import { paintIntradayCanvas } from './chart_intraday.js?v=0.9.72';
import { isStockCode } from './store.js?v=0.9.72';
import { createLatestRunner } from './host_addons.js?v=0.9.72';

const DEFAULT_SPAN = 60, CANDLE_LIMIT = 240, LIVE_MS = 30000, MIN_PERIODS = [['m60', '60分'], ['m30', '30分'], ['m15', '15分'], ['m5', '5分']];
const PRESETS = [[2, 2], [2, 3], [3, 3], [3, 4], [4, 4]], V2_SORTS = [...SORTS, { key: 'score_desc', label: 'v6打分↓' }];
const toneCls = (v) => { const n = finite(v); return (!n) ? '' : (n > 0 ? 'is-up' : 'is-down'); };
const shortCode = (c) => { const s = String(c || '').trim().toUpperCase(); return /^\d{6}\.(SH|SZ|BJ)$/.test(s) ? s.slice(0, 6) : s; };
const validAvg = (c, a) => { const v = finite(a); return (v > 0 && c > 0 && v >= c * 0.5 && v <= c * 2) ? v : null; };
const normCmpPeriod = (p, fb) => normalizePeriod(p === 't5' ? 'intraday' : (p === 'm1' ? 'm5' : p), fb);
const clearCv = (cv) => { const g = cv?.getContext?.('2d'); if (g) { g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, cv.width, cv.height); } };
const hline = (ctx, x1, x2, y) => { ctx.beginPath(); ctx.moveTo(x1, y); ctx.lineTo(x2, y); ctx.stroke(); };

export function paintMiniCandleCanvas(canvas, bars, opts) {
  if (!canvas?.getContext) return null;
  const o = opts || {}, pal = o.palette || readPalette(o.doc), dpr = finite(o.dpr) || (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
  const W = finite(o.width) || canvas.clientWidth || canvas.width || 300, H = finite(o.height) || canvas.clientHeight || canvas.height || 180;
  if (!(W > 0 && H > 0)) return null;
  if (canvas.width !== Math.round(W * dpr)) canvas.width = Math.round(W * dpr);
  if (canvas.height !== Math.round(H * dpr)) canvas.height = Math.round(H * dpr);
  const ctx = canvas.getContext('2d'); if (!ctx) return null;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
  const list = Array.isArray(bars) ? bars : [], n = list.length; if (!n) return null;
  const padL = Number(o.padL ?? o.pad ?? CMP_PAD), padR = Number(o.padR ?? o.pad ?? CMP_PAD), padT = 8, padB = 4, showVol = o.volume !== false && H >= 88;
  const volH = showVol ? Math.max(16, Math.round((H - padT - padB) * 0.20)) : 0, volGap = showVol ? 4 : 0;
  const priceTop = padT, priceH = Math.max(24, H - padT - padB - volH - volGap), priceBot = priceTop + priceH, volTop = priceBot + volGap;
  let lo = Infinity, hi = -Infinity, barLo = Infinity, barHi = -Infinity, maxAmt = 0, maxVol = 0;
  for (const b of list) {
    if (!b) continue;
    for (const v of [finite(b.open), finite(b.high), finite(b.low), finite(b.close)]) if (v !== null) { barLo = Math.min(barLo, v); barHi = Math.max(barHi, v); lo = Math.min(lo, v); hi = Math.max(hi, v); }
    for (const v of [finite(b.yellow), finite(b.white)]) if (v > 0) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    maxAmt = Math.max(maxAmt, finite(b.amount) || 0); maxVol = Math.max(maxVol, finite(b.volume) || 0);
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
  const padSpan = Math.max(1e-6, hi - lo) * 0.06; lo -= padSpan; hi += padSpan;
  const span = hi - lo, innerW = Math.max(1, W - padL - padR), bw = Math.max(1.2, Math.min(8, (innerW / Math.max(n, 1)) * 0.64));
  const xAt = (i) => xForIndex(i, n, padL, W - padR), yOf = (v) => priceTop + ((hi - v) / span) * priceH;
  withCanvasAlpha(ctx, 0.65, () => { ctx.strokeStyle = pal.grid; ctx.lineWidth = 1; for (let k = 1; k <= 3; k += 1) hline(ctx, padL, W - padR, Math.round(priceTop + (priceH * k) / 4) + 0.5); });
  if (Array.isArray(o.states) && o.states.length === n) {
    const step = n > 1 ? innerW / (n - 1) : innerW;
    o.states.forEach((st, i) => { if (st) { ctx.fillStyle = (st === '多' || st === '偏多') ? pal.upBg : pal.downBg; ctx.fillRect(Math.max(padL, xAt(i) - step * 0.5), priceTop, Math.max(1, step), priceH); } });
  }
  if (showVol) {
    withCanvasAlpha(ctx, 0.55, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; hline(ctx, padL, W - padR, Math.round(volTop - 2) + 0.5); });
    const useAmt = maxAmt > 0, maxV = useAmt ? maxAmt : maxVol;
    if (maxV > 0) list.forEach((b, i) => {
      const v = b ? Math.max(0, finite(useAmt ? b.amount : b.volume) || 0) : 0; if (!(v > 0)) return;
      const up = finite(b.close) >= (finite(b.open) ?? finite(b.close)), bh = Math.max(1, (v / maxV) * volH);
      withCanvasAlpha(ctx, 0.72, () => { ctx.fillStyle = up ? pal.up : pal.down; ctx.fillRect(xAt(i) - bw * 0.5, volTop + volH - bh, bw, bh); });
    });
  }
  list.forEach((b, i) => {
    if (!b) return;
    const ov = finite(b.open), cv = finite(b.close), hv = finite(b.high), lv = finite(b.low); if (ov === null || cv === null || hv === null || lv === null) return;
    const up = cv >= ov, col = up ? pal.up : pal.down, x = xAt(i), yHi = yOf(hv), yLo = yOf(lv), yO = yOf(ov), yC = yOf(cv), top = Math.min(yO, yC), hgt = Math.max(1, Math.abs(yC - yO));
    ctx.strokeStyle = col; ctx.lineWidth = 1;
    if (up && bw >= 2.6 && hgt >= 2.4) {
      ctx.beginPath(); if (yHi < top) { ctx.moveTo(x, yHi); ctx.lineTo(x, top); } if (yLo > top + hgt) { ctx.moveTo(x, top + hgt); ctx.lineTo(x, yLo); }
      ctx.stroke(); ctx.strokeRect(x - bw * 0.5 + 0.5, top + 0.5, Math.max(1, bw - 1), Math.max(1, hgt - 1));
    } else { ctx.beginPath(); ctx.moveTo(x, yHi); ctx.lineTo(x, yLo); ctx.stroke(); ctx.fillStyle = col; ctx.fillRect(x - bw * 0.5, top, bw, hgt); }
  });
  const drawLine = (key, col, lw, alpha) => withCanvasAlpha(ctx, alpha, () => {
    ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.lineJoin = 'round'; ctx.beginPath(); let on = false;
    list.forEach((b, i) => { const v = finite(b?.[key]); if (!(v > 0)) { on = false; return; } if (!on) { ctx.moveTo(xAt(i), yOf(v)); on = true; } else ctx.lineTo(xAt(i), yOf(v)); });
    ctx.stroke();
  });
  drawLine('white', pal.fg, 1.0, 0.85); drawLine('yellow', pal.warn, 1.15, 0.92);
  if (Number.isFinite(barHi) && Number.isFinite(barLo)) withCanvasAlpha(ctx, 0.72, () => { ctx.fillStyle = pal.dim; ctx.font = '10px sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(barHi.toFixed(2), padL + 2, priceTop + 1); ctx.textBaseline = 'bottom'; ctx.fillText(barLo.toFixed(2), padL + 2, priceBot - 1); });
  const curIdx = finite(o.cursorIdx);
  if (curIdx !== null && curIdx >= 0 && curIdx < n) { const cx = xAt(Math.round(curIdx)); ctx.save(); ctx.setLineDash([3, 3]); withCanvasAlpha(ctx, 0.65, () => { ctx.strokeStyle = pal.dim; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(cx, priceTop); ctx.lineTo(cx, showVol ? (volTop + volH) : priceBot); ctx.stroke(); }); ctx.restore(); }
  return { padL, padR, plotW: W, n, lo, hi, priceH, volH };
}

function visibleSlice(bars, view) {
  const arr = Array.isArray(bars) ? bars : [], n = arr.length, span = view?.span ? Math.max(1, Math.min(view.span, n)) : Math.min(DEFAULT_SPAN, n);
  const off = Math.max(0, Math.min(view?.offset || 0, Math.max(0, n - span))), end = Math.max(1, n - off), start = Math.max(0, end - span);
  return { bars: arr.slice(start, end), start, end };
}

async function fetchFallbackPool(source) {
  const load = async (url, stockOnly) => { const r = await fetch(url, { cache: 'no-store' }); if (!r.ok) return []; const j = await r.json(); return (j?.items || []).filter((x) => x?.code && (!stockOnly || x.kind === 'stock')).map((x) => ({ code: x.code, name: x.name || '' })); };
  if (source === 'selection') return load('/api/selection_pool', false).catch(() => []);
  const wl = await load('/api/watchlist.json', true).catch(() => []);
  if (wl.length >= 2 || source === 'watchlist') return wl;
  const sel = await load('/api/selection_pool', false).catch(() => []); return sel.length ? sel : wl;
}

export function createCompareView(stageEl, store, cacheArg, callbacks) {
  const cache = cacheArg || sharedCache, cb = callbacks || {};
  const doc = stageEl?.ownerDocument || (typeof document !== 'undefined' ? document : null), win = doc?.defaultView || (typeof window !== 'undefined' ? window : null);
  let mounted = false, rootEl = null, barEl = null, gridEl = null, progEl = null, popEl = null;
  let allCodes = [], orderedCodes = [], pageCodes = [], cells = [], cols = readCols(), cap = readCap(), period = readPeriod(), lastCandle = period === 'intraday' ? 'd' : period;
  let sort = readSort(), noRiskOnly = false, page = 0, focusCode = '', localVolDiff = true, quoteMap = null, scoreOff = false, watchSet = new Set(), watchLoaded = false;
  let view = { span: DEFAULT_SPAN, offset: 0 }, cursor = null, drag = null, suppressClick = false, dragCode = null, dropEl = null, activePop = '', sourceNote = '', syncText = '';
  let gate = latestGate(), baseGate = latestGate(), rafId = 0, liveTimer = 0, resizeTimer = 0, unsubTheme = null, unsubStore = null, ro = null, onKey = null, onDocDown = null, simRunner = null, onSimClock = null;
  let comboAnchor = { r: 1, c: 1 }, comboCur = { r: 2, c: 3 }, comboDrag = false;
  const scoreMap = Object.create(null);
  const isReplayNow = () => !!win?.__v2SimShell?.isReplay?.(), stGet = () => store?.get?.() || null;
  const isVolDiffOn = () => { const s = stGet(); return s ? s.volDiffOn !== false : localVolDiff; };
  const volDiffBase = () => (stGet()?.volDiffBase === 'ma5' ? 'ma5' : 'prev');
  const toast = (m, k) => cb.onToast?.(m, k || 'ok');
  const setBusy = (on) => { progEl?.classList.toggle('is-busy', !!on); barEl?.querySelector('[data-cmp-refresh]')?.classList.toggle('is-spin', !!on); cb.onProgress?.(!!on); };
  const closePopovers = () => { activePop = ''; comboDrag = false; popEl?.parentNode?.removeChild(popEl); popEl = null; barEl?.querySelectorAll('[aria-expanded="true"]').forEach((b) => b.setAttribute('aria-expanded', 'false')); };
  const isPopoverOpen = () => !!activePop && !!popEl;
  function openPopover(kind, anchorEl, html, bindFn) {
    if (activePop === kind) { closePopovers(); return; }
    closePopovers(); if (!doc || !anchorEl) return;
    activePop = kind; anchorEl.setAttribute('aria-expanded', 'true');
    popEl = Object.assign(doc.createElement('div'), { className: 'klv2-pop', innerHTML: html }); popEl.dataset.cmpPop = kind; doc.body.appendChild(popEl);
    const ar = anchorEl.getBoundingClientRect(), pr = popEl.getBoundingClientRect(), vw = win?.innerWidth || 1280, vh = win?.innerHeight || 800;
    popEl.style.left = `${Math.max(8, Math.min(ar.left, vw - pr.width - 8))}px`;
    popEl.style.top = `${(ar.bottom + pr.height + 8 <= vh) ? (ar.bottom + 4) : Math.max(8, ar.top - pr.height - 4)}px`;
    bindFn?.(popEl);
  }
  const openMenuPop = (kind, anchorEl, rows, curKey, onPick) => openPopover(
    kind, anchorEl, rows.map(([k, lb]) => `<div class="klv2-pop-row${k === curKey ? ' is-on' : ''}" data-pk="${esc(k)}">${esc(lb)}</div>`).join(''),
    (pop) => pop.addEventListener('click', (ev) => { const r = ev.target?.closest?.('[data-pk]'); if (r) { closePopovers(); onPick(r.dataset.pk); } }),
  );
  const hasHardAlert = (code) => !!scoreMap[shortCode(code)]?.hit?.[2]?.some((a) => Array.isArray(a) && a[0] === 'bad');
  const scoreValOf = (code) => finite(scoreMap[shortCode(code)]?.hit?.[5]);

  function renderToolbar() {
    if (!barEl) return;
    const k = comboOf(cols, cap), total = orderedCodes.length, totalPages = Math.max(1, Math.ceil(total / Math.max(1, k.n))), curPg = Math.min(page, totalPages - 1);
    const minHit = MIN_PERIODS.find((m) => m[0] === period), sortObj = V2_SORTS.find((s) => s.key === sort) || V2_SORTS[0];
    const zoomTxt = (period !== 'intraday' && (view.span !== DEFAULT_SPAN || view.offset > 0)) ? `近${view.span}根${view.offset ? ` · -${view.offset}` : ''} · 双击复位` : '';
    barEl.innerHTML = `<button type="button" class="klv2-hbtn" data-cmp-combo="1" aria-haspopup="true" aria-expanded="false">${esc(comboLabel(k.rows, k.cols))} ▾</button><span class="klv2-hsep"></span>`
      + `<div class="klv2-seg" role="group" aria-label="对比周期">${[['intraday', '分时'], ['d', '日线'], ['w', '周线']].map(([pk, lb]) => `<button type="button" class="klv2-seg-btn${period === pk ? ' is-on' : ''}" data-cmp-p="${pk}">${lb}</button>`).join('')}`
      + `<button type="button" class="klv2-seg-btn${minHit ? ' is-on' : ''}" data-cmp-min="1" aria-haspopup="true" aria-expanded="false">${esc(minHit ? minHit[1] : '15分')} ▾</button></div><span class="klv2-hsep"></span>`
      + `<button type="button" class="klv2-hbtn" data-cmp-sort="1" aria-haspopup="true" aria-expanded="false">排序: ${esc(sortObj.label)} ▾</button>`
      + `<button type="button" class="klv2-hbtn${noRiskOnly ? ' is-on' : ''}" data-cmp-norisk="1" aria-pressed="${noRiskOnly}">仅看无雷</button>`
      + (period === 'intraday' ? `<button type="button" class="klv2-hbtn${isVolDiffOn() ? ' is-on' : ''}" data-cmp-voldiff="1" aria-pressed="${isVolDiffOn()}">量比底</button>` : '')
      + (zoomTxt ? `<span class="klv2-list-cnt">${esc(zoomTxt)}</span>` : '') + (sourceNote ? `<span class="klv2-list-cnt">${esc(sourceNote)}</span>` : '')
      + `<span class="klv2-hspacer"></span><button type="button" class="klv2-mini-btn" data-cmp-src="1" aria-haspopup="true" aria-expanded="false">股池 ▾</button>`
      + `<div class="klv2-cmp-pager"><button type="button" class="klv2-cmp-pgbtn" data-cmp-pg="-1"${curPg <= 0 ? ' disabled' : ''} title="上一页 (↑ / PgUp)">‹</button><span>${curPg + 1}/${totalPages}</span>`
      + `<button type="button" class="klv2-cmp-pgbtn" data-cmp-pg="1"${curPg >= totalPages - 1 ? ' disabled' : ''} title="下一页 (↓ / PgDn)">›</button><span>${pageCodes.length}/${total}只</span></div>`
      + `<button type="button" class="klv2-icon-btn" data-cmp-refresh="1" title="${esc(syncText || '刷新当前页')}">↻</button>`;
  }

  const syncStars = () => cells.forEach((c) => { if (c.starBtn) { const on = watchSet.has(c.code); c.starBtn.classList.toggle('is-on', on); c.starBtn.textContent = on ? '★' : '☆'; } });
  const syncScores = () => cells.forEach((c) => {
    const hit = scoreMap[shortCode(c.code)]?.hit, bad = !!hit?.[2]?.some((a) => Array.isArray(a) && a[0] === 'bad');
    c.el.classList.toggle('is-risk', bad); if (!c.badgeEl) return;
    if (!hit) { c.badgeEl.hidden = true; return; }
    const sc = finite(hit[5]), gr = hit[6] ? String(hit[6]).trim().toUpperCase() : '';
    c.badgeEl.classList.toggle('is-bad', bad); c.badgeEl.innerHTML = `<span role="button">${esc(bad ? `雷${sc != null ? ` ${Math.round(sc)}` : ''}` : `${sc != null ? Math.round(sc) : '—'}${gr ? ` ${gr}` : ''}`)}</span>`; c.badgeEl.hidden = false;
  });
  async function ensureWatchSet() {
    if (win?.__watchSet instanceof Set && win.__watchSet.size) { watchSet = new Set(win.__watchSet); syncStars(); }
    if (watchLoaded) return; watchLoaded = true;
    try {
      const r = await fetch('/api/watchlist.json', { cache: 'no-store' }); if (!r.ok) return;
      watchSet = new Set(((await r.json())?.items || []).filter((x) => x?.kind === 'stock' && x.code).map((x) => String(x.code).toUpperCase()));
      if (win) win.__watchSet = watchSet; if (mounted) syncStars();
    } catch (e) {}
  }
  async function loadBatchScores(list) {
    if (scoreOff || !cache?.getBatchScores) return;
    const codes = (list || []).map((x) => x.code).filter(isStockCode); if (!codes.length) return;
    try {
      const data = await cache.getBatchScores(codes, { scope: 'compare' }); if (!mounted || !data?.map) return;
      Object.entries(data.map).forEach(([c6, hit]) => { scoreMap[c6] = { hit, card: data.cards?.[c6] || null, asof: data.asof || '' }; });
      syncScores();
    } catch (err) { if (Number(err?.status) === 404) scoreOff = true; }
  }

  function renderReadout(c, idx) {
    const d = c.data;
    if (!c.ready || !d) { if (c.qSig !== 'E') { c.qSig = 'E'; c.pxEl.textContent = '—'; c.pctEl.textContent = '—'; c.pctEl.className = 'klv2-cmp-pct'; c.roEl.hidden = true; } return; }
    let px = '—', pctStr = '—', tone = '', roTxt = '';
    if (d.kind === 'daily') {
      const bars = c.viewBars?.length ? c.viewBars : d.bars, isCur = idx !== null;
      if (isCur && (idx < 0 || idx >= bars.length)) { pctStr = '超界'; roTxt = '无K线数据'; }
      else { const at = isCur ? idx : bars.length - 1, b = bars[at], pc = candlePct(bars, at); px = fmtNum(b.close); pctStr = fmtPct(pc); tone = toneCls(pc); roTxt = `${formatDateLabel(b.date)} 开${fmtNum(b.open)} 高${fmtNum(b.high)} 低${fmtNum(b.low)}`; }
    } else {
      const info = d.idx, pre = info.pre, isCur = idx !== null, vd = c.volDiff, tag = volDiffBase() === 'ma5' ? '较5日' : '较昨';
      const pt = isCur ? (idx >= 0 && idx < info.bySlot.length ? info.bySlot[idx] : null) : info.lastPoint, lbl = isCur ? (info.slots[idx] || pt?.t || '—') : (pt?.t || '最新');
      if (!pt || finite(pt.close) === null) {
        if (!isCur && info.lastAuction && finite(info.lastAuction.price) !== null) {
          const cl = Number(info.lastAuction.price), pc = pre > 0 ? (cl / pre - 1) * 100 : null;
          px = fmtNum(cl); pctStr = fmtPct(pc); tone = toneCls(pc); roTxt = `竞价 ${String(info.lastAuction.t || '').slice(-8)}`;
        } else roTxt = `${lbl} 无成交`;
      } else {
        const cl = Number(pt.close), pc = pre > 0 ? (cl / pre - 1) * 100 : finite(d.d?.pct), av = validAvg(cl, pt.avg);
        px = fmtNum(cl); pctStr = fmtPct(pc); tone = toneCls(pc);
        const slot = isCur ? idx : (vd ? vd.lastIdx : -1), rt = (vd?.valid && slot >= 0 && vd.cum && vd.base) ? ratioText(vd.cum[slot], vd.base[slot]) : '';
        roTxt = `${lbl}${av ? ` · 均${fmtNum(av)}` : ''}${rt && rt !== '—' ? ` · ${tag}${rt}` : ''}`;
      }
    }
    const sig = `${idx === null ? 'L' : idx}|${px}|${pctStr}|${tone}|${roTxt}`; if (c.qSig === sig) return;
    c.qSig = sig; c.pxEl.textContent = px; c.pxEl.className = `klv2-cmp-px${tone ? ` ${tone}` : ''}`;
    c.pctEl.textContent = pctStr; c.pctEl.className = `klv2-cmp-pct${tone ? ` ${tone}` : ''}`;
    c.roEl.textContent = roTxt; c.roEl.hidden = !roTxt;
  }
  const setMsg = (c, text, toDaily) => { if (!c.msgEl) return; c.msgEl.hidden = !text; c.msgEl.innerHTML = text ? `<span>${esc(text)}</span>${toDaily ? '<button type="button" class="klv2-mini-btn" data-cmp-to-daily="1">切至日线</button>' : ''}` : ''; };
  const clearCell = (c, msg, toDaily) => { c.ready = false; c.data = null; c.volDiff = null; clearCv(c.canvas); if (c.timeEl) c.timeEl.hidden = true; renderReadout(c, null); setMsg(c, msg, toDaily); };
  function paintCell(c) {
    if (!c.ready || !c.data) { clearCv(c.canvas); c.viewBars = null; return; }
    const w = c.canvas.clientWidth, h = c.canvas.clientHeight; if (!(w > 0 && h > 0)) return;
    const k = comboOf(cols, cap), pal = readPalette(doc); c.plotW = w;
    if (c.data.kind === 'intraday') {
      c.viewBars = null;
      const res = paintIntradayCanvas(c.canvas, c.data.d, { doc, palette: pal, compact: true, showTimeAxis: k.rows < 4, volDiff: c.volDiff || null, volDiffOn: isVolDiffOn() });
      if (res?.layout) { c.padL = res.layout.mainRect.x; c.padR = res.layout.w - (res.layout.mainRect.x + res.layout.mainRect.w); c.n = res.layout.totalSlots; }
      if (c.timeEl) c.timeEl.hidden = true;
    } else {
      const vs = visibleSlice(c.data.bars, view); c.viewBars = vs.bars; c.n = vs.bars.length;
      const res = paintMiniCandleCanvas(c.canvas, vs.bars, { doc, palette: pal, pad: CMP_PAD });
      c.padL = res ? res.padL : CMP_PAD; c.padR = res ? res.padR : CMP_PAD;
      if (c.timeEl) {
        c.timeEl.hidden = vs.bars.length < 2;
        if (vs.bars.length >= 2) c.timeEl.innerHTML = [0, Math.floor(vs.bars.length / 2), vs.bars.length - 1].map((i) => `<span>${esc(formatDateLabel(vs.bars[i].date))}</span>`).join('');
      }
    }
  }
  function applyCursor() {
    cells.forEach((c) => {
      if (!cursor || !c.ready || !(c.n > 0)) { c.el.classList.remove('is-cur'); renderReadout(c, null); return; }
      const j = alignFromRight(cursor.refIdx, cursor.refN, c.n); if (j === null) { c.el.classList.remove('is-cur'); renderReadout(c, -1); return; }
      const w = c.plotW || c.canvas.clientWidth;
      if (w > c.padL + c.padR) { c.curEl.style.left = `${xForIndex(j, c.n, c.padL, w - c.padR).toFixed(1)}px`; c.el.classList.add('is-cur'); } else c.el.classList.remove('is-cur');
      renderReadout(c, j);
    });
  }
  const clearCursor = () => { rafStop(rafId); rafId = 0; if (cursor) { cursor = null; applyCursor(); } };
  const redrawAll = () => { if (!mounted) return; cells.forEach((c) => { if (c.ready) paintCell(c); }); if (cursor) applyCursor(); else cells.forEach((c) => renderReadout(c, null)); };

  async function loadVolBaselines(seq, targetCells) {
    const mode = volDiffBase();
    await pool(targetCells, 2, async (c) => {
      if (!mounted || !baseGate.isLatest(seq) || !c.ready || c.data?.kind !== 'intraday') return;
      try {
        const d = c.data.d, base = await cache.getVolBaseline(c.code, d?.date ? String(d.date) : '', mode, { scope: 'compare_base' });
        if (!mounted || !baseGate.isLatest(seq) || !c.ready || c.data?.kind !== 'intraday') return;
        c.volDiff = base ? computeVolDiff(buildIntradayVolSeries(d), base) : null;
        paintCell(c); renderReadout(c, cursor ? alignFromRight(cursor.refIdx, cursor.refN, c.n) : null);
      } catch (e) {}
    });
  }
  async function computeOrdered(focusOnMount) {
    let arr = allCodes.slice();
    if (noRiskOnly || sort === 'score_desc') await loadBatchScores(arr);
    if (noRiskOnly) arr = arr.filter((x) => !hasHardAlert(x.code));
    if (sort === 'score_desc') arr.sort((a, b) => { const sa = scoreValOf(a.code), sb = scoreValOf(b.code); return (sa === null && sb === null) ? 0 : (sa === null ? 1 : (sb === null ? -1 : sb - sa)); });
    else if (sort !== 'list' && arr.length > 1) {
      if (sort !== 'code_asc' && !quoteMap) try { quoteMap = await cache.getBatchQuotes(arr.map((x) => x.code), { scope: 'compare' }); } catch (e) { quoteMap = {}; }
      arr = sortCodes(arr, sort, quoteMap);
    }
    orderedCodes = arr; const k = comboOf(cols, cap);
    if (focusOnMount && focusCode) { const fi = orderedCodes.findIndex((x) => x.code === focusCode); if (fi >= 0) page = Math.floor(fi / Math.max(1, k.n)); }
    page = Math.max(0, Math.min(page, Math.max(1, Math.ceil(orderedCodes.length / Math.max(1, k.n))) - 1));
    pageCodes = orderedCodes.slice(page * k.n, (page + 1) * k.n);
  }
  function buildGrid() {
    if (!gridEl) return;
    const k = comboOf(cols, cap); gridEl.setAttribute('data-cols', String(k.cols)); gridEl.setAttribute('data-rows', String(k.rows)); clearCursor();
    if (!pageCodes.length) { cells = []; gridEl.innerHTML = `<div class="klv2-empty" style="grid-column:1/-1;padding:40px 12px">${noRiskOnly ? '「仅看无雷」筛选下无标的' : '暂无可对比标的，可点击右上「股池」载入'}</div>`; renderToolbar(); return; }
    gridEl.innerHTML = pageCodes.map((it) => {
      const c = esc(it.code), nm = esc(it.name || it.code), sc = esc(shortCode(it.code));
      return `<div class="klv2-cmp-card${focusCode && it.code === focusCode ? ' is-focus' : ''}" data-code="${c}" data-ctx="stock" data-name="${nm}"><div class="klv2-cmp-hd" draggable="true"><span class="klv2-cmp-nm" title="${nm} ${c}">${nm}</span>${sc !== nm ? `<span class="klv2-cmp-code">${sc}</span>` : ''}<span class="klv2-cmp-badge" data-open-kline="${c}" data-open-name="${nm}" hidden></span><span class="klv2-cmp-quote"><span class="klv2-cmp-px">—</span><span class="klv2-cmp-pct">—</span></span><span class="klv2-cmp-acts"><button type="button" class="klv2-cmp-act is-star" data-cmp-star="1" title="自选">☆</button><button type="button" class="klv2-cmp-act" data-cmp-open="1" title="单图">⤢</button></span></div><div class="klv2-cmp-plot"><canvas class="klv2-cmp-cv"></canvas><span class="klv2-cmp-cur" aria-hidden="true"></span><div class="klv2-cmp-ro" hidden></div><div class="klv2-cmp-msg">载入中…</div></div><div class="klv2-cmp-time" hidden></div></div>`;
    }).join('');
    cells = [...gridEl.querySelectorAll('.klv2-cmp-card')].map((el, i) => ({
      code: pageCodes[i].code, name: pageCodes[i].name || '', el, badgeEl: el.querySelector('.klv2-cmp-badge'), pxEl: el.querySelector('.klv2-cmp-px'),
      pctEl: el.querySelector('.klv2-cmp-pct'), starBtn: el.querySelector('[data-cmp-star]'), plotEl: el.querySelector('.klv2-cmp-plot'), canvas: el.querySelector('.klv2-cmp-cv'),
      curEl: el.querySelector('.klv2-cmp-cur'), roEl: el.querySelector('.klv2-cmp-ro'), msgEl: el.querySelector('.klv2-cmp-msg'), timeEl: el.querySelector('.klv2-cmp-time'),
      ready: false, data: null, volDiff: null, viewBars: null, n: 0, padL: CMP_PAD, padR: CMP_PAD, plotW: 0, qSig: '',
    }));
    syncStars(); syncScores(); renderToolbar();
  }
  function scheduleLiveTimer() {
    if (liveTimer) { clearInterval(liveTimer); liveTimer = 0; }
    if (mounted && period === 'intraday' && !isReplayNow()) liveTimer = setInterval(() => { if (mounted && period === 'intraday' && !isReplayNow() && !doc?.hidden && isTradingHours()) loadCells({ silent: true, softLive: true }); }, LIVE_MS);
  }
  async function loadCells(opts) {
    const o = opts || {}; if (!mounted || !cells.length) return;
    const seq = gate.begin(), bSeq = baseGate.begin(), pNow = period;
    if (!o.silent) { cache.abortScope('compare'); cache.abortScope('compare_base'); setBusy(true); }
    let okN = 0, failN = 0; const intradayOk = [];
    await pool(cells, CONCURRENCY, async (c) => {
      if (!mounted || !gate.isLatest(seq)) return;
      const tiMsg = tiUnsupportedReason(c.code, pNow);
      if (tiMsg) { clearCell(c, tiMsg, true); failN += 1; return; }
      try {
        if (pNow === 'intraday') {
          const d = await cache.getIntraday(c.code, { scope: 'compare', force: !!o.force, softLive: !!o.softLive }); if (!mounted || !gate.isLatest(seq)) return;
          if (!d || d.ok === false || (!d.points?.length && !d.auction?.length)) throw new Error(d?.reason || '暂无分时数据');
          const idx = buildIntradayIndex(d); if (!(idx.pre > 0)) throw new Error('缺昨收，无法定涨跌幅轴');
          if (o.resetVolDiff) c.volDiff = null;
          c.ready = true; c.data = { kind: 'intraday', d, idx, n: idx.n }; c.n = idx.n; intradayOk.push(c);
        } else {
          const j = await cache.getCandle(c.code, pNow, { limit: CANDLE_LIMIT, includeMf: false, scope: 'compare', force: !!o.force, softLive: !!o.softLive }); if (!mounted || !gate.isLatest(seq)) return;
          if (j?.period_unavailable) throw new Error(j.unavailable_reason || '该周期暂不可用');
          const bars = toChartBars(j?.bars); if (!bars.length) throw new Error(j?.unavailable_reason || j?.notice || '该周期无K线数据');
          c.ready = true; c.data = { kind: 'daily', bars, n: bars.length }; c.volDiff = null;
        }
        setMsg(c, '', false); paintCell(c); if (cursor) applyCursor(); else renderReadout(c, null); okN += 1;
      } catch (err) {
        if (!mounted || !gate.isLatest(seq)) return;
        if (!o.silent || o.clearOnError || !c.ready) clearCell(c, err?.message || '加载失败', false);
        failN += 1;
      }
    });
    if (!mounted || !gate.isLatest(seq)) return;
    syncText = `${pNow === 'intraday' ? '分时' : pNow.toUpperCase()} · 已同步 ${okN}/${cells.length}${failN ? `（${failN}不可用）` : ''}`;
    setBusy(false); const rb = barEl?.querySelector('[data-cmp-refresh]'); if (rb) rb.title = syncText;
    if (intradayOk.length) loadVolBaselines(bSeq, intradayOk); if (!o.silent) loadBatchScores(pageCodes);
  }
  async function handleSimClock(detail) {
    if (!mounted || !cells.length) return;
    if (detail?.dateChanged === false && !detail.revealChanged) { pageCodes.forEach((it) => cache.invalidateLive?.(it.code)); await loadCells({ silent: true, softLive: true }); }
    else { quoteMap = null; cache.invalidate?.(); await loadCells({ silent: true, softLive: true, resetVolDiff: true, clearOnError: true }); }
  }
  const rebuildAndLoad = async (force, focusOnMount) => { await computeOrdered(focusOnMount); buildGrid(); scheduleLiveTimer(); await loadCells({ force: !!force }); };

  function applyCombo(r, c) {
    const k = normalizeCombo(r, c), prevCap = cap, prevCols = cols; cols = writeCols(k.cols); cap = writeCap(k.n);
    if (cap !== prevCap) { page = 0; rebuildAndLoad(false); return; }
    if (cols !== prevCols) { gridEl.setAttribute('data-cols', String(cols)); gridEl.setAttribute('data-rows', String(k.rows)); renderToolbar(); rafRun(redrawAll); }
  }
  function openComboPop(btn) {
    const k = comboOf(cols, cap); comboAnchor = { r: 1, c: 1 }; comboCur = { r: k.rows, c: k.cols }; comboDrag = false;
    const pre = PRESETS.map(([pr, pc]) => `<button type="button" class="klv2-cmp-preset${pr === k.rows && pc === k.cols ? ' is-on' : ''}" data-pr="${pr}" data-pc="${pc}">${pr}×${pc}</button>`).join('');
    let mc = ''; for (let r = 1; r <= GRID_MAX_ROWS; r += 1) for (let c = 1; c <= GRID_MAX_COLS; c += 1) mc += `<span class="klv2-cmp-mcell" data-r="${r}" data-c="${c}"></span>`;
    openPopover('combo', btn, `<div class="klv2-cmp-presets">${pre}</div><div class="klv2-cmp-mat" tabindex="0">${mc}</div><div class="klv2-cmp-matro"></div>`, (pop) => {
      const mat = pop.querySelector('.klv2-cmp-mat'), roEl = pop.querySelector('.klv2-cmp-matro');
      const paint = () => {
        const r1 = Math.min(comboAnchor.r, comboCur.r), r2 = Math.max(comboAnchor.r, comboCur.r), c1 = Math.min(comboAnchor.c, comboCur.c), c2 = Math.max(comboAnchor.c, comboCur.c);
        [...mat.children].forEach((el) => el.classList.toggle('is-on', Number(el.dataset.r) >= r1 && Number(el.dataset.r) <= r2 && Number(el.dataset.c) >= c1 && Number(el.dataset.c) <= c2));
        const cr = comboRect(comboAnchor.r, comboAnchor.c, comboCur.r, comboCur.c); roEl.textContent = `${cr.rows}行×${cr.cols}列 · 共 ${cr.n} 只`;
      };
      const atOf = (ev) => comboCellAt(ev.clientX, ev.clientY, mat.getBoundingClientRect());
      const commit = () => { const cr = comboRect(comboAnchor.r, comboAnchor.c, comboCur.r, comboCur.c); closePopovers(); applyCombo(cr.rows, cr.cols); };
      paint();
      pop.addEventListener('click', (ev) => { const b = ev.target?.closest?.('[data-pr]'); if (b) { closePopovers(); applyCombo(Number(b.dataset.pr), Number(b.dataset.pc)); } });
      mat.addEventListener('pointerdown', (ev) => { if (ev.button != null && ev.button !== 0) return; ev.preventDefault(); comboAnchor = comboCur = atOf(ev); comboDrag = true; try { mat.setPointerCapture(ev.pointerId); } catch (e) {} paint(); });
      mat.addEventListener('pointermove', (ev) => { if (!comboDrag) return; const at = atOf(ev); if (at.r !== comboCur.r || at.c !== comboCur.c) { comboCur = at; paint(); } });
      mat.addEventListener('pointerup', (ev) => { if (!comboDrag) return; comboDrag = false; try { mat.releasePointerCapture(ev.pointerId); } catch (e) {} commit(); });
      mat.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); commit(); return; }
        if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closePopovers(); return; }
        const stp = { ArrowDown: [1, 0], ArrowUp: [-1, 0], ArrowRight: [0, 1], ArrowLeft: [0, -1] }[ev.key]; if (!stp) return;
        ev.preventDefault(); comboAnchor = { r: 1, c: 1 }; const nx = normalizeCombo(comboCur.r + stp[0], comboCur.c + stp[1]); comboCur = { r: nx.rows, c: nx.cols }; paint();
      });
      try { mat.focus({ preventScroll: true }); } catch (e) {}
    });
  }
  async function toggleWatch(code, name) {
    const on = watchSet.has(code);
    try {
      const r = await fetch(on ? '/api/watchlist/remove' : '/api/watchlist/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(on ? { code } : { kind: 'stock', code, name: name || '' }) });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      if (on) watchSet.delete(code); else watchSet.add(code);
      if (win) { win.__watchSet = watchSet; try { win.onWatchlistChanged?.(); } catch (e) {} }
      syncStars(); toast(`${on ? '已移出自选：' : '已加入自选：'}${name || code}`, 'ok');
    } catch (e) { toast(`自选操作失败：${e.message}`, 'err'); }
  }

  function bindDomEvents() {
    const plotCell = (ev) => { const plot = ev.target?.closest?.('.klv2-cmp-plot'); return { plot, c: plot ? cells.find((x) => x.plotEl === plot) : null }; };
    barEl.addEventListener('click', (ev) => {
      const t = ev.target?.closest ? ev.target : null; if (!t) return;
      const hit = (sel) => t.closest(sel);
      if (hit('[data-cmp-combo]')) return openComboPop(hit('[data-cmp-combo]'));
      if (hit('[data-cmp-p]')) { closePopovers(); return setPeriod(hit('[data-cmp-p]').dataset.cmpP); }
      if (hit('[data-cmp-min]')) return openMenuPop('min', hit('[data-cmp-min]'), MIN_PERIODS, period, setPeriod);
      if (hit('[data-cmp-sort]')) return openMenuPop('sort', hit('[data-cmp-sort]'), V2_SORTS.map((s) => [s.key, s.label]), sort, (nk) => { if (nk === sort) return; sort = nk; if (nk !== 'score_desc') writeSort(nk); quoteMap = null; page = 0; rebuildAndLoad(false); });
      if (hit('[data-cmp-norisk]')) { noRiskOnly = !noRiskOnly; page = 0; return rebuildAndLoad(false); }
      if (hit('[data-cmp-voldiff]')) { localVolDiff = !isVolDiffOn(); store?.setVolDiff?.(localVolDiff); renderToolbar(); return redrawAll(); }
      if (hit('[data-cmp-pg]')) return pageBy(Number(hit('[data-cmp-pg]').dataset.cmpPg));
      if (hit('[data-cmp-refresh]')) { quoteMap = null; return loadCells({ force: true }); }
      if (hit('[data-cmp-src]')) openMenuPop('src', hit('[data-cmp-src]'), [['watchlist', '载入自选池'], ['selection', '载入当日选股池']], '', async (m) => {
        const fetched = dedupCodes(await fetchFallbackPool(m));
        if (!fetched.length) return toast(m === 'selection' ? '当日选股池为空' : '自选池为空', 'warn');
        allCodes = fetched; quoteMap = null; page = 0; sourceNote = m === 'selection' ? '来源: 选股池' : '来源: 自选池'; rebuildAndLoad(false);
      });
    });
    gridEl.addEventListener('pointermove', (ev) => {
      if (drag) {
        const dx = ev.clientX - drag.x0; if (!drag.moved && Math.abs(dx) > 3) drag.moved = true; if (!drag.moved) return;
        const inner = Math.max(1, (drag.cell.plotW || 1) - drag.cell.padL - drag.cell.padR), nextOff = Math.max(0, Math.min(drag.n - drag.span, drag.off0 + Math.round(dx * (drag.nVis / inner))));
        if (nextOff !== view.offset) { clearCursor(); view = { span: drag.span, offset: nextOff }; redrawAll(); renderToolbar(); }
        return;
      }
      const { plot, c } = plotCell(ev); if (!c || !c.ready || !(c.n > 0)) return clearCursor();
      const r = plot.getBoundingClientRect(); if (!(r.width > c.padL + c.padR)) return;
      const idx = indexFromX(ev.clientX - r.left, c.padL, r.width - c.padR, c.n); if (idx === null) return clearCursor();
      if (cursor?.refCode === c.code && cursor.refIdx === idx && cursor.refN === c.n) return;
      cursor = { refCode: c.code, refIdx: idx, refN: c.n }; if (!rafId) rafId = rafRun(() => { rafId = 0; if (mounted) applyCursor(); });
    });
    gridEl.addEventListener('pointerleave', clearCursor);
    gridEl.addEventListener('wheel', (ev) => {
      const { plot, c } = plotCell(ev); if (!c || period === 'intraday' || !c.ready || c.data?.kind !== 'daily') return;
      ev.preventDefault(); const n = c.data.bars.length, vs = visibleSlice(c.data.bars, view), r = plot.getBoundingClientRect();
      const nx = zoomView({ span: view.span || n, offset: view.offset }, { n, nVis: vs.bars.length, idx: indexFromX(ev.clientX - r.left, c.padL, r.width - c.padR, vs.bars.length), factor: ev.deltaY > 0 ? 1.2 : (1 / 1.2) });
      if (nx.span !== view.span || nx.offset !== view.offset) { clearCursor(); view = nx; redrawAll(); renderToolbar(); }
    }, { passive: false });
    gridEl.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0 || period === 'intraday' || ev.target?.closest?.('button')) return;
      const { plot, c } = plotCell(ev); if (!c || !c.ready || c.data?.kind !== 'daily') return;
      const n = c.data.bars.length; drag = { x0: ev.clientX, off0: view.offset, span: Math.min(view.span || n, n), n, nVis: visibleSlice(c.data.bars, view).bars.length, cell: c, moved: false };
      try { plot.setPointerCapture(ev.pointerId); } catch (e) {} plot.classList.add('is-drag');
    });
    gridEl.addEventListener('pointerup', (ev) => {
      const dg = drag; drag = null; if (dg?.moved) { suppressClick = true; setTimeout(() => { suppressClick = false; }, 350); }
      ev.target?.closest?.('.klv2-cmp-plot')?.classList.remove('is-drag');
    });
    gridEl.addEventListener('dblclick', (ev) => { if (period !== 'intraday' && ev.target?.closest?.('.klv2-cmp-plot')) { view = { span: DEFAULT_SPAN, offset: 0 }; redrawAll(); renderToolbar(); } });
    gridEl.addEventListener('click', (ev) => {
      if (suppressClick) { suppressClick = false; return; }
      const t = ev.target?.closest ? ev.target : null; if (!t) return;
      if (t.closest('[data-cmp-to-daily]')) { ev.stopPropagation(); return setPeriod('d'); }
      const card = t.closest('.klv2-cmp-card'), c = card && cells.find((x) => x.el === card); if (!c) return;
      if (t.closest('[data-cmp-star]')) { ev.stopPropagation(); return toggleWatch(c.code, c.name); }
      if (ev.detail > 1 && !t.closest('[data-cmp-open]')) return;
      cb.onSelectStock?.(c.code, c.name || '', orderedCodes.slice());
    });
    let unlockedHd = null;
    const restoreHdDrag = () => { if (unlockedHd) { unlockedHd.setAttribute('draggable', 'true'); unlockedHd = null; } };
    gridEl.addEventListener('pointerdown', (ev) => {
      restoreHdDrag();
      if (ev.target?.closest?.('.klv2-cmp-nm')) { const hd = ev.target.closest('.klv2-cmp-hd'); if (hd) { unlockedHd = hd; hd.setAttribute('draggable', 'false'); } }
    });
    gridEl.addEventListener('pointerup', restoreHdDrag);
    gridEl.addEventListener('pointercancel', restoreHdDrag);
    const clearDnd = () => { restoreHdDrag(); dropEl?.classList.remove('is-drop'); dropEl = null; gridEl?.querySelector('.klv2-cmp-card.is-dragging')?.classList.remove('is-dragging'); dragCode = null; };
    gridEl.addEventListener('dragstart', (ev) => {
      const hd = ev.target?.closest?.('.klv2-cmp-hd'), card = hd?.closest('.klv2-cmp-card'); if (!card || ev.target?.closest?.('.klv2-cmp-nm') || hd.getAttribute('draggable') === 'false') { ev.preventDefault(); return; }
      dragCode = card.dataset.code || ''; card.classList.add('is-dragging');
      if (ev.dataTransfer) { ev.dataTransfer.effectAllowed = 'move'; try { ev.dataTransfer.setData('text/plain', dragCode); } catch (e) {} }
    });
    gridEl.addEventListener('dragover', (ev) => {
      const card = dragCode && ev.target?.closest?.('.klv2-cmp-card'); if (!card) return;
      ev.preventDefault(); if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move';
      if (dropEl && dropEl !== card) dropEl.classList.remove('is-drop'); dropEl = card; if (card.dataset.code !== dragCode) card.classList.add('is-drop');
    });
    gridEl.addEventListener('drop', (ev) => {
      if (!dragCode) return; ev.preventDefault();
      const toCode = ev.target?.closest?.('.klv2-cmp-card')?.dataset.code;
      if (toCode && toCode !== dragCode) {
        const move = (arr) => { const i = arr.findIndex((x) => x.code === dragCode), j = arr.findIndex((x) => x.code === toCode); if (i >= 0 && j >= 0) arr.splice(j, 0, arr.splice(i, 1)[0]); };
        move(orderedCodes); move(allCodes); sort = writeSort('list');
        const k = comboOf(cols, cap); pageCodes = orderedCodes.slice(page * k.n, (page + 1) * k.n);
        const keep = Object.create(null); cells.forEach((x) => { keep[x.code] = { ready: x.ready, data: x.data, volDiff: x.volDiff, n: x.n }; });
        buildGrid();
        cells.forEach((x) => { const p = keep[x.code]; if (p?.ready && p.data) { Object.assign(x, p); setMsg(x, '', false); paintCell(x); renderReadout(x, null); } });
      }
      clearDnd();
    });
    gridEl.addEventListener('dragend', clearDnd);
    onDocDown = (ev) => { if (activePop && popEl && !popEl.contains(ev.target) && !barEl?.contains(ev.target)) closePopovers(); };
    onKey = (ev) => {
      if (!mounted || ev.defaultPrevented || /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target?.tagName || '')) return;
      if (ev.key === 'PageDown' || ev.key === 'ArrowDown') { ev.preventDefault(); pageBy(1); }
      else if (ev.key === 'PageUp' || ev.key === 'ArrowUp') { ev.preventDefault(); pageBy(-1); }
    };
    doc.addEventListener('pointerdown', onDocDown, true); doc.addEventListener('keydown', onKey);
  }

  async function mount(inputCodes, opts) {
    unmount(); if (!stageEl || !doc) return; mounted = true;
    const o = opts || {}; focusCode = String(o.focusCode || stGet()?.code || '').trim().toUpperCase();
    if (o.period != null) period = normCmpPeriod(o.period, period); if (period !== 'intraday') lastCandle = period;
    cb.onPeriodChange?.(period); cols = readCols(); cap = readCap(); sort = readSort(); view = { span: DEFAULT_SPAN, offset: 0 }; page = 0; quoteMap = null; sourceNote = '';
    allCodes = dedupCodes(inputCodes); if (!mounted) return;
    if (allCodes.length === 1) sourceNote = '当前页仅1只 · 点「股池▾」可切自选/选股池';
    rootEl = Object.assign(doc.createElement('div'), { className: 'klv2-cmp' });
    progEl = Object.assign(doc.createElement('div'), { className: 'klv2-prog' });
    barEl = doc.createElement('div'); barEl.style.cssText = 'display:flex;align-items:center;gap:6px;flex:0 0 auto;min-height:32px;padding:3px 8px;background:var(--card);border:1px solid var(--line-soft);border-radius:var(--radius-md);flex-wrap:wrap;user-select:none;';
    gridEl = Object.assign(doc.createElement('div'), { className: 'klv2-cmp-grid' });
    rootEl.append(progEl, barEl, gridEl); stageEl.innerHTML = ''; stageEl.appendChild(rootEl);
    bindDomEvents(); unsubTheme = watchTheme(() => redrawAll(), doc); simRunner = createLatestRunner(handleSimClock);
    if (win?.addEventListener) {
      onSimClock = (ev) => { if (!mounted) return; scheduleLiveTimer(); if (!cells.length) return; const detail = ev?.detail || null, p = simRunner?.trigger(detail); if (p && detail?._track) detail._track(p); };
      win.addEventListener('panel:sim-clock-change', onSimClock);
    }
    if (store?.on) unsubStore = store.on(['volDiffOn', 'volDiffBase'], () => { if (!mounted) return; renderToolbar(); if (period === 'intraday') { const bSeq = baseGate.begin(); redrawAll(); loadVolBaselines(bSeq, cells.filter((c) => c.ready)); } });
    if (typeof ResizeObserver === 'function') { ro = new ResizeObserver(() => { if (!mounted) return; clearTimeout(resizeTimer); resizeTimer = setTimeout(redrawAll, 80); }); ro.observe(gridEl); }
    ensureWatchSet(); await rebuildAndLoad(false, true);
  }
  function unmount() {
    mounted = false; closePopovers(); gate.invalidate(); baseGate.invalidate(); cache.abortScope('compare'); cache.abortScope('compare_base');
    simRunner?.cancel(); simRunner = null;
    if (win && onSimClock) { win.removeEventListener('panel:sim-clock-change', onSimClock); onSimClock = null; }
    if (liveTimer) { clearInterval(liveTimer); liveTimer = 0; } if (resizeTimer) { clearTimeout(resizeTimer); resizeTimer = 0; } rafStop(rafId); rafId = 0;
    unsubTheme?.(); unsubTheme = null; unsubStore?.(); unsubStore = null; try { ro?.disconnect(); } catch (e) {} ro = null;
    if (doc && onDocDown) { doc.removeEventListener('pointerdown', onDocDown, true); onDocDown = null; }
    if (doc && onKey) { doc.removeEventListener('keydown', onKey); onKey = null; }
    rootEl?.parentNode?.removeChild(rootEl); rootEl = barEl = gridEl = progEl = cursor = drag = null; cells = [];
  }
  function setPeriod(p) {
    const np = normCmpPeriod(p, null); if (!np || np === period) return false;
    period = writePeriod(np); if (np !== 'intraday') lastCandle = np; view = { span: DEFAULT_SPAN, offset: 0 };
    cb.onPeriodChange?.(np); if (mounted) { renderToolbar(); scheduleLiveTimer(); loadCells({ force: false }); } return true;
  }
  function pageBy(delta) {
    if (!mounted) return false;
    const k = comboOf(cols, cap), next = Math.max(0, Math.min(Math.max(1, Math.ceil(orderedCodes.length / Math.max(1, k.n))) - 1, page + (delta > 0 ? 1 : -1)));
    if (next === page) return false;
    page = next; pageCodes = orderedCodes.slice(page * k.n, (page + 1) * k.n); buildGrid();
    if (gridEl) { gridEl.classList.remove('is-entering'); rafRun(() => gridEl?.classList.add('is-entering')); }
    loadCells({ force: false }); return true;
  }
  return {
    mount, unmount, setPeriod, pageBy, isPopoverOpen, closePopovers,
    toggleIntraday: () => setPeriod(period === 'intraday' ? (lastCandle || 'd') : 'intraday'),
    setFocusCode: (code) => { focusCode = String(code || '').trim().toUpperCase(); cells.forEach((c) => c.el.classList.toggle('is-focus', !!focusCode && c.code === focusCode)); },
    refresh: (arg) => (!mounted ? Promise.resolve() : (arg && typeof arg === 'object' ? loadCells(arg) : (arg && (quoteMap = null), loadCells({ force: !!arg })))),
  };
}
