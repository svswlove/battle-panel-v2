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
import {
  buildAgentContextMarkdown,
  getNeighbors,
  renderCommandBar,
  renderIncidentStrip,
} from '../../frontend/inspector.js';
import { formatBytes, formatDuration, summarizeHeatmap7d } from '../../frontend/log_drawer.js';
import {
  diffBeats,
  formatAge,
  getPostCloseFailedSteps,
  isDaemonIdleAfterHours,
  isRedlineTask,
} from '../../frontend/pulse.js';
import { renderAlerts, renderClassicTables } from '../../frontend/tables.js';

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

function withMockDocument(fn) {
  const prevDoc = globalThis.document;
  const makeEl = (tag) => {
    const el = {
      tagName: String(tag || 'DIV').toUpperCase(),
      className: '',
      hidden: false,
      children: [],
      attrs: {},
      _innerHTML: '',
      _textContent: '',
      set innerHTML(v) { this._innerHTML = String(v || ''); },
      get innerHTML() {
        if (this._innerHTML) return this._innerHTML;
        return this.children.map((c) => c.outerHTML || c.innerHTML || c.textContent || '').join('');
      },
      set textContent(v) { this._textContent = String(v == null ? '' : v); },
      get textContent() {
        if (this._textContent) return this._textContent;
        return this.children.map((c) => c.textContent || '').join('');
      },
      get outerHTML() {
        return `<${this.tagName.toLowerCase()} class="${this.className}">${this.innerHTML || this._textContent}</${this.tagName.toLowerCase()}>`;
      },
      setAttribute(k, v) { this.attrs[k] = String(v); },
      getAttribute(k) { return this.attrs[k] ?? null; },
      append(...nodes) { this.children.push(...nodes); },
    };
    return el;
  };
  globalThis.document = {
    createElement: (tag) => makeEl(tag),
    createDocumentFragment: () => makeEl('fragment'),
  };
  try {
    return fn(makeEl);
  } finally {
    if (prevDoc === undefined) delete globalThis.document;
    else globalThis.document = prevDoc;
  }
}

test('pulse helpers: after-hours idle daemons, redline check, postclose failed steps, and fallback synth', () => {
  const afterHoursMeta = {
    in_session: false,
    postclose_steps: {
      steps: [
        { name: '大霄观测产物', status: 'failed' },
        { name: '日线对齐', status: 'ok' },
        { name: '大霄指数补刷', status: 'error' },
      ],
    },
  };
  assert.equal(isDaemonIdleAfterHours({ name: 'tick_feed', status: '停', watchdog: 'IDLE' }, afterHoursMeta), true);
  assert.equal(isDaemonIdleAfterHours({ name: 'alert_eval', status: '停', watchdog: '' }, afterHoursMeta), true);
  assert.equal(isDaemonIdleAfterHours({ name: 'tick_feed', status: '停', watchdog: 'DOWN' }, { in_session: true }), false);
  assert.equal(isDaemonIdleAfterHours({ name: 'panel-8810', status: '停', watchdog: '' }, afterHoursMeta), false);

  assert.equal(isRedlineTask({ name: 'OH_WsLint_Daily', redline: false }), false);
  assert.equal(isRedlineTask({ name: 'CustomTask', redline: true }), true);
  assert.equal(isRedlineTask('QMT_AutoBuy_Morning'), true);
  assert.equal(isRedlineTask('exit_executor'), true);

  assert.deepEqual(getPostCloseFailedSteps(afterHoursMeta), ['大霄观测产物', '大霄指数补刷']);

  const synth = synthesizeTopologyFromOps({
    meta: {
      updated_at: '2026-12-10 19:00:00',
      today: '2026-12-10',
      trade_date: '2026-12-10',
      is_trading_day: true,
      in_session: false,
      manual: { enabled: { OH_PostCloseChain: '收盘后主链', QMT_AutoBuy_Morning: '红线' } },
    },
    summary: { tasks_total: 3, tasks_fail: 1, daemons_total: 3, daemons_down: 1 },
    tasks: [
      { name: 'OH_PostCloseChain', status: '成功', active: true, redline: false },
      { name: 'OH_WsLint_Daily', status: '失败', active: true, redline: false },
      { name: 'QMT_AutoBuy_Morning', status: '成功', active: true, redline: true },
    ],
    daemons: [
      { name: 'tick_feed', status: '停', watchdog: 'IDLE', active: true, redline: true },
      { name: 'panel-8810', status: '活', watchdog: 'OK', active: true, redline: false },
    ],
    freshness: [],
  });
  assert.equal(synth.summary.daemons_down, 0);
  assert.equal(synth.summary.daemons_idle, 1);
  const byId = new Map(synth.nodes.map((n) => [n.id, n]));
  assert.equal(byId.get('daemon:tick_feed').health, 'idle');
  assert.equal(byId.get('daemon:tick_feed').status_text, '休市待机');
  assert.equal(byId.get('task:OH_WsLint_Daily').can_run, true);
  assert.equal(byId.get('task:QMT_AutoBuy_Morning').can_run, false);
});

