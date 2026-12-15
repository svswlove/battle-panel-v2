// 情绪温度计 · 口径常量、纯函数、仪表几何模型与 DOM/SVG 工具（import 期零 DOM 副作用）

// 五档（与 emotion/engine.BANDS 同值，仅用于刻度分段与配色，不参与打分）
export const BANDS = [[70, '亢奋', 'hot'], [55, '偏热', 'warm'], [40, '中性', 'mid'], [25, '偏冷', 'cold'], [0, '冰点', 'ice']];
export const BAND_TEXT = { 亢奋: '亢奋', 偏热: '偏热', 中性: '中性', 偏冷: '偏冷', 冰点: '冰点' };

// Hero 温度计五档视觉映射（0–100，语义色全部绑定 themes.css 温度变量）
export const HERO_ZONES = [
  { min: 0, max: 25, key: 'ice', label: '冰点', rawLabel: '冰点', colorVar: '--temp-cool', desc: '恐慌出清期' },
  { min: 25, max: 40, key: 'cold', label: '偏冷', rawLabel: '偏冷', colorVar: '--temp-mid', desc: '偏弱试错期' },
  { min: 40, max: 55, key: 'mid', label: '中性', rawLabel: '中性', colorVar: '--temp-warm', desc: '均衡轮动期' },
  { min: 55, max: 70, key: 'warm', label: '偏热', rawLabel: '偏热', colorVar: '--temp-hot', desc: '主线加速期' },
  { min: 70, max: 100, key: 'hot', label: '过热', rawLabel: '亢奋', colorVar: '--temp-very-hot', desc: '高位亢奋期' },
];

// 分母：情绪侧 60 日滚动 / 恐慌侧 250 日滚动（各自 owner 的既有口径，页面不改）
export const EMOTION_WINDOW = 60;
export const PANIC_WINDOW = 250;
export const PCT_MIN_SAMPLE = 5;

// 断点常量（与 backend.CALIBER_BREAK 同值；/meta 取不到时兜底，页面标注来源）
export const BREAK_FALLBACK = '20261029';

