// 情绪温度计 · 前端重构离线单测（node:test + jsdom，覆盖零副作用、弧形仪表、250日分位标尺、60日趋势交互与零裸色）
// 跑法：node --test app/plugins/thermometer/tests/js/thermometer_frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PLUGIN_DIR = join(HERE, '..', '..');

// 1. 纯 Node 环境下（尚无 window/document）直接 import 全部 5 个前端模块：验证 import 期零 DOM 副作用
assert.equal(typeof globalThis.document, 'undefined', 'import 前不应存在全局 document');

import { CSS, injectStyle, STYLE_ID } from '../../frontend/css.js';
import {
  HERO_ZONES, buildGaugeGeometry, buildDimRulerModel, buildPrevComparisonModel, heroZoneOf, bandOf, decide,
} from '../../frontend/helpers.js';
import {
  extractZtLiveProgress, renderPremiumStrip, renderZtProgressBanner,
} from '../../frontend/live_panels.js';
import { prevToneMix, buildHeroCompareBar, buildPrevRulerTrack } from '../../frontend/prev_bars.js';
import { buildChartModel, drawChart } from '../../frontend/charts.js';
import { renderHeroGaugeSvg, renderDimBentoCard, renderThermometer } from '../../frontend/sections.js';
import thmMod from '../../frontend.js';

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* 向上目录找 node_modules */ }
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

function makeSamplePayloads(opts = {}) {
  const stalePanic = Boolean(opts.stalePanic);
  const scoreToday = opts.score === undefined ? 77.59 : opts.score;
  const hist = [];
  for (let i = 0; i < 60; i += 1) {
    const date = i < 40
      ? ('202609' + String(i + 1).padStart(2, '0'))
      : (i === 40 ? '20261029' : ('202611' + String(i - 40).padStart(2, '0')));
    hist.push({
      date,
      score: i === 59 ? scoreToday : +(22 + (i % 50)).toFixed(2),
      up_cnt: 2000 + i * 20,
      down_cnt: 3200 - i * 15,
      zt_total: 40 + (i % 35),
      zt_ever: 58 + (i % 40),
      dt_total: 8 + (i % 10),
      height: 4 + (i % 4),
      lb2plus: 10 + (i % 10),
      reseal_rate: 62.5,
      stage: i === 59 ? '分歧' : '发酵',
    });
  }
  const today = {
    ...hist[59],
    band: scoreToday >= 70 ? '亢奋' : (scoreToday < 25 ? '冰点' : '中性'),
    promotion_2b: 0.375,
    promotion_base: 8,
    stage_note: '涨停 61 但炸板率 20% 走弱',
  };
  const emotion = {
    asof: today.date,
    caliber_version: 'v1.1',
    caliber_revised: '2026-10-29',
    min_promotion_sample: 10,
    today,
    history: hist,
  };
  const panicSeries = hist.slice(0, 59).map((r, idx) => ({
    date: r.date,
    value: +(30 + (idx % 45)).toFixed(1),
    median_pct: +((-1.2 + (idx % 12) * 0.25)).toFixed(2),
    amount_ratio: +(0.82 + (idx % 10) * 0.05).toFixed(3),
  }));
  const panic = {
    ok: true,
    trade_date: stalePanic ? '20261028' : today.date,
    mode: stalePanic ? 'closed' : 'close',
    value: stalePanic ? 42.1 : 61.8,
    state: stalePanic ? '正常' : '偏热',
    volume: { kind: 'actual', amount: 1.68e12, prev_day_amount: 1.54e12, ratio: 1.091, percentile: 64.5 },
    items: [
      { key: 'limit_down', label: '跌停占比', unit: '%', value: 0.35, count: 12, percentile: 22.4 },
      { key: 'up_ratio', label: '上涨占比', unit: '%', value: 54.12, count: today.up_cnt, percentile: 58.1 },
      { key: 'median', label: '全A中位涨跌', unit: '%', value: 0.48, count: null, percentile: 61.0 },
      { key: 'amount', label: '量能（成交额/昨日）', unit: '×', value: 1.091, count: null, percentile: 64.5 },
    ],
    series: panicSeries,
  };
  const meta = {
    ok: true,
    break_from: '20261029',
    break_label: '此前三项口径 / 此后四项含量能',
    store: { rows: 1299, last: today.date },
  };
  const dims = {
    ok: true,
    asof: today.date,
    flow_series: hist.map((r, idx) => ({
      date: r.date,
      zc_pct: +(((idx % 9) - 4) * 0.55).toFixed(2),
      net_yi: +(((idx % 9) - 4) * 42.5).toFixed(2),
    })),
    dims: [
      {
        key: 'breadth', label: '广度', score: 54.8, band: '中性', n_used: 4, n_total: 4, note: '60日+250日基',
        items: [
          { key: 'up_ratio', label: '上涨占比', raw: 54.12, unit: '%', direction: 'high_hot', percentile: 0.581, oriented: 0.581, base: 60, used: true, why: '' },
          { key: 'zt_total', label: '涨停家数', raw: 61, unit: '家', direction: 'high_hot', percentile: 0.517, oriented: 0.517, base: 60, used: true, why: '' },
          { key: 'dt_total', label: '跌停家数', raw: 12, unit: '家', direction: 'low_hot', percentile: 0.618, oriented: 0.382, base: 60, used: true, why: '' },
          { key: 'median_pct', label: '全A中位', raw: 0.48, unit: '%', direction: 'high_hot', percentile: 0.61, oriented: 0.61, base: 250, used: true, why: '' },
        ],
      },
      {
        key: 'relay', label: '接力', score: 65.2, band: '偏热', n_used: 3, n_total: 4, note: '晋级率分母 <10 只不参与',
        items: [
          { key: 'height', label: '最高板', raw: 5, unit: '板', direction: 'high_hot', percentile: 0.55, oriented: 0.55, base: 60, used: true, why: '' },
          { key: 'lb2plus', label: '连板数', raw: 15, unit: '家', direction: 'high_hot', percentile: 0.719, oriented: 0.719, base: 60, used: true, why: '' },
          { key: 'promotion', label: '晋级率', raw: 37.5, unit: '%', direction: 'high_hot', percentile: null, oriented: null, base: 4, used: false, why: '样本不足：昨日 2 板仅 8 只（<10）' },
          { key: 'burst', label: '炸板率', raw: null, unit: '', direction: 'low_hot', percentile: 0.314, oriented: 0.686, base: 60, used: true, why: '' },
        ],
      },
      {
        key: 'capital', label: '资金', score: 57.0, band: '偏热', n_used: 3, n_total: 4, flow_compare: '5日占成交 +0.55/-0.20%（新→旧）',
        items: [
          { key: 'amount', label: '量能', raw: 1.091, unit: '×', direction: 'high_hot', percentile: 0.645, oriented: 0.645, base: 250, used: true, why: '' },
          { key: 'main_ratio', label: '主力资金', raw: -0.7, unit: '%', direction: 'high_hot', percentile: 0.466, oriented: 0.466, base: 250, used: true, why: '' },
          { key: 'dragon', label: '龙虎榜', raw: 14.88, unit: '亿', direction: 'high_hot', percentile: 0.599, oriented: 0.599, base: 66, used: true, why: '' },
          { key: 'northbound', label: '北向资金', raw: null, unit: '亿', direction: 'high_hot', percentile: null, oriented: null, base: null, used: false, why: '官方停披露' },
        ],
      },
      {
        key: 'position', label: '位置', score: 37.7, band: '偏冷', n_used: 3, n_total: 3, note: '880008 全A 250日分位',
        items: [
          { key: 'dev20', label: 'MA20偏离', raw: 2.54, unit: '%', direction: 'high_hot', percentile: 0.83, oriented: 0.83, base: 250, used: true, why: '' },
          { key: 'dev60', label: 'MA60偏离', raw: -5.21, unit: '%', direction: 'high_hot', percentile: 0.242, oriented: 0.242, base: 250, used: true, why: '' },
          { key: 'gap250', label: '距250日高', raw: -23.81, unit: '%', direction: 'high_hot', percentile: 0.058, oriented: 0.058, base: 250, used: true, why: '' },
        ],
      },
    ],
  };
  return { emotion, panic, meta, dims };
}

