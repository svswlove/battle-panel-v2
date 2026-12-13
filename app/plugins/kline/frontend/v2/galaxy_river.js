/**
 * K线 v2 宇宙主题扩展：双均线动态星河云带 + 星空画布底板 + 24fps 自适应节拍器。
 * 纯 ESM，零裸色值，零 shadowBlur，Node 可直接导入单测。
 */

import { withCanvasAlpha } from './theme.js?v=0.9.72';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const METEOR_CYCLE = 7.6;
const METEOR_DUR = 0.78;

function hash01(seed) {
  const v = Math.sin(seed * 127.1 + 311.7) * 43758.5453123;
  return v - Math.floor(v);
}

/** 计算当前相位下 K 线星空底板的斜掠流星运动学状态（头尾严格共线、28°~44°斜向划落、零状态分配）。 */
export function computeSkyMeteor(bm, phase, minRatio = 1) {
  if (!bm || !(bm.width > 0) || !(bm.height > 0)) return null;
  const ph = Number(phase) || 0;
  const cycleIdx = Math.floor(ph / METEOR_CYCLE);
  const localT = ((ph % METEOR_CYCLE) + METEOR_CYCLE) % METEOR_CYCLE;
  if (localT <= 0.005 || localT >= METEOR_DUR) return null;
  const prog = localT / METEOR_DUR;
  const dir = hash01(cycleIdx * 3.17 + 1.1) > 0.32 ? 1 : -1;
  const pitch = (28 + hash01(cycleIdx * 5.71 + 2.3) * 16) * (Math.PI / 180);
  const ux = dir * Math.cos(pitch);
  const uy = Math.sin(pitch);
  const sxNorm = dir > 0
    ? (0.12 + hash01(cycleIdx * 7.13 + 3.7) * 0.54)
    : (0.34 + hash01(cycleIdx * 7.13 + 3.7) * 0.54);
  const syNorm = 0.06 + hash01(cycleIdx * 11.3 + 5.1) * 0.30;
  const sx = bm.width * sxNorm;
  const sy = bm.height * syNorm;
  const scaleR = Math.max(0.5, Number(minRatio) || 1);
  const travel = clamp(
    Math.min(bm.width, bm.height) * (0.28 + hash01(cycleIdx * 13.7 + 7.9) * 0.16),
    90 * scaleR,
    260 * scaleR,
  );
  const ease = 1 - Math.pow(1 - prog, 1.45);
  const dist = travel * ease;
  const hx = sx + ux * dist;
  const hy = sy + uy * dist;
  const fade = prog < 0.16
    ? (prog / 0.16)
    : Math.pow(Math.max(0, 1 - (prog - 0.16) / 0.84), 1.35);
  const maxTail = travel * (0.34 + hash01(cycleIdx * 17.3 + 9.1) * 0.10);
  const tailLen = Math.min(dist, maxTail * Math.pow(Math.sin(prog * Math.PI), 0.65));
  const tx = hx - ux * tailLen;
  const ty = hy - uy * tailLen;
  const warm = hash01(cycleIdx * 19.1 + 4.3) > 0.62;
  return { sx, sy, hx, hy, tx, ty, ux, uy, dist, tailLen, fade, prog, warm };
}

