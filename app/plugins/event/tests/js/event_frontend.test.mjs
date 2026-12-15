// event 双模工作台 · 模块化与交互契约离线单测（Node node:test + JSDOM）
// 跑法：node --test app/plugins/event/tests/js/event_frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));

// 1. 纯 Node（无 document/window）直接 import 全部模块，验证 import 期零 DOM 副作用
assert.equal(typeof globalThis.document, 'undefined', 'import 前不应存在全局 document');

import { EVENT_CSS, EVENT_STYLE_ID, ensureEventCss } from '../../frontend/css.js';
import {
  agoText,
  buildNewsListPath,
  buildNewsMetaPath,
  cleanNewsContent,
  countTimelineStatuses,
  filterTimelineEvents,
  gapText,
  isPlayableCode,
  normalizeStockCode,
  safeUrl,
  spanText,
} from '../../frontend/helpers.js';
import {
  AUTO_REFRESH_MS,
  NEWS_VIEWS,
  newsCardHtml,
  newsChipsHtml,
  newsFeedHtml,
  newsModalHtml,
  newsTopBarHtml,
} from '../../frontend/news_view.js';
import {
  SCHEDULE_LIMITS,
  clampScheduleDraft,
  formatIntervalShort,
  schedulePopoverHtml,
} from '../../frontend/schedule_view.js';
import {
  QUIET_HINT,
  TIMELINE_STATUSES,
  timelineDetailHtml,
  timelineViewHtml,
} from '../../frontend/timeline_view.js';
import eventMod from '../../frontend.js';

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

function sampleNewsFixtures() {
  const meta = {
    ok: true,
    date: '20261211',
    dates: ['20261211', '20261210'],
    latest_date: '20261211',
    counts: { major: 2, mine: 1, tradeable: 2, all: 3, unclassified: 0, must: 1, important: 2 },
    cleaning: { raw_total: 5, dedup_total: 3, removed: 2, noise_total: 1, grade_counts: { S: 1, A: 1, B: 0, C: 1 } },
    health: {
      as_of_ts: 1797057000,
      as_of: '12-11 14:30',
      as_of_hm: '14:30',
      last_success_at: '2026-12-11 14:31',
      lag_collect_min: 3,
      lag_data_min: 1,
      warn: '',
      sources: [{ source: 'cls', status: 'ok' }],
    },
    focus: { ok: true, count: 8, reason: '' },
    cooldown: 0,
  };
  const rowsAll = [
    {
      uid: 'cls:101',
      source: 'cls',
      source_ts: 1797057000,
      source_level: 'A',
      title: '算力基建迎政策加码',
      title_show: '算力基建迎政策加码',
      content: '【算力基建迎政策加码】多地加快智算中心建设，光模块需求维持高景气。',
      url: 'https://example.test/news/101',
      usability: 'U1',
      group_sources: 2,
      time: '14:30',
      codes: ['300308', '600519'],
      names: ['中际旭创', '贵州茅台'],
      codes_more: 1,
      mine: true,
      importance: 3,
      importance_why: 'focus_hit',
      major: 1,
      major_why: 'cls_level_a',
      major_subject: '算力',
    },
    {
      uid: 'em:102',
      source: 'em',
      source_ts: 1797056400,
      source_level: 'B',
      title: '',
      title_show: '储能产业链海外订单增长显著。',
      content: '储能产业链海外订单增长显著。多家龙头排产饱满。',
      url: 'https://example.test/news/102',
      usability: 'U2',
      group_sources: 1,
      time: '14:20',
      codes: ['300750'],
      names: ['宁德时代'],
      codes_more: 0,
      mine: false,
      importance: 2,
      importance_why: 'tradeable_with_code',
      major: 1,
      major_why: 'subject_and_event:储能+订单',
      major_subject: '储能',
    },
    {
      uid: 'em:103',
      source: 'em',
      source_ts: 1797055800,
      source_level: '',
      title: '盘后常规行业简讯',
      title_show: '盘后常规行业简讯',
      content: '常规跟踪信息，无直接交易触发。',
      url: 'javascript:alert(1)',
      usability: 'U4',
      group_sources: 1,
      time: '14:10',
      codes: [],
      names: [],
      codes_more: 0,
      mine: false,
      importance: 1,
      importance_why: '',
      major: 0,
      major_why: '',
      major_subject: '',
    },
  ];
  return { meta, rowsAll };
}

