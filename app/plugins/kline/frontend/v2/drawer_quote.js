/**
 * K线 v2 右侧检查器 · 盘口 Tab（五档买卖能量条 + 关键指标 + 3s 逐笔成交，纯 ESM，零裸色值）。
 */
import { isGlobalIndex, isTiIndex } from './store.js?v=0.9.72';
import { isTradingHours } from './data_cache.js?v=0.9.72';
import { esc, fmt, fmtPct, num, rafRun, rafStop } from './theme.js?v=0.9.72';

const POLL_MS = 3000, MAX_TICKS = 30, SCOPE = 'drawer_quote';
export const fmtQuotePrice = (p) => fmt(p);
export function fmtQuoteVol(v) { const n = num(v); return !(n > 0) ? '—' : (n >= 1e8 ? `${(n / 1e8).toFixed(2)}亿` : (n >= 1e4 ? `${(n / 1e4).toFixed(1)}万` : String(Math.round(n)))); }
const fmtSigned = (v) => { const n = num(v); return n == null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(2)}`; };
export function quotePriceCls(p, pre) { const pn = num(p), pr = num(pre); return (pn == null || !pr) ? 'is-flat' : (pn > pr ? 'is-up' : (pn < pr ? 'is-down' : 'is-flat')); }
const hiLoCls = (p, pre) => { const pn = num(p), pr = num(pre); return (pn == null || !pr) ? 'is-flat' : (pn > pr ? 'is-up' : 'is-down'); };
const barCls = (p, pre) => { const c = quotePriceCls(p, pre); return (c === 'is-up' || c === 'is-down') ? c : ''; };
const kvCell = (k, v, cls = '') => `<div class="klv2-rkv"><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv${cls ? ` ${cls}` : ''}">${v}</span></div>`;
const ratioBarCell = (k, v, bCls, pct) => `<div class="klv2-rkv" style="flex-direction:column;align-items:stretch;gap:2px">${kvCell(k, v)}<span class="klv2-q-barwrap"><i class="klv2-q-bar ${bCls}" style="width:${pct}%"></i></span></div>`;
const calcAmp = (d, pre) => { const hi = num(d.high), lo = num(d.low), pr = num(pre); return (hi != null && lo != null && pr > 0) ? `${(((hi - lo) / pr) * 100).toFixed(2)}%` : '—'; };
const quoteHeadHtml = (title, tm, d, pcls) => `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>${title}</span><span class="klv2-q-time">${esc(tm)}</span></div><div class="klv2-quote" style="justify-content:space-between;align-items:baseline"><span class="klv2-price ${pcls}">${fmt(d.last)}</span><span class="klv2-chg ${pcls}">${fmtSigned(d.change)} ${fmtPct(d.change_pct)}</span></div></div>`;

