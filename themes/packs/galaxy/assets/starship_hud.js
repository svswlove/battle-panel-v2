// 星河巡礼「星河巡航」高对比大字 HUD 与场景浮层渲染（零裸色、零 shadowBlur）
const setDash = (ctx, pat) => { if (typeof ctx.setLineDash === 'function') ctx.setLineDash(pat); };
const fuelColor = (fuel, cols) => (fuel <= 25 ? cols.up : fuel <= 50 ? cols.warn : cols.cyan);
const ring = (ctx, x, y, r, col, a, lw, s0 = 0, s1 = Math.PI * 2) => { ctx.globalAlpha = a; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); ctx.arc(x, y, r, s0, s1); ctx.stroke(); };

function rrect(ctx, x, y, w, h, r) {
  const rad = Math.max(0, Math.min(r, w * 0.5, h * 0.5));
  ctx.beginPath();
  ctx.moveTo(x + rad, y); ctx.lineTo(x + w - rad, y); ctx.lineTo(x + w, y + rad); ctx.lineTo(x + w, y + h - rad);
  ctx.lineTo(x + w - rad, y + h); ctx.lineTo(x + rad, y + h); ctx.lineTo(x, y + h - rad); ctx.lineTo(x, y + rad);
  ctx.closePath();
}

function panel(ctx, x, y, w, h, r, fill, fillA, stroke, strokeA, lw = 1.5) {
  rrect(ctx, x, y, w, h, r);
  ctx.globalAlpha = fillA; ctx.fillStyle = fill; ctx.fill();
  if (stroke) { ctx.globalAlpha = strokeA; ctx.strokeStyle = stroke; ctx.lineWidth = lw; ctx.stroke(); }
}

function drawText(ctx, text, x, y, align, font, fill, alpha, outlineCol, outlineW) {
  if (typeof ctx.fillText !== 'function') return;
  ctx.globalAlpha = alpha;
  if (font) ctx.font = font;
  if (align) ctx.textAlign = align;
  if (outlineCol && typeof ctx.strokeText === 'function') { ctx.strokeStyle = outlineCol; ctx.lineWidth = outlineW || 3.4; ctx.lineJoin = 'round'; ctx.strokeText(text, x, y); }
  ctx.fillStyle = fill; ctx.fillText(text, x, y);
}

export function drawCardShields(ctx, shields, t, cols, phase) {
  if (!shields?.length) return;
  const pulse = 0.5 + 0.5 * Math.sin(t * 8.5), isDrain = phase === 'drain';
  for (const s of shields) {
    const tele = !isDrain && s.teleWarn > 0;
    const borderCol = isDrain ? (pulse > 0.45 ? cols.up : cols.warn) : tele ? cols.warn : cols.cyan;
    if (tele && s.nextX != null) {
      ctx.save(); setDash(ctx, [6, 5]);
      ctx.globalAlpha = 0.65; ctx.strokeStyle = cols.cyan; ctx.lineWidth = 1.6;
      ctx.beginPath(); ctx.moveTo(s.x + s.w * 0.5, s.y + s.h * 0.5); ctx.lineTo(s.nextX + s.w * 0.5, s.nextY + s.h * 0.5); ctx.stroke();
      rrect(ctx, s.nextX, s.nextY, s.w, s.h, 12); ctx.globalAlpha = 0.55 + pulse * 0.35; ctx.stroke();
      setDash(ctx, []); ctx.restore();
      drawText(ctx, '⇢ 村委会瞬移落点', s.nextX + s.w * 0.5, s.nextY + 22, 'center', '700 13px sans-serif', cols.cyan, 0.96, cols.bg);
    }
    panel(ctx, s.x, s.y, s.w, s.h, 12, borderCol, (isDrain ? 0.14 : 0.11) + pulse * (isDrain ? 0.08 : 0.06), borderCol, tele ? 0.5 + Math.abs(Math.sin(t * 22)) * 0.48 : 0.76 + pulse * 0.24, isDrain ? 2.8 : 2.4);
    if (s.flashT > 0) { const p = 1 - s.flashT / 0.45; ring(ctx, s.x + s.w * 0.5, s.y + s.h * 0.5, Math.max(s.w, s.h) * (0.4 + p * 0.45), cols.cyan, (1 - p) * 0.72, 2); }
    const label = isDrain ? '⚠️ 村委会撤退 · 快出去!' : tele ? '⚡ 村委会即将瞬移!' : phase === 'warn' ? '🏛️ 村委会充能中' : '🏛️ 村委会（护盘股）';
    const pillW = Math.max(156, Math.min(isDrain ? 196 : 164, s.w - 12));
    panel(ctx, s.x + 6, s.y + 6, pillW, 24, 11, cols.card, 0.92, borderCol, 0.95, 1.2);
    drawText(ctx, label, s.x + 6 + pillW * 0.5, s.y + 22, 'center', '700 12px sans-serif', borderCol, 0.99);
  }
}

