// valuation 卡片 · 原生三页布局、零横向滚动成长池、大霄九维交叉印章、走廊与预期修正单测
// 跑法：node --test app/plugins/valuation/tests/js/valuation_frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PLUGIN_DIR = dirname(dirname(HERE));

// 1. 纯 Node（无 window / document）直接 import 全部模块，验证零 DOM 副作用
assert.equal(typeof globalThis.document, 'undefined', 'import 前不应存在全局 document');

import { STYLE_ID_CSS, VALUATION_CSS } from '../../frontend/css.js';
import {
  TABS,
  buildCorridorData,
  buildCoverageData,
  buildDaxiaoCrossMap,
  buildIndustryOpenDetail,
  computeDerived,
  describeArtifactStatus,
  filterAndSortPool,
  fmtAge,
  fmtSize,
  normalizeEvents,
  resolvePanelMode,
} from '../../frontend/helpers.js';
import { renderPoolPage } from '../../frontend/view_pool.js';
import { renderIndustryPage } from '../../frontend/view_industry.js';
import { renderRevisionPage } from '../../frontend/view_rev_news.js';
import valuationMod from '../../frontend.js';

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

function buildMockPayload() {
  return {
    generated: { date: '2026-12-14', time: '16:05:00', weekday: '周一' },
    meta: {
      report_period: '2026-09-30（2026年 三季报）',
      report_period_short: '2026三季报',
      quantile: { q: 0.2, threshold: 0.55, n_valid: 5, n_selected: 2 },
      peg_metrics: { n_triple: 5, spearman_1y_cagr: 0.92, consistent_n: 4, consistent_pct: 80.0, rank_tol: 2 },
      neutral: { overlap: { hit_n: 3, k: 5, hit_pct: 60.0 } },
      excluded: { st_delisted: 2, suspended: 1 },
      health: { 'ELTDX财务与F10摘要': '正常', 'ELTDX一致预期': '正常', 'ELTDX估值分位': '正常' },
      score: { ok: true, asof: '2026-12-14', universe: 5223, n_matched: 5, n_pool: 5 },
    },
    pool: [
      { code: '601138', name: '工业富联', industry: '消费电子', price: 24.5, change_pct: 1.5, pe_ttm: 13.8, pe_fwd: 11.2, g_pct: 32.0, cagr_fwd2y_pct: 28.0, peg: 0.35, peg_cagr: 0.40, peg_cons: 0.40, peg_consistent: true, ind_pct: 10, pe3y_pct: 20.0, mcap_yi: 4800, roe_pct: 21.2, np_yoy_pct: 48.0, eps_cur: 3.06, eps_min: 2.82, eps_max: 3.27, analyst_count: 16, data_ok: true, score_total: 82.4, score_grade: 'A' },
      { code: '002475', name: '立讯精密', industry: '消费电子', price: 38.2, change_pct: -0.6, pe_ttm: 19.4, pe_fwd: 14.5, g_pct: 30.0, cagr_fwd2y_pct: 25.0, peg: 0.48, peg_cagr: 0.58, peg_cons: 0.58, peg_consistent: true, ind_pct: 35, pe3y_pct: 13.6, mcap_yi: 2700, roe_pct: 18.5, np_yoy_pct: 22.0, eps_cur: 2.63, eps_min: 2.37, eps_max: 3.26, analyst_count: 12, data_ok: true, score_total: 74.1, score_grade: 'A' },
      { code: '002241', name: '歌尔股份', industry: '消费电子', price: 22.0, change_pct: 0.4, pe_ttm: 26.0, pe_fwd: 21.0, g_pct: 32.0, cagr_fwd2y_pct: 18.0, peg: 1.05, peg_cagr: 1.16, peg_cons: 1.16, peg_consistent: true, ind_pct: 70, pe3y_pct: 42.0, mcap_yi: 750, roe_pct: 9.2, np_yoy_pct: 15.0, eps_cur: 1.05, eps_min: 0.90, eps_max: 1.20, analyst_count: 8, data_ok: true, score_total: 61.2, score_grade: 'B' },
      { code: '300750', name: '宁德时代', industry: '电池', price: 207.8, change_pct: 0.8, pe_ttm: 11.0, pe_fwd: 10.7, g_pct: 19.8, cagr_fwd2y_pct: 19.9, peg: 0.54, peg_cagr: 0.54, peg_cons: 0.54, peg_consistent: true, ind_pct: 20, pe3y_pct: 0.7, mcap_yi: 9500, roe_pct: 16.7, np_yoy_pct: 31.6, eps_cur: 19.38, eps_min: 18.07, eps_max: 21.63, analyst_count: 30, data_ok: true, score_total: 88.0, score_grade: 'S' },
      { code: '600519', name: '贵州茅台', industry: '白酒', price: 1539.8, change_pct: -0.14, pe_ttm: 23.4, pe_fwd: 23.0, g_pct: 6.1, cagr_fwd2y_pct: 5.9, peg: 3.77, peg_cagr: 3.90, peg_cons: 3.90, peg_consistent: false, ind_pct: 60, pe3y_pct: 46.0, mcap_yi: 19248, roe_pct: 23.8, np_yoy_pct: 4.5, eps_cur: 66.99, eps_min: 65.0, eps_max: 70.0, analyst_count: 38, data_ok: true, score_total: 70.5, score_grade: 'A' },
    ],
    market: {
      idx: [{ name: '上证指数', price: 3632.58, chg: 0.1 }, { name: '创业板指', price: 2322.64, chg: 0.25 }],
      width: { up: 3743, down: 1673, strong_up: 51, strong_dn: 15, n: 5416 },
    },
    notices: [
      { code: '601138', name: '工业富联', title: '关于股份回购进展公告', date: '2026-12-12', typename: '回购', source: '上交所', url: 'https://example.com/a.pdf' },
    ],
    reports: [
      { code: '300750', name: '宁德时代', title: '换电战略加码深度点评', date: '2026-12-11', rating: '买入', analyst: '张三', source: '机构研报', url: '' },
    ],
    news: [
      { code: '601138', name: '工业富联', items: [{ title: 'AI 服务器出货持续放量', date: '2026-12-14 14:20', source: 'ELTDX资讯', url: '' }] },
    ],
    revision: {
      ok: true, latest: '2026-12-14', base_date: '2026-12-03', report_period: '2026-09-30（2026年 三季报）',
      dist: { n: 5, up: 3, flat: 1, down: 1, up_pct: 60.0, flat_pct: 20.0, down_pct: 20.0, median_pct: 1.25, move_thr_pct: 0.5 },
      industries: [{ industry: '消费电子', n: 3, median_pct: 2.1 }],
      up_top: [{ code: '601138', name: '工业富联', industry: '消费电子', eps_base: 2.95, eps_now: 3.06, chg_pct: 3.73, peg: 0.35 }],
      down_top: [{ code: '600519', name: '贵州茅台', industry: '白酒', eps_base: 68.0, eps_now: 66.99, chg_pct: -1.49, peg: 3.77 }],
      neutral: { n: 3, up: 2, flat: 1, down: 0, up_pct: 66.7, dist_matched: { n: 3, up: 2, flat: 1, down: 0, up_pct: 66.7 }, camouflage_n: 0, camouflage_list: [], revealed_n: 0, revealed_list: [] },
    },
  };
}

