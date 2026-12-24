// sector -> concept 语义消歧、概念徽标（data-sec-concept）与产业链直达离线 JSDOM 单测
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* climb */ }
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

const {
  ensureConceptMap,
  syncConceptCatalog,
  conceptMatchesFor,
  conceptBadgesHtml,
  resetConceptMapForTest,
} = await import('../../frontend/detail_render.js');
const { buildCardDom, renderDir, onSearch, renderMain } = await import('../../frontend/board_ui.js');
const { createCompute } = await import('../../frontend/compute.js');
const conceptMod = (await import('../../../concept/frontend.js')).default;

function sampleConceptApiDoc() {
  return {
    ok: true,
    updated: '2026-12-18',
    counts: { active: 2, watch: 2, chain: 3, archived: 1, hot: 1, warm: 1, cool: 0 },
    active: [
      {
        name: '薄膜铌酸锂/TFLN',
        slug: '薄膜铌酸锂TFLN',
        stage_short: '跟涨反弹',
        heat: 'warm',
        targets_detail: [{ name: '光库科技', code: '300620.SZ' }],
        sectors_list: [{ name: 'CPO概念', code: '886033.TI', src: '主参照' }],
      },
      {
        name: '光通信/硅光/CPO',
        slug: '光通信CPO',
        stage_short: '订单点火',
        heat: 'hot',
        targets_detail: [
          { name: '中际旭创', code: '300308.SZ' },
          { name: '新易盛', code: '300502.SZ' },
        ],
        sectors_list: [{ name: 'CPO概念', code: '886033.TI', src: '主参照' }],
      },
    ],
    watch: [
      {
        name: '国产算力（昇腾/欧拉/鲲鹏/信创）（11-27 新增候选）',
        sectors: '华为昇腾 886058 / 信创 886013（CONCEPT）',
        codes: [],
        sectors_list: [{ name: '华为昇腾 886058', code: '' }],
        kind: 'na',
        question: '等 4 板 + 份额转正再拆',
      },
    ],
    chain: [
      {
        name: '光通信/硅光/CPO',
        up: '光芯片（源杰科技）',
        mid: '光模块（中际旭创/新易盛）',
        down: 'AI算力集群',
        up_detail: [{ name: '源杰科技', code: '688498.SH', kind: 'stock', in_group: true }],
        mid_detail: [
          { name: '中际旭创', code: '300308.SZ', kind: 'stock', in_group: true },
          { name: '新易盛', code: '300502.SZ', kind: 'stock', in_group: true },
        ],
        down_detail: [{ name: 'AI算力集群', code: '', kind: 'label', in_group: false }],
      },
      {
        name: '薄膜铌酸锂/TFLN',
        up: '铌酸锂晶圆（福晶科技）',
        mid: '调制器（光库科技）',
        down: '高速光模块',
        up_detail: [{ name: '福晶科技', code: '002222.SZ', kind: 'stock', in_group: true }],
        mid_detail: [{ name: '光库科技', code: '300620.SZ', kind: 'stock', in_group: true }],
        down_detail: [],
      },
      {
        name: '固态电池',
        up: '固态电解质（东方锆业/上海洗霸）',
        mid: '电芯制造（宁德时代/国轩高科）',
        down: '新能源车/eVTOL',
        up_detail: [
          { name: '东方锆业', code: '002167.SZ', kind: 'stock', in_group: true },
          { name: '上海洗霸', code: '603200.SH', kind: 'stock', in_group: true },
        ],
        mid_detail: [
          { name: '宁德时代', code: '300750.SZ', kind: 'stock', in_group: true },
          { name: '国轩高科', code: '002074.SZ', kind: 'stock', in_group: true },
        ],
        down_detail: [],
      },
    ],
    archived: [
      {
        name: '固态电池',
        slug: '固态电池',
        note: '催化结束 + 公司级证伪',
      },
    ],
    sector_map: { codes: { '886033.TI': '光通信/硅光/CPO' }, names: ['光通信/硅光/CPO'] },
  };
}

