// 模拟道场 · 模式二：K线训练道场（选场大厅 / 单票双盲实战 / 主线多票卡位 / 揭晓时刻）
import { createDojoChart } from './dojo_chart.js';
import {
  LOGIC_TAGS, buildSparklineSvg, emitToast, esc, extractErrorMessage,
  fmtDate, fmtMoney, fmtNum, fmtPct, isTypingTarget, numOrNull, renderMarkdownSafe, signCls, stockLinkHtml,
} from './helpers.js';

const FALLBACK_SCENARIOS = [
  { id: 'ice_rebound', icon: '🧊', title: '冰点反核', tag: '情绪博弈', desc: '情绪冰点或连续退潮后捕捉资金回流反核买点，练先手与止损边界。' },
  { id: 'mainline_divergence', icon: '🔥', title: '主线分歧', tag: '龙头承接', desc: '强势主线板块加速后的首次大分歧窗口，检验弱转强识别与仓位节奏。' },
  { id: 'trend_hold', icon: '🚀', title: '主升格局', tag: '防卖飞', desc: '趋势主升段震荡洗盘训练，克服盈利焦虑、用 MA5 提升 MFE 捕获率。' },
  { id: 'high_fade', icon: '⚠️', title: '高位退潮逃生', tag: '空仓大师', desc: '高位加速后遇退潮拐点，学会 PASS 空仓观望同样拿 S/A 高分！' },
  { id: 'mistake_retest', icon: '📓', title: '错题本匿名重考', tag: '精准纠偏', desc: '从个人错题本抽取真实亏损股并彻底双盲脱敏，和当年自己正面复考。' },
  { id: 'random_blind', icon: '🎲', title: '随机双盲', tag: '全周期实战', desc: '从本地 2 年分钟库随机抽取高流动性标的与交易窗口，纯盘面与环境盲考。' },
  { id: 'mainline_seat', icon: '👑', title: '主线多票卡位训练', tag: '旗舰 · 选龙', featured: true, desc: '同屏盲选 4~6 只主线启动日匿名候选股分配仓位，一键快进 5 日验真龙头！' },
];

