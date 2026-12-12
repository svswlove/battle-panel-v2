// alert 插件前端 · 模块化拆分、价格防线标尺、滑出抽屉与纯预警契约离线单测（Node node:test + JSDOM）
// 跑法：node --test app/plugins/alert/tests/js/alert_frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PLUGIN_DIR = dirname(dirname(HERE));

// 1. 纯 Node 环境下直接 import 全部前端模块，验证 import 期零 DOM 依赖、零副作用
assert.equal(typeof globalThis.document, 'undefined', 'import 前不应存在全局 document');

import { ALERT_CSS, ALERT_STYLE_ID, ensureCss } from '../../frontend/css.js';
import {
  classifyPlanRole,
  computePriceRulerModel,
  distToLevelOffsetPct,
  isPlanMonitoring,
  isPlanMuted,
  isPlanTriggered,
} from '../../frontend/ruler.js';
import {
  buildAlertStockPool,
  computeAlertCounts,
  filterAndSortGroups,
} from '../../frontend/cards.js';
import {
  buildWritePayload,
  defaultFormState,
  formStateFromPlan,
  submitAlertForm,
} from '../../frontend/form.js';
import {
  addDaysYmd,
  buildExpiryBadgeText,
  buildExpirySummary,
  buildExpiryTooltip,
  computeExpiryModel,
  diffDaysYmd,
} from '../../frontend/expiry.js';
import alertMod from '../../frontend.js';

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* 向上寻找 node_modules */ }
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