/** 绘制锥形渐变真实感流星（头尾严格沿速度方向共线、零裸色、零 shadowBlur）。 */
function drawSkyMeteor(ctx, mt, pal, minRatio) {
  if (!mt || mt.tailLen <= 1.5 || mt.fade <= 0.02) return;
  const tintCol = mt.warm ? (pal.warn || pal.fg) : (pal.cyan || pal.accent || pal.fg);
  const baseA = (pal.isDark ? 0.90 : 0.68) * mt.fade;
  const nx = -mt.uy;
  const ny = mt.ux;
  const fillWedge = (halfW, alpha, cHead, cMid) => {
    let style = cHead;
    if (typeof ctx.createLinearGradient === 'function') {
      const g = ctx.createLinearGradient(mt.hx, mt.hy, mt.tx, mt.ty);
      g.addColorStop(0, cHead);
      g.addColorStop(0.38, cMid);
      g.addColorStop(1, 'transparent');
      style = g;
    }
    withCanvasAlpha(ctx, alpha, () => {
      ctx.fillStyle = style;
      ctx.beginPath();
      ctx.moveTo(mt.tx, mt.ty);
      ctx.lineTo(mt.hx + nx * halfW, mt.hy + ny * halfW);
      ctx.lineTo(mt.hx + mt.ux * (halfW * 1.35), mt.hy + mt.uy * (halfW * 1.35));
      ctx.lineTo(mt.hx - nx * halfW, mt.hy - ny * halfW);
      ctx.closePath();
      ctx.fill();
    });
  };
  const widthScale = 0.45 + 0.55 * mt.fade;
  fillWedge(2.1 * minRatio * widthScale, baseA * 0.34, tintCol, tintCol);
  fillWedge(0.85 * minRatio * widthScale, baseA * 0.94, pal.fg, tintCol);
  withCanvasAlpha(ctx, baseA * 0.24, () => {
    ctx.fillStyle = tintCol;
    ctx.beginPath();
    ctx.arc(mt.hx, mt.hy, Math.max(1.2, 2.5 * minRatio * mt.fade), 0, Math.PI * 2);
    ctx.fill();
  });
  withCanvasAlpha(ctx, baseA * 0.98, () => {
    ctx.fillStyle = pal.fg;
    ctx.beginPath();
    ctx.arc(mt.hx, mt.hy, Math.max(0.8, 1.15 * minRatio * widthScale), 0, Math.PI * 2);
    ctx.fill();
  });
  if (mt.fade > 0.52) {
    const arm = 3.2 * minRatio * mt.fade;
    const thick = Math.max(0.8, 0.85 * minRatio);
    withCanvasAlpha(ctx, baseA * 0.42, () => {
      ctx.fillStyle = pal.fg;
      ctx.fillRect(mt.hx - arm, mt.hy - thick * 0.5, arm * 2, thick);
      ctx.fillRect(mt.hx - thick * 0.5, mt.hy - arm, thick, arm * 2);
    });
  }
}

function resolveDoc(doc) {
  return doc || (typeof document !== 'undefined' ? document : null);
}

function prefersReducedMotion(doc) {
  const d = resolveDoc(doc);
  const win = (d && d.defaultView) || (typeof window !== 'undefined' ? window : null);
  try {
    return !!(win && typeof win.matchMedia === 'function' && win.matchMedia('(prefers-reduced-motion: reduce)').matches);
  } catch (e) {
    return false;
  }
}

/** 读取壳层注入的声明式 K 线主题能力（绝不按具体主题名分支）。 */
export function readKlineThemeCaps(doc) {
  const d = resolveDoc(doc);
  const root = d && d.documentElement;
  const attr = (name) => {
    if (!root || typeof root.getAttribute !== 'function') return '';
    try { return String(root.getAttribute(name) || '').trim().toLowerCase(); } catch (e) { return ''; }
  };
  const cloud = attr('data-kline-cloud');
  const cloudMotion = attr('data-kline-cloud-motion');
  const canvasBg = attr('data-kline-bg');
  const fxTier = attr('data-userfx') || 'mid';
  const reduced = prefersReducedMotion(d);
  const wantAnim = cloud === 'galaxy' || cloudMotion === 'stream' || canvasBg === 'starfield';
  const animate = wantAnim && !reduced && (fxTier === 'mid' || fxTier === 'vivid');
  return { cloud, cloudMotion, canvasBg, fxTier, animate };
}

/** 选取星河云带上下边界双均线：优先黄白默认趋势双线，否则回退前两条可见 MA 线。 */
export function pickRiverLines(S) {
  if (!S) return null;
  if (S.showYellow && S.showWhite && Array.isArray(S.yellow) && Array.isArray(S.white)) {
    return { a: S.yellow, b: S.white };
  }
  if (Array.isArray(S.maLines)) {
    const valid = S.maLines.filter((ml) => ml && Array.isArray(ml.values));
    if (valid.length >= 2) return { a: valid[0].values, b: valid[1].values };
  }
  return null;
}

/** 绘制 K 线主图星空闪烁底板（40 颗确定性静态星点 + 偶尔斜掠的真实感流星，零内存分配、零 shadowBlur）。 */
export function drawStarfieldBackdrop(ctx, bm, pal, hr, vr, phase) {
  if (!ctx || !bm || !(bm.width > 0) || !(bm.height > 0)) return;
  const cols = [pal.fg, pal.accent, pal.cyan, pal.warn];
  const ph = Number(phase) || 0;
  const minRatio = Math.min(hr, vr);
  ctx.save();
  for (let k = 0; k < 40; k += 1) {
    const s1 = Math.sin(k * 12.9898 + 0.7) * 43758.5453;
    const s2 = Math.sin(k * 78.233 + 2.1) * 24634.6345;
    const rx = s1 - Math.floor(s1);
    const ry = s2 - Math.floor(s2);
    const x = rx * bm.width;
    const y = ry * bm.height;
    const tw = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(ph * (1.2 + (k % 5) * 0.45) + k * 1.37));
    const r = (0.65 + ((k * 17) % 10) * 0.11) * minRatio;
    const col = cols[k % cols.length];
    const alpha = (pal.isDark ? 0.36 : 0.22) * tw;
    if (k < 8 && tw > 0.64) {
      const arm = r * 2.8;
      withCanvasAlpha(ctx, alpha * 0.48, () => {
        ctx.fillStyle = col;
        ctx.fillRect(x - arm, y - 0.5 * vr, arm * 2, Math.max(1, vr));
        ctx.fillRect(x - 0.5 * hr, y - arm, Math.max(1, hr), arm * 2);
      });
    }
    withCanvasAlpha(ctx, alpha, () => {
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(x, y, Math.max(0.7, r), 0, Math.PI * 2);
      ctx.fill();
    });
  }
  const mt = computeSkyMeteor(bm, ph, minRatio);
  if (mt) drawSkyMeteor(ctx, mt, pal, minRatio);
  ctx.restore();
}

