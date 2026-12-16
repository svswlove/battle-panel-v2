/** K线 v2 零依赖高分屏 2D Canvas 分时引擎。 */
import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { SLOT_N, buildIntradayVolSeries, defaultSlots, ratioText } from './data_cache.js?v=0.9.72';
import { resolveColor } from './primitives.js?v=0.9.72';
import { drawIntradayChipsOverlay } from './chips_render.js?v=0.9.72';
import { hitTestPlacedLines, paintHelperLines, paintIntradayTradeMarkers } from './overlay_lines.js?v=0.9.72';
import { clampZoomView, clipPlotRect, computeZoomedBounds, computeZoomedTimeTicks, drawCallAuction, drawEmptyState, drawSubBands, drawVolDiffBackdrop, drawZoomBadge, isZoomedView, panIntradayView, resolveIntradayTapePayload, stepWheelState, syncMultiTapeWithLive } from './intraday_zoom.js?v=0.9.72';

const MIN_HALF_PCT = 0.5;
const finite = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const line = (ctx, x1, y1, x2, y2) => { ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); };
const dot = (ctx, x, y, r, col) => { ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); };
const fmtCompactAmt = (v) => { const n = finite(v); if (n == null) return ''; const a = Math.abs(n); return a >= 1e8 ? `${(n / 1e8).toFixed(2)}亿` : (a >= 1e4 ? `${(n / 1e4).toFixed(1)}万` : n.toFixed(0)); };

export function normalizeIntradayPayload(payload) {
  const p = (payload && typeof payload === 'object') ? payload : {};
  const baseSlots = p.session?.slots?.length ? p.session.slots : defaultSlots();
  const spd = baseSlots.length || SLOT_N, isMulti = Array.isArray(p.days) && p.days.length > 0 && !Array.isArray(p.points);
  const daysArr = isMulti ? p.days : [p], days = Math.max(1, daysArr.length), totalSlots = days * spd, fillN = (v) => new Array(totalSlots).fill(v);
  const close = fillN(null), high = fillN(null), low = fillN(null), pct = fillN(null), avg = fillN(null), avgPct = fillN(null);
  const vol = fillN(0), amt = fillN(0), cumAmt = fillN(0), cumVol = fillN(0), times = new Array(totalSlots), dates = new Array(totalSlots);
  let preClose = finite(daysArr[0]?.prev_close ?? daysArr[0]?.pre_close), preFallback = false;
  if (!(preClose > 0)) {
    for (const d of daysArr) {
      for (const pt of (d?.points || [])) { const fp = finite(pt?.open) > 0 ? finite(pt.open) : finite(pt?.close); if (fp > 0) { preClose = fp; preFallback = true; break; } }
      if (preClose > 0) break;
    }
  }
  let lastIdx = -1, filled = 0, maxVol = 0, maxAmt = 0;
  daysArr.forEach((day, dIdx) => {
    const s = buildIntradayVolSeries(day, { slots: baseSlots });
    if (preClose == null && s.pre != null) preClose = s.pre;
    const basePre = preClose || s.pre, off = dIdx * spd;
    for (let i = 0; i < spd; i += 1) {
      const k = off + i; times[k] = baseSlots[i]; dates[k] = s.date || '';
      close[k] = s.close[i]; high[k] = s.high[i]; low[k] = s.low[i]; vol[k] = s.vol[i]; amt[k] = s.amt[i]; cumAmt[k] = s.cumAmt[i]; cumVol[k] = s.cumVol[i];
      if (vol[k] > maxVol) maxVol = vol[k]; if (amt[k] > maxAmt) maxAmt = amt[k];
      if (s.close[i] != null && basePre > 0) { pct[k] = (s.close[i] / basePre - 1) * 100; filled += 1; lastIdx = k; }
      if (s.avg[i] != null && s.pre > 0) { const av = s.pre * (1 + s.avg[i] / 100); avg[k] = av; avgPct[k] = basePre > 0 ? (av / basePre - 1) * 100 : s.avg[i]; }
    }
  });
  const auction = (!isMulti && Array.isArray(p.auction)) ? p.auction.filter((a) => a && finite(a.price) > 0) : [];
  const dayDates = daysArr.map((d) => String(d?.date || ''));
  return {
    ok: (filled > 0 || auction.length > 0) && preClose > 0, isMulti, days, slotsPerDay: spd, totalSlots,
    preClose, preFallback, close, high, low, pct, avg, avgPct, vol, amt, cumAmt, cumVol, times, dates, dayDates, auction, lastIdx, filled, maxVol, maxAmt,
    isPreOpenPlaceholder: !isMulti && auction.length > 0 && filled <= 2 && maxVol === 0 && maxAmt === 0, date: dayDates[dayDates.length - 1] || '',
  };
}

export function computeIntradayBounds(series, opts) {
  const o = opts || {}, pre = finite(o.preClose ?? series?.preClose);
  if (!(pre > 0)) return null;
  let maxPct = 0;
  const touch = (v) => { const n = finite(v); if (n != null && Math.abs(n) > maxPct) maxPct = Math.abs(n); };
  if (series) {
    (series.pct || []).forEach(touch); (series.avgPct || []).forEach(touch);
    if (o.includeAuction !== false) (series.auction || []).forEach((a) => { const ap = finite(a?.price); if (ap > 0) touch((ap / pre - 1) * 100); });
  }
  (o.overlays || []).forEach((ov) => (ov?.pct || []).forEach(touch));
  const floor = finite(o.minHalfPct) || MIN_HALF_PCT, halfPct = finite(o.halfPct) || Math.max(floor, Math.ceil(Math.max(floor, maxPct * 1.08) * 100) / 100);
  const span = pre * (halfPct / 100);
  return { preClose: pre, halfPct, lo: pre - span, hi: pre + span, span };
}

