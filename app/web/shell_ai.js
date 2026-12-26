// 面板 v2 壳 · 每日复盘工坊弹窗（免 API Key · Tier 1 后台直拉 / Tier 2 本地监听 / Tier 3 豆包 BP-RUN 回填）
import { esc } from './shared/format.js';
import { copyText } from './shared/dom.js';
import { initShellAiSettings, hostStatusMeta } from './shell_ai_settings.js';

const TIMEOUT_FAST_MS = 12000;
const POLL_TIER1_MS = 1500, POLL_TIER2_MS = 1000;

async function reqJson(method, url, body, { timeoutMs = TIMEOUT_FAST_MS, signal } = {}) {
  const ctrl = new AbortController();
  let timedOut = false, extAborted = false;
  const onExtAbort = () => { extAborted = true; ctrl.abort(); };
  if (signal) {
    if (signal.aborted) throw Object.assign(new Error('请求已取消'), { aborted: true });
    signal.addEventListener('abort', onExtAbort, { once: true });
  }
  const timer = timeoutMs > 0 ? setTimeout(() => { timedOut = true; ctrl.abort(); }, timeoutMs) : null;
  const opts = method === 'POST'
    ? { method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}), signal: ctrl.signal }
    : { headers: { Accept: 'application/json' }, signal: ctrl.signal };
  try {
    const res = await fetch(url, opts), txt = await res.text();
    let data = null, isJson = false;
    try { data = txt ? JSON.parse(txt) : null; isJson = data !== null && typeof data === 'object'; } catch {}
    const looksHtml = /^\s*<!doctype\s+html|^\s*<html/i.test(txt || '');
    if (!isJson) throw Object.assign(new Error(looksHtml ? '作战面板内核正在唤醒或重启，返回了非 JSON 页面，请稍候重试' : (txt || `HTTP ${res.status}`)), { status: res.status, waking: looksHtml || res.status === 503, nonJson: true });
    if (!res.ok || data.ok === false) throw Object.assign(new Error(data.detail || data.error || data.reason || `HTTP ${res.status}`), { status: res.status, payload: data, waking: !!(res.status === 503 || data.waking) });
    return data;
  } catch (e) {
    if (extAborted) throw Object.assign(new Error('请求已取消'), { aborted: true });
    if (timedOut || e?.name === 'AbortError') throw Object.assign(new Error(`请求超时（>${Math.round(timeoutMs / 1000)}s），后端可能繁忙或尚未就绪`), { timeout: true });
    throw e;
  } finally { if (timer) clearTimeout(timer); signal?.removeEventListener('abort', onExtAbort); }
}

