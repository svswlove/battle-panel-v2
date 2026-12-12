// 星河巡礼「星河巡航」高对比大字 HUD 与场景浮层渲染：村委会护盾、黑洞、电风扇光带、游资光门、跟风僚机、斩仓刀光、巡航HUD（零裸色、零 shadowBlur）

function rrect(ctx, x, y, w, h, r) {
  const rad = Math.max(0, Math.min(r, w * 0.5, h * 0.5));
  ctx.beginPath();
  ctx.moveTo(x + rad, y); ctx.lineTo(x + w - rad, y);
  ctx.lineTo(x + w, y + rad); ctx.lineTo(x + w, y + h - rad);
  ctx.lineTo(x + w - rad, y + h); ctx.lineTo(x + rad, y + h);
  ctx.lineTo(x, y + h - rad); ctx.lineTo(x, y + rad);
  ctx.closePath();
}

function drawText(ctx, text, x, y, align, font, fill, alpha, outlineCol, outlineW) {
  if (typeof ctx.fillText !== 'function') return;
  ctx.globalAlpha = alpha;
  if (font) ctx.font = font;
  if (align) ctx.textAlign = align;
  if (outlineCol && typeof ctx.strokeText === 'function') {
    ctx.strokeStyle = outlineCol;
    ctx.lineWidth = outlineW || 3.4;
    ctx.lineJoin = 'round';
    ctx.strokeText(text, x, y);
  }
  ctx.fillStyle = fill;
  ctx.fillText(text, x, y);
}

function fuelColor(fuel, cols) {
  if (fuel <= 25) return cols.up;
  if (fuel <= 50) return cols.warn;
  return cols.cyan;
}

export function drawCardShields(ctx, shields, t, cols, phase) {
  if (!shields || !shields.length) return;
  const pulse = 0.5 + 0.5 * Math.sin(t * 8.5), isDrain = phase === 'drain';
  for (let i = 0; i < shields.length; i += 1) {
    const s = shields[i], tele = !isDrain && s.teleWarn > 0;
    const borderCol = isDrain ? (pulse > 0.45 ? cols.up : cols.warn) : (tele ? cols.warn : cols.cyan);
    if (tele && s.nextX != null) {
      ctx.save();
      if (typeof ctx.setLineDash === 'function') ctx.setLineDash([6, 5]);
      ctx.globalAlpha = 0.65; ctx.strokeStyle = cols.cyan; ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(s.x + s.w * 0.5, s.y + s.h * 0.5);
      ctx.lineTo(s.nextX + s.w * 0.5, s.nextY + s.h * 0.5);
      ctx.stroke();
      rrect(ctx, s.nextX, s.nextY, s.w, s.h, 12);
      ctx.globalAlpha = 0.55 + pulse * 0.35; ctx.stroke();
      if (typeof ctx.setLineDash === 'function') ctx.setLineDash([]);
      ctx.restore();
      drawText(ctx, '⇢ 村委会瞬移落点', s.nextX + s.w * 0.5, s.nextY + 22, 'center', '700 13px sans-serif', cols.cyan, 0.96, cols.bg);
    }
    rrect(ctx, s.x, s.y, s.w, s.h, 12);
    ctx.globalAlpha = isDrain ? (0.14 + pulse * 0.08) : (0.11 + pulse * 0.06);
    ctx.fillStyle = borderCol; ctx.fill();
    ctx.globalAlpha = tele ? (0.5 + Math.abs(Math.sin(t * 22)) * 0.48) : (0.76 + pulse * 0.24);
    ctx.strokeStyle = borderCol; ctx.lineWidth = isDrain ? 2.8 : 2.4; ctx.stroke();
    if (s.flashT > 0) {
      const p = 1 - s.flashT / 0.45;
      ctx.globalAlpha = (1 - p) * 0.72; ctx.strokeStyle = cols.cyan; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(s.x + s.w * 0.5, s.y + s.h * 0.5, Math.max(s.w, s.h) * (0.4 + p * 0.45), 0, Math.PI * 2); ctx.stroke();
    }
    const label = isDrain ? '⚠️ 村委会撤退 · 快出去!' : (tele ? '⚡ 村委会即将瞬移!' : (phase === 'warn' ? '🏛️ 村委会充能中' : '🏛️ 村委会（护盘股）'));
    const pillW = Math.max(156, Math.min(isDrain ? 196 : 164, s.w - 12));
    rrect(ctx, s.x + 6, s.y + 6, pillW, 24, 11);
    ctx.globalAlpha = 0.92; ctx.fillStyle = cols.card; ctx.fill();
    ctx.globalAlpha = 0.95; ctx.strokeStyle = borderCol; ctx.lineWidth = 1.2; ctx.stroke();
    drawText(ctx, label, s.x + 6 + pillW * 0.5, s.y + 22, 'center', '700 12px sans-serif', borderCol, 0.99);
  }
}

