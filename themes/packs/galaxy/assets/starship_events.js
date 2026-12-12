// 星河巡礼「星河巡航」纯模块化事件调度：股灾村委会、连板A杀、14:57尾盘潮、电风扇光带、游资光门、小作文、僚机
import { BASE_REWARDS, BH_THEMES, NEWS_POOL, SEAT_GATES } from './starship_config.js';

function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
function inRect(x, y, r) { return x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h; }

function makeStormShield(base, vw, vh) {
  const w = clamp(base.w || 170, 130, 200), h = clamp(base.h || 104, 84, 124);
  const x = clamp(base.x || vw * 0.35, 24, Math.max(30, vw - w - 24));
  const y = clamp(base.y || vh * 0.35, 52, Math.max(60, vh - h - 24));
  const spd = 50 + Math.random() * 26, a = Math.random() * Math.PI * 2;
  return {
    x, y, w, h, vx: Math.cos(a) * spd, vy: Math.sin(a) * spd,
    teleCd: 1.5 + Math.random() * 0.45, teleWarn: 0, nextX: null, nextY: null, flashT: 0,
  };
}

function pickTeleportTarget(s, anchors, vw, vh) {
  const maxX = Math.max(32, vw - s.w - 24), maxY = Math.max(64, vh - s.h - 24);
  const list = (anchors && anchors.shields) || [];
  for (let i = 0; i < list.length; i += 1) {
    const c = list[i], nx = clamp(c.x, 24, maxX), ny = clamp(c.y, 52, maxY);
    if (Math.hypot(nx - s.x, ny - s.y) >= 210) return { x: nx, y: ny };
  }
  const nx = s.x < vw * 0.5 ? clamp(vw * (0.58 + Math.random() * 0.25), 24, maxX) : clamp(vw * (0.08 + Math.random() * 0.25), 24, maxX);
  return { x: nx, y: clamp(vh * (0.18 + Math.random() * 0.58), 52, maxY) };
}

export function makeStormEvent(anchors, vw, vh) {
  const raw = (anchors && Array.isArray(anchors.shields) ? anchors.shields : []).slice(0, 2);
  const shields = raw.length
    ? raw.map((c) => makeStormShield(c, vw, vh))
    : [makeStormShield({ x: vw * 0.35, y: vh * 0.35, w: 175, h: 105 }, vw, vh)];
  return {
    kind: 'storm', age: 0, warnTtl: 2.0, taperAt: 6.2, ttl: 9.2,
    shields, astCd: 0, healCd: 0, drainCd: 0, taperNotified: false, wasInShield: false, escapedTaper: false,
  };
}

