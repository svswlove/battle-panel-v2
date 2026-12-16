// 共享 SVG 路径与迷你趋势线纯函数
export function extentOf(groups, padRatio = 0.08, minPad = 1e-6) {
  let lo = Infinity, hi = -Infinity;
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
  const n = (arr || []).length, rg = (hi - lo) || 1;
  let d = '', first = true;
  for (let i = 0; i < n; i += 1) {
    const v = arr[i];
    if (v == null || !Number.isFinite(Number(v))) continue;
    const x = n > 1 ? (i / (n - 1)) * w : 0, y = (1 - (Number(v) - lo) / rg) * h;
    d += `${first ? 'M' : ' L'}${x.toFixed(2)} ${y.toFixed(2)}`;
    first = false;
  }
  return d;
}

export const intradayPath = (points, key, lo, hi, h, w = 100) => sparkPath((points || []).map((p) => p?.[key]), lo, hi, h, w);

export function sparklineSvg(values, opts = {}) {
  const w = opts.w || 100, h = opts.h || 24, cls = opts.cls || 'pv-spark';
  const ext = extentOf([values], opts.padRatio ?? 0.08, opts.minPad || 1e-4);
  if (!ext) return `<svg class="${cls}" viewBox="0 0 ${w} ${h}"></svg>`;
  return `<svg class="${cls}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path d="${sparkPath(values, ext.lo, ext.hi, h, w)}" fill="none" stroke="${opts.stroke || 'var(--accent)'}" stroke-width="${opts.strokeWidth || 1.4}" vector-effect="non-scaling-stroke"/></svg>`;
}
