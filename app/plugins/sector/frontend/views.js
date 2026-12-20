// 板块卡片 · 图视图（网格 / 四象，DOM 与类名对齐 8002）
import { el, esc } from './board.js';
import { mlBadgeHtml } from './mainline_view.js';
import {
  isCelestialThemeActive, classifyCelestials, renderCelestialDefs,
  renderCelestialBubble, formatCelestialTip, renderCelestialLegendHtml,
} from '../../../web/shared/quad_celestial.js';
import { taperedRibbonPath, clampToPlot, placePinnedLabels } from '../../../web/shared/quad_geom.js';
import { toSectorQuadItem } from './cosmic_quad.js';

const VIZ_SPARK_DAYS = 60, TRAIL_IDLE = 0.26, TRAIL_DIM = 0.06, LAB_STEP_MAX = 13.5, LAB_STEP_MIN = 10, EPS = 1e-3, K_TRAIL = 10;
let _quadUidSeq = 0;
const vizCls = (v) => (v == null ? 'viz-fl' : (v > 0 ? 'viz-up' : (v < 0 ? 'viz-dn' : 'viz-fl')));
const vizFmt = (v, n) => (v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(n == null ? 2 : n));
const f1 = (v) => Number(v).toFixed(1);

export function vizRows(lists, flowMap, isPick, idxRows) {
  const pick = (r, side, isExit) => {
    if (isPick && !isPick(r)) return null;
    const f = flowMap[r.code] || {};
    return {
      j: r.j, code: r.code, name: r.name, l1: r.l1, side, isExit: !!isExit, weight: (r.weight ?? 0) / 1e4,
      dw: (r.d ?? 0) / 1e4, pct: f.amv_pct ?? null, flow: f.main == null ? null : f.main / 1e4,
      rank: r.rank, rankPrev: r.rankPrev, streak: r.streak, isNew: r.isNew, isReentry: r.isReentry, flipped: !!r.flipped,
    };
  };
  if (idxRows) return idxRows.map((r) => pick(r, 'all'));
  if (!lists || lists.warmup) return [];
  return [...lists.topIn.map((r) => pick(r, 'in')), ...lists.exitsIn.map((r) => pick(r, 'in', true)),
    ...lists.topOut.map((r) => pick(r, 'out')), ...lists.exitsOut.map((r) => pick(r, 'out', true))];
}

function sparkSvg(C, j) {
  const w = C.weight, hi = C.dayB, lo = Math.max(0, hi - VIZ_SPARK_DAYS + 1), T = C.total || null, vals = [], mas = [];
  let last = null;
  for (let d = lo; d <= hi; d++) {
    const v = (w[d]?.[j] != null && T?.[d] != null) ? (w[d][j] / 1e6) * T[d] : last;
    if (v == null) continue;
    last = v; vals.push(v);
    const a = Math.max(0, vals.length - 10);
    let s2 = 0; for (let t = a; t < vals.length; t++) s2 += vals[t];
    mas.push(s2 / (vals.length - a));
  }
  if (vals.length < 2) return '';
  const all = vals.concat(mas), mn = Math.min(...all), rg = (Math.max(...all) - mn) || 1;
  const path = (a) => a.map((v, i) => `${i ? 'L' : 'M'}${(i / (vals.length - 1) * 100).toFixed(2)} ${(28 - (v - mn) / rg * 24 - 2).toFixed(2)}`).join(' ');
  return `<svg class="s" viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true"><path d="${path(mas)}" fill="none" stroke="var(--dim)" stroke-width="0.9" stroke-dasharray="2 2"/><path d="${path(vals)}" fill="none" stroke="${vals[vals.length - 1] >= mas[mas.length - 1] ? 'var(--up-solid)' : 'var(--down-solid)'}" stroke-width="1.4"/></svg>`;
}

