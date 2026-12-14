/**
 * K线 v2 划线矢量图标、高质感样式配方、右键测距玻璃成交量与毛玻璃属性面板（纯 ESM，零裸色值）。
 */

import { withCanvasAlpha } from './theme.js?v=0.9.72';
import { vpReadStat } from './chanlun_calc.js?v=0.9.72';

const POP_ID = 'klv2-popover';
const SW_DRAW = ['accent', 'warn', 'up', 'down', 'purple', 'cyan', 'mfOrange', 'fg'];
const SW_VPBOX = ['accent', 'up', 'purple', 'down', 'dim'];
const EXT_KINDS = { 'trend-line': 1, ray: 1, rectangle: 1, 'fib-retracement': 1, 'parallel-channel': 1 };
const FILL_KINDS = { rectangle: 1, circle: 1, ellipse: 1, 'parallel-channel': 1 };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hexA = (color, a) => {
  const c = String(color || '').trim();
  return (c.charCodeAt(0) === 35 && c.length === 7)
    ? (c + Math.round(Math.max(0, Math.min(1, Number(a))) * 255).toString(16).padStart(2, '0'))
    : c;
};
const svg = (body) => '<svg class="klv2-dsvg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + '</svg>';

export const DRAW_TOOL_SVGS = Object.freeze({
  'trend-line': svg('<line x1="3" y1="13" x2="13" y2="3"/><circle cx="3" cy="13" r="1.4" fill="currentColor"/><circle cx="13" cy="3" r="1.4" fill="currentColor"/>'),
  arrow: svg('<line x1="2.8" y1="13.2" x2="11.2" y2="4.8"/><polygon points="13.8,2.2 8.8,3.6 12.4,7.2" fill="currentColor" stroke="none"/>'),
  hsegment: svg('<line x1="2.5" y1="8" x2="13.5" y2="8"/><circle cx="3" cy="8" r="1.3" fill="currentColor"/><circle cx="13" cy="8" r="1.3" fill="currentColor"/>'),
  'horizontal-ray': svg('<line x1="3" y1="8" x2="9.2" y2="8"/><line x1="9.2" y1="8" x2="14" y2="8" stroke-dasharray="2.1 2"/><circle cx="3" cy="8" r="1.6" fill="currentColor"/>'),
  ray: svg('<line x1="3" y1="13" x2="8.4" y2="7.6"/><line x1="8.4" y1="7.6" x2="14" y2="2" stroke-dasharray="2.1 2"/><circle cx="3" cy="13" r="1.4" fill="currentColor"/><circle cx="8.4" cy="7.6" r="1.2" fill="currentColor"/>'),
  'parallel-channel': svg('<line x1="2" y1="10.5" x2="11.5" y2="3"/><line x1="4.5" y1="13" x2="14" y2="5.5"/><line x1="3.2" y1="11.8" x2="12.8" y2="4.2" stroke-dasharray="2 2" opacity="0.65"/>'),
  rectangle: svg('<rect x="2.5" y="4" width="11" height="8" rx="1.2"/><circle cx="2.5" cy="4" r="1.1" fill="currentColor"/><circle cx="13.5" cy="12" r="1.1" fill="currentColor"/>'),
  'pct-line': svg('<line x1="2.5" y1="3" x2="13.5" y2="3" stroke-dasharray="2.2 1.6"/><line x1="2.5" y1="6.8" x2="13.5" y2="6.8" stroke-dasharray="2 1.8" opacity="0.78"/><line x1="2.5" y1="10" x2="13.5" y2="10" stroke-dasharray="2 1.8" opacity="0.78"/><line x1="2.5" y1="13" x2="13.5" y2="13" stroke-dasharray="2.2 1.6"/>'),
  'trend-angle': svg('<polyline points="2.5,12.5 8,3.5 13.5,12.5"/><line x1="8" y1="3.5" x2="8" y2="13" stroke-dasharray="1.8 1.8" opacity="0.55"/><circle cx="8" cy="3.5" r="1.3" fill="currentColor"/>'),
  text: svg('<path d="M3.5 4h9M8 4v8.5M6 12.5h4"/>'),
  'fixed-range-volume-profile': svg('<line x1="3" y1="2.5" x2="3" y2="13.5"/><line x1="3" y1="4.5" x2="8.5" y2="4.5" stroke-width="2"/><line x1="3" y1="8" x2="13.5" y2="8" stroke-width="2"/><line x1="3" y1="11.5" x2="10.5" y2="11.5" stroke-width="2"/>'),
});

