// dashboard 卡片 · 前端模块化拆分与交互契约离线单测（Node node:test + JSDOM）
// 跑法：node --test app/plugins/dashboard/tests/js/dashboard_frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));

// 1. 先在纯 Node（无 window / document）下直接 import 全部拆分模块，证明 import 期零 DOM 依赖、零副作用
assert.equal(typeof globalThis.document, 'undefined', 'import 前不应存在全局 document');

import { DASHBOARD_CSS, DASHBOARD_STYLE_ID, ensureDashboardCss } from '../../frontend/css.js';
import {
  M_GATE, M_WD, computePositionMetrics, heroHtml, gatesHtml, capRulerHtml, kpisHtml, normalizeStockCode,
} from '../../frontend/hero.js';
import {
  PAGE_SIZE, POS_HEADS, buildDefenseMap, buildPositionPool,
  defenseCapsuleHtml, historyHtml, paginateRows, pnlBarHtml, posHtml, workbenchBodyHtml, workbenchHeadHtml,
} from '../../frontend/tables.js';
import dashboardMod from '../../frontend.js';

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* 向上找 node_modules */ }
  let cur = HERE;
  while (true) {
    const cand = join(cur, 'node_modules', 'jsdom');
    if (existsSync(cand)) return req(cand);
    const parent = dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  throw new Error('找不到 jsdom 模块');
}

function sampleData() {
  const ledger = {
    ok: true,
    mode: 'paper',
    asof: '2026-12-11 14:30:05',
    account: {
      total_asset: 500000,
      cash: 275000,
      available_cash: 260000,
      frozen_cash: 15000,
      market_value: 225000,
      position_pnl: 12500,
      position_pnl_pct: 5.88,
      day_pnl: -2300,
      day_pnl_pct: -0.46,
      cash_ratio: 55.0,
    },
    positions: [
      {
        code: '600519', name: '贵州茅台', qty: 100, available_qty: 100, frozen_qty: 0,
        cost_price: 1500, price: 1580, price_source: 'quote',
        pnl: 8000, pnl_pct: 5.33, day_pnl: -1200, day_pnl_pct: -0.75,
        market_value: 158000, weight_pct: 70.22, bought_today: 0, sold_today: 0,
      },
      {
        code: '300750.SZ', name: '宁德时代', qty: 300, available_qty: 200, frozen_qty: 100,
        cost_price: 210, price: 223.333, price_source: 'cost_fallback',
        pnl: 4500, pnl_pct: 6.35, day_pnl: -1100, day_pnl_pct: -1.62,
        market_value: 67000, weight_pct: 29.78, bought_today: 100, sold_today: 0,
      },
    ],
    trades: [
      { time: '10:15:02', code: '300750.SZ', name: '宁德时代', side: 'BUY', price: 222.5, qty: 100, amount: 22250, fee: 11.1 },
    ],
    conds_expiring: [
      { cond_id: 'C1', code: '600519.SH', name: '贵州茅台', label: '止损', days_left: 2 },
    ],
    book: {
      active: [
        { kind: 'order', id: 'O1', time: '14:10:00', code: '300750.SZ', name: '宁德时代', side: 'SELL', price: 230, qty: 100, status: '挂单', raw_status: 'REPORTED' },
        { kind: 'cond', id: 'C1', time: '09:35:00', code: '600519.SH', name: '贵州茅台', label: '止损', price: 1520, qty: 100, status: '监控中', raw_status: 'ACTIVE', days_left: 2, expiring: true },
      ],
      history: [
        { kind: 'order', id: 'O0', time: '09:45:00', code: '000001.SZ', name: '平安银行', side: 'BUY', price: 11.2, qty: 500, status: '已撤', raw_status: 'CANCELLED' },
      ],
      hist_total: 1,
      hist_max: 50,
    },
  };
  const dash = {
    meta: { producer: 'engine', generated_at: '2026-12-11 14:30:00', source: 'paper_account' },
    engine: { state: 'ARMED', kill_switch: { active: false, reason: '解除急停' } },
    environment: { market_regime: 'RANGE', env_coefficient: 0.6 },
    risk_locks: { kill_switch_off: true, single_order_cap_ok: true },
    watchdog: { present: true, overall: 'OK', last_check: '14:30:00', alerts_today: 0 },
  };
  const gates = {
    gate1: { name: '情绪门', state: 'GREEN', reason: '涨停 72 家、跌停 6 家', data_asof: '2026-12-11 14:29:00', data_stale: false },
    gate2: {
      name: '持仓门',
      state: 'YELLOW',
      data_asof: '2026-12-11 14:30:00',
      data_stale: false,
      items: [
        { ts_code: '600519.SH', name: '贵州茅台', price: 1580, stop_price: 1565, distance_pct: 0.958, state: 'YELLOW' },
      ],
    },
    gate3: { name: '选股门', state: 'GREEN', reason: '当日选股命中 4 只', pool_size: 4, data_asof: '2026-12-11 14:25:00', data_stale: false },
  };
  return { ledger, dash, gates };
}

