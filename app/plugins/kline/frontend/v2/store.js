/**
 * K线 v2 单一状态源、持久化兼容层与纯代码分类器（纯 ESM，Node 可直接单测）。
 * 兼容旧版 kline_lc_settings_v1 / kline_visible_bars_v1 / ko_marks / klm_labels_v1 及服务端接口。
 */

export const LS_KEYS = Object.freeze({
  settings: 'kline_lc_settings_v1', visibleBars: 'kline_visible_bars_v1', marks: 'ko_marks', labels: 'klm_labels_v1',
  listOpen: 'v2.kline.listOpen', rightOpen: 'v2.kline.rightOpen', rightTab: 'v2.kline.rightTab', drawRail: 'v2.kline.drawRail',
  volDiff: 'v2.kline.volDiff', volDiffBase: 'v2.kline.volDiffBase',
});

export const PERIODS = Object.freeze(['t', 't5', 'd', 'w', 'm60', 'm30', 'm15', 'm5', 'm1']);
export const MINUTE_PERIODS = Object.freeze(['m60', 'm30', 'm15', 'm5', 'm1']);
export const CANDLE_PERIODS = Object.freeze(['d', 'w', 'm60', 'm30', 'm15', 'm5', 'm1']);
export const DRAWER_TABS = Object.freeze(['overview', 'f10', 'quote', 'score', 'order']);
export const DEFAULT_RIGHT_TAB = 'score';
export const VIEW_MODES = Object.freeze(['single', 'split', 'compare']);
export const MAIN_KEYS = Object.freeze(['defaultTrend', 'ma', 'ma2', 'boll', 'supertrend', 'chanlun']);
export const SUB_KEYS = Object.freeze(['amount', 'amv', 'kdj', 'brick', 'macd', 'rsi', 'tianyan']);
export const INTRA_SUB_KEYS = Object.freeze(['vol', 'macd', 'kdj']);
const PANE_RATIO_KEYS = ['d', 'w', 't', 'm'], PERIOD_ALIAS = { intraday: 't', daily: 'd', weekly: 'w' };
const normCode = (c) => String(c == null ? '' : c).trim().toUpperCase();
const clone = (x) => JSON.parse(JSON.stringify(x));

const GLOBAL_EX_CODES = new Set(['A_IXIC', 'A_SPX', 'A_DJI', 'A_NDX', 'NK0Y', 'C_NQJP', 'D_NQKR', 'A_SOX', 'A_HXC', 'CNY0', 'HSI', 'HZ5017', 'B_DAX']);
const GLOBAL_CODE_RE = /^(\^[A-Z0-9]+|[A-Z0-9]+=F|[A-Z0-9][A-Z0-9._-]{0,9}\.US|US:[A-Z0-9][A-Z0-9._-]{0,9}|\d{4,5}\.HK)$/;
export function isGlobalIndex(code) {
  const c = normCode(code);
  return !!c && (GLOBAL_CODE_RE.test(c) || GLOBAL_EX_CODES.has(c));
}
export const isGlobalSymbol = isGlobalIndex;
export function isTiIndex(code) { return /\.TI$/i.test(normCode(code)); }
export function isMarketIndex(code) {
  const c = normCode(code); if (!c || isTiIndex(c)) return false;
  if (c === 'ALL' || /\.CSI$/.test(c) || isGlobalIndex(c)) return true;
  const m = /^(\d{6})\.(SH|SZ|BJ)$/.exec(c);
  return !!m && (m[2] === 'SH' ? /^(000|880|999)/.test(m[1]) : (m[2] === 'SZ' ? /^399/.test(m[1]) : /^899/.test(m[1])));
}
export function isEtfCode(code) { const m = /^(\d{6})\.(SH|SZ)$/.exec(normCode(code)); return !!m && (m[2] === 'SH' ? /^5/.test(m[1]) : /^(15|16|18)/.test(m[1])); }
export function isStockCode(code) {
  const m = /^(\d{6})\.(SH|SZ|BJ)$/.exec(normCode(code)); if (!m) return false;
  return m[2] === 'SH' ? /^(60\d{4}|68[89]\d{3})$/.test(m[1]) : (m[2] === 'SZ' ? /^(00\d{4}|30\d{4})$/.test(m[1]) : /^(4\d{5}|8\d{5}|92\d{4})$/.test(m[1]) && !/^899/.test(m[1]));
}
export function amtLimitPct(code) { const d = normCode(code).replace(/\D/g, ''); return /^(30|68)/.test(d) ? 0.2 : (/^[489]/.test(d) ? 0.3 : 0.1); }
export function normalizePeriod(raw, fallback) {
  const fb = fallback === undefined ? 'd' : fallback, k0 = String(raw == null ? '' : raw).trim().toLowerCase();
  if (!k0) return fb;
  const k = Object.prototype.hasOwnProperty.call(PERIOD_ALIAS, k0) ? PERIOD_ALIAS[k0] : k0;
  return PERIODS.indexOf(k) >= 0 ? k : fb;
}
export const isIntradayPeriod = (p) => p === 't' || p === 't5';
export const isCandlePeriod = (p) => CANDLE_PERIODS.indexOf(p) >= 0;

