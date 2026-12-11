// sector 主线雷达 v3 前端 JSDOM 单测
//   node projects/panel-v2/app/plugins/sector/tests/js/mainline_v3.test.mjs
import assert from 'node:assert/strict';
import * as path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN = path.resolve(HERE, '../..');
const ROOT = path.resolve(PLUGIN, '../../../..');
const require = createRequire(path.join(ROOT, 'package.json'));
const { JSDOM } = require('jsdom');

const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>');
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.Node = dom.window.Node;
globalThis.HTMLElement = dom.window.HTMLElement;

const ML = await import(new URL('../../frontend/mainline_view.js', import.meta.url).href);

function makeCtx(mainline) {
  const opened = [];
  const c = {
    mainline,
    mlFilter: 'active',
    mlScope: 'ALL',
    mlSort: 'score',
    mlQuery: '',
    _opened: opened,
    _openDetail(code, name, lv) { opened.push({ code, name, lv }); },
    _paintControls() {},
    _loadAll() {},
    _render() {
      document.body.textContent = '';
      document.body.append(ML.renderMainlineView(c));
    },
  };
  return c;
}

// 1. v3 主题赛道渲染 + 抽屉展开 + KPI 切换
{
  ML.ensureMlCss(document);
  assert.ok(document.getElementById('sector-mainline-css'));
  assert.ok(document.getElementById('sector-mainline-v3-css'));

  const v3Doc = {
    available: true,
    version: 'v3',
    v3_engine_version: 'ml_v3_prod_1.0',
    asof: '2026-12-10',
    amv_regime: { state: '空', asof: '2026-12-10' },
    mkt_state3: '转换',
    parasite_blocked_concepts: 38,
    macro_themes: [
      {
        theme_id: 'TH_01', rank: 1, theme_name: '啤酒·饮料制造', theme_grade: 'S', theme_score: 86.4, theme_pct: 3.1,
        lifecycle_stage: 'CROWDED_WARN', lifecycle_cn: '高位拥挤预警', crowd_score: 68.5, crowd_warn: true,
        echelon_health: 93.1, echelon_label: '梯队齐涨', ex_topK_breadth: 0.72, top3_ex_ret_5d: 4.5, n_sectors: 4,
        l2_sectors: [{ code: '881134.TI', name: '饮料制造', grade: 'S', score: 89.2, pct: 3.1 }],
        l3_sectors: [{ code: '884001.TI', name: '啤酒', grade: 'S', score: 88.0, pct: 3.5 }],
        core_concepts: [{ code: '885001.TI', name: '白酒概念', grade: 'A', score: 80.1, pct: 2.0 }],
        folded_parasite_concepts: ['蹭热度概念X'],
        u40_leaders: [{ code6: '601579', name: '会稽山', streak: 2, zt_15d: 3, pct: 6.2, leader_ew20: 0.71, is_micro_cap: false }],
        micro_cap_leaders: [{ code6: '000999', name: '微盘测试', streak: 3, zt_15d: 3, pct: 10.0, leader_ew20: 0.55, is_micro_cap: true }],
        core_mids: [{ code6: '600600', name: '青岛啤酒', rel_w_pct: 14.2, pct: 2.4, leader_ew20: 0.68, bias_ma20: 3.5 }],
      },
      {
        theme_id: 'TH_02', rank: 2, theme_name: '算力·半导体', theme_grade: 'A', theme_score: 79.1, theme_pct: 2.2,
        lifecycle_stage: 'EMERGING', lifecycle_cn: '起势萌芽', crowd_score: 35.0, crowd_warn: false,
        echelon_health: 75.0, echelon_label: '中军带队', ex_topK_breadth: 0.66, top3_ex_ret_5d: 3.2, n_sectors: 3,
        l2_sectors: [], l3_sectors: [], core_concepts: [], folded_parasite_concepts: [],
        u40_leaders: [], micro_cap_leaders: [], core_mids: [],
      },
      {
        theme_id: 'TH_03', rank: 3, theme_name: '机器人·自动化', theme_grade: 'A', theme_score: 77.5, theme_pct: 1.8,
        lifecycle_stage: 'MAIN_UP', lifecycle_cn: '主升发酵', crowd_score: 42.0, crowd_warn: false,
        echelon_health: 81.0, echelon_label: '梯队齐涨', ex_topK_breadth: 0.64, top3_ex_ret_5d: 2.8, n_sectors: 2,
        l2_sectors: [], l3_sectors: [], core_concepts: [], folded_parasite_concepts: [],
        u40_leaders: [], micro_cap_leaders: [], core_mids: [],
      },
    ],
    sectors: [
      {
        code: '881134.TI', name: '饮料制造', level: 'L2', grade: 'S', label: '拥挤', badge_key: 'accel',
        lifecycle_stage: 'CROWDED_WARN', crowd_score: 68.5, crowd_warn: true, ex_topK_breadth: 0.72,
        echelon_label: '梯队齐涨', mainline_score: 89.2, days_in_pool: 5, leaders: [], core_mids: [],
      },
      {
        code: '881199.TI', name: '高位退潮板块', level: 'L2', grade: 'C', label: '走坏', badge_key: 'broken',
        lifecycle_stage: 'TRUE_BROKEN', crowd_score: 75.0, crowd_warn: false, ex_topK_breadth: 0.30,
        mainline_score: 30.0, cooldown_left: 4, leaders: [], core_mids: [],
      },
    ],
    concept_clusters: [],
  };

  const c = makeCtx(v3Doc);
  c._render();

  assert.equal(c.mlFilter, 'themes', 'v3 默认应停在主线赛道视图');
  const cards = document.querySelectorAll('.ml-th-card');
  assert.equal(cards.length, 3, '应渲染 3 张主线赛道卡');
  assert.ok(document.querySelector('.ml-regime.trans'), '转换态应渲染 .trans 样式');
  assert.ok(document.querySelector('.role-badge.role-micro'), '微盘警示龙应渲染 .role-micro 徽标');

  // 抽屉默认折叠，点击后展开，点击子板块 chip 调 _openDetail
  const btn = cards[0].querySelector('[data-theme-drawer-toggle]');
  const drawer = cards[0].querySelector('.ml-th-drawer');
  assert.equal(drawer.hidden, true);
  btn.click();
  assert.equal(drawer.hidden, false);
  const subChip = drawer.querySelector('[data-open-sector="881134.TI"]');
  assert.ok(subChip);
  subChip.click();
  assert.equal(c._opened.length, 1);
  assert.equal(c._opened[0].code, '881134.TI');

  // 切到拥挤预警 KPI 和 精准避坑C KPI
  const kpiCrowded = document.querySelector('.ml-kpi.k-crowded');
  kpiCrowded.click();
  assert.equal(c.mlFilter, 'crowded');
  assert.equal(document.querySelectorAll('.ml-item').length, 1);

  const kpiBroken = document.querySelector('.ml-kpi.k-broken');
  kpiBroken.click();
  assert.equal(c.mlFilter, 'broken');
  assert.equal(document.querySelectorAll('.ml-item.is-broken').length, 1);
}

