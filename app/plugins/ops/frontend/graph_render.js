// 后台动态关系图 · SVG 四泳道渲染器（缩放/拖拽全靠 viewBox，零裸色值）。
import { FILTER_MODES, collectCausalChain } from './graph_layout.js';
import { summarizeHeatmap7d } from './log_drawer.js';
import { formatAge } from './pulse.js';

const SVG_NS = 'http://www.w3.org/2000/svg';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const visualUnits = (s) => Array.from(String(s || '')).reduce((u, ch) => u + (ch.charCodeAt(0) > 0x2e7f ? 2 : 1), 0);
const pillWidthOf = (text) => Math.max(34, Math.min(64, Math.round(visualUnits(text) * 5.2 + 14)));

const ARR_SPECS = [
  ['ops-arr-ok', 'var(--down)'], ['ops-arr-running', 'var(--accent)'], ['ops-arr-warn', 'var(--warn)'],
  ['ops-arr-error', 'var(--up)'], ['ops-arr-idle', 'var(--dim)'],
];

function markerDefs(nodes) {
  const markers = ARR_SPECS.map(([id, color]) =>
    `<marker id="${id}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">`
    + `<path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="${color}"></path></marker>`
  ).join('');
  const clips = (nodes || []).map((n, idx) => {
    const titleW = Math.max(40, n.w - pillWidthOf(n.displayStatus) - 36);
    const hm = summarizeHeatmap7d(n.metrics && n.metrics.history_7d);
    const subW = Math.max(40, n.w - (n.redline ? (hm.hasAlert ? 56 : 50) : (hm.hasAlert ? 48 : 20)));
    return `<clipPath id="ops-ct-${idx}"><rect x="${n.x + 24}" y="${n.y + 4}" width="${titleW}" height="24"></rect></clipPath>`
      + `<clipPath id="ops-cs-${idx}"><rect x="${n.x + 11}" y="${n.y + 27}" width="${subW}" height="22"></rect></clipPath>`;
  }).join('');
  return `<defs>${markers}${clips}</defs>`;
}

const renderLaneSvg = (l) =>
  `<g class="ops-lane" data-lane="${esc(l.id)}">`
  + `<rect class="ops-lane-bg" x="${l.x}" y="${l.y}" width="${l.w}" height="${l.h}" rx="10" ry="10"></rect>`
  + `<text class="ops-lane-title" x="${l.x + 12}" y="${l.y + 21}">${esc(l.title)}</text>`
  + `<text class="ops-lane-count" x="${l.x + l.w - 12}" y="${l.y + 21}" text-anchor="end">${esc(l.count)} 项</text>`
  + `<text class="ops-lane-sub" x="${l.x + 12}" y="${l.y + 36}">${esc(l.subtitle)}</text></g>`;

function renderEdgeSvg(edge, layoutW, layoutH) {
  const h = edge.health || 'idle', lbl = edge.label || '';
  let lblSvg = '';
  if (lbl) {
    const lblW = Math.max(38, Math.round(visualUnits(lbl) * 5.4 + 14));
    const lx = Math.max(lblW / 2 + 8, Math.min(layoutW - lblW / 2 - 8, edge.mx));
    const ly = Math.max(14, Math.min(layoutH - 14, edge.my));
    lblSvg = `<rect class="ops-edge-lbl-bg" x="${(lx - lblW / 2).toFixed(1)}" y="${(ly - 9).toFixed(1)}" width="${lblW}" height="16"></rect>`
      + `<text class="ops-edge-lbl" x="${lx.toFixed(1)}" y="${(ly + 2.5).toFixed(1)}">${esc(lbl)}</text>`;
  }
  return `<g class="ops-edge-g" data-edge-id="${esc(edge.id)}" data-from="${esc(edge.from)}" data-to="${esc(edge.to)}">`
    + (lbl ? `<title>${esc(lbl)}</title>` : '')
    + `<path class="ops-edge-base h-${h}" d="${edge.path}" marker-end="url(#ops-arr-${h})"></path>`
    + (edge.animated && h !== 'idle' ? `<path class="ops-edge-flow h-${h}" d="${edge.path}"></path>` : '')
    + lblSvg + '</g>';
}

