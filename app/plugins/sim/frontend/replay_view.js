// 模拟道场 · 模式三：整面板时光机发射台 & 战役指挥室（纯 eltdx 零库 + 满血20日 + 原地 Patch 零吞点击）
import {
  btnHtml, date8, emitToast, esc, extractErrorMessage, fmtDate, fmtMoney, fmtNum, fmtPct,
  getSimShell, normalizeCode, numOrNull, openPanelCard, renderCard, renderLoading, renderMarkdownSafe, renderTable, setTxt, signCls, stockLinkHtml,
} from './helpers.js';

const ACTIVE_PANELS = '仪表盘 · K线 · 盘中 · 事件 · 板块 · 选股 · 预警 · 情绪 · 温度计 · 复盘 · 自选 · 消息 · 模拟道场';
const LOCKED_PANELS = '概念 · 估值 · 运维 · 大霄';
const QUICK_JUMPS = [['intraday', '📈 盘中'], ['selection', '🔍 选股'], ['alert', '🔔 预警'], ['dashboard', '📊 仪表盘']];
const ACTS = ['第一幕 · 08:30 晨读', '第二幕 · 09:25 开盘', '第三幕 · 09:30~15:00 推演', '第四幕 · 15:00 破壁揭晓'];
const NOTE_PLACEHOLDERS = ['1. 今日大盘 / AMV 情绪主基调预判…', '2. 今日核心主线板块与真龙预判…', '3. 今日计划买点与绝不触碰的交易铁律…'];
const WAR_BTNS = [
  ['mini', 'data-rstep="1"', '+1m'], ['mini', 'data-rstep="5"', '+5m'], ['mini', 'data-rstep="15"', '+15m'],
  ['mini', 'data-rtarget="15:00:00"', '跳15:00'], ['warn mini', 'data-act="jump-anomaly"', '⚡ 跳下一次异动'],
  ['buy mini', 'data-act="replay-order"', '⚡ 战役下单'], ['warn mini', 'data-act="reveal"', '🔓 破壁揭晓'],
  ['primary mini', 'data-act="next-day"', '⏭ 下一日'], ['danger mini', 'data-act="stop"', '⏏ 结束'],
];

const date8ToIso = (d8) => { const s = date8(d8); return s.length === 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : ''; };
const preloadMs = (pl) => (pl && Number.isFinite(Number(pl.elapsed_ms)) ? Math.round(Number(pl.elapsed_ms)) : null);
function calcSessionProgressPct(hms) {
  const [h, m] = String(hms || '08:30:00').split(':').map(Number), mins = (h || 0) * 60 + (m || 0);
  if (mins <= 570) return 0;
  if (mins <= 690) return Math.round(((mins - 570) / 240) * 100);
  return mins <= 780 ? 50 : (mins >= 900 ? 100 : Math.round(((120 + (mins - 780)) / 240) * 100));
}

