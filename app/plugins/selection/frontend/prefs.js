// 选股卡偏好状态、过滤与视图排序计算
import { POOLS } from './css.js';
import { isNum, boardOf, isST, sortVal } from './cells.js';

const MA_DEFAULTS = { kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 };
const PREF_KEYS = ['pools', 'ma', 'pin', 'boards', 'boardOn', 'sigs', 'inds', 'cons', 'hot',
  'maBy', 'ntype', 'liveGroups', 'mcap'];

const maDefaultJ = (g) => (g === '周B1' ? 0 : 13);
const maUpgradeJ = (v, g) => (g === '周B1' && Math.abs(Number(v) - 13) < 1e-9 ? 0 : Number(v));
const maUpgrade = (v, oldDefault) => (Math.abs(Number(v) - oldDefault) < 1e-9 ? 0.995 : Number(v));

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
    pin: { on: false, longMin: 70, shortMax: 35 },
    boards: [], boardOn: false, sigs: {}, inds: [], cons: [], hot: { on: false },
    mcap: null,
  };

  const maOf = (g) => maNorm((P.maBy || {})[g] || (g === 'B1' ? P.ma : null), true, g);

  const applyPrefs = (s) => {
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
        longMin: isNum(s.pin.longMin) ? Number(s.pin.longMin) : 70,
        shortMax: isNum(s.pin.shortMax) ? Number(s.pin.shortMax) : 35,
      };
    }
    if (s.hot && typeof s.hot === 'object') P.hot = { on: !!s.hot.on };
    if (s.mcap && typeof s.mcap === 'object') {
      const n = (v) => (v === '' || v == null || !isNum(v) ? '' : Number(v));
      P.mcap = { min: n(s.mcap.min), max: n(s.mcap.max) };
    }
    if (Array.isArray(s.boards)) {
      P.boards = s.boards.filter((x) => x && (x.code || x.name)).map((x) => ({
        code: String(x.code || ''), name: String(x.name || x.code || ''), on: x.on !== false,
      }));
    }
    if (s.boardOn !== undefined) P.boardOn = !!s.boardOn;
    if (s.sigs && typeof s.sigs === 'object' && !Array.isArray(s.sigs)) {
      const out = {};
      Object.keys(s.sigs).forEach((k) => {
        const v = s.sigs[k];
        if (Array.isArray(v)) out[k] = v.filter((x) => typeof x === 'string');
      });
      P.sigs = out;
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

  const hotSet = () => {
    if (S.hotSet) return S.hotSet;
    const list = ((S.data && S.data.hot_concepts) || {}).stocks || [];
    S.hotSet = new Set(list);
    return S.hotSet;
  };

  const passFilter = (r) => {
    const pools = new Set(P.pools);
    const bd = boardOf(r.code6);
    if (!bd || !pools.has(bd)) return false;
    if (!pools.has('st') && isST(r.name)) return false;
    const g = S.group || '';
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
    if (g === '单针' && P.pin.on) {
      const p = r.pin;
      if (!p || p.long == null || p.short == null) return false;
      if (!(Number(p.long) >= P.pin.longMin)) return false;
      if (!(Number(p.short) <= P.pin.shortMax)) return false;
    }
    const bm = ((S.data || {}).board_map || {})[r.code6] || {};
    const selBoards = (P.boards || []).filter((x) => x && x.on !== false && (x.code || x.name));
    const boardOn = P.boardOn && selBoards.length > 0;
    const hotOn = !!(P.hot && P.hot.on);
    if (boardOn || hotOn) {
      let hit = false;
      if (boardOn) {
        const codes = new Set([].concat(bm.ind_codes || [], bm.ind3_codes || [], bm.con_codes || []));
        const names = new Set([].concat(bm.ind || [], bm.ind3 || [], bm.con || []));
        hit = selBoards.some((x) => (x.code ? codes.has(x.code) : names.has(x.name)));
      }
      if (!hit && hotOn) hit = hotSet().has(r.code6);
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

  const groupOf = (key) => {
    const gs = (S.data && S.data.groups) || [];
    return gs.find((x) => x.key === key) || null;
  };

  const computeView = () => {
    const g = groupOf(S.group) || { key: S.group, rows: [] };
    let out = (g.rows || []).filter((r) => sigOn(g.key, r.sig) && passFilter(r) && mcapOk(r));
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

  return { P, maOf, applyPrefs, pickPrefs, groupOf, computeView };
}
