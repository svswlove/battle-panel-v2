/** K线 v2 单一状态源、三套指标模板启停/轮切契约、持久化兼容层与代码分类器。 */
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
export const MAIN_KEYS = Object.freeze(['defaultTrend', 'ma', 'ma2', 'boll', 'supertrend', 'chanlun', 'struct']);
export const SUB_KEYS = Object.freeze(['amount', 'amv', 'kdj', 'brick', 'macd', 'rsi', 'tianyan']);
export const INTRA_SUB_KEYS = Object.freeze(['vol', 'macd', 'kdj']);
export const TPL_COUNT = 3, TPL_GLYPHS = Object.freeze(['①', '②', '③']);
const toTplIdx = (v) => ((v === null || v === '' || typeof v === 'boolean') ? -1 : (Number.isInteger(Number(v)) && Number(v) >= 0 && Number(v) < TPL_COUNT ? Number(v) : -1));
export const defaultTplEnabled = (idx) => idx !== 2;
export const isTplEnabled = (slot, idx = 0) => (typeof slot?.enabled === 'boolean' ? slot.enabled : defaultTplEnabled(idx));
export function enabledTplIndices(saved) {
  const arr = Array.isArray(saved) ? saved : [], out = [];
  for (let i = 0; i < TPL_COUNT; i += 1) if (isTplEnabled(arr[i], i)) out.push(i);
  return out.length ? out : [0];
}
export function nextEnabledTplIndex(saved, curIdx, step = 1) {
  const on = enabledTplIndices(saved); if (on.length <= 1) return on[0];
  const cur = Number.isInteger(Number(curIdx)) ? Number(curIdx) : on[0], pos = on.indexOf(cur);
  if (pos >= 0) return on[(pos + (step < 0 ? -1 : 1) + on.length) % on.length];
  for (let k = 1; k <= TPL_COUNT; k += 1) { const c = (cur + (step < 0 ? -k : k) + TPL_COUNT * 2) % TPL_COUNT; if (on.includes(c)) return c; }
  return on[0];
}
export function formatTplCycleHint(saved) {
  const on = enabledTplIndices(saved);
  return on.length <= 1 ? `K线指标（当前仅模板${TPL_GLYPHS[on[0]]}点亮，展开菜单右键可点亮其他模板）` : `K线指标与模板 (Tab/右键切${on.map((i) => TPL_GLYPHS[i]).join('/')})`;
}
const PANE_RATIO_KEYS = ['d', 'w', 't', 'm'], PERIOD_ALIAS = { intraday: 't', daily: 'd', weekly: 'w' };
const normCode = (c) => String(c ?? '').trim().toUpperCase(), clone = (x) => JSON.parse(JSON.stringify(x));
const GLOBAL_EX = new Set(['A_IXIC', 'A_SPX', 'A_DJI', 'A_NDX', 'NK0Y', 'C_NQJP', 'D_NQKR', 'A_SOX', 'A_HXC', 'CNY0', 'HSI', 'HZ5017', 'B_DAX']);
const GLOBAL_RE = /^(\^[A-Z0-9]+|[A-Z0-9]+=F|[A-Z0-9][A-Z0-9._-]{0,9}\.US|US:[A-Z0-9][A-Z0-9._-]{0,9}|\d{4,5}\.HK)$/;
export const isGlobalIndex = (code) => { const c = normCode(code); return !!c && (GLOBAL_RE.test(c) || GLOBAL_EX.has(c)); };
export const isGlobalSymbol = isGlobalIndex;
export const isTiIndex = (code) => /\.TI$/i.test(normCode(code));
export const isMarketIndex = (code) => {
  const c = normCode(code); if (!c || isTiIndex(c)) return false;
  if (c === 'ALL' || /\.CSI$/.test(c) || isGlobalIndex(c)) return true;
  const m = /^(\d{6})\.(SH|SZ|BJ)$/.exec(c);
  return !!m && (m[2] === 'SH' ? /^(000|880|999)/.test(m[1]) : (m[2] === 'SZ' ? /^399/.test(m[1]) : /^899/.test(m[1])));
};
export const isEtfCode = (code) => { const m = /^(\d{6})\.(SH|SZ)$/.exec(normCode(code)); return !!m && (m[2] === 'SH' ? /^5/.test(m[1]) : /^(15|16|18)/.test(m[1])); };
export const isStockCode = (code) => {
  const m = /^(\d{6})\.(SH|SZ|BJ)$/.exec(normCode(code));
  return !!m && (m[2] === 'SH' ? /^(60\d{4}|68[89]\d{3})$/.test(m[1]) : (m[2] === 'SZ' ? /^(00\d{4}|30\d{4})$/.test(m[1]) : /^(4\d{5}|8\d{5}|92\d{4})$/.test(m[1]) && !/^899/.test(m[1])));
};
export const amtLimitPct = (code) => { const d = normCode(code).replace(/\D/g, ''); return /^(30|68)/.test(d) ? 0.2 : (/^[489]/.test(d) ? 0.3 : 0.1); };
export const normalizePeriod = (raw, fb = 'd') => { const k0 = String(raw ?? '').trim().toLowerCase(); if (!k0) return fb; const k = PERIOD_ALIAS[k0] || k0; return PERIODS.includes(k) ? k : fb; };
export const isIntradayPeriod = (p) => p === 't' || p === 't5';
export const isCandlePeriod = (p) => CANDLE_PERIODS.includes(p);

