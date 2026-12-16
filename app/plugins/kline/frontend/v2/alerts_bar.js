/**
 * K线 v2 顶栏预警微胶囊、价格预警线显隐开关与均线预警 LC Primitive（纯 ESM，零裸色值）。
 */
import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { calcMA } from './indicators_calc.js?v=0.9.72';

const STYLE_ID = 'klv2-alerts-css', POP_CLS = 'klv2-alert-pop';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const fmtPx = (v) => { const n = num(v); return n != null && n > 0 ? n.toFixed(2) : '—'; };
const fmtDist = (v) => { const n = num(v); return n == null ? '' : `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`; };
const LINE_LABELS = Object.freeze({ white: '白线', yellow: '黄线', ma5: 'MA5', ma10: 'MA10', ma20: 'MA20', ma30: 'MA30', ma60: 'MA60', ma120: 'MA120' });

const ALERTS_CSS = `
.klv2-alert-pill{display:inline-flex;align-items:center;gap:4px;height:26px;padding:0 8px;border-radius:var(--r-base-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:12px;font-weight:500;cursor:pointer;transition:background .15s,border-color .15s,color .15s;}
.klv2-alert-pill:hover{border-color:var(--warn);color:var(--fg);} .klv2-alert-pill.is-lit{background:var(--warn-bg);border-color:var(--warn);color:var(--warn-ink);}
.klv2-alert-pill .klv2-ap-dot{width:6px;height:6px;border-radius:50%;background:var(--dim);flex:none;} .klv2-alert-pill.is-lit .klv2-ap-dot{background:var(--warn);} .klv2-alert-pill .klv2-ap-cnt{font-family:var(--font-num);font-weight:600;}
.klv2-alert-pop{position:fixed;z-index:260;width:320px;max-height:420px;display:flex;flex-direction:column;border-radius:var(--r-base-md);border:1px solid var(--line);background:var(--card);backdrop-filter:var(--pop-blur);box-shadow:var(--shadow-pop);color:var(--fg);overflow:hidden;} .klv2-alert-pop[hidden]{display:none;}
.klv2-ap-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 12px;border-bottom:1px solid var(--line-soft);background:var(--card2);}
.klv2-ap-title{font-size:13px;font-weight:600;color:var(--fg-strong);} .klv2-ap-hd-r{display:flex;align-items:center;gap:8px;}
.klv2-ap-sw{display:inline-flex;align-items:center;gap:4px;font-size:11px;color:var(--dim);cursor:pointer;user-select:none;} .klv2-ap-sw input{accent-color:var(--warn);cursor:pointer;}
.klv2-ap-list{overflow-y:auto;padding:6px 8px;display:flex;flex-direction:column;gap:6px;}
.klv2-ap-row{display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card2);} .klv2-ap-row.is-off{opacity:.55;}
.klv2-ap-main{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;} .klv2-ap-top{display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:var(--fg-strong);}
.klv2-ap-tag{font-size:10px;padding:1px 5px;border-radius:var(--r-base-sm);background:var(--warn-bg);color:var(--warn-ink);font-weight:500;} .klv2-ap-tag.is-ma{background:var(--accent-bg);color:var(--accent-ink);}
.klv2-ap-sub{display:flex;align-items:center;gap:8px;font-size:11px;color:var(--dim);flex-wrap:wrap;}
.klv2-ap-dist{font-family:var(--font-num);color:var(--warn-ink);} .klv2-ap-dist.is-up{color:var(--up);} .klv2-ap-dist.is-down{color:var(--down);}
.klv2-ap-del{border:none;background:transparent;color:var(--dim);font-size:12px;cursor:pointer;padding:2px 4px;border-radius:var(--r-base-sm);}
.klv2-ap-del:hover{color:var(--danger);background:var(--danger-bg);} .klv2-ap-del:focus-visible{outline:1px solid var(--warn);outline-offset:1px;} .klv2-ap-del:active{transform:scale(.94);}
.klv2-ap-empty{padding:20px 12px;text-align:center;color:var(--dim);font-size:12px;}
`;

export function resolveAlertLinePrice(lineKey, bars, ind) {
  if (!Array.isArray(bars) || !bars.length) return null;
  const lastIdx = bars.length - 1, k = String(lineKey || '').trim().toLowerCase();
  if (k === 'white' || k === 'yellow') {
    const v = Array.isArray(ind?.[k]) ? ind[k][lastIdx] : bars[lastIdx]?.[k];
    return num(v) > 0 ? Number(v) : null;
  }
  const m = /^ma(\d+)$/.exec(k);
  if (m && Number(m[1]) > 0) { const v = calcMA(bars, Number(m[1]))[lastIdx]; return num(v) > 0 ? Number(v) : null; }
  return null;
}

