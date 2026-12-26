// app/plugins/agent_arena/frontend/invite_handshake.js · 待连接票据 4 态握手反馈弹窗与轮询器（零裸色、兼容重发 Token）
import { esc } from '../../../web/shared/format.js';
import { CHIBI_SKINS, renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { labelOfThemeColor, renderChibiSkinGallery, themeColorClass } from './pixel_avatar.js?v=0.9.2';
import { copyArenaText, emitArenaToast } from './spectate_handshake.js?v=0.9.2';
import { normalizeHostTier, renderAutoWakeControlRow, renderHostTierSelector, renderWebAiCapabilityCard } from './host_guard.js?v=0.9.2';

function fmtClock(sec) {
  const s = Math.max(0, Math.floor(Number(sec || 0)));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m > 0 ? `${m}分${String(r).padStart(2, '0')}秒` : `${r}秒`;
}

export function renderPendingInvitesBar(state) {
  const list = Array.isArray(state?.pending_invites) ? state.pending_invites.filter((x) => x && x.is_active) : [];
  if (!list.length) return '';
  const items = list.slice(0, 3).map((inv) => {
    const stTxt = inv.stage === 'bootstrapped' ? '📦 已拉取 Skill · 待报到' : '⏳ 等待连接握手';
    return `
      <div class="aa-form-row" style="gap:6px">
        <span class="aa-badge is-pending">${stTxt}</span>
        <strong>${esc(inv.name || inv.agent_id)}</strong>
        <span class="aa-sub aa-mono">(${esc(inv.agent_id)})</span>
        <span class="aa-sub aa-mono">剩 ${fmtClock(inv.ttl_remaining_sec)}</span>
        <button type="button" class="aa-btn primary mini" data-aa-act="resume-pending-invite" data-aa-invite-id="${esc(inv.invite_id)}">📡 查看连接进度</button>
        <button type="button" class="aa-btn mini" data-aa-act="cancel-pending-invite" data-aa-invite-id="${esc(inv.invite_id)}">✕ 取消</button>
      </div>
    `;
  }).join('');
  return `
    <div class="aa-camp-banner">
      <div class="aa-form-row" style="gap:10px;flex:1 1 auto">
        <span class="aa-sub"><strong>💌 待连接邀请（未占正式席位）：</strong></span>
        ${items}
      </div>
    </div>
  `;
}

export function renderInviteHandshakeModal(modal, state = null) {
  const hostTier = normalizeHostTier(modal?.hostTier || 'full_local');
  const isRotate = modal?.mode === 'rotate';
  const stage = String(modal?.stage || 'waiting');
  const inv = modal?.invite || {};
  const seat = modal?.connectedSeat || null;
  const aid = seat?.agent_id || inv.agent_id || modal?.agentId || '';
  const name = seat?.name || inv.name || modal?.agentName || aid || 'AI 伙伴';
  if (!isRotate && hostTier === 'web_ai') {
    return `
      <div class="aa-modal" data-aa-invite-modal="web-ai">
        <div class="aa-card-hd">
          <h3 class="aa-card-t">${esc(modal?.title || '💌 新伙伴配对握手大厅')}</h3>
          <button type="button" class="aa-btn mini" data-aa-act="close-modal" aria-label="关闭弹窗">✕</button>
        </div>
        ${renderHostTierSelector(hostTier, { compact: true })}
        ${renderWebAiCapabilityCard()}
        <div class="aa-form-row" style="justify-content:flex-end;margin-top:4px">
          <button type="button" class="aa-btn" data-aa-act="close-modal">关闭</button>
        </div>
      </div>
    `;
  }
  const elapsed = Math.max(0, Math.floor(((modal?.nowMs || Date.now()) - (modal?.startedMs || Date.now())) / 1000));
  const ttlRem = Number(inv.ttl_remaining_sec ?? modal?.ttlRemainingSec ?? 0);
  const isConn = stage === 'connected';
  const isBoot = stage === 'bootstrapped';
  const isFail = stage === 'expired' || stage === 'cancelled' || stage === 'error';
  const radarCls = isConn ? 'is-connected' : (isBoot ? 'is-awake' : (isFail ? 'is-failed' : 'is-waiting'));

  let headline = isRotate ? `📡 正在等待「${esc(name)}」使用新密钥重连…` : `📡 正在等待「${esc(name)}」建立连接…`;
  let subline = modal?.copied
    ? '提示词已复制到剪贴板：请在外部 Agent 对话窗口粘贴执行，面板正在自动监测握手状态（此时尚未占用正式席位）。'
    : '尚未复制提示词：点击下方「📋 一键复制」发送给外部 Agent，完成首次报到后才会正式增加席位。';
  if (isBoot) {
    headline = `📦 「${esc(name)}」已拉取 Skill 装备包，等待首次报到亮灯…`;
    subline = '第 1 步装机已成功！等待 Agent 执行第 2 步 `checkin` 命令完成原子转正落席。';
  } else if (isConn) {
    headline = isRotate ? `🟢 「${esc(name)}」已使用新密钥重连成功！` : `🟢 「${esc(name)}」首次握手成功，已正式入席！`;
    subline = '模拟账本与专属会话通道已就绪，新手 4 关实操靶场资格完整可用。';
  } else if (stage === 'expired') {
    headline = `⌛ 「${esc(name)}」的邀请票据已过期（未占用正式席位）`;
    subline = modal?.errorMsg || '临时配对票据已超出有效期并自动失效；点击「换新码重试」可立即生成新提示词。';
  } else if (stage === 'cancelled') {
    headline = `⚪ 已取消「${esc(name)}」的入场邀请`;
    subline = '未产生任何正式席位或残留文件，随时可重新发起招募。';
  } else if (stage === 'error') {
    headline = `⚠️ 连接检测遇到异常`;
    subline = modal?.errorMsg || '请确认本地面板服务与 8819 网关处于运行状态，然后点击「一键重检」或「换新码」。';
  }

  const badgeTxt = isConn
    ? '已连接'
    : (isFail ? (stage === 'expired' ? '已过期' : '连接中断') : (isBoot ? `已装包 · ${fmtClock(elapsed)}` : `等待 ${fmtClock(elapsed)}`));
  const badgeCls = isConn ? 'is-online' : (isFail ? 'is-paused' : 'is-pending');
  const copyBadge = modal?.copied
    ? '<span class="aa-badge is-online">✓ 已复制提示词</span>'
    : '<span class="aa-badge is-pending">📋 待复制提示词</span>';

  const s1Cls = (modal?.copied || isBoot || isConn) ? 'is-done' : 'is-cur';
  const s2Cls = isConn ? 'is-done' : (isBoot ? 'is-done' : (modal?.copied ? 'is-cur' : ''));
  const s3Cls = isConn ? 'is-done' : (isBoot ? 'is-cur' : '');

  const inviteSkin = !isRotate && !isConn && !isFail ? String(modal?.inviteSkin ?? inv.chibi_skin ?? '') : '';
  const skinMeta = inviteSkin && CHIBI_SKINS[inviteSkin] ? CHIBI_SKINS[inviteSkin] : null;
  const skinFoldHtml = (!isRotate && !isConn && !isFail && inv.invite_id)
    ? `<details class="aa-hs-fold" data-aa-invite-skin-fold><summary>${skinMeta ? `🔒 预设伴侣形象：${esc(skinMeta.label)}（点此在发函前微调）` : '✨ 伴侣形象：由受邀 AI 报到时按模型自选（点此可预先指定）'}</summary>${renderChibiSkinGallery(inviteSkin, 'data-aa-pick-invite-skin', true, { seats: state?.seats, chibiSkins: state?.chibi_skins, excludeAgentId: aid })}</details>`
    : '';

  let connectedCardHtml = '';
  if (isConn && seat) {
    const skinId = resolveChibiSkinId(seat.chibi_skin || '', seat);
    const tcCls = themeColorClass(seat.theme_color);
    const ob = seat.onboarding || {};
    const needOnboard = !ob.graduated && ob.mode !== 'autonomous';
    const doneCnt = Array.isArray(ob.completed_stages) ? ob.completed_stages.length : 0;
    connectedCardHtml = `
      <div class="aa-hw-card">
        <div class="aa-hw-top">
          <div class="aa-form-row">
            ${renderPetAvatarImg(skinId, { size: 32 })}
            <div>
              <div><strong>${esc(seat.name)}</strong> <span class="aa-sub aa-mono">(${esc(seat.agent_id)})</span></div>
              <div class="aa-form-row" style="margin-top:3px">
                <span class="aa-tc-pill ${tcCls}"><i class="aa-tc-dot ${tcCls}"></i>${esc(seat.theme_color_label || labelOfThemeColor(seat.theme_color))}</span>
                <span class="aa-badge is-online">${esc(seat.session_binding?.label || '🟢 已上线')}</span>
                <span class="aa-badge">${esc(ob.badge || '🎯 新手靶场就绪')}</span>
              </div>
            </div>
          </div>
          <span class="aa-sub aa-mono">账本 ${esc(seat.sim_uid || '')}</span>
        </div>
        ${needOnboard ? `
          <div class="aa-bubble">
            🎯 <strong>新手 4 关实操靶场已就绪</strong>（当前进度 ${doneCnt}/4 关，100% 物理隔离不污染正式账本）。点击下方按钮可复制靶场开考指令发送给 Agent，或直接进入主页观察闯关进度！
          </div>
        ` : ''}
      </div>
    `;
  }

  const promptBlockHtml = !isConn ? `
    ${skinFoldHtml}
    <div class="aa-form-row" style="justify-content:space-between">
      <span class="aa-sub">${isRotate ? '重发密钥提示词（旧密钥已失效）' : '入场邀请提示词（仅完成首次报到后才正式落席）'}</span>
      <div class="aa-form-row">${copyBadge}${(!isRotate && ttlRem > 0 && !isFail) ? `<span class="aa-sub aa-mono">有效期剩 ${fmtClock(ttlRem)}</span>` : ''}</div>
    </div>
    <textarea class="aa-ta" readonly data-aa-prompt-text>${esc(modal?.text || '')}</textarea>
  ` : '';

  const ob = seat?.onboarding || {};
  const showOnboardBtn = isConn && seat && !ob.graduated && ob.mode !== 'autonomous';
  const footerLeft = isConn
    ? (showOnboardBtn ? '<button type="button" class="aa-btn warn" data-aa-act="copy-onboard-cmd">🎯 复制新手关卡指令</button>' : '<span></span>')
    : `
      <div class="aa-form-row">
        <button type="button" class="aa-btn primary" data-aa-act="copy-modal-text">📋 ${modal?.copied ? '重新复制提示词' : '一键复制提示词'}</button>
        <button type="button" class="aa-btn" data-aa-act="invite-recheck">↻ 立即重检</button>
        ${!isRotate ? '<button type="button" class="aa-btn" data-aa-act="invite-refresh">🔄 换新码</button>' : ''}
      </div>
    `;
  const footerRight = isConn
    ? '<button type="button" class="aa-btn up" data-aa-act="invite-enter-seat">🚀 进入伙伴主页</button>'
    : `
      <div class="aa-form-row">
        ${(!isRotate && !isFail) ? '<button type="button" class="aa-btn danger" data-aa-act="invite-cancel">取消邀请</button>' : ''}
        <button type="button" class="aa-btn" data-aa-act="close-modal">${isFail ? '关闭' : '稍后查看'}</button>
      </div>
    `;

  return `
    <div class="aa-modal" data-aa-invite-modal="${esc(stage)}">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">${esc(modal?.title || (isRotate ? '🔑 重发接入密钥 · 等待重连' : '💌 新伙伴配对握手大厅'))}</h3>
        <button type="button" class="aa-btn mini" data-aa-act="close-modal" aria-label="关闭弹窗">✕</button>
      </div>
      ${renderHostTierSelector(hostTier, { compact: true })}
      ${hostTier === 'local_manual' ? renderAutoWakeControlRow(hostTier, { idPrefix: 'aa-inv-hs' }) : ''}
      <div class="aa-hs-radar ${radarCls}" role="status" aria-live="polite">
        <div class="aa-hs-beacon" aria-hidden="true"><span class="aa-hs-ring"></span><span class="aa-hs-dot"></span></div>
        <div class="aa-hs-txt">
          <div class="aa-form-row" style="justify-content:space-between">
            <strong>${headline}</strong>
            <span class="aa-badge ${badgeCls} aa-mono">${esc(badgeTxt)}</span>
          </div>
          <div class="aa-sub">${esc(subline)}</div>
        </div>
      </div>
      <div class="aa-hs-steps">
        <div class="aa-hs-step ${s1Cls}"><span>${(modal?.copied || isBoot || isConn) ? '✓' : '1'}</span><span>复制提示词并粘贴到外部 Agent 专属看盘会话窗口</span></div>
        <div class="aa-hs-step ${s2Cls}"><span>${(isBoot || isConn) ? '✓' : '2'}</span><span>Agent 执行装机命令拉取独立 Skill 目录与私有凭证（<code>/arena/bootstrap</code>）</span></div>
        <div class="aa-hs-step ${s3Cls}"><span>${isConn ? '✓' : '3'}</span><span>${isRotate ? 'Agent 重新报到恢复在线连接' : 'Agent 完成 <code>checkin</code> 首次握手，原子转正席位并解锁新手 4 关靶场'}</span></div>
      </div>
      ${connectedCardHtml}
      ${promptBlockHtml}
      <div class="aa-form-row" style="justify-content:space-between;margin-top:4px">
        ${footerLeft}
        ${footerRight}
      </div>
    </div>
  `;
}

export function stopInvitePoller(card) {
  if (card._invTimer) {
    clearInterval(card._invTimer);
    card._invTimer = null;
  }
  card._invBusy = false;
}

export async function pollInviteOnce(card, manual = false) {
  const m = card._modal;
  if (card._unmounted || !m || m.kind !== 'invite-handshake' || card._invBusy) return;
  if (!manual && (m.stage === 'connected' || m.stage === 'cancelled')) {
    stopInvitePoller(card);
    return;
  }
  card._invBusy = true;
  try {
    m.nowMs = Date.now();
    if (m.mode === 'rotate') {
      const aid = m.agentId || card._activeId;
      const runFn = () => card._ctx.api.get(`/state?agent_id=${encodeURIComponent(aid)}`);
      const st = typeof card._runSilent === 'function' ? await card._runSilent(runFn) : await runFn();
      const seat = st?.seat;
      const reconnected = Boolean(
        seat && seat.agent_id === aid && (
          seat.status === 'ONLINE'
          || (seat.last_seen_at && m.prevLastSeen && seat.last_seen_at !== m.prevLastSeen)
          || Number(seat.session_epoch || 0) > Number(m.prevEpoch || 0)
        )
      );
      if (reconnected) {
        m.stage = 'connected';
        m.connectedSeat = seat;
        stopInvitePoller(card);
        await card._loadAll?.(true);
        emitArenaToast(`🟢 ${seat.name} 已使用新密钥重连上线！`);
      } else if (manual) {
        emitArenaToast('📡 暂未检测到新密钥报到，请确认 Agent 已执行装机与 checkin/resume');
      }
      card._patchInviteDom?.();
      return;
    }

    const iid = m.invite?.invite_id || m.inviteId;
    if (!iid) return;
    const runFn = () => card._ctx.api.get(`/invites/${encodeURIComponent(iid)}`);
    const res = typeof card._runSilent === 'function' ? await card._runSilent(runFn) : await runFn();
    if (card._unmounted || !card._modal || card._modal.kind !== 'invite-handshake') return;
    const inv = res?.invite || {};
    m.invite = inv;
    m.ttlRemainingSec = inv.ttl_remaining_sec;
    m.stage = inv.stage || 'waiting';
    m.errorMsg = '';
    if (m.stage === 'connected') {
      m.connectedSeat = res?.seat || inv.seat || null;
      stopInvitePoller(card);
      if (m.connectedSeat?.agent_id) card._activeId = m.connectedSeat.agent_id;
      await card._loadAll?.(true);
      emitArenaToast(`🟢 ${m.connectedSeat?.name || inv.name} 已握手转正落席！`);
    } else if (m.stage === 'expired' || m.stage === 'cancelled') {
      stopInvitePoller(card);
      await card._loadAll?.(true);
    } else if (manual) {
      emitArenaToast(m.stage === 'bootstrapped' ? '📦 已检测到装机成功，正等待 Agent 执行 checkin 报到…' : '📡 暂未检测到 Agent 连接，请确认已发送提示词并已启动 8819 网关');
    }
    card._patchInviteDom?.();
  } catch (err) {
    if (manual) {
      m.stage = 'error';
      m.errorMsg = `检测连接失败：${err?.message || err}`;
      card._patchInviteDom?.();
      emitArenaToast(m.errorMsg);
    }
  } finally {
    card._invBusy = false;
  }
}

export function startInvitePoller(card) {
  stopInvitePoller(card);
  card._invTimer = setInterval(() => { void pollInviteOnce(card, false); }, 1500);
}

export async function refreshInviteModal(card) {
  const m = card._modal;
  const iid = m?.invite?.invite_id || m?.inviteId;
  if (!iid) return;
  const res = await card._ctx.api.post(`/invites/${encodeURIComponent(iid)}/refresh`, { ttl_seconds: 1800 });
  m.invite = res.invite;
  m.text = res.invite_prompt || '';
  m.stage = 'waiting';
  m.copied = false;
  m.errorMsg = '';
  m.startedMs = Date.now();
  m.nowMs = Date.now();
  m.ttlRemainingSec = res.invite?.ttl_remaining_sec ?? 1800;
  card._render?.();
  startInvitePoller(card);
  emitArenaToast('🔄 已换发新邀请码，旧码已作废');
}

export async function cancelInviteById(card, inviteId) {
  if (!inviteId) return;
  await card._ctx.api.post(`/invites/${encodeURIComponent(inviteId)}/cancel`, {});
  if (card._modal?.kind === 'invite-handshake' && (card._modal.invite?.invite_id === inviteId || card._modal.inviteId === inviteId)) {
    stopInvitePoller(card);
    card._modal = null;
  }
  await card._loadAll?.(true);
  emitArenaToast('✕ 已取消待连接邀请（未占用任何正式席位）');
}

export async function copyOnboardCommandFromModal(card) {
  const m = card._modal;
  const prompt = m?.invite?.onboard_prompt || m?.invite?.onboard_cmd || `python examples/agent_skills/agent-arena/scripts/arena_client.py --seat-dir "${m?.invite?.seat_dir || ''}" onboard start`;
  const ok = await copyArenaText(prompt);
  emitArenaToast(ok ? '🎯 已复制新手 4 关靶场指令，粘贴给 Agent 即可闯关！' : '复制失败，请手动执行 onboard start');
}

export async function submitRecruitInviteForm(card, fd) {
  const hostTier = normalizeHostTier(card._hostTier || card._modal?.hostTier || 'full_local');
  const rawWt = String(fd.get('wake_transport') || 'inbox_only');
  const wake_transport = hostTier === 'full_local'
    ? (fd.get('auto_wake_enabled') !== null ? (rawWt === 'inbox_only' ? 'bound_session' : rawWt) : 'inbox_only')
    : 'inbox_only';
  const payload = {
    agent_id: String(fd.get('agent_id') || '').trim().toLowerCase(),
    name: String(fd.get('name') || '').trim(),
    style_profile: String(fd.get('style_profile') || 'balanced'),
    onboarding_mode: String(fd.get('onboarding_mode') || 'standard'),
    scope: String(fd.get('scope') || 'full_trade'),
    wake_transport,
    theme_color: String(fd.get('theme_color') || '').trim(),
    chibi_skin: String(fd.get('chibi_skin') || '').trim(),
    ap_daily_budget: Number(fd.get('ap_daily_budget') || 8),
  };
  const res = await card._ctx.api.post('/invites', payload);
  card._modal = {
    kind: 'invite-handshake', mode: 'invite', stage: 'waiting', copied: false, hostTier,
    invite: res?.invite || {}, inviteId: res?.invite?.invite_id || '',
    inviteSkin: res?.invite?.chibi_skin || payload.chibi_skin || '',
    agentId: payload.agent_id, agentName: payload.name,
    title: '💌 已签发临时配对票据 · 等待 Agent 握手落席',
    text: res?.invite_prompt || '',
    startedMs: Date.now(), nowMs: Date.now(), ttlRemainingSec: res?.invite?.ttl_remaining_sec ?? 1800,
  };
  await card._loadAll?.(true);
  startInvitePoller(card);
  emitArenaToast(`💌 已为「${payload.name}」签发配对邀请（完成首次报到后才会正式增加席位）`);
}

export async function startRotateTokenHandshake(card) {
  if (!card._activeId) return;
  const hostTier = normalizeHostTier(card._hostTier || card._modal?.hostTier || 'full_local');
  const prevSeat = card._state?.seat || {};
  const res = await card._ctx.api.post(`/seats/${encodeURIComponent(card._activeId)}/token`, { rotate: true });
  card._modal = {
    kind: 'invite-handshake', mode: 'rotate', stage: 'waiting', copied: false, hostTier,
    agentId: res?.seat?.agent_id || card._activeId, agentName: res?.seat?.name || prevSeat.name || card._activeId,
    prevLastSeen: prevSeat.last_seen_at || '', prevEpoch: Number(prevSeat.session_epoch || 0),
    title: '🔑 已重发接入密钥 · 等待 Agent 重连握手', text: res?.invite_prompt || '',
    startedMs: Date.now(), nowMs: Date.now(),
  };
  await card._loadAll?.(true);
  startInvitePoller(card);
  emitArenaToast('🔑 接入密钥已重发，旧密钥已失效，正在监测重连状态');
}

export async function handleInviteAction(card, act, actBtn) {
  if (act === 'invite-recheck') {
    await pollInviteOnce(card, true);
    return true;
  }
  if (act === 'invite-refresh') {
    await refreshInviteModal(card);
    return true;
  }
  if (act === 'invite-cancel') {
    const iid = card._modal?.invite?.invite_id || card._modal?.inviteId || '';
    if (iid) await cancelInviteById(card, iid);
    return true;
  }
  if (act === 'cancel-pending-invite') {
    await cancelInviteById(card, actBtn.getAttribute('data-aa-invite-id') || '');
    return true;
  }
  if (act === 'resume-pending-invite') {
    const iid = actBtn.getAttribute('data-aa-invite-id') || '';
    if (!iid) return true;
    const prev = (card._modal?.kind === 'invite-handshake' && (card._modal?.invite?.invite_id || card._modal?.inviteId) === iid) ? card._modal : null;
    // 只读查看进度：走 GET /invites/{id}，不触发换新码，避免轮换 token 与把 BOOTSTRAPPED 重置为 WAITING
    const res = await card._ctx.api.get(`/invites/${encodeURIComponent(iid)}`);
    const inv = res?.invite || {};
    const stage = inv.stage || 'waiting';
    const isDead = stage === 'expired' || stage === 'cancelled';
    card._modal = {
      kind: 'invite-handshake', mode: 'invite', stage, copied: Boolean(prev?.copied),
      hostTier: normalizeHostTier(card._hostTier || prev?.hostTier || 'full_local'),
      invite: inv, inviteId: inv.invite_id || iid, inviteSkin: inv.chibi_skin || '',
      agentId: inv.agent_id || '', agentName: inv.name || '',
      connectedSeat: stage === 'connected' ? (res?.seat || inv.seat || null) : null,
      text: prev?.text || '', title: '💌 连接进度 · 只读查看（不更换邀请码）',
      startedMs: prev?.startedMs || Date.now(), nowMs: Date.now(), ttlRemainingSec: inv.ttl_remaining_sec ?? 0,
    };
    card._render?.();
    if (!isDead && stage !== 'connected') startInvitePoller(card);
    else stopInvitePoller(card);
    emitArenaToast(stage === 'connected' ? '🟢 该邀请已完成握手转正' : (stage === 'bootstrapped' ? '📦 已拉取 Skill，等待首次报到（邀请码保持有效）' : '📡 已打开连接进度（原邀请码保持有效）'));
    return true;
  }
  if (act === 'copy-onboard-cmd') {
    await copyOnboardCommandFromModal(card);
    return true;
  }
  if (act === 'invite-enter-seat') {
    const aid = card._modal?.connectedSeat?.agent_id || card._modal?.agentId || '';
    stopInvitePoller(card);
    card._modal = null;
    if (aid) card._activeId = aid;
    card._tab = 'live';
    await card._loadAll?.(true);
    return true;
  }
  return false;
}
