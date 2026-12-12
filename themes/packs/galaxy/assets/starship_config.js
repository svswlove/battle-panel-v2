// 星河巡礼「星河巡航」反通胀数值表、多档杠杆、游资光门、情绪天气与毒舌段位（零裸色、纯数据模块）

export const SHIP_TIERS = [
  { level: 1, name: '侦察星梭', xp: 0, magnet: 0, shield: 0 },
  { level: 2, name: '双翼星舰', xp: 95, magnet: 0, shield: 0 },
  { level: 3, name: '光翼巡洋舰', xp: 230, magnet: 52, shield: 0 },
  { level: 4, name: '银河旗舰', xp: 440, magnet: 74, shield: 1 },
];

export const BASE_REWARDS = {
  stardust: { pts: 7, xp: 11, fuel: 10 },
  meteor: { pts: 9, xp: 15, fuel: 14 },
  bullstar: [36, 48, 60, 75],
  bullstarXp: 28,
  bullstarFuel: 24,
  block: 5,
  graze: 12,
  disarm: 8,
  escapeTaper: 18,
  tGraze: 8,
  squeezeBase: 14,
  auctionChip: 4,
  bhExitSafe: 15,
  bhExitPeak: 32,
  bhCap: 120,
  limitdownFloor: 25,
  limitdownPct: 0.12,
  stFloor: 30,
  stPct: 0.18,
};

export const DIBAN_SUCCESS_PROB = 0.55;

export const LEVERAGE_TIERS = [
  {
    mult: 3,
    name: '3× 融资',
    duration: 7.0,
    burnBase: 6,
    burnPct: 0.025,
    openFeePct: 0,
    instantWipe: 0,
    spikeCut: 0,
    oneShot: false,
    postZeroDelay: 0,
    surviveFuel: 0,
    unlockScore: 45,
    penaltyScale: 1.3,
  },
  {
    mult: 4,
    name: '4× 两融满仓',
    duration: 6.0,
    burnBase: 12,
    burnPct: 0.045,
    openFeePct: 0,
    instantWipe: 0.10,
    spikeCut: 0.40,
    oneShot: false,
    postZeroDelay: 0,
    surviveFuel: 0,
    unlockScore: 90,
    penaltyScale: 1.45,
  },
  {
    mult: 10,
    name: '10× 场外配资',
    duration: 5.0,
    burnBase: 24,
    burnPct: 0.08,
    openFeePct: 0.08,
    instantWipe: 0.50,
    spikeCut: 0,
    oneShot: false,
    postZeroDelay: 0,
    surviveFuel: 18,
    unlockScore: 160,
    penaltyScale: 2.35,
  },
  {
    mult: 20,
    name: '20× 末日期权',
    duration: 3.5,
    burnBase: 45,
    burnPct: 0.14,
    openFeePct: 0.12,
    instantWipe: 0.65,
    spikeCut: 0,
    oneShot: false,
    postZeroDelay: 0,
    surviveFuel: 0,
    unlockScore: 280,
    penaltyScale: 3.85,
  },
];

export function getLeverageTier(mult) {
  for (let i = 0; i < LEVERAGE_TIERS.length; i += 1) {
    if (LEVERAGE_TIERS[i].mult === mult) return LEVERAGE_TIERS[i];
  }
  return null;
}

export const SEAT_GATES = [
  { id: 'chen', name: '陈小群席位', badge: '游资', desc: '连板收益+40% · A杀概率+10%' },
  { id: 'quant', name: '量化高频', badge: '量化', desc: '做T擦弹+25% · 额外回能' },
  { id: 'foshan', name: '佛山无影脚', badge: '断臂', desc: '高杠杆爆仓断臂保命1次' },
  { id: 'yuzhang', name: '章盟主格局', badge: '格局', desc: '磁吸+24px · 滑点燃分-25%' },
];

