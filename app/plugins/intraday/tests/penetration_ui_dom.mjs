/**
 * 多指数龙队穿透率 · 3×3 同步矩阵 & 四大交互真 DOM 运行器（jsdom）。
 */
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = path.resolve(HERE, '../../../..');
const REPO = path.resolve(PANEL, '../..');
const JSDOM_API = path.join(REPO, 'node_modules', 'jsdom', 'lib', 'api.js');

const jsdomMod = await import(new URL('file:///' + JSDOM_API.replace(/\\/g, '/')));
const JSDOM = jsdomMod.JSDOM || (jsdomMod.default && jsdomMod.default.JSDOM);

const mod = await import(new URL('../../../web/shared/dragon_penetration.js', import.meta.url).href);
const matMod = await import(new URL('../../../web/shared/dragon_penetration_matrix.js', import.meta.url).href);
const chipMod = await import(new URL('../../../web/shared/dragon_penetration_chip.js', import.meta.url).href);

function parsePathFirstPoint(dAttr) {
  const m = String(dAttr || '').match(/M\s*([-+]?\d+(?:\.\d+)?),([-+]?\d+(?:\.\d+)?)/);
  return m ? { x: Number(m[1]), y: Number(m[2]) } : null;
}

function checkAllChartsLeftAligned(root) {
  const svgs = Array.from(root.querySelectorAll('[data-dp-svg-wrap] .dp-svg'));
  if (!svgs.length) return { count: 0, allHaveOrigin: false, maxDiffY: 999 };
  let allHaveOrigin = true;
  let maxDiffY = 0;
  svgs.forEach((svg) => {
    const origin = svg.querySelector('[data-dp-align-origin="1"]');
    if (!origin) {
      allHaveOrigin = false;
      maxDiffY = 999;
      return;
    }
    const paths = Array.from(svg.querySelectorAll('path'));
    // paths[0] = index close (right axis), paths[1] = main penetration (left axis)
    if (paths.length < 2) {
      maxDiffY = 999;
      return;
    }
    const pIdx = parsePathFirstPoint(paths[0].getAttribute('d'));
    const pPen = parsePathFirstPoint(paths[1].getAttribute('d'));
    const oy = Number(origin.getAttribute('data-dp-align-y0'));
    if (!pIdx || !pPen || !Number.isFinite(oy)) {
      maxDiffY = 999;
      return;
    }
    const diff = Math.max(Math.abs(pIdx.y - pPen.y), Math.abs(pPen.y - oy));
    if (diff > maxDiffY) maxDiffY = diff;
  });
  return { count: svgs.length, allHaveOrigin, maxDiffY: Number(maxDiffY.toFixed(3)) };
}

function genDates(count) {
  const out = [];
  const base = new Date('2026-08-01T00:00:00Z');
  let d = new Date(base);
  while (out.length < count) {
    const dow = d.getUTCDay();
    if (dow !== 0 && dow !== 6) {
      out.push(d.toISOString().slice(0, 10));
    }
    d = new Date(d.getTime() + 86400000);
  }
  return out;
}

function makePayload() {
  const dates = genDates(297); // 297 + 3 = 300 交易日，用于验证默认「近1年」= 250 日窗口
  dates.push('2026-12-10', '2026-12-11', '2026-12-14');

  const mkSeries = (basePen, baseIdx, isC = false) => {
    if (isC) {
      // Honest Grade C: only 2 quarterly anchors + 3 official SZSE daily points (>= 2026-12-10)
      return [
        { d: dates[10], p: 3.95, p_sh: null, p_alt: null, aum: 1650, idx: 2150, src: 'quarterly_anchor', anchor: true },
        { d: dates[45], p: 4.18, p_sh: null, p_alt: null, aum: 1780, idx: 2240, src: 'quarterly_anchor', anchor: true },
        { d: '2026-12-10', p: 4.52, p_sh: null, p_alt: null, aum: 1910, idx: 2310, src: 'official_szse', anchor: false },
        { d: '2026-12-11', p: 4.55, p_sh: null, p_alt: null, aum: 1925, idx: 2318, src: 'official_szse', anchor: false },
        { d: '2026-12-14', p: 4.58, p_sh: null, p_alt: null, aum: 1936, idx: 2323, src: 'official_szse', anchor: false },
      ];
    }
    return dates.map((d, i) => ({
      d,
      p: Number((basePen + Math.sin(i / 7) * 0.25 + i * 0.004).toFixed(2)),
      p_sh: Number((basePen * 0.8 + i * 0.003).toFixed(2)),
      p_alt: Number((basePen * 1.1 + i * 0.004).toFixed(2)),
      aum: Number((2000 + i * 12 + Math.sin(i / 4) * 35).toFixed(1)),
      idx: Number((baseIdx + i * 2.5 + Math.sin(i / 9) * 18).toFixed(2)),
      src: 'dual_official',
      anchor: false,
    }));
  };

  const defs = [
    ['all_a', '全A龙队宽基', '全A', '880008.SH', 'A', 3.1, 1200, '510300.SH', '沪深300ETF'],
    ['000300.SH', '沪深300', '沪深300', '000300.SH', 'A', 2.8, 3900, '510300.SH', '沪深300ETF'],
    ['000016.SH', '上证50', '上证50', '000016.SH', 'A', 4.2, 2650, '510050.SH', '上证50ETF'],
    ['000905.SH', '中证500', '中证500', '000905.SH', 'A', 2.4, 5800, '510500.SH', '中证500ETF'],
    ['000852.SH', '中证1000', '中证1000', '000852.SH', 'A', 1.9, 6100, '512100.SH', '中证1000ETF'],
    ['000688.SH', '科创50', '科创50', '000688.SH', 'A', 5.1, 980, '588000.SH', '科创50ETF'],
    ['399006.SZ', '创业板指', '创业板', '399006.SZ', 'A', 4.5, 2300, '159915.SZ', '创业板ETF'],
  ];

  const indices = {};
  defs.forEach(([id, name, short_name, index_code, grade, bp, bi, etfCode, etfName]) => {
    const series = mkSeries(bp, bi, grade === 'C');
    const last = series[series.length - 1];
    indices[id] = {
      id,
      name,
      short_name,
      index_code,
      precision_grade: grade,
      etf_count: 12,
      sh_share_pct: grade === 'C' ? 0 : 82.0,
      alt_label: id === '000300.SH' ? 'Z哥成分复算' : (id === 'all_a' ? '含中证A500广义宽基' : null),
      latest: {
        date: last.d,
        pen_pct: last.p,
        chg_1d_pp: 0.04,
        chg_5d_pp: 0.12,
        chg_20d_pp: 0.25,
        pen_sh_pct: last.p_sh,
        pen_alt_pct: last.p_alt,
        aum_yi: last.aum,
        sh_aum_yi: last.aum * 0.8,
        sz_aum_yi: last.aum * 0.2,
        denom_yi: 80000,
        index_close: last.idx,
        max_3y: { val: last.p, date: last.d },
        min_3y: { val: bp - 0.3, date: dates[0] },
        pctile_3y: 88.5,
      },
      style_breakdown: id === 'all_a' ? [
        { name: '大盘蓝筹', share_pct: 52.0, aum_yi: 7500, chg_5d_yi: 18.5 },
        { name: '中盘500', share_pct: 18.0, aum_yi: 2600, chg_5d_yi: 4.2 },
        { name: '小盘1000', share_pct: 12.0, aum_yi: 1700, chg_5d_yi: -2.1 },
        { name: '双创成长', share_pct: 18.0, aum_yi: 2500, chg_5d_yi: 6.8 },
      ] : null,
      series,
      top_etfs: [
        { code: etfCode, name: etfName, ex: etfCode.endsWith('.SH') ? 'SH' : 'SZ', aum_yi: 1200, shares_yi: 300, chg_1d_yi: 5.2, close: 3.95, huijin_note: '汇金重仓' },
      ],
    };
  });

  return {
    ok: true,
    available: true,
    schema: 1,
    meta: {
      as_of: '2026-12-14',
      share_release_note: '盘后22:00放数',
      registry_version: '1.0.0',
      holdings_report_anchor: '2025年报',
      next_audit_window: '2027-01下旬',
    },
    order: defs.map((d) => d[0]),
    indices,
    sentinel: {
      as_of: '2026-12-14',
      watch_indices: [{ id: '000510.CSI', name: '中证A500', pen_pct: 0.88, aum_yi: 2035.7 }],
      anomalies: [],
      volume_surges: {
        mode: 'live',
        asof: '14:35',
        progress_pct: 86.7,
        items: [
          {
            index_id: '000905.SH',
            short_name: '中证500',
            level: 'high',
            badge: '强放量',
            idx_amt_yi: 92.4,
            idx_avg20_yi: 68.3,
            idx_ratio: 2.15,
            idx_pct: 0.62,
            direction_tag: '放量拉升',
            resonant_count: 2,
            tags: ['折算量比2.2x', '2只共振'],
            lead_etf: { code: '159922', ts_code: '159922.SZ', name: '中证500ETF嘉实', amt_yi: 17.6, ratio: 2.43, pct: 0.6 },
          },
          {
            index_id: '000016.SH',
            short_name: '上证50',
            level: 'warn',
            badge: '尾盘集中',
            idx_amt_yi: 13.5,
            idx_avg20_yi: 38.6,
            idx_ratio: 0.35,
            idx_pct: -0.63,
            direction_tag: '护盘特征',
            resonant_count: 0,
            tags: ['510050 尾盘30m占23.6%'],
            lead_etf: { code: '510050', ts_code: '510050.SH', name: '上证50ETF华夏', amt_yi: 11.8, ratio: 0.32, pct: -0.63, tail30_ratio: 0.236 },
          },
        ],
      },
      excluded_indices: [{ code: '899050.BJ', name: '北证50', reason: '无成熟场内ETF' }],
      governance_notes: ['L1/L2/L3 治理规则'],
    },
    live: {
      available: true,
      asof: '10:30:00',
      etfs: [
        { code: '510300', name: '沪深300ETF', pct_chg: 0.65, amount_yi: 28.4 },
        { code: '588000', name: '科创50ETF', pct_chg: 1.85, amount_yi: 19.2 },
      ],
    },
  };
}

