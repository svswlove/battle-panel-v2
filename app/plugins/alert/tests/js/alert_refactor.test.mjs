// 预警页重构专项单测（Node node:test + JSDOM）：
// 覆盖：系统卡置顶通栏、个股>2条折叠与轮询保态、自选分组异动过滤与回放隔离、主动横幅分级与去重冷却、排序持久化与左到右时间序、陈旧天数/未知时间兜底。
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  STOCK_FOLD_LIMIT,
  SYS_FOLD_LIMIT,
  computeGroupAgeInfo,
  computePlanAgeInfo,
  distributeIntoColumns,
  filterAndSortGroups,
  partitionAlertGroups,
} from '../../frontend/cards.js';
import { filterTodoByGroups } from '../../frontend/decision.js';
import {
  ALERT_BANNER_ID,
  createBannerDetectorState,
  createCooldownTracker,
  evaluateAlertBannerEvents,
} from '../../frontend/banner.js';
import alertMod from '../../frontend.js';

const HERE = dirname(fileURLToPath(import.meta.url));

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* fallback upward */ }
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

function mkPlan(dpId, code, name, overrides = {}) {
  return {
    dp_id: dpId,
    theme: `${name} 防线 ${dpId}`,
    name,
    kind: 'PRICE_BELOW',
    kind_cn: '跌破价',
    code,
    metric: 'stock_price',
    op: '<',
    value: 10,
    window: '09:35-14:55',
    confirm_points: 1,
    exit: 'L2',
    origin: 'manual',
    origin_cn: '手动',
    notify: true,
    enabled: true,
    state: 'MONITORING',
    state_cn: '监控中',
    quote_covered: true,
    badge: '价位 +3.0%',
    dist_pct: 3.0,
    prox: 0.5,
    hot: false,
    level_tag: '价位',
    broken: false,
    lit: true,
    condition_text: '股价低于 10 元',
    trigger_desc: '跌破 10.000 元',
    created_at: '2026-12-10 09:35:00',
    updated_at: '2026-12-10 09:35:00',
    ttl_days: null,
    expires_at: null,
    days_elapsed: 10,
    days_remaining: null,
    expired_ttl: false,
    ...overrides,
  };
}

function mkGroup(code, name, plans, overrides = {}) {
  return {
    key: code || '__system__',
    is_system: !code,
    code,
    name,
    exit: code ? 'L2' : 'L1',
    plans,
    total: plans.length,
    lit: plans.filter((p) => p.lit).length,
    push: plans.filter((p) => p.notify).length,
    enabled: plans.filter((p) => p.enabled).length,
    frozen: plans.every((p) => !p.enabled),
    nearest: 3.0,
    ...overrides,
  };
}

test('设定距今天数标签与缺失 created_at / updated_at 安全兜底（零编造日期）', () => {
  assert.equal(STOCK_FOLD_LIMIT, 2);
  assert.ok(SYS_FOLD_LIMIT >= 4);

  const staleAge = computePlanAgeInfo({ created_at: '2026-11-05 09:35:00' }, '2026-12-20');
  assert.equal(staleAge.known, true);
  assert.equal(staleAge.days, 45);
  assert.equal(staleAge.label, '已设 45 天');
  assert.equal(staleAge.stale, true);

  const onlyUpdated = computePlanAgeInfo({ created_at: null, updated_at: '2026-12-18 15:00:00' }, '2026-12-20');
  assert.equal(onlyUpdated.known, false);
  assert.equal(onlyUpdated.days, null);
  assert.equal(onlyUpdated.label, '未知时间');
  assert.ok(onlyUpdated.tooltip.includes('2026-12-18'));

  const missingBoth = computeGroupAgeInfo(mkGroup('600000.SH', '浦发银行', [
    mkPlan('P-1', '600000.SH', '浦发银行', { created_at: null, updated_at: null, days_elapsed: null }),
  ]), '2026-12-20');
  assert.equal(missingBoth.known, false);
  assert.equal(missingBoth.label, '未知时间');
  assert.equal(missingBoth.oldestMs, null);
});

