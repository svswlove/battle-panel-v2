// app/plugins/agent_arena/frontend/pet_view.js · 顶部控制栏、席位招募/续命弹窗与灵魂③（情绪+1张锦囊）
import { esc, fmtNum, pct, clsSign } from '/web/shared/format.js';
import { renderCampaignLaunchModal } from './campaign_view.js?v=0.3.1';

const STATUS_META = {
  ONLINE: { text: '🟢 已上线就位', cls: 'is-online' },
  PENDING_CHECKIN: { text: '⏳ 等待报到（自动检测中）', cls: 'is-pending' },
  SLEEPING: { text: '💤 今日精力耗尽', cls: 'is-sleeping' },
  PAUSED: { text: '⏸ 已暂停作废', cls: 'is-paused' },
};

const STYLE_LABELS = {
  balanced: '全能均衡',
  short_term: '短线游资',
  value: '价值波段',
};

export function renderTopbar(state) {
  const seats = Array.isArray(state?.seats) ? state.seats : [];
  const activeId = state?.active_agent_id || '';
  const seat = state?.seat || null;
  const st = STATUS_META[seat?.status] || { text: '⚪ 暂无席位', cls: '' };
  const opts = seats.length
    ? seats.map((s) => `<option value="${esc(s.agent_id)}"${s.agent_id === activeId ? ' selected' : ''}>${esc(s.name)} (${esc(s.agent_id)})</option>`).join('')
    : '<option value="">尚未招募席位</option>';
  return `
    <header class="aa-topbar">
      <div class="aa-topbar-l">
        <h2 class="aa-title">🐾 Agent 竞技场</h2>
        <select class="aa-sel" data-aa-seat-sel aria-label="切换席位">${opts}</select>
        <span class="aa-badge ${st.cls}">${esc(st.text)}</span>
        ${seat ? `<span class="aa-badge">第 ${esc(seat.session_epoch)} 轮会话 · ${esc(STYLE_LABELS[seat.style_profile] || '均衡流派')}</span>` : ''}
      </div>
      <div class="aa-topbar-r">
        <button type="button" class="aa-btn primary" data-aa-act="open-recruit">➕ 招募新席位</button>
        ${seat ? `<button type="button" class="aa-btn" data-aa-act="open-campaign-launch">🕰️ 发起战役</button>` : ''}
        ${seat ? `<button type="button" class="aa-btn" data-aa-act="copy-resume">🔄 复制续命提示词</button>` : ''}
        ${seat ? `<button type="button" class="aa-btn warn" data-aa-act="rotate-token">🔑 重发接入密钥</button>` : ''}
        ${seat ? `<button type="button" class="aa-btn danger" data-aa-act="revoke-token">作废</button>` : ''}
        <button type="button" class="aa-btn" data-aa-act="toggle-ghost">👻 静默隐身</button>
        <button type="button" class="aa-btn" data-aa-act="refresh">↻ 刷新</button>
      </div>
    </header>
  `;
}

