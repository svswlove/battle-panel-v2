// 后台动态关系图 · 纯函数布局与双向 BFS 因果遍历（零 DOM 依赖，支持 Node 直接单测）。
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

export function normalizeHealth(health) {
  const h = String(health || '').toLowerCase();
  if (h === 'error' || h === 'fail' || h === 'down' || h === 'stale' || h === 'bad') return 'error';
  if (h === 'running' || h === 'run') return 'running';
  if (h === 'warn' || h === 'degraded' || h === 'pending') return 'warn';
  if (h === 'ok' || h === 'healthy' || h === 'fresh' || h === 'alive') return 'ok';
  return 'idle';
}

export function isAbnormalNode(node) {
  const h = normalizeHealth(node && node.health);
  return h === 'error' || h === 'warn';
}

function edgeIdOf(e, idx) {
  return (e && e.id) || `${e.from}->${e.to}:${e.rel || idx}`;
}

/**
 * 双向 BFS：给定选中/悬停节点，收集全部上游来源节点、下游波及节点以及关联边。
 */
export function collectCausalChain(nodeId, nodes, edges) {
  const nodeMap = new Map();
  for (const n of nodes || []) {
    if (n && n.id) nodeMap.set(n.id, n);
  }
  const upstream = new Set();
  const downstream = new Set();
  const nodeIds = new Set();
  const edgeIds = new Set();
  if (!nodeId || !nodeMap.has(nodeId)) {
    return { upstream, downstream, nodeIds, edgeIds };
  }
  nodeIds.add(nodeId);

  const outAdj = new Map();
  const inAdj = new Map();
  (edges || []).forEach((e, idx) => {
    if (!e || !e.from || !e.to) return;
    if (!nodeMap.has(e.from) || !nodeMap.has(e.to)) return;
    const eid = edgeIdOf(e, idx);
    const item = { edge: e, eid };
    if (!outAdj.has(e.from)) outAdj.set(e.from, []);
    outAdj.get(e.from).push(item);
    if (!inAdj.has(e.to)) inAdj.set(e.to, []);
    inAdj.get(e.to).push(item);
  });

  // 上游 BFS（逆向）
  const upQ = [nodeId];
  const upVisited = new Set([nodeId]);
  while (upQ.length) {
    const cur = upQ.shift();
    for (const { edge, eid } of inAdj.get(cur) || []) {
      edgeIds.add(eid);
      if (!upVisited.has(edge.from)) {
        upVisited.add(edge.from);
        upstream.add(edge.from);
        nodeIds.add(edge.from);
        upQ.push(edge.from);
      }
    }
  }

  // 下游 BFS（正向）
  const dnQ = [nodeId];
  const dnVisited = new Set([nodeId]);
  while (dnQ.length) {
    const cur = dnQ.shift();
    for (const { edge, eid } of outAdj.get(cur) || []) {
      edgeIds.add(eid);
      if (!dnVisited.has(edge.to)) {
        dnVisited.add(edge.to);
        downstream.add(edge.to);
        nodeIds.add(edge.to);
        dnQ.push(edge.to);
      }
    }
  }

  return { upstream, downstream, nodeIds, edgeIds };
}

/**
 * 为故障波及条构建高亮集合（根因 + 所有 affected_node_ids + 连接它们的边）。
 */
export function collectIncidentChain(incident, nodes, edges) {
  const nodeIds = new Set();
  const edgeIds = new Set();
  if (!incident) return { rootId: null, nodeIds, edgeIds };
  const rootId = incident.root_node_id || null;
  if (rootId) nodeIds.add(rootId);
  for (const id of incident.affected_node_ids || []) {
    if (id) nodeIds.add(id);
  }
  (edges || []).forEach((e, idx) => {
    if (e && nodeIds.has(e.from) && nodeIds.has(e.to)) {
      edgeIds.add(edgeIdOf(e, idx));
    }
  });
  return { rootId, nodeIds, edgeIds };
}

/**
 * 数据粒度切换：当 mode === 'artifacts' 时，将 hub:* 节点的 metrics.children 展开为子产物节点。
 */
