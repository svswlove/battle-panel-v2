/**
 * 四象图共享纯数学几何工具层（Layer B，零 DOM 副作用、零裸色，Browser + Node 通用）
 *
 * 抽取自板块四象图与实时四象图共用的轨迹平滑、变宽尾迹带、边界裁边与 8 向 4 环防撞避让算法。
 */

/** 指数移动平滑（削高频采样毛刺，保留趋势走向）。 */
export function emaSmooth(pts, alpha = 0.3) {
  if (!Array.isArray(pts) || pts.length < 2) return Array.isArray(pts) ? pts.slice() : [];
  const a = Math.max(0.01, Math.min(1, Number(alpha) || 0.3));
  const out = [{ x: pts[0].x, y: pts[0].y }];
  for (let i = 1; i < pts.length; i += 1) {
    out.push({
      x: a * pts[i].x + (1 - a) * out[i - 1].x,
      y: a * pts[i].y + (1 - a) * out[i - 1].y,
    });
  }
  return out;
}

/** Catmull-Rom 样条路径（折点 -> 平滑 SVG path d）。 */
export function catmullRomD(pts) {
  if (!Array.isArray(pts) || pts.length < 2) return '';
  if (pts.length === 2) {
    return 'M' + pts[0].x.toFixed(1) + ' ' + pts[0].y.toFixed(1)
      + ' L' + pts[1].x.toFixed(1) + ' ' + pts[1].y.toFixed(1);
  }
  let d = 'M' + pts[0].x.toFixed(1) + ' ' + pts[0].y.toFixed(1);
  for (let i = 0; i < pts.length - 1; i += 1) {
    const p0 = pts[Math.max(0, i - 1)];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[Math.min(pts.length - 1, i + 2)];
    const c1x = p1.x + (p2.x - p0.x) / 6;
    const c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6;
    const c2y = p2.y - (p3.y - p1.y) / 6;
    d += ' C' + c1x.toFixed(1) + ' ' + c1y.toFixed(1)
      + ',' + c2x.toFixed(1) + ' ' + c2y.toFixed(1)
      + ',' + p2.x.toFixed(1) + ' ' + p2.y.toFixed(1);
  }
  return d;
}

/**
 * 变宽尾迹带（线径由旧到新从 w0 渐宽至 w1，返回闭合 SVG path d）。
 *
 * @param {Array<{x:number,y:number}>} pts 轨迹点序列
 * @param {number} w0 尾端宽度
 * @param {number} w1 头端宽度
 * @param {number} [samples=40] 弧长均匀采样段数
 * @param {{ smooth?: boolean }} [opts] smooth=true 使用 Catmull-Rom 轮廓，false 使用折线闭合
 */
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
    let g = segs[segs.length - 1];
    for (let i = 0; i < segs.length; i += 1) {
      if (s <= segs[i].s0 + segs[i].len) { g = segs[i]; break; }
    }
    const f = g.len > 0 ? Math.min(1, Math.max(0, (s - g.s0) / g.len)) : 0;
    return { x: g.a.x + (g.b.x - g.a.x) * f, y: g.a.y + (g.b.y - g.a.y) * f };
  };
  const N = Math.max(8, Number(samples) || 40);
  const P = [];
  for (let k = 0; k <= N; k += 1) {
    const q = at((totalL * k) / N);
    q.t = k / N;
    P.push(q);
  }
  const lf = [];
  const rt = [];
  for (let k = 0; k <= N; k += 1) {
    const a = P[Math.max(0, k - 1)];
    const b = P[Math.min(N, k + 1)];
    let dx = b.x - a.x;
    let dy = b.y - a.y;
    const d = Math.hypot(dx, dy) || 1;
    dx /= d;
    dy /= d;
    const h = (w0 + (w1 - w0) * P[k].t) / 2;
    lf.push({ x: P[k].x - dy * h, y: P[k].y + dx * h });
    rt.push({ x: P[k].x + dy * h, y: P[k].y - dx * h });
  }
  const revRt = rt.slice().reverse();
  if (opts && opts.smooth) {
    return catmullRomD(lf) + ' ' + catmullRomD(revRt).replace(/^M/, 'L') + ' Z';
  }
  const poly = lf.concat(revRt);
  return poly.map((q, i) => (i ? 'L' : 'M') + q.x.toFixed(1) + ' ' + q.y.toFixed(1)).join(' ') + ' Z';
}

