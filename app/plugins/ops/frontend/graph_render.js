// 后台动态关系图 · SVG 四泳道渲染器（缩放/拖拽 pan 全靠 viewBox，零内部滚动条、零裸色值）。
import { FILTER_MODES, collectCausalChain } from './graph_layout.js';
import { summarizeHeatmap7d } from './log_drawer.js';
import { formatAge } from './pulse.js';

const SVG_NS = 'http://www.w3.org/2000/svg';

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

function pillWidthOf(text) {
  const s = String(text || '');
  let units = 0;
  for (let i = 0; i < s.length; i++) units += s.charCodeAt(i) > 0x2e7f ? 2 : 1;
  return Math.max(34, Math.min(64, Math.round(units * 5.2 + 14)));
}

function markerDefs(nodes) {
  const specs = [
    { id: 'ops-arr-ok', color: 'var(--down)' },
    { id: 'ops-arr-running', color: 'var(--accent)' },
    { id: 'ops-arr-warn', color: 'var(--warn)' },
    { id: 'ops-arr-error', color: 'var(--up)' },
    { id: 'ops-arr-idle', color: 'var(--dim)' },
  ];
  const markers = specs.map((s) => (
    `<marker id="${s.id}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">`
    + `<path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="${s.color}"></path>`
    + `</marker>`
  )).join('');
  // 为每个节点生成标题与副标题硬裁剪区，彻底杜绝任何字体下撞徽章
  const clips = (nodes || []).map((node, idx) => {
    const pillW = pillWidthOf(node.displayStatus);
    const titleW = Math.max(40, node.w - pillW - 36);
    const hm = summarizeHeatmap7d(node.metrics && node.metrics.history_7d);
    const subRightReserve = node.redline ? (hm.hasAlert ? 56 : 50) : (hm.hasAlert ? 48 : 20);
    const subW = Math.max(40, node.w - subRightReserve);
    return `<clipPath id="ops-ct-${idx}"><rect x="${node.x + 24}" y="${node.y + 4}" width="${titleW}" height="24"></rect></clipPath>`
      + `<clipPath id="ops-cs-${idx}"><rect x="${node.x + 11}" y="${node.y + 27}" width="${subW}" height="22"></rect></clipPath>`;
  }).join('');
  return `<defs>${markers}${clips}</defs>`;
}

function renderLaneSvg(lane) {
  return `<g class="ops-lane" data-lane="${esc(lane.id)}">`
    + `<rect class="ops-lane-bg" x="${lane.x}" y="${lane.y}" width="${lane.w}" height="${lane.h}" rx="10" ry="10"></rect>`
    + `<text class="ops-lane-title" x="${lane.x + 12}" y="${lane.y + 21}">${esc(lane.title)}</text>`
    + `<text class="ops-lane-count" x="${lane.x + lane.w - 12}" y="${lane.y + 21}" text-anchor="end">${esc(lane.count)} 项</text>`
    + `<text class="ops-lane-sub" x="${lane.x + 12}" y="${lane.y + 36}">${esc(lane.subtitle)}</text>`
    + `</g>`;
}

function renderEdgeSvg(edge, layoutW, layoutH) {
  const h = edge.health || 'idle';
  const marker = `url(#ops-arr-${h})`;
  const lbl = edge.label || '';
  let lblW = 0;
  let lx = edge.mx;
  let ly = edge.my;
  if (lbl) {
    let units = 0;
    for (let i = 0; i < lbl.length; i++) units += lbl.charCodeAt(i) > 0x2e7f ? 2 : 1;
    lblW = Math.max(38, Math.round(units * 5.4 + 14));
    lx = Math.max(lblW / 2 + 8, Math.min(layoutW - lblW / 2 - 8, edge.mx));
    ly = Math.max(14, Math.min(layoutH - 14, edge.my));
  }
  return `<g class="ops-edge-g" data-edge-id="${esc(edge.id)}" data-from="${esc(edge.from)}" data-to="${esc(edge.to)}">`
    + (lbl ? `<title>${esc(lbl)}</title>` : '')
    + `<path class="ops-edge-base h-${h}" d="${edge.path}" marker-end="${marker}"></path>`
    + (edge.animated && h !== 'idle'
      ? `<path class="ops-edge-flow h-${h}" d="${edge.path}"></path>`
      : '')
    + (lbl
      ? `<rect class="ops-edge-lbl-bg" x="${(lx - lblW / 2).toFixed(1)}" y="${(ly - 9).toFixed(1)}" width="${lblW}" height="16"></rect>`
        + `<text class="ops-edge-lbl" x="${lx.toFixed(1)}" y="${(ly + 2.5).toFixed(1)}">${esc(lbl)}</text>`
      : '')
    + `</g>`;
}