export function expandHubArtifacts(rawNodes, rawEdges, granularity) {
  const nodes = (rawNodes || []).slice();
  const edges = (rawEdges || []).slice();
  if (granularity !== 'artifacts') {
    return { nodes, edges };
  }
  const existingIds = new Set(nodes.map((n) => n.id));
  const extraNodes = [];
  const extraEdges = [];

  for (const n of nodes) {
    if (!n || !String(n.id || '').startsWith('hub:')) continue;
    const children = (n.metrics && Array.isArray(n.metrics.children)) ? n.metrics.children : [];
    for (const ch of children) {
      if (!ch || !ch.key) continue;
      const cid = `artifact:${ch.key}`;
      if (existingIds.has(cid)) continue;
      existingIds.add(cid);
      const st = String(ch.state || '未知');
      const health = st === '新鲜' ? 'ok' : (st === '陈旧' ? 'error' : (st === '待更新' ? 'warn' : 'idle'));
      extraNodes.push({
        id: cid,
        lane: 'data',
        kind: 'artifact',
        group: n.title || n.id,
        title: ch.label || ch.key,
        subtitle: ch.latest ? `数据日 ${ch.latest}` : (ch.cadence || '产物'),
        health,
        status_text: st,
        redline: false,
        can_run: false,
        tags: Array.isArray(n.tags) ? n.tags.slice() : ['postclose', 'data'],
        impact_if_down: ch.tier === 'critical' ? '核心产物陈旧会导致下游作战页面降级。' : '辅助产物滞后会影响对应看板指标。',
        recovery_hint: n.recovery_hint || '检查对应采集任务或盘后主链日志。',
        metrics: {
          parent_hub: n.id,
          key: ch.key,
          latest: ch.latest || null,
          tier: ch.tier || 'normal',
          cadence: ch.cadence || 'daily',
          source: ch.source || '',
        },
      });
      extraEdges.push({
        id: `exp:${n.id}->${cid}`,
        from: n.id,
        to: cid,
        rel: 'produces',
        label: ch.tier === 'critical' ? '核心产物' : '产物',
        health,
        animated: health === 'error' || health === 'warn',
        tags: Array.isArray(n.tags) ? n.tags.slice() : ['data'],
      });
    }
  }

  return { nodes: nodes.concat(extraNodes), edges: edges.concat(extraEdges) };
}

function matchesTagMode(item, mode) {
  const tags = Array.isArray(item && item.tags) ? item.tags.map((t) => String(t).toLowerCase()) : [];
  if (mode === 'intraday') {
    return tags.some((t) => t === 'intraday' || t === 'realtime' || t === 'live' || t === '盘中');
  }
  if (mode === 'postclose') {
    return tags.some((t) => t === 'postclose' || t === 'data' || t === 'daily' || t === 'weekly' || t === '盘后');
  }
  if (mode === 'guard') {
    return tags.some((t) => t === 'guard' || t === 'watchdog' || t === 'startup' || t === 'keepalive' || t === '守护');
  }
  return true;
}

/**
 * 按筛选模式过滤节点和边。
 * - all：全部现役节点与边
 * - abnormal：全部异常节点及其上下游因果链
 * - intraday / postclose / guard：匹配 tag 的节点（及关联的 1-hop 边）
 */
export function filterGraph(rawNodes, rawEdges, filterMode) {
  const allNodes = (rawNodes || []).filter((n) => n && n.id && n.health !== 'retired');
  const allIds = new Set(allNodes.map((n) => n.id));
  const allEdges = (rawEdges || []).filter((e) => e && allIds.has(e.from) && allIds.has(e.to));

  if (!filterMode || filterMode === 'all') {
    return { nodes: allNodes, edges: allEdges };
  }

  const keepIds = new Set();
  if (filterMode === 'abnormal') {
    const seeds = allNodes.filter(isAbnormalNode);
    for (const s of seeds) {
      const chain = collectCausalChain(s.id, allNodes, allEdges);
      for (const id of chain.nodeIds) keepIds.add(id);
    }
  } else {
    for (const n of allNodes) {
      if (matchesTagMode(n, filterMode)) keepIds.add(n.id);
    }
    for (const e of allEdges) {
      if (matchesTagMode(e, filterMode)) {
        keepIds.add(e.from);
        keepIds.add(e.to);
      }
    }
    // 对匹配到的守护/盘中/盘后节点，把直接相连的边两端补齐，避免断链
    const seedSnapshot = Array.from(keepIds);
    for (const e of allEdges) {
      if (filterMode === 'guard' && (e.rel === 'guards' || e.rel === 'triggers')) {
        keepIds.add(e.from);
        keepIds.add(e.to);
      } else if (seedSnapshot.includes(e.from) && e.rel === 'consumes') {
        keepIds.add(e.to);
      }
    }
  }

  const nodes = allNodes.filter((n) => keepIds.has(n.id));
  const edges = allEdges.filter((e) => keepIds.has(e.from) && keepIds.has(e.to));
  return { nodes, edges };
}

