// K 线插件 · 多股并列对比浮窗入口协调模块（生命周期管理与模型汇总导出）
import { injectCompareCss } from './compare.css.js?v=0.9.72';
import {
  CMP_PAD, CONCURRENCY, MODAL_ID, SORTS, alignFromRight, clampCap, clampCols, comboLabel,
  comboOf, dedupCodes, esc, finite, isTiCode, latestGate, normalizePeriod, normalizeSort,
  periodSpec, pool, readCap, readCols, readPeriod, readSort, sortCodes, writeSort, xForIndex,
} from './compare_model.js?v=0.9.72';
import {
  DEFAULT_VIEW_SPAN, cellHtml, clearCanvas, fetchCandle, fetchIntraday, fetchSortQuotes,
  overlayPop, overlayPush, paintCellCanvas, renderQuoteAndReadout, setCellMsg, toolbarHtml,
} from './compare_render.js?v=0.9.72';
import { bindCompareEvents } from './compare_bind.js?v=0.9.72';
import { buildIntradayVolSeries, computeVolDiff, isTradingHours, sharedCache } from './v2/data_cache.js?v=0.9.72';
import { isStockCode } from './v2/store.js?v=0.9.72';

export * from './compare_model.js?v=0.9.72';

const VOL_DIFF_LS_KEY = 'v2.kline.volDiff', LIVE_REFRESH_MS = 30000;
let _active = null;

const cancelFrame = (id) => (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame : clearTimeout)(id);
const readVolDiffPref = () => { try { return typeof localStorage === 'undefined' || localStorage.getItem(VOL_DIFF_LS_KEY) !== '0'; } catch { return true; } };
const writeVolDiffPref = (on) => { try { if (typeof localStorage !== 'undefined') localStorage.setItem(VOL_DIFF_LS_KEY, on ? '1' : '0'); } catch {} };
const code6Of = (code) => { const s = String(code || '').trim().toUpperCase(); return /^\d{6}\.(SH|SZ|BJ)$/.test(s) ? s.slice(0, 6) : s; };