export function initShellAi({ openSettings, closeSettings, selectCard, findCardByPlugin, doRestart, toast }) {
  let hostsSnap = { hosts: [], by_id: {}, active_host_id: 'web_ai', preferred_host: '', recommended_host: 'web_ai' };
  let bundle = null, modal = null, activeTab = 'workshop', loadState = 'idle', loadError = null;
  let openSeq = 0, loadAbortCtrl = null, pollTimer = null, pollToken = 0, lastDetail = null;
  let selectedHostId = '', extraNote = '', confirmOverwrite = false, busyDispatch = false;
  let activeRun = null, statusMsg = '', statusKind = '', pasteOpen = false, pasteDraft = '';
  let unavailableCandidates = [];

  const settingsCtl = initShellAiSettings({
    reqJson, copyText, toast,
    onHostsChange: (next) => {
      hostsSnap = next || hostsSnap;
      if (!selectedHostId) selectedHostId = hostsSnap.preferred_host || hostsSnap.active_host_id || hostsSnap.recommended_host || 'web_ai';
      if (modal && !modal.hidden) paintModal();
    },
  });
  const say = (m) => toast?.(m);
  const jumpToHostSettings = () => { closeModal(); openSettings?.(); settingsCtl.focusHostPicker(); };
  const resolveExistingKind = (b) => (!b ? 'none' : (b.existing_kind ? String(b.existing_kind) : (!b.exists ? 'none' : (b.existing_is_starter ? 'starter' : 'formal'))));
  const stopPoll = () => { pollToken += 1; if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; } };
  const curHostObj = () => {
    const hosts = Array.isArray(hostsSnap.hosts) ? hostsSnap.hosts : [];
    return hosts.find((h) => h.id === selectedHostId) || hostsSnap.active_host || hosts.find((h) => h.available) || null;
  };
  const emitReviewGenerated = (res) => {
    try { document.dispatchEvent(new CustomEvent('panel:review-generated', { detail: res })); } catch {}
  };

  const renderErrorState = (err) => {
    const st = err?.status;
    const [title, desc] = st === 404
      ? ['后端进程较旧，缺少 /api/ai/* 桥接接口（HTTP 404）', '当前运行的面板服务尚未加载最新桥接接口，请点击「⚡ 一键重启面板」。']
      : (st === 503 || err?.waking)
        ? ['作战面板内核正在唤醒或重启中（HTTP 503）', '请等待 2–5 秒后点击「↻ 重试」。']
        : ['读取今日复盘数据包失败', err?.message || String(err || '未知错误')];
    return `<div class="air-pane"><div class="air-warn"><b>${esc(title)}</b><div class="air-err-desc">${esc(desc)}</div></div><div class="air-ops"><button type="button" class="btn primary" data-air="retry">↻ 重试</button>${typeof doRestart === 'function' ? '<button type="button" class="btn" data-air="restart">⚡ 一键重启面板</button>' : ''}<button type="button" class="btn" data-air="open-settings">⚙ 宿主设置</button></div></div>`;
  };

  const renderHostSwitchBar = () => {
    const hosts = Array.isArray(hostsSnap.hosts) ? hostsSnap.hosts : [];
    if (!hosts.length) return '';
    const pills = hosts.map((h) => {
      const m = hostStatusMeta(h), on = h.id === selectedHostId;
      return `<button type="button" class="air-seg-b${on ? ' active' : ''}${h.available ? '' : ' is-off'}" data-air-host="${esc(h.id)}" aria-pressed="${on}"${h.available ? '' : ' disabled'}>${esc(m.dot)} ${esc(h.label)}</button>`;
    }).join('');
    const tip = hostsSnap.preferred_host ? '' : '<span class="air-hint">（未保存默认宿主，点上方即可选定本次宿主）</span>';
    return `<div class="air-hostbar"><div class="air-seg" role="group" aria-label="选择本次复盘宿主">${pills}</div><button type="button" class="air-link" data-air="open-settings">⚙ 宿主设置</button>${tip}</div>`;
  };

  const renderRunBanner = () => {
    if (!activeRun && !unavailableCandidates.length) return '';
    if (unavailableCandidates.length) {
      const btns = unavailableCandidates.map((c) => `<button type="button" class="btn" data-air-host="${esc(c.id)}">切换至 ${esc(c.label || c.id)}</button>`).join('');
      return `<div class="air-warn"><div>选定宿主当前不可用，面板不会静默偷切其他宿主。请显式选择：</div><div class="air-ops" style="margin-top:6px">${btns}</div></div>`;
    }
    const st = String(activeRun.status || '').toUpperCase();
    if (st === 'CONFLICT' || activeRun.error_code === 'FORMAL_REVIEW_EXISTS') {
      return `<div class="air-warn"><div><b>⚠ ${esc(activeRun.error || '同日已有正式复盘稿或文件冲突，已暂停覆盖')}</b></div><label class="air-chk"><input type="checkbox" id="air-force-overwrite"${confirmOverwrite ? ' checked' : ''} /> 我确认覆盖今日已有正式复盘（<code>日复盘 ${esc(bundle.date)}.md</code>）</label><div class="air-ops"><button type="button" class="btn danger" data-air="force-commit"${confirmOverwrite ? '' : ' disabled'}>↻ 强制覆盖落盘</button><button type="button" class="btn" data-air="cancel-run">取消</button></div></div>`;
    }
    return '';
  };

  const renderWorkshopTab = (kind) => {
    const dt = esc(bundle.date), host = curHostObj(), tier = Number(host?.tier || 3), hName = esc(host?.label || '豆包 / 网页端');
    const isPlaceholder = kind === 'starter' || kind === 'demo';
    const isActive = activeRun && ['RUNNING', 'WAITING_OUTPUT', 'WAITING_PASTE', 'CREATED'].includes(String(activeRun.status || '').toUpperCase());
    const statusBlock = kind === 'formal'
      ? `<div class="air-ok-bar">✓ 今日正式复盘已存在（<code>日复盘 ${dt}.md</code>），防覆盖保护默认开启。</div>`
      : isPlaceholder
        ? `<div class="air-hint">当前 <code>日复盘 ${dt}.md</code> 为${kind === 'demo' ? ' DEMO 演示样例' : '首日自动引导占位稿'}，可直接替换为今日正式复盘。</div>`
        : `<div class="air-hint">今日尚未生成复盘，落盘后自动写入 <code>夏天-activity/每日复盘/日复盘 ${dt}.md</code> 并即时点亮复盘页。</div>`;

    const overwriteChk = kind === 'formal'
      ? `<label class="air-chk"><input type="checkbox" id="air-overwrite"${confirmOverwrite ? ' checked' : ''} /> 确认覆盖今日已有正式复盘（<code>日复盘 ${dt}.md</code>）</label>` : '';
    const extraBox = `<label class="air-lbl" for="air-extra">补充关注点（可选）：</label><input type="text" id="air-extra" class="air-inp" value="${esc(extraNote)}" placeholder="例如：重点点评我今日选股池标的的量价承接，或明日防御底线…" />`;
    const runBlocked = kind === 'formal' && tier === 1 && !confirmOverwrite;
    let bodyBlock = '';

    if (tier === 1) {
      bodyBlock = `${overwriteChk}<div class="air-ops">`
        + `<button type="button" class="btn primary" data-air="dispatch"${busyDispatch || isActive || runBlocked ? ' disabled' : ''}>${isActive ? `⏳ ${hName} 正在后台生成…` : `✨ 通过 ${hName} 后台生成今日复盘`}</button>`
        + `${isActive ? '<button type="button" class="btn danger" data-air="cancel-run">⏹ 取消工单</button>' : ''}`
        + `<button type="button" class="btn" data-air="open-review">📖 打开复盘页</button></div>`;
    } else if (tier === 2) {
      const watchCmd = activeRun?.watch_command || '';
      bodyBlock = `<div class="air-hint">半自动本地闭环：一键创建工单并复制 3 行正斜杠指令，面板开启 1 秒级轻量轮询，落盘即自动入库刷新复盘页。</div>`
        + `<div class="air-ops"><button type="button" class="btn primary" data-air="dispatch"${busyDispatch ? ' disabled' : ''}>📋 生成工单并复制 3 行指令（自动监听）</button>`
        + `${watchCmd ? '<button type="button" class="btn" data-air="copy-watch">↻ 重新复制指令</button>' : ''}`
        + `${isActive ? '<button type="button" class="btn danger" data-air="cancel-run">⏹ 取消监听</button>' : ''}`
        + `<button type="button" class="btn" data-air="open-review">📖 打开复盘页</button></div>`
        + `${watchCmd ? `<pre class="air-pre">${esc(watchCmd)}</pre>` : ''}`;
    } else {
      const hasCbRun = activeRun?.host_id === 'web_ai' && activeRun?.clipboard_prompt;
      const pasteArea = pasteOpen ? `<div class="air-paste-box"><label class="air-lbl" for="air-paste-in">粘贴豆包完整回复（含首尾 BP-RUN 信封）：</label><textarea id="air-paste-in" class="rl-ta" rows="5" placeholder="Ctrl+V 粘贴完整回复…">${esc(pasteDraft)}</textarea><div class="air-ops"><button type="button" class="btn primary" data-air="submit-paste">✓ 校验信封并落盘上屏</button><button type="button" class="btn" data-air="toggle-paste">收起</button></div></div>` : '';
      bodyBlock = `<div class="air-hint">纯剪贴板闭环：内置紧凑数据包（${Math.round((bundle.digest_bytes || 0) / 102.4) / 10} KB ≤ 15KB）与防串台 <code>BP-RUN</code> 信封，复制回复后一键粘贴即刻入库。</div>`
        + `<div class="air-ops"><button type="button" class="btn primary" data-air="dispatch"${busyDispatch ? ' disabled' : ''}>📋 生成并复制完整提示词（含信封+数据包）</button>`
        + `${hasCbRun ? '<button type="button" class="btn" data-air="copy-clip">↻ 重复制提示词</button>' : ''}`
        + `<button type="button" class="btn" data-air="open-review">📖 打开复盘页</button></div>`
        + `<div class="air-paste-bar"><span>📥 已在豆包复制回复？点此一键粘贴上屏</span><div class="air-ops"><button type="button" class="btn primary" data-air="paste-commit"${!hasCbRun ? ' disabled' : ''}>📥 一键读取剪贴板并提交</button><button type="button" class="btn" data-air="toggle-paste"${!hasCbRun ? ' disabled' : ''}>展开文本框</button></div></div>${pasteArea}`;
    }

    return `<div class="air-pane">${renderHostSwitchBar()}${statusBlock}${renderRunBanner()}${extraBox}${bodyBlock}`
      + `<div class="msg${statusKind === 'err' ? ' err' : (statusKind === 'ok' ? ' ok' : '')}" id="air-gen-msg" aria-live="polite">${esc(statusMsg)}</div>`
      + `<details class="air-fold"><summary>预览本次自动注入的盘后事实数据包（${(bundle.data_digest || '').length} 字 · ${bundle.digest_bytes || 0} 字节）</summary><pre class="air-pre">${esc(bundle.data_digest || '')}</pre></details></div>`;
  };

  const paintModal = () => {
    if (!modal) return;
    const sub = modal.querySelector('#air-sub'), meta = modal.querySelector('#air-meta'), bd = modal.querySelector('#air-bd');
    modal.querySelectorAll('.air-tab').forEach((t) => { const on = t.getAttribute('data-airtab') === activeTab; t.classList.toggle('active', on); t.setAttribute('aria-selected', String(on)); });
    if (loadState === 'error') { if (sub) sub.textContent = '加载失败，请重试或重启面板'; if (meta) meta.innerHTML = ''; if (bd) bd.innerHTML = renderErrorState(loadError); return; }
    if (loadState !== 'ready' || !bundle) { if (sub) sub.textContent = '正在读取今日盘后数据与持仓/选股池…'; if (meta) meta.innerHTML = ''; if (bd) bd.innerHTML = '<div class="air-empty">正在加载今日盘后事实包与可用宿主…</div>'; return; }
    const ps = bundle.pools_summary || {}, kind = resolveExistingKind(bundle), fmtNames = (arr) => (arr || []).map((x) => `${x.name}(${x.code6})`).slice(0, 4).join('、');
    const hNames = fmtNames(ps.holdings), pNames = fmtNames(ps.today_pool), host = curHostObj(), hm = hostStatusMeta(host);
    if (sub) sub.textContent = `目标交易日 ${bundle.date}（${bundle.weekday || ''}）· 仅检持仓池 + 当日选股池 · 免 API Key`;
    if (meta) meta.innerHTML = `<div class="air-chip"><b>持仓池</b> ${ps.holdings_count || 0} 只${hNames ? `：${esc(hNames)}` : '（空仓）'}</div><div class="air-chip"><b>当日选股池(${esc(ps.mmdd || '')})</b> ${ps.today_pool_count || 0} 只${pNames ? `：${esc(pNames)}` : '（空）'}</div><div class="air-chip air-chip-api${hm.cls === 'is-ok' ? ' is-ok' : ''}">${esc(hm.dot)} ${esc(host?.label || '未选定')}</div>`;
    if (!bd) return;
    if (activeTab === 'workshop') bd.innerHTML = renderWorkshopTab(kind);
    else bd.innerHTML = `<div class="air-pane">${bundle.is_demo ? '<div class="air-warn">当前处于 DEMO 演示模式：请切回真实模式（REAL）后再挂载极轻门牌。</div>' : ''}<div class="air-hint"><code>battle-panel</code> 已随面板热更新内置只读（无需全量复制技能目录或手写 <code>workspace.json</code>）。如需日常口头唤起，请在「设置 → AI 协作宿主」挂载极轻门牌。</div><div class="air-ops"><button type="button" class="btn primary" data-air="copy-skill-install">📋 复制内置契约说明</button><button type="button" class="btn" data-air="copy-skill-contract">📄 复制每日复盘契约全文</button></div><pre class="air-pre">${esc(bundle.skill_install_prompt || '')}\n\n==============================\n\n${esc(bundle.skill_contract_md || '')}</pre></div>`;
  };

  const handleRunTerminal = (res) => {
    stopPoll();
    activeRun = res;
    const st = String(res.status || '').toUpperCase();
    if (st === 'COMMITTED') {
      if (bundle) Object.assign(bundle, { exists: true, existing_is_starter: false, existing_kind: 'formal' });
      confirmOverwrite = false; statusKind = 'ok';
      statusMsg = `✓ 已校验并原子落盘：日复盘 ${bundle?.date || res.target_id}.md`;
      say(statusMsg); emitReviewGenerated(res);
    } else if (st === 'CONFLICT' || res.error_code === 'FORMAL_REVIEW_EXISTS') {
      statusKind = 'err'; statusMsg = res.error || '同日已有正式稿或文件冲突，请勾选确认后强制覆盖';
    } else if (st === 'CANCELLED') {
      statusKind = ''; statusMsg = '已取消当前工单并释放槽位';
    } else {
      statusKind = 'err';
      statusMsg = `✗ ${res.error || '任务执行失败'}${res.error_detail ? `（${res.error_detail}）` : ''}`;
    }
    paintModal();
  };

  const schedulePoll = (runId, delayMs) => {
    stopPoll();
    const tok = pollToken;
    const alive = () => tok === pollToken && modal && !modal.hidden && activeRun && activeRun.run_id === runId;
    pollTimer = setTimeout(async () => {
      if (!alive()) return;
      try {
        const res = await reqJson('GET', `/api/ai/runs/${encodeURIComponent(runId)}`, null, { timeoutMs: TIMEOUT_FAST_MS });
        if (!alive()) return;
        activeRun = res;
        const st = String(res.status || '').toUpperCase();
        if (['COMMITTED', 'DONE', 'FAILED', 'CANCELLED', 'CONFLICT', 'EXPIRED'].includes(st)) return handleRunTerminal(res);
        statusMsg = st === 'WAITING_OUTPUT' ? '⏳ 正在监听 output/draft.md 落盘（1s 级轮询）…' : `⏳ 正在等待 ${curHostObj()?.label || '宿主'} 写入产物…`;
        paintModal(); schedulePoll(runId, delayMs);
      } catch (e) {
        if (!alive()) return;
        statusKind = 'err'; statusMsg = `⚠ 轮询异常：${e?.message || String(e)}`;
        paintModal(); schedulePoll(runId, Math.max(delayMs, 2000));
      }
    }, delayMs);
  };

  const runDispatch = async () => {
    if (busyDispatch || !bundle) return;
    const host = curHostObj();
    if (!host) return say('请先选择可用宿主');
    const kind = resolveExistingKind(bundle), tier = Number(host.tier || 3);
    if (kind === 'formal' && tier === 1 && !confirmOverwrite) return;
    busyDispatch = true; unavailableCandidates = []; statusKind = ''; statusMsg = `⏳ 正在向 ${host.label} 创建并派发工单…`; paintModal();
    try {
      const res = await reqJson('POST', '/api/ai/runs', {
        task_type: 'daily_review', requested_host: host.id, date: bundle.date,
        extra_note: String(extraNote || '').trim(), force_overwrite: !!confirmOverwrite,
      }, { timeoutMs: TIMEOUT_FAST_MS });
      activeRun = res;
      if (res.status === 'WAITING_OUTPUT') {
        const copied = await copyText(res.watch_command || '');
        statusKind = 'ok'; statusMsg = copied ? '✓ 已复制 3 行工单指令并开启 1s 落盘监听，保存即自动入库' : '✓ 工单已创建并开启 1s 监听（请手动复制下方指令）';
        say(statusMsg); schedulePoll(res.run_id, POLL_TIER2_MS);
      } else if (res.status === 'WAITING_PASTE') {
        const copied = await copyText(res.clipboard_prompt || '');
        statusKind = 'ok'; statusMsg = copied ? '✓ 已复制含 BP-RUN 信封的完整提示词，去豆包生成后点下方回填上屏' : '✓ 提示词已生成，请复制后去豆包生成再回填';
        say(statusMsg);
      } else if (res.status === 'RUNNING') {
        statusMsg = `⏳ 已派发至 ${host.label}（工单 ${res.run_id}），正在轮询结果…`;
        schedulePoll(res.run_id, POLL_TIER1_MS);
      } else {
        handleRunTerminal(res);
      }
    } catch (e) {
      const p = e?.payload;
      if (p?.error_code === 'HOST_UNAVAILABLE' && Array.isArray(p.candidates)) unavailableCandidates = p.candidates;
      statusKind = 'err'; statusMsg = `✗ 派发失败：${e?.message || String(e)}`;
    } finally { busyDispatch = false; paintModal(); }
  };

  const runCommitText = async (text, force = false) => {
    if (!activeRun?.run_id) return;
    statusKind = ''; statusMsg = '⏳ 正在校验 BP-RUN 信封与报头并原子落盘…'; paintModal();
    try {
      const payload = { force_overwrite: !!force };
      if (text !== null && text !== undefined) payload.pasted_text = String(text);
      const res = await reqJson('POST', `/api/ai/runs/${encodeURIComponent(activeRun.run_id)}/commit`, payload, { timeoutMs: TIMEOUT_FAST_MS });
      pasteOpen = false; pasteDraft = '';
      handleRunTerminal(res);
    } catch (e) {
      statusKind = 'err'; statusMsg = `✗ 提交失败：${e?.message || String(e)}`; paintModal();
    }
  };

  const runPasteCommit = async () => {
    if (!activeRun?.run_id) return say('请先点击上方生成带 BP-RUN 信封的提示词');
    try {
      const txt = await navigator.clipboard?.readText?.();
      if (txt && txt.trim()) return runCommitText(txt, confirmOverwrite);
    } catch {}
    pasteOpen = true; statusKind = ''; statusMsg = '未能自动读取剪贴板，请在下方文本框 Ctrl+V 粘贴后点击提交'; paintModal();
    modal?.querySelector('#air-paste-in')?.focus?.();
  };

  const runCancel = async () => {
    if (!activeRun?.run_id) return;
    stopPoll();
    try { const res = await reqJson('POST', `/api/ai/runs/${encodeURIComponent(activeRun.run_id)}/cancel`, {}, { timeoutMs: TIMEOUT_FAST_MS }); handleRunTerminal(res); }
    catch (e) { statusKind = 'err'; statusMsg = `✗ 取消失败：${e?.message || String(e)}`; paintModal(); }
  };

  const ensureModal = () => {
    if (modal) return modal;
    const el = Object.assign(document.createElement('div'), { id: 'ai-review-modal', className: 'air-mask', hidden: true });
    el.innerHTML = '<div class="air-dlg" role="dialog" aria-modal="true" aria-label="AI 每日复盘工坊"><div class="air-hd"><div class="air-hd-l"><span class="air-title">✨ AI 每日复盘工坊（免 API Key）</span><span class="air-sub" id="air-sub">正在读取今日盘后数据与持仓/选股池…</span></div><button type="button" class="air-x" data-air="close" aria-label="关闭">✕</button></div><div class="air-meta" id="air-meta"></div><div class="air-tabs" role="tablist"><button type="button" class="air-tab" data-airtab="workshop" role="tab">✨ 今日复盘工坊</button><button type="button" class="air-tab" data-airtab="skill" role="tab">🧩 内置只读契约（battle-panel）</button></div><div class="air-bd" id="air-bd"></div></div>';
    document.body.append(el);
    el.addEventListener('input', (ev) => {
      if (ev.target?.id === 'air-extra') extraNote = ev.target.value;
      else if (ev.target?.id === 'air-paste-in') pasteDraft = ev.target.value;
    });
    el.addEventListener('change', (ev) => {
      if (ev.target?.id !== 'air-overwrite' && ev.target?.id !== 'air-force-overwrite') return;
      confirmOverwrite = !!ev.target.checked;
      paintModal();
    });
    el.addEventListener('click', async (ev) => {
      if (ev.target === el) return closeModal();
      const btn = ev.target?.closest?.('[data-air], [data-airtab], [data-air-host]');
      if (!btn) return;
      if (btn.hasAttribute('data-airtab')) { activeTab = btn.getAttribute('data-airtab') || 'workshop'; return paintModal(); }
      if (btn.hasAttribute('data-air-host')) {
        if (btn.disabled) return;
        selectedHostId = btn.getAttribute('data-air-host') || selectedHostId;
        unavailableCandidates = [];
        return paintModal();
      }
      const act = btn.getAttribute('data-air');
      if (act === 'close') closeModal();
      else if (act === 'open-settings') jumpToHostSettings();
      else if (act === 'retry') openModal(lastDetail);
      else if (act === 'restart') { closeModal(); doRestart?.(); }
      else if (act === 'dispatch') await runDispatch();
      else if (act === 'cancel-run') await runCancel();
      else if (act === 'force-commit') await runCommitText(null, true);
      else if (act === 'paste-commit') await runPasteCommit();
      else if (act === 'toggle-paste') { pasteOpen = !pasteOpen; paintModal(); }
      else if (act === 'submit-paste') await runCommitText(pasteDraft, confirmOverwrite);
      else if (act === 'copy-watch') say((await copyText(activeRun?.watch_command || '')) ? '✓ 已重新复制 3 行工单指令' : '✗ 复制失败');
      else if (act === 'copy-clip') say((await copyText(activeRun?.clipboard_prompt || '')) ? '✓ 已重新复制含信封完整提示词' : '✗ 复制失败');
      else if (act === 'copy-skill-install') say((await copyText(bundle?.skill_install_prompt)) ? '✓ 已复制内置契约说明' : '✗ 复制失败');
      else if (act === 'copy-skill-contract') say((await copyText(bundle?.skill_contract_md)) ? '✓ 已复制每日复盘契约全文' : '✗ 复制失败');
      else if (act === 'open-review') { closeModal(); const c = findCardByPlugin?.('review'); if (c) selectCard?.(c.key); }
    });
    return (modal = el);
  };

  const openModal = async (detail) => {
    ensureModal(); closeSettings?.();
    if (activeRun && ['RUNNING', 'WAITING_OUTPUT'].includes(String(activeRun.status || '').toUpperCase()) && bundle) { modal.hidden = false; paintModal(); if (!pollTimer) schedulePoll(activeRun.run_id, activeRun.status === 'WAITING_OUTPUT' ? POLL_TIER2_MS : POLL_TIER1_MS); return; }
    try { loadAbortCtrl?.abort(); } catch {}
    loadAbortCtrl = new AbortController();
    const { signal } = loadAbortCtrl, seq = ++openSeq;
    lastDetail = detail || null; bundle = null; loadState = 'loading'; loadError = null;
    confirmOverwrite = false; statusMsg = ''; statusKind = ''; pasteOpen = false; pasteDraft = '';
    unavailableCandidates = []; activeTab = detail?.tab === 'skill' ? 'skill' : 'workshop';
    modal.hidden = false; paintModal();
    const d = detail?.date ? `?date=${encodeURIComponent(detail.date)}` : '';
    const [, promptRes] = await Promise.allSettled([settingsCtl.loadHosts({ signal }), reqJson('GET', `/api/ai/review/prompt${d}`, null, { timeoutMs: TIMEOUT_FAST_MS, signal })]);
    if (seq !== openSeq || signal.aborted) return;
    if (promptRes.status === 'fulfilled') { bundle = promptRes.value; loadState = 'ready'; loadError = null; }
    else { bundle = null; loadState = 'error'; loadError = promptRes.reason || new Error('读取失败'); }
    paintModal();
  };

  const closeModal = () => { stopPoll(); try { loadAbortCtrl?.abort(); } catch {} loadAbortCtrl = null; if (modal) modal.hidden = true; };
  const onOpenEvent = (ev) => openModal(ev?.detail), onSettingsEvent = () => jumpToHostSettings();
  const onKeydown = (ev) => { if (ev.key === 'Escape' && modal && !modal.hidden) closeModal(); };
  const docEvs = [['panel:open-ai-review', onOpenEvent], ['panel:open-ai-settings', onSettingsEvent], ['keydown', onKeydown]];
  docEvs.forEach(([e, fn]) => document.addEventListener(e, fn));
  settingsCtl.loadHosts();
  return {
    loadConfig: settingsCtl.loadHosts, openModal, closeModal, openSettings: jumpToHostSettings,
    destroy() { closeModal(); docEvs.forEach(([e, fn]) => document.removeEventListener(e, fn)); modal?.remove(); modal = null; },
  };
}
