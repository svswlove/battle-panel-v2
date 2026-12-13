// 模拟道场 · 统一行为归因中心 & 个人错题本（支持勾选合并主纸面盘 paper 历史成交）
import {
  buildSparklineSvg, emitToast, esc, extractErrorMessage,
  fmtDate, fmtMoney, fmtNum, fmtPct, numOrNull, signCls, stockLinkHtml,
} from './helpers.js';

const MODE_FILTERS = [
  { id: 'all', label: '全部模式' },
  { id: 'live_paper', label: '⚡ 实验模拟盘' },
  { id: 'dojo_run', label: '🥋 K线道场' },
  { id: 'tm_campaign', label: '⏳ 时光机战役' },
];

const TILT_META = {
  calm: { label: '冷静克制', cls: 'down' },
  warm: { label: '略微发热', cls: 'accent' },
  tilted: { label: '上头预警', cls: 'warn' },
  overheated: { label: '红温失控', cls: 'danger' },
};

async function copyText(text) {
  if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
    await navigator.clipboard.writeText(text);
    return true;
  }
  if (typeof document !== 'undefined') {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } finally { ta.remove(); }
    return true;
  }
  return false;
}

function renderZellaBar(mae, mfe, pnlPct) {
  const lo = Math.min(0, numOrNull(mae) ?? 0);
  const hi = Math.max(0, numOrNull(mfe) ?? 0);
  const pnl = numOrNull(pnlPct) ?? 0;
  const maxSpan = Math.max(5, Math.abs(lo), Math.abs(hi), Math.abs(pnl));
  const toPct = (v) => 50 + (v / maxSpan) * 46;
  const negL = toPct(lo);
  const posW = Math.max(0, toPct(hi) - 50);
  const negW = Math.max(0, 50 - negL);
  const dotX = Math.max(4, Math.min(96, toPct(pnl)));
  return '<div class="sim-zella" title="MAE ' + fmtPct(lo) + ' ｜ 实得 ' + fmtPct(pnl) + ' ｜ MFE ' + fmtPct(hi) + '">'
    + '<div class="sim-zella-rail">'
    + '<div class="sim-zella-neg" style="left:' + negL.toFixed(1) + '%;width:' + negW.toFixed(1) + '%"></div>'
    + '<div class="sim-zella-pos" style="left:50%;width:' + posW.toFixed(1) + '%"></div>'
    + '<div class="sim-zella-zero" style="left:50%"></div>'
    + '<div class="sim-zella-dot" style="left:' + dotX.toFixed(1) + '%"></div></div></div>';
}

