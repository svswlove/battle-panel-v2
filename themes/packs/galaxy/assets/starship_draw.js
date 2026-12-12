// 星河巡礼「星河巡航」战机与全量 A 股星体渲染层：单光环降噪 + 杠杆紫电/轧空流金拖尾 + 12类掉落物（零裸色、零 shadowBlur）

function drawText(ctx, text, x, y, align, font, fill, alpha, outlineCol) {
  if (typeof ctx.fillText !== 'function') return;
  ctx.globalAlpha = alpha;
  if (font) ctx.font = font;
  if (align) ctx.textAlign = align;
  if (outlineCol && typeof ctx.strokeText === 'function') {
    ctx.strokeStyle = outlineCol;
    ctx.lineWidth = 3.2;
    ctx.lineJoin = 'round';
    ctx.strokeText(text, x, y);
  }
  ctx.fillStyle = fill;
  ctx.fillText(text, x, y);
}

function drawEll(ctx, x, y, rx, ry) {
  ctx.beginPath();
  if (typeof ctx.ellipse === 'function') ctx.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2);
  else ctx.arc(x, y, (rx + ry) * 0.5, 0, Math.PI * 2);
}

function fuelColor(fuel, cols) {
  if (fuel <= 25) return cols.up;
  if (fuel <= 50) return cols.warn;
  return cols.cyan;
}

export function drawShipTrail(ctx, trail, tier, fever, cols, levMult = 1, squeezeT = 0) {
  if (!trail || trail.length < 2) return;
  const n = trail.length - 1;
  const outerCol = levMult >= 10 ? cols.up : (levMult >= 3 ? cols.accent : (squeezeT > 0 || fever > 0 ? cols.warn : (tier >= 2 ? cols.cyan : cols.accent)));
  const wingCol = squeezeT > 0 || fever > 0 ? cols.warn : (levMult >= 3 ? cols.accent : cols.cyan);
  ctx.lineCap = 'round';
  for (let i = 0; i < n; i += 1) {
    const a = trail[i], b = trail[i + 1], u = (i + 1) / n;
    const life = Math.max(0, 1 - a.age / a.ttl), k = u * life;
    if (k <= 0.02) continue;
    ctx.globalAlpha = k * (levMult >= 3 ? 0.36 : 0.28);
    ctx.strokeStyle = outerCol;
    ctx.lineWidth = 1.2 + u * (6.2 + tier * 1.4 + (levMult >= 3 ? 1.8 : 0));
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    ctx.globalAlpha = k * 0.78; ctx.strokeStyle = cols.fg;
    ctx.lineWidth = 0.45 + u * (2.1 + tier * 0.25);
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    if (tier >= 1 && a.lx != null && b.lx != null) {
      ctx.globalAlpha = k * 0.36; ctx.strokeStyle = wingCol; ctx.lineWidth = 0.4 + u * 1.35;
      ctx.beginPath();
      ctx.moveTo(a.lx, a.ly); ctx.lineTo(b.lx, b.ly);
      ctx.moveTo(a.rx, a.ry); ctx.lineTo(b.rx, b.ry);
      ctx.stroke();
    }
  }
}