export function drawBhFarmFx(ctx, farm, sx, sy, t, cols) {
  if (!farm || !farm.active) return;
  const danger = farm.suck >= 0.6, col = danger ? cols.up : cols.warn;
  ctx.globalAlpha = 0.58; ctx.strokeStyle = col; ctx.lineWidth = 2.4;
  ctx.beginPath(); ctx.moveTo(farm.x, farm.y); ctx.lineTo(sx, sy); ctx.stroke();
  for (let i = 0; i < 3; i += 1) {
    const p = (t * 2.2 + i * 0.33) % 1;
    ctx.globalAlpha = 0.95; ctx.fillStyle = i % 2 === 0 ? cols.warn : cols.up;
    ctx.beginPath(); ctx.arc(farm.x + (sx - farm.x) * p, farm.y + (sy - farm.y) * p, 2.8, 0, Math.PI * 2); ctx.fill();
  }
  const gaugeR = Math.max(26, farm.r + 14);
  ctx.globalAlpha = 0.32; ctx.strokeStyle = cols.fg; ctx.lineWidth = 3.2;
  ctx.beginPath(); ctx.arc(farm.x, farm.y, gaugeR, 0, Math.PI * 2); ctx.stroke();
  ctx.globalAlpha = danger ? (0.68 + 0.32 * Math.abs(Math.sin(t * 14))) : 0.95;
  ctx.strokeStyle = col; ctx.lineWidth = 3.5;
  ctx.beginPath(); ctx.arc(farm.x, farm.y, gaugeR, -Math.PI * 0.5, -Math.PI * 0.5 + Math.min(1, farm.suck) * Math.PI * 2); ctx.stroke();
  const txt = danger ? ('⚠️ ' + farm.name + ' 吸力过载 · 快撤!') : ('💰 ' + farm.name + ' 吸金 ' + Math.round(farm.suck * 100) + '%');
  drawText(ctx, txt, farm.x, farm.y - gaugeR - 12, 'center', '700 13px sans-serif', col, 0.98, cols.bg);
}

export function drawRogueBlackHole(ctx, bh, t, cols) {
  if (!bh) return;
  const pulse = 0.5 + 0.5 * Math.sin(t * 5.5);
  ctx.save();
  if (typeof ctx.setLineDash === 'function') ctx.setLineDash([6, 6]);
  ctx.globalAlpha = 0.28 + pulse * 0.16; ctx.strokeStyle = cols.up; ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.arc(bh.x, bh.y, bh.pullR, 0, Math.PI * 2); ctx.stroke();
  if (typeof ctx.setLineDash === 'function') ctx.setLineDash([]);
  ctx.translate(bh.x, bh.y); ctx.rotate(t * 2.6);
  for (let i = 0; i < 3; i += 1) {
    ctx.rotate((Math.PI * 2) / 3);
    ctx.globalAlpha = 0.62; ctx.strokeStyle = i === 0 ? cols.warn : (i === 1 ? cols.accent : cols.up); ctx.lineWidth = 2.4;
    ctx.beginPath(); ctx.arc(0, 0, bh.killR + 14 + i * 7, 0, Math.PI * 1.15); ctx.stroke();
  }
  ctx.globalAlpha = 0.96; ctx.fillStyle = cols.bg;
  ctx.beginPath(); ctx.arc(0, 0, bh.killR, 0, Math.PI * 2); ctx.fill();
  ctx.globalAlpha = 0.96; ctx.strokeStyle = cols.fg; ctx.lineWidth = 1.7; ctx.stroke();
  ctx.restore();
  drawText(ctx, '🕳️ ' + (bh.name || '吸金黑洞') + '（停圈吸金·吸入爆仓）', bh.x, bh.y - bh.killR - 22, 'center', '700 13px sans-serif', cols.warn, 0.98, cols.bg);
}

