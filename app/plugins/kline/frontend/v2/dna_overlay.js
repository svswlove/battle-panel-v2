/**
 * K线 v2 · 恶庄案发现场主图叠加层（纯 ESM，零裸色值，Node 可导入）。
 * 仅在 settings.tools.dna === true、日线周期 ('d') 且为 A 股个股时按需拉取 /api/p/kline/dna/<code>?include_5m=0。
 * 绘制 A杀（倒三角，pal.down）与 20日假突破（菱形，pal.warn）标记；悬停/点击钉住时联动高亮 [T0..T+5] 区间带、关键防守价位虚线与破案证据卡。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { isStockCode } from './store.js?v=0.9.72';
import { injectEvidenceCss, renderEvidenceCardHtml } from './dna_evidence.js?v=0.9.72';

const SCOPE = 'dna_overlay';
const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));

/** 归一化日期为 8 位 YYYYMMDD。 */
export function normDate8(raw) {
  if (raw == null) return '';
  if (typeof raw === 'object' && raw.year && raw.month && raw.day) {
    const p2 = (n) => (n < 10 ? '0' + n : String(n));
    return String(raw.year) + p2(Number(raw.month)) + p2(Number(raw.day));
  }
  const d = String(raw).replace(/\D/g, '');
  return d.length >= 8 ? d.slice(0, 8) : '';
}

/** 8 位日期格式化为 YYYY-MM-DD。 */
export function fmtDate8(d8) {
  const s = normDate8(d8);
  return s.length === 8 ? (s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8)) : String(d8 || '');
}

/** 有符号百分比格式化（如 +8.2% / -12.4%）。 */
export function fmtSignedPct(v) {
  if (!isNum(v)) return '—';
  const n = Number(v);
  return (n > 0 ? '+' : '') + n.toFixed(1) + '%';
}

/** 纯守卫：仅当主图开关开启、日线周期且为 A 股个股时允许拉取与绘制。 */
export function shouldFetchDnaOverlay(state) {
  if (!state || typeof state !== 'object') return false;
  const on = !!(state.settings && state.settings.tools && state.settings.tools.dna === true);
  if (!on) return false;
  if (String(state.period || '').toLowerCase() !== 'd') return false;
  return isStockCode(state.code);
}

/** 将后端 markers 映射到 K 线 bar 坐标序列（纯函数，Node 可单测）。 */
export function buildDnaMarkerPoints(markers, bars) {
  if (!Array.isArray(markers) || !markers.length || !Array.isArray(bars) || !bars.length) return [];
  const byDay = Object.create(null);
  for (let i = 0; i < bars.length; i += 1) {
    const b = bars[i];
    const d8 = normDate8(b?.t8 || b?.date || b?.time);
    if (d8) byDay[d8] = { bar: b, idx: i };
  }
  const stackCount = Object.create(null);
  const out = [];
  for (let i = 0; i < markers.length; i += 1) {
    const m = markers[i];
    if (!m || typeof m !== 'object') continue;
    const d8 = normDate8(m.d || m.date);
    if (!d8 || !byDay[d8]) continue;
    const hit = byDay[d8];
    const hi = Number(hit.bar.high);
    if (!Number.isFinite(hi)) continue;
    const lo = Number.isFinite(Number(hit.bar.low)) ? Number(hit.bar.low) : hi;
    const t = String(m.t || '').toLowerCase() === 'fbrk' ? 'fbrk' : 'akill';
    const stackIdx = stackCount[d8] || 0;
    stackCount[d8] = stackIdx + 1;

    const sD8Raw = normDate8(m.s_d);
    const sHit = (sD8Raw && byDay[sD8Raw]) ? byDay[sD8Raw]
      : (hit.idx >= 5 ? { bar: bars[hit.idx - 5], idx: hit.idx - 5 } : null);
    const sDate8 = sD8Raw || (sHit ? normDate8(sHit.bar?.t8 || sHit.bar?.date || sHit.bar?.time) : '');

    out.push({
      key: d8 + ':' + t + ':' + stackIdx,
      date8: d8,
      time: hit.bar.time,
      high: hi,
      low: lo,
      idx: hit.idx,
      stackIdx,
      sDate8,
      sTime: sHit ? sHit.bar.time : null,
      sIdx: sHit ? sHit.idx : null,
      t,
      label: String(m.label || (t === 'akill' ? '独立A杀' : '20日假突破')),
      r5: isNum(m.r5) ? Number(m.r5) : null,
      l2_r5: isNum(m.l2_r5) ? Number(m.l2_r5) : null,
      mkt_r5: isNum(m.mkt_r5) ? Number(m.mkt_r5) : null,
      excess_r5: isNum(m.excess_r5) ? Number(m.excess_r5) : null,
      sector_name: String(m.sector_name || '板块'),
      s_d: sDate8,
      s_ret1: isNum(m.s_ret1) ? Number(m.s_ret1) : null,
      s_close: isNum(m.s_close) ? Number(m.s_close) : null,
      r_close: isNum(m.r_close) ? Number(m.r_close) : null,
      ref_price: isNum(m.ref_price) ? Number(m.ref_price) : null,
      ref_label: String(m.ref_label || ''),
      giveback_pct: isNum(m.giveback_pct) ? Number(m.giveback_pct) : null,
      breach_open: Boolean(m.breach_open),
      below_ref_pct: isNum(m.below_ref_pct) ? Number(m.below_ref_pct) : null,
      curve: (m.curve && typeof m.curve === 'object') ? m.curve : null,
    });
  }
  return out;
}

