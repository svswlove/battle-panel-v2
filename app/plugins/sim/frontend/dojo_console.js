// 模拟道场 · 嵌入式 K线 v2 右侧极简零滚动训练控制台（静态 DOM 骨架 + 原地 Patch，零事前止损阻断）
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

function condLabel(type) {
  const map = {
    take_profit: '止盈', stop_loss: '止损', trailing_sell: '移动止盈',
    breakout_buy: '突破买', ma5_break: '破MA5',
  };
  return map[type] || type || '条件';
}

function setTxt(node, text) {
  if (node && node.textContent !== text) node.textContent = text;
}

function setCls(node, cls) {
  if (node && node.className !== cls) node.className = cls;
}

export function createDojoConsole({ getModel, actions }) {
  let rootEl = null;
  let hostApi = null;
  let refs = null;
  let pickerOpen = false;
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
    if (refs && refs.dd) { refs.dd.hidden = true; refs.dd.innerHTML = ''; }
  }

  function setPickerOpen(open) {
    pickerOpen = !!open;
    if (refs && refs.picker) refs.picker.hidden = !pickerOpen;
    if (refs && refs.pickerToggle) {
      refs.pickerToggle.classList.toggle('on', pickerOpen);
      refs.pickerToggle.setAttribute('aria-expanded', pickerOpen ? 'true' : 'false');
    }
    if (!pickerOpen) closeDropdown();
  }

  async function runStockSearch(query) {
    const q = String(query || '').trim();
    const seq = ++searchSeq;
    const dd = refs && refs.dd;
    if (!dd) return;
    if (!q) { searchItems = []; closeDropdown(); return; }
    try {
      let res = await fetch('/api/shell/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ q, limit: 20 }),
      });
      if (!res.ok && (res.status === 404 || res.status === 405)) {
        res = await fetch('/api/shell/search?q=' + encodeURIComponent(q) + '&limit=20', { cache: 'no-store' });
      }
      const data = res.ok ? await res.json() : null;
      if (seq !== searchSeq || !refs || !refs.dd) return;
      searchItems = ((data && data.stocks) || []).filter((it) => /^\d{6}\.(SH|SZ|BJ)$/i.test(String((it && it.code) || ''))).slice(0, 10);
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
      + (rv.diagnosis ? ('<div class="sim-muted" style="font-size:0.71rem;line-height:1.45">' + esc(rv.diagnosis) + '</div>') : '')
      + (excerpt ? ('<details class="sim-dc-det"><summary>📝 历史《日复盘》摘录</summary>' + renderMarkdownSafe(excerpt) + '</details>') : '')
      + '<div class="sim-dc-grid2">'
      + '  <button type="button" class="sim-btn warn mini" data-dc-act="save-mistake">📥 收入错题本</button>'
      + '  <button type="button" class="sim-btn primary mini" data-dc-act="next-random">🎲 下一题 (R)</button>'
      + '</div></section>';
  }

  function renderCondsHtml(s) {
    const conds = (s && Array.isArray(s.cond_orders))
      ? s.cond_orders.filter((c) => String(c.status || 'ACTIVE').toUpperCase() === 'ACTIVE')
      : [];
    if (!conds.length) return '';
    return conds.map((c) => '<div class="sim-dc-cond"><span><b class="' + (c.type === 'take_profit' ? 'sim-up' : 'sim-down') + '">'
      + esc(condLabel(c.type)) + '</b> <span class="sim-mono">' + fmtNum(c.trigger_price, 2) + ' × ' + (c.qty || 0) + '</span></span>'
      + '<button type="button" class="sim-btn danger mini" data-dc-cancel-cond="' + esc(c.cond_id) + '" title="撤销条件单">✕</button></div>').join('');
  }

  function renderScenariosHtml(m) {
    const isIntra = m.fixedMode === 'intraday';
    const list = (Array.isArray(m.scenarios) ? m.scenarios : []).filter((sc) => !(isIntra && sc.id === 'mainline_seat'));
    return '<div class="sim-chips-wrap">'
      + list.map((sc) => '<button type="button" class="sim-chip' + (m.session && m.session.scenario === sc.id ? ' on' : '')
        + '" data-dc-scen="' + esc(sc.id) + '" title="' + esc(sc.desc || '') + '">'
        + esc(sc.icon || '🥋') + ' ' + esc(sc.title) + '</button>').join('')
      + '</div>';
  }

  function render() {
    if (!rootEl || !refs) return;
    const m = getModel();
    const s = m.session;
    const isIntra = m.fixedMode === 'intraday';
    const isT0 = Boolean(isIntra || (s && s.t_plus_zero));
    const done = !s || Boolean(s.revealed);
    const lockTrade = done || !!m.ordering || !!m.starting;
    const lockCtrl = done || !!m.starting;
    const acct = (s && s.account) || {};
    const pos = (s && s.position) || null;
    const posQty = Number((pos && pos.qty) || 0);
    const availQty = isT0 ? posQty : Number((pos && pos.available_qty) || 0);
    const eq = numOrNull(acct.equity) ?? m.initCash ?? 500000;
    const retPct = numOrNull(acct.return_pct) ?? 0;
    const tStr = s ? String(s.sim_time || (isIntra ? '09:31' : '15:00')).slice(0, 5) : '--:--';
    const cps = (s && Array.isArray(s.checkpoints)) ? s.checkpoints : [];
    const lastCp = cps.length ? cps[cps.length - 1] : null;
    const playing = Boolean(m.autoPlay || m.turboActive);

    // 1. 顶行进度（原地 patch）
    if (isIntra) setTxt(refs.progress, s ? tStr : '09:31');
    else setTxt(refs.progress, s ? ('Day ' + (s.day_index || 1) + '/' + (s.total_days || 120)) : '就绪');
    if (refs.blindCk) refs.blindCk.checked = !!m.blindMode;
    if (refs.flatCk) refs.flatCk.checked = !!m.filterFlat;

    // 2. 揭晓战报区（仅揭晓状态变化时更新）
    setSlotHtml('reveal', renderRevealHtml(m));

    // 3. 分时底仓切换 & 做T战报（原地 patch）
    if (isIntra) {
      const bp = Number(m.basePosPct || 0);
      if (refs.base0) refs.base0.classList.toggle('on', bp <= 0);
      if (refs.base50) refs.base50.classList.toggle('on', bp > 0);
      const tc = (s && s.t_cost) || null;
      if (refs.tbox) {
        const showT = Boolean(tc && tc.enabled);
        refs.tbox.hidden = !showT;
        if (showT) {
          const tPnl = numOrNull(tc.t_pnl) ?? 0;
          const deltaPct = numOrNull(tc.cost_delta_pct);
          const tAlpha = numOrNull(tc.t_alpha_pct);
          setTxt(refs.tPnl, (tPnl > 0 ? '+' : '') + fmtMoney(tPnl, false));
          setCls(refs.tPnl, 'sim-mono ' + signCls(tPnl));
          setTxt(refs.tInit, fmtNum(tc.init_cost, 2));
          setTxt(refs.tEff, fmtNum(tc.effective_cost, 2));
          setTxt(refs.tDelta, tc.cost_delta != null ? ((tc.cost_delta > 0 ? '+' : '') + fmtNum(tc.cost_delta, 2) + ' (' + fmtPct(deltaPct) + ')') : '—');
          setCls(refs.tDelta, (deltaPct != null && deltaPct <= 0) ? 'sim-up' : 'sim-down');
          setTxt(refs.tAlpha, fmtPct(tAlpha));
          setCls(refs.tAlpha, signCls(tAlpha));
        }
      }
    }

    // 4. 核心盘口与仓位卡（2×2 原地 patch，绝不重写 DOM）
    setTxt(refs.eq, fmtMoney(eq));
    setTxt(refs.ret, fmtPct(retPct));
    setCls(refs.ret, signCls(retPct));
    if (posQty > 0) {
      setTxt(refs.posQty, String(posQty));
      setCls(refs.posQty, 'sim-mono');
      if (refs.posSep) refs.posSep.hidden = false;
      if (refs.posAvail) {
        refs.posAvail.hidden = false;
        if (isT0) {
          setTxt(refs.posAvail, 'T+0可卖 ' + availQty);
          setCls(refs.posAvail, 'sim-up');
        } else {
          setTxt(refs.posAvail, availQty > 0 ? String(availQty) : 'T+1锁');
          setCls(refs.posAvail, availQty > 0 ? 'sim-down' : 'sim-warn');
        }
      }
      setTxt(refs.avgLast, fmtNum(pos.avg_cost) + ' / ' + fmtNum(pos.last_price));
      setTxt(refs.pnlPct, fmtPct(pos.pnl_pct));
      setCls(refs.pnlPct, signCls(pos.pnl_pct));
      setTxt(refs.pnlAmt, '(' + fmtMoney(pos.pnl, false) + ')');
      setCls(refs.pnlAmt, signCls(pos.pnl_pct));
    } else {
      setTxt(refs.posQty, '空仓');
      setCls(refs.posQty, 'sim-muted');
      if (refs.posSep) refs.posSep.hidden = true;
      if (refs.posAvail) refs.posAvail.hidden = true;
      setTxt(refs.avgLast, '— / ' + fmtNum(s && s.last_price));
      setTxt(refs.pnlPct, '—');
      setCls(refs.pnlPct, 'sim-muted');
      setTxt(refs.pnlAmt, '');
    }

    // 5. 闪电买卖按钮（静态按钮，stepping 期间绝不禁用！）
    refs.buyBtns.forEach((b) => { b.disabled = lockTrade; });
    refs.sellBtns.forEach((b) => { b.disabled = lockTrade || availQty <= 0; });
    if (refs.passBtn) refs.passBtn.disabled = lockTrade;
    setSlotHtml('conds', renderCondsHtml(s));

    // 6. 播控 & 存档区（原地 patch）
    if (refs.turboBadge) refs.turboBadge.hidden = !m.turboActive;
    setTxt(refs.clock, isIntra ? tStr : (s ? ('Day ' + (s.day_index || 1)) : '--'));
    if (refs.step1Btn) refs.step1Btn.disabled = lockCtrl || !!m.ordering;
    if (refs.step10Btn) refs.step10Btn.disabled = lockCtrl || !!m.ordering;
    if (refs.playBtn) {
      refs.playBtn.disabled = lockCtrl;
      refs.playBtn.classList.toggle('warn', playing);
      setTxt(refs.playBtn, playing ? '⏸ 暂停' : (isIntra ? '▶ 播放' : '▶ 自动'));
    }
    if (refs.speedBtn) setTxt(refs.speedBtn, (m.autoSpeed || 1) + 'x');
    if (refs.turboBtn) {
      refs.turboBtn.disabled = lockCtrl;
      refs.turboBtn.classList.toggle('warn', !!m.turboActive);
    }
    if (refs.cpBtn) refs.cpBtn.disabled = lockCtrl || !!m.ordering;
    if (refs.restoreBtn) {
      refs.restoreBtn.disabled = !s || !!m.starting || !!m.ordering || !cps.length;
      setTxt(refs.restoreBtn, cps.length ? ('↩ 回档(' + cps.length + ')') : '↩ 回档');
      refs.restoreBtn.title = lastCp ? ('回档至：' + lastCp.label) : '暂无存档点';
    }
    if (refs.revealBtn) {
      refs.revealBtn.disabled = lockCtrl || !!m.ordering;
      refs.revealBtn.classList.toggle('warn', !done);
      setTxt(refs.revealBtn, done ? '🔓 已揭晓' : '🔓 揭晓');
    }

    // 7. 底部选填标签与场景芯片（原地 patch）
    setTxt(refs.logicCur, m.selectedLogic || LOGIC_TAGS[0].id);
    refs.logicBtns.forEach((b) => b.classList.toggle('on', b.dataset.dcLogic === m.selectedLogic));
    setSlotHtml('scenarios', renderScenariosHtml(m));
  }

  function startPickedStock() {
    const rawTxt = String((refs && refs.searchInp && refs.searchInp.value) || '').trim();
    const code = pickedCode || normalizeCode(rawTxt.split(/\s+/)[0] || '');
    const dIso = String((refs && refs.dateInp && refs.dateInp.value) || pickedDate || '').trim();
    const d8 = dIso.replace(/\D/g, '').slice(0, 8);
    setPickerOpen(false);
    if (!code) { actions.onNextRandom(); return; }
    actions.onStartFreeStock({ tsCode: code, name: pickedName, startDate: d8 || null });
  }

  function mount(el, hApi) {
    rootEl = el;
    hostApi = hApi;
    htmlCache = Object.create(null);
    pickerOpen = false;
    const m = getModel();
    const isIntra = m.fixedMode === 'intraday';

    el.innerHTML = '<div class="sim-dc">'
      // 1. 超紧凑顶行 + 默认折叠选股/场景抽屉
      + '<section class="sim-dc-sec">'
      + '  <div class="sim-dc-top">'
      + '    <div class="sim-dc-top-l">'
      + '      <span class="sim-mono" style="font-weight:750;color:var(--fg-strong)" data-dc-val="progress">' + (isIntra ? '09:31' : 'Day 1/120') + '</span>'
      + (isIntra ? '<span class="sim-pill up">T+0 自由买卖</span>' : '')
      + '    </div>'
      + '    <div class="sim-dc-top-r">'
      + '      <button type="button" class="sim-btn primary mini" data-dc-act="next-random" title="快捷键 R 秒切下一只">🎲 换一票</button>'
      + '      <button type="button" class="sim-btn mini" data-dc-act="toggle-picker" aria-expanded="false">🎯 选股</button>'
      + '    </div>'
      + '  </div>'
      + '  <div class="sim-dc-picker" data-dc="picker" hidden>'
      + '    <div class="sim-dc-row">'
      + '      <div class="sim-dc-search">'
      + '        <input type="text" class="sim-inp" data-dc="search" placeholder="搜任意 A股/ETF 代码或简称…" autocomplete="off" spellcheck="false" />'
      + '        <div class="sim-dc-dd" data-dc="dd" hidden></div>'
      + '      </div>'
      + '    </div>'
      + '    <div class="sim-dc-row">'
      + '      <input type="date" class="sim-inp sim-mono" data-dc="date" style="flex:1" title="可选历史起始日（留空自动挑窗口）" />'
      + '      <button type="button" class="sim-btn mini" data-dc-act="start-custom">开练此票</button>'
      + '    </div>'
      + '    <div class="sim-dc-row" style="justify-content:space-between">'
      + '      <label class="sim-chk"><input type="checkbox" data-dc="blind"' + (m.blindMode ? ' checked' : '') + ' /><span>👁 双盲遮罩</span></label>'
      + '      <label class="sim-chk"><input type="checkbox" data-dc="filter-flat"' + (m.filterFlat ? ' checked' : '') + ' /><span>过滤横盘</span></label>'
      + '    </div>'
      + '    <div data-dc-slot="scenarios"></div>'
      + '  </div>'
      + '</section>'
      // 2. 揭晓战报区
      + '<div data-dc-slot="reveal"></div>'
      // 3. 核心盘口与仓位卡（分时带空仓/50%做T切换与紧凑降本条）
      + '<section class="sim-dc-sec">'
      + (isIntra
        ? ('<div class="sim-dc-seg2">'
          + '  <button type="button" class="sim-btn mini" data-dc-basepos="0" title="空仓起手狙击">🎯 空仓狙击</button>'
          + '  <button type="button" class="sim-btn mini" data-dc-basepos="50" title="预配 50% 底仓做T降本">⚖ 50%底仓做T</button>'
          + '</div>'
          + '<div class="sim-dc-tbox" data-dc="tbox" hidden>'
          + '  <div class="sim-dc-hd"><span>💰 做T降本战报</span><span class="sim-mono" data-dc-val="t-pnl">0</span></div>'
          + '  <div class="sim-dc-row sim-mono" style="justify-content:space-between">'
          + '    <span>原 <b data-dc-val="t-init">—</b> → 现 <b class="sim-accent" data-dc-val="t-eff">—</b></span>'
          + '    <span>降本 <b data-dc-val="t-delta">—</b> · 超额 <b data-dc-val="t-alpha">—</b></span>'
          + '  </div>'
          + '</div>')
        : '')
      + '  <div class="sim-dc-kpi">'
      + '    <div><div class="sim-dc-kpi-lbl">净值 / 收益</div><div class="sim-mono"><b data-dc-val="eq">—</b> <span data-dc-val="ret">—</span></div></div>'
      + '    <div><div class="sim-dc-kpi-lbl">' + (isIntra ? '持仓 / T+0可卖' : '持仓 / 可卖') + '</div><div class="sim-mono"><b data-dc-val="pos-qty">空仓</b><span data-dc-val="pos-sep" hidden> / </span><span data-dc-val="pos-avail" hidden></span></div></div>'
      + '    <div><div class="sim-dc-kpi-lbl">均价 / 现价</div><div class="sim-mono" data-dc-val="avg-last">— / —</div></div>'
      + '    <div><div class="sim-dc-kpi-lbl">持仓浮盈</div><div class="sim-mono"><b data-dc-val="pos-pnl-pct">—</b> <span data-dc-val="pos-pnl-amt"></span></div></div>'
      + '  </div>'
      + '</section>'
      // 4. ⚡ 闪电买卖区（置顶免滚动，静态按钮永不重建）
      + '<section class="sim-dc-sec">'
      + '  <div class="sim-dc-grid3">'
      + '    <button type="button" class="sim-btn buy" data-dc-ord="BUY:0.25">买 25%</button>'
      + '    <button type="button" class="sim-btn buy" data-dc-ord="BUY:0.5" title="快捷键 B">买 50%</button>'
      + '    <button type="button" class="sim-btn buy" data-dc-ord="BUY:1" title="快捷键 Shift+B">全仓买</button>'
      + '  </div>'
      + (isIntra
        ? ('  <div class="sim-dc-grid2">'
          + '    <button type="button" class="sim-btn sell" data-dc-ord="SELL:0.5" title="快捷键 S">卖 50%</button>'
          + '    <button type="button" class="sim-btn sell" data-dc-ord="SELL:1" title="快捷键 F">全平</button>'
          + '  </div>')
        : ('  <div class="sim-dc-grid3">'
          + '    <button type="button" class="sim-btn sell" data-dc-ord="SELL:0.5" title="快捷键 S">卖 50%</button>'
          + '    <button type="button" class="sim-btn sell" data-dc-ord="SELL:1" title="快捷键 F">全平</button>'
          + '    <button type="button" class="sim-btn" data-dc-act="pass" title="记录克制空仓并推进1日">PASS</button>'
          + '  </div>'))
      + '  <div class="sim-dc-conds" data-dc-slot="conds"></div>'
      + '  <div class="sim-dc-hint">💡 持仓后拖图上成本线设止盈/止损</div>'
      + '</section>'
      // 5. ⏯ 播控 & 存档区（首屏免滚动，K线单步推进）
      + '<section class="sim-dc-sec">'
      + '  <div class="sim-dc-hd"><span>⏯ 播控 & 存档</span>'
      + '    <div class="sim-dc-row"><span class="sim-dc-turbo" data-dc-val="turbo" hidden>⚡ TURBO</span><span class="sim-mono sim-muted" data-dc-val="clock">--</span></div>'
      + '  </div>'
      + (isIntra
        ? ('  <div class="sim-dc-grid2">'
          + '    <button type="button" class="sim-btn primary mini" data-dc-act="step1" title="快捷键 →">→ +1m</button>'
          + '    <button type="button" class="sim-btn mini" data-dc-act="step10" title="快捷键 Shift+→">+10m</button>'
          + '  </div>'
          + '  <div class="sim-dc-row">'
          + '    <button type="button" class="sim-btn mini" style="flex:1" data-dc-act="toggle-play" title="短按 Space 播/停 · 长按 Space 极速 Turbo">▶ 播放</button>'
          + '    <button type="button" class="sim-btn mini sim-mono" data-dc-act="cycle-speed" title="切换自动播放倍速">1x</button>'
          + '    <button type="button" class="sim-btn mini" data-dc-act="turbo-toggle" title="长按 Space 也可触发极速 Turbo">⚡</button>'
          + '  </div>')
        : ('  <div class="sim-dc-row">'
          + '    <button type="button" class="sim-btn primary mini" style="flex:1" data-dc-act="step1" title="短按 Space 或 → 单步+1日 · 长按 Space 连跳">→ 下一日 (Space)</button>'
          + '    <button type="button" class="sim-btn mini" data-dc-act="toggle-play" title="自动连播/暂停">▶ 自动</button>'
          + '    <button type="button" class="sim-btn mini sim-mono" data-dc-act="cycle-speed" title="切换自动播放倍速">1x</button>'
          + '  </div>'))
      + '  <div class="sim-dc-grid3">'
      + '    <button type="button" class="sim-btn mini" data-dc-act="checkpoint" title="快捷键 P 保存快照">💾 存档</button>'
      + '    <button type="button" class="sim-btn mini" data-dc-act="restore">↩ 回档</button>'
      + '    <button type="button" class="sim-btn warn mini" data-dc-act="reveal">🔓 揭晓</button>'
      + '  </div>'
      + '</section>'
      // 6. 底部轻折叠选填标签
      + '<details class="sim-dc-det">'
      + '  <summary>🏷 选填标签 · <span data-dc-val="logic-cur">' + esc(m.selectedLogic || LOGIC_TAGS[0].id) + '</span></summary>'
      + '  <div class="sim-chips-wrap">'
      + LOGIC_TAGS.map((t) => '<button type="button" class="sim-chip" data-dc-logic="' + esc(t.id) + '" title="' + esc(t.hint) + '">' + esc(t.label) + '</button>').join('')
      + '  </div>'
      + '</details>'
      + '</div>';

    const q = (sel) => el.querySelector(sel);
    refs = {
      progress: q('[data-dc-val="progress"]'),
      picker: q('[data-dc="picker"]'),
      pickerToggle: q('[data-dc-act="toggle-picker"]'),
      searchInp: q('[data-dc="search"]'),
      dd: q('[data-dc="dd"]'),
      dateInp: q('[data-dc="date"]'),
      blindCk: q('[data-dc="blind"]'),
      flatCk: q('[data-dc="filter-flat"]'),
      base0: q('[data-dc-basepos="0"]'),
      base50: q('[data-dc-basepos="50"]'),
      tbox: q('[data-dc="tbox"]'),
      tPnl: q('[data-dc-val="t-pnl"]'),
      tInit: q('[data-dc-val="t-init"]'),
      tEff: q('[data-dc-val="t-eff"]'),
      tDelta: q('[data-dc-val="t-delta"]'),
      tAlpha: q('[data-dc-val="t-alpha"]'),
      eq: q('[data-dc-val="eq"]'),
      ret: q('[data-dc-val="ret"]'),
      posQty: q('[data-dc-val="pos-qty"]'),
      posSep: q('[data-dc-val="pos-sep"]'),
      posAvail: q('[data-dc-val="pos-avail"]'),
      avgLast: q('[data-dc-val="avg-last"]'),
      pnlPct: q('[data-dc-val="pos-pnl-pct"]'),
      pnlAmt: q('[data-dc-val="pos-pnl-amt"]'),
      buyBtns: Array.from(el.querySelectorAll('[data-dc-ord^="BUY:"]')),
      sellBtns: Array.from(el.querySelectorAll('[data-dc-ord^="SELL:"]')),
      passBtn: q('[data-dc-act="pass"]'),
      turboBadge: q('[data-dc-val="turbo"]'),
      clock: q('[data-dc-val="clock"]'),
      step1Btn: q('[data-dc-act="step1"]'),
      step10Btn: q('[data-dc-act="step10"]'),
      playBtn: q('[data-dc-act="toggle-play"]'),
      speedBtn: q('[data-dc-act="cycle-speed"]'),
      turboBtn: q('[data-dc-act="turbo-toggle"]'),
      cpBtn: q('[data-dc-act="checkpoint"]'),
      restoreBtn: q('[data-dc-act="restore"]'),
      revealBtn: q('[data-dc-act="reveal"]'),
      logicCur: q('[data-dc-val="logic-cur"]'),
      logicBtns: Array.from(el.querySelectorAll('[data-dc-logic]')),
    };

    const onSearchInput = () => {
      pickedCode = '';
      pickedName = '';
      if (searchTimer) clearTimeout(searchTimer);
      const val = refs.searchInp.value.trim();
      searchTimer = setTimeout(() => runStockSearch(val), 160);
    };
    const onSearchKey = (ev) => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        if (searchItems.length && !pickedCode) {
          pickedCode = searchItems[0].code;
          pickedName = searchItems[0].name || searchItems[0].code;
          refs.searchInp.value = pickedName + ' (' + pickedCode + ')';
        }
        startPickedStock();
      } else if (ev.key === 'Escape') {
        closeDropdown();
      }
    };
    const onDateChange = () => { pickedDate = refs.dateInp.value; };
    const onBlindChange = () => { actions.onToggleBlind(!!refs.blindCk.checked); };
    const onFlatChange = () => { actions.onToggleFilterFlat(!!refs.flatCk.checked); };

    const onClick = (ev) => {
      const pickRow = ev.target.closest('[data-pick-idx]');
      if (pickRow) {
        const it = searchItems[Number(pickRow.dataset.pickIdx)];
        if (it && it.code) {
          pickedCode = it.code;
          pickedName = it.name || it.code;
          if (refs.searchInp) refs.searchInp.value = pickedName + ' (' + pickedCode + ')';
          closeDropdown();
          startPickedStock();
        }
        return;
      }
      if (!ev.target.closest('.sim-dc-search')) closeDropdown();
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline) return;
      if (btn.dataset.dcBasepos != null) { actions.onToggleBasePos(Number(btn.dataset.dcBasepos)); return; }
      if (btn.dataset.dcLogic) { actions.onSelectLogic(btn.dataset.dcLogic); return; }
      if (btn.dataset.dcScen) { setPickerOpen(false); actions.onStartScenario(btn.dataset.dcScen); return; }
      if (btn.dataset.dcCancelCond) { actions.onCancelCond(btn.dataset.dcCancelCond); return; }
      if (btn.dataset.dcOrd) {
        const parts = btn.dataset.dcOrd.split(':');
        actions.onOrder(parts[0], Number(parts[1] || 1));
        return;
      }
      const act = btn.dataset.dcAct;
      if (act === 'toggle-picker') {
        setPickerOpen(!pickerOpen);
        if (pickerOpen && refs.searchInp) refs.searchInp.focus();
      } else if (act === 'next-random') actions.onNextRandom();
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
      else if (act === 'save-mistake') actions.onSaveMistake();
    };

    if (refs.searchInp) { refs.searchInp.addEventListener('input', onSearchInput); refs.searchInp.addEventListener('keydown', onSearchKey); }
    if (refs.dateInp) refs.dateInp.addEventListener('change', onDateChange);
    if (refs.blindCk) refs.blindCk.addEventListener('change', onBlindChange);
    if (refs.flatCk) refs.flatCk.addEventListener('change', onFlatChange);
    el.addEventListener('click', onClick);
    render();

    return {
      update: () => render(),
      unmount: () => {
        if (searchTimer) { clearTimeout(searchTimer); searchTimer = null; }
        if (refs && refs.searchInp) { refs.searchInp.removeEventListener('input', onSearchInput); refs.searchInp.removeEventListener('keydown', onSearchKey); }
        if (refs && refs.dateInp) refs.dateInp.removeEventListener('change', onDateChange);
        if (refs && refs.blindCk) refs.blindCk.removeEventListener('change', onBlindChange);
        if (refs && refs.flatCk) refs.flatCk.removeEventListener('change', onFlatChange);
        el.removeEventListener('click', onClick);
        refs = null;
        rootEl = null;
        hostApi = null;
      },
    };
  }

  return { mount, render, getHostApi: () => hostApi };
}
