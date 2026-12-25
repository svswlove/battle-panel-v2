import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { renderInviteHandshakeModal, renderPendingInvitesBar } from '../frontend/invite_handshake.js';
import { renderCampaignDetailWorkspace } from '../frontend/campaign_detail_view.js';
import { buildCompareEquityTrack, buildUnifiedClashStream, formatCompareEquityHoverText } from '../frontend/campaign_compare_view.js';
import { drawCampaignCompareEquityChart } from '../frontend/campaign_replay_chart.js';
import { handleReplayAction, openCampaignDetail } from '../frontend/campaign_replay_player.js';
import { CSS } from '../frontend/css.js';

test('invite handshake modal renders all 4 states and novice onboarding shortcut cleanly', () => {
  const waitingHtml = renderInviteHandshakeModal({
    kind: 'invite-handshake', mode: 'invite', stage: 'waiting', copied: false,
    invite: { invite_id: 'inv_1', agent_id: 'fox', name: '灵狐', ttl_remaining_sec: 1200 },
    text: 'INVITE_BODY', startedMs: Date.now() - 5000, nowMs: Date.now(),
  });
  assert.match(waitingHtml, /待复制提示词/);
  assert.match(waitingHtml, /完成首次报到后才会正式增加席位/);
  assert.match(waitingHtml, /取消邀请/);

  const bootHtml = renderInviteHandshakeModal({
    kind: 'invite-handshake', mode: 'invite', stage: 'bootstrapped', copied: true,
    invite: { invite_id: 'inv_1', agent_id: 'fox', name: '灵狐', ttl_remaining_sec: 900 },
    text: 'INVITE_BODY', startedMs: Date.now() - 12000, nowMs: Date.now(),
  });
  assert.match(bootHtml, /已拉取 Skill 装备包/);
  assert.match(bootHtml, /已复制提示词/);

  const connHtml = renderInviteHandshakeModal({
    kind: 'invite-handshake', mode: 'invite', stage: 'connected', copied: true,
    invite: { invite_id: 'inv_1', agent_id: 'fox', name: '灵狐', onboard_prompt: 'onboard start' },
    connectedSeat: {
      agent_id: 'fox', name: '灵狐', theme_color: 'cyan', sim_uid: 'arena_fox',
      onboarding: { mode: 'novice', graduated: false, completed_stages: [], badge: '🌱 零交易经验引导' },
    },
    startedMs: Date.now() - 20000, nowMs: Date.now(),
  });
  assert.match(connHtml, /首次握手成功/);
  assert.match(connHtml, /复制新手关卡指令/);
  assert.match(connHtml, /进入伙伴主页/);

  const expHtml = renderInviteHandshakeModal({
    kind: 'invite-handshake', mode: 'invite', stage: 'expired', copied: true,
    invite: { invite_id: 'inv_1', agent_id: 'fox', name: '灵狐', ttl_remaining_sec: 0 },
    text: 'OLD', startedMs: Date.now() - 1900000, nowMs: Date.now(),
  });
  assert.match(expHtml, /已过期/);
  assert.match(expHtml, /换新码/);

  const barHtml = renderPendingInvitesBar({
    pending_invites: [{ invite_id: 'inv_1', agent_id: 'fox', name: '灵狐', is_active: true, stage: 'waiting', ttl_remaining_sec: 600 }],
  });
  assert.match(barHtml, /待连接邀请（未占正式席位）/);
});

