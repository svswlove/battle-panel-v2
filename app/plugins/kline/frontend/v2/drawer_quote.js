/**
 * K线 v2 右侧检查器 · 盘口 Tab（五档买卖能量条 + 关键指标 + 3s 逐笔成交）。
 * 纯 ESM，Node 可导入；零裸色值，样式复用 styles.js (.klv2-*) 与 themes.css token。
 */

import { isGlobalIndex, isTiIndex } from './store.js?v=0.9.72';
import { isTradingHours } from './data_cache.js?v=0.9.72';

const POLL_MS = 3000;
const MAX_TICKS = 30;
const SCOPE = 'drawer_quote';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };

const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ESC_MAP[c]);
export const fmtQuotePrice = (p) => (isNum(p) ? Number(p).toFixed(2) : '—');
export function fmtQuoteVol(v) {
  if (!isNum(v) || Number(v) <= 0) return '—';
  const n = Number(v);
  return n >= 1e8 ? ((n / 1e8).toFixed(2) + '亿') : (n >= 1e4 ? ((n / 1e4).toFixed(1) + '万') : String(Math.round(n)));
}
const fmtSigned = (v) => (isNum(v) ? ((Number(v) > 0 ? '+' : '') + Number(v).toFixed(2)) : '—');
const fmtPct = (v) => (isNum(v) ? ((Number(v) > 0 ? '+' : '') + Number(v).toFixed(2) + '%') : '—');
export function quotePriceCls(p, pre) {
  if (!isNum(p) || !isNum(pre) || !Number(pre)) return 'is-flat';
  return Number(p) > Number(pre) ? 'is-up' : (Number(p) < Number(pre) ? 'is-down' : 'is-flat');
}
// 最高/最低口径：大于昨收=红，否则=绿（含相等）
const hiLoCls = (p, pre) => (!isNum(p) || !isNum(pre) || !Number(pre) ? 'is-flat' : (Number(p) > Number(pre) ? 'is-up' : 'is-down'));
const barCls = (p, pre) => { const c = quotePriceCls(p, pre); return c === 'is-up' || c === 'is-down' ? c : ''; };

function levelRowHtml(label, side, lv, pre, maxv) {
  if (!lv || !isNum(lv.price)) return '';
  const pct = Math.max(2, Math.round(((isNum(lv.vol) ? Number(lv.vol) : 0) / maxv) * 100));
  const pcls = quotePriceCls(lv.price, pre);
  return `<div class="klv2-q-row" role="button" tabindex="0" data-qside="${side}" data-qprice="${Number(lv.price).toFixed(3)}" data-qlevel="${esc(label)}" title="点击按此价${side === 'buy' ? '买入' : '卖出'}">`
    + `<span class="klv2-q-k">${esc(label)}</span>`
    + `<span class="klv2-q-p ${pcls}">${fmtQuotePrice(lv.price)}</span>`
    + `<span class="klv2-q-barwrap"><i class="klv2-q-bar ${barCls(lv.price, pre)}" style="width:${pct}%"></i></span>`
    + `<span class="klv2-q-v">${fmtQuoteVol(lv.vol)}</span></div>`;
}

const kvCell = (k, v, cls) => `<div class="klv2-rkv"><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv${cls ? ' ' + cls : ''}">${v}</span></div>`;
const ratioBarCell = (k, v, bCls, pct) => `<div class="klv2-rkv" style="flex-direction:column;align-items:stretch;gap:2px">`
  + `<div class="klv2-rkv"><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv">${v}</span></div>`
  + `<span class="klv2-q-barwrap"><i class="klv2-q-bar ${bCls}" style="width:${pct}%"></i></span></div>`;

function ticksHtml(ticks, pre) {
  if (!Array.isArray(ticks) || !ticks.length) return '<div class="klv2-empty">暂无成交</div>';
  let maxv = 1;
  for (let i = 0; i < ticks.length && i < MAX_TICKS; i += 1) {
    if (ticks[i] && isNum(ticks[i].vol) && Number(ticks[i].vol) > maxv) maxv = Number(ticks[i].vol);
  }
  let out = '';
  for (let i = 0; i < ticks.length && i < MAX_TICKS; i += 1) {
    const t = ticks[i] || {};
    const sl = t.side === 'buy' ? ['B', 'is-up'] : (t.side === 'sell' ? ['S', 'is-down'] : ['·', 'is-flat']);
    const big = isNum(t.vol) && Number(t.vol) >= maxv * 0.3 ? 'is-big' : '';
    out += `<div class="klv2-q-tk"><span class="is-flat">${esc(t.t || '')}</span>`
      + `<span class="${quotePriceCls(t.price, pre)}" style="text-align:right">${fmtQuotePrice(t.price)}</span>`
      + `<span class="${big}" style="text-align:right">${fmtQuoteVol(t.vol)}</span>`
      + `<span class="${sl[1]}" style="text-align:center">${sl[0]}</span>`
      + `<span class="is-flat" style="text-align:right">${isNum(t.n) ? Math.round(Number(t.n)) : '—'}</span></div>`;
  }
  return out;
}

