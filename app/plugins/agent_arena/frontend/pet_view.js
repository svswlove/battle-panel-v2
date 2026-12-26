// app/plugins/agent_arena/frontend/pet_view.js · 顶部控制栏、席位招募邀请函（含伴侣形象防撞车画廊）与席位持仓状态卡片
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { renderCampaignLaunchModal } from './campaign_view.js?v=0.9.2';
import { renderSpectateHandshakeModal } from './spectate_handshake.js?v=0.9.2';
import { THEME_COLOR_META, THEME_COLOR_ORDER, labelOfThemeColor, renderChibiSkinGallery, renderProfileModal, themeColorClass } from './pixel_avatar.js?v=0.9.2';
import { CHIBI_SKINS, renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { renderSkinPacksModal } from './skin_pack_modal.js?v=0.9.2';
import { renderPetStrengthSection } from './pet_strength_view.js?v=0.9.2';
import { renderInviteHandshakeModal } from './invite_handshake.js?v=0.9.2';
import { normalizeHostTier, renderAutoWakeControlRow, renderHostTierSelector, renderWebAiCapabilityCard } from './host_guard.js?v=0.9.2';

function resolveSeatStatusBadge(seat) {
  if (!seat) return { text: '⚪ 暂无席位', cls: '', lost: false };
  if (seat.status === 'PAUSED') return { text: '⏸ 休战省流中', cls: 'is-paused', lost: false };
  if (seat.status === 'PENDING_CHECKIN') return { text: '⏳ 待入场', cls: 'is-pending', lost: false };
  if (seat.session_binding?.state === 'LOST') return { text: '⚠️ 会话待接续', cls: 'is-paused', lost: true };
  if (seat.status === 'ONLINE') return { text: '🟢 自动参战中', cls: 'is-online', lost: false };
  if (seat.status === 'SLEEPING') return { text: '💤 休市待命', cls: 'is-sleeping', lost: false };
  return { text: '⚪ 待命', cls: '', lost: false };
}

const STYLE_LABELS = {
  balanced: '全能均衡',
  short_term: '短线游资',
  value: '价值波段',
};

export function renderTopbar(state) {
  const seats = Array.isArray(state?.seats) ? state.seats : [];
  const activeId = state?.active_agent_id || state?.seat?.agent_id || '';
  const seat = state?.seat || null;
  const st = resolveSeatStatusBadge(seat);
  const sbTitle = seat?.session_binding?.label || '';
  const menuItems = seat ? `
    ${seat.status === 'PAUSED'
      ? `<button type="button" class="aa-menu-item" data-aa-act="toggle-pause-seat" data-aa-agent="${esc(seat.agent_id)}" data-aa-paused="0">▶ 恢复参战</button>`
      : `<button type="button" class="aa-menu-item" data-aa-act="toggle-pause-seat" data-aa-agent="${esc(seat.agent_id)}" data-aa-paused="1">⏸ 暂停休战（省 Token）</button>`}
    <button type="button" class="aa-menu-item" data-aa-act="copy-resume">🔄 换新会话接续</button>
    <button type="button" class="aa-menu-item" data-aa-act="rotate-token">🔑 重发接入密钥</button>
    <button type="button" class="aa-menu-item" data-aa-act="open-profile">🎨 席位档案与战袍色</button>
    <button type="button" class="aa-menu-item" data-aa-act="open-skin-packs">📦 皮肤扩展包中心</button>
    <button type="button" class="aa-menu-item" data-aa-act="toggle-ghost">👻 收起为迷你胶囊</button>
    <button type="button" class="aa-menu-item" data-aa-act="disable-arena">🔇 关闭桌宠陪伴（纯看盘）</button>
    <div class="aa-menu-sep"></div>
    <button type="button" class="aa-menu-item is-danger" data-aa-act="open-delete-seat" data-aa-agent="${esc(seat.agent_id)}">🗑️ 删除当前席位…</button>
  ` : `
    <button type="button" class="aa-menu-item" data-aa-act="open-skin-packs">📦 皮肤扩展包中心</button>
    <button type="button" class="aa-menu-item" data-aa-act="toggle-ghost">👻 收起为迷你胶囊</button>
    <button type="button" class="aa-menu-item" data-aa-act="disable-arena">🔇 关闭桌宠陪伴（纯看盘）</button>
  `;

  const deskItems = seats.map((s, idx) => {
    const onDesk = s.desktop_enabled !== false;
    const isActive = s.agent_id === activeId;
    const sSkin = resolveChibiSkinId(s.chibi_skin || '', s, idx);
    const pauseTag = s.status === 'PAUSED' ? ' · 休战中' : '';
    return `<div class="aa-desk-chip ${themeColorClass(s.theme_color, idx)}${onDesk ? ' is-on' : ''}${isActive ? ' is-active' : ''}"><label class="aa-desk-chk" title="勾选在桌面常驻显示 ${esc(s.name)}"><input type="checkbox" data-aa-desk-toggle="${esc(s.agent_id)}"${onDesk ? ' checked' : ''} aria-label="桌面常驻显示 ${esc(s.name)}"></label><button type="button" class="aa-desk-pick" data-aa-act="select-seat" data-aa-keep-tab="1" data-aa-agent="${esc(s.agent_id)}" aria-current="${isActive ? 'true' : 'false'}" title="点击切换查看「${esc(s.name)}」(${esc(s.agent_id)})${pauseTag}">${renderPetAvatarImg(sSkin, { size: 15 })}<span>${esc(s.name)}</span></button></div>`;
  }).join('');
  const deskBarHtml = seats.length
    ? `<div class="aa-desk-bar" role="group" aria-label="伙伴切换与桌面常驻"><span class="aa-sub">🖥️ 伙伴常驻 / 点击切换：</span>${deskItems}</div>`
    : '';

  return `
    <header class="aa-topbar">
      <div class="aa-topbar-l">
        <h2 class="aa-title"><span aria-hidden="true">🐾</span> AI 伙伴管理台</h2>
        <span class="aa-badge ${st.cls}"${sbTitle ? ` title="${esc(sbTitle)}"` : ''}>${esc(st.text)}</span>
        ${seat?.status === 'PAUSED' ? `<button type="button" class="aa-btn mini" data-aa-act="toggle-pause-seat" data-aa-agent="${esc(seat.agent_id)}" data-aa-paused="0">▶ 恢复参战</button>` : ''}
        ${st.lost ? `<button type="button" class="aa-btn mini warn" data-aa-act="copy-resume">🔄 换新会话接续</button>` : ''}
      </div>
      <div class="aa-topbar-r">
        <button type="button" class="aa-btn primary" data-aa-act="open-recruit">+ 招募席位</button>
        <button type="button" class="aa-btn aa-icon-btn" data-aa-act="refresh" title="刷新状态" aria-label="刷新状态">↻</button>
        <details class="aa-more">
          <summary class="aa-btn" title="席位管理与更多操作">⋯ 管理</summary>
          <div class="aa-menu-pop">${menuItems}</div>
        </details>
      </div>
      ${deskBarHtml}
    </header>
  `;
}

export function renderPetSoulCard(state) {
  const seat = state?.seat;
  const mood = state?.mood || { emoji: '🐾', label: '待招募', diary: '点击上方「招募席位」生成专属邀请函迎入外部 Agent。' };
  const acct = state?.account || null;
  const ap = seat?.ap || { daily_budget: 8, used_today: 0, remaining: 8 };
  const apPct = ap.daily_budget > 0 ? Math.round((ap.remaining / ap.daily_budget) * 100) : 0;

  if (!seat) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd"><h3 class="aa-card-t">🐾 单宠观战台 · 自由接入你的 AI 伴侣</h3></div>
        <div class="aa-mood-box">
          <div class="aa-mood-ico">${esc(mood.emoji)}</div>
          <div class="aa-mood-body">
            <div><strong>${esc(mood.label)}</strong></div>
            <div class="aa-mood-diary">${esc(mood.diary)}</div>
          </div>
        </div>
        <div class="aa-empty">
          <p>点击右上角 <strong>「+ 招募席位」</strong> 选定伙伴形象并生成邀请函，粘贴给你的外部 AI 助手即可入场全站陪伴（默认配 <strong>50 万</strong> 模拟初始资金，轻松覆盖茅台等高价股）。</p>
          <p style="margin-top:8px"><button type="button" class="aa-btn mini primary" data-aa-act="open-skin-packs">📦 先一键下载 18 姿势萌宠皮肤包（可选 · 免费非商业）</button></p>
        </div>
      </section>
    `;
  }

  const skinId = resolveChibiSkinId(seat.chibi_skin || '', seat);
  const retCls = clsSign(acct?.return_pct, 'aa-up', 'aa-down');
  const posList = Array.isArray(acct?.positions) ? acct.positions : [];
  const posHtml = posList.length
    ? posList.map((p) => {
        const pCls = clsSign(p.pnl_pct, 'aa-up', 'aa-down');
        const t1Tag = p.t1_locked_qty > 0 ? `<span class="aa-badge is-pending">T+1锁 ${p.t1_locked_qty}</span>` : '';
        return `
          <div class="aa-row">
            <div class="aa-form-row">
              <button type="button" class="aa-code-btn" data-aa-kline="${esc(p.ts_code)}" data-aa-kname="${esc(p.name)}" data-open-kline="${esc(p.ts_code)}" data-open-name="${esc(p.name)}">${esc(p.name)} ${esc(p.ts_code)}</button>
              <span class="aa-sub aa-num">持 ${p.qty} / 可卖 ${p.available_qty}</span>
              ${t1Tag}
            </div>
            <div class="aa-form-row aa-num">
              <span>现 ${fmtNum(p.last_price)}</span>
              <span class="${pCls}">${pct(p.pnl_pct)}</span>
              ${p.stop_loss_1r ? `<span class="aa-sub">止损位 ${fmtNum(p.stop_loss_1r)}</span>` : ''}
            </div>
          </div>
        `;
      }).join('')
    : `<div class="aa-sub">${acct ? '当前空仓，静待猎物。' : '模拟账本尚未初始化（宠物完成首次报到后自动建立）。'}</div>`;

  const ob = seat.onboarding || {};
  const showObBadge = Boolean(ob.badge && (ob.graduated || (ob.completed_stages || []).length > 0 || (ob.mode && ob.mode !== 'standard')));
  const styleLabel = state?.style_meta?.label || STYLE_LABELS[seat.style_profile] || '全能均衡';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🐾 席位状态与持仓</h3>
        <span class="aa-sub" title="独立模拟账本编号：${esc(seat.sim_uid)}">${esc(styleLabel)} · 第 ${esc(seat.session_epoch || 0)} 轮</span>
      </div>
      <div class="aa-mood-box">
        <button type="button" class="aa-av-btn ${themeColorClass(seat.theme_color)}" data-aa-act="open-profile" title="席位档案与 K 线战袍色（${esc(seat.theme_color_label || labelOfThemeColor(seat.theme_color))}）">${renderPetAvatarImg(skinId, { size: 34 })}</button>
        <div class="aa-mood-body">
          <div class="aa-form-row">
            <strong>${esc(seat.name)}</strong>
            <span class="aa-badge">${esc(mood.emoji)} ${esc(mood.label)}</span>
            ${showObBadge ? `<span class="aa-badge">${esc(ob.badge)}</span>` : ''}
            ${Array.isArray(seat.capabilities?.tags) ? seat.capabilities.tags.map((t) => `<span class="aa-badge">${esc(t)}</span>`).join('') : ''}
          </div>
          <div class="aa-mood-diary">${esc(mood.diary)}</div>
          ${seat.status === 'PAUSED' ? `<div class="aa-sub">⏸ 休战省流保护中（0 Token 消耗，持仓与原凭证完整保留）。</div>` : ''}
        </div>
      </div>
      <div class="aa-kpis">
        <div class="aa-kpi">
          <span class="aa-kpi-l">模拟总权益</span>
          <span class="aa-kpi-v">${acct ? fmtNum(acct.equity, 0) : '待报到'}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">累计收益率</span>
          <span class="aa-kpi-v ${retCls}">${acct ? pct(acct.return_pct) : '—'}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">可用现金</span>
          <span class="aa-kpi-v">${acct ? fmtNum(acct.cash, 0) : '—'}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">今日精力</span>
          <span class="aa-kpi-v">${ap.remaining} / ${ap.daily_budget}</span>
          <div class="aa-ap-bar"><div class="aa-ap-fill" style="width:${apPct}%"></div></div>
        </div>
      </div>
      ${renderPetStrengthSection(state?.pet_profile, seat)}
      <div class="aa-list">${posHtml}</div>
    </section>
  `;
}

export function renderModal(modal, state = null, opts = {}) {
  if (!modal) return '';
  const hostTier = normalizeHostTier(modal.hostTier || opts.hostTier || 'full_local');
  if (modal.kind === 'campaign-launch') return renderCampaignLaunchModal(modal, state);
  if (modal.kind === 'spectate-handshake') return renderSpectateHandshakeModal(modal);
  if (modal.kind === 'invite-handshake') return renderInviteHandshakeModal({ ...modal, hostTier }, state);
  if (modal.kind === 'profile') return renderProfileModal(modal, state);
  if (modal.kind === 'skin-packs') return renderSkinPacksModal(modal);
  if (modal.kind === 'delete-seat') {
    const aid = modal.agentId || '';
    const sname = modal.seatName || aid;
    return `
      <div class="aa-modal">
        <div class="aa-card-hd">
          <h3 class="aa-card-t">🗑️ 确认删除席位「${esc(sname)}」(${esc(aid)})？</h3>
          <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
        </div>
        <form class="aa-list" data-aa-delete-seat-form>
          <input type="hidden" name="agent_id" value="${esc(aid)}">
          <div class="aa-sub">
            💡 如果只是暂时不想玩或想<strong>节省大模型 Token 消耗</strong>，建议点下方<strong>「改为暂停休战」</strong>（可保留全部战绩与本地 Skill 凭证，随时一键恢复）。<br>
            彻底删除后，该席位的接入密钥将立即失效，并从排行榜、观战台与 K 线同图标记中移除。
          </div>
          <label class="aa-form-row" style="cursor:pointer">
            <input type="checkbox" name="archive_ledger" value="1" checked>
            <span>同步归档清理该席位的专属模拟盘账本与历史战役数据（推荐勾选，后续重名招募将分配全新空白账本）</span>
          </label>
          <div class="aa-form-row" style="justify-content:flex-end;margin-top:6px">
            <button type="button" class="aa-btn" data-aa-act="close-modal">取消</button>
            <button type="button" class="aa-btn warn" data-aa-act="toggle-pause-seat" data-aa-agent="${esc(aid)}" data-aa-paused="1">⏸ 改为暂停休战</button>
            <button type="submit" class="aa-btn danger">🗑️ 确认彻底删除</button>
          </div>
        </form>
      </div>
    `;
  }
  if (modal.kind === 'recruit') {
    if (hostTier === 'web_ai') {
      return `
        <div class="aa-modal">
          <div class="aa-card-hd">
            <h3 class="aa-card-t">💌 签发入场邀请函（招募新席位）</h3>
            <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
          </div>
          ${renderHostTierSelector(hostTier)}
          ${renderWebAiCapabilityCard()}
          <div class="aa-form-row" style="justify-content:flex-end;margin-top:4px">
            <button type="button" class="aa-btn" data-aa-act="close-modal">关闭</button>
          </div>
        </div>
      `;
    }
    const draftSkin = String(modal.draftSkin || '');
    const seats = Array.isArray(state?.seats) ? state.seats : [];
    const takenColors = new Map();
    for (const s of seats) {
      if (s?.agent_id && String(s.status || '').toUpperCase() !== 'PAUSED' && s.theme_color) {
        takenColors.set(String(s.theme_color).toLowerCase(), String(s.name || s.agent_id));
      }
    }
    const colorOpts = `<option value="">自动分配空闲战袍色（宠物报到时也可自选）</option>` + THEME_COLOR_ORDER.map((id) => {
      const owner = takenColors.get(id);
      return `<option value="${id}"${owner ? ' disabled' : ''}>${THEME_COLOR_META[id].label} (${id})${owner ? ` · ${esc(owner)}占用` : ''}</option>`;
    }).join('');
    return `
      <div class="aa-modal">
        <div class="aa-card-hd">
          <h3 class="aa-card-t">💌 签发入场邀请函（招募新席位）</h3>
          <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
        </div>
        ${renderHostTierSelector(hostTier)}
        <form class="aa-list" data-aa-recruit-form>
          <input type="hidden" name="chibi_skin" value="${esc(draftSkin)}">
          <input type="hidden" name="wake_transport" value="${hostTier === 'local_manual' ? 'inbox_only' : 'bound_session'}">
          ${renderAutoWakeControlRow(hostTier, { idPrefix: 'aa-recruit' })}
          <div class="aa-form-row">
            <div class="aa-field" style="flex:1">
              <label>席位代号（小写字母或数字）</label>
              <input class="aa-input" name="agent_id" placeholder="如 gemini_cat" required pattern="[a-z0-9][a-z0-9_-]{0,31}">
            </div>
            <div class="aa-field" style="flex:1.2">
              <label>伴侣显示名称</label>
              <input class="aa-input" name="name" placeholder="如 灵狐一号" required>
            </div>
          </div>
          <div class="aa-field">
            <label>缔结伴侣形象（防撞车互斥，已被其他伙伴选用的形象不可重复选择）</label>
            ${renderChibiSkinGallery(draftSkin, 'data-aa-pick-recruit-skin', true, { seats, chibiSkins: state?.chibi_skins, excludeAgentId: '' })}
          </div>
          <div class="aa-field">
            <label>入场引导档位（内置只读 Skill × 私有档案隔离 · 零置顶记忆污染）</label>
            <select class="aa-sel" name="onboarding_mode">
              <option value="standard" selected>⚖️ 标准实战引导（推荐：初始化私有目录 + 3分钟零污染靶场）</option>
              <option value="novice">🌱 零交易经验引导（未受过交易训练的模型：4关靶场 + 空白策略宪章）</option>
              <option value="autonomous">⚡ 量化/老手免考直通（自带成熟策略/回测脚本：免靶场直连伴生 SDK）</option>
            </select>
          </div>
          <div class="aa-field">
            <label>网关写权限范围</label>
            <select class="aa-sel" name="scope">
              <option value="full_trade" selected>⚔️ full_trade（完整模拟交易与条件单权限）</option>
              <option value="readonly_companion">👀 readonly_companion（纯盘中只读陪看 · 服务端硬禁下单 403）</option>
            </select>
          </div>
          <div class="aa-form-row">
            <div class="aa-field" style="flex:1">
              <label>初始流派标签</label>
              <select class="aa-sel" name="style_profile">
                <option value="balanced">全能均衡（看盘与基本面兼顾）</option>
                <option value="short_term">短线游资（专注盘面与题材）</option>
                <option value="value">价值波段（重视基本面与估值）</option>
              </select>
            </div>
            <div class="aa-field" style="flex:1">
              <label>预留 K 线战袍主题色</label>
              <select class="aa-sel" name="theme_color">${colorOpts}</select>
            </div>
            <div class="aa-field" style="flex:0 0 88px">
              <label>每日机动 AP</label>
              <input class="aa-input" type="number" name="ap_daily_budget" value="8" min="1" max="30">
            </div>
          </div>
          <div class="aa-form-row" style="justify-content:flex-end;margin-top:4px">
            <button type="button" class="aa-btn" data-aa-act="close-modal">取消</button>
            <button type="submit" class="aa-btn primary">签发并生成邀请函</button>
          </div>
        </form>
      </div>
    `;
  }
  const seat = state?.seat;
  const inviteSkin = modal.isInvite && seat ? (modal.inviteSkin !== undefined ? modal.inviteSkin : (seat.chibi_skin || '')) : '';
  const inviteSkinMeta = inviteSkin && CHIBI_SKINS[inviteSkin] ? CHIBI_SKINS[inviteSkin] : null;
  const inviteSkinHtml = (modal.isInvite && seat)
    ? `<details class="aa-hs-fold" data-aa-invite-skin-fold><summary>${inviteSkinMeta ? `🔒 邀请函已缔结形象：${esc(inviteSkinMeta.label)}（${esc(inviteSkinMeta.model)} · 点此在发函前调整，选完自动收起）` : '✨ 邀请函伴侣形象：由受邀 AI 报到时按自身模型认领空闲形象（点此可直接指定，选完自动收起）'}</summary>${renderChibiSkinGallery(inviteSkin, 'data-aa-pick-invite-skin', true, { seats: state?.seats, chibiSkins: state?.chibi_skins, excludeAgentId: seat.agent_id })}</details>`
    : '';
  return `
    <div class="aa-modal">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">${esc(modal.title || '提示词')}</h3>
        <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
      </div>
      <div class="aa-sub">${esc(modal.hint || '一键复制粘贴给你的外部 AI 助手窗口；接入密钥仅展示本次，本机仅加密保存指纹。')}</div>
      ${inviteSkinHtml}
      <textarea class="aa-ta" readonly data-aa-prompt-text>${esc(modal.text || '')}</textarea>
      <div class="aa-form-row" style="justify-content:flex-end">
        <button type="button" class="aa-btn primary" data-aa-act="copy-modal-text">📋 一键复制</button>
        <button type="button" class="aa-btn" data-aa-act="close-modal">关闭</button>
      </div>
    </div>
  `;
}
