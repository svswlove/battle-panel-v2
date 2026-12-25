// app/plugins/agent_arena/frontend/spectate_fighters.js · 全景观战独立可拖拽分体参战桌宠舞台（自由摆放、坐标记忆、点击切视角）
import { esc, pct, clsSign } from '../../../web/shared/format.js';
import { CHIBI_SKINS, renderChibiSpriteStack, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { buildOverheadStackHtml } from './spectate_multi_bubbles.js?v=0.9.2';
import {
  buildFighterHoldingsPillHtml,
  formatSpectateFighterClock,
  isClockDesynced,
  normalizeFighterHoldings,
} from './spectate_holdings_pill.js?v=0.9.2';

export const SPECTATE_FIGHTERS_ID = 'aa-spectate-fighters';
export const LS_SPECTATE_POS_KEY = 'v2.aa.spectate.petPos';
export const FIGHTER_DRAG_THRESHOLD_PX = 5;
const UNIT_W = 112;
const UNIT_H = 108;
const MIN_HUD_TOP = 52;

export function readSpectatePetPositions(storage) {
  const st = storage !== undefined ? storage : (typeof localStorage !== 'undefined' ? localStorage : null);
  try {
    const obj = JSON.parse(st?.getItem?.(LS_SPECTATE_POS_KEY) || 'null');
    return obj && typeof obj === 'object' ? obj : {};
  } catch {
    return {};
  }
}

export function writeSpectatePetPositions(storage, posMap) {
  const st = storage !== undefined ? storage : (typeof localStorage !== 'undefined' ? localStorage : null);
  try { st?.setItem?.(LS_SPECTATE_POS_KEY, JSON.stringify(posMap || {})); } catch {}
}

export function clampSpectatePetPos(x, y, vw = 1280, vh = 800) {
  const safeVw = Math.max(320, Number(vw) || 1280);
  const safeVh = Math.max(240, Number(vh) || 800);
  const maxX = Math.max(10, safeVw - UNIT_W - 10);
  const maxY = Math.max(MIN_HUD_TOP, safeVh - UNIT_H - 10);
  return {
    x: Math.round(Math.min(maxX, Math.max(10, Number.isFinite(Number(x)) ? Number(x) : maxX))),
    y: Math.round(Math.min(maxY, Math.max(MIN_HUD_TOP, Number.isFinite(Number(y)) ? Number(y) : maxY))),
  };
}

export function computeSpectatePetPositions(agentIds, vw = 1280, vh = 800, savedMap = {}) {
  const ids = Array.isArray(agentIds) ? agentIds : [];
  const placed = [];
  const out = {};
  const step = ids.length > 1
    ? Math.min(178, Math.max(116, Math.floor(((Number(vw) || 1280) - 56 - UNIT_W) / Math.max(1, ids.length - 1))))
    : 178;
  ids.forEach((aid, idx) => {
    const saved = savedMap && typeof savedMap[aid] === 'object' ? savedMap[aid] : null;
    const defX = (Number(vw) || 1280) - UNIT_W - 28 - idx * step;
    const defY = (Number(vh) || 800) - UNIT_H - 26;
    let pt = clampSpectatePetPos(saved ? saved.x : defX, saved ? saved.y : defY, vw, vh);
    for (let guard = 0; guard < 4; guard += 1) {
      const hit = placed.find((p) => Math.hypot(p.x - pt.x, p.y - pt.y) < 72);
      if (!hit) break;
      const shift = pt.x >= 190 ? -172 : 172;
      pt = clampSpectatePetPos(pt.x + shift, pt.y, vw, vh);
    }
    placed.push(pt);
    out[aid] = pt;
  });
  return out;
}

export function resolveDungeonFighterPose(peer, isCur, isLeader, m) {
  if (m.campaignFinished) return Number(peer.return_pct || 0) >= 0 ? 'proud' : 'sit';
  if (m.control?.paused) return 'sit';
  const lbl = isCur
    ? (String(m.agentStatus?.label || '') + String(m.agentStatus?.icon || ''))
    : (String(peer.last_label || '') + String(peer.last_icon || ''));
  if (isCur && m.animating) return 'run';
  if (/买|卖|成交|出手|止盈/.test(lbl)) return 'happy';
  if (/止损|回撤|警告|异常|越界/.test(lbl)) return 'dizzy';
  if (/读|复盘|揭晓|研报|新闻|快讯/.test(lbl)) return 'read';
  if (/扫|搜|板块|龙头|行情/.test(lbl)) return 'search';
  if (!isCur && isLeader && Number(peer.return_pct || 0) > 0) return 'proud';
  return (!isCur && Number(peer.return_pct || 0) >= -1.5) ? 'search' : 'think';
}

export function normalizeSpectateFighters(m, uiOpts = {}) {
  const sess = m.simSession || {};
  const retVal = sess.return_pct ?? sess.pnl_pct;
  const expandedHoldAid = String(uiOpts.expandedHoldAgentId || '');
  const openUpwardSet = uiOpts.openUpwardSet instanceof Set ? uiOpts.openUpwardSet : null;
  const rawPeers = Array.isArray(m.peerReplays) && m.peerReplays.length
    ? m.peerReplays
    : [{
        agent_id: m.agentId || 'solo',
        name: m.agentName || 'AI',
        replay_uid: m.replayUid || '',
        theme_color: m.themeColor,
        chibi_skin: m.chibiSkin || '',
        day_index: sess.day_index || 1,
        sim_time: String(sess.as_of_time || '08:30').slice(0, 5),
        return_pct: retVal,
        equity: sess.equity,
        cash: sess.cash,
        positions: sess.positions || [],
      }];
  let bestAid = '', bestRet = -Infinity;
  for (const p of rawPeers) {
    const rv = Number(p.return_pct);
    if (Number.isFinite(rv) && rv > bestRet) { bestRet = rv; bestAid = p.agent_id; }
  }
  const multi = rawPeers.length >= 2;
  const usedSkins = new Set();
  const st = m.agentStatus || { icon: '📡', label: '等待推演…', thought: '' };
  const mainDay = Number(sess.day_index || 1);
  const mainHm = String(sess.as_of_time || '').slice(0, 5);
  const anyClockDesync = multi && rawPeers.some((p) => {
    const isCur = p.agent_id === m.agentId && (!p.replay_uid || !m.replayUid || p.replay_uid === m.replayUid);
    const pDay = isCur ? mainDay : Number(p.day_index || 1);
    const pHm = isCur ? (mainHm || String(p.sim_time || '').slice(0, 5)) : String(p.sim_time || '').slice(0, 5);
    return isClockDesynced(pDay, pHm, mainDay, mainHm);
  });

  return rawPeers.map((p, idx) => {
    const isCur = p.agent_id === m.agentId && (!p.replay_uid || !m.replayUid || p.replay_uid === m.replayUid);
    let skinId = resolveChibiSkinId('', p);
    if (multi && usedSkins.has(skinId)) skinId = resolveChibiSkinId('', p, idx);
    usedSkins.add(skinId);
    const isLeader = p.agent_id === bestAid && multi && Number(p.return_pct || 0) > 0;
    const pose = resolveDungeonFighterPose(p, isCur, isLeader, m);
    const size = isCur ? 68 : 60;
    const rv = isCur && retVal != null ? retVal : p.return_pct;
    const rCls = clsSign(rv, 'aa-up', 'aa-down');
    const pDay = isCur ? mainDay : Number(p.day_index || 1);
    const pHm = isCur ? (mainHm || String(p.sim_time || '').slice(0, 5)) : String(p.sim_time || '').slice(0, 5);
    const swAttrs = multi ? ` data-sp-switch-agent="${esc(p.agent_id)}" data-sp-switch-uid="${esc(p.replay_uid)}"` : '';
    const tip = multi
      ? `按住可自由拖拽摆放；点击秒切全景视角跟随「${p.name}」（${CHIBI_SKINS[skinId]?.label || skinId}）；按住 Alt 键可半透明穿透盯盘`
      : `按住可自由拖拽「${p.name}」（${CHIBI_SKINS[skinId]?.label || skinId}）至任意不挡图位置；按住 Alt 键可半透明穿透盯盘`;

    const petId = String(p.agent_id || `pet_${idx}`);
    const petStack = m.petBubbles && typeof m.petBubbles === 'object' ? m.petBubbles[petId] : null;
    let overheadHtml = '';
    if (Array.isArray(petStack) && petStack.length) {
      overheadHtml = buildOverheadStackHtml(petStack, { isPeer: !isCur });
    } else if (isCur) {
      const txt = st.thought ? `“${esc(String(st.thought).slice(0, 56))}”` : esc(String(st.label || '推演中').slice(0, 36));
      const kBtn = st.ts_code
        ? ` <button type="button" class="aa-sp-stk" data-sp-kline="${esc(st.ts_code)}" data-sp-kname="${esc(st.stock_name || st.ts_code)}">${esc(st.stock_name || st.ts_code)}</button>`
        : '';
      overheadHtml = `<div class="aa-sp-overhead">${esc(st.icon || '🔭')} ${txt}${kBtn}</div>`;
    } else {
      const rawTxt = p.last_thought || p.last_label || (isLeader ? '领跑推演中' : '同场推演中');
      const txt = p.last_thought ? `“${esc(String(rawTxt).slice(0, 46))}”` : esc(String(rawTxt).slice(0, 28));
      const kBtn = p.ts_code
        ? ` <button type="button" class="aa-sp-stk" data-sp-kline="${esc(p.ts_code)}" data-sp-kname="${esc(p.stock_name || p.ts_code)}">${esc(p.stock_name || p.ts_code)}</button>`
        : '';
      overheadHtml = `<div class="aa-sp-overhead is-peer">${esc(p.last_icon || '🔭')} ${txt}${kBtn}</div>`;
    }

    const clockStr = multi && pHm
      ? formatSpectateFighterClock(pDay, pHm, mainDay, mainHm, { forceDayPrefix: anyClockDesync })
      : '';
    const clockTag = clockStr
      ? `<span class="aa-sp-f-clk" title="第 ${pDay} 日 ${esc(pHm)}">${esc(clockStr)}</span>`
      : '';
    const leadBadge = isLeader ? '👑 ' : (isCur && multi ? '🎥 ' : '');
    const bodyHtml = `<button type="button" class="aa-sp-fighter${isCur ? ' is-on' : ''}${pose === 'run' ? ' is-running' : ''}"${swAttrs} title="${esc(tip)}">${renderChibiSpriteStack(skinId, pose, { size })}<span class="aa-sp-f-meta"><span class="aa-sp-f-name">${leadBadge}${esc(p.name)}</span><span class="aa-sp-f-ret ${rCls}">${rv != null ? pct(rv) : '待命'}</span>${clockTag}</span></button>`;

    const holdings = normalizeFighterHoldings(p, isCur, m);
    const holdExpanded = Boolean(holdings && expandedHoldAid === petId);
    const openUpward = openUpwardSet ? openUpwardSet.has(petId) : true;
    const holdingsHtml = buildFighterHoldingsPillHtml(petId, holdings, { expanded: holdExpanded, openUpward });

    return {
      agentId: petId,
      replayUid: String(p.replay_uid || ''),
      isCur,
      multi,
      holdExpanded,
      overheadHtml,
      bodyHtml,
      holdingsHtml,
    };
  });
}

export function renderSpectateFightersHtml(m, uiOpts = {}) {
  const list = normalizeSpectateFighters(m, uiOpts);
  return `<div class="aa-sp-fighters-stage">${list.map((f) => `<div class="aa-sp-pet-unit aa-sp-fighter-wrap${f.isCur ? ' is-cur' : ''}${f.holdExpanded ? ' is-hold-open' : ''}" data-sp-pet-id="${esc(f.agentId)}">${f.overheadHtml}${f.bodyHtml}${f.holdingsHtml ? `<div class="aa-sp-hold-slot">${f.holdingsHtml}</div>` : ''}</div>`).join('')}</div>`;
}

function findInAncestors(target, matchFn) {
  let cur = target;
  for (let guard = 0; cur && guard < 32; guard += 1) {
    if (matchFn(cur)) return cur;
    cur = cur.parentNode || null;
  }
  return null;
}

function closestHoldToggle(target) {
  if (target?.closest) {
    const hit = target.closest('[data-sp-hold-toggle]');
    if (hit) return hit;
  }
  return findInAncestors(target, (el) => Boolean(el?.getAttribute?.('data-sp-hold-toggle')));
}

function insideHoldArea(target) {
  if (target?.closest) {
    const hit = target.closest('[data-sp-hold-toggle],.aa-sp-hold-pop,.aa-sp-hold-slot');
    if (hit) return true;
  }
  return Boolean(findInAncestors(target, (el) => {
    const cls = String(el?.className || '');
    return Boolean(el?.getAttribute?.('data-sp-hold-toggle'))
      || cls.includes('aa-sp-hold-pop')
      || cls.includes('aa-sp-hold-slot');
  }));
}

export function createSpectateFightersController(opts = {}) {
  const win = opts.win !== undefined ? opts.win : (typeof window !== 'undefined' ? window : null);
  const doc = opts.doc !== undefined ? opts.doc : (typeof document !== 'undefined' ? document : null);
  const posStorage = opts.posStorage !== undefined ? opts.posStorage : (win?.localStorage || (typeof localStorage !== 'undefined' ? localStorage : null));
  const units = new Map();
  let rootEl = null;
  let drag = null;
  let lastModel = null;
  let stageActive = false;
  let expandedHoldAgentId = '';
  let altPeek = false;

  const getViewport = () => ({
    vw: Math.max(320, Number(win?.innerWidth) || 1280),
    vh: Math.max(240, Number(win?.innerHeight) || 800),
  });

  function setAltPeek(on) {
    const next = Boolean(on && stageActive);
    if (next === altPeek) return;
    altPeek = next;
    if (rootEl) rootEl.classList?.toggle?.('is-alt-peek', next);
    if (next) doc?.documentElement?.setAttribute?.('data-aa-pet-peek', '1');
    else doc?.documentElement?.removeAttribute?.('data-aa-pet-peek');
  }

  function closeHoldingsPop() {
    if (!expandedHoldAgentId) return;
    expandedHoldAgentId = '';
    if (stageActive && lastModel) render(lastModel, true);
  }

  function saveAllPositions() {
    const saved = readSpectatePetPositions(posStorage);
    for (const [aid, u] of units.entries()) saved[aid] = { x: u.x, y: u.y };
    writeSpectatePetPositions(posStorage, saved);
  }

  function finishDrag(ev, cancelled = false) {
    if (!drag) return;
    if (!cancelled && ev?.pointerId !== undefined && drag.pointerId !== undefined && ev.pointerId !== drag.pointerId) return;
    const cur = drag;
    drag = null;
    cur.entry.unitEl.classList?.remove?.('is-dragging');
    try { cur.entry.unitEl.releasePointerCapture?.(cur.pointerId); } catch {}
    if (cur.moved) {
      cur.entry.suppressNextClick = true;
      const t = setTimeout(() => { cur.entry.suppressNextClick = false; }, 120);
      t?.unref?.();
      saveAllPositions();
      opts.onMovePet?.(cur.entry.agentId);
    } else if (!cancelled && cur.entry.multi && cur.entry.replayUid) {
      opts.onSelectPet?.(cur.entry.agentId, cur.entry.replayUid);
    }
  }

  const onWinResize = () => {
    const { vw, vh } = getViewport();
    for (const u of units.values()) {
      const pt = clampSpectatePetPos(u.x, u.y, vw, vh);
      u.x = pt.x; u.y = pt.y;
      u.unitEl.style.left = `${pt.x}px`;
      u.unitEl.style.top = `${pt.y}px`;
    }
  };
  const onWinBlur = () => { setAltPeek(false); finishDrag(null, true); };
  const onWinPointerUp = (ev) => { if (drag) finishDrag(ev, false); };
  const onWinPointerCancel = (ev) => { if (drag) finishDrag(ev, true); };
  const onWinPointerMove = (ev) => { if (altPeek && ev?.altKey === false) setAltPeek(false); };
  const onDocKeyDown = (ev) => {
    if (!stageActive) return;
    if (ev?.key === 'Alt' || ev?.altKey) setAltPeek(true);
    if (ev?.key === 'Escape' && expandedHoldAgentId) closeHoldingsPop();
  };
  const onDocKeyUp = (ev) => {
    if (ev?.key === 'Alt' || ev?.altKey === false) setAltPeek(false);
  };
  const onDocVisibility = () => {
    if (doc?.visibilityState === 'hidden') setAltPeek(false);
  };
  const onDocCaptureClick = (ev) => {
    if (!expandedHoldAgentId) return;
    if (insideHoldArea(ev?.target)) return;
    closeHoldingsPop();
  };

  function ensureRoot() {
    if (rootEl || !doc?.createElement || !doc?.body) return rootEl;
    const existing = doc.getElementById?.(SPECTATE_FIGHTERS_ID);
    if (existing) existing.remove?.();
    rootEl = doc.createElement('div');
    rootEl.id = SPECTATE_FIGHTERS_ID;
    rootEl.className = 'aa-sp-fighters-layer';
    rootEl.setAttribute?.('data-un', '1');
    doc.body.appendChild(rootEl);
    win?.addEventListener?.('resize', onWinResize);
    win?.addEventListener?.('blur', onWinBlur);
    win?.addEventListener?.('pointerup', onWinPointerUp);
    win?.addEventListener?.('pointercancel', onWinPointerCancel);
    win?.addEventListener?.('pointermove', onWinPointerMove);
    doc?.addEventListener?.('keydown', onDocKeyDown);
    doc?.addEventListener?.('keyup', onDocKeyUp);
    doc?.addEventListener?.('visibilitychange', onDocVisibility);
    doc?.addEventListener?.('click', onDocCaptureClick, true);
    return rootEl;
  }

  function mountUnit(f, initPos) {
    const unitEl = doc.createElement('div');
    unitEl.className = `aa-sp-pet-unit aa-sp-fighter-wrap${f.isCur ? ' is-cur' : ''}`;
    unitEl.setAttribute?.('data-sp-pet-id', f.agentId);
    unitEl.style.left = `${initPos.x}px`;
    unitEl.style.top = `${initPos.y}px`;
    const overheadSlot = doc.createElement('div');
    overheadSlot.className = 'aa-sp-overhead-slot';
    const bodySlot = doc.createElement('div');
    bodySlot.className = 'aa-sp-body-slot';
    const holdingsSlot = doc.createElement('div');
    holdingsSlot.className = 'aa-sp-hold-slot';
    holdingsSlot.hidden = true;
    unitEl.appendChild(overheadSlot);
    unitEl.appendChild(bodySlot);
    unitEl.appendChild(holdingsSlot);

    const entry = {
      agentId: f.agentId, replayUid: f.replayUid, multi: f.multi,
      x: initPos.x, y: initPos.y, unitEl, overheadSlot, bodySlot, holdingsSlot,
      lastOverheadHtml: null, lastBodyHtml: null, lastHoldingsHtml: null, suppressNextClick: false,
    };

    unitEl.addEventListener?.('pointerdown', (ev) => {
      if ((ev.button !== undefined && ev.button !== 0) || ev.target?.closest?.('[data-sp-kline]') || insideHoldArea(ev.target)) return;
      ev.preventDefault?.();
      entry.suppressNextClick = false;
      drag = {
        pointerId: ev.pointerId, entry,
        startX: Number(ev.clientX) || 0, startY: Number(ev.clientY) || 0,
        origX: entry.x, origY: entry.y, moved: false,
      };
      try { unitEl.setPointerCapture?.(ev.pointerId); } catch {}
    });
    unitEl.addEventListener?.('pointermove', (ev) => {
      if (!drag || drag.entry !== entry) return;
      if (ev.pointerId !== undefined && drag.pointerId !== undefined && ev.pointerId !== drag.pointerId) return;
      if (ev.buttons !== undefined && (Number(ev.buttons) & 1) === 0) { finishDrag(ev, !drag.moved); return; }
      const dx = (Number(ev.clientX) || 0) - drag.startX;
      const dy = (Number(ev.clientY) || 0) - drag.startY;
      if (!drag.moved && Math.hypot(dx, dy) <= FIGHTER_DRAG_THRESHOLD_PX) return;
      if (!drag.moved) { drag.moved = true; unitEl.classList?.add?.('is-dragging'); }
      const { vw, vh } = getViewport();
      const pt = clampSpectatePetPos(drag.origX + dx, drag.origY + dy, vw, vh);
      entry.x = pt.x; entry.y = pt.y;
      unitEl.style.left = `${pt.x}px`;
      unitEl.style.top = `${pt.y}px`;
      opts.onMovePet?.(entry.agentId);
    });
    unitEl.addEventListener?.('pointerup', (ev) => finishDrag(ev, false));
    unitEl.addEventListener?.('pointercancel', (ev) => finishDrag(ev, true));
    unitEl.addEventListener?.('dragstart', (ev) => ev.preventDefault?.());
    unitEl.addEventListener?.('contextmenu', (ev) => {
      ev.preventDefault?.();
      ev.stopPropagation?.();
      opts.onContextPet?.(entry.agentId, entry.replayUid, entry.bodySlot);
    });
    unitEl.addEventListener?.('click', (ev) => {
      if (entry.suppressNextClick) {
        entry.suppressNextClick = false;
        ev.preventDefault?.();
        ev.stopPropagation?.();
        return;
      }
      const holdBtn = closestHoldToggle(ev.target);
      if (holdBtn) {
        ev.preventDefault?.();
        ev.stopPropagation?.();
        const aid = holdBtn.getAttribute?.('data-sp-hold-toggle') || entry.agentId;
        expandedHoldAgentId = expandedHoldAgentId === aid ? '' : aid;
        if (lastModel && stageActive) render(lastModel, true);
        return;
      }
      const kb = ev.target?.closest?.('[data-sp-kline]') || findInAncestors(ev.target, (el) => Boolean(el?.getAttribute?.('data-sp-kline')));
      if (kb) {
        ev.preventDefault?.();
        ev.stopPropagation?.();
        opts.onOpenKline?.(kb.getAttribute('data-sp-kline'), kb.getAttribute('data-sp-kname') || '');
        return;
      }
      if (insideHoldArea(ev.target)) {
        ev.stopPropagation?.();
        return;
      }
      if (!drag && ev.detail === 0 && entry.multi && entry.replayUid && ev.target?.closest?.('[data-sp-switch-agent]')) {
        opts.onSelectPet?.(entry.agentId, entry.replayUid);
      }
    });

    rootEl.appendChild(unitEl);
    units.set(f.agentId, entry);
    return entry;
  }

  function render(model, isActive) {
    stageActive = Boolean(isActive);
    lastModel = model || lastModel;
    if (!isActive) {
      setAltPeek(false);
      expandedHoldAgentId = '';
      finishDrag(null, true);
      if (rootEl) rootEl.hidden = true;
      return;
    }
    if (!ensureRoot()) return;
    rootEl.hidden = false;
    const { vw, vh } = getViewport();
    const saved = readSpectatePetPositions(posStorage);
    for (const [aid, u] of units.entries()) saved[aid] = { x: u.x, y: u.y };
    const preList = normalizeSpectateFighters(model);
    const posMap = computeSpectatePetPositions(preList.map((f) => f.agentId), vw, vh, saved);
    const openUpwardSet = new Set();
    for (const [aid, pt] of Object.entries(posMap)) {
      if (pt.y >= vh * 0.56) openUpwardSet.add(aid);
    }

    const list = normalizeSpectateFighters(model, { expandedHoldAgentId, openUpwardSet });
    const keep = new Set(list.map((f) => f.agentId));
    if (expandedHoldAgentId && !keep.has(expandedHoldAgentId)) expandedHoldAgentId = '';
    for (const [aid, u] of Array.from(units.entries())) {
      if (!keep.has(aid)) {
        if (drag?.entry === u) finishDrag(null, true);
        u.unitEl.remove?.();
        units.delete(aid);
      }
    }

    for (const f of list) {
      const entry = units.get(f.agentId) || mountUnit(f, posMap[f.agentId]);
      entry.replayUid = f.replayUid;
      entry.multi = f.multi;
      const draggingThis = drag?.entry === entry && drag.moved;
      entry.unitEl.className = `aa-sp-pet-unit aa-sp-fighter-wrap${f.isCur ? ' is-cur' : ''}${f.holdExpanded ? ' is-hold-open' : ''}${draggingThis ? ' is-dragging' : ''}`;
      if (f.overheadHtml !== entry.lastOverheadHtml) {
        entry.overheadSlot.innerHTML = f.overheadHtml;
        entry.lastOverheadHtml = f.overheadHtml;
      }
      if (f.bodyHtml !== entry.lastBodyHtml) {
        entry.bodySlot.innerHTML = f.bodyHtml;
        entry.lastBodyHtml = f.bodyHtml;
      }
      if (f.holdingsHtml !== entry.lastHoldingsHtml) {
        entry.holdingsSlot.innerHTML = f.holdingsHtml;
        entry.holdingsSlot.hidden = !f.holdingsHtml;
        entry.lastHoldingsHtml = f.holdingsHtml;
      }
    }
  }

  function dockAllToBottom(model) {
    const m = model || lastModel;
    const { vw, vh } = getViewport();
    const ids = m ? normalizeSpectateFighters(m).map((f) => f.agentId) : Array.from(units.keys());
    const freshPos = computeSpectatePetPositions(ids, vw, vh, {});
    const saved = readSpectatePetPositions(posStorage);
    for (const aid of ids) {
      const pt = freshPos[aid];
      if (!pt) continue;
      saved[aid] = { x: pt.x, y: pt.y };
      const u = units.get(aid);
      if (u) {
        u.x = pt.x; u.y = pt.y;
        u.unitEl.style.left = `${pt.x}px`;
        u.unitEl.style.top = `${pt.y}px`;
      }
    }
    writeSpectatePetPositions(posStorage, saved);
    expandedHoldAgentId = '';
    if (stageActive && m) render(m, true);
    opts.onMovePet?.('');
    return freshPos;
  }

  function destroy() {
    setAltPeek(false);
    expandedHoldAgentId = '';
    finishDrag(null, true);
    win?.removeEventListener?.('resize', onWinResize);
    win?.removeEventListener?.('blur', onWinBlur);
    win?.removeEventListener?.('pointerup', onWinPointerUp);
    win?.removeEventListener?.('pointercancel', onWinPointerCancel);
    win?.removeEventListener?.('pointermove', onWinPointerMove);
    doc?.removeEventListener?.('keydown', onDocKeyDown);
    doc?.removeEventListener?.('keyup', onDocKeyUp);
    doc?.removeEventListener?.('visibilitychange', onDocVisibility);
    doc?.removeEventListener?.('click', onDocCaptureClick, true);
    units.clear();
    rootEl?.remove?.();
    rootEl = null;
  }

  return {
    render,
    dockAllToBottom,
    closeHoldingsPop,
    setAltPeek,
    isAltPeek: () => altPeek,
    getExpandedHoldingsAgentId: () => expandedHoldAgentId,
    destroy,
    getElement: () => rootEl,
    getUnitPositions: () => Object.fromEntries(Array.from(units.entries()).map(([k, v]) => [k, { x: v.x, y: v.y }])),
  };
}
