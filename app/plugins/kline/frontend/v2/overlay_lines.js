/**
 * K线 v2 克制主题化辅助线渲染系统（成本 / 委托 / 止盈止损 / 预警 / 虚拟预览线）。
 * 纯 ESM，零裸色值，Node 可单测；统一服务于蜡烛图 LC Primitive 与分时 2D Canvas。
 * 视觉规范：1px 细线 + 常态 0.50~0.60 低透明度 + 悬停/拖拽 1.0 高亮 + 右缘贴边微型药丸标签。
 */

import { COLOR_TOKENS, readCssToken, readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';

const TOKEN_TO_KEY = Object.create(null);
Object.keys(COLOR_TOKENS).forEach((k) => { TOKEN_TO_KEY[COLOR_TOKENS[k]] = k; });

/** 将主题键名或 CSS 变量引用解析为 Canvas/LC 可直接消费的具体颜色值。 */
export function resolveColor(raw, pal, doc) {
  const p = pal || readPalette(doc);
  if (!raw) return p.fg;
  if (Object.prototype.hasOwnProperty.call(p, raw) && typeof p[raw] === 'string') return p[raw];
  const s = String(raw).trim();
  const m = /^var\(\s*(--[\w-]+)\s*(?:,([^)]+))?\)$/.exec(s);
  if (!m) return s;
  const key = TOKEN_TO_KEY[m[1]];
  if (key && p[key]) return p[key];
  const d = doc || (typeof document !== 'undefined' ? document : null);
  const win = d ? (d.defaultView || (typeof window !== 'undefined' ? window : null)) : null;
  if (d && d.documentElement && win && typeof win.getComputedStyle === 'function') {
    const resolved = readCssToken(win.getComputedStyle(d.documentElement), m[1]);
    if (resolved) return resolved;
  }
  return p.fg;
}

export const HELPER_LINE_KINDS = Object.freeze(['cost', 'order', 'tpsl', 'cond', 'alert', 'preview']);

const DASH_BY_KIND = Object.freeze({
  cost: Object.freeze([6, 4]),
  order: Object.freeze([4, 4]),
  tpsl: Object.freeze([2, 3]),
  cond: Object.freeze([2, 3]),
  alert: Object.freeze([1, 3]),
  preview: Object.freeze([4, 3]),
});

const ALPHA_BY_KIND = Object.freeze({
  cost: 0.58,
  order: 0.54,
  tpsl: 0.54,
  cond: 0.54,
  alert: 0.52,
  preview: 0.90,
});

const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));