export function drawShip(ctx, { x, y, angle, tier, mode, fever, lowFuel, fuel, shieldHp, t, dockAge = 0, cols, levMult = 1, squeezeT = 0, magnetR = 0, invulnT = 0, driveStance = null }) {
  const fg = cols.fg, acc = cols.accent, cyan = cols.cyan, warn = cols.warn, up = cols.up, card = cols.card;
  const pulse = 0.5 + 0.5 * Math.sin(t * 7);
  let drawX = x, drawY = y, drawAng = angle, drawScale = 1, rev = 0;

  if (mode === 'docked') {
    rev = Math.pow(0.5 + 0.5 * Math.sin(t * 2.8), 2);
    const pop = dockAge < 0.45 ? (dockAge / 0.45) : 1;
    drawScale = pop < 1 ? (0.55 + Math.sin(pop * Math.PI * 0.72) * 0.55) : 1;
    drawAng = angle + Math.sin(t * 2.6) * 0.16 + Math.sin(t * 6.5) * 0.04;
    const lunge = 2.5 + rev * 5.2, vib = Math.sin(t * 36) * (0.45 + rev * 0.95);
    const ca = Math.cos(drawAng), sa = Math.sin(drawAng);
    drawX = x + ca * lunge - sa * vib; drawY = y + sa * lunge + ca * vib;
    for (let k = 0; k < 2; k += 1) {
      const rp = (t * 0.85 + k * 0.5) % 1;
      ctx.globalAlpha = (1 - rp) * (0.34 + rev * 0.24);
      ctx.strokeStyle = k === 0 ? cyan : warn; ctx.lineWidth = 1.4 - rp * 0.7;
      ctx.beginPath(); ctx.arc(x, y, 14 + rp * 24, 0, Math.PI * 2); ctx.stroke();
    }
    if (dockAge < 0.45) {
      const fp = dockAge / 0.45;
      ctx.globalAlpha = (1 - fp) * 0.78; ctx.strokeStyle = warn; ctx.lineWidth = 2.2 * (1 - fp) + 0.4;
      ctx.beginPath(); ctx.arc(x, y, 8 + fp * 42, 0, Math.PI * 2); ctx.stroke();
    }
    ctx.save(); ctx.translate(drawX, drawY); ctx.rotate(drawAng);
    for (let c = 0; c < 2; c += 1) {
      const cp = (t * 2.1 + c * 0.45) % 1, cx = 22 + cp * 13;
      ctx.globalAlpha = Math.sin(cp * Math.PI) * 0.88; ctx.strokeStyle = c === 0 ? warn : cyan; ctx.lineWidth = 1.6;
      ctx.beginPath(); ctx.moveTo(cx - 4, -4.5); ctx.lineTo(cx, 0); ctx.lineTo(cx - 4, 4.5); ctx.stroke();
    }
    for (let s = 0; s < 5; s += 1) {
      const sp = (t * (2.6 + s * 0.35) + s * 0.21) % 1;
      const sx = -11 - sp * (16 + rev * 14), sy = Math.sin(s * 7.3 + t * 14) * (2.2 + sp * 5.2);
      ctx.globalAlpha = (1 - sp) * (0.55 + rev * 0.4); ctx.fillStyle = s % 2 === 0 ? warn : cyan;
      ctx.beginPath(); ctx.arc(sx, sy, Math.max(0.7, (1 - sp) * 1.9), 0, Math.PI * 2); ctx.fill();
    }
    ctx.restore();
    drawText(ctx, '✦ 引擎预热就绪 · 轻移鼠标立刻起飞', x, y + 40, 'center', '700 13px sans-serif', fg, 0.85 + pulse * 0.15, cols.bg);
  }

  // 单光环视觉优先级：杠杆频闪 > 轧空金环 > 无敌/护盾 > 磁吸虚线
  if (mode === 'cruising') {
    if (levMult >= 3) {
      const hot = levMult >= 10;
      const flash = hot ? (0.45 + 0.5 * Math.abs(Math.sin(t * 18))) : (0.45 + pulse * 0.28);
      ctx.globalAlpha = flash; ctx.strokeStyle = hot ? up : acc; ctx.lineWidth = hot ? 2.4 : 1.9;
      ctx.beginPath(); ctx.arc(x, y, 24 + pulse * 4, 0, Math.PI * 2); ctx.stroke();
    } else if (squeezeT > 0 || fever > 0) {
      ctx.globalAlpha = 0.42 + pulse * 0.3; ctx.strokeStyle = warn; ctx.lineWidth = 2.1;
      ctx.beginPath(); ctx.arc(x, y, 25 + pulse * 4, 0, Math.PI * 2); ctx.stroke();
    } else if (invulnT > 0 || shieldHp > 0) {
      ctx.globalAlpha = 0.54 + pulse * 0.24; ctx.strokeStyle = cyan; ctx.lineWidth = 1.8;
      ctx.beginPath(); ctx.arc(x, y, 22, 0, Math.PI * 2); ctx.stroke();
    } else if (magnetR > 0) {
      ctx.save();
      if (typeof ctx.setLineDash === 'function') ctx.setLineDash([5, 7]);
      ctx.globalAlpha = 0.11 + pulse * 0.05; ctx.strokeStyle = tier >= 3 ? warn : cyan; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(x, y, magnetR, 0, Math.PI * 2); ctx.stroke();
      if (typeof ctx.setLineDash === 'function') ctx.setLineDash([]);
      ctx.restore();
    }
  }

  ctx.save();
  ctx.translate(drawX, drawY); ctx.rotate(drawAng);
  if (drawScale !== 1 && typeof ctx.scale === 'function') ctx.scale(drawScale, drawScale);
  ctx.globalAlpha = 0.16 + pulse * 0.06;
  ctx.fillStyle = levMult >= 10 ? up : (squeezeT > 0 || fever > 0 ? warn : (tier >= 2 ? cyan : acc));
  drawEll(ctx, 1, 0, 18 + tier * 2.5, 10 + tier * 2.2); ctx.fill();

  const stanceMul = driveStance && driveStance.mode === 'lurk' ? 0.55 : (driveStance && driveStance.mode === 'rush' ? 1.55 : 1);
  const flameLen = (mode === 'docked' ? (10 + rev * 13) : ((12 + tier * 2.8) * stanceMul)) + Math.sin(t * 28) * (mode === 'cruising' && stanceMul < 1 ? 1.4 : 3);
  ctx.globalAlpha = lowFuel ? (0.45 + 0.4 * Math.sin(t * 24)) : 0.78;
  ctx.fillStyle = lowFuel ? up : (squeezeT > 0 || fever > 0 ? warn : cyan);
  ctx.beginPath(); ctx.moveTo(-7, -3.5); ctx.lineTo(-7 - flameLen, 0); ctx.lineTo(-7, 3.5); ctx.closePath(); ctx.fill();
  ctx.globalAlpha = 0.92; ctx.fillStyle = mode === 'docked' ? warn : fg;
  ctx.beginPath(); ctx.moveTo(-7, -1.6); ctx.lineTo(-7 - flameLen * 0.56, 0); ctx.lineTo(-7, 1.6); ctx.closePath(); ctx.fill();
  if (tier >= 1) {
    ctx.globalAlpha = 0.62; ctx.fillStyle = acc;
    ctx.beginPath(); ctx.moveTo(-6, -8.5); ctx.lineTo(-6 - flameLen * 0.65, -7); ctx.lineTo(-6, -5.5); ctx.closePath(); ctx.fill();
    ctx.beginPath(); ctx.moveTo(-6, 5.5); ctx.lineTo(-6 - flameLen * 0.65, 7); ctx.lineTo(-6, 8.5); ctx.closePath(); ctx.fill();
  }

  const trimCol = tier === 3 ? warn : (tier === 2 ? cyan : acc);
  ctx.beginPath();
  if (tier === 0) {
    ctx.moveTo(16, 0); ctx.lineTo(2, -4.5); ctx.lineTo(-8, -9.5); ctx.lineTo(-4.5, -2.5);
    ctx.lineTo(-7.5, 0); ctx.lineTo(-4.5, 2.5); ctx.lineTo(-8, 9.5); ctx.lineTo(2, 4.5);
  } else if (tier === 1) {
    ctx.moveTo(18, 0); ctx.lineTo(4, -5); ctx.lineTo(-9, -13); ctx.lineTo(-5, -3.5);
    ctx.lineTo(-8.5, 0); ctx.lineTo(-5, 3.5); ctx.lineTo(-9, 13); ctx.lineTo(4, 5);
  } else if (tier === 2) {
    ctx.moveTo(20, 0); ctx.lineTo(6, -5.5); ctx.lineTo(-3, -16); ctx.lineTo(-10.5, -11.5);
    ctx.lineTo(-5.5, -3.8); ctx.lineTo(-9.5, 0); ctx.lineTo(-5.5, 3.8); ctx.lineTo(-10.5, 11.5);
    ctx.lineTo(-3, 16); ctx.lineTo(6, 5.5);
  } else {
    ctx.moveTo(23, 0); ctx.lineTo(8, -6); ctx.lineTo(2, -18); ctx.lineTo(-9.5, -15);
    ctx.lineTo(-6.5, -5.2); ctx.lineTo(-11.5, 0); ctx.lineTo(-6.5, 5.2); ctx.lineTo(-9.5, 15);
    ctx.lineTo(2, 18); ctx.lineTo(8, 6);
  }
  ctx.closePath();
  ctx.globalAlpha = 0.88; ctx.fillStyle = card; ctx.fill();
  ctx.globalAlpha = 0.42; ctx.fillStyle = trimCol; ctx.fill();
  ctx.globalAlpha = 0.96; ctx.strokeStyle = fg; ctx.lineWidth = 1.35; ctx.stroke();
  ctx.globalAlpha = 0.85; ctx.strokeStyle = trimCol; ctx.lineWidth = 1.1;
  ctx.beginPath(); ctx.moveTo(13 + tier * 2, 0); ctx.lineTo(-5, 0);
  if (tier >= 2) { ctx.moveTo(7, -6); ctx.lineTo(-4, -14); ctx.moveTo(7, 6); ctx.lineTo(-4, 14); }
  ctx.stroke();
  ctx.globalAlpha = 0.92; ctx.fillStyle = squeezeT > 0 || fever > 0 ? warn : cyan;
  drawEll(ctx, 5, 0, 4.4 + tier * 0.45, 2.2 + tier * 0.2); ctx.fill();
  ctx.globalAlpha = 0.95; ctx.fillStyle = fg;
  drawEll(ctx, 6.4, -0.7, 1.8, 0.75); ctx.fill();
  ctx.restore();

  if (mode === 'cruising') {
    const bw = 42, bh = 4.5, bx = x - bw * 0.5, by = y + 24;
    const ratio = Math.max(0, Math.min(1, fuel / 100));
    const blink = lowFuel ? (0.45 + 0.55 * Math.abs(Math.sin(t * 11))) : 0.94;
    ctx.globalAlpha = 0.48; ctx.fillStyle = card; ctx.fillRect(bx, by, bw, bh);
    ctx.globalAlpha = blink; ctx.fillStyle = fuelColor(fuel, cols); ctx.fillRect(bx, by, bw * ratio, bh);
  }
}

