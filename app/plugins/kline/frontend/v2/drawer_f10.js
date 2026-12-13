/**
 * K线 v2 右侧检查器 · F10 基本面 Tab（估值分位 / 12季净利+年度虚影 / 主力资金 / 股东户数 / 两融 / 风险预测）。
 * 纯 ESM，Node 可导入；零裸色值，Canvas 经 theme.js readPalette + withCanvasAlpha 绘制并响应主题切换。
 */

import { isStockCode } from './store.js?v=0.9.72';
import { readPalette, watchTheme, withCanvasAlpha } from './theme.js?v=0.9.72';

const SCOPE = 'drawer_f10';
const FONT_SM = '9px "Microsoft YaHei UI", system-ui, sans-serif';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };

const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ESC_MAP[c]);
const fmtYi = (v) => (!isNum(v) || Number(v) <= 0 ? '—' : (((Number(v) / 1e8) >= 100 ? (Number(v) / 1e8).toFixed(1) : (Number(v) / 1e8).toFixed(2)) + '亿'));
const fmtNet = (v) => (!isNum(v) ? '—' : ((Number(v) > 0 ? '+' : '') + (Number(v) / 1e8).toFixed(2) + '亿'));
const fmtRatio = (v) => (!isNum(v) ? '—' : ((Number(v) > 0 ? '+' : '') + Number(v).toFixed(2) + '%'));
const fmtInt = (v) => (isNum(v) ? String(Math.round(Number(v))) : '—');
const fmtPct = (v) => (isNum(v) ? Number(v).toFixed(1) + '%' : '—');
const netCls = (v) => (!isNum(v) ? '' : (Number(v) > 0 ? 'is-up' : (Number(v) < 0 ? 'is-down' : '')));
const fmtDate = (v) => (v ? String(v) : '—');
const fmtAxis = (v) => (!Number.isFinite(v) ? '' : (Math.abs(v) >= 100 ? String(Math.round(v)) : v.toFixed(1)));
const qOfMonth = (rq) => ({ 3: 1, 6: 2, 9: 3, 12: 4 }[parseInt(String(rq || '').slice(5, 7), 10)] || 0);
const shortYear = (rq) => String(rq || '').slice(2, 4);

/** 刷新时间口语化：刚刚 / N分钟前 / N小时前 / N天前（精确时间保留在 title）。 */
export function relAsof(v, nowMs) {
  const s = String(v == null ? '' : v).trim();
  if (!s) return '';
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?$/.exec(s);
  if (!m) return s;
  const t = new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0)).getTime();
  if (!Number.isFinite(t)) return s;
  const min = Math.floor(Math.max(0, (nowMs == null ? Date.now() : nowMs) - t) / 60000);
  if (min < 1) return '刚刚';
  if (min < 60) return min + '分钟前';
  const hr = Math.floor(min / 60);
  return hr < 24 ? (hr + '小时前') : (Math.floor(hr / 24) + '天前');
}

/** 按年度分组并融合后端 24 季 years 聚合，判断 4 季齐全的完整年度用于绘制虚影柱。 */
export function perfGroups(periods, years) {
  const yrs = years || {};
  const byYear = Object.create(null);
  const order = [];
  periods.forEach((p) => { if (!byYear[p.year]) { byYear[p.year] = []; order.push(p.year); } byYear[p.year].push(p); });
  order.sort((a, b) => a - b);
  return order.map((y) => {
    const items = byYear[y].slice().sort((a, b) => (a.q || 0) - (b.q || 0));
    let vSum = 0; let vCount = 0; const qs = [];
    items.forEach((it) => { if (isNum(it.net)) { vSum += Number(it.net); vCount += 1; if (it.q) qs.push(it.q); } });
    qs.sort((a, b) => a - b);
    const agg = yrs[String(y)];
    const count = (agg && isNum(agg.count)) ? Number(agg.count) : vCount;
    const sum = (agg && isNum(agg.sum)) ? Number(agg.sum) : (vCount ? vSum : null);
    const complete = count === 4 && sum !== null;
    return { year: y, items, sum, count, visCount: vCount, qs, complete, partial: complete && vCount < 4 };
  });
}