/** 相对基准价涨跌幅文本，如 "+1.45%" / "-2.30%"。 */
export function formatDeltaPct(price, refPrice) {
  const p = num(price), r = num(refPrice);
  if (!(p > 0) || !(r > 0)) return '';
  const pct = ((p - r) / r) * 100;
  return (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%';
}

/** 归一化单条辅助线的主题语义配色、虚线节奏、透明度与右缘微型药丸文案。 */
export function helperLineSpec(raw, pal, doc, lastPrice) {
  const it = raw && typeof raw === 'object' ? raw : {};
  const p = pal || readPalette(doc);
  const price = num(it.price);
  if (!(price > 0)) return null;
  const rawKind = String(it.kind || 'cost').toLowerCase();
  const kind = DASH_BY_KIND[rawKind] ? rawKind : 'cost';
  const side = String(it.side || '').toLowerCase();
  const ctype = String(it.condType || it.type || '').toLowerCase();

  let defaultCol = p.accent;
  if (kind === 'cost') defaultCol = p.accent;
  else if (kind === 'order') defaultCol = (side === 'sell' || side === 's') ? p.down : p.up;
  else if (kind === 'tpsl' || kind === 'cond') {
    if (side === 'tp' || side === 'buy' || ctype === 'take_profit' || ctype === 'breakout_buy' || ctype === 'rebound_buy') defaultCol = p.up;
    else if (side === 'sl' || side === 'sell' || ctype === 'stop_loss' || ctype === 'trailing_sell' || ctype === 'breakeven_stop' || ctype === 'ma5_break') defaultCol = p.down;
    else defaultCol = p.accent;
  } else if (kind === 'alert') defaultCol = p.warn;
  else if (kind === 'preview') {
    if (side === 'buy' || side === 'tp') defaultCol = p.up;
    else if (side === 'sell' || side === 'sl') defaultCol = p.down;
    else if (side === 'alert') defaultCol = p.warn;
    else defaultCol = p.accent;
  }

  const color = it.color ? resolveColor(it.color, p, doc) : defaultCol;
  const dash = Array.isArray(it.dash) ? it.dash : (DASH_BY_KIND[kind] || DASH_BY_KIND.cost);
  const normalAlpha = num(it.alpha) != null ? Math.max(0.2, Math.min(1, Number(it.alpha))) : (ALPHA_BY_KIND[kind] ?? 0.55);
  const id = it.id != null ? String(it.id) : `${kind}:${price.toFixed(4)}:${it.label || ''}`;
  const locked = !!it.locked;
  let pillText = String(it.label || '').trim();
  if (!pillText) {
    const pfx = kind === 'cost' ? '成本' : (kind === 'order' ? (side === 'sell' ? '卖单' : '买单') : (kind === 'alert' ? '预警' : (kind === 'preview' ? '参考' : '条件')));
    pillText = `${pfx} ${price.toFixed(2)}`;
  }
  if (kind === 'preview' && it.showDelta !== false && lastPrice > 0 && pillText.indexOf('%') < 0) {
    const dt = formatDeltaPct(price, lastPrice);
    if (dt) pillText += ' ' + dt;
  }
  const cleanLabel = pillText.replace(/^🔒\s*/, '');
  if (locked && kind !== 'preview' && !pillText.startsWith('🔒')) pillText = '🔒 ' + pillText;
  return {
    id, kind, price, color, dash, normalAlpha, hoverAlpha: 1.0,
    pillText, cleanLabel, locked, skipPill: !!it.skipPill, visible: it.visible !== false,
    raw: it,
  };
}

/** 对右边缘贴边微型药丸做纵向防重叠排布（纯函数，Node 可单测）。 */
export function layoutRightPills(items, minY, maxY, pillH = 16) {
  const arr = (Array.isArray(items) ? items : [])
    .filter((x) => x && Number.isFinite(x.y))
    .map((x, idx) => Object.assign({}, x, { _idx: idx, drawY: x.y }));
  if (!arr.length) return [];
  const gap = pillH + 2;
  const lo = Number.isFinite(minY) ? minY + pillH * 0.5 : pillH * 0.5;
  const hi = Number.isFinite(maxY) ? Math.max(lo, maxY - pillH * 0.5) : 9999;
  arr.sort((a, b) => a.y - b.y || a._idx - b._idx);
  for (let i = 0; i < arr.length; i += 1) {
    arr[i].drawY = Math.max(lo, Math.min(hi, arr[i].drawY));
    if (i > 0 && arr[i].drawY - arr[i - 1].drawY < gap) {
      arr[i].drawY = Math.min(hi, arr[i - 1].drawY + gap);
    }
  }
  for (let i = arr.length - 2; i >= 0; i -= 1) {
    if (arr[i + 1].drawY - arr[i].drawY < gap) {
      arr[i].drawY = Math.max(lo, arr[i + 1].drawY - gap);
    }
  }
  return arr;
}

function roundRectPath(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w * 0.5, h * 0.5);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.lineTo(x + w - rr, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rr);
  ctx.lineTo(x + w, y + h - rr);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rr, y + h);
  ctx.lineTo(x + rr, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rr);
  ctx.lineTo(x, y + rr);
  ctx.quadraticCurveTo(x, y, x + rr, y);
  ctx.closePath();
}

/**
 * 在任意 2D Canvas 上绘制克制、主题一致的辅助水平虚线 + 右缘贴边微型药丸。
 * 支持蜡烛图位图坐标系（hr/vr）与分时图逻辑坐标系（hr=vr=1）。
 */