function badgeOf(r) {
  const t = [], out = r.side === 'out', sideTxt = `${out ? '后' : '前'}10%榜`;
  if (r.isExit) t.push(`<i class="bg bg-ex" title="退出${sideTxt}">✕</i>`);
  else if (r.isNew) t.push(`<i class="bg bg-new" title="新进${sideTxt}">✦</i>`);
  else if (r.isReentry) t.push(`<i class="bg bg-re" title="重入${sideTxt}">↻</i>`);
  if (r.streak != null && Math.abs(r.streak) >= 2) t.push(`<i class="bg bg-st" title="连续在${sideTxt} ${Math.abs(r.streak)} 日">${out ? '▼' : '▲'}${Math.abs(r.streak)}</i>`);
  if (!r.isExit && r.rank != null && r.rankPrev != null && r.rankPrev !== r.rank) { const md = r.rankPrev - r.rank; t.push(`<i class="bg bg-rk" title="名次${md > 0 ? '上升' : '下降'} ${Math.abs(md)}">${md > 0 ? '↑' : '↓'}${Math.abs(md)}</i>`); }
  return t.length ? ` <span class="b">${t.join('')}</span>` : '';
}

function tipHtml(r, ml, celTip) {
  const where = r.side === 'in' ? '前10%榜' : (r.side === 'out' ? '后10%榜' : '');
  const st = (where && r.streak != null && Math.abs(r.streak) >= 2) ? `　连续在${where} ${Math.abs(r.streak)} 日` : '';
  return `<b>${esc(r.name)}</b>${r.l1 && r.l1 !== r.name ? ` <span style="color:var(--dim)">${esc(r.l1)}</span>` : ''}${ml?.label ? `　主线：<b>${esc(ml.label)}</b>` : ''}<br>`
    + `权重 <b>${r.weight.toFixed(2)}%</b>　权重变化 <span class="${vizCls(r.dw)}">${vizFmt(r.dw)} pp</span><br>`
    + `活跃涨跌 <span class="${vizCls(r.pct)}">${vizFmt(r.pct)}%</span><br>`
    + `主力净流入 <span class="${vizCls(r.flow)}">${vizFmt(r.flow, 1)} 亿</span>${st}${r._ov ? '　<span style="color:var(--dim)">（端点已溢出·裁到边界）</span>' : ''}${celTip?.html || ''}`;
}

function vizBind(host, rows, o) {
  const byKey = new Map(rows.map((r) => [`${r.side}|${r.code}`, r])), mlOf = (r) => (o.idxMode ? null : o.mainlineMap?.[r.code]);
  const celTipOf = (r) => { const k = `${r.side}|${r.code}`, info = o.celestialMap?.get(k); return (info && o.quadItemByKey) ? formatCelestialTip(info, o.quadItemByKey.get(k), o.quadCtx) : null; };
  const open = (r) => { o.tipHide?.(); o.onOpen(r.code, r.name); };
  host.querySelectorAll('[data-vkey]').forEach((n) => {
    const r = byKey.get(n.dataset.vkey); if (!r) return;
    n.addEventListener('mouseenter', (e) => o.tipShow(tipHtml(r, mlOf(r), celTipOf(r)), e));
    n.addEventListener('mousemove', (e) => o.tipShow(null, e, true));
    n.addEventListener('mouseleave', () => o.tipHide?.());
    n.addEventListener('focus', () => { const b = n.getBoundingClientRect(); o.tipShow(tipHtml(r, mlOf(r), celTipOf(r)), { clientX: b.left + b.width, clientY: b.top }); });
    n.addEventListener('blur', () => o.tipHide?.());
    if (n.hasAttribute('data-nocard')) return;
    n.addEventListener('click', () => open(r));
    n.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(r); } });
  });
}

