// 面板 v2 壳 · 时光机与训练道场全局键盘热键状态机（纯 ESM，零副作用）

export const SPACE_LONG_PRESS_MS = 280;
const EDITABLE_SEL = 'input, textarea, select, [contenteditable], [contenteditable="true"]';
const BLOCKING_MODAL_SELS = ['#s-panel', '#ctx-menu', '#klv2-search', '#klv2-dialog', '#klv2-ctxmenu', '.klv2-ctxmenu', '#klv2-popover', '.klv2-drag-bar', '.klv2-tpsl-card', '.sim-modal', '.un-box'];

const isVisibleNode = (n) => !!n && n.hidden !== true && n.style?.display !== 'none' && !n.closest?.('[hidden]');
const isSpaceEvent = (ev) => !!ev && (ev.code === 'Space' || ev.key === ' ' || ev.key === 'Spacebar');

function isEditableNode(node) {
  if (!node) return false;
  if (node.isContentEditable === true) return true;
  const tag = typeof node.tagName === 'string' ? node.tagName.toUpperCase() : '';
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!node.closest?.(EDITABLE_SEL);
}

function hasOpenBlockingModal(doc) {
  if (!doc) return false;
  for (const sel of BLOCKING_MODAL_SELS) {
    if (typeof doc.querySelectorAll === 'function') {
      for (const n of doc.querySelectorAll(sel)) if (isVisibleNode(n)) return true;
    } else if (sel[0] === '#' && typeof doc.getElementById === 'function') {
      if (isVisibleNode(doc.getElementById(sel.slice(1)))) return true;
    } else if (typeof doc.querySelector === 'function') {
      if (isVisibleNode(doc.querySelector(sel))) return true;
    }
  }
  return false;
}

export function shouldBailOutHotkey(ev, { doc, win } = {}) {
  if (!ev || ev.defaultPrevented || ev.isComposing || ev.keyCode === 229 || ev.ctrlKey || ev.metaKey || ev.altKey) return true;
  if (win?.__v2Note?.isOn?.()) return true;
  if (isEditableNode(ev.target) || (doc && isEditableNode(doc.activeElement))) return true;
  return hasOpenBlockingModal(doc);
}

export function createSimHotkeyController({
  win = (typeof window !== 'undefined' ? window : null),
  doc = (typeof document !== 'undefined' ? document : null),
  longPressMs = SPACE_LONG_PRESS_MS,
  setTimer = setTimeout,
  clearTimer = clearTimeout,
  autoAttach = true,
} = {}) {
  const entries = [];
  let seq = 0, attached = false, phase = 'IDLE', armTimer = null, activeHandler = null, savedState = null;

  const pickActiveHandler = () => entries.find((e) => e.handler && (typeof e.handler.isActive !== 'function' || e.handler.isActive()))?.handler || null;
  const clearArmTimer = () => { if (armTimer !== null) { clearTimer(armTimer); armTimer = null; } };

  function releaseTurbo() {
    clearArmTimer();
    const prevPhase = phase, h = activeHandler, prev = savedState;
    phase = 'IDLE'; activeHandler = savedState = null;
    if (prevPhase === 'TURBO') h?.exitTurbo?.(prev);
  }

  function onKeyDown(ev) {
    if (isSpaceEvent(ev)) {
      if (phase === 'SPACE_ARMED' || phase === 'TURBO') { ev.preventDefault?.(); return; }
      if (ev.shiftKey || shouldBailOutHotkey(ev, { doc, win })) return;
      const h = pickActiveHandler();
      if (!h) return;
      ev.preventDefault?.();
      if (ev.repeat) return;
      phase = 'SPACE_ARMED'; activeHandler = h; savedState = null;
      armTimer = setTimer(() => {
        armTimer = null;
        if (phase !== 'SPACE_ARMED' || activeHandler !== h) return;
        if (typeof h.isActive === 'function' && !h.isActive()) { phase = 'IDLE'; activeHandler = null; return; }
        const snap = h.getState?.();
        savedState = (snap && typeof snap === 'object') ? { ...snap } : { playing: false, speed: 1 };
        phase = 'TURBO';
        h.enterTurbo?.(savedState);
      }, longPressMs);
      return;
    }
    if (ev?.key === 'ArrowRight') {
      if (phase === 'TURBO' || shouldBailOutHotkey(ev, { doc, win })) return;
      const h = pickActiveHandler();
      if (!h) return;
      ev.preventDefault?.();
      if (ev.shiftKey) (h.fastStep ? h.fastStep() : h.step?.({ fast: true, multiplier: 10 }));
      else h.step?.({ fast: false, multiplier: 1 });
    }
  }

  function onKeyUp(ev) {
    if (!isSpaceEvent(ev)) return;
    if (phase === 'SPACE_ARMED') {
      ev.preventDefault?.(); clearArmTimer();
      const h = activeHandler;
      phase = 'IDLE'; activeHandler = savedState = null;
      if (h && (typeof h.isActive !== 'function' || h.isActive())) h.togglePlay?.();
    } else if (phase === 'TURBO') {
      ev.preventDefault?.(); releaseTurbo();
    }
  }

  const onBlur = () => releaseTurbo();
  const onVisibilityChange = () => { if (!doc || doc.hidden === true || doc.visibilityState !== 'visible') releaseTurbo(); };

  function unregisterHandler(handler) {
    if (activeHandler === handler) releaseTurbo();
    for (let i = entries.length - 1; i >= 0; i--) if (entries[i].handler === handler) entries.splice(i, 1);
  }

  function registerHandler(priority, handler) {
    if (!handler || typeof handler !== 'object') return () => {};
    entries.push({ priority: Number.isFinite(Number(priority)) ? Number(priority) : 0, order: ++seq, handler });
    entries.sort((a, b) => (b.priority - a.priority) || (b.order - a.order));
    return () => unregisterHandler(handler);
  }

  function bind(on) {
    const fn = on ? 'addEventListener' : 'removeEventListener';
    if (typeof doc?.[fn] === 'function') { doc[fn]('keydown', onKeyDown); doc[fn]('keyup', onKeyUp); doc[fn]('visibilitychange', onVisibilityChange); }
    else if (typeof win?.[fn] === 'function') { win[fn]('keydown', onKeyDown); win[fn]('keyup', onKeyUp); }
    if (typeof win?.[fn] === 'function') win[fn]('blur', onBlur);
  }

  const attach = () => { if (!attached) { attached = true; bind(true); } };
  const detach = () => { if (attached) { attached = false; releaseTurbo(); bind(false); } };
  if (autoAttach) attach();

  return { registerHandler, unregisterHandler, attach, detach, destroy: detach, reset: releaseTurbo, getPhase: () => phase, isAttached: () => attached };
}
