// 面板 v2 壳 · 时光机与训练道场全局键盘热键状态机（纯 ESM，零副作用）
// 仅在 sim 插件启用时由 shell_sim.js 挂载；支持按优先级注册处理器（道场 > 时光机 HUD）。

export const SPACE_LONG_PRESS_MS = 280;
const EDITABLE_SEL = 'input, textarea, select, [contenteditable], [contenteditable="true"]';
const BLOCKING_MODAL_SELS = ['#s-panel', '#ctx-menu', '#klv2-search', '#klv2-dialog', '#klv2-ctxmenu', '.klv2-ctxmenu', '#klv2-popover', '.klv2-drag-bar', '.klv2-tpsl-card', '.sim-modal', '.un-box'];

function isVisibleNode(node) {
  if (!node || node.hidden === true) return false;
  if (node.style && node.style.display === 'none') return false;
  return !(typeof node.closest === 'function' && node.closest('[hidden]'));
}

function isEditableNode(node) {
  if (!node) return false;
  if (node.isContentEditable === true) return true;
  const tag = typeof node.tagName === 'string' ? node.tagName.toUpperCase() : '';
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return !!(typeof node.closest === 'function' && node.closest(EDITABLE_SEL));
}

function hasOpenBlockingModal(doc) {
  if (!doc) return false;
  for (let i = 0; i < BLOCKING_MODAL_SELS.length; i++) {
    const sel = BLOCKING_MODAL_SELS[i];
    if (typeof doc.querySelectorAll === 'function') {
      const list = doc.querySelectorAll(sel);
      for (let j = 0; j < list.length; j++) if (isVisibleNode(list[j])) return true;
    } else if (sel.charAt(0) === '#' && typeof doc.getElementById === 'function') {
      if (isVisibleNode(doc.getElementById(sel.slice(1)))) return true;
    } else if (typeof doc.querySelector === 'function') {
      if (isVisibleNode(doc.querySelector(sel))) return true;
    }
  }
  return false;
}

export function shouldBailOutHotkey(ev, { doc, win } = {}) {
  if (!ev || ev.defaultPrevented || ev.isComposing || ev.keyCode === 229) return true;
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return true;
  if (win && win.__v2Note && typeof win.__v2Note.isOn === 'function' && win.__v2Note.isOn()) return true;
  if (isEditableNode(ev.target) || (doc && isEditableNode(doc.activeElement))) return true;
  return hasOpenBlockingModal(doc);
}

const isSpaceEvent = (ev) => !!ev && (ev.code === 'Space' || ev.key === ' ' || ev.key === 'Spacebar');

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

  function pickActiveHandler() {
    for (let i = 0; i < entries.length; i++) {
      const h = entries[i].handler;
      if (h && (typeof h.isActive !== 'function' || h.isActive())) return h;
    }
    return null;
  }

  function clearArmTimer() { if (armTimer !== null) { clearTimer(armTimer); armTimer = null; } }

  function releaseTurbo() {
    clearArmTimer();
    const prevPhase = phase, h = activeHandler, prev = savedState;
    phase = 'IDLE'; activeHandler = null; savedState = null;
    if (prevPhase === 'TURBO' && h && typeof h.exitTurbo === 'function') h.exitTurbo(prev);
  }

  function onKeyDown(ev) {
    if (isSpaceEvent(ev)) {
      if (phase === 'SPACE_ARMED' || phase === 'TURBO') {
        if (typeof ev.preventDefault === 'function') ev.preventDefault();
        return;
      }
      if (ev.shiftKey || shouldBailOutHotkey(ev, { doc, win })) return;
      const h = pickActiveHandler();
      if (!h) return;
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      if (ev.repeat) return;
      phase = 'SPACE_ARMED'; activeHandler = h; savedState = null;
      armTimer = setTimer(() => {
        armTimer = null;
        if (phase !== 'SPACE_ARMED' || activeHandler !== h) return;
        if (typeof h.isActive === 'function' && !h.isActive()) { phase = 'IDLE'; activeHandler = null; return; }
        const snap = typeof h.getState === 'function' ? h.getState() : null;
        savedState = (snap && typeof snap === 'object') ? Object.assign({}, snap) : { playing: false, speed: 1 };
        phase = 'TURBO';
        if (typeof h.enterTurbo === 'function') h.enterTurbo(savedState);
      }, longPressMs);
      return;
    }
    if (ev && ev.key === 'ArrowRight') {
      if (phase === 'TURBO' || shouldBailOutHotkey(ev, { doc, win })) return;
      const h = pickActiveHandler();
      if (!h) return;
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      if (ev.shiftKey) {
        if (typeof h.fastStep === 'function') h.fastStep();
        else if (typeof h.step === 'function') h.step({ fast: true, multiplier: 10 });
      } else if (typeof h.step === 'function') {
        h.step({ fast: false, multiplier: 1 });
      }
    }
  }

  function onKeyUp(ev) {
    if (!isSpaceEvent(ev)) return;
    if (phase === 'SPACE_ARMED') {
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      clearArmTimer();
      const h = activeHandler;
      phase = 'IDLE'; activeHandler = null; savedState = null;
      if (h && (typeof h.isActive !== 'function' || h.isActive()) && typeof h.togglePlay === 'function') h.togglePlay();
    } else if (phase === 'TURBO') {
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      releaseTurbo();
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
    if (doc && typeof doc[fn] === 'function') {
      doc[fn]('keydown', onKeyDown); doc[fn]('keyup', onKeyUp); doc[fn]('visibilitychange', onVisibilityChange);
    } else if (win && typeof win[fn] === 'function') {
      win[fn]('keydown', onKeyDown); win[fn]('keyup', onKeyUp);
    }
    if (win && typeof win[fn] === 'function') win[fn]('blur', onBlur);
  }

  function attach() { if (!attached) { attached = true; bind(true); } }
  function detach() { if (attached) { attached = false; releaseTurbo(); bind(false); } }
  if (autoAttach) attach();

  return { registerHandler, unregisterHandler, attach, detach, destroy: detach, reset: releaseTurbo, getPhase: () => phase, isAttached: () => attached };
}