export function paintHelperLines(ctx, opts) {
  const o = opts || {};
  if (!ctx || typeof o.priceToY !== 'function') return [];
  const pal = o.palette || readPalette(o.doc);
  const hr = num(o.hr) > 0 ? Number(o.hr) : 1;
  const vr = num(o.vr) > 0 ? Number(o.vr) : 1;
  const xLeft = num(o.xLeft) ?? 0;
  const xRight = num(o.xRight) ?? 0;
  const yMin = num(o.yMin) ?? 0;
  const yMax = num(o.yMax) ?? 0;
  if (!(xRight > xLeft + 8) || !(yMax > yMin + 8)) return [];

  const all = [];
  (Array.isArray(o.lines) ? o.lines : []).forEach((ln) => {
    const sp = helperLineSpec(ln, pal, o.doc, o.lastPrice);
    if (sp && sp.visible) all.push(sp);
  });
  if (o.preview) {
    const pSp = helperLineSpec(Object.assign({}, o.preview, { kind: 'preview' }), pal, o.doc, o.lastPrice);
    if (pSp) all.push(pSp);
  }
  if (!all.length) return [];

  const placed = [];
  all.forEach((sp) => {
    const rawY = o.priceToY(sp.price);
    if (rawY == null || !Number.isFinite(rawY)) return;
    let yCss = rawY, clamped = '';
    if (rawY < yMin || rawY > yMax) {
      if (sp.kind !== 'preview') return;
      clamped = rawY < yMin ? 'top' : 'bottom';
      yCss = clamped === 'top' ? Math.min(yMax, yMin + 8) : Math.max(yMin, yMax - 8);
    }
    const isHot = sp.kind === 'preview' || (o.hoverId && sp.id === o.hoverId) || !!sp.raw.highlight;
    const skipPill = sp.skipPill || (!sp.locked && o.hideCostPill && sp.kind === 'cost' && !sp.raw.forcePill);
    placed.push({ spec: sp, y: yCss, rawY, clamped, isHot, skipPill, pillBox: null, _pIdx: placed.length });
  });
  if (!placed.length) return [];

  ctx.save();
  // 1. 1px 细虚线（常态低透明度 0.50~0.60，悬停/预览 1.0）
  placed.forEach(({ spec, y, isHot }) => {
    const py = Math.round(y * vr) + 0.5;
    const alpha = isHot ? spec.hoverAlpha : spec.normalAlpha;
    const dashScaled = spec.dash.map((d) => Math.max(1, Math.round(d * hr)));
    ctx.setLineDash(dashScaled);
    ctx.lineWidth = Math.max(1, Math.round((isHot && spec.kind === 'preview' ? 1.2 : 1) * vr));
    withCanvasAlpha(ctx, alpha, () => {
      ctx.strokeStyle = spec.color;
      ctx.beginPath();
      ctx.moveTo(Math.round(xLeft * hr), py);
      ctx.lineTo(Math.round(xRight * hr), py);
      ctx.stroke();
    });
  });
  ctx.setLineDash([]);

  // 2. 右缘贴边微型药丸（防重叠，绝不在图正中飘大块文字）
  const pillH = 16;
  const pillItems = placed.filter((it) => !it.skipPill);
  const stacked = layoutRightPills(pillItems, yMin + 4, yMax - 4, pillH);
  const fontPx = Math.max(9, Math.round(10 * vr));
  ctx.font = `600 ${fontPx}px ui-monospace, SFMono-Regular, Consolas, sans-serif`;
  ctx.textBaseline = 'middle';
  ctx.textAlign = 'right';

  stacked.forEach((stIt) => {
    const { spec, drawY, isHot, clamped } = stIt;
    const txt = clamped === 'top' ? ('▲ ' + spec.pillText) : (clamped === 'bottom' ? ('▼ ' + spec.pillText) : spec.pillText);
    const tw = ctx.measureText ? ctx.measureText(txt).width : txt.length * 6.2 * hr;
    const padX = Math.round(5 * hr);
    const pw = Math.round(tw + padX * 2);
    const ph = Math.round(pillH * vr);
    const rx = Math.round(xRight * hr) - pw - Math.round(3 * hr);
    const ry = Math.round(drawY * vr - ph * 0.5);
    const rad = Math.round(3 * Math.min(hr, vr));
    if (placed[stIt._pIdx]) placed[stIt._pIdx].pillBox = { x: rx / hr, y: ry / vr, w: pw / hr, h: ph / vr };

    withCanvasAlpha(ctx, isHot ? 0.96 : 0.84, () => {
      ctx.fillStyle = pal.card;
      roundRectPath(ctx, rx, ry, pw, ph, rad);
      ctx.fill();
    });
    withCanvasAlpha(ctx, isHot ? 0.92 : 0.46, () => {
      ctx.strokeStyle = spec.color;
      ctx.lineWidth = Math.max(1, Math.round(hr));
      roundRectPath(ctx, rx + 0.5, ry + 0.5, Math.max(1, pw - 1), Math.max(1, ph - 1), rad);
      ctx.stroke();
    });
    withCanvasAlpha(ctx, isHot ? 1.0 : 0.88, () => {
      ctx.fillStyle = isHot ? spec.color : pal.fg;
      ctx.fillText(txt, rx + pw - padX, ry + ph * 0.54);
    });
  });
  ctx.restore();
  return placed;
}

