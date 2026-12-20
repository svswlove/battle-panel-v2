// 星河巡礼共享绘图原语 + 战机与 A 股星体渲染层（零裸色、零 shadowBlur）
const PI2 = Math.PI * 2;
export const disc = (ctx, x, y, r, col, a) => { ctx.globalAlpha = a; ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, PI2); ctx.fill(); };
export const ring = (ctx, x, y, r, col, a, lw, s0 = 0, s1 = PI2) => { ctx.globalAlpha = a; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); ctx.arc(x, y, r, s0, s1); ctx.stroke(); };
export const seg = (ctx, x0, y0, x1, y1, col, a, lw) => { ctx.globalAlpha = a; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke(); };
export const fuelColor = (fuel, cols) => (fuel <= 25 ? cols.up : fuel <= 50 ? cols.warn : cols.cyan);
export const setDash = (ctx, pat) => { if (typeof ctx.setLineDash === 'function') ctx.setLineDash(pat); };

export function drawText(ctx, text, x, y, align, font, fill, alpha, outlineCol, outlineW) {
  if (typeof ctx.fillText !== 'function') return;
  ctx.globalAlpha = alpha;
  if (font && ctx.font !== font) ctx.font = font;
  if (align && ctx.textAlign !== align) ctx.textAlign = align;
  if (outlineCol && typeof ctx.strokeText === 'function') { ctx.strokeStyle = outlineCol; ctx.lineWidth = outlineW || 3.2; ctx.lineJoin = 'round'; ctx.strokeText(text, x, y); }
  ctx.fillStyle = fill; ctx.fillText(text, x, y);
}

const fillStroke = (ctx, fc, fa, sc, sa, lw) => { ctx.globalAlpha = fa; ctx.fillStyle = fc; ctx.fill(); ctx.globalAlpha = sa; ctx.strokeStyle = sc; ctx.lineWidth = lw; ctx.stroke(); };
const drawEll = (ctx, x, y, rx, ry) => { ctx.beginPath(); if (typeof ctx.ellipse === 'function') ctx.ellipse(x, y, rx, ry, 0, 0, PI2); else ctx.arc(x, y, (rx + ry) * 0.5, 0, PI2); };
const drawPts = (ctx, pts) => { ctx.beginPath(); for (let i = 0; i < pts.length; i += 1) i ? ctx.lineTo(pts[i][0], pts[i][1]) : ctx.moveTo(pts[i][0], pts[i][1]); ctx.closePath(); };
const drawRegPoly = (ctx, sides, rFn, rot = 0) => {
  ctx.beginPath();
  for (let i = 0; i < sides; i += 1) {
    const a = (PI2 * i) / sides + rot, rr = typeof rFn === 'function' ? rFn(i) : rFn;
    i ? ctx.lineTo(Math.cos(a) * rr, Math.sin(a) * rr) : ctx.moveTo(Math.cos(a) * rr, Math.sin(a) * rr);
  }
  ctx.closePath();
};

const HULLS = [
  [[16, 0], [2, -4.5], [-8, -9.5], [-4.5, -2.5], [-7.5, 0], [-4.5, 2.5], [-8, 9.5], [2, 4.5]],
  [[18, 0], [4, -5], [-9, -13], [-5, -3.5], [-8.5, 0], [-5, 3.5], [-9, 13], [4, 5]],
  [[20, 0], [6, -5.5], [-3, -16], [-10.5, -11.5], [-5.5, -3.8], [-9.5, 0], [-5.5, 3.8], [-10.5, 11.5], [-3, 16], [6, 5.5]],
  [[23, 0], [8, -6], [2, -18], [-9.5, -15], [-6.5, -5.2], [-11.5, 0], [-6.5, 5.2], [-9.5, 15], [2, 18], [8, 6]],
];

