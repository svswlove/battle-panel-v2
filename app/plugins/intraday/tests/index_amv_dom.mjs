/**
 * 宽基指数 AMV 迁移视图 · jsdom 真 DOM 测试（12 行全量 / 周期切换 / 行点击 / 龙队穿透 / 回放清缓存）。
 */
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = path.resolve(HERE, '../../../..');
const REPO = path.resolve(PANEL, '../..');
const JSDOM_API = path.join(REPO, 'node_modules', 'jsdom', 'lib', 'api.js');

const jsdomMod = await import(new URL('file:///' + JSDOM_API.replace(/\\/g, '/')));
const JSDOM = jsdomMod.JSDOM || (jsdomMod.default && jsdomMod.default.JSDOM);
const indexgrid = await import(new URL('../frontend/indexgrid.js', import.meta.url).href);
const evo = await import(new URL('../frontend/evo.js', import.meta.url).href);
const amvCalc = await import(new URL('../frontend/index_amv_calc.js', import.meta.url).href);
const igCalc = await import(new URL('../frontend/indexgrid_calc.js', import.meta.url).href);

const CODES = ['ALL', '000001.SH', '399001.SZ', '399006.SZ', '000688.SH', '000016.SH',
  '000300.SH', '000905.SH', '000852.SH', '399303.SZ', '000510.CSI', '880823.SH'];
const NAMES = ['沪深全A', '上证指数', '深证成指', '创业板指', '科创50', '上证50',
  '沪深300', '中证500', '中证1000', '国证2000', '中证A500', '微盘股'];

function mkDates(n) {
  return Array.from({ length: n }, (_, i) => {
    const d = new Date(Date.UTC(2026, 8, 1) + i * 86400000);
    return d.toISOString().slice(0, 10);
  });
}