function drawDownTriangle(ctx, cx, cy, r) {
  ctx.beginPath();
  ctx.moveTo(cx, cy + r);
  ctx.lineTo(cx - r * 0.92, cy - r * 0.72);
  ctx.lineTo(cx + r * 0.92, cy - r * 0.72);
  ctx.closePath();
  ctx.fill();
}

function drawDiamond(ctx, cx, cy, r) {
  ctx.beginPath();
  ctx.moveTo(cx, cy - r);
  ctx.lineTo(cx + r * 0.85, cy);
  ctx.lineTo(cx, cy + r);
  ctx.lineTo(cx - r * 0.85, cy);
  ctx.closePath();
  ctx.fill();
}

function drawActiveSpan(ctx, ts, series, pt, pal, hr, vr, bmH) {
  const isFbrk = pt.t === 'fbrk';
  const col = isFbrk ? pal.warn : pal.down;
  const xR = ts.timeToCoordinate(pt.time);
  const xS = pt.sTime != null ? ts.timeToCoordinate(pt.sTime) : null;
  if (xR == null) return;

  const xrPx = Math.round(xR * hr);
  const xsPx = xS != null ? Math.round(xS * hr) : xrPx;
  const leftPx = Math.min(xsPx, xrPx);
  const rightPx = Math.max(xsPx, xrPx);
  const padX = Math.max(4, Math.round(5 * hr));

  if (xS != null && rightPx > leftPx) {
    withCanvasAlpha(ctx, 0.10, () => {
      ctx.fillStyle = col;
      ctx.fillRect(leftPx - padX, 0, (rightPx - leftPx) + padX * 2, bmH);
    });
    ctx.save();
    ctx.setLineDash([Math.max(2, Math.round(3 * hr)), Math.max(2, Math.round(3 * hr))]);
    ctx.lineWidth = Math.max(1, Math.round(hr));
    withCanvasAlpha(ctx, 0.45, () => {
      ctx.strokeStyle = col;
      ctx.beginPath();
      ctx.moveTo(leftPx, 0); ctx.lineTo(leftPx, bmH);
      ctx.moveTo(rightPx, 0); ctx.lineTo(rightPx, bmH);
      ctx.stroke();
    });
    ctx.restore();

    if (typeof ctx.fillText === 'function') {
      ctx.save();
      ctx.font = `600 ${Math.max(9, Math.round(10 * vr))}px sans-serif`;
      ctx.fillStyle = col;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillText('T0', leftPx, Math.round(6 * vr));
      ctx.fillText('T+5', rightPx, Math.round(6 * vr));
      ctx.restore();
    }
  }

  if (isNum(pt.ref_price)) {
    const yRef = series.priceToCoordinate(pt.ref_price);
    if (yRef != null) {
      const yrPx = Math.round(yRef * vr);
      const lx0 = leftPx - Math.round(10 * hr);
      const lx1 = rightPx + Math.round(10 * hr);
      ctx.save();
      ctx.setLineDash([Math.max(3, Math.round(4 * hr)), Math.max(2, Math.round(3 * hr))]);
      ctx.lineWidth = Math.max(1.2, 1.5 * hr);
      withCanvasAlpha(ctx, 0.88, () => {
        ctx.strokeStyle = col;
        ctx.beginPath();
        ctx.moveTo(lx0, yrPx);
        ctx.lineTo(lx1, yrPx);
        ctx.stroke();
      });
      ctx.restore();
      if (typeof ctx.fillText === 'function') {
        const tagTxt = (pt.ref_label || (isFbrk ? '20日前高' : '起爆开盘')) + ' ' + Number(pt.ref_price).toFixed(2);
        ctx.save();
        ctx.font = `600 ${Math.max(9, Math.round(10 * vr))}px sans-serif`;
        ctx.fillStyle = col;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'bottom';
        ctx.fillText(tagTxt, lx0 + Math.round(2 * hr), yrPx - Math.round(2 * vr));
        ctx.restore();
      }
    }
  }
}

