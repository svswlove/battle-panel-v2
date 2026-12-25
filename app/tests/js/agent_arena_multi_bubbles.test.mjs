// app/tests/js/agent_arena_multi_bubbles.test.mjs · 多宠观战双层播报（头顶气泡栈 ≤2 条、关键交易停留更久、跨宠物复合键去重、全场/仅当前过滤）单测
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  MAX_OVERHEAD_BUBBLES,
  PREV_OVERHEAD_MAX_CHARS,
  bubbleKey,
  enrichBubbleItem,
  isKeyTradeBubble,
  resolveBubbleHoldMs,
  buildOverheadStackHtml,
  filterBubblesByScope,
  createMultiBubbleStore,
} from '../../plugins/agent_arena/frontend/spectate_multi_bubbles.js';
import { renderSpectateFightersHtml } from '../../plugins/agent_arena/frontend/spectate_fighters.js';
import { SPECTATE_CSS, buildSpectateHudMidHtml } from '../../plugins/agent_arena/frontend/spectate_overlay_view.js';

const model = {
  agentId: 'xq', agentName: '小乔', chibiSkin: 'whale', themeColor: 'var(--accent)',
  peerReplays: [{ agent_id: 'zx', name: '知夏', chibi_skin: 'gemini', theme_color: 'var(--warn)' }],
};

