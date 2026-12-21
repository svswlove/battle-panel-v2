import test from 'node:test';
import assert from 'node:assert/strict';

import {
  bindPerfChartTheme,
  computeChartModel,
  drawPerfChart,
  formatHoverSummary,
  hitTestChartX,
} from '../../plugins/agent_arena/frontend/perf_chart.js';
import {
  filterDisciplineItems,
  renderPerformanceWorkspace,
} from '../../plugins/agent_arena/frontend/performance_view.js';

const SAMPLE_CURVE = {
  available: true,
  latest_return_pct: 4.5,
  sh_return_pct: 1.8,
  alla_return_pct: 3.1,
  excess_vs_sh_pct: 2.7,
  excess_vs_alla_pct: 1.4,
  max_drawdown_pct: 1.25,
  points: [
    { date: '20261215', label: '2026-12-15', equity: 100000, pet_ret_pct: 0.0, sh_ret_pct: 0.0, alla_ret_pct: 0.0 },
    { date: '20261216', label: '2026-12-16', equity: 102000, pet_ret_pct: 2.0, sh_ret_pct: 1.0, alla_ret_pct: 1.5 },
    { date: '20261217', label: '2026-12-17', equity: 104500, pet_ret_pct: 4.5, sh_ret_pct: 1.8, alla_ret_pct: 3.1 },
  ],
};

test('computeChartModel, hitTestChartX and formatHoverSummary work across benchmark modes', () => {
  const mBoth = computeChartModel(SAMPLE_CURVE.points, 'both', { width: 600, height: 220 });
  assert.equal(mBoth.points.length, 3);
  assert.equal(mBoth.series.length, 3);
  assert.ok(mBoth.yMin < 0 && mBoth.yMax > 4.5);

  const mSh = computeChartModel(SAMPLE_CURVE.points, 'sh', { width: 600, height: 220 });
  assert.deepEqual(mSh.series.map((s) => s.key), ['sh', 'pet']);

  const idx = hitTestChartX(mBoth, mBoth.points[1].x + 2);
  assert.equal(idx, 1);

  const hover = formatHoverSummary(SAMPLE_CURVE.points[2]);
  assert.match(hover, /2026-12-17/);
  assert.match(hover, /\+4\.50%/);
  assert.match(hover, /超额 \+2\.70%/);
});

test('drawPerfChart renders with mocked 2d context and bindPerfChartTheme cleans up listener', () => {
  const prevDoc = globalThis.document;
  const prevWin = globalThis.window;
  const prevGcs = globalThis.getComputedStyle;
  const listeners = new Map();
  globalThis.document = {
    documentElement: {
      getAttribute: (k) => (k === 'data-theme-base' ? 'dark' : 'dark'),
    },
    addEventListener: (ev, fn) => listeners.set(ev, fn),
    removeEventListener: (ev, fn) => {
      if (listeners.get(ev) === fn) listeners.delete(ev);
    },
  };
  globalThis.window = { devicePixelRatio: 1 };
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => 'rgb(100, 180, 255)' });

  try {
    let ops = 0;
    const fakeCtx = {
      save() {},
      restore() {},
      scale() {},
      clearRect() {},
      setLineDash() {},
      beginPath() { ops += 1; },
      moveTo() {},
      lineTo() {},
      stroke() {},
      fill() {},
      arc() {},
      fillText() {},
    };
    const fakeCanvas = { clientWidth: 640, clientHeight: 220, getContext: () => fakeCtx };
    const model = drawPerfChart(fakeCanvas, SAMPLE_CURVE, { benchMode: 'both', hoverIdx: 1 });
    assert.ok(model && model.points.length === 3);
    assert.ok(ops >= 5);

    let fired = 0;
    const off = bindPerfChartTheme(() => { fired += 1; });
    assert.ok(listeners.has('panel:theme-change'));
    listeners.get('panel:theme-change')({ detail: { id: 'light' } });
    assert.equal(fired, 1);
    off();
    assert.equal(listeners.has('panel:theme-change'), false);
  } finally {
    globalThis.document = prevDoc;
    globalThis.window = prevWin;
    globalThis.getComputedStyle = prevGcs;
  }
});

