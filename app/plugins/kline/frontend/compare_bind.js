/**
 * K 线插件 · 多股并列对比 · 交互绑定（组合拖选 / 游标 / 缩放平移 / Esc 与遮罩关闭）。
 */

import {
  OVERLAY_KEY,
  comboCellAt,
  comboOf,
  comboRect,
  indexFromX,
  normalizeCombo,
  normalizePeriod,
  normalizeSort,
  writeCap,
  writeCols,
  writePeriod,
  writeSort,
  zoomView,
} from './compare_model.js?v=0.9.68';
import {
  paintCellCanvas,
  renderQuoteAndReadout,
  visibleSlice,
} from './compare_render.js?v=0.9.68';

export function bindCompareEvents(st, actions) {
  const { root } = st;
  const {
    closeCompare,
    loadAll,
    reshuffle,
    redrawAllFromCache,
    applyCursor,
    clearCursor,
    syncToolbarState,
    updateNote,
    failStatus,
  } = actions;

  function paintCombo() {
    if (!st.dom.mat || !st.dom.popRo) return;
    const a = st.pop.anchor;
    const b = st.pop.cur;
    const r1 = Math.min(a.r, b.r);
    const r2 = Math.max(a.r, b.r);
    const c1 = Math.min(a.c, b.c);
    const c2 = Math.max(a.c, b.c);
    Array.prototype.forEach.call(st.dom.mat.children, (cell) => {
      const r = Number(cell.getAttribute('data-r'));
      const c = Number(cell.getAttribute('data-c'));
      cell.classList.toggle('is-on', r >= r1 && r <= r2 && c >= c1 && c <= c2);
    });
    const k = comboRect(a.r, a.c, b.r, b.c);
    st.dom.popRo.textContent = '显示' + k.rows + '行×' + k.cols + '列 · 共 ' + k.n + ' 只';
  }

  function openPop() {
    if (!st.dom.pop) return;
    const k = comboOf(st.cols, st.cap);
    st.pop.open = true;
    st.pop.drag = false;
    st.pop.anchor = { r: 1, c: 1 };
    st.pop.cur = { r: k.rows, c: k.cols };
    st.dom.pop.hidden = false;
    if (st.dom.btn) st.dom.btn.setAttribute('aria-expanded', 'true');
    paintCombo();
    if (st.dom.mat && typeof st.dom.mat.focus === 'function') {
      try { st.dom.mat.focus({ preventScroll: true }); } catch (e) { /* 忽略 */ }
    }
  }

  function closePop() {
    if (!st.dom.pop || !st.pop.open) return;
    st.pop.open = false;
    st.pop.drag = false;
    st.dom.pop.hidden = true;
    if (st.dom.btn) st.dom.btn.setAttribute('aria-expanded', 'false');
  }

  function applyCombo(rows, colsN) {
    const k = normalizeCombo(rows, colsN);
    const prevCols = st.cols;
    const prevCap = st.cap;
    st.cols = writeCols(k.cols);
    st.cap = writeCap(k.n);
    st.dom.grid.setAttribute('data-cols', String(st.cols));
    syncToolbarState();
    if (st.cap !== prevCap) {
      reshuffle().catch((err) => {
        console.warn('[kcmp] 换组合失败', err);
        failStatus('换组合失败：' + (err && err.message ? err.message : err));
      });
      return;
    }
    if (st.cols !== prevCols) {
      const raf = typeof requestAnimationFrame === 'function'
        ? requestAnimationFrame : (fn) => setTimeout(fn, 16);
      raf(redrawAllFromCache);
    }
  }

  if (st.dom.mat) {
    const cellAt = (ev) => comboCellAt(ev.clientX, ev.clientY, st.dom.mat.getBoundingClientRect());
    st.dom.mat.addEventListener('pointerdown', (ev) => {
      if (ev.button != null && ev.button !== 0) return;
      ev.preventDefault();
      const at = cellAt(ev);
      st.pop.anchor = { r: at.r, c: at.c };
      st.pop.cur = { r: at.r, c: at.c };
      st.pop.drag = true;
      try { st.dom.mat.setPointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
      paintCombo();
    });
    st.dom.mat.addEventListener('pointermove', (ev) => {
      if (!st.pop.drag) return;
      const at = cellAt(ev);
      if (at.r === st.pop.cur.r && at.c === st.pop.cur.c) return;
      st.pop.cur = { r: at.r, c: at.c };
      paintCombo();
    });
    const commitPop = (ev) => {
      if (!st.pop.drag) return;
      st.pop.drag = false;
      try { st.dom.mat.releasePointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
      const k = comboRect(st.pop.anchor.r, st.pop.anchor.c, st.pop.cur.r, st.pop.cur.c);
      closePop();
      applyCombo(k.rows, k.cols);
    };
    st.dom.mat.addEventListener('pointerup', commitPop);
    st.dom.mat.addEventListener('pointercancel', () => { st.pop.drag = false; paintCombo(); });
    st.dom.mat.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') {
        ev.preventDefault();
        const k = comboRect(st.pop.anchor.r, st.pop.anchor.c, st.pop.cur.r, st.pop.cur.c);
        closePop();
        applyCombo(k.rows, k.cols);
        return;
      }
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closePop(); return; }
      const step = { ArrowDown: 1, ArrowUp: -1, ArrowRight: 1, ArrowLeft: -1 }[ev.key];
      if (step == null) return;
      ev.preventDefault();
      const vert = ev.key === 'ArrowDown' || ev.key === 'ArrowUp';
      st.pop.anchor = { r: 1, c: 1 };
      const next = normalizeCombo(
        vert ? st.pop.cur.r + step : st.pop.cur.r,
        vert ? st.pop.cur.c : st.pop.cur.c + step,
      );
      st.pop.cur = { r: next.rows, c: next.cols };
      paintCombo();
    });
  }

  root.addEventListener('pointerdown', (ev) => {
    if (!st.pop.open) return;
    const t = ev.target;
    if (t && t.closest && t.closest('[data-kcmp-combo-wrap]')) return;
    closePop();
  }, true);

  st.dom.top.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    if (t.closest('.kcmp-x')) { closeCompare(); return; }
    if (t.closest('[data-kcmp-pop]')) return;

    const pb = t.closest('[data-kcmp-period]');
    if (pb) {
      const nextP = normalizePeriod(pb.getAttribute('data-kcmp-period'), null);
      if (nextP && nextP !== st.period) {
        st.period = writePeriod(nextP);
        st.view = { span: 0, offset: 0 };
        st.cells.forEach((c) => { c.view = st.view; });
        syncToolbarState();
        loadAll();
      }
      return;
    }

    const cbtn = t.closest('[data-kcmp-combo]');
    if (cbtn) {
      if (st.pop.open) closePop(); else openPop();
      return;
    }

    if (t.closest('[data-kcmp-refresh]')) {
      loadAll();
    }
  });

  const sortSel = st.dom.top ? st.dom.top.querySelector('[data-kcmp-sort]') : null;
  if (sortSel) {
    sortSel.addEventListener('change', () => {
      const nextSort = normalizeSort(sortSel.value, st.sort);
      if (nextSort === st.sort) return;
      st.sort = writeSort(nextSort);
      st.quoteMap = null;
      reshuffle().catch((err) => {
        console.warn('[kcmp] 换排序失败', err);
        failStatus('换排序失败：' + (err && err.message ? err.message : err));
      });
    });
  }

  st.dom.grid.addEventListener('pointermove', (ev) => {
    const plot = ev.target && ev.target.closest ? ev.target.closest('.kcmp-plot') : null;
    if (!plot) { clearCursor(); return; }
    const cellEl = plot.closest('.kcmp-cell');
    const cell = st.cells.find((c) => c.el === cellEl);
    if (!cell || !cell.ready || !(cell.n > 0)) { clearCursor(); return; }
    const rect = plot.getBoundingClientRect();
    if (!(rect.width > cell.padL + cell.padR)) return;
    const localX = ev.clientX - rect.left;
    const idx = indexFromX(localX, cell.padL, rect.width - cell.padR, cell.n);
    if (idx === null) { clearCursor(); return; }
    if (st.cursor && st.cursor.refCode === cell.code && st.cursor.refIdx === idx && st.cursor.refN === cell.n) {
      return;
    }
    st.cursor = { refCode: cell.code, refIdx: idx, refN: cell.n };
    if (st.raf) return;
    const raf = typeof requestAnimationFrame === 'function'
      ? requestAnimationFrame : (fn) => setTimeout(fn, 16);
    st.raf = raf(() => {
      st.raf = 0;
      if (!st.closed) applyCursor();
    });
  });

  st.dom.grid.addEventListener('pointerleave', () => {
    clearCursor();
  });

  function repaintCells() {
    for (let i = 0; i < st.cells.length; i += 1) {
      if (st.cells[i].ready) paintCellCanvas(st.cells[i]);
    }
    if (st.cursor) applyCursor();
    else st.cells.forEach((c) => renderQuoteAndReadout(c, null));
    updateNote();
  }

  function applyView(next) {
    st.view = next;
    st.cells.forEach((c) => { c.view = st.view; });
  }

  st.dom.grid.addEventListener('wheel', (ev) => {
    const plot = ev.target && ev.target.closest ? ev.target.closest('.kcmp-plot') : null;
    if (!plot || st.period === 'intraday') return;
    ev.preventDefault();
    const cell = st.cells.find((c) => c.el === plot.closest('.kcmp-cell'));
    if (!cell || !cell.ready || !cell.data || cell.data.kind !== 'daily') return;
    const n = cell.data.bars.length;
    const vs = visibleSlice(cell);
    const rect = plot.getBoundingClientRect();
    const idx = indexFromX(ev.clientX - rect.left, cell.padL, rect.width - cell.padR, vs.bars.length);
    const next = zoomView({ span: st.view.span || n, offset: st.view.offset }, {
      n: n, nVis: vs.bars.length, idx: idx, factor: ev.deltaY > 0 ? 1.2 : (1 / 1.2),
    });
    if (next.span === (st.view.span || n) && next.offset === st.view.offset) return;
    clearCursor();
    applyView(next);
    repaintCells();
  }, { passive: false });

  st.dom.grid.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0 || st.period === 'intraday') return;
    const plot = ev.target && ev.target.closest ? ev.target.closest('.kcmp-plot') : null;
    if (!plot) return;
    const cell = st.cells.find((c) => c.el === plot.closest('.kcmp-cell'));
    if (!cell || !cell.ready || !cell.data || cell.data.kind !== 'daily') return;
    const n = cell.data.bars.length;
    const span = Math.max(1, Math.min(st.view.span || n, n));
    st.drag = {
      x0: ev.clientX, offset0: st.view.offset, span: span, n: n,
      nVis: visibleSlice(cell).bars.length, cell: cell, moved: false,
    };
    try { plot.setPointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
    plot.classList.add('is-drag');
  });

  st.dom.grid.addEventListener('pointermove', (ev) => {
    const dg = st.drag;
    if (!dg) return;
    const dx = ev.clientX - dg.x0;
    if (!dg.moved && Math.abs(dx) > 3) dg.moved = true;
    if (!dg.moved) return;
    const inner = Math.max(1, (dg.cell.plotW || 1) - dg.cell.padL - dg.cell.padR);
    const shift = Math.round(dx * (dg.nVis / inner));
    const nextOffset = Math.max(0, Math.min(dg.n - dg.span, dg.offset0 + shift));
    if (nextOffset === st.view.offset) return;
    clearCursor();
    applyView({ span: dg.span, offset: nextOffset });
    repaintCells();
  });

  st.dom.grid.addEventListener('pointerup', (ev) => {
    const dg = st.drag;
    st.drag = null;
    if (dg && dg.moved) {
      st.suppressClick = true;
      setTimeout(() => { st.suppressClick = false; }, 400);
    }
    const plot = ev.target && ev.target.closest ? ev.target.closest('.kcmp-plot') : null;
    if (plot) plot.classList.remove('is-drag');
  });

  st.dom.grid.addEventListener('dblclick', (ev) => {
    if (st.period === 'intraday') return;
    if (!(ev.target && ev.target.closest && ev.target.closest('.kcmp-plot'))) return;
    applyView({ span: 0, offset: 0 });
    repaintCells();
  });

  st.dom.grid.addEventListener('click', (ev) => {
    if (st.suppressClick) { st.suppressClick = false; return; }
    if (ev.detail > 1) return;
    const cellEl = ev.target && ev.target.closest ? ev.target.closest('.kcmp-cell') : null;
    if (!cellEl) return;
    const cell = st.cells.find((c) => c.el === cellEl);
    if (!cell) return;
    document.dispatchEvent(new CustomEvent('panel:open-kline', {
      detail: { code: cell.code, name: cell.name || '' },
      cancelable: true,
    }));
  });

  let downOnScrim = false;
  let upOnScrim = false;
  root.addEventListener('pointerdown', (ev) => { downOnScrim = (ev.target === root); upOnScrim = false; }, true);
  root.addEventListener('pointerup', (ev) => { upOnScrim = (ev.target === root); }, true);
  root.addEventListener('click', (ev) => {
    if (ev.target !== root) return;
    const both = downOnScrim && upOnScrim;
    downOnScrim = false;
    upOnScrim = false;
    if (both) closeCompare();
  });

  st._onKey = (ev) => {
    if (ev.key !== 'Escape') return;
    if (st.pop.open) {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      closePop();
      return;
    }
    const ov = (typeof window !== 'undefined' && window.__v2Overlay) || null;
    if (ov && typeof ov.top === 'function' && ov.top() !== OVERLAY_KEY) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    closeCompare();
  };
  document.addEventListener('keydown', st._onKey, true);

  st._onResize = () => {
    if (st.closed) return;
    clearTimeout(st.resizeTimer);
    st.resizeTimer = setTimeout(redrawAllFromCache, 100);
  };
  window.addEventListener('resize', st._onResize);

  if (typeof MutationObserver === 'function' && document.documentElement) {
    st._mo = new MutationObserver(() => {
      if (!st.closed) redrawAllFromCache();
    });
    st._mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-fs'] });
  }

  if (typeof ResizeObserver === 'function' && st.dom.grid) {
    st._ro = new ResizeObserver(() => {
      if (st.closed) return;
      clearTimeout(st.resizeTimer);
      st.resizeTimer = setTimeout(redrawAllFromCache, 80);
    });
    st._ro.observe(st.dom.grid);
  }
}