export const NEWS_POOL = [
  { text: '快讯：主线算力获大单封板，流星潮加速', fake: false, effect: 'meteor_wave' },
  { text: '快讯：村委会疑似进场护盘，留意白框动向', fake: false, effect: 'shield_hint' },
  { text: '快讯：神秘资金入场托底，大力丸随时现身', fake: false, effect: 'pill_hint' },
  { text: '快讯：高位连板分歧加剧，谨防核按钮砸盘', fake: false, effect: 'risk_warn' },
  { text: '快讯：量能温和放大，红盘星尘密度提升', fake: false, effect: 'dust_boost' },
  { text: '快讯：午后北向回流，擦弹做T收益可观', fake: false, effect: 'graze_hint' },
  { text: '快讯：板块吸金黑洞蠢蠢欲动，见好就收', fake: false, effect: 'bh_warn' },
  { text: '小作文：某龙头传闻重磅重组，全网抢筹！', fake: true, debunkText: '辟谣：公司澄清无重组！核按钮空降', effect: 'limitdown_burst' },
  { text: '小作文：外资百亿扫货核心题材！', fake: true, debunkText: '辟谣：假外资一日游！黑洞吸金突袭', effect: 'blackhole_ambush' },
  { text: '小作文：监管放松特停，连板空间彻底打开！', fake: true, debunkText: '辟谣：关注函秒发！炸板钓鱼星来袭', effect: 'fakebull_drop' },
];

export const WEATHER_TYPES = {
  ice: { id: 'ice', name: '冰点修复', tag: '冰点', bullWeight: 0.9, bearWeight: 1.1, grazeBonus: 1.1 },
  bull: { id: 'bull', name: '情绪主升', tag: '主升', bullWeight: 1.15, bearWeight: 0.9, grazeBonus: 1.0 },
  ebb: { id: 'ebb', name: '退潮核按钮', tag: '退潮', bullWeight: 0.85, bearWeight: 1.2, grazeBonus: 1.15 },
  fan: { id: 'fan', name: '电风扇轮动', tag: '轮动', bullWeight: 1.0, bearWeight: 1.0, grazeBonus: 1.05 },
};

export function detectWeatherFromAnchors(anchors) {
  const up = Array.isArray(anchors && anchors.bullNodes) ? anchors.bullNodes.length : 0;
  const down = Number(anchors && anchors.downCount) || 0;
  if (up === 0 && down === 0) return WEATHER_TYPES.fan;
  const ratio = up / (up + down);
  if (ratio >= 0.62) return WEATHER_TYPES.bull;
  if (ratio <= 0.30) return WEATHER_TYPES.ebb;
  if (ratio <= 0.45) return WEATHER_TYPES.ice;
  return WEATHER_TYPES.fan;
}

export const AKILL_PROBS = [0, 0, 0.25, 0.55, 0.85, 1.0];

export const BH_THEMES = ['算力主线', '半导体', 'AI硬件', '机器人', '低空经济'];

export const STRATEGY_DEFS = {
  brick: {
    key: 'brick', dropKind: 'stardust', name: '砖/针', fullName: '砖型/单针',
    baseWinRate: 0.38, streakDelay: 1, streakStep: 0.14, maxWinRate: 0.88, hardPity: 4,
    winRange: [6, 9], lossRange: [2, 3], xpWin: 11, xpLoss: 7, fuelWin: 10, fuelLoss: 8,
    minCd: 0.65, cap: 4, ttl: 8.0, weight: 42, dnaProb: 0.35, soloBadge: '砖针捡钱王',
  },
  b1: {
    key: 'b1', dropKind: 'b1_star', name: 'B1', fullName: 'B1 战法',
    baseWinRate: 0.28, streakDelay: 1, streakStep: 0.12, maxWinRate: 0.88, hardPity: 4,
    winRange: [22, 32], lossRange: [6, 8], xpWin: 26, xpLoss: 10, fuelWin: 18, fuelLoss: 13,
    minCd: 1.45, cap: 2, ttl: 7.5, weight: 20, soloBadge: 'B1潜伏猎手',
  },
  b2: {
    key: 'b2', dropKind: 'meteor', name: 'B2', fullName: 'B2 战法',
    baseWinRate: 0.74, streakDelay: 0, streakStep: 0.16, maxWinRate: 0.95, hardPity: 2,
    winRange: [7, 10], lossRange: [10, 13], xpWin: 15, xpLoss: 7, fuelWin: 14, fuelLoss: 10,
    minCd: 1.35, cap: 2, ttl: 7.0, weight: 20, soloBadge: 'B2确认狂魔',
  },
  b3: {
    key: 'b3', dropKind: 'b3_star', name: 'B3', fullName: 'B3 战法',
    winRateRange: [0.30, 0.70], streakDelay: 1, streakStep: 0.14, maxWinRate: 0.88, hardPity: 4,
    winTiers: [[0.45, 8, 13], [0.80, 15, 22], [1.0, 25, 36]], lossRange: [4, 16],
    xpWin: 22, xpLoss: 9, fuelWin: 16, fuelLoss: 12,
    minCd: 1.45, cap: 2, ttl: 7.5, weight: 18, soloBadge: 'B3博弈赌圣',
  },
};