function levelRowHtml(label, side, lv, pre, maxv) {
  const px = num(lv?.price); if (px == null) return '';
  const pct = Math.max(2, Math.round(((num(lv.vol) || 0) / maxv) * 100));
  return `<div class="klv2-q-row" role="button" tabindex="0" data-qside="${side}" data-qprice="${px.toFixed(3)}" data-qlevel="${esc(label)}" title="点击按此价${side === 'buy' ? '买入' : '卖出'}"><span class="klv2-q-k">${esc(label)}</span><span class="klv2-q-p ${quotePriceCls(px, pre)}">${fmt(px)}</span><span class="klv2-q-barwrap"><i class="klv2-q-bar ${barCls(px, pre)}" style="width:${pct}%"></i></span><span class="klv2-q-v">${fmtQuoteVol(lv.vol)}</span></div>`;
}
function ticksHtml(ticks, pre) {
  if (!Array.isArray(ticks) || !ticks.length) return '<div class="klv2-empty">暂无成交</div>';
  const list = ticks.slice(0, MAX_TICKS), maxv = list.reduce((m, t) => Math.max(m, num(t?.vol) || 0), 1);
  return list.map((t) => {
    const it = t || {}, [ch, cls] = it.side === 'buy' ? ['B', 'is-up'] : (it.side === 'sell' ? ['S', 'is-down'] : ['·', 'is-flat']);
    const big = (num(it.vol) || 0) >= maxv * 0.3 ? 'is-big' : '', nCnt = num(it.n);
    return `<div class="klv2-q-tk"><span class="is-flat">${esc(it.t || '')}</span><span class="${quotePriceCls(it.price, pre)}" style="text-align:right">${fmt(it.price)}</span><span class="${big}" style="text-align:right">${fmtQuoteVol(it.vol)}</span><span class="${cls}" style="text-align:center">${ch}</span><span class="is-flat" style="text-align:right">${nCnt != null ? Math.round(nCnt) : '—'}</span></div>`;
  }).join('');
}
function buildQuoteHtml(d) {
  const pre = d.pre_close, asks = Array.isArray(d.asks) ? d.asks : [], bids = Array.isArray(d.bids) ? d.bids : [];
  const maxv = asks.concat(bids).reduce((m, lv) => Math.max(m, num(lv?.vol) || 0), 1);
  const book = asks.map((lv, i) => levelRowHtml(`卖${i + 1}`, 'buy', lv, pre, maxv)).reverse().join('') + '<div class="klv2-q-hr"></div>' + bids.map((lv, j) => levelRowHtml(`买${j + 1}`, 'sell', lv, pre, maxv)).join('');
  const s = d.stats || {}, vr = num(s.vol_ratio), turn = num(s.turnover), outerN = num(s.outer) || 0, innerN = num(s.inner) || 0, oiSum = outerN + innerN, outerPct = oiSum > 0 ? Math.round((outerN / oiSum) * 100) : 0;
  const kvs = [['涨停', fmt(d.limit_up), 'is-up'], ['跌停', fmt(d.limit_down), 'is-down'], ['最高', fmt(d.high), hiLoCls(d.high, pre)], ['最低', fmt(d.low), hiLoCls(d.low, pre)], ['昨收', fmt(pre)], ['换手', turn != null ? `${turn.toFixed(2)}%` : '—'], ['总量', fmtQuoteVol(s.total_vol)], ['现量', fmtQuoteVol(s.now_vol)], ['量比', vr == null ? '—' : vr.toFixed(2), vr != null && vr < 1 ? 'is-warn' : ''], ['振幅', calcAmp(d, pre)]];
  return quoteHeadHtml('五档盘口', d.quote_time || '', d, quotePriceCls(d.last, pre))
    + `<div class="klv2-rsec" style="gap:2px">${book}</div><div class="klv2-rsec"><div class="klv2-rkvs">${kvs.map(([k, v, c]) => kvCell(k, v, c)).join('')}${ratioBarCell('外盘', fmtQuoteVol(s.outer), 'is-up', outerPct)}${ratioBarCell('内盘', fmtQuoteVol(s.inner), 'is-down', oiSum > 0 ? 100 - outerPct : 0)}</div></div>`
    + `<div class="klv2-rsec klv2-q-ticks" style="gap:2px"><div class="klv2-q-tkhead"><span>时间</span><span style="text-align:right">价</span><span style="text-align:right">量</span><span style="text-align:center">向</span><span style="text-align:right">笔</span></div>${ticksHtml(d.ticks, pre)}</div>`;
}
function buildGlobalQuoteHtml(d) {
  const pre = d.pre_close, kvs = [['今开', fmt(d.open), hiLoCls(d.open, pre)], ['昨收', fmt(pre)], ['最高', fmt(d.high), hiLoCls(d.high, pre)], ['最低', fmt(d.low), hiLoCls(d.low, pre)], ['振幅', calcAmp(d, pre)], ['通道', esc(d.ex_code || '—')]];
  return quoteHeadHtml('外盘行情', d.quote_time || d.asof || '', d, quotePriceCls(d.last, pre)) + `<div class="klv2-rsec"><div class="klv2-rkvs">${kvs.map(([k, v, c]) => kvCell(k, v, c)).join('')}</div></div><div class="klv2-empty">外盘无 A 股五档盘口与逐笔</div>`;
}
const dataSignature = (d) => JSON.stringify([d.ex_code, d.asks, d.bids, d.stats, d.limit_up, d.limit_down, d.open, d.high, d.low, d.last, d.pre_close, d.change_pct, d.ticks]);