function buildMetricHint(node) {
  const m = node.metrics || {};
  if (node.subtitle && String(node.subtitle).trim()) return String(node.subtitle).trim();
  if (m.pid != null) return `PID ${m.pid}` + (m.signal ? ` · ${m.signal}` : '');
  if (m.port != null) return `:${m.port}` + (m.signal ? ` · ${m.signal}` : '');
  if (m.load_ms != null) return `${m.load_ms}ms` + (m.version ? ` · v${m.version}` : '');
  if (m.total != null && m.fresh != null) {
    return `新鲜 ${m.fresh}/${m.total}` + (m.stale ? ` · 滞后 ${m.stale}` : '');
  }
  if (m.last_run) return String(m.last_run);
  if (m.latest) return `数据日 ${m.latest}`;
  return node.group || node.kind || '';
}

function charVisualUnits(ch) {
  const code = ch.charCodeAt(0);
  // 全角 / CJK 字符按 2 单位计，ASCII 按 1 单位计
  return code > 0x2e7f ? 2 : 1;
}

function truncateByVisualWidth(text, maxUnits) {
  const s = String(text || '');
  let used = 0;
  let out = '';
  for (let i = 0; i < s.length; i++) {
    const u = charVisualUnits(s[i]);
    if (used + u > maxUnits) {
      return out.length ? out.slice(0, Math.max(1, out.length - 1)) + '…' : '…';
    }
    used += u;
    out += s[i];
  }
  return s;
}

const HEALTH_PRIORITY = { error: 0, warn: 1, running: 2, ok: 3, idle: 4 };

/**
 * 纯函数四泳道布局：
 * - 从左到右排列 4 条泳道（entry -> runtime -> data -> plugins）
 * - 泳道内按组排列、异常优先展示；当某泳道节点数 > maxPerSubCol 时自动分为 2 列以保持紧凑高度
 * - 返回绝对坐标、零重叠节点盒子与平滑贝塞尔曲线路径
 */
