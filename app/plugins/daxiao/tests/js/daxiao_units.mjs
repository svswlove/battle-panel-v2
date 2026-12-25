// 大霄观测 · 前端纯函数与单行同壳/价值好股池/PEG交叉印章单测（node，无网络）
//   node app/plugins/daxiao/tests/js/daxiao_units.mjs
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import daxiaoMod, { tempOf, zoneOf, indexCodeMeta, buildValuationCrossMap } from '../../frontend.js';
import { TABS } from '../../frontend/helpers.js';

const HERE = dirname(fileURLToPath(import.meta.url));
let failed = 0;
function eq(name, got, want) {
  const g = JSON.stringify(got);
  const w = JSON.stringify(want);
  if (g === w) { console.log('  ok   ' + name); return; }
  failed++;
  console.log('  FAIL ' + name + ' -> got ' + g + ', want ' + w);
}
function ok(name, cond) {
  if (cond) { console.log('  ok   ' + name); return; }
  failed++;
  console.log('  FAIL ' + name);
}

// 1. 三项加权（与 calc.py::temp_of 同值）
eq('沪深300：57.16 / 中性50 / 资金50 → 53.6', tempOf(57.16, 50, 50), 53.6);
eq('上证50：90.7 / 偏热70 / 资金63.33 → 79', tempOf(90.7, 70, (90 + 50 + 50) / 3), 79);
eq('25.2 / 50 / 50 → 37.6（半进位）', tempOf(25.2, 50, 50), 37.6);
eq('全 0 → 0（0 不当缺失）', tempOf(0, 0, 0), 0);
eq('全 100 → 100', tempOf(100, 100, 100), 100);
eq('缺 PE 分位 → null', tempOf(null, 50, 50), null);
eq('缺情绪 → null', tempOf(50, null, 50), null);
eq('缺资金 → null', tempOf(50, 50, null), null);

// 2. 四档（闭区间在低档）
eq('0 → 钻石底', zoneOf(0)[0], '钻石底区');
eq('25 → 钻石底', zoneOf(25)[0], '钻石底区');
eq('25.1 → 婴儿底', zoneOf(25.1)[0], '婴儿底区');
eq('45 → 婴儿底', zoneOf(45)[0], '婴儿底区');
eq('45.1 → 合理', zoneOf(45.1)[0], '合理区');
eq('65 → 合理', zoneOf(65)[0], '合理区');
eq('65.1 → 地球顶', zoneOf(65.1)[0], '地球顶区');
eq('缺失 → 缺失档', zoneOf(null)[0], '缺失');
eq('动作：钻石底', zoneOf(10)[1], '买入·重仓播种');
eq('动作：地球顶', zoneOf(90)[1], '卖出·摘熟苹果止盈');

// 3. 14 大核心指数后缀映射
eq('上证综指 000001 → 000001.SH(kline)', indexCodeMeta('000001'), { tsCode: '000001.SH', kline: true });
eq('科创50 000688 → 000688.SH(kline)', indexCodeMeta('000688'), { tsCode: '000688.SH', kline: true });
eq('沪深300 000300 → 000300.SH(kline)', indexCodeMeta('000300'), { tsCode: '000300.SH', kline: true });
eq('中证500 000905 → 000905.SH(kline)', indexCodeMeta('000905'), { tsCode: '000905.SH', kline: true });
eq('中证1000 000852 → 000852.SH(kline)', indexCodeMeta('000852'), { tsCode: '000852.SH', kline: true });
eq('创业板指 399006 → 399006.SZ(kline)', indexCodeMeta('399006'), { tsCode: '399006.SZ', kline: true });
eq('北证50 899050 → 899050.BJ(kline)', indexCodeMeta('899050'), { tsCode: '899050.BJ', kline: true });
eq('中证全指 000985 → 000985.CSI(禁跳深市000985.SZ)', indexCodeMeta('000985'), { tsCode: '000985.CSI', kline: false });
eq('中证红利 000922 → 000922.CSI(禁跳深市000922.SZ)', indexCodeMeta('000922'), { tsCode: '000922.CSI', kline: false });
eq('科创创业50 931643 → 931643.CSI', indexCodeMeta('931643'), { tsCode: '931643.CSI', kline: false });
eq('中证2000 932000 → 932000.CSI', indexCodeMeta('932000'), { tsCode: '932000.CSI', kline: false });

