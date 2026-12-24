// 选股卡偏好状态、过滤与视图排序计算
import { POOLS, LIVE_GROUPS } from './css.js';
import { isNum, boardOf, isST, sortRows, scoreInfo } from './cells.js';
import { pcHitForRow, PC_TABS } from './perfect_chart.js';

export const MA_DEFAULTS = { kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 };
export const ZG_CLEAN_GROUPS = new Set(['B1', 'B2', 'B3', '单针', '砖形图']);
export const TOP30_META_GROUPS = new Set(['精选Top30', '池内买点', '共振']);
export const TOP30_DEFAULT_STRATS = ['B1', 'B2', 'B3', '砖形图', '单针'];
export const ML_FILTER_OPTS = [
  { key: 'off', label: '全部', tip: '不过滤主线或个股角色' }, { key: 'sa', label: 'S/A主线', tip: '只看所属最强活跃主线为 S 或 A 级的标的' },
  { key: 'noc', label: '剔C走坏', tip: '剔除归属走坏出池（C级）主线的标的' }, { key: 'lc', label: '龙/军', tip: '只看具有「龙」或「军」角色的个股' },
];
const PREF_KEYS = ['pools', 'ma', 'pin', 'boards', 'boardOn', 'sigs', 'inds', 'cons', 'hot', 'maBy', 'ntype', 'liveGroups', 'mcap', 'mainline', 'zgClean', 'top30Strats', 'byGroup'];
export const maDefaultJ = (g) => (g === '周B1' ? 0 : 13);
const maUpgrade = (v, oldDefault) => (Math.abs(Number(v) - oldDefault) < 1e-9 ? 0.995 : Number(v));

export const ML_GRADE_OPTS = ['S', 'A', 'B'];
export const GRADE_OPTS = ['S', 'A', 'B'];
export function normGrades(raw) {
  if (Array.isArray(raw)) return Array.from(new Set(raw.filter((x) => GRADE_OPTS.includes(x))));
  if (typeof raw === 'string' && GRADE_OPTS.includes(raw)) return [raw];
  return [];
}
export function normMlState(rawMlGrades, rawMlRole, rawMlNoC, legacyMainline) {
  if (Array.isArray(rawMlGrades) || typeof rawMlRole === 'boolean' || typeof rawMlNoC === 'boolean') {
    return {
      mlGrades: Array.isArray(rawMlGrades) ? Array.from(new Set(rawMlGrades.filter((x) => ML_GRADE_OPTS.includes(x)))) : [],
      mlRole: !!rawMlRole,
      mlNoC: !!rawMlNoC,
    };
  }
  if (legacyMainline === 'sa') return { mlGrades: ['S', 'A'], mlRole: false, mlNoC: false };
  if (legacyMainline === 'noc') return { mlGrades: [], mlRole: false, mlNoC: true };
  if (legacyMainline === 'lc') return { mlGrades: [], mlRole: true, mlNoC: false };
  return { mlGrades: [], mlRole: false, mlNoC: false };
}
export function mlSummary(gf) {
  const parts = [];
  if (Array.isArray(gf.mlGrades) && gf.mlGrades.length) parts.push(gf.mlGrades.join('/'));
  if (gf.mlRole) parts.push('龙/军');
  if (gf.mlNoC) parts.push('剔C');
  return parts.length ? parts.join('·') : '不限';
}
export const isMlActive = (gf) => (Array.isArray(gf.mlGrades) && gf.mlGrades.length > 0) || !!gf.mlRole || !!gf.mlNoC;

