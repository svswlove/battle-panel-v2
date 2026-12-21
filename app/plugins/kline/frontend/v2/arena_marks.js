/**
 * K线 v2 多宠同图买卖点像素旗帜、1R 止损虚线与白盒论据气泡挂件（K线 LC 图元 + 分时 2D Canvas 共用，纯 ESM，零裸色值，Node 可导入）。
 */
import { d8Of, esc, fmt, lsGet, lsSet, num, readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { isTiIndex } from './store.js?v=0.9.72';

const STYLE_ID = 'klv2-arena-marks-css', LS_KEY = 'v2.kline.arenaMarks';
const PAL_KEY_OF = Object.freeze({ amber: 'warn', cyan: 'cyan', violet: 'purple', coral: 'up', mint: 'down', sakura: 'signalMain', cobalt: 'accent', tangerine: 'mfOrange' });
const DEFAULT_AVATAR_ROWS = Object.freeze([
  '..KK........KK..', '.KLPK......KPLK.', '.KPPKKKKKKKKPPK.', '.KPPPPPPPPPPPPK.',
  'KPLLPPPPPPPPLLPK', 'KPWWKPPPPPPKWWPK', 'KPWKKPPPPPPKKWPK', 'KPPPPPPAAAPPPPPK',
  'KKPPPPPPPPPPPPKK', '.KDPPPKPPKPPPDK.', '..KKDDDDDDDDKK..', '...KPPPPPPPPK...',
  '..KPLLPPPPLLPK..', '..KPDPKKKKPDPK..', '..KKK......KKK..', '................',
]);
const clampNum = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const fmtDate8 = (d8) => { const s = d8Of(d8); return s.length === 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : String(d8 || ''); };

const ARENA_CSS = `
.klv2-arena-btn{position:relative;display:inline-flex;align-items:center;justify-content:center;gap:4px;height:26px;padding:0 8px;border-radius:var(--r-base-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:12px;font-weight:600;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard);}
.klv2-arena-btn:hover{border-color:var(--accent);color:var(--fg-strong);}
.klv2-arena-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px;}
.klv2-arena-btn:active{transform:translateY(1px);}
.klv2-arena-btn.is-on{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg);}
.klv2-arena-btn.is-lit.is-on{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink);}
.klv2-arena-cnt{font-family:var(--font-num);font-size:11px;font-weight:700;}
.klv2-arena-tip{position:absolute;z-index:86;max-width:310px;padding:8px 10px;border-radius:var(--r-base-sm);border:1px solid var(--accent);background:var(--card);box-shadow:var(--shadow-pop);backdrop-filter:var(--pop-blur);color:var(--fg);font-size:11px;pointer-events:none;display:flex;flex-direction:column;gap:5px;}
.klv2-arena-tip[hidden],[data-aa-disabled="1"] .klv2-arena-btn,[data-aa-disabled="1"] .klv2-arena-tip{display:none;}
.klv2-at-item{display:flex;flex-direction:column;gap:3px;padding-top:4px;border-top:1px dashed var(--line-soft);}
.klv2-at-item:first-child{padding-top:0;border-top:0;}
.klv2-at-hd{display:flex;align-items:center;gap:5px;flex-wrap:wrap;font-weight:700;color:var(--fg-strong);}
.klv2-at-side{padding:0 5px;border-radius:var(--r-base-sm);font-size:10px;font-weight:700;}
.klv2-at-side.is-buy{background:var(--up-bg);color:var(--up-ink);}
.klv2-at-side.is-sell{background:var(--down-bg);color:var(--down-ink);}
.klv2-at-side.is-stop{background:var(--warn-bg);color:var(--warn-ink);}
.klv2-at-meta{font-family:var(--font-mono);font-size:10px;color:var(--dim);}
.klv2-at-th{line-height:1.42;color:var(--fg);word-break:break-word;}
.klv2-at-av{display:inline-block;vertical-align:middle;flex:0 0 auto;}
.klv2-at-av.is-tc-amber{--kl-pet-c:var(--warn);} .klv2-at-av.is-tc-cyan{--kl-pet-c:var(--cyan-300);} .klv2-at-av.is-tc-violet{--kl-pet-c:var(--purple-300);} .klv2-at-av.is-tc-coral{--kl-pet-c:var(--up);}
.klv2-at-av.is-tc-mint{--kl-pet-c:var(--down);} .klv2-at-av.is-tc-sakura{--kl-pet-c:var(--signal-main);} .klv2-at-av.is-tc-cobalt{--kl-pet-c:var(--accent);} .klv2-at-av.is-tc-tangerine{--kl-pet-c:var(--mf-orange);}
.klv2-at-av .px-P{fill:var(--kl-pet-c,var(--accent));} .klv2-at-av .px-L{fill:var(--fg-strong);} .klv2-at-av .px-D{fill:var(--kl-pet-c,var(--accent));}
.klv2-at-av .px-K{fill:var(--bg);} .klv2-at-av .px-W{fill:var(--fg-strong);} .klv2-at-av .px-A{fill:var(--mf-orange);}
`;

export function resolvePetCanvasColor(pal, themeColor) {
  const key = PAL_KEY_OF[String(themeColor || '').trim().toLowerCase()] || 'accent';
  return (pal && pal[key]) || pal?.accent || 'currentColor';
}

function normRows(rows) {
  if (!Array.isArray(rows) || rows.length !== 16) return DEFAULT_AVATAR_ROWS;
  for (let i = 0; i < 16; i += 1) if (typeof rows[i] !== 'string' || rows[i].length !== 16) return DEFAULT_AVATAR_ROWS;
  return rows;
}

function miniAvatarSvg(rows, themeColor) {
  const grid = normRows(rows), tc = PAL_KEY_OF[themeColor] ? themeColor : 'cobalt', rects = [];
  for (let y = 0; y < 16; y += 1) {
    let x = 0;
    while (x < 16) {
      const ch = grid[y][x]; let end = x + 1;
      while (end < 16 && grid[y][end] === ch) end += 1;
      if (ch !== '.' && 'PLDKWA'.includes(ch)) rects.push(`<rect x="${x}" y="${y}" width="${end - x}" height="1" class="px-${ch}"/>`);
      x = end;
    }
  }
  return `<svg class="klv2-at-av is-tc-${tc}" viewBox="0 0 16 16" width="16" height="16" shape-rendering="crispEdges" aria-hidden="true">${rects.join('')}</svg>`;
}

function paintPixelAvatar(ctx, rows, x, y, pxSize, primaryColor, pal) {
  const grid = normRows(rows), cell = pxSize / 16;
  const cMap = { P: primaryColor, L: pal?.fgStrong || primaryColor, D: primaryColor, K: pal?.bg || 'currentColor', W: pal?.fgStrong || 'currentColor', A: pal?.mfOrange || primaryColor };
  for (let r = 0; r < 16; r += 1) {
    let c = 0;
    while (c < 16) {
      const ch = grid[r][c]; let end = c + 1;
      while (end < 16 && grid[r][end] === ch) end += 1;
      if (ch !== '.' && cMap[ch]) {
        ctx.fillStyle = cMap[ch];
        ctx.fillRect(Math.round(x + c * cell), Math.round(y + r * cell), Math.max(1, Math.round((end - c) * cell)), Math.max(1, Math.round(cell)));
      }
      c = end;
    }
  }
}

function drawStopLinePill(ctx, sl, yCss, bounds, pillYs, pal, hr, vr) {
  const px = num(sl?.stop_loss_1r); if (!(px > 0)) return null;
  const { xLeft, lineXLeft, xRight, yMin, yMax } = bounds, lx = Number.isFinite(lineXLeft) ? lineXLeft : xLeft;
  if (yCss == null || !Number.isFinite(yCss) || yCss < yMin || yCss > yMax) return null;
  const color = resolvePetCanvasColor(pal, sl.theme_color), py = hr === 1 && vr === 1 ? (Math.round(yCss) + 0.5) : Math.round(yCss * vr);
  withCanvasAlpha(ctx, 0.72, () => {
    ctx.strokeStyle = color; ctx.lineWidth = Math.max(1, 1.25 * hr);
    ctx.setLineDash([Math.round(5 * hr), Math.round(4 * hr)]);
    ctx.beginPath(); ctx.moveTo(Math.round(lx * hr), py); ctx.lineTo(Math.round(xRight * hr), py); ctx.stroke();
    ctx.setLineDash([]);
  });
  const bh = 16, yLo = yMin + bh * 0.5, yHi = Math.max(yLo, yMax - bh * 0.5);
  let tagY = clampNum(yCss, yLo, yHi);
  while (pillYs.some((prev) => Math.abs(prev - tagY) < 17) && tagY + 18 <= yHi) tagY += 18;
  pillYs.push(tagY);
  const label = `${String(sl.name || sl.agent_id).slice(0, 4)} 1R ${px.toFixed(2)}`;
  ctx.font = `${Math.round(10 * hr)}px sans-serif`;
  const tw = (ctx.measureText ? ctx.measureText(label).width : label.length * 6 * hr) / hr;
  const bw = Math.round(tw + 24), bx = Math.max(xLeft + 6, xRight - bw - 6), by = tagY - bh * 0.5;
  ctx.fillStyle = pal.card2 || pal.card; ctx.strokeStyle = color; ctx.lineWidth = Math.max(1, 1.2 * hr);
  ctx.beginPath(); ctx.rect(Math.round(bx * hr), Math.round(by * vr), Math.round(bw * hr), Math.round(bh * vr)); ctx.fill(); ctx.stroke();
  paintPixelAvatar(ctx, sl.avatar_rows, (bx + 3) * hr, (by + 2) * vr, 12 * hr, color, pal);
  ctx.fillStyle = color; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  ctx.fillText(label, Math.round((bx + 18) * hr), Math.round((by + bh * 0.5) * vr));
  return { x0: bx, y0: by, x1: bx + bw, y1: by + bh, lineX0: lx, kind: 'stop', item: sl };
}

function drawPetFlagBox(ctx, mark, isBuy, geom, pal, hr, vr) {
  const { bx, by, bw, bh, tipX, dir } = geom, color = resolvePetCanvasColor(pal, mark.theme_color);
  ctx.fillStyle = color; ctx.beginPath();
  if (dir > 0) {
    ctx.moveTo(Math.round(tipX * hr), Math.round((by - 5) * vr));
    ctx.lineTo(Math.round((tipX - 4) * hr), Math.round(by * vr));
    ctx.lineTo(Math.round((tipX + 4) * hr), Math.round(by * vr));
  } else {
    ctx.moveTo(Math.round(tipX * hr), Math.round((by + bh + 5) * vr));
    ctx.lineTo(Math.round((tipX - 4) * hr), Math.round((by + bh) * vr));
    ctx.lineTo(Math.round((tipX + 4) * hr), Math.round((by + bh) * vr));
  }
  ctx.closePath(); ctx.fill();
  ctx.fillStyle = isBuy ? color : (pal.card || pal.bg); ctx.strokeStyle = color; ctx.lineWidth = Math.max(1.2, 1.55 * hr);
  ctx.beginPath(); ctx.rect(Math.round(bx * hr), Math.round(by * vr), Math.round(bw * hr), Math.round(bh * vr)); ctx.fill(); ctx.stroke();
  paintPixelAvatar(ctx, mark.avatar_rows, (bx + 2) * hr, (by + 2) * vr, 12 * hr, isBuy ? (pal.bg || color) : color, pal);
  ctx.fillStyle = isBuy ? (pal.bg || pal.fgStrong) : color;
  ctx.font = `bold ${Math.round(10 * hr)}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(isBuy ? 'B' : 'S', Math.round((bx + 22) * hr), Math.round((by + bh * 0.5 + 0.5) * vr));
}

export function matchArenaMarksToBars(marks, bars) {
  if (!Array.isArray(marks) || !marks.length || !Array.isArray(bars) || !bars.length) return [];
  const byDay = Object.create(null), minuteByDay = Object.create(null), dayList = [];
  bars.forEach((b, idx) => {
    const digits = String(b?.t8 ?? '').replace(/\D/g, ''), d8 = digits.slice(0, 8);
    if (d8.length !== 8) return;
    byDay[d8] = { bar: b, idx, d8 }; dayList.push({ bar: b, idx, d8 });
    if (digits.length >= 12) (minuteByDay[d8] ||= []).push({ bar: b, idx, hm: digits.slice(8, 12) });
  });
  if (!dayList.length) return [];
  const buyStack = Object.create(null), sellStack = Object.create(null), out = [];
  marks.forEach((m) => {
    const md8 = d8Of(m?.trade_date); if (md8.length !== 8) return;
    let hit = null;
    if (minuteByDay[md8]?.length) {
      const targetHm = String(m?.time_hm || '15:00').replace(/\D/g, '').slice(0, 4).padEnd(4, '0'), arr = minuteByDay[md8];
      hit = arr.find((x) => x.hm >= targetHm) || arr[arr.length - 1];
    } else hit = byDay[md8] || dayList.find((x) => x.d8 >= md8);
    if (!hit) return;
    const isBuy = String(m.side || '').toUpperCase() === 'BUY', stackMap = isBuy ? buyStack : sellStack;
    const slot = stackMap[hit.idx] || 0; stackMap[hit.idx] = slot + 1;
    out.push({ mark: m, isBuy, slot, barIdx: hit.idx, time: hit.bar.time, anchorPrice: isBuy ? Number(hit.bar.low) : Number(hit.bar.high) });
  });
  return out;
}

const parseHmMin = (raw) => {
  const s = String(raw || '').trim(), m = /(\d{1,2}):(\d{2})/.exec(s);
  if (m) { const h = +m[1], mi = +m[2]; return (h >= 0 && h <= 23 && mi >= 0 && mi <= 59) ? (h * 60 + mi) : null; }
  const d = s.replace(/\D/g, '');
  if (d.length >= 4) { const t = d.length >= 12 ? d.slice(8, 12) : d.slice(0, 4), h = +t.slice(0, 2), mi = +t.slice(2, 4); return (h >= 0 && h <= 23 && mi >= 0 && mi <= 59) ? (h * 60 + mi) : null; }
  return null;
};

function findIntradaySlot(series, d8, hm) {
  const total = series.totalSlots || series.times.length, sDate = d8Of(series.date);
  let s0 = 0, s1 = total - 1;
  if (series.isMulti) {
    s0 = -1; s1 = -1;
    for (let k = 0; k < total; k += 1) if (d8Of(series.dates?.[k]) === d8) { if (s0 < 0) s0 = k; s1 = k; }
    if (s0 < 0) return -1;
  } else if (!sDate || d8 !== sDate) return -1;
  const tm = parseHmMin(hm || '15:00') ?? 900, t0 = parseHmMin(series.times[s0]), t1 = parseHmMin(series.times[s1]);
  if (t0 != null && tm <= t0) return s0;
  if (t1 != null && tm >= t1) return s1;
  let idx = s0;
  for (let k = s0; k <= s1; k += 1) { const tk = parseHmMin(series.times[k]); if (tk != null && tk <= tm) idx = k; }
  return idx;
}

export function matchArenaMarksToIntraday(marks, layout, series) {
  if (!Array.isArray(marks) || !marks.length || !layout || layout.compact || !series?.ok || !Array.isArray(series.times) || !series.times.length) return [];
  const pr = layout.priceRect, mr = layout.mainRect;
  if (!pr || !mr || !(pr.h > 16) || !(mr.w > 16)) return [];
  const sDate = d8Of(series.date), total = series.totalSlots || series.times.length;
  const viewStart = Number.isFinite(layout.viewStart) ? layout.viewStart : 0, viewEnd = Number.isFinite(layout.viewEnd) ? layout.viewEnd : (total - 1);
  const placedFlags = [], out = [];

  marks.forEach((m) => {
    if (!m || typeof m !== 'object') return;
    const md8 = d8Of(m.trade_date); if (md8.length !== 8) return;
    if (!series.isMulti && (!sDate || md8 !== sDate)) return;
    const tm = parseHmMin(m.time_hm || '15:00') ?? 900;
    let slotIdx = -1, xCss = null, fallbackPx = null, xLo = mr.x;
    if (!series.isMulti && tm < 570 && layout.showAuction && Array.isArray(series.auction) && series.auction.length && typeof layout.auctionIndexToX === 'function') {
      const auc = series.auction; let ai = auc.findIndex((a) => (parseHmMin(a?.t) ?? 565) >= tm);
      if (ai < 0) ai = auc.length - 1;
      xCss = layout.auctionIndexToX(ai, auc.length); fallbackPx = num(auc[ai]?.price);
      xLo = layout.auctionRect ? layout.auctionRect.x : mr.x;
    } else {
      slotIdx = findIntradaySlot(series, md8, m.time_hm);
      if (slotIdx < 0 || slotIdx < viewStart || slotIdx > viewEnd) return;
      xCss = layout.slotToX(slotIdx); fallbackPx = num(series.close?.[slotIdx]);
    }
    if (xCss == null || !Number.isFinite(xCss)) return;
    const px = num(m.price) > 0 ? Number(m.price) : (fallbackPx > 0 ? Number(fallbackPx) : null); if (!(px > 0)) return;
    const rawY = layout.priceToY(px); if (rawY == null || !Number.isFinite(rawY)) return;

    const dotY = clampNum(rawY, pr.y + 2, pr.y + pr.h - 2), isBuy = String(m.side || '').toUpperCase() === 'BUY';
    const bw = 30, bh = 16, bx = clampNum(xCss - bw * 0.5, xLo + 1, Math.max(xLo + 1, mr.x + mr.w - bw - 1));
    const yMinC = pr.y + bh * 0.5 + 2, yMaxC = Math.max(yMinC, pr.y + pr.h - bh * 0.5 - 2);
    let dir = isBuy ? 1 : -1;
    if ((dir > 0 && dotY + 19 > yMaxC) || (dir < 0 && dotY - 19 < yMinC)) dir = -dir;
    let slot = 0, by = clampNum(dotY + dir * 19, yMinC, yMaxC) - bh * 0.5;
    for (let step = 0; step < 8; step += 1) {
      const candDir = step < 4 ? dir : -dir, candSlot = step < 4 ? step : (step - 4);
      const candBy = clampNum(dotY + candDir * (19 + candSlot * 21), yMinC, yMaxC) - bh * 0.5;
      const clash = placedFlags.some((p) => Math.abs(bx - p.bx) < bw + 3 && Math.abs(candBy - p.by) < bh + 3);
      slot = candSlot; dir = candDir; by = candBy;
      if (!clash) break;
    }
    placedFlags.push({ bx, by });
    out.push({ mark: m, isBuy, slot, dir, slotIdx, price: px, xCss, dotY, bx, by, bw, bh });
  });
  return out;
}

function deriveOpenLots(marks) {
  const sorted = (Array.isArray(marks) ? marks : []).slice().sort((a, b) => (d8Of(a?.trade_date) + String(a?.time_hm || '')).localeCompare(d8Of(b?.trade_date) + String(b?.time_hm || '')));
  const qtyBy = Object.create(null), lotBy = Object.create(null);
  sorted.forEach((m) => {
    const aid = String(m?.agent_id || ''), d8 = d8Of(m?.trade_date); if (!aid || d8.length !== 8) return;
    const isBuy = String(m?.side || '').toUpperCase() === 'BUY', q = Math.max(1, Number(m?.qty) || 1), prev = qtyBy[aid] || 0;
    if (isBuy) { if (prev <= 0) lotBy[aid] = { d8, hm: String(m?.time_hm || '09:30') }; qtyBy[aid] = prev + q; }
    else { qtyBy[aid] = Math.max(0, prev - q); if (qtyBy[aid] <= 0) lotBy[aid] = null; }
  });
  return lotBy;
}

export function paintIntradayArenaMarks(ctx, layout, series, arena, pal) {
  if (!ctx || !layout || layout.compact || !series?.ok || !arena?.enabled) return [];
  const pr = layout.priceRect, mr = layout.mainRect; if (!pr || !mr) return [];
  const p = pal || readPalette(), boxes = [], marks = Array.isArray(arena.marks) ? arena.marks : [], stopLines = Array.isArray(arena.stopLines) ? arena.stopLines : [];
  const pts = matchArenaMarksToIntraday(marks, layout, series);
  if (!pts.length && !stopLines.length) return [];

  const dayList = Array.isArray(series.dayDates) && series.dayDates.length ? series.dayDates.map(d8Of).filter((d) => d.length === 8) : [];
  const startD8 = dayList[0] || d8Of(series.date), endD8 = dayList[dayList.length - 1] || d8Of(series.date);
  const openLotBy = deriveOpenLots(marks), pillYs = [];
  ctx.save();
  stopLines.forEach((sl) => {
    const aid = String(sl?.agent_id || ''), lot = aid ? openLotBy[aid] : null;
    if (!lot && arena.isHistorical) return;
    if (lot?.d8 && endD8.length === 8 && endD8 < lot.d8) return;
    let lineXLeft = mr.x;
    if (lot?.d8 && startD8.length === 8 && lot.d8 >= startD8) {
      const eSlot = findIntradaySlot(series, lot.d8, lot.hm);
      if (eSlot >= 0) {
        if (Number.isFinite(layout.viewStart) && eSlot > layout.viewEnd) return;
        lineXLeft = clampNum(layout.slotToX(eSlot), mr.x, Math.max(mr.x, mr.x + mr.w - 8));
      }
    }
    const box = drawStopLinePill(ctx, sl, layout.priceToY(num(sl?.stop_loss_1r)), { xLeft: mr.x, lineXLeft, xRight: mr.x + mr.w, yMin: pr.y + 3, yMax: pr.y + pr.h - 3 }, pillYs, p, 1, 1);
    if (box) boxes.push(box);
  });

  pts.forEach((pt) => {
    const color = resolvePetCanvasColor(p, pt.mark.theme_color), { xCss, dotY, bx, by, bw, bh, dir } = pt;
    const tipX = clampNum(xCss, bx + 5, bx + bw - 5), tipY = dir > 0 ? (by - 5) : (by + bh + 5);
    if (Math.hypot(tipX - xCss, tipY - dotY) > 4) {
      withCanvasAlpha(ctx, 0.68, () => {
        ctx.strokeStyle = color; ctx.lineWidth = 1; ctx.setLineDash([2, 2]);
        ctx.beginPath(); ctx.moveTo(xCss, dotY); ctx.lineTo(tipX, tipY); ctx.stroke(); ctx.setLineDash([]);
      });
    }
    withCanvasAlpha(ctx, 0.25, () => { ctx.fillStyle = color; ctx.beginPath(); ctx.arc(xCss, dotY, 5.2, 0, Math.PI * 2); ctx.fill(); });
    ctx.fillStyle = color; ctx.beginPath(); ctx.arc(xCss, dotY, 3, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = p.bg || p.card; ctx.lineWidth = 1.2; ctx.beginPath(); ctx.arc(xCss, dotY, 3, 0, Math.PI * 2); ctx.stroke();
    drawPetFlagBox(ctx, pt.mark, pt.isBuy, { bx, by, bw, bh, tipX, dir }, p, 1, 1);
    boxes.push({ x0: Math.min(bx - 2, xCss - 5), y0: Math.min(by - 5, dotY - 5), x1: Math.max(bx + bw + 2, xCss + 5), y1: Math.max(by + bh + 5, dotY + 5), kind: 'mark', item: pt.mark });
  });
  ctx.restore();
  return boxes;
}

export function createArenaMarksPrimitive(opts) {
  const S = { chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: true, points: [], stopLines: [], screenBoxes: [], ...(opts || {}) };
  const req = () => { try { S.requestUpdate?.(); } catch {} };
  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw(target) {
        S.screenBoxes = [];
        const ts = (S.chart && S.series && S.enabled) ? S.chart.timeScale() : null;
        if (!ts || (!S.points?.length && !S.stopLines?.length)) return;
        const pal = S.palette || readPalette(S.doc);
        target.useBitmapCoordinateSpace(({ context: ctx, bitmapSize, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
          ctx.save();
          const paneW = bitmapSize.width / Math.max(0.5, hr), paneH = bitmapSize.height / Math.max(0.5, vr), pillYs = [];
          (S.stopLines || []).forEach((sl) => {
            const px = num(sl?.stop_loss_1r), yCss = px > 0 ? S.series.priceToCoordinate(px) : null;
            const box = drawStopLinePill(ctx, sl, yCss, { xLeft: 0, xRight: paneW, yMin: 4, yMax: paneH - 4 }, pillYs, pal, hr, vr);
            if (box) S.screenBoxes.push(box);
          });
          (S.points || []).forEach((pt) => {
            const xCss = ts.timeToCoordinate(pt.time), anchorY = S.series.priceToCoordinate(pt.anchorPrice);
            if (xCss == null || anchorY == null) return;
            const bw = 30, bh = 16, yMinC = bh * 0.5 + 6, yMaxC = Math.max(yMinC, paneH - bh * 0.5 - 6);
            let dir = pt.isBuy ? 1 : -1;
            if ((dir > 0 && anchorY + 19 > yMaxC) || (dir < 0 && anchorY - 19 < yMinC)) dir = -dir;
            const cy = clampNum(anchorY + dir * (19 + pt.slot * 21), yMinC, yMaxC);
            const bx = clampNum(xCss - bw * 0.5, 2, Math.max(2, paneW - bw - 2)), by = cy - bh * 0.5, tipX = clampNum(xCss, bx + 5, bx + bw - 5);
            drawPetFlagBox(ctx, pt.mark, pt.isBuy, { bx, by, bw, bh, tipX, dir }, pal, hr, vr);
            S.screenBoxes.push({ x0: bx - 2, y0: by - 4, x1: bx + bw + 2, y1: by + bh + 4, kind: 'mark', item: pt.mark });
          });
          ctx.restore();
        });
      },
    }),
  };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = S.series = S.requestUpdate = null; },
    paneViews: () => [view],
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); req(); },
    setPalette(pal) { S.palette = pal || null; req(); },
    hitTest(x, y) {
      if (!S.enabled || x == null || y == null || !S.screenBoxes.length) return null;
      const hits = S.screenBoxes.filter((b) => x >= b.x0 && x <= b.x1 && y >= b.y0 && y <= b.y1);
      return hits.length ? { x, y, hits } : null;
    },
    getState: () => S,
  };
}

export function createArenaMarksAddon(store, chrome, candleChart, opts) {
  const o = opts || {}, intradayChart = o.intradayChart || null;
  const doc = o.doc || chrome?.root?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const win = o.win || doc?.defaultView || (typeof window !== 'undefined' ? window : null);
  const fetchFn = typeof o.fetch === 'function' ? o.fetch : (typeof fetch === 'function' ? fetch : null);
  const tipHost = chrome?.els?.stage || chrome?.els?.candlePane || null, mounted = Boolean(doc && chrome?.els?.head && tipHost);
  let enabled = lsGet(LS_KEY) !== '0', blindMuted = false, pluginUnavailableUntil = 0, rawMarks = [], rawStops = [], loadedCode = '', loadedRq = '', lastBars = [], fetchSeq = 0, abortCtl = null, btnEl = null, tipEl = null, tipPane = '';
  const cleanups = [], prim = createArenaMarksPrimitive({ doc, enabled, points: [], stopLines: [] });
  const isGlobalOff = () => (pluginUnavailableUntil > Date.now()) || lsGet('v2.aa.disabled') === '1' || doc?.documentElement?.getAttribute?.('data-aa-disabled') === '1';
  const hideTip = (onlyPane) => { if (!tipEl || (onlyPane && tipPane && tipPane !== onlyPane)) return; tipEl.hidden = true; tipPane = ''; };

  function currentReplayQuery() {
    const sh = win?.__v2SimShell; if (!sh?.isReplay?.()) return '';
    const sess = sh.getSession?.() || {}, uid = String(sess.session_id || '').trim(); if (!uid) return '';
    const d8 = d8Of(sess.as_of_date), hm = String(sess.as_of_time || '').trim();
    return `&replay_uid=${encodeURIComponent(uid)}${d8 ? `&as_of_date=${encodeURIComponent(d8)}` : ''}${hm ? `&as_of_time=${encodeURIComponent(hm)}` : ''}`;
  }

  const isHistIntraday = () => {
    const st = store?.get?.(), hd8 = d8Of(st?.intradayDate); if (hd8.length !== 8) return false;
    const lastBarD8 = lastBars.length ? d8Of(lastBars[lastBars.length - 1]?.t8) : '';
    return lastBarD8.length === 8 ? (hd8 < lastBarD8) : true;
  };

  const updatePrim = () => {
    const stCode = String(store?.get?.()?.code || '').trim().toUpperCase(), rq = currentReplayQuery();
    const scopeOk = (!stCode || !loadedCode || stCode === loadedCode) && rq === loadedRq;
    const show = enabled && !blindMuted && !isGlobalOff() && scopeOk;
    const mks = show ? rawMarks : [], sts = show ? rawStops : [], pts = show ? matchArenaMarksToBars(mks, lastBars) : [];
    prim.update({ enabled: show, palette: doc ? readPalette(doc) : null, points: pts, stopLines: sts });
    intradayChart?.setArenaMarks?.({ enabled: show, marks: mks, stopLines: sts, isHistorical: isHistIntraday() });
    if (!show) hideTip();
    return pts;
  };

  function syncBtn() {
    updatePrim();
    if (!btnEl) return;
    const stCode = String(store?.get?.()?.code || '').trim().toUpperCase();
    const valid = !stCode || !loadedCode || stCode === loadedCode;
    const mCnt = valid ? rawMarks.length : 0, sCnt = valid ? rawStops.length : 0, total = mCnt + sCnt;
    btnEl.hidden = blindMuted || isGlobalOff();
    btnEl.classList.toggle('is-on', enabled); btnEl.classList.toggle('is-lit', total > 0);
    btnEl.setAttribute('aria-pressed', String(enabled));
    const cnt = btnEl.querySelector('.klv2-arena-cnt');
    if (cnt) { cnt.textContent = total > 0 ? String(total) : ''; cnt.hidden = total <= 0; }
    btnEl.title = total > 0
      ? `AI 席位同图买卖点与 1R 止损线（共 ${mCnt} 笔成交 / ${sCnt} 条止损线，点击开关）`
      : 'AI 席位同图买卖点与 1R 止损线（点击开关）';
  }

  async function fetchMarksForCode(code) {
    const c = String(code || store?.get?.()?.code || '').trim().toUpperCase(), rq = currentReplayQuery(), seq = ++fetchSeq;
    if (abortCtl) { try { abortCtl.abort(); } catch {} abortCtl = null; }
    if (c !== loadedCode || rq !== loadedRq) { rawMarks = []; rawStops = []; loadedCode = c; loadedRq = rq; hideTip(); syncBtn(); }
    if (!c || isTiIndex(c) || !fetchFn || blindMuted || isGlobalOff()) { rawMarks = []; rawStops = []; syncBtn(); return []; }
    if (win?.location && !o.fetch) {
      const sname = String(chrome?.getHeaderName?.() || store?.get?.()?.name || '').trim();
      import('/plugins/agent_arena/frontend/companion_overlay.js?v=0.9.0').then((m) => m?.syncCompanionStockContext?.({ code: c, name: sname })).catch(() => {});
    }
    try {
      const ctl = typeof AbortController !== 'undefined' ? new AbortController() : null; abortCtl = ctl;
      const url = `/api/p/agent_arena/kline_marks?code=${encodeURIComponent(c)}${rq}`;
      const res = await fetchFn(url, ctl ? { cache: 'no-store', signal: ctl.signal } : { cache: 'no-store' });
      if (res?.status === 404) { pluginUnavailableUntil = Date.now() + 300000; rawMarks = []; rawStops = []; syncBtn(); return []; }
      if (!res?.ok) throw new Error(`HTTP ${res?.status || 0}`);
      pluginUnavailableUntil = 0;
      const data = await res.json().catch(() => null);
      if (seq !== fetchSeq) return rawMarks;
      loadedCode = c; loadedRq = rq;
      rawMarks = Array.isArray(data?.marks) ? data.marks : [];
      rawStops = Array.isArray(data?.stop_lines) ? data.stop_lines : [];
      syncBtn();
      return rawMarks;
    } catch (err) {
      if (err?.name !== 'AbortError' && seq === fetchSeq) { rawMarks = []; rawStops = []; syncBtn(); }
      return [];
    }
  }

  if (mounted) {
    if (doc.head && !doc.getElementById(STYLE_ID)) doc.head.appendChild(Object.assign(doc.createElement('style'), { id: STYLE_ID, textContent: ARENA_CSS }));
    try { candleChart?.getLcHandle?.()?.candleSeries?.attachPrimitive?.(prim); } catch {}
    btnEl = Object.assign(doc.createElement('button'), { type: 'button', className: 'klv2-arena-btn', innerHTML: '<span aria-hidden="true">🐾</span><span>AI</span><span class="klv2-arena-cnt" hidden></span>' });
    btnEl.dataset.act = 'arena-marks';
    if (chrome.els.watchBtn?.parentNode) chrome.els.watchBtn.parentNode.insertBefore(btnEl, chrome.els.watchBtn);
    else chrome.els.head.appendChild(btnEl);

    tipEl = Object.assign(doc.createElement('div'), { className: 'klv2-arena-tip notranslate', hidden: true });
    tipEl.setAttribute('translate', 'no');
    tipHost.appendChild(tipEl);
    if (store?.on) {
      cleanups.push(
        store.on(['period:change', 'viewMode', 'stock:change'], () => hideTip()),
        store.on('intradayDate', () => { hideTip(); updatePrim(); }),
      );
    }
    if (typeof MutationObserver === 'function' && doc.documentElement) {
      const mo = new MutationObserver(() => {
        const check = () => {
          const c = store?.get?.()?.code;
          if (isGlobalOff()) { rawMarks = []; rawStops = []; hideTip(); syncBtn(); }
          else if (c && !blindMuted && currentReplayQuery() !== loadedRq) void fetchMarksForCode(c);
        };
        check();
        if (loadedRq && !doc.documentElement.hasAttribute?.('data-aa-spectate')) [250, 1200].forEach((ms) => setTimeout(check, ms));
      });
      try { mo.observe(doc.documentElement, { attributes: true, attributeFilter: ['data-aa-spectate', 'data-aa-disabled'] }); cleanups.push(() => mo.disconnect()); } catch {}
    }

    const on = (el, ev, fn) => { if (!el?.addEventListener) return; el.addEventListener(ev, fn); cleanups.push(() => el.removeEventListener(ev, fn)); };
    on(btnEl, 'click', (ev) => {
      ev.stopPropagation(); enabled = !enabled; lsSet(LS_KEY, enabled ? '1' : '0');
      if (!enabled) hideTip();
      syncBtn();
      chrome?.showToast?.(enabled ? '🐾 已开启多宠同图买卖点与 1R 止损线' : '🐾 已隐藏多宠同图买卖点', 'ok');
      if (enabled && !rawMarks.length && !rawStops.length) void fetchMarksForCode(store?.get?.()?.code);
    });
    on(win, 'panel:sim-clock-change', () => { const c = store?.get?.()?.code; if (c && !blindMuted && !isGlobalOff()) void fetchMarksForCode(c); });
    on(doc, 'aa:enabled-change', () => {
      const c = store?.get?.()?.code;
      if (isGlobalOff()) { rawMarks = []; rawStops = []; hideTip(); syncBtn(); }
      else if (c && !blindMuted) void fetchMarksForCode(c);
      else syncBtn();
    });
    syncBtn();
  }

  function showTipForHit(hit, paneKey, srcEl) {
    if (!tipEl || !tipHost) return;
    if (!hit) { hideTip(paneKey); return; }
    tipPane = paneKey;
    const shown = hit.hits.slice(0, 4);
    tipEl.innerHTML = shown.map((h) => {
      const it = h.item, av = miniAvatarSvg(it.avatar_rows, it.theme_color);
      if (h.kind === 'stop') return `<div class="klv2-at-item"><div class="klv2-at-hd">${av}<span>${esc(it.name)}</span><span class="klv2-at-side is-stop">1R 止损 ${fmt(it.stop_loss_1r)}</span></div><div class="klv2-at-meta">在持 ${esc(it.qty || 0)} 股${it.avg_cost ? ` · 成本 ${fmt(it.avg_cost)}` : ''}</div></div>`;
      const isBuy = String(it.side || '').toUpperCase() === 'BUY', slTxt = num(it.stop_loss_1r) > 0 ? ` · 1R止损 ${fmt(it.stop_loss_1r)}` : '';
      return `<div class="klv2-at-item"><div class="klv2-at-hd">${av}<span>${esc(it.name)}</span><span class="klv2-at-side ${isBuy ? 'is-buy' : 'is-sell'}">${isBuy ? '▲ 买入' : '▼ 卖出'} @ ${fmt(it.price)}</span></div><div class="klv2-at-meta">${esc(fmtDate8(it.trade_date))} ${esc(it.time_hm || '')}${it.qty ? ` · ${esc(it.qty)}股` : ''}${esc(slTxt)}</div>${it.thesis ? `<div class="klv2-at-th">“${esc(it.thesis)}”</div>` : ''}</div>`;
    }).join('');
    tipEl.hidden = false;
    let ox = 0, oy = 0;
    if (srcEl && srcEl !== tipHost && typeof tipHost.getBoundingClientRect === 'function' && typeof srcEl.getBoundingClientRect === 'function') {
      const hr = tipHost.getBoundingClientRect(), sr = srcEl.getBoundingClientRect();
      if (hr.width > 0 && sr.width > 0) { ox = sr.left - hr.left; oy = sr.top - hr.top; }
    }
    const hostW = tipHost.clientWidth || srcEl?.clientWidth || 640, hostH = tipHost.clientHeight || srcEl?.clientHeight || 420;
    const tipW = tipEl.offsetWidth || 310, tipH = tipEl.offsetHeight || (86 + Math.max(0, shown.length - 1) * 58);
    const gx = hit.x + ox, gy = hit.y + oy;
    tipEl.style.left = `${clampNum(gx + 12, 8, Math.max(8, hostW - tipW - 8))}px`;
    const preferTop = gy - tipH - 10 >= 8 ? (gy - tipH - 10) : (gy + 16);
    tipEl.style.top = `${clampNum(preferTop, 8, Math.max(8, hostH - tipH - 8))}px`;
  }

  return {
    onStockChange: fetchMarksForCode,
    onCandleData(bars) {
      lastBars = Array.isArray(bars) ? bars : [];
      const c = store?.get?.()?.code;
      if (c && !blindMuted && !isGlobalOff() && currentReplayQuery() !== loadedRq) void fetchMarksForCode(c);
      else updatePrim();
    },
    onCrosshairMove(x, y) { showTipForHit(prim.hitTest(x, y), 'candle', chrome?.els?.candlePane); },
    onIntraCrosshairMove(x, y) { const hit = (x == null || y == null) ? null : intradayChart?.hitTestArena?.(x, y); showTipForHit(hit, 'intraday', hit?.targetEl || chrome?.els?.intradayPane); },
    onChartClick: () => false,
    setBlindMuted(v) { blindMuted = !!v; if (blindMuted) hideTip(); syncBtn(); },
    setMarkersEnabled(v) { enabled = !!v; syncBtn(); },
    applyTheme() { if (mounted) { prim.setPalette(readPalette(doc)); intradayChart?.repaint?.(); } },
    close() { hideTip(); },
    isOpen: () => false,
    getArenaPrimitive: () => prim,
    destroy() {
      if (abortCtl) { try { abortCtl.abort(); } catch {} abortCtl = null; }
      cleanups.splice(0).forEach((fn) => { try { fn(); } catch {} });
      [btnEl, tipEl].forEach((el) => el?.parentNode?.removeChild(el));
      btnEl = tipEl = null; tipPane = '';
    },
  };
}
