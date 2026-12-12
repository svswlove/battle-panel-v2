// 模拟道场 · 模式一：盘中实时模拟盘作战舱
import {
  COND_TYPES, emitToast, esc, extractErrorMessage,
  fmtDate, fmtMoney, fmtNum, fmtPct, normalizeCode, numOrNull, signCls, stockLinkHtml,
} from './helpers.js';

export function createLiveView({ container, api, orderModal, onStateChange }) {
  let universes = [];
  let activeUid = '';
  let detail = null;
  let env = null;
  let showCondForm = false;
  let showCreateForm = false;
  let quickForm = { tsCode: '', qty: '100', price: '' };
  let condForm = { tsCode: '', type: 'stop_loss', triggerPrice: '', trailPct: '5', qty: '100' };
  let loading = false;

  function pickPositions(st, det) {
    if (det && Array.isArray(det.positions_list)) {
      return det.positions_list.filter((p) => Number(p && p.qty || 0) > 0);
    }
    const posMap = (st && st.positions) || {};
    return Object.entries(posMap)
      .map(([code, p]) => Object.assign({ ts_code: code }, p || {}))
      .filter((p) => Number(p.qty || 0) > 0);
  }

  function computeMetrics(st, summary, executions, det) {
    const cash = Number(st.cash || 0);
    const frozen = Number(st.frozen_cash || 0);
    const initCash = Number(st.initial_cash || 500000);
    const positions = pickPositions(st, det);
    const mv = positions.reduce((acc, p) => {
      const px = Number(p.last_price || p.avg_cost || 0);
      return acc + Number(p.qty || 0) * px;
    }, 0);
    const equity = summary && numOrNull(summary.equity) != null ? Number(summary.equity) : (cash + mv);
    const pnl = equity - initCash;
    const retPct = initCash > 0 ? (pnl / initCash) * 100 : 0;
    const posPct = equity > 0 ? (mv / equity) * 100 : 0;
    const capPct = numOrNull(env && (env.position_cap_pct ?? (env.position_cap && env.position_cap.final_pct)));
    const execs = Array.isArray(executions) ? executions : [];
    const violCnt = execs.filter((e) => Array.isArray(e.discipline_flags) && e.discipline_flags.length > 0).length;
    const discScore = execs.length > 0 ? Math.max(0, Math.round(100 - (violCnt / execs.length) * 100)) : 100;
    return { cash, frozen, initCash, mv, equity, pnl, retPct, posPct, capPct, positions, violCnt, execCnt: execs.length, discScore };
  }

  async function load(preferUid) {
    loading = true;
    render();
    try {
      const [uRes, bootRes] = await Promise.all([
        api.get('/universes?mode=live_paper').catch(() => null),
        api.get('/bootstrap').catch(() => null),
      ]);
      const rawList = (uRes && (uRes.universes || uRes.items)) || [];
      const bootList = (bootRes && Array.isArray(bootRes.universes))
        ? bootRes.universes.filter((u) => u && u.mode === 'live_paper' && !u.archived)
        : [];
      const merged = new Map();
      for (const item of rawList.concat(bootList)) {
        if (item && item.uid) merged.set(item.uid, item);
      }
      if (bootRes && bootRes.active_live && bootRes.active_live.uid && !merged.has(bootRes.active_live.uid)) {
        merged.set(bootRes.active_live.uid, bootRes.active_live);
      }
      universes = Array.from(merged.values());
      if (bootRes && (bootRes.live_env || bootRes.env)) env = bootRes.live_env || bootRes.env;
      let target = preferUid || activeUid || (bootRes && (bootRes.active_live_id || (bootRes.active_live && bootRes.active_live.uid))) || '';
      if (!target && universes.length) target = universes[0].uid;
      if (!target) {
        const created = await api.post('/universes', { name: '默认盘中模拟盘', mode: 'live_paper', initial_cash: 500000, set_active: true });
        target = (created && (created.uid || (created.universe && created.universe.uid))) || '';
        if (target) universes = [{ uid: target, name: '默认盘中模拟盘', mode: 'live_paper' }];
      }
      activeUid = target;
      if (activeUid) {
        detail = await api.get('/universe/' + encodeURIComponent(activeUid));
        if (detail && (detail.env_snapshot || detail.env)) env = detail.env_snapshot || detail.env;
        const loadedU = detail && (detail.universe || detail.state);
        if (!universes.some((u) => u && u.uid === activeUid)) {
          universes.unshift({ uid: activeUid, name: (loadedU && loadedU.name) || '主模拟盘', mode: 'live_paper' });
        }
      } else {
        detail = null;
      }
      if (typeof onStateChange === 'function') {
        const st = (detail && (detail.universe || detail.state)) || detail || {};
        onStateChange({ livePositions: pickPositions(st, detail).length, liveUid: activeUid });
      }
    } catch (err) {
      emitToast('加载盘中模拟盘失败：' + extractErrorMessage(err));
    } finally {
      loading = false;
      render();
    }
  }

  function render() {
    if (!container) return;
    if (loading && !detail) {
      container.innerHTML = '<div class="sim-loading"><i class="sim-spin"></i><span>正在连接盘中模拟作战舱…</span></div>';
      return;
    }
    const st = (detail && (detail.universe || detail.state)) || detail || {};
    const summary = (detail && detail.summary) || null;
    const executions = (detail && detail.executions) || [];
    const pending = Array.isArray(st.pending_orders) ? st.pending_orders : [];
    const conds = Array.isArray(st.cond_orders) ? st.cond_orders.filter((c) => String(c.status || 'ACTIVE').toUpperCase() === 'ACTIVE') : [];
    const m = computeMetrics(st, summary, executions, detail);
    const overCap = m.capPct != null && m.posPct > m.capPct + 0.1;
    const gate = String((env && env.gate_status) || '').toLowerCase();
    const gateLabel = gate === 'red' ? '红灯禁开仓' : (gate === 'yellow' ? '黄灯控仓' : '绿灯可战');
    const gateCls = gate === 'red' ? 'danger' : (gate === 'yellow' ? 'warn' : 'down');

    const selectList = universes.slice();
    if (activeUid && !selectList.some((u) => u && u.uid === activeUid)) {
      selectList.unshift({ uid: activeUid, name: st.name || '主模拟盘', mode: 'live_paper' });
    }

    container.innerHTML = ''
      + '<div class="sim-kpi-grid">'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>总资产</span><span class="sim-pill ' + gateCls + '">' + gateLabel + '</span></div>'
      + '    <div class="sim-kpi-val">' + fmtMoney(m.equity) + '</div>'
      + '    <div class="sim-kpi-sub">初始 ' + fmtMoney(m.initCash) + '</div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>累计盈亏</span><span class="sim-mono ' + signCls(m.retPct) + '">' + fmtPct(m.retPct) + '</span></div>'
      + '    <div class="sim-kpi-val ' + signCls(m.pnl) + '">' + (m.pnl > 0 ? '+' : '') + fmtMoney(m.pnl) + '</div>'
      + '    <div class="sim-kpi-sub">已实现 ' + fmtMoney(st.realized_pnl || 0) + '</div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>可用现金</span><span class="sim-muted">市值 ' + fmtMoney(m.mv) + '</span></div>'
      + '    <div class="sim-kpi-val">' + fmtMoney(m.cash - m.frozen) + '</div>'
      + '    <div class="sim-kpi-sub">挂单冻结 ' + fmtMoney(m.frozen) + '</div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>当前仓位 vs AMV红线</span>'
      + '    <span class="sim-pill ' + (overCap ? 'danger' : 'accent') + '">' + (m.capPct != null ? ('红线 ' + fmtNum(m.capPct, 0) + '%') : '红线 —') + '</span></div>'
      + '    <div class="sim-kpi-val ' + (overCap ? 'sim-danger' : '') + '">' + fmtNum(m.posPct, 1) + '%</div>'
      + '    <div class="sim-bar-track"><div class="sim-bar-fill ' + (overCap ? 'is-over' : 'is-up') + '" style="width:' + Math.min(100, m.posPct).toFixed(1) + '%"></div></div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>纪律评分</span>'
      + '    <span class="sim-pill ' + (m.violCnt > 0 ? 'warn' : 'down') + '">' + (m.violCnt > 0 ? ('违纪 ' + m.violCnt + ' 笔') : '零违纪') + '</span></div>'
      + '    <div class="sim-kpi-val">' + m.discScore + '<small style="font-size:0.75rem;font-weight:500"> /100</small></div>'
      + '    <div class="sim-kpi-sub">总成交 ' + m.execCnt + ' 笔</div></div></div>'

      + '<div class="sim-toolbar">'
      + '  <span class="sim-muted">模拟宇宙：</span>'
      + '  <select class="sim-sel sim-uid-sel" data-act="switch-uid">'
      + selectList.map((u) => '<option value="' + esc(u.uid) + '"' + (u.uid === activeUid ? ' selected' : '') + '>' + esc(u.name || u.uid) + '</option>').join('')
      + '  </select>'
      + '  <button type="button" class="sim-btn mini" data-act="toggle-create">+ 新建宇宙</button>'
      + '  <button type="button" class="sim-btn mini" data-act="reset-cash">↺ 重置资金</button>'
      + '  <button type="button" class="sim-btn mini warn" data-act="import-legacy">📥 导入旧模拟盘47笔流水</button>'
      + '  <div style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap">'
      + '    <button type="button" class="sim-btn mini" data-act="pass-day">🛑 记一次克制空仓 PASS</button>'
      + '    <button type="button" class="sim-btn mini" data-act="toggle-cond">+ 添加条件单</button>'
      + '    <button type="button" class="sim-btn primary mini" data-act="open-ticket">⚡ 极速下单</button>'
      + '  </div></div>'
      + (showCreateForm ? renderCreateForm() : '')
      + (showCondForm ? renderCondForm() : '')

      + '<div class="sim-grid-2">'
      + '  <div style="display:flex;flex-direction:column;gap:12px;min-width:0">'
      + renderPositionsCard(m.positions, st)
      + renderOrdersCard(pending, conds)
      + '  </div>'
      + '  <div style="display:flex;flex-direction:column;gap:12px;min-width:0">'
      + renderQuickTicketBar(st)
      + renderExecutionsCard(executions)
      + '  </div></div>';

    bindEvents(st, m);
  }

  function renderCreateForm() {
    return '<div class="sim-quick-bar"><span class="sim-accent">新建模拟宇宙：</span>'
      + '<input class="sim-inp" data-cf="name" placeholder="宇宙名称，如：主线聚焦实验舱" style="min-width:180px" />'
      + '<input class="sim-inp sim-mono" data-cf="cash" type="number" value="500000" step="50000" style="width:120px" />'
      + '<button type="button" class="sim-btn primary mini" data-act="confirm-create">确认创建</button>'
      + '<button type="button" class="sim-btn mini" data-act="toggle-create">取消</button></div>';
  }

  function renderCondForm() {
    const curType = COND_TYPES.find((c) => c.id === condForm.type) || COND_TYPES[0];
    return '<div class="sim-quick-bar"><span class="sim-accent">新增条件单：</span>'
      + '<input class="sim-inp sim-mono" data-cond="tsCode" value="' + esc(condForm.tsCode) + '" placeholder="代码 如 300750" style="width:116px" />'
      + '<select class="sim-sel" data-cond="type">'
      + COND_TYPES.map((t) => '<option value="' + esc(t.id) + '"' + (t.id === condForm.type ? ' selected' : '') + '>' + esc(t.label) + '</option>').join('')
      + '</select>'
      + (curType.needPrice ? '<input class="sim-inp sim-mono" data-cond="triggerPrice" type="number" step="0.01" value="' + esc(condForm.triggerPrice) + '" placeholder="触发价" style="width:92px" />' : '')
      + (curType.needTrail ? '<input class="sim-inp sim-mono" data-cond="trailPct" type="number" step="0.5" value="' + esc(condForm.trailPct) + '" placeholder="回撤%" style="width:80px" />' : '')
      + '<input class="sim-inp sim-mono" data-cond="qty" type="number" step="100" value="' + esc(condForm.qty) + '" placeholder="股数" style="width:92px" />'
      + '<button type="button" class="sim-btn primary mini" data-act="confirm-cond">✓ 挂条件单</button>'
      + '<button type="button" class="sim-btn mini" data-act="toggle-cond">收起</button></div>';
  }

  function renderPositionsCard(positions, st) {
    const rows = positions.map((p) => {
      const qty = Number(p.qty || 0);
      const avail = Number(p.available_qty != null ? p.available_qty : 0);
      const cost = Number(p.avg_cost || 0);
      const last = Number(p.last_price || cost);
      const pnl = (last - cost) * qty;
      const pnlPct = cost > 0 ? ((last / cost) - 1) * 100 : 0;
      const locked = qty - avail;
      return '<tr><td><div style="display:flex;flex-direction:column;gap:2px">'
        + stockLinkHtml(p.ts_code, p.name || p.ts_code)
        + '<span class="sim-mono sim-muted" style="font-size:0.68rem">' + esc(p.ts_code) + '</span></div></td>'
        + '<td class="n"><div>' + qty + '</div><div>'
        + (avail > 0 ? '<span class="sim-pill down">可卖 ' + avail + '</span>' : '<span class="sim-pill warn">T+1 锁仓</span>')
        + (locked > 0 && avail > 0 ? ' <span class="sim-muted" style="font-size:0.66rem">锁' + locked + '</span>' : '') + '</div></td>'
        + '<td class="n"><div>' + fmtNum(cost, 2) + '</div><div class="sim-muted">' + fmtNum(last, 2) + '</div></td>'
        + '<td class="n ' + signCls(pnl) + '"><div>' + (pnl > 0 ? '+' : '') + fmtMoney(pnl, false) + '</div><div>' + fmtPct(pnlPct) + '</div></td>'
        + '<td class="n sim-warn">' + (p.stop_loss_1r ? fmtNum(p.stop_loss_1r, 2) : '—') + '</td>'
        + '<td class="c"><div style="display:inline-flex;gap:4px">'
        + '<button type="button" class="sim-btn sell mini" data-sell-code="' + esc(p.ts_code) + '"' + (avail <= 0 ? ' disabled title="T+1 今日买入不可卖"' : '') + '>卖出</button>'
        + '<button type="button" class="sim-btn mini" data-cond-code="' + esc(p.ts_code) + '" title="为此持仓设条件单">条件</button>'
        + '</div></td></tr>';
    }).join('');
    return '<section class="sim-card"><div class="sim-card-hd"><h3>📦 当前持仓 <span class="sim-pill accent">' + positions.length + ' 只</span></h3>'
      + '<span class="sim-muted sim-mono">交易日 ' + fmtDate(st.trade_date) + ' · 点股名直接弹 K 线</span></div>'
      + (positions.length
        ? '<div class="sim-tbl-wrap"><table class="sim-tbl"><thead><tr><th>标的</th><th class="n">持仓 / T+1</th><th class="n">成本 / 现价</th><th class="n">浮盈(%)</th><th class="n">1R止损</th><th class="c">操作</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
        : '<div class="sim-empty-inline">当前空仓。保持耐心等待买点，或点击「极速下单」建立第一笔计划单。</div>')
      + '</section>';
  }

  function renderOrdersCard(pending, conds) {
    const pRows = pending.map((o) => '<tr><td>' + stockLinkHtml(o.ts_code, o.name || o.ts_code) + '</td>'
      + '<td><span class="sim-pill ' + (o.side === 'BUY' ? 'up' : 'down') + '">' + (o.side === 'BUY' ? '限价买' : '限价卖') + '</span></td>'
      + '<td class="n">' + fmtNum(o.limit_price || o.price, 2) + ' × ' + (o.qty || 0) + '</td>'
      + '<td class="c"><button type="button" class="sim-btn danger mini" data-cancel-ord="' + esc(o.order_id || o.id) + '">撤单</button></td></tr>').join('');
    const cRows = conds.map((c) => {
      const meta = COND_TYPES.find((x) => x.id === c.type);
      const condDesc = c.type === 'trailing_sell' ? ('回撤 ' + fmtNum(c.trail_pct, 1) + '%') : (c.type === 'ma5_break' ? '破 MA5' : ('触发 ' + fmtNum(c.trigger_price, 2)));
      return '<tr><td>' + stockLinkHtml(c.ts_code, c.name || c.ts_code) + '</td>'
        + '<td><span class="sim-pill accent">' + esc((meta && meta.label) || c.type) + '</span></td>'
        + '<td class="n">' + condDesc + ' · ' + (c.qty || 0) + '股</td>'
        + '<td class="c"><button type="button" class="sim-btn danger mini" data-cancel-cond="' + esc(c.cond_id || c.id) + '">撤销</button></td></tr>';
    }).join('');
    return '<section class="sim-card"><div class="sim-card-hd"><h3>🎯 活动挂单 & 条件单</h3>'
      + '<span class="sim-muted">挂单 ' + pending.length + ' · 条件单 ' + conds.length + '</span></div>'
      + ((pending.length || conds.length)
        ? '<div class="sim-tbl-wrap"><table class="sim-tbl"><thead><tr><th>标的</th><th>类型</th><th class="n">条件 / 数量</th><th class="c">撤单</th></tr></thead><tbody>' + pRows + cRows + '</tbody></table></div>'
        : '<div class="sim-empty-inline">暂无活动挂单或条件单。建议持仓都挂上「止损/移动止盈/破MA5」防线。</div>')
      + '</section>';
  }

  function renderQuickTicketBar(st) {
    return '<section class="sim-card"><div class="sim-card-hd"><h3>⚡ 快捷下单入口</h3><span class="sim-muted">自动走纪律直检与 3 秒冷静期</span></div>'
      + '<div class="sim-quick-bar">'
      + '<input class="sim-inp sim-mono" data-qf="tsCode" value="' + esc(quickForm.tsCode) + '" placeholder="代码 如 300750" style="flex:1;min-width:110px" />'
      + '<input class="sim-inp sim-mono" data-qf="price" type="number" step="0.01" value="' + esc(quickForm.price) + '" placeholder="价(空=市价)" style="width:96px" />'
      + '<input class="sim-inp sim-mono" data-qf="qty" type="number" step="100" value="' + esc(quickForm.qty) + '" placeholder="股数" style="width:84px" />'
      + '<button type="button" class="sim-btn buy mini" data-quick-side="BUY">买</button>'
      + '<button type="button" class="sim-btn sell mini" data-quick-side="SELL">卖</button>'
      + '</div><div class="sim-muted" style="font-size:0.7rem;margin-top:6px">提示：买前设 1R 止损并选 1 秒逻辑标签，系统将同步冻结当下 AMV 周期与情绪上下文。当前宇宙：<b>' + esc(st.name || activeUid) + '</b></div></section>';
  }

  function renderExecutionsCard(executions) {
    const list = (Array.isArray(executions) ? executions : []).slice().reverse().slice(0, 30);
    const rows = list.map((e) => {
      const flags = Array.isArray(e.discipline_flags) ? e.discipline_flags : [];
      const isViol = flags.length > 0;
      return '<tr><td><div style="display:flex;align-items:center;gap:5px">'
        + '<span class="sim-pill ' + (e.side === 'BUY' ? 'up' : 'down') + '">' + (e.side === 'BUY' ? '买' : '卖') + '</span>'
        + stockLinkHtml(e.ts_code, e.name || e.ts_code) + '</div>'
        + '<div class="sim-muted sim-mono" style="font-size:0.66rem">' + esc(String(e.ts || fmtDate(e.trade_date)).slice(5, 16)) + '</div></td>'
        + '<td class="n"><div>' + fmtNum(e.price, 2) + ' × ' + (e.qty || 0) + '</div>'
        + '<div class="sim-muted" style="font-size:0.66rem">费 ' + fmtNum(e.fee, 2) + '</div></td>'
        + '<td><div>' + (isViol
          ? '<span class="sim-pill danger" title="' + esc(flags.join(', ')) + '">[违纪] ' + esc(flags[0]) + '</span>'
          : '<span class="sim-pill accent">[计划内]</span>') + '</div>'
        + '<div class="sim-muted" style="font-size:0.67rem">' + esc(e.logic_tag || e.tag || '未标记') + '</div></td></tr>';
    }).join('');
    return '<section class="sim-card"><div class="sim-card-hd"><h3>📜 近期成交 & 纪律徽标流水</h3><span class="sim-muted">最近 ' + list.length + ' 笔</span></div>'
      + (list.length
        ? '<div class="sim-tbl-wrap"><table class="sim-tbl"><thead><tr><th>标的 / 时间</th><th class="n">成交价 × 股数</th><th>纪律 / 逻辑</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
        : '<div class="sim-empty-inline">暂无成交记录。</div>')
      + '</section>';
  }

  function openTicket(st, m, preset) {
    const code = normalizeCode(preset.tsCode || '');
    const pos = m.positions.find((p) => normalizeCode(p.ts_code) === code);
    orderModal.open(Object.assign({
      uid: activeUid,
      universeName: st.name || activeUid,
      availCash: Math.max(0, m.cash - m.frozen),
      availQty: pos ? Number(pos.available_qty || 0) : 0,
      name: pos ? (pos.name || '') : '',
      refPrice: pos ? Number(pos.last_price || pos.avg_cost || 0) : 0,
    }, preset));
  }

  function bindEvents(st, m) {
    const sel = container.querySelector('[data-act="switch-uid"]');
    if (sel) sel.addEventListener('change', () => load(sel.value));
    container.querySelectorAll('[data-qf]').forEach((inp) => inp.addEventListener('input', () => { quickForm[inp.dataset.qf] = inp.value; }));
    container.querySelectorAll('[data-cond]').forEach((inp) => {
      const evName = inp.tagName === 'SELECT' ? 'change' : 'input';
      inp.addEventListener(evName, () => {
        condForm[inp.dataset.cond] = inp.value;
        if (inp.dataset.cond === 'type') render();
      });
    });

    container.onclick = async (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled) return;
      if (btn.dataset.openKline) return;
      const act = btn.dataset.act;
      if (act === 'open-ticket') { openTicket(st, m, { side: 'BUY' }); return; }
      if (act === 'toggle-create') { showCreateForm = !showCreateForm; render(); return; }
      if (act === 'toggle-cond') { showCondForm = !showCondForm; render(); return; }
      if (act === 'confirm-create') {
        const name = (container.querySelector('[data-cf="name"]')?.value || '').trim() || '新建模拟盘';
        const cash = Math.max(10000, Number(container.querySelector('[data-cf="cash"]')?.value || 500000));
        try {
          const res = await api.post('/universes', { name, mode: 'live_paper', initial_cash: cash, set_active: true });
          showCreateForm = false;
          emitToast('✓ 已新建模拟宇宙：' + name);
          await load((res && (res.uid || (res.universe && res.universe.uid))) || '');
        } catch (err) { emitToast('创建失败：' + extractErrorMessage(err)); }
        return;
      }
      if (act === 'reset-cash') {
        if (!activeUid) return;
        const val = typeof window !== 'undefined' && typeof window.prompt === 'function'
          ? window.prompt('请输入重置后的初始资金（元，默认 500000）：', String(st.initial_cash || 500000))
          : String(st.initial_cash || 500000);
        if (val === null) return;
        try {
          await api.post('/universe/' + encodeURIComponent(activeUid) + '/reset', { initial_cash: Math.max(10000, Number(val) || 500000) });
          emitToast('✓ 模拟账户已重置');
          await load(activeUid);
        } catch (err) { emitToast('重置失败：' + extractErrorMessage(err)); }
        return;
      }
      if (act === 'import-legacy') {
        try {
          const res = await api.post('/live/import_legacy', { uid: activeUid });
          const cnt = (res && (res.imported ?? res.imported_count ?? res.count ?? res.executions_imported)) || 0;
          emitToast('✓ 已导入旧模拟盘历史流水（' + cnt + ' 笔）');
          await load((res && res.uid) || activeUid);
        } catch (err) { emitToast('导入失败：' + extractErrorMessage(err)); }
        return;
      }
      if (act === 'pass-day') {
        if (!activeUid) return;
        try {
          await api.post('/universe/' + encodeURIComponent(activeUid) + '/pass', { mood_tag: '冷静', note: '盘中克制观望，管住手不乱开仓' });
          emitToast('✓ 已记录一次「克制空仓 PASS」，Tiltmeter 上头指数降低');
          await load(activeUid);
        } catch (err) { emitToast('记录失败：' + extractErrorMessage(err)); }
        return;
      }
      if (act === 'confirm-cond') {
        const code = normalizeCode(condForm.tsCode);
        if (!code) { emitToast('请输入条件单证券代码'); return; }
        const curType = COND_TYPES.find((t) => t.id === condForm.type) || COND_TYPES[0];
        try {
          await api.post('/universe/' + encodeURIComponent(activeUid) + '/cond_order', {
            ts_code: code, type: condForm.type, side: curType.side,
            trigger_price: curType.needPrice ? numOrNull(condForm.triggerPrice) : null,
            trail_pct: curType.needTrail ? numOrNull(condForm.trailPct) : null,
            qty: Math.max(100, Math.floor(Number(condForm.qty) || 100)),
          });
          showCondForm = false;
          emitToast('✓ 已挂条件单：' + code + ' · ' + curType.label);
          await load(activeUid);
        } catch (err) { emitToast('添加条件单失败：' + extractErrorMessage(err)); }
        return;
      }
      if (btn.dataset.quickSide) {
        openTicket(st, m, {
          side: btn.dataset.quickSide, tsCode: quickForm.tsCode,
          price: quickForm.price, orderType: quickForm.price ? 'limit' : 'market',
          qty: Number(quickForm.qty) || 100,
        });
        return;
      }
      if (btn.dataset.sellCode) {
        const pos = m.positions.find((p) => p.ts_code === btn.dataset.sellCode);
        openTicket(st, m, { side: 'SELL', tsCode: btn.dataset.sellCode, qty: pos ? pos.available_qty : 100 });
        return;
      }
      if (btn.dataset.condCode) {
        const pos = m.positions.find((p) => p.ts_code === btn.dataset.condCode);
        condForm.tsCode = btn.dataset.condCode;
        condForm.qty = String(pos ? pos.qty : 100);
        condForm.triggerPrice = pos && pos.stop_loss_1r ? String(pos.stop_loss_1r) : '';
        showCondForm = true;
        render();
        return;
      }
      if (btn.dataset.cancelOrd) {
        try {
          await api.post('/universe/' + encodeURIComponent(activeUid) + '/order/' + encodeURIComponent(btn.dataset.cancelOrd) + '/cancel', {});
          emitToast('✓ 已撤单');
          await load(activeUid);
        } catch (err) { emitToast('撤单失败：' + extractErrorMessage(err)); }
        return;
      }
      if (btn.dataset.cancelCond) {
        try {
          await api.post('/universe/' + encodeURIComponent(activeUid) + '/cond_order/' + encodeURIComponent(btn.dataset.cancelCond) + '/cancel', {});
          emitToast('✓ 已撤销条件单');
          await load(activeUid);
        } catch (err) { emitToast('撤销失败：' + extractErrorMessage(err)); }
      }
    };
  }

  return { load, refresh: () => load(activeUid), getActiveUid: () => activeUid, destroy: () => {} };
}