export function normMcap(raw) {
  if (!raw || typeof raw !== 'object') return { min: '', max: '' };
  const p = (v) => (v === '' || v == null || !isNum(v) || Number(v) <= 0 ? '' : Number(v));
  return { min: p(raw.min), max: p(raw.max) };
}
export function mcapLabel(mcap) {
  const lo = mcap && mcap.min !== '' && mcap.min != null ? String(mcap.min) : '', hi = mcap && mcap.max !== '' && mcap.max != null ? String(mcap.max) : '';
  return (lo && hi) ? `${lo}–${hi}亿` : (lo ? `≥${lo}亿` : (hi ? `≤${hi}亿` : '不限'));
}
function maNorm(m, legacyMerge, g) {
  const out = { ...MA_DEFAULTS, jMax: maDefaultJ(g) };
  if (!m || typeof m !== 'object') return out;
  if (legacyMerge && typeof m.on === 'boolean') { out.kdjOn = m.on; out.maOn = m.on; }
  if (typeof m.kdjOn === 'boolean') out.kdjOn = m.kdjOn;
  if (typeof m.maOn === 'boolean') out.maOn = m.maOn;
  if (isNum(m.jMax)) out.jMax = (g === '周B1' && Math.abs(Number(m.jMax) - 13) < 1e-9) ? 0 : Number(m.jMax);
  if (isNum(m.shortOverLong)) out.shortOverLong = maUpgrade(m.shortOverLong, 0.99);
  if (isNum(m.closeOverLong)) out.closeOverLong = maUpgrade(m.closeOverLong, 0.97);
  return out;
}

