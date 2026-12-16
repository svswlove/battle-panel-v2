// 后台经典明细表 + 告警红卡 + 已退役折叠区 + 口径脚注。
import {
  KNOWN_LOG_TASK_NAMES, SAFE_MAINTENANCE_TASKS, getPostCloseFailedSteps,
  isDaemonIdleAfterHours, isRedlineTask,
} from './pulse.js';

export const TASK_CLS = { '成功': 'ops-ok', '失败': 'ops-bad', '未跑': 'ops-warn', '运行中': 'ops-run', '停用': 'ops-idle', '已退役': 'ops-idle', '未知': 'ops-idle' };
export const DAEMON_CLS = { '活': 'ops-ok', '停': 'ops-bad', '已停': 'ops-bad', '窗口外': 'ops-idle', '休市待机': 'ops-idle', '已退役': 'ops-idle', '未知': 'ops-idle' };
export const FRESH_CLS = { '新鲜': 'ops-ok', '陈旧': 'ops-bad', '待更新': 'ops-warn', '未知': 'ops-idle' };

const ESC_M = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC_M[c]);
const dash = (v) => (v === null || v === undefined || v === '' ? '—' : String(v));
const pill = (text, cls) => `<span class="ops-pill ${esc(cls || 'ops-idle')}">${esc(text == null || text === '' ? '—' : text)}</span>`;
const redPill = (row) => (row && row.redline ? ' <span class="ops-pill ops-red" title="交易链红线：只显示状态，严禁手动触发">红线</span>' : '');
const desc = (text) => (text ? `<div class="ops-desc" title="${esc(text)}">${esc(text)}</div>` : '');

function buildEffectiveManual(opsMeta, topoNodes, topoMeta) {
  const manual = Object.assign({}, SAFE_MAINTENANCE_TASKS, (opsMeta && opsMeta.manual && opsMeta.manual.enabled) || {}, (topoMeta && topoMeta.manual_enabled) || {});
  for (const key of Object.keys(manual)) if (isRedlineTask(key)) delete manual[key];
  for (const n of topoNodes || []) if (n && n.kind === 'task' && n.name && n.redline) delete manual[n.name];
  return manual;
}

function buildNodeLookup(nodes) {
  const byId = new Map(), byName = new Map(), nodeById = new Map(), artifactToHub = new Map();
  for (const n of nodes || []) {
    if (!n || !n.id) continue;
    nodeById.set(n.id, n); byId.set(n.id, n.id);
    if (n.name) byName.set(n.name, n.id);
    if (n.title) byName.set(n.title, n.id);
    if (n.reg_id) byId.set(n.reg_id, n.id);
    for (const ch of (n.metrics && Array.isArray(n.metrics.children)) ? n.metrics.children : []) {
      if (ch && ch.key) artifactToHub.set(ch.key, n.id);
    }
  }
  return { byId, byName, nodeById, artifactToHub };
}

function resolveRowNodeId(lookup, item, kind) {
  if (!item) return '';
  if (kind === 'fresh') {
    const k = item.key || '';
    return lookup.byId.has('artifact:' + k) ? 'artifact:' + k : (lookup.artifactToHub.get(k) || lookup.byName.get(item.label || k) || '');
  }
  return (item.id && lookup.byId.get(item.id)) || (item.name && lookup.byName.get(item.name)) || '';
}

function makeTable(title, headers, rows, wrapClass) {
  const sec = Object.assign(document.createElement('div'), { className: 'ops-sec' });
  const t = Object.assign(document.createElement('div'), { className: 'ops-sec-t', innerHTML: `<span>${esc(title)}</span><span class="ops-pill">${esc(rows.length)} 项</span>` });
  const wrap = Object.assign(document.createElement('div'), { className: wrapClass || 'ops-wrap' });
  const table = Object.assign(document.createElement('table'), { className: 'ops-table' });
  const thead = document.createElement('thead'), htr = document.createElement('tr');
  for (const h of headers) { const th = document.createElement('th'); th.textContent = h; htr.append(th); }
  thead.append(htr);
  const tbody = document.createElement('tbody');
  for (const row of rows) {
    const tr = document.createElement('tr');
    if (row.focusId) tr.setAttribute('data-focus-node', row.focusId);
    for (const c of row.cells) { const td = document.createElement('td'); td.innerHTML = c == null ? '—' : String(c); tr.append(td); }
    tbody.append(tr);
  }
  table.append(thead, tbody); wrap.append(table); sec.append(t, wrap);
  return sec;
}

