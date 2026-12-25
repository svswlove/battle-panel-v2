// app/tests/js/agent_arena_spectate_slots.test.mjs · Task A 全景观战右上角分席合并卡、无代码持仓微胶囊与顶栏定高/避让单测
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  buildSpectateSlotCardInnerHtml,
  buildSpectateSlotCards,
  canMergeOrderPair,
  createSpectateSlotCardsController,
  mergeOrderPair,
  mergeSamePetOrderBubbles,
} from '../../plugins/agent_arena/frontend/spectate_slot_cards.js';
import {
  buildFighterHoldingsPillHtml,
  formatSpectateFighterClock,
  isClockDesynced,
  normalizeFighterHoldings,
  stripStockCodeFromName,
} from '../../plugins/agent_arena/frontend/spectate_holdings_pill.js';
import {
  createSpectateFightersController,
  normalizeSpectateFighters,
  renderSpectateFightersHtml,
} from '../../plugins/agent_arena/frontend/spectate_fighters.js';
import {
  SPECTATE_CSS,
  buildSpectateHudMidHtml,
  buildSpectatePopoverHtml,
} from '../../plugins/agent_arena/frontend/spectate_overlay_view.js';
import { createSpectateOverlayController } from '../../plugins/agent_arena/frontend/spectate_overlay.js';

function makeDomNode(tag = 'DIV') {
  const attrs = new Map();
  const listeners = new Map();
  const children = [];
  const el = {
    tagName: String(tag).toUpperCase(),
    id: '',
    className: '',
    hidden: false,
    disabled: false,
    textContent: '',
    style: {},
    parentNode: null,
    children,
    classList: {
      add(c) { el.className = Array.from(new Set([...String(el.className || '').split(/\s+/), c])).filter(Boolean).join(' '); },
      remove(c) { el.className = String(el.className || '').split(/\s+/).filter((x) => x && x !== c).join(' '); },
      toggle(c, on) {
        const has = String(el.className || '').split(/\s+/).includes(c);
        if (on === undefined ? !has : on) this.add(c);
        else this.remove(c);
      },
      contains(c) { return String(el.className || '').split(/\s+/).includes(c); },
    },
    set innerHTML(v) {
      this._html = String(v || '');
      children.length = 0;
    },
    get innerHTML() {
      if (children.length > 0) return children.map((c) => c.outerHTML || c.innerHTML || '').join('');
      return this._html || '';
    },
    get outerHTML() {
      const t = el.tagName.toLowerCase();
      const parts = [];
      if (el.id) parts.push(`id="${el.id}"`);
      if (el.className) parts.push(`class="${el.className}"`);
      for (const [k, v] of attrs.entries()) {
        if (k !== 'id' && k !== 'class') parts.push(`${k}="${v}"`);
      }
      return `<${t}${parts.length ? ' ' + parts.join(' ') : ''}>${el.innerHTML || el.textContent || ''}</${t}>`;
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); },
    appendChild(ch) {
      if (ch.parentNode) {
        const i = ch.parentNode.children.indexOf(ch);
        if (i >= 0) ch.parentNode.children.splice(i, 1);
      }
      ch.parentNode = el;
      children.push(ch);
      return ch;
    },
    insertBefore(ch, ref) {
      if (!ref) return el.appendChild(ch);
      if (ch.parentNode) {
        const i = ch.parentNode.children.indexOf(ch);
        if (i >= 0) ch.parentNode.children.splice(i, 1);
      }
      ch.parentNode = el;
      const idx = children.indexOf(ref);
      if (idx >= 0) children.splice(idx, 0, ch);
      else children.push(ch);
      return ch;
    },
    remove() {
      if (!el.parentNode) return;
      const i = el.parentNode.children.indexOf(el);
      if (i >= 0) el.parentNode.children.splice(i, 1);
      el.parentNode = null;
    },
    addEventListener(type, fn, cap = false) {
      const k = `${type}:${Boolean(cap)}`;
      if (!listeners.has(k)) listeners.set(k, []);
      listeners.get(k).push(fn);
    },
    removeEventListener(type, fn, cap = false) {
      const k = `${type}:${Boolean(cap)}`;
      const arr = listeners.get(k) || [];
      const i = arr.indexOf(fn);
      if (i >= 0) arr.splice(i, 1);
    },
    dispatch(type, ev = {}, cap = false) {
      for (const fn of (listeners.get(`${type}:${Boolean(cap)}`) || []).slice()) fn(ev);
    },
  };
  return el;
}

