/**
 * K线 v2 划线琉璃丝带质感渲染增强器（纯 ESM，零 DOM 副作用，零裸色值）。
 * 包装 DrawingManager.prototype.scenes(w, h) 输出，为全套划线注入柔光丝带光晕、
 * 端点同心亮珠、圆角毛玻璃选框、建筑角标、黄金分割微胶囊标签与毛玻璃文字卡片。
 */

const isDarkOf = (P) => P?.isDark !== false;

function orbItems(pt, col, isDark, fg, scale) {
  if (!pt || !Number.isFinite(pt.x) || !Number.isFinite(pt.y)) return [];
  const s = scale || 1;
  return [
    { t: 'circle', cx: pt.x, cy: pt.y, r: 4.8 * s, fill: col, fillOpacity: isDark ? 0.22 : 0.15, stroke: 'none', inert: true },
    { t: 'circle', cx: pt.x, cy: pt.y, r: 2.2 * s, fill: col, fillOpacity: 0.94, stroke: 'none', inert: true },
    { t: 'circle', cx: pt.x, cy: pt.y, r: 0.9 * s, fill: fg || col, fillOpacity: 0.86, stroke: 'none', inert: true },
  ];
}

function haloLine(it, extraW, op) {
  return {
    t: 'line', a: it.a, b: it.b,
    stroke: it.stroke, strokeWidth: (it.strokeWidth || 1.5) + extraW,
    strokeOpacity: op, cap: 'round', clip: it.clip, inert: true,
  };
}

function cornerBrackets(x, y, w, h, col, op) {
  const arm = Math.min(9, w * 0.16, h * 0.22);
  if (!(arm >= 4)) return [];
  const mk = (pts) => ({ t: 'polyline', pts, fill: 'none', stroke: col, strokeWidth: 1.8, strokeOpacity: op, cap: 'round', join: 'round', inert: true });
  return [
    mk([{ x, y: y + arm }, { x, y }, { x: x + arm, y }]),
    mk([{ x: x + w - arm, y }, { x: x + w, y }, { x: x + w, y: y + arm }]),
    mk([{ x, y: y + h - arm }, { x, y: y + h }, { x: x + arm, y: y + h }]),
    mk([{ x: x + w - arm, y: y + h }, { x: x + w, y: y + h }, { x: x + w, y: y + h - arm }]),
  ];
}

function fibLabelPill(it, P, isDark) {
  const txt = String(it.text || '');
  if (!txt || !Number.isFinite(it.x) || !Number.isFinite(it.y)) return null;
  const fs = it.size || it.fontSize || 11;
  const pw = Math.max(26, Math.round(txt.length * fs * 0.58 + 10));
  const ph = Math.round(fs + 5);
  let rx = it.x - 4;
  if (it.anchor === 'end' || it.anchor === 'right') rx = it.x - pw + 4;
  else if (it.anchor === 'middle' || it.anchor === 'center') rx = it.x - pw * 0.5;
  let ry = it.y - ph * 0.5;
  if (it.baseline === 'alphabetic' || it.baseline === 'bottom') ry = it.y - ph + 2;
  else if (it.baseline === 'top' || it.baseline === 'hanging') ry = it.y - 2;
  return {
    t: 'rect', x: rx, y: ry, w: pw, h: ph, rx: 4, ry: 4,
    fill: P.card || P.bg, fillOpacity: isDark ? 0.80 : 0.88,
    stroke: it.fill || P.accent, strokeOpacity: 0.32, strokeWidth: 0.8, inert: true,
  };
}

function enhanceLineLike(scene, d, P, isDark, selected) {
  const tool = d.__ddTool || d.kind;
  const isRay = d.kind === 'ray' || d.kind === 'horizontal-ray';
  const isArrow = d.kind === 'arrow';
  const isSym = tool === 'trend-angle' || !!d.symGroup;
  const isHseg = tool === 'hsegment';
  const out = [];
  let mainLine = null;
  for (const it of scene) {
    if (it.t === 'line' && !it.inert && it.stroke && it.stroke !== 'none') {
      mainLine = it;
      out.push(haloLine(it, isRay ? 4.0 : 4.4, isDark ? 0.16 : 0.11));
      out.push(Object.assign({}, it, { cap: 'round', join: 'round' }));
    } else {
      out.push(it);
    }
  }
  if (mainLine && !selected) {
    const col = mainLine.stroke || d.style?.color || P.accent;
    if (isSym) {
      out.push({ t: 'line', a: { x: mainLine.a.x, y: mainLine.a.y - 52 }, b: { x: mainLine.a.x, y: mainLine.a.y + 52 }, stroke: col, strokeWidth: 1, strokeOpacity: 0.22, dash: '2 4', inert: true });
      out.push(...orbItems(mainLine.a, col, isDark, P.fg, 1.18));
    } else if (isRay || isArrow) {
      out.push(...orbItems(mainLine.a, col, isDark, P.fg, d.kind === 'horizontal-ray' ? 1.12 : 0.96));
    } else {
      out.push(...orbItems(mainLine.a, col, isDark, P.fg, 0.96), ...orbItems(mainLine.b, col, isDark, P.fg, 0.96));
      if (isHseg) {
        [mainLine.a, mainLine.b].forEach((pt) => out.push({ t: 'line', a: { x: pt.x, y: pt.y - 4 }, b: { x: pt.x, y: pt.y + 4 }, stroke: col, strokeWidth: 1.3, strokeOpacity: 0.72, cap: 'round', inert: true }));
      }
    }
  }
  return out;
}

