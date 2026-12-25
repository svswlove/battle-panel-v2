// 概念追踪卡片 · 现代主从视图、筛选搜索、K 线成分股池透传与零裸色离线单测（Node node:test + JSDOM）
// 跑法：node --test app/plugins/concept/tests/js/concept_frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PLUGIN_DIR = dirname(dirname(HERE));

// 1. 纯 Node 环境（无 document/window）直接 import 全部模块，验证 import 期零 DOM 副作用
assert.equal(typeof globalThis.document, 'undefined', 'import 前不应存在全局 document');

import { CONCEPT_CSS, CONCEPT_STYLE_ID, ensureConceptCss } from '../../frontend/css.js';
import {
  VIEWS,
  CONCEPT_HERO_TITLE,
  buildConceptStockPool,
  chainStatusMap,
  conceptKeyOf,
  countConceptTargets,
  filterPoolItems,
  heatInfo,
  isIndexCode,
  isPlayableStockCode,
  normalizeStockCode,
  resolveIncomingConceptArgs,
  splitWatchTitle,
} from '../../frontend/helpers.js';
import { masterListHtml, tabsHtml, toolbarHtml } from '../../frontend/list.js';
import {
  detailPaneHtml,
  resolveSelectedSlug,
  syncConceptKlineLists,
} from '../../frontend/detail.js';
import conceptMod from '../../frontend.js';

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* 向上查找 node_modules */ }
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

function sampleConceptIndex() {
  return {
    ok: true,
    updated: '2026-12-11',
    counts: { active: 2, watch: 2, chain: 3, archived: 1, hot: 1, warm: 1, cool: 0 },
    active: [
      {
        name: '物理AI',
        slug: '物理AI',
        stage: '主升浪·催化扩散',
        stage_short: '主升浪·催化扩散',
        heat: 'hot',
        logic: '具身智能+端侧算力',
        duration: '2-3年主线',
        updated: '2026-12-11',
        next_node: '人形量产定点落地',
        targets: ['索辰科技', '中大力德'],
        targets_detail: [
          { name: '索辰科技', code: '688507.SH' },
          { name: '中大力德', code: '002896.SZ' },
        ],
        sectors_list: [{ name: '机器人', code: '881167.TI', src: '精确' }],
      },
      {
        name: 'AI应用/数据要素',
        slug: 'AI应用数据要素',
        stage: '传闻点火·分歧验证',
        stage_short: '传闻点火·分歧验证',
        heat: 'warm',
        logic: '产业事实确认+政策驱动',
        duration: '结构性',
        updated: '2026-12-10',
        next_node: '数据集团订单披露',
        targets: ['三维天地', '未上市标'],
        targets_detail: [
          { name: '三维天地', code: '301159.SZ' },
          { name: '未上市标', code: '' },
        ],
        sectors_list: [{ name: 'AI应用', code: '886108.TI', src: '精确' }],
      },
    ],
    watch: [
      {
        name: '半导体设备/材料（11-27 转多→ 12-04 逆势）',
        sectors: '半导体设备 884229.TI / 半导体材料 884091.TI',
        codes: ['884229.TI', '884091.TI'],
        amv: '设备多、材料空（+0.00120 / -0.00045）',
        kind: 'bull',
        sectors_list: [
          { name: '半导体设备', code: '884229.TI' },
          { name: '半导体材料', code: '884091.TI' },
        ],
        deltas: [0.0012, -0.00045],
        question: '设备能否独立走出板块催化',
      },
      {
        name: '军工/军贸',
        sectors: '军工 884182.TI',
        codes: ['884182.TI'],
        amv: '空（-0.00210）',
        kind: 'bear',
        sectors_list: [{ name: '军工', code: '884182.TI' }],
        deltas: [-0.0021],
        question: '订单落地节奏待观察',
      },
    ],
    chain: [
      {
        name: '物理AI',
        up: '仿真软件（索辰科技）',
        mid: '核心执行器（绿的谐波/中大力德）',
        down: '整机集成（宇树科技）',
        up_detail: [
          { name: '仿真软件', code: '', kind: 'label', in_group: false },
          { name: '索辰科技', code: '688507.SH', kind: 'stock', in_group: true },
        ],
        mid_detail: [
          { name: '核心执行器', code: '', kind: 'label', in_group: false },
          { name: '绿的谐波', code: '688017.SH', kind: 'stock', in_group: true },
          { name: '中大力德', code: '002896.SZ', kind: 'stock', in_group: true },
        ],
        down_detail: [
          { name: '整机集成', code: '', kind: 'label', in_group: false },
          { name: '宇树科技', code: '688836.SH', kind: 'stock', in_group: true },
        ],
      },
      {
        name: 'AI应用/数据要素',
        up: '数据供给（海量数据）',
        mid: '治理软件（三维天地）',
        down: '政务云',
        up_detail: [{ name: '海量数据', code: '603138.SH', kind: 'stock', in_group: true }],
        mid_detail: [{ name: '三维天地', code: '301159.SZ', kind: 'stock', in_group: true }],
        down_detail: [{ name: '政务云', code: '', kind: 'label', in_group: false }],
      },
      {
        name: '国产DUV光刻机量产',
        up: '光学（茂莱光学）',
        mid: '整机（张江高科）',
        down: '晶圆',
        up_detail: [{ name: '茂莱光学', code: '688502.SH', kind: 'stock', in_group: true }],
        mid_detail: [{ name: '张江高科', code: '600895.SH', kind: 'stock', in_group: true }],
        down_detail: [{ name: '晶圆', code: '', kind: 'label', in_group: false }],
      },
    ],
    archived: [
      {
        name: '国产DUV光刻机量产',
        slug: '国产DUV光刻机量产',
        note: '12-11 复检：位置回吐，继续归档。',
      },
    ],
  };
}