function drawTaperTrail(ctx, pts, outerCol, coreCol, maxW, alphaScale) {
  if (!pts || pts.length < 2) return;
  const n = pts.length - 1;
  ctx.lineCap = 'round';
  for (let i = 0; i < n; i += 1) {
    const a = pts[i], b = pts[i + 1], u = (i + 1) / n;
    ctx.globalAlpha = u * 0.34 * alphaScale; ctx.strokeStyle = outerCol; ctx.lineWidth = 0.7 + u * maxW;
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    ctx.globalAlpha = u * 0.82 * alphaScale; ctx.strokeStyle = coreCol; ctx.lineWidth = 0.35 + u * (maxW * 0.36);
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
  }
}

function drawStarShape(ctx, x, y, r, rot, fillCol, coreCol) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot);
  ctx.globalAlpha = 0.96; ctx.fillStyle = fillCol;
  for (let i = 0; i < 4; i += 1) {
    ctx.rotate(Math.PI * 0.25);
    ctx.beginPath(); ctx.moveTo(0, -r * 1.85); ctx.lineTo(2.1, 0); ctx.lineTo(0, r * 1.85); ctx.lineTo(-2.1, 0); ctx.closePath(); ctx.fill();
  }
  ctx.fillStyle = coreCol; ctx.beginPath(); ctx.arc(0, 0, r * 0.52, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
}

