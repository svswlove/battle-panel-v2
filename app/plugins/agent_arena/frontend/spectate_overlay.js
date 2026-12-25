// app/plugins/agent_arena/frontend/spectate_overlay.js · 全站常驻 AI 伴飞实况导播控制器（顶栏时间进度条 + 独立分体拖拽桌宠 + 防误触护栏）
import { emitArenaToast, openArenaKline } from './spectate_handshake.js?v=0.9.2';
import { buildEvolutionFrames, createSpectateAnimator, createSpectateSnapshotCache } from './spectate_animator.js?v=0.9.2';
import { SPECTATE_LAYER_ID, SPECTATE_STYLE_ID, SPECTATE_HUD_MID_ID, SPECTATE_SS_KEY, MAX_BUBBLES, SPECTATE_CSS, ensureSpectateCss, isOrderMutationRequest, nextSpectatePace, computeTradingProgressPct, buildSpectateBubbleHtml, buildSpectateHudMidHtml, buildSpectatePopoverHtml, buildSpectateDockHtml, buildSpectateLedgerAccounts } from './spectate_overlay_view.js?v=0.9.2';
import { SPECTATE_FIGHTERS_ID, LS_SPECTATE_POS_KEY, FIGHTER_DRAG_THRESHOLD_PX, clampSpectatePetPos, computeSpectatePetPositions, createSpectateFightersController, renderSpectateFightersHtml } from './spectate_fighters.js?v=0.9.2';
import { createSpectatePetCardController } from './spectate_pet_card.js?v=0.9.2';
import { createMultiBubbleStore, filterBubblesByScope } from './spectate_multi_bubbles.js?v=0.9.2';
import { buildSpectateSlotCards, createSpectateSlotCardsController } from './spectate_slot_cards.js?v=0.9.2';

export { SPECTATE_LAYER_ID, SPECTATE_STYLE_ID, SPECTATE_HUD_MID_ID, SPECTATE_FIGHTERS_ID, LS_SPECTATE_POS_KEY, FIGHTER_DRAG_THRESHOLD_PX, SPECTATE_SS_KEY, MAX_BUBBLES, SPECTATE_CSS, ensureSpectateCss, isOrderMutationRequest, computeTradingProgressPct, buildSpectateBubbleHtml, buildSpectateHudMidHtml, buildSpectatePopoverHtml, buildSpectateDockHtml, renderSpectateFightersHtml, clampSpectatePetPos, computeSpectatePetPositions, buildEvolutionFrames };

