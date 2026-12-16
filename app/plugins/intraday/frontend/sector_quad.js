// intraday 卡 · 板块轮动四象气泡图（纯 HTML/SVG，零裸色、import 期零 DOM 副作用）
import { esc, num, clsUp } from './format.js';
import { snapsOf, latestOf, chgValOf, valOf, contribOf, gapBreak } from './caliber.js';
import { tradingMin } from './evo_calc.js';
import {
  isCelestialThemeActive, classifyCelestials, renderCelestialDefs,
  renderCelestialBubble, renderCelestialLegendHtml,
} from '../../../web/shared/quad_celestial.js';
import { emaSmooth, catmullRomD, taperedRibbonPath, clampToPlot, placePinnedLabels } from '../../../web/shared/quad_geom.js';

const QUAD_N = 10;
const fx = (v) => v.toFixed(1);

function axisRange(vals, fallback) {
  const lo = Math.min(...vals, 0), hi = Math.max(...vals, 0);
  const pad = (hi - lo) * 0.12 || fallback;
  return [lo - pad, hi + pad];
}

function surgeCandidateIndices(snaps) {
  if (!Array.isArray(snaps) || snaps.length < 2) return [];
  const lastIdx = snaps.length - 1, lastTm = tradingMin(snaps[lastIdx].ts), cands = [];
  for (let i = lastIdx - 1; i >= 0; i -= 1) {
    if (gapBreak(snaps, i + 1) && tradingMin(snaps[i + 1].ts) - tradingMin(snaps[i].ts) > 3) break;
    const dt = lastTm - tradingMin(snaps[i].ts);
    if (dt > 35) break;
    if (dt >= 10) cands.push({ idx: i, dist: Math.abs(dt - 20) });
  }
  return cands.sort((a, b) => a.dist - b.dist).map((c) => c.idx);
}

function pinnedLabelsSvg(pts, pinOn, fillOf, plotBox) {
  const labelItems = pts.filter((p) => pinOn(p.r.code))
    .map((p) => ({ cx: p.cx, cy: p.cy, r: p.rr, text: p.r.name, weight: p.r.weight, meta: p }));
  if (!labelItems.length) return '';
  const placed = placePinnedLabels(labelItems, pts.map((p) => ({ cx: p.cx, cy: p.cy, r: p.rr })),
    plotBox, { lineHeight: 10, cjkPx: 10, asciiPx: 5.8 });
  return placed.map((pl) => {
    const p = pl.item.meta, r = pl.rect, tx = fx(r.x + 1), ty = fx(r.y + r.h / 2), name = esc(p.r.name);
    const lead = pl.lead ? `<line class="st-lead" x1="${fx(pl.lead.x1)}" y1="${fx(pl.lead.y1)}" x2="${fx(pl.lead.x2)}" y2="${fx(pl.lead.y2)}"/>` : '';
    return `${lead}<text class="st-blab-h" x="${tx}" y="${ty}">${name}</text>`
      + `<text class="st-blab" x="${tx}" y="${ty}" style="fill:${fillOf(p.r)}">${name}</text>`;
  }).join('');
}