function sampleTimelineFixture() {
  return {
    ok: true,
    today: '2026-12-11',
    dir: '事件台账',
    quiet_days: 90,
    count: 3,
    quiet_count: 1,
    warnings: [],
    events: [
      {
        id: 'ai_compute',
        name: 'AI 算力链催化',
        topic: '算力硬件',
        status: '发酵中',
        start: '2026-10-15',
        start_precision: 'day',
        last: '2026-12-08',
        last_precision: 'day',
        span_days: 54,
        days_ago: 3,
        quiet: false,
        node_count: 2,
        conclusion: '订单能见度延续，等待业绩窗口验证。',
        targets: [
          { code: '300308', name: '中际旭创', role: '核心光模块' },
          { code: '300502.SZ', name: '新易盛', role: '弹性标的' },
        ],
        nodes: [
          {
            date: '2026-10-15', date_iso: '2026-10-15', precision: 'day', type: '政策',
            title: '智算基建指引发布', fact: '明确算力集群规划', impact: '情绪提振',
            source: '公开文件', note: '', gap_days: null, gap_approx: false,
          },
          {
            date: '2026-12-08', date_iso: '2026-12-08', precision: 'day', type: '产业',
            title: '800G/1.6T 排产上修', fact: '产业链调研确认', impact: '景气强化',
            source: '产业纪要', note: '观察毛利率', gap_days: 54, gap_approx: false,
          },
        ],
      },
      {
        id: 'solid_battery',
        name: '固态电池中试线推进',
        topic: '新能源',
        status: '待观察',
        start: '2026-11-20',
        start_precision: 'day',
        last: '2026-11-28',
        last_precision: 'day',
        span_days: 8,
        days_ago: 13,
        quiet: false,
        node_count: 1,
        conclusion: '进入中试设备招标观察期。',
        targets: [{ code: '300750', name: '宁德时代', role: '龙头' }],
        nodes: [
          {
            date: '2026-11-28', date_iso: '2026-11-28', precision: 'day', type: '公司',
            title: '头部电池厂公布中试进度', fact: '试产良率提升', impact: '设备先受益',
            source: '公司公告', note: '', gap_days: null, gap_approx: false,
          },
        ],
      },
      {
        id: 'guangmokuai_fcc',
        name: '光模块 FCC 认证风波',
        topic: '出口合规',
        status: '已消退',
        start: '2026-03-23',
        start_precision: 'day',
        last: '2026-08-04',
        last_precision: 'day',
        span_days: 134,
        days_ago: 129,
        quiet: true,
        node_count: 3,
        conclusion: '豁免明确后压制解除。',
        targets: [{ code: '300308', name: '中际旭创', role: '主要涉及' }],
        nodes: [
          {
            date: '2026-03-23', date_iso: '2026-03-23', precision: 'day', type: '政策',
            title: '初步规则征求意见', fact: '规则草案公布', impact: '短期承压',
            source: 'FCC', note: '', gap_days: null, gap_approx: false,
          },
          {
            date: '2026-06', date_iso: '2026-06-01', precision: 'month', type: '产业',
            title: '供应链沟通替代方案', fact: '月精度节点记录', impact: '中性观察',
            source: '研报', note: '', gap_days: 70, gap_approx: true,
          },
          {
            date: '2026-08-04', date_iso: '2026-08-04', precision: 'day', type: '盘面',
            title: '豁免条款落地修复', fact: '核心担忧解除', impact: '板块修复',
            source: '公告', note: '', gap_days: 64, gap_approx: true,
          },
        ],
      },
    ],
  };
}

test('import 期零 DOM 副作用且零裸色红线达标', () => {
  assert.equal(ensureEventCss(), false);
  assert.equal(EVENT_STYLE_ID, 'event-card-css');
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(EVENT_CSS), false);
  assert.equal(/rgba?\s*\(/i.test(EVENT_CSS), false);
  assert.equal(eventMod.cards[0].id, 'event.main');
  assert.equal(eventMod.cards[0].order, 17);
  assert.equal(eventMod.cards[0].refreshEvery, AUTO_REFRESH_MS);
  assert.deepEqual(NEWS_VIEWS.map((v) => v.label), ['必看', '跟我有关', '可交易', '全部']);
  assert.deepEqual(TIMELINE_STATUSES, ['全部', '发酵中', '待观察', '已落地', '已消退']);
  assert.ok(QUIET_HINT.includes('90 天'));
});

