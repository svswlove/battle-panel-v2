// 后台任务中心视图：影子模式状态总览、分组任务表、一键重试/补跑日期/查看日志/复制排障上下文。
// 零裸色值（100% 语义 CSS Token）、免原生弹窗确认。
import { copyPlainText } from './inspector.js';
import { dash, esc } from './pulse.js';

const STATUS_META = {
  done: { label: '已完成', cls: 'ops-ok' },
  running: { label: '运行中', cls: 'ops-run' },
  failed: { label: '失败', cls: 'ops-bad' },
  incomplete: { label: '未完成', cls: 'ops-warn' },
  waiting_gate: { label: '等数据闸', cls: 'ops-warn' },
  pending: { label: '待运行', cls: 'ops-idle' },
  external: { label: '外部托管', cls: 'ops-idle' },
  skipped_non_trading: { label: '非交易日跳过', cls: 'ops-idle' },
};

function statusPill(status, paused) {
  const m = STATUS_META[status] || { label: status || '未知', cls: 'ops-idle' };
  const pTag = paused ? ' <span class="ops-pill ops-warn">已暂停</span>' : '';
  return `<span class="ops-pill ${m.cls}">${esc(m.label)}</span>${pTag}`;
}

export function buildTaskErrorMarkdown(task, dateStr) {
  return [
    `### 任务排障上下文 · ${task.title} (${task.id})`,
    `- 日期：${dateStr || task.target_date || '-'}`,
    `- 状态：${task.status}（exit=${task.exit_code ?? '-'}，attempt=${task.attempt ?? 0}）`,
    `- 调度：${task.schedule || '-'}${task.windows_task ? `（Windows: ${task.windows_task}）` : ''}`,
    `- 最近运行：${task.last_run || '-'}${task.duration_s != null ? `（${task.duration_s}s）` : ''}`,
    `- 摘要/报错：${task.error_summary || task.message || '无'}`,
    task.cutover_note ? `- 切流备注：${task.cutover_note}` : '',
  ].filter(Boolean).join('\n');
}