export function quadHtml(st) {
  const track = st.track, latest = latestOf(track);
  if (!latest) { st.celestials = null; return '<p class="muted">四象：暂无数据</p>'; }
  const wmap = (track && track.weights) || {}, snaps = snapsOf(track);
  const all = Object.keys(latest.boards || {}).map((c) => {
    const b = latest.boards[c] || {}, contrib = contribOf(track, c, latest);
    const series = snaps.map((s) => {
      const xx = chgValOf(s, c, st.chg), yy = valOf(track, s, c, st.cal);
      return (xx == null || yy == null) ? null : { x: xx, y: yy };
    }).filter(Boolean);
    return {
      code: c, name: b.name || c, weight: wmap[c],
      x: chgValOf(latest, c, st.chg), y: valOf(track, latest, c, st.cal),
      relY: valOf(track, latest, c, 'rel'),
      amvPct: b.amv_pct ?? null, dwLive: contrib == null ? null : contrib / 10, series,
    };
  }).filter((r) => r.weight != null && r.weight > 0 && r.x != null && r.y != null);
  if (!all.length) { st.celestials = null; return '<p class="muted">四象：数据不足（涨幅口径缺失 / 无快照）</p>'; }

  // 全市场分位与中位权重基于全量 all（防御性排除 ALL）
  const poolNoAll = all.filter((r) => String(r.code || '').trim().toUpperCase() !== 'ALL');
  const pool = poolNoAll.length ? poolNoAll : all;
  const poolW = pool.map((r) => r.weight).filter((w) => w > 0).sort((a, b) => a - b);
  const medWeight = poolW.length ? (poolW[Math.floor(poolW.length / 2)] || 1) : 1;
  const poolRelY = pool.map((r) => r.relY).filter((v) => v != null && isFinite(v)).sort((a, b) => a - b);
  const yP95 = poolRelY.length ? poolRelY[Math.min(poolRelY.length - 1, Math.max(0, Math.ceil(poolRelY.length * 0.95) - 1))] : null;

  const desc = all.slice().sort((a, b) => b.y - a.y);
  const topList = desc.slice(0, QUAD_N), topCodes = new Set(topList.map((r) => r.code));
  const botList = desc.slice(-QUAD_N).filter((r) => !topCodes.has(r.code)).reverse();
  const sel = [...topList, ...botList];

  const [xLo, xHi] = axisRange(all.map((r) => r.x), 1);
  const [yLo, yHi] = axisRange(all.map((r) => r.y), 0.5);
  const W = 660, MT = 24, MB = 32, ML = 50, MR = 16, plotW = W - ML - MR, plotH = 400, H = MT + plotH + MB;
  const plotBox = { ml: ML, mt: MT, plotW, plotH };
  const X = (v) => ML + (v - xLo) / (xHi - xLo) * plotW;
  const Y = (v) => MT + plotH * (1 - (v - yLo) / (yHi - yLo));
  const k = 26 / Math.sqrt(Math.max(...all.map((r) => r.weight), 1));
  const R = (r) => Math.max(4, Math.min(26, k * Math.sqrt(Math.max(r.weight, 0.0001))));
  const fillOf = (r) => (r.x > 0 ? 'var(--up)' : (r.x < 0 ? 'var(--down)' : 'var(--dim)'));
  const quadOf = (r) => (r.x >= 0 ? (r.y >= 0 ? '真强' : '虚涨') : (r.y >= 0 ? '吸筹' : '真弱'));
  const f2 = (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${num(v, 2)}`);
  const pinOn = (code) => st.pins.includes(code);

  const pts = sel.map((r) => {
    const rr = R(r), cl = clampToPlot(X(r.x), Y(r.y), rr, plotBox);
    return { r, cx: cl.cx, cy: cl.cy, rr, clipped: cl.clipped, q: quadOf(r) };
  });
  const x0 = Math.max(ML, Math.min(ML + plotW, X(0))), y0 = Math.max(MT, Math.min(MT + plotH, Y(0)));
  const clipId = 'stqClip-' + st.uid, scopeId = 'it-' + st.uid;

  const doc = typeof document !== 'undefined' ? document : null;
  const celestialOn = isCelestialThemeActive(doc);
  const surgeCands = celestialOn ? surgeCandidateIndices(snaps) : [];
  const surgeOf = (code, curRelY, curX) => {
    if (!surgeCands.length || curRelY == null || curX == null) return { dy: null, dx: null };
    for (const idx of surgeCands) {
      const prevRelY = valOf(track, snaps[idx], code, 'rel'), prevX = chgValOf(snaps[idx], code, st.chg);
      if (prevRelY != null && prevX != null && isFinite(prevRelY) && isFinite(prevX)) return { dy: curRelY - prevRelY, dx: curX - prevX };
    }
    return { dy: null, dx: null };
  };

  let celestialMap = null;
  const quadItemByCode = new Map();
  if (celestialOn) {
    const quadItems = pts.map((p) => {
      const sg = surgeOf(p.r.code, p.r.relY, p.r.x);
      const item = {
        id: p.r.code, code: p.r.code, name: p.r.name, cx: p.cx, cy: p.cy, r: p.rr,
        fill: fillOf(p.r), side: topCodes.has(p.r.code) ? 'in' : 'out', isExit: false,
        weight: p.r.weight, weightRatio: medWeight > 0 ? p.r.weight / medWeight : 1,
        dw: p.r.dwLive, amvPct: p.r.amvPct, pricePct: p.r.x, excessY: p.r.relY,
        diverge: null, flow: null, bull: null, isNew: false, isReentry: false,
        flipped: false, rankDelta: null, surgeDy: sg.dy, surgeDx: sg.dx,
      };
      quadItemByCode.set(item.id, item);
      return item;
    });
    const quadCtx = { mode: 'intraday', period: 1, isIndexLayer: false, poolSize: sel.length, medWeight, yP95 };
    celestialMap = classifyCelestials(quadItems, quadCtx);
    st.celestials = { map: celestialMap, items: quadItemByCode, ctx: quadCtx };
  } else st.celestials = null;

  const qBg = [
    [x0, MT, ML + plotW - x0, y0 - MT, 'var(--up)', 0.05],
    [ML, MT, x0 - ML, y0 - MT, 'var(--accent)', 0.03],
    [ML, y0, x0 - ML, MT + plotH - y0, 'var(--down)', 0.05],
    [x0, y0, ML + plotW - x0, MT + plotH - y0, 'var(--warn)', 0.03],
  ].map(([rx, ry, rw, rh, col, op]) =>
    `<rect x="${fx(rx)}" y="${fx(ry)}" width="${fx(Math.max(0, rw))}" height="${fx(Math.max(0, rh))}" style="fill:${col};fill-opacity:${op}"/>`
  ).join('');

  let gridSvg = '';
  for (let t = 0; t <= 5; t++) {
    const v = yLo + (yHi - yLo) * t / 5, y = Y(v);
    gridSvg += `<line class="st-grid" x1="${ML}" y1="${fx(y)}" x2="${ML + plotW}" y2="${fx(y)}"/>`
      + `<text class="st-ytx" x="${ML - 7}" y="${fx(y + 3)}" text-anchor="end">${fx(v)}</text>`;
  }
  for (let t = 0; t <= 6; t++) {
    const v = xLo + (xHi - xLo) * t / 6, x = X(v);
    gridSvg += `<line class="st-grid" x1="${fx(x)}" y1="${MT}" x2="${fx(x)}" y2="${MT + plotH}"/>`
      + `<text class="st-xtx" x="${fx(x)}" y="${MT + plotH + 15}" text-anchor="middle">${fx(v)}</text>`;
  }

  const bw = 38, bh = 18;
  const badgesSvg = [
    ['真强', ML + plotW - bw - 8, MT + 8, 'st-qb-up'],
    ['吸筹', ML + 8, MT + 8, 'st-qb-acc'],
    ['真弱', ML + 8, MT + plotH - bh - 8, 'st-qb-dn'],
    ['虚涨', ML + plotW - bw - 8, MT + plotH - bh - 8, 'st-qb-warn'],
  ].map(([txt, bx, by, c]) =>
    `<g class="st-qbadge ${c}"><rect x="${fx(bx)}" y="${fx(by)}" width="${bw}" height="${bh}" rx="9"/>`
    + `<text x="${fx(bx + bw / 2)}" y="${fx(by + bh / 2 + 0.5)}" text-anchor="middle" dominant-baseline="central">${txt}</text></g>`
  ).join('');

  const trailsSvg = pts.map((p) => {
    const tp0 = p.r.series.map((v) => (v == null ? null : { x: X(v.x), y: Y(v.y) })).filter(Boolean);
    if (tp0.length < 2) return '';
    tp0[tp0.length - 1] = { x: p.cx, y: p.cy };
    const tp = emaSmooth(tp0, 0.3), w1 = 0.6 * p.rr, w0 = Math.max(0.7, w1 * 0.25);
    const rib = taperedRibbonPath(tp, w0, w1, 40, { smooth: true }), d2 = catmullRomD(tp);
    const col = p.r.x > 0 ? 'var(--up)' : 'var(--down)', code = esc(p.r.code);
    return (rib ? `<path class="st-trail" data-code="${code}" d="${rib}" style="fill:${col};opacity:0.08;pointer-events:none"/>` : '')
      + `<path class="st-tg" data-code="${code}" d="${d2}" pathLength="100" style="stroke:color-mix(in srgb, ${col} 45%, var(--card2));opacity:0"/>`
      + `<path class="st-tf" data-code="${code}" d="${d2}" pathLength="100" style="stroke:${col};opacity:0"/>`;
  }).join('');

  const bubblesSvg = pts.map((p) => {
    const on = pinOn(p.r.code), bb = latest.boards[p.r.code], code = esc(p.r.code);
    const ab = (bb && bb.amv_pct != null) ? `${num(bb.amv_pct, 2)}%（含 v9 日衰减）` : '—';
    const rawTip = `${p.r.name} ｜ 涨幅 ${f2(p.r.x)}% ｜ 超额 ${f2(p.r.y)}pp ｜ 权重 ${num(p.r.weight, 2)}% ｜ 绝对 amv_pct ${ab} ｜ ${p.q}`;
    const rawAria = `${p.r.name} 涨幅 ${f2(p.r.x)}% 超额 ${f2(p.r.y)}pp 权重 ${num(p.r.weight, 2)}% ${p.q}`;
    const pinRingHtml = on ? `<circle cx="${fx(p.cx)}" cy="${fx(p.cy)}" r="${fx(p.rr + 4.6)}" fill="none" style="stroke:var(--accent)" stroke-width="1.4" stroke-dasharray="3 2"/>` : '';
    if (celestialOn) {
      return renderCelestialBubble(quadItemByCode.get(p.r.code), celestialMap?.get(p.r.code) || null, {
        scopeId, plotClipId: clipId, wrapperClass: `st-bub${on ? ' on' : ''}`,
        wrapperAttrs: `data-code="${code}"`, dashAttr: '', pinRingHtml, ariaLabel: rawAria, titleAttr: rawTip,
      });
    }
    const col = fillOf(p.r);
    return `<g class="st-bub${on ? ' on' : ''}" data-code="${code}" tabindex="0" role="button" aria-label="${esc(rawAria)}" title="${esc(rawTip)}">`
      + `<circle class="st-bub-halo" cx="${fx(p.cx)}" cy="${fx(p.cy)}" r="${fx(p.rr + 3.2)}" style="fill:${col}" fill-opacity="0.14"/>`
      + pinRingHtml
      + `<circle class="st-bub-core" cx="${fx(p.cx)}" cy="${fx(p.cy)}" r="${fx(p.rr)}" style="fill:${col};stroke:${col}" fill-opacity="0.72" stroke-width="1.4"/>`
      + (p.rr >= 7 ? `<circle class="st-bub-hi" cx="${fx(p.cx - p.rr * 0.32)}" cy="${fx(p.cy - p.rr * 0.32)}" r="${fx(Math.max(1.5, p.rr * 0.22))}"/>` : '')
      + `</g>`;
  }).join('');

  const maxAbsY = Math.max(0.01, ...sel.map((r) => Math.abs(r.y)));
  const rowHtml = (r) => {
    const col = fillOf(r), barW = Math.max(8, Math.min(100, Math.abs(r.y) / maxAbsY * 100)).toFixed(0), code = esc(r.code);
    return `<div class="st-ql${pinOn(r.code) ? ' pin' : ''}" data-code="${code}" data-act="st-goto" data-goto="${code}" role="button" tabindex="0">`
      + `<i class="st-ql-dot" style="background:${col}"></i><span class="st-ql-name">${esc(r.name)}</span>`
      + `<span class="st-ql-bar"><i style="width:${barW}%;background:${col}"></i></span>`
      + `<span class="st-ql-val ${clsUp(r.y)}">${f2(r.y)}</span></div>`;
  };
  const celLegend = renderCelestialLegendHtml(doc);
  const fullTip = `x=板块真实涨幅（流通市值${st.chg === 'w' ? '加权' : '等权'}，剔首日新股，%）· y=超额（amv_pct−沪深全A，pp）｜ 四象限：右上真强（涨+活跃强）· 左上吸筹（跌+活跃强）· 左下真弱（跌+活跃弱）· 右下虚涨（涨+活跃弱）｜ 气泡=权重 · 色=涨幅方向 · 尾迹=当天 (x,y) 轨迹 ｜ 显示前 ${QUAD_N} + 后 ${QUAD_N}（${sel.length}/${all.length}）｜ 悬停高亮看信息 · 点气泡钉住（钉住后就地显示板块名）· 点右侧榜单跳到下方研究卡`;

  return `<div class="st-quad-wrap"><div class="st-quad-stage">`
    + `<svg class="st-quad" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="四象气泡图 ${sel.length} 个板块">`
    + `<defs><clipPath id="${clipId}"><rect x="${ML}" y="${MT}" width="${plotW}" height="${plotH}" rx="6"/></clipPath>${celestialOn ? renderCelestialDefs(scopeId, celestialMap) : ''}</defs>`
    + `<g clip-path="url(#${clipId})">${qBg}</g>${gridSvg}`
    + `<text class="st-axis-u" x="${ML - 7}" y="${MT - 8}" text-anchor="end">超额 pp</text>`
    + `<text class="st-axis-u" x="${ML + plotW}" y="${MT + plotH + 28}" text-anchor="end">涨幅 %</text>`
    + `<line class="st-base" x1="${fx(x0)}" y1="${MT}" x2="${fx(x0)}" y2="${MT + plotH}"/>`
    + `<line class="st-base" x1="${ML}" y1="${fx(y0)}" x2="${ML + plotW}" y2="${fx(y0)}"/>`
    + badgesSvg + `<g clip-path="url(#${clipId})">${trailsSvg}</g>${bubblesSvg}`
    + pinnedLabelsSvg(pts, pinOn, fillOf, plotBox) + `</svg></div>`
    + `<aside class="st-qlist" aria-label="四象板块强弱榜">`
    + `<div class="st-qlist-hd">前 ${topList.length} · 强势</div><div class="st-qlist-grp">${topList.map(rowHtml).join('')}</div>`
    + (botList.length ? `<div class="st-qlist-hd st-qlist-hd-dn">后 ${botList.length} · 弱势</div><div class="st-qlist-grp">${botList.map(rowHtml).join('')}</div>` : '')
    + `</aside></div>`
    + (celLegend ? `<div class="st-quad-cel-leg">${celLegend}</div>` : '')
    + `<div class="src st-quad-leg" title="${esc(fullTip)}">x=涨幅(%) · y=超额(pp) · 气泡=权重 · 显示 ${sel.length}/${all.length} ｜ 悬停高亮轨迹 · 点气泡钉住 · 点榜单跳研究卡${snaps.length < 2 ? ' ｜ 单点日无尾迹' : ''}</div>`;
}
