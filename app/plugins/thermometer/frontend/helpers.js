// 情绪温度计 · 口径常量、纯函数、仪表几何模型与 DOM/SVG 工具（import 期零 DOM 副作用）

export const BANDS = [[70, '亢奋', 'hot'], [55, '偏热', 'warm'], [40, '中性', 'mid'], [25, '偏冷', 'cold'], [0, '冰点', 'ice']];
export const BAND_TEXT = { 亢奋: '亢奋', 偏热: '偏热', 中性: '中性', 偏冷: '偏冷', 冰点: '冰点' };
export const HERO_ZONES = [
  { min: 0, max: 25, key: 'ice', label: '冰点', rawLabel: '冰点', colorVar: '--temp-cool', desc: '恐慌出清期' },
  { min: 25, max: 40, key: 'cold', label: '偏冷', rawLabel: '偏冷', colorVar: '--temp-mid', desc: '偏弱试错期' },
  { min: 40, max: 55, key: 'mid', label: '中性', rawLabel: '中性', colorVar: '--temp-warm', desc: '均衡轮动期' },
  { min: 55, max: 70, key: 'warm', label: '偏热', rawLabel: '偏热', colorVar: '--temp-hot', desc: '主线加速期' },
  { min: 70, max: 100, key: 'hot', label: '过热', rawLabel: '亢奋', colorVar: '--temp-very-hot', desc: '高位亢奋期' },
];
export const EMOTION_WINDOW = 60;
export const PANIC_WINDOW = 250;
export const PCT_MIN_SAMPLE = 5;
export const BREAK_FALLBACK = '20261029';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const TEMP_TIERS = [[70, 'hot', '--temp-very-hot'], [55, 'warm', '--temp-hot'], [40, 'mid', '--temp-warm'], [25, 'cool', '--temp-mid'], [-Infinity, 'cold', '--temp-cool']];
const DIM_ITEM_SHORT = {
  up_ratio: '上涨占比', zt_total: '涨停家数', dt_total: '跌停家数', median_pct: '全A中位',
  height: '最高板', lb2plus: '连板数', promotion: '晋级率', burst: '炸板率',
  amount: '量能比', main_ratio: '主力资金', dragon: '龙虎榜', margin_net: '两融净买', northbound: '北向资金',
  dev20: 'MA20偏离', dev60: 'MA60偏离', gap250: '距250日高',
};
const DIM_ITEM_DIGITS = { zt_total: 0, dt_total: 0, height: 0, lb2plus: 0 };

