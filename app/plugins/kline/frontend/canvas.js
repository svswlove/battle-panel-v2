// K 线插件 · 画布绘制层（日线 / 分时 / 筹码峰，主题 token 现取）
import { dailyAxis, intradayAxis, overlayExtent } from './marks.js?v=0.9.72';

const tok = (name, fb) => { try { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fb; } catch { return fb; } };

export function palette() {
  return {
    up: tok('--up-solid', 'currentColor'), down: tok('--down-solid', 'currentColor'),
    upBg: tok('--up-bg', 'transparent'), downBg: tok('--down-bg', 'transparent'),
    accent: tok('--accent', 'currentColor'), warn: tok('--warn-solid', 'currentColor'),
    dim: tok('--dim', 'currentColor'), fg: tok('--fg', 'currentColor'),
    line: tok('--line', 'currentColor'), grid: tok('--line-soft', 'transparent'), mono: tok('--font-mono', 'monospace'),
  };
}

export function setup(canvas) {
  const dpr = window.devicePixelRatio || 1, w = canvas.clientWidth || 640, h = canvas.clientHeight || 280;
  canvas.width = w * dpr; canvas.height = h * dpr;
  const c = canvas.getContext('2d');
  c.setTransform(1, 0, 0, 1, 0, 0); c.scale(dpr, dpr); c.clearRect(0, 0, w, h);
  return { c, w, h };
}

function drawRule(c, x1, y1, x2, y2, stroke, width = 1, alpha = 1, dash = []) {
  c.strokeStyle = stroke; c.lineWidth = width; c.globalAlpha = alpha; c.setLineDash(dash);
  c.beginPath(); c.moveTo(x1, y1); c.lineTo(x2, y2); c.stroke();
  c.setLineDash([]); c.globalAlpha = 1;
}
function drawPath(c, count, xAt, yAt, stroke, width, alpha = 1) {
  let started = false;
  c.strokeStyle = stroke; c.lineWidth = width; c.globalAlpha = alpha; c.setLineDash([]);
  c.beginPath();
  for (let i = 0; i < count; i++) {
    const y = yAt(i);
    if (y == null) { started = false; continue; }
    const x = xAt(i);
    if (!started) { c.moveTo(x, y); started = true; } else c.lineTo(x, y);
  }
  c.stroke(); c.globalAlpha = 1;
}
const drawEmpty = (c, P, msg) => { c.fillStyle = P.dim; c.font = '12px sans-serif'; c.fillText(msg, 12, 22); };

export function drawDaily(canvas, bars, states, opts) {
  const { c, w, h } = setup(canvas);
  if (!bars.length) return;
  const P = palette(), n = bars.length, AX = dailyAxis(bars, w, h, opts?.pad);
  if (!AX) return;
  const { pad, lo: min, hi: max, xAt: X, yOf: Y } = AX;

  if (states?.length === n) {
    const step = n > 1 ? (w - pad * 2) / (n - 1) : 0;
    for (let i = 0; i < n; i++) {
      if (!states[i]) continue;
      c.fillStyle = (states[i] === '多' || states[i] === '偏多') ? P.upBg : P.downBg;
      c.fillRect(Math.max(pad, n === 1 ? pad : X(i) - step / 2), pad, Math.max(1, step), h - pad * 2);
    }
  }

  const yField = (key) => (i) => { const v = bars[i][key]; return (v == null || !Number.isFinite(Number(v))) ? null : Y(Number(v)); };
  drawPath(c, n, X, yField('white'), P.fg, 1.0);
  drawPath(c, n, X, yField('yellow'), P.warn, 1.2);

  const bw = Math.max(1, Math.min(9, (w - pad * 2) / Math.max(n, 1) * 0.62));
  bars.forEach((b, i) => {
    const o = Number(b.open), cl = Number(b.close), hi = Number(b.high), lo2 = Number(b.low);
    if (![o, cl, hi, lo2].every(Number.isFinite)) return;
    const col = cl >= o ? P.up : P.down, x = X(i), yO = Y(o), yC = Y(cl);
    drawRule(c, x, Y(hi), x, Y(lo2), col, 1);
    c.fillStyle = col;
    c.fillRect(x - bw / 2, Math.min(yO, yC), bw, Math.max(1, Math.abs(yC - yO)));
  });

  drawPath(c, n, X, yField('close'), P.accent, 1, 0.55);

  const dn = opts?.dn;
  if (dn?.sig?.length === n) {
    const wMark = Math.max(bw + 2, Math.min(bw * 1.8, 12));
    bars.forEach((b, i) => {
      if (!dn.sig[i]) return;
      const o = Number(b.open), cl = Number(b.close);
      if (!Number.isFinite(o) || !Number.isFinite(cl)) return;
      const yO = Y(o), yC = Y(cl);
      c.fillStyle = 'rgb(255,61,61)';
      c.fillRect(X(i) - wMark / 2, Math.min(yO, yC), wMark, Math.max(2, Math.abs(yC - yO)));
    });
  }

  if (opts?.labels !== false) {
    c.fillStyle = P.dim; c.font = '11px sans-serif';
    const minText = min.toFixed(2);
    c.fillText(max.toFixed(2), pad, 14); c.fillText(minText, pad, h - 6);
    const mw = typeof c.measureText === 'function' ? Math.ceil(c.measureText(minText).width) : minText.length * 6;
    c.fillText(bars[0].date, pad + mw + 8, h - 6);
    c.fillText(bars[n - 1].date, w - 86, h - 6);
  }
  if (opts?.legend !== false) {
    c.fillStyle = P.warn; c.fillText('黄线', pad + 2, 26);
    c.fillStyle = P.fg; c.fillText('白线', pad + 34, 26);
  }
}