export function stepStormEvent(ev, ctx) {
  const { dt, sx, sy, vw, vh, anchors, cols, scale = 1 } = ctx;
  ev.age += dt;
  const isWarn = ev.age < ev.warnTtl, isTaper = ev.age >= ev.taperAt;
  const shieldPhase = isWarn ? 'warn' : (isTaper ? 'drain' : 'protect');
  const maxXBase = Math.max(30, vw - 24), maxYBase = Math.max(60, vh - 24);

  for (let i = 0; i < ev.shields.length; i += 1) {
    const s = ev.shields[i];
    if (s.flashT > 0) s.flashT = Math.max(0, s.flashT - dt);
    s.x += s.vx * dt; s.y += s.vy * dt;
    const maxX = Math.max(30, maxXBase - s.w), maxY = Math.max(60, maxYBase - s.h);
    if (s.x < 24 || s.x > maxX) { s.vx = -s.vx; s.x = clamp(s.x, 24, maxX); }
    if (s.y < 52 || s.y > maxY) { s.vy = -s.vy; s.y = clamp(s.y, 52, maxY); }
    if (!isWarn && !isTaper) {
      if (s.teleWarn > 0) {
        s.teleWarn -= dt;
        if (s.teleWarn <= 0 && s.nextX != null) {
          s.x = s.nextX; s.y = s.nextY; s.nextX = null; s.nextY = null;
          s.flashT = 0.45; s.teleCd = 2.4 + Math.random() * 0.8;
          ctx.addPopup(s.x + s.w * 0.5, s.y - 8, '⚡ 村委会瞬移!', cols.cyan);
        }
      } else {
        s.teleCd -= dt;
        if (s.teleCd <= 0) {
          const dst = pickTeleportTarget(s, anchors, vw, vh);
          s.nextX = dst.x; s.nextY = dst.y; s.teleWarn = 0.85;
        }
      }
    } else s.teleWarn = 0;
  }

  const shipInShield = ev.shields.some((s) => inRect(sx, sy, s));
  if (shipInShield) ev.wasInShield = true;
  let banner = '', drainedOut = false;

  if (isWarn) {
    banner = '🐻 熊市股灾预警 · 快躲进村委会（护盘股）!';
  } else if (!isTaper) {
    banner = shipInShield ? '🏛️ 村委会护盘中 · 格挡回血!' : '🐻 熊市股灾砸盘 · 追上村委会!';
    ev.astCd -= dt;
    if (ev.astCd <= 0 && (ctx.asteroidCount || 0) < Math.max(4, Math.round(7 * scale))) {
      ctx.spawnDrop('asteroid'); ev.astCd = 0.36;
    }
    if (shipInShield) {
      ctx.addFuel(16 * dt, 0.3);
      ev.healCd -= dt;
      if (ev.healCd <= 0) { ev.healCd = 0.9; ctx.addPopup(sx, sy - 20, '💚 村委会护盘回血', cols.cyan); }
    }
  } else {
    if (!ev.taperNotified) { ev.taperNotified = true; ctx.addPopup(sx, sy - 28, '⚠️ 股灾退潮 · 赶紧离开村委会!', cols.up); }
    banner = '⚠️ 股灾退潮 · 赖在村委会将持续扣血!';
    if (shipInShield) {
      drainedOut = !!ctx.drainFuel(22 * dt);
      ev.drainCd -= dt;
      if (ev.drainCd <= 0) { ev.drainCd = 0.65; ctx.addPopup(sx, sy - 18, '🩸 赖在护盘股 · 扣血!', cols.up); }
    } else if (ev.wasInShield && !ev.escapedTaper) {
      ev.escapedTaper = true;
      ctx.awardPoints(BASE_REWARDS.escapeTaper, 12, 10, sx, sy, '🚀 顺势离场', cols.cyan, true);
      if (ctx.onEscape) ctx.onEscape();
    }
  }
  return { done: ev.age >= ev.ttl, banner, shieldPhase, shields: ev.shields, drainedOut };
}

export function makeAKillEvent(baseScore, curScore, playTime) {
  const gain = Math.max(0, (Number(curScore) || 0) - (Number(baseScore) || 0));
  const totalDrawdown = Math.round(gain * 1.15 + 35);
  return {
    kind: 'a_kill', startedAt: playTime, age: 0, fakeSealT: 0.9, ttl: 4.9,
    totalDrawdown, perTickLoss: Math.max(10, Math.round(totalDrawdown / 4)),
    totalDeducted: 0, ticksDone: 0, tickCd: 0, nukeCd: 0.15,
    nukesSpawned: 0, maxNukes: 5, nukeHits: 0, freezeGains: false, startedNotified: false,
  };
}

export function makeLimitDownChainEvent(curScore, playTime) {
  const totalDrawdown = Math.max(36, Math.round((Number(curScore) || 0) * 0.42 + 24));
  return {
    kind: 'a_kill', chainFail: true, startedAt: playTime, age: 0, fakeSealT: 0, ttl: 2.9,
    totalDrawdown, perTickLoss: Math.max(12, Math.round(totalDrawdown / 3)),
    totalDeducted: 0, ticksDone: 0, maxTicks: 3, tickCd: 0.1, nukeCd: 0.1,
    nukesSpawned: 0, maxNukes: 3, nukeHits: 0, freezeGains: true, startedNotified: true,
  };
}

export function stepAKillEvent(ev, ctx) {
  const { dt, sx, sy, cols } = ctx;
  ev.age += dt;
  if (ev.age < ev.fakeSealT) {
    ev.freezeGains = false;
    return { done: false, banner: '📈 封板排队中 · 筹码异动…', freezeGains: false };
  }
  ev.freezeGains = true;
  if (!ev.startedNotified) {
    ev.startedNotified = true;
    ctx.addPopup(sx, sy - 30, '💥 妖股炸板 · A字杀核按钮!', cols.down);
    if (ctx.onStart) ctx.onStart();
  }
  ev.tickCd -= dt;
  const maxTicks = ev.maxTicks || 4;
  if (ev.ticksDone < maxTicks && ev.tickCd <= 0) {
    ev.ticksDone += 1; ev.tickCd = 1.0;
    const deducted = ctx.deductScore(ev.perTickLoss, 8);
    ev.totalDeducted += deducted;
    ctx.addPopup(sx, sy - 18, (ev.chainFail ? '📉 连续跌停 -' : '📉 一字跌停 -') + deducted, cols.down);
  }
  ev.nukeCd -= dt;
  if (ev.nukesSpawned < ev.maxNukes && ev.nukeCd <= 0) {
    ev.nukesSpawned += 1; ev.nukeCd = 0.68; ctx.spawnDrop('limitdown_nuke');
  }
  const done = ev.age >= ev.ttl;
  if (done) {
    ev.freezeGains = false;
    if (ev.nukeHits === 0 && ev.totalDeducted > 0 && ctx.refundScore) {
      const refund = Math.round(ev.totalDeducted * 0.25);
      ctx.refundScore(refund);
      ctx.addPopup(sx, sy - 22, '✂️ 割肉止损 · 返还 +' + refund, cols.cyan);
    }
  }
  return { done, banner: ev.chainFail ? '💀 翘板失败 · 连续一字跌停闷杀!' : '📉 妖股 A 杀核按钮 · 禁止卖出(躲避绿星)!', freezeGains: ev.freezeGains };
}