export function createAnalyticsView({ container, api, onRetestMistake, onCountChange }) {
  let modeFilter = 'all';
  let includePaper = true;
  let overview = null;
  let mistakes = [];
  let loading = false;
  let loadSeq = 0;
  let destroyed = false;

  async function load() {
    if (destroyed) return;
    const seq = ++loadSeq;
    loading = true;
    render();
    try {
      const qsParts = [];
      if (modeFilter !== 'all') qsParts.push('mode=' + encodeURIComponent(modeFilter));
      if (includePaper) qsParts.push('include_paper=1');
      const qs = qsParts.length ? ('?' + qsParts.join('&')) : '';
      const [ovRes, msRes] = await Promise.all([
        api.get('/analytics/overview' + qs).catch(() => null),
        api.get('/mistakes').catch(() => null),
      ]);
      if (destroyed || seq !== loadSeq) return;
      overview = ovRes || {};
      const mList = (msRes && (msRes.items || msRes.mistakes)) || [];
      mistakes = Array.isArray(mList) ? mList : [];
      if (typeof onCountChange === 'function') onCountChange({ mistakeCount: mistakes.length });
    } catch (err) {
      if (!destroyed && seq === loadSeq) emitToast('加载归因中心失败：' + extractErrorMessage(err));
    } finally {
      if (seq === loadSeq) {
        loading = false;
        if (!destroyed) render();
      }
    }
  }

  async function addRoundTripToMistakes(rt) {
    try {
      await api.post('/mistakes', {
        source_uid: rt.source_uid || rt.universe_id || rt.uid || '',
        source_mode: rt.source_mode || rt.mode || modeFilter,
        ts_code: rt.ts_code || '',
        name: rt.name || '',
        entry_date: rt.entry_date || '',
        exit_date: rt.exit_date || '',
        pnl_pct: numOrNull(rt.pnl_pct) || 0,
        r_multiple: numOrNull(rt.r_multiple),
        mistake_tags: (rt.discipline_flags && rt.discipline_flags.length) ? rt.discipline_flags
          : (rt.is_sold_too_early ? ['卖飞错题'] : ['亏损复盘']),
        note: 'MAE ' + fmtPct(rt.mae_pct) + ' / MFE ' + fmtPct(rt.mfe_pct) + ' · 逻辑：' + (rt.logic_tag || '未标记'),
      });
      emitToast('📥 已收入个人错题本');
      await load();
    } catch (err) {
      emitToast('收入错题本失败：' + extractErrorMessage(err));
    }
  }

  function buildFallbackMarkdown(sum, rts) {
    const disc = sum.discipline_breakdown || {};
    const plan = disc.plan || {};
    const viol = disc.violation || {};
    return [
      '# 🔪 模拟道场 · 毒舌纪律复盘单',
      '',
      '- **筛选模式**：`' + modeFilter + '`（合并主纸面盘：`' + (includePaper ? '是' : '否') + '`）',
      '- **回合数 / 胜率 / 盈亏比 / 平均R**：`' + (sum.trade_count || 0) + '` / `' + fmtPct(sum.win_rate, 1, false) + '` / `' + fmtNum(sum.payoff_ratio) + '` / `' + fmtNum(sum.avg_r) + 'R`',
      '- **计划合规 vs 违纪冲动**：计划 `' + fmtMoney(plan.total_pnl || 0) + '` vs 违纪 `' + fmtMoney(viol.total_pnl || 0) + '`',
      '',
      '## 近期回合（MAE / MFE）',
      ...rts.slice(0, 15).map((r) => '- ' + (r.ts_code || '') + ' ' + (r.name || '') + ': 收益 ' + fmtPct(r.pnl_pct) + ' | MAE ' + fmtPct(r.mae_pct) + ' | MFE ' + fmtPct(r.mfe_pct) + ' | ' + (r.logic_tag || '')),
    ].join('\n');
  }

  function renderHeatmap(matrix) {
    if (!matrix.length) return '<div class="sim-empty-inline">暂无足够已结案回合生成 Regime × 逻辑热力矩阵。</div>';
    const regimes = Array.from(new Set(matrix.map((m) => m.env_regime || '未知')));
    const tags = Array.from(new Set(matrix.map((m) => m.logic_tag || '未标记')));
    const map = new Map();
    matrix.forEach((m) => map.set((m.env_regime || '未知') + '||' + (m.logic_tag || '未标记'), m));
    return '<div class="sim-tbl-wrap"><table class="sim-tbl"><thead><tr><th>AMV Regime \\ 逻辑</th>'
      + tags.map((t) => '<th class="c">' + esc(t) + '</th>').join('') + '</tr></thead><tbody>'
      + regimes.map((reg) => '<tr><td><b>' + esc(reg) + '</b></td>'
        + tags.map((tag) => {
          const cell = map.get(reg + '||' + tag);
          if (!cell) return '<td class="c sim-muted">—</td>';
          const cls = Number(cell.avg_pnl_pct || 0) >= 0 ? 'pos' : 'neg';
          return '<td><div class="sim-heat-cell ' + cls + '"><div><b>' + fmtPct(cell.avg_pnl_pct, 1) + '</b></div>'
            + '<div style="font-size:0.65rem;opacity:.85">胜' + fmtNum(cell.win_rate, 0) + '% · ' + cell.count + '笔</div></div></td>';
        }).join('') + '</tr>').join('')
      + '</tbody></table></div>';
  }

  function render() {
    if (!container) return;
    if (loading && !overview) {
      container.innerHTML = '<div class="sim-loading"><i class="sim-spin"></i><span>正在汇总三态交易账本与行为归因…</span></div>';
      return;
    }
    const ov = overview || {};
    const sum = ov.summary || ov;
    const rts = Array.isArray(ov.round_trips) ? ov.round_trips : [];
    const curve = Array.isArray(ov.equity_curve) ? ov.equity_curve : [];
    const tilt = sum.tiltmeter || ov.tiltmeter || { current_score: 0, max_score: 0, level: 'calm', series: [] };
    const tiltInfo = TILT_META[tilt.level] || TILT_META.calm;
    const disc = sum.discipline_breakdown || {};
    const plan = disc.plan || { count: 0, total_pnl: 0, win_rate: 0 };
    const viol = disc.violation || { count: 0, total_pnl: 0, win_rate: 0 };
    const scissor = Number(plan.total_pnl || 0) - Number(viol.total_pnl || 0);
    const matrix = Array.isArray(sum.regime_logic_matrix) ? sum.regime_logic_matrix : [];
    const paperAvail = !!ov.paper_trades_available;
    const paperMerged = Number(ov.paper_merged_exec_count || 0);
    const paperBadge = includePaper
      ? (paperMerged > 0 ? ('已合并 ' + paperMerged + ' 笔') : (paperAvail ? '已勾选 · 0 笔' : '主纸面盘暂无历史成交'))
      : (paperAvail ? '可合并主纸面盘历史流水' : '主纸面盘暂无历史成交');

    container.innerHTML = ''
      + '<div class="sim-toolbar">'
      + '  <div class="sim-chips-wrap">'
      + MODE_FILTERS.map((f) => '<button type="button" class="sim-chip' + (modeFilter === f.id ? ' on' : '') + '" data-mfilter="' + esc(f.id) + '">' + f.label + '</button>').join('')
      + '  </div>'
      + '  <label class="sim-chk" style="margin-left:6px"><input type="checkbox" data-opt="include-paper"' + (includePaper ? ' checked' : '') + ' />'
      + '    <span>合并主纸面盘(paper)历史成交</span></label>'
      + '  <span class="sim-pill ' + (includePaper && paperMerged > 0 ? 'accent' : '') + ' sim-mono">' + esc(paperBadge) + '</span>'
      + '  <button type="button" class="sim-btn primary mini" style="margin-left:auto" data-act="copy-md">📋 复制毒舌复盘 Markdown（喂 AI）</button></div>'

      + '<div class="sim-kpi-grid cols-6">'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>胜率</span><span class="sim-mono">' + (sum.win_count || 0) + '胜/' + (sum.loss_count || 0) + '负</span></div>'
      + '    <div class="sim-kpi-val">' + fmtNum(sum.win_rate, 1) + '%</div><div class="sim-kpi-sub">回合 ' + (sum.trade_count || 0) + ' 笔</div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>盈亏比</span><span class="sim-muted">PF ' + fmtNum(sum.profit_factor) + '</span></div>'
      + '    <div class="sim-kpi-val">' + fmtNum(sum.payoff_ratio) + '</div><div class="sim-kpi-sub">均盈 ' + fmtPct(sum.avg_win_pct, 1) + '</div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>平均 R 倍数</span><span class="sim-muted">风险回报</span></div>'
      + '    <div class="sim-kpi-val ' + signCls(sum.avg_r) + '">' + (sum.avg_r != null ? (fmtNum(sum.avg_r) + 'R') : '—') + '</div><div class="sim-kpi-sub">均亏 ' + fmtPct(sum.avg_loss_pct, 1) + '</div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>单笔期望值</span><span class="sim-muted">每笔均赚</span></div>'
      + '    <div class="sim-kpi-val ' + signCls(sum.expectancy_pct) + '">' + fmtPct(sum.expectancy_pct) + '</div><div class="sim-kpi-sub">卖飞 ' + (sum.sold_too_early_count || 0) + ' 笔</div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>最大回撤</span><span class="sim-muted">Sharpe ' + fmtNum(sum.sharpe_approx) + '</span></div>'
      + '    <div class="sim-kpi-val sim-down">-' + fmtNum(sum.max_drawdown_pct, 2) + '%</div><div class="sim-kpi-sub">费用 ' + fmtMoney(sum.total_fees || 0) + '</div></div>'
      + '  <div class="sim-kpi"><div class="sim-kpi-lbl"><span>计划 vs 违纪剪刀差</span><span class="sim-pill ' + (viol.count ? 'danger' : 'down') + '">违纪' + (viol.count || 0) + '</span></div>'
      + '    <div class="sim-kpi-val ' + signCls(scissor) + '">' + (scissor > 0 ? '+' : '') + fmtMoney(scissor) + '</div>'
      + '    <div class="sim-kpi-sub">计划 ' + fmtMoney(plan.total_pnl || 0) + ' / 违纪 ' + fmtMoney(viol.total_pnl || 0) + '</div></div></div>'

      + '<div class="sim-grid-eq">'
      + '  <section class="sim-card"><div class="sim-card-hd"><h3>📈 综合净值曲线</h3><span class="sim-muted sim-mono">' + curve.length + ' 节点</span></div>'
      + buildSparklineSvg(curve.map((p) => Number(p.equity || p.return_pct || 0)), { height: 74 }) + '</section>'
      + '  <section class="sim-card"><div class="sim-card-hd"><h3>🌡 Tiltmeter 上头指数趋势</h3>'
      + '    <span class="sim-pill ' + tiltInfo.cls + '">' + tiltInfo.label + ' · 当前 ' + fmtNum(tilt.current_score, 1) + ' / 峰值 ' + fmtNum(tilt.max_score, 1) + '</span></div>'
      + buildSparklineSvg((tilt.series || []).map((x) => Number(x.score || 0)), { height: 74, tone: tilt.current_score >= 45 ? 'is-up' : 'is-warn' }) + '</section></div>'

      + '<section class="sim-card"><div class="sim-card-hd"><h3>📏 单笔 MAE / MFE Zella 效率标尺</h3>'
      + '<span class="sim-muted">绿段=持有期最大浮亏 MAE · 红段=最高浮盈 MFE · 圆点=真实落袋收益</span></div>'
      + (rts.length ? '<div class="sim-tbl-wrap"><table class="sim-tbl"><thead><tr><th>标的 / 区间</th><th class="n">收益% / R</th><th>Zella 效率标尺 (MAE ↔ MFE)</th><th class="n">卖后5日+</th><th>逻辑 / 纪律</th><th class="c">错题</th></tr></thead><tbody>'
        + rts.slice().reverse().slice(0, 30).map((r, idx) => '<tr><td>' + stockLinkHtml(r.ts_code, r.name || r.ts_code)
          + '<div class="sim-muted sim-mono" style="font-size:0.66rem">' + fmtDate(r.entry_date) + ' → ' + fmtDate(r.exit_date) + '</div></td>'
          + '<td class="n ' + signCls(r.pnl_pct) + '"><div><b>' + fmtPct(r.pnl_pct) + '</b></div>'
          + '<div class="sim-muted" style="font-size:0.66rem">' + (r.r_multiple != null ? (fmtNum(r.r_multiple) + 'R') : '—') + '</div></td>'
          + '<td>' + renderZellaBar(r.mae_pct, r.mfe_pct, r.pnl_pct) + '</td>'
          + '<td class="n">' + (r.post_exit_mfe_pct != null ? ('<span class="' + (r.is_sold_too_early ? 'sim-up' : 'sim-muted') + '">+' + fmtNum(r.post_exit_mfe_pct, 1) + '%</span>') : '—')
          + (r.is_sold_too_early ? ' <span class="sim-pill warn">卖飞</span>' : '') + '</td>'
          + '<td><span class="sim-pill ' + (r.discipline_status === 'violation' ? 'danger' : 'accent') + '">' + esc(r.logic_tag || '未标记') + '</span></td>'
          + '<td class="c"><button type="button" class="sim-btn mini" data-rt-mistake="' + idx + '">+ 收入</button></td></tr>').join('')
        + '</tbody></table></div>'
        : '<div class="sim-empty-inline">暂无已结案回合。在模拟盘、K线道场或时光机中完成买卖闭环后，此处自动生成 MAE/MFE 效率体检。</div>')
      + '</section>'

      + '<div class="sim-grid-eq">'
      + '  <section class="sim-card"><div class="sim-card-hd"><h3>🔥 AMV Regime × 逻辑标签胜率热力表</h3></div>' + renderHeatmap(matrix) + '</section>'
      + '  <section class="sim-card"><div class="sim-card-hd"><h3>📓 个人错题本 <span class="sim-pill warn">' + mistakes.length + ' 题</span></h3>'
      + '    <span class="sim-muted">一键送入道场匿名重考</span></div>'
      + (mistakes.length ? '<div class="sim-tbl-wrap"><table class="sim-tbl"><thead><tr><th>标的 / 标签</th><th class="n">原盈亏 / R</th><th class="n">重考记录</th><th class="c">重考</th></tr></thead><tbody>'
        + mistakes.map((m) => '<tr><td><div>' + stockLinkHtml(m.ts_code, m.name || m.ts_code) + '</div>'
          + '<div class="sim-chips-wrap" style="margin-top:3px">' + (m.mistake_tags || []).slice(0, 2).map((t) => '<span class="sim-pill danger">' + esc(t) + '</span>').join('') + '</div></td>'
          + '<td class="n ' + signCls(m.pnl_pct) + '"><div>' + fmtPct(m.pnl_pct) + '</div>'
          + '<div class="sim-muted" style="font-size:0.66rem">' + (m.r_multiple != null ? (fmtNum(m.r_multiple) + 'R') : fmtDate(m.entry_date)) + '</div></td>'
          + '<td class="n"><div>' + (m.retest_count || 0) + ' 次</div>'
          + '<div class="sim-muted" style="font-size:0.66rem">最佳 ' + (m.best_retest_pnl_pct != null ? fmtPct(m.best_retest_pnl_pct) : '—') + '</div></td>'
          + '<td class="c"><button type="button" class="sim-btn primary mini" data-retest="' + esc(m.id) + '">🥋 匿名重考</button></td></tr>').join('')
        + '</tbody></table></div>'
        : '<div class="sim-empty-inline">错题本为空。在 K 线道场揭晓页或上方回合表点「收入错题本」沉淀你的高价值反面教材！</div>')
      + '  </section></div>';

    const incCk = container.querySelector('[data-opt="include-paper"]');
    if (incCk) incCk.addEventListener('change', async () => { includePaper = !!incCk.checked; await load(); });

    const reversedRts = rts.slice().reverse().slice(0, 30);
    container.onclick = async (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline) return;
      if (btn.dataset.mfilter) { modeFilter = btn.dataset.mfilter; await load(); return; }
      if (btn.dataset.act === 'copy-md') {
        const md = ov.postmortem_markdown || ov.postmortem_md || buildFallbackMarkdown(sum, rts);
        try {
          await copyText(md);
          emitToast('📋 毒舌复盘 Markdown 已复制！直接粘贴喂给 AI 做深度复盘');
        } catch (err) { emitToast('复制失败：' + extractErrorMessage(err)); }
        return;
      }
      if (btn.dataset.rtMistake != null) {
        const rt = reversedRts[Number(btn.dataset.rtMistake)];
        if (rt) await addRoundTripToMistakes(rt);
        return;
      }
      if (btn.dataset.retest && typeof onRetestMistake === 'function') onRetestMistake(btn.dataset.retest);
    };
  }

  return {
    load,
    destroy() {
      destroyed = true;
      loadSeq += 1;
      if (container) container.onclick = null;
    },
  };
}