export function mountQuoteDrawer(containerEl, store, dataCache, callbacks) {
  if (typeof document === 'undefined' || !containerEl) return { refresh: () => Promise.resolve(null), unmount: () => {} };
  const cbs = typeof callbacks === 'function' ? { onPickPrice: callbacks } : (callbacks || {}), doc = containerEl.ownerDocument || document, win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
  let timer = null, seq = 0, busy = false, lastCode = '', lastSig = '', unmounted = false, ro = null, roRaf = 0;
  const sGet = () => store?.get?.() || null, isActive = () => { const s = sGet(); return !!(s?.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'quote'); };
  const currentCode = () => String(sGet()?.code || '').trim().toUpperCase(), stopPoll = () => { if (timer) { clearInterval(timer); timer = null; } };
  const startPoll = () => { if (!timer && !unmounted) timer = setInterval(() => { if (unmounted || doc.hidden || !isActive() || !isTradingHours()) return; const c = currentCode(); if (!c || isTiIndex(c)) { stopPoll(); return; } load(false); }, POLL_MS); };
  const renderEmpty = (text, timeTxt = '') => { lastSig = ''; containerEl.innerHTML = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>五档盘口</span><span class="klv2-q-time">${esc(timeTxt)}</span></div><div class="klv2-empty">${esc(text)}</div></div>`; };

  function fitTicks() {
    const box = containerEl.querySelector('.klv2-q-ticks'), rows = box?.querySelectorAll('.klv2-q-tk'); if (!rows?.length) return;
    rows.forEach((r) => { r.style.display = ''; });
    const ch = containerEl.clientHeight; if (!ch) return;
    const head = box.querySelector('.klv2-q-tkhead'), rowH = rows[0].offsetHeight || 17, avail = ch - Math.max(0, box.offsetTop - containerEl.offsetTop) - (head?.offsetHeight || 18) - 12;
    if (avail < rowH * 4) return;
    for (let i = Math.max(4, Math.min(rows.length, Math.floor(avail / rowH))); i < rows.length; i += 1) rows[i].style.display = 'none';
  }
  function renderData(d) {
    if (!d?.asks?.length && !d?.bids?.length) {
      if (d && isGlobalIndex(currentCode())) {
        if (num(d.last) == null) return renderEmpty('外盘暂无行情', d.quote_time || '');
        const sig = `g|${dataSignature(d)}`; if (sig === lastSig) return;
        lastSig = sig; containerEl.innerHTML = buildGlobalQuoteHtml(d); return;
      }
      return renderEmpty('暂无盘口', d?.quote_time || '');
    }
    const sig = dataSignature(d);
    if (sig === lastSig) { const tEl = containerEl.querySelector('.klv2-q-time'); if (tEl) tEl.textContent = d.quote_time || ''; return; }
    lastSig = sig; containerEl.innerHTML = buildQuoteHtml(d); fitTicks();
  }
  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    const code = currentCode();
    if (!code || isTiIndex(code)) { if (code) stopPoll(); renderEmpty(code ? '板块指数暂无盘口' : '未选择标的'); return Promise.resolve(null); }
    if (!force && (doc.hidden || busy)) return Promise.resolve(null);
    if (typeof dataCache?.getQuote5 !== 'function') { renderEmpty('盘口数据源不可用'); return Promise.resolve(null); }
    if (code !== lastCode) { lastCode = code; lastSig = ''; renderEmpty('获取五档…', '加载中'); }
    busy = true; const my = ++seq;
    return dataCache.getQuote5(code, { force: !!force, scope: SCOPE })
      .then((d) => { if (!unmounted && my === seq && isActive() && currentCode() === code) { renderData(d); return d; } return null; })
      .catch((err) => { if (err?.name !== 'AbortError' && !unmounted && my === seq && isActive() && currentCode() === code) renderEmpty('暂无盘口'); return null; })
      .finally(() => { if (my === seq) busy = false; });
  }
  function syncState(force) {
    if (unmounted) return;
    if (!isActive()) { stopPoll(); dataCache?.abortScope?.(SCOPE); return; }
    const code = currentCode();
    if (!code || isTiIndex(code)) { stopPoll(); if (code) lastCode = code; renderEmpty(code ? '板块指数暂无盘口' : '未选择标的'); return; }
    const codeChanged = code !== lastCode;
    if (codeChanged) { lastSig = ''; dataCache?.abortScope?.(SCOPE); }
    load(!!force || codeChanged); startPoll();
  }
  function pickFrom(ev) {
    const row = ev.target?.closest?.('.klv2-q-row[data-qprice]');
    if (!row || !containerEl.contains(row) || typeof cbs.onPickPrice !== 'function') return false;
    const price = num(row.getAttribute('data-qprice')); if (!(price > 0)) return false;
    cbs.onPickPrice({ side: row.getAttribute('data-qside') === 'sell' ? 'sell' : 'buy', price, level: row.getAttribute('data-qlevel') || '' }); return true;
  }
  const onClick = (ev) => { pickFrom(ev); }, onKeyDown = (ev) => { if ((ev.key === 'Enter' || ev.key === ' ') && pickFrom(ev)) ev.preventDefault(); };
  const onVis = () => { if (!unmounted && !doc.hidden && isActive() && isTradingHours()) load(false); };
  const scheduleFit = () => { if (!roRaf && !unmounted) roRaf = rafRun(() => { roRaf = 0; if (!unmounted && isActive()) fitTicks(); }); };
  containerEl.addEventListener('click', onClick); containerEl.addEventListener('keydown', onKeyDown); doc.addEventListener('visibilitychange', onVis);
  if (typeof ResizeObserver === 'function') { ro = new ResizeObserver(scheduleFit); ro.observe(containerEl); } else win?.addEventListener?.('resize', scheduleFit);
  const unsub = store?.on ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], () => syncState(false)) : () => {};
  syncState(false);
  return {
    refresh: (force) => load(!!force),
    unmount() { if (unmounted) return; unmounted = true; seq += 1; stopPoll(); unsub(); rafStop(roRaf); roRaf = 0; containerEl.removeEventListener('click', onClick); containerEl.removeEventListener('keydown', onKeyDown); doc.removeEventListener('visibilitychange', onVis); if (ro) { try { ro.disconnect(); } catch {} ro = null; } else win?.removeEventListener?.('resize', scheduleFit); dataCache?.abortScope?.(SCOPE); },
  };
}
