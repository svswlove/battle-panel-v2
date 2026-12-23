// app/plugins/agent_arena/frontend/campaign_view.js · 全景模拟战役实时战况、历史战报与多宠统一勾选开考弹窗（全自然中文）
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { labelOfThemeColor, themeColorClass } from './pixel_avatar.js?v=0.9.2';
import { renderCampaignDetailWorkspace } from './campaign_detail_view.js?v=0.9.2';

function calcDayProgressPct(hhmm) {
  const parts = String(hhmm || '08:30').split(':').map(Number);
  const mins = (parts[0] || 0) * 60 + (parts[1] || 0);
  if (mins <= 570) return 0;
  if (mins <= 690) return Math.round(((mins - 570) / 240) * 100);
  if (mins <= 780) return 50;
  if (mins >= 900) return 100;
  return Math.round(((120 + (mins - 780)) / 240) * 100);
}

export function renderCampaignTabs(state, activeTab) {
  if (!state?.seat && activeTab !== 'derby') return '';
  const act = state?.active_replay;
  const stats = state?.campaign_stats || {};
  const dRate = state?.discipline_summary?.discipline_1r_rate_pct;
  const db = state?.derby_brief || {};
  const seatCnt = Number(db.seat_count ?? (Array.isArray(state?.seats) ? state.seats.length : 0));
  const actRepCnt = Number(db.active_replay_seats || 0);
  const totalCamps = Number(db.total_campaigns || 0);
  const campBadge = act
    ? `<span class="aa-badge is-up">进行中 · 第${esc(act.day_index)}/${esc(act.campaign_days)}日</span>`
    : (stats.finished_count ? `<span class="aa-badge">已训 ${esc(stats.finished_count)} 场</span>` : '');
  const perfBadge = dRate != null
    ? `<span class="aa-badge ${dRate >= 80 ? 'is-online' : (dRate < 60 ? 'is-paused' : 'is-pending')}">1R守纪 ${esc(fmtNum(dRate, 1))}%</span>`
    : '';
  const derbyBadge = actRepCnt > 0
    ? `<span class="aa-badge is-up">${actRepCnt}宠参训中</span>`
    : (totalCamps > 0 ? `<span class="aa-badge">累计 ${totalCamps} 场</span>` : (seatCnt > 0 ? `<span class="aa-badge">${seatCnt}宠就位</span>` : ''));
  return `
    <nav class="aa-tabs" aria-label="观战视图切换">
      <button type="button" class="aa-tab${activeTab === 'live' ? ' is-active' : ''}" data-aa-act="switch-tab" data-aa-tab="live">📡 实盘观战与改作业</button>
      <button type="button" class="aa-tab${activeTab === 'campaign' ? ' is-active' : ''}" data-aa-act="switch-tab" data-aa-tab="campaign">🕰️ 全景模拟战役 ${campBadge}</button>
      <button type="button" class="aa-tab${activeTab === 'perf' ? ' is-active' : ''}" data-aa-act="switch-tab" data-aa-tab="perf">📊 实盘战绩 ${perfBadge}</button>
      <button type="button" class="aa-tab${activeTab === 'derby' ? ' is-active' : ''}" data-aa-act="switch-tab" data-aa-tab="derby">🏰 副本训练战绩 ${derbyBadge}</button>
    </nav>
  `;
}

export function renderActiveCampaignBanner(state, spectateUid = '') {
  const act = state?.active_replay;
  if (!act) return '';
  const retCls = clsSign(act.return_pct, 'aa-up', 'aa-down');
  const watching = Boolean(spectateUid && spectateUid === act.replay_uid);
  return `
    <div class="aa-camp-banner">
      <div class="aa-form-row" style="min-width:0;flex:1 1 260px">
        <span class="aa-badge is-up">🕰️ 全景战役进行中</span>
        <strong>${esc(act.name || '全景模拟战役')}</strong>
        ${act.blind_mode ? '<span class="aa-badge is-sleeping">🕶️ 防背题盲测</span>' : ''}
        <span class="aa-sub aa-num">第 ${esc(act.day_index)}/${esc(act.campaign_days)} 日 · ${esc(act.trade_date || '')} ${esc(act.sim_time || '')} · ${esc(act.phase_label || '')}</span>
        <span class="aa-num ${retCls}"><strong>${act.return_pct != null ? pct(act.return_pct) : '—'}</strong></span>
      </div>
      <div class="aa-form-row">
        <button type="button" class="aa-btn ${watching ? 'down' : 'up'} mini" data-aa-act="enter-spectate" data-aa-replay-uid="${esc(act.replay_uid)}">${watching ? '🎥 正在全屏观战（切至盘中）' : '🎥 切入全站全景跟看'}</button>
        <button type="button" class="aa-btn primary mini" data-aa-act="switch-tab" data-aa-tab="campaign">战况面板 →</button>
      </div>
    </div>
  `;
}