export async function run() {
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="tool"></div><div id="host"></div></body></html>',
    { pretendToBeVisual: true, url: 'http://127.0.0.1:8810/' });
  const doc = dom.window.document;
  globalThis.document = doc;
  globalThis.window = dom.window;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.AbortController = dom.window.AbortController || AbortController;

  const calls = [];
  const dates = mkDates(40);
  const api = {
    async get(p) {
      calls.push(p);
      if (p === '/api/p/sector/catalog') {
        return { index: CODES.map((code, i) => ({ code, name: NAMES[i], level: 'INDEX', exclude: false })) };
      }
      if (p.startsWith('/api/p/sector/rank_recent')) {
        return {
          dates,
          total: dates.map(() => 1e12),
          codes: CODES,
          names: NAMES,
          weight: dates.map((_, di) => CODES.map((__, ci) => (ci === 0 ? 1000000 : 50000 + di * (ci + 1) * 10))),
        };
      }
      if (p.startsWith('/api/p/sector/board_flow')) {
        const m = /period=(\d+)/.exec(p);
        const win = m ? Number(m[1]) : 3;
        const map = (base) => Object.fromEntries(CODES.map((c, i) => [c, Number((base + i * 0.1 + win * 0.05).toFixed(2))]));
        return { amv_pct: map(0.5), real_pct: map(0.2), diverge: map(0.3), flow_main: map(100), bull: Object.fromEntries(CODES.map((c, i) => [c, i % 2 === 0])) };
      }
      if (p === '/api/p/amv/summary') {
        return { regime: { state: '多' }, position_cap: { final_pct: 80 } };
      }
      if (p.startsWith('/api/p/sector/spark')) {
        return Object.fromEntries(CODES.map((c) => [c, { amv: 'M0,10 L100,4', ma10: 'M0,12 L100,6' }]));
      }
      if (p.startsWith('/api/p/sector/series')) {
        const c = decodeURIComponent((/code=([^&]+)/.exec(p) || ['', 'ALL'])[1]);
        const ds = dates.slice(-20);
        return { code: c, name: c, dates: ds, amv: ds.map((_, i) => 10000 + i * 120), ma: ds.map((_, i) => 9900 + i * 100) };
      }
      if (p.startsWith('/api/p/sector/contrib')) {
        const c = decodeURIComponent((/code=([^&]+)/.exec(p) || ['', 'ALL'])[1]);
        return {
          ok: true, code: c, name: c,
          parts: { px: 1.2, act: 0.8, sh: -0.1, new: 0.05, susp: 0, den: -0.5, total: 1.45 },
          struct: { breadth: 62.5, top1: 18.2, eff_n: 12.4, n_calc: 300 },
          top: [{ code: '600519.SH', name: '贵州茅台', delta_pp: 0.123, px_pct: 2.35 }],
        };
      }
      if (p.startsWith('/api/kline/')) {
        return { bars: dates.slice(-20).map((d, i) => ({ t: d.replace(/-/g, ''), c: 3000 + i * 15 })) };
      }
      if (p.startsWith('/api/p/kline/intraday/')) {
        return {
          ok: true,
          date: '20261224',
          pre_close: 4000,
          points: [
            { t: '09:30', close: 4000, avg: 4000, amount: 0 },
            { t: '09:35', close: 4010, avg: 4005, amount: 1e8 },
            { t: '09:40', close: 4020, avg: 4010, amount: 2e8 },
          ],
        };
      }
      return {};
    },
  };

  const toolHost = doc.getElementById('tool');
  const host = doc.getElementById('host');
  const st = indexgrid.createState(host, { api, toolHost });
  indexgrid.bind(st);

  // 切换到 AMV迁移
  toolHost.querySelector('[data-ig-mode="amv"]').click();
  await new Promise((r) => setTimeout(r, 40));

  const colsHiddenInAmv = toolHost.querySelector('.ig-cols-grp').classList.contains('ig-off');
  const amvBarShownInAmv = !toolHost.querySelector('.ig-amv-bar').classList.contains('ig-off');
  const regimeText = toolHost.querySelector('.ig-amv-regime').textContent;
  const rowsCount = host.querySelectorAll('.iamv-row').length;
  const hasDetailChart = !!host.querySelector('.iamv-svg');
  const hasRibbon = !!host.querySelector('.iamv-band-up, .iamv-band-dn');
  const hasClosePanel = !!host.querySelector('.iamv-ln-close');
  const hasNoisyBars = !!host.querySelector('.iamv-bar-up, .iamv-bar-dn');
  const sparkSolidColored = host.querySelectorAll('.iamv-sp-a.is-bull, .iamv-sp-a.is-bear').length === 12;
  const igAmvPathOk = igCalc.amvOverlayPath([0.1, null, 0.3, 0.5], 1.0, 112).startsWith('M');
  const igAmvDotOk = !!igCalc.amvDotPoint(120, 0.4, 1.0, 112);

  // applyLiveOverlay: live mode overrides weight/dw/amv_pct/real_pct/diverge; post-close freezes to DB
  const rrMock = {
    dates: ['2026-12-22', '2026-12-23'],
    codes: ['ALL', '000300.SH'],
    names: ['沪深全A', '沪深300'],
    total: [1e12, 1.1e12],
    weight: [[1000000, 300000], [1000000, 310000]],
  };
  const baseRows = amvCalc.buildIndexRows({ index: [{ code: 'ALL', name: '沪深全A' }, { code: '000300.SH', name: '沪深300' }] }, rrMock, { amv_pct: { ALL: 1.0, '000300.SH': 2.0 }, real_pct: { ALL: 0.5, '000300.SH': 1.0 }, diverge: { ALL: 0.5, '000300.SH': 1.0 } }, 1);
  const liveOv = amvCalc.applyLiveOverlay(baseRows, rrMock, {}, 1, {
    trade_date: '2026-12-24', asof: '2026-12-24 14:30:00',
    all: { amv: 1.2e12, amv_pct: 3.0 },
    indices: [{ code: '000300.SH', amv: 4.2e11, amv_pct: 4.5 }],
  }, [{ code: '880008.SH', change_pct: 1.2 }, { code: '000300.SH', change_pct: 2.0 }], null);
  const frozenOv = amvCalc.applyLiveOverlay(baseRows, rrMock, {}, 1, {
    trade_date: '2026-12-23', asof: '2026-12-23 15:00:00',
    all: { amv: 1.2e12, amv_pct: 9.9 },
    indices: [{ code: '000300.SH', amv: 4.2e11, amv_pct: 9.9 }],
  }, [{ code: '000300.SH', change_pct: 9.9 }], null);
  const hsLive = liveOv.rows.find((r) => r.code === '000300.SH');
  const hsFrozen = frozenOv.rows.find((r) => r.code === '000300.SH');
  const liveOverlayOk = liveOv.liveMode === true && Math.abs(hsLive.weightPct - 35) < 0.01 && Math.abs(hsLive.dwPp - 4) < 0.01 && hsLive.amvPct === 4.5 && hsLive.realPct === 2.0 && hsLive.diverge === 2.5;
  const frozenOverlayOk = frozenOv.liveMode === false && hsFrozen.amvPct === 2.0 && hsFrozen.realPct === 1.0 && hsFrozen.diverge === 1.0;

  const hasContribBars = host.querySelectorAll('.iamv-ctb-row').length >= 5;
  const hasTopStock = !!host.querySelector('.iamv-top-nm[data-open-kline="600519.SH"]');

  const firstRowDefault = host.querySelector('.iamv-row')?.getAttribute('data-iamv-row') || '';
  const secondRowCode = host.querySelectorAll('.iamv-row')[1]?.getAttribute('data-iamv-row') || '';

  // 切换表头排序（amv_pct 降序/升序、name 升序）ALL 均必须置顶
  host.querySelector('[data-iamv-sort="amv_pct"]').click();
  const firstRowAmvDesc = host.querySelector('.iamv-row')?.getAttribute('data-iamv-row') || '';
  host.querySelector('[data-iamv-sort="amv_pct"]').click();
  const firstRowAmvAsc = host.querySelector('.iamv-row')?.getAttribute('data-iamv-row') || '';
  host.querySelector('[data-iamv-sort="name"]').click();
  const firstRowName = host.querySelector('.iamv-row')?.getAttribute('data-iamv-row') || '';

  // 60s 缓存期内：force=false 不重拉且 .ig-note 隐藏；force=true 穿透重拉 board_flow & series
  const lenBeforeCached = calls.length;
  await indexgrid.load(st, [], false);
  const cachedCalls = calls.slice(lenBeforeCached);
  const cachedNoRefetch = !cachedCalls.some((c) => c.includes('/board_flow') || c.includes('/series'));
  const noteHiddenInAmv = host.querySelector('.ig-note').classList.contains('ig-off');

  const lenBeforeForce = calls.length;
  await indexgrid.load(st, [], true);
  const forceCalls = calls.slice(lenBeforeForce);
  const forceRefetched = forceCalls.some((c) => c.includes('/api/p/sector/board_flow'))
    && forceCalls.some((c) => c.includes('/api/p/sector/series'));
  const noteHiddenAfterForce = host.querySelector('.ig-note').classList.contains('ig-off');

  // 切换周期到 10天
  const lenBeforeWin = calls.length;
  toolHost.querySelector('[data-ig-amv-win="10"]').click();
  await new Promise((r) => setTimeout(r, 40));
  const winCalls = calls.slice(lenBeforeWin);
  const win10Fetched = winCalls.some((c) => c.includes('board_flow?level=INDEX&period=10'))
    && winCalls.some((c) => c.includes('period=10') && c.includes('/series'))
    && winCalls.some((c) => c.includes('period=10') && c.includes('/contrib'));

  // 点击 沪深300 行 -> 右侧切为沪深300体检卡
  host.querySelector('[data-iamv-row="000300.SH"]').click();
  await new Promise((r) => setTimeout(r, 40));
  const selDetailTitle = host.querySelector('.iamv-title')?.textContent || '';
  const hs300RowSel = host.querySelector('[data-iamv-row="000300.SH"]')?.classList.contains('is-sel');

  // 点击 [龙队穿透 ↗] 触发 panel:dp-focus
  let dpDetail = null;
  window.addEventListener('panel:dp-focus', (ev) => { dpDetail = ev.detail; });
  host.querySelector('[data-iamv-dp]').click();

  // 时光机换日清空缓存并重拉
  const lenBeforeReset = calls.length;
  indexgrid.resetForClockChange(st, true);
  await indexgrid.load(st, []);
  await new Promise((r) => setTimeout(r, 40));
  const resetCalls = calls.slice(lenBeforeReset);
  const resetRefetched = resetCalls.some((c) => c.includes('/rank_recent'))
    && resetCalls.some((c) => c.includes('/board_flow'));

  // F5 刷新场景：无实时 amv_live 推送，仅通过 summary.idx_amv_series 即时渲染 AMV 曲线/圆点/读数
  toolHost.querySelector('[data-ig-mode="grid"]').click();
  indexgrid.setAmvSummary(st, {
    ok: true,
    date: '2026-12-24',
    idx_amv_series: {
      ts: ['09:30', '09:35', '09:40'],
      codes: { '000300.SH': [0.1, 0.35, 0.62] },
    },
  });
  await indexgrid.load(st, [{ code: '000300.SH', name: '沪深300' }], true);
  const f5Cell = host.querySelector('.ig-cell[data-code="000300.SH"]');
  const f5AmvLineD = f5Cell?.querySelector('.ig-amv-line')?.getAttribute('d') || '';
  const f5AmvDotVisible = !!f5Cell && !f5Cell.querySelector('.ig-amv-dot')?.hasAttribute('hidden');
  const f5AmvReadout = f5Cell?.querySelector('.ig-amv-tag')?.textContent || '';

  indexgrid.unbind(st);

  // evo boardOnly=true：右键拖拽框选即时刷新 + 20s 轮询重绘保留 + Escape 清除
  const evoCard = doc.createElement('div');
  const evoBody = doc.createElement('div');
  evoCard.appendChild(evoBody);
  doc.body.appendChild(evoCard);
  const evoCodes = Array.from({ length: 10 }, (_, i) => [`BK${String(i + 1).padStart(3, '0')}`, `板块${i + 1}`]);
  const evoWeights = Object.fromEntries(evoCodes.map(([c], i) => [c, 10 - i * 0.5]));
  const evoSnaps = [0, 30, 60, 90, 120, 150, 180, 210, 240].map((tm, si) => {
    const mins = tm <= 120 ? 570 + tm : 780 + (tm - 120);
    const ts = `2026-10-23 ${String(Math.floor(mins / 60)).padStart(2, '0')}:${String(mins % 60).padStart(2, '0')}:00`;
    return {
      ts, all: Number((si * 0.3).toFixed(2)), idx_chg: {},
      boards: Object.fromEntries(evoCodes.map(([c, name], bi) => [c, {
        name, amv_pct: Number(((si + 1) * (10 - bi * 0.6)).toFixed(2)),
        chg_e: 1.0, chg_w: 1.0, amt_share: 10 - bi * 0.5,
      }])),
    };
  });
  const evoTrack = { date: '20261023', weights_date: '2026-10-22', weights: evoWeights, snapshots: evoSnaps, stale: false };
  const rangeEvents = [];
  const evoSt = evo.createState(evoCard, evoBody, {
    boardOnly: true,
    track: () => evoTrack,
    amv: () => null,
    onRangeChange: (r) => rangeEvents.push(r),
  });
  evo.bind(evoSt);
  evo.paint(evoSt);
  const evoValFull = evoBody.querySelector('.evo-rank-val')?.textContent || '';
  const evoSvg = evoBody.querySelector('svg.st-chart[data-evo]');
  evoSvg.getBoundingClientRect = () => ({ left: 0, width: 650, top: 0, height: 340 });
  evoSvg.dispatchEvent(new dom.window.MouseEvent('mousedown', { bubbles: true, button: 2, clientX: 160 }));
  evoSvg.dispatchEvent(new dom.window.MouseEvent('mousemove', { bubbles: true, clientX: 480 }));
  const evoValDuringDrag = evoBody.querySelector('.evo-rank-val')?.textContent || '';
  evoSvg.dispatchEvent(new dom.window.MouseEvent('mouseup', { bubbles: true, button: 2, clientX: 480 }));

  const evoClearBtnImmediate = !!evoBody.querySelector('[data-act="evo-clear"]');
  const evoRangeDisplayAfterUp = evoBody.querySelector('.evo-range')?.getAttribute('display') || '';
  const evoRangeHasRectAfterUp = !!evoBody.querySelector('.evo-range rect');
  const evoValAfterUp = evoBody.querySelector('.evo-rank-val')?.textContent || '';
  const evoRangeEventAfterUp = rangeEvents.length > 0 && rangeEvents[rangeEvents.length - 1] !== null;

  // 模拟 20s 轮询重绘：选区框与区间差值榜单必须保留
  evo.paint(evoSt);
  const evoClearBtnAfterRepaint = !!evoBody.querySelector('[data-act="evo-clear"]');
  const evoRangeDisplayAfterRepaint = evoBody.querySelector('.evo-range')?.getAttribute('display') || '';
  const evoRangeHasRectAfterRepaint = !!evoBody.querySelector('.evo-range rect');
  const evoValAfterRepaint = evoBody.querySelector('.evo-rank-val')?.textContent || '';

  // 派发 window Escape 清除区间并回调 onRangeChange(null)
  dom.window.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape' }));
  const evoRangeClearedByEsc = evoSt.range === null && !evoBody.querySelector('[data-act="evo-clear"]');
  const evoRangeCallbackNullOnEsc = rangeEvents[rangeEvents.length - 1] === null;
  const evoValAfterEsc = evoBody.querySelector('.evo-rank-val')?.textContent || '';
  evo.unbind(evoSt);

  dom.window.close();
  return {
    colsHiddenInAmv,
    amvBarShownInAmv,
    regimeText,
    rowsCount,
    firstRowDefault,
    secondRowCode,
    firstRowAmvDesc,
    firstRowAmvAsc,
    firstRowName,
    cachedNoRefetch,
    noteHiddenInAmv,
    forceRefetched,
    noteHiddenAfterForce,
    hasDetailChart,
    hasRibbon,
    hasClosePanel,
    hasNoisyBars,
    sparkSolidColored,
    igAmvPathOk,
    igAmvDotOk,
    f5AmvLineOk: f5AmvLineD.startsWith('M') && f5AmvLineD.includes('L'),
    f5AmvDotVisible,
    f5AmvReadoutOk: f5AmvReadout.includes('AMV') && f5AmvReadout.includes('0.62%'),
    liveOverlayOk,
    frozenOverlayOk,
    hasContribBars,
    hasTopStock,
    win10Fetched,
    selDetailTitle,
    hs300RowSel,
    dpDetail,
    resetRefetched,
    cssInjected: !!doc.getElementById('intraday-index-amv-css'),
    evoClearBtnImmediate,
    evoRangeDisplayAfterUp,
    evoRangeHasRectAfterUp,
    evoRangeEventAfterUp,
    evoDragSynced: evoValDuringDrag !== '' && evoValDuringDrag !== evoValFull,
    evoRangeValChanged: evoValAfterUp !== '' && evoValAfterUp !== evoValFull,
    evoClearBtnAfterRepaint,
    evoRangeDisplayAfterRepaint,
    evoRangeHasRectAfterRepaint,
    evoValPreservedAfterRepaint: evoValAfterRepaint === evoValAfterUp,
    evoRangeClearedByEsc,
    evoRangeCallbackNullOnEsc,
    evoValRestoredAfterEsc: evoValAfterEsc === evoValFull,
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  console.log(JSON.stringify(await run()));
}