// ---------------------------------------------------------------- 分时

export function drawIntraday(canvas, d, overlay, opts) {
  const { c, w, h } = setup(canvas), P = palette(), pts = d.points || [];
  if (!pts.length) return drawEmpty(c, P, '无分时数据');
  const series = (overlay?.series || []).filter((s) => s?.pct?.length).slice(0, 3);
  const volH = opts?.volume ? Math.max(26, Math.min(56, Math.round(h * 0.20))) : 0;
  const priceH = Math.max(40, h - (volH ? volH + 6 : 0));
  const AX = intradayAxis(d, w, priceH, overlayExtent(series));
  if (!AX) return drawEmpty(c, P, '缺昨收，无法定涨跌幅轴');

  const { pre, slots, lo, hi, n: nSlots, plotH, yOf: Y } = AX;
  const padL = AX.rect.l, padR = w - AX.rect.r, padT = AX.rect.t, X = (i) => AX.xAt(i, nSlots);

  for (let i = 0; i <= 4; i++) drawRule(c, padL, padT + plotH * i / 4, w - padR, padT + plotH * i / 4, P.grid);
  if (Number.isFinite(pre)) {
    drawRule(c, padL, Y(pre), w - padR, Y(pre), P.dim, 1, 0.5, [4, 4]);
    c.font = '10px ' + P.mono; c.textAlign = 'right';
    for (let i = 0; i <= 4; i += (w < 340 ? 2 : 1)) {
      const pct = ((hi - (hi - lo) * i / 4 - pre) / pre) * 100;
      c.fillStyle = pct > 0.001 ? P.up : (pct < -0.001 ? P.down : P.dim);
      c.fillText(`${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`, padL - 6, padT + plotH * i / 4 + 3);
    }
    c.textAlign = 'left';
  }

  const noonIdx = slots.indexOf('11:30');
  if (noonIdx >= 0) drawRule(c, X(noonIdx), padT, X(noonIdx), padT + plotH, P.line, 1, 0.6);

  const marks = ['09:30', '10:30', '11:30', '14:00', '15:00'];
  marks.forEach((m) => { const i = slots.indexOf(m); if (i >= 0) drawRule(c, X(i), padT, X(i), padT + plotH, P.grid, 1, 0.55); });

  const ptX = (k) => X(pts[k].i != null ? pts[k].i : k);
  drawPath(c, pts.length, ptX, (k) => Y(Number(pts[k].close)), P.fg, 1.6);
  if (pts.every((p) => p.avg != null && Number.isFinite(Number(p.avg)) && Number(p.avg) > 0)) {
    drawPath(c, pts.length, ptX, (k) => Y(Number(pts[k].avg)), P.warn, 1.1);
  }

  c.fillStyle = P.dim; c.font = '10px sans-serif';
  const timeY = volH > 0 ? priceH - 3 : h - 5;
  marks.forEach((m) => { const i = slots.indexOf(m); if (i >= 0) c.fillText(m, Math.min(X(i) - 12, w - padR - 30), timeY); });

  if (series.length) {
    series.forEach((s) => drawPath(c, s.pct.length, X, (i) => (s.pct[i] == null ? null : AX.yOfPct(s.pct[i])), s.color || P.accent, 1.3, 0.95));
    c.font = '10px ' + P.mono; c.textAlign = 'right';
    series.forEach((s, k) => {
      const last = s.pct.filter((v) => v != null).pop();
      c.fillStyle = s.color || P.accent;
      c.fillText((s.label || '') + (last == null ? '' : ` ${last >= 0 ? '+' : ''}${Number(last).toFixed(2)}%`), w - padR - 2, padT + 11 + k * 12);
    });
    c.textAlign = 'left';
  }

  const last = pts[pts.length - 1], yLast = Y(Number(last.close));
  drawRule(c, padL, yLast, w - padR, yLast, P.dim, 1, 0.7, [4, 3]);
  if (opts?.lastLabel !== false) {
    c.textAlign = 'left'; c.font = '11px ' + P.mono;
    c.fillText(String(last.close.toFixed(2)), w - padR - 44, Math.max(10, yLast - 4));
  }

  if (volH > 0) {
    const bandTop = priceH + 6, bandH = Math.max(8, h - bandTop - 3);
    const vols = pts.map((p) => Number(p.volume) || 0), sorted = vols.slice().sort((a, b) => a - b);
    const maxVol = sorted[sorted.length - 1] || 0;
    const norm = Math.max(sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))] || 0, maxVol * 0.25) || 1;
    const bw = Math.max(1, ((w - padL - padR) / Math.max(nSlots, 1)) * 0.6);
    drawRule(c, padL, bandTop - 3, w - padR, bandTop - 3, P.line, 1, 0.9);
    c.globalAlpha = 0.85;
    pts.forEach((p, k) => {
      if (!(vols[k] > 0)) return;
      const prevClose = k > 0 ? Number(pts[k - 1].close) : pre;
      c.fillStyle = (!Number.isFinite(prevClose) || Number(p.close) >= prevClose) ? P.up : P.down;
      const hgt = Math.max(1, bandH * (vols[k] / norm));
      c.fillRect(ptX(k) - bw / 2, bandTop + bandH - hgt, bw, hgt);
    });
    c.globalAlpha = 1;
    if (w >= 900) {
      c.fillStyle = P.dim; c.font = '9px ' + P.mono; c.textAlign = 'right';
      c.fillText(fmtVol(maxVol) + (d.vol_unit ? String(d.vol_unit) : ''), w - padR, bandTop + 9);
      c.textAlign = 'left';
    }
  }
}

