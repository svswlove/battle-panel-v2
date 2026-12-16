// 后台动态关系图 · 故障波及条 + 节点排障详情面板（红线绝不出触发按钮）。
import { normalizeHealth } from './graph_layout.js';
import { renderHanaJobsPanel, renderHeatmap7d, renderLogDrawer } from './log_drawer.js';
import { KNOWN_LOG_TASK_NAMES, formatAge, getPostCloseFailedSteps } from './pulse.js';

const ESC_M = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC_M[c]);
const dash = (v) => (v === null || v === undefined || v === '' ? '—' : String(v));
const HEALTH_PILL_CLS = { ok: 'ops-ok', running: 'ops-run', warn: 'ops-warn', error: 'ops-bad', idle: 'ops-idle' };
const FRESH_PILL_CLS = { '新鲜': 'ops-ok', '陈旧': 'ops-bad', '待更新': 'ops-warn', '未知': 'ops-idle' };

export function renderCommandBar(cmdEl, state) {
  if (!cmdEl) return;
  const topo = state.topo, m = (topo && topo.meta) || {}, S = (topo && topo.summary) || {};
  const opsS = (topo && topo.ops && topo.ops.summary) || {};
  const tFail = S.tasks_fail ?? opsS.tasks_fail ?? 0, tRun = S.tasks_running ?? opsS.tasks_running ?? 0;
  const dDown = S.daemons_down ?? opsS.daemons_down ?? 0, dIdle = S.daemons_idle ?? 0;
  const aStale = S.artifacts_stale ?? opsS.fresh_stale ?? 0;
  const incCnt = S.incidents_count ?? (tFail + dDown + aStale);
  const pErr = S.plugins_error ?? 0, pDeg = S.plugins_degraded ?? 0;
  const pTot = S.plugins_total ?? 0, pOk = S.plugins_ok ?? pTot;
  const dTot = S.daemons_total ?? opsS.daemons_total ?? 0, dOk = S.daemons_ok ?? Math.max(0, dTot - dDown - dIdle);
  const tTot = S.tasks_total ?? opsS.tasks_total ?? 0, tOk = S.tasks_ok ?? Math.max(0, tTot - tFail);
  const aTot = S.artifacts_total ?? opsS.fresh_total ?? 0, aOk = S.artifacts_fresh ?? Math.max(0, aTot - aStale);
  const retiredCnt = (S.tasks_retired ?? opsS.tasks_retired ?? 0) + (S.daemons_retired ?? opsS.daemons_retired ?? 0);

  const statusCls = incCnt > 0 ? 'bad' : (pDeg > 0 ? 'warn' : 'ok');
  const statusTxt = incCnt > 0 ? `${incCnt} 项异常需处理` : (pDeg > 0 ? `${pDeg} 个页面降级` : '全部正常');
  const phase = m.is_trading_day ? (m.in_session ? '（交易时段）' : '（交易日·非时段）') : '（非交易日）';
  const kpiHtml =
    `<span class="ops-kpi kpi${pErr ? ' is-bad' : (pDeg ? ' is-warn' : ' is-ok')}"><b>插件</b><span class="num">${esc(pOk)}/${esc(pTot)}</span></span>`
    + `<span class="ops-kpi kpi${dDown ? ' is-bad' : ' is-ok'}"><b>常驻</b><span class="num">${esc(dOk)}/${esc(dTot)}</span>${dIdle ? `<span class="ops-kpi-sub">· 待机 ${esc(dIdle)}</span>` : ''}</span>`
    + `<span class="ops-kpi kpi${tFail ? ' is-bad' : ' is-ok'}"><b>任务</b><span class="num">${esc(tOk)}/${esc(tTot)}</span>${tRun ? `<span class="ops-kpi-sub">· 跑 ${esc(tRun)}</span>` : ''}</span>`
    + `<span class="ops-kpi kpi${aStale ? ' is-bad' : ' is-ok'}"><b>数据源</b><span class="num">${esc(aOk)}/${esc(aTot)}</span></span>`;

  cmdEl.innerHTML =
    `<div class="ops-cmd-top"><div class="ops-cmd-status ${statusCls}"><i class="ops-sdot"></i><span>${esc(statusTxt)}</span></div>`
    + `<div class="ops-kpis">${kpiHtml}</div><div class="ops-cmd-actions"><div class="ops-seg" role="group" aria-label="视图切换">`
    + ['all:全景', 'graph:仅图', 'tables:仅表'].map((s) => {
      const [k, l] = s.split(':');
      return `<button type="button" data-view="${k}" class="${state.viewMode === k ? 'active' : ''}">${l}</button>`;
    }).join('')
    + `</div><button type="button" class="ops-btn subtle${state.pulseOn ? ' active is-pulse-on' : ''}" data-pulse-toggle="1" title="${esc(state.pulseTip || '5 秒轻量心跳脉动，点击切换开启/暂停')}"><i class="ops-pdot"></i>${state.pulseOn ? '脉动 5s · 开' : '脉动 5s'}</button>`
    + `<button type="button" class="ops-btn subtle${state.liveOn ? ' active' : ''}" data-live-toggle="1">${state.liveOn ? '实时 30s · 开' : '实时 30s'}</button>`
    + `<button type="button" class="ops-btn" data-refresh="1"${state.loading ? ' disabled' : ''}>${state.loading ? '刷新中…' : '刷新重算'}</button></div></div>`
    + `<div class="ops-cmd-meta"><span class="${m.registry_format === 'json' ? 'ops-tag ssot' : 'ops-tag'}">${m.registry_format === 'json' ? 'JSON 真源' : 'A1/A2 登记册'}</span>`
    + `<span>最近交易日 ${esc(dash(m.trade_date))} ｜ 今日 ${esc(dash(m.today))}${esc(phase)}</span>`
    + `<span>已退役 ${esc(retiredCnt)} 项（底部折叠）</span>`
    + `<span class="ops-msg${state.msgCls ? ' ' + state.msgCls : ''}">${esc(state.msgText || '')}</span></div>`;
}