export function createPrefsAndFilter(S) {
  const P = {
    pools: POOLS.map((p) => p.key), ma: { on: false, ...MA_DEFAULTS }, maBy: {}, ntype: { on: false },
    pin: { on: false, longMin: 80, shortMax: 30 }, boards: [], boardOn: false, sigs: {},
    inds: [], cons: [], hot: { on: false }, mcap: null, mainline: 'off', zgClean: true, top30Strats: null, byGroup: {},
  };
  const maOf = (g) => maNorm((P.maBy || {})[g] || (g === 'B1' ? P.ma : null), true, g);
  const normGroupPatch = (raw) => {
    const o = {};
    if (!raw || typeof raw !== 'object') return o;
    if (Array.isArray(raw.pools)) o.pools = raw.pools.filter((k) => POOLS.some((p) => p.key === k));
    if (raw.mcap && typeof raw.mcap === 'object') o.mcap = normMcap(raw.mcap);
    if (['off', 'sa', 'noc', 'lc'].includes(raw.mainline)) o.mainline = raw.mainline;
    if (Array.isArray(raw.mlGrades)) o.mlGrades = Array.from(new Set(raw.mlGrades.filter((x) => ML_GRADE_OPTS.includes(x))));
    if (typeof raw.mlRole === 'boolean') o.mlRole = raw.mlRole;
    if (typeof raw.mlNoC === 'boolean') o.mlNoC = raw.mlNoC;
    if (Array.isArray(raw.grades)) o.grades = normGrades(raw.grades);
    else if (typeof raw.gradeFilter === 'string') o.grades = normGrades(raw.gradeFilter);
    if (typeof raw.boardOn === 'boolean') o.boardOn = raw.boardOn;
    if (raw.ntype && typeof raw.ntype === 'object') o.ntype = { on: !!raw.ntype.on };
    if (typeof raw.zgClean === 'boolean') o.zgClean = raw.zgClean;
    if (typeof raw.pcOnly === 'boolean') o.pcOnly = raw.pcOnly;
    return o;
  };
  const gfOf = (g) => {
    const ov = (g && P.byGroup && P.byGroup[g]) || {};
    const ml = normMlState(ov.mlGrades, ov.mlRole, ov.mlNoC, ov.mainline !== undefined ? ov.mainline : P.mainline);
    const grades = Array.isArray(ov.grades) ? normGrades(ov.grades) : normGrades(ov.gradeFilter);
    return {
      pools: Array.isArray(ov.pools) ? ov.pools : P.pools,
      mcap: (ov.mcap && typeof ov.mcap === 'object') ? normMcap(ov.mcap) : (P.mcap ? normMcap(P.mcap) : normMcap(S.mcap)),
      mainline: ov.mainline || P.mainline || 'off',
      mlGrades: ml.mlGrades,
      mlRole: ml.mlRole,
      mlNoC: ml.mlNoC,
      grades,
      gradeFilter: grades.length === 1 ? grades[0] : '',
      boardOn: typeof ov.boardOn === 'boolean' ? ov.boardOn : !!P.boardOn,
      ntype: (ov.ntype && typeof ov.ntype === 'object') ? { on: !!ov.ntype.on } : (P.ntype || { on: false }),
      zgClean: typeof ov.zgClean === 'boolean' ? ov.zgClean : (P.zgClean !== false),
      pcOnly: typeof ov.pcOnly === 'boolean' ? ov.pcOnly : false,
    };
  };
  const setGf = (g, patch) => {
    if (!g || !patch || typeof patch !== 'object') return;
    P.byGroup = P.byGroup || {};
    const cur = { ...(P.byGroup[g] || {}) };
    if (Array.isArray(patch.pools)) cur.pools = patch.pools.slice();
    if (patch.mcap && typeof patch.mcap === 'object') cur.mcap = normMcap(patch.mcap);
    if (patch.mainline !== undefined) cur.mainline = patch.mainline;
    if (Array.isArray(patch.mlGrades)) { cur.mlGrades = Array.from(new Set(patch.mlGrades.filter((x) => ML_GRADE_OPTS.includes(x)))); delete cur.mainline; }
    if (patch.mlRole !== undefined) { cur.mlRole = !!patch.mlRole; delete cur.mainline; }
    if (patch.mlNoC !== undefined) { cur.mlNoC = !!patch.mlNoC; delete cur.mainline; }
    if (Array.isArray(patch.grades)) { cur.grades = normGrades(patch.grades); delete cur.gradeFilter; }
    else if (patch.gradeFilter !== undefined) { cur.grades = normGrades(patch.gradeFilter); delete cur.gradeFilter; }
    if (patch.boardOn !== undefined) cur.boardOn = !!patch.boardOn;
    if (patch.ntype && typeof patch.ntype === 'object') cur.ntype = { on: !!patch.ntype.on };
    if (patch.zgClean !== undefined) cur.zgClean = !!patch.zgClean;
    if (patch.pcOnly !== undefined) cur.pcOnly = !!patch.pcOnly;
    P.byGroup[g] = cur;
    if (g === S.group) {
      if (patch.mcap && typeof patch.mcap === 'object') S.mcap = normMcap(patch.mcap);
      if (patch.grades !== undefined || patch.gradeFilter !== undefined) S.gradeFilter = (cur.grades && cur.grades.length === 1) ? cur.grades[0] : '';
      if (patch.zgClean !== undefined) S.zgClean = !!patch.zgClean;
      if (patch.pcOnly !== undefined) S.pcOnly = !!patch.pcOnly;
    }
  };
  const syncActiveGroup = () => {
    const gf = gfOf(S.group);
    S.mcap = normMcap(gf.mcap);
    S.gradeFilter = gf.grades.length === 1 ? gf.grades[0] : '';
    S.pcOnly = !!gf.pcOnly;
    S.zgClean = S.mode === 'pc' ? true : (gf.zgClean !== false);
  };

  const applyPrefs = (s) => {
    P.hot = { on: false };
    if (!s || typeof s !== 'object') return;
    if (Array.isArray(s.pools)) P.pools = s.pools.filter((k) => POOLS.some((p) => p.key === k));
    if (s.maBy && typeof s.maBy === 'object') P.maBy = Object.fromEntries(Object.entries(s.maBy).filter(([, m]) => m && typeof m === 'object').map(([k, m]) => [k, maNorm(m, true, k)]));
    if (s.ma && typeof s.ma === 'object') {
      P.ma = { ...maNorm(s.ma, true, 'B1'), zhuOn: !!s.ma.zhuOn };
      if (s.ma.zhuOn && !P.maBy['砖形图']) P.maBy['砖形图'] = { ...maNorm(s.ma, false, '砖形图'), kdjOn: true, maOn: true };
      if (!P.maBy.B1) P.maBy.B1 = maNorm(s.ma, true, 'B1');
    }
    if (s.ntype && typeof s.ntype === 'object') P.ntype = { on: !!s.ntype.on };
    if (Array.isArray(s.inds)) P.inds = s.inds.filter((x) => typeof x === 'string');
    if (Array.isArray(s.cons)) P.cons = s.cons.filter((x) => typeof x === 'string');
    if (s.pin && typeof s.pin === 'object') P.pin = { on: !!s.pin.on, longMin: isNum(s.pin.longMin) ? Number(s.pin.longMin) : 80, shortMax: isNum(s.pin.shortMax) ? Number(s.pin.shortMax) : 30 };
    if (s.mcap && typeof s.mcap === 'object') P.mcap = normMcap(s.mcap);
    if (Array.isArray(s.boards)) P.boards = s.boards.filter((x) => x && (x.code || x.name)).map((x) => ({ code: String(x.code || ''), name: String(x.name || x.code || ''), on: x.on !== false }));
    if (s.boardOn !== undefined) P.boardOn = !!s.boardOn;
    if (['off', 'sa', 'noc', 'lc'].includes(s.mainline)) P.mainline = s.mainline;
    if (typeof s.zgClean === 'boolean') P.zgClean = s.zgClean;
    P.top30Strats = Array.isArray(s.top30Strats)
      ? Array.from(new Set(s.top30Strats.filter((x) => typeof x === 'string' && x.trim()).map((x) => x.trim())))
      : null;
    if (s.sigs && typeof s.sigs === 'object' && !Array.isArray(s.sigs)) P.sigs = Object.fromEntries(Object.entries(s.sigs).filter(([, v]) => Array.isArray(v)).map(([k, v]) => [k, v.filter((x) => typeof x === 'string')]));
    if (s.byGroup && typeof s.byGroup === 'object' && !Array.isArray(s.byGroup)) {
      P.byGroup = Object.fromEntries(Object.entries(s.byGroup).filter(([, v]) => v && typeof v === 'object').map(([k, v]) => [k, normGroupPatch(v)]));
    } else {
      P.byGroup = {};
    }
    if (Array.isArray(s.liveGroups)) { const keep = s.liveGroups.filter((x) => LIVE_GROUPS.includes(x)); if (keep.length) S.liveScope = keep; }
  };

  const pickPrefs = (s) => Object.fromEntries(PREF_KEYS.map((k) => [k, s && s[k] !== undefined ? s[k] : null]));
  const sigOn = (key, sig) => { const arr = P.sigs && P.sigs[key]; return !Array.isArray(arr) || arr.includes(sig); };
  const groupOf = (key) => {
    if (S.mode === 'pc' || String(key || '').startsWith('pc:')) {
      const tk = S.pcTab || String(key || '').replace(/^pc:/, '') || 'B1';
      const tab = PC_TABS.find((t) => t.key === tk) || { key: tk, label: tk };
      const rows = S.pcMappedRows || [];
      return { key: `pc:${tab.key}`, name: `完美图·${tab.label}`, rows, count: rows.length };
    }
    return ((S.data && S.data.groups) || []).find((x) => x.key === key) || null;
  };
  const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x));

  const top30StrategyOptions = () => {
    const gs = (S.data && S.data.groups) || [], orig = ((S.data && S.data.groups) || []).find((x) => x.key === '精选Top30'), inMap = Object.create(null);
    ((orig && orig.rows) || []).forEach((r) => {
      const arr = Array.isArray(r.zg_strats) && r.zg_strats.length ? r.zg_strats : [];
      arr.forEach((k) => { inMap[k] = (inMap[k] || 0) + 1; });
    });
    return gs.filter((g) => g && g.key && !TOP30_META_GROUPS.has(g.key)).map((g) => {
      const rawCnt = g.count != null ? g.count : (g.rows || []).length;
      const cnt = (ZG_CLEAN_GROUPS.has(g.key) && g.clean_count != null) ? g.clean_count : rawCnt;
      return { key: g.key, name: g.name || g.key, count: cnt, rawCount: rawCnt, isCore: TOP30_DEFAULT_STRATS.includes(g.key), inTop30: inMap[g.key] || 0 };
    });
  };
  const top30DefaultStrats = () => {
    const opts = top30StrategyOptions(), core = opts.filter((o) => o.isCore || o.inTop30 > 0).map((o) => o.key);
    return core.length ? core : opts.map((o) => o.key);
  };
  const top30SelectedStrats = () => {
    const opts = top30StrategyOptions(), valid = new Set(opts.map((o) => o.key));
    if (!Array.isArray(P.top30Strats)) return top30DefaultStrats();
    return opts.length ? P.top30Strats.filter((k) => valid.has(k)) : P.top30Strats.slice();
  };
  const isTop30Custom = () => Array.isArray(P.top30Strats) && !sameSet(top30SelectedStrats(), top30DefaultStrats());

  const rankKeyOf = (r, stratCnt) => {
    const si = scoreInfo(r, S);
    const sc = si.score != null ? si.score : (isNum(r.score && r.score.base) ? Number(r.score.base) : -1);
    const isSA = si.grade === 'S' || si.grade === 'A' || (r.score && ['S', 'A'].includes(r.score.grade));
    const mlG = r.mainline && (r.mainline.g || r.mainline.grade);
    return sc + (isSA ? 100 : 0) + ((mlG === 'S' || mlG === 'A') ? 5 : 0) + (stratCnt >= 2 ? 3 : 0);
  };
  const buyHintOf = (primary) => (primary === 'B1'
    ? 'B1低吸：开盘先买或70%开盘+30%低挂1.5%，勿全死等低价'
    : '右侧买点：开盘涨跌超±4%一律放弃；0%~+4%温和红开直接买，勿死等回踩踏空龙头');

  const resolveTop30Meta = () => {
    const orig = ((S.data && S.data.groups) || []).find((x) => x.key === '精选Top30') || { rows: [] }, origRows = orig.rows || [], tm = orig.top30_meta || {};
    const cap = Number(tm.cap) || 30, mcapMin = tm.mcap_min != null ? Number(tm.mcap_min) : 40;
    const defaults = top30DefaultStrats(), selected = top30SelectedStrats();
    if (!isTop30Custom()) {
      const n1 = tm.tier1 != null ? tm.tier1 : origRows.length, n2 = tm.tier2 || 0;
      return { rows: origRows, tier1: n1, tier2: n2, custom: false, selected, defaults, cap };
    }
    const selSet = new Set(selected);
    if (!selSet.size) return { rows: [], tier1: 0, tier2: 0, custom: true, selected, defaults, cap };
    const gs = ((S.data && S.data.groups) || []).filter((g) => g && selSet.has(g.key) && !TOP30_META_GROUPS.has(g.key));
    const extraByCode = new Map();
    gs.forEach((g) => {
      if (ZG_CLEAN_GROUPS.has(g.key)) return;
      (g.rows || []).forEach((r) => {
        if (!r || !r.code) return;
        if (!extraByCode.has(r.code)) extraByCode.set(r.code, []);
        const arr = extraByCode.get(r.code);
        if (!arr.includes(g.key)) arr.push(g.key);
      });
    });
    const seen = new Set(), origT1 = [], origT2 = [];
    origRows.forEach((r, idx) => {
      if (!r || !r.code) return;
      const baseStrats = Array.isArray(r.zg_strats) && r.zg_strats.length ? r.zg_strats : [];
      const matched = Array.from(new Set([...baseStrats.filter((s) => selSet.has(s)), ...(extraByCode.get(r.code) || [])]));
      if (!matched.length) return;
      seen.add(r.code);
      const copy = { ...r, group: '精选Top30', zg_strats: matched };
      const item = { row: copy, rk: rankKeyOf(copy, matched.length), origIdx: idx };
      if (r.zg_tier === 2) origT2.push(item); else origT1.push(item);
    });
    const wasCapped = origRows.length >= cap, candMap = new Map();
    const passGate = (r) => {
      if (!r || !r.code || String(r.code).toUpperCase().endsWith('.BJ') || isST(r.name)) return false;
      if (mcapMin > 0 && (!isNum(r.mcap_yi) || Number(r.mcap_yi) < mcapMin)) return false;
      if (r.zg && typeof r.zg === 'object' && r.zg.ok === false) return false;
      if (r._dp === 'O' || r._dp === 'X') return false;
      if (((r.score || {}).veto_reason || []).some((x) => /^(V1|V2)/.test(String(x)))) return false;
      if (r.mainline && (r.mainline.g || r.mainline.grade) === 'C') return false;
      return true;
    };
    gs.forEach((g) => {
      const isZg = ZG_CLEAN_GROUPS.has(g.key);
      (g.rows || []).forEach((r) => {
        if (!r || !r.code || seen.has(r.code) || !passGate(r)) return;
        let isT1 = false, isT2 = false;
        if (isZg) {
          const zg = r.zg || {}, t1 = Array.isArray(zg.t1) && zg.t1.includes(g.key), t2 = Array.isArray(zg.t2) && zg.t2.includes(g.key);
          if (t1 && r.rs_u40_ok !== false && r.zg_clean !== false && wasCapped) isT1 = true;
          else if (t2 || (t1 && r.rs_u40_ok === false)) isT2 = true;
        } else {
          if (r.rs_u40_ok !== false) isT1 = true; else isT2 = true;
        }
        if (!isT1 && !isT2) return;
        let c = candMap.get(r.code);
        if (!c) { c = { row: r, t1: [], t2: [] }; candMap.set(r.code, c); }
        if (isT1 && !c.t1.includes(g.key)) c.t1.push(g.key);
        if (isT2 && !c.t2.includes(g.key)) c.t2.push(g.key);
      });
    });
    const newT1 = [], newT2 = [];
    candMap.forEach((c) => {
      const tier = c.t1.length ? 1 : 2, strats = tier === 1 ? c.t1 : c.t2;
      const copy = { ...c.row, group: '精选Top30', zg_tier: tier, zg_clean: tier === 1, zg_strats: strats, zg_buy_hint: c.row.zg_buy_hint || buyHintOf(strats[0]) };
      const item = { row: copy, rk: rankKeyOf(copy, strats.length), origIdx: 1e9 };
      if (tier === 1) newT1.push(item); else newT2.push(item);
    });
    const cmpItem = (a, b) => (b.rk - a.rk) || (a.origIdx - b.origIdx) || String(a.row.code || '').localeCompare(String(b.row.code || ''));
    const allT1 = newT1.length ? [...origT1, ...newT1].sort(cmpItem) : origT1;
    const pickedT1 = allT1.slice(0, cap);
    let pickedT2 = [];
    if (pickedT1.length < 15) {
      const allT2 = [...origT2, ...newT2].sort(cmpItem);
      const isStrong = (it) => { const si = scoreInfo(it.row, S); return ['S', 'A', 'B'].includes(si.grade) || (si.score != null && si.score >= 60); };
      const strong = allT2.filter(isStrong), rest = allT2.filter((it) => !isStrong(it));
      const takeStrong = strong.slice(0, Math.max(0, Math.min(20, cap) - pickedT1.length));
      const needMore = Math.max(0, 15 - (pickedT1.length + takeStrong.length));
      pickedT2 = [...takeStrong, ...rest.slice(0, needMore)].slice(0, Math.max(0, cap - pickedT1.length));
    }
    const rows = [...pickedT1, ...pickedT2].slice(0, cap).map((it, i) => ({ ...it.row, zg_rank: i + 1 }));
    return { rows, tier1: pickedT1.length, tier2: pickedT2.length, custom: true, selected, defaults, cap };
  };

  const passFilter = (r) => {
    const g = S.group || '', gf = gfOf(g), pools = new Set(gf.pools), bd = boardOf(r.code6);
    if (!bd || !pools.has(bd) || (!pools.has('st') && isST(r.name))) return false;
    if (ZG_CLEAN_GROUPS.has(g) && gf.zgClean !== false && r.zg_clean === false) return false;
    if (S.mode !== 'pc' && gf.pcOnly) {
      const pch = pcHitForRow(r, S);
      if (!pch || !pch.tier) return false;
    }
    if (g && S.mode !== 'pc') {
      const m = maOf(g);
      if (m.kdjOn && (r.j == null || !(Number(r.j) < m.jMax))) return false;
      if (m.maOn) {
        const sp = r.spark || {}, lastOf = (k) => { const a = sp[k] || []; return a.length ? a[a.length - 1] : null; };
        const c = lastOf('close'), w = lastOf('white'), y = lastOf('yellow');
        if (w == null || y == null || !(Number(w) >= Number(y) * m.shortOverLong)) return false;
        if (c == null || y == null || !(Number(c) >= Number(y) * m.closeOverLong)) return false;
      }
    }
    if (gf.ntype && gf.ntype.on && r.defense && r.defense.ntype_broken) return false;
    if (gf.mlGrades.length && !gf.mlGrades.includes(r.mainline && (r.mainline.g || r.mainline.grade))) return false;
    if (gf.mlNoC && r.mainline && (r.mainline.c || (r.mainline.g || r.mainline.grade) === 'C')) return false;
    if (gf.mlRole && !['leader', 'core'].includes(r.role && (r.role.k || r.role.key))) return false;
    if (gf.grades.length && !gf.grades.includes(scoreInfo(r, S).grade)) return false;
    if (g === '单针' && P.pin.on) {
      const p = r.pin;
      if (!p || p.long == null || p.short == null || !(Number(p.long) >= P.pin.longMin) || !(Number(p.short) <= P.pin.shortMax)) return false;
    }
    const selBoards = (P.boards || []).filter((x) => x && x.on !== false && (x.code || x.name));
    const boardOn = gf.boardOn && selBoards.length > 0;
    if (boardOn) {
      const bm = ((S.data || {}).board_map || {})[r.code6] || {};
      const codes = new Set([...(bm.ind_codes || []), ...(bm.ind3_codes || []), ...(bm.con_codes || [])]);
      const names = new Set([...(bm.ind || []), ...(bm.ind3 || []), ...(bm.con || [])]);
      if (!selBoards.some((x) => (x.code ? codes.has(x.code) : names.has(x.name)))) return false;
    }
    return true;
  };

  const mcapOk = (r) => {
    const lo = S.mcap.min === '' ? null : Number(S.mcap.min), hi = S.mcap.max === '' ? null : Number(S.mcap.max);
    if (lo === null && hi === null) return true;
    const v = r.mcap_yi;
    if (v == null || isNaN(v)) return false;
    return (lo === null || Number(v) >= lo) && (hi === null || Number(v) <= hi);
  };

  const queryOk = (r) => {
    const q = String(S.query || '').trim().toLowerCase();
    if (!q) return true;
    const bm = ((S.data || {}).board_map || {})[r.code6] || {};
    return [r.code, r.code6, r.name, typeof r.sector === 'string' ? r.sector : (r.sector && r.sector.name),
      r.concept && r.concept.n, ...(bm.ind || []), ...(bm.ind3 || []), ...(bm.con || [])].some((x) => x && String(x).toLowerCase().includes(q));
  };

  const activeFilterItems = () => {
    const out = [], g = S.group || '', gf = gfOf(g), isPc = S.mode === 'pc', mAct = maOf(g), add = (key, label) => out.push({ key, label });
    if (!isPc && g === '精选Top30' && isTop30Custom()) {
      const sel = top30SelectedStrats(), def = top30DefaultStrats();
      const missing = def.filter((k) => !sel.includes(k)), added = sel.filter((k) => !def.includes(k));
      const txt = !sel.length ? '未选' : (missing.length === 1 && !added.length ? `不含${missing[0]}` : `${sel.length}项(${sel.slice(0, 3).join('/')}${sel.length > 3 ? '…' : ''})`);
      add('top30strats', `精选策略: ${txt}`);
    }
    if (isPc && isFinite(Number(S.pcMinScore)) && Number(S.pcMinScore) !== 70) add('pcmin', `匹配度: ≥${S.pcMinScore}%`);
    if (isPc && S.pcExcludeDirty === false) add('pcdirty', '含脏图');
    if ((gf.pools || []).length !== POOLS.length) add('pool', `股票池: ${gf.pools.length ? gf.pools.map((k) => (POOLS.find((p) => p.key === k) || {}).short || k).join('') : '无'}`);
    if (S.mcap.min !== '' || S.mcap.max !== '') add('mcap', `市值: ${mcapLabel(S.mcap)}`);
    if (isMlActive(gf)) add('mainline', `主线: ${mlSummary(gf)}`);
    if (gf.grades.length) add('grade', `等级: ${gf.grades.join('/')}`);
    const onBoards = (P.boards || []).filter((x) => x.on !== false);
    if (gf.boardOn && onBoards.length) add('board', `自选板块: ${onBoards.length}项`);
    if (!isPc && ZG_CLEAN_GROUPS.has(g) && gf.zgClean !== false) add('zgclean', '精纯公式');
    if (!isPc && gf.pcOnly) add('pconly', '✦ 完美图');
    if (!isPc) {
      const selArr = P.sigs && P.sigs[g], allSigs = ((S.data || {}).group_sigs || {})[g] || [];
      if (Array.isArray(selArr) && allSigs.length > 1 && selArr.length < allSigs.length) add('sig', `类型: ${selArr.length}/${allSigs.length}`);
      if (gf.ntype && gf.ntype.on) add('ntype', 'N型剔破');
      if (mAct.kdjOn) add('kdj', `KDJ J<${mAct.jMax}`);
      if (mAct.maOn) add('ma', `均线 ${mAct.shortOverLong === mAct.closeOverLong ? `≥${mAct.shortOverLong}` : `${mAct.shortOverLong}/${mAct.closeOverLong}`}`);
      if (g === '单针' && P.pin.on) add('pin', `长短期 ≥${P.pin.longMin}/≤${P.pin.shortMax}`);
    }
    if (String(S.query || '').trim()) add('search', `搜索: ${String(S.query).trim()}`);
    return out;
  };

  const computeView = () => {
    if (S.mode === 'pc') {
      const rawRows = S.pcMappedRows || [];
      S.view = sortRows(rawRows.filter((r) => passFilter(r) && mcapOk(r) && queryOk(r)), S);
      return;
    }
    const g = groupOf(S.group) || { key: S.group, rows: [] }, watchOn = S.group === '龙头回调' && S.showLpWatch;
    const rawRows = watchOn ? (((S.data || {}).leader_pullback_watch || {}).rows || []) : (S.group === '精选Top30' ? resolveTop30Meta().rows : (g.rows || []));
    S.view = sortRows(rawRows.filter((r) => (watchOn || sigOn(g.key, r.sig)) && passFilter(r) && mcapOk(r) && queryOk(r)), S);
  };

  return { P, maOf, gfOf, setGf, syncActiveGroup, applyPrefs, pickPrefs, groupOf, top30StrategyOptions, top30DefaultStrats, top30SelectedStrats, isTop30Custom, resolveTop30Meta, activeFilterItems, computeView };
}
