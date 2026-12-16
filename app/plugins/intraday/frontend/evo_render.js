/** intraday 卡 · 日内演化 · SVG 图表与 HTML 模板渲染层。 */
import { esc, num, pct, clsUp } from './format.js';
import { lineD, lastOf } from './caliber.js';
import {
  EVO_IDX, MODE_TITLE, SESS_MIN, bfLabel, drawnIdx, evoSnaps, evoTime, evoXl,
  fmtVal, idxOnList, idxVal, isHistoricalDay, pick, quoteOn, rankVal, trackOf,
  tradingMin, unitOf, viewOf,
} from './evo_calc.js';

const idxColor = (code, pal) => pal[EVO_IDX.findIndex((x) => x[0] === code) % pal.length];

/** 将折线 path d 按 M 段转为底部封闭的 <polygon> 面积填充 */
function areaPolys(d, baseY, gradId) {
  if (!d) return '';
  return d.split('M').slice(1).map((seg) => {
    const pts = seg.trim().replace(/L/g, '').trim().split(/\s+/).filter(Boolean);
    if (pts.length < 2) return '';
    const x0 = pts[0].split(',')[0], x1 = pts[pts.length - 1].split(',')[0];
    return `<polygon class="evo-area" points="${pts.join(' ')} ${x1},${baseY} ${x0},${baseY}" fill="url(#${gradId})"/>`;
  }).join('');
}

/** 通用 SVG 图表壳：坐标映射、Y 轴 5 档网格、0 基准线、区间/十字线槽位与 X 轴标签 */
function buildChart({ attr, label, ss, off, W, H, ML, MR, allv, padFrac, padMin, yFmt, defs = '', draw }) {
  const MT = 12, MB = 22, plotW = W - ML - MR;
  const X = (i) => ML + (tradingMin(ss[i]?.ts) / SESS_MIN) * plotW;
  let lo = Math.min(...allv), hi = Math.max(...allv);
  const pd = (hi - lo) * padFrac || padMin;
  lo -= pd; hi += pd;
  const Y = (x) => MT + (H - MT - MB) * (1 - (x - lo) / (hi - lo));
  let grid = '';
  for (let t = 0; t <= 4; t++) {
    const val = lo + (hi - lo) * t / 4, y = Y(val);
    grid += `<line class="st-grid" x1="${ML}" y1="${y.toFixed(1)}" x2="${W - MR}" y2="${y.toFixed(1)}"/>`
      + `<text class="st-ytx" x="${ML - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end">${yFmt(val)}</text>`;
  }
  const y0 = Y(0).toFixed(1);
  return `<svg class="st-chart" ${attr} data-ml="${ML}" data-mr="${MR}" data-w="${W}" data-n="${ss.length}" data-off="${off}"`
    + ` viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="${label}">`
    + `${defs}${grid}<line class="st-base" x1="${ML}" y1="${y0}" x2="${W - MR}" y2="${y0}"/>`
    + `${draw(X, Y, H - MB)}<g class="evo-range" display="none"></g><g class="evo-cross" display="none"></g>`
    + `${evoXl(ML, W, MR, H)}</svg>`;
}

const pctTick = (v) => `${v > 0 ? '+' : ''}${v.toFixed(2)}%`;