export function renderGrid(o) {
  const { rows, C, levelName, idxMode } = o, mlMap = o.mainlineMap || {}, host = el('div');
  if (!rows.length) { host.append(el('div', { class: 'viz-cap' }, '该层暂无可视化数据')); return host; }
  const cellCtx = (r) => ((idxMode && !/\.TI$/i.test(String(r.code || ''))) ? 'stock' : 'sector');
  const cell = (r) => `<div class="viz-cell" tabindex="0" role="button" data-vkey="${r.side}|${r.code}" data-ctx="${cellCtx(r)}" data-code="${esc(r.code)}" data-name="${esc(r.name || r.code)}" aria-label="${esc(r.name)}，权重变化 ${vizFmt(r.dw)} 个百分点"><div class="n">${esc(r.name)}${!idxMode ? mlBadgeHtml(mlMap[r.code]) : ''}${badgeOf(r)}</div>${sparkSvg(C, r.j)}<div class="f"><span class="${vizCls(r.dw)}">${vizFmt(r.dw)}pp</span><span class="${vizCls(r.pct)}">${vizFmt(r.pct)}%</span></div></div>`;
  const col = (title, list, asc) => {
    const sorted = list.slice().sort((a, b) => (!!a.isExit !== !!b.isExit ? (a.isExit ? 1 : -1) : (asc ? a.dw - b.dw : b.dw - a.dw)));
    return `<div class="viz-col"><div class="viz-col-hd">${esc(title)}（${sorted.length}）</div><div class="viz-grid">${sorted.map(cell).join('')}</div></div>`;
  };
  host.innerHTML = idxMode
    ? `<div class="viz-grids one">${col(levelName + ' · 全部', rows, false)}</div>`
    : `<div class="viz-grids">${col(levelName + ' · 前10%', rows.filter((r) => r.side === 'in'), false)}${col(levelName + ' · 后10%', rows.filter((r) => r.side === 'out'), true)}</div>`;
  vizBind(host, rows, o);
  return host;
}