function enhanceChannel(scene, d, P, isDark, selected) {
  const lines = scene.filter((it) => it.t === 'line' && !it.inert);
  const midIdx = lines.length >= 3 ? Math.floor(lines.length / 2) : -1;
  let lIdx = 0;
  const out = [];
  const railPts = [];
  for (const it of scene) {
    if (it.t === 'polygon' && it.fill && it.fill !== 'none') {
      out.push(Object.assign({}, it, { fillOpacity: Math.min(it.fillOpacity ?? 0.12, isDark ? 0.11 : 0.08) }));
    } else if (it.t === 'line' && !it.inert) {
      const isMid = lIdx === midIdx;
      lIdx += 1;
      if (isMid) {
        out.push(Object.assign({}, it, { strokeWidth: 1, strokeOpacity: 0.60, dash: it.dash || '4 4', cap: 'round' }));
      } else {
        out.push(haloLine(it, 4.0, isDark ? 0.14 : 0.10));
        out.push(Object.assign({}, it, { cap: 'round' }));
        if (!selected) railPts.push(it.a, it.b);
      }
    } else {
      out.push(it);
    }
  }
  if (!selected && railPts.length) {
    const col = d.style?.color || P.accent;
    railPts.forEach((pt) => out.push(...orbItems(pt, col, isDark, P.fg, 0.88)));
  }
  return out;
}

function enhanceRect(scene, d, P, isDark) {
  const out = [];
  let mainRect = null;
  for (const it of scene) {
    if (it.t === 'rect' && !mainRect && !it.inert) {
      mainRect = it;
      const r = (it.w >= 14 && it.h >= 14) ? 6 : 0;
      const col = it.stroke || d.style?.color || P.accent;
      out.push({ t: 'rect', x: it.x, y: it.y, w: it.w, h: it.h, rx: r, ry: r, fill: 'none', stroke: col, strokeWidth: (it.strokeWidth || 1.5) + 3.5, strokeOpacity: isDark ? 0.13 : 0.09, inert: true });
      out.push(Object.assign({}, it, { rx: r, ry: r, fillOpacity: Math.min(it.fillOpacity ?? 0.12, isDark ? 0.11 : 0.08), strokeOpacity: 0.88 }));
      if (it.w >= 28 && it.h >= 22) {
        const my = it.y + it.h * 0.5;
        out.push({ t: 'line', a: { x: it.x + 6, y: my }, b: { x: it.x + it.w - 6, y: my }, stroke: col, strokeWidth: 1, strokeOpacity: 0.34, dash: '3 4', inert: true });
        out.push(...cornerBrackets(it.x, it.y, it.w, it.h, col, 0.85));
      }
    } else {
      out.push(it);
    }
  }
  return out;
}

function enhanceFib(scene, d, P, isDark, selected) {
  const out = [];
  let diag = null;
  for (const it of scene) {
    if (it.t === 'rect' && it.inert && it.fill && it.fill !== 'none') {
      const isGold = P.warn && it.fill === P.warn;
      const cap = isGold ? (isDark ? 0.12 : 0.085) : (isDark ? 0.075 : 0.055);
      out.push(Object.assign({}, it, { fillOpacity: Math.min(it.fillOpacity ?? cap, cap) }));
    } else if (it.t === 'line' && it.inert && Math.abs((it.a?.y || 0) - (it.b?.y || 0)) > 1) {
      diag = it;
      out.push(Object.assign({}, it, { strokeWidth: 1, strokeOpacity: 0.36, dash: '2 4', cap: 'round' }));
    } else if (it.t === 'line' && !it.inert && it.stroke && it.stroke !== 'none') {
      const isKey = P.warn && it.stroke === P.warn;
      if (isKey) out.push(haloLine(it, 3.6, isDark ? 0.16 : 0.11));
      out.push(Object.assign({}, it, { strokeOpacity: isKey ? 0.96 : 0.76, cap: 'round' }));
    } else if (it.t === 'text') {
      const pill = fibLabelPill(it, P, isDark);
      if (pill) out.push(pill);
      out.push(it);
    } else if (it.t === 'group' && Array.isArray(it.items) && it.items.length === 1 && it.items[0]?.t === 'text') {
      const pill = fibLabelPill(it.items[0], P, isDark);
      if (pill) out.push(pill);
      out.push(it);
    } else {
      out.push(it);
    }
  }
  if (diag && !selected) {
    const col = d.style?.color || P.accent;
    out.push(...orbItems(diag.a, col, isDark, P.fg, 0.88), ...orbItems(diag.b, col, isDark, P.fg, 0.88));
  }
  return out;
}