const mkLines = (specs, w) => specs.map(([label, period, color]) => (w ? { label, period, color, width: w, visible: true } : { label, period, color, visible: true }));
export const createDefaultMain = () => ({
  defaultTrend: { enabled: true, lines: mkLines([['黄线', 20, 'var(--warn)'], ['白线', 60, 'var(--fg)']]) },
  ma: { enabled: false, lines: mkLines([['MA5', 5, 'var(--accent)'], ['MA10', 10, 'var(--signal-main)'], ['MA20', 20, 'var(--mf-orange)']], 1) },
  ma2: { enabled: false, lines: mkLines([['MA30', 30, 'var(--purple-300)'], ['MA60', 60, 'var(--down)'], ['MA120', 120, 'var(--dim)']], 1) },
  boll: { enabled: false, period: 20, multiplier: 2, colors: { upper: 'var(--cyan-300)', middle: 'var(--dim)', lower: 'var(--cyan-300)' }, widths: { upper: 1, middle: 1, lower: 1 } },
  supertrend: { enabled: false, period: 10, mult: 3, src: 0, atrAlgo: 1, alpha: 1 },
  chanlun: { enabled: false, boxPen: true, boxSeg: true, showPens: true, showSegs: true, penValue: false, penValueN: 3, showMerge: false, mergeWidth: 14, showFractal: false, showSegBSP: false, showPenBSP: false, bspRange: 'last', bspAnchor: 'extreme', showTrend: false, penAlgo: 0, segAlgo: 2, boxAlgo: 0 },
  struct: { enabled: false, showLines: true, showGaps: true, showLevels: true, minTouches: 3, minBreak: 20, pivotSpan: 3 },
  mainOrder: MAIN_KEYS.slice(),
});
export const createDefaultSub = () => ({
  amount: true, amv: false, kdj: true, brick: false, macd: true, tianyan: false, mf: false, mfLookback: 20,
  rsi: { enabled: false, lines: mkLines([['RSI6', 6, 'var(--signal-main)'], ['RSI12', 12, 'var(--accent)'], ['RSI24', 24, 'var(--warn)']]) },
  kdjP: { rsv: 9, short: 3, long: 21 }, macdP: { fast: 12, slow: 26, signal: 9 }, tianyanP: { mode: 'auto', window: 60, period: 26 },
  amvC: { amv: 'var(--up)', ma: 'var(--warn)', white: '' }, paneOrder: ['amount', 'macd', 'kdj', 'tianyan', 'amv', 'brick', 'rsi'],
});
const applyStructPreset = (s) => { if (s?.main && s?.sub) { s.main.defaultTrend.enabled = false; s.main.struct.enabled = true; s.sub.kdj = false; } return s; };
const isPreStructVirginS2 = (s) => !!(s && s.enabled === false && s.main && typeof s.main === 'object' && !('struct' in s.main) && s.main.defaultTrend?.enabled !== false && ['ma', 'ma2', 'boll', 'supertrend', 'chanlun'].every((k) => !s.main[k]?.enabled) && (!s.sub || (s.sub.kdj !== false && !s.sub.amv && !s.sub.brick && !s.sub.tianyan && !s.sub.rsi?.enabled)));
export function createDefaultSettings() {
  const saved = Array.from({ length: TPL_COUNT }, (_, i) => ({ enabled: defaultTplEnabled(i), main: createDefaultMain(), sub: createDefaultSub() }));
  applyStructPreset(saved[2]);
  return {
    ts: 0, tpl: { active: 0, saved }, main: saved[0].main, sub: saved[0].sub,
    tools: { chips: false, intradayChips: false, chipDecay: 1, chipBasis: 'free', chipDist: 'hybrid', adjust: true, paneRatios: { d: [], w: [], t: [], m: [] }, bs: true, cost: false, tpsl: false, tpslOp: 0.35, dn: false, dna: false, tianyanFloor: false, infoDensity: 'standard', canvasBg: 'horz', chartStyle: 'glass', intradaySub: ['vol'], intradaySubOrder: ['vol', 'macd', 'kdj'], splitDateLock: false },
  };
}