function sampleAlertData() {
  const pTrig = {
    dp_id: 'AL-PRICE_BELOW-600271.SH-7.2',
    theme: '航天信息 跌破 7.2 提醒',
    name: '航天信息',
    kind: 'PRICE_BELOW',
    kind_cn: '跌破价',
    code: '600271.SH',
    metric: 'stock_price',
    op: '<',
    value: 7.2,
    line: null,
    dynamic: false,
    window: '09:35-14:55',
    confirm_points: 1,
    exit: 'L2',
    origin: 'manual',
    origin_cn: '手动',
    notify: true,
    enabled: true,
    state: 'PUSHED',
    state_cn: '已交付',
    delivery: { status: 'confirmed', status_cn: '已确认' },
    last_hit: { ts: '2026-12-11 10:12:00' },
    quote_covered: true,
    badge: '价位 -1.8%',
    dist_pct: -1.8,
    prox: null,
    hot: false,
    level_tag: '价位',
    broken: false,
    lit: false,
    note: '跌破前低观察',
    condition_text: '股价低于 7.2 元',
    trigger_desc: '跌破 7.200 元',
    created_at: '2026-12-01 09:35:00',
    updated_at: '2026-12-01 09:35:00',
    ttl_days: 30,
    expires_at: '2026-12-31',
    days_elapsed: 10,
    days_remaining: 20,
    expired_ttl: false,
  };
  const pStop = {
    dp_id: 'AL-PRICE_BELOW-300750.SZ-200',
    theme: '宁德时代 跌破 200 提醒',
    name: '宁德时代',
    kind: 'PRICE_BELOW',
    kind_cn: '跌破价',
    code: '300750.SZ',
    metric: 'stock_price',
    op: '<',
    value: 200,
    line: null,
    dynamic: false,
    window: '09:35-14:55',
    confirm_points: 1,
    exit: 'L2',
    origin: 'manual',
    origin_cn: '手动',
    notify: true,
    enabled: true,
    state: 'MONITORING',
    state_cn: '监控中',
    delivery: { status: 'queued', status_cn: '已入队' },
    quote_covered: true,
    badge: '价位 +3.5%',
    dist_pct: 3.5,
    prox: 0.38,
    hot: false,
    level_tag: '价位',
    broken: false,
    lit: true,
    note: '',
    condition_text: '股价低于 200 元',
    trigger_desc: '跌破 200.000 元',
    created_at: '2026-12-09 10:00:00',
    updated_at: '2026-12-09 10:00:00',
    ttl_days: null,
    expires_at: null,
    days_elapsed: 2,
    days_remaining: null,
    expired_ttl: false,
  };
  const pTarget = {
    dp_id: 'AL-PRICE_ABOVE-300750.SZ-225',
    theme: '宁德时代 突破 225 提醒',
    name: '宁德时代',
    kind: 'PRICE_ABOVE',
    kind_cn: '突破价',
    code: '300750.SZ',
    metric: 'stock_price',
    op: '>',
    value: 225,
    line: null,
    dynamic: false,
    window: '09:35-14:55',
    confirm_points: 1,
    exit: 'L2',
    origin: 'manual',
    origin_cn: '手动',
    notify: true,
    enabled: true,
    state: 'PENDING',
    state_cn: '待激活',
    quote_covered: true,
    badge: '价位 -8.0%',
    dist_pct: -8.0,
    prox: null,
    hot: false,
    level_tag: '价位',
    broken: false,
    lit: true,
    note: '',
    condition_text: '当日最低价不高于白线 且 股价不低于白线',
    trigger_desc: '回踩白线不破',
  };
  const pMuted = {
    dp_id: 'AL-CHANGE_PCT-600519.SH-down3',
    theme: '贵州茅台 跌幅达 3% 提醒',
    name: '贵州茅台',
    kind: 'CHANGE_PCT',
    kind_cn: '涨跌幅',
    code: '600519.SH',
    metric: 'change_pct',
    op: '<=',
    value: 3,
    line: null,
    dynamic: false,
    window: '09:35-14:55',
    confirm_points: 1,
    exit: 'L2',
    origin: 'auto',
    origin_cn: '自选池',
    notify: false,
    enabled: false,
    state: 'CLOSED',
    state_cn: '手工关闭',
    quote_covered: true,
    badge: '跌幅 -1.2%',
    dist_pct: -1.2,
    prox: null,
    hot: false,
    level_tag: '跌幅',
    broken: false,
    lit: false,
    note: '',
    condition_text: '涨跌幅不高于 3%',
  };

  // 注意顺序故意把监控卡放前面，验证前端会将已触发卡片自动置顶
  const groups = [
    {
      key: '300750.SZ',
      code: '300750.SZ',
      name: '宁德时代',
      exit: 'L2',
      plans: [pStop, pTarget],
      total: 2,
      lit: 2,
      push: 2,
      enabled: 2,
      frozen: false,
      nearest: 3.5,
    },
    {
      key: '600519.SH',
      code: '600519.SH',
      name: '贵州茅台',
      exit: 'L2',
      plans: [pMuted],
      total: 1,
      lit: 0,
      push: 0,
      enabled: 0,
      frozen: true,
      nearest: 1.2,
    },
    {
      key: '600271.SH',
      code: '600271.SH',
      name: '航天信息',
      exit: 'L2',
      plans: [pTrig],
      total: 1,
      lit: 0,
      push: 1,
      enabled: 1,
      frozen: false,
      nearest: 1.8,
    },
  ];

  const list = {
    ok: true,
    trade_date: '20261211',
    channels: { page: true, sound: false, qq: true },
    stats: {
      total: 4,
      enabled: 3,
      monitoring: 1,
      hit_today: 1,
      closed: 1,
      by_origin: { manual: 3, review: 0, auto: 1 },
    },
    plans: [pStop, pTarget, pMuted, pTrig],
    groups,
    flow: [
      { ts: '2026-12-11 10:12:00', dp_id: pTrig.dp_id, theme: pTrig.theme, from: 'MONITORING', to: 'PUSHED', reason: '触发条件', trigger_values: [{ metric: 'stock_price', value: 7.07 }] },
    ],
    enums: {
      states: [
        { code: 'PENDING', name: '待激活' },
        { code: 'MONITORING', name: '监控中' },
        { code: 'PUSHED', name: '已交付' },
        { code: 'CLOSED', name: '手工关闭', terminal: true },
      ],
      types: [
        { code: 'PRICE_BELOW', name: '跌破价' },
        { code: 'PRICE_ABOVE', name: '突破价' },
        { code: 'CHANGE_PCT', name: '涨跌幅' },
        { code: 'LINE_BELOW', name: '跌破黄白线' },
        { code: 'MA_BELOW', name: '跌破均线' },
      ],
    },
    todo: { alerts: [], todos: [] },
    notify: { configured: true, last_ok_ts: '2026-12-11 10:12:01', consecutive_fails: 0 },
    paths: { store: 'tmp/alert_plan_persistent.json' },
  };

  const dp = {
    ok: true,
    date: '2026-12-11',
    is_today: true,
    evaluator: { state: 'RUNNING', stale: false, last_heartbeat: '2026-12-11 14:30:00', heartbeat_age_s: 12 },
    switch: { enabled: true, ok: true, updated_at: '2026-12-11 09:00:00', by: 'panel' },
    plan: {
      present: true,
      count: 1,
      items: [{
        dp_id: 'W2-INDEX-3600',
        theme: '大盘关键位失守',
        severity: 'action',
        window: '09:35-14:55',
        confirm_points: 2,
        condition_text: '指数价(000001.SH) < 3600',
        condition: { logic: 'AND', terms: [{ metric: 'index_price', code: '000001.SH', op: '<', value: 3600 }] },
        hits: 0,
        runbook: { why: '观察关键位', questions: ['放量下破？'], data_to_check: ['指数分时'], options: ['继续观察'] },
      }],
    },
    hits: { count: 0, timeline: [], unplanned: [] },
    caliber: { sources: { plan: 'wake_plan', events: 'wake_events', status: 'status', switch: 'wake_switch' } },
  };

  return { list, dp };
}

