/**
 * K线 v2 宇宙主题扩展：双均线动态星河云带 + 星空画布底板 + 24fps 自适应节拍器（纯 ESM，零裸色值，零 shadowBlur）。
 */
import { withCanvasAlpha } from './theme.js?v=0.9.72';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v)), METEOR_CYCLE = 7.6, METEOR_DUR = 0.78;
const hash01 = (seed) => { const v = Math.sin(seed * 127.1 + 311.7) * 43758.5453123; return v - Math.floor(v); };
const resolveDoc = (doc) => doc || (typeof document !== 'undefined' ? document : null);
const fillDot = (ctx, x, y, r, col, alpha) => withCanvasAlpha(ctx, alpha, () => { ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); });
const fillCross = (ctx, x, y, arm, tx, ty, col, alpha) => withCanvasAlpha(ctx, alpha, () => { ctx.fillStyle = col; ctx.fillRect(x - arm, y - ty * 0.5, arm * 2, ty); ctx.fillRect(x - tx * 0.5, y - arm, tx, arm * 2); });

export function computeSkyMeteor(bm, phase, minRatio = 1) {
  if (!bm || !(bm.width > 0) || !(bm.height > 0)) return null;
  const ph = Number(phase) || 0, cycleIdx = Math.floor(ph / METEOR_CYCLE), localT = ((ph % METEOR_CYCLE) + METEOR_CYCLE) % METEOR_CYCLE;
  if (localT <= 0.005 || localT >= METEOR_DUR) return null;
  const prog = localT / METEOR_DUR, dir = hash01(cycleIdx * 3.17 + 1.1) > 0.32 ? 1 : -1;
  const pitch = (28 + hash01(cycleIdx * 5.71 + 2.3) * 16) * (Math.PI / 180), ux = dir * Math.cos(pitch), uy = Math.sin(pitch);
  const sx = bm.width * ((dir > 0 ? 0.12 : 0.34) + hash01(cycleIdx * 7.13 + 3.7) * 0.54), sy = bm.height * (0.06 + hash01(cycleIdx * 11.3 + 5.1) * 0.30);
  const scaleR = Math.max(0.5, Number(minRatio) || 1), travel = clamp(Math.min(bm.width, bm.height) * (0.28 + hash01(cycleIdx * 13.7 + 7.9) * 0.16), 90 * scaleR, 260 * scaleR);
  const dist = travel * (1 - Math.pow(1 - prog, 1.45)), hx = sx + ux * dist, hy = sy + uy * dist;
  const fade = prog < 0.16 ? (prog / 0.16) : Math.pow(Math.max(0, 1 - (prog - 0.16) / 0.84), 1.35);
  const tailLen = Math.min(dist, travel * (0.34 + hash01(cycleIdx * 17.3 + 9.1) * 0.10) * Math.pow(Math.sin(prog * Math.PI), 0.65));
  return { sx, sy, hx, hy, tx: hx - ux * tailLen, ty: hy - uy * tailLen, ux, uy, dist, tailLen, fade, prog, warm: hash01(cycleIdx * 19.1 + 4.3) > 0.62 };
}

function drawSkyMeteor(ctx, mt, pal, minRatio) {
  if (!mt || mt.tailLen <= 1.5 || mt.fade <= 0.02) return;
  const tintCol = mt.warm ? (pal.warn || pal.fg) : (pal.cyan || pal.accent || pal.fg), baseA = (pal.isDark ? 0.90 : 0.68) * mt.fade;
  const nx = -mt.uy, ny = mt.ux, widthScale = 0.45 + 0.55 * mt.fade;
  const fillWedge = (halfW, alpha, cHead, cMid) => {
    let style = cHead;
    if (typeof ctx.createLinearGradient === 'function') { const g = ctx.createLinearGradient(mt.hx, mt.hy, mt.tx, mt.ty); g.addColorStop(0, cHead); g.addColorStop(0.38, cMid); g.addColorStop(1, 'transparent'); style = g; }
    withCanvasAlpha(ctx, alpha, () => { ctx.fillStyle = style; ctx.beginPath(); ctx.moveTo(mt.tx, mt.ty); ctx.lineTo(mt.hx + nx * halfW, mt.hy + ny * halfW); ctx.lineTo(mt.hx + mt.ux * (halfW * 1.35), mt.hy + mt.uy * (halfW * 1.35)); ctx.lineTo(mt.hx - nx * halfW, mt.hy - ny * halfW); ctx.closePath(); ctx.fill(); });
  };
  fillWedge(2.1 * minRatio * widthScale, baseA * 0.34, tintCol, tintCol);
  fillWedge(0.85 * minRatio * widthScale, baseA * 0.94, pal.fg, tintCol);
  fillDot(ctx, mt.hx, mt.hy, Math.max(1.2, 2.5 * minRatio * mt.fade), tintCol, baseA * 0.24);
  fillDot(ctx, mt.hx, mt.hy, Math.max(0.8, 1.15 * minRatio * widthScale), pal.fg, baseA * 0.98);
  if (mt.fade > 0.52) { const th = Math.max(0.8, 0.85 * minRatio); fillCross(ctx, mt.hx, mt.hy, 3.2 * minRatio * mt.fade, th, th, pal.fg, baseA * 0.42); }
}

