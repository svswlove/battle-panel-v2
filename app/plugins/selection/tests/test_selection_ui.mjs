// selection 卡 · 离线交互行为单测（Node + JSDOM，全 mock API，零网络 / 零写盘）
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { createRequire, registerHooks } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createMockEnv } from './selection_ui_fixture.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const PANEL_ROOT = resolve(HERE, '..', '..', '..', '..');
const APP_DIR = resolve(PANEL_ROOT, 'app');
const FRONTEND_URL = pathToFileURL(resolve(HERE, '..', 'frontend.js')).href;

registerHooks({
  resolve(specifier, context, nextResolve) {
    const clean = specifier.split('?', 1)[0];
    if (clean.startsWith('/web/')) return { url: pathToFileURL(join(APP_DIR, clean.slice(1))).href, shortCircuit: true };
    if (clean.startsWith('/static/')) return { url: pathToFileURL(join(APP_DIR, 'web', clean.slice('/static/'.length))).href, shortCircuit: true };
    return nextResolve(specifier, context);
  },
});

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* fallback */ }
  const extraRoots = [];
  if (process.env.NODE_PATH) {
    for (const p of process.env.NODE_PATH.split(/[;:]/)) if (p.trim()) extraRoots.push(p.trim());
  }
  for (let cur = HERE; ; ) {
    extraRoots.push(join(cur, 'node_modules'));
    const parent = dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  for (const dir of extraRoots) {
    const cand = join(dir, 'jsdom');
    if (existsSync(cand)) return req(cand);
  }
  throw new Error('找不到 jsdom 模块');
}

const { JSDOM } = loadJsdom();
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
  url: 'http://127.0.0.1:8810/v2/', pretendToBeVisual: true,
});
const { window } = dom;
Object.assign(globalThis, {
  window, document: window.document, HTMLElement: window.HTMLElement, Node: window.Node,
  localStorage: window.localStorage, Event: window.Event, MouseEvent: window.MouseEvent,
  KeyboardEvent: window.KeyboardEvent, CustomEvent: window.CustomEvent,
  requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
  cancelAnimationFrame: (id) => clearTimeout(id),
});

let confirmCalls = 0;
window.confirm = () => { confirmCalls += 1; throw new Error('禁止触发 window.confirm()'); };
globalThis.confirm = window.confirm;

const styleBeforeImport = document.getElementById('selection-card-css');
const mod = await import(FRONTEND_URL);
const importDomClean = styleBeforeImport === null && document.getElementById('selection-card-css') === null;
const card = mod.default.cards.find((c) => c.id === 'selection.main');
assert.ok(card, '找不到 selection.main 卡片导出');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const click = (el) => { assert.ok(el, '试图点击不存在的元素'); el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); };
const setChecked = (el, val) => { assert.ok(el, '试图切换不存在的复选框'); el.checked = val; el.dispatchEvent(new window.Event('change', { bubbles: true })); };
const typeInput = (el, val, fireChange = false) => {
  assert.ok(el, '试图输入不存在的控件');
  el.value = String(val);
  el.dispatchEvent(new window.Event('input', { bubbles: true }));
  if (fireChange) el.dispatchEvent(new window.Event('change', { bubbles: true }));
};
const pressKey = (el, key) => { assert.ok(el, '按键目标缺失'); el.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true })); };
const visibleCodes = (root) => Array.from(root.querySelectorAll('.sel-rows [data-code]')).map((el) => el.getAttribute('data-code'));

let passed = 0;
const test = async (name, fn) => { await fn(); passed += 1; console.log('ok ' + passed + ' - ' + name); };

const root = document.getElementById('host');
window.localStorage.clear();
const env = createMockEnv();