export function createTaskCenterController({ hostEl, api, onToast, isDead }) {
  const st = {
    date: '',
    data: null,
    loading: false,
    armedJobId: '',
    armTimer: null,
    busyIds: new Set(),
    logJobId: '',
    logText: '',
    logErr: '',
    msg: '',
    msgCls: '',
  };

  function toast(msg, kind = 'info') {
    st.msg = msg || '';
    st.msgCls = kind === 'err' ? 'err' : (kind === 'ok' ? 'ok' : '');
    if (typeof onToast === 'function') onToast(msg, st.msgCls);
    if (typeof document !== 'undefined') {
      document.dispatchEvent(new CustomEvent('panel:toast', { detail: { message: msg, kind } }));
    }
  }

  function clearArm() {
    if (st.armTimer) { clearTimeout(st.armTimer); st.armTimer = null; }
    st.armedJobId = '';
  }

  async function load(dateOverride) {
    if (isDead()) return;
    if (typeof dateOverride === 'string') st.date = dateOverride.replace(/-/g, '').trim();
    st.loading = true;
    render();
    try {
      const qs = st.date ? `?date=${encodeURIComponent(st.date)}` : '';
      const doc = await api.get('/api/ops/tasks' + qs);
      if (isDead()) return;
      st.data = doc;
      if (!st.date && doc?.date) st.date = doc.date;
    } catch (err) {
      if (!isDead()) toast('读取任务中心失败：' + (err?.message || err), 'err');
    } finally {
      if (!isDead()) { st.loading = false; render(); }
    }
  }

  async function runJob(jobId, opts = {}) {
    if (isDead() || !jobId || st.busyIds.has(jobId)) return;
    // 免原生弹窗确认：首次点击进入 4 秒确认态，再点即执行
    if (!opts.skipArm && st.armedJobId !== jobId) {
      clearArm();
      st.armedJobId = jobId;
      st.armTimer = setTimeout(() => { st.armedJobId = ''; render(); }, 4000);
      toast(`再次点击「确认执行」以触发 ${jobId}（${opts.date || st.date || '今日'}）`, 'info');
      render();
      return;
    }
    clearArm();
    st.busyIds.add(jobId);
    render();
    try {
      const payload = { date: (opts.date || st.date || '').replace(/-/g, ''), force: Boolean(opts.force) };
      const res = await api.post(`/api/ops/tasks/${encodeURIComponent(jobId)}/run`, payload);
      if (isDead()) return;
      if (res?.ok) toast(res.message || `已执行 ${jobId}`, 'ok');
      else toast(res?.detail || `任务 ${jobId} 未完成`, 'err');
    } catch (err) {
      if (!isDead()) toast(`执行失败：${err?.message || err}`, 'err');
    } finally {
      if (!isDead()) {
        st.busyIds.delete(jobId);
        await load(st.date);
      }
    }
  }

  async function togglePause(jobId, paused) {
    if (isDead() || !jobId) return;
    try {
      await api.post(`/api/ops/tasks/${encodeURIComponent(jobId)}/pause`, { paused: Boolean(paused) });
      if (isDead()) return;
      toast(paused ? `已暂停 ${jobId} 调度标记` : `已恢复 ${jobId} 调度标记`, 'ok');
      await load(st.date);
    } catch (err) {
      if (!isDead()) toast(`切换暂停失败：${err?.message || err}`, 'err');
    }
  }

  async function openLog(jobId) {
    if (isDead() || !jobId) return;
    if (st.logJobId === jobId) { st.logJobId = ''; st.logText = ''; st.logErr = ''; return render(); }
    st.logJobId = jobId; st.logText = '加载日志中…'; st.logErr = '';
    render();
    try {
      const doc = await api.get(`/api/ops/tasks/${encodeURIComponent(jobId)}/log?lines=80`);
      if (isDead()) return;
      const lines = Array.isArray(doc?.lines) ? doc.lines : [];
      st.logText = lines.length ? lines.join('\n') : (doc?.message || '暂无日志内容');
    } catch (err) {
      if (!isDead()) { st.logText = ''; st.logErr = '读取日志失败：' + (err?.message || err); }
    }
    render();
  }

  function render() {
    if (!hostEl) return;
    const d = st.data, S = d?.summary || {}, tasks = Array.isArray(d?.tasks) ? d.tasks : [];
    const groups = new Map();
    for (const t of tasks) {
      const g = t.group || '未分组';
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(t);
    }
    const ymdVal = st.date && st.date.length === 8 ? `${st.date.slice(0, 4)}-${st.date.slice(4, 6)}-${st.date.slice(6, 8)}` : '';
    const kpi = (cls, lbl, v) => `<span class="ops-kpi ${cls}"><b>${lbl}</b><span class="num">${esc(v ?? 0)}</span></span>`;
    const strip = `<div class="ops-tc-bar">
      <div class="ops-kpis">
        ${kpi('is-ok', '已完成', S.done)}
        ${kpi(S.running ? 'is-warn' : '', '运行中', S.running)}
        ${kpi(S.failed ? 'is-bad' : '', '失败', S.failed)}
        ${kpi(S.incomplete ? 'is-warn' : '', '未完成', S.incomplete)}
        ${kpi('', '待运行', S.pending)}
        ${kpi('', '外部托管', S.external)}
      </div>
      <div class="ops-cmd-actions">
        <span class="ops-pill ops-warn">${d?.shadow_mode !== false ? (d?.auto_jobs_count > 0 ? `部分自动调度 (${esc(d.auto_jobs_count)} 项) · 其余影子模式` : '影子模式 · 防双写') : '自动调度已启用'}</span>
        <input type="date" class="ops-tc-date" data-tc-date value="${esc(ymdVal)}" aria-label="补跑目标日期" />
        <button type="button" class="ops-btn subtle" data-tc-refresh${st.loading ? ' disabled' : ''}>${st.loading ? '刷新中…' : '刷新任务'}</button>
      </div>
    </div>`;

    const sectionsHtml = [...groups.entries()].map(([gName, rows]) => {
      const trs = rows.map((t) => {
        const busy = st.busyIds.has(t.id);
        const armed = st.armedJobId === t.id;
        const retryBtn = t.can_retry
          ? `<button type="button" class="ops-btn${armed ? ' is-rerun' : ''}" data-tc-run="${esc(t.id)}"${busy ? ' disabled' : ''}>${busy ? '执行中…' : (armed ? '确认执行' : '重试')}</button>`
          : `<button type="button" class="ops-btn subtle" disabled title="影子只读或外部托管，防止与 Windows 计划任务双写">只读</button>`;
        const bfBtn = t.can_retry
          ? `<button type="button" class="ops-btn subtle" data-tc-backfill="${esc(t.id)}"${busy ? ' disabled' : ''} title="按上方所选日期单日补跑">补跑日期</button>` : '';
        const logBtn = t.log_node_id
          ? `<button type="button" class="ops-btn subtle${st.logJobId === t.id ? ' active' : ''}" data-tc-log="${esc(t.id)}">查看日志</button>` : '';
        const pauseBtn = !t.redline
          ? `<button type="button" class="ops-btn subtle" data-tc-pause="${esc(t.id)}" data-tc-paused="${t.paused ? '1' : '0'}">${t.paused ? '恢复' : '暂停'}</button>` : '';
        const copyBtn = `<button type="button" class="ops-btn subtle" data-tc-copy="${esc(t.id)}" title="复制排障上下文（Markdown）">复制报错</button>`;
        const detail = t.error_summary || t.message || t.cutover_note || '';
        const logRow = st.logJobId === t.id
          ? `<tr class="ops-tc-log-row"><td colspan="5"><pre class="ops-log-pre">${esc(st.logErr || st.logText || '')}</pre></td></tr>` : '';
        return `<tr>
          <td>${statusPill(t.status, t.paused)}</td>
          <td><div class="ops-name">${esc(t.title)}</div><div class="ops-desc">${esc(t.id)}${t.windows_task ? ` · Win: ${esc(t.windows_task)}` : ''}</div></td>
          <td class="ops-mono">${esc(dash(t.schedule))}</td>
          <td><div class="ops-mono">${esc(dash(t.last_run))}${t.duration_s != null ? ` (${esc(t.duration_s)}s)` : ''}</div>${detail ? `<div class="ops-desc">${esc(detail)}</div>` : ''}</td>
          <td><div class="ops-cell-acts">${retryBtn}${bfBtn}${logBtn}${pauseBtn}${copyBtn}</div></td>
        </tr>${logRow}`;
      }).join('');
      return `<div class="ops-sec"><div class="ops-sec-t">${esc(gName)}</div>
        <div class="ops-wrap"><table class="ops-table ops-tc-table">
          <thead><tr><th>状态</th><th>任务</th><th>调度/窗口</th><th>最近运行 / 原因</th><th>操作</th></tr></thead>
          <tbody>${trs}</tbody>
        </table></div></div>`;
    }).join('');

    const msgHtml = st.msg ? `<div class="ops-msg ${esc(st.msgCls)}">${esc(st.msg)}</div>` : '';
    hostEl.innerHTML = `<div class="ops-tc">${strip}${msgHtml}${sectionsHtml || '<div class="ops-log-empty">暂无任务数据</div>'}</div>`;
  }

  hostEl?.addEventListener('change', (ev) => {
    const inp = ev.target?.closest?.('[data-tc-date]');
    if (inp) { st.date = (inp.value || '').replace(/-/g, ''); load(st.date).catch(() => {}); }
  });

  hostEl?.addEventListener('click', (ev) => {
    const hit = (s) => ev.target?.closest?.(s);
    let el;
    if (hit('[data-tc-refresh]')) return void load(st.date);
    if ((el = hit('[data-tc-run]'))) return void runJob(el.getAttribute('data-tc-run'));
    if ((el = hit('[data-tc-backfill]'))) return void runJob(el.getAttribute('data-tc-backfill'), { date: st.date, force: true });
    if ((el = hit('[data-tc-log]'))) return void openLog(el.getAttribute('data-tc-log'));
    if ((el = hit('[data-tc-pause]'))) return void togglePause(el.getAttribute('data-tc-pause'), el.getAttribute('data-tc-paused') !== '1');
    if ((el = hit('[data-tc-copy]'))) {
      const id = el.getAttribute('data-tc-copy');
      const task = (st.data?.tasks || []).find((x) => x.id === id);
      if (task) copyPlainText(buildTaskErrorMarkdown(task, st.date)).then(() => toast('已复制任务排障上下文', 'ok')).catch(() => toast('复制失败', 'err'));
    }
  });

  return {
    load,
    render,
    destroy() { clearArm(); st.busyIds.clear(); },
  };
}
