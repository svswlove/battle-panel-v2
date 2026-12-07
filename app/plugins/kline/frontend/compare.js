/**
 * K 线插件 · 多股并列对比浮窗（原生 ES module，零外部依赖）
 * ----------------------------------------------------------------------------
 * 入口协调模块：汇总导出纯函数模型、管理浮窗生命周期（openCompare / closeCompare）。
 */

import { injectCompareCss } from './compare.css.js?v=0.9.68';
import {
  CMP_PAD,
  CONCURRENCY,
  MODAL_ID,
  SORTS,
  alignFromRight,
  clampCap,
  clampCols,
  comboLabel,
  comboOf,
  dedupCodes,
  latestGate,
  normalizePeriod,
  normalizeSort,
  periodSpec,
  pool,
  readCap,
  readCols,
  readPeriod,
  readSort,
  sortCodes,
  xForIndex,
} from './compare_model.js?v=0.9.68';
import {
  cellHtml,
  clearCanvas,
  fetchCandle,
  fetchIntraday,
  fetchSortQuotes,
  overlayPop,
  overlayPush,
  paintCellCanvas,
  renderQuoteAndReadout,
  setCellMsg,
  toolbarHtml,
} from './compare_render.js?v=0.9.68';
import { bindCompareEvents } from './compare_bind.js?v=0.9.68';

export * from './compare_model.js?v=0.9.68';

let _active = null;

/**
 * 打开多股并列对比浮窗（单例：再开会先关闭旧窗）。
 * @param {object} o { api, codes: [{code, name}], period?, cols?, cap?, sort? }
 */
