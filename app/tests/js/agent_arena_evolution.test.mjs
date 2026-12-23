import test from 'node:test';
import assert from 'node:assert/strict';

import { resolveCompanionMenuParts } from '../../plugins/agent_arena/frontend/companion_frames.js';
import { renderEvolutionCard } from '../../plugins/agent_arena/frontend/evolution_view.js';

test('companion debrief card renders headline, version badge, and native details fold', () => {
  const parts = resolveCompanionMenuParts(
    { skinId: 'whale' },
    { agent_id: 'xiaoqiao', name: '小乔', status: 'ONLINE', ap: { remaining: 8, daily_budget: 8 } },
    {
      debrief: {
        kind: 'nightly_review',
        kind_label: '晚间简报',
        trade_date: '20261224',
        headline: '忍住没追高，明看放量确认',
        summary: '今天按兵不动\n明看 600256 承接',
        details: '8.11 放量确认，跌破 7.85 证伪放弃',
        playbook_version: 2,
        focus_stocks: ['600256.SH 广汇能源'],
      },
    },
    { state: 'SNIPER_WATCH', emoji: '🔭', label: '盘中蹲草中', badgeCls: 'is-online' },
  );
  assert.match(parts.debriefHtml, /忍住没追高，明看放量确认/);
  assert.match(parts.debriefHtml, /🧬 v2/);
  assert.match(parts.debriefHtml, /<details class="aa-cp-deb-fold">/);
  assert.match(parts.debriefHtml, /8\.11 放量确认/);
});

test('evolution_view renders playbook progress, regime alpha cash drag, and timeline', () => {
  const html = renderEvolutionCard({
    ok: true,
    today_macro_regime: 'TAILWIND',
    episode_count: 3,
    window_days: 20,
    regime_benchmark_alpha: {
      by_regime: {
        TAILWIND: { days: 5, seat_ret_pct: 0.0, bench_ret_pct: 3.2, excess_pct: -3.2, cash_drag: true },
        CHOPPY: { days: 8, seat_ret_pct: 1.0, bench_ret_pct: 0.5, excess_pct: 0.5 },
        HEADWIND: { days: 7, seat_ret_pct: 0.0, bench_ret_pct: -4.1, excess_pct: 4.1, defensive_alpha: true },
      },
    },
    playbooks: [{
      playbook_id: 'P1_ice',
      name: '冰点反核',
      status: 'INCUBATING',
      version: 2,
      target_regimes: ['HEADWIND'],
      dormant_today: true,
      in_regime: { count: 3, mature: false, progress: '3/5', win_rate_pct: null, expectancy_r: null },
      off_regime: { count: 1, avg_net_return_pct: -2.1, worst_r: -1.0 },
    }],
    micro_diagnostics: {
      excursion_causes: { t1_lock_trap: 1, stop_too_tight: 1, exit_weak: 0 },
      unfilled_limit: { unfilled_limit_missed_rate_pct: 25.0 },
      planned_vs_impulse: { planned_trade_ratio_pct: 80.0, ap_hit_conversion_pct: 50.0 },
    },
    pass_audit: { missed_edge_count: 1, good_pass_count: 3 },
    anti_gaming: { untagged_rate_pct: 0.0 },
    changelog_recent: [{ target: 'playbook:P1_ice', reason: '修复止损公式', emergency_reset: true, ts: '2026-12-24 21:05:00' }],
    journal_recent: [{ trade_date: '20261224', note: '忍住没追高，执行合格' }],
    graded_tomorrow_calls: [{ symbol: '600256.SH', planned_action: 'BUY', verdict: 'TRIGGERED_BUT_HESITATED', verdict_cn: '临阵退缩', detail: '未报单' }],
  });
  assert.match(html, /CASH_DRAG 踏空拖累/);
  assert.match(html, /今日休眠待命/);
  assert.match(html, /样本积累中 \(3\/5\)/);
  assert.match(html, /紧急重置/);
  assert.match(html, /T\+1追高锁死 1/);
  assert.match(html, /<details class="aa-evo-fold">/);
});