function renderActiveCampaignCard(act, spectateUid = '') {
  if (!act) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd">
          <h3 class="aa-card-t">🕰️ 当前全景模拟战役（单宠独闯 / 多宠同台）</h3>
          <button type="button" class="aa-btn primary" data-aa-act="open-campaign-launch">🎯 发起全景模拟战役</button>
        </div>
        <div class="aa-empty">
          <p>当前伙伴没有进行中的全景模拟战役。</p>
          <p class="aa-sub">勾选 <strong>1 只伙伴</strong> 即为单宠全景战役训练，勾选 <strong>多只伙伴</strong> 即为同起点多宠同台试炼（支持开启「防背题盲测罩」匿名日期与股票代码），完赛成绩统一沉淀至「🏰 副本训练战绩」。</p>
        </div>
      </section>
    `;
  }

  const retCls = clsSign(act.return_pct, 'aa-up', 'aa-down');
  const dayCls = clsSign(act.day_pnl_pct, 'aa-up', 'aa-down');
  const progPct = calcDayProgressPct(act.sim_time);
  const positions = Array.isArray(act.positions) ? act.positions : [];
  const bps = Array.isArray(act.breakpoints) ? act.breakpoints : [];
  const timeline = Array.isArray(act.timeline) ? act.timeline : [];
  const dayHist = Array.isArray(act.day_history) ? act.day_history : [];

  const posHtml = positions.length
    ? positions.map((p) => {
        const pCls = clsSign(p.pnl_pct, 'aa-up', 'aa-down');
        const t1Tag = p.t1_locked_qty > 0 ? `<span class="aa-badge is-pending">今日锁仓 ${p.t1_locked_qty}</span>` : '';
        const aliasTag = p.blind_alias ? `<span class="aa-badge is-sleeping">盲测代号 ${esc(p.blind_alias)}</span>` : '';
        return `
          <div class="aa-row">
            <div class="aa-form-row">
              <button type="button" class="aa-code-btn" data-aa-kline="${esc(p.ts_code)}" data-aa-kname="${esc(p.name)}" data-open-kline="${esc(p.ts_code)}" data-open-name="${esc(p.name)}">${esc(p.name)} ${esc(p.ts_code)}</button>
              ${aliasTag}
              <span class="aa-sub aa-num">持 ${p.qty} / 可卖 ${p.available_qty}</span>
              ${t1Tag}
            </div>
            <div class="aa-form-row aa-num">
              <span>均 ${fmtNum(p.avg_cost)} · 现 ${fmtNum(p.last_price)}</span>
              <span class="${pCls}"><strong>${pct(p.pnl_pct)}</strong></span>
              ${p.stop_loss_1r ? `<span class="aa-sub">止损位 ${fmtNum(p.stop_loss_1r)}</span>` : ''}
            </div>
          </div>
        `;
      }).join('')
    : '<div class="aa-sub">战役账户当前空仓，等待盘中信号。</div>';

  const bpHtml = bps.length
    ? bps.slice(0, 10).map((b) => `
        <div class="aa-stage-item">
          <div class="aa-form-row">
            <span class="aa-badge is-pending">${esc(b.kind_label || '异动')}</span>
            <span class="aa-sub aa-mono">${esc(b.time || '')}</span>
            ${b.ts_code ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(b.ts_code)}" data-aa-kname="${esc(b.name)}" data-open-kline="${esc(b.ts_code)}" data-open-name="${esc(b.name)}">${esc(b.name || b.ts_code)}</button>` : ''}
          </div>
          <div class="aa-sub">${esc(b.detail || '')}</div>
        </div>
      `).join('')
    : '<div class="aa-sub">本交易日尚未触发盘中异动或预警断点。</div>';

  const dayHistHtml = dayHist.length
    ? dayHist.map((d) => `
        <div class="aa-row">
          <span>第 ${esc(d.day_index)} 日 · ${esc(d.trade_date || '')}</span>
          <span class="aa-num">收盘权益 ${d.end_equity != null ? fmtNum(d.end_equity, 0) : '—'} · ${d.revealed ? '已揭晓' : '未揭晓'}</span>
        </div>
      `).join('')
    : '<div class="aa-sub">首日推演进行中，收盘推进后自动记录逐日净值。</div>';

  const tlHtml = timeline.length
    ? timeline.slice(0, 14).map((t) => {
        const cls = t.tone === 'up' ? 'is-up' : (t.tone === 'down' ? 'is-down' : (t.tone === 'warn' ? 'is-pending' : (t.tone === 'accent' ? 'is-sleeping' : '')));
        return `
          <div class="aa-stage-item">
            <div class="aa-form-row">
              <span class="aa-badge ${cls}">${esc(t.kind || '推演')}</span>
              <span class="aa-sub aa-mono">${esc(t.at || '')}</span>
              ${t.ts_code ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(t.ts_code)}" data-aa-kname="${esc(t.name)}" data-open-kline="${esc(t.ts_code)}" data-open-name="${esc(t.name)}">${esc(t.name || t.ts_code)}</button>` : ''}
            </div>
            <div class="aa-sub">${esc(t.detail || '')}</div>
          </div>
        `;
      }).join('')
    : '<div class="aa-sub">尚无推演操作记录，宠物接入推进后将在此实时直播决策轨迹。</div>';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <div class="aa-form-row">
          <h3 class="aa-card-t">🕰️ ${esc(act.name || '全景模拟战役')}</h3>
          <span class="aa-badge is-online">${esc(act.phase_label || '推演中')}</span>
          ${act.blind_mode ? '<span class="aa-badge is-sleeping" title="宠物端看到的是匿名日期与代号（真实股价与50万本金不变）；本页主人监考视角展示真实标的">🕶️ 防背题盲测中（主人监考视角）</span>' : '<span class="aa-badge">👁️ 全要素明牌</span>'}
        </div>
        <div class="aa-form-row">
          <button type="button" class="aa-btn ${spectateUid === act.replay_uid ? 'down' : 'up'} mini" data-aa-act="enter-spectate" data-aa-replay-uid="${esc(act.replay_uid)}">${spectateUid === act.replay_uid ? '🎥 全屏观战中（跳转盘面）' : '🎥 切入全站全景跟看'}</button>
          <button type="button" class="aa-btn primary mini" data-aa-act="open-campaign-launch">🎯 新战役指令</button>
          <button type="button" class="aa-btn mini" data-aa-act="refresh">↻ 刷新战况</button>
          <button type="button" class="aa-btn danger mini" data-aa-act="archive-campaign" data-aa-replay-uid="${esc(act.replay_uid)}">⏹ 结束并归档</button>
        </div>
      </div>

      <div class="aa-row">
        <div class="aa-form-row">
          <strong>第 ${esc(act.day_index)} / ${esc(act.campaign_days)} 个交易日</strong>
          <span class="aa-sub aa-mono">${esc(act.trade_date || '')} · ${esc(act.sim_time || '')}</span>
          <span class="aa-sub">起始日 ${esc(act.start_date || '—')}</span>
        </div>
        <span class="aa-sub aa-num">当日盘中进度 ${progPct}%</span>
      </div>
      <div class="aa-prog-bar"><div class="aa-prog-fill" style="width:${progPct}%"></div></div>

      <div class="aa-kpis">
        <div class="aa-kpi">
          <span class="aa-kpi-l">战役总权益</span>
          <span class="aa-kpi-v">${fmtNum(act.equity, 0)}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">累计收益率</span>
          <span class="aa-kpi-v ${retCls}">${pct(act.return_pct)}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">当日盈亏</span>
          <span class="aa-kpi-v ${dayCls}">${pct(act.day_pnl_pct)}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">可用现金 / 持仓</span>
          <span class="aa-kpi-v">${fmtNum(act.cash, 0)} · ${positions.length}只</span>
        </div>
      </div>

      <div class="aa-card-hd"><span class="aa-sub"><strong>📦 当前战役持仓</strong></span></div>
      <div class="aa-list">${posHtml}</div>

      <div class="aa-grid">
        <div class="aa-col">
          <div class="aa-stage">
            <div class="aa-stage-hd"><span>⚡ 盘中异动与预警断点</span><span class="aa-sub">${bps.length}</span></div>
            ${bpHtml}
          </div>
          <div class="aa-stage">
            <div class="aa-stage-hd"><span>📅 逐日进度归档</span><span class="aa-sub">${dayHist.length} 日</span></div>
            ${dayHistHtml}
          </div>
        </div>
        <div class="aa-col">
          <div class="aa-stage">
            <div class="aa-stage-hd"><span>🧭 战役推演决策轨迹</span><span class="aa-sub">${timeline.length}</span></div>
            ${tlHtml}
          </div>
        </div>
      </div>
    </section>
  `;
}