function drawPoly(ctx, sides, r) {
  ctx.beginPath();
  for (let i = 0; i < sides; i += 1) {
    const a = (Math.PI * 2 * i) / sides;
    const px = Math.cos(a) * r, py = Math.sin(a) * r;
    if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
  }
  ctx.closePath();
}

export function drawDrop(ctx, d, t, cols) {
  const pulse = 0.72 + 0.28 * Math.sin(t * 6 + d.phase);
  const k = d.kind;
  if (k === 'stardust') {
    ctx.globalAlpha = 0.2 * pulse; ctx.fillStyle = cols.accent;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 1.85, 0, Math.PI * 2); ctx.fill();
    const bw = d.r * 1.35, bh = d.r * 0.92, pin = d.r * 1.85;
    ctx.globalAlpha = 0.94 * pulse; ctx.fillStyle = cols.fg;
    ctx.fillRect(d.x - bw * 0.5, d.y - bh * 0.5, bw, bh);
    ctx.globalAlpha = 0.96 * pulse; ctx.fillStyle = cols.cyan;
    ctx.fillRect(d.x - 0.75, d.y - pin, 1.5, pin * 2);
    return;
  }
  if (k === 'auction_chip') {
    ctx.globalAlpha = 0.24 * pulse; ctx.fillStyle = cols.warn;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 1.9, 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = 0.94 * pulse; ctx.fillStyle = cols.fg;
    const arm = d.r * 1.75;
    ctx.fillRect(d.x - arm, d.y - 0.7, arm * 2, 1.4);
    ctx.fillRect(d.x - 0.7, d.y - arm, 1.4, arm * 2);
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 0.56, 0, Math.PI * 2); ctx.fill();
    return;
  }
  if (k === 'b1_star') {
    const rot = t * 1.6 + d.phase, ringR = d.r * 1.32;
    ctx.globalAlpha = 0.22 * pulse; ctx.fillStyle = cols.warn;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 2.05, 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = 0.94; ctx.strokeStyle = cols.warn; ctx.lineWidth = 1.9;
    ctx.beginPath(); ctx.arc(d.x, d.y, ringR, rot, rot + Math.PI * 0.67); ctx.stroke();
    ctx.beginPath(); ctx.arc(d.x, d.y, ringR, rot + Math.PI, rot + Math.PI * 1.67); ctx.stroke();
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 0.96, 0, Math.PI * 2);
    ctx.globalAlpha = 0.92; ctx.fillStyle = cols.card; ctx.fill();
    ctx.globalAlpha = 0.96; ctx.strokeStyle = cols.up; ctx.lineWidth = 1.6; ctx.stroke();
    drawText(ctx, 'B1', d.x, d.y + 3.8, 'center', '900 11px monospace', cols.warn, 0.99);
    return;
  }
  if (k === 'meteor') {
    if (d.trail && d.trail.length >= 2) drawTaperTrail(ctx, d.trail, cols.cyan, cols.fg, 4.6, 1);
    ctx.globalAlpha = 0.28; ctx.fillStyle = cols.cyan;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 1.5, 0, Math.PI * 2); ctx.fill();
    const ang = Math.atan2(d.vy || 0, d.vx || 1);
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(ang);
    ctx.beginPath();
    ctx.moveTo(d.r * 1.55, 0); ctx.lineTo(-d.r * 0.95, -d.r * 0.85);
    ctx.lineTo(-d.r * 0.35, 0); ctx.lineTo(-d.r * 0.95, d.r * 0.85); ctx.closePath();
    ctx.globalAlpha = 0.94; ctx.fillStyle = cols.cyan; ctx.fill();
    ctx.globalAlpha = 0.98; ctx.strokeStyle = cols.fg; ctx.lineWidth = 1.25; ctx.stroke();
    ctx.restore();
    drawText(ctx, 'B2', d.x, d.y - d.r - 7, 'center', '800 11px monospace', cols.cyan, 0.98, cols.bg);
    return;
  }
  if (k === 'b3_star') {
    const flip = Math.sin(t * 5.2 + d.phase) >= 0;
    ctx.globalAlpha = 0.24 * pulse; ctx.fillStyle = cols.accent;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 2.1, 0, Math.PI * 2); ctx.fill();
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(t * 1.15 + d.phase);
    drawPoly(ctx, 6, d.r * 1.32);
    ctx.globalAlpha = 0.86; ctx.fillStyle = cols.card; ctx.fill();
    ctx.globalAlpha = 0.96; ctx.strokeStyle = cols.accent; ctx.lineWidth = 1.85; ctx.stroke();
    ctx.rotate(-t * 2.8 - d.phase * 1.5);
    drawPoly(ctx, 4, d.r * (0.68 + 0.14 * pulse));
    ctx.globalAlpha = 0.42; ctx.fillStyle = flip ? cols.warn : cols.cyan; ctx.fill();
    ctx.globalAlpha = 0.92; ctx.strokeStyle = flip ? cols.cyan : cols.warn; ctx.lineWidth = 1.25; ctx.stroke();
    ctx.restore();
    drawText(ctx, 'B3', d.x, d.y + 3.8, 'center', '900 11px monospace', cols.fg, 0.99, cols.bg);
    return;
  }
  if (k === 'bullstar' || k === 'fake_bull') {
    const rev = k === 'fake_bull' && d.revealed;
    const hintGreen = k === 'fake_bull' && !rev && Math.sin(t * 10 + d.phase) > 0.72;
    const bodyCol = rev ? cols.down : cols.up;
    if (d.trail && d.trail.length >= 2) drawTaperTrail(ctx, d.trail, bodyCol, rev ? cols.fg : cols.warn, 5.2, 1.05);
    ctx.globalAlpha = 0.32 * pulse; ctx.fillStyle = hintGreen ? cols.down : bodyCol;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 2.35, 0, Math.PI * 2); ctx.fill();
    const rot = k === 'fake_bull' && !rev ? Math.floor(t * 4) * 0.45 : (t * 3.4 + d.phase);
    drawStarShape(ctx, d.x, d.y, d.r, rot, bodyCol, rev ? cols.fg : cols.warn);
    const lbl = rev ? '炸板!' : (hintGreen ? '松动?' : '涨停');
    drawText(ctx, lbl, d.x, d.y - d.r - 9, 'center', '800 13px sans-serif', rev ? cols.down : cols.warn, 0.98, cols.bg);
    return;
  }
  if (k === 'leverage') {
    const hot = (d.mult || 3) >= 10, col = hot ? cols.up : cols.accent;
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(t * (hot ? 5 : 2.6) + d.phase);
    ctx.globalAlpha = 0.28 * pulse; ctx.fillStyle = col;
    ctx.beginPath(); ctx.arc(0, 0, d.r * 2.2, 0, Math.PI * 2); ctx.fill();
    ctx.beginPath(); ctx.moveTo(0, -d.r * 1.65); ctx.lineTo(d.r * 1.25, 0); ctx.lineTo(0, d.r * 1.65); ctx.lineTo(-d.r * 1.25, 0); ctx.closePath();
    ctx.globalAlpha = 0.92; ctx.fillStyle = col; ctx.fill();
    ctx.globalAlpha = 0.98; ctx.strokeStyle = hot ? cols.warn : cols.fg; ctx.lineWidth = 1.6; ctx.stroke();
    ctx.restore();
    drawText(ctx, (d.mult || 3) + '×', d.x, d.y + 4.5, 'center', '900 12px monospace', cols.fg, 0.99, cols.bg);
    return;
  }
  if (k === 'squeeze_pill') {
    ctx.globalAlpha = 0.3 * pulse; ctx.fillStyle = cols.warn;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 2.0, 0, Math.PI * 2); ctx.fill();
    ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(Math.sin(t * 4 + d.phase) * 0.35);
    ctx.globalAlpha = 0.94; ctx.fillStyle = cols.warn; drawEll(ctx, 0, 0, d.r * 1.4, d.r * 0.85); ctx.fill();
    ctx.globalAlpha = 0.96; ctx.strokeStyle = cols.fg; ctx.lineWidth = 1.4; ctx.stroke();
    ctx.restore();
    drawText(ctx, '💊轧空', d.x, d.y - d.r - 8, 'center', '800 13px sans-serif', cols.warn, 0.99, cols.bg);
    return;
  }
  if (k === 'diban_star') {
    const flip = Math.sin(t * 14) > 0, col = flip ? cols.up : cols.down;
    ctx.globalAlpha = 0.36; ctx.fillStyle = col;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.r * 2.4, 0, Math.PI * 2); ctx.fill();
    drawStarShape(ctx, d.x, d.y, d.r, t * 4.5, col, cols.warn);
    drawText(ctx, '地天?', d.x, d.y - d.r - 9, 'center', '900 13px sans-serif', flip ? cols.warn : cols.down, 0.99, cols.bg);
    return;
  }
  if (k === 'limitdown' || k === 'limitdown_nuke') {
    const scared = !!d.scared, col = scared ? cols.cyan : cols.down;
    const jx = scared ? Math.sin(t * 40 + d.phase) * 2.2 : 0;
    ctx.globalAlpha = 0.45; ctx.strokeStyle = col; ctx.lineWidth = 2.4;
    ctx.beginPath(); ctx.moveTo(d.x + jx, d.y); ctx.lineTo(d.x - d.vx * 0.1, d.y - d.vy * 0.1); ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(d.x + jx, d.y + d.r * 1.25); ctx.lineTo(d.x + jx - d.r * 0.95, d.y - d.r * 0.65);
    ctx.lineTo(d.x + jx, d.y - d.r * 0.25); ctx.lineTo(d.x + jx + d.r * 0.95, d.y - d.r * 0.65); ctx.closePath();
    ctx.globalAlpha = 0.88; ctx.fillStyle = col; ctx.fill();
    ctx.globalAlpha = 0.96; ctx.strokeStyle = cols.fg; ctx.lineWidth = 1.1; ctx.stroke();
    const lbl = scared ? '空头!' : (k === 'limitdown_nuke' ? '核' : '跌');
    drawText(ctx, lbl, d.x + jx, d.y - d.r - 8, 'center', '800 13px sans-serif', col, 0.98, cols.bg);
    return;
  }
  if (k === 'st_bomb') {
    const flash = 0.65 + 0.35 * Math.sin(t * 14 + d.phase);
    ctx.save(); ctx.translate(d.x, d.y);
    ctx.globalAlpha = 0.28 * flash; ctx.fillStyle = cols.warn;
    ctx.beginPath(); ctx.arc(0, 0, d.r * 1.95, 0, Math.PI * 2); ctx.fill();
    ctx.beginPath();
    for (let i = 0; i < 8; i += 1) {
      const a = (Math.PI * 2 * i) / 8 + t * 1.5, rr = i % 2 === 0 ? d.r * 1.38 : d.r * 0.9;
      if (i === 0) ctx.moveTo(Math.cos(a) * rr, Math.sin(a) * rr); else ctx.lineTo(Math.cos(a) * rr, Math.sin(a) * rr);
    }
    ctx.closePath();
    ctx.globalAlpha = 0.94; ctx.fillStyle = cols.warn; ctx.fill();
    ctx.globalAlpha = 0.98; ctx.strokeStyle = cols.up; ctx.lineWidth = 1.8; ctx.stroke();
    ctx.restore();
    drawText(ctx, 'ST', d.x, d.y + 4.5, 'center', '900 12px monospace', cols.bg, 0.99);
    return;
  }
  // 熊市陨石 & 减持/辟谣巨石
  const isRumor = k === 'rumor_rock', scared = !isRumor && !!d.scared;
  const fillCol = scared ? cols.cyan : (isRumor ? cols.down : cols.up);
  if (d.trail && d.trail.length >= 2) drawTaperTrail(ctx, d.trail, fillCol, cols.warn, 5.0, 0.72);
  ctx.save(); ctx.translate(d.x, d.y); ctx.rotate(t * 3.5 + d.phase);
  ctx.beginPath();
  for (let i = 0; i < 7; i += 1) {
    const a = (Math.PI * 2 * i) / 7, rr = d.r * (i % 2 === 0 ? 1.08 : 0.76);
    if (i === 0) ctx.moveTo(Math.cos(a) * rr, Math.sin(a) * rr); else ctx.lineTo(Math.cos(a) * rr, Math.sin(a) * rr);
  }
  ctx.closePath();
  ctx.globalAlpha = 0.62; ctx.fillStyle = fillCol; ctx.fill();
  ctx.globalAlpha = 0.96; ctx.strokeStyle = cols.warn; ctx.lineWidth = 1.7; ctx.stroke();
  ctx.restore();
  drawText(ctx, isRumor ? '减持' : (scared ? '空' : '熊'), d.x, d.y + 4.5, 'center', '800 13px sans-serif', cols.fg, 0.98, cols.bg);
}

