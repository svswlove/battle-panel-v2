// 后台动态关系图纯函数单测（Node 原生 node:test，零 DOM 依赖）。
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  DEFAULT_LANES,
  collectCausalChain,
  collectIncidentChain,
  computeSwimlaneLayout,
  expandHubArtifacts,
  filterGraph,
  isAbnormalNode,
  normalizeHealth,
  synthesizeTopologyFromOps,
} from '../../frontend/graph_layout.js';
import { buildAgentContextMarkdown, getNeighbors } from '../../frontend/inspector.js';
import { formatBytes, formatDuration, summarizeHeatmap7d } from '../../frontend/log_drawer.js';
import { diffBeats, formatAge } from '../../frontend/pulse.js';

function sampleGraph() {
  const nodes = [
    { id: 'D02', lane: 'entry', kind: 'daemon', group: '守护', title: 'Watchdog', health: 'ok', status_text: '活', tags: ['guard'] },
    { id: 'D01', lane: 'runtime', kind: 'daemon', group: '盘中', title: 'TickFeed', health: 'ok', status_text: '活', tags: ['intraday'], redline: true },
    { id: 'T01', lane: 'runtime', kind: 'task', group: '盘后', title: '盘后主链', name: 'OH_PostCloseChain', health: 'error', status_text: '失败', tags: ['postclose'], can_run: true },
    {
      id: 'hub:kline', lane: 'data', kind: 'hub', group: '数据域', title: 'K线数据域', health: 'error', status_text: '陈旧', tags: ['postclose', 'data'],
      metrics: {
        fresh: 1, stale: 1, total: 2,
        children: [
          { key: 'kline_daily', label: '日线库', state: '陈旧', latest: '2026-12-08', tier: 'critical' },
          { key: 'kline_meta', label: 'K线元数据', state: '新鲜', latest: '2026-12-10', tier: 'normal' },
        ],
      },
    },
    { id: 'core:quotes', lane: 'data', kind: 'core', group: '总线', title: '实时行情总线', health: 'ok', status_text: '活', tags: ['intraday'] },
    { id: 'plugin:kline', lane: 'plugins', kind: 'plugin', group: '看盘', title: 'K线图', health: 'degraded', status_text: '降级', card_key: 'kline::kline.main', tags: ['intraday', 'postclose'] },
    { id: 'plugin:ops', lane: 'plugins', kind: 'plugin', group: '运维', title: '后台', health: 'ok', status_text: '正常', card_key: 'ops::ops.main', tags: ['guard'] },
  ];
  const edges = [
    { id: 'e1', from: 'D02', to: 'D01', rel: 'guards', label: '守护', health: 'ok', tags: ['guard'] },
    { id: 'e2', from: 'D01', to: 'core:quotes', rel: 'produces', label: '推送行情', health: 'ok', tags: ['intraday'] },
    { id: 'e3', from: 'T01', to: 'hub:kline', rel: 'produces', label: '盘后产出', health: 'error', tags: ['postclose'] },
    { id: 'e4', from: 'hub:kline', to: 'plugin:kline', rel: 'consumes', label: '消费日线', health: 'error', tags: ['postclose'] },
    { id: 'e5', from: 'core:quotes', to: 'plugin:kline', rel: 'consumes', label: '实时报价', health: 'ok', tags: ['intraday'] },
  ];
  return { nodes, edges };
}

test('normalizeHealth & isAbnormalNode', () => {
  assert.equal(normalizeHealth('ok'), 'ok');
  assert.equal(normalizeHealth('running'), 'running');
  assert.equal(normalizeHealth('degraded'), 'warn');
  assert.equal(normalizeHealth('error'), 'error');
  assert.equal(normalizeHealth('unknown'), 'idle');
  assert.equal(isAbnormalNode({ health: 'error' }), true);
  assert.equal(isAbnormalNode({ health: 'degraded' }), true);
  assert.equal(isAbnormalNode({ health: 'ok' }), false);
  assert.equal(isAbnormalNode({ health: 'running' }), false);
});

test('collectCausalChain bidirectional BFS & cycle safety', () => {
  const { nodes, edges } = sampleGraph();
  const chain = collectCausalChain('hub:kline', nodes, edges);
  assert.deepEqual([...chain.upstream], ['T01']);
  assert.deepEqual([...chain.downstream], ['plugin:kline']);
  assert.ok(chain.nodeIds.has('hub:kline'));
  assert.ok(chain.edgeIds.has('e3'));
  assert.ok(chain.edgeIds.has('e4'));
  assert.equal(chain.edgeIds.has('e1'), false);

  // 环路安全测试
  const cycEdges = edges.concat([{ id: 'cyc', from: 'plugin:kline', to: 'T01', rel: 'depends' }]);
  const cycChain = collectCausalChain('T01', nodes, cycEdges);
  assert.ok(cycChain.nodeIds.has('hub:kline'));
  assert.ok(cycChain.nodeIds.has('plugin:kline'));

  // 不存在的节点安全返回空集
  const empty = collectCausalChain('nonexistent', nodes, edges);
  assert.equal(empty.nodeIds.size, 0);
});

