/**
 * intraday 卡 · 板块轮动四象气泡图（纯 HTML/SVG 构建，零裸色、import 期零 DOM 副作用）
 *
 * 两栏毛玻璃布局：左侧清爽大画布 SVG（660×456，四象微底色 + 玻璃质感气泡 + 避让标签 + 流星轨迹），
 * 右侧 HTML 交互榜单侧栏（前 10 强势 / 后 10 弱势，悬停联动气泡与轨迹，点击跳下方研究卡）。
 */

import { esc, num, clsUp } from './format.js';
import { snapsOf, latestOf, chgValOf, valOf } from './caliber.js';

const QUAD_N = 10;

// EMA 平滑（alpha=0.3）：削 60s 采样毛刺，保留趋势走向
function ema(pts2, a) {
  const r = [pts2[0]];
  for (let i = 1; i < pts2.length; i++) {
    r.push({
      x: a * pts2[i].x + (1 - a) * r[i - 1].x,
      y: a * pts2[i].y + (1 - a) * r[i - 1].y,
    });
  }
  return r;
}

// Catmull-Rom 样条：折线 → 平滑曲线
function smoothD(pts2) {
  if (pts2.length < 2) return '';
  if (pts2.length === 2) {
    return 'M' + pts2[0].x.toFixed(1) + ' ' + pts2[0].y.toFixed(1)
      + ' L' + pts2[1].x.toFixed(1) + ' ' + pts2[1].y.toFixed(1);
  }
  let d = 'M' + pts2[0].x.toFixed(1) + ' ' + pts2[0].y.toFixed(1);
  for (let i = 0; i < pts2.length - 1; i++) {
    const p0 = pts2[Math.max(0, i - 1)];
    const p1 = pts2[i];
    const p2 = pts2[i + 1];
    const p3 = pts2[Math.min(pts2.length - 1, i + 2)];
    const c1x = p1.x + (p2.x - p0.x) / 6;
    const c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6;
    const c2y = p2.y - (p3.y - p1.y) / 6;
    d += ' C' + c1x.toFixed(1) + ' ' + c1y.toFixed(1) + ',' + c2x.toFixed(1) + ' ' + c2y.toFixed(1)
      + ',' + p2.x.toFixed(1) + ' ' + p2.y.toFixed(1);
  }
  return d;
}

function ribbon(tp, w0, w1, nn) {
  if (!tp || tp.length < 2) return '';
  const segs = [];
  let L = 0;
  for (let i = 1; i < tp.length; i++) {
    const len = Math.hypot(tp[i].x - tp[i - 1].x, tp[i].y - tp[i - 1].y);
    segs.push({ a: tp[i - 1], b: tp[i], len, s0: L });
    L += len;
  }
  if (!(L > 0)) return '';
  const at = (s) => {
    let g = segs[segs.length - 1];
    for (let i = 0; i < segs.length; i++) {
      if (s <= segs[i].s0 + segs[i].len) { g = segs[i]; break; }
    }
    const fr = g.len > 0 ? Math.min(1, Math.max(0, (s - g.s0) / g.len)) : 0;
    return { x: g.a.x + (g.b.x - g.a.x) * fr, y: g.a.y + (g.b.y - g.a.y) * fr };
  };
  const N = Math.max(8, nn || 40);
  const P = [];
  for (let q = 0; q <= N; q++) {
    const pt = at(L * q / N);
    pt.t = q / N;
    P.push(pt);
  }
  const lf = [];
  const rt = [];
  for (let q = 0; q <= N; q++) {
    const a = P[Math.max(0, q - 1)];
    const b = P[Math.min(N, q + 1)];
    let dx = b.x - a.x;
    let dy = b.y - a.y;
    const d = Math.hypot(dx, dy) || 1;
    dx /= d;
    dy /= d;
    const h = (w0 + (w1 - w0) * P[q].t) / 2;
    lf.push({ x: P[q].x - dy * h, y: P[q].y + dx * h });
    rt.push({ x: P[q].x + dy * h, y: P[q].y - dx * h });
  }
  return smoothD(lf) + ' ' + smoothD(rt.reverse()).replace(/^M/, 'L') + ' Z';
}

