// 选股卡偏好状态、过滤与视图排序计算
import { POOLS, LIVE_GROUPS } from './css.js';
import { isNum, boardOf, isST, sortRows, scoreInfo } from './cells.js';
import { pcHitForRow } from './perfect_chart.js';

export const MA_DEFAULTS = { kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 };
export const ZG_CLEAN_GROUPS = new Set(['B1', 'B2', 'B3', '单针', '砖形图']);
export const ML_FILTER_OPTS = [
  { key: 'off', label: '全部', tip: '不过滤主线或个股角色' },
  { key: 'sa', label: 'S/A主线', tip: '只看所属最强活跃主线为 S 或 A 级的标的' },
  { key: 'noc', label: '剔C走坏', tip: '剔除归属走坏出池（C级）主线的标的' },
  { key: 'lc', label: '龙/军', tip: '只看具有「龙」或「军」角色的个股' },
];
const PREF_KEYS = ['pools', 'ma', 'pin', 'boards', 'boardOn', 'sigs', 'inds', 'cons', 'hot', 'maBy', 'ntype', 'liveGroups', 'mcap', 'mainline', 'zgClean'];

export const maDefaultJ = (g) => (g === '周B1' ? 0 : 13);
const maUpgrade = (v, oldDefault) => (Math.abs(Number(v) - oldDefault) < 1e-9 ? 0.995 : Number(v));

export function normMcap(raw) {
  if (!raw || typeof raw !== 'object') return { min: '', max: '' };
  const p = (v) => (v === '' || v == null || !isNum(v) || Number(v) <= 0 ? '' : Number(v));
  return { min: p(raw.min), max: p(raw.max) };
}