export function drawShipTrail(ctx, trail, tier, fever, cols, levMult = 1, squeezeT = 0) {
  if (!trail || trail.length < 2) return;
  const n = trail.length - 1, hot = squeezeT > 0 || fever > 0;
  const outer = levMult >= 10 ? cols.up : levMult >= 3 ? cols.accent : hot ? cols.warn : tier >= 2 ? cols.cyan : cols.accent;
  const wing = hot ? cols.warn : levMult >= 3 ? cols.accent : cols.cyan;
  ctx.lineCap = 'round';
  for (let i = 0; i < n; i += 1) {
    const a = trail[i], b = trail[i + 1], u = (i + 1) / n, k = u * Math.max(0, 1 - a.age / a.ttl);
    if (k <= 0.04) continue;
    seg(ctx, a.x, a.y, b.x, b.y, outer, k * (levMult >= 3 ? 0.36 : 0.28), 1.2 + u * (6.2 + tier * 1.4 + (levMult >= 3 ? 1.8 : 0)));
    seg(ctx, a.x, a.y, b.x, b.y, cols.fg, k * 0.78, 0.45 + u * (2.1 + tier * 0.25));
    if (tier >= 1 && a.lx != null && b.lx != null) {
      ctx.globalAlpha = k * 0.36; ctx.strokeStyle = wing; ctx.lineWidth = 0.4 + u * 1.35;
      ctx.beginPath(); ctx.moveTo(a.lx, a.ly); ctx.lineTo(b.lx, b.ly); ctx.moveTo(a.rx, a.ry); ctx.lineTo(b.rx, b.ry); ctx.stroke();
    }
  }
}