/** 将气泡圆心裁边至绘图区内 [ml+r, ml+plotW-r] x [mt+r, mt+plotH-r]。 */
export function clampToPlot(cx, cy, r, plot) {
  const ml = Number(plot.ml) || 0;
  const mt = Number(plot.mt) || 0;
  const pw = Number(plot.plotW) || 0;
  const ph = Number(plot.plotH) || 0;
  const rr = Math.max(0, Number(r) || 0);
  let x = Number(cx) || 0;
  let y = Number(cy) || 0;
  let clipped = false;
  if (x < ml + rr) { x = ml + rr; clipped = true; }
  if (x > ml + pw - rr) { x = ml + pw - rr; clipped = true; }
  if (y < mt + rr) { y = mt + rr; clipped = true; }
  if (y > mt + ph - rr) { y = mt + ph - rr; clipped = true; }
  return { cx: x, cy: y, clipped };
}

/** 估算中英文标签像素宽度。 */
export function estimateLabelWidth(text, cjkPx = 10.5, asciiPx = 6.1) {
  const s = String(text == null ? '' : text);
  let w = 0;
  for (let i = 0; i < s.length; i += 1) {
    w += s.charCodeAt(i) > 0x2e80 ? cjkPx : asciiPx;
  }
  return w;
}

/**
 * 8 向 4 环贪心防撞避让标签布局器（支持优先按权重降序放置 + 引导线端点计算）。
 *
 * @param {Array<{cx:number,cy:number,r:number,text:string,weight?:number,meta?:any}>} labelItems 待放置标签
 * @param {Array<{cx:number,cy:number,r:number}>} allBubbles 全量气泡碰撞障碍
 * @param {{ ml:number, mt:number, plotW:number, plotH:number }} plot 绘图区边界
 * @param {{ lineHeight?:number, cjkPx?:number, asciiPx?:number }} [opts]
 * @returns {Array<{ item:object, rect:{x:number,y:number,w:number,h:number}, lead:{x1:number,y1:number,x2:number,y2:number}|null }>}
 */
