/**
 * Hero 双大窗纯函数 & 工作台摘要条 + 3×3 指数排除规则 + 成交额纯函数单测（Node ESM，零 DOM 副作用）。
 */
import {
  AMV_ALL_CODE,
  ASHARE_SLOTS,
  ASIAN_SPECS,
  FULL_PLOT_H,
  HERO_ASHARE_SPECS,
  HERO_W,
  HERO_ML,
  HERO_MR,
  LEFT_PRICE_H,
  MIN_RANGE_SPAN,
  US_SPECS,
  hmToMin,
  minToHm,
  asianX,
  slotX,
  aShareSlotToTime,
  timeToAShareSlot,
  asianTimeAtX,
  slotAtX,
  tightRange,
  yAtRange,
  slotLinePath,
  slotAreaPath,
  asianPointsPath,
  lookupPointAtTime,
  heroVolBars,
  buildAmvAllSeries,
} from '../frontend/hero_calc.js';
import { normalizeCodes, HERO_PROMOTED } from '../frontend/indexgrid_calc.js';
import { prepareKlineBars, buildKlineSvgPaths } from '../frontend/indexgrid_kline.js';
import { summaryStripHtml, WORKBENCH_TABS } from '../frontend/workbench.js';
import { turnoverHtml, turnoverChart, turnoverBreadthVisualHtml, isClosed } from '../frontend/turnover.js';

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

// 2. 非对称 tightRange & yAtRange & Specs 校验
const rEmpty = tightRange([]);
const rPos = tightRange([[1.0, 2.0]]);
const rCross = tightRange([[-0.5, 1.5]]);
out.axis = {
  emptySpan: Math.round((rEmpty.hi - rEmpty.lo) * 100) / 100 >= MIN_RANGE_SPAN,
  posAboveZero: rPos.lo > 0 && rPos.hi > 2.0 && rPos.lo < 1.0,
  crossContainsZero: rCross.lo < -0.5 && rCross.hi > 1.5,
  topEdge: Math.abs(yAtRange(2.0, { lo: 1.0, hi: 2.0 }, 10, 100) - 10) < 1e-9,
  botEdge: Math.abs(yAtRange(1.0, { lo: 1.0, hi: 2.0 }, 10, 100) - 110) < 1e-9,
  midVal: Math.abs(yAtRange(1.5, { lo: 1.0, hi: 2.0 }, 10, 100) - 60) < 1e-9,
  rightFullTaller: FULL_PLOT_H > LEFT_PRICE_H + 35,
  ashareCount: HERO_ASHARE_SPECS.length,
  ashareDefaults: HERO_ASHARE_SPECS.filter((x) => x.defaultOn).map((x) => x.ts),
  asianCodes: ASIAN_SPECS.map((x) => x.code),
  usCodes: US_SPECS.map((x) => x.code),
};

// 3. 路径绘制与断点隔离
const rg = { lo: -2, hi: 2 };
const sLine = slotLinePath([0, 0.5, null, -0.5, -1.0], rg, 0, 400, 0, 100);
const aLine = asianPointsPath([
  { t: '07:55', pct: 0.1 },
  { t: '08:00', pct: 0.2 },
  { t: '08:01', pct: 0.3 },
  { t: '08:20', pct: 0.5 },
  { t: '08:21', pct: 0.6 },
  { t: '15:10', pct: 0.9 },
], rg, 0, 420, 0, 100);
out.paths = {
  slotMs: (sLine.match(/M/g) || []).length,
  slotLs: (sLine.match(/L/g) || []).length,
  asianMs: (aLine.match(/M/g) || []).length,
  asianLs: (aLine.match(/L/g) || []).length,
  asianEmpty: asianPointsPath([{ t: '09:00', pct: 0.1 }], rg, 0, 420, 0, 100) === '',
  lookupHit: lookupPointAtTime([{ t: '09:30', pct: 0.42 }, { t: '09:35', pct: 0.5 }], '09:31', 2),
  lookupMiss: lookupPointAtTime([{ t: '09:30', pct: 0.42 }], '09:40', 3),
};

