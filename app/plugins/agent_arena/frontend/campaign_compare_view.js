// app/plugins/agent_arena/frontend/campaign_compare_view.js · 同场多宠横向对比视图（同轴净值赛马 + 核心指标对照表 + 联合交锋时间轴）
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { seatSwatchClass } from './derby_chart.js?v=0.9.2';
import { THEME_COLOR_META, THEME_COLOR_ORDER, labelOfThemeColor, resolveThemeColorId, themeColorClass } from './pixel_avatar.js?v=0.9.2';

function normSortKey(pt) {
  const sk = String(pt?.sort_key || '').trim();
  if (sk) return sk;
  const d = String(pt?.date || '').replace(/-/g, '').slice(0, 8);
  const t = String(pt?.time || '15:00').slice(0, 5);
  return d ? `${d} ${t}:00` : '';
}

function labelFromKey(sk, fallback = '') {
  if (fallback) return String(fallback);
  const [d = '', t = ''] = String(sk || '').split(' ');
  const md = d.length === 8 ? `${d.slice(4, 6)}-${d.slice(6, 8)}` : d;
  return `${md} ${t.slice(0, 5)}`.trim();
}

export function buildCompareEquityTrack(siblings) {
  const sibs = Array.isArray(siblings) ? siblings : [];
  const keyLabelMap = new Map();
  const shByKey = new Map();
  const allaByKey = new Map();
  const prepared = sibs.map((s, idx) => {
    const rawPts = (Array.isArray(s?.equity_curve) ? s.equity_curve : [])
      .map((p) => ({ ...p, _sk: normSortKey(p) }))
      .filter((p) => p._sk)
      .sort((a, b) => a._sk.localeCompare(b._sk));
    for (const p of rawPts) {
      if (!keyLabelMap.has(p._sk)) keyLabelMap.set(p._sk, labelFromKey(p._sk, p.label));
      if (p.sh_ret_pct != null && !shByKey.has(p._sk)) shByKey.set(p._sk, Number(p.sh_ret_pct));
      if (p.alla_ret_pct != null && !allaByKey.has(p._sk)) allaByKey.set(p._sk, Number(p.alla_ret_pct));
    }
    return { sib: s, slotIdx: Number(s?.slot_idx ?? idx), pts: rawPts };
  });

  const sortKeys = Array.from(keyLabelMap.keys()).sort();
  if (!sortKeys.length) {
    return { sortKeys: [], labels: [], sh_returns: [], alla_returns: [], sh_latest_pct: null, alla_latest_pct: null, series: [] };
  }
  const labels = sortKeys.map((k) => keyLabelMap.get(k) || labelFromKey(k));
  let curSh = null;
  let curAlla = null;
  const sh_returns = sortKeys.map((k) => { if (shByKey.has(k)) curSh = shByKey.get(k); return curSh; });
  const alla_returns = sortKeys.map((k) => { if (allaByKey.has(k)) curAlla = allaByKey.get(k); return curAlla; });

  const usedColorIds = new Set();
  const series = prepared.map(({ sib, slotIdx, pts }) => {
    let cid = resolveThemeColorId(sib.theme_color, slotIdx);
    if (usedColorIds.has(cid)) {
      cid = THEME_COLOR_ORDER.find((id) => !usedColorIds.has(id)) || cid;
    }
    usedColorIds.add(cid);
    const initCash = Number(sib?.initial_cash || 500000);
    const isActive = String(sib?.status || '').toUpperCase() === 'ACTIVE';
    const maxSk = pts.length ? pts[pts.length - 1]._sk : '';
    let pCursor = 0;
    let curRet = 0;
    let curEq = initCash;
    const returns = [];
    const equities = [];
    for (const sk of sortKeys) {
      while (pCursor < pts.length && pts[pCursor]._sk <= sk) {
        curRet = Number(pts[pCursor].return_pct ?? 0);
        curEq = Number(pts[pCursor].equity ?? initCash);
        pCursor += 1;
      }
      if (!pts.length || (isActive && maxSk && sk > maxSk)) {
        returns.push(null);
        equities.push(null);
      } else {
        returns.push(curRet);
        equities.push(curEq);
      }
    }
    const validRets = returns.filter((v) => v != null);
    const latestRet = sib?.return_pct != null ? Number(sib.return_pct) : (validRets.length ? validRets[validRets.length - 1] : null);
    return {
      agent_id: sib.agent_id,
      agent_name: sib.agent_name || sib.agent_id,
      slot_idx: slotIdx,
      chibi_skin: sib.chibi_skin || '',
      theme_color: sib.theme_color || '',
      resolved_theme_color: cid,
      theme_color_var: THEME_COLOR_META[cid]?.cssVar || '--accent',
      avatar: sib.avatar,
      is_current: Boolean(sib.is_current),
      returns,
      equities,
      latest_return_pct: latestRet,
    };
  });

  return { sortKeys, labels, sh_returns, alla_returns, sh_latest_pct: curSh, alla_latest_pct: curAlla, series };
}

