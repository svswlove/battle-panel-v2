// 选股卡偏好状态、过滤与视图排序计算（热门板块已正式退役，保留 hot:{on:false} 仅作后端 schema 兼容）
import { POOLS, LIVE_GROUPS } from './css.js';
import { isNum, boardOf, isST, sortVal, scoreInfo } from './cells.js';
import { pcHitForRow } from './perfect_chart.js';

export const MA_DEFAULTS = { kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 };
export const ZG_CLEAN_GROUPS = new Set(['B1', 'B2', 'B3', '单针', '砖形图']);
export const ML_FILTER_OPTS = [
  { key: 'off', label: '全部', tip: '不过滤主线或个股角色' },
  { key: 'sa', label: 'S/A主线', tip: '只看所属最强活跃主线为 S 或 A 级的标的' },
  { key: 'noc', label: '剔C走坏', tip: '剔除归属走坏出池（C级）主线的标的' },
  { key: 'lc', label: '龙/军', tip: '只看具有「龙」或「军」角色的个股' },
];

const PREF_KEYS = ['pools', 'ma', 'pin', 'boards', 'boardOn', 'sigs', 'inds', 'cons', 'hot',
  'maBy', 'ntype', 'liveGroups', 'mcap', 'mainline', 'zgClean'];

export const maDefaultJ = (g) => (g === '周B1' ? 0 : 13);
const maUpgradeJ = (v, g) => (g === '周B1' && Math.abs(Number(v) - 13) < 1e-9 ? 0 : Number(v));
const maUpgrade = (v, oldDefault) => (Math.abs(Number(v) - oldDefault) < 1e-9 ? 0.995 : Number(v));

export function normMcap(raw) {
  if (!raw || typeof raw !== 'object') return { min: '', max: '' };
  const parse = (v) => (v === '' || v == null || !isNum(v) ? '' : Number(v));
  let lo = parse(raw.min);
  let hi = parse(raw.max);
  if (hi !== '' && hi <= 0) hi = '';
  if (lo !== '' && lo <= 0) lo = '';
  return { min: lo, max: hi };
}

export function mcapLabel(mcap) {
  const lo = mcap && mcap.min !== '' && mcap.min != null ? String(mcap.min) : '';
  const hi = mcap && mcap.max !== '' && mcap.max != null ? String(mcap.max) : '';
  if (lo && hi) return lo + '–' + hi + '亿';
  if (lo) return '≥' + lo + '亿';
  if (hi) return '≤' + hi + '亿';
  return '不限';
}

function maNorm(m, legacyMerge, g) {
  const out = Object.assign({}, MA_DEFAULTS, { jMax: maDefaultJ(g) });
  if (!m || typeof m !== 'object') return out;
  if (legacyMerge && typeof m.on === 'boolean') { out.kdjOn = m.on; out.maOn = m.on; }
  if (typeof m.kdjOn === 'boolean') out.kdjOn = m.kdjOn;
  if (typeof m.maOn === 'boolean') out.maOn = m.maOn;
  if (isNum(m.jMax)) out.jMax = maUpgradeJ(m.jMax, g);
  if (isNum(m.shortOverLong)) out.shortOverLong = maUpgrade(m.shortOverLong, 0.99);
  if (isNum(m.closeOverLong)) out.closeOverLong = maUpgrade(m.closeOverLong, 0.97);
  return out;
}

