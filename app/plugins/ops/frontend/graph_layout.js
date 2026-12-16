// 后台动态关系图 · 纯函数布局与双向 BFS 因果遍历（零 DOM 依赖）。
import { SAFE_MAINTENANCE_TASKS, isDaemonIdleAfterHours, isRedlineTask } from './pulse.js';

export const DEFAULT_LANES = [
  { id: 'entry', title: '启动与守护', subtitle: '开机拉起 · 看门狗 · 定时班次' },
  { id: 'runtime', title: '后台常驻与任务', subtitle: '盘中实时 · 盘后主链 · 服务进程' },
  { id: 'data', title: '数据域与核心总线', subtitle: '产物聚合域 · 行情 / 通知 / 预热' },
  { id: 'plugins', title: '作战面板页面', subtitle: 'panel-v2 现役插件' },
];

export const FILTER_MODES = [
  { id: 'all', label: '全部现役' },
  { id: 'abnormal', label: '仅看异常' },
  { id: 'intraday', label: '盘中实时链' },
  { id: 'postclose', label: '盘后数据链' },
  { id: 'guard', label: '守护自愈链' },
];

const _HEALTH_MAP = {
  error: 'error', fail: 'error', down: 'error', stale: 'error', bad: 'error',
  running: 'running', run: 'running', warn: 'warn', degraded: 'warn', pending: 'warn',
  ok: 'ok', healthy: 'ok', fresh: 'ok', alive: 'ok',
};
const _STATE_HEALTH = { '新鲜': 'ok', '陈旧': 'error', '待更新': 'warn' };
const _TAG_SETS = {
  intraday: new Set(['intraday', 'realtime', 'live', '盘中']),
  postclose: new Set(['postclose', 'data', 'daily', 'weekly', '盘后']),
  guard: new Set(['guard', 'watchdog', 'startup', 'keepalive', '守护']),
};
const HEALTH_PRIORITY = { error: 0, warn: 1, running: 2, ok: 3, idle: 4 };

export function normalizeHealth(health) {
  return _HEALTH_MAP[String(health || '').toLowerCase()] || 'idle';
}

export function isAbnormalNode(node) {
  const h = normalizeHealth(node && node.health);
  return h === 'error' || h === 'warn';
}

const edgeIdOf = (e, idx) => (e && e.id) || `${e.from}->${e.to}:${e.rel || idx}`;

export function collectCausalChain(nodeId, nodes, edges) {
  const nodeMap = new Map((nodes || []).filter((n) => n && n.id).map((n) => [n.id, n]));
  const upstream = new Set(), downstream = new Set(), nodeIds = new Set(), edgeIds = new Set();
  if (!nodeId || !nodeMap.has(nodeId)) return { upstream, downstream, nodeIds, edgeIds };
  nodeIds.add(nodeId);

  const outAdj = new Map(), inAdj = new Map();
  (edges || []).forEach((e, idx) => {
    if (!e || !nodeMap.has(e.from) || !nodeMap.has(e.to)) return;
    const item = { edge: e, eid: edgeIdOf(e, idx) };
    if (!outAdj.has(e.from)) outAdj.set(e.from, []);
    outAdj.get(e.from).push(item);
    if (!inAdj.has(e.to)) inAdj.set(e.to, []);
    inAdj.get(e.to).push(item);
  });

  const walk = (adj, pick, target) => {
    const q = [nodeId], vis = new Set([nodeId]);
    while (q.length) {
      for (const { edge, eid } of adj.get(q.shift()) || []) {
        edgeIds.add(eid);
        const nxt = edge[pick];
        if (!vis.has(nxt)) { vis.add(nxt); target.add(nxt); nodeIds.add(nxt); q.push(nxt); }
      }
    }
  };
  walk(inAdj, 'from', upstream);
  walk(outAdj, 'to', downstream);
  return { upstream, downstream, nodeIds, edgeIds };
}

