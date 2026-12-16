// 盘中卡 · 冰点监控（两线同轴 0–100，低值=恐慌；禁加均线/平滑）
import { esc, num, clsIt as cls, dShort } from './format.js';

export const PANIC_CLS = { '极冰': 'ice', '冰点': 'cold', '正常': 'normal', '乐观': 'warm', '过热': 'hot' };
const ICE_THRESHOLD = 10;
const ICE_COLD_MAX = 25;
const PANIC_VIEW_KEY = 'it_panic_view';
const PANIC_DAYS = 60;
const GAP_MIN = 3;
const W = 600, H = 150, T = 10, B = 20, IH = H - T - B;
const VOL_MARK = { forecast: '预估', actual: '实际', up_day: '上涨日不计入', no_amount: '无数据', thin_sample: '样本不足' };
const VOL_KIND = { forecast: '预估', actual: '实际' };

let PANIC_VIEW = 'trend';
try { if (localStorage.getItem(PANIC_VIEW_KEY) === 'today') PANIC_VIEW = 'today'; } catch (e) {}

const fmtDate8 = (s) => { const t = String(s || ''); return t.length === 8 ? `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}` : t; };
const yPct = (v) => T + IH * (1 - Math.max(0, Math.min(100, Number(v))) / 100);
const tmin = (t) => {
  const [hh, mm] = String(t).split(':');
  const m = (+hh) * 60 + (+mm);
  return m <= 690 ? Math.max(0, m - 570) : (m >= 780 ? 120 + (m - 780) : 120);
};
const trendPts = (p) => ((p && p.series) || []).filter((x) => x && x.value != null).slice(-PANIC_DAYS);
const dayPts = (p) => ((p && p.intraday_series) || []).filter((x) => x && x.t).slice()
  .sort((a, b) => String(a.t).localeCompare(String(b.t)));
const sgnPct = (v) => `${v >= 0 ? '+' : ''}${num(v, 2)}%`;

const axisSvg = (L, R, xLabs) => [0, 50, 100].map((v) => {
  const y = yPct(v).toFixed(1);
  return `<line x1="${L}" y1="${y}" x2="${W - R}" y2="${y}" stroke="var(--dim)" stroke-opacity="0.16" stroke-width="1"/>`
    + `<text x="${L - 5}" y="${(yPct(v) + 3.5).toFixed(1)}" text-anchor="end" font-size="9" fill="var(--dim)">${v}</text>`;
}).join('') + xLabs.map(([x, anchor, txt]) =>
  `<text x="${x}" y="${H - 5}"${anchor ? ` text-anchor="${anchor}"` : ''} font-size="9" fill="var(--dim)">${txt}</text>`
).join('');

const refLine = (L, R, v, color, op, withLab) => {
  const y = yPct(v).toFixed(1);
  return `<line x1="${L}" y1="${y}" x2="${W - R}" y2="${y}" stroke="${color}" stroke-opacity="${op}" stroke-dasharray="3 3" stroke-width="1"/>`
    + (withLab ? `<text x="${W - R + 5}" y="${(yPct(v) + 3.5).toFixed(1)}" font-size="9" fill="var(--dim)">${v}</text>` : '');
};

const gradLayer = (id, tone, ops, area, y0, L, R, zeroOp) =>
  `<defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1">`
  + `<stop offset="0" stop-color="${tone}" stop-opacity="${ops[0]}"/>`
  + `<stop offset="${ops[1]}" stop-color="${tone}" stop-opacity="${ops[2]}"/>`
  + `<stop offset="1" stop-color="${tone}" stop-opacity="${ops[3]}"/>`
  + `</linearGradient></defs><path d="${area}" fill="url(#${id})" stroke="none"/>`
  + (y0 == null ? '' : `<line x1="${L}" y1="${y0.toFixed(1)}" x2="${W - R}" y2="${y0.toFixed(1)}" stroke="var(--fg)" stroke-opacity="${zeroOp}" stroke-width="1" stroke-dasharray="2 4"/>`);

