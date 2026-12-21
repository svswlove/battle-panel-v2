// app/plugins/agent_arena/frontend/companion_pet_instance.js · 单只桌宠独立实例（独立坐标/拖拽/窗台/气泡/零按钮左键交互/右键看盘卡片）
import { esc } from '../../../web/shared/format.js';
import { writeGhostPref } from './ghost_pill.js?v=0.9.2';
import { themeColorClass } from './pixel_avatar.js?v=0.9.2';
import { openArenaKline } from './spectate_handshake.js?v=0.9.2';
import { CHIBI_SKINS, COMPANION_LAYER_ID, deriveCompanionPose, derivePinnedAskCard, patchCompanionMenuDom, pickChibiVoiceLine, renderBubbleInnerHtml, renderDollButtonHtml, resolveChibiSkinId } from './companion_frames.js?v=0.9.2';
import { DOLL_W, DOLL_H, EAR_W, clampCompanionPosition, computeCursorGaze, createCompanionPhysicsEngine, createCompanionPointerDrag, detectActiveKlineStock, normalizeCompanionCode, readCompanionPrefs, writeCompanionPrefs } from './companion_physics.js?v=0.9.2';
import { FEED_HIT_PAD_PX, buildFeedPromptMessage } from './companion_feed_drag.js?v=0.9.2';

export const AWAKE_ROAM_MS = 45000;
export const FEET_HOTSPOT_RATIO = 0.75;
const PAT_EMOJIS = ['💖', '🐟', '✨', '🎵'];
const PET_STAGGER_GAP = 18;
const makeCustomEvent = (type, detail) => (typeof CustomEvent === 'function' ? new CustomEvent(type, { detail, bubbles: true, cancelable: true }) : { type, detail });

export function computeStaggeredDefaultPos(slotIdx = 0, vw = 1280, vh = 800) {
  const safeVw = Math.max(320, Number(vw) || 1280), safeVh = Math.max(240, Number(vh) || 800);
  const stepX = DOLL_W + PET_STAGGER_GAP, perRow = Math.max(1, Math.floor((safeVw - 110) / stepX));
  const idx = Math.max(0, Math.floor(Number(slotIdx) || 0));
  const col = idx % perRow, row = Math.floor(idx / perRow);
  return { x: Math.max(16, safeVw - DOLL_W - 72 - col * stepX), y: Math.max(56, safeVh - DOLL_H - 6 - row * (DOLL_H + 14)) };
}

export function readPetPrefs(storage, agentId, slotIdx = 0) {
  const root = readCompanionPrefs(storage) || {};
  const map = (root.petsById && typeof root.petsById === 'object') ? root.petsById : {};
  if (agentId && map[agentId] && typeof map[agentId] === 'object') return map[agentId];
  if (slotIdx === 0 && Number.isFinite(Number(root.x)) && Number.isFinite(Number(root.y))) {
    return { x: Number(root.x), y: Number(root.y), dockSide: String(root.dockSide || ''), sleepingEar: Boolean(root.sleepingEar), skinId: String(root.skinId || '') };
  }
  return {};
}

export function writePetPrefs(storage, agentId, patch, extraRoot = {}) {
  const root = readCompanionPrefs(storage) || {};
  const petsById = (root.petsById && typeof root.petsById === 'object') ? { ...root.petsById } : {};
  const skinByAgent = { ...(root.skinByAgent || {}), ...(extraRoot.skinByAgent || {}) };
  if (agentId) petsById[agentId] = { ...(petsById[agentId] || {}), ...patch };
  writeCompanionPrefs(storage, { ...root, ...extraRoot, skinByAgent, petsById });
}

export function isFeetHotspotTap(tapInfo, model) {
  if (!tapInfo) return false;
  const zone = tapInfo.target?.closest?.('[data-cp-zone]')?.getAttribute?.('data-cp-zone');
  if (zone === 'feet') return true;
  if (zone === 'head' || zone === 'body') return false;
  const cy = Number(tapInfo.clientY);
  if (!Number.isFinite(cy)) return false;
  let topY = Number(model?.y), height = DOLL_H;
  const rect = tapInfo.dollEl?.getBoundingClientRect?.();
  if (rect && Number.isFinite(rect.top) && Number(rect.height) > 0) { topY = rect.top; height = rect.height; }
  return Number.isFinite(topY) && height > 0 && (cy - topY) >= height * FEET_HOTSPOT_RATIO;
}

