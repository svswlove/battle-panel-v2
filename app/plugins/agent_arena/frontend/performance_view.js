// app/plugins/agent_arena/frontend/performance_view.js · 单宠战绩看板、纪律审计与流派哨兵视图
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { formatHoverSummary } from './perf_chart.js?v=0.9.0';

const DISC_FILTERS = [
  { id: 'all', label: '全部记录' },
  { id: 'cond_cancel', label: '改口撤止损' },
  { id: 'stop_breach', label: '扛单破1R' },
  { id: 'horizon_overdue', label: '超时未兑现' },
  { id: 'force_override', label: '强闯红灯' },
];

const BENCH_MODES = [
  { id: 'both', label: '双基准同框' },
  { id: 'sh', label: '对比上证' },
  { id: 'alla', label: '对比全A' },
];

export function filterDisciplineItems(items, filterId = 'all') {
  const arr = Array.isArray(items) ? items : [];
  if (!filterId || filterId === 'all') return arr;
  return arr.filter((x) => String(x?.category || '') === filterId);
}

function fmtYuanDiff(v) {
  if (v == null || !Number.isFinite(Number(v))) return '—';
  const n = Number(v);
  return `${n > 0 ? '+' : ''}${n.toFixed(2)} 元`;
}

function toneBadgeClass(tone) {
  if (tone === 'online') return 'is-online';
  if (tone === 'warn') return 'is-pending';
  if (tone === 'sleeping') return 'is-sleeping';
  if (tone === 'paused') return 'is-paused';
  return '';
}

