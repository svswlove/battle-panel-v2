/**
 * K 线插件 · 多股并列对比浮窗（原生 ES module，零外部依赖）
 * 入口协调模块：汇总导出纯函数模型、管理浮窗生命周期（openCompare / closeCompare）。
 */
import { injectCompareCss } from './compare.css.js?v=0.9.68';
import {
  CMP_PAD, CONCURRENCY, MODAL_ID, SORTS, alignFromRight, clampCap, clampCols, comboLabel,
  comboOf, dedupCodes, esc, finite, isTiCode, latestGate, normalizePeriod, normalizeSort,
  periodSpec, pool, readCap, readCols, readPeriod, readSort, sortCodes, writeSort, xForIndex,
} from './compare_model.js?v=0.9.68';
import {
  DEFAULT_VIEW_SPAN, cellHtml, clearCanvas, fetchCandle, fetchIntraday, fetchSortQuotes,
  overlayPop, overlayPush, paintCellCanvas, renderQuoteAndReadout, setCellMsg, toolbarHtml,
} from './compare_render.js?v=0.9.68';
import { bindCompareEvents } from './compare_bind.js?v=0.9.68';
import { buildIntradayVolSeries, computeVolDiff, isTradingHours, sharedCache } from './v2/data_cache.js?v=0.9.68';
import { isStockCode } from './v2/store.js?v=0.9.68';

export * from './compare_model.js?v=0.9.68';

const VOL_DIFF_LS_KEY = 'v2.kline.volDiff';
const LIVE_REFRESH_MS = 30000;
let _active = null;

function readVolDiffPref() {
  try { return typeof localStorage === 'undefined' || localStorage.getItem(VOL_DIFF_LS_KEY) !== '0'; }
  catch (e) { return true; }
}
function writeVolDiffPref(on) {
  try { if (typeof localStorage !== 'undefined') localStorage.setItem(VOL_DIFF_LS_KEY, on ? '1' : '0'); }
  catch (e) {}
}
function code6Of(code) {
  const s = String(code || '').trim().toUpperCase();
  return /^\d{6}\.(SH|SZ|BJ)$/.test(s) ? s.slice(0, 6) : s;
}