export function drawFanBand(ctx, band, t, cols) {
  if (!band || !band.active) return;
  const dx = band.x2 - band.x1, dy = band.y2 - band.y1, len = Math.hypot(dx, dy) || 1;
  const nx = -dy / len, ny = dx / len, hw = band.halfW || 34;
  const col = band.tailGreen ? cols.down : cols.cyan;
  const pulse = 0.5 + 0.5 * Math.sin(t * (band.tailGreen ? 16 : 6));
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(band.x1 + nx * hw, band.y1 + ny * hw);
  ctx.lineTo(band.x2 + nx * hw, band.y2 + ny * hw);
  ctx.lineTo(band.x2 - nx * hw, band.y2 - ny * hw);
  ctx.lineTo(band.x1 - nx * hw, band.y1 - ny * hw);
  ctx.closePath();
  ctx.globalAlpha = band.tailGreen ? (0.11 + pulse * 0.08) : 0.08;
  ctx.fillStyle = col; ctx.fill();
  if (typeof ctx.setLineDash === 'function') ctx.setLineDash([8, 8]);
  ctx.globalAlpha = band.tailGreen ? (0.62 + pulse * 0.35) : 0.42;
  ctx.strokeStyle = col; ctx.lineWidth = band.tailGreen ? 2.0 : 1.4;
  ctx.beginPath();
  ctx.moveTo(band.x1 + nx * hw, band.y1 + ny * hw); ctx.lineTo(band.x2 + nx * hw, band.y2 + ny * hw);
  ctx.moveTo(band.x1 - nx * hw, band.y1 - ny * hw); ctx.lineTo(band.x2 - nx * hw, band.y2 - ny * hw);
  ctx.stroke();
  if (typeof ctx.setLineDash === 'function') ctx.setLineDash([]);
  ctx.restore();
  const mx = (band.x1 + band.x2) * 0.5, my = (band.y1 + band.y2) * 0.5;
  const tag = band.tailGreen ? ('⚠️ ' + band.theme + ' 退潮切仓!') : ('🌀 风口: ' + band.theme + ' ×1.25');
  drawText(ctx, tag, mx, my - hw - 8, 'center', '700 13px sans-serif', col, 0.95, cols.bg);
}

export function drawSeatGates(ctx, gates, t, cols) {
  if (!gates || !gates.items || !gates.items.length) return;
  const life = Math.max(0, 1 - gates.age / Math.max(0.1, gates.ttl));
  const pulse = 0.5 + 0.5 * Math.sin(t * 9);
  for (let i = 0; i < gates.items.length; i += 1) {
    const g = gates.items[i], col = i === 0 ? cols.warn : cols.cyan;
    const gw = g.w + 22, gh = g.h + 10, gx = g.x - 11, gy = g.y - 5;
    rrect(ctx, gx, gy, gw, gh, 12);
    ctx.globalAlpha = 0.92; ctx.fillStyle = cols.card; ctx.fill();
    ctx.globalAlpha = 0.78 + pulse * 0.22; ctx.strokeStyle = col; ctx.lineWidth = 2.0; ctx.stroke();
    drawText(ctx, '🚪 ' + g.name, gx + gw * 0.5, gy + 22, 'center', '700 13px sans-serif', col, 0.99);
    drawText(ctx, g.desc, gx + gw * 0.5, gy + 42, 'center', '600 11px sans-serif', cols.fg, 0.92);
    ctx.globalAlpha = 0.85; ctx.fillStyle = col;
    ctx.fillRect(gx + 10, gy + gh - 6, Math.max(2, (gw - 20) * life), 3);
  }
  const first = gates.items[0], last = gates.items[gates.items.length - 1];
  const cx = (first.x + last.x + last.w) * 0.5;
  drawText(ctx, '🃏 飞穿游资席位光门 · 2选1', cx, first.y - 14, 'center', '700 13px sans-serif', cols.warn, 0.98, cols.bg);
}

