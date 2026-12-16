// 星河巡礼「星河巡航」纯模块化事件调度：股灾村委会、连板A杀、14:57尾盘潮、电风扇光带、游资光门、小作文、僚机
import { BASE_REWARDS, BH_THEMES, NEWS_POOL, SEAT_GATES } from './starship_config.js';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const inRect = (x, y, r) => x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h;

function makeStormShield(base, vw, vh) {
  const w = clamp(base.w || 170, 130, 200), h = clamp(base.h || 104, 84, 124);
  const spd = 50 + Math.random() * 26, a = Math.random() * Math.PI * 2;
  return { x: clamp(base.x || vw * 0.35, 24, Math.max(30, vw - w - 24)), y: clamp(base.y || vh * 0.35, 52, Math.max(60, vh - h - 24)), w, h, vx: Math.cos(a) * spd, vy: Math.sin(a) * spd, teleCd: 1.5 + Math.random() * 0.45, teleWarn: 0, nextX: null, nextY: null, flashT: 0 };
}

function pickTeleportTarget(s, anchors, vw, vh) {
  const maxX = Math.max(32, vw - s.w - 24), maxY = Math.max(64, vh - s.h - 24);
  for (const c of anchors?.shields || []) {
    const nx = clamp(c.x, 24, maxX), ny = clamp(c.y, 52, maxY);
    if (Math.hypot(nx - s.x, ny - s.y) >= 210) return { x: nx, y: ny };
  }
  return { x: clamp(vw * ((s.x < vw * 0.5 ? 0.58 : 0.08) + Math.random() * 0.25), 24, maxX), y: clamp(vh * (0.18 + Math.random() * 0.58), 52, maxY) };
}

export function makeStormEvent(anchors, vw, vh) {
  const raw = (Array.isArray(anchors?.shields) ? anchors.shields : []).slice(0, 2);
  const shields = raw.length ? raw.map((c) => makeStormShield(c, vw, vh)) : [makeStormShield({ x: vw * 0.35, y: vh * 0.35, w: 175, h: 105 }, vw, vh)];
  return { kind: 'storm', age: 0, warnTtl: 2.0, taperAt: 6.2, ttl: 9.2, shields, astCd: 0, healCd: 0, drainCd: 0, taperNotified: false, wasInShield: false, escapedTaper: false };
}

export function stepStormEvent(ev, ctx) {
  const { dt, sx, sy, vw, vh, anchors, cols, scale = 1 } = ctx;
  ev.age += dt;
  const isWarn = ev.age < ev.warnTtl, isTaper = ev.age >= ev.taperAt, shieldPhase = isWarn ? 'warn' : isTaper ? 'drain' : 'protect';
  for (const s of ev.shields) {
    if (s.flashT > 0) s.flashT = Math.max(0, s.flashT - dt);
    s.x += s.vx * dt; s.y += s.vy * dt;
    const maxX = Math.max(30, vw - 24 - s.w), maxY = Math.max(60, vh - 24 - s.h);
    if (s.x < 24 || s.x > maxX) { s.vx = -s.vx; s.x = clamp(s.x, 24, maxX); }
    if (s.y < 52 || s.y > maxY) { s.vy = -s.vy; s.y = clamp(s.y, 52, maxY); }
    if (!isWarn && !isTaper) {
      if (s.teleWarn > 0) {
        if ((s.teleWarn -= dt) <= 0 && s.nextX != null) {
          s.x = s.nextX; s.y = s.nextY; s.nextX = null; s.nextY = null; s.flashT = 0.45; s.teleCd = 2.4 + Math.random() * 0.8;
          ctx.addPopup(s.x + s.w * 0.5, s.y - 8, '⚡ 村委会瞬移!', cols.cyan);
        }
      } else if ((s.teleCd -= dt) <= 0) {
        const dst = pickTeleportTarget(s, anchors, vw, vh);
        s.nextX = dst.x; s.nextY = dst.y; s.teleWarn = 0.85;
      }
    } else s.teleWarn = 0;
  }
  const shipInShield = ev.shields.some((s) => inRect(sx, sy, s));
  if (shipInShield) ev.wasInShield = true;
  let banner = '', drainedOut = false;
  if (isWarn) banner = '🐻 熊市股灾预警 · 快躲进村委会（护盘股）!';
  else if (!isTaper) {
    banner = shipInShield ? '🏛️ 村委会护盘中 · 格挡回血!' : '🐻 熊市股灾砸盘 · 追上村委会!';
    if ((ev.astCd -= dt) <= 0 && (ctx.asteroidCount || 0) < Math.max(4, Math.round(7 * scale))) { ctx.spawnDrop('asteroid'); ev.astCd = 0.36; }
    if (shipInShield) { ctx.addFuel(16 * dt, 0.3); if ((ev.healCd -= dt) <= 0) { ev.healCd = 0.9; ctx.addPopup(sx, sy - 20, '💚 村委会护盘回血', cols.cyan); } }
  } else {
    if (!ev.taperNotified) { ev.taperNotified = true; ctx.addPopup(sx, sy - 28, '⚠️ 股灾退潮 · 赶紧离开村委会!', cols.up); }
    banner = '⚠️ 股灾退潮 · 赖在村委会将持续扣血!';
    if (shipInShield) {
      drainedOut = !!ctx.drainFuel(22 * dt);
      if ((ev.drainCd -= dt) <= 0) { ev.drainCd = 0.65; ctx.addPopup(sx, sy - 18, '🩸 赖在护盘股 · 扣血!', cols.up); }
    } else if (ev.wasInShield && !ev.escapedTaper) {
      ev.escapedTaper = true; ctx.awardPoints(BASE_REWARDS.escapeTaper, 12, 10, sx, sy, '🚀 顺势离场', cols.cyan, true); ctx.onEscape?.();
    }
  }
  return { done: ev.age >= ev.ttl, banner, shieldPhase, shields: ev.shields, drainedOut };
}

