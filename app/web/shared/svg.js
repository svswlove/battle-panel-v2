// 共享 SVG 路径与迷你趋势线纯函数

export function extentOf(groups, padRatio = 0.08, minPad = 1e-6) {
  let lo = Infinity;
  let hi = -Infinity;
  for (const arr of groups || []) {
    for (const v of arr || []) {
      if (v == null || v === '') continue;
      const n = Number(v);
      if (!Number.isFinite(n)) continue;
      if (n < lo) lo = n;
      if (n > hi) hi = n;
    }
  }
  if (!Number.isFinite(lo)) return null;
  const pad = (hi - lo) * padRatio || minPad;
  return { lo: lo - pad, hi: hi + pad };
}

export function sparkPath(arr, lo, hi, h, w = 100) {
  const n = (arr || []).length;
  const rg = (hi - lo) || 1;
  let d = '';
  let first = true;
  for (let i = 0; i < n; i += 1) {
    const v = arr[i];
    if (v == null || !Number.isFinite(Number(v))) continue;
    const x = n > 1 ? (i / (n - 1)) * w : 0;
    const y = (1 - (Number(v) - lo) / rg) * h;
    d += (first ? 'M' : ' L') + x.toFixed(2) + ' ' + y.toFixed(2);
    first = false;
  }
  return d;
}

export function intradayPath(points, key, lo, hi, h, w = 100) {
  const pts = points || [];
  const n = pts.length;
  const rg = (hi - lo) || 1;
  let d = '';
  let first = true;
  for (let i = 0; i < n; i += 1) {
    const v = pts[i] && pts[i][key];
    if (v == null || !Number.isFinite(Number(v))) continue;
    const x = n > 1 ? (i / (n - 1)) * w : 0;
    const y = (1 - (Number(v) - lo) / rg) * h;
    d += (first ? 'M' : ' L') + x.toFixed(2) + ' ' + y.toFixed(2);
    first = false;
  }
  return d;
}

export function sparklineSvg(values, opts = {}) {
  const w = opts.w || 100;
  const h = opts.h || 24;
  const cls = opts.cls || 'pv-spark';
  const ext = extentOf([values], opts.padRatio == null ? 0.08 : opts.padRatio, opts.minPad || 1e-4);
  if (!ext) return `<svg class="${cls}" viewBox="0 0 ${w} ${h}"></svg>`;
  const d = sparkPath(values, ext.lo, ext.hi, h, w);
  const stroke = opts.stroke || 'var(--accent)';
  return `<svg class="${cls}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path d="${d}" fill="none" stroke="${stroke}" stroke-width="${opts.strokeWidth || 1.4}" vector-effect="non-scaling-stroke"/></svg>`;
}
