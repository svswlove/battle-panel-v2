// 模拟道场 · 嵌入式 K线 v2 右侧极简零滚动训练控制台（静态 DOM 骨架 + 原地 Patch，零事前止损阻断）
import {
  LOGIC_TAGS, esc, fmtMoney, fmtNum, fmtPct,
  normalizeCode, numOrNull, signCls,
} from './helpers.js';
import {
  computePositionBarModel, renderCondsHtml, renderRevealHtml,
  renderScenariosHtml, renderSeatArenaHtml, renderTradesHtml,
} from './dojo_console_widgets.js';

export { renderSeatArenaHtml };

export const FALLBACK_SCENARIOS = Object.freeze([
  { id: 'random_blind', icon: '🎲', title: '随机双盲', desc: '全周期高流动标的盲考' },
  { id: 'ice_rebound', icon: '🧊', title: '冰点反核', desc: '情绪冰点捕捉反核先手' },
  { id: 'mainline_divergence', icon: '🔥', title: '主线分歧', desc: '主线首次大分歧弱转强' },
  { id: 'trend_hold', icon: '🚀', title: '主升格局', desc: '趋势主升防卖飞训练' },
  { id: 'high_fade', icon: '⚠️', title: '高位退潮', desc: '学会 PASS 空仓拿高分' },
  { id: 'mistake_retest', icon: '📓', title: '错题重考', desc: '历史错题双盲再战' },
  { id: 'mainline_seat', icon: '👑', title: '多票卡位', desc: '同屏选真龙快进5日' },
]);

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
    else setTxt(refs.progress, s ? (s.unlimited ? ('Day ' + (s.day_index || 1)) : ('Day ' + (s.day_index || 1) + '/' + (s.total_days || 120))) : '就绪');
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
    const pb = computePositionBarModel(s, m.initCash);
    setTxt(refs.pbTotal, Math.round(pb.totalPct) + '%');
    setTxt(refs.pbFrozen, Math.round(pb.frozenPct) + '%');
    setTxt(refs.pbAvail, Math.round(pb.availPct) + '%');
    if (refs.pbSegSell) refs.pbSegSell.style.width = pb.sellablePct + '%';
    if (refs.pbSegFrozen) refs.pbSegFrozen.style.width = pb.frozenPct + '%';
    if (refs.pbSegAvail) refs.pbSegAvail.style.width = pb.availPct + '%';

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

    // 7. 底部选填标签、场景芯片与成交明细（原地 patch）
    setTxt(refs.logicCur, m.selectedLogic || '未填');
    refs.logicBtns.forEach((b) => b.classList.toggle('on', b.dataset.dcLogic === m.selectedLogic));
    setSlotHtml('scenarios', renderScenariosHtml(m));
    const execCount = (s && Array.isArray(s.executions)) ? s.executions.length : 0;
    setTxt(refs.tradesCnt, execCount + '笔');
    setSlotHtml('trades', renderTradesHtml(s));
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
      + '      <span class="sim-mono" style="font-weight:750;color:var(--fg-strong)" data-dc-val="progress">' + (isIntra ? '09:31' : 'Day 1') + '</span>'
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
      + '  <div class="sim-dc-posbar">'
      + '    <div class="sim-dc-posbar-nums sim-mono">'
      + '      <span>总仓 <b data-dc-val="pb-total">0%</b></span>'
      + '      <span>冻结 <b data-dc-val="pb-frozen">0%</b></span>'
      + '      <span>可用 <b data-dc-val="pb-avail">100%</b></span>'
      + '    </div>'
      + '    <div class="sim-dc-posbar-track">'
      + '      <div class="sim-dc-posbar-seg is-sellable" data-dc-val="pb-seg-sell" style="width:0%"></div>'
      + '      <div class="sim-dc-posbar-seg is-frozen" data-dc-val="pb-seg-frozen" style="width:0%"></div>'
      + '      <div class="sim-dc-posbar-seg is-avail" data-dc-val="pb-seg-avail" style="width:100%"></div>'
      + '    </div>'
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
      + '  <summary>🏷 选填标签 · <span data-dc-val="logic-cur">' + esc(m.selectedLogic || '未填') + '</span></summary>'
      + '  <div class="sim-chips-wrap">'
      + LOGIC_TAGS.map((t) => '<button type="button" class="sim-chip" data-dc-logic="' + esc(t.id) + '" title="' + esc(t.hint) + '">' + esc(t.label) + '</button>').join('')
      + '  </div>'
      + '</details>'
      // 7. 底部成交明细（利用剩余空间展示单笔盈亏）
      + '<section class="sim-dc-sec sim-dc-trades-sec">'
      + '  <div class="sim-dc-hd"><span>📋 成交明细</span><span class="sim-mono sim-muted" data-dc-val="trades-cnt">0笔</span></div>'
      + '  <div class="sim-dc-trades-list" data-dc-slot="trades"><div class="sim-dc-trades-empty">暂无成交</div></div>'
      + '</section>'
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
      pbTotal: q('[data-dc-val="pb-total"]'),
      pbFrozen: q('[data-dc-val="pb-frozen"]'),
      pbAvail: q('[data-dc-val="pb-avail"]'),
      pbSegSell: q('[data-dc-val="pb-seg-sell"]'),
      pbSegFrozen: q('[data-dc-val="pb-seg-frozen"]'),
      pbSegAvail: q('[data-dc-val="pb-seg-avail"]'),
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
      tradesCnt: q('[data-dc-val="trades-cnt"]'),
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