function buildMockDaxiaoLatest() {
  return {
    schema: 1,
    plugin: 'daxiao',
    branch3: {
      rows: [
        { code: '300750', name: '宁德时代', pe: 11.0, pb: 3.8, pe_pct: 1.2, div: 3.25, baby: '贴合婴儿底', zone: '婴儿底区' },
      ],
    },
    branch4: {
      dims: [
        { key: 'valuation', label: '估值历史分位', weight: 0.28 },
        { key: 'roe', label: 'ROE水平与稳定性', weight: 0.15 },
        { key: 'dividend', label: '分红综合水平', weight: 0.15 },
        { key: 'mine_risk', label: '财报排雷分', weight: 0.06 },
      ],
      rows: [
        {
          code: '601138.SH', name: '工业富联', score: 86.2, grade: '极品好股', action: '重点关注/逢低布局', partial: false,
          dims: { valuation: 88.0, roe: 91.5, dividend: 82.0, mine_risk: 95.0 },
          raw: { div: 3.62, pe: 13.8, pb: 3.1, roe: 21.2 },
        },
        {
          code: '600519', name: '贵州茅台', score: 78.6, grade: '优质好股', action: '持有观察/分批吸纳', partial: false,
          dims: { valuation: 75.0, roe: 96.0, dividend: 84.0, mine_risk: 98.0 },
          raw: { div: 3.45, pe: 23.4, pb: 8.2, roe: 23.8 },
        },
      ],
    },
  };
}

