/**
 * Hero 双大窗纯函数 & 工作台摘要条 + 3×3 指数排除规则单测（Node ESM，零 DOM 副作用）。
 */
import {
  ASHARE_SLOTS,
  HERO_W,
  HERO_ML,
  HERO_MR,
  MIN_HALF_PCT,
  hmToMin,
  minToHm,
  asianX,
  slotX,
  aShareSlotToTime,
  timeToAShareSlot,
  asianTimeAtX,
  slotAtX,
  symmetricHalfSpan,
  yAtPct,
  slotLinePath,
  asianPointsPath,
  lookupPointAtTime,
  computeScissors,
  heroVolBars,
} from '../frontend/hero_calc.js';
import { normalizeCodes, HERO_PROMOTED } from '../frontend/indexgrid_calc.js';
import { summaryStripHtml, WORKBENCH_TABS } from '../frontend/workbench.js';

const out = {};

const PLOT_W = HERO_W - HERO_ML - HERO_MR;

// 1. 时间/坐标换算与双向同步映射
out.time = {
  hmValid: hmToMin('09:30') === 570 && hmToMin('15:00') === 900 && hmToMin('bad') === null,
  minRoundTrip: minToHm(570) === '09:30' && minToHm(900) === '15:00',
  asianXBounds: Math.abs(asianX('08:00', HERO_ML, PLOT_W) - HERO_ML) < 1e-6
    && Math.abs(asianX('15:00', HERO_ML, PLOT_W) - (HERO_ML + PLOT_W)) < 1e-6,
  asianOpenRatio: Math.abs((asianX('09:30', HERO_ML, PLOT_W) - HERO_ML) / PLOT_W - (90 / 420)) < 1e-6,
  asianInverse: asianTimeAtX(asianX('10:30', HERO_ML, PLOT_W), HERO_ML, PLOT_W) === '10:30',
  slot0: aShareSlotToTime(0) === '09:30',
  slotMid: aShareSlotToTime(120) === '11:30',
  slot121: aShareSlotToTime(121) === '13:01',
  slotEnd: aShareSlotToTime(ASHARE_SLOTS - 1) === '15:00',
  prePhase: timeToAShareSlot('08:45'),
  liveAmPhase: timeToAShareSlot('10:00'),
  lunchPhase: timeToAShareSlot('12:15'),
  livePmPhase: timeToAShareSlot('14:00'),
  postPhase: timeToAShareSlot('15:10'),
  slotRoundTrip: slotAtX(slotX(120, ASHARE_SLOTS, HERO_ML, PLOT_W), HERO_ML, PLOT_W, ASHARE_SLOTS) === 120,
};

// 2. 对称纵轴 & 零轴映射
out.axis = {
  emptyFloor: symmetricHalfSpan([]) === MIN_HALF_PCT,
  smallFloor: symmetricHalfSpan([[0.1, -0.2]]) === MIN_HALF_PCT,
  asymScaled: Math.abs(symmetricHalfSpan([[-1.8, 0.3], [1.0]]) - 1.98) <= 0.02,
  zeroMid: Math.abs(yAtPct(0, 2, 10, 100) - 60) < 1e-9,
  topEdge: Math.abs(yAtPct(2, 2, 10, 100) - 10) < 1e-9,
  botEdge: Math.abs(yAtPct(-2, 2, 10, 100) - 110) < 1e-9,
};