/** 轻量 LC Primitive：在 K 线最高价上方绘制标记，激活态叠加 [T0..T+5] 区间带与关键防守虚线，支持放宽 hitTest。 */
export function createDnaMarkersPrimitive(opts) {
  const S = Object.assign({
    chart: null, series: null, requestUpdate: null, palette: null, doc: null,
    enabled: false, points: [], screenPts: [], activeKey: null,
  }, opts || {});
  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw: (target) => {
        S.screenPts = [];
        if (!S.chart || !S.series || !S.enabled || !Array.isArray(S.points) || !S.points.length) return;
        const ts = S.chart.timeScale();
        if (!ts) return;
        const pal = S.palette || readPalette(S.doc);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize }) => {
          ctx.save();
          const bmH = (bitmapSize && bitmapSize.height) ? bitmapSize.height : 600;
          if (S.activeKey) {
            const act = S.points.find((p) => p.key === S.activeKey);
            if (act) drawActiveSpan(ctx, ts, S.series, act, pal, hr, vr, bmH);
          }
          for (let i = 0; i < S.points.length; i += 1) {
            const pt = S.points[i];
            const x0 = ts.timeToCoordinate(pt.time);
            const y0 = S.series.priceToCoordinate(pt.high);
            if (x0 == null || y0 == null) continue;
            const yLowRaw = S.series.priceToCoordinate(pt.low);
            const yLow = yLowRaw != null ? Math.max(y0, yLowRaw) : (y0 + 18);
            const sy = y0 - 13 - (pt.stackIdx || 0) * 14;
            S.screenPts.push({ x: x0, y: sy, yHigh: y0, yLow, pt });
            const cx = Math.round(x0 * hr);
            const cy = Math.round(sy * vr);
            const isFbrk = pt.t === 'fbrk';
            const isAct = S.activeKey && pt.key === S.activeKey;
            const col = isFbrk ? pal.warn : pal.down;
            const haloR = Math.max(6.5, (isAct ? 9.5 : 7.5) * hr);
            const coreR = Math.max(4.2, (isAct ? 5.6 : 4.8) * hr);
            withCanvasAlpha(ctx, isAct ? 0.38 : 0.24, () => {
              ctx.fillStyle = col;
              if (isFbrk) drawDiamond(ctx, cx, cy, haloR);
              else drawDownTriangle(ctx, cx, cy, haloR);
            });
            ctx.fillStyle = col;
            if (isFbrk) drawDiamond(ctx, cx, cy, coreR);
            else drawDownTriangle(ctx, cx, cy, coreR);
          }
          ctx.restore();
        });
      },
    }),
  };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews: () => [view],
    update(next) {
      if (next && typeof next === 'object') Object.assign(S, next);
      if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} }
    },
    setPalette(pal) {
      S.palette = pal || null;
      if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} }
    },
    hitTest(x, y) {
      if (!S.enabled || x == null || y == null || !S.screenPts.length) return null;
      let best = null;
      let bestD = 18;
      for (let i = 0; i < S.screenPts.length; i += 1) {
        const sp = S.screenPts[i];
        const d = Math.hypot(sp.x - x, sp.y - y);
        if (d <= bestD) { bestD = d; best = sp; }
      }
      if (!best) {
        for (let i = 0; i < S.screenPts.length; i += 1) {
          const sp = S.screenPts[i];
          if (Math.abs(sp.x - x) <= 10 && y >= (sp.y - 8) && y <= (sp.yLow + 8)) {
            best = sp;
            break;
          }
        }
      }
      if (!best) return null;
      return Object.assign({ x: best.x, y: best.y }, best.pt);
    },
    getState: () => S,
  };
}