export function copyPlainText(text) {
  if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard.writeText(text);
  }
  return new Promise((resolve, reject) => {
    try {
      const ta = Object.assign(document.createElement('textarea'), { value: text });
      Object.assign(ta.style, { position: 'fixed', opacity: '0' });
      document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); resolve();
    } catch (err) { reject(err); }
  });
}

export function renderIncidentStrip(container, incidents, activeIncidentId, opts = {}) {
  if (!container) return;
  const list = Array.isArray(incidents) ? incidents : [];
  if (!list.length) { container.hidden = true; container.innerHTML = ''; return; }
  const nodeMap = new Map((opts.nodes || []).filter((n) => n && n.id).map((n) => [n.id, n]));
  const runningKeys = opts.runningKeys || null, activeLogNodeId = opts.activeLogNodeId || '';
  container.hidden = false;
  container.className = 'ops-incidents pv-card';
  const itemsHtml = list.map((inc) => {
    const isWarn = String(inc.severity || '').toLowerCase() === 'warn';
    const cnt = Array.isArray(inc.affected_node_ids) ? inc.affected_node_ids.length : 1;
    const rootNode = inc.root_node_id ? nodeMap.get(inc.root_node_id) : null;
    const redline = Boolean((rootNode && rootNode.redline) || inc.redline);
    const canRun = Boolean(!redline && ((rootNode && rootNode.can_run) || inc.can_run));
    const runKey = (rootNode && (rootNode.run_key || rootNode.name)) || inc.run_key || '';
    const isPC = inc.root_node_id === 'task:OH_PostCloseChain' || runKey === 'OH_PostCloseChain';
    const failedSteps = (Array.isArray(inc.failed_steps) && inc.failed_steps.length)
      ? inc.failed_steps : (isPC ? getPostCloseFailedSteps(opts.meta) : []);
    const stepsHtml = failedSteps.length
      ? `<span class="ops-inc-steps" title="${esc(failedSteps.join('、'))}">失败步骤：${esc(failedSteps.slice(0, 3).join('、'))}${failedSteps.length > 3 ? ` 等 ${failedSteps.length} 步` : ''}</span>` : '';
    let runBtn = '';
    if (canRun && runKey) {
      const busy = (rootNode && normalizeHealth(rootNode.health) === 'running') || Boolean(runningKeys && runningKeys.has(runKey));
      runBtn = busy ? '<button type="button" class="ops-btn is-rerun" disabled title="重跑中">重跑中…</button>'
        : `<button type="button" class="ops-btn is-rerun" data-run="${esc(runKey)}" title="一键重跑该失败任务（幂等）">一键重跑</button>`;
    }
    const hasLog = Boolean((rootNode && rootNode.metrics && rootNode.metrics.has_log === true) || inc.has_log || (runKey && KNOWN_LOG_TASK_NAMES.has(runKey)));
    const logBtn = hasLog && inc.root_node_id
      ? `<button type="button" class="ops-btn subtle${activeLogNodeId === inc.root_node_id ? ' active' : ''}" data-open-log="${esc(inc.root_node_id)}" data-log-title="${esc((rootNode && rootNode.title) || inc.title || inc.root_node_id)}">查看日志</button>` : '';
    const redHtml = redline ? '<span class="ops-pill ops-red" title="交易链红线：只显示状态，严禁手动触发">红线</span>' : '';
    return `<div class="ops-inc-item${isWarn ? ' warn' : ''}"><button type="button" class="ops-inc-pill${isWarn ? ' warn' : ''}${inc.id && inc.id === activeIncidentId ? ' active' : ''}" data-incident-id="${esc(inc.id)}" title="${esc(inc.detail || inc.title || '')}"><span>${esc(inc.title || inc.root_node_id || '异常')}</span><span class="ops-inc-badge">波及 ${esc(cnt)}</span></button>${stepsHtml}${redHtml}${runBtn}${logBtn}</div>`;
  }).join('');
  container.innerHTML = `<span class="ops-incidents-hd">故障波及（${list.length}）</span><div class="ops-inc-list">${itemsHtml}</div>`;
}

