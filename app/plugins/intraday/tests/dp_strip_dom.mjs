/**
 * 指数全景 · 宽基 ETF 分时监控 × 龙队穿透速览（三栏一体卡）jsdom 真 DOM 与纯函数测试运行器。
 */
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = path.resolve(HERE, '../../../..');
const REPO = path.resolve(PANEL, '../..');
const JSDOM_API = path.join(REPO, 'node_modules', 'jsdom', 'lib', 'api.js');

const jsdomMod = await import(pathToFileURL(JSDOM_API).href);
const JSDOM = jsdomMod.JSDOM || jsdomMod.default.JSDOM;

function mkIntraDoc(dateIso = '2026-12-25') {
  const specs = [
    ['000300.SH', '沪深300', [['510300', '沪深300ETF华泰柏', 72.8], ['159919', '沪深300ETF嘉实', 24.5], ['510310', '沪深300ETF易方达', 24.0], ['510330', '沪深300ETF华夏', 20.5]]],
    ['000016.SH', '上证50', [['510050', '上证50ETF华夏', 36.2], ['510100', '上证50ETF易方达', 1.7]]],
    ['000905.SH', '中证500', [['510500', '中证500ETF南方', 51.4], ['159922', '中证500ETF嘉实', 7.6], ['512500', '中证500ETF华夏', 4.6]]],
    ['000852.SH', '中证1000', [['512100', '中证1000ETF南方', 66.2], ['159845', '中证1000ETF华夏', 21.3], ['560010', '中证1000ETF广发', 18.3], ['159629', '中证1000ETF富国', 5.3]]],
    ['000688.SH', '科创50', [['588000', '科创50ETF华夏', 112.0], ['588080', '科创50ETF易方达', 57.6], ['588050', '科创50ETF工银', 5.3]]],
    ['399006.SZ', '创业板', [['159915', '创业板ETF易方达', 135.5], ['159952', '创业板ETF广发', 20.4], ['159977', '创业板ETF天弘', 5.1]]],
  ];
  const times = ['09:31', '09:32', '09:33', '09:34', '09:35', '09:36'];
  const indices = {
    all_a: {
      id: 'all_a', name: '全A龙队宽基', short_name: '全A', index_code: '880008.SH', etf_count: 19, etfs: [],
      bars: times.map((_, k) => ({ a: k === 3 ? 6.8 : 1.5, b: 1.2, i: -0.45, e: -0.32, p: 13.0 })),
      summary: { amt_yi: 698.24, base_cum_yi: 520.0, cum_ratio: 1.34, idx_pct: -0.45, basket_pct: -0.32, prem_bp: 13.0, peak_min_t: '09:34', peak_min_ratio: 5.6 },
    },
  };
  specs.forEach(([id, short_name, etfs]) => {
    indices[id] = {
      id, name: short_name, short_name, index_code: id, etf_count: etfs.length,
      bars: times.map((_, k) => ({ a: k === 3 ? 2.4 : 0.4, b: 0.35, i: -1.8, e: -1.5, p: 30.0 })),
      summary: { amt_yi: 95.4, base_cum_yi: 62.0, cum_ratio: 1.54, idx_pct: -1.8, basket_pct: -1.5, prem_bp: 30.0, peak_min_t: '09:34', peak_min_ratio: 6.8 },
      etfs: etfs.map(([code, name, avg20_yi]) => {
        const isStar = code === '588080';
        return {
          code, ts_code: code.startsWith('159') ? `${code}.SZ` : `${code}.SH`, name, index_id: id, index_name: short_name,
          price: isStar ? 1.264 : 3.85, prev_close: isStar ? 1.291 : 3.88,
          amt_yi: isStar ? 39.97 : 12.4, avg20_yi, ratio: isStar ? 2.8 : 1.1,
          pct: isStar ? -2.09 : -0.77, prem_bp: isStar ? 28.5 : 4.0,
          last_min_amt_yi: isStar ? 0.1528 : 0.08, last_min_ratio: isStar ? 4.8 : 1.2,
          peak_ratio: isStar ? 48.7 : 1.9, peak_t: isStar ? '09:34' : '09:32',
          surge_count: isStar ? 2 : 0, surge_amt_yi: isStar ? 18.6 : 0,
          surge_segments: isStar ? [{ s: 2, e: 4, t0: '09:33', t1: '09:35', amt_yi: 18.6, peak_r: 48.7, protect: true }] : [],
          m_pct: times.map((_, k) => (isStar ? -1.5 - k * 0.1 : -0.5)),
          m_amt: times.map((_, k) => (isStar && k >= 2 && k <= 4 ? 0.95 : 0.1528)),
          m_base: times.map(() => 0.12),
        };
      }),
    };
  });
  return {
    ok: true, available: true, schema: 1, times,
    order: ['all_a', ...specs.map((s) => s[0])],
    indices,
    pulse_nodes: [{ slot: 3, t: '09:34', etf_code: '588080', index_id: '000688.SH', ratio: 48.7, amt_yi: 18.6, protect: true }],
    pen_rank: {
      available: true, as_of: '2026-12-24',
      items: [
        { id: 'all_a', short_name: '全A宽基', index_code: '880008.SH', pen_pct: 4.275, pctile_3y: 70.2 },
        { id: '000300.SH', short_name: '沪深300', index_code: '000300.SH', pen_pct: 3.082, pctile_3y: 61.0 },
        { id: '000016.SH', short_name: '上证50', index_code: '000016.SH', pen_pct: 0.976, pctile_3y: 42.1 },
        { id: '000905.SH', short_name: '中证500', index_code: '000905.SH', pen_pct: 1.945, pctile_3y: 63.4 },
        { id: '000852.SH', short_name: '中证1000', index_code: '000852.SH', pen_pct: 1.853, pctile_3y: 72.8 },
        { id: '000688.SH', short_name: '科创50', index_code: '000688.SH', pen_pct: 11.907, pctile_3y: 63.4 },
        { id: '399006.SZ', short_name: '创业板', index_code: '399006.SZ', pen_pct: 4.982, pctile_3y: 100.0 },
      ],
    },
    meta: {
      date: dateIso, anchor_date: '2026-12-25', prev_date: '2026-12-24', asof: '15:00',
      is_live: false, is_postclose: true, sim_replay: false,
      total_amt_yi: 698.24, base_cum_yi: 520.0, prev_same_time_yi: 636.8, prev_diff_pct: 9.65,
      surge_total_amt_yi: 61.44, surge_etf_count: 12, surge_segment_count: 29,
    },
  };
}

