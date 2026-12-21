// app/plugins/agent_arena/frontend/companion_overlay.js · 全站多宠同屏桌面陪伴协调器（独立坐标/管理台显隐/零按钮左键互动/右键看盘陪看）
import { emitArenaToast, copyArenaText } from './spectate_handshake.js?v=0.9.2';
import { KLINE_SCORE_SIGNAL_EVENT, createScoreSignalGate } from './companion_score_signal.js?v=0.9.2';
import { setInstalledSkinPacks } from './companion_sprites.js?v=0.9.2';
import {
  COMPANION_LAYER_ID, COMPANION_STYLE_ID, COMPANION_CSS,
  deriveCompanionPose, ensureCompanionCss,
} from './companion_frames.js?v=0.9.2';
import {
  LS_COMPANION_KEY, DOLL_W, DOLL_H, EAR_W, DRAG_THRESHOLD_PX, EDGE_SNAP_PX,
  clampCompanionPosition, detectActiveKlineStock, normalizeCompanionCode,
  readCompanionPrefs, scanCardLedges, writeCompanionPrefs,
} from './companion_physics.js?v=0.9.2';
import { AWAKE_ROAM_MS, createPetInstance, computeStaggeredDefaultPos } from './companion_pet_instance.js?v=0.9.2';
import {
  FEED_DRAG_THRESHOLD_PX, FEED_GHOST_ID, FEED_HIT_PAD_PX, FEED_MSG_BUDGET,
  buildFeedPromptMessage, createCompanionFeedDragController, isReplayOrBlindContext, resolveFeedTargetFromNode,
} from './companion_feed_drag.js?v=0.9.2';
import { createCompanionHintController, resolveCurrentRoute } from './companion_hints.js?v=0.9.2';
import { createCompanionSocialController } from './companion_social.js?v=0.9.2';

export {
  COMPANION_LAYER_ID, COMPANION_STYLE_ID, COMPANION_CSS, deriveCompanionPose,
  LS_COMPANION_KEY, DOLL_W, DOLL_H, EAR_W, DRAG_THRESHOLD_PX, EDGE_SNAP_PX,
  clampCompanionPosition, detectActiveKlineStock, normalizeCompanionCode,
  readCompanionPrefs, scanCardLedges, writeCompanionPrefs, AWAKE_ROAM_MS, computeStaggeredDefaultPos,
  FEED_DRAG_THRESHOLD_PX, FEED_GHOST_ID, FEED_HIT_PAD_PX, FEED_MSG_BUDGET,
  buildFeedPromptMessage, isReplayOrBlindContext, resolveFeedTargetFromNode,
};
export const NORMAL_POLL_MS = 6000, FAST_POLL_MS = 2000, FAST_BOOST_MS = 30000;
export const LS_ARENA_DISABLED_KEY = 'v2.aa.disabled';

export function readArenaDisabledPref(st = (typeof localStorage !== 'undefined' ? localStorage : null)) {
  try { return st?.getItem?.(LS_ARENA_DISABLED_KEY) === '1'; } catch { return false; }
}
export function writeArenaDisabledPref(st, disabled) {
  try { st?.setItem?.(LS_ARENA_DISABLED_KEY, disabled ? '1' : '0'); } catch {}
}

const makeCustomEvent = (type, detail) => (typeof CustomEvent === 'function' ? new CustomEvent(type, { detail, bubbles: true, cancelable: true }) : { type, detail });

