// 四象图共享纯数学几何工具层（Layer B，零 DOM 副作用、零裸色，Browser + Node 通用）

export function emaSmooth(pts, alpha = 0.3) {
  if (!Array.isArray(pts) || pts.length < 2) return Array.isArray(pts) ? pts.slice() : [];
  const a = Math.max(0.01, Math.min(1, Number(alpha) || 0.3));
  const out = [{ x: pts[0].x, y: pts[0].y }];
  for (let i = 1; i < pts.length; i += 1) {
    out.push({ x: a * pts[i].x + (1 - a) * out[i - 1].x, y: a * pts[i].y + (1 - a) * out[i - 1].y });
  }
  return out;
}

export function catmullRomD(pts) {
  if (!Array.isArray(pts) || pts.length < 2) return '';
  const f = (n) => n.toFixed(1);
  if (pts.length === 2) return `M${f(pts[0].x)} ${f(pts[0].y)} L${f(pts[1].x)} ${f(pts[1].y)}`;
  let d = `M${f(pts[0].x)} ${f(pts[0].y)}`;
  for (let i = 0; i < pts.length - 1; i += 1) {
    const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(pts.length - 1, i + 2)];
    d += ` C${f(p1.x + (p2.x - p0.x) / 6)} ${f(p1.y + (p2.y - p0.y) / 6)},${f(p2.x - (p3.x - p1.x) / 6)} ${f(p2.y - (p3.y - p1.y) / 6)},${f(p2.x)} ${f(p2.y)}`;
  }
  return d;
}

export function taperedRibbonPath(pts, w0, w1, samples = 40, opts = {}) {
  if (!Array.isArray(pts) || pts.length < 2) return '';
  const segs = [];
  let totalL = 0;
  for (let i = 1; i < pts.length; i += 1) {
    const len = Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
    segs.push({ a: pts[i - 1], b: pts[i], len, s0: totalL });
    totalL += len;
  }
  if (!(totalL > 0)) return '';
  const at = (s) => {
    const g = segs.find((seg) => s <= seg.s0 + seg.len) || segs[segs.length - 1];
    const f = g.len > 0 ? Math.min(1, Math.max(0, (s - g.s0) / g.len)) : 0;
    return { x: g.a.x + (g.b.x - g.a.x) * f, y: g.a.y + (g.b.y - g.a.y) * f };
  };
  const N = Math.max(8, Number(samples) || 40);
  const P = Array.from({ length: N + 1 }, (_, k) => Object.assign(at((totalL * k) / N), { t: k / N }));
  const lf = [], rt = [];
  for (let k = 0; k <= N; k += 1) {
    const a = P[Math.max(0, k - 1)], b = P[Math.min(N, k + 1)];
    const d = Math.hypot(b.x - a.x, b.y - a.y) || 1;
    const dx = (b.x - a.x) / d, dy = (b.y - a.y) / d, h = (w0 + (w1 - w0) * P[k].t) / 2;
    lf.push({ x: P[k].x - dy * h, y: P[k].y + dx * h });
    rt.push({ x: P[k].x + dy * h, y: P[k].y - dx * h });
  }
  const revRt = rt.slice().reverse();
  if (opts?.smooth) return `${catmullRomD(lf)} ${catmullRomD(revRt).replace(/^M/, 'L')} Z`;
  return lf.concat(revRt).map((q, i) => `${i ? 'L' : 'M'}${q.x.toFixed(1)} ${q.y.toFixed(1)}`).join(' ') + ' Z';
}

export function clampToPlot(cx, cy, r, plot) {
  const ml = Number(plot.ml) || 0, mt = Number(plot.mt) || 0;
  const pw = Number(plot.plotW) || 0, ph = Number(plot.plotH) || 0, rr = Math.max(0, Number(r) || 0);
  const rawX = Number(cx) || 0, rawY = Number(cy) || 0;
  const x = Math.min(ml + pw - rr, Math.max(ml + rr, rawX));
  const y = Math.min(mt + ph - rr, Math.max(mt + rr, rawY));
  return { cx: x, cy: y, clipped: x !== rawX || y !== rawY };
}

