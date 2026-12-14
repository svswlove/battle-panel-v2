/**
 * K线 v2 旗舰画布拖线交互引擎（纯 ESM，零裸色值，零 sim 耦合，Node 可单测）。
 * 1. 右键虚拟拖线微调模式（挂单 / 预警）：锁定虚拟线 + 紧凑贴边浮条 + 上下直拖实时调价 + 一键确认。
 * 2. 持仓成本线拖拽止盈止损：右缘克制小胶囊手柄 + 向上拖止盈（--up）/ 向下拖止损（--down）+ 松手极简确认浮卡。
 */

import { formatDeltaPct } from './overlay_lines.js?v=0.9.72';
import { isLinkedPreviewLocked } from './helper_line_drag.js?v=0.9.72';

const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const round2 = (v) => Math.max(0.01, Math.round(Number(v) * 100) / 100);
const clampLot = (n) => { const k = Math.floor(Number(n) || 0); return k >= 100 ? Math.floor(k / 100) * 100 : 0; };
const moneyFmt = (v) => { const n = num(v); if (n == null) return '—'; const a = Math.abs(n); return (n > 0 ? '+' : (n < 0 ? '-' : '')) + '¥' + (a >= 1e4 ? (a / 1e4).toFixed(2) + '万' : Math.round(a).toLocaleString('zh-CN')); };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/** 判定从持仓成本线拖拽的方向与止盈/止损语义（纯函数，Node 可单测）。 */
export function classifyCostDrag(dragPrice, costPrice) {
  const dp = num(dragPrice), cp = num(costPrice);
  if (!(dp > 0) || !(cp > 0)) return { kind: 'none', condType: '', side: '', pct: 0 };
  const pct = ((dp - cp) / cp) * 100;
  if (dp > cp + 0.004) return { kind: 'tp', condType: 'take_profit', side: 'tp', pct };
  if (dp < cp - 0.004) return { kind: 'sl', condType: 'stop_loss', side: 'sl', pct };
  return { kind: 'none', condType: '', side: '', pct: 0 };
}
/** 计算止盈/止损或微调挂单的预计盈亏金额与幅度（纯函数，Node 可单测）。 */
export function computeTpSlMetrics(triggerPrice, costPrice, qty) {
  const tp = num(triggerPrice), cp = num(costPrice), q = Math.max(0, Math.floor(Number(qty) || 0));
  if (!(tp > 0) || !(cp > 0)) return { pct: null, pnl: null, pctText: '', pnlText: '' };
  const pct = ((tp - cp) / cp) * 100, pnl = q > 0 ? (tp - cp) * q : null;
  return { pct, pnl, pctText: (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%', pnlText: pnl != null ? moneyFmt(pnl) : '' };
}
/** 计算右缘贴边交互元素（成本胶囊 / 拖线浮条 / 止盈止损卡）距面板右边缘的像素偏移，避开右侧价格轴（纯函数）。 */
export function computeRightEdgeOffset(paneKey, axisWidth) {
  const aw = num(axisWidth), base = paneKey === 'intraday' ? (aw > 20 ? aw : 56) : (aw > 20 ? aw : 68);
  return Math.max(paneKey === 'intraday' ? 64 : 76, Math.ceil(base) + 10);
}
/** 按比例计算快速仓位股数（全部保留碎股，分数仓位按 100 股一手向下取整，纯函数）。 */
export function computeDragQty(baseQty, ratio, minFallback = 100) {
  const b = Math.max(0, Math.floor(Number(baseQty) || 0)), r = Number(ratio) || 0;
  if (!(b > 0)) return minFallback;
  if (r >= 0.999) return b;
  const raw = clampLot(b * r);
  return raw >= 100 ? raw : Math.min(b, minFallback);
}
/** 停靠在价格线上方或下方且留出 >=18px 空隙，绝不骑线遮挡 K 线与价格线（纯函数，Node 可单测）。 */
export function computeDockTop(lineY, cardH, paneH, gap = 18) {
  const h = Math.max(80, Number(paneH) || 360), ch = Math.max(24, Number(cardH) || 36), g = Math.max(18, Number(gap) || 18);
  if (lineY == null || !Number.isFinite(Number(lineY))) return Math.max(8, Math.min(h - ch - 8, 44));
  const y = Number(lineY), below = Math.round(y + g);
  if (below + ch <= h - 8) return Math.max(8, below);
  const above = Math.round(y - ch - g);
  return above >= 8 ? Math.min(h - ch - 8, above) : Math.max(8, Math.min(h - ch - 8, (h - y >= y) ? below : above));
}
async function postJson(url, body, extraHeaders) {
  const headers = Object.assign({ 'Content-Type': 'application/json' }, extraHeaders || {});
  const res = await fetch(url, { method: 'POST', headers, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data && (data.detail || data.error)) || ('HTTP ' + res.status));
  return data;
}

/** K线 v2 拖线微调、下单抽屉双向联动与成本线拖止盈止损总控（兼容蜡烛图 + 分时图，零遮挡）。 */
export function createOverlayDragController(deps) {
  const d = deps || {}, doc = d.doc || (typeof document !== 'undefined' ? document : null);
  if (!doc) {
    const noop = () => {};
    return {
      startDragAdjust: noop, syncLinkedPreview: noop, clearLinkedPreview: noop, restoreLinkedPreview: () => false,
      hasLinkedPreview: () => false, cancelAll: noop, syncCostHandles: noop, reposition: noop,
      isActive: () => false, hasCostHandle: () => false, setCostHover: noop, beginCostDragFromLine: () => false, destroy: noop,
    };
  }

  let destroyed = false, inReposition = false, costHover = false, activeDragOff = null;
  let adjust = null, tpsl = null, linked = null, costInfo = null;
  const handles = Object.create(null), cleanups = [];
  const clearActiveDrag = () => { if (activeDragOff) { activeDragOff(); activeDragOff = null; } };
  function startDocDrag(onMoveFn, onEndFn) {
    clearActiveDrag();
    const onM = (e) => onMoveFn(e), onU = (e) => { clearActiveDrag(); onEndFn(e); };
    doc.addEventListener('pointermove', onM, true); doc.addEventListener('pointerup', onU, true); doc.addEventListener('pointercancel', onU, true);
    activeDragOff = () => { doc.removeEventListener('pointermove', onM, true); doc.removeEventListener('pointerup', onU, true); doc.removeEventListener('pointercancel', onU, true); };
  }

  const getPaneInfo = (paneKey) => (paneKey === 'intraday' && d.intradayPane && d.intradayChart ? { key: 'intraday', el: d.intradayPane, chart: d.intradayChart } : { key: 'candle', el: d.candlePane, chart: d.candleChart });
  const paneHeight = (el, chart) => ((chart && typeof chart.getMainPaneHeight === 'function' ? num(chart.getMainPaneHeight()) : null) || (el ? (el.clientHeight || 360) : 360));
  const priceFromClientY = (paneEl, chart, clientY) => {
    if (!paneEl || !chart || typeof chart.priceAtY !== 'function') return null;
    const r = paneEl.getBoundingClientRect(), h = paneHeight(paneEl, chart);
    const p = chart.priceAtY(Math.max(8, Math.min(Math.max(24, h - 8), clientY - r.top)));
    return (p != null && Number.isFinite(Number(p)) && Number(p) > 0) ? round2(p) : null;
  };
  const yOf = (chart, price) => { if (!chart || typeof chart.yOfPrice !== 'function' || !(price > 0)) return null; const y = chart.yOfPrice(price); return (y != null && Number.isFinite(Number(y))) ? Number(y) : null; };
  const lastPrice = () => { const p = num(d.getLastPrice?.()); return p > 0 ? p : null; };
  const availCash = () => { const c = num(d.getAvailCash?.()); return c > 0 ? c : 0; };
  const currentCode = () => String(d.getState?.()?.code || '').trim().toUpperCase();
  const currentName = () => String(d.getState?.()?.name || '');

  const orderHeaders = () => (typeof d.getOrderHeaders === 'function' ? (d.getOrderHeaders() || {}) : {});
  const rightOffOf = (paneKey, chart) => computeRightEdgeOffset(paneKey, chart?.getRightAxisWidth?.());
  const placeStrip = (el, paneKey, paneEl, chart, price, toneCls, dragging, clampEdge = false) => {
    if (!el) return null;
    const rawY = yOf(chart, price), h = paneHeight(paneEl, chart), rOff = rightOffOf(paneKey, chart);
    const axisW = num(chart?.getRightAxisWidth?.()) || (paneKey === 'intraday' ? 56 : 68);
    const y = (rawY != null && clampEdge) ? Math.max(8, Math.min(Math.max(8, h - 8), rawY)) : rawY;
    el.className = 'klv2-drag-strip' + (toneCls ? ' ' + toneCls : '') + (dragging ? ' is-dragging' : '');
    el.hidden = y == null || (!clampEdge && (y < 4 || y > h - 4));
    el.style.right = Math.max(0, Math.ceil(axisW)) + 'px';
    if (y != null) el.style.top = Math.round(y) + 'px';
    return { y, h, rOff };
  };
  const submitCond = async (code, type, triggerPrice, qty, cp, note) => {
    const m = cp > 0 ? computeTpSlMetrics(triggerPrice, cp, qty) : { pnl: null, pct: null };
    if (typeof d.onSubmitCondOrder === 'function') {
      const res = await d.onSubmitCondOrder({ code, name: currentName(), type, trigger_price: triggerPrice, qty, cost_price: cp || null, est_pnl: m.pnl, est_pct: m.pct });
      return !(res === false || (res && res.ok === false));
    }
    await postJson('/api/condition/add', { code, name: currentName(), type, qty, trigger_price: triggerPrice, order_type: 'market', confirm_count: 1, note }, orderHeaders());
    return true;
  };
  const isFrozenEl = (el, hovered) => {
    if (!el) return false;
    if (hovered) return true;
    try { if (typeof el.matches === 'function' && el.matches(':hover')) return true; } catch (e) {}
    const ae = doc.activeElement;
    return !!(ae && typeof el.contains === 'function' && el.contains(ae) && /^(INPUT|TEXTAREA|SELECT)$/i.test(ae.tagName || ''));
  };

  // ================================================================ 0. 标准 K 线预览线双向直拖（零浮卡遮挡）
  function clearLinkedPreview(notifyClear) {
    if (!linked) return;
    if (linked.dragging) clearActiveDrag();
    Object.values(linked.strips).forEach((el) => { try { el.remove(); } catch (e) {} });
    linked = null;
    if (notifyClear) d.onClearPreview?.();
  }
  function positionLinkedStrips() {
    if (!linked) return;
    if (isLinkedPreviewLocked(d.getState?.(), linked.side)) {
      if (linked.dragging) { clearActiveDrag(); linked.dragging = false; }
      Object.values(linked.strips).forEach((el) => { if (el) el.hidden = true; });
      return;
    }
    const tone = (linked.side === 'buy' || linked.side === 'tp') ? 'is-up' : ((linked.side === 'sell' || linked.side === 'sl') ? 'is-down' : '');
    ['candle', 'intraday'].forEach((k) => {
      const info = getPaneInfo(k);
      let strip = linked.strips[k];
      if (!info.el || !info.chart || info.el.hidden || (linked.paneKey && linked.paneKey !== k)) { if (strip) strip.hidden = true; return; }
      if (!strip) {
        strip = doc.createElement('div');
        strip.title = '按住上下拖动调价（与右侧下单框双向联动 · Esc 取消）';
        strip.onpointerdown = (ev) => {
          if (ev.button !== 0 || !linked) return;
          ev.preventDefault(); ev.stopPropagation();
          linked.dragging = true; strip.classList.add('is-dragging');
          startDocDrag((me) => {
            if (!linked || !linked.dragging) return;
            const np = priceFromClientY(info.el, info.chart, me.clientY);
            if (np == null || np === linked.price) return;
            linked.price = np;
            const lp = lastPrice(), dt = lp ? formatDeltaPct(np, lp) : '';
            linked.label = `${linked.prefix} ${np.toFixed(2)}${dt ? ' ' + dt : ''}`;
            d.onPreviewLine?.(np, linked.side, linked.label);
            positionLinkedStrips();
            d.onLinkedPriceChange?.(np, linked.side);
          }, () => { if (!linked) return; linked.dragging = false; positionLinkedStrips(); });
        };
        info.el.appendChild(strip); linked.strips[k] = strip;
      }
      placeStrip(strip, k, info.el, info.chart, linked.price, tone, linked.dragging, true);
    });
  }
  function syncLinkedPreview(info) {
    if (!info || !(num(info.price) > 0)) { clearLinkedPreview(false); return; }
    if (adjust || tpsl) return;
    const side = String(info.side || 'buy').toLowerCase(), rawLbl = String(info.label || '').trim();
    const prefix = rawLbl ? rawLbl.split(/\s+/)[0] : (side === 'sell' ? '卖出' : (side === 'buy' ? '买入' : (side === 'tp' ? '止盈' : (side === 'sl' ? '止损' : '条件'))));
    if (!linked) linked = { price: round2(info.price), side, prefix, label: rawLbl, paneKey: info.paneKey || '', dragging: false, strips: Object.create(null) };
    else Object.assign(linked, { price: round2(info.price), side, prefix, label: rawLbl, paneKey: info.paneKey || '' });
    positionLinkedStrips();
  }
  function restoreLinkedPreview() {
    if (!linked) return false;
    d.onPreviewLine?.(linked.price, linked.side, linked.label); positionLinkedStrips(); return true;
  }

  // ================================================================ 1. 在线拖线微调（挂单 / 条件单 / 预警）
  function closeAdjust() {
    if (!adjust) return;
    if (adjust.dragging) clearActiveDrag();
    adjust.stripEl?.remove?.(); adjust.barEl?.remove?.();
    adjust = null; d.onClearPreview?.();
  }
  function positionAdjustDom(freezeBar) {
    if (!adjust) return;
    const { mode, side, condType, paneKey, paneEl, chart, price } = adjust;
    const tone = mode === 'order' ? (side === 'sell' ? 'is-down' : 'is-up') : (mode === 'cond' ? (/take_profit|breakout_buy|rebound_buy/.test(condType || '') ? 'is-up' : 'is-down') : '');
    const { y, h, rOff } = placeStrip(adjust.stripEl, paneKey, paneEl, chart, price, tone, adjust.dragging) || { y: yOf(chart, price), h: paneHeight(paneEl, chart), rOff: rightOffOf(paneKey, chart) };
    if (!adjust.barEl) return;
    if (adjust.dragging) { adjust.barEl.hidden = true; return; }
    adjust.barEl.hidden = false;
    if (!freezeBar) {
      adjust.barEl.style.right = rOff + 'px';
      adjust.barEl.style.top = computeDockTop(y, adjust.barEl.offsetHeight || 34, h, 18) + 'px';
    }
  }

  function syncAdjustVisual() {
    if (!adjust) return;
    const { mode, price, side, alertDir, condType } = adjust;
    const lp = lastPrice(), dt = lp ? formatDeltaPct(price, lp) : '';
    const isOrder = mode === 'order', isCond = mode === 'cond';
    const isTpCond = /take_profit|breakout_buy|rebound_buy/.test(condType || '');
    const previewSide = isOrder ? side : (isCond ? (isTpCond ? 'tp' : 'sl') : 'alert');
    const pfx = isOrder ? (side === 'sell' ? '微调卖' : '微调买')
      : (isCond ? (condType === 'take_profit' ? '微调止盈' : (condType === 'stop_loss' ? '微调止损' : '微调条件'))
        : (alertDir === 'PRICE_ABOVE' ? '微调突破' : '微调跌破'));
    d.onPreviewLine?.(price, previewSide, `${pfx} ${price.toFixed(2)}${dt ? ' ' + dt : ''}`);
    positionAdjustDom(false);
    if (!adjust.barEl) return;
    adjust.barEl.className = 'klv2-drag-bar ' + (isOrder ? (side === 'sell' ? 'is-down' : 'is-up') : (isCond ? (isTpCond ? 'is-up' : 'is-down') : 'is-warn'));
    const pxEl = adjust.barEl.querySelector('[data-da="px"]');
    if (pxEl) pxEl.textContent = '¥' + price.toFixed(2);
    const dtEl = adjust.barEl.querySelector('[data-da="dt"]');
    if (dtEl) { dtEl.textContent = dt || '—'; dtEl.className = 'klv2-drag-delta' + (lp ? (price >= lp ? ' is-up' : ' is-down') : ''); }
    const pnlEl = adjust.barEl.querySelector('[data-da="pnl"]');
    if (pnlEl && (isOrder || isCond)) {
      const cp = costInfo?.price, isSell = isOrder ? side === 'sell' : !/buy/.test(condType || '');
      if (isSell && cp > 0) {
        const m = computeTpSlMetrics(price, cp, adjust.qty);
        pnlEl.textContent = m.pnlText ? `估盈 ${m.pnlText}` : '';
        pnlEl.className = 'klv2-drag-delta ' + (m.pct >= 0 ? 'is-up' : 'is-down');
      } else {
        const est = price * adjust.qty;
        pnlEl.textContent = est > 0 ? `约 ¥${Math.round(est).toLocaleString('zh-CN')}` : '';
        pnlEl.className = 'klv2-drag-delta';
      }
    }
  }

  function renderAdjustBar(bindDragFn) {
    if (!adjust || !adjust.barEl) return;
    if (adjust.mode === 'order') {
      const isBuy = adjust.side === 'buy';
      adjust.barEl.innerHTML = `<span class="klv2-drag-grip" data-da="grip" title="上下拖动微调价格">↕ 拖价</span>`
        + `<span class="klv2-drag-px" data-da="px">¥${adjust.price.toFixed(2)}</span><span class="klv2-drag-delta" data-da="dt"></span>`
        + `<button type="button" class="klv2-drag-btn${isBuy ? ' is-buy' : ''}" data-da="side" data-v="buy">买</button>`
        + `<button type="button" class="klv2-drag-btn${!isBuy ? ' is-sell' : ''}" data-da="side" data-v="sell">卖</button>`
        + `<button type="button" class="klv2-drag-btn" data-da="rq" data-r="1">全仓</button><button type="button" class="klv2-drag-btn" data-da="rq" data-r="0.5">1/2</button>`
        + `<input type="number" class="klv2-drag-in" data-da="qty" step="100" min="100" value="${adjust.qty}" aria-label="委托数量">`
        + `<span class="klv2-drag-delta" data-da="pnl"></span>`
        + `<button type="button" class="klv2-drag-btn ${isBuy ? 'is-buy' : 'is-sell'}" data-da="ok">确认${isBuy ? '买入' : '卖出'}</button>`
        + `<button type="button" class="klv2-drag-btn" data-da="cancel">取消</button>`;
    } else if (adjust.mode === 'cond') {
      const isTp = /take_profit|breakout_buy|rebound_buy/.test(adjust.condType || '');
      const lbl = adjust.condType === 'take_profit' ? '止盈' : (adjust.condType === 'stop_loss' ? '止损' : '条件');
      adjust.barEl.innerHTML = `<span class="klv2-drag-grip" data-da="grip" title="上下拖动微调触发价">↕ 拖${lbl}</span>`
        + `<span class="klv2-drag-px" data-da="px">¥${adjust.price.toFixed(2)}</span><span class="klv2-drag-delta" data-da="dt"></span>`
        + `<button type="button" class="klv2-drag-btn" data-da="rq" data-r="1">全仓</button><button type="button" class="klv2-drag-btn" data-da="rq" data-r="0.5">1/2</button>`
        + `<input type="number" class="klv2-drag-in" data-da="qty" step="100" min="100" value="${adjust.qty}" aria-label="条件单数量">`
        + `<span class="klv2-drag-delta" data-da="pnl"></span>`
        + `<button type="button" class="klv2-drag-btn ${isTp ? 'is-buy' : 'is-sell'}" data-da="ok">确认${lbl}单</button>`
        + `<button type="button" class="klv2-drag-btn" data-da="cancel">取消</button>`;
    } else {
      const isAbove = adjust.alertDir === 'PRICE_ABOVE';
      adjust.barEl.innerHTML = `<span class="klv2-drag-grip" data-da="grip" title="上下拖动微调预警价">↕ 拖预警</span>`
        + `<span class="klv2-drag-px" data-da="px">¥${adjust.price.toFixed(2)}</span><span class="klv2-drag-delta" data-da="dt"></span>`
        + `<button type="button" class="klv2-drag-btn${isAbove ? ' is-on' : ''}" data-da="adir" data-v="PRICE_ABOVE">突破 ≥</button>`
        + `<button type="button" class="klv2-drag-btn${!isAbove ? ' is-on' : ''}" data-da="adir" data-v="PRICE_BELOW">跌破 ≤</button>`
        + `<button type="button" class="klv2-drag-btn is-warn" data-da="ok">确认预警</button>`
        + `<button type="button" class="klv2-drag-btn" data-da="cancel">取消</button>`;
    }
    syncAdjustVisual();
    const grip = adjust.barEl.querySelector('[data-da="grip"]');
    if (grip && typeof bindDragFn === 'function') bindDragFn(grip);
  }

  async function commitAdjust() {
    if (!adjust) return;
    const cur = adjust, code = currentCode();
    if (!code) return d.onToast?.('未选择标的', 'warn');
    try {
      const qty = Math.max(100, Math.floor(Number(cur.qty) || 100));
      if (cur.mode === 'order') {
        if (typeof d.onSubmitOrder === 'function') {
          const res = await d.onSubmitOrder({ code, name: currentName(), side: cur.side, price: cur.price, qty, order_type: 'limit' });
          if (res === false || (res && res.ok === false)) return;
        } else await postJson('/api/order/place', { code, name: currentName(), side: cur.side, qty, price: cur.price, order_type: 'limit', note: 'kline_drag' }, orderHeaders());
        d.onToast?.(`已挂${cur.side === 'sell' ? '卖单' : '买单'} ¥${cur.price.toFixed(2)} × ${qty}股`, 'ok');
        closeAdjust(); d.onOrderSubmitted?.();
      } else if (cur.mode === 'cond') {
        if (!(await submitCond(code, cur.condType, cur.price, qty, costInfo?.price || null, 'kline_drag'))) return;
        d.onToast?.(`已设条件单 ¥${cur.price.toFixed(2)} × ${qty}股`, 'ok');
        closeAdjust(); d.onOrderSubmitted?.();
      } else {
        if (typeof d.onSubmitAlert === 'function') {
          const res = await d.onSubmitAlert({ code, name: currentName(), type: cur.alertDir, value: cur.price });
          if (res === false || (res && res.ok === false)) return;
        } else if (typeof d.onAddAlert === 'function') await d.onAddAlert(cur.alertDir, { value: cur.price });
        else await postJson('/api/p/alert/alert/write', { action: 'add', code, name: currentName(), type: cur.alertDir, value: cur.price, source: 'kline', window: '09:35-14:55' });
        closeAdjust();
      }
    } catch (e) {
      d.onToast?.((cur.mode === 'order' ? '挂单失败：' : (cur.mode === 'cond' ? '条件单提交失败：' : '设预警失败：')) + (e?.message || e), 'err');
    }
  }

  function startDragAdjust(opts) {
    const o = opts || {}; d.onBeforeOpen?.(); cancelAll();
    const p = num(o.price) || lastPrice(); if (!(p > 0)) return d.onToast?.('请先指向有效价格', 'warn');
    const info = getPaneInfo(o.pane); if (!info.el) return;
    const lp = lastPrice(), mode = o.mode === 'alert' ? 'alert' : (o.mode === 'cond' ? 'cond' : 'order');
    const condType = o.condType || ((lp && p > lp) ? 'take_profit' : 'stop_loss');
    const isSellInit = o.side === 'sell' || (mode === 'cond' && !/buy/.test(condType));
    const defaultQty = (isSellInit && costInfo?.availableQty > 0) ? costInfo.availableQty : (isSellInit && costInfo?.qty > 0 ? costInfo.qty : 100);
    const stripEl = doc.createElement('div'), barEl = doc.createElement('div');
    stripEl.className = 'klv2-drag-strip'; stripEl.title = '上下拖动微调价格（Esc 取消）'; barEl.className = 'klv2-drag-bar';
    info.el.append(stripEl, barEl);
    adjust = { mode, condType, paneKey: info.key, paneEl: info.el, chart: info.chart, price: round2(p), side: o.side === 'sell' ? 'sell' : 'buy', alertDir: o.alertDir || ((lp && p < lp) ? 'PRICE_BELOW' : 'PRICE_ABOVE'), dirPinned: false, qty: defaultQty, stripEl, barEl, dragging: false, hovered: false };
    const bindDrag = (el) => {
      el.onpointerdown = (ev) => {
        if (ev.button !== 0 || !adjust) return;
        ev.preventDefault(); ev.stopPropagation();
        adjust.dragging = true; adjust.stripEl.classList.add('is-dragging');
        if (adjust.barEl) adjust.barEl.hidden = true;
        startDocDrag((me) => {
          if (!adjust || !adjust.dragging) return;
          const np = priceFromClientY(adjust.paneEl, adjust.chart, me.clientY);
          if (np == null || np === adjust.price) return;
          adjust.price = np;
          if (adjust.mode === 'alert' && !adjust.dirPinned) { const lp2 = lastPrice(); if (lp2) { const nd = np < lp2 ? 'PRICE_BELOW' : 'PRICE_ABOVE'; if (nd !== adjust.alertDir) { adjust.alertDir = nd; renderAdjustBar(bindDrag); return; } } }
          syncAdjustVisual();
        }, () => { if (!adjust) return; adjust.dragging = false; adjust.stripEl.classList.remove('is-dragging'); if (adjust.barEl) adjust.barEl.hidden = false; positionAdjustDom(false); });
      };
    };
    bindDrag(stripEl);
    barEl.onpointerenter = () => { if (adjust) adjust.hovered = true; };
    barEl.onpointerleave = () => { if (adjust) adjust.hovered = false; };
    barEl.onclick = (ev) => {
      if (!adjust) return;
      const btn = ev.target?.closest?.('[data-da]'); if (!btn) return;
      ev.stopPropagation();
      const act = btn.dataset.da;
      if (act === 'side') { adjust.side = btn.dataset.v === 'sell' ? 'sell' : 'buy'; if (adjust.side === 'sell' && costInfo?.availableQty > 0) adjust.qty = costInfo.availableQty; renderAdjustBar(bindDrag); }
      else if (act === 'adir') { adjust.alertDir = btn.dataset.v === 'PRICE_BELOW' ? 'PRICE_BELOW' : 'PRICE_ABOVE'; adjust.dirPinned = true; renderAdjustBar(bindDrag); }
      else if (act === 'rq') {
        const r = Number(btn.dataset.r) || 1, isSell = adjust.mode === 'cond' ? !/buy/.test(adjust.condType || '') : adjust.side === 'sell';
        if (isSell) adjust.qty = computeDragQty(costInfo?.availableQty || costInfo?.qty || 100, r, 100);
        else { const maxBuy = availCash() > 0 && adjust.price > 0 ? clampLot(availCash() / adjust.price) : 0; adjust.qty = maxBuy >= 100 ? computeDragQty(maxBuy, r, 100) : Math.max(100, Math.round(1000 * r / 100) * 100); }
        const qIn = barEl.querySelector('[data-da="qty"]'); if (qIn) qIn.value = String(adjust.qty);
        syncAdjustVisual();
      } else if (act === 'ok') commitAdjust();
      else if (act === 'cancel') closeAdjust();
    };
    barEl.oninput = (ev) => { if (adjust && ev.target?.dataset?.da === 'qty') { adjust.qty = Math.max(100, Math.floor(Number(ev.target.value) || 100)); syncAdjustVisual(); } };
    renderAdjustBar(bindDrag);
  }

  // ================================================================ 2. 成本线拖拽止盈止损
  function closeTpSl() {
    if (!tpsl) return;
    if (tpsl.dragging) clearActiveDrag();
    tpsl.stripEl?.remove?.(); tpsl.cardEl?.remove?.();
    tpsl = null;
    Object.values(handles).forEach((h) => h.el.classList.remove('is-drag', 'is-tp', 'is-sl'));
    d.onClearPreview?.();
  }
  const positionTpSlStrip = () => { if (tpsl?.stripEl) placeStrip(tpsl.stripEl, tpsl.paneKey, tpsl.paneEl, tpsl.chart, tpsl.price, tpsl.kind === 'tp' ? 'is-up' : 'is-down', tpsl.dragging); };

  function updateTpSlPreview() {
    if (!tpsl) return;
    const isTp = tpsl.kind === 'tp', m = computeTpSlMetrics(tpsl.price, tpsl.costPrice, tpsl.qty);
    d.onPreviewLine?.(tpsl.price, isTp ? 'tp' : 'sl', `${isTp ? '止盈' : '止损'} ${tpsl.price.toFixed(2)} ${m.pctText}${m.pnlText ? ' ' + m.pnlText : ''}`);
  }

  function openTpSlCard() {
    if (!tpsl || !tpsl.paneEl) return;
    if (tpsl.stripEl) tpsl.stripEl.remove();
    if (tpsl.cardEl) tpsl.cardEl.remove();
    const strip = doc.createElement('div');
    strip.className = 'klv2-drag-strip'; strip.title = '按住上下拖动微调止盈/止损价（零遮挡 · Esc 取消）';
    const card = doc.createElement('div');
    card.className = 'klv2-tpsl-card ' + (tpsl.kind === 'tp' ? 'is-tp' : 'is-sl');
    tpsl.stripEl = strip; tpsl.cardEl = card; tpsl.hovered = false;
    card.onpointerenter = () => { if (tpsl) tpsl.hovered = true; };
    card.onpointerleave = () => { if (tpsl) tpsl.hovered = false; };
    tpsl.paneEl.append(strip, card);

    const paintCard = () => {
      if (!tpsl) return;
      const tpNow = tpsl.kind === 'tp', m = computeTpSlMetrics(tpsl.price, tpsl.costPrice, tpsl.qty);
      const cls = tpNow ? 'is-up' : 'is-down', base = tpsl.availQty || tpsl.qty || 100;
      const chip = (r, lb) => `<button type="button" class="klv2-drag-btn${tpsl.qty === computeDragQty(base, r, 100) ? ' is-on' : ''}" data-ts="rq" data-r="${r}">${lb}</button>`;
      card.className = 'klv2-tpsl-card ' + (tpNow ? 'is-tp' : 'is-sl');
      card.innerHTML = `<div class="klv2-tpsl-hd"><span class="${cls}">${tpNow ? '▲ 设止盈卖出' : '▼ 设止损卖出'}</span><span>成本 ¥${tpsl.costPrice.toFixed(2)}</span></div>`
        + `<div class="klv2-tpsl-row"><span class="klv2-drag-delta">触发价</span><button type="button" class="klv2-drag-btn" data-ts="step" data-d="-0.01">−</button>`
        + `<input type="number" class="klv2-drag-in" data-ts="px" step="0.01" value="${tpsl.price.toFixed(2)}" aria-label="触发价"><button type="button" class="klv2-drag-btn" data-ts="step" data-d="0.01">+</button></div>`
        + `<div class="klv2-tpsl-row"><span class="klv2-drag-delta">数量</span>${chip(1, '全部')}${chip(0.5, '1/2')}${chip(1 / 3, '1/3')}<input type="number" class="klv2-drag-in" data-ts="qty" step="100" min="100" value="${tpsl.qty}" style="width:58px" aria-label="卖出股数"></div>`
        + `<div class="klv2-tpsl-pnl"><span>${tpNow ? '预计盈利' : '预计亏损'}</span><b class="${cls}">${esc(m.pnlText || '—')} (${esc(m.pctText)})</b></div>`
        + `<div class="klv2-tpsl-ft"><button type="button" class="klv2-drag-btn" data-ts="cancel">取消</button><button type="button" class="klv2-drag-btn ${tpNow ? 'is-buy' : 'is-sell'}" data-ts="ok">确认设${tpNow ? '止盈' : '止损'}</button></div>`;
      positionTpSlStrip(); positionTpSlCard(); updateTpSlPreview();
    };
    strip.onpointerdown = (ev) => {
      if (ev.button !== 0 || !tpsl) return;
      ev.preventDefault(); ev.stopPropagation();
      tpsl.dragging = true; if (tpsl.cardEl) tpsl.cardEl.hidden = true;
      positionTpSlStrip();
      startDocDrag((me) => {
        if (!tpsl || !tpsl.dragging) return;
        const np = priceFromClientY(tpsl.paneEl, tpsl.chart, me.clientY);
        if (np == null || np === tpsl.price) return;
        tpsl.price = np;
        const cl = classifyCostDrag(np, tpsl.costPrice);
        if (cl.kind !== 'none') tpsl.kind = cl.kind;
        updateTpSlPreview(); positionTpSlStrip();
      }, () => {
        if (!tpsl) return;
        tpsl.dragging = false; if (tpsl.cardEl) tpsl.cardEl.hidden = false;
        paintCard();
      });
    };

    card.onclick = async (ev) => {
      if (!tpsl) return;
      const btn = ev.target?.closest?.('[data-ts]'); if (!btn) return;
      ev.stopPropagation();
      const act = btn.dataset.ts;
      if (act === 'cancel') return closeTpSl();
      if (act === 'step') {
        const np = round2(tpsl.price + (Number(btn.dataset.d) || 0)), cl = classifyCostDrag(np, tpsl.costPrice);
        tpsl.price = np; if (cl.kind !== 'none') tpsl.kind = cl.kind;
        return paintCard();
      }
      if (act === 'rq') { tpsl.qty = computeDragQty(tpsl.availQty || tpsl.qty || 100, Number(btn.dataset.r) || 1, 100); return paintCard(); }
      if (act === 'ok') {
        const cur = tpsl, code = currentCode();
        if (!code) return d.onToast?.('未选择标的', 'warn');
        try {
          if (!(await submitCond(code, cur.kind === 'tp' ? 'take_profit' : 'stop_loss', cur.price, cur.qty, cur.costPrice, 'kline_cost_drag'))) return;
          d.onToast?.(`已设${cur.kind === 'tp' ? '止盈' : '止损'}单 ¥${cur.price.toFixed(2)} × ${cur.qty}股`, 'ok');
          closeTpSl(); d.onOrderSubmitted?.();
        } catch (e) { d.onToast?.('条件单提交失败：' + (e?.message || e), 'err'); }
      }
    };
    card.oninput = (ev) => {
      if (!tpsl) return;
      const k = ev.target?.dataset?.ts;
      if (k === 'qty') { tpsl.qty = Math.max(100, Math.floor(Number(ev.target.value) || 100)); paintCard(); }
      else if (k === 'px') {
        const np = num(ev.target.value);
        if (np > 0) {
          tpsl.price = round2(np);
          const cl = classifyCostDrag(tpsl.price, tpsl.costPrice); if (cl.kind !== 'none') tpsl.kind = cl.kind;
          updateTpSlPreview(); positionTpSlStrip();
          const pnlB = card.querySelector('.klv2-tpsl-pnl b'), m = computeTpSlMetrics(tpsl.price, tpsl.costPrice, tpsl.qty);
          if (pnlB) pnlB.textContent = `${m.pnlText || '—'} (${m.pctText})`;
        }
      }
    };
    paintCard();
  }

  function startCostDrag(paneKey, ev) {
    if (!costInfo || !(costInfo.price > 0) || (typeof d.isCostLocked === 'function' && d.isCostLocked())) return false;
    closeAdjust(); closeTpSl(); clearLinkedPreview(false);
    const info = getPaneInfo(paneKey); if (!info.el) return false;
    const h = handles[paneKey], startY = ev.clientY;
    const baseQty = costInfo.availableQty > 0 ? costInfo.availableQty : (costInfo.qty > 0 ? costInfo.qty : 100);
    let moved = false;
    tpsl = { paneKey, paneEl: info.el, chart: info.chart, costPrice: round2(costInfo.price), price: round2(costInfo.price), kind: 'tp', qty: baseQty, availQty: baseQty, dragging: true, cardEl: null, stripEl: null };
    if (h) h.el.classList.add('is-drag');
    startDocDrag((me) => {
      if (!tpsl || !tpsl.dragging) return;
      if (!moved && Math.abs(me.clientY - startY) < 4) return;
      moved = true;
      const np = priceFromClientY(tpsl.paneEl, tpsl.chart, me.clientY); if (np == null) return;
      const cl = classifyCostDrag(np, tpsl.costPrice); tpsl.price = np;
      if (cl.kind === 'none') { d.onClearPreview?.(); if (h) h.el.classList.remove('is-tp', 'is-sl'); return; }
      tpsl.kind = cl.kind;
      if (h) { h.el.classList.toggle('is-tp', cl.kind === 'tp'); h.el.classList.toggle('is-sl', cl.kind === 'sl'); }
      updateTpSlPreview();
    }, () => {
      if (h) h.el.classList.remove('is-drag', 'is-tp', 'is-sl');
      if (!tpsl) return;
      tpsl.dragging = false;
      const cl = classifyCostDrag(tpsl.price, tpsl.costPrice);
      if (!moved || cl.kind === 'none') { closeTpSl(); return; }
      tpsl.kind = cl.kind; openTpSlCard();
    });
    return true;
  }

  function ensureCostHandle(paneKey) {
    if (handles[paneKey]) return handles[paneKey];
    const info = getPaneInfo(paneKey); if (!info.el) return null;
    const el = doc.createElement('button');
    el.type = 'button'; el.className = 'klv2-cost-handle'; el.hidden = true; el.title = '按住向上拖设止盈 · 向下拖设止损 · 右键标签可锁定';
    el.innerHTML = '<span class="klv2-ch-lbl">成本 —</span><span class="klv2-ch-hint">▲拖止盈 · ▼拖止损</span>';
    el.addEventListener('pointerenter', () => setCostHover(true));
    el.addEventListener('pointerleave', () => { if (!tpsl?.dragging) setCostHover(false); });
    el.addEventListener('pointerdown', (ev) => { if (ev.button !== 0) return; ev.preventDefault(); ev.stopPropagation(); startCostDrag(paneKey, ev); });
    el.addEventListener('contextmenu', (ev) => { ev.preventDefault(); ev.stopPropagation(); if (costInfo) d.onCostTagContextMenu?.(ev, paneKey, costInfo); });
    info.el.appendChild(el);
    handles[paneKey] = { el, paneEl: info.el, chart: info.chart };
    return handles[paneKey];
  }

  function setCostHover(on) {
    const next = !!on; if (costHover === next) return;
    costHover = next;
    Object.values(handles).forEach((h) => h.el.classList.toggle('is-hover', costHover));
    d.onCostHoverChange?.(costHover);
  }

  function positionTpSlCard() {
    if (!tpsl || !tpsl.cardEl) return;
    if (tpsl.dragging) { tpsl.cardEl.hidden = true; return; }
    tpsl.cardEl.hidden = false;
    const y = yOf(tpsl.chart, tpsl.price), h = paneHeight(tpsl.paneEl, tpsl.chart), ch = tpsl.cardEl.offsetHeight || 152;
    tpsl.cardEl.style.right = rightOffOf(tpsl.paneKey, tpsl.chart) + 'px';
    tpsl.cardEl.style.top = computeDockTop(y, ch, h, 18) + 'px';
  }

  function syncCostHandles(info, visible) {
    costInfo = (visible && info && num(info.price) > 0)
      ? { price: round2(info.price), qty: Math.max(0, Math.floor(Number(info.qty) || 0)), availableQty: Math.max(0, Math.floor(Number(info.availableQty ?? info.qty) || 0)), label: info.label || '' } : null;
    ['candle', 'intraday'].forEach((k) => {
      const h = ensureCostHandle(k); if (!h) return;
      if (!costInfo || h.paneEl.hidden) { h.el.hidden = true; return; }
      const y = yOf(h.chart, costInfo.price), maxH = paneHeight(h.paneEl, h.chart);
      if (y == null || y < 14 || y > maxH - 14) { h.el.hidden = true; return; }
      const lbl = h.el.querySelector('.klv2-ch-lbl');
      if (lbl) lbl.textContent = (costInfo.label || '成本') + ' ' + costInfo.price.toFixed(2);
      h.el.style.right = rightOffOf(k, h.chart) + 'px'; h.el.style.top = Math.round(y) + 'px'; h.el.hidden = false;
    });
  }

  function reposition() {
    if (destroyed || inReposition) return;
    inReposition = true;
    try {
      if (costInfo) syncCostHandles(costInfo, true);
      if (adjust) positionAdjustDom(isFrozenEl(adjust.barEl, adjust.hovered));
      if (tpsl) { positionTpSlStrip(); if (tpsl.cardEl && !tpsl.dragging && !isFrozenEl(tpsl.cardEl, tpsl.hovered)) positionTpSlCard(); }
      if (linked) positionLinkedStrips();
    } finally { inReposition = false; }
  }

  function cancelAll() { closeAdjust(); closeTpSl(); clearLinkedPreview(true); }
  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
  const isElHidden = (el) => !!(el && (el.isConnected === false || el.hidden || el.style?.display === 'none' || el.closest?.('[hidden]') || (typeof el.getClientRects === 'function' && el.getClientRects().length === 0 && (Object.prototype.hasOwnProperty.call(el, 'getClientRects') || !doc?.body || typeof doc.body.getClientRects !== 'function' || doc.body.getClientRects().length > 0))));
  const activePaneEl = () => adjust?.paneEl || tpsl?.paneEl || (linked && Object.values(linked.strips).find((s) => s && !s.hidden)?.parentNode) || (d.candlePane && !d.candlePane.hidden ? d.candlePane : d.intradayPane) || d.candlePane;
  const onKey = (ev) => {
    if (ev.key !== 'Escape' || !(adjust || tpsl || linked)) return;
    if ((typeof d.isActive === 'function' && !d.isActive()) || (d.embedded && win?.__v2Overlay?.top?.()) || isElHidden(activePaneEl())) return;
    ev.preventDefault(); ev.stopPropagation(); cancelAll();
  };
  doc.addEventListener('keydown', onKey, true);
  cleanups.push(() => doc.removeEventListener('keydown', onKey, true));

  function destroy() {
    if (destroyed) return;
    destroyed = true; clearActiveDrag(); cancelAll();
    cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
    Object.keys(handles).forEach((k) => { try { handles[k].el.remove(); } catch (e) {} delete handles[k]; });
  }
  return {
    startDragAdjust, syncLinkedPreview, clearLinkedPreview, restoreLinkedPreview,
    hasLinkedPreview: () => !!linked, cancelAll, syncCostHandles, reposition, setCostHover,
    beginCostDragFromLine: (paneKey, ev) => startCostDrag(paneKey, ev),
    isActive: () => !!(adjust || tpsl || linked?.dragging),
    hasCostHandle: () => !!(costInfo && Object.values(handles).some((h) => !h.el.hidden)),
    destroy,
  };
}