export function computeSwimlaneLayout(rawNodes, rawEdges, rawLanes, opts = {}) {
  const lanesDef = (Array.isArray(rawLanes) && rawLanes.length ? rawLanes : DEFAULT_LANES).map((l) => ({
    id: l.id,
    title: l.title || l.id,
    subtitle: l.subtitle || '',
  }));
  const laneOrder = lanesDef.map((l) => l.id);
  const padX = opts.padX ?? 24;
  const padY = opts.padY ?? 18;
  const laneGap = opts.laneGap ?? 54;
  const lanePadX = opts.lanePadX ?? 12;
  const laneHeadH = opts.laneHeadH ?? 46;
  const lanePadBottom = opts.lanePadBottom ?? 16;
  const nodeW = opts.nodeW ?? 204;
  const nodeH = opts.nodeH ?? 54;
  const subColGap = opts.subColGap ?? 12;
  const rowGap = opts.rowGap ?? 10;
  const maxPerSubCol = opts.maxPerSubCol ?? 9;

  // 按泳道分组
  const byLane = new Map();
  for (const id of laneOrder) byLane.set(id, []);
  for (const n of rawNodes || []) {
    if (!n || !n.id) continue;
    const lid = byLane.has(n.lane) ? n.lane : laneOrder[1] || laneOrder[0];
    byLane.get(lid).push(n);
  }

  // 每泳道内排序：同 group 靠在一起，异常节点优先浮在靠前位置
  for (const lid of laneOrder) {
    const arr = byLane.get(lid);
    arr.sort((a, b) => {
      const ha = HEALTH_PRIORITY[normalizeHealth(a.health)] ?? 3;
      const hb = HEALTH_PRIORITY[normalizeHealth(b.health)] ?? 3;
      if (ha !== hb && (ha <= 1 || hb <= 1)) return ha - hb;
      const ga = String(a.group || '');
      const gb = String(b.group || '');
      if (ga !== gb) return ga.localeCompare(gb, 'zh-CN');
      return String(a.title || a.id).localeCompare(String(b.title || b.id), 'zh-CN');
    });
  }

  // 计算每条泳道宽度与高度
  let cursorX = padX;
  let maxLaneH = 260;
  const laneBoxes = [];
  const placedNodes = [];
  const nodeMap = new Map();

  for (let li = 0; li < lanesDef.length; li++) {
    const def = lanesDef[li];
    const items = byLane.get(def.id) || [];
    const subCols = items.length > maxPerSubCol ? 2 : 1;
    const rows = Math.max(1, Math.ceil(items.length / subCols));
    const laneW = lanePadX * 2 + subCols * nodeW + (subCols - 1) * subColGap;
    const laneH = laneHeadH + rows * nodeH + Math.max(0, rows - 1) * rowGap + lanePadBottom;
    if (laneH > maxLaneH) maxLaneH = laneH;

    laneBoxes.push({
      id: def.id,
      index: li,
      title: def.title,
      subtitle: def.subtitle,
      count: items.length,
      x: cursorX,
      y: padY,
      w: laneW,
      h: laneH,
      subCols,
    });

    items.forEach((n, idx) => {
      const col = subCols === 1 ? 0 : (idx % subCols);
      const row = subCols === 1 ? idx : Math.floor(idx / subCols);
      const x = cursorX + lanePadX + col * (nodeW + subColGap);
      const y = padY + laneHeadH + row * (nodeH + rowGap);
      const health = normalizeHealth(n.health);
      const rawTitle = n.title || n.name || n.id;
      const rawSub = buildMetricHint(n);
      const rawStatus = n.status_text || n.status || health;
      const displayStatus = truncateByVisualWidth(rawStatus, 8);
      // 右侧徽章占位动态预留，杜绝标题撞上徽章
      const statusUnits = Array.from(displayStatus).reduce((acc, ch) => acc + charVisualUnits(ch), 0);
      const titleBudget = Math.max(12, 22 - Math.max(0, statusUnits - 4));
      const placed = {
        ...n,
        health,
        laneIndex: li,
        x,
        y,
        w: nodeW,
        h: nodeH,
        cx: x + nodeW / 2,
        cy: y + nodeH / 2,
        displayTitle: truncateByVisualWidth(rawTitle, titleBudget),
        displaySub: truncateByVisualWidth(rawSub, n.redline ? 20 : 27),
        displayStatus,
      };
      placedNodes.push(placed);
      nodeMap.set(n.id, placed);
    });

    cursorX += laneW + laneGap;
  }

  // 统一所有泳道底板高度，视觉整齐
  for (const lb of laneBoxes) {
    lb.h = maxLaneH;
  }

  const width = Math.max(820, cursorX - laneGap + padX);
  const height = maxLaneH + padY * 2;

  // 计算贝塞尔曲线边
  const placedEdges = [];
  (rawEdges || []).forEach((e, idx) => {
    if (!e || !e.from || !e.to) return;
    const src = nodeMap.get(e.from);
    const dst = nodeMap.get(e.to);
    if (!src || !dst) return;
    const eid = edgeIdOf(e, idx);
    const health = normalizeHealth(e.health || (src.health === 'error' ? 'error' : src.health));
    let path = '';
    let mx = 0;
    let my = 0;

    if (src.laneIndex === dst.laneIndex) {
      // 同泳道连线：走外侧弧线；最右侧泳道向左弧，防止超出画布右边界
      const sameCol = Math.abs(src.x - dst.x) < 10;
      const isRightmost = src.laneIndex === lanesDef.length - 1;
      if (sameCol) {
        const bow = Math.min(36, Math.max(18, Math.abs(dst.cy - src.cy) * 0.22));
        const sx = isRightmost ? src.x : src.x + src.w;
        const tx = isRightmost ? dst.x : dst.x + dst.w;
        const dir = isRightmost ? -1 : 1;
        path = `M ${sx} ${src.cy} C ${sx + dir * bow} ${src.cy}, ${tx + dir * bow} ${dst.cy}, ${tx} ${dst.cy}`;
        mx = sx + dir * bow * 0.72;
        my = (src.cy + dst.cy) / 2;
      } else {
        const sx = src.x < dst.x ? src.x + src.w : src.x;
        const tx = src.x < dst.x ? dst.x : dst.x + dst.w;
        const cx1 = (sx + tx) / 2;
        path = `M ${sx} ${src.cy} C ${cx1} ${src.cy}, ${cx1} ${dst.cy}, ${tx} ${dst.cy}`;
        mx = cx1;
        my = (src.cy + dst.cy) / 2;
      }
    } else if (src.laneIndex < dst.laneIndex) {
      // 常规从左向右流
      const sx = src.x + src.w;
      const sy = src.cy;
      const tx = dst.x;
      const ty = dst.cy;
      const dx = Math.max(32, (tx - sx) * 0.45);
      path = `M ${sx} ${sy} C ${sx + dx} ${sy}, ${tx - dx} ${ty}, ${tx} ${ty}`;
      mx = (sx + tx) / 2;
      my = (sy + ty) / 2;
    } else {
      // 反向回指边：从左边缘弧向目标右边缘
      const sx = src.x;
      const sy = src.cy;
      const tx = dst.x + dst.w;
      const ty = dst.cy;
      const dx = Math.max(32, Math.abs(sx - tx) * 0.45);
      path = `M ${sx} ${sy} C ${sx - dx} ${sy}, ${tx + dx} ${ty}, ${tx} ${ty}`;
      mx = (sx + tx) / 2;
      my = (sy + ty) / 2 - 10;
    }

    placedEdges.push({
      ...e,
      id: eid,
      health,
      animated: e.animated !== undefined ? Boolean(e.animated) : (health !== 'idle'),
      path,
      mx,
      my,
      label: e.label || '',
    });
  });

  return { width, height, lanes: laneBoxes, nodes: placedNodes, edges: placedEdges, nodeMap };
}

