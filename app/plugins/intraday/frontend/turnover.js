// intraday 卡 · 两市量能 · 市场广度一体卡（方案A：量能对比 + 累计双线 + 3000家纪律条 + 4档蝴蝶分布 + 涨跌停炸板三胶囊）
import { esc, num, pct, clsUp as cls, fmtAmount } from './format.js';

const DISCIPLINE_UP_TARGET = 3000;
const fmtInt = (v) => { const n = Number(v); return isFinite(n) ? Math.round(n).toLocaleString('en-US') : '—'; };
const fmtSignedDelta = (prefix, d) => {
  const n = Number(d);
  if (!isFinite(n)) return '';
  return `${prefix}${n > 0 ? '+' : (n < 0 ? '−' : '±')}${Math.abs(Math.round(n))}`;
};

export const br880AmountTxt = (breadth) => { const a = breadth?.today?.amount; return a != null ? fmtAmount(a) : '<span class="muted">无数据</span>'; };
export const isClosed = (t) => t?.progress != null && Number(t.progress) >= 1;

export function forecastRowHtml(t) {
  const o = t || {}, prog = o.progress == null ? null : Number(o.progress);
  const total = o.total_amount == null ? null : Number(o.total_amount), fc = o.forecast_full_day_amount == null ? null : Number(o.forecast_full_day_amount);
  let denom = '';
  if (prog != null) {
    const w = (o.estimate_method === 'profile' && total > 0 && fc > 0) ? (total / fc) : null;
    denom = (w != null && w >= 0.005 && w <= 1.05)
      ? ` <span class="src" title="预估 = 今日累计 ÷ 量能进度；量能进度 = 近 20 日同刻累计占全天中位数">量能 ${num(w * 100, 0)}%</span>`
      : ` <span class="src" title="预估 = 今日累计 ÷ 时间进度">时间 ${num(prog * 100, 0)}%</span>`;
  }
  return `<div class="to-kv"><span class="to-lab">预估今日全天${o.estimated ? ' <span class="src">(估算)</span>' : ''}</span><span class="to-val">${fmtAmount(o.forecast_full_day_amount)}${denom}</span></div>`;
}

function deltaBadgeHtml(to, breadth) {
  const t = to || {}, closed = isClosed(t);
  const curAmt = breadth?.today?.amount != null ? Number(breadth.today.amount) : (t.total_amount != null ? Number(t.total_amount) : null);
  const prevReal = t.prev_time_source === 'qmt-1m' && t.prev_same_time_amount != null;
  const prevAmt = prevReal ? Number(t.prev_same_time_amount) : (closed && breadth?.prev?.amount != null ? Number(breadth.prev.amount) : null);
  if (!(curAmt > 0 && prevAmt > 0)) return '';
  const diffAmt = curAmt - prevAmt;
  const diffPct = (prevReal && t.prev_same_time_diff_pct != null) ? Number(t.prev_same_time_diff_pct) : ((diffAmt / prevAmt) * 100);
  const tone = diffPct > 0 ? 'is-up' : (diffPct < 0 ? 'is-dn' : '');
  const sign = diffAmt > 0 ? '+' : (diffAmt < 0 ? '−' : '±');
  return `<span class="to-delta-pill ${tone}" title="较昨日${closed ? '全天' : '同时刻'}成交额增减">${sign}${fmtAmount(Math.abs(diffAmt))} (${pct(diffPct, 1)})</span>`;
}

export function turnoverKvHtml(to, breadth) {
  const t = to || {}, prevReal = t.prev_time_source === 'qmt-1m' && t.prev_same_time_amount != null, closed = isClosed(t);
  const fallbackPrev = closed && !prevReal && breadth?.prev?.amount != null ? Number(breadth.prev.amount) : null;
  const prevTxt = prevReal ? fmtAmount(t.prev_same_time_amount) : (fallbackPrev != null ? fmtAmount(fallbackPrev) : '<span class="muted">无数据</span>');
  const diff = (prevReal && t.prev_same_time_diff_pct != null) ? ` <span class="${cls(t.prev_same_time_diff_pct)}">${pct(t.prev_same_time_diff_pct)}</span>` : '';
  return `<div class="to-kv"><span class="to-lab">${closed ? '今日全天' : '当前累计'} <span class="src">880005</span></span><span class="to-val">${br880AmountTxt(breadth)}</span></div>`
    + `<div class="to-kv"><span class="to-lab">${closed ? '昨日全天' : '昨日同时刻'}</span><span class="to-val">${prevTxt}${diff}</span></div>`
    + (closed ? '' : forecastRowHtml(t))
    + (t.source ? `<div class="src">${esc(t.source)}</div>` : '');
}