export function estimateLabelWidth(text, cjkPx = 10.5, asciiPx = 6.1) {
  const s = String(text == null ? '' : text);
  let w = 0;
  for (let i = 0; i < s.length; i += 1) w += s.charCodeAt(i) > 0x2e80 ? cjkPx : asciiPx;
  return w;
}

export function placePinnedLabels(labelItems, allBubbles, plot, opts = {}) {
  if (!Array.isArray(labelItems) || !labelItems.length) return [];
  const ml = Number(plot.ml) || 0, mt = Number(plot.mt) || 0;
  const plotW = Number(plot.plotW) || 0, plotH = Number(plot.plotH) || 0;
  const lh = Number(opts.lineHeight) || 10.5, cjkPx = Number(opts.cjkPx) || 10.5, asciiPx = Number(opts.asciiPx) || 6.1;

  const boxes = (allBubbles || []).map((b) => ({ x: b.cx - b.r - 1.5, y: b.cy - b.r - 1.5, w: 2 * (b.r + 1.5), h: 2 * (b.r + 1.5) }));
  const inPlot = (r) => r.x >= ml - 1 && r.y >= mt - 1 && r.x + r.w <= ml + plotW + 1 && r.y + r.h <= mt + plotH + 1;
  const hit = (a, b) => !(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y);
  const fits = (r) => inPlot(r) && !boxes.some((b) => hit(r, b));
  const dirs = [[1, 0], [-1, 0], [0, -1], [0, 1], [1, -1], [-1, -1], [1, 1], [-1, 1]];
  const sorted = labelItems.slice().sort((a, b) => (Number(b.weight) || 0) - (Number(a.weight) || 0));
  const placed = [];

  for (const it of sorted) {
    const lw = estimateLabelWidth(it.text, cjkPx, asciiPx);
    let chosen = null;

    for (let ring = 1; ring <= 4 && !chosen; ring += 1) {
      for (const [dx, dy] of dirs) {
        const step = (dx !== 0 && dy !== 0 ? it.r * 0.72 + 4 : it.r + 6) * ring;
        const gx = it.cx + step * dx, gy = it.cy + step * dy;
        const x = dx > 0 ? gx : (dx < 0 ? gx - lw : gx - lw / 2);
        const y = dy > 0 ? gy : (dy < 0 ? gy - lh : gy - lh / 2);
        const rect = { x, y, w: lw, h: lh };
        if (fits(rect)) { chosen = rect; break; }
      }
    }

    if (!chosen) {
      const cands = [
        [ml + plotW - lw - 2, it.cy - lh / 2], [ml + plotW - lw - 2, it.cy + it.r + 8], [ml + plotW - lw - 2, it.cy - it.r - 8 - lh],
        [ml + 2, it.cy - lh / 2], [ml + 2, it.cy + it.r + 8], [ml + 2, it.cy - it.r - 8 - lh],
        [it.cx - lw / 2, mt + 2], [it.cx - lw / 2, mt + plotH - lh - 2],
      ];
      for (const [cx, cy] of cands) {
        const cb = { x: cx, y: cy, w: lw, h: lh };
        if (fits(cb)) { chosen = cb; break; }
      }
      if (!chosen) chosen = { x: ml + plotW - lw - 2, y: Math.min(mt + plotH - lh - 2, Math.max(mt + 2, it.cy - lh / 2)), w: lw, h: lh };
    }

    boxes.push({ ...chosen });
    const nx = Math.max(chosen.x, Math.min(it.cx, chosen.x + chosen.w));
    const ny = Math.max(chosen.y, Math.min(it.cy, chosen.y + chosen.h));
    const dx = nx - it.cx, dy = ny - it.cy;
    let lead = null;
    if (Math.hypot(dx, dy) > it.r + 8) {
      const ang = Math.atan2(dy, dx) || 0;
      lead = { x1: it.cx + Math.cos(ang) * (it.r + 2), y1: it.cy + Math.sin(ang) * (it.r + 2), x2: nx, y2: ny };
    }
    placed.push({ item: it, rect: chosen, lead });
  }
  return placed;
}