function buildQuoteHtml(d) {
  const pre = d.pre_close;
  const asks = Array.isArray(d.asks) ? d.asks : [];
  const bids = Array.isArray(d.bids) ? d.bids : [];
  let maxv = 1;
  asks.concat(bids).forEach((lv) => { if (lv && isNum(lv.vol) && Number(lv.vol) > maxv) maxv = Number(lv.vol); });
  const pcls = quotePriceCls(d.last, pre);
  let book = '';
  for (let i = asks.length - 1; i >= 0; i -= 1) book += levelRowHtml('卖' + (i + 1), 'buy', asks[i], pre, maxv);
  book += '<div class="klv2-q-hr"></div>';
  for (let j = 0; j < bids.length; j += 1) book += levelRowHtml('买' + (j + 1), 'sell', bids[j], pre, maxv);

  const s = d.stats || {};
  const vr = isNum(s.vol_ratio) ? Number(s.vol_ratio) : null;
  const outerN = isNum(s.outer) ? Number(s.outer) : 0;
  const innerN = isNum(s.inner) ? Number(s.inner) : 0;
  const oiSum = outerN + innerN;
  const outerPct = oiSum > 0 ? Math.round((outerN / oiSum) * 100) : 0;
  const amp = (isNum(d.high) && isNum(d.low) && isNum(pre) && Number(pre) > 0)
    ? (((Number(d.high) - Number(d.low)) / Number(pre)) * 100).toFixed(2) + '%' : '—';

  return `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>五档盘口</span><span class="klv2-q-time">${esc(d.quote_time || '')}</span></div>`
    + `<div class="klv2-quote" style="justify-content:space-between;align-items:baseline">`
    + `<span class="klv2-price ${pcls}">${fmtQuotePrice(d.last)}</span>`
    + `<span class="klv2-chg ${pcls}">${fmtSigned(d.change)} ${fmtPct(d.change_pct)}</span></div></div>`
    + `<div class="klv2-rsec" style="gap:2px">${book}</div>`
    + `<div class="klv2-rsec"><div class="klv2-rkvs">`
    + kvCell('涨停', fmtQuotePrice(d.limit_up), 'is-up') + kvCell('跌停', fmtQuotePrice(d.limit_down), 'is-down')
    + kvCell('最高', fmtQuotePrice(d.high), hiLoCls(d.high, pre)) + kvCell('最低', fmtQuotePrice(d.low), hiLoCls(d.low, pre))
    + kvCell('昨收', fmtQuotePrice(pre), '') + kvCell('换手', isNum(s.turnover) ? Number(s.turnover).toFixed(2) + '%' : '—', '')
    + kvCell('总量', fmtQuoteVol(s.total_vol), '') + kvCell('现量', fmtQuoteVol(s.now_vol), '')
    + kvCell('量比', vr === null ? '—' : vr.toFixed(2), vr !== null && vr < 1 ? 'is-warn' : '') + kvCell('振幅', amp, '')
    + ratioBarCell('外盘', fmtQuoteVol(s.outer), 'is-up', outerPct)
    + ratioBarCell('内盘', fmtQuoteVol(s.inner), 'is-down', oiSum > 0 ? 100 - outerPct : 0)
    + `</div></div>`
    + `<div class="klv2-rsec klv2-q-ticks" style="gap:2px">`
    + `<div class="klv2-q-tkhead"><span>时间</span><span style="text-align:right">价</span><span style="text-align:right">量</span><span style="text-align:center">向</span><span style="text-align:right">笔</span></div>`
    + `${ticksHtml(d.ticks, pre)}</div>`;
}

