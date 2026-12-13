// 模拟道场 · 嵌入式 K线 v2 右侧训练控制台（customDrawer 320px，支持单图与分屏常驻）
import {
  LOGIC_TAGS, buildSparklineSvg, esc, fmtDate, fmtMoney, fmtNum, fmtPct,
  normalizeCode, numOrNull, renderMarkdownSafe, signCls, stockLinkHtml,
} from './helpers.js';

export const FALLBACK_SCENARIOS = Object.freeze([
  { id: 'random_blind', icon: '🎲', title: '随机双盲', desc: '全周期高流动标的盲考' },
  { id: 'ice_rebound', icon: '🧊', title: '冰点反核', desc: '情绪冰点捕捉反核先手' },
  { id: 'mainline_divergence', icon: '🔥', title: '主线分歧', desc: '主线首次大分歧弱转强' },
  { id: 'trend_hold', icon: '🚀', title: '主升格局', desc: '趋势主升防卖飞训练' },
  { id: 'high_fade', icon: '⚠️', title: '高位退潮', desc: '学会 PASS 空仓拿高分' },
  { id: 'mistake_retest', icon: '📓', title: '错题重考', desc: '历史错题双盲再战' },
  { id: 'mainline_seat', icon: '👑', title: '多票卡位', desc: '同屏选真龙快进5日' },
]);

export function renderSeatArenaHtml(session, seatAlloc, rv) {
  const cands = Array.isArray(session && session.candidates) ? session.candidates : [];
  const totalPct = Object.values(seatAlloc || {}).reduce((a, b) => a + Number(b || 0), 0);
  const rankMap = new Map();
  if (rv && Array.isArray(rv.ranking)) rv.ranking.forEach((r) => rankMap.set(r.candidate_id, r));
  return '<div class="sim-toolbar"><span class="sim-pill up">👑 主线多票卡位</span>'
    + '<b>' + esc((session && session.display_sector) || (rv && rv.sector_name) || '匿名主线启动日') + '</b>'
    + '<span class="sim-muted">已分配 <b class="sim-mono">' + totalPct + '%</b> / 100%</span>'
    + '<div style="margin-left:auto;display:flex;gap:6px">'
    + (!rv
      ? '<button type="button" class="sim-btn primary mini" data-seat-act="submit">⚡ 确认选龙，快进5日验真</button>'
      : '<button type="button" class="sim-btn warn mini" data-seat-act="mistake">📥 收入错题本</button><button type="button" class="sim-btn primary mini" data-seat-act="again">🔁 再战卡位</button>')
    + '<button type="button" class="sim-btn mini" data-seat-act="back">← 返回单票 K 线道场</button></div></div>'
    + '<div class="sim-seat-grid">' + cands.map((c) => {
      const cid = c.candidate_id || c.alias;
      const alloc = Number((seatAlloc && seatAlloc[cid]) || 0);
      const rk = rankMap.get(cid);
      const isWin = Boolean(rk && rk.is_dragon);
      const fwd = rk ? rk.forward_5d_pct : c.forward_5d_pct;
      return '<div class="sim-seat-card' + (isWin ? ' winner' : (alloc > 0 ? ' picked' : '')) + '">'
        + '<div style="display:flex;justify-content:space-between;gap:6px"><b>'
        + (rv && (rk || c).ts_code ? stockLinkHtml((rk || c).ts_code, (rk || c).name || cid) : esc(c.display_name || c.alias)) + '</b>'
        + (isWin ? '<span class="sim-pill up">🐉 真龙</span>' : '<span class="sim-pill accent">第' + esc(c.sector_rank ?? '—') + '</span>') + '</div>'
        + buildSparklineSvg((c.mini_bars || []).map((b) => Number(b.c ?? b.close ?? 0)), { height: 50 })
        + '<div class="sim-mono" style="display:flex;justify-content:space-between;font-size:0.7rem"><span>当日 <b class="' + signCls(c.day_pct) + '">' + fmtPct(c.day_pct, 1) + '</b></span><span>量比 <b>' + fmtNum(c.vol_ratio, 2) + '</b></span></div>'
        + (rv ? '<div class="sim-mono" style="font-size:0.72rem">5日 <b class="' + signCls(fwd) + '">' + fmtPct(fwd) + '</b></div>'
          : '<div class="sim-chips-wrap">' + [0, 25, 50, 100].map((p) => '<button type="button" class="sim-chip' + (alloc === p ? ' on' : '') + '" data-seat="' + esc(cid) + '" data-pct="' + p + '">' + (p ? (p + '%') : '弃权') + '</button>').join('') + '</div>')
        + '</div>';
    }).join('') + '</div>';
}