export function drawBhFarmFx(ctx, farm, sx, sy, t, cols) {
  if (!farm?.active) return;
  const danger = farm.suck >= 0.6, col = danger ? cols.up : cols.warn, gaugeR = Math.max(26, farm.r + 14);
  ctx.globalAlpha = 0.58; ctx.strokeStyle = col; ctx.lineWidth = 2.4;
  ctx.beginPath(); ctx.moveTo(farm.x, farm.y); ctx.lineTo(sx, sy); ctx.stroke();
  for (let i = 0; i < 3; i += 1) {
    const p = (t * 2.2 + i * 0.33) % 1;
    ctx.globalAlpha = 0.95; ctx.fillStyle = i % 2 === 0 ? cols.warn : cols.up;
    ctx.beginPath(); ctx.arc(farm.x + (sx - farm.x) * p, farm.y + (sy - farm.y) * p, 2.8, 0, Math.PI * 2); ctx.fill();
  }
  ring(ctx, farm.x, farm.y, gaugeR, cols.fg, 0.32, 3.2);
  ring(ctx, farm.x, farm.y, gaugeR, col, danger ? 0.68 + 0.32 * Math.abs(Math.sin(t * 14)) : 0.95, 3.5, -Math.PI * 0.5, -Math.PI * 0.5 + Math.min(1, farm.suck) * Math.PI * 2);
  drawText(ctx, danger ? '⚠️ ' + farm.name + ' 吸力过载 · 快撤!' : '💰 ' + farm.name + ' 吸金 ' + Math.round(farm.suck * 100) + '%', farm.x, farm.y - gaugeR - 12, 'center', '700 13px sans-serif', col, 0.98, cols.bg);
}

export function drawRogueBlackHole(ctx, bh, t, cols) {
  if (!bh) return;
  ctx.save(); setDash(ctx, [6, 6]);
  ring(ctx, bh.x, bh.y, bh.pullR, cols.up, 0.28 + (0.5 + 0.5 * Math.sin(t * 5.5)) * 0.16, 1.5);
  setDash(ctx, []); ctx.translate(bh.x, bh.y); ctx.rotate(t * 2.6);
  [cols.warn, cols.accent, cols.up].forEach((c, i) => { ctx.rotate((Math.PI * 2) / 3); ring(ctx, 0, 0, bh.killR + 14 + i * 7, c, 0.62, 2.4, 0, Math.PI * 1.15); });
  ctx.beginPath(); ctx.arc(0, 0, bh.killR, 0, Math.PI * 2);
  ctx.globalAlpha = 0.96; ctx.fillStyle = cols.bg; ctx.fill(); ctx.strokeStyle = cols.fg; ctx.lineWidth = 1.7; ctx.stroke();
  ctx.restore();
  drawText(ctx, '🕳️ ' + (bh.name || '吸金黑洞') + '（停圈吸金·吸入爆仓）', bh.x, bh.y - bh.killR - 22, 'center', '700 13px sans-serif', cols.warn, 0.98, cols.bg);
}

export function drawFanBand(ctx, band, t, cols) {
  if (!band?.active) return;
  const dx = band.x2 - band.x1, dy = band.y2 - band.y1, len = Math.hypot(dx, dy) || 1;
  const hw = band.halfW || 34, nx = (-dy / len) * hw, ny = (dx / len) * hw;
  const col = band.tailGreen ? cols.down : cols.cyan, pulse = 0.5 + 0.5 * Math.sin(t * (band.tailGreen ? 16 : 6));
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(band.x1 + nx, band.y1 + ny); ctx.lineTo(band.x2 + nx, band.y2 + ny);
  ctx.lineTo(band.x2 - nx, band.y2 - ny); ctx.lineTo(band.x1 - nx, band.y1 - ny); ctx.closePath();
  ctx.globalAlpha = band.tailGreen ? 0.11 + pulse * 0.08 : 0.08; ctx.fillStyle = col; ctx.fill();
  setDash(ctx, [8, 8]);
  ctx.globalAlpha = band.tailGreen ? 0.62 + pulse * 0.35 : 0.42; ctx.strokeStyle = col; ctx.lineWidth = band.tailGreen ? 2.0 : 1.4;
  ctx.beginPath(); ctx.moveTo(band.x1 + nx, band.y1 + ny); ctx.lineTo(band.x2 + nx, band.y2 + ny); ctx.moveTo(band.x1 - nx, band.y1 - ny); ctx.lineTo(band.x2 - nx, band.y2 - ny); ctx.stroke();
  setDash(ctx, []); ctx.restore();
  drawText(ctx, band.tailGreen ? '⚠️ ' + band.theme + ' 退潮切仓!' : '🌀 风口: ' + band.theme + ' ×1.25', (band.x1 + band.x2) * 0.5, (band.y1 + band.y2) * 0.5 - hw - 8, 'center', '700 13px sans-serif', col, 0.95, cols.bg);
}

