/**
 * K线 v2 右侧「概览」四层决策模型、大霄×PEG 双印章、1R 排雷灯与回放防未来隔离单测。
 * 运行：node --test app/plugins/kline/tests/js/v2_overview.test.mjs
 */

import test from 'node:test';
import assert from 'node:assert/strict';

import { createKlineStore } from '../../frontend/v2/store.js?v=0.9.72';
import { createDataCache } from '../../frontend/v2/data_cache.js?v=0.9.72';
import { buildOverviewModel, buildValuationCrossIndex } from '../../frontend/v2/overview_model.js?v=0.9.72';
import { mountOverviewPanel, renderOverviewHtml } from '../../frontend/v2/split_info.js?v=0.9.72';

function makeFakeContainer(isReplayFn = () => false) {
  const listeners = Object.create(null);
  const doc = {
    defaultView: {
      __v2SimShell: {
        isReplay: isReplayFn,
        getSession: () => (isReplayFn() ? { session_id: 's1', as_of_date: '20260420', reveal: false } : null),
      },
    },
    dispatchEvent() {},
  };
  return {
    ownerDocument: doc,
    innerHTML: '',
    addEventListener(ev, fn) { listeners[ev] = fn; },
    removeEventListener(ev) { delete listeners[ev]; },
    triggerClick(attrMap) {
      const target = {
        closest(sel) {
          for (const [k, val] of Object.entries(attrMap)) {
            if (sel.includes(k)) return { dataset: val };
          }
          return null;
        },
      };
      listeners.click?.({ target, stopPropagation() {} });
    },
  };
}