export function createDefaultMain() {
  return {
    defaultTrend: { enabled: true, lines: [{ label: '黄线', period: 20, color: 'var(--warn)', visible: true }, { label: '白线', period: 60, color: 'var(--fg)', visible: true }] },
    ma: { enabled: false, lines: [{ label: 'MA5', period: 5, color: 'var(--accent)', width: 1, visible: true }, { label: 'MA10', period: 10, color: 'var(--signal-main)', width: 1, visible: true }, { label: 'MA20', period: 20, color: 'var(--mf-orange)', width: 1, visible: true }] },
    ma2: { enabled: false, lines: [{ label: 'MA30', period: 30, color: 'var(--purple-300)', width: 1, visible: true }, { label: 'MA60', period: 60, color: 'var(--down)', width: 1, visible: true }, { label: 'MA120', period: 120, color: 'var(--dim)', width: 1, visible: true }] },
    boll: { enabled: false, period: 20, multiplier: 2, colors: { upper: 'var(--cyan-300)', middle: 'var(--dim)', lower: 'var(--cyan-300)' }, widths: { upper: 1, middle: 1, lower: 1 } },
    supertrend: { enabled: false, period: 10, mult: 3, src: 0, atrAlgo: 1, alpha: 1 },
    chanlun: {
      enabled: false, boxPen: true, boxSeg: true, showPens: true, showSegs: true, penValue: false, penValueN: 3,
      showMerge: false, mergeWidth: 14, showFractal: false, showSegBSP: false, showPenBSP: false,
      bspRange: 'last', bspAnchor: 'extreme', showTrend: false, penAlgo: 0, segAlgo: 2, boxAlgo: 0,
    },
    mainOrder: MAIN_KEYS.slice(),
  };
}
export function createDefaultSub() {
  return {
    amount: true, amv: false, kdj: true, brick: false, macd: true, tianyan: false, mf: false, mfLookback: 20,
    rsi: { enabled: false, lines: [{ label: 'RSI6', period: 6, color: 'var(--signal-main)', visible: true }, { label: 'RSI12', period: 12, color: 'var(--accent)', visible: true }, { label: 'RSI24', period: 24, color: 'var(--warn)', visible: true }] },
    kdjP: { rsv: 9, short: 3, long: 21 }, macdP: { fast: 12, slow: 26, signal: 9 },
    tianyanP: { mode: 'auto', window: 60, period: 26 },
    amvC: { amv: 'var(--up)', ma: 'var(--warn)', white: '' }, paneOrder: ['amount', 'macd', 'kdj', 'tianyan', 'amv', 'brick', 'rsi'],
  };
}
export function createDefaultSettings() {
  const saved = [{ main: createDefaultMain(), sub: createDefaultSub() }, { main: createDefaultMain(), sub: createDefaultSub() }];
  return {
    ts: 0, tpl: { active: 0, saved }, main: saved[0].main, sub: saved[0].sub,
    tools: { chips: false, intradayChips: false, chipDecay: 1, chipBasis: 'free', chipDist: 'hybrid', adjust: true, paneRatios: { d: [], w: [], t: [], m: [] }, bs: true, cost: false, tpsl: false, tpslOp: 0.35, dn: false, dna: false, infoDensity: 'standard', canvasBg: 'horz', chartStyle: 'glass', intradaySub: ['vol'], intradaySubOrder: ['vol', 'macd', 'kdj'], splitDateLock: false },
    bg: { on: false, anchors: true, tug: true, levels: { l2: true, l3: false, stock: false } },
  };
}