/** 打开多股并列对比浮窗（单例：再开会先关闭旧窗）。 */
export async function openCompare(o) {
  const opt = o || {};
  injectCompareCss();
  closeCompare();

  const allCodes = dedupCodes(opt.codes);
  const capRaw = opt.cap != null ? opt.cap : (opt.max != null ? opt.max : (opt.limit != null ? opt.limit : null));
  const capRead = capRaw != null ? clampCap(capRaw, readCap()) : readCap();
  const sort = opt.sort != null ? normalizeSort(opt.sort, readSort()) : readSort();
  const period = opt.period != null ? normalizePeriod(opt.period, readPeriod()) : readPeriod();
  const colsRead = opt.cols != null ? clampCols(opt.cols, readCols()) : readCols();
  const combo = comboOf(colsRead, capRead);
  const cap = combo.n, cols = combo.cols, volDiffOn = readVolDiffPref();
  const shownCodes = allCodes.slice(0, cap);

  const root = document.createElement('div');
  root.id = MODAL_ID; root.className = 'kcmp-scrim';
  root.setAttribute('role', 'dialog'); root.setAttribute('aria-modal', 'true'); root.setAttribute('aria-label', '多股并列对比');
  root.innerHTML = '<div class="kcmp-modal">'
    + toolbarHtml(period, cols, shownCodes.length, allCodes.length, cap, sort, { page: 0, volDiffOn })
    + '<div class="kcmp-body"><div class="kcmp-grid" data-cols="' + cols + '" data-rows="' + combo.rows + '"></div>'
    + '<div class="kcmp-note" hidden></div></div></div>';
  document.body.appendChild(root);

  const st = {
    root, api: opt.api || null, allCodes, orderedCodes: allCodes.slice(),
    cap, rows: combo.rows, page: 0, sort, quoteMap: null, scoreMap: Object.create(null), scoreOff: false,
    sortNote: '', volDiffOn, view: { span: DEFAULT_VIEW_SPAN, offset: 0 }, drag: null, suppressClick: false,
    codes: shownCodes, period, lastCandle: period === 'intraday' ? 'd' : period, cols, cells: [],
    gate: latestGate(), baseGate: latestGate(), inflight: null, cursor: null,
    raf: 0, resizeTimer: 0, liveTimer: 0, closed: false,
    dom: {
      top: root.querySelector('.kcmp-top'), count: root.querySelector('.kcmp-count'),
      status: root.querySelector('.kcmp-status'), grid: root.querySelector('.kcmp-grid'),
      note: root.querySelector('.kcmp-note'), btn: root.querySelector('[data-kcmp-combo]'),
      btnLabel: root.querySelector('[data-kcmp-combo-label]'), pop: root.querySelector('[data-kcmp-pop]'),
      mat: root.querySelector('[data-kcmp-mat]'), popRo: root.querySelector('[data-kcmp-pop-ro]'),
      pgTxt: root.querySelector('[data-kcmp-pg-txt]'), pgPrev: root.querySelector('[data-kcmp-pg="-1"]'),
      pgNext: root.querySelector('[data-kcmp-pg="1"]'), vdBtn: root.querySelector('[data-kcmp-voldiff]'),
    },
    pop: { open: false, anchor: { r: 1, c: 1 }, cur: { r: 1, c: 1 }, drag: false },
    _onKey: null, _onResize: null, _mo: null, _ro: null,
  };
  _active = st;
  overlayPush();

  const totalPages = () => Math.max(1, Math.ceil(st.orderedCodes.length / Math.max(1, st.cap)));

  async function computeShown() {
    let ordered = st.allCodes.slice();
    st.sortNote = '';
    if (st.sort !== 'list' && ordered.length > 1) {
      if (!st.quoteMap) {
        try { st.quoteMap = await fetchSortQuotes(st.api, ordered.map((x) => x.code)); }
        catch (err) {
          st.quoteMap = {};
          st.sortNote = '排序行情拉取失败（' + ((err && err.message) || err) + '），已按页面顺序';
          ordered = st.allCodes.slice();
        }
      }
      if (!(st.sortNote && st.quoteMap)) {
        if (st.sort !== 'code_asc') {
          const miss = ordered.filter((x) => !st.quoteMap[x.code]).length;
          if (miss) st.sortNote = miss + ' 只无行情，已排在末尾';
        }
        ordered = sortCodes(ordered, st.sort, st.quoteMap);
      }
    }
    st.orderedCodes = ordered;
    st.page = Math.max(0, Math.min(st.page, totalPages() - 1));
    st.codes = st.orderedCodes.slice(st.page * st.cap, (st.page + 1) * st.cap);
  }

  function updateNote() {
    if (!st.dom.note) return;
    const msgs = [];
    if (st.orderedCodes.length > st.codes.length) {
      const spec = SORTS.find((s) => s.key === st.sort) || SORTS[0];
      msgs.push('共 ' + st.orderedCodes.length + ' 只，按「' + spec.label + '」第 ' + (st.page + 1) + '/' + totalPages() + ' 页（PgUp/PgDn 翻页）');
    }
    if (st.sortNote) msgs.push(st.sortNote);
    if (st.period !== 'intraday') {
      const nMax = st.cells.reduce((m, c) => Math.max(m, (c.data && c.data.bars) ? c.data.bars.length : 0), 0);
      if (st.view.span && nMax && (st.view.span !== Math.min(DEFAULT_VIEW_SPAN, nMax) || st.view.offset > 0)) {
        msgs.push('视窗：近 ' + st.view.span + ' 根' + (st.view.offset ? ('（往前 ' + st.view.offset + ' 根）') : '') + ' · 双击还原');
      }
    }
    const text = msgs.join('；');
    st.dom.note.textContent = text;
    st.dom.note.hidden = !text;
  }

  function updateStatus(done, ok, fail) {
    if (!st.dom.status) return;
    const spec = periodSpec(st.period), pLabel = spec ? spec.label : st.period, total = st.cells.length;
    if (!total) { st.dom.status.textContent = '无标的'; st.dom.status.className = 'kcmp-status is-warn'; return; }
    if (done < total) { st.dom.status.textContent = pLabel + ' · 加载中 ' + done + '/' + total + '…'; st.dom.status.className = 'kcmp-status'; return; }
    if (fail > 0) { st.dom.status.textContent = pLabel + ' · 成功 ' + ok + '/' + total + '，' + fail + ' 格不可用'; st.dom.status.className = 'kcmp-status is-warn'; return; }
    st.dom.status.textContent = pLabel + ' · 已同步 ' + ok + '/' + total;
    st.dom.status.className = 'kcmp-status';
  }

  function syncScoreBadges() {
    st.cells.forEach((c) => {
      const entry = st.scoreMap[code6Of(c.code)], hit = entry && entry.hit;
      const bad = !!(hit && Array.isArray(hit[2]) && hit[2].some((a) => Array.isArray(a) && a[0] === 'bad'));
      c.el.classList.toggle('is-risk', bad);
      if (!c.badgeEl) return;
      if (!hit) { c.badgeEl.hidden = true; return; }
      const sc = finite(hit[5]), gr = hit[6] ? String(hit[6]).trim().toUpperCase() : '';
      const txt = bad ? ('雷' + (sc != null ? (' ' + Math.round(sc)) : '')) : ((sc != null ? Math.round(sc) : '—') + (gr ? (' ' + gr) : ''));
      c.badgeEl.classList.toggle('is-bad', bad);
      c.badgeEl.innerHTML = '<span role="button">' + esc(txt) + '</span>';
      c.badgeEl.hidden = false;
    });
  }

  async function loadBatchScores(list) {
    if (st.scoreOff || st.closed) return;
    const stockCodes = (list || []).map((x) => x.code).filter(isStockCode);
    if (!stockCodes.length) return;
    try {
      const data = await sharedCache.getBatchScores(stockCodes, { scope: 'kcmp' });
      if (st.closed || !data || !data.map) return;
      Object.keys(data.map).forEach((c6) => { st.scoreMap[c6] = { hit: data.map[c6], card: (data.cards && data.cards[c6]) || null }; });
      syncScoreBadges();
    } catch (err) { if (err && Number(err.status) === 404) st.scoreOff = true; }
  }

  function buildCells() {
    st.cursor = null;
    st.view = { span: DEFAULT_VIEW_SPAN, offset: 0 };
    const k = comboOf(st.cols, st.cap); st.rows = k.rows;
    st.dom.grid.setAttribute('data-cols', String(st.cols));
    st.dom.grid.setAttribute('data-rows', String(st.rows));
    if (st.dom.count) st.dom.count.textContent = st.codes.length + ' / ' + st.orderedCodes.length + ' 只';
    updateNote();
    if (!st.codes.length) {
      st.cells = [];
      st.dom.grid.innerHTML = '<div class="kcmp-empty">未提供可对比的股票代码（请传入非空的 codes 列表）</div>';
      updateStatus(0, 0, 0);
      return;
    }
    st.dom.grid.innerHTML = st.codes.map(cellHtml).join('');
    st.cells = Array.from(st.dom.grid.querySelectorAll('.kcmp-cell')).map((el, i) => ({
      code: st.codes[i].code, name: st.codes[i].name, el,
      badgeEl: el.querySelector('.kcmp-badge'), quoteEl: el.querySelector('.kcmp-quote'),
      roEl: el.querySelector('.kcmp-ro'), plotEl: el.querySelector('.kcmp-plot'),
      canvas: el.querySelector('.kcmp-cv'), curEl: el.querySelector('.kcmp-cur'),
      msgEl: el.querySelector('.kcmp-msg'), ready: false, data: null, volDiff: null,
      volDiffOn: st.volDiffOn, rows: st.rows, n: 0, padL: CMP_PAD, padR: CMP_PAD, plotW: 0, qSig: '', view: st.view,
    }));
    syncScoreBadges();
  }

  function applyCursor() {
    const cur = st.cursor;
    for (let k = 0; k < st.cells.length; k += 1) {
      const c = st.cells[k];
      if (!cur || !c.ready || !(c.n > 0)) { c.el.classList.remove('is-cur'); renderQuoteAndReadout(c, null); continue; }
      const j = alignFromRight(cur.refIdx, cur.refN, c.n);
      if (j === null) { c.el.classList.remove('is-cur'); renderQuoteAndReadout(c, -1); continue; }
      const w = c.plotW || c.canvas.clientWidth;
      if (w > c.padL + c.padR) { c.curEl.style.left = xForIndex(j, c.n, c.padL, w - c.padR).toFixed(1) + 'px'; c.el.classList.add('is-cur'); }
      else c.el.classList.remove('is-cur');
      renderQuoteAndReadout(c, j);
    }
  }

  function clearCursor() {
    if (st.raf) { (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame : clearTimeout)(st.raf); st.raf = 0; }
    if (st.cursor) { st.cursor = null; applyCursor(); }
  }

  function redrawAllFromCache() {
    if (st.closed) return;
    st.cells.forEach((c) => { c.rows = st.rows; c.volDiffOn = st.volDiffOn; if (c.ready) paintCellCanvas(c); });
    if (st.cursor) applyCursor(); else st.cells.forEach((c) => renderQuoteAndReadout(c, null));
  }

  function syncToolbarState() {
    if (!st.dom.top) return;
    st.dom.top.querySelectorAll('[data-kcmp-period]').forEach((b) => b.setAttribute('aria-pressed', b.getAttribute('data-kcmp-period') === st.period ? 'true' : 'false'));
    const sel = st.dom.top.querySelector('[data-kcmp-sort]');
    if (sel && sel.value !== st.sort) sel.value = st.sort;
    const k = comboOf(st.cols, st.cap); st.rows = k.rows;
    if (st.dom.btnLabel) st.dom.btnLabel.textContent = comboLabel(k.rows, k.cols);
    if (st.dom.btn) st.dom.btn.setAttribute('title', '同屏 ' + comboLabel(k.rows, k.cols) + '（' + k.n + ' 只） · 点开拖格子改行列');
    if (st.dom.pop) {
      const key = k.rows + 'x' + k.cols;
      st.dom.pop.querySelectorAll('[data-kcmp-preset]').forEach((b) => b.classList.toggle('is-on', b.getAttribute('data-kcmp-preset') === key));
    }
    const tp = totalPages();
    if (st.dom.pgTxt) st.dom.pgTxt.textContent = (st.page + 1) + '/' + tp;
    if (st.dom.pgPrev) st.dom.pgPrev.disabled = st.page <= 0;
    if (st.dom.pgNext) st.dom.pgNext.disabled = st.page >= tp - 1;
    if (st.dom.count) st.dom.count.textContent = st.codes.length + ' / ' + st.orderedCodes.length + ' 只';
    if (st.dom.vdBtn) { st.dom.vdBtn.hidden = st.period !== 'intraday'; st.dom.vdBtn.setAttribute('aria-pressed', st.volDiffOn ? 'true' : 'false'); }
  }

  async function loadVolBaselines(bSeq, targetCells) {
    await pool(targetCells, 2, async (cell) => {
      if (st.closed || !st.baseGate.isLatest(bSeq) || !cell.ready || !cell.data || cell.data.kind !== 'intraday') return;
      try {
        const d = cell.data.d;
        const base = await sharedCache.getVolBaseline(cell.code, d && d.date ? String(d.date) : '', 'prev', { scope: 'kcmp_base' });
        if (st.closed || !st.baseGate.isLatest(bSeq) || !cell.ready || !cell.data || cell.data.kind !== 'intraday') return;
        cell.volDiff = base ? computeVolDiff(buildIntradayVolSeries(d), base) : null;
        paintCellCanvas(cell);
        renderQuoteAndReadout(cell, st.cursor ? alignFromRight(st.cursor.refIdx, st.cursor.refN, cell.n) : null);
      } catch (e) {}
    });
  }

  function scheduleLiveTimer() {
    if (st.liveTimer) { clearInterval(st.liveTimer); st.liveTimer = 0; }
    if (!st.closed && st.period === 'intraday') {
      st.liveTimer = setInterval(() => {
        if (!st.closed && st.period === 'intraday' && !(typeof document !== 'undefined' && document.hidden) && isTradingHours()) loadAll({ silent: true, force: true });
      }, LIVE_REFRESH_MS);
    }
  }

  async function loadAll(opts) {
    const o = opts || {};
    if (!o.silent) clearCursor();
    if (!st.cells.length) return;
    if (!o.silent && st.inflight) { try { st.inflight.abort(); } catch (e) {} }
    const ac = typeof AbortController === 'function' ? new AbortController() : { signal: null, abort() {} };
    if (!o.silent) st.inflight = ac;
    const seq = st.gate.begin(), bSeq = st.baseGate.begin(), periodAtCall = st.period;
    const isLatest = () => !st.closed && st.gate.isLatest(seq) && !(ac.signal && ac.signal.aborted);
    let done = 0, okCount = 0, failCount = 0; const intradayOk = [];
    if (!o.silent) {
      st.cells.forEach((c) => { if (!c.ready) setCellMsg(c, '载入中…', ''); });
      updateStatus(0, 0, 0);
    }

    await pool(st.cells, CONCURRENCY, async (cell) => {
      if (!isLatest()) return;
      try {
        const data = periodAtCall === 'intraday'
          ? await fetchIntraday(st.api, cell.code, ac.signal, { force: !!o.force })
          : await fetchCandle(cell.code, periodAtCall, ac.signal, { force: !!o.force });
        if (!isLatest()) return;
        if (data.kind === 'intraday' && !(data.idx.pre > 0)) {
          cell.ready = false; cell.data = null; cell.volDiff = null; cell.n = 0;
          clearCanvas(cell.canvas); renderQuoteAndReadout(cell, null);
          setCellMsg(cell, '缺昨收，无法定涨跌幅轴', 'warn'); failCount += 1;
        } else {
          cell.ready = true; cell.data = data; cell.n = data.n; cell.rows = st.rows; cell.volDiffOn = st.volDiffOn;
          if (data.kind !== 'intraday') cell.volDiff = null;
          setCellMsg(cell, '', ''); paintCellCanvas(cell);
          renderQuoteAndReadout(cell, st.cursor ? alignFromRight(st.cursor.refIdx, st.cursor.refN, cell.n) : null);
          if (data.kind === 'intraday') intradayOk.push(cell);
          okCount += 1;
        }
      } catch (err) {
        if (!isLatest()) return;
        const msg = (err && err.message) ? String(err.message) : String(err || '请求失败');
        if (!o.silent || !cell.ready) {
          cell.ready = false; cell.data = null; cell.volDiff = null; cell.n = 0;
          clearCanvas(cell.canvas); renderQuoteAndReadout(cell, null);
          const isExpected = /板块指数只有日线\/周线|无.*数据|暂不可用/.test(msg);
          setCellMsg(cell, isExpected ? msg : ('加载失败：' + msg), isExpected ? 'warn' : 'err', isTiCode(cell.code));
        }
        failCount += 1;
      } finally { if (isLatest() && !o.silent) { done += 1; updateStatus(done, okCount, failCount); } }
    }, ac.signal);

    if (isLatest()) {
      if (!o.silent) { st.inflight = null; updateStatus(done, okCount, failCount); }
      if (intradayOk.length) loadVolBaselines(bSeq, intradayOk);
      if (!o.silent) loadBatchScores(st.codes);
    }
  }

  const failStatus = (text) => { if (st.dom.status) { st.dom.status.textContent = text; st.dom.status.className = 'kcmp-status is-warn'; } };
  const reshuffle = async () => { await computeShown(); buildCells(); syncToolbarState(); scheduleLiveTimer(); await loadAll(); };
  const pageBy = async (delta) => {
    const next = Math.max(0, Math.min(totalPages() - 1, st.page + (delta > 0 ? 1 : -1)));
    if (next === st.page) return;
    st.page = next; st.codes = st.orderedCodes.slice(st.page * st.cap, (st.page + 1) * st.cap);
    buildCells(); syncToolbarState(); await loadAll();
  };
  function reorderCells(fromCode, toCode) {
    if (!fromCode || !toCode || fromCode === toCode) return;
    const move = (arr) => { const i = arr.findIndex((x) => x.code === fromCode), j = arr.findIndex((x) => x.code === toCode); if (i >= 0 && j >= 0) { const [it] = arr.splice(i, 1); arr.splice(j, 0, it); } };
    move(st.orderedCodes); move(st.allCodes); st.sort = writeSort('list');
    st.codes = st.orderedCodes.slice(st.page * st.cap, (st.page + 1) * st.cap);
    const keep = Object.create(null); st.cells.forEach((c) => { keep[c.code] = { ready: c.ready, data: c.data, volDiff: c.volDiff, n: c.n }; });
    buildCells(); syncToolbarState();
    st.cells.forEach((c) => { const p = keep[c.code]; if (p && p.ready && p.data) { c.ready = true; c.data = p.data; c.volDiff = p.volDiff; c.n = p.n; setCellMsg(c, '', ''); paintCellCanvas(c); renderQuoteAndReadout(c, null); } });
  }
  function toggleVolDiff() {
    st.volDiffOn = !st.volDiffOn; writeVolDiffPref(st.volDiffOn); syncToolbarState(); redrawAllFromCache();
    if (st.volDiffOn && st.period === 'intraday') { const need = st.cells.filter((c) => c.ready && !c.volDiff); if (need.length) loadVolBaselines(st.baseGate.begin(), need); }
  }

  bindCompareEvents(st, {
    closeCompare, loadAll, reshuffle, redrawAllFromCache, applyCursor, clearCursor,
    syncToolbarState, updateNote, failStatus, pageBy, reorderCells, toggleVolDiff, scheduleLiveTimer,
  });

  await computeShown(); buildCells(); syncToolbarState(); scheduleLiveTimer(); await loadAll();
  return { close: closeCompare, refresh: () => loadAll({ force: true }), getPeriod: () => st.period, getCols: () => st.cols };
}