export const STOCK_DNA_POOL = {
  triggerProb: 0.45,
  positiveShare: 0.65,
  positive: [
    { tag: '大盘逆子', delta: 5, sign: 1, weight: 16 },
    { tag: '硬核抗揍', delta: 4, sign: 1, weight: 15 },
    { tag: '流畅中军', delta: 4, sign: 1, weight: 15 },
    { tag: '清白良民', delta: 3, sign: 1, weight: 14 },
    { tag: '表里如一', delta: 3, sign: 1, weight: 14 },
    { tag: '红肥绿瘦', delta: 3, sign: 1, weight: 14 },
    { tag: '守住关键K', delta: 2, sign: 1, weight: 12 },
  ],
  negative: [
    { tag: '吃人屠夫', delta: -5, sign: -1, weight: 8 },
    { tag: '独行怪庄', delta: -4, sign: -1, weight: 10 },
    { tag: '笑面虎', delta: -4, sign: -1, weight: 10 },
    { tag: '蜈蚣图', delta: -3, sign: -1, weight: 14 },
    { tag: '假突破阴', delta: -3, sign: -1, weight: 14 },
    { tag: '爱唱反调', delta: -2, sign: -1, weight: 15 },
    { tag: '低波死鱼', delta: -2, sign: -1, weight: 15 },
    { tag: '偶有抽风', delta: -2, sign: -1, weight: 14 },
  ],
};

function randInt(lo, hi, rng) {
  return lo + Math.floor(rng() * (hi - lo + 1));
}

function pickWeighted(items, rng) {
  let total = 0;
  for (let i = 0; i < items.length; i += 1) total += items[i].weight;
  let r = rng() * total;
  for (let i = 0; i < items.length; i += 1) {
    r -= items[i].weight;
    if (r <= 0) return items[i];
  }
  return items[items.length - 1];
}

export function rollStockDna(rng = Math.random, probOverride = null) {
  const fn = typeof rng === 'function' ? rng : Math.random;
  const prob = typeof probOverride === 'number' ? probOverride : STOCK_DNA_POOL.triggerProb;
  if (fn() >= prob) return null;
  const list = fn() < STOCK_DNA_POOL.positiveShare ? STOCK_DNA_POOL.positive : STOCK_DNA_POOL.negative;
  const picked = pickWeighted(list, fn);
  return { tag: picked.tag, delta: picked.delta, sign: picked.sign };
}

export function resolveDriveStance(smoothSpeed = 0) {
  const sp = Math.max(0, Number(smoothSpeed) || 0);
  if (sp < 65) return { mode: 'lurk', tag: '🐊潜伏', rate: 4.5 };
  if (sp < 380) return { mode: 'cruise', tag: '🚀巡航', rate: 7.5 + ((sp - 65) / 315) * 8.0 };
  return { mode: 'rush', tag: '🔥猛冲', rate: 15.5 + Math.min(1, (sp - 380) / 720) * 12.5 };
}

export function resolveStrategyTrade(key, lossStreak = 0, rng = Math.random) {
  const fn = typeof rng === 'function' ? rng : Math.random;
  const def = STRATEGY_DEFS[key] || STRATEGY_DEFS.brick;
  const streak = Math.max(0, Math.floor(Number(lossStreak) || 0));
  const label = def.key === 'brick' ? (fn() < 0.5 ? '砖红' : '单针') : def.name;
  let winProb = 1;
  if (streak < def.hardPity) {
    const baseP = def.winRateRange
      ? (def.winRateRange[0] + fn() * (def.winRateRange[1] - def.winRateRange[0]))
      : def.baseWinRate;
    const bonus = Math.max(0, streak - def.streakDelay) * def.streakStep;
    winProb = Math.min(def.maxWinRate, baseP + bonus);
  }
  const won = fn() < winProb;
  let basePts = 0;
  if (won) {
    if (def.winTiers) {
      const tr = fn();
      let tier = def.winTiers[def.winTiers.length - 1];
      for (let i = 0; i < def.winTiers.length; i += 1) {
        if (tr < def.winTiers[i][0]) { tier = def.winTiers[i]; break; }
      }
      basePts = randInt(tier[1], tier[2], fn);
    } else {
      basePts = randInt(def.winRange[0], def.winRange[1], fn);
    }
  } else {
    basePts = -randInt(def.lossRange[0], def.lossRange[1], fn);
  }
  const dna = rollStockDna(fn, typeof def.dnaProb === 'number' ? def.dnaProb : null);
  const rawDelta = basePts + (dna ? dna.delta : 0);
  const delta = won ? Math.max(1, rawDelta) : Math.min(-1, rawDelta);
  return {
    key: def.key, label, won, basePts, dna, delta,
    xp: won ? def.xpWin : def.xpLoss,
    fuel: won ? def.fuelWin : def.fuelLoss,
    nextLossStreak: won ? 0 : streak + 1,
  };
}

