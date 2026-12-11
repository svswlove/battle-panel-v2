// 后台经典明细表 + 告警红卡 + 已退役折叠区 + 口径脚注（点击行可联动聚焦关系图节点）。

// 状态 → 胶囊配色。键与后端返回值逐字对应。
// 成败语义：成功/活/新鲜 = 绿系（--down），失败/停/陈旧 = 红系（--up），未跑/待更新 = 黄系，
// 运行中 = 强调色，停用/已退役/窗口外 = 灰（正常态，不是故障）。
export const TASK_CLS = { '成功': 'ops-ok', '失败': 'ops-bad', '未跑': 'ops-warn', '运行中': 'ops-run', '停用': 'ops-idle', '已退役': 'ops-idle', '未知': 'ops-idle' };
export const DAEMON_CLS = { '活': 'ops-ok', '停': 'ops-bad', '窗口外': 'ops-idle', '已退役': 'ops-idle', '未知': 'ops-idle' };
export const FRESH_CLS = { '新鲜': 'ops-ok', '陈旧': 'ops-bad', '待更新': 'ops-warn', '未知': 'ops-idle' };

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

function dash(v) {
  return v === null || v === undefined || v === '' ? '—' : String(v);
}

function pill(text, cls) {
  return '<span class="ops-pill ' + esc(cls || 'ops-idle') + '">' + esc(text == null || text === '' ? '—' : text) + '</span>';
}

function redPill(row) {
  return row && row.redline
    ? ' <span class="ops-pill ops-red" title="交易链红线：只显示状态，严禁手动触发">红线</span>'
    : '';
}

function desc(text) {
  return text ? '<div class="ops-desc" title="' + esc(text) + '">' + esc(text) + '</div>' : '';
}

function buildNodeLookup(nodes) {
  const byId = new Map();
  const byName = new Map();
  const artifactToHub = new Map();
  for (const n of nodes || []) {
    if (!n || !n.id) continue;
    byId.set(n.id, n.id);
    if (n.name) byName.set(n.name, n.id);
    if (n.title) byName.set(n.title, n.id);
    if (n.reg_id) byId.set(n.reg_id, n.id);
    const children = (n.metrics && Array.isArray(n.metrics.children)) ? n.metrics.children : [];
    for (const ch of children) {
      if (ch && ch.key) artifactToHub.set(ch.key, n.id);
    }
  }
  return { byId, byName, artifactToHub };
}

function resolveRowNodeId(lookup, item, kind) {
  if (!item) return '';
  if (kind === 'fresh') {
    const k = item.key || '';
    if (lookup.byId.has('artifact:' + k)) return 'artifact:' + k;
    if (lookup.artifactToHub.has(k)) return lookup.artifactToHub.get(k);
    return lookup.byName.get(item.label || k) || '';
  }
  if (item.id && lookup.byId.has(item.id)) return lookup.byId.get(item.id);
  if (item.name && lookup.byName.has(item.name)) return lookup.byName.get(item.name);
  return '';
}

function makeTable(title, headers, rows, wrapClass) {
  const sec = document.createElement('div');
  sec.className = 'ops-sec';
  const t = document.createElement('div');
  t.className = 'ops-sec-t';
  t.textContent = title + '（' + rows.length + '）';
  const wrap = document.createElement('div');
  wrap.className = wrapClass || 'ops-wrap';
  const table = document.createElement('table');
  table.className = 'ops-table';
  const thead = document.createElement('thead');
  const htr = document.createElement('tr');
  for (const h of headers) {
    const th = document.createElement('th');
    th.textContent = h;
    htr.append(th);
  }
  thead.append(htr);
  const tbody = document.createElement('tbody');
  for (const row of rows) {
    const tr = document.createElement('tr');
    if (row.focusId) tr.setAttribute('data-focus-node', row.focusId);
    for (const c of row.cells) {
      const td = document.createElement('td');
      td.innerHTML = c == null ? '—' : String(c);
      tr.append(td);
    }
    tbody.append(tr);
  }
  table.append(thead, tbody);
  wrap.append(table);
  sec.append(t, wrap);
  return sec;
}

/**
 * 渲染红卡（登记册解析失败 / 覆盖度告警）与要处理清单。
 */