export function computeMaAlertPoints(alerts, bars, ind) {
  if (!Array.isArray(alerts) || !alerts.length || !Array.isArray(bars) || !bars.length) return [];
  const last = bars[bars.length - 1], close = num(last && (last.close ?? last.c)), out = [];
  alerts.forEach((a) => {
    if (!a || a.kind !== 'line' || a.enabled === false) return;
    const key = String(a.ma || a.line || a.tag || 'white').trim().toLowerCase();
    const price = resolveAlertLinePrice(key, bars, ind) ?? (num(a.value) > 0 ? Number(a.value) : null);
    if (!(price > 0)) return;
    const dist = a.dist_pct != null ? num(a.dist_pct) : (close > 0 ? ((close - price) / price) * 100 : null);
    const dirTxt = (a.raw_kind === 'MA_ABOVE' || a.op === '>') ? '站上' : ((a.raw_kind === 'LINE_TOUCH_HOLD' || a.raw_kind === 'PULLBACK_MA') ? '回踩' : '跌破');
    out.push({
      dp_id: a.dp_id || '', time: last.time, price, close, lineKey: key,
      label: dirTxt + (LINE_LABELS[key] || a.tag || key.toUpperCase()),
      distPct: dist != null ? Number(dist.toFixed(2)) : null,
      tone: key === 'yellow' ? 'warn' : (key === 'white' ? 'white' : 'accent'),
    });
  });
  return out;
}

export function createMaAlertPrimitive(opts) {
  const S = Object.assign({ chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: true, points: [], _tagBoxes: [] }, opts || {});
  const reqUpd = () => { if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } };
  const drawDot = (ctx, col, x, y, r) => { ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); };
  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw: (target) => {
        const ts = (S.enabled && S.points?.length && S.chart && S.series) ? S.chart.timeScale() : null;
        if (!ts) { S._tagBoxes = []; return; }
        const pal = S.palette || readPalette(S.doc);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize }) => {
          ctx.save();
          const hrS = hr || 1, vrS = vr || 1, usedY = [], boxes = [], minGap = Math.round(16 * vrS);
          ctx.font = `600 ${Math.max(10, Math.round(10.5 * vr))}px var(--font-ui), sans-serif`; ctx.textBaseline = 'middle';
          S.points.forEach((pt) => {
            const x0 = ts.timeToCoordinate(pt.time), y0 = S.series.priceToCoordinate(pt.price);
            if (x0 == null || y0 == null) return;
            const cx = Math.round(x0 * hrS), cy = Math.round(y0 * vrS);
            const col = pt.tone === 'warn' ? pal.warn : (pt.tone === 'white' ? pal.white : pal.accent);
            withCanvasAlpha(ctx, 0.28, () => drawDot(ctx, col, cx, cy, Math.max(4, 6 * hrS)));
            drawDot(ctx, col, cx, cy, Math.max(2.5, 3.2 * hrS));
            let ly = cy;
            for (const uy of usedY) if (Math.abs(ly - uy) < minGap) ly = uy - minGap;
            usedY.push(ly);
            const tagX = Math.min(bitmapSize.width - Math.round(78 * hrS), cx + Math.round(12 * hrS));
            withCanvasAlpha(ctx, 0.75, () => { ctx.strokeStyle = col; ctx.lineWidth = Math.max(1, Math.round(hrS)); ctx.beginPath(); ctx.moveTo(cx + Math.round(4 * hrS), cy); ctx.lineTo(tagX, ly); ctx.stroke(); });
            const txt = pt.label + (pt.distPct != null ? ` ${pt.distPct >= 0 ? '+' : ''}${pt.distPct.toFixed(1)}%` : '');
            const tw = ctx.measureText(txt).width, padX = Math.round(5 * hrS), th = Math.round(15 * vrS);
            boxes.push({ dp_id: pt.dp_id, label: txt, price: pt.price, x: tagX / hrS, y: (ly - th / 2) / vrS, w: (tw + padX * 2) / hrS, h: th / vrS });
            withCanvasAlpha(ctx, 0.85, () => { ctx.fillStyle = pal.card || pal.bg; ctx.fillRect(tagX, ly - th / 2, tw + padX * 2, th); });
            withCanvasAlpha(ctx, 0.9, () => { ctx.strokeStyle = col; ctx.strokeRect(tagX, ly - th / 2, tw + padX * 2, th); });
            ctx.fillStyle = col; ctx.fillText(txt, tagX + padX, ly);
          });
          S._tagBoxes = boxes; ctx.restore();
        });
      },
    }),
  };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; S._tagBoxes = []; },
    paneViews: () => [view],
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); if (!S.enabled || !S.points?.length) S._tagBoxes = []; reqUpd(); },
    setPalette(pal) { S.palette = pal || null; reqUpd(); },
    hitTestTag(xCss, yCss, pad = 4) {
      if (!Number.isFinite(xCss) || !Number.isFinite(yCss) || !S.enabled || !S._tagBoxes?.length) return null;
      let best = null, bestD = Infinity;
      for (const b of S._tagBoxes) {
        if (xCss >= b.x - pad && xCss <= b.x + b.w + pad && yCss >= b.y - pad && yCss <= b.y + b.h + pad) {
          const d = Math.abs(b.y + b.h * 0.5 - yCss);
          if (d < bestD) { best = b; bestD = d; }
        }
      }
      return best ? { id: `ma_alert:${best.dp_id}`, kind: 'alert', price: best.price, cleanLabel: best.label, pillText: best.label, inPill: true, dynamicNoDrag: true, raw: { dp_id: best.dp_id, kind: 'alert', label: best.label } } : null;
    },
    getState: () => S,
  };
}