test('import 期零 DOM 副作用且所有前端文件零裸色、单文件 <= 600 行', () => {
  assert.equal(ensureConceptCss(), false);
  assert.equal(CONCEPT_STYLE_ID, 'concept-card-css');
  assert.equal(conceptMod.cards[0].id, 'concept.main');
  assert.equal(conceptMod.cards[0].slot, 'main');
  assert.deepEqual(VIEWS.map((v) => v[0]), ['active', 'watch', 'chain', 'archived']);

  const jsFiles = [
    join(PLUGIN_DIR, 'frontend.js'),
    ...readdirSync(join(PLUGIN_DIR, 'frontend')).map((f) => join(PLUGIN_DIR, 'frontend', f)),
  ];
  for (const fp of jsFiles) {
    const src = readFileSync(fp, 'utf8');
    assert.ok(src.split(/\r?\n/).length <= 600, fp + ' 超过 600 行');
    assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(src), false, fp + ' 出现裸 hex');
    assert.equal(/rgba?\s*\(/i.test(src), false, fp + ' 出现裸 rgb/rgba');
  }
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(CONCEPT_CSS), false);
});

test('纯函数：代码归一化、热度分层、观察标题拆分、链位映射与成分股池构建', () => {
  assert.equal(normalizeStockCode('002896'), '002896.SZ');
  assert.equal(normalizeStockCode('688507'), '688507.SH');
  assert.equal(normalizeStockCode('920179'), '920179.BJ');
  assert.equal(isIndexCode('881167.TI'), true);
  assert.equal(isIndexCode('399418.SZ'), true);
  assert.equal(isPlayableStockCode('688507.SH'), true);
  assert.equal(isPlayableStockCode('399418.SZ'), false);

  const w = splitWatchTitle('半导体设备/材料（11-27 转多→ 12-04 逆势）');
  assert.equal(w.title, '半导体设备/材料');
  assert.ok(w.note.includes('11-27 转多'));

  const d = sampleConceptIndex();
  const hHot = heatInfo(d.active[0]);
  const hWarm = heatInfo(d.active[1]);
  assert.equal(hHot.heat, 'hot');
  assert.equal(hWarm.heat, 'warm');
  assert.ok(hHot.pct > hWarm.pct);

  // active 概念合并 targets_detail + 同名 chain 成分股并去重
  const pool = buildConceptStockPool('active', d.active[0], d);
  assert.deepEqual(
    pool.map((x) => x.code),
    ['688507.SH', '002896.SZ', '688017.SH', '688836.SH'],
  );
  const cnt = countConceptTargets('active', d.active[0], d);
  assert.equal(cnt.playable, 4);

  // chain 状态徽标：观察池先入、活跃覆盖
  const st = chainStatusMap(d);
  assert.equal(st.get('物理AI').cls, 'hot');

  // 检索与分级筛选
  assert.equal(filterPoolItems('active', d, { q: '绿的谐波' }).length, 1);
  assert.equal(filterPoolItems('active', d, { filter: 'hot' }).map((x) => x.name)[0], '物理AI');
  assert.equal(filterPoolItems('watch', d, { filter: 'bear' }).map((x) => x.name)[0], '军工/军贸');
  assert.equal(filterPoolItems('chain', d, { filter: 'stocked' }).length, 3);

  const html = masterListHtml({ view: 'active', data: d }, d.active, conceptKeyOf('active', d.active[0], 0));
  assert.ok(html.includes('pv-card') && html.includes('cp-heat-track') && html.includes('4 成分股'));
  assert.ok(html.includes('transform:scaleX(') && !html.includes('style="width:'), '热度条应使用合成层 scaleX 而非布局 width');
  assert.equal(CONCEPT_CSS.includes('scrollbar-color'), false, '概念页应直接继承全站 base_craft 滚动条');
  assert.ok(CONCEPT_CSS.includes('.cp-body{container-type:inline-size') && CONCEPT_CSS.includes('@container (max-width:960px)'));
  const detHtml = detailPaneHtml({ view: 'active', data: d }, d.active[0], { status: 'ok', html: '<p>正文</p>' });
  assert.ok(detHtml.includes('transform:scaleX('));
  assert.ok(detHtml.includes('多股并列看盘 (4)') && detHtml.includes('cp-md') && detHtml.includes('data-k="chain-flow"'));
  assert.ok(detHtml.indexOf('data-k="chain-flow"') < detHtml.indexOf('data-cpact="open-kline-pool"'), '产业链映射应置于成分股之前便于直达同屏浏览');
  assert.equal(CONCEPT_HERO_TITLE, '题材图谱 · 产业链追踪');
  assert.equal(resolveIncomingConceptArgs({ slug: 'AI应用数据要素' }, d).selectedKey, 'active:AI应用数据要素');
  assert.equal(resolveIncomingConceptArgs({ sectorCode: '886108.TI', sectorName: 'AI应用' }, d).selectedKey, 'active:AI应用数据要素');
  assert.equal(resolveIncomingConceptArgs({ slug: 'watch:半导体设备/材料' }, d).view, 'watch');
  assert.equal(resolveIncomingConceptArgs({ slug: '国产DUV光刻机量产' }, d).view, 'archived');
  assert.ok(tabsHtml({ view: 'active', data: d }).includes('data-cptab="watch"'));
  assert.ok(toolbarHtml({ view: 'active', filter: 'all', data: d }, d.active).includes('阶段光谱'));
  assert.equal(resolveSelectedSlug('chain', d.chain[2], d), '国产DUV光刻机量产');
});