export function renderPetSoulCard(state) {
  const seat = state?.seat;
  const mood = state?.mood || { emoji: '🐾', label: '待招募', diary: '点击上方「招募新席位」迎入外部 Agent。' };
  const acct = state?.account || null;
  const lf = state?.lifeline || { daily_limit: 1, used_today: false, remaining: 1 };
  const ap = seat?.ap || { daily_budget: 8, used_today: 0, remaining: 8 };
  const apPct = ap.daily_budget > 0 ? Math.round((ap.remaining / ap.daily_budget) * 100) : 0;

  if (!seat) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd"><h3 class="aa-card-t">🐾 单宠观战台 · 自由接入你的 AI 宠物</h3></div>
        <div class="aa-mood-box">
          <div class="aa-mood-ico">${esc(mood.emoji)}</div>
          <div class="aa-mood-body">
            <div><strong>${esc(mood.label)}</strong></div>
            <div class="aa-mood-diary">${esc(mood.diary)}</div>
          </div>
        </div>
        <div class="aa-empty">
          <p>点击右上角 <strong>「➕ 招募新席位」</strong> 自动创建独立模拟账本与接入密钥，一键复制招宠邀请函给你的外部 AI 助手即可入场。</p>
        </div>
      </section>
    `;
  }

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

  const lfDisabled = lf.used_today ? 'disabled' : '';
  const lfUsedMsg = lf.used_today && lf.last_used?.payload?.message ? `今日已用：${lf.last_used.payload.message}` : '';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🎭 灵魂③ · 情绪与 1 张师父锦囊</h3>
        <span class="aa-sub" title="独立模拟账本编号：${esc(seat.sim_uid)}">独立模拟账本</span>
      </div>
      <div class="aa-mood-box">
        <div class="aa-mood-ico">${esc(mood.emoji)}</div>
        <div class="aa-mood-body">
          <div class="aa-form-row">
            <strong>${esc(seat.name)}</strong>
            <span class="aa-badge">${esc(mood.label)}</span>
            ${state?.style_meta ? `<span class="aa-badge" title="${esc(state.style_meta.summary || '')}">${esc(state.style_meta.label)} · 单票≤${esc(state.style_meta.max_single_position_pct)}%</span>` : ''}
            <span class="aa-sub" title="本机 MCP 接口端口">本机接口 :${esc(state?.mcp_port || 8819)}</span>
          </div>
          <div class="aa-mood-diary">${esc(mood.diary)}</div>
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
      <div class="aa-list">${posHtml}</div>
      <div class="aa-card-hd" style="margin-top:4px">
        <span class="aa-sub"><strong>🧧 每日 1 张师父锦囊</strong>（余 ${lf.remaining}/${lf.daily_limit}）</span>
        ${lfUsedMsg ? `<span class="aa-sub">${esc(lfUsedMsg)}</span>` : ''}
      </div>
      <form class="aa-form-row" data-aa-lifeline-form>
        <select class="aa-sel" name="lifeline_type" ${lfDisabled} aria-label="锦囊类型">
          <option value="block_hint">🛑 拦单风控提示</option>
          <option value="clue_drop">💡 塞一条观察线索</option>
        </select>
        <input class="aa-input" name="ts_code" placeholder="标的(可选如000001.SZ)" style="flex:0 1 135px" ${lfDisabled}>
        <input class="aa-input" name="message" placeholder="给宠物的一句轻量干预锦囊…" required ${lfDisabled}>
        <button type="submit" class="aa-btn warn" ${lfDisabled}>${lf.used_today ? '今日已用' : '发锦囊'}</button>
      </form>
    </section>
  `;
}

export function renderModal(modal) {
  if (!modal) return '';
  if (modal.kind === 'campaign-launch') return renderCampaignLaunchModal(modal);
  if (modal.kind === 'recruit') {
    return `
      <div class="aa-modal">
        <div class="aa-card-hd">
          <h3 class="aa-card-t">➕ 招募新席位（一键生成邀请函）</h3>
          <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
        </div>
        <form class="aa-list" data-aa-recruit-form>
          <div class="aa-field">
            <label>席位代号（小写字母或数字）</label>
            <input class="aa-input" name="agent_id" placeholder="如 alpha_cat" required pattern="[a-z0-9][a-z0-9_-]{0,31}">
          </div>
          <div class="aa-field">
            <label>宠物显示名称</label>
            <input class="aa-input" name="name" placeholder="如 狙击游资猫" required>
          </div>
          <div class="aa-form-row">
            <div class="aa-field" style="flex:1">
              <label>初始流派标签（不限制数据与策略演化）</label>
              <select class="aa-sel" name="style_profile">
                <option value="balanced">全能均衡（看盘与基本面兼顾）</option>
                <option value="short_term">短线游资（专注盘面与题材）</option>
                <option value="value">价值波段（重视基本面与估值）</option>
              </select>
            </div>
            <div class="aa-field" style="flex:0 0 110px">
              <label>每日唤醒次数</label>
              <input class="aa-input" type="number" name="ap_daily_budget" value="8" min="1" max="30">
            </div>
          </div>
          <div class="aa-form-row" style="justify-content:flex-end;margin-top:6px">
            <button type="button" class="aa-btn" data-aa-act="close-modal">取消</button>
            <button type="submit" class="aa-btn primary">创建并生成邀请函</button>
          </div>
        </form>
      </div>
    `;
  }
  return `
    <div class="aa-modal">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">${esc(modal.title || '提示词')}</h3>
        <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
      </div>
      <div class="aa-sub">${esc(modal.hint || '一键复制粘贴给你的外部 AI 助手窗口；接入密钥仅展示本次，本机仅加密保存指纹。')}</div>
      <textarea class="aa-ta" readonly data-aa-prompt-text>${esc(modal.text || '')}</textarea>
      <div class="aa-form-row" style="justify-content:flex-end">
        <button type="button" class="aa-btn primary" data-aa-act="copy-modal-text">📋 一键复制</button>
        <button type="button" class="aa-btn" data-aa-act="close-modal">关闭</button>
      </div>
    </div>
  `;
}