test('三种卡片排序（紧急度 / 最早优先 / 最新优先）与宽屏按行左到右列分配', () => {
  const gNormal = mkGroup('600001.SH', '普通监控', [
    mkPlan('N1', '600001.SH', '普通监控', { created_at: '2026-11-05 09:30:00', days_elapsed: 45 }),
  ]);
  const gHot = mkGroup('600002.SH', '逼近防线票', [
    mkPlan('H1', '600002.SH', '逼近防线票', { hot: true, dist_pct: 0.6, created_at: '2026-12-19 10:00:00', days_elapsed: 1 }),
  ]);
  const gTrig = mkGroup('600003.SH', '已触发票', [
    mkPlan('T1', '600003.SH', '已触发票', { state: 'PUSHED', lit: false, created_at: '2026-12-01 10:00:00', days_elapsed: 19 }),
  ]);
  const gUnknown = mkGroup('600004.SH', '无时间旧票', [
    mkPlan('U1', '600004.SH', '无时间旧票', { created_at: null, updated_at: null, days_elapsed: null }),
  ]);

  const input = [gNormal, gUnknown, gHot, gTrig];

  // 1) 默认紧急度：已触发 -> 逼近 -> 其余按原顺序
  const byUrg = filterAndSortGroups(input, { sort: 'urgency', refToday: '2026-12-20' });
  assert.deepEqual(byUrg.map((g) => g.code), ['600003.SH', '600002.SH', '600001.SH', '600004.SH']);

  // 2) 设定时间最早优先：45天前 -> 19天前 -> 1天前 -> 未知时间垫底
  const byAsc = filterAndSortGroups(input, { sort: 'created_asc', refToday: '2026-12-20' });
  assert.deepEqual(byAsc.map((g) => g.code), ['600001.SH', '600003.SH', '600002.SH', '600004.SH']);

  // 3) 设定时间最新优先：1天前 -> 19天前 -> 45天前 -> 未知时间垫底
  const byDesc = filterAndSortGroups(input, { sort: 'created_desc', refToday: '2026-12-20' });
  assert.deepEqual(byDesc.map((g) => g.code), ['600002.SH', '600003.SH', '600001.SH', '600004.SH']);

  // 4) 宽屏 3 列分配：第一行从左到右严格等于排序结果前 3 项，第四项落入第 1 列第 2 行
  const cols = distributeIntoColumns(byAsc, 3);
  assert.equal(cols.length, 3);
  const firstRowLeftToRight = [cols[0][0].code, cols[1][0].code, cols[2][0].code];
  assert.deepEqual(firstRowLeftToRight, ['600001.SH', '600003.SH', '600002.SH']);
  assert.equal(cols[0][1].code, '600004.SH');

  // 5) 系统级大盘卡与个股分区剥离
  const sysGrp = mkGroup('', '大盘 / 全A', [mkPlan('SYS1', '880008.SH', '全A', { exit: 'L1', kind: 'INDEX_PCT_BELOW' })]);
  const parts = partitionAlertGroups([sysGrp, ...byAsc]);
  assert.equal(parts.sysGroups.length, 1);
  assert.equal(parts.sysGroups[0].key, '__system__');
  assert.equal(parts.stockGroups.length, 4);
});