export const turnoverCompareHtml = (to, breadth) =>
  `<div class="it-to-card to-c-vol"><div class="it-to-h"><span>成交额对比</span>${deltaBadgeHtml(to, breadth)}</div>${turnoverKvHtml(to, breadth)}</div>`;

export const turnoverFootHtml = (to) => `<div class="src to-foot">${esc(to?.asof || '')}</div>`;

const hm2m = (t) => { const p = String(t == null ? '' : t).split(':'), h = +p[0], m = +p[1]; return (isNaN(h) || isNaN(m)) ? null : h * 60 + m; };
const intraSlot = (m) => (m <= 690 ? m - 570 : 120 + (m - 780));

export function turnoverChart(to) {
  const t = to || {}, pick = (arr) => (arr || []).filter((p) => { const m = hm2m(p.t); return m != null && ((m >= 570 && m <= 690) || (m >= 780 && m <= 900)) && isFinite(Number(p.a)); });
  const st = pick(t.series_today), sp = pick(t.series_prev);
  if (!st.length && !sp.length) return '<p class="muted">成交额分时：暂无数据（盘中累积后显示）</p>';
  const W = 256, H = 64, padX = 4, padY = 5, X = (m) => padX + (intraSlot(m) / 240) * (W - 2 * padX);
  const maxY = Math.max(1, ...st.map((p) => Number(p.a)), ...sp.map((p) => Number(p.a)));
  const baseY = H - padY, Y = (a) => baseY - (Number(a) / maxY) * (H - 2 * padY);
  const path = (arr) => arr.map((p, i) => `${i ? 'L' : 'M'}${num(X(hm2m(p.t)), 1)},${num(Y(p.a), 1)}`).join(' ');
  const midX = num(X(690), 1), pToday = path(st), pPrev = sp.length ? path(sp) : '';
  let areaHtml = '', dotHtml = '';
  if (st.length >= 2) {
    const x0 = num(X(hm2m(st[0].t)), 1), xLast = num(X(hm2m(st[st.length - 1].t)), 1), yLast = num(Y(st[st.length - 1].a), 1);
    areaHtml = `<defs><linearGradient id="it-to-vol-grad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--chart-1)" stop-opacity="0.22"/><stop offset="100%" stop-color="var(--chart-1)" stop-opacity="0.02"/></linearGradient></defs>`
      + `<path class="to-today-area" d="${pToday} L${xLast},${num(baseY, 1)} L${x0},${num(baseY, 1)} Z" fill="url(#it-to-vol-grad)"/>`;
    dotHtml = `<circle class="to-today-dot" cx="${xLast}" cy="${yLast}" r="2.6"/>`;
  }
  return `<svg class="to-chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="今日与昨日累计成交额对比曲线">`
    + `<line x1="${midX}" y1="${padY}" x2="${midX}" y2="${baseY}" class="to-mid"/>${areaHtml}`
    + (pPrev ? `<path class="to-prev" d="${pPrev}"/>` : '')
    + (pToday ? `<path class="to-today" d="${pToday}"/>${dotHtml}` : '')
    + `</svg><div class="to-chart-meta"><span><i class="to-sw-cur"></i>今日 <i class="to-sw-prev"></i>昨日${sp.length ? '' : '(缺)'}</span><span>峰值 ${fmtAmount(maxY)}</span></div>`;
}

