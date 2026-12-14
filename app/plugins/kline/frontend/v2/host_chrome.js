/**
 * K线 v2 工作台 DOM 骨架、40px 顶栏、左侧画线栏/列表抽屉、内联 HUD、键盘精灵搜股与内部 Toast。
 * 纯 ESM，Node 可导入；100% 复用 styles.js (.klv2-*) 与 themes.css 语义 token，零裸色值。
 */

import { DRAW_TOOLS } from './drawings.js?v=0.9.72';
import { DRAW_ACT_SVGS } from './drawings_ui.js?v=0.9.72';
import { isIntradayPeriod, isStockCode, MINUTE_PERIODS } from './store.js?v=0.9.72';
import { ratioText } from './data_cache.js?v=0.9.72';

const POP_ID = 'klv2-popover', SEARCH_ID = 'klv2-search', TOAST_ID = 'klv2-toast', LS_RECENT = 'shell_recent_v1';
const MIN_LABELS = Object.freeze({ m60: '60分', m30: '30分', m15: '15分', m5: '5分', m1: '1分' });
const RIGHT_TABS = Object.freeze([['overview', '概览'], ['quote', '盘口'], ['score', '体检'], ['f10', 'F10'], ['order', '下单']]);
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const fmtPx = (v) => { const n = num(v); return n == null ? '—' : n.toFixed(2); };
const fmtPct = (v) => { const n = num(v); return n == null ? '—' : ((n > 0 ? '+' : '') + n.toFixed(2) + '%'); };
const toneCls = (v) => { const n = num(v); return n == null ? '' : (n > 0 ? 'is-up' : (n < 0 ? 'is-down' : '')); };
const shortCode = (c) => { const s = String(c || '').trim().toUpperCase(); return /^\d{6}\.(SH|SZ|BJ)$/.test(s) ? s.slice(0, 6) : s; };
const lsGet = (k) => { try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; } catch (e) { return null; } };
const normItem = (it) => (typeof it === 'string' ? { code: it.trim().toUpperCase(), name: '' } : (it && it.code ? { code: String(it.code).trim().toUpperCase(), name: String(it.name || '').trim() } : null));

export function fmtDate8(d8) {
  const s = String(d8 || '').replace(/\D/g, '');
  return s.length >= 8 ? (s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8)) : String(d8 || '');
}
export function describeIntradayEmpty(data, intradayDate) {
  const d8 = String(intradayDate || (data && data.date) || '').replace(/\D/g, '').slice(0, 8);
  const dTxt = d8.length === 8 ? fmtDate8(d8) : '';
  const isHist = !!intradayDate;
  const title = isHist && dTxt ? `暂无历史分时（${dTxt}）` : '暂无分时数据';
  const rawReason = data && data.reason ? String(data.reason).trim() : '';
  const body = rawReason || (isHist
    ? `${dTxt ? dTxt + ' ' : ''}未获取到历史分时数据（eltdx 服务器未收录该日分钟数据，或当日停牌/非交易日）`
    : '当前标的暂无分时数据（可能休市、停牌或行情源暂不可用）');
  return { title, body, isHist, dTxt };
}
export function fmtHudAmt(v) {
  const n = num(v); if (n == null) return '—';
  const a = Math.abs(n);
  return a >= 1e8 ? (n / 1e8).toFixed(2) + '亿' : (a >= 1e4 ? (n / 1e4).toFixed(1) + '万' : n.toFixed(0));
}
export function fmtSignedAmt(v, unit) {
  const n = num(v); if (n == null) return '';
  const sign = n > 0 ? '+' : (n < 0 ? '-' : ''), a = Math.abs(n);
  if (unit === 'volume') { const l = a / 100; return sign + (l >= 1e4 ? (l / 1e4).toFixed(1) + '万手' : Math.round(l) + '手'); }
  return sign + (a >= 1e8 ? (a / 1e8).toFixed(2) + '亿' : (a >= 1e4 ? (a / 1e4).toFixed(1) + '万' : a.toFixed(0)));
}
export function deriveBackLabel(doc, win) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  const w = win || (typeof window !== 'undefined' ? window : null);
  const stack = w && w.__v2Overlay && Array.isArray(w.__v2Overlay.stack) ? w.__v2Overlay.stack : [];
  const kIdx = stack.lastIndexOf('kline');
  const under = kIdx > 0 ? stack[kIdx - 1] : (kIdx < 0 && stack.length ? stack[stack.length - 1] : '');
  if (under === 'sector') return '← 返回板块详情';
  if (under === 'compare') return '← 返回多股并列';
  if (d) {
    const sm = d.getElementById('sector-modal');
    if (sm && sm.isConnected && sm.style.display !== 'none') return '← 返回板块详情';
    const mt = d.getElementById('main-title');
    const title = mt ? String(mt.textContent || '').trim() : '';
    if (title && title !== '面板') return '← 返回' + title;
  }
  return '← 返回';
}
function clampUnder(pop, anchor, win) {
  if (!pop || !win) return;
  const r = anchor?.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: 160, bottom: 44 };
  let minY = 8;
  try { const hv = parseFloat(win.getComputedStyle?.(win.document?.documentElement)?.getPropertyValue('--sim-hud-h')); if (Number.isFinite(hv) && hv > 0) minY = hv + 8; } catch (e) {}
  pop.style.left = '0px'; pop.style.top = '0px';
  const pr = pop.getBoundingClientRect();
  pop.style.left = Math.min(Math.max(8, r.left), Math.max(8, (win.innerWidth || 1280) - pr.width - 8)) + 'px';
  pop.style.top = Math.min(Math.max(minY, r.bottom + 6), Math.max(minY, (win.innerHeight || 800) - pr.height - 8)) + 'px';
}

