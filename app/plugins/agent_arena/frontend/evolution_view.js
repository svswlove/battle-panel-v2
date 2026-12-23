// app/plugins/agent_arena/frontend/evolution_view.js · 管理台精简版「交易进化」视图（招式进度 + 对口/错配两列 + 3档气象基准超额 + 演变时间轴）
import { esc } from '../../../web/shared/format.js';

const REGIME_LABELS = Object.freeze({
  TAILWIND: '顺风进攻',
  CHOPPY: '震荡轮动',
  HEADWIND: '逆风防守',
});

const STATUS_BADGE = Object.freeze({
  ACTIVE: 'is-online',
  INCUBATING: 'is-pending',
  DRAFT: '',
  RETIRED: 'is-paused',
});

function fmtSigned(v, suffix = '') {
  if (v == null || Number.isNaN(Number(v))) return '—';
  const n = Number(v);
  return `${n > 0 ? '+' : ''}${n.toFixed(2)}${suffix}`;
}

function signCls(v) {
  if (v == null || Number.isNaN(Number(v)) || Number(v) === 0) return '';
  return Number(v) > 0 ? 'aa-up' : 'aa-down';
}

function renderRegimeAlphaStrip(alpha, todayRegime) {
  const byReg = alpha?.by_regime || {};
  const cols = ['TAILWIND', 'CHOPPY', 'HEADWIND'].map((key) => {
    const bk = byReg[key] || {};
    const isNow = todayRegime === key;
    const tag = bk.cash_drag
      ? '<span class="aa-badge is-paused">CASH_DRAG 踏空拖累</span>'
      : (bk.defensive_alpha ? '<span class="aa-badge is-online">防守超额</span>' : '');
    return `
      <div class="aa-evo-reg${isNow ? ' is-now' : ''}">
        <div class="aa-row">
          <strong>${esc(REGIME_LABELS[key] || key)}${isNow ? ' · 今日' : ''}</strong>
          <span class="aa-sub aa-num">${esc(bk.days || 0)} 日</span>
        </div>
        <div class="aa-row aa-num">
          <span class="aa-sub">席位 ${esc(fmtSigned(bk.seat_ret_pct, '%'))} / 全A ${esc(fmtSigned(bk.bench_ret_pct, '%'))}</span>
          <strong class="${signCls(bk.excess_pct)}">超额 ${esc(fmtSigned(bk.excess_pct, '%'))}</strong>
        </div>
        ${tag ? `<div class="aa-form-row">${tag}</div>` : ''}
      </div>
    `;
  }).join('');
  return `<div class="aa-evo-reg-grid">${cols}</div>`;
}

function renderPlaybookRow(pb) {
  const inB = pb.in_regime || {};
  const offB = pb.off_regime || {};
  const cnt = Number(inB.count || 0);
  const pctFill = Math.min(100, Math.round((cnt / 5) * 100));
  const regs = (pb.target_regimes || []).map((r) => REGIME_LABELS[r] || r).join(' / ') || '全气象';
  const stCls = STATUS_BADGE[pb.status] || '';
  const inStat = inB.mature
    ? `胜率 ${esc(inB.win_rate_pct ?? '—')}% · E(R) <strong class="${signCls(inB.expectancy_r)}">${esc(fmtSigned(inB.expectancy_r, 'R'))}</strong> · 均净收益 ${esc(fmtSigned(inB.avg_net_return_pct, '%'))}`
    : `样本积累中 (${esc(inB.progress || `${cnt}/5`)}) · 满 5 笔后解锁胜率/期望`;
  const offStat = offB.count > 0
    ? `${esc(offB.count)} 笔 · 均净收益 <strong class="${signCls(offB.avg_net_return_pct)}">${esc(fmtSigned(offB.avg_net_return_pct, '%'))}</strong> · 最差 ${esc(fmtSigned(offB.worst_r, 'R'))}`
    : '0 笔（严守气象边界）';
  return `
    <div class="aa-evo-pb">
      <div class="aa-hw-top">
        <div class="aa-form-row">
          <strong>${esc(pb.name || pb.playbook_id)}</strong>
          <span class="aa-sub aa-mono">${esc(pb.playbook_id)} · v${esc(pb.version || 1)}</span>
          <span class="aa-badge ${stCls}">${esc(pb.status || 'UNREGISTERED')}</span>
          ${pb.dormant_today ? '<span class="aa-badge">今日休眠待命</span>' : ''}
        </div>
        <span class="aa-sub">适用：${esc(regs)}</span>
      </div>
      <div class="aa-evo-bar" title="实盘对口完整回合进度 ${esc(inB.progress || `${cnt}/5`)}"><span style="width:${pctFill}%"></span></div>
      <div class="aa-evo-cmp">
        <div><span class="aa-sub">对口气象：</span>${inStat}</div>
        <div><span class="aa-sub">错配气象：</span>${offStat}</div>
      </div>
    </div>
  `;
}