/** 在星河内绘制微型星球（土星光环 / 弯月 / 双色气态星 / 冰蓝行星，零裸色、零 shadowBlur）。 */
function drawMiniPlanet(ctx, x, y, r, kind, pal, hr, vr) {
  const isDark = pal.isDark;
  if (kind === 0) {
    // 0: 土星光环星球
    withCanvasAlpha(ctx, isDark ? 0.68 : 0.56, () => {
      ctx.fillStyle = pal.warn || pal.accent;
      ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
    });
    withCanvasAlpha(ctx, isDark ? 0.78 : 0.62, () => {
      ctx.strokeStyle = pal.fg;
      ctx.lineWidth = Math.max(0.8, 0.95 * hr);
      ctx.beginPath();
      if (typeof ctx.ellipse === 'function') ctx.ellipse(x, y, r * 2.15, r * 0.58, -0.34, 0, Math.PI * 2);
      else ctx.arc(x, y, r * 1.65, 0, Math.PI * 2);
      ctx.stroke();
    });
  } else if (kind === 1) {
    // 1: 发光弯月星体
    withCanvasAlpha(ctx, isDark ? 0.78 : 0.64, () => {
      ctx.fillStyle = pal.warn || pal.fg;
      ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
    });
    withCanvasAlpha(ctx, isDark ? 0.88 : 0.72, () => {
      ctx.fillStyle = pal.bg;
      ctx.beginPath(); ctx.arc(x + r * 0.42, y - r * 0.16, r * 0.84, 0, Math.PI * 2); ctx.fill();
    });
  } else if (kind === 2) {
    // 2: 星云巨星 + 伴星
    withCanvasAlpha(ctx, isDark ? 0.62 : 0.50, () => {
      ctx.fillStyle = pal.purple || pal.accent;
      ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
    });
    withCanvasAlpha(ctx, isDark ? 0.52 : 0.40, () => {
      ctx.fillStyle = pal.cyan || pal.fg;
      ctx.fillRect(x - r * 0.72, y - r * 0.18, r * 1.44, Math.max(1, r * 0.28));
    });
    withCanvasAlpha(ctx, isDark ? 0.82 : 0.65, () => {
      ctx.fillStyle = pal.fg;
      ctx.beginPath(); ctx.arc(x + r * 1.7, y - r * 0.7, Math.max(0.9, r * 0.28), 0, Math.PI * 2); ctx.fill();
    });
  } else {
    // 3: 冰蓝行星 + 外轨微环
    withCanvasAlpha(ctx, isDark ? 0.68 : 0.54, () => {
      ctx.fillStyle = pal.cyan || pal.accent;
      ctx.beginPath(); ctx.arc(x, y, r * 0.9, 0, Math.PI * 2); ctx.fill();
    });
    withCanvasAlpha(ctx, isDark ? 0.34 : 0.26, () => {
      ctx.strokeStyle = pal.fg;
      ctx.lineWidth = Math.max(0.7, 0.8 * hr);
      ctx.beginPath(); ctx.arc(x, y, r * 1.55, 0, Math.PI * 2); ctx.stroke();
    });
    withCanvasAlpha(ctx, 0.90, () => {
      ctx.fillStyle = pal.fg;
      ctx.beginPath(); ctx.arc(x - r * 0.28, y - r * 0.28, Math.max(0.7, r * 0.26), 0, Math.PI * 2); ctx.fill();
    });
  }
}