export function computeIntradayLayout(w, h, opts) {
  const W = finite(w), H = finite(h); if (!(W > 0 && H > 0)) return null;
  const o = opts || {}, compact = !!o.compact, days = Math.max(1, Math.floor(Number(o.days) || 1));
  const slotsPerDay = Math.max(2, Math.floor(Number(o.slotsPerDay) || SLOT_N)), totalSlots = Math.max(2, Math.floor(Number(o.totalSlots) || (days * slotsPerDay)));
  let viewStart = finite(o.viewStart) != null ? clamp(Math.round(o.viewStart), 0, totalSlots - 1) : 0;
  let viewEnd = finite(o.viewEnd) != null ? clamp(Math.round(o.viewEnd), 0, totalSlots - 1) : (totalSlots - 1);
  if (viewStart > viewEnd) [viewStart, viewEnd] = [viewEnd, viewStart];
  if (viewStart === viewEnd && totalSlots > 1) { if (viewEnd < totalSlots - 1) viewEnd += 1; else viewStart = Math.max(0, viewStart - 1); }
  const isZoomed = totalSlots > 2 && (viewStart > 0 || viewEnd < totalSlots - 1);
  const showAuction = viewStart > 0 ? false : (o.showAuction !== undefined ? (!!o.showAuction && days === 1) : (!compact && days === 1 && W >= 360));
  const auctionGap = showAuction ? 4 : 0, auctionWidth = showAuction ? clamp(Math.round(finite(o.auctionWidth) || clamp(W * 0.16, 78, 180)), 48, Math.round(W * 0.28)) : 0;
  const subPanes = Array.isArray(o.subPanes) ? o.subPanes.slice() : (o.showVol === false ? [] : ['vol']);
  const soloSub = (!compact && typeof o.soloSub === 'string' && subPanes.includes(o.soloSub)) ? o.soloSub : null;
  const visSubs = soloSub ? [soloSub] : subPanes, showTimeAxis = o.showTimeAxis !== undefined ? !!o.showTimeAxis : (H >= 72);
  const padL = o.padL != null ? Number(o.padL) : (compact ? (W < 220 ? 4 : 46) : 58), padR = o.padR != null ? Number(o.padR) : (compact ? 4 : 54);
  const padT = o.padT != null ? Number(o.padT) : (compact ? 6 : (H >= 260 ? 62 : 34)), padB = o.padB != null ? Number(o.padB) : (compact ? 2 : 4);
  const timeH = showTimeAxis ? (compact ? 14 : 18) : 0, availH = Math.max(24, H - padT - padB - timeH), subGap = compact ? 4 : 6;
  const subFrac = visSubs.length === 1 ? (compact ? 0.22 : 0.20) : (visSubs.length === 2 ? 0.16 : 0.14);
  const eachSubH = soloSub ? Math.min(Math.max(24, availH - subGap - 64), Math.max(80, Math.round(availH * 0.58))) : (visSubs.length ? clamp(Math.round(availH * subFrac), compact ? 16 : 24, 90) : 0);
  const priceH = Math.max(24, availH - (visSubs.length ? visSubs.length * (eachSubH + subGap) : 0));
  const plotX = padL, plotW = Math.max(16, W - padL - padR), mainX = plotX + auctionWidth + auctionGap, mainW = Math.max(12, W - padR - mainX);
  const priceRect = { x: plotX, y: padT, w: plotW, h: priceH }, auctionRect = showAuction ? { x: plotX, y: padT, w: auctionWidth, h: priceH } : null, mainRect = { x: mainX, y: padT, w: mainW, h: priceH };
  const subRects = Object.create(null); let curY = padT + priceH + subGap;
  visSubs.forEach((k) => { subRects[k] = { x: mainX, y: curY, w: mainW, h: eachSubH }; curY += eachSubH + subGap; });
  let auctionZones = null;
  if (showAuction) {
    const vzY = subRects.vol ? subRects.vol.y : (padT + Math.round(priceH * 0.76)), vzH = subRects.vol ? subRects.vol.h : Math.max(16, priceH - Math.round(priceH * 0.76));
    auctionZones = { price: { x: plotX, y: padT, w: auctionWidth, h: priceH }, unmatchedTop: { x: plotX, y: vzY, w: auctionWidth, h: vzH * 0.5 }, matchedBot: { x: plotX, y: vzY + vzH * 0.5, w: auctionWidth, h: vzH * 0.5 }, volBand: { x: plotX, y: vzY, w: auctionWidth, h: vzH } };
  }
  const preClose = finite(o.preClose) || 100, halfPct = finite(o.halfPct) || 2, span = preClose * (halfPct / 100);
  const lo = finite(o.lo) ?? (preClose - span), hi = finite(o.hi) ?? (preClose + span), range = (hi - lo) || 1, midY = priceRect.y + priceRect.h * 0.5, viewSpan = viewEnd - viewStart;
  const slotToX = (idx) => mainRect.x + (viewSpan > 0 ? ((idx - viewStart) / viewSpan) * mainRect.w : mainRect.w * 0.5);
  const xToSlot = (x) => { const xv = finite(x); return (xv == null || xv < mainRect.x - 4 || xv > mainRect.x + mainRect.w + 4) ? null : (viewStart + Math.round(clamp((xv - mainRect.x) / mainRect.w, 0, 1) * viewSpan)); };
  const auctionIndexToX = (i, count) => (!auctionRect ? null : auctionRect.x + 2 + ((Math.max(1, count || 1) > 1) ? (i / (count - 1)) * Math.max(1, auctionRect.w - 4) : (auctionRect.w - 4) * 0.5));
  const priceToY = (p) => { const v = finite(p); return v == null ? null : priceRect.y + ((hi - v) / range) * priceRect.h; };
  const priceAtY = (y) => { const yy = finite(y); return yy == null ? null : hi - ((yy - priceRect.y) / priceRect.h) * range; };
  const lunchIndices = [], dayDividers = [];
  for (let d = 0; d < days; d += 1) { lunchIndices.push(d * slotsPerDay + Math.floor((slotsPerDay - 1) / 2)); if (d > 0) dayDividers.push(d * slotsPerDay); }
  return {
    w: W, h: H, compact, days, slotsPerDay, totalSlots, viewStart, viewEnd, isZoomed, showAuction, auctionWidth, showTimeAxis,
    padL, padR, padT, padB, timeH, priceRect, auctionRect, auctionZones, mainRect, subRects, subPanes, soloSub,
    midY, preClose, halfPct, lo, hi, lunchIndices, dayDividers, slotToX, xToSlot, auctionIndexToX,
    inAuctionX: (x) => !!(auctionRect && x >= auctionRect.x && x <= auctionRect.x + auctionRect.w),
    priceToY, priceAtY, pctToY: (pc) => { const v = finite(pc); return v == null ? null : priceToY(preClose * (1 + v / 100)); },
    pctAtY: (y) => { const p = priceAtY(y); return p == null ? null : (p / preClose - 1) * 100; },
  };
}

