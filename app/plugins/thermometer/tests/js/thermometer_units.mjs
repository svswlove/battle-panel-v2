// 情绪温度计 · 纯函数单测（node，无浏览器、无网络）
//   node app/plugins/thermometer/tests/js/thermometer_units.mjs
// 守的是展示层最容易算错的四件事：分位口径、炸板率、断点分段、三态动作。
import {
  pctRank, burstRate, splitSegments, decide, bandOf, num,
  buildPrevComparisonModel, buildDimRulerModel,
  normDate8, fmtSignedPct, resolveLiveState, extractZtLiveProgress, resolveBurstState,
} from '../../frontend.js';

let failed = 0;
function eq(name, got, want) {
  const g = JSON.stringify(got);
  const w = JSON.stringify(want);
  if (g === w) { console.log('  ok   ' + name); return; }
  failed++;
  console.log('  FAIL ' + name + ' -> got ' + g + ', want ' + w);
}
function near(name, got, want, eps) {
  const e = eps === undefined ? 1e-9 : eps;
  if (got !== null && got !== undefined && Math.abs(got - want) <= e) { console.log('  ok   ' + name); return; }
  failed++;
  console.log('  FAIL ' + name + ' -> got ' + got + ', want ' + want);
}

// ---------------------------------------------------------------- num
eq('num(null) -> null', num(null), null);
eq('num("") -> null', num(''), null);
eq('num("abc") -> null', num('abc'), null);
eq('num(0) -> 0（0 不当中性值丢掉）', num(0), 0);