export function drawShip(ctx, { x, y, angle, tier, mode, fever, lowFuel, fuel, shieldHp, t, dockAge = 0, cols, levMult = 1, squeezeT = 0, magnetR = 0, invulnT = 0, driveStance = null }) {
  const { fg, accent: acc, cyan, warn, up, card } = cols;
  const pulse = 0.5 + 0.5 * Math.sin(t * 7), hot = squeezeT > 0 || fever > 0;
  let dx = x, dy = y, da = angle, ds = 1, rev = 0;

  if (mode === 'docked') {
    rev = Math.pow(0.5 + 0.5 * Math.sin(t * 2.8), 2);
    const pop = dockAge < 0.45 ? dockAge / 0.45 : 1;
    ds = pop < 1 ? 0.55 + Math.sin(pop * Math.PI * 0.72) * 0.55 : 1;
    da = angle + Math.sin(t * 2.6) * 0.16 + Math.sin(t * 6.5) * 0.04;
    const lunge = 2.5 + rev * 5.2, vib = Math.sin(t * 36) * (0.45 + rev * 0.95);
    dx = x + Math.cos(da) * lunge - Math.sin(da) * vib;
    dy = y + Math.sin(da) * lunge + Math.cos(da) * vib;
    for (let k = 0; k < 2; k += 1) { const rp = (t * 0.85 + k * 0.5) % 1; ring(ctx, x, y, 14 + rp * 24, k ? warn : cyan, (1 - rp) * (0.34 + rev * 0.24), 1.4 - rp * 0.7); }
    if (dockAge < 0.45) ring(ctx, x, y, 8 + (dockAge / 0.45) * 42, warn, (1 - dockAge / 0.45) * 0.78, 2.2 * (1 - dockAge / 0.45) + 0.4);
    ctx.save(); ctx.translate(dx, dy); ctx.rotate(da);
    for (let c = 0; c < 2; c += 1) {
      const cp = (t * 2.1 + c * 0.45) % 1, cx = 22 + cp * 13;
      ctx.globalAlpha = Math.sin(cp * Math.PI) * 0.88; ctx.strokeStyle = c ? cyan : warn; ctx.lineWidth = 1.6;
      ctx.beginPath(); ctx.moveTo(cx - 4, -4.5); ctx.lineTo(cx, 0); ctx.lineTo(cx - 4, 4.5); ctx.stroke();
    }
    for (let s = 0; s < 4; s += 1) {
      const sp = (t * (2.6 + s * 0.35) + s * 0.25) % 1;
      disc(ctx, -11 - sp * (16 + rev * 14), Math.sin(s * 7.3 + t * 14) * (2.2 + sp * 5.2), Math.max(0.7, (1 - sp) * 1.9), s % 2 ? cyan : warn, (1 - sp) * (0.55 + rev * 0.4));
    }
    ctx.restore();
    drawText(ctx, '✦ 引擎预热就绪 · 轻移鼠标立刻起飞', x, y + 40, 'center', '700 13px sans-serif', fg, 0.85 + pulse * 0.15, cols.bg);
  } else if (mode === 'cruising') {
    if (levMult >= 3) {
      const is10 = levMult >= 10;
      ring(ctx, x, y, 24 + pulse * 4, is10 ? up : acc, is10 ? 0.45 + 0.5 * Math.abs(Math.sin(t * 18)) : 0.45 + pulse * 0.28, is10 ? 2.4 : 1.9);
    } else if (hot) ring(ctx, x, y, 25 + pulse * 4, warn, 0.42 + pulse * 0.3, 2.1);
    else if (invulnT > 0 || shieldHp > 0) ring(ctx, x, y, 22, cyan, 0.54 + pulse * 0.24, 1.8);
    else if (magnetR > 0) {
      ctx.save(); setDash(ctx, [5, 7]);
      ring(ctx, x, y, magnetR, tier >= 3 ? warn : cyan, 0.11 + pulse * 0.05, 1);
      setDash(ctx, []); ctx.restore();
    }
  }

  ctx.save(); ctx.translate(dx, dy); ctx.rotate(da);
  if (ds !== 1 && typeof ctx.scale === 'function') ctx.scale(ds, ds);
  ctx.globalAlpha = 0.16 + pulse * 0.06; ctx.fillStyle = levMult >= 10 ? up : hot ? warn : tier >= 2 ? cyan : acc;
  drawEll(ctx, 1, 0, 18 + tier * 2.5, 10 + tier * 2.2); ctx.fill();

  const sm = driveStance?.mode === 'lurk' ? 0.55 : driveStance?.mode === 'rush' ? 1.55 : 1;
  const fl = (mode === 'docked' ? 10 + rev * 13 : (12 + tier * 2.8) * sm) + Math.sin(t * 28) * (mode === 'cruising' && sm < 1 ? 1.4 : 3);
  ctx.globalAlpha = lowFuel ? 0.45 + 0.4 * Math.sin(t * 24) : 0.78; ctx.fillStyle = lowFuel ? up : hot ? warn : cyan;
  drawPts(ctx, [[-7, -3.5], [-7 - fl, 0], [-7, 3.5]]); ctx.fill();
  ctx.globalAlpha = 0.92; ctx.fillStyle = mode === 'docked' ? warn : fg;
  drawPts(ctx, [[-7, -1.6], [-7 - fl * 0.56, 0], [-7, 1.6]]); ctx.fill();
  if (tier >= 1) {
    ctx.globalAlpha = 0.62; ctx.fillStyle = acc;
    drawPts(ctx, [[-6, -8.5], [-6 - fl * 0.65, -7], [-6, -5.5]]); ctx.fill();
    drawPts(ctx, [[-6, 5.5], [-6 - fl * 0.65, 7], [-6, 8.5]]); ctx.fill();
  }
  const trim = tier === 3 ? warn : tier === 2 ? cyan : acc;
  drawPts(ctx, HULLS[Math.min(3, tier)]);
  ctx.globalAlpha = 0.88; ctx.fillStyle = card; ctx.fill();
  fillStroke(ctx, trim, 0.42, fg, 0.96, 1.35);
  ctx.globalAlpha = 0.85; ctx.strokeStyle = trim; ctx.lineWidth = 1.1;
  ctx.beginPath(); ctx.moveTo(13 + tier * 2, 0); ctx.lineTo(-5, 0);
  if (tier >= 2) { ctx.moveTo(7, -6); ctx.lineTo(-4, -14); ctx.moveTo(7, 6); ctx.lineTo(-4, 14); }
  ctx.stroke();
  ctx.globalAlpha = 0.92; ctx.fillStyle = hot ? warn : cyan; drawEll(ctx, 5, 0, 4.4 + tier * 0.45, 2.2 + tier * 0.2); ctx.fill();
  ctx.globalAlpha = 0.95; ctx.fillStyle = fg; drawEll(ctx, 6.4, -0.7, 1.8, 0.75); ctx.fill();
  ctx.restore();

  if (mode === 'cruising') {
    const bw = 42, bx = x - 21, by = y + 24;
    ctx.globalAlpha = 0.48; ctx.fillStyle = card; ctx.fillRect(bx, by, bw, 4.5);
    ctx.globalAlpha = lowFuel ? 0.45 + 0.55 * Math.abs(Math.sin(t * 11)) : 0.94;
    ctx.fillStyle = fuelColor(fuel, cols); ctx.fillRect(bx, by, bw * Math.max(0, Math.min(1, fuel / 100)), 4.5);
  }
}