test('import 期零 DOM 副作用、3 Tab 收敛、单文件 <= 600 行、零裸色与零私自滚动条', () => {
  assert.equal(valuationMod.cards[0].id, 'valuation.main');
  assert.equal(TABS.length, 3);
  assert.deepEqual(TABS.map((t) => t.id), ['pool', 'industry', 'revision']);
  assert.deepEqual(TABS.map((t) => t.label), ['成长低估池', '行业估值走廊', '预期修正雷达']);
  assert.equal(typeof renderPoolPage, 'function');
  assert.equal(typeof renderIndustryPage, 'function');
  assert.equal(typeof renderRevisionPage, 'function');
  assert.ok(STYLE_ID_CSS && VALUATION_CSS.includes('.val-pool-tbl'));
  assert.equal(VALUATION_CSS.includes('.val-pool-wrap{max-height:'), false, '成长池不应设置内部 max-height 双滚动条');
  assert.ok(VALUATION_CSS.includes('.val-pool-wrap{overflow:visible;'), '成长池应使用单层自然展开布局');
  assert.ok(VALUATION_CSS.includes('.val-stage{flex:0 0 auto;min-height:0;overflow:visible;'), '外层滚动模式统一，不设内层滚动容器');
  assert.ok(
    VALUATION_CSS.indexOf('.val-root .val-tone-up{color:var(--up)}') > VALUATION_CSS.indexOf('.val-cell-sub{'),
    '.val-tone-up/down 必须位于 .val-cell-sub 之后且具更高优先级，确保现价涨跌红涨绿跌不被覆盖',
  );

  const files = [
    'frontend.js',
    'frontend/css.js',
    'frontend/helpers.js',
    'frontend/view_pool.js',
    'frontend/view_industry.js',
    'frontend/view_rev_news.js',
  ];
  for (const rel of files) {
    const src = readFileSync(join(PLUGIN_DIR, rel), 'utf8');
    const lines = src.split(/\r?\n/).length;
    assert.ok(lines <= 600, `${rel} 超出 600 行限制: ${lines}`);
    assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(src), false, `${rel} 含裸 hex 色值`);
    assert.equal(/\b(?:rgb|hsl)a?\s*\(/i.test(src), false, `${rel} 含 rgb/hsl 色值`);
    assert.equal(src.includes('::-webkit-scrollbar'), false, `${rel} 不得私自覆写滚动条`);
    assert.equal(/\.\.\/daxiao\b/.test(src), false, `${rel} 严禁跨插件源码 import`);
    assert.equal(/\bfetch\s*\(/.test(src), false, `${rel} 严禁裸 fetch`);
    assert.equal(/window\.confirm/.test(src), false, `${rel} 严禁 window.confirm`);
    for (const m of src.matchAll(/font-size\s*:\s*([0-9.]+)rem\b/g)) {
      assert.ok(Number(m[1]) >= 0.675, `${rel} 存在低于 0.675rem 的字号: ${m[1]}rem`);
    }
  }

  // T2D 契约：禁在 .val-root 加 container-type，必须在 .val-stage 开启；合成层 scaleX 取代 width 布局过渡；双通道降级齐全
  const rootRule = VALUATION_CSS.split('.val-root{')[1].split('}')[0];
  const stageRule = VALUATION_CSS.split('.val-stage{')[1].split('}')[0];
  assert.equal(rootRule.includes('container-type'), false, '严禁在 .val-root 上加 container-type（保护 fixed .val-modal-mask 与 .val-tip）');
  assert.ok(stageRule.includes('container-type:inline-size'), '.val-stage 必须开启 container-type:inline-size');
  assert.equal(/transition\s*:\s*width\b/.test(VALUATION_CSS), false, '严禁对 .val-mbar-fill / .val-hbar-fill 做 width 布局过渡');
  assert.ok(VALUATION_CSS.includes('transform-origin:left center') && VALUATION_CSS.includes('transition:transform var(--fx-base) var(--ease-out)'));
  for (const sel of ['.val-kpi', '.val-pill-stat', '.val-corr-dot', '.val-corr-row', '.val-pool-tbl tbody tr']) {
    assert.ok(VALUATION_CSS.includes(`html[data-userfx="off"] ${sel}`), `userfx=off 漏降级: ${sel}`);
    assert.ok(VALUATION_CSS.split('@media (prefers-reduced-motion:reduce)')[1].includes(sel), `prefers-reduced-motion 漏降级: ${sel}`);
  }
  assert.ok(VALUATION_CSS.split('.val-chip{')[1].split('}')[0].includes('var(--line-soft)'), '未激活 .val-chip 应使用 --line-soft 柔和描边');
  assert.ok(VALUATION_CSS.split('.val-rank{')[1].split('}')[0].includes('var(--line-soft)'), '中性 .val-rank 应使用 --line-soft 柔和描边');
  for (const cq of ['@container (max-width:1040px)', '@container (max-width:960px)', '@container (max-width:640px)', '.val-kpis,.val-rv-kpis', '.val-grid-2,.val-meta-cols', '.val-corr-axis,.val-corr-row']) {
    assert.ok(VALUATION_CSS.includes(cq), `@container 缺少自适应规则: ${cq}`);
  }
});

test('纯计算辅助函数：新鲜度、筛选排序、走廊统计与大霄九维交叉映射', () => {
  assert.equal(fmtSize(512 * 1024), '512 KB');
  assert.equal(fmtAge(7200), '2 小时前');
  assert.equal(describeArtifactStatus({ available: true, stale: false, mtime_text: '2026-12-14 16:05', size: 240000, age_seconds: 1200 }).state, 'fresh');
  assert.equal(describeArtifactStatus({ available: true, stale: true, mtime_text: '2026-12-03 15:55', size: 240000, age_seconds: 90000 }).state, 'stale');
  assert.equal(resolvePanelMode('light', ''), 'light');
  assert.deepEqual(buildIndustryOpenDetail({ name: '消费电子' }), { pluginId: 'sector', args: { industry: '消费电子' } });

  const dxMap = buildDaxiaoCrossMap(buildMockDaxiaoLatest());
  assert.equal(dxMap['601138'].badge, '大霄 86分 · 极品');
  assert.equal(dxMap['600519'].badge, '大霄 79分 · 优质');
  assert.ok(dxMap['601138'].tipHtml.includes('估值历史分位') && dxMap['601138'].tipHtml.includes('88.0'));
  assert.equal(dxMap['300750'].badge, '大霄好股 · 息3.3%');
  assert.deepEqual(buildDaxiaoCrossMap(null), {});
  assert.deepEqual(buildDaxiaoCrossMap({ ok: false }), {});

  const payload = buildMockPayload();
  const derived = computeDerived(payload, null, dxMap);
  assert.equal(derived.pool.length, 5);
  assert.equal(derived.dxHitCount, 3);
  assert.equal(derived.ok.length, 3);
  const onlyLow = filterAndSortPool(derived, { search: '', quickFilter: 'lt1', sortKey: 'peg', sortAsc: true });
  assert.deepEqual(onlyLow.map((r) => r.code), ['601138', '002475', '300750']);
  const crossOnly = filterAndSortPool(derived, { search: '', quickFilter: 'daxiao', sortKey: 'peg', sortAsc: true });
  assert.deepEqual(crossOnly.map((r) => r.code), ['601138', '300750', '600519']);

  const corr = buildCorridorData(derived.valid, 3, 'med');
  assert.equal(corr.rows.length, 1);
  assert.equal(corr.rows[0].industry, '消费电子');

  const cov = buildCoverageData(derived.pool, payload.meta);
  assert.equal(cov.total, 5);

  const ev = normalizeEvents(payload);
  assert.equal(ev.counts.all, 3);
});

test('JSDOM：原生三页切换、大霄交叉微标与九维悬停摘要、404 静默降级、外层滚动对齐', async () => {
  const { JSDOM } = loadJsdom();
  const hostDom = new JSDOM(
    '<!doctype html><html data-theme="dark" data-theme-base="dark"><head></head><body><div id="stage" style="padding:12px 16px"><div id="host"></div></div></body></html>',
    { url: 'http://127.0.0.1:8810/' },
  );

  globalThis.window = hostDom.window;
  globalThis.document = hostDom.window.document;
  globalThis.getComputedStyle = hostDom.window.getComputedStyle.bind(hostDom.window);
  globalThis.CustomEvent = hostDom.window.CustomEvent;
  globalThis.MouseEvent = hostDom.window.MouseEvent;

  try {
    const payload = buildMockPayload();
    const postCalls = [];
    let dxShould404 = false;
    const api = {
      get(path) {
        if (path === '/meta') {
          return Promise.resolve({
            ok: true, available: true, file: 'peg_dashboard.html', dir: 'peg/output',
            mtime: 1797250000, mtime_text: '2026-12-14 16:05', size: 220000,
            age_seconds: 600, stale: false, url: '/api/p/valuation/view',
            data_url: '/api/p/valuation/data', refresh_script: 'valuation_refresh',
          });
        }
        if (path === '/data') {
          return Promise.resolve({ ok: true, source: 'peg_latest.json', data: payload });
        }
        if (path === '/api/p/daxiao/latest') {
          return dxShould404 ? Promise.reject(Object.assign(new Error('404 Not Found'), { status: 404 })) : Promise.resolve(buildMockDaxiaoLatest());
        }
        return Promise.reject(new Error('unexpected GET ' + path));
      },
      post(path, body) {
        postCalls.push({ path, body });
        return Promise.resolve({ ok: true });
      },
    };

    const card = valuationMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, { api });

    // 1. 顶部工具条与 3 页 Tab 就绪，无事件资讯 Tab，无内层锁高
    assert.equal(host.querySelector('iframe'), null);
    assert.equal(host.querySelectorAll('.val-tab').length, 3);
    assert.equal(host.querySelector('.val-tab[data-val-tab="news"]'), null, '重复的事件资讯 Tab 已摘除');
    assert.equal(host.querySelector('.val-root').style.height, '', '外层滚动统一，不应给 val-root 锁死内层固定高度');
    assert.ok(host.querySelector('.val-fresh-pill').textContent.includes('产物新鲜'));

    // 2. Page 1：10 列紧凑成长池 + 大霄交叉印章与悬停九维摘要
    const ths = host.querySelectorAll('#poolTable thead th');
    assert.equal(ths.length, 10, '成长池应为 10 列紧凑表');
    assert.equal(host.querySelectorAll('#poolTable tbody tr[data-code]').length, 5);
    const mtNameCell = host.querySelector('#poolTable tbody tr[data-code="600519"] td:nth-child(2) .val-cell-main');
    assert.ok(mtNameCell && mtNameCell.textContent.includes('防御溢价'), '第一页个股名后应展示防御溢价标签');
    const geNameCell = host.querySelector('#poolTable tbody tr[data-code="002241"] td:nth-child(2) .val-cell-main');
    assert.ok(geNameCell && geNameCell.textContent.includes('陡峭'), '第一页个股名后应展示陡峭风险标签');

    const dxBadge601138 = host.querySelector('#poolTable tbody tr[data-code="601138"] [data-dx-cross="601138"]');
    assert.ok(dxBadge601138 && dxBadge601138.textContent.includes('大霄 86分 · 极品'), '命中大霄九维标的应贴 [大霄 86分 · 极品] 微标');
    dxBadge601138.dispatchEvent(new MouseEvent('mouseover', { bubbles: true, clientX: 80, clientY: 80 }));
    const tipEl = host.querySelector('.val-tip');
    assert.equal(tipEl.style.display, 'block');
    assert.ok(tipEl.innerHTML.includes('大霄九维 86.2 分') && tipEl.innerHTML.includes('估值历史分位'), '悬停大霄微标应展示九维拆解摘要');

    // 现价涨跌维持红涨绿跌
    const upPx = host.querySelector('#poolTable tbody tr[data-code="601138"] td:nth-child(3)');
    assert.ok(upPx.querySelector('.val-cell-main.val-tone-up') && upPx.querySelector('.val-cell-sub.val-tone-up'));
    const dnPx = host.querySelector('#poolTable tbody tr[data-code="002475"] td:nth-child(3)');
    assert.ok(dnPx.querySelector('.val-cell-main.val-tone-down') && dnPx.querySelector('.val-cell-sub.val-tone-down'));

    // 散点图连续点击钉住多个标的 + 再次点击取消单个钉住
    const clickDot = (code) => {
      const circle = host.querySelector(`#valScatterBox svg circle[data-code="${code}"]`);
      assert.ok(circle, `散点图应存在 ${code} 圆点`);
      circle.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    };
    const pinnedLabels = () => Array.from(host.querySelectorAll('#valScatterBox svg text')).map((n) => n.textContent);
    clickDot('601138');
    clickDot('002475');
    clickDot('300750');
    assert.ok(pinnedLabels().includes('工业富联') && pinnedLabels().includes('立讯精密') && pinnedLabels().includes('宁德时代'));
    clickDot('601138');
    assert.equal(pinnedLabels().includes('工业富联'), false);

    const klineEvents = [];
    const cardEvents = [];
    document.addEventListener('panel:open-kline', (ev) => klineEvents.push(ev.detail));
    document.addEventListener('panel:open-card', (ev) => cardEvents.push(ev.detail));

    host.querySelector('#poolTable button[data-open-kline="601138"]').click();
    assert.equal(klineEvents.length, 1);
    assert.equal(klineEvents[0].code, '601138');
    assert.equal(klineEvents[0].list.length, 5);

    host.querySelector('#poolTable button[data-open-industry="消费电子"]').click();
    assert.deepEqual(cardEvents, [{ pluginId: 'sector', args: { industry: '消费电子' } }]);

    // 3. Page 2：切到「行业估值走廊」并校验合成层 scaleX 条形填充与 fixed 层脱离 .val-stage
    assert.ok(host.querySelector('#poolTable .val-mbar-fill')?.getAttribute('style')?.includes('scaleX('), '.val-mbar-fill 应输出 transform:scaleX');
    assert.equal(host.querySelector('.val-stage').contains(host.querySelector('.val-tip')), false, '.val-tip 不得位于 .val-stage 容器内');
    assert.equal(host.querySelector('.val-stage').contains(host.querySelector('.val-modal-mask')), false, '.val-modal-mask 不得位于 .val-stage 容器内');
    host.querySelector('.val-tab[data-val-tab="industry"]').click();
    assert.ok(host.querySelector('.val-corr-row'), '行业估值走廊必须渲染原生行');
    assert.ok(host.querySelector('.val-hbar-fill')?.getAttribute('style')?.includes('scaleX('), '.val-hbar-fill 应输出 transform:scaleX');

    // 4. Page 3：切到「预期修正雷达」
    host.querySelector('.val-tab[data-val-tab="revision"]').click();
    assert.equal(host.querySelector('#poolTable'), null, '切到预期修正后旧视图必须卸载');
    assert.ok(host.querySelector('.val-rv-kpis'), '预期修正 KPI 必须渲染');
    assert.ok(host.querySelector('.val-view-host button[data-open-kline="601138"]'), '预期修正个股必须可点开 K 线');

    // 5. 大霄接口 404 时静默降级，不报错不阻塞成长池
    dxShould404 = true;
    host.querySelector('.val-tab[data-val-tab="pool"]').click();
    host.querySelector('.val-reload').click();
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(host.querySelectorAll('#poolTable tbody tr[data-code]').length, 5);
    assert.equal(host.querySelectorAll('[data-dx-cross]').length, 0, '404 时应静默降级不渲染交叉微标');

    // 6. 刷新按钮走 core /api/shell/run-script
    host.querySelector('.val-refresh').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(postCalls.length, 1);
    assert.equal(postCalls[0].path, '/api/shell/run-script');
    assert.deepEqual(postCalls[0].body, { name: 'valuation_refresh' });

    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.getComputedStyle;
    delete globalThis.CustomEvent;
    delete globalThis.MouseEvent;
  }
});
