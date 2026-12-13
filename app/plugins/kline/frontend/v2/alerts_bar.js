/**
 * K线 v2 顶栏预警微胶囊、价格预警线显隐开关与均线预警 LC Primitive（纯 ESM，零裸色值，Node 可导入）。
 * 不新增后端路由；直接消费 overlays.js 拉取的预警列表并在 K 线图上实时呈现与控制。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { calcMA } from './indicators_calc.js?v=0.9.72';
import { applyAuxLock, isHelperLineLocked, readAuxLock, toggleAuxBucketLock, toggleSingleLineLock } from './helper_line_drag.js?v=0.9.72';

const STYLE_ID = 'klv2-alerts-css';
const POP_CLS = 'klv2-alert-pop';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const fmtPx = (v) => { const n = num(v); return n != null && n > 0 ? n.toFixed(2) : '—'; };
const fmtDist = (v) => { const n = num(v); return n == null ? '' : ((n >= 0 ? '+' : '') + n.toFixed(2) + '%'); };

const LINE_LABELS = Object.freeze({
  white: '白线', yellow: '黄线', ma5: 'MA5', ma10: 'MA10', ma20: 'MA20', ma30: 'MA30', ma60: 'MA60', ma120: 'MA120',
});

const ALERTS_CSS = `
.klv2-alert-pill{display:inline-flex;align-items:center;gap:4px;height:26px;padding:0 8px;border-radius:var(--r-base-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:12px;font-weight:500;cursor:pointer;transition:background .15s,border-color .15s,color .15s;}
.klv2-alert-pill:hover{border-color:var(--warn);color:var(--fg);}
.klv2-alert-pill.is-lit{background:var(--warn-bg);border-color:var(--warn);color:var(--warn-ink);}
.klv2-alert-pill .klv2-ap-dot{width:6px;height:6px;border-radius:50%;background:var(--dim);flex:none;}
.klv2-alert-pill.is-lit .klv2-ap-dot{background:var(--warn);}
.klv2-alert-pill .klv2-ap-cnt{font-family:var(--font-num);font-weight:600;}
.klv2-alert-pop{position:fixed;z-index:260;width:320px;max-height:420px;display:flex;flex-direction:column;border-radius:var(--r-base-md);border:1px solid var(--line);background:var(--card);backdrop-filter:var(--pop-blur);box-shadow:var(--shadow-pop);color:var(--fg);overflow:hidden;}
.klv2-alert-pop[hidden]{display:none;}
.klv2-ap-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 12px;border-bottom:1px solid var(--line-soft);background:var(--card2);}
.klv2-ap-title{font-size:13px;font-weight:600;color:var(--fg-strong);}
.klv2-ap-hd-r{display:flex;align-items:center;gap:8px;}
.klv2-ap-sw{display:inline-flex;align-items:center;gap:4px;font-size:11px;color:var(--dim);cursor:pointer;user-select:none;}
.klv2-ap-sw input{accent-color:var(--warn);cursor:pointer;}
.klv2-ap-list{overflow-y:auto;padding:6px 8px;display:flex;flex-direction:column;gap:6px;}
.klv2-ap-row{display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card2);}
.klv2-ap-row.is-off{opacity:.55;}
.klv2-ap-main{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;}
.klv2-ap-top{display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:var(--fg-strong);}
.klv2-ap-tag{font-size:10px;padding:1px 5px;border-radius:var(--r-base-sm);background:var(--warn-bg);color:var(--warn-ink);font-weight:500;}
.klv2-ap-tag.is-ma{background:var(--accent-bg);color:var(--accent-ink);}
.klv2-ap-sub{display:flex;align-items:center;gap:8px;font-size:11px;color:var(--dim);flex-wrap:wrap;}
.klv2-ap-dist{font-family:var(--font-num);color:var(--warn-ink);}
.klv2-ap-dist.is-up{color:var(--up);}
.klv2-ap-dist.is-down{color:var(--down);}
.klv2-ap-lock{border:none;background:transparent;color:var(--dim);font-size:12px;cursor:pointer;padding:2px 4px;border-radius:var(--r-base-sm);transition:color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard);}
.klv2-ap-lock:hover,.klv2-ap-lock.is-locked{color:var(--warn-ink);background:var(--warn-bg);}
.klv2-ap-lock:focus-visible,.klv2-ap-del:focus-visible{outline:1px solid var(--warn);outline-offset:1px;}
.klv2-ap-lock:active,.klv2-ap-del:active{transform:scale(.94);}
.klv2-ap-del{border:none;background:transparent;color:var(--dim);font-size:12px;cursor:pointer;padding:2px 4px;border-radius:var(--r-base-sm);}
.klv2-ap-del:hover{color:var(--danger);background:var(--danger-bg);}
.klv2-ap-empty{padding:20px 12px;text-align:center;color:var(--dim);font-size:12px;}
`;

function injectAlertsCss(doc) {
  if (!doc || !doc.head || doc.getElementById(STYLE_ID)) return;
  const s = doc.createElement('style');
  s.id = STYLE_ID;
  s.textContent = ALERTS_CSS;
  doc.head.appendChild(s);
}

/** 根据均线标识（white / yellow / ma5 / ma10 / ma20 / ma60 等）从最新 K 线与指标序列解析当前均线价格。 */
export function resolveAlertLinePrice(lineKey, bars, ind) {
  if (!Array.isArray(bars) || !bars.length) return null;
  const lastIdx = bars.length - 1;
  const last = bars[lastIdx];
  const k = String(lineKey || '').trim().toLowerCase();
  if (k === 'white') {
    const v = ind && Array.isArray(ind.white) ? ind.white[lastIdx] : (last ? last.white : null);
    return num(v) > 0 ? Number(v) : null;
  }
  if (k === 'yellow') {
    const v = ind && Array.isArray(ind.yellow) ? ind.yellow[lastIdx] : (last ? last.yellow : null);
    return num(v) > 0 ? Number(v) : null;
  }
  const m = /^ma(\d+)$/.exec(k);
  if (m) {
    const period = Number(m[1]);
    if (period > 0) {
      const series = calcMA(bars, period);
      const v = series[lastIdx];
      return num(v) > 0 ? Number(v) : null;
    }
  }
  return null;
}

