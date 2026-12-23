// app/plugins/agent_arena/frontend/derby_view.js · 伙伴副本训练战绩、单场/同场副本净值走势对比与同副本交锋复盘（全自然中文）
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { seatSwatchClass, formatDerbyHoverSummary } from './derby_chart.js?v=0.9.2';
import { labelOfThemeColor, themeColorClass } from './pixel_avatar.js?v=0.9.2';
import { renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';

const STATUS_CN = {
  ONLINE: { text: '🟢 在线', cls: 'is-online' },
  PENDING_CHECKIN: { text: '⏳ 待报到', cls: 'is-pending' },
  SLEEPING: { text: '💤 休眠', cls: 'is-sleeping' },
  PAUSED: { text: '⏸ 休战省流', cls: 'is-paused' },
};

const CF_FILTERS = [
  ['all', '全部交锋'],
  ['head_on', '⚔️ 反手对狙'],
  ['reject_slap', '🎯 弃子打脸'],
  ['co_hold', '🤝 同票抱团'],
];

export function filterCrossfireItems(items, filterKey = 'all') {
  const base = (Array.isArray(items) ? items : []).filter((it) => it && it.category !== 'sentinel_clash');
  return (!filterKey || filterKey === 'all') ? base : base.filter((it) => it.category === filterKey);
}

function renderRankMedal(rank) {
  return rank === 1 ? '🥇 第 1 名' : (rank === 2 ? '🥈 第 2 名' : (rank === 3 ? '🥉 第 3 名' : `第 ${rank} 名`));
}

export function renderDerbyWorkspace(state, derby, opts = {}) {
  const seats = Array.isArray(state?.seats) ? state.seats : [];
  if (!seats.length) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd">
          <h3 class="aa-card-t">🏰 副本训练战绩 · 历史沙箱试炼档案</h3>
          <button type="button" class="aa-btn primary" data-aa-act="open-recruit">➕ 招募首只伙伴席位</button>
        </div>
        <div class="aa-empty"><p>当前尚未招募伙伴席位。招募外部 AI 伙伴后，可发起单宠独闯或多宠同台历史副本训练，并在此复盘历次副本净值走势与交锋战绩。</p></div>
      </section>
    `;
  }

  const benchMode = opts.benchMode || 'both';
  const cfFilter = opts.cfFilter || 'all';
  const spectateUid = opts.spectateUid || '';
  const wins = Array.isArray(derby?.campaign_windows) ? derby.campaign_windows : [];
  const selWin = derby?.selected_window || '';
  const track = derby?.track || {};
  const board = Array.isArray(derby?.leaderboard) ? derby.leaderboard : [];
  const diversity = derby?.diversity || {};
  const allDungeonCf = filterCrossfireItems(derby?.crossfire?.items, 'all');
  const cfItems = filterCrossfireItems(allDungeonCf, cfFilter);
  const hoverText = formatDerbyHoverSummary(track, opts.hoverIdx ?? -1);

  const winSelectHtml = wins.length
    ? `<select class="aa-sel" data-aa-derby-win aria-label="选择历史副本场次">${wins.map((w) => `<option value="${esc(w.window_key)}"${w.window_key === selWin ? ' selected' : ''}>${esc(w.label)}</option>`).join('')}</select>`
    : '<span class="aa-sub">尚无历史副本训练记录（单宠独闯或多宠同台完赛后自动归档）</span>';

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
    const career = r.career || {};
    const isWatching = Boolean(actRep && spectateUid && spectateUid === actRep.replay_uid);
    const campTag = r.campaign_meta
      ? `<span class="aa-sub">${r.campaign_meta.blind_mode ? '🕶️盲测 · ' : ''}第${esc(r.campaign_meta.day_index)}/${esc(r.campaign_meta.campaign_days)}日</span>`
      : (actRep ? `<span class="aa-badge is-up">副本中 ${esc(actRep.day_index)}/${esc(actRep.campaign_days)}日</span>` : '');
    const dojoSuffix = career.dojo_count ? ` · 道场 ${career.dojo_count} 局` : '';
    const careerCntTxt = (career.finished_count || career.active_count)
      ? `完赛 ${career.finished_count || 0} 场${career.active_count ? ` (+${career.active_count}进行中)` : ''}${dojoSuffix}`
      : (career.dojo_count ? `道场 ${career.dojo_count} 局` : '待首训');
    const careerAvgCls = clsSign(career.avg_return_pct, 'aa-up', 'aa-down');
    const careerAvgTxt = career.avg_return_pct != null
      ? `<span class="${careerAvgCls}">均 ${pct(career.avg_return_pct)}</span> · 佳 ${pct(career.best_return_pct)}`
      : '—';

    return `
      <tr>
        <td><strong>${renderRankMedal(r.rank)}</strong></td>
        <td><div class="aa-form-row">${renderPetAvatarImg(resolveChibiSkinId('', r, r.slot_idx), { size: 24 })}<strong>${esc(r.name)}</strong><span class="aa-tc-pill ${themeColorClass(r.theme_color, r.slot_idx)}"><i class="aa-tc-dot ${themeColorClass(r.theme_color, r.slot_idx)}"></i>${esc(r.theme_color_label || labelOfThemeColor(r.theme_color, r.slot_idx))}</span><span class="aa-badge ${st.cls}">${esc(st.text)}</span>${campTag}</div></td>
        <td class="num">${esc(careerCntTxt)}</td>
        <td class="num">${careerAvgTxt}</td>
        <td class="num">${r.participating && r.equity != null ? fmtNum(r.equity, 0) : '<span class="aa-sub">本场未参训</span>'}</td>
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
              : (r.campaign_meta?.replay_uid
                ? `<button type="button" class="aa-btn primary mini" data-aa-act="open-campaign-detail" data-aa-agent="${esc(r.agent_id)}" data-aa-replay-uid="${esc(r.campaign_meta.replay_uid)}">📼 战报回放</button>`
                : `<button type="button" class="aa-btn mini" data-aa-act="select-seat" data-aa-agent="${esc(r.agent_id)}">查看</button>`)}
            <details class="aa-more">
              <summary class="aa-btn mini" title="更多操作">⋯</summary>
              <div class="aa-menu-pop">
                <button type="button" class="aa-menu-item" data-aa-act="select-seat" data-aa-agent="${esc(r.agent_id)}">👁 切至该伙伴页</button>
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

  const cfCountByKey = {
    all: allDungeonCf.length,
    head_on: allDungeonCf.filter((x) => x.category === 'head_on').length,
    reject_slap: allDungeonCf.filter((x) => x.category === 'reject_slap').length,
    co_hold: allDungeonCf.filter((x) => x.category === 'co_hold').length,
  };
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
            <div class="aa-bubble">⚖️ 副本裁判：${esc(it.verdict || '')}</div>
          </article>
        `;
      }).join('')
    : `<div class="aa-empty">${seats.length < 2 ? '单宠副本重点观察上方净值回撤与大盘基准对比；招募 2 只及以上伙伴同场进入同一副本时，将在此记录同票反手买卖与弃子打脸交锋。' : '当前所选副本暂未触发同票交锋；当多只伙伴在同一场历史副本中买卖同一标的或一方买入另一方淘汰股时将自动归档对比。'}</div>`;

  const divCls = diversity.tone === 'warn' ? 'is-warn' : (diversity.tone === 'up' ? 'is-diverse' : '');

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <div class="aa-form-row">
          <h3 class="aa-card-t">📈 副本训练净值走势（对比大盘基准）</h3>
          ${winSelectHtml}
        </div>
        <div class="aa-form-row">
          <button type="button" class="aa-btn primary mini" data-aa-act="open-campaign-launch" data-aa-check-all="1">🎯 发起副本训练</button>
        </div>
      </div>
      <div class="aa-chart-wrap">
        <div class="aa-card-hd">
          <div class="aa-legend">
            ${legendItems || '<span class="aa-sub">发起历史副本推演后在此绘制伙伴副本净值曲线</span>'}
            ${(benchMode === 'both' || benchMode === 'sh') ? `<span class="aa-leg-item"><i class="aa-leg-swatch is-sh"></i>🐇 上证指数 ${track.sh_latest_pct != null ? pct(track.sh_latest_pct) : '—'}</span>` : ''}
            ${(benchMode === 'both' || benchMode === 'alla') ? `<span class="aa-leg-item"><i class="aa-leg-swatch is-alla"></i>🐇 全A等权 ${track.alla_latest_pct != null ? pct(track.alla_latest_pct) : '—'}</span>` : ''}
          </div>
          <div class="aa-form-row">
            <button type="button" class="aa-btn mini${benchMode === 'both' ? ' primary' : ''}" data-aa-act="set-bench" data-aa-bench="both">双基准对比</button>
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
        <h3 class="aa-card-t">🏆 伙伴副本训练战绩榜与风控契约分野</h3>
        <span class="aa-sub">汇总各伙伴累计副本通关成绩与当前所选副本场次排行</span>
      </div>
      ${diversity.summary ? `<div class="aa-diversity-bar ${divCls}">🧭 ${esc(diversity.summary)}</div>` : ''}
      <div class="aa-tbl-wrap">
        <table class="aa-hw-tbl">
          <thead><tr><th>名次</th><th>参训伙伴</th><th class="num">累计副本</th><th class="num">历次均收益 / 最佳</th><th class="num">本场权益</th><th class="num">本场收益</th><th class="num">跑赢上证</th><th class="num">本场回撤</th><th class="num">平仓胜率</th><th class="num">1R守纪率</th><th>风控契约与风格分野</th><th>观战 / 管控</th></tr></thead>
          <tbody>${boardRows}</tbody>
        </table>
      </div>
    </section>

    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">⚔️ 同副本同票交锋复盘（反手对狙 · 弃子打脸 · 同票抱团）</h3>
        <div class="aa-form-row">
          ${CF_FILTERS.map(([k, lbl]) => `<button type="button" class="aa-btn mini${cfFilter === k ? ' primary' : ''}" data-aa-act="set-cf-filter" data-aa-cf="${k}">${lbl} (${cfCountByKey[k] || 0})</button>`).join('')}
        </div>
      </div>
      <div class="aa-list">${cfCardsHtml}</div>
    </section>
  `;
}
