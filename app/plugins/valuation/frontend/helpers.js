// valuation 纯计算与格式化辅助函数（零 DOM 依赖、零副作用，供前端与 Node 单测共用）

const STOCK_CODE_RE = /^\d{6}$/;
const isNum = (v) => v != null && Number.isFinite(Number(v));
const avgOf = (arr, fn) => (arr.length ? arr.reduce((s, x) => s + Number(fn(x)), 0) / arr.length : null);

export const TABS = [
  { id: 'pool', label: '总览与成长池' },
  { id: 'industry', label: '行业与交叉透视' },
  { id: 'revision', label: '预期修正' },
  { id: 'news', label: '事件资讯' },
];
export const THRESHOLDS = { pegLow: 1, pegMid: 1.5, steep: 10, defG: 8, defPeg: 3 };
export const toneCls = (tone) => 'val-tone-' + (tone || 'dim');
export const panelHtml = (title, sub, body, right = '') =>
  `<div class="val-panel"><div class="val-panel-hd"><h2>${title}<small>${sub}</small></h2>${right}</div>${body}</div>`;
export const esc = (v) => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
export const fmtNum = (v, d = 2) => (isNum(v) ? Number(v).toFixed(d) : '—');
export const fmtYi = (v) => (!isNum(v) ? '—' : (+v >= 10000 ? (+v / 10000).toFixed(1) + '万亿' : (+v).toFixed(0) + '亿'));
export const fmtPct = (v, d = 2, signed = true) => (!isNum(v) ? '—' : ((signed && +v > 0 ? '+' : '') + (+v).toFixed(d) + '%'));
export const fmtSize = (b) => ((+b || 0) >= 1048576 ? ((+b || 0) / 1048576).toFixed(1) + ' MB' : Math.round((+b || 0) / 1024) + ' KB');
export const fmtAge = (s) => {
  const n = +s || 0;
  return n < 3600 ? Math.max(1, Math.round(n / 60)) + ' 分钟前' : (n < 86400 ? Math.round(n / 3600) + ' 小时前' : Math.round(n / 86400) + ' 天前');
};
export const pegTone = (v) => (!isNum(v) ? 'dim' : (+v < THRESHOLDS.pegLow ? 'down' : (+v <= THRESHOLDS.pegMid ? 'warn' : 'up')));
export const spreadOf = (r) => (r && r.eps_min != null && r.eps_max != null && r.eps_cur > 0 ? (r.eps_max - r.eps_min) / r.eps_cur * 100 : null);
export const growthDiff = (r) => (r && r.g_pct != null && r.cagr_fwd2y_pct != null ? Number(r.g_pct) - Number(r.cagr_fwd2y_pct) : null);

export function describeArtifactStatus(meta) {
  if (!meta?.available) {
    return { state: 'missing', badge: '产物缺失', detail: '尚未生成，请先刷新数据', title: meta?.reason || '估值产物不存在' };
  }
  const t = String(meta.mtime_text || '未知时间');
  const age = fmtAge(meta.age_seconds);
  const base = `${t} · ${fmtSize(meta.size)} · ${age}`;
  return meta.stale
    ? { state: 'stale', badge: '偏旧警示', detail: `${base}（建议重跑）`, title: `产物已超过 20 小时未更新（${age}），建议点击右侧「刷新数据」重新生成` }
    : { state: 'fresh', badge: '产物新鲜', detail: base, title: `产物更新于 ${t}（${age}）` };
}

export function resolvePanelMode(themeBase, bodyBgColor) {
  const base = String(themeBase || '').trim().toLowerCase();
  if (base === 'light' || base === 'dark') return base;
  const nums = String(bodyBgColor || '').match(/\d+(?:\.\d+)?/g);
  return nums?.length >= 3 && (0.299 * +nums[0] + 0.587 * +nums[1] + 0.114 * +nums[2]) > 140 ? 'light' : 'dark';
}

export function buildIndustryOpenDetail(payload) {
  const industry = payload && typeof payload === 'object' ? String(payload.name ?? '').trim().slice(0, 40) : '';
  return industry ? { pluginId: 'sector', args: { industry } } : null;
}

