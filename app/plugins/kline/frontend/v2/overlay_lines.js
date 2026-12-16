/**
 * K线 v2 主题化辅助线渲染与买卖点小圆点/标签系统（纯 ESM，零裸色值，Node 可单测）。
 */
import { COLOR_TOKENS, readCssToken, readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';

const TOKEN_TO_KEY = Object.fromEntries(Object.entries(COLOR_TOKENS).map(([k, v]) => [v, k]));
const num = (v) => (v == null || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
export const HELPER_LINE_KINDS = Object.freeze(['cost', 'order', 'tpsl', 'cond', 'alert', 'preview']);
const KIND_CFG = Object.freeze({ cost: [[6, 4], 0.58], order: [[4, 4], 0.54], tpsl: [[2, 3], 0.54], cond: [[2, 3], 0.54], alert: [[1, 3], 0.52], preview: [[4, 3], 0.90] });

export function resolveColor(raw, pal, doc) {
  const p = pal || readPalette(doc);
  if (!raw) return p.fg;
  if (Object.prototype.hasOwnProperty.call(p, raw) && typeof p[raw] === 'string') return p[raw];
  const s = String(raw).trim(), m = /^var\(\s*(--[\w-]+)\s*(?:,([^)]+))?\)$/.exec(s);
  if (!m) return s;
  const key = TOKEN_TO_KEY[m[1]]; if (key && p[key]) return p[key];
  const d = doc || (typeof document !== 'undefined' ? document : null), win = d?.defaultView || (typeof window !== 'undefined' ? window : null);
  const resolved = (d?.documentElement && typeof win?.getComputedStyle === 'function') ? readCssToken(win.getComputedStyle(d.documentElement), m[1]) : '';
  return resolved || p.fg;
}

export function formatDeltaPct(price, refPrice) {
  const p = num(price), r = num(refPrice);
  if (!(p > 0) || !(r > 0)) return '';
  const pct = ((p - r) / r) * 100;
  return (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%';
}

export function helperLineSpec(raw, pal, doc, lastPrice) {
  const it = raw && typeof raw === 'object' ? raw : {}, p = pal || readPalette(doc), price = num(it.price);
  if (!(price > 0)) return null;
  const rk = String(it.kind || 'cost').toLowerCase(), kind = KIND_CFG[rk] ? rk : 'cost';
  const side = String(it.side || '').toLowerCase(), ct = String(it.condType || it.type || '').toLowerCase();
  let defaultCol = p.accent;
  if (kind === 'order') defaultCol = (side === 'sell' || side === 's') ? p.down : p.up;
  else if (kind === 'tpsl' || kind === 'cond') defaultCol = (side === 'tp' || side === 'buy' || /take_profit|breakout_buy|rebound_buy/.test(ct)) ? p.up : ((side === 'sl' || side === 'sell' || /stop_loss|trailing_sell|breakeven_stop|ma5_break/.test(ct)) ? p.down : p.accent);
  else if (kind === 'alert') defaultCol = p.warn;
  else if (kind === 'preview') defaultCol = (side === 'buy' || side === 'tp') ? p.up : ((side === 'sell' || side === 'sl') ? p.down : (side === 'alert' ? p.warn : p.accent));
  const [defDash, defAlpha] = KIND_CFG[kind], color = it.color ? resolveColor(it.color, p, doc) : defaultCol;
  const dash = Array.isArray(it.dash) ? it.dash : defDash, normalAlpha = num(it.alpha) != null ? clamp(Number(it.alpha), 0.2, 1) : defAlpha;
  const id = it.id != null ? String(it.id) : `${kind}:${price.toFixed(4)}:${it.label || ''}`, locked = !!it.locked;
  let pillText = String(it.label || '').trim() || `${kind === 'cost' ? '成本' : (kind === 'order' ? (side === 'sell' ? '卖单' : '买单') : (kind === 'alert' ? '预警' : (kind === 'preview' ? '参考' : '条件')))} ${price.toFixed(2)}`;
  if (kind === 'preview' && it.showDelta !== false && lastPrice > 0 && !pillText.includes('%')) { const dt = formatDeltaPct(price, lastPrice); if (dt) pillText += ' ' + dt; }
  const cleanLabel = pillText.replace(/^🔒\s*/, '');
  if (locked && kind !== 'preview' && !pillText.startsWith('🔒')) pillText = '🔒 ' + pillText;
  return { id, kind, price, color, dash, normalAlpha, hoverAlpha: 1.0, pillText, cleanLabel, locked, skipPill: !!it.skipPill, visible: it.visible !== false, raw: it };
}

export function layoutRightPills(items, minY, maxY, pillH = 16) {
  const arr = (Array.isArray(items) ? items : []).filter((x) => x && Number.isFinite(x.y)).map((x, idx) => ({ ...x, _idx: idx, drawY: x.y }));
  if (!arr.length) return [];
  const gap = pillH + 2, lo = Number.isFinite(minY) ? minY + pillH * 0.5 : pillH * 0.5, hi = Number.isFinite(maxY) ? Math.max(lo, maxY - pillH * 0.5) : 9999;
  arr.sort((a, b) => a.y - b.y || a._idx - b._idx);
  for (let i = 0; i < arr.length; i += 1) { arr[i].drawY = clamp(arr[i].drawY, lo, hi); if (i > 0 && arr[i].drawY - arr[i - 1].drawY < gap) arr[i].drawY = Math.min(hi, arr[i - 1].drawY + gap); }
  for (let i = arr.length - 2; i >= 0; i -= 1) if (arr[i + 1].drawY - arr[i].drawY < gap) arr[i].drawY = Math.max(lo, arr[i + 1].drawY - gap);
  return arr;
}

function roundRectPath(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w * 0.5, h * 0.5);
  ctx.beginPath(); ctx.moveTo(x + rr, y); ctx.lineTo(x + w - rr, y); ctx.quadraticCurveTo(x + w, y, x + w, y + rr);
  ctx.lineTo(x + w, y + h - rr); ctx.quadraticCurveTo(x + w, y + h, x + w - rr, y + h);
  ctx.lineTo(x + rr, y + h); ctx.quadraticCurveTo(x, y + h, x, y + h - rr); ctx.lineTo(x, y + rr); ctx.quadraticCurveTo(x, y, x + rr, y); ctx.closePath();
}
function drawPillBox(ctx, rx, ry, pw, ph, rad, bg, stroke, lw, dash, bgA, stA) {
  withCanvasAlpha(ctx, bgA, () => { ctx.fillStyle = bg; roundRectPath(ctx, rx, ry, pw, ph, rad); ctx.fill(); });
  withCanvasAlpha(ctx, stA, () => { ctx.setLineDash(dash); ctx.strokeStyle = stroke; ctx.lineWidth = lw; roundRectPath(ctx, rx + 0.5, ry + 0.5, Math.max(1, pw - 1), Math.max(1, ph - 1), rad); ctx.stroke(); ctx.setLineDash([]); });
}

export function paintHelperLines(ctx, opts) {
  const o = opts || {}; if (!ctx || typeof o.priceToY !== 'function') return [];
  const pal = o.palette || readPalette(o.doc), hr = num(o.hr) > 0 ? Number(o.hr) : 1, vr = num(o.vr) > 0 ? Number(o.vr) : 1;
  const xLeft = num(o.xLeft) ?? 0, xRight = num(o.xRight) ?? 0, yMin = num(o.yMin) ?? 0, yMax = num(o.yMax) ?? 0;
  if (!(xRight > xLeft + 8) || !(yMax > yMin + 8)) return [];
  const all = (Array.isArray(o.lines) ? o.lines : []).map((ln) => helperLineSpec(ln, pal, o.doc, o.lastPrice)).filter((sp) => sp?.visible);
  if (o.preview) { const pSp = helperLineSpec({ ...o.preview, kind: 'preview' }, pal, o.doc, o.lastPrice); if (pSp) all.push(pSp); }
  if (!all.length) return [];
  const placed = [];
  all.forEach((sp) => {
    const rawY = o.priceToY(sp.price); if (rawY == null || !Number.isFinite(rawY)) return;
    let yCss = rawY, clamped = '';
    if (rawY < yMin || rawY > yMax) { if (sp.kind !== 'preview') return; clamped = rawY < yMin ? 'top' : 'bottom'; yCss = clamped === 'top' ? Math.min(yMax, yMin + 8) : Math.max(yMin, yMax - 8); }
    const isHot = sp.kind === 'preview' || (o.hoverId && sp.id === o.hoverId) || !!sp.raw.highlight;
    placed.push({ spec: sp, y: yCss, rawY, clamped, isHot, skipPill: sp.skipPill || (!sp.locked && o.hideCostPill && sp.kind === 'cost' && !sp.raw.forcePill), pillBox: null, _pIdx: placed.length });
  });
  if (!placed.length) return [];
  ctx.save();
  placed.forEach(({ spec, y, isHot }) => {
    const py = Math.round(y * vr) + 0.5;
    ctx.setLineDash(spec.dash.map((d) => Math.max(1, Math.round(d * hr))));
    ctx.lineWidth = Math.max(1, Math.round((isHot && spec.kind === 'preview' ? 1.2 : 1) * vr));
    withCanvasAlpha(ctx, isHot ? spec.hoverAlpha : spec.normalAlpha, () => { ctx.strokeStyle = spec.color; ctx.beginPath(); ctx.moveTo(Math.round(xLeft * hr), py); ctx.lineTo(Math.round(xRight * hr), py); ctx.stroke(); });
  });
  ctx.setLineDash([]);
  const pillH = 16, stacked = layoutRightPills(placed.filter((it) => !it.skipPill), yMin + 4, yMax - 4, pillH);
  ctx.font = `600 ${Math.max(9, Math.round(10 * vr))}px ui-monospace, SFMono-Regular, Consolas, sans-serif`; ctx.textBaseline = 'middle'; ctx.textAlign = 'right';
  const padX = Math.round(5 * hr), ph = Math.round(pillH * vr), rad = Math.round(3 * Math.min(hr, vr)), lw = Math.max(1, Math.round(hr));
  stacked.forEach((stIt) => {
    const { spec, drawY, isHot, clamped } = stIt, txt = (clamped === 'top' ? '▲ ' : (clamped === 'bottom' ? '▼ ' : '')) + spec.pillText;
    const pw = Math.round((ctx.measureText ? ctx.measureText(txt).width : txt.length * 6.2 * hr) + padX * 2);
    const rx = Math.round(xRight * hr) - pw - Math.round(3 * hr), ry = Math.round(drawY * vr - ph * 0.5);
    if (placed[stIt._pIdx]) placed[stIt._pIdx].pillBox = { x: rx / hr, y: ry / vr, w: pw / hr, h: ph / vr };
    drawPillBox(ctx, rx, ry, pw, ph, rad, pal.card, spec.color, lw, [], isHot ? 0.96 : 0.84, isHot ? 0.92 : 0.46);
    withCanvasAlpha(ctx, isHot ? 1.0 : 0.88, () => { ctx.fillStyle = isHot ? spec.color : pal.fg; ctx.fillText(txt, rx + pw - padX, ry + ph * 0.54); });
  });
  ctx.restore();
  return placed;
}

export function hitTestPlacedLines(placed, yCss, tol = 7, xCss = null) {
  if (yCss == null || !Number.isFinite(yCss) || !Array.isArray(placed) || !placed.length) return null;
  const toRes = (it, inPill) => ({ id: it.spec.id, kind: it.spec.kind, price: it.spec.price, y: it.y, locked: !!it.spec.locked, cleanLabel: it.spec.cleanLabel || it.spec.pillText, pillText: it.spec.pillText, pillBox: it.pillBox || null, inPill, raw: it.spec.raw });
  if (xCss != null && Number.isFinite(xCss)) {
    let bestP = null, bestPD = Infinity;
    for (const it of placed) {
      const pb = it?.spec && it.spec.kind !== 'preview' ? it.pillBox : null;
      if (pb && xCss >= pb.x - 4 && xCss <= pb.x + pb.w + 4 && yCss >= pb.y - 4 && yCss <= pb.y + pb.h + 4) { const pd = Math.abs(pb.y + pb.h * 0.5 - yCss); if (pd < bestPD) { bestP = it; bestPD = pd; } }
    }
    if (bestP) return toRes(bestP, true);
  }
  let best = null, bestD = tol + 1;
  for (const it of placed) if (it?.spec && it.spec.kind !== 'preview') { const d = Math.abs(it.y - yCss); if (d <= tol && d < bestD) { best = it; bestD = d; } }
  return best ? toRes(best, false) : null;
}

export function createHelperLinesPrimitive(initOpts) {
  const S = { chart: null, series: null, requestUpdate: null, palette: null, doc: null, lines: [], preview: null, hoverId: null, lastPrice: null, hideCostPill: false, _placed: [], ...(initOpts || {}) };
  const req = () => { try { S.requestUpdate?.(); } catch {} };
  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series) return;
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          let paneH = bm.height / (vr || 1); try { const p0 = S.chart.panes?.()?.[0]; if (p0?.getHeight?.() > 0) paneH = p0.getHeight(); } catch {}
          S._placed = paintHelperLines(ctx, { lines: S.lines, preview: S.preview, hoverId: S.hoverId, lastPrice: S.lastPrice, hideCostPill: S.hideCostPill, palette: S.palette || readPalette(S.doc), doc: S.doc, hr, vr, xLeft: 0, xRight: bm.width / (hr || 1), yMin: 4, yMax: Math.max(24, paneH - 4), priceToY: (p) => { try { return S.series.priceToCoordinate(p); } catch { return null; } } });
        });
      },
    }),
  };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; S._placed = []; },
    paneViews: () => [view], update(next) { if (next && typeof next === 'object') Object.assign(S, next); req(); },
    setPalette(pal) { S.palette = pal || null; req(); }, setHover(id) { const n = id || null; if (S.hoverId !== n) { S.hoverId = n; req(); } },
    hitTest: (yCss, tol = 7, xCss = null) => hitTestPlacedLines(S._placed, yCss, tol, xCss), getState: () => S,
  };
}