function makeMiniEnv() {
  const docListeners = new Map();
  const winListeners = new Map();
  const head = makeDomNode('HEAD');
  const body = makeDomNode('BODY');
  const docEl = makeDomNode('HTML');
  const hud = makeDomNode('DIV');
  hud.id = 'sim-chrono-hud';
  const exitBtn = makeDomNode('BUTTON');
  exitBtn.textContent = '⏏ 返回实盘';
  const badgeEl = makeDomNode('SPAN');
  badgeEl.textContent = 'REPLAY';
  hud.querySelector = (sel) => (sel === '[data-sim-act="exit"]' ? exitBtn : (sel === '.sim-hud-badge' ? badgeEl : null));

  const doc = {
    documentElement: docEl,
    head,
    body,
    visibilityState: 'visible',
    createElement: (t) => makeDomNode(t),
    getElementById: (id) => (id === 'sim-chrono-hud' ? hud : head.children.find((c) => c.id === id) || body.children.find((c) => c.id === id) || null),
    addEventListener(type, fn, cap = false) {
      const k = `${type}:${Boolean(cap)}`;
      if (!docListeners.has(k)) docListeners.set(k, []);
      docListeners.get(k).push(fn);
    },
    removeEventListener(type, fn, cap = false) {
      const k = `${type}:${Boolean(cap)}`;
      const arr = docListeners.get(k) || [];
      const i = arr.indexOf(fn);
      if (i >= 0) arr.splice(i, 1);
    },
    dispatch(type, ev = {}, cap = false) {
      for (const fn of (docListeners.get(`${type}:${Boolean(cap)}`) || []).slice()) fn(ev);
    },
    dispatchEvent() { return true; },
  };

  const win = {
    innerWidth: 1280,
    innerHeight: 800,
    location: { origin: 'http://127.0.0.1:8810' },
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const arr = winListeners.get(type) || [];
      const i = arr.indexOf(fn);
      if (i >= 0) arr.splice(i, 1);
    },
    dispatch(type, ev = {}) {
      for (const fn of (winListeners.get(type) || []).slice()) fn(ev);
    },
    fetch: async () => new Response(JSON.stringify({ ok: true }), { status: 200 }),
  };

  return { win, doc, hud, badgeEl };
}