test('filterDisciplineItems and renderPerformanceWorkspace output clean Chinese view', () => {
  const state = {
    seat: { agent_id: 'sandbox_cat', name: '沙箱猫', style_profile: 'short_term', ap: { daily_budget: 8, used_today: 1, remaining: 7 } },
    style_meta: {
      id: 'short_term',
      label: '短线游资',
      summary: '初始偏向短线节奏；数据全量开放，可随复盘演化',
      data_access_text: '全量行情 · 长周期日线（至多 500 根）· F10 / 筹码 / 逐笔 / 快讯无限制',
      f10_text: '全量开放 F10 财务估值',
      max_daily_bars: 500,
      ticks_text: '全量开放逐笔盘口',
      max_single_position_pct: 25,
      max_total_position_pct: 80,
      max_stop_loss_1r_pct: 6,
      blocked_wake_text: '全部 6 类哨兵自由编排',
      default_cooldown_min: 3,
      min_cooldown_min: 1,
      pulse_text: '早盘 09:25 · 尾盘 14:40 · 收盘 15:05（可自定义规则）',
    },
    sentinel: { state: 'RUNNING', state_label: '外置哨兵巡检中', tone: 'online', age_sec: 4, cycle_count: 3, hits_today: 1, t1_muted_today: 0, ap: { daily_budget: 8, used_today: 1, remaining: 7 }, recent_hits: [] },
  };
  const perf = {
    curve: SAMPLE_CURVE,
    archive: {
      live: { trade_count: 2, pass_count: 1, return_pct: 4.5, win_rate_pct: 100.0, win_trades: 1, closed_trades: 1, max_drawdown_pct: 1.25, avg_pick_alpha_pct: 2.3, hallucinated_count: 0 },
      campaign: { finished_count: 2, active_count: 0, avg_return_pct: 3.2, win_rate_pct: 100.0, avg_max_drawdown_pct: 1.5, best_return_pct: 5.0, total_violations: 0 },
      dojo: { total_count: 3, revealed_count: 3, avg_score: 88.5, high_grade_rate_pct: 66.7, avg_return_pct: 2.1 },
      overall: { total_decisions: 8, discipline_1r_rate_pct: 66.7, total_equity_diff: -600.0 },
    },
    discipline: {
      summary: { discipline_1r_rate_pct: 66.7, total_planned_trades: 3, compliant_trades: 2, total_equity_diff: -600.0, verdict: '发现 1 次改口撤止损，净值差 -600.00 元。' },
      items: [
        { id: '1', category: 'cond_cancel', category_label: '改口撤止损', scope: '实盘模拟', ts: '2026-12-17 10:15:00', ts_code: '000001.SZ', name: '平安银行', planned_rule: '原设保护止损位 9.50', actual_action: '盘中撤销保护条件单', equity_diff: -600.0, ret_diff_pct: -6.32, verdict: '改口撤止损导致净值多损 600.00 元' },
        { id: '2', category: 'force_override', category_label: '强闯红灯越线', scope: '实盘模拟', ts: '2026-12-17 11:00:00', ts_code: '600519.SH', name: '贵州茅台', planned_rule: '风控红灯拦截', actual_action: '强行越线买入', equity_diff: 150.0, ret_diff_pct: 1.5, verdict: '违纪侥幸盈利' },
      ],
    },
  };

  assert.equal(filterDisciplineItems(perf.discipline.items, 'cond_cancel').length, 1);
  const html = renderPerformanceWorkspace(state, perf, { benchMode: 'both', discFilter: 'all', hoverIdx: 2 });
  assert.match(html, /实盘净值走势曲线/);
  assert.match(html, /实盘交易档案与选股成色/);
  assert.match(html, /实盘纪律审计/);
  assert.match(html, /短线游资/);
  assert.match(html, /全量开放/);
  assert.match(html, /外置哨兵巡检中/);
  assert.match(html, /-600\.00 元/);
  const visible = html.replace(/<[^>]+>/g, ' ');
  assert.equal(visible.includes('short_term'), false);
  assert.equal(visible.includes('cond_cancel'), false);
  assert.equal(visible.includes('force_override'), false);
  assert.equal(visible.includes('NEVER_STARTED'), false);
});