export function num(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function pctRank(values, value, window, minSample) {
  const v = num(value);
  if (v === null) return null;
  const tail = (values || []).slice(-(window || EMOTION_WINDOW)).map(num).filter((x) => x !== null);
  if (tail.length < (minSample || PCT_MIN_SAMPLE)) return null;
  let below = 0; let equal = 0;
  for (const x of tail) { if (x < v) below += 1; else if (x === v) equal += 1; }
  return (below + 0.5 * equal) / tail.length;
}

export function burstRate(row) {
  const zt = row && num(row.zt_total);
  const ever = row && num(row.zt_ever);
  return (zt == null || ever == null || ever <= 0) ? null : (ever - zt) / ever;
}

export function splitSegments(points, breakDate) {
  const out = [];
  let cur = [];
  for (const p of points || []) {
    const v = num(p.value);
    if (v === null || (breakDate && p.date === breakDate && cur.length > 0)) {
      if (cur.length) out.push(cur);
      cur = [];
      if (v === null) continue;
    }
    cur.push({ date: p.date, value: v });
  }
  if (cur.length) out.push(cur);
  return out;
}

export function decide(score, panic, opts) {
  const s = num(score); const p = num(panic);
  if (s === null) return { key: 'wait', label: '缺读数', why: '情绪指数缺失，不出判定' };
  if (s < 25) {
    if (opts && opts.liveEarly) return { key: 'wait', label: '早盘观察', why: '早盘初期（09:30–09:45）样本波动较大，暂不触发冰点硬警报，待 09:45 后确认' };
    if (p !== null && p < 25) return { key: 'wait', label: '等信号', why: `冰点共振：情绪指数 ${s.toFixed(2)} 与恐慌广度 ${p.toFixed(1)} 同日都 <25，等止跌与放量确认，不接飞刀` };
    return { key: 'hold', label: '不加仓', why: `情绪指数 ${s.toFixed(2)} < 25（冰点档），等止跌信号再谈仓位` };
  }
  if (p !== null && p >= 70) return { key: 'hold', label: '不加仓', why: `恐慌广度 ${p.toFixed(1)} ≥ 70（乐观/过热档），高位不接力` };
  if (s < 55) return { key: 'struct', label: '做结构', why: `情绪指数 ${s.toFixed(2)} 在中性偏冷区间，只做有承接的结构，不做扩散` };
  return { key: 'struct', label: '做结构', why: `情绪指数 ${s.toFixed(2)} ≥ 55（偏热档），持股为主、不追高` };
}

export function bandOf(score) {
  const s = num(score);
  if (s === null) return null;
  const edge = BANDS.find((b) => s >= b[0]) || BANDS[BANDS.length - 1];
  return { label: edge[1], cls: edge[2], lower: edge[0] };
}

export function heroZoneOf(score) {
  const s = num(score);
  if (s === null) return null;
  let idx = HERO_ZONES.length - 1;
  while (idx > 0 && s < HERO_ZONES[idx].min) idx -= 1;
  const z = HERO_ZONES[idx];
  const next = idx < HERO_ZONES.length - 1 ? HERO_ZONES[idx + 1].min : null;
  return { key: z.key, label: z.label, rawLabel: z.rawLabel, colorVar: z.colorVar, lower: z.min, upper: z.max, nextEdge: next, gapToNext: next === null ? null : Math.max(0, next - s), desc: z.desc };
}

export function tempTokenForRatio(ratio01) {
  const r = num(ratio01);
  if (r === null) return { cls: 'miss', colorVar: '--dim' };
  const t = TEMP_TIERS.find((x) => r * 100 >= x[0]);
  return { cls: t[1], colorVar: t[2] };
}

export function buildGaugeGeometry(score) {
  const cx = 160; const cy = 148; const r = 116;
  const trackPath = `M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}`;
  const totalLen = Math.PI * r;
  const s = num(score);
  const clamped = s === null ? null : clamp(s, 0, 100);
  const frac = clamped === null ? 0 : clamped / 100;
  const theta = Math.PI * (1 - frac);
  const pt = (rad, ang) => ({ x: +(cx + rad * Math.cos(ang)).toFixed(2), y: +(cy - rad * Math.sin(ang)).toFixed(2) });
  const nIn = pt(r - 22, theta); const nOut = pt(r + 10, theta);
  const ticks = [0, 25, 40, 55, 70, 100].map((v) => {
    const t = Math.PI * (1 - v / 100);
    const p1 = pt(r - 12, t); const p2 = pt(r + 8, t); const pl = pt(r + 21, t);
    return { val: v, x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y, lx: pl.x, ly: pl.y };
  });
  return {
    viewBox: '0 0 320 178', cx, cy, r, trackPath,
    totalLen: +totalLen.toFixed(2), filledLen: +(clamped === null ? 0 : totalLen * frac).toFixed(2), clamped,
    point: clamped === null ? null : pt(r, theta),
    needle: clamped === null ? null : { x1: nIn.x, y1: nIn.y, x2: nOut.x, y2: nOut.y },
    ticks,
  };
}

export function itemRawText(it, extraBurstRatio) {
  if (!it) return '缺';
  if (it.key === 'burst' && it.raw == null && extraBurstRatio != null) return fmtPct(extraBurstRatio);
  const raw = num(it.raw);
  return raw === null ? '缺' : fmt(raw, DIM_ITEM_DIGITS[it.key] ?? 2) + (it.unit || '');
}

function sortedRowsUpTo(source, maxDate) {
  const arr = Array.isArray(source) ? source : (source ? Object.values(source) : []);
  const cut = maxDate ? String(maxDate) : '';
  return arr.filter((r) => r && r.date && (!cut || String(r.date) <= cut))
    .slice().sort((a, b) => String(a.date).localeCompare(String(b.date)));
}

function histUpToPrev(hist, prev) {
  if (!Array.isArray(hist) || hist.length < 2) return [];
  const idx = prev && prev.date ? hist.findIndex((r) => r && String(r.date) === String(prev.date)) : -1;
  return idx >= 0 ? hist.slice(0, idx + 1) : hist.slice(0, -1);
}

export function buildPrevComparisonModel(opts) {
  const o = opts || {};
  const hist = Array.isArray(o.hist) ? o.hist : [];
  const prev = o.prev || (hist.length > 1 ? hist[hist.length - 2] : null);
  const prevDate = prev && prev.date ? String(prev.date) : null;
  const pdates = o.pdates || null;
  const score = prev ? num(prev.score) : null;
  const prevPanicRow = prevDate && pdates ? (pdates[prevDate] || null) : null;
  const panic = prevPanicRow ? num(prevPanicRow.value) : null;
  const up = prev ? num(prev.up_cnt) : null;
  const down = prev ? num(prev.down_cnt) : null;
  const upPct = (up !== null && down !== null && up + down > 0) ? clamp((up / (up + down)) * 100, 0, 100) : null;
  const breadth = upPct === null ? null : { up: Math.round(up), down: Math.round(down), upPct: +upPct.toFixed(1), downPct: +(100 - upPct).toFixed(1) };

  let volPct = null; let volRatio = null;
  if (prevDate) {
    const qDirect = prevPanicRow ? num(prevPanicRow.q_amount) : null;
    volRatio = prevPanicRow ? num(prevPanicRow.amount_ratio) : null;
    if (qDirect !== null) volPct = +clamp(qDirect, 0, 100).toFixed(1);
    else if (volRatio !== null) {
      const rPct = pctRank(sortedRowsUpTo(pdates, prevDate).map((r) => r.amount_ratio), volRatio, PANIC_WINDOW);
      if (rPct !== null) volPct = +(rPct * 100).toFixed(1);
    } else {
      const hPrev = histUpToPrev(hist, prev);
      const amtKey = prev && num(prev.amount) !== null ? 'amount' : (prev && num(prev.amount_ratio) !== null ? 'amount_ratio' : null);
      if (amtKey && hPrev.length) {
        const pv = num(prev[amtKey]);
        if (amtKey === 'amount_ratio') volRatio = pv;
        const rPct = pctRank(hPrev.map((r) => r[amtKey]), pv, EMOTION_WINDOW);
        if (rPct !== null) volPct = +(rPct * 100).toFixed(1);
      }
    }
  }
  return {
    date: prevDate, score, scorePct: score === null ? null : clamp(score, 0, 100), scoreZone: heroZoneOf(score),
    panic, panicPct: panic === null ? null : clamp(panic, 0, 100), panicZone: heroZoneOf(panic),
    breadth, volume: volPct === null ? null : { pct: volPct, ratio: volRatio, amount: num(o.amtPrev) },
  };
}

function prevRawAndPct(it, ctx) {
  const { prev, prevDate, hPrev, panicPrevRows, prevPanicRow, flowPrevRows, prevFlowRow, dragonSeries } = ctx;
  if (num(it.prev_raw) !== null && num(it.prev_percentile) !== null) {
    return [fmt(num(it.prev_raw), DIM_ITEM_DIGITS[it.key] ?? 2) + (it.unit || ''), num(it.prev_percentile)];
  }
  if (!prev) return null;
  const k = it.key;
  if (k === 'up_ratio') {
    const ratioOf = (r) => { const u = r && num(r.up_cnt); const d = r && num(r.down_cnt); return (u != null && d != null && u + d > 0) ? u / (u + d) : null; };
    const pv = ratioOf(prev);
    return pv === null ? null : [fmt(pv * 100, 2) + '%', pctRank(hPrev.map(ratioOf), pv, EMOTION_WINDOW)];
  }
  if (k === 'zt_total' || k === 'dt_total' || k === 'height' || k === 'lb2plus') {
    const pv = num(prev[k]);
    return pv === null ? null : [fmt(pv, 0) + (it.unit || (k === 'height' ? '板' : '家')), pctRank(hPrev.map((r) => r[k]), pv, EMOTION_WINDOW)];
  }
  if (k === 'burst') {
    const pv = burstRate(prev);
    return pv === null ? null : [fmtPct(pv), pctRank(hPrev.map(burstRate), pv, EMOTION_WINDOW)];
  }
  if (k === 'median_pct' || k === 'amount') {
    const [col, qCol, u] = k === 'median_pct' ? ['median_pct', 'q_median', '%'] : ['amount_ratio', 'q_amount', '×'];
    const pv = prevPanicRow ? num(prevPanicRow[col]) : null;
    if (pv === null) return null;
    const qd = num(prevPanicRow[qCol]);
    return [fmt(pv, 2) + u, qd !== null ? qd / 100 : pctRank(panicPrevRows.map((r) => r[col]), pv, PANIC_WINDOW)];
  }
  if (k === 'main_ratio') {
    const pv = prevFlowRow ? num(prevFlowRow.zc_pct) : null;
    return pv === null ? null : [fmt(pv, 2) + '%', pctRank(flowPrevRows.map((r) => r.zc_pct), pv, PANIC_WINDOW)];
  }
  if (k === 'dragon') {
    const rows = sortedRowsUpTo(Array.isArray(it.history) ? it.history : dragonSeries, prevDate);
    const lastRow = rows.length && String(rows[rows.length - 1].date) === prevDate ? rows[rows.length - 1] : null;
    const valOf = (r) => (!r ? null : (num(r.net_yi) ?? (num(r.net_sum) !== null ? num(r.net_sum) / 1e8 : num(r.value))));
    const pv = valOf(lastRow);
    return pv === null ? null : [fmt(pv, 2) + (it.unit || '亿'), pctRank(rows.map(valOf), pv, PANIC_WINDOW)];
  }
  return null;
}

function computePrevRulerItem(it, ctx) {
  const pair = it ? prevRawAndPct(it, ctx) : null;
  if (!pair) return null;
  const [prevRawText, prevPct01] = pair;
  if (prevPct01 === null) return { prevRawText, prevPct01: null, prevPctText: null, prevHeat01: null, prevHeatPct: null, prevColorVar: null };
  const direct = it.key === 'dt_total';
  const prevHeat01 = it.direction === 'low_hot' ? 1 - prevPct01 : prevPct01;
  const prevHeatPct = Math.round(prevHeat01 * 1000) / 10;
  const prevTone = tempTokenForRatio(prevHeat01);
  return {
    prevRawText, prevPct01, prevPctText: Math.round(prevPct01 * 100) + '%',
    prevHeat01, prevHeatPct, prevColorVar: prevTone.colorVar,
    prevBarPct: direct ? Math.round(prevPct01 * 1000) / 10 : prevHeatPct,
    prevBarColorVar: direct ? '--down' : prevTone.colorVar,
  };
}

export function buildDimRulerModel(dim, opts) {
  const o = opts || {};
  const today = o.today || null;
  const hist = Array.isArray(o.hist) ? o.hist : [];
  const prev = o.prev || (hist.length > 1 ? hist[hist.length - 2] : null);
  const prevDate = prev && prev.date ? String(prev.date) : null;
  const flowPrevRows = prevDate ? sortedRowsUpTo(o.flowSeries, prevDate) : [];
  const prevCtx = {
    prev, prevDate, hPrev: histUpToPrev(hist, prev),
    panicPrevRows: prevDate ? sortedRowsUpTo(o.pdates, prevDate) : [],
    prevPanicRow: prevDate && o.pdates ? (o.pdates[prevDate] || null) : null,
    flowPrevRows, prevFlowRow: prevDate ? (flowPrevRows.find((r) => String(r.date) === prevDate) || null) : null,
    dragonSeries: o.dragonSeries || null,
  };
  const todayBurst = today ? burstRate(today) : null;
  const prevBurst = prev ? burstRate(prev) : null;
  const deltaLookup = {
    zt_total: today && prev ? deltaInfo(today.zt_total, prev.zt_total, 0, ' 家') : null,
    dt_total: today && prev ? deltaInfo(today.dt_total, prev.dt_total, 0, ' 家') : null,
    height: today && prev ? deltaInfo(today.height, prev.height, 0, ' 板') : null,
    lb2plus: today && prev ? deltaInfo(today.lb2plus, prev.lb2plus, 0, ' 家') : null,
    burst: todayBurst !== null && prevBurst !== null ? deltaInfo(todayBurst, prevBurst, 1, 'pp', 100) : null,
  };

  const rulerItems = (Array.isArray(dim && dim.items) ? dim.items : []).map((it) => {
    const pct01 = num(it.percentile);
    const isLowHot = it.direction === 'low_hot';
    const directDisplay = it.key === 'dt_total';
    const heat01 = num(it.oriented) ?? (pct01 === null ? null : (isLowHot ? 1 - pct01 : pct01));
    const heatPct = heat01 === null ? null : Math.round(heat01 * 1000) / 10;
    const tone = tempTokenForRatio(heat01);
    const pm = computePrevRulerItem(it, prevCtx) || {};
    return {
      key: it.key, label: DIM_ITEM_SHORT[it.key] || it.label || it.key, fullLabel: it.label || it.key,
      rawText: itemRawText(it, it.key === 'burst' ? todayBurst : null), pct01, heat01, heatPct,
      barPct: directDisplay ? (pct01 === null ? null : Math.round(pct01 * 1000) / 10) : heatPct,
      barColorVar: directDisplay ? (pct01 === null ? '--dim' : '--down') : tone.colorVar,
      pctText: pct01 === null ? '无分位' : Math.round(pct01 * 100) + '%' + (it.stale ? '·参考' : ''),
      baseText: it.base ? it.base + '日' : '', isLowHot, directDisplay, invertBar: isLowHot && !directDisplay,
      isStale: Boolean(it.stale), isTMinus1: Boolean(it.t_minus_1), used: Boolean(it.used),
      why: it.why || '', colorVar: tone.colorVar, toneCls: tone.cls, delta: deltaLookup[it.key] || null,
      source: it.source || '', asof: it.asof || '', mainNetYi: it.main_net_yi,
      rzNetPctAmt: num(it.rz_net_pct_amt), rzBalYi: num(it.rz_bal_yi),
      prevRawText: pm.prevRawText ?? null, prevPct01: pm.prevPct01 ?? null, prevPctText: pm.prevPctText ?? null,
      prevHeat01: pm.prevHeat01 ?? null, prevHeatPct: pm.prevHeatPct ?? null, prevColorVar: pm.prevColorVar ?? null,
      prevBarPct: pm.prevBarPct ?? null, prevBarColorVar: pm.prevBarColorVar ?? null,
    };
  });

  const score = num(dim && dim.score);
  const dimTone = tempTokenForRatio(score === null ? null : score / 100);
  return {
    key: (dim && dim.key) || '', label: (dim && dim.label) || '', score,
    band: (dim && dim.band) || (score === null ? '缺' : ''),
    nUsed: (dim && dim.n_used) || 0, nTotal: (dim && dim.n_total) || rulerItems.length,
    note: (dim && dim.note) || '', flowCompare: (dim && dim.flow_compare) || '',
    colorVar: dimTone.colorVar, toneCls: dimTone.cls, items: rulerItems,
  };
}

export const fmt = (v, digits = 2) => { const n = num(v); return n === null ? '缺' : n.toFixed(digits); };
export const fmtPct = (ratio, digits = 1) => { const n = num(ratio); return n === null ? '缺' : (n * 100).toFixed(digits) + '%'; };
export function fmtAmt(v) {
  const n = num(v);
  if (n === null) return '缺';
  if (Math.abs(n) >= 1e12) return (n / 1e12).toFixed(4) + ' 万亿';
  return Math.abs(n) >= 1e8 ? (n / 1e8).toFixed(1) + ' 亿' : n.toFixed(0);
}
export function fmtDelta(cur, prev, digits = 2, suffix = '') {
  const a = num(cur); const b = num(prev);
  if (a === null || b === null) return null;
  const d = a - b;
  return (d > 0 ? '+' : '') + d.toFixed(digits) + suffix;
}
export function deltaInfo(cur, prevV, digits = 0, suffix = '', scale = 1) {
  const a = num(cur); const b = num(prevV);
  if (a === null || b === null) return null;
  const dv = (a - b) * scale;
  return { text: (dv > 0 ? '+' : '') + dv.toFixed(digits) + suffix, cls: dv > 0 ? 'thm-up' : (dv < 0 ? 'thm-down' : ''), tip: '昨日 ' + (b * scale).toFixed(digits) + suffix };
}
export function normDate8(d) {
  const s = String(d || '').replace(/-/g, '').trim();
  return /^\d{8}/.test(s) ? s.slice(0, 8) : '';
}
export const md = (date8) => { const s = normDate8(date8); return s.length === 8 ? `${s.slice(4, 6)}-${s.slice(6, 8)}` : String(date8 || ''); };
export const fmtDateDash = (d) => { const s = normDate8(d); return s.length === 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : (d ? String(d) : '—'); };
export const fmtSignedPct = (val, digits = 2) => { const n = num(val); return n === null ? '缺' : (n > 0 ? '+' : '') + n.toFixed(digits) + '%'; };

export function resolveLiveState(emotion, today) {
  const e = emotion || {}; const t = today || {};
  const isLive = Boolean(t.is_live !== undefined ? t.is_live : e.is_live);
  const rawTime = (t.live_time !== undefined && t.live_time !== null && t.live_time !== '') ? t.live_time : e.live_time;
  return {
    isLive, livePhase: String(t.live_phase || e.live_phase || (isLive ? 'INTRADAY' : 'CLOSE')),
    liveTime: (rawTime !== undefined && rawTime !== null && rawTime !== '') ? String(rawTime) : null,
    liveProgress: num(t.live_progress != null ? t.live_progress : e.live_progress),
    liveEarly: Boolean(t.live_early !== undefined ? t.live_early : e.live_early),
  };
}

export function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

export function sec(title, hint, cls) {
  const box = el('div', 'thm-sec card pv-card' + (cls ? ' ' + cls : ''));
  const head = el('div', 'thm-sec-h');
  head.append(el('b', null, title));
  if (hint) head.append(el('span', 'thm-hint', hint));
  box.append(head);
  return box;
}

const NS = 'http://www.w3.org/2000/svg';
export function svgEl(tag, attrs) {
  const node = document.createElementNS(NS, tag);
  for (const k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) node.setAttribute(k, String(attrs[k]));
  return node;
}