// ---------------------------------------------------------------- 纯函数（导出供 node 单测）
export function num(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/** 分位：窗口含当日，窗口 = 最近 window 个样本；样本 < minSample → null（页面显示「缺」）。
 *  与 emotion/engine.pct_rank 同式：(严格小于 + 0.5×等于) / 样本数。 */
export function pctRank(values, value, window, minSample) {
  const v = num(value);
  if (v === null) return null;
  const w = window || EMOTION_WINDOW;
  const minN = minSample || PCT_MIN_SAMPLE;
  const tail = (values || []).slice(-w).map(num).filter((x) => x !== null);
  if (tail.length < minN) return null;
  let below = 0;
  let equal = 0;
  for (const x of tail) {
    if (x < v) below += 1;
    else if (x === v) equal += 1;
  }
  return (below + 0.5 * equal) / tail.length;
}

/** 炸板率 = (曾涨停 − 涨停) / 曾涨停；缺值或曾涨停 0 → null。 */
export function burstRate(row) {
  if (!row) return null;
  const zt = num(row.zt_total);
  const ever = num(row.zt_ever);
  if (zt === null || ever === null || ever <= 0) return null;
  return (ever - zt) / ever;
}

/** 按缺失日期与断点日切段：返回若干连续点数组，段与段之间不连线。 */
export function splitSegments(points, breakDate) {
  const out = [];
  let cur = [];
  for (const p of points || []) {
    const v = num(p.value);
    const crossed = breakDate && p.date === breakDate && cur.length > 0;
    if (v === null || crossed) {
      if (cur.length) out.push(cur);
      cur = [];
      if (v === null) continue;
    }
    cur.push({ date: p.date, value: v });
  }
  if (cur.length) out.push(cur);
  return out;
}

/** 三态动作：只按今日两个读数判，规则原文写在页面上（展示用，未经回测）。
 *  三种动作 = 「不加仓 / 做结构 / 等信号」；早盘初期（09:30–09:45）<25 走「早盘观察」豁免窗。 */
export function decide(score, panic, opts) {
  const s = num(score);
  const p = num(panic);
  if (s === null) {
    return { key: 'wait', label: '缺读数', why: '情绪指数缺失，不出判定' };
  }
  if (s < 25) {
    if (opts && opts.liveEarly) {
      return {
        key: 'wait',
        label: '早盘观察',
        why: '早盘初期（09:30–09:45）样本波动较大，暂不触发冰点硬警报，待 09:45 后确认',
      };
    }
    if (p !== null && p < 25) {
      return {
        key: 'wait', label: '等信号',
        why: '冰点共振：情绪指数 ' + s.toFixed(2) + ' 与恐慌广度 ' + p.toFixed(1) + ' 同日都 <25，等止跌与放量确认，不接飞刀',
      };
    }
    return { key: 'hold', label: '不加仓', why: '情绪指数 ' + s.toFixed(2) + ' < 25（冰点档），等止跌信号再谈仓位' };
  }
  if (p !== null && p >= 70) {
    return { key: 'hold', label: '不加仓', why: '恐慌广度 ' + p.toFixed(1) + ' ≥ 70（乐观/过热档），高位不接力' };
  }
  if (s < 55) {
    return { key: 'struct', label: '做结构', why: '情绪指数 ' + s.toFixed(2) + ' 在中性偏冷区间，只做有承接的结构，不做扩散' };
  }
  return { key: 'struct', label: '做结构', why: '情绪指数 ' + s.toFixed(2) + ' ≥ 55（偏热档），持股为主、不追高' };
}

export function bandOf(score) {
  const s = num(score);
  if (s === null) return null;
  for (const edge of BANDS) {
    if (s >= edge[0]) return { label: edge[1], cls: edge[2], lower: edge[0] };
  }
  const last = BANDS[BANDS.length - 1];
  return { label: last[1], cls: last[2], lower: last[0] };
}

export function heroZoneOf(score) {
  const s = num(score);
  if (s === null) return null;
  for (let i = HERO_ZONES.length - 1; i >= 0; i -= 1) {
    const z = HERO_ZONES[i];
    if (s >= z.min) {
      const next = i < HERO_ZONES.length - 1 ? HERO_ZONES[i + 1].min : null;
      return {
        key: z.key, label: z.label, rawLabel: z.rawLabel, colorVar: z.colorVar,
        lower: z.min, upper: z.max, nextEdge: next,
        gapToNext: next === null ? null : Math.max(0, next - s), desc: z.desc,
      };
    }
  }
  const first = HERO_ZONES[0];
  return {
    key: first.key, label: first.label, rawLabel: first.rawLabel,
    colorVar: first.colorVar, lower: first.min, upper: first.max,
    nextEdge: 25, gapToNext: 25 - s, desc: first.desc,
  };
}

export function tempTokenForRatio(ratio01) {
  const r = num(ratio01);
  if (r === null) return { cls: 'miss', colorVar: '--dim' };
  const s = r * 100;
  if (s >= 70) return { cls: 'hot', colorVar: '--temp-very-hot' };
  if (s >= 55) return { cls: 'warm', colorVar: '--temp-hot' };
  if (s >= 40) return { cls: 'mid', colorVar: '--temp-warm' };
  if (s >= 25) return { cls: 'cool', colorVar: '--temp-mid' };
  return { cls: 'cold', colorVar: '--temp-cool' };
}

/** Hero 半圆弧温度计 SVG 几何计算（viewBox 320×176，0 在左、100 在右）。 */
export function buildGaugeGeometry(score) {
  const cx = 160;
  const cy = 148;
  const r = 116;
  const startX = cx - r;
  const endX = cx + r;
  const trackPath = 'M ' + startX + ' ' + cy + ' A ' + r + ' ' + r + ' 0 0 1 ' + endX + ' ' + cy;
  const totalLen = Math.PI * r;
  const s = num(score);
  const clamped = s === null ? null : Math.max(0, Math.min(100, s));
  const frac = clamped === null ? 0 : clamped / 100;
  const theta = Math.PI * (1 - frac); // pi (left, 0) -> 0 (right, 100)
  const ptX = cx + r * Math.cos(theta);
  const ptY = cy - r * Math.sin(theta);
  const needleIn = { x: cx + (r - 22) * Math.cos(theta), y: cy - (r - 22) * Math.sin(theta) };
  const needleOut = { x: cx + (r + 10) * Math.cos(theta), y: cy - (r + 10) * Math.sin(theta) };
  const filledLen = clamped === null ? 0 : totalLen * frac;

  const tickVals = [0, 25, 40, 55, 70, 100];
  const ticks = tickVals.map((v) => {
    const t = Math.PI * (1 - v / 100);
    const cos = Math.cos(t);
    const sin = Math.sin(t);
    return {
      val: v,
      x1: +(cx + (r - 12) * cos).toFixed(2),
      y1: +(cy - (r - 12) * sin).toFixed(2),
      x2: +(cx + (r + 8) * cos).toFixed(2),
      y2: +(cy - (r + 8) * sin).toFixed(2),
      lx: +(cx + (r + 21) * cos).toFixed(2),
      ly: +(cy - (r + 21) * sin).toFixed(2),
    };
  });

  return {
    viewBox: '0 0 320 178',
    cx, cy, r,
    trackPath,
    totalLen: +totalLen.toFixed(2),
    filledLen: +filledLen.toFixed(2),
    clamped,
    point: clamped === null ? null : { x: +ptX.toFixed(2), y: +ptY.toFixed(2) },
    needle: clamped === null ? null : { x1: +needleIn.x.toFixed(2), y1: +needleIn.y.toFixed(2), x2: +needleOut.x.toFixed(2), y2: +needleOut.y.toFixed(2) },
    ticks,
  };
}

const DIM_ITEM_SHORT = {
  up_ratio: '上涨占比', zt_total: '涨停家数', dt_total: '跌停家数', median_pct: '全A中位',
  height: '最高板', lb2plus: '连板数', promotion: '晋级率', burst: '炸板率',
  amount: '量能比', main_ratio: '主力资金', dragon: '龙虎榜', margin_net: '两融净买', northbound: '北向资金',
  dev20: 'MA20偏离', dev60: 'MA60偏离', gap250: '距250日高',
};
const DIM_ITEM_DIGITS = { zt_total: 0, dt_total: 0, height: 0, lb2plus: 0 };

export function itemRawText(it, extraBurstRatio) {
  if (!it) return '缺';
  if (it.key === 'burst' && (it.raw === null || it.raw === undefined) && extraBurstRatio !== null && extraBurstRatio !== undefined) {
    return fmtPct(extraBurstRatio);
  }
  const raw = num(it.raw);
  if (raw === null) return '缺';
  const dg = DIM_ITEM_DIGITS[it.key];
  return fmt(raw, dg === undefined ? 2 : dg) + (it.unit || '');
}

function sortedRowsUpTo(source, maxDate) {
  const arr = Array.isArray(source) ? source : (source ? Object.values(source) : []);
  const cut = maxDate ? String(maxDate) : '';
  return arr
    .filter((r) => r && r.date && (!cut || String(r.date) <= cut))
    .slice()
    .sort((a, b) => String(a.date).localeCompare(String(b.date)));
}

function histUpToPrev(hist, prev) {
  if (!Array.isArray(hist) || hist.length < 2) return [];
  if (prev && prev.date) {
    const idx = hist.findIndex((r) => r && String(r.date) === String(prev.date));
    if (idx >= 0) return hist.slice(0, idx + 1);
  }
  return hist.slice(0, -1);
}

/** 计算 Hero 与右侧 KPI 卡片的前一日对比模型（缺值一律返回 null，绝不编造）。 */
export function buildPrevComparisonModel(opts) {
  const o = opts || {};
  const hist = Array.isArray(o.hist) ? o.hist : [];
  const prev = o.prev || (hist.length > 1 ? hist[hist.length - 2] : null);
  const prevDate = prev && prev.date ? String(prev.date) : null;
  const pdates = o.pdates || null;

  const score = prev ? num(prev.score) : null;
  const scoreZone = heroZoneOf(score);
  const scorePct = score === null ? null : Math.max(0, Math.min(100, score));

  const prevPanicRow = prevDate && pdates ? (pdates[prevDate] || null) : null;
  const panic = prevPanicRow ? num(prevPanicRow.value) : null;
  const panicZone = heroZoneOf(panic);
  const panicPct = panic === null ? null : Math.max(0, Math.min(100, panic));

  const up = prev ? num(prev.up_cnt) : null;
  const down = prev ? num(prev.down_cnt) : null;
  let breadth = null;
  if (up !== null && down !== null && (up + down) > 0) {
    const upPct = Math.max(0, Math.min(100, (up / (up + down)) * 100));
    breadth = {
      up: Math.round(up), down: Math.round(down),
      upPct: +upPct.toFixed(1), downPct: +(100 - upPct).toFixed(1),
    };
  }

  let volPct = null;
  let volRatio = null;
  if (prevDate) {
    const panicPrevRows = sortedRowsUpTo(pdates, prevDate);
    const qDirect = prevPanicRow ? num(prevPanicRow.q_amount) : null;
    const ratio = prevPanicRow ? num(prevPanicRow.amount_ratio) : null;
    volRatio = ratio;
    if (qDirect !== null) {
      volPct = +Math.max(0, Math.min(100, qDirect)).toFixed(1);
    } else if (ratio !== null) {
      const rPct = pctRank(panicPrevRows.map((r) => r.amount_ratio), ratio, PANIC_WINDOW);
      if (rPct !== null) volPct = +(rPct * 100).toFixed(1);
    } else {
      const hPrev = histUpToPrev(hist, prev);
      const amtKey = prev && num(prev.amount) !== null ? 'amount'
        : (prev && num(prev.amount_ratio) !== null ? 'amount_ratio' : null);
      if (amtKey && hPrev.length) {
        const pv = num(prev[amtKey]);
        if (amtKey === 'amount_ratio') volRatio = pv;
        const rPct = pctRank(hPrev.map((r) => r[amtKey]), pv, EMOTION_WINDOW);
        if (rPct !== null) volPct = +(rPct * 100).toFixed(1);
      }
    }
  }
  const volume = volPct === null ? null : { pct: volPct, ratio: volRatio, amount: num(o.amtPrev) };

  return { date: prevDate, score, scorePct, scoreZone, panic, panicPct, panicZone, breadth, volume };
}

function computePrevRulerItem(it, ctx) {
  const { prev, prevDate, hPrev, panicPrevRows, prevPanicRow, flowPrevRows, prevFlowRow, dragonSeries } = ctx;
  if (!it) return null;
  let prevRawText = null;
  let prevPct01 = null;
  if (num(it.prev_raw) !== null && num(it.prev_percentile) !== null) {
    const dg = DIM_ITEM_DIGITS[it.key];
    prevRawText = fmt(num(it.prev_raw), dg === undefined ? 2 : dg) + (it.unit || '');
    prevPct01 = num(it.prev_percentile);
  } else if (!prev) {
    return null;
  } else if (it.key === 'up_ratio') {
    const ratioOf = (r) => {
      if (!r) return null;
      const u = num(r.up_cnt);
      const d = num(r.down_cnt);
      return (u !== null && d !== null && (u + d) > 0) ? u / (u + d) : null;
    };
    const pv = ratioOf(prev);
    if (pv === null) return null;
    prevRawText = fmt(pv * 100, 2) + '%';
    prevPct01 = pctRank(hPrev.map(ratioOf), pv, EMOTION_WINDOW);
  } else if (it.key === 'zt_total' || it.key === 'dt_total' || it.key === 'height' || it.key === 'lb2plus') {
    const pv = num(prev[it.key]);
    if (pv === null) return null;
    const unit = it.unit || (it.key === 'height' ? '板' : '家');
    prevRawText = fmt(pv, 0) + unit;
    prevPct01 = pctRank(hPrev.map((r) => r[it.key]), pv, EMOTION_WINDOW);
  } else if (it.key === 'burst') {
    const pv = burstRate(prev);
    if (pv === null) return null;
    prevRawText = fmtPct(pv);
    prevPct01 = pctRank(hPrev.map(burstRate), pv, EMOTION_WINDOW);
  } else if (it.key === 'median_pct') {
    const pv = prevPanicRow ? num(prevPanicRow.median_pct) : null;
    if (pv === null) return null;
    prevRawText = fmt(pv, 2) + '%';
    const qDirect = num(prevPanicRow.q_median);
    prevPct01 = qDirect !== null ? qDirect / 100 : pctRank(panicPrevRows.map((r) => r.median_pct), pv, PANIC_WINDOW);
  } else if (it.key === 'amount') {
    const pv = prevPanicRow ? num(prevPanicRow.amount_ratio) : null;
    if (pv === null) return null;
    prevRawText = fmt(pv, 2) + '×';
    const qDirect = num(prevPanicRow.q_amount);
    prevPct01 = qDirect !== null ? qDirect / 100 : pctRank(panicPrevRows.map((r) => r.amount_ratio), pv, PANIC_WINDOW);
  } else if (it.key === 'main_ratio') {
    const pv = prevFlowRow ? num(prevFlowRow.zc_pct) : null;
    if (pv === null) return null;
    prevRawText = fmt(pv, 2) + '%';
    prevPct01 = pctRank(flowPrevRows.map((r) => r.zc_pct), pv, PANIC_WINDOW);
  } else if (it.key === 'dragon') {
    const src = Array.isArray(it.history) ? it.history : dragonSeries;
    const rows = sortedRowsUpTo(src, prevDate);
    const lastRow = rows.length && String(rows[rows.length - 1].date) === prevDate ? rows[rows.length - 1] : null;
    const valOf = (r) => {
      if (!r) return null;
      const yi = num(r.net_yi);
      if (yi !== null) return yi;
      const ns = num(r.net_sum);
      if (ns !== null) return ns / 1e8;
      return num(r.value);
    };
    const pv = valOf(lastRow);
    if (pv === null) return null;
    prevRawText = fmt(pv, 2) + (it.unit || '亿');
    prevPct01 = pctRank(rows.map(valOf), pv, PANIC_WINDOW);
  } else {
    return null;
  }

  if (prevPct01 === null) {
    return { prevRawText, prevPct01: null, prevPctText: null, prevHeat01: null, prevHeatPct: null, prevColorVar: null };
  }
  const isLowHot = it.direction === 'low_hot';
  const direct = it.key === 'dt_total';
  const prevHeat01 = isLowHot ? 1 - prevPct01 : prevPct01;
  const prevHeatPct = Math.round(prevHeat01 * 1000) / 10;
  const prevTone = tempTokenForRatio(prevHeat01);
  const prevBarPct = direct ? Math.round(prevPct01 * 1000) / 10 : prevHeatPct;
  return {
    prevRawText, prevPct01, prevPctText: Math.round(prevPct01 * 100) + '%',
    prevHeat01, prevHeatPct, prevColorVar: prevTone.colorVar,
    prevBarPct, prevBarColorVar: direct ? '--down' : prevTone.colorVar,
  };
}

/** 将后端维度转为统一水平 250 日分位标尺卡片模型。 */
export function buildDimRulerModel(dim, opts) {
  const o = opts || {};
  const today = o.today || null;
  const hist = Array.isArray(o.hist) ? o.hist : [];
  const prev = o.prev || (hist.length > 1 ? hist[hist.length - 2] : null);
  const prevDate = prev && prev.date ? String(prev.date) : null;
  const hPrev = histUpToPrev(hist, prev);
  const panicPrevRows = prevDate ? sortedRowsUpTo(o.pdates, prevDate) : [];
  const prevPanicRow = prevDate && o.pdates ? (o.pdates[prevDate] || null) : null;
  const flowPrevRows = prevDate ? sortedRowsUpTo(o.flowSeries, prevDate) : [];
  const prevFlowRow = prevDate ? (flowPrevRows.find((r) => String(r.date) === prevDate) || null) : null;
  const prevCtx = {
    prev, prevDate, hPrev, panicPrevRows, prevPanicRow, flowPrevRows, prevFlowRow,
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

  const items = Array.isArray(dim && dim.items) ? dim.items : [];
  const rulerItems = items.map((it) => {
    const pct01 = num(it.percentile);
    const isLowHot = it.direction === 'low_hot';
    const directDisplay = it.key === 'dt_total';
    const invertBar = isLowHot && !directDisplay;
    const heat01 = num(it.oriented) !== null ? num(it.oriented)
      : (pct01 === null ? null : (isLowHot ? 1 - pct01 : pct01));
    const heatPct = heat01 === null ? null : Math.round(heat01 * 1000) / 10;
    const barPct = directDisplay ? (pct01 === null ? null : Math.round(pct01 * 1000) / 10) : heatPct;
    const tone = tempTokenForRatio(heat01);
    const barColorVar = directDisplay ? (pct01 === null ? '--dim' : '--down') : tone.colorVar;
    const d = deltaLookup[it.key] || null;
    const rawText = itemRawText(it, it.key === 'burst' ? todayBurst : null);
    const baseText = it.base ? it.base + '日' : '';
    const pctText = pct01 === null ? '无分位' : Math.round(pct01 * 100) + '%' + (it.stale ? '·参考' : '');
    const prevMeta = computePrevRulerItem(it, prevCtx);
    return {
      key: it.key, label: DIM_ITEM_SHORT[it.key] || it.label || it.key, fullLabel: it.label || it.key,
      rawText, pct01, heat01, heatPct, barPct, barColorVar, pctText, baseText,
      isLowHot, directDisplay, invertBar,
      isStale: Boolean(it.stale), isTMinus1: Boolean(it.t_minus_1), used: Boolean(it.used),
      why: it.why || '', colorVar: tone.colorVar, toneCls: tone.cls, delta: d,
      source: it.source || '', asof: it.asof || '', mainNetYi: it.main_net_yi,
      rzNetPctAmt: num(it.rz_net_pct_amt), rzBalYi: num(it.rz_bal_yi),
      prevRawText: prevMeta ? prevMeta.prevRawText : null,
      prevPct01: prevMeta ? prevMeta.prevPct01 : null,
      prevPctText: prevMeta ? prevMeta.prevPctText : null,
      prevHeat01: prevMeta ? prevMeta.prevHeat01 : null,
      prevHeatPct: prevMeta ? prevMeta.prevHeatPct : null,
      prevColorVar: prevMeta ? prevMeta.prevColorVar : null,
      prevBarPct: prevMeta ? prevMeta.prevBarPct : null,
      prevBarColorVar: prevMeta ? prevMeta.prevBarColorVar : null,
    };
  });

  const score = num(dim && dim.score);
  const dimTone = tempTokenForRatio(score === null ? null : score / 100);
  return {
    key: (dim && dim.key) || '',
    label: (dim && dim.label) || '',
    score,
    band: (dim && dim.band) || (score === null ? '缺' : ''),
    nUsed: (dim && dim.n_used) || 0,
    nTotal: (dim && dim.n_total) || rulerItems.length,
    note: (dim && dim.note) || '',
    flowCompare: (dim && dim.flow_compare) || '',
    colorVar: dimTone.colorVar,
    toneCls: dimTone.cls,
    items: rulerItems,
  };
}

// ---------------------------------------------------------------- 展示格式化
export function fmt(v, digits) {
  const n = num(v);
  if (n === null) return '缺';
  return n.toFixed(digits === undefined ? 2 : digits);
}

export function fmtPct(ratio, digits) {
  const n = num(ratio);
  if (n === null) return '缺';
  return (n * 100).toFixed(digits === undefined ? 1 : digits) + '%';
}

export function fmtAmt(v) {
  const n = num(v);
  if (n === null) return '缺';
  if (Math.abs(n) >= 1e12) return (n / 1e12).toFixed(4) + ' 万亿';
  if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(1) + ' 亿';
  return n.toFixed(0);
}

export function fmtDelta(cur, prev, digits, suffix) {
  const a = num(cur);
  const b = num(prev);
  if (a === null || b === null) return null;
  const d = a - b;
  const sign = d > 0 ? '+' : '';
  return sign + d.toFixed(digits === undefined ? 2 : digits) + (suffix || '');
}

export function deltaInfo(cur, prevV, digits, suffix, scale) {
  const a = num(cur);
  const b = num(prevV);
  if (a === null || b === null) return null;
  const k = scale === undefined ? 1 : scale;
  const dg = digits === undefined ? 0 : digits;
  const sfx = suffix || '';
  const dv = (a - b) * k;
  return {
    text: (dv > 0 ? '+' : '') + dv.toFixed(dg) + sfx,
    cls: dv > 0 ? 'thm-up' : (dv < 0 ? 'thm-down' : ''),
    tip: '昨日 ' + (b * k).toFixed(dg) + sfx,
  };
}

export function md(date8) {
  const s = normDate8(date8);
  return s.length === 8 ? s.slice(4, 6) + '-' + s.slice(6, 8) : String(date8 || '');
}

export function normDate8(d) {
  const s = String(d || '').replace(/-/g, '').trim();
  return /^\d{8}/.test(s) ? s.slice(0, 8) : '';
}

export function fmtDateDash(d) {
  const s = normDate8(d);
  return s.length === 8 ? s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8) : (d ? String(d) : '—');
}

export function fmtSignedPct(val, digits) {
  const n = num(val);
  if (n === null) return '缺';
  const dg = digits === undefined ? 2 : digits;
  return (n > 0 ? '+' : '') + n.toFixed(dg) + '%';
}

/** 归一化 emotion v2.0 实时态字段（today 优先，兼容顶层与老 v1.1 payload）。 */
export function resolveLiveState(emotion, today) {
  const e = emotion || {};
  const t = today || {};
  const isLive = Boolean(t.is_live !== undefined ? t.is_live : e.is_live);
  const livePhase = String(t.live_phase || e.live_phase || (isLive ? 'INTRADAY' : 'CLOSE'));
  const rawTime = (t.live_time !== undefined && t.live_time !== null && t.live_time !== '')
    ? t.live_time : e.live_time;
  const liveTime = (rawTime !== undefined && rawTime !== null && rawTime !== '') ? String(rawTime) : null;
  const rawProg = (t.live_progress !== undefined && t.live_progress !== null)
    ? t.live_progress : e.live_progress;
  const liveProgress = num(rawProg);
  const liveEarly = Boolean(t.live_early !== undefined ? t.live_early : e.live_early);
  return { isLive, livePhase, liveTime, liveProgress, liveEarly };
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
  for (const k in attrs) {
    if (Object.prototype.hasOwnProperty.call(attrs, k)) {
      if (k === 'style') node.setAttribute('style', String(attrs[k]));
      else node.setAttribute(k, String(attrs[k]));
    }
  }
  return node;
}
