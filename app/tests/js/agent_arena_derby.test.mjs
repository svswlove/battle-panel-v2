// app/tests/js/agent_arena_derby.test.mjs · S3 首期多宠净值赛马跑道、同票交火警报与观战多宠视角秒切单测
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  bindDerbyChartTheme,
  computeDerbyChartModel,
  drawDerbyChart,
  formatDerbyHoverSummary,
  hitTestDerbyX,
  seatSwatchClass,
} from '../../plugins/agent_arena/frontend/derby_chart.js';
import {
  filterCrossfireItems,
  renderDerbyWorkspace,
} from '../../plugins/agent_arena/frontend/derby_view.js';
import { renderCampaignLaunchModal, renderCampaignTabs } from '../../plugins/agent_arena/frontend/campaign_view.js';
import { buildSpectateDockHtml } from '../../plugins/agent_arena/frontend/spectate_overlay_view.js';

const SAMPLE_TRACK = {
  available: true,
  dates: ['20261210', '20261214', '20261217'],
  labels: ['2026-12-10', '2026-12-14', '2026-12-17'],
  sh_returns: [0.0, 1.0, 2.0],
  alla_returns: [0.0, 2.0, 4.0],
  sh_latest_pct: 2.0,
  alla_latest_pct: 4.0,
  series: [
    { slot_idx: 0, agent_id: 'alpha_cat', name: '猛虎猫', returns: [0.0, 3.5, 8.0], latest_return_pct: 8.0 },
    { slot_idx: 1, agent_id: 'beta_turtle', name: '玄武龟', returns: [0.0, 0.0, 1.0], latest_return_pct: 1.0 },
  ],
};

test('computeDerbyChartModel, hitTestDerbyX and formatDerbyHoverSummary rank multi-pet track accurately', () => {
  assert.equal(seatSwatchClass(0), 'is-s0');
  assert.equal(seatSwatchClass(9), 'is-s1');

  const model = computeDerbyChartModel(SAMPLE_TRACK, 'both', { width: 680, height: 240 });
  assert.equal(model.xCoords.length, 3);
  assert.equal(model.petSeries.length, 2);
  assert.equal(model.benchSeries.length, 2);

  const hit = hitTestDerbyX(model, model.xCoords[2] - 3);
  assert.equal(hit, 2);

  const hover = formatDerbyHoverSummary(SAMPLE_TRACK, 2);
  assert.match(hover, /2026-12-17/);
  assert.match(hover, /🥇猛虎猫 \+8\.00%/);
  assert.match(hover, /🥈玄武龟 \+1\.00%/);
  assert.match(hover, /🐇上证 \+2\.00%/);
});

test('drawDerbyChart renders multi-pet lines with semantic CSS tokens and cleans up theme listener', () => {
  const prevDoc = globalThis.document;
  const prevWin = globalThis.window;
  const prevGcs = globalThis.getComputedStyle;
  const listeners = new Map();
  globalThis.document = {
    documentElement: { getAttribute: () => 'dark' },
    addEventListener: (ev, fn) => listeners.set(ev, fn),
    removeEventListener: (ev, fn) => { if (listeners.get(ev) === fn) listeners.delete(ev); },
  };
  globalThis.window = { devicePixelRatio: 1 };
  globalThis.getComputedStyle = () => ({ getPropertyValue: (k) => (k === '--up' ? 'rgb(255, 100, 100)' : 'rgb(120, 180, 255)') });

  try {
    let strokes = 0;
    const fakeCtx = {
      save() {}, restore() {}, scale() {}, clearRect() {}, setLineDash() {},
      beginPath() {}, moveTo() {}, lineTo() {}, stroke() { strokes += 1; },
      fill() {}, arc() {}, fillText() {},
    };
    const fakeCanvas = { clientWidth: 680, clientHeight: 240, getContext: () => fakeCtx };
    const model = drawDerbyChart(fakeCanvas, SAMPLE_TRACK, { benchMode: 'both', hoverIdx: 1 });
    assert.ok(model && model.petSeries.length === 2);
    assert.ok(strokes >= 6);

    let fired = 0;
    const off = bindDerbyChartTheme(() => { fired += 1; });
    assert.ok(listeners.has('panel:theme-change'));
    listeners.get('panel:theme-change')({ detail: { id: 'eyecare' } });
    assert.equal(fired, 1);
    off();
    assert.equal(listeners.has('panel:theme-change'), false);
  } finally {
    globalThis.document = prevDoc;
    globalThis.window = prevWin;
    globalThis.getComputedStyle = prevGcs;
  }
});

