/**
 * K线 v2 · 恶庄案发现场主图叠加层（纯 ESM，零裸色值，Node 可导入）。
 */
import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { isStockCode } from './store.js?v=0.9.72';
import { injectEvidenceCss, renderEvidenceCardHtml } from './dna_evidence.js?v=0.9.72';

const SCOPE = 'dna_overlay';
const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const toNum = (v) => (isNum(v) ? Number(v) : null);

export function normDate8(raw) {
  if (raw == null) return '';
  if (typeof raw === 'object' && raw.year && raw.month && raw.day) {
    return `${raw.year}${String(raw.month).padStart(2, '0')}${String(raw.day).padStart(2, '0')}`;
  }
  const d = String(raw).replace(/\D/g, '');
  return d.length >= 8 ? d.slice(0, 8) : '';
}
export const fmtDate8 = (d8) => { const s = normDate8(d8); return s.length === 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : String(d8 || ''); };
export const fmtSignedPct = (v) => (isNum(v) ? `${Number(v) > 0 ? '+' : ''}${Number(v).toFixed(1)}%` : '—');
export const shouldFetchDnaOverlay = (st) => !!(st && typeof st === 'object' && st.settings?.tools?.dna === true && String(st.period || '').toLowerCase() === 'd' && isStockCode(st.code));

export function buildDnaMarkerPoints(markers, bars) {
  if (!Array.isArray(markers) || !markers.length || !Array.isArray(bars) || !bars.length) return [];
  const byDay = Object.create(null);
  bars.forEach((b, idx) => { const d8 = normDate8(b?.t8 || b?.date || b?.time); if (d8) byDay[d8] = { bar: b, idx }; });
  const stackCount = Object.create(null), out = [];
  for (const m of markers) {
    if (!m || typeof m !== 'object') continue;
    const d8 = normDate8(m.d || m.date), hit = d8 ? byDay[d8] : null;
    if (!hit || !Number.isFinite(Number(hit.bar.high))) continue;
    const hi = Number(hit.bar.high), lo = Number.isFinite(Number(hit.bar.low)) ? Number(hit.bar.low) : hi;
    const t = String(m.t || '').toLowerCase() === 'fbrk' ? 'fbrk' : 'akill';
    const stackIdx = stackCount[d8] || 0; stackCount[d8] = stackIdx + 1;
    const sD8Raw = normDate8(m.s_d), sHit = (sD8Raw && byDay[sD8Raw]) || (hit.idx >= 5 ? { bar: bars[hit.idx - 5], idx: hit.idx - 5 } : null);
    const sDate8 = sD8Raw || (sHit ? normDate8(sHit.bar?.t8 || sHit.bar?.date || sHit.bar?.time) : '');
    out.push({
      key: `${d8}:${t}:${stackIdx}`, date8: d8, time: hit.bar.time, high: hi, low: lo, idx: hit.idx, stackIdx,
      sDate8, sTime: sHit ? sHit.bar.time : null, sIdx: sHit ? sHit.idx : null, t,
      label: String(m.label || (t === 'akill' ? '独立A杀' : '20日假突破')),
      r5: toNum(m.r5), l2_r5: toNum(m.l2_r5), mkt_r5: toNum(m.mkt_r5), excess_r5: toNum(m.excess_r5),
      sector_name: String(m.sector_name || '板块'), s_d: sDate8, s_ret1: toNum(m.s_ret1), s_close: toNum(m.s_close),
      r_close: toNum(m.r_close), ref_price: toNum(m.ref_price), ref_label: String(m.ref_label || ''),
      giveback_pct: toNum(m.giveback_pct), breach_open: Boolean(m.breach_open), below_ref_pct: toNum(m.below_ref_pct),
      curve: (m.curve && typeof m.curve === 'object') ? m.curve : null,
    });
  }
  return out;
}