function renderNodeSvg(node, idx, isSelected) {
  const h = node.health || 'idle';
  const cls = `ops-node h-${h}` + (isSelected ? ' is-selected' : '');
  const pulse = (h === 'running' || h === 'error')
    ? `<circle class="ops-node-pulse h-${h}" cx="${node.x + 15}" cy="${node.y + 18}" r="4.5"></circle>`
    : '';
  const stText = node.displayStatus || '';
  const pillW = pillWidthOf(stText);
  const pillX = node.x + node.w - pillW - 7;
  const pillY = node.y + 8;
  const redBadge = node.redline
    ? `<rect class="ops-node-red-bg" x="${node.x + node.w - 34}" y="${node.y + 32}" width="27" height="14" rx="4" ry="4"></rect>`
      + `<text class="ops-node-red-txt" x="${node.x + node.w - 20.5}" y="${node.y + 42}" text-anchor="middle">红线</text>`
    : '';
  const hm = summarizeHeatmap7d(node.metrics && node.metrics.history_7d);
  const hmBadge = hm.hasAlert
    ? (node.redline
      ? `<circle class="ops-node-hm-dot" cx="${node.x + node.w - 41}" cy="${node.y + 39}" r="3"><title>${esc(hm.label)}</title></circle>`
      : `<circle class="ops-node-hm-dot" cx="${node.x + node.w - 37}" cy="${node.y + 38.5}" r="2.8"></circle>`
        + `<text class="ops-node-hm-txt" x="${node.x + node.w - 31}" y="${node.y + 41.5}">7d:${esc(hm.error)}</text>`)
    : '';
  const tip = `${node.title || node.name || node.id}（${node.status_text || node.status || h}）`
    + (hm.recorded > 0 ? ` · ${hm.label}` : '');

  return `<g class="${cls}" data-node-id="${esc(node.id)}" tabindex="0" role="button" aria-label="${esc(node.title || node.id)}">`
    + `<title>${esc(tip)}</title>`
    + `<rect class="ops-node-opaque" x="${node.x}" y="${node.y}" width="${node.w}" height="${node.h}" rx="8" ry="8"></rect>`
    + `<rect class="ops-node-box" x="${node.x}" y="${node.y}" width="${node.w}" height="${node.h}" rx="8" ry="8"></rect>`
    + `<rect class="ops-node-bar h-${h}" x="${node.x}" y="${node.y + 6}" width="3.5" height="${node.h - 12}" rx="2"></rect>`
    + pulse
    + `<circle class="ops-node-beat-ring" cx="${node.x + 15}" cy="${node.y + 18}" r="5"></circle>`
    + `<circle class="ops-node-dot h-${h}" cx="${node.x + 15}" cy="${node.y + 18}" r="4"></circle>`
    + `<text class="ops-node-title" x="${node.x + 25}" y="${node.y + 21.5}" clip-path="url(#ops-ct-${idx})">${esc(node.displayTitle)}</text>`
    + `<text class="ops-node-sub" x="${node.x + 12}" y="${node.y + 41}" clip-path="url(#ops-cs-${idx})" data-orig-sub="${esc(node.displaySub)}">${esc(node.displaySub)}</text>`
    + `<rect class="ops-node-pill-bg h-${h}" x="${pillX}" y="${pillY}" width="${pillW}" height="16" rx="8" ry="8"></rect>`
    + `<text class="ops-node-pill-txt h-${h}" x="${pillX + pillW / 2}" y="${pillY + 11.2}" text-anchor="middle">${esc(stText)}</text>`
    + redBadge
    + hmBadge
    + `</g>`;
}