test('import 期零 DOM 副作用且入口结构与单文件 <= 600 行合规', () => {
  assert.equal(ensureCss(), false);
  assert.equal(ALERT_STYLE_ID, 'alert-page-css');
  assert.equal(alertMod.cards[0].id, 'alert.main');
  assert.equal(alertMod.cards[0].refreshEvery, 15000);

  const feFiles = [
    join(PLUGIN_DIR, 'frontend.js'),
    ...readdirSync(join(PLUGIN_DIR, 'frontend')).filter((f) => f.endsWith('.js')).map((f) => join(PLUGIN_DIR, 'frontend', f)),
  ];
  for (const fp of feFiles) {
    const src = readFileSync(fp, 'utf-8');
    const lines = src.split(/\r?\n/).length;
    assert.ok(lines <= 600, `${fp} 行数 ${lines} 超出 600 行上限`);
    assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(src), false, `${fp} 存在裸 #hex 色值`);
    assert.equal(/rgba?\s*\(/i.test(src), false, `${fp} 存在裸 rgb/rgba 色值`);
  }
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(ALERT_CSS), false);
  assert.equal(/rgba?\s*\(/i.test(ALERT_CSS), false);
});

test('纯预警零下单/零持仓/零账户/零仓位红线校验', () => {
  const feFiles = [
    join(PLUGIN_DIR, 'frontend.js'),
    ...readdirSync(join(PLUGIN_DIR, 'frontend')).filter((f) => f.endsWith('.js')).map((f) => join(PLUGIN_DIR, 'frontend', f)),
  ];
  const merged = feFiles.map((f) => readFileSync(f, 'utf-8')).join('\n');
  for (const forbidden of ['下单', '委托单', '持仓市值', '可用资金', '仓位占比', 'PaperOrder', '/api/order', '/api/ledger']) {
    assert.equal(merged.includes(forbidden), false, `预警前端不得包含交易/持仓/账户词: ${forbidden}`);
  }
});

test('Price Ruler 价格防线标尺数学与空态口径', () => {
  const { list } = sampleAlertData();
  const dualGroup = list.groups[0]; // 宁德时代：止损 +3.5% 与目标 -8.0%
  const dualModel = computePriceRulerModel(dualGroup);
  assert.equal(dualModel.mode, 'price');
  assert.equal(dualModel.markers.length, 2);
  assert.ok(dualModel.markers[0].offsetPct < 0, '下方防线应在现价左侧');
  assert.ok(dualModel.markers[1].offsetPct > 0, '上方目标线应在现价右侧');
  assert.equal(dualModel.markers[0].role, 'stop');
  assert.equal(dualModel.markers[1].role, 'target');
  assert.ok(dualModel.stopZoneEndPct !== null && dualModel.targetZoneEndPct !== null);

  const trigGroup = list.groups[2]; // 航天信息：已触发
  const trigModel = computePriceRulerModel(trigGroup);
  assert.equal(trigModel.hasTriggered, true);
  assert.equal(trigModel.markers[0].urgency, 'is-triggered');

  const pctGroup = list.groups[1]; // 贵州茅台：CHANGE_PCT
  const pctModel = computePriceRulerModel(pctGroup);
  assert.equal(pctModel.mode, 'pct');
  assert.ok(pctModel.centerLabel.includes('-1.2%'));

  const emptyModel = computePriceRulerModel({
    frozen: false,
    plans: [{ dp_id: 'X', kind: 'PRICE_BELOW', dist_pct: null, quote_covered: false }],
  });
  assert.equal(emptyModel.mode, 'empty');
  assert.ok(emptyModel.emptyReason.includes('暂无行情覆盖'));

  // 极端 -99% 保护
  assert.ok(Math.abs(distToLevelOffsetPct(-99.5)) <= 45);
  assert.equal(classifyPlanRole({ kind: 'PULLBACK_MA', level_tag: '白线' }).role, 'pullback');
});

