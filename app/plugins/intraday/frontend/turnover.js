/**
 * intraday 卡 · 两市成交额（成交额分时 + 成交额对比 + 涨跌家数三卡横向条）。
 * 从旧 audit.js 独立拆出；零裸 hex/rgba、import 期零 DOM 副作用。
 */

import { esc, num, pct, clsUp as cls, fmtAmount } from './format.js';

/** 当前累计成交额读广度 880 的 today.amount */
export function br880AmountTxt(breadth) {
  const a = (breadth && breadth.today) ? breadth.today.amount : null;
  return a != null ? fmtAmount(a) : '<span class="muted">无数据</span>';
}

/** 收盘判定：progress >= 1 */
export function isClosed(t) {
  const p = (t && t.progress != null) ? Number(t.progress) : null;
  return p != null && p >= 1;
}

/** 预估今日全天行（profile 用反解量能进度 w；linear 用时间进度） */
export function forecastRowHtml(t) {
  const o = t || {};
  const prog = (o.progress == null) ? null : Number(o.progress);
  const total = (o.total_amount == null) ? null : Number(o.total_amount);
  const fc = (o.forecast_full_day_amount == null) ? null : Number(o.forecast_full_day_amount);
  let tag = ' <span class="src">(估算)</span>';
  if (!o.estimated) tag = '';
  let denom = '';
  if (prog != null) {
    const w = (o.estimate_method === 'profile' && total > 0 && fc > 0) ? (total / fc) : null;
    if (w != null && w >= 0.005 && w <= 1.05) {
      denom = ' <span class="src" title="预估 = 今日累计 ÷ 量能进度；量能进度 = 近 20 日同刻累计占全天中位数">量能 '
        + num(w * 100, 0) + '%</span>';
    } else {
      denom = ' <span class="src" title="预估 = 今日累计 ÷ 时间进度">时间 '
        + num(prog * 100, 0) + '%</span>';
    }
  }
  return '<div class="to-kv"><span class="to-lab">预估今日全天' + tag + '</span><span class="to-val">'
    + fmtAmount(o.forecast_full_day_amount) + denom + '</span></div>';
}

/** 成交额对比三行 KV（prev_time_source === 'qmt-1m' 才显示同比） */
export function turnoverKvHtml(to, breadth) {
  const t = to || {};
  const prevReal = (t.prev_time_source === 'qmt-1m') && t.prev_same_time_amount != null;
  const diff = (prevReal && t.prev_same_time_diff_pct != null)
    ? ' <span class="' + cls(t.prev_same_time_diff_pct) + '">' + pct(t.prev_same_time_diff_pct) + '</span>'
    : '';
  const closed = isClosed(t);
  return '<div class="to-kv"><span class="to-lab">' + (closed ? '今日全天' : '当前累计')
    + ' <span class="src">880005</span></span>'
    + '<span class="to-val">' + br880AmountTxt(breadth) + '</span></div>'
    + '<div class="to-kv"><span class="to-lab">' + (closed ? '昨日全天' : '昨日同时刻')
    + '</span><span class="to-val">'
    + (prevReal ? fmtAmount(t.prev_same_time_amount) : '<span class="muted">无数据</span>') + diff + '</span></div>'
    + (closed ? '' : forecastRowHtml(t))
    + '<div class="src">' + esc(t.source || '') + '</div>';
}

export function turnoverCompareHtml(to, breadth) {
  return '<div class="it-to-card"><div class="it-to-h">成交额对比</div>' + turnoverKvHtml(to, breadth) + '</div>';
}

export function turnoverFootHtml(to) {
  const t = to || {};
  return '<div class="src">' + esc(t.asof || '') + '</div>';
}

function hm2m(t) {
  const p = String(t == null ? '' : t).split(':');
  const h = +p[0]; const m = +p[1];
  return (isNaN(h) || isNaN(m)) ? null : (h * 60 + m);
}

/** 成交额分时图（今日实线 / 昨日同时刻虚线；仅盘中时段 09:30–11:30 & 13:00–15:00） */
export function turnoverChart(to) {
  const t = to || {};
  const inSession = (m) => (m >= 9 * 60 + 30 && m <= 11 * 60 + 30) || (m >= 13 * 60 && m <= 15 * 60);
  const pick = (arr) => (arr || []).filter((p) => {
    const m = hm2m(p.t);
    return m != null && inSession(m);
  });
  const st = pick(t.series_today);
  const sp = pick(t.series_prev);
  if (!st.length && !sp.length) return '<p class="muted">成交额分时：暂无数据（盘中累积后显示）</p>';
  const W = 240; const H = 56; const pad = 3; const m0 = 9 * 60 + 30; const m1 = 15 * 60;
  const X = (m) => pad + ((m - m0) / (m1 - m0)) * (W - 2 * pad);
  const allA = st.map((p) => p.a).concat(sp.map((p) => p.a));
  const maxY = Math.max(1, ...allA);
  const Y = (a) => H - pad - (a / maxY) * (H - 2 * pad);
  const path = (arr) => (arr || []).map((p, i) => {
    const m = hm2m(p.t);
    return m == null ? null : (i ? 'L' : 'M') + num(X(m), 1) + ',' + num(Y(p.a), 1);
  }).filter(Boolean).join(' ');
  const todayPath = path(st);
  const prevPath = sp.length ? path(sp) : '';
  return '<svg class="to-chart" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none">'
    + '<line x1="' + X(m0 + 120) + '" y1="' + pad + '" x2="' + X(m0 + 120) + '" y2="' + (H - pad) + '" class="to-mid"/>'
    + '<path class="to-prev" d="' + prevPath + '"/><path class="to-today" d="' + todayPath + '"/></svg>'
    + '<div class="src">纵轴峰值 ' + fmtAmount(maxY) + '（归一）'
    + (sp.length ? '' : '｜昨日分时不可得（无数据）') + '</div>';
}

/** 成交额区整块（紧凑横向 3 卡：分时图 / 成交额对比 / 涨跌家数） */
export function turnoverHtml(to, breadth, opts) {
  const o = opts || {};
  if (o.chart == null && o.breadth == null) return turnoverCompareHtml(to, breadth) + turnoverFootHtml(to);
  const cards = [];
  if (o.chart != null) {
    cards.push('<div class="it-to-card to-c-chart"><div class="it-to-h">成交额分时</div>'
      + o.chart + '</div>');
  }
  cards.push('<div class="it-to-card"><div class="it-to-h">成交额对比</div>' + turnoverKvHtml(to, breadth) + '</div>');
  if (o.breadth != null) {
    cards.push('<div class="it-to-card"><div class="it-to-h">涨跌家数 · 涨跌停（今日 ｜ 昨日）</div>'
      + o.breadth + '</div>');
  }
  return '<div class="to-cards">' + cards.join('') + '</div>' + turnoverFootHtml(to);
}
