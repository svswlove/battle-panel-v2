// K 线插件 · 画布绘制层（日线 / 分时 / 筹码峰，主题 token 现取）。

import { dailyAxis, intradayAxis, overlayExtent } from './marks.js?v=0.9.68';

function tok(name, fallback) {
  try {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  } catch (e) { return fallback; }
}

export function palette() {
  return {
    up: tok('--up-solid', 'currentColor'),
    down: tok('--down-solid', 'currentColor'),
    upBg: tok('--up-bg', 'transparent'),
    downBg: tok('--down-bg', 'transparent'),
    accent: tok('--accent', 'currentColor'),
    warn: tok('--warn-solid', 'currentColor'),
    dim: tok('--dim', 'currentColor'),
    fg: tok('--fg', 'currentColor'),
    line: tok('--line', 'currentColor'),
    grid: tok('--line-soft', 'transparent'),
    mono: tok('--font-mono', 'monospace'),
  };
}

export function setup(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 640, h = canvas.clientHeight || 280;
  canvas.width = w * dpr; canvas.height = h * dpr;
  const c = canvas.getContext('2d');
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.scale(dpr, dpr); c.clearRect(0, 0, w, h);
  return { c, w, h };
}

// ---------------------------------------------------------------- 日线

export function drawDaily(canvas, bars, states, opts) {
  const { c, w, h } = setup(canvas);
  if (!bars.length) return;
  const P = palette();
  const n = bars.length;
  // 价格轴（唯一源 marks.js::dailyAxis）：范围覆盖 开/高/低/收 + 黄白线，蜡烛不出界。
  const AX = dailyAxis(bars, w, h, opts && opts.pad);
  if (!AX) return;
  const pad = AX.pad;
  const min = AX.lo, max = AX.hi;
  const X = AX.xAt;
  const Y = AX.yOf;

  if (states && states.length === n) {
    const step = n > 1 ? (w - pad * 2) / (n - 1) : 0;
    for (let i = 0; i < n; i++) {
      const st = states[i];
      if (!st) continue;
      const bull = st === '多' || st === '偏多';
      c.fillStyle = bull ? P.upBg : P.downBg;
      const x0 = n === 1 ? pad : X(i) - step / 2;
      c.fillRect(Math.max(pad, x0), pad, Math.max(1, step), h - pad * 2);
    }
  }

  const dn = (opts && opts.dn) || null;

  const drawLine = (key, color, width) => {
    let started = false;
    c.strokeStyle = color; c.lineWidth = width; c.beginPath();
    for (let i = 0; i < n; i++) {
      const v = bars[i][key];
      if (v == null || !Number.isFinite(Number(v))) { started = false; continue; }
      const x = X(i), y = Y(Number(v));
      if (!started) { c.moveTo(x, y); started = true; } else { c.lineTo(x, y); }
    }
    c.stroke();
  };
  drawLine('white', P.fg, 1.0);
  drawLine('yellow', P.warn, 1.2);

  const bw = Math.max(1, Math.min(9, (w - pad * 2) / Math.max(n, 1) * 0.62));
  bars.forEach((b, i) => {
    const o = Number(b.open), cl = Number(b.close);
    const hi = Number(b.high), lo2 = Number(b.low);
    if (![o, cl, hi, lo2].every(Number.isFinite)) return;
    const up = cl >= o;
    const col = up ? P.up : P.down;
    const x = X(i);
    c.strokeStyle = col; c.lineWidth = 1;
    c.beginPath(); c.moveTo(x, Y(hi)); c.lineTo(x, Y(lo2)); c.stroke();
    const yO = Y(o), yC = Y(cl);
    const top = Math.min(yO, yC), hgt = Math.max(1, Math.abs(yC - yO));
    c.fillStyle = col;
    c.fillRect(x - bw / 2, top, bw, hgt);
  });

  c.strokeStyle = P.accent; c.lineWidth = 1; c.globalAlpha = .55; c.beginPath();
  bars.forEach((b, i) => {
    const v = Number(b.close);
    if (!Number.isFinite(v)) return;
    i ? c.lineTo(X(i), Y(v)) : c.moveTo(X(i), Y(v));
  });
  c.stroke(); c.globalAlpha = 1;

  // 动能K 染色（COLOR3D3DFF 原值，已登记 test_fe_shell_bridge.RGBA_ALLOWED_BY_FILE）
  if (dn && dn.sig && dn.sig.length === n) {
    const wMark = Math.max(bw + 2, Math.min(bw * 1.8, 12));
    bars.forEach((b, i) => {
      if (!dn.sig[i]) return;
      const o = Number(b.open), cl = Number(b.close);
      if (!Number.isFinite(o) || !Number.isFinite(cl)) return;
      const yO = Y(o), yC = Y(cl);
      const top = Math.min(yO, yC), hgt = Math.max(2, Math.abs(yC - yO));
      c.fillStyle = 'rgb(255,61,61)';
      c.fillRect(X(i) - wMark / 2, top, wMark, hgt);
    });
  }

  if (!(opts && opts.labels === false)) {
    c.fillStyle = P.dim; c.font = '11px sans-serif';
    const minText = min.toFixed(2);
    c.fillText(max.toFixed(2), pad, 14);
    c.fillText(minText, pad, h - 6);
    const firstDateX = pad + ((typeof c.measureText === 'function')
      ? Math.ceil(c.measureText(minText).width)
      : minText.length * 6) + 8;
    c.fillText(bars[0].date, firstDateX, h - 6);
    c.fillText(bars[bars.length - 1].date, w - 86, h - 6);
  }
  if (!(opts && opts.legend === false)) {
    c.fillStyle = P.warn; c.fillText('黄线', pad + 2, 26);
    c.fillStyle = P.fg; c.fillText('白线', pad + 34, 26);
  }
}