function withDom(fn) {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  const prev = {
    window: globalThis.window,
    document: globalThis.document,
  };
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  try {
    return fn(dom.window.document);
  } finally {
    globalThis.window = prev.window;
    globalThis.document = prev.document;
    dom.window.close();
  }
}

test('纯函数：Hero 五档色温与弧形几何坐标精确', () => {
  assert.deepEqual(HERO_ZONES.map((z) => z.label), ['冰点', '偏冷', '中性', '偏热', '过热']);
  assert.equal(heroZoneOf(8.26).label, '冰点');
  assert.equal(heroZoneOf(30).label, '偏冷');
  assert.equal(heroZoneOf(48).label, '中性');
  assert.equal(heroZoneOf(62).label, '偏热');
  assert.equal(heroZoneOf(77.59).label, '过热');
  assert.equal(bandOf(77.59).label, '亢奋');
  assert.equal(heroZoneOf(null), null);

  const g0 = buildGaugeGeometry(0);
  const g50 = buildGaugeGeometry(50);
  const g100 = buildGaugeGeometry(100);
  const gNull = buildGaugeGeometry(null);
  assert.equal(g0.filledLen, 0);
  assert.ok(Math.abs(g50.point.x - g50.cx) < 0.05);
  assert.ok(Math.abs(g50.point.y - (g50.cy - g50.r)) < 0.05);
  assert.ok(Math.abs(g100.filledLen - g100.totalLen) < 0.1);
  assert.equal(gNull.point, null);
  assert.equal(gNull.ticks.length, 6);
});

test('纯函数：维度 250 日分位标尺模型处理反向项与缺项', () => {
  const { dims, emotion } = makeSamplePayloads();
  const relayModel = buildDimRulerModel(dims.dims[1], { today: emotion.today, prev: emotion.history[58] });
  assert.equal(relayModel.key, 'relay');
  const promo = relayModel.items.find((x) => x.key === 'promotion');
  const burst = relayModel.items.find((x) => x.key === 'burst');
  assert.equal(promo.pct01, null);
  assert.equal(promo.heatPct, null);
  assert.equal(burst.isLowHot, true);
  assert.ok(Math.abs(burst.heatPct - 68.6) < 0.2);
  assert.ok(burst.rawText.endsWith('%'));
});

test('纯函数：60 日趋势模型生成冰点/过热参考带、面积路径且跨断点不连线', () => {
  const { emotion, panic, dims } = makeSamplePayloads();
  const pdates = Object.fromEntries(panic.series.map((r) => [r.date, r]));
  const m = buildChartModel({
    hist: emotion.history,
    pdates,
    breakDate: '20261029',
    flow: dims.flow_series,
    width: 800,
  });
  assert.ok(m.hotBand.height > 0 && m.iceBand.height > 0);
  assert.ok(m.scoreSegs.length === 1 && m.scoreSegs[0].areaD.startsWith('M '));
  // 20261029 在 hist[40]，恐慌曲线必须在断点处切成两段（此前虚线、此后实线）
  assert.equal(m.panicSegs.length, 2);
  assert.equal(m.panicSegs[0].dashed, true);
  assert.equal(m.panicSegs[1].dashed, false);
  const idx0 = m.indexFromSvgX(m.padL);
  const idxLast = m.indexFromSvgX(m.padL + m.plotW);
  assert.equal(idx0, 0);
  assert.equal(idxLast, 59);
  assert.equal(m.dayDetailAt(59).scoreText, '77.59');
});

