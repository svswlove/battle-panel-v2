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
    },
    get innerHTML() {
      return this._html || '';
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); },
    appendChild(ch) {
      ch.parentNode = el;
      children.push(ch);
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
  assert.match(badgeEl.textContent, /小乔 实况观战/);
  assert.equal(dispatchedEvents.some((e) => e.type === 'panel:open-card' && e.detail.cardId === 'intraday.main'), true);

  // 1s 轮询收到目标时刻 09:45 -> 双钟解耦追帧启动（不一步硬跳，逐帧静默流逝 + 按分钟卡点释放气泡）
  await ctl.pollOnce();
  assert.equal(ctl.getState().animating, true);
  assert.equal(ctl.getState().bubblesCount, 0);

  let sawEarlyBubbleBeforeFinal = false;
  for (let step = 0; step < 30 && ctl.getState().animating; step += 1) {
    const frameEntry = [...timers.entries()].find(([, v]) => v.ms < 1000);
    assert.ok(frameEntry, 'expected scheduled evolution frame timer');
    timers.delete(frameEntry[0]);
    frameEntry[1].fn();
    if (ctl.getState().displayTime === '09:35:00' && ctl.getState().bubblesCount === 2) {
      sawEarlyBubbleBeforeFinal = true;
    }
  }
  assert.equal(sawEarlyBubbleBeforeFinal, true, '09:31 与 09:35 气泡应在动画走到 09:35 时精准弹出，而 09:45 买单气泡尚未提前抢跑');
  assert.equal(ctl.getState().animating, false);
  assert.equal(ctl.getState().displayTime, '09:45:00');
  assert.equal(shellCalls.filter((c) => c[0] === 'updateSession' && c[2] === true).length > 5, true, '中间帧使用 silent:true 避免全站请求风暴');
  assert.equal(shellCalls.some((c) => c[0] === 'updateSession' && c[1] === '09:45:00' && c[2] === false), true, '终帧正式触发一次全局时钟同步');
  assert.equal(ctl.getState().bubblesCount, MAX_BUBBLES);
  assert.match(ctl.getElement().children[0].innerHTML, /中际旭创卡位更强/);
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
  assert.equal(badgeEl.textContent, '🤖 狙击游资猫 实况观战');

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
  assert.equal(badgeEl.textContent, '🤖 趋势跟随猫 实况观战');

  // 5. 退出观战干净移除顶栏中部进度条并隐藏分体战宠层
  await ctl.exitSpectate({ stopCampaign: false, silent: true });
  assert.equal(hudMid.parentNode, null);
  assert.equal(fRoot.hidden, true);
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