function renderNodeSvg(n, idx, isSelected) {
  const h = n.health || 'idle', stText = n.displayStatus || '';
  const pillW = pillWidthOf(stText), pillX = n.x + n.w - pillW - 7, pillY = n.y + 8;
  const pulse = (h === 'running' || h === 'error')
    ? `<circle class="ops-node-pulse h-${h}" cx="${n.x + 15}" cy="${n.y + 18}" r="4.5"></circle>` : '';
  const redBadge = n.redline
    ? `<rect class="ops-node-red-bg" x="${n.x + n.w - 34}" y="${n.y + 32}" width="27" height="14" rx="4" ry="4"></rect>`
      + `<text class="ops-node-red-txt" x="${n.x + n.w - 20.5}" y="${n.y + 42}" text-anchor="middle">红线</text>` : '';
  const hm = summarizeHeatmap7d(n.metrics && n.metrics.history_7d);
  const hmBadge = hm.hasAlert
    ? (n.redline
      ? `<circle class="ops-node-hm-dot" cx="${n.x + n.w - 41}" cy="${n.y + 39}" r="3"><title>${esc(hm.label)}</title></circle>`
      : `<circle class="ops-node-hm-dot" cx="${n.x + n.w - 37}" cy="${n.y + 38.5}" r="2.8"></circle>`
        + `<text class="ops-node-hm-txt" x="${n.x + n.w - 31}" y="${n.y + 41.5}">7d:${esc(hm.error)}</text>`)
    : '';
  const tip = `${n.title || n.name || n.id}（${n.status_text || n.status || h}）` + (hm.recorded > 0 ? ` · ${hm.label}` : '');
  return `<g class="ops-node h-${h}${isSelected ? ' is-selected' : ''}" data-node-id="${esc(n.id)}" tabindex="0" role="button" aria-label="${esc(n.title || n.id)}">`
    + `<title>${esc(tip)}</title>`
    + `<rect class="ops-node-opaque" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="8" ry="8"></rect>`
    + `<rect class="ops-node-box" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="8" ry="8"></rect>`
    + `<rect class="ops-node-bar h-${h}" x="${n.x}" y="${n.y + 6}" width="3.5" height="${n.h - 12}" rx="2"></rect>`
    + pulse + `<circle class="ops-node-beat-ring" cx="${n.x + 15}" cy="${n.y + 18}" r="5"></circle>`
    + `<circle class="ops-node-dot h-${h}" cx="${n.x + 15}" cy="${n.y + 18}" r="4"></circle>`
    + `<text class="ops-node-title" x="${n.x + 25}" y="${n.y + 21.5}" clip-path="url(#ops-ct-${idx})">${esc(n.displayTitle)}</text>`
    + `<text class="ops-node-sub" x="${n.x + 12}" y="${n.y + 41}" clip-path="url(#ops-cs-${idx})" data-orig-sub="${esc(n.displaySub)}">${esc(n.displaySub)}</text>`
    + `<rect class="ops-node-pill-bg h-${h}" x="${pillX}" y="${pillY}" width="${pillW}" height="16" rx="8" ry="8"></rect>`
    + `<text class="ops-node-pill-txt h-${h}" x="${pillX + pillW / 2}" y="${pillY + 11.2}" text-anchor="middle">${esc(stText)}</text>`
    + redBadge + hmBadge + '</g>';
}

