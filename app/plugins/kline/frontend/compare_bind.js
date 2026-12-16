// K 线插件 · 多股并列对比 · 交互绑定（组合拖选 / 翻页 / DnD 排序 / 游标 / 缩放平移 / 快捷键）
import {
  OVERLAY_KEY, comboCellAt, comboOf, comboRect, indexFromX, normalizeCombo,
  normalizePeriod, normalizeSort, writeCap, writeCols, writePeriod, writeSort, zoomView,
} from './compare_model.js?v=0.9.72';
import { DEFAULT_VIEW_SPAN, paintCellCanvas, renderQuoteAndReadout, visibleSlice } from './compare_render.js?v=0.9.72';

const hit = (ev, sel) => ev.target?.closest?.(sel) || null;
const nextFrame = (fn) => (typeof requestAnimationFrame === 'function' ? requestAnimationFrame(fn) : setTimeout(fn, 16));

export function bindCompareEvents(st, act) {
  const { root, dom } = st;
  const cellOf = (el) => st.cells.find((c) => c.el === el);
  const dailyPlotCell = (ev) => {
    const plot = hit(ev, '.kcmp-plot'), cell = plot && cellOf(plot.closest('.kcmp-cell'));
    return (plot && cell?.ready && cell.data?.kind === 'daily') ? { plot, cell } : null;
  };
  const runReshuffle = (label) => act.reshuffle().catch((err) => {
    console.warn(`[kcmp] ${label}失败`, err);
    act.failStatus(`${label}失败：${err?.message || err}`);
  });
  const applyView = (next) => { st.view = next; st.cells.forEach((c) => { c.view = st.view; }); };
  const repaintCells = () => {
    st.cells.forEach((c) => { if (c.ready) paintCellCanvas(c); });
    if (st.cursor) act.applyCursor(); else st.cells.forEach((c) => renderQuoteAndReadout(c, null));
    act.updateNote();
  };
  const scheduleRedraw = (ms) => { if (!st.closed) { clearTimeout(st.resizeTimer); st.resizeTimer = setTimeout(act.redrawAllFromCache, ms); } };

  function paintCombo() {
    if (!dom.mat || !dom.popRo) return;
    const { anchor: a, cur: b } = st.pop;
    const r1 = Math.min(a.r, b.r), r2 = Math.max(a.r, b.r), c1 = Math.min(a.c, b.c), c2 = Math.max(a.c, b.c);
    Array.prototype.forEach.call(dom.mat.children, (cell) => {
      const r = Number(cell.getAttribute('data-r')), c = Number(cell.getAttribute('data-c'));
      cell.classList.toggle('is-on', r >= r1 && r <= r2 && c >= c1 && c <= c2);
    });
    const k = comboRect(a.r, a.c, b.r, b.c);
    dom.popRo.textContent = `显示${k.rows}行×${k.cols}列 · 共 ${k.n} 只`;
  }
  function openPop() {
    if (!dom.pop) return;
    const k = comboOf(st.cols, st.cap);
    Object.assign(st.pop, { open: true, drag: false, anchor: { r: 1, c: 1 }, cur: { r: k.rows, c: k.cols } });
    dom.pop.hidden = false; dom.btn?.setAttribute('aria-expanded', 'true');
    paintCombo();
    try { dom.mat?.focus?.({ preventScroll: true }); } catch {}
  }
  function closePop() {
    if (!dom.pop || !st.pop.open) return;
    st.pop.open = st.pop.drag = false; dom.pop.hidden = true;
    dom.btn?.setAttribute('aria-expanded', 'false');
  }
  function switchPeriod(nextP) {
    const np = normalizePeriod(nextP, null);
    if (!np || np === st.period) return;
    st.period = writePeriod(np);
    if (np !== 'intraday') st.lastCandle = np;
    applyView({ span: DEFAULT_VIEW_SPAN, offset: 0 });
    act.syncToolbarState(); act.scheduleLiveTimer?.(); act.loadAll();
  }
  function applyCombo(rows, colsN) {
    const k = normalizeCombo(rows, colsN), prevCols = st.cols, prevCap = st.cap;
    st.cols = writeCols(k.cols); st.cap = writeCap(k.n); st.rows = k.rows;
    dom.grid.setAttribute('data-cols', String(st.cols)); dom.grid.setAttribute('data-rows', String(st.rows));
    act.syncToolbarState();
    if (st.cap !== prevCap) { st.page = 0; return runReshuffle('换组合'); }
    if (st.cols !== prevCols) nextFrame(act.redrawAllFromCache);
  }
  const commitCombo = () => { const k = comboRect(st.pop.anchor.r, st.pop.anchor.c, st.pop.cur.r, st.pop.cur.c); closePop(); applyCombo(k.rows, k.cols); };

  dom.pop?.addEventListener('click', (ev) => {
    const parts = String(hit(ev, '[data-kcmp-preset]')?.getAttribute('data-kcmp-preset') || '').split('x');
    if (parts.length === 2) { closePop(); applyCombo(Number(parts[0]), Number(parts[1])); }
  });

  if (dom.mat) {
    const cellAt = (ev) => comboCellAt(ev.clientX, ev.clientY, dom.mat.getBoundingClientRect());
    dom.mat.addEventListener('pointerdown', (ev) => {
      if (ev.button != null && ev.button !== 0) return;
      ev.preventDefault();
      const at = cellAt(ev);
      st.pop.anchor = { r: at.r, c: at.c }; st.pop.cur = { r: at.r, c: at.c }; st.pop.drag = true;
      try { dom.mat.setPointerCapture(ev.pointerId); } catch {}
      paintCombo();
    });
    dom.mat.addEventListener('pointermove', (ev) => {
      if (!st.pop.drag) return;
      const at = cellAt(ev);
      if (at.r !== st.pop.cur.r || at.c !== st.pop.cur.c) { st.pop.cur = { r: at.r, c: at.c }; paintCombo(); }
    });
    dom.mat.addEventListener('pointerup', (ev) => {
      if (!st.pop.drag) return;
      st.pop.drag = false;
      try { dom.mat.releasePointerCapture(ev.pointerId); } catch {}
      commitCombo();
    });
    dom.mat.addEventListener('pointercancel', () => { st.pop.drag = false; paintCombo(); });
    dom.mat.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); return commitCombo(); }
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); return closePop(); }
      const step = { ArrowDown: 1, ArrowUp: -1, ArrowRight: 1, ArrowLeft: -1 }[ev.key];
      if (step == null) return;
      ev.preventDefault();
      const vert = ev.key === 'ArrowDown' || ev.key === 'ArrowUp';
      st.pop.anchor = { r: 1, c: 1 };
      const next = normalizeCombo(vert ? st.pop.cur.r + step : st.pop.cur.r, vert ? st.pop.cur.c : st.pop.cur.c + step);
      st.pop.cur = { r: next.rows, c: next.cols }; paintCombo();
    });
  }

  let downOnScrim = false, upOnScrim = false;
  root.addEventListener('pointerdown', (ev) => {
    downOnScrim = ev.target === root; upOnScrim = false;
    if (st.pop.open && !hit(ev, '[data-kcmp-combo-wrap]')) closePop();
  }, true);
  root.addEventListener('pointerup', (ev) => { upOnScrim = ev.target === root; }, true);
  root.addEventListener('click', (ev) => {
    if (ev.target !== root) return;
    const both = downOnScrim && upOnScrim; downOnScrim = upOnScrim = false;
    if (both) act.closeCompare();
  });

  dom.top.addEventListener('click', (ev) => {
    if (hit(ev, '.kcmp-x')) return act.closeCompare();
    if (hit(ev, '[data-kcmp-pop]')) return;
    const pb = hit(ev, '[data-kcmp-period]');
    if (pb) return switchPeriod(pb.getAttribute('data-kcmp-period'));
    if (hit(ev, '[data-kcmp-combo]')) return st.pop.open ? closePop() : openPop();
    const pg = hit(ev, '[data-kcmp-pg]');
    if (pg) return act.pageBy?.(Number(pg.getAttribute('data-kcmp-pg')));
    if (hit(ev, '[data-kcmp-voldiff]')) return act.toggleVolDiff?.();
    if (hit(ev, '[data-kcmp-refresh]')) { st.quoteMap = null; act.loadAll({ force: true }); }
  });

  const sortSel = dom.top?.querySelector('[data-kcmp-sort]');
  sortSel?.addEventListener('change', () => {
    const nextSort = normalizeSort(sortSel.value, st.sort);
    if (nextSort === st.sort) return;
    st.sort = writeSort(nextSort); st.quoteMap = null; st.page = 0; runReshuffle('换排序');
  });

  dom.grid.addEventListener('pointermove', (ev) => {
    const dg = st.drag;
    if (dg) {
      const dx = ev.clientX - dg.x0;
      if (!dg.moved && Math.abs(dx) > 3) dg.moved = true;
      if (!dg.moved) return;
      const inner = Math.max(1, (dg.cell.plotW || 1) - dg.cell.padL - dg.cell.padR);
      const nextOffset = Math.max(0, Math.min(dg.n - dg.span, dg.offset0 + Math.round(dx * (dg.nVis / inner))));
      if (nextOffset !== st.view.offset) { act.clearCursor(); applyView({ span: dg.span, offset: nextOffset }); repaintCells(); }
      return;
    }
    const plot = hit(ev, '.kcmp-plot'), cell = plot && cellOf(plot.closest('.kcmp-cell'));
    if (!cell?.ready || !(cell.n > 0)) return act.clearCursor();
    const rect = plot.getBoundingClientRect();
    if (!(rect.width > cell.padL + cell.padR)) return;
    const idx = indexFromX(ev.clientX - rect.left, cell.padL, rect.width - cell.padR, cell.n);
    if (idx === null) return act.clearCursor();
    if (st.cursor?.refCode === cell.code && st.cursor.refIdx === idx && st.cursor.refN === cell.n) return;
    st.cursor = { refCode: cell.code, refIdx: idx, refN: cell.n };
    if (!st.raf) st.raf = nextFrame(() => { st.raf = 0; if (!st.closed) act.applyCursor(); });
  });
  dom.grid.addEventListener('pointerleave', () => act.clearCursor());

  dom.grid.addEventListener('wheel', (ev) => {
    if (st.period === 'intraday') return;
    const dp = dailyPlotCell(ev);
    if (!dp) return;
    ev.preventDefault();
    const { plot, cell } = dp, n = cell.data.bars.length, vs = visibleSlice(cell), rect = plot.getBoundingClientRect();
    const idx = indexFromX(ev.clientX - rect.left, cell.padL, rect.width - cell.padR, vs.bars.length);
    const next = zoomView({ span: st.view.span || n, offset: st.view.offset }, { n, nVis: vs.bars.length, idx, factor: ev.deltaY > 0 ? 1.2 : 1 / 1.2 });
    if (next.span !== (st.view.span || n) || next.offset !== st.view.offset) { act.clearCursor(); applyView(next); repaintCells(); }
  }, { passive: false });

  dom.grid.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0 || st.period === 'intraday' || hit(ev, 'button')) return;
    const dp = dailyPlotCell(ev);
    if (!dp) return;
    const { plot, cell } = dp, n = cell.data.bars.length, span = Math.max(1, Math.min(st.view.span || n, n));
    st.drag = { x0: ev.clientX, offset0: st.view.offset, span, n, nVis: visibleSlice(cell).bars.length, cell, moved: false };
    try { plot.setPointerCapture(ev.pointerId); } catch {}
    plot.classList.add('is-drag');
  });
  dom.grid.addEventListener('pointerup', (ev) => {
    const dg = st.drag; st.drag = null;
    if (dg?.moved) { st.suppressClick = true; setTimeout(() => { st.suppressClick = false; }, 400); }
    hit(ev, '.kcmp-plot')?.classList.remove('is-drag');
  });
  dom.grid.addEventListener('dblclick', (ev) => {
    if (st.period !== 'intraday' && hit(ev, '.kcmp-plot')) { applyView({ span: DEFAULT_VIEW_SPAN, offset: 0 }); repaintCells(); }
  });
  dom.grid.addEventListener('click', (ev) => {
    if (st.suppressClick) { st.suppressClick = false; return; }
    if (hit(ev, '[data-kcmp-to-daily]')) { ev.stopPropagation(); return switchPeriod('d'); }
    if (ev.detail > 1) return;
    const cell = cellOf(hit(ev, '.kcmp-cell'));
    if (!cell) return;
    const list = (st.orderedCodes?.length ? st.orderedCodes : st.allCodes).slice();
    document.dispatchEvent(new CustomEvent('panel:open-kline', { detail: { code: cell.code, name: cell.name || '', list }, cancelable: true }));
  });

  // HTML5 卡头拖拽换位
  let dragCode = null, dropEl = null;
  const clearDnd = () => {
    dropEl?.classList.remove('is-drop'); dropEl = null;
    dom.grid?.querySelector('.kcmp-cell.is-dragging')?.classList.remove('is-dragging');
    dragCode = null;
  };
  dom.grid.addEventListener('dragstart', (ev) => {
    const cellEl = hit(ev, '.kcmp-hd')?.closest('.kcmp-cell');
    if (!cellEl) return ev.preventDefault();
    dragCode = cellEl.getAttribute('data-code') || '';
    cellEl.classList.add('is-dragging');
    if (ev.dataTransfer) { ev.dataTransfer.effectAllowed = 'move'; try { ev.dataTransfer.setData('text/plain', dragCode); } catch {} }
  });
  dom.grid.addEventListener('dragover', (ev) => {
    const cellEl = dragCode && hit(ev, '.kcmp-cell');
    if (!cellEl) return;
    ev.preventDefault();
    if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move';
    if (dropEl && dropEl !== cellEl) dropEl.classList.remove('is-drop');
    dropEl = cellEl;
    if (cellEl.getAttribute('data-code') !== dragCode) cellEl.classList.add('is-drop');
  });
  dom.grid.addEventListener('drop', (ev) => {
    if (!dragCode) return;
    ev.preventDefault();
    const toCode = hit(ev, '.kcmp-cell')?.getAttribute('data-code');
    if (toCode && toCode !== dragCode) act.reorderCells?.(dragCode, toCode);
    clearDnd();
  });
  dom.grid.addEventListener('dragend', clearDnd);

  st._onKey = (ev) => {
    const ov = typeof window !== 'undefined' && window.__v2Overlay;
    const isTop = !ov || typeof ov.top !== 'function' || ov.top() === OVERLAY_KEY;
    if (ev.key === 'Escape') {
      if (st.pop.open) { ev.preventDefault(); ev.stopImmediatePropagation(); return closePop(); }
      if (isTop) { ev.preventDefault(); ev.stopImmediatePropagation(); act.closeCompare(); }
      return;
    }
    if (!isTop || st.pop.open || /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target?.tagName || '')) return;
    if (ev.key === 'PageDown') { ev.preventDefault(); act.pageBy?.(1); }
    else if (ev.key === 'PageUp') { ev.preventDefault(); act.pageBy?.(-1); }
    else if (ev.key === ' ' && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      ev.preventDefault(); switchPeriod(st.period === 'intraday' ? (st.lastCandle || 'd') : 'intraday');
    }
  };
  document.addEventListener('keydown', st._onKey, true);
  st._onResize = () => scheduleRedraw(100);
  window.addEventListener('resize', st._onResize);

  if (typeof MutationObserver === 'function' && document.documentElement) {
    st._mo = new MutationObserver(() => { if (!st.closed) act.redrawAllFromCache(); });
    st._mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-fs'] });
  }
  if (typeof ResizeObserver === 'function' && dom.grid) {
    st._ro = new ResizeObserver(() => scheduleRedraw(80));
    st._ro.observe(dom.grid);
  }
}
