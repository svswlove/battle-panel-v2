// 板块卡片 · 计算层（纯函数，零 DOM，与 8002 口径一致）

export const LEVEL_KEY = { L2: 'l2', L3: 'l3', CONCEPT: 'concept', INDEX: 'index' };
export const LEVEL_NAME = { L2: '二级行业', L3: '三级行业', CONCEPT: '概念板块', INDEX: '各大指数' };
export const TOP_PCT = 0.10;
export const TOP_MIN = 10;
export const TOP_MAX = 30;
export const REIN_N = 3;
export const SCORE_WINS = [1, 3, 5, 10, 20];
export const SCORE_W = [0.15, 0.20, 0.25, 0.25, 0.15];
export const HIT_WIN = 30;
export const BADGE_SORT_KEYS = new Set(['d', 'weight', 'rank', 'amv_pct', 'score']);

export function topCount(n) {
  return Math.max(1, Math.min(Math.min(TOP_MAX, Math.max(TOP_MIN, Math.round(n * TOP_PCT))), Math.floor(n / 2)));
}

export function createCompute(opts) {
  const o = opts || {}, catalog = o.catalog || {}, rr = o.rankRecent || { dates: [], total: [], codes: [], weight: [] };
  const level = o.level || 'L2', sortKey = o.sortKey || 'd', winN = Number(o.winN) || 1, drillL1 = o.drillL1 || null;
  const flowMap = o.flowMap || {}, divMap = o.divMap || {};
  const dates = rr.dates || [], weight = rr.weight || [], total = rr.total || [], codes = rr.codes || [];
  const dayB = Number.isInteger(o.dayB) ? o.dayB : Math.max(0, dates.length - 1);
  const meta = catalog[LEVEL_KEY[level]] || [];
  const aligned = codes.length === meta.length && codes.every((c, i) => c === meta[i].code);
  if (!aligned && typeof console !== 'undefined') {
    console.warn('[sector] catalog 与 rank_recent 的代码顺序不一致，按位取值可能有偏移', { level, metaLen: meta.length, rrLen: codes.length });
  }

  const skipMeta = (m) => !!(m && m.exclude);
  const _boardCache = new Map(), _scoreCache = new Map();
  const pairsToRank = (pairs) => { const out = {}; pairs.sort((a, b) => b[1] - a[1]); pairs.forEach((x, i) => { out[x[0]] = i + 1; }); return out; };

  function rankMap(dayIndex) {
    const row = weight[dayIndex];
    if (!row) return {};
    const pairs = [];
    for (let j = 0; j < meta.length; j++) if (!skipMeta(meta[j]) && row[j] != null && !isNaN(row[j])) pairs.push([j, row[j]]);
    return pairsToRank(pairs);
  }

  function metricPairs(dayIndex, nBack, l1) {
    const base = dayIndex - nBack;
    if (base < 0 || !weight[dayIndex] || !weight[base]) return null;
    const k = sortKey, rowCur = weight[dayIndex], rowBase = weight[base];
    const rk = k === 'rank' ? rankMap(dayIndex) : null, rkPrev = k === 'rank' ? rankMap(dayIndex - 1) : null;
    const scm = k === 'score' ? scoreMapOf(dayIndex, l1) : null;
    const vals = [];
    for (let j = 0; j < meta.length; j++) {
      if (skipMeta(meta[j]) || (l1 && meta[j].l1 !== l1)) continue;
      const rc = rowCur[j], rb = rowBase[j];
      if (rc == null || rb == null) continue;
      const v = k === 'weight' ? rc : k === 'amv_pct' ? (rb === 0 ? null : rc / rb)
        : k === 'rank' ? ((rk[j] == null || rkPrev[j] == null) ? null : rkPrev[j] - rk[j])
          : k === 'score' ? (scm.has(j) ? scm.get(j) : null) : rc - rb;
      if (v != null && !isNaN(v)) vals.push([j, v]);
    }
    vals.sort((a, b) => b[1] - a[1]);
    return vals;
  }

  const rankMapBy = (dayIndex, nBack, l1) => {
    const vals = metricPairs(dayIndex, nBack, l1), out = {};
    if (vals) vals.forEach((x, i) => { out[x[0]] = i + 1; });
    return out;
  };

  function splitTop(list, getJ) {
    const k = topCount(list.length), inList = list.slice(0, k), inSet = new Set(inList.map(getJ));
    const outList = list.slice(-k).reverse().filter((x) => !inSet.has(getJ(x)));
    return { inList, outList, inSet, outSet: new Set(outList.map(getJ)) };
  }

  function boardSetsRaw(dayIndex, nBack, l1) {
    if (dayIndex < 0 || !BADGE_SORT_KEYS.has(sortKey)) return null;
    const vals = metricPairs(dayIndex, nBack, l1);
    if (!vals) return null;
    const { inSet, outSet } = splitTop(vals, (x) => x[0]);
    return { inSet, outSet, n: vals.length };
  }

  function boardSets(dayIndex, nBack, l1) {
    const ck = `${level}|${sortKey}|${dayIndex}|${nBack}|${l1 || ''}`;
    if (_boardCache.has(ck)) return _boardCache.get(ck);
    if (_boardCache.size > 4000) _boardCache.clear();
    const res = boardSetsRaw(dayIndex, nBack, l1);
    _boardCache.set(ck, res);
    return res;
  }

  function boardStatus(dayIndex, nBack, l1, key, side) {
    const setOf = (d, sd) => { if (d < 0) return null; const s = boardSets(d, nBack, l1); return s ? (sd === 'in' ? s.inSet : s.outSet).has(key) : null; };
    const inOf = (d) => setOf(d, side);
    let streak = 0;
    for (let d = dayIndex; d >= 0 && inOf(d) === true; d--) streak++;
    if (streak > 1 || inOf(dayIndex - 1) !== false) return { streak, isReentry: false, isNew: false };
    if (setOf(dayIndex - 1, side === 'in' ? 'out' : 'in') === true) return { streak, isReentry: false, isNew: false, flipped: true };
    for (let d = dayIndex - 2; d >= Math.max(0, dayIndex - REIN_N - 2); d--) {
      if (inOf(d) === true) return { streak, isReentry: (dayIndex - 1 - d) <= REIN_N, isNew: (dayIndex - 1 - d) > REIN_N };
    }
    return { streak, isReentry: false, isNew: true };
  }

  function poolAt(dayIndex, nBack, l1) {
    const base = dayIndex - nBack;
    if (base < 0 || !weight[dayIndex] || !weight[base]) return null;
    const rowCur = weight[dayIndex], rowBase = weight[base], tCur = total[dayIndex], rk = rankMap(dayIndex), pool = [];
    for (let j = 0; j < meta.length; j++) {
      const m = meta[j];
      if (skipMeta(m) || (l1 && m.l1 !== l1) || rowCur[j] == null || rowBase[j] == null) continue;
      pool.push({ j, code: m.code, name: m.name, l1: m.l1, weight: rowCur[j], weightPrev: rowBase[j], amv: tCur != null ? Math.round(rowCur[j] / 1e6 * tCur) : null, d: rowCur[j] - rowBase[j], rank: rk[j] ?? null, rankPrev: null, score: null });
    }
    return pool;
  }

  function scoreMapOf(dayIndex, l1) {
    const ck = `sc|${level}|${dayIndex}|${l1 || ''}`;
    if (_scoreCache.has(ck)) return _scoreCache.get(ck);
    if (_scoreCache.size > 400) _scoreCache.clear();
    const acc = new Map(), done = () => { _scoreCache.set(ck, acc); return acc; };
    if (!weight[dayIndex]) return done();
    for (let w = 0; w < SCORE_WINS.length; w++) {
      const base = dayIndex - SCORE_WINS[w];
      if (base < 0 || !weight[base]) return done();
      const rowCur = weight[dayIndex], rowBase = weight[base], rows = [];
      for (let j = 0; j < meta.length; j++) {
        if (!skipMeta(meta[j]) && (!l1 || meta[j].l1 === l1) && rowCur[j] != null && rowBase[j] != null) rows.push([j, rowCur[j] - rowBase[j]]);
      }
      rows.sort((a, b) => b[1] - a[1]);
      const n = rows.length;
      for (let i = 0; i < n; i++) acc.set(rows[i][0], (acc.get(rows[i][0]) || 0) + (n > 1 ? (1 - i / (n - 1)) * 100 : 50) * SCORE_W[w]);
    }
    return done();
  }

  function sortValOf(r, k) {
    if (k === 'rank') return (r.rank == null || r.rankPrev == null) ? null : r.rankPrev - r.rank;
    if (k === 'weight') return r.weight;
    if (k === 'amv_pct') return flowMap[r.code]?.amv_pct ?? divMap[r.code]?.amv_pct;
    if (k === 'real_pct') return divMap[r.code]?.real_pct;
    if (k === 'main') return flowMap[r.code] == null ? null : flowMap[r.code].main;
    if (k === 'score') return r.score ?? null;
    return r.d;
  }

  const sortByKey = (pool, k) => pool.sort((a, b) => {
    const va = sortValOf(a, k), vb = sortValOf(b, k);
    return ((vb == null || isNaN(vb)) ? -Infinity : vb) - ((va == null || isNaN(va)) ? -Infinity : va);
  });
  const sortPool = (pool) => sortByKey(pool, sortKey);

  function enrichPool(pool, dayIndex) {
    const scNow = scoreMapOf(dayIndex, drillL1), rkNow = rankMapBy(dayIndex, winN, drillL1), rkPre = rankMapBy(dayIndex - 1, winN, drillL1);
    for (const r of pool) {
      r.score = scNow.has(r.j) ? Math.round(scNow.get(r.j)) : null;
      if (rkNow[r.j] != null) r.rank = rkNow[r.j];
      if (rkPre[r.j] != null) r.rankPrev = rkPre[r.j];
    }
    return scNow;
  }

  function prevBoard(dayIndex) {
    const pool = poolAt(dayIndex - 1, winN, drillL1);
    if (!pool) return null;
    sortPool(pool);
    return splitTop(pool, (x) => x.j);
  }

  function computeBoardLists(dayIndex) {
    const pool = poolAt(dayIndex, winN, drillL1);
    if (!pool) return { warmup: true, topIn: [], topOut: [], exitsIn: [], exitsOut: [] };
    const scNow = enrichPool(pool, dayIndex);
    sortPool(pool);
    const { inList: topIn, outList: topOut } = splitTop(pool, (x) => x.j);
    const prev = prevBoard(dayIndex), badgeable = BADGE_SORT_KEYS.has(sortKey);
    const mark = (list, side) => list.forEach((r) => (badgeable ? Object.assign(r, boardStatus(dayIndex, winN, drillL1, r.j, side)) : (r.noBadge = true)));
    const exits = (prevList, todayList, side) => {
      if (!prevList) return [];
      const today = new Set(todayList.map((x) => x.j));
      return prevList.filter((x) => !today.has(x.j)).map((x) => ({
        ...x, streak: boardStatus(dayIndex - 1, winN, drillL1, x.j, side).streak,
        isNew: false, isReentry: false, score: scNow.has(x.j) ? Math.round(scNow.get(x.j)) : null, isExit: true,
      }));
    };
    mark(topIn, 'in'); mark(topOut, 'out');
    return { topIn, topOut, exitsIn: prev ? exits(prev.inList, topIn, 'in') : [], exitsOut: prev ? exits(prev.outList, topOut, 'out') : [], warmup: false };
  }

  function computeAllRows(dayIndex) {
    const pool = poolAt(dayIndex, winN, drillL1);
    if (!pool) return { rows: [], warmup: true };
    enrichPool(pool, dayIndex);
    pool.forEach((r) => { r.noBadge = true; });
    sortPool(pool);
    pool.sort((a, b) => (a.code === 'ALL' ? -1 : 0) - (b.code === 'ALL' ? -1 : 0));
    return { rows: pool, warmup: false };
  }

  function boardHits(dayIndex, nBack, l1, key, side, win) {
    const days = [];
    for (let hd = dayIndex; hd >= Math.max(0, dayIndex - (win || HIT_WIN) + 1); hd--) {
      const s = boardSets(hd, nBack, l1);
      if (s) days.push({ d: hd, in: (side === 'in' ? s.inSet : s.outSet).has(key) });
    }
    return { days: days.filter((x) => x.in).length, total: days.length, today: days.length ? days[0].in : false, trail: days };
  }

  return {
    meta, codes, dates, total, weight, aligned, level, sortKey, winN, drillL1, dayB,
    skipMeta, topCount, rankMap, rankMapBy, boardSets, boardSetsRaw, boardStatus,
    poolAt, scoreMapOf, sortValOf, sortByKey, sortPool, computeBoardLists, computeAllRows, prevBoard, boardHits,
  };
}

export function mvHtml(cur, prev) {
  if (cur == null) return '';
  if (prev == null) return '<span class="sc-mv up">NEW</span>';
  return prev > cur ? `<span class="sc-mv up">▲${prev - cur}</span>` : (prev < cur ? `<span class="sc-mv dn">▼${cur - prev}</span>` : '<span class="sc-mv flat">—</span>');
}