test('campaign detail workspace renders full report, local replay bar, pet_strength growth, and legacy degrade', () => {
  const fullHtml = renderCampaignDetailWorkspace({
    loading: false,
    cursorIdx: 0,
    playing: false,
    speed: 2,
    selectedCode: '000938.SZ',
    filterCat: 'all',
    filterCode: 'all',
    ledgerTab: 'timeline',
    benchMode: 'sh',
    detail: {
      agent_id: 'xiaoqiao', agent_name: '狙击游资猫', replay_uid: 'tm_1',
      summary: {
        name: '紫光五日战', blind_mode: false, status_label: '已结束',
        start_date: '2026-11-27', end_date: '2026-12-03', days_completed: 5, campaign_days: 5,
        initial_cash: 500000, final_equity: 506000, return_pct: 1.2, max_drawdown_pct: 0.5,
        win_rate_pct: 100, profit_factor: 3.0, profit_factor_capped: true,
        gross_profit: 6000, gross_loss: 0, fill_count: 2, buy_count: 1, sell_count: 1,
        roundtrip_count: 1, win_trades: 1, loss_trades: 0, pass_count: 1, cancel_count: 1,
        stop_loss_1r: { planned_buys: 1, with_1r_count: 1, discipline_1r_rate_pct: 100, cond_stop_triggered: 0 },
      },
      pet_growth: {
        xp_awarded: 60, is_squad: true,
        current_xp_level: { level: 3, title: '盘感新星', xp: 340, next_level_xp: 600, progress_pct: 13.3 },
        campaign_strength: { overall_score: 72.5, tags: ['均衡成长'] },
        dimension_deltas: [{ key: 'offense', label: '进攻', campaign_score: 68, career_score: 55, delta: 13 }],
      },
      equity_curve: [{ date: '20261127', time: '10:15', label: '11-27 10:15', equity: 500000, return_pct: 0, drawdown_pct: 0 }],
      stocks: [{ ts_code: '000938.SZ', name: '紫光股份', trade_count: 2, realized_pnl: 6000, markers: [], stop_levels: [21.45] }],
      kline_by_code: {},
      trades: [{ idx: 0, at: '2026-11-27 10:15', category: 'buy', is_trade: true, tone: 'up', kind: '买入成交', ts_code: '000938.SZ', stock_name: '紫光股份', price: 22.14, qty: 100, stop_loss_1r: 21.45, thesis: '主线龙头突破' }],
      timeline: [{ idx: 0, at: '2026-11-27 10:15', category: 'buy', is_trade: true, tone: 'up', kind: '买入成交', ts_code: '000938.SZ', stock_name: '紫光股份', price: 22.14, qty: 100, detail: '买入成交 100股', thought: '承接很强', return_pct: 0, positions_snapshot: [{ ts_code: '000938.SZ', name: '紫光股份', qty: 100, avg_cost: 22.14 }] }],
      data_completeness: { level: 'full', notice: '' },
    },
  });
  assert.match(fullHtml, /纯本地回放 · 0 Token/);
  assert.match(fullHtml, /\+60 XP/);
  assert.match(fullHtml, /盈亏比 \(PF\)/);
  assert.match(fullHtml, /上一笔买卖/);
  assert.match(fullHtml, /承接很强/);

  const degradeHtml = renderCampaignDetailWorkspace({
    loading: false, cursorIdx: -1, detail: {
      agent_id: 'xiaoqiao', agent_name: '狙击游资猫', replay_uid: 'tm_old',
      summary: { name: '早期旧局', return_pct: -0.4, final_equity: 498000, initial_cash: 500000, stop_loss_1r: {} },
      equity_curve: [], stocks: [], kline_by_code: {}, trades: [], timeline: [],
      data_completeness: { level: 'summary_only', notice: '该局为早期历史记录，未落盘完整逐笔与事件轨迹' },
    },
  });
  assert.match(degradeHtml, /该局为早期历史记录/);
  assert.doesNotMatch(CSS, /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/);
});

const FRONTEND_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'frontend');
const readFront = (name) => fs.readFileSync(path.join(FRONTEND_DIR, name), 'utf8');