test('纯函数：代码归一化、路径拼接、月精度约 N 天与状态筛选', () => {
  assert.equal(normalizeStockCode('300308'), '300308.SZ');
  assert.equal(normalizeStockCode('600519'), '600519.SH');
  assert.equal(normalizeStockCode('920179'), '920179.BJ');
  assert.equal(isPlayableCode('300308'), true);
  assert.equal(isPlayableCode('880008.TI'), false);
  assert.equal(isPlayableCode('000001.SH'), false);

  assert.equal(safeUrl('https://example.test/a'), 'https://example.test/a');
  assert.equal(safeUrl('javascript:alert(1)'), '');
  assert.equal(cleanNewsContent('【算力基建迎政策加码】正文详情', '算力基建迎政策加码'), '正文详情');

  assert.equal(buildNewsMetaPath({ date: '20261211', q: '算力' }), '/api/p/news/meta?date=20261211&q=%E7%AE%97%E5%8A%9B');
  assert.equal(buildNewsListPath({ view: 'tradeable', date: '20261211', limit: 50, offset: 0 }),
    '/api/p/news/list?view=tradeable&limit=50&offset=0&date=20261211');

  assert.equal(agoText(0), '今天');
  assert.equal(agoText(12), '距今 12 天');
  assert.equal(spanText({ span_days: 134, start_precision: 'month', last_precision: 'day' }), '跨度 约 134 天');
  assert.equal(gapText({ gap_days: 70, gap_approx: true }), '间隔 约 70 天（相邻节点有月精度，按当月 1 日相减）');

  const tl = sampleTimelineFixture();
  assert.deepEqual(countTimelineStatuses(tl.events), {
    '全部': 3, '发酵中': 1, '待观察': 1, '已落地': 0, '已消退': 1,
  });
  assert.deepEqual(filterTimelineEvents(tl.events, { status: '发酵中' }).map((e) => e.id), ['ai_compute']);
  assert.deepEqual(filterTimelineEvents(tl.events, { q: '宁德时代' }).map((e) => e.id), ['solid_battery']);
});

test('Tab 1 与 Tab 2 纯渲染函数输出完整语义节点', () => {
  const { meta, rowsAll } = sampleNewsFixtures();
  const chips = newsChipsHtml({ view: 'all', meta, rows: rowsAll.slice(0, 2), total: 3, hideNoise: false });
  assert.ok(chips.includes('必看') && chips.includes('跟我有关') && chips.includes('可交易') && chips.includes('全部'));
  assert.ok(chips.includes('已合 2 条重复'));
  assert.ok(chips.includes('过滤噪音'));

  const noFocusChips = newsChipsHtml({
    view: 'major',
    meta: { ...meta, focus: { ok: false, count: 0, reason: 'focus_levels.json 不存在' } },
    rows: [],
    total: 0,
  });
  assert.ok(noFocusChips.includes('关注池不可用'));
  assert.ok(noFocusChips.includes('disabled'));

  const cardHtml = newsCardHtml({ ...rowsAll[0], grade: 'S', group_n: 3 }, 'cls:101');
  assert.ok(cardHtml.includes('S 必看'));
  assert.ok(cardHtml.includes('2 家同报 · 合 3 条'));
  assert.ok(cardHtml.includes('data-open-kline="300308.SZ"'));
  assert.ok(cardHtml.includes('data-open-name="中际旭创"'));

  const modalHtml = newsModalHtml(rowsAll[0], [
    { uid: 'cls:101', source: 'cls', time: '12-11 14:30', title_show: '算力基建迎政策加码', url: 'https://example.test/news/101', is_current: true },
    { uid: 'em:101', source: 'em', time: '12-11 14:31', title_show: '算力基建获政策加码', url: '', is_current: false },
  ]);
  assert.ok(modalHtml.includes('ev-modal-scrim'));
  assert.ok(modalHtml.includes('ev-modal-card'));
  assert.ok(modalHtml.includes('已合并 2 条同事件快讯'));
  assert.ok(modalHtml.includes('查看原文'));
  assert.ok(modalHtml.includes('data-open-kline="300308.SZ"'));

  const badUrlModal = newsModalHtml(rowsAll[2]);
  assert.equal(badUrlModal.includes('javascript:alert'), false);

  const topHtml = newsTopBarHtml({ meta, autoRefresh: true });
  assert.ok(topHtml.includes('自动刷新：开'));
  assert.ok(topHtml.includes('仅读本地库'));
  assert.ok(topHtml.includes('抓取最新'));

  const pausedTopHtml = newsTopBarHtml({ meta, autoRefresh: false });
  assert.ok(pausedTopHtml.includes('自动刷新：关'));

  assert.equal(formatIntervalShort(0), '关闭');
  assert.equal(formatIntervalShort(60), '1分');
  assert.equal(formatIntervalShort(120), '2分');
  assert.equal(formatIntervalShort(600), '10分');
  assert.equal(SCHEDULE_LIMITS.minTrading, 60);
  assert.equal(SCHEDULE_LIMITS.minOffHours, 180);

  const clamped = clampScheduleDraft({ enabled: true, trading_interval_s: 30, off_hours_interval_s: 90 });
  assert.equal(clamped.payload.trading_interval_s, 60);
  assert.equal(clamped.payload.off_hours_interval_s, 180);
  assert.equal(clamped.warnings.length, 2);

  const popHtml = schedulePopoverHtml({
    open: true,
    data: { ok: true, enabled: true, trading_interval_s: 120, off_hours_interval_s: 600, runtime: { phase_label: '盘中时段 (09:00-15:15)', active_interval_s: 120, next_run_in_s: 95 } },
    draft: { enabled: true, trading_interval_s: 120, off_hours_interval_s: 600 },
  });
  assert.ok(popHtml.includes('快讯自动抓取设置') && popHtml.includes('防限流下限'));

  const errFeed = newsFeedHtml({ error: new Error('503 快讯库不可用'), rows: [] });
  assert.ok(errFeed.includes('今日快讯暂不可用') && errFeed.includes('切到事件时间轴'));

  const tl = sampleTimelineFixture();
  const qHtml = timelineDetailHtml(tl.events[2], tl, 1);
  assert.ok(qHtml.includes('class="m"'));
  assert.ok(qHtml.includes('间隔 约 70 天'));
  assert.ok(qHtml.includes('data-open-kline="300308.SZ"'));
  const tlHtml = timelineViewHtml({ data: tl, status: '全部', q: '', selId: 'ai_compute', quietExpanded: false });
  assert.ok(tlHtml.includes('ev-quiet-fold') && tlHtml.includes('ev-quiet-body" hidden'));
});