test('JSDOM 全生命周期：主从联动、详情缓存、筛选搜索、四视图切换与 K 线池透传', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.getComputedStyle = dom.window.getComputedStyle;

  try {
    const idxData = sampleConceptIndex();
    const calls = [];
    let failNextSlug = '';
    const api = {
      async get(path) {
        calls.push(path);
        if (path === '/api/concept.json') return JSON.parse(JSON.stringify(idxData));
        if (path.startsWith('/api/concept.json?slug=')) {
          const slug = decodeURIComponent(path.split('slug=')[1] || '');
          if (failNextSlug === slug) {
            failNextSlug = '';
            const err = new Error('404 not found');
            err.status = 404;
            throw err;
          }
          return {
            ok: true,
            slug,
            html: '<h1>' + slug + '</h1><blockquote><p>跟踪摘要</p></blockquote>'
              + '<div class="md-table-wrap"><table><tr><th>标的</th></tr>'
              + '<tr><td><span class="k-name" data-open-kline="300296.SZ" data-open-name="利亚德">利亚德</span></td></tr>'
              + '</table></div>',
          };
        }
        throw new Error('unexpected GET ' + path);
      },
    };

    const host = document.getElementById('host');
    const card = conceptMod.cards[0];
    await card.mount(host, { api });
    await new Promise((r) => setTimeout(r, 20));

    assert.ok(document.getElementById(CONCEPT_STYLE_ID), '样式应已注入');
    assert.equal(calls[0], '/api/concept.json');
    assert.ok(calls.some((p) => p.includes(encodeURIComponent('物理AI'))), '默认选中首概念并加载详情');

    // 验证主从布局与首概念详情渲染
    const cards = host.querySelectorAll('.cp-mcard[data-cpselect]');
    assert.equal(cards.length, 2);
    assert.equal(cards[0].classList.contains('is-selected'), true);
    assert.ok(host.querySelector('.cp-detail .cp-md blockquote'), 'Markdown 引用块应已落地');

    // 验证详情区成分股迷你卡与 .cp-md 内 .k-name 全部挂上 _klineList（4 只去重股）
    const mini = host.querySelector('.cp-detail .cp-stk-mini[data-open-kline="688507.SH"]');
    assert.ok(mini && Array.isArray(mini._klineList));
    assert.deepEqual(mini._klineList.map((x) => x.code), ['688507.SH', '002896.SZ', '688017.SH', '688836.SH']);
    const mdKname = host.querySelector('.cp-detail .cp-md .k-name[data-open-kline="300296.SZ"]');
    assert.ok(mdKname && Array.isArray(mdKname._klineList));
    assert.equal(mdKname._klineList.length, 4);

    // 点选第二张概念卡上的股票芯片：不得切走当前选中概念
    const secondChip = cards[1].querySelector('[data-open-kline]');
    secondChip.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(cards[0].classList.contains('is-selected'), true, '点芯片不应切走主选概念');

    // 点击第二张概念卡：切换详情并加载第二份 概况.md；再切回第一张命中缓存不重拉
    const countBeforeSwitch = calls.length;
    cards[1].dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(cards[1].classList.contains('is-selected'), true);
    assert.ok(host.querySelector('.cp-detail').textContent.includes('三维天地'));
    assert.ok(host.querySelector('.cp-detail .cp-stk-mini.is-off'), '无代码标的显式不可点');
    const countAfterSecond = calls.length;
    assert.equal(countAfterSecond, countBeforeSwitch + 1);

    cards[0].dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(calls.length, countAfterSecond, '回点已缓存概念不应重复发请求');

    // 点击「多股并列看盘」按钮：派发 panel:open-kline 并透传全概念成分股池 + forceMode/forcePeriod
    let dispatchedDetail = null;
    const onOpenKline = (ev) => { dispatchedDetail = ev.detail; };
    document.addEventListener('panel:open-kline', onOpenKline);
    const poolBtn = host.querySelector('[data-cpact="open-kline-pool"]');
    assert.ok(poolBtn);
    poolBtn.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    document.removeEventListener('panel:open-kline', onOpenKline);
    assert.ok(dispatchedDetail);
    assert.equal(dispatchedDetail.code, '688507.SH');
    assert.deepEqual(dispatchedDetail.list.map((x) => x.code), ['688507.SH', '002896.SZ', '688017.SH', '688836.SH']);
    assert.equal(dispatchedDetail.forceMode, 'compare');
    assert.equal(dispatchedDetail.forcePeriod, 'd');

    // 布局切换：默认分栏 -> 网格模式（隐藏详情、全宽多列）-> 点芯片不退出网格 -> 点概念卡切回分栏并展开详情
    const wrapEl = host.querySelector('.cp-wb');
    const splitEl = host.querySelector('.cp-split');
    const detailEl = host.querySelector('.cp-detail');
    const btnSplit = host.querySelector('[data-cplayout="split"]');
    const btnGrid = host.querySelector('[data-cplayout="grid"]');
    assert.ok(btnSplit && btnGrid, '顶部应存在分栏/网格切换按钮');
    assert.equal(wrapEl.classList.contains('is-grid'), false);
    assert.equal(splitEl.classList.contains('is-grid'), false);
    assert.equal(detailEl.hidden, false);
    assert.equal(btnSplit.classList.contains('active'), true);
    assert.ok(CONCEPT_CSS.includes('repeat(auto-fill,minmax(300px,1fr))'));

    btnGrid.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    assert.equal(wrapEl.classList.contains('is-grid'), true);
    assert.equal(splitEl.classList.contains('is-grid'), true);
    assert.equal(detailEl.hidden, true);
    assert.equal(btnGrid.classList.contains('active'), true);
    assert.equal(btnGrid.getAttribute('aria-pressed'), 'true');
    assert.equal(btnSplit.classList.contains('active'), false);

    // 网格模式下点击成分股芯片：不得切回分栏
    const chipInGrid = cards[1].querySelector('[data-open-kline]');
    chipInGrid.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    assert.equal(wrapEl.classList.contains('is-grid'), true, '网格模式下点芯片不应退出网格');

    // 网格模式下点击第二张概念卡：切回分栏并定位展开其详情
    let scrolledOpts = null;
    cards[1].scrollIntoView = (opts) => { scrolledOpts = opts; };
    cards[1].dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(wrapEl.classList.contains('is-grid'), false);
    assert.equal(splitEl.classList.contains('is-grid'), false);
    assert.equal(detailEl.hidden, false);
    assert.equal(btnSplit.classList.contains('active'), true);
    assert.equal(cards[1].classList.contains('is-selected'), true);
    assert.ok(detailEl.textContent.includes('三维天地'));
    assert.deepEqual(scrolledOpts, { block: 'nearest', behavior: 'smooth' });

    // 再次进入网格后点击已选中的概念卡：同样应切回分栏
    btnGrid.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    assert.equal(wrapEl.classList.contains('is-grid'), true);
    cards[1].dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    assert.equal(wrapEl.classList.contains('is-grid'), false);
    assert.equal(detailEl.hidden, false);

    // 网格模式下切换至已归档标签：不主动拉取详情，直到切回分栏才展开
    btnGrid.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    const callsBeforeGridTab = calls.length;
    host.querySelector('[data-cptab="archived"]').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(calls.length, callsBeforeGridTab, '网格模式下切 tab 不应自动拉取详情');
    assert.equal(host.querySelectorAll('.cp-mcard').length, 1);
    host.querySelector('[data-cptab="active"]').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    btnSplit.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(wrapEl.classList.contains('is-grid'), false);

    // 搜索与筛选
    const input = host.querySelector('.cp-search input');
    input.value = '三维天地';
    input.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(host.querySelectorAll('.cp-mcard').length, 1);
    assert.ok(host.querySelector('.cp-mcard').textContent.includes('AI应用/数据要素'));

    // 搜无结果 → 显示空态 + 清空筛选按钮可用
    input.value = '不存在概念XYZ';
    input.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    assert.equal(host.querySelectorAll('.cp-mcard').length, 0);
    const clrBtn = host.querySelector('[data-cpact="clear-filter"]');
    assert.ok(clrBtn);
    clrBtn.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(host.querySelectorAll('.cp-mcard').length, 2);

    // 切换观察池 / 链位 / 已归档三视图
    host.querySelector('[data-cptab="watch"]').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(host.querySelector('.cp-detail').textContent.includes('设备能否独立走出板块催化'));
    assert.ok(host.querySelector('[data-open-amv="884229.TI"]'));

    host.querySelector('[data-cptab="chain"]').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(host.querySelector('.cp-flow'));

    // 归档视图：测试 404 后重试按钮恢复
    failNextSlug = '国产DUV光刻机量产';
    host.querySelector('[data-cptab="archived"]').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 20));
    const retryBtn = host.querySelector('[data-cpact="retry-detail"]');
    assert.ok(retryBtn, '详情 404 时应渲染重试按钮');
    retryBtn.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(host.querySelector('.cp-detail .cp-md').textContent.includes('国产DUV光刻机量产'));

    await card.unmount();
    assert.equal(card._cp, null);
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.CustomEvent;
    delete globalThis.getComputedStyle;
  }
});