export function renderQuad(o) {
  const { rows, C, flowMap, levelName } = o, host = el('div');
  if (!rows.length) { host.append(el('div', { class: 'viz-cap' }, '该层暂无可视化数据')); return host; }
  const S = renderQuad._s || (renderQuad._s = { pins: [], hover: null });
  if (!S.pins) S.pins = [];

  const W = Math.max(720, Math.round(host.clientWidth || o.width || 760)), MT = 30, MB = 34, ML = 56, MR = 158, plotW = W - ML - MR;
  const plotH = Math.min(Math.max(460, Math.ceil(rows.length * LAB_STEP_MAX + 16)), Math.max(460, (window.innerHeight || 900) - 230));
  const step = Math.min(LAB_STEP_MAX, Math.max(LAB_STEP_MIN, (plotH - 16) / Math.max(1, rows.length))), H = MT + plotH + MB;

  const ws = rows.map((r) => (r.weight > 0 ? r.weight : 0)).sort((a, b) => a - b);
  let med = ws.length ? ws[Math.floor(ws.length / 2)] : 0;
  if (!(med > 0)) med = ws.length ? ws[ws.length - 1] || 1 : 1;
  const ratio = (r) => Math.max((r.weight > 0 ? r.weight : EPS * med) / med, EPS);
  const lgs = rows.map((r) => Math.log10(ratio(r)));
  let lLo = Math.min(0, ...lgs), lHi = Math.max(0, ...lgs); const lpd = (lHi - lLo) * 0.08 || 0.3; lLo -= lpd; lHi += lpd;
  const X = (rt) => ML + (Math.log10(Math.max(rt, EPS)) - lLo) / (lHi - lLo) * plotW;

  const dys = rows.map((r) => r.dw);
  let yLo = Math.min(0, ...dys), yHi = Math.max(0, ...dys); const ypd = (yHi - yLo) * 0.12 || 0.2; yLo -= ypd; yHi += ypd;
  const Y = (v) => MT + plotH * (1 - (v - yLo) / (yHi - yLo));

  const kk = 26 / Math.sqrt(Math.max(med, ...rows.map((r) => r.weight)) || 1);
  const R = (r) => Math.max(4, Math.min(28, kk * Math.sqrt(Math.max(r.weight, 0.0001))));
  const fillOf = (r) => (r.pct == null ? 'var(--dim)' : (r.pct > 0 ? 'var(--up-solid)' : (r.pct < 0 ? 'var(--down-solid)' : 'var(--dim)')));
  const dashOf = (r) => (r.side === 'out' ? ' stroke-dasharray="4 3"' : '');
  const quadOf = (rt, dw) => (rt >= 1 ? (dw >= 0 ? '领先' : '走弱') : (dw >= 0 ? '改善' : '落后'));
  const short = (s) => { const t = String(s); return t.length > 8 ? t.slice(0, 8) + '…' : t; };
  const keyOf = (r) => `${r.side}|${r.code}`;

  S.pins = S.pins.filter((k) => rows.some((r) => keyOf(r) === k));
  if (S.hover && !rows.some((r) => keyOf(r) === S.hover)) S.hover = null;
  const plot = { ml: ML, mt: MT, plotW, plotH };
  const pts = rows.map((r) => {
    const rt = ratio(r), rr = R(r), cl = clampToPlot(X(rt), Y(r.dw), rr, plot);
    if (cl.clipped) r._ov = true; else delete r._ov;
    return { r, rt, cx: cl.cx, cy: cl.cy, rr, fill: fillOf(r), q: quadOf(rt, r.dw) };
  });

  const wMat = C.weight, DB = C.dayB, DA = o.dayA ?? Math.max(0, DB - (C.winN || 1)), tStart = Math.max(0, DB - K_TRAIL + 1);
  const tDays = Array.from({ length: DB - tStart + 1 }, (_, i) => tStart + i);
  const wPct = (d, j) => (wMat?.[d] && j != null && wMat[d][j] != null) ? wMat[d][j] / 1e4 : null;
  const medDays = tDays.map((d) => { const arr = rows.map((r) => wPct(d, r.j)).filter((v) => v != null && v > 0).sort((a, b) => a - b); return arr.length ? arr[Math.floor(arr.length / 2)] : 0; });
  const ptsByKey = new Map(pts.map((p) => [keyOf(p.r), p]));
  const trailOf = (r) => {
    const base = wPct(DA, r.j); if (base == null) return [];
    const tr = []; tDays.forEach((d, i) => { const v = wPct(d, r.j), md = medDays[i]; if (v != null && md > 0) tr.push({ d, x: X(Math.max(v / md, EPS)), y: Y(v - base) }); });
    const pp = ptsByKey.get(keyOf(r));
    if (tr.length && pp && tr[tr.length - 1].d === DB) tr[tr.length - 1] = { x: pp.cx, y: pp.cy };
    return tr;
  };

  const isIdx = !rows.some((r) => r.side === 'in' || r.side === 'out');
  const draw = isIdx ? pts : pts.slice().sort((a, b) => (a.r.side !== b.r.side ? (a.r.side === 'in' ? -1 : 1) : (!!a.r.isExit !== !!b.r.isExit ? (a.r.isExit ? 1 : -1) : (a.r.side === 'in' ? b.r.dw - a.r.dw : a.r.dw - b.r.dw))));
  let labCursor = MT + 6;
  const labs = pts.map((p) => ({ p, y: p.cy, pin: S.pins.includes(keyOf(p.r)) })).sort((a, b) => (a.pin === b.pin ? a.y - b.y : (a.pin ? -1 : 1)));
  labs.forEach((l) => { l.y = labCursor; labCursor += step; });
  const labShown = labs.filter((l) => l.y <= MT + plotH + 6).length;
  const bullKeys = (bull) => rows.filter((r) => !!flowMap[r.code]?.bull === bull).map(keyOf);
  const cnt = { 领先: 0, 改善: 0, 落后: 0, 走弱: 0 }; pts.forEach((p) => { cnt[p.q]++; });

  const doc = typeof document !== 'undefined' ? document : null;
  const scopeId = 'pvq-' + (o.uid || ('sec' + (++_quadUidSeq))), plotClipId = scopeId + '-plot';
  const celestialOn = isCelestialThemeActive(doc);
  const quadCtx = { mode: 'sector', period: Math.max(1, Number(C?.winN || (DB - DA)) || 1), isIndexLayer: isIdx, poolSize: pts.length, medWeight: med, yP95: null };
  const quadItemByKey = new Map(), quadItems = [];
  if (celestialOn) draw.forEach((p) => { const it = toSectorQuadItem(p, flowMap, med); quadItemByKey.set(it.id, it); quadItems.push(it); });
  const celestialMap = celestialOn ? classifyCelestials(quadItems, quadCtx) : null;

  const out = [`<div class="vq-bar"><span class="vq-k">气泡＝权重（越大越重）</span><span class="vq-k"><i class="vq-dot" style="background:var(--up-solid)"></i>涨 <i class="vq-dot" style="background:var(--down-solid)"></i>跌 <i class="vq-dot" style="background:var(--dim)"></i>缺值</span><span class="vq-k"><span class="vq-eg vq-solid"></span>前10%榜 <span class="vq-eg vq-dash"></span>后10%榜</span><span class="vq-k">中位 ${med.toFixed(2)}%</span><span class="vq-k">Top N</span><span class="vz-grp" id="vqTop">`
    + [10, 20, 'all'].map((n) => `<button type="button" data-n="${n}"${(o.vizTopQ ?? 10) === n ? ' class="on"' : ''}>${n === 'all' ? '全部' : n}</button>`).join('')
    + '</span><span class="vq-k">多空</span><span class="vz-grp" id="vqBull">'
    + [['1', '多'], ['0', '空']].map(([v, t]) => { const ks = bullKeys(v === '1'), on = ks.length > 0 && ks.every((k) => S.pins.includes(k)); return `<button type="button" data-bull="${v}"${on ? ' class="on"' : ''} title="一键把「${t}」的气泡全部钉住 / 再点恢复（多空＝AMV 双轨态）">${t}</button>`; }).join('')
    + `</span>${renderCelestialLegendHtml(doc)}<span class="vq-hint">悬停看走势 · 点气泡钉住 · 点板块名开详情卡</span></div><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(levelName)}四象限气泡图，${rows.length} 个板块"><defs><clipPath id="${plotClipId}"><rect x="${ML}" y="${MT}" width="${plotW}" height="${plotH}"/></clipPath>${celestialMap ? renderCelestialDefs(scopeId, celestialMap) : ''}</defs>`];

  for (let t = 0; t <= 5; t++) { const v = yLo + (yHi - yLo) * t / 5, y = Y(v); out.push(`<line class="vq-grid" x1="${ML}" y1="${f1(y)}" x2="${ML + plotW}" y2="${f1(y)}"/><text class="vq-tx" x="${ML - 6}" y="${f1(y + 3.3)}" text-anchor="end">${v.toFixed(2)}</text>`); }
  [0.125, 0.25, 0.5, 1, 2, 4, 8, 16].forEach((v) => { const lv = Math.log10(v); if (lv >= lLo && lv <= lHi) { const x = f1(X(v)); out.push(`<line class="vq-grid" x1="${x}" y1="${MT}" x2="${x}" y2="${MT + plotH}"/><text class="vq-tx" x="${x}" y="${MT + plotH + 15}" text-anchor="middle">×${v}</text>`); } });
  [['领先', ML + plotW - 8, MT + 14, 'end'], ['改善', ML + 8, MT + 14, 'start'], ['落后', ML + 8, MT + plotH - 8, 'start'], ['走弱', ML + plotW - 8, MT + plotH - 8, 'end']].forEach(([t, x, y, an]) => out.push(`<text class="vq-q" x="${x}" y="${y}" text-anchor="${an}">${t} ×${cnt[t]}</text>`));
  out.push(`<line class="vq-axis" x1="${f1(X(1))}" y1="${MT}" x2="${f1(X(1))}" y2="${MT + plotH}"/><line class="vq-axis" x1="${ML}" y1="${f1(Y(0))}" x2="${ML + plotW}" y2="${f1(Y(0))}"/><text class="vq-axn" x="${ML - 6}" y="${MT - 8}" text-anchor="end">区间Δ pp</text><text class="vq-axn" x="${ML + plotW}" y="${MT + plotH + 28}" text-anchor="end">权重水平（÷截面中位，对数轴）→</text><g clip-path="url(#${plotClipId})">`);

  draw.forEach((p) => {
    const tp = trailOf(p.r); if (tp.length < 2) return;
    const d = tp.map((q, i) => `${i ? 'L' : 'M'}${f1(q.x)} ${f1(q.y)}`).join(' '), w1 = 0.6 * p.rr, rib = taperedRibbonPath(tp, Math.max(0.7, w1 * 0.25), w1, 40);
    out.push(`<g class="vq-trail" data-vkey="${esc(keyOf(p.r))}" data-nocard style="opacity:${TRAIL_IDLE};pointer-events:none">${rib ? `<path d="${rib}" fill="${p.fill}" style="fill:color-mix(in srgb, ${p.fill} 55%, var(--card))" opacity="0.5"/>` : ''}<path class="vq-tg" d="${d}" pathLength="100" style="stroke:color-mix(in srgb, ${p.fill} 45%, var(--card));opacity:0"/><path class="vq-tf" d="${d}" pathLength="100" style="stroke:${p.fill};opacity:0"/></g>`);
  });
  out.push('</g>');

  const quadCtxKind = (r) => ((isIdx && !/\.TI$/i.test(String(r.code || ''))) ? 'stock' : 'sector');
  draw.forEach((p) => {
    const k = keyOf(p.r), rawLabel = `${p.r.name || ''}，${p.q}，权重 ${p.r.weight.toFixed(2)}%，区间变化 ${vizFmt(p.r.dw)} pp，活跃涨跌 ${vizFmt(p.r.pct)}%`;
    const semAttrs = `data-ctx="${quadCtxKind(p.r)}" data-code="${esc(p.r.code)}" data-name="${esc(p.r.name || p.r.code)}"`;
    if (celestialOn && celestialMap) {
      const item = quadItemByKey.get(k), info = celestialMap.get(k) || null, celTip = info ? formatCelestialTip(info, item, quadCtx) : null;
      const pinRingHtml = `<circle class="vq-ring" cx="${f1(p.cx)}" cy="${f1(p.cy)}" r="${f1(p.rr + (info?.kind === 'blackhole' ? 4.5 : 3.5))}" fill="none" style="stroke:var(--accent)" stroke-width="1.4" stroke-dasharray="3 2"/>`;
      out.push(renderCelestialBubble(item, info, { scopeId, plotClipId, wrapperClass: 'vq-b', wrapperAttrs: `data-vkey="${esc(k)}" ${semAttrs} data-nocard`, dashAttr: dashOf(p.r), pinRingHtml, ariaLabel: celTip ? `${rawLabel}，${celTip.text}` : rawLabel, exitMark: Boolean(p.r.isExit) }));
      return;
    }
    out.push(`<g class="vq-b" data-vkey="${esc(k)}" ${semAttrs} data-nocard tabindex="0" role="button"${p.r.isExit ? ' opacity="0.45"' : ''} aria-label="${esc(rawLabel)}"><circle class="vq-ring" cx="${f1(p.cx)}" cy="${f1(p.cy)}" r="${f1(p.rr + 3.5)}" fill="none" style="stroke:var(--accent)" stroke-width="1.4" stroke-dasharray="3 2"/><circle cx="${f1(p.cx)}" cy="${f1(p.cy)}" r="${f1(p.rr)}" style="fill:${p.fill};stroke:${p.fill}" fill-opacity="0.80" stroke-width="1.6"${dashOf(p.r)}/>${p.r.isExit ? `<text class="vq-x" x="${f1(p.cx)}" y="${f1(p.cy + 3.5)}" text-anchor="middle">✕</text>` : ''}</g>`);
  });

  const blabPlaced = placePinnedLabels(draw.filter((p) => S.pins.includes(keyOf(p.r))).map((p) => ({ cx: p.cx, cy: p.cy, r: p.rr, text: short(p.r.name), weight: p.r.weight, meta: p })), pts.map((p) => ({ cx: p.cx, cy: p.cy, r: p.rr })), plot, { lineHeight: 10.5, cjkPx: 10.5, asciiPx: 6.1 });
  blabPlaced.forEach((pl) => { if (pl.lead) out.push(`<line class="vq-lead" x1="${f1(pl.lead.x1)}" y1="${f1(pl.lead.y1)}" x2="${f1(pl.lead.x2)}" y2="${f1(pl.lead.y2)}"/>`); });
  blabPlaced.forEach((pl) => { const lx = f1(pl.rect.x + 1), ly = f1(pl.rect.y + pl.rect.h / 2), tx = esc(pl.item.text); out.push(`<text class="vq-blab-h" x="${lx}" y="${ly}">${tx}</text><text class="vq-blab" x="${lx}" y="${ly}" style="fill:${pl.item.meta.fill}">${tx}</text>`); });
  labs.forEach((l) => { const p = l.p, lx = ML + plotW + 2; out.push(`<g class="vq-l" data-vkey="${keyOf(p.r)}" data-ctx="${quadCtxKind(p.r)}" data-code="${esc(p.r.code)}" data-name="${esc(p.r.name || p.r.code)}" tabindex="0" role="button" aria-label="打开 ${esc(p.r.name)} 详情"><rect class="vq-hit" x="${lx}" y="${f1(l.y - step / 2)}" width="150" height="${f1(step)}"/><text class="vq-lab" x="${lx + 6}" y="${f1(l.y + 3.5)}" style="fill:${p.fill}">${esc(short(p.r.name))} ${vizFmt(p.r.dw)}</text></g>`); });
  out.push(`</svg><div class="vq-foot">右上领先（大而走强）· 左上改善（小而走强）· 左下落后（小而走弱）· 右下走弱（大而走弱）｜ 退出行半透明 ✕ ｜ 尾迹＝近 10 交易日（线径由细到粗＝由旧到新，头宽＝气泡直径 30%）｜ 标签 ${labShown}/${rows.length}（点气泡钉住可置顶）｜ ${rows.length} 个气泡</div>`);
  host.innerHTML = out.join('');

  const anyHl = () => S.pins.length > 0 || !!S.hover, isOn = (k) => S.pins.includes(k) || k === S.hover;
  const applyHl = () => {
    host.querySelectorAll('.vq-b, .vq-l').forEach((g) => { const k = g.dataset.vkey, on = isOn(k); g.classList.toggle('vq-dim', anyHl() && !on); g.classList.toggle('vq-hi', on); g.classList.toggle('vq-pin', S.pins.includes(k)); });
    host.querySelectorAll('.vq-trail').forEach((g) => {
      const on = isOn(g.dataset.vkey);
      g.style.opacity = on ? '1' : (anyHl() ? String(TRAIL_DIM) : String(TRAIL_IDLE));
      g.querySelectorAll('.vq-tf, .vq-tg').forEach((n) => { const glow = n.classList.contains('vq-tg'); n.style.opacity = on ? (glow ? '0.22' : '0.85') : '0'; n.style.animation = on ? `vqFlow 1.8s linear ${glow ? '0.22s' : '0s'} infinite` : 'none'; });
    });
  };
  host.querySelectorAll('.vq-b, .vq-l').forEach((g) => {
    ['mouseenter', 'focus'].forEach((ev) => g.addEventListener(ev, () => { S.hover = g.dataset.vkey; applyHl(); }));
    ['mouseleave', 'blur'].forEach((ev) => g.addEventListener(ev, () => { S.hover = null; applyHl(); }));
  });
  host.querySelectorAll('.vq-b').forEach((g) => {
    const toggle = () => { const k = g.dataset.vkey, i = S.pins.indexOf(k); if (i >= 0) S.pins.splice(i, 1); else S.pins.push(k); o.onRerender?.(); };
    g.addEventListener('click', toggle);
    g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } });
  });
  applyHl();
  host.querySelectorAll('#vqTop button').forEach((b) => b.addEventListener('click', () => o.onTopQ?.(b.dataset.n === 'all' ? 'all' : Number(b.dataset.n))));
  host.querySelectorAll('#vqBull button').forEach((b) => b.addEventListener('click', () => {
    const ks = bullKeys(b.dataset.bull === '1'); if (!ks.length) return;
    if (ks.every((k) => S.pins.includes(k))) S.pins = S.pins.filter((k) => !ks.includes(k));
    else ks.forEach((k) => { if (!S.pins.includes(k)) S.pins.push(k); });
    o.onRerender?.();
  }));
  vizBind(host, rows, { ...o, celestialMap, quadItemByKey, quadCtx });
  return host;
}