test('JSDOM 全生命周期：默认今日快讯 /api/p/news/*、双 Tab 切换、筛选、月精度与自动刷新', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;

  try {
    const { meta, rowsAll } = sampleNewsFixtures();
    const tl = sampleTimelineFixture();
    const calls = [];
    const postCalls = [];
    const api = {
      get(path) {
        calls.push(path);
        if (path.startsWith('/api/p/news/meta')) {
          const u = new URL('http://x' + path);
          const kw = u.searchParams.get('q') || '';
          const filtered = kw ? rowsAll.filter((r) => (r.title_show + r.content).includes(kw)) : rowsAll;
          return Promise.resolve({
            ...meta,
            counts: {
              ...meta.counts,
              major: filtered.filter((r) => r.major >= 1).length,
              mine: filtered.filter((r) => r.mine).length,
              tradeable: filtered.filter((r) => ['U1', 'U2'].includes(r.usability)).length,
              all: filtered.length,
            },
          });
        }
        if (path.startsWith('/api/p/news/list')) {
          const u = new URL('http://x' + path);
          const view = u.searchParams.get('view') || 'major';
          const kw = u.searchParams.get('q') || '';
          let rows = rowsAll.slice();
          if (kw) rows = rows.filter((r) => (r.title_show + r.content).includes(kw));
          if (view === 'major') rows = rows.filter((r) => r.major >= 1);
          else if (view === 'mine') rows = rows.filter((r) => r.mine);
          else if (view === 'tradeable') rows = rows.filter((r) => ['U1', 'U2'].includes(r.usability));
          return Promise.resolve({ ok: true, view, date: '20261211', total: rows.length, offset: 0, limit: 50, rows });
        }
        if (path.startsWith('/api/p/news/item')) {
          return Promise.resolve({
            ok: true,
            item: rowsAll[0],
            members: [
              { uid: 'cls:101', source: 'cls', time: '12-11 14:30', title_show: '算力基建迎政策加码', url: 'https://example.test/news/101', is_current: true },
              { uid: 'em:101', source: 'em', time: '12-11 14:31', title_show: '算力基建再迎政策加码', url: '', is_current: false },
            ],
          });
        }
        if (path === '/data') return Promise.resolve(tl);
        return Promise.reject(new Error('unexpected GET ' + path));
      },
      post(path, body) {
        postCalls.push({ path, body });
        if (path === '/api/news/ingest') {
          return Promise.resolve({ ok: true, trigger: body && body.trigger });
        }
        return Promise.reject(new Error('unexpected POST ' + path));
      },
    };

    const card = eventMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, { api });

    assert.ok(document.getElementById(EVENT_STYLE_ID));
    assert.ok(calls.some((p) => p.startsWith('/api/p/news/meta')));
    assert.ok(calls.some((p) => p.startsWith('/api/p/news/list?view=major')));
    assert.ok(calls.includes('/data'));

    // 默认激活 Tab 1「今日快讯」
    const newsPane = host.querySelector('[data-pane="news"]');
    const tlPane = host.querySelector('[data-pane="timeline"]');
    assert.equal(newsPane.hidden, false);
    assert.equal(tlPane.hidden, true);
    assert.ok(host.textContent.includes('算力基建迎政策加码'));

    // 关联个股透传 _klineList（cls:101 带 2 只票）
    const stockNode = host.querySelector('[data-news-uid="cls:101"] [data-open-kline="300308.SZ"]');
    assert.ok(stockNode);
    assert.deepEqual(stockNode._klineList, [
      { code: '300308.SZ', name: '中际旭创' },
      { code: '600519.SH', name: '贵州茅台' },
    ]);

    // lag_collect_min=3 <= 75，不应自动触发 ingest
    assert.equal(postCalls.length, 0);

    // 点股票胶囊不弹出阅读卡片；点击快讯卡片弹出居中玻璃阅读卡片
    const newsCard = host.querySelector('[data-news-uid="cls:101"]');
    assert.equal(host.querySelector('.ev-modal-scrim'), null);
    host.querySelector('[data-news-uid="cls:101"] [data-open-kline="300308.SZ"]').click();
    assert.equal(host.querySelector('.ev-modal-scrim'), null);
    newsCard.click();
    const modalCard = host.querySelector('.ev-modal-card');
    assert.ok(modalCard);
    assert.ok(modalCard.textContent.includes('光模块需求维持高景气'));
    assert.ok(modalCard.querySelector('[data-open-kline="300308.SZ"]'));

    // 点击卡片内部不关闭；点击遮罩外区关闭
    modalCard.click();
    assert.ok(host.querySelector('.ev-modal-scrim'));
    host.querySelector('.ev-modal-scrim').click();
    assert.equal(host.querySelector('.ev-modal-scrim'), null);

    // 再次打开，按 Escape 关闭；再打开，点关闭按钮关闭
    host.querySelector('[data-news-uid="cls:101"]').click();
    assert.ok(host.querySelector('.ev-modal-scrim'));
    document.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    assert.equal(host.querySelector('.ev-modal-scrim'), null);

    host.querySelector('[data-news-uid="cls:101"]').click();
    host.querySelector('[data-news-modal-close="btn"]').click();
    assert.equal(host.querySelector('.ev-modal-scrim'), null);

    // 点击「抓取最新」按钮走 ctx.api.post('/api/news/ingest', { trigger: 'manual' }) 并自动刷新
    const callsBeforeIngest = calls.length;
    host.querySelector('[data-news-act="ingest"]').click();
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(postCalls.length, 1);
    assert.deepEqual(postCalls[0], { path: '/api/news/ingest', body: { trigger: 'manual' } });
    assert.ok(calls.length > callsBeforeIngest);

    // 切视图芯片到「全部」与关键词过滤
    host.querySelector('[data-news-view="all"]').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(host.textContent.includes('盘后常规行业简讯'));

    const newsInput = host.querySelector('[data-k="news-q"]');
    newsInput.value = '储能';
    newsInput.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(host.textContent.includes('储能产业链海外订单增长显著'));
    assert.equal(host.textContent.includes('盘后常规行业简讯'), false);

    // refresh() 在 Tab 1 + autoRefresh=true 时发起后台刷新；暂停后不刷新
    const beforeRefresh = calls.length;
    await card.refresh();
    assert.ok(calls.length > beforeRefresh);
    host.querySelector('[data-news-act="toggle-auto"]').click();
    const afterPause = calls.length;
    await card.refresh();
    assert.equal(calls.length, afterPause);

    // 切换到 Tab 2「事件时间轴」
    host.querySelector('[data-ev-tab="timeline"]').click();
    assert.equal(newsPane.hidden, true);
    assert.equal(tlPane.hidden, false);
    assert.ok(host.textContent.includes('AI 算力链催化'));

    // 展开第二个时间轴节点
    const tlNode1 = host.querySelector('[data-tl-node="1"]');
    assert.equal(tlPane.querySelector('.ev-detail[data-d="1"]').hidden, true);
    tlNode1.click();
    assert.equal(tlPane.querySelector('.ev-detail[data-d="1"]').hidden, false);

    // 按状态筛选「已消退」→ 安静事件沉底组自动展开并命中月精度事件
    host.querySelector('[data-tl-status="已消退"]').click();
    assert.ok(host.textContent.includes('光模块 FCC 认证风波'));
    assert.ok(host.textContent.includes('间隔 约 70 天'));
    assert.ok(tlPane.querySelector('.ev-date .m'));

    // 切回全部状态，测试静默折叠按钮、键盘 Enter 展开节点、关键词搜索
    host.querySelector('[data-tl-status="全部"]').click();
    const quietBtn = host.querySelector('[data-tl-act="toggle-quiet"]');
    assert.ok(quietBtn);
    assert.equal(host.querySelector('.ev-quiet-body').hidden, true);
    quietBtn.click();
    assert.equal(host.querySelector('.ev-quiet-body').hidden, false);

    const tlNode0 = host.querySelector('[data-tl-node="0"]');
    tlNode0.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    assert.equal(tlPane.querySelector('.ev-detail[data-d="0"]').hidden, false);

    const tlInput = host.querySelector('[data-k="tl-q"]');
    tlInput.value = '宁德时代';
    tlInput.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    assert.ok(host.textContent.includes('固态电池中试线推进'));
    assert.equal(host.textContent.includes('AI 算力链催化'), false);

    // 在 Tab 2 时后台 refresh() 不刷快讯
    const beforeTlRefresh = calls.length;
    await card.refresh();
    assert.equal(calls.length, beforeTlRefresh);

    await card.unmount();
    assert.equal(card._ev, null);
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.localStorage;
    delete globalThis.CustomEvent;
  }
});

