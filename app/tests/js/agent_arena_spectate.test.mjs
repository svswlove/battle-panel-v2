// app/tests/js/agent_arena_spectate.test.mjs · 全站 AI 伴飞观战浮层、握手弹窗与防误触护栏单测
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { renderSpectateHandshakeModal } from '../../plugins/agent_arena/frontend/spectate_handshake.js';
import {
  buildEvolutionFrames,
  buildSpectateDockHtml,
  computeTradingProgressPct,
  createSpectateOverlayController,
  isOrderMutationRequest,
  LS_SPECTATE_POS_KEY,
  MAX_BUBBLES,
} from '../../plugins/agent_arena/frontend/spectate_overlay.js';
import { nextSpectatePace } from '../../plugins/agent_arena/frontend/spectate_overlay_view.js';
import { MAX_OVERHEAD_BUBBLES } from '../../plugins/agent_arena/frontend/spectate_multi_bubbles.js';
import {
  PET_CARD_CSS,
  buildPetCardHtml,
  buildPetCardModel,
  computePetAssetBars,
  computePetCardPos,
  createSpectatePetCardController,
} from '../../plugins/agent_arena/frontend/spectate_pet_card.js';
import { createCompanionOverlayController } from '../../plugins/agent_arena/frontend/companion_overlay.js';
import { normalizeIntradayPayload } from '../../plugins/kline/frontend/v2/chart_intraday.js';
import { sliceIntradayAtTime, synthesizeDayBarFromPoints } from '../../plugins/kline/frontend/v2/replay_tween.js';
import { buildSeries as buildIndexGridSeries } from '../../plugins/intraday/frontend/indexgrid_calc.js';

function makeFakeElement(tag, doc) {
  const listeners = new Map();
  const children = [];
  const attrs = new Map();
  const el = {
    tagName: String(tag || 'DIV').toUpperCase(),
    id: '',
    className: '',
    hidden: false,
    disabled: false,
    textContent: '',
    value: '',
    style: {},
    dataset: {},
    classList: {
      _set: new Set(),
      add(c) { this._set.add(c); el.className = Array.from(new Set([...String(el.className || '').split(/\s+/), c])).filter(Boolean).join(' '); },
      remove(c) { this._set.delete(c); el.className = String(el.className || '').split(/\s+/).filter((x) => x && x !== c).join(' '); },
      toggle(c, on) { if (on === undefined ? !this._set.has(c) : on) this.add(c); else this.remove(c); },
    },
    parentNode: null,
    children,
    set innerHTML(v) {
      this._html = String(v || '');
      children.length = 0;
    },
    get innerHTML() {
      if (children.length > 0) return children.map((c) => c.outerHTML || c.innerHTML || '').join('');
      return this._html || '';
    },
    get outerHTML() {
      const tagLower = el.tagName.toLowerCase();
      const attrParts = [];
      if (el.id) attrParts.push(`id="${el.id}"`);
      if (el.className) attrParts.push(`class="${el.className}"`);
      for (const [k, v] of attrs.entries()) {
        if (k !== 'id' && k !== 'class') attrParts.push(`${k}="${v}"`);
      }
      if (el.hidden) attrParts.push('hidden');
      const head = attrParts.length ? `<${tagLower} ${attrParts.join(' ')}>` : `<${tagLower}>`;
      return `${head}${el.innerHTML || el.textContent || ''}</${tagLower}>`;
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); },
    appendChild(ch) {
      if (ch.parentNode) {
        const oldIdx = ch.parentNode.children.indexOf(ch);
        if (oldIdx >= 0) ch.parentNode.children.splice(oldIdx, 1);
      }
      ch.parentNode = el;
      children.push(ch);
      return ch;
    },
    insertBefore(ch, ref) {
      if (!ref) return el.appendChild(ch);
      if (ch.parentNode) {
        const oldIdx = ch.parentNode.children.indexOf(ch);
        if (oldIdx >= 0) ch.parentNode.children.splice(oldIdx, 1);
      }
      ch.parentNode = el;
      const refIdx = children.indexOf(ref);
      if (refIdx >= 0) children.splice(refIdx, 0, ch);
      else children.push(ch);
      return ch;
    },
    remove() {
      if (!el.parentNode) return;
      const idx = el.parentNode.children.indexOf(el);
      if (idx >= 0) el.parentNode.children.splice(idx, 1);
      el.parentNode = null;
    },
    addEventListener(type, fn, cap) {
      const k = `${type}:${Boolean(cap)}`;
      if (!listeners.has(k)) listeners.set(k, []);
      listeners.get(k).push(fn);
    },
    removeEventListener(type, fn, cap) {
      const k = `${type}:${Boolean(cap)}`;
      const arr = listeners.get(k) || [];
      const idx = arr.indexOf(fn);
      if (idx >= 0) arr.splice(idx, 1);
    },
    dispatch(type, evObj, cap = false) {
      const arr = (listeners.get(`${type}:${Boolean(cap)}`) || []).slice();
      for (const fn of arr) fn(evObj);
    },
    querySelector(sel) {
      if (sel === '[data-sim-act="exit"]') return el._exitBtn || null;
      if (sel === '.sim-hud-badge') return el._badgeEl || null;
      return null;
    },
  };
  el._doc = doc;
  return el;
}