function drawTaperTrail(ctx, pts, outer, core, maxW, aScale) {
  if (!pts || pts.length < 2) return;
  ctx.lineCap = 'round';
  for (let i = 0, n = pts.length - 1; i < n; i += 1) {
    const a = pts[i], b = pts[i + 1], u = (i + 1) / n;
    seg(ctx, a.x, a.y, b.x, b.y, outer, u * 0.34 * aScale, 0.7 + u * maxW);
    seg(ctx, a.x, a.y, b.x, b.y, core, u * 0.82 * aScale, 0.35 + u * maxW * 0.36);
  }
}

function drawStarShape(ctx, x, y, r, rot, fillCol, coreCol) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot);
  ctx.globalAlpha = 0.96; ctx.fillStyle = fillCol;
  for (let i = 0; i < 4; i += 1) { ctx.rotate(Math.PI * 0.25); drawPts(ctx, [[0, -r * 1.85], [2.1, 0], [0, r * 1.85], [-2.1, 0]]); ctx.fill(); }
  disc(ctx, 0, 0, r * 0.52, coreCol, 0.96);
  ctx.restore();
}

export function drawDrop(ctx, d, t, cols) {
  const pulse = 0.72 + 0.28 * Math.sin(t * 6 + d.phase), k = d.kind, r = d.r, x = d.x, y = d.y;
  if (k === 'stardust') {
    disc(ctx, x, y, r * 1.85, cols.accent, 0.2 * pulse);
    const bw = r * 1.35, bh = r * 0.92, pin = r * 1.85;
    ctx.globalAlpha = 0.94 * pulse; ctx.fillStyle = cols.fg; ctx.fillRect(x - bw * 0.5, y - bh * 0.5, bw, bh);
    ctx.globalAlpha = 0.96 * pulse; ctx.fillStyle = cols.cyan; ctx.fillRect(x - 0.75, y - pin, 1.5, pin * 2);
  } else if (k === 'auction_chip') {
    disc(ctx, x, y, r * 1.9, cols.warn, 0.24 * pulse);
    const arm = r * 1.75;
    ctx.globalAlpha = 0.94 * pulse; ctx.fillStyle = cols.fg;
    ctx.fillRect(x - arm, y - 0.7, arm * 2, 1.4); ctx.fillRect(x - 0.7, y - arm, 1.4, arm * 2);
    disc(ctx, x, y, r * 0.56, cols.fg, 0.94 * pulse);
  } else if (k === 'b1_star') {
    const rot = t * 1.6 + d.phase, rr = r * 1.32;
    disc(ctx, x, y, r * 2.05, cols.warn, 0.22 * pulse);
    ring(ctx, x, y, rr, cols.warn, 0.94, 1.9, rot, rot + Math.PI * 0.67);
    ring(ctx, x, y, rr, cols.warn, 0.94, 1.9, rot + Math.PI, rot + Math.PI * 1.67);
    disc(ctx, x, y, r * 0.96, cols.card, 0.92); ring(ctx, x, y, r * 0.96, cols.up, 0.96, 1.6);
    drawText(ctx, 'B1', x, y + 3.8, 'center', '900 11px monospace', cols.warn, 0.99);
  } else if (k === 'meteor') {
    drawTaperTrail(ctx, d.trail, cols.cyan, cols.fg, 4.6, 1);
    disc(ctx, x, y, r * 1.5, cols.cyan, 0.28);
    ctx.save(); ctx.translate(x, y); ctx.rotate(Math.atan2(d.vy || 0, d.vx || 1));
    drawPts(ctx, [[r * 1.55, 0], [-r * 0.95, -r * 0.85], [-r * 0.35, 0], [-r * 0.95, r * 0.85]]);
    fillStroke(ctx, cols.cyan, 0.94, cols.fg, 0.98, 1.25); ctx.restore();
    drawText(ctx, 'B2', x, y - r - 7, 'center', '800 11px monospace', cols.cyan, 0.98, cols.bg);
  } else if (k === 'b3_star') {
    const flip = Math.sin(t * 5.2 + d.phase) >= 0;
    disc(ctx, x, y, r * 2.1, cols.accent, 0.24 * pulse);
    ctx.save(); ctx.translate(x, y); ctx.rotate(t * 1.15 + d.phase);
    drawRegPoly(ctx, 6, r * 1.32); fillStroke(ctx, cols.card, 0.86, cols.accent, 0.96, 1.85);
    ctx.rotate(-t * 2.8 - d.phase * 1.5);
    drawRegPoly(ctx, 4, r * (0.68 + 0.14 * pulse)); fillStroke(ctx, flip ? cols.warn : cols.cyan, 0.42, flip ? cols.cyan : cols.warn, 0.92, 1.25);
    ctx.restore();
    drawText(ctx, 'B3', x, y + 3.8, 'center', '900 11px monospace', cols.fg, 0.99, cols.bg);
  } else if (k === 'bullstar' || k === 'fake_bull') {
    const rev = k === 'fake_bull' && d.revealed, hint = k === 'fake_bull' && !rev && Math.sin(t * 10 + d.phase) > 0.72;
    const bc = rev ? cols.down : cols.up;
    drawTaperTrail(ctx, d.trail, bc, rev ? cols.fg : cols.warn, 5.2, 1.05);
    disc(ctx, x, y, r * 2.35, hint ? cols.down : bc, 0.32 * pulse);
    drawStarShape(ctx, x, y, r, k === 'fake_bull' && !rev ? Math.floor(t * 4) * 0.45 : t * 3.4 + d.phase, bc, rev ? cols.fg : cols.warn);
    drawText(ctx, rev ? '炸板!' : hint ? '松动?' : '涨停', x, y - r - 9, 'center', '800 13px sans-serif', rev ? cols.down : cols.warn, 0.98, cols.bg);
  } else if (k === 'leverage') {
    const hot = (d.mult || 3) >= 10, col = hot ? cols.up : cols.accent;
    ctx.save(); ctx.translate(x, y); ctx.rotate(t * (hot ? 5 : 2.6) + d.phase);
    disc(ctx, 0, 0, r * 2.2, col, 0.28 * pulse);
    drawPts(ctx, [[0, -r * 1.65], [r * 1.25, 0], [0, r * 1.65], [-r * 1.25, 0]]);
    fillStroke(ctx, col, 0.92, hot ? cols.warn : cols.fg, 0.98, 1.6); ctx.restore();
    drawText(ctx, (d.mult || 3) + '×', x, y + 4.5, 'center', '900 12px monospace', cols.fg, 0.99, cols.bg);
  } else if (k === 'squeeze_pill') {
    disc(ctx, x, y, r * 2.0, cols.warn, 0.3 * pulse);
    ctx.save(); ctx.translate(x, y); ctx.rotate(Math.sin(t * 4 + d.phase) * 0.35);
    drawEll(ctx, 0, 0, r * 1.4, r * 0.85); fillStroke(ctx, cols.warn, 0.94, cols.fg, 0.96, 1.4); ctx.restore();
    drawText(ctx, '💊轧空', x, y - r - 8, 'center', '800 13px sans-serif', cols.warn, 0.99, cols.bg);
  } else if (k === 'diban_star') {
    const flip = Math.sin(t * 14) > 0, col = flip ? cols.up : cols.down;
    disc(ctx, x, y, r * 2.4, col, 0.36); drawStarShape(ctx, x, y, r, t * 4.5, col, cols.warn);
    drawText(ctx, '地天?', x, y - r - 9, 'center', '900 13px sans-serif', flip ? cols.warn : cols.down, 0.99, cols.bg);
  } else if (k === 'limitdown' || k === 'limitdown_nuke') {
    const sc = !!d.scared, col = sc ? cols.cyan : cols.down, jx = sc ? Math.sin(t * 40 + d.phase) * 2.2 : 0;
    seg(ctx, x + jx, y, x + jx - d.vx * 0.1, y - d.vy * 0.1, col, 0.45, 2.4);
    drawPts(ctx, [[x + jx, y + r * 1.25], [x + jx - r * 0.95, y - r * 0.65], [x + jx, y - r * 0.25], [x + jx + r * 0.95, y - r * 0.65]]);
    fillStroke(ctx, col, 0.88, cols.fg, 0.96, 1.1);
    drawText(ctx, sc ? '空头!' : k === 'limitdown_nuke' ? '核' : '跌', x + jx, y - r - 8, 'center', '800 13px sans-serif', col, 0.98, cols.bg);
  } else if (k === 'st_bomb') {
    ctx.save(); ctx.translate(x, y);
    disc(ctx, 0, 0, r * 1.95, cols.warn, 0.28 * (0.65 + 0.35 * Math.sin(t * 14 + d.phase)));
    drawRegPoly(ctx, 8, (i) => (i % 2 ? r * 0.9 : r * 1.38), t * 1.5);
    fillStroke(ctx, cols.warn, 0.94, cols.up, 0.98, 1.8); ctx.restore();
    drawText(ctx, 'ST', x, y + 4.5, 'center', '900 12px monospace', cols.bg, 0.99);
  } else {
    const isR = k === 'rumor_rock', fc = !isR && d.scared ? cols.cyan : isR ? cols.down : cols.up;
    drawTaperTrail(ctx, d.trail, fc, cols.warn, 5.0, 0.72);
    ctx.save(); ctx.translate(x, y); ctx.rotate(t * 3.5 + d.phase);
    drawRegPoly(ctx, 7, (i) => r * (i % 2 ? 0.76 : 1.08));
    fillStroke(ctx, fc, 0.62, cols.warn, 0.96, 1.7); ctx.restore();
    drawText(ctx, isR ? '减持' : d.scared ? '空' : '熊', x, y + 4.5, 'center', '800 13px sans-serif', cols.fg, 0.98, cols.bg);
  }
}

export function drawDestructFx(ctx, list, cols) {
  for (const fx of list) {
    const p = fx.age / fx.ttl, life = Math.max(0, 1 - p), ease = 1 - Math.pow(1 - p, 3);
    if (fx.wave) { ring(ctx, fx.x, fx.y, 18 + 115 * ease, cols.cyan, life * 0.85, 2.6 * life + 0.6); continue; }
    if (!fx.quiet) {
      ring(ctx, fx.x, fx.y, 10 + 72 * ease, cols.up, life * 0.72, 2.2 * life + 0.5);
      ring(ctx, fx.x, fx.y, 6 + 48 * ease, cols.warn, life * 0.5, 1.4 * life + 0.4);
    }
    for (const sh of fx.shards) disc(ctx, sh.x, sh.y, Math.max(0.8, sh.r * life), sh.col, life * (fx.quiet ? 0.55 : 0.92));
  }
}
