// app/tests/js/agent_arena_reply_card.test.mjs · 主动唤起常驻回复卡片（进度态 → 常驻结论卡、点外部/Esc不误关、仅点关闭收起并防刷新复活）单测
import test from 'node:test';
if (typeof globalThis.CustomEvent !== 'function') {
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; this.bubbles = Boolean(init.bubbles); }
  };
}
import assert from 'node:assert/strict';

import {
  COMPANION_REPLY_CARD_CSS,
  derivePinnedAskCard,
  formatReplyCardBodyHtml,
} from '../../plugins/agent_arena/frontend/companion_reply_card.js';
import { createCompanionOverlayController } from '../../plugins/agent_arena/frontend/companion_overlay.js';

function makeHarness(initialLs = {}) {
  const lsMap = new Map(Object.entries(initialLs));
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
      children: [],
      parentNode: null,
      style: { left: '', top: '', transform: '', setProperty() {}, getPropertyValue: () => '' },
      set innerHTML(v) { this._html = String(v || ''); if (!this._html) this.children = []; },
      get innerHTML() { return this._html || this.children.map((c) => c.innerHTML).join(''); },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      removeAttribute(k) { attrs.delete(k); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      hasAttribute(k) { return attrs.has(k); },
      appendChild(ch) { ch.parentNode = el; el.children.push(ch); if (ch.id) byId.set(ch.id, ch); return ch; },
      remove() { if (el.id) byId.delete(el.id); el.parentNode = null; },
      contains(n) { return Boolean(n && (n === el || el.children.some((c) => c.contains?.(n)))); },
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
    head: makeEl('HEAD'),
    body: makeEl('BODY'),
    documentElement: makeEl('HTML'),
    createElement: (t) => makeEl(t),
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: () => [],
    addEventListener(t, fn) { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
    removeEventListener(t, fn) { const a = docListeners.get(t) || [], i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
    dispatchEvent(ev) { for (const fn of (docListeners.get(ev.type) || []).slice()) fn(ev); return true; },
    emit(t, ev) { for (const fn of (docListeners.get(t) || []).slice()) fn(ev); },
  };
  const win = {
    innerWidth: 1440,
    innerHeight: 900,
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener(t, fn) { const a = winListeners.get(t) || [], i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
  };
  return { win, doc, storage, lsMap, makeEl };
}

test('COMPANION_REPLY_CARD_CSS obeys strict theme contract and formatReplyCardBodyHtml escapes XSS while formatting bullets/bold', () => {
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(COMPANION_REPLY_CARD_CSS), false);
  assert.equal(/rgba?\s*\(|hsla?\s*\(/i.test(COMPANION_REPLY_CARD_CSS), false);
  assert.equal(COMPANION_REPLY_CARD_CSS.includes('::-webkit-scrollbar'), false);
  assert.equal(/transition:[^;]*\b[1-9]\d*m?s\b/i.test(COMPANION_REPLY_CARD_CSS), false);

  const html = formatReplyCardBodyHtml('- **盘面定性**：跌多涨少 <script>alert(1)</script>\n2. 下周盯 `3000家` 修复扳机');
  assert.equal(html.includes('<script>'), false);
  assert.match(html, /<strong>盘面定性<\/strong>/);
  assert.match(html, /<strong>3000家<\/strong>/);
  assert.equal((html.match(/aa-cp-rc-li/g) || []).length, 2);
});

test('Active companion ask transitions pending -> answered pinned card, ignores timers/outside clicks/Esc, and persists user dismissal', async () => {
  let nowMs = Date.parse('2026-12-20T16:27:06+08:00');
  const timers = [];
  const { win, doc, storage, makeEl } = makeHarness();

  let serverAsk = null;
  let serverBubble = null;
  let serverStreaming = false;
  let serverSeq = 1;

  const fetchFn = async (url) => {
    if (url.includes('/companion/ask')) {
      serverAsk = {
        req_id: 'cask_pin_1',
        agent_id: 'xiaoqiao',
        ts_code: '',
        stock_name: '',
        prompt_kind: 'market_overview',
        status: 'QUEUED',
        queued_at: '2026-12-20 16:27:06',
        updated_at: '2026-12-20 16:27:06',
        feedback: '已排入原绑定会话直连队列…',
      };
      return { ok: true, status: 200, json: async () => ({ ok: true, request: serverAsk }) };
    }
    const seat = {
      agent_id: 'xiaoqiao',
      name: '小乔出击',
      status: 'ONLINE',
      theme_color: 'cobalt',
      chibi_skin: 'whale',
      desktop_enabled: true,
      bound_session: { state: 'BOUND', session_id: 'sess_xq' },
    };
    const comp = {
      pose_state: serverStreaming ? 'THINKING' : 'SLEEPING',
      is_streaming: serverStreaming,
      off_hours: true,
      event_seq: serverSeq,
      latest_bubble: serverBubble,
      last_ask: serverAsk,
    };
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        has_seats: true,
        active_agent_id: 'xiaoqiao',
        seats: [seat],
        desktop_pets: [{ agent_id: 'xiaoqiao', seat, companion: comp }],
        seat,
        companion: comp,
      }),
    };
  };

  const ctl = createCompanionOverlayController({
    win,
    doc,
    storage,
    autoPoll: false,
    nowFn: () => nowMs,
    setTimer: (fn, ms) => { const item = { fn, ms, cleared: false }; timers.push(item); return item; },
    clearTimer: (item) => { if (item) item.cleared = true; },
    fetchFn,
  });

  await ctl.pollOnce();
  // 1. 发起右键「聊大盘与持仓」主动提问 -> 立刻展示 pending 进度卡片
  await ctl.askCompanion('market_overview', '', 'xiaoqiao');
  assert.equal(ctl.getState().pinnedAskCard?.phase, 'pending');
  assert.match(ctl.getElement().innerHTML, /正在研判盘面/);

  // 2. 盘中工具扫描进度实时更新到卡片内（不额外弹失控短气泡）
  serverSeq = 2;
  serverStreaming = true;
  serverAsk = { ...serverAsk, status: 'DELIVERED', delivered_at: '2026-12-20 16:27:07', updated_at: '2026-12-20 16:27:07' };
  serverBubble = { seq: 2, event_type: 'TOOL_SCAN', icon: '🧠', kind_label: '研判中', text: '看当前主线在哪' };
  await ctl.pollOnce();
  assert.equal(ctl.getState().pinnedAskCard?.phase, 'pending');
  assert.match(ctl.getElement().innerHTML, /看当前主线在哪/);

  // 3. 后台完成回复 -> 立刻退出 THINKING，原地切换为常驻回复卡片
  nowMs += 18000;
  serverStreaming = false;
  serverAsk = {
    ...serverAsk,
    status: 'ANSWERED',
    answered_at: '2026-12-20 16:27:24',
    updated_at: '2026-12-20 16:27:24',
    reply_text: '- **盘面定性**：跌多涨少，主线缩量分歧。\n- **持仓态度**：当前空手防守。\n- **下一步扳机**：等涨家数站回 3000 家再试。',
    feedback: '伙伴已回复',
  };
  await ctl.pollOnce();
  assert.equal(ctl.getState().pose?.state, 'SNIPER_WATCH'); // awakeBoost active, NOT stuck in THINKING!
  assert.equal(ctl.getState().pinnedAskCard?.phase, 'answered');
  assert.match(ctl.getElement().innerHTML, /aa-cp-rc is-answered/);
  assert.match(ctl.getElement().innerHTML, /常驻卡片 · 点击收起才关闭/);
  assert.match(ctl.getElement().innerHTML, /<strong>盘面定性<\/strong>/);

  // 4. 触发所有定时器、点击面板外部空白/K线、按 Escape 键 -> 常驻卡片纹丝不动！
  for (const t of timers.slice()) {
    if (!t.cleared && t.ms < 20000) t.fn();
  }
  const outsideTarget = makeEl('DIV');
  doc.emit('pointerdown', { target: outsideTarget, button: 0 });
  doc.dispatchEvent({ type: 'keydown', key: 'Escape' });
  nowMs += 120000;
  await ctl.pollOnce();
  assert.equal(ctl.getState().pinnedAskCard?.phase, 'answered', 'Pinned reply card must survive timers, outside clicks, and Escape');
  assert.match(ctl.getElement().innerHTML, /下一步扳机/);

  // 5. 用户主动点击卡片「知道了 / ✕」关闭 -> 立即收起，且刷新重建控制器也不会复活旧卡片
  const closeBtn = {
    getAttribute: (k) => (k === 'data-cp-act' ? 'dismiss-reply-card' : (k === 'data-cp-req-id' ? 'cask_pin_1' : '')),
    hasAttribute: () => false,
  };
  ctl.getElement().emit('click', {
    target: { closest: (s) => (s === '[data-cp-act]' ? closeBtn : null) },
    preventDefault() {},
    stopPropagation() {},
  });
  assert.equal(ctl.getState().pinnedAskCard, null);
  assert.equal(/aa-cp-rc/.test(ctl.getElement().innerHTML), false);
  ctl.destroy();

  // 模拟 F5 刷新页面：同一 localStorage 下已关闭的 cask_pin_1 绝不重新弹出
  const ctlReloaded = createCompanionOverlayController({
    win, doc, storage, autoPoll: false, nowFn: () => nowMs, fetchFn,
  });
  await ctlReloaded.pollOnce();
  assert.equal(ctlReloaded.getState().pinnedAskCard, null, 'Dismissed reply card must NOT resurrect after page reload');
  assert.equal(derivePinnedAskCard(ctlReloaded.getPetInstance('xiaoqiao').model, nowMs), null);
  ctlReloaded.destroy();
});

test('derivePinnedAskCard prioritizes fresh pendingAsk over dismissed old lastAsk and degrades timed-out/offline asks to retryable error', () => {
  const baseMs = Date.parse('2026-12-20T16:30:00+08:00');
  // 1. 刚关闭旧 cask_old 后立刻发起新问（pending_local）-> 必须立即显示 pending 卡片而非被 dismissedAskId 吞掉
  const mNew = {
    dismissedAskId: 'cask_old',
    trackedAskId: 'cask_old',
    pendingAsk: { reqId: 'pending_local', tsCode: '600519.SH', stockName: '贵州茅台', promptKind: 'watch_together', feedback: '正在直连…', startedAtMs: baseMs },
    snapshot: { companion: { gateway_online: true, last_ask: { req_id: 'cask_old', status: 'ANSWERED', reply_text: '旧回答' } } },
  };
  const cNew = derivePinnedAskCard(mNew, baseMs + 1000);
  assert.equal(cNew?.phase, 'pending');
  assert.equal(cNew?.reqId, 'pending_local');

  // 2. 网关离线超过 12s -> 降级为可重试的 error 卡片（绝不永久转圈）
  const mOff = {
    dismissedAskId: '',
    trackedAskId: 'cask_off_1',
    pendingAsk: { reqId: 'cask_off_1', tsCode: '', stockName: '', promptKind: 'market_overview', startedAtMs: baseMs },
    snapshot: { companion: { gateway_online: false, gateway_hint: '伴侣网关未运行', last_ask: { req_id: 'cask_off_1', status: 'QUEUED', queued_at: '2026-12-20 16:30:00' } } },
  };
  const cOff = derivePinnedAskCard(mOff, baseMs + 15000);
  assert.equal(cOff?.phase, 'error');
  assert.equal(cOff?.isTimeout, true);
  assert.match(cOff?.errorText || '', /网关未运行/);

  // 3. 超过 105s 仍 DELIVERED -> 客户端超时降级为 error
  const mTo = {
    dismissedAskId: '',
    trackedAskId: 'cask_to_1',
    pendingAsk: { reqId: 'cask_to_1', tsCode: '', stockName: '', promptKind: 'market_overview', startedAtMs: baseMs },
    snapshot: { companion: { gateway_online: true, last_ask: { req_id: 'cask_to_1', status: 'DELIVERED', queued_at: '2026-12-20 16:30:00' } } },
  };
  const cTo = derivePinnedAskCard(mTo, baseMs + 110000);
  assert.equal(cTo?.phase, 'error');
  assert.equal(cTo?.isTimeout, true);
});