export function readKlineThemeCaps(doc) {
  const d = resolveDoc(doc), root = d?.documentElement, attr = (n) => { try { return String(root?.getAttribute?.(n) || '').trim().toLowerCase(); } catch { return ''; } };
  const cloud = attr('data-kline-cloud'), cloudMotion = attr('data-kline-cloud-motion'), canvasBg = attr('data-kline-bg'), fxTier = attr('data-userfx') || 'mid';
  const win = d?.defaultView || (typeof window !== 'undefined' ? window : null);
  let reduced = false; try { reduced = !!win?.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches; } catch {}
  return { cloud, cloudMotion, canvasBg, fxTier, animate: (cloud === 'galaxy' || cloudMotion === 'stream' || canvasBg === 'starfield') && !reduced && (fxTier === 'mid' || fxTier === 'vivid') };
}

export function pickRiverLines(S) {
  if (!S) return null;
  if (S.showYellow && S.showWhite && Array.isArray(S.yellow) && Array.isArray(S.white)) return { a: S.yellow, b: S.white };
  const valid = Array.isArray(S.maLines) ? S.maLines.filter((ml) => ml && Array.isArray(ml.values)) : [];
  return valid.length >= 2 ? { a: valid[0].values, b: valid[1].values } : null;
}

export function drawStarfieldBackdrop(ctx, bm, pal, hr, vr, phase) {
  if (!ctx || !bm || !(bm.width > 0) || !(bm.height > 0)) return;
  const cols = [pal.fg, pal.accent, pal.cyan, pal.warn], ph = Number(phase) || 0, minRatio = Math.min(hr, vr);
  ctx.save();
  for (let k = 0; k < 40; k += 1) {
    const s1 = Math.sin(k * 12.9898 + 0.7) * 43758.5453, s2 = Math.sin(k * 78.233 + 2.1) * 24634.6345;
    const x = (s1 - Math.floor(s1)) * bm.width, y = (s2 - Math.floor(s2)) * bm.height;
    const tw = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(ph * (1.2 + (k % 5) * 0.45) + k * 1.37));
    const r = (0.65 + ((k * 17) % 10) * 0.11) * minRatio, col = cols[k % cols.length], alpha = (pal.isDark ? 0.36 : 0.22) * tw;
    if (k < 8 && tw > 0.64) fillCross(ctx, x, y, r * 2.8, Math.max(1, hr), Math.max(1, vr), col, alpha * 0.48);
    fillDot(ctx, x, y, Math.max(0.7, r), col, alpha);
  }
  const mt = computeSkyMeteor(bm, ph, minRatio); if (mt) drawSkyMeteor(ctx, mt, pal, minRatio);
  ctx.restore();
}