function panicChart(p, allA) {
  const pts = trendPts(p);
  if (pts.length < 2) return '<p class="it-muted">趋势序列不足（需 ≥2 个交易日）</p>';
  const L = 40, R = 26, iw = W - L - R, n = pts.length, last = pts[n - 1];
  const X = (i) => L + iw * i / (n - 1);
  const LDC = (x) => (x.q_limit_down_count == null ? null : 100 - x.q_limit_down_count);
  const line = (fn) => pts.map((pt, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)} ${yPct(fn(pt) ?? 0).toFixed(1)}`).join(' ');
  const amap = Object.create(null);
  for (const row of ((allA && allA.rows) || [])) if (row && row.date && row.pct != null) amap[String(row.date)] = Number(row.pct);
  let cumPct = 0;
  const pcts = pts.map((pt) => {
    const v = amap[String(pt.date)];
    if (v == null) return null;
    cumPct = (1 + cumPct / 100) * (1 + v / 100) * 100 - 100;
    return Math.round(cumPct * 100) / 100;
  });
  const vals = pcts.filter((v) => v != null);
  let allALayer = '';
  if (vals.length >= 2) {
    const M = Math.max(2, Math.ceil(Math.max(...vals.map(Math.abs)))), Y2 = (v) => T + IH * (1 - (v + M) / (2 * M));
    const idxs = pcts.reduce((a, v, i) => (v != null && a.push(i), a), []), baseY = (T + IH).toFixed(1);
    const area = pcts.map((v, i) => (v == null ? '' : `${i === idxs[0] ? 'M' : 'L'}${X(i).toFixed(1)} ${Y2(v).toFixed(1)}`)).join(' ')
      + ` L ${X(idxs[idxs.length - 1]).toFixed(1)} ${baseY} L ${X(idxs[0]).toFixed(1)} ${baseY} Z`;
    allALayer = gradLayer('it-allA-grad', vals[vals.length - 1] >= 0 ? 'var(--up)' : 'var(--down)', ['0.34', '0.55', '0.14', '0.02'], area, Y2(0), L, R, '0.12');
  }
  const lastLdc = LDC(last), iceDots = pts.map((pt, i) => (pt.value < ICE_THRESHOLD
    ? `<circle cx="${X(i).toFixed(1)}" cy="${yPct(pt.value).toFixed(1)}" r="2.2" fill="var(--danger)"><title>${esc(pt.date)} 恐慌广度 ${num(pt.value, 2)}（极冰）</title></circle>` : '')).join('');
  return `<div class="it-pc-wrap"><svg class="it-pchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="恐慌广度与跌停家数分位（已反向）近 ${n} 个交易日趋势（单轴 0–100，低值=恐慌），叠全A 880008 日涨跌幅">`
    + axisSvg(L, R, [[L, '', esc(dShort(pts[0].date))], [W - R, 'end', esc(dShort(last.date))]])
    + refLine(L, R, 10, 'var(--dim)', '0.5', true) + refLine(L, R, 90, 'var(--dim)', '0.5', true) + allALayer
    + `<path d="${line(LDC)}" fill="none" stroke="var(--accent)" stroke-opacity="0.9" stroke-width="1.2"/>`
    + `<path d="${line((x) => x.value)}" fill="none" stroke="var(--dim)" stroke-width="1.7"/>${iceDots}`
    + (lastLdc != null ? `<circle cx="${X(n - 1).toFixed(1)}" cy="${yPct(lastLdc).toFixed(1)}" r="2.4" fill="var(--accent)"><title>${esc(last.date)} 跌停家数分位 ${num(last.q_limit_down_count, 1)}（反向画为 ${num(lastLdc, 1)}）</title></circle>` : '')
    + `<circle cx="${X(n - 1).toFixed(1)}" cy="${yPct(last.value).toFixed(1)}" r="2.6" fill="var(--dim)"><title>${esc(last.date)} 恐慌广度 ${num(last.value, 2)}</title></circle>`
    + `<g class="it-pc-cur" style="display:none"><line x1="0" y1="${T}" x2="0" y2="${T + IH}" stroke="var(--fg)" stroke-opacity="0.5" stroke-width="1" stroke-dasharray="3 3"/><circle r="3.2" fill="var(--dim)" stroke="var(--card)" stroke-width="1"/><circle r="2.8" fill="var(--accent)"/><circle r="3" fill="var(--up)"/></g>`
    + `</svg><div class="it-pc-tip" hidden></div></div>`;
}

function togglePanicView(host, p, allA, br) {
  PANIC_VIEW = PANIC_VIEW === 'today' ? 'trend' : 'today';
  try { localStorage.setItem(PANIC_VIEW_KEY, PANIC_VIEW); } catch (e) {}
  try {
    const box = host && host.querySelector('.it-pchart-box');
    if (!box) return;
    const holder = document.createElement('div');
    holder.innerHTML = (p && p.ok) ? panicBoxHtml(p, allA) : '';
    if (holder.firstElementChild) { box.replaceWith(holder.firstElementChild); bindPanicCursor(host, p, allA, br); }
  } catch (e) { try { console.error('[intraday] panic view toggle failed', e); } catch (_) {} }
}

