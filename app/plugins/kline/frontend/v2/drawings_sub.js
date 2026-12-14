/**
 * K线 v2 副图指标临时划线管理器（成交量 / MACD / KDJ / RSI / AMV / 砖形图）。
 * 按需为 paneIndex >= 1 的指标副图挂载独立 DrawingManager，不写入持久化标注，
 * 切换标的、周期或点击清空时自动释放，用于教学与盘中临时划线（纯 ESM，零裸色值）。
 */

import { enhanceDrawingScenes } from './drawings_craft.js?v=0.9.72';

export function createSubPaneDrawings(opts) {
  const { getLc, getBars, barAtX, pal, isVisible, getTool, isPin, onExitTool, onTextEdit } = opts || {};
  const map = new Map();

  const livePanes = () => {
    try {
      const ps = getLc?.()?.chart?.panes?.();
      return Array.isArray(ps) ? ps : [];
    } catch (e) { return []; }
  };

  function prune() {
    const ps = livePanes();
    const alive = new Set();
    for (let i = 1; i < ps.length; i += 1) {
      const s0 = ps[i]?.getSeries?.()?.[0];
      if (s0) alive.add(s0);
    }
    for (const [ser, rec] of map.entries()) {
      if (!alive.has(ser)) {
        rec.offs.forEach((fn) => { try { fn(); } catch (e) {} });
        try { rec.dm.destroy(); } catch (e) {}
        map.delete(ser);
      }
    }
  }

  function ensureForSeries(series) {
    if (!series) return null;
    if (map.has(series)) return map.get(series).dm;
    const h = getLc?.();
    const LWD = typeof window !== 'undefined' ? window.LightweightChartsDrawing : null;
    if (!h?.chart || !LWD?.DrawingManager) return null;
    const dm = new LWD.DrawingManager(h.chart, series, { magnet: 'off', bars: () => getBars() });
    const origShown = dm.shown.bind(dm);
    dm.shown = (t) => isVisible() && origShown(t);
    if (typeof dm.scenes === 'function') {
      const origScenes = dm.scenes.bind(dm);
      dm.scenes = (w, hPx) => enhanceDrawingScenes(origScenes(w, hPx), dm, pal(), w, hPx);
    }
    if (dm.coords) {
      dm.coords.xToTime = (x) => {
        const ts = h.chart.timeScale();
        const arr = getBars();
        const idx = barAtX(x, ts, arr.length);
        return (idx != null && arr[idx]) ? arr[idx].time : ts.coordinateToTime?.(x) ?? null;
      };
    }
    let syncH = false;
    const offs = [
      dm.on('add', (d) => {
        const t = getTool?.();
        if (d && t && !d.__ddTool) {
          d.__ddTool = t;
          if (t === 'parallel-channel' && !isPin?.()) setTimeout(() => onExitTool?.(), 0);
        }
      }),
      dm.on('update', (nx, prev) => {
        if (syncH || !nx || nx.__ddTool !== 'hsegment' || nx.points?.length !== 2) return;
        if (Math.abs(nx.points[0].price - nx.points[1].price) <= 1e-9) return;
        const p0Changed = prev?.points?.length === 2 && Math.abs(nx.points[0].price - prev.points[0].price) > 1e-9;
        const targetP = p0Changed ? nx.points[0].price : nx.points[1].price;
        syncH = true;
        try { dm.update(Object.assign({}, nx, { points: [{ time: nx.points[0].time, price: targetP }, { time: nx.points[1].time, price: targetP }] })); } finally { syncH = false; }
      }),
      dm.on('textEdit', (d) => { if (d?.id) onTextEdit?.(d, dm); }),
    ];
    map.set(series, { dm, series, offs });
    return dm;
  }

  function paneAtEvent(e) {
    if (!e || typeof e.clientY !== 'number') return null;
    prune();
    const ps = livePanes();
    for (let i = 1; i < ps.length; i += 1) {
      const p = ps[i];
      const el = p?.getHTMLElement?.();
      if (!el?.getBoundingClientRect) continue;
      const r = el.getBoundingClientRect();
      if (r.height > 0 && e.clientY >= r.top && e.clientY <= r.bottom && e.clientX >= r.left && e.clientX <= r.right) {
        const series = p.getSeries?.()?.[0] || null;
        return { paneIndex: i, pane: p, rect: r, series };
      }
    }
    return null;
  }

  function resolveAtEvent(e) {
    const info = paneAtEvent(e);
    if (!info?.series) return null;
    const dm = ensureForSeries(info.series);
    return dm ? Object.assign({}, info, { dm }) : null;
  }

  function ensureAll() {
    prune();
    const ps = livePanes();
    const list = [];
    for (let i = 1; i < ps.length; i += 1) {
      const s0 = ps[i]?.getSeries?.()?.[0];
      const dm = s0 ? ensureForSeries(s0) : null;
      if (dm) list.push(dm);
    }
    return list;
  }

  function setTool(base, prepareAll) {
    if (prepareAll && base) ensureAll(); else prune();
    for (const { dm } of map.values()) {
      try { dm.setTool(base || null); } catch (e) {}
      if (!base) { dm.pending = []; dm.cursor = null; try { dm.redraw(); } catch (e) {} }
    }
  }

  function hitTopmost(e) {
    prune();
    for (const { dm } of map.values()) {
      try {
        const hit = dm.hitTopmost(dm.panePoint(e));
        if (hit?.drawing) return { hit, dm };
      } catch (er) {}
    }
    return null;
  }

  function redrawAll() {
    prune();
    for (const { dm } of map.values()) { try { dm.redraw(); } catch (e) {} }
  }

  function deleteSelected() {
    prune();
    let n = 0;
    for (const { dm } of map.values()) {
      (dm.selection?.() || []).slice().forEach((id) => { try { dm.remove(id); n += 1; } catch (e) {} });
    }
    return n;
  }

  function hasSelection() {
    prune();
    for (const { dm } of map.values()) {
      if ((dm.selection?.()?.length || 0) > 0) return true;
    }
    return false;
  }

  function clearAll() {
    prune();
    for (const { dm } of map.values()) {
      try { dm.clear(); dm.setTool(null); dm.pending = []; dm.cursor = null; dm.redraw(); } catch (e) {}
    }
  }

  function destroy() {
    for (const rec of map.values()) {
      rec.offs.forEach((fn) => { try { fn(); } catch (e) {} });
      try { rec.dm.destroy(); } catch (e) {}
    }
    map.clear();
  }

  return { paneAtEvent, resolveAtEvent, setTool, hitTopmost, redrawAll, deleteSelected, hasSelection, clearAll, destroy, count: () => map.size };
}
