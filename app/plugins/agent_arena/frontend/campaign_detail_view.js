// app/plugins/agent_arena/frontend/campaign_detail_view.js · 副本战役历史战报重构、同场多宠秒切与零消耗本地回放工作台
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { formatEquityHoverText, formatKlineHoverText } from './campaign_replay_chart.js?v=0.9.2';
import { renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { themeColorClass } from './pixel_avatar.js?v=0.9.2';
import { renderCampaignCompareBody } from './campaign_compare_view.js?v=0.9.2';

const CAT_FILTERS = [
  ['all', '全部'],
  ['buy', '🔴 买入'],
  ['sell', '🟢 卖出'],
  ['cancel', '↩️ 挂撤单'],
  ['stop_loss', '🛡️ 止损风控'],
  ['thought', '💭 关键事件与想法'],
  ['pass', '🧊 观望/淘汰'],
];

const SPEEDS = [0.5, 1, 2, 4];

export function matchCatFilter(row, cat) {
  if (!cat || cat === 'all') return true;
  if (cat === 'thought') return row.category === 'milestone' || Boolean(row.thought);
  if (cat === 'pass') return row.category === 'pass' || row.category === 'reject';
  return row.category === cat;
}

export function resolveReplaySiblings(rp) {
  const fromSession = Array.isArray(rp?.cohortSiblings) && rp.cohortSiblings.length ? rp.cohortSiblings : null;
  const fromDetail = Array.isArray(rp?.detail?.siblings) && rp.detail.siblings.length ? rp.detail.siblings : null;
  const raw = fromSession || fromDetail || [];
  const curAid = rp?.detail?.agent_id || rp?.agentId || '';
  const curUid = rp?.detail?.replay_uid || rp?.replayUid || '';
  return raw.map((s, idx) => ({
    ...s,
    slot_idx: Number(s.slot_idx ?? idx),
    is_current: Boolean(curAid && s.agent_id === curAid && (!curUid || s.replay_uid === curUid)),
  }));
}

function renderSiblingHeaderRight(rp, d, siblings) {
  if (siblings.length < 2) {
    return `<span class="aa-sub">参战伙伴：<strong>${esc(d.agent_name || d.agent_id)}</strong></span>`;
  }
  const isCompare = rp.viewMode === 'compare';
  const pills = siblings.map((sib, idx) => {
    const slotIdx = Number(sib.slot_idx ?? idx);
    const tcCls = themeColorClass(sib.theme_color, slotIdx);
    const isCur = Boolean(sib.is_current);
    const swKey = `${sib.agent_id}::${sib.replay_uid}`;
    const isSwitching = rp.switchingKey === swKey;
    const av = renderPetAvatarImg(resolveChibiSkinId(sib.chibi_skin, sib, slotIdx), { size: 17, themeColor: sib.theme_color, avatar: sib.avatar });
    const rCls = clsSign(sib.return_pct, 'aa-up', 'aa-down');
    const rTxt = sib.return_pct != null ? pct(sib.return_pct) : '—';
    const stCls = isCur ? (isCompare ? ' is-cur-seat' : ' is-active') : '';
    return `<button type="button" class="aa-sib-pill ${tcCls}${stCls}" data-aa-act="rep-switch-sibling" data-aa-agent="${esc(sib.agent_id)}" data-aa-replay-uid="${esc(sib.replay_uid)}" aria-current="${isCur && !isCompare ? 'true' : 'false'}" title="切换至「${esc(sib.agent_name || sib.agent_id)}」本场战报">${av}<span>${esc(sib.agent_name || sib.agent_id)}</span><span class="aa-num ${rCls}">${isSwitching ? '⏳' : rTxt}</span></button>`;
  }).join('');

  return `
    <div class="aa-sib-wrap">
      <div class="aa-sib-bar" role="group" aria-label="同场参战伙伴切换">${pills}</div>
      <div class="aa-mode-seg" role="group" aria-label="单宠与横向对比模式切换">
        <button type="button" class="aa-btn mini${!isCompare ? ' primary' : ''}" data-aa-act="rep-set-mode" data-aa-mode="single">👤 单宠细看</button>
        <button type="button" class="aa-btn mini${isCompare ? ' primary' : ''}" data-aa-act="rep-set-mode" data-aa-mode="compare">⚔️ 横向对比</button>
      </div>
    </div>
  `;
}

function renderGrowthSection(growth) {
  if (!growth) return '';
  const xp = Number(growth.xp_awarded || 0);
  const lv = growth.current_xp_level || null;
  const cs = growth.campaign_strength || null;
  const deltas = Array.isArray(growth.dimension_deltas) ? growth.dimension_deltas : [];
  const tags = Array.isArray(cs?.tags) ? cs.tags : [];

  const dimsHtml = deltas.map((d) => {
    const dl = d.delta;
    const dlTxt = dl == null ? '' : ` (${dl >= 0 ? '+' : ''}${fmtNum(dl, 1)})`;
    const dlCls = dl == null ? 'aa-dim' : (dl > 0 ? 'aa-up' : (dl < 0 ? 'aa-down' : 'aa-dim'));
    const w = Math.max(0, Math.min(100, Number(d.campaign_score || 0)));
    return `
      <div class="aa-str-dim">
        <span class="aa-str-dim-k">${esc(d.label)}</span>
        <div class="aa-str-dim-bar"><div class="aa-str-dim-fill" style="width:${w}%"></div></div>
        <span class="aa-str-dim-v aa-num" style="width:auto;white-space:nowrap">${fmtNum(d.campaign_score, 0)}<small class="${dlCls}">${esc(dlTxt)}</small></span>
      </div>
    `;
  }).join('');

  return `
    <div class="aa-str-box">
      <div class="aa-xp-head">
        <div class="aa-form-row">
          <span class="aa-lv-badge">${xp > 0 ? `+${xp} XP` : '进行中 +0 XP'}</span>
          ${growth.is_squad ? '<span class="aa-badge is-sleeping">🤝 组队 +20% 加成</span>' : ''}
          ${lv ? `<strong class="aa-lv-title">Lv.${esc(lv.level)} ${esc(lv.title || '')}</strong><span class="aa-sub aa-num">总经验 ${esc(lv.xp)} / ${esc(lv.next_level_xp)} (${fmtNum(lv.progress_pct, 0)}%)</span>` : ''}
        </div>
        <div class="aa-str-tags">
          ${cs ? `<span class="aa-str-tag is-accent">本局战力 ${fmtNum(cs.overall_score, 1)}</span>` : ''}
          ${tags.map((t) => `<span class="aa-str-tag">${esc(t)}</span>`).join('')}
        </div>
      </div>
      ${lv ? `<div class="aa-xp-bar"><div class="aa-xp-fill" style="width:${Math.max(2, Math.min(100, Number(lv.progress_pct || 0)))}%"></div></div>` : ''}
      <div class="aa-rep-dims">${dimsHtml}</div>
    </div>
  `;
}

export function renderCampaignDetailWorkspace(rp) {
  if (!rp) return '';
  if (rp.loading) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd">
          <button type="button" class="aa-btn mini" data-aa-act="close-campaign-detail">← 返回战役历史列表</button>
          <span class="aa-sub">正在从本地日志加载战报与逐笔回放轨迹（0 Token 消耗）…</span>
        </div>
        <div class="aa-empty">⏳ 正在装载战役净值、日 K 线、成交账本与宠物想法气泡…</div>
      </section>
    `;
  }
  if (rp.error || !rp.detail) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd">
          <button type="button" class="aa-btn mini" data-aa-act="close-campaign-detail">← 返回战役历史列表</button>
          <h3 class="aa-card-t">战役复盘加载失败</h3>
        </div>
        <div class="aa-empty">${esc(rp.error || '未找到该场战役数据')}</div>
      </section>
    `;
  }

  const d = rp.detail;
  const s = d.summary || {};
  const siblings = resolveReplaySiblings(rp);
  const headerRightHtml = renderSiblingHeaderRight(rp, d, siblings);
  if (rp.viewMode === 'compare' && siblings.length >= 2) {
    return `
      <div class="aa-col">
        <section class="aa-card">
          <div class="aa-card-hd">
            <div class="aa-form-row">
              <button type="button" class="aa-btn mini" data-aa-act="close-campaign-detail">← 返回战役历史列表</button>
              <h3 class="aa-card-t">📼 ${esc(s.name || '历史全景战役')}</h3>
              <span class="aa-badge ${s.blind_mode ? 'is-sleeping' : ''}">${s.blind_mode ? '🕶️ 防背题盲测' : '👁️ 全要素明牌'}</span>
              <span class="aa-badge">${esc(s.status_label || '已结束')}</span>
              <span class="aa-sub aa-mono">${esc(s.start_date || '—')} ~ ${esc(s.end_date || '—')}（${esc(s.days_completed)}/${esc(s.campaign_days)}日）</span>
            </div>
            ${headerRightHtml}
          </div>
        </section>
        ${renderCampaignCompareBody(rp, siblings)}
      </div>
    `;
  }

  const sl = s.stop_loss_1r || {};
  const comp = d.data_completeness || {};
  const tl = Array.isArray(d.timeline) ? d.timeline : [];
  const trades = Array.isArray(d.trades) ? d.trades : [];
  const stocks = Array.isArray(d.stocks) ? d.stocks : [];
  const eqPts = Array.isArray(d.equity_curve) ? d.equity_curve : [];
  const curIdx = (rp.cursorIdx >= 0 && rp.cursorIdx < tl.length) ? rp.cursorIdx : (tl.length ? tl.length - 1 : -1);
  const curEv = curIdx >= 0 ? tl[curIdx] : null;
  const retCls = clsSign(s.return_pct, 'aa-up', 'aa-down');
  const pfTxt = s.profit_factor == null ? '—' : `${fmtNum(s.profit_factor, 2)}${s.profit_factor_capped ? '+' : ''}`;
  const slSummary = sl.planned_buys > 0
    ? `守纪 ${sl.discipline_1r_rate_pct != null ? `${fmtNum(sl.discipline_1r_rate_pct, 0)}%` : '—'} · 设1R ${sl.with_1r_count}/${sl.planned_buys} · 触发${sl.cond_stop_triggered || 0}`
    : (sl.cond_stop_added ? `条件单 ${sl.cond_stop_added} / 触发 ${sl.cond_stop_triggered || 0}` : '本局无买入计划');

  const degradeBanner = comp.level && comp.level !== 'full'
    ? `<div class="aa-diversity-bar is-warn">ℹ️ ${esc(comp.notice || '该局为早期记录，缺少部分逐笔轨迹，已降级展示已有战报摘要。')}</div>`
    : '';

  const curStock = stocks.find((x) => x.ts_code === rp.selectedCode) || stocks[0] || null;
  const stockPills = stocks.length
    ? stocks.map((st) => {
        const active = curStock && st.ts_code === curStock.ts_code;
        const pCls = clsSign(st.realized_pnl, 'aa-up', 'aa-down');
        const pTxt = st.realized_pnl ? ` <span class="aa-num ${pCls}">${st.realized_pnl > 0 ? '+' : ''}${fmtNum(st.realized_pnl, 0)}</span>` : '';
        return `<button type="button" class="aa-btn mini${active ? ' primary' : ''}" data-aa-act="rep-pick-stock" data-aa-code="${esc(st.ts_code)}">${esc(st.name || st.ts_code)} (${st.trade_count}笔)${pTxt}</button>`;
      }).join('')
    : '<span class="aa-sub">本局未产生个股成交记录</span>';

  const curPos = Array.isArray(curEv?.positions_snapshot) ? curEv.positions_snapshot : [];
  const posChips = curPos.length
    ? curPos.map((p) => `<span class="aa-badge">${esc(p.name || p.ts_code)} ${p.qty}股 @${fmtNum(p.avg_cost, 2)}</span>`).join('')
    : '<span class="aa-sub">此时刻空仓</span>';

  const playerHtml = tl.length ? `
    <div class="aa-rep-player">
      <div class="aa-card-hd">
        <div class="aa-form-row">
          <button type="button" class="aa-btn mini" data-aa-act="rep-prev-trade" title="跳至上一笔买卖成交">⏮ 上一笔买卖</button>
          <button type="button" class="aa-btn ${rp.playing ? 'warn' : 'primary'} mini" data-aa-act="rep-toggle-play">${rp.playing ? '⏸ 暂停回放' : '▶ 本地回放'}</button>
          <button type="button" class="aa-btn mini" data-aa-act="rep-next-trade" title="跳至下一笔买卖成交">⏭ 下一笔买卖</button>
          <button type="button" class="aa-btn mini" data-aa-act="rep-reset" title="回到开局第 1 条记录">↺ 开局</button>
          <span class="aa-form-row" style="gap:3px">
            ${SPEEDS.map((sp) => `<button type="button" class="aa-btn mini${Number(rp.speed) === sp ? ' primary' : ''}" data-aa-act="rep-speed" data-aa-speed="${sp}">${sp}x</button>`).join('')}
          </span>
        </div>
        <div class="aa-form-row">
          <span class="aa-badge is-online">⚡ 纯本地回放 · 0 Token</span>
          <span class="aa-mono aa-sub">${curIdx + 1} / ${tl.length}</span>
          <strong class="aa-mono">${esc(curEv?.at || '—')}</strong>
          ${curEv?.return_pct != null ? `<span class="aa-num ${clsSign(curEv.return_pct, 'aa-up', 'aa-down')}"><strong>${pct(curEv.return_pct)}</strong></span>` : ''}
        </div>
      </div>
      <input class="aa-rep-slider" type="range" min="0" max="${Math.max(0, tl.length - 1)}" value="${Math.max(0, curIdx)}" data-aa-rep-slider aria-label="本地回放时间进度条">
      <div class="aa-rep-now">
        <div class="aa-form-row" style="justify-content:space-between">
          <div class="aa-form-row">
            <span class="aa-badge ${curEv?.tone === 'up' ? 'is-up' : (curEv?.tone === 'down' ? 'is-down' : (curEv?.tone === 'warn' ? 'is-pending' : 'is-sleeping'))}">${esc(curEv?.kind || '节点')}</span>
            ${curEv?.ts_code ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(curEv.ts_code)}" data-aa-kname="${esc(curEv.stock_name)}">${esc(curEv.stock_name || curEv.ts_code)}</button>` : ''}
            <span>${esc(curEv?.detail || '')}</span>
          </div>
          <div class="aa-form-row">${posChips}</div>
        </div>
        ${curEv?.thought ? `<div class="aa-bubble">💭 宠物想法：“${esc(curEv.thought)}”</div>` : ''}
      </div>
    </div>
  ` : '';

  const effFilterCode = (rp.filterCode && rp.filterCode !== 'all' && stocks.some((st) => st.ts_code === rp.filterCode)) ? rp.filterCode : 'all';
  const filteredTl = tl.filter((r) => matchCatFilter(r, rp.filterCat) && (effFilterCode === 'all' || r.ts_code === effFilterCode));
  const filteredTrades = trades.filter((r) => matchCatFilter(r, rp.filterCat) && (effFilterCode === 'all' || r.ts_code === effFilterCode));

  const stockFilterOpts = `<option value="all"${effFilterCode === 'all' ? ' selected' : ''}>全部标的</option>`
    + stocks.map((st) => `<option value="${esc(st.ts_code)}"${effFilterCode === st.ts_code ? ' selected' : ''}>${esc(st.name || st.ts_code)} ${esc(st.ts_code)}</option>`).join('');

  const timelineListHtml = filteredTl.length
    ? filteredTl.map((r) => {
        const isAct = r.idx === curIdx;
        const bCls = r.tone === 'up' ? 'is-up' : (r.tone === 'down' ? 'is-down' : (r.tone === 'warn' ? 'is-pending' : (r.tone === 'accent' ? 'is-sleeping' : '')));
        const pnlTag = r.realized_pnl != null ? `<span class="aa-num ${clsSign(r.realized_pnl, 'aa-up', 'aa-down')}"><strong>${r.realized_pnl > 0 ? '+' : ''}${fmtNum(r.realized_pnl, 0)} (${pct(r.realized_pnl_pct)})</strong></span>` : '';
        return `
          <div class="aa-rep-row${isAct ? ' is-cur' : ''}" data-aa-tl-idx="${r.idx}" data-aa-act="rep-jump-idx" data-aa-idx="${r.idx}" tabindex="0" role="button">
            <div class="aa-form-row" style="justify-content:space-between">
              <div class="aa-form-row">
                <span class="aa-mono aa-sub">${esc(r.at)}</span>
                <span class="aa-badge ${bCls}">${esc(r.kind)}</span>
                ${r.ts_code ? `<span class="aa-mono"><strong>${esc(r.stock_name || r.ts_code)}</strong> <small class="aa-sub">${esc(r.ts_code)}</small></span>` : ''}
                ${r.price ? `<span class="aa-mono aa-sub">@ ${fmtNum(r.price, 2)}${r.qty ? ` × ${r.qty}股` : ''}</span>` : ''}
                ${pnlTag}
              </div>
              <span class="aa-sub aa-mono">${r.return_pct != null ? pct(r.return_pct) : ''}</span>
            </div>
            ${r.detail ? `<div class="aa-sub">${esc(r.detail)}</div>` : ''}
            ${r.thesis ? `<div class="aa-sub">📝 理由：${esc(r.thesis)}</div>` : ''}
            ${r.thought ? `<div class="aa-bubble">💭 “${esc(r.thought)}”</div>` : ''}
          </div>
        `;
      }).join('')
    : '<div class="aa-empty">当前筛选条件下无匹配事件记录。</div>';

  const ledgerTableHtml = filteredTrades.length
    ? `
      <div class="aa-tbl-wrap">
        <table class="aa-hw-tbl">
          <thead>
            <tr><th>模拟时刻</th><th>类型</th><th>标的</th><th class="num">价格</th><th class="num">股数</th><th class="num">1R止损</th><th class="num">单笔盈亏</th><th>白盒理由 / 说明</th></tr>
          </thead>
          <tbody>
            ${filteredTrades.map((r) => {
              const isAct = r.idx === curIdx;
              const bCls = r.tone === 'up' ? 'is-up' : (r.tone === 'down' ? 'is-down' : (r.tone === 'warn' ? 'is-pending' : ''));
              const pCls = clsSign(r.realized_pnl, 'aa-up', 'aa-down');
              return `
                <tr class="aa-rep-tr${isAct ? ' is-cur' : ''}" data-aa-tl-idx="${r.idx}" data-aa-act="rep-jump-idx" data-aa-idx="${r.idx}">
                  <td class="aa-mono">${esc(r.at)}</td>
                  <td><span class="aa-badge ${bCls}">${esc(r.kind)}</span></td>
                  <td>${r.ts_code ? `<strong>${esc(r.stock_name || r.ts_code)}</strong> <span class="aa-sub aa-mono">${esc(r.ts_code)}</span>` : '—'}</td>
                  <td class="num">${r.price ? fmtNum(r.price, 2) : '—'}</td>
                  <td class="num">${r.qty || '—'}</td>
                  <td class="num">${r.stop_loss_1r ? fmtNum(r.stop_loss_1r, 2) : '—'}</td>
                  <td class="num ${pCls}">${r.realized_pnl != null ? `${r.realized_pnl > 0 ? '+' : ''}${fmtNum(r.realized_pnl, 0)} (${pct(r.realized_pnl_pct)})` : '—'}</td>
                  <td class="aa-sub">${esc((r.thesis || r.detail || r.thought || '—').slice(0, 88))}</td>
                </tr>
              `;
            }).join('')}
          </tbody>
        </table>
      </div>
    `
    : '<div class="aa-empty">当前筛选条件下无成交、挂撤单或止损记录。</div>';

  return `
    <div class="aa-col">
      <section class="aa-card">
        <div class="aa-card-hd">
          <div class="aa-form-row">
            <button type="button" class="aa-btn mini" data-aa-act="close-campaign-detail">← 返回战役历史列表</button>
            <h3 class="aa-card-t">📼 ${esc(s.name || '历史全景战役')}</h3>
            <span class="aa-badge ${s.blind_mode ? 'is-sleeping' : ''}">${s.blind_mode ? '🕶️ 防背题盲测' : '👁️ 全要素明牌'}</span>
            <span class="aa-badge">${esc(s.status_label || '已结束')}</span>
            <span class="aa-sub aa-mono">${esc(s.start_date || '—')} ~ ${esc(s.end_date || '—')}（${esc(s.days_completed)}/${esc(s.campaign_days)}日）</span>
          </div>
          ${headerRightHtml}
        </div>

        ${degradeBanner}

        <div class="aa-kpis aa-kpis-6">
          <div class="aa-kpi">
            <span class="aa-kpi-l">最终收益 / 权益</span>
            <span class="aa-kpi-v ${retCls}">${s.return_pct != null ? pct(s.return_pct) : '—'}</span>
            <span class="aa-sub aa-num">${fmtNum(s.final_equity, 0)} 元</span>
          </div>
          <div class="aa-kpi">
            <span class="aa-kpi-l">最大回撤</span>
            <span class="aa-kpi-v">${s.max_drawdown_pct != null ? `-${fmtNum(s.max_drawdown_pct, 2)}%` : '—'}</span>
            <span class="aa-sub aa-num">初始 ${fmtNum(s.initial_cash, 0)}</span>
          </div>
          <div class="aa-kpi">
            <span class="aa-kpi-l">平仓胜率</span>
            <span class="aa-kpi-v">${s.win_rate_pct != null ? `${fmtNum(s.win_rate_pct, 1)}%` : '—'}</span>
            <span class="aa-sub aa-num">${s.win_trades || 0}胜 / ${s.loss_trades || 0}负（${s.roundtrip_count || 0}回合）</span>
          </div>
          <div class="aa-kpi">
            <span class="aa-kpi-l">盈亏比 (PF)</span>
            <span class="aa-kpi-v">${pfTxt}</span>
            <span class="aa-sub aa-num">盈${fmtNum(s.gross_profit || 0, 0)} / 亏${fmtNum(s.gross_loss || 0, 0)}</span>
          </div>
          <div class="aa-kpi">
            <span class="aa-kpi-l">交易 / 撤单 / 观望</span>
            <span class="aa-kpi-v">${s.fill_count || 0} 笔</span>
            <span class="aa-sub aa-num">买${s.buy_count || 0} 卖${s.sell_count || 0} 撤${s.cancel_count || 0} 观${s.pass_count || 0}</span>
          </div>
          <div class="aa-kpi">
            <span class="aa-kpi-l">1R 止损执行</span>
            <span class="aa-kpi-v">${sl.discipline_1r_rate_pct != null ? `${fmtNum(sl.discipline_1r_rate_pct, 0)}%` : '—'}</span>
            <span class="aa-sub">${esc(slSummary)}</span>
          </div>
        </div>

        ${renderGrowthSection(d.pet_growth)}
        ${playerHtml}
      </section>

      <div class="aa-grid">
        <section class="aa-card">
          <div class="aa-card-hd">
            <div class="aa-form-row">
              <h3 class="aa-card-t">📈 标的 K 线与 B/S 买卖点</h3>
              ${curStock ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(curStock.ts_code)}" data-aa-kname="${esc(curStock.name)}">打开完整K线 ↗</button>` : ''}
            </div>
            <span class="aa-sub">红B买 / 绿S卖 / 虚线1R止损</span>
          </div>
          <div class="aa-form-row">${stockPills}</div>
          <div class="aa-chart-wrap">
            <canvas class="aa-perf-canvas" data-aa-rep-kline-chart height="250"></canvas>
            <div class="aa-sub aa-mono" data-aa-rep-kline-hover>${esc(formatKlineHoverText(null))}</div>
          </div>
        </section>

        <section class="aa-card">
          <div class="aa-card-hd">
            <h3 class="aa-card-t">💹 同期净值曲线（点击定位时刻）</h3>
            <div class="aa-form-row">
              <button type="button" class="aa-btn mini${rp.benchMode !== 'off' ? ' primary' : ''}" data-aa-act="rep-toggle-bench">${rp.benchMode !== 'off' ? '✓ 叠加上证' : '叠加上证'}</button>
              <span class="aa-sub aa-num">${eqPts.length} 个采样点</span>
            </div>
          </div>
          <div class="aa-chart-wrap">
            <canvas class="aa-perf-canvas" data-aa-rep-eq-chart height="250"></canvas>
            <div class="aa-sub aa-mono" data-aa-rep-eq-hover>${esc(formatEquityHoverText(eqPts[eqPts.length - 1] || null))}</div>
          </div>
        </section>
      </div>

      <section class="aa-card">
        <div class="aa-card-hd">
          <div class="aa-form-row">
            <h3 class="aa-card-t">📒 成交账本与时间线（点击任一条联动定位图表）</h3>
            <button type="button" class="aa-btn mini${rp.ledgerTab === 'timeline' ? ' primary' : ''}" data-aa-act="rep-ledger-tab" data-aa-ltab="timeline">🧭 时间线 (${filteredTl.length})</button>
            <button type="button" class="aa-btn mini${rp.ledgerTab === 'ledger' ? ' primary' : ''}" data-aa-act="rep-ledger-tab" data-aa-ltab="ledger">📒 成交与挂撤单 (${filteredTrades.length})</button>
          </div>
          <select class="aa-sel" data-aa-rep-code-filter aria-label="按标的筛选">${stockFilterOpts}</select>
        </div>
        <div class="aa-form-row">
          ${CAT_FILTERS.map(([k, lbl]) => `<button type="button" class="aa-btn mini${rp.filterCat === k ? ' primary' : ''}" data-aa-act="rep-cat-filter" data-aa-cat="${k}">${lbl}</button>`).join('')}
        </div>
        <div class="aa-rep-list">${rp.ledgerTab === 'ledger' ? ledgerTableHtml : timelineListHtml}</div>
      </section>
    </div>
  `;
}