test('自选分组异动过滤纯逻辑：未勾选为空、多组联动命中、回放 sim_sealed 严格隔离', () => {
  const rawTodo = {
    groups: [
      { id: 'stock_default', name: '自选', count: 1 },
      { id: 'g_trend', name: '趋势', count: 2 },
    ],
    watchlist_items: [
      { kind: 'stock', code: '603728.SH', group: 'g_trend', groups: ['g_trend'] },
      { kind: 'stock', code: '002368', group: 'stock_default', groups: ['g_trend'] },
    ],
    alerts: [
      { level: 'danger', message: '鸣志电器 -5.8%', ts_code: '603728' },
      { level: 'danger', message: '全市场噪音票 -6.0%', ts_code: '000999.SZ' },
      { level: 'warn', message: '无代码汇总噪音', ts_code: null },
    ],
    todos: [
      { id: 'T1', text: '太极股份 待确认', ts_code: '002368.SZ', status: 'OPEN' },
      { id: 'T2', text: '已结案不显示', ts_code: '603728.SH', status: 'DONE' },
    ],
  };

  // 未勾选为空（零噪音）
  const resEmpty = filterTodoByGroups(rawTodo, []);
  assert.equal(resEmpty.sealed, false);
  assert.equal(resEmpty.alerts.length, 0);
  assert.equal(resEmpty.todos.length, 0);

  // 勾选 g_trend：命中 603728.SH 与跨组 002368.SZ（group + groups 双字段兼容）
  const resTrend = filterTodoByGroups(rawTodo, ['g_trend']);
  assert.deepEqual(resTrend.alerts.map((x) => x.code), ['603728.SH']);
  assert.deepEqual(resTrend.todos.map((x) => x.code), ['002368.SZ']);

  // 仅勾选 stock_default：002368 通过 group='stock_default' 同样命中
  const resDef = filterTodoByGroups(rawTodo, ['stock_default']);
  assert.equal(resDef.alerts.length, 0);
  assert.deepEqual(resDef.todos.map((x) => x.code), ['002368.SZ']);

  // 回放态 sim_sealed 严格隔离
  const resSealed = filterTodoByGroups({ ...rawTodo, sim_sealed: true }, ['g_trend']);
  assert.equal(resSealed.sealed, true);
  assert.equal(resSealed.alerts.length, 0);
  assert.equal(resSealed.todos.length, 0);
});

