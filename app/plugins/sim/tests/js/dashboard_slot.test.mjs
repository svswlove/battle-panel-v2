import { describe, it, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';

function createMockEnv({ replay = false, activeUid = '', session = null, universes = [] } = {}) {
  const dispatchedEvents = [];
  const winListeners = new Map();
  const styles = new Map();

  const head = {
    appendChild(el) {
      if (el && el.id) styles.set(el.id, el);
    },
  };

  const doc = {
    head,
    getElementById(id) {
      return styles.get(id) || null;
    },
    createElement(tag) {
      return { tagName: String(tag).toUpperCase(), id: '', textContent: '' };
    },
    dispatchEvent(ev) {
      dispatchedEvents.push(ev);
      return true;
    },
  };

  let currentUid = activeUid;
  const shell = {
    isReplay: () => replay,
    getActiveUniverse: () => currentUid,
    setActiveUniverse: (uid) => { currentUid = uid; },
    getSession: () => session,
    registerDashboardSlot: () => {},
  };

  const win = {
    __v2SimShell: shell,
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      if (winListeners.has(type)) winListeners.get(type).delete(fn);
    },
  };

  const mockFetch = async () => ({
    ok: true,
    status: 200,
    statusText: 'OK',
    async text() {
      return JSON.stringify({ universes });
    },
  });

  function createSlotEl() {
    return {
      hidden: true,
      innerHTML: '',
      onclick: null,
      onchange: null,
      querySelector: () => null,
    };
  }

  return { doc, win, mockFetch, dispatchedEvents, createSlotEl };
}

function makeClickEvent(act, disabled = false) {
  const btn = {
    disabled,
    dataset: { dsAct: act },
    closest(sel) {
      return sel === '[data-ds-act]' ? btn : null;
    },
  };
  return { target: btn };
}

const flushAsync = () => new Promise((resolve) => setTimeout(resolve, 10));

const { mountDashboardStrip } = await import('../../frontend/dashboard_slot.js');

