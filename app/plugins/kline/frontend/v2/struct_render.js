/** K线 v2 结构划线主图高质感图元（未补缺口真空带 / 前高突破与守低线 / 多触点切线与避让筹码墙右侧签，纯 ESM，零裸色值）。 */
import { withCanvasAlpha } from './theme.js?v=0.9.72';
import { aCircle, aFill, aStroke, aText, clamp, drawOrb, makeBmPrimitive, roundRectPath, strokeLine } from './candle_trend_render.js?v=0.9.72';
import { layoutRightPills } from './overlay_lines.js?v=0.9.72';

const fmtP = (v, isEtf) => (Number.isFinite(v) ? Number(v).toFixed(isEtf ? 3 : 2) : '');
const mainPaneH = (ch, fb) => { try { const h = ch?.panes?.()?.[0]?.getHeight?.(); if (h > 0) return h; } catch {} return fb; };

function clipSegX(x0, y0, x1, y1, lo, hi) {
  let ax = x0, ay = y0, bx = x1, by = y1;
  if ((ax < lo && bx < lo) || (ax > hi && bx > hi)) return null;
  const dx = bx - ax;
  if (Math.abs(dx) > 1e-6) {
    if (ax < lo) { ay += ((lo - ax) / dx) * (by - ay); ax = lo; } else if (ax > hi) { ay += ((hi - ax) / dx) * (by - ay); ax = hi; }
    if (bx < lo) { by = y0 + ((lo - x0) / dx) * (y1 - y0); bx = lo; } else if (bx > hi) { by = y0 + ((hi - x0) / dx) * (y1 - y0); bx = hi; }
  }
  return [ax, ay, bx, by];
}

function drawStructPill(ctx, rx, ry, pw, ph, rad, bg, col, lw, isDark, fancy) {
  aFill(ctx, fancy ? (isDark ? 0.86 : 0.90) : 0.92, bg, () => roundRectPath(ctx, rx, ry, pw, ph, rad));
  if (fancy) aFill(ctx, isDark ? 0.16 : 0.11, col, () => roundRectPath(ctx, rx, ry, pw, ph, rad));
  aStroke(ctx, fancy ? 0.68 : 0.82, col, lw, () => roundRectPath(ctx, rx + 0.5, ry + 0.5, Math.max(1, pw - 1), Math.max(1, ph - 1), rad));
}