test('overview_model: computes PE/PB percentiles, true free-float turnover, Daxiao/PEG badges, chips & clean 1R lamp', () => {
  const cross = buildValuationCrossIndex(
    {
      ok: true,
      branch4: {
        rows: [{ code: '002832.SZ', score: 82.6, grade: '优质好股', action: '低吸配置', raw: { div: 2.35, pe: 22.0, pb: 3.1, roe: 14.2 }, dims: { valuation: 78, roe: 88 } }],
      },
    },
    {
      pool: [{ code: '002832', peg: 0.84, peg_cagr: 0.91, pe_fwd: 17.5, g_pct: 20.8, cagr_fwd2y_pct: 19.2, analyst_count: 16 }],
      revision: { threshold: 1.0, up_top: [{ code: '002832', chg_pct: 3.4 }] },
    },
  );

  const vm = buildOverviewModel({
    code: '002832.SZ',
    name: '比音勒芬',
    boards: {
      industry_detail: [{ name: '服装家纺', code: '881133.TI' }],
      concept_detail: [
        { name: '首发经济', code: 'C1' }, { name: '微信小店', code: 'C2' },
        { name: '冰雪产业', code: 'C3' }, { name: '高股息', code: 'C4' },
        { name: '新零售', code: 'C5' }, { name: '粤港澳', code: 'C6' },
      ],
      risk_badge: { mae5_p50: 3.2, mae5_p80: 5.1, mae_tier: '低' },
    },
    quote: { last: 32.0, pre_close: 30.0, change_pct: 6.67, limit_up: 33.0, limit_down: 27.0, stats: { turnover: 2.5, vol_ratio: 1.85 } },
    f10: {
      total_mcap: 182.6e8, float_mcap: 123.8e8, pe_ttm: 22.4, pe_pct: 18.5, pb_mrq: 3.21, pb_pct: 14.2,
      main_net_today: 45200000, main_ratio_today: 8.6, main_net_5d: 1.25e8,
      north: { date: '2026-09-30', ratio: 3.45, chg_pct: 0.62 },
      eps_forecast: { year: 2026, eps: 1.82, org_count: 16 },
      perf_q: { periods: [{ rq: '2026-09-30', net: 2.8, yoy_net: 21.5, rev_yoy: 19.4, gross: 75.0 }] },
      gdhs: { periods: [{ rq: '2026-09-30', holders: 24500, chg_pct: -8.6, avg_hold: 15800 }] },
      rzrq: [{ date: '2026-12-24', rz_balance: 3.7e8, rz_net_buy: 9.2e6 }, { date: '2026-12-23', rz_balance: 3.6e8 }],
      gd_plans: [{ date: '2026-11-10', dir: '拟增持', role: '控股股东', who: '谢秉政', status: '进行中' }],
    },
    ovExt: {
      region: '广东·广州', positioning: '高尔夫服饰领军企业', broad_indices: ['中证1000'],
      float_shares: 386937400, free_float: 193468700, // 50% free float -> real turnover = 2.5% * 2 = 5.0%
      report_date: '2026-09-30', roe: 13.47, deduct_yoy: 27.15, debt_ratio: 30.7, ocf_ps: 1.61,
      div_ps_ttm: 0.96, // 0.96 / 32.0 = 3.00%
      inst: { date: '2026-09-30', count: 81, count_chg: 5, float_pct: 27.05, pct_chg: 1.2 },
      smart_tags: ['社保养老', '公募×3'],
      next_unlock: null,
    },
    cross,
    isReplay: false,
  });

  assert.equal(vm.identity.region, '广东·广州');
  assert.equal(vm.identity.positioning, '高尔夫服饰领军企业');
  assert.ok(Math.abs(vm.market.freeFloatMcap - 193468700 * 32.0) < 1e3);
  assert.ok(Math.abs(vm.market.realTurnover - 5.0) < 1e-6);
  assert.ok(Math.abs(vm.valuation.divYield - 3.0) < 1e-6);
  assert.equal(vm.valuation.daxiaoBadge.badge, '大霄 83分 · 优质');
  assert.equal(vm.valuation.pegBadge.badge, 'PEG 0.84 · 预期上修');
  assert.equal(vm.fundamentals.deductLabel, '扣非净利同比');
  assert.equal(vm.fundamentals.deductYoy, 27.15);
  assert.equal(vm.chips.holdersBadge, '集中');
  assert.equal(vm.risk.risks.length, 0);

  const htmlFolded = renderOverviewHtml(vm, { concept_detail: [{ name: 'A' }, { name: 'B' }, { name: 'C' }, { name: 'D' }, { name: 'E' }] }, null, { conceptsExpanded: false });
  assert.ok(htmlFolded.includes('PE(TTM)') && htmlFolded.includes('PB(MRQ)'));
  assert.ok(htmlFolded.includes('大霄 83分 · 优质') && htmlFolded.includes('PEG 0.84 · 预期上修'));
  assert.ok(htmlFolded.includes('自由流通') && htmlFolded.includes('真实换手'));
  assert.ok(htmlFolded.includes('+1概念'));
  assert.ok(htmlFolded.includes('✓ 近期无解禁 / 在途减持 / 现金流硬伤'));
});

test('overview_model: flags 1R risk landmines (unlock, reduction plan, value trap, loss, high debt + negative OCF)', () => {
  const cross = buildValuationCrossIndex(null, {
    pool: [{ code: '600999', peg: 1.95, pe_fwd: 28.0, g_pct: -12.0 }],
    revision: { down_top: [{ code: '600999', chg_pct: -15.2 }] },
  });
  const vm = buildOverviewModel({
    code: '600999.SH',
    name: '*ST示例',
    quote: { last: 10.0, pre_close: 10.0 },
    f10: {
      total_mcap: 50e8, pe_ttm: -14.2, pb_mrq: 4.5, is_new: true, ipo_date: '2026-06-01',
      gd_plans: [{ date: '2026-12-10', dir: '拟减持', role: '控股股东', who: '某集团', status: '进行中' }],
    },
    ovExt: {
      debt_ratio: 78.5, ocf_ps: -0.45,
      next_unlock: { date: '2027-01-10', days: 16, float_pct: 12.4, kind: '首发限售' },
    },
    cross,
    isReplay: false,
  });

  assert.equal(vm.valuation.isLoss, true);
  const riskTxts = vm.risk.risks.map((r) => r.txt);
  assert.ok(riskTxts.some((t) => t.includes('ST')));
  assert.ok(riskTxts.some((t) => t.includes('16天后解禁') && t.includes('12.4%')));
  assert.ok(riskTxts.some((t) => t.includes('在途减持')));
  assert.ok(riskTxts.some((t) => t.includes('高负债79%+现金流负')));
  assert.ok(riskTxts.some((t) => t.includes('TTM 业绩亏损')));
  assert.ok(riskTxts.some((t) => t.includes('盈利一致预期下修')));
});