export function collectIncidentChain(incident, nodes, edges) {
  const nodeIds = new Set(), edgeIds = new Set();
  if (!incident) return { rootId: null, nodeIds, edgeIds };
  const rootId = incident.root_node_id || null;
  if (rootId) nodeIds.add(rootId);
  for (const id of incident.affected_node_ids || []) if (id) nodeIds.add(id);
  (edges || []).forEach((e, idx) => {
    if (e && nodeIds.has(e.from) && nodeIds.has(e.to)) edgeIds.add(edgeIdOf(e, idx));
  });
  return { rootId, nodeIds, edgeIds };
}

export function expandHubArtifacts(rawNodes, rawEdges, granularity) {
  const nodes = (rawNodes || []).slice(), edges = (rawEdges || []).slice();
  if (granularity !== 'artifacts') return { nodes, edges };
  const existingIds = new Set(nodes.map((n) => n.id));
  const extraNodes = [], extraEdges = [];

  for (const n of nodes) {
    if (!n || !String(n.id || '').startsWith('hub:')) continue;
    for (const ch of (n.metrics && Array.isArray(n.metrics.children)) ? n.metrics.children : []) {
      if (!ch || !ch.key) continue;
      const cid = `artifact:${ch.key}`;
      if (existingIds.has(cid)) continue;
      existingIds.add(cid);
      const st = String(ch.state || '未知');
      const health = _STATE_HEALTH[st] || 'idle';
      extraNodes.push({
        id: cid, lane: 'data', kind: 'artifact', group: n.title || n.id,
        title: ch.label || ch.key, subtitle: ch.latest ? `数据日 ${ch.latest}` : (ch.cadence || '产物'),
        health, status_text: st, redline: false, can_run: false,
        tags: Array.isArray(n.tags) ? n.tags.slice() : ['postclose', 'data'],
        impact_if_down: ch.tier === 'critical' ? '核心产物陈旧会导致下游作战页面降级。' : '辅助产物滞后会影响对应看板指标。',
        recovery_hint: n.recovery_hint || '检查对应采集任务或盘后主链日志。',
        metrics: { parent_hub: n.id, key: ch.key, latest: ch.latest || null, tier: ch.tier || 'normal',
                   cadence: ch.cadence || 'daily', source: ch.source || '' },
      });
      extraEdges.push({
        id: `exp:${n.id}->${cid}`, from: n.id, to: cid, rel: 'produces',
        label: ch.tier === 'critical' ? '核心产物' : '产物', health,
        animated: health === 'error' || health === 'warn',
        tags: Array.isArray(n.tags) ? n.tags.slice() : ['data'],
      });
    }
  }
  return { nodes: nodes.concat(extraNodes), edges: edges.concat(extraEdges) };
}

function matchesTagMode(item, mode) {
  const set = _TAG_SETS[mode];
  if (!set) return true;
  const tags = Array.isArray(item && item.tags) ? item.tags : [];
  return tags.some((t) => set.has(String(t).toLowerCase()));
}

export function filterGraph(rawNodes, rawEdges, filterMode) {
  const allNodes = (rawNodes || []).filter((n) => n && n.id && n.health !== 'retired');
  const allIds = new Set(allNodes.map((n) => n.id));
  const allEdges = (rawEdges || []).filter((e) => e && allIds.has(e.from) && allIds.has(e.to));
  if (!filterMode || filterMode === 'all') return { nodes: allNodes, edges: allEdges };

  const keepIds = new Set();
  if (filterMode === 'abnormal') {
    for (const s of allNodes.filter(isAbnormalNode)) {
      for (const id of collectCausalChain(s.id, allNodes, allEdges).nodeIds) keepIds.add(id);
    }
  } else {
    for (const n of allNodes) if (matchesTagMode(n, filterMode)) keepIds.add(n.id);
    for (const e of allEdges) if (matchesTagMode(e, filterMode)) { keepIds.add(e.from); keepIds.add(e.to); }
    const seeds = new Set(keepIds);
    for (const e of allEdges) {
      if (filterMode === 'guard' && (e.rel === 'guards' || e.rel === 'triggers')) { keepIds.add(e.from); keepIds.add(e.to); }
      else if (seeds.has(e.from) && e.rel === 'consumes') keepIds.add(e.to);
    }
  }
  return {
    nodes: allNodes.filter((n) => keepIds.has(n.id)),
    edges: allEdges.filter((e) => keepIds.has(e.from) && keepIds.has(e.to)),
  };
}