test('JSDOM 容错：快讯 503 不可用优雅降级切时间轴 + 前一日切换', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;

  try {
    const { meta, rowsAll } = sampleNewsFixtures();
    const tl = sampleTimelineFixture();
    const calls = [];
    let failNews = true;
    const api = {
      get(path) {
        calls.push(path);
        if (path.startsWith('/api/p/news/')) {
          if (failNews) {
            const err = new Error('GET ' + path + ' -> 503');
            err.status = 503;
            err.payload = { detail: '快讯库还没有数据' };
            return Promise.reject(err);
          }
          const u = new URL('http://x' + path);
          const date = u.searchParams.get('date') || '20261211';
          if (path.startsWith('/api/p/news/meta')) return Promise.resolve({ ...meta, date });
          return Promise.resolve({ ok: true, view: 'major', date, total: 1, offset: 0, limit: 50, rows: [rowsAll[0]] });
        }
        if (path.startsWith('/api/p/news/item')) {
          return Promise.resolve({
            ok: true,
            item: rowsAll[0],
            members: [
              { uid: 'cls:101', source: 'cls', time: '12-11 14:30', title_show: '算力基建迎政策加码', url: 'https://example.test/news/101', is_current: true },
              { uid: 'em:101', source: 'em', time: '12-11 14:31', title_show: '算力基建再迎政策加码', url: '', is_current: false },
            ],
          });
        }
        if (path === '/data') return Promise.resolve(tl);
        return Promise.reject(new Error('unexpected ' + path));
      },
    };

    const card = eventMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, { api });

    assert.ok(host.textContent.includes('今日快讯暂不可用'));
    assert.ok(host.textContent.includes('快讯库还没有数据'));

    // 点击「切到事件时间轴」按钮可丝滑转入 Tab 2
    host.querySelector('[data-news-act="goto-timeline"]').click();
    assert.equal(host.querySelector('[data-pane="timeline"]').hidden, false);
    assert.ok(host.textContent.includes('AI 算力链催化'));

    // 切回 Tab 1 并恢复接口后，点击前一日导航请求 date=20261210
    failNews = false;
    host.querySelector('[data-ev-tab="news"]').click();
    host.querySelector('[data-news-act="refresh"]').click();
    await new Promise((r) => setTimeout(r, 15));
    const prevBtn = host.querySelector('[data-news-nav="prev"]');
    assert.equal(prevBtn.disabled, false);
    prevBtn.click();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(calls.some((p) => p.includes('/api/p/news/meta?date=20261210')));
    assert.ok(calls.some((p) => p.includes('/api/p/news/list?') && p.includes('date=20261210')));

    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.localStorage;
    delete globalThis.CustomEvent;
  }
});