test('detail_render 概念徽标映射：支持同名概念排序优选、归档链位无 mainline 补齐与无后缀观察池代码', async () => {
  resetConceptMapForTest();
  const catalog = {
    l2: [],
    l3: [],
    concept: [
      { code: '886033.TI', name: 'CPO概念', level: 'CONCEPT', l1: '题材' },
      { code: '886032.TI', name: '固态电池', level: 'CONCEPT', l1: '题材' },
      { code: '886058.TI', name: '华为昇腾', level: 'CONCEPT', l1: '题材' },
    ],
  };
  const api = {
    async get(p) {
      if (p === '/api/concept.json') return sampleConceptApiDoc();
      if (p === '/catalog') return catalog;
      return null;
    },
  };
  syncConceptCatalog(catalog);
  await ensureConceptMap(api);

  // 1. 886033.TI 同时关联 TFLN 与 CPO，但板块名为 CPO概念，应将 光通信/硅光/CPO 排首位
  const cpoHits = conceptMatchesFor('886033.TI', 'CPO概念');
  assert.equal(cpoHits[0].slug, '光通信CPO');
  assert.equal(cpoHits[0].hasChain, true);
  const badgeHtml = conceptBadgesHtml('886033.TI');
  assert.ok(badgeHtml.includes('data-sec-concept="光通信CPO"'));
  assert.ok(badgeHtml.includes('题材图谱：光通信/硅光/CPO · 订单点火 · 产业链 ›'));

  // 2. 已归档固态电池（无 mainline.code）通过目录名精确映射并带产业链标记
  const solidHits = conceptMatchesFor('886032.TI');
  assert.equal(solidHits[0].slug, '固态电池');
  assert.equal(solidHits[0].hasChain, true);

  // 3. 观察池无 .TI 后缀代码（886058）自动归一到 886058.TI
  const watchHits = conceptMatchesFor('886058.TI');
  assert.equal(watchHits[0].slug, 'watch:国产算力');
});