test('import 期零 DOM 副作用且纯函数导出完整', () => {
  assert.equal(ensureDashboardCss(), false);
  assert.equal(DASHBOARD_STYLE_ID, 'dashboard-card-css');
  assert.ok(DASHBOARD_CSS.includes('tabular-nums'));
  assert.equal(M_GATE.GREEN, '绿·开');
  assert.equal(M_WD.OK, '正常');
  assert.equal(POS_HEADS.length, 7);
  assert.equal(dashboardMod.cards[0].id, 'dashboard.main');
  assert.equal(dashboardMod.cards[0].refreshEvery, 3000);
});

test('CSS 零裸色红线校验（无 #hex / rgb / rgba）', () => {
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(DASHBOARD_CSS), false);
  assert.equal(/rgba?\s*\(/i.test(DASHBOARD_CSS), false);
});

test('三闸门 Hero 条、仓位上限进度尺与脉动呼吸点渲染契约', () => {
  const { ledger, dash, gates } = sampleData();
  const m = computePositionMetrics(ledger, dash, gates);
  assert.equal(m.actualPosPct, 45);
  assert.equal(m.frozenPosPct, 3);
  assert.equal(m.availPosPct, 52);
  assert.equal(m.capPct, 60);
  assert.equal(m.capSource, '环境系数');
  assert.equal(m.zone, 'safe');
  assert.equal(m.headroomPct, 15);

  // position_cap.final_pct 优先于 env_coefficient 且超限触发 over
  const overDash = { ...dash, position_cap: { final_pct: 40 } };
  const mOver = computePositionMetrics(ledger, overDash, gates);
  assert.equal(mOver.capPct, 40);
  assert.equal(mOver.zone, 'over');

  const html = heroHtml({ gates, dash, ledger, statusText: '模拟盘账本 · 3s 刷新', isErr: false });
  assert.ok(html.includes('db-pulse'));
  assert.ok(html.includes('gate-lamp card g-GREEN'));
  assert.ok(html.includes('gate-lamp card g-YELLOW'));
  assert.ok(html.includes('市场状态 · 情绪门'));
  assert.ok(html.includes('仓位上限 · 持仓门'));
  assert.ok(html.includes('风控闸门 · 选股门'));
  assert.ok(html.includes('db-cap-ruler'));
  assert.ok(html.includes('db-ruler-segs'));
  assert.ok(html.includes('width:45.0%'));
  assert.ok(html.includes('db-ruler-frozen'));
  assert.ok(html.includes('width:3.0%'));
  assert.ok(html.includes('db-ruler-avail'));
  assert.ok(html.includes('width:52.0%'));
  assert.ok(html.includes('已有 <b>45.0%</b>'));
  assert.ok(html.includes('冻结 <b>3.0%</b>'));
  assert.ok(html.includes('可用 <b>52.0%</b>'));
  assert.ok(html.includes('left:60.0%'));

  // 缺省数据时不编造
  const emptyGates = gatesHtml(null, null, null);
  assert.ok(emptyGates.includes('g-UNKNOWN'));
  assert.equal(computePositionMetrics(null, null, null).actualPosPct, null);
  assert.ok(capRulerHtml(computePositionMetrics(null, null, null)).includes('等待账本'));
});