test('A-1: merges same-order ORDER_SUBMIT + ORDER_FILL (by order_id or same-minute stock), keeps thought + 1R stop, and upgrades fill status & avg price', () => {
  const submitEv = {
    seq: 11, agent_id: 'xq', agent_name: '小乔', event_type: 'ORDER_SUBMIT',
    kind: '拍板买入', icon: '🔥', tone: 'up', trade_date: '2026-12-04', sim_time: '09:45',
    ts_code: '300308.SZ', stock_name: '中际旭创',
    thought: '光模块龙头放量突破分时均线，先试错2成仓',
    detail: '首板梯队助攻明确',
    price_pill: '200股 · 委托 ¥115.60 · 1R止损 ¥103.50',
  };
  const fillEv = {
    seq: 12, agent_id: 'xq', agent_name: '小乔', event_type: 'ORDER_FILL',
    kind: '买入成交', icon: '✅', tone: 'up', trade_date: '2026-12-04', sim_time: '09:45',
    ts_code: '300308.SZ', stock_name: '中际旭创',
    thought: '',
    detail: '中际旭创 买入 200股 @ ¥115.50',
    price_pill: '',
  };
  assert.equal(canMergeOrderPair(submitEv, fillEv), true);

  const mergedForward = mergeSamePetOrderBubbles([submitEv, fillEv]);
  assert.equal(mergedForward.length, 1, '同秒同标的委托与成交原地合成为 1 条');
  assert.equal(mergedForward[0].kind, '买入成交');
  assert.equal(mergedForward[0].fill_price_tag, '@ ¥115.50');
  assert.equal(mergedForward[0].thought, '光模块龙头放量突破分时均线，先试错2成仓');
  assert.match(mergedForward[0].price_pill, /1R止损 ¥103\.50/);
  assert.match(mergedForward[0].price_pill, /成交 ¥115\.50/);
  assert.deepEqual(mergedForward[0]._mergedKeys, ['xq:11', 'xq:12']);

  // 同行席位 recent_bubbles 逆序到达（FILL 在前、SUBMIT 在后）也能对称合成
  const mergedReverse = mergeSamePetOrderBubbles([fillEv, submitEv]);
  assert.equal(mergedReverse.length, 1);
  assert.equal(mergedReverse[0].kind, '买入成交');
  assert.equal(mergedReverse[0].thought, '光模块龙头放量突破分时均线，先试错2成仓');
  assert.match(mergedReverse[0].price_pill, /1R止损 ¥103\.50/);

  // 跨分钟挂单成交（即使后端气泡未透传 order_id，同日同标的同股数委托→成交仍精准原地升级合成，且已成交单不会二次误并）
  const crossMinNoOidSub = { ...submitEv, seq: 21, sim_time: '10:01' };
  const crossMinNoOidFill = { ...fillEv, seq: 25, sim_time: '10:04' };
  const secondSub = { ...submitEv, seq: 26, sim_time: '10:08', thought: '二次加仓试探' };
  assert.equal(canMergeOrderPair(crossMinNoOidSub, crossMinNoOidFill), true);
  const crossSeqMerged = mergeSamePetOrderBubbles([crossMinNoOidSub, crossMinNoOidFill, secondSub]);
  assert.equal(crossSeqMerged.length, 2, '第一笔挂单与成交合成为 1 条，后续第二笔新委托独立保留');

  // 拍板时 thought 为空、仅传 thesis(detail) 时，或者 fill 带附加短句时，拍板理由与 thesis 均完整保留不丢失
  const thesisOnlySub = { ...submitEv, seq: 27, thought: '', detail: '缩量回踩五日线低吸逻辑' };
  const thesisMerged = mergeOrderPair(thesisOnlySub, fillEv);
  assert.equal(thesisMerged.thought, '缩量回踩五日线低吸逻辑');
  assert.match(thesisMerged.price_pill, /1R止损 ¥103\.50/);

  // 跨分钟成交带 order_id 时同样精准合成
  const crossMinSub = { ...submitEv, seq: 28, order_id: 'ord_99', sim_time: '10:01' };
  const crossMinFill = { ...fillEv, seq: 29, order_id: 'ord_99', sim_time: '10:04', avg_price: 115.42 };
  const byOid = mergeOrderPair(crossMinSub, crossMinFill);
  assert.equal(canMergeOrderPair(crossMinSub, crossMinFill), true);
  assert.equal(byOid.fill_price_tag, '@ ¥115.42');

  // 条件单挂载绝不误与普通买单成交合并
  const condSub = { ...submitEv, seq: 30, kind: '布设保护条件单', tone: 'warn', detail: '中际旭创 触发价 ¥103.50' };
  assert.equal(canMergeOrderPair(condSub, fillEv), false);
});