test('JSDOM 挂载：Hero 弧形仪表 + 250 日分位标尺 + 60 日趋势 SVG 与悬浮十字交互', async () => {
  const payload = makeSamplePayloads();
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  try {
    const doc = dom.window.document;
    const host = doc.getElementById('host');
    const ctx = {
      api: {
        async get(url) {
          if (url.startsWith('/api/p/emotion/payload')) return payload.emotion;
          if (url === '/api/panic') return payload.panic;
          if (url === '/meta') return payload.meta;
          if (url.startsWith('/dims')) return payload.dims;
          throw new Error('unexpected url: ' + url);
        },
      },
    };
    await thmMod.cards[0].mount(host, ctx);

    assert.ok(doc.getElementById(STYLE_ID), '样式应按需注入');
    // Hero 弧形仪表 + 5档状态 + 较昨日 + 姿态卡 + shell_fx 类
    assert.ok(host.querySelector('.thm-hero.card.pv-card'), 'Hero 卡片应接入 .card.pv-card');
    assert.ok(host.querySelector('svg.thm-gauge-svg linearGradient stop'), 'Hero SVG 应包含渐变频谱');
    assert.equal(host.querySelector('.thm-gauge-val').textContent, '77.59');
    assert.equal(host.querySelector('.thm-band').textContent, '过热');
    assert.deepEqual(
      Array.from(host.querySelectorAll('.thm-zone-chip b')).map((n) => n.textContent),
      ['冰点', '偏冷', '中性', '偏热', '过热']
    );
    assert.ok(host.querySelector('.thm-overview.card.pv-card .thm-posture .thm-do-v'), '合并概览卡应包含操作姿态');
    assert.equal(host.querySelectorAll('.thm-overview .thm-kpi-strip .thm-k').length, 3, '合并概览卡应包含 3 列核心 KPI');
    assert.ok(host.querySelector('.thm-hero-stage .thm-hero-side .thm-sig-card .thm-sig'), '信号→动作卡片应上提至首屏右列');

    // 前一日淡色对比条：Hero 双条 + 右侧 3 张 KPI 卡 + 4 维拆解标尺
    assert.ok(host.querySelector('.thm-hero-cmp .thm-cmp-track.is-prev .thm-cmp-fill.is-prev'), 'Hero 应渲染前日淡色对比条');
    assert.equal(host.querySelectorAll('.thm-k .thm-mini-track.is-prev .thm-mini-fill.is-prev').length, 2, '恐慌广度与成交额应各渲染一条前日淡色条');
    assert.ok(host.querySelector('.thm-k .thm-breadth-split.is-prev .thm-breadth-up.is-prev'), '上涨/下跌家数应渲染前日淡色涨跌占比条');

    // 维度拆解 Bento 网格 + 水平 250 日分位标尺 + 前日淡色对比条与图例
    const dimCards = host.querySelectorAll('.thm-dim-card.card.pv-card');
    assert.equal(dimCards.length, 4);
    assert.equal(host.querySelectorAll('.thm-dim-card .thm-dim-legend').length, 4, '4 张维度卡顶部应带今日/前日图例');
    const rulers = host.querySelectorAll('.thm-ruler-row');
    assert.equal(rulers.length, 15, '4 维共 15 个子项全部展示为水平分位标尺');
    // 广度跌停家数按实际家数分位正向展示：无「反向」徽标、条宽=实际分位 61.8%、右侧绿色警示区
    const dtRow = host.querySelector('.thm-ruler-row[data-item-key="dt_total"]');
    assert.equal(dtRow.querySelector('.thm-ruler-tag.is-inv'), null, '跌停家数不应显示「反向」标签');
    assert.equal(dtRow.querySelector('.thm-ruler-fill').style.width, '61.8%', '跌停家数条宽应按实际分位 61.8% 展示');
    assert.ok(dtRow.querySelector('.thm-ruler-zone-down-high'), '跌停家数轨道应带右侧绿色高位警示区');
    // 接力炸板率按实际炸板率分位正向展示：无「反向」徽标、条宽=实际分位 31.4%、右侧绿色警示区
    const burstRow = host.querySelector('.thm-ruler-row[data-item-key="burst"]');
    assert.equal(burstRow.querySelector('.thm-ruler-tag.is-inv'), null, '炸板率不应显示「反向」标签');
    assert.equal(burstRow.querySelector('.thm-ruler-fill').style.width, '31.4%', '炸板率条宽应按实际分位 31.4% 展示');
    assert.ok(burstRow.querySelector('.thm-ruler-zone-down-high'), '炸板率轨道应带右侧绿色高位警示区');
    assert.ok(host.querySelector('.thm-ruler-row[data-item-key="promotion"] .thm-ruler-track.is-empty'));
    for (const key of ['up_ratio', 'zt_total', 'dt_total', 'median_pct', 'height', 'lb2plus', 'burst', 'amount', 'main_ratio']) {
      assert.ok(
        host.querySelector('.thm-ruler-row[data-item-key="' + key + '"] .thm-ruler-prev-track .thm-ruler-prev-fill'),
        '维度项 ' + key + ' 应渲染前日淡色对比条'
      );
    }
    for (const key of ['promotion', 'northbound', 'dev20', 'dev60', 'gap250']) {
      assert.equal(
        host.querySelector('.thm-ruler-row[data-item-key="' + key + '"] .thm-ruler-prev-track'),
        null,
        '无历史序列维度项 ' + key + ' 不得编造前日条'
      );
    }

    // 60 日趋势 SVG 图 + 玻璃渐变 + 冰点/过热参考带 + 悬浮十字光标
    const chartSvg = host.querySelector('svg.thm-chart');
    assert.ok(chartSvg.querySelector('path.thm-score-area'), '应有玻璃渐变面积填充路径');
    assert.ok(chartSvg.querySelector('rect.thm-zone-ice'), '应有冰点参考区间带');
    assert.ok(chartSvg.querySelector('rect.thm-zone-hot'), '应有过热参考区间带');

    const tip = host.querySelector('.thm-tip');
    const crossV = chartSvg.querySelector('.thm-cross-v');
    assert.equal(tip.style.display, 'none');
    assert.equal(crossV.style.display, 'none');

    // 模拟鼠标移动触发悬浮十字光标与日期详情卡
    chartSvg.dispatchEvent(new dom.window.MouseEvent('mousemove', { clientX: 280, bubbles: true }));
    assert.equal(tip.style.display, '');
    assert.equal(crossV.style.display, '');
    assert.match(tip.querySelector('.thm-tip-h b').textContent, /^\d{4}-\d{2}-\d{2}$/);

    // 模拟鼠标移出隐藏
    chartSvg.dispatchEvent(new dom.window.MouseEvent('mouseleave', { bubbles: true }));
    assert.equal(tip.style.display, 'none');
    assert.equal(crossV.style.display, 'none');

    await thmMod.cards[0].unmount();
  } finally {
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
    dom.window.close();
  }
});