function normFreshList(raw) {
  if (Array.isArray(raw)) return raw;
  if (raw && typeof raw === 'object') {
    return Object.entries(raw).map(([k, v]) => {
      const o = v && typeof v === 'object' ? v : {};
      return Object.assign({ key: k, label: o.label || k, state: o.state || (o.exists ? '新鲜' : '未知'),
                             latest: o.latest || (o.mtime ? String(o.mtime).slice(0, 10) : null) }, o);
    });
  }
  return [];
}

export function renderAlerts(opsDoc, opts = {}) {
  const frag = document.createDocumentFragment(), d = opsDoc || {}, m = d.meta || {}, cov = m.coverage || {};
  const tasks = Array.isArray(d.tasks) ? d.tasks : [], daemons = Array.isArray(d.daemons) ? d.daemons : [];
  const fresh = normFreshList(d.freshness), topoNodes = opts.nodes || [];
  const runningKeys = opts.runningKeys || null, activeLogNodeId = opts.activeLogNodeId || '';
  const lookup = buildNodeLookup(topoNodes), manual = buildEffectiveManual(m, topoNodes, opts.meta);
  const pcFailedSteps = getPostCloseFailedSteps(opts.meta || m), attn = [];

  for (const x of tasks.filter((r) => r.active !== false)) {
    if (x.status !== '失败' && x.status !== '未知') continue;
    const nodeId = 'task:' + x.name, node = lookup.nodeById.get(nodeId);
    const redline = isRedlineTask(x) || Boolean(node && node.redline);
    let detail = x.status === '失败' ? `结果码 ${dash(x.last_result)}，最后运行 ${dash(x.last_run)}` : (x.reg_status || '');
    if (x.name === 'OH_PostCloseChain' && pcFailedSteps.length) {
      detail += ` · 失败步：${pcFailedSteps.slice(0, 3).join('、')}${pcFailedSteps.length > 3 ? ` 等 ${pcFailedSteps.length} 步` : ''}`;
    }
    attn.push({
      k: x.status === '失败' ? '任务失败' : '任务判不了状态', t: x.name, title: x.title || x.name, v: detail, nodeId,
      canRun: x.status === '失败' && !redline && Object.prototype.hasOwnProperty.call(manual, x.name),
      runKey: x.name, isRunning: x.status === '运行中' || String(x.state || '').toLowerCase() === 'running' || Boolean(runningKeys && runningKeys.has(x.name)),
      redline, hasLog: Boolean((node && node.metrics && node.metrics.has_log === true) || KNOWN_LOG_TASK_NAMES.has(x.name) || x.log_path),
    });
  }
  for (const x of daemons.filter((r) => r.active !== false)) {
    if (isDaemonIdleAfterHours(x, m)) continue;
    const nodeId = 'daemon:' + x.name, node = lookup.nodeById.get(nodeId);
    const isDown = ['停', '已停', 'DOWN'].includes(x.status);
    if (!isDown && x.status !== '未知') continue;
    attn.push({
      k: isDown ? '常驻已停' : '常驻判不了状态', t: x.name, title: x.title || x.name, v: isDown ? (x.reg_status || '') : '',
      nodeId, redline: Boolean(x.redline || (node && node.redline)),
      hasLog: Boolean((node && node.metrics && node.metrics.has_log === true) || x.log_path),
    });
  }
  for (const x of fresh) {
    if (x.state === '陈旧') {
      attn.push({ k: '数据陈旧', t: x.label || x.key, v: `最新 ${dash(x.latest)}（${x.cadence === 'weekly' ? '周更' : '日更'}）`, nodeId: resolveRowNodeId(lookup, x, 'fresh') });
    }
  }
  if (attn.length) {
    const box = Object.assign(document.createElement('div'), { className: 'ops-red-card ops-attn pv-card' });
    const rowsHtml = attn.slice(0, 12).map((a) => {
      const runBtn = a.canRun && !a.redline ? (a.isRunning
        ? '<button type="button" class="ops-btn is-rerun" disabled title="重跑中">重跑中…</button>'
        : `<button type="button" class="ops-btn is-rerun" data-run="${esc(a.runKey)}" title="一键重跑该失败任务（幂等）">一键重跑</button>`) : '';
      const logBtn = a.hasLog && a.nodeId
        ? `<button type="button" class="ops-btn subtle${activeLogNodeId === a.nodeId ? ' active' : ''}" data-open-log="${esc(a.nodeId)}" data-log-title="${esc(a.title || a.t)}">查看日志</button>` : '';
      const redTag = a.redline ? '<span class="ops-pill ops-red" title="交易链红线：只显示状态，严禁手动触发">红线</span>' : '';
      return `<div class="ops-attn-row"><div class="ops-attn-info"><span class="ops-pill ops-bad">${esc(a.k)}</span><button type="button" class="ops-attn-title"${a.nodeId ? ` data-select-node="${esc(a.nodeId)}"` : ''}>${esc(a.t)}</button>${a.v ? `<span class="ops-src">${esc(a.v)}</span>` : ''}</div><div class="ops-attn-acts">${redTag}${runBtn}${logBtn}</div></div>`;
    }).join('');
    box.innerHTML = `<h3>要处理（${attn.length}）</h3><div class="ops-attn-list">${rowsHtml}${attn.length > 12 ? `<div class="ops-src">…共 ${attn.length} 项，余下见下表</div>` : ''}</div>`;
    frag.append(box);
  }
  if (m.registry_ok === false) {
    const box = Object.assign(document.createElement('div'), { className: 'ops-red-card pv-card' });
    box.innerHTML = `<h3>⚠ 登记册解析失败（监控对象清单唯一源不可用）</h3><div class="kv"><b>错误</b>${esc(dash(m.registry_error))}</div><div class="kv">清单唯一源 = OH-Works/自动化治理/登记册（automation_registry.json / A0/A1/A2）；解析失败时不返回清单，请先修复登记册格式。</div>`;
    frag.append(box);
  }
  const covMsgs = [
    (cov.tasks_unknown || []).length ? '计划任务判不了状态：' + cov.tasks_unknown.join('、') : '',
    (cov.daemons_unknown || []).length ? '常驻判不了状态：' + cov.daemons_unknown.join('、') : '',
    (cov.daemons_unregistered || []).length ? 'run_daemons.DAEMONS 有而登记册未登（漏登）：' + cov.daemons_unregistered.join('、') : '',
  ].filter(Boolean);
  if (covMsgs.length) {
    const box = Object.assign(document.createElement('div'), { className: 'ops-red-card pv-card', innerHTML: `<h3>覆盖度告警</h3><div class="kv">${esc(covMsgs.join('；'))}</div>` });
    frag.append(box);
  }
  return frag;
}