function drawShape(ctx, isFbrk, cx, cy, r) {
  ctx.beginPath();
  if (isFbrk) { ctx.moveTo(cx, cy - r); ctx.lineTo(cx + r * 0.85, cy); ctx.lineTo(cx, cy + r); ctx.lineTo(cx - r * 0.85, cy); }
  else { ctx.moveTo(cx, cy + r); ctx.lineTo(cx - r * 0.92, cy - r * 0.72); ctx.lineTo(cx + r * 0.92, cy - r * 0.72); }
  ctx.closePath(); ctx.fill();
}
function drawDashed(ctx, col, alpha, dash, lw, trace) {
  ctx.save(); ctx.setLineDash(dash); ctx.lineWidth = lw;
  withCanvasAlpha(ctx, alpha, () => { ctx.strokeStyle = col; ctx.beginPath(); trace(); ctx.stroke(); });
  ctx.restore();
}
function drawText(ctx, col, vr, align, base, items) {
  if (typeof ctx.fillText !== 'function') return;
  ctx.save(); ctx.font = `600 ${Math.max(9, Math.round(10 * vr))}px sans-serif`; ctx.fillStyle = col; ctx.textAlign = align; ctx.textBaseline = base;
  items.forEach(([txt, x, y]) => ctx.fillText(txt, x, y));
  ctx.restore();
}

function drawActiveSpan(ctx, ts, series, pt, pal, hr, vr, bmH) {
  const isFbrk = pt.t === 'fbrk', col = isFbrk ? pal.warn : pal.down;
  const xR = ts.timeToCoordinate(pt.time), xS = pt.sTime != null ? ts.timeToCoordinate(pt.sTime) : null;
  if (xR == null) return;
  const xrPx = Math.round(xR * hr), xsPx = xS != null ? Math.round(xS * hr) : xrPx;
  const leftPx = Math.min(xsPx, xrPx), rightPx = Math.max(xsPx, xrPx), padX = Math.max(4, Math.round(5 * hr));
  if (xS != null && rightPx > leftPx) {
    withCanvasAlpha(ctx, 0.10, () => { ctx.fillStyle = col; ctx.fillRect(leftPx - padX, 0, rightPx - leftPx + padX * 2, bmH); });
    const d3 = Math.max(2, Math.round(3 * hr));
    drawDashed(ctx, col, 0.45, [d3, d3], Math.max(1, Math.round(hr)), () => { ctx.moveTo(leftPx, 0); ctx.lineTo(leftPx, bmH); ctx.moveTo(rightPx, 0); ctx.lineTo(rightPx, bmH); });
    drawText(ctx, col, vr, 'center', 'top', [['T0', leftPx, Math.round(6 * vr)], ['T+5', rightPx, Math.round(6 * vr)]]);
  }
  const yRef = isNum(pt.ref_price) ? series.priceToCoordinate(pt.ref_price) : null;
  if (yRef != null) {
    const yrPx = Math.round(yRef * vr), lx0 = leftPx - Math.round(10 * hr), lx1 = rightPx + Math.round(10 * hr);
    drawDashed(ctx, col, 0.88, [Math.max(3, Math.round(4 * hr)), Math.max(2, Math.round(3 * hr))], Math.max(1.2, 1.5 * hr), () => { ctx.moveTo(lx0, yrPx); ctx.lineTo(lx1, yrPx); });
    drawText(ctx, col, vr, 'left', 'bottom', [[`${pt.ref_label || (isFbrk ? '20日前高' : '起爆开盘')} ${Number(pt.ref_price).toFixed(2)}`, lx0 + Math.round(2 * hr), yrPx - Math.round(2 * vr)]]);
  }
}