test('JSDOM：/api/panic 旧行回落时恐慌与成交额标缺不补 0', async () => {
  const payload = makeSamplePayloads({ stalePanic: true, score: 8.26 });
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  try {
    const host = dom.window.document.getElementById('host');
    let dimsQuery = '';
    const ctx = {
      api: {
        async get(url) {
          if (url.startsWith('/api/p/emotion/payload')) return payload.emotion;
          if (url === '/api/panic') return payload.panic;
          if (url === '/meta') return payload.meta;
          if (url.startsWith('/dims')) { dimsQuery = url; return payload.dims; }
          throw new Error('unexpected url: ' + url);
        },
      },
    };
    await thmMod.cards[0].mount(host, ctx);
    assert.equal(host.querySelector('.thm-band').textContent, '冰点');
    assert.ok(!dimsQuery.includes('panic_median'), '旧行恐慌不应透传给 /dims');
    const kpiVals = Array.from(host.querySelectorAll('.thm-k .thm-k-v b')).map((n) => n.textContent);
    assert.deepEqual(kpiVals.slice(0, 1), ['缺'], '旧行回落时恐慌广度必须标缺');
    assert.equal(kpiVals[2], '缺', '旧行回落时成交额必须标缺');
    await thmMod.cards[0].unmount();
  } finally {
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
    dom.window.close();
  }
});

test('JSDOM：无前日数据时不编造也不渲染任何前日淡色对比条', async () => {
  const payload = makeSamplePayloads();
  payload.emotion.history = [payload.emotion.today];
  payload.panic.series = [];
  payload.dims.flow_series = [];
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  try {
    const host = dom.window.document.getElementById('host');
    const ctx = {
      api: {
        async get(url) {
          if (url.startsWith('/api/p/emotion/payload')) return payload.emotion;
          if (url === '/api/panic') return payload.panic;
          if (url === '/meta') return payload.meta;
          if (url.startsWith('/dims')) return payload.dims;
          throw new Error('unexpected url: ' + url);
        },
      },
    };
    await thmMod.cards[0].mount(host, ctx);
    assert.equal(host.querySelectorAll('.thm-cmp-track.is-prev').length, 0);
    assert.equal(host.querySelectorAll('.thm-mini-track.is-prev').length, 0);
    assert.equal(host.querySelectorAll('.thm-breadth-split.is-prev').length, 0);
    assert.equal(host.querySelectorAll('.thm-ruler-prev-track').length, 0);
    await thmMod.cards[0].unmount();
  } finally {
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
    dom.window.close();
  }
});