test('key trade bubbles hold longer (real _format_live_event kinds) and old compact bar sits above the newest bubble', () => {
  // 真实 kind 口径与 app/plugins/agent_arena/spectate.py::_format_live_event 对齐
  assert.equal(resolveBubbleHoldMs({ kind: '盘中侦查' }), 8000);
  assert.equal(resolveBubbleHoldMs({ kind: '布设保护条件单' }), 8000);
  assert.equal(isKeyTradeBubble({ kind: '布设保护条件单' }), false);
  assert.equal(resolveBubbleHoldMs({ kind: '淘汰备选标的' }), 8000);
  for (const kind of ['拍板买入', '果断卖出', '买入成交', '卖出落袋', '条件单触发', '纪律越界警示']) {
    assert.equal(isKeyTradeBubble({ kind }), true, kind);
    assert.equal(resolveBubbleHoldMs({ kind }), 18000, kind);
  }
  // 无 thought 的同秒事件按 event_type 兜底纳入长停留
  assert.equal(resolveBubbleHoldMs({ kind: '盘中侦查', event_type: 'COND_TRIGGER' }), 18000);
  assert.equal(resolveBubbleHoldMs({ kind: '盘中侦查', event_type: 'PLAN_BREACH' }), 18000);
  assert.equal(resolveBubbleHoldMs({ kind: '盘中侦查', event_type: 'TOOL_SCAN' }), 8000);
  assert.equal(resolveBubbleHoldMs({ kind: '果断卖出' }, 10000), 22500);

  const stack = [
    { seq: 3, agent_id: 'zx', kind: '果断卖出', tone: 'down', icon: '📤', thought: '冲高兑现', ts_code: '300308.SZ', stock_name: '中际旭创' },
    { seq: 2, agent_id: 'zx', kind: '拍板买入', tone: 'up', icon: '🔥', thought: '放量突破先试错', ts_code: '300308.SZ', stock_name: '中际旭创' },
    { seq: 1, agent_id: 'zx', kind: '盘中侦查', tone: 'dim', icon: '🔭', thought: '最早一条必须被裁掉' },
  ];
  const html = buildOverheadStackHtml(stack, { isPeer: true });
  assert.equal((html.match(/class="aa-sp-overhead/g) || []).length, MAX_OVERHEAD_BUBBLES);
  assert.equal(MAX_OVERHEAD_BUBBLES, 2);
  assert.match(html, /aa-sp-overhead is-peer is-down/);
  assert.match(html, /aa-sp-overhead is-peer is-prev/);
  assert.match(html, /冲高兑现/);
  assert.match(html, /放量突破先试错/);
  assert.doesNotMatch(html, /最早一条必须被裁掉/);
  assert.equal((html.match(/data-sp-kline=/g) || []).length, 1, 'compact previous bar hides the redundant stock button');
  assert.equal((html.match(/is-prev/g) || []).length, 1);
  const prevIdx = html.indexOf(' is-prev');
  const newestIdx = html.indexOf(' is-down');
  assert.ok(prevIdx > 0 && prevIdx < newestIdx, '旧条在上方，最新条在最下面紧贴宠物头顶');
  assert.equal(buildOverheadStackHtml([], {}), '');

  // A-2：头顶气泡横向放宽 + 上一条气泡 32 字截断与高不透明次级底板可读性契约
  assert.equal(PREV_OVERHEAD_MAX_CHARS, 32);
  const longPrevThought = '一二三四五六七八九十一二三四五六七八九十一二三四五六七八九十甲乙丙丁戊己';
  const wideHtml = buildOverheadStackHtml([
    { seq: 9, agent_id: 'zx', kind: '拍板买入', tone: 'up', icon: '🔥', thought: '当前最新气泡完整展示突破确认逻辑' },
    { seq: 8, agent_id: 'zx', kind: '盘中侦查', tone: 'dim', icon: '🔭', thought: longPrevThought },
  ]);
  assert.match(wideHtml, /甲乙…/, '上一条气泡放宽至 32 字后再优雅截断，不再 18 字腰斩');
  assert.match(SPECTATE_CSS, /\.aa-sp-overhead-slot\{[^}]*min-width:168px;max-width:clamp\(220px,20vw,268px\)/);
  assert.match(SPECTATE_CSS, /\.aa-sp-overhead\{[^}]*font-size:0\.72rem/);
  assert.match(SPECTATE_CSS, /\.aa-sp-overhead\.is-prev\{[^}]*opacity:0\.9;font-size:0\.67rem[^}]*background:color-mix\(in srgb,var\(--card2\) 94%,var\(--bg\)\)/);
});

test('bubbleKey keeps composite keys, falls back to content summary, and never degenerates to agent_id:', () => {
  assert.equal(bubbleKey({ agent_id: 'xq', seq: 2 }), 'xq:2');
  assert.equal(bubbleKey({ agent_id: 'xq', seq: 0 }), 'xq:0');
  assert.equal(bubbleKey({ agent_id: 'xq' }), '');
  assert.equal(bubbleKey({ agent_id: 'xq', seq: null }), '');
  assert.equal(bubbleKey({ seq: '' }), '');
  const s1 = bubbleKey({ agent_id: 'xq', kind: '盘中侦查', sim_time: '09:40', thought: '想法' });
  assert.ok(s1.startsWith('xq:~'), 'missing seq falls back to content summary');
  assert.equal(s1, bubbleKey({ agent_id: 'xq', kind: '盘中侦查', sim_time: '09:40', thought: '想法' }));
  assert.notEqual(s1, bubbleKey({ agent_id: 'xq', kind: '盘中侦查', sim_time: '09:41', thought: '想法' }));
  assert.ok(!bubbleKey({ agent_id: 'xq', kind: '盘中侦查' }).endsWith(':'));
});

test('store stacks at most two bubbles per pet, dedupes by agent_id:seq across pets, and expires key trades later', () => {
  const timers = new Map();
  let nextTid = 1;
  const expired = [];
  const store = createMultiBubbleStore({
    holdMs: 8000,
    setTimer: (fn, ms) => { const id = nextTid++; timers.set(id, { fn, ms }); return id; },
    clearTimer: (id) => timers.delete(id),
    onExpire: (key) => expired.push(key),
  });

  store.push([
    { seq: 1, thought: '想法1', kind: '盘中侦查' },
    { seq: 2, thought: '想法2', kind: '盘中侦查' },
    { seq: 3, thought: '想法3', kind: '拍板买入', tone: 'up' },
  ], model);
  assert.equal(store.count(), 3);
  const xqStack = store.petStacks().xq;
  assert.equal(xqStack.length, MAX_OVERHEAD_BUBBLES);
  assert.deepEqual(xqStack.map((b) => b.seq), [3, 2], 'newest first, previous kept compact, oldest evicted');
  assert.equal(xqStack[1].agent_id, 'xq');
  const holds = [...timers.values()].map((t) => t.ms).sort((a, b) => a - b);
  assert.deepEqual(holds, [8000, 8000, 18000], 'key trade bubble holds 18s while normal thoughts hold 8s');

  // 重复投递同一 (agent_id, seq) 不再重复入栈；缺 seq 且无内容摘要的退化条目直接跳过
  store.push([{ seq: 2, thought: '重复的想法2' }, { agent_id: 'xq' }], model);
  assert.equal(store.count(), 3);

  // 跨宠物同号 seq 互不覆盖：复合键 agent_id:seq
  assert.equal(bubbleKey({ agent_id: 'xq', seq: 2 }), 'xq:2');
  assert.equal(bubbleKey({ agent_id: 'zx', seq: 2 }), 'zx:2');
  store.push([
    { seq: 2, agent_id: 'zx', thought: '同行想法2', kind: '果断卖出', tone: 'down' },
    { seq: 2, agent_id: 'zx', thought: '同行重复投递' },
  ], model);
  assert.equal(store.count(), 4);
  assert.equal(store.petStacks().zx.length, 1);
  assert.equal(store.petStacks().zx[0].agent_name, '知夏');
  assert.equal(store.petStacks().zx[0].chibi_skin, 'gemini');
  assert.equal(store.petStacks().zx[0].theme_color, 'var(--warn)');

  // 关键交易 18s 到期后自动移除最新条，上一条顺位补上；已展示过的键不会再被二次投递复活
  const keyTimer = [...timers.entries()].find(([, t]) => t.ms === 18000);
  timers.delete(keyTimer[0]);
  keyTimer[1].fn();
  assert.deepEqual(expired, ['xq:3']);
  assert.deepEqual(store.petStacks().xq.map((b) => b.seq), [2]);
  assert.equal(store.count(), 3);
  store.push([{ seq: 3, thought: '过期后重投' }], model);
  assert.equal(store.count(), 3, 'seen composite keys suppress re-delivery after expiry');
  assert.deepEqual(store.petStacks().xq.map((b) => b.seq), [2]);

  store.clear();
  assert.equal(store.count(), 0);
  assert.deepEqual(store.petStacks(), {});
  assert.equal(timers.size, 0, 'clear cancels all pending bubble timers');
});

test('seen keys behave as LRU so refreshed old bubbles never resurrect after eviction churn', () => {
  const timers = new Map();
  let tid = 0;
  const store = createMultiBubbleStore({
    seenLimit: 2, holdMs: 8000,
    setTimer: (fn) => { const id = ++tid; timers.set(id, fn); return id; },
    clearTimer: (id) => timers.delete(id),
  });
  const fireAll = () => { const fns = [...timers.values()]; timers.clear(); fns.forEach((fn) => fn()); };
  store.push([{ seq: 1, thought: 'a', kind: '盘中侦查' }, { seq: 2, thought: 'b', kind: '盘中侦查' }], model);
  assert.equal(store.count(), 2);
  store.push([{ seq: 1, thought: 'a' }], model); // 命中刷新 LRU 位置
  assert.equal(store.count(), 2);
  store.push([{ seq: 3, thought: 'c' }], model); // 淘汰最久未用的 seq2
  assert.equal(store.count(), 3);
  fireAll(); // 全部过期，seen 仍保留 [1,3]，未被淘汰的 seq1 不得重弹
  assert.equal(store.count(), 0);
  store.push([{ seq: 1, thought: 'a' }], model);
  assert.equal(store.count(), 0);
  store.push([{ seq: 2, thought: 'b' }], model); // 被淘汰的 seq2 才可重新投递
  assert.equal(store.count(), 1);
});

test('scope filter keeps all pets for 全场播报 and only the current seat (plus system notes) for 仅当前', () => {
  const bubbles = [
    { seq: 1, agent_id: 'xq', thought: '本人' },
    { seq: 1, agent_id: 'zx', thought: '同行' },
    { seq: 9, kind: 'system', detail: '系统播报' },
  ];
  assert.equal(filterBubblesByScope(bubbles, 'all', 'xq').length, 3);
  const cur = filterBubblesByScope(bubbles, 'current', 'xq');
  assert.deepEqual(cur.map((b) => b.thought || b.detail), ['本人', '系统播报']);
  assert.deepEqual(filterBubblesByScope(bubbles, 'current', 'zx').map((b) => b.thought || b.detail), ['同行', '系统播报']);

  const sys = enrichBubbleItem({ seq: 1, kind: 'system', detail: 'ignored owner' }, model);
  assert.equal('agent_id' in sys, false, 'system notes are never assigned to a pet');
  const self = enrichBubbleItem({ seq: 1, thought: 'x' }, model);
  assert.equal(self.agent_id, 'xq');
  assert.equal(self.agent_name, '小乔');
  assert.equal(self.chibi_skin, 'whale');
  assert.equal(enrichBubbleItem(null, model), null);
});

test('empty overhead stack falls back to static agentStatus.thought / last_thought while non-empty stacks take priority', () => {
  const fightersModel = {
    agentId: 'xq', agentName: '小乔', replayUid: 'r1', chibiSkin: 'whale',
    control: { paused: false, pace: 'normal' },
    agentStatus: { icon: '🔭', label: '扫描中', thought: '静态兜底想法' },
    peerReplays: [
      { agent_id: 'xq', name: '小乔', replay_uid: 'r1', chibi_skin: 'whale', day_index: 1, sim_time: '09:45', return_pct: 0.2, last_thought: '本人静态' },
      { agent_id: 'zx', name: '知夏', replay_uid: 'r2', chibi_skin: 'gemini', day_index: 1, sim_time: '09:45', return_pct: 1.0, last_thought: '同行静态兜底' },
    ],
    petBubbles: { zx: [] },
  };
  const html = renderSpectateFightersHtml(fightersModel);
  assert.match(html, /静态兜底想法/);
  assert.match(html, /同行静态兜底/);

  const withStack = renderSpectateFightersHtml({
    ...fightersModel,
    petBubbles: { zx: [{ seq: 3, agent_id: 'zx', kind: '盘中侦查', icon: '🔭', thought: '栈内想法' }] },
  });
  assert.match(withStack, /栈内想法/);
  assert.doesNotMatch(withStack, /同行静态兜底/);
});

test('top-bar 全场播报/仅当前 switch renders only in multi-pet spectate', () => {
  const base = {
    simSession: { as_of_date: '20261201', as_of_time: '09:45:00', day_index: 1, campaign_days: 3 },
    control: { paused: false, pace: 'normal' },
    agentId: 'xq', feedItems: [],
  };
  assert.doesNotMatch(buildSpectateHudMidHtml({ ...base }), /cycle-bubble-scope/);
  assert.doesNotMatch(buildSpectateHudMidHtml({ ...base, peerReplays: [{ agent_id: 'xq', name: '小乔' }] }), /cycle-bubble-scope/);

  const multi = buildSpectateHudMidHtml({ ...base, bubbleScope: 'all', peerReplays: [{ agent_id: 'xq' }, { agent_id: 'zx' }] });
  assert.match(multi, /data-sp-act="cycle-bubble-scope"/);
  assert.match(multi, /data-sp-bubble-scope="all"/);
  assert.match(multi, /全场播报/);
  const currentOnly = buildSpectateHudMidHtml({ ...base, bubbleScope: 'current', peerReplays: [{ agent_id: 'xq' }, { agent_id: 'zx' }] });
  assert.match(currentOnly, /data-sp-bubble-scope="current"/);
  assert.match(currentOnly, /仅当前/);
});