const fmtVol = (v) => {
  const n = Number(v);
  return (!Number.isFinite(n) || n <= 0) ? '0' : n >= 1e8 ? (n / 1e8).toFixed(2) + '亿' : n >= 1e4 ? (n / 1e4).toFixed(1) + '万' : String(Math.round(n));
};

export function drawChips(canvas, vp, d) {
  const { c, w, h } = setup(canvas), P = palette(), buckets = vp.buckets || [];
  if (!buckets.length) return drawEmpty(c, P, '无筹码数据');
  const pre = vp.pre_close || d?.pre_close, prices = buckets.map((b) => Number(b.p));
  const lo = Math.min(...prices), hi = Math.max(...prices), maxV = Math.max(...buckets.map((b) => Number(b.v)), 1);
  const padL = 8, padR = 52, padT = 10, padB = 16, plotW = w - padL - padR, plotH = h - padT - padB;
  const Y = (p) => padT + plotH * (1 - (p - lo) / ((hi - lo) || 1));

  c.globalAlpha = 0.55;
  for (const b of buckets) {
    const p = Number(b.p);
    c.fillStyle = (!Number.isFinite(pre) || p >= pre) ? P.up : P.down;
    c.fillRect(padL, Y(p) - 1, Math.max(1, plotW * (Number(b.v) / maxV)), 2);
  }
  c.globalAlpha = 1;
  if (Number.isFinite(pre)) {
    const y = Y(pre);
    drawRule(c, padL, y, w - padR, y, P.dim, 1, 0.5, [4, 4]);
    c.fillStyle = P.dim; c.font = '10px ' + P.mono; c.fillText('昨收', w - padR + 4, y + 3);
  }
  c.fillStyle = P.dim; c.font = '10px sans-serif';
  c.fillText(hi.toFixed(2), padL, padT + 8); c.fillText(lo.toFixed(2), padL, h - 5);
}
