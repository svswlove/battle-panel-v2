/**
 * K线 v2 克制主题化辅助线渲染系统（成本 / 委托 / 止盈止损 / 预警 / 虚拟预览线）。
 * 纯 ESM，零裸色值，Node 可单测；统一服务于蜡烛图 LC Primitive 与分时 2D Canvas。
 * 视觉规范：1px 细线 + 常态 0.50~0.60 低透明度 + 悬停/拖拽 1.0 高亮 + 右缘贴边微型药丸标签。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { resolveColor } from './primitives.js?v=0.9.72';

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