/** 通用辅助线命中检测：优先精准命中防重叠堆叠后的右缘药丸 pillBox，再回退水平虚线距离（纯函数，Node 可单测）。 */
export function hitTestPlacedLines(placed, yCss, tol = 7, xCss = null) {
  if (yCss == null || !Number.isFinite(yCss) || !Array.isArray(placed) || !placed.length) return null;
  const toRes = (it, inPill) => ({
    id: it.spec.id, kind: it.spec.kind, price: it.spec.price, y: it.y,
    locked: !!it.spec.locked, cleanLabel: it.spec.cleanLabel || it.spec.pillText,
    pillText: it.spec.pillText, pillBox: it.pillBox || null, inPill: !!inPill, raw: it.spec.raw,
  });
  if (xCss != null && Number.isFinite(xCss)) {
    let bestPill = null; let bestPD = Infinity;
    for (let i = 0; i < placed.length; i += 1) {
      const it = placed[i];
      if (!it || !it.spec || it.spec.kind === 'preview' || !it.pillBox) continue;
      const pb = it.pillBox;
      if (xCss >= pb.x - 4 && xCss <= pb.x + pb.w + 4 && yCss >= pb.y - 4 && yCss <= pb.y + pb.h + 4) {
        const pd = Math.abs((pb.y + pb.h * 0.5) - yCss);
        if (pd < bestPD) { bestPill = it; bestPD = pd; }
      }
    }
    if (bestPill) return toRes(bestPill, true);
  }
  let best = null; let bestD = tol + 1;
  for (let i = 0; i < placed.length; i += 1) {
    const it = placed[i];
    if (!it || !it.spec || it.spec.kind === 'preview') continue;
    const d = Math.abs(it.y - yCss);
    if (d <= tol && d < bestD) { best = it; bestD = d; }
  }
  return best ? toRes(best, false) : null;
}

/** LightweightCharts v5 辅助线图元（订阅主题调色板，支持悬停高亮与命中检测）。 */
export function createHelperLinesPrimitive(initOpts) {
  const S = Object.assign({
    chart: null, series: null, requestUpdate: null,
    palette: null, doc: null,
    lines: [], preview: null, hoverId: null, lastPrice: null, hideCostPill: false,
    _placed: [],
  }, initOpts || {});

  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series) return;
        const pal = S.palette || readPalette(S.doc);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          const wCss = bm.width / (hr || 1);
          const hCss = bm.height / (vr || 1);
          let paneH = hCss;
          try { const p0 = S.chart.panes?.()?.[0]; if (p0?.getHeight && p0.getHeight() > 0) paneH = p0.getHeight(); } catch (e) {}
          S._placed = paintHelperLines(ctx, {
            lines: S.lines, preview: S.preview, hoverId: S.hoverId,
            lastPrice: S.lastPrice, hideCostPill: S.hideCostPill,
            palette: pal, doc: S.doc, hr, vr,
            xLeft: 0, xRight: wCss, yMin: 4, yMax: Math.max(24, paneH - 4),
            priceToY: (p) => { try { return S.series.priceToCoordinate(p); } catch (e) { return null; } },
          });
        });
      },
    }),
  };

  const req = () => { if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; S._placed = []; },
    paneViews: () => [view],
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); req(); },
    setPalette(pal) { S.palette = pal || null; req(); },
    setHover(id) {
      const next = id || null;
      if (S.hoverId === next) return;
      S.hoverId = next;
      req();
    },
    hitTest(yCss, tol = 7, xCss = null) {
      return hitTestPlacedLines(S._placed, yCss, tol, xCss);
    },
    getState: () => S,
  };
}

// ================================================================ 买卖点小圆点与防重叠标签渲染（分时 + K线共享）