export function createDojoView({ container, api, onMistakeSaved }) {
  let scenarios = FALLBACK_SCENARIOS.slice();
  let session = null;
  let revealData = null;
  let pendingConfirm = null;
  let blindMode = true;
  let initCash = 500000;
  let showMA = true;
  let showYW = true;
  let selectedLogic = LOGIC_TAGS[0].id;
  let stopLossInput = '';
  let seatAlloc = {};
  let autoPlay = false;
  let autoSpeed = 1;
  let autoTimer = null;
  let chartApi = null;
  let mountedUid = '';
  let busy = false;
  let tabActive = false;

  function stopAuto() {
    autoPlay = false;
    if (autoTimer) { clearTimeout(autoTimer); autoTimer = null; }
  }

  function destroyChart() {
    if (chartApi) { try { chartApi.destroy(); } catch (e) { /* ignore */ } chartApi = null; }
    mountedUid = '';
  }

  const isSeatMode = (s) => !!(s && (s.multi_stock || s.scenario === 'mainline_seat' || (Array.isArray(s.candidates) && s.candidates.length > 0)));
  const getRv = () => revealData || (session && (session.reveal_report || session.reveal)) || null;

  async function loadScenarios() {
    try {
      const res = await api.get('/dojo/scenarios');
      const items = (res && (res.scenarios || res.items)) || [];
      if (Array.isArray(items) && items.length) {
        scenarios = items.map((it) => {
          const id = it.id || it.scenario;
          const fb = FALLBACK_SCENARIOS.find((x) => x.id === id) || {};
          return {
            id, icon: fb.icon || '🥋',
            title: it.name || it.title || fb.title || id,
            tag: it.badge || it.tag || fb.tag || '实战',
            desc: it.summary || it.desc || it.description || fb.desc || '',
            featured: Boolean(it.multi_stock || it.featured || id === 'mainline_seat'),
          };
        });
      }
    } catch (err) { /* keep fallback */ }
    render();
  }

  async function startScenario(scenarioId, extra = {}) {
    if (busy) return;
    stopAuto(); destroyChart();
    busy = true; revealData = null; pendingConfirm = null; seatAlloc = {}; stopLossInput = '';
    render();
    try {
      const res = await api.post('/dojo/start', Object.assign({
        scenario: scenarioId, blind: blindMode, initial_cash: initCash,
      }, extra));
      session = (res && res.session) || res;
      if (res && (res.reveal || res.reveal_report)) revealData = res.reveal || res.reveal_report;
      emitToast('🥋 道场开局：' + ((session && (session.display_name || session.scenario_name || scenarioId)) || '准备开战'));
    } catch (err) {
      emitToast('开局失败：' + extractErrorMessage(err));
    } finally { busy = false; render(); }
  }

  async function stepDojo(stepSpec) {
    if (!session || busy || session.revealed) return false;
    const uid = session.uid || session.session_id;
    busy = true; pendingConfirm = null; syncArenaControls();
    try {
      const res = await api.post('/dojo/' + encodeURIComponent(uid) + '/step', stepSpec);
      session = (res && res.session) || Object.assign({}, session, res);
      if (res && res.reveal) revealData = res.reveal;
      const evs = (res && res.events) || [];
      const ended = evs.some((e) => e && e.type === 'end_of_session') || session.can_step === false;
      if (stepSpec.pass_action) emitToast('🛑 已记录克制空仓 PASS');
      if (ended && !getRv()) { busy = false; await revealDojo(); return false; }
      renderArenaBody();
      return !session.revealed;
    } catch (err) {
      stopAuto();
      emitToast('步进失败：' + extractErrorMessage(err));
      return false;
    } finally { busy = false; syncArenaControls(); }
  }

  function scheduleAuto() {
    if (!autoPlay || !session || session.revealed) { stopAuto(); syncArenaControls(); return; }
    autoTimer = setTimeout(async () => {
      autoTimer = null;
      if (!autoPlay) return;
      const ok = await stepDojo({ step: '1d' });
      if (ok && autoPlay) scheduleAuto(); else { stopAuto(); syncArenaControls(); }
    }, autoSpeed === 3 ? 650 : 1500);
  }

  async function submitDojoOrder(side, ratio, forceOverride = false) {
    if (!session || busy || session.revealed) return;
    const uid = session.uid || session.session_id;
    const body = {
      side, position_pct: ratio, order_type: 'market',
      logic_tag: selectedLogic,
      in_plan: selectedLogic !== '计划外试探',
      stop_loss_1r: numOrNull(stopLossInput),
      force_override: forceOverride,
    };
    busy = true; syncArenaControls();
    try {
      const res = await api.post('/dojo/' + encodeURIComponent(uid) + '/order', body);
      if (res && res.session) session = res.session;
      if (res && res.needs_confirm && !forceOverride) {
        pendingConfirm = { side, ratio, discipline: res.discipline || {} };
        emitToast('🚨 触发交易纪律审计！请确认风险或补设 1R 止损');
      } else if (res && res.ok === false) {
        pendingConfirm = null;
        emitToast('⚠ ' + ((res.match && res.match.reason) || res.reason || res.detail || '撮合未成交'));
      } else {
        pendingConfirm = null;
        emitToast('✓ 道场' + (side === 'BUY' ? '买入' : '卖出') + '执行完成');
      }
      renderArenaBody();
    } catch (err) {
      emitToast('道场下单失败：' + extractErrorMessage(err));
    } finally { busy = false; syncArenaControls(); }
  }

  async function submitSeatPicks() {
    if (!session || busy) return;
    const uid = session.uid || session.session_id;
    const alloc = {};
    for (const [cid, pct] of Object.entries(seatAlloc)) {
      if (Number(pct) > 0) alloc[cid] = Number(pct) / 100;
    }
    if (!Object.keys(alloc).length) { emitToast('请至少为 1 只候选先锋分配仓位'); return; }
    busy = true; render();
    try {
      await api.post('/dojo/' + encodeURIComponent(uid) + '/step', { step: '5d', allocations: alloc });
      await revealDojo(alloc);
    } catch (err) {
      emitToast('提交卡位选择失败：' + extractErrorMessage(err));
      busy = false; render();
    }
  }

  async function revealDojo(allocations) {
    if (!session) return;
    stopAuto();
    const uid = session.uid || session.session_id;
    busy = true;
    try {
      const res = await api.post('/dojo/' + encodeURIComponent(uid) + '/reveal', allocations ? { allocations } : {});
      revealData = (res && (res.reveal || res.reveal_report)) || res;
      session = (res && res.session) || Object.assign({}, session, { revealed: true });
      pendingConfirm = null;
      emitToast('🔓 真相已揭晓！');
    } catch (err) {
      emitToast('揭晓失败：' + extractErrorMessage(err));
    } finally { busy = false; render(); }
  }

  async function saveToMistakeBook() {
    const rv = getRv();
    if (!rv && !session) return;
    const bench = (rv && rv.benchmarks) || {};
    const sum = (rv && rv.summary) || {};
    const topRank = (rv && Array.isArray(rv.ranking) && rv.ranking[0]) || null;
    const code = (rv && rv.ts_code) || (topRank && topRank.ts_code) || '';
    const name = (rv && rv.name) || (topRank && topRank.name) || '';
    if (!code) { emitToast('当前会话无具体标的编码可收入错题本'); return; }
    try {
      await api.post('/mistakes', {
        source_uid: (session && (session.uid || session.session_id)) || '',
        source_mode: 'dojo_run',
        ts_code: code,
        name,
        entry_date: (rv && rv.start_date) || '',
        exit_date: (rv && (rv.current_date || rv.end_date)) || '',
        pnl_pct: numOrNull(bench.user_return_pct ?? (rv && rv.return_pct)) || 0,
        r_multiple: numOrNull(sum.avg_r),
        mistake_tags: [rv && rv.quadrant ? rv.quadrant : '道场错题', rv && rv.grade ? ('评级' + rv.grade) : '复盘'],
        note: (rv && rv.diagnosis) || '来自 K 线训练道场复盘收入',
      });
      emitToast('📥 已收入个人错题本，随时可匿名重考');
      if (typeof onMistakeSaved === 'function') onMistakeSaved();
    } catch (err) { emitToast('收入错题本失败：' + extractErrorMessage(err)); }
  }

  function renderLobby() {
    container.innerHTML = '<div class="sim-toolbar">'
      + '<label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer">'
      + '<input type="checkbox" data-opt="blind"' + (blindMode ? ' checked' : '') + ' />'
      + '<span>启用双盲脱敏（隐藏真实代码 / 日期 / 归一化 100 坐标系）</span></label>'
      + '<span class="sim-muted" style="margin-left:auto">初始资金：</span>'
      + '<select class="sim-sel sim-mono" data-opt="cash">'
      + [100000, 500000, 1000000].map((v) => '<option value="' + v + '"' + (initCash === v ? ' selected' : '') + '>' + (v / 10000) + ' 万</option>').join('')
      + '</select></div><div class="sim-scen-grid">'
      + scenarios.map((sc) => '<article class="sim-scen-card' + (sc.featured ? ' featured' : '') + '">'
        + '<div class="sim-scen-top"><span class="sim-scen-title">' + esc(sc.icon) + ' ' + esc(sc.title) + '</span>'
        + '<span class="sim-pill ' + (sc.featured ? 'up' : 'accent') + '">' + esc(sc.tag) + '</span></div>'
        + '<p class="sim-scen-desc">' + esc(sc.desc) + '</p>'
        + '<button type="button" class="sim-btn ' + (sc.featured ? 'primary' : '') + '" data-start-scen="' + esc(sc.id) + '"' + (busy ? ' disabled' : '') + '>'
        + (busy ? '正在抽题…' : '⚡ 一键开练') + '</button></article>').join('') + '</div>';
    container.querySelector('[data-opt="blind"]')?.addEventListener('change', (ev) => { blindMode = !!ev.target.checked; });
    container.querySelector('[data-opt="cash"]')?.addEventListener('change', (ev) => { initCash = Number(ev.target.value) || 500000; });
    container.onclick = (ev) => {
      const btn = ev.target.closest('[data-start-scen]');
      if (btn && !btn.disabled) startScenario(btn.dataset.startScen);
    };
  }

  function renderSeatArena() {
    const cands = Array.isArray(session.candidates) ? session.candidates : [];
    const totalPct = Object.values(seatAlloc).reduce((a, b) => a + Number(b || 0), 0);
    const rv = getRv();
    const rankMap = new Map();
    if (rv && Array.isArray(rv.ranking)) rv.ranking.forEach((r) => rankMap.set(r.candidate_id, r));

    container.innerHTML = '<div class="sim-dojo-top"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
      + '<span class="sim-pill up">👑 主线多票卡位</span>'
      + '<b>' + esc(session.display_sector || (rv && rv.sector_name) || '匿名主线启动日') + '</b>'
      + '<span class="sim-muted">已分配仓位 <b class="sim-mono">' + totalPct + '%</b> / 100%</span></div>'
      + '<div style="display:flex;gap:6px">'
      + (!rv ? '<button type="button" class="sim-btn primary" data-act="seat-submit"' + (busy ? ' disabled' : '') + '>⚡ 确认选龙，快进 5 日验真</button>' : '')
      + '<button type="button" class="sim-btn" data-act="exit-dojo">← 返回大厅</button></div></div>'
      + '<div class="sim-seat-grid">'
      + cands.map((c) => {
        const cid = c.candidate_id || c.alias;
        const alloc = Number(seatAlloc[cid] || 0);
        const rk = rankMap.get(cid);
        const isWin = Boolean(rk && rk.is_dragon);
        const closes = (c.mini_bars || []).map((b) => Number(b.c ?? b.close ?? 0));
        const fwd = rk ? rk.forward_5d_pct : c.forward_5d_pct;
        return '<div class="sim-seat-card' + (isWin ? ' winner' : (alloc > 0 ? ' picked' : '')) + '">'
          + '<div style="display:flex;align-items:center;justify-content:space-between;gap:6px">'
          + '<b>' + (rv && (rk || c).ts_code ? stockLinkHtml((rk || c).ts_code, (rk || c).name || cid) : esc(c.display_name || c.alias)) + '</b>'
          + (isWin ? '<span class="sim-pill up">🐉 真龙 #1</span>' : '<span class="sim-pill accent">板块 #' + esc(c.sector_rank ?? '—') + '</span>') + '</div>'
          + buildSparklineSvg(closes, { height: 56 })
          + '<div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;font-size:0.71rem" class="sim-mono">'
          + '<span>当日 <b class="' + signCls(c.day_pct) + '">' + fmtPct(c.day_pct, 1) + '</b></span>'
          + '<span>5日 <b class="' + signCls(c.prev_5d_pct) + '">' + fmtPct(c.prev_5d_pct, 1) + '</b></span>'
          + '<span>量比 <b>' + fmtNum(c.vol_ratio, 2) + '</b></span>'
          + '<span>紧度 <b>' + fmtNum(c.chip_tightness, 1) + '</b></span></div>'
          + (rv ? '<div style="padding:6px 8px;border-radius:var(--radius-sm);background:var(--card2);font-size:0.73rem" class="sim-mono">'
            + '5日表现 <b class="' + signCls(fwd) + '">' + fmtPct(fwd) + '</b>'
            + (rk && rk.user_weight > 0 ? (' · 你配 ' + Math.round(rk.user_weight * 100) + '%') : '') + '</div>'
            : '<div class="sim-chips-wrap">' + [0, 25, 50, 100].map((p) => '<button type="button" class="sim-chip' + (alloc === p ? ' on' : '')
              + '" data-seat="' + esc(cid) + '" data-pct="' + p + '">' + (p === 0 ? '弃权' : (p + '%')) + '</button>').join('') + '</div>')
          + '</div>';
      }).join('') + '</div>' + (rv ? renderRevealSection(rv) : '');

    container.onclick = (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline) return;
      if (btn.dataset.seat) { seatAlloc[btn.dataset.seat] = Number(btn.dataset.pct || 0); renderSeatArena(); }
      else if (btn.dataset.act === 'seat-submit') submitSeatPicks();
      else if (btn.dataset.act === 'exit-dojo') { session = null; revealData = null; render(); }
      else if (btn.dataset.act === 'save-mistake') saveToMistakeBook();
      else if (btn.dataset.act === 'play-again') startScenario('mainline_seat');
    };
  }

  function renderRevealSection(rv) {
    const grade = String(rv.grade || 'B').toUpperCase();
    const b = rv.benchmarks || {};
    const userPct = numOrNull(b.user_return_pct ?? rv.return_pct) ?? 0;
    const rows = [
      { label: '你的操作收益', val: userPct },
      b.buy_and_hold_pct != null ? { label: '买入持有基准', val: Number(b.buy_and_hold_pct) } : null,
      b.ma5_stop_pct != null ? { label: '破MA5纪律基准', val: Number(b.ma5_stop_pct) } : null,
      b.sector_equal_weight_pct != null ? { label: '板块等权均值', val: Number(b.sector_equal_weight_pct) } : null,
      b.dragon_return_pct != null ? { label: '真龙5日涨幅', val: Number(b.dragon_return_pct) } : null,
      b.mistake_orig_pnl_pct != null ? { label: '错题当年原操作', val: Number(b.mistake_orig_pnl_pct) } : null,
    ].filter(Boolean);
    const maxAbs = Math.max(5, ...rows.map((r) => Math.abs(r.val || 0)));
    const excerpt = (rv.daily_review && rv.daily_review.excerpt) || '';

    return '<section class="sim-card" style="display:flex;flex-direction:column;gap:12px"><div class="sim-reveal-hero">'
      + '<div style="display:flex;align-items:center;gap:12px"><div class="sim-grade-badge grade-' + esc(grade) + '">' + esc(grade) + '</div>'
      + '<div><div style="font-size:0.96rem;font-weight:750;color:var(--fg-strong)">🔓 揭晓时刻 · '
      + (rv.ts_code ? stockLinkHtml(rv.ts_code, (rv.name || rv.ts_code) + ' (' + rv.ts_code + ')') : esc(rv.sector_name || '主线卡位揭晓'))
      + (rv.quadrant ? ' <span class="sim-pill accent">' + esc(rv.quadrant) + '</span>' : '') + '</div>'
      + '<div class="sim-muted sim-mono" style="margin-top:3px">真实区间 ' + fmtDate(rv.start_date) + ' → ' + fmtDate(rv.current_date || rv.end_date)
      + (rv.sector_name ? (' ｜ 主线：' + esc(rv.sector_name)) : '') + (rv.score != null ? (' ｜ 综合 ' + fmtNum(rv.score, 1) + '分') : '') + '</div></div></div>'
      + '<div style="display:flex;gap:8px;flex-wrap:wrap">'
      + '<button type="button" class="sim-btn warn" data-act="save-mistake">📥 收入个人错题本</button>'
      + '<button type="button" class="sim-btn primary" data-act="play-again">🔁 再来一局</button>'
      + '<button type="button" class="sim-btn" data-act="exit-dojo">🏛 返回大厅</button></div></div>'
      + '<div class="sim-grid-eq"><div class="sim-hud-panel"><h4>📊 四维收益对照</h4><div class="sim-bench-bars">'
      + rows.map((r) => '<div class="sim-bench-row"><span>' + esc(r.label) + '</span>'
        + '<div class="sim-bar-track"><div class="sim-bar-fill ' + (r.val >= 0 ? 'is-up' : 'is-ok') + '" style="width:' + Math.min(100, Math.round((Math.abs(r.val) / maxAbs) * 100)) + '%"></div></div>'
        + '<b class="sim-mono ' + signCls(r.val) + '" style="text-align:right">' + fmtPct(r.val) + '</b></div>').join('')
      + '</div><div class="sim-muted" style="font-size:0.74rem;line-height:1.6">' + esc(rv.diagnosis || '') + '</div></div>'
      + '<div class="sim-hud-panel"><h4>📝 历史《日复盘 MD》摘录</h4>' + renderMarkdownSafe(excerpt) + '</div></div></section>';
  }

  function renderArenaSkeleton() {
    const uid = session.uid || 'dojo';
    container.innerHTML = '<div class="sim-dojo-top" data-slot="dojo-top"></div>'
      + '<div class="sim-dojo-arena"><div style="min-width:0"><div class="sim-chart-toolbar">'
      + '<div class="sim-chips-wrap"><button type="button" class="sim-chip' + (showMA ? ' on' : '') + '" data-tog="ma">MA5/10/20</button>'
      + '<button type="button" class="sim-chip' + (showYW ? ' on' : '') + '" data-tog="yw">黄白线</button>'
      + '<button type="button" class="sim-chip" data-tog="fit">适配视图</button></div>'
      + '<span class="sim-mono sim-muted" data-slot="bar-readout"></span></div>'
      + '<div class="sim-chart-box"><div class="sim-chart-lwc" data-slot="lwc"></div></div>'
      + '<div class="sim-intra-wrap" data-slot="intra-wrap" hidden>'
      + '<div style="display:flex;justify-content:space-between;font-size:0.7rem" class="sim-muted"><span>当日同步分时</span><span class="sim-mono" data-slot="intra-meta"></span></div>'
      + '<canvas class="sim-intra-canvas" data-slot="intra-canvas"></canvas></div>'
      + '<div class="sim-transport" data-slot="transport"></div></div>'
      + '<div class="sim-hud-box" data-slot="hud"></div></div><div data-slot="reveal"></div>';

    chartApi = createDojoChart({ chartEl: container.querySelector('[data-slot="lwc"]'), intradayCanvas: container.querySelector('[data-slot="intra-canvas"]') });
    mountedUid = uid;
    container.onclick = (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline) return;
      if (btn.dataset.tog === 'ma') { showMA = !showMA; btn.classList.toggle('on', showMA); chartApi.setOptions({ showMA }); }
      else if (btn.dataset.tog === 'yw') { showYW = !showYW; btn.classList.toggle('on', showYW); chartApi.setOptions({ showYW }); }
      else if (btn.dataset.tog === 'fit') { chartApi.resetFit(); }
      else if (btn.dataset.step) { stopAuto(); stepDojo({ step: btn.dataset.step }); }
      else if (btn.dataset.logic) { selectedLogic = btn.dataset.logic; renderArenaBody(); }
      else if (btn.dataset.dord) { const [sd, rt] = btn.dataset.dord.split(':'); submitDojoOrder(sd, Number(rt || 1), false); }
      else if (btn.dataset.act === 'force-dojo') { if (pendingConfirm) submitDojoOrder(pendingConfirm.side, pendingConfirm.ratio, true); }
      else if (btn.dataset.act === 'cancel-confirm') { pendingConfirm = null; renderArenaBody(); }
      else if (btn.dataset.act === 'auto') { autoPlay = !autoPlay; syncArenaControls(); if (autoPlay) scheduleAuto(); else stopAuto(); }
      else if (btn.dataset.act === 'speed') { autoSpeed = autoSpeed === 1 ? 3 : 1; syncArenaControls(); }
      else if (btn.dataset.act === 'reveal') { revealDojo(); }
      else if (btn.dataset.act === 'pass') { stopAuto(); stepDojo({ step: '1d', pass_action: true }); }
      else if (btn.dataset.act === 'exit-dojo') { stopAuto(); destroyChart(); session = null; revealData = null; render(); }
      else if (btn.dataset.act === 'save-mistake') { saveToMistakeBook(); }
      else if (btn.dataset.act === 'play-again') { startScenario(session.scenario || 'random_blind'); }
    };
  }

  function syncArenaControls() {
    const tr = container && container.querySelector('[data-slot="transport"]');
    if (!tr || !session) return;
    const done = Boolean(session.revealed || getRv());
    tr.innerHTML = '<div style="display:flex;gap:6px;flex-wrap:wrap">'
      + '<button type="button" class="sim-btn mini" data-step="15m"' + (busy || done ? ' disabled' : '') + '>+15m</button>'
      + '<button type="button" class="sim-btn mini" data-step="30m"' + (busy || done ? ' disabled' : '') + '>+30m</button>'
      + '<button type="button" class="sim-btn primary mini" data-step="1d"' + (busy || done ? ' disabled' : '') + '>+1日 (Space)</button>'
      + '<button type="button" class="sim-btn mini' + (autoPlay ? ' warn' : '') + '" data-act="auto"' + (done ? ' disabled' : '') + '>' + (autoPlay ? '⏸ 暂停' : '▶ 自动播') + '</button>'
      + '<button type="button" class="sim-btn mini sim-mono" data-act="speed">' + autoSpeed + 'x</button></div>'
      + '<button type="button" class="sim-btn ' + (done ? '' : 'warn') + ' mini" data-act="reveal"' + (busy || done ? ' disabled' : '') + '>'
      + (done ? '🔓 已揭晓真相' : '🔓 揭晓真相 (R)') + '</button>';
  }

  function renderArenaBody() {
    if (!session || !container) return;
    const uid = session.uid || 'dojo';
    if (!chartApi || mountedUid !== uid) renderArenaSkeleton();
    const rv = getRv();
    const baseBars = Array.isArray(session.bars) ? session.bars : [];
    const postBars = (rv && Array.isArray(session.post_reveal_bars)) ? session.post_reveal_bars : [];
    const allBars = baseBars.concat(postBars);
    const lastBar = baseBars.length ? baseBars[baseBars.length - 1] : null;
    const acct = session.account || {};
    const equity = numOrNull(acct.equity) ?? initCash;
    const retPct = numOrNull(acct.return_pct) ?? ((equity / initCash - 1) * 100);
    const pos = session.position || {};
    const posQty = Number(pos.qty || 0);
    const availQty = Number(pos.available_qty || 0);
    const env = session.env_hud || {};
    const idxVals = (env.index_880008_norm || []).map((x) => Number(x.value ?? x.close ?? 0));
    const regState = env.regime_state || '未知';
    const topEl = container.querySelector('[data-slot="dojo-top"]');
    if (topEl) {
      topEl.innerHTML = '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
        + '<span class="sim-pill accent">' + esc(session.display_name || session.display_code || '匿名标的') + '</span>'
        + '<span class="sim-mono"><b>Day ' + (session.day_index || 1) + ' / ' + (session.total_days || 20) + '</b> ' + esc(String(session.sim_time || '').slice(0, 5)) + '</span>'
        + '<span class="sim-mono">净值 <b>' + fmtMoney(equity) + '</b> (<b class="' + signCls(retPct) + '">' + fmtPct(retPct) + '</b>)</span>'
        + (posQty > 0 ? '<span class="sim-pill ' + (availQty > 0 ? 'down' : 'warn') + '">持仓 ' + posQty + ' · ' + (availQty > 0 ? ('可卖 ' + availQty) : 'T+1锁') + '</span>' : '<span class="sim-pill">空仓</span>')
        + '</div><button type="button" class="sim-btn mini" data-act="exit-dojo">← 返回大厅</button>';
    }
    const readEl = container.querySelector('[data-slot="bar-readout"]');
    if (readEl && lastBar) readEl.textContent = 'O ' + fmtNum(lastBar.open) + '  H ' + fmtNum(lastBar.high) + '  L ' + fmtNum(lastBar.low) + '  C ' + fmtNum(lastBar.close) + (session.day_change_pct != null ? ('  (' + fmtPct(session.day_change_pct) + ')') : '');
    const intraWrap = container.querySelector('[data-slot="intra-wrap"]');
    const intraBars = Array.isArray(session.intraday_bars) ? session.intraday_bars : [];
    if (intraWrap) {
      intraWrap.hidden = intraBars.length === 0;
      const metaEl = container.querySelector('[data-slot="intra-meta"]');
      if (metaEl && intraBars.length) metaEl.textContent = (session.intraday_freq || '5m') + ' · 截断至 ' + (intraBars[intraBars.length - 1].time || '');
    }
    chartApi.setData({
      bars: allBars, blind: Boolean(session.blind !== false && !rv), revealed: Boolean(rv),
      revealSplitIdx: baseBars.length - 1, markers: session.markers || [],
      costPrice: pos.avg_cost || null, stopLossPrice: pos.stop_loss_1r || numOrNull(stopLossInput),
      intradayBars: intraBars, prevClose: session.prev_close || null,
    });
    syncArenaControls();

    const hudEl = container.querySelector('[data-slot="hud"]');
    if (hudEl) {
      const done = Boolean(rv);
      const sectors = Array.isArray(env.top_sectors) ? env.top_sectors : [];
      hudEl.innerHTML = '<div class="sim-hud-panel"><h4>🌐 匿名市场环境 HUD <span class="sim-pill ' + (regState === '多' ? 'up' : (regState === '空' ? 'down' : 'warn')) + '">AMV ' + esc(regState) + '</span></h4>'
        + '<div class="sim-muted" style="font-size:0.7rem">全A(880008) 同期归一化走势</div>' + buildSparklineSvg(idxVals, { height: 50 })
        + '<div style="display:flex;gap:5px;flex-wrap:wrap">'
        + '<span class="sim-pill accent">情绪 ' + esc(env.sentiment_stage || '—') + (env.sentiment_score != null ? (' ' + fmtNum(env.sentiment_score, 0)) : '') + '</span>'
        + '<span class="sim-pill warn">红线 ' + (env.position_cap_pct != null ? (env.position_cap_pct + '%') : '—') + '</span>'
        + (env.panic_score != null ? '<span class="sim-pill">恐慌 ' + fmtNum(env.panic_score, 1) + '</span>' : '')
        + (env.stock_sector_rank != null ? '<span class="sim-pill up">板块第#' + env.stock_sector_rank + '</span>' : '') + '</div>'
        + (sectors.length ? '<div style="display:flex;flex-direction:column;gap:3px;font-size:0.71rem">' + sectors.slice(0, 4).map((s) => '<div style="display:flex;justify-content:space-between"><span' + (s.is_own_sector ? ' class="sim-accent"' : '') + '>' + esc(s.name) + '</span><b class="sim-mono ' + signCls(s.d1_pct) + '">' + fmtPct(s.d1_pct) + '</b></div>').join('') + '</div>' : '')
        + '</div><div class="sim-hud-panel"><h4>⚔ 极速操盘台 <span class="sim-muted">键 1-5 切标签</span></h4>'
        + '<div class="sim-chips-wrap">' + LOGIC_TAGS.map((t) => '<button type="button" class="sim-chip' + (selectedLogic === t.id ? ' on' : '') + '" data-logic="' + esc(t.id) + '">' + esc(t.label) + '</button>').join('') + '</div>'
        + '<div class="sim-field"><label><span>事前 1R 止损价（设后防裸奔违纪）</span></label>'
        + '<input class="sim-inp sim-mono" data-dojo-sl type="number" step="0.01" value="' + esc(stopLossInput) + '" placeholder="低于现价的止损位" /></div>'
        + (pendingConfirm ? '<div style="padding:8px;border-radius:var(--radius-sm);background:var(--danger-bg);border:1px solid var(--danger);font-size:0.72rem">'
          + '<b class="sim-danger">🚨 纪律拦截：</b>' + (pendingConfirm.discipline.flags || []).map((f) => esc(f.label || f.code)).join(' · ')
          + '<div style="display:flex;gap:6px;margin-top:6px"><button type="button" class="sim-btn mini" data-act="cancel-confirm">返回设止损</button>'
          + '<button type="button" class="sim-btn danger mini" data-act="force-dojo">明知违规，强制执行</button></div></div>' : '')
        + '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px">'
        + '<button type="button" class="sim-btn buy mini" data-dord="BUY:0.25"' + (busy || done ? ' disabled' : '') + '>买 25%</button>'
        + '<button type="button" class="sim-btn buy mini" data-dord="BUY:0.5"' + (busy || done ? ' disabled' : '') + '>买 50%</button>'
        + '<button type="button" class="sim-btn buy mini" data-dord="BUY:1"' + (busy || done ? ' disabled' : '') + '>全仓买</button></div>'
        + '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px">'
        + '<button type="button" class="sim-btn sell mini" data-dord="SELL:0.5"' + (busy || done || availQty <= 0 ? ' disabled' : '') + '>卖 50%</button>'
        + '<button type="button" class="sim-btn sell mini" data-dord="SELL:1"' + (busy || done || availQty <= 0 ? ' disabled' : '') + '>全仓卖</button>'
        + '<button type="button" class="sim-btn mini" data-act="pass"' + (busy || done ? ' disabled' : '') + '>🛑 PASS</button></div></div>';
      const slInp = hudEl.querySelector('[data-dojo-sl]');
      if (slInp) slInp.addEventListener('input', () => { stopLossInput = slInp.value; });
    }
    const revSlot = container.querySelector('[data-slot="reveal"]');
    if (revSlot) revSlot.innerHTML = rv ? renderRevealSection(rv) : '';
  }

  function render() {
    if (!container) return;
    if (!session) { destroyChart(); renderLobby(); return; }
    if (isSeatMode(session)) { destroyChart(); renderSeatArena(); return; }
    renderArenaBody();
  }

  function onKeyDown(ev) {
    if (!tabActive || !session || isSeatMode(session) || isTypingTarget(ev)) return;
    if (ev.code === 'Space' && !ev.ctrlKey && !ev.altKey && !ev.metaKey) { ev.preventDefault(); stopAuto(); stepDojo({ step: '1d' }); }
    else if ((ev.key === 'r' || ev.key === 'R') && !ev.ctrlKey && !ev.altKey && !ev.metaKey) { ev.preventDefault(); revealDojo(); }
    else if (/^[1-5]$/.test(ev.key) && !ev.ctrlKey && !ev.altKey && !ev.metaKey) {
      const tag = LOGIC_TAGS[Number(ev.key) - 1];
      if (tag) { selectedLogic = tag.id; renderArenaBody(); }
    }
  }

  if (typeof document !== 'undefined') document.addEventListener('keydown', onKeyDown);

  return {
    load: loadScenarios,
    setActive(on) { tabActive = Boolean(on); if (tabActive && chartApi) chartApi.resetFit(); },
    startMistakeRetest(mistakeId) { return startScenario('mistake_retest', { mistake_id: mistakeId }); },
    hasActiveSession: () => !!session,
    destroy() { stopAuto(); destroyChart(); if (typeof document !== 'undefined') document.removeEventListener('keydown', onKeyDown); },
  };
}
