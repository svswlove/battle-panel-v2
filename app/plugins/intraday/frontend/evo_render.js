/**
 * intraday 卡 · 日内演化 · SVG 图表与 HTML 模板渲染层。
 * 零 hex（调色板由 evo.js 传入）、零 getElementById、零模块级 let、零内联 onclick=。
 */

import { esc, num, pct, clsUp } from './format.js';
import { lineD, lastOf } from './caliber.js';
import {
  EVO_IDX,
  MODE_TITLE,
  SESS_MIN,
  bfLabel,
  drawnIdx,
  evoSnaps,
  evoTime,
  evoXl,
  fmtVal,
  idxOnList,
  idxVal,
  isHistoricalDay,
  pick,
  quoteOn,
  rankVal,
  trackOf,
  tradingMin,
  unitOf,
  viewOf,
} from './evo_calc.js';

/** 将折线 path d 按 M 段转为底部封闭的 <polygon> 面积填充（不新增 <path d>，兼容曲线数守门） */
function areaPolys(d, baseY, gradId) {
  if (!d) return '';
  return d.split('M').slice(1).map((seg) => {
    const pts = seg.trim().replace(/L/g, '').trim().split(/\s+/).filter(Boolean);
    if (pts.length < 2) return '';
    const x0 = pts[0].split(',')[0];
    const x1 = pts[pts.length - 1].split(',')[0];
    return '<polygon class="evo-area" points="' + pts.join(' ') + ' ' + x1 + ',' + baseY
      + ' ' + x0 + ',' + baseY + '" fill="url(#' + gradId + ')"/>';
  }).join('');
}

/** 旧页 4111 `_evoAmvChart`：左图模式A —— 活跃指数（+ 可选叠加六指数，同一根 % 轴） */
export function amvChart(st, Hin, cfg) {
  const { EVO_IDX_PAL, EVO_CHART_H } = cfg;
  const snaps = evoSnaps(st);
  const v = viewOf(st, snaps);
  const ss = v.snaps; const n = ss.length;
  const vals = ss.map((s) => s.all).filter((x) => x != null && isFinite(x));
  if (!vals.length) return '<p class="muted">暂无数据</p>';
  const W = 640; const H = (Hin || EVO_CHART_H); const ML = 46; const MR = 60; const MT = 12; const MB = 22;
  const plotW = W - ML - MR;
  const X = (i) => ML + (tradingMin(ss[i] && ss[i].ts) / SESS_MIN) * plotW;
  const on = EVO_IDX.filter((pair) => st.idxOn[pair[0]]);
  const over = on.map((pair) => ss.map((s) => idxVal(s, pair[0])));
  const allv = vals.concat.apply(vals, over.map((a) => a.filter((x) => x != null && isFinite(x))));
  let lo = Math.min.apply(null, allv); let hi = Math.max.apply(null, allv);
  const pd = (hi - lo) * 0.15 || 0.5; lo -= pd; hi += pd;
  const Y = (x) => MT + (H - MT - MB) * (1 - (x - lo) / (hi - lo));
  let g = '';
  for (let t = 0; t <= 4; t++) {
    const val = lo + (hi - lo) * t / 4; const y = Y(val);
    g += '<line class="st-grid" x1="' + ML + '" y1="' + y.toFixed(1) + '" x2="' + (W - MR) + '" y2="' + y.toFixed(1) + '"/>'
      + '<text class="st-ytx" x="' + (ML - 6) + '" y="' + (y + 3).toFixed(1) + '" text-anchor="end">'
      + (val > 0 ? '+' : '') + val.toFixed(2) + '%</text>';
  }
  const d = lineD(ss, ss.map((s) => s.all), X, Y);
  const lastV = lastOf(ss.map((s) => s.all));
  let lastIdx = -1;
  for (let i = n - 1; i >= 0; i--) {
    if (ss[i] && ss[i].all != null && isFinite(ss[i].all)) { lastIdx = i; break; }
  }
  const areaGrad = '<defs><linearGradient id="evoAmvAreaGrad" x1="0" y1="0" x2="0" y2="1">'
    + '<stop offset="0%" stop-color="var(--accent)" stop-opacity="0.16"/>'
    + '<stop offset="100%" stop-color="var(--accent)" stop-opacity="0"/>'
    + '</linearGradient></defs>';
  const area = areaPolys(d, (H - MB).toFixed(1), 'evoAmvAreaGrad');
  const lastDot = lastIdx >= 0
    ? '<circle class="evo-last-halo" cx="' + X(lastIdx).toFixed(1) + '" cy="' + Y(ss[lastIdx].all).toFixed(1)
      + '" r="5" fill="var(--accent)" opacity="0.22"/>'
      + '<circle class="evo-last-dot" cx="' + X(lastIdx).toFixed(1) + '" cy="' + Y(ss[lastIdx].all).toFixed(1)
      + '" r="2.6" fill="var(--accent)"/>'
    : '';
  let ov = '';
  on.forEach((pair, i) => {
    const ci = EVO_IDX.findIndex((x) => x[0] === pair[0]);
    const dd = lineD(ss, over[i], X, Y);
    if (!dd) return;
    ov += '<path d="' + dd + '" fill="none" stroke="' + EVO_IDX_PAL[ci % EVO_IDX_PAL.length]
      + '" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" opacity=".9"/>';
  });
  return '<svg class="st-chart" data-evo="amv" data-ml="' + ML + '" data-mr="' + MR + '" data-w="' + W
    + '" data-n="' + n + '" data-off="' + v.off + '" viewBox="0 0 ' + W + ' ' + H
    + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="沪深全A活跃指数（昨收=100 相对涨跌%）">'
    + areaGrad + g + '    <line class="st-base" x1="' + ML + '" y1="' + Y(0).toFixed(1) + '" x2="' + (W - MR)
    + '" y2="' + Y(0).toFixed(1) + '"/>\n    ' + area + ov
    + '\n    <path d="' + d + '" fill="none" stroke="var(--accent)" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
    + '\n    ' + lastDot
    + '\n    ' + (lastV == null ? '' : '<text class="st-lab" x="' + (W - MR + 6) + '" y="'
      + (Y(lastV) + 3).toFixed(1) + '" fill="var(--accent)">' + fmtVal(lastV) + '%</text>')
    + '\n    <g class="evo-range" display="none"></g>'
    + '\n    <g class="evo-cross" display="none"></g>'
    + '\n    ' + evoXl(ML, W, MR, H) + '</svg>';
}