function makeFakeEnv(pollQueue, controlLog) {
  const docListeners = new Map();
  const dispatchedEvents = [];
  const docEl = makeFakeElement('HTML', null);
  const head = makeFakeElement('HEAD', null);
  const body = makeFakeElement('BODY', null);
  const hud = makeFakeElement('DIV', null);
  hud.id = 'sim-chrono-hud';
  const exitBtn = makeFakeElement('BUTTON', null);
  exitBtn.textContent = '⏏ 返回实盘';
  const badgeEl = makeFakeElement('SPAN', null);
  badgeEl.textContent = 'REPLAY';
  hud._exitBtn = exitBtn;
  hud._badgeEl = badgeEl;

  const doc = {
    documentElement: docEl,
    head,
    body,
    visibilityState: 'visible',
    createElement: (t) => makeFakeElement(t, doc),
    getElementById: (id) => (id === 'sim-chrono-hud' ? hud : head.children.find((c) => c.id === id) || body.children.find((c) => c.id === id) || null),
    addEventListener(type, fn, cap) {
      const k = `${type}:${Boolean(cap)}`;
      if (!docListeners.has(k)) docListeners.set(k, []);
      docListeners.get(k).push(fn);
    },
    removeEventListener(type, fn, cap) {
      const k = `${type}:${Boolean(cap)}`;
      const arr = docListeners.get(k) || [];
      const idx = arr.indexOf(fn);
      if (idx >= 0) arr.splice(idx, 1);
    },
    dispatchCaptureClick(target) {
      let stopped = false;
      const ev = {
        target,
        preventDefault() {},
        stopPropagation() { stopped = true; },
        stopImmediatePropagation() { stopped = true; },
      };
      for (const fn of (docListeners.get('click:true') || []).slice()) {
        fn(ev);
        if (stopped) break;
      }
      return stopped;
    },
    dispatch(type, ev) {
      for (const fn of (docListeners.get(`${type}:false`) || []).slice()) fn(ev);
    },
    dispatchEvent(ev) {
      dispatchedEvents.push({ type: ev.type, detail: ev.detail });
      return true;
    },
  };

  let curReplay = null;
  const shellCalls = [];
  const simShell = {
    isReplay: () => Boolean(curReplay),
    getSession: () => curReplay,
    enterReplay(s) { curReplay = { ...s }; shellCalls.push(['enterReplay', s.as_of_time]); },
    updateSession(s, opts) { curReplay = { ...s }; shellCalls.push(['updateSession', s.as_of_time, Boolean(opts?.silent)]); },
    async exitReplay(o) { curReplay = null; shellCalls.push(['exitReplay', Boolean(o?.notifyBackend)]); },
    registerHotkeyHandler(_prio, h) {
      shellCalls.push(['registerHotkey']);
      simShell._hotkey = h;
      return () => { simShell._hotkey = null; shellCalls.push(['unregisterHotkey']); };
    },
  };

  let apiHitCount = 0;
  const rawBackendFetch = async (input, init) => {
    const url = typeof input === 'string' ? input : input.url;
    const method = String(init?.method || 'GET').toUpperCase();
    if (url.includes('/spectate/poll')) {
      const next = pollQueue.shift() || { ok: true, cursor_seq: 99, feed_items: [], bubble_items: [] };
      return new Response(JSON.stringify(next), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    if (url.includes('/spectate/control')) {
      const b = JSON.parse(init?.body || '{}');
      controlLog.push(b);
      return new Response(JSON.stringify({ ok: true, control: { spectate_active: b.spectate_active ?? true, paused: Boolean(b.paused), pace: b.pace || 'normal' } }), { status: 200 });
    }
    apiHitCount += 1;
    return new Response(JSON.stringify({ ok: true, method, url, hit: apiHitCount }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  };

  const win = {
    location: { origin: 'http://127.0.0.1:8810' },
    __v2SimShell: simShell,
    fetch: rawBackendFetch,
  };

  return { win, doc, hud, exitBtn, badgeEl, shellCalls, dispatchedEvents, rawBackendFetch, getApiHitCount: () => apiHitCount };
}

test('renderSpectateHandshakeModal renders waiting, awake, and connected stages cleanly', () => {
  const wHtml = renderSpectateHandshakeModal({
    stage: 'waiting', agentName: '小乔', campaignTitle: '满血五日', blindMode: true, copied: true, startedMs: 1000, nowMs: 6000, text: 'prompt',
  });
  assert.match(wHtml, /正在等待「小乔」连接战役房间/);
  assert.match(wHtml, /等待 5s/);
  assert.match(wHtml, /防背题盲测/);

  const cHtml = renderSpectateHandshakeModal({
    stage: 'connected', agentName: '小乔', campaignTitle: '满血五日', copied: true, text: 'prompt',
  });
  assert.match(cHtml, /「小乔」已连接就位/);
  assert.match(cHtml, /立即进入全景跟看/);
});

test('isOrderMutationRequest blocks manual trading mutations while allowing read and arena control endpoints', () => {
  const origin = 'http://127.0.0.1:8810';
  assert.equal(isOrderMutationRequest('/api/order/place', { method: 'POST' }, origin), true);
  assert.equal(isOrderMutationRequest('/api/condition/add', { method: 'POST' }, origin), true);
  assert.equal(isOrderMutationRequest('/api/p/sim/universe/tm_1/order', { method: 'POST' }, origin), true);
  assert.equal(isOrderMutationRequest('/api/p/sim/universe/tm_1/cond_order', { method: 'POST' }, origin), true);
  assert.equal(isOrderMutationRequest('/api/p/sim/universe/tm_1', { method: 'GET' }, origin), false);
  assert.equal(isOrderMutationRequest('/api/p/agent_arena/seats/xq/spectate/control', { method: 'POST' }, origin), false);
  assert.equal(isOrderMutationRequest('/api/p/agent_arena/seats/xq/lifeline', { method: 'POST' }, origin), false);
});

test('spectate overlay enters replay, syncs advancing clock & bubbles, blocks manual orders, and exits without stopping agent campaign', async () => {
  const controlLog = [];
  const pollQueue = [
    {
      ok: true,
      cursor_seq: 5,
      blind_mode: true,
      control: { spectate_active: true, paused: false, pace: 'normal' },
      sim_session: { session_id: 'tm_xq_1', as_of_date: '20261201', as_of_time: '09:45:00', day_index: 1, campaign_days: 3, equity: 101500, return_pct: 1.5, position_count: 1, positions: [{ ts_code: '300308.SZ', name: '中际旭创', pnl_pct: 2.3, stop_loss_1r: 103.5 }] },
      agent_status: { icon: '🔥', label: '拍板买入', thought: '中际旭创(300308) 放量突破分时均线', ts_code: '300308.SZ', stock_name: '中际旭创', blind_translated: true },
      feed_items: [{ seq: 2, sim_time: '09:45', icon: '🔥', kind: '拍板买入', ts_code: '300308.SZ', stock_name: '中际旭创', thought: '先上2成仓试错' }],
      bubble_items: [
        { seq: 1, sim_time: '09:31', icon: '🔭', kind: '主线扫描', tone: 'dim', thought: '思考1' },
        { seq: 2, sim_time: '09:35', icon: '⚖️', kind: '横向对比', tone: 'accent', thought: '思考2' },
        { seq: 3, sim_time: '09:40', icon: '🚫', kind: '淘汰备选', tone: 'warn', thought: '思考3' },
        { seq: 4, sim_time: '09:45', icon: '🔥', kind: '拍板买入', tone: 'up', ts_code: '300308.SZ', stock_name: '中际旭创', thought: '中际旭创卡位更强', blind_translated: true },
      ],
    },
  ];
  const { win, doc, hud, exitBtn, badgeEl, shellCalls, dispatchedEvents, getApiHitCount } = makeFakeEnv(pollQueue, controlLog);
  const timers = new Map();
  let nextTid = 1;
  const ctl = createSpectateOverlayController({
    win,
    doc,
    storage: null,
    setTimer: (fn, ms) => { const id = nextTid++; timers.set(id, { fn, ms }); return id; },
    clearTimer: (id) => timers.delete(id),
    setTick: () => 777,
    clearTick: () => {},
  });

  await ctl.start({
    agentId: 'xiaoqiao',
    agentName: '小乔',
    replayUid: 'tm_xq_1',
    cursorSeq: 1,
    simSession: { session_id: 'tm_xq_1', as_of_date: '20261201', as_of_time: '08:30:00', day_index: 1, campaign_days: 3, equity: 100000, return_pct: 0, position_count: 0, positions: [] },
    autoJumpCard: 'intraday.main',
  });

  assert.equal(ctl.getState().active, true);
  assert.deepEqual(shellCalls[0], ['enterReplay', '08:30:00']);
  assert.equal(doc.documentElement.getAttribute('data-aa-spectate'), '1');
  assert.equal(exitBtn.textContent, '🚪 退出观战');
  assert.equal(badgeEl.textContent, '🎥 实况观战');
  assert.match(badgeEl.getAttribute('title') || '', /小乔/);
  assert.equal(dispatchedEvents.some((e) => e.type === 'panel:open-card' && e.detail.cardId === 'intraday.main'), true);

  // 1s 轮询收到目标时刻 09:45 -> 双钟解耦追帧启动（不一步硬跳，逐帧静默流逝 + 按分钟卡点释放气泡）
  await ctl.pollOnce();
  assert.equal(ctl.getState().animating, true);
  assert.equal(ctl.getState().bubblesCount, 0);

  let sawEarlyBubbleBeforeFinal = false;
  let slotNodeAt0935 = null;
  for (let step = 0; step < 30 && ctl.getState().animating; step += 1) {
    const frameEntry = [...timers.entries()].find(([, v]) => v.ms < 1000);
    assert.ok(frameEntry, 'expected scheduled evolution frame timer');
    timers.delete(frameEntry[0]);
    frameEntry[1].fn();
    if (ctl.getState().displayTime === '09:35:00' && ctl.getState().rawBubblesCount === 2) {
      sawEarlyBubbleBeforeFinal = true;
      assert.equal(ctl.getState().bubblesCount, 1, '同宠多条动态聚合为单一固定席位卡');
      slotNodeAt0935 = ctl.getElement().children[0].children[0];
    }
  }
  assert.equal(sawEarlyBubbleBeforeFinal, true, '09:31 与 09:35 气泡应在动画走到 09:35 时精准弹出，而 09:45 买单气泡尚未提前抢跑');
  assert.equal(ctl.getState().animating, false);
  assert.equal(ctl.getState().displayTime, '09:45:00');
  assert.equal(shellCalls.filter((c) => c[0] === 'updateSession' && c[2] === true).length > 5, true, '中间帧使用 silent:true 避免全站请求风暴');
  assert.equal(shellCalls.some((c) => c[0] === 'updateSession' && c[1] === '09:45:00' && c[2] === false), true, '终帧正式触发一次全局时钟同步');
  assert.equal(ctl.getState().bubblesCount, 1);
  assert.equal(ctl.getState().rawBubblesCount, 4);
  assert.equal(ctl.getElement().children[0].children[0], slotNodeAt0935, '同宠席位卡就地更新 DOM 节点，不销毁重建防闪烁');
  assert.match(ctl.getElement().children[0].innerHTML, /中际旭创卡位更强/);
  assert.match(ctl.getElement().children[0].innerHTML, /另有 3 条近期动态/);
  assert.match(ctl.getElement().children[0].innerHTML, /盲测还原/);

  // 验证回放快照缓存：重复请求同一时刻的只读页面接口直接秒回内存缓存，不重复打后端防切页转圈
  const hitsBeforeCacheTest = getApiHitCount();
  const rCat1 = await (await win.fetch('/api/p/sector/catalog')).json();
  const rCat2 = await (await win.fetch('/api/p/sector/catalog')).json();
  assert.equal(rCat1.hit, rCat2.hit);
  assert.equal(getApiHitCount() - hitsBeforeCacheTest <= 1, true);

  // 观战期间浏览器手工下单请求被 409 拦截，只读请求正常放行
  const blockedOrder = await win.fetch('/api/order/place', { method: 'POST', body: '{}' });
  assert.equal(blockedOrder.status, 409);
  const okRead = await win.fetch('/api/p/sim/universe/tm_xq_1', { method: 'GET' });
  assert.equal(okRead.status, 200);

  // 点击顶部 HUD 的「退出观战」按钮 -> 捕获阶段安全拦截，exitReplay(notifyBackend: false) 不误杀后台战役
  const fakeClickTarget = {
    closest(sel) {
      if (sel === '[data-sim-act="exit"]') return { closest: (s2) => (s2 === '.sim-hud' ? hud : null) };
      return null;
    },
  };
  const intercepted = doc.dispatchCaptureClick(fakeClickTarget);
  assert.equal(intercepted, true);
  await new Promise((r) => setTimeout(r, 10));

  assert.equal(ctl.getState().active, false);
  assert.equal(shellCalls.some((c) => c[0] === 'exitReplay' && c[1] === false), true);
  assert.equal(exitBtn.textContent, '⏏ 返回实盘');
  assert.equal(doc.documentElement.getAttribute('data-aa-spectate'), null);

  ctl.destroy();
  assert.equal(timers.size, 0);
});

test('cross-day 08:30 pre_open_pending renders baseline cleanly and replay_tween slices K-line & intraday frames smoothly', () => {
  // 1. 跨日 08:30 盘前无分时点与竞价点时，K线分时与盘中九宫格均识别为合法盘前待开盘态，不再报「数据不可用」
  const preOpenPayload = {
    ok: true,
    code: '300308.SZ',
    date: '20261202',
    pre_close: 115.5,
    prev_close: 115.5,
    pre_open_pending: true,
    auction: [],
    points: [],
  };
  const kSer = normalizeIntradayPayload(preOpenPayload);
  assert.equal(kSer.ok, true);
  assert.equal(kSer.preOpenWait, true);
  assert.equal(kSer.preClose, 115.5);

  const igSer = buildIndexGridSeries(preOpenPayload);
  assert.equal(igSer.ok, true);
  assert.equal(igSer.preOpen, true);
  assert.equal(igSer.lastClose, 115.5);
  assert.equal(igSer.lastPct, 0);

  // 2. 追帧时间轴跳过盘前与午休空白分钟，保留竞价/开盘与盘中连续分钟
  const frames = buildEvolutionFrames('08:30:00', '09:33:00', 'normal');
  assert.deepEqual(frames, ['09:15:00', '09:20:00', '09:25:00', '09:30:00', '09:31:00', '09:32:00', '09:33:00']);
  const lunchFrames = buildEvolutionFrames('11:29:00', '13:02:00', 'normal');
  assert.deepEqual(lunchFrames, ['11:30:00', '13:01:00', '13:02:00']);

  // 3. 本地帧切片与日K高低收量逐帧生长
  const fullIntra = {
    ok: true,
    date: '20261202',
    pre_close: 100.0,
    auction: [{ t: '20261202 09:25:00', price: 101.0, volume: 500 }],
    points: [
      { t: '09:30', open: 101.0, high: 101.0, low: 101.0, close: 101.0, volume: 0, amount: 0 },
      { t: '09:31', open: 101.0, high: 102.5, low: 100.8, close: 102.2, volume: 1200, amount: 122000 },
      { t: '09:32', open: 102.2, high: 103.8, low: 102.0, close: 103.5, volume: 1800, amount: 185000 },
    ],
  };
  const s0830 = sliceIntradayAtTime(fullIntra, '08:30');
  assert.equal(s0830.pre_open_pending, true);
  assert.equal(s0830.points.length, 0);

  const s0931 = sliceIntradayAtTime(fullIntra, '09:31');
  assert.equal(s0931.points.length, 2);
  const bar0931 = synthesizeDayBarFromPoints('20261202', s0931.points);
  assert.deepEqual(bar0931, { t: '20261202', t8: '20261202', o: 101.0, h: 102.5, l: 100.8, c: 102.2, v: 1200, amount: 122000 });

  const s0932 = sliceIntradayAtTime(fullIntra, '09:32');
  const bar0932 = synthesizeDayBarFromPoints('20261202', s0932.points);
  assert.equal(bar0932.h, 103.8);
  assert.equal(bar0932.c, 103.5);
  assert.equal(bar0932.v, 3000);
});

test('frameless battle pet dock renders overhead bubble, slim single bar, overflow menu, and cycles pace', () => {
  assert.equal(nextSpectatePace('slow'), 'normal');
  assert.equal(nextSpectatePace('normal'), 'fast');
  assert.equal(nextSpectatePace('fast'), 'slow');

  const html = buildSpectateDockHtml({
    agentId: 'xiaoqiao',
    agentName: '小乔',
    replayUid: 'tm_1',
    minimized: false,
    menuOpen: false,
    feedOpen: false,
    lifelineOpen: false,
    control: { paused: false, pace: 'normal' },
    lifeline: { remaining: 1 },
    simSession: { as_of_date: '20261201', as_of_time: '09:35:00', day_index: 1, campaign_days: 5, equity: 100500, return_pct: 0.5, positions: [] },
    agentStatus: { icon: '🔭', label: '扫描中', thought: '观察半导体板块强弱' },
    peerReplays: [
      { agent_id: 'xiaoqiao', name: '小乔', replay_uid: 'tm_1', return_pct: 0.5 },
      { agent_id: 'diaochan', name: '貂蝉', replay_uid: 'tm_2', return_pct: 1.8 },
    ],
    feedItems: [{ seq: 1, sim_time: '09:35', icon: '🔭', kind: '扫描', detail: '板块' }],
  });
  assert.match(html, /aa-sp-overhead/);
  assert.match(html, /观察半导体板块强弱/);
  assert.match(html, /data-sp-act="cycle-pace"/);
  assert.match(html, /data-sp-act="toggle-menu"/);
  assert.match(html, /class="aa-sp-menu" hidden/);
  assert.doesNotMatch(html, /aa-sp-thought/);
  assert.doesNotMatch(html, /aa-sp-party-hd/);
});

test('spectate enterReplay uses silent mode on autoJumpCard and exitSpectate clears stuck stage-shield', async () => {
  const controlLog = [];
  const { win, doc } = makeFakeEnv([], controlLog);
  const removedClasses = [];
  const fakeShield = {
    hidden: false,
    classList: { remove: (c) => removedClasses.push(c) },
  };
  const origGetById = doc.getElementById;
  doc.getElementById = (id) => (id === 'stage-shield' ? fakeShield : origGetById(id));

  let enterOpts = null;
  let exitOpts = null;
  win.__v2SimShell.enterReplay = (s, o) => { enterOpts = o; };
  win.__v2SimShell.exitReplay = async (o) => { exitOpts = o; };

  const ctl = createSpectateOverlayController({
    win, doc, storage: null,
    setTimer: () => 1, clearTimer: () => {}, setTick: () => 2, clearTick: () => {},
  });
  await ctl.start({
    agentId: 'xiaoqiao', agentName: '小乔', replayUid: 'tm_s1', cursorSeq: 1,
    simSession: { session_id: 'tm_s1', as_of_date: '20261201', as_of_time: '09:30:00', day_index: 1, campaign_days: 2 },
    autoJumpCard: 'intraday.main',
  });
  assert.equal(enterOpts?.silent, true, 'enterReplay must be silent when autoJumpCard triggers selectCard');

  await ctl.exitSpectate({ stopCampaign: false, silent: true });
  assert.equal(exitOpts?.silent, true);
  assert.equal(fakeShield.hidden, true, 'exitSpectate must clear stuck #stage-shield overlay');
  assert.deepEqual(removedClasses, ['is-leaving']);
  ctl.destroy();
});

test('top #sim-chrono-hud mounts time progress bar, updates badge on pet switch, and split pets drag independently', async () => {
  assert.equal(computeTradingProgressPct('08:30:00', false), 0);
  assert.equal(computeTradingProgressPct('09:30:00', false), 4);
  assert.equal(computeTradingProgressPct('11:30:00', false), 52);
  assert.equal(computeTradingProgressPct('15:00:00', false), 100);

  const posStoreMap = new Map();
  const posStorage = {
    getItem: (k) => (posStoreMap.has(k) ? posStoreMap.get(k) : null),
    setItem: (k, v) => posStoreMap.set(k, String(v)),
    removeItem: (k) => posStoreMap.delete(k),
  };
  const pollQueue = [
    {
      ok: true,
      agent_id: 'zhixia',
      agent_name: '趋势跟随猫',
      watched_replay_uid: 'tm_zx_1',
      cursor_seq: 3,
      control: { spectate_active: true, paused: false, pace: 'normal' },
      sim_session: { session_id: 'tm_zx_1', as_of_date: '20261204', as_of_time: '11:30:00', day_index: 1, campaign_days: 5, equity: 505000, return_pct: 1.0, positions: [] },
      agent_status: { icon: '📈', label: '午盘确认', thought: '趋势主线缩量回踩承接良好' },
      peer_active_replays: [
        { agent_id: 'xiaoqiao', name: '狙击游资猫', replay_uid: 'tm_xq_1', chibi_skin: 'whale', day_index: 1, sim_time: '11:30', return_pct: 0.2, last_icon: '🔭', last_thought: '早盘分歧先看戏' },
        { agent_id: 'zhixia', name: '趋势跟随猫', replay_uid: 'tm_zx_1', chibi_skin: 'gemini', day_index: 1, sim_time: '11:30', return_pct: 1.0, last_icon: '📈', last_thought: '趋势主线缩量回踩承接良好' },
      ],
    },
  ];
  const { win, doc, hud, badgeEl } = makeFakeEnv(pollQueue, []);
  win.innerWidth = 1280;
  win.innerHeight = 800;
  const ctl = createSpectateOverlayController({
    win, doc, storage: null, posStorage,
    setTimer: () => 1, clearTimer: () => {}, setTick: () => 2, clearTick: () => {},
  });

  await ctl.start({
    agentId: 'xiaoqiao',
    agentName: '狙击游资猫',
    replayUid: 'tm_xq_1',
    cursorSeq: 2,
    simSession: { session_id: 'tm_xq_1', as_of_date: '20261204', as_of_time: '10:30:00', day_index: 1, campaign_days: 5, equity: 501000, return_pct: 0.2, positions: [] },
    peerReplays: [
      { agent_id: 'xiaoqiao', name: '狙击游资猫', replay_uid: 'tm_xq_1', chibi_skin: 'whale', day_index: 1, sim_time: '10:30', return_pct: 0.2, last_icon: '🔭', last_thought: '早盘分歧先看戏' },
      { agent_id: 'zhixia', name: '趋势跟随猫', replay_uid: 'tm_zx_1', chibi_skin: 'gemini', day_index: 1, sim_time: '10:30', return_pct: 1.0, last_icon: '📈', last_thought: '趋势主线承接稳' },
    ],
  });

  // 1. 顶部 #sim-chrono-hud 中部挂载时间进度条，且右下角弹出层默认隐藏无常驻底座
  const hudMid = ctl.getHudElement();
  assert.ok(hudMid && hudMid.parentNode === hud, 'HUD middle time progress bar must mount inside #sim-chrono-hud');
  assert.match(hudMid.innerHTML, /aa-sp-track/);
  assert.match(hudMid.innerHTML, /第1\/5日/);
  assert.match(hudMid.innerHTML, /10:30/);
  assert.equal(badgeEl.textContent, '🎥 实况观战');
  assert.match(badgeEl.getAttribute('title') || '', /狙击游资猫/);

  // 2. 两只参赛宠物分体渲染，坐标相互独立不重叠，且各自展示实时想法气泡
  const fCtl = ctl.getFightersController();
  const fRoot = fCtl.getElement();
  assert.equal(fRoot.children.length, 2);
  const pos0 = fCtl.getUnitPositions();
  assert.equal(Math.abs(pos0.xiaoqiao.x - pos0.zhixia.x) >= 120, true, 'Two split pets must start at separated X coordinates');
  assert.match(fRoot.children[1].children[0].innerHTML, /趋势主线承接稳/, 'Peer pet must display its own live thought bubble');

  // 3. 拖拽第 1 只宠物移动 (-180, -140) -> 坐标更新并持久化到 localStorage，且不会误触切换视角
  const pet1El = fRoot.children[0];
  pet1El.dispatch('pointerdown', { button: 0, pointerId: 11, clientX: 900, clientY: 650, preventDefault() {} });
  pet1El.dispatch('pointermove', { pointerId: 11, buttons: 1, clientX: 720, clientY: 510 });
  pet1El.dispatch('pointerup', { pointerId: 11, clientX: 720, clientY: 510 });
  const savedPos = JSON.parse(posStoreMap.get(LS_SPECTATE_POS_KEY) || '{}');
  assert.equal(savedPos.xiaoqiao.x, pos0.xiaoqiao.x - 180);
  assert.equal(savedPos.xiaoqiao.y, pos0.xiaoqiao.y - 140);
  assert.equal(ctl.getState().agentId, 'xiaoqiao', 'Dragging a pet must not switch watched seat');

  // 4. 轻点第 2 只宠物（位移 0px） -> 秒切全景视角至「趋势跟随猫」，且顶部 HUD 徽章同步更新
  const pet2El = fRoot.children[1];
  pet2El.dispatch('pointerdown', { button: 0, pointerId: 12, clientX: 600, clientY: 650, preventDefault() {} });
  pet2El.dispatch('pointerup', { pointerId: 12, clientX: 600, clientY: 650 });
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(ctl.getState().agentId, 'zhixia');
  assert.equal(badgeEl.textContent, '🎥 实况观战');
  assert.match(badgeEl.getAttribute('title') || '', /趋势跟随猫/);

  // 5. 退出观战干净移除顶栏中部进度条并隐藏分体战宠层
  await ctl.exitSpectate({ stopCampaign: false, silent: true });
  assert.equal(hudMid.parentNode, null);
  assert.equal(fRoot.hidden, true);
  ctl.destroy();
});

test('pet detail card anchors above pet, flips below near top, clamps to viewport, and builds compact asset/position/op sections', () => {
  const above = computePetCardPos({ left: 900, top: 620, width: 112, height: 108, right: 1012, bottom: 728 }, 1280, 800, 256, 236);
  assert.equal(above.placement, 'above');
  assert.equal(above.x, 828);
  assert.equal(above.y, 376);
  const flipped = computePetCardPos({ left: 1200, top: 10, width: 112, height: 108, right: 1312, bottom: 118 }, 1280, 800, 256, 236);
  assert.equal(flipped.placement, 'below');
  assert.equal(flipped.x, 1016);
  assert.equal(flipped.y, 126);
  const leftClamp = computePetCardPos({ left: 10, top: 500, width: 112, height: 108, right: 122, bottom: 608 }, 1280, 800, 256, 236);
  assert.equal(leftClamp.x, 8);

  const bars = computePetAssetBars({ equity: 101100, cash: 78000, frozen_cash: 0, positions: [{ qty: 200, available_qty: 0, market_value: 23100 }] });
  assert.equal(bars.sellablePct, 0);
  assert.equal(bars.frozenPct, 22.8);
  assert.equal(bars.availPct, 77.2);
  const emptyBars = computePetAssetBars({ equity: 0 });
  assert.deepEqual([emptyBars.sellablePct, emptyBars.frozenPct, emptyBars.availPct], [0, 0, 100]);

  const model = {
    agentId: 'xiaoqiao', agentName: '小乔', replayUid: 'tm_self',
    simSession: {
      as_of_time: '09:45:00', day_index: 1, equity: 101100, cash: 78000, frozen_cash: 0, return_pct: 1.1, day_pnl_pct: 0.6,
      positions: [{ ts_code: '300308.SZ', name: '中际旭创', qty: 200, available_qty: 0, market_value: 23100, last_price: 115.5, pnl_pct: 5.0, stop_loss_1r: 103.5 }],
    },
    peerReplays: [
      { agent_id: 'xiaoqiao', name: '小乔', replay_uid: 'tm_self', chibi_skin: 'whale' },
      {
        agent_id: 'zhixia', name: '趋势跟随猫', replay_uid: 'tm_zx', chibi_skin: 'gemini', day_index: 2, sim_time: '10:15',
        equity: 205000, cash: 50000, frozen_cash: 25000, return_pct: 2.5, day_pnl_pct: -0.4,
        positions: [{ ts_code: '300502.SZ', name: '新易盛', qty: 100, available_qty: 100, market_value: 80000, last_price: 80, pnl_pct: -1.25, stop_loss_1r: 76 }],
        recent_ops: [
          { sim_time: '10:05', side: 'SELL', ts_code: '300308.SZ', stock_name: '中际旭创', reason: '冲高止盈落袋' },
          { sim_time: '09:50', side: 'BUY', ts_code: '300502.SZ', stock_name: '新易盛', reason: '放量突破分时均线先试错' },
        ],
      },
    ],
    feedItems: [],
  };
  const peerData = buildPetCardModel(model, 'zhixia', 'tm_zx');
  assert.equal(peerData.isCur, false);
  const pb = computePetAssetBars(peerData);
  assert.equal(pb.sellablePct, 39);
  assert.equal(pb.frozenPct, 12.2);
  assert.equal(pb.availPct, 48.8);
  const peerHtml = buildPetCardHtml(peerData);
  assert.match(peerHtml, /趋势跟随猫/);
  assert.match(peerHtml, /aa-sp-pc-posbar-seg is-sellable/);
  assert.match(peerHtml, /aa-sp-pc-posbar-seg is-frozen/);
  assert.match(peerHtml, /aa-sp-pc-posbar-seg is-avail/);
  assert.match(peerHtml, /data-sp-kline="300502\.SZ"/);
  assert.match(peerHtml, /止损5\.0%/);
  assert.match(peerHtml, /冲高止盈落袋/);
  assert.match(peerHtml, /data-sp-pc="switch"/);
  assert.match(peerHtml, /切到 TA 视角/);

  const curData = buildPetCardModel(model, 'xiaoqiao', 'tm_self');
  assert.equal(curData.isCur, true);
  const curHtml = buildPetCardHtml(curData);
  assert.match(curHtml, /T\+1/);
  assert.doesNotMatch(curHtml, /切到 TA 视角/);

  assert.match(PET_CARD_CSS, /\.aa-sp-pc-posbar-seg\.is-sellable/);
  assert.match(PET_CARD_CSS, /\.aa-sp-pc-posbar-seg\.is-frozen/);
  assert.match(PET_CARD_CSS, /\.aa-sp-pc-posbar-seg\.is-avail/);
  assert.match(PET_CARD_CSS, /max-height:calc\(100vh - 16px\);overflow:auto/);
  assert.doesNotMatch(PET_CARD_CSS, /#[0-9a-fA-F]{3,6}\b|rgba?\(/);

  // 新→旧排序、>4 截断、持仓占比 clamp 与 equity<=0 兑底
  const manyOps = [6, 5, 4, 3, 2, 1].map((n) => ({ sim_time: `09:${30 + n}`, side: n % 2 ? 'SELL' : 'BUY', ts_code: '300308.SZ', stock_name: '中际旭创', reason: `op${n}` }));
  const manyModel = { ...model, peerReplays: [{ ...model.peerReplays[1], recent_ops: manyOps }] };
  const manyData = buildPetCardModel(manyModel, 'zhixia', 'tm_zx');
  assert.deepEqual(manyData.recentOps.map((o) => o.reason), ['op6', 'op5', 'op4', 'op3']);
  const manyHtml = buildPetCardHtml(manyData);
  assert.match(manyHtml, /op6/);
  assert.doesNotMatch(manyHtml, /op2/);

  const noEqHtml = buildPetCardHtml(buildPetCardModel({
    agentId: 'zhixia', peerReplays: [{ ...model.peerReplays[1], equity: 0, cash: 0, frozen_cash: 0, positions: [{ ts_code: '300502.SZ', name: '新易盛', qty: 100, available_qty: 100, market_value: 0, last_price: 0, pnl_pct: -1.25 }] }],
  }, 'zhixia', 'tm_zx'));
  assert.match(noEqHtml, /<span class="aa-sp-pc-pw">—<\/span>/);

  // 当前席位从 feedItems 兼容回退取买卖操作，卖单不能被误判为买
  const feedModel = {
    ...model,
    feedItems: [
      { seq: 1, sim_time: '09:31', kind: '拍板买入', event_type: 'ORDER_SUBMIT', ts_code: '300308.SZ', stock_name: '中际旭创', thought: '首笔买入' },
      { seq: 2, sim_time: '09:40', kind: '果断卖出', event_type: 'ORDER_SUBMIT', ts_code: '300308.SZ', stock_name: '中际旭创', thought: '冲高卖出' },
      { seq: 3, sim_time: '09:41', kind: '卖出落袋', event_type: 'ORDER_FILL', side: 'SELL', ts_code: '300308.SZ', stock_name: '中际旭创', detail: '止盈落袋' },
      { seq: 4, sim_time: '09:42', kind: '布设保护条件单', ts_code: '300308.SZ', thought: '条件单不该出现' },
      { seq: 5, sim_time: '09:43', kind: '普通扫描', thought: '不算' },
    ],
  };
  const feedData = buildPetCardModel(feedModel, 'xiaoqiao', 'tm_self');
  assert.deepEqual(feedData.recentOps.map((o) => o.simTime), ['09:41', '09:40', '09:31']);
  assert.deepEqual(feedData.recentOps.map((o) => o.side), ['SELL', 'SELL', 'BUY']);
  const feedHtml = buildPetCardHtml(feedData);
  assert.match(feedHtml, /is-sell">卖/);
  assert.match(feedHtml, /is-buy">买/);
  assert.doesNotMatch(feedHtml, /条件单不该出现|不算/);

  // computePetAssetBars 对齐 dojo：available_qty 缺省=0、支持 available_cash、T0 分支、equity<=0 兑底
  const noAvail = computePetAssetBars({ equity: 100000, cash: 50000, positions: [{ qty: 100, market_value: 50000 }] });
  assert.equal(noAvail.sellablePct, 0);
  assert.equal(noAvail.frozenPct, 50);
  assert.equal(noAvail.availPct, 50);
  const t0 = computePetAssetBars({ equity: 100000, cash: 50000, t_plus_zero: true, positions: [{ qty: 100, available_qty: 0, market_value: 50000 }] });
  assert.equal(t0.sellablePct, 50);
  assert.equal(t0.frozenPct, 0);
  assert.equal(t0.availPct, 50);
  const withAvailCash = computePetAssetBars({ equity: 100000, cash: 60000, frozen_cash: 20000, available_cash: 35000, positions: [] });
  assert.equal(withAvailCash.frozenPct, 20);
  assert.equal(withAvailCash.availPct, 80);
});

test('pet detail card controller anchors above pet unit, switches seat or opens kline, refreshes on update and destroys cleanly', () => {
  const { win, doc } = makeFakeEnv([], []);
  win.innerWidth = 1280; win.innerHeight = 800;
  const opened = [];
  const switched = [];
  const ctl = createSpectatePetCardController({
    win, doc,
    onOpenKline: (c, n) => opened.push([c, n]),
    onSwitchSeat: (a, u) => switched.push([a, u]),
  });
  const anchor = makeFakeElement('DIV', doc);
  anchor.getBoundingClientRect = () => ({ left: 900, top: 620, width: 112, height: 108, right: 1012, bottom: 728 });
  const peer = {
    agent_id: 'zhixia', name: '趋势跟随猫', replay_uid: 'tm_zx', chibi_skin: 'gemini', day_index: 2, sim_time: '10:15',
    equity: 205000, cash: 50000, frozen_cash: 25000, return_pct: 2.5, day_pnl_pct: -0.4,
    positions: [{ ts_code: '300502.SZ', name: '新易盛', qty: 100, available_qty: 100, market_value: 80000, last_price: 80, pnl_pct: -1.25, stop_loss_1r: 76 }],
    recent_ops: [{ sim_time: '10:05', side: 'SELL', ts_code: '300308.SZ', stock_name: '中际旭创', reason: '冲高止盈落袋' }],
  };
  const model = { agentId: 'xiaoqiao', agentName: '小乔', replayUid: 'tm_self', simSession: { as_of_time: '10:30:00', equity: 500000, positions: [] }, peerReplays: [peer], feedItems: [] };
  assert.equal(ctl.open('zhixia', 'tm_zx', anchor, model), true);
  const card = ctl.getElement();
  assert.equal(card.hidden, false);
  assert.equal(card.style.left, '828px');
  assert.equal(card.style.top, '376px');
  assert.equal(card.getAttribute('data-placement'), 'above');
  assert.equal(ctl.isOpen(), true);

  card.dispatch('click', {
    target: { closest: (sel) => (sel === '[data-sp-kline]' ? { getAttribute: (k) => (k === 'data-sp-kline' ? '300502.SZ' : '新易盛') } : null) },
    preventDefault() {}, stopPropagation() {},
  });
  assert.deepEqual(opened, [['300502.SZ', '新易盛']]);
  assert.equal(card.hidden, true);

  ctl.open('zhixia', 'tm_zx', anchor, model);
  card.dispatch('click', {
    target: { closest: (sel) => (sel === '[data-sp-pc="switch"]' ? {} : null) },
    preventDefault() {}, stopPropagation() {},
  });
  assert.deepEqual(switched, [['zhixia', 'tm_zx']]);
  assert.equal(ctl.isOpen(), false);

  ctl.open('zhixia', 'tm_zx', anchor, model);
  const fresh = { ...model, peerReplays: [{ ...peer, equity: 999000 }] };
  ctl.update(fresh);
  assert.match(card.innerHTML, /999000/);

  ctl.open('zhixia', 'tm_zx', anchor, model);
  doc.dispatchCaptureClick({});
  assert.equal(card.hidden, true);
  ctl.open('zhixia', 'tm_zx', anchor, model);
  doc.dispatch('keydown', { key: 'Escape' });
  assert.equal(card.hidden, true);

  // 锚点已脱离 DOM 或尺寸归零时，自动关闭而不钉在左上角
  ctl.open('zhixia', 'tm_zx', anchor, model);
  assert.equal(card.hidden, false);
  anchor.isConnected = false;
  ctl.update(model);
  assert.equal(card.hidden, true);
  assert.equal(ctl.isOpen(), false);
  anchor.isConnected = true;
  const saveRect = anchor.getBoundingClientRect;
  anchor.getBoundingClientRect = () => ({ left: 0, top: 0, width: 0, height: 0, right: 0, bottom: 0 });
  assert.equal(ctl.open('zhixia', 'tm_zx', anchor, model), false);
  assert.equal(card.hidden, true);
  assert.equal(ctl.isOpen(), false);
  ctl.open('zhixia', 'tm_zx', anchor, model);
  assert.equal(card.hidden, true);
  anchor.getBoundingClientRect = saveRect;

  ctl.destroy();
  assert.equal(ctl.getElement(), null);
  assert.equal(doc.body.children.some((c) => c.id === 'aa-sp-pet-card'), false);
});

test('right-click on pet unit opens an anchored pet detail card instead of the global menu while ⋯ entry still works', async () => {
  const { win, doc } = makeFakeEnv([], []);
  win.innerWidth = 1280; win.innerHeight = 800;
  const posStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  let ledgerToggles = 0;
  const ctl = createSpectateOverlayController({
    win, doc, storage: null, posStorage,
    createSimLedgerPopover: () => ({ toggle() { ledgerToggles += 1; }, close() {}, destroy() {}, update() {}, isOpen: () => false }),
    setTimer: () => 1, clearTimer: () => {}, setTick: () => 2, clearTick: () => {},
  });
  const startCfg = {
    agentId: 'xiaoqiao', agentName: '狙击游资猫', replayUid: 'tm_xq_1', cursorSeq: 1,
    simSession: { session_id: 'tm_xq_1', as_of_date: '20261204', as_of_time: '10:30:00', day_index: 1, campaign_days: 5, equity: 501000, cash: 300000, frozen_cash: 0, return_pct: 0.2, day_pnl_pct: 0.1, positions: [] },
    peerReplays: [
      { agent_id: 'xiaoqiao', name: '狙击游资猫', replay_uid: 'tm_xq_1', chibi_skin: 'whale', day_index: 1, sim_time: '10:30', return_pct: 0.2, positions: [] },
      {
        agent_id: 'zhixia', name: '趋势跟随猫', replay_uid: 'tm_zx_1', chibi_skin: 'gemini', day_index: 2, sim_time: '10:15',
        equity: 205000, cash: 50000, frozen_cash: 25000, return_pct: 2.5, day_pnl_pct: -0.4,
        positions: [{ ts_code: '300502.SZ', name: '新易盛', qty: 100, available_qty: 100, market_value: 80000, last_price: 80, pnl_pct: -1.25, stop_loss_1r: 76 }],
        recent_ops: [{ sim_time: '10:05', side: 'SELL', ts_code: '300308.SZ', stock_name: '中际旭创', reason: '冲高止盈落袋' }],
      },
    ],
  };
  await ctl.start(startCfg);
  const fRoot = ctl.getFightersController().getElement();
  const peerEl = fRoot.children[1];
  const peerBody = peerEl.children[1];
  const baseLeft = parseFloat(peerEl.style.left) || 0;
  const baseTop = parseFloat(peerEl.style.top) || 0;
  const offX = 760 - baseLeft;
  const offY = 560 - baseTop;
  // 整列 unitEl 含头顶气泡槽（顶部 120px 是气泡），锚点必须用宠物本体 bodySlot
  peerEl.getBoundingClientRect = () => ({ left: baseLeft, top: baseTop - 120, width: 112, height: 280, right: baseLeft + 112, bottom: baseTop + 160 });
  peerBody.getBoundingClientRect = () => {
    const l = (parseFloat(peerEl.style.left) || 0) + offX;
    const t = (parseFloat(peerEl.style.top) || 0) + offY;
    return { left: l, top: t, width: 112, height: 108, right: l + 112, bottom: t + 108 };
  };
  peerEl.dispatch('contextmenu', { preventDefault() {}, stopPropagation() {} });

  const cards = doc.body.children.filter((c) => c.id === 'aa-sp-pet-card');
  assert.equal(cards.length, 1);
  const card = cards[0];
  assert.equal(card.hidden, false);
  assert.match(card.innerHTML, /趋势跟随猫/);
  assert.match(card.innerHTML, /aa-sp-pc-posbar-seg is-sellable/);
  assert.match(card.innerHTML, /aa-sp-pc-posbar-seg is-frozen/);
  assert.match(card.innerHTML, /aa-sp-pc-posbar-seg is-avail/);
  assert.match(card.innerHTML, /data-sp-kline="300502\.SZ"/);
  assert.match(card.innerHTML, /切到 TA 视角/);
  assert.match(card.innerHTML, /冲高止盈落袋/);
  assert.equal(card.style.left, '688px');
  assert.equal(card.style.top, '316px');
  assert.equal(card.getAttribute('data-placement'), 'above');
  assert.equal(ctl.getElement().children[1].hidden, true, 'right-click must not open the top global menu anymore');

  // 拖拽宠物时卡片跟随 bodySlot 实时重定位
  peerEl.dispatch('pointerdown', { button: 0, pointerId: 21, clientX: 900, clientY: 700, preventDefault() {} });
  peerEl.dispatch('pointermove', { pointerId: 21, buttons: 1, clientX: 820, clientY: 640 });
  assert.equal(card.style.left, '608px');
  assert.equal(card.style.top, '256px');
  peerEl.dispatch('pointerup', { pointerId: 21, clientX: 820, clientY: 640 });

  const curEl = fRoot.children[0];
  const curBody = curEl.children[1];
  curEl.getBoundingClientRect = () => ({ left: 900, top: -180, width: 112, height: 300, right: 1012, bottom: 120 });
  curBody.getBoundingClientRect = () => ({ left: 900, top: 10, width: 112, height: 108, right: 1012, bottom: 118 });
  curEl.dispatch('contextmenu', { preventDefault() {}, stopPropagation() {} });
  assert.equal(doc.body.children.filter((c) => c.id === 'aa-sp-pet-card').length, 1, 'only one pet detail card may stay open');
  assert.match(card.innerHTML, /狙击游资猫/);
  assert.doesNotMatch(card.innerHTML, /切到 TA 视角/);
  assert.equal(card.getAttribute('data-placement'), 'below');
  assert.equal(card.style.left, '828px');
  assert.equal(card.style.top, '126px');

  doc.dispatch('keydown', { key: 'Escape' });
  assert.equal(card.hidden, true);
  curEl.dispatch('contextmenu', { preventDefault() {}, stopPropagation() {} });
  assert.equal(card.hidden, false);
  card.dispatch('click', {
    target: { closest: (sel) => (sel === '[data-sp-pc="close"]' ? {} : null) },
    preventDefault() {}, stopPropagation() {},
  });
  assert.equal(card.hidden, true, '× closes the pet detail card');

  // 原有顶部全局菜单（⋯）入口保持可用
  ctl.getElement().dispatch('click', {
    target: { closest: (sel) => (sel === '[data-sp-act]' ? { disabled: false, getAttribute: () => 'toggle-menu' } : null) },
  });
  assert.equal(ctl.getElement().children[1].hidden, false, '⋯ button still opens the global top menu');

  // start() 切换席位时关闭旧席位卡片
  curEl.dispatch('contextmenu', { preventDefault() {}, stopPropagation() {} });
  assert.equal(card.hidden, false);
  await ctl.start(startCfg);
  assert.equal(card.hidden, true, 'start() must close stale pet detail card from previous seat');

  // 点击顶栏账本按钮时显式关闭宠物卡片
  curEl.dispatch('contextmenu', { preventDefault() {}, stopPropagation() {} });
  assert.equal(card.hidden, false);
  const ledgerTarget = { closest: (sel) => (sel === '[data-sim-act="open_sim"]' ? { closest: (s2) => (s2 === '.sim-hud' ? {} : null) } : null) };
  doc.dispatchCaptureClick(ledgerTarget);
  assert.equal(card.hidden, true, 'ledger button click closes pet detail card');
  assert.equal(ledgerToggles, 1);

  curEl.dispatch('contextmenu', { preventDefault() {}, stopPropagation() {} });
  await ctl.exitSpectate({ stopCampaign: false, silent: true });
  assert.equal(card.hidden, true, 'exiting spectate closes the pet detail card');
  ctl.destroy();
});

test('cross-plugin companion_overlay imports match plugin.json version and multi-controller sync never duplicates pet DOM nodes', async () => {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const appRoot = path.resolve(here, '../..');
  const pluginVer = JSON.parse(fs.readFileSync(path.join(appRoot, 'plugins/agent_arena/plugin.json'), 'utf8')).version;
  const checkFiles = [
    'plugins/agent_arena/frontend.js',
    'plugins/intraday/frontend.js',
    'plugins/kline/frontend/v2/arena_marks.js',
    'plugins/sim/frontend/dashboard_slot.js',
  ];
  for (const rel of checkFiles) {
    const src = fs.readFileSync(path.join(appRoot, rel), 'utf8');
    assert.match(src, new RegExp(`companion_overlay\\.js\\?v=${pluginVer.replace(/\./g, '\\.')}`), `${rel} must import companion_overlay.js?v=${pluginVer}`);
  }

  // 模拟两个 preferredAgentId 不同的控制器挂载到同一 document.body：每只 agent_id 严格只保留唯一 DOM 节点，绝不复制出双胞胎宠物
  const snap = {
    ok: true,
    arena_enabled: true,
    has_seats: true,
    active_agent_id: 'xiaoqiao',
    seats: [
      { agent_id: 'xiaoqiao', name: '狙击游资猫', status: 'ONLINE', desktop_enabled: true, chibi_skin: 'whale' },
      { agent_id: 'zhixia', name: '趋势跟随猫', status: 'ONLINE', desktop_enabled: true, chibi_skin: 'gemini' },
    ],
    desktop_pets: [
      { agent_id: 'xiaoqiao', seat: { agent_id: 'xiaoqiao', name: '狙击游资猫', status: 'ONLINE', desktop_enabled: true, chibi_skin: 'whale' }, companion: { pose_state: 'IDLE' } },
      { agent_id: 'zhixia', seat: { agent_id: 'zhixia', name: '趋势跟随猫', status: 'ONLINE', desktop_enabled: true, chibi_skin: 'gemini' }, companion: { pose_state: 'IDLE' } },
    ],
  };
  const { win, doc } = makeFakeEnv([], []);
  const fetchSnap = async () => new Response(JSON.stringify(snap), { status: 200, headers: { 'Content-Type': 'application/json' } });
  const c1 = createCompanionOverlayController({ win, doc, storage: null, fetchFn: fetchSnap, autoPoll: false, preferredAgentId: 'zhixia' });
  await c1.pollOnce();
  const c2 = createCompanionOverlayController({ win, doc, storage: null, fetchFn: fetchSnap, autoPoll: false, preferredAgentId: 'xiaoqiao' });
  await c2.pollOnce();

  const petNodes = doc.body.children.filter((el) => el.getAttribute('data-aa-pet-id'));
  const xqNodes = petNodes.filter((el) => el.getAttribute('data-aa-pet-id') === 'xiaoqiao');
  const zxNodes = petNodes.filter((el) => el.getAttribute('data-aa-pet-id') === 'zhixia');
  assert.equal(xqNodes.length, 1, 'xiaoqiao must never appear twice in document.body');
  assert.equal(zxNodes.length, 1, 'zhixia must never appear twice in document.body');
  c1.destroy();
  c2.destroy();
});

test('multi-pet spectate aggregates full-field bubbles, stacks max two overheads per pet, and toggles 全场/仅当前', async () => {
  const pollQueue = [{
    ok: true,
    cursor_seq: 9,
    control: { spectate_active: true, paused: false, pace: 'normal' },
    sim_session: { session_id: 'tm_xq_1', as_of_date: '20261204', as_of_time: '09:45:00', day_index: 1, campaign_days: 5, equity: 501000, return_pct: 0.2, positions: [] },
    agent_status: { icon: '🔭', label: '盘中侦查', thought: '本人想法5' },
    feed_items: [],
    bubble_items: [
      { seq: 5, agent_id: 'xiaoqiao', agent_name: '狙击游资猫', kind: '盘中侦查', tone: 'dim', icon: '🔭', thought: '本人想法5', sim_time: '09:45' },
      { seq: 5, agent_id: 'zhixia', agent_name: '趋势跟随猫', kind: '拍板买入', tone: 'up', icon: '🔥', thought: '同行想法5', ts_code: '300308.SZ', stock_name: '中际旭创', sim_time: '09:45' },
      { seq: 6, agent_id: 'zhixia', agent_name: '趋势跟随猫', kind: '盘中侦查', tone: 'dim', icon: '🔭', thought: '同行想法6', sim_time: '09:45' },
      { seq: 7, agent_id: 'zhixia', agent_name: '趋势跟随猫', kind: '果断卖出', tone: 'down', icon: '📤', thought: '同行想法7', ts_code: '300308.SZ', stock_name: '中际旭创', sim_time: '09:45' },
    ],
  }];
  const { win, doc } = makeFakeEnv(pollQueue, []);
  win.innerWidth = 1280; win.innerHeight = 800;
  const ctl = createSpectateOverlayController({
    win, doc, storage: null,
    posStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    setTimer: () => 1, clearTimer: () => {}, setTick: () => 2, clearTick: () => {},
  });
  await ctl.start({
    agentId: 'xiaoqiao', agentName: '狙击游资猫', replayUid: 'tm_xq_1', cursorSeq: 1, chibiSkin: 'whale',
    simSession: { session_id: 'tm_xq_1', as_of_date: '20261204', as_of_time: '09:45:00', day_index: 1, campaign_days: 5, equity: 501000, return_pct: 0.2, positions: [] },
    peerReplays: [
      { agent_id: 'xiaoqiao', name: '狙击游资猫', replay_uid: 'tm_xq_1', chibi_skin: 'whale', day_index: 1, sim_time: '09:45', return_pct: 0.2, last_thought: '早盘先看戏' },
      { agent_id: 'zhixia', name: '趋势跟随猫', replay_uid: 'tm_zx_1', chibi_skin: 'gemini', day_index: 1, sim_time: '09:45', return_pct: 1.0, last_thought: '趋势承接稳' },
    ],
  });
  const hudMid = ctl.getHudElement();
  assert.match(hudMid.innerHTML, /data-sp-bubble-scope="all"/);
  assert.match(hudMid.innerHTML, /全场播报/);
  assert.equal(ctl.getState().bubbleScope, 'all');

  await ctl.pollOnce();
  assert.equal(ctl.getState().bubblesCount, 2, '每宠固定一席：小乔与知夏各占 1 张聚合卡，互不挤占霸榜');
  const topBubbles = ctl.getElement().children[0];
  assert.equal(topBubbles.children.length, 2);
  assert.match(topBubbles.innerHTML, /同行想法7/);
  assert.match(topBubbles.innerHTML, /另有 2 条近期动态/);
  assert.match(topBubbles.innerHTML, /本人想法5/, '全场播报按宠分席后，单宠连发 3 条也不会挤掉其他参战宠物');
  assert.match(topBubbles.innerHTML, /趋势跟随猫/, 'peer bubble carries the owner avatar+name badge');
  assert.equal((topBubbles.innerHTML.match(/data-sp-pet-slot="zhixia"/g) || []).length, 1);
  assert.equal((topBubbles.innerHTML.match(/data-sp-pet-slot="xiaoqiao"/g) || []).length, 1);

  const fRoot = ctl.getFightersController().getElement();
  const xqOverhead = fRoot.children[0].children[0];
  const zxOverhead = fRoot.children[1].children[0];
  assert.match(xqOverhead.innerHTML, /本人想法5/);
  assert.equal((zxOverhead.innerHTML.match(/class="aa-sp-overhead/g) || []).length, MAX_OVERHEAD_BUBBLES);
  assert.match(zxOverhead.innerHTML, /同行想法7/);
  assert.match(zxOverhead.innerHTML, /同行想法6/);
  assert.doesNotMatch(zxOverhead.innerHTML, /同行想法5/, 'third bubble evicted from a pet overhead stack');
  assert.match(zxOverhead.innerHTML, /aa-sp-overhead is-peer is-down/, 'key trade keeps tone border hint');
  assert.match(zxOverhead.innerHTML, /aa-sp-overhead is-peer is-prev/);
  const prevPos = zxOverhead.innerHTML.indexOf(' is-prev');
  const newestPos = zxOverhead.innerHTML.indexOf(' is-down');
  assert.ok(prevPos > 0 && prevPos < newestPos, '旧条在上、最新条在最下紧贴宠物头顶');
  assert.equal(fRoot.children[1].children[1].className, 'aa-sp-body-slot', 'right-click detail card anchor slot untouched by overhead stack');

  const clickAct = (act) => hudMid.dispatch('click', { target: { closest: (sel) => (sel === '[data-sp-act]' ? { disabled: false, getAttribute: (k) => (k === 'data-sp-act' ? act : null) } : null) } });
  clickAct('cycle-bubble-scope');
  assert.equal(ctl.getState().bubbleScope, 'current');
  assert.equal(ctl.getState().bubblesCount, 1);
  assert.match(hudMid.innerHTML, /仅当前/);
  assert.match(topBubbles.innerHTML, /本人想法5/);
  assert.doesNotMatch(topBubbles.innerHTML, /同行想法7/);
  clickAct('cycle-bubble-scope');
  assert.equal(ctl.getState().bubbleScope, 'all');
  assert.equal(ctl.getState().bubblesCount, 2);
  assert.match(topBubbles.innerHTML, /同行想法7/);

  await ctl.exitSpectate({ stopCampaign: false, silent: true });
  ctl.destroy();
});