test('主动横幅通知：强/轻两级区分 + 按事件 ID 与时间窗口去重冷却 + 通道开关与回放隔离', () => {
  const det = createBannerDetectorState();
  const tracker = createCooldownTracker();
  const t0 = Date.parse('2026-12-20T02:35:00Z');

  const basePlan = mkPlan('DP-1', '603728.SH', '鸣志电器', { state: 'MONITORING', hot: false, lit: true });
  const sysPlan = mkPlan('DP-SYS', '880008.SH', '全A', { exit: 'L1', state: 'PUSHED', lit: false });

  // 首轮挂载建立基线：陈旧状态不乱弹屏
  const bootEvs = evaluateAlertBannerEvents({
    trade_date: '20261220',
    channels: { page: true },
    plans: [basePlan, sysPlan],
    todo: { selected_group_ids: ['g_trend'], alerts: [{ event_id: 'old-1', code: '603728.SH', message: '旧异动' }], todos: [] },
  }, det, tracker, { nowMs: t0 });
  assert.equal(bootEvs.length, 0);

  // 轮询 1：DP-1 进入 <=1% 逼近态 + 所选分组新增异动 -> 产出 2 条 light 轻提醒
  const poll1 = evaluateAlertBannerEvents({
    trade_date: '20261220',
    channels: { page: true },
    plans: [{ ...basePlan, hot: true, dist_pct: 0.7 }, sysPlan],
    todo: {
      selected_group_ids: ['g_trend'],
      alerts: [
        { event_id: 'old-1', code: '603728.SH', message: '旧异动' },
        { event_id: 'new-al-1', code: '002368.SZ', name: '太极股份', matched_groups: ['趋势'], message: '太极股份 跌破黄线', ts: '2026-12-20 10:36:00' },
      ],
      todos: [],
    },
  }, det, tracker, { nowMs: t0 + 15000, lightCooldownMs: 60000, todoCooldownMs: 60000 });
  assert.equal(poll1.length, 2);
  assert.ok(poll1.every((e) => e.tier === 'light'));
  assert.ok(poll1.some((e) => e.kind === 'approaching' && e.dpId === 'DP-1'));
  assert.ok(poll1.some((e) => e.kind === 'todo' && e.eventId === 'new-al-1'));

  // 轮询 2（15s 后状态未变）：同一事件 ID 与冷却窗口内严禁重复弹屏
  const poll2 = evaluateAlertBannerEvents({
    trade_date: '20261220',
    channels: { page: true },
    plans: [{ ...basePlan, hot: true, dist_pct: 0.5 }, sysPlan],
    todo: {
      selected_group_ids: ['g_trend'],
      alerts: [
        { event_id: 'old-1', code: '603728.SH', message: '旧异动' },
        { event_id: 'new-al-1', code: '002368.SZ', name: '太极股份', matched_groups: ['趋势'], message: '太极股份 跌破黄线' },
      ],
      todos: [],
    },
  }, det, tracker, { nowMs: t0 + 30000, lightCooldownMs: 60000, todoCooldownMs: 60000 });
  assert.equal(poll2.length, 0);

  // 轮询 3：即使防线短暂离开再回到 hot，但在 60s 冷却窗口内仍被冷却拦截
  evaluateAlertBannerEvents({
    trade_date: '20261220', channels: { page: true },
    plans: [{ ...basePlan, hot: false, dist_pct: 2.0 }],
    todo: { selected_group_ids: ['g_trend'], alerts: [], todos: [] },
  }, det, tracker, { nowMs: t0 + 35000, lightCooldownMs: 60000 });
  const poll3 = evaluateAlertBannerEvents({
    trade_date: '20261220', channels: { page: true },
    plans: [{ ...basePlan, hot: true, dist_pct: 0.8 }],
    todo: { selected_group_ids: ['g_trend'], alerts: [], todos: [] },
  }, det, tracker, { nowMs: t0 + 45000, lightCooldownMs: 60000 });
  assert.equal(poll3.length, 0, '冷却窗口内重入 hot 不得重复弹屏');

  // 轮询 4：DP-1 正式触发 HIT/PUSHED -> 升级为 strong 强提醒（与 hot 冷却键独立，立即弹出！）
  const poll4 = evaluateAlertBannerEvents({
    trade_date: '20261220',
    channels: { page: true },
    plans: [{ ...basePlan, state: 'PUSHED', lit: false, hot: false, last_hit: { ts: '2026-12-20 10:38:00' } }],
    todo: { selected_group_ids: ['g_trend'], alerts: [], todos: [] },
  }, det, tracker, { nowMs: t0 + 50000, strongCooldownMs: 120000 });
  assert.equal(poll4.length, 1);
  assert.equal(poll4[0].tier, 'strong');
  assert.equal(poll4[0].kind, 'triggered');
  assert.equal(poll4[0].dpId, 'DP-1');

  // 轮询 5：同一触发记录继续轮询不重复弹
  const poll5 = evaluateAlertBannerEvents({
    trade_date: '20261220',
    channels: { page: true },
    plans: [{ ...basePlan, state: 'PUSHED', lit: false, hot: false, last_hit: { ts: '2026-12-20 10:38:00' } }],
    todo: { selected_group_ids: ['g_trend'], alerts: [], todos: [] },
  }, det, tracker, { nowMs: t0 + 200000, strongCooldownMs: 120000 });
  assert.equal(poll5.length, 0);

  // 回放态 sim_sealed 下分组异动绝不弹屏
  const pollReplay = evaluateAlertBannerEvents({
    sim_replay: true,
    trade_date: '20261220',
    channels: { page: true },
    plans: [],
    todo: { sim_sealed: true, selected_group_ids: ['g_trend'], alerts: [{ event_id: 'leak-1', code: '002368.SZ', message: '不应出现' }], todos: [] },
  }, det, tracker, { nowMs: t0 + 250000, replay: true });
  assert.equal(pollReplay.length, 0);
});

