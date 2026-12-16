// 星河巡礼「星河巡航」反通胀数值表、多档杠杆、游资光门、情绪天气与毒舌段位（零裸色、纯数据模块）
export const SHIP_TIERS = [
  { level: 1, name: '侦察星梭', xp: 0, magnet: 0, shield: 0 },
  { level: 2, name: '双翼星舰', xp: 95, magnet: 0, shield: 0 },
  { level: 3, name: '光翼巡洋舰', xp: 230, magnet: 52, shield: 0 },
  { level: 4, name: '银河旗舰', xp: 440, magnet: 74, shield: 1 },
];

export const BASE_REWARDS = {
  stardust: { pts: 7, xp: 11, fuel: 10 }, meteor: { pts: 9, xp: 15, fuel: 14 },
  bullstar: [36, 48, 60, 75], bullstarXp: 28, bullstarFuel: 24,
  block: 5, graze: 12, disarm: 8, escapeTaper: 18, tGraze: 8, squeezeBase: 14, auctionChip: 4,
  bhExitSafe: 15, bhExitPeak: 32, bhCap: 120,
  limitdownFloor: 25, limitdownPct: 0.12, stFloor: 30, stPct: 0.18,
};

export const DIBAN_SUCCESS_PROB = 0.55;

const mkLev = (mult, name, duration, burnBase, burnPct, unlockScore, penaltyScale, extra = {}) => ({
  mult, name, duration, burnBase, burnPct,
  openFeePct: 0, instantWipe: 0, spikeCut: 0, oneShot: false, postZeroDelay: 0, surviveFuel: 0,
  unlockScore, penaltyScale, ...extra,
});

export const LEVERAGE_TIERS = [
  mkLev(3, '3× 融资', 7.0, 6, 0.025, 45, 1.3),
  mkLev(4, '4× 两融满仓', 6.0, 12, 0.045, 90, 1.45, { instantWipe: 0.10, spikeCut: 0.40 }),
  mkLev(10, '10× 场外配资', 5.0, 24, 0.08, 160, 2.35, { openFeePct: 0.08, instantWipe: 0.50, surviveFuel: 18 }),
  mkLev(20, '20× 末日期权', 3.5, 45, 0.14, 280, 3.85, { openFeePct: 0.12, instantWipe: 0.65 }),
];

export const getLeverageTier = (mult) => LEVERAGE_TIERS.find((t) => t.mult === mult) || null;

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
  const up = Array.isArray(anchors?.bullNodes) ? anchors.bullNodes.length : 0;
  const down = Number(anchors?.downCount) || 0;
  if (up === 0 && down === 0) return WEATHER_TYPES.fan;
  const ratio = up / (up + down);
  if (ratio >= 0.62) return WEATHER_TYPES.bull;
  if (ratio <= 0.30) return WEATHER_TYPES.ebb;
  return ratio <= 0.45 ? WEATHER_TYPES.ice : WEATHER_TYPES.fan;
}

export const AKILL_PROBS = [0, 0, 0.25, 0.55, 0.85, 1.0];
export const BH_THEMES = ['算力主线', '半导体', 'AI硬件', '机器人', '低空经济'];

const mkStrat = (key, dropKind, name, fullName, baseWinRate, streakDelay, streakStep, maxWinRate, hardPity, winRange, lossRange, xpWin, xpLoss, fuelWin, fuelLoss, minCd, cap, ttl, weight, soloBadge, extra = {}) => ({
  key, dropKind, name, fullName, ...(baseWinRate != null ? { baseWinRate } : {}), streakDelay, streakStep, maxWinRate, hardPity,
  ...(winRange ? { winRange } : {}), lossRange, xpWin, xpLoss, fuelWin, fuelLoss, minCd, cap, ttl, weight, soloBadge, ...extra,
});
export const STRATEGY_DEFS = {
  brick: mkStrat('brick', 'stardust', '砖/针', '砖型/单针', 0.38, 1, 0.14, 0.88, 4, [6, 9], [2, 3], 11, 7, 10, 8, 0.65, 4, 8.0, 42, '砖针捡钱王', { dnaProb: 0.35 }),
  b1: mkStrat('b1', 'b1_star', 'B1', 'B1 战法', 0.28, 1, 0.12, 0.88, 4, [22, 32], [6, 8], 26, 10, 18, 13, 1.45, 2, 7.5, 20, 'B1潜伏猎手'),
  b2: mkStrat('b2', 'meteor', 'B2', 'B2 战法', 0.74, 0, 0.16, 0.95, 2, [7, 10], [10, 13], 15, 7, 14, 10, 1.35, 2, 7.0, 20, 'B2确认狂魔'),
  b3: mkStrat('b3', 'b3_star', 'B3', 'B3 战法', null, 1, 0.14, 0.88, 4, null, [4, 16], 22, 9, 16, 12, 1.45, 2, 7.5, 18, 'B3博弈赌圣', { winRateRange: [0.30, 0.70], winTiers: [[0.45, 8, 13], [0.80, 15, 22], [1.0, 25, 36]] }),
};

const mkDna = (sign, rows) => rows.map(([tag, delta, weight]) => ({ tag, delta, sign, weight }));
export const STOCK_DNA_POOL = {
  triggerProb: 0.45,
  positiveShare: 0.65,
  positive: mkDna(1, [['大盘逆子', 5, 16], ['硬核抗揍', 4, 15], ['流畅中军', 4, 15], ['清白良民', 3, 14], ['表里如一', 3, 14], ['红肥绿瘦', 3, 14], ['守住关键K', 2, 12]]),
  negative: mkDna(-1, [['吃人屠夫', -5, 8], ['独行怪庄', -4, 10], ['笑面虎', -4, 10], ['蜈蚣图', -3, 14], ['假突破阴', -3, 14], ['爱唱反调', -2, 15], ['低波死鱼', -2, 15], ['偶有抽风', -2, 14]]),
};

