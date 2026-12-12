// 星河巡礼「星河巡航」A 股宇宙核心状态机：反通胀经济 + 多档杠杆 + 连板A杀 + 钓鱼星 + 地天板 + 做T + 割肉 + 轧空 + 席位光门 + 僚机 + 交割单采样（零裸色）
import { AKILL_PROBS, BASE_REWARDS, BH_THEMES, DIBAN_SUCCESS_PROB, SHIP_TIERS, STRATEGY_DEFS, detectWeatherFromAnchors, getLeverageTier, resolveDriveStance, resolveStrategyTrade } from './starship_config.js';
import { createRunRecorder } from './starship_telemetry.js';
import { checkSeatGateHit, createFanBand, createNewsManager, createWingmenManager, makeAKillEvent, makeAuctionEvent, makeLimitDownChainEvent, makeSeatGates, makeStormEvent, stepAKillEvent, stepAuctionEvent, stepFanBand, stepStormEvent } from './starship_events.js';
import { drawDestructFx, drawDrop, drawShip, drawShipTrail } from './starship_draw.js';
import { drawBhFarmFx, drawCardShields, drawCruiseHud, drawFanBand, drawPopups, drawRogueBlackHole, drawSeatGates, drawSlashArc, drawWingmen } from './starship_hud.js';

export { SHIP_TIERS };
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const inRect = (x, y, r) => x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h;
const HOSTILE = new Set(['limitdown', 'limitdown_nuke', 'fake_bull', 'rumor_rock']);
const STRAT_KEYS = ['brick', 'b1', 'b2', 'b3'];
const STRAT_KIND_MAP = { stardust: 'brick', b1_star: 'b1', meteor: 'b2', b3_star: 'b3' };
const STRAT_DROPS = new Set(['stardust', 'b1_star', 'meteor', 'b3_star']);