const amvSer = buildAmvAllSeries({
  ok: true,
  date: '20261211',
  all_series: [{ t: '09:30', all: -0.2 }, { t: '10:00', all: 0.5 }, { t: '11:30', all: 1.2 }],
}, null);
out.amvAll = {
  code: AMV_ALL_CODE,
  ok: !!amvSer?.ok && amvSer.virtual === true,
  len: amvSer?.pct?.length || 0,
  lastPct: amvSer?.lastPct ?? null,
  hasPath: !!amvSer && slotLinePath(amvSer.pct, { lo: -1, hi: 2 }, 0, 400, 0, 100).startsWith('M'),
  hasArea: !!amvSer && slotAreaPath(amvSer.pct, { lo: -1, hi: 2 }, 0, 400, 0, 100, 100).endsWith('Z'),
  tailNull: amvSer?.pct?.[240] === null,
};

// 4. 底部量比柱
const serA = { ok: true, lastPct: 0.65, pct: [0.1, 0.65], amt: [100, 300], cum: [100, 400], close: [100, 101], maxAmt: 300, filled: 2, lastCum: 400 };
const vb = heroVolBars(serA, null, [100, 320], 0, 400, 120, 38);
out.vol = {
  volHasUp: (vb.up.match(/M/g) || []).length === 2,
  volRatio: vb.ratio,
  volNoBaseRatio: heroVolBars(serA, null, null, 0, 400, 120, 38).ratio,
};

// 5. 3×3 核心指数矩阵 & K 线纯函数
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
const kPrep = prepareKlineBars({
  bars: Array.from({ length: 80 }, (_, i) => ({
    date: '202610' + String(1 + (i % 28)).padStart(2, '0'),
    open: 3000 + i, high: 3015 + i, low: 2990 + i, close: 3005 + i,
    amount: 2e11, yellow: 2995 + i, white: 3000 + i,
  })),
}, 55);
const kSvg = buildKlineSvgPaths(kPrep);
out.matrix = {
  promoted: HERO_PROMOTED,
  count: norm9.length,
  excludesAllA: !norm9.some((x) => x.ts === '880008.SH'),
  excludesGz2000: !norm9.some((x) => x.ts === '399303.SZ'),
  includesMicroCap: norm9.some((x) => x.ts === '880823.SH' && x.name === '微盘股'),
  klineTrimmed55: kPrep.ok && kPrep.bars.length === 55,
  klineHasPaths: !!kSvg.bodyUp && !!kSvg.yellow && !!kSvg.white && !!kSvg.volUp,
};