export function formatCompareEquityHoverText(track, hoverIdx = -1, benchMode = 'sh') {
  const labels = Array.isArray(track?.labels) ? track.labels : [];
  const series = Array.isArray(track?.series) ? track.series : [];
  if (!labels.length || !series.length) return '悬停同轴净值图可查看各宠同一时刻收益率、权益与大盘基准对比';
  const eff = (Number.isInteger(hoverIdx) && hoverIdx >= 0 && hoverIdx < labels.length) ? hoverIdx : labels.length - 1;
  const ranked = series
    .map((s) => ({ name: s.agent_name || s.agent_id, ret: s.returns?.[eff], eq: s.equities?.[eff] }))
    .filter((r) => r.ret != null)
    .sort((a, b) => Number(b.ret) - Number(a.ret));
  const bits = [`⏱ ${labels[eff]}`];
  ranked.forEach((r, i) => {
    const medal = i === 0 ? '🥇' : (i === 1 ? '🥈' : (i === 2 ? '🥉' : `#${i + 1}`));
    bits.push(`${medal}${r.name} ${pct(r.ret)}${r.eq != null ? ` (${fmtNum(r.eq, 0)})` : ''}`);
  });
  if ((benchMode === 'both' || benchMode === 'sh') && track?.sh_returns?.[eff] != null) bits.push(`🐇上证 ${pct(track.sh_returns[eff])}`);
  if ((benchMode === 'both' || benchMode === 'alla') && track?.alla_returns?.[eff] != null) bits.push(`🐇全A ${pct(track.alla_returns[eff])}`);
  return bits.join(' ｜ ');
}

export const CMP_CAT_FILTERS = [
  ['all', '全部交锋'],
  ['trade', '🔴🟢 仅看买卖'],
  ['stop_loss', '🛡️ 仅看止损'],
  ['thought', '💭 仅看想法'],
  ['pass_reject', '🎯 淘汰/观望'],
];

const BENCH_OPTS = [
  ['sh', '上证基准'],
  ['both', '双基准'],
  ['alla', '全A基准'],
  ['off', '隐藏基准'],
];

export function matchCompareCatFilter(row, cat) {
  if (!cat || cat === 'all') return true;
  if (cat === 'trade') return Boolean(row.is_trade) || row.category === 'buy' || row.category === 'sell';
  if (cat === 'stop_loss') return row.category === 'stop_loss';
  if (cat === 'thought') return Boolean(row.thought) || row.category === 'milestone';
  if (cat === 'pass_reject') return row.category === 'reject' || row.category === 'pass';
  return row.category === cat;
}

function normTimeHms(raw) {
  const s = String(raw || '').trim();
  const parts = s.split(':');
  if (parts.length >= 2 && /^\d+$/.test(parts[0]) && /^\d+/.test(parts[1])) {
    const h = String(Number(parts[0])).padStart(2, '0');
    const m = parts[1].slice(0, 2).padStart(2, '0');
    const sec = parts[2] && /^\d+/.test(parts[2]) ? parts[2].slice(0, 2).padStart(2, '0') : '00';
    return `${h}:${m}:${sec}`;
  }
  return '09:30:00';
}

function normDate8(raw) {
  const d = String(raw || '').replace(/\D/g, '');
  return d.length >= 8 ? d.slice(0, 8) : '';
}

