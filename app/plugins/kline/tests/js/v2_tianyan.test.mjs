/**
 * K线 v2 知行天眼副图纯函数、模式切换与图例单元测试（Node 原生 ESM，零网络）。
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  SUB_KEYS,
  createDefaultSettings,
  createKlineStore,
  mergeSettingsInto,
} from '../../frontend/v2/store.js?v=0.9.72';
import {
  alignTianyanL2,
  calcTianyan26,
  canFetchTianyanL2,
  inferVolHandsScale,
  resolveTianyanSeries,
} from '../../frontend/v2/tianyan_calc.js?v=0.9.72';
import { buildSubLegendRows } from '../../frontend/v2/sub_legend.js?v=0.9.72';

test('calcTianyan26 matches Python zhixing_tianyan formula & handles daily(股) vs weekly(手)', () => {
  const closes = new Array(30).fill(10.0).concat([11.0, 10.5, 9.0, 9.5, 8.5]);
  // Daily bars: volume in 股 (100000 股 = 1000 手), amount = close * volume
  const dailyBars = closes.map((c, i) => ({
    t8: String(20260101 + i),
    close: c,
    volume: 100000,
    amount: c * 100000,
  }));
  assert.equal(inferVolHandsScale(dailyBars), 0.01);
  const resD = calcTianyan26(dailyBars, { period: 26 });
  assert.ok(Math.abs(resD.sma[29] - 10.0) < 1e-9);
  assert.ok(Math.abs(resD.delta[30] - (1000 / 11.0)) < 1e-9);
  assert.equal(resD.delta[31], 0); // down above SMA26 -> flat
  assert.ok(Math.abs(resD.delta[32] - (-1000 / 9.0)) < 1e-9);
  assert.equal(resD.delta[33], 0); // up below SMA26 -> flat
  assert.ok(Math.abs(resD.delta[34] - (-1000 / 8.5)) < 1e-9);

  // Weekly bars from eltdx: volume already in 手 (1000 手), amount = close * 1000 * 100
  const weeklyBars = closes.map((c, i) => ({
    t8: String(20260101 + i),
    close: c,
    volume: 1000,
    amount: c * 1000 * 100,
  }));
  assert.equal(inferVolHandsScale(weeklyBars), 1.0);
  const resW = calcTianyan26(weeklyBars, { period: 26 });
  assert.ok(Math.abs(resW.values[34] - resD.values[34]) < 1e-9);
});

test('canFetchTianyanL2 & resolveTianyanSeries auto/l2/kline mode switching', () => {
  assert.equal(canFetchTianyanL2('600309.SH', 'd'), true);
  assert.equal(canFetchTianyanL2('512480.SH', 'd'), true);
  assert.equal(canFetchTianyanL2('600309.SH', 'w'), false);
  assert.equal(canFetchTianyanL2('430047.BJ', 'd'), false);
  assert.equal(canFetchTianyanL2('000001.SH', 'd'), false);
  assert.equal(canFetchTianyanL2('886108.TI', 'd'), false);

  const bars = [
    { t8: '20261211', close: 10, volume: 100000, amount: 1e6 },
    { t8: '20261214', close: 11, volume: 120000, amount: 1.32e6 },
    { t8: '20261215', close: 11.5, volume: 150000, amount: 1.725e6 },
  ];
  const l2Payload = {
    available: true,
    dates: ['20261211', '20261214', '20261215'],
    values: [-0.83, -0.79, -0.72],
    daily_ratio: [-0.01, 0.04, 0.07],
    intraday_patched: true,
    asof_date: '20261215',
    cah_source: 'cache',
  };

  // Auto + daily + L2 present -> L2 purple
  const rAutoD = resolveTianyanSeries(bars, l2Payload, { code: '600309.SH', period: 'd', mode: 'auto' });
  assert.equal(rAutoD.activeKind, 'l2');
  assert.equal(rAutoD.intradayPatched, true);
  assert.equal(rAutoD.values[2], -0.72);

  // Auto + weekly -> K-line red fallback with 周线自动
  const rAutoW = resolveTianyanSeries(bars, l2Payload, { code: '600309.SH', period: 'w', mode: 'auto' });
  assert.equal(rAutoW.activeKind, 'kline');
  assert.equal(rAutoW.fallbackReason, '周线自动');

  // Auto + BJ (no L2) -> K-line red fallback
  const rAutoBj = resolveTianyanSeries(bars, null, { code: '430047.BJ', period: 'd', mode: 'auto' });
  assert.equal(rAutoBj.activeKind, 'kline');
  assert.equal(rAutoBj.fallbackReason, '无L2自动');

  // Forced L2 + weekly -> unavailable
  const rL2W = resolveTianyanSeries(bars, l2Payload, { code: '600309.SH', period: 'w', mode: 'l2' });
  assert.equal(rL2W.activeKind, 'unavailable');
  assert.equal(rL2W.fallbackReason, '仅支持沪深日线');

  // Forced K-line + daily -> K-line red even if L2 present
  const rK = resolveTianyanSeries(bars, l2Payload, { code: '600309.SH', period: 'd', mode: 'kline' });
  assert.equal(rK.activeKind, 'kline');
  assert.equal(rK.fallbackReason, '');

  const al = alignTianyanL2(bars, l2Payload);
  assert.equal(al.covered, 3);
});

test('store persists sub.tianyan and sub.tianyanP.mode while keeping mf retired', () => {
  assert.ok(SUB_KEYS.includes('tianyan'));
  assert.equal(SUB_KEYS.includes('mf'), false);
  const def = createDefaultSettings();
  assert.equal(def.sub.tianyan, false);
  assert.equal(def.sub.tianyanP.mode, 'auto');

  const merged = mergeSettingsInto(createDefaultSettings(), {
    sub: { tianyan: true, tianyanP: { mode: 'kline' }, mf: true },
  });
  assert.equal(merged.sub.tianyan, true);
  assert.equal(merged.sub.tianyanP.mode, 'kline');
  assert.equal(merged.sub.mf, false);

  // Invalid mode falls back to auto
  const bad = mergeSettingsInto(createDefaultSettings(), {
    sub: { tianyanP: { mode: 'invalid_xyz' } },
  });
  assert.equal(bad.sub.tianyanP.mode, 'auto');

  const mem = {};
  const ls = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); } };
  const st = createKlineStore({ storage: ls, remoteSync: false });
  st.applySettings({ sub: { tianyan: true, tianyanP: { mode: 'l2' } } });
  assert.equal(st.get().settings.sub.tianyan, true);
  assert.equal(st.get().settings.sub.tianyanP.mode, 'l2');
});

test('sub_legend renders L2 purple, K-line red, and unavailable Tianyan readouts', () => {
  const kd = [{ time: 1 }, { time: 2 }];
  const rowsL2 = buildSubLegendRows({
    panes: [240, 90], keys: ['tianyan'], solo: -1, kd, idx: 1,
    ind: {
      tianyan: {
        activeKind: 'l2', values: [-0.8, -0.72], dailyRatio: [0.01, 0.052],
        intradayPatched: true, statusTag: '未验证',
      },
    },
  });
  assert.equal(rowsL2.length, 1);
  assert.equal(rowsL2[0].parts[0].label, '天眼·L2');
  assert.equal(rowsL2[0].parts[0].val, '-0.72');
  assert.equal(rowsL2[0].parts[1].label, '日比');
  assert.equal(rowsL2[0].parts[1].val, '+5.2%');
  assert.equal(rowsL2[0].parts[2].label, '盘中');

  const rowsK = buildSubLegendRows({
    panes: [240, 90], keys: ['tianyan'], solo: -1, kd, idx: 1,
    ind: {
      tianyan: {
        activeKind: 'kline', values: [12000, 12000], delta: [12000, 0],
        fallbackReason: '周线自动', statusTag: '未验证',
      },
    },
  });
  assert.equal(rowsK[0].parts[0].label, '天眼·K线');
  assert.equal(rowsK[0].parts[1].val, '平');
  assert.equal(rowsK[0].parts[2].label, '周线自动');

  const rowsUn = buildSubLegendRows({
    panes: [240, 90], keys: ['tianyan'], solo: -1, kd, idx: 1,
    ind: { tianyan: { activeKind: 'unavailable', fallbackReason: '仅支持沪深日线' } },
  });
  assert.equal(rowsUn[0].parts[0].val, '仅支持沪深日线');
});