/** 旧页 4183 `_evoQuoteChart`：左图模式B —— 只画已勾选的指数 */
export function quoteChart(st, Hin, cfg) {
  const { EVO_IDX_PAL, EVO_CHART_H } = cfg;
  const snaps = evoSnaps(st);
  const v = viewOf(st, snaps);
  const ss = v.snaps; const n = ss.length;
  if (!n) return '<p class="muted">暂无数据</p>';
  const on = quoteOn(st).list;
  const all6 = on.map((pair) => ss.map((s) => idxVal(s, pair[0])));
  if (!all6.some((a) => a.some((x) => x != null))) {
    const anyField = ss.some((s) => s && s.idx_chg);
    const names = on.map((p) => p[1]).join(' / ');
    if (anyField) {
      return '<p class="muted">' + esc(names) + ' 本段无值（快照有 idx_chg 字段，但这些指数缺值）</p>';
    }
    if (isHistoricalDay(st)) {
      return '<p class="muted">历史交易日无指数分钟数据（只在当日轨迹上补 idx_chg）</p>';
    }
    return '<p class="muted">暂无指数涨跌数据（轨迹快照缺 idx_chg，且当日指数分钟线不可用）</p>';
  }
  const W = 640; const H = (Hin || EVO_CHART_H); const ML = 46; const MR = 78; const MT = 12; const MB = 22;
  const plotW = W - ML - MR;
  const X = (i) => ML + (tradingMin(ss[i] && ss[i].ts) / SESS_MIN) * plotW;
  const allSer = ss.map((s) => ((s && s.all != null && isFinite(s.all)) ? s.all : null));
  const allv = [];
  all6.forEach((a) => a.forEach((x) => { if (x != null && isFinite(x)) allv.push(x); }));
  allSer.forEach((x) => { if (x != null) allv.push(x); });
  allv.push(0);
  let lo = Math.min.apply(null, allv); let hi = Math.max.apply(null, allv);
  const pd = (hi - lo) * 0.12 || 0.3; lo -= pd; hi += pd;
  const Y = (x) => MT + (H - MT - MB) * (1 - (x - lo) / (hi - lo));
  let g = '';
  for (let t = 0; t <= 4; t++) {
    const val = lo + (hi - lo) * t / 4; const y = Y(val);
    g += '<line class="st-grid" x1="' + ML + '" y1="' + y.toFixed(1) + '" x2="' + (W - MR) + '" y2="' + y.toFixed(1) + '"/>'
      + '<text class="st-ytx" x="' + (ML - 6) + '" y="' + (y + 3).toFixed(1) + '" text-anchor="end">'
      + (val > 0 ? '+' : '') + val.toFixed(2) + '%</text>';
  }
  const dAll = lineD(ss, allSer, X, Y);
  let lines = dAll
    ? '<path class="evo-allbase" d="' + dAll + '" fill="none" stroke="var(--accent)" stroke-width="1.75"'
      + ' stroke-linecap="round" stroke-linejoin="round" opacity=".95"/>'
    : '';
  on.forEach((pair, i) => {
    const ci = EVO_IDX.findIndex((x) => x[0] === pair[0]);
    const d = lineD(ss, all6[i], X, Y);
    if (!d) return;
    lines += '<path d="' + d + '" fill="none" stroke="' + EVO_IDX_PAL[ci % EVO_IDX_PAL.length]
      + '" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>';
  });
  const vAll = lastOf(allSer);
  const lyAll = [];
  if (vAll != null) lyAll.push({ name: '全A', k: 'ALL', v: vAll, col: 'var(--accent)' });
  on.forEach((pair, i) => {
    const ci = EVO_IDX.findIndex((x) => x[0] === pair[0]);
    lyAll.push({ name: pair[1], k: pair[0], v: lastOf(all6[i]), col: EVO_IDX_PAL[ci % EVO_IDX_PAL.length] });
  });
  const ly = lyAll.filter((L) => L.v != null).map((L) => Object.assign({}, L, { y: Y(L.v) }))
    .sort((a, b) => a.y - b.y);
  for (let i = 1; i < ly.length; i++) if (ly[i].y - ly[i - 1].y < 12) ly[i].y = ly[i - 1].y + 12;
  ly.forEach((L) => {
    lines += '<text class="st-lab" x="' + (W - MR + 6) + '" y="' + (L.y + 3).toFixed(1)
      + '" fill="' + L.col + '">' + esc(L.name) + ' ' + fmtVal(L.v) + '%</text>';
  });
  return '<svg class="st-chart" data-evo="quote" data-ml="' + ML + '" data-mr="' + MR + '" data-w="' + W
    + '" data-n="' + n + '" data-off="' + v.off + '" viewBox="0 0 ' + W + ' ' + H
    + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="指数行情涨跌对照">' + g
    + '\n    <line class="st-base" x1="' + ML + '" y1="' + Y(0).toFixed(1) + '" x2="' + (W - MR)
    + '" y2="' + Y(0).toFixed(1) + '"/>'
    + '\n    ' + lines + '<g class="evo-range" display="none"></g><g class="evo-cross" display="none"></g>'
    + evoXl(ML, W, MR, H) + '</svg>';
}