function rankMedal(rank) {
  return rank === 1 ? '🥇 第 1 名' : (rank === 2 ? '🥈 第 2 名' : (rank === 3 ? '🥉 第 3 名' : `#${rank}`));
}

export function buildUnifiedClashStream(siblings, detailCache, currentDetail = null) {
  const sibs = Array.isArray(siblings) ? siblings : [];
  const merged = [];
  const codeMeta = new Map();
  let loadedCount = 0;

  sibs.forEach((sib, sIdx) => {
    const key = `${sib.agent_id}::${sib.replay_uid}`;
    const det = detailCache?.get?.(key)
      || (currentDetail && currentDetail.agent_id === sib.agent_id && currentDetail.replay_uid === sib.replay_uid ? currentDetail : null);
    if (!det) return;
    loadedCount += 1;
    const slotIdx = Number(sib.slot_idx ?? sIdx);
    const tl = Array.isArray(det.timeline) ? det.timeline : [];
    for (const r of tl) {
      const td = normDate8(r.trade_date || r.at);
      const tm = normTimeHms(r.sim_time || (String(r.at || '').split(' ')[1] || ''));
      const sk = r.sort_key || `${td} ${tm}`;
      const code = String(r.ts_code || '').trim().toUpperCase();
      if (code) {
        if (!codeMeta.has(code)) {
          codeMeta.set(code, { ts_code: code, name: r.stock_name || code, agents: new Set(), count: 0, tradeCount: 0 });
        }
        const cm = codeMeta.get(code);
        if (r.stock_name && cm.name === code) cm.name = r.stock_name;
        cm.agents.add(sib.agent_id);
        cm.count += 1;
        if (r.is_trade) cm.tradeCount += 1;
      }
      merged.push({
        ...r,
        ts_code: code,
        timeline_idx: Number(r.idx ?? 0),
        _sortKey: sk,
        _slotIdx: slotIdx,
        agent_id: sib.agent_id,
        agent_name: sib.agent_name || det.agent_name || sib.agent_id,
        chibi_skin: sib.chibi_skin || '',
        theme_color: sib.theme_color || '',
        avatar: sib.avatar || null,
        replay_uid: sib.replay_uid,
      });
    }
  });

  merged.sort((a, b) => (
    a._sortKey.localeCompare(b._sortKey)
    || (a._slotIdx - b._slotIdx)
    || (a.timeline_idx - b.timeline_idx)
  ));

  const codeList = Array.from(codeMeta.values())
    .map((c) => ({ ts_code: c.ts_code, name: c.name, pet_count: c.agents.size, count: c.count, trade_count: c.tradeCount }))
    .sort((a, b) => (b.pet_count - a.pet_count) || (b.trade_count - a.trade_count) || (b.count - a.count) || a.ts_code.localeCompare(b.ts_code));
  const sharedCodes = codeList.filter((c) => c.pet_count >= 2);
  return { items: merged, codes: codeList, sharedCodes, loadedCount, totalCount: sibs.length };
}