test('6 张账户核心 KPI Bento 卡片与盈亏语义微光', () => {
  const { ledger, dash, gates } = sampleData();
  const html = kpisHtml(ledger, dash, gates);
  for (const title of ['总资产', '当日盈亏', '累计收益', '可用资金', '持仓市值', '仓位占比']) {
    assert.ok(html.includes(title), '缺少 KPI：' + title);
  }
  assert.ok(html.includes('kpi dash-card is-down'), '当日亏损应带 is-down 语义微光');
  assert.ok(html.includes('kpi dash-card is-up'), '累计浮盈应带 is-up 语义微光');
  assert.ok(html.includes('45.00%'));
  assert.ok(html.includes('lg-warn'), '临期条件单提示条应保留');

  assert.ok(kpisHtml({ ok: false, mode: 'live', error: '关闭' }).includes('账本不可用'));
  assert.ok(kpisHtml({ __error: 'timeout' }).includes('账本加载失败'));
});

test('持仓表精简列、行内盈亏微条、防线胶囊、股池归一化与分页', () => {
  const { ledger, gates } = sampleData();
  const pool = buildPositionPool({
    positions: [
      ...ledger.positions,
      { code: '600519.SH', name: '贵州茅台重复' },
      { code: '880008.TI', name: '全A指数' },
      { code: '920992', name: '中科美菱' },
    ],
  });
  assert.deepEqual(pool, [
    { code: '600519.SH', name: '贵州茅台' },
    { code: '300750.SZ', name: '宁德时代' },
    { code: '920992.BJ', name: '中科美菱' },
  ]);
  assert.equal(normalizeStockCode('000001'), '000001.SZ');

  const defMap = buildDefenseMap(gates, ledger);
  assert.equal(defMap['600519.SH'].kind, 'gate');
  assert.equal(defMap['600519.SH'].state, 'YELLOW');
  assert.ok(defenseCapsuleHtml(ledger.positions[0], defMap['600519.SH']).includes('逼近'));
  assert.ok(defenseCapsuleHtml(ledger.positions[1], defMap['300750.SZ']).includes('未设防线'));

  const pHtml = posHtml(ledger, gates, 0);
  assert.ok(pHtml.includes('data-open-kline="600519"'));
  assert.ok(pHtml.includes('db-mbar-fill up'));
  assert.ok(pHtml.includes('成本</span>'));
  assert.ok(pnlBarHtml(-5, 20).includes('db-mbar-fill down'));

  const headHtml = workbenchHeadHtml(ledger, { activeTab: 'positions', histSub: 'all' });
  assert.ok(headHtml.includes('data-act="open-pool-compare"'));
  assert.ok(headHtml.includes('持仓股池并列 (2)'));

  const activeHtml = workbenchBodyHtml(ledger, gates, { activeTab: 'active', pages: { active: 0 } });
  assert.ok(activeHtml.includes('data-cancel="O1"'));
  assert.ok(activeHtml.includes('data-ccancel="C1"'));

  const histHtml = historyHtml(ledger, 'all', 0);
  assert.ok(histHtml.includes('今日成交'));
  assert.ok(histHtml.includes('平安银行'));

  const big = Array.from({ length: PAGE_SIZE + 5 }, (_, i) => ({
    code: String(600000 + i), name: '票' + i, qty: 100, available_qty: 100,
    cost_price: 10, price: 11, pnl: 100, pnl_pct: 10, market_value: 1100, weight_pct: 5,
  }));
  const pg1 = paginateRows(big, 1, PAGE_SIZE);
  assert.equal(pg1.totalPages, 2);
  assert.equal(pg1.slice.length, 5);
  assert.ok(posHtml({ ok: true, positions: big }, gates, 1).includes('第 2/2 页'));
});