function bindSvgCursor(svg, tip, g, pad, onMove) {
  const hide = () => { g.style.display = 'none'; tip.hidden = true; };
  svg.addEventListener('mousemove', (ev) => {
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const x = onMove((ev.clientX - rect.left) * (W / rect.width));
    if (x == null) { hide(); return; }
    g.style.display = ''; tip.hidden = false;
    tip.style.left = `${Math.max(pad, Math.min(rect.width - pad, rect.width * (x / W)))}px`;
  });
  svg.addEventListener('mouseleave', hide);
}

const setDot = (el, show, xf, cy) => {
  if (!el) return;
  el.style.display = show ? '' : 'none';
  if (show) { el.setAttribute('cx', xf); el.setAttribute('cy', cy.toFixed(1)); }
};

function bindTodayCursor(host, p) {
  const wrap = host && host.querySelector('.it-pday .it-pd-wrap');
  const svg = wrap && wrap.querySelector('svg.it-pdchart'), tip = wrap && wrap.querySelector('.it-pc-tip'), g = svg && svg.querySelector('.it-pd-cur');
  const pts = dayPts(p);
  if (!svg || !tip || !g || svg.dataset.tcur === '1' || !pts.length) return;
  svg.dataset.tcur = '1';
  const L = 34, R = 40, iw = W - L - R, X = (t) => L + iw * Math.max(0, Math.min(1, tmin(t) / 240));
  const vline = g.querySelector('line'), dot = g.querySelector('circle');
  bindSvgCursor(svg, tip, g, 110, (vbX) => {
    if (vbX < L - 6 || vbX > W - R + 6) return null;
    const tm = (vbX - L) / iw * 240;
    let best = pts[0], bestD = Infinity;
    for (const x of pts) { const d = Math.abs(tmin(x.t) - tm); if (d < bestD) { bestD = d; best = x; } }
    const x = X(best.t), xf = x.toFixed(1), med = best.median_pct;
    vline.setAttribute('x1', xf); vline.setAttribute('x2', xf);
    setDot(dot, best.value != null, xf, best.value != null ? yPct(best.value) : 0);
    tip.innerHTML = `<b>${esc(best.t)}</b><span>恐慌 <b>${num(best.value, 1)}</b>${best.state ? ' · ' + esc(best.state) : ''}</span>`
      + `<span>跌停 <b>${best.limit_down == null ? '—' : num(best.limit_down, 0) + ' 家'}</b> · 占比 ${best.limit_down_pct == null ? '—' : num(best.limit_down_pct, 3) + '%'}</span>`
      + `<span>上涨 ${best.up_pct == null ? '—' : num(best.up_pct, 2) + '%'} · 全A中位 <b style="color:var(${med == null ? '--dim' : (med >= 0 ? '--up' : '--down')})">${med == null ? '—' : sgnPct(med)}</b></span>`;
    return x;
  });
}

