/**
 * K线 v2 划线琉璃丝带质感渲染增强器与 DrawingManager 公共补丁（纯 ESM，零 DOM 副作用，零裸色值）。
 */

const orbItems = (pt, col, isDark, fg, s = 1) => (!pt || !Number.isFinite(pt.x) || !Number.isFinite(pt.y)) ? []
  : [[4.8, col, isDark ? 0.22 : 0.15], [2.2, col, 0.94], [0.9, fg || col, 0.86]].map(([r, fill, fillOpacity]) => ({ t: 'circle', cx: pt.x, cy: pt.y, r: r * s, fill, fillOpacity, stroke: 'none', inert: true }));

const haloLine = (it, extraW, strokeOpacity) => ({ t: 'line', a: it.a, b: it.b, stroke: it.stroke, strokeWidth: (it.strokeWidth || 1.5) + extraW, strokeOpacity, cap: 'round', clip: it.clip, inert: true });

function cornerBrackets(x, y, w, h, stroke, strokeOpacity) {
  const a = Math.min(9, w * 0.16, h * 0.22);
  if (!(a >= 4)) return [];
  const x2 = x + w, y2 = y + h;
  return [
    [{ x, y: y + a }, { x, y }, { x: x + a, y }], [{ x: x2 - a, y }, { x: x2, y }, { x: x2, y: y + a }],
    [{ x, y: y2 - a }, { x, y: y2 }, { x: x + a, y: y2 }], [{ x: x2 - a, y: y2 }, { x: x2, y: y2 }, { x: x2, y: y2 - a }],
  ].map((pts) => ({ t: 'polyline', pts, fill: 'none', stroke, strokeWidth: 1.8, strokeOpacity, cap: 'round', join: 'round', inert: true }));
}

function fibLabelPill(it, P, isDark) {
  const txt = String(it.text || '');
  if (!txt || !Number.isFinite(it.x) || !Number.isFinite(it.y)) return null;
  const fs = it.size || it.fontSize || 11, pw = Math.max(26, Math.round(txt.length * fs * 0.58 + 10)), ph = Math.round(fs + 5);
  const rx = (it.anchor === 'end' || it.anchor === 'right') ? it.x - pw + 4 : ((it.anchor === 'middle' || it.anchor === 'center') ? it.x - pw * 0.5 : it.x - 4);
  const ry = (it.baseline === 'alphabetic' || it.baseline === 'bottom') ? it.y - ph + 2 : ((it.baseline === 'top' || it.baseline === 'hanging') ? it.y - 2 : it.y - ph * 0.5);
  return { t: 'rect', x: rx, y: ry, w: pw, h: ph, rx: 4, ry: 4, fill: P.card || P.bg, fillOpacity: isDark ? 0.80 : 0.88, stroke: it.fill || P.accent, strokeOpacity: 0.32, strokeWidth: 0.8, inert: true };
}

function enhanceLineLike(scene, d, P, isDark, selected) {
  const tool = d.__ddTool || d.kind, isRay = d.kind === 'ray' || d.kind === 'horizontal-ray', isSym = tool === 'trend-angle' || !!d.symGroup;
  const out = []; let mainLine = null;
  for (const it of scene) {
    if (it.t === 'line' && !it.inert && it.stroke && it.stroke !== 'none') {
      mainLine = it; out.push(haloLine(it, isRay ? 4.0 : 4.4, isDark ? 0.16 : 0.11), { ...it, cap: 'round', join: 'round' });
    } else out.push(it);
  }
  if (mainLine && !selected) {
    const col = mainLine.stroke || d.style?.color || P.accent;
    if (isSym) {
      out.push({ t: 'line', a: { x: mainLine.a.x, y: mainLine.a.y - 52 }, b: { x: mainLine.a.x, y: mainLine.a.y + 52 }, stroke: col, strokeWidth: 1, strokeOpacity: 0.22, dash: '2 4', inert: true }, ...orbItems(mainLine.a, col, isDark, P.fg, 1.18));
    } else if (isRay || d.kind === 'arrow') {
      out.push(...orbItems(mainLine.a, col, isDark, P.fg, d.kind === 'horizontal-ray' ? 1.12 : 0.96));
    } else {
      out.push(...orbItems(mainLine.a, col, isDark, P.fg, 0.96), ...orbItems(mainLine.b, col, isDark, P.fg, 0.96));
      if (tool === 'hsegment') [mainLine.a, mainLine.b].forEach((pt) => out.push({ t: 'line', a: { x: pt.x, y: pt.y - 4 }, b: { x: pt.x, y: pt.y + 4 }, stroke: col, strokeWidth: 1.3, strokeOpacity: 0.72, cap: 'round', inert: true }));
    }
  }
  return out;
}