export function turnoverBreadthVisualHtml(breadth, dist) {
  const dOk = Boolean(dist && dist.available), bt = breadth?.today || {}, bp = breadth?.prev || {};
  const hasBt = bt.up != null && bt.down != null;
  if (!dOk && !hasBt) return '';

  const up = Number(dOk ? dist.up : bt.up) || 0;
  const down = Number(dOk ? dist.down : bt.down) || 0;
  const rawTotal = Number(dOk ? dist.total : bt.total) || 0;
  const flat = dOk ? (Number(dist.flat) || 0) : (bt.flat != null ? Number(bt.flat) : Math.max(0, rawTotal - up - down));
  const total = Math.max(1, up + flat + down);
  const upPct = ((up / total) * 100).toFixed(1), dnPct = ((down / total) * 100).toFixed(1);
  const gateLeft = Math.min(96, Math.max(4, (DISCIPLINE_UP_TARGET / Math.max(total, DISCIPLINE_UP_TARGET)) * 100)).toFixed(1);
  const gateDiff = up - DISCIPLINE_UP_TARGET;
  const gateNote = gateDiff >= 0
    ? `<span class="to-gate-ok">≥3,000纪律线 (+${fmtInt(gateDiff)}家)</span>`
    : `<span>距 3,000 纪律线差 <b>${fmtInt(Math.abs(gateDiff))}</b> 家</span>`;
  const rightMeta = (dOk && dist.median_pct != null)
    ? `<span>全A中位 <b class="${cls(dist.median_pct)}">${pct(dist.median_pct, 2)}</b></span>`
    : ((bp.up != null && bp.down != null) ? `<span>昨涨 ${fmtInt(bp.up)} / 跌 ${fmtInt(bp.down)}</span>` : `<span>共 ${fmtInt(total)} 只</span>`);

  const triHtml = `<div class="to-tri-box">`
    + `<div class="to-tri-nums"><span class="is-up">上涨 <b>${fmtInt(up)}</b> <em>${upPct}%</em></span><span class="is-flat">平 ${fmtInt(flat)}</span><span class="is-dn"><em>${dnPct}%</em> <b>${fmtInt(down)}</b> 下跌</span></div>`
    + `<div class="to-tri-wrap" title="竖线锚点：上涨 3,000 家开仓纪律线（总样本 ${fmtInt(total)} 只）"><div class="to-tri-bar">`
    + `<span class="to-tri-seg is-up" style="flex:${Math.max(0.01, up)} 1 0%"></span>`
    + `<span class="to-tri-seg is-flat" style="flex:${Math.max(0.01, flat)} 1 0%"></span>`
    + `<span class="to-tri-seg is-dn" style="flex:${Math.max(0.01, down)} 1 0%"></span>`
    + `</div><span class="to-gate-tick" style="left:${gateLeft}%"></span></div>`
    + `<div class="to-tri-sub">${gateNote}${rightMeta}</div></div>`;

  let bflyHtml = '';
  if (dOk && Array.isArray(dist.tiers) && dist.tiers.length) {
    const maxBk = Math.max(1, ...dist.tiers.flatMap((r) => [Number(r.up) || 0, Number(r.down) || 0]));
    bflyHtml = `<div class="to-bfly" role="group" aria-label="全市场4档涨跌幅分布">${dist.tiers.map((r) => {
      const u = Number(r.up) || 0, d = Number(r.down) || 0;
      return `<div class="to-bf-row">`
        + `<span class="to-bf-n${u > 0 ? ' is-up' : ''}">${fmtInt(u)}</span>`
        + `<span class="to-bf-trk is-l"><i class="to-bf-fill is-up" style="--bf:${(u / maxBk).toFixed(4)}"></i></span>`
        + `<span class="to-bf-lbl">${esc(r.label)}</span>`
        + `<span class="to-bf-trk is-r"><i class="to-bf-fill is-dn" style="--bf:${(d / maxBk).toFixed(4)}"></i></span>`
        + `<span class="to-bf-n${d > 0 ? ' is-dn' : ''}">${fmtInt(d)}</span></div>`;
    }).join('')}</div>`;
  } else {
    const msg = dist?.sim_replay
      ? '回放防未来态：1m 历史仅开放指数级涨跌与涨停（880005/880006），个股 4 档分布留空'
      : (dist?.reason || '全市场个股 4 档涨跌分布待实盘快照就绪');
    bflyHtml = `<div class="to-bf-empty">${esc(msg)}</div>`;
  }

  const ztVal = bt.limit_up != null ? Number(bt.limit_up) : (dOk ? Number(dist.limit_up) : null);
  const ztSub = (ztVal != null && bp.limit_up != null) ? fmtSignedDelta('较昨 ', ztVal - Number(bp.limit_up)) : (dOk && dist.st_limit_up ? `非ST · ST+${dist.st_limit_up}` : '880006口径');
  const ztTip = dOk ? `非ST涨停 ${dist.limit_up} 家 · ST涨停 ${dist.st_limit_up ?? 0} 家` : '880006 涨停家数';

  const dtVal = bt.limit_down != null ? Number(bt.limit_down) : (dOk ? Number(dist.limit_down) : null);
  const dtMuted = dtVal == null;
  const dtSub = dtMuted ? (dist?.sim_replay ? '1m 契约留空' : '暂无数据') : (bp.limit_down != null ? fmtSignedDelta('较昨 ', dtVal - Number(bp.limit_down)) : (dOk && dist.st_limit_down ? `非ST · ST+${dist.st_limit_down}` : '非ST口径'));
  const dtTip = dOk ? `非ST跌停 ${dist.limit_down} 家 · ST跌停 ${dist.st_limit_down ?? 0} 家` : '880006 跌停家数';

  const brkMuted = !dOk;
  const brkValHtml = dOk ? `${fmtInt(dist.broken)}${dist.broken_rate != null ? `<small>${num(dist.broken_rate, 0)}%</small>` : ''}` : '—';
  const brkSub = dOk ? `封板率 ${dist.seal_rate != null ? num(dist.seal_rate, 0) + '%' : '—'} · 触板 ${fmtInt(dist.zt_ever)}` : (dist?.sim_replay ? '回放防未来留空' : '需实盘快照');

  const pillsHtml = `<div class="to-pills">`
    + `<div class="to-pill" title="${esc(ztTip)}"><div class="to-pill-top"><span class="to-pill-k">涨停</span><b class="to-pill-v is-up">${ztVal != null ? fmtInt(ztVal) : '—'}</b></div><span class="to-pill-d">${esc(ztSub)}</span></div>`
    + `<div class="to-pill${dtMuted ? ' is-muted' : ''}" title="${esc(dtTip)}"><div class="to-pill-top"><span class="to-pill-k">跌停</span><b class="to-pill-v${dtMuted ? '' : ' is-dn'}">${dtMuted ? '—' : fmtInt(dtVal)}</b></div><span class="to-pill-d">${esc(dtSub)}</span></div>`
    + `<div class="to-pill${brkMuted ? ' is-muted' : ''}" title="曾触涨停未封住家数及炸板率（自适应 5%/10%/20%/30% 涨停价，剔除无涨跌幅新股）"><div class="to-pill-top"><span class="to-pill-k">炸板 · 炸板率</span><b class="to-pill-v">${brkValHtml}</b></div><span class="to-pill-d">${esc(brkSub)}</span></div>`
    + `</div>`;

  return triHtml + bflyHtml + pillsHtml;
}