export function bindPanicCursor(host, p, allA, br) {
  bindTodayCursor(host, p);
  const pBox = host && host.querySelector('.it-pchart-box');
  if (pBox && pBox.dataset.pvBound !== '1') {
    pBox.dataset.pvBound = '1';
    pBox.addEventListener('click', () => togglePanicView(host, p, allA, br));
  }
  const box = host && host.querySelector('.it-pc-wrap');
  const svg = box && box.querySelector('svg.it-pchart'), tip = box && box.querySelector('.it-pc-tip'), g = svg && svg.querySelector('.it-pc-cur');
  const pts = trendPts(p);
  if (!svg || !tip || !g || svg.dataset.cur === '1' || pts.length < 2) return;
  svg.dataset.cur = '1';
  const L = 40, R = 26, iw = W - L - R, n = pts.length, X = (i) => L + iw * i / (n - 1);
  const amap = Object.create(null);
  for (const row of ((allA && allA.rows) || [])) if (row && row.date) amap[String(row.date)] = row;
  const pcts = pts.map((pt) => amap[String(pt.date)]?.pct).filter((v) => v != null).map(Number);
  const M = pcts.length >= 2 ? Math.max(2, Math.ceil(Math.max(...pcts.map(Math.abs)))) : null;
  const Y2 = M ? (v) => T + IH * (1 - (Number(v) + M) / (2 * M)) : null;
  const vline = g.querySelector('line'), dots = g.querySelectorAll('circle');
  const green = (v) => (v == null ? '<b>—</b>' : `<b style="color:var(--down)">${num(v, 0)}</b>`);
  bindSvgCursor(svg, tip, g, 122, (vbX) => {
    const i = Math.max(0, Math.min(n - 1, Math.round((vbX - L) / iw * (n - 1))));
    const pt = pts[i], row = amap[String(pt.date)] || null, x = X(i), xf = x.toFixed(1);
    vline.setAttribute('x1', xf); vline.setAttribute('x2', xf);
    setDot(dots[0], true, xf, yPct(pt.value));
    setDot(dots[1], pt.q_limit_down_count != null, xf, yPct(100 - (pt.q_limit_down_count || 0)));
    setDot(dots[2], Boolean(Y2 && row && row.pct != null), xf, Y2 && row && row.pct != null ? Y2(row.pct) : 0);
    const pctTxt = (row && row.pct != null)
      ? `<span>全A 880008 <b style="color:var(${row.pct >= 0 ? '--up' : '--down'})">${sgnPct(row.pct)}</b></span>`
      : '<span style="opacity:.6">全A 无当日数据</span>';
    const luN = pt.limit_up != null ? Number(pt.limit_up)
      : ((br && br.today && String(br.today.date) === String(pt.date) && br.today.limit_up != null) ? Number(br.today.limit_up) : null);
    tip.innerHTML = `<b>${esc(fmtDate8(pt.date))}</b>${pctTxt}`
      + `<span>涨停 <b>${luN == null ? '—' : num(luN, 0)}</b> / 跌停 ${green(pt.limit_down)}</span>`
      + `<span>上涨 <b>${pt.up == null ? '—' : num(pt.up, 0)}</b> / 下跌 ${green(pt.down)}</span>`;
    return x;
  });
}

