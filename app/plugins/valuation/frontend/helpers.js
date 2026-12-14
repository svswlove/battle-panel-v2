// ============================================================================
// valuation 纯计算与格式化辅助函数（零 DOM 依赖、零副作用，供前端与 Node 单测共用）
// ============================================================================

const STOCK_CODE_RE = /^\d{6}$/;

export const TABS = [
  { id: 'pool', label: '总览与成长池' },
  { id: 'industry', label: '行业与交叉透视' },
  { id: 'revision', label: '预期修正' },
  { id: 'news', label: '事件资讯' },
];

export const THRESHOLDS = {
  pegLow: 1,
  pegMid: 1.5,
  steep: 10,
  defG: 8,
  defPeg: 3,
};

export function esc(v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function fmtNum(v, d = 2) {
  if (v == null || !Number.isFinite(Number(v))) return '—';
  return Number(v).toFixed(d);
}

export function fmtYi(v) {
  if (v == null || !Number.isFinite(Number(v))) return '—';
  const n = Number(v);
  return n >= 10000 ? (n / 10000).toFixed(1) + '万亿' : n.toFixed(0) + '亿';
}

export function fmtPct(v, d = 2, signed = true) {
  if (v == null || !Number.isFinite(Number(v))) return '—';
  const n = Number(v);
  return (signed && n > 0 ? '+' : '') + n.toFixed(d) + '%';
}

export function fmtSize(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
  return Math.round(n / 1024) + ' KB';
}

export function fmtAge(seconds) {
  const s = Number(seconds) || 0;
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + ' 分钟前';
  if (s < 86400) return Math.round(s / 3600) + ' 小时前';
  return Math.round(s / 86400) + ' 天前';
}

export function pegTone(v) {
  if (v == null || !Number.isFinite(Number(v))) return 'dim';
  const n = Number(v);
  if (n < THRESHOLDS.pegLow) return 'down';
  if (n <= THRESHOLDS.pegMid) return 'warn';
  return 'up';
}

export function spreadOf(r) {
  if (!r || r.eps_min == null || r.eps_max == null || !r.eps_cur || r.eps_cur <= 0) return null;
  return (Number(r.eps_max) - Number(r.eps_min)) / Number(r.eps_cur) * 100;
}

export function growthDiff(r) {
  if (!r || r.g_pct == null || r.cagr_fwd2y_pct == null) return null;
  return Number(r.g_pct) - Number(r.cagr_fwd2y_pct);
}

export function describeArtifactStatus(meta) {
  if (!meta || !meta.available) {
    return {
      state: 'missing',
      badge: '产物缺失',
      detail: '尚未生成，请先刷新数据',
      title: (meta && meta.reason) || '估值产物不存在',
    };
  }
  const timeText = String(meta.mtime_text || '未知时间');
  const sizeText = fmtSize(meta.size);
  const ageText = fmtAge(meta.age_seconds);
  if (meta.stale) {
    return {
      state: 'stale',
      badge: '偏旧警示',
      detail: `${timeText} · ${sizeText} · ${ageText}（建议重跑）`,
      title: `产物已超过 20 小时未更新（${ageText}），建议点击右侧「刷新数据」重新生成`,
    };
  }
  return {
    state: 'fresh',
    badge: '产物新鲜',
    detail: `${timeText} · ${sizeText} · ${ageText}`,
    title: `产物更新于 ${timeText}（${ageText}）`,
  };
}

export function resolvePanelMode(themeBase, bodyBgColor) {
  const base = String(themeBase || '').trim().toLowerCase();
  if (base === 'light' || base === 'dark') return base;
  const nums = String(bodyBgColor || '').match(/\d+(?:\.\d+)?/g);
  if (!nums || nums.length < 3) return 'dark';
  const lum = 0.299 * Number(nums[0]) + 0.587 * Number(nums[1]) + 0.114 * Number(nums[2]);
  return lum > 140 ? 'light' : 'dark';
}

export function buildIndustryOpenDetail(payload) {
  if (!payload || typeof payload !== 'object') return null;
  const industry = String(payload.name == null ? '' : payload.name).trim().slice(0, 40);
  if (!industry) return null;
  return { pluginId: 'sector', args: { industry } };
}

export function collectFrameStockList(doc, targetCode) {
  if (!doc) return null;
  const poolTbl = doc.getElementById ? doc.getElementById('poolTable') : null;
  let tbl = null;
  const cleanTarget = String(targetCode || '').trim();
  if (cleanTarget && STOCK_CODE_RE.test(cleanTarget)) {
    const inPool = poolTbl && poolTbl.querySelector
      ? poolTbl.querySelector('tbody tr[data-code="' + cleanTarget + '"]')
      : null;
    const hit = inPool || (doc.querySelector
      ? doc.querySelector('table tbody tr[data-code="' + cleanTarget + '"]')
      : null);
    tbl = hit && hit.closest ? hit.closest('table') : null;
  }
  if (!tbl) tbl = poolTbl;
  if (!tbl || !tbl.querySelectorAll) return null;

  const rows = tbl.querySelectorAll('tbody tr[data-code]');
  const out = [];
  const seen = Object.create(null);
  for (let i = 0; i < rows.length; i++) {
    const tr = rows[i];
    if (tr.hidden || (tr.style && tr.style.display === 'none')) continue;
    const code = String((tr.dataset && tr.dataset.code) || tr.getAttribute('data-code') || '').trim();
    if (!STOCK_CODE_RE.test(code) || seen[code]) continue;
    seen[code] = 1;
    const rawName = (tr.dataset && tr.dataset.name) || tr.getAttribute('data-name') || '';
    out.push({ code, name: String(rawName).trim().slice(0, 24) });
  }
  return out.length >= 2 ? out : null;
}

export function buildStockOpenDetail(doc, payload) {
  if (!payload || typeof payload !== 'object') return null;
  const code = String(payload.code == null ? '' : payload.code).trim();
  if (!STOCK_CODE_RE.test(code)) return null;
  const name = String(payload.name == null ? '' : payload.name).trim().slice(0, 24);
  const list = collectFrameStockList(doc, code);
  return list ? { code, name, list } : { code, name };
}

export function buildMarketLineText(market) {
  const m = market || {};
  const idx = Array.isArray(m.idx) ? m.idx : [];
  const w = m.width;
  const parts = [];
  for (const x of idx) {
    const p = x.price == null ? '—' : Number(x.price).toFixed(2);
    const c = x.chg == null ? '—' : ((x.chg >= 0 ? '▲' : '▼') + Math.abs(Number(x.chg)).toFixed(2) + '%');
    parts.push(`${x.name} ${p} ${c}`);
  }
  if (w && w.n) {
    const zt = w.strong_up == null ? '—' : w.strong_up;
    const dt = w.strong_dn == null ? '—' : w.strong_dn;
    parts.push(`全A 涨${w.up} / 跌${w.down} · 涨停${zt} / 跌停${dt}`);
  }
  return parts.length ? parts.join(' · ') : '市场背景暂不可用';
}

export function computeDerived(data, indFilter = null) {
  const rawPool = Array.isArray(data && data.pool) ? data.pool : [];
  const meta = (data && data.meta) || {};
  const quant = meta.quantile || { q: 0.2, threshold: null, n_valid: 0, n_selected: 0 };

  // 行业分位在全池有效样本上预计算（样本 < 3 不算）
  const indPegBuckets = Object.create(null);
  for (const r of rawPool) {
    if (!r || !r.data_ok || r.peg == null) continue;
    const k = r.industry || '未知';
    (indPegBuckets[k] = indPegBuckets[k] || []).push(Number(r.peg));
  }
  for (const k of Object.keys(indPegBuckets)) indPegBuckets[k].sort((a, b) => a - b);

  const indPctMap = Object.create(null);
  for (const r of rawPool) {
    if (!r || r.peg == null) { indPctMap[r.code] = null; continue; }
    if (r.ind_pct != null) { indPctMap[r.code] = Number(r.ind_pct); continue; }
    const arr = indPegBuckets[r.industry || '未知'];
    if (!arr || arr.length < 3) { indPctMap[r.code] = null; continue; }
    let less = 0;
    for (let i = 0; i < arr.length; i++) if (arr[i] < r.peg) less++;
    indPctMap[r.code] = Math.round(less / arr.length * 100);
  }

  const pool = indFilter ? rawPool.filter((r) => (r.industry || '未知') === indFilter) : rawPool;
  const valid = pool.filter((r) => r.data_ok && r.peg != null);
  const ok = quant.threshold != null
    ? pool.filter((r) => r.peg != null && r.peg <= quant.threshold)
    : pool.filter((r) => r.peg != null && r.peg < 1);
  const okHard = pool.filter((r) => r.peg != null && r.peg < 1);
  const mid = pool.filter((r) => r.peg != null && r.peg >= 1 && r.peg <= 1.5);
  const hi = pool.filter((r) => r.peg != null && r.peg > 1.5);
  const noData = pool.filter((r) => r.peg == null);
  const steepList = valid
    .filter((r) => { const d = growthDiff(r); return d != null && d > THRESHOLDS.steep; })
    .sort((a, b) => (growthDiff(b) || 0) - (growthDiff(a) || 0));
  const defList = valid
    .filter((r) => r.g_pct != null && r.g_pct < THRESHOLDS.defG && r.peg != null && r.peg >= THRESHOLDS.defPeg)
    .sort((a, b) => (b.peg || 0) - (a.peg || 0));

  const okPegs = ok.map((r) => Number(r.peg)).sort((a, b) => a - b);
  const okMed = okPegs.length ? okPegs[Math.floor(okPegs.length / 2)] : null;
  const peFwdAvg = valid.length ? valid.reduce((s, r) => s + (Number(r.pe_fwd) || 0), 0) / valid.length : null;
  const gAvg = valid.length ? valid.reduce((s, r) => s + (Number(r.g_pct) || 0), 0) / valid.length : null;
  const cagrVals = valid.map((r) => r.cagr_fwd2y_pct).filter((v) => v != null);
  const cagrAvg = cagrVals.length ? cagrVals.reduce((a, b) => a + Number(b), 0) / cagrVals.length : null;
  const defPegAvg = defList.length ? defList.reduce((s, r) => s + Number(r.peg), 0) / defList.length : null;
  const smallCount = pool.filter((r) => r.mcap_yi != null && r.mcap_yi < 100).length;
  const peLowList = pool.filter((r) => r.pe3y_pct != null && r.pe3y_pct < 25)
    .sort((a, b) => (a.pe3y_pct || 0) - (b.pe3y_pct || 0));

  return {
    rawPool, pool, valid, ok, okHard, mid, hi, noData,
    steepList, defList, peLowList, indPctMap, quant,
    pm: meta.peg_metrics || {},
    neu: meta.neutral || {},
    score: meta.score || {},
    okMed, peFwdAvg, gAvg, cagrAvg, defPegAvg,
    okRatio: pool.length ? (okHard.length / pool.length * 100) : 0,
    smallPct: pool.length ? (smallCount / pool.length * 100) : 0,
  };
}

export function filterAndSortPool(derived, state) {
  const q = String(state.search || '').trim().toLowerCase();
  const qf = state.quickFilter || 'all';
  const thr = derived.quant && derived.quant.threshold;
  const rows = derived.pool.filter((r) => {
    if (q) {
      const hay = `${r.code || ''} ${r.name || ''} ${r.industry || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    if (qf === 'quantile') {
      if (r.peg == null) return false;
      return thr != null ? r.peg <= thr : r.peg < 1;
    }
    if (qf === 'lt1') return r.peg != null && r.peg < 1;
    if (qf === 'lt15') return r.peg != null && r.peg >= 1 && r.peg <= 1.5;
    if (qf === 'gt15') return r.peg != null && r.peg > 1.5;
    if (qf === 'na') return r.peg == null;
    if (qf === 'consistent') return r.peg_consistent === true;
    if (qf === 'ind25') return derived.indPctMap[r.code] != null && derived.indPctMap[r.code] < 25;
    if (qf === 'pe25') return r.pe3y_pct != null && r.pe3y_pct < 25;
    return true;
  });

  const key = state.sortKey || 'peg';
  const asc = state.sortAsc !== false;
  const valOf = (r) => {
    if (key === 'spread_pct') return spreadOf(r);
    if (key === 'ind_pct') return derived.indPctMap[r.code];
    return r[key];
  };
  rows.sort((a, b) => {
    const av = valOf(a);
    const bv = valOf(b);
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    if (typeof av === 'string') return asc ? av.localeCompare(bv) : bv.localeCompare(av);
    return asc ? Number(av) - Number(bv) : Number(bv) - Number(av);
  });
  return rows;
}

export function buildCorridorData(valid, minN = 3, sortBy = 'med') {
  const agg = Object.create(null);
  for (const r of valid) {
    if (r.pe_ttm == null || r.pe_ttm <= 0 || r.pe_ttm > 220) continue;
    const k = r.industry || '未知';
    (agg[k] = agg[k] || []).push(r);
  }
  const rows = [];
  const allPes = [];
  for (const k of Object.keys(agg)) {
    const list = agg[k];
    if (list.length < minN) continue;
    const sorted = list.slice().sort((a, b) => a.pe_ttm - b.pe_ttm);
    const pes = sorted.map((r) => Number(r.pe_ttm));
    const qAt = (p) => pes[Math.min(pes.length - 1, Math.floor((pes.length - 1) * p))];
    const lowCount = sorted.filter((r) => r.peg != null && r.peg < 1).length;
    rows.push({
      industry: k,
      n: sorted.length,
      min: pes[0],
      p25: qAt(0.25),
      med: qAt(0.5),
      p75: qAt(0.75),
      max: pes[pes.length - 1],
      lowCount,
      list: sorted,
    });
    allPes.push(...pes);
  }
  if (sortBy === 'count') rows.sort((a, b) => b.n - a.n || a.med - b.med);
  else if (sortBy === 'low') rows.sort((a, b) => b.lowCount - a.lowCount || a.med - b.med);
  else rows.sort((a, b) => a.med - b.med);

  const sliced = rows.slice(0, 15);
  allPes.sort((a, b) => a - b);
  const p98 = allPes.length ? allPes[Math.min(allPes.length - 1, Math.floor(allPes.length * 0.98))] : 40;
  const axisMax = Math.max(20, Math.ceil(p98 / 10) * 10);
  const step = axisMax <= 40 ? 10 : (axisMax <= 80 ? 20 : 25);
  const ticks = [];
  for (let t = 0; t <= axisMax; t += step) ticks.push(t);
  if (ticks[ticks.length - 1] !== axisMax) ticks.push(axisMax);
  return { rows: sliced, axisMax, ticks };
}

export function buildCoverageData(pool, meta) {
  const mcOrder = ['<100亿', '100-500亿', '500-2000亿', '>2000亿'];
  const mcMap = Object.fromEntries(mcOrder.map((k) => [k, []]));
  const acOrder = ['无覆盖', '≤3家', '4-10家', '11-30家', '>30家'];
  const acMap = Object.fromEntries(acOrder.map((k) => [k, []]));

  for (const r of pool) {
    const mc = r.mcap_yi;
    if (mc != null) {
      const k = mc < 100 ? '<100亿' : (mc < 500 ? '100-500亿' : (mc < 2000 ? '500-2000亿' : '>2000亿'));
      mcMap[k].push(r);
    }
    const ac = r.analyst_count;
    const ak = ac == null ? '无覆盖' : (ac <= 3 ? '≤3家' : (ac <= 10 ? '4-10家' : (ac <= 30 ? '11-30家' : '>30家')));
    acMap[ak].push(r);
  }
  const total = pool.length || 1;
  const mcRows = mcOrder.map((k) => ({ key: k, list: mcMap[k], n: mcMap[k].length, pct: mcMap[k].length / total * 100 }));
  const acRows = acOrder.map((k) => ({ key: k, list: acMap[k], n: acMap[k].length, pct: acMap[k].length / total * 100 }));
  const weakN = acMap['无覆盖'].length + acMap['≤3家'].length;
  const validN = pool.filter((r) => r.data_ok).length;
  const health = (meta && meta.health) || {};
  return {
    mcRows, acRows, total: pool.length,
    smallPct: mcMap['<100亿'].length / total * 100,
    weakPct: weakN / total * 100,
    validPct: validN / total * 100,
    excluded: (meta && meta.excluded) || {},
    healthEntries: Object.keys(health).map((k) => ({ name: k, status: health[k] })),
  };
}

export function normalizeEvents(data) {
  const poolMap = Object.create(null);
  for (const r of (data && data.pool) || []) poolMap[r.code] = r.name || r.code;
  const items = [];

  for (const n of (data && data.notices) || []) {
    items.push({
      kind: 'notice',
      code: String(n.code || ''),
      name: n.name || poolMap[n.code] || String(n.code || ''),
      title: String(n.title || ''),
      date: String(n.date || ''),
      source: String(n.typename || n.source || '公告'),
      rating: '',
      analyst: '',
      url: String(n.url || ''),
    });
  }
  for (const rep of (data && data.reports) || []) {
    items.push({
      kind: 'report',
      code: String(rep.code || ''),
      name: rep.name || poolMap[rep.code] || String(rep.code || ''),
      title: String(rep.title || ''),
      date: String(rep.date || ''),
      source: String(rep.analyst || rep.source || '机构研报'),
      rating: String(rep.rating || ''),
      analyst: String(rep.analyst || ''),
      url: String(rep.url || ''),
    });
  }
  for (const grp of (data && data.news) || []) {
    const c = String(grp.code || '');
    const nm = grp.name || poolMap[c] || c;
    for (const it of grp.items || []) {
      items.push({
        kind: 'news',
        code: c,
        name: nm,
        title: String(it.title || ''),
        date: String(it.date || ''),
        source: String(it.source || '新闻'),
        rating: '',
        analyst: '',
        url: String(it.url || ''),
      });
    }
  }
  items.sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));
  const stockCounts = Object.create(null);
  for (const it of items) {
    if (!it.code) continue;
    if (!stockCounts[it.code]) stockCounts[it.code] = { code: it.code, name: it.name, n: 0 };
    stockCounts[it.code].n += 1;
  }
  const stocks = Object.values(stockCounts).sort((a, b) => b.n - a.n);
  return {
    items,
    stocks,
    counts: {
      all: items.length,
      notice: items.filter((x) => x.kind === 'notice').length,
      report: items.filter((x) => x.kind === 'report').length,
      news: items.filter((x) => x.kind === 'news').length,
    },
  };
}