function deepAssign(dst, src) {
  if (!dst || !src || typeof dst !== 'object' || typeof src !== 'object') return;
  for (const [k, v] of Object.entries(src)) {
    if (v && typeof v === 'object' && !Array.isArray(v) && dst[k] && typeof dst[k] === 'object' && !Array.isArray(dst[k])) deepAssign(dst[k], v);
    else dst[k] = clone(v);
  }
}
const reconcileOrder = (arr, allowed) => (Array.isArray(arr) ? [...arr.filter((k) => allowed.includes(k)), ...allowed.filter((k) => !arr.includes(k))] : allowed.slice());
function migratePaneRatios(raw) {
  const next = { d: [], w: [], t: [], m: [] };
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    PANE_RATIO_KEYS.forEach((k) => { if (Array.isArray(raw[k])) next[k] = raw[k].slice(); });
    if (!next.m.length) { const mk = MINUTE_PERIODS.find((p) => Array.isArray(raw[p]) && raw[p].length); if (mk) next.m = raw[mk].slice(); }
  } else if (Array.isArray(raw)) { const nums = raw.filter((x) => typeof x === 'number' && Number.isFinite(x)); next.d = nums.slice(); next.w = nums.slice(); }
  return next;
}
export function mergeSettingsInto(target, raw) {
  if (!raw || typeof raw !== 'object') return target;
  const flatSlot = (!raw.tpl && Number.isInteger(target.tpl?.active) && target.tpl.saved[target.tpl.active]) ? target.tpl.saved[target.tpl.active] : target.tpl.saved[0];
  if (raw.main) deepAssign(flatSlot.main, raw.main);
  if (raw.sub) deepAssign(flatSlot.sub, raw.sub);
  if (Array.isArray(raw.tpl?.saved)) {
    raw.tpl.saved.slice(0, TPL_COUNT).forEach((s, i) => { if (!s || !target.tpl.saved[i]) return; if (typeof s.enabled === 'boolean') target.tpl.saved[i].enabled = s.enabled; if (s.main) deepAssign(target.tpl.saved[i].main, s.main); if (s.sub) deepAssign(target.tpl.saved[i].sub, s.sub); });
    if (raw.tpl.saved[2]?.main && !('struct' in raw.tpl.saved[2].main)) { if (isPreStructVirginS2(raw.tpl.saved[2])) applyStructPreset(target.tpl.saved[2]); else target.tpl.saved[2].main.struct.enabled = false; }
    if (Number.isInteger(raw.tpl.active) && target.tpl.saved[raw.tpl.active]) target.tpl.active = raw.tpl.active;
  }
  const t = target.tools; if (raw.tools && typeof raw.tools === 'object') deepAssign(t, raw.tools);
  t.paneRatios = migratePaneRatios(t.paneRatios); t.intradaySubOrder = reconcileOrder(t.intradaySubOrder, INTRA_SUB_KEYS);
  t.intradaySub = Array.isArray(t.intradaySub) ? t.intradaySub.filter((k) => INTRA_SUB_KEYS.includes(k)) : ['vol'];
  if (!['minimal', 'standard', 'rich'].includes(t.infoDensity)) t.infoDensity = 'standard';
  if (!['horz', 'dots', 'none', 'grid'].includes(t.canvasBg)) t.canvasBg = 'horz';
  if (!['glass', 'vol', 'classic'].includes(t.chartStyle)) t.chartStyle = 'glass';
  if (t.chipBasis !== 'total') t.chipBasis = 'free';
  if (!['hybrid', 'triangle', 'uniform'].includes(t.chipDist)) t.chipDist = 'hybrid';
  const cd = Number(t.chipDecay); t.chipDecay = (Number.isFinite(cd) && cd >= 0.5 && cd <= 2) ? cd : 1;
  const tplDef = createDefaultMain();
  target.tpl.saved.forEach((slot, i) => {
    slot.enabled = isTplEnabled(slot, i);
    slot.main.mainOrder = reconcileOrder(slot.main.mainOrder, MAIN_KEYS);
    MAIN_KEYS.forEach((k) => {
      if (!slot.main[k] || typeof slot.main[k] !== 'object') slot.main[k] = clone(tplDef[k]);
      else Object.keys(tplDef[k]).forEach((f) => { if (slot.main[k][f] === undefined) slot.main[k][f] = clone(tplDef[k][f]); });
    });
    slot.sub.paneOrder = reconcileOrder(slot.sub.paneOrder, SUB_KEYS); slot.sub.mf = false;
    const tm = String(slot.sub.tianyanP?.mode || '').toLowerCase(), tw = Number(slot.sub.tianyanP?.window), tp = Number(slot.sub.tianyanP?.period);
    slot.sub.tianyanP = { mode: (tm === 'l2' || tm === 'kline') ? tm : 'auto', window: tw > 0 ? tw : 60, period: tp > 0 ? tp : 26 };
  });
  if (!target.tpl.saved.some((s) => s.enabled)) target.tpl.saved[0].enabled = true;
  if (!Number.isInteger(target.tpl.active) || !target.tpl.saved[target.tpl.active]?.enabled) { const firstOn = target.tpl.saved.findIndex((s) => s.enabled); target.tpl.active = firstOn >= 0 ? firstOn : 0; }
  const active = target.tpl.saved[target.tpl.active] || target.tpl.saved[0];
  target.main = active.main; target.sub = active.sub;
  if (Number(raw.ts) > 0) target.ts = Number(raw.ts);
  return target;
}