export function createPrefsAndFilter(S) {
  const P = {
    pools: POOLS.map((p) => p.key),
    ma: { on: false, kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 },
    maBy: {},
    ntype: { on: false },
    pin: { on: false, longMin: 80, shortMax: 30 },
    boards: [], boardOn: false, sigs: {}, inds: [], cons: [], hot: { on: false },
    mcap: null,
    mainline: 'off',
    zgClean: true,
  };

  const maOf = (g) => maNorm((P.maBy || {})[g] || (g === 'B1' ? P.ma : null), true, g);

  const applyPrefs = (s) => {
    P.hot = { on: false };
    if (!s || typeof s !== 'object') return;
    if (Array.isArray(s.pools)) P.pools = s.pools.filter((k) => POOLS.some((p) => p.key === k));
    if (s.ma && typeof s.ma === 'object') {
      P.ma = maNorm(s.ma, true, 'B1');
      P.ma.zhuOn = !!s.ma.zhuOn;
    }
    if (s.maBy && typeof s.maBy === 'object') {
      const out = {};
      Object.keys(s.maBy).forEach((k) => {
        const m = s.maBy[k];
        if (m && typeof m === 'object') out[k] = maNorm(m, true, k);
      });
      P.maBy = out;
    }
    if (s.ma && typeof s.ma === 'object' && s.ma.zhuOn && !P.maBy['砖形图']) {
      P.maBy['砖形图'] = Object.assign({}, maNorm(s.ma, false, '砖形图'), { kdjOn: true, maOn: true });
    }
    if (s.ma && typeof s.ma === 'object' && !P.maBy['B1']) P.maBy['B1'] = maNorm(s.ma, true, 'B1');
    if (s.ntype && typeof s.ntype === 'object') P.ntype = { on: !!s.ntype.on };
    if (Array.isArray(s.inds)) P.inds = s.inds.filter((x) => typeof x === 'string');
    if (Array.isArray(s.cons)) P.cons = s.cons.filter((x) => typeof x === 'string');
    if (s.pin && typeof s.pin === 'object') {
      P.pin = {
        on: !!s.pin.on,
        longMin: isNum(s.pin.longMin) ? Number(s.pin.longMin) : 80,
        shortMax: isNum(s.pin.shortMax) ? Number(s.pin.shortMax) : 30,
      };
    }
    if (s.mcap && typeof s.mcap === 'object') {
      P.mcap = normMcap(s.mcap);
    }
    if (Array.isArray(s.boards)) {
      P.boards = s.boards.filter((x) => x && (x.code || x.name)).map((x) => ({
        code: String(x.code || ''), name: String(x.name || x.code || ''), on: x.on !== false,
      }));
    }
    if (s.boardOn !== undefined) P.boardOn = !!s.boardOn;
    if (s.mainline === 'off' || s.mainline === 'sa' || s.mainline === 'noc' || s.mainline === 'lc') {
      P.mainline = s.mainline;
    }
    if (typeof s.zgClean === 'boolean') P.zgClean = s.zgClean;
    if (s.sigs && typeof s.sigs === 'object' && !Array.isArray(s.sigs)) {
      const out = {};
      Object.keys(s.sigs).forEach((k) => {
        const v = s.sigs[k];
        if (Array.isArray(v)) out[k] = v.filter((x) => typeof x === 'string');
      });
      P.sigs = out;
    }
    if (Array.isArray(s.liveGroups)) {
      const keep = s.liveGroups.filter((x) => LIVE_GROUPS.indexOf(x) >= 0);
      if (keep.length) S.liveScope = keep;
    }
  };

  const pickPrefs = (s) => {
    const out = {};
    PREF_KEYS.forEach((k) => { out[k] = s && s[k] !== undefined ? s[k] : null; });
    return out;
  };

  const sigOn = (key, sig) => {
    const arr = P.sigs && P.sigs[key];
    return !Array.isArray(arr) || arr.indexOf(sig) >= 0;
  };

  const passFilter = (r) => {
    const pools = new Set(P.pools);
    const bd = boardOf(r.code6);
    if (!bd || !pools.has(bd)) return false;
    if (!pools.has('st') && isST(r.name)) return false;
    const g = S.group || '';
    if (ZG_CLEAN_GROUPS.has(g) && P.zgClean !== false && r.zg_clean === false) return false;
    if (g) {
      const m = maOf(g);
      if (m.kdjOn || m.maOn) {
        const sp = r.spark || {};
        const lastOf = (k) => { const a = sp[k] || []; return a.length ? a[a.length - 1] : null; };
        if (m.kdjOn && (r.j == null || !(Number(r.j) < m.jMax))) return false;
        if (m.maOn) {
          const c = lastOf('close'), w = lastOf('white'), y = lastOf('yellow');
          if (w == null || y == null || !(Number(w) >= Number(y) * m.shortOverLong)) return false;
          if (c == null || y == null || !(Number(c) >= Number(y) * m.closeOverLong)) return false;
        }
      }
    }
    if (P.ntype && P.ntype.on && r.defense && r.defense.ntype_broken) return false;
    if (P.mainline === 'sa') {
      const mg = r.mainline && (r.mainline.g || r.mainline.grade);
      if (mg !== 'S' && mg !== 'A') return false;
    } else if (P.mainline === 'noc') {
      const ml = r.mainline;
      if (ml && (ml.c || (ml.g || ml.grade) === 'C')) return false;
    } else if (P.mainline === 'lc') {
      const rk = r.role && (r.role.k || r.role.key);
      if (rk !== 'leader' && rk !== 'core') return false;
    }
    if (S.gradeFilter) {
      const sc = scoreInfo(r, S);
      if (sc.grade !== S.gradeFilter) return false;
    }
    if (S.pcOnly) {
      const pc = pcHitForRow(r, S);
      if (!pc || !pc.tier) return false;
    }
    if (g === '单针' && P.pin.on) {
      const p = r.pin;
      if (!p || p.long == null || p.short == null) return false;
      if (!(Number(p.long) >= P.pin.longMin)) return false;
      if (!(Number(p.short) <= P.pin.shortMax)) return false;
    }
    const bm = ((S.data || {}).board_map || {})[r.code6] || {};
    const selBoards = (P.boards || []).filter((x) => x && x.on !== false && (x.code || x.name));
    const boardOn = P.boardOn && selBoards.length > 0;
    if (boardOn) {
      const codes = new Set([].concat(bm.ind_codes || [], bm.ind3_codes || [], bm.con_codes || []));
      const names = new Set([].concat(bm.ind || [], bm.ind3 || [], bm.con || []));
      const hit = selBoards.some((x) => (x.code ? codes.has(x.code) : names.has(x.name)));
      if (!hit) return false;
    }
    return true;
  };

  const mcapOk = (r) => {
    const lo = S.mcap.min === '' ? null : Number(S.mcap.min);
    const hi = S.mcap.max === '' ? null : Number(S.mcap.max);
    if (lo === null && hi === null) return true;
    const v = r.mcap_yi;
    if (v == null || isNaN(v)) return false;
    return (lo === null || Number(v) >= lo) && (hi === null || Number(v) <= hi);
  };

  const queryOk = (r) => {
    const q = String(S.query || '').trim().toLowerCase();
    if (!q) return true;
    const hay = [
      r.code, r.code6, r.name,
      typeof r.sector === 'string' ? r.sector : (r.sector && r.sector.name),
      r.concept && r.concept.n,
    ];
    const bm = ((S.data || {}).board_map || {})[r.code6];
    if (bm) hay.push.apply(hay, [].concat(bm.ind || [], bm.ind3 || [], bm.con || []));
    return hay.some((x) => x && String(x).toLowerCase().indexOf(q) >= 0);
  };

  const groupOf = (key) => {
    const gs = (S.data && S.data.groups) || [];
    return gs.find((x) => x.key === key) || null;
  };

  const activeFilterItems = () => {
    const out = [];
    if ((P.pools || []).length !== POOLS.length) {
      const txt = P.pools.length
        ? P.pools.map((k) => (POOLS.find((p) => p.key === k) || {}).short || k).join('')
        : '无';
      out.push({ key: 'pool', label: '股票池: ' + txt });
    }
    if (S.mcap.min !== '' || S.mcap.max !== '') {
      out.push({ key: 'mcap', label: '市值: ' + mcapLabel(S.mcap) });
    }
    if (P.mainline && P.mainline !== 'off') {
      const mo = ML_FILTER_OPTS.find((x) => x.key === P.mainline);
      out.push({ key: 'mainline', label: '主线: ' + (mo ? mo.label : P.mainline) });
    }
    if (S.gradeFilter) {
      out.push({ key: 'grade', label: '等级: ' + S.gradeFilter });
    }
    if (S.pcOnly) {
      out.push({ key: 'pconly', label: '✦ 仅看完美图' });
    }
    const onBoards = (P.boards || []).filter((x) => x.on !== false);
    if (P.boardOn && onBoards.length) {
      out.push({ key: 'board', label: '自选板块: ' + onBoards.length + '项' });
    }
    const g = S.group || '';
    if (ZG_CLEAN_GROUPS.has(g) && P.zgClean !== false) {
      out.push({ key: 'zgclean', label: '精纯公式' });
    }
    const selArr = P.sigs && P.sigs[g];
    const allSigs = ((S.data || {}).group_sigs || {})[g] || [];
    if (Array.isArray(selArr) && allSigs.length > 1 && selArr.length < allSigs.length) {
      out.push({ key: 'sig', label: '类型: ' + selArr.length + '/' + allSigs.length });
    }
    if (P.ntype && P.ntype.on) out.push({ key: 'ntype', label: 'N型剔破' });
    const mAct = maOf(g);
    if (mAct.kdjOn) out.push({ key: 'kdj', label: 'KDJ J<' + mAct.jMax });
    if (mAct.maOn) {
      const rStr = mAct.shortOverLong === mAct.closeOverLong
        ? ('≥' + mAct.shortOverLong) : (mAct.shortOverLong + '/' + mAct.closeOverLong);
      out.push({ key: 'ma', label: '均线 ' + rStr });
    }
    if (g === '单针' && P.pin.on) {
      out.push({ key: 'pin', label: '长短期 ≥' + P.pin.longMin + '/≤' + P.pin.shortMax });
    }
    if (String(S.query || '').trim()) {
      out.push({ key: 'search', label: '搜索: ' + String(S.query).trim() });
    }
    return out;
  };

  const computeView = () => {
    const g = groupOf(S.group) || { key: S.group, rows: [] };
    const watchOn = S.group === '龙头回调' && S.showLpWatch;
    const rawRows = watchOn ? (((S.data || {}).leader_pullback_watch || {}).rows || []) : (g.rows || []);
    let out = rawRows.filter((r) => (watchOn || sigOn(g.key, r.sig)) && passFilter(r) && mcapOk(r) && queryOk(r));
    const k = S.sort.key;
    if (k) {
      const dir = S.sort.dir;
      out = out.slice().sort((a, b) => {
        const va = sortVal(a, k, S), vb = sortVal(b, k, S);
        const na = va == null || va === '' || isNaN(va);
        const nb = vb == null || vb === '' || isNaN(vb);
        if (na && nb) return 0;
        if (na) return 1;
        if (nb) return -1;
        return (va < vb ? 1 : (va > vb ? -1 : 0)) * dir;
      });
    }
    S.view = out;
  };

  return { P, maOf, applyPrefs, pickPrefs, groupOf, activeFilterItems, computeView };
}