// 3. 路径绘制与断点隔离
const sLine = slotLinePath([0, 0.5, null, -0.5, -1.0], 2, 0, 400, 0, 100);
const aLine = asianPointsPath([
  { t: '07:55', pct: 0.1 },   // ignored (<08:00)
  { t: '08:00', pct: 0.2 },
  { t: '08:01', pct: 0.3 },
  { t: '08:20', pct: 0.5 },   // gap > 5min -> new M
  { t: '08:21', pct: 0.6 },
  { t: '15:10', pct: 0.9 },   // ignored (>15:00)
], 2, 0, 420, 0, 100);
out.paths = {
  slotMs: (sLine.match(/M/g) || []).length,
  slotLs: (sLine.match(/L/g) || []).length,
  asianMs: (aLine.match(/M/g) || []).length,
  asianLs: (aLine.match(/L/g) || []).length,
  asianEmpty: asianPointsPath([{ t: '09:00', pct: 0.1 }], 1, 0, 420, 0, 100) === '',
  lookupHit: lookupPointAtTime([{ t: '09:30', pct: 0.42 }, { t: '09:35', pct: 0.5 }], '09:31', 2),
  lookupMiss: lookupPointAtTime([{ t: '09:30', pct: 0.42 }], '09:40', 3),
};

// 4. 大小盘剪刀差 & 底部量比柱
const serA = { ok: true, lastPct: 0.65, pct: [0.1, 0.65], amt: [100, 300], cum: [100, 400], close: [100, 101], maxAmt: 300, filled: 2, lastCum: 400 };
const serG = { ok: true, lastPct: 1.45, pct: [0.3, 1.45] };
const vb = heroVolBars(serA, serG, [100, 320], 0, 400, 120, 38);
out.scissors = {
  latest: computeScissors(serA, serG),
  atZero: computeScissors(serA, serG, 0),
  missing: computeScissors(serA, null),
  volHasUp: (vb.up.match(/M/g) || []).length === 2,
  volRatio: vb.ratio,
  volNoBaseRatio: heroVolBars(serA, serG, null, 0, 400, 120, 38).ratio,
};

// 5. 3×3 核心指数矩阵（剔除全A + 国证2000，补足深证综指凑满 9 只）
const sampleQuotes10 = [
  { code: '880008.SH', name: '全A' },
  { code: '000001.SH', name: '上证指数' },
  { code: '399001.SZ', name: '深证成指' },
  { code: '399006.SZ', name: '创业板指' },
  { code: '000688.SH', name: '科创50' },
  { code: '000300.SH', name: '沪深300' },
  { code: '000905.SH', name: '中证500' },
  { code: '000852.SH', name: '中证1000' },
  { code: '399303.SZ', name: '国证2000' },
  { code: '899050.BJ', name: '北证50' },
];
const norm9 = normalizeCodes(sampleQuotes10);
out.matrix = {
  promoted: HERO_PROMOTED,
  count: norm9.length,
  codes: norm9.map((x) => x.ts),
  excludesAllA: !norm9.some((x) => x.ts === '880008.SH'),
  excludesGz2000: !norm9.some((x) => x.ts === '399303.SZ'),
  includesSzComp: norm9.some((x) => x.ts === '399106.SZ' && x.name === '深证综指'),
};

// 6. 工作台摘要条与 Tab 目录
const strip = summaryStripHtml({
  panic: { ok: true, value: 42.3, state: '冷静' },
  breadth: { today: { up: 3100, down: 1850, limit_up: 72, limit_down: 3, amount: 1230000000000 } },
  amv: { all: { amv_pct: 1.28 }, holdings: [{ code: '000001.SZ' }], stale: false },
  intraday: { turnover: { total_amount: 1230000000000, prev_time_source: 'qmt-1m', prev_same_time_diff_pct: 8.5 }, signals: [{}, {}] },
}, { 冷静: 'cold' });
out.workbench = {
  tabs: WORKBENCH_TABS.map((t) => t.id),
  stripHasPanic: strip.includes('42.3'),
  stripHasBreadth: strip.includes('3100 / 1850'),
  stripHasAmv: strip.includes('+1.28%'),
  stripHasSignals: strip.includes('2 条'),
  stripNoHex: !/#[0-9a-fA-F]{3,8}\b/.test(strip) && !/rgba?\(/.test(strip),
};

console.log(JSON.stringify(out));