function setupCanvas(cv, fallbackH) {
  if (!cv) return null;
  const doc = cv.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const win = (doc && doc.defaultView) || (typeof window !== 'undefined' ? window : null);
  const dpr = (win && win.devicePixelRatio) || 1;
  const W = cv.clientWidth || 276; const H = cv.clientHeight || fallbackH;
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  const g = typeof cv.getContext === 'function' ? cv.getContext('2d') : null;
  if (!g) return null;
  g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  return { g, W, H, pal: readPalette(doc) };
}

function fillRoundRect(g, x, y, w, h, r) {
  if (w <= 0 || h <= 0) return;
  if (typeof g.roundRect === 'function') { g.beginPath(); g.roundRect(x, y, w, h, r); g.fill(); } else g.fillRect(x, y, w, h);
}
function strokeSeg(g, col, alpha, x1, y1, x2, y2, lw) {
  withCanvasAlpha(g, alpha, () => { g.strokeStyle = col; g.lineWidth = lw || 1; g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke(); });
}
function bindBarHover(cv, n, tipOf) {
  if (!cv || cv.__f10HoverBound) return;
  cv.__f10HoverBound = true;
  cv.addEventListener('mousemove', (ev) => {
    const box = cv.getBoundingClientRect();
    const x = ev.clientX - box.left; const y = ev.clientY - box.top;
    let tip = null;
    try { if (typeof cv.__tipOf === 'function') tip = cv.__tipOf(x, y); } catch (e) { tip = null; }
    if (tip == null) { const idx = typeof cv.__geom === 'function' ? cv.__geom(x) : -1; tip = (idx >= 0 && idx < n && typeof tipOf === 'function') ? (tipOf(idx) || '') : ''; }
    cv.title = tip || '';
  }, { passive: true });
  cv.addEventListener('mouseleave', () => { cv.title = ''; }, { passive: true });
}