// 6. 工作台摘要条（修复 market_turnover 键名）+ 3 分组 + turnover 模块
const strip = summaryStripHtml({
  panic: { ok: true, value: 42.3, state: '冷静' },
  breadth: { today: { up: 3100, down: 1850, limit_up: 72, limit_down: 3, amount: 1230000000000 } },
  amv: { all: { amv_pct: 1.28 }, holdings: [{ code: '000001.SZ' }], stale: false },
  intraday: {
    market_quotes: [{ code: '880008.SH', change_pct: 0.5 }],
    market_turnover: { total_amount: 1230000000000, prev_time_source: 'qmt-1m', prev_same_time_diff_pct: 8.5 },
  },
}, { 冷静: 'cold' });
const toHtml = turnoverHtml({
  progress: 0.5, estimated: true, estimate_method: 'profile', total_amount: 8e11,
  forecast_full_day_amount: 1.6e12, prev_time_source: 'qmt-1m', prev_same_time_amount: 7.5e11,
  prev_same_time_diff_pct: 6.67, series_today: [{ t: '09:30', a: 1e11 }, { t: '10:30', a: 4e11 }],
  series_prev: [{ t: '09:30', a: 9e10 }, { t: '10:30', a: 3.8e11 }],
}, { today: { amount: 8e11 } }, { chart: turnoverChart({ series_today: [{ t: '09:30', a: 1e11 }, { t: '10:30', a: 4e11 }] }), breadth: '<table></table>' });
const toLiveHtml = turnoverHtml({
  progress: 0.72, estimated: true, estimate_method: 'profile', total_amount: 1.348e12,
  forecast_full_day_amount: 1.526e12, prev_time_source: 'qmt-1m', prev_same_time_amount: 1.186e12,
  prev_same_time_diff_pct: 13.66, series_today: [{ t: '09:30', a: 1e11 }, { t: '14:35', a: 1.348e12 }],
  series_prev: [{ t: '09:30', a: 9e10 }, { t: '14:35', a: 1.186e12 }],
}, {
  today: { date: '20261225', amount: 1.348e12, up: 3120, flat: 180, down: 2283, limit_up: 62, limit_down: 14, total: 5583 },
  prev: { date: '20261224', amount: 1.25e12, up: 2943, flat: 258, down: 2383, limit_up: 42, limit_down: 24 },
}, {
  chart: turnoverChart({ series_today: [{ t: '09:30', a: 1e11 }, { t: '14:35', a: 1.348e12 }], series_prev: [{ t: '09:30', a: 9e10 }, { t: '14:35', a: 1.186e12 }] }),
  dist: {
    ok: true, available: true, sim_replay: false, trade_date: '20261225', asof: '2026-12-25 14:35:00',
    total: 5583, up: 3120, flat: 180, down: 2283, median_pct: 0.46,
    tiers: [
      { key: '0_3', label: '0–3%', up: 2450, down: 2040 },
      { key: '3_5', label: '3–5%', up: 380, down: 145 },
      { key: '5_7', label: '5–7%', up: 140, down: 52 },
      { key: '7p', label: '≥7%', up: 150, down: 46 },
    ],
    limit_up: 62, limit_down: 14, zt_ever: 84, broken: 22, broken_rate: 26.2, seal_rate: 73.8, st_limit_up: 5, st_limit_down: 3,
  },
});
const toReplayHtml = turnoverBreadthVisualHtml({
  today: { date: '20261023', up: 2800, down: 2400, flat: 200, limit_up: 48, limit_down: null, total: 5400 },
  prev: { date: '20261022', up: 2600, down: 2600, flat: 200, limit_up: 40, limit_down: 12 },
}, { ok: true, available: false, sim_replay: true });
out.workbench = {
  tabs: WORKBENCH_TABS.map((t) => t.id),
  stripHasPanic: strip.includes('42.3'),
  stripHasBreadth: strip.includes('<em class="it-v-up">3100</em>')
    && strip.includes('<em class="it-v-dn">1850</em>')
    && strip.includes('<em class="it-v-up">72</em>')
    && strip.includes('<em class="it-v-dn">3</em>')
    && strip.includes('<span class="it-wb-pill"><span class="k">涨跌</span>'),
  stripHasTurnoverDiff: strip.includes('+8.50%'),
  stripHasAmv: strip.includes('全A +0.50% · AMV +1.28%'),
  stripNoHex: !/#[0-9a-fA-F]{3,8}\b/.test(strip) && !/rgba?\(/.test(strip),
  turnoverClosed: isClosed({ progress: 1.0 }) && !isClosed({ progress: 0.5 }),
  turnoverHas3Cards: (toHtml.match(/class="it-to-card/g) || []).length === 3,
  schemeA3Cards: (toLiveHtml.match(/class="it-to-card/g) || []).length === 3,
  schemeAButterflyRows: (toLiveHtml.match(/class="to-bf-row"/g) || []).length === 4,
  schemeAScaleX: toLiveHtml.includes('--bf:') && !toLiveHtml.includes('涨停名单'),
  schemeAGatePass: toLiveHtml.includes('≥3,000纪律线 (+120家)') && toLiveHtml.includes('全A中位'),
  schemeABrokenPill: toLiveHtml.includes('炸板 · 炸板率') && toLiveHtml.includes('26%') && toLiveHtml.includes('封板率 74%'),
  schemeANoHex: !/#[0-9a-fA-F]{3,8}\b/.test(toLiveHtml) && !/rgba?\(/.test(toLiveHtml),
  schemeAReplaySafe: toReplayHtml.includes('回放防未来态') && toReplayHtml.includes('1m 契约留空') && toReplayHtml.includes('回放防未来留空'),
};

console.log(JSON.stringify(out));
