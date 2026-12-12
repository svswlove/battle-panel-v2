/**
 * 盘中卡整卡挂载（真 frontend.js + 真载荷）与成交额 / 3×3 矩阵真 DOM 运行器（jsdom）。
 * 从原 audit_dom.mjs 迁移出非审计测试；供 test_hero_workbench.py 与 test_quotes.py 调用。
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = path.resolve(HERE, '../../../..');
const REPO = path.resolve(PANEL, '../..');
const JSDOM_API = path.join(REPO, 'node_modules', 'jsdom', 'lib', 'api.js');

const jsdomMod = await import(new URL('file:///' + JSDOM_API.replace(/\\/g, '/')));
const JSDOM = jsdomMod.JSDOM || (jsdomMod.default && jsdomMod.default.JSDOM);

const FIXTURE = path.join(HERE, 'fixtures/intraday_payload.json');
const payload = JSON.parse(fs.readFileSync(FIXTURE, 'utf8'));

function mkIdxSlots() {
  const s = [];
  const push = (h, m) => s.push(String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0'));
  for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m += 1) push(Math.floor(m / 60), m % 60);
  for (let m = 13 * 60 + 1; m <= 15 * 60; m += 1) push(Math.floor(m / 60), m % 60);
  return s;
}

function mkIdxPoints(pre, n, scale) {
  const slots = mkIdxSlots();
  const k = scale == null ? 1 : scale;
  const out = [];
  for (let i = 0; i < n; i += 1) {
    const wob = (i % 7) - 3;
    out.push({
      t: slots[i],
      close: Math.round((pre + wob) * 100) / 100,
      avg: Math.round((pre + wob * 0.6) * 100) / 100,
      volume: i ? 1e6 : 0,
      amount: i ? Math.round(1e8 * (1 + (i % 5)) * k) : 0,
      cum_volume: i ? 1e6 : 0,
    });
  }
  return out;
}

function mkDailyBars(n) {
  const bars = [];
  let c = 3200;
  for (let i = 0; i < n; i += 1) {
    const o = c;
    const delta = ((i % 5) - 2) * 12;
    c = Math.round((o + delta) * 100) / 100;
    const h = Math.max(o, c) + 15;
    const l = Math.min(o, c) - 12;
    const day = String(1 + (i % 28)).padStart(2, '0');
    const mon = String(1 + Math.floor(i / 28) % 12).padStart(2, '0');
    bars.push({
      date: '2026' + mon + day,
      open: o,
      high: h,
      low: l,
      close: c,
      volume: 1e8,
      amount: 3e11 + i * 1e9,
      yellow: Math.round((c - 10) * 100) / 100,
      white: Math.round((c - 4) * 100) / 100,
    });
  }
  return bars;
}

export async function run() {
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>',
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
      if (p.indexOf('/api/intraday.json') === 0) return JSON.parse(JSON.stringify(payload));
      if (p.indexOf('/api/p/thermometer/breadth_880') === 0) return { today: { amount: 1972854849536, up: 3200, down: 1800, date: '2026-10-23' }, prev: {} };
      if (p.indexOf('/api/p/amv/live') === 0) return { all: { amv: 1, amv_pct: 1 }, indices: [], sectors: {}, holdings: [] };
      if (p.indexOf('/api/panic') === 0) return { ok: false, error: 'stub' };
      if (p === '/summary') return { ok: false, reason: 'stub' };
      if (p.indexOf('/api/p/amv/research') === 0) return { ok: false, detail: 'stub' };
      if (p.indexOf('/api/p/sector/track') === 0) return { snapshots: [] };
      if (p.indexOf('/api/p/sector/spark') === 0) {
        const out = {};
        const raw = String(p.split('codes=')[1] || '');
        decodeURIComponent(raw).split(',').filter(Boolean).forEach((c, i) => {
          out[c] = { amv: 'M 0.0,' + i + ' L 100.0,' + (i + 1), ma10: 'M 0.0,' + (i + 2) };
        });
        return out;
      }
      if (p.indexOf('/api/p/sector/intraday') === 0) return { codes: {} };
      if (p.indexOf('/api/p/kline/bars/') === 0) {
        return { code: 'x', period: 'd', adjust: 'qfq', bars: mkDailyBars(120) };
      }
      if (p.indexOf('/api/p/kline/intraday_multi/') === 0) {
        return {
          ok: true,
          days: [
            { date: '20261022', prev_close: 3600, points: mkIdxPoints(3600, 241, 0.8), count: 241 },
            { date: '20261023', prev_close: 3610, points: mkIdxPoints(3610, 241), count: 241 },
          ],
        };
      }
      if (p.indexOf('/api/p/kline/intraday/') === 0) {
        return {
          ok: true, code: 'x', date: '20261023', pre_close: 3610,
          session: { start: '09:30', end: '15:00', slots: mkIdxSlots(), slot_count: 241 },
          points: mkIdxPoints(3610, 241), count: 241, source: 'stub:1m',
        };
      }
      return {};
    },
  };

  const mod = await import(new URL('../frontend.js?v=' + Date.now(), import.meta.url).href);
  const card = mod.default.cards[0];
  const root = doc.getElementById('host');
  await card.mount(root, { api, card: { id: 'intraday.main', args: null }, plugin: { id: 'intraday' } });

  const wrap = root.querySelector('.it-card');
  const researchCallsBeforeOpen = calls.filter((x) => x.indexOf('/api/p/amv/research') === 0).length;

  // 切换至「板块轨迹」激活两市成交额与板块轮动
  const sectorTabBtn = wrap.querySelector('[data-wb-tab="sector"]');
  if (sectorTabBtn) sectorTabBtn.click();
  const turnover = wrap.querySelector('.it-turnover-host');

  // 切回「指数与冰点」并切换矩阵至 K线模式，验证懒加载与点击带 9 指数池
  const indexTabBtn = wrap.querySelector('[data-wb-tab="index"]');
  if (indexTabBtn) indexTabBtn.click();
  const klineBtn = wrap.querySelector('[data-ig-mode="kline"]');
  if (klineBtn) klineBtn.click();
  await new Promise((r) => setTimeout(r, 30));

  let openedDetail = null;
  wrap.addEventListener('panel:open-kline', (ev) => { openedDetail = ev.detail; });
  const firstKCell = wrap.querySelector('.ig-kcell');
  if (firstKCell) firstKCell.click();

  const flat = [];
  (function walk(n) { Array.from(n.children).forEach((c) => { flat.push(c); walk(c); }); })(wrap);
  const idxOf = (sel) => { const el = wrap.querySelector(sel); return el ? flat.indexOf(el) : -1; };

  const sparkCalls = calls.filter((x) => x.indexOf('/api/p/sector/spark') === 0);
  const paths = Array.from(wrap.querySelectorAll('.mq-spark path')).map((n) => n.getAttribute('d') || '');

  const out = {
    mount: {
      fetchedIntraday: calls.filter((x) => x.indexOf('/api/intraday.json') === 0).length,
      researchCallsBeforeOpen,
      sparkCalls: sparkCalls.length,
      quoteCards: wrap.querySelectorAll('.mq-kpi').length,
      sparkPaths: paths.length,
      sparkFilled: paths.filter((d) => d).length,
      sparkFirstAmv: paths.length ? paths[0] : '',
      hasAuditDom: !!wrap.querySelector('.it-audit-host') || !!wrap.querySelector('.sess-line'),
      tabs: Array.from(wrap.querySelectorAll('[data-wb-tab]')).map((b) => b.getAttribute('data-wb-tab')),
      turnoverKV: turnover ? turnover.querySelectorAll('.to-kv').length : 0,
      turnoverCurAmt: turnover ? (turnover.querySelector('.to-val') || {}).textContent : '',
      styles: ['intraday-card-css', 'intraday-evo-css', 'intraday-legacy-css', 'intraday-research-css',
        'intraday-turnover-css', 'intraday-quotes-css', 'intraday-indexgrid-css'].filter((id) => !!doc.getElementById(id)),
      heroCssInjected: !!doc.getElementById('intraday-hero-css'),
      workbenchCssInjected: !!doc.querySelector('style[data-it-workbench-css]'),
      heroGlobalCalled: calls.some((x) => x.indexOf('/global-indices') === 0),
      grid: {
        cells: wrap.querySelectorAll('.ig-cell:not(.ig-kcell)').length,
        kCells: wrap.querySelectorAll('.ig-kcell').length,
        kBarsCalls: calls.filter((x) => x.indexOf('/api/p/kline/bars/') === 0).length,
        kBodyFilled: Array.from(wrap.querySelectorAll('.ig-kb-up, .ig-kb-dn')).filter((n) => n.getAttribute('d')).length,
        kYellowFilled: Array.from(wrap.querySelectorAll('.ig-k-yellow')).filter((n) => n.getAttribute('d')).length,
        kWhiteFilled: Array.from(wrap.querySelectorAll('.ig-k-white')).filter((n) => n.getAttribute('d')).length,
        kClickPoolLen: openedDetail && Array.isArray(openedDetail.list) ? openedDetail.list.length : 0,
      },
      order: {
        navBeforePanels: idxOf('.it-wb-nav') < idxOf('.it-wb-stage'),
        panicBeforeHero: idxOf('.it-panic') < idxOf('.it-hero-host') || idxOf('[data-wb-panel="index"]') >= 0,
        heroBeforeGrid: idxOf('.it-hero-host') < idxOf('.ig-host'),
        turnoverBeforeSector: idxOf('.it-turnover-host') < idxOf('.st-body'),
      },
    },
  };

  await card.unmount();
  wrap.remove();
  dom.window.close();
  return out;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  console.log(JSON.stringify(await run()));
}