function enhanceChannel(scene, d, P, isDark, selected) {
  const lines = scene.filter((it) => it.t === 'line' && !it.inert), midIdx = lines.length >= 3 ? Math.floor(lines.length / 2) : -1;
  let lIdx = 0; const out = [], railPts = [];
  for (const it of scene) {
    if (it.t === 'polygon' && it.fill && it.fill !== 'none') out.push({ ...it, fillOpacity: Math.min(it.fillOpacity ?? 0.12, isDark ? 0.11 : 0.08) });
    else if (it.t === 'line' && !it.inert) {
      if (lIdx++ === midIdx) out.push({ ...it, strokeWidth: 1, strokeOpacity: 0.60, dash: it.dash || '4 4', cap: 'round' });
      else { out.push(haloLine(it, 4.0, isDark ? 0.14 : 0.10), { ...it, cap: 'round' }); if (!selected) railPts.push(it.a, it.b); }
    } else out.push(it);
  }
  if (!selected && railPts.length) railPts.forEach((pt) => out.push(...orbItems(pt, d.style?.color || P.accent, isDark, P.fg, 0.88)));
  return out;
}

function enhanceRect(scene, d, P, isDark) {
  const out = []; let mainRect = null;
  for (const it of scene) {
    if (it.t === 'rect' && !mainRect && !it.inert) {
      mainRect = it; const r = (it.w >= 14 && it.h >= 14) ? 6 : 0, col = it.stroke || d.style?.color || P.accent;
      out.push(
        { t: 'rect', x: it.x, y: it.y, w: it.w, h: it.h, rx: r, ry: r, fill: 'none', stroke: col, strokeWidth: (it.strokeWidth || 1.5) + 3.5, strokeOpacity: isDark ? 0.13 : 0.09, inert: true },
        { ...it, rx: r, ry: r, fillOpacity: Math.min(it.fillOpacity ?? 0.12, isDark ? 0.11 : 0.08), strokeOpacity: 0.88 },
      );
      if (it.w >= 28 && it.h >= 22) out.push({ t: 'line', a: { x: it.x + 6, y: it.y + it.h * 0.5 }, b: { x: it.x + it.w - 6, y: it.y + it.h * 0.5 }, stroke: col, strokeWidth: 1, strokeOpacity: 0.34, dash: '3 4', inert: true }, ...cornerBrackets(it.x, it.y, it.w, it.h, col, 0.85));
    } else out.push(it);
  }
  return out;
}

function enhanceFib(scene, d, P, isDark, selected) {
  const out = []; let diag = null;
  for (const it of scene) {
    if (it.t === 'rect' && it.inert && it.fill && it.fill !== 'none') {
      const cap = (P.warn && it.fill === P.warn) ? (isDark ? 0.12 : 0.085) : (isDark ? 0.075 : 0.055);
      out.push({ ...it, fillOpacity: Math.min(it.fillOpacity ?? cap, cap) });
    } else if (it.t === 'line' && it.inert && Math.abs((it.a?.y || 0) - (it.b?.y || 0)) > 1) {
      diag = it; out.push({ ...it, strokeWidth: 1, strokeOpacity: 0.36, dash: '2 4', cap: 'round' });
    } else if (it.t === 'line' && !it.inert && it.stroke && it.stroke !== 'none') {
      const isKey = P.warn && it.stroke === P.warn;
      if (isKey) out.push(haloLine(it, 3.6, isDark ? 0.16 : 0.11));
      out.push({ ...it, strokeOpacity: isKey ? 0.96 : 0.76, cap: 'round' });
    } else if (it.t === 'text' || (it.t === 'group' && Array.isArray(it.items) && it.items.length === 1 && it.items[0]?.t === 'text')) {
      const pill = fibLabelPill(it.t === 'text' ? it : it.items[0], P, isDark);
      if (pill) out.push(pill);
      out.push(it);
    } else out.push(it);
  }
  if (diag && !selected) { const col = d.style?.color || P.accent; out.push(...orbItems(diag.a, col, isDark, P.fg, 0.88), ...orbItems(diag.b, col, isDark, P.fg, 0.88)); }
  return out;
}