test('A-1: allocates 1 seat slot per pet sorted newest->oldest, pins key trade over ordinary scan, folds extras, and updates DOM in-place without recreating nodes', () => {
  const { doc } = makeMiniEnv();
  const container = doc.createElement('div');
  const timers = new Map();
  let nextTid = 1;
  const ctl = createSpectateSlotCardsController({
    doc,
    setTimer: (fn, ms) => { const id = nextTid++; timers.set(id, { fn, ms }); return id; },
    clearTimer: (id) => timers.delete(id),
  });

  // 3 只宠物参战 + 1 条系统播报：知夏连发委托+成交+普通侦查，小乔发 1 条侦查，千问发 1 条卖出
  const batch1 = [
    { seq: 1, agent_id: 'xq', agent_name: '小乔', trade_date: '2026-12-04', sim_time: '09:35', kind: '盘中侦查', icon: '🔭', thought: '小乔早盘观察' },
    { seq: 10, agent_id: 'zx', agent_name: '知夏', trade_date: '2026-12-04', sim_time: '09:40', event_type: 'ORDER_SUBMIT', kind: '拍板买入', tone: 'up', icon: '🔥', ts_code: '300308.SZ', stock_name: '中际旭创', thought: '知夏突破试错', price_pill: '300股 · 委托 ¥115.60 · 1R止损 ¥103.50' },
    { seq: 11, agent_id: 'zx', agent_name: '知夏', trade_date: '2026-12-04', sim_time: '09:40', event_type: 'ORDER_FILL', kind: '买入成交', tone: 'up', icon: '✅', ts_code: '300308.SZ', stock_name: '中际旭创', detail: '中际旭创 买入 300股 @ ¥115.50' },
    { seq: 12, agent_id: 'zx', agent_name: '知夏', trade_date: '2026-12-04', sim_time: '09:41', kind: '盘中侦查', tone: 'dim', icon: '🔭', thought: '买完顺手扫一眼板块后排' },
    { seq: 2, agent_id: 'qw', agent_name: '千问', trade_date: '2026-12-04', sim_time: '09:42', kind: '果断卖出', tone: 'down', icon: '📤', ts_code: '300502.SZ', stock_name: '新易盛', thought: '千问高位兑现' },
    { seq: 99, kind: 'system', trade_date: '2026-12-04', sim_time: '09:30', detail: '系统开盘铃' },
  ];

  const slots1 = ctl.render(container, batch1, { scope: 'all', currentAgentId: 'xq' });
  assert.equal(slots1.length, 4, '3 只宠物各占固定 1 席 + 1 条独立系统提示');
  assert.deepEqual(slots1.map((s) => s.slotKey), ['qw', 'zx', 'xq', '__sys__:self:99'], '按最新事件时间新→旧排序');

  // 知夏席位：同单合并后共 2 条（1 条合并后的买入成交 + 1 条普通盘中侦查），关键交易买入成交优先保留在主区不被普通侦查秒顶！
  const zxSlot = slots1.find((s) => s.slotKey === 'zx');
  assert.equal(zxSlot.primary.kind, '买入成交');
  assert.equal(zxSlot.primary.fill_price_tag, '@ ¥115.50');
  assert.equal(zxSlot.primary.thought, '知夏突破试错');
  assert.match(zxSlot.primary.price_pill, /1R止损 ¥103\.50/);
  assert.equal(zxSlot.extraItems.length, 1);
  assert.equal(zxSlot.extraItems[0].thought, '买完顺手扫一眼板块后排');

  const qwNodeBefore = container.children[0];
  const zxNodeBefore = container.children[1];
  const xqNodeBefore = container.children[2];
  assert.equal(zxNodeBefore.getAttribute('data-sp-pet-slot'), 'zx');
  assert.equal(zxNodeBefore.classList.contains('is-enter'), true, '首次挂载带 is-enter 入场动画');
  assert.match(zxNodeBefore.innerHTML, /▾ 另有 1 条近期动态/);
  assert.doesNotMatch(zxNodeBefore.innerHTML, /aa-sp-bub-hist/);

  // 点击展开知夏的折叠动态：DOM 节点原地保留，is-enter 已剥离不重播入场闪烁
  assert.equal(ctl.toggleExpand('zx'), true);
  ctl.render(container, batch1, { scope: 'all', currentAgentId: 'xq' });
  assert.equal(container.children[1], zxNodeBefore, '展开近期动态原地复用同一 DOM 节点');
  assert.equal(zxNodeBefore.classList.contains('is-enter'), false, '更新时不重播 aaSpPopIn');
  assert.match(zxNodeBefore.innerHTML, /▴ 收起 另有 1 条近期动态/);
  assert.match(zxNodeBefore.innerHTML, /买完顺手扫一眼板块后排/);

  // 小乔在 09:44 发出新买单 -> 跃升至第 1 席位，原 DOM 节点就地移动并加 is-updated 轻量色条反馈，绝不销毁重建
  const batch2 = [
    ...batch1,
    { seq: 2, agent_id: 'xq', agent_name: '小乔', trade_date: '2026-12-04', sim_time: '09:44', kind: '拍板买入', tone: 'up', icon: '🔥', ts_code: '603019.SH', stock_name: '中科曙光', thought: '小乔算力卡位上车' },
  ];
  ctl.render(container, batch2, { scope: 'all', currentAgentId: 'xq' });
  assert.equal(container.children[0], xqNodeBefore, '小乔席位卡排名上升时直接复用原 DOM 节点移动，零销毁重建');
  assert.equal(container.children[1], qwNodeBefore, '千问席位卡保留原 DOM 节点顺移至第 2 位');
  assert.equal(container.children[2], zxNodeBefore, '知夏席位卡同样保留原 DOM 节点顺移至第 3 位');
  assert.equal(xqNodeBefore.classList.contains('is-enter'), false);
  assert.equal(xqNodeBefore.classList.contains('is-updated'), true, '内容刷新仅触发轻量边框/色条高亮');
  assert.deepEqual(ctl.getSlotKeys('zx').sort(), ['zx:10', 'zx:11', 'zx:12']);

  // 切到「仅当前」模式：仅保留当前席位 xq + 系统提示
  const curSlots = buildSpectateSlotCards(batch2, { scope: 'current', currentAgentId: 'xq' });
  assert.deepEqual(curSlots.map((s) => s.slotKey), ['xq', '__sys__:self:99']);

  const htmlSample = buildSpectateSlotCardInnerHtml(zxSlot);
  assert.match(htmlSample, /@ ¥115\.50/);
  assert.match(htmlSample, /1R止损 ¥103\.50/);

  // 若委托气泡（zx:10）先一步到期而成交气泡（zx:11）仍在场，控制器记忆保持拍板 thought 与 1R止损不回退闪烁
  const afterSubExpired = batch2.filter((b) => !(b.agent_id === 'zx' && b.seq === 10));
  const postExpireSlots = ctl.render(container, afterSubExpired, { scope: 'all', currentAgentId: 'xq' });
  const zxAfter = postExpireSlots.find((s) => s.slotKey === 'zx');
  assert.equal(zxAfter.primary.thought, '知夏突破试错');
  assert.match(zxAfter.primary.price_pill, /1R止损 ¥103\.50/);

  ctl.destroy();
  assert.equal(timers.size, 0);
});

