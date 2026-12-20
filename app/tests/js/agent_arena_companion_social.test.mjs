// app/tests/js/agent_arena_companion_social.test.mjs · 多宠近距离感应与事件联动日常互动单测
// 职责：覆盖距离触发判定、空闲状态门控、全局冷却节流、拖拽/菜单/回复期抑制、事件联动反应与主题/行数守门。
import test from 'node:test';
if (typeof globalThis.CustomEvent !== 'function') {
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; this.bubbles = Boolean(init.bubbles); }
  };
}
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  COMPANION_SOCIAL_CSS,
  SOCIAL_ANIM_COOLDOWN_MS,
  SOCIAL_ANIM_MS,
  SOCIAL_BUBBLE_MS,
  SOCIAL_CHAT_COOLDOWN_MS,
  SOCIAL_FADE_MS,
  SOCIAL_PROXIMITY_PX,
  SOCIAL_REPLY_DELAY_MS,
  computePetDistance,
  createCompanionSocialController,
  findClosestIdlePair,
  isPetIdleForSocial,
  pickEventReaction,
  pickSocialDialogue,
  renderSocialBubbleHtml,
  resolvePersonaTone,
} from '../../plugins/agent_arena/frontend/companion_social.js';
import { renderBubbleInnerHtml } from '../../plugins/agent_arena/frontend/companion_frames.js';
import { createCompanionOverlayController } from '../../plugins/agent_arena/frontend/companion_overlay.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(__dirname, '../..');

function makeFakeClock(startMs = Date.parse('2026-12-21T10:00:00+08:00')) {
  let nowMs = startMs;
  let nextId = 1;
  const timers = new Map();
  const setTimer = (fn, ms) => {
    const id = nextId++;
    timers.set(id, { id, fn, due: nowMs + Math.max(0, Number(ms) || 0) });
    return id;
  };
  const clearTimer = (id) => { timers.delete(id); };
  const advance = (ms) => {
    const target = nowMs + ms;
    while (true) {
      let earliest = null;
      for (const t of timers.values()) {
        if (t.due <= target && (!earliest || t.due < earliest.due || (t.due === earliest.due && t.id < earliest.id))) {
          earliest = t;
        }
      }
      if (!earliest) break;
      nowMs = earliest.due;
      timers.delete(earliest.id);
      earliest.fn();
    }
    nowMs = target;
  };
  return { nowFn: () => nowMs, setTimer, clearTimer, advance };
}

function makeMockPet(agentId, overrides = {}) {
  const model = {
    agentId,
    x: 200,
    y: 400,
    faceDir: 1,
    skinId: 'gemini',
    sleepingEar: false,
    grabbed: false,
    airborne: false,
    feedHover: false,
    feedFreeze: false,
    menuMode: '',
    menuOpen: false,
    hasPinnedCard: false,
    pendingAsk: null,
    asking: false,
    activeBubble: null,
    scoreSignal: null,
    socialBubble: null,
    socialAnim: '',
    localHints: { awaitingAsk: false },
    pose: { state: 'SNIPER_WATCH' },
    snapshot: {
      has_seats: true,
      seat: { agent_id: agentId, name: agentId, status: 'ONLINE', chibi_skin: overrides.skinId || 'gemini', style_profile: overrides.style || 'balanced' },
      companion: { pose_state: 'SNIPER_WATCH', clash: { has_clash: false } },
    },
    ...overrides,
  };
  const el = { hidden: Boolean(overrides._hidden) };
  return {
    agentId,
    model,
    getElement: () => el,
    setSocialState(st) { model.socialBubble = st?.bubble || null; model.socialAnim = st?.anim || ''; },
    facePoint(tx) { const dx = Number(tx) - (model.x + 40); if (Math.abs(dx) > 2) model.faceDir = dx >= 0 ? 1 : -1; },
  };
}