test('JSDOM：总表缺失降级引导卡 + <2 结构化成分股时回退吸收 Markdown .k-name 入池', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.getComputedStyle = dom.window.getComputedStyle;

  try {
    const host = document.getElementById('host');
    const card = conceptMod.cards[0];

    // 1. 缺总表返回引导卡
    await card.mount(host, {
      api: {
        async get() {
          return { ok: false, error: '概念与催化总表.md 缺失', guide: '缺文件：概念与催化总表.md\n放这里：X\n怎么生成：Y' };
        },
      },
    });
    assert.ok(host.querySelector('.cp-guide'));
    await card.unmount();

    // 2. 结构化仅 1 只标的，但 概况.md 有 2 只 .k-name 时自动合并入 _klineList
    const sparse = {
      ok: true,
      updated: '2026-12-11',
      counts: { active: 1, watch: 0, chain: 0, archived: 0, hot: 1, warm: 0, cool: 0 },
      active: [{
        name: '稀疏概念',
        slug: '稀疏概念',
        heat: 'hot',
        stage_short: '主升',
        logic: '测试',
        duration: '1周',
        updated: '2026-12-11',
        next_node: '验证',
        targets: ['索辰科技'],
        targets_detail: [{ name: '索辰科技', code: '688507.SH' }],
        sectors_list: [],
      }],
      watch: [],
      chain: [],
      archived: [],
    };
    await card.mount(host, {
      api: {
        async get(path) {
          if (path === '/api/concept.json') return sparse;
          return {
            ok: true,
            slug: '稀疏概念',
            html: '<p><span class="k-name" data-open-kline="002896.SZ" data-open-name="中大力德">中大力德</span></p>',
          };
        },
      },
    });
    await new Promise((r) => setTimeout(r, 20));
    const syncInfo = syncConceptKlineLists(host, { view: 'active', data: sparse }, sparse.active, sparse.active[0]);
    assert.deepEqual(syncInfo.detailPool.map((x) => x.code), ['688507.SH', '002896.SZ']);
    const chip = host.querySelector('.cp-detail [data-open-kline="688507.SH"]');
    assert.deepEqual(chip._klineList.map((x) => x.code), ['688507.SH', '002896.SZ']);
    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.CustomEvent;
    delete globalThis.getComputedStyle;
  }
});

