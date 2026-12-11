// 后台卡片 · 7 天健康热力条 + 只读日志抽屉 + Hana AI 班次实时回执视图（纯函数 summarizeHeatmap7d 零 DOM）。

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

function dash(v) {
  return v === null || v === undefined || v === '' ? '—' : String(v);
}

const HM_STATUS_ZH = {
  ok: '正常',
  warn: '告警',
  error: '异常',
  idle: '静默',
  none: '无记录',
};

const HANA_STATUS_META = {
  success: { label: '成功', cls: 'ops-ok' },
  ok: { label: '成功', cls: 'ops-ok' },
  error: { label: '失败', cls: 'ops-bad' },
  failed: { label: '失败', cls: 'ops-bad' },
  running: { label: '运行中', cls: 'ops-run' },
  never: { label: '未运行', cls: 'ops-idle' },
  unknown: { label: '未知', cls: 'ops-idle' },
};

function normHmStatus(st) {
  const s = String(st || 'none').toLowerCase();
  if (s === 'ok' || s === 'warn' || s === 'error' || s === 'idle') return s;
  return 'none';
}

/**
 * 纯函数：统计近 7 天健康热力条摘要（零 DOM 依赖，支持 Node 单测）。
 */
export function summarizeHeatmap7d(history7d) {
  const list = Array.isArray(history7d) ? history7d : [];
  let ok = 0;
  let warn = 0;
  let error = 0;
  let idle = 0;
  let none = 0;

  for (const item of list) {
    const st = normHmStatus(item && item.status);
    if (st === 'ok') ok += 1;
    else if (st === 'warn') warn += 1;
    else if (st === 'error') error += 1;
    else if (st === 'idle') idle += 1;
    else none += 1;
  }

  const recorded = ok + warn + error + idle;

  // 从最近有记录的一天倒数连续异常天数（跳过末尾尚未运行的 none）
  let consecutiveErrors = 0;
  let seenRecord = false;
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const st = normHmStatus(list[i] && list[i].status);
    if (!seenRecord && st === 'none') continue;
    seenRecord = true;
    if (st === 'error') consecutiveErrors += 1;
    else break;
  }

  let label = '近 7 天：无记录';
  if (recorded > 0) {
    const parts = [];
    if (ok > 0) parts.push(`${ok} 正常`);
    if (error > 0) parts.push(`${error} 异常`);
    if (warn > 0) parts.push(`${warn} 告警`);
    if (idle > 0) parts.push(`${idle} 静默`);
    label = `近 7 天：${parts.join(' · ')}`;
  }

  const streakLabel = consecutiveErrors >= 2 ? `连错 ${consecutiveErrors} 天` : '';
  return {
    total: list.length,
    ok,
    warn,
    error,
    idle,
    none,
    recorded,
    consecutiveErrors,
    label,
    streakLabel,
    hasAlert: error >= 2,
  };
}

/**
 * 格式化耗时（秒 → 10m 48s / 45.2s / 1h 2m 3s）。
 */
export function formatDuration(seconds) {
  if (seconds === null || seconds === undefined || seconds === '') return '—';
  const n = Number(seconds);
  if (!Number.isFinite(n) || n < 0) return '—';
  if (n < 60) {
    return n < 10 && n !== Math.floor(n) ? `${n.toFixed(1)}s` : `${Math.round(n)}s`;
  }
  const totalSec = Math.round(n);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  if (h > 0) return `${h}h ${m}m${s ? ` ${s}s` : ''}`;
  return s ? `${m}m ${s}s` : `${m}m`;
}

/**
 * 格式化字节数（B / KB / MB）。
 */