export function createSpectateOverlayController(opts = {}) {
  const win = opts.win !== undefined ? opts.win : (typeof window !== 'undefined' ? window : null);
  const doc = opts.doc !== undefined ? opts.doc : (typeof document !== 'undefined' ? document : null);
  const storage = opts.storage !== undefined ? opts.storage : (typeof sessionStorage !== 'undefined' ? sessionStorage : null);
  const posStorage = opts.posStorage !== undefined ? opts.posStorage : (win?.localStorage || (typeof localStorage !== 'undefined' ? localStorage : null));
  const pollMs = Number(opts.pollIntervalMs) > 0 ? Number(opts.pollIntervalMs) : 1000;
  const holdMs = Number(opts.bubbleHoldMs) > 0 ? Number(opts.bubbleHoldMs) : 8000;
  const setTimer = opts.setTimer || ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = opts.clearTimer || ((id) => clearTimeout(id));
  const setTick = opts.setTick || ((fn, ms) => setInterval(fn, ms));
  const clearTick = opts.clearTick || ((id) => clearInterval(id));

  let active = false, polling = false, pollTimer = null, unregHotkeys = null, sessionGen = 0;
  let lastPopHtml = '', lastHudHtml = '';
  let origFetch = null, guardedFetch = null, captureBound = false;
  let layerEl = null, bubblesEl = null, popEl = null, hudMidEl = null, origExitText = '', origBadgeText = '';
  const bubbleStore = createMultiBubbleStore({ setTimer, clearTimer, holdMs, onExpire: () => { renderBubbles(); renderDock(); } });
  const slotCardsCtl = createSpectateSlotCardsController({ doc, setTimer, clearTimer });

  const model = {
    agentId: '', agentName: '', themeColor: '', chibiSkin: '', avatar: null, replayUid: '', cursorSeq: 0, blindMode: false,
    menuOpen: false, feedOpen: false, bubbleScope: 'all', petBubbles: {},
    campaignFinished: false, simSession: null, agentStatus: null,
    animating: false, targetTimeHm: '',
    control: { spectate_active: true, paused: false, pace: 'normal' },
    feedItems: [], peerReplays: [],
  };
  const noopLedgerPop = { toggle() {}, close() {}, destroy() {}, isOpen() { return false; } };
  const createLedger = typeof opts.createSimLedgerPopover === 'function' ? opts.createSimLedgerPopover : (typeof win?.__createSimLedgerPopover === 'function' ? win.__createSimLedgerPopover : null);
  const snapCache = createSpectateSnapshotCache(); const ledgerPop = createLedger ? createLedger({ win, doc, popId: 'sim-ledger-popover-spectate', onOpenKline: (code, sname) => openArenaKline(code, sname, doc), onOpenDojo: () => emitCardJump('sim.main') }) : noopLedgerPop;
  const petCard = createSpectatePetCardController({ win, doc, onOpenKline: (code, sname) => openArenaKline(code, sname, doc), onSwitchSeat: (aid, uid) => { void switchSpectateSeat(aid, uid); } });
  const fightersCtl = createSpectateFightersController({
    win,
    doc,
    posStorage,
    onSelectPet: (nextAid, nextUid) => {
      if (nextAid && nextUid && (nextAid !== model.agentId || nextUid !== model.replayUid)) {
        void switchSpectateSeat(nextAid, nextUid);
      }
    },
    onOpenKline: (code, sname) => openArenaKline(code, sname, doc), onMovePet: () => petCard.reposition(),
    onContextPet: (aid, uid, anchorEl) => { petCard.open(aid, uid, anchorEl, model); },
  });

  function showReplayNews(items) {
    if (!Array.isArray(items) || !items.length || !win?.__v2SimShell) return;
    const fast = model.control?.pace === 'fast';
    const loader = opts.loadNewsPopup || (() => import(/* @vite-ignore */ '/plugins/sim/frontend/replay_news_pop.js'));
    Promise.resolve().then(loader).then((m) => {
      m?.attachToSimShell?.(win.__v2SimShell)?.handleEvent?.({ action: 'show', items, paused: false, fast });
    }).catch(() => {});
  }

  function appendFeeds(items) {
    if (!Array.isArray(items) || !items.length) return;
    const seen = new Set(model.feedItems.map((x) => x.seq));
    for (const it of items) {
      if (it && !seen.has(it.seq)) model.feedItems.push(it);
    }
    model.feedItems = model.feedItems.slice(-24);
  }

  const animator = createSpectateAnimator({
    win,
    setTimer,
    clearTimer,
    frameMsOverride: opts.tweenFrameMs !== undefined ? opts.tweenFrameMs : null,
    onFrame(frameSess, tgtSess) {
      model.simSession = frameSess;
      model.animating = true;
      model.targetTimeHm = String(tgtSess?.as_of_time || '').slice(0, 5);
      win?.__v2SimShell?.updateSession?.(frameSess, { silent: true });
      renderDock();
    },
    onSettle(settledSess, meta) {
      const prev = model.simSession;
      model.simSession = settledSess;
      model.animating = false;
      model.targetTimeHm = '';
      const simShell = win?.__v2SimShell;
      if (simShell) {
        if (!simShell.isReplay?.() || simShell.getSession?.()?.session_id !== settledSess.session_id) {
          simShell.enterReplay?.(settledSess, { silent: true });
        } else if (!meta?.initial) {
          const changed = !prev
            || prev.as_of_date !== settledSess.as_of_date
            || prev.as_of_time !== settledSess.as_of_time
            || Boolean(prev.reveal) !== Boolean(settledSess.reveal)
            || prev.equity !== settledSess.equity
            || prev.position_count !== settledSess.position_count
            || simShell.getSession?.()?.as_of_time !== settledSess.as_of_time;
          if (changed || meta?.crossDay) simShell.updateSession?.(settledSess);
        }
      }
      if (!opts.fetchFn) snapCache.warmCoreEndpoints(win, settledSess);
      renderDock();
    },
    onReleaseItems({ bubbles, feeds, news }) {
      appendFeeds(feeds);
      pushBubbles(bubbles);
      showReplayNews(news);
      renderDock();
    },
  });

  function getOrigin() {
    const loc = win?.location;
    return (loc?.origin && loc.origin !== 'null') ? loc.origin : 'http://localhost';
  }

  function rawFetch(url, init) {
    const fn = opts.fetchFn || origFetch || win?.fetch;
    if (typeof fn !== 'function') return Promise.reject(new Error('fetch unavailable'));
    return (opts.fetchFn ? fn(url, init) : fn.call(win, url, init));
  }

  function postJson(url, body) {
    return rawFetch(url, {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      cache: 'no-store',
      body: JSON.stringify(body || {}),
    }).then(async (r) => {
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d?.detail || d?.error || ('HTTP ' + r.status));
      return d;
    });
  }

  function emitCardJump(cardId, args) {
    try {
      doc?.dispatchEvent?.(new CustomEvent('panel:open-card', { detail: { cardId, args: args || {} }, bubbles: true, cancelable: true }));
    } catch {}
  }

  function syncHudChrome(isOn) {
    const hud = doc?.getElementById?.('sim-chrono-hud');
    if (!hud) return;
    const exitBtn = hud.querySelector?.('[data-sim-act="exit"]');
    const badge = hud.querySelector?.('.sim-hud-badge');
    if (isOn) {
      if (exitBtn && exitBtn.textContent !== '🚪 退出观战') {
        origExitText = origExitText || exitBtn.textContent || '⏏ 返回实盘';
        exitBtn.textContent = '🚪 退出观战';
      }
      if (badge) {
        if (!origBadgeText && !String(badge.textContent || '').includes('观战')) {
          origBadgeText = badge.textContent || 'REPLAY';
        }
        const wantBadge = '🎥 实况观战';
        if (badge.textContent !== wantBadge) badge.textContent = wantBadge;
        badge.setAttribute?.('title', `实况观战 · 当前跟随：${model.agentName || 'AI'}`);
      }
      if (!hudMidEl && doc?.createElement) {
        hudMidEl = doc.createElement('div');
        hudMidEl.id = SPECTATE_HUD_MID_ID;
        hudMidEl.setAttribute?.('data-un', '1');
        hudMidEl.addEventListener?.('click', onLayerClick);
      }
      if (hudMidEl) {
        if (hudMidEl.parentNode !== hud) {
          const rightEl = hud.querySelector?.('.sim-hud-right');
          if (rightEl && typeof hud.insertBefore === 'function') hud.insertBefore(hudMidEl, rightEl);
          else hud.appendChild?.(hudMidEl);
        }
        hudMidEl.className = `aa-sp-hud-mid${model.control?.paused ? ' is-paused' : ''}`;
        const nextHud = buildSpectateHudMidHtml(model);
        if (nextHud !== lastHudHtml) {
          hudMidEl.innerHTML = nextHud;
          lastHudHtml = nextHud;
        }
      }
    } else {
      if (exitBtn && origExitText) exitBtn.textContent = origExitText;
      if (badge && origBadgeText) { badge.textContent = origBadgeText; badge.removeAttribute?.('title'); }
      origExitText = '';
      origBadgeText = '';
      hudMidEl?.remove?.();
      lastHudHtml = '';
    }
  }

  function installGuards() {
    if (win && !guardedFetch && typeof (opts.fetchFn || win.fetch) === 'function' && !opts.fetchFn) {
      origFetch = win.fetch;
      guardedFetch = function spectateFetchGuard(input, init) {
        const origin = getOrigin();
        if (active && isOrderMutationRequest(input, init, origin)) {
          emitArenaToast(`🎥 当前正在观战「${model.agentName}」独立副本推演，已拦截手工改单（考场只读监考模式）`, doc);
          return Promise.resolve(new Response(JSON.stringify({ ok: false, error: 'spectate_read_only', detail: '观战模式下禁止手工修改 AI 账本' }), {
            status: 409,
            headers: { 'Content-Type': 'application/json' },
          }));
        }
        const hdrs = init?.headers;
        const reqTime = hdrs ? (typeof hdrs.get === 'function' ? hdrs.get('X-Sim-Time') : (hdrs['X-Sim-Time'] || hdrs['x-sim-time'])) : '';
        const simSh = win?.__v2SimShell;
        const curSess = active && simSh?.isReplay?.() ? simSh.getSession?.() : null;
        const hasInit = arguments.length >= 2;
        const invokeOrig = () => {
          if (curSess && reqTime && curSess.as_of_time !== reqTime) {
            simSh.updateSession?.({ ...curSess, as_of_time: reqTime, sim_time: reqTime }, { silent: true });
            try {
              return hasInit ? origFetch.call(win, input, init) : origFetch.call(win, input);
            } finally {
              simSh.updateSession?.(curSess, { silent: true });
            }
          }
          return hasInit ? origFetch.call(win, input, init) : origFetch.call(win, input);
        };
        if (active && curSess) {
          return snapCache.wrapFetch(input, init, origin, curSess, reqTime, invokeOrig);
        }
        return invokeOrig();
      };
      win.fetch = guardedFetch;
    }
    if (doc && !captureBound) {
      doc.addEventListener?.('click', onDocCaptureClick, true);
      captureBound = true;
    }
    const simShell = win?.__v2SimShell;
    if (simShell?.registerHotkeyHandler && !unregHotkeys) {
      unregHotkeys = simShell.registerHotkeyHandler(35, {
        isActive: () => active,
        togglePlay: () => { togglePause(); },
        getState: () => ({ playing: !model.control.paused, speed: 1 }),
        enterTurbo: () => emitArenaToast('🎥 观战模式可在顶部导播条切换「⚡ 全速」档位', doc),
        exitTurbo: () => {},
        step: () => emitArenaToast('🎥 观战模式下由 AI 推进时间（按 Space 可暂停/继续全场）', doc),
      });
    }
  }

  function removeGuards() {
    if (win && guardedFetch && win.fetch === guardedFetch && origFetch) win.fetch = origFetch;
    guardedFetch = null;
    origFetch = null;
    if (doc && captureBound) {
      doc.removeEventListener?.('click', onDocCaptureClick, true);
      captureBound = false;
    }
    unregHotkeys?.();
    unregHotkeys = null;
  }

  function onDocCaptureClick(ev) {
    if (!active) return;
    if (model.menuOpen && !ev.target?.closest?.('.aa-sp-menu,[data-sp-act="toggle-menu"]')) { model.menuOpen = false; renderDock(); }
    const ledgerHit = ev.target?.closest?.('[data-sim-act="open_sim"]');
    if (ledgerHit && ledgerHit.closest?.('.sim-hud')) { ev.preventDefault?.(); ev.stopPropagation?.(); ev.stopImmediatePropagation?.(); petCard.close(); ledgerPop.toggle(ledgerHit, buildSpectateLedgerAccounts(model), { title: '参战持仓总览' }); return; }
    const exitHit = ev.target?.closest?.('[data-sim-act="exit"]');
    const inHud = exitHit && exitHit.closest?.('.sim-hud');
    if (inHud) {
      ev.preventDefault?.();
      ev.stopPropagation?.();
      ev.stopImmediatePropagation?.();
      void exitSpectate({ stopCampaign: false });
    }
  }

  function clearAllBubbles() { bubbleStore.clear(); slotCardsCtl.clear(); renderBubbles(); }

  function dismissBubble(key, slotKey = '') {
    const slotKeys = slotKey ? slotCardsCtl.getSlotKeys(slotKey) : [];
    if (slotKeys.length) slotKeys.forEach((k) => bubbleStore.dismiss(k));
    else bubbleStore.dismiss(key);
    renderBubbles();
    renderDock();
  }

  function pushBubbles(items) {
    if (!Array.isArray(items) || !items.length) return;
    bubbleStore.push(items, model);
    renderBubbles();
  }

  function ensureDom() {
    if (layerEl || !doc?.createElement || !doc?.body) return layerEl;
    ensureSpectateCss(doc);
    const wrap = doc.createElement('div');
    wrap.id = SPECTATE_LAYER_ID;
    wrap.className = 'aa-sp-layer';
    wrap.setAttribute('data-un', '1');
    const bBox = doc.createElement('div');
    bBox.className = 'aa-sp-bubbles';
    const pBox = doc.createElement('div');
    pBox.className = 'aa-sp-pop';
    wrap.appendChild(bBox);
    wrap.appendChild(pBox);
    wrap.addEventListener?.('click', onLayerClick);
    wrap.addEventListener?.('keydown', (ev) => {
      if (ev.key === 'Escape' && (model.menuOpen || model.feedOpen)) { model.menuOpen = false; model.feedOpen = false; renderDock(); }
    });
    doc.body.appendChild(wrap);
    layerEl = wrap;
    bubblesEl = bBox;
    popEl = pBox;
    return layerEl;
  }

  function visibleSlots() {
    return buildSpectateSlotCards(bubbleStore.list(), { scope: model.bubbleScope, currentAgentId: model.agentId });
  }

  function renderBubbles() {
    model.petBubbles = bubbleStore.petStacks();
    if (!bubblesEl) return;
    slotCardsCtl.render(bubblesEl, bubbleStore.list(), { scope: model.bubbleScope, currentAgentId: model.agentId });
  }

  function renderDock() {
    if (!active) {
      petCard.close();
      if (layerEl) layerEl.hidden = true;
      fightersCtl.render(model, false);
      lastPopHtml = '';
      lastHudHtml = '';
      return;
    }
    ensureDom();
    if (layerEl && popEl) {
      layerEl.hidden = false;
      popEl.hidden = !(model.menuOpen || model.feedOpen);
      const nextPop = buildSpectatePopoverHtml(model);
      if (nextPop !== lastPopHtml) {
        popEl.innerHTML = nextPop;
        lastPopHtml = nextPop;
      }
    }
    fightersCtl.render(model, true);
    if (petCard.isOpen()) petCard.update(model);
    syncHudChrome(true);
  }

  async function setControlPatch(patch, toastMsg) {
    if (!model.agentId) return;
    try {
      const res = await postJson(`/api/p/agent_arena/seats/${encodeURIComponent(model.agentId)}/spectate/control`, patch);
      if (res?.control) model.control = { ...model.control, ...res.control };
      animator.setControl(model.control);
      renderDock();
      if (toastMsg) emitArenaToast(toastMsg, doc);
    } catch (err) {
      emitArenaToast(`导播控制失败：${err?.message || err}`, doc);
    }
  }

  function togglePause() {
    if (!active || model.campaignFinished) return Promise.resolve();
    const nextPaused = !model.control?.paused;
    return setControlPatch(
      { spectate_active: true, paused: nextPaused },
      nextPaused ? '⏸ 已通知全场参战伙伴在下一步暂缓时钟' : '▶ 已恢复全场参战伙伴实况推演',
    );
  }

  function onLayerClick(ev) {
    const t = ev.target;
    if (!t?.closest) return;
    const fold = t.closest('[data-sp-slot-toggle]');
    if (fold) { slotCardsCtl.toggleExpand(fold.getAttribute('data-sp-slot-toggle')); renderBubbles(); return; }
    const dis = t.closest('[data-sp-dismiss]');
    if (dis) { dismissBubble(dis.getAttribute('data-sp-dismiss'), dis.getAttribute('data-sp-dismiss-slot') || ''); return; }
    const kb = t.closest('[data-sp-kline]');
    if (kb) { openArenaKline(kb.getAttribute('data-sp-kline'), kb.getAttribute('data-sp-kname') || '', doc); return; }
    const jb = t.closest('[data-sp-jump]');
    if (jb) { model.menuOpen = false; emitCardJump(jb.getAttribute('data-sp-jump')); renderDock(); return; }
    const sw = t.closest('[data-sp-switch-agent]');
    if (sw) {
      const nextAid = sw.getAttribute('data-sp-switch-agent') || '', nextUid = sw.getAttribute('data-sp-switch-uid') || '';
      if (nextAid && nextUid && (nextAid !== model.agentId || nextUid !== model.replayUid)) void switchSpectateSeat(nextAid, nextUid);
      return;
    }
    const ab = t.closest('[data-sp-act]');
    if (!ab || ab.disabled) return;
    const act = ab.getAttribute('data-sp-act');
    if (act === 'toggle-pause') { void togglePause(); }
    else if (act === 'toggle-menu') { model.menuOpen = !model.menuOpen; renderDock(); }
    else if (act === 'cycle-pace') {
      const p = nextSpectatePace(model.control?.pace);
      void setControlPatch({ spectate_active: true, pace: p }, `🎬 观战节拍已切换：${{ slow: '🐢 慢速细品', normal: '▶ 标准观战', fast: '⚡ 全速推演' }[p] || p}`);
    } else if (act === 'toggle-feed') { model.feedOpen = !model.feedOpen; model.menuOpen = false; renderDock(); }
    else if (act === 'cycle-bubble-scope') { model.bubbleScope = model.bubbleScope === 'current' ? 'all' : 'current'; renderBubbles(); renderDock(); }
    else if (act === 'dock-pets-bottom') { fightersCtl.dockAllToBottom(model); petCard.reposition(); model.menuOpen = false; renderDock(); emitArenaToast('🐾 已将参战桌宠贴底归位', doc); }
    else if (act === 'exit-spectate') { void exitSpectate({ stopCampaign: false }); }
    else if (act === 'stop-campaign') { void exitSpectate({ stopCampaign: true }); }
    else if (act === 'finish-to-report') {
      void exitSpectate({ stopCampaign: false, silent: true }).then(() => setTimer(() => emitCardJump('agent_arena.main', { tab: 'campaign' }), 50));
    }
  }

  async function pollOnce() {
    if (!active || polling || !model.agentId) return;
    if (doc?.visibilityState === 'hidden') return;
    const myGen = sessionGen, myAid = model.agentId, myUid = model.replayUid;
    polling = true;
    try {
      const url = `/api/p/agent_arena/seats/${encodeURIComponent(myAid)}/spectate/poll?since_seq=${encodeURIComponent(model.cursorSeq)}&replay_uid=${encodeURIComponent(myUid)}&heartbeat=1`;
      const runFetch = async () => {
        const r = await rawFetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' });
        return r.ok ? r.json() : null;
      };
      const data = typeof win?.__v2ShellRunSilent === 'function' ? await win.__v2ShellRunSilent(runFetch) : await runFetch();
      if (!active || myGen !== sessionGen || model.agentId !== myAid || model.replayUid !== myUid || !data?.ok) return;

      if (typeof data.cursor_seq === 'number') model.cursorSeq = data.cursor_seq;
      if (data.control) {
        model.control = { ...model.control, ...data.control };
        animator.setControl(model.control);
      }
      if (data.agent_status) model.agentStatus = data.agent_status;
      if (data.theme_color) model.themeColor = data.theme_color;
      if (data.chibi_skin !== undefined) model.chibiSkin = data.chibi_skin || '';
      if (data.avatar) model.avatar = data.avatar;
      if (Array.isArray(data.peer_active_replays)) model.peerReplays = data.peer_active_replays;
      model.blindMode = Boolean(data.blind_mode);

      animator.ingest(data.sim_session || null, {
        feeds: data.feed_items,
        bubbles: data.bubble_items,
        news: data.triggered_news,
      });

      if (data.campaign_finished && !model.campaignFinished) {
        model.campaignFinished = true;
        emitArenaToast(`🏁 「${model.agentName}」已完成本场全景战役！`, doc);
      }
      model.animating = animator.isAnimating(); if (ledgerPop.isOpen()) ledgerPop.update(buildSpectateLedgerAccounts(model), { title: '参战持仓总览' }); renderDock();
    } catch {
      /* ignore transient error */
    } finally {
      if (myGen === sessionGen) polling = false;
    }
  }

  async function start(cfg = {}) {
    const aid = String(cfg.agentId || '').trim();
    const ruid = String(cfg.replayUid || cfg.simSession?.session_id || '').trim();
    if (!aid || !ruid) return false;
    if (pollTimer) { clearTick(pollTimer); pollTimer = null; } petCard.close();
    clearAllBubbles();
    snapCache.clear();
    Object.assign(model, {
      agentId: aid, agentName: String(cfg.agentName || aid), themeColor: cfg.themeColor || '', chibiSkin: cfg.chibiSkin || '',
      avatar: cfg.avatar || null, replayUid: ruid,
      cursorSeq: typeof cfg.cursorSeq === 'number' ? cfg.cursorSeq : -1,
      blindMode: Boolean(cfg.blindMode), menuOpen: false, feedOpen: false,
      campaignFinished: false, simSession: cfg.simSession || null,
      agentStatus: cfg.agentStatus || { icon: '🚀', label: '已连接进入全景时空', thought: '' },
      animating: false, targetTimeHm: '',
      control: { spectate_active: true, paused: false, pace: cfg.control?.pace || 'normal' },
      feedItems: Array.isArray(cfg.feedItems) ? cfg.feedItems.slice(-16) : [],
      peerReplays: Array.isArray(cfg.peerReplays) ? cfg.peerReplays : model.peerReplays,
    });
    animator.reset(model.simSession);
    animator.setControl(model.control);
    sessionGen += 1;
    polling = false;
    lastPopHtml = '';
    lastHudHtml = '';
    active = true;
    try { storage?.setItem?.(SPECTATE_SS_KEY, JSON.stringify({ agentId: aid, agentName: model.agentName, replayUid: ruid })); } catch {}
    doc?.documentElement?.setAttribute?.('data-aa-spectate', '1');
    if (model.simSession) win?.__v2SimShell?.enterReplay?.(model.simSession, { silent: Boolean(cfg.autoJumpCard) });
    installGuards();
    renderDock();
    if (Array.isArray(cfg.bubbleItems) && cfg.bubbleItems.length) { pushBubbles(cfg.bubbleItems); renderDock(); }
    void postJson(`/api/p/agent_arena/seats/${encodeURIComponent(aid)}/spectate/control`, {
      spectate_active: true,
      paused: false,
    }).catch(() => null);
    if (cfg.autoJumpCard) emitCardJump(cfg.autoJumpCard);
    if (model.simSession && !opts.fetchFn) {
      setTimer(() => { if (active && model.simSession) snapCache.warmCoreEndpoints(win, model.simSession); }, 320);
    }
    if (model.cursorSeq < 0) await pollOnce();
    pollTimer = setTick(pollOnce, pollMs);
    opts.onStateChange?.(getState());
    return true;
  }

  async function exitSpectate({ stopCampaign = false, silent = false } = {}) {
    if (!active) return;
    const myGen = ++sessionGen, aid = model.agentId, ruid = model.replayUid, aname = model.agentName;
    active = false; polling = false; lastPopHtml = ''; lastHudHtml = '';
    if (pollTimer) { clearTick(pollTimer); pollTimer = null; }
    animator.reset(null); snapCache.clear(); clearAllBubbles(); ledgerPop.close();
    fightersCtl.render(model, false); petCard.close(); syncHudChrome(false); removeGuards();
    doc?.documentElement?.removeAttribute?.('data-aa-spectate');
    if (layerEl) layerEl.hidden = true;
    try { storage?.removeItem?.(SPECTATE_SS_KEY); } catch {}
    await postJson(`/api/p/agent_arena/seats/${encodeURIComponent(aid)}/spectate/control`, { spectate_active: false, paused: false, clear_ticket: true }).catch(() => null);
    if (stopCampaign && ruid) {
      await postJson('/api/p/sim/replay/stop', { session_id: ruid, set_active: false }).catch(() => null);
      await postJson(`/api/p/agent_arena/seats/${encodeURIComponent(aid)}/campaigns/${encodeURIComponent(ruid)}/archive`, {}).catch(() => null);
    }
    if (myGen !== sessionGen) return;
    await win?.__v2SimShell?.exitReplay?.({ notifyBackend: false, hardReload: false, silent: true });
    if (myGen !== sessionGen) return;
    const sh = doc?.getElementById?.('stage-shield');
    if (sh) { sh.hidden = true; sh.classList?.remove?.('is-leaving'); sh.setAttribute?.('aria-hidden', 'true'); }
    if (!silent) emitArenaToast(stopCampaign ? `⏹ 已结束并归档「${aname}」的全景战役，恢复实盘模式` : `🚪 已退出全屏观战恢复实盘（「${aname}」可在后台继续推演）`, doc);
    opts.onStateChange?.(getState());
  }

  function destroy() {
    if (active) void exitSpectate({ stopCampaign: false, silent: true });
    if (pollTimer) { clearTick(pollTimer); pollTimer = null; }
    animator.reset(null); snapCache.clear(); clearAllBubbles(); ledgerPop.destroy();
    fightersCtl.destroy(); petCard.destroy(); slotCardsCtl.destroy(); syncHudChrome(false); removeGuards();
    layerEl?.remove?.(); layerEl = bubblesEl = popEl = hudMidEl = null;
  }

  function getState() {
    const slotCnt = bubblesEl ? slotCardsCtl.count() : visibleSlots().length;
    return {
      active, agentId: model.agentId, agentName: model.agentName, replayUid: active ? model.replayUid : '',
      paused: Boolean(model.control?.paused), pace: model.control?.pace || 'normal',
      cursorSeq: model.cursorSeq, bubblesCount: slotCnt,
      rawBubblesCount: filterBubblesByScope(bubbleStore.list(), model.bubbleScope, model.agentId).length,
      bubbleScope: model.bubbleScope, altPeek: fightersCtl.isAltPeek(),
      animating: animator.isAnimating(), displayTime: model.simSession?.as_of_time || '',
    };
  }

  async function switchSpectateSeat(nextAid, nextUid) {
    if (!nextAid || !nextUid) return;
    const prevAid = model.agentId;
    try {
      const r = await rawFetch(`/api/p/agent_arena/seats/${encodeURIComponent(nextAid)}/spectate/poll?since_seq=-1&replay_uid=${encodeURIComponent(nextUid)}&heartbeat=1`, { headers: { Accept: 'application/json' }, cache: 'no-store' });
      const poll = r.ok ? await r.json() : null;
      if (!poll?.sim_session) { try { storage?.removeItem?.(SPECTATE_SS_KEY); } catch {} emitArenaToast('切换视角失败：目标席位暂不可用', doc); return; }
      if (prevAid && prevAid !== nextAid) void postJson(`/api/p/agent_arena/seats/${encodeURIComponent(prevAid)}/spectate/control`, { spectate_active: false, paused: false }).catch(() => null);
      await start({
        agentId: poll.agent_id || nextAid, agentName: poll.agent_name || nextAid,
        themeColor: poll.theme_color || '', chibiSkin: poll.chibi_skin || '', avatar: poll.avatar || null,
        replayUid: poll.watched_replay_uid || nextUid, simSession: poll.sim_session,
        cursorSeq: typeof poll.cursor_seq === 'number' ? poll.cursor_seq : 0,
        blindMode: Boolean(poll.blind_mode), control: poll.control, agentStatus: poll.agent_status,
        feedItems: poll.feed_items, bubbleItems: poll.bubble_items, peerReplays: poll.peer_active_replays,
      });
      emitArenaToast(`🎥 已无缝切换全屏观战视角至「${poll.agent_name || nextAid}」`, doc);
    } catch (err) { emitArenaToast(`切换视角失败：${err?.message || err}`, doc); }
  }

  function restoreFromStorage() {
    if (active) return false;
    try {
      const saved = JSON.parse(storage?.getItem?.(SPECTATE_SS_KEY) || 'null');
      if (saved?.agentId && saved?.replayUid) { void switchSpectateSeat(String(saved.agentId), String(saved.replayUid)); return true; }
    } catch {}
    return false;
  }

  return { start, exitSpectate, pollOnce, togglePause, restoreFromStorage, destroy, getState, getElement: () => layerEl, getHudElement: () => hudMidEl, getFightersController: () => fightersCtl };
}

const GLOBAL_SPECTATE_KEY = '__v2ArenaSpectateOverlay';
let singletonCtl = null;
export function getSpectateOverlay(onStateChange) {
  const gWin = typeof window !== 'undefined' ? window : null;
  if (!singletonCtl && gWin?.[GLOBAL_SPECTATE_KEY]) singletonCtl = gWin[GLOBAL_SPECTATE_KEY];
  if (!singletonCtl) {
    singletonCtl = createSpectateOverlayController({ onStateChange: (st) => singletonCtl?._notify?.(st) });
    const subs = new Set();
    singletonCtl._subs = subs;
    singletonCtl._notify = (st) => subs.forEach((fn) => { try { fn(st); } catch {} });
    if (gWin) gWin[GLOBAL_SPECTATE_KEY] = singletonCtl;
  }
  if (typeof onStateChange === 'function') singletonCtl._subs?.add?.(onStateChange);
  if (gWin && !singletonCtl._restoreAttempted) { singletonCtl._restoreAttempted = true; singletonCtl.restoreFromStorage?.(); }
  return singletonCtl;
}
