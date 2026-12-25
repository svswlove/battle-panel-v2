// app/tests/js/agent_arena_s4_companion.test.mjs · S4.5 沉浸式桌宠（全视口跟手防锁死拖拽 / 左键轻盈互动 × 右键专注看盘分离 / 邀请函缔结形象契约 / 菜单零闪烁）单测
import test from 'node:test';
if (typeof globalThis.CustomEvent !== 'function') {
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; this.bubbles = Boolean(init.bubbles); }
  };
}
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import {
  CHIBI_SKIN_ORDER,
  CHIBI_SKINS,
  VALID_POSE_KEYS,
  renderChibiSpriteStack,
  renderChibiSpriteSvg,
  resolveChibiSkinId,
  setInstalledSkinPacks,
} from '../../plugins/agent_arena/frontend/companion_sprites.js';
import { buildSpectateDockHtml } from '../../plugins/agent_arena/frontend/spectate_overlay_view.js';
import { renderModal, renderTopbar } from '../../plugins/agent_arena/frontend/pet_view.js';
import {
  COMPANION_CSS,
  COMPANION_STATES,
  deriveCompanionPose,
  renderAccessorySvg,
  renderClashStripHtml,
  renderCompanionDollHtml,
  renderMoodAccessorySvg,
  transformAvatarPoseRows,
} from '../../plugins/agent_arena/frontend/companion_frames.js';
import {
  DOLL_H,
  DOLL_W,
  DRAG_THRESHOLD_PX,
  EDGE_SNAP_PX,
  FEED_GHOST_ID,
  FEED_MSG_BUDGET,
  buildFeedPromptMessage,
  clampCompanionPosition,
  createCompanionOverlayController,
  detectActiveKlineStock,
  isReplayOrBlindContext,
  normalizeCompanionCode,
  readCompanionPrefs,
  resolveFeedTargetFromNode,
  scanCardLedges,
} from '../../plugins/agent_arena/frontend/companion_overlay.js';

function makeFakeDom(opts = {}) {
  const lsMap = new Map(Object.entries(opts.initialLs || {}));
  const storage = {
    getItem: (k) => (lsMap.has(k) ? lsMap.get(k) : null),
    setItem: (k, v) => lsMap.set(k, String(v)),
  };
  const winListeners = new Map();
  const docListeners = new Map();
  const dispatched = [];
  const byId = new Map();
  const ledgeNodes = opts.ledgeNodes || [];

  function makeEl(tag) {
    const listeners = new Map();
    const attrs = new Map();
    const styleProps = new Map();
    const subQueries = new Map();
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
      _htmlWrites: 0,
      style: {
        display: '',
        left: '',
        top: '',
        transform: '',
        setProperty: (k, v) => styleProps.set(k, String(v)),
        getPropertyValue: (k) => styleProps.get(k) || '',
      },
      set innerHTML(v) {
        this._html = String(v || '');
        this._htmlWrites += 1;
        if (!this._html) this.children = [];
      },
      get innerHTML() {
        if (this._html) return this._html;
        return this.children.map((c) => c.innerHTML).join('');
      },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      removeAttribute(k) { attrs.delete(k); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      hasAttribute(k) { return attrs.has(k); },
      setPointerCapture(pid) { el._capturedPid = pid; },
      releasePointerCapture(pid) { if (el._capturedPid === pid) el._capturedPid = null; },
      contains(node) {
        if (!node) return false;
        if (node === el) return true;
        return el.children.some((c) => c.contains?.(node));
      },
      appendChild(ch) {
        ch.parentNode = el;
        el.children.push(ch);
        if (ch.id) byId.set(ch.id, ch);
        return ch;
      },
      remove() {
        if (el.id) byId.delete(el.id);
        el.parentNode = null;
      },
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      removeEventListener(type, fn) {
        const arr = listeners.get(type) || [];
        const i = arr.indexOf(fn);
        if (i >= 0) arr.splice(i, 1);
      },
      emit(type, ev) {
        for (const fn of (listeners.get(type) || []).slice()) fn(ev);
      },
      registerSubQuery(sel, subEl) {
        subQueries.set(sel, subEl);
      },
      querySelector(sel) {
        if (sel === '[data-cp-code-input]' && el._codeInput) return el._codeInput;
        if (subQueries.has(sel)) return subQueries.get(sel);
        for (const ch of el.children) {
          if (sel.startsWith('.') && String(ch.className || '').split(/\s+/).includes(sel.slice(1))) return ch;
          const found = ch.querySelector?.(sel);
          if (found) return found;
        }
        return null;
      },
    };
    return el;
  }

  const head = makeEl('HEAD');
  const body = makeEl('BODY');
  const docEl = makeEl('HTML');
  const doc = {
    visibilityState: 'visible',
    activeElement: null,
    head,
    body,
    documentElement: docEl,
    createElement: (t) => makeEl(t),
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: () => ledgeNodes,
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const arr = docListeners.get(type) || [];
      const i = arr.indexOf(fn);
      if (i >= 0) arr.splice(i, 1);
    },
    dispatchEvent(ev) {
      dispatched.push(ev);
      for (const fn of (docListeners.get(ev.type) || []).slice()) fn(ev);
      return true;
    },
    emit(type, ev) {
      for (const fn of (docListeners.get(type) || []).slice()) fn(ev);
    },
  };
  const win = {
    innerWidth: opts.vw || 1280,
    innerHeight: opts.vh || 800,
    navigator: { clipboard: { writeText: async (txt) => { win._copied = txt; } } },
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const arr = winListeners.get(type) || [];
      const i = arr.indexOf(fn);
      if (i >= 0) arr.splice(i, 1);
    },
    emit(type, ev) {
      for (const fn of (winListeners.get(type) || []).slice()) fn(ev);
    },
  };
  return { win, doc, storage, byId, dispatched, makeEl, ledgeNodes };
}