function drawPerf(cv, periods, years) {
  if (!cv || !Array.isArray(periods) || !periods.length) return;
  const ctx = setupCanvas(cv, 112);
  if (!ctx) return;
  const { g, W, H, pal } = ctx;
  const groups = perfGroups(periods, years);
  const flat = []; const gi = [];
  groups.forEach((grp, i) => grp.items.forEach((it) => { flat.push(it); gi.push(i); }));
  const n = flat.length;
  const plotL = 30; const plotR = W - 3; const plotT = 18; const plotB = H - 14;
  if (!n || plotR - plotL < 10 || plotB - plotT < 10) return;
  const slot = (plotR - plotL) / n;
  cv.__geom = (x) => (x < plotL || x > plotR ? -1 : Math.min(n - 1, Math.floor((x - plotL) / slot)));

  let maxV = 0; let minV = 0;
  groups.forEach((grp) => { if (grp.complete) { maxV = Math.max(maxV, grp.sum); minV = Math.min(minV, grp.sum); } });
  flat.forEach((p) => { if (isNum(p.net)) { maxV = Math.max(maxV, Number(p.net)); minV = Math.min(minV, Number(p.net)); } });
  if (!(maxV > minV)) { maxV = 1; minV = 0; }
  maxV += (maxV - minV) * 0.08;
  const yAt = (vv) => plotB - (plotB - plotT) * ((vv - minV) / (maxV - minV));

  const barW = Math.max(3, slot * 0.55); const baseY = yAt(0);
  const ghostRects = []; const ghostSpecs = []; let ghostIdx = 0;
  g.font = FONT_SM;
  groups.forEach((grp, i) => {
    if (!grp.complete) return;
    const first = gi.indexOf(i); const last = gi.lastIndexOf(i);
    if (first < 0) return;
    const x0 = plotL + slot * first + slot * 0.06; const x1 = plotL + slot * (last + 1) - slot * 0.06;
    if (x1 - x0 <= 1) return;
    const ySum = yAt(grp.sum); const gTop = Math.min(ySum, baseY); const gH = Math.max(1, Math.abs(baseY - ySum));
    const col = grp.sum >= 0 ? pal.up : pal.down;
    const lbl = grp.sum.toFixed(2) + '亿';
    const tw = g.measureText ? g.measureText(lbl).width : lbl.length * 5.5;
    const lx = Math.max(plotL + tw / 2 + 2, Math.min(plotR - tw / 2 - 1, (x0 + x1) / 2));
    const ly = Math.max(11, gTop - 2 - ((ghostIdx % 2) ? 10 : 0));
    ghostSpecs.push({ x0, x1, gTop, gH, col, lbl, lx, ly });
    ghostRects.push({ x0, x1, yTop: gTop, sum: grp.sum, count: grp.count, visCount: grp.visCount, year: grp.year, partial: !!grp.partial });
    ghostIdx += 1;
  });

  g.textAlign = 'right'; g.textBaseline = 'middle';
  for (let t = 0; t <= 3; t += 1) {
    const tv = minV + (maxV - minV) * (t / 3); const ty = yAt(tv);
    strokeSeg(g, pal.line, 0.20, plotL, Math.round(ty) + 0.5, plotR, Math.round(ty) + 0.5);
    const skipTop = t === 3 && (ty < 12 || ghostSpecs.some((gs) => Math.abs(ty - gs.ly) < 12));
    if (!skipTop) { g.fillStyle = pal.dim; g.fillText(fmtAxis(tv), plotL - 4, ty); }
  }
  g.textAlign = 'left'; g.textBaseline = 'top'; g.fillStyle = pal.dim; g.fillText('亿', 1, 0);

  ghostSpecs.forEach((gs) => {
    withCanvasAlpha(g, 0.12, () => { g.fillStyle = gs.col; fillRoundRect(g, gs.x0, gs.gTop, gs.x1 - gs.x0, gs.gH, 2); });
    g.textAlign = 'center'; g.textBaseline = 'bottom'; g.fillStyle = gs.col;
    g.fillText(gs.lbl, gs.lx, gs.ly);
  });

  flat.forEach((p, i) => {
    if (!isNum(p.net)) return;
    const cx = plotL + slot * (i + 0.5); const y2 = yAt(Number(p.net));
    const col = isNum(p.yoy_net) ? (Number(p.yoy_net) >= 0 ? pal.up : pal.down) : pal.dim;
    withCanvasAlpha(g, 0.85, () => { g.fillStyle = col; g.fillRect(cx - barW / 2, Math.min(y2, baseY), barW, Math.max(1, Math.abs(baseY - y2))); });
  });

  withCanvasAlpha(g, 0.55, () => {
    g.setLineDash([3, 3]); g.strokeStyle = pal.line; g.lineWidth = 1;
    for (let i = 1; i < n; i += 1) {
      if (flat[i].year === flat[i - 1].year) continue;
      const bx = Math.round(plotL + slot * i) + 0.5;
      g.beginPath(); g.moveTo(bx, plotT); g.lineTo(bx, plotB); g.stroke();
    }
  });
  strokeSeg(g, pal.line, 0.35, plotL, Math.round(plotB) + 0.5, plotR, Math.round(plotB) + 0.5);
  g.textAlign = 'center'; g.textBaseline = 'top';
  const lblEvery = slot >= 16 ? 1 : 2;
  for (let i = 0; i < n; i += 1) {
    const cx = plotL + slot * (i + 0.5);
    const newYr = i === 0 || flat[i].year !== flat[i - 1].year;
    strokeSeg(g, pal.line, newYr ? 0.55 : 0.30, Math.round(cx) + 0.5, plotB, Math.round(cx) + 0.5, plotB + (newYr ? 4 : 2));
    if (!newYr && lblEvery > 1 && (i % lblEvery) !== 0) continue;
    g.fillStyle = pal.dim; g.fillText(newYr ? shortYear(flat[i].rq) : ('Q' + flat[i].q), cx, plotB + 4);
  }
  cv.__tipOf = (x, y) => {
    for (let k = 0; k < ghostRects.length; k += 1) {
      const r = ghostRects[k];
      if (x >= r.x0 && x <= r.x1 && y >= r.yTop - 14 && y <= plotB) {
        const note = r.partial ? `（合计取自最近 24 季聚合，${r.count - r.visCount} 个季度在显示窗口外未画柱）` : '（虚影=年度合计，实柱=单季）';
        return `${r.year}年 · 四季度净利合计 ${r.sum.toFixed(2)}亿 · ${r.count}季${note}`;
      }
    }
    return null;
  };
}

