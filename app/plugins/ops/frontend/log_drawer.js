// 后台卡片 · 7 天健康热力条 + 只读日志抽屉 + Hana AI 班次实时回执视图（零 DOM 依赖纯函数支持 Node 单测）。
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const dash = (v) => (v === null || v === undefined || v === '' ? '—' : String(v));
const shortDate = (d) => { const s = String(d || ''); return s.length >= 10 ? s.slice(5, 10) : s; };

const HM_STATUS_ZH = { ok: '正常', warn: '告警', error: '异常', idle: '静默', none: '无记录' };
const HANA_STATUS_META = {
  success: { label: '成功', cls: 'ops-ok' }, ok: { label: '成功', cls: 'ops-ok' },
  error: { label: '失败', cls: 'ops-bad' }, failed: { label: '失败', cls: 'ops-bad' },
  running: { label: '运行中', cls: 'ops-run' }, never: { label: '未运行', cls: 'ops-idle' },
  unknown: { label: '未知', cls: 'ops-idle' },
};
const normHmStatus = (st) => {
  const s = String(st || 'none').toLowerCase();
  return (s === 'ok' || s === 'warn' || s === 'error' || s === 'idle') ? s : 'none';
};

export function summarizeHeatmap7d(history7d) {
  const list = Array.isArray(history7d) ? history7d : [];
  const cnt = { ok: 0, warn: 0, error: 0, idle: 0, none: 0 };
  for (const item of list) cnt[normHmStatus(item && item.status)] += 1;
  const recorded = cnt.ok + cnt.warn + cnt.error + cnt.idle;

  let consecutiveErrors = 0, seenRecord = false;
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const st = normHmStatus(list[i] && list[i].status);
    if (!seenRecord && st === 'none') continue;
    seenRecord = true;
    if (st === 'error') consecutiveErrors += 1;
    else break;
  }

  let label = '近 7 天：无记录';
  if (recorded > 0) {
    const parts = [['ok', '正常'], ['error', '异常'], ['warn', '告警'], ['idle', '静默']]
      .filter(([k]) => cnt[k] > 0).map(([k, zh]) => `${cnt[k]} ${zh}`);
    label = `近 7 天：${parts.join(' · ')}`;
  }
  return {
    total: list.length, ...cnt, recorded, consecutiveErrors, label,
    streakLabel: consecutiveErrors >= 2 ? `连错 ${consecutiveErrors} 天` : '',
    hasAlert: cnt.error >= 2,
  };
}

export function formatDuration(seconds) {
  if (seconds === null || seconds === undefined || seconds === '') return '—';
  const n = Number(seconds);
  if (!Number.isFinite(n) || n < 0) return '—';
  if (n < 60) return n < 10 && n !== Math.floor(n) ? `${n.toFixed(1)}s` : `${Math.round(n)}s`;
  const t = Math.round(n), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
  return h > 0 ? `${h}h ${m}m${s ? ` ${s}s` : ''}` : (s ? `${m}m ${s}s` : `${m}m`);
}