function panicTodayChart(p) {
  const pts = dayPts(p);
  if (!pts.length) {
    const hint = p && p.mode === 'closed'
      ? '当前处于非连续交易时段（盘前/休市），开盘后按分钟累积当日恐慌走势（09:30–11:30 / 13:00–15:00）。'
      : '盘中按分钟记录恐慌走势（09:30–11:30 / 13:00–15:00），开盘推进或采样点就绪后自动呈现。';
    return `<div class="it-pday"><div class="it-pday-empty">当日走势暂无记录：${hint}</div></div>`;
  }
  const L = 34, R = 40, iw = W - L - R, X = (t) => L + iw * Math.max(0, Math.min(1, tmin(t) / 240));
  let path = '', pen = false, prevMin = null;
  const dots = [];
  for (const x of pts) {
    if (x.value == null) { pen = false; prevMin = null; continue; }
    const curMin = tmin(x.t);
    if (prevMin == null || curMin - prevMin > GAP_MIN) pen = false;
    prevMin = curMin;
    const px = X(x.t).toFixed(1), py = yPct(x.value).toFixed(1);
    path += `${pen ? 'L' : 'M'}${px} ${py} `; pen = true;
    dots.push({ t: x.t, v: x.value, px, py });
  }
  const pcts = pts.map((x) => (x.median_pct == null ? null : Number(x.median_pct)));
  const pvals = pcts.filter((v) => v != null && isFinite(v));
  let allALayer = '', allATxt = '—', pctAxis = '';
  if (pvals.length >= 2) {
    const pmin = Math.min(...pvals), pmax = Math.max(...pvals), span0 = pmax - pmin;
    const pad = span0 < 0.2 ? 0.1 : span0 * 0.08, lo = pmin - pad, hi = pmax + pad;
    const Y2 = (v) => T + IH * (1 - (v - lo) / (hi - lo)), baseY = (T + IH).toFixed(1);
    const segs = []; let run = [], prevM = null;
    pcts.forEach((v, i) => {
      const m = tmin(pts[i].t);
      if (v == null || (prevM != null && m - prevM > GAP_MIN)) { if (run.length) segs.push(run); run = []; }
      prevM = m;
      if (v != null) run.push(i);
    });
    if (run.length) segs.push(run);
    const area = segs.filter((s) => s.length >= 2).map((seg) =>
      seg.map((i, k) => `${k === 0 ? 'M' : 'L'}${X(pts[i].t).toFixed(1)} ${Y2(pcts[i]).toFixed(1)}`).join(' ')
      + ` L ${X(pts[seg[seg.length - 1]].t).toFixed(1)} ${baseY} L ${X(pts[seg[0]].t).toFixed(1)} ${baseY} Z`
    ).join(' ');
    if (area) {
      const lastPct = pvals[pvals.length - 1], stepT = (hi - lo) > 8 ? 2 : ((hi - lo) > 4 ? 1 : 0.5);
      for (let v = Math.ceil(lo / stepT) * stepT; v <= hi + 1e-9; v += stepT) {
        const vv = Math.round(v * 100) / 100;
        pctAxis += `<text x="${W - R + 5}" y="${(Y2(vv) + 3.5).toFixed(1)}" text-anchor="start" font-size="9" fill="var(--dim)">${vv.toFixed(1)}%</text>`;
      }
      allATxt = `${sgnPct(lastPct)}（区间 ${num(pmin, 2)} ~ ${num(pmax, 2)}%）`;
      allALayer = gradLayer('it-pd-alla', lastPct >= 0 ? 'var(--up)' : 'var(--down)', ['0.22', '0.6', '0.09', '0.02'],
        area, (lo <= 0 && hi >= 0) ? Y2(0) : null, L, R, '0.18');
    }
  }
  const valid = pts.filter((x) => x.value != null), last = dots[dots.length - 1] || null;
  const hiPt = valid.length ? valid.reduce((a, b) => (Number(b.value) > Number(a.value) ? b : a)) : null;
  const loPt = valid.length ? valid.reduce((a, b) => (Number(b.value) < Number(a.value) ? b : a)) : null;
  const read = (x) => (x == null ? '—' : `${num(x.value, 1)}（${esc(String(x.t))}）`);
  return `<div class="it-pday"><div class="it-pday-h"><b>${esc(fmtDate8(p.trade_date || ''))}</b>`
    + `<span class="it-pb-state ${PANIC_CLS[p.state] || 'normal'}">${esc(p.state || '—')}</span>`
    + `<span class="it-pday-v">${num(p.value, 1)}</span><span class="it-pday-d">当日走势 ${dots.length} 点</span></div>`
    + `<div class="it-pd-wrap"><svg class="it-pchart it-pdchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="当日恐慌广度走势与当日全A中位（面积）——每分钟一点，低值=恐慌">`
    + allALayer + axisSvg(L, R, [[L, 'start', '09:30'], [X('11:30').toFixed(1), 'middle', '11:30/13:00'], [W - R, 'end', '15:00']])
    + refLine(L, R, ICE_THRESHOLD, 'var(--danger)', '0.55', false) + refLine(L, R, ICE_COLD_MAX, 'var(--warn)', '0.55', false) + refLine(L, R, 90, 'var(--dim)', '0.55', false)
    + `<path d="${path}" fill="none" stroke="var(--dim)" stroke-width="1.7"/>`
    + (last ? `<circle cx="${last.px}" cy="${last.py}" r="2.8" fill="var(--danger)"><title>${esc(last.t)} 恐慌 ${num(last.v, 1)}</title></circle>` : '') + pctAxis
    + `<g class="it-pd-cur" style="display:none"><line x1="0" y1="${T}" x2="0" y2="${H - B}" stroke="var(--fg)" stroke-opacity="0.35" stroke-width="1" stroke-dasharray="3 3"/><circle cx="0" cy="0" r="3" fill="var(--fg)" stroke="var(--card)" stroke-width="1.2"/></g>`
    + `</svg><div class="it-pc-tip" hidden></div></div>`
    + `<div class="it-pday-foot">开盘 ${read(valid[0] || null)} ｜ 最高 ${read(hiPt)} ｜ 最低 ${read(loPt)} ｜ 全A中位 ${allATxt} ｜ 参考线：极冰 &lt;${ICE_THRESHOLD}、冰点 ${ICE_COLD_MAX}、过热 90</div></div>`;
}