function drawGdhs(cv, periods) {
  if (!cv || !Array.isArray(periods) || periods.length < 2) return;
  const ctx = setupCanvas(cv, 72);
  if (!ctx) return;
  const { g, W, H, pal } = ctx;
  const n = periods.length; const plotL = 3; const plotR = W - 3; const plotT = 12; const plotB = H - 14;
  if (plotR - plotL < 10 || plotB - plotT < 10) return;
  const slot = (plotR - plotL) / n;
  cv.__geom = (x) => (x < plotL || x > plotR ? -1 : Math.min(n - 1, Math.floor((x - plotL) / slot)));

  const hs = periods.map((p) => (isNum(p.holders) ? Number(p.holders) : null));
  const ps = periods.map((p) => (isNum(p.close) ? Number(p.close) : null));
  const hNums = hs.filter((x) => x !== null);
  if (!hNums.length) return;
  const hMax = Math.max(...hNums); const hMin = Math.min(...hNums);
  const hBase = Math.max(0, hMin - (hMax - hMin > 0 ? (hMax - hMin) : (hMax || 1)) * 0.15);
  const hAt = (v) => plotB - (plotB - plotT) * ((v - hBase) / ((hMax - hBase) || 1));
  const pNums = ps.filter((x) => x !== null);
  const pMin = pNums.length ? Math.min(...pNums) : 0;
  const pMax = pNums.length && Math.max(...pNums) > pMin ? Math.max(...pNums) : pMin + 1;
  const pAt = (v) => plotB - (plotB - plotT) * ((v - pMin) / (pMax - pMin));

  const barW = Math.max(3, slot * 0.55);
  hs.forEach((hVal, i) => {
    if (hVal === null) return;
    const cx = plotL + slot * (i + 0.5); const ty = hAt(hVal); const chg = periods[i].chg_pct;
    const col = isNum(chg) ? (Number(chg) >= 0 ? pal.up : pal.down) : pal.line;
    withCanvasAlpha(g, isNum(chg) ? 0.55 : 0.45, () => { g.fillStyle = col; g.fillRect(cx - barW / 2, ty, barW, Math.max(1, plotB - ty)); });
  });

  g.strokeStyle = pal.warn; g.lineWidth = 1.8; g.lineJoin = 'round'; g.beginPath();
  let started = false;
  ps.forEach((pv, i) => {
    if (pv === null) { started = false; return; }
    const px = plotL + slot * (i + 0.5); const py = pAt(pv);
    if (!started) { g.moveTo(px, py); started = true; } else g.lineTo(px, py);
  });
  g.stroke();
  g.fillStyle = pal.warn;
  ps.forEach((pv, i) => { if (pv !== null) { g.beginPath(); g.arc(plotL + slot * (i + 0.5), pAt(pv), 1.8, 0, Math.PI * 2); g.fill(); } });

  g.font = FONT_SM; g.textAlign = 'left'; g.textBaseline = 'top';
  g.fillStyle = pal.dim; g.fillText('户数', plotL, 0);
  g.fillStyle = pal.warn; g.fillRect(plotL + 22, 3, 8, 2); g.fillText('股价', plotL + 33, 0);
  strokeSeg(g, pal.line, 0.35, plotL, Math.round(plotB) + 0.5, plotR, Math.round(plotB) + 0.5);
  g.textAlign = 'center'; g.textBaseline = 'top';
  const lblEvery = slot >= 16 ? 1 : 2;
  for (let i = 0; i < n; i += 1) {
    const newYr = i === 0 || String(periods[i].rq).slice(0, 4) !== String(periods[i - 1].rq).slice(0, 4);
    if (!newYr && lblEvery > 1 && (i % lblEvery) !== 0) continue;
    const q = qOfMonth(periods[i].rq);
    const lbl = newYr ? shortYear(periods[i].rq) : (q ? ('Q' + q) : (parseInt(String(periods[i].rq).slice(5, 7), 10) + '月'));
    g.fillStyle = pal.dim; g.fillText(lbl, plotL + slot * (i + 0.5), plotB + 4);
  }
}