/** 旧页 4224 `_evoContribChart`：右图 —— 按排序取 TOP/BOTTOM 画多色折线 + 透明命中层 */
export function contribChart(st, cfg) {
  const { EVO_PAL } = cfg;
  const all = evoSnaps(st);
  const v = viewOf(st, all);
  const ss = v.snaps; const n = ss.length;
  if (!n) return '<p class="muted">暂无数据</p>';
  const sel = pick(st, all[all.length - 1]);
  if (!sel.length) return '<p class="muted">暂无数据（缺昨收权重）</p>';
  const W = 650; const H = 340; const ML = 52; const MR = 24; const MT = 12; const MB = 22;
  const plotW = W - ML - MR;
  const X = (i) => ML + (tradingMin(ss[i] && ss[i].ts) / SESS_MIN) * plotW;
  const series = sel.map((x) => ss.map((s) => rankVal(st, x.c, s)));
  const allv = [];
  series.forEach((s) => s.forEach((x) => { if (x != null && isFinite(x)) allv.push(x); }));
  allv.push(0);
  let lo = Math.min.apply(null, allv); let hi = Math.max.apply(null, allv);
  const pd = (hi - lo) * 0.12 || 0.05; lo -= pd; hi += pd;
  const Y = (x) => MT + (H - MT - MB) * (1 - (x - lo) / (hi - lo));
  let g = '';
  for (let t = 0; t <= 4; t++) {
    const val = lo + (hi - lo) * t / 4; const y = Y(val);
    g += '<line class="st-grid" x1="' + ML + '" y1="' + y.toFixed(1) + '" x2="' + (W - MR) + '" y2="' + y.toFixed(1) + '"/>'
      + '<text class="st-ytx" x="' + (ML - 6) + '" y="' + (y + 3).toFixed(1) + '" text-anchor="end">'
      + val.toFixed(2) + '</text>';
  }
  let lines = '';
  sel.forEach((x, i) => {
    const col = EVO_PAL[i % EVO_PAL.length];
    const on = (st.sel === x.c);
    const dim = ((st.sel != null) && !on);
    const d = lineD(ss, series[i], X, Y);
    if (!d) return;
    lines += '<path class="evo-hit" data-code="' + esc(x.c) + '" d="' + d + '" fill="none" stroke="transparent" stroke-width="9"/>';
    lines += '<path class="evo-line" data-code="' + esc(x.c) + '" d="' + d + '" fill="none" stroke="' + col
      + '" stroke-width="' + (on ? 2.6 : 1.5) + '" stroke-linecap="round" stroke-linejoin="round" opacity="'
      + (dim ? 0.18 : (on ? 1 : 0.92)) + '"/>';
  });
  return '<svg class="st-chart" data-evo="contrib" data-ml="' + ML + '" data-mr="' + MR + '" data-w="' + W
    + '" data-n="' + n + '" data-off="' + v.off + '" viewBox="0 0 ' + W + ' ' + H
    + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="指数贡献演变">' + g
    + '\n    <line class="st-base" x1="' + ML + '" y1="' + Y(0).toFixed(1) + '" x2="' + (W - MR)
    + '" y2="' + Y(0).toFixed(1) + '"/>'
    + '\n    ' + lines + '<g class="evo-range" display="none"></g><g class="evo-cross" display="none"></g>'
    + evoXl(ML, W, MR, H) + '</svg>';
}

