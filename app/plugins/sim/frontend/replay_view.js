// 模拟道场 · 模式三：整面板时光机发射台 & 战役指挥室
import {
  emitToast, esc, extractErrorMessage, fmtDate, fmtMoney, fmtNum, fmtPct,
  normalizeCode, numOrNull, renderMarkdownSafe, signCls, stockLinkHtml,
} from './helpers.js';

const ACTIVE_PANELS = ['仪表盘', 'K线', '板块', '情绪', '温度计', '复盘', '自选', '盘中', '模拟道场'];
const LOCKED_PANELS = ['概念', '估值', '运维', '预警', '选股', '事件', '大霄'];

const simShell = () => ((typeof window !== 'undefined' && window.__v2SimShell) ? window.__v2SimShell : null);
const isoToDate8 = (s) => String(s || '').replace(/\D/g, '').slice(0, 8);
const date8ToIso = (d8) => {
  const s = isoToDate8(d8);
  return s.length === 8 ? (s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8)) : '';
};

export function createReplayView({ container, api, orderModal, onReplayChange }) {
  let windowsData = null;
  let activeSession = null;
  let revealPayload = null;
  let eventFeed = [];
  let customForm = { startDate: '', days: 5, initialCash: 500000, name: '' };
  let noteLines = ['', '', ''];
  let watchInput = '';
  let busy = false;
  let loading = false;

  function syncNoteFromSession(s) {
    const entry = s && s.premarket_note;
    if (!entry) { noteLines = ['', '', '']; return; }
    const content = (typeof entry === 'object' && entry !== null) ? (entry.content ?? entry) : entry;
    if (content && Array.isArray(content.lines)) {
      noteLines = [String(content.lines[0] || ''), String(content.lines[1] || ''), String(content.lines[2] || '')];
    } else if (Array.isArray(content)) {
      noteLines = [String(content[0] || ''), String(content[1] || ''), String(content[2] || '')];
    } else {
      const txt = (content && typeof content === 'object') ? (content.text || '') : String(content || '');
      const parts = txt.split(/\r?\n/);
      noteLines = [parts[0] || '', parts[1] || '', parts[2] || ''];
    }
  }

  async function load() {
    loading = true;
    render();
    try {
      const [winRes, actRes] = await Promise.all([
        api.get('/replay/windows').catch(() => null),
        api.get('/replay/active').catch(() => null),
      ]);
      windowsData = winRes || {};
      const ws = windowsData.windows || windowsData;
      const ff = ws.full_fidelity || {};
      const c65 = ws.campaign_65d || {};
      if (!customForm.startDate) {
        const defD = ff.start || c65.end || '';
        if (defD) customForm.startDate = date8ToIso(defD);
      }
      if (actRes && actRes.active !== false && (actRes.session || actRes.session_id || actRes.uid)) {
        activeSession = actRes.session || actRes;
        revealPayload = actRes.reveal || activeSession.reveal_data || null;
        if (Array.isArray(activeSession.breakpoints)) eventFeed = activeSession.breakpoints.slice().reverse();
        syncNoteFromSession(activeSession);
      } else {
        activeSession = null;
        revealPayload = null;
        eventFeed = [];
      }
      if (typeof onReplayChange === 'function') onReplayChange(activeSession);
    } catch (err) {
      emitToast('读取时光机状态失败：' + extractErrorMessage(err));
    } finally {
      loading = false;
      render();
    }
  }

  async function startReplay(opts) {
    if (busy) return;
    const start8 = isoToDate8(opts.start_date || customForm.startDate);
    if (start8.length !== 8) { emitToast('请先选择合法的历史起始交易日'); return; }
    busy = true;
    render();
    try {
      const res = await api.post('/replay/start', {
        start_date: start8,
        campaign_days: Number(opts.campaign_days || customForm.days || 5),
        initial_cash: Number(opts.initial_cash || customForm.initialCash || 500000),
        name: opts.name || customForm.name || ('时光战役 ' + fmtDate(start8)),
        preset_id: opts.preset_id || null,
      });
      activeSession = (res && res.session) || res;
      revealPayload = null;
      eventFeed = Array.isArray(activeSession && activeSession.breakpoints) ? activeSession.breakpoints.slice().reverse() : [];
      syncNoteFromSession(activeSession);
      const shell = simShell();
      if (shell && typeof shell.enterReplay === 'function') shell.enterReplay(activeSession);
      emitToast('🚀 时空穿越已激活！顶部 Chrono HUD 已点亮，全站进入防剧透回放态');
      if (typeof onReplayChange === 'function') onReplayChange(activeSession);
    } catch (err) {
      emitToast('开启时光机失败：' + extractErrorMessage(err));
    } finally {
      busy = false;
      render();
    }
  }

  async function doStep(params) {
    if (!activeSession || busy) return;
    busy = true;
    render();
    try {
      const shell = simShell();
      const res = shell && typeof shell.step === 'function'
        ? await shell.step(params)
        : await api.post('/replay/step', Object.assign({ session_id: activeSession.session_id || activeSession.uid }, params));
      if (res && res.session) activeSession = res.session;
      if (res && Array.isArray(res.events) && res.events.length) {
        eventFeed = res.events.concat(eventFeed).slice(0, 40);
      }
      await load();
    } catch (err) {
      emitToast('时光推进失败：' + extractErrorMessage(err));
      busy = false;
      render();
    }
  }

  async function doReveal() {
    if (!activeSession || busy) return;
    busy = true;
    render();
    try {
      const shell = simShell();
      const res = shell && typeof shell.reveal === 'function'
        ? await shell.reveal({})
        : await api.post('/replay/reveal', { session_id: activeSession.session_id || activeSession.uid });
      if (res) {
        revealPayload = res.reveal || (res.session && res.session.reveal_data) || res;
        if (res.session) activeSession = res.session;
      }
      await load();
    } catch (err) {
      emitToast('破壁揭晓失败：' + extractErrorMessage(err));
      busy = false;
      render();
    }
  }

  async function doNextDay() {
    if (!activeSession || busy) return;
    busy = true;
    render();
    try {
      const shell = simShell();
      const res = shell && typeof shell.nextDay === 'function'
        ? await shell.nextDay({})
        : await api.post('/replay/next_day', { session_id: activeSession.session_id || activeSession.uid });
      if (res && res.session) activeSession = res.session;
      revealPayload = null;
      await load();
    } catch (err) {
      emitToast('推进次日失败：' + extractErrorMessage(err));
      busy = false;
      render();
    }
  }

  async function doStop() {
    if (!activeSession || busy) return;
    busy = true;
    try {
      await api.post('/replay/stop', { session_id: activeSession.session_id || activeSession.uid });
      activeSession = null;
      revealPayload = null;
      eventFeed = [];
      const shell = simShell();
      if (shell && typeof shell.exitReplay === 'function') shell.exitReplay({ hardReload: false });
      emitToast('✓ 时光机战役已结束，恢复实盘模式');
      if (typeof onReplayChange === 'function') onReplayChange(null);
    } catch (err) {
      emitToast('结束战役失败：' + extractErrorMessage(err));
    } finally {
      busy = false;
      render();
    }
  }

  function renderWindowsBar() {
    const ws = (windowsData && windowsData.windows) || windowsData || {};
    const cards = [
      { key: 'full_fidelity', title: '满血 20 日（含快讯+复盘+分钟）', badge: '最高保真', cls: 'up' },
      { key: 'campaign_65d', title: '65 日高保真战役（含日复盘+分钟）', badge: '推荐战役', cls: 'accent' },
      { key: 'dojo_2y', title: '2 年分钟库（5m/1m + AMV）', badge: '宽广跨度', cls: 'warn' },
    ];
    return '<section class="sim-card"><div class="sim-card-hd"><h3>🗓 三大历史数据窗口透明标尺</h3>'
      + '<span class="sim-muted">恪守防剧透铁律：绝不造假分时，超窗模块诚实标灰</span></div>'
      + '<div class="sim-win-grid">' + cards.map((c) => {
        const w = ws[c.key] || {};
        return '<div class="sim-win-card"><div style="display:flex;justify-content:space-between;gap:6px"><b>' + c.title + '</b>'
          + '<span class="sim-pill ' + c.cls + '">' + c.badge + '</span></div>'
          + '<div class="sim-mono sim-accent">' + (w.start && w.end ? (fmtDate(w.start) + ' ~ ' + fmtDate(w.end)) : '扫描中') + '</div></div>';
      }).join('') + '</div>'
      + '<div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:9px;font-size:0.72rem">'
      + '<div><span class="sim-pill down">核心 7+1 联动激活</span> ' + ACTIVE_PANELS.join(' · ') + '</div>'
      + '<div><span class="sim-pill warn">防剧透自动锁定</span> ' + LOCKED_PANELS.join(' · ') + '</div></div></section>';
  }

  function renderLaunchpad() {
    const presets = (windowsData && windowsData.presets) || [];
    container.innerHTML = renderWindowsBar()
      + '<section class="sim-card"><div class="sim-card-hd"><h3>🎬 精选经典历史战役（一键穿越）</h3>'
      + '<span class="sim-muted">从本地真实行情与《日复盘》自动精选</span></div>'
      + (presets.length ? '<div class="sim-scen-grid">' + presets.map((p, i) => '<article class="sim-scen-card">'
        + '<div class="sim-scen-top"><span class="sim-scen-title">' + esc(p.title || p.name || ('经典战役 #' + (i + 1))) + '</span>'
        + '<span class="sim-pill accent sim-mono">' + fmtDate(p.start_date) + '</span></div>'
        + '<p class="sim-scen-desc">' + esc(p.subtitle || p.desc || '真实历史转折窗口多日连续推演') + '</p>'
        + '<div class="sim-chips-wrap">' + (p.tags || []).slice(0, 3).map((tg) => '<span class="sim-pill">' + esc(tg) + '</span>').join('') + '</div>'
        + '<div style="display:flex;justify-content:space-between;align-items:center;font-size:0.71rem" class="sim-muted">'
        + '<span>' + (p.campaign_days || 5) + ' 交易日 · ' + esc(p.tier_label || '高保真') + '</span>'
        + '<button type="button" class="sim-btn primary mini" data-preset="' + i + '"' + (busy ? ' disabled' : '') + '>🚀 立即穿越</button></div></article>').join('') + '</div>'
        : '<div class="sim-empty-inline">暂未加载预设战役，可直接在下方自定义任意历史日期穿越。</div>')
      + '</section><section class="sim-card"><div class="sim-card-hd"><h3>🧭 自定义时空穿越发射台</h3>'
      + '<span class="sim-muted">启动后自动点亮顶部 Chrono HUD，全站数据同步退回选定历史时刻</span></div>'
      + '<div class="sim-quick-bar">'
      + '<label class="sim-muted">起始日 <input class="sim-inp sim-mono" type="date" data-rf="startDate" value="' + esc(customForm.startDate) + '" /></label>'
      + '<label class="sim-muted">战役天数 <input class="sim-inp sim-mono" type="number" min="1" max="15" data-rf="days" value="' + esc(customForm.days) + '" style="width:68px" /></label>'
      + '<label class="sim-muted">初始资金 <input class="sim-inp sim-mono" type="number" step="50000" min="10000" data-rf="initialCash" value="' + esc(customForm.initialCash) + '" style="width:110px" /></label>'
      + '<input class="sim-inp" data-rf="name" value="' + esc(customForm.name) + '" placeholder="战役代号（选填）" style="flex:1;min-width:140px" />'
      + '<button type="button" class="sim-btn primary" data-act="start-custom"' + (busy ? ' disabled' : '') + '>🚀 开启全盘时空穿越</button></div></section>';

    container.querySelectorAll('[data-rf]').forEach((inp) => inp.addEventListener('input', () => { customForm[inp.dataset.rf] = inp.value; }));
    container.onclick = (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled) return;
      if (btn.dataset.preset != null) {
        const p = presets[Number(btn.dataset.preset)];
        if (p) startReplay({ start_date: p.start_date, campaign_days: p.campaign_days || 5, name: p.title || p.name, preset_id: p.id });
      } else if (btn.dataset.act === 'start-custom') { startReplay({}); }
    };
  }

  function renderRevealSplit(s) {
    const rv = revealPayload || s.reveal_data || {};
    const lp = rv.left_pane || {};
    const rp = rv.right_pane || {};
    const mdText = (rp.daily_review && rp.daily_review.content) || rv.daily_review_md || '';
    const grid = rp.six_grid || {};
    const todayExecs = lp.today_executions || [];
    const filledNotes = noteLines.filter((x) => x.trim());
    return '<section class="sim-card"><div class="sim-card-hd"><h3>🔓 15:00 破壁揭晓 · 盘前预判 vs 当年真实《日复盘》</h3>'
      + (s.can_next_day
        ? '<button type="button" class="sim-btn primary mini" data-act="next-day">⏭ 推进至下一交易日 08:30</button>'
        : '<span class="sim-pill accent">本轮战役交易日已走完，可结束战役查看归因</span>') + '</div>'
      + '<div class="sim-grid-eq"><div class="sim-hud-panel"><h4>🧠 你今早的 3 行预判 & 今日执行审计</h4>'
      + (filledNotes.length
        ? '<ol style="margin:0;padding-left:18px;line-height:1.7">' + filledNotes.map((l) => '<li>' + esc(l) + '</li>').join('') + '</ol>'
        : '<div class="sim-empty-inline">今早未填写盘前预判卡（建议明日 08:30 晨读先锁下 3 行假设！）。</div>')
      + '<div style="display:flex;gap:8px;flex-wrap:wrap;border-top:1px dashed var(--line);padding-top:8px;font-size:0.74rem">'
      + '<span class="sim-mono">当日盈亏 <b class="' + signCls(lp.day_pnl) + '">' + fmtMoney(lp.day_pnl || 0) + ' (' + fmtPct(lp.day_pnl_pct) + ')</b></span>'
      + '<span class="sim-pill ' + (lp.violation_count > 0 ? 'danger' : 'down') + '">' + (lp.violation_count > 0 ? ('违纪 ' + lp.violation_count + ' 笔') : '今日零违纪') + '</span>'
      + '<span class="sim-pill accent">今日成交 ' + todayExecs.length + ' 笔</span></div></div>'
      + '<div class="sim-hud-panel"><h4>📰 ' + fmtDate(s.as_of_date) + ' 当年真实《日复盘 MD》'
      + (grid.regime && grid.regime.state ? ('<span class="sim-pill accent">AMV ' + esc(grid.regime.state) + '</span>') : '') + '</h4>'
      + renderMarkdownSafe(mdText) + '</div></div></section>';
  }

  function renderWarRoom() {
    const s = activeSession;
    const uid = s.uid || s.session_id;
    const t = String(s.as_of_time || '08:30:00');
    const rev = Boolean(s.reveal || s.revealed || revealPayload);
    const actIdx = rev ? 3 : (t < '09:25:00' ? 0 : (t < '09:30:00' ? 1 : (t < '15:00:00' ? 2 : 3)));
    const acts = ['第一幕 · 08:30 晨读', '第二幕 · 09:25 开盘', '第三幕 · 09:30~15:00 推演', '第四幕 · 15:00 破壁揭晓'];
    const watch = Array.isArray(s.watchlist) ? s.watchlist : [];
    const posList = Array.isArray(s.positions) ? s.positions.filter((p) => Number(p.qty || 0) > 0) : [];
    const equity = numOrNull(s.equity ?? s.nav) ?? 500000;
    const cash = numOrNull(s.cash ?? (s.account && s.account.cash)) ?? equity;
    const retPct = numOrNull(s.pnl_pct ?? s.return_pct) ?? 0;

    container.innerHTML = '<div class="sim-acts">'
      + acts.map((lbl, i) => '<div class="sim-act-step ' + (i === actIdx ? 'active' : (i < actIdx ? 'done' : '')) + '"><span>' + (i < actIdx ? '✓' : (i + 1)) + '</span><span>' + lbl + '</span></div>').join('') + '</div>'
      + '<div class="sim-toolbar"><span class="sim-pill warn">⏳ ' + esc(s.tier_label || '战役进行中') + '</span>'
      + '<b class="sim-mono">' + fmtDate(s.as_of_date) + ' ' + esc(t.slice(0, 5)) + '</b>'
      + '<span class="sim-pill accent">第 ' + (s.day_index || 1) + ' / ' + (s.campaign_days || 5) + ' 日</span>'
      + '<span class="sim-mono">净值 <b>' + fmtMoney(equity) + '</b> (<b class="' + signCls(retPct) + '">' + fmtPct(retPct) + '</b>)</span>'
      + '<div style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap">'
      + '<button type="button" class="sim-btn mini" data-rstep="15"' + (busy || rev ? ' disabled' : '') + '>+15m</button>'
      + '<button type="button" class="sim-btn mini" data-rtarget="15:00:00"' + (busy || rev ? ' disabled' : '') + '>跳15:00</button>'
      + '<button type="button" class="sim-btn buy mini" data-act="replay-order">⚡ 战役下单</button>'
      + '<button type="button" class="sim-btn warn mini" data-act="reveal"' + (busy || rev ? ' disabled' : '') + '>🔓 破壁揭晓</button>'
      + '<button type="button" class="sim-btn primary mini" data-act="next-day"' + (busy || !s.can_next_day ? ' disabled' : '') + '>⏭ 下一日 08:30</button>'
      + '<button type="button" class="sim-btn danger mini" data-act="stop">⏏ 结束战役</button></div></div>'

      + '<div class="sim-grid-2"><div style="display:flex;flex-direction:column;gap:12px">'
      + '<section class="sim-card"><div class="sim-card-hd"><h3>📝 盘前 3 行预判卡（15:00 破壁验真）</h3>'
      + '<button type="button" class="sim-btn primary mini" data-act="save-note">🔒 锁定保存</button></div>'
      + '<div style="display:flex;flex-direction:column;gap:7px">'
      + ['1. 今日大盘 / AMV 情绪主基调预判…', '2. 今日核心主线板块与真龙预判…', '3. 今日计划买点与绝不触碰的交易铁律…']
          .map((ph, idx) => '<input class="sim-inp" data-note="' + idx + '" value="' + esc(noteLines[idx]) + '" placeholder="' + ph + '" />').join('') + '</div></section>'
      + '<section class="sim-card"><div class="sim-card-hd"><h3>📦 战役持仓（' + posList.length + ' 只）</h3><span class="sim-muted">可用现金 ' + fmtMoney(cash) + '</span></div>'
      + (posList.length ? '<div class="sim-tbl-wrap"><table class="sim-tbl"><thead><tr><th>标的</th><th class="n">持仓 / 可卖</th><th class="n">成本 / 现价</th><th class="n">浮盈</th><th class="c">操作</th></tr></thead><tbody>'
        + posList.map((p) => '<tr><td>' + stockLinkHtml(p.ts_code, p.name || p.ts_code) + '</td>'
          + '<td class="n">' + p.qty + ' / <span class="sim-down">' + (p.available_qty || 0) + '</span></td>'
          + '<td class="n">' + fmtNum(p.avg_cost) + ' / ' + fmtNum(p.last_price) + '</td>'
          + '<td class="n ' + signCls(p.pnl_pct) + '">' + fmtPct(p.pnl_pct) + '</td>'
          + '<td class="c"><button type="button" class="sim-btn sell mini" data-rsell="' + esc(p.ts_code) + '"' + ((p.available_qty || 0) <= 0 ? ' disabled' : '') + '>卖出</button></td></tr>').join('')
        + '</tbody></table></div>' : '<div class="sim-empty-inline">当前战役空仓，可点「战役下单」或在 K 线页右侧抽屉直接下单。</div>')
      + '</section></div><div style="display:flex;flex-direction:column;gap:12px">'
      + '<section class="sim-card"><div class="sim-card-hd"><h3>👁 战役自选池（断点急停监控）</h3></div>'
      + '<div class="sim-quick-bar" style="margin-bottom:8px">'
      + '<input class="sim-inp sim-mono" data-wf="code" value="' + esc(watchInput) + '" placeholder="输入代码加入战役自选 如 300750" style="flex:1" />'
      + '<button type="button" class="sim-btn primary mini" data-act="add-watch">+ 加入</button></div>'
      + (watch.length ? '<div class="sim-chips-wrap">' + watch.map((item) => {
          const code = typeof item === 'string' ? item : (item.code || item.ts_code || '');
          const nm = typeof item === 'object' && item ? (item.name || code) : code;
          const pctTxt = item && item.pct != null ? (' <span class="sim-mono ' + signCls(item.pct) + '">' + fmtPct(item.pct, 1) + '</span>') : '';
          return '<span class="sim-pill accent" style="gap:6px">' + stockLinkHtml(code, nm) + pctTxt
            + '<button type="button" class="sim-btn mini" data-rorder="' + esc(code) + '">买</button>'
            + '<button type="button" class="sim-btn mini" data-del-watch="' + esc(code) + '" title="移出">✕</button></span>';
        }).join('') + '</div>' : '<div class="sim-empty-inline">暂未添加战役自选股。加入后盘中 5m 脉冲 ≥3% 或触板将自动断点急停！</div>')
      + '</section><section class="sim-card"><div class="sim-card-hd"><h3>⚡ 异动断点事件流</h3><span class="sim-muted">' + eventFeed.length + ' 条</span></div>'
      + (eventFeed.length ? '<div class="sim-event-feed">' + eventFeed.map((e) => '<div class="sim-event-item"><b>'
          + esc(e.time || e.at || '') + '</b> ' + esc(e.detail || e.message || '') + '</div>').join('') + '</div>'
        : '<div class="sim-empty-inline">步进推进时，触发涨跌停、5m 脉冲异动、条件单或历史快讯将实时在此播报。</div>')
      + '</section></div></div>' + (rev ? renderRevealSplit(s) : '');

    container.querySelectorAll('[data-note]').forEach((inp) => inp.addEventListener('input', () => { noteLines[Number(inp.dataset.note)] = inp.value; }));
    const wInp = container.querySelector('[data-wf="code"]');
    if (wInp) wInp.addEventListener('input', () => { watchInput = wInp.value; });
    container.onclick = async (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline) return;
      if (btn.dataset.rstep) { doStep({ minutes: Number(btn.dataset.rstep) }); return; }
      if (btn.dataset.rtarget) { doStep({ target_time: btn.dataset.rtarget }); return; }
      if (btn.dataset.rorder) { orderModal.open({ uid, universeName: s.name || '时光战役', side: 'BUY', tsCode: btn.dataset.rorder, availCash: cash }); return; }
      if (btn.dataset.rsell) {
        const pos = posList.find((p) => p.ts_code === btn.dataset.rsell);
        orderModal.open({ uid, universeName: s.name || '时光战役', side: 'SELL', tsCode: btn.dataset.rsell, qty: pos ? pos.available_qty : 100, availQty: pos ? pos.available_qty : 0, refPrice: pos ? pos.last_price : 0 });
        return;
      }
      if (btn.dataset.delWatch) {
        try { await api.post('/replay/watchlist', { session_id: uid, action: 'remove', ts_code: btn.dataset.delWatch }); emitToast('已移出战役自选'); await load(); }
        catch (err) { emitToast('移出失败：' + extractErrorMessage(err)); }
        return;
      }
      const act = btn.dataset.act;
      if (act === 'replay-order') orderModal.open({ uid, universeName: s.name || '时光战役', side: 'BUY', availCash: cash });
      else if (act === 'reveal') doReveal();
      else if (act === 'next-day') doNextDay();
      else if (act === 'stop') doStop();
      else if (act === 'save-note') {
        try { await api.post('/replay/premarket_note', { session_id: uid, lines: noteLines }); emitToast('🔒 盘前 3 行预判已锁定存档，15:00 破壁验真！'); }
        catch (err) { emitToast('保存预判失败：' + extractErrorMessage(err)); }
      } else if (act === 'add-watch') {
        const code = normalizeCode(watchInput);
        if (!code) { emitToast('请输入 6 位代码'); return; }
        try { await api.post('/replay/watchlist', { session_id: uid, action: 'add', ts_code: code }); watchInput = ''; emitToast('✓ 已加入战役自选：' + code); await load(); }
        catch (err) { emitToast('加入自选失败：' + extractErrorMessage(err)); }
      }
    };
  }

  function render() {
    if (!container) return;
    if (loading && !windowsData && !activeSession) {
      container.innerHTML = '<div class="sim-loading"><i class="sim-spin"></i><span>正在扫描本地历史时光窗口…</span></div>';
      return;
    }
    if (activeSession) renderWarRoom();
    else renderLaunchpad();
  }

  return {
    load,
    syncFromShell(sess) {
      if (!sess) { activeSession = null; revealPayload = null; load(); }
      else { activeSession = Object.assign({}, activeSession || {}, sess); load(); }
    },
    getActiveSession: () => activeSession,
    destroy: () => {},
  };
}