function drawRzrq(cv, rows) {
  if (!cv || !Array.isArray(rows) || rows.length < 2) return;
  const ctx = setupCanvas(cv, 72);
  if (!ctx) return;
  const { g, W, H, pal } = ctx;
  const vals = rows.map((r) => (isNum(r && r.rz_balance) ? Number(r.rz_balance) : null));
  const nums = vals.filter((v) => v !== null);
  if (nums.length < 2) return;
  let lo = Math.min(...nums); let hi = Math.max(...nums);
  if (!(hi > lo)) { lo -= 1; hi += 1; }
  const pad = 6;
  const xAt = (i) => pad + (W - pad * 2) * (i / (vals.length - 1));
  const yAt = (v) => H - pad - (H - pad * 2) * ((v - lo) / (hi - lo));
  cv.__geom = (x) => (x < pad || x > W - pad ? -1 : Math.max(0, Math.min(vals.length - 1, Math.round(((x - pad) / Math.max(1, W - pad * 2)) * (vals.length - 1)))));
  strokeSeg(g, pal.line, 0.25, pad, H - pad, W - pad, H - pad);
  const col = nums[nums.length - 1] >= nums[nums.length - 2] ? pal.up : pal.down;
  withCanvasAlpha(g, 0.85, () => {
    g.strokeStyle = col; g.lineWidth = 1.6; g.beginPath();
    let started = false;
    vals.forEach((v, i) => { if (v === null) { started = false; return; } if (!started) { g.moveTo(xAt(i), yAt(v)); started = true; } else g.lineTo(xAt(i), yAt(v)); });
    g.stroke();
  });
  for (let m = vals.length - 1; m >= 0; m -= 1) {
    if (vals[m] !== null) { g.fillStyle = col; g.beginPath(); g.arc(xAt(m), yAt(vals[m]), 2.5, 0, Math.PI * 2); g.fill(); break; }
  }
}

const kvCell = (k, v, cls, title) => `<div class="klv2-rkv" title="${esc(title || k)}"><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv${cls ? ' ' + cls : ''}">${v}</span></div>`;

function pbarRow(k, valTxt, pct, title) {
  const has = isNum(pct);
  const p = has ? Math.max(0, Math.min(100, Number(pct))) : 0;
  const alpha = has ? (0.10 + (p / 100) * 0.45) : 0;
  const tip = has ? `历史分位 ${fmtPct(pct)}（越高越贵；中性色深浅，非涨跌语义）` : '历史分位 —';
  return `<div class="klv2-pbar-row" title="${esc(title || k)}"><span class="klv2-rk" style="width:46px">${esc(k)}</span>`
    + `<span class="klv2-rv" style="width:44px;text-align:right">${valTxt}</span>`
    + `<span class="klv2-pbar" title="${esc(tip)}"><i style="width:${p.toFixed(1)}%;opacity:${alpha.toFixed(2)}"></i></span>`
    + `<span class="klv2-rk" style="width:36px;text-align:right">${has ? fmtPct(pct) : '—'}</span></div>`;
}