/** 计算活跃均线/白黄线预警在最新 K 线处的标注点与距均线百分比（纯函数，Node 可单测）。 */
export function computeMaAlertPoints(alerts, bars, ind) {
  if (!Array.isArray(alerts) || !alerts.length || !Array.isArray(bars) || !bars.length) return [];
  const last = bars[bars.length - 1];
  const close = num(last && (last.close ?? last.c));
  const out = [];
  alerts.forEach((a) => {
    if (!a || a.kind !== 'line' || a.enabled === false) return;
    const key = String(a.ma || a.line || a.tag || 'white').trim().toLowerCase();
    const price = resolveAlertLinePrice(key, bars, ind) ?? (num(a.value) > 0 ? Number(a.value) : null);
    if (!(price > 0)) return;
    const dist = a.dist_pct != null ? num(a.dist_pct) : (close > 0 ? ((close - price) / price) * 100 : null);
    const baseLabel = LINE_LABELS[key] || a.tag || key.toUpperCase();
    const dirTxt = (a.raw_kind === 'MA_ABOVE' || a.op === '>') ? '站上' : ((a.raw_kind === 'LINE_TOUCH_HOLD' || a.raw_kind === 'PULLBACK_MA') ? '回踩' : '跌破');
    out.push({
      dp_id: a.dp_id || '',
      time: last.time,
      price,
      close,
      lineKey: key,
      label: dirTxt + baseLabel,
      distPct: dist != null ? Number(dist.toFixed(2)) : null,
      tone: key === 'yellow' ? 'warn' : (key === 'white' ? 'white' : 'accent'),
    });
  });
  return out;
}

