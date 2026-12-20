// app/plugins/agent_arena/frontend/companion_physics.js · 无框 Q 版桌宠 2D 重力落点、看盘卡片窗台扫描、跳跃弧线、全视口跟手防锁死拖拽与偏好持久化
export const LS_COMPANION_KEY = 'v2.aa.companion.prefs';
export const DRAG_THRESHOLD_PX = 5;
export const EDGE_SNAP_PX = 24;
export const DOLL_W = 80;
export const DOLL_H = 80;
export const EAR_W = 28;
export const GRAVITY_PX_S2 = 1650;

const LEDGE_SELS = '#klineModal:not([hidden]) .klv2-dialog, #klineModal:not([hidden]) .klv2-box, #stage .card, #stage .pv-card, #stage .dash-card, #stage .aa-card, #stage section';

export function readCompanionPrefs(storage) {
  const st = storage !== undefined ? storage : (typeof localStorage !== 'undefined' ? localStorage : null);
  try { const obj = JSON.parse(st?.getItem?.(LS_COMPANION_KEY) || 'null'); return obj && typeof obj === 'object' ? obj : null; }
  catch { return null; }
}

export function writeCompanionPrefs(storage, prefs) {
  const st = storage !== undefined ? storage : (typeof localStorage !== 'undefined' ? localStorage : null);
  try { st?.setItem?.(LS_COMPANION_KEY, JSON.stringify(prefs || {})); } catch {}
}

export function normalizeCompanionCode(raw) {
  const s = String(raw || '').trim().toUpperCase();
  if (!s) return '';
  const m = /^(\d{6})(?:\.(SH|SZ|BJ))?$/.exec(s);
  if (!m) return '';
  if (m[2]) return `${m[1]}.${m[2]}`;
  if (m[1].startsWith('92') || m[1][0] === '4' || m[1][0] === '8') return `${m[1]}.BJ`;
  return (m[1][0] === '6' || m[1][0] === '5' || m[1][0] === '9') ? `${m[1]}.SH` : `${m[1]}.SZ`;
}

export function clampCompanionPosition(x, y, vw, vh, opts = {}) {
  const width = opts.sleepingEar ? EAR_W : DOLL_W;
  const safeVw = Math.max(320, Number(vw) || 1280), safeVh = Math.max(240, Number(vh) || 800);
  const minY = 44, maxY = Math.max(minY, safeVh - DOLL_H - 6);
  const clampedY = Math.round(Math.min(maxY, Math.max(minY, Number.isFinite(Number(y)) ? Number(y) : maxY)));
  const rawX = Number.isFinite(Number(x)) ? Number(x) : (safeVw - width - 36);
  let dockSide = String(opts.forceDock || '');
  if (opts.sleepingEar && !dockSide) dockSide = rawX < safeVw / 2 ? 'left' : 'right';
  if (dockSide === 'left' || (!opts.noSnap && rawX <= EDGE_SNAP_PX)) return { x: 0, y: clampedY, dockSide: 'left' };
  if (dockSide === 'right' || (!opts.noSnap && rawX >= safeVw - width - EDGE_SNAP_PX)) return { x: Math.max(0, safeVw - width), y: clampedY, dockSide: 'right' };
  return { x: Math.round(Math.min(Math.max(8, safeVw - width - 8), Math.max(8, rawX))), y: clampedY, dockSide: '' };
}

export function scanCardLedges(doc, vw = 1280, vh = 800) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (typeof d?.querySelectorAll !== 'function') return [];
  const out = [];
  for (const node of d.querySelectorAll(LEDGE_SELS)) {
    if (node.hidden || node.closest?.('[hidden]')) continue;
    const r = node.getBoundingClientRect?.();
    if (!r || r.width < 150 || r.height < 68 || r.top < 64 || r.top > vh - 52) continue;
    const left = Math.max(46, Math.round(r.left + 10));
    const right = Math.min(vw - DOLL_W - 10, Math.round(r.right - DOLL_W - 10));
    if (right < left) continue;
    const sitY = Math.round(r.top - DOLL_H + 12);
    const isKline = Boolean(node.closest?.('#klineModal'));
    out.push({ left, right, sitY, top: Math.round(r.top), priority: isKline ? 2 : 1 });
    if (out.length >= 14) break;
  }
  return out.sort((a, b) => (b.priority - a.priority) || (a.sitY - b.sitY));
}