function makeIntradayPayload() {
  const times = [];
  for (let m = 31; m <= 59; m += 1) times.push('09:' + String(m).padStart(2, '0'));
  for (let m = 0; m <= 10; m += 1) times.push('10:' + String(m).padStart(2, '0'));
  const defs = [
    ['all_a', '全A龙队宽基', '全A', '880008.SH', '四象限汇总', 19, '510300', '沪深300ETF'],
    ['000300.SH', '沪深300', '沪深300', '000300.SH', '大盘蓝筹', 4, '510300', '沪深300ETF'],
    ['000016.SH', '上证50', '上证50', '000016.SH', '大盘蓝筹', 2, '510050', '上证50ETF'],
    ['000905.SH', '中证500', '中证500', '000905.SH', '中盘500', 3, '510500', '中证500ETF'],
    ['000852.SH', '中证1000', '中证1000', '000852.SH', '小盘1000', 4, '512100', '中证1000ETF'],
    ['000688.SH', '科创50', '科创50', '000688.SH', '双创成长', 3, '588000', '科创50ETF'],
    ['399006.SZ', '创业板指', '创业板', '399006.SZ', '双创成长', 3, '159915', '创业板ETF'],
  ];
  const indices = {};
  defs.forEach(([id, name, short_name, index_code, style, etf_count, code, etfName]) => {
    const isAll = id === 'all_a';
    const bars = times.map((t, k) => {
      // 在 09:41–09:45 制造 2.4x 放量（5m 柱 2.4x，不达新默认 3.0x），在 09:46–09:50 制造 3.6x 强放量（5m 柱达 3.6x、命中 ≥3指+正溢价横幅门槛）
      const base = isAll ? 2.0 : 0.4;
      let mult = 1.0;
      if (k >= 10 && k <= 14) mult = 2.4;
      if (k >= 15 && k <= 19) mult = 3.6;
      const a = Number((base * mult).toFixed(3));
      const idxPct = Number((k >= 10 && k <= 19 ? -0.45 : (0.15 + k * 0.01)).toFixed(2));
      const premBp = Number((k >= 10 && k <= 19 ? 14.5 : 3.2).toFixed(1));
      return { a, b: base, i: idxPct, e: Number((idxPct + premBp / 100).toFixed(2)), p: premBp };
    });
    indices[id] = {
      id,
      name,
      short_name,
      index_code,
      style,
      etf_count,
      etfs: [
        { code, ts_code: code + '.SH', name: etfName, index_name: short_name, amt_yi: 42.5, avg20_yi: 65.0, ratio: 2.1, pct: -0.35, prem_bp: 12.0 },
      ],
      summary: {
        amt_yi: isAll ? 186.4 : 42.5,
        base_cum_yi: isAll ? 120.0 : 25.0,
        avg20_yi: isAll ? 650.0 : 120.0,
        cum_ratio: 1.7,
        idx_pct: -0.35,
        basket_pct: -0.23,
        prem_bp: 12.0,
        peak_min_t: '09:50',
        peak_min_amt_yi: isAll ? 7.2 : 1.44,
        peak_min_ratio: 3.6,
        surge_bars_2x: 6,
      },
      bars,
    };
  });
  return {
    ok: true,
    available: true,
    schema: 1,
    meta: {
      date: '2026-12-15',
      asof: '10:10',
      is_live: true,
      is_postclose: false,
      sim_replay: false,
      baseline_source: '5d_same_min',
      bars_count: times.length,
      total_slots: 240,
      note: '盘中测试',
    },
    times,
    order: defs.map((d) => d[0]),
    indices,
    quadrants: [
      { name: '大盘蓝筹', amt_yi: 85.0, share_pct: 45.6, cum_ratio: 1.6, idx_pct: -0.3 },
      { name: '中盘500', amt_yi: 32.0, share_pct: 17.2, cum_ratio: 1.9, idx_pct: 0.4 },
      { name: '小盘1000', amt_yi: 28.0, share_pct: 15.0, cum_ratio: 1.5, idx_pct: 0.2 },
      { name: '双创成长', amt_yi: 41.4, share_pct: 22.2, cum_ratio: 1.8, idx_pct: 0.6 },
    ],
    timeline: [],
  };
}