// ---------------------------------------------------------------- 分时

export function drawIntraday(canvas, d, overlay, opts) {
  const { c, w, h } = setup(canvas);
  const P = palette();
  const pts = d.points || [];
  if (!pts.length) {
    c.fillStyle = P.dim; c.font = '12px sans-serif';
    c.fillText('无分时数据', 12, 22);
    return;
  }
  const series = ((overlay && overlay.series) || []).filter(s => s && s.pct && s.pct.length).slice(0, 3);
  const wantVol = !!(opts && opts.volume);
  const volH = wantVol ? Math.max(26, Math.min(56, Math.round(h * 0.20))) : 0;
  const priceH = Math.max(40, h - (volH ? volH + 6 : 0));
  const AX = intradayAxis(d, w, priceH, overlayExtent(series));
  if (!AX) {
    c.fillStyle = P.dim; c.font = '12px sans-serif';
    c.fillText('缺昨收，无法定涨跌幅轴', 12, 22);
    return;
  }
  const pre = AX.pre;
  const slots = AX.slots;
  const padL = AX.rect.l, padR = w - AX.rect.r, padT = AX.rect.t, plotH = AX.plotH;
  const lo = AX.lo, hi = AX.hi;
  const nSlots = AX.n;
  const X = (i) => AX.xAt(i, nSlots);
  const Y = AX.yOf;

  c.strokeStyle = P.grid; c.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = padT + plotH * i / 4;
    c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke();
  }
  if (Number.isFinite(pre)) {
    const y = Y(pre);
    c.strokeStyle = P.dim; c.globalAlpha = .5; c.setLineDash([4, 4]);
    c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke();
    c.setLineDash([]); c.globalAlpha = 1;
    const tickStep = (w < 340) ? 2 : 1;
    c.font = '10px ' + P.mono; c.textAlign = 'right';
    for (let i = 0; i <= 4; i += tickStep) {
      const v = hi - (hi - lo) * i / 4;
      const pct = ((v - pre) / pre) * 100;
      c.fillStyle = pct > 0.001 ? P.up : (pct < -0.001 ? P.down : P.dim);
      c.fillText(`${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`, padL - 6, padT + plotH * i / 4 + 3);
    }
    if (tickStep > 1) {
      const v = lo; const pct = ((v - pre) / pre) * 100;
      c.fillStyle = pct < -0.001 ? P.down : P.dim;
      c.fillText(`${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`, padL - 6, padT + plotH + 3);
    }
    c.textAlign = 'left';
  }

  const noonIdx = slots.indexOf('11:30');
  if (noonIdx >= 0) {
    c.strokeStyle = P.line; c.globalAlpha = .6;
    c.beginPath(); c.moveTo(X(noonIdx), padT); c.lineTo(X(noonIdx), padT + plotH); c.stroke();
    c.globalAlpha = 1;
  }

  c.strokeStyle = P.grid; c.lineWidth = 1; c.globalAlpha = .55;
  ['09:30', '10:30', '11:30', '14:00', '15:00'].forEach((m) => {
    const i = slots.indexOf(m);
    if (i < 0) return;
    const x = X(i);
    c.beginPath(); c.moveTo(x, padT); c.lineTo(x, padT + plotH); c.stroke();
  });
  c.globalAlpha = 1;

  c.lineWidth = 1.6; c.strokeStyle = P.fg; c.beginPath();
  pts.forEach((p, k) => {
    const x = X(p.i != null ? p.i : k), y = Y(Number(p.close));
    k ? c.lineTo(x, y) : c.moveTo(x, y);
  });
  c.stroke();

  const hasAvg = pts.every(p => p.avg != null && Number.isFinite(Number(p.avg)) && Number(p.avg) > 0);
  if (hasAvg) {
    c.strokeStyle = P.warn; c.lineWidth = 1.1; c.beginPath();
    pts.forEach((p, k) => {
      const x = X(p.i != null ? p.i : k), y = Y(Number(p.avg));
      k ? c.lineTo(x, y) : c.moveTo(x, y);
    });
    c.stroke();
  }

  c.fillStyle = P.dim; c.font = '10px sans-serif';
  const timeY = volH > 0 ? priceH - 3 : h - 5;
  const marks = ['09:30', '10:30', '11:30', '14:00', '15:00'];
  marks.forEach((m) => {
    const i = slots.indexOf(m);
    if (i >= 0) c.fillText(m, Math.min(X(i) - 12, w - padR - 30), timeY);
  });

  if (series.length) {
    series.forEach((s) => {
      c.strokeStyle = s.color || P.accent;
      c.lineWidth = 1.3; c.globalAlpha = 0.95; c.setLineDash([]);
      c.beginPath();
      let started = false;
      s.pct.forEach((p, i) => {
        const y = (p == null) ? null : AX.yOfPct(p);
        if (y == null) { started = false; return; }
        const x = X(i);
        if (!started) { c.moveTo(x, y); started = true; } else { c.lineTo(x, y); }
      });
      c.stroke(); c.globalAlpha = 1;
    });
    c.font = '10px ' + P.mono; c.textAlign = 'right';
    series.forEach((s, k) => {
      const last = s.pct.filter(v => v != null).pop();
      const txt = (s.label || '') + (last == null ? '' : ' ' + (last >= 0 ? '+' : '') + Number(last).toFixed(2) + '%');
      c.fillStyle = s.color || P.accent;
      c.fillText(txt, w - padR - 2, padT + 11 + k * 12);
    });
    c.textAlign = 'left';
  }

  const last = pts[pts.length - 1];
  const y = Y(Number(last.close));
  c.strokeStyle = P.dim; c.globalAlpha = 0.7; c.setLineDash([4, 3]);
  c.lineWidth = 1;
  c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke();
  c.setLineDash([]); c.globalAlpha = 1;
  if (!(opts && opts.lastLabel === false)) {
    c.textAlign = 'left'; c.font = '11px ' + P.mono;
    c.fillText(String(last.close.toFixed(2)), w - padR - 44, Math.max(10, y - 4));
  }

  if (volH > 0) {
    const bandTop = priceH + 6;
    const bandH = Math.max(8, h - bandTop - 3);
    const vols = pts.map(p => Number(p.volume) || 0);
    const sorted = vols.slice().sort((a, b) => a - b);
    const maxVol = sorted.length ? sorted[sorted.length - 1] : 0;
    const p95 = sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))] : 0;
    const norm = Math.max(p95, maxVol * 0.25) || 1;
    const slotW = (w - padL - padR) / Math.max(nSlots, 1);
    const bw = Math.max(1, slotW * 0.6);
    c.strokeStyle = P.line; c.lineWidth = 1; c.globalAlpha = .9;
    c.beginPath(); c.moveTo(padL, bandTop - 3); c.lineTo(w - padR, bandTop - 3); c.stroke();
    c.globalAlpha = 1;
    pts.forEach((p, k) => {
      const v = vols[k];
      if (!(v > 0)) return;
      const prevClose = k > 0 ? Number(pts[k - 1].close) : pre;
      const barUp = !Number.isFinite(prevClose) ? true : (Number(p.close) >= prevClose);
      c.fillStyle = barUp ? P.up : P.down;
      c.globalAlpha = 0.85;
      const hgt = Math.max(1, bandH * (v / norm));
      const x = X(p.i != null ? p.i : k);
      c.fillRect(x - bw / 2, bandTop + bandH - hgt, bw, hgt);
      c.globalAlpha = 1;
    });
    if (w >= 900) {
      c.fillStyle = P.dim; c.font = '9px ' + P.mono; c.textAlign = 'right';
      c.fillText(fmtVol(maxVol) + (d.vol_unit ? String(d.vol_unit) : ''), w - padR, bandTop + 9);
      c.textAlign = 'left';
    }
  }
}