function deepAssign(dst, src) {
  if (!dst || !src || typeof dst !== 'object' || typeof src !== 'object') return;
  Object.keys(src).forEach((k) => { const v = src[k]; if (v && typeof v === 'object' && !Array.isArray(v) && dst[k] && typeof dst[k] === 'object' && !Array.isArray(dst[k])) deepAssign(dst[k], v); else dst[k] = clone(v); });
}
function reconcileOrder(arr, allowed) {
  if (!Array.isArray(arr)) return allowed.slice();
  const kept = arr.filter((k) => allowed.indexOf(k) >= 0); allowed.forEach((k) => { if (kept.indexOf(k) < 0) kept.push(k); }); return kept;
}
function migratePaneRatios(raw) {
  const next = { d: [], w: [], t: [], m: [] };
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    PANE_RATIO_KEYS.forEach((k) => { if (Array.isArray(raw[k])) next[k] = raw[k].slice(); });
    if (!next.m.length) { for (let i = 0; i < MINUTE_PERIODS.length; i += 1) { if (Array.isArray(raw[MINUTE_PERIODS[i]]) && raw[MINUTE_PERIODS[i]].length) { next.m = raw[MINUTE_PERIODS[i]].slice(); break; } } }
  } else if (Array.isArray(raw)) { const nums = raw.filter((x) => typeof x === 'number' && Number.isFinite(x)); next.d = nums.slice(); next.w = nums.slice(); }
  return next;
}

export function mergeSettingsInto(target, raw) {
  if (!raw || typeof raw !== 'object') return target;
  if (raw.main) deepAssign(target.tpl.saved[0].main, raw.main);
  if (raw.sub) deepAssign(target.tpl.saved[0].sub, raw.sub);
  if (raw.tpl && Array.isArray(raw.tpl.saved)) {
    raw.tpl.saved.forEach((s, i) => {
      if (!s || !target.tpl.saved[i]) return;
      if (s.main) deepAssign(target.tpl.saved[i].main, s.main);
      if (s.sub) deepAssign(target.tpl.saved[i].sub, s.sub);
    });
    if (typeof raw.tpl.active === 'number' && target.tpl.saved[raw.tpl.active]) target.tpl.active = raw.tpl.active;
  }
  if (raw.tools && typeof raw.tools === 'object') deepAssign(target.tools, raw.tools);
  if (raw.bg && typeof raw.bg === 'object') deepAssign(target.bg, raw.bg);
  target.tools.paneRatios = migratePaneRatios(target.tools.paneRatios);
  target.tools.intradaySubOrder = reconcileOrder(target.tools.intradaySubOrder, INTRA_SUB_KEYS);
  target.tools.intradaySub = Array.isArray(target.tools.intradaySub) ? target.tools.intradaySub.filter((k) => INTRA_SUB_KEYS.indexOf(k) >= 0) : ['vol'];
  if (['minimal', 'standard', 'rich'].indexOf(target.tools.infoDensity) < 0) target.tools.infoDensity = 'standard';
  if (['horz', 'dots', 'none', 'grid'].indexOf(target.tools.canvasBg) < 0) target.tools.canvasBg = 'horz'; if (['glass', 'vol', 'classic'].indexOf(target.tools.chartStyle) < 0) target.tools.chartStyle = 'glass';
  if (target.tools.chipBasis !== 'total') target.tools.chipBasis = 'free'; if (['hybrid', 'triangle', 'uniform'].indexOf(target.tools.chipDist) < 0) target.tools.chipDist = 'hybrid'; const cd = Number(target.tools.chipDecay); target.tools.chipDecay = (Number.isFinite(cd) && cd >= 0.5 && cd <= 2) ? cd : 1;
  const bgLv = (raw.bg && typeof raw.bg.mode === 'string') ? raw.bg.mode : (raw.bg && typeof raw.bg.level === 'string' ? raw.bg.level : null);
  if (bgLv) {
    if (bgLv === 'off') target.bg.on = false;
    else if (bgLv === 'l2' || bgLv === 'l3' || bgLv === 'stock') {
      if (raw.bg && typeof raw.bg.mode === 'string') target.bg.on = true;
      target.bg.levels = { l2: bgLv === 'l2', l3: bgLv === 'l3', stock: bgLv === 'stock' };
    }
    delete target.bg.mode; delete target.bg.level;
  }
  const tplDef = createDefaultMain();
  target.tpl.saved.forEach((slot) => {
    slot.main.mainOrder = reconcileOrder(slot.main.mainOrder, MAIN_KEYS);
    MAIN_KEYS.forEach((k) => {
      if (!slot.main[k] || typeof slot.main[k] !== 'object') slot.main[k] = clone(tplDef[k]);
      else Object.keys(tplDef[k]).forEach((f) => { if (slot.main[k][f] === undefined) slot.main[k][f] = clone(tplDef[k][f]); });
    });
    slot.sub.paneOrder = reconcileOrder(slot.sub.paneOrder, SUB_KEYS); slot.sub.mf = false;
    const tp = (slot.sub.tianyanP && typeof slot.sub.tianyanP === 'object') ? slot.sub.tianyanP : {};
    const tm = String(tp.mode || '').toLowerCase();
    slot.sub.tianyanP = { mode: (tm === 'l2' || tm === 'kline') ? tm : 'auto', window: 60, period: 26 };
  });
  const active = target.tpl.saved[target.tpl.active] || target.tpl.saved[0];
  target.main = active.main; target.sub = active.sub;
  if (raw.ts && Number(raw.ts) > 0) target.ts = Number(raw.ts);
  return target;
}