export function createPetInstance(cfg) {
  const {
    agentId, slotIdx = 0, isPrimary = false, win, doc, storage, nowFn, setTimer, clearTimer,
    reqFrame, cancelFrame, getViewport, getArenaDisabled, getCurrentRoute, onAskCompanion, onCopyResume,
    onOpenWatch, onScoreSignalDismiss, onScoreSignalAsk, onSkinSync, onSocialEvent,
  } = cfg;
  let layerEl = null, anchorEl = null, bubSlot = null, menuSlot = null, dollSlot = null, menuCache = null;
  let bubbleTimer = null, patTimer = null, landTimer = null, alertTimer = null, enterTimer = null, lifeTimer = null, wakeTimer = null;
  let destroyed = false, patIdx = 0, lastBubHtml = '', lastDollHtml = '', lastPatHtml = '';

  const saved = readPetPrefs(storage, agentId, slotIdx);
  const rootPrefs = readCompanionPrefs(storage) || {};
  const skinMap = (rootPrefs.skinByAgent && typeof rootPrefs.skinByAgent === 'object') ? { ...rootPrefs.skinByAgent } : {};
  const vp0 = getViewport(), hasSavedPos = Number.isFinite(Number(saved.x)) && Number.isFinite(Number(saved.y));
  const defPos = computeStaggeredDefaultPos(slotIdx, vp0.vw, vp0.vh);
  const initPos = clampCompanionPosition(hasSavedPos ? saved.x : defPos.x, hasSavedPos ? saved.y : defPos.y, vp0.vw, vp0.vh, { sleepingEar: Boolean(saved.sleepingEar), forceDock: saved.dockSide || '', noSnap: !saved.dockSide });

  const model = {
    agentId, activeAgentId: agentId, isPrimary: Boolean(isPrimary), x: initPos.x, y: initPos.y, dockSide: initPos.dockSide,
    sleepingEar: Boolean(saved.sleepingEar), skinId: String(saved.skinId || skinMap[agentId] || ''), skinMap,
    faceDir: 1, gazeX: 0, gazeY: 0, locomotion: 'stand', airborne: false, activeLedge: null,
    snapshot: null, pose: null, menuMode: '', menuOpen: false, grabbed: false, landing: false,
    alertBounce: false, tiltDeg: 0, patEmoji: '', voiceSeq: 0, voiceLine: '',
    currentStock: { code: '', name: '' }, stockSource: '', feedTarget: null, feedHover: false, feedFreeze: false,
    codeDraftDirty: false, draftMsg: '', askFeedback: '', asking: false, lastAskParams: null,
    pendingAsk: null, trackedAskId: String(saved.trackedAskId || ''), dismissedAskId: String(saved.dismissedAskId || ''), hasPinnedCard: false,
    activeBubble: null, scoreSignal: null, hintToast: null, socialBubble: null, socialAnim: '', shortcutsOpen: false, shortcutsRoute: '', lastEventSeq: 0, lastBubbleSeq: 0, boostUntilMs: 0, awakeUntilMs: 0,
    localHints: { awaitingAsk: false, alertActive: false, awakeBoost: false, forceNap: false },
  };

  function resetTransientCardDrafts() {
    model.draftMsg = ''; model.feedTarget = null; model.shortcutsOpen = false; model.shortcutsRoute = '';
    if (model.stockSource === 'feed' || model.stockSource === 'card_input' || model.codeDraftDirty) {
      model.currentStock = { code: '', name: '' }; model.stockSource = ''; model.codeDraftDirty = false;
    }
  }

  const setMenuMode = (nextMode) => {
    const mode = nextMode === 'watch' ? 'watch' : '';
    if (!mode && (model.menuMode || model.draftMsg || model.feedTarget || model.stockSource === 'card_input' || model.codeDraftDirty)) {
      resetTransientCardDrafts();
    }
    model.menuMode = mode;
    model.menuOpen = Boolean(mode);
  };
  const savePrefs = () => {
    const extraRoot = isPrimary
      ? { x: model.x, y: model.y, dockSide: model.dockSide, sleepingEar: model.sleepingEar, activeAgentId: agentId, skinId: model.skinId, skinByAgent: model.skinMap }
      : { skinByAgent: model.skinMap };
    writePetPrefs(storage, agentId, { x: model.x, y: model.y, dockSide: model.dockSide, sleepingEar: model.sleepingEar, skinId: model.skinId, trackedAskId: model.trackedAskId, dismissedAskId: model.dismissedAskId }, extraRoot);
  };

  function ensureSlots() {
    if (!layerEl || !doc?.createElement) return false;
    if (anchorEl && anchorEl.parentNode === layerEl) return true;
    layerEl.innerHTML = '';
    [anchorEl, bubSlot, menuSlot, dollSlot] = ['aa-cp-anchor', 'aa-cp-bub-slot', 'aa-cp-menu-slot', 'aa-cp-doll-slot'].map((c) => Object.assign(doc.createElement('div'), { className: c }));
    anchorEl.appendChild(bubSlot); anchorEl.appendChild(menuSlot); anchorEl.appendChild(dollSlot); layerEl.appendChild(anchorEl);
    lastBubHtml = lastDollHtml = lastPatHtml = ''; menuCache = null;
    return true;
  }

  function syncGazeVars() {
    if (!layerEl?.style?.setProperty) return;
    layerEl.style.setProperty('--aa-face', String(model.faceDir < 0 ? -1 : 1));
    layerEl.style.setProperty('--aa-gaze-x', `${model.gazeX.toFixed(2)}px`);
    layerEl.style.setProperty('--aa-gaze-y', `${model.gazeY.toFixed(2)}px`);
  }

  function syncLayerPosition() {
    if (!layerEl) return;
    const { vw, vh } = getViewport();
    layerEl.style.left = `${Math.round(model.x)}px`; layerEl.style.top = `${Math.round(model.y)}px`; layerEl.style.transform = '';
    layerEl.style.setProperty?.('--aa-cp-tilt', `${model.tiltDeg}deg`); syncGazeVars();
    const cls = ['aa-cp-layer', 'aa-cp-pet'];
    if (model.dockSide === 'left') cls.push('is-dock-left'); else if (model.dockSide === 'right') cls.push('is-dock-right');
    if (model.menuMode && !model.sleepingEar) cls.push('is-menu-open');
    if (model.feedHover) cls.push('is-feed-target');
    if (model.socialAnim && !model.sleepingEar) cls.push(`is-social-${model.socialAnim}`);
    if (model.x < Math.min(320, vw * 0.42)) cls.push('is-pop-right');
    if (model.y < Math.min(300, vh * 0.44)) cls.push('is-pop-below');
    layerEl.className = cls.join(' ');
  }

  function syncSkinForSeat(seat) {
    const locked = seat?.chibi_skin && CHIBI_SKINS[seat.chibi_skin] ? seat.chibi_skin : '';
    if (locked) model.skinMap[agentId] = locked;
    const prevSkin = model.skinId;
    model.skinId = resolveChibiSkinId(locked || model.skinMap[agentId] || model.skinId, seat, slotIdx, storage);
    if (!model.voiceLine || prevSkin !== model.skinId) model.voiceLine = pickChibiVoiceLine(model.skinId, model.voiceSeq);
    if (!locked && model.skinMap[agentId] && CHIBI_SKINS[model.skinMap[agentId]]) onSkinSync?.(agentId, model.skinMap[agentId]);
  }

  function render() {
    if (!layerEl || destroyed) return;
    if (getArenaDisabled()) { layerEl.hidden = true; return; }
    const hasSeat = Boolean(model.snapshot?.has_seats && model.snapshot?.seat);
    layerEl.hidden = !hasSeat;
    if (!hasSeat) {
      layerEl.innerHTML = ''; anchorEl = bubSlot = menuSlot = dollSlot = menuCache = null; lastBubHtml = lastDollHtml = lastPatHtml = ''; return;
    }
    ensureSlots();
    const seat = model.snapshot.seat, comp = model.snapshot.companion || {}, tcCls = themeColorClass(seat.theme_color);
    syncSkinForSeat(seat);
    const nowTs = nowFn();
    model.localHints.awakeBoost = !model.localHints.forceNap && nowTs < model.awakeUntilMs;
    model.hasPinnedCard = !model.menuMode && !model.sleepingEar && Boolean(derivePinnedAskCard(model, nowTs));
    model.pose = deriveCompanionPose(model.snapshot, model.localHints);
    syncLayerPosition();
    anchorEl.className = `aa-cp-anchor ${tcCls}`;
    const nextBub = renderBubbleInnerHtml(model, model.pose, tcCls, nowTs);
    if (nextBub !== lastBubHtml) { bubSlot.innerHTML = nextBub; lastBubHtml = nextBub; }
    if (model.menuMode === 'watch' && !model.sleepingEar) {
      const res = patchCompanionMenuDom(menuSlot, menuCache, model, seat, comp, model.pose, tcCls, doc?.activeElement || null);
      menuCache = res.cache;
      if (res.mountedFresh) {
        if (enterTimer) clearTimer(enterTimer);
        enterTimer = setTimer(() => {
          enterTimer = null;
          const menuEl = menuSlot?.querySelector?.('.aa-cp-menu');
          if (menuEl?.classList?.remove) menuEl.classList.remove('is-enter');
          else if (menuEl?.className) menuEl.className = menuEl.className.replace(/\bis-enter\b/g, '').trim();
        }, 240);
      }
    } else if (menuCache) {
      if (enterTimer) { clearTimer(enterTimer); enterTimer = null; }
      menuSlot.innerHTML = ''; menuCache = null;
    }
    const nextDoll = renderDollButtonHtml(model, seat, model.pose, tcCls, false);
    if (nextDoll !== lastDollHtml) { dollSlot.innerHTML = nextDoll; lastDollHtml = nextDoll; lastPatHtml = ''; }
    const nextPat = (!model.sleepingEar && model.patEmoji) ? `<span class="aa-cp-pat-pop" aria-hidden="true">${esc(model.patEmoji)}</span>` : '';
    if (nextPat !== lastPatHtml) {
      const patEl = dollSlot.querySelector?.('[data-cp-el="pat-slot"]');
      if (patEl) patEl.innerHTML = nextPat;
      lastPatHtml = nextPat;
    }
  }

  function triggerLanding() {
    model.landing = true;
    if (landTimer) clearTimer(landTimer);
    landTimer = setTimer(() => { landTimer = null; model.landing = false; render(); }, 300);
  }

  const physCtl = createCompanionPhysicsEngine({
    model, getViewport, doc, reqFrame, cancelFrame, nowFn,
    onPositionSync: syncLayerPosition,
    onLand: () => { triggerLanding(); savePrefs(); render(); onSocialEvent?.('settled', agentId); },
    onStateChange: (persist) => { if (persist) { savePrefs(); onSocialEvent?.('settled', agentId); } render(); },
  });

  function wakeInteractively(holdMs = AWAKE_ROAM_MS) {
    model.localHints.forceNap = false;
    model.awakeUntilMs = Math.max(model.awakeUntilMs, nowFn() + holdMs);
    model.localHints.awakeBoost = true;
    if (wakeTimer) clearTimer(wakeTimer);
    wakeTimer = setTimer(() => {
      wakeTimer = null;
      model.localHints.awakeBoost = nowFn() < model.awakeUntilMs;
      if (!model.localHints.awakeBoost && !model.airborne && !model.grabbed) {
        physCtl.stopMotion();
        if (model.locomotion === 'walk') model.locomotion = model.activeLedge ? 'sit' : 'stand';
        render();
      }
    }, holdMs + 30);
  }

  function showBubble(bub, holdMs = 5200) {
    model.activeBubble = bub;
    if (bubbleTimer) clearTimer(bubbleTimer);
    bubbleTimer = holdMs > 0 ? setTimer(() => { bubbleTimer = null; model.activeBubble = null; render(); }, holdMs) : null;
  }

  function triggerPatFeedback(advanceLine = true) {
    patIdx = (patIdx + 1) % PAT_EMOJIS.length;
    model.patEmoji = PAT_EMOJIS[patIdx];
    if (advanceLine) {
      model.voiceSeq += 1;
      model.voiceLine = pickChibiVoiceLine(model.skinId || resolveChibiSkinId('', model.snapshot?.seat), model.voiceSeq);
    }
    if (patTimer) clearTimer(patTimer);
    patTimer = setTimer(() => { patTimer = null; model.patEmoji = ''; render(); }, 1100);
  }

  function setSleepingEar(on) {
    physCtl.stopMotion(); model.sleepingEar = Boolean(on); setMenuMode(''); model.airborne = false;
    const { vw, vh } = getViewport();
    const force = model.sleepingEar ? (model.dockSide || (model.x < vw / 2 ? 'left' : 'right')) : model.dockSide;
    const next = clampCompanionPosition(model.x, model.y, vw, vh, { sleepingEar: model.sleepingEar, forceDock: force, noSnap: !model.sleepingEar && !force });
    model.x = next.x; model.y = next.y; model.dockSide = next.dockSide; savePrefs(); render();
  }

  function hopToNearestLedge() {
    if (model.sleepingEar) setSleepingEar(false);
    wakeInteractively(); setMenuMode('');
    return physCtl.hopToNearestLedge();
  }

  function openWatchPanel() {
    if (model.sleepingEar) setSleepingEar(false);
    if (model.menuMode === 'watch') { closeMenu(); return; }
    resetTransientCardDrafts();
    const domStk = detectActiveKlineStock(doc);
    const modal = doc?.getElementById?.('klineModal');
    const klineClosed = model.stockSource === 'kline' || (model.stockSource === 'open_kline' && modal && (modal.hidden || modal.style?.display === 'none'));
    if (domStk?.code) {
      model.currentStock = domStk; model.stockSource = 'kline'; model.codeDraftDirty = false;
    } else if (klineClosed) {
      model.currentStock = { code: '', name: '' }; model.stockSource = '';
    }
    if (!model.localHints.forceNap) wakeInteractively();
    onOpenWatch?.(agentId);
    setMenuMode('watch'); render();
  }

  function clearKlineStockIfStale() {
    if ((model.stockSource === 'kline' || model.stockSource === 'open_kline') && !model.codeDraftDirty && !model.feedTarget) {
      model.currentStock = { code: '', name: '' }; model.stockSource = '';
      if (model.menuMode === 'watch') render();
    }
  }

  function setFeedDragFreeze(active) {
    model.feedFreeze = Boolean(active);
    if (model.feedFreeze) {
      physCtl.stopMotion();
      if (model.locomotion === 'walk') model.locomotion = model.activeLedge ? 'sit' : 'stand';
    } else if (model.feedHover) {
      model.feedHover = false; syncLayerPosition();
    }
  }

  function setFeedHover(on) { const next = Boolean(on); if (model.feedHover !== next) { model.feedHover = next; syncLayerPosition(); } }

  function aimGazeAt(cx, cy) {
    if (destroyed || !layerEl || layerEl.hidden || model.sleepingEar) return;
    const g = computeCursorGaze(cx, cy, model, !model.airborne);
    model.faceDir = g.faceDir; model.gazeX = g.gazeX; model.gazeY = g.gazeY; syncGazeVars();
  }

  function getCatchRect(pad = FEED_HIT_PAD_PX) {
    if (destroyed || !layerEl || layerEl.hidden) return null;
    const r = layerEl.getBoundingClientRect?.();
    const w = model.sleepingEar ? EAR_W : DOLL_W, h = model.sleepingEar ? 46 : DOLL_H;
    const left = (r && r.width > 0) ? r.left : model.x;
    const top = (r && r.height > 0) ? r.top : model.y;
    const right = (r && r.width > 0) ? r.right : (model.x + w);
    const bottom = (r && r.height > 0) ? r.bottom : (model.y + h);
    return { left: left - pad, top: top - pad, right: right + pad, bottom: bottom + pad };
  }

  function receiveFeedTarget(payload) {
    if (!payload || destroyed) return;
    if (model.sleepingEar) setSleepingEar(false);
    physCtl.stopMotion(); wakeInteractively();
    model.feedHover = false; model.feedFreeze = false; model.askFeedback = ''; model.draftMsg = '';
    model.patEmoji = '🐟'; triggerLanding();
    if (patTimer) clearTimer(patTimer);
    patTimer = setTimer(() => { patTimer = null; model.patEmoji = ''; render(); }, 1100);
    if (payload.kind === 'stock' && payload.code) {
      model.feedTarget = payload; model.currentStock = { code: payload.code, name: payload.name || '' };
      model.stockSource = 'feed'; model.codeDraftDirty = false;
    } else {
      model.feedTarget = payload; model.currentStock = { code: '', name: '' };
      model.stockSource = 'feed'; model.codeDraftDirty = true;
    }
    onOpenWatch?.(agentId); setMenuMode('watch'); render();
  }

  const closeMenu = () => { if (model.menuMode) { resetTransientCardDrafts(); setMenuMode(''); render(); } };

  function handleHeadPat() {
    const wasSleeping = model.pose?.state === 'SLEEPING';
    wakeInteractively(wasSleeping ? 90000 : AWAKE_ROAM_MS);
    setMenuMode(''); triggerPatFeedback(true);
    const seatName = model.snapshot?.seat?.name || agentId;
    showBubble({ icon: model.patEmoji || '💖', kind_label: wasSleeping ? `${seatName} 醒啦` : seatName, text: model.voiceLine }, 4500);
    render();
  }

  const { onPointerDown, onPointerMove, finishPointer, isDragging } = createCompanionPointerDrag({
    model, getViewport, getCaptureNode: () => layerEl, nowFn, physCtl, onStartDrag: () => { resetTransientCardDrafts(); onSocialEvent?.('interrupt', agentId); render(); }, onSyncPos: syncLayerPosition,
    onEdgeLand: (mode, vx = 0, vy = 0) => {
      wakeInteractively();
      if (mode === 'drop') { physCtl.startGravityDrop(vx, vy); return; }
      if (mode) triggerLanding();
      savePrefs(); render(); onSocialEvent?.('settled', agentId);
    },
    onTapDoll: (tapInfo) => {
      if (model.sleepingEar) { setSleepingEar(false); handleHeadPat(); return; }
      if (isFeetHotspotTap(tapInfo, model)) { hopToNearestLedge(); return; }
      handleHeadPat();
    },
  });

  function onLayerContextMenu(ev) {
    if (!ev?.target?.closest?.('[data-cp-doll="1"]')) return;
    ev.preventDefault?.(); ev.stopPropagation?.();
    if (isDragging()) finishPointer(ev, true, true);
    openWatchPanel();
  }

  function onLayerClick(ev) {
    const actEl = ev.target?.closest?.('[data-cp-act]');
    if (!actEl || actEl.hasAttribute('data-cp-doll')) return;
    const act = actEl.getAttribute('data-cp-act');
    if (act === 'ask-submit') return;
    ev.preventDefault?.(); ev.stopPropagation?.();
    if (act === 'dismiss-bubble') { model.activeBubble = null; render(); }
    else if (act === 'dismiss-reply-card' || act === 'reopen-watch') {
      const rid = actEl.getAttribute('data-cp-req-id') || model.snapshot?.companion?.last_ask?.req_id || model.pendingAsk?.reqId || model.trackedAskId || '';
      if (rid) model.dismissedAskId = rid;
      model.pendingAsk = null; model.localHints.awaitingAsk = false; model.activeBubble = null;
      savePrefs();
      if (act === 'reopen-watch') openWatchPanel(); else render();
    }
    else if (act === 'dismiss-score-signal') { model.scoreSignal = null; onScoreSignalDismiss?.(); render(); }
    else if (act === 'ask-score-signal') {
      const sg = model.scoreSignal;
      if (sg && !sg.isReplay && !sg.blindMode && !win?.__v2SimShell?.isReplay?.()) { model.scoreSignal = null; onScoreSignalAsk?.(agentId, sg.handoffPrompt); }
    } else if (act === 'toggle-shortcuts') {
      model.shortcutsOpen = !model.shortcutsOpen; model.shortcutsRoute = model.shortcutsOpen ? (getCurrentRoute?.() || 'default') : ''; render();
    } else if (act === 'open-arena') {
      setMenuMode(''); writeGhostPref(false);
      try { doc?.dispatchEvent?.(makeCustomEvent('aa:expand-arena', { agentId })); } catch {}
      try { doc?.dispatchEvent?.(makeCustomEvent('panel:open-card', { cardId: 'agent_arena.main', args: {} })); } catch {}
      render();
    } else if (act === 'open-kline') {
      const code = actEl.getAttribute('data-cp-code') || '', name = actEl.getAttribute('data-cp-name') || '';
      if (code) openArenaKline(code, name, doc);
    } else if (act === 'clear-stock') {
      model.currentStock = { code: '', name: '' }; model.feedTarget = null; model.stockSource = ''; model.codeDraftDirty = true;
      const inp = menuSlot?.querySelector?.('[data-cp-code-input]'); if (inp) inp.value = ''; render();
    } else if (act === 'pick-feed-stock') {
      const code = normalizeCompanionCode(actEl.getAttribute('data-cp-code') || '');
      const name = String(actEl.getAttribute('data-cp-name') || '').trim();
      if (code) {
        const bg = model.feedTarget?.snippet || '';
        model.feedTarget = { kind: 'stock', icon: '🎯', code, name, label: `${code}${name ? ` ${name}` : ''}`, snippet: bg, stocks: [] };
        model.currentStock = { code, name }; model.stockSource = 'feed'; model.codeDraftDirty = false; render();
      }
    } else if (act === 'retry-ask') {
      const lp = model.lastAskParams || {}, la = model.snapshot?.companion?.last_ask || {};
      const rk = lp.promptKind || la.prompt_kind || (la.ts_code ? 'watch_together' : 'market_overview');
      const rmsg = lp.customMessage || (rk === 'custom' ? (la.message || '') : '');
      if (la.ts_code && !model.currentStock.code) model.currentStock = { code: la.ts_code, name: la.stock_name || '' };
      void onAskCompanion?.(agentId, rk, rmsg);
    } else if (act === 'copy-resume') void onCopyResume?.(agentId);
    else if (act === 'ask-market') void onAskCompanion?.(agentId, 'market_overview', '');
    else if (act === 'ask-feed') {
      const fKey = actEl.getAttribute('data-cp-feed-key') || '';
      const msg = buildFeedPromptMessage(model.feedTarget, fKey, '');
      if (msg) void onAskCompanion?.(agentId, 'custom', msg);
    } else if (act === 'ask-watch' || act === 'ask-1r') {
      const hasBg = model.feedTarget?.kind === 'stock' && Boolean(model.feedTarget.snippet);
      const msg = hasBg ? buildFeedPromptMessage(model.feedTarget, act, '') : '';
      void onAskCompanion?.(agentId, act === 'ask-1r' ? 'eval_1r' : 'watch_together', msg);
    }
  }

  function onLayerInput(ev) {
    if (ev.target?.hasAttribute?.('data-cp-ask-input') || ev.target?.name === 'message') model.draftMsg = String(ev.target.value || '');
    else if (ev.target?.hasAttribute?.('data-cp-code-input')) {
      model.codeDraftDirty = true; model.feedTarget = null; model.stockSource = 'card_input';
      const code = normalizeCompanionCode(ev.target.value);
      model.currentStock = code ? { code, name: '' } : { code: '', name: '' };
      if (model.menuMode === 'watch') render();
    }
  }

  function onLayerSubmit(ev) {
    const form = ev.target?.closest?.('[data-cp-ask-form]');
    if (!form || model.asking) return;
    ev.preventDefault?.();
    const msg = String(form.querySelector?.('[data-cp-ask-input], input[name="message"]')?.value ?? model.draftMsg ?? '').trim();
    if (!msg) return;
    const hasCtx = model.feedTarget && (model.feedTarget.kind !== 'stock' || model.feedTarget.snippet);
    void onAskCompanion?.(agentId, 'custom', hasCtx ? buildFeedPromptMessage(model.feedTarget, 'custom', msg) : msg);
  }

  const onGlobalPointerUp = (ev) => { if (isDragging()) finishPointer(ev, false); };
  const onGlobalPointerCancel = (ev) => { if (isDragging()) finishPointer(ev, true, true); };
  const onLostPointerCapture = (ev) => { if (isDragging() && ev?.buttons !== undefined && (Number(ev.buttons) & 1) === 0) finishPointer(ev, false); };
  const onPreventDragStart = (ev) => { ev?.preventDefault?.(); };

  function handleDocPointerMove(ev) {
    if (destroyed || !layerEl || layerEl.hidden) return;
    if (isDragging()) { onPointerMove(ev); return; }
    if (model.sleepingEar) return;
    const cx = Number(ev?.clientX), cy = Number(ev?.clientY);
    if (!Number.isFinite(cx) || !Number.isFinite(cy)) return;
    const allowTurn = !model.airborne && model.locomotion !== 'walk' && model.pose?.state !== 'SLEEPING';
    const g = computeCursorGaze(cx, cy, model, allowTurn);
    model.faceDir = g.faceDir; model.gazeX = g.gazeX; model.gazeY = g.gazeY; syncGazeVars();
  }

  function handleResize() {
    const { vw, vh } = getViewport();
    const next = clampCompanionPosition(model.x, model.y, vw, vh, { sleepingEar: model.sleepingEar, forceDock: model.dockSide, noSnap: !model.dockSide });
    model.x = next.x; model.y = next.y; model.dockSide = next.dockSide;
    physCtl.verifyActiveLedge(); savePrefs(); syncLayerPosition();
  }

  function scheduleMicroLife(autoPoll) {
    if (lifeTimer) { clearTimer(lifeTimer); lifeTimer = null; }
    if (destroyed || getArenaDisabled() || autoPoll === false) return;
    lifeTimer = setTimer(() => { lifeTimer = null; if (!destroyed && !getArenaDisabled()) { physCtl.runMicroLifeTick(); scheduleMicroLife(autoPoll); } }, 9500);
  }

  function pauseMicroLife() { if (lifeTimer) { clearTimer(lifeTimer); lifeTimer = null; } }
  function stopRuntime() {
    if (isDragging()) finishPointer(null, true, true);
    physCtl.stopMotion(); pauseMicroLife();
    model.activeLedge = null; model.airborne = false; model.grabbed = false;
    setMenuMode(''); model.activeBubble = null; model.scoreSignal = null; model.hintToast = null; model.socialBubble = null; model.socialAnim = '';
    if (layerEl) layerEl.hidden = true;
  }

  function beginActiveAsk({ tsCode = '', stockName = '', promptKind = '', feedback = '正在直连原看盘会话…' } = {}) {
    model.pendingAsk = { reqId: 'pending_local', tsCode, stockName, promptKind, feedback, startEventSeq: model.lastEventSeq, startedAtMs: nowFn() };
    model.localHints.awaitingAsk = true; model.askFeedback = feedback; model.activeBubble = null;
    if (bubbleTimer) { clearTimer(bubbleTimer); bubbleTimer = null; }
    physCtl.stopMotion(); closeMenu(); render();
  }

  function confirmActiveAsk({ reqId = '', tsCode = '', stockName = '', promptKind = '', feedback = '' } = {}) {
    if (reqId) { model.trackedAskId = reqId; if (model.dismissedAskId === reqId) model.dismissedAskId = ''; }
    model.pendingAsk = { reqId: reqId || 'pending_local', tsCode, stockName, promptKind, feedback, startEventSeq: model.pendingAsk?.startEventSeq ?? model.lastEventSeq, startedAtMs: model.pendingAsk?.startedAtMs || nowFn() };
    model.draftMsg = ''; model.feedTarget = null; model.askFeedback = feedback;
    savePrefs(); closeMenu(); render();
  }

  function failActiveAsk(msg) { model.pendingAsk = null; model.localHints.awaitingAsk = false; model.askFeedback = msg; render(); }

  function applySnapshot(data) {
    if (destroyed || !data) return;
    const prevSeq = model.lastEventSeq, prevAgent = model.snapshot?.active_agent_id || '';
    model.snapshot = data;
    const comp = data.companion || {}, nextSeq = Number(comp.event_seq || 0);
    const remoteAsk = comp.last_ask && typeof comp.last_ask === 'object' ? comp.last_ask : null;
    const remoteReqId = String(remoteAsk?.req_id || '').trim();
    const askSt = String(remoteAsk?.status || '').toUpperCase();
    model.lastEventSeq = nextSeq;
    if (!remoteAsk) {
      if (model.pendingAsk && (nextSeq > prevSeq || (!comp.is_streaming && comp.pose_state !== 'THINKING'))) {
        model.pendingAsk = null; model.localHints.awaitingAsk = false;
      }
    } else if (['ANSWERED', 'FAILED', 'LOST', 'TIMEOUT'].includes(askSt)) {
      if (model.pendingAsk && (!model.pendingAsk.reqId || model.pendingAsk.reqId === 'pending_local' || model.pendingAsk.reqId === remoteReqId)) {
        if (remoteReqId) { model.trackedAskId = remoteReqId; savePrefs(); }
        model.pendingAsk = null;
      }
      model.localHints.awaitingAsk = false;
      if (remoteAsk.feedback) model.askFeedback = remoteAsk.feedback;
    } else if (['QUEUED', 'BUSY_RETRY', 'DELIVERED'].includes(askSt)) {
      if (model.pendingAsk && (!model.pendingAsk.reqId || model.pendingAsk.reqId === 'pending_local' || model.pendingAsk.reqId === remoteReqId)) {
        if (remoteReqId && model.trackedAskId !== remoteReqId) { model.trackedAskId = remoteReqId; savePrefs(); }
        model.localHints.awaitingAsk = model.dismissedAskId !== remoteReqId;
      }
      if (remoteAsk.feedback) model.askFeedback = remoteAsk.feedback;
    }
    const pinnedCard = derivePinnedAskCard(model, nowFn());
    if (pinnedCard?.phase === 'error' && pinnedCard.isTimeout) {
      model.pendingAsk = null; model.localHints.awaitingAsk = false;
    }
    const hasPinned = Boolean(pinnedCard);
    const bub = comp.latest_bubble, bubSeq = Number(bub?.seq || 0), sameAgent = !prevAgent || prevAgent === data.active_agent_id;
    if (prevSeq === 0 && bubSeq > 0) model.lastBubbleSeq = bubSeq;
    if (sameAgent && prevSeq > 0 && nextSeq > prevSeq && bub && bubSeq > model.lastBubbleSeq && ['WAKE_HIT', 'ORDER_SUBMIT', 'ORDER_FILL', 'ORDER_PASS', 'NIGHTLY_REVIEW', 'WEEKLY_REVIEW'].includes(bub.event_type)) {
      model.lastBubbleSeq = bubSeq;
      wakeInteractively(); model.localHints.alertActive = true; model.alertBounce = true; showBubble(bub, 9500);
      if (alertTimer) clearTimer(alertTimer);
      alertTimer = setTimer(() => { model.localHints.alertActive = false; model.alertBounce = false; render(); }, 6500);
    } else if (comp.pose_state === 'SESSION_LOST' && !hasPinned && !model.activeBubble && !model.menuMode) {
      showBubble({ icon: '⚠️', kind_label: '会话待接续', text: '原看盘会话已清理，点此一键复制接续指令', action: 'copy-resume' }, 0);
    } else if (comp.pose_state === 'THINKING' && !hasPinned && bub && !model.menuMode && !model.activeBubble) {
      showBubble(bub, 5000);
    }
    physCtl.verifyActiveLedge(); render();
  }

  function setCharacterSkin(nextSkin) {
    if (!CHIBI_SKINS[nextSkin]) return;
    model.skinId = nextSkin; model.skinMap[agentId] = nextSkin;
    if (model.snapshot?.seat) model.snapshot.seat.chibi_skin = nextSkin;
    model.voiceLine = pickChibiVoiceLine(nextSkin, model.voiceSeq); savePrefs(); render();
  }

  if (doc?.body) {
    doc.querySelectorAll?.(`.aa-cp-pet[data-aa-pet-id="${agentId}"]`)?.forEach?.((n) => n.remove?.());
    for (const ch of Array.from(doc.body.children || [])) {
      if (ch?.getAttribute?.('data-aa-pet-id') === agentId) ch.remove?.();
    }
    const primarySlotEl = doc.getElementById?.(COMPANION_LAYER_ID);
    const existing = (isPrimary && primarySlotEl && !primarySlotEl.getAttribute?.('data-aa-pet-id')) ? primarySlotEl : null;
    const usePrimaryId = Boolean(existing || (isPrimary && !primarySlotEl));
    layerEl = existing || Object.assign(doc.createElement('div'), { id: usePrimaryId ? COMPANION_LAYER_ID : `${COMPANION_LAYER_ID}-${agentId}`, className: 'aa-cp-layer aa-cp-pet', hidden: true });
    layerEl.setAttribute?.('data-aa-pet-id', agentId); layerEl.setAttribute?.('data-un', '1'); layerEl.setAttribute?.('data-no-hover-card', '1');
    if (!layerEl.parentNode) doc.body.appendChild(layerEl);
    [['pointerdown', onPointerDown], ['pointermove', onPointerMove], ['pointerup', onGlobalPointerUp], ['pointercancel', onGlobalPointerCancel], ['lostpointercapture', onLostPointerCapture], ['contextmenu', onLayerContextMenu], ['dragstart', onPreventDragStart], ['click', onLayerClick], ['input', onLayerInput], ['submit', onLayerSubmit]].forEach(([ev, fn]) => layerEl.addEventListener(ev, fn));
  }

  function destroy() {
    destroyed = true; physCtl.destroy();
    [bubbleTimer, patTimer, landTimer, alertTimer, enterTimer, lifeTimer, wakeTimer].forEach((t) => { if (t) clearTimer(t); });
    bubbleTimer = patTimer = landTimer = alertTimer = enterTimer = lifeTimer = wakeTimer = null;
    layerEl?.remove?.(); layerEl = anchorEl = bubSlot = menuSlot = dollSlot = menuCache = null;
  }

  return {
    agentId, model, getElement: () => layerEl, getMenuSlot: () => menuSlot, isDragging, finishPointer,
    handleDocPointerMove, handleResize, scheduleMicroLife, pauseMicroLife, stopRuntime, stopMotion: physCtl.stopMotion,
    verifyActiveLedge: physCtl.verifyActiveLedge, stepPhysics: physCtl.stepPhysics, hopToNearestLedge,
    setSleepingEar, setCharacterSkin, openWatchPanel, closeMenu, wakeInteractively, showBubble, applySnapshot, render, destroy,
    clearKlineStockIfStale, setFeedDragFreeze, setFeedHover, aimGazeAt, getCatchRect, receiveFeedTarget,
    beginActiveAsk, confirmActiveAsk, failActiveAsk,
    setScoreSignal: (sig) => { if (!destroyed) { model.scoreSignal = sig; render(); } },
    setHintToast: (hint) => { if (!destroyed) { model.hintToast = hint || null; render(); } },
    setSocialState: (st) => { if (!destroyed) { model.socialBubble = st?.bubble || null; model.socialAnim = st?.anim || ''; syncLayerPosition(); render(); } },
    facePoint: (tx, _ty) => { if (!destroyed && !model.sleepingEar && !model.grabbed && !model.airborne) { const dx = Number(tx) - (model.x + DOLL_W * 0.5); if (Math.abs(dx) > 2) { model.faceDir = dx >= 0 ? 1 : -1; syncGazeVars(); } } },
    refreshShortcutsRoute: (route) => { if (!destroyed && model.shortcutsOpen && route && model.shortcutsRoute !== route) { model.shortcutsRoute = route; render(); } },
    setStockContext: (stk, forceRender = false, source = 'manual') => {
      model.currentStock = stk; model.stockSource = source; model.feedTarget = null; model.codeDraftDirty = false;
      if (forceRender || model.menuMode === 'watch') render();
    },
    containsTarget: (t) => Boolean(layerEl && (t === layerEl || layerEl.contains?.(t))),
    getState: () => ({
      agentId, x: Math.round(model.x), y: Math.round(model.y), dockSide: model.dockSide, sleepingEar: model.sleepingEar,
      skinId: model.skinId, locomotion: model.locomotion, airborne: model.airborne, onLedge: Boolean(model.activeLedge),
      faceDir: model.faceDir, gazeX: model.gazeX, gazeY: model.gazeY, menuOpen: Boolean(model.menuMode), menuMode: model.menuMode,
      voiceLine: model.voiceLine, patEmoji: model.patEmoji, grabbed: model.grabbed, activeAgentId: agentId,
      pose: model.pose, currentStock: { ...model.currentStock }, feedTarget: model.feedTarget, feedHover: model.feedHover,
      activeBubble: model.activeBubble, scoreSignal: model.scoreSignal, hintToast: model.hintToast, socialBubble: model.socialBubble, socialAnim: model.socialAnim, shortcutsOpen: Boolean(model.shortcutsOpen), shortcutsRoute: model.shortcutsRoute,
      pinnedAskCard: derivePinnedAskCard(model, nowFn()), dismissedAskId: model.dismissedAskId,
      askFeedback: model.askFeedback, fastMode: nowFn() < model.boostUntilMs || Boolean(model.pendingAsk) || model.localHints.awaitingAsk || model.pose?.state === 'THINKING',
    }),
  };
}