function makeFakeDom(opts = {}) {
  const lsMap = new Map(Object.entries(opts.initialLs || {}));
  const storage = {
    getItem: (k) => (lsMap.has(k) ? lsMap.get(k) : null),
    setItem: (k, v) => lsMap.set(k, String(v)),
  };
  const docListeners = new Map();
  const winListeners = new Map();
  const byId = new Map();

  function makeEl(tag) {
    const listeners = new Map();
    const attrs = new Map();
    const el = {
      tagName: String(tag || 'DIV').toUpperCase(),
      id: '',
      className: '',
      hidden: false,
      disabled: false,
      textContent: '',
      value: '',
      name: '',
      parentNode: null,
      children: [],
      style: { display: '', left: '', top: '', transform: '', setProperty() {}, getPropertyValue: () => '' },
      set innerHTML(v) { this._html = String(v || ''); if (!this._html) this.children = []; },
      get innerHTML() { return this._html || this.children.map((c) => c.innerHTML).join(''); },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      removeAttribute(k) { attrs.delete(k); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      hasAttribute(k) { return attrs.has(k); },
      contains(n) { return Boolean(n && (n === el || el.children.some((c) => c.contains?.(n)))); },
      appendChild(ch) { ch.parentNode = el; el.children.push(ch); if (ch.id) byId.set(ch.id, ch); return ch; },
      remove() { if (el.id) byId.delete(el.id); el.parentNode = null; },
      addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
      removeEventListener(t, fn) { const a = listeners.get(t) || [], i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
      emit(t, ev) { for (const fn of (listeners.get(t) || []).slice()) fn(ev); },
      querySelector(sel) {
        for (const ch of el.children) {
          if (sel.startsWith('.') && String(ch.className || '').split(/\s+/).includes(sel.slice(1))) return ch;
          const hit = ch.querySelector?.(sel);
          if (hit) return hit;
        }
        return null;
      },
    };
    return el;
  }

  const doc = {
    visibilityState: 'visible',
    activeElement: null,
    head: makeEl('HEAD'),
    body: makeEl('BODY'),
    documentElement: makeEl('HTML'),
    createElement: (t) => makeEl(t),
    getElementById: (id) => byId.get(id) || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener(t, fn) { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
    removeEventListener(t, fn) { const a = docListeners.get(t) || [], i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
    dispatchEvent(ev) { for (const fn of (docListeners.get(ev.type) || []).slice()) fn(ev); return true; },
    emit(t, ev) { for (const fn of (docListeners.get(t) || []).slice()) fn(ev); },
  };
  const win = {
    innerWidth: 1440,
    innerHeight: 900,
    location: { hash: '' },
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener(t, fn) { const a = winListeners.get(t) || [], i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
    emit(t, ev) { for (const fn of (winListeners.get(t) || []).slice()) fn(ev); },
  };
  return { win, doc, storage, makeEl };
}

test('Distance threshold & idle state gating strictly require both pets close and idle', () => {
  const a = makeMockPet('cat01', { x: 200, y: 400, skinId: 'gemini' });
  const b = makeMockPet('fox02', { x: 310, y: 400, skinId: 'glm' });
  const far = makeMockPet('owl03', { x: 600, y: 400, skinId: 'qwen' });

  assert.equal(computePetDistance(a, b), 110);
  assert.ok(computePetDistance(a, b) < SOCIAL_PROXIMITY_PX);
  assert.equal(findClosestIdlePair([a, far]), null, 'Far pets must not trigger proximity');
  const pair = findClosestIdlePair([a, b, far]);
  assert.equal(pair?.a.agentId, 'cat01');
  assert.equal(pair?.b.agentId, 'fox02');

  // 各类忙碌/遮挡状态必须阻断空闲判定
  assert.equal(isPetIdleForSocial(makeMockPet('p1', { grabbed: true })), false);
  assert.equal(isPetIdleForSocial(makeMockPet('p2', { menuMode: 'watch', menuOpen: true })), false);
  assert.equal(isPetIdleForSocial(makeMockPet('p3', { hasPinnedCard: true })), false);
  assert.equal(isPetIdleForSocial(makeMockPet('p4', { pendingAsk: { reqId: 'r1' } })), false);
  assert.equal(isPetIdleForSocial(makeMockPet('p5', { pose: { state: 'THINKING' } })), false);
  assert.equal(isPetIdleForSocial(makeMockPet('p6', { pose: { state: 'SLEEPING' } })), false);
  assert.equal(isPetIdleForSocial(makeMockPet('p7', { activeBubble: { text: 'hi' } })), false);
  assert.equal(isPetIdleForSocial(makeMockPet('p8', { scoreSignal: { code: '600519.SH' } })), false);

  const clashPet = makeMockPet('p9');
  clashPet.model.snapshot.companion.clash = { has_clash: true, sides: [{ agent_id: 'p9', name: 'A', stance: 'bullish' }, { agent_id: 'p10', name: 'B', stance: 'bearish' }] };
  assert.equal(isPetIdleForSocial(clashPet), false, 'Active clash strip must yield priority');

  // 任意一只宠物打开右键菜单或被拖拽，整组近距离互动暂停
  const busyC = makeMockPet('c3', { x: 900, y: 400, menuMode: 'watch', menuOpen: true });
  assert.equal(findClosestIdlePair([a, b, busyC]), null);

  // 气泡槽位优先级：置顶回复卡与 clash 分歧条必须严格压过 socialBubble
  const clashHtml = renderBubbleInnerHtml({ ...clashPet.model, socialBubble: { id: 's1', icon: '💬', text: '不应覆盖分歧条' } }, { state: 'SNIPER_WATCH', emoji: '🔭', label: '蹲草' }, 'is-tc-violet');
  assert.match(clashHtml, /aa-cp-clash-strip/);
  assert.equal(clashHtml.includes('aa-cp-social'), false);
});

test('Proximity triggers mutual facing, elastic nuzzle, 1-ask-1-answer 2-3s auto-fade bubbles, and 4-min global chat cooldown', () => {
  const a = makeMockPet('cat01', { x: 200, y: 400, faceDir: -1, skinId: 'gemini' });
  const b = makeMockPet('fox02', { x: 300, y: 400, faceDir: 1, skinId: 'glm', style: 'short_term' });
  const clock = makeFakeClock();
  const ctl = createCompanionSocialController({
    doc: { visibilityState: 'visible' },
    nowFn: clock.nowFn, setTimer: clock.setTimer, clearTimer: clock.clearTimer,
    getPets: () => [a, b], randomFn: () => 0.1,
  });

  // 1. 首次触发：互相对视 + 弹性贴贴动画 + 一问一答短气泡
  const res1 = ctl.checkProximity(false);
  assert.ok(res1 && res1.chatted === true);
  assert.equal(a.model.faceDir, 1, 'Left pet should face right toward partner');
  assert.equal(b.model.faceDir, -1, 'Right pet should face left toward partner');
  assert.equal(a.model.socialAnim, 'nuzzle');
  assert.equal(b.model.socialAnim, 'nuzzle');
  assert.ok(a.model.socialBubble?.text);
  assert.equal(b.model.socialBubble, null, 'Partner replies after brief cadence delay');

  // 动画在 SOCIAL_ANIM_MS 后结束，应答气泡在 SOCIAL_REPLY_DELAY_MS 弹出
  clock.advance(SOCIAL_ANIM_MS);
  assert.equal(a.model.socialAnim, '');
  assert.equal(b.model.socialAnim, '');
  clock.advance(SOCIAL_REPLY_DELAY_MS - SOCIAL_ANIM_MS);
  assert.ok(b.model.socialBubble?.text);

  // A 气泡在 2.6s 淡出消失，B 气泡随后也淡出消失
  clock.advance(SOCIAL_BUBBLE_MS - SOCIAL_REPLY_DELAY_MS - SOCIAL_FADE_MS);
  assert.equal(a.model.socialBubble?.fading, true);
  clock.advance(SOCIAL_FADE_MS);
  assert.equal(a.model.socialBubble, null);
  clock.advance(SOCIAL_REPLY_DELAY_MS);
  assert.equal(b.model.socialBubble, null);

  // 2. 动作冷却内（<18s）完全不重复触发
  assert.equal(ctl.checkProximity(true), null);

  // 3. 超过 18s 动作冷却、但仍在 4 分钟全局对话冷却内：仅做轻量贴贴对视，不再弹对话气泡
  clock.advance(SOCIAL_ANIM_COOLDOWN_MS + 1000);
  const res2 = ctl.checkProximity(true);
  assert.ok(res2 && res2.chatted === false);
  assert.equal(a.model.socialAnim, 'nuzzle');
  assert.equal(a.model.socialBubble, null);

  // 4. 超过 4 分钟全局冷却后恢复可对话
  clock.advance(SOCIAL_CHAT_COOLDOWN_MS);
  const res3 = ctl.checkProximity(true);
  assert.ok(res3 && res3.chatted === true);
  assert.ok(a.model.socialBubble?.text);
  ctl.destroy();
});

test('Drag / menu open immediately interrupts social bubbles & pending reply, and persona tones differentiate dialogue', () => {
  const sharpPet = makeMockPet('fox02', { x: 200, y: 400, skinId: 'glm', style: 'short_term' });
  const steadyPet = makeMockPet('cat01', { x: 290, y: 400, skinId: 'claude', style: 'conservative' });
  const livelyPet = makeMockPet('shiba03', { x: 800, y: 400, skinId: 'gemini', style: 'balanced' });

  assert.equal(resolvePersonaTone(sharpPet), 'sharp');
  assert.equal(resolvePersonaTone(steadyPet), 'steady');
  assert.equal(resolvePersonaTone(livelyPet), 'lively');
  const d1 = pickSocialDialogue(sharpPet, steadyPet, 0);
  const d2 = pickSocialDialogue(steadyPet, livelyPet, 0);
  assert.notEqual(d1.textA, d2.textA);
  assert.ok(pickEventReaction(steadyPet, 'thinking', 0).text.length > 0);

  const clock = makeFakeClock();
  const ctl = createCompanionSocialController({
    doc: { visibilityState: 'visible' },
    nowFn: clock.nowFn, setTimer: clock.setTimer, clearTimer: clock.clearTimer,
    getPets: () => [sharpPet, steadyPet], randomFn: () => 0.1,
  });

  ctl.checkProximity(true);
  assert.ok(sharpPet.model.socialBubble?.text);

  // 尚未到应答时间，突然开始拖拽 -> 立即清空当前气泡并取消待发应答
  sharpPet.model.grabbed = true;
  ctl.interrupt();
  assert.equal(sharpPet.model.socialBubble, null);
  assert.equal(sharpPet.model.socialAnim, '');
  clock.advance(SOCIAL_REPLY_DELAY_MS + 500);
  assert.equal(steadyPet.model.socialBubble, null, 'Interrupted dialogue must NOT fire late reply bubble');
  ctl.destroy();
});

test('Overlay integration: thinking/feed/reply triggers idle partner perk & reaction, drag/menu interrupts, and strict theme/line guards pass', async () => {
  const { win, doc, storage } = makeFakeDom();
  const clock = makeFakeClock();
  let askStatus = 'QUEUED';
  let askReqId = '';

  const ctl = createCompanionOverlayController({
    win, doc, storage, autoPoll: false,
    nowFn: clock.nowFn, setTimer: clock.setTimer, clearTimer: clock.clearTimer,
    socialChatChance: 1, socialChatCooldownMs: 60000, socialAnimCooldownMs: 1000,
    fetchFn: async (url) => {
      if (url.includes('/companion/ask')) {
        askReqId = 'cask_soc_1';
        askStatus = 'QUEUED';
        return { ok: true, status: 200, json: async () => ({ ok: true, request: { req_id: askReqId, ts_code: '', stock_name: '', status: 'QUEUED', feedback: '思考中…' } }) };
      }
      return {
        ok: true, status: 200,
        json: async () => ({
          ok: true, has_seats: true, active_agent_id: 'cat01',
          seats: [
            { agent_id: 'cat01', name: '小乔', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true },
            { agent_id: 'fox02', name: '青狐', status: 'ONLINE', theme_color: 'coral', chibi_skin: 'glm', style_profile: 'short_term', desktop_enabled: true },
          ],
          desktop_pets: [
            {
              agent_id: 'cat01',
              seat: { agent_id: 'cat01', name: '小乔', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true, bound_session: { state: 'BOUND', session_id: 's1' } },
              companion: {
                pose_state: askReqId && askStatus === 'QUEUED' ? 'THINKING' : 'SNIPER_WATCH',
                off_hours: false, event_seq: askReqId ? 2 : 1,
                sniper_summary: { active_count: 1, total_enabled_rules: 1 },
                last_ask: askReqId ? { req_id: askReqId, status: askStatus, reply_text: '主线承接稳健，守好 1R', answered_at: '2026-12-21 10:01:00', updated_at: '2026-12-21 10:01:00' } : null,
              },
            },
            {
              agent_id: 'fox02',
              seat: { agent_id: 'fox02', name: '青狐', status: 'ONLINE', theme_color: 'coral', chibi_skin: 'glm', style_profile: 'short_term', desktop_enabled: true },
              companion: { pose_state: 'SNIPER_WATCH', off_hours: false, event_seq: 1, sniper_summary: { active_count: 1, total_enabled_rules: 1 } },
            },
          ],
        }),
      };
    },
  });

  await ctl.pollOnce();
  const cat = ctl.getPetInstance('cat01');
  const fox = ctl.getPetInstance('fox02');
  assert.ok(cat && fox);
  cat.model.x = 300; cat.model.y = 400;
  fox.model.x = 400; fox.model.y = 400;

  // 1. cat01 主动提问进入思考 -> 空闲的 fox02 转头看向 cat01、竖耳 perk 并闪一句附和
  await ctl.askCompanion('market_overview', '', 'cat01');
  assert.equal(fox.model.faceDir, -1, 'Watcher fox02 should turn left to look at thinking cat01');
  assert.equal(fox.model.socialAnim, 'perk');
  assert.ok(fox.model.socialBubble?.text);
  assert.match(fox.getElement().className, /is-social-perk/);

  // 2. 用户右键打开 fox02 菜单 -> 立即收起互动气泡与动画
  const dollHit = { closest: (sel) => (sel === '[data-cp-doll="1"]' ? {} : null) };
  fox.getElement().emit('contextmenu', { target: dollHit, preventDefault() {}, stopPropagation() {} });
  assert.equal(fox.model.socialBubble, null);
  assert.equal(fox.model.socialAnim, '');
  doc.dispatchEvent({ type: 'keydown', key: 'Escape' });

  // 3. cat01 收到回复（ANSWERED，展示置顶回复卡）-> 过冷却后空闲 fox02 再次探头附和，且绝不覆盖 cat01 的置顶回复卡
  clock.advance(65000);
  askStatus = 'ANSWERED';
  await ctl.pollOnce();
  assert.equal(cat.getState().pinnedAskCard?.phase, 'answered');
  assert.equal(fox.model.socialAnim, 'perk');
  assert.ok(fox.model.socialBubble?.text);
  assert.match(cat.getElement().querySelector('.aa-cp-bub-slot').innerHTML, /aa-cp-rc/);

  // 3b. 拖喂新票给 cat01 -> 空闲 fox02 竖耳探头并闪一句反应，同时不破坏 cat01 喂票卡片
  clock.advance(65000);
  const stockDragNode = {
    getAttribute: (k) => (k === 'data-open-kline' ? '600519.SH' : (k === 'data-open-name' ? '贵州茅台' : '')),
    closest(sel) { return sel.includes('[data-open-kline]') ? this : null; },
    querySelector: () => null,
  };
  doc.emit('pointerdown', { pointerId: 88, button: 0, clientX: 50, clientY: 50, target: stockDragNode });
  doc.emit('pointermove', { pointerId: 88, buttons: 1, clientX: cat.model.x + 20, clientY: cat.model.y + 20, preventDefault() {} });
  doc.emit('pointerup', { pointerId: 88, clientX: cat.model.x + 20, clientY: cat.model.y + 20 });
  assert.equal(cat.getState().feedTarget?.code, '600519.SH');
  assert.equal(fox.model.socialAnim, 'perk');
  assert.ok(fox.model.socialBubble?.text);
  doc.dispatchEvent({ type: 'keydown', key: 'Escape' });

  // 4. 主题零裸色 + pointer-events: none + 零非法动效时长 + 零超限 z-index + 动画选择器权重高于默认站姿呼吸 + 所有 JS 文件 <= 600 行
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(COMPANION_SOCIAL_CSS), false);
  assert.equal(/rgba?\s*\(|hsla?\s*\(/i.test(COMPANION_SOCIAL_CSS), false);
  assert.equal(/transition:[^;]*\b[1-9]\d*m?s\b/i.test(COMPANION_SOCIAL_CSS), false);
  assert.equal(/z-index\s*:\s*\d{3,}/i.test(COMPANION_SOCIAL_CSS), false);
  assert.match(COMPANION_SOCIAL_CSS, /pointer-events:none/);
  assert.match(COMPANION_SOCIAL_CSS, /\.aa-cp-layer\.is-social-nuzzle \.aa-cp-doll:not\(\.is-grabbed\) \.aa-cp-stage/);
  assert.match(COMPANION_SOCIAL_CSS, /\.aa-cp-layer\.is-social-perk \.aa-cp-doll:not\(\.is-grabbed\) \.aa-cp-stage/);
  assert.match(renderSocialBubbleHtml({ id: 's1', icon: '💬', text: '早呀', fading: false }), /aa-cp-social/);

  // 5. scheduleTick 幂等防饿死：每 2 秒重复调用 scheduleTick 不得重置 5 秒近距离检测定时器
  const tickClock = makeFakeClock();
  const ta = makeMockPet('ta', { x: 200, y: 400 }), tb = makeMockPet('tb', { x: 290, y: 400 });
  const tickCtl = createCompanionSocialController({
    doc: { visibilityState: 'visible' },
    nowFn: tickClock.nowFn, setTimer: tickClock.setTimer, clearTimer: tickClock.clearTimer,
    getPets: () => [ta, tb], tickMs: 5000, randomFn: () => 0.1,
  });
  tickCtl.scheduleTick();
  tickClock.advance(2000);
  tickCtl.scheduleTick();
  tickClock.advance(2000);
  tickCtl.scheduleTick();
  tickClock.advance(1000);
  assert.ok(tickCtl.getState().lastAnimAt > 0, 'Repeated scheduleTick calls must not starve the 5s proximity tick');
  tickCtl.destroy();

  for (const rel of [
    'plugins/agent_arena/frontend/companion_social.js',
    'plugins/agent_arena/frontend/companion_hints.js',
    'plugins/agent_arena/frontend/companion_frames.js',
    'plugins/agent_arena/frontend/companion_overlay.js',
    'plugins/agent_arena/frontend/companion_pet_instance.js',
  ]) {
    const lineCount = fs.readFileSync(path.join(APP_ROOT, rel), 'utf8').split(/\r?\n/).length;
    assert.ok(lineCount <= 600, `${rel} exceeded 600 lines (${lineCount})`);
  }
  ctl.destroy();
});