export function createGraphRenderer(hostEl, callbacks) {
  const cb = callbacks || {};
  const shell = document.createElement('div');
  shell.className = 'ops-graph-shell pv-card';

  const bar = document.createElement('div');
  bar.className = 'ops-graph-bar';

  const filtersEl = document.createElement('div');
  filtersEl.className = 'ops-filters';

  const toolsEl = document.createElement('div');
  toolsEl.className = 'ops-graph-tools';

  bar.append(filtersEl, toolsEl);

  const legend = document.createElement('div');
  legend.className = 'ops-legend';
  legend.innerHTML =
    '<span class="ops-leg-item"><i class="ops-leg-dot ok"></i>健康 / 活 / 新鲜</span>'
    + '<span class="ops-leg-item"><i class="ops-leg-dot run"></i>运行中 / 选中</span>'
    + '<span class="ops-leg-item"><i class="ops-leg-dot warn"></i>降级 / 待更新</span>'
    + '<span class="ops-leg-item"><i class="ops-leg-dot err"></i>故障 / 停 / 陈旧</span>'
    + '<span class="ops-leg-item"><i class="ops-leg-dot idle"></i>静默 / 窗口外</span>'
    + '<span class="ops-leg-item">· 悬停查因果链 · 点击展开排障 · 拖拽平移 / Ctrl+滚轮缩放</span>';

  const viewport = document.createElement('div');
  viewport.className = 'ops-graph-viewport';

  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('class', 'ops-graph-svg');
  svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
  viewport.append(svg);

  shell.append(bar, legend, viewport);
  hostEl.append(shell);

  let curLayout = null;
  let curSelectedId = null;
  let curIncident = null;
  let hoveredId = null;
  let lastBeats = null;
  const beatTimers = new Set();

  function clearBeatTimers() {
    for (const t of beatTimers) clearTimeout(t);
    beatTimers.clear();
  }

  function applyBeatTexts(beats) {
    if (!beats || typeof beats !== 'object') return;
    const nodeEls = svg.querySelectorAll('.ops-node');
    for (const el of nodeEls) {
      const nid = el.getAttribute('data-node-id');
      const b = nid ? beats[nid] : null;
      if (!b || b.age_s == null) continue;
      const subEl = el.querySelector('.ops-node-sub');
      if (!subEl) continue;
      const ageTxt = `${formatAge(b.age_s)}心跳`;
      subEl.textContent = b.status_hint ? `${ageTxt} · ${b.status_hint}` : ageTxt;
    }
  }

  function triggerBeatRipples(changedIds) {
    if (!Array.isArray(changedIds) || !changedIds.length) return;
    const idSet = new Set(changedIds);
    const nodeEls = svg.querySelectorAll('.ops-node');
    for (const el of nodeEls) {
      const nid = el.getAttribute('data-node-id');
      if (!nid || !idSet.has(nid)) continue;
      el.classList.remove('is-beating');
      void el.getBoundingClientRect();
      el.classList.add('is-beating');
      const tid = setTimeout(() => {
        el.classList.remove('is-beating');
        beatTimers.delete(tid);
      }, 1600);
      beatTimers.add(tid);
    }

    const edgeEls = svg.querySelectorAll('.ops-edge-g');
    for (const edgeEl of edgeEls) {
      const fromId = edgeEl.getAttribute('data-from');
      if (!fromId || !idSet.has(fromId)) continue;
      edgeEl.classList.add('is-beating');
      const tid = setTimeout(() => {
        edgeEl.classList.remove('is-beating');
        beatTimers.delete(tid);
      }, 1600);
      beatTimers.add(tid);
    }
  }

  // viewBox 缩放与平移状态（全靠修改 viewBox，绝不产生滚动条）
  const vb = { x: 0, y: 0, w: 1000, h: 600, baseW: 1000, baseH: 600 };
  let panState = null;

  function applyViewBox() {
    svg.setAttribute('viewBox', `${vb.x.toFixed(1)} ${vb.y.toFixed(1)} ${vb.w.toFixed(1)} ${vb.h.toFixed(1)}`);
  }

  function resetViewBox() {
    if (!curLayout) return;
    vb.x = 0;
    vb.y = 0;
    vb.w = curLayout.width;
    vb.h = curLayout.height;
    vb.baseW = curLayout.width;
    vb.baseH = curLayout.height;
    applyViewBox();
  }

  function zoomBy(factor, anchorRatioX = 0.5, anchorRatioY = 0.5) {
    const minW = Math.max(360, vb.baseW * 0.35);
    const maxW = vb.baseW * 1.65;
    const nextW = Math.max(minW, Math.min(maxW, vb.w * factor));
    const scale = nextW / vb.w;
    const nextH = vb.h * scale;
    vb.x += (vb.w - nextW) * anchorRatioX;
    vb.y += (vb.h - nextH) * anchorRatioY;
    vb.w = nextW;
    vb.h = nextH;
    applyViewBox();
  }

  function syncHighlight() {
    if (!curLayout) return;
    let activeNodes = null;
    let activeEdges = null;

    if (hoveredId && curLayout.nodeMap.has(hoveredId)) {
      const chain = collectCausalChain(hoveredId, curLayout.nodes, curLayout.edges);
      activeNodes = chain.nodeIds;
      activeEdges = chain.edgeIds;
    } else if (curIncident && curIncident.nodeIds && curIncident.nodeIds.size) {
      activeNodes = curIncident.nodeIds;
      activeEdges = curIncident.edgeIds;
    } else if (curSelectedId && curLayout.nodeMap.has(curSelectedId)) {
      const chain = collectCausalChain(curSelectedId, curLayout.nodes, curLayout.edges);
      activeNodes = chain.nodeIds;
      activeEdges = chain.edgeIds;
    }

    const nodeEls = svg.querySelectorAll('.ops-node');
    for (const el of nodeEls) {
      const nid = el.getAttribute('data-node-id');
      const isSel = nid === curSelectedId;
      el.classList.toggle('is-selected', isSel);
      if (!activeNodes) {
        el.classList.remove('is-dim');
      } else {
        el.classList.toggle('is-dim', !activeNodes.has(nid));
      }
    }

    const edgeEls = svg.querySelectorAll('.ops-edge-g');
    const showLabels = Boolean(activeEdges && activeEdges.size > 0 && activeEdges.size <= 4);
    for (const el of edgeEls) {
      const eid = el.getAttribute('data-edge-id');
      if (!activeEdges) {
        el.classList.remove('is-dim', 'is-hi', 'is-lbl-on');
      } else {
        const hit = activeEdges.has(eid);
        el.classList.toggle('is-dim', !hit);
        el.classList.toggle('is-hi', hit);
        el.classList.toggle('is-lbl-on', hit && showLabels);
      }
    }
  }

  function renderToolbar(filterMode, granularity, abnormalCount) {
    filtersEl.innerHTML = FILTER_MODES.map((m) => {
      const isAct = m.id === filterMode;
      const errCls = (m.id === 'abnormal' && abnormalCount > 0) ? ' has-err' : '';
      const txt = m.id === 'abnormal' ? `${m.label} (${abnormalCount})` : m.label;
      return `<button type="button" class="ops-chip${isAct ? ' active' : ''}${errCls}" data-filter="${esc(m.id)}">${esc(txt)}</button>`;
    }).join('');

    toolsEl.innerHTML =
      `<div class="ops-seg" role="group" aria-label="数据粒度">`
      + `<button type="button" data-gran="hubs" class="${granularity !== 'artifacts' ? 'active' : ''}">数据域聚合</button>`
      + `<button type="button" data-gran="artifacts" class="${granularity === 'artifacts' ? 'active' : ''}">展开产物</button>`
      + `</div>`
      + `<div class="ops-zoom-grp" role="group" aria-label="画布缩放">`
      + `<button type="button" data-zoom="out" title="缩小">−</button>`
      + `<button type="button" data-zoom="fit" title="适配画布">适配</button>`
      + `<button type="button" data-zoom="in" title="放大">+</button>`
      + `</div>`
      + `<button type="button" class="ops-btn subtle" data-clear-hi="1">清除高亮</button>`;
  }

  // 事件绑定（全部委托在固定容器上，不随重绘叠加）
  bar.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const fBtn = t.closest('[data-filter]');
    if (fBtn && cb.onFilterChange) {
      cb.onFilterChange(fBtn.getAttribute('data-filter'));
      return;
    }
    const gBtn = t.closest('[data-gran]');
    if (gBtn && cb.onGranularityChange) {
      cb.onGranularityChange(gBtn.getAttribute('data-gran'));
      return;
    }
    const zBtn = t.closest('[data-zoom]');
    if (zBtn) {
      const act = zBtn.getAttribute('data-zoom');
      if (act === 'in') zoomBy(0.82);
      else if (act === 'out') zoomBy(1.22);
      else resetViewBox();
      return;
    }
    if (t.closest('[data-clear-hi]') && cb.onClearSelection) {
      hoveredId = null;
      cb.onClearSelection();
    }
  });

  svg.addEventListener('mouseover', (ev) => {
    const n = ev.target && ev.target.closest ? ev.target.closest('.ops-node') : null;
    const nid = n ? n.getAttribute('data-node-id') : null;
    if (nid !== hoveredId) {
      hoveredId = nid;
      syncHighlight();
    }
  });

  svg.addEventListener('mouseleave', () => {
    if (hoveredId !== null) {
      hoveredId = null;
      syncHighlight();
    }
  });

  svg.addEventListener('click', (ev) => {
    if (panState && panState.moved) return;
    const n = ev.target && ev.target.closest ? ev.target.closest('.ops-node') : null;
    if (n) {
      const nid = n.getAttribute('data-node-id');
      if (nid && cb.onSelectNode) cb.onSelectNode(nid);
    } else if (cb.onClearSelection) {
      cb.onClearSelection();
    }
  });

  svg.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    const n = ev.target && ev.target.closest ? ev.target.closest('.ops-node') : null;
    if (!n) return;
    ev.preventDefault();
    const nid = n.getAttribute('data-node-id');
    if (nid && cb.onSelectNode) cb.onSelectNode(nid);
  });

  // 拖拽平移（Pointer Events）
  viewport.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0) return;
    if (ev.target && ev.target.closest && ev.target.closest('.ops-node')) return;
    panState = {
      id: ev.pointerId,
      startX: ev.clientX,
      startY: ev.clientY,
      origX: vb.x,
      origY: vb.y,
      moved: false,
    };
    viewport.classList.add('is-panning');
    try { viewport.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
  });

  viewport.addEventListener('pointermove', (ev) => {
    if (!panState || ev.pointerId !== panState.id) return;
    const dx = ev.clientX - panState.startX;
    const dy = ev.clientY - panState.startY;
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
    if (wasMoved) {
      // 阻止拖拽释放后的误点空白清除选中
      setTimeout(() => { panState = null; }, 0);
    }
  };
  viewport.addEventListener('pointerup', endPan);
  viewport.addEventListener('pointercancel', endPan);

  // Ctrl + 滚轮缩放（普通滚轮留给外壳 .stage 纵向滚动）
  viewport.addEventListener('wheel', (ev) => {
    if (!ev.ctrlKey) return;
    ev.preventDefault();
    const rect = viewport.getBoundingClientRect();
    const rx = rect.width ? (ev.clientX - rect.left) / rect.width : 0.5;
    const ry = rect.height ? (ev.clientY - rect.top) / rect.height : 0.5;
    zoomBy(ev.deltaY > 0 ? 1.12 : 0.89, rx, ry);
  }, { passive: false });

  return {
    el: shell,
    update({ layout, selectedId, incidentHighlight, filterMode, granularity, abnormalCount }) {
      const sizeChanged = !curLayout || curLayout.width !== layout.width || curLayout.height !== layout.height;
      curLayout = layout;
      curSelectedId = selectedId || null;
      curIncident = incidentHighlight || null;

      renderToolbar(filterMode || 'all', granularity || 'hubs', abnormalCount || 0);

      if (!layout.nodes.length) {
        svg.innerHTML = `<g><text class="ops-lane-sub" x="50%" y="50%" text-anchor="middle">当前筛选条件下暂无匹配节点，可切换「全部现役」查看完整关系图。</text></g>`;
        vb.x = 0; vb.y = 0; vb.w = 820; vb.h = 160; vb.baseW = 820; vb.baseH = 160;
        applyViewBox();
        return;
      }

      svg.innerHTML =
        markerDefs(layout.nodes)
        + '<g class="ops-lanes-layer">' + layout.lanes.map(renderLaneSvg).join('') + '</g>'
        + '<g class="ops-edges-layer">' + layout.edges.map((e) => renderEdgeSvg(e, layout.width, layout.height)).join('') + '</g>'
        + '<g class="ops-nodes-layer">' + layout.nodes.map((n, i) => renderNodeSvg(n, i, n.id === curSelectedId)).join('') + '</g>';

      if (sizeChanged) resetViewBox();
      else applyViewBox();
      if (lastBeats) applyBeatTexts(lastBeats);
      syncHighlight();
    },
    applyPulseBeats(beats, changedIds) {
      lastBeats = beats || null;
      applyBeatTexts(beats);
      triggerBeatRipples(changedIds);
    },
    setSelection(selectedId, incidentHighlight) {
      curSelectedId = selectedId || null;
      curIncident = incidentHighlight || null;
      syncHighlight();
    },
    focusNode(nodeId) {
      if (!curLayout || !curLayout.nodeMap.has(nodeId)) return;
      const n = curLayout.nodeMap.get(nodeId);
      // 若处于放大状态则把视角平移至该节点居中
      if (vb.w < vb.baseW * 0.98) {
        vb.x = n.cx - vb.w / 2;
        vb.y = n.cy - vb.h / 2;
        applyViewBox();
      }
      syncHighlight();
    },
    destroy() {
      clearBeatTimers();
      panState = null;
      curLayout = null;
      lastBeats = null;
    },
  };
}