export function drawWingmen(ctx, wingmen, t, cols) {
  if (!wingmen || !wingmen.length) return;
  for (let i = 0; i < wingmen.length; i += 1) {
    const w = wingmen[i], fleeing = w.state === 'flee';
    ctx.save();
    ctx.translate(w.x, w.y); ctx.rotate(w.angle);
    ctx.beginPath();
    ctx.moveTo(10, 0); ctx.lineTo(-6.5, -6); ctx.lineTo(-4, 0); ctx.lineTo(-6.5, 6); ctx.closePath();
    ctx.globalAlpha = (w.alpha || 0.8) * 0.5; ctx.fillStyle = fleeing ? cols.down : cols.cyan; ctx.fill();
    if (typeof ctx.setLineDash === 'function') ctx.setLineDash([3, 2]);
    ctx.globalAlpha = (w.alpha || 0.8) * 0.95; ctx.strokeStyle = fleeing ? cols.down : cols.fg; ctx.lineWidth = 1.2; ctx.stroke();
    if (typeof ctx.setLineDash === 'function') ctx.setLineDash([]);
    ctx.restore();
    if (fleeing && w.msg) {
      drawText(ctx, w.msg, w.x, w.y - 12, 'center', '700 12px sans-serif', cols.down, Math.min(1, (w.alpha || 0.8) * 1.15), cols.bg);
    }
  }
}

export function drawSlashArc(ctx, slashes, cols) {
  if (!slashes || !slashes.length) return;
  ctx.lineCap = 'round';
  for (let i = 0; i < slashes.length; i += 1) {
    const s = slashes[i], life = Math.max(0, 1 - s.age / s.ttl);
    if (life <= 0.02) continue;
    ctx.globalAlpha = life * 0.48; ctx.strokeStyle = cols.up; ctx.lineWidth = 7 * life + 1.2;
    ctx.beginPath(); ctx.moveTo(s.x0, s.y0); ctx.lineTo(s.x1, s.y1); ctx.stroke();
    ctx.globalAlpha = life * 0.96; ctx.strokeStyle = cols.fg; ctx.lineWidth = 2.4 * life + 0.6;
    ctx.beginPath(); ctx.moveTo(s.x0, s.y0); ctx.lineTo(s.x1, s.y1); ctx.stroke();
  }
}