test('JSDOM：v2.0 盘中实时态（早盘初期护栏 / 进度徽标 / 因子1透明进度 / 昨涨停溢价 / 晋级明细 / 跨日基线 / panicFresh 同日解除旧态）', async () => {
  const payload = makeSamplePayloads({ score: 18.4 });
  const liveDate = '20261214';
  const prevCloseDate = '20261211';
  payload.emotion.asof = liveDate;
  payload.emotion.caliber_version = 'v2.0';
  payload.emotion.caliber_revised = '2026-12-14';
  payload.emotion.is_live = true;
  payload.emotion.live_phase = 'INTRADAY';
  payload.emotion.live_time = '09:38';
  payload.emotion.live_progress = 0.34;
  payload.emotion.live_early = true;
  payload.emotion.premium = { mean: 2.35, median: 1.4, win_rate: 0.68, base: 50, open_mean: 1.9 };
  payload.emotion.preopen_premium = null;
  payload.emotion.today = {
    ...payload.emotion.today,
    date: liveDate,
    score: 18.4,
    band: '冰点',
    up_cnt: 3361,
    zt_total: 18,
    is_live: true,
    live_phase: 'INTRADAY',
    live_time: '09:38',
    live_progress: 0.34,
    live_early: true,
    promotion_2b: 0.24,
    promotion_base: 50,
    promotion_label: '涨停连板率',
    promotions_detail: {
      all_zt: { rate: 0.24, hit: 12, base: 50 },
      b1_to_2: { rate: 0.175, hit: 7, base: 40 },
      b2plus: { rate: 0.5, hit: 5, base: 10 },
    },
    premium: { mean: 2.35, median: 1.4, win_rate: 0.68, base: 50, open_mean: 1.9 },
    factors: [
      { key: 'zt_total', raw: 18, threshold: 17.0, raw_threshold: 50, progress: 0.34, points: 0.4, participated: true },
    ],
  };
  payload.emotion.history[59] = { ...payload.emotion.history[59], date: liveDate, score: 18.4 };
  // 盘中 /api/panic 同日对齐 → 自动解除 panicStale
  payload.panic.trade_date = liveDate;
  payload.panic.mode = 'live';
  payload.panic.value = 19.5;
  payload.panic.state = '冰点';
  payload.panic.volume = { kind: 'est', amount: 1.35e12, prev_day_amount: 1.50e12, ratio: 0.9, percentile: 42.0 };
  payload.panic.items[1].count = 3743;
  // dims 历史基线仍在 T-1 收盘日
  payload.dims.asof = prevCloseDate;

  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  const prevSetInterval = globalThis.setInterval;
  const prevClearInterval = globalThis.clearInterval;
  const scheduled = [];
  const cleared = [];
  let nextTid = 100;
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.setInterval = (fn, ms) => { const id = ++nextTid; scheduled.push({ id, fn, ms }); return id; };
  globalThis.clearInterval = (id) => { cleared.push(id); };
  try {
    const host = dom.window.document.getElementById('host');
    let dimsUrl = '';
    const ctx = {
      api: {
        async get(url) {
          if (url.startsWith('/api/p/emotion/payload')) return payload.emotion;
          if (url === '/api/panic') return payload.panic;
          if (url === '/meta') return payload.meta;
          if (url.startsWith('/dims')) { dimsUrl = url; return payload.dims; }
          throw new Error('unexpected url: ' + url);
        },
      },
    };
    await thmMod.cards[0].mount(host, ctx);

    // 顶栏实时态、进度徽标与早盘警示徽标
    assert.equal(host.querySelector('.thm-bar-stamp b').textContent, '2026-12-14 盘中实时 09:38');
    assert.equal(host.querySelector('.thm-live-prog').textContent, '进度 34%');
    assert.equal(host.querySelector('.thm-live-early').textContent, '早盘初期·波动大');

    // 早盘初期护栏：即使 score=18.4 且 panic=19.5，也不触发冰点硬警报，显示「早盘观察」
    assert.equal(host.querySelector('.thm-posture .thm-do-v').textContent, '早盘观察');
    assert.ok(host.querySelector('.thm-posture .thm-do-why').textContent.includes('待 09:45 后确认'));

    // 盘中 panic 同日对齐：自动解除 panicStale，恐慌广度与成交额有读数且透传给 /dims
    const kpiVals = Array.from(host.querySelectorAll('.thm-k .thm-k-v b')).map((n) => n.textContent);
    assert.equal(kpiVals[0], '19.5');
    assert.ok(dimsUrl.includes('panic_median='), '同日对齐时应透传 panic_median 给 /dims');
    assert.ok(dimsUrl.includes('promo_label='), '应透传主口径名称 promo_label');

    // 因子 1 实时进度透明展示
    const ztProg = host.querySelector('.thm-zt-progress[data-factor-key="zt_total"]');
    assert.ok(ztProg, '应渲染因子 1 盘中实时进度条');
    assert.ok(ztProg.textContent.includes('实时 18 家 / 同时段预期 17 家（进度 34%）'));

    // 昨涨停溢价条带（红涨绿跌、中位涨、红盘胜率、样本）
    const premBar = host.querySelector('.thm-premium-bar[data-premium-mode="live"]');
    assert.ok(premBar, '应渲染昨涨停溢价条带');
    assert.equal(premBar.querySelector('[data-prem-key="mean"] .thm-prem-val').textContent, '+2.35%');
    assert.ok(premBar.querySelector('[data-prem-key="mean"] .thm-prem-val').classList.contains('thm-up'));
    assert.equal(premBar.querySelector('[data-prem-key="median"] .thm-prem-val').textContent, '+1.40%');
    assert.equal(premBar.querySelector('[data-prem-key="win_rate"] .thm-prem-val').textContent, '68.0%');
    assert.equal(premBar.querySelector('[data-prem-key="base"] .thm-prem-val').textContent, '50 只');

    // dimsHead 右侧动态主口径分母 + 1进2 / >=2板微标 + tooltip
    assert.equal(host.querySelector('.thm-promo-base').textContent, '昨日全涨停分母 50 只');
    assert.ok(host.querySelector('.thm-promo-base').title.includes('12/50'));
    const sub12 = host.querySelector('.thm-promo-sub[data-promo-tier="b1_to_2"]');
    const sub2p = host.querySelector('.thm-promo-sub[data-promo-tier="b2plus"]');
    assert.equal(sub12.textContent, '1进2 17.5%');
    assert.ok(sub12.title.includes('7/40'));
    assert.equal(sub2p.textContent, '≥2板 50.0%');
    assert.ok(sub2p.title.includes('5/10'));

    // 跨日维度提示徽标
    const crossPill = host.querySelector('.thm-dims-crossday');
    assert.ok(crossPill, 'is_live 且 dims.asof < today.date 时应显示跨日基线提示');
    assert.equal(crossPill.textContent, '历史分位基线 T-1 收盘');

    // v2.0 上涨家数双口径核对（沪深非ST vs 全A）：不误报「不一致，需查源」
    const alertsText = Array.from(host.querySelectorAll('.thm-a')).map((n) => n.textContent).join('\n');
    assert.ok(alertsText.includes('emotion(沪深非ST) 3361 / panic(全A) 3743（沪深非ST vs 全A 口径差异正常）'));
    assert.ok(!alertsText.includes('不一致，需查源'), 'v2.0 正常子集差异不应误报不一致');

    // 60s 静默轮询定时器：实时态启动 1 个 60000ms 定时器；unmount 彻底清理
    assert.equal(scheduled.length, 1);
    assert.equal(scheduled[0].ms, 60000);
    await thmMod.cards[0].unmount();
    assert.ok(cleared.includes(scheduled[0].id), 'unmount 必须 clearInterval');
  } finally {
    globalThis.setInterval = prevSetInterval;
    globalThis.clearInterval = prevClearInterval;
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
    dom.window.close();
  }
});