/** 轻量 LC Primitive：在对应白线/黄线/MA 最新 K 线处绘制均线预警微标记与连点。 */
export function createMaAlertPrimitive(opts) {
  const S = Object.assign({
    chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: true, points: [],
  }, opts || {});
  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw: (target) => {
        if (!S.chart || !S.series || !S.enabled || !Array.isArray(S.points) || !S.points.length) return;
        const ts = S.chart.timeScale();
        if (!ts) return;
        const pal = S.palette || readPalette(S.doc);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize }) => {
          ctx.save();
          ctx.font = `600 ${Math.max(10, Math.round(10.5 * vr))}px var(--font-ui), sans-serif`;
          ctx.textBaseline = 'middle';
          const usedY = [];
          S.points.forEach((pt) => {
            const x0 = ts.timeToCoordinate(pt.time);
            const y0 = S.series.priceToCoordinate(pt.price);
            if (x0 == null || y0 == null) return;
            const cx = Math.round(x0 * hr);
            const cy = Math.round(y0 * vr);
            const col = pt.tone === 'warn' ? pal.warn : (pt.tone === 'white' ? pal.white : pal.accent);
            // Outer halo ring
            withCanvasAlpha(ctx, 0.28, () => {
              ctx.fillStyle = col;
              ctx.beginPath();
              ctx.arc(cx, cy, Math.max(4, 6 * hr), 0, Math.PI * 2);
              ctx.fill();
            });
            // Core dot
            ctx.fillStyle = col;
            ctx.beginPath();
            ctx.arc(cx, cy, Math.max(2.5, 3.2 * hr), 0, Math.PI * 2);
            ctx.fill();
            // Connector line to micro-tag on right
            let ly = cy;
            const minGap = Math.round(16 * vr);
            for (let k = 0; k < usedY.length; k += 1) {
              if (Math.abs(ly - usedY[k]) < minGap) ly = usedY[k] - minGap;
            }
            usedY.push(ly);
            const tagX = Math.min(bitmapSize.width - Math.round(78 * hr), cx + Math.round(12 * hr));
            withCanvasAlpha(ctx, 0.75, () => {
              ctx.strokeStyle = col;
              ctx.lineWidth = Math.max(1, Math.round(hr));
              ctx.beginPath();
              ctx.moveTo(cx + Math.round(4 * hr), cy);
              ctx.lineTo(tagX, ly);
              ctx.stroke();
            });
            const txt = pt.label + (pt.distPct != null ? (' ' + (pt.distPct >= 0 ? '+' : '') + pt.distPct.toFixed(1) + '%') : '');
            const tw = ctx.measureText(txt).width;
            const padX = Math.round(5 * hr);
            const th = Math.round(15 * vr);
            withCanvasAlpha(ctx, 0.85, () => {
              ctx.fillStyle = pal.card || pal.bg;
              ctx.fillRect(tagX, ly - th / 2, tw + padX * 2, th);
            });
            withCanvasAlpha(ctx, 0.9, () => {
              ctx.strokeStyle = col;
              ctx.strokeRect(tagX, ly - th / 2, tw + padX * 2, th);
            });
            ctx.fillStyle = col;
            ctx.fillText(txt, tagX + padX, ly);
          });
          ctx.restore();
        });
      },
    }),
  };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews: () => [view],
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } },
    setPalette(pal) { S.palette = pal || null; if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } },
    getState: () => S,
  };
}