const dom = new JSDOM('<!doctype html><html><head></head><body><div class="it-card"><div id="host"></div></div></body></html>', {
  pretendToBeVisual: true, url: 'http://127.0.0.1:8810/',
});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
if (dom.window.AbortController) globalThis.AbortController = dom.window.AbortController;

const dpStrip = await import(pathToFileURL(path.join(PANEL, 'app/plugins/intraday/frontend/dp_strip.js')).href);
const calls = [];
const drills = [];
const api = {
  async get(url) {
    calls.push(url);
    return mkIntraDoc(url.includes('date=20261224') ? '2026-12-24' : '2026-12-25');
  },
};

const host = document.getElementById('host');
const st = dpStrip.createState(host, { api, onOpenDrill: (id, doc) => drills.push({ id, ok: !!doc?.available }) });
dpStrip.bind(st);
await dpStrip.load(st, false);

const stripsCount = host.querySelectorAll('.dps-strip-btn').length;
const idxGroupCount = host.querySelectorAll('.dps-idx-grp').length;
const penRowIds = Array.from(host.querySelectorAll('[data-dps-pen-row]')).map((el) => el.getAttribute('data-dps-pen-row'));
const autoFocusName = host.querySelector('.dps-focus-name')?.textContent || '';
const surgeBandCount = host.querySelectorAll('.dps-band').length;
const kpiValues = Array.from(host.querySelectorAll('.dps-kpi-v')).map((el) => el.textContent);

// Click another ETF strip -> switches Center Stage to 510300
host.querySelector('[data-dps-etf="510300"]').click();
const afterEtfClickName = host.querySelector('.dps-focus-name')?.textContent || '';

// Click index label -> switches Center Stage to basket mode; click again -> toggles back to lead ETF
host.querySelector('[data-dps-idx-pick="000300.SH"]').click();
const basketFocusName = host.querySelector('.dps-focus-name')?.textContent || '';
host.querySelector('[data-dps-idx-pick="000300.SH"]').click();
const toggleBackEtfName = host.querySelector('.dps-focus-name')?.textContent || '';

// Click pulse node on top rail -> focuses 588080 and locks crosshair at slot 3 (09:34)
const stageSvg = host.querySelector('.dps-stage-svg');
if (stageSvg) stageSvg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 500, height: 184 });
host.querySelector('[data-dps-pulse-slot="3"]').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true, cancelable: true }));
const pulseFocusName = host.querySelector('.dps-focus-name')?.textContent || '';
const crossVisibleAfterPulse = !host.querySelector('.dps-cross-v')?.hasAttribute('hidden');
const stripCursVisible = Array.from(host.querySelectorAll('.dps-strip-cur')).filter((el) => !el.hasAttribute('hidden')).length;
const tipTimeAfterPulse = host.querySelector('.dps-tip-t')?.textContent || '';

// Mouseleave clears hover crosshair
host.dispatchEvent(new dom.window.MouseEvent('mouseleave', { bubbles: false }));
const crossHiddenAfterLeave = host.querySelector('.dps-cross-v')?.hasAttribute('hidden') === true;

// Switch T-1 date button (12/24)
host.querySelector('[data-dps-date="20261224"]').click();
await new Promise((r) => setTimeout(r, 20));
const dateSwitchedCalled = calls.some((u) => u.includes('date=20261224'));

// Click drill button on right penetration table
host.querySelector('[data-dps-drill="000688.SH"]').click();

dpStrip.unbind(st);
console.log(JSON.stringify({
  stripsCount,
  idxGroupCount,
  penRowIds,
  autoFocusName,
  surgeBandCount,
  kpiValues,
  afterEtfClickName,
  basketFocusName,
  toggleBackEtfName,
  pulseFocusName,
  crossVisibleAfterPulse,
  crossHiddenAfterLeave,
  stripCursVisible,
  tipHas0934: tipTimeAfterPulse.includes('09:34'),
  dateSwitchedCalled,
  drills,
}));