/**
 * 当 /api/ops/topology 不可用时，从 /api/ops.json 客户端优雅降级合成拓扑载荷。
 */
export function synthesizeTopologyFromOps(opsDoc) {
  const d = opsDoc || {};
  const meta = d.meta || {};
  const tasks = (Array.isArray(d.tasks) ? d.tasks : []).filter((x) => x.active !== false);
  const daemons = (Array.isArray(d.daemons) ? d.daemons : []).filter((x) => x.active !== false);
  const fresh = Array.isArray(d.freshness)
    ? d.freshness
    : (d.freshness && typeof d.freshness === 'object'
      ? Object.entries(d.freshness).map(([k, v]) => Object.assign({ key: k, label: (v && v.label) || k, state: (v && v.state) || (v && v.exists ? '新鲜' : '未知'), latest: (v && (v.latest || v.mtime)) || null }, v || {}))
      : []);
  const manual = Object.assign({}, SAFE_MAINTENANCE_TASKS, (meta.manual && meta.manual.enabled) || {});

  const nodes = [];
  const edges = [];
  let daemonsOk = 0;
  let daemonsDown = 0;
  let daemonsIdle = 0;

  for (const x of daemons) {
    const isGuard = /guard|watch|keepalive/i.test(String(x.name || '') + ' ' + String(x.group || ''));
    const isIdle = isDaemonIdleAfterHours(x, meta);
    const health = x.status === '活' ? 'ok' : (isIdle ? 'idle' : ((x.status === '停' || x.status === '已停' || x.status === 'DOWN') ? 'error' : 'idle'));
    if (health === 'ok') daemonsOk += 1;
    else if (health === 'error') daemonsDown += 1;
    else if (health === 'idle') daemonsIdle += 1;
    nodes.push({
      id: x.id || `daemon:${x.name}`,
      lane: isGuard ? 'entry' : 'runtime',
      kind: 'daemon',
      group: x.group || '常驻进程',
      title: x.title || x.name,
      name: x.name,
      subtitle: x.pid != null ? `PID ${x.pid}` : (x.signal || ''),
      health,
      status_text: isIdle ? '休市待机' : (x.status || '未知'),
      redline: Boolean(x.redline),
      can_run: false,
      tags: isGuard ? ['guard'] : ['intraday'],
      impact_if_down: x.impact_if_down || '',
      recovery_hint: x.recovery_hint || '',
      metrics: { pid: x.pid, signal: x.signal, watchdog: x.watchdog, port: x.port, log_path: x.log_path },
    });
  }

  for (const x of tasks) {
    const isGuard = /guard|watch|keepalive/i.test(String(x.name || ''));
    const health = x.status === '成功' ? 'ok'
      : (x.status === '运行中' ? 'running' : (x.status === '失败' ? 'error' : (x.status === '未跑' ? 'warn' : 'idle')));
    const red = isRedlineTask(x);
    const canRun = !red && Object.prototype.hasOwnProperty.call(manual, x.name);
    nodes.push({
      id: x.id || `task:${x.name}`,
      lane: isGuard ? 'entry' : 'runtime',
      kind: 'task',
      group: x.group || '计划任务',
      title: x.title || x.name,
      name: x.name,
      subtitle: x.last_run || '',
      health,
      status_text: x.status || '未知',
      redline: red,
      can_run: canRun,
      run_key: canRun ? x.name : null,
      tags: isGuard ? ['guard'] : ['postclose'],
      impact_if_down: x.impact_if_down || '',
      recovery_hint: x.recovery_hint || '',
      metrics: { last_run: x.last_run, last_result: x.last_result, next_run: x.next_run, schedule: x.schedule, log_path: x.log_path },
    });
  }

  for (const x of fresh) {
    const health = x.state === '新鲜' ? 'ok' : (x.state === '陈旧' ? 'error' : (x.state === '待更新' ? 'warn' : 'idle'));
    nodes.push({
      id: `artifact:${x.key || x.label}`,
      lane: 'data',
      kind: 'artifact',
      group: '数据新鲜度',
      title: x.label || x.key,
      subtitle: x.latest ? `数据日 ${x.latest}` : '',
      health,
      status_text: x.state || '未知',
      redline: false,
      can_run: false,
      tags: ['postclose', 'data'],
      metrics: { latest: x.latest, source: x.source, cadence: x.cadence },
    });
  }

  const s = d.summary || {};
  return {
    ok: true,
    _fallback: true,
    meta: Object.assign({}, meta, { manual_enabled: manual }),
    summary: {
      plugins_total: 0, plugins_ok: 0, plugins_degraded: 0, plugins_error: 0, plugins_disabled: 0,
      tasks_total: s.tasks_total ?? tasks.length,
      tasks_ok: Math.max(0, (s.tasks_total ?? tasks.length) - (s.tasks_fail || 0)),
      tasks_running: s.tasks_running || 0,
      tasks_fail: s.tasks_fail || 0,
      tasks_retired: s.tasks_retired || 0,
      daemons_total: s.daemons_total ?? daemons.length,
      daemons_ok: daemonsOk,
      daemons_down: daemonsDown,
      daemons_idle: daemonsIdle,
      daemons_retired: s.daemons_retired || 0,
      artifacts_total: s.fresh_total ?? fresh.length,
      artifacts_fresh: Math.max(0, (s.fresh_total ?? fresh.length) - (s.fresh_stale || 0)),
      artifacts_stale: s.fresh_stale || 0,
      incidents_count: (s.tasks_fail || 0) + daemonsDown + (s.fresh_stale || 0),
    },
    lanes: DEFAULT_LANES,
    nodes,
    edges,
    incidents: [],
    ops: d,
  };
}