export function createDnaMarkersPrimitive(opts) {
  const S = Object.assign({ chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: false, points: [], screenPts: [], activeKey: null }, opts || {});
  const reqUpd = () => { if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } };
  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw: (target) => {
        S.screenPts = [];
        const ts = (S.chart && S.series && S.enabled && S.points?.length) ? S.chart.timeScale() : null;
        if (!ts) return;
        const pal = S.palette || readPalette(S.doc);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize }) => {
          ctx.save();
          const act = S.activeKey ? S.points.find((p) => p.key === S.activeKey) : null;
          if (act) drawActiveSpan(ctx, ts, S.series, act, pal, hr, vr, bitmapSize?.height || 600);
          for (const pt of S.points) {
            const x0 = ts.timeToCoordinate(pt.time), y0 = S.series.priceToCoordinate(pt.high);
            if (x0 == null || y0 == null) continue;
            const yLowRaw = S.series.priceToCoordinate(pt.low), sy = y0 - 13 - (pt.stackIdx || 0) * 14;
            S.screenPts.push({ x: x0, y: sy, yHigh: y0, yLow: yLowRaw != null ? Math.max(y0, yLowRaw) : (y0 + 18), pt });
            const cx = Math.round(x0 * hr), cy = Math.round(sy * vr), isFbrk = pt.t === 'fbrk', isAct = S.activeKey && pt.key === S.activeKey, col = isFbrk ? pal.warn : pal.down;
            withCanvasAlpha(ctx, isAct ? 0.38 : 0.24, () => { ctx.fillStyle = col; drawShape(ctx, isFbrk, cx, cy, Math.max(6.5, (isAct ? 9.5 : 7.5) * hr)); });
            ctx.fillStyle = col; drawShape(ctx, isFbrk, cx, cy, Math.max(4.2, (isAct ? 5.6 : 4.8) * hr));
          }
          ctx.restore();
        });
      },
    }),
  };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews: () => [view],
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); reqUpd(); },
    setPalette(pal) { S.palette = pal || null; reqUpd(); },
    hitTest(x, y) {
      if (!S.enabled || x == null || y == null || !S.screenPts.length) return null;
      let best = null, bestD = 18;
      for (const sp of S.screenPts) { const d = Math.hypot(sp.x - x, sp.y - y); if (d <= bestD) { bestD = d; best = sp; } }
      if (!best) best = S.screenPts.find((sp) => Math.abs(sp.x - x) <= 10 && y >= sp.y - 8 && y <= sp.yLow + 8) || null;
      return best ? Object.assign({ x: best.x, y: best.y }, best.pt) : null;
    },
    getState: () => S,
  };
}