export function amvChart(st, Hin, { EVO_IDX_PAL, EVO_CHART_H }) {
  const v = viewOf(st, evoSnaps(st)), ss = v.snaps;
  const allSer = ss.map((s) => s.all);
  const vals = allSer.filter((x) => x != null && isFinite(x));
  if (!vals.length) return '<p class="muted">暂无数据</p>';
  const on = idxOnList(st);
  const over = on.map((p) => ss.map((s) => idxVal(s, p[0])));
  const allv = vals.concat(...over.map((a) => a.filter((x) => x != null && isFinite(x))));
  const W = 640, H = Hin || EVO_CHART_H, ML = 46, MR = 60;
  const defs = '<defs><linearGradient id="evoAmvAreaGrad" x1="0" y1="0" x2="0" y2="1">'
    + '<stop offset="0%" stop-color="var(--accent)" stop-opacity="0.16"/>'
    + '<stop offset="100%" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>';
  return buildChart({
    attr: 'data-evo="amv"', label: '沪深全A活跃指数（昨收=100 相对涨跌%）',
    ss, off: v.off, W, H, ML, MR, allv, padFrac: 0.15, padMin: 0.5, yFmt: pctTick, defs,
    draw: (X, Y, baseY) => {
      const d = lineD(ss, allSer, X, Y), lastV = lastOf(allSer);
      let lastIdx = -1;
      for (let i = ss.length - 1; i >= 0; i--) {
        if (ss[i]?.all != null && isFinite(ss[i].all)) { lastIdx = i; break; }
      }
      const dot = lastIdx >= 0
        ? `<circle class="evo-last-halo" cx="${X(lastIdx).toFixed(1)}" cy="${Y(ss[lastIdx].all).toFixed(1)}" r="5" fill="var(--accent)" opacity="0.22"/>`
          + `<circle class="evo-last-dot" cx="${X(lastIdx).toFixed(1)}" cy="${Y(ss[lastIdx].all).toFixed(1)}" r="2.6" fill="var(--accent)"/>`
        : '';
      const ov = on.map((p, i) => {
        const dd = lineD(ss, over[i], X, Y);
        return dd ? `<path d="${dd}" fill="none" stroke="${idxColor(p[0], EVO_IDX_PAL)}" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" opacity=".9"/>` : '';
      }).join('');
      const lab = lastV == null ? '' : `<text class="st-lab" x="${W - MR + 6}" y="${(Y(lastV) + 3).toFixed(1)}" fill="var(--accent)">${fmtVal(lastV)}%</text>`;
      return areaPolys(d, baseY.toFixed(1), 'evoAmvAreaGrad') + ov
        + `<path d="${d}" fill="none" stroke="var(--accent)" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>`
        + dot + lab;
    },
  });
}

export function quoteChart(st, Hin, { EVO_IDX_PAL, EVO_CHART_H }) {
  const v = viewOf(st, evoSnaps(st)), ss = v.snaps;
  if (!ss.length) return '<p class="muted">暂无数据</p>';
  const on = quoteOn(st).list;
  const all6 = on.map((p) => ss.map((s) => idxVal(s, p[0])));
  if (!all6.some((a) => a.some((x) => x != null))) {
    if (ss.some((s) => s?.idx_chg)) {
      return `<p class="muted">${esc(on.map((p) => p[1]).join(' / '))} 本段无值（快照有 idx_chg 字段，但这些指数缺值）</p>`;
    }
    return isHistoricalDay(st)
      ? '<p class="muted">历史交易日无指数分钟数据（只在当日轨迹上补 idx_chg）</p>'
      : '<p class="muted">暂无指数涨跌数据（轨迹快照缺 idx_chg，且当日指数分钟线不可用）</p>';
  }
  const allSer = ss.map((s) => (s?.all != null && isFinite(s.all) ? s.all : null));
  const allv = [0, ...allSer.filter((x) => x != null)];
  all6.forEach((a) => a.forEach((x) => { if (x != null && isFinite(x)) allv.push(x); }));
  const W = 640, H = Hin || EVO_CHART_H, ML = 46, MR = 78;
  return buildChart({
    attr: 'data-evo="quote"', label: '指数行情涨跌对照',
    ss, off: v.off, W, H, ML, MR, allv, padFrac: 0.12, padMin: 0.3, yFmt: pctTick,
    draw: (X, Y) => {
      const dAll = lineD(ss, allSer, X, Y);
      let lines = dAll ? `<path class="evo-allbase" d="${dAll}" fill="none" stroke="var(--accent)" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" opacity=".95"/>` : '';
      const lyAll = [];
      const vAll = lastOf(allSer);
      if (vAll != null) lyAll.push({ name: '全A', v: vAll, col: 'var(--accent)' });
      on.forEach((p, i) => {
        const col = idxColor(p[0], EVO_IDX_PAL), d = lineD(ss, all6[i], X, Y);
        if (d) lines += `<path d="${d}" fill="none" stroke="${col}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>`;
        lyAll.push({ name: p[1], v: lastOf(all6[i]), col });
      });
      const ly = lyAll.filter((L) => L.v != null).map((L) => ({ ...L, y: Y(L.v) })).sort((a, b) => a.y - b.y);
      for (let i = 1; i < ly.length; i++) if (ly[i].y - ly[i - 1].y < 12) ly[i].y = ly[i - 1].y + 12;
      lines += ly.map((L) => `<text class="st-lab" x="${W - MR + 6}" y="${(L.y + 3).toFixed(1)}" fill="${L.col}">${esc(L.name)} ${fmtVal(L.v)}%</text>`).join('');
      return lines;
    },
  });
}