export async function openCompare(o) {
  const opt = o || {};
  injectCompareCss();
  closeCompare();

  const allCodes = dedupCodes(opt.codes);
  const capRaw = opt.cap != null ? opt.cap : (opt.max != null ? opt.max : (opt.limit != null ? opt.limit : null));
  const capRead = capRaw != null ? clampCap(capRaw, readCap()) : readCap();
  const sort = opt.sort != null ? normalizeSort(opt.sort, readSort()) : readSort();

  const period = opt.period != null
    ? normalizePeriod(opt.period, readPeriod())
    : readPeriod();
  const colsRead = opt.cols != null
    ? clampCols(opt.cols, readCols())
    : readCols();
  const combo = comboOf(colsRead, capRead);
  const cap = combo.n;
  const cols = combo.cols;
  const shownCodes = allCodes.slice(0, cap);

  const root = document.createElement('div');
  root.id = MODAL_ID;
  root.className = 'kcmp-scrim';
  root.setAttribute('role', 'dialog');
  root.setAttribute('aria-modal', 'true');
  root.setAttribute('aria-label', '多股并列对比');
  root.innerHTML = '<div class="kcmp-modal">'
    + toolbarHtml(period, cols, shownCodes.length, allCodes.length, cap, sort)
    + '<div class="kcmp-body">'
    +   '<div class="kcmp-grid" data-cols="' + cols + '"></div>'
    +   '<div class="kcmp-note" hidden></div>'
    + '</div>'
    + '</div>';
  document.body.appendChild(root);

  const st = {
    root: root,
    api: opt.api || null,
    allCodes: allCodes,
    cap: cap,
    sort: sort,
    quoteMap: null,
    sortNote: '',
    view: { span: 0, offset: 0 },
    drag: null,
    suppressClick: false,
    codes: shownCodes,
    period: period,
    cols: cols,
    cells: [],
    gate: latestGate(),
    inflight: null,
    cursor: null,
    raf: 0,
    resizeTimer: 0,
    closed: false,
    dom: {
      top: root.querySelector('.kcmp-top'),
      count: root.querySelector('.kcmp-count'),
      status: root.querySelector('.kcmp-status'),
      grid: root.querySelector('.kcmp-grid'),
      note: root.querySelector('.kcmp-note'),
      btn: root.querySelector('[data-kcmp-combo]'),
      btnLabel: root.querySelector('[data-kcmp-combo-label]'),
      pop: root.querySelector('[data-kcmp-pop]'),
      mat: root.querySelector('[data-kcmp-mat]'),
      popRo: root.querySelector('[data-kcmp-pop-ro]'),
    },
    pop: { open: false, anchor: { r: 1, c: 1 }, cur: { r: 1, c: 1 }, drag: false },
    _onKey: null,
    _onResize: null,
    _mo: null,
    _ro: null,
  };
  _active = st;
  overlayPush();

  async function computeShown() {
    let ordered = st.allCodes;
    st.sortNote = '';
    if (st.sort !== 'list' && ordered.length > 1) {
      if (!st.quoteMap) {
        try {
          st.quoteMap = await fetchSortQuotes(st.api, ordered.map((x) => x.code));
        } catch (err) {
          st.quoteMap = {};
          st.sortNote = '排序行情拉取失败（' + ((err && err.message) || err) + '），已按页面顺序';
          ordered = st.allCodes;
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
    st.codes = ordered.slice(0, st.cap);
  }

  function updateNote() {
    if (!st.dom.note) return;
    const msgs = [];
    if (st.allCodes.length > st.codes.length) {
      const spec = SORTS.find((s) => s.key === st.sort) || SORTS[0];
      msgs.push('共 ' + st.allCodes.length + ' 只，本屏按「' + spec.label + '」取前 ' + st.codes.length + ' 只');
    }
    if (st.sortNote) msgs.push(st.sortNote);
    if (st.period !== 'intraday') {
      const nMax = st.cells.reduce((m, c) => Math.max(m, (c.data && c.data.bars) ? c.data.bars.length : 0), 0);
      if (st.view.span && nMax && st.view.span < nMax) {
        msgs.push('视窗：近 ' + st.view.span + ' 根'
          + (st.view.offset ? ('（往前 ' + st.view.offset + ' 根）') : '')
          + ' · 双击还原');
      }
    }
    const text = msgs.join('；');
    st.dom.note.textContent = text;
    st.dom.note.hidden = !text;
  }

  function updateStatus(done, ok, fail) {
    if (!st.dom.status) return;
    const spec = periodSpec(st.period);
    const pLabel = spec ? spec.label : st.period;
    const total = st.cells.length;
    if (!total) {
      st.dom.status.textContent = '无标的';
      st.dom.status.className = 'kcmp-status is-warn';
      return;
    }
    if (done < total) {
      st.dom.status.textContent = pLabel + ' · 加载中 ' + done + '/' + total + '…';
      st.dom.status.className = 'kcmp-status';
      return;
    }
    if (fail > 0) {
      st.dom.status.textContent = pLabel + ' · 成功 ' + ok + '/' + total + '，' + fail + ' 格不可用';
      st.dom.status.className = 'kcmp-status is-warn';
      return;
    }
    st.dom.status.textContent = pLabel + ' · 已同步 ' + ok + '/' + total;
    st.dom.status.className = 'kcmp-status';
  }

  function buildCells() {
    st.cursor = null;
    st.view = { span: 0, offset: 0 };
    if (st.dom.count) st.dom.count.textContent = st.codes.length + ' / ' + st.allCodes.length + ' 只';
    updateNote();
    if (!st.codes.length) {
      st.cells = [];
      st.dom.grid.innerHTML = '';
      st.dom.grid.insertAdjacentHTML('beforeend',
        '<div class="kcmp-empty">未提供可对比的股票代码（请传入非空的 codes 列表）</div>');
      updateStatus(0, 0, 0);
      return;
    }
    st.dom.grid.innerHTML = st.codes.map(cellHtml).join('');
    st.cells = Array.from(st.dom.grid.querySelectorAll('.kcmp-cell')).map((el, i) => ({
      code: st.codes[i].code,
      name: st.codes[i].name,
      el: el,
      quoteEl: el.querySelector('.kcmp-quote'),
      roEl: el.querySelector('.kcmp-ro'),
      plotEl: el.querySelector('.kcmp-plot'),
      canvas: el.querySelector('.kcmp-cv'),
      curEl: el.querySelector('.kcmp-cur'),
      msgEl: el.querySelector('.kcmp-msg'),
      ready: false,
      data: null,
      n: 0,
      padL: CMP_PAD,
      padR: CMP_PAD,
      plotW: 0,
      qSig: '',
      view: st.view,
    }));
  }

  function applyCursor() {
    const cur = st.cursor;
    for (let k = 0; k < st.cells.length; k += 1) {
      const c = st.cells[k];
      if (!cur || !c.ready || !(c.n > 0)) {
        c.el.classList.remove('is-cur');
        renderQuoteAndReadout(c, null);
        continue;
      }
      const j = alignFromRight(cur.refIdx, cur.refN, c.n);
      if (j === null) {
        c.el.classList.remove('is-cur');
        renderQuoteAndReadout(c, -1);
        continue;
      }
      const w = c.plotW || c.canvas.clientWidth;
      if (w > c.padL + c.padR) {
        const x = xForIndex(j, c.n, c.padL, w - c.padR);
        c.curEl.style.left = x.toFixed(1) + 'px';
        c.el.classList.add('is-cur');
      } else {
        c.el.classList.remove('is-cur');
      }
      renderQuoteAndReadout(c, j);
    }
  }

  function clearCursor() {
    if (st.raf) {
      if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(st.raf);
      else clearTimeout(st.raf);
      st.raf = 0;
    }
    if (!st.cursor) return;
    st.cursor = null;
    applyCursor();
  }

  function redrawAllFromCache() {
    if (st.closed) return;
    for (let k = 0; k < st.cells.length; k += 1) {
      if (st.cells[k].ready) paintCellCanvas(st.cells[k]);
    }
    if (st.cursor) applyCursor();
  }

  function syncToolbarState() {
    if (!st.dom.top) return;
    Array.from(st.dom.top.querySelectorAll('[data-kcmp-period]')).forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-kcmp-period') === st.period ? 'true' : 'false');
    });
    const sel = st.dom.top.querySelector('[data-kcmp-sort]');
    if (sel && sel.value !== st.sort) sel.value = st.sort;
    const k = comboOf(st.cols, st.cap);
    if (st.dom.btnLabel) st.dom.btnLabel.textContent = comboLabel(k.rows, k.cols);
    if (st.dom.btn) {
      st.dom.btn.setAttribute('title',
        '同屏 ' + comboLabel(k.rows, k.cols) + '（' + k.n + ' 只） · 点开拖格子改行列');
    }
  }

  async function loadAll() {
    clearCursor();
    if (!st.cells.length) return;
    if (st.inflight) {
      try { st.inflight.abort(); } catch (e) { /* 已结束 */ }
    }
    const ac = typeof AbortController === 'function' ? new AbortController() : { signal: null, abort() {} };
    st.inflight = ac;
    const seq = st.gate.begin();
    const isLatest = () => !st.closed && st.gate.isLatest(seq) && !(ac.signal && ac.signal.aborted);
    const periodAtCall = st.period;

    let done = 0;
    let okCount = 0;
    let failCount = 0;
    for (let k = 0; k < st.cells.length; k += 1) {
      const c = st.cells[k];
      c.ready = false;
      c.data = null;
      c.n = 0;
      c.qSig = '';
      clearCanvas(c.canvas);
      renderQuoteAndReadout(c, null);
      setCellMsg(c, '载入中…', '');
    }
    updateStatus(0, 0, 0);

    await pool(st.cells, CONCURRENCY, async (cell) => {
      if (!isLatest()) return;
      try {
        const data = periodAtCall === 'intraday'
          ? await fetchIntraday(st.api, cell.code, ac.signal)
          : await fetchCandle(cell.code, periodAtCall, ac.signal);
        if (!isLatest()) return;
        if (data.kind === 'intraday' && !(data.idx.pre > 0)) {
          cell.ready = false;
          cell.data = null;
          cell.n = 0;
          clearCanvas(cell.canvas);
          renderQuoteAndReadout(cell, null);
          setCellMsg(cell, '缺昨收，无法定涨跌幅轴', 'warn');
          failCount += 1;
        } else {
          cell.ready = true;
          cell.data = data;
          cell.n = data.n;
          setCellMsg(cell, '', '');
          paintCellCanvas(cell);
          renderQuoteAndReadout(cell, null);
          if (st.cursor) applyCursor();
          okCount += 1;
        }
      } catch (err) {
        if (!isLatest()) return;
        const msg = (err && err.message) ? String(err.message) : String(err || '请求失败');
        cell.ready = false;
        cell.data = null;
        cell.n = 0;
        clearCanvas(cell.canvas);
        renderQuoteAndReadout(cell, null);
        const isExpected = /板块指数只有日线\/周线|无.*数据|暂不可用/.test(msg);
        setCellMsg(cell, isExpected ? msg : ('加载失败：' + msg), isExpected ? 'warn' : 'err');
        failCount += 1;
      } finally {
        if (isLatest()) {
          done += 1;
          updateStatus(done, okCount, failCount);
        }
      }
    }, ac.signal);

    if (isLatest()) {
      st.inflight = null;
      updateStatus(done, okCount, failCount);
    }
  }

  function failStatus(text) {
    if (st.dom.status) {
      st.dom.status.textContent = text;
      st.dom.status.className = 'kcmp-status is-warn';
    }
  }

  async function reshuffle() {
    await computeShown();
    buildCells();
    syncToolbarState();
    await loadAll();
  }

  bindCompareEvents(st, {
    closeCompare,
    loadAll,
    reshuffle,
    redrawAllFromCache,
    applyCursor,
    clearCursor,
    syncToolbarState,
    updateNote,
    failStatus,
  });

  await computeShown();
  buildCells();
  syncToolbarState();
  await loadAll();
  return {
    close: closeCompare,
    refresh: loadAll,
    getPeriod: () => st.period,
    getCols: () => st.cols,
  };
}

/** 关闭多股对比浮窗（幂等，未打开时安全无操作）。 */
export function closeCompare() {
  const st = _active;
  _active = null;
  if (st) {
    st.closed = true;
    st.gate.invalidate();
    if (st.inflight) {
      try { st.inflight.abort(); } catch (e) { /* 已结束 */ }
      st.inflight = null;
    }
    if (st.raf) {
      if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(st.raf);
      else clearTimeout(st.raf);
      st.raf = 0;
    }
    if (st.resizeTimer) {
      clearTimeout(st.resizeTimer);
      st.resizeTimer = 0;
    }
    if (st._onKey && typeof document !== 'undefined') {
      document.removeEventListener('keydown', st._onKey, true);
    }
    if (st._onResize && typeof window !== 'undefined') {
      window.removeEventListener('resize', st._onResize);
    }
    if (st._mo) {
      try { st._mo.disconnect(); } catch (e) { /* 忽略 */ }
      st._mo = null;
    }
    if (st._ro) {
      try { st._ro.disconnect(); } catch (e) { /* 忽略 */ }
      st._ro = null;
    }
    if (st.root && st.root.parentNode) st.root.remove();
  }
  if (typeof document !== 'undefined') {
    const stray = document.getElementById(MODAL_ID);
    if (stray && stray.parentNode) stray.remove();
  }
  overlayPop();
}

export const openCompareStandalone = openCompare;
export default { openCompare, closeCompare, openCompareStandalone };
