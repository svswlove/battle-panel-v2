/**
 * intraday 卡 · 板块轮动四象气泡图（纯 HTML/SVG 构建，零裸色、import 期零 DOM 副作用）
 *
 * 两栏毛玻璃布局：左侧清爽大画布 SVG（660×456，四象微底色 + 气泡/星河天体 + 避让标签 + 流星轨迹），
 * 右侧 HTML 交互榜单侧栏（前 10 强势 / 后 10 弱势，悬停联动气泡与轨迹，点击跳下方研究卡）。
 */

import { esc, num, clsUp } from './format.js';
import { snapsOf, latestOf, chgValOf, valOf, contribOf, gapBreak } from './caliber.js';
import { tradingMin } from './evo_calc.js';
import {
  isCelestialThemeActive,
  classifyCelestials,
  renderCelestialDefs,
  renderCelestialBubble,
  renderCelestialLegendHtml,
} from '../../../web/shared/quad_celestial.js';
import {
  emaSmooth,
  catmullRomD,
  taperedRibbonPath,
  clampToPlot,
  placePinnedLabels,
} from '../../../web/shared/quad_geom.js';

const QUAD_N = 10;

/**
 * 在末点所属连续交易段内（用 tradingMin 折叠正常午休，遇 >3 交易分钟断更截断），
 * 找交易分钟差落于 [10, 35] 且按距 20min 由近到远排序的候选快照索引。
 */
function surgeCandidateIndices(snaps) {
  if (!Array.isArray(snaps) || snaps.length < 2) return [];
  const lastIdx = snaps.length - 1;
  const lastTm = tradingMin(snaps[lastIdx].ts);
  const cands = [];
  for (let i = lastIdx - 1; i >= 0; i -= 1) {
    const stepTm = tradingMin(snaps[i + 1].ts) - tradingMin(snaps[i].ts);
    if (gapBreak(snaps, i + 1) && stepTm > 3) break;
    const dt = lastTm - tradingMin(snaps[i].ts);
    if (dt > 35) break;
    if (dt >= 10) cands.push({ idx: i, dist: Math.abs(dt - 20) });
  }
  cands.sort((a, b) => a.dist - b.dist);
  return cands.map((c) => c.idx);
}

function pinnedLabelsSvg(pts, pinOn, fillOf, ML, MT, plotW, plotH) {
  const labelItems = pts
    .filter((p) => pinOn(p.r.code))
    .map((p) => ({ cx: p.cx, cy: p.cy, r: p.rr, text: p.r.name, weight: p.r.weight, meta: p }));
  if (!labelItems.length) return '';
  const allBubbles = pts.map((p) => ({ cx: p.cx, cy: p.cy, r: p.rr }));
  const placed = placePinnedLabels(
    labelItems,
    allBubbles,
    { ml: ML, mt: MT, plotW, plotH },
    { lineHeight: 10, cjkPx: 10, asciiPx: 5.8 },
  );
  const out = [];
  placed.forEach((pl) => {
    const p = pl.item.meta;
    const r = pl.rect;
    if (pl.lead) {
      out.push('<line class="st-lead" x1="' + pl.lead.x1.toFixed(1)
        + '" y1="' + pl.lead.y1.toFixed(1) + '" x2="' + pl.lead.x2.toFixed(1)
        + '" y2="' + pl.lead.y2.toFixed(1) + '"/>');
    }
    const tx = (r.x + 1).toFixed(1);
    const ty = (r.y + r.h / 2).toFixed(1);
    const fill = fillOf(p.r);
    out.push('<text class="st-blab-h" x="' + tx + '" y="' + ty + '">' + esc(p.r.name) + '</text>');
    out.push('<text class="st-blab" x="' + tx + '" y="' + ty + '" style="fill:' + fill + '">' + esc(p.r.name) + '</text>');
  });
  return out.join('');
}