export function placePinnedLabels(labelItems, allBubbles, plot, opts = {}) {
  if (!Array.isArray(labelItems) || !labelItems.length) return [];
  const ml = Number(plot.ml) || 0;
  const mt = Number(plot.mt) || 0;
  const plotW = Number(plot.plotW) || 0;
  const plotH = Number(plot.plotH) || 0;
  const lh = Number(opts.lineHeight) || 10.5;
  const cjkPx = Number(opts.cjkPx) || 10.5;
  const asciiPx = Number(opts.asciiPx) || 6.1;

  const boxes = (allBubbles || []).map((b) => ({
    x: b.cx - b.r - 1.5,
    y: b.cy - b.r - 1.5,
    w: 2 * (b.r + 1.5),
    h: 2 * (b.r + 1.5),
  }));
  const inPlot = (rect) => (
    rect.x >= ml - 1
    && rect.y >= mt - 1
    && rect.x + rect.w <= ml + plotW + 1
    && rect.y + rect.h <= mt + plotH + 1
  );
  const hit = (a, b) => !(
    a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y
  );
  const dirs = [[1, 0], [-1, 0], [0, -1], [0, 1], [1, -1], [-1, -1], [1, 1], [-1, 1]];
  const sorted = labelItems.slice().sort((a, b) => (Number(b.weight) || 0) - (Number(a.weight) || 0));
  const placed = [];

  for (let i = 0; i < sorted.length; i += 1) {
    const it = sorted[i];
    const lw = estimateLabelWidth(it.text, cjkPx, asciiPx);
    let chosen = null;

    for (let ring = 1; ring <= 4 && !chosen; ring += 1) {
      for (let d = 0; d < dirs.length && !chosen; d += 1) {
        const dx = dirs[d][0];
        const dy = dirs[d][1];
        const gx = (dx !== 0 && dy !== 0)
          ? it.cx + (it.r * 0.72 + 4) * ring * dx
          : it.cx + (it.r + 6) * ring * dx;
        const gy = (dx !== 0 && dy !== 0)
          ? it.cy + (it.r * 0.72 + 4) * ring * dy
          : it.cy + (it.r + 6) * ring * dy;
        let rect;
        if (dx > 0 && dy === 0) rect = { x: gx, y: gy - lh / 2 };
        else if (dx < 0 && dy === 0) rect = { x: gx - lw, y: gy - lh / 2 };
        else if (dy < 0 && dx === 0) rect = { x: gx - lw / 2, y: gy - lh };
        else if (dy > 0 && dx === 0) rect = { x: gx - lw / 2, y: gy };
        else if (dx > 0 && dy < 0) rect = { x: gx, y: gy - lh };
        else if (dx < 0 && dy < 0) rect = { x: gx - lw, y: gy - lh };
        else if (dx > 0 && dy > 0) rect = { x: gx, y: gy };
        else rect = { x: gx - lw, y: gy };
        rect.w = lw;
        rect.h = lh;
        if (!inPlot(rect)) continue;
        let clash = false;
        for (let b = 0; b < boxes.length; b += 1) {
          if (hit(rect, boxes[b])) { clash = true; break; }
        }
        if (!clash) chosen = rect;
      }
    }

    if (!chosen) {
      const cands = [
        [ml + plotW - lw - 2, it.cy - lh / 2],
        [ml + plotW - lw - 2, it.cy + it.r + 8],
        [ml + plotW - lw - 2, it.cy - it.r - 8 - lh],
        [ml + 2, it.cy - lh / 2],
        [ml + 2, it.cy + it.r + 8],
        [ml + 2, it.cy - it.r - 8 - lh],
        [it.cx - lw / 2, mt + 2],
        [it.cx - lw / 2, mt + plotH - lh - 2],
      ];
      for (let q = 0; q < cands.length && !chosen; q += 1) {
        const cb = { x: cands[q][0], y: cands[q][1], w: lw, h: lh };
        if (!inPlot(cb)) continue;
        let clash2 = false;
        for (let b2 = 0; b2 < boxes.length; b2 += 1) {
          if (hit(cb, boxes[b2])) { clash2 = true; break; }
        }
        if (!clash2) chosen = cb;
      }
      if (!chosen) {
        chosen = {
          x: ml + plotW - lw - 2,
          y: Math.min(mt + plotH - lh - 2, Math.max(mt + 2, it.cy - lh / 2)),
          w: lw,
          h: lh,
        };
      }
    }

    boxes.push({ x: chosen.x, y: chosen.y, w: chosen.w, h: chosen.h });
    const nx = Math.max(chosen.x, Math.min(it.cx, chosen.x + chosen.w));
    const ny = Math.max(chosen.y, Math.min(it.cy, chosen.y + chosen.h));
    const dx = nx - it.cx;
    const dy = ny - it.cy;
    const dist = Math.hypot(dx, dy);
    let lead = null;
    if (dist > it.r + 8) {
      const ang = Math.atan2(dy, dx) || 0;
      lead = {
        x1: it.cx + Math.cos(ang) * (it.r + 2),
        y1: it.cy + Math.sin(ang) * (it.r + 2),
        x2: nx,
        y2: ny,
      };
    }
    placed.push({ item: it, rect: chosen, lead });
  }
  return placed;
}