export function formatBytes(bytes) {
  if (bytes === null || bytes === undefined || bytes === '') return '—';
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return '—';
  if (n < 1024) return `${Math.round(n)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function shortDate(d) {
  const s = String(d || '');
  return s.length >= 10 ? s.slice(5, 10) : s;
}

/**
 * 渲染 7 天健康热力条（旧→今，7 格方阵 + 起止日期 + 悬停明细 + 统计胶囊）。
 */
export function renderHeatmap7d(history7d, opts = {}) {
  const list = Array.isArray(history7d) ? history7d : [];
  if (!list.length) return '';
  const summary = summarizeHeatmap7d(list);
  const firstDate = shortDate(list[0] && list[0].date);
  const lastDate = shortDate(list[list.length - 1] && list[list.length - 1].date);

  const cells = list.map((item) => {
    const st = normHmStatus(item && item.status);
    const dt = (item && item.date) || '';
    const detail = (item && item.detail) ? ` · ${item.detail}` : '';
    const tip = `${dt} · ${HM_STATUS_ZH[st] || st}${detail}`;
    return `<span class="ops-hm-cell hm-${st}" title="${esc(tip)}" aria-label="${esc(tip)}"></span>`;
  }).join('');

  const statCls = summary.error > 0 ? ' is-bad' : (summary.warn > 0 ? ' is-warn' : (summary.ok > 0 ? ' is-ok' : ''));
  const streakHtml = summary.streakLabel
    ? `<span class="ops-hm-streak">${esc(summary.streakLabel)}</span>`
    : '';

  return `<div class="ops-hm${opts.compact ? ' is-compact' : ''}">`
    + `<div class="ops-hm-bar">`
      + `<span class="ops-hm-date">${esc(firstDate)}</span>`
      + `<div class="ops-hm-cells" role="img" aria-label="${esc(summary.label)}">${cells}</div>`
      + `<span class="ops-hm-date">${esc(lastDate)}</span>`
    + `</div>`
    + `<div class="ops-hm-stats">`
      + `<span class="ops-hm-stat${statCls}">${esc(summary.label)}</span>`
      + streakHtml
    + `</div>`
    + `</div>`;
}

/**
 * 渲染 Hana AI 定时班次实时回执列表（用于 entry:hana_jobs 详情面板，流式展开，零内部滚动条）。
 */
export function renderHanaJobsPanel(node, meta, activeLogNodeId) {
  const children = node && node.metrics && Array.isArray(node.metrics.children) ? node.metrics.children : [];
  const hs = meta && meta.hana_summary && typeof meta.hana_summary === 'object' ? meta.hana_summary : null;
  const hdrMeta = hs
    ? `共 ${hs.total ?? children.length} 班次 · 启用 ${hs.enabled ?? 0} · 正常 ${hs.ok ?? 0}`
      + (hs.failed ? ` · 异常 ${hs.failed}` : '')
      + (hs.source_ok === false ? ' · 未发现本地 Hana 目录' : '')
    : `${children.length} 班次`;

  if (!children.length) {
    return `<div class="ops-sub-title">Hana 定时班次回执（${esc(hdrMeta)}）</div>`
      + `<div class="ops-src">暂无 Hana 定时班次记录。</div>`;
  }

  const cards = children.map((job) => {
    const title = job.label || job.title || job.name || job.id || '未命名班次';
    const stKey = String(job.last_status || 'unknown').toLowerCase();
    const stMeta = HANA_STATUS_META[stKey] || HANA_STATUS_META.unknown;
    const isEnabled = job.enabled !== false;
    const errs = Number(job.consecutive_errors || 0);
    const logNodeId = job.log_node_id || (job.id && String(job.id).startsWith('studio_job_') ? `hana:${job.id}` : '');
    const canLog = Boolean(logNodeId && job.has_log !== false);
    const isLogAct = Boolean(activeLogNodeId && activeLogNodeId === logNodeId);
    const cardCls = (errs > 0 || stKey === 'error' || stKey === 'failed') ? ' is-bad' : (!isEnabled ? ' is-off' : '');

    const hmHtml = Array.isArray(job.history_7d) && job.history_7d.length
      ? renderHeatmap7d(job.history_7d, { compact: true })
      : '';

    return `<div class="ops-hana-card${cardCls}">`
      + `<div class="ops-hana-hd">`
        + `<span class="ops-hana-name">${esc(title)}</span>`
        + `<div class="ops-hana-badges">`
          + (job.reg_id ? `<span class="ops-ins-id">${esc(job.reg_id)}</span>` : '')
          + (job.actor ? `<span class="ops-pill ops-idle">${esc(job.actor)}</span>` : '')
          + `<span class="ops-pill ${isEnabled ? 'ops-ok' : 'ops-idle'}">${isEnabled ? '启用' : '停用'}</span>`
          + `<span class="ops-pill ${stMeta.cls}">${esc(stMeta.label)}</span>`
          + (errs > 0 ? `<span class="ops-pill ops-bad">连错 ${esc(errs)} 次</span>` : '')
        + `</div>`
      + `</div>`
      + `<div class="ops-hana-meta">`
        + `<span><b>周期</b> ${esc(dash(job.schedule))}</span>`
        + `<span><b>末次运行</b> <span class="ops-mono">${esc(dash(job.last_run))}</span></span>`
        + `<span><b>耗时</b> <span class="ops-mono">${esc(formatDuration(job.last_duration_s))}</span></span>`
        + `<span><b>下次运行</b> <span class="ops-mono">${esc(dash(job.next_run))}</span></span>`
      + `</div>`
      + hmHtml
      + `<div class="ops-hana-foot">`
        + `<span class="ops-src">${esc(job.id || '')}</span>`
        + (canLog
          ? `<button type="button" class="ops-btn subtle${isLogAct ? ' active' : ''}" data-open-log="${esc(logNodeId)}" data-log-title="${esc(title)}" data-log-lines="30">查看回执</button>`
          : '<span class="ops-src">无回执文件</span>')
      + `</div>`
      + `</div>`;
  }).join('');

  return `<div class="ops-sub-title">Hana 定时班次实时回执（${esc(hdrMeta)}）</div>`
    + `<div class="ops-hana-grid">${cards}</div>`;
}

/**
 * 渲染流式只读日志抽屉（零内部滚动条，<pre> 折行随 .stage 统一滚动）。
 */
export function renderLogDrawer(logState) {
  if (!logState || !logState.open) return '';
  const d = logState.data || {};
  const linesCount = logState.lines || 40;
  const files = Array.isArray(d.available_files) ? d.available_files : [];
  const curFile = logState.file || d.file || '';

  const fileTabs = files.length > 1
    ? `<div class="ops-log-files">` + files.map((f) => (
      `<button type="button" class="ops-chip${f === curFile ? ' active' : ''}" data-log-file="${esc(f)}">${esc(f)}</button>`
    )).join('') + `</div>`
    : '';

  const lineBtns = [30, 60, 100].map((n) => (
    `<button type="button" data-log-lines="${n}" class="${linesCount === n ? 'active' : ''}">${n} 行</button>`
  )).join('');

  const metaParts = [];
  if (d.rel_path) metaParts.push(`<span class="ops-mono">${esc(d.rel_path)}</span>`);
  if (d.size_bytes != null) metaParts.push(`<span>${esc(formatBytes(d.size_bytes))}</span>`);
  if (d.updated_at) metaParts.push(`<span>更新 ${esc(d.updated_at)}</span>`);
  if (d.total_returned != null) metaParts.push(`<span>显示 ${esc(d.total_returned)} 行${d.truncated ? '（尾部截断）' : ''}</span>`);
  if (d.redacted_count > 0) {
    metaParts.push(`<span class="ops-pill ops-warn" title="返回前已自动脱敏凭据/令牌">已脱敏 ${esc(d.redacted_count)} 处</span>`);
  }

  let bodyHtml = '';
  if (logState.loading) {
    bodyHtml = '<div class="ops-log-empty is-loading">正在读取只读日志…</div>';
  } else if (logState.error) {
    bodyHtml = `<div class="ops-log-empty is-err">${esc(logState.error)}</div>`;
  } else if (!Array.isArray(d.lines) || !d.lines.length) {
    bodyHtml = '<div class="ops-log-empty">日志文件为空或暂无可展示记录。</div>';
  } else {
    const rows = d.lines.map((row) => {
      const lvl = row && (row.level === 'error' || row.level === 'warn') ? row.level : 'info';
      const no = row && row.no != null ? row.no : '';
      const txt = row && row.text != null ? row.text : '';
      return `<div class="ops-log-line lvl-${lvl}"><span class="ops-log-no">${esc(no)}</span><span class="ops-log-txt">${esc(txt)}</span></div>`;
    }).join('');
    bodyHtml = `<pre class="ops-log-pre">${rows}</pre>`;
  }

  return `<div class="ops-log-drawer" data-log-node="${esc(logState.nodeId || '')}">`
    + `<div class="ops-log-hd">`
      + `<span class="ops-log-title">只读日志 · ${esc(logState.title || logState.nodeId || '')}</span>`
      + `<div class="ops-log-actions">`
        + `<div class="ops-seg" role="group" aria-label="日志行数">${lineBtns}</div>`
        + `<button type="button" class="ops-btn subtle" data-log-refresh="1"${logState.loading ? ' disabled' : ''}>刷新</button>`
        + `<button type="button" class="ops-btn subtle" data-log-copy="1"${(!d.lines || !d.lines.length) ? ' disabled' : ''}>复制日志</button>`
        + `<button type="button" class="ops-btn subtle" data-log-close="1">收起</button>`
      + `</div>`
    + `</div>`
    + (metaParts.length ? `<div class="ops-log-meta">${metaParts.join('')}</div>` : '')
    + fileTabs
    + bodyHtml
    + `</div>`;
}

/**
 * 格式化日志纯文本（用于「复制日志」按钮）。
 */
export function buildLogPlainText(logState) {
  const lines = logState && logState.data && Array.isArray(logState.data.lines) ? logState.data.lines : [];
  return lines.map((r) => `${r.no != null ? r.no : ''} | ${r.text || ''}`).join('\n');
}

/**
 * 只读日志抽屉控制器（只走 ctx.api.get('/api/ops/log?...')，并发防串台）。
 */
export function createLogDrawerController({ api, isDead, onChange }) {
  let reqSeq = 0;
  const state = {
    open: false,
    nodeId: '',
    title: '',
    file: '',
    lines: 40,
    loading: false,
    error: '',
    data: null,
  };

  function emit() {
    if (onChange) onChange({ ...state });
  }

  async function load({ nodeId, title, file, lines } = {}) {
    if (!api || (isDead && isDead())) return;
    const nextNodeId = nodeId != null ? String(nodeId) : state.nodeId;
    if (!nextNodeId) return;
    const switchingNode = nextNodeId !== state.nodeId;
    state.open = true;
    state.nodeId = nextNodeId;
    if (title != null) state.title = String(title);
    state.file = file !== undefined ? String(file || '') : (switchingNode ? '' : state.file);
    state.lines = Number(lines || state.lines || 40);
    state.loading = true;
    state.error = '';
    if (switchingNode) state.data = null;
    emit();

    const seq = ++reqSeq;
    const qs = new URLSearchParams({
      node_id: state.nodeId,
      lines: String(state.lines),
    });
    if (state.file) qs.set('file', state.file);

    try {
      const res = await api.get('/api/ops/log?' + qs.toString());
      if ((isDead && isDead()) || seq !== reqSeq) return;
      state.loading = false;
      if (!res || res.ok === false) {
        state.error = (res && (res.detail || res.error)) || '日志读取失败';
        state.data = null;
      } else {
        state.data = res;
        state.file = res.file || state.file;
      }
      emit();
    } catch (err) {
      if ((isDead && isDead()) || seq !== reqSeq) return;
      state.loading = false;
      state.error = '读取日志失败：' + (err && err.message ? err.message : err);
      state.data = null;
      emit();
    }
  }

  function close() {
    reqSeq += 1;
    state.open = false;
    state.loading = false;
    state.error = '';
    emit();
  }

  function reset() {
    reqSeq += 1;
    state.open = false;
    state.nodeId = '';
    state.title = '';
    state.file = '';
    state.loading = false;
    state.error = '';
    state.data = null;
  }

  return {
    getState: () => ({ ...state }),
    load,
    close,
    reset,
  };
}
