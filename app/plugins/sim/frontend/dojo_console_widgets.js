// 模拟道场 · K线控制台子组件（仓位进度条口径、成交明细、揭晓战报、条件单与多票卡位渲染）
import {
  buildSparklineSvg, esc, fmtDate, fmtMoney, fmtNum, fmtPct,
  numOrNull, renderMarkdownSafe, signCls, stockLinkHtml,
} from './helpers.js';

export function computePositionBarModel(session, initCash = 500000) {
  const s = (session && typeof session === 'object') ? session : {};
  const acct = (s.account && typeof s.account === 'object') ? s.account : {};
  const pos = (s.position && typeof s.position === 'object') ? s.position : null;
  const isT0 = Boolean(s.t_plus_zero || s.train_view === 'intraday');

  const posMv = Math.max(0, numOrNull(pos && pos.market_value) ?? 0);
  const qty = Math.max(0, Number((pos && pos.qty) || 0));
  const availQty = isT0 ? qty : Math.max(0, Math.min(qty, Number((pos && pos.available_qty) ?? 0)));
  const frozenQty = Math.max(0, qty - availQty);

  const rawCash = numOrNull(acct.cash);
  const frozenCash = Math.max(0, numOrNull(acct.frozen_cash) ?? 0);
  const availCash = Math.max(
    0,
    numOrNull(acct.available_cash) ?? Math.max(0, (rawCash ?? (numOrNull(initCash) ?? 500000)) - frozenCash),
  );
  const eqRaw = numOrNull(acct.equity);
  const eq = (eqRaw !== null && eqRaw > 0) ? eqRaw : (posMv + frozenCash + availCash);

  if (!(eq > 0)) {
    return { totalPct: 0, sellablePct: 0, frozenPct: 0, availPct: 100 };
  }

  const sellableMv = qty > 0 ? (posMv * (availQty / qty)) : 0;
  const frozenPosMv = qty > 0 ? (posMv * (frozenQty / qty)) : 0;
  const frozenTotalMv = frozenPosMv + frozenCash;

  const totalPct = Math.min(100, Math.max(0, Math.round((posMv / eq) * 1000) / 10));
  const sellablePct = Math.min(100, Math.max(0, Math.round((sellableMv / eq) * 1000) / 10));
  const frozenPct = Math.min(
    Math.max(0, Math.round((100 - sellablePct) * 10) / 10),
    Math.max(0, Math.round((frozenTotalMv / eq) * 1000) / 10),
  );
  const availPct = Math.max(0, Math.round((100 - sellablePct - frozenPct) * 10) / 10);

  return { totalPct, sellablePct, frozenPct, availPct };
}

export function renderTradesHtml(session) {
  const execs = (session && Array.isArray(session.executions)) ? session.executions : [];
  if (!execs.length) {
    return '<div class="sim-dc-trades-empty">暂无成交</div>';
  }
  return execs.slice().reverse().map((e) => {
    const isBuy = String((e && e.side) || '').toUpperCase() === 'BUY';
    const px = fmtNum(e && e.price, 2);
    const qty = Number((e && e.qty) || 0);
    const tLbl = String((e && (e.time_label || e.sim_time || e.trade_date)) || '').trim();
    const pnl = !isBuy ? numOrNull(e && e.realized_pnl) : null;
    const pnlPct = !isBuy ? numOrNull(e && e.realized_pnl_pct) : null;
    let pnlHtml = '<span class="sim-muted">—</span>';
    if (pnl !== null) {
      const cls = signCls(pnl);
      const amtStr = (pnl > 0 ? '+' : '') + fmtMoney(pnl, false);
      const pctStr = pnlPct !== null ? (' ' + fmtPct(pnlPct, 1)) : '';
      pnlHtml = '<span class="' + cls + '">' + esc(amtStr + pctStr) + '</span>';
    }
    return '<div class="sim-dc-tr-row">'
      + '<span class="sim-dc-tr-side ' + (isBuy ? 'is-buy' : 'is-sell') + '">' + (isBuy ? '买' : '卖') + '</span>'
      + '<span class="sim-dc-tr-mid sim-mono">' + esc(px) + ' × ' + qty
      + (tLbl ? (' <span class="sim-dc-tr-tm">' + esc(tLbl) + '</span>') : '')
      + '</span>'
      + '<span class="sim-dc-tr-pnl sim-mono">' + pnlHtml + '</span>'
      + '</div>';
  }).join('');
}

function condLabel(type) {
  const map = {
    take_profit: '止盈', stop_loss: '止损', trailing_sell: '移动止盈',
    breakout_buy: '突破买', ma5_break: '破MA5',
  };
  return map[type] || type || '条件';
}

export function renderCondsHtml(s) {
  const conds = (s && Array.isArray(s.cond_orders))
    ? s.cond_orders.filter((c) => String(c.status || 'ACTIVE').toUpperCase() === 'ACTIVE')
    : [];
  if (!conds.length) return '';
  return conds.map((c) => '<div class="sim-dc-cond"><span><b class="' + (c.type === 'take_profit' ? 'sim-up' : 'sim-down') + '">'
    + esc(condLabel(c.type)) + '</b> <span class="sim-mono">' + fmtNum(c.trigger_price, 2) + ' × ' + (c.qty || 0) + '</span></span>'
    + '<button type="button" class="sim-btn danger mini" data-dc-cancel-cond="' + esc(c.cond_id) + '" title="撤销条件单">✕</button></div>').join('');
}

export function renderScenariosHtml(m) {
  const isIntra = m.fixedMode === 'intraday';
  const list = (Array.isArray(m.scenarios) ? m.scenarios : []).filter((sc) => !(isIntra && sc.id === 'mainline_seat'));
  return '<div class="sim-chips-wrap">'
    + list.map((sc) => '<button type="button" class="sim-chip' + (m.session && m.session.scenario === sc.id ? ' on' : '')
      + '" data-dc-scen="' + esc(sc.id) + '" title="' + esc(sc.desc || '') + '">'
      + esc(sc.icon || '🥋') + ' ' + esc(sc.title) + '</button>').join('')
    + '</div>';
}

export function renderRevealHtml(m) {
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
    + (rv.diagnosis ? ('<div class="sim-muted" style="font-size:0.71rem;line-height:1.45">' + esc(rv.diagnosis) + '</div>') : '')
    + (excerpt ? ('<details class="sim-dc-det"><summary>📝 历史《日复盘》摘录</summary>' + renderMarkdownSafe(excerpt) + '</details>') : '')
    + '<div class="sim-dc-grid2">'
    + '  <button type="button" class="sim-btn warn mini" data-dc-act="save-mistake">📥 收入错题本</button>'
    + '  <button type="button" class="sim-btn primary mini" data-dc-act="next-random">🎲 下一题 (R)</button>'
    + '</div></section>';
}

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
    + '<button type="button" class="sim-btn mini" data-seat-act="back">← 返回单票 K 线训练</button></div></div>'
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