function drawMiniPlanet(ctx, x, y, r, kind, pal, hr) {
  const dk = pal.isDark;
  if (kind === 0) {
    fillDot(ctx, x, y, r, pal.warn || pal.accent, dk ? 0.68 : 0.56);
    withCanvasAlpha(ctx, dk ? 0.78 : 0.62, () => { ctx.strokeStyle = pal.fg; ctx.lineWidth = Math.max(0.8, 0.95 * hr); ctx.beginPath(); if (typeof ctx.ellipse === 'function') ctx.ellipse(x, y, r * 2.15, r * 0.58, -0.34, 0, Math.PI * 2); else ctx.arc(x, y, r * 1.65, 0, Math.PI * 2); ctx.stroke(); });
  } else if (kind === 1) {
    fillDot(ctx, x, y, r, pal.warn || pal.fg, dk ? 0.78 : 0.64);
    fillDot(ctx, x + r * 0.42, y - r * 0.16, r * 0.84, pal.bg, dk ? 0.88 : 0.72);
  } else if (kind === 2) {
    fillDot(ctx, x, y, r, pal.purple || pal.accent, dk ? 0.62 : 0.50);
    withCanvasAlpha(ctx, dk ? 0.52 : 0.40, () => { ctx.fillStyle = pal.cyan || pal.fg; ctx.fillRect(x - r * 0.72, y - r * 0.18, r * 1.44, Math.max(1, r * 0.28)); });
    fillDot(ctx, x + r * 1.7, y - r * 0.7, Math.max(0.9, r * 0.28), pal.fg, dk ? 0.82 : 0.65);
  } else {
    fillDot(ctx, x, y, r * 0.9, pal.cyan || pal.accent, dk ? 0.68 : 0.54);
    withCanvasAlpha(ctx, dk ? 0.34 : 0.26, () => { ctx.strokeStyle = pal.fg; ctx.lineWidth = Math.max(0.7, 0.8 * hr); ctx.beginPath(); ctx.arc(x, y, r * 1.55, 0, Math.PI * 2); ctx.stroke(); });
    fillDot(ctx, x - r * 0.28, y - r * 0.28, Math.max(0.7, r * 0.26), pal.fg, 0.90);
  }
}

export function drawMaGalaxyRiver(ctx, S, ts, pal, hr, vr, bm, i0, i1, phase) {
  const pair = pickRiverLines(S), bars = S?.bars; if (!pair || !Array.isArray(bars) || !bars.length) return;
  const { a, b } = pair, spans = []; let cur = [];
  for (let i = i0; i <= i1 && i < bars.length; i += 1) {
    const va = a[i], vb = b[i], x = (va != null && vb != null && Number.isFinite(va) && Number.isFinite(vb)) ? ts.logicalToCoordinate(i) : null;
    const ya = x != null ? S.series.priceToCoordinate(va) : null, yb = x != null ? S.series.priceToCoordinate(vb) : null;
    if (x == null || ya == null || yb == null) { if (cur.length >= 2) spans.push(cur); cur = []; continue; }
    cur.push({ x: x * hr, ya: ya * vr, yb: yb * vr, bull: vb >= va });
  }
  if (cur.length >= 2) spans.push(cur); if (!spans.length) return;
  const isVivid = S.galaxyCaps?.fxTier === 'vivid', moteBudget = isVivid ? 38 : 26, planetBudget = isVivid ? 4 : 3, flashBudget = isVivid ? 8 : 6;
  const ph = Number(phase) || 0, starCols = [pal.fg, pal.cyan, pal.accent, pal.warn], minRatio = Math.min(hr, vr);
  ctx.save();
  for (let s = 0; s < spans.length; s += 1) {
    const pts = spans[s], m = pts.length, xMin = pts[0].x, xMax = pts[m - 1].x; if (xMax < -20 || xMin > bm.width + 20) continue;
    const sampleAt = (u) => { const fIdx = clamp(u, 0, 1) * (m - 1), idx = Math.min(m - 2, Math.floor(fIdx)), frac = fIdx - idx, p0 = pts[idx], p1 = pts[idx + 1]; return { x: p0.x + (p1.x - p0.x) * frac, ya: p0.ya + (p1.ya - p0.ya) * frac, yb: p0.yb + (p1.yb - p0.yb) * frac }; };
    const tracePoly = () => { ctx.beginPath(); ctx.moveTo(pts[0].x, pts[0].ya); for (let k = 1; k < m; k += 1) ctx.lineTo(pts[k].x, pts[k].ya); for (let k = m - 1; k >= 0; k -= 1) ctx.lineTo(pts[k].x, pts[k].yb); ctx.closePath(); };
    const lastBull = pts[m - 1].bull; let nebulaFill = lastBull ? pal.up : pal.down;
    if (typeof ctx.createLinearGradient === 'function') { const g = ctx.createLinearGradient(xMin, 0, Math.max(xMin + 1, xMax), 0); g.addColorStop(0, pal.purple || pal.accent); g.addColorStop(0.55, pal.accent); g.addColorStop(1, lastBull ? pal.up : pal.cyan); nebulaFill = g; }
    withCanvasAlpha(ctx, pal.isDark ? 0.14 : 0.09, () => { ctx.fillStyle = nebulaFill; tracePoly(); ctx.fill(); });
    ctx.save(); tracePoly(); ctx.clip?.();
    for (let p = 0; p < planetBudget; p += 1) {
      const q = sampleAt((((p + 0.35) / planetBudget + ph * (0.008 + (p % 2) * 0.004)) % 1 + 1) % 1), bandH = Math.abs(q.yb - q.ya);
      if (bandH >= 14 * vr) drawMiniPlanet(ctx, q.x, q.ya + (q.yb - q.ya) * (0.28 + ((p * 29) % 45) / 100), clamp(bandH * 0.11, 2.8 * minRatio, 4.4 * minRatio), p % 4, pal, hr);
    }
    const spanMotes = clamp(Math.round((m / Math.max(1, i1 - i0 + 1)) * moteBudget), 8, moteBudget);
    for (let k = 0; k < spanMotes; k += 1) {
      const q = sampleAt(((((k * 0.6180339887) % 1 + 1) % 1) + ph * (0.024 + (k % 5) * 0.007)) % 1);
      fillDot(ctx, q.x, q.ya + (q.yb - q.ya) * (0.10 + (((k * 37) % 81) / 81) * 0.80), Math.max(0.55, (0.55 + (k % 3) * 0.36) * minRatio), starCols[k % starCols.length], (pal.isDark ? 0.78 : 0.55) * (0.30 + 0.70 * (0.5 + 0.5 * Math.sin(ph * 2.1 + k * 1.9))));
    }
    for (let f = 0; f < flashBudget; f += 1) {
      const pulse = Math.pow(Math.max(0, Math.sin(ph * 1.9 + f * 2.7 + s)), 14); if (pulse < 0.06) continue;
      const q = sampleAt((((f * 0.371 + 0.13) + Math.floor((ph * 1.9 + f * 2.7) / Math.PI) * 0.29) % 1 + 1) % 1);
      const fy = q.ya + (q.yb - q.ya) * (0.18 + ((f * 19) % 64) / 100), col = f % 2 === 0 ? pal.fg : (pal.warn || pal.cyan), al = (pal.isDark ? 0.92 : 0.70) * pulse;
      fillCross(ctx, q.x, fy, (4.5 + 3.5 * pulse) * minRatio, Math.max(1, 1.1 * hr), Math.max(1, 1.1 * vr), col, al);
      fillDot(ctx, q.x, fy, Math.max(0.9, 1.4 * pulse * minRatio), col, al);
    }
    ctx.restore();
  }
  ctx.restore();
}