function buildGlobalQuoteHtml(d) {
  const pre = d.pre_close;
  const pcls = quotePriceCls(d.last, pre);
  const amp = (isNum(d.high) && isNum(d.low) && isNum(pre) && Number(pre) > 0)
    ? (((Number(d.high) - Number(d.low)) / Number(pre)) * 100).toFixed(2) + '%' : '—';
  return `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>外盘行情</span><span class="klv2-q-time">${esc(d.quote_time || d.asof || '')}</span></div>`
    + `<div class="klv2-quote" style="justify-content:space-between;align-items:baseline">`
    + `<span class="klv2-price ${pcls}">${fmtQuotePrice(d.last)}</span>`
    + `<span class="klv2-chg ${pcls}">${fmtSigned(d.change)} ${fmtPct(d.change_pct)}</span></div></div>`
    + `<div class="klv2-rsec"><div class="klv2-rkvs">`
    + kvCell('今开', fmtQuotePrice(d.open), hiLoCls(d.open, pre))
    + kvCell('昨收', fmtQuotePrice(pre), '')
    + kvCell('最高', fmtQuotePrice(d.high), hiLoCls(d.high, pre))
    + kvCell('最低', fmtQuotePrice(d.low), hiLoCls(d.low, pre))
    + kvCell('振幅', amp, '')
    + kvCell('通道', esc(d.ex_code || '—'), '')
    + `</div></div><div class="klv2-empty">外盘无 A 股五档盘口与逐笔</div>`;
}

const dataSignature = (d) => JSON.stringify([d.ex_code, d.asks, d.bids, d.stats, d.limit_up, d.limit_down, d.open, d.high, d.low, d.last, d.pre_close, d.change_pct, d.ticks]);