function renderMicroBar(evo) {
  const micro = evo.micro_diagnostics || {};
  const causes = micro.excursion_causes || {};
  const unf = micro.unfilled_limit || {};
  const pl = micro.planned_vs_impulse || {};
  const pa = evo.pass_audit || {};
  const ag = evo.anti_gaming || {};
  return `
    <div class="aa-evo-micro">
      <span class="aa-badge">T+1追高锁死 ${esc(causes.t1_lock_trap || 0)}</span>
      <span class="aa-badge">1R洗出 ${esc(causes.stop_too_tight || 0)}</span>
      <span class="aa-badge">卖点偏弱 ${esc(causes.exit_weak || 0)}</span>
      <span class="aa-badge">CleanMove踏空 ${esc(pa.missed_edge_count || 0)} / 避险 ${esc(pa.good_pass_count || 0)}</span>
      <span class="aa-badge">限价失效买单 ${esc(unf.unfilled_limit_missed_rate_pct ?? 0)}%</span>
      <span class="aa-badge">计划单占比 ${esc(pl.planned_trade_ratio_pct ?? '—')}% · AP转化 ${esc(pl.ap_hit_conversion_pct ?? '—')}%</span>
      <span class="aa-badge">未标注率 ${esc(ag.untagged_rate_pct ?? 0)}%</span>
    </div>
  `;
}

function renderTimelineAndJournal(evo) {
  const logs = Array.isArray(evo.changelog_recent) ? evo.changelog_recent.slice().reverse().slice(0, 8) : [];
  const jRows = Array.isArray(evo.journal_recent) ? evo.journal_recent.slice().reverse().slice(0, 6) : [];
  const graded = Array.isArray(evo.graded_tomorrow_calls) ? evo.graded_tomorrow_calls : [];

  const logHtml = logs.length
    ? logs.map((x) => `
        <div class="aa-row">
          <div class="aa-form-row">
            <span class="aa-badge ${x.emergency_reset ? 'is-paused' : 'is-pending'}">${x.emergency_reset ? '紧急重置' : esc(x.target || '变更')}</span>
            <span>${esc(x.reason || x.source || '参数更新')}</span>
          </div>
          <span class="aa-sub aa-mono">${esc((x.ts || '').slice(5, 16))}</span>
        </div>
      `).join('')
    : '<div class="aa-sub">尚无招式或风控契约改版记录。</div>';

  const gradedHtml = graded.length
    ? graded.map((g) => `<div class="aa-row"><span><strong>${esc(g.symbol)}</strong> [${esc(g.planned_action)}] → ${esc(g.verdict_cn || g.verdict)}</span><span class="aa-sub">${esc(g.detail || '')}</span></div>`).join('')
    : '';

  const jHtml = jRows.length
    ? jRows.map((j) => `<div class="aa-evo-jrow"><span class="aa-sub aa-mono">${esc(j.trade_date || '')}</span> ${esc(j.note || '（无正文）')}</div>`).join('')
    : '<div class="aa-sub">私有小本本尚无记录。</div>';

  return `
    <div class="aa-evo-bottom">
      <div class="aa-stage">
        <div class="aa-stage-hd"><span>🧬 策略演变时间轴</span><span class="aa-sub">系统自动记录 diff</span></div>
        <div class="aa-list">${logHtml}</div>
      </div>
      <details class="aa-evo-fold">
        <summary>📓 查看前次预判判卷与私有小本本（${esc(jRows.length)} 条）</summary>
        ${gradedHtml ? `<div class="aa-list">${gradedHtml}</div>` : ''}
        <div class="aa-list">${jHtml}</div>
      </details>
    </div>
  `;
}

export function renderEvolutionCard(evoData) {
  if (!evoData || !evoData.ok) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd"><h3 class="aa-card-t">🧬 交易系统进化（招式进度 · 同气象基准超额 · 演变轴）</h3></div>
        <div class="aa-empty">进化体检数据加载中或暂无实盘回合记录。</div>
      </section>
    `;
  }
  const pbs = Array.isArray(evoData.playbooks) ? evoData.playbooks : [];
  const pbHtml = pbs.length
    ? pbs.map(renderPlaybookRow).join('')
    : '<div class="aa-empty">该伙伴尚未创建正式招式（可通过 manage_playbooks 建立 1~2 条招式并在对口气象下累计 5 笔实盘完整回合晋级）。</div>';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <div class="aa-form-row">
          <h3 class="aa-card-t">🧬 交易系统进化（招式进度 · 对口/错配对照 · 演变轴）</h3>
          <span class="aa-badge is-pending">今日气象：${esc(REGIME_LABELS[evoData.today_macro_regime] || evoData.today_macro_regime || '—')}</span>
        </div>
        <span class="aa-sub aa-num">完整回合 ${esc(evoData.episode_count || 0)} 笔 · 近 ${esc(evoData.window_days || 20)} 日</span>
      </div>
      ${renderRegimeAlphaStrip(evoData.regime_benchmark_alpha, evoData.today_macro_regime)}
      ${renderMicroBar(evoData)}
      <div class="aa-list">${pbHtml}</div>
      ${renderTimelineAndJournal(evoData)}
    </section>
  `;
}