export const DRAW_ACT_SVGS = Object.freeze({
  label: svg('<path d="M3 3.5h4.5l6 6-4.5 4.5-6-6V3.5z"/><circle cx="5.8" cy="6.2" r="0.9" fill="currentColor"/>'),
  magnet: svg('<path d="M4 3.5v4.5a4 4 0 0 0 8 0V3.5"/><line x1="3.5" y1="6" x2="6" y2="6"/><line x1="10" y1="6" x2="12.5" y2="6"/>'),
  pin: svg('<path d="M9.5 2.5l4 4-3 3v2.5L7 8.5 3 12.5"/><path d="M6.5 5.5l4 4"/>'),
  undo: svg('<path d="M5 6.5H2.5V4"/><path d="M3 6.5a5.2 5.2 0 1 1 1.2 5.4"/>'),
  visible: svg('<path d="M2 8s2.4-4 6-4 6 4 6 4-2.4 4-6 4-6-4-6-4z"/><circle cx="8" cy="8" r="1.7"/>'),
  'visible-off': svg('<path d="M2 8s2.4-4 6-4 6 4 6 4-2.4 4-6 4-6-4-6-4z" opacity="0.55"/><line x1="2.5" y1="13.5" x2="13.5" y2="2.5"/>'),
  clear: svg('<path d="M3.5 4.5h9M6 4.5V3h4v1.5M5 4.5l.6 8.5h4.8l.6-8.5"/>'),
  collapse: svg('<polyline points="9.5,4 5.5,8 9.5,12"/><polyline points="12.5,4 8.5,8 12.5,12"/>'),
  expand: svg('<polyline points="6.5,4 10.5,8 6.5,12"/><polyline points="3.5,4 7.5,8 3.5,12"/>'),
  lock: svg('<rect x="3.5" y="7.2" width="9" height="6.2" rx="1.3"/><path d="M5.5 7.2V5.2a2.5 2.5 0 0 1 5 0v2"/>'),
});

/** 生成黄金分割（fib）或百分比线（pct）分层色阶。 */
export function buildFibLevels(preset, pal, baseColor) {
  const P = pal || {};
  const main = baseColor || P.accent;
  if (preset === 'pct') {
    return [
      [0, P.dim || main], [0.25, main], [0.333, main], [0.5, P.warn || main], [0.667, main], [1, P.dim || main],
    ].map(([coeff, color]) => ({ coeff, color, visible: true }));
  }
  return [
    [0, P.dim || main], [0.236, P.cyan || main], [0.382, P.warn || main],
    [0.5, main], [0.618, P.warn || main], [0.786, P.cyan || main], [1, P.dim || main],
  ].map(([coeff, color]) => ({ coeff, color, visible: true }));
}

/** 百分比 / 黄金分割线统一默认与预览样式（默认百分比刻度、虚线、起点 0% → 终点 100%）。 */
export function pctLineStyle(pf, pal) {
  const P = pal || {};
  const f = pf || {};
  const pctPreset = f.pctPreset === 'fib' ? 'fib' : 'pct';
  const color = f.color || P.accent;
  const lineWidth = Number(f.lineWidth || f.width || 1.2);
  const reverse = f.reverse !== undefined ? !!f.reverse : true;
  return {
    pctPreset,
    style: {
      color, width: lineWidth, lineWidth,
      lineStyle: f.lineStyle || 'dashed',
      reverse,
      levels: buildFibLevels(pctPreset, P, color),
      labelFontSize: 11,
      fibTrendLine: { visible: true, color: P.dim || color, width: 1, style: 'dotted' },
      fibLevelsAsPercents: true,
      showCoeffs: true, showPrices: true,
      fillBackground: f.fillBackground !== false,
      transparency: f.transparency != null ? Number(f.transparency) : 90,
      extendLeft: !!f.extendLeft, extendRight: !!f.extendRight,
    },
  };
}

/** 箭头线段统一默认与预览样式（末端单向箭头，不无限延伸）。 */
export function arrowLineStyle(pf, pal) {
  const P = pal || {};
  const f = pf || {};
  const lineWidth = Number(f.lineWidth || f.width || 1.8);
  return {
    color: f.color || P.accent, width: lineWidth, lineWidth,
    lineStyle: f.lineStyle || 'solid',
    leftEnd: 0, rightEnd: 1, extendLeft: false, extendRight: false,
    showStats: !!f.showStats, showPriceRange: true, showPercentPriceRange: true, showBarsRange: true,
  };
}

