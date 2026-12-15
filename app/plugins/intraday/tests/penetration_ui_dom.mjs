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
  const dates = genDates(80); // ends around 2026-11-20; let's append 2026-12-10..2026-12-14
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
      aum: Number((2000 + i * 5).toFixed(1)),
      idx: Number((baseIdx + i * 2.5).toFixed(2)),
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
  const api = { async get() { return payload; } };
  const host = doc.getElementById('host');
  const inst = mod.createDragonPenetration(host, { api, mode: 'intraday' });
  await inst.load(true);
  patchSvgRects(host);

  const out = {};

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
    matrixBtnPressed: host.querySelector('[data-dp-view="matrix"]').getAttribute('aria-pressed'),
    hasSvgHiddenCss: Boolean(styleEl && styleEl.textContent.includes('.dp-svg [hidden]')),
    leftAlignInitial: checkAllChartsLeftAligned(host),
    overviewSurgeCount: host.querySelectorAll('[data-dp-overview] [data-dp-surge-item]').length,
    bottomSurgeCount: host.querySelectorAll('[data-dp-bottom] [data-dp-surge-item]').length,
    gradeCDots,
    zoomPillVisible: Boolean(host.querySelector('[data-dp-zoom-pill]')),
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

  firstWrap.dispatchEvent(new dom.window.MouseEvent('pointerleave', { bubbles: true }));
  const hiddenAfterLeave = Array.from(host.querySelectorAll('.dp-cross-x')).every((el) => el.hasAttribute('hidden'));

  out.hover = {
    visibleCrossCount: visibleCross.length,
    alignedSingleX: crossXSet.size === 1,
    cybHasDailyPct: cybReadoutOnHover.includes('%') && !cybReadoutOnHover.includes('锚'),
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

  // 4. Contextmenu suppression in .dp-svg-wrap vs preserved in ETF table
  const chartWrap = host.querySelector('[data-dp-chart-id="000300.SH"]');
  const ctxChartEv = new dom.window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
  chartWrap.dispatchEvent(ctxChartEv);
  const docCountAfterChartCtx = docCtxMenuCount;

  const etfCell = host.querySelector('.dp-tbl td');
  const ctxTblEv = new dom.window.MouseEvent('contextmenu', { bubbles: true, cancelable: true });
  etfCell.dispatchEvent(ctxTblEv);
  const docCountAfterTblCtx = docCtxMenuCount;

  out.contextmenu = {
    chartPrevented: ctxChartEv.defaultPrevented,
    chartStoppedBeforeDoc: docCountAfterChartCtx === 0,
    tableBubbledToDoc: docCountAfterTblCtx === 1,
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

  // 8. Drill-down 「精研 ↗」 switches to single mode, preserves zoom window, and fixes KPI #6 & tooltip
  host.querySelector('[data-dp-drill="000688.SH"]').click();
  patchSvgRects(host, 860, 250);
  const singleZoomText = host.querySelector('[data-dp-zoom-pill]') ? host.querySelector('[data-dp-zoom-pill]').textContent : '';
  const liveKpiText = host.querySelector('[data-dp-kpi-live]').textContent;
  const singleWrap = host.querySelector('[data-dp-svg-wrap]');
  singleWrap.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 400 }));
  const tipEl = host.querySelector('[data-dp-tip]');
  const tipHtml = tipEl ? tipEl.innerHTML : '';

  out.singleDrill = {
    storedViewMode: dom.window.localStorage.getItem('v2.dp.viewMode'),
    zoomPreserved: singleZoomText === preDrillZoomText,
    liveMatchedIndexEtf: liveKpiText.includes('科创50ETF') && liveKpiText.includes('本指数龙头'),
    tooltipVisible: Boolean(tipEl && !tipEl.hidden),
    tooltipHasDateSpan: tipHtml.includes('dp-tip-date'),
    tooltipSingleSrcTag: (tipHtml.match(/dp-meta-tag/g) || []).length === 1,
  };

  // 9. Double-click reset view
  singleWrap.dispatchEvent(new dom.window.MouseEvent('dblclick', { bubbles: true }));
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

  console.log(JSON.stringify(out));
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