export function makeAuctionEvent(vw, vh) {
  return {
    kind: 'auction', age: 0, finaleAt: 4.5, ttl: 6.0, chipCd: 0.12,
    finaleDone: false, finaleType: Math.random() < 0.5 ? 'grab' : 'dump', vw, vh,
  };
}

export function stepAuctionEvent(ev, ctx) {
  const { dt, vw, cols } = ctx;
  ev.age += dt; ev.chipCd -= dt;
  if (ev.age < ev.finaleAt && ev.chipCd <= 0 && (ctx.dropCount || 0) < 14) {
    ev.chipCd = 0.28; ctx.spawnDrop('auction_chip');
  }
  if (!ev.finaleDone && ev.age >= ev.finaleAt) {
    ev.finaleDone = true;
    if (ev.finaleType === 'grab') {
      ctx.addPopup(vw * 0.5, 64, '🚀 14:57 尾盘抢筹大单!', cols.up);
      ctx.spawnDrop('meteor'); ctx.spawnDrop('meteor');
    } else {
      ctx.addPopup(vw * 0.5, 64, '💣 14:57 尾盘偷袭砸盘!', cols.down);
      ctx.spawnDrop('limitdown'); ctx.spawnDrop('limitdown'); ctx.spawnDrop('limitdown');
    }
  }
  const banner = ev.finaleDone
    ? (ev.finaleType === 'grab' ? '🚀 尾盘抢筹大单扫货!' : '💣 尾盘偷袭砸盘 · 速避!')
    : '⏰ 14:57 尾盘竞价吸筹潮!';
  return { done: ev.age >= ev.ttl, banner };
}

function distToSegment(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1, len2 = dx * dx + dy * dy || 1;
  const u = clamp(((px - x1) * dx + (py - y1) * dy) / len2, 0, 1);
  return Math.hypot(px - (x1 + u * dx), py - (y1 + u * dy));
}

function orientBand(band, vw, vh) {
  const diag = Math.random() < 0.5;
  band.theme = BH_THEMES[Math.floor(Math.random() * BH_THEMES.length)];
  band.x1 = diag ? vw * 0.08 : vw * 0.92; band.y1 = vh * (0.18 + Math.random() * 0.24);
  band.x2 = diag ? vw * 0.92 : vw * 0.08; band.y2 = vh * (0.58 + Math.random() * 0.24);
  band.switchCd = 4.0; band.tailGreen = false; band.punished = false;
}

export function createFanBand(vw, vh) {
  const band = { active: true, theme: '', x1: 0, y1: 0, x2: 0, y2: 0, halfW: 34, switchCd: 4.0, tailGreen: false, punished: false };
  orientBand(band, vw, vh);
  return band;
}

export function stepFanBand(band, ctx) {
  if (!band || !band.active) return { inBand: false, fuelScale: 1, scoreMult: 1, caughtLastStick: false };
  const { dt, sx, sy, vw, vh, speedScale = 1 } = ctx;
  band.switchCd -= dt * speedScale;
  band.tailGreen = band.switchCd <= 0.85;
  const inside = distToSegment(sx, sy, band.x1, band.y1, band.x2, band.y2) <= band.halfW;
  let caughtLastStick = false;
  if (band.tailGreen && inside && !band.punished) { band.punished = true; caughtLastStick = true; }
  if (band.switchCd <= 0) orientBand(band, vw, vh);
  return {
    inBand: inside && !band.tailGreen,
    fuelScale: inside && !band.tailGreen ? 0.5 : 1,
    scoreMult: inside && !band.tailGreen ? 1.25 : 1,
    caughtLastStick,
  };
}