const mkAKill = (playTime, totalDrawdown, ticks, extra = {}) => ({
  kind: 'a_kill', startedAt: playTime, age: 0, totalDrawdown,
  perTickLoss: Math.max(ticks === 3 ? 12 : 10, Math.round(totalDrawdown / ticks)),
  totalDeducted: 0, ticksDone: 0, nukeHits: 0, nukesSpawned: 0, ...extra,
});
export const makeAKillEvent = (baseScore, curScore, playTime) =>
  mkAKill(playTime, Math.round(Math.max(0, (Number(curScore) || 0) - (Number(baseScore) || 0)) * 1.15 + 35), 4, { fakeSealT: 0.9, ttl: 4.9, tickCd: 0, nukeCd: 0.15, maxNukes: 5, freezeGains: false, startedNotified: false });
export const makeLimitDownChainEvent = (curScore, playTime) =>
  mkAKill(playTime, Math.max(36, Math.round((Number(curScore) || 0) * 0.42 + 24)), 3, { chainFail: true, fakeSealT: 0, ttl: 2.9, maxTicks: 3, tickCd: 0.1, nukeCd: 0.1, maxNukes: 3, freezeGains: true, startedNotified: true });

export function stepAKillEvent(ev, ctx) {
  const { dt, sx, sy, cols } = ctx;
  ev.age += dt;
  if (ev.age < ev.fakeSealT) { ev.freezeGains = false; return { done: false, banner: '📈 封板排队中 · 筹码异动…', freezeGains: false }; }
  ev.freezeGains = true;
  if (!ev.startedNotified) { ev.startedNotified = true; ctx.addPopup(sx, sy - 30, '💥 妖股炸板 · A字杀核按钮!', cols.down); ctx.onStart?.(); }
  if (ev.ticksDone < (ev.maxTicks || 4) && (ev.tickCd -= dt) <= 0) {
    ev.ticksDone += 1; ev.tickCd = 1.0;
    const deducted = ctx.deductScore(ev.perTickLoss, 8); ev.totalDeducted += deducted;
    ctx.addPopup(sx, sy - 18, (ev.chainFail ? '📉 连续跌停 -' : '📉 一字跌停 -') + deducted, cols.down);
  }
  if (ev.nukesSpawned < ev.maxNukes && (ev.nukeCd -= dt) <= 0) { ev.nukesSpawned += 1; ev.nukeCd = 0.68; ctx.spawnDrop('limitdown_nuke'); }
  const done = ev.age >= ev.ttl;
  if (done) {
    ev.freezeGains = false;
    if (ev.nukeHits === 0 && ev.totalDeducted > 0 && ctx.refundScore) {
      const refund = Math.round(ev.totalDeducted * 0.25); ctx.refundScore(refund);
      ctx.addPopup(sx, sy - 22, '✂️ 割肉止损 · 返还 +' + refund, cols.cyan);
    }
  }
  return { done, banner: ev.chainFail ? '💀 翘板失败 · 连续一字跌停闷杀!' : '📉 妖股 A 杀核按钮 · 禁止卖出(躲避绿星)!', freezeGains: ev.freezeGains };
}