export function collectFrameStockList(doc, targetCode) {
  if (!doc) return null;
  const poolTbl = doc.getElementById?.('poolTable') || null;
  const cleanTarget = String(targetCode || '').trim();
  let tbl = null;
  if (STOCK_CODE_RE.test(cleanTarget)) {
    const sel = `tbody tr[data-code="${cleanTarget}"]`;
    tbl = (poolTbl?.querySelector?.(sel) || doc.querySelector?.('table ' + sel))?.closest?.('table') || null;
  }
  tbl = tbl || poolTbl;
  if (!tbl?.querySelectorAll) return null;
  const out = [];
  const seen = Object.create(null);
  for (const tr of tbl.querySelectorAll('tbody tr[data-code]')) {
    if (tr.hidden || tr.style?.display === 'none') continue;
    const code = String(tr.dataset?.code || tr.getAttribute('data-code') || '').trim();
    if (!STOCK_CODE_RE.test(code) || seen[code]) continue;
    seen[code] = 1;
    out.push({ code, name: String(tr.dataset?.name || tr.getAttribute('data-name') || '').trim().slice(0, 24) });
  }
  return out.length >= 2 ? out : null;
}

export function buildStockOpenDetail(doc, payload) {
  const code = payload && typeof payload === 'object' ? String(payload.code ?? '').trim() : '';
  if (!STOCK_CODE_RE.test(code)) return null;
  const name = String(payload.name ?? '').trim().slice(0, 24);
  const list = collectFrameStockList(doc, code);
  return list ? { code, name, list } : { code, name };
}

export function buildMarketLineText(market) {
  const { idx = [], width: w } = market || {};
  const parts = (Array.isArray(idx) ? idx : []).map((x) =>
    `${x.name} ${x.price == null ? '—' : Number(x.price).toFixed(2)} ${x.chg == null ? '—' : (x.chg >= 0 ? '▲' : '▼') + Math.abs(Number(x.chg)).toFixed(2) + '%'}`
  );
  if (w?.n) parts.push(`全A 涨${w.up} / 跌${w.down} · 涨停${w.strong_up ?? '—'} / 跌停${w.strong_dn ?? '—'}`);
  return parts.length ? parts.join(' · ') : '市场背景暂不可用';
}

export function computeDerived(data, indFilter = null) {
  const rawPool = Array.isArray(data?.pool) ? data.pool : [];
  const meta = data?.meta || {};
  const quant = meta.quantile || { q: 0.2, threshold: null, n_valid: 0, n_selected: 0 };

  const buckets = Object.create(null);
  for (const r of rawPool) {
    if (r?.data_ok && r.peg != null) (buckets[r.industry || '未知'] ||= []).push(Number(r.peg));
  }
  for (const arr of Object.values(buckets)) arr.sort((a, b) => a - b);

  const indPctMap = Object.create(null);
  for (const r of rawPool) {
    if (!r || r.peg == null) { indPctMap[r?.code] = null; continue; }
    if (r.ind_pct != null) { indPctMap[r.code] = Number(r.ind_pct); continue; }
    const arr = buckets[r.industry || '未知'];
    indPctMap[r.code] = arr?.length >= 3 ? Math.round(arr.filter((v) => v < r.peg).length / arr.length * 100) : null;
  }

  const pool = indFilter ? rawPool.filter((r) => (r.industry || '未知') === indFilter) : rawPool;
  const valid = pool.filter((r) => r.data_ok && r.peg != null);
  const ok = pool.filter((r) => r.peg != null && (quant.threshold != null ? r.peg <= quant.threshold : r.peg < 1));
  const okHard = pool.filter((r) => r.peg != null && r.peg < 1);
  const mid = pool.filter((r) => r.peg != null && r.peg >= 1 && r.peg <= 1.5);
  const hi = pool.filter((r) => r.peg != null && r.peg > 1.5);
  const noData = pool.filter((r) => r.peg == null);
  const steepList = valid.filter((r) => (growthDiff(r) ?? -Infinity) > THRESHOLDS.steep).sort((a, b) => (growthDiff(b) || 0) - (growthDiff(a) || 0));
  const defList = valid.filter((r) => r.g_pct != null && r.g_pct < THRESHOLDS.defG && r.peg >= THRESHOLDS.defPeg).sort((a, b) => (b.peg || 0) - (a.peg || 0));
  const peLowList = pool.filter((r) => r.pe3y_pct != null && r.pe3y_pct < 25).sort((a, b) => (a.pe3y_pct || 0) - (b.pe3y_pct || 0));
  const okPegs = ok.map((r) => Number(r.peg)).sort((a, b) => a - b);

  return {
    rawPool, pool, valid, ok, okHard, mid, hi, noData, steepList, defList, peLowList, indPctMap, quant,
    pm: meta.peg_metrics || {}, neu: meta.neutral || {}, score: meta.score || {},
    okMed: okPegs.length ? okPegs[Math.floor(okPegs.length / 2)] : null,
    peFwdAvg: avgOf(valid, (r) => r.pe_fwd || 0),
    gAvg: avgOf(valid, (r) => r.g_pct || 0),
    cagrAvg: avgOf(valid.filter((r) => r.cagr_fwd2y_pct != null), (r) => r.cagr_fwd2y_pct),
    defPegAvg: avgOf(defList, (r) => r.peg),
    okRatio: pool.length ? okHard.length / pool.length * 100 : 0,
    smallPct: pool.length ? pool.filter((r) => r.mcap_yi != null && r.mcap_yi < 100).length / pool.length * 100 : 0,
  };
}