test('A-3: holdings micro-capsule strips all 6-digit codes/suffixes, hides when flat, sorts top heavy stock, expands in-place without seat switch/drag, and links K-line', () => {
  assert.equal(stripStockCodeFromName('中际旭创(300308)'), '中际旭创');
  assert.equal(stripStockCodeFromName('300502.SZ 新易盛'), '新易盛');
  assert.equal(stripStockCodeFromName('贵州茅台 600519.SH'), '贵州茅台');
  assert.equal(stripStockCodeFromName('并行科技（920493.BJ）'), '并行科技');
  assert.equal(stripStockCodeFromName('300308.SZ'), '持仓标的');

  // 1. 空仓不渲染胶囊
  assert.equal(normalizeFighterHoldings({ positions: [] }, false, {}), null);
  assert.equal(buildFighterHoldingsPillHtml('xq', null), '');

  // 2. 持仓 1 只：单行「股票简称 +2.4%」，不含任何 6 位代码或后缀
  const h1 = normalizeFighterHoldings({
    equity: 100000,
    positions: [{ ts_code: '300308.SZ', name: '中际旭创(300308)', market_value: 24000, pnl_pct: 2.42 }],
  }, false, {});
  const pill1 = buildFighterHoldingsPillHtml('xq', h1, { expanded: false });
  assert.match(pill1, /中际旭创/);
  assert.match(pill1, /\+2\.4%/);
  assert.doesNotMatch(pill1, /等\d+只/);
  assert.doesNotMatch(pill1, /300308|\.SZ/);

  // 3. 持仓 >=2 只：按市值排头号重仓股 + 「· 等N只 ▾」；展开后显示简称 + 仓位占比% + 盈亏%，可见文本零代码
  const h2 = normalizeFighterHoldings({
    equity: 200000,
    positions: [
      { ts_code: '300308.SZ', name: '中际旭创 300308.SZ', market_value: 30000, pnl_pct: 1.5 },
      { ts_code: '600519.SH', name: '贵州茅台(600519)', market_value: 80000, pnl_pct: -0.84 },
    ],
  }, false, {});
  assert.equal(h2.top.cleanName, '贵州茅台', '按持仓市值挑出头号重仓股');
  const pill2Collapsed = buildFighterHoldingsPillHtml('zx', h2, { expanded: false });
  assert.match(pill2Collapsed, /贵州茅台/);
  assert.match(pill2Collapsed, /-0\.8%/);
  assert.match(pill2Collapsed, /· 等2只 ▾/);
  assert.doesNotMatch(pill2Collapsed, /600519|300308|\.SH|\.SZ/);

  const pill2Expanded = buildFighterHoldingsPillHtml('zx', h2, { expanded: true, openUpward: true });
  assert.match(pill2Expanded, /· 等2只 ▴/);
  assert.match(pill2Expanded, /aa-sp-hold-pop is-upward/);
  assert.match(pill2Expanded, /40%/);
  assert.match(pill2Expanded, /15%/);
  const visibleTextOnly = pill2Expanded.replace(/<[^>]+>/g, ' ');
  assert.doesNotMatch(visibleTextOnly, /\d{6}|\.(?:SH|SZ|BJ)\b/i, '展开列表的可见文本同样严禁泄漏 6 位股票代码或交易所后缀');

  // 4. 控制器级联交互：点击胶囊只展开/收起，绝不误触切换视角或拖拽；点击行触发 onOpenKline；点击外部或 Escape 收起
  const { win, doc } = makeMiniEnv();
  const seatSwitches = [];
  const klineCalls = [];
  const fCtl = createSpectateFightersController({
    win,
    doc,
    posStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    onSelectPet: (a, u) => seatSwitches.push([a, u]),
    onOpenKline: (code, name) => klineCalls.push([code, name]),
  });
  const m = {
    agentId: 'xq', agentName: '小乔', replayUid: 'r1',
    simSession: { as_of_date: '20261204', as_of_time: '10:30:00', day_index: 1, equity: 100000, return_pct: 0, positions: [] },
    peerReplays: [
      { agent_id: 'xq', name: '小乔', replay_uid: 'r1', day_index: 1, sim_time: '10:30', return_pct: 0, positions: [] },
      {
        agent_id: 'zx', name: '知夏', replay_uid: 'r2', day_index: 1, sim_time: '10:30', equity: 200000, return_pct: 2.1,
        positions: [
          { ts_code: '600519.SH', name: '贵州茅台(600519)', market_value: 80000, pnl_pct: 3.2 },
          { ts_code: '300502.SZ', name: '新易盛', market_value: 40000, pnl_pct: -1.1 },
        ],
      },
    ],
  };
  fCtl.render(m, true);
  const fRoot = fCtl.getElement();
  const xqHoldSlot = fRoot.children[0].children[2];
  const zxUnit = fRoot.children[1];
  const zxHoldSlot = zxUnit.children[2];
  assert.equal(xqHoldSlot.hidden, true, '空仓宠物隐藏脚底持仓槽');
  assert.equal(zxHoldSlot.hidden, false);
  assert.equal(zxUnit.children[1].className, 'aa-sp-body-slot', '右键详情卡锚点 bodySlot 顺序保持 children[1] 不变');

  const fakePillTarget = {
    getAttribute: (k) => (k === 'data-sp-hold-toggle' ? 'zx' : null),
    closest: (sel) => (sel.includes('data-sp-hold-toggle') ? fakePillTarget : null),
  };
  const posBefore = fCtl.getUnitPositions().zx;
  zxUnit.dispatch('pointerdown', { button: 0, pointerId: 1, clientX: 600, clientY: 700, target: fakePillTarget, preventDefault() {} });
  zxUnit.dispatch('pointermove', { pointerId: 1, buttons: 1, clientX: 500, clientY: 600, target: fakePillTarget });
  zxUnit.dispatch('pointerup', { pointerId: 1, clientX: 500, clientY: 600, target: fakePillTarget });
  zxUnit.dispatch('click', { target: fakePillTarget, preventDefault() {}, stopPropagation() {} });

  assert.deepEqual(fCtl.getUnitPositions().zx, posBefore, '在持仓胶囊上按下移动绝不触发拖拽');
  assert.deepEqual(seatSwitches, [], '点击持仓胶囊绝不误触发切换观战席位');
  assert.equal(fCtl.getExpandedHoldingsAgentId(), 'zx');
  assert.match(zxHoldSlot.innerHTML, /aa-sp-hold-pop/);

  // 点击展开列表中的某一行 -> 联动回放 K 线（传干净中文简称）且不切席位
  const fakeRowTarget = {
    getAttribute: (k) => (k === 'data-sp-kline' ? '600519.SH' : (k === 'data-sp-kname' ? '贵州茅台' : null)),
    closest: (sel) => (sel === '[data-sp-kline]' ? fakeRowTarget : (sel.includes('aa-sp-hold-pop') ? {} : null)),
  };
  zxUnit.dispatch('click', { target: fakeRowTarget, preventDefault() {}, stopPropagation() {} });
  assert.deepEqual(klineCalls, [['600519.SH', '贵州茅台']]);
  assert.deepEqual(seatSwitches, []);

  // 点击外部自动收起
  doc.dispatch('click', { target: {} }, true);
  assert.equal(fCtl.getExpandedHoldingsAgentId(), '');
  assert.doesNotMatch(zxHoldSlot.innerHTML, /aa-sp-hold-pop/);

  // 再次展开后按 Escape 收起
  zxUnit.dispatch('click', { target: fakePillTarget, preventDefault() {}, stopPropagation() {} });
  assert.equal(fCtl.getExpandedHoldingsAgentId(), 'zx');
  doc.dispatch('keydown', { key: 'Escape' });
  assert.equal(fCtl.getExpandedHoldingsAgentId(), '');

  fCtl.destroy();
});

