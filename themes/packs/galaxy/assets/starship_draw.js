// 星河巡礼「星河巡航」战机与全量 A 股星体渲染层：单光环降噪 + 杠杆/轧空拖尾 + 12类掉落物（零裸色、零 shadowBlur）
const disc = (ctx, x, y, r, col, a) => { ctx.globalAlpha = a; ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); };
const ring = (ctx, x, y, r, col, a, lw) => { ctx.globalAlpha = a; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.stroke(); };
const fillStroke = (ctx, fc, fa, sc, sa, lw) => { ctx.globalAlpha = fa; ctx.fillStyle = fc; ctx.fill(); ctx.globalAlpha = sa; ctx.strokeStyle = sc; ctx.lineWidth = lw; ctx.stroke(); };
const fuelColor = (fuel, cols) => (fuel <= 25 ? cols.up : fuel <= 50 ? cols.warn : cols.cyan);

function drawText(ctx, text, x, y, align, font, fill, alpha, outlineCol) {
  if (typeof ctx.fillText !== 'function') return;
  ctx.globalAlpha = alpha;
  if (font) ctx.font = font;
  if (align) ctx.textAlign = align;
  if (outlineCol && typeof ctx.strokeText === 'function') { ctx.strokeStyle = outlineCol; ctx.lineWidth = 3.2; ctx.lineJoin = 'round'; ctx.strokeText(text, x, y); }
  ctx.fillStyle = fill; ctx.fillText(text, x, y);
}

function drawEll(ctx, x, y, rx, ry) {
  ctx.beginPath();
  if (typeof ctx.ellipse === 'function') ctx.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2);
  else ctx.arc(x, y, (rx + ry) * 0.5, 0, Math.PI * 2);
}

function drawPts(ctx, pts) {
  ctx.beginPath();
  pts.forEach(([px, py], i) => (i === 0 ? ctx.moveTo(px, py) : ctx.lineTo(px, py)));
  ctx.closePath();
}

function drawRegPoly(ctx, sides, rFn, rot = 0) {
  ctx.beginPath();
  for (let i = 0; i < sides; i += 1) {
    const a = (Math.PI * 2 * i) / sides + rot, rr = typeof rFn === 'function' ? rFn(i) : rFn;
    if (i === 0) ctx.moveTo(Math.cos(a) * rr, Math.sin(a) * rr); else ctx.lineTo(Math.cos(a) * rr, Math.sin(a) * rr);
  }
  ctx.closePath();
}

const HULLS = [
  [[16, 0], [2, -4.5], [-8, -9.5], [-4.5, -2.5], [-7.5, 0], [-4.5, 2.5], [-8, 9.5], [2, 4.5]],
  [[18, 0], [4, -5], [-9, -13], [-5, -3.5], [-8.5, 0], [-5, 3.5], [-9, 13], [4, 5]],
  [[20, 0], [6, -5.5], [-3, -16], [-10.5, -11.5], [-5.5, -3.8], [-9.5, 0], [-5.5, 3.8], [-10.5, 11.5], [-3, 16], [6, 5.5]],
  [[23, 0], [8, -6], [2, -18], [-9.5, -15], [-6.5, -5.2], [-11.5, 0], [-6.5, 5.2], [-9.5, 15], [2, 18], [8, 6]],
];