function buildMetricHint(node) {
  const m = node.metrics || {};
  if (node.subtitle && String(node.subtitle).trim()) return String(node.subtitle).trim();
  if (m.pid != null) return `PID ${m.pid}` + (m.signal ? ` · ${m.signal}` : '');
  if (m.port != null) return `:${m.port}` + (m.signal ? ` · ${m.signal}` : '');
  if (m.load_ms != null) return `${m.load_ms}ms` + (m.version ? ` · v${m.version}` : '');
  if (m.total != null && m.fresh != null) return `新鲜 ${m.fresh}/${m.total}` + (m.stale ? ` · 滞后 ${m.stale}` : '');
  if (m.last_run) return String(m.last_run);
  if (m.latest) return `数据日 ${m.latest}`;
  return node.group || node.kind || '';
}

const charVisualUnits = (ch) => (ch.charCodeAt(0) > 0x2e7f ? 2 : 1);

function truncateByVisualWidth(text, maxUnits) {
  const s = String(text || '');
  let used = 0, out = '';
  for (let i = 0; i < s.length; i++) {
    const u = charVisualUnits(s[i]);
    if (used + u > maxUnits) return out.length ? out.slice(0, Math.max(1, out.length - 1)) + '…' : '…';
    used += u;
    out += s[i];
  }
  return s;
}