test('JSDOM mount / refresh 防闪 / 分页切换 / 撤单 / 持仓池透传 K 线全生命周期', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.CustomEvent = dom.window.CustomEvent;

  try {
    const fx = sampleData();
    const calls = { get: [], post: [] };
    let resolvePending = null;
    const api = {
      get(path) {
        calls.get.push(path);
        if (resolvePending && path === '/api/ledger?mode=paper') {
          return new Promise((r) => { resolvePending = () => r(fx.ledger); });
        }
        if (path === '/api/ledger?mode=paper') return Promise.resolve(fx.ledger);
        if (path === '/api/p/dashboard/dashboard') return Promise.resolve(fx.dash);
        if (path === '/api/p/dashboard/gates') return Promise.resolve(fx.gates);
        return Promise.reject(new Error('unexpected ' + path));
      },
      post(path, body) {
        calls.post.push([path, body]);
        return Promise.resolve({ ok: true });
      },
    };

    const card = dashboardMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, { api });

    // CSS 仅在 mount 时注入一次
    assert.ok(document.getElementById(DASHBOARD_STYLE_ID));
    assert.equal(calls.get.length, 3);

    // 持仓股池已挂到每个 [data-open-kline] 节点上（供 shell_overlays.js::klineListOf 读取）
    const klineNodes = host.querySelectorAll('[data-open-kline]');
    assert.equal(klineNodes.length, 2);
    assert.deepEqual(klineNodes[0]._klineList, [
      { code: '600519.SH', name: '贵州茅台' },
      { code: '300750.SZ', name: '宁德时代' },
    ]);

    // 点击「持仓股池并列」按钮触发 panel:open-kline 并透传完整持仓池
    let openDetail = null;
    document.addEventListener('panel:open-kline', (e) => { openDetail = e.detail; }, { once: true });
    host.querySelector('[data-act="open-pool-compare"]').click();
    assert.deepEqual(openDetail, {
      code: '600519.SH',
      name: '贵州茅台',
      list: [
        { code: '600519.SH', name: '贵州茅台' },
        { code: '300750.SZ', name: '宁德时代' },
      ],
    });

    // 同内容 refresh 不重建 DOM（防闪）
    const sentinel = host.querySelector('.db-tbl');
    await card.refresh();
    assert.equal(host.querySelector('.db-tbl'), sentinel, '数据未变时不得重建表格 DOM');

    // 切到「活跃委托」Tab，并验证撤单 POST 与刷新后 Tab 不跳回
    host.querySelector('[data-tab="active"]').click();
    assert.ok(host.querySelector('[data-cancel="O1"]'));
    await card.refresh();
    assert.ok(host.querySelector('[data-cancel="O1"]'), '3s refresh 后应保留当前活跃委托 Tab');

    host.querySelector('[data-cancel="O1"]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.deepEqual(calls.post[0], ['/api/order/cancel', { order_id: 'O1' }]);

    host.querySelector('[data-ccancel="C1"]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.deepEqual(calls.post[1], ['/api/condition/cancel', { cond_id: 'C1' }]);

    // 切到「历史成交」并切子筛选
    host.querySelector('[data-tab="history"]').click();
    assert.ok(host.textContent.includes('平安银行'));
    host.querySelector('[data-hist-sub="trades"]').click();
    assert.equal(host.textContent.includes('平安银行'), false);
    assert.ok(host.textContent.includes('宁德时代'));

    // 进行中的 refresh 不叠请求
    resolvePending = true;
    const p1 = card.refresh();
    const beforeInflight = calls.get.length;
    await card.refresh();
    assert.equal(calls.get.length, beforeInflight, '上一轮未完成时不得叠发请求');
    if (typeof resolvePending === 'function') resolvePending();
    await p1;

    await card.unmount();
    assert.equal(card._db, null);
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.CustomEvent;
  }
});