test('JSDOM 自动按需抓取：lag_collect_min > 75 时本会话仅温和触发一次 page ingest 并刷新', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;

  try {
    const { meta, rowsAll } = sampleNewsFixtures();
    const staleMeta = { ...meta, health: { ...meta.health, lag_collect_min: 120, warn: '采集掉队：120 分钟' } };
    const tl = sampleTimelineFixture();
    const postCalls = [];
    let metaCalls = 0;
    const api = {
      get(path) {
        if (path.startsWith('/api/p/news/meta')) {
          metaCalls += 1;
          return Promise.resolve(staleMeta);
        }
        if (path.startsWith('/api/p/news/list')) {
          return Promise.resolve({ ok: true, view: 'major', date: '20261211', total: 1, offset: 0, limit: 50, rows: [rowsAll[0]] });
        }
        if (path.startsWith('/api/p/news/item')) {
          return Promise.resolve({
            ok: true,
            item: rowsAll[0],
            members: [
              { uid: 'cls:101', source: 'cls', time: '12-11 14:30', title_show: '算力基建迎政策加码', url: 'https://example.test/news/101', is_current: true },
              { uid: 'em:101', source: 'em', time: '12-11 14:31', title_show: '算力基建再迎政策加码', url: '', is_current: false },
            ],
          });
        }
        if (path === '/data') return Promise.resolve(tl);
        return Promise.reject(new Error('unexpected GET ' + path));
      },
      post(path, body) {
        postCalls.push({ path, body });
        return Promise.resolve({ ok: true, trigger: body && body.trigger });
      },
    };

    const card = eventMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, { api });
    await new Promise((r) => setTimeout(r, 25));

    assert.equal(postCalls.length, 1);
    assert.deepEqual(postCalls[0], { path: '/api/news/ingest', body: { trigger: 'page' } });
    assert.ok(metaCalls >= 2, '自动抓取完成后应自动刷新列表');

    // 同会话再次挂载不重复触发自动抓取
    await card.unmount();
    await card.mount(host, { api });
    await new Promise((r) => setTimeout(r, 25));
    assert.equal(postCalls.length, 1);

    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.localStorage;
    delete globalThis.CustomEvent;
  }
});