/** 区间成交量高质感默认配置（琥珀金 POC + 柔和虚线 VAH/VAL）。 */
export function vpStyleConfig(kind, pts, pf, P, rowsFn, LWD) {
  let base = null;
  try { base = LWD?.volumeProfileDefaults?.(kind) || null; } catch (e) {}
  const a = (100 - Math.max(0, Math.min(95, pf.vpTransparency ?? 64))) / 100;
  const va = Math.min(1, Number((a * 1.6).toFixed(3)));
  const lw = Math.max(1, Math.min(4, Math.round(Number(pf.vpLineWidth) || 2)));
  const out = Object.assign({}, base || { rows: 24, volume: 'upDown', vaVolume: 70, placement: 'left', percentWidth: 30 }, {
    upColor: hexA(P.up, a), downColor: hexA(P.down, a), vaUpColor: hexA(P.up, va), vaDownColor: hexA(P.down, va),
    boxColor: hexA(pf.vpBoxColor || P.accent, (100 - Math.max(0, Math.min(100, pf.vpBoxTransparency ?? 92))) / 100),
    poc: { visible: pf.pocVisible !== false, width: lw, color: P.warn || P.fg, style: 'solid' },
    vah: { visible: pf.vahVisible !== false, width: Math.max(1, lw - 1), color: P.dim || P.fg, style: 'dashed' },
    val: { visible: pf.valVisible !== false, width: Math.max(1, lw - 1), color: P.dim || P.fg, style: 'dashed' },
  });
  const sr = pf.rows != null ? Number(pf.rows) : (typeof rowsFn === 'function' ? rowsFn(pts) : 0);
  if (sr) out.rows = Math.max(4, Math.min(200, sr));
  if (pf.vaVolume != null) out.vaVolume = Math.max(1, Math.min(100, Number(pf.vaVolume) || 70));
  return out;
}