export function resolveSoloBadge(strategyStats) {
  if (!strategyStats || typeof strategyStats !== 'object') return '';
  const keys = ['brick', 'b1', 'b2', 'b3'];
  let total = 0, topKey = '', topCount = 0;
  for (let i = 0; i < keys.length; i += 1) {
    const c = Math.max(0, Number(strategyStats[keys[i]] && strategyStats[keys[i]].count) || 0);
    total += c;
    if (c > topCount) { topCount = c; topKey = keys[i]; }
  }
  if (total < 6 || !topKey || (topCount / total) < 0.8) return '';
  return (STRATEGY_DEFS[topKey] && STRATEGY_DEFS[topKey].soloBadge) || '';
}

export function resolveRank({ score = 0, peakScore = 0, reason = '', bhName = '', hits = {} } = {}) {
  const s = Math.max(0, Math.round(score));
  const peak = Math.max(s, Math.round(peakScore));
  const h = hits || {};

  if (peak >= 300 && s === 0) {
    return { title: '天台老哥·曾经首富', badge: '归零', comment: '盘中风光无限，十倍杠杆一秒送回解放前' };
  }
  if (reason === 'storm_drain' && s < 450) {
    return { title: '村委会钉子户', badge: '钉子户', comment: '股灾都退潮了还赖在护盘股里不走' };
  }
  if ((h.st || 0) >= 2 && s < 250) {
    return { title: '踩雷退市整理期', badge: 'ST', comment: '专挑带星带帽的买，精准踩遍全场暗雷' };
  }
  if (reason === 'a_kill' && s < 300) {
    return { title: '追高站岗山顶洞人', badge: 'A杀', comment: '连板顶峰接下最后一棒，山顶风大注意保暖' };
  }
  if (reason === 'diban_fail' && s < 300) {
    return { title: '抄底接飞刀勇士', badge: '连跌停', comment: '翘板失败被核按钮连吃跌停闷杀，下次别徒手接飞刀' };
  }
  if ((h.ditian || 0) >= 1 && s >= 250 && s < 1100) {
    return { title: '地天板战神', badge: '地天板', comment: '濒死边缘逆向反杀，硬把核按钮干成龙回头' };
  }
  if (reason === 'blackhole_boom' && s < 250) {
    return { title: '黑洞爆仓慈善家', badge: '爆仓', comment: '贪恋「' + (bhName || '主线') + '」最后一口鱼尾，连本带利上交' };
  }

  if (s >= 1500) return { title: '银河总龙头', badge: '总龙头', comment: '跨年十倍妖王，全市场资金为你抬轿' };
  if (s >= 1100) return { title: '机构大主力', badge: '主力', comment: '控盘丝滑如德芙，股灾黑洞全当提款机' };
  if (s >= 750) return { title: '一线游资', badge: '游资', comment: '龙虎榜常客，吃最肥的主升浪不接最后一棒' };
  if (s >= 450) return { title: '短线打板客', badge: '打板', comment: '手快心狠，懂得在核按钮砸下前先手撤退' };
  if (s >= 250) return { title: '套牢老股民', badge: '老股民', comment: '熬过一轮熊市股灾，初步学会管住双手' };
  if (s >= 100) return { title: '追高散户', badge: '散户', comment: '一看就想买，一买就吃面，滑点全捐券商' };
  return { title: '新韭菜', badge: '韭菜', comment: '刚入星河市场交学费，记得躲开ST与核按钮' };
}