const getStorage = (c) => { if (c) return c; try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch (e) { return null; } };
const lsGet = (st, k) => { if (!st) return null; try { return st.getItem(k); } catch (e) { return null; } };
const lsSet = (st, k, v) => { if (!st) return; try { st.setItem(k, String(v)); } catch (e) { /* 忽略 */ } };
const readJson = (st, k) => { const r = lsGet(st, k); if (!r) return null; try { return JSON.parse(r); } catch (e) { return null; } };
const readRightTab = (st) => { const r = lsGet(st, LS_KEYS.rightTab); return (typeof r === 'string' && DRAWER_TABS.indexOf(r) >= 0) ? r : DEFAULT_RIGHT_TAB; };

export function createKlineStore(opts) {
  const o = opts || {}, storage = getStorage(o.storage), remoteSync = o.remoteSync !== false, readUserPrefsOnce = !!o.readUserPrefsOnce;
  const writeStorage = (!remoteSync && readUserPrefsOnce && !o.persistStorage) ? null : storage;
  const defaultFetch = typeof o.fetch === 'function' ? o.fetch : (typeof fetch === 'function' ? fetch : null);
  const debounceMs = typeof o.debounceMs === 'number' ? o.debounceMs : 400;
  const settings = createDefaultSettings(), savedSet = readJson(storage, LS_KEYS.settings);
  if (savedSet) { if (savedSet.tools && 'chips' in savedSet.tools && !('intradayChips' in savedSet.tools)) savedSet.tools.intradayChips = !!savedSet.tools.chips; mergeSettingsInto(settings, savedSet); }
  const rawVb = parseInt(lsGet(storage, LS_KEYS.visibleBars), 10), sm = readJson(storage, LS_KEYS.marks), initRightTab = readRightTab(storage);
  const state = {
    open: false, code: '', name: '',
    isTi: false, isIndex: false, isMarketIndex: false, isGlobal: false, isEtf: false, isStock: false,
    period: 'd', lastCandlePeriod: 'd', minutePick: 'm15', intradayDate: null, minuteBefore: null,
    viewMode: 'single', splitLayout: 'lr', list: [], listIdx: -1,
    leftListOpen: lsGet(storage, LS_KEYS.listOpen) === '1',
    rightDrawerOpen: lsGet(storage, LS_KEYS.rightOpen) === '1',
    rightDrawerTab: initRightTab, rightKlineTab: initRightTab,
    drawRailOpen: lsGet(storage, LS_KEYS.drawRail) !== '0', focusMode: false,
    volDiffOn: lsGet(storage, LS_KEYS.volDiff) !== '0',
    volDiffBase: lsGet(storage, LS_KEYS.volDiffBase) === 'ma5' ? 'ma5' : 'prev',
    visibleBars: (Number.isFinite(rawVb) && rawVb >= 5 && rawVb <= 2000) ? rawVb : 60,
    marks: { bs: sm && 'bs' in sm ? !!sm.bs : true, cost: sm && 'cost' in sm ? !!sm.cost : true, order: sm && 'order' in sm ? !!sm.order : true, cond: sm && 'cond' in sm ? !!sm.cond : true },
    activeTpl: settings.tpl.active, settings, crosshair: null, status: '',
  };
  const listeners = new Map();
  let saveTimer = null; let pendingAnn = null;

  const emit = (ev, payload) => { const s = listeners.get(ev); if (s && s.size) Array.from(s).forEach((fn) => fn(payload, state)); };
  const on = (keyOrKeys, fn) => {
    if (typeof fn !== 'function') return () => {};
    const keys = Array.isArray(keyOrKeys) ? keyOrKeys : [keyOrKeys];
    keys.forEach((k) => { if (!listeners.has(k)) listeners.set(k, new Set()); listeners.get(k).add(fn); });
    return () => keys.forEach((k) => { const s = listeners.get(k); if (s) s.delete(fn); });
  };
  const get = () => state;
  const set = (patch) => {
    if (!patch || typeof patch !== 'object') return state;
    const changed = Object.keys(patch).filter((k) => { if (state[k] === patch[k]) return false; state[k] = patch[k]; return true; });
    if (!changed.length) return state;
    changed.forEach((k) => emit(k, state[k])); emit('*', { keys: changed, state }); return state;
  };
  const snapSettings = () => { state.settings.ts = Date.now(); return { ts: state.settings.ts, tpl: clone(state.settings.tpl), tools: clone(state.settings.tools), bg: clone(state.settings.bg) }; };
  async function pushRemote(snap, annPatch, fetchFn) {
    if (!remoteSync) return false;
    const f = fetchFn || defaultFetch; if (!f) return false;
    try {
      const res = await f('/api/kline-indicator-settings'); if (!res || !res.ok) return false;
      const doc = await res.json(); const next = (doc && typeof doc === 'object') ? Object.assign({}, doc) : {};
      if (snap) next.kline_lc = snap;
      if (annPatch) next.annotations = Object.assign({}, next.annotations || {}, annPatch);
      const put = await f('/api/kline-indicator-settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(next) });
      return !!(put && put.ok);
    } catch (e) { return false; }
  }
  function scheduleRemoteSave(snap, annPatch, fetchFn) {
    if (!remoteSync) return;
    if (annPatch) pendingAnn = Object.assign({}, pendingAnn || {}, annPatch);
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(() => { saveTimer = null; const ann = pendingAnn; pendingAnn = null; pushRemote(snap, ann, fetchFn); }, debounceMs);
  }
  function setPeriod(rawPeriod, pOpts) {
    const p = normalizePeriod(rawPeriod, null);
    if (!p) return false;
    if (state.isTi && p !== 'd' && p !== 'w') { emit('notice', '板块指数仅支持日线与周线'); return false; }
    const po = pOpts || {};
    const patch = { period: p, intradayDate: po.intradayDate !== undefined ? po.intradayDate : null, minuteBefore: po.minuteBefore !== undefined ? po.minuteBefore : null, crosshair: null };
    if (isCandlePeriod(p)) { patch.lastCandlePeriod = p; if (MINUTE_PERIODS.indexOf(p) >= 0) patch.minutePick = p; patch.rightDrawerTab = state.rightKlineTab; }
    else if (isIntradayPeriod(p)) patch.rightDrawerTab = 'quote';
    set(patch); emit('period:change', { period: p, intradayDate: state.intradayDate }); return true;
  }
  function switchStock(code, name, swOpts) {
    const so = swOpts || {}; const c = normCode(code); if (!c) return state;
    const ti = isTiIndex(c); const list = Array.isArray(so.list) ? so.list.slice() : state.list;
    const idx = list.findIndex((it) => normCode(typeof it === 'string' ? it : (it && it.code)) === c);
    set({
      code: c, name: (name != null && String(name).trim()) ? String(name).trim() : c,
      isTi: ti, isIndex: ti, isMarketIndex: isMarketIndex(c), isGlobal: isGlobalIndex(c), isEtf: isEtfCode(c), isStock: isStockCode(c),
      list, listIdx: idx, intradayDate: so.intradayDate !== undefined ? so.intradayDate : null,
      minuteBefore: so.minuteBefore !== undefined ? so.minuteBefore : null, crosshair: null,
    });
    if (so.period) setPeriod(so.period, { intradayDate: state.intradayDate, minuteBefore: state.minuteBefore });
    else if (ti && state.period !== 'd' && state.period !== 'w') setPeriod('d');
    emit('stock:change', { code: state.code, name: state.name, period: state.period }); return state;
  }
  function toggleRightDrawer(tab) {
    const hasTab = tab && DRAWER_TABS.indexOf(tab) >= 0;
    let nextOpen = state.rightDrawerOpen; const patch = {};
    if (hasTab) {
      if (state.rightDrawerOpen && state.rightDrawerTab === tab) nextOpen = false;
      else { nextOpen = true; patch.rightDrawerTab = tab; patch.rightKlineTab = tab; lsSet(writeStorage, LS_KEYS.rightTab, tab); }
    } else nextOpen = !state.rightDrawerOpen;
    patch.rightDrawerOpen = nextOpen; lsSet(writeStorage, LS_KEYS.rightOpen, nextOpen ? '1' : '0');
    set(patch); return nextOpen;
  }
  function applySettings(patch, cfgOpts) {
    const co = cfgOpts || {};
    mergeSettingsInto(state.settings, patch); state.activeTpl = state.settings.tpl.active;
    if (co.persist !== false) {
      const snap = snapSettings(); lsSet(writeStorage, LS_KEYS.settings, JSON.stringify(snap));
      if (remoteSync && co.remote !== false) scheduleRemoteSave(snap, null, co.fetch);
    }
    emit('settings', state.settings); emit('activeTpl', state.activeTpl); emit('*', { keys: ['settings', 'activeTpl'], state });
    return state.settings;
  }
  async function loadRemoteSettings(fetchFn) {
    if (!remoteSync && !readUserPrefsOnce) return null;
    const f = fetchFn || defaultFetch; if (!f) return null;
    try {
      const res = await f('/api/kline-indicator-settings'); if (!res || !res.ok) return null;
      const doc = await res.json(); if (!doc || typeof doc !== 'object') return null;
      if (doc.kline_lc && typeof doc.kline_lc === 'object' && (Number(doc.kline_lc.ts) || 0) >= (Number(state.settings.ts) || 0)) {
        mergeSettingsInto(state.settings, doc.kline_lc); state.activeTpl = state.settings.tpl.active;
        lsSet(writeStorage, LS_KEYS.settings, JSON.stringify(doc.kline_lc)); emit('settings', state.settings);
      }
      if (remoteSync && doc.annotations && doc.annotations.labels && typeof doc.annotations.labels === 'object') {
        const curMap = readJson(storage, LS_KEYS.labels) || {};
        Object.keys(doc.annotations.labels).forEach((k) => { if (Array.isArray(doc.annotations.labels[k]) && doc.annotations.labels[k].length) curMap[k] = doc.annotations.labels[k]; });
        lsSet(writeStorage, LS_KEYS.labels, JSON.stringify(curMap)); emit('annotations:loaded', doc.annotations);
      }
      return doc;
    } catch (e) { return null; }
  }
  function setAuxLines(patch) {
    if (!patch || typeof patch !== 'object') return;
    const mkP = {}, tP = {};
    if ('cost' in patch) { mkP.cost = !!patch.cost; tP.cost = !!patch.cost; }
    if ('order' in patch) mkP.order = !!patch.order;
    if ('tpsl' in patch) { mkP.cond = !!patch.tpsl; tP.tpsl = !!patch.tpsl; }
    if ('cond' in patch) { mkP.cond = !!patch.cond; tP.tpsl = !!patch.cond; }
    if ('alerts' in patch) tP.alerts = !!patch.alerts;
    if ('bs' in patch) { mkP.bs = !!patch.bs; tP.bs = !!patch.bs; }
    if (Object.keys(mkP).length) { const next = Object.assign({}, state.marks, mkP); lsSet(writeStorage, LS_KEYS.marks, JSON.stringify(next)); set({ marks: next }); }
    if (Object.keys(tP).length) applySettings({ tools: tP });
  }
  return {
    get, set, on, subscribe: on, emit, switchStock, setPeriod, toggleRightDrawer, applySettings, loadRemoteSettings,
    openStock: (opt) => { const o2 = opt || {}; if (o2.viewMode && VIEW_MODES.indexOf(o2.viewMode) >= 0) set({ viewMode: o2.viewMode }); set({ open: true }); if (o2.code) switchStock(o2.code, o2.name, o2); emit('modal:open', { code: state.code, period: state.period, viewMode: state.viewMode }); return state; },
    close: () => { set({ open: false, crosshair: null }); emit('modal:close', null); return state; },
    navList: (delta) => {
      if (!state.list.length || state.listIdx < 0) return false;
      const i = state.listIdx + (delta > 0 ? 1 : -1); if (i < 0 || i >= state.list.length) return false;
      const it = state.list[i]; switchStock(typeof it === 'string' ? it : (it && it.code), (it && typeof it === 'object') ? (it.name || '') : ''); return true;
    },
    toggleIntradayCandle: () => (isIntradayPeriod(state.period) ? setPeriod(state.lastCandlePeriod || 'd') : setPeriod('t')),
    setViewMode: (mode, layout) => { if (VIEW_MODES.indexOf(mode) < 0) return false; const p = { viewMode: mode }; if (layout === 'lr' || layout === 'tb') p.splitLayout = layout; set(p); return true; },
    toggleLeftList: (force) => { const n = typeof force === 'boolean' ? force : !state.leftListOpen; lsSet(writeStorage, LS_KEYS.listOpen, n ? '1' : '0'); set({ leftListOpen: n }); return n; },
    setRightDrawerTab: (tab, tabOpts) => { if (DRAWER_TABS.indexOf(tab) < 0) return false; const persist = !(tabOpts && tabOpts.persist === false), p = { rightDrawerTab: tab }; if (persist) { p.rightKlineTab = tab; lsSet(writeStorage, LS_KEYS.rightTab, tab); } set(p); return true; },
    toggleDrawRail: (force) => { const n = typeof force === 'boolean' ? force : !state.drawRailOpen; lsSet(writeStorage, LS_KEYS.drawRail, n ? '1' : '0'); set({ drawRailOpen: n }); return n; },
    toggleFocus: (force) => { const n = typeof force === 'boolean' ? force : !state.focusMode; set({ focusMode: n }); return n; },
    setVolDiff: (onFlag, base) => { const p = {}; if (typeof onFlag === 'boolean') { p.volDiffOn = onFlag; lsSet(writeStorage, LS_KEYS.volDiff, onFlag ? '1' : '0'); } if (base === 'prev' || base === 'ma5') { p.volDiffBase = base; lsSet(writeStorage, LS_KEYS.volDiffBase, base); } set(p); return { on: state.volDiffOn, base: state.volDiffBase }; },
    switchTpl: (idx) => applySettings({ tpl: { active: Number(idx) === 1 ? 1 : 0, saved: state.settings.tpl.saved } }),
    setVisibleBars: (n) => { const v = Math.max(5, Math.min(2000, Math.round(Number(n) || 60))); lsSet(writeStorage, LS_KEYS.visibleBars, String(v)); set({ visibleBars: v }); return v; },
    setMarks: (patch) => { const next = Object.assign({}, state.marks); ['bs', 'cost', 'order', 'cond'].forEach((k) => { if (patch && k in patch) next[k] = !!patch[k]; }); lsSet(writeStorage, LS_KEYS.marks, JSON.stringify(next)); set({ marks: next }); return next; },
    setAuxLines,
    flushRemoteSettings: (fetchFn) => { if (!remoteSync) return Promise.resolve(false); if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; } const ann = pendingAnn; pendingAnn = null; return pushRemote(snapSettings(), ann, fetchFn); },
    syncAnnotations: (annPatch, fetchFn) => { if (remoteSync) scheduleRemoteSave(null, annPatch, fetchFn); },
  };
}
export const createStore = createKlineStore;
