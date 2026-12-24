/**
 * Hero Dual-Stage & Sticky 3-Group Workbench · 真 DOM 运行器（jsdom）。
 */
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = path.resolve(HERE, '../../../..');
const REPO = path.resolve(PANEL, '../..');
const JSDOM_API = path.join(REPO, 'node_modules', 'jsdom', 'lib', 'api.js');

const jsdomMod = await import(new URL('file:///' + JSDOM_API.replace(/\\/g, '/')));
const JSDOM = jsdomMod.JSDOM || (jsdomMod.default && jsdomMod.default.JSDOM);

const hero = await import(new URL('../frontend/hero.js', import.meta.url).href);
const workbench = await import(new URL('../frontend/workbench.js', import.meta.url).href);

function mkASlots() {
  const s = [];
  const push = (h, m) => s.push(String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0'));
  for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m += 1) push(Math.floor(m / 60), m % 60);
  for (let m = 13 * 60 + 1; m <= 15 * 60; m += 1) push(Math.floor(m / 60), m % 60);
  return s;
}

function mkKline(code, pre, startPct, endPct, amtPerMin) {
  const slots = mkASlots();
  const points = slots.map((t, i) => {
    const pct = startPct + ((endPct - startPct) * i) / (slots.length - 1);
    const close = Number((pre * (1 + pct / 100)).toFixed(3));
    return { t, close, avg: close, volume: 1000, amount: amtPerMin || 1e9 };
  });
  return {
    ok: true, code, date: '20261211',
    pre_close: pre,
    session: { start: '09:30', end: '15:00', slots, slot_count: slots.length },
    points, count: points.length,
  };
}

function mkGlobalPayload() {
  const mkAsianPts = (base) => [
    { t: '08:00', pct: base },
    { t: '08:30', pct: base + 0.08 },
    { t: '09:00', pct: base + 0.15 },
    { t: '09:30', pct: base + 0.25 },
    { t: '10:30', pct: base + 0.45 },
    { t: '14:00', pct: base + 0.60 },
    { t: '15:00', pct: base + 0.70 },
  ];
  const pcts241 = Array.from({ length: 241 }, (_, i) => Number((0.2 + (0.8 * i) / 240).toFixed(3)));
  return {
    ok: true,
    asian_beijing: {
      series: {
        '^N225': { code: '^N225', name: '日经225', status: 'ok', last_price: 39250.5, last_pct: 0.90, points: mkAsianPts(0.20) },
        '^KS11': { code: '^KS11', name: '韩国KOSPI', status: 'stale', last_pct: 0.45, points: mkAsianPts(-0.25) },
        'NQ=F': { code: 'NQ=F', name: '纳指期货', status: 'ok', last_pct: 1.10, points: mkAsianPts(0.40) },
      },
    },
    overnight_norm: {
      series: {
        '^IXIC': { code: '^IXIC', name: '纳斯达克', status: 'ok', last_pct: 1.25, pcts: pcts241 },
        '^GSPC': { code: '^GSPC', name: '标普500', status: 'ok', last_pct: 0.72, pcts: pcts241 },
        '^DJI': { code: '^DJI', name: '道琼斯', status: 'ok', last_pct: 0.41, pcts: pcts241 },
        '^N225': { code: '^N225', name: '日经225', status: 'ok', last_pct: 0.90, pcts: pcts241 },
        '^KS11': { code: '^KS11', name: '韩国KOSPI', status: 'stale', last_pct: 0.45, pcts: pcts241 },
      },
    },
  };
}