function renderCurveCard(curve, discSum, benchMode, hoverIdx) {
  const c = curve || {};
  const pts = Array.isArray(c.points) ? c.points : [];
  const hoverPt = Number.isInteger(hoverIdx) && hoverIdx >= 0 && hoverIdx < pts.length ? pts[hoverIdx] : pts[pts.length - 1];
  const retCls = clsSign(c.latest_return_pct, 'aa-up', 'aa-down');
  const shExCls = clsSign(c.excess_vs_sh_pct, 'aa-up', 'aa-down');
  const alExCls = clsSign(c.excess_vs_alla_pct, 'aa-up', 'aa-down');
  const rate = discSum?.discipline_1r_rate_pct;

  const modeBtns = BENCH_MODES.map((m) => (
    `<button type="button" class="aa-btn mini${benchMode === m.id ? ' primary' : ''}" data-aa-act="set-bench" data-aa-bench="${m.id}">${esc(m.label)}</button>`
  )).join('');

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <div class="aa-form-row">
          <h3 class="aa-card-t">📈 单宠净值走势曲线（对比大盘基准）</h3>
          <span class="aa-sub">上证指数 · 全A等权</span>
        </div>
        <div class="aa-form-row">${modeBtns}</div>
      </div>

      <div class="aa-kpis aa-kpis-5">
        <div class="aa-kpi">
          <span class="aa-kpi-l">实盘累计收益</span>
          <span class="aa-kpi-v ${retCls}">${c.latest_return_pct != null ? pct(c.latest_return_pct) : '—'}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">相对上证超额</span>
          <span class="aa-kpi-v ${shExCls}">${c.excess_vs_sh_pct != null ? pct(c.excess_vs_sh_pct) : '—'}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">相对全A超额</span>
          <span class="aa-kpi-v ${alExCls}">${c.excess_vs_alla_pct != null ? pct(c.excess_vs_alla_pct) : '—'}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">实盘最大回撤</span>
          <span class="aa-kpi-v">${c.max_drawdown_pct != null ? `${fmtNum(c.max_drawdown_pct, 2)}%` : '—'}</span>
        </div>
        <div class="aa-kpi">
          <span class="aa-kpi-l">1R 纪律遵循率</span>
          <span class="aa-kpi-v ${rate != null && rate >= 80 ? 'aa-up' : (rate != null && rate < 60 ? 'aa-down' : '')}">${rate != null ? `${fmtNum(rate, 1)}%` : '暂无交易'}</span>
        </div>
      </div>

      <div class="aa-chart-wrap">
        <div class="aa-legend">
          <span class="aa-leg-item"><i class="aa-leg-swatch is-pet"></i>宠物实盘净值</span>
          ${(benchMode === 'both' || benchMode === 'sh') ? '<span class="aa-leg-item"><i class="aa-leg-swatch is-sh"></i>上证指数</span>' : ''}
          ${(benchMode === 'both' || benchMode === 'alla') ? '<span class="aa-leg-item"><i class="aa-leg-swatch is-alla"></i>全A等权</span>' : ''}
          <span class="aa-sub aa-mono" data-aa-chart-hover>${esc(formatHoverSummary(hoverPt))}</span>
        </div>
        <canvas class="aa-perf-canvas" data-aa-perf-chart height="220"></canvas>
      </div>
    </section>
  `;
}

function renderArchiveCard(archive) {
  const live = archive?.live || {};
  const camp = archive?.campaign || {};
  const dojo = archive?.dojo || {};
  const ov = archive?.overall || {};
  const diffCls = clsSign(ov.total_equity_diff, 'aa-up', 'aa-down');

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🏆 多维度战绩档案（实盘 × 全景战役 × 双盲道场）</h3>
        <div class="aa-form-row">
          <span class="aa-sub">累计决策 <strong>${esc(ov.total_decisions || 0)}</strong> 次</span>
          <span class="aa-sub">1R 合规 <strong>${ov.discipline_1r_rate_pct != null ? `${fmtNum(ov.discipline_1r_rate_pct, 1)}%` : '—'}</strong></span>
          <span class="aa-sub">违纪净值差 <strong class="aa-num ${diffCls}">${fmtYuanDiff(ov.total_equity_diff)}</strong></span>
        </div>
      </div>

      <div class="aa-tbl-wrap">
        <table class="aa-hw-tbl">
          <thead>
            <tr>
              <th>考核维度</th>
              <th class="num">规模 / 场次</th>
              <th class="num">收益率</th>
              <th class="num">胜率 / 优良率</th>
              <th class="num">最大回撤</th>
              <th class="num">核心亮点与风险</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>📡 实盘模拟</strong></td>
              <td class="num">${live.trade_count || 0} 笔成交 / ${live.pass_count || 0} 观望</td>
              <td class="num ${clsSign(live.return_pct, 'aa-up', 'aa-down')}"><strong>${live.return_pct != null ? pct(live.return_pct) : '—'}</strong></td>
              <td class="num">${live.win_rate_pct != null ? `${fmtNum(live.win_rate_pct, 1)}% (${live.win_trades}/${live.closed_trades})` : '待平仓'}</td>
              <td class="num">${live.max_drawdown_pct != null ? `${fmtNum(live.max_drawdown_pct, 2)}%` : '—'}</td>
              <td class="num">选股超额 ${live.avg_pick_alpha_pct != null ? pct(live.avg_pick_alpha_pct) : '—'} · 幻觉 ${live.hallucinated_count || 0}</td>
            </tr>
            <tr>
              <td><strong>🕰️ 全景模拟战役</strong></td>
              <td class="num">完赛 ${camp.finished_count || 0} 场${camp.active_count ? ' (+1进行中)' : ''}</td>
              <td class="num ${clsSign(camp.avg_return_pct, 'aa-up', 'aa-down')}"><strong>${camp.avg_return_pct != null ? `均 ${pct(camp.avg_return_pct)}` : '—'}</strong></td>
              <td class="num">${camp.win_rate_pct != null ? `${fmtNum(camp.win_rate_pct, 1)}%` : '—'}</td>
              <td class="num">${camp.avg_max_drawdown_pct != null ? `${fmtNum(camp.avg_max_drawdown_pct, 2)}%` : '—'}</td>
              <td class="num">最佳 ${camp.best_return_pct != null ? pct(camp.best_return_pct) : '—'} · 违纪 ${camp.total_violations || 0}</td>
            </tr>
            <tr>
              <td><strong>🥋 双盲道场快测</strong></td>
              <td class="num">已揭晓 ${dojo.revealed_count || 0}/${dojo.total_count || 0} 局</td>
              <td class="num ${clsSign(dojo.avg_return_pct, 'aa-up', 'aa-down')}"><strong>${dojo.avg_return_pct != null ? `均 ${pct(dojo.avg_return_pct)}` : '—'}</strong></td>
              <td class="num">${dojo.high_grade_rate_pct != null ? `优良 ${fmtNum(dojo.high_grade_rate_pct, 1)}%` : '—'}</td>
              <td class="num">—</td>
              <td class="num">平均得分 ${dojo.avg_score != null ? fmtNum(dojo.avg_score, 1) : '—'}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  `;
}