test('状态计数、已触发置顶、筛选搜索与 K 线股池构建', () => {
  const { list, dp } = sampleAlertData();
  const counts = computeAlertCounts(list, dp);
  assert.equal(counts.triggered, 1);
  assert.equal(counts.monitoring, 2);
  assert.equal(counts.muted, 1);
  assert.equal(counts.decisionCount, 1);
  assert.equal(isPlanTriggered(list.plans[3]), true);
  assert.equal(isPlanMonitoring(list.plans[0]), true);
  assert.equal(isPlanMuted(list.plans[2]), true);

  const sortedAll = filterAndSortGroups(list.groups, { filter: 'all', query: '' });
  assert.equal(sortedAll[0].code, '600271.SH', '已触发卡片必须置顶');

  const onlyMuted = filterAndSortGroups(list.groups, { filter: 'muted', query: '' });
  assert.deepEqual(onlyMuted.map((g) => g.code), ['600519.SH']);

  const searched = filterAndSortGroups(list.groups, { filter: 'all', query: '前低观察' });
  assert.deepEqual(searched.map((g) => g.code), ['600271.SH']);

  const pool = buildAlertStockPool([
    ...list.groups,
    { code: '', exit: 'L1', plans: [] },
    { code: '880008.TI', exit: 'L2', plans: [] },
  ]);
  assert.deepEqual(pool, [
    { code: '300750.SZ', name: '宁德时代' },
    { code: '600519.SH', name: '贵州茅台' },
    { code: '600271.SH', name: '航天信息' },
  ]);
});

test('表单状态回填与安全编辑提交（含新增、改阈值、改窗口替换及回滚保护）', async () => {
  const { list } = sampleAlertData();
  const f1 = formStateFromPlan(list.plans[3]);
  assert.equal(f1.type, 'PRICE_BELOW');
  assert.equal(f1.value, '7.2');
  assert.equal(f1.note, '跌破前低观察');

  const fDyn = formStateFromPlan({
    kind: 'MA_BELOW', code: '600271.SH', name: '航天信息', line: 'ma10', value: 0,
  });
  assert.equal(fDyn.ma, 'ma10');
  assert.equal(fDyn.value, '');
  assert.equal(buildWritePayload(fDyn).dynamic, true);

  // 1) 编辑改阈值：新 add 成功后再 remove 旧 dp_id
  const calls1 = [];
  const res1 = await submitAlertForm({
    st: {
      editingDpId: 'OLD-1',
      editingPlan: list.plans[3],
      form: { ...f1, value: '7.1' },
    },
    post: async (body) => {
      calls1.push(body);
      if (body.action === 'add') return { ok: true, added: true, duplicate: false, dp_id: 'NEW-1' };
      return { ok: true };
    },
  });
  assert.ok(res1.msg.includes('NEW-1'));
  assert.equal(calls1[0].action, 'add');
  assert.equal(calls1[1].action, 'remove');
  assert.equal(calls1[1].dp_id, 'OLD-1');

  // 2) 编辑校验失败时不得删除原预警
  const calls2 = [];
  await assert.rejects(() => submitAlertForm({
    st: { editingDpId: 'OLD-1', editingPlan: list.plans[3], form: { ...defaultFormState(), value: '-1' } },
    post: async (body) => {
      calls2.push(body);
      return { ok: false, error: 'value 必须 > 0' };
    },
  }), /value 必须 > 0/);
  assert.equal(calls2.length, 1);

  // 3) 仅改备注/时间窗（同 dp_id 重复）→ remove 后重 add
  const calls3 = [];
  const res3 = await submitAlertForm({
    st: { editingDpId: 'OLD-1', editingPlan: list.plans[3], form: { ...f1, note: '新备注' } },
    post: async (body) => {
      calls3.push(body);
      if (body.action === 'add' && calls3.length === 1) return { ok: true, duplicate: true, dp_id: 'OLD-1' };
      return { ok: true, dp_id: 'OLD-1' };
    },
  });
  assert.ok(res3.msg.includes('OLD-1'));
  assert.deepEqual(calls3.map((c) => c.action), ['add', 'remove', 'add']);
});