test('board_ui 概念层消歧入口、热门概念行内直达与 concept.main 产业链+多股并列端到端闭环', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="sec-host"></div><div id="cp-host"></div></body></html>');
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.Node = dom.window.Node;
  globalThis.HTMLElement = dom.window.HTMLElement;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.getComputedStyle = dom.window.getComputedStyle;

  try {
    resetConceptMapForTest();
    const conceptDoc = sampleConceptApiDoc();
    const catalog = {
      l2: [],
      l3: [],
      concept: [
        { code: '886033.TI', name: 'CPO概念', level: 'CONCEPT', l1: '题材', exclude: false, n_members: 42 },
        { code: '886032.TI', name: '固态电池', level: 'CONCEPT', l1: '题材', exclude: false, n_members: 55 },
        { code: '885999.TI', name: '未建档概念', level: 'CONCEPT', l1: '风格', exclude: false, n_members: 18 },
      ],
    };
    const dates = Array.from({ length: 10 }, (_, i) => `2026-12-0${i + 1}`.slice(0, 10));
    const codes = ['886033.TI', '886032.TI', '885999.TI'];
    const rankRecent = {
      dates,
      codes,
      total: dates.map(() => 1e12),
      weight: dates.map((_, di) => [1e6 + di * 5000, 9e5 + di * 2000, 8e5 - di * 3000]),
    };
    const api = {
      async get(p) {
        if (p === '/api/concept.json') return JSON.parse(JSON.stringify(conceptDoc));
        if (p.startsWith('/api/concept.json?slug=')) {
          const slug = decodeURIComponent(p.split('slug=')[1] || '');
          return { ok: true, slug, html: `<p>${slug} 跟踪正文</p>` };
        }
        if (p === '/catalog') return catalog;
        return null;
      },
    };
    await ensureConceptMap(api);
    syncConceptCatalog(catalog);

    const detailOpened = [];
    const cardEvents = [];
    document.addEventListener('panel:open-card', (ev) => cardEvents.push(ev.detail));

    const c = {
      host: document.getElementById('sec-host'),
      ctx: { api },
      destroyed: false,
      view: 'table',
      level: 'CONCEPT',
      winN: 3,
      dayA: 6,
      dayB: 9,
      drillL1: null,
      sortKey: 'd',
      sortDir: -1,
      flowMap: {},
      flowMeta: null,
      mainline: { available: false },
      catalog,
      rankRecent,
      _hasL1() { return this.level === 'CONCEPT'; },
      _catKey() { return 'concept'; },
      _effectiveWin() { return 3; },
      _paintControls() {},
      _paintStFilter() {},
      _setStatus() {},
      _onSort() {},
      _tipShow() {},
      _tipHide() {},
      _openDetail(code, name, lv) { detailOpened.push({ code, name, lv }); },
      _buildCompute() {
        return createCompute({
          catalog: this.catalog, rankRecent: this.rankRecent, level: 'CONCEPT',
          sortKey: 'd', winN: 3, drillL1: null, flowMap: {}, divMap: {}, dayB: 9,
        });
      },
      _renderDir() { renderDir(this); },
      _render() { renderMain(this); },
    };

    buildCardDom(c);
    renderDir(c);
    renderMain(c);

    // 1. 概念层目录栏显示消歧提示与「题材图谱 · 产业链追踪 ›」总入口
    assert.ok(c.l1Dir.textContent.includes('同花顺概念资金异动榜'));
    const allJumpBtn = c.l1Dir.querySelector('[data-sec-concept="__all__"]');
    assert.ok(allJumpBtn && allJumpBtn.textContent.includes('题材图谱 · 产业链追踪'));

    // 2. 热门概念行（886033.TI CPO概念）渲染行内「图谱 ›」直达胶囊，点击不误触板块详情弹窗
    const cpoRowJump = c.body.querySelector('li.row[data-code="886033.TI"] [data-sec-concept="光通信CPO"]');
    assert.ok(cpoRowJump, 'CPO概念行内应挂载直达题材图谱胶囊');
    cpoRowJump.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    assert.equal(detailOpened.length, 0, '点击行内图谱胶囊不应误开 sector 详情弹窗');
    assert.equal(cardEvents.length, 1);
    assert.equal(cardEvents[0].cardId, 'concept.main');
    assert.equal(cardEvents[0].args.slug, '光通信CPO');
    assert.equal(cardEvents[0].args.sectorCode, '886033.TI');

    // 3. 搜索下拉命中已建档概念（固态电池）同样支持一键直达题材图谱
    c.searchInput.value = '固态';
    onSearch(c);
    const sdJump = c.searchDrop.querySelector('.sd-item[data-code="886032.TI"] [data-sec-concept="固态电池"]');
    assert.ok(sdJump, '搜索下拉应显示图谱直达胶囊');
    sdJump.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
    assert.equal(detailOpened.length, 0);
    assert.equal(cardEvents.length, 2);
    assert.equal(cardEvents[1].args.slug, '固态电池');

    // 4. 端到端闭环：把 sector 派发的 args 直接喂给 concept.main，自动定位「上游/中游/下游产业链映射 + 多股并列看盘」
    const cpHost = document.getElementById('cp-host');
    const cpCard = conceptMod.cards[0];
    await cpCard.mount(cpHost, { api, card: { id: 'concept.main', args: cardEvents[0].args } });
    await new Promise((r) => setTimeout(r, 20));

    assert.ok(cpHost.querySelector('.cp-det-title').textContent.includes('光通信/硅光/CPO'));
    const chainSec = cpHost.querySelector('[data-k="chain-flow"]');
    assert.ok(chainSec, '应渲染产业链映射区块');
    assert.ok(chainSec.textContent.includes('上游') && chainSec.textContent.includes('中游 · 本环节') && chainSec.textContent.includes('下游'));

    let klineEvent = null;
    document.addEventListener('panel:open-kline', (ev) => { klineEvent = ev.detail; }, { once: true });
    const cmpBtn = cpHost.querySelector('[data-cpact="open-kline-pool"]');
    assert.ok(cmpBtn && cmpBtn.textContent.includes('多股并列看盘 (3)'), '应合并核心标的与产业链上下游共 3 只股票');
    cmpBtn.click();
    assert.ok(klineEvent);
    assert.equal(klineEvent.forceMode, 'compare');
    assert.deepEqual(klineEvent.list.map((s) => s.code), ['300308.SZ', '300502.SZ', '688498.SH']);

    await cpCard.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.Node;
    delete globalThis.HTMLElement;
    delete globalThis.CustomEvent;
    delete globalThis.getComputedStyle;
  }
});