/** 右侧板块榜：双向横向贡献柱状图排名条（Diverging Bar，正红向右 / 负绿向左） */
export function rankHtml(st, sel, cfg) {
  const { EVO_PAL } = cfg;
  if (!sel.length) return '';
  const split = (st.dir === 'all') && sel.length > 5;
  const maxAbs = Math.max(0.01, ...sel.map((x) => Math.abs(x.v || 0)));
  return '<div class="evo-rank">' + sel.map((x, i) => {
    const col = EVO_PAL[i % EVO_PAL.length];
    const on = (st.sel === x.c);
    const val = x.v == null ? 0 : Number(x.v);
    const w = Math.min(50, (Math.abs(val) / maxAbs) * 50);
    const left = val >= 0 ? 50 : 50 - w;
    const tone = clsUp(val);
    const sep = (split && i === 0) ? '<div class="evo-rank-sep">正向</div>'
      : ((split && i === 5) ? '<div class="evo-rank-sep">负向</div>' : '');
    return sep + '<div class="evo-rank-row' + (on ? ' sel' : '') + '" data-code="' + esc(x.c)
      + '" data-ctx="sector" data-name="' + esc(x.name) + '"'
      + ' data-act="evo-goto" data-goto="' + esc(x.c)
      + '" title="' + esc(x.name) + ' · 悬停高亮曲线 · 点击跳到个股研究 · 右键出板块菜单">'
      + '<span class="evo-rank-dot" style="background:' + col + '"></span>'
      + '<span class="evo-rank-name">' + esc(x.name) + '</span>'
      + '<span class="evo-bar-track"><i class="evo-bar-fill ' + tone + '" style="left:'
      + left.toFixed(1) + '%;width:' + w.toFixed(1) + '%"></i></span>'
      + '<span class="evo-rank-val ' + tone + '">' + fmtVal(x.v) + unitOf(st) + '</span></div>';
  }).join('') + '</div>';
}