test('Expiry 模型计算：正常 / 临期(<=3天) / 已过期 / 长期有效', () => {
  assert.equal(addDaysYmd('2026-12-01', 30), '2026-12-31');
  assert.equal(diffDaysYmd('2026-12-31', '2026-12-11'), 20);

  const mOk = computeExpiryModel({
    created_at: '2026-12-01 09:30:00',
    ttl_days: 30,
    expires_at: '2026-12-31',
    days_elapsed: 10,
    days_remaining: 20,
    expired_ttl: false,
  }, '2026-12-11');
  assert.equal(mOk.tone, 'ok');
  assert.equal(mOk.isPermanent, false);
  assert.equal(mOk.spanMax, 180);
  assert.equal(mOk.thumbVal, 30);
  assert.ok(mOk.remainPct > 0);
  assert.equal(buildExpiryBadgeText(mOk), '剩 20 天');
  assert.ok(buildExpiryTooltip(mOk).includes('向右拖动调整剩余有效期'));
  assert.ok(mOk.progressPct > 30 && mOk.progressPct < 35);
  const sumOk = buildExpirySummary(mOk);
  assert.ok(sumOk.includes('创建于 2026-12-01（10 天前）'));
  assert.ok(sumOk.includes('已过 10 天'));
  assert.ok(sumOk.includes('剩余 20 天（到期 2026-12-31）'));

  const mWarn = computeExpiryModel({
    created_at: '2026-12-01',
    ttl_days: 13,
    expires_at: '2026-12-14',
    days_elapsed: 10,
    days_remaining: 3,
    expired_ttl: false,
  }, '2026-12-11');
  assert.equal(mWarn.tone, 'warn');
  assert.equal(buildExpiryBadgeText(mWarn), '剩 3 天');

  const mDanger = computeExpiryModel({
    created_at: '2026-12-01',
    ttl_days: 7,
    expires_at: '2026-12-08',
    days_elapsed: 10,
    days_remaining: -3,
    expired_ttl: true,
  }, '2026-12-11');
  assert.equal(mDanger.tone, 'danger');
  assert.equal(mDanger.progressPct, 100);
  assert.equal(mDanger.thumbVal, 10, '已到期滑块应停在当前时间 daysElapsed');
  assert.equal(mDanger.remainPct, 0);
  assert.ok(buildExpirySummary(mDanger).includes('已过期 3 天'));

  const mPerm = computeExpiryModel({
    created_at: '2026-12-01',
    ttl_days: null,
    expires_at: null,
    days_elapsed: 10,
    days_remaining: null,
    expired_ttl: false,
  }, '2026-12-11');
  assert.equal(mPerm.tone, 'perm');
  assert.equal(mPerm.isPermanent, true);
  assert.equal(mPerm.thumbVal, 10, '长期有效滑块应停在当前时间 daysElapsed');
  assert.equal(buildExpiryBadgeText(mPerm), '长期');
  assert.ok(buildExpirySummary(mPerm).includes('长期有效'));
});