export function createGalaxyTicker(doc, containerEl, onPhase) {
  const d = resolveDoc(doc), win = d?.defaultView || (typeof window !== 'undefined' ? window : null);
  let rafId = 0, lastMs = 0, phase = 0, destroyed = false;
  const isVisible = () => !(!d || d.visibilityState === 'hidden' || !containerEl || (containerEl.offsetParent === null && containerEl.clientWidth <= 0));
  const stop = () => { if (rafId) win?.cancelAnimationFrame?.(rafId); rafId = 0; lastMs = 0; };
  const tick = (nowMs) => {
    if (destroyed) { rafId = 0; return; }
    const caps = readKlineThemeCaps(d); if (!caps.animate || !isVisible()) return stop();
    if (!lastMs || (nowMs - lastMs) >= (caps.fxTier === 'vivid' ? 33 : 42)) {
      const dt = lastMs ? Math.min(0.1, (nowMs - lastMs) / 1000) : 0.04;
      lastMs = nowMs; phase = (phase + dt) % 1000; try { onPhase?.(phase); } catch {}
    }
    if (typeof win?.requestAnimationFrame === 'function') rafId = win.requestAnimationFrame(tick);
  };
  const sync = () => {
    if (destroyed) return;
    if (!readKlineThemeCaps(d).animate || !isVisible()) return stop();
    if (!rafId && typeof win?.requestAnimationFrame === 'function') { lastMs = 0; rafId = win.requestAnimationFrame(tick); }
  };
  d?.addEventListener?.('visibilitychange', sync);
  return { sync, stop, destroy() { destroyed = true; stop(); try { d?.removeEventListener?.('visibilitychange', sync); } catch {} } };
}
