import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { renderInviteHandshakeModal, renderPendingInvitesBar } from '../frontend/invite_handshake.js';
import { renderCampaignDetailWorkspace } from '../frontend/campaign_detail_view.js';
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