function buildF10Html(d, stockName) {
  const ipo = esc(fmtDate(d.ipo_date)) + (d.is_new ? ' <span class="klv2-tag warn">次新</span>' : '');
  const hasGdhs = !!(d.gdhs && Array.isArray(d.gdhs.periods) && d.gdhs.periods.length >= 2);
  let h = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>${esc(stockName || 'F10 基本面')}</span>`
    + `<span class="klv2-f10-time" title="${esc(d.asof || '')}">${esc(relAsof(d.asof))}</span></div><div class="klv2-rkvs">`
    + kvCell('行业', d.sector ? esc(d.sector) : '—', '', '行业板块 · 通达信 F10')
    + kvCell('上市', ipo, '', '上市日期；上市 ≤1 年标次新')
    + kvCell('总市值', fmtYi(d.total_mcap), '', '总市值（亿元）')
    + kvCell('流通市值', fmtYi(d.float_mcap), '', '流通市值（亿元）')
    + `</div>${pbarRow('PE(TTM)', isNum(d.pe_ttm) ? Number(d.pe_ttm).toFixed(2) : '—', d.pe_pct, 'PE(TTM) 与历史分位')}`
    + `${pbarRow('PB(MRQ)', isNum(d.pb_mrq) ? Number(d.pb_mrq).toFixed(2) : '—', d.pb_pct, 'PB(MRQ) 与历史分位')}</div>`;

  if (d.perf_q && Array.isArray(d.perf_q.periods) && d.perf_q.periods.length) {
    const last = d.perf_q.periods[0];
    const yoy = (isNum(last.yoy_net) || isNum(last.rev_yoy))
      ? `${esc(String(last.rq || '').slice(0, 7))} 净利 <b class="${netCls(last.yoy_net)}">${fmtRatio(last.yoy_net)}</b> · 营收 <b class="${netCls(last.rev_yoy)}">${fmtRatio(last.rev_yoy)}</b>` : '';
    h += `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>单季净利 · 亿</span><span>12季</span></div>`
      + `<canvas class="klv2-f10-cv" data-cv="perf"></canvas>${yoy ? `<div class="klv2-rk">${yoy}</div>` : ''}</div>`;
  }

  const singleH = fmtInt(d.holders) + (d.holder_report ? ` <span class="klv2-rk">${esc(fmtDate(d.holder_report))}</span>` : '');
  h += `<div class="klv2-rsec"><div class="klv2-rkvs">`
    + kvCell('当日主力', fmtNet(d.main_net_today), netCls(d.main_net_today), '当日主力净额')
    + kvCell('主力占比', fmtRatio(d.main_ratio_today), netCls(d.main_ratio_today), '当日主力净占比 %')
    + kvCell('5日主力', fmtNet(d.main_net_5d), netCls(d.main_net_5d), '近5日主力净额合计')
    + (hasGdhs ? '' : kvCell('股东户数', singleH, '', '最新一期股东户数')) + '</div></div>';

  if (hasGdhs) {
    const g0 = d.gdhs.periods[0];
    const gHead = `${isNum(g0.holders) ? Number(g0.holders).toLocaleString() : '—'} <b class="${netCls(g0.chg_pct)}">${fmtRatio(g0.chg_pct)}</b>`
      + (isNum(g0.avg_hold) ? ` · 户均 ${Number(g0.avg_hold).toFixed(0)}股` : '');
    h += `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>股东户数 · ${d.gdhs.periods.length}期</span><span>${esc(g0.rq || '')}</span></div>`
      + `<div class="klv2-f10-line">${gHead}</div><canvas class="klv2-f10-cv is-sm" data-cv="gdhs"></canvas></div>`;
  }

  if (Array.isArray(d.rzrq) && d.rzrq.length) {
    const r0 = d.rzrq[0]; let arrow = ''; let dir = '';
    if (d.rzrq.length > 1 && isNum(r0.rz_balance) && isNum(d.rzrq[1].rz_balance)) {
      if (Number(r0.rz_balance) > Number(d.rzrq[1].rz_balance)) { arrow = ' ↑'; dir = 'is-up'; }
      else if (Number(r0.rz_balance) < Number(d.rzrq[1].rz_balance)) { arrow = ' ↓'; dir = 'is-down'; }
    }
    h += `<div class="klv2-rsec"><div class="klv2-rkvs">`
      + kvCell('融资余额', fmtYi(r0.rz_balance) + (arrow ? `<b class="${dir}">${arrow}</b>` : ''), '', '最新融资余额')
      + kvCell('融资净买入', fmtNet(r0.rz_net_buy), netCls(r0.rz_net_buy), '最新融资净买入额')
      + '</div><canvas class="klv2-f10-cv is-sm" data-cv="rzrq"></canvas></div>';
  }

  const lp = Array.isArray(d.gd_plans) && d.gd_plans.length ? d.gd_plans[0] : null;
  const planHtml = lp
    ? `<div class="klv2-f10-line${(lp.dir || '').indexOf('减持') >= 0 ? ' is-cut' : ''}">${esc(`${fmtDate(lp.date)} ${lp.dir || '—'} · ${lp.status || '—'} · ${lp.who || '—'}${lp.role ? '（' + lp.role + '）' : ''}`)}</div>`
    : '<div class="klv2-f10-line is-flat">增减持计划 — 无数据</div>';
  const north = d.north;
  const northHtml = north
    ? `<div class="klv2-f10-line">北向 ${esc(fmtDate(north.date))} 持股 ${fmtRatio(north.ratio)}${isNum(north.chg_pct) ? ` <span class="${Number(north.chg_pct) >= 0 ? 'is-up' : 'is-down'}">较上期 ${fmtRatio(north.chg_pct)}</span>` : ''}</div>`
    : '<div class="klv2-f10-line is-flat">北向持股 —</div>';
  const fc = d.eps_forecast;
  const fcHtml = fc
    ? `<div class="klv2-f10-line">预测EPS ${fc.year ? esc(fc.year) + '年 ' : ''}${isNum(fc.eps) ? Number(fc.eps).toFixed(2) : '—'}${isNum(fc.org_count) ? ` <span class="klv2-rk">${fmtInt(fc.org_count)}家机构</span>` : ''}</div>`
    : '<div class="klv2-f10-line is-flat">预测EPS —</div>';

  return `${h}<div class="klv2-rsec">${planHtml}${northHtml}${fcHtml}</div>`;
}

const f10Sig = (d) => JSON.stringify([
  d.sector, d.ipo_date, d.is_new, d.total_mcap, d.float_mcap, d.pe_ttm, d.pe_pct, d.pb_mrq, d.pb_pct,
  d.holders, d.holder_report, d.main_net_today, d.main_ratio_today, d.main_net_5d,
  d.gd_plans, d.north, d.eps_forecast, d.rzrq, d.perf_q, d.gdhs,
]);

export function isF10Sealed(d, replayNow) {
  if (!d || typeof d !== 'object') return false;
  if (d.sim_sealed || d.sealed) return true;
  if (Array.isArray(d.errors) && d.errors.includes('sim_sealed')) return true;
  if (typeof d.source === 'string' && d.source.includes('sim_sealed')) return true;
  const noCore = !d.sector && !isNum(d.pe_ttm) && !isNum(d.pb_mrq) && !isNum(d.total_mcap);
  return !!(replayNow && noCore);
}

export function mountF10Drawer(containerEl, store, dataCache) {
  if (typeof document === 'undefined' || !containerEl) {
    return { refresh: () => Promise.resolve(null), unmount: () => {} };
  }
  const doc = containerEl.ownerDocument || document;
  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
  let seq = 0; let lastCode = ''; let lastSig = ''; let lastReplay = false; let unmounted = false;
  const isReplayNow = () => !!(win && win.__v2SimShell && typeof win.__v2SimShell.isReplay === 'function' && win.__v2SimShell.isReplay());
  const curState = () => (store && store.get ? store.get() : {}) || {};
  const isActive = () => { const s = curState(); return !!(s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'f10'); };
  const showEmpty = (txt) => { lastSig = ''; containerEl.innerHTML = `<div class="klv2-empty">${esc(txt)}</div>`; };

  function redrawCanvases() {
    if (unmounted || !isActive()) return;
    const pcv = containerEl.querySelector('canvas[data-cv="perf"]');
    if (pcv && pcv.__periods) drawPerf(pcv, pcv.__periods, pcv.__perfYears);
    const gcv = containerEl.querySelector('canvas[data-cv="gdhs"]');
    if (gcv && gcv.__periods) drawGdhs(gcv, gcv.__periods);
    const rcv = containerEl.querySelector('canvas[data-cv="rzrq"]');
    if (rcv && rcv.__rows) drawRzrq(rcv, rcv.__rows);
  }

  function paintData(d, stockName) {
    if (!d) { showEmpty('F10 数据暂不可用'); return; }
    if (isF10Sealed(d, isReplayNow())) {
      showEmpty('回放态已封存 F10 基本面（防未来财报剧透）'); return;
    }
    if (!d.sector && !isNum(d.pe_ttm) && !isNum(d.pb_mrq) && !isNum(d.total_mcap)) {
      showEmpty('非个股（ETF / 基金 / 指数）暂无 F10 基本面'); return;
    }
    const sig = f10Sig(d);
    if (sig === lastSig) {
      const tEl = containerEl.querySelector('.klv2-f10-time');
      if (tEl) { tEl.textContent = relAsof(d.asof); tEl.title = d.asof || ''; }
      return;
    }
    lastSig = sig;
    containerEl.innerHTML = buildF10Html(d, stockName);

  const pcv = containerEl.querySelector('canvas[data-cv="perf"]');
  if (pcv && d.perf_q && Array.isArray(d.perf_q.periods) && d.perf_q.periods.length) {
    pcv.__periods = d.perf_q.periods.slice().reverse(); pcv.__perfYears = d.perf_q.years || {};
    drawPerf(pcv, pcv.__periods, pcv.__perfYears);
    bindBarHover(pcv, pcv.__periods.length, (i) => { const x = pcv.__periods[i]; return !x ? '' : `${x.rq} 单季净利 ${isNum(x.net) ? Number(x.net).toFixed(2) + '亿' : '—'}，同季同比 ${fmtRatio(x.yoy_net)}${isNum(x.rev_yoy) ? '，营收同比 ' + fmtRatio(x.rev_yoy) : ''}${isNum(x.gross) ? '，毛利率 ' + fmtPct(x.gross) : ''}`; });
  }
  const gcv = containerEl.querySelector('canvas[data-cv="gdhs"]');
  if (gcv && d.gdhs && Array.isArray(d.gdhs.periods) && d.gdhs.periods.length >= 2) {
    gcv.__periods = d.gdhs.periods.slice().reverse(); drawGdhs(gcv, gcv.__periods);
    bindBarHover(gcv, gcv.__periods.length, (i) => { const x = gcv.__periods[i]; return !x ? '' : `${x.rq} 股东户数 ${isNum(x.holders) ? Number(x.holders).toLocaleString() : '—'}，环比 ${fmtRatio(x.chg_pct)}${isNum(x.avg_hold) ? '，户均持股 ' + Number(x.avg_hold).toFixed(0) + ' 股' : ''}${isNum(x.close) ? '，期末价 ' + Number(x.close).toFixed(2) : ''}`; });
  }
  const rcv = containerEl.querySelector('canvas[data-cv="rzrq"]');
  if (rcv && Array.isArray(d.rzrq) && d.rzrq.length >= 2) {
    rcv.__rows = d.rzrq.slice(0, 8).reverse(); drawRzrq(rcv, rcv.__rows);
    bindBarHover(rcv, rcv.__rows.length, (i) => { const x = rcv.__rows[i]; return !x ? '' : `${x.date || ''} 融资余额 ${fmtYi(x.rz_balance)}，净买入 ${fmtNet(x.rz_net_buy)}`; });
  }
  }

  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    const st = curState(); const code = st.code ? String(st.code).trim().toUpperCase() : '';
    if (!code) { lastCode = ''; showEmpty('未选择标的'); return Promise.resolve(null); }
    if (!isStockCode(code)) { lastCode = code; showEmpty('非 A 股个股（ETF / 指数 / 板块）暂无 F10 基本面'); return Promise.resolve(null); }
    if (!dataCache || typeof dataCache.getF10 !== 'function') { showEmpty('F10 数据源不可用'); return Promise.resolve(null); }
    const replayNow = isReplayNow();
    if (replayNow !== lastReplay) { lastReplay = replayNow; lastSig = ''; }
    if (!force && lastCode === code && lastSig) { redrawCanvases(); return Promise.resolve(null); }
    if (code !== lastCode) { lastCode = code; lastSig = ''; showEmpty('加载 F10 基本面…'); }
    const my = ++seq;
    return dataCache.getF10(code, { force: !!force, scope: SCOPE })
      .then((d) => { if (!unmounted && my === seq && isActive() && String(curState().code || '').toUpperCase() === code) { paintData(d, curState().name || code); return d; } return null; })
      .catch((err) => { if (err && err.name === 'AbortError') return null; if (!unmounted && my === seq && isActive()) showEmpty('F10 数据暂不可用'); return null; });
  }

  const unsubStore = (store && store.on) ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], () => {
    if (!isActive()) { if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE); return; }
    load(false);
  }) : () => {};
  const unsubTheme = watchTheme(() => redrawCanvases(), doc);
  let ro = null; let roRaf = 0;
  const scheduleRedraw = () => { if (roRaf || unmounted) return; const rAF = (win && win.requestAnimationFrame) || ((fn) => setTimeout(fn, 16)); roRaf = rAF(() => { roRaf = 0; redrawCanvases(); }); };
  if (typeof ResizeObserver === 'function') { ro = new ResizeObserver(scheduleRedraw); ro.observe(containerEl); }
  else if (win && win.addEventListener) win.addEventListener('resize', scheduleRedraw);
  load(false);

  return {
    refresh: (force) => load(!!force),
    unmount() {
      if (unmounted) return;
      unmounted = true; seq += 1; unsubStore(); unsubTheme();
      if (roRaf && win && win.cancelAnimationFrame) win.cancelAnimationFrame(roRaf);
      if (ro) { try { ro.disconnect(); } catch (e) { /* 忽略 */ } ro = null; }
      else if (win && win.removeEventListener) win.removeEventListener('resize', scheduleRedraw);
      if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE);
    },
  };
}