export function computeSwimlaneLayout(rawNodes, rawEdges, rawLanes, opts = {}) {
  const lanesDef = (Array.isArray(rawLanes) && rawLanes.length ? rawLanes : DEFAULT_LANES).map((l) => ({
    id: l.id, title: l.title || l.id, subtitle: l.subtitle || '',
  }));
  const laneOrder = lanesDef.map((l) => l.id);
  const {
    padX = 24, padY = 18, laneGap = 54, lanePadX = 12, laneHeadH = 46, lanePadBottom = 16,
    nodeW = 204, nodeH = 54, subColGap = 12, rowGap = 10, maxPerSubCol = 9,
  } = opts;

  const byLane = new Map(laneOrder.map((id) => [id, []]));
  for (const n of rawNodes || []) {
    if (n && n.id) byLane.get(byLane.has(n.lane) ? n.lane : laneOrder[1] || laneOrder[0]).push(n);
  }
  for (const arr of byLane.values()) {
    arr.sort((a, b) => {
      const ha = HEALTH_PRIORITY[normalizeHealth(a.health)] ?? 3;
      const hb = HEALTH_PRIORITY[normalizeHealth(b.health)] ?? 3;
      if (ha !== hb && (ha <= 1 || hb <= 1)) return ha - hb;
      const ga = String(a.group || ''), gb = String(b.group || '');
      return ga !== gb ? ga.localeCompare(gb, 'zh-CN') : String(a.title || a.id).localeCompare(String(b.title || b.id), 'zh-CN');
    });
  }

  let cursorX = padX, maxLaneH = 260;
  const laneBoxes = [], placedNodes = [], nodeMap = new Map();
  lanesDef.forEach((def, li) => {
    const items = byLane.get(def.id) || [];
    const subCols = items.length > maxPerSubCol ? 2 : 1;
    const rows = Math.max(1, Math.ceil(items.length / subCols));
    const laneW = lanePadX * 2 + subCols * nodeW + (subCols - 1) * subColGap;
    const laneH = laneHeadH + rows * nodeH + Math.max(0, rows - 1) * rowGap + lanePadBottom;
    if (laneH > maxLaneH) maxLaneH = laneH;
    laneBoxes.push({ id: def.id, index: li, title: def.title, subtitle: def.subtitle, count: items.length,
                     x: cursorX, y: padY, w: laneW, h: laneH, subCols });
    items.forEach((n, idx) => {
      const col = subCols === 1 ? 0 : idx % subCols;
      const row = subCols === 1 ? idx : Math.floor(idx / subCols);
      const x = cursorX + lanePadX + col * (nodeW + subColGap);
      const y = padY + laneHeadH + row * (nodeH + rowGap);
      const health = normalizeHealth(n.health);
      const displayStatus = truncateByVisualWidth(n.status_text || n.status || health, 8);
      const statusUnits = Array.from(displayStatus).reduce((acc, ch) => acc + charVisualUnits(ch), 0);
      const placed = {
        ...n, health, laneIndex: li, x, y, w: nodeW, h: nodeH, cx: x + nodeW / 2, cy: y + nodeH / 2,
        displayTitle: truncateByVisualWidth(n.title || n.name || n.id, Math.max(12, 22 - Math.max(0, statusUnits - 4))),
        displaySub: truncateByVisualWidth(buildMetricHint(n), n.redline ? 20 : 27),
        displayStatus,
      };
      placedNodes.push(placed);
      nodeMap.set(n.id, placed);
    });
    cursorX += laneW + laneGap;
  });
  for (const lb of laneBoxes) lb.h = maxLaneH;

  const placedEdges = [];
  (rawEdges || []).forEach((e, idx) => {
    const src = e && nodeMap.get(e.from), dst = e && nodeMap.get(e.to);
    if (!src || !dst) return;
    const health = normalizeHealth(e.health || src.health);
    let path = '', mx = 0, my = (src.cy + dst.cy) / 2;
    if (src.laneIndex === dst.laneIndex) {
      if (Math.abs(src.x - dst.x) < 10) {
        const isR = src.laneIndex === lanesDef.length - 1, dir = isR ? -1 : 1;
        const bow = Math.min(36, Math.max(18, Math.abs(dst.cy - src.cy) * 0.22));
        const sx = isR ? src.x : src.x + src.w, tx = isR ? dst.x : dst.x + dst.w;
        path = `M ${sx} ${src.cy} C ${sx + dir * bow} ${src.cy}, ${tx + dir * bow} ${dst.cy}, ${tx} ${dst.cy}`;
        mx = sx + dir * bow * 0.72;
      } else {
        const sx = src.x < dst.x ? src.x + src.w : src.x, tx = src.x < dst.x ? dst.x : dst.x + dst.w;
        mx = (sx + tx) / 2;
        path = `M ${sx} ${src.cy} C ${mx} ${src.cy}, ${mx} ${dst.cy}, ${tx} ${dst.cy}`;
      }
    } else if (src.laneIndex < dst.laneIndex) {
      const sx = src.x + src.w, tx = dst.x, dx = Math.max(32, (tx - sx) * 0.45);
      path = `M ${sx} ${src.cy} C ${sx + dx} ${src.cy}, ${tx - dx} ${dst.cy}, ${tx} ${dst.cy}`;
      mx = (sx + tx) / 2;
    } else {
      const sx = src.x, tx = dst.x + dst.w, dx = Math.max(32, Math.abs(sx - tx) * 0.45);
      path = `M ${sx} ${src.cy} C ${sx - dx} ${src.cy}, ${tx + dx} ${dst.cy}, ${tx} ${dst.cy}`;
      mx = (sx + tx) / 2; my -= 10;
    }
    placedEdges.push({
      ...e, id: edgeIdOf(e, idx), health,
      animated: e.animated !== undefined ? Boolean(e.animated) : health !== 'idle',
      path, mx, my, label: e.label || '',
    });
  });
  return { width: Math.max(820, cursorX - laneGap + padX), height: maxLaneH + padY * 2,
           lanes: laneBoxes, nodes: placedNodes, edges: placedEdges, nodeMap };
}