export const makeAuctionEvent = (vw, vh) => ({ kind: 'auction', age: 0, finaleAt: 4.5, ttl: 6.0, chipCd: 0.12, finaleDone: false, finaleType: Math.random() < 0.5 ? 'grab' : 'dump', vw, vh });

export function stepAuctionEvent(ev, ctx) {
  const { dt, vw, cols } = ctx;
  ev.age += dt;
  if (ev.age < ev.finaleAt && (ev.chipCd -= dt) <= 0 && (ctx.dropCount || 0) < 14) { ev.chipCd = 0.28; ctx.spawnDrop('auction_chip'); }
  if (!ev.finaleDone && ev.age >= ev.finaleAt) {
    ev.finaleDone = true; const grab = ev.finaleType === 'grab';
    ctx.addPopup(vw * 0.5, 64, grab ? '🚀 14:57 尾盘抢筹大单!' : '💣 14:57 尾盘偷袭砸盘!', grab ? cols.up : cols.down);
    for (let i = 0; i < (grab ? 2 : 3); i += 1) ctx.spawnDrop(grab ? 'meteor' : 'limitdown');
  }
  return { done: ev.age >= ev.ttl, banner: ev.finaleDone ? (ev.finaleType === 'grab' ? '🚀 尾盘抢筹大单扫货!' : '💣 尾盘偷袭砸盘 · 速避!') : '⏰ 14:57 尾盘竞价吸筹潮!' };
}

function orientBand(band, vw, vh) {
  const diag = Math.random() < 0.5;
  Object.assign(band, {
    theme: BH_THEMES[Math.floor(Math.random() * BH_THEMES.length)],
    x1: vw * (diag ? 0.08 : 0.92), y1: vh * (0.18 + Math.random() * 0.24),
    x2: vw * (diag ? 0.92 : 0.08), y2: vh * (0.58 + Math.random() * 0.24),
    switchCd: 4.0, tailGreen: false, punished: false,
  });
}

export function createFanBand(vw, vh) {
  const band = { active: true, theme: '', x1: 0, y1: 0, x2: 0, y2: 0, halfW: 34, switchCd: 4.0, tailGreen: false, punished: false };
  orientBand(band, vw, vh); return band;
}

export function stepFanBand(band, { dt, sx, sy, vw, vh, speedScale = 1 }) {
  if (!band?.active) return { inBand: false, fuelScale: 1, scoreMult: 1, caughtLastStick: false };
  band.switchCd -= dt * speedScale; band.tailGreen = band.switchCd <= 0.85;
  const dx = band.x2 - band.x1, dy = band.y2 - band.y1, u = clamp(((sx - band.x1) * dx + (sy - band.y1) * dy) / (dx * dx + dy * dy || 1), 0, 1);
  const inside = Math.hypot(sx - (band.x1 + u * dx), sy - (band.y1 + u * dy)) <= band.halfW;
  let caughtLastStick = false;
  if (band.tailGreen && inside && !band.punished) { band.punished = true; caughtLastStick = true; }
  if (band.switchCd <= 0) orientBand(band, vw, vh);
  const boost = inside && !band.tailGreen;
  return { inBand: boost, fuelScale: boost ? 0.5 : 1, scoreMult: boost ? 1.25 : 1, caughtLastStick };
}