/** 绘制双均线之间的流动星河云带：微型星球 + 点点星光 + 一闪而逝的星星。 */
export function drawMaGalaxyRiver(ctx, S, ts, pal, hr, vr, bm, i0, i1, phase) {
  const pair = pickRiverLines(S);
  const bars = S && S.bars;
  if (!pair || !Array.isArray(bars) || !bars.length) return;
  const { a, b } = pair;
  const spans = [];
  let cur = [];
  for (let i = i0; i <= i1 && i < bars.length; i += 1) {
    const va = a[i];
    const vb = b[i];
    if (va == null || vb == null || !Number.isFinite(va) || !Number.isFinite(vb)) {
      if (cur.length >= 2) spans.push(cur);
      cur = [];
      continue;
    }
    const x = ts.logicalToCoordinate(i);
    const ya = S.series.priceToCoordinate(va);
    const yb = S.series.priceToCoordinate(vb);
    if (x == null || ya == null || yb == null) {
      if (cur.length >= 2) spans.push(cur);
      cur = [];
      continue;
    }
    cur.push({ x: x * hr, ya: ya * vr, yb: yb * vr, bull: vb >= va });
  }
  if (cur.length >= 2) spans.push(cur);
  if (!spans.length) return;

  const caps = S.galaxyCaps || {};
  const isVivid = caps.fxTier === 'vivid';
  const moteBudget = isVivid ? 38 : 26;
  const planetBudget = isVivid ? 4 : 3;
  const flashBudget = isVivid ? 8 : 6;
  const ph = Number(phase) || 0;
  const starCols = [pal.fg, pal.cyan, pal.accent, pal.warn];
  const minRatio = Math.min(hr, vr);

  ctx.save();
  for (let s = 0; s < spans.length; s += 1) {
    const pts = spans[s];
    const m = pts.length;
    const xMin = pts[0].x;
    const xMax = pts[m - 1].x;
    if (xMax < -20 || xMin > bm.width + 20) continue;

    const sampleAt = (u) => {
      const fIdx = clamp(u, 0, 1) * (m - 1);
      const idx = Math.min(m - 2, Math.floor(fIdx));
      const frac = fIdx - idx;
      const p0 = pts[idx], p1 = pts[idx + 1];
      return {
        x: p0.x + (p1.x - p0.x) * frac,
        ya: p0.ya + (p1.ya - p0.ya) * frac,
        yb: p0.yb + (p1.yb - p0.yb) * frac,
      };
    };

    const tracePoly = () => {
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].ya);
      for (let k = 1; k < m; k += 1) ctx.lineTo(pts[k].x, pts[k].ya);
      for (let k = m - 1; k >= 0; k -= 1) ctx.lineTo(pts[k].x, pts[k].yb);
      ctx.closePath();
    };

    // 1. 柔和星云渐变底色（零大圆块）
    const lastBull = pts[m - 1].bull;
    let nebulaFill = lastBull ? pal.up : pal.down;
    if (typeof ctx.createLinearGradient === 'function') {
      const g = ctx.createLinearGradient(xMin, 0, Math.max(xMin + 1, xMax), 0);
      g.addColorStop(0, pal.purple || pal.accent);
      g.addColorStop(0.55, pal.accent);
      g.addColorStop(1, lastBull ? pal.up : pal.cyan);
      nebulaFill = g;
    }
    withCanvasAlpha(ctx, pal.isDark ? 0.14 : 0.09, () => {
      ctx.fillStyle = nebulaFill;
      tracePoly();
      ctx.fill();
    });

    // 2. 裁切进星河内部
    ctx.save();
    tracePoly();
    if (typeof ctx.clip === 'function') ctx.clip();

    // 2A. 各种微型星球（缓慢漂移，仅在足够宽的星河段绘制）
    for (let p = 0; p < planetBudget; p += 1) {
      const u = (((p + 0.35) / planetBudget + ph * (0.008 + (p % 2) * 0.004)) % 1 + 1) % 1;
      const q = sampleAt(u);
      const bandH = Math.abs(q.yb - q.ya);
      if (bandH < 14 * vr) continue;
      const lane = 0.28 + ((p * 29) % 45) / 100;
      const py = q.ya + (q.yb - q.ya) * lane;
      const pr = clamp(bandH * 0.11, 2.8 * minRatio, 4.4 * minRatio);
      drawMiniPlanet(ctx, q.x, py, pr, p % 4, pal, hr, vr);
    }

    // 2B. 点点星光（细碎星尘缓慢流动）
    const spanMotes = clamp(Math.round((m / Math.max(1, i1 - i0 + 1)) * moteBudget), 8, moteBudget);
    for (let k = 0; k < spanMotes; k += 1) {
      const seedU = ((k * 0.6180339887) % 1 + 1) % 1;
      const u = (seedU + ph * (0.024 + (k % 5) * 0.007)) % 1;
      const q = sampleAt(u);
      const lane = 0.10 + (((k * 37) % 81) / 81) * 0.80;
      const my = q.ya + (q.yb - q.ya) * lane;
      const tw = 0.30 + 0.70 * (0.5 + 0.5 * Math.sin(ph * 2.1 + k * 1.9));
      const r = (0.55 + (k % 3) * 0.36) * minRatio;
      withCanvasAlpha(ctx, (pal.isDark ? 0.78 : 0.55) * tw, () => {
        ctx.fillStyle = starCols[k % starCols.length];
        ctx.beginPath(); ctx.arc(q.x, my, Math.max(0.55, r), 0, Math.PI * 2); ctx.fill();
      });
    }

    // 2C. 一闪而逝的星星（90% 时间休眠跳过，瞬闪 0.4s 绽放四芒星光）
    for (let f = 0; f < flashBudget; f += 1) {
      const pulse = Math.pow(Math.max(0, Math.sin(ph * 1.9 + f * 2.7 + s)), 14);
      if (pulse < 0.06) continue;
      const u = (((f * 0.371 + 0.13) + Math.floor((ph * 1.9 + f * 2.7) / Math.PI) * 0.29) % 1 + 1) % 1;
      const q = sampleAt(u);
      const lane = 0.18 + ((f * 19) % 64) / 100;
      const fy = q.ya + (q.yb - q.ya) * lane;
      const arm = (4.5 + 3.5 * pulse) * minRatio;
      withCanvasAlpha(ctx, (pal.isDark ? 0.92 : 0.70) * pulse, () => {
        ctx.fillStyle = f % 2 === 0 ? pal.fg : (pal.warn || pal.cyan);
        ctx.fillRect(q.x - arm, fy - 0.55 * vr, arm * 2, Math.max(1, 1.1 * vr));
        ctx.fillRect(q.x - 0.55 * hr, fy - arm, Math.max(1, 1.1 * hr), arm * 2);
        ctx.beginPath(); ctx.arc(q.x, fy, Math.max(0.9, 1.4 * pulse * minRatio), 0, Math.PI * 2); ctx.fill();
      });
    }

    ctx.restore();
  }
  ctx.restore();
}