test('event 时间轴支持 args.eventId 预选与 data-open-concept 跳回概念追踪', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', { url: 'http://localhost/' });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;
  try {
    const tl = sampleTimelineFixture();
    tl.events[0].concept_slug = '物理AI';
    const opened = [];
    document.addEventListener('panel:open-card', (e) => opened.push(e.detail));
    const card = eventMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, {
      card: { id: 'event.main', args: { tab: 'timeline', eventId: tl.events[0].id } },
      api: {
        get(path) {
          if (path.startsWith('/api/p/news/item')) {
          return Promise.resolve({
            ok: true,
            item: rowsAll[0],
            members: [
              { uid: 'cls:101', source: 'cls', time: '12-11 14:30', title_show: '算力基建迎政策加码', url: 'https://example.test/news/101', is_current: true },
              { uid: 'em:101', source: 'em', time: '12-11 14:31', title_show: '算力基建再迎政策加码', url: '', is_current: false },
            ],
          });
        }
        if (path === '/data') return Promise.resolve(tl);
          if (path.startsWith('/api/p/news/meta')) return Promise.resolve({ ok: true, counts: { all: 0 }, dates: [], health: {} });
          if (path.startsWith('/api/p/news/list')) return Promise.resolve({ ok: true, rows: [], total: 0 });
          return Promise.reject(new Error('unexpected ' + path));
        },
      },
    });
    await new Promise((r) => setTimeout(r, 25));
    const btn = host.querySelector('[data-open-concept="物理AI"]');
    assert.ok(btn, '应渲染概念概况跳转按钮');
    btn.click();
    assert.equal(opened.length, 1);
    assert.deepEqual(opened[0], { cardId: 'concept.main', args: { slug: '物理AI' } });
    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.localStorage;
    delete globalThis.CustomEvent;
  }
});

test('JSDOM 最右上方自动抓取设置浮层：回显、预设/钳位保存、toast 通知与 Esc 关闭', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;

  try {
    const { meta, rowsAll } = sampleNewsFixtures();
    const tl = sampleTimelineFixture();
    let schedState = {
      ok: true,
      enabled: true,
      trading_interval_s: 120,
      off_hours_interval_s: 600,
      limits: { min_trading_s: 60, max_trading_s: 3600, min_off_hours_s: 180, max_off_hours_s: 7200 },
      runtime: { phase: 'trading', phase_label: '盘中时段 (09:00-15:15)', active_interval_s: 120, next_run_in_s: 90 },
    };
    const posted = [];
    const toasts = [];
    document.addEventListener('panel:toast', (e) => toasts.push(e.detail && e.detail.text));

    const api = {
      get(path) {
        if (path === '/api/news/schedule') return Promise.resolve(schedState);
        if (path.startsWith('/api/p/news/meta')) return Promise.resolve(meta);
        if (path.startsWith('/api/p/news/list')) return Promise.resolve({ ok: true, view: 'major', date: '20261211', total: 1, offset: 0, limit: 50, rows: [rowsAll[0]] });
        if (path === '/data') return Promise.resolve(tl);
        return Promise.reject(new Error('unexpected GET ' + path));
      },
      post(path, body) {
        posted.push({ path, body });
        if (path === '/api/news/schedule') {
          schedState = {
            ...schedState,
            enabled: body.enabled,
            trading_interval_s: body.trading_interval_s,
            off_hours_interval_s: body.off_hours_interval_s,
            runtime: { ...schedState.runtime, active_interval_s: body.enabled ? body.trading_interval_s : 0 },
          };
          return Promise.resolve({ ...schedState, clamped: false, warnings: [] });
        }
        return Promise.reject(new Error('unexpected POST ' + path));
      },
    };

    const card = eventMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, { api });
    await new Promise((r) => setTimeout(r, 20));

    const schedBtn = host.querySelector('[data-sched-act="toggle-pop"]');
    assert.ok(schedBtn && schedBtn.textContent.includes('盘中 2分'));

    // 打开设置浮层（不带 pv-card/card 类，避免被 shell_fx .is-hover-fx 覆写 position:relative 导致悬停左右闪跳）
    schedBtn.click();
    const schedPop = host.querySelector('.ev-sched-pop');
    assert.ok(schedPop);
    assert.equal(schedPop.classList.contains('pv-card'), false);
    assert.equal(schedPop.classList.contains('card'), false);

    // 输入低于盘中下限的 30s，点击保存自动钳位到 60s
    const tInp = host.querySelector('[data-sched-input="trading"]');
    tInp.value = '30';
    tInp.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    host.querySelector('[data-sched-preset-off="0"]').click();
    host.querySelector('[data-sched-act="save"]').click();
    await new Promise((r) => setTimeout(r, 20));

    assert.equal(posted.length, 1);
    assert.deepEqual(posted[0], {
      path: '/api/news/schedule',
      body: { enabled: true, trading_interval_s: 60, off_hours_interval_s: 0 },
    });
    assert.equal(host.querySelector('.ev-sched-pop'), null, '保存成功后关闭浮层');
    assert.ok(toasts.length === 1 && toasts[0].includes('盘中 1分'));

    // 再次打开并按 Esc 关闭
    host.querySelector('[data-sched-act="toggle-pop"]').click();
    assert.ok(host.querySelector('.ev-sched-pop'));
    document.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    assert.equal(host.querySelector('.ev-sched-pop'), null);

    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.localStorage;
    delete globalThis.CustomEvent;
  }
});