test('JSDOM：PREOPEN 竞价观察与开盘溢价 + POST_CLOSE_LIVE + 缺失溢价标缺 + 定时器生命周期清理', async () => {
  const payload = makeSamplePayloads({ score: 52.0 });
  payload.emotion.is_live = false;
  payload.emotion.live_phase = 'PREOPEN';
  payload.emotion.live_time = '09:27';
  payload.emotion.preopen_premium = { mean: -0.85, median: -1.1, win_rate: 0.35, base: 40, open_mean: -0.85 };
  payload.emotion.today.premium = { mean: 3.2, median: 2.0, win_rate: 0.8, base: 55, open_mean: 2.5 };

  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  const prevSetInterval = globalThis.setInterval;
  const prevClearInterval = globalThis.clearInterval;
  const scheduled = [];
  const cleared = [];
  let nextTid = 200;
  let emotionCalls = 0;
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.setInterval = (fn, ms) => { const id = ++nextTid; scheduled.push({ id, fn, ms }); return id; };
  globalThis.clearInterval = (id) => { cleared.push(id); };
  try {
    const host = dom.window.document.getElementById('host');
    let curEmotion = payload.emotion;
    const ctx = {
      api: {
        async get(url) {
          if (url.startsWith('/api/p/emotion/payload')) { emotionCalls += 1; return curEmotion; }
          if (url === '/api/panic') return payload.panic;
          if (url === '/meta') return payload.meta;
          if (url.startsWith('/dims')) return payload.dims;
          throw new Error('unexpected url: ' + url);
        },
      },
    };

    // 1) PREOPEN 态：保留 收盘 + 竞价观察，优先显示 preopen_premium 并标「开盘溢价」，启用 60s 轮询
    await thmMod.cards[0].mount(host, ctx);
    assert.ok(host.querySelector('.thm-bar-stamp b').textContent.endsWith(' 收盘'));
    assert.equal(host.querySelector('.thm-live-preopen').textContent, '竞价观察');
    const premPre = host.querySelector('.thm-premium-bar[data-premium-mode="preopen"]');
    assert.ok(premPre, '竞价态应以 preopen 模式渲染昨涨停溢价');
    assert.ok(premPre.textContent.includes('开盘溢价'));
    assert.equal(premPre.querySelector('[data-prem-key="mean"] .thm-prem-val').textContent, '-0.85%');
    assert.ok(premPre.querySelector('[data-prem-key="mean"] .thm-prem-val').classList.contains('thm-down'));
    assert.equal(premPre.querySelector('[data-prem-key="win_rate"] .thm-prem-val').textContent, '35.0%');
    assert.equal(premPre.querySelector('[data-prem-key="base"] .thm-prem-val').textContent, '40 只');
    assert.equal(scheduled.length, 1, 'PREOPEN 应开启 60s 静默轮询');

    // 2) 切换到 POST_CLOSE_LIVE 且 premium 缺失 → 触发一次轮询回调：先清旧定时器再建新定时器，溢价诚实标缺
    curEmotion = {
      ...payload.emotion,
      is_live: true,
      live_phase: 'POST_CLOSE_LIVE',
      live_time: '15:00',
      live_progress: 1.0,
      live_early: false,
      premium: null,
      preopen_premium: null,
      today: {
        ...payload.emotion.today,
        is_live: true,
        live_phase: 'POST_CLOSE_LIVE',
        live_time: '15:00',
        live_progress: 1.0,
        live_early: false,
        premium: null,
      },
    };
    const firstTid = scheduled[0].id;
    scheduled[0].fn();
    // 等待异步轮询完成
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(emotionCalls >= 2);
    assert.ok(cleared.includes(firstTid), '重绘轮询前必须清理旧定时器');
    assert.equal(scheduled.length, 2);
    assert.ok(host.querySelector('.thm-bar-stamp b').textContent.includes('盘后实时 15:00'));
    assert.equal(host.querySelector('.thm-live-prog'), null, 'progress === 1 不显示进度微标');
    const premMiss = host.querySelector('.thm-premium-bar');
    assert.equal(premMiss.querySelector('[data-prem-key="mean"] .thm-prem-val').textContent, '缺');
    assert.equal(premMiss.querySelector('[data-prem-key="win_rate"] .thm-prem-val').textContent, '缺');
    assert.equal(premMiss.querySelector('[data-prem-key="base"] .thm-prem-val').textContent, '缺');

    // 3) 切换到收盘静态 CLOSE：清理定时器且不再新建任何定时器
    const secondTid = scheduled[1].id;
    curEmotion = {
      ...payload.emotion,
      is_live: false,
      live_phase: 'CLOSE',
      live_time: null,
      live_progress: null,
      live_early: false,
      today: { ...payload.emotion.today, is_live: false, live_phase: 'CLOSE' },
    };
    scheduled[1].fn();
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(cleared.includes(secondTid), '切回 CLOSE 时必须清理实时定时器');
    assert.equal(scheduled.length, 2, '非实时态不得新建轮询定时器');

    // 4) 异常/无 today 文案同步包含 sentiment 与 kline / stock_names.json
    curEmotion = { ok: true, today: null };
    host.querySelector('.thm-btn').click();
    await new Promise((r) => setTimeout(r, 20));
    const errText = host.querySelector('.thm-msg').textContent;
    assert.ok(errText.includes('sentiment') && errText.includes('kline') && errText.includes('stock_names.json'));

    await thmMod.cards[0].unmount();
  } finally {
    globalThis.setInterval = prevSetInterval;
    globalThis.clearInterval = prevClearInterval;
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
    dom.window.close();
  }
});