export function makeSeatGates(vw, vh, ownedIds = []) {
  const owned = new Set(ownedIds), avail = SEAT_GATES.filter((g) => !owned.has(g.id));
  if (avail.length < 2) return null;
  for (let i = avail.length - 1; i > 0; i -= 1) { const j = Math.floor(Math.random() * (i + 1)); [avail[i], avail[j]] = [avail[j], avail[i]]; }
  const w = 128, h = 52, gap = 46, cx = clamp(vw * 0.5, w + 40, Math.max(w + 44, vw - w - 40)), y = clamp(vh * 0.30, 74, Math.max(80, vh - 140));
  return { age: 0, ttl: 4.2, items: [{ ...avail[0], x: cx - gap * 0.5 - w, y, w, h }, { ...avail[1], x: cx + gap * 0.5, y, w, h }] };
}

export function checkSeatGateHit(gates, sx, sy, dt = 0) {
  if (!gates || !Array.isArray(gates.items)) return { hit: null, expired: true };
  gates.age += dt;
  const hit = gates.items.find((g) => inRect(sx, sy, g)) || null;
  return { hit, expired: !!hit || gates.age >= gates.ttl };
}

export function createNewsManager() {
  let cd = 14, active = null;
  return {
    reset() { cd = 14 + Math.random() * 4; active = null; },
    update(dt, score) {
      let debunk = null;
      if (active) {
        active.age += dt;
        if (active.fake && !active.debunked && active.age >= 2.0) { active.debunked = true; active.text = active.debunkText; debunk = { text: active.debunkText, effect: active.effect }; }
        if (active.age >= active.ttl) active = null;
      }
      if (score >= 35 && (cd -= dt) <= 0 && !active) {
        cd = 14 + Math.random() * 6;
        const pick = NEWS_POOL[Math.floor(Math.random() * NEWS_POOL.length)];
        active = { ...pick, age: 0, ttl: pick.fake ? 4.8 : 4.2, debunked: false };
      }
      return { banner: active ? active.text : '', debunk };
    },
  };
}

export function createWingmenManager() {
  let wingmen = [], fleeCd = 0;
  function scatter(reasonText = '先核为敬!') {
    if (fleeCd > 0) return false;
    let fled = false;
    wingmen.forEach((w, i) => {
      if (w.state === 'flee') return;
      Object.assign(w, { state: 'flee', vx: (w.side < 0 ? -1 : 1) * (240 + Math.random() * 90), vy: -(160 + Math.random() * 80), msg: i === 0 ? reasonText : '龙头顶住!' });
      fled = true;
    });
    if (fled) fleeCd = 7.5;
    return fled;
  }
  return {
    reset() { wingmen = []; fleeCd = 0; },
    scatter,
    getActiveCount: () => wingmen.filter((w) => w.state === 'escort').length,
    update(dt, { sx, sy, angle, tier, boardStreak = 0, vw = 1280, vh = 720, panic = false }) {
      fleeCd = Math.max(0, fleeCd - dt);
      const desired = tier >= 2 || boardStreak >= 3 ? 2 : tier >= 1 || boardStreak >= 2 ? 1 : 0;
      if (panic) scatter('先核为敬!');
      if (fleeCd <= 0 && wingmen.length < desired) {
        const side = wingmen.length === 0 ? -1 : 1;
        wingmen.push({ side, x: sx + side * 42, y: sy + 24, vx: 0, vy: 0, angle, state: 'escort', alpha: 0.85, msg: '' });
      }
      const ca = Math.cos(angle), sa = Math.sin(angle), k = Math.min(1, dt * 9);
      for (let i = wingmen.length - 1; i >= 0; i -= 1) {
        const w = wingmen[i];
        if (w.state === 'flee') {
          w.x += w.vx * dt; w.y += w.vy * dt; w.angle = Math.atan2(w.vy, w.vx); w.alpha = Math.max(0, w.alpha - dt * 0.9);
          if (w.alpha <= 0 || w.x < -40 || w.x > vw + 40 || w.y < -40 || w.y > vh + 40) wingmen.splice(i, 1);
        } else {
          w.x += (sx - ca * 22 - sa * w.side * 34 - w.x) * k; w.y += (sy - sa * 22 + ca * w.side * 34 - w.y) * k;
          w.angle = angle; w.alpha = 0.85; w.msg = '';
        }
      }
      return wingmen;
    },
  };
}