export function mountQuoteDrawer(containerEl, store, dataCache, callbacks) {
  if (typeof document === 'undefined' || !containerEl) {
    return { refresh: () => Promise.resolve(null), unmount: () => {} };
  }
  const cbs = typeof callbacks === 'function' ? { onPickPrice: callbacks } : (callbacks || {});
  const doc = containerEl.ownerDocument || document;
  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null);

  let timer = null; let seq = 0; let busy = false; let lastCode = ''; let lastSig = ''; let unmounted = false;
  const isActive = () => { const s = store && store.get ? store.get() : null; return !!(s && s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'quote'); };
  const currentCode = () => { const s = store && store.get ? store.get() : null; return s && s.code ? String(s.code).trim().toUpperCase() : ''; };
  const stopPoll = () => { if (timer) { clearInterval(timer); timer = null; } };
  const startPoll = () => {
    if (timer || unmounted) return;
    timer = setInterval(() => {
      if (unmounted || doc.hidden || !isActive() || !isTradingHours()) return;
      const code = currentCode();
      if (!code || isTiIndex(code)) { stopPoll(); return; }
      load(false);
    }, POLL_MS);
  };

  function fitTicks() {
    const box = containerEl.querySelector('.klv2-q-ticks');
    if (!box) return;
    const rows = box.querySelectorAll('.klv2-q-tk');
    if (!rows.length) return;
    for (let i = 0; i < rows.length; i += 1) rows[i].style.display = '';
    const ch = containerEl.clientHeight;
    if (!ch) return;
    const head = box.querySelector('.klv2-q-tkhead');
    const rowH = rows[0].offsetHeight || 17;
    const avail = ch - Math.max(0, box.offsetTop - containerEl.offsetTop) - (head ? head.offsetHeight : 18) - 12;
    if (avail < rowH * 4) return;
    const fit = Math.max(4, Math.min(rows.length, Math.floor(avail / rowH)));
    for (let i = fit; i < rows.length; i += 1) rows[i].style.display = 'none';
  }

  function renderEmpty(text, timeTxt) {
    lastSig = '';
    containerEl.innerHTML = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>五档盘口</span><span class="klv2-q-time">${esc(timeTxt || '')}</span></div><div class="klv2-empty">${esc(text)}</div></div>`;
  }

  function renderData(d) {
    const hasLv = !!(d && ((Array.isArray(d.asks) && d.asks.length) || (Array.isArray(d.bids) && d.bids.length)));
    if (!hasLv) {
      if (d && isGlobalIndex(currentCode())) {
        if (!isNum(d.last)) { renderEmpty('外盘暂无行情', d.quote_time || ''); return; }
        const sig = 'g|' + dataSignature(d);
        if (sig === lastSig) return;
        lastSig = sig;
        containerEl.innerHTML = buildGlobalQuoteHtml(d);
        return;
      }
      renderEmpty('暂无盘口', d && d.quote_time ? d.quote_time : '');
      return;
    }
    const sig = dataSignature(d);
    if (sig === lastSig) {
      const tEl = containerEl.querySelector('.klv2-q-time');
      if (tEl) tEl.textContent = d.quote_time || '';
      return;
    }
    lastSig = sig;
    containerEl.innerHTML = buildQuoteHtml(d);
    fitTicks();
  }

  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    const code = currentCode();
    if (!code) { renderEmpty('未选择标的'); return Promise.resolve(null); }
    if (isTiIndex(code)) { stopPoll(); renderEmpty('板块指数暂无盘口'); return Promise.resolve(null); }
    if (!force && doc.hidden) return Promise.resolve(null);
    if (busy && !force) return Promise.resolve(null);
    if (!dataCache || typeof dataCache.getQuote5 !== 'function') { renderEmpty('盘口数据源不可用'); return Promise.resolve(null); }
    if (code !== lastCode) { lastCode = code; lastSig = ''; renderEmpty('获取五档…', '加载中'); }
    busy = true;
    const my = ++seq;
    return dataCache.getQuote5(code, { force: !!force, scope: SCOPE })
      .then((d) => { if (!unmounted && my === seq && isActive() && currentCode() === code) { renderData(d); return d; } return null; })
      .catch((err) => {
        if (err && err.name === 'AbortError') return null;
        if (!unmounted && my === seq && isActive() && currentCode() === code) renderEmpty('暂无盘口');
        return null;
      })
      .finally(() => { if (my === seq) busy = false; });
  }

  function syncState(force) {
    if (unmounted) return;
    if (!isActive()) { stopPoll(); if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE); return; }
    const code = currentCode();
    if (!code) { stopPoll(); renderEmpty('未选择标的'); return; }
    if (isTiIndex(code)) { stopPoll(); lastCode = code; renderEmpty('板块指数暂无盘口'); return; }
    const codeChanged = code !== lastCode;
    if (codeChanged) { lastSig = ''; if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE); }
    load(!!force || codeChanged);
    startPoll();
  }

  function triggerPick(row) {
    if (!row || typeof cbs.onPickPrice !== 'function') return;
    const price = Number(row.getAttribute('data-qprice'));
    if (!Number.isFinite(price) || price <= 0) return;
    cbs.onPickPrice({ side: row.getAttribute('data-qside') === 'sell' ? 'sell' : 'buy', price, level: row.getAttribute('data-qlevel') || '' });
  }

  const onClick = (ev) => { const r = ev.target && ev.target.closest ? ev.target.closest('.klv2-q-row[data-qprice]') : null; if (r && containerEl.contains(r)) triggerPick(r); };
  const onKeyDown = (ev) => {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    const r = ev.target && ev.target.closest ? ev.target.closest('.klv2-q-row[data-qprice]') : null;
    if (r && containerEl.contains(r)) { ev.preventDefault(); triggerPick(r); }
  };
  const onVis = () => { if (!unmounted && !doc.hidden && isActive() && isTradingHours()) load(false); };

  containerEl.addEventListener('click', onClick);
  containerEl.addEventListener('keydown', onKeyDown);
  doc.addEventListener('visibilitychange', onVis);

  let ro = null; let roRaf = 0;
  const scheduleFit = () => { if (roRaf || unmounted) return; const rAF = (win && win.requestAnimationFrame) || ((fn) => setTimeout(fn, 16)); roRaf = rAF(() => { roRaf = 0; if (!unmounted && isActive()) fitTicks(); }); };
  if (typeof ResizeObserver === 'function') { ro = new ResizeObserver(scheduleFit); ro.observe(containerEl); }
  else if (win && win.addEventListener) win.addEventListener('resize', scheduleFit);

  const unsub = (store && store.on) ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], () => syncState(false)) : () => {};
  syncState(false);

  return {
    refresh: (force) => load(!!force),
    unmount() {
      if (unmounted) return;
      unmounted = true; seq += 1; stopPoll(); unsub();
      if (roRaf && win && win.cancelAnimationFrame) win.cancelAnimationFrame(roRaf);
      containerEl.removeEventListener('click', onClick);
      containerEl.removeEventListener('keydown', onKeyDown);
      doc.removeEventListener('visibilitychange', onVis);
      if (ro) { try { ro.disconnect(); } catch (e) { /* 忽略 */ } ro = null; }
      else if (win && win.removeEventListener) win.removeEventListener('resize', scheduleFit);
      if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE);
    },
  };
}