export function drawSeatGates(ctx, gates, t, cols) {
  if (!gates?.items?.length) return;
  const life = Math.max(0, 1 - gates.age / Math.max(0.1, gates.ttl)), pulse = 0.5 + 0.5 * Math.sin(t * 9);
  gates.items.forEach((g, i) => {
    const col = i === 0 ? cols.warn : cols.cyan, gw = g.w + 22, gh = g.h + 10, gx = g.x - 11, gy = g.y - 5;
    panel(ctx, gx, gy, gw, gh, 12, cols.card, 0.92, col, 0.78 + pulse * 0.22, 2.0);
    drawText(ctx, '🚪 ' + g.name, gx + gw * 0.5, gy + 22, 'center', '700 13px sans-serif', col, 0.99);
    drawText(ctx, g.desc, gx + gw * 0.5, gy + 42, 'center', '600 11px sans-serif', cols.fg, 0.92);
    ctx.globalAlpha = 0.85; ctx.fillStyle = col; ctx.fillRect(gx + 10, gy + gh - 6, Math.max(2, (gw - 20) * life), 3);
  });
  const first = gates.items[0], last = gates.items[gates.items.length - 1];
  drawText(ctx, '🃏 飞穿游资席位光门 · 2选1', (first.x + last.x + last.w) * 0.5, first.y - 14, 'center', '700 13px sans-serif', cols.warn, 0.98, cols.bg);
}

export function drawWingmen(ctx, wingmen, t, cols) {
  if (!wingmen?.length) return;
  for (const w of wingmen) {
    const fleeing = w.state === 'flee', a = w.alpha || 0.8;
    ctx.save(); ctx.translate(w.x, w.y); ctx.rotate(w.angle);
    ctx.beginPath(); ctx.moveTo(10, 0); ctx.lineTo(-6.5, -6); ctx.lineTo(-4, 0); ctx.lineTo(-6.5, 6); ctx.closePath();
    ctx.globalAlpha = a * 0.5; ctx.fillStyle = fleeing ? cols.down : cols.cyan; ctx.fill();
    setDash(ctx, [3, 2]); ctx.globalAlpha = a * 0.95; ctx.strokeStyle = fleeing ? cols.down : cols.fg; ctx.lineWidth = 1.2; ctx.stroke();
    setDash(ctx, []); ctx.restore();
    if (fleeing && w.msg) drawText(ctx, w.msg, w.x, w.y - 12, 'center', '700 12px sans-serif', cols.down, Math.min(1, a * 1.15), cols.bg);
  }
}

export function drawSlashArc(ctx, slashes, cols) {
  if (!slashes?.length) return;
  ctx.lineCap = 'round';
  for (const s of slashes) {
    const life = Math.max(0, 1 - s.age / s.ttl);
    if (life <= 0.02) continue;
    for (const [col, a, lw] of [[cols.up, 0.48, 7 * life + 1.2], [cols.fg, 0.96, 2.4 * life + 0.6]]) {
      ctx.globalAlpha = life * a; ctx.strokeStyle = col; ctx.lineWidth = lw;
      ctx.beginPath(); ctx.moveTo(s.x0, s.y0); ctx.lineTo(s.x1, s.y1); ctx.stroke();
    }
  }
}