export function renderAlerts(opsDoc) {
  const frag = document.createDocumentFragment();
  const d = opsDoc || {};
  const m = d.meta || {};
  const cov = m.coverage || {};
  const tasks = d.tasks || [];
  const daemons = d.daemons || [];
  const fresh = d.freshness || [];
  const tActive = tasks.filter((x) => x.active !== false);
  const dActive = daemons.filter((x) => x.active !== false);

  const attn = [];
  tActive.forEach((x) => {
    if (x.status === '失败') attn.push({ k: '任务失败', t: x.name, v: '结果码 ' + dash(x.last_result) + '，最后运行 ' + dash(x.last_run) });
    else if (x.status === '未知') attn.push({ k: '任务判不了状态', t: x.name, v: x.reg_status || '' });
  });
  dActive.forEach((x) => {
    if (x.status === '停') attn.push({ k: '常驻已停', t: x.name, v: x.reg_status || '' });
    else if (x.status === '未知') attn.push({ k: '常驻判不了状态', t: x.name, v: '' });
  });
  fresh.forEach((x) => {
    if (x.state === '陈旧') {
      attn.push({
        k: '数据陈旧', t: x.label || x.key,
        v: '最新 ' + dash(x.latest) + '（' + (x.cadence === 'weekly' ? '周更' : '日更') + '）',
      });
    }
  });

  if (attn.length) {
    const box = document.createElement('div');
    box.className = 'ops-red-card ops-attn';
    const li = attn.slice(0, 12).map((a) => '<li><b>' + esc(a.k) + '</b> ' + esc(a.t)
      + (a.v ? '<span class="ops-src"> · ' + esc(a.v) + '</span>' : '') + '</li>').join('');
    box.innerHTML = '<h3>要处理（' + attn.length + '）</h3><ul>' + li
      + (attn.length > 12 ? '<li>…共 ' + attn.length + ' 项，余下见下表</li>' : '') + '</ul>';
    frag.append(box);
  }

  // 红卡 1：登记册解析失败
  if (m.registry_ok === false) {
    const box = document.createElement('div');
    box.className = 'ops-red-card';
    box.innerHTML = '<h3>⚠ 登记册解析失败（监控对象清单唯一源不可用）</h3>'
      + '<div class="kv"><b>错误</b>' + esc(dash(m.registry_error)) + '</div>'
      + '<div class="kv">清单唯一源 = OH-Works/自动化治理/登记册（automation_registry.json / A0/A1/A2）；'
      + '解析失败时不返回清单，请先修复登记册格式。</div>';
    frag.append(box);
  }

  // 红卡 2：覆盖度告警
  const covMsgs = [];
  if ((cov.tasks_unknown || []).length) covMsgs.push('计划任务判不了状态：' + cov.tasks_unknown.join('、'));
  if ((cov.daemons_unknown || []).length) covMsgs.push('常驻判不了状态：' + cov.daemons_unknown.join('、'));
  if ((cov.daemons_unregistered || []).length) {
    covMsgs.push('run_daemons.DAEMONS 有而登记册未登（漏登）：' + cov.daemons_unregistered.join('、'));
  }
  if (covMsgs.length) {
    const box = document.createElement('div');
    box.className = 'ops-red-card';
    box.innerHTML = '<h3>覆盖度告警</h3><div class="kv">' + esc(covMsgs.join('；')) + '</div>';
    frag.append(box);
  }

  return frag;
}

/**
 * 渲染经典 3 张明细表 + 已退役折叠区 + 口径脚注。
 */
