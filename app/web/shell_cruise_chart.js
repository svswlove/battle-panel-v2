// 星河交割单·静态分时走势图绘制器（0 RAF / 零裸色 / 零模糊阴影 / 纯语义 token）

const MARKER_META = {
  boom: { p: 9, tag: '爆仓', key: 'danger' },
  wipeout: { p: 9, tag: '爆仓', key: 'danger' },
  blackhole_boom: { p: 9, tag: '爆仓', key: 'danger' },
  leverage_wipeout: { p: 9, tag: '爆仓', key: 'danger' },
  storm_drain: { p: 9, tag: '退潮', key: 'danger' },
  self_destruct: { p: 9, tag: '自毁', key: 'danger' },
  a_kill: { p: 8, tag: 'A杀', key: 'down' },
  ditian: { p: 7, tag: '地天', key: 'up' },
  bull: { p: 6, tag: '打板', key: 'up' },
  limitup: { p: 6, tag: '打板', key: 'up' },
  b1_win: { p: 6, tag: 'B1大肉', key: 'up' },
  b3_win: { p: 5, tag: 'B3盲盒', key: 'accent' },
  escape: { p: 5, tag: '逃顶', key: 'cyan' },
  dna: { p: 4, tag: '基因', key: 'warn' },
  leverage: { p: 4, tag: '杠杆', key: 'warn' },
  lev: { p: 4, tag: '杠杆', key: 'warn' },
  st: { p: 3, tag: 'ST', key: 'warn' },
  limitdown: { p: 2, tag: '跌停', key: 'down' },
  start: { p: 1, tag: 'B', key: 'cyan' },
  b: { p: 1, tag: 'B', key: 'cyan' },
};

function tok(cs, name, fallback) { return (cs ? String(cs.getPropertyValue(name) || '').trim() : '') || fallback || 'currentColor'; }

export function readChartPalette() {
  if (typeof document === 'undefined' || typeof getComputedStyle !== 'function') {
    return { bg: 'Canvas', card: 'Canvas', card2: 'Canvas', fg: 'CanvasText', fgStrong: 'CanvasText', dim: 'GrayText', line: 'GrayText', accent: 'Highlight', up: 'CanvasText', down: 'CanvasText', warn: 'CanvasText', danger: 'CanvasText', cyan: 'Highlight' };
  }
  const cs = getComputedStyle(document.documentElement);
  const fg = tok(cs, '--fg', 'currentColor'), acc = tok(cs, '--accent', fg);
  return {
    bg: tok(cs, '--bg', fg), card: tok(cs, '--card', fg), card2: tok(cs, '--card2', tok(cs, '--card', fg)),
    fg, fgStrong: tok(cs, '--fg-strong', fg), dim: tok(cs, '--dim', fg), line: tok(cs, '--line', fg),
    accent: acc, up: tok(cs, '--up', acc), down: tok(cs, '--down', acc),
    warn: tok(cs, '--warn', acc), danger: tok(cs, '--danger', tok(cs, '--up', acc)), cyan: tok(cs, '--cyan-300', acc),
  };
}

function normalizePoints(report) {
  const raw = Array.isArray(report && report.points) ? report.points : [];
  const pts = raw
    .filter((p) => p && Number.isFinite(Number(p.t)) && Number.isFinite(Number(p.s)))
    .map((p) => ({
      t: Math.max(0, Number(p.t)),
      s: Math.max(0, Number(p.s)),
      f: Number.isFinite(Number(p.f)) ? Math.max(0, Math.min(100, Number(p.f))) : 100,
    }));
  if (pts.length >= 2) return pts;
  const dur = Math.max(1, Number(report && report.durationSec) || 1);
  const sc = Math.max(0, Number(report && report.score) || 0);
  if (pts.length === 1) return [{ t: 0, s: 0, f: 100 }, { t: Math.max(dur, pts[0].t + 0.5), s: pts[0].s, f: pts[0].f }];
  return [{ t: 0, s: 0, f: 100 }, { t: dur, s: sc, f: 0 }];
}

function drawLabel(ctx, text, x, y, align, font, fill, alpha) {
  if (typeof ctx.fillText !== 'function') return;
  ctx.globalAlpha = alpha;
  ctx.fillStyle = fill;
  if (font) ctx.font = font;
  if (align) ctx.textAlign = align;
  ctx.fillText(text, x, y);
}