test('A-4: locks single-line fixed-height HUD & constant time slot, unifies multi-pet foot clocks, supports Alt peek-through with blur self-heal, and docks pets to bottom', async () => {
  // 1. 顶栏定高不折行与固定宽度时间槽（动画态 vs 静止态结构稳定不增删外层流式徽章）
  assert.match(SPECTATE_CSS, /html\[data-aa-spectate="1"\] \.sim-hud:not\(\[hidden\]\)\{[^}]*flex-wrap:nowrap;height:44px;min-height:44px;max-height:44px/);
  assert.match(SPECTATE_CSS, /\.aa-sp-hud-mid\{[^}]*flex-wrap:nowrap;white-space:nowrap/);
  assert.match(SPECTATE_CSS, /\.aa-sp-hm-slot\{[^}]*box-sizing:border-box;width:calc\(12\.6ch \+ 16px\);flex:0 0 calc\(12\.6ch \+ 16px\)[^}]*font-variant-numeric:tabular-nums/);

  const baseModel = {
    agentId: 'xq', agentName: '狙击游资猫超长名字测试', replayUid: 'r1',
    control: { paused: false, pace: 'normal' },
    simSession: { as_of_date: '20261204', as_of_time: '10:30:00', day_index: 1, campaign_days: 5 },
    feedItems: [],
    peerReplays: [{ agent_id: 'xq' }, { agent_id: 'zx' }],
  };
  const hudIdle = buildSpectateHudMidHtml({ ...baseModel, animating: false, targetTimeHm: '' });
  const hudAnim = buildSpectateHudMidHtml({ ...baseModel, animating: true, targetTimeHm: '10:45' });
  assert.match(hudIdle, /class="aa-sp-hm-slot"/);
  assert.match(hudAnim, /class="aa-sp-hm-slot is-evo"/);
  assert.match(hudAnim, /→10:45/);

  // 2. 多宠脚底时钟统一格式：同日同步统一显示 HH:MM；一旦出现跨日或进度相差 >=30 分钟，全场统一带 D{day} HH:MM（杜绝有的带 D1 有的不带）
  assert.equal(isClockDesynced(1, '10:30', 1, '10:45'), false);
  assert.equal(isClockDesynced(1, '10:00', 1, '10:35'), true);
  assert.equal(isClockDesynced(2, '09:35', 1, '14:50'), true);
  assert.equal(formatSpectateFighterClock(1, '10:30', 1, '10:45'), '10:30');
  assert.equal(formatSpectateFighterClock(2, '09:35', 1, '14:50'), 'D2 09:35');

  const syncedFighters = normalizeSpectateFighters({
    agentId: 'xq', replayUid: 'r1',
    simSession: { as_of_date: '20261204', as_of_time: '10:30:00', day_index: 1 },
    peerReplays: [
      { agent_id: 'xq', name: '小乔', replay_uid: 'r1', day_index: 1, sim_time: '10:30' },
      { agent_id: 'zx', name: '知夏', replay_uid: 'r2', day_index: 1, sim_time: '10:20' },
    ],
  });
  assert.match(syncedFighters[0].bodyHtml, />10:30<\/span>/);
  assert.match(syncedFighters[1].bodyHtml, />10:20<\/span>/);

  const crossDayHtml = renderSpectateFightersHtml({
    agentId: 'xq', replayUid: 'r1',
    simSession: { as_of_date: '20261205', as_of_time: '09:35:00', day_index: 2 },
    peerReplays: [
      { agent_id: 'xq', name: '小乔', replay_uid: 'r1', day_index: 2, sim_time: '09:35' },
      { agent_id: 'zx', name: '知夏', replay_uid: 'r2', day_index: 1, sim_time: '14:50' },
    ],
  });
  assert.match(crossDayHtml, />D2 09:35<\/span>/, '跨日时主视角同步补齐 D2 前缀，不再出现一只带 D1 一只裸时间');
  assert.match(crossDayHtml, />D1 14:50<\/span>/);

  // 3. 按住 Alt 键半透明穿透看图 + Alt+Tab 切窗失焦自动复原 + 顶栏 ⋯ 菜单「🐾 桌宠贴底归位」
  const menuHtml = buildSpectatePopoverHtml({ ...baseModel, menuOpen: true });
  assert.match(menuHtml, /data-sp-act="dock-pets-bottom"/);
  assert.match(menuHtml, /🐾 桌宠贴底归位/);

  const { win, doc, badgeEl } = makeMiniEnv();
  const storeObj = {};
  const posStorage = {
    getItem: (k) => storeObj[k] || null,
    setItem: (k, v) => { storeObj[k] = String(v); },
    removeItem: (k) => { delete storeObj[k]; },
  };
  const ctl = createSpectateOverlayController({
    win, doc, storage: null, posStorage,
    setTimer: () => 1, clearTimer: () => {}, setTick: () => 2, clearTick: () => {},
  });
  await ctl.start({
    agentId: 'xq', agentName: '狙击游资猫超长名字测试', replayUid: 'r1', cursorSeq: 1,
    simSession: { session_id: 'r1', as_of_date: '20261204', as_of_time: '10:30:00', day_index: 1, campaign_days: 5, positions: [] },
    peerReplays: [
      { agent_id: 'xq', name: '小乔', replay_uid: 'r1', day_index: 1, sim_time: '10:30' },
      { agent_id: 'zx', name: '知夏', replay_uid: 'r2', day_index: 1, sim_time: '10:30' },
    ],
  });
  assert.equal(badgeEl.textContent, '🎥 实况观战', '左上角徽章精简不拼接超长宠物名防穿模');

  const fCtl = ctl.getFightersController();
  const fRoot = fCtl.getElement();
  doc.dispatch('keydown', { key: 'Alt', altKey: true });
  assert.equal(ctl.getState().altPeek, true);
  assert.equal(fRoot.classList.contains('is-alt-peek'), true);
  assert.equal(doc.documentElement.getAttribute('data-aa-pet-peek'), '1');

  // 模拟 Alt+Tab 窗口 blur 未收到 keyup -> 自动自愈解除半透明穿透
  win.dispatch('blur');
  assert.equal(ctl.getState().altPeek, false);
  assert.equal(fRoot.classList.contains('is-alt-peek'), false);
  assert.equal(doc.documentElement.getAttribute('data-aa-pet-peek'), null);

  // 将宠物拖到屏幕中部挡图后，点击 ⋯ 菜单中的「🐾 桌宠贴底归位」一键回到安全底边
  const pet0 = fRoot.children[0];
  pet0.dispatch('pointerdown', { button: 0, pointerId: 9, clientX: 900, clientY: 660, preventDefault() {} });
  pet0.dispatch('pointermove', { pointerId: 9, buttons: 1, clientX: 500, clientY: 260 });
  pet0.dispatch('pointerup', { pointerId: 9, clientX: 500, clientY: 260 });
  assert.ok(fCtl.getUnitPositions().xq.y < 400, '拖拽后宠物位于屏幕中部');

  ctl.getElement().dispatch('click', {
    target: { closest: (sel) => (sel === '[data-sp-act]' ? { disabled: false, getAttribute: (k) => (k === 'data-sp-act' ? 'dock-pets-bottom' : null) } : null) },
  });
  const resetPos = fCtl.getUnitPositions();
  assert.equal(resetPos.xq.y, 800 - 108 - 26, '一键贴底归位到底部安全区');
  assert.equal(resetPos.zx.y, 800 - 108 - 26);
  assert.ok(Math.abs(resetPos.xq.x - resetPos.zx.x) >= 120);

  await ctl.exitSpectate({ stopCampaign: false, silent: true });
  ctl.destroy();
});