export function getNeighbors(nodeId, allNodes, allEdges) {
  const nodeMap = new Map((allNodes || []).filter((n) => n && n.id).map((n) => [n.id, n]));
  const upstream = [], downstream = [], upSeen = new Set(), dnSeen = new Set();
  for (const e of allEdges || []) {
    if (!e) continue;
    if (e.to === nodeId && nodeMap.has(e.from) && !upSeen.has(e.from)) { upSeen.add(e.from); upstream.push({ node: nodeMap.get(e.from), label: e.label || e.rel || '' }); }
    if (e.from === nodeId && nodeMap.has(e.to) && !dnSeen.has(e.to)) { dnSeen.add(e.to); downstream.push({ node: nodeMap.get(e.to), label: e.label || e.rel || '' }); }
  }
  return { upstream, downstream };
}

export function buildAgentContextMarkdown(node, meta, neighbors) {
  if (!node) return '';
  const m = node.metrics || {};
  const lines = [
    `# 后台节点排障上下文：${node.title || node.name || node.id}`, '',
    `- **节点 ID**：\`${node.id}\`${node.reg_id ? `（登记号 ${node.reg_id}）` : ''}`,
    `- **泳道 / 类型**：${node.lane || '—'} / ${node.kind || '—'}${node.redline ? '（⚠ 交易链红线）' : ''}`,
    `- **当前状态**：${node.status_text || node.status || node.health || '未知'}（health=${normalizeHealth(node.health)}）`,
    `- **快照时间**：${dash(meta && meta.updated_at)} ｜ 最近交易日 ${dash(meta && meta.trade_date)}`,
  ];
  if (node.summary || node.subtitle) lines.push(`- **说明**：${node.summary || node.subtitle}`);
  if (node.impact_if_down) lines.push(`- **挂了会怎样**：${node.impact_if_down}`);
  if (node.recovery_hint) lines.push(`- **恢复与排查指引**：${node.recovery_hint}`);
  const kvPairs = [
    ['PID', m.pid], ['最后活跃/心跳', m.signal || m.heartbeat], ['watchdog', m.watchdog],
    ['上次运行', m.last_run], ['结果码', m.last_result], ['下次运行', m.next_run],
    ['调度周期', m.schedule], ['端口', m.port], ['加载耗时(ms)', m.load_ms], ['日志路径', m.log_path], ['最新数据日', m.latest],
  ].filter(([, v]) => v !== null && v !== undefined && v !== '');
  if (kvPairs.length) { lines.push('', '## 实时指标'); for (const [k, v] of kvPairs) lines.push(`- ${k}：\`${v}\``); }
  if (Array.isArray(m.stale_upstream) && m.stale_upstream.length) lines.push('', '## 陈旧上游产物', `- ${m.stale_upstream.join('、')}`);
  if (neighbors) {
    const fmt = (arr) => (arr || []).map((x) => `${x.node.title || x.node.id}(${x.node.status_text || x.node.health})`);
    const up = fmt(neighbors.upstream), dn = fmt(neighbors.downstream);
    if (up.length) lines.push('', '## 上游依赖', `- ${up.join('、')}`);
    if (dn.length) lines.push('', '## 下游波及', `- ${dn.join('、')}`);
  }
  return lines.join('\n');
}