test('Tab 1 今日快讯：内置快讯横幅设置浮层（范围/预览/静音/全局提示入口/状态同步）', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><body><div id="host"></div></body></html>', { url: 'http://localhost/' });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;

  try {
    const { meta, rowsAll, tl } = sampleNewsFixtures();
    const api = {
      get(path) {
        if (path.startsWith('/api/p/news/meta')) return Promise.resolve(meta);
        if (path.startsWith('/api/p/news/list')) return Promise.resolve({ ok: true, view: 'major', date: '20261211', total: 1, offset: 0, limit: 50, rows: [rowsAll[0]] });
        if (path === '/data') return Promise.resolve(tl);
        if (path === '/api/news/schedule') return Promise.resolve({ ok: true, enabled: true, trading_interval_s: 120, off_hours_interval_s: 600, runtime: { phase: 'trading', active_interval_s: 120 } });
        return Promise.reject(new Error('unexpected GET ' + path));
      },
      post: () => Promise.resolve({ ok: true }),
    };

    const configEvents = [];
    let openGlobalCount = 0;
    document.addEventListener('panel:news-banner-config', (ev) => configEvents.push(ev.detail));
    document.addEventListener('panel:open-global-alert-settings', () => { openGlobalCount += 1; });

    const card = eventMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, { api, card: { id: 'event.main', args: { tab: 'news', openBannerPop: true } } });
    await new Promise((r) => setTimeout(r, 20));

    // 1. args.openBannerPop=true 自动展开快讯横幅设置浮层
    const btn = host.querySelector('[data-nb-ev="toggle-pop"]');
    assert.ok(btn && btn.textContent.includes('横幅：S+A'));
    assert.ok(host.querySelector('.ev-nb-pop'), 'openBannerPop 应自动打开浮层');

    // 2. 切换范围为「仅 S 必看」
    host.querySelector('[data-nb-ev-scope="s"]').click();
    assert.deepEqual(configEvents[configEvents.length - 1], { scope: 's' });
    assert.ok(host.querySelector('[data-nb-ev="toggle-pop"]').textContent.includes('横幅：仅 S'));
    assert.equal(JSON.parse(localStorage.getItem('panel_news_banner_prefs_v1')).scope, 's');

    // 3. 点击预览横幅 & 静音 30 分钟
    host.querySelector('[data-nb-ev="preview"]').click();
    assert.deepEqual(configEvents[configEvents.length - 1], { action: 'preview' });
    host.querySelector('[data-nb-ev="mute"]').click();
    assert.deepEqual(configEvents[configEvents.length - 1], { action: 'mute' });
    assert.ok(host.querySelector('[data-nb-ev="toggle-pop"]').textContent.includes('静音中'));

    // 4. 接收壳层 panel:news-banner-state 同步全局通道摘要
    document.dispatchEvent(new dom.window.CustomEvent('panel:news-banner-state', {
      detail: {
        scope: 'sa',
        muted: false,
        mutedUntil: 0,
        global: { foregroundOnly: true, sound: true, desktopNotify: false, desktopPermission: 'default' },
      },
    }));
    const popTxt = host.querySelector('.ev-nb-pop').textContent;
    assert.ok(popTxt.includes('仅前台 开') && popTxt.includes('提示音 开'));

    // 5. 点击「全局提示设置 ⚙」关闭浮层并派发全局事件
    host.querySelector('[data-nb-ev="open-global"]').click();
    assert.equal(openGlobalCount, 1);
    assert.equal(host.querySelector('.ev-nb-pop'), null);

    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.localStorage;
    delete globalThis.CustomEvent;
  }
});