function enhanceText(scene, d, P, isDark) {
  const out = []; let bg = null;
  for (const it of scene) {
    if (it.t === 'rect') {
      if (!bg && !it.inert) { bg = it; out.push({ ...it, rx: 6, ry: 6, fillOpacity: it.fill && it.fill !== 'transparent' ? (isDark ? 0.88 : 0.94) : 0 }); }
      else out.push({ ...it, rx: 6, ry: 6, strokeOpacity: 0.55 });
    } else out.push(it);
  }
  if (bg && bg.h >= 10) out.push({ t: 'rect', x: bg.x + 1.5, y: bg.y + 3, w: 2.5, h: Math.max(4, bg.h - 6), rx: 1.2, ry: 1.2, fill: d.style?.color || P.accent, fillOpacity: 0.90, stroke: 'none', inert: true });
  return out;
}

const enhancePreview = (scene, isDark) => scene.flatMap((it) => (
  (it.t === 'line' && it.stroke && it.stroke !== 'none') ? [haloLine(it, 3.6, isDark ? 0.14 : 0.10), { ...it, cap: 'round' }]
    : ((it.t === 'rect' && it.w >= 12 && it.h >= 12) ? [{ ...it, rx: 5, ry: 5 }] : [it])
));

const ENHANCERS = {
  'trend-line': enhanceLineLike, ray: enhanceLineLike, 'horizontal-ray': enhanceLineLike, arrow: enhanceLineLike,
  'parallel-channel': enhanceChannel, rectangle: enhanceRect, 'fib-retracement': enhanceFib, text: enhanceText,
};
const isLockBadge = (sc) => Array.isArray(sc) && sc.length > 0 && sc.every((it) => it.t === 'group' && it.inert);

export function enhanceDrawingScenes(entries, dm, pal) {
  if (!Array.isArray(entries) || !entries.length) return entries;
  const P = pal || {}, isDark = P.isDark !== false;
  const visList = (dm?.drawings?.() || []).filter((c) => c && (!dm.shown || dm.shown(c)));
  let di = 0;
  return entries.map((entry, idx) => {
    const sc = entry?.scene;
    if (!Array.isArray(sc) || !sc.length || isLockBadge(sc)) return entry;
    if (idx === entries.length - 1 && dm?.pending?.length && dm?.cursor) {
      const pk = dm.tool?.(), dot = sc.find((it) => it.t === 'circle' && !it.inert && it.r === 3);
      const clean = dot ? sc.filter((it) => !(it.t === 'circle' && !it.inert && it.r === 3)) : sc;
      const fn = pk !== 'text' ? ENHANCERS[pk] : null;
      return { ...entry, scene: fn ? fn(clean, { kind: pk, style: { color: dot?.fill || P.accent } }, P, isDark, false) : enhancePreview(sc, isDark) };
    }
    const d = visList[di] || null;
    if (d) di += 1;
    const fn = d && d.kind !== 'fixed-range-volume-profile' ? ENHANCERS[d.kind] : null;
    const next = fn ? fn(sc, d, P, isDark, !!entry.selected) : sc;
    return next === sc ? entry : { ...entry, scene: next };
  });
}

/** 为主图/副图 DrawingManager 注入公共可见性、质感渲染、xToTime 与水平线段同步。 */
export function patchDrawingManager(dm, { chart, getBars, barAtX, pal, isVisible, isRestoring }) {
  const origShown = dm.shown.bind(dm);
  dm.shown = (t) => isVisible() && origShown(t);
  if (typeof dm.scenes === 'function') {
    const origScenes = dm.scenes.bind(dm);
    dm.scenes = (w, h) => enhanceDrawingScenes(origScenes(w, h), dm, pal(), w, h);
  }
  if (dm.coords) {
    dm.coords.xToTime = (x) => {
      const ts = chart.timeScale(), arr = getBars(), i = barAtX(x, ts, arr.length);
      return (i != null && arr[i]) ? arr[i].time : ts.coordinateToTime?.(x) ?? null;
    };
  }
  let syncH = false;
  return dm.on('update', (nx, prev) => {
    if (syncH || isRestoring?.() || !nx || nx.__ddTool !== 'hsegment' || nx.points?.length !== 2 || Math.abs(nx.points[0].price - nx.points[1].price) <= 1e-9) return;
    const tp = (prev?.points?.length === 2 && Math.abs(nx.points[0].price - prev.points[0].price) > 1e-9) ? nx.points[0].price : nx.points[1].price;
    syncH = true;
    try { dm.update({ ...nx, points: [{ time: nx.points[0].time, price: tp }, { time: nx.points[1].time, price: tp }] }); } finally { syncH = false; }
  });
}