export function drawDestructFx(ctx, list, cols) {
  for (let i = 0; i < list.length; i += 1) {
    const fx = list[i], p = fx.age / fx.ttl, life = Math.max(0, 1 - p), ease = 1 - Math.pow(1 - p, 3);
    if (fx.wave) {
      ctx.globalAlpha = life * 0.85; ctx.strokeStyle = cols.cyan; ctx.lineWidth = 2.6 * life + 0.6;
      ctx.beginPath(); ctx.arc(fx.x, fx.y, 18 + 115 * ease, 0, Math.PI * 2); ctx.stroke();
      continue;
    }
    if (!fx.quiet) {
      ctx.globalAlpha = life * 0.72; ctx.strokeStyle = cols.up; ctx.lineWidth = 2.2 * life + 0.5;
      ctx.beginPath(); ctx.arc(fx.x, fx.y, 10 + 72 * ease, 0, Math.PI * 2); ctx.stroke();
      ctx.globalAlpha = life * 0.5; ctx.strokeStyle = cols.warn; ctx.lineWidth = 1.4 * life + 0.4;
      ctx.beginPath(); ctx.arc(fx.x, fx.y, 6 + 48 * ease, 0, Math.PI * 2); ctx.stroke();
    }
    for (let k = 0; k < fx.shards.length; k += 1) {
      const sh = fx.shards[k];
      ctx.globalAlpha = life * (fx.quiet ? 0.55 : 0.92); ctx.fillStyle = sh.col;
      ctx.beginPath(); ctx.arc(sh.x, sh.y, Math.max(0.8, sh.r * life), 0, Math.PI * 2); ctx.fill();
    }
  }
}
