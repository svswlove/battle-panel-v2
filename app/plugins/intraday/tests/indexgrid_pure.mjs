/**
 * 指数同屏对比 · 纯函数运行器（给 tests/test_indexgrid.py 调用；也可单独 node 跑）
 *
 * 只打纯函数（buildSeries / halfSpanOf / linePath / areaPath / volBars / ratioText），
 * 不碰 DOM、不取数：indexgrid.js import 期必须零副作用，本文件在 node 里跑通本身就是一条证据。
 *
 * 输出：最后一行 JSON（pytest 取最后一行）。
 */
import {
  SLOT_N, MIN_HALF_PCT, VIEW_W, buildSeries, buildAmvSlotSeries, mergeAmvSeries, halfSpanOf, lineTonePaths, volBars, ratioText,
  diffSeries, maxAbsOf, diffAreaPaths, applyOrder, maskByClose, avgLinePath,
} from '../frontend/indexgrid.js';
import { amvOverlayPath } from '../frontend/indexgrid_calc.js';

const out = {};

// ---- 造一份 kline /intraday 形状的 payload：241 槽位，前 k 根有价（模拟盘中） ----
function mkPayload({ pre = 3600, k = 3, amtPer = 1e9, date = '20261204' } = {}) {
  const slots = [];
  const push = (h, m) => slots.push(String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0'));
  for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m += 1) push(Math.floor(m / 60), m % 60);
  for (let m = 13 * 60 + 1; m <= 15 * 60; m += 1) push(Math.floor(m / 60), m % 60);
  const points = [];
  for (let i = 0; i < k; i += 1) {
    const close = pre * (1 + (i === 0 ? 0 : (i % 2 ? 0.001 : -0.0008)) * i / 10);
    points.push({
      t: slots[i], close: Math.round(close * 1000) / 1000, avg: close,
      volume: i ? 1e6 : 0, amount: i ? amtPer : 0, cum_volume: i ? 1e6 : 0,
    });
  }
  return {
    ok: true, code: 'x', date,
    session: { start: '09:30', end: '15:00', slots, slot_count: slots.length },
    points, count: points.length,
    pre_close: pre, last: points.length ? points[points.length - 1].close : null, pct: null,
  };
}

const P = mkPayload({ k: 4, amtPer: 5e9 });
const S = buildSeries(P);
out.slotN = SLOT_N;
out.floor = MIN_HALF_PCT;
out.viewW = VIEW_W;
out.series = {
  slots: S.slots.length,
  n: S.pct.length,
  filled: S.filled,
  pre: S.pre,
  pct0: S.pct[0],
  cum: S.cum[3],
  cumTail: S.cum[240],
  maxAmt: S.maxAmt,
  lastPct: Number(S.lastPct.toFixed(6)),
  lastClose: S.lastClose,
  ok: S.ok,
};
// 涨跌幅必须按 pre_close 折算（不是绝对值）
out.pctFormula = Math.abs(S.pct[1] - ((P.points[1].close / P.pre_close - 1) * 100)) < 1e-9;
// 后段没有价的槽位必须是 null（不拿 0 填）
out.tailNull = S.pct.slice(4).every((v) => v === null);
// 累计额是逐槽累加，后面不再增加
out.cumHold = S.cum[240] === S.cum[3] && Math.abs(S.cum[3] - 3 * 5e9) < 1e-6;

// ---- 缺 pre_close：整列 null，不冒充 0% ----
const S2 = buildSeries(mkPayload({ pre: null, k: 3 }));
out.noPre = { lastPct: S2.lastPct, allNull: S2.pct.every((v) => v === null), ok: S2.ok };

// ---- 没 session 的 payload（多日分时的 days[]）走默认时间轴 ----
const flat = mkPayload({ k: 5 });
delete flat.session;
const S3 = buildSeries(flat);
out.defaultSlots = { n: S3.slots.length, first: S3.slots[0], midday: S3.slots[121], last: S3.slots[240] };

// ---- 纵轴半幅 ----
out.half = {
  empty: halfSpanOf([]),
  tiny: halfSpanOf([0.02, -0.01]),
  oneFive: halfSpanOf([-1.5, 0.3]),
  plus: halfSpanOf([2.0]),
};