export async function run() {
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="hero"></div><div id="wb"></div></body></html>',
    { pretendToBeVisual: true, url: 'http://127.0.0.1:8810/' });
  const doc = dom.window.document;
  globalThis.document = doc;
  globalThis.window = dom.window;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;
  globalThis.AbortController = dom.window.AbortController || AbortController;

  const calls = [];
  const api = {
    async get(p) {
      calls.push(p);
      if (p.indexOf('/api/p/kline/intraday/880008.SH') === 0) return mkKline('880008.SH', 1000, 0.50, 1.30, 1.2e9);
      if (p.indexOf('/api/p/kline/intraday/000300.SH') === 0) return mkKline('000300.SH', 3800, 0.60, 1.10, 0.5e9);
      if (p.indexOf('/api/p/kline/intraday/000688.SH') === 0) return mkKline('000688.SH', 1050, -0.30, 1.80, 0.4e9);
      if (p.indexOf('/api/p/kline/intraday_multi/880008.SH') === 0) {
        return { ok: true, days: [{ date: '20261210', points: mkKline('880008.SH', 1000, 0.1, 0.2, 1e9).points }] };
      }
      if (p.indexOf('/global-indices') === 0) return mkGlobalPayload();
      return {};
    },
  };

  const heroHost = doc.getElementById('hero');
  const st = hero.createState(heroHost, { api });
  hero.bind(st);
  await hero.load(st, { force: false });
  hero.setAmvSummary(st, {
    ok: true, date: '20261211',
    all_series: [{ t: '09:30', all: 0.6 }, { t: '11:30', all: 1.0 }, { t: '15:00', all: 1.4 }],
  });

  st.dom.lSvg.getBoundingClientRect = () => ({ left: 0, width: 600, top: 0, height: 196 });
  st.dom.rSvg.getBoundingClientRect = () => ({ left: 0, width: 600, top: 0, height: 196 });

  const out = {};
  out.initial = {
    panes: heroHost.querySelectorAll('.it-hero-pane.pv-card').length,
    lTitle: st.dom.lHead.querySelector('.it-hero-title') ? st.dom.lHead.querySelector('.it-hero-title').textContent : null,
    lTopDirectPills: st.dom.lHead.querySelectorAll('.it-hero-top > .it-hero-pills [data-hero-a]').length,
    rTitle: st.dom.rHead.querySelector('.it-hero-title').textContent,
    aPills: heroHost.querySelectorAll('[data-hero-a]').length,
    mode: st.mode,
    modeLabels: Array.from(st.dom.rHead.querySelectorAll('[data-hero-mode]')).map((b) => b.textContent),
    preBandCount: st.dom.rSvg.querySelectorAll('.it-hero-lead-band').length,
    asianLines: st.dom.rSvg.querySelectorAll('.it-hero-line').length,
    leftLines: st.dom.lSvg.querySelectorAll('.it-hero-line').length,
    // 全A/沪深300都在 +0.5% ~ +1.3%，非对称轴不应画 0% 虚线
    leftZeroLines: st.dom.lSvg.querySelectorAll('.it-hero-zero').length,
    volPaths: st.dom.lSvg.querySelectorAll('.it-hero-vup, .it-hero-vdown').length,
    staleBadges: st.dom.rHead.querySelectorAll('.it-tag-stale, .it-tag-err').length,
    styleInjected: !!doc.getElementById('intraday-hero-css'),
  };

  // Toggle AMV_ALL off/on must NOT trigger /api/p/kline/intraday/AMV_ALL
  const amvPill = heroHost.querySelector('[data-hero-a="AMV_ALL"]');
  const amvPath = st.dom.lSvg.querySelector('.it-hero-line[data-virtual="1"]');
  const amvVirtualSafe = !!amvPill && !amvPill.hasAttribute('data-ctx') && !amvPill.hasAttribute('data-open-kline')
    && !!amvPath && !amvPath.hasAttribute('data-ctx') && !amvPath.hasAttribute('data-open-kline');
  amvPill.click();
  heroHost.querySelector('[data-hero-a="AMV_ALL"]').click();
  await new Promise((r) => setTimeout(r, 10));
  const amvNoKlineFetch = !calls.some((c) => c.includes('AMV_ALL'));

  // Toggle on 科创板 (000688.SH) -> crosses 0% -> zero line appears
  const kcBtn = heroHost.querySelector('[data-hero-a="000688.SH"]');
  kcBtn.click();
  await new Promise((r) => setTimeout(r, 20));
  const kcLive = heroHost.querySelector('[data-hero-a="000688.SH"]');
  out.toggleKc = {
    pressed: kcLive ? kcLive.getAttribute('aria-pressed') : null,
    leftLinesAfter: st.dom.lSvg.querySelectorAll('.it-hero-line').length,
    leftZeroLinesAfter: st.dom.lSvg.querySelectorAll('.it-hero-zero').length,
    fetchedKc: calls.some((c) => c.includes('000688.SH')),
    amvVirtualSafe,
    amvNoKlineFetch,
  };

  // Bidirectional sync: left pointermove -> syncs right
  st.dom.lSvg.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 250 }));
  const lCrossL = st.dom.lSvg.querySelector('.it-hero-cross');
  const rCrossL = st.dom.rSvg.querySelector('.it-hero-cross');
  out.syncFromLeft = {
    lVisible: !!lCrossL && !lCrossL.hasAttribute('hidden'),
    rVisible: !!rCrossL && !rCrossL.hasAttribute('hidden'),
    lTipShown: !st.dom.lTip.hidden,
    lTipHasAmvAll: st.dom.lTip.textContent.includes('全A活跃'),
    rTipShown: !st.dom.rTip.hidden,
    rTipHasAsian: st.dom.rTip.textContent.includes('日本') && st.dom.rTip.textContent.includes('纳指期货'),
  };

  // Right pointermove in pre-open Asian window
  st.dom.rSvg.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 85 }));
  out.syncFromRightPre = {
    lVisible: !lCrossL.hasAttribute('hidden'),
    rVisible: !rCrossL.hasAttribute('hidden'),
    lTipPreNote: st.dom.lTip.textContent.includes('亚盘早盘'),
  };

  // Pointer leave hides both crosshairs & tooltips
  st.dom.rSvg.dispatchEvent(new dom.window.MouseEvent('pointerleave', { bubbles: true }));
  out.afterLeave = {
    lHidden: lCrossL.hasAttribute('hidden'),
    rHidden: rCrossL.hasAttribute('hidden'),
    tipsHidden: st.dom.lTip.hidden && st.dom.rTip.hidden,
  };

  // Hide one Asian series pill (^N225)
  const n225Btn = heroHost.querySelector('[data-hero-series="^N225"]');
  n225Btn.click();
  const n225Live = heroHost.querySelector('[data-hero-series="^N225"]');
  out.hideOneCurve = {
    pressed: n225Live ? n225Live.getAttribute('aria-pressed') : null,
    asianLinesAfterHide: st.dom.rSvg.querySelectorAll('.it-hero-line').length,
  };

  // Switch to US mode ("美股"): strictly 3 US indices, NO ^N225 or ^KS11
  const usModeBtn = heroHost.querySelector('[data-hero-mode="us"]');
  usModeBtn.click();
  out.usMode = {
    mode: st.mode,
    preBandCount: st.dom.rSvg.querySelectorAll('.it-hero-lead-band').length,
    seriesCodes: Array.from(heroHost.querySelectorAll('[data-hero-series]')).map((b) => b.getAttribute('data-hero-series')),
    linesDrawn: st.dom.rSvg.querySelectorAll('.it-hero-line').length,
  };

  // Left pane context-menu attributes (pills + lines + dynamic stage/pane focus, zero data-open-kline)
  const aPills = Array.from(heroHost.querySelectorAll('[data-hero-a]'));
  const lLines = Array.from(st.dom.lSvg.querySelectorAll('.it-hero-line'));
  const lStage = heroHost.querySelector('[data-hero-pane="L"] .it-hero-stage');
  const lPane = heroHost.querySelector('[data-hero-pane="L"]');
  const focusBefore = { stageCode: lStage.getAttribute('data-code'), paneCode: lPane.getAttribute('data-code') };
  // Turn off 全A & 科创板 -> only 沪深300 stays selected -> focus switches to 000300.SH
  heroHost.querySelector('[data-hero-a="880008.SH"]').click();
  heroHost.querySelector('[data-hero-a="000688.SH"]').click();
  const focusSolo = {
    stageCtx: lStage.getAttribute('data-ctx'),
    stageCode: lStage.getAttribute('data-code'),
    stageName: lStage.getAttribute('data-name'),
    paneCode: lPane.getAttribute('data-code'),
  };
  const realAPills = aPills.filter((b) => b.getAttribute('data-hero-a') !== 'AMV_ALL');
  const realLLines = lLines.filter((p) => !p.hasAttribute('data-virtual'));
  out.leftCtx = {
    allPillsHaveCtx: realAPills.length === 6 && realAPills.every((b) => b.getAttribute('data-ctx') === 'stock' && b.getAttribute('data-code') && b.getAttribute('data-name')),
    noPillHasOpenKline: aPills.every((b) => !b.hasAttribute('data-open-kline')),
    allLinesHaveCtx: realLLines.length >= 2 && realLLines.every((p) => p.getAttribute('data-ctx') === 'stock' && p.getAttribute('data-code') && p.getAttribute('data-name')),
    focusBefore,
    focusSolo,
  };

  // Right pane native shell context-menu attributes (US mode + intraday mode, zero custom .it-hero-ctx)
  const rStage = heroHost.querySelector('[data-hero-pane="R"] .it-hero-stage');
  const rPane = heroHost.querySelector('[data-hero-pane="R"]');
  const usPills = Array.from(heroHost.querySelectorAll('[data-hero-series]'));
  const usLines = Array.from(st.dom.rSvg.querySelectorAll('.it-hero-line'));
  const usFocusDefault = {
    stageCtx: rStage.getAttribute('data-ctx'),
    stageCode: rStage.getAttribute('data-code'),
    stageName: rStage.getAttribute('data-name'),
    paneCode: rPane.getAttribute('data-code'),
  };
  // Hide ^IXIC & ^GSPC -> solo ^DJI stays visible -> focus switches to ^DJI
  heroHost.querySelector('[data-hero-series="^IXIC"]').click();
  heroHost.querySelector('[data-hero-series="^GSPC"]').click();
  const usFocusSolo = {
    stageCtx: rStage.getAttribute('data-ctx'),
    stageCode: rStage.getAttribute('data-code'),
    stageName: rStage.getAttribute('data-name'),
    paneCode: rPane.getAttribute('data-code'),
  };

  // Switch back to intraday & restore ^N225 (was hidden in hideOneCurve)
  heroHost.querySelector('[data-hero-mode="intraday"]').click();
  heroHost.querySelector('[data-hero-series="^N225"]').click();
  const asianPills = Array.from(heroHost.querySelectorAll('[data-hero-series]'));
  const asianLines = Array.from(st.dom.rSvg.querySelectorAll('.it-hero-line'));
  const asianFocusDefault = {
    stageCtx: rStage.getAttribute('data-ctx'),
    stageCode: rStage.getAttribute('data-code'),
    stageName: rStage.getAttribute('data-name'),
    paneCode: rPane.getAttribute('data-code'),
  };
  // Hide ^N225 -> ^KS11 & NQ=F remain -> focus switches to first visible (^KS11)
  heroHost.querySelector('[data-hero-series="^N225"]').click();
  const asianFocusFirstVisible = {
    stageCode: rStage.getAttribute('data-code'),
    stageName: rStage.getAttribute('data-name'),
    paneCode: rPane.getAttribute('data-code'),
  };
  // Hide ^KS11 too -> solo NQ=F -> focus switches to NQ=F
  heroHost.querySelector('[data-hero-series="^KS11"]').click();
  const asianFocusSolo = {
    stageCode: rStage.getAttribute('data-code'),
    stageName: rStage.getAttribute('data-name'),
    paneCode: rPane.getAttribute('data-code'),
  };

  // Right-click must bubble to document for native shell #ctx-menu (no preventDefault, no .it-hero-ctx)
  let docCtxBubbled = 0;
  doc.addEventListener('contextmenu', () => { docCtxBubbled += 1; });
  const rN225Pill = heroHost.querySelector('[data-hero-series="^N225"]');
  const cmPillEv = new dom.window.MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 120, clientY: 160 });
  rN225Pill.dispatchEvent(cmPillEv);
  const cmStageEv = new dom.window.MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 140, clientY: 180 });
  rStage.dispatchEvent(cmStageEv);
  const hasCtxAttrs = (el) => el.getAttribute('data-ctx') === 'stock' && !!el.getAttribute('data-code') && !!el.getAttribute('data-name');
  out.rightCtx = {
    allUsPillsHaveCtx: usPills.length === 3 && usPills.every(hasCtxAttrs),
    noUsPillHasOpenKline: usPills.every((b) => !b.hasAttribute('data-open-kline')),
    allUsLinesHaveCtx: usLines.length === 3 && usLines.every(hasCtxAttrs),
    usFocusDefault,
    usFocusSolo,
    allAsianPillsHaveCtx: asianPills.length === 3 && asianPills.every(hasCtxAttrs),
    noAsianPillHasOpenKline: asianPills.every((b) => !b.hasAttribute('data-open-kline')),
    allAsianLinesHaveCtx: asianLines.length === 3 && asianLines.every(hasCtxAttrs),
    asianFocusDefault,
    asianFocusFirstVisible,
    asianFocusSolo,
    bubbledToShell: docCtxBubbled === 2 && !cmPillEv.defaultPrevented && !cmStageEv.defaultPrevented,
    noCustomCtxDom: !doc.querySelector('.it-hero-ctx'),
  };

  // Monotonic loadSeq guard: stale slow load must not overwrite newer load
  let resolveSlow;
  const slowPromise = new Promise((r) => { resolveSlow = r; });
  let slowCall = true;
  const raceHost = doc.createElement('div');
  doc.body.appendChild(raceHost);
  const raceSt = hero.createState(raceHost, {
    api: {
      async get(p) {
        if (p.startsWith('/global-indices')) {
          if (slowCall) { slowCall = false; return slowPromise; }
          return { ok: true, asof: '2026-12-11 14:00:00', asian_beijing: { series: {} } };
        }
        return null;
      },
    },
  });
  hero.bind(raceSt);
  const pSlow = hero.load(raceSt, { force: true });
  const pFast = hero.load(raceSt, { force: true });
  await pFast;
  resolveSlow({ ok: true, asof: '2026-12-10 09:31:00', asian_beijing: { series: {} } });
  await pSlow;
  out.loadSeqGuard = { finalAsof: raceSt.global && raceSt.global.asof };
  hero.unbind(raceSt);
  raceHost.remove();

  // Sticky 3-group workbench lazy tabs test
  const wbHost = doc.getElementById('wb');
  workbench.injectWorkbenchCss(doc);
  const activations = [];
  const pIndex = doc.createElement('div');
  const pSector = doc.createElement('div');
  const pPen = doc.createElement('div');
  const wb = workbench.createState(wbHost, {
    defaultTab: 'index',
    panels: { index: pIndex, sector: pSector, penetration: pPen },
    onActivate: (id, info) => activations.push({ id, firstMount: info.firstMount }),
  });
  workbench.bind(wb);
  workbench.renderSummary(wb, {
    panic: { ok: true, value: 35.0, state: '正常' },
    breadth: { today: { up: 2500, down: 2400, limit_up: 50, limit_down: 5, amount: 9e11 } },
    amv: { all: { amv_pct: 0.5 }, holdings: [] },
    intraday: { market_turnover: { total_amount: 9e11 } },
  }, { 正常: 'normal' });
  const beforeTabs = {
    indexVisible: !wb.panelEls.get('index').hidden,
    sectorHidden: wb.panelEls.get('sector').hidden,
    penetrationHidden: wb.panelEls.get('penetration').hidden,
    selectedCount: wbHost.querySelectorAll('[role="tab"][aria-selected="true"]').length,
  };
  const evoAliasOk = workbench.activateTab(wb, 'evo');
  wbHost.querySelector('[data-wb-tab="penetration"]').click();
  wbHost.querySelector('[data-wb-tab="sector"]').click();
  out.workbench = {
    beforeTabs,
    evoAliasOk,
    activeAfter: wb.activeTab,
    activations,
    styleInjected: !!doc.querySelector('style[data-it-workbench-css]'),
    stripPills: wbHost.querySelectorAll('.it-wb-pill').length,
    hasStickyNav: !!wbHost.querySelector('.it-wb-nav'),
  };

  workbench.unbind(wb);
  hero.unbind(st);
  dom.window.close();
  return out;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  console.log(JSON.stringify(await run()));
}