export function drawCruiseHud(ctx, vw, vh, st, cols) {
  if (!st || (st.score <= 0 && !st.leverage && st.playTime < 1)) return;
  const hasSub = !!(st.leverage || st.squeezeT > 0 || st.seatPerks?.length);
  const w = 296, h = hasSub ? 94 : 74, x = Math.max(12, vw - w - 16), y = 14, lev = st.leverage, levHot = lev && lev.mult >= 10;
  panel(ctx, x, y, w, h, 14, cols.card, 0.92, levHot ? cols.up : (st.squeezeT > 0 || st.feverT > 0 ? cols.warn : st.fuel <= 25 ? cols.up : cols.accent), 0.85, 1.6);

  drawText(ctx, (st.weather?.tag ? '[' + st.weather.tag + '] ' : '') + 'Lv.' + (st.tier + 1) + ' ' + st.tierName, x + 12, y + 25, 'left', '700 14px sans-serif', cols.fg, 0.98);
  drawText(ctx, st.score + '分' + (st.combo >= 2 ? ' ×' + st.combo : '') + (st.boardStreak >= 2 ? ' ' + st.boardStreak + '板' : '') + (st.feverT > 0 ? ' 🔥' : ''), x + w - 12, y + 25, 'right', '700 14px monospace', st.feverT > 0 ? cols.warn : cols.cyan, 0.99);

  const stance = st.driveStance, barX = x + 64, barY = y + 44, barW = w - 130, ratio = Math.max(0, Math.min(1, st.fuel / 100)), low = st.fuel <= 25;
  drawText(ctx, stance ? stance.tag : '⚡', x + 12, y + 52, 'left', '700 12px sans-serif', stance?.mode === 'rush' ? cols.up : stance?.mode === 'lurk' ? cols.cyan : low ? cols.up : cols.warn, 0.98);
  panel(ctx, barX, barY, barW, 8, 4, cols.fg, 0.28);
  if (ratio > 0) panel(ctx, barX, barY, Math.max(5, barW * ratio), 8, 4, fuelColor(st.fuel, cols), low ? 0.55 + 0.45 * Math.abs(Math.sin(st.t * 11)) : 0.95);
  for (let i = 0, tDots = st.tCount % 5; i < 5; i += 1) {
    ctx.globalAlpha = i < tDots ? 0.98 : 0.26; ctx.fillStyle = i < tDots ? cols.cyan : cols.fg;
    ctx.beginPath(); ctx.arc(x + w - 52 + i * 9.5, barY + 4, 3.0, 0, Math.PI * 2); ctx.fill();
  }
  if (hasSub) {
    const sy = y + 76;
    if (lev) drawText(ctx, '⚡' + lev.mult + '× ' + (lev.pendingZero > 0 ? '强平 ' + lev.pendingZero.toFixed(1) + 's' : Math.max(0, lev.ttl).toFixed(1) + 's 滑点'), x + 12, sy, 'left', '700 12px monospace', levHot ? cols.up : cols.warn, 0.98);
    else if (st.squeezeT > 0) drawText(ctx, '💊 神秘资金轧空 ' + st.squeezeT.toFixed(1) + 's', x + 12, sy, 'left', '700 12px sans-serif', cols.warn, 0.98);
    if (st.seatPerks?.length) drawText(ctx, '🃏' + st.seatPerks.join('·'), x + w - 12, sy, 'right', '700 12px sans-serif', cols.cyan, 0.95);
  }
  if (st.eventBanner) {
    const bw = Math.min(vw - 360, Math.max(240, st.eventBanner.length * 14 + 34)), bx = Math.max(16, (vw - bw) * 0.5);
    panel(ctx, bx, 16, bw, 32, 16, cols.card, 0.92, cols.warn, 0.88, 1.5);
    drawText(ctx, st.eventBanner, bx + bw * 0.5, 37, 'center', '700 14px sans-serif', cols.warn, 0.99);
  }
  if (st.outEdgeRemain > 0) {
    const ew = Math.min(vw - 40, 320), ex = (vw - ew) * 0.5, ey = Math.max(80, (vh || 720) - 56);
    panel(ctx, ex, ey, ew, 32, 16, cols.card, 0.92, cols.cyan, 0.9, 1.5);
    drawText(ctx, '↩ 鼠标滑出边缘，移回画面继续 (' + st.outEdgeRemain.toFixed(1) + 's)', ex + ew * 0.5, ey + 21, 'center', '700 13px sans-serif', cols.cyan, 0.99);
  }
}

export function drawPopups(ctx, popups, cols) {
  const outline = cols?.bg || null, fallbackSub = cols?.warn || null;
  for (const p of popups) {
    const life = Math.max(0, 1 - p.age / p.ttl);
    drawText(ctx, p.text, p.x, p.y, 'center', p.major === true ? '700 13px sans-serif' : '600 12px sans-serif', p.col, life * (p.major === true ? 0.96 : 0.84), p.major === true ? outline : null, 2.4);
    if (p.sub) drawText(ctx, p.sub, p.x, p.y + 13, 'center', '500 10.5px sans-serif', p.subCol || fallbackSub || p.col, life * 0.78, null);
  }
}