export function renderClassicTables(opsDoc, topoNodes) {
  const frag = document.createDocumentFragment();
  const d = opsDoc || {};
  const m = d.meta || {};
  const tasks = d.tasks || [];
  const daemons = d.daemons || [];
  const fresh = d.freshness || [];
  const tActive = tasks.filter((x) => x.active !== false);
  const tRetired = tasks.filter((x) => x.active === false);
  const dActive = daemons.filter((x) => x.active !== false);
  const dRetired = daemons.filter((x) => x.active === false);

  const lookup = buildNodeLookup(topoNodes);
  const manual = (m.manual && m.manual.enabled) || {};

  // 表 1：计划任务·现役（红线任务不出按钮）
  const taskRows = tActive.map((x) => {
    const canRun = !x.redline && Object.prototype.hasOwnProperty.call(manual, x.name);
    let act = '';
    if (canRun) {
      const running = x.status === '运行中' || String(x.state || '').toLowerCase() === 'running';
      act = running
        ? '<button class="ops-btn" type="button" disabled title="任务运行中，按钮不可用">运行中…</button>'
        : '<button class="ops-btn" type="button" data-run="' + esc(x.name) + '" title="'
          + esc(manual[x.name]) + '（幂等）">手动更新</button>';
    }
    return {
      focusId: resolveRowNodeId(lookup, x, 'task'),
      cells: [
        pill(x.status, TASK_CLS[x.status]),
        '<div class="ops-name">' + esc(x.name) + redPill(x) + '</div>'
          + '<div class="ops-src">' + esc(dash(x.id)) + ' · ' + esc(dash(x.group)) + '</div>' + desc(x.desc || x.title),
        '<span class="ops-mono">' + esc(dash(x.last_run)) + '</span>',
        '<span class="ops-mono">' + esc(x.last_result === null || x.last_result === undefined ? '—' : String(x.last_result)) + '</span>',
        '<span class="ops-mono">' + esc(dash(x.next_run)) + '</span>',
        act,
      ],
    };
  });
  frag.append(makeTable('计划任务·现役（跑没跑 / 成功没 / 最后运行）',
    ['状态', '任务', '最后运行', '结果码', '下次运行', '操作'], taskRows, 'ops-wrap'));

  // 表 2：常驻进程·现役
  const daemonRows = dActive.map((x) => ({
    focusId: resolveRowNodeId(lookup, x, 'daemon'),
    cells: [
      pill(x.status, DAEMON_CLS[x.status]),
      '<div class="ops-name">' + esc(x.name) + redPill(x) + '</div>'
        + '<div class="ops-src">' + esc(dash(x.id)) + ' · ' + esc(dash(x.group)) + '</div>' + desc(x.desc || x.title),
      '<span class="ops-mono">' + esc(x.pid == null ? '—' : String(x.pid)) + '</span>',
      '<span class="ops-mono">' + esc(dash(x.signal)) + '</span>',
      '<span class="ops-src">' + esc(x.watchdog || (x.probe === true ? '端口通' : '—')) + '</span>',
    ],
  }));
  frag.append(makeTable('常驻进程·现役（活 / 停 / 窗口外）',
    ['状态', '进程', 'PID', '最后活跃', 'watchdog'], daemonRows, 'ops-wrap'));

  // 表 3：数据新鲜度
  const freshRows = fresh.map((x) => ({
    focusId: resolveRowNodeId(lookup, x, 'fresh'),
    cells: [
      pill(x.state, FRESH_CLS[x.state]),
      esc(x.label || x.key || ''),
      '<span class="ops-mono">' + esc(dash(x.latest)) + '</span>',
      '<span class="ops-src">' + esc(x.source || '') + (x.cadence === 'weekly' ? ' · 周更' : '') + '</span>',
    ],
  }));
  frag.append(makeTable('数据新鲜度（最新数据日 vs 最近交易日）',
    ['状态', '数据源', '最新数据日', '来源'], freshRows, 'ops-wrap'));

  // 已停用 / 已退役折叠区（默认收起；使用 .ops-retired-wrap 不改变 3 张现役表 .ops-wrap 计数）
  if (tRetired.length || dRetired.length) {
    const det = document.createElement('details');
    det.className = 'ops-retired';
    const sm = document.createElement('summary');
    sm.textContent = '已停用 / 已退役（' + (tRetired.length + dRetired.length)
      + '）· 只留痕，不探活、不计入告警';
    det.append(sm);
    const rows = [];
    tRetired.forEach((x) => rows.push({
      focusId: '',
      cells: [
        pill('已退役', 'ops-idle'),
        '<div class="ops-name">' + esc(x.name) + redPill(x) + '</div>'
          + '<div class="ops-src">' + esc(dash(x.id)) + ' · 计划任务 · 登记：' + esc(dash(x.reg_status)) + '</div>',
      ],
    }));
    dRetired.forEach((x) => rows.push({
      focusId: '',
      cells: [
        pill('已退役', 'ops-idle'),
        '<div class="ops-name">' + esc(x.name) + redPill(x) + '</div>'
          + '<div class="ops-src">' + esc(dash(x.id)) + ' · 常驻进程 · 登记：' + esc(dash(x.reg_status)) + '</div>',
      ],
    }));
    det.append(makeTable('退役对象（登记册状态列非现役）', ['状态', '对象'], rows, 'ops-retired-wrap'));
    frag.append(det);
  }

  // 口径脚注
  const foot = document.createElement('div');
  foot.className = 'ops-foot';
  foot.textContent = '口径：现役/退役以自动化登记册（automation_registry.json / A1/A2）「状态」列为唯一源（停用/退役/已删/历史 → 折叠区，不探活）；'
    + '任务状态取 Windows 计划任务（运行中 / 成功 / 失败 / 未跑 / 未知），结果码 267009=正在跑、不计失败；'
    + '常驻按 WMI 命令行匹配登记册路径片段 + watchdog 快照交叉印证 + 端口兜底；'
    + '交易窗口外标「窗口外」属正常态；数据新鲜度＝数据日 vs 最近交易日（周更源允许 7 天滞后），'
    + '交易日 17:00 前滞后一天标「待更新」。'
    + '红线任务只显示、不可手动触发；「手动更新」仅对数据类白名单（schtasks /run，幂等 + 运行中禁用）。';
  frag.append(foot);

  return frag;
}
