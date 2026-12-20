// 大霄观测 · 3D 好股票星图组件（SVG 球面投影，零裸色、可降级、拖拽与点击解耦）
const SVG_NS = 'http://www.w3.org/2000/svg';
function svgEl(tag, attrs, parent) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, String(v));
  return parent ? parent.appendChild(el) : el;
}
const ratingTone = (item) => (!item || item.partial ? 'var(--dim)'
  : (item.grade === '极品好股' || item.grade === '优质好股') ? 'var(--down-ink,var(--down))'
  : item.grade === '一般好股' ? 'var(--warn-ink,var(--warn))' : 'var(--up-ink,var(--up))');
const fxDisabled = () => {
  try { return document.documentElement.getAttribute('data-userfx') === 'off' || !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches; }
  catch (e) { return false; }
};

export function createSphere(host, rawItems, opts) {
  const items = (rawItems || []).filter(Boolean).slice(0, 42);
  if (!host || !items.length) {
    if (host) host.innerHTML = '<div class="dx-empty">暂无可渲染星图的评分数据</div>';
    return { setAutoSpin() {}, setActive() {}, destroy() {} };
  }
  const onPick = opts?.onPick || (() => {}), onHover = opts?.onHover || (() => {}), golden = Math.PI * (3 - Math.sqrt(5)), n = items.length;
  const pts = items.map((item, i) => {
    const y = n === 1 ? 0 : (1 - (i / (n - 1)) * 2), r = Math.sqrt(Math.max(0, 1 - y * y)), th = golden * i;
    return { item, x: Math.cos(th) * r, y, z: Math.sin(th) * r, tone: ratingTone(item), px: 0, py: 0, pz: 0, scale: 1 };
  });
  const edges = [], edgeKeys = new Set();
  for (let i = 0; i < n; i++) {
    const dists = pts.map((p, j) => [j, i === j ? Infinity : (pts[i].x - p.x) ** 2 + (pts[i].y - p.y) ** 2 + (pts[i].z - p.z) ** 2]).sort((a, b) => a[1] - b[1]);
    for (let k = 0; k < Math.min(2, n - 1); k++) {
      const a = Math.min(i, dists[k][0]), b = Math.max(i, dists[k][0]), key = `${a}-${b}`;
      if (!edgeKeys.has(key)) { edgeKeys.add(key); edges.push([a, b]); }
    }
  }
  const W = 620, H = 330, CX = W / 2, CY = H / 2, R = 132;
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, class: 'dx-sphere-svg', role: 'img', 'aria-label': '好股票 3D 星图' });
  const gLinks = svgEl('g', { class: 'dx-sphere-links' }, svg), gNodes = svgEl('g', {}, svg), lineEls = edges.map(() => svgEl('line', {}, gLinks));
  const nodeEls = pts.map((pt) => {
    const g = svgEl('g', {
      class: 'dx-sphere-node',
      'data-ctx': 'stock',
      'data-code': pt.item.ts_code || pt.item.code,
      'data-raw-code': pt.item.code,
      'data-name': pt.item.name || '',
    }, gNodes);
    svgEl('circle', { r: 10, fill: pt.tone, opacity: 0.18 }, g); svgEl('circle', { r: 4.2, fill: pt.tone }, g);
    svgEl('text', { y: -8, 'text-anchor': 'middle', 'font-size': 11 }, g).textContent = String(pt.item.name || pt.item.code || '');
    return { g, pt };
  });
  host.textContent = ''; host.appendChild(svg);

  let yaw = 0.45, pitch = -0.22, autoSpin = true, active = true, hovered = false, dragging = false, moved = false;
  let lastX = 0, lastY = 0, downX = 0, downY = 0, rafId = 0, destroyed = false;
  function project() {
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    for (const p of pts) {
      const x1 = p.x * cy - p.z * sy, z1 = p.x * sy + p.z * cy, y2 = p.y * cp - z1 * sp, z2 = p.y * sp + z1 * cp;
      const depth = (z2 + 1.9) / 2.9, rad = R * (0.88 + depth * 0.24);
      p.px = CX + x1 * rad; p.py = CY + y2 * rad; p.pz = z2; p.scale = 0.72 + depth * 0.52;
    }
    edges.forEach(([ia, ib], i) => {
      const a = pts[ia], b = pts[ib], ln = lineEls[i];
      ln.setAttribute('x1', a.px.toFixed(1)); ln.setAttribute('y1', a.py.toFixed(1));
      ln.setAttribute('x2', b.px.toFixed(1)); ln.setAttribute('y2', b.py.toFixed(1));
      ln.setAttribute('opacity', (0.12 + Math.max(0, ((a.pz + b.pz) * 0.5 + 1) * 0.22)).toFixed(2));
    });
    for (const node of nodeEls.slice().sort((u, v) => u.pt.pz - v.pt.pz)) {
      const p = node.pt;
      node.g.setAttribute('transform', `translate(${p.px.toFixed(1)},${p.py.toFixed(1)}) scale(${p.scale.toFixed(2)})`);
      node.g.setAttribute('opacity', (0.28 + Math.max(0, (p.pz + 1) * 0.36)).toFixed(2));
      gNodes.appendChild(node.g);
    }
  }
  const stopLoop = () => { if (rafId) { window.cancelAnimationFrame(rafId); rafId = 0; } };
  const ensureLoop = () => { if (!destroyed && active && autoSpin && !fxDisabled() && !rafId) rafId = window.requestAnimationFrame(tick); };
  function tick() {
    rafId = 0;
    if (destroyed || !active) return;
    if (autoSpin && !hovered && !dragging && !fxDisabled()) { yaw += 0.0042; project(); }
    ensureLoop();
  }
  const nodeCode = (ev) => {
    const n = ev.target?.closest?.('.dx-sphere-node');
    return n ? (n.getAttribute('data-raw-code') || n.getAttribute('data-code')) : null;
  };
  const binds = [
    [svg, 'pointerdown', (ev) => { if (ev.button != null && ev.button !== 0) return; dragging = true; moved = false; lastX = downX = ev.clientX; lastY = downY = ev.clientY; }],
    [window, 'pointermove', (ev) => {
      if (!dragging) return;
      if (typeof document !== 'undefined' && document.documentElement?.getAttribute('data-aa-feeding') === '1') { dragging = false; moved = true; return; }
      const dx = ev.clientX - lastX, dy = ev.clientY - lastY;
      lastX = ev.clientX; lastY = ev.clientY;
      if (Math.abs(ev.clientX - downX) + Math.abs(ev.clientY - downY) > 5) moved = true;
      yaw += dx * 0.0075; pitch = Math.max(-1.1, Math.min(1.1, pitch + dy * 0.0065)); project();
    }],
    [window, 'pointerup', () => { dragging = false; }], [svg, 'mouseenter', () => { hovered = true; }],
    [svg, 'mouseleave', () => { hovered = dragging = false; }],
    [svg, 'mouseover', (ev) => { const c = nodeCode(ev); if (c) onHover(c); }],
    [svg, 'click', (ev) => { if (!moved) { const c = nodeCode(ev); if (c) onPick(c); } }],
  ];
  binds.forEach(([t, e, fn]) => t.addEventListener(e, fn));
  project(); ensureLoop();
  return {
    setAutoSpin(flag) { autoSpin = !!flag; autoSpin ? ensureLoop() : stopLoop(); },
    setActive(flag) { active = !!flag; if (active) { project(); ensureLoop(); } else stopLoop(); },
    destroy() { destroyed = true; stopLoop(); binds.forEach(([t, e, fn]) => t.removeEventListener(e, fn)); },
  };
}