/** 右键拖拽测距框内的双层琉璃成交量（平滑轮廓 + 微渐变买卖柱 + 70% 核心光轨 + 琥珀金 POC 胶囊）。 */
export function paintRangeVpGlass(rBox, d, W, H, P, progress) {
  if (!rBox || !d || !(W > 4) || !(H > 4)) return false;
  let cv = rBox.querySelector ? rBox.querySelector('canvas') : null;
  if (!cv && typeof document !== 'undefined') {
    cv = document.createElement('canvas');
    cv.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none';
    rBox.appendChild(cv);
  }
  if (!cv || typeof cv.getContext !== 'function') return false;
  const ctx = cv.getContext('2d');
  if (!ctx) return false;
  const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
  cv.width = Math.max(1, Math.round(W * dpr)); cv.height = Math.max(1, Math.round(H * dpr));
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);

  const prog = Math.max(0.08, Math.min(1, progress == null ? 1 : Number(progress)));
  const rows = Math.max(1, d.rows); const barH = H / rows; const maxW = W * 0.40 * prog;
  const hasGrad = typeof ctx.createLinearGradient === 'function';
  const hasFill = typeof ctx.fill === 'function';
  const quadTo = (cx, cy, x, y) => { if (typeof ctx.quadraticCurveTo === 'function') ctx.quadraticCurveTo(cx, cy, x, y); else ctx.lineTo(x, y); };
  const closeP = () => { if (typeof ctx.closePath === 'function') ctx.closePath(); };
  const yOf = (p) => H - ((p - d.pLo) / Math.max(1e-9, d.pHi - d.pLo)) * H;
  const yVah = Math.max(0, Math.min(H, yOf(d.vah))); const yVal = Math.max(0, Math.min(H, yOf(d.val)));
  const vaTop = Math.min(yVah, yVal); const vaH = Math.max(1, Math.abs(yVal - yVah));

  // Layer 1: 平滑琉璃密度轮廓（左锚向右淡出，70% 价值核心提亮）
  const tot = new Float64Array(rows); const sm = new Float64Array(rows); let maxSm = 0;
  for (let i = 0; i < rows; i += 1) tot[i] = (d.up[i] || 0) + (d.dn[i] || 0);
  for (let i = 0; i < rows; i += 1) {
    const a = i > 0 ? tot[i - 1] : tot[i]; const b = tot[i]; const c = i < rows - 1 ? tot[i + 1] : tot[i];
    sm[i] = a * 0.22 + b * 0.56 + c * 0.22; if (sm[i] > maxSm) maxSm = sm[i];
  }
  if (maxSm > 0 && rows >= 2) {
    const pts = [];
    for (let i = 0; i < rows; i += 1) pts.push({ x: (sm[i] / maxSm) * maxW, y: H - (i + 0.5) * barH });
    const trace = (close) => {
      ctx.beginPath();
      if (close) { ctx.moveTo(0, pts[0].y); ctx.lineTo(pts[0].x, pts[0].y); } else ctx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length - 1; i += 1) quadTo(pts[i].x, pts[i].y, (pts[i].x + pts[i + 1].x) * 0.5, (pts[i].y + pts[i + 1].y) * 0.5);
      const last = pts[pts.length - 1]; ctx.lineTo(last.x, last.y);
      if (close) { ctx.lineTo(0, last.y); closeP(); }
    };
    let gFill = P.accent;
    if (hasGrad && maxW > 4) { const g = ctx.createLinearGradient(0, 0, maxW, 0); g.addColorStop(0, P.accent); g.addColorStop(0.62, P.accent); g.addColorStop(1, 'transparent'); gFill = g; }
    if (hasFill) {
      withCanvasAlpha(ctx, P.isDark ? 0.17 : 0.13, () => { ctx.fillStyle = gFill; trace(true); ctx.fill(); });
      if (typeof ctx.clip === 'function' && typeof ctx.rect === 'function') {
        ctx.save(); ctx.beginPath(); ctx.rect(0, vaTop, W, vaH); ctx.clip();
        withCanvasAlpha(ctx, P.isDark ? 0.12 : 0.09, () => { ctx.fillStyle = gFill; trace(true); ctx.fill(); });
        ctx.restore();
      }
    }
    ctx.save(); ctx.lineWidth = 1.25;
    withCanvasAlpha(ctx, P.isDark ? 0.58 : 0.50, () => { ctx.strokeStyle = P.accent; trace(false); ctx.stroke(); });
    ctx.restore();
  }

  // Layer 2: 纤细红/绿水平渐变买卖微柱
  const fillBar = (x, y, w, h, col, alpha) => {
    if (!(w > 0.35)) return;
    let fill = col;
    if (hasGrad && w > 4) { const g = ctx.createLinearGradient(x, 0, x + w, 0); g.addColorStop(0, col); g.addColorStop(0.75, col); g.addColorStop(1, 'transparent'); fill = g; }
    withCanvasAlpha(ctx, alpha, () => { ctx.fillStyle = fill; ctx.fillRect(x, y, w, Math.max(1, h)); });
  };
  const bh = Math.max(1, barH * 0.62);
  for (let i = 0; i < rows; i += 1) {
    const y = H - (i + 0.5) * barH - bh * 0.5;
    const uw = d.maxV > 0 ? (d.up[i] / d.maxV) * maxW : 0; const dw = d.maxV > 0 ? (d.dn[i] / d.maxV) * maxW : 0;
    const inVa = i >= d.vaFrom && i <= d.vaTo;
    fillBar(2, y, uw, bh, P.up, inVa ? 0.54 : 0.22);
    fillBar(2 + uw, y, dw, bh, P.down, inVa ? 0.50 : 0.20);
  }

  // Layer 3: 70% 价值核心左缘细光轨
  withCanvasAlpha(ctx, 0.76, () => { ctx.fillStyle = P.purple || P.accent; ctx.fillRect(0.5, vaTop, 2.5, vaH); });

  // Layer 4: POC 琥珀金线 + 亮珠 + 右缘微标签；VAH/VAL 柔虚线（与 POC 间距 < 13px 时避让标签防重叠）
  const yPoc = Math.max(4, Math.min(H - 4, yOf(d.poc)));
  const lines = [['VAH', d.vah, P.dim || P.fg, 0.54, [3, 3], 1], ['POC', d.poc, P.warn || P.fg, 0.94, [], 1.5], ['VAL', d.val, P.dim || P.fg, 0.54, [3, 3], 1]];
  lines.forEach(([lb, px, col, al, dash, lw]) => {
    const yy = Math.max(4, Math.min(H - 4, yOf(px)));
    ctx.save();
    if (typeof ctx.setLineDash === 'function') ctx.setLineDash(dash);
    withCanvasAlpha(ctx, al, () => {
      ctx.strokeStyle = col; ctx.lineWidth = lw;
      ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(W, yy); ctx.stroke();
      if (lb === 'POC' && typeof ctx.arc === 'function' && hasFill) {
        const ox = Math.min(W - 8, Math.max(4, maxW * 0.88));
        [[5.2, 0.22, col], [2.4, 0.96, col]].forEach(([r, oa, oc]) => withCanvasAlpha(ctx, oa, () => {
          ctx.fillStyle = oc; ctx.beginPath(); ctx.arc(ox, yy, r, 0, Math.PI * 2); ctx.fill();
        }));
      }
      if (lb === 'POC' || Math.abs(yy - yPoc) >= 13) {
        ctx.font = (lb === 'POC' ? '600 ' : '') + '10px sans-serif';
        ctx.textAlign = 'right'; ctx.fillStyle = col;
        ctx.fillText(lb + ' ' + px.toFixed(2), W - 5, Math.max(11, Math.min(H - 3, yy - 3)));
      }
    });
    ctx.restore();
  });
  return true;
}