test('JSDOM 全链路交互：吸顶指挥条、标尺卡片、滑出抽屉/Esc、编辑/静默/删除、决策点折叠', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.KeyboardEvent = dom.window.KeyboardEvent;
  dom.window.confirm = () => true;

  try {
    const fx = sampleAlertData();
    const posts = [];
    const api = {
      get: async (path) => {
        if (path === '/alert/list') return structuredClone(fx.list);
        if (path === '/alert/decision_points') return structuredClone(fx.dp);
        throw new Error('unexpected GET ' + path);
      },
      post: async (path, body) => {
        posts.push([path, body]);
        return { ok: true, dp_id: 'AL-PRICE_BELOW-600000.SH-10', added: true, duplicate: false };
      },
    };

    const host = document.getElementById('host');
    const card = alertMod.cards[0];
    const handle = await card.mount(host, { api });

    // CSS 注入 + 吸顶指挥条 + 4 个计数胶囊
    assert.ok(document.getElementById(ALERT_STYLE_ID));
    const kpiText = host.querySelector('.al-kpis').textContent;
    assert.ok(kpiText.includes('已触发') && kpiText.includes('监控中') && kpiText.includes('今日决策点') && kpiText.includes('已静默'));

    // 已触发卡片置顶并带 .card / .pv-card / .is-triggered
    const cardNodes = [...host.querySelectorAll('.al-grid > .wc')];
    assert.equal(cardNodes.length, 3);
    assert.equal(cardNodes[0].dataset.key, '600271.SH');
    assert.ok(cardNodes[0].classList.contains('card'));
    assert.ok(cardNodes[0].classList.contains('pv-card'));
    assert.ok(cardNodes[0].classList.contains('is-triggered'));
    assert.ok(cardNodes[0].querySelector('.al-ruler'), '每张个股卡片内含横向价格标尺');

    // K 线桥接与股池透传
    const kBtn = cardNodes[0].querySelector('[data-open-kline="600271.SH"]');
    assert.ok(kBtn && Array.isArray(kBtn._klineList) && kBtn._klineList.length === 3);

    // 实时搜索保留输入框 DOM 节点与状态
    const searchEl = host.querySelector('#al-search');
    searchEl.value = '宁德';
    searchEl.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    assert.equal(host.querySelectorAll('.al-grid > .wc').length, 1);
    assert.equal(host.querySelector('#al-search'), searchEl);
    host.querySelector('.al-search-clr').click();
    assert.equal(host.querySelectorAll('.al-grid > .wc').length, 3);

    // 分段筛选器
    host.querySelector('.al-seg-btn[data-filter="muted"]').click();
    assert.equal(host.querySelectorAll('.al-grid > .wc').length, 1);
    host.querySelector('.al-seg-btn[data-filter="all"]').click();
    assert.equal(host.querySelectorAll('.al-grid > .wc').length, 3);

    // 滑出式玻璃表单抽屉：打开 -> Esc 关闭
    host.querySelector('[data-act="form-open"]').click();
    const drawer = host.querySelector('.al-drawer');
    assert.ok(drawer.classList.contains('is-open'));
    document.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    assert.equal(drawer.classList.contains('is-open'), false);

    // 编辑规则 -> 抽屉打开为编辑态
    host.querySelector('[data-act="edit"]').click();
    assert.ok(drawer.classList.contains('is-open'));
    assert.ok(drawer.querySelector('.al-drawer-ttl').textContent.includes('编辑预警'));
    drawer.querySelector('input[name="value"]').value = '7.1';
    drawer.querySelector('input[name="value"]').dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    drawer.querySelector('[data-act="add"]').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'add'));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'remove'));

    // 快捷静默 / 整卡静默 / 声音开关 / 删除
    posts.length = 0;
    host.querySelector('[data-act="toggle"]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'toggle'));

    host.querySelector('[data-act="freeze"]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'toggle_group'));

    host.querySelector('[data-act="remove"]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'remove'));

    host.querySelector('.al-chbtn[data-ch="sound"]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'channels' && b.channels.sound === true));

    // +条件快捷入口预填个股代码/名称 & 切换 LINE_TOUCH_HOLD 展示参考线选择 & 有效期芯片
    host.querySelector('[data-act="card-add"]').click();
    assert.ok(drawer.classList.contains('is-open'));
    assert.equal(drawer.querySelector('input[name="code"]').value, '600271.SH');
    const ttlChips = [...drawer.querySelectorAll('.al-ttl-chip')];
    assert.equal(ttlChips.length, 6, '抽屉应有 6 个有效期快捷芯片');
    const chip30 = ttlChips.find((c) => c.dataset.ttl === '30');
    assert.ok(chip30);
    chip30.click();
    assert.ok(chip30.classList.contains('is-active'));
    const typeSel = drawer.querySelector('select[name="type"]');
    const opt = document.createElement('option');
    opt.value = 'LINE_TOUCH_HOLD';
    opt.textContent = '回踩线不破';
    typeSel.appendChild(opt);
    typeSel.value = 'LINE_TOUCH_HOLD';
    typeSel.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    assert.ok(drawer.querySelector('select[name="line"]'), 'LINE_TOUCH_HOLD 应显示白黄线选择');
    assert.equal(drawer.querySelector('input[name="value"]'), null);
    drawer.querySelector('[data-act="form-close"]').click();
    assert.equal(drawer.classList.contains('is-open'), false);

    // trigger_desc 醒目展示 + 单条件不重复占第二行（放 title）+ 复合条件渲染纯中文 .wc-row-cond
    const trigEl = cardNodes[0].querySelector('.wc-row-trig');
    assert.ok(trigEl && trigEl.textContent.includes('跌破 7.200 元'));
    assert.equal(trigEl.title, '股价低于 7.2 元');
    assert.equal(cardNodes[0].querySelector('.wc-row-cond'), null, '单条件与 trigger_desc 重复时不占第二行');
    const ndCard = cardNodes.find((c) => c.dataset.key === '300750.SZ');
    const compoundCond = ndCard.querySelector('.wc-row-cond');
    assert.ok(compoundCond && compoundCond.textContent.includes(' 且 '));
    assert.equal(/[a-z]+_[a-z]+/i.test(host.querySelector('.al-grid').textContent), false, '卡片文本严禁出现英文下划线字段名');

    // 单条前向时间轴滑块：无旧 .al-exp-info/.al-exp-bar/.al-exp-ctrl，tooltip 含创建明细，严格只能向右拖动
    const expEl = cardNodes[0].querySelector('.al-exp-single');
    assert.ok(expEl, '应渲染单行 .al-exp-single');
    assert.equal(cardNodes[0].querySelector('.al-exp-info'), null);
    assert.equal(cardNodes[0].querySelector('.al-exp-bar'), null);
    assert.equal(cardNodes[0].querySelector('.al-exp-ctrl'), null);
    assert.ok(expEl.title.includes('创建于 2026-12-01（10 天前）') && expEl.title.includes('向右拖动调整剩余有效期'));
    assert.equal(expEl.querySelector('.al-exp-status').textContent, '剩 20 天');
    assert.ok(expEl.querySelector('.al-exp-elapsed') && expEl.querySelector('.al-exp-remain') && expEl.querySelector('.al-exp-now'));

    posts.length = 0;
    const range = expEl.querySelector('.al-exp-range');
    // 尝试向左拖动到 daysElapsed(10) 以下 → 立刻夹紧弹回 10
    range.value = '3';
    range.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    assert.equal(range.value, '10', '向左拖动低于 daysElapsed 必须弹回 daysElapsed');
    assert.equal(expEl.querySelector('.al-exp-status').textContent, '今日到期');

    // 向右拖动到 45 → 实时预览剩 35 天，不发请求；change 提交 ttl_days=45
    range.value = '45';
    range.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    assert.equal(expEl.querySelector('.al-exp-status').textContent, '剩 35 天');
    assert.equal(posts.length, 0, '拖动 input 只实时预览不发请求');
    range.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'update_expiry' && b.ttl_days === 45));

    // 点击轻巧「长期」重置按钮 → 提交 ttl_days=null
    posts.length = 0;
    const permBtn = expEl.querySelector('.al-exp-perm');
    assert.equal(permBtn.hidden, false);
    permBtn.click();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(posts.some(([p, b]) => p === '/alert/write' && b.action === 'update_expiry' && b.ttl_days === null));

    // 长期有效条目：滑块停在 daysElapsed(2) 且重置按钮隐藏
    const permExpEl = ndCard.querySelector('.al-exp-single');
    assert.equal(permExpEl.querySelector('.al-exp-range').value, '2');
    assert.equal(permExpEl.querySelector('.al-exp-status').textContent, '长期');
    assert.equal(permExpEl.querySelector('.al-exp-perm').hidden, true);

    // 可折叠决策记录区 + 今日决策点胶囊联动展开 + 唤醒总开关关闭态横幅
    const foldBtn = host.querySelector('.al-dp .al-fold-btn');
    assert.equal(foldBtn.getAttribute('aria-expanded'), 'true');
    foldBtn.click();
    assert.equal(host.querySelector('.al-dp .al-fold-btn').getAttribute('aria-expanded'), 'false');
    host.querySelector('.al-kpi.is-dp').click();
    assert.equal(host.querySelector('.al-dp .al-fold-btn').getAttribute('aria-expanded'), 'true');

    // 渲染文本中绝不包含下单/持仓/账户/仓位字样
    for (const word of ['下单', '委托单', '持仓', '可用资金', '仓位']) {
      assert.equal(host.textContent.includes(word), false, `页面 UI 不得出现 ${word}`);
    }

    fx.dp.switch.enabled = false;
    await handle.refresh();
    assert.ok(host.textContent.includes('唤醒总开关已关闭'));

    handle.unmount();
    assert.equal(host.querySelector('.al-card').textContent, '');
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.CustomEvent;
    delete globalThis.KeyboardEvent;
  }
});