describe('sim dashboard_slot strip cleanup', () => {
  const origWindow = globalThis.window;
  const origDocument = globalThis.document;
  const origFetch = globalThis.fetch;
  const origCustomEvent = globalThis.CustomEvent;

  beforeEach(() => {
    if (typeof globalThis.CustomEvent !== 'function') {
      globalThis.CustomEvent = class CustomEvent {
        constructor(type, init = {}) {
          this.type = type;
          this.detail = init.detail;
          this.bubbles = Boolean(init.bubbles);
          this.cancelable = Boolean(init.cancelable);
          this.defaultPrevented = false;
        }
      };
    }
  });

  afterEach(() => {
    mountDashboardStrip({ action: 'unmount' });
    globalThis.window = origWindow;
    globalThis.document = origDocument;
    globalThis.fetch = origFetch;
    globalThis.CustomEvent = origCustomEvent;
  });

  it('live paper strip keeps core controls and removes order/PASS buttons', async () => {
    const env = createMockEnv({
      replay: false,
      activeUid: 'u1',
      universes: [{ uid: 'u1', name: '主线实验舱', archived: false }],
    });
    globalThis.window = env.win;
    globalThis.document = env.doc;
    globalThis.fetch = env.mockFetch;

    const slotEl = env.createSlotEl();
    mountDashboardStrip({ slotEl, refresh: () => {} });
    await flushAsync();

    const html = slotEl.innerHTML;
    assert.equal(slotEl.hidden, false);
    assert.match(html, /<select[^>]*data-ds="uid"/);
    assert.match(html, /主线实验舱 · 实验舱/);
    assert.match(html, /\+ 新建实验舱/);
    assert.match(html, /↺ 重置/);
    assert.match(html, /📊 纪律归因/);

    assert.doesNotMatch(html, /纪律下单/);
    assert.doesNotMatch(html, /记一次 PASS/);
    assert.doesNotMatch(html, /live-order/);
    assert.doesNotMatch(html, /pass-day/);
  });

  it('replay strip keeps campaign info and goto-replay button without order button', async () => {
    const env = createMockEnv({
      replay: true,
      session: {
        session_id: 's1',
        name: '冰点反核演练',
        day_index: 2,
        campaign_days: 5,
        as_of_date: '20260318',
        as_of_time: '10:15',
        phase_label: '盘中推演',
      },
    });
    globalThis.window = env.win;
    globalThis.document = env.doc;
    globalThis.fetch = env.mockFetch;

    const slotEl = env.createSlotEl();
    mountDashboardStrip({ slotEl, refresh: () => {} });
    await flushAsync();

    const html = slotEl.innerHTML;
    assert.equal(slotEl.hidden, false);
    assert.match(html, /⏳ 战役账本/);
    assert.match(html, /冰点反核演练/);
    assert.match(html, /Day 2\/5/);
    assert.match(html, /2026-03-18 10:15 · 盘中推演/);
    assert.match(html, /⏳ 直达时光机指挥台/);

    assert.doesNotMatch(html, /纪律下单/);
    assert.doesNotMatch(html, /replay-order/);
  });

  it('clicking 纪律归因 or 直达时光机指挥台 dispatches panel:open-card for sim', async () => {
    const env = createMockEnv({ replay: false });
    globalThis.window = env.win;
    globalThis.document = env.doc;
    globalThis.fetch = env.mockFetch;

    const slotEl = env.createSlotEl();
    mountDashboardStrip({ slotEl, refresh: () => {} });

    await slotEl.onclick(makeClickEvent('goto-analytics'));
    await slotEl.onclick(makeClickEvent('goto-replay'));

    const openEvents = env.dispatchedEvents.filter((ev) => ev.type === 'panel:open-card');
    assert.equal(openEvents.length, 2);
    assert.deepEqual(openEvents[0].detail, { pluginId: 'sim', args: { tab: 'analytics' } });
    assert.deepEqual(openEvents[1].detail, { pluginId: 'sim', args: { tab: 'replay' } });
  });

  it('delete-univ button is disabled on default paper and deletes active universe on confirm', async () => {
    const postCalls = [];
    let currentList = [{ uid: 'u1', name: '主线实验舱', archived: false }];
    const env = createMockEnv({ replay: false, activeUid: 'u1', universes: currentList });
    env.win.confirm = () => true;
    globalThis.window = env.win;
    globalThis.document = env.doc;
    globalThis.fetch = async (url, init) => {
      const m = (init && init.method) || 'GET';
      if (m === 'POST' && String(url).includes('/universe/u1/delete')) {
        postCalls.push(String(url));
        currentList = [];
        return { ok: true, status: 200, statusText: 'OK', async text() { return JSON.stringify({ ok: true, archived: true }); } };
      }
      return { ok: true, status: 200, statusText: 'OK', async text() { return JSON.stringify({ universes: currentList }); } };
    };

    let refreshCount = 0;
    const slotEl = env.createSlotEl();
    mountDashboardStrip({ slotEl, refresh: () => { refreshCount += 1; } });
    await flushAsync();

    assert.match(slotEl.innerHTML, /data-ds-act="delete-univ"/);
    assert.doesNotMatch(slotEl.innerHTML, /data-ds-act="delete-univ"[^>]*disabled/);

    await slotEl.onclick(makeClickEvent('delete-univ'));
    await flushAsync();

    assert.equal(postCalls.length, 1);
    assert.equal(env.win.__v2SimShell.getActiveUniverse(), '');
    assert.ok(refreshCount >= 1);
    assert.match(slotEl.innerHTML, /data-ds-act="delete-univ"[^>]*disabled/);
  });

  it('auto-falls back to default paper when persisted activeUid no longer exists', async () => {
    const env = createMockEnv({
      replay: false,
      activeUid: 'u_deleted',
      universes: [{ uid: 'u_other', name: '其他实验舱', archived: false }],
    });
    globalThis.window = env.win;
    globalThis.document = env.doc;
    globalThis.fetch = env.mockFetch;

    let refreshCount = 0;
    const slotEl = env.createSlotEl();
    mountDashboardStrip({ slotEl, refresh: () => { refreshCount += 1; } });
    await flushAsync();

    assert.equal(env.win.__v2SimShell.getActiveUniverse(), '');
    assert.equal(refreshCount, 1);
    assert.ok(env.dispatchedEvents.some((ev) => ev.type === 'panel:toast' && String(ev.detail && ev.detail.text).includes('已切回默认主纸面盘')));
  });
});