/** 关闭多股对比浮窗（幂等，未打开时安全无操作）。 */
export function closeCompare() {
  const st = _active; _active = null;
  if (st) {
    st.closed = true; st.gate.invalidate(); st.baseGate.invalidate();
    sharedCache.abortScope('kcmp'); sharedCache.abortScope('kcmp_base');
    if (st.inflight) { try { st.inflight.abort(); } catch (e) {} st.inflight = null; }
    if (st.raf) { (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame : clearTimeout)(st.raf); st.raf = 0; }
    if (st.resizeTimer) { clearTimeout(st.resizeTimer); st.resizeTimer = 0; }
    if (st.liveTimer) { clearInterval(st.liveTimer); st.liveTimer = 0; }
    if (st._onKey && typeof document !== 'undefined') document.removeEventListener('keydown', st._onKey, true);
    if (st._onResize && typeof window !== 'undefined') window.removeEventListener('resize', st._onResize);
    if (st._mo) { try { st._mo.disconnect(); } catch (e) {} st._mo = null; }
    if (st._ro) { try { st._ro.disconnect(); } catch (e) {} st._ro = null; }
    if (st.root && st.root.parentNode) st.root.remove();
  }
  if (typeof document !== 'undefined') { const stray = document.getElementById(MODAL_ID); if (stray && stray.parentNode) stray.remove(); }
  overlayPop();
}

export const openCompareStandalone = openCompare;
export default { openCompare, closeCompare, openCompareStandalone };