test('JSDOM：预警区与信号表同步因子3炸板率 ±20 钳位及盘中小样本保护（participated=false 不扣分不触发）', async () => {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  const prevSetInterval = globalThis.setInterval;
  const prevClearInterval = globalThis.clearInterval;
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.setInterval = () => 1;
  globalThis.clearInterval = () => {};
  try {
    const host = dom.window.document.getElementById('host');
    // 场景 A：炸板率 47.96%（51/98），后端因子3钳位 -20.00 → 预警必须印 -20.00（绝不印 -27.96），信号表触发
    const payloadA = makeSamplePayloads({ score: 60.72 });
    payloadA.emotion.today.zt_total = 51;
    payloadA.emotion.today.zt_ever = 98;
    payloadA.emotion.today.factors = [
      { key: 'burst', raw: 0.4796, threshold: 0.2, points: -20.0, participated: true },
    ];
    let curPayload = payloadA;
    const ctx = {
      api: {
        async get(url) {
          if (url.startsWith('/api/p/emotion/payload')) return curPayload.emotion;
          if (url === '/api/panic') return curPayload.panic;
          if (url === '/meta') return curPayload.meta;
          if (url.startsWith('/dims')) return curPayload.dims;
          throw new Error('unexpected url: ' + url);
        },
      },
    };
    await thmMod.cards[0].mount(host, ctx);
    const alertsA = Array.from(host.querySelectorAll('.thm-a')).map((n) => n.textContent).join('\n');
    assert.ok(alertsA.includes('炸板率 47.96%（>20%，因子3 -20.00）'), '炸板率扣分必须钳位为 -20.00: ' + alertsA);
    assert.ok(!alertsA.includes('-27.96'), '不得输出未钳位越界扣分 -27.96');
    const burstRowA = Array.from(host.querySelectorAll('.thm-sig tbody tr')).find((tr) => tr.children[0].textContent.includes('炸板率 >35%'));
    assert.equal(burstRowA.children[1].textContent, '触发');
    await thmMod.cards[0].unmount();
    host.textContent = '';

    // 场景 B：盘中 09:31 曾涨停 5 只（3/5 炸板 = 60%），后端 participated=false → 预警不报扣分且信号表不触发
    const payloadB = makeSamplePayloads({ score: 42.0 });
    payloadB.emotion.is_live = true;
    payloadB.emotion.live_phase = 'INTRADAY';
    payloadB.emotion.live_time = '09:31';
    payloadB.emotion.live_early = true;
    payloadB.emotion.today.is_live = true;
    payloadB.emotion.today.live_phase = 'INTRADAY';
    payloadB.emotion.today.zt_total = 2;
    payloadB.emotion.today.zt_ever = 5;
    payloadB.emotion.today.dt_total = 0;
    payloadB.emotion.today.factors = [
      { key: 'burst', raw: 0.6, threshold: 0.2, points: 0.0, participated: false },
    ];
    curPayload = payloadB;
    await thmMod.cards[0].mount(host, ctx);
    const alertsB = Array.from(host.querySelectorAll('.thm-a')).map((n) => n.textContent).join('\n');
    assert.ok(!alertsB.includes('因子3'), 'participated=false 时预警区不得报因子3扣分: ' + alertsB);
    const burstRowB = Array.from(host.querySelectorAll('.thm-sig tbody tr')).find((tr) => tr.children[0].textContent.includes('炸板率 >35%'));
    assert.equal(burstRowB.children[1].textContent, '未触发', 'participated=false 时信号表炸板率 >35% 不得触发');
    await thmMod.cards[0].unmount();
  } finally {
    globalThis.setInterval = prevSetInterval;
    globalThis.clearInterval = prevClearInterval;
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
    dom.window.close();
  }
});