const QUICK_FILTER_FNS = {
  quantile: (r, d) => r.peg != null && (d.quant?.threshold != null ? r.peg <= d.quant.threshold : r.peg < 1),
  lt1: (r) => r.peg != null && r.peg < 1,
  lt15: (r) => r.peg != null && r.peg >= 1 && r.peg <= 1.5,
  gt15: (r) => r.peg != null && r.peg > 1.5,
  na: (r) => r.peg == null,
  consistent: (r) => r.peg_consistent === true,
  ind25: (r, d) => d.indPctMap[r.code] != null && d.indPctMap[r.code] < 25,
  pe25: (r) => r.pe3y_pct != null && r.pe3y_pct < 25,
};

export function filterAndSortPool(derived, state) {
  const q = String(state.search || '').trim().toLowerCase();
  const qfFn = QUICK_FILTER_FNS[state.quickFilter];
  const rows = derived.pool.filter((r) =>
    (!q || `${r.code || ''} ${r.name || ''} ${r.industry || ''}`.toLowerCase().includes(q)) && (!qfFn || qfFn(r, derived))
  );
  const key = state.sortKey || 'peg';
  const dir = state.sortAsc !== false ? 1 : -1;
  const valOf = (r) => (key === 'spread_pct' ? spreadOf(r) : (key === 'ind_pct' ? derived.indPctMap[r.code] : r[key]));
  return rows.sort((a, b) => {
    const [av, bv] = [valOf(a), valOf(b)];
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    return typeof av === 'string' ? dir * av.localeCompare(bv) : dir * (Number(av) - Number(bv));
  });
}