// ---------------------------------------------------------------- 分位（与 emotion.engine.pct_rank 同式）
// 窗口内 1..10，value=10 → (9 个严格小于 + 0.5×1) / 10 = 0.95
near('分位：最大值 0.95（并列按半分）', pctRank([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 10), 0.95);
near('分位：最小值 0.05', pctRank([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 1), 0.05);
near('分位：并列 3 个 5 → (4 + 1.5)/10', pctRank([1, 2, 3, 4, 5, 5, 5, 8, 9, 10], 5), 0.55);
eq('分位：样本 <5 → null（页面显示「缺」）', pctRank([1, 2, 3, 4], 4), null);
eq('分位：缺值不参与但不报错', pctRank([1, null, 3, 4, 5, 6], 6), 0.9);
eq('分位：当日缺值 → null', pctRank([1, 2, 3, 4, 5], null), null);
// 窗口截断：只取最近 60 个样本 —— 100 个旧 0 + 10/20/30/40/50，最后 60 个 = 55 个 0 + 5 个新值
{
  const values = new Array(100).fill(0).concat([1, 2, 3, 4, 5].map((x) => x * 10));
  const p = pctRank(values, 50, 60, 5);
  near('分位：窗口只取最近 60 个（旧样本不参与）', p, (55 + 4 + 0.5) / 60);
}

// ---------------------------------------------------------------- 炸板率
near('炸板率 = (曾涨停 − 涨停) / 曾涨停', burstRate({ zt_total: 39, zt_ever: 64 }), 25 / 64);
eq('炸板率：曾涨停 0 → null（不是 0）', burstRate({ zt_total: 0, zt_ever: 0 }), null);
eq('炸板率：缺字段 → null', burstRate({ zt_total: 39 }), null);
eq('炸板率：空行 → null', burstRate(null), null);

// ---------------------------------------------------------------- 断点分段
{
  const pts = [
    { date: '20261020', value: 50 },
    { date: '20261021', value: 60 },
    { date: '20261022', value: null },   // 缺口
    { date: '20261023', value: 70 },
    { date: '20261029', value: 23.1 },   // 断点日（四项口径）
    { date: '20261030', value: 30 },
  ];
  const segs = splitSegments(pts, '20261029');
  eq('分段：缺口与断点都要断开', segs.map((s) => s.map((p) => p.date)), [
    ['20261020', '20261021'],
    ['20261023'],
    ['20261029', '20261030'],
  ]);
  eq('分段：不给断点日 → 只按缺口断', splitSegments(pts, null).length, 2);
  eq('分段：全缺 → 0 段', splitSegments([{ date: '20261029', value: null }], '20261029').length, 0);
}

// ---------------------------------------------------------------- 三态动作（含早盘初期豁免窗）
eq('动作：冰点共振 → 等信号', decide(8.26, 23.1).label, '等信号');
eq('动作：情绪冰点但恐慌不冰 → 不加仓', decide(20, 60).label, '不加仓');
eq('动作：中性区间 → 做结构', decide(45, 30).label, '做结构');
eq('动作：偏热 → 做结构（持股为主）', decide(75, 60).label, '做结构');
eq('动作：恐慌过热压过偏热 → 不加仓', decide(75, 85).label, '不加仓');
eq('动作：情绪缺失 → 不出判定', decide(null, 23.1).label, '缺读数');
{
  const e1 = decide(12.5, 18.0, { liveEarly: true });
  eq('动作：早盘初期 <25（即使恐慌<25）不触发冰点共振 → 早盘观察', e1, {
    key: 'wait',
    label: '早盘观察',
    why: '早盘初期（09:30–09:45）样本波动较大，暂不触发冰点硬警报，待 09:45 后确认',
  });
  const e2 = decide(20.0, 60.0, { liveEarly: true });
  eq('动作：早盘初期 <25（单侧冰点）不触发不加仓 → 早盘观察', e2.label, '早盘观察');
  eq('动作：早盘初期 >=25 照常走做结构', decide(45, 40, { liveEarly: true }).label, '做结构');
  eq('动作：早盘初期恐慌>=70 照常走不加仓', decide(45, 75, { liveEarly: true }).label, '不加仓');
  eq('动作：liveEarly=false 照常触发冰点共振', decide(12.5, 18.0, { liveEarly: false }).label, '等信号');
}

// ---------------------------------------------------------------- v2.0 实时态与进度纯函数
eq('normDate8：横杠日期归一', normDate8('2026-12-14'), '20261214');
eq('normDate8：8位日期保持', normDate8('20261214'), '20261214');
eq('fmtSignedPct：正负零缺', [fmtSignedPct(2.35), fmtSignedPct(-1.2), fmtSignedPct(0), fmtSignedPct(null)], ['+2.35%', '-1.20%', '0.00%', '缺']);
eq('resolveLiveState：老 v1.1 payload 默认 CLOSE', resolveLiveState({}, {}), {
  isLive: false, livePhase: 'CLOSE', liveTime: null, liveProgress: null, liveEarly: false,
});
eq('resolveLiveState：盘中早盘初期', resolveLiveState(
  { is_live: true, live_phase: 'INTRADAY', live_time: '09:38', live_progress: 0.34, live_early: true },
  { is_live: true, live_phase: 'INTRADAY', live_time: '09:38', live_progress: 0.34, live_early: true }
), {
  isLive: true, livePhase: 'INTRADAY', liveTime: '09:38', liveProgress: 0.34, liveEarly: true,
});
{
  const p = extractZtLiveProgress({
    zt_total: 28,
    factors: [{ key: 'zt_total', raw: 28, threshold: 24.6, raw_threshold: 41, progress: 0.6 }],
  });
  eq('因子1进度提取：progress < 1', p.text, '实时 28 家 / 同时段预期 24.6 家（进度 60%）');
  eq('因子1进度提取：progress === 1 返回 null', extractZtLiveProgress({
    zt_total: 45,
    factors: [{ key: 'zt_total', raw: 45, threshold: 41, raw_threshold: 41, progress: 1.0 }],
  }), null);
  const bClamped = resolveBurstState({
    zt_total: 51,
    zt_ever: 98,
    factors: [{ key: 'burst', raw: 0.4796, points: -20.0, participated: true }],
  }, { isLive: false });
  eq('因子3炸板：优先读后端 points (-20)', [bClamped.participated, bClamped.points], [true, -20]);
  const bFallback = resolveBurstState({ zt_total: 51, zt_ever: 98 }, { isLive: false });
  eq('因子3炸板：无 factors 时兜底 clamp ±20', [bFallback.participated, bFallback.points], [true, -20]);
  const bSmall = resolveBurstState({
    zt_total: 2,
    zt_ever: 5,
    factors: [{ key: 'burst', raw: 0.6, points: 0.0, participated: false }],
  }, { isLive: true });
  eq('因子3炸板：participated=false 不参与不扣分', [bSmall.participated, bSmall.points], [false, null]);
}

// ---------------------------------------------------------------- 档位（与 emotion.BANDS 同值）
eq('档位：8.26 → 冰点', bandOf(8.26).label, '冰点');
eq('档位：25 → 偏冷（下界含）', bandOf(25).label, '偏冷');
eq('档位：40 → 中性', bandOf(40).label, '中性');
eq('档位：55 → 偏热', bandOf(55).label, '偏热');
eq('档位：70 → 亢奋', bandOf(70).label, '亢奋');
eq('档位：缺值 → null', bandOf(null), null);

// ---------------------------------------------------------------- 前一日对比模型
{
  const hist = [];
  const pdates = {};
  const flowSeries = [];
  for (let i = 0; i < 10; i += 1) {
    const date = '202611' + String(i + 1).padStart(2, '0');
    hist.push({
      date,
      score: 30 + i * 4,
      up_cnt: 1500 + i * 200,
      down_cnt: 3500 - i * 200,
      zt_total: 20 + i * 5,
      zt_ever: 30 + i * 6,
      dt_total: 5 + i * 2,
      height: 3 + (i % 5),
      lb2plus: 6 + i,
    });
    pdates[date] = {
      date,
      value: 25 + i * 5,
      median_pct: -1 + i * 0.3,
      amount_ratio: 0.8 + i * 0.05,
    };
    flowSeries.push({ date, zc_pct: -2 + i * 0.5, net_yi: -40 + i * 12 });
  }
  const prev = hist[hist.length - 2];
  const cmp = buildPrevComparisonModel({ prev, hist, pdates, amtPrev: 1.5e12 });
  eq('前日对比：总温度取 prev.score', cmp.score, prev.score);
  eq('前日对比：恐慌广度取 pdates[prev.date].value', cmp.panic, pdates[prev.date].value);
  near('前日对比：涨跌家数占比', cmp.breadth.upPct, (prev.up_cnt / (prev.up_cnt + prev.down_cnt)) * 100, 0.1);
  // 前日 amount_ratio 是前 9 天里最大值 → (8 + 0.5) / 9 = 94.44%
  near('前日对比：成交额量能滚动分位', cmp.volume.pct, (8.5 / 9) * 100, 0.1);

  const emptyCmp = buildPrevComparisonModel({ hist: [hist[0]], pdates: {} });
  eq('前日对比：缺前日不编造（score=null）', emptyCmp.score, null);
  eq('前日对比：缺前日不编造（panic=null）', emptyCmp.panic, null);
  eq('前日对比：缺前日不编造（breadth=null）', emptyCmp.breadth, null);
  eq('前日对比：缺前日不编造（volume=null）', emptyCmp.volume, null);

  const dim = {
    key: 'test', label: '测试', score: 60,
    items: [
      { key: 'zt_total', label: '涨停家数', raw: 65, unit: '家', direction: 'high_hot', percentile: 0.95, oriented: 0.95, used: true },
      { key: 'dt_total', label: '跌停家数', raw: 23, unit: '家', direction: 'low_hot', percentile: 0.95, oriented: 0.05, used: true },
      { key: 'main_ratio', label: '主力资金', raw: 2.5, unit: '%', direction: 'high_hot', percentile: 0.95, oriented: 0.95, used: true },
      { key: 'northbound', label: '北向资金', raw: null, unit: '亿', direction: 'high_hot', percentile: null, oriented: null, used: false },
    ],
  };
  const rm = buildDimRulerModel(dim, { today: hist[hist.length - 1], prev, hist, pdates, flowSeries });
  const zt = rm.items.find((x) => x.key === 'zt_total');
  const dt = rm.items.find((x) => x.key === 'dt_total');
  const mf = rm.items.find((x) => x.key === 'main_ratio');
  const nb = rm.items.find((x) => x.key === 'northbound');
  near('维度前日：正向项 zt_total 热度 = 分位', zt.prevHeatPct, (8.5 / 9) * 100, 0.15);
  eq('维度前日：正向项 rawText', zt.prevRawText, '60家');
  // dt_total 在前 9 天也是最大值（分位 8.5/9），反向项热度 = 1 - 8.5/9 ≈ 5.6%，但标尺展示按实际家数分位正向展示
  near('维度前日：反向项 dt_total 严格取 1 - 分位', dt.prevHeatPct, (0.5 / 9) * 100, 0.15);
  eq('跌停家数正向展示：directDisplay=true 且 invertBar=false', [dt.directDisplay, dt.invertBar], [true, false]);
  near('跌停家数正向展示：barPct 按实际分位 95%', dt.barPct, 95, 0.1);
  eq('跌停家数正向展示：barColorVar 使用 --down', dt.barColorVar, '--down');
  near('跌停家数正向展示：prevBarPct 按昨日实际分位', dt.prevBarPct, (8.5 / 9) * 100, 0.15);
  near('维度前日：主力资金 main_ratio 滚动分位', mf.prevHeatPct, (8.5 / 9) * 100, 0.15);
  eq('维度前日：无历史序列项返 null 不编造', nb.prevHeatPct, null);
}

console.log(failed ? 'FAILED ' + failed : 'ALL OK');
process.exit(failed ? 1 : 0);