function patchSvgRects(root, width = 420, height = 156) {
  root.querySelectorAll('.dp-svg').forEach((svg) => {
    svg.getBoundingClientRect = () => ({ left: 100, top: 50, width, height, right: 100 + width, bottom: 50 + height });
  });
}

async function run() {
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {
    pretendToBeVisual: true,
    url: 'http://127.0.0.1:8810/',
  });
  const doc = dom.window.document;
  globalThis.document = doc;
  globalThis.window = dom.window;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.AbortController = dom.window.AbortController || AbortController;

  const toasts = [];
  doc.addEventListener('panel:toast', (ev) => toasts.push(ev.detail));

  let docCtxMenuCount = 0;
  doc.addEventListener('contextmenu', () => { docCtxMenuCount += 1; });

  const payload = makePayload();
  const intraPayload = makeIntradayPayload();
  const apiUrls = [];
  const api = {
    async get(url) {
      apiUrls.push(String(url));
      if (String(url).includes('/penetration-intraday')) return intraPayload;
      return payload;
    },
  };
  const host = doc.getElementById('host');
  const inst = mod.createDragonPenetration(host, { api, mode: 'intraday' });
  await inst.load(true);
  patchSvgRects(host);

  const out = {};

  // 0. Intraday mode (default for mode='intraday') & all configurable settings
  const iGrid = host.querySelector('[data-dp-intra-matrix="1"]');
  const iChildren = Array.from(iGrid.children);
  const iCards = Array.from(host.querySelectorAll('[data-dp-mcard]'));
  const iViewBoxes = iCards.map((c) => c.querySelector('.dp-svg').getAttribute('viewBox'));
  const iStyleText = (doc.getElementById('shared-dragon-penetration-css') || {}).textContent || '';
  const iOverviewEl = iChildren[7];
  const iBannerVisible = Boolean(host.querySelector('[data-dp-intra-banner="1"]'));

  // Banner jump locks crosshair across all 7 intraday charts
  const jumpBtn = host.querySelector('[data-dp-banner-jump]');
  if (jumpBtn) jumpBtn.click();
  const bannerJumpCrossCount = Array.from(host.querySelectorAll('.dp-cross-x')).filter((el) => !el.hasAttribute('hidden')).length;

  // Banner dismiss hides current wave
  const disBtn = host.querySelector('[data-dp-banner-dismiss]');
  if (disBtn) disBtn.click();
  const bannerHiddenAfterDismiss = !host.querySelector('[data-dp-intra-banner="1"]');
  patchSvgRects(host);

  // Right-click on intraday chart card MUST bubble cleanly to document (for shell_ctxmenu!)
  const ctxCountBeforeIntra = docCtxMenuCount;
  const iChartCard = host.querySelector('[data-dp-mcard="000300.SH"]');
  const iChartWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  const iCtxEv = new dom.window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
  iChartWrap.dispatchEvent(iCtxEv);
  const intraRightClickBubbled = !iCtxEv.defaultPrevented && (docCtxMenuCount === ctxCountBeforeIntra + 1);
  docCtxMenuCount = 0; // reset counter for historical contextmenu test below

  const iFirstWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  iFirstWrap.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 165, clientY: 100 }));
  const iCrossVis = Array.from(host.querySelectorAll('.dp-cross-x')).filter((el) => !el.hasAttribute('hidden'));
  const iCrossXSet = new Set(iCrossVis.map((el) => el.getAttribute('x1')));
  iFirstWrap.dispatchEvent(new dom.window.MouseEvent('pointerleave', { bubbles: true }));

  const barsCount5m = host.querySelectorAll('[data-dp-chart-id="000300.SH"] .dp-intra-bar').length;
  const apiCountBeforeSettings = apiUrls.length;
  host.querySelector('[data-dp-intra-gran="1m"]').click();
  patchSvgRects(host);
  const barsCount1m = host.querySelectorAll('[data-dp-chart-id="000300.SH"] .dp-intra-bar').length;
  host.querySelector('[data-dp-intra-thresh="2"]').click();
  const surgeAt2x = host.querySelectorAll('[data-dp-chart-id="000300.SH"] .dp-intra-bar.is-surge').length;

  host.querySelector('[data-dp-intra-toggle="showPremium"]').click();
  const premRemovedWhenOff = host.querySelectorAll('[data-dp-chart-id="000300.SH"] .dp-intra-prem').length === 0;
  host.querySelector('[data-dp-intra-toggle="showBaseline"]').click();
  const baseRemovedWhenOff = host.querySelectorAll('[data-dp-chart-id="000300.SH"] .dp-intra-base').length === 0;
  host.querySelector('[data-dp-intra-toggle="showBanner"]').click();
  host.querySelector('[data-dp-intra-thresh="3"]').click();
  const surgeAt3x = host.querySelectorAll('[data-dp-chart-id="000300.SH"] .dp-intra-bar.is-surge').length;
  const extraApiCallsOnSettings = apiUrls.length - apiCountBeforeSettings;
  const storedIntra = JSON.parse(dom.window.localStorage.getItem('v2.dp.intraSettings.v2') || '{}');

  // Test unified 3-year chip drill-down modal in intraday mode (projects live waterline, no fake zoomed intraday duplicate) then close
  host.querySelector('[data-dp-drill="000300.SH"]').click();
  await new Promise((r) => setTimeout(r, 15));
  const singleDrillHasLegend = Boolean(host.querySelector('[data-dp-modal="1"] .dp-legend') && host.querySelector('[data-dp-modal="1"] [data-dp-chart-id="000300.SH"]'));
  const intraDrillIsChip = Boolean(host.querySelector('[data-dp-modal="1"] .dp-svg-chip') && host.querySelector('[data-dp-modal="1"] [data-dp-chip-live="1"]'));
  const intraDrillLiveLbl = host.querySelector('[data-dp-modal="1"] .dp-chip-live-lbl')?.textContent || '';
  const intraDrillHasLiveBin = Boolean(host.querySelector('[data-dp-modal="1"] .dp-chip-bar.is-live'));
  host.querySelector('[data-dp-modal-close="1"]').click();

  out.intradayMode = {
    trackLivePressed: host.querySelector('[data-dp-track="live"]').getAttribute('aria-pressed'),
    cardCount: iCards.length,
    gridChildCount: iChildren.length,
    topSixIds: iChildren.slice(0, 6).map((el) => el.getAttribute('data-dp-mcard')),
    seventhIsAllA: Boolean(iChildren[6] && iChildren[6].getAttribute('data-dp-mcard') === 'all_a'),
    eighthIsOverview: Boolean(iOverviewEl && iOverviewEl.hasAttribute('data-dp-intra-overview')),
    overviewHasMcardOverviewClass: Boolean(iOverviewEl && iOverviewEl.classList.contains('dp-mcard-overview')),
    cssHasSvgAxisAndCross: ['.dp-axis-lbl', '.dp-grid-line', '.dp-cross-x', '.dp-cross-dot-l', '.dp-cross-dot-r', '.dp-intra-banner']
      .every((tok) => iStyleText.includes(tok)),
    intraCardsHaveDataCtx: iCards.every((c) => c.getAttribute('data-ctx') === 'stock' && Boolean(c.getAttribute('data-code'))),
    intraCard300Code: iChartCard.getAttribute('data-code'),
    intraRightClickBubbled,
    bannerVisible: iBannerVisible,
    bannerJumpCrossCount,
    bannerHiddenAfterDismiss,
    storedShowBanner: storedIntra.showBanner,
    allSameViewBox: new Set(iViewBoxes).size === 1,
    hoverCrossCount: iCrossVis.length,
    hoverAlignedX: iCrossXSet.size === 1,
    barsCount5m,
    barsCount1m,
    extraApiCallsOnSettings,
    premRemovedWhenOff,
    baseRemovedWhenOff,
    surgeReducedAt3x: surgeAt3x < surgeAt2x,
    storedGranularity: storedIntra.granularity,
    storedThresh: storedIntra.surgeThresh,
    singleDrillHasLegend,
    intraDrillIsChip,
    intraDrillHasWaterlineLbl: intraDrillLiveLbl.includes('⚡') && intraDrillLiveLbl.includes('距成本'),
    intraDrillHasLiveBin,
  };

  // Switch to historical penetration mode (default range = 1Y / 250 days)
  host.querySelector('[data-dp-track="history"]').click();
  await new Promise((r) => setTimeout(r, 10));
  patchSvgRects(host);

  // 1. Default matrix layout check: Row 1 = 全A + 四象限速览 (span 2), Rows 2-3 = 6 core indices (3x2)
  const grid = host.querySelector('[data-dp-matrix="1"]');
  const gridChildren = Array.from(grid.children);
  const mcards = Array.from(host.querySelectorAll('[data-dp-mcard]'));
  const viewBoxes = mcards.map((c) => c.querySelector('.dp-svg').getAttribute('viewBox'));
  const styleEl = doc.getElementById('shared-dragon-penetration-css');
  // Also independently verify Grade C helper still renders only honest anchors + official points
  const gradeCSeries = [
    { d: '2026-09-30', p: 3.95, p_sh: null, p_alt: null, aum: 1650, idx: 2150, src: 'quarterly_anchor', anchor: true },
    { d: '2026-12-10', p: 4.52, p_sh: null, p_alt: null, aum: 1910, idx: 2310, src: 'official_szse', anchor: false },
    { d: '2026-12-14', p: 4.58, p_sh: null, p_alt: null, aum: 1936, idx: 2323, src: 'official_szse', anchor: false },
  ];
  const gradeCObj = { id: 'TEST_C', short_name: '测试C级', precision_grade: 'C', series: gradeCSeries };
  const gradeCCal = matMod.buildMasterCalendar({ TEST_C: gradeCObj }, ['TEST_C']);
  const gradeCBuilt = matMod.buildAlignedChart({
    idxId: 'TEST_C',
    idxObj: gradeCObj,
    idxMap: gradeCCal.indexMaps.TEST_C,
    masterDates: gradeCCal.dates,
    zoomStart: 0,
    zoomEnd: gradeCCal.dates.length - 1,
    compact: true,
  });
  const gradeCDots = (gradeCBuilt.svgHtml.match(/<circle /g) || []).length;

  out.initial = {
    cardCount: mcards.length,
    gridChildCount: gridChildren.length,
    topSixIds: gridChildren.slice(0, 6).map((el) => el.getAttribute('data-dp-mcard')),
    seventhIsAllA: gridChildren[6] && gridChildren[6].getAttribute('data-dp-mcard') === 'all_a',
    eighthIsOverview: Boolean(gridChildren[7] && gridChildren[7].hasAttribute('data-dp-overview')),
    hasOverview: Boolean(host.querySelector('[data-dp-overview]')),
    allSameViewBox: new Set(viewBoxes).size === 1,
    viewBox: viewBoxes[0],
    hasViewToggle: Boolean(host.querySelector('[data-dp-view]')),
    hasSvgHiddenCss: Boolean(styleEl && styleEl.textContent.includes('.dp-svg [hidden]')),
    leftAlignInitial: checkAllChartsLeftAligned(host),
    overviewSurgeCount: host.querySelectorAll('[data-dp-overview] [data-dp-surge-item]').length,
    bottomSurgeCount: host.querySelectorAll('[data-dp-bottom] [data-dp-surge-item]').length,
    gradeCDots,
    zoomPillVisible: Boolean(host.querySelector('[data-dp-zoom-pill]')),
    defaultRange1yPressed: host.querySelector('[data-dp-range="1y"]').getAttribute('aria-pressed') === 'true',
    defaultWindowDays: (host.querySelector('[data-dp-chart-id="000300.SH"] path').getAttribute('d').match(/[ML]/g) || []).length,
    rootNoTranslate: Boolean(host.querySelector('.dp-root.notranslate[translate="no"]')),
    readoutHasSingleCharLabels: (() => {
      const txt = host.querySelector('[data-dp-mcard="000300.SH"] [data-dp-mreadout]')?.textContent || '';
      return txt.includes('穿') && txt.includes('指') && (txt.includes('申') || txt.includes('赎'));
    })(),
  };

  // 1b. Matrix flow bars toggle & persistence check
  const flowBtnInit = host.querySelector('[data-dp-action="toggle-flow"]');
  const flowDefaultPressed = flowBtnInit && flowBtnInit.getAttribute('aria-pressed') === 'true';
  const matrixBarsOn = host.querySelectorAll('[data-dp-matrix="1"] .dp-flow-bar').length;
  const matrixReadoutHasFlow = Boolean(host.querySelector('[data-dp-mcard="000300.SH"] .dp-mr-flow'));
  flowBtnInit.click();
  const matrixBarsOff = host.querySelectorAll('[data-dp-matrix="1"] .dp-flow-bar').length;
  const storedOff = dom.window.localStorage.getItem('v2.dp.showFlowBars');
  host.querySelector('[data-dp-action="toggle-flow"]').click();
  patchSvgRects(host);
  const matrixBarsRestored = host.querySelectorAll('[data-dp-matrix="1"] .dp-flow-bar').length;
  const storedOn = dom.window.localStorage.getItem('v2.dp.showFlowBars');
  out.flowBarsToggle = {
    defaultPressed: flowDefaultPressed,
    matrixBarsOn,
    matrixReadoutHasFlow,
    matrixBarsOff,
    storedOff,
    matrixBarsRestored,
    storedOn,
  };

  // 2. Synchronized hover crosshair across all 7 charts
  const firstWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  // clientX=250 on rect.left=100, width=420 => svgX=150 (inside plot [40, 378])
  firstWrap.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 250, clientY: 100 }));
  const crossEls = Array.from(host.querySelectorAll('.dp-cross-x'));
  const visibleCross = crossEls.filter((el) => !el.hasAttribute('hidden'));
  const crossXSet = new Set(visibleCross.map((el) => el.getAttribute('x1')));
  const cybCard = host.querySelector('[data-dp-mcard="399006.SZ"]');
  const cybReadoutOnHover = cybCard.querySelector('[data-dp-mreadout]').textContent;
  const headerDateOnHover = host.querySelector('[data-dp-mdate="000300.SH"]');
  const headerDateVisible = Boolean(headerDateOnHover && !headerDateOnHover.hidden && /^\d{2}-\d{2}$/.test(headerDateOnHover.textContent.trim()));

  // Moving pointer onto card header (outside .dp-svg-wrap, still inside .dp-root) must clear hover state cleanly
  host.querySelector('[data-dp-mcard="000300.SH"] .dp-mcard-hd').dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 140, clientY: 20 }));
  const clearedOnMoveToHeader = Array.from(host.querySelectorAll('.dp-cross-x')).every((el) => el.hasAttribute('hidden')) && Boolean(host.querySelector('[data-dp-mdate="000300.SH"]')?.hidden);

  firstWrap.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 250, clientY: 100 }));
  firstWrap.dispatchEvent(new dom.window.MouseEvent('pointerleave', { bubbles: true }));
  const hiddenAfterLeave = Array.from(host.querySelectorAll('.dp-cross-x')).every((el) => el.hasAttribute('hidden'));
  const headerDateHiddenAfterLeave = Boolean(host.querySelector('[data-dp-mdate="000300.SH"]')?.hidden);

  out.hover = {
    visibleCrossCount: visibleCross.length,
    alignedSingleX: crossXSet.size === 1,
    cybHasDailyPct: cybReadoutOnHover.includes('%') && !cybReadoutOnHover.includes('锚'),
    headerDateVisible,
    clearedOnMoveToHeader,
    headerDateHiddenAfterLeave,
    hiddenAfterLeave,
  };

  // 3. Mouse wheel MUST NOT hijack page scroll (no preventDefault, no zoom)
  const WheelEv = dom.window.WheelEvent || dom.window.Event;
  const wEv = new WheelEv('wheel', { bubbles: true, cancelable: true, deltaY: -120, clientX: 310 });
  firstWrap.dispatchEvent(wEv);
  out.wheel = {
    prevented: wEv.defaultPrevented,
    hasZoomPill: Boolean(host.querySelector('[data-dp-zoom-pill]')),
  };

  // 4. Contextmenu suppression in historical .dp-svg-wrap vs preserved on card header & ETF table
  const chartWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  const ctxChartEv = new dom.window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
  chartWrap.dispatchEvent(ctxChartEv);
  const docCountAfterChartCtx = docCtxMenuCount;

  const cardHd = host.querySelector('[data-dp-mcard="000300.SH"] .dp-mcard-hd');
  const ctxHdEv = new dom.window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
  cardHd.dispatchEvent(ctxHdEv);
  const docCountAfterHdCtx = docCtxMenuCount;

  const etfCell = host.querySelector('.dp-tbl td');
  const ctxTblEv = new dom.window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
  etfCell.dispatchEvent(ctxTblEv);
  const docCountAfterTblCtx = docCtxMenuCount;

  out.contextmenu = {
    chartPrevented: ctxChartEv.defaultPrevented,
    chartStoppedBeforeDoc: docCountAfterChartCtx === 0,
    headerBubbledToDoc: !ctxHdEv.defaultPrevented && docCountAfterHdCtx === 1,
    tableBubbledToDoc: docCountAfterTblCtx === 2,
    histCardHasDataCtx: host.querySelector('[data-dp-mcard="000300.SH"]').getAttribute('data-ctx') === 'stock',
  };

  // 5. Right-click drag Left->Right zooms IN across all 7 charts & keeps left-edge alignment
  const brushWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  brushWrap.dispatchEvent(new dom.window.MouseEvent('pointerdown', { bubbles: true, cancelable: true, button: 2, clientX: 200 }));
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 320 }));
  const visibleBrushRects = Array.from(host.querySelectorAll('.dp-brush-rect')).filter((el) => !el.hasAttribute('hidden')).length;
  const zoomInHasOutClass = brushWrap.querySelector('.dp-brush-rect').classList.contains('is-zoom-out');
  const brushBadgeText = brushWrap.querySelector('[data-dp-brush-badge]').textContent;
  const brushBadgeVisible = !brushWrap.querySelector('[data-dp-brush-badge]').hidden;
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointerup', { bubbles: true, clientX: 320 }));
  patchSvgRects(host);

  const pillAfterBrush = host.querySelector('[data-dp-zoom-pill]');
  const brushZoomText = pillAfterBrush ? pillAfterBrush.textContent : '';
  const brushDaysMatch = brushZoomText.match(/（(\d+)日）/);
  out.brush = {
    visibleBrushRects,
    zoomInHasOutClass,
    brushBadgeVisible,
    brushBadgeHasZoomIn: brushBadgeText.includes('放大') && brushBadgeText.includes('→') && brushBadgeText.includes('日'),
    zoomApplied: Boolean(pillAfterBrush),
    zoomDays: brushDaysMatch ? Number(brushDaysMatch[1]) : null,
    totalDays: payload.indices.all_a.series.length,
    toastEmitted: toasts.some((t) => String(t).includes('已放大至')),
    leftAlignAfterBrush: checkAllChartsLeftAligned(host),
  };

  // 6. Left-click drag pan shifts window horizontally while keeping same span & left-edge alignment
  const panWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  const beforePanText = host.querySelector('[data-dp-zoom-pill]').textContent;
  panWrap.dispatchEvent(new dom.window.MouseEvent('pointerdown', { bubbles: true, button: 0, clientX: 300 }));
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 380 }));
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointerup', { bubbles: true, clientX: 380 }));
  patchSvgRects(host);
  const afterPanText = host.querySelector('[data-dp-zoom-pill]') ? host.querySelector('[data-dp-zoom-pill]').textContent : '';
  const afterPanDaysMatch = afterPanText.match(/（(\d+)日）/);
  out.pan = {
    windowShifted: beforePanText !== afterPanText,
    sameSpan: afterPanDaysMatch ? Number(afterPanDaysMatch[1]) === out.brush.zoomDays : false,
    leftAlignAfterPan: checkAllChartsLeftAligned(host),
  };

  // 7. Right-click drag Right->Left zooms OUT across all 7 charts & keeps left-edge alignment
  const zoomOutWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  zoomOutWrap.dispatchEvent(new dom.window.MouseEvent('pointerdown', { bubbles: true, cancelable: true, button: 2, clientX: 340 }));
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 220 }));
  const zoomOutRectClass = zoomOutWrap.querySelector('.dp-brush-rect').classList.contains('is-zoom-out');
  const zoomOutBadgeText = zoomOutWrap.querySelector('[data-dp-brush-badge]').textContent;
  const zoomOutBadgeClass = zoomOutWrap.querySelector('[data-dp-brush-badge]').classList.contains('is-zoom-out');
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointerup', { bubbles: true, clientX: 220 }));
  patchSvgRects(host);

  const pillAfterZoomOut = host.querySelector('[data-dp-zoom-pill]');
  const zoomOutText = pillAfterZoomOut ? pillAfterZoomOut.textContent : '';
  const zoomOutDaysMatch = zoomOutText.match(/（(\d+)日）/);
  const zoomOutDays = zoomOutDaysMatch ? Number(zoomOutDaysMatch[1]) : payload.indices.all_a.series.length;
  out.zoomOut = {
    zoomOutRectClass,
    zoomOutBadgeClass,
    zoomOutBadgeHasLabel: zoomOutBadgeText.includes('缩小'),
    expandedDays: zoomOutDays,
    widerThanBefore: zoomOutDays > out.brush.zoomDays,
    toastEmitted: toasts.some((t) => String(t).includes('已缩小')),
    leftAlignAfterZoomOut: checkAllChartsLeftAligned(host),
  };

  // Re-apply a brush zoom before drill-down test so singleDrill verifies zoom preservation
  const drillPrepWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  drillPrepWrap.dispatchEvent(new dom.window.MouseEvent('pointerdown', { bubbles: true, cancelable: true, button: 2, clientX: 200 }));
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 320 }));
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointerup', { bubbles: true, clientX: 320 }));
  patchSvgRects(host);
  const preDrillZoomText = host.querySelector('[data-dp-zoom-pill]') ? host.querySelector('[data-dp-zoom-pill]').textContent : '';

  // 7. Click matrix card header selects index & updates bottom ETF table
  host.querySelector('[data-dp-mcard="000688.SH"] [data-dp-select-idx]').click();
  const etfCardTitle = host.querySelector('[data-dp-etf-card] .dp-card-title').textContent;
  out.selectCard = {
    etfCardTitle,
    selectedClass: host.querySelector('[data-dp-mcard="000688.SH"]').classList.contains('is-selected'),
  };

  // 8. Drill-down 「精研 ↗」 opens centered modal card, keeps matrix underneath, preserves zoom, KPI #6 & tooltip
  host.querySelector('[data-dp-drill="000688.SH"]').click();
  patchSvgRects(host, 420, 156);
  const modalSvgEl = host.querySelector('[data-dp-modal="1"] .dp-svg');
  if (modalSvgEl) modalSvgEl.getBoundingClientRect = () => ({ left: 100, top: 50, width: 960, height: 300, right: 1060, bottom: 350 });
  const modalEl = host.querySelector('[data-dp-modal="1"]');
  const singleZoomText = modalEl?.querySelector('[data-dp-zoom-pill]') ? modalEl.querySelector('[data-dp-zoom-pill]').textContent : '';
  const liveKpiText = modalEl?.querySelector('[data-dp-kpi-live]') ? modalEl.querySelector('[data-dp-kpi-live]').textContent : '';
  const singleWrap = modalEl?.querySelector('[data-dp-svg-wrap]');
  singleWrap.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 400 }));
  const tipEl = modalEl?.querySelector('[data-dp-tip]');
  const tipHtml = tipEl ? tipEl.innerHTML : '';

  out.singleDrill = {
    modalOpen: Boolean(modalEl),
    matrixKeptUnderneath: Boolean(host.querySelector('[data-dp-matrix="1"]')),
    modalTabCount: modalEl ? modalEl.querySelectorAll('[data-dp-modal-idx]').length : 0,
    zoomPreserved: singleZoomText === preDrillZoomText,
    liveMatchedIndexEtf: liveKpiText.includes('科创50ETF') && liveKpiText.includes('本指数龙头'),
    tooltipVisible: Boolean(tipEl && !tipEl.hidden),
    tooltipHasDateSpan: tipHtml.includes('dp-tip-date'),
    tooltipSingleSrcTag: (tipHtml.match(/dp-meta-tag/g) || []).length === 1,
    tooltipNoRawEnglishEnum: !tipHtml.includes('dual_official') && tipHtml.includes('沪深双官档'),
  };

  // 8b. Modal chip wall + mountain penetration mask + anti-clustering dots + bidirectional hover
  const chipSvg = modalEl.querySelector('.dp-svg-chip');
  const dotXs = Array.from(modalEl.querySelectorAll('.dp-chip-dot')).map((el) => Number(el.getAttribute('cx'))).sort((a, b) => a - b);
  let minDotDx = Infinity;
  for (let i = 1; i < dotXs.length; i += 1) minDotDx = Math.min(minDotDx, dotXs[i] - dotXs[i - 1]);
  const leftHoverLitBin = modalEl.querySelectorAll('.dp-chip-row.is-hover').length;
  const leftHoverTipHasChipFields = tipHtml.includes('滚动成本') && tipHtml.includes('当日净申赎') && tipHtml.includes('龙队穿透率');
  const activeBinEl = Array.from(modalEl.querySelectorAll('.dp-chip-row[data-dp-bin]')).find((g) => g.querySelector('.dp-chip-bar'));
  if (activeBinEl) activeBinEl.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 860, clientY: 120 }));
  const bandHl = modalEl.querySelector('.dp-band-hl');
  const rightHoverBandVisible = Boolean(bandHl && !bandHl.hasAttribute('hidden'));
  const rightHoverHitCount = modalEl.querySelectorAll('.dp-flow-bar.is-band-hit, .dp-chip-dot.is-band-hit').length;
  const rightHoverTipHasBin = Boolean(tipEl && !tipEl.hidden && tipEl.innerHTML.includes('筹码档位') && tipEl.innerHTML.includes('累计加仓'));
  const hoverDateClearedOnBin = Boolean(modalEl.querySelector('[data-dp-modal-hover-date]')?.hidden && host.querySelector('[data-dp-hover-date]')?.hidden);
  // Click chip bin to pin -> dblclick bin does NOT reset zoom -> move mouse to left chart -> toggle mask keeps pin -> Esc unpins & clears tip
  if (activeBinEl) activeBinEl.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
  const pinPillEl = modalEl.querySelector('[data-dp-pin-pill]');
  const binPinnedOnClick = Boolean(activeBinEl?.classList.contains('is-pinned') && pinPillEl && !pinPillEl.hidden);
  if (activeBinEl) activeBinEl.dispatchEvent(new dom.window.MouseEvent('dblclick', { bubbles: true, clientX: 860, clientY: 120 }));
  const dblclickBinKeptZoom = Boolean(host.querySelector('[data-dp-modal="1"] [data-dp-zoom-pill]'));
  const modalSvgWrap = modalEl.querySelector('[data-dp-modal-svg="1"]');
  modalSvgWrap.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 250, clientY: 120 }));
  const pinKeptBandOnLeftHover = Boolean(bandHl && !bandHl.hasAttribute('hidden') && modalEl.querySelectorAll('.dp-flow-bar.is-band-hit, .dp-chip-dot.is-band-hit').length > 0);
  const pinLeftHoverShowsDateTip = Boolean(tipEl && !tipEl.hidden && tipEl.innerHTML.includes('滚动成本'));
  modalEl.querySelector('[data-dp-action="toggle-pen-mask"]').click();
  const pinKeptAfterMaskToggle = Boolean(host.querySelector('[data-dp-modal="1"] .dp-chip-row.is-pinned') && !host.querySelector('[data-dp-modal="1"] .dp-band-hl')?.hasAttribute('hidden'));
  host.querySelector('[data-dp-modal="1"] [data-dp-action="toggle-pen-mask"]').click();
  patchSvgRects(host);
  const refreshedBin = host.querySelector('[data-dp-modal="1"] .dp-chip-row.is-pinned');
  if (refreshedBin) refreshedBin.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 860, clientY: 120 }));
  dom.window.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  const modalNow = host.querySelector('[data-dp-modal="1"]');
  const escUnpinnedKeptModal = Boolean(modalNow && !modalNow.querySelector('.dp-chip-row.is-pinned') && !modalNow.querySelector('.dp-chip-row.is-hover') && modalNow.querySelector('[data-dp-pin-pill]')?.hidden && modalNow.querySelector('.dp-band-hl')?.hasAttribute('hidden') && modalNow.querySelector('[data-dp-tip="1"]')?.hidden);
  const penMaskOnDefault = Boolean(modalNow.querySelector('.dp-pen-area') && modalNow.querySelector('.dp-pen-line'));
  const modalActsCountBefore = modalNow.querySelectorAll('.dp-modal-acts button').length;
  const chipSnap = {
    isChipSvg: Boolean(chipSvg),
    viewBox: chipSvg ? chipSvg.getAttribute('viewBox') : '',
    kpiCount: modalNow.querySelectorAll('[data-dp-chip-kpis="1"] .dp-kpi').length,
    hasCostLine: Boolean(modalNow.querySelector('.dp-chip-cost-line')),
    hasPriceLine: Boolean(modalNow.querySelector('.dp-chip-price-line')),
    noRestingPeakBand: modalNow.querySelectorAll('.dp-chip-peak-band').length === 0,
    minDotDxOk: dotXs.length <= 1 || minDotDx >= 9,
    penMaskOnDefault,
    penLineDashed: (styleEl?.textContent || '').includes('.dp-pen-line { fill: none; stroke: var(--purple-300); stroke-width: 1.3; stroke-dasharray: 3 2;'),
    binCount: modalNow.querySelectorAll('.dp-chip-row[data-dp-bin]').length,
    flowBarCount: modalNow.querySelectorAll('.dp-svg-chip .dp-flow-bar').length,
    addDotCount: dotXs.length,
    leftHoverLitBin,
    leftHoverTipHasChipFields,
    rightHoverBandVisible,
    rightHoverHitCount,
    rightHoverTipHasBin,
    hoverDateClearedOnBin,
    binPinnedOnClick,
    dblclickBinKeptZoom,
    pinKeptBandOnLeftHover,
    pinLeftHoverShowsDateTip,
    pinKeptAfterMaskToggle,
    escUnpinnedKeptModal,
  };
  modalNow.querySelector('[data-dp-action="toggle-pen-mask"]').click();
  const penMaskOffAfterToggle = host.querySelectorAll('[data-dp-modal="1"] .dp-pen-area').length === 0;
  const storedPenMaskOff = dom.window.localStorage.getItem('v2.dp.showPenMask');
  host.querySelector('[data-dp-modal="1"] [data-dp-action="toggle-pen-mask"]').click();
  const penMaskRestored = host.querySelectorAll('[data-dp-modal="1"] .dp-pen-area').length > 0;
  const storedPenMaskOn = dom.window.localStorage.getItem('v2.dp.showPenMask');

  // 8c. Modal in-place 7-index capsule switch (identical topbar button count -> zero jump!), keyboard ←/→/Esc, header dblclick & backdrop close
  host.querySelector('[data-dp-modal-idx="000300.SH"]').click();
  const modalActsCount300 = host.querySelectorAll('[data-dp-modal="1"] .dp-modal-acts button').length;
  const switchedTo300Selected = host.querySelector('[data-dp-mcard="000300.SH"]').classList.contains('is-selected');
  const switchedTo300EtfTitle = host.querySelector('[data-dp-etf-card] .dp-card-title').textContent;
  const zoomKeptOnModalSwitch = Boolean(host.querySelector('[data-dp-modal="1"] [data-dp-zoom-pill]')?.textContent === preDrillZoomText);
  dom.window.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
  const arrowRightActiveId = host.querySelector('[data-dp-modal-idx][aria-pressed="true"]')?.getAttribute('data-dp-modal-idx');
  dom.window.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }));
  const arrowLeftActiveId = host.querySelector('[data-dp-modal-idx][aria-pressed="true"]')?.getAttribute('data-dp-modal-idx');
  dom.window.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  const closedByEsc = !host.querySelector('[data-dp-modal="1"]');
  host.querySelector('[data-dp-mcard="000905.SH"] .dp-mcard-hd').dispatchEvent(new dom.window.MouseEvent('dblclick', { bubbles: true }));
  const openedByDblclickHd = host.querySelector('[data-dp-modal-idx][aria-pressed="true"]')?.getAttribute('data-dp-modal-idx') === '000905.SH';
  host.querySelector('[data-dp-modal-backdrop="1"]').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
  const closedByBackdrop = !host.querySelector('[data-dp-modal="1"]');
  patchSvgRects(host);

  out.chipWall = {
    ...chipSnap,
    penMaskOffAfterToggle,
    storedPenMaskOff,
    penMaskRestored,
    storedPenMaskOn,
    sameModalHeaderBtnCount: modalActsCountBefore === modalActsCount300,
    switchedTo300Selected,
    switchedTo300Etf: switchedTo300EtfTitle.includes('沪深300'),
    zoomKeptOnModalSwitch,
    arrowRightActiveId,
    arrowLeftActiveId,
    closedByEsc,
    openedByDblclickHd,
    closedByBackdrop,
  };

  // 9. Double-click reset view
  host.querySelector('[data-dp-mcard="000300.SH"] [data-dp-svg-wrap]').dispatchEvent(new dom.window.MouseEvent('dblclick', { bubbles: true }));
  out.dblclickReset = {
    zoomPillGone: !host.querySelector('[data-dp-zoom-pill]'),
    resetToastEmitted: toasts.some((t) => String(t).includes('已恢复默认视角')),
  };

  // 10. Destroy cleans up DOM and window listeners safely
  inst.destroy();
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 250 }));
  dom.window.dispatchEvent(new dom.window.MouseEvent('pointerup', { bubbles: true, clientX: 250 }));
  out.destroy = {
    hostEmpty: host.children.length === 0,
  };

  // 11. Review mode defaults to history (1Y) and passes ?date= when switching to live tracking
  const revHost = doc.createElement('div');
  doc.body.appendChild(revHost);
  const revUrls = [];
  const revApi = {
    async get(url) {
      revUrls.push(String(url));
      if (String(url).includes('/penetration-intraday')) return intraPayload;
      return payload;
    },
  };
  const revInst = mod.createDragonPenetration(revHost, { api: revApi, mode: 'review', reviewDate: '2026-12-14' });
  await revInst.load(true);
  const defaultTrackHistory = revHost.querySelector('[data-dp-track="history"]').getAttribute('aria-pressed') === 'true';
  const defaultRange1yPressed = revHost.querySelector('[data-dp-range="1y"]').getAttribute('aria-pressed') === 'true';
  revHost.querySelector('[data-dp-track="live"]').click();
  await new Promise((r) => setTimeout(r, 10));
  const reviewIntradayUrlHasDate = revUrls.some((u) => u.includes('/penetration-intraday') && u.includes('date=20261214'));
  revInst.destroy();
  const portalHost = doc.createElement('div'), tabHost = doc.createElement('div');
  doc.body.append(tabHost, portalHost);
  const tabInst = mod.createDragonPenetration(tabHost, { api: revApi, mode: 'intraday', defaultTrack: 'history', modalHost: portalHost });
  await tabInst.load(true);
  const tabDefaultHistory = tabHost.querySelector('[data-dp-track="history"]')?.getAttribute('aria-pressed') === 'true';
  await tabInst.openChipDrill('000688.SH', intraPayload);
  const portalHasChipModal = Boolean(portalHost.querySelector('[data-dp-modal="1"] .dp-svg-chip') && portalHost.querySelector('[data-dp-chip-live="1"]'));
  portalHost.querySelector('[data-dp-modal-close="1"]')?.click();
  const portalClosedClean = !portalHost.querySelector('[data-dp-modal="1"]');
  tabInst.destroy();
  out.reviewMode = { defaultTrackHistory, defaultRange1yPressed, reviewIntradayUrlHasDate, tabDefaultHistory, portalHasChipModal, portalClosedClean };

  // 12. Pure algorithm unit checks for deriveDailyFlows & computeChipModel
  const unitPts = [
    { d: '2026-09-30', aum: 1000, idx: 1000, anchor: true },
    { d: '2026-10-08', aum: 1050, idx: 1000, anchor: false }, // prev was anchor -> null
    { d: '2026-10-09', aum: 1102.5, idx: 1050, anchor: false }, // fallback: 1102.5 - 1050*(1050/1000) = 0 -> 0
    { d: '2026-10-10', aum: 1120, idx: 1000, flow: 12.5, anchor: false }, // explicit flow priority
    { d: '2026-10-11', aum: 1120, idx: 1000, flow: 0.004, anchor: false }, // |v|<0.01 -> 0
  ];
  const unitFlows = chipMod.deriveDailyFlows(unitPts, null);
  const costPts = [
    { d: '2026-11-01', idx: 1000, flow: 100 }, // Q=0.1, M=100, C=1000
    { d: '2026-11-02', idx: 1200, flow: 120 }, // Q=0.2, M=220, C=1100
    { d: '2026-11-03', idx: 1300, flow: -65 }, // Q=0.15, C stays 1100
  ];
  const costMod = chipMod.computeChipModel(costPts, [100, 120, -65]);
  const noBuyPts = [
    { d: '2026-11-01', idx: 3500, flow: -10 },
    { d: '2026-11-02', idx: 3600, flow: 0 },
  ];
  const noBuyMod = chipMod.computeChipModel(noBuyPts, [-10, 0]);
  // Verify clearout (Q->0) suppresses pre-clearout zombie cost line & tiny dust jumps
  const clearoutPts = Array.from({ length: 12 }, (_, i) => ({
    d: `2026-07-${String(i + 1).padStart(2, '0')}`,
    idx: i < 5 ? 4800 : 4000,
    flow: i === 0 ? 10 : (i === 1 ? -100 : (i === 2 ? 2 : (i === 3 ? -50 : (i >= 6 ? 200 : 0)))),
  }));
  const clearoutMod = chipMod.computeChipModel(clearoutPts, clearoutPts.map((x) => x.flow));
  // Full clearout with NO subsequent re-entry: lastCost and devPct/pnlPct must be null (never stale 4800)
  const fullExitPts = Array.from({ length: 12 }, (_, i) => ({
    d: `2026-08-${String(i + 1).padStart(2, '0')}`,
    idx: i < 2 ? 4800 : 4000,
    flow: i === 0 ? 10 : (i === 1 ? -100 : 0),
  }));
  const fullExitMod = chipMod.computeChipModel(fullExitPts, fullExitPts.map((x) => x.flow));
  out.chipAlgo = {
    unitFlows,
    costLast: Number(costMod.lastCost.toFixed(2)),
    costStaysFlatOnRedeem: costMod.costs[1] === costMod.costs[2],
    costPnlYi: Number(costMod.pnlYi.toFixed(2)), // 0.15 * (1300 - 1100) = 30
    costNetFlow: Number(costMod.netFlowSum.toFixed(2)), // 155
    noBuyFallbackCost: noBuyMod.lastCost, // 3500
    noBuyDevNull: noBuyMod.devPct === null,
    preClearoutCostsMasked: clearoutMod.costs.slice(0, 6).every((c) => c === null),
    postClearoutCostClean: clearoutMod.costs[11] === 4000,
    fullExitCostAndDevNull: fullExitMod.lastCost === null && fullExitMod.devPct === null && fullExitMod.pnlPct === null,
  };

  console.log(JSON.stringify(out));
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