function renderPostCloseSteps(pc) {
  if (!pc || !Array.isArray(pc.steps) || !pc.steps.length) return '';
  const hdr = `<div class="ops-sub-title">盘后主链步骤（${esc(dash(pc.date))} · 成功 ${esc(dash(pc.ok))}/${esc(dash(pc.total))}`
    + (pc.failed ? ` · 失败 ${esc(pc.failed)}` : '') + (pc.skipped ? ` · 跳过 ${esc(pc.skipped)}` : '') + '）</div>';
  const cards = pc.steps.map((st) => {
    const s = String(st.status || '').toLowerCase();
    const cls = s === 'ok' || s === 'done' ? 'st-ok' : (['fail', 'failed', 'error'].includes(s) ? 'st-fail' : (s === 'running' ? 'st-run' : 'st-skip'));
    const metaStr = [st.status || '—', st.rc != null ? `rc=${st.rc}` : '', st.duration_s != null ? `${st.duration_s}s` : ''].filter(Boolean).join(' · ');
    return `<div class="ops-step-card ${cls}"><div class="ops-step-name">${esc(st.name || st.id || '步骤')}</div><div class="ops-step-meta">${esc(metaStr)}</div></div>`;
  }).join('');
  return hdr + `<div class="ops-step-grid">${cards}</div>`;
}

function renderHubChildren(node) {
  const children = node && node.metrics && Array.isArray(node.metrics.children) ? node.metrics.children : [];
  if (!children.length) return '';
  const cards = children.map((ch) => {
    const st = ch.state || '未知';
    return `<div class="ops-child-card"><div><div class="ops-child-lbl">${esc(ch.label || ch.key)}</div><div class="ops-src">${esc(ch.key || '')}${ch.tier === 'critical' ? ' · 核心' : ''}</div></div><div style="display:flex;align-items:center;gap:5px"><span class="ops-child-dt">${esc(dash(ch.latest))}</span><span class="ops-pill ${FRESH_PILL_CLS[st] || 'ops-idle'}">${esc(st)}</span></div></div>`;
  }).join('');
  return `<div class="ops-sub-title">数据域下属产物（${children.length}）</div><div class="ops-children-grid">${cards}</div>`;
}

function renderNeighborRow(label, items) {
  if (!items || !items.length) return '';
  const pills = items.map(({ node, label: relLbl }) =>
    `<button type="button" class="ops-rel-pill" data-select-node="${esc(node.id)}" title="${esc(node.id + (relLbl ? ` · ${relLbl}` : ''))}"><i class="dot h-${normalizeHealth(node.health)}"></i><span>${esc(node.title || node.name || node.id)}</span></button>`
  ).join('');
  return `<div class="ops-rel-row"><span class="ops-rel-lbl">${esc(label)}</span><div class="ops-rel-list">${pills}</div></div>`;
}