export function turnoverHtml(to, breadth, opts) {
  const o = opts || {};
  if (o.chart == null && o.breadth == null && o.dist == null) return turnoverCompareHtml(to, breadth) + turnoverFootHtml(to);
  const cards = [turnoverCompareHtml(to, breadth)];
  if (o.chart != null) cards.push(`<div class="it-to-card to-c-chart"><div class="it-to-h"><span>成交额分时</span></div>${o.chart}</div>`);
  const visualBreadth = turnoverBreadthVisualHtml(breadth, o.dist);
  if (visualBreadth) {
    const dOk = Boolean(o.dist && o.dist.available);
    const asofHm = dOk && o.dist.asof ? String(o.dist.asof).slice(11, 16) : (breadth?.today?.date || '');
    const badge = dOk ? `<span class="to-hd-sub">沪深京 ${fmtInt(o.dist.total)}只${asofHm ? ' · ' + esc(asofHm) : ''}</span>` : `<span class="to-hd-sub">${o.dist?.sim_replay ? '880005/880006 回放态' : esc(String(asofHm))}</span>`;
    cards.push(`<div class="it-to-card to-c-breadth"><div class="it-to-h"><span>市场广度 · 涨跌幅分布</span>${badge}</div>${visualBreadth}</div>`);
  } else if (o.breadth != null) {
    cards.push(`<div class="it-to-card to-c-breadth"><div class="it-to-h"><span>涨跌家数 · 涨跌停（今日 ｜ 昨日）</span></div>${o.breadth}</div>`);
  }
  return `<div class="to-cards">${cards.join('')}</div>${turnoverFootHtml(to)}`;
}
