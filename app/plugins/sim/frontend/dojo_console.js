// 模拟道场 · 嵌入式 K线 v2 右侧极简零滚动训练控制台（静态 DOM 骨架 + 原地 Patch，零事前止损阻断）
import { LOGIC_TAGS, btnHtml, date8, esc, fmtMoney, fmtNum, fmtPct, normalizeCode, numOrNull, setCls, setTxt, signCls } from './helpers.js';
import { computePositionBarModel, renderCondsHtml, renderRevealHtml, renderScenariosHtml, renderSeatArenaHtml, renderTradesHtml } from './dojo_console_widgets.js';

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

export function createDojoConsole({ getModel, actions }) {
  let rootEl = null, hostApi = null, refs = null, pickerOpen = false;
  let searchTimer = null, searchSeq = 0, searchItems = [];
  let pickedCode = '', pickedName = '', pickedDate = '', htmlCache = Object.create(null);

  const setSlotHtml = (name, html) => {
    if (!rootEl || htmlCache[name] === html) return;
    htmlCache[name] = html;
    const node = rootEl.querySelector(`[data-dc-slot="${name}"]`);
    if (node) node.innerHTML = html;
  };
  const closeDropdown = () => { if (refs?.dc.dd) { refs.dc.dd.hidden = true; refs.dc.dd.innerHTML = ''; } };
  function setPickerOpen(open) {
    pickerOpen = !!open;
    if (refs?.dc.picker) refs.dc.picker.hidden = !pickerOpen;
    if (refs?.a['toggle-picker']) { refs.a['toggle-picker'].classList.toggle('on', pickerOpen); refs.a['toggle-picker'].setAttribute('aria-expanded', String(pickerOpen)); }
    if (!pickerOpen) closeDropdown();
  }

  async function runStockSearch(query) {
    const q = String(query || '').trim(), seq = ++searchSeq, dd = refs?.dc.dd;
    if (!dd) return;
    if (!q) { searchItems = []; closeDropdown(); return; }
    try {
      let res = await fetch('/api/shell/search', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q, limit: 20 }) });
      if (!res.ok && (res.status === 404 || res.status === 405)) res = await fetch(`/api/shell/search?q=${encodeURIComponent(q)}&limit=20`, { cache: 'no-store' });
      const data = res.ok ? await res.json() : null;
      if (seq !== searchSeq || !refs?.dc.dd) return;
      searchItems = (data?.stocks || []).filter((it) => /^\d{6}\.(SH|SZ|BJ)$/i.test(String(it?.code || ''))).slice(0, 10);
      dd.innerHTML = searchItems.length
        ? searchItems.map((it, idx) => `<button type="button" class="sim-dc-dd-row" data-pick-idx="${idx}"><span><b>${esc(it.name || it.code)}</b></span><span class="sim-mono sim-muted">${esc(it.code)}</span></button>`).join('')
        : '<div class="sim-empty-inline" style="padding:8px">无匹配股票/ETF，可直接输入6位代码</div>';
      dd.hidden = false;
    } catch (e) { if (seq === searchSeq) closeDropdown(); }
  }

  function render() {
    if (!rootEl || !refs) return;
    const m = getModel(), s = m.session, isIntra = m.fixedMode === 'intraday';
    const isT0 = Boolean(isIntra || s?.t_plus_zero), done = !s || Boolean(s.revealed);
    const lockTrade = done || !!m.ordering || !!m.starting, lockCtrl = done || !!m.starting;
    const acct = s?.account || {}, pos = s?.position || null, posQty = Number(pos?.qty || 0);
    const availQty = isT0 ? posQty : Number(pos?.available_qty || 0);
    const eq = numOrNull(acct.equity) ?? m.initCash ?? 500000, retPct = numOrNull(acct.return_pct) ?? 0;
    const tStr = s ? String(s.sim_time || (isIntra ? '09:31' : '15:00')).slice(0, 5) : '--:--';
    const cps = Array.isArray(s?.checkpoints) ? s.checkpoints : [], lastCp = cps[cps.length - 1] || null;
    const playing = Boolean(m.autoPlay || m.turboActive), { v, a, dc } = refs;
    const pb = computePositionBarModel(s, m.initCash);

    Object.entries({
      progress: isIntra ? (s ? tStr : '09:31') : (s ? `Day ${s.day_index || 1}${s.unlimited ? '' : '/' + (s.total_days || 120)}` : '就绪'),
      eq: fmtMoney(eq), ret: fmtPct(retPct), clock: isIntra ? tStr : (s ? `Day ${s.day_index || 1}` : '--'),
      'pb-total': Math.round(pb.totalPct) + '%', 'pb-frozen': Math.round(pb.frozenPct) + '%', 'pb-avail': Math.round(pb.availPct) + '%',
      'logic-cur': m.selectedLogic || '未填', 'trades-cnt': `${Array.isArray(s?.executions) ? s.executions.length : 0}笔`,
      'pos-qty': posQty > 0 ? String(posQty) : '空仓',
      'avg-last': posQty > 0 ? `${fmtNum(pos.avg_cost)} / ${fmtNum(pos.last_price)}` : ('— / ' + fmtNum(s?.last_price)),
      'pos-pnl-pct': posQty > 0 ? fmtPct(pos.pnl_pct) : '—', 'pos-pnl-amt': posQty > 0 ? `(${fmtMoney(pos.pnl, false)})` : '',
    }).forEach(([k, val]) => setTxt(v[k], val));
    setCls(v.ret, signCls(retPct)); setCls(v['pos-qty'], posQty > 0 ? 'sim-mono' : 'sim-muted');
    setCls(v['pos-pnl-pct'], posQty > 0 ? signCls(pos.pnl_pct) : 'sim-muted');
    if (posQty > 0) setCls(v['pos-pnl-amt'], signCls(pos.pnl_pct));
    if (v['pos-sep']) v['pos-sep'].hidden = posQty <= 0;
    if (v['pos-avail']) {
      v['pos-avail'].hidden = posQty <= 0;
      if (posQty > 0) { setTxt(v['pos-avail'], isT0 ? ('T+0可卖 ' + availQty) : (availQty > 0 ? String(availQty) : 'T+1锁')); setCls(v['pos-avail'], isT0 ? 'sim-up' : (availQty > 0 ? 'sim-down' : 'sim-warn')); }
    }
    if (dc.blind) dc.blind.checked = !!m.blindMode;
    if (dc['filter-flat']) dc['filter-flat'].checked = !!m.filterFlat;
    setSlotHtml('reveal', renderRevealHtml(m));

    if (isIntra) {
      const bp = Number(m.basePosPct || 0), tc = s?.t_cost || null;
      refs.base0?.classList.toggle('on', bp <= 0); refs.base50?.classList.toggle('on', bp > 0);
      if (dc.tbox) {
        const showT = Boolean(tc?.enabled); dc.tbox.hidden = !showT;
        if (showT) {
          const tPnl = numOrNull(tc.t_pnl) ?? 0, dPct = numOrNull(tc.cost_delta_pct), tAlpha = numOrNull(tc.t_alpha_pct);
          setTxt(v['t-pnl'], `${tPnl > 0 ? '+' : ''}${fmtMoney(tPnl, false)}`); setCls(v['t-pnl'], 'sim-mono ' + signCls(tPnl));
          setTxt(v['t-init'], fmtNum(tc.init_cost, 2)); setTxt(v['t-eff'], fmtNum(tc.effective_cost, 2));
          setTxt(v['t-delta'], tc.cost_delta != null ? `${tc.cost_delta > 0 ? '+' : ''}${fmtNum(tc.cost_delta, 2)} (${fmtPct(dPct)})` : '—');
          setCls(v['t-delta'], (dPct != null && dPct <= 0) ? 'sim-up' : 'sim-down');
          setTxt(v['t-alpha'], fmtPct(tAlpha)); setCls(v['t-alpha'], signCls(tAlpha));
        }
      }
    }

    [['pb-seg-sell', pb.sellablePct], ['pb-seg-frozen', pb.frozenPct], ['pb-seg-avail', pb.availPct]].forEach(([k, pct]) => { if (v[k]) v[k].style.width = pct + '%'; });
    refs.buyBtns.forEach((b) => { b.disabled = lockTrade; });
    refs.sellBtns.forEach((b) => { b.disabled = lockTrade || availQty <= 0; });
    if (a.pass) a.pass.disabled = lockTrade;
    if (v.turbo) v.turbo.hidden = !m.turboActive;
    ['step1', 'step10', 'checkpoint'].forEach((k) => { if (a[k]) a[k].disabled = lockCtrl || !!m.ordering; });
    if (a['toggle-play']) { a['toggle-play'].disabled = lockCtrl; a['toggle-play'].classList.toggle('warn', playing); setTxt(a['toggle-play'], playing ? '⏸ 暂停' : (isIntra ? '▶ 播放' : '▶ 自动')); }
    setTxt(a['cycle-speed'], (m.autoSpeed || 1) + 'x');
    if (a['turbo-toggle']) { a['turbo-toggle'].disabled = lockCtrl; a['turbo-toggle'].classList.toggle('warn', !!m.turboActive); }
    if (a.restore) { a.restore.disabled = !s || !!m.starting || !!m.ordering || !cps.length; setTxt(a.restore, cps.length ? `↩ 回档(${cps.length})` : '↩ 回档'); a.restore.title = lastCp ? ('回档至：' + lastCp.label) : '暂无存档点'; }
    if (a.reveal) { a.reveal.disabled = lockCtrl || !!m.ordering; a.reveal.classList.toggle('warn', !done); setTxt(a.reveal, done ? '🔓 已揭晓' : '🔓 揭晓'); }

    refs.logicBtns.forEach((b) => b.classList.toggle('on', b.dataset.dcLogic === m.selectedLogic));
    setSlotHtml('conds', renderCondsHtml(s)); setSlotHtml('scenarios', renderScenariosHtml(m)); setSlotHtml('trades', renderTradesHtml(s));
  }

  function startPickedStock() {
    const code = pickedCode || normalizeCode(String(refs?.dc.search?.value || '').trim().split(/\s+/)[0] || '');
    const d8 = date8(refs?.dc.date?.value || pickedDate);
    setPickerOpen(false);
    if (!code) { actions.onNextRandom(); return; }
    actions.onStartFreeStock({ tsCode: code, name: pickedName, startDate: d8 || null });
  }

  function mount(el, hApi) {
    rootEl = el; hostApi = hApi; htmlCache = Object.create(null); pickerOpen = false;
    const m = getModel(), isIntra = m.fixedMode === 'intraday';
    const tBoxHtml = isIntra ? `<div class="sim-dc-seg2">${btnHtml('mini', 'data-dc-basepos="0" title="空仓起手狙击"', '🎯 空仓狙击')}${btnHtml('mini', 'data-dc-basepos="50" title="预配 50% 底仓做T降本"', '⚖ 50%底仓做T')}</div><div class="sim-dc-tbox" data-dc="tbox" hidden><div class="sim-dc-hd"><span>💰 做T降本战报</span><span class="sim-mono" data-dc-val="t-pnl">0</span></div><div class="sim-dc-row sim-mono" style="justify-content:space-between"><span>原 <b data-dc-val="t-init">—</b> → 现 <b class="sim-accent" data-dc-val="t-eff">—</b></span><span>降本 <b data-dc-val="t-delta">—</b> · 超额 <b data-dc-val="t-alpha">—</b></span></div></div>` : '';
    const sellRowHtml = `<div class="${isIntra ? 'sim-dc-grid2' : 'sim-dc-grid3'}">${btnHtml('sell', 'data-dc-ord="SELL:0.5" title="快捷键 S"', '卖 50%')}${btnHtml('sell', 'data-dc-ord="SELL:1" title="快捷键 F"', '全平')}${isIntra ? '' : btnHtml('', 'data-dc-act="pass" title="记录克制空仓并推进1日"', 'PASS')}</div>`;
    const playCtrlHtml = isIntra
      ? `<div class="sim-dc-grid2">${btnHtml('primary mini', 'data-dc-act="step1" title="快捷键 →"', '→ +1m')}${btnHtml('mini', 'data-dc-act="step10" title="快捷键 Shift+→"', '+10m')}</div><div class="sim-dc-row">${btnHtml('mini', 'style="flex:1" data-dc-act="toggle-play" title="短按 Space 播/停 · 长按 Space 极速 Turbo"', '▶ 播放')}${btnHtml('mini sim-mono', 'data-dc-act="cycle-speed" title="切换自动播放倍速"', '1x')}${btnHtml('mini', 'data-dc-act="turbo-toggle" title="长按 Space 也可触发极速 Turbo"', '⚡')}</div>`
      : `<div class="sim-dc-row">${btnHtml('primary mini', 'style="flex:1" data-dc-act="step1" title="短按 Space 或 → 单步+1日 · 长按 Space 连跳"', '→ 下一日 (Space)')}${btnHtml('mini', 'data-dc-act="toggle-play" title="自动连播/暂停"', '▶ 自动')}${btnHtml('mini sim-mono', 'data-dc-act="cycle-speed" title="切换自动播放倍速"', '1x')}</div>`;

    el.innerHTML = `<div class="sim-dc">
      <section class="sim-dc-sec">
        <div class="sim-dc-top"><div class="sim-dc-top-l"><span class="sim-mono" style="font-weight:750;color:var(--fg-strong)" data-dc-val="progress">${isIntra ? '09:31' : 'Day 1'}</span>${isIntra ? '<span class="sim-pill up">T+0 自由买卖</span>' : ''}</div>
          <div class="sim-dc-top-r">${btnHtml('primary mini', 'data-dc-act="next-random" title="快捷键 R 秒切下一只"', '🎲 换一票')}${btnHtml('mini', 'data-dc-act="toggle-picker" aria-expanded="false"', '🎯 选股')}</div></div>
        <div class="sim-dc-picker" data-dc="picker" hidden>
          <div class="sim-dc-row"><div class="sim-dc-search"><input type="text" class="sim-inp" data-dc="search" placeholder="搜任意 A股/ETF 代码或简称…" autocomplete="off" spellcheck="false" /><div class="sim-dc-dd" data-dc="dd" hidden></div></div></div>
          <div class="sim-dc-row"><input type="date" class="sim-inp sim-mono" data-dc="date" style="flex:1" title="可选历史起始日（留空自动挑窗口）" />${btnHtml('mini', 'data-dc-act="start-custom"', '开练此票')}</div>
          <div class="sim-dc-row" style="justify-content:space-between"><label class="sim-chk"><input type="checkbox" data-dc="blind"${m.blindMode ? ' checked' : ''} /><span>👁 双盲遮罩</span></label><label class="sim-chk"><input type="checkbox" data-dc="filter-flat"${m.filterFlat ? ' checked' : ''} /><span>过滤横盘</span></label></div>
          <div data-dc-slot="scenarios"></div>
        </div>
      </section><div data-dc-slot="reveal"></div>
      <section class="sim-dc-sec">${tBoxHtml}
        <div class="sim-dc-kpi">
          <div><div class="sim-dc-kpi-lbl">净值 / 收益</div><div class="sim-mono"><b data-dc-val="eq">—</b> <span data-dc-val="ret">—</span></div></div>
          <div><div class="sim-dc-kpi-lbl">${isIntra ? '持仓 / T+0可卖' : '持仓 / 可卖'}</div><div class="sim-mono"><b data-dc-val="pos-qty">空仓</b><span data-dc-val="pos-sep" hidden> / </span><span data-dc-val="pos-avail" hidden></span></div></div>
          <div><div class="sim-dc-kpi-lbl">均价 / 现价</div><div class="sim-mono" data-dc-val="avg-last">— / —</div></div>
          <div><div class="sim-dc-kpi-lbl">持仓浮盈</div><div class="sim-mono"><b data-dc-val="pos-pnl-pct">—</b> <span data-dc-val="pos-pnl-amt"></span></div></div>
        </div>
        <div class="sim-dc-posbar">
          <div class="sim-dc-posbar-nums sim-mono"><span>总仓 <b data-dc-val="pb-total">0%</b></span><span>冻结 <b data-dc-val="pb-frozen">0%</b></span><span>可用 <b data-dc-val="pb-avail">100%</b></span></div>
          <div class="sim-dc-posbar-track"><div class="sim-dc-posbar-seg is-sellable" data-dc-val="pb-seg-sell" style="width:0%"></div><div class="sim-dc-posbar-seg is-frozen" data-dc-val="pb-seg-frozen" style="width:0%"></div><div class="sim-dc-posbar-seg is-avail" data-dc-val="pb-seg-avail" style="width:100%"></div></div>
        </div>
      </section>
      <section class="sim-dc-sec">
        <div class="sim-dc-grid3">${btnHtml('buy', 'data-dc-ord="BUY:0.25"', '买 25%')}${btnHtml('buy', 'data-dc-ord="BUY:0.5" title="快捷键 B"', '买 50%')}${btnHtml('buy', 'data-dc-ord="BUY:1" title="快捷键 Shift+B"', '全仓买')}</div>
        ${sellRowHtml}<div class="sim-dc-conds" data-dc-slot="conds"></div><div class="sim-dc-hint">💡 持仓后拖图上成本线设止盈/止损</div>
      </section>
      <section class="sim-dc-sec">
        <div class="sim-dc-hd"><span>⏯ 播控 & 存档</span><div class="sim-dc-row"><span class="sim-dc-turbo" data-dc-val="turbo" hidden>⚡ TURBO</span><span class="sim-mono sim-muted" data-dc-val="clock">--</span></div></div>
        ${playCtrlHtml}
        <div class="sim-dc-grid3">${btnHtml('mini', 'data-dc-act="checkpoint" title="快捷键 P 保存快照"', '💾 存档')}${btnHtml('mini', 'data-dc-act="restore"', '↩ 回档')}${btnHtml('warn mini', 'data-dc-act="reveal"', '🔓 揭晓')}</div>
      </section>
      <details class="sim-dc-det"><summary>🏷 选填标签 · <span data-dc-val="logic-cur">${esc(m.selectedLogic || '未填')}</span></summary><div class="sim-chips-wrap">${LOGIC_TAGS.map((t) => `<button type="button" class="sim-chip" data-dc-logic="${esc(t.id)}" title="${esc(t.hint)}">${esc(t.label)}</button>`).join('')}</div></details>
      <section class="sim-dc-sec sim-dc-trades-sec"><div class="sim-dc-hd"><span>📋 成交明细</span><span class="sim-mono sim-muted" data-dc-val="trades-cnt">0笔</span></div><div class="sim-dc-trades-list" data-dc-slot="trades"><div class="sim-dc-trades-empty">暂无成交</div></div></section>
    </div>`;

    const mapBy = (attr) => Object.fromEntries(Array.from(el.querySelectorAll(`[${attr}]`)).map((n) => [n.getAttribute(attr), n]));
    refs = {
      v: mapBy('data-dc-val'), a: mapBy('data-dc-act'), dc: mapBy('data-dc'),
      base0: el.querySelector('[data-dc-basepos="0"]'), base50: el.querySelector('[data-dc-basepos="50"]'),
      buyBtns: Array.from(el.querySelectorAll('[data-dc-ord^="BUY:"]')), sellBtns: Array.from(el.querySelectorAll('[data-dc-ord^="SELL:"]')), logicBtns: Array.from(el.querySelectorAll('[data-dc-logic]')),
    };
    const ACT_MAP = {
      'toggle-picker': () => { setPickerOpen(!pickerOpen); if (pickerOpen) refs.dc.search?.focus(); },
      'next-random': () => actions.onNextRandom(), 'start-custom': startPickedStock, step1: () => actions.onStep(1), step10: () => actions.onStep(10),
      'toggle-play': () => actions.onTogglePlay(), 'cycle-speed': () => actions.onCycleSpeed(), 'turbo-toggle': () => actions.onToggleTurbo(),
      checkpoint: () => actions.onCheckpoint(), restore: () => actions.onRestore(), reveal: () => actions.onReveal(), pass: () => actions.onPass(), 'save-mistake': () => actions.onSaveMistake(),
    };
    const listeners = [], on = (n, ev, fn) => { if (n) { n.addEventListener(ev, fn); listeners.push([n, ev, fn]); } };
    on(refs.dc.search, 'input', () => { pickedCode = ''; pickedName = ''; if (searchTimer) clearTimeout(searchTimer); const val = refs.dc.search.value.trim(); searchTimer = setTimeout(() => runStockSearch(val), 160); });
    on(refs.dc.search, 'keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); if (searchItems.length && !pickedCode) { pickedCode = searchItems[0].code; pickedName = searchItems[0].name || searchItems[0].code; refs.dc.search.value = `${pickedName} (${pickedCode})`; } startPickedStock(); }
      else if (ev.key === 'Escape') closeDropdown();
    });
    on(refs.dc.date, 'change', () => { pickedDate = refs.dc.date.value; });
    on(refs.dc.blind, 'change', () => actions.onToggleBlind(!!refs.dc.blind.checked));
    on(refs.dc['filter-flat'], 'change', () => actions.onToggleFilterFlat(!!refs.dc['filter-flat'].checked));
    on(el, 'click', (ev) => {
      const pickRow = ev.target.closest('[data-pick-idx]');
      if (pickRow) {
        const it = searchItems[Number(pickRow.dataset.pickIdx)];
        if (it?.code) { pickedCode = it.code; pickedName = it.name || it.code; if (refs.dc.search) refs.dc.search.value = `${pickedName} (${pickedCode})`; closeDropdown(); startPickedStock(); }
        return;
      }
      if (!ev.target.closest('.sim-dc-search')) closeDropdown();
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline) return;
      const d = btn.dataset;
      if (d.dcBasepos != null) actions.onToggleBasePos(Number(d.dcBasepos));
      else if (d.dcLogic) actions.onSelectLogic(d.dcLogic);
      else if (d.dcScen) { setPickerOpen(false); actions.onStartScenario(d.dcScen); }
      else if (d.dcCancelCond) actions.onCancelCond(d.dcCancelCond);
      else if (d.dcOrd) { const [sd, r] = d.dcOrd.split(':'); actions.onOrder(sd, Number(r || 1)); }
      else ACT_MAP[d.dcAct]?.();
    });
    render();
    return { update: render, unmount() { if (searchTimer) { clearTimeout(searchTimer); searchTimer = null; } listeners.forEach(([n, ev, fn]) => n.removeEventListener(ev, fn)); refs = null; rootEl = null; hostApi = null; } };
  }
  return { mount, render, getHostApi: () => hostApi };
}