test('renderCommandBar preserves zero daemons_down via nullish coalescing and shows idle KPI', () => {
  const cmdEl = { innerHTML: '' };
  renderCommandBar(cmdEl, {
    topo: {
      meta: { trade_date: '2026-12-10', today: '2026-12-10', is_trading_day: true, in_session: false },
      summary: {
        plugins_total: 19, plugins_ok: 19, plugins_degraded: 0, plugins_error: 0,
        daemons_total: 10, daemons_ok: 6, daemons_down: 0, daemons_idle: 4,
        tasks_total: 10, tasks_ok: 10, tasks_fail: 0, tasks_running: 0,
        artifacts_total: 41, artifacts_fresh: 41, artifacts_stale: 0,
        incidents_count: 0,
      },
      ops: { summary: { daemons_down: 4 } },
    },
    viewMode: 'all',
    pulseOn: false,
    liveOn: false,
    loading: false,
  });
  assert.ok(cmdEl.innerHTML.includes('全部正常'));
  assert.ok(cmdEl.innerHTML.includes('· 待机 4'));
  assert.ok(cmdEl.innerHTML.includes('class="ops-kpi kpi is-ok"'));
  assert.equal(cmdEl.innerHTML.includes('4 项异常'), false);
});

test('renderIncidentStrip displays failed postclose steps, rerun button, running lock, log button, and redline lock', () => {
  const el = { hidden: true, className: '', innerHTML: '' };
  renderIncidentStrip(el, [
    {
      id: 'inc-pc',
      severity: 'error',
      title: '盘后主链失败',
      root_node_id: 'task:OH_PostCloseChain',
      affected_node_ids: ['task:OH_PostCloseChain', 'hub:sentiment'],
      can_run: true,
      redline: false,
      run_key: 'OH_PostCloseChain',
      has_log: true,
      failed_steps: ['大霄观测产物', '大霄指数补刷'],
    },
    {
      id: 'inc-red',
      severity: 'error',
      title: '红线任务异常',
      root_node_id: 'task:QMT_Redline',
      affected_node_ids: ['task:QMT_Redline'],
      can_run: true,
      redline: true,
      run_key: 'QMT_Redline',
    },
  ], 'inc-pc', {
    nodes: [
      { id: 'task:OH_PostCloseChain', name: 'OH_PostCloseChain', title: '盘后主链', health: 'error', can_run: true, redline: false, metrics: { has_log: true } },
      { id: 'task:QMT_Redline', name: 'QMT_Redline', title: '红线', health: 'error', can_run: false, redline: true },
    ],
    runningKeys: new Set(),
  });
  assert.equal(el.hidden, false);
  assert.ok(el.innerHTML.includes('失败步骤：大霄观测产物、大霄指数补刷'));
  assert.ok(el.innerHTML.includes('data-run="OH_PostCloseChain"'));
  assert.ok(el.innerHTML.includes('一键重跑'));
  assert.ok(el.innerHTML.includes('data-open-log="task:OH_PostCloseChain"'));
  assert.ok(el.innerHTML.includes('查看日志'));
  assert.ok(el.innerHTML.includes('红线'));
  assert.equal(el.innerHTML.includes('data-run="QMT_Redline"'), false);

  // runningKeys 中包含任务名时按钮切换到禁用态「重跑中…」
  renderIncidentStrip(el, [
    { id: 'inc-pc', severity: 'error', title: '盘后主链失败', root_node_id: 'task:OH_PostCloseChain', can_run: true, run_key: 'OH_PostCloseChain' },
  ], null, {
    nodes: [{ id: 'task:OH_PostCloseChain', name: 'OH_PostCloseChain', health: 'error', can_run: true, redline: false }],
    runningKeys: new Set(['OH_PostCloseChain']),
  });
  assert.ok(el.innerHTML.includes('重跑中…'));
  assert.equal(el.innerHTML.includes('data-run="OH_PostCloseChain"'), false);
});