test('静态源码红线：零裸 hex / rgb / rgba，前端文件均 <= 600 行', () => {
  const files = [
    join(PLUGIN_DIR, 'frontend.js'),
    join(PLUGIN_DIR, 'frontend', 'css.js'),
    join(PLUGIN_DIR, 'frontend', 'helpers.js'),
    join(PLUGIN_DIR, 'frontend', 'live_panels.js'),
    join(PLUGIN_DIR, 'frontend', 'prev_bars.js'),
    join(PLUGIN_DIR, 'frontend', 'charts.js'),
    join(PLUGIN_DIR, 'frontend', 'sections.js'),
  ];
  for (const fp of files) {
    const src = readFileSync(fp, 'utf8');
    assert.ok(src.split(/\r?\n/).length <= 600, `${fp} 行数超 600`);
    assert.deepEqual(src.match(/#[0-9a-fA-F]{3,8}\b/g) || [], [], `${fp} 存在裸 hex`);
    assert.deepEqual(src.match(/rgba?\([^)]*\)/gi) || [], [], `${fp} 存在裸 rgb/rgba`);
  }
  // 校验前日对比条虚化与悬停显现口径
  assert.equal(prevToneMix('--temp-warm'), 'color-mix(in srgb, var(--temp-warm) 26%, var(--dim))');
  const cssText = CSS.join('\n');
  assert.ok(cssText.includes('.thm-ruler-prev-track{') && cssText.includes('height:2px') && cssText.includes('opacity:0.30'));
  assert.ok(cssText.includes('.thm-ruler-row:hover .thm-ruler-prev-track{opacity:0.78}'));
  assert.ok(cssText.includes('.thm-mini-track.is-prev{') && cssText.includes('height:2.5px') && cssText.includes('opacity:0.28'));
  assert.ok(cssText.includes('.thm-k:hover .thm-mini-track.is-prev{opacity:0.76}'));
  assert.ok(cssText.includes('.thm-breadth-split.is-prev{') && cssText.includes('opacity:0.26'));
  assert.ok(cssText.includes('.thm-k:hover .thm-breadth-split.is-prev{opacity:0.72}'));
  assert.ok(cssText.includes('.thm-cmp-track.is-prev{') && cssText.includes('height:3px') && cssText.includes('opacity:0.30'));
  assert.ok(cssText.includes('.thm-hero-cmp:hover .thm-cmp-track.is-prev{opacity:0.78}'));
  assert.ok(cssText.includes('.thm-cmp-leg.is-prev{color:var(--dim);opacity:0.54}'));
  assert.ok(cssText.includes('.thm-dim-legend{font-size:0.62rem;color:var(--dim);opacity:0.58;white-space:nowrap}'));

  // 校验 injectStyle 函数在 JSDOM 下可正常执行且幂等
  withDom((doc) => {
    injectStyle();
    injectStyle();
    assert.equal(doc.querySelectorAll('#' + STYLE_ID).length, 1);
    assert.equal(buildHeroCompareBar(null, null), null);
    assert.equal(buildPrevRulerTrack({ prevHeatPct: null }), null);
    assert.equal(buildPrevComparisonModel({}).score, null);
  });
});

test('JSDOM：两融净买 T-1 徽标/前日对比条渲染 + 上涨日两市成交额卡片分位回退 dims', async () => {
  const payload = makeSamplePayloads();
  payload.panic.volume.percentile = null;
  payload.dims.dims[2].items[0] = {
    key: 'amount', label: '量能（成交额/昨日）', raw: 0.87, unit: '×',
    direction: 'high_hot', percentile: 0.098, oriented: 0.098, base: 250, used: true, why: '',
  };
  payload.dims.dims[2].items[3] = {
    key: 'margin_net', label: '两融净买（全市场融资净买入）', raw: -90.04, unit: '亿',
    direction: 'high_hot', percentile: 0.218, oriented: 0.218, base: 250, used: true, why: '',
    t_minus_1: true, rz_net_pct_amt: -0.53, rz_bal_yi: 21969.8, asof: '20261211',
    prev_raw: 87.25, prev_percentile: 0.796,
  };
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    url: 'http://127.0.0.1:8810/',
  });
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  try {
    const host = dom.window.document.getElementById('host');
    const ctx = {
      api: {
        async get(url) {
          if (url.startsWith('/api/p/emotion/payload')) return payload.emotion;
          if (url === '/api/panic') return payload.panic;
          if (url === '/meta') return payload.meta;
          if (url.startsWith('/dims')) return payload.dims;
          throw new Error('unexpected url: ' + url);
        },
      },
    };
    await thmMod.cards[0].mount(host, ctx);
    const mgRow = host.querySelector('.thm-ruler-row[data-item-key="margin_net"]');
    assert.ok(mgRow, '应渲染 margin_net 行');
    assert.equal(mgRow.querySelector('.thm-ruler-lbl span').textContent, '两融净买');
    assert.equal(mgRow.querySelector('.thm-ruler-tag.is-t1').textContent, 'T-1');
    assert.ok(mgRow.title.includes('占成交 -0.53%'), 'tooltip 应含占成交: ' + mgRow.title);
    assert.ok(mgRow.title.includes('融资余额 21969.8 亿'), 'tooltip 应含融资余额: ' + mgRow.title);
    assert.ok(mgRow.querySelector('.thm-ruler-prev-track .thm-ruler-prev-fill'), '带 prev_raw/prev_percentile 时应渲染前日对比条');
    const amtKpiText = host.querySelectorAll('.thm-k .thm-k-d')[2].textContent;
    assert.ok(amtKpiText.includes('250日分位 9.8%'), '上涨日 panic.volume.percentile=null 应回退 dims.amount 分位: ' + amtKpiText);
    await thmMod.cards[0].unmount();
  } finally {
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
    dom.window.close();
  }
});

test('轻快照指纹与缺数据引导模型：健康态返回 null，缺失轻快照或短样本正确提示', async () => {
  const { snapshotSignature, buildGuideModel } = await import('../../frontend.js');
  const fullMeta = {
    refresh_script: 'thermometer_refresh',
    snapshots: {
      files: {
        index_880008: { exists: true, mtime: 1001 },
        margin_market: { exists: true, mtime: 1002 },
        dragon_market: { exists: true, mtime: 1003 },
      },
      missing: [],
      missing_count: 0,
    },
  };
  assert.equal(snapshotSignature(fullMeta), 'index_880008:1:1001|margin_market:1:1002|dragon_market:1:1003');
  assert.equal(buildGuideModel(fullMeta, { sentiment_rows: 260 }, { date: '2026-12-14' }), null);

  const missMeta = {
    refresh_script: 'thermometer_refresh',
    snapshots: {
      files: {
        index_880008: { exists: true, mtime: 1001 },
        margin_market: { exists: false, mtime: null },
        dragon_market: { exists: false, mtime: null },
      },
      missing: [
        { key: 'margin_market', label: '两融净买' },
        { key: 'dragon_market', label: '龙虎榜汇总' },
      ],
      missing_count: 2,
    },
  };
  const g1 = buildGuideModel(missMeta, { sentiment_rows: 260 }, { date: '2026-12-14' });
  assert.ok(g1 && g1.canSync && g1.title === '轻快照待补齐');
  assert.ok(g1.message.includes('两融净买、龙虎榜汇总'));

  const g2 = buildGuideModel(fullMeta, { sentiment_rows: 12 }, { date: '2026-12-14' });
  assert.ok(g2 && g2.shortHistory && g2.title === '历史样本不足');
  assert.ok(g2.message.includes('/setup'));
});