function condLabel(type) {
  const map = {
    take_profit: '止盈', stop_loss: '止损', trailing_sell: '移动止盈',
    breakout_buy: '突破买', ma5_break: '破MA5',
  };
  return map[type] || type || '条件';
}

export function createDojoConsole({ getModel, actions }) {
  let rootEl = null;
  let hostApi = null;
  let searchTimer = null;
  let searchSeq = 0;
  let searchItems = [];
  let pickedCode = '';
  let pickedName = '';
  let pickedDate = '';
  let htmlCache = Object.create(null);

  function setSlotHtml(slotName, html) {
    if (!rootEl) return;
    if (htmlCache[slotName] === html) return;
    htmlCache[slotName] = html;
    const node = rootEl.querySelector('[data-dc-slot="' + slotName + '"]');
    if (node) node.innerHTML = html;
  }

  function closeDropdown() {
    const dd = rootEl && rootEl.querySelector('[data-dc="dd"]');
    if (dd) { dd.hidden = true; dd.innerHTML = ''; }
  }

  async function runStockSearch(query) {
    const q = String(query || '').trim();
    const seq = ++searchSeq;
    const dd = rootEl && rootEl.querySelector('[data-dc="dd"]');
    if (!dd) return;
    if (!q) { searchItems = []; closeDropdown(); return; }
    try {
      let res = await fetch('/api/shell/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ q, limit: 10 }),
      });
      if (!res.ok && (res.status === 404 || res.status === 405)) {
        res = await fetch('/api/shell/search?q=' + encodeURIComponent(q) + '&limit=10', { cache: 'no-store' });
      }
      const data = res.ok ? await res.json() : null;
      if (seq !== searchSeq) return;
      searchItems = ((data && data.stocks) || []).slice(0, 10);
      if (!searchItems.length) {
        dd.innerHTML = '<div class="sim-empty-inline" style="padding:8px">无匹配股票/ETF，可直接输入6位代码</div>';
      } else {
        dd.innerHTML = searchItems.map((it, idx) => '<button type="button" class="sim-dc-dd-row" data-pick-idx="' + idx + '">'
          + '<span><b>' + esc(it.name || it.code) + '</b></span>'
          + '<span class="sim-mono sim-muted">' + esc(it.code) + '</span></button>').join('');
      }
      dd.hidden = false;
    } catch (err) {
      if (seq === searchSeq) closeDropdown();
    }
  }

  function renderRevealHtml(m) {
    const rv = m.revealData;
    const s = m.session;
    if (!rv || !s || !s.revealed) return '';
    const grade = String(rv.grade || 'B').toUpperCase();
    const b = rv.benchmarks || {};
    const userPct = numOrNull(b.user_return_pct ?? rv.return_pct) ?? 0;
    const rows = [
      { label: '你的操作收益', val: userPct },
      b.buy_and_hold_pct != null ? { label: '买入持有 B&H', val: Number(b.buy_and_hold_pct) } : null,
      b.ma5_stop_pct != null ? { label: '破MA5 基准', val: Number(b.ma5_stop_pct) } : null,
      b.mistake_orig_pnl_pct != null ? { label: '错题原操作', val: Number(b.mistake_orig_pnl_pct) } : null,
    ].filter(Boolean);
    const maxAbs = Math.max(5, ...rows.map((r) => Math.abs(r.val || 0)));
    const alphaBh = numOrNull(b.alpha_vs_bh_pct);
    const sum = rv.summary || {};
    const excerpt = (rv.daily_review && rv.daily_review.excerpt) || '';

    return '<section class="sim-dc-rev">'
      + '<div style="display:flex;align-items:center;gap:9px">'
      + '  <div class="sim-grade-badge grade-' + esc(grade) + '">' + esc(grade) + '</div>'
      + '  <div style="min-width:0;flex:1">'
      + '    <div style="font-weight:750;color:var(--fg-strong);display:flex;align-items:center;gap:5px;flex-wrap:wrap">'
      + (rv.ts_code ? stockLinkHtml(rv.ts_code, (rv.name || rv.ts_code) + ' ' + rv.ts_code) : esc(rv.name || '揭晓'))
      + (rv.quadrant ? ('<span class="sim-pill accent">' + esc(rv.quadrant) + '</span>') : '')
      + '    </div>'
      + '    <div class="sim-mono sim-muted" style="font-size:0.67rem">' + fmtDate(rv.start_date) + ' → ' + fmtDate(rv.current_date || rv.end_date)
      + (rv.score != null ? (' · ' + fmtNum(rv.score, 1) + '分') : '') + '</div>'
      + '  </div></div>'
      + '<div class="sim-bench-bars">'
      + rows.map((r) => '<div class="sim-bench-row"><span>' + esc(r.label) + '</span>'
        + '<div class="sim-bar-track"><div class="sim-bar-fill ' + (r.val >= 0 ? 'is-up' : 'is-ok') + '" style="width:'
        + Math.min(100, Math.round((Math.abs(r.val) / maxAbs) * 100)) + '%"></div></div>'
        + '<b class="sim-mono ' + signCls(r.val) + '" style="text-align:right">' + fmtPct(r.val) + '</b></div>').join('')
      + '</div>'
      + '<div class="sim-dc-row" style="font-size:0.68rem">'
      + (alphaBh != null ? ('<span class="sim-pill ' + (alphaBh >= 0 ? 'up' : 'down') + '">较B&H ' + fmtPct(alphaBh) + '</span>') : '')
      + (sum.avg_mae_pct != null ? ('<span class="sim-pill">MAE ' + fmtPct(sum.avg_mae_pct, 1) + '</span>') : '')
      + (sum.avg_mfe_pct != null ? ('<span class="sim-pill">MFE ' + fmtPct(sum.avg_mfe_pct, 1) + '</span>') : '')
      + '</div>'
      + (rv.diagnosis ? ('<div class="sim-muted" style="font-size:0.71rem;line-height:1.5">' + esc(rv.diagnosis) + '</div>') : '')
      + (excerpt ? ('<details class="sim-dc-det"><summary>📝 历史《日复盘》摘录</summary>' + renderMarkdownSafe(excerpt) + '</details>') : '')
      + '<div class="sim-dc-grid2">'
      + '  <button type="button" class="sim-btn warn mini" data-dc-act="save-mistake">📥 收入错题本</button>'
      + '  <button type="button" class="sim-btn primary mini" data-dc-act="next-random">🎲 下一题 (R)</button>'
      + '</div></section>';
  }

  function renderViewHtml(m) {
    const v = m.trainView || 'kline';
    const isIntraOrSplit = v === 'intraday' || v === 'split';
    const bp = Number(m.basePosPct || 0);
    const tc = (m.session && m.session.t_cost) || null;
    let tHtml = '';
    if (tc && tc.enabled) {
      const deltaPct = numOrNull(tc.cost_delta_pct);
      const tPnl = numOrNull(tc.t_pnl) ?? 0;
      const tAlpha = numOrNull(tc.t_alpha_pct);
      tHtml = '<div class="sim-dc-tbox">'
        + '<div class="sim-dc-hd"><span>💰 50%底仓做T 实时战报</span><span class="sim-mono ' + signCls(tPnl) + '">' + (tPnl > 0 ? '+' : '') + fmtMoney(tPnl, false) + '</span></div>'
        + '<div class="sim-dc-row sim-mono" style="justify-content:space-between">'
        + '  <span>原成本 <b>' + fmtNum(tc.init_cost, 2) + '</b> → 现摊薄 <b class="sim-accent">' + fmtNum(tc.effective_cost, 2) + '</b></span>'
        + '</div>'
        + '<div class="sim-dc-row sim-mono" style="justify-content:space-between">'
        + '  <span>降本幅度 <b class="' + (deltaPct != null && deltaPct <= 0 ? 'sim-up' : 'sim-down') + '">'
        + (tc.cost_delta != null ? ((tc.cost_delta > 0 ? '+' : '') + fmtNum(tc.cost_delta, 2) + ' (' + fmtPct(deltaPct) + ')') : '—') + '</b></span>'
        + '  <span>做T超额 <b class="' + signCls(tAlpha) + '">' + fmtPct(tAlpha) + '</b></span>'
        + '</div></div>';
    }
    return '<section class="sim-dc-sec">'
      + '<div class="sim-dc-hd"><span>🖥 训练视图模式</span>'
      + '<span class="sim-muted sim-mono">' + (m.session ? ('Day ' + (m.session.day_index || 1) + '/' + (m.session.total_days || 20)) : '就绪') + '</span></div>'
      + '<div class="sim-dc-seg">'
      + '  <button type="button" class="sim-btn mini' + (v === 'kline' ? ' primary' : '') + '" data-dc-view="kline">日K训练</button>'
      + '  <button type="button" class="sim-btn mini' + (v === 'intraday' ? ' primary' : '') + '" data-dc-view="intraday">分时图训练</button>'
      + '  <button type="button" class="sim-btn mini' + (v === 'split' ? ' primary' : '') + '" data-dc-view="split">日K+分时双屏</button>'
      + '</div>'
      + (isIntraOrSplit
        ? ('<div class="sim-dc-seg2">'
          + '<button type="button" class="sim-btn mini' + (bp <= 0 ? ' on' : '') + '" data-dc-basepos="0" title="09:30 空仓起手狙击">🎯 空仓狙击</button>'
          + '<button type="button" class="sim-btn mini' + (bp > 0 ? ' on' : '') + '" data-dc-basepos="50" title="预配 50% 隔夜可卖底仓练高抛低吸">⚖ 50%底仓做T</button>'
          + '</div>')
        : '')
      + tHtml
      + '</section>';
  }

  function renderTransportHtml(m) {
    const s = m.session;
    const done = !s || Boolean(s.revealed);
    const busy = !!m.busy;
    const isIntra = m.trainView === 'intraday' || m.trainView === 'split';
    const step1Lbl = isIntra ? '→ +1m' : '→ +1日';
    const step10Lbl = isIntra ? 'Shift+→ +10m' : 'Shift+→ +5日';
    const cps = (s && Array.isArray(s.checkpoints)) ? s.checkpoints : [];
    const lastCp = cps.length ? cps[cps.length - 1] : null;
    const playing = Boolean(m.autoPlay || m.turboActive);

    return '<section class="sim-dc-sec">'
      + '<div class="sim-dc-hd"><span>⏯ 推演播控</span>'
      + '<div class="sim-dc-row">'
      + (m.turboActive ? '<span class="sim-dc-turbo">⚡ TURBO</span>' : '')
      + '<span class="sim-mono sim-muted">' + esc(s ? String(s.sim_time || '15:00').slice(0, 5) : '--:--') + '</span>'
      + '</div></div>'
      + '<div class="sim-dc-grid2">'
      + '  <button type="button" class="sim-btn primary mini" data-dc-act="step1"' + (busy || done ? ' disabled' : '') + '>' + step1Lbl + '</button>'
      + '  <button type="button" class="sim-btn mini" data-dc-act="step10"' + (busy || done ? ' disabled' : '') + '>' + step10Lbl + '</button>'
      + '</div>'
      + '<div class="sim-dc-row">'
      + '  <button type="button" class="sim-btn mini' + (playing ? ' warn' : '') + '" style="flex:1" data-dc-act="toggle-play"' + (done ? ' disabled' : '') + ' title="短按 Space 播停 · 长按 Space 极速 Turbo">'
      + (playing ? '⏸ 暂停 (Space)' : '▶ 播停 (Space)') + '</button>'
      + '  <button type="button" class="sim-btn mini sim-mono" data-dc-act="cycle-speed" title="切换自动播放倍速">' + (m.autoSpeed || 1) + 'x</button>'
      + '  <button type="button" class="sim-btn mini' + (m.turboActive ? ' warn' : '') + '" data-dc-act="turbo-toggle"' + (done ? ' disabled' : '') + ' title="长按 Space 也可触发极速 Turbo">⚡</button>'
      + '</div>'
      + '<div class="sim-dc-grid3">'
      + '  <button type="button" class="sim-btn mini" data-dc-act="checkpoint"' + (busy || done ? ' disabled' : '') + ' title="快捷键 P 保存当前进度快照">💾 存档 (P)</button>'
      + '  <button type="button" class="sim-btn mini" data-dc-act="restore"' + (busy || !cps.length ? ' disabled' : '') + ' title="' + esc(lastCp ? ('回档至：' + lastCp.label) : '暂无存档点') + '">↩ 回档' + (cps.length ? ('(' + cps.length + ')') : '') + '</button>'
      + '  <button type="button" class="sim-btn ' + (done ? '' : 'warn') + ' mini" data-dc-act="reveal"' + (busy || done ? ' disabled' : '') + '>' + (done ? '🔓 已揭晓' : '🔓 揭晓') + '</button>'
      + '</div></section>';
  }

  function renderTradeHtml(m) {
    const s = m.session;
    const done = !s || Boolean(s.revealed);
    const busy = !!m.busy;
    const acct = (s && s.account) || {};
    const pos = (s && s.position) || null;
    const posQty = Number((pos && pos.qty) || 0);
    const availQty = Number((pos && pos.available_qty) || 0);
    const eq = numOrNull(acct.equity) ?? m.initCash ?? 500000;
    const retPct = numOrNull(acct.return_pct) ?? 0;
    const env = (s && s.env_hud) || {};
    const regState = env.regime_state || '未知';
    const conds = (s && Array.isArray(s.cond_orders))
      ? s.cond_orders.filter((c) => String(c.status || 'ACTIVE').toUpperCase() === 'ACTIVE')
      : [];

    return '<div class="sim-dc-kpi">'
      + '  <div><div class="sim-muted">净值 / 收益</div><div class="sim-mono"><b>' + fmtMoney(eq) + '</b> <span class="' + signCls(retPct) + '">' + fmtPct(retPct) + '</span></div></div>'
      + '  <div><div class="sim-muted">持仓 / 可卖</div><div class="sim-mono">'
      + (posQty > 0
        ? ('<b>' + posQty + '</b> / <span class="' + (availQty > 0 ? 'sim-down' : 'sim-warn') + '">' + (availQty > 0 ? availQty : 'T+1锁') + '</span>')
        : '<span class="sim-muted">空仓</span>')
      + '</div></div>'
      + (posQty > 0
        ? ('<div><div class="sim-muted">均价 / 现价</div><div class="sim-mono">' + fmtNum(pos.avg_cost) + ' / ' + fmtNum(pos.last_price) + '</div></div>'
          + '<div><div class="sim-muted">持仓浮盈</div><div class="sim-mono ' + signCls(pos.pnl_pct) + '"><b>' + fmtPct(pos.pnl_pct) + '</b> (' + fmtMoney(pos.pnl, false) + ')</div></div>')
        : '')
      + '</div>'
      + '<div class="sim-dc-row">'
      + '  <span class="sim-pill ' + (regState === '多' ? 'up' : (regState === '空' ? 'down' : 'warn')) + '">AMV ' + esc(regState) + '</span>'
      + '  <span class="sim-pill accent">情绪 ' + esc(env.sentiment_stage || '—') + '</span>'
      + (env.position_cap_pct != null ? ('<span class="sim-pill warn">红线 ' + env.position_cap_pct + '%</span>') : '')
      + '</div>'
      + '<div class="sim-chips-wrap">'
      + LOGIC_TAGS.map((t) => '<button type="button" class="sim-chip' + (m.selectedLogic === t.id ? ' on' : '') + '" data-dc-logic="' + esc(t.id) + '" title="' + esc(t.hint) + '">' + esc(t.label) + '</button>').join('')
      + '</div>'
      + (m.pendingConfirm
        ? ('<div style="padding:7px;border-radius:var(--radius-sm);background:var(--danger-bg);border:1px solid var(--danger);font-size:0.71rem">'
          + '<b class="sim-danger">🚨 纪律红线拦截：</b>' + ((m.pendingConfirm.discipline && m.pendingConfirm.discipline.flags) || []).map((f) => esc(f.label || f.code)).join(' · ')
          + '<div class="sim-dc-grid2" style="margin-top:5px">'
          + '<button type="button" class="sim-btn mini" data-dc-act="cancel-confirm">返回设止损</button>'
          + '<button type="button" class="sim-btn danger mini" data-dc-act="force-order">仍强制执行</button></div></div>')
        : '')
      + '<div class="sim-dc-grid3">'
      + '  <button type="button" class="sim-btn buy mini" data-dc-ord="BUY:0.25"' + (busy || done ? ' disabled' : '') + '>买 25%</button>'
      + '  <button type="button" class="sim-btn buy mini" data-dc-ord="BUY:0.5"' + (busy || done ? ' disabled' : '') + '>买 50% (B)</button>'
      + '  <button type="button" class="sim-btn buy mini" data-dc-ord="BUY:1"' + (busy || done ? ' disabled' : '') + '>全仓买</button>'
      + '</div>'
      + '<div class="sim-dc-grid3">'
      + '  <button type="button" class="sim-btn sell mini" data-dc-ord="SELL:0.5"' + (busy || done || availQty <= 0 ? ' disabled' : '') + '>卖 50% (S)</button>'
      + '  <button type="button" class="sim-btn sell mini" data-dc-ord="SELL:1"' + (busy || done || availQty <= 0 ? ' disabled' : '') + '>全平 (F)</button>'
      + '  <button type="button" class="sim-btn mini" data-dc-act="pass"' + (busy || done ? ' disabled' : '') + '>🛑 PASS</button>'
      + '</div>'
      + (conds.length
        ? ('<div style="display:flex;flex-direction:column;gap:4px">'
          + '<div class="sim-muted" style="font-size:0.68rem">活动止盈/止损单（图上拖成本线可新增）</div>'
          + conds.map((c) => '<div class="sim-dc-cond"><span><b class="' + (c.type === 'take_profit' ? 'sim-up' : 'sim-down') + '">'
            + esc(condLabel(c.type)) + '</b> <span class="sim-mono">' + fmtNum(c.trigger_price, 2) + ' × ' + (c.qty || 0) + '</span></span>'
            + '<button type="button" class="sim-btn danger mini" data-dc-cancel-cond="' + esc(c.cond_id) + '">✕</button></div>').join('')
          + '</div>')
        : '<div class="sim-muted" style="font-size:0.67rem">💡 持仓时可直接在图上拖动成本胶囊：向上设止盈、向下设止损</div>');
  }

  function renderScenariosHtml(m) {
    const list = Array.isArray(m.scenarios) ? m.scenarios : [];
    return '<div class="sim-chips-wrap">'
      + list.map((sc) => '<button type="button" class="sim-chip' + (m.session && m.session.scenario === sc.id ? ' on' : '')
        + '" data-dc-scen="' + esc(sc.id) + '" title="' + esc(sc.desc || '') + '">'
        + esc(sc.icon || '🥋') + ' ' + esc(sc.title) + '</button>').join('')
      + '</div>';
  }

  function render() {
    if (!rootEl) return;
    const m = getModel();
    const blindCk = rootEl.querySelector('[data-dc="blind"]');
    if (blindCk) blindCk.checked = !!m.blindMode;
    const flatCk = rootEl.querySelector('[data-dc="filter-flat"]');
    if (flatCk) flatCk.checked = !!m.filterFlat;
    const slInp = rootEl.querySelector('[data-dc="sl"]');
    if (slInp && typeof document !== 'undefined' && document.activeElement !== slInp && slInp.value !== String(m.stopLossInput || '')) {
      slInp.value = String(m.stopLossInput || '');
    }
    setSlotHtml('reveal', renderRevealHtml(m));
    setSlotHtml('view', renderViewHtml(m));
    setSlotHtml('transport', renderTransportHtml(m));
    setSlotHtml('trade', renderTradeHtml(m));
    setSlotHtml('scenarios', renderScenariosHtml(m));
  }

  function startPickedStock() {
    const rawInp = rootEl && rootEl.querySelector('[data-dc="search"]');
    const dateInp = rootEl && rootEl.querySelector('[data-dc="date"]');
    const rawTxt = String((rawInp && rawInp.value) || '').trim();
    const code = pickedCode || normalizeCode(rawTxt.split(/\s+/)[0] || '');
    const dIso = String((dateInp && dateInp.value) || pickedDate || '').trim();
    const d8 = dIso.replace(/\D/g, '').slice(0, 8);
    closeDropdown();
    if (!code) {
      actions.onNextRandom();
      return;
    }
    actions.onStartFreeStock({ tsCode: code, name: pickedName, startDate: d8 || null });
  }

  function mount(el, hApi) {
    rootEl = el;
    hostApi = hApi;
    htmlCache = Object.create(null);
    const m = getModel();

    el.innerHTML = '<div class="sim-dc">'
      + '<section class="sim-dc-sec">'
      + '  <div class="sim-dc-hd"><span>🎯 自由选股 & 盲测模式</span>'
      + '    <button type="button" class="sim-btn primary mini" data-dc-act="next-random" title="快捷键 R 秒切下一只">🎲 换一票 (R)</button></div>'
      + '  <div class="sim-dc-row">'
      + '    <div class="sim-dc-search">'
      + '      <input type="text" class="sim-inp" data-dc="search" placeholder="搜任意 A股/ETF 代码或简称…" autocomplete="off" spellcheck="false" />'
      + '      <div class="sim-dc-dd" data-dc="dd" hidden></div>'
      + '    </div>'
      + '  </div>'
      + '  <div class="sim-dc-row">'
      + '    <input type="date" class="sim-inp sim-mono" data-dc="date" style="flex:1" title="可选历史起始日（留空自动挑窗口）" />'
      + '    <button type="button" class="sim-btn mini" data-dc-act="start-custom">开练此票</button>'
      + '  </div>'
      + '  <div class="sim-dc-row" style="justify-content:space-between">'
      + '    <label class="sim-chk"><input type="checkbox" data-dc="blind"' + (m.blindMode ? ' checked' : '') + ' /><span>👁 双盲遮罩</span></label>'
      + '    <label class="sim-chk"><input type="checkbox" data-dc="filter-flat"' + (m.filterFlat ? ' checked' : '') + ' /><span>过滤僵尸横盘</span></label>'
      + '  </div>'
      + '  <details class="sim-dc-det"><summary>📚 专项场景 / 错题重考 / 多票卡位</summary><div data-dc-slot="scenarios"></div></details>'
      + '</section>'
      + '<div data-dc-slot="reveal"></div>'
      + '<div data-dc-slot="view"></div>'
      + '<div data-dc-slot="transport"></div>'
      + '<section class="sim-dc-sec">'
      + '  <div class="sim-dc-hd"><span>⚔ 闪电操盘 & 1R 风控</span><span class="sim-muted">键 1-5 切标签</span></div>'
      + '  <div class="sim-dc-row">'
      + '    <input type="number" step="0.01" class="sim-inp sim-mono" style="flex:1" data-dc="sl" placeholder="1R 止损价（实时画线）" value="' + esc(m.stopLossInput || '') + '" />'
      + '    <button type="button" class="sim-btn mini" data-dc-slpct="0.95">-5%</button>'
      + '    <button type="button" class="sim-btn mini" data-dc-slpct="0.93">-7%</button>'
      + '    <button type="button" class="sim-btn mini" data-dc-slpct="0" title="清除止损预览线">清</button>'
      + '  </div>'
      + '  <div data-dc-slot="trade" style="display:flex;flex-direction:column;gap:6px"></div>'
      + '</section>'
      + '</div>';

    const searchInp = el.querySelector('[data-dc="search"]');
    const dateInp = el.querySelector('[data-dc="date"]');
    const blindCk = el.querySelector('[data-dc="blind"]');
    const flatCk = el.querySelector('[data-dc="filter-flat"]');
    const slInp = el.querySelector('[data-dc="sl"]');

    const onSearchInput = () => {
      pickedCode = '';
      pickedName = '';
      if (searchTimer) clearTimeout(searchTimer);
      const val = searchInp.value.trim();
      searchTimer = setTimeout(() => runStockSearch(val), 160);
    };
    const onSearchKey = (ev) => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        if (searchItems.length && !pickedCode) {
          pickedCode = searchItems[0].code;
          pickedName = searchItems[0].name || searchItems[0].code;
          searchInp.value = pickedName + ' (' + pickedCode + ')';
        }
        startPickedStock();
      } else if (ev.key === 'Escape') {
        closeDropdown();
      }
    };
    const onDateChange = () => { pickedDate = dateInp.value; };
    const onBlindChange = () => { actions.onToggleBlind(!!blindCk.checked); };
    const onFlatChange = () => { actions.onToggleFilterFlat(!!flatCk.checked); };
    const onSlInput = () => { actions.onStopLossChange(slInp.value); };

    const onClick = (ev) => {
      const pickRow = ev.target.closest('[data-pick-idx]');
      if (pickRow) {
        const it = searchItems[Number(pickRow.dataset.pickIdx)];
        if (it && it.code) {
          pickedCode = it.code;
          pickedName = it.name || it.code;
          if (searchInp) searchInp.value = pickedName + ' (' + pickedCode + ')';
          closeDropdown();
          startPickedStock();
        }
        return;
      }
      if (!ev.target.closest('.sim-dc-search')) closeDropdown();
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline) return;
      if (btn.dataset.dcView) { actions.onSwitchView(btn.dataset.dcView); return; }
      if (btn.dataset.dcBasepos != null) { actions.onToggleBasePos(Number(btn.dataset.dcBasepos)); return; }
      if (btn.dataset.dcLogic) { actions.onSelectLogic(btn.dataset.dcLogic); return; }
      if (btn.dataset.dcScen) { actions.onStartScenario(btn.dataset.dcScen); return; }
      if (btn.dataset.dcCancelCond) { actions.onCancelCond(btn.dataset.dcCancelCond); return; }
      if (btn.dataset.dcSlpct != null) {
        const r = Number(btn.dataset.dcSlpct);
        if (r <= 0) {
          if (slInp) slInp.value = '';
          actions.onStopLossChange('');
        } else {
          const lp = Number(getModel().session && getModel().session.last_price);
          if (lp > 0) {
            const v = (lp * r).toFixed(2);
            if (slInp) slInp.value = v;
            actions.onStopLossChange(v);
          }
        }
        return;
      }
      if (btn.dataset.dcOrd) {
        const parts = btn.dataset.dcOrd.split(':');
        actions.onOrder(parts[0], Number(parts[1] || 1), false);
        return;
      }
      const act = btn.dataset.dcAct;
      if (act === 'next-random') actions.onNextRandom();
      else if (act === 'start-custom') startPickedStock();
      else if (act === 'step1') actions.onStep(1);
      else if (act === 'step10') actions.onStep(10);
      else if (act === 'toggle-play') actions.onTogglePlay();
      else if (act === 'cycle-speed') actions.onCycleSpeed();
      else if (act === 'turbo-toggle') actions.onToggleTurbo();
      else if (act === 'checkpoint') actions.onCheckpoint();
      else if (act === 'restore') actions.onRestore();
      else if (act === 'reveal') actions.onReveal();
      else if (act === 'pass') actions.onPass();
      else if (act === 'force-order') actions.onForceOrder();
      else if (act === 'cancel-confirm') actions.onCancelConfirm();
      else if (act === 'save-mistake') actions.onSaveMistake();
    };

    if (searchInp) { searchInp.addEventListener('input', onSearchInput); searchInp.addEventListener('keydown', onSearchKey); }
    if (dateInp) dateInp.addEventListener('change', onDateChange);
    if (blindCk) blindCk.addEventListener('change', onBlindChange);
    if (flatCk) flatCk.addEventListener('change', onFlatChange);
    if (slInp) slInp.addEventListener('input', onSlInput);
    el.addEventListener('click', onClick);
    render();

    return {
      update: () => render(),
      unmount: () => {
        if (searchTimer) { clearTimeout(searchTimer); searchTimer = null; }
        if (searchInp) { searchInp.removeEventListener('input', onSearchInput); searchInp.removeEventListener('keydown', onSearchKey); }
        if (dateInp) dateInp.removeEventListener('change', onDateChange);
        if (blindCk) blindCk.removeEventListener('change', onBlindChange);
        if (flatCk) flatCk.removeEventListener('change', onFlatChange);
        if (slInp) slInp.removeEventListener('input', onSlInput);
        el.removeEventListener('click', onClick);
        rootEl = null;
        hostApi = null;
      },
    };
  }

  return { mount, render, getHostApi: () => hostApi };
}