function fmtVol(v) {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return '0';
  if (n >= 1e8) return (n / 1e8).toFixed(2) + '亿';
  if (n >= 1e4) return (n / 1e4).toFixed(1) + '万';
  return String(Math.round(n));
}

// ---------------------------------------------------------------- 筹码峰

export function drawChips(canvas, vp, d) {
  const { c, w, h } = setup(canvas);
  const P = palette();
  const buckets = vp.buckets || [];
  if (!buckets.length) {
    c.fillStyle = P.dim; c.font = '12px sans-serif';
    c.fillText('无筹码数据', 12, 22);
    return;
  }
  const pre = vp.pre_close || (d && d.pre_close);
  const prices = buckets.map(b => Number(b.p));
  const lo = Math.min(...prices), hi = Math.max(...prices);
  const maxV = Math.max(...buckets.map(b => Number(b.v)), 1);
  const padL = 8, padR = 52, padT = 10, padB = 16;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  const Y = (p) => padT + plotH * (1 - (p - lo) / ((hi - lo) || 1));

  for (const b of buckets) {
    const p = Number(b.p), v = Number(b.v);
    const len = Math.max(1, plotW * (v / maxV));
    const y = Y(p);
    const up = Number.isFinite(pre) ? p >= pre : true;
    c.fillStyle = up ? P.up : P.down;
    c.globalAlpha = .55;
    c.fillRect(padL, y - 1, len, 2);
    c.globalAlpha = 1;
  }
  if (Number.isFinite(pre)) {
    const y = Y(pre);
    c.strokeStyle = P.dim; c.globalAlpha = .5; c.setLineDash([4, 4]);
    c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke();
    c.setLineDash([]); c.globalAlpha = 1;
    c.fillStyle = P.dim; c.font = '10px ' + P.mono;
    c.fillText('昨收', w - padR + 4, y + 3);
  }
  c.fillStyle = P.dim; c.font = '10px sans-serif';
  c.fillText(hi.toFixed(2), padL, padT + 8);
  c.fillText(lo.toFixed(2), padL, h - 5);
}