// ---- 买卖点小圆点与防重叠标签渲染 ----
const pad2 = (n) => (n < 10 ? '0' + n : String(n));
const normD8 = (v) => { const s = String(v ?? ''), m = /(\d{4})[-/]?(\d{2})[-/]?(\d{2})/.exec(s); if (m) return m[1] + m[2] + m[3]; const d = s.replace(/\D/g, ''); return d.length >= 8 ? d.slice(0, 8) : ''; };
const validHM = (h, mi) => (h >= 0 && h <= 23 && mi >= 0 && mi <= 59) ? `${pad2(h)}:${pad2(mi)}` : '';
const parseHM = (t) => { const m = /^(\d{1,2}):(\d{2})/.exec(String(t || '').trim()); if (!m) return null; const h = +m[1], mi = +m[2]; return (h >= 0 && h <= 23 && mi >= 0 && mi <= 59) ? h * 60 + mi : null; };
const extractHHMM = (raw) => {
  if (raw == null) return '';
  const s = String(raw).trim(), m = /(\d{1,2}):(\d{2})/.exec(s); if (m) return validHM(+m[1], +m[2]);
  const d = s.replace(/\D/g, ''); return d.length === 4 ? validHM(+d.slice(0, 2), +d.slice(2, 4)) : (d.length >= 12 ? validHM(+d.slice(8, 10), +d.slice(10, 12)) : '');
};
const isoWeekKey = (d8) => {
  if (!d8 || d8.length !== 8) return '';
  const dt = new Date(Date.UTC(+d8.slice(0, 4), +d8.slice(4, 6) - 1, +d8.slice(6, 8))); if (Number.isNaN(dt.getTime())) return '';
  dt.setUTCDate(dt.getUTCDate() - ((dt.getUTCDay() + 6) % 7)); return `${dt.getUTCFullYear()}-${pad2(dt.getUTCMonth() + 1)}-${pad2(dt.getUTCDate())}`;
};
const barMinutesOf = (b) => {
  const hm = extractHHMM(b && (b.t8 || b.t)); if (hm) return parseHM(hm);
  const sec = num(b?.time); if (sec > 86400) { const d = new Date(sec * 1000); if (!Number.isNaN(d.getTime())) { const m = d.getUTCHours() * 60 + d.getUTCMinutes(); if (m > 0) return m; } }
  return null;
};
const isBuySide = (side) => { const s = String(side || '').trim().toUpperCase(); return s === 'BUY' || s === 'B'; };
const firstKey = (obj, keys, fn, empty) => { for (const k of keys) { const v = fn(obj[k]); if (v) return v; } return empty; };
export const tradeDate8 = (tr) => (!tr || typeof tr !== 'object' ? normD8(tr) : firstKey(tr, ['date', 'trade_date', 't', 'time', 'ts', 'matched_bar', 'closed_at', 'created_at'], (v) => { const d = normD8(v); return d.length === 8 ? d : ''; }, ''));
export const tradeHHMM = (tr) => (!tr || typeof tr !== 'object' ? extractHHMM(tr) : firstKey(tr, ['t', 'time', 'ts', 'matched_bar', 'closed_at', 'created_at'], extractHHMM, ''));
export const tradePrice = (tr) => (!tr || typeof tr !== 'object' ? null : firstKey(tr, ['price', 'filled_price', 'fill_price', 'exec_price'], (v) => { const n = num(v); return n > 0 ? n : null; }, null));