export async function openCompare(o) {
  const opt = o || {};
  injectCompareCss(); closeCompare();

  const allCodes = dedupCodes(opt.codes), capRaw = opt.cap ?? opt.max ?? opt.limit ?? null;
  const capRead = capRaw != null ? clampCap(capRaw, readCap()) : readCap();
  const sort = opt.sort != null ? normalizeSort(opt.sort, readSort()) : readSort();
  const period = opt.period != null ? normalizePeriod(opt.period, readPeriod()) : readPeriod();
  const colsRead = opt.cols != null ? clampCols(opt.cols, readCols()) : readCols();
  const combo = comboOf(colsRead, capRead), cap = combo.n, cols = combo.cols, volDiffOn = readVolDiffPref();
  const shownCodes = allCodes.slice(0, cap);

  const root = document.createElement('div');
  root.id = MODAL_ID; root.className = 'kcmp-scrim';
  root.setAttribute('role', 'dialog'); root.setAttribute('aria-modal', 'true'); root.setAttribute('aria-label', '多股并列对比');
  root.innerHTML = `<div class="kcmp-modal">${toolbarHtml(period, cols, shownCodes.length, allCodes.length, cap, sort, { page: 0, volDiffOn })}<div class="kcmp-body"><div class="kcmp-grid" data-cols="${cols}" data-rows="${combo.rows}"></div><div class="kcmp-note" hidden></div></div></div>`;
  document.body.appendChild(root);

  const q = (sel) => root.querySelector(sel);
  const st = {
    root, api: opt.api || null, allCodes, orderedCodes: allCodes.slice(), cap, rows: combo.rows, page: 0, sort,
    quoteMap: null, scoreMap: Object.create(null), scoreOff: false, sortNote: '', volDiffOn,
    view: { span: DEFAULT_VIEW_SPAN, offset: 0 }, drag: null, suppressClick: false, codes: shownCodes,
    period, lastCandle: period === 'intraday' ? 'd' : period, cols, cells: [],
    gate: latestGate(), baseGate: latestGate(), inflight: null, cursor: null,
    raf: 0, resizeTimer: 0, liveTimer: 0, closed: false,
    dom: {
      top: q('.kcmp-top'), count: q('.kcmp-count'), status: q('.kcmp-status'), grid: q('.kcmp-grid'),
      note: q('.kcmp-note'), btn: q('[data-kcmp-combo]'), btnLabel: q('[data-kcmp-combo-label]'),
      pop: q('[data-kcmp-pop]'), mat: q('[data-kcmp-mat]'), popRo: q('[data-kcmp-pop-ro]'),
      pgTxt: q('[data-kcmp-pg-txt]'), pgPrev: q('[data-kcmp-pg="-1"]'), pgNext: q('[data-kcmp-pg="1"]'), vdBtn: q('[data-kcmp-voldiff]'),
    },
    pop: { open: false, anchor: { r: 1, c: 1 }, cur: { r: 1, c: 1 }, drag: false },
    _onKey: null, _onResize: null, _mo: null, _ro: null,
  };
  _active = st; overlayPush();

  const totalPages = () => Math.max(1, Math.ceil(st.orderedCodes.length / Math.max(1, st.cap)));
  const slicePage = () => st.orderedCodes.slice(st.page * st.cap, (st.page + 1) * st.cap);
  const resetCell = (c) => { Object.assign(c, { ready: false, data: null, volDiff: null, n: 0 }); clearCanvas(c.canvas); renderQuoteAndReadout(c, null); };

  async function computeShown() {
    let ordered = st.allCodes.slice(); st.sortNote = '';
    if (st.sort !== 'list' && ordered.length > 1) {
      if (!st.quoteMap) {
        try { st.quoteMap = await fetchSortQuotes(st.api, ordered.map((x) => x.code)); }
        catch (err) { st.quoteMap = {}; st.sortNote = `排序行情拉取失败（${err?.message || err}），已按页面顺序`; }
      }
      if (!st.sortNote) {
        if (st.sort !== 'code_asc') {
          const miss = ordered.filter((x) => !st.quoteMap[x.code]).length;
          if (miss) st.sortNote = `${miss} 只无行情，已排在末尾`;
        }
        ordered = sortCodes(ordered, st.sort, st.quoteMap);
      }
    }
    st.orderedCodes = ordered; st.page = Math.max(0, Math.min(st.page, totalPages() - 1)); st.codes = slicePage();
  }

  function updateNote() {
    if (!st.dom.note) return;
    const msgs = [];
    if (st.orderedCodes.length > st.codes.length) {
      const spec = SORTS.find((s) => s.key === st.sort) || SORTS[0];
      msgs.push(`共 ${st.orderedCodes.length} 只，按「${spec.label}」第 ${st.page + 1}/${totalPages()} 页（PgUp/PgDn 翻页）`);
    }
    if (st.sortNote) msgs.push(st.sortNote);
    if (st.period !== 'intraday') {
      const nMax = st.cells.reduce((m, c) => Math.max(m, c.data?.bars?.length || 0), 0);
      if (st.view.span && nMax && (st.view.span !== Math.min(DEFAULT_VIEW_SPAN, nMax) || st.view.offset > 0)) {
        msgs.push(`视窗：近 ${st.view.span} 根${st.view.offset ? `（往前 ${st.view.offset} 根）` : ''} · 双击还原`);
      }
    }
    const text = msgs.join('；'); st.dom.note.textContent = text; st.dom.note.hidden = !text;
  }

  function updateStatus(done, ok, fail) {
    if (!st.dom.status) return;
    const pLabel = periodSpec(st.period)?.label || st.period, total = st.cells.length;
    st.dom.status.className = (!total || (done >= total && fail > 0)) ? 'kcmp-status is-warn' : 'kcmp-status';
    st.dom.status.textContent = !total ? '无标的'
      : done < total ? `${pLabel} · 加载中 ${done}/${total}…`
      : fail > 0 ? `${pLabel} · 成功 ${ok}/${total}，${fail} 格不可用` : `${pLabel} · 已同步 ${ok}/${total}`;
  }

  function syncScoreBadges() {
    st.cells.forEach((c) => {
      const hit = st.scoreMap[code6Of(c.code)]?.hit;
      const bad = !!(hit && Array.isArray(hit[2]) && hit[2].some((a) => Array.isArray(a) && a[0] === 'bad'));
      c.el.classList.toggle('is-risk', bad);
      if (!c.badgeEl) return;
      if (!hit) { c.badgeEl.hidden = true; return; }
      const sc = finite(hit[5]), gr = hit[6] ? String(hit[6]).trim().toUpperCase() : '';
      const txt = bad ? `雷${sc != null ? ' ' + Math.round(sc) : ''}` : `${sc != null ? Math.round(sc) : '—'}${gr ? ' ' + gr : ''}`;
      c.badgeEl.classList.toggle('is-bad', bad); c.badgeEl.innerHTML = `<span role="button">${esc(txt)}</span>`; c.badgeEl.hidden = false;
    });
  }

  async function loadBatchScores(list) {
    if (st.scoreOff || st.closed) return;
    const stockCodes = (list || []).map((x) => x.code).filter(isStockCode);
    if (!stockCodes.length) return;
    try {
      const data = await sharedCache.getBatchScores(stockCodes, { scope: 'kcmp' });
      if (st.closed || !data?.map) return;
      Object.keys(data.map).forEach((c6) => { st.scoreMap[c6] = { hit: data.map[c6], card: data.cards?.[c6] || null }; });
      syncScoreBadges();
    } catch (err) { if (Number(err?.status) === 404) st.scoreOff = true; }
  }

  function buildCells() {
    st.cursor = null; st.view = { span: DEFAULT_VIEW_SPAN, offset: 0 }; st.rows = comboOf(st.cols, st.cap).rows;
    st.dom.grid.setAttribute('data-cols', String(st.cols)); st.dom.grid.setAttribute('data-rows', String(st.rows));
    if (st.dom.count) st.dom.count.textContent = `${st.codes.length} / ${st.orderedCodes.length} 只`;
    updateNote();
    if (!st.codes.length) {
      st.cells = []; st.dom.grid.innerHTML = '<div class="kcmp-empty">未提供可对比的股票代码（请传入非空的 codes 列表）</div>';
      return updateStatus(0, 0, 0);
    }
    st.dom.grid.innerHTML = st.codes.map(cellHtml).join('');
    st.cells = Array.from(st.dom.grid.querySelectorAll('.kcmp-cell')).map((el, i) => ({
      code: st.codes[i].code, name: st.codes[i].name, el,
      badgeEl: el.querySelector('.kcmp-badge'), quoteEl: el.querySelector('.kcmp-quote'),
      roEl: el.querySelector('.kcmp-ro'), plotEl: el.querySelector('.kcmp-plot'),
      canvas: el.querySelector('.kcmp-cv'), curEl: el.querySelector('.kcmp-cur'), msgEl: el.querySelector('.kcmp-msg'),
      ready: false, data: null, volDiff: null, volDiffOn: st.volDiffOn, rows: st.rows,
      n: 0, padL: CMP_PAD, padR: CMP_PAD, plotW: 0, qSig: '', view: st.view,
    }));
    syncScoreBadges();
  }

  function applyCursor() {
    const cur = st.cursor;
    for (const c of st.cells) {
      if (!cur || !c.ready || !(c.n > 0)) { c.el.classList.remove('is-cur'); renderQuoteAndReadout(c, null); continue; }
      const j = alignFromRight(cur.refIdx, cur.refN, c.n);
      if (j === null) { c.el.classList.remove('is-cur'); renderQuoteAndReadout(c, -1); continue; }
      const w = c.plotW || c.canvas.clientWidth;
      if (w > c.padL + c.padR) { c.curEl.style.left = xForIndex(j, c.n, c.padL, w - c.padR).toFixed(1) + 'px'; c.el.classList.add('is-cur'); }
      else c.el.classList.remove('is-cur');
      renderQuoteAndReadout(c, j);
    }
  }
  function clearCursor() { if (st.raf) { cancelFrame(st.raf); st.raf = 0; } if (st.cursor) { st.cursor = null; applyCursor(); } }
  function redrawAllFromCache() {
    if (st.closed) return;
    st.cells.forEach((c) => { c.rows = st.rows; c.volDiffOn = st.volDiffOn; if (c.ready) paintCellCanvas(c); });
    if (st.cursor) applyCursor(); else st.cells.forEach((c) => renderQuoteAndReadout(c, null));
  }

  function syncToolbarState() {
    const d = st.dom;
    if (!d.top) return;
    d.top.querySelectorAll('[data-kcmp-period]').forEach((b) => b.setAttribute('aria-pressed', String(b.getAttribute('data-kcmp-period') === st.period)));
    const sel = d.top.querySelector('[data-kcmp-sort]');
    if (sel && sel.value !== st.sort) sel.value = st.sort;
    const k = comboOf(st.cols, st.cap), lbl = comboLabel(k.rows, k.cols), tp = totalPages();
    st.rows = k.rows;
    if (d.btnLabel) d.btnLabel.textContent = lbl;
    d.btn?.setAttribute('title', `同屏 ${lbl}（${k.n} 只） · 点开拖格子改行列`);
    d.pop?.querySelectorAll('[data-kcmp-preset]').forEach((b) => b.classList.toggle('is-on', b.getAttribute('data-kcmp-preset') === `${k.rows}x${k.cols}`));
    if (d.pgTxt) d.pgTxt.textContent = `${st.page + 1}/${tp}`;
    if (d.pgPrev) d.pgPrev.disabled = st.page <= 0;
    if (d.pgNext) d.pgNext.disabled = st.page >= tp - 1;
    if (d.count) d.count.textContent = `${st.codes.length} / ${st.orderedCodes.length} 只`;
    if (d.vdBtn) { d.vdBtn.hidden = st.period !== 'intraday'; d.vdBtn.setAttribute('aria-pressed', String(st.volDiffOn)); }
  }

  async function loadVolBaselines(bSeq, targetCells) {
    await pool(targetCells, 2, async (cell) => {
      const ok = () => !st.closed && st.baseGate.isLatest(bSeq) && cell.ready && cell.data?.kind === 'intraday';
      if (!ok()) return;
      try {
        const d = cell.data.d;
        const base = await sharedCache.getVolBaseline(cell.code, d?.date ? String(d.date) : '', 'prev', { scope: 'kcmp_base' });
        if (!ok()) return;
        cell.volDiff = base ? computeVolDiff(buildIntradayVolSeries(d), base) : null;
        paintCellCanvas(cell);
        renderQuoteAndReadout(cell, st.cursor ? alignFromRight(st.cursor.refIdx, st.cursor.refN, cell.n) : null);
      } catch {}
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
    if (!o.silent) { try { st.inflight?.abort(); } catch {} }
    const ac = typeof AbortController === 'function' ? new AbortController() : { signal: null, abort() {} };
    if (!o.silent) st.inflight = ac;
    const seq = st.gate.begin(), bSeq = st.baseGate.begin(), periodAtCall = st.period;
    const isLatest = () => !st.closed && st.gate.isLatest(seq) && !ac.signal?.aborted;
    let done = 0, okCount = 0, failCount = 0;
    const intradayOk = [];
    if (!o.silent) { st.cells.forEach((c) => { if (!c.ready) setCellMsg(c, '载入中…', ''); }); updateStatus(0, 0, 0); }

    await pool(st.cells, CONCURRENCY, async (cell) => {
      if (!isLatest()) return;
      try {
        const data = periodAtCall === 'intraday'
          ? await fetchIntraday(st.api, cell.code, ac.signal, { force: !!o.force })
          : await fetchCandle(cell.code, periodAtCall, ac.signal, { force: !!o.force });
        if (!isLatest()) return;
        if (data.kind === 'intraday' && !(data.idx.pre > 0)) {
          resetCell(cell); setCellMsg(cell, '缺昨收，无法定涨跌幅轴', 'warn'); failCount++;
        } else {
          Object.assign(cell, { ready: true, data, n: data.n, rows: st.rows, volDiffOn: st.volDiffOn });
          if (data.kind !== 'intraday') cell.volDiff = null;
          setCellMsg(cell, '', ''); paintCellCanvas(cell);
          renderQuoteAndReadout(cell, st.cursor ? alignFromRight(st.cursor.refIdx, st.cursor.refN, cell.n) : null);
          if (data.kind === 'intraday') intradayOk.push(cell);
          okCount++;
        }
      } catch (err) {
        if (!isLatest()) return;
        const msg = err?.message ? String(err.message) : String(err || '请求失败');
        if (!o.silent || !cell.ready) {
          resetCell(cell);
          const expected = /板块指数只有日线\/周线|无.*数据|暂不可用/.test(msg);
          setCellMsg(cell, expected ? msg : `加载失败：${msg}`, expected ? 'warn' : 'err', isTiCode(cell.code));
        }
        failCount++;
      } finally { if (isLatest() && !o.silent) updateStatus(++done, okCount, failCount); }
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
    st.page = next; st.codes = slicePage(); buildCells(); syncToolbarState(); await loadAll();
  };
  function reorderCells(fromCode, toCode) {
    if (!fromCode || !toCode || fromCode === toCode) return;
    const move = (arr) => { const i = arr.findIndex((x) => x.code === fromCode), j = arr.findIndex((x) => x.code === toCode); if (i >= 0 && j >= 0) arr.splice(j, 0, arr.splice(i, 1)[0]); };
    move(st.orderedCodes); move(st.allCodes); st.sort = writeSort('list'); st.codes = slicePage();
    const keep = Object.create(null);
    st.cells.forEach((c) => { keep[c.code] = { ready: c.ready, data: c.data, volDiff: c.volDiff, n: c.n }; });
    buildCells(); syncToolbarState();
    st.cells.forEach((c) => { const p = keep[c.code]; if (p?.ready && p.data) { Object.assign(c, p); setCellMsg(c, '', ''); paintCellCanvas(c); renderQuoteAndReadout(c, null); } });
  }
  function toggleVolDiff() {
    st.volDiffOn = !st.volDiffOn; writeVolDiffPref(st.volDiffOn); syncToolbarState(); redrawAllFromCache();
    if (st.volDiffOn && st.period === 'intraday') {
      const need = st.cells.filter((c) => c.ready && !c.volDiff);
      if (need.length) loadVolBaselines(st.baseGate.begin(), need);
    }
  }

  bindCompareEvents(st, {
    closeCompare, loadAll, reshuffle, redrawAllFromCache, applyCursor, clearCursor,
    syncToolbarState, updateNote, failStatus, pageBy, reorderCells, toggleVolDiff, scheduleLiveTimer,
  });

  await computeShown(); buildCells(); syncToolbarState(); scheduleLiveTimer(); await loadAll();
  return { close: closeCompare, refresh: () => loadAll({ force: true }), getPeriod: () => st.period, getCols: () => st.cols };
}

export function closeCompare() {
  const st = _active; _active = null;
  if (st) {
    st.closed = true; st.gate.invalidate(); st.baseGate.invalidate();
    sharedCache.abortScope('kcmp'); sharedCache.abortScope('kcmp_base');
    try { st.inflight?.abort(); } catch {}
    if (st.raf) cancelFrame(st.raf);
    if (st.resizeTimer) clearTimeout(st.resizeTimer);
    if (st.liveTimer) clearInterval(st.liveTimer);
    if (st._onKey && typeof document !== 'undefined') document.removeEventListener('keydown', st._onKey, true);
    if (st._onResize && typeof window !== 'undefined') window.removeEventListener('resize', st._onResize);
    try { st._mo?.disconnect(); } catch {}
    try { st._ro?.disconnect(); } catch {}
    st.root?.remove();
  }
  if (typeof document !== 'undefined') document.getElementById(MODAL_ID)?.remove();
  overlayPop();
}

export const openCompareStandalone = openCompare;
export default { openCompare, closeCompare, openCompareStandalone };