export function quadHtml(st) {
  const track = st.track;
  const latest = latestOf(track);
  if (!latest) {
    st.celestials = null;
    return '<p class="muted">四象：暂无数据</p>';
  }
  const wmap = (track && track.weights) || {};
  const snaps = snapsOf(track);
  const all = Object.keys(latest.boards || {}).map((c) => {
    const b = latest.boards[c] || {};
    const series = snaps.map((s) => {
      const xx = chgValOf(s, c, st.chg);
      const yy = valOf(track, s, c, st.cal);
      return (xx == null || yy == null) ? null : { x: xx, y: yy };
    }).filter(Boolean);
    const relY = valOf(track, latest, c, 'rel');
    const contrib = contribOf(track, c, latest);
    const dwLive = contrib == null ? null : contrib / 10;
    return {
      code: c,
      name: b.name || c,
      weight: wmap[c],
      x: chgValOf(latest, c, st.chg),
      y: valOf(track, latest, c, st.cal),
      relY,
      amvPct: b.amv_pct == null ? null : b.amv_pct,
      dwLive,
      series,
    };
  }).filter((r) => r.weight != null && r.weight > 0 && r.x != null && r.y != null);
  if (!all.length) {
    st.celestials = null;
    return '<p class="muted">四象：数据不足（涨幅口径缺失 / 无快照）</p>';
  }

  // 全市场分位与中位权重必须在 top10+bot10 截断前基于全量 all 计算（并防御性排除 ALL）
  const poolNoAll = all.filter((r) => String(r.code || '').trim().toUpperCase() !== 'ALL');
  const poolStats = poolNoAll.length ? poolNoAll : all;
  const poolWeights = poolStats.map((r) => r.weight).filter((w) => w > 0).sort((a, b) => a - b);
  const medWeight = poolWeights.length ? (poolWeights[Math.floor(poolWeights.length / 2)] || 1) : 1;
  const poolRelYs = poolStats.map((r) => r.relY).filter((v) => v != null && isFinite(v)).sort((a, b) => a - b);
  const yP95 = poolRelYs.length
    ? poolRelYs[Math.min(poolRelYs.length - 1, Math.max(0, Math.ceil(poolRelYs.length * 0.95) - 1))]
    : null;

  const n = QUAD_N;
  const desc = all.slice().sort((a, b) => b.y - a.y);
  const topList = desc.slice(0, n);
  const topCodes = new Set(topList.map((r) => r.code));
  const botList = desc.slice(-n).filter((r) => !topCodes.has(r.code)).reverse();
  const sel = [...topList, ...botList];

  const xs = all.map((r) => r.x);
  const ys = all.map((r) => r.y);
  let xLo = Math.min.apply(null, xs.concat([0]));
  let xHi = Math.max.apply(null, xs.concat([0]));
  const xp = (xHi - xLo) * 0.12 || 1;
  xLo -= xp;
  xHi += xp;
  let yLo = Math.min.apply(null, ys.concat([0]));
  let yHi = Math.max.apply(null, ys.concat([0]));
  const ypd = (yHi - yLo) * 0.12 || 0.5;
  yLo -= ypd;
  yHi += ypd;

  const W = 660;
  const MT = 24;
  const MB = 32;
  const ML = 50;
  const MR = 16;
  const plotW = W - ML - MR;   // 594
  const plotH = 400;
  const H = MT + plotH + MB;
  const X = (v) => ML + (v - xLo) / (xHi - xLo) * plotW;
  const Y = (v) => MT + plotH * (1 - (v - yLo) / (yHi - yLo));
  const maxW = Math.max.apply(null, all.map((r) => r.weight));
  const k = 26 / Math.sqrt(maxW > 0 ? maxW : 1);
  const R = (r) => Math.max(4, Math.min(26, k * Math.sqrt(Math.max(r.weight, 0.0001))));
  const fillOf = (r) => (r.x > 0 ? 'var(--up)' : (r.x < 0 ? 'var(--down)' : 'var(--dim)'));
  const quadOf = (r) => (r.x >= 0 ? (r.y >= 0 ? '真强' : '虚涨') : (r.y >= 0 ? '吸筹' : '真弱'));
  const f2 = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + num(v, 2));
  const pinOn = (code) => st.pins.indexOf(code) >= 0;

  const plotBox = { ml: ML, mt: MT, plotW, plotH };
  const pts = sel.map((r) => {
    const rr = R(r);
    const cl = clampToPlot(X(r.x), Y(r.y), rr, plotBox);
    return { r, cx: cl.cx, cy: cl.cy, rr, clipped: cl.clipped, q: quadOf(r) };
  });
  const x0 = Math.max(ML, Math.min(ML + plotW, X(0)));
  const y0 = Math.max(MT, Math.min(MT + plotH, Y(0)));
  const clipId = 'stqClip-' + st.uid;
  const scopeId = 'it-' + st.uid;

  const doc = typeof document !== 'undefined' ? document : null;
  const celestialOn = isCelestialThemeActive(doc);
  const surgeCands = celestialOn ? surgeCandidateIndices(snaps) : [];
  const surgeOf = (code, curRelY, curX) => {
    if (!surgeCands.length || curRelY == null || curX == null) return { dy: null, dx: null };
    for (let i = 0; i < surgeCands.length; i += 1) {
      const s = snaps[surgeCands[i]];
      const prevRelY = valOf(track, s, code, 'rel');
      const prevX = chgValOf(s, code, st.chg);
      if (prevRelY != null && prevX != null && isFinite(prevRelY) && isFinite(prevX)) {
        return { dy: curRelY - prevRelY, dx: curX - prevX };
      }
    }
    return { dy: null, dx: null };
  };

  let celestialMap = null;
  const quadItemByCode = new Map();
  if (celestialOn) {
    const quadItems = pts.map((p) => {
      const sg = surgeOf(p.r.code, p.r.relY, p.r.x);
      const item = {
        id: p.r.code,
        code: p.r.code,
        name: p.r.name,
        cx: p.cx,
        cy: p.cy,
        r: p.rr,
        fill: fillOf(p.r),
        side: topCodes.has(p.r.code) ? 'in' : 'out',
        isExit: false,
        weight: p.r.weight,
        weightRatio: medWeight > 0 ? (p.r.weight / medWeight) : 1,
        dw: p.r.dwLive,
        amvPct: p.r.amvPct,
        pricePct: p.r.x,
        excessY: p.r.relY,
        diverge: null,
        flow: null,
        bull: null,
        isNew: false,
        isReentry: false,
        flipped: false,
        rankDelta: null,
        surgeDy: sg.dy,
        surgeDx: sg.dx,
      };
      quadItemByCode.set(item.id, item);
      return item;
    });
    const quadCtx = {
      mode: 'intraday',
      period: 1,
      isIndexLayer: false,
      poolSize: sel.length,
      medWeight,
      yP95,
    };
    celestialMap = classifyCelestials(quadItems, quadCtx);
    st.celestials = { map: celestialMap, items: quadItemByCode, ctx: quadCtx };
  } else {
    st.celestials = null;
  }

  const celDefs = celestialOn ? renderCelestialDefs(scopeId, celestialMap) : '';

  const o = [];
  o.push('<div class="st-quad-wrap">');
  o.push('<div class="st-quad-stage">');
  o.push('<svg class="st-quad" viewBox="0 0 ' + W + ' ' + H
    + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="四象气泡图 ' + sel.length + ' 个板块">');
  o.push('<defs><clipPath id="' + clipId + '"><rect x="' + ML + '" y="' + MT + '" width="' + plotW
    + '" height="' + plotH + '" rx="6"/></clipPath>' + celDefs + '</defs>');

  // 四象限柔和微底色
  o.push('<g clip-path="url(#' + clipId + ')">');
  o.push('<rect x="' + x0.toFixed(1) + '" y="' + MT + '" width="' + Math.max(0, ML + plotW - x0).toFixed(1)
    + '" height="' + Math.max(0, y0 - MT).toFixed(1) + '" style="fill:var(--up);fill-opacity:0.05"/>');
  o.push('<rect x="' + ML + '" y="' + MT + '" width="' + Math.max(0, x0 - ML).toFixed(1)
    + '" height="' + Math.max(0, y0 - MT).toFixed(1) + '" style="fill:var(--accent);fill-opacity:0.03"/>');
  o.push('<rect x="' + ML + '" y="' + y0.toFixed(1) + '" width="' + Math.max(0, x0 - ML).toFixed(1)
    + '" height="' + Math.max(0, MT + plotH - y0).toFixed(1) + '" style="fill:var(--down);fill-opacity:0.05"/>');
  o.push('<rect x="' + x0.toFixed(1) + '" y="' + y0.toFixed(1) + '" width="' + Math.max(0, ML + plotW - x0).toFixed(1)
    + '" height="' + Math.max(0, MT + plotH - y0).toFixed(1) + '" style="fill:var(--warn);fill-opacity:0.03"/>');
  o.push('</g>');

  // 柔和网格与等宽刻度
  for (let t = 0; t <= 5; t++) {
    const v = yLo + (yHi - yLo) * t / 5;
    const y = Y(v);
    o.push('<line class="st-grid" x1="' + ML + '" y1="' + y.toFixed(1) + '" x2="' + (ML + plotW)
      + '" y2="' + y.toFixed(1) + '"/><text class="st-ytx" x="' + (ML - 7) + '" y="' + (y + 3).toFixed(1)
      + '" text-anchor="end">' + v.toFixed(1) + '</text>');
  }
  for (let t = 0; t <= 6; t++) {
    const v = xLo + (xHi - xLo) * t / 6;
    const x = X(v);
    o.push('<line class="st-grid" x1="' + x.toFixed(1) + '" y1="' + MT + '" x2="' + x.toFixed(1) + '" y2="'
      + (MT + plotH) + '"/><text class="st-xtx" x="' + x.toFixed(1) + '" y="' + (MT + plotH + 15)
      + '" text-anchor="middle">' + v.toFixed(1) + '</text>');
  }
  // 坐标轴单位标
  o.push('<text class="st-axis-u" x="' + (ML - 7) + '" y="' + (MT - 8) + '" text-anchor="end">超额 pp</text>');
  o.push('<text class="st-axis-u" x="' + (ML + plotW) + '" y="' + (MT + plotH + 28) + '" text-anchor="end">涨幅 %</text>');

  // 清晰 0% 十字轴
  o.push('<line class="st-base" x1="' + x0.toFixed(1) + '" y1="' + MT + '" x2="' + x0.toFixed(1) + '" y2="' + (MT + plotH) + '"/>');
  o.push('<line class="st-base" x1="' + ML + '" y1="' + y0.toFixed(1) + '" x2="' + (ML + plotW) + '" y2="' + y0.toFixed(1) + '"/>');

  // 四角圆角毛玻璃胶囊标签
  const bw = 38;
  const bh = 18;
  const badges = [
    ['真强', ML + plotW - bw - 8, MT + 8, 'st-qb-up'],
    ['吸筹', ML + 8, MT + 8, 'st-qb-acc'],
    ['真弱', ML + 8, MT + plotH - bh - 8, 'st-qb-dn'],
    ['虚涨', ML + plotW - bw - 8, MT + plotH - bh - 8, 'st-qb-warn'],
  ];
  badges.forEach(([txt, bx, by, cls]) => {
    o.push('<g class="st-qbadge ' + cls + '"><rect x="' + bx.toFixed(1) + '" y="' + by.toFixed(1)
      + '" width="' + bw + '" height="' + bh + '" rx="9"/><text x="' + (bx + bw / 2).toFixed(1)
      + '" y="' + (by + bh / 2 + 0.5).toFixed(1) + '" text-anchor="middle" dominant-baseline="central">'
      + txt + '</text></g>');
  });

  // 轨迹与双层流星
  o.push('<g clip-path="url(#' + clipId + ')">');
  pts.forEach((p) => {
    const tp0 = p.r.series.map((v) => (v == null ? null : { x: X(v.x), y: Y(v.y) })).filter(Boolean);
    if (tp0.length < 2) return;
    tp0[tp0.length - 1] = { x: p.cx, y: p.cy };
    const tp = emaSmooth(tp0, 0.3);
    const w1 = 0.6 * p.rr;
    const w0 = Math.max(0.7, w1 * 0.25);
    const rib = taperedRibbonPath(tp, w0, w1, 40, { smooth: true });
    const up = p.r.x > 0;
    if (rib) {
      o.push('<path class="st-trail" data-code="' + esc(p.r.code) + '" d="' + rib
        + '" style="fill:' + (up ? 'var(--up)' : 'var(--down)') + ';opacity:0.08;pointer-events:none"/>');
    }
    const d2 = catmullRomD(tp);
    o.push('<path class="st-tg" data-code="' + esc(p.r.code) + '" d="' + d2
      + '" pathLength="100" style="stroke:color-mix(in srgb, ' + (up ? 'var(--up)' : 'var(--down)')
      + ' 45%, var(--card2));opacity:0"/>');
    o.push('<path class="st-tf" data-code="' + esc(p.r.code) + '" d="' + d2
      + '" pathLength="100" style="stroke:' + (up ? 'var(--up)' : 'var(--down)') + ';opacity:0"/>');
  });
  o.push('</g>');

  // 气泡球（星河天体模式走共享 quad_celestial.js；经典主题保留玻璃气泡）
  pts.forEach((p) => {
    const on = pinOn(p.r.code);
    const bb = latest.boards[p.r.code];
    const ab = (bb && bb.amv_pct != null) ? num(bb.amv_pct, 2) + '%（含 v9 日衰减）' : '—';
    const rawTip = p.r.name + ' ｜ 涨幅 ' + f2(p.r.x) + '% ｜ 超额 ' + f2(p.r.y) + 'pp ｜ 权重 '
      + num(p.r.weight, 2) + '% ｜ 绝对 amv_pct ' + ab + ' ｜ ' + p.q;
    const rawAria = p.r.name + ' 涨幅 ' + f2(p.r.x) + '% 超额 ' + f2(p.r.y) + 'pp 权重 '
      + num(p.r.weight, 2) + '% ' + p.q;
    const pinRingHtml = on
      ? ('<circle cx="' + p.cx.toFixed(1) + '" cy="' + p.cy.toFixed(1) + '" r="'
        + (p.rr + 4.6).toFixed(1) + '" fill="none" style="stroke:var(--accent)" stroke-width="1.4" stroke-dasharray="3 2"/>')
      : '';
    if (celestialOn) {
      const item = quadItemByCode.get(p.r.code);
      const info = celestialMap ? (celestialMap.get(p.r.code) || null) : null;
      o.push(renderCelestialBubble(item, info, {
        scopeId,
        plotClipId: clipId,
        wrapperClass: 'st-bub' + (on ? ' on' : ''),
        wrapperAttrs: 'data-code="' + esc(p.r.code) + '"',
        dashAttr: '',
        pinRingHtml,
        ariaLabel: rawAria,
        titleAttr: rawTip,
      }));
      return;
    }
    const col = fillOf(p.r);
    o.push('<g class="st-bub' + (on ? ' on' : '') + '" data-code="' + esc(p.r.code)
      + '" tabindex="0" role="button" aria-label="' + esc(rawAria) + '" title="' + esc(rawTip) + '">');
    o.push('<circle class="st-bub-halo" cx="' + p.cx.toFixed(1) + '" cy="' + p.cy.toFixed(1)
      + '" r="' + (p.rr + 3.2).toFixed(1) + '" style="fill:' + col + '" fill-opacity="0.14"/>');
    if (pinRingHtml) o.push(pinRingHtml);
    o.push('<circle class="st-bub-core" cx="' + p.cx.toFixed(1) + '" cy="' + p.cy.toFixed(1)
      + '" r="' + p.rr.toFixed(1) + '" style="fill:' + col + ';stroke:' + col + '" fill-opacity="0.72" stroke-width="1.4"/>');
    if (p.rr >= 7) {
      o.push('<circle class="st-bub-hi" cx="' + (p.cx - p.rr * 0.32).toFixed(1) + '" cy="'
        + (p.cy - p.rr * 0.32).toFixed(1) + '" r="' + Math.max(1.5, p.rr * 0.22).toFixed(1) + '"/>');
    }
    o.push('</g>');
  });

  o.push(pinnedLabelsSvg(pts, pinOn, fillOf, ML, MT, plotW, plotH));
  o.push('</svg>');
  o.push('</div>');

  // 右侧 HTML 交互榜单侧栏
  const maxAbsY = Math.max(0.01, ...sel.map((r) => Math.abs(r.y)));
  const rowHtml = (r) => {
    const col = fillOf(r);
    const barW = Math.max(8, Math.min(100, Math.abs(r.y) / maxAbsY * 100)).toFixed(0);
    const valCls = clsUp(r.y);
    return '<div class="st-ql' + (pinOn(r.code) ? ' pin' : '') + '" data-code="' + esc(r.code)
      + '" data-act="st-goto" data-goto="' + esc(r.code) + '" role="button" tabindex="0">'
      + '<i class="st-ql-dot" style="background:' + col + '"></i>'
      + '<span class="st-ql-name">' + esc(r.name) + '</span>'
      + '<span class="st-ql-bar"><i style="width:' + barW + '%;background:' + col + '"></i></span>'
      + '<span class="st-ql-val ' + valCls + '">' + f2(r.y) + '</span></div>';
  };
  o.push('<aside class="st-qlist" aria-label="四象板块强弱榜">');
  o.push('<div class="st-qlist-hd">前 ' + topList.length + ' · 强势</div>');
  o.push('<div class="st-qlist-grp">' + topList.map(rowHtml).join('') + '</div>');
  if (botList.length) {
    o.push('<div class="st-qlist-hd st-qlist-hd-dn">后 ' + botList.length + ' · 弱势</div>');
    o.push('<div class="st-qlist-grp">' + botList.map(rowHtml).join('') + '</div>');
  }
  o.push('</aside>');
  o.push('</div>');

  const celLegend = renderCelestialLegendHtml(doc);
  if (celLegend) {
    o.push('<div class="st-quad-cel-leg">' + celLegend + '</div>');
  }

  const cap = (snaps.length < 2) ? ' ｜ 单点日无尾迹' : '';
  const fullTip = 'x=板块真实涨幅（流通市值' + (st.chg === 'w' ? '加权' : '等权')
    + '，剔首日新股，%）· y=超额（amv_pct−沪深全A，pp）｜ 四象限：右上真强（涨+活跃强）· 左上吸筹（跌+活跃强）·'
    + ' 左下真弱（跌+活跃弱）· 右下虚涨（涨+活跃弱）｜ 气泡=权重 · 色=涨幅方向 · 尾迹=当天 (x,y) 轨迹 ｜ 显示前 '
    + QUAD_N + ' + 后 ' + QUAD_N + '（' + sel.length + '/' + all.length
    + '）｜ 悬停高亮看信息 · 点气泡钉住（钉住后就地显示板块名）· 点右侧榜单跳到下方研究卡';
  o.push('<div class="src st-quad-leg" title="' + esc(fullTip) + '">x=涨幅(%) · y=超额(pp) · 气泡=权重 · 显示 '
    + sel.length + '/' + all.length + ' ｜ 悬停高亮轨迹 · 点气泡钉住 · 点榜单跳研究卡' + cap + '</div>');
  return o.join('');
}