test('collectIncidentChain collects root, affected nodes, and internal edges', () => {
  const { nodes, edges } = sampleGraph();
  const inc = {
    id: 'inc-1',
    severity: 'error',
    title: '盘后主链失败',
    root_node_id: 'T01',
    affected_node_ids: ['T01', 'hub:kline', 'plugin:kline'],
  };
  const res = collectIncidentChain(inc, nodes, edges);
  assert.equal(res.rootId, 'T01');
  assert.equal(res.nodeIds.size, 3);
  assert.ok(res.edgeIds.has('e3'));
  assert.ok(res.edgeIds.has('e4'));
  assert.equal(res.edgeIds.has('e5'), false);
});

test('expandHubArtifacts expands hub children only in artifacts mode', () => {
  const { nodes, edges } = sampleGraph();
  const compacted = expandHubArtifacts(nodes, edges, 'hubs');
  assert.equal(compacted.nodes.length, nodes.length);

  const expanded = expandHubArtifacts(nodes, edges, 'artifacts');
  assert.equal(expanded.nodes.length, nodes.length + 2);
  assert.ok(expanded.nodes.some((n) => n.id === 'artifact:kline_daily' && n.health === 'error'));
  assert.ok(expanded.nodes.some((n) => n.id === 'artifact:kline_meta' && n.health === 'ok'));
  assert.equal(expanded.edges.length, edges.length + 2);
});

test('filterGraph supports abnormal, guard, intraday, postclose modes', () => {
  const { nodes, edges } = sampleGraph();
  const abn = filterGraph(nodes, edges, 'abnormal');
  const abnIds = new Set(abn.nodes.map((n) => n.id));
  assert.ok(abnIds.has('T01'));
  assert.ok(abnIds.has('hub:kline'));
  assert.ok(abnIds.has('plugin:kline'));
  assert.equal(abnIds.has('plugin:ops'), false);

  const guard = filterGraph(nodes, edges, 'guard');
  const guardIds = new Set(guard.nodes.map((n) => n.id));
  assert.ok(guardIds.has('D02'));
  assert.ok(guardIds.has('D01'));
});

test('computeSwimlaneLayout produces 4 non-overlapping lanes and valid Bezier edges', () => {
  const { nodes, edges } = sampleGraph();
  // 在 plugins 泳道追加 14 个插件触发 2 子列防重叠布局
  const extraPlugins = Array.from({ length: 14 }, (_, i) => ({
    id: `plugin:p${i}`,
    lane: 'plugins',
    kind: 'plugin',
    group: '看板',
    title: `插件${i}`,
    health: 'ok',
    status_text: '正常',
  }));
  const allNodes = nodes.concat(extraPlugins);
  const layout = computeSwimlaneLayout(allNodes, edges, DEFAULT_LANES);

  assert.equal(layout.lanes.length, 4);
  assert.ok(layout.width >= 820);
  assert.ok(layout.height >= 260);

  // 泳道严格从左到右不重叠
  for (let i = 1; i < layout.lanes.length; i++) {
    assert.ok(layout.lanes[i].x >= layout.lanes[i - 1].x + layout.lanes[i - 1].w);
  }
  // plugins 泳道应自动拆分为 2 子列
  const pluginLane = layout.lanes.find((l) => l.id === 'plugins');
  assert.equal(pluginLane.subCols, 2);

  // 任意两个节点盒子绝不重叠
  for (let i = 0; i < layout.nodes.length; i++) {
    const a = layout.nodes[i];
    for (let j = i + 1; j < layout.nodes.length; j++) {
      const b = layout.nodes[j];
      const overlapX = a.x < b.x + b.w && a.x + a.w > b.x;
      const overlapY = a.y < b.y + b.h && a.y + a.h > b.y;
      assert.equal(overlapX && overlapY, false, `节点重叠: ${a.id} vs ${b.id}`);
    }
  }

  // 每条边都有合法贝塞尔曲线路径
  assert.equal(layout.edges.length, edges.length);
  for (const e of layout.edges) {
    assert.match(e.path, /^M\s+[\d.-]+\s+[\d.-]+\s+C\s+/);
  }
});

