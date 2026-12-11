/**
 * Hero Dual-Stage & Tabbed Workbench · 真 DOM 运行器（jsdom）。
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

function mkKline(code, pre, deltaEnd, amtPerMin) {
  const slots = mkASlots();
  const points = slots.map((t, i) => {
    const pct = (deltaEnd * i) / (slots.length - 1);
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
        '^N225': { code: '^N225', name: '日经225', status: 'ok', last_pct: 0.90, points: mkAsianPts(0.20) },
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
  globalThis.AbortController = dom.window.AbortController || AbortController;

  const calls = [];
  const api = {
    async get(p) {
      calls.push(p);
      if (p.indexOf('/api/p/kline/intraday/880008.SH') === 0) return mkKline('880008.SH', 1000, 0.80, 1.2e9);
      if (p.indexOf('/api/p/kline/intraday/399303.SZ') === 0) return mkKline('399303.SZ', 2000, 1.60, 0.8e9);
      if (p.indexOf('/api/p/kline/intraday/000300.SH') === 0) return mkKline('000300.SH', 3800, 0.35, 0.5e9);
      if (p.indexOf('/api/p/kline/intraday_multi/880008.SH') === 0) {
        return { ok: true, days: [{ date: '20261210', points: mkKline('880008.SH', 1000, 0.1, 1e9).points }] };
      }
      if (p.indexOf('/global-indices') === 0) return mkGlobalPayload();
      return {};
    },
  };

  const heroHost = doc.getElementById('hero');
  const st = hero.createState(heroHost, { api });
  hero.bind(st);
  await hero.load(st, { force: false });

  // Mock SVG bounding rects so pointermove maps clientX cleanly
  st.dom.lSvg.getBoundingClientRect = () => ({ left: 0, width: 600, top: 0, height: 188 });
  st.dom.rSvg.getBoundingClientRect = () => ({ left: 0, width: 600, top: 0, height: 188 });

  const out = {};
  out.initial = {
    panes: heroHost.querySelectorAll('.it-hero-pane.pv-card').length,
    lHeadTxt: st.dom.lHead.textContent,
    rHeadTxt: st.dom.rHead.textContent,
    mode: st.mode,
    preBandCount: st.dom.rSvg.querySelectorAll('.it-hero-lead-band').length,
    asianLines: st.dom.rSvg.querySelectorAll('.it-hero-line').length,
    leftLines: st.dom.lSvg.querySelectorAll('.it-hero-line').length,
    volPaths: st.dom.lSvg.querySelectorAll('.it-hero-vup, .it-hero-vdn').length,
    klineLinks: heroHost.querySelectorAll('[data-open-kline]').length,
    staleBadges: st.dom.rHead.querySelectorAll('.it-tag-stale, .it-tag-err').length,
    scissorsPresent: st.dom.lHead.textContent.includes('剪刀差') && st.dom.lHead.textContent.includes('+0.80pp'),
    styleInjected: !!doc.getElementById('intraday-hero-css'),
  };

  // Overlay toggle: click 沪深300
  const ov300 = heroHost.querySelector('[data-hero-ov="000300.SH"]');
  ov300.click();
  await new Promise((r) => setTimeout(r, 20));
  const ov300Live = heroHost.querySelector('[data-hero-ov="000300.SH"]');
  out.overlay = {
    pressed: ov300Live ? ov300Live.getAttribute('aria-pressed') : null,
    leftLinesAfter: st.dom.lSvg.querySelectorAll('.it-hero-line').length,
    fetched300: calls.some((c) => c.includes('000300.SH')),
  };

  // Bidirectional sync: left pointermove -> syncs right
  st.dom.lSvg.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 250 }));
  const lCrossL = st.dom.lSvg.querySelector('.it-hero-cross');
  const rCrossL = st.dom.rSvg.querySelector('.it-hero-cross');
  out.syncFromLeft = {
    lVisible: !!lCrossL && !lCrossL.hasAttribute('hidden'),
    rVisible: !!rCrossL && !rCrossL.hasAttribute('hidden'),
    lTipShown: !st.dom.lTip.hidden,
    rTipShown: !st.dom.rTip.hidden,
    lTipHasScissors: st.dom.lTip.textContent.includes('剪刀差'),
    rTipHasAsian: st.dom.rTip.textContent.includes('日经225') && st.dom.rTip.textContent.includes('纳指期货'),
  };

  // Right pointermove in pre-open Asian window (x near 08:30 -> left shows pre-open note)
  st.dom.rSvg.dispatchEvent(new dom.window.MouseEvent('pointermove', { bubbles: true, clientX: 85 }));
  out.syncFromRightPre = {
    lVisible: !lCrossL.hasAttribute('hidden'),
    rVisible: !rCrossL.hasAttribute('hidden'),
    lTipPreNote: st.dom.lTip.textContent.includes('亚盘早盘'),
    rTipText: st.dom.rTip.textContent,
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

  // Switch to overnight mode
  const ovModeBtn = heroHost.querySelector('[data-hero-mode="overnight"]');
  ovModeBtn.click();
  out.overnight = {
    mode: st.mode,
    preBandCount: st.dom.rSvg.querySelectorAll('.it-hero-lead-band').length,
    seriesPills: heroHost.querySelectorAll('[data-hero-series]').length,
    linesDrawn: st.dom.rSvg.querySelectorAll('.it-hero-line').length,
  };

  // Workbench lazy tabs test
  const wbHost = doc.getElementById('wb');
  workbench.injectWorkbenchCss(doc);
  const activations = [];
  const pSector = doc.createElement('div');
  const pPanic = doc.createElement('div');
  const pEvo = doc.createElement('div');
  const pResearch = doc.createElement('div');
  const pAudit = doc.createElement('div');
  const wb = workbench.createState(wbHost, {
    defaultTab: 'sector',
    panels: { sector: pSector, panic: pPanic, evo: pEvo, research: pResearch, audit: pAudit },
    onActivate: (id, info) => activations.push({ id, firstMount: info.firstMount }),
  });
  workbench.bind(wb);
  workbench.renderSummary(wb, {
    panic: { ok: true, value: 35.0, state: '正常' },
    breadth: { today: { up: 2500, down: 2400, limit_up: 50, limit_down: 5, amount: 9e11 } },
    amv: { all: { amv_pct: 0.5 }, holdings: [] },
    intraday: { signals: [{}] },
  }, { 正常: 'normal' });
  const beforeTabs = {
    sectorVisible: !wb.panelEls.get('sector').hidden,
    panicHidden: wb.panelEls.get('panic').hidden,
    auditHidden: wb.panelEls.get('audit').hidden,
    selectedCount: wbHost.querySelectorAll('[role="tab"][aria-selected="true"]').length,
  };
  wbHost.querySelector('[data-wb-tab="audit"]').click();
  wbHost.querySelector('[data-wb-tab="panic"]').click();
  wbHost.querySelector('[data-wb-tab="audit"]').click(); // re-visit -> firstMount false
  out.workbench = {
    beforeTabs,
    activeAfter: wb.activeTab,
    activations,
    styleInjected: !!doc.querySelector('style[data-it-workbench-css]'),
    stripPills: wbHost.querySelectorAll('.it-wb-pill').length,
  };

  workbench.unbind(wb);
  hero.unbind(st);
  dom.window.close();
  return out;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  console.log(JSON.stringify(await run()));
}