export function mcapLabel(mcap) {
  const lo = mcap && mcap.min !== '' && mcap.min != null ? String(mcap.min) : '';
  const hi = mcap && mcap.max !== '' && mcap.max != null ? String(mcap.max) : '';
  if (lo && hi) return `${lo}–${hi}亿`;
  return lo ? `≥${lo}亿` : (hi ? `≤${hi}亿` : '不限');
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
    pools: POOLS.map((p) => p.key),
    ma: { on: false, ...MA_DEFAULTS }, maBy: {}, ntype: { on: false },
    pin: { on: false, longMin: 80, shortMax: 30 },
    boards: [], boardOn: false, sigs: {}, inds: [], cons: [], hot: { on: false },
    mcap: null, mainline: 'off', zgClean: true,
  };

  const maOf = (g) => maNorm((P.maBy || {})[g] || (g === 'B1' ? P.ma : null), true, g);

  const applyPrefs = (s) => {
    P.hot = { on: false };
    if (!s || typeof s !== 'object') return;
    if (Array.isArray(s.pools)) P.pools = s.pools.filter((k) => POOLS.some((p) => p.key === k));
    if (s.ma && typeof s.ma === 'object') { P.ma = maNorm(s.ma, true, 'B1'); P.ma.zhuOn = !!s.ma.zhuOn; }
    if (s.maBy && typeof s.maBy === 'object') {
      P.maBy = Object.fromEntries(Object.entries(s.maBy).filter(([, m]) => m && typeof m === 'object').map(([k, m]) => [k, maNorm(m, true, k)]));
    }
    if (s.ma && typeof s.ma === 'object' && s.ma.zhuOn && !P.maBy['砖形图']) P.maBy['砖形图'] = { ...maNorm(s.ma, false, '砖形图'), kdjOn: true, maOn: true };
    if (s.ma && typeof s.ma === 'object' && !P.maBy.B1) P.maBy.B1 = maNorm(s.ma, true, 'B1');
    if (s.ntype && typeof s.ntype === 'object') P.ntype = { on: !!s.ntype.on };
    if (Array.isArray(s.inds)) P.inds = s.inds.filter((x) => typeof x === 'string');
    if (Array.isArray(s.cons)) P.cons = s.cons.filter((x) => typeof x === 'string');
    if (s.pin && typeof s.pin === 'object') {
      P.pin = { on: !!s.pin.on, longMin: isNum(s.pin.longMin) ? Number(s.pin.longMin) : 80, shortMax: isNum(s.pin.shortMax) ? Number(s.pin.shortMax) : 30 };
    }
    if (s.mcap && typeof s.mcap === 'object') P.mcap = normMcap(s.mcap);
    if (Array.isArray(s.boards)) {
      P.boards = s.boards.filter((x) => x && (x.code || x.name)).map((x) => ({ code: String(x.code || ''), name: String(x.name || x.code || ''), on: x.on !== false }));
    }
    if (s.boardOn !== undefined) P.boardOn = !!s.boardOn;
    if (['off', 'sa', 'noc', 'lc'].includes(s.mainline)) P.mainline = s.mainline;
    if (typeof s.zgClean === 'boolean') P.zgClean = s.zgClean;
    if (s.sigs && typeof s.sigs === 'object' && !Array.isArray(s.sigs)) {
      P.sigs = Object.fromEntries(Object.entries(s.sigs).filter(([, v]) => Array.isArray(v)).map(([k, v]) => [k, v.filter((x) => typeof x === 'string')]));
    }
    if (Array.isArray(s.liveGroups)) {
      const keep = s.liveGroups.filter((x) => LIVE_GROUPS.includes(x));
      if (keep.length) S.liveScope = keep;
    }
  };

  const pickPrefs = (s) => Object.fromEntries(PREF_KEYS.map((k) => [k, s && s[k] !== undefined ? s[k] : null]));
  const sigOn = (key, sig) => { const arr = P.sigs && P.sigs[key]; return !Array.isArray(arr) || arr.includes(sig); };
  const groupOf = (key) => ((S.data && S.data.groups) || []).find((x) => x.key === key) || null;

  const passFilter = (r) => {
    const pools = new Set(P.pools), bd = boardOf(r.code6);
    if (!bd || !pools.has(bd) || (!pools.has('st') && isST(r.name))) return false;
    const g = S.group || '';
    if (ZG_CLEAN_GROUPS.has(g) && P.zgClean !== false && r.zg_clean === false) return false;
    if (g) {
      const m = maOf(g);
      if (m.kdjOn && (r.j == null || !(Number(r.j) < m.jMax))) return false;
      if (m.maOn) {
        const sp = r.spark || {}, lastOf = (k) => { const a = sp[k] || []; return a.length ? a[a.length - 1] : null; };
        const c = lastOf('close'), w = lastOf('white'), y = lastOf('yellow');
        if (w == null || y == null || !(Number(w) >= Number(y) * m.shortOverLong)) return false;
        if (c == null || y == null || !(Number(c) >= Number(y) * m.closeOverLong)) return false;
      }
    }
    if (P.ntype && P.ntype.on && r.defense && r.defense.ntype_broken) return false;
    if (P.mainline === 'sa' && !['S', 'A'].includes(r.mainline && (r.mainline.g || r.mainline.grade))) return false;
    if (P.mainline === 'noc' && r.mainline && (r.mainline.c || (r.mainline.g || r.mainline.grade) === 'C')) return false;
    if (P.mainline === 'lc' && !['leader', 'core'].includes(r.role && (r.role.k || r.role.key))) return false;
    if (S.gradeFilter && scoreInfo(r, S).grade !== S.gradeFilter) return false;
    if (S.pcOnly) { const pc = pcHitForRow(r, S); if (!pc || !pc.tier) return false; }
    if (g === '单针' && P.pin.on) {
      const p = r.pin;
      if (!p || p.long == null || p.short == null || !(Number(p.long) >= P.pin.longMin) || !(Number(p.short) <= P.pin.shortMax)) return false;
    }
    const selBoards = (P.boards || []).filter((x) => x && x.on !== false && (x.code || x.name));
    const boardOn = P.boardOn && selBoards.length > 0;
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
    const hay = [r.code, r.code6, r.name, typeof r.sector === 'string' ? r.sector : (r.sector && r.sector.name),
      r.concept && r.concept.n, ...(bm.ind || []), ...(bm.ind3 || []), ...(bm.con || [])];
    return hay.some((x) => x && String(x).toLowerCase().includes(q));
  };

  const activeFilterItems = () => {
    const out = [], g = S.group || '', mAct = maOf(g);
    if ((P.pools || []).length !== POOLS.length) {
      const txt = P.pools.length ? P.pools.map((k) => (POOLS.find((p) => p.key === k) || {}).short || k).join('') : '无';
      out.push({ key: 'pool', label: `股票池: ${txt}` });
    }
    if (S.mcap.min !== '' || S.mcap.max !== '') out.push({ key: 'mcap', label: `市值: ${mcapLabel(S.mcap)}` });
    if (P.mainline && P.mainline !== 'off') {
      const mo = ML_FILTER_OPTS.find((x) => x.key === P.mainline);
      out.push({ key: 'mainline', label: `主线: ${mo ? mo.label : P.mainline}` });
    }
    if (S.gradeFilter) out.push({ key: 'grade', label: `等级: ${S.gradeFilter}` });
    if (S.pcOnly) out.push({ key: 'pconly', label: '✦ 仅看完美图' });
    const onBoards = (P.boards || []).filter((x) => x.on !== false);
    if (P.boardOn && onBoards.length) out.push({ key: 'board', label: `自选板块: ${onBoards.length}项` });
    if (ZG_CLEAN_GROUPS.has(g) && P.zgClean !== false) out.push({ key: 'zgclean', label: '精纯公式' });
    const selArr = P.sigs && P.sigs[g], allSigs = ((S.data || {}).group_sigs || {})[g] || [];
    if (Array.isArray(selArr) && allSigs.length > 1 && selArr.length < allSigs.length) out.push({ key: 'sig', label: `类型: ${selArr.length}/${allSigs.length}` });
    if (P.ntype && P.ntype.on) out.push({ key: 'ntype', label: 'N型剔破' });
    if (mAct.kdjOn) out.push({ key: 'kdj', label: `KDJ J<${mAct.jMax}` });
    if (mAct.maOn) out.push({ key: 'ma', label: `均线 ${mAct.shortOverLong === mAct.closeOverLong ? `≥${mAct.shortOverLong}` : `${mAct.shortOverLong}/${mAct.closeOverLong}`}` });
    if (g === '单针' && P.pin.on) out.push({ key: 'pin', label: `长短期 ≥${P.pin.longMin}/≤${P.pin.shortMax}` });
    if (String(S.query || '').trim()) out.push({ key: 'search', label: `搜索: ${String(S.query).trim()}` });
    return out;
  };

  const computeView = () => {
    const g = groupOf(S.group) || { key: S.group, rows: [] };
    const watchOn = S.group === '龙头回调' && S.showLpWatch;
    const rawRows = watchOn ? (((S.data || {}).leader_pullback_watch || {}).rows || []) : (g.rows || []);
    S.view = sortRows(rawRows.filter((r) => (watchOn || sigOn(g.key, r.sig)) && passFilter(r) && mcapOk(r) && queryOk(r)), S);
  };

  return { P, maOf, applyPrefs, pickPrefs, groupOf, activeFilterItems, computeView };
}