export function renderCampaignCompareBody(rp, siblings) {
  const sibs = Array.isArray(siblings) ? siblings : [];
  const benchMode = rp?.cmpBenchMode || 'sh';
  const catFilter = rp?.cmpFilterCat || 'all';
  const codeFilter = rp?.filterCode || 'all';
  const curAid = rp?.detail?.agent_id || rp?.agentId || '';
  const track = buildCompareEquityTrack(sibs);
  const colorByAid = new Map(track.series.map((x) => [x.agent_id, x.resolved_theme_color || x.theme_color]));
  const hoverTxt = formatCompareEquityHoverText(track, rp?.cmpHoverIdx ?? -1, benchMode);

  const legendHtml = track.series.map((s) => {
    const rCls = clsSign(s.latest_return_pct, 'aa-up', 'aa-down');
    const av = renderPetAvatarImg(resolveChibiSkinId(s.chibi_skin, s, s.slot_idx), { size: 17, themeColor: s.resolved_theme_color || s.theme_color, avatar: s.avatar });
    return `<span class="aa-leg-item">${av}<i class="aa-leg-swatch ${seatSwatchClass(s.slot_idx, s.resolved_theme_color || s.theme_color)}"></i><strong>${esc(s.agent_name)}</strong> <span class="aa-num ${rCls}">${s.latest_return_pct != null ? pct(s.latest_return_pct) : '—'}</span></span>`;
  }).join('');

  const rankedSibs = sibs.slice().sort((a, b) => {
    const ra = a.return_pct != null ? Number(a.return_pct) : -1e9;
    const rb = b.return_pct != null ? Number(b.return_pct) : -1e9;
    if (rb !== ra) return rb - ra;
    const da = a.max_drawdown_pct != null ? Number(a.max_drawdown_pct) : 1e9;
    const db = b.max_drawdown_pct != null ? Number(b.max_drawdown_pct) : 1e9;
    return da - db;
  });

  const tableRowsHtml = rankedSibs.map((s, rIdx) => {
    const slotIdx = Number(s.slot_idx ?? rIdx);
    const isCur = s.agent_id === curAid && s.replay_uid === (rp?.detail?.replay_uid || rp?.replayUid);
    const retCls = clsSign(s.return_pct, 'aa-up', 'aa-down');
    const effColor = colorByAid.get(s.agent_id) || s.theme_color;
    const tcCls = themeColorClass(effColor, slotIdx);
    const av = renderPetAvatarImg(resolveChibiSkinId(s.chibi_skin, s, slotIdx), { size: 22, themeColor: effColor, avatar: s.avatar });
    const pfTxt = s.profit_factor == null ? '—' : `${fmtNum(s.profit_factor, 2)}${s.profit_factor_capped ? '+' : ''}`;
    const violCnt = Number(s.violation_count || 0);
    const violSpan = violCnt > 0 ? `<strong class="aa-warn">${violCnt}</strong>` : '0';
    return `
      <tr class="aa-rep-tr${isCur ? ' is-cur' : ''}" data-aa-act="rep-switch-sibling" data-aa-agent="${esc(s.agent_id)}" data-aa-replay-uid="${esc(s.replay_uid)}">
        <td><strong>${rankMedal(rIdx + 1)}</strong></td>
        <td>
          <div class="aa-form-row">
            ${av}
            <strong>${esc(s.agent_name || s.agent_id)}</strong>
            <span class="aa-tc-pill ${tcCls}"><i class="aa-tc-dot ${tcCls}"></i>${esc(labelOfThemeColor(effColor, slotIdx))}</span>
            <span class="aa-badge">${esc(s.status_label || '已结束')}</span>
            ${isCur ? '<span class="aa-badge is-sleeping">当前焦点</span>' : ''}
          </div>
        </td>
        <td class="num ${retCls}"><strong>${s.return_pct != null ? pct(s.return_pct) : '—'}</strong> <span class="aa-sub">(${fmtNum(s.final_equity, 0)})</span></td>
        <td class="num">${s.max_drawdown_pct != null ? `-${fmtNum(s.max_drawdown_pct, 2)}%` : '—'}</td>
        <td class="num">${s.win_rate_pct != null ? `${fmtNum(s.win_rate_pct, 1)}%` : '—'}</td>
        <td class="num">${pfTxt}</td>
        <td class="num">${s.discipline_1r_rate_pct != null ? `${fmtNum(s.discipline_1r_rate_pct, 0)}%` : '—'}</td>
        <td class="num">${Number(s.trade_count || 0)} / ${Number(s.pass_count || 0)} / ${violSpan}</td>
        <td><button type="button" class="aa-btn ${isCur ? 'primary ' : ''}mini" data-aa-act="rep-switch-sibling" data-aa-agent="${esc(s.agent_id)}" data-aa-replay-uid="${esc(s.replay_uid)}">👤 单宠回放 →</button></td>
      </tr>
    `;
  }).join('');

  const clash = buildUnifiedClashStream(sibs, rp?.detailCache, rp?.detail);
  const sharedSet = new Set(clash.sharedCodes.map((c) => c.ts_code));
  const effCode = (codeFilter === '__shared__' && !sharedSet.size)
    ? 'all'
    : ((codeFilter !== 'all' && codeFilter !== '__shared__' && !clash.codes.some((c) => c.ts_code === codeFilter)) ? 'all' : codeFilter);

  const filteredStream = clash.items.filter((r) => {
    if (!matchCompareCatFilter(r, catFilter)) return false;
    if (effCode === 'all') return true;
    if (effCode === '__shared__') return Boolean(r.ts_code && sharedSet.has(r.ts_code));
    return r.ts_code === effCode;
  });

  const selectOpts = `<option value="all"${effCode === 'all' ? ' selected' : ''}>全部涉猎标的 (${clash.codes.length})</option>`
    + (sharedSet.size ? `<option value="__shared__"${effCode === '__shared__' ? ' selected' : ''}>⚔️ 仅多宠同票交集 (${sharedSet.size})</option>` : '')
    + clash.codes.map((c) => `<option value="${esc(c.ts_code)}"${effCode === c.ts_code ? ' selected' : ''}>${c.pet_count >= 2 ? `⚔️ [${c.pet_count}宠同票] ` : ''}${esc(c.name)} ${esc(c.ts_code)}</option>`).join('');

  const sharedQuickChips = clash.sharedCodes.slice(0, 6).map((c) => (
    `<button type="button" class="aa-btn mini${effCode === c.ts_code ? ' primary' : ''}" data-aa-act="rep-cmp-code" data-aa-code="${esc(c.ts_code)}">⚔️ ${esc(c.name)} (${c.pet_count}宠)</button>`
  )).join('');

  const streamHtml = filteredStream.length
    ? filteredStream.map((r) => {
        const effColor = colorByAid.get(r.agent_id) || r.theme_color;
        const tcCls = themeColorClass(effColor, r._slotIdx);
        const av = renderPetAvatarImg(resolveChibiSkinId(r.chibi_skin, r, r._slotIdx), { size: 18, themeColor: effColor, avatar: r.avatar });
        const bCls = r.tone === 'up' ? 'is-up' : (r.tone === 'down' ? 'is-down' : (r.tone === 'warn' ? 'is-pending' : (r.tone === 'accent' ? 'is-sleeping' : '')));
        const pnlTag = r.realized_pnl != null ? `<span class="aa-num ${clsSign(r.realized_pnl, 'aa-up', 'aa-down')}"><strong>${r.realized_pnl > 0 ? '+' : ''}${fmtNum(r.realized_pnl, 0)} (${pct(r.realized_pnl_pct)})</strong></span>` : '';
        const coBadge = r.ts_code && sharedSet.has(r.ts_code) ? '<span class="aa-badge is-pending">⚔️ 同票</span>' : '';
        return `
          <div class="aa-rep-row" data-aa-act="rep-cmp-jump" data-aa-agent="${esc(r.agent_id)}" data-aa-replay-uid="${esc(r.replay_uid)}" data-aa-idx="${r.timeline_idx}" data-aa-code="${esc(r.ts_code || '')}" tabindex="0" role="button">
            <div class="aa-form-row" style="justify-content:space-between">
              <div class="aa-form-row">
                <span class="aa-mono aa-sub">${esc(r.at)}</span>
                <span class="aa-tc-pill ${tcCls}">${av}<strong>${esc(r.agent_name)}</strong></span>
                <span class="aa-badge ${bCls}">${esc(r.kind)}</span>
                ${r.ts_code ? `<span class="aa-mono"><strong>${esc(r.stock_name || r.ts_code)}</strong> <small class="aa-sub">${esc(r.ts_code)}</small></span>${coBadge}` : ''}
                ${r.price ? `<span class="aa-mono aa-sub">@ ${fmtNum(r.price, 2)}${r.qty ? ` × ${r.qty}股` : ''}</span>` : ''}
                ${pnlTag}
              </div>
              <span class="aa-sub aa-mono">${r.return_pct != null ? `${pct(r.return_pct)} · ` : ''}定位单宠 #${r.timeline_idx + 1} →</span>
            </div>
            ${r.detail ? `<div class="aa-sub">${esc(r.detail)}</div>` : ''}
            ${r.thesis ? `<div class="aa-sub">📝 理由：${esc(r.thesis)}</div>` : ''}
            ${r.thought ? `<div class="aa-bubble">💭 “${esc(r.thought)}”</div>` : ''}
          </div>
        `;
      }).join('')
    : `<div class="aa-empty">${rp?.cmpLoadingPeers ? '⏳ 正在汇总同场伙伴逐笔轨迹…' : '当前筛选条件下无匹配的跨宠交锋记录。'}</div>`;

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">📈 同场多宠同轴净值赛马叠加图</h3>
        <div class="aa-form-row">
          ${BENCH_OPTS.map(([k, lbl]) => `<button type="button" class="aa-btn mini${benchMode === k ? ' primary' : ''}" data-aa-act="rep-cmp-bench" data-aa-bench="${k}">${lbl}</button>`).join('')}
        </div>
      </div>
      <div class="aa-chart-wrap">
        <div class="aa-legend">
          ${legendHtml}
          ${(benchMode === 'both' || benchMode === 'sh') ? `<span class="aa-leg-item"><i class="aa-leg-swatch is-sh"></i>🐇 上证指数 ${track.sh_latest_pct != null ? pct(track.sh_latest_pct) : '—'}</span>` : ''}
          ${(benchMode === 'both' || benchMode === 'alla') ? `<span class="aa-leg-item"><i class="aa-leg-swatch is-alla"></i>🐇 全A等权 ${track.alla_latest_pct != null ? pct(track.alla_latest_pct) : '—'}</span>` : ''}
        </div>
        <canvas class="aa-perf-canvas aa-derby-canvas" data-aa-rep-cmp-chart height="250"></canvas>
        <div class="aa-sub aa-mono" data-aa-rep-cmp-hover>${esc(hoverTxt)}</div>
      </div>
    </section>

    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🏆 同场核心指标横向对比表</h3>
        <span class="aa-sub">点击任一伙伴行或右侧按钮可直接切入单宠逐笔回放</span>
      </div>
      <div class="aa-tbl-wrap">
        <table class="aa-hw-tbl">
          <thead>
            <tr>
              <th>名次</th><th>参战伙伴</th><th class="num">最终收益 (权益)</th><th class="num">最大回撤</th>
              <th class="num">平仓胜率</th><th class="num">盈亏比 (PF)</th><th class="num">1R 守纪率</th>
              <th class="num">成交 / 观望 / 违纪</th><th>单宠视角</th>
            </tr>
          </thead>
          <tbody>${tableRowsHtml}</tbody>
        </table>
      </div>
    </section>

    <section class="aa-card">
      <div class="aa-card-hd">
        <div class="aa-form-row">
          <h3 class="aa-card-t">⚔️ 联合决策与成交交锋流 (${filteredStream.length})</h3>
          ${rp?.cmpLoadingPeers
            ? `<span class="aa-badge is-pending">⏳ 并行装载伙伴明细 ${clash.loadedCount}/${clash.totalCount}…</span>`
            : (clash.loadedCount < clash.totalCount
              ? `<span class="aa-badge is-paused">⚠️ 已装载 ${clash.loadedCount}/${clash.totalCount} 宠明细</span><button type="button" class="aa-btn warn mini" data-aa-act="rep-cmp-retry">↻ 重试补齐</button>`
              : `<span class="aa-badge is-online">✓ 已汇总 ${clash.loadedCount} 宠全量轨迹 · 点击记录直达单宠时刻</span>`)}
        </div>
        <select class="aa-sel" data-aa-rep-code-filter aria-label="按标的过滤联合交锋流">${selectOpts}</select>
      </div>
      <div class="aa-form-row">
        ${CMP_CAT_FILTERS.map(([k, lbl]) => `<button type="button" class="aa-btn mini${catFilter === k ? ' primary' : ''}" data-aa-act="rep-cmp-cat" data-aa-cat="${k}">${lbl}</button>`).join('')}
        ${sharedSet.size ? `<button type="button" class="aa-btn mini${effCode === '__shared__' ? ' primary' : ''}" data-aa-act="rep-cmp-code" data-aa-code="${effCode === '__shared__' ? 'all' : '__shared__'}">🤝 多宠同票 (${sharedSet.size})</button>${sharedQuickChips}` : ''}
      </div>
      <div class="aa-rep-list">${streamHtml}</div>
    </section>
  `;
}