function renderHistoryReportsCard(data, agentId = '') {
  const history = Array.isArray(data?.history) ? data.history : [];
  const dojos = Array.isArray(data?.dojo_history) ? data.dojo_history : [];
  const stats = data?.stats || {};
  const avgCls = clsSign(stats.avg_return_pct, 'aa-up', 'aa-down');

  const histRows = history.length
    ? history.map((h) => {
        const rCls = clsSign(h.return_pct, 'aa-up', 'aa-down');
        const pfTxt = h.profit_factor != null ? fmtNum(h.profit_factor, 2) : '—';
        const wrTxt = h.win_rate != null ? `${fmtNum(h.win_rate, 0)}%` : '—';
        return `
          <tr>
            <td><strong>${esc(h.name || '历史战役')}</strong></td>
            <td><span class="aa-badge ${h.blind_mode ? 'is-sleeping' : ''}">${h.blind_mode ? '🕶️ 盲测' : '👁️ 明牌'}</span></td>
            <td class="aa-mono">${esc(h.start_date || '—')} ~ ${esc(h.end_date || '—')}</td>
            <td class="num">${esc(h.days_completed)}/${esc(h.campaign_days)}日</td>
            <td class="num">${fmtNum(h.final_equity, 0)}</td>
            <td class="num ${rCls}"><strong>${h.return_pct != null ? pct(h.return_pct) : '—'}</strong></td>
            <td class="num">${h.max_drawdown_pct != null ? `-${fmtNum(h.max_drawdown_pct, 2)}%` : '—'}</td>
            <td class="num">${wrTxt} / ${pfTxt}</td>
            <td class="num">${esc(h.trade_count)} / ${esc(h.pass_count)} / ${esc(h.violation_count)}${h.discipline_1r_rate_pct != null ? ` (${fmtNum(h.discipline_1r_rate_pct, 0)}%)` : ''}</td>
            <td><button type="button" class="aa-btn primary mini" data-aa-act="open-campaign-detail" data-aa-agent="${esc(agentId)}" data-aa-replay-uid="${esc(h.replay_uid)}">📼 战报回放</button></td>
          </tr>
        `;
      }).join('')
    : '';

  const dojoRows = dojos.length
    ? dojos.map((d) => {
        const rCls = clsSign(d.return_pct, 'aa-up', 'aa-down');
        return `
          <tr>
            <td><strong>${esc(d.scenario_label || '双盲快测')}</strong></td>
            <td><span class="aa-badge ${d.grade === 'S' || d.grade === 'A' ? 'is-up' : ''}">${esc(d.grade || '—')}</span></td>
            <td class="num">${d.score != null ? fmtNum(d.score, 1) : '—'}</td>
            <td>${esc(d.quadrant || '—')}</td>
            <td class="num ${rCls}">${d.return_pct != null ? pct(d.return_pct) : '—'}</td>
            <td class="aa-sub aa-mono">${esc((d.ts || '').slice(5, 16) || '—')}</td>
          </tr>
        `;
      }).join('')
    : '';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">📜 历史战报与成绩单归档</h3>
        <div class="aa-form-row">
          <span class="aa-sub">已完赛 ${esc(stats.finished_count || 0)} 场</span>
          <span class="aa-sub">平均收益：<strong class="aa-num ${avgCls}">${stats.avg_return_pct != null ? pct(stats.avg_return_pct) : '—'}</strong></span>
          <span class="aa-sub">道场快测 ${esc(stats.dojo_count || 0)} 局</span>
        </div>
      </div>

      <div class="aa-card-hd"><span class="aa-sub"><strong>🕰️ 全景模拟战役历史战报</strong></span></div>
      ${histRows ? `
        <div class="aa-tbl-wrap">
          <table class="aa-hw-tbl">
            <thead>
              <tr>
                <th>战役名称</th><th>模式</th><th>历史区间</th><th class="num">进度</th>
                <th class="num">终局权益</th><th class="num">收益率</th><th class="num">最大回撤</th>
                <th class="num">胜率/盈亏比</th><th class="num">成交/观望/违规</th><th>复盘回放</th>
              </tr>
            </thead>
            <tbody>${histRows}</tbody>
          </table>
        </div>
      ` : '<div class="aa-empty">尚无已结束的全景模拟战役战报。完成一场全景推演后，成绩单会自动沉淀在这里。</div>'}

      <div class="aa-card-hd" style="margin-top:4px"><span class="aa-sub"><strong>🥋 道场双盲快测成绩单</strong></span></div>
      ${dojoRows ? `
        <div class="aa-tbl-wrap">
          <table class="aa-hw-tbl">
            <thead>
              <tr><th>道场场景</th><th>评级</th><th class="num">得分</th><th>风格评价</th><th class="num">收益率</th><th>时间</th></tr>
            </thead>
            <tbody>${dojoRows}</tbody>
          </table>
        </div>
      ` : '<div class="aa-sub">尚无道场双盲快测成绩单。</div>'}
    </section>
  `;
}

export function renderCampaignWorkspace(state, campaignsData, spectateUid = '', campReplay = null) {
  if (campReplay) return renderCampaignDetailWorkspace(campReplay);
  if (!state?.seat) {
    return '<section class="aa-card"><div class="aa-empty">请先招募并选择一个宠物席位，再开启全景模拟战役。</div></section>';
  }
  return `
    <div class="aa-col">
      ${renderActiveCampaignCard(campaignsData?.active || null, spectateUid)}
      ${renderHistoryReportsCard(campaignsData || {}, state.seat.agent_id || '')}
    </div>
  `;
}

function resolveSeatWakeHint(seat) {
  const bsState = String(seat?.bound_session?.state || seat?.session_binding?.state || '').toUpperCase();
  const hasSid = Boolean(seat?.bound_session?.session_id || seat?.session_binding?.session_id || bsState === 'BOUND');
  if (seat?.status === 'PAUSED') return { text: '⏸ 休战中', cls: 'is-paused' };
  if (seat?.status === 'PENDING_CHECKIN') return { text: '⏳ 待报到', cls: 'is-pending' };
  if (bsState === 'LOST') return { text: '⚠️ 会话待接续（生成复制词）', cls: 'is-paused' };
  if (hasSid) return { text: '🟢 原会话自动唤醒', cls: 'is-online' };
  return { text: '📋 生成开考词', cls: 'is-pending' };
}

export function renderCampaignLaunchModal(modal, state = null) {
  const presets = Array.isArray(modal?.presets) ? modal.presets : [];
  const seats = Array.isArray(modal?.seats) && modal.seats.length ? modal.seats : (Array.isArray(state?.seats) ? state.seats : []);
  const activeId = state?.active_agent_id || seats[0]?.agent_id || '';
  const checkedSet = new Set(Array.isArray(modal?.checkedIds) && modal.checkedIds.length ? modal.checkedIds : (activeId ? [activeId] : []));
  const defStart = modal?.defaultStartDate || (presets[0]?.start_date || '');
  const defDays = Math.max(2, Number(presets[0]?.campaign_days || presets[0]?.days || 5));

  const presetHtml = presets.length
    ? `
      <div class="aa-field">
        <label>快速选择历史战役预设（点击自动填入）</label>
        <div class="aa-preset-grid">
          ${presets.slice(0, 6).map((p) => {
            const pDays = Math.max(2, Number(p.campaign_days || p.days || 5));
            return `
              <button type="button" class="aa-preset-btn" data-aa-pick-preset="${esc(p.id)}" data-aa-pdate="${esc(p.start_date)}" data-aa-pdays="${esc(pDays)}" data-aa-ptitle="${esc(p.title || p.name || '')}">
                <div class="aa-form-row" style="justify-content:space-between">
                  <strong>${esc(p.title || p.name || p.id)}</strong>
                  <span class="aa-badge">${esc(p.tier_label || '历史窗口')}</span>
                </div>
                <div class="aa-sub">${esc(p.start_date_iso || p.start_date || '')} · ${esc(pDays)}日 · ${esc((p.subtitle || '').slice(0, 36))}</div>
              </button>
            `;
          }).join('')}
        </div>
      </div>
    `
    : '<div class="aa-sub">未能拉取预设列表（可手动填写下方历史起始日期）。</div>';

  const seatQuickBtns = seats.length > 1
    ? `<div class="aa-form-row"><button type="button" class="aa-btn mini" data-aa-check-pets="online">全选在线伙伴</button><button type="button" class="aa-btn mini" data-aa-check-pets="current">仅当前伙伴</button></div>`
    : '';
  const seatChecksHtml = seats.length
    ? seats.map((s, idx) => {
        const wh = resolveSeatWakeHint(s);
        const skinId = resolveChibiSkinId(s.chibi_skin || '', s, idx);
        const tcCls = themeColorClass(s.theme_color, idx);
        return `
          <label class="aa-row" style="cursor:pointer;justify-content:space-between">
            <span class="aa-form-row">
              <input type="checkbox" name="agent_ids" value="${esc(s.agent_id)}"${checkedSet.has(s.agent_id) ? ' checked' : ''}>
              ${renderPetAvatarImg(skinId, { size: 22 })}
              <strong>${esc(s.name)}</strong>
              <span class="aa-tc-pill ${tcCls}"><i class="aa-tc-dot ${tcCls}"></i>${esc(s.theme_color_label || labelOfThemeColor(s.theme_color, idx))}</span>
            </span>
            <span class="aa-badge ${wh.cls}">${esc(wh.text)}</span>
          </label>
        `;
      }).join('')
    : '<div class="aa-sub">尚未招募伙伴席位，请先招募席位。</div>';

  return `
    <div class="aa-modal">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🎯 发起全景模拟战役（自动唤醒参战伙伴）</h3>
        <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
      </div>
      <div class="aa-sub">勾选 1 只或多只伙伴同起点开考：已绑定专属看盘会话的伙伴将由后台<strong>1.5 秒内自动唤醒入场</strong>（免手动复制粘贴），未绑定或会话待接续的伙伴会自动提供一键复制开考词兜底！</div>
      <form class="aa-list" data-aa-campaign-form>
        <div class="aa-field">
          <div class="aa-card-hd"><label>勾选参战伙伴（单选直入全屏跟看 · 多选同题赛马并支持同场切视角）</label>${seatQuickBtns}</div>
          <div class="aa-list">${seatChecksHtml}</div>
        </div>
        ${presetHtml}
        <input type="hidden" name="preset_id" value="${esc(presets[0]?.id || '')}">
        <div class="aa-form-row">
          <div class="aa-field" style="flex:1">
            <label>战役名称（可选）</label>
            <input class="aa-input" name="title" value="${esc(presets[0]?.title || '')}" placeholder="如 满血近端五日战役">
          </div>
          <div class="aa-field" style="flex:0 0 135px">
            <label>历史起始日</label>
            <input class="aa-input aa-mono" name="start_date" value="${esc(defStart)}" placeholder="YYYYMMDD" required>
          </div>
        </div>
        <div class="aa-form-row">
          <div class="aa-field" style="flex:1">
            <label>推演交易日数（2~30 日 · 遵循 A 股 T+1 交割）</label>
            <input class="aa-input" type="number" name="campaign_days" value="${esc(defDays)}" min="2" max="30">
          </div>
          <div class="aa-field" style="flex:1">
            <label>初始模拟资金（元）</label>
            <input class="aa-input" type="number" name="initial_cash" value="500000" min="10000" step="10000">
          </div>
        </div>
        <label class="aa-check-row">
          <input type="checkbox" name="blind_mode" value="1">
          <span>🕶️ 开启防背题盲测罩（默认不勾选以保留真实股票与板块名称；勾选后匿名日期 Day-001.. 与代号 STK-*）</span>
        </label>
        <div class="aa-form-row" style="justify-content:flex-end;margin-top:6px">
          <button type="button" class="aa-btn" data-aa-act="close-modal">取消</button>
          <button type="submit" class="aa-btn primary">🚀 发起战役并自动唤醒</button>
        </div>
      </form>
    </div>
  `;
}