export function detectActiveKlineStock(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  const modal = d?.getElementById?.('klineModal');
  if (!modal || modal.hidden || modal.style?.display === 'none') return null;
  const code = normalizeCompanionCode(modal.querySelector?.('[data-el="codeEl"]')?.textContent || '');
  if (!code || /\.TI$/i.test(code)) return null;
  const nameTxt = String(modal.querySelector?.('[data-el="nameEl"]')?.textContent || '').trim();
  return { code, name: nameTxt === '—' ? '' : nameTxt };
}

export function computeCursorGaze(cx, cy, model, allowTurn = true) {
  const headX = model.x + DOLL_W * 0.5, headY = model.y + 24;
  const dx = cx - headX, dy = cy - headY;
  let faceDir = model.faceDir || 1;
  if (allowTurn && Math.abs(dx) > 44) faceDir = dx >= 0 ? 1 : -1;
  const gazeX = Math.max(-1.1, Math.min(1.1, (dx * faceDir) / 140));
  const gazeY = Math.max(-0.85, Math.min(0.95, dy / 160));
  return { faceDir, gazeX, gazeY };
}

export function createCompanionPhysicsEngine(cfg) {
  const { model, getViewport, doc, reqFrame, cancelFrame, nowFn, onPositionSync, onLand, onStateChange } = cfg;
  const phys = { vx: 0, vy: 0, walkTargetX: null, walkMinX: 12, walkMaxX: 1200, ledges: [], ignoreLedgesUntilY: -9999 };
  let rafId = null, lastFrameTs = 0, destroyed = false;

  function stopMotion() {
    if (rafId !== null) { cancelFrame(rafId); rafId = null; }
    lastFrameTs = 0; phys.walkTargetX = null;
    if (model.locomotion === 'walk') model.locomotion = model.activeLedge ? 'sit' : 'stand';
  }

  function ensureLoop() {
    if (destroyed || rafId !== null || (!model.airborne && model.locomotion !== 'walk')) return;
    lastFrameTs = nowFn();
    rafId = reqFrame(onFrame);
  }

  function stepPhysics(dt) {
    const { vw, vh } = getViewport();
    const floorY = Math.max(44, vh - DOLL_H - 6);
    if (model.airborne) {
      const prevY = model.y;
      phys.vy += GRAVITY_PX_S2 * dt;
      phys.vx *= Math.pow(0.34, dt);
      model.x = Math.max(4, Math.min(vw - DOLL_W - 4, model.x + phys.vx * dt));
      model.y += phys.vy * dt;
      if (Math.abs(phys.vx) > 16) model.faceDir = phys.vx > 0 ? 1 : -1;

      if (phys.vy >= 0 && model.y >= phys.ignoreLedgesUntilY) {
        for (const lg of phys.ledges) {
          if (model.x >= lg.left - 14 && model.x <= lg.right + 14 && prevY <= lg.sitY + 16 && model.y >= lg.sitY) {
            model.x = Math.round(Math.max(lg.left, Math.min(lg.right, model.x)));
            model.y = lg.sitY; model.airborne = false; model.dockSide = '';
            model.activeLedge = lg; model.locomotion = 'sit'; phys.vx = phys.vy = 0;
            onLand(); return;
          }
        }
      }
      if (model.y >= floorY) {
        const snapped = clampCompanionPosition(model.x, floorY, vw, vh, { sleepingEar: false, noSnap: Math.abs(phys.vx) > 120 });
        model.x = snapped.x; model.y = floorY; model.dockSide = snapped.dockSide;
        model.airborne = false; model.activeLedge = null; model.locomotion = 'stand'; phys.vx = phys.vy = 0;
        onLand(); return;
      }
      onPositionSync(); return;
    }

    if (model.locomotion === 'walk' && phys.walkTargetX !== null) {
      const dx = phys.walkTargetX - model.x, step = 62 * dt;
      if (Math.abs(dx) <= step + 1) {
        model.x = Math.round(phys.walkTargetX);
        phys.walkTargetX = null;
        model.locomotion = model.activeLedge ? 'sit' : 'stand';
        onStateChange(true);
      } else {
        model.faceDir = dx >= 0 ? 1 : -1;
        model.x = Math.max(phys.walkMinX, Math.min(phys.walkMaxX, model.x + Math.sign(dx) * step));
        onPositionSync();
      }
    }
  }

  function onFrame(ts) {
    rafId = null;
    if (destroyed || (!model.airborne && model.locomotion !== 'walk')) return;
    const nowTs = Number(ts) > 0 ? Number(ts) : nowFn();
    const dt = Math.min(0.05, Math.max(0.008, (nowTs - (lastFrameTs || nowTs)) / 1000 || 0.016));
    lastFrameTs = nowTs;
    stepPhysics(dt);
    if (model.airborne || model.locomotion === 'walk') ensureLoop();
  }

  function startGravityDrop(vx = 0, vy = 0, ignoreUntilY = -9999) {
    const { vw, vh } = getViewport();
    phys.ledges = scanCardLedges(doc, vw, vh);
    phys.vx = vx; phys.vy = vy; phys.walkTargetX = null; phys.ignoreLedgesUntilY = ignoreUntilY;
    model.airborne = true; model.activeLedge = null; model.dockSide = ''; model.locomotion = 'air';
    onStateChange(false); ensureLoop();
  }

  function verifyActiveLedge() {
    if (!model.activeLedge || model.grabbed || model.airborne || model.sleepingEar) return;
    const { vw, vh } = getViewport();
    const ledges = scanCardLedges(doc, vw, vh);
    const match = ledges.find((l) => Math.abs(l.sitY - model.y) <= 16 && model.x >= l.left - 18 && model.x <= l.right + 18);
    if (match) { model.activeLedge = match; model.y = match.sitY; onPositionSync(); }
    else startGravityDrop(0, 0);
  }

  function hopToNearestLedge() {
    const { vw, vh } = getViewport();
    const ledges = scanCardLedges(doc, vw, vh);
    const candidates = ledges.filter((l) => !model.activeLedge || Math.abs(l.sitY - model.y) > 18);
    const target = candidates[0] || ledges[0] || null;
    if (!target) {
      const floorY = Math.max(44, vh - DOLL_H - 6);
      if (model.y >= floorY - 4) model.y = floorY - 8;
      startGravityDrop((model.x > vw * 0.5 ? -1 : 1) * 95, -320);
      return false;
    }
    const tx = Math.round(Math.max(target.left, Math.min(target.right, model.x + (Math.random() - 0.5) * 80)));
    const flightSec = 0.52;
    const vy = Math.max(-780, Math.min(-240, (target.sitY - model.y - 0.5 * GRAVITY_PX_S2 * flightSec * flightSec) / flightSec));
    const vx = Math.max(-540, Math.min(540, (tx - model.x) / flightSec));
    model.faceDir = tx >= model.x ? 1 : -1;
    startGravityDrop(vx, vy, target.sitY - 6);
    return true;
  }

  function startStroll(minX, maxX, targetX) {
    phys.walkMinX = minX; phys.walkMaxX = maxX;
    phys.walkTargetX = Math.round(Math.max(minX, Math.min(maxX, targetX)));
    model.locomotion = 'walk';
    onStateChange(false); ensureLoop();
  }

  function runMicroLifeTick() {
    verifyActiveLedge();
    const canAct = Boolean(model.snapshot?.seat) && !model.sleepingEar && !model.menuMode && !model.hasPinnedCard && !model.grabbed && !model.airborne && !model.feedFreeze && !model.dockSide && doc?.visibilityState !== 'hidden';
    if (!canAct || model.pose?.state === 'SLEEPING' || model.pose?.state === 'SESSION_LOST') return;
    const { vw } = getViewport(), r = Math.random();
    if (model.activeLedge) {
      const span = model.activeLedge.right - model.activeLedge.left;
      if (r < 0.55 && span >= 36) startStroll(model.activeLedge.left, model.activeLedge.right, model.activeLedge.left + Math.random() * span);
      else { model.locomotion = 'sit'; onStateChange(false); }
    } else if (r < 0.25 && hopToNearestLedge()) {
      return;
    } else {
      const minX = 32, maxX = Math.max(48, vw - DOLL_W - 32);
      startStroll(minX, maxX, model.x + (Math.random() < 0.5 ? -1 : 1) * (46 + Math.random() * 88));
    }
  }

  function destroy() { destroyed = true; stopMotion(); }

  return { stepPhysics, startGravityDrop, verifyActiveLedge, hopToNearestLedge, startStroll, runMicroLifeTick, stopMotion, destroy };
}

