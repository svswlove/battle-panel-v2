// 情绪温度计 · 口径常量、纯函数与 DOM/SVG 工具（从 frontend.js 拆出）

// 五档（与 emotion/engine.BANDS 同值，仅用于刻度条分段与配色，不参与打分）
export const BANDS = [[70, '亢奋', 'hot'], [55, '偏热', 'warm'], [40, '中性', 'mid'], [25, '偏冷', 'cold'], [0, '冰点', 'ice']];
export const BAND_TEXT = { 亢奋: '亢奋', 偏热: '偏热', 中性: '中性', 偏冷: '偏冷', 冰点: '冰点' };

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
 *  三种动作 = 「不加仓 / 做结构 / 等信号」；分歧日按较弱的一侧执行。 */
export function decide(score, panic) {
  const s = num(score);
  const p = num(panic);
  if (s === null) {
    return { key: 'wait', label: '缺读数', why: '情绪指数缺失，不出判定' };
  }
  if (s < 25) {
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

export function md(date8) {
  const s = String(date8 || '');
  return s.length === 8 ? s.slice(4, 6) + '-' + s.slice(6, 8) : s;
}

export function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

export function sec(title, hint) {
  const box = el('div', 'thm-sec');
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
    if (Object.prototype.hasOwnProperty.call(attrs, k)) node.setAttribute(k, String(attrs[k]));
  }
  return node;
}