export function buildCorridorData(valid, minN = 3, sortBy = 'med') {
  const agg = Object.create(null);
  for (const r of valid) {
    if (r.pe_ttm > 0 && r.pe_ttm <= 220) (agg[r.industry || '未知'] ||= []).push(r);
  }
  const rows = [];
  const allPes = [];
  for (const [industry, list] of Object.entries(agg)) {
    if (list.length < minN) continue;
    const sorted = list.slice().sort((a, b) => a.pe_ttm - b.pe_ttm);
    const pes = sorted.map((r) => Number(r.pe_ttm));
    const qAt = (p) => pes[Math.min(pes.length - 1, Math.floor((pes.length - 1) * p))];
    rows.push({
      industry, n: sorted.length, min: pes[0], p25: qAt(0.25), med: qAt(0.5), p75: qAt(0.75), max: pes[pes.length - 1],
      lowCount: sorted.filter((r) => r.peg != null && r.peg < 1).length, list: sorted,
    });
    allPes.push(...pes);
  }
  const cmp = sortBy === 'count' ? (a, b) => b.n - a.n || a.med - b.med
    : (sortBy === 'low' ? (a, b) => b.lowCount - a.lowCount || a.med - b.med : (a, b) => a.med - b.med);
  rows.sort(cmp);
  allPes.sort((a, b) => a - b);
  const axisMax = Math.max(20, Math.ceil((allPes.length ? allPes[Math.min(allPes.length - 1, Math.floor(allPes.length * 0.98))] : 40) / 10) * 10);
  const step = axisMax <= 40 ? 10 : (axisMax <= 80 ? 20 : 25);
  const ticks = [];
  for (let t = 0; t <= axisMax; t += step) ticks.push(t);
  if (ticks[ticks.length - 1] !== axisMax) ticks.push(axisMax);
  return { rows: rows.slice(0, 15), axisMax, ticks };
}

export function buildCoverageData(pool, meta) {
  const mcOrder = ['<100亿', '100-500亿', '500-2000亿', '>2000亿'];
  const acOrder = ['无覆盖', '≤3家', '4-10家', '11-30家', '>30家'];
  const mcMap = Object.fromEntries(mcOrder.map((k) => [k, []]));
  const acMap = Object.fromEntries(acOrder.map((k) => [k, []]));
  for (const r of pool) {
    if (r.mcap_yi != null) mcMap[r.mcap_yi < 100 ? '<100亿' : (r.mcap_yi < 500 ? '100-500亿' : (r.mcap_yi < 2000 ? '500-2000亿' : '>2000亿'))].push(r);
    const ac = r.analyst_count;
    acMap[ac == null ? '无覆盖' : (ac <= 3 ? '≤3家' : (ac <= 10 ? '4-10家' : (ac <= 30 ? '11-30家' : '>30家')))].push(r);
  }
  const total = pool.length || 1;
  const toRows = (order, map) => order.map((key) => ({ key, list: map[key], n: map[key].length, pct: map[key].length / total * 100 }));
  return {
    mcRows: toRows(mcOrder, mcMap), acRows: toRows(acOrder, acMap), total: pool.length,
    smallPct: mcMap['<100亿'].length / total * 100,
    weakPct: (acMap['无覆盖'].length + acMap['≤3家'].length) / total * 100,
    validPct: pool.filter((r) => r.data_ok).length / total * 100,
    excluded: meta?.excluded || {},
    healthEntries: Object.entries(meta?.health || {}).map(([name, status]) => ({ name, status })),
  };
}

export function normalizeEvents(data) {
  const poolMap = Object.fromEntries((data?.pool || []).map((r) => [r.code, r.name || r.code]));
  const items = [];
  const push = (kind, code, name, title, date, source, url, rating = '', analyst = '') => items.push({
    kind, code: String(code || ''), name: name || poolMap[code] || String(code || ''),
    title: String(title || ''), date: String(date || ''), source: String(source || ''),
    rating: String(rating || ''), analyst: String(analyst || ''), url: String(url || ''),
  });
  for (const n of data?.notices || []) push('notice', n.code, n.name, n.title, n.date, n.typename || n.source || '公告', n.url);
  for (const r of data?.reports || []) push('report', r.code, r.name, r.title, r.date, r.analyst || r.source || '机构研报', r.url, r.rating, r.analyst);
  for (const g of data?.news || []) for (const it of g.items || []) push('news', g.code, g.name, it.title, it.date, it.source || '新闻', it.url);
  items.sort((a, b) => b.date.localeCompare(a.date));

  const counts = { all: items.length, notice: 0, report: 0, news: 0 };
  const stockCounts = Object.create(null);
  for (const it of items) {
    if (counts[it.kind] != null) counts[it.kind] += 1;
    if (it.code) (stockCounts[it.code] ||= { code: it.code, name: it.name, n: 0 }).n += 1;
  }
  return { items, stocks: Object.values(stockCounts).sort((a, b) => b.n - a.n), counts };
}
