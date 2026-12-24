// selection 卡 · 离线交互行为单测（Node + JSDOM，全 mock API，零网络 / 零写盘）
//
// 覆盖 v0.3 统一交互语法与退役回归：
//   1. 热门板块退役：服务端遗留 hot:{on:true} 不再过滤标的、UI 无「热门板块」按钮、提交恒发 hot:{on:false}
//   2. 主线与角色多选浮层（S/A/B + 龙/军 + 剔C走坏正交叠加与预设）
//   3. 「更多筛选」单层抽屉：KDJ / 均线无内层复选框直选与「不限」关闭、按策略组独立记忆（B1 vs 砖形图）
//   4. 单针「长短期」单层直选、冲突提示与「不限」关闭
//   5. 流通市值下拉托盘、≥40亿 快捷切换、自定义区间与缺值滤除
//   6. 自选板块托盘（从「更多筛选」进入）、目录实时自动补全、勾选、二次点击删除、同步收藏与 board-off 关闭
//   7. 「更多筛选」单层抽屉编辑与「重置本组」
//   8. 个股 & ETF 关键词搜索（保持焦点不丢失、不写服务端偏好）
//   9. 活跃筛选条件标签 × 单项清除
//  10. Escape 一键关闭展开托盘与盘中现算范围浮层
//  11. 盘中现算分裂按钮：▾ 锚定范围浮层、快捷预设、保存更新徽章、无 window.confirm() 的行内二次确认
//  12. ETF 模式：信号分段控件、成交额预设+自定义、搜索、活跃标签与切回个股复原
//  13. 选股池 ★ 行内二次确认（data-arm）+ 服务端回执重载 + 历史快照只读
//  14. 筛选偏好 300ms 防抖保存 + 回读一致/不一致/失败回执原样渲染
//  15. unmount() 释放全部定时器、浮层与监听，并置空 card._sel
//
// 跑法（自动向上解析 OH-WorkSpace/node_modules/jsdom，无需手设 NODE_PATH）：
//   node app/plugins/selection/tests/test_selection_ui.mjs

import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { createRequire, registerHooks } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PANEL_ROOT = resolve(HERE, '..', '..', '..', '..');
const APP_DIR = resolve(PANEL_ROOT, 'app');
const FRONTEND_URL = pathToFileURL(resolve(HERE, '..', 'frontend.js')).href;