export function createReplayView({ container, api, orderModal, onReplayChange }) {
  let windowsData = null, activeSession = null, revealPayload = null, eventFeed = [];
  let customForm = { startDate: '', days: 5, initialCash: 500000, name: '' };
  let noteLines = ['', '', ''], watchInput = '', autoPause = true;
  let busy = false, loading = false, loadSeq = 0, destroyed = false, preloadingText = '', rwSlotCache = Object.create(null);

  function formatPreloadBadge(pl) {
    if (!pl || typeof pl !== 'object' || !pl.status || pl.status === 'idle') return { text: '', title: '', cls: '' };
    const ms = preloadMs(pl) != null ? ` ${preloadMs(pl)}ms` : '';
    const tasks = pl.tasks && typeof pl.tasks === 'object' ? Object.entries(pl.tasks).map(([k, v]) => `${k}:${v}`).join(' · ') : '';
    if (pl.status === 'loading') return { text: '⏳ 预加载中…', title: tasks || '正在预加载当日全景数据', cls: 'sim-pill warn' };
    return pl.status === 'partial'
      ? { text: '⚡ 部分预热' + ms, title: tasks || '部分模块已预热', cls: 'sim-pill warn' }
      : { text: '⚡ 全景已预热' + ms, title: tasks || '当日全景数据已预热就绪', cls: 'sim-pill down' };
  }

  const setRwSlot = (name, html) => {
    if (!container || rwSlotCache[name] === html) return;
    rwSlotCache[name] = html;
    const node = container.querySelector(`[data-rw-slot="${name}"]`);
    if (node) node.innerHTML = html;
  };

  function syncNoteFromSession(s) {
    const entry = s?.premarket_note;
    if (!entry) { noteLines = ['', '', '']; return; }
    const content = (typeof entry === 'object' && entry !== null) ? (entry.content ?? entry) : entry;
    const arr = Array.isArray(content?.lines) ? content.lines : (Array.isArray(content) ? content : String((typeof content === 'object' ? content?.text : content) || '').split(/\r?\n/));
    noteLines = [0, 1, 2].map((i) => String(arr[i] || ''));
  }

  function pushEvents(evs, alerts, news) {
    const next = [];
    if (Array.isArray(alerts)) alerts.forEach((a) => next.push({ time: a?.hit_time || a?.time || '', detail: `🔔 预警命中：${a?.name || a?.ts_code || ''} ${a?.message || a?.reason || a?.rule_type || ''}` }));
    if (Array.isArray(news)) news.forEach((n) => next.push({ time: n?.time || '', detail: `📰 [${n?.grade || 'A'}] ${n?.title_show || ''}` }));
    if (Array.isArray(evs)) evs.forEach((e) => { if (e) next.push(e); });
    if (next.length) eventFeed = next.concat(eventFeed).slice(0, 40);
  }

  async function load(opts = {}) {
    if (destroyed) return;
    const seq = ++loadSeq, silent = !!opts.silent;
    if (!silent) { loading = true; render(); }
    try {
      const [winRes, actRes] = await Promise.all([(silent && windowsData) ? Promise.resolve(windowsData) : api.get('/replay/windows').catch(() => windowsData), api.get('/replay/active').catch(() => null)]);
      if (destroyed || seq !== loadSeq) return;
      windowsData = winRes || windowsData || {};
      const ws = windowsData.windows || windowsData;
      if (!customForm.startDate) { const defD = ws.full_fidelity?.start || ws.campaign_65d?.end || ''; if (defD) customForm.startDate = date8ToIso(defD); }
      if (actRes && actRes.active !== false && (actRes.session || actRes.session_id || actRes.uid)) {
        activeSession = actRes.session || actRes; revealPayload = actRes.reveal || activeSession.reveal_data || null;
        if (activeSession.breakpoints?.length) eventFeed = activeSession.breakpoints.slice().reverse();
        if (!silent) syncNoteFromSession(activeSession);
      } else { activeSession = null; revealPayload = null; eventFeed = []; }
      onReplayChange?.(activeSession);
    } catch (err) { if (!destroyed && seq === loadSeq && !silent) emitToast('读取时光机状态失败：' + extractErrorMessage(err)); }
    finally { if (seq === loadSeq) { loading = false; if (!destroyed) render(); } }
  }

  async function startReplay(opts) {
    if (destroyed || busy) return;
    const start8 = date8(opts.start_date || customForm.startDate);
    if (start8.length !== 8) { emitToast('请先选择合法的历史起始交易日'); return; }
    busy = true; preloadingText = `⏳ 正在预加载 ${fmtDate(start8)} 当日全景数据…`; render();
    try {
      const res = await api.post('/replay/start', { start_date: start8, campaign_days: Number(opts.campaign_days || customForm.days || 5), initial_cash: Number(opts.initial_cash || customForm.initialCash || 500000), name: opts.name || customForm.name || ('时光战役 ' + fmtDate(start8)), preset_id: opts.preset_id || null });
      if (destroyed) return;
      activeSession = res?.session || res; revealPayload = null;
      eventFeed = Array.isArray(activeSession?.breakpoints) ? activeSession.breakpoints.slice().reverse() : [];
      syncNoteFromSession(activeSession);
      getSimShell()?.enterReplay?.(activeSession);
      const ms = preloadMs(activeSession?.preload);
      emitToast(`🚀 时空穿越已激活！当日全景数据${activeSession?.preload?.status === 'partial' ? '部分' : ''}预加载完成${ms != null ? `（${ms}ms）` : ''}`);
      onReplayChange?.(activeSession);
    } catch (err) { if (!destroyed) emitToast('开启时光机失败：' + extractErrorMessage(err)); }
    finally { busy = false; preloadingText = ''; if (!destroyed) render(); }
  }

  async function runWarAction({ shellMethod, apiPath, body = {}, errPrefix, preloadMsg = '', onRes }) {
    if (destroyed || !activeSession || busy) return;
    busy = true; if (preloadMsg) preloadingText = preloadMsg; patchWarRoom();
    try {
      const shell = getSimShell();
      const res = shell?.[shellMethod] ? await shell[shellMethod](body) : await api.post(apiPath, Object.assign({ session_id: activeSession.session_id || activeSession.uid }, body));
      if (destroyed) return;
      if (res?.session) activeSession = res.session;
      onRes?.(res, shell);
      await load({ silent: true });
    } catch (err) { if (!destroyed) emitToast(errPrefix + extractErrorMessage(err)); }
    finally { busy = false; preloadingText = ''; if (!destroyed) render(); }
  }

  const doStep = (params) => runWarAction({ shellMethod: 'step', apiPath: '/replay/step', body: Object.assign({ auto_pause: autoPause }, params), errPrefix: '时光推进失败：', onRes: (res) => res && pushEvents(res.events, res.triggered_alerts, res.triggered_news) });
  const doJumpAnomaly = () => runWarAction({
    shellMethod: 'jumpAnomaly', apiPath: '/replay/jump_anomaly', errPrefix: '异动跳转失败：',
    onRes: (res, shell) => {
      if (!res) return;
      pushEvents(res.events, res.triggered_alerts, res.triggered_news);
      if (res.anomaly) pushEvents([{ time: res.anomaly.time || '', detail: '⚡ 异动跳转：' + (res.anomaly.detail || res.anomaly.reason || res.notice || '命中显著脉冲') }]);
      if (!shell && res.notice) emitToast(res.notice);
    },
  });
  const doReveal = () => runWarAction({ shellMethod: 'reveal', apiPath: '/replay/reveal', errPrefix: '破壁揭晓失败：', onRes: (res) => { if (res) revealPayload = res.reveal || res.session?.reveal_data || res; } });
  const doNextDay = () => runWarAction({
    shellMethod: 'nextDay', apiPath: '/replay/next_day', errPrefix: '推进次日失败：', preloadMsg: '⏳ 正在预加载当日全景数据…',
    onRes: () => { revealPayload = null; const ms = preloadMs(activeSession?.preload); if (activeSession) emitToast(`⏭ 已切换至 ${fmtDate(activeSession.as_of_date)}，当日全景数据预加载完成${ms != null ? `（${ms}ms）` : ''}`); },
  });

  async function doStop() {
    if (destroyed || !activeSession || busy) return;
    busy = true;
    try {
      await api.post('/replay/stop', { session_id: activeSession.session_id || activeSession.uid });
      if (destroyed) return;
      activeSession = null; revealPayload = null; eventFeed = []; rwSlotCache = Object.create(null);
      getSimShell()?.exitReplay?.({ hardReload: false, notifyBackend: false });
      emitToast('✓ 时光机战役已结束，恢复实盘模式'); onReplayChange?.(null);
    } catch (err) { if (!destroyed) emitToast('结束战役失败：' + extractErrorMessage(err)); }
    finally { busy = false; if (!destroyed) render(); }
  }

  function renderWindowsBar() {
    const ws = windowsData?.windows || windowsData || {}, ol = ws.online_eltdx || {}, ff = ws.full_fidelity || {}, c65 = ws.campaign_65d || {}, d2y = ws.dojo_2y || {};
    const rng = (w, fb) => (w.start && w.end ? `${fmtDate(w.start)} ~ ${fmtDate(w.end)}` : fb);
    const cards = [
      [' is-online', '🌐 纯 eltdx 零库可用', ol.available !== false ? 'accent' : 'warn', ol.available !== false ? '在线直连' : '离线模式', `97 日真 1m + ${ol.minutes_history_years || 6} 年历史分时 + 全历史日K`, '无需下载海量本地库，任意 A股/ETF 随时开回放'],
      ['', '⚡ 本地满血 20 日窗', 'up', '最高保真', rng(ff, '未命中本地快讯'), '含历史快讯 + 《日复盘》 + 本地分钟 + AMV'],
      ['', '📦 本地 65日 / 2年宽窗', 'warn', '战役 & 道场', rng(c65, rng(d2y, '走纯 eltdx 兜底')), '本地复盘与 AMV 板块环境自动叠加上限'],
    ];
    return renderCard('🗓 时光机历史数据窗口透明标尺',
      `<div class="sim-win-grid">${cards.map(([cls, t, pc, p, v, d]) => `<div class="sim-win-card${cls}"><div style="display:flex;justify-content:space-between;gap:6px"><b>${t}</b><span class="sim-pill ${pc}">${p}</span></div><div class="sim-mono sim-accent">${v}</div><div class="sim-muted" style="font-size:0.68rem">${d}</div></div>`).join('')}</div><div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:8px;font-size:0.71rem"><div><span class="sim-pill down">全站 13 模块联动</span> ${ACTIVE_PANELS}</div><div><span class="sim-pill warn">防剧透沉底锁定 (4)</span> ${LOCKED_PANELS}</div></div>`,
      '<span class="sim-muted">防剧透铁律：整日 1m 内存切片推进，零造假分时</span>');
  }

  function renderLaunchpad() {
    rwSlotCache = Object.create(null);
    const presets = windowsData?.presets || [];
    const presetsBody = presets.length
      ? `<div class="sim-scen-grid">${presets.map((p, i) => `<article class="sim-scen-card"><div class="sim-scen-top"><span class="sim-scen-title">${esc(p.title || p.name || ('经典战役 #' + (i + 1)))}</span><span class="sim-pill accent sim-mono">${fmtDate(p.start_date)}</span></div><p class="sim-scen-desc">${esc(p.subtitle || p.desc || '真实历史转折窗口多日连续推演')}</p><div class="sim-chips-wrap">${(p.tags || []).slice(0, 3).map((tg) => `<span class="sim-pill">${esc(tg)}</span>`).join('')}</div><div style="display:flex;justify-content:space-between;align-items:center;font-size:0.71rem" class="sim-muted"><span>${p.campaign_days || 5} 交易日 · ${esc(p.tier_label || '高保真')}</span>${btnHtml('primary mini', `data-preset="${i}"${busy ? ' disabled' : ''}`, '🚀 立即穿越')}</div></article>`).join('')}</div>`
      : '<div class="sim-empty-inline">暂未加载预设战役，可直接在下方自定义任意历史日期穿越（纯 eltdx 零库可用）。</div>';
    const customBody = `<div class="sim-quick-bar"><label class="sim-muted">起始日 <input class="sim-inp sim-mono" type="date" data-rf="startDate" value="${esc(customForm.startDate)}" /></label><label class="sim-muted">战役天数 <input class="sim-inp sim-mono" type="number" min="1" max="15" data-rf="days" value="${esc(customForm.days)}" style="width:66px" /></label><label class="sim-muted">初始资金 <input class="sim-inp sim-mono" type="number" step="50000" min="10000" data-rf="initialCash" value="${esc(customForm.initialCash)}" style="width:108px" /></label><input class="sim-inp" data-rf="name" value="${esc(customForm.name)}" placeholder="战役代号（选填）" style="flex:1;min-width:130px" />${btnHtml('primary', `data-act="start-custom"${busy ? ' disabled' : ''}`, busy ? '⏳ 预加载中…' : '🚀 开启全盘时空穿越')}</div>`;

    container.innerHTML = (preloadingText ? `<div class="sim-loading" role="status" aria-live="polite"><i class="sim-spin"></i><span>${esc(preloadingText)}</span></div>` : '')
      + renderWindowsBar()
      + renderCard('🎬 精选经典历史战役（一键穿越）', presetsBody, '<span class="sim-muted">从本地真实行情与《日复盘》自动精选</span>')
      + renderCard('🧭 自定义时空穿越发射台', customBody, '<span class="sim-muted">启动后自动点亮顶层 Chrono HUD，Space 播停 / 长按 ⚡Turbo 零闪烁推演</span>');

    container.querySelectorAll('[data-rf]').forEach((inp) => inp.addEventListener('input', () => { customForm[inp.dataset.rf] = inp.value; }));
    container.onclick = (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled) return;
      if (btn.dataset.preset != null && presets[Number(btn.dataset.preset)]) {
        const p = presets[Number(btn.dataset.preset)];
        startReplay({ start_date: p.start_date, campaign_days: p.campaign_days || 5, name: p.title || p.name, preset_id: p.id });
      } else if (btn.dataset.act === 'start-custom') startReplay({});
    };
  }

  function renderRevealSplit(s) {
    const rv = revealPayload || s.reveal_data || {}, lp = rv.left_pane || {}, rp = rv.right_pane || {};
    const mdText = rp.daily_review?.content || rv.daily_review_md || '', grid = rp.six_grid || {}, filledNotes = noteLines.filter((x) => x.trim());
    return renderCard('🔓 15:00 破壁揭晓 · 盘前预判 vs 当年真实《日复盘》', `<div class="sim-grid-eq"><div class="sim-hud-panel"><h4>🧠 你今早的 3 行预判 & 今日执行审计</h4>${filledNotes.length ? `<ol style="margin:0;padding-left:18px;line-height:1.65">${filledNotes.map((l) => `<li>${esc(l)}</li>`).join('')}</ol>` : '<div class="sim-empty-inline">今早未填写盘前预判卡（建议明日 08:30 晨读先锁下 3 行假设！）。</div>'}<div style="display:flex;gap:8px;flex-wrap:wrap;border-top:1px dashed var(--line);padding-top:7px;font-size:0.73rem"><span class="sim-mono">当日盈亏 <b class="${signCls(lp.day_pnl)}">${fmtMoney(lp.day_pnl || 0)} (${fmtPct(lp.day_pnl_pct)})</b></span><span class="sim-pill ${lp.violation_count > 0 ? 'danger' : 'down'}">${lp.violation_count > 0 ? `违纪 ${lp.violation_count} 笔` : '今日零违纪'}</span><span class="sim-pill accent">今日成交 ${(lp.today_executions || []).length} 笔</span></div></div><div class="sim-hud-panel"><h4>📰 ${fmtDate(s.as_of_date)} 当年真实《日复盘 MD》${grid.regime?.state ? `<span class="sim-pill accent">AMV ${esc(grid.regime.state)}</span>` : ''}</h4>${renderMarkdownSafe(mdText)}</div></div>`, s.can_next_day ? btnHtml('primary mini', 'data-act="next-day"', '⏭ 推进至下一交易日 08:30') : '<span class="sim-pill accent">本轮战役交易日已走完，可结束战役查看归因</span>');
  }

  const buildPositionsHtml = (posList) => renderTable([['标的'], ['持仓 / 可卖', 'n'], ['成本 / 现价', 'n'], ['浮盈', 'n'], ['操作', 'c']],
    posList.map((p) => `<tr><td>${stockLinkHtml(p.ts_code, p.name || p.ts_code)}</td><td class="n">${p.qty} / <span class="sim-down">${p.available_qty || 0}</span></td><td class="n">${fmtNum(p.avg_cost)} / ${fmtNum(p.last_price)}</td><td class="n ${signCls(p.pnl_pct)}">${fmtPct(p.pnl_pct)}</td><td class="c">${btnHtml('sell mini', `data-rsell="${esc(p.ts_code)}"${(p.available_qty || 0) <= 0 ? ' disabled' : ''}`, '卖出')}</td></tr>`).join(''),
    '当前战役空仓，可点「战役下单」或在 K 线 / 仪表盘直接下单。');
  const buildWatchHtml = (watch) => !watch.length ? '<div class="sim-empty-inline">加入自选后，盘中显著异动或预警命中将自动急停播报！</div>'
    : `<div class="sim-chips-wrap">${watch.map((it) => {
      const code = typeof it === 'string' ? it : (it.code || it.ts_code || ''), nm = (typeof it === 'object' && it?.name) || code;
      return `<span class="sim-pill accent" style="gap:5px">${stockLinkHtml(code, nm)}${it?.pct != null ? ` <span class="sim-mono ${signCls(it.pct)}">${fmtPct(it.pct, 1)}</span>` : ''}${btnHtml('mini', `data-rorder="${esc(code)}"`, '买')}${btnHtml('mini', `data-del-watch="${esc(code)}" title="移出"`, '✕')}</span>`;
    }).join('')}</div>`;
  const buildEventsHtml = () => !eventFeed.length ? '<div class="sim-empty-inline">步进推进时，触发涨跌停、异动脉冲、条件单或模拟预警将实时在此播报。</div>'
    : `<div class="sim-event-feed">${eventFeed.map((e) => `<div class="sim-event-item"><b>${esc(e.time || e.at || '')}</b> ${esc(e.detail || e.message || '')}</div>`).join('')}</div>`;

  function patchWarRoom() {
    if (!container || !activeSession) return false;
    const s = activeSession, uid = String(s.uid || s.session_id || ''), rev = Boolean(s.reveal || s.revealed || revealPayload);
    const root = container.querySelector('[data-rw-root]');
    if (!root || root.dataset.rwUid !== uid || root.dataset.rwRev !== (rev ? '1' : '0')) return false;
    const qv = (k) => root.querySelector(`[data-rw-val="${k}"]`), t = String(s.as_of_time || '08:30:00'), closed = t >= '15:00:00';
    const actIdx = rev ? 3 : (t < '09:25:00' ? 0 : (t < '09:30:00' ? 1 : (closed ? 3 : 2)));
    const equity = numOrNull(s.equity ?? s.nav ?? s.ledger_equity) ?? 500000, cash = numOrNull(s.cash ?? s.account?.cash) ?? equity;
    const retPct = numOrNull(s.pnl_pct ?? s.return_pct ?? s.ledger_day_pnl_pct) ?? 0;
    const posList = Array.isArray(s.positions) ? s.positions.filter((p) => Number(p.qty || 0) > 0) : [];
    const watch = Array.isArray(s.watchlist) ? s.watchlist : [], isLoad = Boolean(preloadingText), pct = rev ? 100 : calcSessionProgressPct(t);

    root.querySelectorAll('[data-rw-act]').forEach((el) => { const i = Number(el.dataset.rwAct); el.className = 'sim-act-step ' + (i === actIdx ? 'active' : (i < actIdx ? 'done' : '')); setTxt(el.firstElementChild, i < actIdx ? '✓' : String(i + 1)); });
    Object.entries({
      tier: '⏳ ' + (s.tier_label || '战役进行中'), clock: `${fmtDate(s.as_of_date)} ${t.slice(0, 5)}`,
      day: `第 ${s.day_index || 1} / ${s.campaign_days || 5} 日`, equity: fmtMoney(equity),
      'pos-cnt': `📦 战役持仓（${posList.length} 只）`, cash: '可用现金 ' + fmtMoney(cash), 'ev-cnt': eventFeed.length + ' 条',
      'status-lbl': isLoad ? preloadingText : (rev ? '🔓 当日已破壁揭晓' : (closed ? '🏁 已收盘 · 等待破壁揭晓' : (t < '09:30:00' ? '🌅 盘前晨读 · 准备开盘' : '⚔️ 战役进行中'))),
      'status-meta': isLoad ? '预热中…' : `第 ${s.day_index || 1} / ${s.campaign_days || 5} 日 · 盘中进度 ${pct}% (${t.slice(0, 5)} / 15:00)`,
    }).forEach(([k, val]) => setTxt(qv(k), val));
    const retEl = qv('ret'); if (retEl) { setTxt(retEl, fmtPct(retPct)); retEl.className = signCls(retPct); }
    root.querySelectorAll('[data-rstep],[data-rtarget],[data-act="jump-anomaly"]').forEach((b) => { b.disabled = busy || rev || closed; });
    const revBtn = root.querySelector('[data-act="reveal"]'), nxtBtn = root.querySelector('[data-act="next-day"]');
    if (revBtn) revBtn.disabled = busy || rev; if (nxtBtn) nxtBtn.disabled = busy || !s.can_next_day;
    qv('status-strip')?.classList.toggle('is-loading', isLoad);
    const sp = qv('status-spin'); if (sp) sp.hidden = !isLoad;
    const fill = qv('status-fill'); if (fill) fill.style.width = pct + '%';
    const plPill = qv('preload-pill');
    if (plPill) { const bm = formatPreloadBadge(s.preload); plPill.hidden = !bm.text; if (bm.text) { plPill.className = bm.cls; setTxt(plPill, bm.text); plPill.title = bm.title; } }
    setRwSlot('positions', buildPositionsHtml(posList)); setRwSlot('watch', buildWatchHtml(watch)); setRwSlot('events', buildEventsHtml());
    return true;
  }

  function renderWarRoom() {
    if (patchWarRoom()) return;
    rwSlotCache = Object.create(null);
    const s = activeSession, uid = String(s.uid || s.session_id || ''), rev = Boolean(s.reveal || s.revealed || revealPayload);
    container.innerHTML = `<div data-rw-root data-rw-uid="${esc(uid)}" data-rw-rev="${rev ? '1' : '0'}" style="display:flex;flex-direction:column;gap:10px">
      <div class="sim-acts">${ACTS.map((lbl, i) => `<div class="sim-act-step" data-rw-act="${i}"><span>${i + 1}</span><span>${lbl}</span></div>`).join('')}</div>
      <div class="sim-jump-bar"><span class="sim-muted">🧭 全站联动快跳：</span>${QUICK_JUMPS.map(([id, lbl]) => btnHtml('mini', `data-jump-card="${id}"`, lbl)).join('')}<label class="sim-chk" style="margin-left:auto"><input type="checkbox" data-opt="auto-pause"${autoPause ? ' checked' : ''} /><span>🔔 触发预警自动暂停</span></label></div>
      <div class="sim-toolbar"><span class="sim-pill warn" data-rw-val="tier"></span><b class="sim-mono" data-rw-val="clock"></b><span class="sim-pill accent" data-rw-val="day"></span><span class="sim-pill down" data-rw-val="preload-pill" hidden></span><span class="sim-mono">净值 <b data-rw-val="equity"></b> (<b data-rw-val="ret"></b>)</span><div style="margin-left:auto;display:flex;gap:5px;flex-wrap:wrap">${WAR_BTNS.map(([c, a, l]) => btnHtml(c, a, l)).join('')}</div></div>
      <div class="sim-rw-status" data-rw-val="status-strip" role="status" aria-live="polite"><div class="sim-rw-status-hd"><span class="sim-rw-status-l"><i class="sim-spin is-sm" data-rw-val="status-spin" hidden></i><span data-rw-val="status-lbl">⚔️ 战役进行中</span></span><span class="sim-rw-status-r" data-rw-val="status-meta"></span></div><div class="sim-rw-prog-track"><div class="sim-rw-prog-fill" data-rw-val="status-fill" style="width:0%"></div></div></div>
      <div class="sim-grid-2">
        <div style="display:flex;flex-direction:column;gap:11px">
          ${renderCard('📝 盘前 3 行预判卡（15:00 破壁验真）', `<div style="display:flex;flex-direction:column;gap:6px">${NOTE_PLACEHOLDERS.map((ph, idx) => `<input class="sim-inp" data-note="${idx}" value="${esc(noteLines[idx])}" placeholder="${ph}" />`).join('')}</div>`, btnHtml('primary mini', 'data-act="save-note"', '🔒 锁定保存'))}
          <section class="sim-card"><div class="sim-card-hd"><h3 data-rw-val="pos-cnt"></h3><span class="sim-muted" data-rw-val="cash"></span></div><div data-rw-slot="positions"></div></section>
        </div>
        <div style="display:flex;flex-direction:column;gap:11px">
          ${renderCard('👁 战役自选池（异动 & 预警监控）', `<div class="sim-quick-bar" style="margin-bottom:7px"><input class="sim-inp sim-mono" data-wf="code" value="${esc(watchInput)}" placeholder="输入代码加入战役自选 如 300750" style="flex:1" />${btnHtml('primary mini', 'data-act="add-watch"', '+ 加入')}</div><div data-rw-slot="watch"></div>`)}
          ${renderCard('⚡ 异动 & 模拟预警事件流', '<div data-rw-slot="events"></div>', '<span class="sim-muted" data-rw-val="ev-cnt"></span>')}
        </div>
      </div>${rev ? renderRevealSplit(s) : ''}</div>`;

    patchWarRoom();
    container.querySelectorAll('[data-note]').forEach((inp) => inp.addEventListener('input', () => { noteLines[Number(inp.dataset.note)] = inp.value; }));
    const wInp = container.querySelector('[data-wf="code"]');
    wInp?.addEventListener('input', () => { watchInput = wInp.value; });
    container.querySelector('[data-opt="auto-pause"]')?.addEventListener('change', (e) => { autoPause = !!e.target.checked; emitToast(autoPause ? '🔔 已开启触发预警自动暂停' : '已关闭触发预警自动暂停'); });

    container.onclick = async (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline || !activeSession) return;
      const cur = activeSession, curUid = cur.uid || cur.session_id, d = btn.dataset;
      const curCash = numOrNull(cur.cash ?? cur.account?.cash ?? cur.equity ?? cur.nav ?? cur.ledger_equity) ?? 500000;
      const openOrd = (extra) => orderModal.open(Object.assign({ uid: curUid, universeName: cur.name || '时光战役', side: 'BUY', availCash: curCash }, extra));
      const postWatch = async (action, ts_code, okMsg, errPrefix) => {
        try { await api.post('/replay/watchlist', { session_id: curUid, action, ts_code }); emitToast(okMsg); await load({ silent: true }); return true; }
        catch (err) { emitToast(errPrefix + extractErrorMessage(err)); return false; }
      };
      const ACTS_MAP = {
        'jump-anomaly': doJumpAnomaly, 'replay-order': () => openOrd(), reveal: doReveal, 'next-day': doNextDay, stop: doStop,
        'save-note': async () => { try { await api.post('/replay/premarket_note', { session_id: curUid, lines: noteLines }); emitToast('🔒 盘前 3 行预判已锁定存档，15:00 破壁验真！'); } catch (err) { emitToast('保存预判失败：' + extractErrorMessage(err)); } },
        'add-watch': async () => { const code = normalizeCode(watchInput); if (!code) { emitToast('请输入 6 位代码'); return; } if (await postWatch('add', code, '✓ 已加入战役自选：' + code, '加入自选失败：')) { watchInput = ''; if (wInp) wInp.value = ''; } },
      };
      if (d.jumpCard) openPanelCard(d.jumpCard);
      else if (d.rstep) doStep({ minutes: Number(d.rstep) });
      else if (d.rtarget) doStep({ target_time: d.rtarget });
      else if (d.rorder) openOrd({ tsCode: d.rorder });
      else if (d.rsell) { const pos = (Array.isArray(cur.positions) ? cur.positions : []).find((p) => Number(p.qty || 0) > 0 && p.ts_code === d.rsell); openOrd({ side: 'SELL', tsCode: d.rsell, qty: pos?.available_qty || 100, availQty: pos?.available_qty || 0, refPrice: pos?.last_price || 0 }); }
      else if (d.delWatch) await postWatch('remove', d.delWatch, '已移出战役自选', '移出失败：');
      else await ACTS_MAP[d.act]?.();
    };
  }

  function render() {
    if (destroyed || !container) return;
    if (loading && !windowsData && !activeSession) { container.innerHTML = renderLoading('正在扫描历史时光窗口…'); return; }
    if (activeSession) renderWarRoom(); else renderLaunchpad();
  }
  return {
    load, getActiveSession: () => activeSession,
    syncFromShell(sess, detail) {
      if (destroyed) return;
      if (!sess) { activeSession = null; revealPayload = null; load({ silent: true }); return; }
      activeSession = Object.assign({}, activeSession || {}, sess);
      if (detail?.dateChanged || detail?.revealChanged) load({ silent: true }); else if (!patchWarRoom()) renderWarRoom();
    },
    destroy() { destroyed = true; loadSeq += 1; if (container) container.onclick = null; },
  };
}