function enhanceText(scene, d, P, isDark) {
  const out = [];
  let bg = null;
  for (const it of scene) {
    if (it.t === 'rect') {
      if (!bg && !it.inert) {
        bg = it;
        out.push(Object.assign({}, it, { rx: 6, ry: 6, fillOpacity: it.fill && it.fill !== 'transparent' ? (isDark ? 0.88 : 0.94) : 0 }));
      } else {
        out.push(Object.assign({}, it, { rx: 6, ry: 6, strokeOpacity: 0.55 }));
      }
    } else {
      out.push(it);
    }
  }
  if (bg && bg.h >= 10) {
    const acc = d.style?.color || P.accent;
    out.push({ t: 'rect', x: bg.x + 1.5, y: bg.y + 3, w: 2.5, h: Math.max(4, bg.h - 6), rx: 1.2, ry: 1.2, fill: acc, fillOpacity: 0.90, stroke: 'none', inert: true });
  }
  return out;
}

function enhancePreview(scene, isDark) {
  const out = [];
  for (const it of scene) {
    if (it.t === 'line' && it.stroke && it.stroke !== 'none') {
      out.push(haloLine(it, 3.6, isDark ? 0.14 : 0.10), Object.assign({}, it, { cap: 'round' }));
    } else if (it.t === 'rect' && it.w >= 12 && it.h >= 12) {
      out.push(Object.assign({}, it, { rx: 5, ry: 5 }));
    } else {
      out.push(it);
    }
  }
  return out;
}

const isLockBadge = (sc) => Array.isArray(sc) && sc.length > 0 && sc.every((it) => it.t === 'group' && it.inert);

/** 为 DrawingManager.scenes(w, h) 输出注入琉璃丝带质感。 */
export function enhanceDrawingScenes(entries, dm, pal) {
  if (!Array.isArray(entries) || !entries.length) return entries;
  const P = pal || {}; const isDark = isDarkOf(P);
  const visList = (dm?.drawings?.() || []).filter((c) => c && (!dm.shown || dm.shown(c)));
  let di = 0;
  return entries.map((entry, idx) => {
    const sc = entry?.scene;
    if (!Array.isArray(sc) || !sc.length || isLockBadge(sc)) return entry;
    if (idx === entries.length - 1 && dm?.pending?.length && dm?.cursor) {
      const pk = dm.tool?.();
      const dot = sc.find((it) => it.t === 'circle' && !it.inert && it.r === 3);
      const clean = dot ? sc.filter((it) => !(it.t === 'circle' && !it.inert && it.r === 3)) : sc;
      const stub = { kind: pk, style: { color: dot?.fill || P.accent } };
      if (pk === 'fib-retracement') return Object.assign({}, entry, { scene: enhanceFib(clean, stub, P, isDark, false) });
      if (pk === 'trend-line' || pk === 'ray' || pk === 'horizontal-ray' || pk === 'arrow') return Object.assign({}, entry, { scene: enhanceLineLike(clean, stub, P, isDark, false) });
      if (pk === 'parallel-channel') return Object.assign({}, entry, { scene: enhanceChannel(clean, stub, P, isDark, false) });
      if (pk === 'rectangle') return Object.assign({}, entry, { scene: enhanceRect(clean, stub, P, isDark) });
      return Object.assign({}, entry, { scene: enhancePreview(sc, isDark) });
    }
    const d = visList[di] || null;
    if (d) di += 1;
    if (!d || d.kind === 'fixed-range-volume-profile') return entry;
    let next = sc;
    if (d.kind === 'trend-line' || d.kind === 'ray' || d.kind === 'horizontal-ray' || d.kind === 'arrow') next = enhanceLineLike(sc, d, P, isDark, !!entry.selected);
    else if (d.kind === 'parallel-channel') next = enhanceChannel(sc, d, P, isDark, !!entry.selected);
    else if (d.kind === 'rectangle') next = enhanceRect(sc, d, P, isDark);
    else if (d.kind === 'fib-retracement') next = enhanceFib(sc, d, P, isDark, !!entry.selected);
    else if (d.kind === 'text') next = enhanceText(sc, d, P, isDark);
    return next === sc ? entry : Object.assign({}, entry, { scene: next });
  });
}