export function renderInspector(container, node, allNodes, allEdges, meta, extra = {}) {
  if (!container) return;
  const logState = extra && extra.logState ? extra.logState : null;
  if (!node) {
    if (logState && logState.open) { container.className = 'ops-inspector pv-card'; container.innerHTML = renderLogDrawer(logState); return; }
    container.className = 'ops-inspector pv-card is-empty';
    container.innerHTML = '点击上方关系图中的任意节点（或下方明细表任意行），即可展开中文排障指引、上下游因果链与快捷操作。';
    return;
  }
  container.className = 'ops-inspector pv-card';
  const h = normalizeHealth(node.health), m = node.metrics || {};
  const neighbors = getNeighbors(node.id, allNodes, allEdges);
  const beat = extra && extra.beats && extra.beats[node.id] ? extra.beats[node.id] : null;
  const activeLogNodeId = logState && logState.open ? logState.nodeId : '';
  const runningKeys = extra && extra.runningKeys ? extra.runningKeys : null;

  let runBtnHtml = '';
  if (node.can_run && !node.redline) {
    const rk = node.run_key || node.name || node.id;
    if (runningKeys && runningKeys.has(rk)) runBtnHtml = '<button type="button" class="ops-btn is-rerun" disabled title="重跑请求已提交，正在执行">重跑中…</button>';
    else if (h === 'running') runBtnHtml = '<button type="button" class="ops-btn" disabled title="任务运行中，按钮不可用">运行中…</button>';
    else if (h === 'error' || h === 'warn') runBtnHtml = `<button type="button" class="ops-btn is-rerun" data-run="${esc(rk)}" title="一键重跑该失败任务（幂等）">一键重跑</button>`;
    else runBtnHtml = `<button type="button" class="ops-btn" data-run="${esc(rk)}" title="手动触发该数据类任务（幂等）">手动更新</button>`;
  }
  const logBtnHtml = m.has_log === true
    ? `<button type="button" class="ops-btn subtle${activeLogNodeId === node.id ? ' active' : ''}" data-open-log="${esc(node.id)}" data-log-title="${esc(node.title || node.name || node.id)}">查看日志</button>` : '';
  const jumpBtnHtml = node.card_key
    ? `<button type="button" class="ops-btn subtle" data-jump-card="${esc(node.card_key)}" data-plugin-id="${esc(node.plugin_id || '')}">跳转至该页面 ↗</button>` : '';
  const redBadge = node.redline ? '<span class="ops-pill ops-red" title="交易链红线：只显示状态，严禁手动触发">红线</span>' : '';
  const beatBadge = beat && beat.age_s != null
    ? `<span class="ops-pill ${beat.fresh ? 'ops-ok' : 'ops-warn'}" data-ins-beat="${esc(node.id)}">${esc(formatAge(beat.age_s))}心跳</span>` : '';

  const kvList = [
    ['PID', m.pid], ['实时心跳', beat && beat.age_s != null ? `${formatAge(beat.age_s)}${beat.status_hint ? `（${beat.status_hint}）` : ''}` : null],
    ['心跳 / 活跃', m.signal || m.heartbeat], ['watchdog', m.watchdog], ['上次运行', m.last_run], ['结果码', m.last_result],
    ['下次运行', m.next_run], ['调度周期', m.schedule], ['监听端口', m.port != null ? `:${m.port}` : null],
    ['加载耗时', m.load_ms != null ? `${m.load_ms} ms` : null],
    ['新鲜度', m.total != null && m.fresh != null ? `${m.fresh} / ${m.total}（陈旧 ${m.stale || 0}）` : null],
    ['最新数据日', m.latest], ['插件版本', m.version ? `v${m.version}` : null],
    ['陈旧上游', Array.isArray(m.stale_upstream) && m.stale_upstream.length ? m.stale_upstream.join('、') : null], ['日志路径', m.log_path],
  ].filter(([, v]) => v !== null && v !== undefined && v !== '');
  const kvHtml = kvList.length ? '<div class="ops-kv-grid">' + kvList.map(([k, v]) => `<div class="ops-kv-item"><div class="ops-kv-k">${esc(k)}</div><div class="ops-kv-v">${esc(String(v))}</div></div>`).join('') + '</div>' : '';
  const boxes = [
    node.impact_if_down ? `<div class="ops-ins-box is-impact"><h4>挂了会怎样</h4><p>${esc(node.impact_if_down)}</p></div>` : '',
    node.recovery_hint ? `<div class="ops-ins-box is-recover"><h4>恢复与排查指引</h4><p>${esc(node.recovery_hint)}</p></div>` : '',
  ].filter(Boolean);
  const isPC = /OH_PostCloseChain|盘后主链/i.test(`${node.id || ''} ${node.name || ''} ${node.title || ''}`);

  container.innerHTML =
    `<div class="ops-ins-hd"><span class="ops-ins-title">${esc(node.title || node.name || node.id)}</span>`
    + `<span class="ops-pill ${HEALTH_PILL_CLS[h] || 'ops-idle'}">${esc(node.status_text || node.status || h)}</span>${beatBadge}${redBadge}`
    + `<span class="ops-ins-id">${esc(node.reg_id ? `${node.reg_id} · ${node.id}` : node.id)}</span>`
    + `<div class="ops-ins-actions">${logBtnHtml}<button type="button" class="ops-btn subtle" data-copy-ctx="1">复制排障上下文</button>${jumpBtnHtml}${runBtnHtml}</div></div>`
    + (node.summary || node.subtitle ? `<div class="ops-ins-summary">${esc(node.summary || node.subtitle)}</div>` : '')
    + (Array.isArray(m.history_7d) && m.history_7d.length ? renderHeatmap7d(m.history_7d) : '')
    + (boxes.length ? `<div class="ops-ins-boxes">${boxes.join('')}</div>` : '')
    + kvHtml
    + (node.id === 'entry:hana_jobs' ? renderHanaJobsPanel(node, meta, activeLogNodeId) : '')
    + (isPC ? renderPostCloseSteps(meta && meta.postclose_steps) : '')
    + (String(node.id || '').startsWith('hub:') ? renderHubChildren(node) : '')
    + renderNeighborRow('上游依赖', neighbors.upstream) + renderNeighborRow('下游波及', neighbors.downstream)
    + renderLogDrawer(logState);
}