export function drawShipTrail(ctx, trail, tier, fever, cols, levMult = 1, squeezeT = 0) {
  if (!trail || trail.length < 2) return;
  const n = trail.length - 1, hot = squeezeT > 0 || fever > 0;
  const outerCol = levMult >= 10 ? cols.up : levMult >= 3 ? cols.accent : hot ? cols.warn : tier >= 2 ? cols.cyan : cols.accent;
  const wingCol = hot ? cols.warn : levMult >= 3 ? cols.accent : cols.cyan;
  ctx.lineCap = 'round';
  for (let i = 0; i < n; i += 1) {
    const a = trail[i], b = trail[i + 1], u = (i + 1) / n, k = u * Math.max(0, 1 - a.age / a.ttl);
    if (k <= 0.02) continue;
    for (const [col, al, lw] of [[outerCol, k * (levMult >= 3 ? 0.36 : 0.28), 1.2 + u * (6.2 + tier * 1.4 + (levMult >= 3 ? 1.8 : 0))], [cols.fg, k * 0.78, 0.45 + u * (2.1 + tier * 0.25)]]) {
      ctx.globalAlpha = al; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
    if (tier >= 1 && a.lx != null && b.lx != null) {
      ctx.globalAlpha = k * 0.36; ctx.strokeStyle = wingCol; ctx.lineWidth = 0.4 + u * 1.35;
      ctx.beginPath(); ctx.moveTo(a.lx, a.ly); ctx.lineTo(b.lx, b.ly); ctx.moveTo(a.rx, a.ry); ctx.lineTo(b.rx, b.ry); ctx.stroke();
    }
  }
}

export function drawShip(ctx, { x, y, angle, tier, mode, fever, lowFuel, fuel, shieldHp, t, dockAge = 0, cols, levMult = 1, squeezeT = 0, magnetR = 0, invulnT = 0, driveStance = null }) {
  const { fg, accent: acc, cyan, warn, up, card } = cols;
  const pulse = 0.5 + 0.5 * Math.sin(t * 7), hot = squeezeT > 0 || fever > 0;
  let drawX = x, drawY = y, drawAng = angle, drawScale = 1, rev = 0;

  if (mode === 'docked') {
    rev = Math.pow(0.5 + 0.5 * Math.sin(t * 2.8), 2);
    const pop = dockAge < 0.45 ? dockAge / 0.45 : 1;
    drawScale = pop < 1 ? 0.55 + Math.sin(pop * Math.PI * 0.72) * 0.55 : 1;
    drawAng = angle + Math.sin(t * 2.6) * 0.16 + Math.sin(t * 6.5) * 0.04;
    const lunge = 2.5 + rev * 5.2, vib = Math.sin(t * 36) * (0.45 + rev * 0.95);
    drawX = x + Math.cos(drawAng) * lunge - Math.sin(drawAng) * vib;
    drawY = y + Math.sin(drawAng) * lunge + Math.cos(drawAng) * vib;
    for (let k = 0; k < 2; k += 1) { const rp = (t * 0.85 + k * 0.5) % 1; ring(ctx, x, y, 14 + rp * 24, k === 0 ? cyan : warn, (1 - rp) * (0.34 + rev * 0.24), 1.4 - rp * 0.7); }
    if (dockAge < 0.45) ring(ctx, x, y, 8 + (dockAge / 0.45) * 42, warn, (1 - dockAge / 0.45) * 0.78, 2.2 * (1 - dockAge / 0.45) + 0.4);
    ctx.save(); ctx.translate(drawX, drawY); ctx.rotate(drawAng);
    for (let c = 0; c < 2; c += 1) {
      const cp = (t * 2.1 + c * 0.45) % 1, cx = 22 + cp * 13;
      ctx.globalAlpha = Math.sin(cp * Math.PI) * 0.88; ctx.strokeStyle = c === 0 ? warn : cyan; ctx.lineWidth = 1.6;
      ctx.beginPath(); ctx.moveTo(cx - 4, -4.5); ctx.lineTo(cx, 0); ctx.lineTo(cx - 4, 4.5); ctx.stroke();
    }
    for (let s = 0; s < 5; s += 1) {
      const sp = (t * (2.6 + s * 0.35) + s * 0.21) % 1;
      disc(ctx, -11 - sp * (16 + rev * 14), Math.sin(s * 7.3 + t * 14) * (2.2 + sp * 5.2), Math.max(0.7, (1 - sp) * 1.9), s % 2 === 0 ? warn : cyan, (1 - sp) * (0.55 + rev * 0.4));
    }
    ctx.restore();
    drawText(ctx, '✦ 引擎预热就绪 · 轻移鼠标立刻起飞', x, y + 40, 'center', '700 13px sans-serif', fg, 0.85 + pulse * 0.15, cols.bg);
  }

  if (mode === 'cruising') {
    if (levMult >= 3) {
      const is10 = levMult >= 10;
      ring(ctx, x, y, 24 + pulse * 4, is10 ? up : acc, is10 ? 0.45 + 0.5 * Math.abs(Math.sin(t * 18)) : 0.45 + pulse * 0.28, is10 ? 2.4 : 1.9);
    } else if (hot) ring(ctx, x, y, 25 + pulse * 4, warn, 0.42 + pulse * 0.3, 2.1);
    else if (invulnT > 0 || shieldHp > 0) ring(ctx, x, y, 22, cyan, 0.54 + pulse * 0.24, 1.8);
    else if (magnetR > 0) {
      ctx.save(); if (typeof ctx.setLineDash === 'function') ctx.setLineDash([5, 7]);
      ring(ctx, x, y, magnetR, tier >= 3 ? warn : cyan, 0.11 + pulse * 0.05, 1);
      if (typeof ctx.setLineDash === 'function') ctx.setLineDash([]); ctx.restore();
    }
  }

  ctx.save(); ctx.translate(drawX, drawY); ctx.rotate(drawAng);
  if (drawScale !== 1 && typeof ctx.scale === 'function') ctx.scale(drawScale, drawScale);
  ctx.globalAlpha = 0.16 + pulse * 0.06; ctx.fillStyle = levMult >= 10 ? up : hot ? warn : tier >= 2 ? cyan : acc;
  drawEll(ctx, 1, 0, 18 + tier * 2.5, 10 + tier * 2.2); ctx.fill();

  const stanceMul = driveStance?.mode === 'lurk' ? 0.55 : driveStance?.mode === 'rush' ? 1.55 : 1;
  const flameLen = (mode === 'docked' ? 10 + rev * 13 : (12 + tier * 2.8) * stanceMul) + Math.sin(t * 28) * (mode === 'cruising' && stanceMul < 1 ? 1.4 : 3);
  ctx.globalAlpha = lowFuel ? 0.45 + 0.4 * Math.sin(t * 24) : 0.78; ctx.fillStyle = lowFuel ? up : hot ? warn : cyan;
  drawPts(ctx, [[-7, -3.5], [-7 - flameLen, 0], [-7, 3.5]]); ctx.fill();
  ctx.globalAlpha = 0.92; ctx.fillStyle = mode === 'docked' ? warn : fg;
  drawPts(ctx, [[-7, -1.6], [-7 - flameLen * 0.56, 0], [-7, 1.6]]); ctx.fill();
  if (tier >= 1) {
    ctx.globalAlpha = 0.62; ctx.fillStyle = acc;
    drawPts(ctx, [[-6, -8.5], [-6 - flameLen * 0.65, -7], [-6, -5.5]]); ctx.fill();
    drawPts(ctx, [[-6, 5.5], [-6 - flameLen * 0.65, 7], [-6, 8.5]]); ctx.fill();
  }
  const trimCol = tier === 3 ? warn : tier === 2 ? cyan : acc;
  drawPts(ctx, HULLS[Math.min(3, tier)]);
  ctx.globalAlpha = 0.88; ctx.fillStyle = card; ctx.fill();
  fillStroke(ctx, trimCol, 0.42, fg, 0.96, 1.35);
  ctx.globalAlpha = 0.85; ctx.strokeStyle = trimCol; ctx.lineWidth = 1.1;
  ctx.beginPath(); ctx.moveTo(13 + tier * 2, 0); ctx.lineTo(-5, 0);
  if (tier >= 2) { ctx.moveTo(7, -6); ctx.lineTo(-4, -14); ctx.moveTo(7, 6); ctx.lineTo(-4, 14); }
  ctx.stroke();
  ctx.globalAlpha = 0.92; ctx.fillStyle = hot ? warn : cyan; drawEll(ctx, 5, 0, 4.4 + tier * 0.45, 2.2 + tier * 0.2); ctx.fill();
  ctx.globalAlpha = 0.95; ctx.fillStyle = fg; drawEll(ctx, 6.4, -0.7, 1.8, 0.75); ctx.fill();
  ctx.restore();

  if (mode === 'cruising') {
    const bw = 42, bh = 4.5, bx = x - bw * 0.5, by = y + 24;
    ctx.globalAlpha = 0.48; ctx.fillStyle = card; ctx.fillRect(bx, by, bw, bh);
    ctx.globalAlpha = lowFuel ? 0.45 + 0.55 * Math.abs(Math.sin(t * 11)) : 0.94;
    ctx.fillStyle = fuelColor(fuel, cols); ctx.fillRect(bx, by, bw * Math.max(0, Math.min(1, fuel / 100)), bh);
  }
}

function drawTaperTrail(ctx, pts, outerCol, coreCol, maxW, alphaScale) {
  if (!pts || pts.length < 2) return;
  ctx.lineCap = 'round';
  for (let i = 0, n = pts.length - 1; i < n; i += 1) {
    const a = pts[i], b = pts[i + 1], u = (i + 1) / n;
    for (const [col, aMul, lw] of [[outerCol, 0.34, 0.7 + u * maxW], [coreCol, 0.82, 0.35 + u * maxW * 0.36]]) {
      ctx.globalAlpha = u * aMul * alphaScale; ctx.strokeStyle = col; ctx.lineWidth = lw;
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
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
  const pulse = 0.72 + 0.28 * Math.sin(t * 6 + d.phase), k = d.kind;
  if (k === 'stardust') {
    disc(ctx, d.x, d.y, d.r * 1.85, cols.accent, 0.2 * pulse);
    const bw = d.r * 1.35, bh = d.r * 0.92, pin = d.r * 1.85;
    ctx.globalAlpha = 0.94 * pulse; ctx.fillStyle = cols.fg; ctx.fillRect(d.x - bw * 0.5, d.y - bh * 0.5, bw, bh);
    ctx.globalAlpha = 0.96 * pulse; ctx.fillStyle = cols.cyan; ctx.fillRect(d.x - 0.75, d.y - pin, 1.5, pin * 2);
  } else if (k === 'auction_chip') {
    disc(ctx, d.x, d.y, d.r * 1.9, cols.warn, 0.24 * pulse);
    const arm = d.r * 1.75;
    ctx.globalAlpha = 0.94 * pulse; ctx.fillStyle = cols.fg;
    ctx.fillRect(d.x - arm, d.y - 0.7, arm * 2, 1.4); ctx.fillRect(d.x - 0.7, d.y - arm, 1.4, arm * 2);
    disc(ctx, d.x, d.y, d.r * 0.56, cols.fg, 0.94 * pulse);
  } else if (k === 'b1_star') {
    const rot = t * 1.6 + d.phase, ringR = d.r * 1.32;
    disc(ctx, d.x, d.y, d.r * 2.05, cols.warn, 0.22 * pulse);
    ctx.globalAlpha = 0.94; ctx.strokeStyle = cols.warn; ctx.lineWidth = 1.9;
    ctx.beginPath(); ctx.arc(d.x, d.y, ringR, rot, rot + Math.PI * 0.67); ctx.stroke();
    ctx.beginPath(); ctx.arc(d.x, d.y, ringR, rot + Math.PI, rot + Math.PI * 1.67); ctx.stroke();
    disc(ctx, d.x, d.y, d.r * 0.96, cols.card, 0.92); ring(ctx, d.x, d.y, d.r * 0.96, cols.up, 0.96, 1.6);
    drawText(ctx, 'B1', d.x, d.y + 3.8, 'center', '900 11px monospace', cols.warn, 0.99);
  } else if (k === 'meteor') {
    if (d.trail?.length >= 2) drawTaperTrail(ctx, d.trail, cols.cyan, cols.fg, 4.6, 1);
    disc(ctx, d.x, d.y, d.r * 1.5, cols.cyan, 0.28);
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(Math.atan2(d.vy || 0, d.vx || 1));
    drawPts(ctx, [[d.r * 1.55, 0], [-d.r * 0.95, -d.r * 0.85], [-d.r * 0.35, 0], [-d.r * 0.95, d.r * 0.85]]);
    fillStroke(ctx, cols.cyan, 0.94, cols.fg, 0.98, 1.25); ctx.restore();
    drawText(ctx, 'B2', d.x, d.y - d.r - 7, 'center', '800 11px monospace', cols.cyan, 0.98, cols.bg);
  } else if (k === 'b3_star') {
    const flip = Math.sin(t * 5.2 + d.phase) >= 0;
    disc(ctx, d.x, d.y, d.r * 2.1, cols.accent, 0.24 * pulse);
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(t * 1.15 + d.phase);
    drawRegPoly(ctx, 6, d.r * 1.32); fillStroke(ctx, cols.card, 0.86, cols.accent, 0.96, 1.85);
    ctx.rotate(-t * 2.8 - d.phase * 1.5);
    drawRegPoly(ctx, 4, d.r * (0.68 + 0.14 * pulse)); fillStroke(ctx, flip ? cols.warn : cols.cyan, 0.42, flip ? cols.cyan : cols.warn, 0.92, 1.25);
    ctx.restore();
    drawText(ctx, 'B3', d.x, d.y + 3.8, 'center', '900 11px monospace', cols.fg, 0.99, cols.bg);
  } else if (k === 'bullstar' || k === 'fake_bull') {
    const rev = k === 'fake_bull' && d.revealed, hintGreen = k === 'fake_bull' && !rev && Math.sin(t * 10 + d.phase) > 0.72;
    const bodyCol = rev ? cols.down : cols.up;
    if (d.trail?.length >= 2) drawTaperTrail(ctx, d.trail, bodyCol, rev ? cols.fg : cols.warn, 5.2, 1.05);
    disc(ctx, d.x, d.y, d.r * 2.35, hintGreen ? cols.down : bodyCol, 0.32 * pulse);
    drawStarShape(ctx, d.x, d.y, d.r, k === 'fake_bull' && !rev ? Math.floor(t * 4) * 0.45 : t * 3.4 + d.phase, bodyCol, rev ? cols.fg : cols.warn);
    drawText(ctx, rev ? '炸板!' : hintGreen ? '松动?' : '涨停', d.x, d.y - d.r - 9, 'center', '800 13px sans-serif', rev ? cols.down : cols.warn, 0.98, cols.bg);
  } else if (k === 'leverage') {
    const hot = (d.mult || 3) >= 10, col = hot ? cols.up : cols.accent;
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(t * (hot ? 5 : 2.6) + d.phase);
    disc(ctx, 0, 0, d.r * 2.2, col, 0.28 * pulse);
    drawPts(ctx, [[0, -d.r * 1.65], [d.r * 1.25, 0], [0, d.r * 1.65], [-d.r * 1.25, 0]]);
    fillStroke(ctx, col, 0.92, hot ? cols.warn : cols.fg, 0.98, 1.6); ctx.restore();
    drawText(ctx, (d.mult || 3) + '×', d.x, d.y + 4.5, 'center', '900 12px monospace', cols.fg, 0.99, cols.bg);
  } else if (k === 'squeeze_pill') {
    disc(ctx, d.x, d.y, d.r * 2.0, cols.warn, 0.3 * pulse);
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(Math.sin(t * 4 + d.phase) * 0.35);
    drawEll(ctx, 0, 0, d.r * 1.4, d.r * 0.85); fillStroke(ctx, cols.warn, 0.94, cols.fg, 0.96, 1.4); ctx.restore();
    drawText(ctx, '💊轧空', d.x, d.y - d.r - 8, 'center', '800 13px sans-serif', cols.warn, 0.99, cols.bg);
  } else if (k === 'diban_star') {
    const flip = Math.sin(t * 14) > 0, col = flip ? cols.up : cols.down;
    disc(ctx, d.x, d.y, d.r * 2.4, col, 0.36); drawStarShape(ctx, d.x, d.y, d.r, t * 4.5, col, cols.warn);
    drawText(ctx, '地天?', d.x, d.y - d.r - 9, 'center', '900 13px sans-serif', flip ? cols.warn : cols.down, 0.99, cols.bg);
  } else if (k === 'limitdown' || k === 'limitdown_nuke') {
    const scared = !!d.scared, col = scared ? cols.cyan : cols.down, jx = scared ? Math.sin(t * 40 + d.phase) * 2.2 : 0;
    ctx.globalAlpha = 0.45; ctx.strokeStyle = col; ctx.lineWidth = 2.4;
    ctx.beginPath(); ctx.moveTo(d.x + jx, d.y); ctx.lineTo(d.x - d.vx * 0.1, d.y - d.vy * 0.1); ctx.stroke();
    drawPts(ctx, [[d.x + jx, d.y + d.r * 1.25], [d.x + jx - d.r * 0.95, d.y - d.r * 0.65], [d.x + jx, d.y - d.r * 0.25], [d.x + jx + d.r * 0.95, d.y - d.r * 0.65]]);
    fillStroke(ctx, col, 0.88, cols.fg, 0.96, 1.1);
    drawText(ctx, scared ? '空头!' : k === 'limitdown_nuke' ? '核' : '跌', d.x + jx, d.y - d.r - 8, 'center', '800 13px sans-serif', col, 0.98, cols.bg);
  } else if (k === 'st_bomb') {
    ctx.save(); ctx.translate(d.x, d.y);
    disc(ctx, 0, 0, d.r * 1.95, cols.warn, 0.28 * (0.65 + 0.35 * Math.sin(t * 14 + d.phase)));
    drawRegPoly(ctx, 8, (i) => (i % 2 === 0 ? d.r * 1.38 : d.r * 0.9), t * 1.5);
    fillStroke(ctx, cols.warn, 0.94, cols.up, 0.98, 1.8); ctx.restore();
    drawText(ctx, 'ST', d.x, d.y + 4.5, 'center', '900 12px monospace', cols.bg, 0.99);
  } else {
    const isRumor = k === 'rumor_rock', scared = !isRumor && !!d.scared, fillCol = scared ? cols.cyan : isRumor ? cols.down : cols.up;
    if (d.trail?.length >= 2) drawTaperTrail(ctx, d.trail, fillCol, cols.warn, 5.0, 0.72);
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(t * 3.5 + d.phase);
    drawRegPoly(ctx, 7, (i) => d.r * (i % 2 === 0 ? 1.08 : 0.76));
    fillStroke(ctx, fillCol, 0.62, cols.warn, 0.96, 1.7); ctx.restore();
    drawText(ctx, isRumor ? '减持' : scared ? '空' : '熊', d.x, d.y + 4.5, 'center', '800 13px sans-serif', cols.fg, 0.98, cols.bg);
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