try {
  await card.mount(root, { api: env.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });

  await test('1. 减法与退役契约：无内嵌搜索框、无自选板块/热门板块、无二次折叠「更多筛选」，脏偏好不暗中滤股', async () => {
    const fbarTxt = root.querySelector('.sel-fbar').textContent;
    assert.ok(!fbarTxt.includes('热门板块') && !fbarTxt.includes('自选板块') && !fbarTxt.includes('更多筛选'));
    assert.equal(root.querySelector('[data-search]'), null, '控制栏已移除内嵌搜索框');
    assert.equal(root.querySelector('[data-panel="more"]'), null, '筛选抽屉已消灭二次折叠更多筛选');
    assert.equal(root.querySelector('[data-panel="board"]'), null, '筛选抽屉已移除自选板块入口');
    assert.ok(!env.calls.get.includes('/api/selection_board_options'), '首屏不再拉取冗余自选板块候选');
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ', '688004.SH', '600005.SH']);
  });

  await test('2. 单层摊平抽屉：展开后所有保留筛选项一展即见（股票池/市值/合并等级浮层按钮/龙军/类型/精纯/完美图/N型/KDJ/均线）', async () => {
    click(root.querySelector('[data-act="toggle-fbar"]'));
    assert.ok(!root.querySelector('.sel-fbar').classList.contains('is-collapsed'));
    for (const sel of ['[data-panel="pool"]', '[data-panel="mcap"]', '[data-panel="grade"]', '[data-toggle="mlrole"]', '[data-panel="sig"]', '[data-toggle="zgclean"]', '[data-toggle="pconly"]', '[data-toggle="ntype"]', '[data-panel="kdj"]', '[data-panel="ma"]']) {
      assert.ok(root.querySelector(`.sel-fbar ${sel}`), `单层筛选栏缺少直接入口 ${sel}`);
    }
    assert.equal(root.querySelector('.sel-fbar [data-panel="mlgrade"]'), null);
    assert.equal(root.querySelector('.sel-fbar [data-panel="stkgrade"]'), null);
  });

  await test('3. 紧凑双滑块浮动弹层：主线/板块等级滑块、不推下列表、无损焦点、键盘与刻度、点击外部/Esc/×关闭', async () => {
    const gradeBtn = root.querySelector('.sel-fbar [data-panel="grade"]');
    assert.ok(gradeBtn.textContent.includes('等级'));
    click(gradeBtn);
    const pop = root.querySelector('[data-grade-pop]');
    assert.ok(pop && !pop.hidden);
    assert.equal(root.querySelector('.sel-panels').hidden, true, '浮动弹层不得占用内联 .sel-panels 推下列表');
    const slider = pop.querySelector('input[data-grade-slider="mlgrade"]');
    const stkSlider = pop.querySelector('input[data-grade-slider="stkgrade"]');
    assert.ok(slider && slider.max === '4' && stkSlider && stkSlider.max === '5');
    assert.ok(pop.querySelector('[data-gs-hit="combo"]').textContent.includes('命中 5 / 5'));

    slider.focus();
    typeInput(slider, '3');
    assert.equal(document.activeElement, slider, '拖动主线等级滑块不得丢失焦点');
    assert.equal(pop.querySelector('input[data-grade-slider="mlgrade"]'), slider, '滑块节点原地同步不重建');
    assert.ok(pop.querySelector('[data-gs-desc="mlgrade"]').textContent.includes('≥A'));
    assert.ok(pop.querySelector('[data-gs-hit="combo"]').textContent.includes('命中 2 / 5'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    assert.ok(root.querySelector('.sel-fbar [data-panel="grade"]').textContent.includes('主线≥A'));

    pressKey(slider, 'ArrowRight');
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    assert.ok(pop.querySelector('[data-gs-hit="combo"]').textContent.includes('命中 1 / 5'));
    pressKey(slider, 'ArrowLeft');
    pressKey(slider, 'ArrowLeft');
    assert.equal(slider.value, '2');
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '688004.SH']);

    click(pop.querySelector('[data-grade-step="mlgrade:0"]'));
    assert.equal(visibleCodes(root).length, 5);
    click(root.querySelector('.sel-title'));
    assert.equal(pop.hidden, true, '点击外部应关闭等级浮层');
  });

  await test('4. 个股等级分段滑块（同弹层堆叠 · 不限/≥D/≥C/≥B/≥A/≥S）+ 独立「龙/军」胶囊正交叠加', async () => {
    click(root.querySelector('.sel-fbar [data-panel="grade"]'));
    const pop = root.querySelector('[data-grade-pop]');
    const slider = pop.querySelector('input[data-grade-slider="stkgrade"]');
    assert.ok(slider && slider.max === '5');
    typeInput(slider, '2');
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ']);
    assert.ok(pop.querySelector('[data-gs-hit="combo"]').textContent.includes('命中 3 / 5'));
    assert.ok(root.querySelector('.sel-fbar [data-panel="grade"]').textContent.includes('个股≥C'));
    typeInput(slider, '4');
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    pressKey(slider, 'Home');
    assert.equal(visibleCodes(root).length, 5);
    click(pop.querySelector('[data-act="panel-close"]'));
    assert.equal(pop.hidden, true);

    click(root.querySelector('.sel-fbar [data-toggle="mlrole"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    click(root.querySelector('.sel-fbar [data-toggle="mlrole"]'));
    assert.equal(visibleCodes(root).length, 5);
  });

  await test('5. KDJ & 均线浮动弹层单层直选（不推下列表、互斥不重叠）与按策略组独立记忆（B1 vs 砖形图）', async () => {
    click(root.querySelector('.sel-fbar [data-panel="kdj"]'));
    const fpop = root.querySelector('[data-filter-pop]');
    assert.ok(fpop && !fpop.hidden && fpop.getAttribute('data-pop-kind') === 'kdj');
    assert.equal(root.querySelector('.sel-panels').hidden, true, 'KDJ 浮动弹层不得占用内联 .sel-panels 推下列表');
    click(root.querySelector('[data-kdj-preset="13"]'));
    assert.equal(root.querySelector('.sel-panels').hidden, true);
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    typeInput(root.querySelector('[data-kdj="jMax"]'), '35', true);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);

    click(root.querySelector('.sel-fbar [data-panel="mcap"]'));
    assert.equal(fpop.getAttribute('data-pop-kind'), 'mcap', '打开市值浮层应自动替换 KDJ 浮层避免重叠');
    click(root.querySelector('.sel-title'));
    assert.equal(fpop.hidden, true, '点击外部应关闭非等级筛选浮层');

    click(root.querySelector('[data-g="砖形图"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    click(root.querySelector('.sel-fbar [data-panel="ma"]'));
    assert.ok(!fpop.hidden && fpop.getAttribute('data-pop-kind') === 'ma' && root.querySelector('.sel-panels').hidden === true);
    click(root.querySelector('[data-ma-preset="0.995"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    click(root.querySelector('[data-ma-preset="off"]'));

    click(root.querySelector('[data-g="B1"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);
    click(root.querySelector('.sel-fbar [data-panel="kdj"]'));
    click(root.querySelector('[data-kdj-preset="off"]'));
    click(root.querySelector('[data-act="panel-close"]'));
    assert.equal(visibleCodes(root).length, 5);
  });

  await test('6. 单针「长短期」单层摊平直选（非单针隐藏，单针含 80/30 预设、冲突提示与不限关闭）', async () => {
    assert.equal(root.querySelector('.sel-fbar [data-panel="pin"]'), null);
    click(root.querySelector('[data-g="单针"]'));
    const pinBtn = root.querySelector('.sel-fbar [data-panel="pin"]');
    assert.ok(pinBtn);
    click(pinBtn);
    assert.ok(root.querySelector('[data-filter-pop]').textContent.includes('黄金针内置长≥79/短≤30'));
    assert.equal(root.querySelector('.sel-panels').hidden, true);
    assert.equal(root.querySelector('[data-pin-preset="70,35"]'), null);
    click(root.querySelector('[data-pin-preset="80,30"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    click(root.querySelector('[data-pin-preset="off"]'));
    click(root.querySelector('[data-act="panel-close"]'));
    assert.equal(visibleCodes(root).length, 3);
    click(root.querySelector('[data-g="B1"]'));
  });

  await test('7. 流通市值托盘（≥40亿 快捷切换、自定义区间与缺值滤除）+ 股票池/类型/N型剔破/重置本组', async () => {
    click(root.querySelector('.sel-fbar [data-panel="mcap"]'));
    click(root.querySelector('[data-act="mcap-ge40"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);
    typeInput(root.querySelector('[data-mcap="min"]'), '50');
    typeInput(root.querySelector('[data-mcap="max"]'), '300');
    click(root.querySelector('[data-act="mcap-apply"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH']);
    click(root.querySelector('[data-mcap-preset="none"]'));

    click(root.querySelector('.sel-fbar [data-panel="pool"]'));
    setChecked(root.querySelector('[data-poolopt="chinext"]'), false);
    setChecked(root.querySelector('[data-poolopt="star"]'), false);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '600005.SH']);

    click(root.querySelector('.sel-fbar [data-panel="sig"]'));
    click(root.querySelector('[data-act="sig-none"]'));
    assert.deepEqual(visibleCodes(root), []);
    click(root.querySelector('.sel-fbar [data-act="reset-all"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '300003.SZ', '688004.SH', '600005.SH']);
  });

  await test('8. 收起抽屉后的活跃筛选标签 × 单项清除与 Escape 一键关闭所有浮层/托盘', async () => {
    click(root.querySelector('.sel-fbar [data-panel="grade"]'));
    click(root.querySelector('[data-grade-step="mlgrade:3"]'));
    click(root.querySelector('.sel-fbar [data-toggle="ntype"]'));
    click(root.querySelector('[data-act="toggle-fbar"]'));
    assert.equal(root.querySelector('[data-grade-pop]').hidden, true);
    assert.ok(root.querySelector('[data-clear-filter="mlgrade"]') && root.querySelector('[data-clear-filter="ntype"]'));
    click(root.querySelector('[data-clear-filter="mlgrade"]'));
    assert.equal(root.querySelector('[data-clear-filter="mlgrade"]'), null);
    assert.deepEqual(visibleCodes(root), ['600001.SH', '600002.SH', '688004.SH', '600005.SH']);
    click(root.querySelector('[data-clear-filter="ntype"]'));
    assert.equal(visibleCodes(root).length, 5);

    click(root.querySelector('[data-act="toggle-fbar"]'));
    click(root.querySelector('.sel-fbar [data-panel="grade"]'));
    click(root.querySelector('[data-act="period-menu"]'));
    assert.ok(document.querySelector('.sel-period-menu'));
    assert.equal(root.querySelector('[data-grade-pop]').hidden, true, '打开期次下拉应关闭等级浮层');
    document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    assert.equal(document.querySelector('.sel-period-menu'), null);
    assert.equal(root.querySelector('[data-grade-pop]').hidden, true);
    assert.equal(root.querySelector('.sel-panels').hidden, true);
  });

  await test('9. 盘中现算分裂按钮：▾ 浮层预设保存更新徽章 + 零 window.confirm 二次确认', async () => {
    const cfgBtn = root.querySelector('[data-act="live-menu"]'), liveBtn = root.querySelector('[data-act="live"]');
    click(cfgBtn);
    const menu = document.querySelector('.sel-menu');
    click(menu.querySelector('[data-mquick="core"]'));
    click(menu.querySelector('[data-mact="save"]'));
    assert.equal(liveBtn.textContent, '盘中现算 (4/7)');
    const runBefore = env.calls.post.filter((x) => x.path === '/api/shell/run-script').length;
    click(liveBtn);
    assert.equal(confirmCalls, 0);
    assert.equal(liveBtn.getAttribute('data-arm'), '1');
    click(liveBtn);
    await sleep(30);
    assert.equal(env.calls.post.filter((x) => x.path === '/api/shell/run-script').length, runBefore + 1);
  });

  await test('10. ETF 模式减法无搜索框 + 信号/成交额筛选 + 紧凑列表 11 列 vs 个股 14 列对齐', async () => {
    click(root.querySelector('[data-mode="etf"]'));
    await sleep(30);
    assert.equal(root.querySelector('[data-etf-search]'), null);
    assert.equal(root.querySelector('[data-act="period-menu"]').closest('.sel-pnav').hidden, true);
    assert.deepEqual(visibleCodes(root), ['510300.SH', '512480.SH', '159915.SZ']);
    click(root.querySelector('[data-etfsig="b1"]'));
    assert.deepEqual(visibleCodes(root), ['510300.SH']);
    click(root.querySelector('[data-etfsig=""]'));
    const minInp = root.querySelector('[data-etfmin]');
    minInp.focus(); typeInput(minInp, '5');
    assert.equal(document.activeElement, minInp);
    click(root.querySelector('[data-clear-etf="min"]'));

    click(root.querySelector('[data-viewmode="list"]'));
    assert.equal(root.querySelectorAll('.sel-head .h').length, 11);
    assert.equal(root.querySelector('.sel-r.is-etf').querySelectorAll('.c').length, 11);

    click(root.querySelector('[data-mode="stock"]'));
    const stockHeaders = Array.from(root.querySelectorAll('.sel-head .h')).map((h) => h.textContent);
    assert.equal(stockHeaders.length, 14);
    assert.ok(stockHeaders[4].includes('入选期/价') && stockHeaders[5].includes('入选至今'));
    assert.equal(root.querySelector('.sel-r').querySelectorAll('.c').length, 14);
    click(root.querySelector('[data-viewmode="card"]'));
  });

  await test('11. 选股池 ★ 二次点击入池/移出 + 历史选股池快照只读 + 偏好 300ms 防抖/回读/byGroup 滑块隔离', async () => {
    const starBtn = root.querySelector('[data-code="600001.SH"] [data-pool="600001.SH"]');
    click(starBtn); assert.equal(starBtn.getAttribute('data-arm'), '1'); click(starBtn);
    await sleep(30);
    assert.equal(root.querySelector('.sel-pool-btn .sel-cnt').textContent, '1');
    click(root.querySelector('[data-panel="poolview"]'));
    click(root.querySelector('[data-slot="2026-12-09"]'));
    await sleep(30);
    assert.equal(root.querySelector('.sel-plist [data-pool]'), null);
    click(root.querySelector('[data-slot="2026-12-10"]'));
    await sleep(30);
    const remBtn = root.querySelector('.sel-plist [data-pool="600001.SH"]');
    click(remBtn); click(remBtn);
    await sleep(30);
    assert.equal(root.querySelector('.sel-pool-btn .sel-cnt').textContent, '0');
    click(root.querySelector('[data-act="panel-close"]'));

    await sleep(380);
    const startPosts = env.calls.post.filter((x) => x.path === '/api/selection_prefs').length;
    click(root.querySelector('.sel-fbar [data-panel="grade"]'));
    click(root.querySelector('[data-grade-step="mlgrade:3"]'));
    click(root.querySelector('[data-grade-step="stkgrade:4"]'));
    assert.ok(root.querySelector('.sel-fbar [data-panel="grade"]').textContent.includes('主线≥A · 个股≥A'));
    await sleep(400);
    const prefPosts = env.calls.post.filter((x) => x.path === '/api/selection_prefs');
    assert.equal(prefPosts.length, startPosts + 1);
    assert.equal(prefPosts[prefPosts.length - 1].body.boardOn, false);
    assert.deepEqual(prefPosts[prefPosts.length - 1].body.hot, { on: false });
    assert.ok(root.querySelector('.sel-okbar').textContent.includes('回读一致'));

    click(root.querySelector('[data-g="单针"]'));
    assert.ok(root.querySelector('.sel-fbar [data-panel="grade"]').textContent.includes('等级'));
    click(root.querySelector('[data-g="B1"]'));
    assert.ok(root.querySelector('.sel-fbar [data-panel="grade"]').textContent.includes('主线≥A · 个股≥A'));

    env.setPrefsReadbackTamper((doc) => ({ ...doc, byGroup: {} }));
    click(root.querySelector('.sel-fbar [data-panel="grade"]'));
    click(root.querySelector('[data-grade-step="mlgrade:2"]'));
    await sleep(400);
    assert.ok(root.querySelector('.sel-err').textContent.includes('回读与提交不一致'));
    env.setPrefsReadbackTamper(null);

    env.setPrefsPostFail('HTTP 500: disk full');
    click(root.querySelector('[data-grade-step="mlgrade:0"]'));
    await sleep(400);
    assert.ok(root.querySelector('.sel-err').textContent.includes('保存筛选偏好失败：HTTP 500: disk full'));
    env.setPrefsPostFail(null);
    await card.unmount();
    assert.equal(card._sel, null);
  });

  await test('12. 多期历史展示 + 入选至今累计涨幅（红涨绿跌、缺价或停牌显 — 而非 0%、期次切换与排序）', async () => {
    window.localStorage.clear();
    const envHist = createMockEnv({ prefs: { byGroup: { '单针': { grades: ['S', 'A'], mlGrades: ['S'] } } } });
    await card.mount(root, { api: envHist.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });

    const pBtn = root.querySelector('[data-act="period-menu"]');
    assert.ok(pBtn.textContent.includes('2026-12-10 (最新)'));
    assert.equal(root.querySelector('[data-act="period-latest"]').hidden, true);
    const c1 = root.querySelector('.sel-bcard[data-code="600001.SH"]'), c2 = root.querySelector('.sel-bcard[data-code="600002.SH"]');
    const c3 = root.querySelector('.sel-bcard[data-code="300003.SZ"]'), c4 = root.querySelector('.sel-bcard[data-code="688004.SH"]');
    assert.equal(c1.querySelector('[data-k="entry_price"]').textContent.trim(), '10.00');
    assert.equal(c1.querySelector('[data-k="since_pct"] .up').textContent.trim(), '+5.00%');
    assert.equal(c2.querySelector('[data-k="since_pct"] .down').textContent.trim(), '-4.00%');
    assert.equal(c3.querySelector('[data-k="since_pct"]').textContent.trim(), '—');
    assert.equal(c4.querySelector('[data-k="since_pct"]').textContent.trim(), '—');

    click(root.querySelector('.sel-sortbar [data-sort="since_pct"]'));
    assert.deepEqual(visibleCodes(root).slice(0, 3), ['600001.SH', '600005.SH', '600002.SH']);

    click(pBtn);
    const pMenu = document.querySelector('.sel-period-menu');
    assert.equal(pMenu.querySelectorAll('[data-period-pick]').length, 3);
    click(pMenu.querySelector('[data-period-pick="2026-12-05"]'));
    await sleep(30);
    assert.ok(envHist.calls.get.includes('/api/selection?date=2026-12-05'));
    assert.ok(root.querySelector('[data-act="period-menu"]').textContent.includes('历史 · 2026-12-05'));
    assert.equal(root.querySelector('[data-act="period-latest"]').hidden, false);
    assert.equal(root.querySelector('[data-act="live"]').disabled, true);
    assert.ok(root.querySelector('.sel-warn').textContent.includes('当前正在浏览历史选股期次「2026-12-05」'));

    click(root.querySelector('[data-viewmode="list"]'));
    const r1 = root.querySelector('.sel-r[data-code="600001.SH"]'), rSusp = root.querySelector('.sel-r[data-code="300003.SZ"]');
    assert.equal(r1.querySelector('[data-k="entry_price"]').textContent.trim(), '8.40');
    assert.equal(r1.querySelector('[data-k="entry_date"]').textContent.trim(), '12-05');
    assert.equal(r1.querySelector('[data-k="since_pct"] .up').textContent.trim(), '+25.00%');
    assert.equal(rSusp.querySelector('[data-k="since_pct"]').textContent.trim(), '—');

    click(root.querySelector('[data-act="period-next"]'));
    await sleep(30);
    assert.ok(root.querySelector('[data-act="period-menu"]').textContent.includes('2026-12-08'));
    click(root.querySelector('[data-act="period-latest"]'));
    await sleep(30);
    assert.ok(root.querySelector('[data-act="period-menu"]').textContent.includes('2026-12-10 (最新)'));
    await card.unmount();
  });

  await test('13. SimReplay 时光机防剧透：回放态隐藏未来期次、自动截断未来期次与涨幅至回放日价格', async () => {
    window.localStorage.clear();
    let replayOn = false;
    window.__v2SimShell = { isReplay: () => replayOn, getState: () => ({ asOfDate: '2026-12-08' }) };
    const envRep = createMockEnv();
    envRep.setSelectionHandler((wantDate) => {
      if (!replayOn) {
        return { date: '2026-12-10', meta: { periods: [{ date: '2026-12-10' }, { date: '2026-12-08' }, { date: '2026-12-05' }], active_date: '2026-12-10', is_latest_period: true, price_cutoff: '2026-12-10', tracking: { '600001.SH': { entry_date: '2026-12-10', entry_price: 10.0, curr_price: 10.5, since_pct: 5.0 } } }, groups: [{ key: 'B1', name: 'B1', rows: [{ code: '600001.SH', code6: '600001', name: '龙头科技', zg_clean: true, pct: 2.5 }] }] };
      }
      const target = (!wantDate || wantDate > '2026-12-08') ? '2026-12-08' : wantDate;
      const ep = target === '2026-12-05' ? 8.4 : 9.0, cp = 9.24, sp = Math.round((cp / ep - 1) * 10000) / 100;
      return {
        date: target,
        meta: { periods: [{ date: '2026-12-10' }, { date: '2026-12-08' }, { date: '2026-12-05' }], active_date: target, is_latest_period: target === '2026-12-08', price_cutoff: '2026-12-08', tracking: { '600001.SH': { entry_date: target, entry_price: ep, curr_price: cp, since_pct: sp } } },
        groups: [{ key: 'B1', name: 'B1', rows: [{ code: '600001.SH', code6: '600001', name: '龙头科技', zg_clean: true, entry_date: target, entry_price: ep, curr_price: cp, since_pct: sp, pct: 1.1 }] }],
      };
    });
    try {
      await card.mount(root, { api: envRep.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
      replayOn = true;
      await card.onSimClockChange({ dateChanged: true, revealChanged: true });
      click(root.querySelector('[data-act="period-menu"]'));
      const picks = Array.from(document.querySelectorAll('.sel-period-menu [data-period-pick]')).map((el) => el.getAttribute('data-period-pick'));
      assert.deepEqual(picks, ['2026-12-08', '2026-12-05']);
      click(document.querySelector('[data-period-pick="2026-12-05"]'));
      await sleep(30);
      assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="since_pct"]').textContent.trim(), '+10.00%');
    } finally {
      delete window.__v2SimShell;
      await card.unmount();
    }
  });

  await test('14. 盘中实时轮询同步刷新现价与入选至今涨幅 + F6_RS_U40 标签', async () => {
    window.localStorage.clear();
    const envLive = createMockEnv({
      meta: { live_phase: 'intraday', live_asof: '2026-12-10 10:30:00', live_pct_applied: true, frozen_close: false },
      patchSelection: (d) => { d.groups[0].rows[0].rs_u40_20d = 6.4; d.groups[0].rows[0].rs_u40_ok = true; },
      quotesHandler: () => ({
        ok: true, asof: '2026-12-10 10:36:12', trade_date: '20261210', phase: 'intraday', frozen_close: false,
        quotes: { '600001.SH': { last: 11.0, pre: 10.0, pct: 10.0, pct_5m: 1.42, amount: 1e8, vol: 5000, vr: 2.35 } },
      }),
    });
    await card.mount(root, { api: envLive.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    await sleep(30);
    assert.ok(root.querySelector('.sel-stat').textContent.includes('盘中实时 10:36'));
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="pct"]').textContent.trim(), '+10.00');
    assert.equal(root.querySelector('[data-code="600001.SH"] [data-k="since_pct"]').textContent.trim(), '+10.00%');
    assert.ok(root.querySelector('[data-code="600001.SH"]').textContent.includes('跑赢 +6.4%'));
    await card.unmount();
  });

  await test('15. K线并列池全量透传、公式插槽切换、沿用昨收警示、完美图胶囊与海选三模式及 import 零副作用', async () => {
    assert.equal(importDomClean, true);
    window.localStorage.clear();
    let metaReady = false;
    const envAll = createMockEnv({
      meta: { mode: 'intraday', generated_at: '2026-12-19 14:30:00' },
      patchSelection: (d) => { d.mode = 'intraday'; d.groups = d.groups.map((g) => (g.key === '砖形图' ? { ...g, carried_from: '2026-12-18' } : g)); },
      hintsMap: { available: true, asof: '2026-12-10', map: { '601888': [0, 3, [['bad', '高位长阴出货']], [], '派发', 52.0, 'C', 40, 8, 'red'] } },
      pcMapHandler: () => ({ ok: true, asof: '2026-12-10', map: { '600001': ['B1', 88.4, 'S', 88.4, 20, 0, 86, 15, 1, 0.65] }, protos: {}, res: {} }),
      pcMetaHandler: () => (metaReady
        ? { ok: true, available: true, asof: '2026-12-10', mtime: 99, universe_scored: 5120, resonance_candidates: 1, strategy_counts: { B1: { S: 1, A: 1 } } }
        : { ok: true, available: false, reason: '未生成', refresh_script: 'perfect_chart_refresh' }),
      pcRowsHandler: () => ({ ok: true, rows: metaReady ? [
        { code6: '600001', ts_code: '600001.SH', name: '龙头科技', _view_strategy: 'B1', _view_score: 89.5, close: 10.5, pct_chg: 2.5, mcap_yi: 120 },
        { code6: '601888', ts_code: '601888.SH', name: '诱多庄股', _view_strategy: 'B1', _view_score: 86.4, close: 22.3, pct_chg: -3.2, mcap_yi: 35 },
      ] : [] }),
      trafficHandler: (p) => (p === '/api/panic' ? { panic: 74.5, state: '强势' } : (p === '/api/p/amv/regime' ? { state: '多' } : { market: { ratio: 0.64 } })),
    });
    await card.mount(root, { api: envAll.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    assert.equal(root.querySelector('.sel-bcard[data-open-kline]')._klineList.length, 5);
    assert.ok(root.querySelector('.sel-tabs [data-g="砖形图"]').textContent.includes('昨'));

    click(root.querySelector('[data-act="toggle-fbar"]'));
    click(root.querySelector('.sel-fbar [data-toggle="pconly"]'));
    assert.deepEqual(visibleCodes(root), ['600001.SH']);
    click(root.querySelector('.sel-fbar [data-toggle="pconly"]'));

    click(root.querySelector('[data-act="slot-menu"]'));
    click(document.body.querySelector('[data-slot-pick="public_classic"]'));
    await sleep(30);
    assert.ok(envAll.calls.get.includes('/api/selection?slot=public_classic'));

    click(root.querySelector('[data-mode="pc"]'));
    await sleep(30);
    setTimeout(() => { metaReady = true; }, 60);
    click(root.querySelector('.sel-empty-box [data-act="pc-refresh"]'));
    await sleep(1400);
    assert.ok(root.querySelector('.sel-rows [data-code="601888.SH"]').classList.contains('is-trap'));
    await card.unmount();
  });

  await test('16. T2A 合成层评分条 scaleX、Bento 容器列数阈值与 CSS Anchor 渐进增强 / JSDOM 回退双通路', async () => {
    const { computeGridCols } = await import(pathToFileURL(resolve(HERE, '..', 'frontend', 'cards.js')).href);
    assert.equal(computeGridCols({ clientWidth: 0 }), 3, 'JSDOM 零宽回退保持 3 列');
    assert.equal(computeGridCols({ clientWidth: 1320 }), 4, '超宽舞台升为 4 列');
    assert.equal(computeGridCols({ clientWidth: 1120 }), 3, '常规桌面保持 3 列');
    assert.equal(computeGridCols({ clientWidth: 860 }), 2, '打开右侧 400px AI 抽屉平滑折为 2 列');
    assert.equal(computeGridCols({ clientWidth: 540 }), 1, '窄分屏平滑折为 1 列');

    window.localStorage.clear();
    const envT2a = createMockEnv();
    await card.mount(root, { api: envT2a.api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
    const fill = root.querySelector('.sel-bcard[data-code="600001.SH"] .sel-score-fill');
    assert.ok(fill && fill.getAttribute('style').includes('transform:scaleX(') && !fill.style.width, '评分条必须采用合成层 scaleX');
    assert.ok(root.querySelector('.sel-tablewrap').classList.contains('is-card-view'));

    // JSDOM 默认无 CSS.supports('position-area: block-end')：回退走 placeGradePop / mountAnchoredMenu 坐标定位
    click(root.querySelector('[data-act="toggle-fbar"]'));
    click(root.querySelector('.sel-fbar [data-panel="grade"]'));
    const gPop = root.querySelector('[data-grade-pop]');
    assert.equal(gPop.hasAttribute('data-css-anchored'), false);
    assert.ok(gPop.style.left !== '' && gPop.style.top !== '');
    click(root.querySelector('[data-act="period-menu"]'));
    const pMenuFallback = document.querySelector('.sel-period-menu');
    assert.equal(pMenuFallback.hasAttribute('data-css-anchored'), false);
    assert.ok(pMenuFallback.style.left !== '' && pMenuFallback.style.top !== '');
    document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));

    // 模拟现代浏览器支持 CSS Anchor Positioning：验证属性挂载、无内联坐标覆盖、滑块重绘不丢锚点与关闭清理
    const prevCSS = globalThis.CSS;
    globalThis.CSS = { supports: (q) => String(q).includes('position-area') };
    try {
      click(root.querySelector('.sel-fbar [data-panel="grade"]'));
      assert.equal(gPop.getAttribute('data-css-anchored'), '1');
      assert.equal(gPop.style.left, '');
      assert.equal(gPop.style.top, '');
      assert.equal(root.querySelector('.sel-fbar [data-panel="grade"]').getAttribute('data-sel-anchor'), 'filter');
      typeInput(gPop.querySelector('input[data-grade-slider="mlgrade"]'), '3');
      assert.equal(root.querySelector('.sel-fbar [data-panel="grade"]').getAttribute('data-sel-anchor'), 'filter', '筛选栏重绘后仍保持原锚点属性');

      click(root.querySelector('[data-act="period-menu"]'));
      const pMenuAnchored = document.querySelector('.sel-period-menu');
      const pBtn = root.querySelector('[data-act="period-menu"]');
      assert.equal(pMenuAnchored.getAttribute('data-css-anchored'), '1');
      assert.equal(pBtn.getAttribute('data-sel-anchor'), 'menu');
      document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      assert.equal(pBtn.hasAttribute('data-sel-anchor'), false, '关闭菜单后自动清理锚点标记');
    } finally {
      if (prevCSS === undefined) delete globalThis.CSS; else globalThis.CSS = prevCSS;
      await card.unmount();
    }
  });
} finally {
  if (card._sel) await card.unmount();
  dom.window.close();
}

console.log('\nPASS ' + passed + '/' + passed + ' selection UI offline JSDOM tests');