export function layoutTradeBadges(items, bounds) {
  const arr = (Array.isArray(items) ? items : []).filter((x) => x && Number.isFinite(x.dotX) && Number.isFinite(x.dotY));
  if (!arr.length) return [];
  const b = bounds || {}, bw = num(b.bw) || 16, bh = num(b.bh) || 14, dotClear = 6.5;
  const xLo = (num(b.xMin) ?? 0) + bw * 0.5 + 2, xHi = Math.max(xLo, (num(b.xMax) ?? 800) - bw * 0.5 - 2);
  const yLo = (num(b.yMin) ?? 0) + bh * 0.5 + 2, yHi = Math.max(yLo, (num(b.yMax) ?? 400) - bh * 0.5 - 2), placed = [];
  const cands = [[0, 18], [0, -18], [0, 35], [0, -35], [0, 52], [0, -52], [18, 12], [-18, 12], [18, -12], [-18, -12], [22, 0], [-22, 0], [22, 26], [-22, 26], [22, -26], [-22, -26]];
  arr.map((it, idx) => ({ it, idx })).sort((a, b2) => a.it.dotX - b2.it.dotX || a.it.dotY - b2.it.dotY || a.idx - b2.idx).forEach(({ it }) => {
    let pDir = it.isBuy ? 1 : -1;
    if (it.curveY != null && Number.isFinite(it.curveY)) {
      if (it.isBuy && it.curveY > it.dotY + 2 && it.curveY < it.dotY + 26) pDir = -1;
      else if (!it.isBuy && it.curveY < it.dotY - 2 && it.curveY > it.dotY - 26) pDir = 1;
    }
    if (it.dotY + pDir * 18 < yLo || it.dotY + pDir * 18 > yHi) pDir = -pDir;
    let best = null, bestScore = Infinity;
    for (let ci = 0; ci < cands.length; ci += 1) {
      const bx = clamp(it.dotX + cands[ci][0], xLo, xHi), by = clamp(it.dotY + cands[ci][1] * pDir, yLo, yHi);
      let score = ci * 0.5;
      for (const p of placed) if (Math.abs(bx - p.badgeX) < bw + 3 && Math.abs(by - p.badgeY) < bh + 3) score += 1000;
      for (const a of arr) if (Math.abs(bx - a.dotX) < bw * 0.5 + dotClear && Math.abs(by - a.dotY) < bh * 0.5 + dotClear) score += 500;
      if (it.curveY != null && Number.isFinite(it.curveY) && Math.abs(bx - it.dotX) <= bw * 0.5 + 4 && Math.abs(by - it.curveY) < bh * 0.5 + 2) score += 40;
      if (score < bestScore) { bestScore = score; best = { bx, by }; if (score < 1) break; }
    }
    placed.push({ ...it, badgeX: best ? best.bx : it.dotX, badgeY: best ? best.by : it.dotY, bw, bh });
  });
  return placed;
}