export function createDnaOverlay(store, chrome, candleChart, dataCache, opts) {
  const doc = opts?.doc || chrome?.root?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const prim = createDnaMarkersPrimitive({ doc, enabled: false, points: [], activeKey: null });
  let curCode = '', fetchedCode = '', markers = [], lastBars = [], fetchSeq = 0, tipEl = null, hoverHit = null, pinnedHit = null, destroyed = false;
  const cleanups = [], stNow = () => (store?.get ? store.get() : { code: curCode, period: 'd', settings: { tools: { dna: false } } });

  function renderTip(hit, pinned) {
    if (!tipEl) return;
    if (!hit) { tipEl.hidden = true; tipEl.classList.remove('is-pinned'); return; }
    tipEl.className = `klv2-dna-tip notranslate ${hit.t === 'fbrk' ? 'is-fbrk' : 'is-akill'}${pinned ? ' is-pinned' : ''}`;
    tipEl.innerHTML = renderEvidenceCardHtml(hit, { pinned });
    tipEl.hidden = false;
    const pw = chrome?.els?.candlePane?.clientWidth || 640, ph = chrome?.els?.candlePane?.clientHeight || 400;
    const tw = tipEl.offsetWidth || 288, th = tipEl.offsetHeight || 190;
    const left = hit.x + 14 + tw + 8 > pw ? hit.x - tw - 14 : hit.x + 14;
    const top = hit.y - th - 10 < 8 ? Math.min(Math.max(8, hit.y + 18), Math.max(8, ph - th - 8)) : hit.y - th - 10;
    tipEl.style.left = `${Math.round(Math.max(8, Math.min(left, Math.max(8, pw - tw - 8))))}px`;
    tipEl.style.top = `${Math.round(top)}px`;
    const closeBtn = tipEl.querySelector('[data-dna-close="1"]');
    if (closeBtn) closeBtn.onclick = (ev) => { ev?.stopPropagation?.(); close(); };
  }
  const syncActiveVisual = () => { const a = pinnedHit || hoverHit; prim.update({ activeKey: a?.key || null }); renderTip(a, Boolean(pinnedHit)); };
  const close = () => { pinnedHit = null; hoverHit = null; syncActiveVisual(); };

  function updatePrim() {
    const active = shouldFetchDnaOverlay(stNow()), pts = active ? buildDnaMarkerPoints(markers, lastBars) : [];
    if (!active) { pinnedHit = null; hoverHit = null; }
    else if (pinnedHit && !pts.some((p) => p.key === pinnedHit.key)) pinnedHit = null;
    prim.update({ enabled: active, palette: doc ? readPalette(doc) : null, points: pts, activeKey: (pinnedHit || hoverHit)?.key || null });
    renderTip(pinnedHit || hoverHit, Boolean(pinnedHit));
    return pts;
  }

  function sync() {
    if (destroyed) return Promise.resolve(null);
    const st = stNow(), c = String(st.code || curCode || '').trim().toUpperCase(); curCode = c;
    if (!shouldFetchDnaOverlay(Object.assign({}, st, { code: c }))) { updatePrim(); return Promise.resolve(null); }
    if (fetchedCode === c) { updatePrim(); return Promise.resolve(markers); }
    if (typeof dataCache?.getDna !== 'function') { markers = []; updatePrim(); return Promise.resolve(null); }
    const seq = ++fetchSeq;
    return dataCache.getDna(c, { include5m: false, scope: SCOPE }).then((res) => {
      if (destroyed || seq !== fetchSeq) return null;
      const nowSt = stNow();
      if (String(nowSt.code || curCode || '').trim().toUpperCase() !== c || !shouldFetchDnaOverlay(Object.assign({}, nowSt, { code: c }))) { updatePrim(); return null; }
      fetchedCode = c; markers = (res?.available && Array.isArray(res.markers)) ? res.markers : []; updatePrim(); return markers;
    }).catch(() => { if (!destroyed && seq === fetchSeq) { markers = []; updatePrim(); } return null; });
  }

  if (typeof store?.on === 'function') cleanups.push(store.on(['settings', 'period'], () => { sync(); }));
  if (doc && chrome?.els?.candlePane) {
    injectEvidenceCss(doc);
    try { candleChart?.getLcHandle?.()?.candleSeries?.attachPrimitive?.(prim); } catch (e) {}
    tipEl = doc.createElement('div'); tipEl.className = 'klv2-dna-tip notranslate'; tipEl.setAttribute('translate', 'no'); tipEl.hidden = true;
    chrome.els.candlePane.appendChild(tipEl);
  }

  return {
    onStockChange(code) { const c = String(code || '').trim().toUpperCase(); if (c !== curCode) { curCode = c; fetchedCode = ''; markers = []; close(); } return sync(); },
    onCandleData(bars) { lastBars = Array.isArray(bars) ? bars : []; updatePrim(); },
    onCrosshairMove(x, y) {
      if (pinnedHit) return;
      const hit = prim.hitTest(x, y), prevKey = hoverHit?.key || null; hoverHit = hit;
      if (prevKey !== (hit?.key || null)) syncActiveVisual();
      else if (hit && tipEl?.hidden) renderTip(hit, false);
    },
    onChartClick(x, y) {
      const hit = prim.hitTest(x, y);
      if (hit) { pinnedHit = (pinnedHit?.key === hit.key) ? null : hit; hoverHit = hit; syncActiveVisual(); return true; }
      if (pinnedHit) { close(); return true; }
      return false;
    },
    applyTheme() { if (doc) prim.setPalette(readPalette(doc)); },
    close, isOpen: () => Boolean(pinnedHit), getPrimitive: () => prim,
    destroy() {
      if (destroyed) return;
      destroyed = true; fetchSeq += 1; close(); dataCache?.abortScope?.(SCOPE);
      cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
      try { candleChart?.getLcHandle?.()?.candleSeries?.detachPrimitive?.(prim); } catch (e) {}
      if (tipEl?.parentNode) tipEl.parentNode.removeChild(tipEl);
      tipEl = null;
    },
  };
}