export function makeSeatGates(vw, vh, ownedIds = []) {
  const owned = new Set(ownedIds);
  const avail = SEAT_GATES.filter((g) => !owned.has(g.id));
  if (avail.length < 2) return null;
  for (let i = avail.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    const tmp = avail[i]; avail[i] = avail[j]; avail[j] = tmp;
  }
  const w = 128, h = 52, gap = 46;
  const cx = clamp(vw * 0.5, w + 40, Math.max(w + 44, vw - w - 40));
  const y = clamp(vh * 0.30, 74, Math.max(80, vh - 140));
  return {
    age: 0, ttl: 4.2,
    items: [
      { ...avail[0], x: cx - gap * 0.5 - w, y, w, h },
      { ...avail[1], x: cx + gap * 0.5, y, w, h },
    ],
  };
}

export function checkSeatGateHit(gates, sx, sy, dt = 0) {
  if (!gates || !Array.isArray(gates.items)) return { hit: null, expired: true };
  gates.age += dt;
  for (let i = 0; i < gates.items.length; i += 1) {
    if (inRect(sx, sy, gates.items[i])) return { hit: gates.items[i], expired: true };
  }
  return { hit: null, expired: gates.age >= gates.ttl };
}

export function createNewsManager() {
  let cd = 14, active = null;
  function reset() { cd = 14 + Math.random() * 4; active = null; }
  function update(dt, score) {
    let debunk = null;
    if (active) {
      active.age += dt;
      if (active.fake && !active.debunked && active.age >= 2.0) {
        active.debunked = true; active.text = active.debunkText;
        debunk = { text: active.debunkText, effect: active.effect };
      }
      if (active.age >= active.ttl) active = null;
    }
    if (score < 35) return { banner: active ? active.text : '', debunk };
    cd -= dt;
    if (cd <= 0 && !active) {
      cd = 14 + Math.random() * 6;
      const pick = NEWS_POOL[Math.floor(Math.random() * NEWS_POOL.length)];
      active = { ...pick, age: 0, ttl: pick.fake ? 4.8 : 4.2, debunked: false };
    }
    return { banner: active ? active.text : '', debunk };
  }
  return { reset, update };
}

export function createWingmenManager() {
  let wingmen = [], fleeCd = 0;
  function reset() { wingmen = []; fleeCd = 0; }
  function scatter(reasonText = '先核为敬!') {
    if (fleeCd > 0) return false;
    let fled = false;
    for (let i = 0; i < wingmen.length; i += 1) {
      const w = wingmen[i];
      if (w.state !== 'flee') {
        w.state = 'flee';
        w.vx = (w.side < 0 ? -1 : 1) * (240 + Math.random() * 90);
        w.vy = -(160 + Math.random() * 80);
        w.msg = i === 0 ? reasonText : '龙头顶住!';
        fled = true;
      }
    }
    if (fled) fleeCd = 7.5;
    return fled;
  }
  function update(dt, { sx, sy, angle, tier, boardStreak = 0, vw = 1280, vh = 720, panic = false }) {
    if (fleeCd > 0) fleeCd = Math.max(0, fleeCd - dt);
    const desired = (tier >= 1 || boardStreak >= 2) ? (tier >= 2 || boardStreak >= 3 ? 2 : 1) : 0;
    if (panic) scatter('先核为敬!');
    if (fleeCd <= 0 && wingmen.length < desired) {
      const side = wingmen.length === 0 ? -1 : 1;
      wingmen.push({ side, x: sx + side * 42, y: sy + 24, vx: 0, vy: 0, angle, state: 'escort', alpha: 0.85, msg: '' });
    }
    for (let i = wingmen.length - 1; i >= 0; i -= 1) {
      const w = wingmen[i];
      if (w.state === 'flee') {
        w.x += w.vx * dt; w.y += w.vy * dt; w.angle = Math.atan2(w.vy, w.vx); w.alpha = Math.max(0, w.alpha - dt * 0.9);
        if (w.alpha <= 0 || w.x < -40 || w.x > vw + 40 || w.y < -40 || w.y > vh + 40) wingmen.splice(i, 1);
      } else {
        const ca = Math.cos(angle), sa = Math.sin(angle);
        const tx = sx - ca * 22 - sa * (w.side * 34), ty = sy - sa * 22 + ca * (w.side * 34);
        const k = Math.min(1, dt * 9);
        w.x += (tx - w.x) * k; w.y += (ty - w.y) * k; w.angle = angle; w.alpha = 0.85; w.msg = '';
      }
    }
    return wingmen;
  }
  return { reset, scatter, update, getActiveCount: () => wingmen.filter((w) => w.state === 'escort').length };
}
