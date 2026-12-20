// app/plugins/agent_arena/frontend/derby_view.js · S3 多宠净值赛马跑道、风控分野与同票交火警报纯观赛视图（全自然中文）
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { seatSwatchClass, formatDerbyHoverSummary } from './derby_chart.js?v=0.9.0';
import { labelOfThemeColor, themeColorClass } from './pixel_avatar.js?v=0.9.0';
import { renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.0';

const STATUS_CN = {
  ONLINE: { text: '🟢 在线', cls: 'is-online' },
  PENDING_CHECKIN: { text: '⏳ 待报到', cls: 'is-pending' },
  SLEEPING: { text: '💤 休眠', cls: 'is-sleeping' },
  PAUSED: { text: '⏸ 休战省流', cls: 'is-paused' },
};

const CF_FILTERS = [
  ['all', '全部交火'],
  ['head_on', '⚔️ 反手对狙'],
  ['reject_slap', '🎯 弃子打脸'],
  ['co_hold', '🤝 同票抱团'],
  ['sentinel_clash', '🌿 草丛撞车'],
];

export function filterCrossfireItems(items, filterKey = 'all') {
  const arr = Array.isArray(items) ? items : [];
  return (!filterKey || filterKey === 'all') ? arr : arr.filter((it) => it && it.category === filterKey);
}

function renderRankMedal(rank) {
  return rank === 1 ? '🥇 冠军' : (rank === 2 ? '🥈 亚军' : (rank === 3 ? '🥉 季军' : `第 ${rank} 名`));
}

export function renderDerbyWorkspace(state, derby, opts = {}) {
  const seats = Array.isArray(state?.seats) ? state.seats : [];
  if (!seats.length) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd">
          <h3 class="aa-card-t">🦗 多宠同台竞技 · 赛博斗蛐蛐擂台</h3>
          <button type="button" class="aa-btn primary" data-aa-act="open-recruit">➕ 招募首只参赛席位</button>
        </div>
        <div class="aa-empty"><p>当前尚未招募参赛席位。招募 2 只及以上外部 AI 助手后，可同屏观看净值赛马超车、风控契约分野与同票反手交火警报。</p></div>
      </section>
    `;
  }

  const scope = derby?.scope === 'campaign' ? 'campaign' : (opts.derbyScope === 'campaign' ? 'campaign' : 'live');
  const benchMode = opts.benchMode || 'both';
  const cfFilter = opts.cfFilter || 'all';
  const spectateUid = opts.spectateUid || '';
  const wins = Array.isArray(derby?.campaign_windows) ? derby.campaign_windows : [];
  const selWin = derby?.selected_window || '';
  const track = derby?.track || {};
  const board = Array.isArray(derby?.leaderboard) ? derby.leaderboard : [];
  const diversity = derby?.diversity || {};
  const cfSum = derby?.crossfire?.summary || { total: 0, head_on: 0, reject_slap: 0, co_hold: 0, sentinel_clash: 0 };
  const cfItems = filterCrossfireItems(derby?.crossfire?.items, cfFilter);
  const hoverText = formatDerbyHoverSummary(track, opts.hoverIdx ?? -1);

  const singleBanner = seats.length === 1
    ? `<div class="aa-diversity-bar"><span>🐾 当前场内仅 <strong>${esc(seats[0].name)}</strong> 1 只宠物独自领跑（已自动接入上证与全A双幽灵兔子陪跑）。招募第 2 只外部 AI 助手即可解锁多宠超车与同票交火裁判！</span><button type="button" class="aa-btn primary mini" data-aa-act="open-recruit">➕ 招募新对手</button></div>`
    : '';

  const winSelectHtml = scope === 'campaign'
    ? (wins.length
      ? `<select class="aa-sel" data-aa-derby-win aria-label="选择同题战役窗口">${wins.map((w) => `<option value="${esc(w.window_key)}"${w.window_key === selWin ? ' selected' : ''}>${esc(w.label)}</option>`).join('')}</select>`
      : '<span class="aa-sub">尚无同题战役记录，可点顶栏「🕰️ 发起战役」勾选多只伙伴同台开赛</span>')
    : '<span class="aa-sub">实时汇总各席位独立实盘模拟账本与盘中哨兵对撞</span>';

  const legendItems = (track.series || []).map((s) => {
    const rCls = clsSign(s.latest_return_pct, 'aa-up', 'aa-down');
    const avSvg = renderPetAvatarImg(resolveChibiSkinId('', s, s.slot_idx), { size: 18 });
    return `<span class="aa-leg-item">${avSvg}<i class="aa-leg-swatch ${seatSwatchClass(s.slot_idx, s.theme_color)}"></i><strong>${esc(s.name)}</strong> <span class="aa-num ${rCls}">${s.latest_return_pct != null ? pct(s.latest_return_pct) : '—'}</span></span>`;
  }).join('');

  const boardRows = board.map((r) => {
    const st = STATUS_CN[r.status] || { text: '⚪ 待命', cls: '' };
    const retCls = clsSign(r.return_pct, 'aa-up', 'aa-down');
    const exCls = clsSign(r.excess_vs_sh_pct, 'aa-up', 'aa-down');
    const rc = r.risk_contract || {};
    const actRep = r.active_replay;
    const isWatching = Boolean(actRep && spectateUid && spectateUid === actRep.replay_uid);
    const campTag = scope === 'campaign' && r.campaign_meta
      ? `<span class="aa-sub">${r.campaign_meta.blind_mode ? '🕶️盲测 · ' : ''}第${esc(r.campaign_meta.day_index)}/${esc(r.campaign_meta.campaign_days)}日</span>`
      : (actRep ? `<span class="aa-badge is-up">战役中 ${esc(actRep.day_index)}/${esc(actRep.campaign_days)}日</span>` : '');

    return `
      <tr>
        <td><strong>${renderRankMedal(r.rank)}</strong></td>
        <td><div class="aa-form-row">${renderPetAvatarImg(resolveChibiSkinId('', r, r.slot_idx), { size: 24 })}<strong>${esc(r.name)}</strong><span class="aa-tc-pill ${themeColorClass(r.theme_color, r.slot_idx)}"><i class="aa-tc-dot ${themeColorClass(r.theme_color, r.slot_idx)}"></i>${esc(r.theme_color_label || labelOfThemeColor(r.theme_color, r.slot_idx))}</span><span class="aa-badge ${st.cls}">${esc(st.text)}</span>${campTag}</div></td>
        <td class="num">${r.participating && r.equity != null ? fmtNum(r.equity, 0) : '<span class="aa-sub">未参赛</span>'}</td>
        <td class="num ${retCls}"><strong>${r.return_pct != null ? pct(r.return_pct) : '—'}</strong></td>
        <td class="num ${exCls}">${r.excess_vs_sh_pct != null ? pct(r.excess_vs_sh_pct) : '—'}</td>
        <td class="num">${r.max_drawdown_pct != null ? `-${fmtNum(r.max_drawdown_pct, 2)}%` : '—'}</td>
        <td class="num">${r.win_rate_pct != null ? `${fmtNum(r.win_rate_pct, 1)}%` : '—'} <span class="aa-sub">(${r.trade_count || 0}笔)</span></td>
        <td class="num">${r.discipline_1r_rate_pct != null ? `${fmtNum(r.discipline_1r_rate_pct, 1)}%` : '—'}</td>
        <td>
          <span class="aa-badge ${rc.declared ? 'is-online' : ''}">${esc(rc.source_label || '流派初设')} · ${esc(rc.style_label || '全能均衡')}</span>
          <span class="aa-sub aa-num">单票≤${fmtNum(rc.max_single_pct, 0)}% / 总仓≤${fmtNum(rc.max_total_pct, 0)}% / 止损≤${fmtNum(rc.max_1r_pct, 1)}%</span>
        </td>
        <td>
          <div class="aa-form-row">
            ${actRep
              ? `<button type="button" class="aa-btn ${isWatching ? 'down' : 'up'} mini" data-aa-act="spectate-seat" data-aa-agent="${esc(r.agent_id)}" data-aa-replay-uid="${esc(actRep.replay_uid)}">${isWatching ? '🎥 观战中' : '🎥 观战'}</button>`
              : `<button type="button" class="aa-btn mini" data-aa-act="select-seat" data-aa-agent="${esc(r.agent_id)}">查看</button>`}
            <details class="aa-more">
              <summary class="aa-btn mini" title="更多操作">⋯</summary>
              <div class="aa-menu-pop">
                <button type="button" class="aa-menu-item" data-aa-act="select-seat" data-aa-agent="${esc(r.agent_id)}">👁 切至单宠台</button>
                ${r.status === 'PAUSED'
                  ? `<button type="button" class="aa-menu-item" data-aa-act="toggle-pause-seat" data-aa-agent="${esc(r.agent_id)}" data-aa-paused="0">▶ 恢复参战</button>`
                  : `<button type="button" class="aa-menu-item" data-aa-act="toggle-pause-seat" data-aa-agent="${esc(r.agent_id)}" data-aa-paused="1">⏸ 休战省流</button>`}
                <div class="aa-menu-sep"></div>
                <button type="button" class="aa-menu-item is-danger" data-aa-act="open-delete-seat" data-aa-agent="${esc(r.agent_id)}">🗑️ 删除席位…</button>
              </div>
            </details>
          </div>
        </td>
      </tr>
    `;
  }).join('');

  const cfCountByKey = { all: cfSum.total || 0, head_on: cfSum.head_on || 0, reject_slap: cfSum.reject_slap || 0, co_hold: cfSum.co_hold || 0, sentinel_clash: cfSum.sentinel_clash || 0 };
  const cfCardsHtml = cfItems.length
    ? cfItems.map((it) => {
        const badgeCls = it.tone === 'up' ? 'is-up' : (it.tone === 'down' ? 'is-down' : (it.tone === 'warn' ? 'is-pending' : 'is-sleeping'));
        const stkBtn = it.ts_code
          ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(it.ts_code)}" data-aa-kname="${esc(it.stock_name)}" data-open-kline="${esc(it.ts_code)}" data-open-name="${esc(it.stock_name)}">${esc(it.stock_name)} ${esc(it.ts_code)}</button>`
          : `<strong>${esc(it.stock_name || '')}</strong>`;
        const sidesHtml = (it.sides || []).map((s) => {
          const rBadge = s.role_tone === 'up' ? 'is-up' : (s.role_tone === 'down' ? 'is-down' : (s.role_tone === 'warn' ? 'is-pending' : 'is-sleeping'));
          return `<div class="aa-cf-side"><div class="aa-form-row"><span class="aa-badge ${rBadge}">${esc(s.role)}</span><strong>${esc(s.agent_name)}</strong>${s.price != null ? `<span class="aa-sub aa-mono">@ ${fmtNum(s.price, 2)}</span>` : ''}</div><div class="aa-sub">${esc(s.reason || '—')}</div></div>`;
        }).join('');
        return `
          <article class="aa-cf-card">
            <div class="aa-card-hd">
              <div class="aa-form-row"><span class="aa-badge ${badgeCls}">${esc(it.icon)} ${esc(it.category_label)}</span>${stkBtn}<span class="aa-sub aa-mono">${esc(it.trade_date || '')}</span></div>
              <span class="aa-badge ${badgeCls}">${esc(it.verdict_badge || '交锋中')}</span>
            </div>
            <div class="aa-cf-sides">${sidesHtml}</div>
            <div class="aa-bubble">⚖️ 赛场裁判：${esc(it.verdict || '')}</div>
          </article>
        `;
      }).join('')
    : `<div class="aa-empty">${seats.length < 2 ? '招募第 2 只参赛席位后，一旦出现同票反手买卖、弃子打脸、同票共持或哨兵撞车，将在此自动拉响交火警报。' : '当前赛道暂未触发同票交火；当两只宠物买卖同一标的、一方买入另一方淘汰股或蹲守同一哨兵时将实时记录。'}</div>`;

  const divCls = diversity.tone === 'warn' ? 'is-warn' : (diversity.tone === 'up' ? 'is-diverse' : '');

  return `
    ${singleBanner}
    <section class="aa-card">
      <div class="aa-card-hd">
        <div class="aa-form-row">
          <h3 class="aa-card-t">🏇 多宠净值赛马跑道（含大盘幽灵兔子）</h3>
          <button type="button" class="aa-btn mini${scope === 'live' ? ' primary' : ''}" data-aa-act="set-derby-scope" data-aa-scope="live">📡 实盘同场赛马</button>
          <button type="button" class="aa-btn mini${scope === 'campaign' ? ' primary' : ''}" data-aa-act="set-derby-scope" data-aa-scope="campaign">🕰️ 同题战役擂台</button>
          ${winSelectHtml}
        </div>
        <div class="aa-form-row">
          <button type="button" class="aa-btn mini" data-aa-act="open-campaign-launch" data-aa-check-all="1">🕰️ 发起战役</button>
          <button type="button" class="aa-btn mini" data-aa-act="open-recruit">➕ 招募新对手</button>
        </div>
      </div>
      <div class="aa-chart-wrap">
        <div class="aa-card-hd">
          <div class="aa-legend">
            ${legendItems || '<span class="aa-sub">等待席位净值入轨</span>'}
            ${(benchMode === 'both' || benchMode === 'sh') ? `<span class="aa-leg-item"><i class="aa-leg-swatch is-sh"></i>🐇 上证指数 ${track.sh_latest_pct != null ? pct(track.sh_latest_pct) : '—'}</span>` : ''}
            ${(benchMode === 'both' || benchMode === 'alla') ? `<span class="aa-leg-item"><i class="aa-leg-swatch is-alla"></i>🐇 全A等权 ${track.alla_latest_pct != null ? pct(track.alla_latest_pct) : '—'}</span>` : ''}
          </div>
          <div class="aa-form-row">
            <button type="button" class="aa-btn mini${benchMode === 'both' ? ' primary' : ''}" data-aa-act="set-bench" data-aa-bench="both">双基准兔子</button>
            <button type="button" class="aa-btn mini${benchMode === 'sh' ? ' primary' : ''}" data-aa-act="set-bench" data-aa-bench="sh">仅上证</button>
            <button type="button" class="aa-btn mini${benchMode === 'alla' ? ' primary' : ''}" data-aa-act="set-bench" data-aa-bench="alla">仅全A</button>
          </div>
        </div>
        <canvas class="aa-perf-canvas aa-derby-canvas" data-aa-derby-chart height="240"></canvas>
        <div class="aa-sub aa-mono" data-aa-derby-hover>${esc(hoverText)}</div>
      </div>
    </section>

    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🏆 赛马龙虎榜与自报风控契约分野</h3>
        <span class="aa-sub">按${scope === 'campaign' ? '同题战役累计收益率' : '实盘累计收益率'}实时排名 · 仓位上限长在每只 Agent 自身契约上</span>
      </div>
      ${diversity.summary ? `<div class="aa-diversity-bar ${divCls}">🧭 ${esc(diversity.summary)}</div>` : ''}
      <div class="aa-tbl-wrap">
        <table class="aa-hw-tbl">
          <thead><tr><th>名次</th><th>参赛席位</th><th class="num">当前权益</th><th class="num">累计收益</th><th class="num">跑赢上证</th><th class="num">最大回撤</th><th class="num">平仓胜率</th><th class="num">1R守纪率</th><th>风控契约与风格分野</th><th>观战 / 席位管控</th></tr></thead>
          <tbody>${boardRows}</tbody>
        </table>
      </div>
    </section>

    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">⚔️ 同票交火警报台（物理接盘 · 弃子打脸 · 同票抱团 · 草丛撞车）</h3>
        <div class="aa-form-row">
          ${CF_FILTERS.map(([k, lbl]) => `<button type="button" class="aa-btn mini${cfFilter === k ? ' primary' : ''}" data-aa-act="set-cf-filter" data-aa-cf="${k}">${lbl} (${cfCountByKey[k] || 0})</button>`).join('')}
        </div>
      </div>
      <div class="aa-list">${cfCardsHtml}</div>
    </section>
  `;
}