test('MIT built-in SVG pixel pet default + pluggable external skin packs, Invitation Letter skin contract, and dungeon multi-pet stage', () => {
  assert.equal(COMPANION_STATES.length, 6);
  assert.deepEqual(CHIBI_SKIN_ORDER, ['whale', 'qwen', 'glm', 'claude', 'gemini', 'gpt', 'kimi', 'grok']);
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(COMPANION_CSS), false, 'COMPANION_CSS must have zero bare hex');
  assert.equal(/rgba?\s*\(|hsla?\s*\(/i.test(COMPANION_CSS), false, 'COMPANION_CSS must have zero rgb/rgba/hsl');
  assert.equal(COMPANION_CSS.includes('::-webkit-scrollbar'), false);
  assert.equal(COMPANION_CSS.includes('backdrop-filter'), false);
  assert.match(COMPANION_CSS, /\.aa-cp-doll\.is-grabbed\{[^}]*transition:none/, 'Grabbed doll must disable transition for 1:1 cursor tracking');
  const zMatches = [...COMPANION_CSS.matchAll(/z-index\s*:\s*(\d+)/g)].map((m) => Number(m[1]));
  assert.ok(zMatches.length > 0 && zMatches.every((z) => z <= 200));

  // 1. MIT 默认无外置包态：仓库内不含第三方 NC-SA 素材目录，自动纯内联 16x16 SVG 像素宠零 404 渲染
  assert.equal(fs.existsSync(path.resolve('app/plugins/agent_arena/frontend/assets/pets')), false, 'MIT repo must not bundle NC-SA pet assets');
  setInstalledSkinPacks({ has_external_packs: false, pack_count: 0, skin_count: 0, packs: [], skins: [] });
  for (const skin of CHIBI_SKIN_ORDER) {
    assert.ok(CHIBI_SKINS[skin]);
    const pxHtml = renderChibiSpriteSvg(skin, 'stand', 'gaze');
    assert.match(pxHtml, /is-pixel-mode/);
    assert.match(pxHtml, /<svg class="aa-px-av/);
    assert.equal(pxHtml.includes('<img'), false);
  }

  // 2. 挂载外置皮肤扩展包后（支持 8 皮肤及自定义自研皮肤）：自动切换为扩展包 API 渲染
  setInstalledSkinPacks({
    has_external_packs: true,
    pack_count: 1,
    skin_count: CHIBI_SKIN_ORDER.length + 1,
    packs: [{ id: 'crosspet-chibi', name: 'CrossPet Q版扩展包', version: '1.0.0' }],
    skins: [
      ...CHIBI_SKIN_ORDER.map((id) => ({ id, pack_id: 'crosspet-chibi', pack_version: '1.0.0', label: id, model: id, badge: '扩展包', poses: [...VALID_POSE_KEYS] })),
      { id: 'my_custom_cat', pack_id: 'crosspet-chibi', pack_version: '1.0.0', label: '自研招财猫', model: '原创', badge: '自研', poses: ['idle'] },
    ],
  });
  for (const skin of CHIBI_SKIN_ORDER) {
    const standHtml = renderChibiSpriteSvg(skin, 'stand', 'gaze');
    assert.match(standHtml, new RegExp(`/api/p/agent_arena/skin_packs/crosspet-chibi/${skin}/idle\\?v=1\\.0\\.0`));
    assert.match(standHtml, /is-blink-ov/);
    const sleepHtml = renderChibiSpriteSvg(skin, 'pillow_sleep', 'gaze');
    assert.match(sleepHtml, new RegExp(`/api/p/agent_arena/skin_packs/crosspet-chibi/${skin}/sleep\\?v=1\\.0\\.0`));
    const edgeHtml = renderChibiSpriteStack(skin, 'edge_r', { altPose: 'peek_r', altMode: 'hover' });
    assert.match(edgeHtml, /\/edge_r\?v=1\.0\.0/);
    assert.match(edgeHtml, /\/peek_r\?v=1\.0\.0/);
  }
  assert.match(renderChibiSpriteSvg('my_custom_cat', 'idle', 'gaze'), /\/skin_packs\/crosspet-chibi\/my_custom_cat\/idle/);

  // 席位邀请函缔结的 chibi_skin 优先级高于昵称推断
  assert.equal(resolveChibiSkinId('', { name: '测试猫', chibi_skin: 'gemini' }), 'gemini');
  assert.equal(resolveChibiSkinId('xiaohua', null), 'qwen');
  assert.equal(resolveChibiSkinId('', { name: '智谱小狐狸GLM' }), 'glm');

  // 邀请函招募弹窗与重发邀请函弹窗承载形象选择，选择后可折叠隐藏
  const recruitHtml = renderModal({ kind: 'recruit', draftSkin: 'gemini' }, {});
  assert.match(recruitHtml, /签发入场邀请函/);
  assert.match(recruitHtml, /data-aa-pick-recruit-skin="gemini"/);
  assert.match(recruitHtml, /name="chibi_skin" value="gemini"/);

  const invitePromptHtml = renderModal(
    { kind: 'prompt', isInvite: true, inviteSkin: 'gemini', title: '邀请函', text: '# Invite' },
    { seat: { agent_id: 'pet_a', name: '测试猫', chibi_skin: 'gemini' } },
  );
  assert.match(invitePromptHtml, /data-aa-invite-skin-fold/);
  assert.match(invitePromptHtml, /邀请函已缔结形象：/);

  // 副本多宠同台参战舞台
  const partyDock = buildSpectateDockHtml({
    agentId: 'p_qwen', agentName: '千问军师', replayUid: 'rep_2', animating: true, targetTimeHm: '10:45',
    simSession: { as_of_date: '20261215', as_of_time: '10:30:00', day_index: 2, campaign_days: 5, equity: 103500, return_pct: 3.5, positions: [] },
    control: { paused: false, pace: 'normal' },
    peerReplays: [
      { agent_id: 'p_whale', name: '鲸鱼先锋', chibi_skin: 'whale', replay_uid: 'rep_1', return_pct: 6.8 },
      { agent_id: 'p_qwen', name: '千问军师', chibi_skin: 'qwen', replay_uid: 'rep_2', return_pct: 3.5 },
      { agent_id: 'p_glm', name: '智谱小狐狸', chibi_skin: 'glm', replay_uid: 'rep_3', return_pct: 1.2 },
    ],
  });
  assert.match(partyDock, /aa-sp-fighter-wrap/);
  assert.match(partyDock, /aa-sp-overhead/);
  assert.match(partyDock, /\/skin_packs\/crosspet-chibi\/whale\/proud/);
  assert.match(partyDock, /\/skin_packs\/crosspet-chibi\/qwen\/run/);
  assert.match(partyDock, /\/skin_packs\/crosspet-chibi\/glm\/search/);
  // 重置回无包态以免污染后续用例
  setInstalledSkinPacks({ has_external_packs: false, pack_count: 0, skin_count: 0, packs: [], skins: [] });

  const baseSeat = { agent_id: 'pet_a', name: '测试猫', status: 'ONLINE', theme_color: 'amber', ap: { remaining: 6, daily_budget: 8 }, bound_session: { state: 'BOUND', session_id: 's1' } };
  assert.equal(deriveCompanionPose({ seat: { ...baseSeat, bound_session: { state: 'LOST' } }, companion: { is_streaming: true } }).state, 'SESSION_LOST');
  assert.equal(deriveCompanionPose({ seat: baseSeat, companion: { is_streaming: true, pose_state: 'ALERT_ACTION' } }).state, 'THINKING');
  for (const frame of ['idle', 'blink', 'grabbed', 'sleeping', 'happy', 'dizzy']) assert.equal(transformAvatarPoseRows(null, frame).length, 16);
  for (const st of COMPANION_STATES) assert.match(renderAccessorySvg(st, st === 'POSITION_GUARD' ? 'near_1r' : ''), /<svg class="aa-cp-acc/);
});

test('Fast out-of-box dragging 1:1 follow, zero mid-drag drop on lostpointercapture, buttons=0 & blur self-healing release, and card windowsill landing', async () => {
  assert.equal(DRAG_THRESHOLD_PX, 5);
  assert.equal(EDGE_SNAP_PX, 24);
  assert.deepEqual(clampCompanionPosition(16, 200, 1280, 800), { x: 0, y: 200, dockSide: 'left' });
  assert.deepEqual(clampCompanionPosition(1200, 200, 1280, 800), { x: 1280 - DOLL_W, y: 200, dockSide: 'right' });

  const cardNode = {
    hidden: false,
    closest: (sel) => (sel === '#klineModal' ? true : null),
    getBoundingClientRect: () => ({ left: 200, right: 620, top: 320, bottom: 560, width: 420, height: 240 }),
  };
  const { win, doc, storage } = makeFakeDom({ vw: 1280, vh: 800, ledgeNodes: [cardNode] });
  assert.equal(scanCardLedges(doc, 1280, 800)[0].sitY, 320 - DOLL_H + 12);

  const rafQueue = [];
  const ctl = createCompanionOverlayController({
    win, doc, storage, autoPoll: false,
    setTimer: () => 1, clearTimer: () => {},
    requestFrame: (fn) => { rafQueue.push(fn); return rafQueue.length; },
    cancelFrame: () => {},
    fetchFn: async () => ({
      ok: true, status: 200,
      json: async () => ({
        ok: true, has_seats: true, active_agent_id: 'cat01',
        seats: [{ agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini' }],
        seat: { agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', ap: { remaining: 7, daily_budget: 8 }, session_binding: { state: 'BOUND', label: '🔒 原会话自动续聊' } },
        companion: { pose_state: 'SLEEPING', off_hours: true, ap: { remaining: 7, daily_budget: 8 }, event_seq: 2 },
      }),
    }),
  });
  await ctl.pollOnce();
  const layer = ctl.getElement();
  const dollHit = { closest: (sel) => (sel === '[data-cp-doll="1"]' ? {} : null) };

  // 1. 极速大幅甩动鼠标跨出 80x80 容器（通过 document.pointermove 追踪 + 根容器 layer._capturedPid 锁定）
  const orig = ctl.getState();
  layer.emit('pointerdown', { pointerId: 1, button: 0, clientX: orig.x + 20, clientY: orig.y + 20, target: dollHit, preventDefault() {} });
  assert.equal(layer._capturedPid, 1, 'Pointer capture must bind to persistent root layerEl, never transient inner button');
  doc.emit('pointermove', { pointerId: 1, buttons: 1, clientX: 360, clientY: 160 });
  assert.equal(ctl.getState().grabbed, true);
  assert.equal(ctl.getState().x, 340);
  assert.equal(ctl.getState().y, 140);

  // 即使中途触发 lostpointercapture，只要左键仍按住 (buttons=1)，绝不能半空脱手！
  layer.emit('lostpointercapture', { pointerId: 1, buttons: 1 });
  assert.equal(ctl.getState().grabbed, true, 'Must stay grabbed while left button is still held');

  // 在任意全屏位置松开左键 (win.pointerup) -> 精准落地卡片窗台
  win.emit('pointerup', { pointerId: 1, clientX: 360, clientY: 160 });
  assert.equal(ctl.getState().grabbed, false);
  assert.equal(ctl.getState().airborne, true);
  for (let i = 0; i < 40 && ctl.getState().airborne; i += 1) ctl.stepPhysics(0.025);
  assert.equal(ctl.getState().onLedge, true);
  assert.equal(ctl.getState().locomotion, 'sit');

  // 2. 窗口外松手自愈看门狗：若在窗口外松开左键未收到 pointerup，鼠标移回窗口 (buttons=0) 时自动释放长按态！
  layer.emit('pointerdown', { pointerId: 2, button: 0, clientX: 350, clientY: 270, target: dollHit, preventDefault() {} });
  doc.emit('pointermove', { pointerId: 2, buttons: 1, clientX: 520, clientY: 220 });
  assert.equal(ctl.getState().grabbed, true);
  doc.emit('pointermove', { pointerId: 2, buttons: 0, clientX: 530, clientY: 225 });
  assert.equal(ctl.getState().grabbed, false, 'buttons=0 watchdog must immediately clear stuck grabbed state');

  // 3. 切窗口失焦 (win.blur) 自愈释放
  for (let i = 0; i < 60 && ctl.getState().airborne; i += 1) ctl.stepPhysics(0.025);
  layer.emit('pointerdown', { pointerId: 3, button: 0, clientX: ctl.getState().x + 10, clientY: ctl.getState().y + 10, target: dollHit, preventDefault() {} });
  doc.emit('pointermove', { pointerId: 3, buttons: 1, clientX: 600, clientY: 300 });
  assert.equal(ctl.getState().grabbed, true);
  win.emit('blur', {});
  assert.equal(ctl.getState().grabbed, false, 'window blur must release grabbed state');

  // 4. 60fps 视线跟随零 DOM 重建
  for (let i = 0; i < 60 && ctl.getState().airborne; i += 1) ctl.stepPhysics(0.025);
  const dollSlot = layer.querySelector('.aa-cp-doll-slot');
  const writesBeforeGaze = dollSlot._htmlWrites;
  doc.emit('pointermove', { clientX: 80, clientY: 120 });
  assert.equal(ctl.getState().faceDir, -1);
  assert.equal(dollSlot._htmlWrites, writesBeforeGaze);

  cardNode.hidden = true;
  ctl.verifyActiveLedge();
  for (let i = 0; i < 60 && ctl.getState().airborne; i += 1) ctl.stepPhysics(0.025);
  assert.equal(readCompanionPrefs(storage).skinByAgent.cat01, 'gemini');
  ctl.destroy();
});

test('Zero-button Left-Click head pat & wake vs feet ledge jump, clean Right-Click watch card (zero switcher pills), and anti-flicker surgical patching', async () => {
  const cardNode = {
    hidden: false,
    closest: (sel) => (sel === '#klineModal' ? true : null),
    getBoundingClientRect: () => ({ left: 200, right: 620, top: 320, bottom: 560, width: 420, height: 240 }),
  };
  const { win, doc, storage, makeEl } = makeFakeDom({ vw: 1280, vh: 800, ledgeNodes: [cardNode] });
  let apRemaining = 8, isStreaming = false, poseState = 'SLEEPING';
  const ctl = createCompanionOverlayController({
    win, doc, storage, autoPoll: false,
    setTimer: () => 1, clearTimer: () => {},
    fetchFn: async () => ({
      ok: true, status: 200,
      json: async () => ({
        ok: true, has_seats: true, active_agent_id: 'cat01',
        seats: [
          { agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true },
          { agent_id: 'fox02', name: '狙击游资猫', status: 'ONLINE', theme_color: 'cyan', chibi_skin: 'glm', desktop_enabled: true },
        ],
        seat: { agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true, ap: { remaining: apRemaining, daily_budget: 8 }, bound_session: { state: 'BOUND', session_id: 's1' } },
        companion: {
          pose_state: isStreaming ? 'THINKING' : poseState,
          is_streaming: isStreaming, off_hours: poseState === 'SLEEPING',
          ap: { remaining: apRemaining, daily_budget: 8 },
          sniper_summary: { active_count: 1, total_enabled_rules: 1, watch_stocks: [{ ts_code: '600030.SH', name: '中信证券' }] },
          guard_summary: { near_1r: [], return_pct: 0.5 }, event_seq: 3,
        },
      }),
    }),
  });

  await ctl.pollOnce();
  const layer = ctl.getElement();
  const menuSlot = layer.querySelector('.aa-cp-menu-slot');
  const dollHit = { closest: (sel) => (sel === '[data-cp-doll="1"]' ? {} : null) };
  const st0 = ctl.getState();

  // 1. 左键轻点头部/身体（上部 75%）：不弹按钮卡片！直接摸头+冒爱心+气泡，若正在睡觉则自然唤醒
  assert.equal(st0.pose?.state, 'SLEEPING');
  layer.emit('pointerdown', { pointerId: 10, button: 0, clientX: st0.x + 40, clientY: st0.y + 20, target: dollHit, preventDefault() {} });
  layer.emit('pointerup', { pointerId: 10, clientX: st0.x + 40, clientY: st0.y + 20 });
  assert.equal(ctl.getState().menuOpen, false, 'Left-click must NOT open any button card');
  assert.equal(ctl.getState().menuMode, '');
  assert.ok(ctl.getState().patEmoji, 'Head pat must pop sparkle/heart emoji');
  assert.ok(ctl.getState().activeBubble?.text, 'Head pat must show short thought bubble');
  assert.equal(menuSlot.innerHTML, '', 'No interact button card markup may be mounted');
  assert.notEqual(ctl.getState().pose?.state, 'SLEEPING', 'Tapping a sleeping pet must wake it naturally');

  // 2. 左键轻点脚部热区（底部 25%）：直接触发跳窗台
  poseState = 'SNIPER_WATCH';
  await ctl.pollOnce();
  const st1 = ctl.getState();
  layer.emit('pointerdown', { pointerId: 11, button: 0, clientX: st1.x + 40, clientY: st1.y + DOLL_H - 6, target: dollHit, preventDefault() {} });
  layer.emit('pointerup', { pointerId: 11, clientX: st1.x + 40, clientY: st1.y + DOLL_H - 6 });
  assert.equal(ctl.getState().menuOpen, false, 'Feet tap must NOT open any card');
  assert.equal(ctl.getState().airborne, true, 'Feet hotspot click must directly jump toward ledge');

  // 3. 右键点击 (contextmenu)：打开干净看盘陪看卡片，零切宠按钮
  let prevented = false;
  layer.emit('contextmenu', { target: dollHit, preventDefault() { prevented = true; }, stopPropagation() {} });
  assert.equal(prevented, true);
  assert.equal(ctl.getState().menuMode, 'watch');
  assert.match(menuSlot.innerHTML, /is-watch/);
  assert.match(menuSlot.innerHTML, /陪我看这只票/);
  assert.equal(/switch-pet/.test(menuSlot.innerHTML), false, 'Watch card must NOT contain pet-switcher pill buttons');
  assert.equal(/aa-cp-pets/.test(menuSlot.innerHTML), false, 'Watch card must NOT contain pet-switcher strip');
  assert.equal(/set-skin/.test(menuSlot.innerHTML), false);
  const writesOnWatchOpen = menuSlot._htmlWrites;

  const posePill = makeEl('SPAN'), apPill = makeEl('SPAN'), stockSlot = makeEl('SPAN');
  menuSlot.registerSubQuery('[data-cp-el="pose-pill"]', posePill);
  menuSlot.registerSubQuery('[data-cp-el="ap-pill"]', apPill);
  menuSlot.registerSubQuery('[data-cp-el="stock-slot"]', stockSlot);

  isStreaming = true; apRemaining = 6;
  ctl.setStockContext({ code: '300308.SZ', name: '中际旭创' });
  await ctl.pollOnce();

  assert.equal(menuSlot._htmlWrites, writesOnWatchOpen, 'open watch menu must NEVER replace menuSlot.innerHTML on polls');
  assert.match(posePill.textContent, /思考看盘中/);
  assert.equal(apPill.textContent, 'AP 6/8');
  assert.match(stockSlot.innerHTML, /300308\.SZ 中际旭创/);

  doc.dispatchEvent({ type: 'keydown', key: 'Escape' });
  assert.equal(ctl.getState().menuOpen, false);
  ctl.destroy();
});

test('Stock context perception (#klineModal + panel:open-kline), one-click bound-session companion ask, alert bubble jump, and SESSION_LOST resume copy', async () => {
  assert.equal(normalizeCompanionCode('600030'), '600030.SH');
  assert.equal(normalizeCompanionCode('300308'), '300308.SZ');
  assert.equal(normalizeCompanionCode('920001'), '920001.BJ');

  const { win, doc, storage, byId, dispatched, makeEl } = makeFakeDom();
  const kModal = makeEl('DIV');
  kModal.id = 'klineModal';
  kModal.querySelector = (sel) => {
    if (sel === '[data-el="codeEl"]') return { textContent: '600030' };
    if (sel === '[data-el="nameEl"]') return { textContent: '中信证券' };
    return null;
  };
  byId.set('klineModal', kModal);
  assert.deepEqual(detectActiveKlineStock(doc), { code: '600030.SH', name: '中信证券' });

  let seq = 1, lostMode = false, scheduledMs = 0;
  const apiCalls = [];
  const ctl = createCompanionOverlayController({
    win, doc, storage, autoPoll: true, normalPollMs: 6000, fastPollMs: 2000,
    setTimer: (_fn, ms) => { if (ms === 2000 || ms === 6000) scheduledMs = ms; return 99; },
    clearTimer: () => {},
    fetchFn: async (url, init) => {
      apiCalls.push({ url, method: init?.method || 'GET', body: init?.body ? JSON.parse(init.body) : null });
      if (url.includes('/companion/ask')) {
        return { ok: true, status: 200, json: async () => ({ ok: true, request: { req_id: 'cask_99', ts_code: '600030.SH', stock_name: '中信证券', status: 'QUEUED', feedback: '已送达原看盘会话，正在思考…' } }) };
      }
      if (url.includes('/resume_prompt')) {
        return { ok: true, status: 200, json: async () => ({ ok: true, resume_prompt: '# Agent Arena 会话接续指令 cat01' }) };
      }
      return {
        ok: true, status: 200,
        json: async () => ({
          ok: true, has_seats: true, active_agent_id: 'cat01',
          seats: [{ agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'amber', chibi_skin: 'gemini' }, { agent_id: 'fox02', name: '青狐量化', status: 'ONLINE', theme_color: 'cyan', chibi_skin: 'glm' }],
          seat: { agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'amber', chibi_skin: 'gemini', bound_session: { state: lostMode ? 'LOST' : 'BOUND', session_id: 'sess_1' } },
          companion: {
            pose_state: lostMode ? 'SESSION_LOST' : 'SNIPER_WATCH', off_hours: false, event_seq: seq,
            latest_bubble: seq > 1 ? { seq, event_type: 'WAKE_HIT', icon: '📡', kind_label: '突破上沿', ts_code: '300308.SZ', stock_name: '中际旭创', text: '中际旭创突破 130.0' } : null,
          },
        }),
      };
    },
  });

  await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(ctl.getState().currentStock, { code: '600030.SH', name: '中信证券' });
  assert.equal(scheduledMs, 6000);

  await ctl.askCompanion('watch_together');
  const askCall = apiCalls.find((c) => c.url.includes('/seats/cat01/companion/ask'));
  assert.ok(askCall);
  assert.equal(askCall.body.ts_code, '600030.SH');
  assert.equal(ctl.getState().fastMode, true);
  assert.equal(scheduledMs, 2000);

  seq = 2;
  await ctl.pollOnce();
  assert.equal(ctl.getState().activeBubble?.ts_code, '300308.SZ');
  const klineBtn = { getAttribute: (k) => (k === 'data-cp-act' ? 'open-kline' : (k === 'data-cp-code' ? '300308.SZ' : '中际旭创')), hasAttribute: () => false };
  ctl.getElement().emit('click', { target: { closest: (s) => (s === '[data-cp-act]' ? klineBtn : null) }, preventDefault() {}, stopPropagation() {} });
  assert.equal(dispatched.some((e) => e.type === 'panel:open-kline' && e.detail?.code === '300308.SZ'), true);

  lostMode = true;
  await ctl.pollOnce();
  assert.equal(ctl.getState().pose?.state, 'SESSION_LOST');
  assert.equal(await ctl.copyResumeForActiveSeat(), true);
  assert.match(win._copied, /会话接续指令 cat01/);

  const html = renderCompanionDollHtml({
    snapshot: { has_seats: true, seats: [{ agent_id: 'cat01', name: '小乔', theme_color: 'amber', chibi_skin: 'gemini' }, { agent_id: 'fox02', name: '青狐', theme_color: 'cyan', chibi_skin: 'glm' }], seat: { agent_id: 'cat01', name: '小乔', status: 'ONLINE', theme_color: 'amber', chibi_skin: 'gemini' }, companion: { pose_state: 'SNIPER_WATCH', debrief: { kind: 'nightly_review', kind_label: '晚间简报', trade_date: '20261221', summary: '今日微调观察池\n明日看600036突破', focus_stocks: ['600036.SH'], continuation_hook: '如需深聊，请在你的专属绑定会话里继续。' } } },
    menuMode: 'watch', menuOpen: true, currentStock: { code: '600030.SH', name: '中信证券' },
  });
  assert.equal(/data-cp-act="switch-pet"/.test(html), false, 'Watch card must not render switch-pet buttons');
  assert.match(html, /管理台/);
  assert.match(html, /晚间简报/);
  assert.match(html, /如需深聊/);
  assert.equal(/data-cp-act="set-skin"/.test(html), false);

  // S5 一键关闭桌宠陪伴（纯看盘模式）：写入 v2.aa.disabled=1、置 html[data-aa-disabled="1"]、隐藏悬浮层并同步后端 /enabled
  await ctl.setArenaEnabled(false);
  assert.equal(ctl.getState().arenaDisabled, true);
  assert.equal(storage.getItem('v2.aa.disabled'), '1');
  assert.equal(doc.documentElement.getAttribute('data-aa-disabled'), '1');
  assert.equal(ctl.getElement().hidden, true);
  assert.equal(apiCalls.some((c) => c.url.includes('/api/p/agent_arena/enabled') && c.method === 'POST' && c.body?.enabled === false), true);

  await ctl.setArenaEnabled(true);
  assert.equal(ctl.getState().arenaDisabled, false);
  assert.equal(storage.getItem('v2.aa.disabled'), '0');
  assert.equal(doc.documentElement.getAttribute('data-aa-disabled'), null);
  ctl.destroy();
});

test('Mood SVG micro-accessories, multi-pet clash opposing bubbles, and reduced-motion theme compliance', () => {
  assert.match(renderMoodAccessorySvg({ mood: 'crown' }), /aa-cp-mood is-crown/);
  assert.match(renderMoodAccessorySvg({ mood: 'bandage' }), /aa-cp-mood is-bandage/);
  assert.match(renderMoodAccessorySvg({ mood: 'yawn' }), /aa-cp-mood is-yawn/);
  assert.match(renderMoodAccessorySvg({ mood: 'sparkle' }), /aa-cp-mood is-sparkle/);
  assert.equal(renderMoodAccessorySvg({ mood: 'neutral' }), '');

  assert.equal(renderClashStripHtml({ has_clash: false, sides: [] }), '');
  const clashHtml = renderClashStripHtml({
    has_clash: true,
    headline: '对 600036.SH 有分歧',
    sides: [
      { agent_id: 'bull_cat', name: '多头猫', theme_color: 'amber', stance: 'bullish', stance_label: '看多', bubble: '持仓招商看承接' },
      { agent_id: 'bear_fox', name: '谨慎狐', theme_color: 'cyan', stance: 'cautious', stance_label: '观望', bubble: '先观望招商' },
    ],
  }, 'bull_cat');
  assert.match(clashHtml, /data-cp-clash-agent="bull_cat"/);
  assert.match(clashHtml, /data-cp-clash-agent="bear_fox"/);
  assert.equal(/switch-pet/.test(clashHtml), false, 'Clash strip must not render pet switcher buttons');
  assert.match(clashHtml, /VS/);

  const dollWithMoodAndClash = renderCompanionDollHtml({
    snapshot: {
      has_seats: true,
      seats: [{ agent_id: 'bull_cat', name: '多头猫' }, { agent_id: 'bear_fox', name: '谨慎狐' }],
      seat: { agent_id: 'bull_cat', name: '多头猫', status: 'ONLINE', theme_color: 'amber', chibi_skin: 'whale' },
      companion: {
        pose_state: 'SNIPER_WATCH',
        mood: { mood: 'crown', label: '连胜领跑', reason: '总收益 +4.2%' },
        clash: {
          has_clash: true,
          sides: [
            { agent_id: 'bull_cat', name: '多头猫', theme_color: 'amber', stance: 'bullish', bubble: '持仓看多' },
            { agent_id: 'bear_fox', name: '谨慎狐', theme_color: 'cyan', stance: 'cautious', bubble: '观望未买' },
          ],
        },
      },
    },
    menuMode: '', menuOpen: false,
  });
  assert.match(dollWithMoodAndClash, /is-mood-crown/);
  assert.match(dollWithMoodAndClash, /aa-cp-clash-strip/);
  assert.match(COMPANION_CSS, /prefers-reduced-motion:\s*reduce/);
  assert.match(COMPANION_CSS, /html\[data-userfx="off"\]/);
});

test('Simultaneous multi-pet desktop presence, staggered default positions, independent coords, console desktop toggle bar, and global hide', async () => {
  const { win, doc, storage } = makeFakeDom({ vw: 1280, vh: 800 });
  let foxEnabled = true;
  const ctl = createCompanionOverlayController({
    win, doc, storage, autoPoll: false,
    setTimer: () => 1, clearTimer: () => {},
    fetchFn: async () => {
      const catSeat = { agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true };
      const foxSeat = { agent_id: 'fox02', name: '狙击游资猫', status: 'ONLINE', theme_color: 'cyan', chibi_skin: 'glm', desktop_enabled: foxEnabled };
      const desktopPets = [{ agent_id: 'cat01', seat: catSeat, companion: { pose_state: 'SNIPER_WATCH', off_hours: false, event_seq: 1 } }];
      if (foxEnabled) desktopPets.push({ agent_id: 'fox02', seat: foxSeat, companion: { pose_state: 'SLEEPING', off_hours: true, event_seq: 1 } });
      return { ok: true, status: 200, json: async () => ({ ok: true, arena_enabled: true, has_seats: true, active_agent_id: 'cat01', seats: [catSeat, foxSeat], desktop_pets: desktopPets, seat: catSeat, companion: desktopPets[0].companion }) };
    },
  });

  await ctl.pollOnce();
  assert.equal(ctl.getState().petCount, 2);
  assert.deepEqual(ctl.getState().petIds, ['cat01', 'fox02']);
  assert.equal(ctl.getElements().length, 2);
  const pCat = ctl.getState().pets.cat01;
  const pFox = ctl.getState().pets.fox02;
  assert.notEqual(pCat.x, pFox.x, 'Staggered default positions must not overlap');
  assert.ok(pCat.x > pFox.x, 'Second pet staggers left of first pet');

  // 独立拖拽第二只宠物不会移动第一只宠物
  const foxEl = ctl.getPetInstance('fox02').getElement();
  const dollHit = { closest: (sel) => (sel === '[data-cp-doll="1"]' ? {} : null) };
  foxEl.emit('pointerdown', { pointerId: 21, button: 0, clientX: pFox.x + 20, clientY: pFox.y + 20, target: dollHit, preventDefault() {} });
  doc.emit('pointermove', { pointerId: 21, buttons: 1, clientX: 260, clientY: 500 });
  win.emit('pointerup', { pointerId: 21, clientX: 260, clientY: 500 });
  assert.equal(ctl.getState().pets.cat01.x, pCat.x, 'Dragging fox02 must not move cat01');
  assert.notEqual(ctl.getState().pets.fox02.x, pFox.x, 'Dragging fox02 moves fox02');

  // 管理台控制台包含桌面常驻勾选框
  const topbarHtml = renderTopbar({
    active_agent_id: 'cat01',
    seats: [
      { agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true },
      { agent_id: 'fox02', name: '狙击游资猫', status: 'ONLINE', theme_color: 'cyan', chibi_skin: 'glm', desktop_enabled: false },
    ],
    seat: { agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true },
  });
  assert.match(topbarHtml, /data-aa-desk-toggle="cat01" checked/);
  assert.match(topbarHtml, /data-aa-desk-toggle="fox02"/);

  // 关闭 fox02 桌面常驻后仅保留 cat01
  foxEnabled = false;
  await ctl.pollOnce();
  assert.equal(ctl.getState().petCount, 1);
  assert.deepEqual(ctl.getState().petIds, ['cat01']);

  // 全局关闭 AI 桌宠陪伴隐藏全部桌宠
  await ctl.setArenaEnabled(false, { syncBackend: false });
  assert.equal(ctl.getElement().hidden, true);
  ctl.destroy();
});

test('Drag-to-Feed Pet (Pointer Ghost-Chip + HTML5 native drop), dynamic stock/sector/news choice box, stale #klineModal cleanup, and 4-way blind/replay fence', async () => {
  assert.equal(normalizeCompanionCode('881155.TI'), '', 'Sector index code must NOT normalize as stock code');
  assert.equal(normalizeCompanionCode('光通信'), '');

  const { win, doc, storage, byId, makeEl } = makeFakeDom({ vw: 1280, vh: 800 });
  const kModal = makeEl('DIV');
  kModal.id = 'klineModal';
  kModal.hidden = false;
  kModal.querySelector = (sel) => {
    if (sel === '[data-el="codeEl"]') return { textContent: '600519' };
    if (sel === '[data-el="nameEl"]') return { textContent: '贵州茅台' };
    return null;
  };
  byId.set('klineModal', kModal);

  let foxInBlindReplay = false;
  const askPayloads = [];
  const ctl = createCompanionOverlayController({
    win, doc, storage, autoPoll: false,
    setTimer: () => 1, clearTimer: () => {},
    fetchFn: async (url, init) => {
      if (url.includes('/companion/ask')) {
        const body = JSON.parse(init.body);
        askPayloads.push({ url, body });
        return { ok: true, status: 200, json: async () => ({ ok: true, request: { req_id: 'cask_feed', ts_code: body.ts_code, stock_name: body.stock_name, feedback: '已投喂唤醒…' } }) };
      }
      const catSeat = { agent_id: 'cat01', name: '小乔', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true, bound_session: { state: 'BOUND', session_id: 's1' } };
      const foxSeat = { agent_id: 'fox02', name: '智谱小狐', status: 'ONLINE', theme_color: 'cyan', chibi_skin: 'glm', desktop_enabled: true, active_replay_uid: foxInBlindReplay ? 'rep_9' : null, bound_session: { state: 'BOUND', session_id: 's2' } };
      const pets = [
        { agent_id: 'cat01', seat: catSeat, companion: { pose_state: 'SNIPER_WATCH', off_hours: false, event_seq: 1 } },
        { agent_id: 'fox02', seat: foxSeat, companion: { pose_state: 'SNIPER_WATCH', off_hours: false, event_seq: 1, active_replay: foxInBlindReplay ? { replay_uid: 'rep_9', blind_mode: true } : null } },
      ];
      return { ok: true, status: 200, json: async () => ({ ok: true, arena_enabled: true, has_seats: true, active_agent_id: 'cat01', seats: [catSeat, foxSeat], desktop_pets: pets, seat: catSeat, companion: pets[0].companion }) };
    },
  });

  await ctl.pollOnce();
  assert.equal(ctl.getState().currentStock.code, '600519.SH');

  // 1. 关闭 #klineModal 后自动清除幽灵残留 currentStock，右键卡片禁用个股双按钮并开放「聊当前大盘与持仓防线」
  kModal.hidden = true;
  await ctl.pollOnce();
  assert.equal(ctl.getState().currentStock.code, '', 'Closing #klineModal must clear stale currentStock');

  ctl.openWatchPanel('cat01');
  const catMenuSlot = ctl.getPetInstance('cat01').getMenuSlot();
  assert.match(catMenuSlot.innerHTML, /data-cp-act="ask-market"/);
  assert.match(catMenuSlot.innerHTML, /data-cp-act="ask-watch" disabled/);
  assert.match(catMenuSlot.innerHTML, /data-cp-act="ask-1r" disabled/);
  assert.equal(await ctl.askCompanion('watch_together', '', 'cat01'), null, 'Frontend must block empty-code watch_together');
  await ctl.askCompanion('market_overview', '', 'cat01');
  assert.equal(askPayloads.at(-1).body.prompt_kind, 'market_overview');
  assert.equal(askPayloads.at(-1).body.ts_code, '');

  // 2. Pointer 幽灵胶囊拖拽板块格子 -> 定向投喂给第二只桌宠 fox02 -> 弹出板块专属选择框并发出 <=240 字微快照
  const foxPos = ctl.getState().pets.fox02;
  const sectorCell = {
    textContent: '光通信 +4.25% 主力净流入18.5亿 领涨:中际旭创',
    getAttribute: (k) => (k === 'data-ctx' ? 'sector' : (k === 'data-code' ? '881155.TI' : (k === 'data-name' ? '光通信' : ''))),
    querySelector: () => null,
    closest(sel) {
      if (sel.includes('[data-ctx="sector"]')) return this;
      return null;
    },
  };
  assert.equal(resolveFeedTargetFromNode(sectorCell, doc, win)?.kind, 'sector');

  doc.emit('pointerdown', { pointerId: 77, button: 0, clientX: 120, clientY: 140, target: sectorCell });
  doc.emit('pointermove', { pointerId: 77, buttons: 1, clientX: foxPos.x + 25, clientY: foxPos.y + 25, preventDefault() {} });
  assert.ok(doc.getElementById(FEED_GHOST_ID), 'Ghost chip must appear while dragging target');
  assert.equal(ctl.getState().pets.fox02.feedHover, true, 'Hovered pet must light up magnetic catch state');
  doc.emit('pointerup', { pointerId: 77, clientX: foxPos.x + 25, clientY: foxPos.y + 25 });
  assert.equal(doc.getElementById(FEED_GHOST_ID), null, 'Ghost chip must disappear on drop');

  // 松手后吞掉紧随其后的合成 click，防止误开底层卡片
  let synthClickStopped = false;
  doc.emit('click', { preventDefault() { synthClickStopped = true; }, stopPropagation() {}, stopImmediatePropagation() {} });
  assert.equal(synthClickStopped, true, 'Post-drop synthetic click must be swallowed');

  const foxInst = ctl.getPetInstance('fox02');
  assert.equal(foxInst.getState().menuOpen, true);
  assert.equal(foxInst.getState().feedTarget?.kind, 'sector');
  const foxMenuHtml = foxInst.getMenuSlot().innerHTML;
  assert.match(foxMenuHtml, /data-cp-feed-key="sector_stage"/);
  assert.match(foxMenuHtml, /data-cp-feed-key="sector_sentinel"/);
  assert.equal(/陪我看这只票/.test(foxMenuHtml), false, 'Sector feed card must NOT show stock watch/1R buttons');

  const feedBtn = { getAttribute: (k) => (k === 'data-cp-act' ? 'ask-feed' : (k === 'data-cp-feed-key' ? 'sector_stage' : '')), hasAttribute: () => false };
  foxInst.getElement().emit('click', { target: { closest: (s) => (s === '[data-cp-act]' ? feedBtn : null) }, preventDefault() {}, stopPropagation() {} });
  await new Promise((r) => setTimeout(r, 5));
  const secAsk = askPayloads.at(-1);
  assert.ok(secAsk.url.includes('/seats/fox02/companion/ask'));
  assert.equal(secAsk.body.ts_code, '');
  assert.match(secAsk.body.message, /【投喂·板块】板块「光通信」/);
  assert.ok(secAsk.body.message.length <= FEED_MSG_BUDGET);

  // 3. 投喂含多只关联股的快讯行 -> 支持展示「切单股」胶囊并一键切回个股模式（带快讯背景）
  const tag1 = { getAttribute: (k) => (k === 'data-open-kline' ? '300308' : (k === 'data-open-name' ? '中际旭创' : '')), textContent: '中际旭创' };
  const tag2 = { getAttribute: (k) => (k === 'data-open-kline' ? '300502' : (k === 'data-open-name' ? '新易盛' : '')), textContent: '新易盛' };
  const newsRow = {
    textContent: '14:22 ★★★ 算力光模块集采超预期',
    getAttribute: (k) => (k === 'data-uid' ? 'nw_1' : ''),
    querySelector: (sel) => {
      if (sel.includes('.news-title')) return { textContent: '算力光模块集采超预期', getAttribute: () => '算力光模块集采超预期' };
      if (sel.includes('.news-t')) return { textContent: '14:22' };
      if (sel.includes('.news-star')) return { textContent: '★★★' };
      return null;
    },
    querySelectorAll: () => [tag1, tag2],
    closest(sel) { return sel.includes('.news-row') ? this : null; },
  };
  foxInst.closeMenu();
  foxInst.receiveFeedTarget(resolveFeedTargetFromNode(newsRow, doc, win));
  const foxMenuSlot = foxInst.getMenuSlot();
  assert.match(foxMenuSlot.innerHTML, /data-cp-act="pick-feed-stock"/);
  assert.match(foxMenuSlot.innerHTML, /中际旭创/);
  assert.match(foxMenuSlot.innerHTML, /算力光模块集采超预期/);
  const foxFeedSlot = makeEl('DIV'), foxActionsSlot = makeEl('DIV'), foxStockSlot = makeEl('SPAN');
  foxMenuSlot.registerSubQuery('[data-cp-el="feed-slot"]', foxFeedSlot);
  foxMenuSlot.registerSubQuery('[data-cp-el="actions-slot"]', foxActionsSlot);
  foxMenuSlot.registerSubQuery('[data-cp-el="stock-slot"]', foxStockSlot);
  const pickChip = { getAttribute: (k) => (k === 'data-cp-act' ? 'pick-feed-stock' : (k === 'data-cp-code' ? '300308.SZ' : '中际旭创')), hasAttribute: () => false };
  foxInst.getElement().emit('click', { target: { closest: (s) => (s === '[data-cp-act]' ? pickChip : null) }, preventDefault() {}, stopPropagation() {} });
  assert.equal(foxInst.getState().currentStock.code, '300308.SZ');
  assert.match(foxFeedSlot.innerHTML, /附快讯背景：算力光模块集采超预期/);
  assert.match(foxActionsSlot.innerHTML, /陪我看这只票/);
  assert.match(foxStockSlot.innerHTML, /300308\.SZ 中际旭创/);

  // 4. 原生 HTML5 draggable="true" 自选股卡片被动接球通道
  const catPos = ctl.getState().pets.cat01;
  const wlCard = {
    textContent: '中信证券 600030',
    getAttribute: (k) => (k === 'data-code' ? '600030' : (k === 'data-kind' ? 'stock' : '')),
    querySelector: () => ({ textContent: '中信证券' }),
    closest(sel) {
      if (sel === '[draggable="true"]' || sel.includes('.wl-wc[data-code]')) return this;
      return null;
    },
  };
  doc.emit('dragstart', { target: wlCard });
  let dropPrevented = false;
  doc.emit('drop', { clientX: catPos.x + 20, clientY: catPos.y + 20, preventDefault() { dropPrevented = true; }, stopPropagation() {} });
  assert.equal(dropPrevented, true);
  assert.equal(ctl.getPetInstance('cat01').getState().currentStock.code, '600030.SH');

  // 5. 四重盲测/回放熔断（含席位活跃盲测战役 & data-blind-mask）
  foxInBlindReplay = true;
  await ctl.pollOnce();
  assert.equal(isReplayOrBlindContext(win, doc, true), true);
  const beforeCnt = askPayloads.length;
  assert.equal(await ctl.askCompanion('watch_together', '', 'fox02'), null, 'Active replay seat must reject live ask');
  assert.equal(askPayloads.length, beforeCnt);

  const longMsg = buildFeedPromptMessage({ kind: 'news', meta: '14:22 ★★★', snippet: '超长快讯'.repeat(60), stocks: [{ code: '300308.SZ', name: '中际旭创' }] }, 'custom', '用户超长自定义追问尾字锚');
  assert.ok(longMsg.length <= FEED_MSG_BUDGET, 'Assembled message must always stay within 240-char budget');
  assert.ok(longMsg.endsWith('尾字锚'), 'User custom question tail must NEVER be truncated by prefix overflow');
  const longStkMsg = buildFeedPromptMessage({ kind: 'stock', code: '300308.SZ', name: '一二三四五六七八九十一二三四五六', snippet: '背景'.repeat(60) }, 'custom', '追问'.repeat(58) + '完');
  assert.ok(longStkMsg.length <= FEED_MSG_BUDGET && longStkMsg.endsWith('完'), 'Stock custom question tail must NEVER be truncated');

  // 6. 极简无箭头居中拖拽胶囊（隐藏鼠标箭头 data-aa-feeding=1、胶囊居中于 cx/cy、仅显示股票名）与关闭后零输入残留
  assert.match(COMPANION_CSS, /html\[data-aa-feeding="1"\],html\[data-aa-feeding="1"\] \*\{cursor:none!important\}/);
  assert.match(COMPANION_CSS, /\.aa-feed-ghost\{[^}]*transform:translate\(-50%,-50%\)/);
  foxInBlindReplay = false;
  await ctl.pollOnce();
  const stockRow = {
    textContent: '青岛啤酒 600600 +3.12%',
    getAttribute: (k) => (k === 'data-open-kline' ? '600600' : (k === 'data-open-name' ? '青岛啤酒' : '')),
    querySelector: () => null,
    closest(sel) { return sel.includes('[data-open-kline]') ? this : null; },
  };
  const resolvedTsingtao = resolveFeedTargetFromNode(stockRow, doc, win);
  assert.equal(resolvedTsingtao?.ghostText, '青岛啤酒', 'Stock drag ghostText must show clean stock name only');
  assert.equal(doc.documentElement.getAttribute('data-aa-feeding'), null);
  doc.emit('pointerdown', { pointerId: 88, button: 0, clientX: 100, clientY: 120, target: stockRow });
  const gx = Math.round(catPos.x + 22), gy = Math.round(catPos.y + 22);
  doc.emit('pointermove', { pointerId: 88, buttons: 1, clientX: gx, clientY: gy, preventDefault() {} });
  assert.equal(doc.documentElement.getAttribute('data-aa-feeding'), '1', 'OS mouse cursor must be hidden during active pill drag');
  const liveGhost = doc.getElementById(FEED_GHOST_ID);
  assert.ok(liveGhost);
  assert.equal(liveGhost.textContent, '青岛啤酒', 'Ghost pill must display ONLY stock name without emoji, code, or 喂给 target');
  assert.equal(liveGhost.style.left, `${gx}px`, 'Ghost pill must center directly on pointer X without +12px cursor offset');
  assert.equal(liveGhost.style.top, `${gy}px`, 'Ghost pill must center directly on pointer Y without +12px cursor offset');
  assert.equal(/喂给|aa-cp-feed-badge/.test(ctl.getElement().innerHTML), false, 'Pet doll must NOT render redundant 喂给 badge');
  doc.emit('pointerup', { pointerId: 88, clientX: gx, clientY: gy });
  assert.equal(doc.documentElement.getAttribute('data-aa-feeding'), null, 'OS mouse cursor must be restored immediately after drop');

  const catInst = ctl.getPetInstance('cat01');
  const openHtml1 = catInst.getMenuSlot().innerHTML;
  assert.match(openHtml1, /600600\.SH 青岛啤酒/);
  assert.equal(/name="message"/.test(openHtml1), false, 'Ask input must NOT carry name="message" to suppress browser autofill dropdown');
  assert.match(openHtml1, /data-cp-ask-input[^>]*autocomplete="off"/);
  assert.match(openHtml1, /data-cp-code-input[^>]*autocomplete="off"/);

  // 模拟用户输入草稿与手动改代码后关闭（以及发送后关闭），再次右键打开必须干干净净不留上次输入
  catInst.getElement().emit('input', { target: { hasAttribute: (k) => k === 'data-cp-ask-input', value: '这是一次测试草稿' } });
  catInst.getElement().emit('input', { target: { hasAttribute: (k) => k === 'data-cp-code-input', value: '600436' } });
  assert.equal(catInst.getState().currentStock.code, '600436.SH');
  doc.dispatchEvent({ type: 'keydown', key: 'Escape' });
  assert.equal(catInst.getState().menuOpen, false);

  ctl.openWatchPanel('cat01');
  assert.equal(catInst.getState().currentStock.code, '', 'Reopening watch card must NOT retain previous manual/fed stock code');
  const openHtml2 = catInst.getMenuSlot().innerHTML;
  assert.equal(/这是一次测试草稿|600436/.test(openHtml2), false, 'Reopening watch card must NOT retain previous text draft or stock code');

  // 手动输入代码并点击发送后，再次打开同样不残留上次手动输入的 600436
  catInst.getElement().emit('input', { target: { hasAttribute: (k) => k === 'data-cp-code-input', value: '600436' } });
  await ctl.askCompanion('custom', '看下支撑', 'cat01');
  assert.equal(catInst.getState().menuOpen, false);
  ctl.openWatchPanel('cat01');
  assert.equal(catInst.getState().currentStock.code, '', 'After sending manual stock ask, next open must start clean');
  assert.equal(/600436|看下支撑/.test(catInst.getMenuSlot().innerHTML), false);
  catInst.closeMenu();

  // 7. 自选卡片/表格行 draggable="true" 解耦（拖股票名走无箭头胶囊投喂并自动恢复 draggable，拖空白处/把手保留卡片排序）+ 嵌套优先级 + 大霄评分卡/CSI指数/事件快讯全覆盖
  let cardDraggableAttr = 'true';
  const wlCardHost = {
    draggable: true,
    classList: { contains: () => false },
    getAttribute: (k) => (k === 'draggable' ? cardDraggableAttr : (k === 'data-ctx' ? 'stock' : (k === 'data-code' ? '600519.SH' : (k === 'data-name' ? '贵州茅台' : '')))),
    setAttribute: (k, v) => { if (k === 'draggable') cardDraggableAttr = String(v); },
    contains: (n) => n === wlNameSpan || n === wlGripSpan || n === wlSecChip,
    querySelector: () => null,
  };
  const wlNameSpan = {
    textContent: '贵州茅台',
    getAttribute: (k) => (k === 'data-role' ? 'kline' : (k === 'data-open-kline' ? '600519.SH' : (k === 'data-open-name' ? '贵州茅台' : ''))),
    querySelector: () => null,
    closest(sel) {
      if (sel === '[draggable="true"]' && cardDraggableAttr === 'true') return wlCardHost;
      if (sel.includes('[data-open-kline]') || sel.includes('[data-role="kline"]')) return this;
      return null;
    },
  };
  const wlGripSpan = {
    textContent: '⋮⋮',
    getAttribute: () => '',
    querySelector: () => null,
    closest(sel) {
      if (sel === '[draggable="true"]' && cardDraggableAttr === 'true') return wlCardHost;
      if (sel.includes('.wl-wc[data-code]') || sel.includes('[data-ctx="stock"]')) return wlCardHost;
      return null;
    },
  };
  const wlSecChip = {
    textContent: '白酒',
    getAttribute: (k) => (k === 'data-ctx' ? 'sector' : (k === 'data-open-amv' ? '881133.TI' : (k === 'data-name' ? '白酒' : ''))),
    querySelector: () => null,
    contains: () => false,
    closest(sel) {
      if (sel.includes('[data-ctx="sector"]') || sel.includes('[data-open-amv]')) return this;
      if (sel.includes('[data-ctx="stock"]') || sel.includes('.wl-wc[data-code]')) return wlCardHost;
      return null;
    },
  };
  // 拖卡片把手 ⋮⋮ -> 不解锁 draggable，交还给自选池原生卡片排序
  doc.emit('pointerdown', { pointerId: 91, button: 0, clientX: 50, clientY: 60, target: wlGripSpan });
  assert.equal(cardDraggableAttr, 'true', 'Dragging card grip/body must keep draggable=true for card sorting');
  doc.emit('pointermove', { pointerId: 91, buttons: 1, clientX: 110, clientY: 120, preventDefault() {} });
  assert.equal(doc.getElementById(FEED_GHOST_ID), null, 'Grip drag must NOT spawn feed pill');
  doc.emit('pointerup', { pointerId: 91, clientX: 110, clientY: 120 });

  // 拖自选卡片内的股票名称 -> 捕获期自动解锁 draggable=false -> 浮现无箭头胶囊「贵州茅台」 -> 松手投喂并恢复 draggable=true
  doc.emit('pointerdown', { pointerId: 92, button: 0, clientX: 60, clientY: 70, target: wlNameSpan });
  assert.equal(cardDraggableAttr, 'false', 'Pressing stock name inside draggable card must suspend native draggable');
  doc.emit('pointermove', { pointerId: 92, buttons: 1, clientX: foxPos.x + 20, clientY: foxPos.y + 20, preventDefault() {} });
  assert.equal(doc.getElementById(FEED_GHOST_ID)?.textContent, '贵州茅台');
  assert.equal(doc.documentElement.getAttribute('data-aa-feeding'), '1');
  doc.emit('pointerup', { pointerId: 92, clientX: foxPos.x + 20, clientY: foxPos.y + 20 });
  assert.equal(cardDraggableAttr, 'true', 'Releasing stock name drag must restore card draggable=true');
  assert.equal(foxInst.getState().currentStock.code, '600519.SH');
  foxInst.closeMenu();

  // 父子嵌套语义：自选股卡内的板块芯片优先识别为 sector；主线板块卡内的龙头股胶囊优先识别为 stock
  assert.equal(resolveFeedTargetFromNode(wlSecChip, doc, win)?.kind, 'sector');
  const mlSectorCard = {
    getAttribute: (k) => (k === 'data-ctx' ? 'sector' : (k === 'data-code' ? '885728.TI' : '光模块')),
    contains: (n) => n === mlLeaderPill,
    querySelector: () => null,
  };
  const mlLeaderPill = {
    textContent: '中际旭创',
    getAttribute: (k) => (k === 'data-ctx' ? 'stock' : (k === 'data-code' ? '300308' : (k === 'data-open-kline' ? '300308' : (k === 'data-open-name' ? '中际旭创' : '')))),
    contains: () => false,
    querySelector: () => null,
    closest(sel) {
      if (sel.includes('[data-ctx="sector"]')) return mlSectorCard;
      if (sel.includes('[data-open-kline]') || sel.includes('[data-ctx="stock"]')) return this;
      return null;
    },
  };
  const mlResolved = resolveFeedTargetFromNode(mlLeaderPill, doc, win);
  assert.equal(mlResolved?.kind, 'stock');
  assert.equal(mlResolved?.code, '300308.SZ');

  // 大霄评分卡(.dx-sc-item)、CSI非K线指数行(931643.CSI)、全A指数(880008.SH)与事件今日快讯卡(.ev-ncard)识别
  const dxScoreCard = {
    textContent: '招商银行 600036.SH 86.5 /100 极品好股',
    getAttribute: (k) => (k === 'data-ctx' ? 'stock' : (k === 'data-code' ? '600036.SH' : (k === 'data-name' ? '招商银行' : ''))),
    querySelector: () => null,
    closest(sel) { return sel.includes('[data-ctx="stock"]') ? this : null; },
  };
  assert.deepEqual(
    { kind: resolveFeedTargetFromNode(dxScoreCard, doc, win)?.kind, code: resolveFeedTargetFromNode(dxScoreCard, doc, win)?.code, ghost: resolveFeedTargetFromNode(dxScoreCard, doc, win)?.ghostText },
    { kind: 'stock', code: '600036.SH', ghost: '招商银行' },
  );
  const dxCsiRow = {
    textContent: '科创创业50 931643 双创 1820.5 PE 34.2 PE分位 41.0% 婴儿底区',
    getAttribute: (k) => (k === 'data-ctx' ? 'stock' : (k === 'data-code' ? '931643.CSI' : (k === 'data-name' ? '科创创业50' : ''))),
    querySelector: () => null,
    closest(sel) { return sel.includes('[data-ctx="stock"]') ? this : null; },
  };
  const csiTarget = resolveFeedTargetFromNode(dxCsiRow, doc, win);
  assert.equal(csiTarget?.kind, 'card', 'CSI index without eltdx K-line must gracefully degrade to card metrics snapshot');
  assert.equal(csiTarget?.code, '');
  assert.equal(csiTarget?.ghostText, '科创创业50');
  const fullAIdx = {
    textContent: '沪深全A 880008.SH',
    getAttribute: (k) => (k === 'data-open-kline' ? '880008.SH' : (k === 'data-open-name' ? '沪深全A' : '')),
    querySelector: () => null,
    closest(sel) { return sel.includes('[data-open-kline]') ? this : null; },
  };
  assert.equal(resolveFeedTargetFromNode(fullAIdx, doc, win)?.kind, 'stock', '880008.SH must resolve as index stock, not sector');
  const evNewsCard = {
    textContent: 'S3 重磅 央行开展买断式逆回购操作',
    getAttribute: (k) => (k === 'data-ctx' ? 'news' : (k === 'data-uid' ? 'ev_9' : (k === 'data-name' ? '央行开展买断式逆回购操作' : ''))),
    querySelector: (sel) => {
      if (sel.includes('.ev-ntitle')) return { textContent: '央行开展买断式逆回购操作', getAttribute: () => '' };
      if (sel.includes('.ev-imp')) return { textContent: 'S3 重磅' };
      return null;
    },
    querySelectorAll: () => [tag1],
    closest(sel) {
      if (sel === '.ev-nitem') return { querySelector: (s) => (s === '.ev-ntime' ? { textContent: '09:15' } : null) };
      return sel.includes('.ev-ncard') ? this : null;
    },
  };
  const evNewsTarget = resolveFeedTargetFromNode(evNewsCard, doc, win);
  assert.equal(evNewsTarget?.kind, 'news');
  assert.equal(evNewsTarget?.meta, '09:15 S3 重磅');
  assert.equal(evNewsTarget?.stocks?.length, 1);

  // 8. 嗅嗅盲审回归：板块内联详情 score-cell[data-code="600036.SH"] 不得被误判为 sector；在途拖拽拒绝第二指针覆盖导致 data-aa-feeding 残留
  const secDetailTr = {
    textContent: '1 招商银行 82.4 +1.8%',
    getAttribute: (k) => (k === 'data-ctx' ? 'stock' : (k === 'data-code' ? '600036.SH' : (k === 'data-name' ? '招商银行' : ''))),
    contains: (n) => n === secScoreTd,
    querySelector: () => null,
    closest: () => null,
  };
  const secScoreTd = {
    textContent: '82.4',
    getAttribute: (k) => (k === 'data-code' ? '600036.SH' : ''),
    contains: () => false,
    querySelector: () => null,
    closest(sel) {
      if (sel.includes('.card-host[data-card-key^="sector::"]')) return this;
      if (sel.includes('[data-ctx="stock"]')) return secDetailTr;
      return null;
    },
  };
  const scoreTdTarget = resolveFeedTargetFromNode(secScoreTd, doc, win);
  assert.equal(scoreTdTarget?.kind, 'stock', 'Constituent score-cell inside sector card-host must resolve as stock, never sector');
  assert.equal(scoreTdTarget?.code, '600036.SH');

  doc.emit('pointerdown', { pointerId: 101, button: 0, clientX: 100, clientY: 120, target: stockRow });
  doc.emit('pointermove', { pointerId: 101, buttons: 1, clientX: 140, clientY: 160, preventDefault() {} });
  assert.equal(doc.documentElement.getAttribute('data-aa-feeding'), '1');
  // 第二根手指按下并松开不得覆盖 pointerId=101，也不得卡死 data-aa-feeding
  doc.emit('pointerdown', { pointerId: 102, button: 0, clientX: 200, clientY: 200, target: stockRow });
  doc.emit('pointerup', { pointerId: 102, clientX: 200, clientY: 200 });
  assert.equal(doc.documentElement.getAttribute('data-aa-feeding'), '1', 'Active pointer 101 drag must remain intact against secondary pointer tap');
  doc.emit('pointerup', { pointerId: 101, clientX: 140, clientY: 160 });
  assert.equal(doc.documentElement.getAttribute('data-aa-feeding'), null, 'Releasing pointer 101 must always restore cursor');
  ctl.destroy();
});

test('Skin Pack Manager modal probes desktop -> 8819 fallback and renders online catalog + local dropzone', async () => {
  const {
    buildPackMirrors,
    installPackViaBrowserUpload,
    probeSkinPackBackend,
    renderSkinPacksModal,
  } = await import('../../plugins/agent_arena/frontend/skin_pack_modal.js');
  const { setInstalledSkinPacks } = await import('../../plugins/agent_arena/frontend/companion_sprites.js');
  setInstalledSkinPacks({ ok: true, packs: [], skins: [] });

  // 0. 远端 catalog 即使仍返回失效的 ghfast.top 镜像，前端也会自动剔除并补齐有效国内镜像
  const rawDl = 'https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/crosspet-chibi.zip';
  const cleanMirrors = buildPackMirrors(rawDl, [`https://ghfast.top/${rawDl}`]);
  assert.ok(cleanMirrors.every((u) => !u.includes('ghfast.top')));
  assert.ok(cleanMirrors.includes(`https://gh-proxy.com/${rawDl}`));
  assert.ok(cleanMirrors.includes(`https://ghproxy.net/${rawDl}`));

  // 1. 桌面端 404 时自动回落到 :8819 网关，并清洗远端死链镜像
  const probed = await probeSkinPackBackend(async (url) => {
    if (String(url).startsWith('/api/launcher/')) return { ok: false, status: 404 };
    if (String(url).includes(':8819/arena/skin_packs/catalog')) {
      return {
        ok: true,
        status: 200,
        async json() {
          return {
            ok: true,
            mode: 'gateway',
            packs: [{
              id: 'crosspet-chibi',
              name: 'CrossPet 萌宠皮肤包',
              version: '1.0.0',
              license: 'CC BY-NC-SA 4.0（仅限个人非商业）',
              skin_count: 8,
              size_bytes: 1658368,
              download_url: rawDl,
              mirrors: [`https://ghfast.top/${rawDl}`],
            }],
          };
        },
      };
    }
    return { ok: false, status: 404 };
  });
  assert.equal(probed.mode, 'gateway');
  assert.equal(probed.catalog.packs.length, 1);
  assert.ok(probed.catalog.packs[0].mirrors.every((u) => !u.includes('ghfast.top')));

  const html = renderSkinPacksModal({
    loading: false,
    backendBase: probed.base,
    backendMode: probed.mode,
    remotePacks: probed.catalog.packs,
  });
  assert.match(html, /桌宠皮肤扩展包中心/);
  assert.match(html, /CrossPet 萌宠皮肤包/);
  assert.match(html, /data-aa-sp-install="crosspet-chibi"/);
  assert.match(html, /data-aa-sp-dropzone/);
  assert.match(html, /CC BY-NC-SA 4\.0/);
  assert.doesNotMatch(html, /ghfast\.top/);

  // 2. 桌面端与 :8819 均未启动时，自动回落到 :8810 面板原生可写通道（mode='panel'）并支持浏览器直拉上传校验
  const panelProbed = await probeSkinPackBackend(async (url) => {
    if (String(url).startsWith('/api/p/agent_arena/skin_packs')) {
      return { ok: true, status: 200, async json() { return { ok: true, writable: true, packs: [], skins: [] }; } };
    }
    return { ok: false, status: 404 };
  });
  assert.equal(panelProbed.mode, 'panel');
  assert.equal(panelProbed.base, '/api/p/agent_arena/skin_packs');

  let uploadedUrl = '';
  let uploadedLen = 0;
  const upRes = await installPackViaBrowserUpload(
    panelProbed.base,
    panelProbed.catalog.packs[0],
    async (url, init) => {
      if (String(url).startsWith('https://gh-proxy.com/')) {
        return { ok: true, status: 200, async arrayBuffer() { return new Uint8Array([80, 75, 3, 4]).buffer; } };
      }
      if (String(url).startsWith('/api/p/agent_arena/skin_packs/upload')) {
        uploadedUrl = String(url);
        uploadedLen = init?.body?.byteLength || 0;
        return { ok: true, status: 200, async json() { return { ok: true, mode: 'panel', pack: { id: 'crosspet-chibi', skin_count: 8 } }; } };
      }
      return { ok: false, status: 500 };
    },
  );
  assert.equal(upRes.ok, true);
  assert.match(uploadedUrl, /pack_id=crosspet-chibi/);
  assert.match(uploadedUrl, /sha256=9b97331dbf5d796dcebaa29c75b6e63ade8b1bb72306c425a8ae75c16e925d0f/);
  assert.equal(uploadedLen, 4);

  // 3. 纯只读兜底态也绝不含 ghfast.top，且同时提供镜像下载与 GitHub 直连
  const roHtml = renderSkinPacksModal({ loading: false, backendBase: '', backendMode: 'none', remotePacks: [] });
  assert.doesNotMatch(roHtml, /ghfast\.top/);
  assert.match(roHtml, /gh-proxy\.com/);
  assert.match(roHtml, /GitHub 直连/);
});