export function createGraphRenderer(hostEl, callbacks) {
  const cb = callbacks || {};
  const mkDiv = (cls) => Object.assign(document.createElement('div'), { className: cls });
  const shell = mkDiv('ops-graph-shell pv-card'), bar = mkDiv('ops-graph-bar');
  const filtersEl = mkDiv('ops-filters'), toolsEl = mkDiv('ops-graph-tools');
  const legend = mkDiv('ops-legend'), viewport = mkDiv('ops-graph-viewport');
  bar.append(filtersEl, toolsEl);
  legend.innerHTML =
    '<span class="ops-leg-item"><i class="ops-leg-dot ok"></i>健康 / 活 / 新鲜</span>'
    + '<span class="ops-leg-item"><i class="ops-leg-dot run"></i>运行中 / 选中</span>'
    + '<span class="ops-leg-item"><i class="ops-leg-dot warn"></i>降级 / 待更新</span>'
    + '<span class="ops-leg-item"><i class="ops-leg-dot err"></i>故障 / 停 / 陈旧</span>'
    + '<span class="ops-leg-item"><i class="ops-leg-dot idle"></i>静默 / 窗口外</span>'
    + '<span class="ops-leg-item">· 悬停查因果链 · 点击展开排障 · 拖拽平移 / Ctrl+滚轮缩放</span>';

  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('class', 'ops-graph-svg');
  svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
  viewport.append(svg);
  shell.append(bar, legend, viewport);
  hostEl.append(shell);

  let curLayout = null, curSelectedId = null, curIncident = null, hoveredId = null, lastBeats = null, panState = null;
  const beatTimers = new Set();
  const vb = { x: 0, y: 0, w: 1000, h: 600, baseW: 1000, baseH: 600 };

  const clearBeatTimers = () => { for (const t of beatTimers) clearTimeout(t); beatTimers.clear(); };
  const applyViewBox = () => svg.setAttribute('viewBox', `${vb.x.toFixed(1)} ${vb.y.toFixed(1)} ${vb.w.toFixed(1)} ${vb.h.toFixed(1)}`);

  function resetViewBox() {
    if (!curLayout) return;
    Object.assign(vb, { x: 0, y: 0, w: curLayout.width, h: curLayout.height, baseW: curLayout.width, baseH: curLayout.height });
    applyViewBox();
  }

  function zoomBy(factor, ax = 0.5, ay = 0.5) {
    const nextW = Math.max(Math.max(360, vb.baseW * 0.35), Math.min(vb.baseW * 1.65, vb.w * factor));
    const nextH = vb.h * (nextW / vb.w);
    vb.x += (vb.w - nextW) * ax; vb.y += (vb.h - nextH) * ay; vb.w = nextW; vb.h = nextH;
    applyViewBox();
  }

  function applyBeatTexts(beats) {
    if (!beats || typeof beats !== 'object') return;
    for (const el of svg.querySelectorAll('.ops-node')) {
      const b = beats[el.getAttribute('data-node-id')];
      const subEl = b && b.age_s != null && el.querySelector('.ops-node-sub');
      if (subEl) subEl.textContent = b.status_hint ? `${formatAge(b.age_s)}心跳 · ${b.status_hint}` : `${formatAge(b.age_s)}心跳`;
    }
  }

  function triggerBeatRipples(changedIds) {
    if (!Array.isArray(changedIds) || !changedIds.length) return;
    const idSet = new Set(changedIds);
    const pulseEl = (el, reflow) => {
      if (reflow) { el.classList.remove('is-beating'); void el.getBoundingClientRect(); }
      el.classList.add('is-beating');
      const tid = setTimeout(() => { el.classList.remove('is-beating'); beatTimers.delete(tid); }, 1600);
      beatTimers.add(tid);
    };
    for (const el of svg.querySelectorAll('.ops-node')) if (idSet.has(el.getAttribute('data-node-id'))) pulseEl(el, true);
    for (const el of svg.querySelectorAll('.ops-edge-g')) if (idSet.has(el.getAttribute('data-from'))) pulseEl(el, false);
  }

  function syncHighlight() {
    if (!curLayout) return;
    let activeNodes = null, activeEdges = null;
    if (hoveredId && curLayout.nodeMap.has(hoveredId)) {
      ({ nodeIds: activeNodes, edgeIds: activeEdges } = collectCausalChain(hoveredId, curLayout.nodes, curLayout.edges));
    } else if (curIncident && curIncident.nodeIds && curIncident.nodeIds.size) {
      activeNodes = curIncident.nodeIds; activeEdges = curIncident.edgeIds;
    } else if (curSelectedId && curLayout.nodeMap.has(curSelectedId)) {
      ({ nodeIds: activeNodes, edgeIds: activeEdges } = collectCausalChain(curSelectedId, curLayout.nodes, curLayout.edges));
    }
    for (const el of svg.querySelectorAll('.ops-node')) {
      const nid = el.getAttribute('data-node-id');
      el.classList.toggle('is-selected', nid === curSelectedId);
      el.classList.toggle('is-dim', Boolean(activeNodes && !activeNodes.has(nid)));
    }
    const showLabels = Boolean(activeEdges && activeEdges.size > 0 && activeEdges.size <= 4);
    for (const el of svg.querySelectorAll('.ops-edge-g')) {
      const hit = Boolean(activeEdges && activeEdges.has(el.getAttribute('data-edge-id')));
      el.classList.toggle('is-dim', Boolean(activeEdges && !hit));
      el.classList.toggle('is-hi', hit);
      el.classList.toggle('is-lbl-on', hit && showLabels);
    }
  }

  function renderToolbar(filterMode, granularity, abnormalCount) {
    filtersEl.innerHTML = FILTER_MODES.map((m) => {
      const errCls = m.id === 'abnormal' && abnormalCount > 0 ? ' has-err' : '';
      const txt = m.id === 'abnormal' ? `${m.label} (${abnormalCount})` : m.label;
      return `<button type="button" class="ops-chip${m.id === filterMode ? ' active' : ''}${errCls}" data-filter="${esc(m.id)}">${esc(txt)}</button>`;
    }).join('');
    toolsEl.innerHTML =
      `<div class="ops-seg" role="group" aria-label="数据粒度">`
      + `<button type="button" data-gran="hubs" class="${granularity !== 'artifacts' ? 'active' : ''}">数据域聚合</button>`
      + `<button type="button" data-gran="artifacts" class="${granularity === 'artifacts' ? 'active' : ''}">展开产物</button></div>`
      + `<div class="ops-zoom-grp" role="group" aria-label="画布缩放">`
      + `<button type="button" data-zoom="out" title="缩小">−</button>`
      + `<button type="button" data-zoom="fit" title="适配画布">适配</button>`
      + `<button type="button" data-zoom="in" title="放大">+</button></div>`
      + `<button type="button" class="ops-btn subtle" data-clear-hi="1">清除高亮</button>`;
  }

  bar.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const fBtn = t.closest('[data-filter]'), gBtn = t.closest('[data-gran]'), zBtn = t.closest('[data-zoom]');
    if (fBtn && cb.onFilterChange) return cb.onFilterChange(fBtn.getAttribute('data-filter'));
    if (gBtn && cb.onGranularityChange) return cb.onGranularityChange(gBtn.getAttribute('data-gran'));
    if (zBtn) {
      const act = zBtn.getAttribute('data-zoom');
      return act === 'in' ? zoomBy(0.82) : (act === 'out' ? zoomBy(1.22) : resetViewBox());
    }
    if (t.closest('[data-clear-hi]') && cb.onClearSelection) { hoveredId = null; cb.onClearSelection(); }
  });

  svg.addEventListener('mouseover', (ev) => {
    const n = ev.target && ev.target.closest && ev.target.closest('.ops-node');
    const nid = n ? n.getAttribute('data-node-id') : null;
    if (nid !== hoveredId) { hoveredId = nid; syncHighlight(); }
  });
  svg.addEventListener('mouseleave', () => { if (hoveredId !== null) { hoveredId = null; syncHighlight(); } });
  svg.addEventListener('click', (ev) => {
    if (panState && panState.moved) return;
    const n = ev.target && ev.target.closest && ev.target.closest('.ops-node');
    if (n && cb.onSelectNode) { const nid = n.getAttribute('data-node-id'); if (nid) cb.onSelectNode(nid); }
    else if (!n && cb.onClearSelection) cb.onClearSelection();
  });
  svg.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    const n = ev.target && ev.target.closest && ev.target.closest('.ops-node');
    if (!n) return;
    ev.preventDefault();
    const nid = n.getAttribute('data-node-id');
    if (nid && cb.onSelectNode) cb.onSelectNode(nid);
  });

  viewport.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0 || (ev.target && ev.target.closest && ev.target.closest('.ops-node'))) return;
    panState = { id: ev.pointerId, startX: ev.clientX, startY: ev.clientY, origX: vb.x, origY: vb.y, moved: false };
    viewport.classList.add('is-panning');
    try { viewport.setPointerCapture(ev.pointerId); } catch (_) { /* ignore */ }
  });
  viewport.addEventListener('pointermove', (ev) => {
    if (!panState || ev.pointerId !== panState.id) return;
    const dx = ev.clientX - panState.startX, dy = ev.clientY - panState.startY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) panState.moved = true;
    const rect = viewport.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    vb.x = panState.origX - (dx / rect.width) * vb.w;
    vb.y = panState.origY - (dy / rect.height) * vb.h;
    applyViewBox();
  });
  const endPan = (ev) => {
    if (!panState || (ev && ev.pointerId !== panState.id)) return;
    viewport.classList.remove('is-panning');
    const wasMoved = panState.moved;
    panState = null;
    if (wasMoved) setTimeout(() => { panState = null; }, 0);
  };
  viewport.addEventListener('pointerup', endPan);
  viewport.addEventListener('pointercancel', endPan);
  viewport.addEventListener('wheel', (ev) => {
    if (!ev.ctrlKey) return;
    ev.preventDefault();
    const rect = viewport.getBoundingClientRect();
    zoomBy(ev.deltaY > 0 ? 1.12 : 0.89, rect.width ? (ev.clientX - rect.left) / rect.width : 0.5,
           rect.height ? (ev.clientY - rect.top) / rect.height : 0.5);
  }, { passive: false });

  return {
    el: shell,
    update({ layout, selectedId, incidentHighlight, filterMode, granularity, abnormalCount }) {
      const sizeChanged = !curLayout || curLayout.width !== layout.width || curLayout.height !== layout.height;
      curLayout = layout; curSelectedId = selectedId || null; curIncident = incidentHighlight || null;
      renderToolbar(filterMode || 'all', granularity || 'hubs', abnormalCount || 0);
      if (!layout.nodes.length) {
        svg.innerHTML = '<g><text class="ops-lane-sub" x="50%" y="50%" text-anchor="middle">当前筛选条件下暂无匹配节点，可切换「全部现役」查看完整关系图。</text></g>';
        Object.assign(vb, { x: 0, y: 0, w: 820, h: 160, baseW: 820, baseH: 160 });
        return applyViewBox();
      }
      svg.innerHTML = markerDefs(layout.nodes)
        + '<g class="ops-lanes-layer">' + layout.lanes.map(renderLaneSvg).join('') + '</g>'
        + '<g class="ops-edges-layer">' + layout.edges.map((e) => renderEdgeSvg(e, layout.width, layout.height)).join('') + '</g>'
        + '<g class="ops-nodes-layer">' + layout.nodes.map((n, i) => renderNodeSvg(n, i, n.id === curSelectedId)).join('') + '</g>';
      if (sizeChanged) resetViewBox(); else applyViewBox();
      if (lastBeats) applyBeatTexts(lastBeats);
      syncHighlight();
    },
    applyPulseBeats(beats, changedIds) { lastBeats = beats || null; applyBeatTexts(beats); triggerBeatRipples(changedIds); },
    setSelection(selectedId, incidentHighlight) { curSelectedId = selectedId || null; curIncident = incidentHighlight || null; syncHighlight(); },
    focusNode(nodeId) {
      if (!curLayout || !curLayout.nodeMap.has(nodeId)) return;
      const n = curLayout.nodeMap.get(nodeId);
      if (vb.w < vb.baseW * 0.98) { vb.x = n.cx - vb.w / 2; vb.y = n.cy - vb.h / 2; applyViewBox(); }
      syncHighlight();
    },
    destroy() { clearBeatTimers(); panState = curLayout = lastBeats = null; },
  };
}