export function contribChart(st, { EVO_PAL }) {
  const all = evoSnaps(st), v = viewOf(st, all), ss = v.snaps;
  if (!ss.length) return '<p class="muted">暂无数据</p>';
  const sel = pick(st, all[all.length - 1]);
  if (!sel.length) return '<p class="muted">暂无数据（缺昨收权重）</p>';
  const series = sel.map((x) => ss.map((s) => rankVal(st, x.c, s)));
  const allv = [0];
  series.forEach((s) => s.forEach((x) => { if (x != null && isFinite(x)) allv.push(x); }));
  return buildChart({
    attr: 'data-evo="contrib"', label: '指数贡献演变',
    ss, off: v.off, W: 650, H: 340, ML: 52, MR: 24, allv, padFrac: 0.12, padMin: 0.05,
    yFmt: (val) => val.toFixed(2),
    draw: (X, Y) => sel.map((x, i) => {
      const d = lineD(ss, series[i], X, Y);
      if (!d) return '';
      const on = st.sel === x.c, dim = st.sel != null && !on, code = esc(x.c);
      return `<path class="evo-hit" data-code="${code}" d="${d}" fill="none" stroke="transparent" stroke-width="9"/>`
        + `<path class="evo-line" data-code="${code}" d="${d}" fill="none" stroke="${EVO_PAL[i % EVO_PAL.length]}"`
        + ` stroke-width="${on ? 2.6 : 1.5}" stroke-linecap="round" stroke-linejoin="round" opacity="${dim ? 0.18 : (on ? 1 : 0.92)}"/>`;
    }).join(''),
  });
}

export function rankHtml(st, sel, { EVO_PAL }) {
  if (!sel.length) return '';
  const split = st.dir === 'all' && sel.length > 5;
  const maxAbs = Math.max(0.01, ...sel.map((x) => Math.abs(x.v || 0)));
  return '<div class="evo-rank">' + sel.map((x, i) => {
    const val = x.v == null ? 0 : Number(x.v), w = Math.min(50, (Math.abs(val) / maxAbs) * 50);
    const left = val >= 0 ? 50 : 50 - w, tone = clsUp(val), code = esc(x.c), name = esc(x.name);
    const sep = (split && i === 0) ? '<div class="evo-rank-sep">正向</div>'
      : ((split && i === 5) ? '<div class="evo-rank-sep">负向</div>' : '');
    return `${sep}<div class="evo-rank-row${st.sel === x.c ? ' sel' : ''}" data-code="${code}" data-ctx="sector"`
      + ` data-name="${name}" data-act="evo-goto" data-goto="${code}"`
      + ` title="${name} · 悬停高亮曲线 · 点击跳到个股研究 · 右键出板块菜单">`
      + `<span class="evo-rank-dot" style="background:${EVO_PAL[i % EVO_PAL.length]}"></span>`
      + `<span class="evo-rank-name">${name}</span>`
      + `<span class="evo-bar-track"><i class="evo-bar-fill ${tone}" style="left:${left.toFixed(1)}%;width:${w.toFixed(1)}%"></i></span>`
      + `<span class="evo-rank-val ${tone}">${fmtVal(x.v)}${unitOf(st)}</span></div>`;
  }).join('') + '</div>';
}