test('renderCampaignTabs, renderDerbyWorkspace, unified renderCampaignLaunchModal and spectate peer switcher output clean Chinese UI', () => {
  const state = {
    seat: { agent_id: 'alpha_cat', name: '猛虎猫', status: 'ONLINE' },
    seats: [
      { agent_id: 'alpha_cat', name: '猛虎猫', status: 'ONLINE' },
      { agent_id: 'beta_turtle', name: '玄武龟', status: 'ONLINE' },
    ],
    derby_brief: { seat_count: 2, active_replay_seats: 2, crossfire_count: 2 },
  };
  const tabsHtml = renderCampaignTabs(state, 'derby');
  assert.match(tabsHtml, /多宠同台竞技/);
  assert.match(tabsHtml, /2宠 · 交火 2/);

  const derby = {
    scope: 'live',
    seat_count: 2,
    selected_window: '',
    campaign_windows: [],
    track: SAMPLE_TRACK,
    diversity: { status: 'diverse', tone: 'up', summary: '风格错位清晰：进攻端「猛虎猫」（单票≤45%）vs 稳健端「玄武龟」（单票≤20%）' },
    leaderboard: [
      { rank: 1, slot_idx: 0, agent_id: 'alpha_cat', name: '猛虎猫', status: 'ONLINE', mood_emoji: '🔥', participating: true, equity: 108000, return_pct: 8.0, excess_vs_sh_pct: 6.0, max_drawdown_pct: 1.2, win_rate_pct: 100.0, trade_count: 2, discipline_1r_rate_pct: 100.0, risk_contract: { declared: true, source_label: '自报契约', style_label: '短线游资', max_single_pct: 45, max_total_pct: 95, max_1r_pct: 7 }, active_replay: { replay_uid: 'tm_1', day_index: 2, campaign_days: 5 } },
      { rank: 2, slot_idx: 1, agent_id: 'beta_turtle', name: '玄武龟', status: 'SLEEPING', mood_emoji: '🧘', participating: true, equity: 101000, return_pct: 1.0, excess_vs_sh_pct: -1.0, max_drawdown_pct: 0.5, win_rate_pct: 50.0, trade_count: 2, discipline_1r_rate_pct: 100.0, risk_contract: { declared: false, source_label: '流派初设', style_label: '价值波段', max_single_pct: 35, max_total_pct: 90, max_1r_pct: 12 }, active_replay: { replay_uid: 'tm_2', day_index: 2, campaign_days: 5 } },
    ],
    crossfire: {
      summary: { total: 2, head_on: 1, reject_slap: 1, co_hold: 0, sentinel_clash: 0 },
      items: [
        { id: 'cf1', category: 'head_on', icon: '⚔️', category_label: '反手对狙 · 物理接盘', trade_date: '2026-12-10', ts_code: '600519.SH', stock_name: '贵州茅台', tone: 'up', verdict_badge: '买方胜 (+10.00%)', verdict: '买方接盘吃肉', sides: [{ role: '买入接棒', role_tone: 'up', agent_name: '猛虎猫', price: 100, reason: '放量企稳' }, { role: '卖出砸盘', role_tone: 'down', agent_name: '玄武龟', price: 100, reason: '触及目标止盈' }] },
        { id: 'cf2', category: 'reject_slap', icon: '🎯', category_label: '弃子打脸 · 审美分歧', trade_date: '2026-12-14', ts_code: '300308.SZ', stock_name: '中际旭创', tone: 'up', verdict_badge: '买方打脸 (+10.00%)', verdict: '实力打脸淘汰方', sides: [{ role: '重拳买入', role_tone: 'up', agent_name: '猛虎猫', price: 400, reason: '主线龙头' }, { role: '盖章淘汰', role_tone: 'warn', agent_name: '玄武龟', price: null, reason: '怕追高' }] },
      ],
    },
  };

  assert.equal(filterCrossfireItems(derby.crossfire.items, 'head_on').length, 1);
  const html = renderDerbyWorkspace(state, derby, { benchMode: 'both', cfFilter: 'all', spectateUid: 'tm_1' });
  assert.match(html, /多宠净值赛马跑道/);
  assert.match(html, /赛马龙虎榜与自报风控契约分野/);
  assert.match(html, /同票交火警报台/);
  assert.match(html, /自报契约 · 短线游资/);
  assert.match(html, /反手对狙 · 物理接盘/);
  assert.match(html, /弃子打脸 · 审美分歧/);

  const visible = html.replace(/<[^>]+>/g, ' ');
  assert.equal(visible.includes('head_on'), false);
  assert.equal(visible.includes('reject_slap'), false);
  assert.equal(visible.includes('ONLINE'), false);

  const modalHtml = renderCampaignLaunchModal(
    {
      kind: 'campaign-launch',
      presets: [{ id: 'ff_ice', title: '冰点反核', start_date: '20261120', campaign_days: 5, tier_label: '满血20日' }],
      selectedAgentIds: ['alpha_cat', 'beta_turtle'],
    },
    {
      seat: { agent_id: 'alpha_cat', name: '猛虎猫', status: 'ONLINE' },
      seats: [
        { agent_id: 'alpha_cat', name: '猛虎猫', status: 'ONLINE', bound_session: { state: 'BOUND', session_id: 's1' } },
        { agent_id: 'beta_turtle', name: '玄武龟', status: 'ONLINE', bound_session: { state: 'LOST', session_id: 's2' } },
      ],
    },
  );
  assert.match(modalHtml, /勾选参战伙伴/);
  assert.match(modalHtml, /原会话自动唤醒/);
  assert.match(modalHtml, /会话待接续（生成复制词）/);
  assert.match(modalHtml, /min="2"/);

  const dockHtml = buildSpectateDockHtml({
    agentId: 'alpha_cat',
    agentName: '猛虎猫',
    replayUid: 'tm_1',
    simSession: { as_of_date: '20251121', as_of_time: '10:30:00', day_index: 2, campaign_days: 5, equity: 109000, return_pct: 9.0, positions: [] },
    control: { paused: false, pace: 'normal' },
    peerReplays: [
      { agent_id: 'alpha_cat', name: '猛虎猫', replay_uid: 'tm_1', return_pct: 9.0 },
      { agent_id: 'beta_turtle', name: '玄武龟', replay_uid: 'tm_2', return_pct: -2.0 },
    ],
  });
  assert.match(dockHtml, /点击秒切全景视角跟随/);
  assert.match(dockHtml, /data-sp-switch-agent="beta_turtle"/);
});
