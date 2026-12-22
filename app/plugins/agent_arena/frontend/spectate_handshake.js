// app/plugins/agent_arena/frontend/spectate_handshake.js · 三段式开房连接握手雷达与战役启停编排
import { esc } from '../../../web/shared/format.js';

export function emitArenaToast(text, doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  try {
    d?.dispatchEvent?.(new CustomEvent('panel:toast', { detail: { text: String(text || '') } }));
  } catch {}
}

export function openArenaKline(code, name, doc) {
  if (!code) return;
  const d = doc || (typeof document !== 'undefined' ? document : null);
  try {
    d?.dispatchEvent?.(new CustomEvent('panel:open-kline', { detail: { code, name: name || '' }, bubbles: true, cancelable: true }));
  } catch {}
}

export async function copyArenaText(text, env = {}) {
  const raw = String(text || '');
  if (!raw) return false;
  const nav = env.navigator || (typeof navigator !== 'undefined' ? navigator : null);
  const doc = env.doc || (typeof document !== 'undefined' ? document : null);
  try {
    if (nav?.clipboard?.writeText) {
      await nav.clipboard.writeText(raw);
      return true;
    }
  } catch {}
  try {
    if (!doc?.createElement || !doc?.body) return false;
    const ta = doc.createElement('textarea');
    ta.value = raw;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    doc.body.appendChild(ta);
    ta.select();
    const ok = Boolean(doc.execCommand?.('copy'));
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

export function renderSpectateHandshakeModal(modal) {
  const items = Array.isArray(modal?.items) ? modal.items : [];
  const isMulti = items.length >= 2;
  const stage = String(modal?.stage || 'waiting');
  const name = modal?.agentName || modal?.agentId || 'AI 伙伴';
  const sec = Math.max(0, Math.floor(((modal?.nowMs || Date.now()) - (modal?.startedMs || Date.now())) / 1000));
  const isConn = stage === 'connected';
  const isAwake = stage === 'awake' || Boolean(modal?.autoWake);
  const stateCls = isConn ? 'is-connected' : (isAwake ? 'is-awake' : 'is-waiting');

  if (isMulti) {
    const connCnt = items.filter((it) => it.stage === 'connected').length;
    const autoCnt = items.filter((it) => it.auto_wake).length;
    const mHead = connCnt > 0
      ? `🟢 已有 ${connCnt}/${items.length} 只伙伴入场开考！`
      : `🎺 已发起 ${items.length} 宠同题战役（自动唤醒 ${autoCnt} 宠），等待握手入场…`;
    const mSub = connCnt > 0
      ? '你可直接切入全屏全景跟看（底栏支持同场一键秒切不同伙伴视角），或前往副本训练战绩页对比走势。'
      : '已绑定看盘会话的伙伴将在 1.5s 内自动开考；未绑定或会话待接续的伙伴可点击右侧按钮复制开考词发送。';
    const rowsHtml = items.map((it, idx) => {
      const itConn = it.stage === 'connected';
      const badge = itConn
        ? '<span class="aa-badge is-online">🟢 已入场开考</span>'
        : (it.auto_wake
          ? '<span class="aa-badge is-sleeping">⚡ 已自动唤醒原会话 · 等待握手</span>'
          : `<span class="aa-badge is-paused">${esc(it.wake_label || '⚠️ 待手动复制开考词')}</span>`);
      return `
        <div class="aa-hw-card">
          <div class="aa-hw-top">
            <div class="aa-form-row"><strong>#${idx + 1} ${esc(it.name)}</strong>${badge}</div>
            <div class="aa-form-row">
              ${itConn && it.replayUid ? `<button type="button" class="aa-btn up mini" data-aa-act="spectate-seat" data-aa-agent="${esc(it.agent_id)}" data-aa-replay-uid="${esc(it.replayUid)}">🎥 全屏观战</button>` : ''}
              <button type="button" class="aa-btn ${it.auto_wake ? '' : 'primary '}mini" data-aa-copy-batch="${idx}">📋 复制开考词</button>
            </div>
          </div>
          ${it.auto_wake ? '' : `<textarea class="aa-ta" readonly style="min-height:72px">${esc(it.exam_prompt || '')}</textarea>`}
        </div>
      `;
    }).join('');
    return `
      <div class="aa-modal" data-aa-handshake-modal="${esc(stage)}">
        <div class="aa-card-hd">
          <h3 class="aa-card-t">🕰️ 多宠同题战役联机大厅 · ${esc(modal?.campaignTitle || '同题推演')}${modal?.blindMode ? '（🕶️ 防背题盲测）' : ''}</h3>
          <button type="button" class="aa-btn mini" data-aa-act="close-modal" aria-label="关闭弹窗">✕</button>
        </div>
        <div class="aa-hs-radar ${stateCls}" role="status" aria-live="polite">
          <div class="aa-hs-beacon" aria-hidden="true"><span class="aa-hs-ring"></span><span class="aa-hs-dot"></span></div>
          <div class="aa-hs-txt">
            <div class="aa-form-row" style="justify-content:space-between">
              <strong>${mHead}</strong>
              <span class="aa-badge ${connCnt > 0 ? 'is-online' : 'is-pending'} aa-mono">${connCnt > 0 ? `${connCnt}/${items.length} 已连接` : `等待 ${sec}s`}</span>
            </div>
            <div class="aa-sub">${mSub}</div>
          </div>
        </div>
        <div class="aa-list">${rowsHtml}</div>
        <div class="aa-form-row" style="justify-content:flex-end;margin-top:4px">
          ${modal?.connectedPoll ? '<button type="button" class="aa-btn up" data-aa-act="enter-handshake-now">🚀 切入全屏多宠同台观战</button>' : ''}
          <button type="button" class="aa-btn primary" data-aa-act="finish-multi-to-derby">🏰 前往副本训练战绩观赛</button>
        </div>
      </div>
    `;
  }

  const headline = isConn
    ? `🟢 「${esc(name)}」已连接就位！`
    : (stage === 'awake'
      ? `⚡ 「${esc(name)}」已响应唤醒，正在构建历史沙箱…`
      : (modal?.autoWake
        ? `⚡ 已自动唤醒「${esc(name)}」原看盘会话，正在等待连接战役房间…`
        : `📡 正在等待「${esc(name)}」连接战役房间…`));
  const subline = modal?.statusMessage
    ? esc(modal.statusMessage)
    : (isConn
      ? '时空握手已完成，正在一同切入全站全景模拟模式，实时弹窗直播它的想法与操作…'
      : (modal?.autoWake
        ? '开考指令已由后台 1.5s 直连投递至原绑定会话（免手动粘贴）；下方保留原文供随时备用复制。'
        : `开考指令${modal?.copied ? '已自动复制到剪贴板' : '已生成'}，请粘贴到外部 AI 助手窗口发送。`));

  const s2Cls = isConn ? 'is-done' : (isAwake ? 'is-cur' : '');
  const s3Cls = isConn ? 'is-cur' : '';
  const step2Txt = modal?.autoWake
    ? `后台自动拍醒「${esc(name)}」原绑定会话并等待调用 <code>replay_start</code> 握手`
    : `粘贴给「${esc(name)}」并等待调用 <code>replay_start</code> 握手`;

  return `
    <div class="aa-modal" data-aa-handshake-modal="${esc(stage)}">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🕰️ 全景战役实况联机大厅 · ${esc(modal?.campaignTitle || '历史推演')}</h3>
        <button type="button" class="aa-btn mini" data-aa-act="cancel-handshake" aria-label="取消等待">✕</button>
      </div>
      <div class="aa-hs-radar ${stateCls}" role="status" aria-live="polite">
        <div class="aa-hs-beacon" aria-hidden="true"><span class="aa-hs-ring"></span><span class="aa-hs-dot"></span></div>
        <div class="aa-hs-txt">
          <div class="aa-form-row" style="justify-content:space-between">
            <strong>${headline}</strong>
            <span class="aa-badge ${isConn ? 'is-online' : 'is-pending'} aa-mono">${isConn ? '握手成功' : `等待 ${sec}s`}</span>
          </div>
          <div class="aa-sub">${subline}</div>
        </div>
      </div>
      <div class="aa-hs-steps">
        <div class="aa-hs-step is-done"><span>1</span><span>开启独立战役房间并生成实况开考指令${modal?.blindMode ? '（🕶️ 防背题盲测）' : ''}</span></div>
        <div class="aa-hs-step ${s2Cls}"><span>${isConn ? '✓' : '2'}</span><span>${step2Txt}</span></div>
        <div class="aa-hs-step ${s3Cls}"><span>${isConn ? '✓' : '3'}</span><span>全站自动切入全景模拟模式，右下角实时直播想法与落单</span></div>
      </div>
      <details class="aa-hs-fold"${(!modal?.autoWake && modal?.copied === false) ? ' open' : ''}>
        <summary>${modal?.autoWake ? '备用：查看或手动复制开考提示词原文' : '查看或手动全选开考提示词原文'}</summary>
        <textarea class="aa-ta" readonly data-aa-prompt-text>${esc(modal?.text || '')}</textarea>
      </details>
      <div class="aa-form-row" style="justify-content:space-between;margin-top:4px">
        <button type="button" class="aa-btn" data-aa-act="copy-modal-text">📋 ${modal?.copied ? '重新复制开考提示词' : '一键复制开考提示词'}</button>
        <div class="aa-form-row">
          ${isConn
            ? '<button type="button" class="aa-btn up" data-aa-act="enter-handshake-now">🚀 立即进入全景跟看</button>'
            : '<button type="button" class="aa-btn" data-aa-act="cancel-handshake">取消等待</button>'}
        </div>
      </div>
    </div>
  `;
}

export function stopHandshakePoller(card) {
  if (card._hsTimer) {
    clearInterval(card._hsTimer);
    card._hsTimer = null;
  }
  if (card._hsEnterTimer) {
    clearTimeout(card._hsEnterTimer);
    card._hsEnterTimer = null;
  }
  card._hsBusy = false;
}

export async function openCampaignLaunchModal(card, opts = {}) {
  const seats = Array.isArray(card._state?.seats) ? card._state.seats : [];
  if (!card._activeId && !seats.length) return;
  let presets = [], defaultStartDate = '';
  try {
    const resp = await fetch('/api/p/sim/replay/windows');
    if (resp.ok) {
      const doc = await resp.json();
      presets = Array.isArray(doc?.presets) ? doc.presets : [];
      defaultStartDate = presets[0]?.start_date || doc?.windows?.full_fidelity?.start || '';
    }
  } catch {}
  stopHandshakePoller(card);
  const onlineIds = seats.filter((s) => s.status !== 'PAUSED').map((s) => s.agent_id);
  const checkedIds = opts.checkAll
    ? (onlineIds.length ? onlineIds : seats.map((s) => s.agent_id))
    : (card._activeId ? [card._activeId] : (onlineIds.length ? [onlineIds[0]] : []));
  card._modal = { kind: 'campaign-launch', presets, defaultStartDate, seats, checkedIds };
  card._render();
}

export function startHandshakePoller(card, onConnected) {
  stopHandshakePoller(card);
  const pollOnce = async () => {
    const m = card._modal;
    if (card._unmounted || !m || m.kind !== 'spectate-handshake' || card._hsBusy) return;
    card._hsBusy = true;
    try {
      m.nowMs = Date.now();
      if (Array.isArray(m.items) && m.items.length >= 2) {
        let newlyConn = false;
        for (const it of m.items) {
          if (it.stage === 'connected') continue;
          const qs = `since_seq=${encodeURIComponent(it.cursor_seq || 0)}&ticket_id=${encodeURIComponent(it.ticket_id || '')}&heartbeat=1`;
          const runFn = () => card._ctx.api.get(`/seats/${encodeURIComponent(it.agent_id)}/spectate/poll?${qs}`).catch(() => null);
          const poll = typeof card._runSilent === 'function' ? await card._runSilent(runFn) : await runFn();
          if (!poll) continue;
          if (poll?.handshake?.status === 'connected' && poll?.sim_session) {
            it.stage = 'connected';
            it.replayUid = poll.watched_replay_uid || poll.sim_session.session_id || '';
            if (!m.connectedPoll) m.connectedPoll = poll;
            newlyConn = true;
          } else if (poll?.handshake?.status === 'awake') {
            it.stage = 'awake';
          }
        }
        if (m.items.every((it) => it.stage === 'connected')) m.stage = 'connected';
        else if (m.items.some((it) => it.stage === 'connected' || it.stage === 'awake')) m.stage = 'awake';
        if (newlyConn) {
          void card._loadAll?.(true);
          void card._companion?.pollOnce?.();
        }
        card._patchHandshakeDom?.();
        return;
      }

      const qs = `since_seq=${encodeURIComponent(m.cursorSeq || 0)}&ticket_id=${encodeURIComponent(m.ticketId || '')}&heartbeat=1`;
      const runFn = () => card._ctx.api.get(`/seats/${encodeURIComponent(m.agentId)}/spectate/poll?${qs}`);
      const poll = typeof card._runSilent === 'function' ? await card._runSilent(runFn) : await runFn();
      if (card._unmounted || !card._modal || card._modal.kind !== 'spectate-handshake') return;
      const hs = poll?.handshake || {};
      m.nowMs = Date.now();
      if (hs.message && !(m.autoWake && hs.status === 'waiting')) m.statusMessage = hs.message;
      if (hs.status === 'connected' && poll?.sim_session) {
        m.stage = 'connected';
        m.connectedPoll = poll;
        card._render();
        stopHandshakePoller(card);
        emitArenaToast(`🟢 ${m.agentName} 已连接！正在一同进入全景模拟模式…`);
        card._hsEnterTimer = setTimeout(() => {
          card._hsEnterTimer = null;
          if (card._unmounted) return;
          if (card._modal?.kind === 'spectate-handshake') {
            card._modal = null;
            card._render();
          }
          onConnected?.(poll);
        }, 720);
        return;
      }
      if (hs.status === 'awake') m.stage = 'awake';
      card._patchHandshakeDom?.();
    } catch {
      /* ignore transient poll error */
    } finally {
      card._hsBusy = false;
    }
  };

  card._hsTimer = setInterval(pollOnce, 1000);
}

export async function submitCampaignLaunchForm(card, fd, onConnected) {
  if (card._campaignBusy) return;
  const checkedIds = fd.getAll('agent_ids').map((x) => String(x || '').trim()).filter(Boolean);
  const agentIds = checkedIds.length ? checkedIds : (card._activeId ? [card._activeId] : []);
  if (!agentIds.length) { emitArenaToast('请至少勾选 1 只参战伙伴'); return; }
  card._campaignBusy = true;
  const campaignDays = Math.max(2, Math.min(30, Number(fd.get('campaign_days') || 5)));
  const launchForm = card._root?.querySelector?.('[data-aa-campaign-form]') || null;
  const startDate = String(fd.get('start_date') || '').trim().replace(/-/g, '');
  let presetId = String(fd.get('preset_id') || '').trim();
  if (presetId) {
    const presetBtn = Array.from(launchForm?.querySelectorAll?.('[data-aa-pick-preset]') || [])
      .find((el) => el.getAttribute('data-aa-pick-preset') === presetId);
    const presetDate = String(presetBtn?.getAttribute('data-aa-pdate') || '').trim().replace(/-/g, '');
    if (presetDate && startDate !== presetDate) {
      presetId = '';
      const presetInput = launchForm?.querySelector?.('input[name="preset_id"]');
      if (presetInput) presetInput.value = '';
    }
  }
  const payload = {
    agent_ids: agentIds,
    preset_id: presetId,
    start_date: startDate,
    campaign_days: campaignDays,
    initial_cash: Number(fd.get('initial_cash') || 500000),
    blind_mode: fd.get('blind_mode') === '1',
    title: String(fd.get('title') || '').trim(),
    notify_inbox: true,
    auto_wake: true,
  };
  const submitBtn = card._root?.querySelector?.('[data-aa-campaign-form] button[type="submit"]') || null;
  const origBtnTxt = submitBtn?.textContent || '';
  if (submitBtn) {
    submitBtn.disabled = true;
    submitBtn.textContent = `⏳ 正在唤醒 ${agentIds.length} 只伙伴进入战役…`;
  }
  emitArenaToast(`⏳ 正在发起战役并唤醒 ${agentIds.length} 只伙伴…`);
  let res;
  try {
    res = await card._ctx.api.post('/derby/campaign_prompts', payload);
  } catch (err) {
    card._campaignBusy = false;
    if (submitBtn) { submitBtn.disabled = false; submitBtn.textContent = origBtnTxt || '🚀 发起战役并自动唤醒'; }
    emitArenaToast(`发起战役失败：${err?.message || err}`);
    throw err;
  }
  card._campaignBusy = false;
  const items = (Array.isArray(res?.items) ? res.items : []).map((it) => ({ ...it, stage: it.auto_wake ? 'awake' : 'waiting', replayUid: '' }));
  const campaignTitle = res?.title || payload.title || payload.preset_id || payload.start_date || '全景模拟战役';

  if (items.length <= 1) {
    const first = items[0] || {};
    const aid = first.agent_id || agentIds[0];
    const seatName = first.name || card._state?.seat?.name || aid;
    const prompt = first.exam_prompt || '';
    const autoWake = Boolean(first.auto_wake);
    const copied = autoWake ? false : await copyArenaText(prompt);
    card._activeId = aid;
    card._modal = {
      kind: 'spectate-handshake',
      stage: 'waiting',
      autoWake,
      agentId: aid,
      agentName: seatName,
      ticketId: first.ticket_id || '',
      cursorSeq: Number(first.cursor_seq || 0),
      campaignTitle,
      blindMode: payload.blind_mode,
      text: prompt,
      copied,
      items,
      results: items,
      startedMs: Date.now(),
      nowMs: Date.now(),
      statusMessage: first.auto_wake ? '' : (first.wake_label || ''),
      connectedPoll: null,
    };
    card._render();
    void card._companion?.pollOnce?.();
    emitArenaToast(autoWake
      ? `⚡ 已自动唤醒「${seatName}」原看盘会话，等待接入全景房间…`
      : (copied ? `📡 房间已开启且提示词已复制，请粘贴给 ${seatName}…` : '📡 战役房间已开启，请复制提示词发送给 AI 助手'));
    startHandshakePoller(card, onConnected);
    return;
  }

  card._derbyScope = 'campaign';
  card._modal = {
    kind: 'spectate-handshake',
    stage: items.some((x) => x.auto_wake) ? 'awake' : 'waiting',
    campaignTitle,
    blindMode: payload.blind_mode,
    items,
    results: items,
    startedMs: Date.now(),
    nowMs: Date.now(),
    connectedPoll: null,
  };
  card._render?.();
  emitArenaToast(`🎺 已发起 ${items.length} 宠同题战役（自动唤醒 ${res?.auto_woken_count || 0} 宠）！`);
  await card._loadAll(true);
  void card._companion?.pollOnce?.();
  startHandshakePoller(card, onConnected);
}

export async function archiveAgentCampaign(card, replayUid, overlayCtl) {
  if (!card._activeId || !replayUid) return;
  if (overlayCtl?.getState?.()?.replayUid === replayUid) {
    await overlayCtl.exitSpectate({ stopCampaign: false, silent: true });
  }
  await fetch('/api/p/sim/replay/stop', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: replayUid, set_active: false }),
  }).catch(() => null);
  await card._ctx.api.post(`/seats/${encodeURIComponent(card._activeId)}/campaigns/${encodeURIComponent(replayUid)}/archive`, {});
  emitArenaToast('✓ 已安全结束并归档该场全景战役');
  await card._loadAll(true);
}