const normD8 = (v) => { const s = String(v == null ? '' : v), m = /(\d{4})[-/]?(\d{2})[-/]?(\d{2})/.exec(s); if (m) return m[1] + m[2] + m[3]; const d = s.replace(/\D/g, ''); return d.length >= 8 ? d.slice(0, 8) : ''; };
const pad2 = (n) => (n < 10 ? '0' + n : String(n));
const validHM = (h, mi) => (h >= 0 && h <= 23 && mi >= 0 && mi <= 59) ? `${pad2(h)}:${pad2(mi)}` : '';
const parseHM = (t) => { const m = /^(\d{1,2}):(\d{2})/.exec(String(t || '').trim()); if (!m) return null; const h = Number(m[1]), mi = Number(m[2]); return (h >= 0 && h <= 23 && mi >= 0 && mi <= 59) ? (h * 60 + mi) : null; };
const extractHHMM = (raw) => {
  if (raw == null) return '';
  const s = String(raw).trim(); if (!s) return '';
  const m = /(\d{1,2}):(\d{2})/.exec(s); if (m) return validHM(Number(m[1]), Number(m[2]));
  const d = s.replace(/\D/g, '');
  if (d.length === 4) return validHM(Number(d.slice(0, 2)), Number(d.slice(2, 4)));
  return d.length >= 12 ? validHM(Number(d.slice(8, 10)), Number(d.slice(10, 12))) : '';
};
const isoWeekKey = (d8) => {
  if (!d8 || d8.length !== 8) return '';
  const dt = new Date(Date.UTC(+d8.slice(0, 4), +d8.slice(4, 6) - 1, +d8.slice(6, 8)));
  if (Number.isNaN(dt.getTime())) return '';
  dt.setUTCDate(dt.getUTCDate() - ((dt.getUTCDay() + 6) % 7));
  return `${dt.getUTCFullYear()}-${pad2(dt.getUTCMonth() + 1)}-${pad2(dt.getUTCDate())}`;
};
const barMinutesOf = (b) => {
  const hm = extractHHMM(b && (b.t8 || b.t)); if (hm) return parseHM(hm);
  const sec = num(b && b.time);
  if (sec != null && sec > 86400) { const d = new Date(sec * 1000); if (!Number.isNaN(d.getTime())) { const m = d.getUTCHours() * 60 + d.getUTCMinutes(); if (m > 0) return m; } }
  return null;
};
const isBuySide = (side) => { const s = String(side || '').trim().toUpperCase(); return s === 'BUY' || s === 'B'; };

/** 提取成交日期 YYYYMMDD（兼容 date / trade_date / t / time / ts / matched_bar 等字段）。 */
export function tradeDate8(tr) {
  if (!tr || typeof tr !== 'object') return normD8(tr);
  for (const k of ['date', 'trade_date', 't', 'time', 'ts', 'matched_bar', 'closed_at', 'created_at']) { const d8 = normD8(tr[k]); if (d8.length === 8) return d8; }
  return '';
}

/** 提取成交分钟 HH:MM（兼容 HH:MM / HH:MM:SS / YYYY-MM-DD HH:MM:SS / HHMM 等，不误伤 8 位纯日期）。 */
export function tradeHHMM(tr) {
  if (!tr || typeof tr !== 'object') return extractHHMM(tr);
  for (const k of ['t', 'time', 'ts', 'matched_bar', 'closed_at', 'created_at']) { const hm = extractHHMM(tr[k]); if (hm) return hm; }
  return '';
}

/** 提取有效正成交价格（兼容 price / filled_price / fill_price / exec_price）。 */
export function tradePrice(tr) {
  if (!tr || typeof tr !== 'object') return null;
  for (const k of ['price', 'filled_price', 'fill_price', 'exec_price']) { const v = num(tr[k]); if (v != null && v > 0) return v; }
  return null;
}

/** 为一组精确锚定 (dotX, dotY) 的买卖点排布不重叠、不遮挡圆点与曲线的 [B]/[S] 标签坐标。 */
export function layoutTradeBadges(items, bounds) {
  const arr = (Array.isArray(items) ? items : []).filter((x) => x && Number.isFinite(x.dotX) && Number.isFinite(x.dotY));
  if (!arr.length) return [];
  const b = bounds || {}, bw = num(b.bw) || 16, bh = num(b.bh) || 14, dotClear = 6.5;
  const xLo = (num(b.xMin) ?? 0) + bw * 0.5 + 2, xHi = Math.max(xLo, (num(b.xMax) ?? 800) - bw * 0.5 - 2);
  const yLo = (num(b.yMin) ?? 0) + bh * 0.5 + 2, yHi = Math.max(yLo, (num(b.yMax) ?? 400) - bh * 0.5 - 2);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v)), placed = [];
  const order = arr.map((it, idx) => ({ it, idx })).sort((a, b2) => a.it.dotX - b2.it.dotX || a.it.dotY - b2.it.dotY || a.idx - b2.idx);
  order.forEach(({ it }) => {
    let pDir = it.isBuy ? 1 : -1;
    if (it.curveY != null && Number.isFinite(it.curveY)) {
      if (it.isBuy && it.curveY > it.dotY + 2 && it.curveY < it.dotY + 26) pDir = -1;
      else if (!it.isBuy && it.curveY < it.dotY - 2 && it.curveY > it.dotY - 26) pDir = 1;
    }
    if (it.dotY + pDir * 18 < yLo || it.dotY + pDir * 18 > yHi) pDir = -pDir;
    const cands = [
      [0, pDir * 18], [0, -pDir * 18], [0, pDir * 35], [0, -pDir * 35], [0, pDir * 52], [0, -pDir * 52],
      [18, pDir * 12], [-18, pDir * 12], [18, -pDir * 12], [-18, -pDir * 12],
      [22, 0], [-22, 0], [22, pDir * 26], [-22, pDir * 26], [22, -pDir * 26], [-22, -pDir * 26],
    ];
    let best = null, bestScore = Infinity;
    for (let ci = 0; ci < cands.length; ci += 1) {
      const bx = clamp(it.dotX + cands[ci][0], xLo, xHi), by = clamp(it.dotY + cands[ci][1], yLo, yHi);
      let score = ci * 0.5;
      for (let j = 0; j < placed.length; j += 1) if (Math.abs(bx - placed[j].badgeX) < bw + 3 && Math.abs(by - placed[j].badgeY) < bh + 3) score += 1000;
      for (let j = 0; j < arr.length; j += 1) if (Math.abs(bx - arr[j].dotX) < bw * 0.5 + dotClear && Math.abs(by - arr[j].dotY) < bh * 0.5 + dotClear) score += 500;
      if (it.curveY != null && Number.isFinite(it.curveY) && Math.abs(bx - it.dotX) <= bw * 0.5 + 4 && Math.abs(by - it.curveY) < bh * 0.5 + 2) score += 40;
      if (score < bestScore) { bestScore = score; best = { bx, by }; if (score < 1) break; }
    }
    placed.push(Object.assign({}, it, { badgeX: best ? best.bx : it.dotX, badgeY: best ? best.by : it.dotY, bw, bh }));
  });
  return placed;
}