test('mountOverviewPanel: enforces strict anti-lookahead in Sim Replay mode and supports concept expand/tab jump', async () => {
  let replay = true;
  const calls = [];
  const el = makeFakeContainer(() => replay);
  const store = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
  store.openStock({ code: '002832.SZ', name: '比音勒芬', period: 'd', viewMode: 'split' });
  store.setRightDrawerTab('overview', { persist: false });

  let switchedTab = '';
  const dc = {
    abortScope() {},
    getCandle: async () => ({ boards: { industry: ['服装家纺'], concepts: ['C1', 'C2', 'C3', 'C4', 'C5'] } }),
    getQuote5: async () => { calls.push('quote5'); return { last: 25.0, pre_close: 24.0, change_pct: 4.17, stats: { turnover: 1.8 } }; },
    getF10: async () => { calls.push('f10_live_LEAK'); return { pe_ttm: 99, total_mcap: 999e8 }; },
    getScore: async () => { calls.push('score_live_LEAK'); return {}; },
    getValuationCross: async () => { calls.push('cross_live_LEAK'); return {}; },
    getOverview: async () => {
      calls.push(replay ? 'ov_pit' : 'ov_live');
      return replay
        ? { sim_replay: true, sim_sealed: true, float_shares: 3.5e8, report_date: '2025-12-31', roe: 16.5, rev_yoy: 12.3, net_yoy: 15.8, gross_margin: 74.2, pe_ttm_fb: 18.4, div_yield_pit: 3.15 }
        : { sim_replay: false, region: '广东·广州', positioning: '高尔夫服饰领军企业', float_shares: 3.8e8, free_float: 3.1e8, roe: 13.5 };
    },
  };

  const panel = mountOverviewPanel(el, store, dc, {
    onSwitchTab: (t) => { switchedTab = t; },
  });
  await panel.refresh(false);

  // Replay mode must NEVER touch live F10, live v6 score, or live Daxiao/PEG cross endpoints!
  assert.equal(calls.includes('f10_live_LEAK'), false);
  assert.equal(calls.includes('score_live_LEAK'), false);
  assert.equal(calls.includes('cross_live_LEAK'), false);
  assert.ok(el.innerHTML.includes('回放防未来'));
  assert.ok(el.innerHTML.includes('已披露 25Q4'));
  assert.ok(el.innerHTML.includes('+1概念'));

  // Toggle +1概念 -> expands to show all 5 concepts and 收起 button
  el.triggerClick({ 'data-ov-more': { ovMore: '1' } });
  assert.ok(el.innerHTML.includes('收起'));

  // Trigger tab switch to F10
  el.triggerClick({ 'data-ov-tab': { ovTab: 'f10' } });
  assert.equal(switchedTab, 'f10');

  panel.unmount();
});

test('data_cache: abortScope on drawer_overview never cancels shared in-flight request awaited by main scope', async () => {
  let resolveFetch = null;
  const dc = createDataCache((url, opts) => new Promise((res, rej) => {
    opts?.signal?.addEventListener('abort', () => rej(Object.assign(new Error('Aborted'), { name: 'AbortError' })), { once: true });
    resolveFetch = () => res({ ok: true, json: async () => ({ bars: [{ t: '20261225', c: 10 }], boards: { industry: ['软件'] } }) });
  }));

  const pOv = dc.getCandle('002832.SZ', 'd', { limit: 240, includeMf: false, scope: 'drawer_overview' });
  const pMain = dc.getCandle('002832.SZ', 'd', { limit: 240, includeMf: false, scope: 'main' });
  dc.abortScope('drawer_overview');
  resolveFetch();

  const mainRes = await pMain;
  assert.equal(mainRes.bars.length, 1);
  await pOv.catch(() => null);
});