function panicBoxHtml(p, allA) {
  if (PANIC_VIEW === 'today') {
    return `<div class="it-pchart-box is-today" title="点击切回近 60 个交易日的趋势图">`
      + `<div class="it-pchart-legend"><span class="it-lg"><i class="lg-panic"></i>当日恐慌走势</span>`
      + `<span>每分钟一点 · 低值=恐慌</span><span>极冰 &lt;${ICE_THRESHOLD} · 冰点 ${ICE_COLD_MAX}</span>`
      + `<span>背景面积 = 全A中位涨跌（红涨绿跌）</span><span>点击切回趋势</span></div>${panicTodayChart(p)}</div>`;
  }
  const allARow = (allA && allA.ok && allA.rows && allA.rows.length) ? allA.rows[allA.rows.length - 1] : null;
  const allAPct = (allARow && allARow.pct != null) ? Number(allARow.pct) : null;
  return `<div class="it-pchart-box" title="点击切换：当日的冰点情况">`
    + `<div class="it-pchart-legend"><span class="it-lg"><i class="lg-panic"></i>恐慌广度</span><span class="it-lg"><i class="lg-ldc"></i>跌停家数分位（反向）</span>`
    + (allAPct == null ? '' : `<span class="it-lg"><i class="lg-alla" style="background:var(--${allAPct >= 0 ? 'up' : 'down'})"></i>全A 880008 <b style="color:var(--${allAPct >= 0 ? 'up' : 'down'})">${sgnPct(allAPct)}</b>（面积=累计）</span>`)
    + `<span class="it-lg"><i class="lg-ice"></i>冰点（&lt;${ICE_THRESHOLD}）</span><span>两线同向：低值=恐慌</span><span>参考线 10 / 90</span><span>近 ${trendPts(p).length} 个交易日</span></div>${panicChart(p, allA)}</div>`;
}

export function panicHtml(p, allA) {
  if (!p) return '<p class="it-muted">恐慌广度加载中…（/api/panic）</p>';
  if (!p.ok) return `<p class="it-muted">恐慌广度暂不可用：${esc(p.error || p.hint || p.detail || 'no data')}</p>`;
  const st = PANIC_CLS[p.state] || 'normal';
  const items = (p.items || []).map((x) => {
    const isVol = x.key === 'amount', nd = isVol ? 3 : ((x.value != null && Math.abs(x.value) < 1) ? 3 : 2);
    const pq = (x.percentile == null || isNaN(x.percentile)) ? 0 : Math.max(0, Math.min(100, Number(x.percentile)));
    const mark = isVol ? (x.state === 'in' ? (VOL_KIND[x.kind] || '') : (VOL_MARK[x.state] || '')) : '';
    const lab = isVol ? `量能（成交额/昨日）${mark ? ' · ' + mark : ''}` : x.label;
    const valDisp = x.value == null ? '—' : `${num(x.value, nd)}${x.unit || ''}`;
    const tip = isVol
      ? `量能 当前 ${x.value == null ? '—' : num(x.value, 3) + '×'}（今日成交额 ÷ 昨日全天额）；同日刻比 ${x.ratio_same_time == null ? '—' : num(x.ratio_same_time, 3) + '×'}（与预估比背离=盘中节奏差异，不改分）${mark ? '；口径：' + mark : ''}；2026-11-19 起量能**不参与打分**，只在冰点区做确认标签${x.confirm ? '（当前：' + x.confirm + '）' : ''}`
      : `${x.label} 当前 ${valDisp}，处于过去 ${num(p.window, 0)} 个交易日分位 ${num(x.percentile, 1)}`;
    return `<div class="it-pitem" style="--pq:${pq.toFixed(1)}%" title="${esc(tip)}">`
      + `<span class="it-pitem-k">${esc(lab)}${x.count != null ? `<span class="it-pitem-c">${num(x.count, 0)} 家</span>` : ''}</span>`
      + `<span class="it-pitem-v ${x.key === 'median' ? cls(x.value) : ''}">${esc(valDisp)}</span>`
      + `<span class="it-pitem-q">${esc(isVol ? (x.confirm || '不参与打分') : `分位 ${num(x.percentile, 1)}`)}</span></div>`;
  }).join('');
  const stg = (p.stage && p.stage.label) ? `${esc(p.stage.label)}（${esc(p.stage.date || '')}）` : '—';
  const modeTxt = p.mode === 'live' ? '（盘中）' : (p.mode === 'close' ? '（收盘）' : '（已收盘）');
  return `<div class="it-panic"><div class="it-panic-hero"><div class="it-panic-lab">恐慌广度</div>`
    + `<div class="it-panic-val ${st}">${num(p.value, 1)}</div><span class="it-pb-state ${st}">${esc(p.state || '—')}</span>`
    + `<div class="it-panic-lab">0–100 · 低值=恐慌</div></div>`
    + `<div class="it-pitems">${items}</div>${panicBoxHtml(p, allA)}</div>`
    + `<div class="it-pfoot"><span>六阶段：<b>${stg}</b></span><span>数据时点：<b>${esc(p.asof || '')}</b>${modeTxt}</span>`
    + `<span>历史分位 <b>${num(p.window, 0)}</b> 日</span><span>来源：<b>${esc(p.source || '')}</b></span></div>`;
}