export function createStructPrimitive(opts) {
  const ready = (S) => (S.enabled && S.struct && S.bars?.length && S.series ? S.chart?.timeScale?.() : null);
  return makeBmPrimitive([
    ['bottom', (ctx, S, pal, hr, vr, bm, ts) => {
      const gaps = S.struct?.gaps; if (!Array.isArray(gaps) || !gaps.length) return;
      const n = S.bars.length, plotW = bm.width / (hr || 1), chipsPad = S.chipsOpen ? (clamp(plotW * 0.18, 114, 156) + 4) * hr : 4 * hr;
      const xEnd = Math.min(bm.width - chipsPad, ((ts.logicalToCoordinate(n - 1) ?? plotW) + 18) * hr);
      const dash = [Math.max(2, Math.round(3 * hr)), Math.max(2, Math.round(3 * hr))], fancy = S.style !== 'classic';
      ctx.save();
      gaps.forEach((g) => {
        const x0Raw = ts.logicalToCoordinate(g.startIdx), yHi = S.series.priceToCoordinate(g.hi), yLo = S.series.priceToCoordinate(g.lo);
        if (yHi == null || yLo == null) return;
        const bx0 = clamp((x0Raw ?? 0) * hr, 0, bm.width), bx1 = Math.max(bx0 + 6 * hr, xEnd);
        if (bx1 <= 0 || bx0 >= bm.width) return;
        const top = Math.min(yHi, yLo) * vr, bot = Math.max(yHi, yLo) * vr, bh = Math.max(1.5 * vr, bot - top);
        const col = g.dir === 'up' ? pal.up : pal.down;
        aFill(ctx, fancy ? (pal.isDark ? 0.085 : 0.07) : 0.09, col, () => roundRectPath(ctx, bx0, top, bx1 - bx0, bh, fancy ? 2 * hr : 0));
        ctx.save(); ctx.setLineDash(dash); ctx.lineWidth = Math.max(1, Math.round(0.95 * hr));
        withCanvasAlpha(ctx, fancy ? 0.44 : 0.55, () => {
          strokeLine(ctx, bx0, top, bx1, top, col);
          if (bh >= 3 * vr) strokeLine(ctx, bx0, bot, bx1, bot, col);
        });
        ctx.restore();
      });
      ctx.restore();
    }],
    ['normal', (ctx, S, pal, hr, vr, bm, ts) => {
      const st = S.struct, n = S.bars.length; if (!st || !n) return;
      const fancy = S.style !== 'classic', isEtf = !!S.isEtf, paneH = mainPaneH(S.chart, bm.height / (vr || 1));
      const plotW = bm.width / (hr || 1), chipsInsetPx = S.chipsOpen ? Math.round((clamp(plotW * 0.18, 114, 156) + 6) * hr) : Math.round(4 * hr);
      const xOf = (idx) => { const c = ts.logicalToCoordinate(idx); return c == null ? null : c * hr; };
      const yOf = (p) => { const c = S.series.priceToCoordinate(p); return c == null ? null : c * vr; };
      const pills = [], addPill = (yPx, col, text, prio = 1) => {
        const yCss = yPx / (vr || 1);
        if (Number.isFinite(yCss) && yCss >= 6 && yCss <= paneH - 6) pills.push({ y: yCss, col, text, prio });
      };
      const dashMed = [Math.max(2, Math.round(4.5 * hr)), Math.max(2, Math.round(3.5 * hr))], clipLo = -8 * hr, clipHi = bm.width + 8 * hr;
      ctx.save(); ctx.lineCap = ctx.lineJoin = 'round';

      (st.levels || []).forEach((lv) => {
        const x0 = xOf(lv.startIdx), x1 = xOf(lv.endIdx), py = yOf(lv.price);
        if (x0 == null || x1 == null || py == null || Math.max(x0, x1) < clipLo || Math.min(x0, x1) > clipHi) return;
        const bx0 = clamp(x0, clipLo, clipHi), bx1 = clamp(x1, clipLo, clipHi);
        if (lv.kind === 'broken') {
          const col = pal.accent, lw = Math.max(1, (fancy ? 1.55 : 1.35) * hr);
          if (fancy) withCanvasAlpha(ctx, 0.16, () => { ctx.lineWidth = lw + 2 * hr; strokeLine(ctx, bx0, py, bx1, py, col); });
          withCanvasAlpha(ctx, 0.86, () => { ctx.lineWidth = lw; strokeLine(ctx, bx0, py, bx1, py, col); });
          if (x0 >= 0 && x0 <= bm.width) { aCircle(ctx, 0.88, pal.card, bx0, py, 2.5 * hr); aCircle(ctx, 0.92, col, bx0, py, 2.5 * hr, Math.max(1, 1.1 * hr)); }
          if (x1 >= 0 && x1 <= bm.width) aCircle(ctx, 0.95, col, bx1, py, 2.4 * hr);
          if (bx1 - bx0 >= 38 * hr) {
            ctx.font = `600 ${Math.max(9, Math.round(9.5 * Math.min(hr, vr)))}px sans-serif`;
            ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
            aText(ctx, 0.90, col, lv.label, (bx0 + bx1) * 0.5, py - 3 * vr);
          }
        } else {
          const col = lv.kind === 'climaxFloor' ? pal.cyan : pal.warn;
          ctx.save(); ctx.setLineDash(dashMed);
          withCanvasAlpha(ctx, fancy ? 0.66 : 0.76, () => { ctx.lineWidth = Math.max(1, 1.25 * hr); strokeLine(ctx, bx0, py, bx1, py, col); });
          ctx.restore();
          if (x0 >= 0 && x0 <= bm.width) aCircle(ctx, 0.82, col, bx0, py, 2.1 * hr);
          addPill(py, col, `${lv.label} ${fmtP(lv.price, isEtf)}`, 2);
        }
      });

      (st.lines || []).forEach((ln) => {
        const isFlip = ln.kind === 'flip', baseCol = ln.kind === 'longRes' ? pal.purple : (ln.side === 'sup' ? pal.cyan : pal.warn);
        const segEndIdx = isFlip && ln.breakIdx >= 0 ? ln.breakIdx : ln.endIdx;
        const segEndP = isFlip && ln.breakPrice != null ? ln.breakPrice : ln.projPrice;
        const x0 = xOf(ln.startIdx), y0 = yOf(ln.startPrice), x1 = xOf(segEndIdx), y1 = yOf(segEndP);
        if (x0 != null && y0 != null && x1 != null && y1 != null) {
          const cl = clipSegX(x0, y0, x1, y1, clipLo, clipHi);
          if (cl) {
            const lw = Math.max(1, (fancy ? 1.75 : 1.45) * hr);
            if (fancy) withCanvasAlpha(ctx, 0.16, () => { ctx.lineWidth = lw + 2.4 * hr; strokeLine(ctx, cl[0], cl[1], cl[2], cl[3], baseCol); });
            withCanvasAlpha(ctx, isFlip ? 0.68 : 0.88, () => { ctx.lineWidth = lw; strokeLine(ctx, cl[0], cl[1], cl[2], cl[3], baseCol); });
          }
        }
        if (isFlip && ln.breakIdx >= 0 && ln.breakPrice != null) {
          const xb = xOf(ln.breakIdx), yb = yOf(ln.breakPrice), xe = xOf(ln.endIdx), ye = yOf(ln.projPrice);
          if (xb != null && yb != null && xe != null && ye != null) {
            const cl2 = clipSegX(xb, yb, xe, ye, clipLo, clipHi);
            if (cl2) {
              ctx.save(); ctx.setLineDash(dashMed);
              withCanvasAlpha(ctx, 0.88, () => { ctx.lineWidth = Math.max(1, 1.55 * hr); strokeLine(ctx, cl2[0], cl2[1], cl2[2], cl2[3], pal.up); });
              ctx.restore();
            }
            if (xe >= 0 && xe <= bm.width) {
              if (fancy) drawOrb(ctx, xe, ye, 2.2 * hr, pal.up, pal.isDark);
              else aCircle(ctx, 0.92, pal.up, xe, ye, 2.6 * hr, Math.max(1, 1.2 * hr));
            }
            addPill(ye, pal.up, `原压转撑 ${fmtP(ln.projPrice, isEtf)}`, 0);
          }
        } else {
          const xe = xOf(ln.endIdx), ye = yOf(ln.projPrice);
          if (xe != null && ye != null) {
            if (fancy && xe >= 0 && xe <= bm.width) drawOrb(ctx, xe, ye, 2.0 * hr, baseCol, pal.isDark);
            addPill(ye, baseCol, `${ln.label} ${fmtP(ln.projPrice, isEtf)}`, 1);
          }
        }
        ctx.font = `600 ${Math.max(8, Math.round(8.5 * Math.min(hr, vr)))}px ui-monospace, SFMono-Regular, Consolas, sans-serif`;
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        const isTop = ln.side === 'res';
        (ln.touches || []).forEach((tc) => {
          const tx = xOf(tc.i), ty = yOf(tc.linePrice ?? tc.price); if (tx == null || ty == null || tx < 4 * hr || tx > bm.width - 8 * hr) return;
          aCircle(ctx, 0.90, pal.card, tx, ty, 2.6 * hr);
          aCircle(ctx, 0.92, baseCol, tx, ty, 2.6 * hr, Math.max(1, 1.15 * hr));
          aText(ctx, 0.86, baseCol, String(tc.ord), tx, ty + (isTop ? -9.5 : 9.5) * vr);
        });
      });

      let shownUpG = 0, shownDnG = 0;
      (st.gaps || []).forEach((g) => {
        if (S.chipsOpen || (g.dir === 'up' && shownUpG >= 1) || (g.dir === 'down' && shownDnG >= 1)) return;
        const ym = yOf(g.mid); if (ym == null) return;
        if (g.dir === 'up') shownUpG += 1; else shownDnG += 1;
        addPill(ym, g.dir === 'up' ? pal.up : pal.down, `${g.dir === 'up' ? '↑缺口' : '↓缺口'} ${fmtP(g.lo, isEtf)}-${fmtP(g.hi, isEtf)}`, 3);
      });

      if (pills.length) {
        const helperYs = (!S.chipsOpen && Array.isArray(S.helperPrices))
          ? S.helperPrices.map((hp) => S.series.priceToCoordinate(hp)).filter((y) => y != null && Number.isFinite(y))
          : [];
        pills.sort((a, b) => a.prio - b.prio);
        const capped = pills.slice(0, 6), pillH = 15, stacked = layoutRightPills(capped, 6, Math.max(26, paneH - 6), pillH);
        ctx.font = `600 ${Math.max(9, Math.round(9.5 * vr))}px ui-monospace, SFMono-Regular, Consolas, sans-serif`;
        ctx.textBaseline = 'middle'; ctx.textAlign = 'right';
        const padX = Math.round(5 * hr), ph = Math.round(pillH * vr), rad = Math.round(3.5 * Math.min(hr, vr)), lw = Math.max(1, Math.round(hr));
        const helperShiftPx = Math.round(88 * hr);
        stacked.forEach((it) => {
          const pw = Math.round((ctx.measureText ? ctx.measureText(it.text).width : it.text.length * 6 * hr) + padX * 2);
          const nearHelper = helperYs.some((hy) => Math.abs(hy - it.drawY) < pillH + 3);
          const rx = Math.max(Math.round(4 * hr), Math.round(bm.width - pw - chipsInsetPx - (nearHelper ? helperShiftPx : 0)));
          const ry = Math.round(it.drawY * vr - ph * 0.5);
          drawStructPill(ctx, rx, ry, pw, ph, rad, pal.card2, it.col, lw, pal.isDark, fancy);
          aText(ctx, 0.94, it.col, it.text, rx + pw - padX, ry + ph * 0.53);
        });
      }
      ctx.restore();
    }],
  ], opts, ready);
}