/** 左图下方图例 + 有效指数叠加开关（隐藏全部无数据的虚线 idx_chg 按钮） */
export function idxLegend(st, cfg) {
  const { EVO_IDX_PAL } = cfg;
  const isQuote = st.mode === 'quote';
  const fb = isQuote && !idxOnList(st).length;
  const snaps = evoSnaps(st);
  const avail = EVO_IDX.map((pair, i) => ({
    pair,
    i,
    hasData: snaps.some((s) => idxVal(s, pair[0]) != null),
  })).filter((x) => x.hasData);
  if (!avail.length) return '<div class="evo-lg" hidden></div>';
  const btns = avail.map(({ pair, i }) => {
    const on = !!st.idxOn[pair[0]];
    return '<button class="evo-idx' + (on ? ' on' : '')
      + '" style="--curve:' + EVO_IDX_PAL[i % EVO_IDX_PAL.length]
      + '" data-act="evo-idx" data-code="' + esc(pair[0]) + '" aria-pressed="' + on
      + '" title="单击' + (on ? '取消叠加' : '叠加到左图') + '">'
      + esc(pair[1]) + '</button>';
  }).join('');
  return '<div class="evo-lg">'
    + (isQuote ? '' : '<span class="evo-lg-i"><span class="evo-lg-d" style="background:var(--accent)"></span>活跃指数</span>')
    + btns
    + (fb && avail.length ? '<span class="evo-lg-tip muted">未勾选：默认画前两个</span>' : '')
    + '</div>';
}

/** 活跃指数简洁 KPI 胶囊条 + 强弱广度比例条 */
export function allInfoHtml(st) {
  const s = (st.hooks && st.hooks.summary) ? st.hooks.summary() : null;
  if (!s || !s.ok) return '';
  const pts = (s.all_series || []).filter((x) => x && x.all != null);
  const vals = pts.map((x) => Number(x.all));
  const hi = vals.length ? Math.max.apply(null, vals) : null;
  const lo = vals.length ? Math.min.apply(null, vals) : null;
  const t0 = pts.length ? String(pts[0].t || '') : '';
  const t1 = pts.length ? String(pts[pts.length - 1].t || '') : '';
  const pp = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + num(v, 2) + 'pp');
  const pill = (k, v, cl) => '<span class="evo-kpi-pill"><i>' + k + '</i><b'
    + (cl ? ' class="' + cl + '"' : '') + '>' + v + '</b></span>';
  const strong = Number(s.strong || 0);
  const weak = Number(s.weak || 0);
  const total = strong + weak;
  const upW = total > 0 ? ((strong / total) * 100).toFixed(1) : '50.0';
  const dnW = total > 0 ? ((weak / total) * 100).toFixed(1) : '50.0';
  return '<div class="evo-info" title="时段 ' + esc(t0) + ' → ' + esc(t1) + '">'
    + '<div class="evo-kpi-row">'
    + pill('起点', pct(s.first_all), clsUp(s.first_all))
    + pill('末值', pct(s.last_all), clsUp(s.last_all))
    + pill('日内', pp(s.all_delta), clsUp(s.all_delta))
    + pill('峰 / 谷', (hi == null ? '—' : num(hi, 2) + '%') + ' / ' + (lo == null ? '—' : num(lo, 2) + '%'), '')
    + '</div>'
    + '<div class="evo-breadth">'
    + '<span class="evo-breadth-lbl">强 <b class="up">' + num(strong, 0) + '</b></span>'
    + '<span class="evo-breadth-bar"><i class="evo-breadth-up" style="width:' + upW + '%"></i>'
    + '<i class="evo-breadth-dn" style="width:' + dnW + '%"></i></span>'
    + '<span class="evo-breadth-lbl">弱 <b class="down">' + num(weak, 0) + '</b></span>'
    + '</div></div>';
}