test('concept 卡片支持 ctx.card.args.slug 预选与 data-open-event 跳事件时间轴', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>');
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.getComputedStyle = dom.window.getComputedStyle;
  try {
    const idx = sampleConceptIndex();
    idx.active[1].event = { id: 'wuli_ai', name: '物理AI', status: '发酵中', last: '2026-12-11', days_ago: 1, node_count: 13 };
    idx.active[1].mainline = { code: '999002.TI', name: 'AI应用数据要素', grade: 'D', score: 24.2, amv_state: '空', asof: '2026-12-11' };
    const host = document.getElementById('host');
    const card = conceptMod.cards[0];
    const opened = [];
    document.addEventListener('panel:open-card', (e) => opened.push(e.detail));
    await card.mount(host, {
      card: { id: 'concept.main', args: { slug: 'AI应用数据要素' } },
      api: {
        async get(path) {
          if (path === '/api/concept.json') return idx;
          return { ok: true, slug: 'AI应用数据要素', html: '<p>正文</p>' };
        },
      },
    });
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(host.querySelector('.cp-det-title').textContent.includes('AI应用'), '应自动预选 args.slug 对应概念');
    assert.ok(host.querySelector('[data-k="scope"]').textContent.includes('题材图谱 · 产业链追踪'), '顶栏应常驻显示题材图谱消歧徽标');
    assert.ok(host.querySelector('[data-k="chain-flow"]'), '直达详情应渲染上游/中游/下游产业链映射');
    assert.ok(host.querySelector('[data-cpact="open-kline-pool"]'), '直达详情应就绪多股并列看盘按钮');
    const evBtn = host.querySelector('[data-open-event="wuli_ai"]');
    assert.ok(evBtn, '应渲染事件时间轴跳转按钮');
    evBtn.click();
    assert.equal(opened.length, 1);
    assert.deepEqual(opened[0], { cardId: 'event.main', args: { tab: 'timeline', eventId: 'wuli_ai' } });
    // 验证来自 sector 概念层按 sectorCode + sectorName 二次定位与来源提示
    card._cp.applyArgs({ slug: '机器人概念', sectorCode: '881167.TI', sectorName: '机器人概念', focusChain: true });
    assert.ok(host.querySelector('.cp-det-title').textContent.includes('物理AI'));
    assert.ok(host.querySelector('[data-k="jump-note"]').textContent.includes('机器人概念'));
    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.CustomEvent;
    delete globalThis.getComputedStyle;
  }
});