// 4. 清爽 4 Tab 与跨体系 PEG × 预期修正交叉印章
eq('TABS 收敛为 4 栏', TABS.map((t) => t.label), ['底部区间', '指数位置', '价值好股池', '宏观经济']);
const crossMap = buildValuationCrossMap({
  ok: true,
  data: {
    pool: [
      { code: '600999', name: '招商证券', peg: 0.48, peg_cagr: 0.52, pe_fwd: 9.2, g_pct: 19.1, cagr_fwd2y_pct: 17.5, analyst_count: 14 },
      { code: '600519', name: '贵州茅台', peg: 1.85, peg_cagr: 1.92, pe_fwd: 21.0, g_pct: 11.3, cagr_fwd2y_pct: 10.9, analyst_count: 32 },
      { code: '000001', name: '平安银行', peg: 0.72, pe_fwd: 4.5, g_pct: 6.2, analyst_count: 18 },
      { code: '601318', name: '中国平安', peg: -1.2, pe_fwd: 7.1, g_pct: -8.5, analyst_count: 20 },
    ],
    revision: {
      ok: true,
      dist: { move_thr_pct: 0.5 },
      up_top: [{ code: '600999', chg_pct: 4.2, cls: 'up' }],
      down_top: [{ code: '600519', chg_pct: -3.6, cls: 'down' }],
    },
  },
});
eq('交叉印章：低 PEG + 预期上修', crossMap.get('600999')?.badge, 'PEG 0.48 · 预期上修');
eq('交叉印章：低 PEG + 预期上修非陷阱', crossMap.get('600999')?.isTrap, false);
eq('交叉印章：预期下修价值陷阱识别', crossMap.get('600519')?.badge, '⚠ PEG 1.85 · 预期下修');
eq('交叉印章：预期下修标记 isTrap=true', crossMap.get('600519')?.isTrap, true);
eq('交叉印章：未入极值榜标为未上榜', crossMap.get('000001')?.badge, 'PEG 0.72 · 未上榜');
eq('交叉印章：负增但未入下修榜标为预期负增', crossMap.get('601318')?.badge, 'PEG -1.20 · 预期负增');
eq('交叉印章：负增未入下修榜 isTrap=false', crossMap.get('601318')?.isTrap, false);
eq('交叉印章：404 或失败响应静默返回空 Map', buildValuationCrossMap(null).size, 0);
eq('交叉印章：ok=false 静默返回空 Map', buildValuationCrossMap({ ok: false }).size, 0);

// 5. JSDOM 集成校验：单行紧凑顶栏、价值好股池三视图一键切换、点击任一标的弹九维/好股拆解、404 静默降级
function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* walk up */ }
  let cur = HERE;
  while (true) {
    const cand = join(cur, 'node_modules', 'jsdom');
    if (existsSync(cand)) return req(cand);
    const parent = dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  return null;
}