export function idxLegend(st, { EVO_IDX_PAL }) {
  const isQuote = st.mode === 'quote', snaps = evoSnaps(st);
  const avail = EVO_IDX.map((pair, i) => ({ pair, i, ok: snaps.some((s) => idxVal(s, pair[0]) != null) })).filter((x) => x.ok);
  if (!avail.length) return '<div class="evo-lg" hidden></div>';
  const btns = avail.map(({ pair, i }) => {
    const on = !!st.idxOn[pair[0]];
    return `<button class="evo-idx${on ? ' on' : ''}" style="--curve:${EVO_IDX_PAL[i % EVO_IDX_PAL.length]}"`
      + ` data-act="evo-idx" data-code="${esc(pair[0])}" aria-pressed="${on}" title="单击${on ? '取消叠加' : '叠加到左图'}">${esc(pair[1])}</button>`;
  }).join('');
  return `<div class="evo-lg">${isQuote ? '' : '<span class="evo-lg-i"><span class="evo-lg-d" style="background:var(--accent)"></span>活跃指数</span>'}`
    + `${btns}${isQuote && !idxOnList(st).length ? '<span class="evo-lg-tip muted">未勾选：默认画前两个</span>' : ''}</div>`;
}

export function allInfoHtml(st) {
  const s = st.hooks?.summary ? st.hooks.summary() : null;
  if (!s || !s.ok) return '';
  const pts = (s.all_series || []).filter((x) => x && x.all != null);
  const vals = pts.map((x) => Number(x.all));
  const hi = vals.length ? Math.max(...vals) : null, lo = vals.length ? Math.min(...vals) : null;
  const pp = (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${num(v, 2)}pp`);
  const pill = (k, v, cl) => `<span class="evo-kpi-pill"><i>${k}</i><b${cl ? ` class="${cl}"` : ''}>${v}</b></span>`;
  const strong = Number(s.strong || 0), weak = Number(s.weak || 0), total = strong + weak;
  const upW = total > 0 ? ((strong / total) * 100).toFixed(1) : '50.0';
  const dnW = total > 0 ? ((weak / total) * 100).toFixed(1) : '50.0';
  return `<div class="evo-info" title="时段 ${esc(String(pts[0]?.t || ''))} → ${esc(String(pts[pts.length - 1]?.t || ''))}">`
    + `<div class="evo-kpi-row">${pill('起点', pct(s.first_all), clsUp(s.first_all))}${pill('末值', pct(s.last_all), clsUp(s.last_all))}`
    + `${pill('日内', pp(s.all_delta), clsUp(s.all_delta))}`
    + `${pill('峰 / 谷', `${hi == null ? '—' : `${num(hi, 2)}%`} / ${lo == null ? '—' : `${num(lo, 2)}%`}`, '')}</div>`
    + `<div class="evo-breadth"><span class="evo-breadth-lbl">强 <b class="up">${num(strong, 0)}</b></span>`
    + `<span class="evo-breadth-bar"><i class="evo-breadth-up" style="width:${upW}%"></i><i class="evo-breadth-dn" style="width:${dnW}%"></i></span>`
    + `<span class="evo-breadth-lbl">弱 <b class="down">${num(weak, 0)}</b></span></div></div>`;
}

export function buildEvoHtml(st, cfg) {
  const track = trackOf(st), snaps = evoSnaps(st);
  const staleWarn = track?.stale
    ? `<div class="stale-warn">⚠ 日内演化轨迹断更：${esc(track.stale_reason || '')}（下图冻结在末点，非实时）</div>` : '';
  if (!snaps.length) return `${staleWarn}<p class="muted">盘中 60s 采样后出现</p>`;
  const last = snaps[snaps.length - 1], amv = last.all, sel = pick(st, last), isAmv = st.mode === 'amv';
  const amvTxt = amv == null ? '—' : `<b class="${clsUp(amv)}">${pct(amv)}</b>`;
  const seg = (act, items, cur) => `<span class="evo-seg">${items.map(([k, t]) =>
    `<button class="${cur === k ? 'on' : ''}" data-act="${act}" data-v="${k}" aria-pressed="${cur === k}">${t}</button>`).join('')}</span>`;
  const modeSeg = seg('evo-mode', [['quote', '行情涨跌'], ['amv', 'AMV涨跌']], st.mode);
  const dirSeg = seg('evo-dir', [['pos', '正向'], ['neg', '负向'], ['all', '正负对比']], st.dir);
  const srtSeg = seg('evo-srt', [['contrib', '指数贡献'], ['amv', 'AMV涨跌']], st.srt);
  const bfBtn = `<button class="evo-bf" data-act="evo-bf" title="检查轨迹缺口；缺则用 1m K线重放补录（后台约 6-8 分钟）">${bfLabel(st)}</button>`;
  const leftTip = `${isAmv ? '真实存档 ' : '指数分钟线 '}${evoTime(snaps)} ｜ ${snaps.length} 点`;
  const leftMeta = `<span class="evo-meta" title="${esc(leftTip)}">${esc((last.ts || '').slice(11, 16))} · ${snaps.length}点</span>`;
  const wDate = String(track?.weights_date || '—');
  const wShort = /^\d{4}-\d{2}-\d{2}$/.test(wDate) ? wDate.slice(5) : wDate;
  const rightMeta = `<span class="evo-meta" title="${esc(`基准 ${wDate} ｜ 单位 ${unitOf(st)} ｜ 光标移动时榜单与柱状图切到该时点`)}">基准 ${esc(wShort)} · ${unitOf(st)}</span>`;
  const idxOn = idxOnList(st);
  const sub = isAmv ? amvTxt : (idxOn.length ? idxOn.map((p) => p[1]).join(' / ') : '六指数待选');
  return `${staleWarn}<div class="evo-split"><div class="evo-pane"><div class="evo-hd">`
    + `<h3 class="evo-h">${isAmv ? MODE_TITLE.amv : MODE_TITLE.quote} <span class="evo-sub">${sub}</span>${leftMeta}</h3>`
    + `<span class="evo-ctl"><span class="evo-k">叠加模式</span>${modeSeg}${bfBtn}</span></div>`
    + `${isAmv ? amvChart(st, undefined, cfg) : quoteChart(st, undefined, cfg)}`
    + (isAmv ? '\n        ' + allInfoHtml(st) : '')
    + `${idxLegend(st, cfg)}<div class="evo-card" hidden></div></div>`
    + `<div class="evo-pane"><div class="evo-hd"><h3 class="evo-h">指数贡献演变${rightMeta}</h3>`
    + `<span class="evo-ctl">${dirSeg}<span class="evo-k">排序</span>${srtSeg}</span></div>`
    + `<div class="evo-cw">${contribChart(st, cfg)}${rankHtml(st, sel, cfg)}</div></div></div>`;
}

export const baseLabel = (st) => (st.mode === 'amv' ? '活跃指数' : '全A（基准）');

export function cursorRows(st, snap, pal) {
  return [
    { k: baseLabel(st), c: 'var(--accent)', v: snap.all == null ? null : snap.all },
    ...drawnIdx(st).map((p) => ({ k: p[1], c: idxColor(p[0], pal), v: idxVal(snap, p[0]) })),
  ];
}

export function rangeRows(st, s0, s1, pal) {
  const rows = (s0.all != null && s1.all != null) ? [{ k: baseLabel(st), c: 'var(--accent)', v: s1.all - s0.all }] : [];
  drawnIdx(st).forEach((p) => {
    const v0 = idxVal(s0, p[0]), v1 = idxVal(s1, p[0]);
    rows.push({ k: p[1], c: idxColor(p[0], pal), v: (v0 == null || v1 == null) ? null : v1 - v0 });
  });
  return rows;
}