test('resume pending invite only reads progress via GET and bootstrapped skin keeps token', () => {
  const hsSrc = readFront('invite_handshake.js');
  const start = hsSrc.indexOf("act === 'resume-pending-invite'");
  const end = hsSrc.indexOf("act === 'copy-onboard-cmd'");
  assert.ok(start > 0 && end > start);
  const seg = hsSrc.slice(start, end);
  // 点击「查看连接进度」只发 GET /invites/{id}，绝不调 POST /refresh 轮换 token
  assert.match(seg, /api\.get\(/);
  assert.doesNotMatch(seg, /api\.post\(/);
  assert.doesNotMatch(seg, /\/refresh/);
  // 仅显式「换新码」按钮才走 POST /refresh
  assert.match(hsSrc, /act === 'invite-refresh'[\s\S]{0,80}refreshInviteModal/);

  const paSrc = readFront('pixel_avatar.js');
  // BOOTSTRAPPED 改皮肤：按后端 token_rotated=false 保留原邀请词与已装机阶段，不重置 copied
  assert.match(paSrc, /token_rotated === false/);
  const keptIdx = paSrc.indexOf('const keptStage = res.token_rotated === false');
  assert.ok(keptIdx > 0);
  const keptSeg = paSrc.slice(keptIdx, paSrc.indexOf('host._modal.text = res.invite_prompt', keptIdx));
  assert.match(keptSeg, /host\._modal\.stage = 'bootstrapped'/);
  assert.doesNotMatch(keptSeg, /copied/);
});

function makeMockSiblingDetails() {
  const siblingsForCat = [
    {
      agent_id: 'cat_a', agent_name: '游资猫', chibi_skin: 'claude', theme_color: 'coral', theme_color_var: '--up',
      slot_idx: 0, avatar: null, replay_uid: 'uid_cat', is_current: true, status: 'FINISHED', status_label: '已结束',
      return_pct: 2.4, final_equity: 512000, initial_cash: 500000, max_drawdown_pct: 0.6,
      win_rate_pct: 100, profit_factor: 3.0, profit_factor_capped: true, discipline_1r_rate_pct: 100,
      trade_count: 2, pass_count: 1, violation_count: 0,
      equity_curve: [
        { date: '20261127', time: '09:30', sort_key: '20261127 09:30:00', label: '11-27 09:30', equity: 500000, return_pct: 0, sh_ret_pct: 0 },
        { date: '20261127', time: '10:15', sort_key: '20261127 10:15:00', label: '11-27 10:15', equity: 503000, return_pct: 0.6, sh_ret_pct: 0.2 },
        { date: '20261130', time: '15:00', sort_key: '20261130 15:00:00', label: '11-30 15:00', equity: 512000, return_pct: 2.4, sh_ret_pct: 0.5 },
      ],
    },
    {
      agent_id: 'fox_b', agent_name: '量化狐', chibi_skin: 'glm', theme_color: 'cyan', theme_color_var: '--cyan-300',
      slot_idx: 1, avatar: null, replay_uid: 'uid_fox', is_current: false, status: 'FINISHED', status_label: '已结束',
      return_pct: -0.8, final_equity: 496000, initial_cash: 500000, max_drawdown_pct: 1.4,
      win_rate_pct: 0, profit_factor: 0, profit_factor_capped: false, discipline_1r_rate_pct: 100,
      trade_count: 2, pass_count: 2, violation_count: 1,
      equity_curve: [
        { date: '20261127', time: '09:30', sort_key: '20261127 09:30:00', label: '11-27 09:30', equity: 500000, return_pct: 0, sh_ret_pct: 0 },
        { date: '20261127', time: '13:30', sort_key: '20261127 13:30:00', label: '11-27 13:30', equity: 498000, return_pct: -0.4, sh_ret_pct: 0.1 },
        { date: '20261130', time: '15:00', sort_key: '20261130 15:00:00', label: '11-30 15:00', equity: 496000, return_pct: -0.8, sh_ret_pct: 0.5 },
      ],
    },
  ];
  const siblingsForFox = siblingsForCat.map((s) => ({ ...s, is_current: s.agent_id === 'fox_b' }));

  const catDetail = {
    agent_id: 'cat_a', agent_name: '游资猫', replay_uid: 'uid_cat',
    summary: { name: '紫光五日同台赛', blind_mode: false, status_label: '已结束', start_date: '2026-11-27', end_date: '2026-11-30', days_completed: 2, campaign_days: 5, initial_cash: 500000, final_equity: 512000, return_pct: 2.4, stop_loss_1r: {} },
    siblings: siblingsForCat,
    equity_curve: siblingsForCat[0].equity_curve,
    stocks: [
      { ts_code: '600519.SH', name: '贵州茅台', trade_count: 2, realized_pnl: 2000, markers: [], stop_levels: [] },
      { ts_code: '000938.SZ', name: '紫光股份', trade_count: 1, realized_pnl: 10000, markers: [], stop_levels: [] },
    ],
    kline_by_code: {},
    trades: [],
    timeline: [
      { idx: 0, trade_date: '20261127', sim_time: '10:15:00', sort_key: '20261127 10:15:00', at: '2026-11-27 10:15', category: 'buy', is_trade: true, tone: 'up', kind: '买入成交', ts_code: '000938.SZ', stock_name: '紫光股份', price: 22.14, qty: 1000, detail: '买入紫光', thought: '早盘龙头点火先上车', return_pct: 0.6 },
      { idx: 1, trade_date: '20261130', sim_time: '14:20:00', sort_key: '20261130 14:20:00', at: '2026-11-30 14:20', category: 'milestone', is_trade: false, tone: 'accent', kind: '收盘揭晓', ts_code: '', stock_name: '', detail: '锁盈收官', thought: '五日任务圆满完成', return_pct: 2.4 },
    ],
    data_completeness: { level: 'full', notice: '' },
  };

  const foxDetail = {
    agent_id: 'fox_b', agent_name: '量化狐', replay_uid: 'uid_fox',
    summary: { name: '紫光五日同台赛', blind_mode: false, status_label: '已结束', start_date: '2026-11-27', end_date: '2026-11-30', days_completed: 2, campaign_days: 5, initial_cash: 500000, final_equity: 496000, return_pct: -0.8, stop_loss_1r: {} },
    siblings: siblingsForFox,
    equity_curve: siblingsForFox[1].equity_curve,
    stocks: [
      { ts_code: '300750.SZ', name: '宁德时代', trade_count: 2, realized_pnl: -1000, markers: [], stop_levels: [] },
      { ts_code: '000938.SZ', name: '紫光股份', trade_count: 1, realized_pnl: -3000, markers: [], stop_levels: [] },
    ],
    kline_by_code: {},
    trades: [],
    timeline: [
      { idx: 0, trade_date: '20261127', sim_time: '09:45:00', sort_key: '20261127 09:45:00', at: '2026-11-27 09:45', category: 'reject', is_trade: false, tone: 'warn', kind: '淘汰备选', ts_code: '600519.SH', stock_name: '贵州茅台', detail: '弹性不足放弃', thought: '' },
      { idx: 1, trade_date: '20261127', sim_time: '10:30:00', sort_key: '20261127 10:30:00', at: '2026-11-27 10:30', category: 'stop_loss', is_trade: false, tone: 'warn', kind: '挂保护条件单', ts_code: '000938.SZ', stock_name: '紫光股份', price: 21.5, qty: 1000, detail: '挂1R保护单', thought: '严格控回撤' },
      { idx: 2, trade_date: '20261127', sim_time: '13:30:00', sort_key: '20261127 13:30:00', at: '2026-11-27 13:30', category: 'sell', is_trade: true, tone: 'down', kind: '卖出成交', ts_code: '000938.SZ', stock_name: '紫光股份', price: 21.48, qty: 1000, realized_pnl: -3000, realized_pnl_pct: -2.98, detail: '破位止损出局', thought: '触发1R不恋战', return_pct: -0.4 },
    ],
    data_completeness: { level: 'full', notice: '' },
  };

  return { catDetail, foxDetail };
}

const btnAttr = (map) => ({ getAttribute: (k) => (map[k] !== undefined ? String(map[k]) : null) });

test('sibling capsule bar hot-switches with 0-latency memory cache and preserves co-traded selectedCode', async () => {
  const { catDetail, foxDetail } = makeMockSiblingDetails();
  const apiHits = [];
  let renderedHtml = '';
  const card = {
    _activeId: 'cat_a',
    _tab: 'campaign',
    _unmounted: false,
    _ctx: {
      api: {
        async get(url) {
          apiHits.push(url);
          if (url.includes('/cat_a/')) return catDetail;
          if (url.includes('/fox_b/')) return foxDetail;
          throw new Error(`unexpected ${url}`);
        },
      },
    },
    _render() {
      renderedHtml = renderCampaignDetailWorkspace(this._campReplay);
    },
  };

  await openCampaignDetail(card, 'cat_a', 'uid_cat');
  assert.equal(apiHits.length, 1);
  // 顶栏已升级为同场伙伴胶囊条 + 单宠细看/横向对比模式开关
  assert.match(renderedHtml, /aa-sib-pill/);
  assert.match(renderedHtml, /游资猫/);
  assert.match(renderedHtml, /量化狐/);
  assert.match(renderedHtml, /⚔️ 横向对比/);

  // 主人在游资猫视角下切到两只猫都交易过的「000938.SZ」（非量化狐首只票 300750.SZ）
  card._campReplay.selectedCode = '000938.SZ';

  // 点击量化狐胶囊：热加载 fox_b（自动附带 include_siblings=0 避免 O(N^2) 重复扫描），且自动保留共同交易标的 000938.SZ
  await handleReplayAction(card, 'rep-switch-sibling', btnAttr({ 'data-aa-agent': 'fox_b', 'data-aa-replay-uid': 'uid_fox' }));
  assert.equal(apiHits.length, 2);
  assert.match(apiHits[1], /include_siblings=0/);
  assert.equal(card._campReplay.agentId, 'fox_b');
  assert.equal(card._campReplay.selectedCode, '000938.SZ');

  // 二次切回游资猫：命中客户端内存缓存 detailCache，0 新增网络请求！
  await handleReplayAction(card, 'rep-switch-sibling', btnAttr({ 'data-aa-agent': 'cat_a', 'data-aa-replay-uid': 'uid_cat' }));
  assert.equal(apiHits.length, 2);
  assert.equal(card._campReplay.agentId, 'cat_a');
  assert.equal(card._campReplay.selectedCode, '000938.SZ');

  // 若切换前选中的是量化狐未交易过的 600519.SH，则切到量化狐时回退至其自身首只交易股 300750.SZ
  card._campReplay.selectedCode = '600519.SH';
  await handleReplayAction(card, 'rep-switch-sibling', btnAttr({ 'data-aa-agent': 'fox_b', 'data-aa-replay-uid': 'uid_fox' }));
  assert.equal(apiHits.length, 2);
  assert.equal(card._campReplay.selectedCode, '300750.SZ');
});

test('side-by-side compare mode aligns multi-pet equity track, ranks table, merges clash stream, and jumps to timeline_idx', async () => {
  const { catDetail, foxDetail } = makeMockSiblingDetails();
  const apiHits = [];
  let scrolledSelector = '';
  const card = {
    _activeId: 'cat_a',
    _tab: 'campaign',
    _unmounted: false,
    _view: {
      querySelector(sel) {
        if (sel.startsWith('[data-aa-tl-idx=')) {
          return { scrollIntoView() { scrolledSelector = sel; } };
        }
        return null;
      },
    },
    _ctx: {
      api: {
        async get(url) {
          apiHits.push(url);
          if (url.includes('/cat_a/')) return catDetail;
          if (url.includes('/fox_b/')) return foxDetail;
          throw new Error(`unexpected ${url}`);
        },
      },
    },
    _render() {},
  };

  await openCampaignDetail(card, 'cat_a', 'uid_cat');
  assert.equal(apiHits.length, 1);

  // 开启「⚔️ 横向对比」并确定性等待 cmpPrefetchPromise 完成后台并行拉齐 fox_b 详情
  await handleReplayAction(card, 'rep-set-mode', btnAttr({ 'data-aa-mode': 'compare' }));
  await card._campReplay.cmpPrefetchPromise;
  assert.equal(card._campReplay.viewMode, 'compare');
  assert.equal(apiHits.length, 2);
  assert.match(apiHits[1], /include_siblings=0/);

  // 1. 同轴净值对齐：合并 09:30 / 10:15 / 13:30 / 15:00 四个异构采样点并在 Mock Canvas 上完成零报错绘制
  const track = buildCompareEquityTrack(catDetail.siblings);
  assert.deepEqual(track.sortKeys, ['20261127 09:30:00', '20261127 10:15:00', '20261127 13:30:00', '20261130 15:00:00']);
  assert.deepEqual(track.series[0].returns, [0, 0.6, 0.6, 2.4]);
  assert.deepEqual(track.series[1].returns, [0, 0, -0.4, -0.8]);
  const hoverSummary = formatCompareEquityHoverText(track, 2, 'sh');
  assert.match(hoverSummary, /🥇游资猫 \+0\.60%/);
  assert.match(hoverSummary, /🥈量化狐 -0\.40%/);

  const strokeColors = [];
  const mockCtx = {
    save() {}, restore() {}, scale() {}, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {},
    stroke() { strokeColors.push(this.strokeStyle); }, fill() {}, arc() {}, fillRect() {}, fillText() {}, setLineDash() {}, closePath() {},
    strokeStyle: '', fillStyle: '', lineWidth: 1, font: '', textAlign: '', textBaseline: '',
  };
  const mockCanvas = { clientWidth: 680, clientHeight: 250, getContext: () => mockCtx };
  const drawn = drawCampaignCompareEquityChart(mockCanvas, track, { benchMode: 'sh', hoverIdx: 2, activeAgentId: 'cat_a' });
  assert.equal(drawn.points.length, 4);
  assert.ok(strokeColors.length >= 4);

  // 2. 横向对比 DOM 渲染：名次榜 + 联合交锋流时间升序（09:45 -> 10:15 -> 10:30 -> 13:30 -> 14:20）+ 同票识别
  const clash = buildUnifiedClashStream(catDetail.siblings, card._campReplay.detailCache, card._campReplay.detail);
  assert.deepEqual(clash.sharedCodes.map((c) => c.ts_code), ['000938.SZ']);
  assert.deepEqual(
    clash.items.map((x) => `${x.agent_id}@${x.at.slice(11)}`),
    ['fox_b@09:45', 'cat_a@10:15', 'fox_b@10:30', 'fox_b@13:30', 'cat_a@14:20'],
  );

  const cmpHtml = renderCampaignDetailWorkspace(card._campReplay);
  assert.match(cmpHtml, /同场多宠同轴净值赛马叠加图/);
  assert.match(cmpHtml, /同场核心指标横向对比表/);
  assert.match(cmpHtml, /🥇 第 1 名/);
  assert.match(cmpHtml, /🥈 第 2 名/);
  assert.match(cmpHtml, /联合决策与成交交锋流 \(5\)/);
  assert.match(cmpHtml, /多宠同票 \(1\)/);

  // 分类过滤：仅看止损
  await handleReplayAction(card, 'rep-cmp-cat', btnAttr({ 'data-aa-cat': 'stop_loss' }));
  const stopOnlyHtml = renderCampaignDetailWorkspace(card._campReplay);
  assert.match(stopOnlyHtml, /联合决策与成交交锋流 \(1\)/);
  assert.match(stopOnlyHtml, /挂保护条件单/);

  // 3. 点击联合交锋流中量化狐第 2 条记录（idx=1 挂保护条件单）：即使单宠曾处于 buy 过滤，也自动切回单宠视角、解锁过滤并定位到 timeline_idx=1
  card._campReplay.filterCat = 'buy';
  await handleReplayAction(card, 'rep-cmp-jump', btnAttr({
    'data-aa-agent': 'fox_b', 'data-aa-replay-uid': 'uid_fox', 'data-aa-idx': '1', 'data-aa-code': '000938.SZ',
  }));
  assert.equal(card._campReplay.viewMode, 'single');
  assert.equal(card._campReplay.agentId, 'fox_b');
  assert.equal(card._campReplay.cursorIdx, 1);
  assert.equal(card._campReplay.filterCat, 'all');
  assert.equal(card._campReplay.selectedCode, '000938.SZ');
  assert.equal(scrolledSelector, '[data-aa-tl-idx="1"]');
  assert.doesNotMatch(CSS, /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/);
});

test('sibling race guard, roster lock, colliding theme color deduplication, and compare prefetch retry', async () => {
  const { catDetail, foxDetail } = makeMockSiblingDetails();
  // 构造同色碰撞 + 非对称回退 siblings（foxDetail 返回另一条 cat_a uid_cat_alt，验证队列锁定不重复追加同席位）
  catDetail.siblings[0].theme_color = 'coral';
  catDetail.siblings[1].theme_color = 'coral';
  foxDetail.siblings = [
    { ...catDetail.siblings[0], replay_uid: 'uid_cat_alt', is_current: false },
    { ...catDetail.siblings[1], is_current: true },
  ];

  // L1：同色碰撞自动去重后图例与曲线一致分配不同语义色
  const dedupTrack = buildCompareEquityTrack(catDetail.siblings);
  assert.notEqual(dedupTrack.series[0].resolved_theme_color, dedupTrack.series[1].resolved_theme_color);

  // H1：慢请求晚到防串台（已缓存 cat_a -> 点慢请求未缓存 fox_b -> 立即点回已缓存 cat_a -> fox_b 晚返回不得覆盖 cat_a）
  let resolveSlowFox;
  let shouldFailFox = false;
  const card = {
    _activeId: 'cat_a',
    _tab: 'campaign',
    _unmounted: false,
    _ctx: {
      api: {
        get(url) {
          if (url.includes('/cat_a/')) return Promise.resolve(catDetail);
          if (url.includes('/fox_b/')) {
            if (shouldFailFox) return Promise.reject(new Error('network timeout'));
            if (!resolveSlowFox) {
              return new Promise((res) => { resolveSlowFox = res; });
            }
            return Promise.resolve(foxDetail);
          }
          return Promise.reject(new Error(`unexpected ${url}`));
        },
      },
    },
    _render() {},
  };

  await openCampaignDetail(card, 'cat_a', 'uid_cat');
  const slowSwitchPromise = handleReplayAction(card, 'rep-switch-sibling', btnAttr({ 'data-aa-agent': 'fox_b', 'data-aa-replay-uid': 'uid_fox' }));
  // 在 fox_b 尚未返回前切回已缓存的 cat_a
  await handleReplayAction(card, 'rep-switch-sibling', btnAttr({ 'data-aa-agent': 'cat_a', 'data-aa-replay-uid': 'uid_cat' }));
  assert.equal(card._campReplay.agentId, 'cat_a');
  // 此时慢请求 fox_b 晚到返回，应仅落入缓存而不篡改当前 cat_a 视角
  resolveSlowFox(foxDetail);
  await slowSwitchPromise;
  assert.equal(card._campReplay.agentId, 'cat_a');

  // H2：切到已缓存的 fox_b 后，cohortSiblings 席位锁定为 2 只，绝不追加重复 cat_a
  await handleReplayAction(card, 'rep-switch-sibling', btnAttr({ 'data-aa-agent': 'fox_b', 'data-aa-replay-uid': 'uid_fox' }));
  assert.equal(card._campReplay.agentId, 'fox_b');
  assert.deepEqual(card._campReplay.cohortSiblings.map((s) => s.agent_id), ['cat_a', 'fox_b']);

  // M2：横向对比后台预取伙伴失败时展示「⚠️ 已装载 1/2 宠明细」与「↻ 重试补齐」，点击重试恢复完整 2/2
  card._campReplay.detailCache.delete('fox_b::uid_fox');
  await handleReplayAction(card, 'rep-switch-sibling', btnAttr({ 'data-aa-agent': 'cat_a', 'data-aa-replay-uid': 'uid_cat' }));
  shouldFailFox = true;
  await handleReplayAction(card, 'rep-set-mode', btnAttr({ 'data-aa-mode': 'compare' }));
  await card._campReplay.cmpPrefetchPromise;
  assert.equal(card._campReplay.cmpFailedCount, 1);
  const partialHtml = renderCampaignDetailWorkspace(card._campReplay);
  assert.match(partialHtml, /⚠️ 已装载 1\/2 宠明细/);
  assert.match(partialHtml, /rep-cmp-retry/);

  shouldFailFox = false;
  await handleReplayAction(card, 'rep-cmp-retry', btnAttr({}));
  assert.equal(card._campReplay.cmpFailedCount, 0);
  const fullHtml = renderCampaignDetailWorkspace(card._campReplay);
  assert.match(fullHtml, /✓ 已汇总 2 宠全量轨迹/);
});