const jsdomPkg = loadJsdom();
if (jsdomPkg) {
  const { JSDOM } = jsdomPkg;
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="stage"><div id="host"></div></div></body></html>', { url: 'http://127.0.0.1:8810/' });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.MouseEvent = dom.window.MouseEvent;
  globalThis.window.requestAnimationFrame = () => 1;
  globalThis.window.cancelAnimationFrame = () => {};

  const mockDx = {
    schema: 1,
    generated_at: '2026-12-24 16:20:00',
    branch1: { as_of: '2026-12-24', temp: 38.5, index_close: 3980.2, factors: [], series: { dates: ['2026-12-23', '2026-12-24'], temp: [37.0, 38.5], close: [3950, 3980] } },
    branch2: { as_of: '2026-12-24', rows: [{ code: '000300', name: '沪深300', type: '宽基', close: 3980.2, pe: 12.6, pe_pct: 42.0, sig: { cap: '增持', hj: '入场', sb: '不动', emo: '偏冷' } }] },
    branch3: {
      as_of: '2026-12-24 16:15',
      slider_default: { emo: 75, cap: 10 },
      rows: [
        { code: '600999', ts_code: '600999.SH', name: '招商证券', market: '沪市主板', price: 15.29, chg: 1.2, pe: 6.41, pb: 1.01, pb_ratio: 1.08, div: 4.03, pe_pct: 12.4, dist_low: 6.8, baby: '贴合婴儿底', mcap: 1329 },
        { code: '600519', ts_code: '600519.SH', name: '贵州茅台', market: '沪市主板', price: 1539.8, chg: -0.5, pe: 23.4, pb: 8.2, pb_ratio: 1.25, div: 3.45, pe_pct: 38.0, dist_low: 12.0, baby: '已脱离底部', mcap: 19248 },
        { code: '000001', ts_code: '000001.SZ', name: '平安银行', market: '深市主板', price: 12.06, chg: -0.3, pe: 4.48, pb: 0.49, pb_ratio: 1.18, div: 5.05, pe_pct: 72.2, dist_low: 23.8, baby: '已脱离底部', mcap: 2340 },
      ],
    },
    branch4: {
      as_of: '20261224',
      report_max: '2026-09-30',
      dims: [
        { key: 'valuation', label: '估值历史分位', weight: 0.28 },
        { key: 'roe', label: 'ROE水平与稳定性', weight: 0.15 },
        { key: 'dividend', label: '分红综合水平', weight: 0.15 },
      ],
      rows: [
        { code: '600999', ts_code: '600999.SH', name: '招商证券', score: 85.4, grade: '极品好股', action: '重点关注/逢低布局', stars: 4.3, partial: false, dims: { valuation: 99.6, roe: 59.6, dividend: 76.6 }, raw: { pe: 6.41, pb: 1.01, div: 4.03, roe: 14.5, mcap: 1329, report_date: '2026-09-30' } },
        { code: '600519', ts_code: '600519.SH', name: '贵州茅台', score: 78.6, grade: '优质好股', action: '持有观察', stars: 4.0, partial: false, dims: { valuation: 75.0, roe: 96.0, dividend: 84.0 }, raw: { pe: 23.4, pb: 8.2, div: 3.45, roe: 23.8, mcap: 19248, report_date: '2026-09-30' } },
      ],
    },
    macro: { as_of: '2026-11', indicators: [{ key: 'pmi', name: '制造业PMI', cat: '景气前瞻', latest: 50.3, mom: 0.2, threshold: 50, unit: '', series: { '2026-10': 50.1, '2026-11': 50.3 } }] },
  };

  let val404 = false;
  const api = {
    get(p) {
      if (p === '/meta') return Promise.resolve({ ok: true, available: true, branches: { branch1: { stale: false }, branch3: { stale: false } } });
      if (p === '/latest') return Promise.resolve(mockDx);
      if (p === '/api/p/valuation/data') {
        if (val404) return Promise.reject(Object.assign(new Error('404'), { status: 404 }));
        return Promise.resolve({
          ok: true,
          data: {
            pool: [
              { code: '600999', peg: 0.48, pe_fwd: 9.2, g_pct: 19.1, analyst_count: 14 },
              { code: '600519', peg: 1.85, pe_fwd: 21.0, g_pct: 11.3, analyst_count: 32 },
            ],
            revision: { ok: true, dist: { move_thr_pct: 0.5 }, up_top: [{ code: '600999', chg_pct: 4.2, cls: 'up' }], down_top: [{ code: '600519', chg_pct: -3.6, cls: 'down' }] },
          },
        });
      }
      return Promise.reject(new Error('unexpected ' + p));
    },
  };

  try {
    const card = Object.assign({}, daxiaoMod.cards[0]);
    const host = document.getElementById('host');
    await card.mount(host, { api });

    ok('单行紧凑顶栏：.dx-tabs-bar 内联于 .dx-banner-title-row Dock 插槽内', !!host.querySelector('.dx-banner.card.pv-card .dx-banner-title-row .dx-tabs-bar'));
    eq('渲染 4 个主 Tab', host.querySelectorAll('.dx-tab').length, 4);
    ok('fixed 弹窗层 .dx-modal-scrim 独立于全部 .dx-pane 容器之外', Array.from(host.querySelectorAll('.dx-pane')).every((p) => !p.contains(host.querySelector('[data-modal="score"]'))));

    // 切到第 3 Tab「价值好股池」
    host.querySelector('.dx-tab[data-tab="3"]').click();
    eq('好股列表完整保留 3 只好股票', host.querySelectorAll('[data-b3-tbody="1"] tr[data-raw-code]').length, 3);
    ok('好股列表命中 PEG 预期上修微标', host.querySelector('[data-b3-tbody="1"] [data-peg-cross="600999"]')?.textContent.includes('PEG 0.48 · 预期上修'));
    ok('好股列表命中预期下修陷阱警示微标', host.querySelector('[data-b3-tbody="1"] [data-peg-cross="600519"]')?.textContent.includes('PEG 1.85 · 预期下修'));

    // 一键排除预期下修陷阱
    host.querySelector('[data-b3scope="notrap"]').click();
    eq('排掉预期下修后剩余 2 只非陷阱好股', host.querySelectorAll('[data-b3-tbody="1"] tr[data-raw-code]').length, 2);
    host.querySelector('[data-b3scope="all"]').click();

    // 点击九维评分池标的弹出九维拆解弹窗
    host.querySelector('[data-b3-tbody="1"] tr[data-raw-code="600999"] [data-score-detail="600999"]').click();
    const modal = host.querySelector('[data-modal="score"]');
    ok('点击九维标的弹出九维评分拆解弹窗', !modal.hidden && modal.textContent.includes('招商证券') && modal.textContent.includes('估值历史分位'));
    modal.querySelector('[data-modal-close="1"]').click();
    ok('关闭弹窗成功', modal.hidden);

    // 点击仅在好股池（不在 80 只九维池）的标的同样弹出价值拆解弹窗
    host.querySelector('[data-b3-tbody="1"] tr[data-raw-code="000001"] [data-score-detail="000001"]').click();
    ok('点击仅在好股池标的同样弹出价值拆解弹窗', !modal.hidden && modal.textContent.includes('平安银行') && modal.textContent.includes('好股票池'));
    modal.querySelector('[data-modal-close="1"]').click();

    // 一键切换评分卡与可选 3D 星图视图
    host.querySelector('[data-pv="cards"]').click();
    ok('切换评分卡视图：隐藏列表并显示评分卡墙且不展开 3D 星图', host.querySelector('[data-pool-list-sec="1"]').hidden && !host.querySelector('[data-pool-cards-sec="1"]').hidden && host.querySelector('[data-sphere-wrap="1"]').hidden);
    eq('评分卡墙展示 2 张卡片且带 PEG 交叉印章', host.querySelectorAll('.dx-sc-item').length, 2);
    host.querySelector('[data-pv="sphere"]').click();
    ok('切换可选 3D 星图视图：懒加载 SVG 球体', !host.querySelector('[data-sphere-wrap="1"]').hidden && !!host.querySelector('.dx-sphere-svg'));

    // 切到第 4 Tab「宏观经济」
    host.querySelector('.dx-tab[data-tab="4"]').click();
    ok('第 4 Tab 宏观经济正常渲染', host.querySelector('[data-pane="4"]').classList.contains('on') && host.querySelectorAll('.dx-macro-card').length === 1);

    // 验证 /api/p/valuation/data 404 时静默降级
    val404 = true;
    host.querySelector('[data-act="reload"]').click();
    await new Promise((r) => setTimeout(r, 20));
    eq('404 静默降级后好股池仍完整保留且零脏微标', host.querySelectorAll('[data-peg-cross]').length, 0);

    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.localStorage;
    delete globalThis.CustomEvent;
    delete globalThis.MouseEvent;
  }
}

if (failed) {
  console.log('\n' + failed + ' 项失败');
  process.exit(1);
}
console.log('\n全部通过');