// ---- 分段颜色分时线（零轴上红 / 下绿）：跨零要在零轴上接住，不丢段、不留缝 ----
const upOnly = lineTonePaths([0, 0.5, 1.0], 2, 112);
const downOnly = lineTonePaths([-0.1, -0.5], 2, 112);
const cross = lineTonePaths([0.4, -0.4], 2, 112);
const broken = lineTonePaths([0.5, 0.6, null, -0.5, -0.6], 2, 112);
const flatLine = lineTonePaths([0, 0], 2, 112);
out.tones = {
  upD: upOnly.up,
  upDown: upOnly.down,
  downUp: downOnly.up,
  downD: downOnly.down,
  crossUp: cross.up,
  crossDown: cross.down,
  crossBoth: cross.up.length > 0 && cross.down.length > 0,
  crossMid: /56\.0/.test(cross.up) && /56\.0/.test(cross.down),
  brokenM: (broken.up.match(/M/g) || []).length + '/' + (broken.down.match(/M/g) || []).length,
  brokenStreak: (broken.up.match(/L/g) || []).length + '/' + (broken.down.match(/L/g) || []).length,
  flatMid: /M0\.0 56\.0/.test(flatLine.up),
  short: lineTonePaths([0.1], 2, 112).up,
};

// ---- 面积层已停用（2026-12-05 主人：零轴到价格线的填充不要）——只验线路径 ----

// ---- 分钟额柱：按上一分钟收盘分涨跌，宽度按 241 槽位算 ----
const bars = volBars([0, 3e9, 1e9, 6e9], [0, 100, 101, 99], 6e9, 40);
out.bars = {
  bw: bars.bw,
  up: (bars.up.match(/M/g) || []).length,
  down: (bars.down.match(/M/g) || []).length,
  zeroAmtSkipped: !/M0\.0 0/.test(bars.up),
  noMax: volBars([1, 2], [1, 2], 0, 40).up,
  full: /V0\.0/.test(bars.up + ' ' + bars.down),
};

// ---- 较昨同刻量比 ----
out.ratio = {
  oneTwoFive: ratioText(100, 80),
  noBase: ratioText(100, 0),
  missing: ratioText(100, null),
  half: ratioText(50, 100),
};

// ---- 成交对比（今日累计额 − 昨同刻累计额） ----
const dS = diffSeries([10, 20, 30, 40], [10, 15, 30, 50]);
out.diff = {
  series: dS,
  len: dS.length,
  maxAbs: maxAbsOf(dS),
  emptyMax: maxAbsOf([]),
};
// 缺失基准的槽位必须是 null（不拿 0 充数）
out.diffGap = diffSeries([5, 6], [5]);
// 2026-12-07：成交对比背景只画到「当前有成交」的分钟——未到的槽位必须被剔掉
// （否则 cum 沿用到收盘，差值会斜到 15:00，图上就是一大块三角盖满半张图）
const dMasked = maskByClose(diffSeries(S.cum, S.cum.map((v) => v / 2)), S.close);
out.mask = {
  firstNullAfterFilled: dMasked.slice(S.filled).every((v) => v === null),
  filledNonNull: dMasked.slice(0, S.filled).every((v) => v !== null),
  keepsRatioCum: S.cum[240] === S.cum[3],
  emptyClose: maskByClose([1, 2], []).every((v) => v === null),
};
const dp = diffAreaPaths([0, 5, -5, 8], 8, 112);
out.diffPaths = {
  up: dp.up.slice(0, 1),
  down: dp.down.slice(0, 1),
  upClosed: /Z$/.test(dp.up) && /Z$/.test(dp.down),
  upHasMid: /56\.0/.test(dp.up),
  // 全正 -> 只有上面一块；全负 -> 只有下面一块
  onlyUp: diffAreaPaths([1, 2, 3], 3, 112).down === '',
  onlyDown: diffAreaPaths([-1, -2, -3], 3, 112).up === '',
  zeroMax: diffAreaPaths([1, 2], 0, 112),
  none: diffAreaPaths([null, null], 5, 112),
};

// ---- 拖拽排序：吃顺序表，排过的按表、没排过的接在后面（保持原相对序） ----
const C = [{ ts: 'A' }, { ts: 'B' }, { ts: 'C' }, { ts: 'D' }];
out.order = {
  noop: applyOrder(C, []).map((x) => x.ts),
  full: applyOrder(C, ['D', 'B', 'A', 'C']).map((x) => x.ts),
  partial: applyOrder(C, ['C']).map((x) => x.ts),
  stale: applyOrder(C, ['Z', 'B']).map((x) => x.ts),
  bad: applyOrder(C, null).map((x) => x.ts),
};