export function paintTradeMarkers(ctx, items, opts) {
  if (!ctx || !Array.isArray(items) || !items.length) return [];
  const o = opts || {}, pal = o.palette || readPalette(o.doc), hr = num(o.hr) > 0 ? Number(o.hr) : 1, vr = num(o.vr) > 0 ? Number(o.vr) : 1, bw = 16, bh = 14;
  const placed = layoutTradeBadges(items.map((it) => ({ ...it, col: it.isBuy ? pal.up : pal.down, text: it.text || (it.isBuy ? 'B' : 'S') })), { xMin: o.xMin, xMax: o.xMax, yMin: o.yMin, yMax: o.yMax, bw, bh });
  if (!placed.length) return [];
  const s = Math.min(hr, vr), dotR = Math.max(2.6, 3.8 * s), haloR = dotR + Math.max(1.8, 2.4 * s), ringCol = pal.isDark ? pal.fgStrong : pal.card;
  const ringW = Math.max(1.25, 1.45 * s), lw = Math.max(1, Math.round(hr)), dashLead = [Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(2 * hr))], dashPaper = [Math.max(2, Math.round(3 * hr)), Math.max(1, Math.round(2 * hr))];
  const pw = Math.round(bw * hr), ph = Math.round(bh * vr), rad = Math.round(3 * s);
  ctx.save(); ctx.lineWidth = lw;
  placed.forEach((it) => { if (Math.hypot(it.badgeX - it.dotX, it.badgeY - it.dotY) > 4) { ctx.setLineDash(dashLead); withCanvasAlpha(ctx, 0.72, () => { ctx.strokeStyle = it.col; ctx.beginPath(); ctx.moveTo(it.dotX * hr, it.dotY * vr); ctx.lineTo(it.badgeX * hr, it.badgeY * vr); ctx.stroke(); }); } });
  ctx.setLineDash([]); ctx.font = `bold ${Math.max(9, Math.round(10 * vr))}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  placed.forEach((it) => { drawPillBox(ctx, Math.round(it.badgeX * hr - pw * 0.5), Math.round(it.badgeY * vr - ph * 0.5), pw, ph, rad, pal.card, it.col, lw, it.mode === 'paper' ? dashPaper : [], 0.90, 1); ctx.fillStyle = it.col; ctx.fillText(it.text, it.badgeX * hr, it.badgeY * vr + 0.5 * vr); });
  placed.forEach((it) => {
    const cx = it.dotX * hr, cy = it.dotY * vr;
    withCanvasAlpha(ctx, 0.24, () => { ctx.fillStyle = it.col; ctx.beginPath(); ctx.arc(cx, cy, haloR, 0, Math.PI * 2); ctx.fill(); });
    ctx.fillStyle = it.col; ctx.beginPath(); ctx.arc(cx, cy, dotR, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = ringCol; ctx.lineWidth = ringW; ctx.beginPath(); ctx.arc(cx, cy, dotR, 0, Math.PI * 2); ctx.stroke();
  });
  ctx.restore();
  return placed;
}

export function resolveIntradayTradeMarkers(trades, layout, series) {
  if (!Array.isArray(trades) || !trades.length || !layout || layout.compact || !series?.times?.length) return [];
  const pr = layout.priceRect, sDate = normD8(series.date), out = [];
  trades.forEach((tr) => {
    if (!tr || typeof tr !== 'object') return;
    const d8 = tradeDate8(tr); let s0 = 0, s1 = series.times.length - 1;
    if (series.isMulti) {
      if (d8.length !== 8) return; s0 = -1; s1 = -1;
      for (let k = 0; k < series.totalSlots; k += 1) if (normD8(series.dates?.[k]) === d8) { if (s0 < 0) s0 = k; s1 = k; }
      if (s0 < 0) return;
    } else if (sDate && d8 && d8 !== sDate) return;
    const hm = tradeHHMM(tr); let idx = -1;
    for (let k = s0; hm && k <= s1; k += 1) if (series.times[k] === hm) { idx = k; break; }
    if (idx < 0 && hm) {
      const tm = parseHM(hm), t0 = parseHM(series.times[s0]), t1 = parseHM(series.times[s1]);
      if (tm != null && t0 != null && tm < t0) idx = s0;
      else if (tm != null && t1 != null && tm > t1) idx = s1;
      else if (tm != null) { idx = s0; for (let k = s0; k <= s1; k += 1) { const tk = parseHM(series.times[k]); if (tk != null && tk <= tm) idx = k; } }
    }
    if (idx < layout.viewStart || idx > layout.viewEnd) return;
    const px = tradePrice(tr) ?? (num(series.close?.[idx]) > 0 ? Number(series.close[idx]) : null); if (!(px > 0)) return;
    const rawY = layout.priceToY(px); if (rawY == null || !Number.isFinite(rawY) || rawY < pr.y - 6 || rawY > pr.y + pr.h + 6) return;
    const isBuy = isBuySide(tr.side), curveY = (series.pct?.[idx] != null && typeof layout.pctToY === 'function') ? layout.pctToY(series.pct[idx]) : null;
    out.push({ slotIdx: idx, dotX: layout.slotToX(idx), dotY: (rawY >= pr.y && rawY <= pr.y + pr.h) ? rawY : clamp(rawY, pr.y + 1, pr.y + pr.h - 1), curveY, price: px, date: d8, t: hm, isBuy, side: isBuy ? 'BUY' : 'SELL', mode: tr.mode || 'paper', text: isBuy ? 'B' : 'S' });
  });
  return out;
}

export function paintIntradayTradeMarkers(ctx, layout, series, trades, pal) {
  const items = resolveIntradayTradeMarkers(trades, layout, series);
  if (!items.length) return [];
  const mr = layout.mainRect, pr = layout.priceRect;
  return paintTradeMarkers(ctx, items, { palette: pal, hr: 1, vr: 1, xMin: Math.max(0, mr.x - 10), xMax: Math.min(layout.w || (mr.x + mr.w + 10), mr.x + mr.w + 10), yMin: pr.y, yMax: pr.y + pr.h });
}

export function resolveCandleTradeMarkers(rawTrades, bars, period) {
  if (!Array.isArray(rawTrades) || !rawTrades.length || !Array.isArray(bars) || !bars.length) return [];
  const p = String(period || 'd').toLowerCase(), byDay = Object.create(null), byWeek = Object.create(null), byDayList = Object.create(null);
  let hasIntradayBars = false;
  for (const b of bars) {
    if (!b || b.time == null) continue;
    const d8 = normD8(b.t8 || b.t); if (d8.length !== 8) continue;
    byDay[d8] = b.time; const wk = isoWeekKey(d8); if (wk) byWeek[wk] = b.time;
    const hmMin = barMinutesOf(b); if (hmMin != null) hasIntradayBars = true;
    (byDayList[d8] ||= []).push({ time: b.time, hmMin });
  }
  const isMinute = /^(m1|m5|m15|m30|m60)$/.test(p) || hasIntradayBars, out = [];
  rawTrades.forEach((tr) => {
    if (!tr || typeof tr !== 'object') return;
    const d8 = tradeDate8(tr); if (d8.length !== 8) return;
    const hm = tradeHHMM(tr); let barTime = null;
    if (isMinute && byDayList[d8]?.length) {
      const list = byDayList[d8], tm = hm ? parseHM(hm) : null, valid = tm != null ? list.filter((x) => x.hmMin != null) : [];
      if (tm != null && valid.length) {
        const hit = valid.find((x) => x.hmMin === tm);
        if (hit) barTime = hit.time;
        else if (tm <= valid[0].hmMin) barTime = valid[0].time;
        else if (tm >= valid[valid.length - 1].hmMin) barTime = valid[valid.length - 1].time;
        else if (valid[0].hmMin > 570) barTime = (valid.find((x) => x.hmMin >= tm) || valid[valid.length - 1]).time;
        else { let pick = valid[0]; for (const x of valid) { if (x.hmMin <= tm) pick = x; else break; } barTime = pick.time; }
      } else barTime = list[list.length - 1].time;
    } else barTime = byDay[d8] ?? (p === 'w' ? (byWeek[isoWeekKey(d8)] ?? null) : null);
    if (barTime == null) return;
    const isBuy = isBuySide(tr.side);
    out.push({ time: barTime, price: tradePrice(tr), side: isBuy ? 'BUY' : 'SELL', mode: tr.mode || 'paper', text: isBuy ? 'B' : 'S', date: d8, t: hm });
  });
  return out;
}

export function paintCandleTradeMarkers(ctx, opts) {
  const o = opts || {}, { ts, series, markers } = o;
  if (!ctx || !ts || !series || !Array.isArray(markers) || !markers.length) return [];
  const hr = num(o.hr) > 0 ? Number(o.hr) : 1, vr = num(o.vr) > 0 ? Number(o.vr) : 1, wCss = num(o.wCss) > 0 ? Number(o.wCss) : 800, paneH = num(o.paneH) > 0 ? Number(o.paneH) : 360;
  const barsByTime = o.barsByTime || null, items = [];
  markers.forEach((m) => {
    if (!m || m.time == null) return;
    const x = ts.timeToCoordinate(m.time); if (x == null || !Number.isFinite(x) || x < -12 || x > wCss + 12) return;
    const px = tradePrice(m) ?? (num(barsByTime?.[m.time]?.close) > 0 ? Number(barsByTime[m.time].close) : null); if (!(px > 0)) return;
    const rawY = series.priceToCoordinate(px); if (rawY == null || !Number.isFinite(rawY) || rawY < -6 || rawY > paneH + 6) return;
    const isBuy = isBuySide(m.side);
    items.push({ time: m.time, dotX: x, dotY: (rawY >= 0 && rawY <= paneH) ? rawY : clamp(rawY, 2, paneH - 2), price: px, date: m.date || '', t: m.t || '', isBuy, side: isBuy ? 'BUY' : 'SELL', mode: m.mode || 'paper', text: m.text || (isBuy ? 'B' : 'S') });
  });
  return items.length ? paintTradeMarkers(ctx, items, { palette: o.palette, doc: o.doc, hr, vr, xMin: 2, xMax: Math.max(20, wCss - 2), yMin: 4, yMax: Math.max(24, paneH - 4) }) : [];
}