export function createStarshipGame({ getAnchors, onCruiseEnd } = {}) {
  let mode = 'normal', stillTime = 0, dockAge = 0, outEdgeT = 0, veilAlpha = 0, manualStarted = false, lastVx = -9999, lastVy = -9999, dockX = 0, dockY = 0;
  let angle = -Math.PI * 0.25, offsetX = 0, offsetY = 0, smoothSpeed = 0;
  let driveStance = resolveDriveStance(0);
  let score = 0, xp = 0, tier = 0, combo = 0, maxCombo = 0, shieldHp = 0;
  let fuel = 100, fuelGrace = 0, playTime = 0, lastScoreAt = -99;
  let feverT = 0, invulnT = 0, squeezeT = 0, squeezeChain = 0, slashCd = 0, dibanCd = 0;
  let spawnCd = 0, bullCd = 16, levCd = 12, pillCd = 28, anchorCd = 0;
  let boardStreak = 0, streakWinT = 0, aKillBaseScore = 0, tCount = 0, burnCarry = 0;
  let totalTrades = 0, strategyLossStreaks = { brick: 0, b1: 0, b2: 0, b3: 0 }, stratLastSpawn = { brick: -9, b1: -9, b2: -9, b3: -9 };
  let event = null, nextEventAt = 30, lastEventKind = '', nextAuctionAt = 60;
  let leverage = null, seatGates = null, fanBand = null, weather = null, foshanUsed = false;
  let drops = [], popups = [], destructFx = [], shipTrail = [], slashes = [], seatPerks = [], wingmen = [];
  let anchors = { shields: [], bullNodes: [], bhNodes: [], downCount: 0 };
  let bhFarm = { key: '', name: '', x: 0, y: 0, r: 0, suck: 0, tickCd: 0, earned: 0, active: false };
  const nodeCd = new Map(), recorder = createRunRecorder(), newsMgr = createNewsManager(), wingmenMgr = createWingmenManager();

  const hasPerk = (id) => seatPerks.includes(id);
  const levMult = () => (leverage ? leverage.mult : 1);
  const addPopup = (x, y, text, col, opts = null) => {
    const o = opts || {}, last = popups[popups.length - 1];
    let py = y;
    if (last && Math.hypot(x - last.x, py - last.y) < 22) py -= 14;
    popups.push({ x, y: py, text, col, age: 0, ttl: o.ttl || (o.major ? 1.15 : 0.9), major: !!o.major, sub: o.sub || '', subCol: o.subCol || '' });
    if (popups.length > 8) popups.shift();
  };
  const resetBhFarm = () => { bhFarm = { key: '', name: '', x: 0, y: 0, r: 0, suck: 0, tickCd: 0, earned: 0, active: false }; };
  const offerGate = (vw, vh) => { if (!seatGates && seatPerks.length < 2) seatGates = makeSeatGates(vw, vh, seatPerks); };

  function refreshAnchors() {
    if (typeof getAnchors !== 'function') return;
    try {
      const a = getAnchors();
      if (a && typeof a === 'object') {
        anchors = { shields: Array.isArray(a.shields) ? a.shields : [], bullNodes: Array.isArray(a.bullNodes) ? a.bullNodes : [], bhNodes: Array.isArray(a.bhNodes) ? a.bhNodes : [], downCount: Number(a.downCount) || 0 };
      }
    } catch (err) { /* 忽略采样异常 */ }
  }

  function clearRun() {
    mode = 'normal'; stillTime = 0; dockAge = 0; outEdgeT = 0; veilAlpha = 0; manualStarted = false; smoothSpeed = 0; driveStance = resolveDriveStance(0); event = null; leverage = null; seatGates = null; fanBand = null;
    drops = []; shipTrail = []; slashes = []; wingmen = []; offsetX = 0; offsetY = 0; resetBhFarm();
  }

  function grantXp(xpGain, x, y, col, vw, vh) {
    if (!(xpGain > 0)) return;
    xp += xpGain;
    while (tier < SHIP_TIERS.length - 1 && xp >= SHIP_TIERS[tier + 1].xp) {
      tier += 1;
      if (SHIP_TIERS[tier].shield > 0) shieldHp = SHIP_TIERS[tier].shield;
      addPopup(x, y - 34, '⬆️ 升级 ' + SHIP_TIERS[tier].name + '!', col, { major: true });
      offerGate(vw, vh);
    }
  }

  function awardPoints(pts, xpGain, fuelGain, x, y, label, col, addCombo = true, useLev = true, vw = 1280, vh = 720, bandMult = 1, popupOpts = null) {
    if (event && event.kind === 'a_kill' && event.freezeGains) return 0;
    const lm = useLev && leverage ? leverage.mult : 1;
    const gained = Math.max(1, Math.round(pts * (lm > 1 ? lm : (feverT > 0 ? 1.25 : 1)) * bandMult));
    score += gained; fuel = clamp(fuel + fuelGain, 0, 100); fuelGrace = 0.25; lastScoreAt = playTime;
    if (addCombo) { combo += 1; if (combo > maxCombo) maxCombo = combo; if (score >= 180 && combo >= 15 && combo % 15 === 0) { feverT = 3.5; addPopup(x, y - 24, '🔥 ×' + combo + ' FEVER!', col, { major: true }); } }
    grantXp(xpGain, x, y, col, vw, vh);
    addPopup(x, y - 10, label ? (label + ' +' + gained) : ('+' + gained), col, popupOpts);
    if (useLev && leverage && leverage.oneShot && !leverage.fired) { leverage.fired = true; leverage.pendingZero = leverage.postZeroDelay; recorder.sample(playTime, score, fuel, leverage.mult, true); }
    return gained;
  }

  function settleStrategyPickup(drop, cols, vw, vh, bandMult = 1) {
    const key = STRAT_KIND_MAP[drop.kind] || 'brick';
    const res = resolveStrategyTrade(key, strategyLossStreaks[key] || 0);
    totalTrades += 1;
    strategyLossStreaks[key] = res.nextLossStreak;
    const dnaSub = res.dna ? (res.dna.tag + ' ' + (res.dna.delta > 0 ? '+' : '') + res.dna.delta) : '';
    const dnaSubCol = res.dna ? (res.dna.delta > 0 ? cols.warn : cols.down) : '';
    if (res.won) {
      const frozen = !!(event && event.kind === 'a_kill' && event.freezeGains);
      let applied = 0;
      if (frozen) {
        fuel = clamp(fuel + res.fuel, 0, 100); fuelGrace = 0.12; lastScoreAt = playTime;
        grantXp(res.xp, drop.x, drop.y, cols.fg, vw, vh);
      } else {
        const lm = leverage ? leverage.mult : 1;
        applied = Math.max(1, Math.round(res.delta * (lm > 1 ? lm : (feverT > 0 ? 1.25 : 1)) * bandMult));
        score += applied; fuel = clamp(fuel + res.fuel, 0, 100); fuelGrace = 0.12; lastScoreAt = playTime;
        combo += 1; if (combo > maxCombo) maxCombo = combo;
        if (score >= 180 && combo >= 15 && combo % 15 === 0) { feverT = 3.5; addPopup(drop.x, drop.y - 24, '🔥 ×' + combo + ' FEVER!', cols.warn, { major: true }); }
        grantXp(res.xp, drop.x, drop.y, cols.warn, vw, vh);
        if (key === 'brick') {
          addPopup(drop.x, drop.y - 10, res.label + '+' + applied, cols.fg, { major: false, sub: dnaSub, subCol: dnaSubCol });
        } else {
          const isBig = (key === 'b1' || key === 'b3') && applied >= 22;
          const popCol = key === 'b1' ? cols.up : (key === 'b3' ? cols.accent : cols.cyan);
          addPopup(drop.x, drop.y - 10, res.label + ' +' + applied, popCol, { major: isBig, sub: dnaSub, subCol: dnaSubCol });
          if (isBig) recorder.mark(playTime, score, key === 'b1' ? 'b1_win' : 'b3_win', key.toUpperCase() + '+' + applied);
        }
        if (leverage && leverage.oneShot && !leverage.fired) { leverage.fired = true; leverage.pendingZero = leverage.postZeroDelay; recorder.sample(playTime, score, fuel, leverage.mult, true); }
      }
      recorder.recordStrategy(key, true, applied, res.dna);
      return;
    }
    score = Math.max(0, score + res.delta);
    combo = 0; fuel = clamp(fuel + res.fuel, 0, 100); fuelGrace = 0.15; lastScoreAt = playTime;
    grantXp(res.xp, drop.x, drop.y, cols.down, vw, vh);
    addPopup(drop.x, drop.y - 10, res.label + (key === 'brick' ? '' : ' ') + res.delta, cols.down, { major: false, sub: dnaSub, subCol: dnaSubCol });
    recorder.recordStrategy(key, false, res.delta, res.dna);
  }

  function pickStrategyKey() {
    const counts = { brick: 0, b1: 0, b2: 0, b3: 0 };
    let totalStrat = 0;
    for (let i = 0; i < drops.length; i += 1) {
      const k = STRAT_KIND_MAP[drops[i].kind];
      if (k) { counts[k] += 1; totalStrat += 1; }
    }
    if (totalStrat >= 10) return null;
    let elig = STRAT_KEYS.filter((k) => counts[k] === 0 && (playTime - stratLastSpawn[k]) >= STRATEGY_DEFS[k].minCd);
    if (!elig.length) {
      elig = STRAT_KEYS.filter((k) => counts[k] < STRATEGY_DEFS[k].cap && (playTime - stratLastSpawn[k]) >= STRATEGY_DEFS[k].minCd);
    }
    if (!elig.length) return null;
    let totW = 0;
    for (let i = 0; i < elig.length; i += 1) totW += STRATEGY_DEFS[elig[i]].weight;
    let r = Math.random() * totW;
    for (let i = 0; i < elig.length; i += 1) {
      r -= STRATEGY_DEFS[elig[i]].weight;
      if (r <= 0) return elig[i];
    }
    return elig[elig.length - 1];
  }
  function triggerSelfDestruct(sx, sy, cols, reason = 'self_destruct', bhName = '') {
    const quiet = score <= 0 && recorder.getLive().peakScore <= 0 && reason === 'self_destruct';
    const count = quiet ? 8 : (reason === 'blackhole_boom' || reason === 'leverage_wipeout' || reason === 'diban_fail' ? 28 : 22);
    const pal = [cols.fg, cols.warn, cols.up, cols.cyan, cols.accent], shards = [];
    for (let i = 0; i < count; i += 1) {
      const a = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.3, spd = quiet ? (24 + Math.random() * 34) : (85 + Math.random() * 155);
      shards.push({ x: sx, y: sy, vx: Math.cos(a) * spd, vy: Math.sin(a) * spd, r: quiet ? 1.6 : (1.8 + Math.random() * 1.9), col: pal[i % pal.length] });
    }
    destructFx.push({ x: sx, y: sy, age: 0, ttl: quiet ? 0.45 : 0.6, quiet, shards }); if (destructFx.length > 4) destructFx.shift();
    const boomTag = reason === 'leverage_wipeout' ? '爆仓归零' : (reason === 'blackhole_boom' ? '黑洞爆仓' : (reason === 'diban_fail' ? '连跌停闷杀' : '耗尽自毁'));
    if (!quiet) recorder.mark(playTime, score, 'boom', boomTag);
    const report = recorder.finish({ t: playTime, score, fuel, maxCombo, tierName: SHIP_TIERS[tier].name, reason, bhName, weather });
    clearRun();
    if (!quiet) {
      const boomMsg = reason === 'blackhole_boom'
        ? ('💥 被「' + (bhName || '吸金主线') + '」吞噬爆仓!')
        : (reason === 'leverage_wipeout' ? '💥 高杠杆穿仓归零!' : (reason === 'diban_fail' ? '💀 翘板失败 · 连续跌停闷杀!' : '💥 能量耗尽 · 自毁'));
      addPopup(sx, sy - 16, boomMsg, reason === 'diban_fail' ? cols.down : cols.up, { major: true });
      if (typeof onCruiseEnd === 'function') { try { onCruiseEnd(report); } catch (err) { /* 忽略回调异常 */ } }
    } else popups = [];
  }

  function spawnDrop(vw, vh, kind, nearX, nearY, extra = null) {
    const ang = Math.random() * Math.PI * 2;
    let x = 40 + Math.random() * Math.max(40, vw - 80), y = 40 + Math.random() * Math.max(40, vh - 80);
    let vx = (Math.random() - 0.5) * 34, vy = (Math.random() - 0.5) * 34, r = 5.0, ttl = STRATEGY_DEFS.brick.ttl;
    if (kind === 'b1_star' || kind === 'b3_star') {
      r = 10.5; ttl = kind === 'b1_star' ? STRATEGY_DEFS.b1.ttl : STRATEGY_DEFS.b3.ttl;
      vx = (Math.random() - 0.5) * (kind === 'b1_star' ? 44 : 52); vy = (Math.random() - 0.5) * (kind === 'b1_star' ? 44 : 52);
    }
    if (nearX != null && nearY != null) {
      const dist = 130 + Math.random() * 75;
      x = clamp(nearX + Math.cos(ang) * dist, 36, Math.max(40, vw - 36)); y = clamp(nearY + Math.sin(ang) * dist, 36, Math.max(40, vh - 36));
      if (kind === 'diban_star') { r = 8.8; ttl = 5.5; }
    } else if (kind === 'asteroid' || kind === 'rumor_rock') {
      const top = Math.random() < 0.65;
      x = top ? Math.random() * vw : (Math.random() < 0.5 ? -16 : vw + 16); y = top ? -16 : Math.random() * vh * 0.6;
      const tx = vw * (0.2 + Math.random() * 0.6), ty = vh * (0.35 + Math.random() * 0.55), d = Math.hypot(tx - x, ty - y) || 1;
      const spd = kind === 'rumor_rock' ? 185 : (240 + Math.random() * 130);
      vx = ((tx - x) / d) * spd; vy = ((ty - y) / d) * spd; r = 11 + Math.random() * 3; ttl = 5.4;
    } else if (kind === 'meteor') { x = Math.random() * vw * 0.72; y = -12; vx = 185 + Math.random() * 140; vy = 135 + Math.random() * 100; r = 6; ttl = STRATEGY_DEFS.b2.ttl; }
    else if (kind === 'bullstar' || kind === 'fake_bull') {
      const left = Math.random() < 0.5; x = left ? 20 : Math.max(40, vw - 20); y = vh * (0.4 + Math.random() * 0.42);
      vx = (left ? 1 : -1) * (185 + Math.random() * 70); vy = -(105 + Math.random() * 70); r = 7.8; ttl = 4.6;
    } else if (kind === 'limitdown' || kind === 'limitdown_nuke') {
      y = -14; vx = (Math.random() - 0.5) * 26; vy = kind === 'limitdown_nuke' ? (210 + Math.random() * 70) : (120 + Math.random() * 50); r = 8.5; ttl = 7.2;
    } else if (kind === 'st_bomb') { y = -14; vx = (Math.random() - 0.5) * 70; vy = 78 + Math.random() * 44; r = 9.5; ttl = 8.5; }
    else if (kind === 'leverage' || kind === 'squeeze_pill') { y = -14; vx = (Math.random() - 0.5) * 40; vy = 82 + Math.random() * 34; r = 9.0; ttl = 7.8; }
    else if (kind === 'auction_chip') {
      const s = Math.floor(Math.random() * 4);
      x = s === 0 ? 14 : (s === 1 ? vw - 14 : Math.random() * vw); y = s === 2 ? 14 : (s === 3 ? vh - 14 : Math.random() * vh);
      const d = Math.hypot(vw * 0.5 - x, vh * 0.5 - y) || 1; vx = ((vw * 0.5 - x) / d) * 115; vy = ((vh * 0.5 - y) / d) * 115; r = 4.6; ttl = 6.2;
    }
    const trail = (kind === 'meteor' || kind === 'bullstar' || kind === 'fake_bull' || kind === 'asteroid') ? [{ x, y }] : null;
    drops.push({ kind, x, y, vx, vy, r, age: 0, ttl, phase: Math.random() * Math.PI * 2, grazed: false, revealed: false, scared: false, trail, ...(extra || {}) });
  }

  function startCruising(vx, vy, vw, vh) {
    refreshAnchors(); weather = detectWeatherFromAnchors(anchors); recorder.reset(weather); newsMgr.reset(); wingmenMgr.reset();
    clearRun(); mode = 'cruising'; popups = []; seatPerks = []; nodeCd.clear();
    score = 0; xp = 0; tier = 0; combo = 0; maxCombo = 0; shieldHp = 0; fuel = 100; fuelGrace = 0; playTime = 0; lastScoreAt = -99;
    feverT = 0; invulnT = 0; squeezeT = 0; squeezeChain = 0; slashCd = 0; dibanCd = 0; spawnCd = 0.72; bullCd = 16; levCd = 12; pillCd = 28; anchorCd = 0.25;
    boardStreak = 0; streakWinT = 0; aKillBaseScore = 0; tCount = 0; burnCarry = 0; nextEventAt = 30; lastEventKind = ''; nextAuctionAt = 60; foshanUsed = false;
    totalTrades = 0; strategyLossStreaks = { brick: 0, b1: 0, b2: 0, b3: 0 }; stratLastSpawn = { brick: 0, b1: -9, b2: -9, b3: -9 };
    spawnDrop(vw, vh, 'stardust', vx, vy);
  }
  function launchNow({ x, y, vw = 1280, vh = 720, cols } = {}) {
    const lx = Number.isFinite(x) ? x : vw * 0.5, ly = Number.isFinite(y) ? y : vh * 0.5;
    stillTime = 0; dockAge = 0; lastVx = lx; lastVy = ly; angle = -Math.PI * 0.25;
    startCruising(lx, ly, vw, vh); manualStarted = true; veilAlpha = 0.25; fuelGrace = 1.2;
    spawnDrop(vw, vh, 'stardust', lx, ly); spawnDrop(vw, vh, 'b1_star', lx, ly); spawnDrop(vw, vh, 'meteor'); spawnDrop(vw, vh, 'b3_star', lx, ly);
    stratLastSpawn = { brick: 0, b1: 0, b2: 0, b3: 0 };
    addPopup(lx, ly - 24, '🚀 紧急出击 · 今日「' + (weather ? weather.name : '轮动') + '」!', (cols && cols.warn) || 'currentColor', { major: true });
  }
  function exitCruise(reason) {
    const shouldEmit = score > 0 || recorder.getLive().peakScore > 0;
    const report = recorder.finish({ t: playTime, score, fuel, maxCombo, tierName: SHIP_TIERS[tier].name, reason: reason || 'interact', weather });
    clearRun(); popups = []; if (shouldEmit && typeof onCruiseEnd === 'function') { try { onCruiseEnd(report); } catch (err) { /* 忽略回调异常 */ } }
  }
  function recordTGraze(sx, sy, cols, vw, vh, label = '⚡ 擦弹做T') {
    tCount += 1; recorder.incHit('graze');
    const bonus = Math.round(BASE_REWARDS.tGraze * (weather ? weather.grazeBonus : 1) * (hasPerk('quant') ? 1.25 : 1));
    awardPoints(bonus, 5, hasPerk('quant') ? 9 : 4, sx, sy, label, cols.cyan, true, false, vw, vh);
    if (tCount % 5 === 0) {
      destructFx.push({ x: sx, y: sy, age: 0, ttl: 0.45, wave: true, shards: [] });
      for (let i = drops.length - 1; i >= 0; i -= 1) if (HOSTILE.has(drops[i].kind) && Math.hypot(drops[i].x - sx, drops[i].y - sy) <= 125) { drops[i].kind = 'stardust'; drops[i].r = 5; drops[i].vx *= 0.2; drops[i].vy *= 0.2; drops[i].trail = null; }
      addPopup(sx, sy - 28, '⚡ 做T满槽 · 清仓冲击波!', cols.cyan);
    }
  }

  function activateLeverage(mult, sx, sy, cols) {
    const cfg = getLeverageTier(mult);
    if (!cfg) return false;
    recorder.incHit('lev');
    if (cfg.openFeePct > 0) score = Math.max(0, Math.round(score * (1 - cfg.openFeePct)));
    if (cfg.mult === 4 && Math.random() < cfg.instantWipe) {
      score = Math.max(0, Math.round(score * (1 - cfg.spikeCut))); addPopup(sx, sy - 20, '⚡ 4×插针砍40%!', cols.up);
    } else if (cfg.mult >= 10 && Math.random() < cfg.instantWipe) {
      if (hasPerk('foshan') && !foshanUsed) {
        foshanUsed = true; fuel = Math.max(12, Math.round(fuel * 0.35)); score = Math.round(score * 0.5);
        addPopup(sx, sy - 24, '🦶 佛山无影脚 · 断臂保命!', cols.warn); return false;
      }
      score = 0; recorder.mark(playTime, 0, 'boom', cfg.mult + '×瞬归零');
      if (cfg.surviveFuel > 0) { fuel = cfg.surviveFuel; dibanCd = 0; addPopup(sx, sy - 24, '💥 10×进场瞬归零 · 残血速博翘板!', cols.up, { major: true }); return false; }
      triggerSelfDestruct(sx, sy, cols, 'leverage_wipeout'); return true;
    }
    leverage = { ...cfg, ttl: cfg.duration, pendingZero: 0, fired: false }; burnCarry = 0;
    recorder.mark(playTime, score, 'lev', cfg.mult + '×');
    addPopup(sx, sy - 22, '⚡ 开启 ' + cfg.name + '!', cfg.mult >= 10 ? cols.up : cols.warn);
    return false;
  }

  function updateBlackHoleFarming(sx, sy, vx, vy, vw, vh, dt, cols) {
    if (score < 20) return { sx, sy, boom: false };
    const cands = anchors.bhNodes.map((b) => ({ key: b.key, name: b.name || '吸金板块', x: b.cx, y: b.cy, r: b.r, outerR: b.r + 62, killR: Math.max(12, b.r * 0.62) }));
    if (event && event.kind === 'blackhole') cands.push({ key: event.key, name: event.name, x: event.x, y: event.y, r: event.killR, outerR: event.pullR, killR: event.killR });
    let hit = null, hitDist = Infinity;
    for (let i = 0; i < cands.length; i += 1) { const d = Math.hypot(cands[i].x - sx, cands[i].y - sy); if (d <= cands[i].outerR && d < hitDist) { hit = cands[i]; hitDist = d; } }
    if (hit) {
      if (!bhFarm.active || bhFarm.key !== hit.key) bhFarm = { key: hit.key, name: hit.name, x: hit.x, y: hit.y, r: hit.r, suck: 0.08, tickCd: 0.35, earned: 0, active: true };
      else { bhFarm.x = hit.x; bhFarm.y = hit.y; bhFarm.r = hit.r; }
      const dist = hitDist || 1, pull = (0.22 + bhFarm.suck * 1.25) * (1 - dist / hit.outerR) * 135 * dt;
      offsetX += ((hit.x - sx) / dist) * pull; offsetY += ((hit.y - sy) / dist) * pull;
      sx = clamp(vx + offsetX, 16, Math.max(20, vw - 16)); sy = clamp(vy + offsetY, 16, Math.max(20, vh - 16));
      bhFarm.suck += dt * (0.24 + 0.28 * Math.max(0, 1 - dist / hit.outerR)); bhFarm.tickCd -= dt;
      if (bhFarm.tickCd <= 0 && bhFarm.earned < BASE_REWARDS.bhCap) {
        bhFarm.tickCd = 0.45;
        const pts = Math.min(BASE_REWARDS.bhCap - bhFarm.earned, Math.round(6 + bhFarm.suck * 12));
        bhFarm.earned += awardPoints(pts, 6, 6, sx, sy, '💰 ' + bhFarm.name, cols.warn, false, false, vw, vh);
      }
      if (Math.hypot(hit.x - sx, hit.y - sy) <= hit.killR || bhFarm.suck >= 1.0) { triggerSelfDestruct(sx, sy, cols, 'blackhole_boom', bhFarm.name); return { sx, sy, boom: true }; }
      return { sx, sy, boom: false };
    }
    if (bhFarm.active) {
      if (bhFarm.earned > 0) {
        const peak = bhFarm.suck >= 0.70;
        awardPoints(peak ? BASE_REWARDS.bhExitPeak : BASE_REWARDS.bhExitSafe, peak ? 22 : 12, peak ? 22 : 14, sx, sy, peak ? '🔥 极限逃顶' : '🏆 落袋为安', cols.cyan, true, false, vw, vh);
        recorder.incHit('escape'); recorder.mark(playTime, score, 'escape', peak ? '逃顶' : '落袋');
        if (peak) offerGate(vw, vh);
      }
      resetBhFarm();
    }
    return { sx, sy, boom: false };
  }

  function updateFx(ctx, dt, cols) {
    const drag = Math.pow(0.9, dt * 60);
    for (let i = destructFx.length - 1; i >= 0; i -= 1) {
      const fx = destructFx[i]; fx.age += dt;
      if (fx.age >= fx.ttl) { destructFx.splice(i, 1); continue; }
      for (let k = 0; k < fx.shards.length; k += 1) { const sh = fx.shards[k]; sh.x += sh.vx * dt; sh.y += sh.vy * dt; sh.vx *= drag; sh.vy *= drag; }
    }
    for (let i = slashes.length - 1; i >= 0; i -= 1) { slashes[i].age += dt; if (slashes[i].age >= slashes[i].ttl) slashes.splice(i, 1); }
    for (let i = popups.length - 1; i >= 0; i -= 1) { popups[i].age += dt; popups[i].y -= 20 * dt; if (popups[i].age >= popups[i].ttl) popups.splice(i, 1); }
    if (ctx) { drawSlashArc(ctx, slashes, cols); drawDestructFx(ctx, destructFx, cols); drawPopups(ctx, popups, cols); }
  }

  function updateAndRender({ ctx, vw = 1280, vh = 720, dt = 0.016, t = 0, isVivid = false, pointer, cols, scale = 1, foreground = true, idleSec = 30 }) {
    const insideWin = !!(pointer && pointer.vInside && pointer.vx > -500);
    const ptrOk = insideWin && !pointer.suppress;
    if (mode === 'cruising') {
      if (!foreground || idleSec <= 0) { exitCruise('blur'); updateFx(ctx, dt, cols); return false; }
      if (!insideWin) {
        outEdgeT += dt;
        if (outEdgeT >= 2.5) { exitCruise('blur'); updateFx(ctx, dt, cols); return false; }
      } else {
        outEdgeT = 0;
      }
    } else if (!(foreground && idleSec > 0 && ptrOk && !pointer.onChart)) {
      stillTime = 0; if (mode === 'docked') { mode = 'normal'; dockAge = 0; }
      updateFx(ctx, dt, cols); return false;
    }
    const vx = insideWin ? pointer.vx : (lastVx > -500 ? lastVx : vw * 0.5);
    const vy = insideWin ? pointer.vy : (lastVy > -500 ? lastVy : vh * 0.5);
    if (mode === 'normal') {
      stillTime = (lastVx > -500 ? Math.hypot(vx - lastVx, vy - lastVy) : 99) < 2.5 ? (stillTime + dt) : 0; lastVx = vx; lastVy = vy;
      if (stillTime >= idleSec) { mode = 'docked'; dockAge = 0; dockX = vx; dockY = vy; angle = -Math.PI * 0.25; }
      updateFx(ctx, dt, cols); return false;
    }
    if (mode === 'docked') {
      dockAge += dt; lastVx = vx; lastVy = vy;
      if (Math.hypot(vx - dockX, vy - dockY) >= 6) startCruising(vx, vy, vw, vh);
      else { if (ctx) drawShip(ctx, { x: dockX, y: dockY, angle, tier: 0, mode: 'docked', fever: 0, lowFuel: false, fuel: 100, shieldHp: 0, t, dockAge, cols }); updateFx(ctx, dt, cols); return true; }
    }

    playTime += dt; feverT = Math.max(0, feverT - dt); invulnT = Math.max(0, invulnT - dt);
    if (squeezeT > 0) { squeezeT = Math.max(0, squeezeT - dt); if (squeezeT === 0) squeezeChain = 0; }
    slashCd = Math.max(0, slashCd - dt); dibanCd = Math.max(0, dibanCd - dt); bullCd = Math.max(0, bullCd - dt); levCd = Math.max(0, levCd - dt); pillCd = Math.max(0, pillCd - dt);
    if (streakWinT > 0) { streakWinT = Math.max(0, streakWinT - dt); if (streakWinT === 0) boardStreak = 0; }
    const dxMove = vx - lastVx, dyMove = vy - lastVy, moveDist = Math.hypot(dxMove, dyMove), prevX = lastVx > -500 ? lastVx : vx, prevY = lastVy > -500 ? lastVy : vy;
    if (moveDist > 1.2) { let diff = Math.atan2(dyMove, dxMove) - angle; while (diff > Math.PI) diff -= Math.PI * 2; while (diff < -Math.PI) diff += Math.PI * 2; angle += diff * Math.min(1, dt * 14); }
    lastVx = vx; lastVy = vy; const relax = Math.exp(-3.2 * dt); offsetX *= relax; offsetY *= relax;
    let sx = clamp(vx + offsetX, 16, Math.max(20, vw - 16)), sy = clamp(vy + offsetY, 16, Math.max(20, vh - 16));
    if (moveDist / Math.max(0.008, dt) > 1350 && slashCd <= 0 && fuel > 14) {
      let cut = 0;
      for (let i = drops.length - 1; i >= 0; i -= 1) if (HOSTILE.has(drops[i].kind) && Math.hypot(drops[i].x - sx, drops[i].y - sy) <= 58) { drops.splice(i, 1); cut += 1; }
      if (cut > 0) { slashCd = 0.55; fuel = Math.max(6, fuel - 8); slashes.push({ x0: prevX, y0: prevY, x1: sx, y1: sy, age: 0, ttl: 0.24 }); addPopup(sx, sy - 20, '✂️ 割肉斩仓 ×' + cut, cols.up); }
    }
    for (let i = shipTrail.length - 1; i >= 0; i -= 1) { shipTrail[i].age += dt; if (shipTrail[i].age >= shipTrail[i].ttl) shipTrail.splice(i, 1); }
    const ca = Math.cos(angle), sa = Math.sin(angle), tailX = sx - ca * 10, tailY = sy - sa * 10, lastTr = shipTrail[shipTrail.length - 1];
    if (!lastTr || Math.hypot(tailX - lastTr.x, tailY - lastTr.y) >= 2.2) {
      const wing = 10 + tier * 2.4; shipTrail.push({ x: tailX, y: tailY, lx: sx - ca * 7 - sa * wing, ly: sy - sa * 7 + ca * wing, rx: sx - ca * 7 + sa * wing, ry: sy - sa * 7 - ca * wing, age: 0, ttl: 0.3 });
      if (shipTrail.length > 20) shipTrail.shift();
    }
    if (!fanBand && score >= 160 && playTime >= 30 && (!event || event.kind === 'blackhole')) fanBand = createFanBand(vw, vh);
    const bandRes = stepFanBand(fanBand, { dt, sx, sy, vw, vh, speedScale: weather && weather.id === 'fan' ? 1.25 : 1 });
    if (bandRes.caughtLastStick) { score = Math.max(0, score - 18); fuel = Math.max(6, fuel - 8); addPopup(sx, sy - 16, '🌀 接最后一棒 -18', cols.down); }
    const instSpeed = moveDist / Math.max(0.008, dt);
    smoothSpeed += (Math.min(1400, instSpeed) - smoothSpeed) * Math.min(1, dt * 10);
    driveStance = resolveDriveStance(smoothSpeed);
    if (fuelGrace > 0) fuelGrace = Math.max(0, fuelGrace - dt);
    else {
      const baseDrain = (totalTrades === 0 && !manualStarted) ? 12.5 : (driveStance.rate * (feverT > 0 ? 0.72 : 1));
      fuel = Math.max(0, fuel - baseDrain * bandRes.fuelScale * dt);
    }
    if (leverage) {
      burnCarry += (leverage.burnBase + leverage.burnPct * score) * (hasPerk('yuzhang') ? 0.75 : 1) * dt;
      if (burnCarry >= 1) { const dropPts = Math.floor(burnCarry); burnCarry -= dropPts; score = Math.max(0, score - dropPts); }
      if (leverage.pendingZero > 0) {
        leverage.pendingZero -= dt;
        if (leverage.pendingZero <= 0) {
          const sv = leverage.surviveFuel, lm = leverage.mult; score = 0; leverage = null; recorder.mark(playTime, 0, 'boom', lm + '×强平');
          if (sv > 0) { fuel = sv; addPopup(sx, sy - 24, '💥 10×强平归零 · 速抢地天板!', cols.up); }
          else { triggerSelfDestruct(sx, sy, cols, 'leverage_wipeout'); updateFx(ctx, dt, cols); return false; }
        }
      } else if ((leverage.ttl -= dt) <= 0) {
        if (leverage.oneShot) { score = 0; leverage = null; triggerSelfDestruct(sx, sy, cols, 'leverage_wipeout'); updateFx(ctx, dt, cols); return false; }
        const lm = leverage.mult; leverage = null; addPopup(sx, sy - 16, '✅ ' + lm + '×平仓落袋!', cols.cyan, { major: lm >= 10 });
      }
    }
    anchorCd -= dt; if (anchorCd <= 0) { anchorCd = 1.2; refreshAnchors(); }
    if (score >= 90) for (let i = 0; i < anchors.bullNodes.length; i += 1) {
      const b = anchors.bullNodes[i];
      if (Math.hypot(sx - b.cx, sy - b.cy) <= 32 && playTime >= (nodeCd.get(b.key) || 0)) { nodeCd.set(b.key, playTime + 12.0); spawnDrop(vw, vh, 'stardust', b.cx, b.cy); spawnDrop(vw, vh, 'stardust', b.cx, b.cy); addPopup(b.cx, b.cy - 12, '🔴 红盘星泉!', cols.up); }
    }
    if (seatGates) { const sg = checkSeatGateHit(seatGates, sx, sy, dt); if (sg.hit) { seatPerks.push(sg.hit.id); addPopup(sx, sy - 26, '🃏 签约 ' + sg.hit.name + '!', cols.warn); seatGates = null; } else if (sg.expired) seatGates = null; }

    // 单主事件调度 + 小作文 + 黑洞 + 地天板 + 僚机
    const activeScoring = (score > 0 || totalTrades > 0) && (playTime - lastScoreAt) <= 5.0;
    if (!event && playTime >= nextAuctionAt && activeScoring) { nextAuctionAt = playTime + 60; event = makeAuctionEvent(vw, vh); }
    else if (!event && playTime >= nextEventAt && activeScoring) {
      if (score >= 280 && playTime >= 50 && lastEventKind === 'storm') {
        const sideX = sx < vw * 0.5 ? vw * (0.66 + Math.random() * 0.16) : vw * (0.16 + Math.random() * 0.16);
        const sideY = clamp(vh * (0.25 + Math.random() * 0.5), 90, Math.max(100, vh - 90));
        const name = BH_THEMES[Math.floor(Math.random() * BH_THEMES.length)];
        event = { kind: 'blackhole', key: 'boss_bh_' + Math.round(playTime), name, age: 0, ttl: 8.5, x: sideX, y: sideY, vx: (Math.random() - 0.5) * 24, vy: (Math.random() - 0.5) * 20, pullR: 215, killR: 30 };
        lastEventKind = 'blackhole'; addPopup(sideX, sideY - 38, '🕳️ 「' + name + '」吸金黑洞现身!', cols.warn);
      } else if (score >= 160 && playTime >= 30) {
        refreshAnchors(); event = makeStormEvent(anchors, vw, vh); lastEventKind = 'storm';
        wingmenMgr.scatter('股灾快跑!'); addPopup(sx, sy - 28, '🐻 熊市股灾预警 · 快躲进村委会!', cols.cyan);
      }
    }

    let eventBanner = '', shieldPhase = 'protect', activeShields = [];
    if (event && event.kind === 'storm') {
      const r = stepStormEvent(event, { dt, sx, sy, vw, vh, anchors, cols, scale, asteroidCount: drops.filter((d) => d.kind === 'asteroid').length, spawnDrop: (k) => spawnDrop(vw, vh, k), addPopup, addFuel: (df, gr) => { fuel = clamp(fuel + df, 0, 100); fuelGrace = Math.max(fuelGrace, gr || 0); }, drainFuel: (df) => { fuel = Math.max(0, fuel - df); fuelGrace = 0; return fuel <= 0; }, awardPoints: (p, xpg, fg, x, y, lbl, c, ac) => awardPoints(p, xpg, fg, x, y, lbl, c, ac, false, vw, vh), onEscape: () => { recorder.incHit('escape'); recorder.mark(playTime, score, 'escape', '离场'); } });
      eventBanner = r.banner; shieldPhase = r.shieldPhase; activeShields = r.shields;
      if (r.drainedOut) { triggerSelfDestruct(sx, sy, cols, 'storm_drain'); updateFx(ctx, dt, cols); return false; }
      if (r.done) { event = null; nextEventAt = playTime + 24; }
    } else if (event && event.kind === 'a_kill') {
      const r = stepAKillEvent(event, { dt, sx, sy, cols, spawnDrop: (k) => spawnDrop(vw, vh, k), addPopup, deductScore: (loss, fLoss) => { const d = Math.min(score, loss); score = Math.max(0, score - d); fuel = Math.max(0, fuel - fLoss); return d; }, refundScore: (ref) => { score += ref; }, onStart: () => { recorder.incHit('aKill'); recorder.mark(playTime, score, 'a_kill', 'A杀'); } });
      eventBanner = r.banner;
      if (fuel <= 0) { triggerSelfDestruct(sx, sy, cols, event.chainFail ? 'diban_fail' : 'a_kill'); updateFx(ctx, dt, cols); return false; }
      if (r.done) { event = null; nextEventAt = playTime + 20; }
    } else if (event && event.kind === 'auction') {
      const r = stepAuctionEvent(event, { dt, vw, cols, dropCount: drops.length, spawnDrop: (k) => spawnDrop(vw, vh, k), addPopup });
      eventBanner = r.banner; if (r.done) event = null;
    } else if (event && event.kind === 'blackhole') {
      event.age += dt; eventBanner = '🕳️ ' + event.name + '吸金黑洞 · 贪心必爆仓!';
      event.x = clamp(event.x + event.vx * dt, 70, Math.max(80, vw - 70)); event.y = clamp(event.y + event.vy * dt, 70, Math.max(80, vh - 70));
      if (event.age >= event.ttl) { event = null; nextEventAt = playTime + 24; }
    }

    const newsRes = newsMgr.update(dt, score);
    if (!eventBanner && newsRes.banner) eventBanner = newsRes.banner;
    if (newsRes.debunk) {
      addPopup(vw * 0.5, 62, '📢 ' + newsRes.debunk.text, cols.down);
      if (newsRes.debunk.effect === 'limitdown_burst') { spawnDrop(vw, vh, 'limitdown'); spawnDrop(vw, vh, 'limitdown'); }
      else if (newsRes.debunk.effect === 'fakebull_drop') spawnDrop(vw, vh, 'fake_bull');
      spawnDrop(vw, vh, 'rumor_rock');
    }
    const bhRes = updateBlackHoleFarming(sx, sy, vx, vy, vw, vh, dt, cols);
    if (bhRes.boom) { updateFx(ctx, dt, cols); return false; }
    sx = bhRes.sx; sy = bhRes.sy;
    if (fuel <= 18 && (score >= 60 || recorder.getLive().peakScore >= 60) && dibanCd <= 0 && !drops.some((d) => d.kind === 'diban_star')) {
      dibanCd = 25; spawnDrop(vw, vh, 'diban_star', sx, sy); addPopup(vw * 0.5, 58, '⚡ 濒死翘板现身 · 博地天板或连跌停!', cols.up, { major: true });
    }
    wingmen = wingmenMgr.update(dt, { sx, sy, angle, tier, boardStreak, vw, vh, panic: !!(event && (event.kind === 'storm' || event.kind === 'a_kill')) });
    if (fuel <= 0) { triggerSelfDestruct(sx, sy, cols, 'self_destruct'); updateFx(ctx, dt, cols); return false; }
    spawnCd -= dt;
    const stratCount = drops.filter((d) => STRAT_DROPS.has(d.kind)).length;
    const specialCount = drops.filter((d) => d.kind !== 'asteroid' && !STRAT_DROPS.has(d.kind)).length;
    if (spawnCd <= 0) {
      if (totalTrades === 0 && !manualStarted) {
        if (stratCount < 2) { spawnDrop(vw, vh, 'stardust', sx, sy); stratLastSpawn.brick = playTime; }
        spawnCd = 1.6;
      } else if (feverT > 0) {
        if (stratCount < 8) { spawnDrop(vw, vh, 'meteor'); stratLastSpawn.b2 = playTime; }
        spawnCd = 0.52;
      } else {
        const r = Math.random(), bw = weather ? weather.bullWeight : 1, dw = weather ? weather.bearWeight : 1;
        let spawnedSpecial = false;
        if (specialCount < 4) {
          if (score >= 90 && pillCd <= 0 && r < 0.04) { pillCd = 34; spawnDrop(vw, vh, 'squeeze_pill'); spawnedSpecial = true; }
          else if ((score >= 45 || playTime >= 15) && levCd <= 0 && !leverage && r < 0.11) {
            levCd = 16 + Math.random() * 6; const pool = [3];
            if (score >= 90) pool.push(4); if (score >= 160) pool.push(10); if (score >= 280) pool.push(20);
            spawnDrop(vw, vh, 'leverage', null, null, { mult: pool[Math.floor(Math.random() * pool.length)] });
            spawnedSpecial = true;
          } else if ((score >= 90 || playTime >= 25) && bullCd <= 0 && r < 0.06 * bw) {
            bullCd = boardStreak >= 1 ? (10 + Math.random() * 4) : (18 + Math.random() * 8);
            spawnDrop(vw, vh, Math.random() < (score >= 280 ? Math.min(0.55, 0.25 + boardStreak * 0.12) : 0) ? 'fake_bull' : 'bullstar');
            addPopup(vw * 0.5, 58, '📈 涨停异动 · 速辨真伪!', cols.up, { major: true });
            spawnedSpecial = true;
          } else if ((score >= 90 || playTime >= 25) && r < 0.14 * dw) { spawnDrop(vw, vh, 'st_bomb'); spawnedSpecial = true; }
          else if ((score >= 45 || playTime >= 15) && r < 0.26 * dw) { spawnDrop(vw, vh, 'limitdown'); spawnedSpecial = true; }
        }
        if (!spawnedSpecial) {
          const stratKey = pickStrategyKey();
          if (stratKey) {
            spawnDrop(vw, vh, STRATEGY_DEFS[stratKey].dropKind);
            stratLastSpawn[stratKey] = playTime;
          }
        }
        spawnCd = 0.62;
      }
    }

    // 掉落物物理与碰撞结算
    const magR = (event && event.kind === 'a_kill' && event.freezeGains) ? 0 : (SHIP_TIERS[tier].magnet + (hasPerk('yuzhang') ? 24 : 0));
    const grazeR = 42 * (hasPerk('quant') ? 1.25 : 1), escortBonus = wingmenMgr.getActiveCount() * 18;
    const shipInShield = activeShields.some((s) => inRect(sx, sy, s));

    for (let i = drops.length - 1; i >= 0; i -= 1) {
      const d = drops[i]; d.age += dt;
      d.scared = squeezeT > 0 && (d.kind === 'limitdown' || d.kind === 'limitdown_nuke' || d.kind === 'asteroid');
      if (d.scared) { const dd = Math.hypot(d.x - sx, d.y - sy) || 1; d.vx = ((d.x - sx) / dd) * 145; d.vy = ((d.y - sy) / dd) * 145; }
      else if (d.kind === 'bullstar' || (d.kind === 'fake_bull' && !d.revealed)) {
        const bd = Math.hypot(d.x - sx, d.y - sy);
        if (d.kind === 'fake_bull' && bd < 75) {
          d.revealed = true; const dd = bd || 1; d.vx = ((sx - d.x) / dd) * 215; d.vy = ((sy - d.y) / dd) * 215;
          wingmenMgr.scatter('炸板快跑!'); addPopup(d.x, d.y - 16, '💣 炸板诱多!', cols.down);
        } else if (bd > 1 && bd < 130) { d.vx += ((d.x - sx) / bd) * 65 * dt; d.vy += ((d.y - sy) / bd) * 65 * dt; }
        if (!d.revealed) d.vy -= 20 * dt;
      }
      d.x += d.vx * dt; d.y += d.vy * dt;
      if (d.kind === 'b3_star') d.x += Math.sin(d.age * 3.2 + d.phase) * 14 * dt;
      if (d.trail) { d.trail.push({ x: d.x, y: d.y }); if (d.trail.length > 6) d.trail.shift(); }
      if (d.age >= d.ttl || d.x < -70 || d.x > vw + 70 || d.y < -70 || d.y > vh + 70) { drops.splice(i, 1); continue; }

      const dist = Math.hypot(sx - d.x, sy - d.y);
      if (d.scared && dist <= 22 + d.r) {
        const sm = Math.min(4, 1 << Math.min(2, squeezeChain)); squeezeChain += 1; recorder.incHit('squeeze');
        awardPoints(BASE_REWARDS.squeezeBase * sm, 10, 12, d.x, d.y, '💊 轧空 ×' + sm, cols.warn, true, false, vw, vh); drops.splice(i, 1); continue;
      }
      if (d.kind === 'asteroid' || d.kind === 'rumor_rock') {
        if (d.kind === 'asteroid' && shipInShield && shieldPhase !== 'drain' && activeShields.some((s) => inRect(d.x, d.y, s))) {
          awardPoints(BASE_REWARDS.block, 6, 12, d.x, d.y, '🛡️ 护盘格挡', cols.cyan, true, false, vw, vh); drops.splice(i, 1); continue;
        }
        if (dist < 18 + d.r * 0.45 && invulnT <= 0) {
          if (shieldHp > 0) { shieldHp = 0; addPopup(sx, sy - 16, '🛡️ 旗舰护盾抵挡!', cols.cyan); }
          else { combo = 0; fuel = Math.max(8, fuel - 20); score = Math.max(0, score - 22); if (tier > 0) { tier -= 1; xp = SHIP_TIERS[tier].xp; } addPopup(sx, sy - 14, d.kind === 'rumor_rock' ? '📉 辟谣重锤 -22' : '🐻 股灾重创!', cols.up); }
          drops.splice(i, 1); continue;
        }
        if (!d.grazed && dist < grazeR + 4) { d.grazed = true; recordTGraze(sx, sy, cols, vw, vh, '⚡ 躲过砸盘'); }
        continue;
      }
      if (d.kind === 'limitdown' || d.kind === 'limitdown_nuke' || (d.kind === 'fake_bull' && d.revealed)) {
        if (dist <= 20 + d.r && invulnT <= 0) {
          const loss = Math.round(Math.max(BASE_REWARDS.limitdownFloor, score * BASE_REWARDS.limitdownPct) * (leverage ? leverage.penaltyScale : 1));
          score = Math.max(0, score - loss); combo = 0; boardStreak = 0; fuel = Math.max(6, fuel - 18);
          if (d.kind === 'limitdown_nuke' && event && event.kind === 'a_kill') event.nukeHits += 1;
          recorder.incHit('limitdown'); recorder.mark(playTime, score, 'limitdown', '跌停-' + loss); wingmenMgr.scatter('先核为敬!');
          addPopup(d.x, d.y - 12, (d.kind === 'fake_bull' ? '💣 炸板大面 -' : '💚 吃跌停 -') + loss, cols.down); drops.splice(i, 1); continue;
        }
        if (!d.grazed && dist < grazeR) { d.grazed = true; recordTGraze(sx, sy, cols, vw, vh, d.kind === 'fake_bull' ? '🧠 识破诱多' : '⚡ 擦弹做T'); }
        continue;
      }
      if (d.kind === 'st_bomb') {
        if (dist <= 20 + d.r && invulnT <= 0) {
          const shieldUsed = shieldHp > 0;
          if (shieldUsed) shieldHp = 0; else { fuel = fuel <= 4 ? 0 : fuel * 0.5; fuelGrace = 0; }
          const stLoss = Math.round(Math.max(BASE_REWARDS.stFloor, score * BASE_REWARDS.stPct) * (leverage ? leverage.penaltyScale : 1) * (shieldUsed ? 0.5 : 1));
          score = Math.max(0, score - stLoss); combo = 0; boardStreak = 0; xp = Math.max(SHIP_TIERS[tier].xp, xp - Math.round((xp - SHIP_TIERS[tier].xp) * 0.15));
          recorder.incHit('st'); recorder.mark(playTime, score, 'st', 'ST-' + stLoss); wingmenMgr.scatter('踩雷撤退!');
          addPopup(d.x, d.y - 14, '⚠️ 踩雷ST -' + stLoss + (shieldUsed ? '(护盾保能)' : ' · 能量砍半!'), cols.warn); drops.splice(i, 1);
          if (fuel <= 0) { triggerSelfDestruct(sx, sy, cols, 'self_destruct'); updateFx(ctx, dt, cols); return false; }
          continue;
        }
        if (!d.grazed && dist < grazeR) { d.grazed = true; recordTGraze(sx, sy, cols, vw, vh, '🛡️ 排雷做T'); }
        continue;
      }
      if (d.kind !== 'bullstar' && d.kind !== 'fake_bull' && magR > 0 && dist < magR && dist > 1) {
        const pull = (1 - dist / magR) * 260 * dt; d.x += ((sx - d.x) / dist) * pull; d.y += ((sy - d.y) / dist) * pull;
      }
      if (dist <= 20 + d.r + ((d.kind === 'stardust' || d.kind === 'auction_chip') ? escortBonus : 0)) {
        drops.splice(i, 1);
        if (d.kind === 'leverage') { if (activateLeverage(d.mult || 3, sx, sy, cols)) { updateFx(ctx, dt, cols); return false; } }
        else if (d.kind === 'squeeze_pill') { squeezeT = 4.5; squeezeChain = 0; addPopup(d.x, d.y - 14, '💊 神秘资金进场 · 暴力轧空!', cols.warn); }
        else if (d.kind === 'diban_star') {
          if (Math.random() < DIBAN_SUCCESS_PROB) {
            fuel = Math.max(fuel, 65); invulnT = 2.5; recorder.incHit('ditian'); recorder.mark(playTime, score, 'ditian', '地天板');
            for (let j = drops.length - 1; j >= 0; j -= 1) if ((HOSTILE.has(drops[j].kind) || drops[j].kind === 'asteroid') && Math.hypot(drops[j].x - sx, drops[j].y - sy) <= 185) drops.splice(j, 1);
            awardPoints(28, 20, 0, sx, sy, '🔥 地天板反杀!', cols.up, true, false, vw, vh, 1, { major: true });
          } else {
            const loss = Math.round(Math.max(BASE_REWARDS.limitdownFloor, score * 0.22));
            score = Math.max(0, score - loss); combo = 0; boardStreak = 0; fuel = Math.max(0, fuel - 8);
            recorder.incHit('limitdown'); recorder.mark(playTime, score, 'limitdown', '连跌停-' + loss); wingmenMgr.scatter('翘板失败快逃!');
            if (fuel <= 0) { triggerSelfDestruct(sx, sy, cols, 'diban_fail'); updateFx(ctx, dt, cols); return false; }
            addPopup(sx, sy - 16, '💀 翘板失败 · 连续跌停 -' + loss + '!', cols.down, { major: true });
            spawnDrop(vw, vh, 'limitdown_nuke'); spawnDrop(vw, vh, 'limitdown_nuke');
            if (!event) event = makeLimitDownChainEvent(score, playTime);
          }
        } else if (d.kind === 'bullstar') {
          if (boardStreak === 0) aKillBaseScore = score; boardStreak += 1; streakWinT = 32;
          awardPoints(BASE_REWARDS.bullstar[Math.min(3, boardStreak - 1)] * (hasPerk('chen') ? 1.4 : 1), BASE_REWARDS.bullstarXp, BASE_REWARDS.bullstarFuel, d.x, d.y, '🚀 ' + boardStreak + '连板', cols.up, true, true, vw, vh, bandRes.scoreMult, { major: true });
          recorder.incHit('bull'); recorder.mark(playTime, score, 'bull', boardStreak + '板');
          if (boardStreak >= 2 && !event && Math.random() < Math.min(1, (AKILL_PROBS[Math.min(5, boardStreak)] || 0) + (hasPerk('chen') ? 0.10 : 0))) {
            event = makeAKillEvent(aKillBaseScore, score, playTime); boardStreak = 0; wingmenMgr.scatter('A杀快跑!');
          }
        } else if (STRAT_DROPS.has(d.kind)) {
          settleStrategyPickup(d, cols, vw, vh, bandRes.scoreMult);
        } else if (d.kind === 'auction_chip') awardPoints(BASE_REWARDS.auctionChip, 4, 8, d.x, d.y, '✦ 尾盘筹码', cols.warn, true, true, vw, vh, bandRes.scoreMult);
      }
    }

    const targetVeil = (manualStarted || score > 0 || totalTrades > 0) ? 0.62 : 0;
    veilAlpha += (targetVeil - veilAlpha) * Math.min(1, dt * 8);
    recorder.sample(playTime, score, fuel, levMult());
    if (ctx) {
      if (veilAlpha > 0.01) { ctx.globalAlpha = veilAlpha; ctx.fillStyle = cols.bg; ctx.fillRect(0, 0, vw, vh); }
      if (fanBand) drawFanBand(ctx, fanBand, t, cols);
      if (event && event.kind === 'storm') drawCardShields(ctx, event.shields, t, cols, shieldPhase);
      if (event && event.kind === 'blackhole') drawRogueBlackHole(ctx, event, t, cols);
      if (bhFarm.active) drawBhFarmFx(ctx, bhFarm, sx, sy, t, cols);
      if (seatGates) drawSeatGates(ctx, seatGates, t, cols);
      for (let i = 0; i < drops.length; i += 1) drawDrop(ctx, drops[i], t, cols);
      drawWingmen(ctx, wingmen, t, cols); drawShipTrail(ctx, shipTrail, tier, feverT, cols, levMult(), squeezeT);
      drawShip(ctx, { x: sx, y: sy, angle, tier, mode: 'cruising', fever: feverT, lowFuel: fuel <= 25, fuel, shieldHp, t, cols, levMult: levMult(), squeezeT, magnetR: magR, invulnT, driveStance });
      drawCruiseHud(ctx, vw, vh, { score, tier, tierName: SHIP_TIERS[tier].name, combo, feverT, fuel, t, playTime, eventBanner, leverage, squeezeT, weather, tCount, boardStreak, seatPerks, driveStance, outEdgeRemain: outEdgeT > 0.35 ? Math.max(0, 2.5 - outEdgeT) : 0 }, cols);
    }
    updateFx(ctx, dt, cols); return true;
  }
  return {
    updateAndRender, launchNow,
    onInteract(reason) { stillTime = 0; dockAge = 0; if (mode === 'docked') mode = 'normal'; else if (mode === 'cruising') exitCruise(reason || 'interact'); },
    isCruising() { return mode !== 'normal' || destructFx.length > 0; },
    getState() { return { mode, stillTime, dockAge, outEdgeT, veilAlpha, smoothSpeed, driveStance, score, xp, tier, tierName: SHIP_TIERS[tier].name, combo, maxCombo, shieldHp, fuel, playTime, feverT, drops, event, destructFx, shipTrail, bhFarm, leverage, boardStreak, tCount, squeezeT, wingmen, seatPerks, seatGates, fanBand, weather, recorder, totalTrades, strategyLossStreaks: { ...strategyLossStreaks } }; },
    destroy() { clearRun(); popups = []; seatPerks = []; nodeCd.clear(); },
  };
}