test('synthesizeTopologyFromOps enforces redline safety', () => {
  const opsDoc = {
    meta: {
      updated_at: '2026-12-10 10:00:00',
      manual: { enabled: { OH_PostCloseChain: '补跑', QMT_TradeBot: '禁止' } },
    },
    summary: { tasks_total: 2, tasks_fail: 0, daemons_total: 1, daemons_down: 0, fresh_total: 1, fresh_stale: 0 },
    tasks: [
      { id: 'T01', name: 'OH_PostCloseChain', status: '成功', active: true, redline: false },
      { id: 'T02', name: 'QMT_TradeBot', status: '成功', active: true, redline: true },
      { id: 'T99', name: 'OldTask', status: '已退役', active: false, redline: false },
    ],
    daemons: [
      { id: 'D01', name: 'tick_feed', status: '活', active: true, redline: true, pid: 1234 },
    ],
    freshness: [
      { key: 'kline_daily', label: '日线', state: '新鲜', latest: '2026-12-10' },
    ],
  };
  const topo = synthesizeTopologyFromOps(opsDoc);
  assert.equal(topo._fallback, true);
  assert.equal(topo.nodes.some((n) => n.id === 'T99'), false);
  const t1 = topo.nodes.find((n) => n.id === 'T01');
  const t2 = topo.nodes.find((n) => n.id === 'T02');
  assert.equal(t1.can_run, true);
  assert.equal(t2.can_run, false, '红线任务绝不允许 can_run=true');
});

test('buildAgentContextMarkdown formats structured troubleshooting context', () => {
  const { nodes, edges } = sampleGraph();
  const node = nodes.find((n) => n.id === 'hub:kline');
  const neighbors = getNeighbors(node.id, nodes, edges);
  const md = buildAgentContextMarkdown(node, { updated_at: '2026-12-10 10:00', trade_date: '2026-12-10' }, neighbors);
  assert.ok(md.includes('K线数据域'));
  assert.ok(md.includes('hub:kline'));
  assert.ok(md.includes('上游依赖'));
  assert.ok(md.includes('下游波及'));
});

test('formatAge formats heartbeat age across seconds, minutes, hours, days, and invalid inputs', () => {
  assert.equal(formatAge(null), '—');
  assert.equal(formatAge(undefined), '—');
  assert.equal(formatAge(-5), '—');
  assert.equal(formatAge(0), '0s 前');
  assert.equal(formatAge(14.8), '14s 前');
  assert.equal(formatAge(60), '1m 前');
  assert.equal(formatAge(125), '2m 5s 前');
  assert.equal(formatAge(3600), '1h 前');
  assert.equal(formatAge(3720), '1h 2m 前');
  assert.equal(formatAge(90000), '1d 前');
});

test('diffBeats suppresses initial-load flash and detects subsequent beat_ts advances', () => {
  const frame1 = {
    'daemon:tick_feed': { beat_ts: '2026-12-10T10:00:00', age_s: 2, fresh: true },
    'daemon:watchdog': { beat_ts: '2026-12-10T09:59:00', age_s: 62, fresh: false },
  };
  const first = diffBeats(null, frame1);
  assert.deepEqual(first.changedIds, []);
  assert.deepEqual(first.freshIds, ['daemon:tick_feed']);
  assert.deepEqual(first.staleIds, ['daemon:watchdog']);

  const frame2 = {
    'daemon:tick_feed': { beat_ts: '2026-12-10T10:00:05', age_s: 1, fresh: true },
    'daemon:watchdog': { beat_ts: '2026-12-10T09:59:00', age_s: 67, fresh: false },
    'daemon:alert_eval': { beat_ts: '2026-12-10T10:00:04', age_s: 2, fresh: true },
  };
  const second = diffBeats(frame1, frame2);
  assert.deepEqual(second.changedIds.sort(), ['daemon:alert_eval', 'daemon:tick_feed']);
  assert.equal(second.freshIds.length, 2);
  assert.equal(second.staleIds.length, 1);
});

test('summarizeHeatmap7d computes counts, streak, alert flag, and empty state', () => {
  const empty = summarizeHeatmap7d([]);
  assert.equal(empty.recorded, 0);
  assert.equal(empty.hasAlert, false);
  assert.equal(empty.label, '近 7 天：无记录');
  assert.equal(empty.streakLabel, '');

  const hist = [
    { date: '2026-12-04', status: 'ok', detail: '' },
    { date: '2026-12-05', status: 'ok', detail: '' },
    { date: '2026-12-06', status: 'warn', detail: '延迟' },
    { date: '2026-12-07', status: 'ok', detail: '' },
    { date: '2026-12-08', status: 'error', detail: 'rc=1' },
    { date: '2026-12-09', status: 'error', detail: 'rc=2' },
    { date: '2026-12-10', status: 'none', detail: '' },
  ];
  const s = summarizeHeatmap7d(hist);
  assert.equal(s.ok, 3);
  assert.equal(s.warn, 1);
  assert.equal(s.error, 2);
  assert.equal(s.none, 1);
  assert.equal(s.recorded, 6);
  assert.equal(s.consecutiveErrors, 2);
  assert.equal(s.hasAlert, true);
  assert.equal(s.streakLabel, '连错 2 天');
  assert.ok(s.label.includes('3 正常'));
  assert.ok(s.label.includes('2 异常'));

  assert.equal(formatDuration(648), '10m 48s');
  assert.equal(formatDuration(45), '45s');
  assert.equal(formatBytes(2048), '2.0 KB');
});