const getStorage = (c) => { if (c) return c; try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch (e) { return null; } };
const lsGet = (st, k) => { try { return st ? st.getItem(k) : null; } catch (e) { return null; } };
const lsSet = (st, k, v) => { try { if (st) st.setItem(k, String(v)); } catch (e) {} };
const readJson = (st, k) => { const r = lsGet(st, k); try { return r ? JSON.parse(r) : null; } catch (e) { return null; } };

export function createKlineStore(opts) {
  const o = opts || {}, storage = getStorage(o.storage), remoteSync = o.remoteSync !== false, readUserPrefsOnce = !!o.readUserPrefsOnce;
  const writeStorage = (!remoteSync && readUserPrefsOnce && !o.persistStorage) ? null : storage;
  const defaultFetch = typeof o.fetch === 'function' ? o.fetch : (typeof fetch === 'function' ? fetch : null), debounceMs = typeof o.debounceMs === 'number' ? o.debounceMs : 400;
  const settings = createDefaultSettings(), savedSet = readJson(storage, LS_KEYS.settings);
  if (savedSet) { if (savedSet.tools && 'chips' in savedSet.tools && !('intradayChips' in savedSet.tools)) savedSet.tools.intradayChips = !!savedSet.tools.chips; mergeSettingsInto(settings, savedSet); }
  const rawVb = parseInt(lsGet(storage, LS_KEYS.visibleBars), 10), sm = readJson(storage, LS_KEYS.marks), rawTab = lsGet(storage, LS_KEYS.rightTab), initRightTab = DRAWER_TABS.includes(rawTab) ? rawTab : DEFAULT_RIGHT_TAB;
  const state = {
    open: false, code: '', name: '', isTi: false, isIndex: false, isMarketIndex: false, isGlobal: false, isEtf: false, isStock: false,
    period: 'd', lastCandlePeriod: 'd', minutePick: 'm15', intradayDate: null, minuteBefore: null, viewMode: 'single', splitLayout: 'lr', list: [], listIdx: -1,
    leftListOpen: lsGet(storage, LS_KEYS.listOpen) === '1',
    rightDrawerOpen: lsGet(storage, LS_KEYS.rightOpen) === '1',
    rightDrawerTab: initRightTab, rightKlineTab: initRightTab, drawRailOpen: lsGet(storage, LS_KEYS.drawRail) !== '0', focusMode: false,
    volDiffOn: lsGet(storage, LS_KEYS.volDiff) !== '0',
    volDiffBase: lsGet(storage, LS_KEYS.volDiffBase) === 'ma5' ? 'ma5' : 'prev',
    visibleBars: (Number.isFinite(rawVb) && rawVb >= 5 && rawVb <= 2000) ? rawVb : 60,
    marks: { bs: sm && 'bs' in sm ? !!sm.bs : true, cost: sm && 'cost' in sm ? !!sm.cost : true, order: sm && 'order' in sm ? !!sm.order : true, cond: sm && 'cond' in sm ? !!sm.cond : true },
    activeTpl: settings.tpl.active, settings, crosshair: null, status: '',
  };
  const listeners = new Map(); let saveTimer = null, pendingAnn = null;
  const emit = (ev, payload) => { const s = listeners.get(ev); if (s?.size) [...s].forEach((fn) => fn(payload, state)); };
  const on = (keyOrKeys, fn) => {
    if (typeof fn !== 'function') return () => {};
    const keys = Array.isArray(keyOrKeys) ? keyOrKeys : [keyOrKeys];
    keys.forEach((k) => { if (!listeners.has(k)) listeners.set(k, new Set()); listeners.get(k).add(fn); });
    return () => keys.forEach((k) => listeners.get(k)?.delete(fn));
  };
  const get = () => state;
  const set = (patch) => {
    if (!patch || typeof patch !== 'object') return state;
    const changed = Object.keys(patch).filter((k) => state[k] !== patch[k] && ((state[k] = patch[k]), true));
    if (!changed.length) return state;
    changed.forEach((k) => emit(k, state[k])); emit('*', { keys: changed, state }); return state;
  };
  const snapSettings = () => { state.settings.ts = Date.now(); return { ts: state.settings.ts, tpl: clone(state.settings.tpl), tools: clone(state.settings.tools) }; };
  async function pushRemote(snap, annPatch, fetchFn) {
    const f = remoteSync ? (fetchFn || defaultFetch) : null; if (!f) return false;
    try {
      const res = await f('/api/kline-indicator-settings'); if (!res?.ok) return false;
      const doc = await res.json(), next = (doc && typeof doc === 'object') ? { ...doc } : {};
      if (snap) next.kline_lc = snap; if (annPatch) next.annotations = { ...(next.annotations || {}), ...annPatch };
      return !!(await f('/api/kline-indicator-settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(next) }))?.ok;
    } catch (e) { return false; }
  }
  function scheduleRemoteSave(snap, annPatch, fetchFn) {
    if (!remoteSync) return;
    if (annPatch) pendingAnn = { ...(pendingAnn || {}), ...annPatch };
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(() => { saveTimer = null; const ann = pendingAnn; pendingAnn = null; pushRemote(snap, ann, fetchFn); }, debounceMs);
  }
  function setPeriod(rawPeriod, pOpts) {
    const p = normalizePeriod(rawPeriod, null); if (!p) return false;
    if (state.isTi && p !== 'd' && p !== 'w') { emit('notice', '板块指数仅支持日线与周线'); return false; }
    const po = pOpts || {}, patch = { period: p, intradayDate: po.intradayDate !== undefined ? po.intradayDate : null, minuteBefore: po.minuteBefore !== undefined ? po.minuteBefore : null, crosshair: null };
    if (isCandlePeriod(p)) { patch.lastCandlePeriod = p; if (MINUTE_PERIODS.includes(p)) patch.minutePick = p; patch.rightDrawerTab = state.rightKlineTab; }
    else if (isIntradayPeriod(p)) patch.rightDrawerTab = 'quote';
    set(patch); emit('period:change', { period: p, intradayDate: state.intradayDate }); return true;
  }
  function switchStock(code, name, swOpts) {
    const so = swOpts || {}, c = normCode(code); if (!c) return state;
    const ti = isTiIndex(c), list = Array.isArray(so.list) ? so.list.slice() : state.list;
    set({
      code: c, name: (name != null && String(name).trim()) ? String(name).trim() : c, isTi: ti, isIndex: ti, isMarketIndex: isMarketIndex(c), isGlobal: isGlobalIndex(c), isEtf: isEtfCode(c), isStock: isStockCode(c),
      list, listIdx: list.findIndex((it) => normCode(typeof it === 'string' ? it : it?.code) === c),
      intradayDate: so.intradayDate !== undefined ? so.intradayDate : null, minuteBefore: so.minuteBefore !== undefined ? so.minuteBefore : null, crosshair: null,
    });
    if (so.period) setPeriod(so.period, { intradayDate: state.intradayDate, minuteBefore: state.minuteBefore });
    else if (ti && state.period !== 'd' && state.period !== 'w') setPeriod('d');
    emit('stock:change', { code: state.code, name: state.name, period: state.period }); return state;
  }
  function toggleRightDrawer(tab) {
    let nextOpen = state.rightDrawerOpen; const patch = {};
    if (tab && DRAWER_TABS.includes(tab)) {
      if (state.rightDrawerOpen && state.rightDrawerTab === tab) nextOpen = false;
      else { nextOpen = true; patch.rightDrawerTab = tab; patch.rightKlineTab = tab; lsSet(writeStorage, LS_KEYS.rightTab, tab); }
    } else nextOpen = !state.rightDrawerOpen;
    patch.rightDrawerOpen = nextOpen; lsSet(writeStorage, LS_KEYS.rightOpen, nextOpen ? '1' : '0'); set(patch); return nextOpen;
  }
  function applySettings(patch, cfgOpts) {
    const co = cfgOpts || {}; mergeSettingsInto(state.settings, patch); state.activeTpl = state.settings.tpl.active;
    if (co.persist !== false) { const snap = snapSettings(); lsSet(writeStorage, LS_KEYS.settings, JSON.stringify(snap)); if (remoteSync && co.remote !== false) scheduleRemoteSave(snap, null, co.fetch); }
    emit('settings', state.settings); emit('activeTpl', state.activeTpl); emit('*', { keys: ['settings', 'activeTpl'], state }); return state.settings;
  }
  async function loadRemoteSettings(fetchFn) {
    if (!remoteSync && !readUserPrefsOnce) return null;
    const f = fetchFn || defaultFetch; if (!f) return null;
    try {
      const res = await f('/api/kline-indicator-settings'); if (!res?.ok) return null;
      const doc = await res.json(); if (!doc || typeof doc !== 'object') return null;
      if (doc.kline_lc && typeof doc.kline_lc === 'object' && (Number(doc.kline_lc.ts) || 0) >= (Number(state.settings.ts) || 0)) {
        const incoming = clone(doc.kline_lc);
        if (Array.isArray(incoming.tpl?.saved)) incoming.tpl.saved.slice(0, TPL_COUNT).forEach((s, i) => { if (s && typeof s === 'object' && typeof s.enabled !== 'boolean') s.enabled = defaultTplEnabled(i); });
        mergeSettingsInto(state.settings, incoming); state.activeTpl = state.settings.tpl.active;
        lsSet(writeStorage, LS_KEYS.settings, JSON.stringify({ ...doc.kline_lc, tpl: clone(state.settings.tpl), tools: clone(state.settings.tools) }));
        emit('settings', state.settings); emit('activeTpl', state.activeTpl);
      }
      if (remoteSync && doc.annotations?.labels && typeof doc.annotations.labels === 'object') {
        const curMap = readJson(storage, LS_KEYS.labels) || {};
        Object.entries(doc.annotations.labels).forEach(([k, v]) => { if (Array.isArray(v) && v.length) curMap[k] = v; });
        lsSet(writeStorage, LS_KEYS.labels, JSON.stringify(curMap)); emit('annotations:loaded', doc.annotations);
      }
      return doc;
    } catch (e) { return null; }
  }
  function setAuxLines(patch) {
    if (!patch || typeof patch !== 'object') return;
    const mkP = {}, tP = {};
    if ('cost' in patch) mkP.cost = tP.cost = !!patch.cost;
    if ('order' in patch) mkP.order = !!patch.order;
    if ('tpsl' in patch) mkP.cond = tP.tpsl = !!patch.tpsl;
    if ('cond' in patch) mkP.cond = tP.tpsl = !!patch.cond;
    if ('alerts' in patch) tP.alerts = !!patch.alerts;
    if ('bs' in patch) mkP.bs = tP.bs = !!patch.bs;
    if (Object.keys(mkP).length) { const next = { ...state.marks, ...mkP }; lsSet(writeStorage, LS_KEYS.marks, JSON.stringify(next)); set({ marks: next }); }
    if (Object.keys(tP).length) applySettings({ tools: tP });
  }
  function switchTpl(idx, tplOpts) {
    const n = toTplIdx(idx); if (n < 0) return state.settings;
    const saved = clone(state.settings.tpl.saved);
    if (!isTplEnabled(saved[n], n)) { if (tplOpts?.respectDisabled) return state.settings; saved[n].enabled = true; }
    return applySettings({ tpl: { active: n, saved } }, tplOpts);
  }
  function setTplEnabled(idx, enabled, tplOpts) {
    const n = toTplIdx(idx); if (n < 0) return false;
    const on = !!enabled, saved = clone(state.settings.tpl.saved);
    if (on) {
      const wasOn = isTplEnabled(saved[n], n), nextAct = tplOpts?.activate ? n : state.settings.tpl.active;
      saved[n].enabled = true; if (!wasOn || nextAct !== state.settings.tpl.active) applySettings({ tpl: { active: nextAct, saved } }, tplOpts);
      return true;
    }
    if (!isTplEnabled(saved[n], n)) return true;
    if (enabledTplIndices(saved).length <= 1) { if (tplOpts?.notify !== false) emit('notice', '至少保留 1 套启用模板'); return false; }
    saved[n].enabled = false; const cur = state.settings.tpl.active, nextAct = cur === n ? nextEnabledTplIndex(saved, n, 1) : cur;
    applySettings({ tpl: { active: nextAct, saved } }, tplOpts); return true;
  }
  const toggleTplEnabled = (idx, tplOpts) => { const n = toTplIdx(idx); if (n < 0) return false; const curOn = isTplEnabled(state.settings.tpl.saved[n], n); return setTplEnabled(n, !curOn, curOn ? tplOpts : { ...tplOpts, activate: !!tplOpts?.activateOnEnable }); };
  function cycleTpl(step = 1) {
    const saved = state.settings.tpl.saved, on = enabledTplIndices(saved), cur = state.activeTpl, next = nextEnabledTplIndex(saved, cur, step);
    if (on.length <= 1 || next === cur) return { changed: false, active: cur, glyph: TPL_GLYPHS[cur] || '①', enabled: on };
    applySettings({ tpl: { active: next, saved } }); return { changed: true, active: next, glyph: TPL_GLYPHS[next] || '①', enabled: on };
  }
  const toggleFlag = (field, lsKey) => (force) => { const n = typeof force === 'boolean' ? force : !state[field]; if (lsKey) lsSet(writeStorage, lsKey, n ? '1' : '0'); set({ [field]: n }); return n; };
  return {
    get, set, on, subscribe: on, emit, switchStock, setPeriod, toggleRightDrawer, applySettings, loadRemoteSettings, setAuxLines,
    openStock: (opt) => { const o2 = opt || {}; if (o2.viewMode && VIEW_MODES.includes(o2.viewMode)) set({ viewMode: o2.viewMode }); set({ open: true }); if (o2.code) switchStock(o2.code, o2.name, o2); emit('modal:open', { code: state.code, period: state.period, viewMode: state.viewMode }); return state; },
    close: () => { set({ open: false, crosshair: null }); emit('modal:close', null); return state; },
    navList: (delta) => { if (!state.list.length || state.listIdx < 0) return false; const i = state.listIdx + (delta > 0 ? 1 : -1); if (i < 0 || i >= state.list.length) return false; const it = state.list[i]; switchStock(typeof it === 'string' ? it : it?.code, typeof it === 'object' ? (it?.name || '') : ''); return true; },
    toggleIntradayCandle: () => (isIntradayPeriod(state.period) ? setPeriod(state.lastCandlePeriod || 'd') : setPeriod('t')),
    setViewMode: (mode, layout) => { if (!VIEW_MODES.includes(mode)) return false; const p = { viewMode: mode }; if (layout === 'lr' || layout === 'tb') p.splitLayout = layout; set(p); return true; },
    toggleLeftList: toggleFlag('leftListOpen', LS_KEYS.listOpen), toggleDrawRail: toggleFlag('drawRailOpen', LS_KEYS.drawRail), toggleFocus: toggleFlag('focusMode', null),
    setRightDrawerTab: (tab, tabOpts) => { if (!DRAWER_TABS.includes(tab)) return false; const p = { rightDrawerTab: tab }; if (tabOpts?.persist !== false) { p.rightKlineTab = tab; lsSet(writeStorage, LS_KEYS.rightTab, tab); } set(p); return true; },
    setVolDiff: (onFlag, base) => { const p = {}; if (typeof onFlag === 'boolean') { p.volDiffOn = onFlag; lsSet(writeStorage, LS_KEYS.volDiff, onFlag ? '1' : '0'); } if (base === 'prev' || base === 'ma5') { p.volDiffBase = base; lsSet(writeStorage, LS_KEYS.volDiffBase, base); } set(p); return { on: state.volDiffOn, base: state.volDiffBase }; },
    switchTpl, setTplEnabled, toggleTplEnabled, cycleTpl,
    setVisibleBars: (n) => { const v = Math.max(5, Math.min(2000, Math.round(Number(n) || 60))); lsSet(writeStorage, LS_KEYS.visibleBars, String(v)); set({ visibleBars: v }); return v; },
    setMarks: (patch) => { const next = { ...state.marks }; ['bs', 'cost', 'order', 'cond'].forEach((k) => { if (patch && k in patch) next[k] = !!patch[k]; }); lsSet(writeStorage, LS_KEYS.marks, JSON.stringify(next)); set({ marks: next }); return next; },
    flushRemoteSettings: (fetchFn) => { if (!remoteSync) return Promise.resolve(false); if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; } const ann = pendingAnn; pendingAnn = null; return pushRemote(snapSettings(), ann, fetchFn); },
    syncAnnotations: (annPatch, fetchFn) => { if (remoteSync) scheduleRemoteSave(null, annPatch, fetchFn); },
  };
}
export const createStore = createKlineStore;