export function createCompanionOverlayController(opts = {}) {
  const win = opts.win !== undefined ? opts.win : (typeof window !== 'undefined' ? window : null);
  const doc = opts.doc !== undefined ? opts.doc : (typeof document !== 'undefined' ? document : null);
  const storage = opts.storage !== undefined ? opts.storage : (typeof localStorage !== 'undefined' ? localStorage : null);
  const nowFn = opts.nowFn || (() => Date.now());
  const setTimer = opts.setTimer || ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = opts.clearTimer || ((id) => clearTimeout(id));
  const reqFrame = opts.requestFrame || (typeof win?.requestAnimationFrame === 'function' ? (fn) => win.requestAnimationFrame(fn) : (fn) => setTimer(() => fn(nowFn()), 16));
  const cancelFrame = opts.cancelFrame || (typeof win?.cancelAnimationFrame === 'function' ? (id) => win.cancelAnimationFrame(id) : (id) => clearTimer(id));
  const normalMs = Number(opts.normalPollMs) > 0 ? Number(opts.normalPollMs) : NORMAL_POLL_MS;
  const fastMs = Number(opts.fastPollMs) > 0 ? Number(opts.fastPollMs) : FAST_POLL_MS;

  const saved = readCompanionPrefs(storage) || {};
  const instances = new Map();
  const migratedSkins = new Set();
  let activeAgentId = String(opts.preferredAgentId || saved.activeAgentId || '');
  let lastSnapshot = null;
  let currentStock = { code: '', name: '' };
  let currentStockSource = '';
  let arenaDisabled = readArenaDisabledPref(storage);
  let boostUntilMs = 0;
  let polling = false, destroyed = false;
  let pollTimer = null, drawerSegEl = null, feedDragCtl = null, hintCtl = null, socialCtl = null;

  const getViewport = () => ({ vw: Math.max(320, Number(win?.innerWidth) || 1280), vh: Math.max(240, Number(win?.innerHeight) || 800) });

  function getPrimaryInstance() {
    if (activeAgentId && instances.has(activeAgentId)) return instances.get(activeAgentId);
    const first = instances.values().next();
    return first.done ? null : first.value;
  }

  function rawFetch(url, init) {
    const fn = opts.fetchFn || win?.fetch || (typeof fetch === 'function' ? fetch : null);
    if (typeof fn !== 'function') return Promise.reject(new Error('fetch unavailable'));
    return opts.fetchFn ? fn(url, init) : fn.call(win, url, init);
  }

  function sinkRailNavToBottom() {
    const u = doc?.getElementById?.('rail-util-tabs'), b = doc?.querySelector?.('#rail-tabs .rail-btn[data-card-key^="agent_arena::"]');
    if (u && b) { if (u.firstChild && typeof u.insertBefore === 'function') u.insertBefore(b, u.firstChild); else u.appendChild?.(b); }
  }

  function syncRootAndDrawerDisabled() {
    const rootEl = doc?.documentElement;
    if (rootEl) { if (arenaDisabled) rootEl.setAttribute?.('data-aa-disabled', '1'); else rootEl.removeAttribute?.('data-aa-disabled'); }
    (drawerSegEl || doc?.getElementById?.('aa-enable-seg'))?.querySelectorAll?.('[data-aa-enable]')?.forEach?.((btn) => {
      const wantOn = (btn.getAttribute?.('data-aa-enable') === 'on') ? !arenaDisabled : arenaDisabled;
      if (btn.classList?.toggle) btn.classList.toggle('on', wantOn); else btn.className = wantOn ? 'on' : '';
    });
  }

  const onDrawerSegClick = (ev) => {
    const btn = ev?.target?.closest?.('[data-aa-enable]');
    if (btn) { ev.preventDefault?.(); void setArenaEnabled(btn.getAttribute('data-aa-enable') === 'on'); }
  };

  function mountDrawerToggle() {
    sinkRailNavToBottom();
    if (!doc?.createElement) return;
    const existing = doc.getElementById?.('aa-enable-seg');
    if (existing) { drawerSegEl = existing; syncRootAndDrawerDisabled(); return; }
    const hoverSeg = doc.getElementById?.('hover-seg');
    const hoverSec = hoverSeg?.closest?.('.sec') || hoverSeg?.parentNode || null;
    const drBody = hoverSec?.parentNode || doc.querySelector?.('#drawer .dr-body') || null;
    if (!drBody) { syncRootAndDrawerDisabled(); return; }
    const sec = Object.assign(doc.createElement('div'), { className: 'sec', id: 'aa-drawer-sec' });
    sec.setAttribute?.('data-un', '1');
    sec.innerHTML = '<div class="sec-t" title="关闭后彻底隐藏悬浮桌宠、K线AI标记与底栏伙伴入口，后台暂停全部脉冲唤醒（零Token消耗，账本完整保留）">AI 桌宠陪伴</div><div class="seg" id="aa-enable-seg"><button type="button" data-aa-enable="on">开</button><button type="button" data-aa-enable="off">关</button></div>';
    if (hoverSec?.nextSibling && typeof drBody.insertBefore === 'function') drBody.insertBefore(sec, hoverSec.nextSibling);
    else drBody.appendChild?.(sec);
    drawerSegEl = sec.querySelector?.('#aa-enable-seg') || doc.getElementById?.('aa-enable-seg') || sec;
    drawerSegEl?.addEventListener?.('click', onDrawerSegClick);
    syncRootAndDrawerDisabled();
  }

  function hasAnySeatActiveReplay() {
    for (const inst of instances.values()) {
      if (inst.model?.snapshot?.companion?.active_replay || inst.model?.snapshot?.seat?.active_replay_uid) return true;
    }
    return false;
  }

  const scoreGate = createScoreSignalGate({
    nowFn, setTimer, clearTimer,
    getContext: () => {
      const p = getPrimaryInstance();
      return {
        currentCode: p?.model?.currentStock?.code || currentStock.code,
        heldCodes: p?.model?.snapshot?.companion?.guard_summary?.positions || p?.model?.snapshot?.companion?.guard_summary?.near_1r || [],
        isReplay: isReplayOrBlindContext(win, doc, false),
        blindMode: Boolean(hasAnySeatActiveReplay() || doc?.querySelector?.('[data-blind-mask="1"]')),
        arenaDisabled,
      };
    },
    onSignal: (sig) => { if (!destroyed && !arenaDisabled) getPrimaryInstance()?.setScoreSignal(sig); },
    onClear: () => { for (const inst of instances.values()) inst.setScoreSignal(null); },
  });
  const onScoreSig = (ev) => { if (!arenaDisabled) scoreGate.handleEvent(ev); };

  function closeOtherMenus(keepId) {
    for (const [id, inst] of instances.entries()) {
      if (id !== keepId) inst.closeMenu();
    }
  }

  function ensurePetInstance(agentId, slotIdx, isPrimary) {
    if (instances.has(agentId)) return instances.get(agentId);
    const inst = createPetInstance({
      agentId, slotIdx, isPrimary, win, doc, storage, nowFn, setTimer, clearTimer, reqFrame, cancelFrame,
      getViewport, getArenaDisabled: () => arenaDisabled, getCurrentRoute: () => resolveCurrentRoute(doc, win),
      onAskCompanion: (aid, kind, msg) => askCompanion(kind, msg, aid),
      onCopyResume: (aid) => copyResumeForActiveSeat(aid),
      onOpenWatch: (aid) => { closeOtherMenus(aid); hintCtl?.clear?.(); socialCtl?.interrupt?.(); },
      onSocialEvent: (kind) => { if (kind === 'interrupt') socialCtl?.interrupt?.(); else if (kind === 'settled') socialCtl?.checkProximity?.(false); },
      onScoreSignalDismiss: () => scoreGate.clear(),
      onScoreSignalAsk: (aid, prompt) => { void askCompanion('custom', prompt, aid); },
      onSkinSync: (aid, skinId) => {
        if (opts.autoPoll === false || opts.fetchFn || migratedSkins.has(aid)) return;
        migratedSkins.add(aid);
        void rawFetch(`/api/p/agent_arena/seats/${encodeURIComponent(aid)}/profile`, {
          method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
          body: JSON.stringify({ chibi_skin: skinId }),
        }).catch(() => null);
      },
    });
    if (currentStock.code) inst.setStockContext({ ...currentStock }, false, currentStockSource || 'manual');
    if (opts.autoPoll !== false && !arenaDisabled) inst.scheduleMicroLife(opts.autoPoll);
    instances.set(agentId, inst);
    return inst;
  }

  function resolveEnabledPetEntries(data) {
    if (!data || !data.has_seats) return [];
    if (Array.isArray(data.desktop_pets)) {
      return data.desktop_pets.filter((p) => p && p.agent_id && p.seat && p.seat.desktop_enabled !== false);
    }
    if (data.seat && data.seat.desktop_enabled !== false) {
      return [{ agent_id: data.seat.agent_id, seat: data.seat, companion: data.companion }];
    }
    return [];
  }

  function syncInstancesFromSnapshot(data) {
    const entries = resolveEnabledPetEntries(data);
    const keepIds = new Set(entries.map((e) => e.agent_id));
    for (const [id, inst] of Array.from(instances.entries())) {
      if (!keepIds.has(id)) { inst.destroy(); instances.delete(id); }
    }
    const primaryId = (activeAgentId && keepIds.has(activeAgentId)) ? activeAgentId : (entries[0]?.agent_id || '');
    if (primaryId) activeAgentId = primaryId;
    entries.forEach((entry, idx) => {
      const aid = entry.agent_id;
      const inst = ensurePetInstance(aid, idx, aid === primaryId);
      if (currentStock.code && !(inst.model.menuMode === 'watch' && inst.model.codeDraftDirty) && !inst.model.feedTarget) {
        inst.model.currentStock = { ...currentStock };
        if (!inst.model.stockSource) inst.model.stockSource = currentStockSource;
      }
      const prevAsk = inst.model.snapshot?.companion?.last_ask || null;
      const prevPose = inst.model.pose?.state || '';
      inst.applySnapshot({
        ok: true,
        arena_enabled: data.arena_enabled !== false,
        has_seats: true,
        seats: Array.isArray(data.seats) ? data.seats : [entry.seat],
        active_agent_id: aid,
        seat: entry.seat,
        companion: entry.companion || null,
      });
      const nextAsk = entry.companion?.last_ask || null;
      const nextSt = String(nextAsk?.status || '').toUpperCase();
      const prevSt = String(prevAsk?.status || '').toUpperCase();
      if (nextSt === 'ANSWERED' && (nextAsk?.req_id !== prevAsk?.req_id || prevSt !== 'ANSWERED')) {
        socialCtl?.handlePetEvent?.(aid, 'reply');
      } else if (inst.model.pose?.state === 'THINKING' && prevPose && prevPose !== 'THINKING') {
        socialCtl?.handlePetEvent?.(aid, 'thinking');
      }
    });
    if (instances.size >= 2 && opts.autoPoll !== false && !arenaDisabled) socialCtl?.scheduleTick?.();
  }

  function scheduleNextPoll() {
    if (pollTimer) { clearTimer(pollTimer); pollTimer = null; }
    if (destroyed || arenaDisabled || opts.autoPoll === false || doc?.visibilityState === 'hidden') return;
    if (lastSnapshot && lastSnapshot.has_seats === false) {
      pollTimer = setTimer(() => { void pollOnce(); }, Math.max(normalMs * 5, 30000));
      return;
    }
    let isFast = nowFn() < boostUntilMs;
    if (!isFast) {
      for (const inst of instances.values()) {
        if (inst.model.pose?.state === 'THINKING' || inst.model.localHints.awaitingAsk || inst.model.pendingAsk) { isFast = true; break; }
      }
    }
    pollTimer = setTimer(() => { void pollOnce(); }, isFast ? fastMs : normalMs);
  }

  async function setArenaEnabled(on, syncOpts = {}) {
    arenaDisabled = !on;
    writeArenaDisabledPref(storage, arenaDisabled);
    syncRootAndDrawerDisabled();
    if (arenaDisabled) {
      if (pollTimer) { clearTimer(pollTimer); pollTimer = null; }
      feedDragCtl?.cancel?.();
      hintCtl?.clear?.();
      socialCtl?.interrupt?.();
      scoreGate.clear();
      for (const inst of instances.values()) inst.stopRuntime();
      const h = String(win?.location?.hash || '');
      if (h.startsWith('#agent_arena') || h.startsWith('#/agent_arena')) {
        try { doc?.dispatchEvent?.(makeCustomEvent('panel:open-card', { cardId: 'intraday.main', args: {} })); } catch {}
      }
    } else {
      for (const inst of instances.values()) { inst.render(); if (opts.autoPoll !== false) inst.scheduleMicroLife(opts.autoPoll); }
      if (opts.autoPoll !== false) void pollOnce();
    }
    if (syncOpts.syncBackend !== false) {
      await rawFetch('/api/p/agent_arena/enabled', {
        method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, cache: 'no-store',
        body: JSON.stringify({ enabled: Boolean(on) }),
      }).catch(() => null);
    }
    try { doc?.dispatchEvent?.(makeCustomEvent('aa:enabled-change', { enabled: Boolean(on) })); } catch {}
    if (!syncOpts.silent) {
      emitArenaToast(on ? '🐾 已开启 AI 桌宠陪伴' : '🔇 已关闭 AI 桌宠陪伴（纯看盘模式，后台零唤醒）', doc);
    }
    return Boolean(on);
  }

  async function pollOnce() {
    sinkRailNavToBottom();
    if (destroyed || arenaDisabled || polling || doc?.visibilityState === 'hidden') return null;
    polling = true;
    try {
      const domStk = detectActiveKlineStock(doc);
      if (domStk?.code) {
        currentStock = domStk; currentStockSource = 'kline';
      } else {
        const modal = doc?.getElementById?.('klineModal');
        const klineClosed = currentStockSource === 'kline' || (currentStockSource === 'open_kline' && modal && (modal.hidden || modal.style?.display === 'none'));
        if (klineClosed) {
          currentStock = { code: '', name: '' }; currentStockSource = '';
          for (const inst of instances.values()) inst.clearKlineStockIfStale?.();
        }
      }
      const qs = new URLSearchParams();
      if (activeAgentId) qs.set('agent_id', activeAgentId);
      if (currentStock.code) qs.set('code', currentStock.code);
      const qStr = qs.toString();
      const res = await rawFetch(`/api/p/agent_arena/companion/state${qStr ? `?${qStr}` : ''}`, { headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, cache: 'no-store' });
      if (!res?.ok) return null;
      const data = await res.json().catch(() => null);
      if (!data || destroyed) return null;
      if (data.arena_enabled === false && !arenaDisabled) {
        await setArenaEnabled(false, { syncBackend: false, silent: true });
        return data;
      }
      if (data.skin_packs) setInstalledSkinPacks(data.skin_packs);
      lastSnapshot = data;
      syncInstancesFromSnapshot(data);
      hintCtl?.syncRoute?.();
      return data;
    } catch { return null; }
    finally { polling = false; scheduleNextPoll(); }
  }

  async function askCompanion(promptKind, customMessage = '', targetAgentId = '') {
    const inst = (targetAgentId && instances.get(targetAgentId)) || getPrimaryInstance();
    const aid = targetAgentId || inst?.agentId || lastSnapshot?.active_agent_id || activeAgentId;
    if (!aid || inst?.model?.asking) return null;
    const seatInReplay = Boolean(inst?.model?.snapshot?.companion?.active_replay || inst?.model?.snapshot?.seat?.active_replay_uid);
    if (isReplayOrBlindContext(win, doc, seatInReplay)) {
      emitArenaToast('🔒 历史回放或盲测考场模式下已锁定实盘陪看，防止场外泄题', doc);
      return null;
    }
    activeAgentId = aid;
    const m = inst?.model;
    if (inst) inst.wakeInteractively();
    const isNonStockFeed = Boolean(m?.feedTarget && m.feedTarget.kind !== 'stock');
    const codeInp = (!isNonStockFeed && m?.codeDraftDirty) ? inst?.getMenuSlot?.()?.querySelector?.('[data-cp-code-input]') : null;
    const liveDomStk = (!isNonStockFeed && !codeInp && !m?.currentStock?.code && !currentStock.code) ? detectActiveKlineStock(doc) : null;
    if (liveDomStk?.code) { currentStock = liveDomStk; currentStockSource = 'kline'; }
    const baseCode = isNonStockFeed ? '' : (m?.currentStock?.code || currentStock.code);
    const baseName = isNonStockFeed ? '' : (m?.currentStock?.name || currentStock.name);
    const effCode = isNonStockFeed ? '' : normalizeCompanionCode(codeInp ? codeInp.value : baseCode);
    const nextStk = effCode ? { code: effCode, name: effCode === baseCode ? baseName : '' } : { code: '', name: '' };
    if ((promptKind === 'watch_together' || promptKind === 'eval_1r') && !nextStk.code) {
      emitArenaToast('请先打开 K 线、输入6位股票代码，或把股票拖拽投喂给桌宠', doc);
      return null;
    }
    if (m) {
      m.currentStock = nextStk;
      m.asking = true;
      m.lastAskParams = { promptKind, customMessage: String(customMessage || '').trim(), tsCode: nextStk.code, stockName: nextStk.name };
    }
    boostUntilMs = nowFn() + FAST_BOOST_MS;
    if (inst) {
      inst.model.boostUntilMs = boostUntilMs;
      inst.beginActiveAsk({ tsCode: nextStk.code, stockName: nextStk.name, promptKind, feedback: '正在直连原看盘会话…' });
      socialCtl?.handlePetEvent?.(aid, 'thinking');
    }
    try {
      const res = await rawFetch(`/api/p/agent_arena/seats/${encodeURIComponent(aid)}/companion/ask`, {
        method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, cache: 'no-store',
        body: JSON.stringify({ ts_code: nextStk.code, stock_name: nextStk.name, prompt_kind: promptKind, message: String(customMessage || '').trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || data?.error || `HTTP ${res.status}`);
      const fb = data?.request?.feedback || '已送达原看盘会话，正在思考…';
      if (inst) {
        inst.confirmActiveAsk({
          reqId: String(data?.request?.req_id || ''),
          tsCode: data?.request?.ts_code || nextStk.code,
          stockName: data?.request?.stock_name || nextStk.name,
          promptKind,
          feedback: fb,
        });
      }
      scheduleNextPoll();
      return data;
    } catch (err) {
      const msg = `发送失败：${err?.message || err}`;
      if (inst) inst.failActiveAsk(msg);
      emitArenaToast(msg, doc);
      return null;
    } finally {
      if (m) m.asking = false;
    }
  }

  async function copyResumeForActiveSeat(targetAgentId = '') {
    const aid = targetAgentId || getPrimaryInstance()?.agentId || lastSnapshot?.active_agent_id || activeAgentId;
    if (!aid) return false;
    try {
      const res = await rawFetch(`/api/p/agent_arena/seats/${encodeURIComponent(aid)}/resume_prompt`, { cache: 'no-store' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data?.resume_prompt) throw new Error(data?.detail || '获取失败');
      const ok = await copyArenaText(data.resume_prompt, { doc, navigator: win?.navigator });
      emitArenaToast(ok ? '🔄 会话接续指令已复制，粘贴到新会话执行即可自动换绑！' : '复制受限，请打开伙伴管理台顶栏菜单复制', doc);
      return ok;
    } catch (err) { emitArenaToast(`拉取接续指令失败：${err?.message || err}`, doc); return false; }
  }

  const onDocPointerMove = (ev) => {
    if (destroyed || arenaDisabled) return;
    for (const inst of instances.values()) inst.handleDocPointerMove(ev);
  };
  const onGlobalPointerUp = (ev) => { for (const inst of instances.values()) if (inst.isDragging()) inst.finishPointer(ev, false); };
  const onGlobalPointerCancel = (ev) => { for (const inst of instances.values()) if (inst.isDragging()) inst.finishPointer(ev, true, true); };
  const onDocPointerDown = (ev) => {
    if (destroyed || arenaDisabled || !ev?.target) return;
    for (const inst of instances.values()) if (inst.containsTarget(ev.target)) return;
    if (ev.target.closest?.('.aa-cp-layer')) return;
    closeOtherMenus('');
    for (const inst of instances.values()) { if (inst.model.activeLedge) setTimer(() => inst.verifyActiveLedge(), 120); }
  };
  const onDocKeyDown = (ev) => {
    if (destroyed || arenaDisabled) return;
    if (ev?.key === 'Escape') {
      closeOtherMenus('');
      for (const inst of instances.values()) { if (inst.model.activeLedge) setTimer(() => inst.verifyActiveLedge(), 120); }
    }
  };
  const onResize = () => { for (const inst of instances.values()) inst.handleResize(); };
  const onOpenKlineEvent = (ev) => {
    const code = normalizeCompanionCode(ev?.detail?.code);
    if (code && !/\.TI$/i.test(code)) {
      currentStock = { code, name: String(ev?.detail?.name || '').trim() };
      currentStockSource = 'open_kline';
      for (const inst of instances.values()) { inst.setStockContext({ ...currentStock }, false, 'open_kline'); inst.wakeInteractively(); }
    }
    hintCtl?.syncRoute?.();
  };
  const onVisibilityChange = () => {
    if (doc?.visibilityState === 'visible') {
      if (!arenaDisabled) { void pollOnce(); for (const inst of instances.values()) inst.scheduleMicroLife(opts.autoPoll); }
    } else {
      if (pollTimer) { clearTimer(pollTimer); pollTimer = null; }
      feedDragCtl?.cancel?.();
      socialCtl?.interrupt?.();
      for (const inst of instances.values()) { if (inst.isDragging()) inst.finishPointer(null, true, true); inst.pauseMicroLife?.(); inst.stopMotion(); }
    }
  };
  const onSetEnabledEvent = (ev) => { if (ev?.detail && typeof ev.detail.enabled === 'boolean') void setArenaEnabled(ev.detail.enabled, ev.detail); };

  function setStockContext(stk, source = 'manual') {
    const code = normalizeCompanionCode(stk?.code);
    if (!code || /\.TI$/i.test(code)) return;
    currentStock = { code, name: String(stk?.name || '').trim() };
    currentStockSource = source;
    for (const inst of instances.values()) inst.setStockContext({ ...currentStock }, false, source);
  }

  function syncArenaPageState(arenaState) {
    if (!arenaState || typeof arenaState !== 'object') return;
    if (arenaState.skin_packs) setInstalledSkinPacks(arenaState.skin_packs);
    if (arenaState.active_agent_id) activeAgentId = arenaState.active_agent_id;
    void pollOnce();
  }

  if (doc?.body && !destroyed) {
    ensureCompanionCss(doc);
    mountDrawerToggle();
    feedDragCtl = createCompanionFeedDragController({
      win, doc, nowFn,
      isEnabled: () => !destroyed && !arenaDisabled && instances.size > 0,
      isBlocked: () => isReplayOrBlindContext(win, doc, hasAnySeatActiveReplay()),
      getPets: () => Array.from(instances.values()).filter((i) => !i.getElement()?.hidden),
      onBlockedAttempt: () => emitArenaToast('🔒 历史回放或盲测考场中已锁定拖拽投喂，防止实盘代码与评分泄题', doc),
      onDragActiveChange: (active) => { if (active) socialCtl?.interrupt?.(); for (const inst of instances.values()) inst.setFeedDragFreeze(active); },
      onFeedHover: (hitId, cx, cy) => {
        for (const [id, inst] of instances.entries()) {
          inst.setFeedHover(id === hitId);
          if (cx || cy) inst.aimGazeAt(cx, cy);
        }
      },
      onFeedDrop: (petId, payload) => {
        const inst = instances.get(petId);
        if (inst) { activeAgentId = petId; closeOtherMenus(petId); hintCtl?.markActionUsed?.(payload?.kind === 'news' ? 'feed_drop_news' : 'feed_drop'); inst.receiveFeedTarget(payload); socialCtl?.handlePetEvent?.(petId, 'feed'); }
      },
    });
    hintCtl = createCompanionHintController({
      win, doc, storage, nowFn, setTimer, clearTimer,
      cooldownMs: opts.hintCooldownMs, throttleMs: opts.hintThrottleMs, displayMs: opts.hintDisplayMs, dwellMs: opts.hintDwellMs,
      isEnabled: () => !destroyed && !arenaDisabled && instances.size > 0,
      isReplayOrBlind: () => isReplayOrBlindContext(win, doc, hasAnySeatActiveReplay()),
      canShowHint: () => {
        const p = getPrimaryInstance();
        if (!p || p.getElement()?.hidden) return false;
        const pm = p.model;
        return Boolean(pm.snapshot?.has_seats && !pm.sleepingEar && !pm.menuMode && !pm.hasPinnedCard && !pm.activeBubble && !pm.scoreSignal && !pm.socialBubble && !feedDragCtl?.isActive?.());
      },
      onHintChange: (hint) => {
        if (destroyed) return;
        if (!hint) { for (const inst of instances.values()) inst.setHintToast(null); return; }
        getPrimaryInstance()?.setHintToast(hint);
      },
      onRouteChange: (route) => { for (const inst of instances.values()) inst.refreshShortcutsRoute?.(route); },
    });
    socialCtl = createCompanionSocialController({
      doc, nowFn, setTimer, clearTimer,
      proximityPx: opts.socialProximityPx, animCooldownMs: opts.socialAnimCooldownMs, chatCooldownMs: opts.socialChatCooldownMs,
      bubbleMs: opts.socialBubbleMs, replyDelayMs: opts.socialReplyDelayMs, animMs: opts.socialAnimMs,
      tickMs: opts.autoPoll === false ? 0 : opts.socialTickMs, chatChance: opts.socialChatChance, randomFn: opts.socialRandomFn,
      getPets: () => Array.from(instances.values()),
      isEnabled: () => !destroyed && !arenaDisabled && instances.size >= 2,
      isFeedDragActive: () => Boolean(feedDragCtl?.isActive?.()),
    });
    win?.addEventListener?.('resize', onResize);
    win?.addEventListener?.('blur', onGlobalPointerCancel);
    win?.addEventListener?.('pointerup', onGlobalPointerUp);
    win?.addEventListener?.('pointercancel', onGlobalPointerCancel);
    win?.addEventListener?.(KLINE_SCORE_SIGNAL_EVENT, onScoreSig);
    doc?.addEventListener?.('pointermove', onDocPointerMove, { passive: true });
    [['pointerdown', onDocPointerDown], ['pointerup', onGlobalPointerUp], ['pointercancel', onGlobalPointerCancel], ['keydown', onDocKeyDown], ['panel:open-kline', onOpenKlineEvent], ['visibilitychange', onVisibilityChange], ['aa:set-enabled', onSetEnabledEvent]].forEach(([ev, fn]) => doc?.addEventListener?.(ev, fn));
    if (opts.autoPoll !== false && !arenaDisabled) void pollOnce();
  }

  function destroy() {
    destroyed = true;
    feedDragCtl?.destroy?.(); feedDragCtl = null;
    hintCtl?.destroy?.(); hintCtl = null;
    socialCtl?.destroy?.(); socialCtl = null;
    scoreGate.destroy();
    if (pollTimer) { clearTimer(pollTimer); pollTimer = null; }
    for (const inst of instances.values()) inst.destroy();
    instances.clear();
    drawerSegEl?.removeEventListener?.('click', onDrawerSegClick);
    drawerSegEl = null;
    if (singletonCompanion === api) singletonCompanion = null;
    if (typeof window !== 'undefined' && window.__v2ArenaCompanionOverlay === api) window.__v2ArenaCompanionOverlay = null;
    win?.removeEventListener?.('resize', onResize);
    win?.removeEventListener?.('blur', onGlobalPointerCancel);
    win?.removeEventListener?.('pointerup', onGlobalPointerUp);
    win?.removeEventListener?.('pointercancel', onGlobalPointerCancel);
    win?.removeEventListener?.(KLINE_SCORE_SIGNAL_EVENT, onScoreSig);
    [['pointermove', onDocPointerMove], ['pointerdown', onDocPointerDown], ['pointerup', onGlobalPointerUp], ['pointercancel', onGlobalPointerCancel], ['keydown', onDocKeyDown], ['panel:open-kline', onOpenKlineEvent], ['visibilitychange', onVisibilityChange], ['aa:set-enabled', onSetEnabledEvent]].forEach(([ev, fn]) => doc?.removeEventListener?.(ev, fn));
  }

  const api = {
    pollOnce, askCompanion, copyResumeForActiveSeat, setArenaEnabled,
    setSleepingEar: (on, aid = '') => ((aid && instances.get(aid)) || getPrimaryInstance())?.setSleepingEar(on),
    setCharacterSkin: (skin, aid = '') => ((aid && instances.get(aid)) || getPrimaryInstance())?.setCharacterSkin(skin),
    openWatchPanel: (aid = '') => ((aid && instances.get(aid)) || getPrimaryInstance())?.openWatchPanel(),
    hopToNearestLedge: (aid = '') => ((aid && instances.get(aid)) || getPrimaryInstance())?.hopToNearestLedge() ?? false,
    stepPhysics: (dt, aid = '') => ((aid && instances.get(aid)) || getPrimaryInstance())?.stepPhysics(dt),
    verifyActiveLedge: (aid = '') => ((aid && instances.get(aid)) || getPrimaryInstance())?.verifyActiveLedge(),
    setStockContext, syncArenaPageState, destroy,
    getElement: () => getPrimaryInstance()?.getElement() || null,
    getElements: () => Array.from(instances.values()).map((i) => i.getElement()).filter(Boolean),
    getPetIds: () => Array.from(instances.keys()),
    getPetInstance: (aid) => instances.get(aid) || null,
    getHintState: () => hintCtl?.getState?.() || null,
    getShortcutsForCurrentPage: () => hintCtl?.getCurrentShortcuts?.() || null,
    getSocialState: () => socialCtl?.getState?.() || null,
    checkSocialProximity: (forceChat = false) => socialCtl?.checkProximity?.(forceChat) || null,
    getState: () => {
      const p = getPrimaryInstance();
      const base = p ? p.getState() : { x: 0, y: 0, dockSide: '', sleepingEar: false, skinId: '', locomotion: 'stand', airborne: false, onLedge: false, faceDir: 1, gazeX: 0, gazeY: 0, menuOpen: false, menuMode: '', voiceLine: '', grabbed: false, activeAgentId, pose: null, currentStock: { ...currentStock }, activeBubble: null, askFeedback: '', fastMode: false };
      return {
        ...base,
        arenaDisabled,
        petIds: Array.from(instances.keys()),
        petCount: instances.size,
        pets: Object.fromEntries(Array.from(instances.entries()).map(([k, v]) => [k, v.getState()])),
        fastMode: Boolean(base.fastMode || nowFn() < boostUntilMs),
      };
    },
  };
  return api;
}

const GLOBAL_COMPANION_KEY = '__v2ArenaCompanionOverlay';
let singletonCompanion = null;
const isDefaultBrowserEnv = (o) => !o || (o.win === undefined && o.doc === undefined && o.fetchFn === undefined && o.storage === undefined);
export const getCompanionOverlay = (opts = {}) => {
  const gWin = isDefaultBrowserEnv(opts) && typeof window !== 'undefined' ? window : null;
  if (gWin?.[GLOBAL_COMPANION_KEY]) return (singletonCompanion = gWin[GLOBAL_COMPANION_KEY]);
  if (!singletonCompanion) {
    singletonCompanion = createCompanionOverlayController(opts);
    if (gWin) gWin[GLOBAL_COMPANION_KEY] = singletonCompanion;
  }
  return singletonCompanion;
};
export const bootCompanionOverlay = (opts = {}) => { const ctl = getCompanionOverlay(opts); if (opts?.preferredAgentId) ctl.syncArenaPageState({ active_agent_id: opts.preferredAgentId }); return ctl; };
export const syncCompanionStockContext = (stock) => { const ctl = getCompanionOverlay(); ctl.setStockContext(stock, 'open_kline'); return ctl; };