export function computeIntradayTimeTicks(series) {
  const times = series?.times || [], n = Math.max(0, Number(series?.slotsPerDay) || times.length);
  if (!n || times[0] === '09:30') return [[0, '09:30', 'left'], [60, '10:30', 'center'], [120, '11:30·13:00', 'center'], [180, '14:00', 'center'], [240, '15:00', 'right']];
  const last = n - 1, seen = new Set();
  return [[0, 'left'], [0.25, 'center'], [0.5, 'center'], [0.75, 'center'], [1, 'right']].reduce((acc, [frac, al]) => {
    const idx = Math.round(last * frac); if (!seen.has(idx) && times[idx]) { seen.add(idx); acc.push([idx, String(times[idx]), al]); } return acc;
  }, []);
}

export function splitZeroSegments(points, zeroY) {
  const up = [], down = []; let curUp = null, curDn = null;
  const pushPt = (side, pt, fresh) => {
    const seg = side === 'up' ? ((fresh || !curUp) ? (curUp = [], up.push(curUp), curUp) : curUp) : ((fresh || !curDn) ? (curDn = [], down.push(curDn), curDn) : curDn);
    const last = seg[seg.length - 1]; if (!last || last.x !== pt.x || last.y !== pt.y) seg.push(pt);
  };
  const arr = Array.isArray(points) ? points : [];
  for (let i = 0; i < arr.length - 1; i += 1) {
    const a = arr[i], b = arr[i + 1];
    if (!a || !b || a.pct == null || b.pct == null) { curUp = null; curDn = null; continue; }
    const aUp = a.pct >= 0, bUp = b.pct >= 0;
    if (aUp === bUp) { const side = aUp ? 'up' : 'down'; pushPt(side, { x: a.x, y: a.y }, !(aUp ? curUp : curDn)); pushPt(side, { x: b.x, y: b.y }, false); if (aUp) curDn = null; else curUp = null; continue; }
    const denom = Math.abs(a.pct) + Math.abs(b.pct), cross = { x: a.x + (b.x - a.x) * (denom > 0 ? Math.abs(a.pct) / denom : 0.5), y: zeroY };
    pushPt(aUp ? 'up' : 'down', { x: a.x, y: a.y }, !(aUp ? curUp : curDn)); pushPt(aUp ? 'up' : 'down', cross, false);
    if (aUp) curUp = null; else curDn = null;
    pushPt(aUp ? 'down' : 'up', cross, true); pushPt(aUp ? 'down' : 'up', { x: b.x, y: b.y }, false);
  }
  return { up, down };
}

function strokeSegs(ctx, segs, color, width) {
  if (!segs.length) return;
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
  segs.forEach((seg) => { if (seg.length < 2) return; ctx.beginPath(); ctx.moveTo(seg[0].x, seg[0].y); for (let i = 1; i < seg.length; i += 1) ctx.lineTo(seg[i].x, seg[i].y); ctx.stroke(); });
}

function strokePctLine(ctx, layout, arr, i0, i1, col, lw, breakFn) {
  ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); let on = false;
  for (let i = i0; i <= i1; i += 1) {
    if (breakFn?.(i)) on = false;
    const y = layout.pctToY(arr[i]); if (y == null) { on = false; continue; }
    if (!on) { ctx.moveTo(layout.slotToX(i), y); on = true; } else ctx.lineTo(layout.slotToX(i), y);
  }
  ctx.stroke();
}