test('JSDOM 端到端验证：系统卡置顶通栏、个股>2条折叠且轮询保态、排序切换左到右、分组勾选与横幅点击定位', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  Object.defineProperty(dom.window, 'innerWidth', { value: 1360, configurable: true });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.sessionStorage = dom.window.sessionStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.KeyboardEvent = dom.window.KeyboardEvent;
  dom.window.confirm = () => true;

  try {
    const sysPlans = [
      mkPlan('SYS-1', '000001.SH', '上证指数', { exit: 'L1', kind: 'INDEX_PRICE_BELOW', trigger_desc: '指数跌破 3600 点' }),
      mkPlan('SYS-2', '399006.SZ', '创业板指', { exit: 'L1', kind: 'INDEX_PRICE_BELOW', trigger_desc: '指数跌破 2330 点' }),
      mkPlan('SYS-3', '880008.SH', '全A', { exit: 'L1', kind: 'INDEX_PCT_BELOW', trigger_desc: '指数跌幅跌破 2%' }),
    ];
    const pOld1 = mkPlan('STK-A1', '603728.SH', '鸣志电器', { created_at: '2026-11-05 09:35:00', days_elapsed: 45, trigger_desc: '跌破 46.000 元' });
    const pOld2 = mkPlan('STK-A2', '603728.SH', '鸣志电器', { created_at: '2026-11-06 09:35:00', days_elapsed: 44, trigger_desc: '跌破 44.000 元' });
    const pOld3 = mkPlan('STK-A3', '603728.SH', '鸣志电器', { created_at: '2026-11-07 09:35:00', days_elapsed: 43, trigger_desc: '回踩白线不破' });
    const pMid = mkPlan('STK-B1', '002368.SZ', '太极股份', { created_at: '2026-12-10 10:00:00', days_elapsed: 10 });
    const pNew = mkPlan('STK-C1', '300750.SZ', '宁德时代', { created_at: '2026-12-19 14:00:00', days_elapsed: 1 });
    const pNoDate = mkPlan('STK-D1', '600000.SH', '浦发银行', { created_at: null, updated_at: null, days_elapsed: null });

    const serverState = {
      card_sort: 'urgency',
      card_sort_saved: false,
      todo_group_ids: [],
      plans: [...sysPlans, pOld1, pOld2, pOld3, pMid, pNew, pNoDate],
      groups: [
        mkGroup('', '大盘 / 全A', sysPlans),
        mkGroup('300750.SZ', '宁德时代', [pNew]),
        mkGroup('603728.SH', '鸣志电器', [pOld1, pOld2, pOld3]),
        mkGroup('002368.SZ', '太极股份', [pMid]),
        mkGroup('600000.SH', '浦发银行', [pNoDate]),
      ],
      extraAlerts: [],
    };

    let failSortOnce = false;
    const posts = [];
    let replayFlag = false;
    const api = {
      async get(path) {
        if (path === '/alert/list') {
          if (replayFlag) {
            return structuredClone({
              ok: true, sim_replay: true, trade_date: '20261211',
              channels: { page: true, sound: false, qq: false, auto_pause: true },
              stats: { total: 0, enabled: 0, monitoring: 0, hit_today: 0, closed: 0, by_origin: {} },
              plans: [], groups: [], flow: [], enums: { states: [], types: [] },
              todo: { sim_sealed: true, alerts: [], todos: [], groups: [], selected_group_ids: [] },
            });
          }
          const sel = serverState.todo_group_ids.slice();
          const allAlerts = [
            { event_id: 'al-trend-1', level: 'danger', code: '603728.SH', name: '鸣志电器', matched_group_ids: ['g_trend'], matched_groups: ['趋势'], message: '鸣志电器 -5.85%', ts: '2026-12-20 10:15:00' },
            ...serverState.extraAlerts,
          ];
          return structuredClone({
            ok: true,
            trade_date: '20261220',
            updated_at: '2026-12-20 10:20:00',
            channels: { page: true, sound: false, qq: true },
            card_sort: serverState.card_sort,
            card_sort_saved: serverState.card_sort_saved,
            todo_group_ids: sel,
            stats: { total: serverState.plans.length, enabled: serverState.plans.length, monitoring: serverState.plans.length, hit_today: 0, closed: 0, by_origin: { manual: serverState.plans.length } },
            plans: serverState.plans,
            groups: serverState.groups,
            flow: [],
            enums: { states: [{ code: 'MONITORING', name: '监控中' }, { code: 'PUSHED', name: '已交付' }], types: [{ code: 'PRICE_BELOW', name: '跌破价' }] },
            todo: {
              groups: [{ id: 'g_trend', name: '趋势', count: 2 }, { id: 'g_watch', name: '观察', count: 3 }],
              selected_group_ids: sel,
              alerts: sel.includes('g_trend') ? allAlerts : [],
              todos: [],
            },
            notify: { configured: true },
            paths: { store: 'tmp/store.json' },
          });
        }
        if (path === '/alert/decision_points') {
          return { ok: true, date: '2026-12-20', is_today: true, evaluator: { state: 'RUNNING', stale: false }, switch: { enabled: true, ok: true }, plan: { present: false, reason: 'not_generated', count: 0, items: [] }, hits: { count: 0, timeline: [] } };
        }
        throw new Error('unexpected GET ' + path);
      },
      async post(path, body) {
        posts.push([path, body]);
        if (body.action === 'set_card_sort' && failSortOnce) {
          failSortOnce = false;
          return { ok: false, error: '模拟写锁超时' };
        }
        if (body.action === 'set_todo_groups') serverState.todo_group_ids = body.group_ids.slice();
        if (body.action === 'set_card_sort') { serverState.card_sort = body.sort; serverState.card_sort_saved = true; }
        return { ok: true };
      },
    };

    const host = document.getElementById('host');
    const card = alertMod.cards[0];
    const handle = await card.mount(host, { api });

    // 1) 系统级长卡独立置顶通栏（不在 .al-grid 内），内部 .is-sys-rows 横排
    const sysCard = host.querySelector('.al-sys-slot > .wc.is-sys-banner');
    assert.ok(sysCard, '系统卡必须独立渲染在顶部 .al-sys-slot 通栏');
    assert.ok(sysCard.querySelector('.wc-rows.is-sys-rows'), '系统卡防线使用 .is-sys-rows 多列横排');
    assert.equal(host.querySelector('.al-grid .wc[data-key="__system__"]'), null, '系统卡不得混入下方个股网格');

    // 2) 个股防线 >2 条默认只展示前 2 条 + 展开按钮，轮询 refresh 不丢展开态
    const mzCard = host.querySelector('.al-grid .wc[data-key="603728.SH"]');
    assert.ok(mzCard);
    assert.equal(mzCard.querySelectorAll('.wc-row').length, 2, '超过 2 条防线默认只渲染前 2 条');
    assert.equal(mzCard.querySelector('.wc-age').textContent, '已设 45 天');
    assert.ok(mzCard.querySelector('.wc-age').classList.contains('is-stale'));
    const pfCard = host.querySelector('.al-grid .wc[data-key="600000.SH"]');
    assert.equal(pfCard.querySelector('.wc-age').textContent, '未知时间');

    mzCard.querySelector('.wc-more-btn').click();
    assert.equal(host.querySelector('.al-grid .wc[data-key="603728.SH"]').querySelectorAll('.wc-row').length, 3, '点击展开后显示全部 3 条');
    await handle.refresh();
    assert.equal(host.querySelector('.al-grid .wc[data-key="603728.SH"]').querySelectorAll('.wc-row').length, 3, '15s 轮询刷新后必须保留展开态');

    // 3) 切换「最早优先」排序：持久化落盘，且宽屏 3 列第一行从左到右严格按 45天 -> 10天 -> 1天 排列
    host.querySelector('.al-sort-btn[data-sort="created_asc"]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'set_card_sort' && b.sort === 'created_asc'));
    const lanes = [...host.querySelectorAll('.al-grid > .al-col')];
    assert.equal(lanes.length, 3);
    const row1Keys = lanes.map((col) => col.querySelector('.wc').dataset.key);
    assert.deepEqual(row1Keys, ['603728.SH', '002368.SZ', '300750.SZ'], '第一行左到右必须严格按最早设定顺序排列');
    assert.equal(lanes[0].querySelectorAll('.wc')[1].dataset.key, '600000.SH', '未知时间卡片排在最末并落入第 1 列第 2 行');

    // 4) 今日异动：初始未勾选为空态引导；点击勾选「趋势」分组后展示对应异动且不误弹旧快照横幅
    assert.ok(host.querySelector('[data-todo-empty="unselected"]'), '未勾选分组时展示极简引导空态');
    host.querySelector('.al-tg-chip[data-gid="g_trend"]').click();
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'set_todo_groups' && b.group_ids.includes('g_trend')));
    assert.equal(host.querySelectorAll('.al-todo .al-td').length, 1);
    assert.ok(host.querySelector('.al-todo').textContent.includes('鸣志电器 -5.85%'));
    const bannerBefore = document.getElementById(ALERT_BANNER_ID);
    assert.ok(!bannerBefore || bannerBefore.hidden, '勾选分组加载既有快照不应误弹横幅');

    // 5) 下一轮轮询：太极股份防线触发 + 分组新增一条异动 -> 主动弹出顶部横幅（强提醒优先），点击定位对应卡片并展开高亮
    pMid.state = 'PUSHED';
    pMid.lit = false;
    pMid.last_hit = { ts: '2026-12-20 10:25:00' };
    serverState.extraAlerts.push({
      event_id: 'al-trend-2', level: 'warn', code: '002368.SZ', name: '太极股份',
      matched_group_ids: ['g_trend'], matched_groups: ['趋势'], message: '太极股份 放量异动', ts: '2026-12-20 10:25:02',
    });
    await handle.refresh();
    const bannerLive = document.getElementById(ALERT_BANNER_ID);
    assert.ok(bannerLive && !bannerLive.hidden, '新防线触发应主动弹出顶部横幅');
    assert.ok(bannerLive.querySelector('.al-bn-bar.is-strong'), '防线触发为强提醒样式');
    assert.ok(bannerLive.textContent.includes('太极股份'));

    bannerLive.querySelector('[data-al-bn="locate"]').click();
    const locatedCard = host.querySelector('.al-grid .wc[data-key="002368.SZ"]');
    assert.ok(locatedCard.classList.contains('is-locate-flash'), '目标卡片应获得定位高亮');
    assert.equal(bannerLive.hidden, false, '队列第 1 条处理后自动推进展示第 2 条轻提醒，不丢弃同批事件');
    assert.ok(bannerLive.querySelector('.al-bn-bar.is-light'), '第 2 条应切换为轻提醒样式');
    assert.ok(bannerLive.textContent.includes('太极股份 放量异动'));
    bannerLive.querySelector('[data-al-bn="close"]').click();
    assert.equal(bannerLive.hidden, true, '关闭后收起横幅');

    // 再次轮询不重复弹屏
    await handle.refresh();
    assert.equal(bannerLive.hidden, true, '去重冷却生效，轮询不得重复弹屏');

    // 6) 排序保存失败时回滚至原排序并提示错误
    failSortOnce = true;
    host.querySelector('.al-sort-btn[data-sort="created_desc"]').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(host.querySelector('.al-sort-btn[data-sort="created_asc"]').classList.contains('active'), '保存失败须回滚至原排序');
    assert.ok(host.querySelector('.al-msg.err').textContent.includes('保存排序失败'));

    // 7) 切入回放态不得清空 localStorage 中已保存的实盘自选分组勾选
    assert.deepEqual(JSON.parse(dom.window.localStorage.getItem('v2.alert.todoGroupIds')), ['g_trend']);
    replayFlag = true;
    await handle.refresh();
    assert.deepEqual(JSON.parse(dom.window.localStorage.getItem('v2.alert.todoGroupIds')), ['g_trend'], '回放态不得覆盖本地保存的实盘分组');

    handle.unmount();
    assert.equal(document.getElementById(ALERT_BANNER_ID), null, 'unmount 必须彻底移除顶部横幅节点');
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.localStorage;
    delete globalThis.sessionStorage;
    delete globalThis.CustomEvent;
    delete globalThis.KeyboardEvent;
  }
});