/** 计算区间成交量分档与 70% VA / POC 统计。 */
export function calcVpProfile(src, dr, rows) {
  if (!src?.length || !dr || !(dr.hi > dr.lo)) return null;
  const r = rows || 24; const step = (dr.hi - dr.lo) / r;
  const up = new Array(r).fill(0); const dn = new Array(r).fill(0); let maxV = 0;
  src.forEach((b) => {
    const v = Number(b.volume) || 0; if (!(v > 0)) return;
    const bl = Math.max(dr.lo, b.low); const bh = Math.min(dr.hi, b.high); if (!(bh >= bl)) return;
    const arr = b.close >= b.open ? up : dn; const sp = bh - bl;
    const k1 = Math.max(0, Math.min(r - 1, Math.floor((bl - dr.lo) / step)));
    if (!(sp > 0)) { arr[k1] += v; return; }
    const k2 = Math.max(0, Math.min(r - 1, Math.floor((bh - dr.lo) / step)));
    for (let k = k1; k <= k2; k += 1) { const ov = Math.min(bh, dr.lo + (k + 1) * step) - Math.max(bl, dr.lo + k * step); if (ov > 0) arr[k] += v * ov / sp; }
  });
  for (let i = 0; i < r; i += 1) if (up[i] + dn[i] > maxV) maxV = up[i] + dn[i];
  const rd = maxV > 0 ? vpReadStat(src, dr.lo, dr.hi, 70, 0.01) : null;
  return rd ? { rows: r, up, dn, maxV, pLo: dr.lo, pHi: dr.hi, poc: rd.poc, vah: rd.vah, val: rd.val, vaFrom: Math.max(0, Math.min(r - 1, Math.floor((rd.val - dr.lo) / step))), vaTo: Math.max(0, Math.min(r - 1, Math.ceil((rd.vah - dr.lo) / step) - 1)) } : null;
}