// ---- 均价线（2026-12-07 主人：分时网格也加均价线） ----
// 1) 正常均价（与收盘同量级）→ 有涨幅列，与 pct 同轴
const avgOkPts = [];
for (let i = 0; i < 6; i += 1) {
  avgOkPts.push({ t: P.session.slots[i], close: 3600 + i, avg: 3600.5 + i * 0.8, amount: 1e9, volume: 1e6 });
}
const SAvg = buildSeries({ ok: true, pre_close: 3600, session: P.session, points: avgOkPts });
// 2) 指数坏均价（avg 恒为 100）→ 一律当没有，不画歪线
const avgBadPts = avgOkPts.map((p, i) => ({ t: p.t, close: 3600 + i, avg: 100, amount: 1e9, volume: 1e6 }));
const SBad = buildSeries({ ok: true, pre_close: 3600, session: P.session, points: avgBadPts });
const pa = avgLinePath(SAvg.avg, 1, 112);
const xs = (pa.match(/[ML]\s*(-?[\d.]+)/g) || []).map((m) => Number(m.replace(/[ML]\s*/, '')));
let mono = true;
for (let i = 1; i < xs.length; i += 1) if (!(xs[i] >= xs[i - 1])) mono = false;
out.avg = {
  okNonNull: SAvg.avg.slice(0, 6).every((v) => v !== null),
  okPct: Math.abs(SAvg.avg[3] - ((3600.5 + 3 * 0.8) / 3600 - 1) * 100) < 1e-9,
  badAllNull: SBad.avg.every((v) => v === null),
  tailNull: SAvg.avg.slice(6).every((v) => v === null),
  pathStarts: pa.slice(0, 1),
  pathMono: mono,
  pathShorter: avgLinePath([null, 1, null], 1, 112),
  pathEmpty: avgLinePath([], 1, 112) === '' && avgLinePath([1], 1, 112) === '',
  halfWithAvg: halfSpanOf([0.1, null].concat(new Array(6).fill(null))) < 1
    && halfSpanOf([0.1, 0.4]) >= 0.43,
};

// ---- idx_amv 历史分时序列映射、合并与小缺口桥接 ----
const amvSum = {
  ok: true,
  date: '2026-12-24',
  idx_amv_series: {
    ts: ['09:30', '11:30', '12:00', '15:00'],
    codes: { '000300.SH': [0.2, 0.5, 0.6, 0.9] },
  },
};
const mapped = buildAmvSlotSeries(amvSum, '000300.SH', P.session.slots, '20261224');
const mismatch = buildAmvSlotSeries(amvSum, '000300.SH', P.session.slots, '20261223');
const missingCode = buildAmvSlotSeries(amvSum, '000001.SH', P.session.slots, '20261224');
const liveArr = new Array(SLOT_N).fill(null);
liveArr[120] = 0.77;
liveArr[150] = 0.88;
const merged = mergeAmvSeries(mapped, liveArr, SLOT_N);
const gapSmall = new Array(30).fill(null);
gapSmall[0] = 0.1; gapSmall[5] = 0.4; gapSmall[10] = 0.2;
const gapLarge = new Array(30).fill(null);
gapLarge[0] = 0.1; gapLarge[2] = 0.2; gapLarge[20] = 0.5; gapLarge[22] = 0.6;
const dSmall = amvOverlayPath(gapSmall, 1, 112);
const dLarge = amvOverlayPath(gapLarge, 1, 112);
out.idxAmv = {
  slot0: mapped ? mapped[0] : null,
  slot120: mapped ? mapped[120] : null,
  slot240: mapped ? mapped[240] : null,
  mismatchNull: mismatch === null,
  missingNull: missingCode === null,
  mergedPreservesHist: merged ? (merged[0] === 0.2 && merged[240] === 0.9) : false,
  mergedOverlaysLive: merged ? (merged[120] === 0.77 && merged[150] === 0.88) : false,
  smallGapSingleM: (dSmall.match(/M/g) || []).length === 1 && (dSmall.match(/L/g) || []).length === 2,
  largeGapSplitM: (dLarge.match(/M/g) || []).length === 2,
};

console.log(JSON.stringify(out));