/** 创建顶栏预警微胶囊、玻璃浮层与均线预警图元控制器。 */
export function createAlertsBar(store, chrome, candleChart, opts) {
  const o = opts || {};
  const doc = o.doc || (chrome?.root?.ownerDocument) || (typeof document !== 'undefined' ? document : null);
  let masterVisible = true;
  const hiddenIds = new Set();
  let alerts = [];
  let lastBars = [];
  let lastInd = null;
  let pillBtn = null;
  let popEl = null;
  const cleanups = [];

  const isPriceLineVisible = (dpId) => masterVisible && !hiddenIds.has(String(dpId || ''));
  const maPrim = createMaAlertPrimitive({ doc, enabled: true, points: [] });

  if (!doc || !chrome?.els?.head) {
    return {
      isPriceLineVisible,
      setMasterVisible: (v) => { masterVisible = !!v; o.onVisibilityChange?.(); },
      toggleAlertVisible: (id) => { const k = String(id || ''); if (hiddenIds.has(k)) hiddenIds.delete(k); else hiddenIds.add(k); o.onVisibilityChange?.(); },
      setAlerts: (list) => { alerts = Array.isArray(list) ? list : []; },
      setCandleContext: (bars, ind) => { lastBars = Array.isArray(bars) ? bars : []; lastInd = ind || null; maPrim.update({ points: computeMaAlertPoints(alerts, lastBars, lastInd) }); },
      applyTheme: () => {},
      close: () => {},
      isOpen: () => false,
      destroy: () => {},
      getMaPrimitive: () => maPrim,
    };
  }

  injectAlertsCss(doc);
  try { candleChart?.getLcHandle?.()?.candleSeries?.attachPrimitive?.(maPrim); } catch (e) {}

  // Mount micro-pill in right-side tool group of .klv2-head
  pillBtn = doc.createElement('button');
  pillBtn.type = 'button';
  pillBtn.className = 'klv2-alert-pill';
  pillBtn.dataset.act = 'alerts-bar';
  pillBtn.title = '本票预警与价格线开关';
  pillBtn.innerHTML = '<i class="klv2-ap-dot"></i><span>预警</span><span class="klv2-ap-cnt">0</span>';
  const watchBtn = chrome.els.watchBtn;
  if (watchBtn && watchBtn.parentNode) watchBtn.parentNode.insertBefore(pillBtn, watchBtn);
  else chrome.els.head.appendChild(pillBtn);

  function updateMaPrim() {
    const pts = computeMaAlertPoints(alerts, lastBars, lastInd);
    maPrim.update({ enabled: masterVisible, palette: readPalette(doc), points: pts });
    return pts;
  }

  function syncPill() {
    const activeCount = alerts.filter((a) => a && a.enabled !== false).length;
    pillBtn.classList.toggle('is-lit', activeCount > 0);
    const cntEl = pillBtn.querySelector('.klv2-ap-cnt');
    if (cntEl) cntEl.textContent = String(activeCount);
  }

  function ensurePop() {
    if (popEl && doc.body.contains(popEl)) return popEl;
    popEl = doc.createElement('div');
    popEl.className = POP_CLS + ' notranslate';
    popEl.setAttribute('translate', 'no');
    popEl.hidden = true;
    doc.body.appendChild(popEl);
    return popEl;
  }

  function positionPop() {
    if (!popEl || !pillBtn) return;
    const r = pillBtn.getBoundingClientRect ? pillBtn.getBoundingClientRect() : { right: 400, bottom: 44 };
    const win = doc.defaultView || (typeof window !== 'undefined' ? window : { innerWidth: 1280, innerHeight: 800 });
    const left = Math.min(Math.max(8, r.right - 320), Math.max(8, (win.innerWidth || 1280) - 328));
    const top = Math.min(Math.max(8, r.bottom + 6), Math.max(8, (win.innerHeight || 800) - 240));
    popEl.style.left = left + 'px';
    popEl.style.top = top + 'px';
  }

  function renderPop() {
    const el = ensurePop();
    const st = store && typeof store.get === 'function' ? store.get() : null;
    const lock = readAuxLock(st), catLocked = Boolean(lock.all || lock.alert);
    const maPts = computeMaAlertPoints(alerts, lastBars, lastInd);
    const maById = Object.create(null);
    maPts.forEach((p) => { if (p.dp_id) maById[String(p.dp_id)] = p; });
    const rowsHtml = alerts.length ? alerts.map((a) => {
      const id = String(a.dp_id || '');
      const isLine = a.kind === 'line';
      const mp = maById[id] || null;
      const vis = isPriceLineVisible(id);
      const rowLocked = !isLine && id ? isHelperLineLocked(st, { id: 'alert:' + id, kind: 'alert' }) : false;
      const dist = a.dist_pct != null ? a.dist_pct : (mp ? mp.distPct : null);
      const distStr = fmtDist(dist);
      const distCls = dist == null ? '' : (dist >= 0 ? ' is-up' : ' is-down');
      const title = a.trigger_desc || (isLine ? (mp ? mp.label : ('均线 ' + (a.ma || a.line || ''))) : ((a.op === '>' ? '突破 ' : '跌破 ') + fmtPx(a.price)));
      const subParts = [];
      if (isLine) {
        const lineName = LINE_LABELS[String(a.ma || a.line || '').toLowerCase()] || a.line || a.ma || '均线';
        subParts.push(`<span>${esc(lineName)}${mp ? (' ¥' + fmtPx(mp.price)) : ''}</span>`);
      } else if (a.price != null) {
        subParts.push(`<span>目标 ¥${fmtPx(a.price)}</span>`);
      }
      if (distStr) subParts.push(`<span class="klv2-ap-dist${distCls}">距 ${esc(distStr)}</span>`);
      if (a.days_remaining != null) subParts.push(`<span>余 ${esc(a.days_remaining)}天</span>`);
      const swHtml = !isLine
        ? `<label class="klv2-ap-sw" title="显示/隐藏该条价格预警线"><input type="checkbox" data-ap-item="${esc(id)}"${vis ? ' checked' : ''}></label>`
        : '';
      const lockBtnHtml = (!isLine && id)
        ? `<button type="button" class="klv2-ap-lock${rowLocked ? ' is-locked' : ''}" data-ap-lock="${esc(id)}" aria-pressed="${rowLocked ? 'true' : 'false'}" title="${rowLocked ? '已锁定（点此解锁允许拖动）' : '未锁定（点此锁定防误触）'}">${rowLocked ? '🔒' : '🔓'}</button>`
        : '';
      return `<div class="klv2-ap-row${a.enabled === false ? ' is-off' : ''}">`
        + swHtml
        + `<div class="klv2-ap-main"><div class="klv2-ap-top"><span class="klv2-ap-tag${isLine ? ' is-ma' : ''}">${isLine ? '均线' : '价格'}</span><span>${esc(title)}</span></div>`
        + `<div class="klv2-ap-sub">${subParts.join('')}</div></div>`
        + lockBtnHtml
        + (id ? `<button type="button" class="klv2-ap-del" data-ap-del="${esc(id)}" title="删除预警">✕</button>` : '')
        + `</div>`;
    }).join('') : '<div class="klv2-ap-empty">当前标的暂无预警，可在 K 线右键快速设置</div>';

    el.innerHTML = `<div class="klv2-ap-hd"><span class="klv2-ap-title">本票预警 (${alerts.length})</span>`
      + `<div class="klv2-ap-hd-r"><label class="klv2-ap-sw" title="总开关：显示/隐藏全部预警线"><input type="checkbox" data-ap-master="1"${masterVisible ? ' checked' : ''}><span>画线</span></label>`
      + `<label class="klv2-ap-sw" title="锁定/解锁全部价格预警线（防误触拖动）"><input type="checkbox" data-ap-lock-cat="1"${catLocked ? ' checked' : ''}><span>🔒 锁定</span></label>`
      + `<button type="button" class="klv2-mini-btn" data-ap-close="1">✕</button></div></div>`
      + `<div class="klv2-ap-list">${rowsHtml}</div>`;
  }

  function close() {
    if (popEl) popEl.hidden = true;
  }
  const isOpen = () => !!(popEl && !popEl.hidden);

  function open() {
    renderPop();
    popEl.hidden = false;
    positionPop();
  }

  const onPillClick = (ev) => {
    ev.stopPropagation();
    if (isOpen()) close(); else open();
  };
  pillBtn.addEventListener('click', onPillClick);
  cleanups.push(() => pillBtn.removeEventListener('click', onPillClick));

  const priceAlertLines = () => alerts.filter((a) => a && a.kind === 'price' && a.dp_id).map((a) => ({ id: 'alert:' + a.dp_id, kind: 'alert' }));
  if (store && typeof store.on === 'function') {
    cleanups.push(store.on('settings', () => { if (isOpen()) renderPop(); }));
  }

  const onDocClick = (ev) => {
    const t = ev.target;
    if (!popEl || popEl.hidden) return;
    if (popEl.contains(t)) {
      const mCb = t.closest?.('[data-ap-master]');
      if (mCb) {
        masterVisible = !!mCb.checked;
        updateMaPrim();
        renderPop();
        o.onVisibilityChange?.();
        return;
      }
      const lCat = t.closest?.('[data-ap-lock-cat]');
      if (lCat) {
        if (store?.applySettings) applyAuxLock(store, toggleAuxBucketLock(store.get(), 'alert', priceAlertLines(), !!lCat.checked));
        renderPop();
        o.onLockChange?.(!!lCat.checked, 'cat');
        o.onVisibilityChange?.();
        return;
      }
      const lBtn = t.closest?.('[data-ap-lock]');
      if (lBtn) {
        const dpId = lBtn.dataset.apLock, lineObj = { id: 'alert:' + dpId, kind: 'alert' };
        if (store?.applySettings) applyAuxLock(store, toggleSingleLineLock(store.get(), lineObj, priceAlertLines()));
        const nowL = isHelperLineLocked(store?.get?.(), lineObj);
        renderPop();
        o.onLockChange?.(nowL, dpId);
        o.onVisibilityChange?.();
        return;
      }
      const iCb = t.closest?.('[data-ap-item]');
      if (iCb) {
        const id = iCb.dataset.apItem;
        if (iCb.checked) hiddenIds.delete(id); else hiddenIds.add(id);
        o.onVisibilityChange?.();
        return;
      }
      const del = t.closest?.('[data-ap-del]');
      if (del) {
        o.onDeleteAlert?.(del.dataset.apDel);
        return;
      }
      if (t.closest?.('[data-ap-close]')) close();
      return;
    }
    if (!pillBtn.contains(t)) close();
  };
  doc.addEventListener('click', onDocClick, true);
  cleanups.push(() => doc.removeEventListener('click', onDocClick, true));

  return {
    isPriceLineVisible,
    setMasterVisible(v) { masterVisible = !!v; updateMaPrim(); if (isOpen()) renderPop(); o.onVisibilityChange?.(); },
    toggleAlertVisible(id) { const k = String(id || ''); if (hiddenIds.has(k)) hiddenIds.delete(k); else hiddenIds.add(k); if (isOpen()) renderPop(); o.onVisibilityChange?.(); },
    setAlerts(list) { alerts = Array.isArray(list) ? list : []; syncPill(); updateMaPrim(); if (isOpen()) renderPop(); },
    setCandleContext(bars, ind) { lastBars = Array.isArray(bars) ? bars : []; lastInd = ind || null; updateMaPrim(); if (isOpen()) renderPop(); },
    applyTheme() { maPrim.setPalette(readPalette(doc)); },
    close,
    isOpen,
    getMaPrimitive: () => maPrim,
    destroy() {
      close();
      cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
      if (pillBtn && pillBtn.parentNode) pillBtn.parentNode.removeChild(pillBtn);
      if (popEl && popEl.parentNode) popEl.parentNode.removeChild(popEl);
      pillBtn = null; popEl = null;
    },
  };
}