test('renderAlerts & renderClassicTables filter idle daemons, label 休市待机, and offer rerun/log buttons', () => {
  withMockDocument(() => {
    const opsDoc = {
      meta: {
        in_session: false,
        registry_ok: true,
        coverage: {},
        postclose_steps: { steps: [{ name: '大霄观测产物', status: 'failed' }] },
        manual: { enabled: { OH_PostCloseChain: '收盘后主链' } },
      },
      tasks: [
        { id: 'T36', name: 'OH_PostCloseChain', status: '失败', active: true, redline: false, desc: '盘后主链' },
        { id: 'T46', name: 'OH_WsLint_Daily', status: '失败', active: true, redline: false, desc: 'WS 规范检查' },
        { id: 'T47', name: 'OH_LogRotate_Daily', status: '成功', active: true, redline: false, desc: '日志轮转' },
        { id: 'T99', name: 'QMT_Redline_Task', status: '失败', active: true, redline: true, desc: '红线任务' },
      ],
      daemons: [
        { id: 'D01', name: 'tick_feed', status: '停', watchdog: 'IDLE', active: true, redline: true, desc: '盘中行情' },
        { id: 'D04', name: 'dashboard_builder', status: '停', watchdog: null, active: true, redline: false, desc: '仪表盘常驻' },
      ],
      freshness: [],
    };
    const alertsFrag = renderAlerts(opsDoc, { nodes: [], meta: opsDoc.meta });
    const alertsHtml = alertsFrag.innerHTML;
    // 休市待机的 tick_feed 不出现在告警中；dashboard_builder 停机仍保留
    assert.equal(alertsHtml.includes('tick_feed'), false);
    assert.ok(alertsHtml.includes('dashboard_builder'));
    assert.ok(alertsHtml.includes('失败步：大霄观测产物'));
    assert.ok(alertsHtml.includes('data-run="OH_WsLint_Daily"'));
    assert.ok(alertsHtml.includes('data-open-log="task:OH_WsLint_Daily"'));
    assert.equal(alertsHtml.includes('data-run="QMT_Redline_Task"'), false);

    const tablesFrag = renderClassicTables(opsDoc, [], { meta: opsDoc.meta });
    const tablesHtml = tablesFrag.innerHTML;
    assert.ok(tablesHtml.includes('>重跑</button>'));
    assert.ok(tablesHtml.includes('>手动更新</button>'));
    assert.ok(tablesHtml.includes('data-open-log="task:OH_LogRotate_Daily"'));
    assert.ok(tablesHtml.includes('ops-idle">休市待机</span>'));
    assert.ok(tablesHtml.includes('ops-bad">停</span>'));
  });
});