export function formatBytes(bytes) {
  if (bytes === null || bytes === undefined || bytes === '') return '—';
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return '—';
  if (n < 1024) return `${Math.round(n)} B`;
  return n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(2)} MB`;
}

export function renderHeatmap7d(history7d, opts = {}) {
  const list = Array.isArray(history7d) ? history7d : [];
  if (!list.length) return '';
  const summary = summarizeHeatmap7d(list);
  const cells = list.map((item) => {
    const st = normHmStatus(item && item.status);
    const tip = `${(item && item.date) || ''} · ${HM_STATUS_ZH[st] || st}${item && item.detail ? ` · ${item.detail}` : ''}`;
    return `<span class="ops-hm-cell hm-${st}" title="${esc(tip)}" aria-label="${esc(tip)}"></span>`;
  }).join('');
  const statCls = summary.error > 0 ? ' is-bad' : (summary.warn > 0 ? ' is-warn' : (summary.ok > 0 ? ' is-ok' : ''));
  const streakHtml = summary.streakLabel ? `<span class="ops-hm-streak">${esc(summary.streakLabel)}</span>` : '';
  return `<div class="ops-hm${opts.compact ? ' is-compact' : ''}"><div class="ops-hm-bar">`
    + `<span class="ops-hm-date">${esc(shortDate(list[0] && list[0].date))}</span>`
    + `<div class="ops-hm-cells" role="img" aria-label="${esc(summary.label)}">${cells}</div>`
    + `<span class="ops-hm-date">${esc(shortDate(list[list.length - 1] && list[list.length - 1].date))}</span>`
    + `</div><div class="ops-hm-stats"><span class="ops-hm-stat${statCls}">${esc(summary.label)}</span>${streakHtml}</div></div>`;
}

export function renderHanaJobsPanel(node, meta, activeLogNodeId) {
  const children = Array.isArray(node?.metrics?.children) ? node.metrics.children : [];
  const hs = meta?.hana_summary && typeof meta.hana_summary === 'object' ? meta.hana_summary : null;
  const hdrMeta = hs
    ? `共 ${hs.total ?? children.length} 班次 · 启用 ${hs.enabled ?? 0} · 正常 ${hs.ok ?? 0}`
      + (hs.failed ? ` · 异常 ${hs.failed}` : '') + (hs.source_ok === false ? ' · 未发现本地 Hana 目录' : '')
    : `${children.length} 班次`;
  if (!children.length) {
    return `<div class="ops-sub-title">Hana 定时班次回执（${esc(hdrMeta)}）</div><div class="ops-src">暂无 Hana 定时班次记录。</div>`;
  }
  const cards = children.map((job) => {
    const title = job.label || job.title || job.name || job.id || '未命名班次';
    const stKey = String(job.last_status || 'unknown').toLowerCase();
    const stMeta = HANA_STATUS_META[stKey] || HANA_STATUS_META.unknown;
    const isEnabled = job.enabled !== false, errs = Number(job.consecutive_errors || 0);
    const logNodeId = job.log_node_id || (String(job.id || '').startsWith('studio_job_') ? `hana:${job.id}` : '');
    const canLog = Boolean(logNodeId && job.has_log !== false);
    const cardCls = (errs > 0 || stKey === 'error' || stKey === 'failed') ? ' is-bad' : (!isEnabled ? ' is-off' : '');
    const hmHtml = Array.isArray(job.history_7d) && job.history_7d.length ? renderHeatmap7d(job.history_7d, { compact: true }) : '';
    return `<div class="ops-hana-card${cardCls}"><div class="ops-hana-hd"><span class="ops-hana-name">${esc(title)}</span>`
      + `<div class="ops-hana-badges">${job.reg_id ? `<span class="ops-ins-id">${esc(job.reg_id)}</span>` : ''}`
      + `${job.actor ? `<span class="ops-pill ops-idle">${esc(job.actor)}</span>` : ''}`
      + `<span class="ops-pill ${isEnabled ? 'ops-ok' : 'ops-idle'}">${isEnabled ? '启用' : '停用'}</span>`
      + `<span class="ops-pill ${stMeta.cls}">${esc(stMeta.label)}</span>`
      + `${errs > 0 ? `<span class="ops-pill ops-bad">连错 ${esc(errs)} 次</span>` : ''}</div></div>`
      + `<div class="ops-hana-meta"><span><b>周期</b> ${esc(dash(job.schedule))}</span>`
      + `<span><b>末次运行</b> <span class="ops-mono">${esc(dash(job.last_run))}</span></span>`
      + `<span><b>耗时</b> <span class="ops-mono">${esc(formatDuration(job.last_duration_s))}</span></span>`
      + `<span><b>下次运行</b> <span class="ops-mono">${esc(dash(job.next_run))}</span></span></div>${hmHtml}`
      + `<div class="ops-hana-foot"><span class="ops-src">${esc(job.id || '')}</span>`
      + (canLog ? `<button type="button" class="ops-btn subtle${activeLogNodeId === logNodeId ? ' active' : ''}" data-open-log="${esc(logNodeId)}" data-log-title="${esc(title)}" data-log-lines="30">查看回执</button>`
        : '<span class="ops-src">无回执文件</span>') + `</div></div>`;
  }).join('');
  return `<div class="ops-sub-title">Hana 定时班次实时回执（${esc(hdrMeta)}）</div><div class="ops-hana-grid">${cards}</div>`;
}

export function renderLogDrawer(logState) {
  if (!logState || !logState.open) return '';
  const d = logState.data || {}, linesCount = logState.lines || 40;
  const files = Array.isArray(d.available_files) ? d.available_files : [];
  const curFile = logState.file || d.file || '';
  const fileTabs = files.length > 1
    ? `<div class="ops-log-files">${files.map((f) => `<button type="button" class="ops-chip${f === curFile ? ' active' : ''}" data-log-file="${esc(f)}">${esc(f)}</button>`).join('')}</div>`
    : '';
  const lineBtns = [30, 60, 100].map((n) => `<button type="button" data-log-lines="${n}" class="${linesCount === n ? 'active' : ''}">${n} 行</button>`).join('');
  const metaParts = [
    d.rel_path && `<span class="ops-mono">${esc(d.rel_path)}</span>`,
    d.size_bytes != null && `<span>${esc(formatBytes(d.size_bytes))}</span>`,
    d.updated_at && `<span>更新 ${esc(d.updated_at)}</span>`,
    d.total_returned != null && `<span>显示 ${esc(d.total_returned)} 行${d.truncated ? '（尾部截断）' : ''}</span>`,
    d.redacted_count > 0 && `<span class="ops-pill ops-warn" title="返回前已自动脱敏凭据/令牌">已脱敏 ${esc(d.redacted_count)} 处</span>`,
  ].filter(Boolean);

  let bodyHtml;
  if (logState.loading) bodyHtml = '<div class="ops-log-empty is-loading">正在读取只读日志…</div>';
  else if (logState.error) bodyHtml = `<div class="ops-log-empty is-err">${esc(logState.error)}</div>`;
  else if (!Array.isArray(d.lines) || !d.lines.length) bodyHtml = '<div class="ops-log-empty">日志文件为空或暂无可展示记录。</div>';
  else {
    bodyHtml = `<pre class="ops-log-pre">${d.lines.map((row) => {
      const lvl = row && (row.level === 'error' || row.level === 'warn') ? row.level : 'info';
      return `<div class="ops-log-line lvl-${lvl}"><span class="ops-log-no">${esc(row?.no ?? '')}</span><span class="ops-log-txt">${esc(row?.text ?? '')}</span></div>`;
    }).join('')}</pre>`;
  }

  return `<div class="ops-log-drawer" data-log-node="${esc(logState.nodeId || '')}"><div class="ops-log-hd">`
    + `<span class="ops-log-title">只读日志 · ${esc(logState.title || logState.nodeId || '')}</span>`
    + `<div class="ops-log-actions"><div class="ops-seg" role="group" aria-label="日志行数">${lineBtns}</div>`
    + `<button type="button" class="ops-btn subtle" data-log-refresh="1"${logState.loading ? ' disabled' : ''}>刷新</button>`
    + `<button type="button" class="ops-btn subtle" data-log-copy="1"${(!d.lines || !d.lines.length) ? ' disabled' : ''}>复制日志</button>`
    + `<button type="button" class="ops-btn subtle" data-log-close="1">收起</button></div></div>`
    + (metaParts.length ? `<div class="ops-log-meta">${metaParts.join('')}</div>` : '')
    + fileTabs + bodyHtml + `</div>`;
}

export function buildLogPlainText(logState) {
  const lines = Array.isArray(logState?.data?.lines) ? logState.data.lines : [];
  return lines.map((r) => `${r.no != null ? r.no : ''} | ${r.text || ''}`).join('\n');
}

export function createLogDrawerController({ api, isDead, onChange }) {
  let reqSeq = 0;
  const state = { open: false, nodeId: '', title: '', file: '', lines: 40, loading: false, error: '', data: null };
  const emit = () => { if (onChange) onChange({ ...state }); };

  async function load({ nodeId, title, file, lines } = {}) {
    if (!api || (isDead && isDead())) return;
    const nextNodeId = nodeId != null ? String(nodeId) : state.nodeId;
    if (!nextNodeId) return;
    const switching = nextNodeId !== state.nodeId;
    Object.assign(state, {
      open: true, nodeId: nextNodeId,
      title: title != null ? String(title) : state.title,
      file: file !== undefined ? String(file || '') : (switching ? '' : state.file),
      lines: Number(lines || state.lines || 40), loading: true, error: '',
      data: switching ? null : state.data,
    });
    emit();

    const seq = ++reqSeq;
    const qs = new URLSearchParams({ node_id: state.nodeId, lines: String(state.lines) });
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
      state.error = '读取日志失败：' + (err?.message || err);
      state.data = null;
      emit();
    }
  }

  return {
    getState: () => ({ ...state }),
    load,
    close() { reqSeq += 1; Object.assign(state, { open: false, loading: false, error: '' }); emit(); },
    reset() { reqSeq += 1; Object.assign(state, { open: false, nodeId: '', title: '', file: '', loading: false, error: '', data: null }); },
  };
}