export function drawCruiseHud(ctx, vw, vh, st, cols) {
  if (!st || (st.score <= 0 && !st.leverage && st.playTime < 1)) return;
  const hasSub = !!(st.leverage || st.squeezeT > 0 || (st.seatPerks && st.seatPerks.length));
  const w = 296, h = hasSub ? 94 : 74, x = Math.max(12, vw - w - 16), y = 14;
  const lev = st.leverage, levHot = lev && lev.mult >= 10;
  const borderCol = levHot ? cols.up : (st.squeezeT > 0 ? cols.warn : (st.feverT > 0 ? cols.warn : (st.fuel <= 25 ? cols.up : cols.accent)));
  rrect(ctx, x, y, w, h, 14);
  ctx.globalAlpha = 0.92; ctx.fillStyle = cols.card; ctx.fill();
  ctx.globalAlpha = 0.85; ctx.strokeStyle = borderCol; ctx.lineWidth = 1.6; ctx.stroke();

  const wTag = st.weather && st.weather.tag ? ('[' + st.weather.tag + '] ') : '';
  drawText(ctx, wTag + 'Lv.' + (st.tier + 1) + ' ' + st.tierName, x + 12, y + 25, 'left', '700 14px sans-serif', cols.fg, 0.98);
  const bStr = st.boardStreak >= 2 ? (' ' + st.boardStreak + '板') : '';
  const rightTag = st.score + '分' + (st.combo >= 2 ? (' ×' + st.combo) : '') + bStr + (st.feverT > 0 ? ' 🔥' : '');
  drawText(ctx, rightTag, x + w - 12, y + 25, 'right', '700 14px monospace', st.feverT > 0 ? cols.warn : cols.cyan, 0.99);

  const stance = st.driveStance;
  const barX = x + 64, barY = y + 44, barW = w - 130, barH = 8;
  const ratio = Math.max(0, Math.min(1, st.fuel / 100)), low = st.fuel <= 25;
  const stTag = stance ? stance.tag : '⚡';
  const stCol = stance && stance.mode === 'rush' ? cols.up : (stance && stance.mode === 'lurk' ? cols.cyan : (low ? cols.up : cols.warn));
  drawText(ctx, stTag, x + 12, y + 52, 'left', '700 12px sans-serif', stCol, 0.98);
  rrect(ctx, barX, barY, barW, barH, 4);
  ctx.globalAlpha = 0.28; ctx.fillStyle = cols.fg; ctx.fill();
  if (ratio > 0) {
    rrect(ctx, barX, barY, Math.max(5, barW * ratio), barH, 4);
    ctx.globalAlpha = low ? (0.55 + 0.45 * Math.abs(Math.sin(st.t * 11))) : 0.95;
    ctx.fillStyle = fuelColor(st.fuel, cols); ctx.fill();
  }
  const tDots = st.tCount % 5;
  for (let i = 0; i < 5; i += 1) {
    ctx.globalAlpha = i < tDots ? 0.98 : 0.26;
    ctx.fillStyle = i < tDots ? cols.cyan : cols.fg;
    ctx.beginPath(); ctx.arc(x + w - 52 + i * 9.5, barY + 4, 3.0, 0, Math.PI * 2); ctx.fill();
  }

  if (hasSub) {
    const sy = y + 76;
    if (lev) {
      const rem = lev.pendingZero > 0 ? ('强平 ' + lev.pendingZero.toFixed(1) + 's') : (Math.max(0, lev.ttl).toFixed(1) + 's 滑点');
      drawText(ctx, '⚡' + lev.mult + '× ' + rem, x + 12, sy, 'left', '700 12px monospace', levHot ? cols.up : cols.warn, 0.98);
    } else if (st.squeezeT > 0) {
      drawText(ctx, '💊 神秘资金轧空 ' + st.squeezeT.toFixed(1) + 's', x + 12, sy, 'left', '700 12px sans-serif', cols.warn, 0.98);
    }
    if (st.seatPerks && st.seatPerks.length) {
      drawText(ctx, '🃏' + st.seatPerks.join('·'), x + w - 12, sy, 'right', '700 12px sans-serif', cols.cyan, 0.95);
    }
  }

  if (st.eventBanner) {
    const bw = Math.min(vw - 360, Math.max(240, st.eventBanner.length * 14 + 34));
    const bx = Math.max(16, (vw - bw) * 0.5), by = 16;
    rrect(ctx, bx, by, bw, 32, 16);
    ctx.globalAlpha = 0.92; ctx.fillStyle = cols.card; ctx.fill();
    ctx.globalAlpha = 0.88; ctx.strokeStyle = cols.warn; ctx.lineWidth = 1.5; ctx.stroke();
    drawText(ctx, st.eventBanner, bx + bw * 0.5, by + 21, 'center', '700 14px sans-serif', cols.warn, 0.99);
  }

  if (st.outEdgeRemain > 0) {
    const msg = '↩ 鼠标滑出边缘，移回画面继续 (' + st.outEdgeRemain.toFixed(1) + 's)';
    const ew = Math.min(vw - 40, 320), ex = (vw - ew) * 0.5, ey = Math.max(80, (vh || 720) - 56);
    rrect(ctx, ex, ey, ew, 32, 16);
    ctx.globalAlpha = 0.92; ctx.fillStyle = cols.card; ctx.fill();
    ctx.globalAlpha = 0.9; ctx.strokeStyle = cols.cyan; ctx.lineWidth = 1.5; ctx.stroke();
    drawText(ctx, msg, ex + ew * 0.5, ey + 21, 'center', '700 13px sans-serif', cols.cyan, 0.99);
  }
}

export function drawPopups(ctx, popups, cols) {
  const outline = cols && cols.bg ? cols.bg : null;
  const fallbackSub = (cols && cols.warn) || null;
  for (let i = 0; i < popups.length; i += 1) {
    const p = popups[i], life = Math.max(0, 1 - p.age / p.ttl);
    if (p.major === true) {
      drawText(ctx, p.text, p.x, p.y, 'center', '700 13px sans-serif', p.col, life * 0.96, outline, 2.4);
    } else {
      drawText(ctx, p.text, p.x, p.y, 'center', '600 12px sans-serif', p.col, life * 0.84, null);
    }
    if (p.sub) {
      drawText(ctx, p.sub, p.x, p.y + 13, 'center', '500 10.5px sans-serif', p.subCol || fallbackSub || p.col, life * 0.78, null);
    }
  }
}