/** 构造悬停区间筹码统计卡 HTML（右键拖选筹码与工具箱区间成交量共用）。 */
export function buildRangeInfoHtml(bars, lo, hi, dd, fmtVol, fmtAmt, footText) {
  let vS = 0; let aS = 0; let toS = 0; let aOk = false; let toOk = false; let nU = 0; let nD = 0; let nF = 0;
  let pLo = Infinity; let pHi = -Infinity;
  for (let i = lo; i <= hi; i += 1) {
    const b = bars[i]; if (!b) continue;
    if (b.low < pLo) pLo = b.low; if (b.high > pHi) pHi = b.high;
    vS += b.volume || 0;
    if (b.amount != null) { aS += b.amount; aOk = true; }
    if (b.turnover != null) { toS += b.turnover; toOk = true; }
    if (b.close > b.open) nU += 1; else if (b.close < b.open) nD += 1; else nF += 1;
  }
  const cnt = Math.max(1, hi - lo + 1);
  const c0 = bars[lo]?.close || 0; const c1 = bars[hi]?.close || 0;
  const chg = (c0 > 0 && c1 > 0) ? (c1 / c0 - 1) * 100 : null;
  const amp = (pLo > 0 && pHi >= pLo) ? ((pHi - pLo) / pLo) * 100 : null;
  const chgCls = chg == null ? '' : (chg > 0 ? 'is-up' : (chg < 0 ? 'is-down' : ''));
  const upPct = Math.round((nU / cnt) * 100);
  const row = (k, v, cls) => '<div class="klv2-ri-k">' + k + '</div><div class="klv2-ri-v ' + (cls || '') + '">' + v + '</div>';
  return '<div class="klv2-ri-hd"><span class="klv2-ri-title">区间筹码 · ' + cnt + ' 根</span>'
    + '<span class="klv2-ri-chg ' + chgCls + '">' + (chg == null ? '—' : ((chg > 0 ? '+' : '') + chg.toFixed(2) + '%')) + '</span></div>'
    + '<div class="klv2-ri-bar"><i class="klv2-ri-up" style="width:' + upPct + '%"></i><i class="klv2-ri-dn" style="width:' + (100 - upPct) + '%"></i></div>'
    + '<div class="klv2-ri-grid">'
    + row('起止价', c0.toFixed(2) + ' → ' + c1.toFixed(2), chgCls)
    + row('振幅区间', (pLo < Infinity ? pLo.toFixed(2) + '~' + pHi.toFixed(2) : '—') + (amp != null ? ' (' + amp.toFixed(1) + '%)' : ''))
    + row('阳 / 阴', '<span class="is-up">' + nU + '</span> / <span class="is-down">' + nD + '</span>' + (nF ? ' (平' + nF + ')' : ''))
    + row('成交量', fmtVol(vS))
    + (aOk ? row('成交额', fmtAmt(aS)) : '') + (toOk ? row('换手率', toS.toFixed(2) + '%') : '')
    + (dd ? row('主峰 POC', dd.poc.toFixed(2), 'is-warn') + row('70% VA', dd.val.toFixed(2) + '~' + dd.vah.toFixed(2)) : '')
    + '</div><div class="klv2-ri-foot">' + esc(footText || '悬停 POC/VA 线可锁射线 · 左键或 Esc 清除') + '</div>';
}

function clampPop(el, x, y) {
  if (typeof window === 'undefined') return;
  el.style.left = '0px'; el.style.top = '0px';
  const r = el.getBoundingClientRect();
  el.style.left = Math.min(Math.max(8, x), Math.max(8, window.innerWidth - r.width - 8)) + 'px';
  el.style.top = Math.min(Math.max(8, y), Math.max(8, window.innerHeight - r.height - 8)) + 'px';
}