export function createAlertsBar(store, chrome, candleChart, opts) {
  const o = opts || {}, doc = o.doc || chrome?.root?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const mounted = Boolean(doc && chrome?.els?.head);
  let masterVisible = true, alerts = [], lastBars = [], lastInd = null, pillBtn = null, popEl = null;
  const hiddenIds = new Set(), cleanups = [];
  const isPriceLineVisible = (dpId) => masterVisible && !hiddenIds.has(String(dpId || ''));
  const maPrim = createMaAlertPrimitive({ doc, enabled: true, points: [] });
  const close = () => { if (popEl) popEl.hidden = true; };
  const isOpen = () => !!(popEl && !popEl.hidden);

  const updateMaPrim = () => {
    const pts = computeMaAlertPoints(alerts, lastBars, lastInd);
    maPrim.update(mounted ? { enabled: masterVisible, palette: readPalette(doc), points: pts } : { points: pts });
    return pts;
  };
  const syncPill = () => {
    if (!pillBtn) return;
    const cnt = alerts.filter((a) => a && a.enabled !== false).length;
    pillBtn.classList.toggle('is-lit', cnt > 0);
    const cntEl = pillBtn.querySelector('.klv2-ap-cnt');
    if (cntEl) cntEl.textContent = String(cnt);
  };

  function renderPop() {
    if (!mounted) return;
    if (!popEl || !doc.body.contains(popEl)) {
      popEl = doc.createElement('div'); popEl.className = `${POP_CLS} notranslate`; popEl.setAttribute('translate', 'no'); popEl.hidden = true;
      doc.body.appendChild(popEl);
    }
    const maById = Object.create(null);
    computeMaAlertPoints(alerts, lastBars, lastInd).forEach((p) => { if (p.dp_id) maById[String(p.dp_id)] = p; });
    const rowsHtml = alerts.length ? alerts.map((a) => {
      const id = String(a.dp_id || ''), isLine = a.kind === 'line', mp = maById[id] || null;
      const dist = a.dist_pct != null ? a.dist_pct : mp?.distPct, distStr = fmtDist(dist), distCls = dist == null ? '' : (dist >= 0 ? ' is-up' : ' is-down');
      const title = a.trigger_desc || (isLine ? (mp ? mp.label : `均线 ${a.ma || a.line || ''}`) : `${a.op === '>' ? '突破 ' : '跌破 '}${fmtPx(a.price)}`);
      const sub = [
        isLine ? `<span>${esc(LINE_LABELS[String(a.ma || a.line || '').toLowerCase()] || a.line || a.ma || '均线')}${mp ? ` ¥${fmtPx(mp.price)}` : ''}</span>` : (a.price != null ? `<span>目标 ¥${fmtPx(a.price)}</span>` : ''),
        distStr ? `<span class="klv2-ap-dist${distCls}">距 ${esc(distStr)}</span>` : '',
        a.days_remaining != null ? `<span>余 ${esc(a.days_remaining)}天</span>` : '',
      ].filter(Boolean).join('');
      const swHtml = isLine ? '' : `<label class="klv2-ap-sw" title="显示/隐藏该条价格预警线"><input type="checkbox" data-ap-item="${esc(id)}"${isPriceLineVisible(id) ? ' checked' : ''}></label>`;
      return `<div class="klv2-ap-row${a.enabled === false ? ' is-off' : ''}">${swHtml}<div class="klv2-ap-main"><div class="klv2-ap-top"><span class="klv2-ap-tag${isLine ? ' is-ma' : ''}">${isLine ? '均线' : '价格'}</span><span>${esc(title)}</span></div><div class="klv2-ap-sub">${sub}</div></div>${id ? `<button type="button" class="klv2-ap-del" data-ap-del="${esc(id)}" title="删除预警">✕</button>` : ''}</div>`;
    }).join('') : '<div class="klv2-ap-empty">当前标的暂无预警，可在 K 线右键快速设置</div>';
    popEl.innerHTML = `<div class="klv2-ap-hd"><span class="klv2-ap-title">本票预警 (${alerts.length})</span><div class="klv2-ap-hd-r"><label class="klv2-ap-sw" title="总开关：显示/隐藏全部预警线"><input type="checkbox" data-ap-master="1"${masterVisible ? ' checked' : ''}><span>画线</span></label><button type="button" class="klv2-mini-btn" data-ap-close="1">✕</button></div></div><div class="klv2-ap-list">${rowsHtml}</div>`;
  }

  if (mounted) {
    if (doc.head && !doc.getElementById(STYLE_ID)) { const s = doc.createElement('style'); s.id = STYLE_ID; s.textContent = ALERTS_CSS; doc.head.appendChild(s); }
    try { candleChart?.getLcHandle?.()?.candleSeries?.attachPrimitive?.(maPrim); } catch (e) {}
    pillBtn = doc.createElement('button');
    pillBtn.type = 'button'; pillBtn.className = 'klv2-alert-pill'; pillBtn.dataset.act = 'alerts-bar'; pillBtn.title = '本票预警与价格线开关';
    pillBtn.innerHTML = '<i class="klv2-ap-dot"></i><span>预警</span><span class="klv2-ap-cnt">0</span>';
    if (chrome.els.watchBtn?.parentNode) chrome.els.watchBtn.parentNode.insertBefore(pillBtn, chrome.els.watchBtn);
    else chrome.els.head.appendChild(pillBtn);
    const onPillClick = (ev) => {
      ev.stopPropagation();
      if (isOpen()) return close();
      renderPop(); popEl.hidden = false;
      const r = pillBtn.getBoundingClientRect ? pillBtn.getBoundingClientRect() : { right: 400, bottom: 44 };
      const win = doc.defaultView || (typeof window !== 'undefined' ? window : { innerWidth: 1280, innerHeight: 800 });
      popEl.style.left = `${Math.min(Math.max(8, r.right - 320), Math.max(8, (win.innerWidth || 1280) - 328))}px`;
      popEl.style.top = `${Math.min(Math.max(8, r.bottom + 6), Math.max(8, (win.innerHeight || 800) - 240))}px`;
    };
    const onDocClick = (ev) => {
      const t = ev.target;
      if (!popEl || popEl.hidden) return;
      if (!popEl.contains(t)) { if (!pillBtn.contains(t)) close(); return; }
      const mCb = t.closest?.('[data-ap-master]');
      if (mCb) { masterVisible = !!mCb.checked; updateMaPrim(); renderPop(); o.onVisibilityChange?.(); return; }
      const iCb = t.closest?.('[data-ap-item]');
      if (iCb) { iCb.checked ? hiddenIds.delete(iCb.dataset.apItem) : hiddenIds.add(iCb.dataset.apItem); o.onVisibilityChange?.(); return; }
      const del = t.closest?.('[data-ap-del]');
      if (del) { o.onDeleteAlert?.(del.dataset.apDel); return; }
      if (t.closest?.('[data-ap-close]')) close();
    };
    pillBtn.addEventListener('click', onPillClick);
    doc.addEventListener('click', onDocClick, true);
    cleanups.push(() => pillBtn.removeEventListener('click', onPillClick), () => doc.removeEventListener('click', onDocClick, true));
  }

  return {
    isPriceLineVisible, close, isOpen, hitTestMaTag: (x, y) => maPrim.hitTestTag(x, y), getMaPrimitive: () => maPrim,
    setMasterVisible(v) { masterVisible = !!v; if (mounted) { updateMaPrim(); if (isOpen()) renderPop(); } o.onVisibilityChange?.(); },
    toggleAlertVisible(id) { const k = String(id || ''); hiddenIds.has(k) ? hiddenIds.delete(k) : hiddenIds.add(k); if (isOpen()) renderPop(); o.onVisibilityChange?.(); },
    setAlerts(list) { alerts = Array.isArray(list) ? list : []; if (mounted) { syncPill(); updateMaPrim(); if (isOpen()) renderPop(); } },
    setCandleContext(bars, ind) { lastBars = Array.isArray(bars) ? bars : []; lastInd = ind || null; updateMaPrim(); if (isOpen()) renderPop(); },
    applyTheme() { if (mounted) maPrim.setPalette(readPalette(doc)); },
    destroy() {
      close(); cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
      if (pillBtn?.parentNode) pillBtn.parentNode.removeChild(pillBtn);
      if (popEl?.parentNode) popEl.parentNode.removeChild(popEl);
      pillBtn = null; popEl = null;
    },
  };
}