export function synthesizeTopologyFromOps(opsDoc) {
  const d = opsDoc || {}, meta = d.meta || {};
  const tasks = (Array.isArray(d.tasks) ? d.tasks : []).filter((x) => x.active !== false);
  const daemons = (Array.isArray(d.daemons) ? d.daemons : []).filter((x) => x.active !== false);
  const fresh = Array.isArray(d.freshness) ? d.freshness
    : (d.freshness && typeof d.freshness === 'object'
      ? Object.entries(d.freshness).map(([k, v]) => Object.assign({
          key: k, label: (v && v.label) || k, state: (v && v.state) || (v && v.exists ? '新鲜' : '未知'),
          latest: (v && (v.latest || v.mtime)) || null,
        }, v || {}))
      : []);
  const manual = Object.assign({}, SAFE_MAINTENANCE_TASKS, (meta.manual && meta.manual.enabled) || {});
  const nodes = [];
  let daemonsOk = 0, daemonsDown = 0, daemonsIdle = 0;

  for (const x of daemons) {
    const isGuard = /guard|watch|keepalive/i.test(`${x.name || ''} ${x.group || ''}`);
    const isIdle = isDaemonIdleAfterHours(x, meta);
    const health = x.status === '活' ? 'ok' : (isIdle ? 'idle' : (['停', '已停', 'DOWN'].includes(x.status) ? 'error' : 'idle'));
    if (health === 'ok') daemonsOk += 1; else if (health === 'error') daemonsDown += 1; else if (health === 'idle') daemonsIdle += 1;
    nodes.push({
      id: x.id || `daemon:${x.name}`, lane: isGuard ? 'entry' : 'runtime', kind: 'daemon',
      group: x.group || '常驻进程', title: x.title || x.name, name: x.name,
      subtitle: x.pid != null ? `PID ${x.pid}` : (x.signal || ''), health,
      status_text: isIdle ? '休市待机' : (x.status || '未知'), redline: Boolean(x.redline), can_run: false,
      tags: isGuard ? ['guard'] : ['intraday'], impact_if_down: x.impact_if_down || '',
      recovery_hint: x.recovery_hint || '',
      metrics: { pid: x.pid, signal: x.signal, watchdog: x.watchdog, port: x.port, log_path: x.log_path },
    });
  }
  const tHealthMap = { '成功': 'ok', '运行中': 'running', '失败': 'error', '未跑': 'warn' };
  for (const x of tasks) {
    const isGuard = /guard|watch|keepalive/i.test(String(x.name || ''));
    const red = isRedlineTask(x), canRun = !red && Object.prototype.hasOwnProperty.call(manual, x.name);
    nodes.push({
      id: x.id || `task:${x.name}`, lane: isGuard ? 'entry' : 'runtime', kind: 'task',
      group: x.group || '计划任务', title: x.title || x.name, name: x.name, subtitle: x.last_run || '',
      health: tHealthMap[x.status] || 'idle', status_text: x.status || '未知', redline: red,
      can_run: canRun, run_key: canRun ? x.name : null, tags: isGuard ? ['guard'] : ['postclose'],
      impact_if_down: x.impact_if_down || '', recovery_hint: x.recovery_hint || '',
      metrics: { last_run: x.last_run, last_result: x.last_result, next_run: x.next_run, schedule: x.schedule, log_path: x.log_path },
    });
  }
  for (const x of fresh) {
    nodes.push({
      id: `artifact:${x.key || x.label}`, lane: 'data', kind: 'artifact', group: '数据新鲜度',
      title: x.label || x.key, subtitle: x.latest ? `数据日 ${x.latest}` : '',
      health: _STATE_HEALTH[x.state] || 'idle', status_text: x.state || '未知',
      redline: false, can_run: false, tags: ['postclose', 'data'],
      metrics: { latest: x.latest, source: x.source, cadence: x.cadence },
    });
  }
  const s = d.summary || {};
  const tTot = s.tasks_total ?? tasks.length, fTot = s.fresh_total ?? fresh.length;
  return {
    ok: true, _fallback: true, meta: Object.assign({}, meta, { manual_enabled: manual }),
    summary: {
      plugins_total: 0, plugins_ok: 0, plugins_degraded: 0, plugins_error: 0, plugins_disabled: 0,
      tasks_total: tTot, tasks_ok: Math.max(0, tTot - (s.tasks_fail || 0)), tasks_running: s.tasks_running || 0,
      tasks_fail: s.tasks_fail || 0, tasks_retired: s.tasks_retired || 0,
      daemons_total: s.daemons_total ?? daemons.length, daemons_ok: daemonsOk, daemons_down: daemonsDown,
      daemons_idle: daemonsIdle, daemons_retired: s.daemons_retired || 0,
      artifacts_total: fTot, artifacts_fresh: Math.max(0, fTot - (s.fresh_stale || 0)),
      artifacts_stale: s.fresh_stale || 0, incidents_count: (s.tasks_fail || 0) + daemonsDown + (s.fresh_stale || 0),
    },
    lanes: DEFAULT_LANES, nodes, edges: [], incidents: [], ops: d,
  };
}
