/**
 * 大霄观测 · 3D 好股票星图组件（SVG 球面投影，对标 jzzglod.site 🪐 Sphere Grid）
 *
 * 纪律：
 *   - 零外部依赖、零裸 #hex、零 DOM 越界写全局；
 *   - 切离页签、用户关闭动效（data-userfx="off" / prefers-reduced-motion）或销毁时停止 rAF；
 *   - 拖拽旋转与点击节点看九维评分拆解解耦（位移 < 5px 视为点击）。
 */

const SVG_NS = 'http://www.w3.org/2000/svg';

function ratingTone(item) {
  if (!item || item.partial) return 'var(--dim)';
  if (item.grade === '极品好股' || item.grade === '优质好股') return 'var(--down-ink,var(--down))';
  if (item.grade === '一般好股') return 'var(--warn-ink,var(--warn))';
  return 'var(--up-ink,var(--up))';
}

function fxDisabled() {
  try {
    if (document.documentElement.getAttribute('data-userfx') === 'off') return true;
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  } catch (err) {
    return false;
  }
}

export function createSphere(host, rawItems, opts) {
  const items = (rawItems || []).filter(Boolean).slice(0, 42);
  if (!host || !items.length) {
    if (host) host.innerHTML = '<div class="dx-empty">暂无可渲染星图的评分数据</div>';
    return { setAutoSpin() {}, setActive() {}, destroy() {} };
  }

  const onPick = (opts && opts.onPick) || function () {};
  const onHover = (opts && opts.onHover) || function () {};

  // 黄金螺旋在单位球面均匀排布节点
  const pts = [];
  const golden = Math.PI * (3 - Math.sqrt(5));
  const n = items.length;
  for (let i = 0; i < n; i++) {
    const y = n === 1 ? 0 : (1 - (i / (n - 1)) * 2);
    const r = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = golden * i;
    pts.push({
      item: items[i],
      x: Math.cos(theta) * r,
      y: y,
      z: Math.sin(theta) * r,
      tone: ratingTone(items[i]),
      px: 0,
      py: 0,
      pz: 0,
      scale: 1,
    });
  }

  // 预计算近邻星座连线（每个节点连 2 条最近弦）
  const edges = [];
  const edgeKeys = new Set();
  for (let i = 0; i < n; i++) {
    const dists = [];
    for (let j = 0; j < n; j++) {
      if (i === j) continue;
      const dx = pts[i].x - pts[j].x;
      const dy = pts[i].y - pts[j].y;
      const dz = pts[i].z - pts[j].z;
      dists.push({ j: j, d: dx * dx + dy * dy + dz * dz });
    }
    dists.sort((a, b) => a.d - b.d);
    for (let k = 0; k < Math.min(2, dists.length); k++) {
      const a = Math.min(i, dists[k].j);
      const b = Math.max(i, dists[k].j);
      const key = a + '-' + b;
      if (!edgeKeys.has(key)) {
        edgeKeys.add(key);
        edges.push([a, b]);
      }
    }
  }

  const W = 620;
  const H = 330;
  const CX = W / 2;
  const CY = H / 2;
  const R = 132;

  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
  svg.setAttribute('class', 'dx-sphere-svg');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', '好股票 3D 星图');

  const gLinks = document.createElementNS(SVG_NS, 'g');
  gLinks.setAttribute('class', 'dx-sphere-links');
  const gNodes = document.createElementNS(SVG_NS, 'g');
  svg.append(gLinks, gNodes);

  const lineEls = edges.map(() => {
    const ln = document.createElementNS(SVG_NS, 'line');
    gLinks.appendChild(ln);
    return ln;
  });

  const nodeEls = pts.map((pt) => {
    const g = document.createElementNS(SVG_NS, 'g');
    g.setAttribute('class', 'dx-sphere-node');
    g.setAttribute('data-code', String(pt.item.code));

    const halo = document.createElementNS(SVG_NS, 'circle');
    halo.setAttribute('r', '10');
    halo.setAttribute('fill', pt.tone);
    halo.setAttribute('opacity', '0.18');

    const dot = document.createElementNS(SVG_NS, 'circle');
    dot.setAttribute('r', '4.2');
    dot.setAttribute('fill', pt.tone);

    const txt = document.createElementNS(SVG_NS, 'text');
    txt.setAttribute('y', '-8');
    txt.setAttribute('text-anchor', 'middle');
    txt.setAttribute('font-size', '11');
    txt.textContent = String(pt.item.name || pt.item.code || '');

    g.append(halo, dot, txt);
    gNodes.appendChild(g);
    return { g: g, halo: halo, dot: dot, txt: txt, pt: pt };
  });

  host.textContent = '';
  host.appendChild(svg);

  let yaw = 0.45;
  let pitch = -0.22;
  let autoSpin = true;
  let active = true;
  let hovered = false;
  let dragging = false;
  let moved = false;
  let lastX = 0;
  let lastY = 0;
  let downX = 0;
  let downY = 0;
  let rafId = 0;
  let destroyed = false;

  function project() {
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const cp = Math.cos(pitch), sp = Math.sin(pitch);

    for (let i = 0; i < n; i++) {
      const p = pts[i];
      const x1 = p.x * cy - p.z * sy;
      const z1 = p.x * sy + p.z * cy;
      const y2 = p.y * cp - z1 * sp;
      const z2 = p.y * sp + z1 * cp;
      const depth = (z2 + 1.9) / 2.9;
      const s = 0.72 + depth * 0.52;
      p.px = CX + x1 * R * (0.88 + depth * 0.24);
      p.py = CY + y2 * R * (0.88 + depth * 0.24);
      p.pz = z2;
      p.scale = s;
    }

    for (let i = 0; i < edges.length; i++) {
      const [ia, ib] = edges[i];
      const a = pts[ia], b = pts[ib];
      const ln = lineEls[i];
      const avgZ = (a.pz + b.pz) * 0.5;
      ln.setAttribute('x1', a.px.toFixed(1));
      ln.setAttribute('y1', a.py.toFixed(1));
      ln.setAttribute('x2', b.px.toFixed(1));
      ln.setAttribute('y2', b.py.toFixed(1));
      ln.setAttribute('opacity', (0.12 + Math.max(0, (avgZ + 1) * 0.22)).toFixed(2));
    }

    const sorted = nodeEls.slice().sort((u, v) => u.pt.pz - v.pt.pz);
    for (let i = 0; i < sorted.length; i++) {
      const node = sorted[i];
      const p = node.pt;
      const op = 0.28 + Math.max(0, (p.pz + 1) * 0.36);
      node.g.setAttribute('transform', 'translate(' + p.px.toFixed(1) + ',' + p.py.toFixed(1) + ') scale(' + p.scale.toFixed(2) + ')');
      node.g.setAttribute('opacity', op.toFixed(2));
      gNodes.appendChild(node.g);
    }
  }

  function tick() {
    rafId = 0;
    if (destroyed || !active) return;
    if (autoSpin && !hovered && !dragging && !fxDisabled()) {
      yaw += 0.0042;
      project();
    }
    if (autoSpin && active && !fxDisabled()) {
      rafId = window.requestAnimationFrame(tick);
    }
  }

  function ensureLoop() {
    if (destroyed || !active || !autoSpin || fxDisabled()) return;
    if (!rafId) rafId = window.requestAnimationFrame(tick);
  }

  function stopLoop() {
    if (rafId) {
      window.cancelAnimationFrame(rafId);
      rafId = 0;
    }
  }

  const onPointerDown = (ev) => {
    dragging = true;
    moved = false;
    lastX = ev.clientX;
    lastY = ev.clientY;
    downX = ev.clientX;
    downY = ev.clientY;
  };
  const onPointerMove = (ev) => {
    if (!dragging) return;
    const dx = ev.clientX - lastX;
    const dy = ev.clientY - lastY;
    lastX = ev.clientX;
    lastY = ev.clientY;
    if (Math.abs(ev.clientX - downX) + Math.abs(ev.clientY - downY) > 5) moved = true;
    yaw += dx * 0.0075;
    pitch = Math.max(-1.1, Math.min(1.1, pitch + dy * 0.0065));
    project();
  };
  const onPointerUp = () => { dragging = false; };
  const onEnter = () => { hovered = true; };
  const onLeave = () => { hovered = false; dragging = false; };
  const onMouseOver = (ev) => {
    const g = ev.target && ev.target.closest ? ev.target.closest('.dx-sphere-node') : null;
    if (!g) return;
    const code = g.getAttribute('data-code');
    if (code) onHover(code);
  };
  const onClick = (ev) => {
    if (moved) return;
    const g = ev.target && ev.target.closest ? ev.target.closest('.dx-sphere-node') : null;
    if (!g) return;
    const code = g.getAttribute('data-code');
    if (code) onPick(code);
  };

  svg.addEventListener('pointerdown', onPointerDown);
  window.addEventListener('pointermove', onPointerMove);
  window.addEventListener('pointerup', onPointerUp);
  svg.addEventListener('mouseenter', onEnter);
  svg.addEventListener('mouseleave', onLeave);
  svg.addEventListener('mouseover', onMouseOver);
  svg.addEventListener('click', onClick);

  project();
  ensureLoop();

  return {
    setAutoSpin(flag) {
      autoSpin = !!flag;
      if (autoSpin) ensureLoop();
      else stopLoop();
    },
    setActive(flag) {
      active = !!flag;
      if (active) {
        project();
        ensureLoop();
      } else {
        stopLoop();
      }
    },
    destroy() {
      destroyed = true;
      stopLoop();
      svg.removeEventListener('pointerdown', onPointerDown);
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
      svg.removeEventListener('mouseenter', onEnter);
      svg.removeEventListener('mouseleave', onLeave);
      svg.removeEventListener('mouseover', onMouseOver);
      svg.removeEventListener('click', onClick);
    },
  };
}