export function createCompanionPointerDrag(cfg) {
  const { model, getViewport, getCaptureNode, nowFn, physCtl, onStartDrag, onSyncPos, onEdgeLand, onTapDoll } = cfg;
  let drag = null;

  function onPointerDown(ev) {
    const dollBtn = ev.target?.closest?.('[data-cp-doll="1"]');
    if (!dollBtn || (ev.button !== undefined && ev.button !== 0)) return;
    ev.preventDefault?.();
    const cx = Number(ev.clientX) || 0, cy = Number(ev.clientY) || 0;
    // 在持久根容器 layerEl 上捕获指针（绝不在会被 innerHTML 替换的子按钮上捕获，彻底根治快拖脱手与松手锁死）
    const capTarget = (typeof getCaptureNode === 'function' ? getCaptureNode() : null) || dollBtn;
    drag = { pointerId: ev.pointerId, target: capTarget, dollEl: dollBtn, startTarget: ev.target, startX: cx, startY: cy, origX: model.x, origY: model.y, lastX: cx, lastY: cy, lastTs: nowFn(), vx: 0, vy: 0, moved: false };
    try { capTarget.setPointerCapture?.(ev.pointerId); } catch {}
  }

  function onPointerMove(ev) {
    if (!drag) return;
    if (ev && drag.lastEv === ev) return;
    if (ev) drag.lastEv = ev;
    if (ev.pointerId !== undefined && drag.pointerId !== undefined && ev.pointerId !== drag.pointerId) return;
    // 硬件按键位掩码自愈看门狗：若窗口外已松开左键（buttons 第 0 位为 0），立即自动收尾落地，永不锁死长按态
    if (ev.buttons !== undefined && (Number(ev.buttons) & 1) === 0) {
      finishPointer(ev, false);
      return;
    }
    const cx = Number(ev.clientX) || 0, cy = Number(ev.clientY) || 0;
    const dx = cx - drag.startX, dy = cy - drag.startY;
    if (!drag.moved && Math.hypot(dx, dy) <= DRAG_THRESHOLD_PX) return;
    const firstMove = !drag.moved;
    if (firstMove) { physCtl.stopMotion(); model.airborne = false; model.activeLedge = null; }
    drag.moved = true; model.grabbed = true; model.menuMode = ''; model.menuOpen = false; model.dockSide = '';
    const nowTs = nowFn(), dtMs = Math.max(4, nowTs - drag.lastTs), dtSec = dtMs / 1000;
    const instVx = Math.max(-900, Math.min(900, (cx - drag.lastX) / dtSec));
    const instVy = Math.max(-820, Math.min(820, (cy - drag.lastY) / dtSec));
    drag.vx = drag.vx * 0.35 + instVx * 0.65;
    drag.vy = drag.vy * 0.35 + instVy * 0.65;
    model.tiltDeg = Math.round(Math.max(-18, Math.min(18, ((cx - drag.lastX) / Math.max(8, dtMs)) * 14)));
    if (Math.abs(cx - drag.lastX) > 2) model.faceDir = cx >= drag.lastX ? 1 : -1;
    drag.lastX = cx; drag.lastY = cy; drag.lastTs = nowTs;
    const { vw, vh } = getViewport();
    const next = clampCompanionPosition(drag.origX + dx, drag.origY + dy, vw, vh, { sleepingEar: model.sleepingEar, noSnap: true });
    model.x = next.x; model.y = next.y;
    if (firstMove) onStartDrag(); else onSyncPos();
  }

  function finishPointer(ev, cancelled = false, forceRelease = false) {
    if (!drag) return;
    if (!forceRelease && ev?.pointerId !== undefined && drag.pointerId !== undefined && ev.pointerId !== drag.pointerId) return;
    const { moved: wasMoved, vx, vy, target, pointerId, startX, startY, startTarget, dollEl } = drag;
    drag = null; model.tiltDeg = 0;
    try { target?.releasePointerCapture?.(pointerId); } catch {}
    if (wasMoved || model.grabbed) {
      model.grabbed = false;
      const { vw, vh } = getViewport();
      if (model.sleepingEar) {
        const snapped = clampCompanionPosition(model.x, model.y, vw, vh, { sleepingEar: true });
        model.x = snapped.x; model.y = snapped.y; model.dockSide = snapped.dockSide;
        onEdgeLand(false); return;
      }
      const nearEdge = model.x <= EDGE_SNAP_PX || model.x >= vw - DOLL_W - EDGE_SNAP_PX;
      if (nearEdge && Math.hypot(vx, vy) < 260) {
        const snapped = clampCompanionPosition(model.x, model.y, vw, vh, { sleepingEar: false });
        model.x = snapped.x; model.y = snapped.y; model.dockSide = snapped.dockSide; model.locomotion = 'stand';
        onEdgeLand(true); return;
      }
      onEdgeLand('drop', vx * 0.45, Math.min(260, vy * 0.34));
      return;
    }
    if (!cancelled) onTapDoll({ clientX: startX, clientY: startY, target: startTarget, dollEl, ev });
  }

  return { onPointerDown, onPointerMove, finishPointer, isDragging: () => Boolean(drag) };
}