export function createHostChrome(store, dataCache, handlers) {
  const h = handlers || {}, doc = h.doc || (typeof document !== 'undefined' ? document : null);
  if (!doc) {
    const noop = () => {};
    return {
      root: null, els: {}, syncAll: noop, updateQuote: noop, setWatchActive: noop, setDrawState: noop,
      setBusy: noop, pulsePane: noop, renderCandleHud: noop, renderIntradayHud: noop, setFootNote: noop, setNotice: noop,
      renderList: noop, syncListActive: noop, openSearch: noop, closeSearch: noop, isSearchOpen: () => false,
      openMinutePopover: noop, openIntradayPopover: noop, closePopovers: noop, isMinutePopOpen: () => false,
      setHeaderMeta: noop, setBlindMask: noop, getChromePolicy: () => ({}), getHeaderName: () => '',
      showToast: noop, destroy: noop,
    };
  }
  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null), embedded = !!h.embedded;
  const customD = h.customDrawer || null;
  let policy = Object.assign({ hideWatch: false, hideCompare: false, hideSplit: false, hideBack: embedded, hideSearch: false, blindMask: false }, h.chromePolicy || {});
  let headerMeta = null;
  const cleanups = [];
  const on = (el, ev, fn, opt) => { if (!el) return; el.addEventListener(ev, fn, opt); cleanups.push(() => el.removeEventListener(ev, fn, opt)); };

  const root = doc.createElement('div');
  if (!embedded) root.id = 'klineModal';
  root.className = (embedded ? 'klv2 is-embedded' : 'klv2') + (customD ? ' is-custom-drawer' : '') + (customD && customD.keepInSplit !== false ? ' is-keep-split' : '') + ' notranslate';
  if (customD && Number(customD.width) > 0) root.style.setProperty('--klv2-rdrawer-w', Math.round(Number(customD.width)) + 'px');
  root.setAttribute('translate', 'no');
  root.setAttribute('data-mode', 'single'); root.style.display = embedded ? 'flex' : 'none';
  const drawHtml = DRAW_TOOLS.map((t, i) => ((i > 0 && t.group !== DRAW_TOOLS[i - 1].group) ? '<span class="klv2-draw-sep"></span>' : '')
    + `<button type="button" class="klv2-draw-btn" data-draw-tool="${esc(t.id)}" title="${esc(t.label)}">${t.icon}</button>`).join('');
  const rtabsHtml = RIGHT_TABS.map(([k, lb]) => `<button type="button" class="klv2-rtab" role="tab" data-rtab="${k}" aria-selected="false">${lb}</button>`).join('');

  root.innerHTML = `<div class="klv2-prog" data-el="prog"></div><header class="klv2-head">`
    + `<div class="klv2-hgrp is-id"><button type="button" class="klv2-back" data-act="back"${embedded ? ' hidden' : ''}>← 返回</button>`
    + `<button type="button" class="klv2-stock-btn" data-act="search" title="搜股 / 切换标的 (/ 或数字键 · Ctrl+K)"><span class="klv2-name" data-el="name">—</span><span class="klv2-code" data-el="code"></span><span class="klv2-meta-badge" data-el="metaBadge" hidden></span><span class="klv2-caret">▾</span></button>`
    + `<div class="klv2-quote"><span class="klv2-price" data-el="price">—</span><span class="klv2-chg" data-el="chg">—</span></div>`
    + `<span class="klv2-hist-pill" data-el="histPill" hidden><span data-el="histTxt"></span><button type="button" data-act="hist-today">回今日</button></span></div><span class="klv2-hsep"></span>`
    + `<div class="klv2-hgrp"><div class="klv2-seg" role="group" aria-label="周期">`
    + `<button type="button" class="klv2-seg-btn" data-period="t" title="分时 (Space · 滚轮切1-10日/放大详情 · ←→切日期)">分时</button>`
    + `<button type="button" class="klv2-seg-btn" data-period="d" title="日线 (D)">日线</button><button type="button" class="klv2-seg-btn" data-period="w" title="周线 (W)">周线</button>`
    + `<button type="button" class="klv2-seg-btn" data-act="min-btn" title="分钟线 (点击▾或右键选周期)"><span data-el="minLbl">15分</span><span class="klv2-caret" data-act="min-pop"> ▾</span></button></div>`
    + `<div class="klv2-seg" role="group" aria-label="视图模式"><button type="button" class="klv2-seg-btn" data-mode="single">单图</button>`
    + `<button type="button" class="klv2-seg-btn" data-mode="split" title="分屏 (S · 右键切左右/上下)">分屏</button><button type="button" class="klv2-seg-btn" data-mode="compare" title="多股并列 (G)">并列</button></div></div><span class="klv2-hsep"></span>`
    + `<div class="klv2-hgrp"><button type="button" class="klv2-hbtn" data-act="ind" title="指标与双模板 (右键切①/②)">指标① ▾</button>`
    + `<button type="button" class="klv2-hbtn" data-act="layers" title="图层与视图">图层 ▾</button><button type="button" class="klv2-hbtn" data-act="ai-diag" title="AI 深度诊断当前标的">✨ AI</button></div><span class="klv2-hspacer"></span>`
    + `<div class="klv2-hgrp"><button type="button" class="klv2-icon-btn is-star" data-act="watch" title="自选分组">☆</button>`
    + `<button type="button" class="klv2-icon-btn" data-act="refresh" title="强制刷新 (R)">↻</button><span class="klv2-hsep"></span>`
    + `<button type="button" class="klv2-icon-btn" data-act="toggle-list" title="左侧列表 (L)">☰</button>`
    + `<button type="button" class="klv2-icon-btn" data-act="toggle-right" title="右侧信息抽屉 (I)">◧</button>`
    + `<button type="button" class="klv2-icon-btn" data-act="toggle-focus" title="专注模式 (F)">⤢</button></div></header>`
    + `<div class="klv2-body" data-el="body"><aside class="klv2-draw-rail" data-el="drawRail" aria-label="画线工具栏">${drawHtml}<span class="klv2-draw-sep"></span>`
    + `<button type="button" class="klv2-draw-btn" data-draw-act="label" title="本票标签">${DRAW_ACT_SVGS.label}</button><button type="button" class="klv2-draw-btn" data-draw-act="magnet" title="OHLC 磁吸 (按住 Shift 临时磁吸)">${DRAW_ACT_SVGS.magnet}</button>`
    + `<button type="button" class="klv2-draw-btn" data-draw-act="pin" title="连续画线（保持当前工具）">${DRAW_ACT_SVGS.pin}</button><button type="button" class="klv2-draw-btn" data-draw-act="undo" title="撤回划线 (Ctrl+Z)" disabled>${DRAW_ACT_SVGS.undo}</button>`
    + `<button type="button" class="klv2-draw-btn is-on" data-draw-act="visible" title="显隐画线">${DRAW_ACT_SVGS.visible}</button><button type="button" class="klv2-draw-btn is-danger" data-draw-act="clear" title="清空本票画线">${DRAW_ACT_SVGS.clear}</button>`
    + `<span class="klv2-draw-spacer"></span><button type="button" class="klv2-draw-btn is-toggle" data-draw-act="collapse" title="收起/展开画线栏">${DRAW_ACT_SVGS.collapse}</button></aside>`
    + `<aside class="klv2-list-drawer" data-el="listDrawer" aria-label="标的列表"><div class="klv2-list-hd"><span class="klv2-list-title">列表</span><span class="klv2-list-cnt" data-el="listCnt">0/0</span>`
    + `<span class="klv2-list-acts"><button type="button" class="klv2-mini-btn" data-list-act="sort">原序</button><button type="button" class="klv2-mini-btn" data-list-act="compare">◫并列</button></span></div><div class="klv2-list-body" data-el="listBody"></div></aside>`
    + `<section class="klv2-stage" data-el="stage" data-mode="single">`
    + `<div${embedded ? '' : ' id="klv2CandlePane"'} class="klv2-pane klv2-candle-pane"><div class="klv2-hud" data-el="candleHud"><div class="klv2-hud-row is-top"><div class="klv2-hud-ohlc" data-el="candleHudLine1" hidden></div><div class="klv2-hud-ind" data-el="candleHudLine2" hidden></div></div><div class="klv2-hud-row is-meta"><button type="button" class="klv2-hud-score" data-el="candleHudScore" hidden></button><div class="klv2-hud-boards" data-el="candleBoards" hidden></div></div></div><button type="button" class="klv2-chips-fab" data-act="toggle-chips" aria-pressed="false" title="筹码分布（点击开关）" hidden><i class="klv2-chips-dot"></i><span>筹码</span></button></div>`
    + `<div class="klv2-split-resizer" data-el="resizer" hidden></div>`
    + `<div class="klv2-split-right" data-el="splitRight" hidden><div class="klv2-split-info" data-el="splitInfo" hidden></div><div class="klv2-split-vresizer" data-el="vResizer" hidden></div>`
    + `<div${embedded ? '' : ' id="klv2IntradayPane"'} class="klv2-pane klv2-intraday-pane" hidden><div class="klv2-split-intra-hd" data-el="splitIntraHd" hidden><span class="klv2-si-title" data-el="splitIntraTitle">今日分时</span><span class="klv2-si-acts"><button type="button" class="klv2-mini-btn" data-act="split-intra-ind" title="分时指标设置">分时指标 ▾</button><button type="button" class="klv2-mini-btn" data-act="split-today" hidden>回今日</button><button type="button" class="klv2-mini-btn" data-act="split-lock" title="锁定复盘日期：切股保留同一日分时">🔓 锁日期</button></span></div><div class="klv2-hud" data-el="intraHud"><div class="klv2-hud-ohlc" data-el="intraHudLine1" hidden></div><div class="klv2-hud-boards" data-el="intraBoards" hidden></div><button type="button" class="klv2-hud-score" data-el="intraHudScore" hidden></button></div></div></div>`
    + `<div${embedded ? '' : ' id="klv2ComparePane"'} class="klv2-pane klv2-compare-pane" hidden></div>`
    + `<div class="klv2-foot-note" data-el="footNote" hidden></div><div class="klv2-notice" data-el="notice" hidden></div><button type="button" class="klv2-focus-exit" data-act="exit-focus">退出专注 (F / Esc)</button></section>`
    + `<aside class="klv2-right-drawer" data-el="rightDrawer" aria-label="右侧检查器"><div class="klv2-rtabs" role="tablist">${rtabsHtml}</div>`
    + `<div class="klv2-rbody" data-rpanel="overview" hidden></div><div class="klv2-rbody" data-rpanel="quote" hidden></div><div class="klv2-rbody" data-rpanel="score"></div><div class="klv2-rbody" data-rpanel="f10" hidden></div><div class="klv2-rbody" data-rpanel="order" hidden></div>`
    + `<div class="klv2-custom-drawer-body" data-el="customDrawerBody"${customD ? '' : ' hidden'}></div></aside></div>`;

  const parent = h.container || doc.body;
  if (parent) parent.appendChild(root);

  const q = (sel) => root.querySelector(sel);
  const els = {
    prog: q('[data-el="prog"]'), head: q('.klv2-head'), body: q('[data-el="body"]'),
    backBtn: q('[data-act="back"]'), nameEl: q('[data-el="name"]'), codeEl: q('[data-el="code"]'), metaBadge: q('[data-el="metaBadge"]'),
    priceEl: q('[data-el="price"]'), chgEl: q('[data-el="chg"]'), histPill: q('[data-el="histPill"]'), histTxt: q('[data-el="histTxt"]'),
    intraBtn: q('[data-period="t"]'), intraLbl: q('[data-el="intraLbl"]'), dailyBtn: q('[data-period="d"]'), weeklyBtn: q('[data-period="w"]'),
    minBtn: q('[data-act="min-btn"]'), minLbl: q('[data-el="minLbl"]'), modeSeg: q('.klv2-seg[aria-label="视图模式"]'), splitBtn: q('.klv2-seg-btn[data-mode="split"]'), compareBtn: q('.klv2-seg-btn[data-mode="compare"]'), indBtn: q('[data-act="ind"]'), layersBtn: q('[data-act="layers"]'), aiBtn: q('[data-act="ai-diag"]'),
    watchBtn: q('[data-act="watch"]'), refreshBtn: q('[data-act="refresh"]'), listBtn: q('[data-act="toggle-list"]'),
    rightBtn: q('[data-act="toggle-right"]'), focusBtn: q('[data-act="toggle-focus"]'), focusExitBtn: q('[data-act="exit-focus"]'), drawRail: q('[data-el="drawRail"]'),
    listDrawer: q('[data-el="listDrawer"]'), listCnt: q('[data-el="listCnt"]'), listBody: q('[data-el="listBody"]'), listSortBtn: q('[data-list-act="sort"]'),
    stage: q('[data-el="stage"]'), intradayPane: q('.klv2-intraday-pane'), candlePane: q('.klv2-candle-pane'), comparePane: q('.klv2-compare-pane'),
    resizer: q('[data-el="resizer"]'), splitRight: q('[data-el="splitRight"]'), splitInfo: q('[data-el="splitInfo"]'), vResizer: q('[data-el="vResizer"]'),
    splitIntraHd: q('[data-el="splitIntraHd"]'), splitIntraTitle: q('[data-el="splitIntraTitle"]'),
    splitTodayBtn: q('[data-act="split-today"]'), splitLockBtn: q('[data-act="split-lock"]'),
    intraHud: q('[data-el="intraHud"]'), intraHudLine1: q('[data-el="intraHudLine1"]'), intraBoards: q('[data-el="intraBoards"]'), intraHudScore: q('[data-el="intraHudScore"]'),
    candleHud: q('[data-el="candleHud"]'), candleHudLine1: q('[data-el="candleHudLine1"]'), candleHudLine2: q('[data-el="candleHudLine2"]'), candleBoards: q('[data-el="candleBoards"]'), candleHudScore: q('[data-el="candleHudScore"]'), chipsFab: q('[data-act="toggle-chips"]'),
    hudScore: q('[data-el="candleHudScore"]'), footNote: q('[data-el="footNote"]'), notice: q('[data-el="notice"]'), rightDrawer: q('[data-el="rightDrawer"]'),
    customDrawerBody: q('[data-el="customDrawerBody"]'),
    panels: { overview: q('[data-rpanel="overview"]'), quote: q('[data-rpanel="quote"]'), score: q('[data-rpanel="score"]'), f10: q('[data-rpanel="f10"]'), order: q('[data-rpanel="order"]') },
  };

  let busyTimer = 0, toastTimer = 0, popOwner = '', popAnchor = null;
  let listSortMode = 'orig', listBatchKey = '', listSeq = 0, scoreOff = false;
  const listQuotes = Object.create(null), listScores = Object.create(null);
  let searchEl = null, searchIn = null, searchList = null, searchItems = [], searchIdx = 0, searchSeq = 0, searchTimer = 0, toastEl = null;

  const stNow = () => (store && store.get ? store.get() : {});
  const modeAttrOf = (st) => (st.viewMode === 'split' ? (st.splitLayout === 'tb' ? 'split-tb' : 'split-lr') : (st.viewMode || 'single'));

  function showToast(msg, kind) {
    if (!msg || !doc.body) return;
    if (!toastEl || !doc.body.contains(toastEl)) {
      toastEl = doc.getElementById(TOAST_ID) || Object.assign(doc.createElement('div'), { id: TOAST_ID, className: 'klv2-toast' });
      if (!toastEl.parentNode) doc.body.appendChild(toastEl);
    }
    toastEl.className = 'klv2-toast' + (kind === 'err' ? ' is-err' : (kind === 'warn' ? ' is-warn' : ' is-ok'));
    toastEl.textContent = String(msg); toastEl.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastTimer = 0; if (toastEl) toastEl.hidden = true; }, 2400);
  }

  function setBusy(onFlag, immediate) {
    if (busyTimer) { clearTimeout(busyTimer); busyTimer = 0; }
    if (!onFlag) {
      els.prog.classList.remove('is-busy'); els.refreshBtn.classList.remove('is-spin');
      els.candlePane.classList.remove('is-loading'); els.intradayPane.classList.remove('is-loading');
      return;
    }
    const show = () => {
      busyTimer = 0; els.prog.classList.add('is-busy'); els.refreshBtn.classList.add('is-spin');
      if (!els.candlePane.hidden) els.candlePane.classList.add('is-loading');
      if (!els.intradayPane.hidden) els.intradayPane.classList.add('is-loading');
    };
    if (immediate) show(); else busyTimer = setTimeout(show, 120);
  }
  function pulsePane(el) {
    if (!el || el.hidden) return;
    el.classList.remove('is-entering');
    const rAF = (win && win.requestAnimationFrame) || ((fn) => setTimeout(fn, 16));
    rAF(() => { if (el && !el.hidden) el.classList.add('is-entering'); });
  }

  function closePopovers() {
    if (!popOwner) return;
    const pop = doc.getElementById(POP_ID);
    if (pop && pop.dataset.owner === popOwner) { pop.hidden = true; pop.innerHTML = ''; pop.dataset.owner = ''; pop.onclick = null; }
    popOwner = ''; popAnchor = null;
  }
  const isMinutePopOpen = () => {
    if (!popOwner) return false;
    const pop = doc.getElementById(POP_ID);
    return !!(pop && !pop.hidden && pop.dataset.owner === popOwner);
  };
  function openPeriodMenu(owner, anchor, items, curVal, onPick) {
    if (isMinutePopOpen() && popOwner === owner) { closePopovers(); return; }
    let pop = doc.getElementById(POP_ID);
    if (!pop) { pop = Object.assign(doc.createElement('div'), { id: POP_ID, className: 'klv2-pop notranslate' }); pop.setAttribute('translate', 'no'); doc.body.appendChild(pop); }
    popOwner = owner; popAnchor = anchor; pop.dataset.owner = owner;
    pop.innerHTML = items.map(([k, lb]) => `<div class="klv2-pop-row${k === curVal ? ' is-on' : ''}" data-p="${esc(k)}"><span>${esc(lb)}</span><span>${k === curVal ? '✓' : ''}</span></div>`).join('');
    pop.hidden = false; clampUnder(pop, anchor, win);
    pop.onclick = (ev) => { const r = ev.target?.closest?.('[data-p]'); if (r && pop.dataset.owner === owner) { ev.stopPropagation(); closePopovers(); onPick(r.dataset.p); } };
  }
  const openMinutePopover = (anchor) => openPeriodMenu('minute', anchor || els.minBtn, MINUTE_PERIODS.map((p) => [p, MIN_LABELS[p] || p]), stNow().period, (p) => h.onSelectPeriod?.(p));
  const openIntradayPopover = () => {};

  function updateQuote(price, pct) {
    const tone = toneCls(pct);
    els.priceEl.textContent = fmtPx(price); els.priceEl.className = 'klv2-price' + (tone ? ' ' + tone : '');
    els.chgEl.textContent = fmtPct(pct); els.chgEl.className = 'klv2-chg' + (tone ? ' ' + tone : '');
  }
  function setWatchActive(active) {
    els.watchBtn.classList.toggle('is-on', !!active); els.watchBtn.textContent = active ? '★' : '☆';
    els.watchBtn.setAttribute('aria-pressed', active ? 'true' : 'false');
  }
  function setDrawState(info) {
    const o = info || {};
    els.drawRail.querySelectorAll('[data-draw-tool]').forEach((b) => {
      const a = !!o.tool && b.dataset.drawTool === o.tool;
      b.classList.toggle('is-on', a); b.setAttribute('aria-pressed', a ? 'true' : 'false');
    });
    [['magnet', o.magnet], ['pin', o.pin], ['visible', o.visible]].forEach(([k, v]) => {
      const b = els.drawRail.querySelector(`[data-draw-act="${k}"]`);
      if (b && v !== undefined) {
        b.classList.toggle('is-on', !!v); b.setAttribute('aria-pressed', v ? 'true' : 'false');
        if (k === 'visible') b.innerHTML = v ? DRAW_ACT_SVGS.visible : DRAW_ACT_SVGS['visible-off'];
      }
    });
    const ub = els.drawRail.querySelector('[data-draw-act="undo"]');
    if (ub && o.canUndo !== undefined) ub.disabled = !o.canUndo;
  }
  function syncAll() {
    const st = stNow(), ma = modeAttrOf(st), isIntra = isIntradayPeriod(st.period), isMin = MINUTE_PERIODS.indexOf(st.period) >= 0;
    const masked = !!policy.blindMask, keepSplitDrawer = !!(customD && customD.keepInSplit !== false);
    root.setAttribute('data-mode', ma); els.stage.setAttribute('data-mode', ma);
    root.classList.toggle('is-focus', !!st.focusMode); root.classList.toggle('is-blind-mask', masked);
    els.backBtn.hidden = !!(embedded || policy.hideBack);
    if (!els.backBtn.hidden) els.backBtn.textContent = deriveBackLabel(doc, win);
    els.watchBtn.hidden = !!(policy.hideWatch || masked); if (els.aiBtn) els.aiBtn.hidden = !!masked;
    if (els.splitBtn) els.splitBtn.hidden = !!policy.hideSplit;
    if (els.compareBtn) els.compareBtn.hidden = !!policy.hideCompare;
    if (els.modeSeg) els.modeSeg.hidden = !!(policy.hideSplit && policy.hideCompare);
    const listCmp = els.listDrawer.querySelector('[data-list-act="compare"]'); if (listCmp) listCmp.hidden = !!policy.hideCompare;
    if (els.rightBtn && customD && customD.lockOpen !== false) els.rightBtn.hidden = true;
    els.nameEl.textContent = masked ? ((headerMeta && headerMeta.name) || '盲测标的') : ((headerMeta && headerMeta.name) || st.name || st.code || '—');
    els.codeEl.textContent = masked ? ((headerMeta && headerMeta.code) || '') : ((headerMeta && headerMeta.code != null) ? headerMeta.code : (st.code || ''));
    if (els.metaBadge) { const b = headerMeta && headerMeta.badge ? String(headerMeta.badge) : ''; els.metaBadge.textContent = b; els.metaBadge.hidden = !b; }
    const hasHist = !!st.intradayDate && (isIntra || st.viewMode === 'split');
    els.histPill.hidden = !hasHist; if (hasHist) els.histTxt.textContent = '历史分时 ' + fmtDate8(st.intradayDate) + ' · ';

    els.intraBtn.textContent = '分时';
    els.intraBtn.title = h.isSpaceDelegated?.() ? '分时 (T / Shift+Space · 滚轮切1-10日/放大详情 · ←→切日期)' : '分时 (Space · 滚轮切1-10日/放大详情 · ←→切日期)';
    els.intraBtn.disabled = !!st.isTi; els.minBtn.disabled = !!st.isTi;
    els.minLbl.textContent = MIN_LABELS[isMin ? st.period : (st.minutePick || 'm15')] || '15分';
    els.intraBtn.classList.toggle('is-on', isIntra); els.dailyBtn.classList.toggle('is-on', st.period === 'd');
    els.weeklyBtn.classList.toggle('is-on', st.period === 'w'); els.minBtn.classList.toggle('is-on', isMin);
    root.querySelectorAll('.klv2-seg-btn[data-mode]').forEach((b) => { const a = b.dataset.mode === st.viewMode; b.classList.toggle('is-on', a); b.setAttribute('aria-pressed', a ? 'true' : 'false'); });

    const intraOnly = isIntra && st.viewMode !== 'split';
    els.indBtn.textContent = intraOnly ? '分时指标 ▾' : ((Number(st.activeTpl) === 1 ? '指标②' : '指标①') + ' ▾');
    els.indBtn.title = intraOnly ? '分时指标设置' : 'K线指标与双模板 (右键切①/②)';
    els.layersBtn.classList.toggle('has-dot', !!(h.hasActiveLayers && h.hasActiveLayers()));
    const kbdOn = lsGet('v2.kline.kbdWizard') === '1', kp = (c) => (kbdOn ? 'Alt+' + c : c);
    els.dailyBtn.title = `日线 (${kp('D')})`; els.weeklyBtn.title = `周线 (${kp('W')})`;
    if (els.splitBtn) els.splitBtn.title = `分屏 (${kp('S')} · 右键切左右/上下)`;
    if (els.compareBtn) els.compareBtn.title = `多股并列 (${kp('G')})`;
    els.refreshBtn.title = `强制刷新 (${kp('R')})`; els.listBtn.title = `左侧列表 (${kp('L')})`;
    els.rightBtn.title = `右侧信息抽屉 (${kp('I')})`; els.focusBtn.title = `专注模式 (${kp('F')})`;
    if (els.focusExitBtn) els.focusExitBtn.textContent = `退出专注 (${kp('F')} / Esc)`;
    els.listBtn.classList.toggle('is-on', !!st.leftListOpen); els.rightBtn.classList.toggle('is-on', !!st.rightDrawerOpen); els.focusBtn.classList.toggle('is-on', !!st.focusMode);
    els.body.classList.toggle('is-rail-collapsed', !st.drawRailOpen); els.drawRail.classList.toggle('is-collapsed', !st.drawRailOpen);
    const colBtn = els.drawRail.querySelector('[data-draw-act="collapse"]'); if (colBtn) colBtn.innerHTML = st.drawRailOpen ? DRAW_ACT_SVGS.collapse : DRAW_ACT_SVGS.expand;
    els.listDrawer.classList.toggle('is-open', !!st.leftListOpen);
    els.rightDrawer.classList.toggle('is-open', (customD && customD.lockOpen !== false) ? true : !!st.rightDrawerOpen);
    els.rightDrawer.querySelectorAll('.klv2-rtab').forEach((tb) => { const a = tb.dataset.rtab === st.rightDrawerTab; tb.classList.toggle('is-on', a); tb.setAttribute('aria-selected', a ? 'true' : 'false'); });
    Object.keys(els.panels).forEach((k) => { els.panels[k].hidden = !!customD || k !== st.rightDrawerTab; });

    const inCmp = st.viewMode === 'compare', inSplit = st.viewMode === 'split';
    if (inSplit && !keepSplitDrawer) {
      if (els.rightDrawer.parentNode !== els.splitInfo) els.splitInfo.appendChild(els.rightDrawer);
      els.rightDrawer.classList.add('is-docked-split');
    } else {
      if (els.rightDrawer.parentNode !== els.body) els.body.appendChild(els.rightDrawer);
      els.rightDrawer.classList.remove('is-docked-split');
    }
    els.comparePane.hidden = !inCmp;
    els.candlePane.hidden = inCmp || (!inSplit && isIntra);
    els.resizer.hidden = !inSplit;
    els.splitRight.hidden = inCmp || (!inSplit && !isIntra);
    els.splitInfo.hidden = !inSplit || keepSplitDrawer;
    els.vResizer.hidden = !inSplit || keepSplitDrawer;
    els.intradayPane.hidden = inCmp || (!inSplit && !isIntra);
    els.splitIntraHd.hidden = !inSplit;
    if (inSplit) {
      const locked = !!st.settings?.tools?.splitDateLock, dc = (typeof h.getIntraDayCount === 'function' ? h.getIntraDayCount() : 1) || 1;
      els.splitIntraTitle.textContent = dc > 1 ? (st.intradayDate ? (`${dc}日分时 · 至 ` + fmtDate8(st.intradayDate)) : `${dc}日分时`) : (st.intradayDate ? ('历史分时 ' + fmtDate8(st.intradayDate)) : '今日分时');
      els.splitTodayBtn.hidden = !st.intradayDate;
      els.splitLockBtn.classList.toggle('is-on', locked);
      els.splitLockBtn.textContent = locked ? '🔒 已锁日期' : '🔓 锁日期';
    }
    els.intraHud.hidden = inCmp || (!inSplit && !isIntra); els.candleHud.hidden = inCmp || (!inSplit && isIntra);
    const cPer = isIntra ? (st.lastCandlePeriod || 'd') : st.period;
    const canChips = !inCmp && (inSplit || !isIntra) && (cPer === 'd' || cPer === 'w') && !st.isTi && !st.isIndex && !st.isMarketIndex;
    const chipsOn = !!(st.settings?.tools?.chips);
    if (els.chipsFab) {
      els.chipsFab.hidden = !canChips;
      els.chipsFab.classList.toggle('is-on', chipsOn);
      els.chipsFab.setAttribute('aria-pressed', chipsOn ? 'true' : 'false');
    }
    els.footNote.classList.toggle('has-chips-fab', canChips && !inSplit);
    if (inCmp) { els.footNote.hidden = true; els.notice.hidden = true; }
    syncListCount();
  }

  function renderCandleHud(bar, prevBar, indicators, settings) {
    if (!bar) { els.candleHudLine1.hidden = true; els.candleHudLine2.hidden = true; return; }
    const pre = prevBar && num(prevBar.close) > 0 ? Number(prevBar.close) : num(bar.open);
    const pct = (pre > 0 && num(bar.close) != null) ? ((bar.close / pre - 1) * 100) : null;
    const kv = (k, v, cls) => `<span><span class="klv2-hud-k">${k}</span><span class="klv2-hud-v${cls ? ' ' + cls : ''}">${v}</span></span>`;
    const dtTxt = (typeof h.formatBarDate === 'function' ? h.formatBarDate(bar) : '') || (policy.blindMask ? '盲测' : (bar.t8 ? fmtDate8(bar.t8) : (bar.t || '')));
    els.candleHudLine1.innerHTML = `<span class="klv2-hud-k">${esc(dtTxt)}</span>`
      + kv('开', fmtPx(bar.open)) + kv('高', fmtPx(bar.high)) + kv('低', fmtPx(bar.low))
      + kv('收', fmtPx(bar.close) + (pct != null ? (' (' + fmtPct(pct) + ')') : ''), toneCls(pct))
      + (num(bar.amount) > 0 ? kv('额', fmtHudAmt(bar.amount)) : '') + (num(bar.turnover) != null ? kv('换', Number(bar.turnover).toFixed(2) + '%') : '');
    els.candleHudLine1.hidden = false;
    const main = (settings && settings.main) || {}, items = [];
    const dot = (tok, lb, val) => `<span class="klv2-ind-item"><i class="klv2-ind-dot" style="background:${tok}"></i><span>${esc(lb)}</span><span class="klv2-hud-v">${val}</span></span>`;
    if (main.defaultTrend?.enabled !== false && indicators) {
      const dtL = main.defaultTrend?.lines || [];
      if ((!dtL[0] || dtL[0].visible !== false) && num(indicators.yellow) != null) items.push(dot('var(--warn)', '黄线', fmtPx(indicators.yellow)));
      if ((!dtL[1] || dtL[1].visible !== false) && num(indicators.white) != null) items.push(dot('var(--fg)', '白线', fmtPx(indicators.white)));
    }
    if (main.ma?.enabled) {
      const mVals = Array.isArray(indicators?.ma) && indicators.ma.length ? indicators.ma : null;
      if (mVals) mVals.forEach((m) => items.push(dot(m.color || 'var(--accent)', m.label, fmtPx(m.val))));
      else items.push(dot('var(--accent)', 'MA·A', (main.ma.lines || []).filter((l) => l.visible !== false).map((l) => l.period).join('/')));
    }
    if (main.ma2?.enabled) {
      const mVals = Array.isArray(indicators?.ma2) && indicators.ma2.length ? indicators.ma2 : null;
      if (mVals) mVals.forEach((m) => items.push(dot(m.color || 'var(--purple-300)', m.label, fmtPx(m.val))));
      else items.push(dot('var(--purple-300)', 'MA·B', (main.ma2.lines || []).filter((l) => l.visible !== false).map((l) => l.period).join('/')));
    }
    if (main.boll?.enabled) {
      const bo = indicators?.boll;
      items.push(dot('var(--cyan-300)', 'BOLL', bo ? ('上' + fmtPx(bo.up) + ' 轴' + fmtPx(bo.mid) + ' 下' + fmtPx(bo.dn)) : ((main.boll.period || 20) + ',' + (main.boll.multiplier || 2))));
    }
    if (main.supertrend?.enabled) {
      const stv = indicators?.supertrend;
      const col = stv ? (stv.dir === 1 ? 'var(--down)' : 'var(--up)') : 'var(--up)';
      items.push(dot(col, 'ST', stv && stv.val != null ? (fmtPx(stv.val) + (stv.dir === 1 ? ' 多' : ' 空')) : ((main.supertrend.period || 10) + ',' + (main.supertrend.mult || 3))));
    }
    if (main.chanlun?.enabled) {
      const ch = indicators?.chanlun;
      items.push(dot('var(--p-purple-300)', '缠论', ch ? ('笔' + ch.pens + '/段' + ch.segs) : '开'));
    }
    els.candleHudLine2.innerHTML = items.join(''); els.candleHudLine2.hidden = !items.length;
  }
  function renderIntradayHud(info, volDiff, st) {
    if (!info) { els.intraHudLine1.hidden = true; return; }
    const s = st || stNow(), tc = toneCls(info.pct);
    const kv = (k, v, cls) => `<span><span class="klv2-hud-k">${k}</span><span class="klv2-hud-v${cls ? ' ' + cls : ''}">${v}</span></span>`;
    let html = '';
    if (info.inAuction) {
      html = `<span class="klv2-hud-k">竞价 ${esc(info.time || '')}</span>`
        + kv('价', fmtPx(info.price) + (info.pct != null ? (' (' + fmtPct(info.pct) + ')') : ''), tc)
        + kv('匹配', fmtHudAmt(info.matched)) + (num(info.unmatched) > 0 ? kv('未匹配', fmtHudAmt(info.unmatched)) : '');
    } else {
      const slot = info.slotIdx != null ? info.slotIdx : (volDiff ? volDiff.lastIdx : -1);
      const td = volDiff && volDiff.cum && slot >= 0 ? volDiff.cum[slot] : (volDiff ? volDiff.lastToday : null);
      const bs = volDiff && volDiff.base && slot >= 0 ? volDiff.base[slot] : (volDiff ? volDiff.lastBase : null);
      const dl = (td != null && bs != null) ? (td - bs) : (volDiff ? volDiff.lastDiff : null), rt = ratioText(td, bs);
      let pill = '';
      if (!info.isMultiDay && volDiff && volDiff.valid && rt !== '—') {
        const up = dl != null && dl >= 0, baseLbl = s.volDiffBase === 'ma5' ? '较5日' : (up ? '放量' : '缩量');
        const pCls = 'klv2-voldiff-pill ' + (up ? 'is-up' : 'is-down') + (s.volDiffOn ? '' : ' is-off');
        const dTxt = fmtSignedAmt(dl, volDiff.unit);
        pill = `<button type="button" class="${pCls}" title="左键开关成交量对比背景 · 右键切较昨日/较5日均">${baseLbl} ${rt}${dTxt ? ' ' + dTxt : ''}</button>`;
      }
      const d8 = String(info.date || s.intradayDate || '').replace(/\D/g, '');
      const md = (!policy.blindMask && (info.isMultiDay || s.intradayDate || s.period === 't5') && d8.length >= 8) ? (d8.slice(4, 6) + '-' + d8.slice(6, 8) + ' ') : '';
      html = `<span class="klv2-hud-k">${esc(md + (info.time || '最新'))}</span>`
        + kv('价', fmtPx(info.price) + (info.pct != null ? (' (' + fmtPct(info.pct) + ')') : ''), tc)
        + (num(info.avg) != null ? kv('均', fmtPx(info.avg)) : '') + (num(info.cumAmt) > 0 ? kv('累额', fmtHudAmt(info.cumAmt)) : '') + pill;
    }
    els.intraHudLine1.innerHTML = html; els.intraHudLine1.hidden = false;
  }
  const setFootNote = (txt) => { els.footNote.textContent = txt || ''; els.footNote.hidden = !txt; };
  function setNotice(title, body, actLabel, onAct, act2Label, onAct2) {
    if (!title && !body) { els.notice.hidden = true; els.notice.innerHTML = ''; return; }
    const acts = (actLabel ? `<button type="button" class="klv2-hbtn is-on" data-notice-act="1">${esc(actLabel)}</button>` : '')
      + (act2Label ? `<button type="button" class="klv2-hbtn" data-notice-act="2">${esc(act2Label)}</button>` : '');
    els.notice.innerHTML = `<div class="klv2-notice-t">${esc(title || '')}</div>${body ? `<div class="klv2-notice-b">${esc(body)}</div>` : ''}${acts ? `<div class="klv2-notice-acts">${acts}</div>` : ''}`;
    els.notice.hidden = false;
    const b1 = els.notice.querySelector('[data-notice-act="1"]'); if (b1 && typeof onAct === 'function') b1.onclick = onAct;
    const b2 = els.notice.querySelector('[data-notice-act="2"]'); if (b2 && typeof onAct2 === 'function') b2.onclick = onAct2;
  }

  function syncListCount() {
    const st = stNow(), n = Array.isArray(st.list) ? st.list.length : 0;
    els.listCnt.textContent = n ? ((st.listIdx >= 0 ? st.listIdx + 1 : 0) + '/' + n) : '0/0';
  }
  function paintListRows() {
    const st = stNow(), raw = (Array.isArray(st.list) ? st.list : []).map(normItem).filter(Boolean);
    syncListCount();
    els.listSortBtn.textContent = listSortMode === 'pct' ? '涨幅' : '原序'; els.listSortBtn.classList.toggle('is-on', listSortMode === 'pct');
    if (!raw.length) { els.listBody.innerHTML = '<div class="klv2-empty">当前无列表上下文</div>'; return; }
    const rows = raw.slice();
    if (listSortMode === 'pct') rows.sort((a, b) => { const pa = num(listQuotes[a.code]?.pct), pb = num(listQuotes[b.code]?.pct); return (pa == null && pb == null) ? 0 : (pa == null ? 1 : (pb == null ? -1 : pb - pa)); });
    els.listBody.innerHTML = rows.map((it) => {
      const qd = listQuotes[it.code], sc = listScores[shortCode(it.code)], pct = qd ? num(qd.pct) : null;
      const bad = !!(sc && Array.isArray(sc[2]) && sc[2].some((a) => Array.isArray(a) && a[0] === 'bad'));
      const sv = sc && num(sc[5]) != null ? Math.round(Number(sc[5])) : null, gr = sc && sc[6] ? String(sc[6]).trim().toUpperCase() : '';
      const cls = 'klv2-list-row' + (it.code === st.code ? ' is-active' : '') + (bad ? ' is-risk' : '');
      const meta = shortCode(it.code) + (bad ? ' · 雷' : (sv != null ? (' · ' + sv + (gr ? ' ' + gr : '')) : ''));
      return `<button type="button" class="${cls}" data-lcode="${esc(it.code)}" data-lname="${esc(it.name || it.code)}"><span class="klv2-lr-info"><span class="klv2-lr-nm">${esc(it.name || it.code)}</span><span class="klv2-lr-meta">${esc(meta)}</span></span><span class="klv2-lr-pct ${toneCls(pct)}">${fmtPct(pct)}</span></button>`;
    }).join('');
    syncListActive();
  }
  function syncListActive() {
    const st = stNow(); syncListCount(); let activeEl = null;
    els.listBody.querySelectorAll('.klv2-list-row').forEach((r) => { const a = r.dataset.lcode === st.code; r.classList.toggle('is-active', a); if (a) activeEl = r; });
    if (activeEl && st.leftListOpen && typeof activeEl.scrollIntoView === 'function') { try { activeEl.scrollIntoView({ block: 'nearest' }); } catch (e) {} }
  }
  function renderList(forceFetch) {
    paintListRows();
    const st = stNow(); if (!st.leftListOpen || !Array.isArray(st.list) || !st.list.length) return;
    const codes = st.list.map(normItem).filter(Boolean).map((x) => x.code), key = codes.join(',');
    if (!forceFetch && key === listBatchKey) return;
    listBatchKey = key; const my = ++listSeq;
    if (dataCache?.getBatchQuotes) dataCache.getBatchQuotes(codes, { scope: 'list_meta', force: !!forceFetch }).then((qm) => { if (my === listSeq && qm) { Object.assign(listQuotes, qm); paintListRows(); } }).catch(() => {});
    const stocks = codes.filter(isStockCode);
    if (!scoreOff && stocks.length && dataCache?.getBatchScores) dataCache.getBatchScores(stocks, { scope: 'list_meta' }).then((sd) => { if (my === listSeq && sd && sd.map) { Object.assign(listScores, sd.map); paintListRows(); } }).catch((e) => { if (e && Number(e.status) === 404) scoreOff = true; });
  }

  const readRecent = () => { try { return JSON.parse(localStorage.getItem(LS_RECENT) || '[]') || []; } catch (e) { return []; } };
  const pushRecent = (it) => { try { const cur = readRecent().filter((x) => x && x.code !== it.code); cur.unshift({ code: it.code, name: it.name || it.code, kind: it.kind || '' }); localStorage.setItem(LS_RECENT, JSON.stringify(cur.slice(0, 8))); } catch (e) {} };
  function ensureSearchEl() {
    if (searchEl && doc.body.contains(searchEl)) return searchEl;
    searchEl = doc.getElementById(SEARCH_ID) || Object.assign(doc.createElement('div'), { id: SEARCH_ID, className: 'klv2-search notranslate', hidden: true });
    searchEl.setAttribute('translate', 'no');
    if (!searchEl.parentNode) doc.body.appendChild(searchEl);
    searchEl.innerHTML = `<div class="klv2-search-hd"><input class="klv2-search-in" type="text" placeholder="代码 / 名称 / 拼音首字母 · ↑↓选 Enter跳 Esc关" autocomplete="off" spellcheck="false"><button type="button" class="klv2-mini-btn" data-sclose="1">✕</button></div><div class="klv2-search-list"></div>`;
    searchIn = searchEl.querySelector('.klv2-search-in'); searchList = searchEl.querySelector('.klv2-search-list');
    searchEl.querySelector('[data-sclose]').onclick = closeSearch;
    searchIn.oninput = () => { if (searchTimer) clearTimeout(searchTimer); const val = searchIn.value.trim(); searchTimer = setTimeout(() => runSearch(val), 100); };
    searchIn.onkeydown = (ev) => {
      if (ev.key === 'ArrowDown' && searchItems.length) { ev.preventDefault(); searchIdx = (searchIdx + 1) % searchItems.length; paintSearchRows(); }
      else if (ev.key === 'ArrowUp' && searchItems.length) { ev.preventDefault(); searchIdx = (searchIdx - 1 + searchItems.length) % searchItems.length; paintSearchRows(); }
      else if (ev.key === 'Enter' && searchItems[searchIdx]) { ev.preventDefault(); pickSearch(searchItems[searchIdx]); }
      else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeSearch(); }
    };
    searchList.onclick = (ev) => { const r = ev.target?.closest?.('[data-sidx]'); if (r && searchItems[Number(r.dataset.sidx)]) pickSearch(searchItems[Number(r.dataset.sidx)]); };
    return searchEl;
  }
  function paintSearchRows(emptyTxt) {
    if (!searchList) return;
    if (!searchItems.length) { searchList.innerHTML = `<div class="klv2-search-empty">${esc(emptyTxt || '输入代码、名称或拼音首字母')}</div>`; return; }
    searchList.innerHTML = searchItems.map((it, i) => `<div class="klv2-search-row${i === searchIdx ? ' is-active' : ''}" data-sidx="${i}"><span>${esc(it.name || it.code)}</span>${it.kind ? `<span class="klv2-search-tag">${esc(it.kind)}</span>` : ''}<span class="klv2-search-cd">${esc(it.code)}</span></div>`).join('');
  }
  async function runSearch(query) {
    const seq = ++searchSeq;
    if (!query) { searchItems = readRecent(); searchIdx = 0; paintSearchRows(); return; }
    try {
      let res = await fetch('/api/shell/search', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q: query, limit: 15 }) });
      if (!res.ok && (res.status === 404 || res.status === 405)) res = await fetch('/api/shell/search?q=' + encodeURIComponent(query) + '&limit=15', { cache: 'no-store' });
      const data = res.ok ? await res.json() : null;
      if (seq !== searchSeq) return;
      searchItems = ((data && data.stocks) || []).concat((data && data.sectors) || []); searchIdx = 0; paintSearchRows('没有匹配标的');
    } catch (e) { if (seq === searchSeq) { searchItems = []; paintSearchRows('搜索失败'); } }
  }
  function pickSearch(item) { if (!item || !item.code) return; pushRecent(item); closeSearch(); h.onPickSearch?.(item); }
  function openSearch(initialText) {
    if (policy.hideSearch || policy.blindMask) return;
    const el = ensureSearchEl(); closePopovers(); el.hidden = false;
    searchIn.value = initialText ? String(initialText) : ''; searchIn.focus();
    if (initialText) runSearch(searchIn.value.trim()); else { searchItems = readRecent(); searchIdx = 0; paintSearchRows(); }
  }
  function setHeaderMeta(meta) {
    headerMeta = meta && typeof meta === 'object' ? Object.assign({}, meta) : null;
    if (headerMeta && (headerMeta.price != null || headerMeta.pct != null)) updateQuote(headerMeta.price, headerMeta.pct);
    syncAll();
  }
  function setBlindMask(on, meta) {
    policy.blindMask = !!on;
    if (meta !== undefined) headerMeta = meta && typeof meta === 'object' ? Object.assign({}, meta) : null;
    if (policy.blindMask) closeSearch();
    syncAll();
  }
  function closeSearch() { if (searchTimer) { clearTimeout(searchTimer); searchTimer = 0; } if (searchEl) searchEl.hidden = true; }
  const isSearchOpen = () => !!(searchEl && !searchEl.hidden);

  on(els.head, 'click', (ev) => {
    const t = ev.target; if (!t || !t.closest) return;
    if (t.closest('[data-act="min-pop"]')) { ev.stopPropagation(); if (!els.minBtn.disabled) openMinutePopover(els.minBtn); return; }
    const pb = t.closest('[data-period]');
    if (pb && !pb.disabled) { closePopovers(); return h.onSelectPeriod?.(pb.dataset.period); }
    const mb = t.closest('.klv2-seg-btn[data-mode]'); if (mb) { const m = mb.dataset.mode; if ((m === 'split' && policy.hideSplit) || (m === 'compare' && policy.hideCompare)) return; closePopovers(); return h.onSelectMode?.(m); }
    const ab = t.closest('[data-act]'); if (!ab || ab.disabled) return;
    const act = ab.dataset.act;
    const map = {
      back: () => h.onClose?.(), search: () => openSearch(''), 'hist-today': () => h.onHistToday?.(),
      'min-btn': () => { closePopovers(); h.onSelectPeriod?.(stNow().minutePick || 'm15'); },
      ind: () => { closePopovers(); h.onOpenInd?.(ab); }, layers: () => { closePopovers(); h.onOpenLayers?.(ab); }, 'ai-diag': () => { closePopovers(); const st = stNow(); if (!policy.blindMask && st.code && typeof CustomEvent === 'function' && typeof doc.dispatchEvent === 'function') doc.dispatchEvent(new CustomEvent('panel:ai-ask', { detail: { scope: st.isTi ? 'sector' : 'stock', promptId: st.isTi ? 'sector_quick' : 'stock_deep', code: st.code, name: (headerMeta && headerMeta.name) || st.name || st.code, source: 'kline' } })); },
      watch: () => { closePopovers(); h.onOpenWatch?.(ab); }, refresh: () => h.onRefresh?.(),
      'toggle-list': () => h.onToggleList?.(), 'toggle-right': () => h.onToggleRight?.(), 'toggle-focus': () => h.onToggleFocus?.(),
    };
    if (map[act]) map[act]();
  });
  on(els.head, 'contextmenu', (ev) => {
    const t = ev.target; if (!t || !t.closest) return;
    if (t.closest('[data-act="min-btn"]')) { ev.preventDefault(); if (!els.minBtn.disabled) openMinutePopover(els.minBtn); }
    else if (t.closest('[data-mode="split"]')) { ev.preventDefault(); if (!policy.hideSplit) h.onToggleSplitLayout?.(); }
    else if (t.closest('[data-act="ind"]')) { ev.preventDefault(); h.onSwitchTpl?.(); }
  });
  on(els.drawRail, 'click', (ev) => {
    const tb = ev.target?.closest?.('[data-draw-tool]'); if (tb) return h.onSelectDrawTool?.(tb.dataset.drawTool);
    const ab = ev.target?.closest?.('[data-draw-act]'); if (ab) h.onDrawAction?.(ab.dataset.drawAct);
  });
  on(els.listDrawer, 'click', (ev) => {
    const ab = ev.target?.closest?.('[data-list-act]');
    if (ab) { if (ab.dataset.listAct === 'sort') { listSortMode = listSortMode === 'pct' ? 'orig' : 'pct'; paintListRows(); } else if (ab.dataset.listAct === 'compare') h.onSelectMode?.('compare'); return; }
    const row = ev.target?.closest?.('[data-lcode]'); if (row) h.onSelectStock?.(row.dataset.lcode, row.dataset.lname || '');
  });
  on(els.rightDrawer, 'click', (ev) => { const tb = ev.target?.closest?.('[data-rtab]'); if (tb) h.onSelectRightTab?.(tb.dataset.rtab); });
  on(els.splitIntraHd, 'click', (ev) => {
    const ab = ev.target?.closest?.('[data-act]'); if (!ab) return;
    if (ab.dataset.act === 'split-today') h.onHistToday?.();
    else if (ab.dataset.act === 'split-lock') h.onToggleSplitLock?.();
    else if (ab.dataset.act === 'split-intra-ind') { closePopovers(); h.onOpenIntraInd?.(ab); }
  });
  [els.candleBoards, els.intraBoards].forEach((bx) => on(bx, 'click', (ev) => {
    const t = ev.target?.closest?.('button'); if (!t) return;
    ev.stopPropagation();
    if (t.dataset.bmore) { bx.dataset.expanded = bx.dataset.expanded === '1' ? '0' : '1'; h.onToggleBoardExpand?.(); return; }
    if (t.dataset.bcode) h.onOpenSector?.(t.dataset.bcode, t.dataset.bname || '');
  }));
  on(els.intraHudLine1, 'click', (ev) => { if (ev.target?.closest?.('.klv2-voldiff-pill')) { ev.stopPropagation(); h.onToggleVolDiff?.(); } });
  on(els.intraHudLine1, 'contextmenu', (ev) => { if (ev.target?.closest?.('.klv2-voldiff-pill')) { ev.preventDefault(); ev.stopPropagation(); h.onToggleVolDiffBase?.(); } });
  on(els.chipsFab, 'click', (ev) => { ev.stopPropagation(); const next = !stNow().settings?.tools?.chips; store?.applySettings?.({ tools: { chips: next } }); });
  on(els.focusExitBtn, 'click', () => h.onToggleFocus?.(false));
  on(doc, 'pointerdown', (ev) => {
    const t = ev.target;
    if (isSearchOpen() && t && !searchEl.contains(t) && !t.closest?.('[data-act="search"]')) closeSearch();
    if (isMinutePopOpen()) { const pop = doc.getElementById(POP_ID); if (pop && t && !pop.contains(t) && !(popAnchor && popAnchor.contains(t))) closePopovers(); }
  }, true);

  function destroy() {
    if (busyTimer) { clearTimeout(busyTimer); busyTimer = 0; }
    if (toastTimer) { clearTimeout(toastTimer); toastTimer = 0; }
    closePopovers(); closeSearch();
    cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
    [root, searchEl, toastEl].forEach((n) => { if (n && n.parentNode) n.parentNode.removeChild(n); });
    searchEl = null; toastEl = null;
  }

  return {
    root, els, syncAll, updateQuote, setWatchActive, setDrawState, setBusy, pulsePane,
    renderCandleHud, renderIntradayHud, setFootNote, setNotice, renderList, syncListActive,
    openSearch, closeSearch, isSearchOpen, openMinutePopover, openIntradayPopover,
    closePopovers, isMinutePopOpen, setHeaderMeta, setBlindMask,
    getChromePolicy: () => Object.assign({}, policy), getHeaderName: () => els.nameEl?.textContent || '',
    showToast, destroy,
  };
}