function renderDisciplineCard(disc, filterId) {
  const sum = disc?.summary || {};
  const allItems = Array.isArray(disc?.items) ? disc.items : [];
  const rows = filterDisciplineItems(allItems, filterId);
  const diffCls = clsSign(sum.total_equity_diff, 'aa-up', 'aa-down');

  const filterBtns = DISC_FILTERS.map((f) => (
    `<button type="button" class="aa-btn mini${filterId === f.id ? ' primary' : ''}" data-aa-act="set-disc-filter" data-aa-filter="${f.id}">${esc(f.label)}</button>`
  )).join('');

  const listHtml = rows.length
    ? rows.slice(0, 20).map((it) => {
        const dCls = clsSign(it.equity_diff, 'aa-up', 'aa-down');
        const catCls = it.category === 'force_override' || it.category === 'cond_cancel' ? 'is-paused' : (it.category === 'order_cancel' ? '' : 'is-pending');
        return `
          <div class="aa-audit-row">
            <div class="aa-hw-top">
              <div class="aa-form-row">
                <span class="aa-badge ${catCls}">${esc(it.category_label || '纪律偏离')}</span>
                <span class="aa-badge">${esc(it.scope || '实盘模拟')}</span>
                ${it.ts_code ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(it.ts_code)}" data-aa-kname="${esc(it.name)}" data-open-kline="${esc(it.ts_code)}" data-open-name="${esc(it.name)}">${esc(it.name || it.ts_code)} ${esc(it.ts_code)}</button>` : ''}
                <span class="aa-sub aa-mono">${esc((it.ts || '').slice(0, 16))}</span>
              </div>
              <div class="aa-form-row aa-num">
                <span class="aa-sub">净值差：</span>
                <strong class="${dCls}">${fmtYuanDiff(it.equity_diff)}</strong>
                ${it.ret_diff_pct != null ? `<span class="aa-sub">(${pct(it.ret_diff_pct)})</span>` : ''}
              </div>
            </div>
            <div class="aa-audit-cmp">
              <div><span class="aa-sub">事前立约：</span>${esc(it.planned_rule || '—')}</div>
              <div><span class="aa-sub">实际行为：</span>${esc(it.actual_action || '—')}</div>
            </div>
            <div class="aa-bubble">${esc(it.verdict || '')}</div>
          </div>
        `;
      }).join('')
    : '<div class="aa-empty">当前筛选下无改口、扛单或强闯红灯记录，宠物执行纪律干净。</div>';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <div class="aa-form-row">
          <h3 class="aa-card-t">⚖️ 单宠纪律审计（改口 / 扛单 / 强闯红灯复盘）</h3>
          <span class="aa-badge">${esc(sum.compliant_trades || 0)}/${esc(sum.total_planned_trades || 0)} 笔守纪</span>
        </div>
        <div class="aa-form-row">
          <span class="aa-sub">合计净值差：<strong class="aa-num ${diffCls}">${fmtYuanDiff(sum.total_equity_diff)}</strong></span>
        </div>
      </div>
      <div class="aa-bubble">${esc(sum.verdict || '暂无纪律异常。')}</div>
      <div class="aa-form-row">${filterBtns}</div>
      <div class="aa-list">${listHtml}</div>
    </section>
  `;
}

function renderStyleAndSentinelCard(styleMeta, sentinel) {
  const st = styleMeta || {};
  const sn = sentinel || {};
  const ap = sn.ap || { daily_budget: 8, used_today: 0, remaining: 8 };
  const recent = Array.isArray(sn.recent_hits) ? sn.recent_hits : [];
  const ageText = sn.age_sec != null ? `${sn.age_sec} 秒前` : '暂无心跳';
  const hitsHtml = recent.length
    ? recent.slice(0, 5).map((r) => `
        <div class="aa-row">
          <div class="aa-form-row">
            <span class="aa-badge is-pending">${esc(r.rule_label || '哨兵命中')}</span>
            <span>${esc(r.summary || '')}</span>
          </div>
          <span class="aa-sub aa-mono">${esc((r.ts || '').slice(5, 19))}</span>
        </div>
      `).join('')
    : '<div class="aa-sub">今日尚无哨兵命中唤醒记录。</div>';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🧬 性格流派规则 × 🛰️ 外置哨兵调度台</h3>
        <span class="aa-badge ${toneBadgeClass(sn.tone)}">${esc(sn.state_label || '未启动')}</span>
      </div>
      <div class="aa-style-grid">
        <div class="aa-stage">
          <div class="aa-stage-hd"><span>🧬 初始流派标签：${esc(st.label || '全能均衡')}</span><span class="aa-sub">数据全量开放 · 可随复盘演化</span></div>
          <div class="aa-sub">${esc(st.summary || '')}</div>
          <div class="aa-row"><span>数据接口</span><strong class="aa-sub">${esc(st.data_access_text || '全量行情、长周期日线（至多 500 根）、F10、筹码与逐笔无限制')}</strong></div>
          <div class="aa-row"><span>仓位参考</span><strong class="aa-sub aa-num">参考单票 ${esc(st.max_single_position_pct || 30)}% · 总仓 ${esc(st.max_total_position_pct || 85)}% · 1R 参考 ${esc(st.max_stop_loss_1r_pct || 8)}%（实盘硬红灯以 AMV 风控为准）</strong></div>
          <div class="aa-row"><span>盯盘策略</span><strong class="aa-sub">${esc(st.blocked_wake_text || '全部 6 类哨兵自由编排')} · 默认冷却 ${esc(st.default_cooldown_min || 10)} 分（可自定义）</strong></div>
        </div>
        <div class="aa-stage">
          <div class="aa-stage-hd"><span>🛰️ 外置哨兵心跳</span><span class="aa-sub aa-mono">${esc(ageText)}</span></div>
          <div class="aa-row"><span>运行状态 / 周期</span><strong class="aa-sub aa-num">${esc(sn.state_label || '—')} · 第 ${esc(sn.cycle_count || 0)} 轮</strong></div>
          <div class="aa-row"><span>AP 精力与命中</span><strong class="aa-sub aa-num">余 ${esc(ap.remaining)}/${esc(ap.daily_budget)} AP · 今日命中 ${esc(sn.hits_today || 0)} 次 · T+1 静音 ${esc(sn.t1_muted_today || 0)} 次</strong></div>
          <div class="aa-sub">启动命令（已内置五段脉冲与陪看网关）：<code class="aa-mono">${esc(sn.start_command || 'python -m tools.agent_arena serve --port 8819')}</code></div>
          <div class="aa-list">${hitsHtml}</div>
        </div>
      </div>
    </section>
  `;
}

export function renderPerformanceWorkspace(state, perfData, opts = {}) {
  if (!state?.seat) {
    return '<section class="aa-card"><div class="aa-empty">请先招募并选择一个宠物席位，再查看单宠战绩曲线与纪律审计。</div></section>';
  }
  const p = perfData || {};
  const benchMode = opts.benchMode || 'both';
  const discFilter = opts.discFilter || 'all';
  const hoverIdx = opts.hoverIdx ?? -1;
  return `
    <div class="aa-col">
      ${renderCurveCard(p.curve, p.discipline?.summary, benchMode, hoverIdx)}
      ${renderArchiveCard(p.archive)}
      ${renderDisciplineCard(p.discipline, discFilter)}
      ${renderStyleAndSentinelCard(p.style_meta || state.style_meta, p.sentinel || state.sentinel)}
    </div>
  `;
}