// 2. 空头防御日（0 条赛道）显式空仓收口提示
{
  const bearDoc = {
    available: true,
    version: 'v3',
    v3_engine_version: 'ml_v3_prod_1.0',
    asof: '2025-04-07',
    amv_regime: { state: '空', asof: '2025-04-07' },
    mkt_state3: '空',
    macro_themes: [],
    sectors: [],
    concept_clusters: [],
  };
  const c = makeCtx(bearDoc);
  c._render();
  const empty = document.querySelector('.ml-bear-empty');
  assert.ok(empty && empty.textContent.includes('空头防御日'), '空头零赛道应渲染防御收口提示');
}

// 3. v2 兼容回退
{
  const v2Doc = {
    available: true,
    asof: '2026-10-05',
    amv_regime: { state: '多', asof: '2026-10-05' },
    sectors: [
      { code: '881101.TI', name: '种植业', level: 'L2', grade: 'S', label: '主升', badge_key: 'accel', mainline_score: 85.0, days_in_pool: 3 },
    ],
    concept_clusters: [],
  };
  const c = makeCtx(v2Doc);
  c._render();
  assert.equal(c.mlFilter, 'active');
  assert.equal(document.querySelectorAll('.ml-item').length, 1);
}

console.log('mainline_v3.test.mjs PASS');