/** 旧页 4271 `_amvEvoHtml` */
export function buildEvoHtml(st, cfg) {
  const track = trackOf(st);
  const snaps = evoSnaps(st);
  const staleWarn = (track && track.stale)
    ? '<div class="stale-warn">⚠ 日内演化轨迹断更：' + esc(track.stale_reason || '') + '（下图冻结在末点，非实时）</div>'
    : '';
  if (!snaps.length) return staleWarn + '<p class="muted">盘中 60s 采样后出现</p>';
  const last = snaps[snaps.length - 1];
  const amv = last.all;
  const amvTxt = amv == null ? '—' : '<b class="' + clsUp(amv) + '">' + pct(amv) + '</b>';
  const sel = pick(st, last);

  const bfBtn = '<button class="evo-bf" data-act="evo-bf" title="检查轨迹缺口；缺则用 1m K线重放补录'
    + '（后台约 6-8 分钟）">' + bfLabel(st) + '</button>';
  const seg = (act, items, cur) => '<span class="evo-seg">' + items.map((it) =>
    '<button class="' + (cur === it[0] ? 'on' : '') + '" data-act="' + act + '" data-v="' + it[0]
    + '" aria-pressed="' + (cur === it[0]) + '">' + it[1] + '</button>').join('') + '</span>';

  const modeSeg = seg('evo-mode', [['quote', '行情涨跌'], ['amv', 'AMV涨跌']], st.mode);
  const dirSeg = seg('evo-dir', [['pos', '正向'], ['neg', '负向'], ['all', '正负对比']], st.dir);
  const srtSeg = seg('evo-srt', [['contrib', '指数贡献'], ['amv', 'AMV涨跌']], st.srt);
  const isAmv = st.mode === 'amv';
  const idxOn = idxOnList(st);
  const leftTip = (isAmv ? '真实存档 ' : '指数分钟线 ') + evoTime(snaps) + ' ｜ ' + snaps.length + ' 点';
  const leftMeta = '<span class="evo-meta" title="' + esc(leftTip) + '">'
    + esc((last.ts || '').slice(11, 16)) + ' · ' + snaps.length + '点</span>';
  const wDate = String((track && track.weights_date) || '—');
  const wShort = /^\d{4}-\d{2}-\d{2}$/.test(wDate) ? wDate.slice(5) : wDate;
  const rightTip = '基准 ' + wDate + ' ｜ 单位 ' + unitOf(st) + ' ｜ 光标移动时榜单与柱状图切到该时点';
  const rightMeta = '<span class="evo-meta" title="' + esc(rightTip) + '">基准 '
    + esc(wShort) + ' · ' + unitOf(st) + '</span>';
  const hdTitle = isAmv
    ? '<h3 class="evo-h">' + MODE_TITLE.amv + ' <span class="evo-sub">' + amvTxt + '</span>' + leftMeta + '</h3>'
    : '<h3 class="evo-h">' + MODE_TITLE.quote + ' <span class="evo-sub">'
      + (idxOn.length ? idxOn.map((p) => p[1]).join(' / ') : '六指数待选') + '</span>' + leftMeta + '</h3>';

  return staleWarn
    + '\n    <div class="evo-split">'
    + '\n      <div class="evo-pane">'
    + '\n        <div class="evo-hd">'
    + '\n          ' + hdTitle
    + '\n          <span class="evo-ctl"><span class="evo-k">叠加模式</span>' + modeSeg + bfBtn + '</span>'
    + '\n        </div>'
    + '\n        ' + (isAmv ? amvChart(st, undefined, cfg) : quoteChart(st, undefined, cfg))
    + (isAmv ? '\n        ' + allInfoHtml(st) : '')
    + '\n        ' + idxLegend(st, cfg)
    + '\n        <div class="evo-card" hidden></div>'
    + '\n      </div>'
    + '\n      <div class="evo-pane">'
    + '\n        <div class="evo-hd">'
    + '\n          <h3 class="evo-h">指数贡献演变' + rightMeta + '</h3>'
    + '\n          <span class="evo-ctl">' + dirSeg + '<span class="evo-k">排序</span>' + srtSeg + '</span>'
    + '\n        </div>'
    + '\n        <div class="evo-cw">' + contribChart(st, cfg) + rankHtml(st, sel, cfg) + '</div>'
    + '\n      </div>'
    + '\n    </div>';
}

export function baseLabel(st) {
  return st.mode === 'amv' ? '活跃指数' : '全A（基准）';
}

export function cursorRows(st, snap, EVO_IDX_PAL) {
  const rows = [{ k: baseLabel(st), c: 'var(--accent)', v: (snap.all == null ? null : snap.all) }];
  drawnIdx(st).forEach((pair) => {
    const i = EVO_IDX.findIndex((x) => x[0] === pair[0]);
    rows.push({ k: pair[1], c: EVO_IDX_PAL[i % EVO_IDX_PAL.length], v: idxVal(snap, pair[0]) });
  });
  return rows;
}

export function rangeRows(st, s0, s1, EVO_IDX_PAL) {
  const rows = [];
  if (s0.all != null && s1.all != null) {
    rows.push({ k: baseLabel(st), c: 'var(--accent)', v: s1.all - s0.all });
  }
  drawnIdx(st).forEach((pair) => {
    const i = EVO_IDX.findIndex((x) => x[0] === pair[0]);
    const v0 = idxVal(s0, pair[0]); const v1 = idxVal(s1, pair[0]);
    rows.push({ k: pair[1], c: EVO_IDX_PAL[i % EVO_IDX_PAL.length], v: (v0 == null || v1 == null) ? null : v1 - v0 });
  });
  return rows;
}
