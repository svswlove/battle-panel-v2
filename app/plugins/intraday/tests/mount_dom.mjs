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

async function boot(cardArgs, cardId) {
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
      if (p.indexOf('/api/p/thermometer/breadth_880') === 0) return { today: { amount: 1972854849536, up: 3200, down: 1800, flat: 200, limit_up: 75, limit_down: 8, total: 5200, date: '2026-10-23' }, prev: { up: 2800, down: 2200, flat: 200, limit_up: 55, limit_down: 14, amount: 1800000000000 } };
      if (p.indexOf('/api/p/intraday/breadth-dist') === 0) {
        return {
          ok: true, available: true, sim_replay: false, trade_date: '20261023', asof: '2026-10-23 14:40:00',
          total: 5200, up: 3200, flat: 200, down: 1800, median_pct: 0.62,
          tiers: [
            { key: '0_3', label: '0–3%', up: 2420, down: 1580 },
            { key: '3_5', label: '3–5%', up: 460, down: 140 },
            { key: '5_7', label: '5–7%', up: 180, down: 52 },
            { key: '7p', label: '≥7%', up: 140, down: 28 },
          ],
          limit_up: 75, limit_down: 8, zt_ever: 96, broken: 21, broken_rate: 21.9, seal_rate: 78.1, st_limit_up: 4, st_limit_down: 2,
        };
      }
      if (p.indexOf('/api/p/amv/live') === 0) return { all: { amv: 1, amv_pct: 1 }, indices: [], sectors: {}, holdings: [] };
      if (p.indexOf('/api/panic') === 0) return { ok: false, error: 'stub' };
      if (p === '/summary') return { ok: false, reason: 'stub' };
      if (p.indexOf('/api/p/amv/research') === 0) return { ok: false, detail: 'stub' };
      if (p.indexOf('/api/p/sector/track') === 0) {
        return {
          date: '20261023',
          weights: { '881101.TI': 2.5 },
          snapshots: [
            { ts: '2026-10-23 09:30:00', all: 0.5, boards: { '881101.TI': { name: '半导体', amv_pct: 1.2, chg_e: 1.0, chg_w: 1.1 } } },
            { ts: '2026-10-23 10:30:00', all: 0.9, boards: { '881101.TI': { name: '半导体', amv_pct: 2.1, chg_e: 1.8, chg_w: 1.9 } } },
          ],
        };
      }
      if (p.indexOf('/api/p/sector/spark') === 0) {
        const out = {};
        const raw = String(p.split('codes=')[1] || '');
        decodeURIComponent(raw).split(',').filter(Boolean).forEach((c, i) => {
          out[c] = { amv: 'M 0.0,' + i + ' L 100.0,' + (i + 1), ma10: 'M 0.0,' + (i + 2) };
        });
        return out;
      }
      if (p.indexOf('/api/p/intraday/penetration-intraday') === 0) {
        return {
          ok: true, available: true, schema: 1,
          times: ['09:31', '09:32', '09:33'],
          order: ['all_a', '000300.SH', '000016.SH', '000905.SH', '000852.SH', '000688.SH', '399006.SZ'],
          meta: { date: '2026-10-23', anchor_date: '2026-10-23', prev_date: '2026-10-22', asof: '10:30', is_live: true, total_amt_yi: 280.5, prev_diff_pct: 8.6, surge_total_amt_yi: 32.4, surge_etf_count: 3, surge_segment_count: 5 },
          pen_rank: { available: true, as_of: '2026-10-22', items: [{ id: 'all_a', short_name: '全A宽基', index_code: '880008.SH', pen_pct: 3.25, pctile_3y: 80.5 }, { id: '000300.SH', short_name: '沪深300', index_code: '000300.SH', pen_pct: 2.96, pctile_3y: 61.0 }] },
          pulse_nodes: [{ slot: 1, t: '09:32', etf_code: '510300', index_id: '000300.SH', ratio: 3.4, amt_yi: 1.2, protect: true }],
          indices: {
            all_a: { id: 'all_a', name: '全A龙队宽基', short_name: '全A', index_code: '880008.SH', etf_count: 1, etfs: [], bars: [{ a: 1.0, b: 0.5, i: 0.2, e: 0.25, p: 5 }], summary: { amt_yi: 280.5, cum_ratio: 1.5, idx_pct: 0.2, basket_pct: 0.25, prem_bp: 5 } },
            '000300.SH': { id: '000300.SH', name: '沪深300', short_name: '沪深300', index_code: '000300.SH', etf_count: 1, etfs: [{ code: '510300', ts_code: '510300.SH', name: '沪深300ETF华泰柏', price: 4.012, prev_close: 4.0, amt_yi: 85.2, avg20_yi: 72.8, ratio: 1.8, pct: 0.3, prem_bp: 8.5, last_min_amt_yi: 0.42, last_min_ratio: 2.8, peak_ratio: 3.4, peak_t: '09:32', surge_count: 1, surge_amt_yi: 1.2, surge_segments: [{ s: 1, e: 1, t0: '09:32', t1: '09:32', amt_yi: 1.2, peak_r: 3.4, protect: true }], m_pct: [0.1, 0.25, 0.3], m_amt: [0.2, 1.2, 0.42], m_base: [0.2, 0.35, 0.15] }], bars: [{ a: 0.2, b: 0.2, i: 0.05, e: 0.1, p: 5 }, { a: 1.2, b: 0.35, i: 0.15, e: 0.25, p: 10 }, { a: 0.42, b: 0.15, i: 0.22, e: 0.3, p: 8 }], summary: { amt_yi: 85.2, cum_ratio: 1.8, idx_pct: 0.22, basket_pct: 0.3, prem_bp: 8.5, peak_min_ratio: 3.4, peak_min_t: '09:32' } },
          },
          quadrants: [], timeline: [],
        };
      }
      if (p.indexOf('/api/p/intraday/penetration') === 0) {
        const order = ['all_a', '000300.SH', '000016.SH', '000905.SH', '000852.SH', '000688.SH', '399006.SZ'];
        const names = {
          all_a: ['全A龙队宽基', '全A', 'B'],
          '000300.SH': ['沪深300', '沪深300', 'A'],
          '000016.SH': ['上证50', '上证50', 'A'],
          '000905.SH': ['中证500', '中证500', 'A'],
          '000852.SH': ['中证1000', '中证1000', 'B'],
          '000688.SH': ['科创50', '科创50', 'A'],
          '399006.SZ': ['创业板指', '创业板', 'C'],
        };
        const indices = {};
        order.forEach((id) => {
          const [name, short_name, grade] = names[id];
          indices[id] = {
            id, name, short_name, index_code: id, precision_grade: grade,
            etf_count: 4, sh_count: 3, sz_count: 1, sh_share_pct: 80,
            latest: {
              date: '2026-12-14', pen_pct: 2.35, chg_1d_pp: 0.05, chg_5d_pp: 0.12, chg_20d_pp: -0.08,
              aum_yi: 5000, sh_aum_yi: 4000, sz_aum_yi: 1000, denom_yi: 210000, index_close: 3900,
              max_3y: { val: 5.33, date: '2025-04-21' }, min_3y: { val: 0.91, date: '2026-07-06' }, pctile_3y: 45.2,
            },
            series: [
              { d: '2026-09-30', p: 2.1, p_sh: 1.9, p_alt: 2.2, aum: 4800, idx: 3800, src: 'qreport', anchor: grade === 'C' },
              { d: '2026-12-10', p: 2.3, p_sh: 2.0, p_alt: 2.4, aum: 4950, idx: 3880, src: 'official', anchor: false },
              { d: '2026-12-14', p: 2.35, p_sh: 2.05, p_alt: 2.45, aum: 5000, idx: 3900, src: 'official', anchor: false },
            ],
            top_etfs: [{ code: '510300.SH', name: '沪深300ETF', ex: 'SH', aum_yi: 3200, shares_yi: 800, chg_1d_yi: 12.5, close: 4.0, huijin_note: '核心重仓' }],
          };
        });
        return {
          ok: true, available: true, schema: 'v1',
          meta: { as_of: '2026-12-14', share_release_note: '盘后22:00放数', holdings_report_anchor: '2026Q3', next_audit_window: '2027-01' },
          order, indices,
          sentinel: { as_of: '2026-12-14', watch_indices: [{ name: '中证A500', pen_pct: 1.2, aum_yi: 800 }], anomalies: [], excluded_indices: [{ name: '中证2000', reason: '无官方持仓' }], governance_notes: ['季报审计'] },
          live: { available: false, note: '收盘定格' },
        };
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
  await card.mount(root, { api, card: { id: cardId, args: cardArgs }, plugin: { id: 'intraday' } });

  const wrap = root.querySelector('.it-card');
  return { dom, doc, calls, api, card, root, wrap };
}

export async function run() {
  const { dom, doc, calls, api, card, root, wrap } = await boot(null, 'intraday.main');
  const researchCallsBeforeOpen = calls.filter((x) => x === '/api/p/amv/research' || x.indexOf('/api/p/amv/research?') === 0).length;
  const penetrationCallsBeforeOpen = calls.filter((x) => x === '/api/p/intraday/penetration' || x.indexOf('/api/p/intraday/penetration?') === 0).length;
  const trackCallsBeforeSector = calls.filter((x) => x.indexOf('/api/p/sector/track') === 0).length;
  const turnoverOnIndex = wrap.querySelector('.it-turnover-host');
  const turnoverKVOnIndex = turnoverOnIndex ? turnoverOnIndex.querySelectorAll('.to-kv').length : 0;

  // 切换至「板块日内」激活板块四象 + 贡献演化（boardOnly）+ 研究区
  const sectorTabBtn = wrap.querySelector('[data-wb-tab="sector"]');
  if (sectorTabBtn) sectorTabBtn.click();
  await new Promise((r) => setTimeout(r, 30));
  const evoBoardOnly = !!wrap.querySelector('.evo-split.evo-board-only');
  const evoSvgCount = wrap.querySelectorAll('.evo-body svg.st-chart[data-evo]').length;
  const researchCallsAfterSector = calls.filter((x) => x.indexOf('/api/p/amv/research') === 0).length;
  const turnover = wrap.querySelector('.it-turnover-host');

  // 切换至「龙队穿透」验证懒加载与 7 指数胶囊渲染
  const penTabBtn = wrap.querySelector('[data-wb-tab="penetration"]');
  if (penTabBtn) penTabBtn.click();
  await new Promise((r) => setTimeout(r, 30));
  const penetrationCallsAfterOpen = calls.filter((x) => x === '/api/p/intraday/penetration' || x.indexOf('/api/p/intraday/penetration?') === 0).length;
  const penetrationIdxPills = wrap.querySelectorAll('.dp-idx-pill').length;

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
      researchCallsAfterSector,
      trackCallsBeforeSector,
      turnoverKVOnIndex,
      evoBoardOnly,
      evoSvgCount,
      penetrationCallsBeforeOpen,
      penetrationCallsAfterOpen,
      penetrationIdxPills,
      penetrationStyleInjected: !!doc.getElementById('shared-dragon-penetration-css'),
      sparkCalls: sparkCalls.length,
      quoteCards: wrap.querySelectorAll('.mq-kpi').length,
      sparkPaths: paths.length,
      sparkFilled: paths.filter((d) => d).length,
      sparkFirstAmv: paths.length ? paths[0] : '',
      hasAuditDom: !!wrap.querySelector('.it-audit-host') || !!wrap.querySelector('.sess-line'),
      tabs: Array.from(wrap.querySelectorAll('[data-wb-tab]')).map((b) => b.getAttribute('data-wb-tab')),
      turnoverKV: turnover ? turnover.querySelectorAll('.to-kv').length : 0,
      turnoverCurAmt: turnover ? (turnover.querySelector('.to-val') || {}).textContent : '',
      turnoverButterflyRows: turnover ? turnover.querySelectorAll('.to-bf-row').length : 0,
      turnoverPills: turnover ? turnover.querySelectorAll('.to-pill').length : 0,
      turnoverGateTick: !!(turnover && turnover.querySelector('.to-gate-tick')),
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
        heroBeforeDpStrip: idxOf('.it-hero-host') < idxOf('.it-dps-host'),
        dpStripBeforeGrid: idxOf('.it-dps-host') < idxOf('.ig-host'),
        heroBeforeGrid: idxOf('.it-hero-host') < idxOf('.ig-host'),
        sectorBeforeEvo: idxOf('.st-body') < idxOf('.evo-body'),
        turnoverBeforeHero: idxOf('.it-turnover-host') < idxOf('.it-hero-host'),
      },
    },
  };

  await card.unmount();
  wrap.remove();
  dom.window.close();
  return out;
}