// 注册同步 ESM 解析钩子，使 cells.js 中的 `/web/shared/format.js` 在 Node 离线单测中直接指向本地文件
registerHooks({
  resolve(specifier, context, nextResolve) {
    const clean = specifier.split('?', 1)[0];
    if (clean.startsWith('/web/')) {
      return { url: pathToFileURL(join(APP_DIR, clean.slice(1))).href, shortCircuit: true };
    }
    if (clean.startsWith('/static/')) {
      return { url: pathToFileURL(join(APP_DIR, 'web', clean.slice('/static/'.length))).href, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* 继续查找 */ }
  const extraRoots = [];
  if (process.env.NODE_PATH) {
    for (const p of process.env.NODE_PATH.split(/[;:]/)) if (p.trim()) extraRoots.push(p.trim());
  }
  let cur = HERE;
  while (true) {
    extraRoots.push(join(cur, 'node_modules'));
    const parent = dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  for (const dir of extraRoots) {
    const cand = join(dir, 'jsdom');
    if (existsSync(cand)) return req(cand);
  }
  throw new Error('找不到 jsdom 模块（已检查 NODE_PATH 及父级 node_modules）');
}

const { JSDOM } = loadJsdom();

// ---- 安装 JSDOM 浏览器全局环境 ----
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
  url: 'http://127.0.0.1:8810/v2/',
  pretendToBeVisual: true,
});
const { window } = dom;
globalThis.window = window;
globalThis.document = window.document;
globalThis.HTMLElement = window.HTMLElement;
globalThis.Node = window.Node;
globalThis.localStorage = window.localStorage;
globalThis.Event = window.Event;
globalThis.MouseEvent = window.MouseEvent;
globalThis.KeyboardEvent = window.KeyboardEvent;
globalThis.CustomEvent = window.CustomEvent;
globalThis.requestAnimationFrame = (fn) => setTimeout(() => fn(Date.now()), 0);
globalThis.cancelAnimationFrame = (id) => clearTimeout(id);

let confirmCalls = 0;
window.confirm = () => { confirmCalls += 1; throw new Error('禁止触发 window.confirm()'); };
globalThis.confirm = window.confirm;

const styleCountBeforeMount = document.getElementById('selection-card-css');
const mod = await import(FRONTEND_URL);
const styleAfterImport = document.getElementById('selection-card-css');
const importDomClean = styleCountBeforeMount === null && styleAfterImport === null;
const card = mod.default.cards.find((c) => c.id === 'selection.main');
assert.ok(card, '找不到 selection.main 卡片导出');

// ---- 构造确定性离线 Fixture ----
const makeSpark = (c, w, y) => ({
  close: [c * 0.98, c * 0.99, c],
  white: [w * 0.98, w * 0.99, w],
  yellow: [y * 0.98, y * 0.99, y],
});

function createMockEnv(opts = {}) {
  const selectionData = {
    date: '2026-12-10',
    asof: { signal_date: '2026-12-10', quote: ['2026-12-10 15:00'] },
    meta: Object.assign({ source: 'selectionsnap', generated_at: '2026-12-10 18:05:00', producer: 'mock' }, opts.meta || {}),
    freshness: { state: 'fresh', snapshot_date: '2026-12-10', expected_date: '2026-12-10', produce_by: '18:00' },
    stats: { hits: 9, groups: 3, scored: 9 },
    filters: { mcap_min: null, mcap_max: null },
    amv_regime: { state: '多', asof: '2026-12-10' },
    hot_concepts: { asof: '2026-12-10', stocks: ['600001'] }, // 故意只有 1 只，验证退役后绝不会过滤其它票
    group_sigs: {
      B1: [
        { code: 'B1_W', label: '白', desc: '白线B1' },
        { code: 'B1_Y', label: '黄', desc: '黄线B1' },
      ],
      '砖形图': [{ code: 'ZHU_W', label: '砖白', desc: '砖首转强' }],
      '单针': [{ code: 'A_GOLD', label: '金针', desc: '单针探底' }],
    },
    group_filters: { '单针': [{ type: 'pin_rsv' }] },
    board_map: {
      '600001': { ind: ['银行'], ind3: ['国有银行'], con: ['人工智能'], ind_codes: ['881155.TI'], ind3_codes: [], con_codes: ['885728.TI'] },
      '600002': { ind: ['半导体'], ind3: ['芯片设计'], con: ['人形机器人'], ind_codes: ['881121.TI'], ind3_codes: [], con_codes: ['886069.TI'] },
      '300003': { ind: ['计算机设备'], ind3: [], con: ['算力租赁'], ind_codes: ['881130.TI'], ind3_codes: [], con_codes: ['886055.TI'] },
      '688004': { ind: ['软件开发'], ind3: [], con: ['人形机器人'], ind_codes: ['881163.TI'], ind3_codes: [], con_codes: ['886069.TI'] },
      '600005': { ind: ['煤炭'], ind3: [], con: [], ind_codes: ['881105.TI'], ind3_codes: [], con_codes: [] },
      '600006': { ind: ['电力'], ind3: [], con: [], ind_codes: ['881145.TI'], ind3_codes: [], con_codes: [] },
    },
    groups: [
      {
        key: 'B1', name: 'B1', count: 6, clean_count: 5,
        rows: [
          {
            code: '600001.SH', code6: '600001', name: '龙头科技', group: 'B1', sig: 'B1_W',
            badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: true,
            sector: { code: '881155.TI', name: '银行', regime: '多' },
            mainline: { g: 'S', lb: 'S主升', k: 'accel' }, role: { k: 'leader', rs: '板块龙头' },
            pct: 2.5, pct_5m: 0.85, vol_ratio: 1.4, mav_pct: 1.2, j: 8.5, mcap_yi: 120, flow_yi: 1.2,
            defense: { ntype_broken: false, distance_pct: 3.1, label: '低点' },
            spark: makeSpark(10.5, 10.2, 10.0), // w/y=1.02, c/y=1.05
          },
          {
            code: '600002.SH', code6: '600002', name: '中军芯片', group: 'B1', sig: 'B1_Y',
            badge: { label: '黄', cls: 'y', desc: '黄线B1' }, zg_clean: true,
            sector: { code: '881121.TI', name: '半导体', regime: '偏多' },
            mainline: { g: 'A', lb: 'A回踩', k: 'pullback' }, role: { k: 'core', rs: '中军' },
            pct: 1.1, pct_5m: -0.4, vol_ratio: 1.1, mav_pct: 0.8, j: 32.0, mcap_yi: 80, flow_yi: 0.6,
            defense: { ntype_broken: false, distance_pct: 2.0, label: '低点' },
            spark: makeSpark(9.96, 9.96, 10.0), // w/y=0.996, c/y=0.996 (pass 0.995, fail 1.000)
          },
          {
            code: '300003.SZ', code6: '300003', name: '走坏算力', group: 'B1', sig: 'B1_W',
            badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: true,
            sector: { code: '881130.TI', name: '计算机设备', regime: '空' },
            mainline: { g: 'C', c: true, lb: '走坏', k: 'broken' }, role: null,
            pct: -1.5, pct_5m: null, vol_ratio: 0.8, mav_pct: -0.4, j: 55.0, mcap_yi: 30, flow_yi: -0.3,
            defense: { ntype_broken: true, distance_pct: -1.2, label: '低点' },
            spark: makeSpark(9.5, 9.6, 10.0), // w/y=0.96, c/y=0.95 (fail MA)
          },
          {
            code: '688004.SH', code6: '688004', name: '缺市值科创', group: 'B1', sig: 'B1_Y',
            badge: { label: '黄', cls: 'y', desc: '黄线B1' }, zg_clean: true,
            sector: { code: '881163.TI', name: '软件开发', regime: '偏多' },
            mainline: { g: 'B', lb: '观察', k: 'watch' }, role: null,
            pct: 0.5, pct_5m: 1.5, vol_ratio: 1.0, mav_pct: 0.3, j: null, mcap_yi: null, flow_yi: 0.1,
            defense: { ntype_broken: false },
            spark: null,
          },
          {
            code: '600005.SH', code6: '600005', name: '超大盘煤炭', group: 'B1', sig: 'B1_W',
            badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: true,
            sector: { code: '881105.TI', name: '煤炭', regime: '多' },
            mainline: null, role: null,
            pct: 0.2, pct_5m: 0.0, vol_ratio: 0.9, mav_pct: 0.1, j: 18.0, mcap_yi: 450, flow_yi: 0.4,
            defense: { ntype_broken: false },
            spark: makeSpark(10.1, 10.1, 10.0),
          },
          {
            code: '600006.SH', code6: '600006', name: '非精纯样本', group: 'B1', sig: 'B1_W',
            badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: false,
            sector: { code: '881145.TI', name: '电力', regime: '偏空' },
            mainline: null, role: null,
            pct: -0.4, vol_ratio: 0.7, mav_pct: -0.2, j: 5.0, mcap_yi: 60, flow_yi: -0.1,
            defense: { ntype_broken: false },
            spark: makeSpark(10.2, 10.1, 10.0),
          },
        ],
      },
      {
        key: '砖形图', name: '砖形图', count: 2, clean_count: 2,
        rows: [
          {
            code: '600001.SH', code6: '600001', name: '龙头科技', group: '砖形图', sig: 'ZHU_W',
            badge: { label: '砖白', cls: 'w', desc: '砖首转强' }, zg_clean: true,
            sector: { code: '881155.TI', name: '银行', regime: '多' },
            pct: 2.5, vol_ratio: 1.4, mav_pct: 1.2, j: 10.0, mcap_yi: 120, flow_yi: 1.2,
            spark: makeSpark(10.5, 10.2, 10.0),
          },
          {
            code: '600002.SH', code6: '600002', name: '中军芯片', group: '砖形图', sig: 'ZHU_W',
            badge: { label: '砖白', cls: 'w', desc: '砖首转强' }, zg_clean: true,
            sector: { code: '881121.TI', name: '半导体', regime: '偏多' },
            pct: 1.1, vol_ratio: 1.1, mav_pct: 0.8, j: 20.0, mcap_yi: 80, flow_yi: 0.6,
            spark: makeSpark(9.5, 9.6, 10.0),
          },
        ],
      },
      {
        key: '单针', name: '单针', count: 3, clean_count: 3,
        rows: [
          {
            code: '600001.SH', code6: '600001', name: '单针极强', group: '单针', sig: 'A_GOLD',
            badge: { label: '金针', cls: 'y', desc: '单针' }, zg_clean: true,
            sector: { code: '881155.TI', name: '银行', regime: '多' },
            pct: 1.8, vol_ratio: 1.2, mav_pct: 0.9, j: 10.0, mcap_yi: 120, flow_yi: 0.8,
            pin: { long: 85, short: 20 }, spark: makeSpark(10.3, 10.1, 10.0),
          },
          {
            code: '600002.SH', code6: '600002', name: '单针普通', group: '单针', sig: 'A_GOLD',
            badge: { label: '金针', cls: 'y', desc: '单针' }, zg_clean: true,
            sector: { code: '881121.TI', name: '半导体', regime: '多' },
            pct: 0.8, vol_ratio: 1.0, mav_pct: 0.4, j: 22.0, mcap_yi: 80, flow_yi: 0.2,
            pin: { long: 72, short: 33 }, spark: makeSpark(10.1, 10.0, 10.0),
          },
          {
            code: '600005.SH', code6: '600005', name: '单针缺值', group: '单针', sig: 'A_GOLD',
            badge: { label: '金针', cls: 'y', desc: '单针' }, zg_clean: true,
            sector: { code: '881105.TI', name: '煤炭', regime: '多' },
            pct: 0.1, vol_ratio: 0.9, mav_pct: 0.1, j: 15.0, mcap_yi: 450, flow_yi: 0.1,
            pin: null, spark: makeSpark(10.1, 10.0, 10.0),
          },
        ],
      },
    ],
  };

  const etfData = {
    ok: true,
    date: '2026-12-10',
    generated_at: '2026-12-10 16:55:00',
    cats: [{ key: '宽基', n: 2 }, { key: '行业主题', n: 2 }],
    stats: { rows: 4 },
    rows: [
      {
        code: '510300.SH', code6: '510300', name: '沪深300ETF', cat: '宽基', sub: '大盘宽基',
        pct: 0.8, pct_5m: 0.45, pct5: 1.5, pct20: 3.2, above_ma20: 1.4, amount_yi: 8.5, ratio: 1.2, tail30: 18.0,
        badges: [{ label: 'B1白', cls: 'w', desc: '白线B1' }],
      },
      {
        code: '512480.SH', code6: '512480', name: '半导体ETF', cat: '行业主题', sub: '科技芯片',
        pct: 2.3, pct_5m: -0.6, pct5: 4.1, pct20: 8.0, above_ma20: 3.1, amount_yi: 3.2, ratio: 1.6, tail30: 27.5,
        badges: [{ label: 'B2', cls: 'q', desc: '右侧加速' }],
      },
      {
        code: '159915.SZ', code6: '159915', name: '创业板ETF', cat: '宽基', sub: '成长宽基',
        pct: -0.4, pct_5m: null, pct5: 0.2, pct20: -1.1, above_ma20: -0.5, amount_yi: 1.1, ratio: 0.9, tail30: 15.0,
        badges: [],
      },
      {
        code: '515050.SH', code6: '515050', name: '5G通信ETF', cat: '行业主题', sub: '通信设备',
        pct: 0.3, pct_5m: 1.1, pct5: -0.5, pct20: 0.9, above_ma20: 0.2, amount_yi: 0.3, ratio: 0.8, tail30: 12.0,
        badges: [{ label: '砖白', cls: 'w', desc: '砖首转强' }],
      },
    ],
  };

  let serverPrefs = Object.assign({
    pools: ['mainboard', 'chinext', 'star', 'bse', 'st'],
    ma: { on: false, kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 },
    maBy: {},
    ntype: { on: false },
    pin: { on: false, longMin: 80, shortMax: 30 },
    boards: [],
    boardOn: false,
    sigs: {},
    inds: [],
    cons: [],
    hot: { on: true }, // 模拟历史脏偏好：必须被完全忽略！
    mcap: null,
    mainline: 'off',
    zgClean: true,
    liveGroups: ['B1', 'B2', 'B3', '单针', '动能', '砖形图', '周B1'],
  }, opts.prefs || {});

  const poolItems = [];
  const boardOpts = {
    favorites: [
      { code: '881121.TI', name: '半导体', level: 'L2' },
      { code: '885728.TI', name: '人工智能', level: 'CONCEPT' },
    ],
    catalog: [
      { code: '881121.TI', name: '半导体', level: 'L2' },
      { code: '886069.TI', name: '人形机器人', level: 'CONCEPT' },
      { code: '881130.TI', name: '计算机设备', level: 'L2' },
      { code: '885728.TI', name: '人工智能', level: 'CONCEPT' },
      { code: '881155.TI', name: '银行', level: 'L2' },
    ],
  };

  if (typeof opts.patchSelection === 'function') opts.patchSelection(selectionData);

  const calls = { get: [], post: [] };
  let prefsPostFail = null;
  let prefsReadbackTamper = null;
  let quotesHandler = opts.quotesHandler || (() => ({
    ok: true, asof: '15:00', trade_date: '20261210', phase: 'post_close', frozen_close: true, quotes: {},
  }));
  let pcMetaHandler = opts.pcMetaHandler || null;
  let pcRowsHandler = opts.pcRowsHandler || null;
  let pcMapHandler = opts.pcMapHandler || null;
  let trafficHandler = opts.trafficHandler || null;

  const slotsList = [
    { id: 'default', name: '本机私有', kind: 'default', desc: '本机主力快照', builtin: true, runnable: false, editable: false, has_snapshot: true, snapshot_date: '2026-12-10', generated_at: '2026-12-10 18:05:00', hits: 9 },
    { id: 'public_classic', name: '通用选股', kind: 'builtin_public', desc: '通用经典公式', builtin: true, runnable: true, editable: false, has_snapshot: true, snapshot_date: '2026-12-10', generated_at: '2026-12-10 19:00:00', hits: 465 },
  ];

  const api = {
    base: '/api/p/selection',
    async get(path) {
      calls.get.push(path);
      if (path === '/api/selection') return JSON.parse(JSON.stringify(selectionData));
      if (path.startsWith('/api/selection?slot=')) {
        const sid = decodeURIComponent(path.split('slot=')[1] || '');
        const doc = JSON.parse(JSON.stringify(selectionData));
        doc.meta = Object.assign({}, doc.meta, { slot_id: sid, slot_name: sid === 'public_classic' ? '通用选股' : sid });
        return doc;
      }
      if (path === '/api/selection_slots') {
        return {
          ok: true,
          formulas_dir: 'data/panel_v2/selection/formulas',
          template: 'def evaluate(bars, ctx):\n    return []\n',
          agent_prompt: '请转换为 battle-panel-v2 选股插槽脚本 def evaluate(bars, ctx):',
          slots: JSON.parse(JSON.stringify(slotsList)),
        };
      }
      if (path === '/api/selection_prefs') {
        const doc = JSON.parse(JSON.stringify(serverPrefs));
        return prefsReadbackTamper ? prefsReadbackTamper(doc) : doc;
      }
      if (path === '/api/selection_pool') {
        return {
          date: '2026-12-10', is_current: true, group_id: 'sel_1210', keep: 5,
          count: poolItems.length, items: poolItems.slice(),
          slots: [
            { date: '2026-12-10', count: poolItems.length },
            { date: '2026-12-09', count: 1 },
          ],
        };
      }
      if (path.startsWith('/api/selection_pool?date=')) {
        const dt = decodeURIComponent(path.split('date=')[1] || '');
        if (dt === '2026-12-09') {
          return {
            date: '2026-12-09', is_current: false, keep: 5, count: 1,
            items: [{ code: '600001.SH', name: '龙头科技', group: 'B1', added_at: '2026-12-09 18:10' }],
            slots: [{ date: '2026-12-10', count: poolItems.length }, { date: '2026-12-09', count: 1 }],
          };
        }
        return { date: dt, is_current: true, count: poolItems.length, items: poolItems.slice(), slots: [] };
      }
      if (path === '/api/selection_board_options') return JSON.parse(JSON.stringify(boardOpts));
      if (path === '/api/selection_etf') return JSON.parse(JSON.stringify(etfData));
      if (path === '/api/selection_live') return { meta: { generated_at: '2026-12-10 18:05:00' } };
      if (path.startsWith('/api/selection_quotes?codes=')) return JSON.parse(JSON.stringify(quotesHandler(path)));
      if (path === '/api/p/score/map') {
        return {
          available: true, asof: '2026-12-10',
          map: { '600001': [88.5, 'S'], '600002': [78.0, 'A'], '300003': [55.0, 'C'] },
        };
      }
      if (path === '/api/p/score/hints_map') {
        if (opts.hintsMap) return JSON.parse(JSON.stringify(opts.hintsMap));
        return { available: true, asof: '2026-12-10', map: { '600001': [4, 2, [], ['板块核心'], '结构良好', '', '', 86, 1] } };
      }
      if (path.startsWith('/api/p/score/strategy_map?strat=')) {
        return { available: true, map: { '600001': [91.0, 2, ['主升']] } };
      }
      if (path === '/api/p/perfect_chart/map') {
        if (pcMapHandler) return JSON.parse(JSON.stringify(pcMapHandler(path)));
        throw new Error('404 perfect_chart/map');
      }
      if (path === '/api/p/perfect_chart/meta') {
        if (pcMetaHandler) return JSON.parse(JSON.stringify(pcMetaHandler(path)));
        return { ok: true, available: false, reason: '未生成' };
      }
      if (path.startsWith('/api/p/perfect_chart/rows?')) {
        if (pcRowsHandler) return JSON.parse(JSON.stringify(pcRowsHandler(path)));
        return { ok: true, rows: [] };
      }
      if (path === '/api/panic' || path === '/api/p/amv/regime' || path === '/api/p/amv/breadth') {
        if (trafficHandler) return JSON.parse(JSON.stringify(trafficHandler(path)));
        throw new Error('404 ' + path);
      }
      throw new Error('Unexpected GET ' + path);
    },
    async post(path, body) {
      calls.post.push({ path, body: JSON.parse(JSON.stringify(body == null ? {} : body)) });
      if (path === '/api/selection_prefs') {
        if (prefsPostFail) throw new Error(prefsPostFail);
        serverPrefs = Object.assign({}, serverPrefs, body);
        return { ok: true };
      }
      if (path === '/api/selection_slots') {
        const rec = {
          id: body.id, name: body.name || body.id, desc: body.desc || '', kind: 'custom_python',
          builtin: false, runnable: true, editable: true, has_snapshot: false, code: body.code || '',
        };
        const idx = slotsList.findIndex((x) => x.id === body.id);
        if (idx >= 0) slotsList[idx] = rec; else slotsList.push(rec);
        return { ok: true, slot: rec, slots: JSON.parse(JSON.stringify(slotsList)) };
      }
      if (path === '/api/selection_slots/delete') {
        const idx = slotsList.findIndex((x) => x.id === body.id);
        if (idx >= 0) slotsList.splice(idx, 1);
        return { ok: true, deleted: body.id, slots: JSON.parse(JSON.stringify(slotsList)) };
      }
      if (path === '/api/p/watchlist/add') {
        if (!poolItems.some((x) => x.code === body.code)) {
          poolItems.push({ code: body.code, name: body.name || body.code, group: 'B1', added_at: '2026-12-10 12:00' });
        }
        return { ok: true };
      }
      if (path === '/api/p/watchlist/remove') {
        const idx = poolItems.findIndex((x) => x.code === body.code);
        if (idx >= 0) poolItems.splice(idx, 1);
        return { ok: true };
      }
      if (path === '/api/shell/run-script') {
        return { ok: true, reason: 'started' };
      }
      throw new Error('Unexpected POST ' + path);
    },
  };

  return {
    api, calls,
    setPrefsPostFail: (msg) => { prefsPostFail = msg; },
    setPrefsReadbackTamper: (fn) => { prefsReadbackTamper = fn; },
    setQuotesHandler: (fn) => { quotesHandler = fn; },
    setPcMetaHandler: (fn) => { pcMetaHandler = fn; },
    setPcRowsHandler: (fn) => { pcRowsHandler = fn; },
    setPcMapHandler: (fn) => { pcMapHandler = fn; },
    setTrafficHandler: (fn) => { trafficHandler = fn; },
    getServerPrefs: () => serverPrefs,
  };
}

// ---- 辅助工具 ----
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const click = (el) => {
  assert.ok(el, '试图点击不存在的元素');
  el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
};
const setChecked = (el, val) => {
  assert.ok(el, '试图切换不存在的复选框');
  el.checked = val;
  el.dispatchEvent(new window.Event('change', { bubbles: true }));
};
const typeInput = (el, val, fireChange = false) => {
  assert.ok(el, '试图输入不存在的文本框');
  el.value = String(val);
  el.dispatchEvent(new window.Event('input', { bubbles: true }));
  if (fireChange) el.dispatchEvent(new window.Event('change', { bubbles: true }));
};
const visibleCodes = (root) => Array.from(root.querySelectorAll('.sel-rows [data-code]'))
  .map((el) => el.getAttribute('data-code'));

let passed = 0;
const test = async (name, fn) => {
  await fn();
  passed += 1;
  console.log('ok ' + passed + ' - ' + name);
};

// ---- 正式测试执行 ----
const root = document.getElementById('host');
window.localStorage.clear();
const env = createMockEnv();

try {
  await card.mount(root, { api: env.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });

  await test('1. 热门板块已退役：服务端遗留 hot:{on:true} 不再滤除标的且 UI 无热门板块按钮', async () => {
    assert.ok(!root.querySelector('.sel-fbar').textContent.includes('热门板块'), 'UI 不得再出现热门板块按钮');
    assert.equal(root.querySelector('[data-chip="hot"]'), null);
    // B1 组共 6 只，精纯默认开排除 600006.SH → 应显示 5 只（不会只剩 hot_concepts 的 600001.SH）
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ', '688004.SH', '600005.SH']);
  });

  await test('2. 主线与角色多选浮层（S/A/B + 龙/军 + 剔C 正交叠加与预设）', async () => {
    assert.equal(root.querySelector('.sel-fbar [data-mlopt]'), null, '旧内联主线分段按钮已移除');
    assert.equal(root.querySelector('.sel-fbar [data-panel="all"]'), null, '旧「全部筛选」按钮已移除');
    assert.ok(!root.querySelector('.sel-fbar').textContent.includes('仅看完美图'), 'UI 不得再出现仅看完美图');
    const mlBtn = root.querySelector('.sel-fbar [data-panel="mainline"]');
    assert.ok(mlBtn, '主线下拉胶囊存在');
    assert.ok(mlBtn.textContent.includes('不限'));
    assert.equal(root.querySelector('.sel-panels').hidden, true);
    click(mlBtn);
    assert.equal(root.querySelector('.sel-panels').hidden, false);
    // 预设 S/A主线（点击后浮层保持打开且 .on 高亮即时同步）
    click(root.querySelector('[data-mlpreset="sa"]'));
    assert.equal(root.querySelector('.sel-panels').hidden, false);
    assert.ok(root.querySelector('[data-mlpreset="sa"]').classList.contains('on'), '主线预设点击后 .on 即时高亮');
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    assert.ok(root.querySelector('.sel-fbar [data-panel="mainline"]').textContent.includes('S/A'));
    // 预设 剔C走坏
    click(root.querySelector('[data-mlpreset="noc"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '688004.SH', '600005.SH']);
    assert.ok(root.querySelector('.sel-fbar [data-panel="mainline"]').textContent.includes('剔C'));
    // 正交多选：S + A + 龙/军 + 剔C
    click(root.querySelector('[data-mlpreset="off"]'));
    setChecked(root.querySelector('[data-mlgrade="S"]'), true);
    setChecked(root.querySelector('[data-mlgrade="A"]'), true);
    setChecked(root.querySelector('[data-mlrole="1"]'), true);
    setChecked(root.querySelector('[data-mlnoc="1"]'), true);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    assert.ok(root.querySelector('.sel-fbar [data-panel="mainline"]').textContent.includes('S/A·龙/军·剔C'));
    // 仅选 S + 龙/军 -> 仅 600001.SH
    setChecked(root.querySelector('[data-mlgrade="A"]'), false);
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    // 回到不限并关闭
    click(root.querySelector('[data-mlpreset="off"]'));
    assert.equal(visibleCodes(root).length, 5);
    assert.ok(root.querySelector('.sel-fbar [data-panel="mainline"]').textContent.includes('不限'));
    click(root.querySelector('[data-act="panel-close"]'));
  });

  await test('3. KDJ & 均线单层直选（更多筛选抽屉，无内层复选框）与按组独立记忆（B1 vs 砖形图）', async () => {
    assert.equal(root.querySelector('[data-toggle="kdj"]'), null, '顶栏已移除旧 KDJ 分裂胶囊');
    assert.equal(root.querySelector('[data-toggle="ma"]'), null, '顶栏已移除旧均线分裂胶囊');
    click(root.querySelector('[data-panel="more"]'));
    assert.equal(root.querySelector('.sel-panels').hidden, false);
    assert.equal(root.querySelector('[data-kdj-on]'), null, '移除内层 data-kdj-on 复选框');
    assert.equal(root.querySelector('[data-ma-on]'), null, '移除内层 data-ma-on 复选框');
    assert.equal(root.querySelector('[data-pin-on]'), null, '移除内层 data-pin-on 复选框');
    assert.equal(root.querySelector('[data-boardenable]'), null, '移除内层 data-boardenable 复选框');
    // KDJ 单层直选：点 J<13 立即生效且 .on 高亮即时刷新（仅 600001.SH j=8.5 通过，缺 j 的 688004 被排除）
    click(root.querySelector('[data-kdj-preset="13"]'));
    assert.equal(root.querySelector('.sel-panels').hidden, false);
    assert.ok(root.querySelector('[data-kdj-preset="13"]').classList.contains('on'), 'KDJ 预设点击后 .on 即时高亮');
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    // 改阈值为 35 → 600001(8.5), 600002(32), 600005(18) 通过
    typeInput(root.querySelector('[data-kdj="jMax"]'), '35', true);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);
    // 点「不限」关闭 KDJ（无需内层复选框）
    click(root.querySelector('[data-kdj-preset="off"]'));
    assert.ok(root.querySelector('[data-kdj-preset="off"]').classList.contains('on'), 'KDJ 不限点击后 .on 即时高亮');
    assert.equal(visibleCodes(root).length, 5);

    // 均线单层直选：点 0.995 → 600001/600002/600005 通过
    click(root.querySelector('[data-ma-preset="0.995"]'));
    assert.ok(root.querySelector('[data-ma-preset="0.995"]').classList.contains('on'), '均线预设点击后 .on 即时高亮');
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);
    // 切「严格 1.000」→ 600002(0.996) 也被排除
    click(root.querySelector('[data-ma-preset="1.000"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600005.SH']);
    // 点「不限」关闭均线
    click(root.querySelector('[data-ma-preset="off"]'));
    assert.equal(visibleCodes(root).length, 5);

    // 验证按组独立记忆：B1 设为 KDJ开(J<35)+均线关，切砖形图再切回
    typeInput(root.querySelector('[data-kdj="jMax"]'), '35', true);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);
    click(root.querySelector('[data-g="砖形图"]'));
    click(root.querySelector('[data-panel="more"]'));
    assert.ok(root.querySelector('[data-kdj-preset="off"]').classList.contains('on'), '砖形图 KDJ 应独立为关');
    assert.equal(root.querySelector('[data-kdj="jMax"]').value, '13', '砖形图默认 J<13');
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    click(root.querySelector('[data-ma-preset="0.995"]')); // 砖形图开均线 → 仅 600001 通过
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    click(root.querySelector('[data-g="B1"]'));
    click(root.querySelector('[data-panel="more"]'));
    assert.ok(!root.querySelector('[data-kdj-preset="off"]').classList.contains('on'), '切回 B1 仍记着 KDJ 开');
    assert.equal(root.querySelector('[data-kdj="jMax"]').value, '35');
    assert.ok(root.querySelector('[data-ma-preset="off"]').classList.contains('on'), 'B1 均线仍为关');
    click(root.querySelector('[data-kdj-preset="off"]')); // 复位 KDJ
    click(root.querySelector('[data-act="panel-close"]'));
  });

  await test('4. 单针「长短期」单层直选：非单针隐藏、单针可设阈值、含冲突提示与「不限」关闭', async () => {
    assert.equal(root.querySelector('[data-toggle="pin"]'), null, '顶栏已移除旧长短期分裂胶囊');
    click(root.querySelector('[data-panel="more"]'));
    assert.equal(root.querySelector('[data-pin="longMin"]'), null, 'B1 组不显示长短期控件');
    click(root.querySelector('[data-g="单针"]'));
    click(root.querySelector('[data-panel="more"]'));
    assert.ok(root.querySelector('[data-pin="longMin"]'), '单针组显示长短期控件');
    assert.ok(root.querySelector('.sel-panel').textContent.includes('黄金针内置长≥79/短≤30'), '单针长短期显示冲突提示');
    assert.equal(visibleCodes(root).length, 3);
    // 点默认 ≥80/≤30 立即启用 → 600001(85/20) 通过
    click(root.querySelector('[data-pin-preset="80,30"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    typeInput(root.querySelector('[data-pin="shortMax"]'), '25', true);
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    click(root.querySelector('[data-act="panel-close"]'));
    click(root.querySelector('[data-panel="more"]'));
    assert.ok(root.querySelector('.sel-panel').textContent.includes('≥80/≤25'));
    click(root.querySelector('[data-pin-preset="off"]')); // 不限关闭
    assert.equal(visibleCodes(root).length, 3);
    click(root.querySelector('[data-g="B1"]'));
  });

  await test('5. 流通市值下拉托盘：≥40亿 快捷切换、自定义上下限与缺值排除', async () => {
    click(root.querySelector('[data-panel="mcap"]'));
    click(root.querySelector('[data-act="mcap-ge40"]'));
    assert.ok(root.querySelector('[data-panel="mcap"]').textContent.includes('≥40亿'));
    // 300003(30亿) 与 688004(null 缺市值) 均须被滤除
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);
    // 再次点击 ≥40亿 切换回不限
    click(root.querySelector('[data-act="mcap-ge40"]'));
    assert.ok(root.querySelector('[data-panel="mcap"]').textContent.includes('不限'));
    assert.equal(visibleCodes(root).length, 5);
    // 自定义 50–300 亿
    typeInput(root.querySelector('[data-mcap="min"]'), '50');
    typeInput(root.querySelector('[data-mcap="max"]'), '300');
    click(root.querySelector('[data-act="mcap-apply"]'));
    assert.ok(root.querySelector('[data-panel="mcap"]').textContent.includes('50–300亿'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    // 恢复不限
    click(root.querySelector('[data-mcap-preset="none"]'));
    click(root.querySelector('[data-act="panel-close"]'));
  });

  await test('6. 自选板块托盘：从「更多筛选」进入、目录自动补全、勾选、同步收藏、二次点击删除与 board-off 关闭', async () => {
    assert.equal(root.querySelector('[data-toggle="board"]'), null, '顶栏已移除旧自选板块分裂胶囊');
    click(root.querySelector('[data-panel="more"]'));
    click(root.querySelector('[data-panel="board"]'));
    assert.equal(root.querySelector('.sel-panels').hidden, false);
    assert.equal(root.querySelector('[data-boardenable]'), null, '无内层 data-boardenable 复选框');
    const inp = root.querySelector('[data-boardadd-inp]');
    assert.ok(inp, '打开了自选板块托盘');
    // 实时目录自动补全
    typeInput(inp, '机器人');
    const sug = root.querySelector('[data-board-pick-code="886069.TI"]');
    assert.ok(sug, '实时目录自动补全应命中 人形机器人(886069.TI)');
    click(sug);
    // 命中 600002 与 688004（con_codes 含 886069.TI）
    assert.deepEqual(visibleCodes(root), ['600002.SH', '688004.SH']);
    // 关闭该项复选框 → 清单无启用项，不筛
    setChecked(root.querySelector('[data-boardon="0"]'), false);
    assert.equal(visibleCodes(root).length, 5);
    setChecked(root.querySelector('[data-boardon="0"]'), true);
    assert.deepEqual(visibleCodes(root), ['600002.SH', '688004.SH']);
    // 同步收藏板块（新增 半导体 + 人工智能 → 命中 600001/600002/688004）
    click(root.querySelector('[data-act="board-sync"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '688004.SH']);
    // 二次点击删除第一项（886069.TI 人形机器人）
    const delBtn = root.querySelector('[data-boarddel="0"]');
    click(delBtn);
    assert.equal(delBtn.getAttribute('data-arm'), '1', '第一次点击删除应进入二次确认态');
    assert.ok(delBtn.textContent.includes('确认删'));
    assert.equal(root.querySelectorAll('[data-boarddel]').length, 3, '第一次点击不得删除');
    click(delBtn);
    assert.equal(root.querySelectorAll('[data-boarddel]').length, 2, '第二次点击后删除');
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    // 点 board-off 关闭自选板块筛选（不限）
    click(root.querySelector('[data-act="board-off"]'));
    assert.equal(visibleCodes(root).length, 5);
    click(root.querySelector('[data-act="panel-close"]'));
  });

  await test('7. 股票池 / 类型下拉托盘 + 「更多筛选」单层抽屉：一站式编辑与重置本组', async () => {
    // 股票池下拉托盘：取消创业板与科创板 → 滤除 300003.SZ、688004.SH
    click(root.querySelector('[data-panel="pool"]'));
    setChecked(root.querySelector('[data-poolopt="chinext"]'), false);
    setChecked(root.querySelector('[data-poolopt="star"]'), false);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);
    click(root.querySelector('[data-pool-preset="all"]'));
    assert.equal(visibleCodes(root).length, 5);

    // 类型下拉托盘：取消 B1_Y → 仅留 B1_W；清空 → 如实空；全选恢复
    click(root.querySelector('[data-panel="sig"]'));
    setChecked(root.querySelector('[data-sigopt="B1_Y"]'), false);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '300003.SZ', '600005.SH']);
    click(root.querySelector('[data-act="sig-none"]'));
    assert.deepEqual(visibleCodes(root), []);
    assert.ok(root.querySelector('.sel-empty-box [data-act="reset-all"]'), '空态应提供重置筛选按钮');
    click(root.querySelector('[data-act="sig-all"]'));
    assert.equal(visibleCodes(root).length, 5);

    // 更多筛选单层抽屉（B1 为 4 个 section：自选板块/结构过滤/KDJ/均线）
    click(root.querySelector('[data-panel="more"]'));
    assert.ok(root.querySelector('.sel-all-grid'), '更多筛选网格渲染');
    assert.equal(root.querySelectorAll('.sel-all-sec').length, 4);
    // N型剔破 + 主栏精纯公式关闭
    setChecked(root.querySelector('[data-ntype-chk="1"]'), true);
    click(root.querySelector('[data-toggle="zgclean"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '688004.SH', '600005.SH', '600006.SH']);
    // 点「重置本组」恢复（含精纯公式重开）
    click(root.querySelector('[data-act="reset-all"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ', '688004.SH', '600005.SH']);
    click(root.querySelector('[data-act="panel-close"]'));
  });

  await test('8. 个股关键词搜索：实时过滤、保持焦点不丢失、绝不触发服务端偏好 POST', async () => {
    await sleep(400); // 等前面防抖 POST 落定
    const postsBefore = env.calls.post.filter((x) => x.path === '/api/selection_prefs').length;
    const searchInp = root.querySelector('[data-search]');
    searchInp.focus();
    typeInput(searchInp, '半导体');
    assert.equal(document.activeElement, searchInp, '搜索输入不得丢失焦点');
    assert.deepEqual(visibleCodes(root), ['600002.SH']);
    assert.equal(root.querySelector('[data-act="search-clear"]').hidden, false);
    await sleep(400);
    const postsAfter = env.calls.post.filter((x) => x.path === '/api/selection_prefs').length;
    assert.equal(postsAfter, postsBefore, '纯前端关键词搜索不得 POST /api/selection_prefs');
    click(root.querySelector('[data-act="search-clear"]'));
    assert.equal(visibleCodes(root).length, 5);
  });

  await test('9. 活跃筛选标签 × 单项清除互不干扰', async () => {
    click(root.querySelector('.sel-fbar [data-panel="mainline"]'));
    click(root.querySelector('[data-mlpreset="noc"]'));
    click(root.querySelector('[data-panel="more"]'));
    setChecked(root.querySelector('[data-ntype-chk="1"]'), true);
    click(root.querySelector('[data-act="panel-close"]'));
    typeInput(root.querySelector('[data-search]'), '龙头');
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    assert.ok(root.querySelector('[data-clear-filter="mainline"]'));
    assert.ok(root.querySelector('[data-clear-filter="ntype"]'));
    assert.ok(root.querySelector('[data-clear-filter="search"]'));
    // 只清 search，主线与 N型剔破 仍保持
    click(root.querySelector('[data-clear-filter="search"]'));
    assert.equal(root.querySelector('[data-clear-filter="search"]'), null);
    assert.ok(root.querySelector('[data-clear-filter="mainline"]'));
    assert.ok(root.querySelector('[data-clear-filter="ntype"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '688004.SH', '600005.SH']);
    click(root.querySelector('[data-clear-filter="mainline"]'));
    click(root.querySelector('[data-clear-filter="ntype"]'));
    assert.equal(visibleCodes(root).length, 5);
  });

  await test('10. Escape 一键关闭已展开托盘与盘中现算范围浮层（草稿不落盘）', async () => {
    click(root.querySelector('[data-panel="more"]'));
    click(root.querySelector('[data-act="live-menu"]'));
    assert.equal(root.querySelector('.sel-panels').hidden, false);
    const menu = document.querySelector('.sel-menu');
    assert.ok(menu, '盘中现算浮层已打开');
    // 改动草稿勾选后按 Escape，应丢弃草稿不改 liveScope
    setChecked(menu.querySelector('[data-live-g="周B1"]'), false);
    document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    assert.equal(document.querySelector('.sel-menu'), null, 'Escape 关闭现算浮层');
    assert.equal(root.querySelector('.sel-panels').hidden, true, 'Escape 关闭展开托盘');
    assert.equal(root.querySelector('[data-act="live"]').textContent, '盘中现算', 'Escape 应丢弃未保存的现算范围草稿');
  });

  await test('11. 盘中现算分裂按钮：▾ 浮层预设/保存更新范围徽章 + 无 window.confirm 的二次确认触发', async () => {
    const cfgBtn = root.querySelector('[data-act="live-menu"]');
    const liveBtn = root.querySelector('[data-act="live"]');
    assert.equal(liveBtn.textContent, '盘中现算');
    // 连续点击 ▾ 应支持开/关切换
    click(cfgBtn);
    assert.ok(document.querySelector('.sel-menu'));
    click(cfgBtn);
    assert.equal(document.querySelector('.sel-menu'), null, '再次点击 ▾ 应收起浮层');
    click(cfgBtn);
    const menu = document.querySelector('.sel-menu');
    assert.ok(menu, '点击 ▾ 打开锚定浮层');
    assert.ok(cfgBtn.classList.contains('open'));
    click(menu.querySelector('[data-mquick="core"]'));
    assert.ok(menu.querySelector('[data-live-cnt]').textContent.includes('4 / 7'));
    click(menu.querySelector('[data-mact="save"]'));
    assert.equal(document.querySelector('.sel-menu'), null, '保存后自动收起浮层');
    assert.equal(liveBtn.textContent, '盘中现算 (4/7)', '按钮范围徽章同步更新');
    assert.deepEqual(env.getServerPrefs().liveGroups, ['B1', 'B2', 'B3', '砖形图']);

    // 左键一次只进入确认态，零 window.confirm，不发 run-script
    const runBefore = env.calls.post.filter((x) => x.path === '/api/shell/run-script').length;
    click(liveBtn);
    assert.equal(confirmCalls, 0, '严禁调用 window.confirm()');
    assert.equal(liveBtn.getAttribute('data-arm'), '1');
    assert.ok(liveBtn.textContent.includes('确认现算(4组)'));
    assert.equal(env.calls.post.filter((x) => x.path === '/api/shell/run-script').length, runBefore);

    // 第二次点击才真正 POST /api/shell/run-script
    click(liveBtn);
    await sleep(30);
    const runs = env.calls.post.filter((x) => x.path === '/api/shell/run-script');
    assert.equal(runs.length, runBefore + 1);
    assert.equal(runs[runs.length - 1].body.name, 'selection_live_refresh');
    assert.equal(liveBtn.disabled, true, '现算中按钮禁用');
    assert.equal(cfgBtn.disabled, true, '现算中 ▾ 按钮禁用');
  });

  await test('12. ETF 模式：默认卡片化网格、信号分段、成交额预设/自定义、搜索、切紧凑列表对齐与切回个股', async () => {
    click(root.querySelector('[data-mode="etf"]'));
    await sleep(30);
    assert.equal(root.querySelector('[data-panel="poolview"]').hidden, true, 'ETF 模式隐藏选股池');
    assert.equal(root.querySelector('.sel-split-btn').hidden, true, 'ETF 模式隐藏盘中现算');
    assert.ok(root.querySelector('.sel-bcard.pv-card.is-etf'), 'ETF 默认使用玻璃 Bento 卡片网格');
    assert.equal(root.querySelector('.sel-head').hidden, true, '卡片视图隐藏列表表头');
    // 默认 etfMin=0.5 → 剔除 515050(0.3亿)，剩 3 只
    assert.deepEqual(visibleCodes(root), ['510300.SH', '512480.SH', '159915.SZ']);
    // 信号分段：含买点 / 仅B1低位
    click(root.querySelector('[data-etfsig="all"]'));
    assert.deepEqual(visibleCodes(root), ['510300.SH', '512480.SH']);
    click(root.querySelector('[data-etfsig="b1"]'));
    assert.deepEqual(visibleCodes(root), ['510300.SH']);
    click(root.querySelector('[data-etfsig=""]'));
    // 成交额预设：不限(0) 恢复 4 只；≥2亿 剩 2 只
    click(root.querySelector('[data-etfmin-preset="0"]'));
    assert.equal(visibleCodes(root).length, 4);
    click(root.querySelector('[data-etfmin-preset="2"]'));
    assert.deepEqual(visibleCodes(root), ['510300.SH', '512480.SH']);
    // 自定义成交额输入保持焦点
    const minInp = root.querySelector('[data-etfmin]');
    minInp.focus();
    typeInput(minInp, '5');
    assert.equal(document.activeElement, minInp, 'ETF 自定义成交额输入不丢焦点');
    assert.deepEqual(visibleCodes(root), ['510300.SH']);
    click(root.querySelector('[data-clear-etf="min"]'));
    assert.equal(visibleCodes(root).length, 4);
    // ETF 关键词搜索保持节点与焦点
    const etfSearch = root.querySelector('[data-etf-search]');
    etfSearch.focus();
    typeInput(etfSearch, '芯片');
    assert.equal(document.activeElement, etfSearch, 'ETF 搜索输入不丢焦点');
    assert.equal(root.querySelector('[data-etf-search]'), etfSearch, 'ETF 搜索 DOM 节点未被整块重建');
    assert.deepEqual(visibleCodes(root), ['512480.SH']);
    assert.ok(root.querySelector('[data-clear-etf="query"]'));
    click(root.querySelector('[data-clear-etf="query"]'));
    assert.equal(visibleCodes(root).length, 4);
    // 切至紧凑列表验证 ETF 11 列契约，再切个股验证 12 列契约，最后切回卡片视图
    click(root.querySelector('[data-viewmode="list"]'));
    const etfHeaders = Array.from(root.querySelectorAll('.sel-head .h'));
    assert.equal(etfHeaders.length, 11, 'ETF 表头 11 列（含 5分涨速）');
    assert.ok(etfHeaders[2].textContent.includes('涨幅'), 'ETF 索引 2 为涨幅');
    assert.ok(etfHeaders[3].textContent.includes('5分涨速'), 'ETF 索引 3 为 5分涨速');
    const firstEtfRow = root.querySelector('.sel-r.is-etf');
    assert.ok(firstEtfRow, 'ETF 存在数据行');
    assert.equal(firstEtfRow.querySelectorAll('.c').length, 11, 'ETF 行单元格数与 11 列对齐');
    // 切回个股模式（保持紧凑列表检查 12 列）
    click(root.querySelector('[data-mode="stock"]'));
    const stockHeaders = Array.from(root.querySelectorAll('.sel-head .h'));
    assert.equal(stockHeaders.length, 12, '切回个股恢复 12 列（含 5分涨速）');
    assert.ok(stockHeaders[2].textContent.includes('涨幅'), '个股索引 2 保持涨幅（兼容 virtualscroll .c[2]）');
    assert.ok(stockHeaders[3].textContent.includes('5分涨速'), '个股索引 3 为 5分涨速');
    assert.ok(!stockHeaders.some((h) => h.textContent.includes('MAV涨跌')), '表头已移除 MAV涨跌');
    const firstStockRow = root.querySelector('.sel-r');
    assert.ok(firstStockRow, '切回个股后存在数据行');
    assert.equal(firstStockRow.querySelectorAll('.c').length, 12, '个股行单元格数与 12 列对齐');
    assert.equal(root.querySelector('[data-panel="poolview"]').hidden, false);
    // 切回默认卡片视图
    click(root.querySelector('[data-viewmode="card"]'));
    assert.ok(root.querySelector('.sel-bcard.pv-card'));
  });

  await test('13. 选股池 ★ 二次点击入池/移出（服务端回执重载）+ 历史快照只读', async () => {
    const starBtn = root.querySelector('[data-code="600001.SH"] [data-pool="600001.SH"]');
    const addBefore = env.calls.post.filter((x) => x.path === '/api/p/watchlist/add').length;
    click(starBtn);
    assert.equal(starBtn.getAttribute('data-arm'), '1');
    assert.equal(starBtn.textContent, '确认入池？');
    assert.equal(env.calls.post.filter((x) => x.path === '/api/p/watchlist/add').length, addBefore);
    click(starBtn);
    await sleep(30);
    assert.equal(env.calls.post.filter((x) => x.path === '/api/p/watchlist/add').length, addBefore + 1);
    assert.equal(root.querySelector('.sel-pool-btn .sel-cnt').textContent, '1');
    assert.ok(root.querySelector('[data-code="600001.SH"] [data-pool="600001.SH"]').classList.contains('on'));

    // 打开选股池快照面板，切历史日 2026-12-09 验证只读无移除按钮
    click(root.querySelector('[data-panel="poolview"]'));
    click(root.querySelector('[data-slot="2026-12-09"]'));
    await sleep(30);
    assert.equal(root.querySelector('.sel-plist [data-pool]'), null, '历史快照不得出现移除按钮');
    assert.ok(root.querySelector('.sel-panel').textContent.includes('只读不可移出'));
    // 切回当日并二次点击移出
    click(root.querySelector('[data-slot="2026-12-10"]'));
    await sleep(30);
    const remBtn = root.querySelector('.sel-plist [data-pool="600001.SH"]');
    assert.ok(remBtn, '当日快照显示移除按钮');
    click(remBtn);
    assert.equal(remBtn.getAttribute('data-arm'), '1');
    assert.equal(remBtn.textContent, '确认移出？');
    click(remBtn);
    await sleep(30);
    assert.equal(root.querySelector('.sel-pool-btn .sel-cnt').textContent, '0');
    click(root.querySelector('[data-act="panel-close"]'));
  });

  await test('14. 偏好保存 300ms 防抖 + hot:{on:false} 兼容字段 + 回读一致/不一致/失败回执 + byGroup 隔离', async () => {
    await sleep(400);
    const startPosts = env.calls.post.filter((x) => x.path === '/api/selection_prefs').length;
    // 连续触发 2 次修改，应合并为 1 次防抖 POST
    click(root.querySelector('[data-panel="more"]'));
    setChecked(root.querySelector('[data-ntype-chk="1"]'), true);
    click(root.querySelector('.sel-fbar [data-panel="mainline"]'));
    click(root.querySelector('[data-mlpreset="sa"]'));
    assert.equal(env.calls.post.filter((x) => x.path === '/api/selection_prefs').length, startPosts, '300ms 内不得立即 POST');
    await sleep(420);
    const prefPosts = env.calls.post.filter((x) => x.path === '/api/selection_prefs');
    assert.equal(prefPosts.length, startPosts + 1, '300ms 防抖应合并为 1 次 POST');
    assert.deepEqual(prefPosts[prefPosts.length - 1].body.hot, { on: false }, '提交载荷恒带 hot:{on:false}');
    assert.ok(root.querySelector('.sel-okbar').textContent.includes('回读一致'));

    // 回读不一致告警（按策略组独立记忆：tamper 当前组 byGroup.mlNoC）
    env.setPrefsReadbackTamper((doc) => Object.assign({}, doc, { byGroup: Object.assign({}, doc.byGroup || {}, { [card._sel.group]: Object.assign({}, (doc.byGroup || {})[card._sel.group] || {}, { mlNoC: false }) }) }));
    click(root.querySelector('[data-mlpreset="noc"]'));
    await sleep(420);
    assert.ok(root.querySelector('.sel-err').textContent.includes('回读与提交不一致'));
    env.setPrefsReadbackTamper(null);

    // 验证 B1 与单针的 byGroup 筛选设置互相独立（主线 + 等级多选）
    const gNow = card._sel.group;
    click(root.querySelector('.sel-fbar [data-grade="S"]'));
    click(root.querySelector('.sel-fbar [data-grade="A"]'));
    click(root.querySelector('[data-g="单针"]'));
    click(root.querySelector('.sel-fbar [data-panel="mainline"]'));
    click(root.querySelector('[data-mlpreset="sa"]'));
    click(root.querySelector('.sel-fbar [data-grade="B"]'));
    assert.ok(root.querySelector('.sel-fbar [data-panel="mainline"]').textContent.includes('S/A'), '单针应开启 S/A 主线');
    assert.ok(root.querySelector('.sel-fbar [data-grade="B"]').classList.contains('on'), '单针等级 B 为开');
    assert.ok(!root.querySelector('.sel-fbar [data-grade="S"]').classList.contains('on'), '单针等级 S 为关');
    click(root.querySelector(`[data-g="${gNow}"]`));
    assert.ok(root.querySelector('.sel-fbar [data-panel="mainline"]').textContent.includes('剔C'), '切回原组应保留原组主线筛选，不受单针影响');
    assert.ok(root.querySelector('.sel-fbar [data-grade="S"]').classList.contains('on'), '原组等级 S 仍为开');
    assert.ok(root.querySelector('.sel-fbar [data-grade="A"]').classList.contains('on'), '原组等级 A 仍为开');
    assert.ok(!root.querySelector('.sel-fbar [data-grade="B"]').classList.contains('on'), '原组等级 B 仍为关');
    click(root.querySelector('[data-g="单针"]'));
    assert.ok(root.querySelector('.sel-fbar [data-panel="mainline"]').textContent.includes('S/A'), '再次切到单针应保留 S/A 主线');
    click(root.querySelector(`[data-g="${gNow}"]`));

    // 写入失败原样回执
    env.setPrefsPostFail('HTTP 500: disk full');
    click(root.querySelector('.sel-fbar [data-panel="mainline"]'));
    click(root.querySelector('[data-mlpreset="off"]'));
    await sleep(420);
    assert.ok(root.querySelector('.sel-err').textContent.includes('保存筛选偏好失败：HTTP 500: disk full'));
    env.setPrefsPostFail(null);
  });

  await test('15. unmount() 释放所有定时器、浮层、事件监听并置空 card._sel', async () => {
    await card.unmount();
    assert.equal(card._sel, null, 'unmount 后 _sel 必须为 null');
    assert.equal(document.querySelector('.sel-menu'), null);
    assert.equal(confirmCalls, 0, '全程零 window.confirm() 调用');
  });

  await test('16. 5分涨速列渲染、空值显—（绝不伪造 0.00%）与个股/ETF 全表排序（缺值沉底）', async () => {
    window.localStorage.clear();
    const env16 = createMockEnv({
      meta: { live_phase: 'intraday', live_asof: '2026-12-10 10:35:00', live_pct_applied: true, frozen_close: false },
      quotesHandler: () => ({
        ok: true, asof: '2026-12-10 10:35:10', trade_date: '20261210',
        phase: 'intraday', frozen_close: false, quotes: {},
      }),
    });
    await card.mount(root, { api: env16.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    // 缺值行 300003.SZ 渲染为 —，绝不是 0.00
    const nullCell = root.querySelector('[data-code="300003.SZ"] [data-k="pct_5m"]');
    assert.equal(nullCell.textContent.trim(), '—', '个股 pct_5m=null 必须渲染为 —');
    const posCell = root.querySelector('[data-code="600001.SH"] [data-k="pct_5m"]');
    assert.equal(posCell.textContent.trim(), '+0.85');
    // 点击 5分涨速 降序：688004(1.5) > 600001(0.85) > 600005(0.0) > 600002(-0.4) > 300003(null 沉底)
    click(root.querySelector('[data-sort="pct_5m"]'));
    assert.deepEqual(visibleCodes(root), ['688004.SH', '600001.SH', '600005.SH', '600002.SH', '300003.SZ']);
    // 再次点击升序：300003(null) 仍沉底
    click(root.querySelector('[data-sort="pct_5m"]'));
    assert.deepEqual(visibleCodes(root), ['600002.SH', '600005.SH', '600001.SH', '688004.SH', '300003.SZ']);

    // 切 ETF 模式验证 5分涨速 渲染与排序
    click(root.querySelector('[data-mode="etf"]'));
    await sleep(30);
    click(root.querySelector('[data-etfmin-preset="0"]'));
    assert.equal(root.querySelector('[data-code="159915.SZ"] [data-k="pct_5m"]').textContent.trim(), '—',
      'ETF pct_5m=null 必须渲染为 —');
    click(root.querySelector('[data-sort="pct_5m"]'));
    assert.deepEqual(visibleCodes(root), ['515050.SH', '510300.SH', '512480.SH', '159915.SZ']);
    await card.unmount();
  });

  await test('17. 双阶段实时轮询与状态标：盘中更新 pct+pct_5m / 15:30 过渡态不丢全平批次 / 盘后固化不覆写 pct', async () => {
    // A. 盘中实时：同时 patch [data-k="pct"] 与 [data-k="pct_5m"] + 显示 盘中实时 HH:MM
    window.localStorage.clear();
    const envLive = createMockEnv({
      meta: { live_phase: 'intraday', live_asof: '2026-12-10 10:30:00', live_pct_applied: true, frozen_close: false },
      quotesHandler: () => ({
        ok: true, asof: '2026-12-10 10:36:12', trade_date: '20261210',
        phase: 'intraday', frozen_close: false,
        quotes: {
          '600001.SH': { last: 10.6, pre: 10.0, pct: 6.0, pct_5m: 1.42, amount: 1e8, vol: 5000, vr: 2.35 },
          '300003.SZ': { last: 9.8, pre: 10.0, pct: -2.0, pct_5m: null, amount: 5e7, vol: 2000, vr: null },
        },
      }),
    });
    await card.mount(root, { api: envLive.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    await sleep(30);
    assert.ok(root.querySelector('.sel-stat').textContent.includes('盘中实时 10:36'), '盘中应显示 盘中实时 HH:MM');
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="pct"]').textContent.trim(), '+6.00');
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="pct_5m"]').textContent.trim(), '+1.42');
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="vr"]').textContent.trim(), '2.35');
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="price"]').textContent.trim(), '10.60');
    assert.equal(root.querySelector('[data-code="300003.SZ"] [data-k="pct_5m"]').textContent.trim(), '—');
    await card.unmount();

    // B. 15:30 盘后过渡态（即使 >50% 标的 last===pre，也不得误丢整批退回 T-1）
    const envTrans = createMockEnv({
      meta: { live_phase: 'post_close_transition', live_asof: '2026-12-10 15:00:35', live_pct_applied: true, frozen_close: false },
      quotesHandler: () => ({
        ok: true, asof: '2026-12-10 15:00:35', trade_date: '20261210',
        phase: 'post_close', frozen_close: true,
        quotes: {
          '600001.SH': { last: 10.0, pre: 10.0, pct: 0.0, pct_5m: 0.15, amount: 1e8, vol: 5000, vr: 1.1 },
          '600002.SH': { last: 20.0, pre: 20.0, pct: 0.0, pct_5m: -0.05, amount: 8e7, vol: 3000, vr: 0.9 },
          '300003.SZ': { last: 15.0, pre: 15.0, pct: 0.0, pct_5m: null, amount: 4e7, vol: 2000, vr: 0.8 },
        },
      }),
    });
    await card.mount(root, { api: envTrans.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    await sleep(30);
    assert.ok(root.querySelector('.sel-stat').textContent.includes('收盘实时(待固化)'),
      '盘后过渡态应显示 收盘实时(待固化)');
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="pct"]').textContent.trim(), '0.00',
      '已移除 >50% last===pre 误丢启发式，0.00% 平盘收盘不被退回旧值 +2.50');
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="pct_5m"]').textContent.trim(), '+0.15');
    await card.unmount();

    // C. 盘后固化态：显示 盘后固化，即使强制 liveQuotes 也不覆写固化 pct
    const envSolid = createMockEnv({
      meta: { live_phase: 'post_close_solidified', live_asof: '2026-12-10 15:00:35', live_pct_applied: false, frozen_close: true },
      quotesHandler: () => ({
        ok: true, asof: '2026-12-10 15:00:35', trade_date: '20261210',
        phase: 'post_close', frozen_close: true,
        quotes: {
          '600001.SH': { last: 10.9, pre: 10.0, pct: 9.0, pct_5m: 0.77, amount: 1e8, vol: 5000, vr: 3.0 },
        },
      }),
    });
    await card.mount(root, { api: envSolid.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    assert.ok(root.querySelector('.sel-stat').textContent.includes('盘后固化'), '盘后固化态应显示 盘后固化');
    await card._sel.liveQuotes(true);
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="pct"]').textContent.trim(), '+2.50',
      '盘后固化态不得覆盖固化 pct');
    await card.unmount();
  });

  await test('18. v7 单针预设 80/30 与 F6_RS_U40 跑赢/跑输标签及悬停渲染', async () => {
    window.localStorage.clear();
    const envV7 = createMockEnv();
    const origGet = envV7.api.get;
    envV7.api.get = async (url) => {
      const res = await origGet(url);
      if (url === '/api/selection' && res && Array.isArray(res.groups)) {
        const b1 = res.groups.find((g) => g.key === 'B1');
        if (b1 && Array.isArray(b1.rows)) {
          const r1 = b1.rows.find((x) => x.code === '600001.SH');
          const r2 = b1.rows.find((x) => x.code === '600002.SH');
          if (r1) { r1.rs_u40_20d = 6.4; r1.rs_u40_ok = true; }
          if (r2) { r2.rs_u40_20d = -3.2; r2.rs_u40_ok = false; }
        }
      }
      return res;
    };
    await card.mount(root, { api: envV7.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    const df1 = root.querySelector('[data-code="600001.SH"] .c-df');
    const df2 = root.querySelector('[data-code="600002.SH"] .c-df');
    assert.ok(df1 && df1.textContent.includes('跑赢 +6.4%'), '达标票应渲染 跑赢 +6.4% 标签');
    assert.ok(df1.getAttribute('title').includes('20日相对U40均值 +6.4%'), '达标票悬停应含 20日相对U40均值');
    assert.ok(df2 && df2.textContent.includes('跑输 -3.2%'), '跑输票应渲染 跑输 -3.2% 标签');
    assert.ok(df2.getAttribute('title').includes('20日相对U40均值 -3.2%'), '跑输票悬停应含 20日相对U40均值');
    // 切换单针组并打开更多筛选抽屉，验证 80,30 快捷预设按钮存在且点击生效
    click(root.querySelector('[data-g="单针"]'));
    click(root.querySelector('[data-panel="more"]'));
    const btn8030 = root.querySelector('[data-pin-preset="80,30"]');
    assert.ok(btn8030, '单针托盘应包含默认 80,30 预设按钮');
    assert.equal(root.querySelector('[data-pin-preset="70,35"]'), null, '旧 70,35 预设按钮应已移除');
    click(btn8030);
    assert.equal(root.querySelector('.sel-panels').hidden, false);
    assert.ok(root.querySelector('[data-pin-preset="80,30"]').classList.contains('on'), '单针预设点击后 .on 即时高亮');
    assert.ok(root.querySelector('.sel-panel').textContent.includes('≥80/≤30'));
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    await card.unmount();
  });

  await test('19. 默认卡片网格（Card-First）、单股信息层级与「卡片 / 紧凑列表」localStorage 持久化', async () => {
    window.localStorage.clear();
    const env19 = createMockEnv();
    await card.mount(root, { api: env19.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    assert.ok(root.querySelector('[data-viewmode="card"]').classList.contains('on'), '默认激活卡片视图');
    assert.ok(root.querySelector('.sel-cgrid'), '默认渲染响应式卡片网格容器');
    const cards = root.querySelectorAll('.sel-bcard.pv-card');
    assert.equal(cards.length, 5, '默认卡片视图渲染全部可见标的卡片');
    const first = root.querySelector('.sel-bcard.pv-card[data-code="600001.SH"]');
    assert.ok(first.querySelector('.sel-bc-name').textContent.includes('龙头科技'), '顶栏含股名');
    assert.ok(first.querySelector('.sel-bc-code').textContent.includes('600001'), '顶栏含代码');
    assert.ok(first.querySelector('.sel-grade-pill.g-S').textContent.includes('S'), '顶栏含评分等级胶囊 S');
    assert.ok(first.querySelector('[data-k="pct"]'), '顶栏含实时涨跌幅');
    assert.ok(first.querySelector('[data-pool="600001.SH"]'), '顶栏含自选星标');
    assert.ok(first.querySelector('.sel-bc-sec').textContent.includes('银行'), '中段含所属板块/主线');
    assert.ok(first.querySelector('.sel-score-fill.g-S'), '中段含评分进度微条');
    assert.ok(first.querySelector('.sel-bcard-reasons'), '中段含入选触发理由区');
    assert.equal(first.querySelector('[data-k="price"]').textContent.trim(), '10.50', '底栏含现价');
    assert.ok(first.querySelector('[data-k="vr"]'), '底栏含换手/量比指标');
    assert.ok(first.querySelector('.sel-bc-foot').textContent.includes('120.0亿'), '底栏含市值/估值关键值');
    assert.equal(first.getAttribute('data-open-kline'), '600001.SH', '点击卡片直达 K 线占位属性');

    // 1-click 切紧凑列表并持久化
    click(root.querySelector('[data-viewmode="list"]'));
    assert.equal(window.localStorage.getItem('sel_view_v1'), 'list', '列表切换写入 localStorage');
    assert.ok(root.querySelector('[data-viewmode="list"]').classList.contains('on'));
    assert.equal(root.querySelector('.sel-cgrid'), null);
    assert.equal(root.querySelectorAll('.sel-r').length, 5);
    await card.unmount();

    // 重新挂载应直接恢复紧凑列表，1-click 切回卡片并持久化
    await card.mount(root, { api: env19.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    assert.ok(root.querySelector('[data-viewmode="list"]').classList.contains('on'), '重挂载读取 localStorage 保持紧凑列表');
    assert.equal(root.querySelectorAll('.sel-r').length, 5);
    click(root.querySelector('[data-viewmode="card"]'));
    assert.equal(window.localStorage.getItem('sel_view_v1'), 'card', '切回卡片写入 localStorage');
    assert.ok(root.querySelector('.sel-cgrid'));
    await card.unmount();
  });

  await test('20. K 线多股并列全量筛选池透传（卡片视图 & 紧凑列表 & ETF 视图均完整透传）', async () => {
    window.localStorage.clear();
    const env20 = createMockEnv();
    const origGet = env20.api.get;
    // 构造 40 只股票验证即使窗口化只渲染部分 DOM，_klineList 与 panel:open-kline 仍透传全部 40 只
    const manyRows = [];
    for (let i = 1; i <= 40; i++) {
      const c6 = String(600100 + i);
      manyRows.push({
        code: c6 + '.SH', code6: c6, name: '标的第' + i, group: 'B1', sig: 'B1_W',
        badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: true,
        sector: { code: '881155.TI', name: '银行', regime: '多' },
        mainline: i <= 25 ? { g: 'S', lb: 'S主升', k: 'accel' } : { g: 'C', lb: '走坏', k: 'broken', c: true },
        pct: (i % 5) - 1.2, vol_ratio: 1.1, j: 8, mcap_yi: 90, flow_yi: 0.3,
        spark: makeSpark(10 + i * 0.1, 10, 9.8),
      });
    }
    env20.api.get = async (url) => {
      const res = await origGet(url);
      if (url === '/api/selection' && res && Array.isArray(res.groups)) {
        const b1 = res.groups.find((g) => g.key === 'B1');
        if (b1) { b1.count = 40; b1.clean_count = 40; b1.rows = manyRows; }
      }
      return res;
    };
    await card.mount(root, { api: env20.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    // 筛选 S/A 主线 → 应剩 25 只（超过默认首屏 15 张卡片的窗口边界）
    click(root.querySelector('.sel-fbar [data-panel="mainline"]'));
    click(root.querySelector('[data-mlpreset="sa"]'));
    click(root.querySelector('[data-act="panel-close"]'));
    const domCards = root.querySelectorAll('.sel-bcard[data-open-kline]');
    assert.ok(domCards.length < 25, '卡片网格仍走窗口化切片渲染');
    assert.equal(domCards[0]._klineList.length, 25, '卡片视图节点 _klineList 完整透传筛选后全部 25 只');
    assert.equal(domCards[0]._klineList[24].code, '600125.SH');

    // 验证已彻底移除「多股并列 K线」按钮
    assert.equal(root.querySelector('[data-act="open-kline-pool"]'), null, '已移除多股并列 K线按钮');

    // 切至紧凑列表视图同样完整透传 25 只
    click(root.querySelector('[data-viewmode="list"]'));
    const domLinks = root.querySelectorAll('.sel-rows [data-open-kline]');
    assert.ok(domLinks.length > 0 && domLinks.length < 25);
    assert.equal(domLinks[0]._klineList.length, 25, '紧凑列表视图 _klineList 同样完整透传全部 25 只');

    // 切 ETF 模式验证卡片视图与列表视图透传筛选后 ETF 池
    click(root.querySelector('[data-viewmode="card"]'));
    click(root.querySelector('[data-mode="etf"]'));
    await sleep(30);
    const etfCards = root.querySelectorAll('.sel-bcard.is-etf[data-open-kline]');
    assert.equal(etfCards.length, 3);
    assert.equal(etfCards[0]._klineList.length, 3, 'ETF 卡片视图完整透传筛选后 3 只 ETF');
    await card.unmount();
  });

  await test('21. 评分等级多选芯片（S/A/B，如 S+A）与卡片视图排序条（降序/升序/默认重置）', async () => {
    window.localStorage.clear();
    const env21 = createMockEnv();
    await card.mount(root, { api: env21.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    // 等级 S 筛选 → 仅 600001.SH
    click(root.querySelector('.sel-fbar [data-grade="S"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    assert.ok(root.querySelector('[data-clear-filter="grade"]'), '活跃标签显示等级筛选清除按钮');
    // 叠加等级 A（S+A 多选） → 600001.SH + 600002.SH
    click(root.querySelector('.sel-fbar [data-grade="A"]'));
    assert.ok(root.querySelector('.sel-fbar [data-grade="S"]').classList.contains('on'));
    assert.ok(root.querySelector('.sel-fbar [data-grade="A"]').classList.contains('on'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    assert.ok(root.querySelector('[data-clear-filter="grade"]').closest('.sel-atag').textContent.includes('S/A'));
    // 再点 S 取消 S，保留 A → 仅 600002.SH
    click(root.querySelector('.sel-fbar [data-grade="S"]'));
    assert.deepEqual(visibleCodes(root), ['600002.SH']);
    // 点 × 清除恢复
    click(root.querySelector('[data-clear-filter="grade"]'));
    assert.equal(visibleCodes(root).length, 5);
    // 卡片排序条按打分降序：600001(88.5) > 600002(78.0) > 300003(55.0) > 缺值沉底
    click(root.querySelector('.sel-sortbar [data-sort="dscore"]'));
    assert.deepEqual(visibleCodes(root).slice(0, 3), ['600001.SH', '600002.SH', '300003.SZ']);
    // 点默认重置排序
    click(root.querySelector('.sel-sortbar [data-sort=""]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ', '688004.SH', '600005.SH']);
    await card.unmount();
  });

  await test('22. import 期零 DOM 副作用（未 mount 前不注入 style 节点）', async () => {
    assert.equal(importDomClean, true, 'import frontend.js 期间不得触碰 document.head 注入样式');
  });

  await test('23. 顶栏公式插槽切换（default 本机私有 ↔ public_classic 通用选股 持久化并按 ?slot= 重载）', async () => {
    window.localStorage.clear();
    const env23 = createMockEnv();
    await card.mount(root, { api: env23.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    assert.equal(root.querySelector('[data-act="open-ai-review"]'), null, '选股页不渲染 AI 复盘按钮');
    assert.equal(root.querySelector('[data-act="open-kline-pool"]'), null, '选股页不渲染多股并列按钮');
    const slotBtn = root.querySelector('[data-act="slot-menu"]');
    assert.ok(slotBtn && slotBtn.textContent.includes('本机私有'), '顶栏默认显示本机私有插槽');
    click(slotBtn);
    const pubItem = document.body.querySelector('[data-slot-pick="public_classic"]');
    assert.ok(pubItem && pubItem.textContent.includes('通用选股'), '插槽下拉菜单列出通用选股');
    click(pubItem);
    await sleep(30);
    assert.equal(window.localStorage.getItem('sel_slot_v1'), 'public_classic');
    assert.ok(env23.calls.get.includes('/api/selection?slot=public_classic'), '切换插槽后请求 /api/selection?slot=public_classic');
    assert.ok(root.querySelector('[data-act="slot-menu"]').textContent.includes('通用选股'));
    await card.unmount();
  });

  await test('24. ⚙ 插槽设置面板：复制外部 Agent 提示词 + 新建自定义公式 + 重算 + 行内二次确认删除（零 confirm）', async () => {
    window.localStorage.clear();
    const env24 = createMockEnv();
    await card.mount(root, { api: env24.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    click(root.querySelector('[data-panel="slots"]'));
    assert.ok(root.querySelector('[data-act="slot-copy-prompt"]'), '设置面板提供复制外部 Agent 提示词按钮');
    // 剪贴板不可用时应优雅展开提示词文本框
    click(root.querySelector('[data-act="slot-copy-prompt"]'));
    await sleep(10);
    assert.ok(root.querySelector('.sel-slot-prompt'), '剪贴板降级展开外部 Agent 提示词文本框');

    // 新建自定义公式并仅保存
    click(root.querySelector('[data-act="slot-new"]'));
    root.querySelector('[data-slot-f="id"]').value = 'my_test_slot';
    root.querySelector('[data-slot-f="name"]').value = '我的测试策略';
    root.querySelector('[data-slot-f="code"]').value = 'def evaluate(bars, ctx):\n    return ["OK"]\n';
    click(root.querySelector('[data-act="slot-save"]'));
    await sleep(20);
    assert.ok(env24.calls.post.some((c) => c.path === '/api/selection_slots' && c.body.id === 'my_test_slot'));

    // 触发重算 -> POST /api/shell/run-script {name: 'selection_slot:my_test_slot'}
    click(root.querySelector('[data-slot-run="my_test_slot"]'));
    await sleep(20);
    assert.ok(env24.calls.post.some((c) => c.path === '/api/shell/run-script' && c.body.name === 'selection_slot:my_test_slot'));

    // 行内二次确认删除（零 window.confirm）
    const delBtn = root.querySelector('[data-slot-del="my_test_slot"]');
    click(delBtn);
    assert.equal(delBtn.getAttribute('data-arm'), '1');
    click(delBtn);
    await sleep(20);
    assert.ok(env24.calls.post.some((c) => c.path === '/api/selection_slots/delete' && c.body.id === 'my_test_slot'));
    assert.equal(confirmCalls, 0, '全程零 window.confirm() 调用');
    await card.unmount();
  });
  await test('25. 沿用昨收组：Tab 带「昨」角标与 title 说明，盘中横幅警示随切换恢复', async () => {
    window.localStorage.clear();
    const env25 = createMockEnv({
      meta: { mode: 'intraday', generated_at: '2026-12-19 14:30:00' },
      patchSelection: (d) => {
        d.mode = 'intraday';
        d.groups = d.groups.map((g) => (g.key === '砖形图' ? { ...g, carried_from: '2026-12-18' } : g));
      },
    });
    await card.mount(root, { api: env25.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    const b1Tab = root.querySelector('.sel-tabs [data-g="B1"]');
    const zhuTab = root.querySelector('.sel-tabs [data-g="砖形图"]');
    assert.ok(b1Tab && zhuTab, 'Tab 应正常渲染');
    assert.ok(zhuTab.textContent.includes('昨'), '带 carried_from 的分组 Tab 必须有「昨」角标');
    assert.ok(!b1Tab.textContent.includes('昨'), '今日现算组不得带「昨」角标');
    assert.ok(zhuTab.querySelector('.n[title="沿用盘后定稿"]'), '「昨」角标需带 title=沿用盘后定稿');
    assert.ok(zhuTab.getAttribute('title').includes('沿用 2026-12-18 盘后定稿（未参与本次盘中现算）'), 'Tab title 需写明沿用说明');
    assert.ok(!b1Tab.getAttribute('title').includes('沿用 2026-12-18'), '今日现算组标题不得写沿用');
    // 默认激活 B1（现算）：横幅是正常盘中预估
    assert.ok(root.querySelector('.sel-warn').textContent.includes('盘中预估'), '现算组横幅为正常盘中预估');
    // 切到沿用昨收的砖形图：横幅改为醒目警示
    click(zhuTab);
    await sleep(20);
    const note1 = root.querySelector('.sel-warn').textContent;
    assert.ok(note1.includes('⚠ 当前分组「砖形图」未在本次盘中现算范围内'), '应显示醒目警示：' + note1);
    assert.ok(note1.includes('沿用 2026-12-18 盘后定稿'), '警示需含沿用的盘后日期');
    assert.ok(note1.includes('点击右上角「盘中现算 ▾」勾选该组后重算'));
    // 切回 B1：横幅恢复正常盘中预估文案
    click(root.querySelector('.sel-tabs [data-g="B1"]'));
    await sleep(20);
    const note2 = root.querySelector('.sel-warn').textContent;
    assert.ok(note2.includes('盘中预估') && !note2.includes('未在本次盘中现算范围内'), '切回现算组应恢复正常文案：' + note2);
    await card.unmount();
  });

  await test('26. 规则选股激活 [✦ 完美图] 组级过滤胶囊（同战法 >=75%、按组记忆、× 单清与重置）', async () => {
    window.localStorage.clear();
    const env26 = createMockEnv({
      pcMapHandler: () => ({
        ok: true,
        asof: '2026-12-10',
        map: {
          '600001': ['B1', 88.4, 'S', 88.4, 20.0, 0, 86.0, 15.0, 1, 0.65],
          '600002': ['BRICK', 83.0, 'A', 62.0, 15.0, 0, 83.0, 12.0, 0, 1.35],
          '300003': ['B1', 76.2, 'A', 76.2, 10.0, 0, 12.0, 10.0, 0, 0.90],
        },
        protos: { '600001': { B1: '白线缩量回踩B1', BRICK: '红一砖启动' }, '600002': { BRICK: '绿转红企稳砖' } },
        res: { '600001': ['B1×砖型图共振'] },
      }),
    });
    await card.mount(root, { api: env26.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ', '688004.SH', '600005.SH']);

    click(root.querySelector('[data-act="toggle-fbar"]'));
    const pcBtn = root.querySelector('.sel-fbar [data-toggle="pconly"]');
    assert.ok(pcBtn && pcBtn.textContent.includes('✦ 完美图'), '筛选栏必须提供 [✦ 完美图] 胶囊');
    click(pcBtn);
    assert.ok(root.querySelector('.sel-fbar [data-toggle="pconly"]').classList.contains('on'));
    // 600002 的 BRICK=83.0 但 B1=62.0 < 75，严格按同战法尺子过滤，仅剩 600001(88.4%) 与 300003(76.2%)
    assert.deepEqual(visibleCodes(root), ['600001.SH', '300003.SZ']);

    // 切到砖形图：组级独立记忆，砖形图未开 pconly，应显示全部 2 只
    click(root.querySelector('.sel-tabs [data-g="砖形图"]'));
    assert.ok(!root.querySelector('.sel-fbar [data-toggle="pconly"]').classList.contains('on'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);

    // 切回 B1：保持开启；收起抽屉后渲染 .sel-atag，支持 × 单清
    click(root.querySelector('.sel-tabs [data-g="B1"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '300003.SZ']);
    click(root.querySelector('[data-act="toggle-fbar"]'));
    const clrBtn = root.querySelector('[data-clear-filter="pconly"]');
    assert.ok(clrBtn, '收起抽屉应显示 ✦ 完美图 活跃标签 × 按钮');
    click(clrBtn);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ', '688004.SH', '600005.SH']);

    // 再次开启并通过「更多筛选 -> 重置本组」复位
    click(root.querySelector('[data-act="toggle-fbar"]'));
    click(root.querySelector('.sel-fbar [data-toggle="pconly"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '300003.SZ']);
    click(root.querySelector('.sel-fbar [data-panel="more"]'));
    click(root.querySelector('.sel-panels [data-act="reset-all"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ', '688004.SH', '600005.SH']);
    await card.unmount();
  });

  await test('27. 完美图海选模式：三模式持久化、懒加载 6 组标签、交通灯横幅、好看的陷阱与筛选/选股池/K线池复用', async () => {
    window.localStorage.clear();
    let lastRowsUrl = '';
    const env27 = createMockEnv({
      hintsMap: {
        available: true,
        asof: '2026-12-10',
        mainline_grades: { '601888': 'A' },
        map: {
          '600001': [4, 2, [], ['板块核心'], '结构良好', 88.5, 'S', 86, 1],
          '601888': [0, 3, [['bad', '高位巨量长阴出货']], [], '疑似主力派发', 52.0, 'C', 40, 8, 'red'],
        },
      },
      pcMetaHandler: () => ({
        ok: true,
        available: true,
        asof: '2026-12-10',
        mtime: 1700000100,
        universe_scored: 5120,
        resonance_candidates: 12,
        refresh_script: 'perfect_chart_refresh',
        strategy_counts: {
          B1: { S: 5, A: 14, active: 40 },
          B2: { S: 3, A: 8, active: 25 },
          B3: { S: 1, A: 4, active: 11 },
          BRICK: { S: 6, A: 19, active: 52 },
          NEEDLE: { S: 2, A: 7, active: 18 },
        },
      }),
      pcRowsHandler: (path) => {
        lastRowsUrl = path;
        if (path.includes('strategy=RESONANCE')) {
          return {
            ok: true,
            rows: [{
              code6: '600001', ts_code: '600001.SH', name: '龙头科技', best_strategy: 'B1', best_score: 91.2,
              resonance_tags: ['B1×砖型图共振'], close: 10.5, pct_chg: 2.5, r_vol_1d: 0.62, kdj_j: 8.5, mcap_yi: 120,
              rulers: { B1: { score: 91.2, sub_prototype: '白线缩量回踩B1' } },
            }],
          };
        }
        return {
          ok: true,
          rows: [
            {
              code6: '600001', ts_code: '600001.SH', name: '龙头科技', _view_strategy: 'B1', _view_score: 89.5,
              _view_proto: '白线缩量回踩B1', resonance_tags: ['B1×砖型图共振'], close: 10.5, pct_chg: 2.5, r_vol_1d: 0.62, kdj_j: 8.5, mcap_yi: 120,
            },
            {
              code6: '601888', ts_code: '601888.SH', name: '诱多庄股', _view_strategy: 'B1', _view_score: 86.4,
              _view_proto: '黄线回踩B1', dirty_flags: [], close: 22.3, pct_chg: -3.2, r_vol_1d: 1.45, kdj_j: 11.0, mcap_yi: 35,
            },
          ],
        };
      },
      trafficHandler: (path) => {
        if (path === '/api/panic') return { panic: 74.5, state: '强势' };
        if (path === '/api/p/amv/regime') return { state: '多', asof: '2026-12-10' };
        if (path === '/api/p/amv/breadth') return { market: { ratio: 0.642 } };
        return null;
      },
    });
    await card.mount(root, { api: env27.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    // 首屏规则选股模式严守懒加载，不拉 /meta 与 /rows
    assert.ok(!env27.calls.get.some((p) => p.startsWith('/api/p/perfect_chart/meta') || p.startsWith('/api/p/perfect_chart/rows')));
    assert.equal(root.querySelectorAll('.sel-modewrap [data-mode]').length, 3);

    click(root.querySelector('[data-mode="pc"]'));
    await sleep(30);
    assert.equal(window.localStorage.getItem('sel_mode_v1'), 'pc');
    assert.ok(lastRowsUrl.includes('strategy=B1') && lastRowsUrl.includes('min_score=70') && lastRowsUrl.includes('exclude_dirty=1'));

    // 阶段二交通灯横幅（绿灯）与 6 分组 Tab 徽章
    const ban = root.querySelector('.sel-pc-banner');
    assert.ok(!ban.hidden && ban.classList.contains('is-green') && ban.textContent.includes('绿灯 · 顺风窗口') && ban.textContent.includes('74.5'));
    const pcTabs = Array.from(root.querySelectorAll('.sel-tabs [data-pc-tab]'));
    assert.deepEqual(pcTabs.map((b) => b.getAttribute('data-pc-tab')), ['B1', 'B2', 'B3', 'BRICK', 'NEEDLE', 'RESONANCE']);
    assert.ok(pcTabs[0].textContent.includes('19') && pcTabs[5].textContent.includes('12'));

    // 行渲染、好看的陷阱提示与 K 线并列池透传
    assert.deepEqual(visibleCodes(root), ['600001.SH', '601888.SH']);
    const trapCard = root.querySelector('.sel-rows [data-code="601888.SH"]');
    const cleanCard = root.querySelector('.sel-rows [data-code="600001.SH"]');
    assert.ok(trapCard.classList.contains('is-trap') && trapCard.textContent.includes('⚠ 好看的陷阱'), '匹配度>=75%且v6红灯须提示好看的陷阱');
    assert.ok(!cleanCard.classList.contains('is-trap'));
    assert.equal(cleanCard._klineList && cleanCard._klineList.length, 2, 'K线多股并列池必须同步透传');

    // 排除脏图开关切换
    click(root.querySelector('[data-pc-toggle="nodirty"]'));
    await sleep(25);
    assert.ok(lastRowsUrl.includes('exclude_dirty=0'));

    // 复用流通市值筛选与 ★ 选股池二次确认入池
    click(root.querySelector('[data-act="toggle-fbar"]'));
    click(root.querySelector('.sel-fbar [data-panel="mcap"]'));
    click(root.querySelector('.sel-panels [data-act="mcap-ge40"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH'], '35亿市值标的应被 ≥40亿 滤除');
    click(root.querySelector('.sel-panels [data-mcap-preset="none"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '601888.SH']);

    const starBtn = root.querySelector('.sel-rows [data-pool="601888.SH"]');
    click(starBtn);
    assert.equal(starBtn.getAttribute('data-arm'), '1');
    click(starBtn);
    await sleep(30);
    assert.ok(env27.calls.post.some((x) => x.path === '/api/p/watchlist/add' && x.body.code === '601888.SH'));

    // 切到共振精选 + 紧凑列表视图
    click(root.querySelector('.sel-tabs [data-pc-tab="RESONANCE"]'));
    await sleep(25);
    click(root.querySelector('[data-viewmode="list"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    assert.ok(root.querySelector('.sel-rows .sel-r[data-code="600001.SH"]'));
    await card.unmount();
  });

  await test('28. 完美图海选：缺产物一键生成轮询刷新、阶段二 404 静默降级与 SimReplay 回放态保护', async () => {
    window.localStorage.clear();
    window.localStorage.setItem('sel_mode_v1', 'pc');
    let metaReady = false;
    let replayOn = false;
    window.__v2SimShell = { isReplay: () => replayOn };
    const env28 = createMockEnv({
      pcMetaHandler: () => (metaReady
        ? { ok: true, available: true, asof: '2026-12-10', mtime: 1700000999, universe_scored: 5120, resonance_candidates: 3, strategy_counts: { B1: { S: 1, A: 2 } } }
        : { ok: true, available: false, reason: '完美图快照尚未生成', refresh_script: 'perfect_chart_refresh' }),
      pcRowsHandler: () => ({
        ok: true,
        rows: metaReady ? [{ code6: '600001', ts_code: '600001.SH', name: '龙头科技', _view_strategy: 'B1', _view_score: 88.0, close: 10.5, pct_chg: 2.5, mcap_yi: 120 }] : [],
      }),
    });
    try {
      await card.mount(root, { api: env28.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
      // 阶段二端点全部 404 时静默降级，不弹错误条
      assert.equal(root.querySelector('.sel-err').hidden, true);
      assert.ok(root.querySelector('.sel-pc-banner').textContent.includes('择时数据暂缺'));
      assert.ok(root.querySelector('.sel-empty-box').textContent.includes('纯量价完美图产物尚未生成'));

      // SimReplay 回放态开启时禁用重算按钮
      replayOn = true;
      await card.onSimClockChange({ dateChanged: false, revealChanged: false });
      assert.equal(root.querySelector('.sel-pc-banner [data-act="pc-refresh"]').disabled, true);
      assert.equal(root.querySelector('.sel-empty-box [data-act="pc-refresh"]').disabled, true);

      // 恢复实盘态后点击「立即生成完美图」，触发 run-script 并轮询 /meta 自动渲染结果
      replayOn = false;
      await card.onSimClockChange({ dateChanged: false, revealChanged: false });
      assert.equal(root.querySelector('.sel-empty-box [data-act="pc-refresh"]').disabled, false);
      setTimeout(() => { metaReady = true; }, 80);
      click(root.querySelector('.sel-empty-box [data-act="pc-refresh"]'));
      await sleep(1450);
      assert.ok(env28.calls.post.some((x) => x.path === '/api/shell/run-script' && x.body.name === 'perfect_chart_refresh'));
      assert.deepEqual(visibleCodes(root), ['600001.SH']);
    } finally {
      delete window.__v2SimShell;
      window.localStorage.clear();
      await card.unmount();
    }
  });
} finally {
  if (card._sel) await card.unmount();
  dom.window.close();
}

console.log('\nPASS ' + passed + '/' + passed + ' selection UI offline JSDOM tests');