/** 创建 K 线主图恶庄案发现场叠加层控制器（按需拉取 + LC Primitive + 破案证据浮层 + 点击钉住）。 */
export function createDnaOverlay(store, chrome, candleChart, dataCache, opts) {
  const o = opts || {};
  const doc = o.doc || chrome?.root?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const prim = createDnaMarkersPrimitive({ doc, enabled: false, points: [], activeKey: null });
  let curCode = '';
  let fetchedCode = '';
  let markers = [];
  let lastBars = [];
  let fetchSeq = 0;
  let tipEl = null;
  let hoverHit = null;
  let pinnedHit = null;
  let destroyed = false;
  const cleanups = [];

  const stNow = () => (store?.get ? store.get() : { code: curCode, period: 'd', settings: { tools: { dna: false } } });

  function renderTip(hit, pinned) {
    if (!tipEl) return;
    if (!hit) {
      tipEl.hidden = true;
      tipEl.classList.remove('is-pinned');
      return;
    }
    const kindCls = hit.t === 'fbrk' ? 'is-fbrk' : 'is-akill';
    tipEl.className = 'klv2-dna-tip notranslate ' + kindCls + (pinned ? ' is-pinned' : '');
    tipEl.innerHTML = renderEvidenceCardHtml(hit, { pinned });
    tipEl.hidden = false;
    const pw = chrome?.els?.candlePane?.clientWidth || 640;
    const ph = chrome?.els?.candlePane?.clientHeight || 400;
    const tw = tipEl.offsetWidth || 288;
    const th = tipEl.offsetHeight || 190;
    let left = hit.x + 14;
    if (left + tw + 8 > pw) left = hit.x - tw - 14;
    left = Math.max(8, Math.min(left, Math.max(8, pw - tw - 8)));
    let top = hit.y - th - 10;
    if (top < 8) top = Math.min(Math.max(8, hit.y + 18), Math.max(8, ph - th - 8));
    tipEl.style.left = Math.round(left) + 'px';
    tipEl.style.top = Math.round(top) + 'px';
    const closeBtn = tipEl.querySelector('[data-dna-close="1"]');
    if (closeBtn) {
      closeBtn.onclick = (ev) => {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        close();
      };
    }
  }

  function syncActiveVisual() {
    const active = pinnedHit || hoverHit;
    prim.update({ activeKey: active ? active.key : null });
    renderTip(active, Boolean(pinnedHit));
  }

  function close() {
    pinnedHit = null;
    hoverHit = null;
    syncActiveVisual();
  }

  function updatePrim() {
    const active = shouldFetchDnaOverlay(stNow());
    const pts = active ? buildDnaMarkerPoints(markers, lastBars) : [];
    if (!active) {
      pinnedHit = null;
      hoverHit = null;
    } else if (pinnedHit && !pts.some((p) => p.key === pinnedHit.key)) {
      pinnedHit = null;
    }
    prim.update({ enabled: active, palette: doc ? readPalette(doc) : null, points: pts, activeKey: (pinnedHit || hoverHit)?.key || null });
    renderTip(pinnedHit || hoverHit, Boolean(pinnedHit));
    return pts;
  }

  function sync() {
    if (destroyed) return Promise.resolve(null);
    const st = stNow();
    const c = String(st.code || curCode || '').trim().toUpperCase();
    curCode = c;
    if (!shouldFetchDnaOverlay(Object.assign({}, st, { code: c }))) {
      updatePrim();
      return Promise.resolve(null);
    }
    if (fetchedCode === c) {
      updatePrim();
      return Promise.resolve(markers);
    }
    if (!dataCache || typeof dataCache.getDna !== 'function') {
      markers = []; updatePrim(); return Promise.resolve(null);
    }
    const seq = ++fetchSeq;
    return dataCache.getDna(c, { include5m: false, scope: SCOPE }).then((res) => {
      if (destroyed || seq !== fetchSeq) return null;
      const nowSt = stNow();
      if (String(nowSt.code || curCode || '').trim().toUpperCase() !== c || !shouldFetchDnaOverlay(Object.assign({}, nowSt, { code: c }))) {
        updatePrim();
        return null;
      }
      fetchedCode = c;
      markers = (res && res.available && Array.isArray(res.markers)) ? res.markers : [];
      updatePrim();
      return markers;
    }).catch(() => {
      if (!destroyed && seq === fetchSeq) { markers = []; updatePrim(); }
      return null;
    });
  }

  function onStockChange(code) {
    const c = String(code || '').trim().toUpperCase();
    if (c !== curCode) {
      curCode = c;
      fetchedCode = '';
      markers = [];
      close();
    }
    return sync();
  }

  if (store && typeof store.on === 'function') {
    cleanups.push(store.on(['settings', 'period'], () => { sync(); }));
  }

  if (doc && chrome?.els?.candlePane) {
    injectEvidenceCss(doc);
    try { candleChart?.getLcHandle?.()?.candleSeries?.attachPrimitive?.(prim); } catch (e) {}
    tipEl = doc.createElement('div');
    tipEl.className = 'klv2-dna-tip notranslate';
    tipEl.setAttribute('translate', 'no');
    tipEl.hidden = true;
    chrome.els.candlePane.appendChild(tipEl);
  }

  function onCrosshairMove(x, y) {
    if (pinnedHit) return;
    const hit = prim.hitTest(x, y);
    const prevKey = hoverHit ? hoverHit.key : null;
    const nextKey = hit ? hit.key : null;
    hoverHit = hit;
    if (prevKey !== nextKey) {
      syncActiveVisual();
    } else if (hit && tipEl && tipEl.hidden) {
      renderTip(hit, false);
    }
  }

  function onChartClick(x, y) {
    const hit = prim.hitTest(x, y);
    if (hit) {
      if (pinnedHit && pinnedHit.key === hit.key) {
        pinnedHit = null;
      } else {
        pinnedHit = hit;
      }
      hoverHit = hit;
      syncActiveVisual();
      return true;
    }
    if (pinnedHit) {
      pinnedHit = null;
      hoverHit = null;
      syncActiveVisual();
      return true;
    }
    return false;
  }

  return {
    onStockChange,
    onCandleData(bars) { lastBars = Array.isArray(bars) ? bars : []; updatePrim(); },
    onCrosshairMove,
    onChartClick,
    applyTheme() { if (doc) prim.setPalette(readPalette(doc)); },
    close,
    isOpen: () => Boolean(pinnedHit),
    getPrimitive: () => prim,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      fetchSeq += 1;
      close();
      if (dataCache?.abortScope) dataCache.abortScope(SCOPE);
      cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
      try { candleChart?.getLcHandle?.()?.candleSeries?.detachPrimitive?.(prim); } catch (e) {}
      if (tipEl && tipEl.parentNode) tipEl.parentNode.removeChild(tipEl);
      tipEl = null;
    },
  };
}