export async function runDeepLink() {
  const h = await boot({ tab: 'penetration', jumpIdx: '000300.SH', jumpSlot: 30 }, 'intraday::intraday.main');
  const { dom, wrap, calls, card } = h;
  const S = card._it;
  const penReq = (arr) => arr.filter((x) => x.indexOf('/api/p/intraday/penetration-intraday') === 0).length;
  const activeTab = (w) => { const b = w.querySelector('[data-wb-tab][aria-selected="true"]'); return b ? b.getAttribute('data-wb-tab') : ''; };
  await new Promise((r) => setTimeout(r, 40));
  const penPanel = wrap.querySelector('[data-wb-panel="penetration"]');
  const deepMount = {
    activeTab: activeTab(wrap),
    panelShown: !!penPanel && !penPanel.hidden,
    penRequests: penReq(calls),
    penJumpDone: !!(S && S.penJumpDone),
    idxPills: wrap.querySelectorAll('.dp-idx-pill').length,
  };

  let refocus = 0;
  if (S?.penetration) {
    const orig = S.penetration.focusIntraday.bind(S.penetration);
    S.penetration.focusIntraday = (...a) => { refocus += 1; return orig(...a); };
  }
  const idxBtn = wrap.querySelector('[data-wb-tab="index"]'); if (idxBtn) idxBtn.click();
  await new Promise((r) => setTimeout(r, 30));
  const penBtn = wrap.querySelector('[data-wb-tab="penetration"]'); if (penBtn) penBtn.click();
  await new Promise((r) => setTimeout(r, 30));
  const afterSwitch = { refocus, penRequests: penReq(calls), activeTab: activeTab(wrap) };
  if (penBtn) penBtn.click();
  await new Promise((r) => setTimeout(r, 30));
  const afterSameTab = { refocus, penRequests: penReq(calls) };
  await card.unmount(); wrap.remove(); dom.window.close();

  const p = await boot(null, 'intraday::intraday.main');
  const S2 = p.card._it;
  const histReq = (arr) => arr.filter((x) => x === '/api/p/intraday/penetration' || x.indexOf('/api/p/intraday/penetration?') === 0).length;
  const normal = {
    activeTab: activeTab(p.wrap),
    penRequests: histReq(p.calls),
    penJumpDone: !!(S2 && S2.penJumpDone),
  };
  await p.card.unmount(); p.wrap.remove(); p.dom.window.close();
  return { deepMount, afterSwitch, afterSameTab, normal };
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  const which = process.argv[2] || 'run';
  console.log(JSON.stringify(which === 'deepLink' ? await runDeepLink() : await run()));
}