function pinnedLabelsSvg(pts, pinOn, fillOf, ML, MT, plotW, plotH) {
  const nameW = (s) => {
    let w = 0;
    for (const ch of String(s)) w += (ch.charCodeAt(0) > 0x2E80 ? 10 : 5.8);
    return w;
  };
  const hit = (a, b) => !(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y);
  const inPlot = (r) => r.x >= ML - 1 && r.y >= MT - 1 && r.x + r.w <= ML + plotW + 1 && r.y + r.h <= MT + plotH + 1;
  const LBH = 10;
  const boxes = [];
  const placed = [];
  pts.forEach((p) => {
    boxes.push({ x: p.cx - p.rr - 1.5, y: p.cy - p.rr - 1.5, w: 2 * (p.rr + 1.5), h: 2 * (p.rr + 1.5) });
  });
  const dirs = [[1, 0], [-1, 0], [0, -1], [0, 1], [1, -1], [-1, -1], [1, 1], [-1, 1]];
  pts.filter((p) => pinOn(p.r.code)).slice().sort((a, b) => b.r.weight - a.r.weight).forEach((p) => {
    const lw = nameW(p.r.name);
    const lh = LBH;
    let chosen = null;
    for (let ring = 1; ring <= 4 && !chosen; ring++) {
      for (let d = 0; d < dirs.length && !chosen; d++) {
        const dx = dirs[d][0];
        const dy = dirs[d][1];
        let gx;
        let gy;
        if (dx !== 0 && dy !== 0) {
          gx = p.cx + (p.rr * 0.72 + 4) * ring * dx;
          gy = p.cy + (p.rr * 0.72 + 4) * ring * dy;
        } else {
          gx = p.cx + (p.rr + 6) * ring * dx;
          gy = p.cy + (p.rr + 6) * ring * dy;
        }
        let r;
        if (dx > 0 && dy === 0) r = { x: gx, y: gy - lh / 2 };
        else if (dx < 0 && dy === 0) r = { x: gx - lw, y: gy - lh / 2 };
        else if (dy < 0 && dx === 0) r = { x: gx - lw / 2, y: gy - lh };
        else if (dy > 0 && dx === 0) r = { x: gx - lw / 2, y: gy };
        else if (dx > 0 && dy < 0) r = { x: gx, y: gy - lh };
        else if (dx < 0 && dy < 0) r = { x: gx - lw, y: gy - lh };
        else if (dx > 0 && dy > 0) r = { x: gx, y: gy };
        else r = { x: gx - lw, y: gy };
        r.w = lw;
        r.h = lh;
        if (!inPlot(r)) continue;
        let clash = false;
        for (let b = 0; b < boxes.length; b++) { if (hit(r, boxes[b])) { clash = true; break; } }
        if (!clash) chosen = r;
      }
    }
    if (!chosen) {
      const cands = [
        [ML + plotW - lw - 2, p.cy - lh / 2], [ML + plotW - lw - 2, p.cy + p.rr + 8],
        [ML + plotW - lw - 2, p.cy - p.rr - 8 - lh], [ML + 2, p.cy - lh / 2],
        [ML + 2, p.cy + p.rr + 8], [ML + 2, p.cy - p.rr - 8 - lh],
        [p.cx - lw / 2, MT + 2], [p.cx - lw / 2, MT + plotH - lh - 2],
      ];
      for (let q = 0; q < cands.length && !chosen; q++) {
        const rr = { x: cands[q][0], y: cands[q][1], w: lw, h: lh };
        if (!inPlot(rr)) continue;
        let c2 = false;
        for (let b2 = 0; b2 < boxes.length; b2++) { if (hit(rr, boxes[b2])) { c2 = true; break; } }
        if (!c2) chosen = rr;
      }
      if (!chosen) {
        chosen = {
          x: ML + plotW - lw - 2,
          y: Math.min(MT + plotH - lh - 2, Math.max(MT + 2, p.cy - lh / 2)),
          w: lw,
          h: lh,
        };
      }
    }
    boxes.push({ x: chosen.x, y: chosen.y, w: chosen.w, h: chosen.h });
    placed.push({ p, r: chosen });
  });
  const out = [];
  placed.forEach((pl) => {
    const p = pl.p;
    const r = pl.r;
    const nx = Math.max(r.x, Math.min(p.cx, r.x + r.w));
    const ny = Math.max(r.y, Math.min(p.cy, r.y + r.h));
    const dx = nx - p.cx;
    const dy = ny - p.cy;
    const dist = Math.sqrt(dx * dx + dy * dy);
    if (dist > p.rr + 8) {
      const ang = Math.atan2(dy, dx) || 0;
      out.push('<line class="st-lead" x1="' + (p.cx + Math.cos(ang) * (p.rr + 2)).toFixed(1)
        + '" y1="' + (p.cy + Math.sin(ang) * (p.rr + 2)).toFixed(1) + '" x2="' + nx.toFixed(1)
        + '" y2="' + ny.toFixed(1) + '"/>');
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
  if (!latest) return '<p class="muted">四象：暂无数据</p>';
  const wmap = (track && track.weights) || {};
  const snaps = snapsOf(track);
  const all = Object.keys(latest.boards || {}).map((c) => {
    const b = latest.boards[c] || {};
    const series = snaps.map((s) => {
      const xx = chgValOf(s, c, st.chg);
      const yy = valOf(track, s, c, st.cal);
      return (xx == null || yy == null) ? null : { x: xx, y: yy };
    }).filter(Boolean);
    return {
      code: c, name: b.name || c, weight: wmap[c],
      x: chgValOf(latest, c, st.chg), y: valOf(track, latest, c, st.cal), series,
    };
  }).filter((r) => r.weight != null && r.weight > 0 && r.x != null && r.y != null);
  if (!all.length) return '<p class="muted">四象：数据不足（涨幅口径缺失 / 无快照）</p>';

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

  const pts = sel.map((r) => ({ r, cx: X(r.x), cy: Y(r.y), rr: R(r), q: quadOf(r) }));
  const x0 = Math.max(ML, Math.min(ML + plotW, X(0)));
  const y0 = Math.max(MT, Math.min(MT + plotH, Y(0)));
  const clipId = 'stqClip-' + st.uid;

  const o = [];
  o.push('<div class="st-quad-wrap">');
  o.push('<div class="st-quad-stage">');
  o.push('<svg class="st-quad" viewBox="0 0 ' + W + ' ' + H
    + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="四象气泡图 ' + sel.length + ' 个板块">');
  o.push('<defs><clipPath id="' + clipId + '"><rect x="' + ML + '" y="' + MT + '" width="' + plotW
    + '" height="' + plotH + '" rx="6"/></clipPath></defs>');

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
    const tp = ema(tp0, 0.3);
    const w1 = 0.6 * p.rr;
    const w0 = Math.max(0.7, w1 * 0.25);
    const rib = ribbon(tp, w0, w1, 40);
    const up = p.r.x > 0;
    if (rib) {
      o.push('<path class="st-trail" data-code="' + esc(p.r.code) + '" d="' + rib
        + '" style="fill:' + (up ? 'var(--up)' : 'var(--down)') + ';opacity:0.08;pointer-events:none"/>');
    }
    const d2 = smoothD(tp);
    o.push('<path class="st-tg" data-code="' + esc(p.r.code) + '" d="' + d2
      + '" pathLength="100" style="stroke:color-mix(in srgb, ' + (up ? 'var(--up)' : 'var(--down)')
      + ' 45%, var(--card2));opacity:0"/>');
    o.push('<path class="st-tf" data-code="' + esc(p.r.code) + '" d="' + d2
      + '" pathLength="100" style="stroke:' + (up ? 'var(--up)' : 'var(--down)') + ';opacity:0"/>');
  });
  o.push('</g>');

  // 玻璃质感气泡球
  pts.forEach((p) => {
    const on = pinOn(p.r.code);
    const bb = latest.boards[p.r.code];
    const ab = (bb && bb.amv_pct != null) ? num(bb.amv_pct, 2) + '%（含 v9 日衰减）' : '—';
    const tt = esc(p.r.name) + ' ｜ 涨幅 ' + f2(p.r.x) + '% ｜ 超额 ' + f2(p.r.y) + 'pp ｜ 权重 '
      + num(p.r.weight, 2) + '% ｜ 绝对 amv_pct ' + ab + ' ｜ ' + p.q;
    const col = fillOf(p.r);
    o.push('<g class="st-bub' + (on ? ' on' : '') + '" data-code="' + esc(p.r.code)
      + '" tabindex="0" role="button" title="' + tt + '">');
    o.push('<circle class="st-bub-halo" cx="' + p.cx.toFixed(1) + '" cy="' + p.cy.toFixed(1)
      + '" r="' + (p.rr + 3.2).toFixed(1) + '" style="fill:' + col + '" fill-opacity="0.14"/>');
    if (on) {
      o.push('<circle cx="' + p.cx.toFixed(1) + '" cy="' + p.cy.toFixed(1) + '" r="'
        + (p.rr + 4.6).toFixed(1) + '" fill="none" style="stroke:var(--accent)" stroke-width="1.4" stroke-dasharray="3 2"/>');
    }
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