/** 24/30fps 自适应星河节拍器：仅在星河主题 + 面板可见 + 动效未降级时运行，其余时间 0 CPU。 */
export function createGalaxyTicker(doc, containerEl, onPhase) {
  const d = resolveDoc(doc);
  const win = (d && d.defaultView) || (typeof window !== 'undefined' ? window : null);
  let rafId = 0;
  let lastMs = 0;
  let phase = 0;
  let destroyed = false;

  const isVisible = () => {
    if (!d || d.visibilityState === 'hidden') return false;
    if (!containerEl) return false;
    if (containerEl.offsetParent === null && containerEl.clientWidth <= 0) return false;
    return true;
  };

  const stop = () => {
    if (rafId && win && typeof win.cancelAnimationFrame === 'function') {
      win.cancelAnimationFrame(rafId);
    }
    rafId = 0;
    lastMs = 0;
  };

  const tick = (nowMs) => {
    if (destroyed) { rafId = 0; return; }
    const caps = readKlineThemeCaps(d);
    if (!caps.animate || !isVisible()) { stop(); return; }
    const minInterval = caps.fxTier === 'vivid' ? 33 : 42;
    if (!lastMs || (nowMs - lastMs) >= minInterval) {
      const dt = lastMs ? Math.min(0.1, (nowMs - lastMs) / 1000) : 0.04;
      lastMs = nowMs;
      phase = (phase + dt) % 1000;
      if (typeof onPhase === 'function') {
        try { onPhase(phase); } catch (e) { /* 忽略单帧异常 */ }
      }
    }
    if (win && typeof win.requestAnimationFrame === 'function') {
      rafId = win.requestAnimationFrame(tick);
    }
  };

  const sync = () => {
    if (destroyed) return;
    const caps = readKlineThemeCaps(d);
    if (!caps.animate || !isVisible()) { stop(); return; }
    if (!rafId && win && typeof win.requestAnimationFrame === 'function') {
      lastMs = 0;
      rafId = win.requestAnimationFrame(tick);
    }
  };

  const onVis = () => sync();
  if (d && typeof d.addEventListener === 'function') {
    d.addEventListener('visibilitychange', onVis);
  }

  return {
    sync,
    stop,
    destroy() {
      destroyed = true;
      stop();
      if (d && typeof d.removeEventListener === 'function') {
        try { d.removeEventListener('visibilitychange', onVis); } catch (e) { /* ignore */ }
      }
    },
  };
}