function roundBox(ctx, x, y, w, h, r) {
  const rad = Math.max(0, Math.min(r, w * 0.5, h * 0.5));
  ctx.beginPath();
  ctx.moveTo(x + rad, y); ctx.lineTo(x + w - rad, y);
  ctx.lineTo(x + w, y + rad); ctx.lineTo(x + w, y + h - rad);
  ctx.lineTo(x + w - rad, y + h); ctx.lineTo(x + rad, y + h);
  ctx.lineTo(x, y + h - rad); ctx.lineTo(x, y + rad);
  ctx.closePath();
}

export function renderEquityChart(canvas, report, palette) {
  if (!canvas || typeof canvas.getContext !== 'function') return;
  const ctx = canvas.getContext('2d', { alpha: true });
  if (!ctx) return;
  const pal = palette || readChartPalette();
  const rect = typeof canvas.getBoundingClientRect === 'function' ? canvas.getBoundingClientRect() : null;
  const w = Math.max(300, Math.min(440, Math.round((rect && rect.width) || 400)));
  const h = 176;
  const dpr = Math.min((typeof window !== 'undefined' && window.devicePixelRatio) || 1, 2);
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const pts = normalizePoints(report);
  const padL = 40, padR = 16, padT = 22, padB = 22;
  const pw = Math.max(80, w - padL - padR), ph = Math.max(60, h - padT - padB);
  const maxT = Math.max(1, pts[pts.length - 1].t, Number(report && report.durationSec) || 0);
  let maxS = Math.max(10, Number(report && report.peakScore) || 0);
  let sumS = 0;
  for (let i = 0; i < pts.length; i += 1) {
    if (pts[i].s > maxS) maxS = pts[i].s;
    sumS += pts[i].s;
  }
  const avgS = sumS / pts.length;
  const yTop = Math.ceil(maxS * 1.12);
  const xOf = (t) => padL + (Math.max(0, Math.min(maxT, t)) / maxT) * pw;
  const yOf = (s) => padT + ph - (Math.max(0, Math.min(yTop, s)) / yTop) * ph;

  // 1. 画布底板与 4 条水平虚线网格
  roundBox(ctx, padL, padT, pw, ph, 6);
  ctx.globalAlpha = 0.55; ctx.fillStyle = pal.card2; ctx.fill();
  ctx.save();
  if (typeof ctx.setLineDash === 'function') ctx.setLineDash([3, 4]);
  ctx.strokeStyle = pal.line; ctx.lineWidth = 1;
  for (let g = 0; g < 4; g += 1) {
    const gy = padT + (ph * g) / 3;
    const val = Math.round(yTop * (1 - g / 3));
    ctx.globalAlpha = g === 3 ? 0.8 : 0.55;
    ctx.beginPath(); ctx.moveTo(padL, gy); ctx.lineTo(padL + pw, gy); ctx.stroke();
    drawLabel(ctx, String(val), padL - 6, gy + 3.5, 'right', '600 10px monospace', pal.dim, 0.88);
  }
  ctx.restore();

  // 2. 最大回撤阴影带（peakAt -> troughAt）
  const dd = Number(report && report.maxDrawdown) || 0;
  const rawDdPct = Math.max(0, Number(report && report.maxDrawdownPct) || 0);
  const ddPctInt = rawDdPct > 0 && rawDdPct < 1 ? Math.round(rawDdPct * 100) : Math.round(rawDdPct);
  const pkT = Number(report && report.peakAt), trT = Number(report && report.troughAt);
  if (dd > 0 && Number.isFinite(pkT) && Number.isFinite(trT) && trT > pkT) {
    const x1 = xOf(pkT), x2 = xOf(trT);
    ctx.globalAlpha = 0.12; ctx.fillStyle = pal.down;
    ctx.fillRect(x1, padT, Math.max(2, x2 - x1), ph);
    drawLabel(ctx, '↓-' + ddPctInt + '%', (x1 + x2) * 0.5, padT + 12, 'center', '700 9.5px monospace', pal.down, 0.92);
  }

  // 3. 全程均分黄虚线（呼应 A 股分时均价线）
  const avgY = yOf(avgS);
  ctx.save();
  if (typeof ctx.setLineDash === 'function') ctx.setLineDash([4, 4]);
  ctx.globalAlpha = 0.65; ctx.strokeStyle = pal.warn; ctx.lineWidth = 1.1;
  ctx.beginPath(); ctx.moveTo(padL, avgY); ctx.lineTo(padL + pw, avgY); ctx.stroke();
  ctx.restore();
  drawLabel(ctx, '均', padL + pw - 2, avgY - 3, 'right', '700 9px sans-serif', pal.warn, 0.88);

  // 4. 底部 22% 能量条（Fuel）青色虚线副轨
  const fuelH = ph * 0.22;
  ctx.save();
  if (typeof ctx.setLineDash === 'function') ctx.setLineDash([3, 3]);
  ctx.globalAlpha = 0.5; ctx.strokeStyle = pal.cyan; ctx.lineWidth = 1.15;
  ctx.beginPath();
  for (let i = 0; i < pts.length; i += 1) {
    const fx = xOf(pts[i].t), fy = padT + ph - (pts[i].f / 100) * fuelH;
    if (i === 0) ctx.moveTo(fx, fy); else ctx.lineTo(fx, fy);
  }
  ctx.stroke();
  ctx.restore();

  // 5. 红涨绿跌分段净值线 + 纵向渐变填充
  const baseY = padT + ph;
  ctx.lineJoin = 'round'; ctx.lineCap = 'round';
  for (let i = 1; i < pts.length; i += 1) {
    const a = pts[i - 1], b = pts[i];
    const x1 = xOf(a.t), y1 = yOf(a.s), x2 = xOf(b.t), y2 = yOf(b.s);
    const col = b.s >= a.s ? pal.up : pal.down;
    const grad = ctx.createLinearGradient(0, Math.min(y1, y2), 0, baseY);
    grad.addColorStop(0, col);
    grad.addColorStop(1, 'transparent');
    ctx.globalAlpha = b.s >= a.s ? 0.2 : 0.16;
    ctx.fillStyle = grad;
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.lineTo(x2, baseY); ctx.lineTo(x1, baseY); ctx.closePath(); ctx.fill();

    ctx.globalAlpha = 0.96; ctx.strokeStyle = col; ctx.lineWidth = 2.0;
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
  }

  // 6. 关键事件标注（按优先级贪心防重叠）
  const rawMarkers = Array.isArray(report && report.markers) ? report.markers : [];
  const ranked = rawMarkers
    .filter((m) => m && Number.isFinite(Number(m.t)))
    .map((m) => {
      const meta = MARKER_META[String(m.kind || '').toLowerCase()] || { p: 2, tag: String(m.label || '•').slice(0, 4), key: 'accent' };
      return {
        t: Number(m.t),
        s: Number.isFinite(Number(m.s)) ? Number(m.s) : 0,
        tag: String(m.label || meta.tag).slice(0, 5),
        col: pal[meta.key] || pal.accent,
        p: meta.p,
      };
    })
    .sort((a, b) => b.p - a.p);

  const placedTop = [], placedBot = [];
  let labeledCount = 0;
  for (let i = 0; i < ranked.length; i += 1) {
    const mk = ranked[i];
    const mx = xOf(mk.t), my = yOf(mk.s);
    ctx.globalAlpha = 0.98; ctx.fillStyle = mk.col;
    ctx.beginPath(); ctx.arc(mx, my, 3.2, 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = 0.95; ctx.strokeStyle = pal.card; ctx.lineWidth = 1.2;
    ctx.beginPath(); ctx.arc(mx, my, 3.2, 0, Math.PI * 2); ctx.stroke();

    if (labeledCount >= 8) continue;
    const hitTop = placedTop.some((px) => Math.abs(px - mx) < 34);
    const hitBot = placedBot.some((px) => Math.abs(px - mx) < 34);
    let ly = null;
    if (!hitTop && my > padT + 14) { ly = my - 8; placedTop.push(mx); }
    else if (!hitBot && my < baseY - 14) { ly = my + 14; placedBot.push(mx); }
    if (ly != null) {
      labeledCount += 1;
      const lx = Math.max(padL + 14, Math.min(padL + pw - 14, mx));
      drawLabel(ctx, mk.tag, lx, ly, 'center', '700 9.5px sans-serif', mk.col, 0.96);
    }
  }

  // 7. X 轴时间刻度
  drawLabel(ctx, '0s', padL, h - 6, 'left', '600 10px monospace', pal.dim, 0.85);
  drawLabel(ctx, Math.round(maxT * 0.5) + 's', padL + pw * 0.5, h - 6, 'center', '600 10px monospace', pal.dim, 0.85);
  drawLabel(ctx, Math.round(maxT) + 's', padL + pw, h - 6, 'right', '600 10px monospace', pal.dim, 0.85);
  ctx.globalAlpha = 1;
}