export function paintIntradayCanvas(canvas, payload, opts) {
  if (!canvas?.getContext) return null;
  const o = opts || {}, pal = o.palette || readPalette(o.doc), dpr = finite(o.dpr) || (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
  const W = finite(o.width) || canvas.clientWidth || canvas.width || 600, H = finite(o.height) || canvas.clientHeight || canvas.height || 300;
  if (canvas.width !== Math.round(W * dpr)) canvas.width = Math.round(W * dpr);
  if (canvas.height !== Math.round(H * dpr)) canvas.height = Math.round(H * dpr);
  const ctx = canvas.getContext('2d'); if (!ctx) return null;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);

  const series = (payload?.close && payload.slotsPerDay) ? payload : normalizeIntradayPayload(payload);
  if (!series.ok) { drawEmptyState(ctx, W, H, pal, o); return { layout: null, series }; }
  const rawView = (!o.compact && (o.zoomView || o.viewStart != null || o.viewEnd != null)) ? (o.zoomView || { start: o.viewStart ?? 0, end: o.viewEnd ?? (series.totalSlots - 1) }) : null;
  const zoomView = clampZoomView(rawView, series.totalSlots);
  const incAuc = (o.showAuction !== false && !o.compact && !(zoomView?.start > 0)) || series.filled === 0 || series.isPreOpenPlaceholder;
  const bounds = computeZoomedBounds(series, zoomView, computeIntradayBounds, { ...o, includeAuction: incAuc });
  const layout = bounds ? computeIntradayLayout(W, H, { ...o, days: series.days, slotsPerDay: series.slotsPerDay, totalSlots: series.totalSlots, preClose: bounds.preClose, halfPct: bounds.halfPct, lo: bounds.lo, hi: bounds.hi, viewStart: zoomView ? zoomView.start : 0, viewEnd: zoomView ? zoomView.end : (series.totalSlots - 1) }) : null;
  if (!layout) return { layout: null, series };
  const { priceRect: pr, mainRect: mr, midY, compact, isZoomed } = layout, zeroY = layout.priceToY(bounds.preClose);

  const singleTicks = (!isZoomed && series.days === 1) ? computeIntradayTimeTicks(series) : null;
  const zoomTicks = isZoomed ? computeZoomedTimeTicks(series, zoomView, mr.w) : null;
  ctx.save(); ctx.strokeStyle = pal.grid; ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i += 1) line(ctx, pr.x, pr.y + (pr.h * i) / 4, pr.x + pr.w, pr.y + (pr.h * i) / 4);
  if (isZoomed) (zoomTicks || []).forEach(([s]) => { if (s >= layout.viewStart && s <= layout.viewEnd && !layout.dayDividers.includes(s)) line(ctx, layout.slotToX(s), pr.y, layout.slotToX(s), pr.y + pr.h); });
  else if (series.days === 1) (singleTicks || []).forEach(([s]) => line(ctx, layout.slotToX(s), pr.y, layout.slotToX(s), pr.y + pr.h));
  if ((!series.times.length || series.times[0] === '09:30') && series.days < 5) {
    withCanvasAlpha(ctx, series.days === 1 ? (isZoomed ? 0.55 : 0.65) : 0.38, () => {
      ctx.strokeStyle = series.days === 1 ? pal.line : pal.grid;
      layout.lunchIndices.forEach((idx) => { if (idx >= layout.viewStart && idx <= layout.viewEnd) line(ctx, layout.slotToX(idx), pr.y, layout.slotToX(idx), pr.y + pr.h); });
    });
  }
  if (series.days > 1) {
    const botY = H - layout.timeH; ctx.setLineDash([5, 4]);
    withCanvasAlpha(ctx, 0.65, () => { ctx.strokeStyle = pal.dim; ctx.lineWidth = 1.15; layout.dayDividers.forEach((idx) => { if (idx >= layout.viewStart && idx <= layout.viewEnd) line(ctx, layout.slotToX(idx), pr.y, layout.slotToX(idx), botY); }); });
    ctx.setLineDash([]);
  }
  ctx.restore();

  if (!series.isMulti && !series.isPreOpenPlaceholder && o.volDiffOn !== false && o.volDiff) {
    if (isZoomed) { ctx.save(); clipPlotRect(ctx, mr.x, pr.y, mr.w, pr.h); }
    drawVolDiffBackdrop(ctx, layout, o.volDiff, pal, compact);
    if (isZoomed) ctx.restore();
  }
  if (zeroY != null && zeroY >= pr.y - 0.5 && zeroY <= pr.y + pr.h + 0.5) {
    ctx.save(); ctx.setLineDash([4, 4]); withCanvasAlpha(ctx, 0.85, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, pr.x, zeroY, pr.x + pr.w, zeroY); }); ctx.restore();
  }
  if (o.showChips && o.chips && !compact) {
    const at = o.crosshair?.slotIdx ?? series.lastIdx;
    drawIntradayChipsOverlay(ctx, layout, o.chips, at >= 0 ? series.close[at] : null, o.crosshair?.slotIdx ?? null, pal);
  }
  const placed = paintHelperLines(ctx, { lines: o.extraLines, preview: o.previewLine, hoverId: o.hoverLineId, lastPrice: series.lastIdx >= 0 ? series.close[series.lastIdx] : series.preClose, hideCostPill: !!o.hideCostPill, palette: pal, doc: o.doc, hr: 1, vr: 1, xLeft: mr.x, xRight: mr.x + mr.w, yMin: pr.y, yMax: pr.y + pr.h, priceToY: layout.priceToY });
  const i0 = isZoomed ? Math.max(0, layout.viewStart - 1) : 0, i1 = isZoomed ? Math.min(layout.totalSlots - 1, layout.viewEnd + 1) : (layout.totalSlots - 1);
  if (isZoomed) { ctx.save(); clipPlotRect(ctx, mr.x, pr.y, mr.w, pr.h); }
  (o.overlays || []).forEach((ov) => { if (Array.isArray(ov?.pct)) { ctx.save(); strokePctLine(ctx, layout, ov.pct, i0, Math.min(ov.pct.length - 1, i1), resolveColor(ov.color || pal.accent, pal, o.doc), 1.2); ctx.restore(); } });
  if (!series.isPreOpenPlaceholder) {
    ctx.save();
    withCanvasAlpha(ctx, 0.9, () => strokePctLine(ctx, layout, series.avgPct, i0, i1, pal.warn, compact ? 1.0 : 1.2, series.days > 1 ? (i) => i > 0 && i % series.slotsPerDay === 0 : null));
    ctx.restore();
    const linePts = new Array(i1 - i0 + 1);
    for (let i = i0; i <= i1; i += 1) linePts[i - i0] = series.pct[i] == null ? null : { x: layout.slotToX(i), y: layout.pctToY(series.pct[i]), pct: series.pct[i] };
    const segs = splitZeroSegments(linePts, zeroY ?? midY);
    strokeSegs(ctx, segs.up, pal.up, compact ? 1.4 : 1.6); strokeSegs(ctx, segs.down, pal.down, compact ? 1.4 : 1.6);
    if (mr.w / Math.max(1, layout.viewEnd - layout.viewStart + 1) >= 7) {
      for (let i = layout.viewStart; i <= layout.viewEnd; i += 1) { const pt = linePts[i - i0]; if (pt?.y != null) dot(ctx, pt.x, pt.y, 1.8, pt.pct >= 0 ? pal.up : pal.down); }
    } else if (series.filled === 1 && series.lastIdx >= i0 && series.lastIdx <= i1 && linePts[series.lastIdx - i0]) {
      const p0 = linePts[series.lastIdx - i0]; dot(ctx, p0.x, p0.y, 2, p0.pct >= 0 ? pal.up : pal.down);
    }
  }
  if (isZoomed) ctx.restore();
  if (!series.isMulti) {
    const preWait = series.filled === 0 || series.isPreOpenPlaceholder;
    const hint = preWait ? (compact ? (mr.w >= 48 ? '竞价中' : '') : (mr.w >= 180 ? '集合竞价中 (09:15–09:25)，09:30 开盘后绘制连续分时' : '')) : (!compact && series.auction.length > 0 && series.filled <= 2 && series.maxVol > 0 && mr.w >= 180 ? '竞价已撮合，等待 09:30 连续开盘' : '');
    if (hint) withCanvasAlpha(ctx, 0.72, () => { ctx.fillStyle = pal.dim; ctx.font = compact ? '10px sans-serif' : '12px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(hint, mr.x + mr.w * 0.5, midY - 14); });
  }
  if (layout.showAuction) drawCallAuction(ctx, layout, series.auction, bounds.preClose, pal);
  drawSubBands(ctx, layout, series, pal, o.crosshair?.slotIdx ?? series.lastIdx);
  paintIntradayTradeMarkers(ctx, layout, series, o.trades, pal);
  ctx.save(); ctx.font = '10px sans-serif'; ctx.textBaseline = 'middle';
  (compact ? [0, 2, 4] : [0, 1, 2, 3, 4]).forEach((step) => {
    const frac = step / 4, y = pr.y + pr.h * frac, px = bounds.hi - frac * (bounds.hi - bounds.lo);
    const rawPc = bounds.preClose > 0 ? (px / bounds.preClose - 1) * 100 : 0, pc = Math.abs(rawPc) < 0.0005 ? 0 : rawPc, pctTxt = `${pc > 0 ? '+' : ''}${pc.toFixed(2)}%`;
    ctx.fillStyle = pc > 0.001 ? pal.up : (pc < -0.001 ? pal.down : pal.dim);
    if (compact) {
      if (layout.padL >= 30) { ctx.textAlign = 'right'; ctx.fillText(pctTxt, layout.padL - 3, y); }
      else { ctx.textAlign = 'left'; ctx.fillText(pctTxt, pr.x + 3, step === 0 ? pr.y + 7 : (step === 4 ? pr.y + pr.h - 7 : y)); }
    } else {
      const ty = step === 0 ? pr.y + 4 : y;
      ctx.textAlign = 'right'; ctx.fillText(px.toFixed(2), layout.padL - 6, ty);
      ctx.textAlign = 'left'; ctx.fillText(pctTxt, W - layout.padR + 6, ty);
    }
  });
  if (layout.showTimeAxis) {
    const ty = H - layout.padB - 2; ctx.fillStyle = pal.dim; ctx.textBaseline = 'bottom';
    if (layout.showAuction && layout.auctionRect?.w >= 54) { ctx.textAlign = 'center'; ctx.fillText(layout.auctionRect.w >= 86 ? '竞价 09:15-25' : '09:15-25', layout.auctionRect.x + layout.auctionRect.w * 0.5, ty); }
    const ticks = isZoomed ? zoomTicks : (series.days === 1 ? singleTicks : null);
    if (ticks) ticks.forEach(([s, lbl, al]) => { ctx.textAlign = al || 'center'; ctx.fillText(lbl, layout.slotToX(s), ty); });
    else {
      const step = (mr.w / Math.max(1, series.days) < 42) ? Math.max(2, Math.ceil(42 / Math.max(1, mr.w / series.days))) : 1;
      series.dayDates.forEach((d8, di) => { if (step > 1 && (series.days - 1 - di) % step !== 0) return; ctx.textAlign = 'center'; ctx.fillText(d8.length >= 8 ? `${d8.slice(4, 6)}-${d8.slice(6, 8)}` : d8, layout.slotToX(di * series.slotsPerDay + Math.floor(series.slotsPerDay / 2)), ty); });
    }
  }
  if (o.crosshair?.x != null && o.crosshair?.y != null) {
    const ch = o.crosshair; ctx.setLineDash([4, 3]);
    withCanvasAlpha(ctx, 0.75, () => { ctx.strokeStyle = pal.dim; ctx.lineWidth = 1; line(ctx, ch.x, pr.y, ch.x, H - layout.timeH); if (ch.y >= pr.y && ch.y <= pr.y + pr.h) line(ctx, pr.x, ch.y, pr.x + pr.w, ch.y); });
    ctx.setLineDash([]);
    if (ch.slotIdx != null && ch.slotIdx >= layout.viewStart && ch.slotIdx <= layout.viewEnd && series.pct[ch.slotIdx] != null) {
      const cy = layout.pctToY(series.pct[ch.slotIdx]);
      if (cy != null && cy >= pr.y - 1 && cy <= pr.y + pr.h + 1) dot(ctx, layout.slotToX(ch.slotIdx), cy, 3, series.pct[ch.slotIdx] >= 0 ? pal.up : pal.down);
    }
  }
  ctx.restore();
  return { layout, series, bounds, zoomView, zoomBadgeRect: (!compact && (isZoomed || series.days > 1)) ? drawZoomBadge(ctx, layout, series, zoomView, pal) : null, placed };
}

export function createIntradayChart(containerEl, store, dataCache, callbacks) {
  const cb = callbacks || {}, doc = containerEl?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  if (!containerEl || !doc) {
    const noop = () => {}, rNull = () => null, r1 = () => 1;
    return { setData: noop, setMultiTape: noop, setDayCount: r1, getDayCount: r1, getMaxDays: r1, getActiveSeries: rNull, setVolDiff: noop, setChips: noop, setTrades: noop, setExtraLines: noop, setPreviewLine: noop, clearPreviewLine: noop, setHideCostPill: noop, setHelperHover: noop, hitTestHelper: rNull, clearSolo: noop, getSolo: rNull, resetZoom: () => false, getZoomView: rNull, getLastPrice: rNull, getRightAxisWidth: () => 56, getMainPaneHeight: () => 360, applyTheme: noop, priceAtY: rNull, yOfPrice: rNull, resize: noop, repaint: noop, destroy: noop };
  }
  const canvas = doc.createElement('canvas'); canvas.className = 'klv2-pane-canvas'; canvas.style.cssText = 'display:block;width:100%;height:100%;'; containerEl.appendChild(canvas);
  let pal = readPalette(doc), destroyed = false, inRepaint = false, curPayload = null, multiTape = null, curOpts = {}, curVolDiff = null, curChips = null;
  let curTrades = [], curExtraLines = [], curPreview = null, curCross = null, soloSub = null, lastRes = null, hoverLineId = null, hideCostPill = false;
  let dayCount = 1, zoomView = null, dragPan = null, wheelAcc = 0, wheelTs = 0, roRaf = 0;
  const stGet = () => store?.get?.() || null;
  const ptOf = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const getMaxDays = () => {
    if (multiTape?.days?.length) {
      const a = curPayload && !Array.isArray(curPayload.days) ? String(curPayload.date || '').replace(/\D/g, '').slice(0, 8) : '';
      return clamp(a.length === 8 ? multiTape.days.filter((d) => String(d?.date || '').replace(/\D/g, '').slice(0, 8) <= a).length : multiTape.days.length, 1, 10);
    }
    return Array.isArray(curPayload?.days) ? clamp(curPayload.days.length, 1, 10) : 1;
  };
  const hitZoomBadge = (x, y) => { const b = lastRes?.zoomBadgeRect; return !!(b && x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h); };
  const canDragHit = (h) => !!(h && !h.locked && (h.raw?.draggable !== undefined ? h.raw.draggable : h.kind === 'cost'));
  const hitTestHelper = (y, x, tol = 8) => hitTestPlacedLines(lastRes?.placed, y, tol, x);
  const syncCursor = (x, y) => {
    if (!canvas.style || curOpts.compact) return;
    if (dragPan?.moved) { canvas.style.cursor = 'grabbing'; return; }
    if (x != null && y != null && hitZoomBadge(x, y)) { canvas.style.cursor = 'pointer'; return; }
    if (y != null && canDragHit(hitTestHelper(y, x, 7))) { canvas.style.cursor = 'ns-resize'; return; }
    const lay = lastRes?.layout;
    canvas.style.cursor = (lay && (isZoomedView(zoomView, lay.totalSlots) || typeof cb.onStepDay === 'function') && x != null && x >= lay.mainRect.x && x <= lay.mainRect.x + lay.mainRect.w) ? 'grab' : '';
  };
  const repaint = () => {
    if (destroyed || inRepaint) return;
    inRepaint = true;
    try {
      const st = stGet() || {}, cfgSub = st.settings?.tools?.intradaySub, subPanes = Array.isArray(curOpts.subPanes) ? curOpts.subPanes : (Array.isArray(cfgSub) ? cfgSub : ['vol']);
      if (soloSub && !subPanes.includes(soloSub)) soloSub = null;
      let dynPadT = curOpts.padT;
      if (dynPadT == null && !curOpts.compact && containerEl.querySelector && canvas.getBoundingClientRect) {
        const hud = containerEl.querySelector('.klv2-hud');
        if (hud && !hud.hidden && hud.getBoundingClientRect) {
          const hr = hud.getBoundingClientRect(), cr = canvas.getBoundingClientRect();
          if (hr.height > 0 && cr.height > 0 && hr.bottom > cr.top) dynPadT = Math.min(Math.round(cr.height * 0.36), Math.max(26, Math.ceil(hr.bottom - cr.top) + 6));
        }
      }
      lastRes = paintIntradayCanvas(canvas, resolveIntradayTapePayload(curPayload, multiTape, dayCount), {
        ...curOpts, ...(dynPadT != null ? { padT: dynPadT } : {}), doc, palette: pal, subPanes, soloSub, zoomView: dayCount > 1 ? null : zoomView,
        volDiff: curVolDiff || curOpts.volDiff || null, volDiffOn: st.volDiffOn !== false, chips: curChips,
        showChips: !!(curOpts.showChips || st.settings?.tools?.intradayChips), trades: curTrades, extraLines: curExtraLines, previewLine: curPreview, hoverLineId, hideCostPill, crosshair: curCross,
      });
      if (lastRes?.series?.ok && dayCount === 1) zoomView = lastRes.zoomView || null;
      cb.onViewportChange?.();
    } finally { inRepaint = false; }
  };
  const resetZoom = () => {
    if (!zoomView && dayCount <= 1) return false;
    const prevDc = dayCount; zoomView = null; dayCount = 1; dragPan = null; wheelAcc = 0;
    if (curCross?.slotIdx != null) curCross = null;
    repaint(); if (prevDc !== 1) cb.onDayCountChange?.(1, lastRes?.series);
    if (!curCross) cb.onCrosshair?.(null); return true;
  };
  const emitCross = (x, y) => {
    if (!lastRes?.layout || !lastRes?.series) return;
    const { layout, series } = lastRes;
    if (layout.inAuctionX(x) && series.auction.length) {
      const n = series.auction.length, ai = clamp(Math.round(((x - layout.auctionRect.x) / Math.max(1, layout.auctionRect.w)) * (n - 1)), 0, n - 1), a = series.auction[ai];
      curCross = { x: layout.auctionIndexToX(ai, n), y, auctionIdx: ai, slotIdx: null }; repaint();
      cb.onCrosshair?.({ inAuction: true, isMultiDay: false, dayCount: 1, auctionIdx: ai, time: String(a.t || '').slice(-8), date: series.date, price: a.price, pct: layout.preClose > 0 ? (a.price / layout.preClose - 1) * 100 : null, matched: a.matched ?? a.volume, unmatched: a.unmatched, unDir: a.un_dir, x, y });
      return;
    }
    const slot = layout.xToSlot(x);
    if (slot == null) { curCross = null; repaint(); cb.onCrosshair?.(null); return; }
    curCross = { x: layout.slotToX(slot), y, slotIdx: slot, auctionIdx: null }; repaint();
    if (typeof cb.onCrosshair === 'function') {
      const vd = series.days > 1 ? null : curVolDiff, td = vd?.cum?.[slot] ?? null, bs = vd?.base?.[slot] ?? null;
      cb.onCrosshair({ inAuction: false, isMultiDay: series.days > 1, dayCount: series.days, slotIdx: slot, time: series.times[slot] || '', date: series.dates[slot] || series.date, price: series.close[slot], pct: series.pct[slot], avg: series.avg[slot], volume: series.vol[slot], amount: series.amt[slot], cumAmt: series.cumAmt[slot], cumVol: series.cumVol[slot], cumAmtText: fmtCompactAmt(series.cumAmt[slot]), volDiffRatio: (td != null && bs > 0) ? (td / bs) : null, volDiffRatioText: ratioText(td, bs), volDiffDelta: vd?.diff?.[slot] ?? null, volDiffUnit: vd ? vd.unit : 'amount', x, y });
    }
  };
  const onMove = (e) => {
    const { x, y } = ptOf(e);
    if (dragPan && (dragPan.pointerId == null || e.pointerId == null || e.pointerId === dragPan.pointerId)) {
      const lay = lastRes?.layout, ser = lastRes?.series, dx = x - dragPan.lastX; dragPan.lastX = x;
      if (dragPan.mode === 'pan' && lay && ser && isZoomedView(zoomView, ser.totalSlots) && lay.mainRect.w > 0 && dx !== 0) {
        const panned = panIntradayView(zoomView, ser.totalSlots, (-dx / (lay.mainRect.w / Math.max(1, zoomView.end - zoomView.start))) + dragPan.rem);
        dragPan.rem = panned.remainder;
        if (panned.view && (panned.view.start !== zoomView.start || panned.view.end !== zoomView.end)) { zoomView = panned.view; repaint(); }
      } else if (dragPan.mode === 'day' && lay && dx !== 0) {
        dragPan.accX += dx; if (!dragPan.moved && Math.abs(dragPan.accX) >= 4) { dragPan.moved = true; syncCursor(x, y); }
        const stepPx = clamp(lay.mainRect.w / clamp(ser?.days || dayCount || 1, 2, 5), 88, 180);
        if (dragPan.accX >= stepPx) { dragPan.accX = Math.min(stepPx * 0.35, dragPan.accX - stepPx); cb.onStepDay?.(-1); }
        else if (dragPan.accX <= -stepPx) { dragPan.accX = Math.max(-stepPx * 0.35, dragPan.accX + stepPx); cb.onStepDay?.(1); }
      }
      emitCross(x, y); return;
    }
    syncCursor(x, y);
    const hHit = hitTestHelper(y, x, 7), nextId = hHit ? hHit.id : null;
    if (nextId !== hoverLineId) { hoverLineId = nextId; cb.onHelperLineHover?.(hHit); }
    emitCross(x, y);
  };
  const onPtrUp = (e) => {
    if (!dragPan || (dragPan.pointerId != null && e?.pointerId != null && e.pointerId !== dragPan.pointerId)) return;
    try { if (e?.pointerId != null) canvas.releasePointerCapture?.(e.pointerId); } catch (_) {}
    dragPan = null;
    if (e && canvas.getBoundingClientRect) { const p = ptOf(e); syncCursor(p.x, p.y); } else syncCursor(null, null);
  };
  const onLeave = () => {
    if (dragPan) return;
    const hadH = hoverLineId != null; hoverLineId = null; if (hadH) cb.onHelperLineHover?.(null); syncCursor(null, null);
    if (!curCross && !hadH) return;
    curCross = null; repaint(); cb.onCrosshair?.(null);
  };
  const onPtrDown = (e) => {
    if (e.button !== 0 || curOpts.compact) return;
    const { x, y } = ptOf(e);
    if (hitZoomBadge(x, y)) { resetZoom(); syncCursor(x, y); e.preventDefault?.(); e.stopPropagation?.(); return; }
    const lineDown = cb.onHelperLinePointerDown || cb.onCostLinePointerDown;
    if (typeof lineDown === 'function') { const hHit = hitTestHelper(y, x, 7); if (canDragHit(hHit) && lineDown(e, hHit)) { e.preventDefault?.(); e.stopPropagation?.(); return; } }
    const lay = lastRes?.layout, ser = lastRes?.series;
    if (lay && ser && x >= lay.mainRect.x && x <= lay.mainRect.x + lay.mainRect.w && y >= lay.priceRect.y && y <= lay.h) {
      const zoomed = dayCount === 1 && isZoomedView(zoomView, ser.totalSlots);
      if (zoomed || typeof cb.onStepDay === 'function') {
        dragPan = { mode: zoomed ? 'pan' : 'day', pointerId: e.pointerId, lastX: x, rem: 0, accX: 0, moved: zoomed };
        try { if (e.pointerId != null) canvas.setPointerCapture?.(e.pointerId); } catch (_) {}
        syncCursor(x, y); e.preventDefault?.();
      }
    }
  };
  const onWheel = (e) => {
    if (curOpts.compact) return;
    const lay = lastRes?.layout, ser = lastRes?.series;
    if (!lay || !ser?.ok || !(ser.totalSlots > 2)) return;
    const rawDy = Number(e.deltaY) || 0, dy = e.deltaMode === 1 ? rawDy * 33 : (e.deltaMode === 2 ? rawDy * 300 : rawDy);
    if (!dy) return;
    e.preventDefault?.(); e.stopPropagation?.();
    const { x, y } = ptOf(e), anchorFrac = lay.mainRect.w > 0 ? clamp((x - lay.mainRect.x) / lay.mainRect.w, 0, 1) : 0.5;
    const next = stepWheelState({ dayCount, subZoom: zoomView, acc: wheelAcc, ts: wheelTs }, dy, anchorFrac, ser.slotsPerDay || SLOT_N, getMaxDays(), Date.now());
    wheelAcc = next.acc; wheelTs = next.ts;
    if (next.needMulti) { cb.onNeedMultiTape?.(next.wantDays); if (!multiTape) cb.onZoomOutMore?.(); return; }
    if (next.changed) {
      const dcChanged = next.dayCount !== dayCount; dayCount = next.dayCount; zoomView = next.subZoom;
      if (dcChanged) curCross = null;
      repaint(); syncCursor(x, y);
      if (dcChanged) cb.onDayCountChange?.(dayCount, lastRes?.series);
      if (x >= lay.mainRect.x - 4 && x <= lay.mainRect.x + lay.mainRect.w + 4) emitCross(x, y);
    }
  };
  const onCtx = (e) => {
    e.preventDefault(); e.stopPropagation();
    const { x, y } = ptOf(e), layout = lastRes?.layout, series = lastRes?.series, slot = layout?.xToSlot(x) ?? null;
    cb.onRightClick?.({ price: layout?.priceAtY(y) ?? null, x, y, clientX: e.clientX, clientY: e.clientY, time: (series && slot != null) ? (series.times[slot] || '') : '', event: e });
  };
  const onDbl = (e) => {
    const lay = lastRes?.layout; if (!lay || lay.compact) return;
    const { x, y } = ptOf(e);
    const hit = lay.subRects ? Object.keys(lay.subRects).find((k) => { const r = lay.subRects[k]; return r && x >= r.x && x <= r.x + r.w && y >= r.y - 4 && y <= r.y + r.h; }) : null;
    if (hit) { soloSub = soloSub === hit ? null : hit; e.preventDefault?.(); e.stopPropagation?.(); repaint(); return; }
    const pr = lay.priceRect;
    if (pr && (isZoomedView(zoomView, lay.totalSlots) || dayCount > 1) && x >= pr.x && x <= pr.x + pr.w && y >= pr.y && y <= pr.y + pr.h) { resetZoom(); syncCursor(x, y); e.preventDefault?.(); e.stopPropagation?.(); }
  };
  const evs = [['pointerdown', onPtrDown], ['pointermove', onMove], ['pointerup', onPtrUp], ['pointercancel', onPtrUp], ['pointerleave', onLeave], ['contextmenu', onCtx], ['dblclick', onDbl], ['wheel', onWheel, { passive: false }]];
  evs.forEach(([t, fn, o]) => canvas.addEventListener(t, fn, o));
  const scheduleRepaint = () => { if (roRaf || destroyed) return; roRaf = (typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 16))(() => { roRaf = 0; if (!destroyed) repaint(); }); };
  const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(scheduleRepaint) : null; ro?.observe(containerEl);
  const unsub = store?.on?.(['volDiffOn', 'volDiffBase', 'settings'], () => { if (!destroyed) repaint(); }) || (() => {});
  return {
    setData(payload, opts) {
      const o = opts || {}; curPayload = payload; curOpts = { ...curOpts, emptyTitle: '', emptyText: '', ...o };
      if (o.multiTape !== undefined) multiTape = Array.isArray(o.multiTape?.days) ? syncMultiTapeWithLive(o.multiTape, payload) : null;
      else if (multiTape) multiTape = syncMultiTapeWithLive(multiTape, payload);
      if (o.dayCount != null) dayCount = clamp(Math.round(Number(o.dayCount) || 1), 1, 10);
      if (!(o.soft || o.preserveCrosshair)) { curCross = null; zoomView = null; wheelAcc = 0; if (!o.keepDayCount && o.dayCount == null) dayCount = 1; if (!(o.keepDayCount && dragPan?.mode === 'day')) dragPan = null; }
      repaint();
    },
    setMultiTape(tape) { multiTape = Array.isArray(tape?.days) ? syncMultiTapeWithLive(tape, curPayload) : null; repaint(); },
    setDayCount(n, opts) { const next = clamp(Math.round(Number(n) || 1), 1, 10); if (next === dayCount && !zoomView) return dayCount; dayCount = next; zoomView = null; wheelAcc = 0; curCross = null; repaint(); if (!opts?.silent) cb.onDayCountChange?.(dayCount, lastRes?.series); return dayCount; },
    getDayCount: () => dayCount, getMaxDays, getActiveSeries: () => lastRes?.series || null,
    setVolDiff(v) { curVolDiff = v || null; repaint(); }, setChips(vp, ticks) { curChips = (vp || ticks) ? { vp: vp || null, ticks: ticks || null } : null; repaint(); },
    setTrades(t) { curTrades = Array.isArray(t) ? t : (Array.isArray(t?.points) ? t.points : []); repaint(); },
    setExtraLines(l) { curExtraLines = Array.isArray(l) ? l : []; repaint(); },
    setPreviewLine(price, side, label) {
      const p = finite(price), next = p > 0 ? { price: p, side: side || 'preview', label: label || p.toFixed(2) } : null;
      if ((!curPreview && !next) || (curPreview && next && curPreview.price === next.price && curPreview.side === next.side && curPreview.label === next.label)) return;
      curPreview = next; repaint();
    },
    clearPreviewLine() { if (curPreview) { curPreview = null; repaint(); } }, setHideCostPill(on) { if (hideCostPill !== !!on) { hideCostPill = !!on; repaint(); } },
    setHelperHover(id) { const next = id || null; if (hoverLineId !== next) { hoverLineId = next; repaint(); } }, resetZoom, getZoomView: () => (zoomView ? { ...zoomView } : null),
    getLastPrice() { const s = lastRes?.series; return (s?.lastIdx >= 0 && s.close[s.lastIdx] > 0) ? s.close[s.lastIdx] : (s?.preClose > 0 ? s.preClose : null); },
    getRightAxisWidth: () => (Number.isFinite(lastRes?.layout?.padR) ? Math.ceil(lastRes.layout.padR) : 56),
    getMainPaneHeight: () => (lastRes?.layout?.priceRect ? Math.ceil(lastRes.layout.priceRect.y + lastRes.layout.priceRect.h) : (containerEl.clientHeight || 360)),
    clearSolo() { if (soloSub != null) { soloSub = null; repaint(); } }, getSolo: () => soloSub, applyTheme() { pal = readPalette(doc); repaint(); },
    priceAtY: (y) => lastRes?.layout?.priceAtY(y) ?? null, yOfPrice: (p) => lastRes?.layout?.priceToY(p) ?? null, hitTestHelper: (y, x) => hitTestHelper(y, x, 8), resize: repaint, repaint,
    destroy() {
      if (destroyed) return;
      destroyed = true; dragPan = null; unsub(); if (roRaf && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(roRaf);
      try { ro?.disconnect(); } catch (e) {}
      evs.forEach(([t, fn]) => canvas.removeEventListener(t, fn));
      canvas.parentNode?.removeChild(canvas);
    },
  };
}