/** 渲染并绑定毛玻璃划线属性浮窗（颜色、线宽、线型、左右延展、黄金分割/百分比、反转、底色、锁定、复制、删除）。 */
export function openDrawingPopover(ctx) {
  if (typeof document === 'undefined' || !ctx || !ctx.cur) return;
  const { ev, cur, gid, title, pal: P, prefOf, savePrefs, applyStyle, updateDrawing, cloneDrawing, removeId, refreshVpDrawing, onToast, closePop, reopen } = ctx;
  let pop = document.getElementById(POP_ID);
  if (!pop) { pop = document.createElement('div'); pop.id = POP_ID; pop.className = 'klv2-pop'; document.body.appendChild(pop); }
  const kind = cur.kind; const st = cur.style || {};
  const sw = (ks, act, a) => '<div class="klv2-pop-sws">' + ks.map((k) => {
    const c = P[k] || P.accent;
    return '<button type="button" class="klv2-pop-sw' + (c === act ? ' is-on' : '') + '" data-' + a + '="' + esc(c) + '" style="background:' + esc(c) + '"></button>';
  }).join('') + '</div>';
  const seg = (items, curV, a) => '<div class="klv2-seg">' + items.map(([v, lb]) => '<button type="button" class="klv2-seg-btn' + (String(v) === String(curV) ? ' is-on' : '') + '" data-' + a + '="' + esc(v) + '">' + esc(lb) + '</button>').join('') + '</div>';
  const tog = (act, lb, on) => '<button type="button" class="klv2-mini-btn' + (on ? ' is-on' : '') + '" data-' + act + '="1">' + esc(lb) + '</button>';

  let body = '';
  if (kind === 'fixed-range-volume-profile') {
    const vpP = prefOf('fixed-range-volume-profile'); const vpC = st.vp || {};
    body = '<div class="klv2-pop-sec">柱体透明度（越大越淡）</div>' + seg([[42, '42'], [64, '64'], [78, '78'], [90, '90']], Number(vpP.vpTransparency ?? 64), 'vt')
      + '<div class="klv2-pop-sec">框底色与透明度</div>' + sw(SW_VPBOX, vpP.vpBoxColor || P.accent, 'bc')
      + seg([[65, '65'], [80, '80'], [92, '92'], [96, '96']], Number(vpP.vpBoxTransparency ?? 92), 'bt')
      + '<div class="klv2-pop-sec">价值区线与线宽</div><div class="klv2-pop-row">'
      + [['poc', 'POC'], ['vah', 'VAH'], ['val', 'VAL']].map(([k, lb]) => '<button type="button" class="klv2-mini-btn' + (vpC[k]?.visible !== false ? ' is-on' : '') + '" data-vl="' + k + '">' + lb + '</button>').join('')
      + seg([[1, '1'], [2, '2'], [3, '3']], Number(vpP.vpLineWidth ?? 2), 'vw') + '</div>';
  } else {
    body = '<div class="klv2-pop-sec">颜色</div>' + sw(SW_DRAW, st.color || P.accent, 'c');
    if (kind !== 'text') {
      body += '<div class="klv2-pop-row"><span>线宽</span>' + seg([[1, '1'], [1.5, '1.5'], [2, '2'], [3, '3']], Number(st.lineWidth || st.width || 1.5), 'w') + '</div>'
        + '<div class="klv2-pop-row"><span>线型</span>' + seg([['solid', '实线'], ['dashed', '虚线'], ['dotted', '点线']], st.lineStyle || (kind === 'fib-retracement' ? 'dashed' : 'solid'), 'ls') + '</div>';
    }
    if (EXT_KINDS[kind] || kind === 'trend-line' || kind === 'ray' || kind === 'arrow') {
      const extBtns = [];
      if (EXT_KINDS[kind]) { extBtns.push(tog('extl', '← 左延', !!st.extendLeft)); extBtns.push(tog('extr', '右延 →', !!st.extendRight)); }
      if ((kind === 'trend-line' || kind === 'ray' || kind === 'arrow') && !gid) extBtns.push(tog('stats', '涨跌标', !!st.showStats));
      if (extBtns.length) body += '<div class="klv2-pop-row"><span>延伸与标注</span><div style="display:flex;gap:4px">' + extBtns.join('') + '</div></div>';
    }
    if (kind === 'fib-retracement') {
      const preset = cur.pctPreset || prefOf('pct-line').pctPreset || 'pct';
      const isZeroStart = st.reverse !== false;
      body += '<div class="klv2-pop-row"><span>刻度</span>' + seg([['pct', '百分比'], ['fib', '黄金分割']], preset, 'fibp') + '</div>'
        + '<div class="klv2-pop-row"><span>区间</span><div style="display:flex;gap:4px">' + tog('rev', isZeroStart ? '⇅ 0%→100%' : '⇅ 100%→0%', !isZeroStart) + tog('fibbg', '淡底色', st.fillBackground !== false) + '</div></div>';
    }
    if (FILL_KINDS[kind]) {
      body += '<div class="klv2-pop-row"><span>底色透明</span>' + seg([[50, '50%'], [70, '70%'], [86, '86%'], [94, '94%']], Number(st.transparency ?? 86), 't') + '</div>';
    }
    if (kind === 'text') {
      body += '<div class="klv2-pop-row"><input class="klv2-input" data-txt="1" maxlength="60" value="' + esc(cur.text || '') + '" placeholder="标注文字…"><button type="button" class="klv2-mini-btn is-on" data-txtsave="1">确定</button></div>'
        + '<div class="klv2-pop-row"><span>字号</span>' + seg([[11, '小'], [13, '中'], [15, '大']], Number(st.fontSize || 12), 'fs') + '</div>'
        + '<div class="klv2-pop-row"><span>样式</span><div style="display:flex;gap:4px">' + tog('bold', '粗体', !!st.bold) + tog('tbox', '底框', !!st.fillBackground) + '</div></div>';
    }
  }

  pop.dataset.owner = 'drawings';
  pop.innerHTML = '<div class="klv2-pop-hd"><span>' + esc(title) + (cur.locked ? ' · 已锁' : '') + '</span><button type="button" class="klv2-mini-btn" data-close="1">✕</button></div>'
    + body + '<div class="klv2-pop-acts">' + tog('lock', cur.locked ? '解锁' : '锁定', !!cur.locked)
    + '<button type="button" class="klv2-mini-btn" data-clone="1">复制</button>'
    + '<button type="button" class="klv2-mini-btn is-danger" data-del="1">' + (gid ? '删除对称线' : '删除') + '</button></div>';
  pop.hidden = false;
  clampPop(pop, ev ? ev.clientX + 8 : 140, ev ? ev.clientY + 8 : 140);

  const ti = pop.querySelector('input[data-txt]');
  const saveTxt = () => { if (!ti) return; updateDrawing(cur.id, { text: ti.value.trim() || '文字' }); closePop(); };
  if (ti) {
    if (ev?.autoFocusText) setTimeout(() => { ti.focus(); ti.select(); }, 20);
    ti.onkeydown = (ke) => { if (ke.key === 'Enter') { ke.preventDefault(); saveTxt(); } else if (ke.key === 'Escape') { ke.stopPropagation(); closePop(); } };
  }
  pop.onclick = (ce) => {
    const b = ce.target?.closest?.('button'); if (!b || pop.dataset.owner !== 'drawings') return;
    ce.stopPropagation(); const ds = b.dataset;
    if (ds.close) return closePop();
    if (ds.txtsave) return saveTxt();
    if (ds.del) { removeId(cur.id); closePop(); onToast?.('划线已删除', 'ok'); return; }
    if (ds.lock) { updateDrawing(cur.id, { locked: !cur.locked }); onToast?.(cur.locked ? '已解锁划线' : '已锁定划线（防误拖）', 'ok'); return reopen(); }
    if (ds.clone) { cloneDrawing(cur.id); closePop(); onToast?.('已复制划线', 'ok'); return; }
    if (ds.c) { applyStyle(cur.id, { color: ds.c }); return reopen(); }
    if (ds.w) { const w = Number(ds.w); applyStyle(cur.id, { lineWidth: w, width: w }); return reopen(); }
    if (ds.ls) { applyStyle(cur.id, { lineStyle: ds.ls }); return reopen(); }
    if (ds.extl) { applyStyle(cur.id, { extendLeft: !st.extendLeft }); return reopen(); }
    if (ds.extr) { applyStyle(cur.id, { extendRight: !st.extendRight }); return reopen(); }
    if (ds.stats) { const on = !st.showStats; applyStyle(cur.id, { showStats: on, showPriceRange: true, showPercentPriceRange: true, showBarsRange: true }); return reopen(); }
    if (ds.fibp) { const pr = ds.fibp === 'pct' ? 'pct' : 'fib'; prefOf('pct-line').pctPreset = pr; savePrefs(); updateDrawing(cur.id, { pctPreset: pr }); applyStyle(cur.id, { levels: buildFibLevels(pr, P, st.color || P.accent) }); return reopen(); }
    if (ds.rev) { applyStyle(cur.id, { reverse: !(st.reverse !== false) }); return reopen(); }
    if (ds.fibbg) { applyStyle(cur.id, { fillBackground: st.fillBackground === false, transparency: 90 }); return reopen(); }
    if (ds.t) { applyStyle(cur.id, { fillBackground: true, transparency: Number(ds.t) }); return reopen(); }
    if (ds.fs) { applyStyle(cur.id, { fontSize: Number(ds.fs) }); return reopen(); }
    if (ds.bold) { applyStyle(cur.id, { bold: !st.bold }); return reopen(); }
    if (ds.tbox) { const on = !st.fillBackground; applyStyle(cur.id, { fillBackground: on, drawBorder: on, backgroundColor: P.card2, borderColor: P.line, transparency: 20 }); return reopen(); }
    if (ds.vt || ds.bt || ds.vw || ds.bc || ds.vl) {
      const vpP = prefOf('fixed-range-volume-profile');
      if (ds.vt) vpP.vpTransparency = Number(ds.vt); if (ds.bt) vpP.vpBoxTransparency = Number(ds.bt);
      if (ds.vw) vpP.vpLineWidth = Number(ds.vw); if (ds.bc) vpP.vpBoxColor = ds.bc;
      if (ds.vl) { const fk = ds.vl + 'Visible'; vpP[fk] = vpP[fk] === false; }
      savePrefs(); refreshVpDrawing(cur.id); reopen();
    }
  };
}
