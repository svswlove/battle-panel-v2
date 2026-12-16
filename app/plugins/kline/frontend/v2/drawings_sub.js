/**
 * K线 v2 副图指标临时划线管理器（paneIndex >= 1 按需挂载，不持久化，纯 ESM）。
 */

import { patchDrawingManager } from './drawings_craft.js?v=0.9.72';

export function createSubPaneDrawings(opts) {
  const { getLc, getBars, barAtX, pal, isVisible, getTool, isPin, onExitTool, onTextEdit } = opts || {};
  const map = new Map();

  const livePanes = () => { try { const ps = getLc?.()?.chart?.panes?.(); return Array.isArray(ps) ? ps : []; } catch { return []; } };
  const dropRec = (rec) => { rec.offs.forEach((fn) => { try { fn(); } catch {} }); try { rec.dm.destroy(); } catch {} };
  const prune = () => {
    const alive = new Set();
    livePanes().slice(1).forEach((p) => { const s0 = p?.getSeries?.()?.[0]; if (s0) alive.add(s0); });
    for (const [ser, rec] of map) if (!alive.has(ser)) { dropRec(rec); map.delete(ser); }
  };
  const eachDm = (fn) => { prune(); for (const { dm } of map.values()) fn(dm); };

  function ensureForSeries(series) {
    if (!series) return null;
    if (map.has(series)) return map.get(series).dm;
    const h = getLc?.(), LWD = typeof window !== 'undefined' ? window.LightweightChartsDrawing : null;
    if (!h?.chart || !LWD?.DrawingManager) return null;
    const dm = new LWD.DrawingManager(h.chart, series, { magnet: 'off', bars: () => getBars() });
    const offs = [
      patchDrawingManager(dm, { chart: h.chart, getBars, barAtX, pal, isVisible }),
      dm.on('add', (d) => {
        const t = getTool?.();
        if (d && t && !d.__ddTool) { d.__ddTool = t; if (t === 'parallel-channel' && !isPin?.()) setTimeout(() => onExitTool?.(), 0); }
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
      const p = ps[i], r = p?.getHTMLElement?.()?.getBoundingClientRect?.();
      if (r && r.height > 0 && e.clientY >= r.top && e.clientY <= r.bottom && e.clientX >= r.left && e.clientX <= r.right) {
        return { paneIndex: i, pane: p, rect: r, series: p.getSeries?.()?.[0] || null };
      }
    }
    return null;
  }

  return {
    paneAtEvent,
    resolveAtEvent(e) { const info = paneAtEvent(e), dm = info?.series ? ensureForSeries(info.series) : null; return dm ? { ...info, dm } : null; },
    setTool(base, prepareAll) {
      if (prepareAll && base) { prune(); livePanes().slice(1).forEach((p) => { const s0 = p?.getSeries?.()?.[0]; if (s0) ensureForSeries(s0); }); } else prune();
      for (const { dm } of map.values()) { try { dm.setTool(base || null); } catch {} if (!base) { dm.pending = []; dm.cursor = null; try { dm.redraw(); } catch {} } }
    },
    hitTopmost(e) {
      prune();
      for (const { dm } of map.values()) { try { const hit = dm.hitTopmost(dm.panePoint(e)); if (hit?.drawing) return { hit, dm }; } catch {} }
      return null;
    },
    redrawAll: () => eachDm((dm) => { try { dm.redraw(); } catch {} }),
    deleteSelected() { let n = 0; eachDm((dm) => (dm.selection?.() || []).slice().forEach((id) => { try { dm.remove(id); n += 1; } catch {} })); return n; },
    hasSelection() { prune(); for (const { dm } of map.values()) if ((dm.selection?.()?.length || 0) > 0) return true; return false; },
    clearAll: () => eachDm((dm) => { try { dm.clear(); dm.setTool(null); dm.pending = []; dm.cursor = null; dm.redraw(); } catch {} }),
    destroy() { for (const rec of map.values()) dropRec(rec); map.clear(); },
    count: () => map.size,
  };
}