export function renderClassicTables(opsDoc, topoNodes, opts = {}) {
  const frag = document.createDocumentFragment(), d = opsDoc || {}, m = d.meta || {};
  const tasks = Array.isArray(d.tasks) ? d.tasks : [], daemons = Array.isArray(d.daemons) ? d.daemons : [];
  const fresh = normFreshList(d.freshness);
  const tActive = tasks.filter((x) => x.active !== false), tRetired = tasks.filter((x) => x.active === false);
  const dActive = daemons.filter((x) => x.active !== false), dRetired = daemons.filter((x) => x.active === false);
  const lookup = buildNodeLookup(topoNodes), manual = buildEffectiveManual(m, topoNodes, opts.meta);
  const runningKeys = opts.runningKeys || null, activeLogNodeId = opts.activeLogNodeId || '';

  const taskRows = tActive.map((x) => {
    const focusId = resolveRowNodeId(lookup, x, 'task') || ('task:' + x.name), taskNode = lookup.nodeById.get(focusId), acts = [];
    const canRun = !x.redline && Object.prototype.hasOwnProperty.call(manual, x.name);
    if (canRun && !isRedlineTask(x)) {
      const running = x.status === '运行中' || String(x.state || '').toLowerCase() === 'running';
      if (runningKeys && runningKeys.has(x.name)) acts.push('<button class="ops-btn is-rerun" type="button" disabled title="重跑请求已提交">重跑中…</button>');
      else if (running) acts.push('<button class="ops-btn" type="button" disabled title="任务运行中，按钮不可用">运行中…</button>');
      else if (x.status === '失败') acts.push(`<button class="ops-btn is-rerun" type="button" data-run="${esc(x.name)}" title="一键重跑该失败任务（幂等）">重跑</button>`);
      else acts.push(`<button class="ops-btn" type="button" data-run="${esc(x.name)}" title="${esc(manual[x.name] || '手动更新')}（幂等）">手动更新</button>`);
    }
    if ((taskNode && taskNode.metrics && taskNode.metrics.has_log === true) || KNOWN_LOG_TASK_NAMES.has(x.name)) {
      acts.push(`<button class="ops-btn subtle${activeLogNodeId === focusId ? ' active' : ''}" type="button" data-open-log="${esc(focusId)}" data-log-title="${esc(x.title || x.name)}">查看日志</button>`);
    }
    return {
      focusId: resolveRowNodeId(lookup, x, 'task'),
      cells: [
        pill(x.status, TASK_CLS[x.status]),
        `<div class="ops-name">${esc(x.name)}${redPill(x)}</div><div class="ops-src">${esc(dash(x.id))} · ${esc(dash(x.group))}</div>${desc(x.desc || x.title)}`,
        `<span class="ops-mono">${esc(dash(x.last_run))}</span>`,
        `<span class="ops-mono">${esc(x.last_result == null ? '—' : String(x.last_result))}</span>`,
        `<span class="ops-mono">${esc(dash(x.next_run))}</span>`,
        acts.length ? `<div class="ops-cell-acts">${acts.join('')}</div>` : '',
      ],
    };
  });
  frag.append(makeTable('计划任务·现役（跑没跑 / 成功没 / 最后运行）', ['状态', '任务', '最后运行', '结果码', '下次运行', '操作'], taskRows, 'ops-wrap'));

  const daemonRows = dActive.map((x) => {
    const isIdle = isDaemonIdleAfterHours(x, m);
    return {
      focusId: resolveRowNodeId(lookup, x, 'daemon'),
      cells: [
        pill(isIdle ? (x.status === '窗口外' ? '窗口外' : '休市待机') : x.status, isIdle ? 'ops-idle' : (DAEMON_CLS[x.status] || 'ops-idle')),
        `<div class="ops-name">${esc(x.name)}${redPill(x)}</div><div class="ops-src">${esc(dash(x.id))} · ${esc(dash(x.group))}</div>${desc(x.desc || x.title)}`,
        `<span class="ops-mono">${esc(x.pid == null ? '—' : String(x.pid))}</span>`,
        `<span class="ops-mono">${esc(dash(x.signal))}</span>`,
        `<span class="ops-src">${esc(x.watchdog || (x.probe === true ? '端口通' : '—'))}</span>`,
      ],
    };
  });
  frag.append(makeTable('常驻进程·现役（活 / 停 / 窗口外）', ['状态', '进程', 'PID', '最后活跃', 'watchdog'], daemonRows, 'ops-wrap'));

  const freshRows = fresh.map((x) => ({
    focusId: resolveRowNodeId(lookup, x, 'fresh'),
    cells: [
      pill(x.state, FRESH_CLS[x.state]), esc(x.label || x.key || ''),
      `<span class="ops-mono">${esc(dash(x.latest))}</span>`,
      `<span class="ops-src">${esc(x.source || '')}${x.cadence === 'weekly' ? ' · 周更' : ''}</span>`,
    ],
  }));
  frag.append(makeTable('数据新鲜度（最新数据日 vs 最近交易日）', ['状态', '数据源', '最新数据日', '来源'], freshRows, 'ops-wrap'));

  if (tRetired.length || dRetired.length) {
    const det = Object.assign(document.createElement('details'), { className: 'ops-retired' });
    const sm = Object.assign(document.createElement('summary'), { textContent: `已停用 / 已退役（${tRetired.length + dRetired.length}）· 只留痕，不探活、不计入告警` });
    det.append(sm);
    const mkRet = (arr, kindLbl) => arr.map((x) => ({
      focusId: '', cells: [pill('已退役', 'ops-idle'), `<div class="ops-name">${esc(x.name)}${redPill(x)}</div><div class="ops-src">${esc(dash(x.id))} · ${kindLbl} · 登记：${esc(dash(x.reg_status))}</div>`],
    }));
    det.append(makeTable('退役对象（登记册状态列非现役）', ['状态', '对象'], [...mkRet(tRetired, '计划任务'), ...mkRet(dRetired, '常驻进程')], 'ops-retired-wrap'));
    frag.append(det);
  }
  const foot = Object.assign(document.createElement('div'), {
    className: 'ops-foot',
    textContent: '口径：现役/退役以自动化登记册（automation_registry.json / A1/A2）「状态」列为唯一源（停用/退役/已删/历史 → 折叠区，不探活）；任务状态取 Windows 计划任务（运行中 / 成功 / 失败 / 未跑 / 未知），结果码 267009=正在跑、不计失败；常驻按 WMI 命令行匹配登记册路径片段 + watchdog 快照交叉印证 + 端口兜底；盘中专用常驻在非交易时段（或 watchdog=IDLE）停机归一为「休市待机」/「窗口外」正常态；数据新鲜度＝数据日 vs 最近交易日（周更源允许 7 天滞后），交易日 17:00 前滞后一天标「待更新」。红线任务只显示、不可手动触发；「一键重跑 / 手动更新」仅对非红线数据与维护白名单开放（schtasks /run，幂等 + 锁与冷却保护）。',
  });
  frag.append(foot);
  return frag;
}