/** 在任意 2D Canvas 绘制精确 (dotX, dotY) 买卖点小圆点（红买绿卖 + 对比描边环）+ 引导线 + [B]/[S] 标签。 */
export function paintTradeMarkers(ctx, items, opts) {
  if (!ctx || !Array.isArray(items) || !items.length) return [];
  const o = opts || {}, pal = o.palette || readPalette(o.doc);
  const hr = num(o.hr) > 0 ? Number(o.hr) : 1, vr = num(o.vr) > 0 ? Number(o.vr) : 1, bw = 16, bh = 14;
  const colored = items.map((it) => Object.assign({}, it, { col: it.isBuy ? pal.up : pal.down, text: it.text || (it.isBuy ? 'B' : 'S') }));
  const placed = layoutTradeBadges(colored, { xMin: o.xMin, xMax: o.xMax, yMin: o.yMin, yMax: o.yMax, bw, bh });
  if (!placed.length) return [];

  const s = Math.min(hr, vr), dotR = Math.max(2.6, 3.8 * s), haloR = dotR + Math.max(1.8, 2.4 * s);
  const ringCol = pal.isDark ? pal.fgStrong : pal.card, ringW = Math.max(1.25, 1.45 * s);
  const dashLead = [Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(2 * hr))];
  const dashPaper = [Math.max(2, Math.round(3 * hr)), Math.max(1, Math.round(2 * hr))];
  const pw = Math.round(bw * hr), ph = Math.round(bh * vr), rad = Math.round(3 * s);

  ctx.save();
  // 1. 短细虚引导线：精确连接成交圆点 (dotX, dotY) 与 [B]/[S] 标签
  ctx.lineWidth = Math.max(1, Math.round(hr));
  placed.forEach((it) => {
    if (Math.hypot(it.badgeX - it.dotX, it.badgeY - it.dotY) <= 4) return;
    ctx.setLineDash(dashLead);
    withCanvasAlpha(ctx, 0.72, () => { ctx.strokeStyle = it.col; ctx.beginPath(); ctx.moveTo(it.dotX * hr, it.dotY * vr); ctx.lineTo(it.badgeX * hr, it.badgeY * vr); ctx.stroke(); });
  });
  ctx.setLineDash([]);
  // 2. [B]/[S] 标签：柔和底衬 + 纸盘虚框/实盘实框 + 主题语义字色
  ctx.font = `bold ${Math.max(9, Math.round(10 * vr))}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  placed.forEach((it) => {
    const rx = Math.round(it.badgeX * hr - pw * 0.5), ry = Math.round(it.badgeY * vr - ph * 0.5);
    withCanvasAlpha(ctx, 0.90, () => { ctx.fillStyle = pal.card; roundRectPath(ctx, rx, ry, pw, ph, rad); ctx.fill(); });
    ctx.setLineDash(it.mode === 'paper' ? dashPaper : []); ctx.lineWidth = Math.max(1, Math.round(hr)); ctx.strokeStyle = it.col;
    roundRectPath(ctx, rx + 0.5, ry + 0.5, Math.max(1, pw - 1), Math.max(1, ph - 1), rad); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = it.col; ctx.fillText(it.text, it.badgeX * hr, it.badgeY * vr + 0.5 * vr);
  });
  // 3. 最顶层成交小圆点：外光晕 + 实心语义色圆点 + 对比描边环，严锁精确 (dotX, dotY)
  placed.forEach((it) => {
    const cx = it.dotX * hr, cy = it.dotY * vr;
    withCanvasAlpha(ctx, 0.24, () => { ctx.fillStyle = it.col; ctx.beginPath(); ctx.arc(cx, cy, haloR, 0, Math.PI * 2); ctx.fill(); });
    ctx.fillStyle = it.col; ctx.beginPath(); ctx.arc(cx, cy, dotR, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = ringCol; ctx.lineWidth = ringW; ctx.beginPath(); ctx.arc(cx, cy, dotR, 0, Math.PI * 2); ctx.stroke();
  });
  ctx.restore();
  return placed;
}

/** 解析分时图成交记录为精确画布坐标点（分钟精确匹配 X 槽位 + priceToY 精确映射 Y）。 */
export function resolveIntradayTradeMarkers(trades, layout, series) {
  if (!Array.isArray(trades) || !trades.length || !layout || layout.compact || !series || !series.times?.length) return [];
  const pr = layout.priceRect, sDate = normD8(series.date), out = [];
  trades.forEach((tr) => {
    if (!tr || typeof tr !== 'object') return;
    const d8 = tradeDate8(tr);
    let s0 = 0, s1 = series.times.length - 1;
    if (series.isMulti) {
      if (d8.length !== 8) return;
      s0 = -1; s1 = -1;
      for (let k = 0; k < series.totalSlots; k += 1) if (normD8(series.dates?.[k]) === d8) { if (s0 < 0) s0 = k; s1 = k; }
      if (s0 < 0) return;
    } else if (sDate && d8 && d8 !== sDate) return;
    const hm = tradeHHMM(tr);
    let idx = -1;
    for (let k = s0; hm && k <= s1; k += 1) if (series.times[k] === hm) { idx = k; break; }
    if (idx < 0 && hm) {
      const tm = parseHM(hm), t0 = parseHM(series.times[s0]), t1 = parseHM(series.times[s1]);
      if (tm != null && t0 != null && tm < t0) idx = s0;
      else if (tm != null && t1 != null && tm > t1) idx = s1;
      else if (tm != null) { idx = s0; for (let k = s0; k <= s1; k += 1) { const tk = parseHM(series.times[k]); if (tk != null && tk <= tm) idx = k; } }
    }
    if (idx < layout.viewStart || idx > layout.viewEnd) return;
    const px = tradePrice(tr) ?? (num(series.close?.[idx]) > 0 ? Number(series.close[idx]) : null);
    if (!(px > 0)) return;
    const rawY = layout.priceToY(px);
    if (rawY == null || !Number.isFinite(rawY) || rawY < pr.y - 6 || rawY > pr.y + pr.h + 6) return;
    const dotY = (rawY >= pr.y && rawY <= pr.y + pr.h) ? rawY : Math.max(pr.y + 1, Math.min(pr.y + pr.h - 1, rawY));
    const isBuy = isBuySide(tr.side);
    const curveY = (series.pct && series.pct[idx] != null && typeof layout.pctToY === 'function') ? layout.pctToY(series.pct[idx]) : null;
    out.push({ slotIdx: idx, dotX: layout.slotToX(idx), dotY, curveY, price: px, date: d8, t: hm, isBuy, side: isBuy ? 'BUY' : 'SELL', mode: tr.mode || 'paper', text: isBuy ? 'B' : 'S' });
  });
  return out;
}

/** 分时图买卖点完整绘制入口：精确 (时间X, 价格Y) 小圆点 + 引导线 + [B]/[S] 标签。 */
export function paintIntradayTradeMarkers(ctx, layout, series, trades, pal) {
  const items = resolveIntradayTradeMarkers(trades, layout, series);
  if (!items.length) return [];
  const mr = layout.mainRect, pr = layout.priceRect;
  const xMin = Math.max(0, mr.x - 10), xMax = Math.min(layout.w || (mr.x + mr.w + 10), mr.x + mr.w + 10);
  return paintTradeMarkers(ctx, items, { palette: pal, hr: 1, vr: 1, xMin, xMax, yMin: pr.y, yMax: pr.y + pr.h });
}

/** 将成交记录按周期（日K / 周K / 分钟K）映射到对应 K 线柱 time 并保留真实成交价与时间。 */
export function resolveCandleTradeMarkers(rawTrades, bars, period) {
  if (!Array.isArray(rawTrades) || !rawTrades.length || !Array.isArray(bars) || !bars.length) return [];
  const p = String(period || 'd').toLowerCase();
  const byDay = Object.create(null), byWeek = Object.create(null), byDayList = Object.create(null);
  let hasIntradayBars = false;
  for (let i = 0; i < bars.length; i += 1) {
    const b = bars[i]; if (!b || b.time == null) continue;
    const d8 = normD8(b.t8 || b.t); if (d8.length !== 8) continue;
    byDay[d8] = b.time; const wk = isoWeekKey(d8); if (wk) byWeek[wk] = b.time;
    const hmMin = barMinutesOf(b); if (hmMin != null) hasIntradayBars = true;
    (byDayList[d8] || (byDayList[d8] = [])).push({ time: b.time, hmMin });
  }
  const isMinute = p === 'm1' || p === 'm5' || p === 'm15' || p === 'm30' || p === 'm60' || hasIntradayBars;
  const out = [];
  rawTrades.forEach((tr) => {
    if (!tr || typeof tr !== 'object') return;
    const d8 = tradeDate8(tr); if (d8.length !== 8) return;
    const hm = tradeHHMM(tr);
    let barTime = null;
    if (isMinute && byDayList[d8]?.length) {
      const list = byDayList[d8], tm = hm ? parseHM(hm) : null, valid = tm != null ? list.filter((x) => x.hmMin != null) : [];
      if (tm != null && valid.length) {
        const hit = valid.find((x) => x.hmMin === tm);
        if (hit) barTime = hit.time;
        else if (tm <= valid[0].hmMin) barTime = valid[0].time;
        else if (tm >= valid[valid.length - 1].hmMin) barTime = valid[valid.length - 1].time;
        else if (valid[0].hmMin > 570) { const nxt = valid.find((x) => x.hmMin >= tm); barTime = (nxt || valid[valid.length - 1]).time; }
        else { let pick = valid[0]; for (let k = 0; k < valid.length; k += 1) { if (valid[k].hmMin <= tm) pick = valid[k]; else break; } barTime = pick.time; }
      } else barTime = list[list.length - 1].time;
    } else barTime = byDay[d8] != null ? byDay[d8] : (p === 'w' ? (byWeek[isoWeekKey(d8)] ?? null) : null);
    if (barTime == null) return;
    const isBuy = isBuySide(tr.side);
    out.push({ time: barTime, price: tradePrice(tr), side: isBuy ? 'BUY' : 'SELL', mode: tr.mode || 'paper', text: isBuy ? 'B' : 'S', date: d8, t: hm });
  });
  return out;
}

/** K 线图买卖点位图绘制入口：精确按 (bar.time -> X, fillPrice -> Y) 绘制小圆点 + 引导线 + [B]/[S] 标签。 */
export function paintCandleTradeMarkers(ctx, opts) {
  const o = opts || {}, ts = o.ts, series = o.series, markers = o.markers;
  if (!ctx || !ts || !series || !Array.isArray(markers) || !markers.length) return [];
  const hr = num(o.hr) > 0 ? Number(o.hr) : 1, vr = num(o.vr) > 0 ? Number(o.vr) : 1;
  const wCss = num(o.wCss) > 0 ? Number(o.wCss) : 800, paneH = num(o.paneH) > 0 ? Number(o.paneH) : 360;
  const barsByTime = o.barsByTime || null, items = [];
  markers.forEach((m) => {
    if (!m || m.time == null) return;
    const x = ts.timeToCoordinate(m.time); if (x == null || !Number.isFinite(x) || x < -12 || x > wCss + 12) return;
    const bar = barsByTime ? barsByTime[m.time] : null;
    const px = tradePrice(m) ?? (bar && num(bar.close) > 0 ? Number(bar.close) : null);
    if (!(px > 0)) return;
    const rawY = series.priceToCoordinate(px);
    if (rawY == null || !Number.isFinite(rawY) || rawY < -6 || rawY > paneH + 6) return;
    const dotY = (rawY >= 0 && rawY <= paneH) ? rawY : Math.max(2, Math.min(paneH - 2, rawY));
    const isBuy = isBuySide(m.side);
    items.push({ time: m.time, dotX: x, dotY, price: px, date: m.date || '', t: m.t || '', isBuy, side: isBuy ? 'BUY' : 'SELL', mode: m.mode || 'paper', text: m.text || (isBuy ? 'B' : 'S') });
  });
  if (!items.length) return [];
  return paintTradeMarkers(ctx, items, { palette: o.palette, doc: o.doc, hr, vr, xMin: 2, xMax: Math.max(20, wCss - 2), yMin: 4, yMax: Math.max(24, paneH - 4) });
}