const randInt = (lo, hi, rng) => lo + Math.floor(rng() * (hi - lo + 1));

function pickWeighted(items, rng) {
  let r = rng() * items.reduce((sum, it) => sum + it.weight, 0);
  for (const it of items) if ((r -= it.weight) <= 0) return it;
  return items[items.length - 1];
}

export function rollStockDna(rng = Math.random, probOverride = null) {
  const fn = typeof rng === 'function' ? rng : Math.random;
  const prob = typeof probOverride === 'number' ? probOverride : STOCK_DNA_POOL.triggerProb;
  if (fn() >= prob) return null;
  const picked = pickWeighted(fn() < STOCK_DNA_POOL.positiveShare ? STOCK_DNA_POOL.positive : STOCK_DNA_POOL.negative, fn);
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
    const baseP = def.winRateRange ? def.winRateRange[0] + fn() * (def.winRateRange[1] - def.winRateRange[0]) : def.baseWinRate;
    winProb = Math.min(def.maxWinRate, baseP + Math.max(0, streak - def.streakDelay) * def.streakStep);
  }
  const won = fn() < winProb;
  let basePts;
  if (won && def.winTiers) {
    const tr = fn(), tier = def.winTiers.find((t) => tr < t[0]) || def.winTiers[def.winTiers.length - 1];
    basePts = randInt(tier[1], tier[2], fn);
  } else {
    basePts = won ? randInt(def.winRange[0], def.winRange[1], fn) : -randInt(def.lossRange[0], def.lossRange[1], fn);
  }
  const dna = rollStockDna(fn, typeof def.dnaProb === 'number' ? def.dnaProb : null);
  const rawDelta = basePts + (dna ? dna.delta : 0);
  return {
    key: def.key, label, won, basePts, dna,
    delta: won ? Math.max(1, rawDelta) : Math.min(-1, rawDelta),
    xp: won ? def.xpWin : def.xpLoss,
    fuel: won ? def.fuelWin : def.fuelLoss,
    nextLossStreak: won ? 0 : streak + 1,
  };
}

export function resolveSoloBadge(strategyStats) {
  if (!strategyStats || typeof strategyStats !== 'object') return '';
  let total = 0, topKey = '', topCount = 0;
  for (const k of ['brick', 'b1', 'b2', 'b3']) {
    const c = Math.max(0, Number(strategyStats[k]?.count) || 0);
    total += c;
    if (c > topCount) { topCount = c; topKey = k; }
  }
  return total >= 6 && topKey && topCount / total >= 0.8 ? (STRATEGY_DEFS[topKey]?.soloBadge || '') : '';
}

const SCORE_RANKS = [
  [1500, '银河总龙头', '总龙头', '跨年十倍妖王，全市场资金为你抬轿'],
  [1100, '机构大主力', '主力', '控盘丝滑如德芙，股灾黑洞全当提款机'],
  [750, '一线游资', '游资', '龙虎榜常客，吃最肥的主升浪不接最后一棒'],
  [450, '短线打板客', '打板', '手快心狠，懂得在核按钮砸下前先手撤退'],
  [250, '套牢老股民', '老股民', '熬过一轮熊市股灾，初步学会管住双手'],
  [100, '追高散户', '散户', '一看就想买，一买就吃面，滑点全捐券商'],
  [0, '新韭菜', '韭菜', '刚入星河市场交学费，记得躲开ST与核按钮'],
];

export function resolveRank({ score = 0, peakScore = 0, reason = '', bhName = '', hits = {} } = {}) {
  const s = Math.max(0, Math.round(score)), peak = Math.max(s, Math.round(peakScore)), h = hits || {};
  if (peak >= 300 && s === 0) return { title: '天台老哥·曾经首富', badge: '归零', comment: '盘中风光无限，十倍杠杆一秒送回解放前' };
  if (reason === 'storm_drain' && s < 450) return { title: '村委会钉子户', badge: '钉子户', comment: '股灾都退潮了还赖在护盘股里不走' };
  if ((h.st || 0) >= 2 && s < 250) return { title: '踩雷退市整理期', badge: 'ST', comment: '专挑带星带帽的买，精准踩遍全场暗雷' };
  if (reason === 'a_kill' && s < 300) return { title: '追高站岗山顶洞人', badge: 'A杀', comment: '连板顶峰接下最后一棒，山顶风大注意保暖' };
  if (reason === 'diban_fail' && s < 300) return { title: '抄底接飞刀勇士', badge: '连跌停', comment: '翘板失败被核按钮连吃跌停闷杀，下次别徒手接飞刀' };
  if ((h.ditian || 0) >= 1 && s >= 250 && s < 1100) return { title: '地天板战神', badge: '地天板', comment: '濒死边缘逆向反杀，硬把核按钮干成龙回头' };
  if (reason === 'blackhole_boom' && s < 250) return { title: '黑洞爆仓慈善家', badge: '爆仓', comment: '贪恋「' + (bhName || '主线') + '」最后一口鱼尾，连本带利上交' };
  const [, title, badge, comment] = SCORE_RANKS.find(([min]) => s >= min);
  return { title, badge, comment };
}
