// 壳层 Google Pixel 点阵与 Antigravity 磁力粒子动效引擎（纯 token，零硬编码色值）
import { sampleStageAnchors, isForegroundActive, readCruiseIdle, emitCruiseRecord, bindInteractExit } from './shell_fx_stage.js';

const FX_LEVELS = new Set(['off', 'light', 'mid', 'vivid']);
const CLICK_BURST_SEL = 'button, a, tr, [role="button"], [role="tab"], [role="radio"], .card, .pv-card, .dash-card, .kpi, .gate-lamp, .rail-btn, .seg button, .btn, .pv-btn, .pv-tab, .ctx-item, .sp-i, .np-act, .np-chip, [data-act], [data-code], [data-open-card]';
const HOVER_CARD_SEL = '.card, .pv-card, .dash-card, .kpi, .gate-lamp, [class*="-card"], [class*="_card"]';
const ENTER_BLOCK_SEL = '.card, .pv-card, [class*="-card"], section';
const SUPPRESS_CURSOR_SEL = 'input, textarea, select, [contenteditable="true"], iframe';

export const normalizeFx = (raw) => { const k = String(raw || '').trim().toLowerCase(); return FX_LEVELS.has(k) ? k : 'mid'; };
const prefersReduced = () => { try { return !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches; } catch (_) { return false; } };
const readToken = (cs, name, fb) => (cs ? String(cs.getPropertyValue(name) || '').trim() : '') || fb || 'currentColor';
const makeLayer = (tag, id, cls) => {
  const n = document.createElement(tag);
  n.id = id; n.className = cls; n.setAttribute('data-un', '1'); n.setAttribute('aria-hidden', 'true');
  return n;
};

export function createShellFx({ el, state }) {
  const mainEl = el?.main || document.getElementById('main'), stageEl = el?.stage || document.getElementById('stage');
  let fx = normalizeFx(state?.fx), width = 0, height = 0, bw = 0, bh = 0, dpr = 1, rafId = 0, destroyed = false;
  let lastFrameMs = 0, lastDrawMs = 0, lastSparkMs = 0, pulseTimer = 0, hoveredCard = null;
  let warpUntilMs = 0, perfScale = 1, slowFrames = 0, smoothFrames = 0;
  let motes = [], sparks = [], bursts = [], waves = [], palette = null, packDriver = null, driverErrCount = 0, onDriverError = null;
  const pointer = { inside: false, x: -9999, y: -9999, sx: -9999, sy: -9999, lastMs: 0, vx: -9999, vy: -9999, vInside: false, interactive: false, onChart: false, suppress: false, vMoveMs: 0 };

  const syncCometClass = (on) => document.documentElement?.classList.toggle('is-comet-cursor', !!on);
  const notifyInteract = (reason) => packDriver?.onInteract?.(reason);
  const effectiveFx = () => (prefersReduced() ? 'off' : fx);
  const particlesActive = () => { const m = effectiveFx(); return m === 'mid' || m === 'vivid'; };

  const bgCanvas = mainEl ? makeLayer('canvas', 'fx-bg', 'fx-canvas fx-bg') : null;
  const bgCtx = bgCanvas?.getContext('2d', { alpha: true }) || null;
  const burstCanvas = mainEl ? makeLayer('canvas', 'fx-burst', 'fx-canvas fx-burst') : null;
  const burstCtx = burstCanvas?.getContext('2d', { alpha: true }) || null;
  const pulseEl = mainEl ? makeLayer('div', 'main-pulse', 'main-pulse') : null;
  if (mainEl) { mainEl.insertBefore(bgCanvas, mainEl.firstChild); mainEl.append(pulseEl); (document.body || mainEl).append(burstCanvas); }

  function readPalette() {
    const root = document.documentElement, cs = getComputedStyle(root), rt = (n, f) => readToken(cs, n, f);
    const baseAttr = String(root.getAttribute('data-theme-base') || '').toLowerCase();
    const isLight = baseAttr ? (baseAttr === 'light') : (String(root.getAttribute('data-theme') || 'dark').toLowerCase() !== 'dark');
    const bg = rt('--bg'), card = rt('--card', bg), fg = rt('--fg'), accent = rt('--accent'), cyan = rt('--cyan-300', accent);
    const warn = rt('--warn-solid', accent), down = rt('--down-solid', accent), up = rt('--up-solid', accent), dim = rt('--dim', accent);
    palette = { isLight, bg, card, fg, accent, dim, up, down, warn, cyan, vividColors: [accent, cyan, down, warn, up], midColors: [accent, cyan, dim] };
  }
  const seedMotes = () => {
    const count = effectiveFx() === 'vivid' ? 28 : 14, w = Math.max(width, 320), h = Math.max(height, 240);
    motes = Array.from({ length: count }, (_, i) => ({ x: Math.random() * w, y: Math.random() * h, vx: 4 + Math.random() * 8, vy: -(6 + Math.random() * 8), size: 2 + Math.random() * 1.5, phase: Math.random() * Math.PI * 2, speed: 0.9 + Math.random() * 1.3, cross: i % 5 === 0, cIdx: i }));
  };
  function resizeCanvases() {
    if (!mainEl || !bgCanvas || !burstCanvas) return;
    const r = mainEl.getBoundingClientRect();
    width = Math.max(0, Math.round(r.width)); height = Math.max(0, Math.round(r.height));
    bw = Math.max(width, Math.round(window.innerWidth || width)); bh = Math.max(height, Math.round(window.innerHeight || height));
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    for (const [cv, w, h] of [[bgCanvas, width, height], [burstCanvas, bw, bh]]) { const pw = Math.max(1, Math.round(w * dpr)), ph = Math.max(1, Math.round(h * dpr)); if (cv.width !== pw || cv.height !== ph) { cv.width = pw; cv.height = ph; } }
    packDriver?.resize?.(width, height, dpr); if (particlesActive()) seedMotes();
  }
  const clearHoverCard = () => { if (!hoveredCard) return; hoveredCard.classList.remove('is-hover-fx'); ['--fx-mx', '--fx-my', '--fx-spot-pct'].forEach((p) => hoveredCard.style.removeProperty(p)); hoveredCard = null; };
  const clearCanvases = () => { bgCtx?.clearRect(0, 0, bgCanvas.width, bgCanvas.height); burstCtx?.clearRect(0, 0, burstCanvas.width, burstCanvas.height); };

  function drawBgLattice(t, isVivid) {
    if (!bgCtx || width <= 0 || height <= 0) return;
    bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0); bgCtx.clearRect(0, 0, width, height);
    const pitch = isVivid ? 22 : 26, baseSize = isVivid ? 2.0 : 1.6, maxSize = isVivid ? 4.5 : 3.6;
    const radius = isVivid ? 175 : 130, radius2 = radius * radius, pushMax = isVivid ? 14 : 9;
    const inv2Sig2 = 1 / (2 * (radius * 0.42) ** 2), baseAlpha = palette.isLight ? (isVivid ? 0.16 : 0.11) : (isVivid ? 0.19 : 0.13);
    const ptrOn = pointer.inside && pointer.sx > -500, ox = Math.floor((width % pitch) * 0.5) + pitch * 0.5, oy = Math.floor((height % pitch) * 0.5) + pitch * 0.5;
    for (let r = 0, rows = Math.ceil(height / pitch); r < rows; r++) {
      const y0 = oy + r * pitch; if (y0 > height) break;
      for (let c = 0, cols = Math.ceil(width / pitch); c < cols; c++) {
        const x0 = ox + c * pitch; if (x0 > width) break;
        const wave = 0.5 + 0.5 * Math.sin(c * 0.24 + r * 0.16 - t * 0.85);
        let px = x0, py = y0, size = baseSize + wave * 0.55, alpha = baseAlpha + wave * (isVivid ? 0.09 : 0.05), color = palette.dim;
        if (ptrOn) {
          const dx = x0 - pointer.sx, dy = y0 - pointer.sy, d2 = dx * dx + dy * dy;
          if (d2 < radius2) {
            const g = Math.exp(-d2 * inv2Sig2), d = Math.sqrt(d2) || 1;
            px += (dx / d) * g * pushMax; py += (dy / d) * g * pushMax;
            size = baseSize + g * (maxSize - baseSize); alpha = Math.min(0.85, alpha + g * (isVivid ? 0.58 : 0.44));
            if (g > 0.14) color = isVivid ? palette.vividColors[Math.floor(((Math.atan2(dy, dx) + Math.PI) / (Math.PI * 2)) * palette.vividColors.length) % palette.vividColors.length] : palette.accent;
          }
        }
        for (let w = 0; w < waves.length; w++) {
          const wv = waves[w], wdx = x0 - wv.x, wdy = y0 - wv.y, wd = Math.sqrt(wdx * wdx + wdy * wdy) || 1, band = Math.abs(wd - wv.r);
          if (band < 28) { const k = (1 - band / 28) * wv.life; px += (wdx / wd) * k * 8; py += (wdy / wd) * k * 8; size += k * 1.4; alpha = Math.min(0.9, alpha + k * 0.45); color = palette.accent; }
        }
        bgCtx.globalAlpha = alpha; bgCtx.fillStyle = color; bgCtx.fillRect(Math.round(px - size * 0.5), Math.round(py - size * 0.5), size, size);
      }
    }
    bgCtx.globalAlpha = 1;
  }

  function drawBurstLayer(dt, t, isVivid) {
    if (!burstCtx || width <= 0 || height <= 0) return;
    const mainR = mainEl ? mainEl.getBoundingClientRect() : { left: 0, top: 0 };
    burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0); burstCtx.clearRect(0, 0, bw || width, bh || height);
    const ptrOn = pointer.inside && pointer.sx > -500, moteColors = isVivid ? palette.vividColors : palette.midColors, lightMul = palette.isLight ? 0.85 : 1;
    for (let i = 0; i < motes.length; i++) {
      const m = motes[i]; m.x += m.vx * dt; m.y += m.vy * dt;
      if (ptrOn) {
        const dx = m.x - pointer.sx, dy = m.y - pointer.sy, d2 = dx * dx + dy * dy;
        if (d2 < 9025 && d2 > 1) { const d = Math.sqrt(d2), f = (1 - d / 95) * 48 * dt; m.x += (dx / d) * f; m.y += (dy / d) * f; }
      }
      if (m.x > width + 8) m.x = -8; else if (m.x < -8) m.x = width + 8;
      if (m.y < -8) m.y = height + 8; else if (m.y > height + 8) m.y = -8;
      burstCtx.globalAlpha = ((isVivid ? 0.20 : 0.14) + (0.5 + 0.5 * Math.sin(t * m.speed + m.phase)) * (isVivid ? 0.26 : 0.20)) * lightMul;
      burstCtx.fillStyle = moteColors[m.cIdx % moteColors.length];
      const sx = Math.round(mainR.left + m.x), sy = Math.round(mainR.top + m.y);
      if (isVivid && m.cross) { burstCtx.fillRect(sx - 2, sy, 5, 1.5); burstCtx.fillRect(sx, sy - 2, 1.5, 5); }
      else burstCtx.fillRect(sx, sy, m.size, m.size);
    }
    for (let i = sparks.length - 1; i >= 0; i--) {
      const sp = sparks[i]; sp.age += dt; if (sp.age >= sp.ttl) { sparks.splice(i, 1); continue; }
      sp.x += sp.vx * dt; sp.y += sp.vy * dt;
      const life = 1 - sp.age / sp.ttl, sz = sp.size * (0.5 + 0.5 * life);
      burstCtx.globalAlpha = life * (isVivid ? 0.72 : 0.55) * lightMul; burstCtx.fillStyle = sp.color;
      burstCtx.fillRect(Math.round(mainR.left + sp.x), Math.round(mainR.top + sp.y), sz, sz);
    }
    const drag = Math.pow(0.90, dt * 60);
    for (let i = bursts.length - 1; i >= 0; i--) {
      const b = bursts[i]; b.age += dt; if (b.age >= b.ttl) { bursts.splice(i, 1); continue; }
      b.vx *= drag; b.vy = b.vy * drag + 45 * dt; b.x += b.vx * dt; b.y += b.vy * dt;
      const life = 1 - b.age / b.ttl, sz = Math.max(1.2, b.size * (0.45 + 0.55 * life));
      burstCtx.globalAlpha = life * (isVivid ? 0.92 : 0.82); burstCtx.fillStyle = b.color;
      burstCtx.fillRect(Math.round(b.x - sz * 0.5), Math.round(b.y - sz * 0.5), sz, sz);
    }
    burstCtx.globalAlpha = 1;
  }

  function stepFrame(nowMs) {
    if (destroyed) return;
    if (!particlesActive() || document.visibilityState !== 'visible') { rafId = 0; return; }
    const isVivid = effectiveFx() === 'vivid';
    const busy = isVivid || pointer.inside || (nowMs - pointer.vMoveMs) < 350 || bursts.length > 0 || waves.length > 0 || sparks.length > 0 || nowMs < warpUntilMs || !!packDriver?.isCruising?.();
    if (!busy && lastDrawMs && (nowMs - lastDrawMs) < 32) { rafId = requestAnimationFrame(stepFrame); return; }
    if (!lastFrameMs) lastFrameMs = nowMs;
    const rawDelta = nowMs - lastFrameMs, dt = Math.min(0.05, Math.max(0.004, rawDelta / 1000));
    lastFrameMs = lastDrawMs = nowMs;
    if (busy) {
      if (rawDelta > 28) { slowFrames += 1; smoothFrames = 0; if (slowFrames >= 12 && perfScale > 0.5) perfScale = 0.5; }
      else if (rawDelta < 20) { slowFrames = 0; smoothFrames += 1; if (smoothFrames >= 120 && perfScale < 1) perfScale = 1; }
    }
    if (pointer.inside) {
      const k = 1 - Math.exp(-18 * dt);
      if (pointer.sx < -500) { pointer.sx = pointer.x; pointer.sy = pointer.y; } else { pointer.sx += (pointer.x - pointer.sx) * k; pointer.sy += (pointer.y - pointer.sy) * k; }
    }
    for (let i = waves.length - 1; i >= 0; i--) {
      const wv = waves[i]; wv.age += dt; if (wv.age >= wv.ttl) { waves.splice(i, 1); continue; }
      const p = wv.age / wv.ttl; wv.r = p * 240; wv.life = 1 - p;
    }
    const t = nowMs * 0.001;
    if (packDriver?.render) {
      try { packDriver.render({ bgCtx, burstCtx, width, height, bw, bh, dpr, dt, t, isVivid, pointer, palette, perfScale, foreground: isForegroundActive(), idleSec: readCruiseIdle(state) }); driverErrCount = 0; }
      catch (err) { if (++driverErrCount >= 3) { const cb = onDriverError; setPackDriver(null); cb?.(err?.message || 'render error'); } }
    } else { drawBgLattice(t, isVivid); drawBurstLayer(dt, t, isVivid); }
    rafId = requestAnimationFrame(stepFrame);
  }

  function startLoop() {
    if (destroyed || rafId || !particlesActive() || document.visibilityState !== 'visible') return;
    if (!palette) readPalette(); if (!motes.length && width > 0) seedMotes();
    lastFrameMs = 0; rafId = requestAnimationFrame(stepFrame);
  }
  const stopLoop = () => { if (rafId) { cancelAnimationFrame(rafId); rafId = 0; } lastFrameMs = 0; };

  function burstAt(clientX, clientY) {
    if (!mainEl || !particlesActive() || document.visibilityState !== 'visible') return;
    if (!palette) readPalette();
    const isVivid = effectiveFx() === 'vivid';
    if (packDriver?.onClick) { warpUntilMs = performance.now() + 650; try { packDriver.onClick({ x: clientX, y: clientY, isVivid, palette, perfScale }); } catch (_) {} startLoop(); return; }
    const r = mainEl.getBoundingClientRect(), lx = clientX - r.left, ly = clientY - r.top, count = isVivid ? 12 : 7, colors = isVivid ? palette.vividColors : [palette.accent, palette.midColors[1]];
    for (let i = 0; i < count; i++) {
      const ang = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.45, spd = 65 + Math.random() * (isVivid ? 115 : 85);
      bursts.push({ x: clientX, y: clientY, vx: Math.cos(ang) * spd, vy: Math.sin(ang) * spd - 14, size: isVivid ? (3 + Math.random() * 1.4) : (2.4 + Math.random() * 1.2), age: 0, ttl: 0.28 + Math.random() * 0.10, color: colors[i % colors.length] });
    }
    if (lx >= -32 && ly >= -32 && lx <= r.width + 32 && ly <= r.height + 32) { if (waves.length >= 4) waves.shift(); waves.push({ x: lx, y: ly, r: 0, age: 0, ttl: 0.48, life: 1 }); }
    startLoop();
  }
  const burstEl = (node) => { if (!node?.getBoundingClientRect) return; const r = node.getBoundingClientRect(); burstAt(r.left + r.width * 0.5, r.top + r.height * 0.5); };

  function onMainPointerMove(e) {
    if (!mainEl || !particlesActive()) return;
    const r = mainEl.getBoundingClientRect(), nx = e.clientX - r.left, ny = e.clientY - r.top, now = performance.now();
    if (pointer.lastMs > 0) {
      const speed = Math.hypot(nx - pointer.x, ny - pointer.y) / Math.max(0.004, (now - pointer.lastMs) / 1000), isVivid = effectiveFx() === 'vivid';
      if (speed > 220 && now - lastSparkMs >= (isVivid ? 28 : 48) && sparks.length < 24) {
        lastSparkMs = now; const colors = isVivid ? palette.vividColors : palette.midColors;
        sparks.push({ x: nx + (Math.random() - 0.5) * 6, y: ny + (Math.random() - 0.5) * 6, vx: (Math.random() - 0.5) * 26, vy: -10 - Math.random() * 18, size: 2, age: 0, ttl: 0.30, color: colors[sparks.length % colors.length] });
      }
    }
    pointer.x = nx; pointer.y = ny; pointer.lastMs = now; pointer.inside = true; startLoop();
  }
  function onDocPointerMove(e) {
    const t = e.target;
    Object.assign(pointer, { vx: e.clientX, vy: e.clientY, vInside: true, vMoveMs: performance.now(), suppress: !!t?.closest?.(SUPPRESS_CURSOR_SEL) });
    pointer.onChart = !pointer.suppress && !!t?.closest?.('canvas');
    pointer.interactive = !pointer.suppress && !pointer.onChart && !!t?.closest?.(CLICK_BURST_SEL);
    syncCometClass(particlesActive() && !pointer.suppress && !!packDriver && document.documentElement.getAttribute('data-cursor-fx') === 'comet');
    if (particlesActive()) startLoop();
  }
  const onDocPointerLeave = () => { pointer.vInside = pointer.interactive = pointer.onChart = false; syncCometClass(false); };
  const onWindowBlur = () => { onDocPointerLeave(); notifyInteract('blur'); };
  function onStagePointerMove(e) {
    if (!particlesActive()) { clearHoverCard(); return; }
    const card = e.target?.closest?.(HOVER_CARD_SEL) || null;
    if (!card || (stageEl && !stageEl.contains(card))) { clearHoverCard(); return; }
    if (hoveredCard && hoveredCard !== card) clearHoverCard();
    hoveredCard = card;
    if (!card.classList.contains('is-error')) {
      const r = card.getBoundingClientRect();
      card.style.setProperty('--fx-mx', `${Math.round(e.clientX - r.left)}px`); card.style.setProperty('--fx-my', `${Math.round(e.clientY - r.top)}px`); card.style.setProperty('--fx-spot-pct', `${effectiveFx() === 'vivid' ? 16 : 12}%`);
    }
    card.classList.add('is-hover-fx');
  }
  const onDocumentClick = (e) => { if (!particlesActive() || e.target?.tagName === 'CANVAS') return; const hit = e.target?.closest?.(CLICK_BURST_SEL); if (hit) (e.clientX === 0 && e.clientY === 0) ? burstEl(hit) : burstAt(e.clientX, e.clientY); };
  const onVisibilityChange = () => { if (document.visibilityState === 'visible') { if (particlesActive()) startLoop(); } else { notifyInteract('blur'); stopLoop(); } };

  const ro = (mainEl && typeof ResizeObserver === 'function') ? new ResizeObserver(resizeCanvases) : null; ro?.observe(mainEl);
  const mo = typeof MutationObserver === 'function' ? new MutationObserver(readPalette) : null; mo?.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  const listeners = [
    mainEl && [mainEl, 'pointermove', onMainPointerMove], mainEl && [mainEl, 'pointerleave', () => { pointer.inside = false; pointer.lastMs = 0; }],
    stageEl && [stageEl, 'pointermove', onStagePointerMove], stageEl && [stageEl, 'pointerleave', clearHoverCard],
    [document, 'pointermove', onDocPointerMove, { passive: true }], [document, 'pointerleave', onDocPointerLeave],
    [window, 'blur', onWindowBlur], [document, 'click', onDocumentClick, true], [document, 'visibilitychange', onVisibilityChange], [window, 'resize', resizeCanvases],
  ].filter(Boolean);
  listeners.forEach(([t, ev, fn, opt]) => t.addEventListener(ev, fn, opt));
  const unbindInteract = bindInteractExit(notifyInteract);
  readPalette(); resizeCanvases(); if (particlesActive()) startLoop();

  function setPackDriver(factory, errCb) {
    try { packDriver?.destroy?.(); } catch (_) {}
    packDriver = null; driverErrCount = 0; onDriverError = typeof errCb === 'function' ? errCb : null; readPalette();
    if (typeof factory === 'function') { try { packDriver = factory({ width, height, dpr, palette, getAnchors: () => sampleStageAnchors(stageEl), onCruiseEnd: emitCruiseRecord }); } catch (_) { packDriver = null; } }
    if (!packDriver) syncCometClass(false); clearCanvases(); if (particlesActive()) startLoop();
  }
  function setFx(mode) {
    fx = normalizeFx(mode); if (state) state.fx = fx;
    if (particlesActive()) { seedMotes(); startLoop(); }
    else { notifyInteract('fx_off'); stopLoop(); clearHoverCard(); syncCometClass(false); sparks = []; bursts = []; waves = []; clearCanvases(); }
  }
  function pulseTopBar(mode) {
    if (!pulseEl) return; if (pulseTimer) { clearTimeout(pulseTimer); pulseTimer = 0; }
    if (effectiveFx() === 'off' || (mode !== 'busy' && mode !== 'flash')) { pulseEl.classList.remove('is-busy', 'is-flash'); return; }
    pulseEl.classList.toggle('is-busy', mode === 'busy'); pulseEl.classList.toggle('is-flash', mode === 'flash');
    if (mode === 'flash') pulseTimer = setTimeout(() => { pulseEl?.classList.remove('is-flash'); pulseTimer = 0; }, 320);
  }
  function triggerPageEnter() {
    if (!particlesActive() || document.visibilityState !== 'visible' || !packDriver?.onEnter) return;
    if (!palette) readPalette(); warpUntilMs = performance.now() + 700;
    try { packDriver.onEnter({ width, height, bw, bh, isVivid: effectiveFx() === 'vivid', palette, perfScale }); } catch (_) {} startLoop();
  }
  function animateStageEntrance(host) {
    if (!host || !particlesActive()) return; triggerPageEnter();
    Array.from(host.querySelectorAll(ENTER_BLOCK_SEL)).filter((n) => { if (!n || n.offsetParent === null || n.querySelector?.('[data-shell-subtab-track="1"]')) return false; try { return getComputedStyle(n).position !== 'fixed'; } catch (_) { return true; } }).slice(0, 8).forEach((n, i) => n.animate?.([{ opacity: 0.62, transform: 'translateY(6px)' }, { opacity: 1, transform: 'translateY(0)' }], { duration: 175, delay: i * 24, easing: 'cubic-bezier(.16,1,.3,1)' }));
  }
  function attachSegPill(seg) {
    if (!seg) return { update() {}, destroy() {} };
    let pill = seg.querySelector(':scope > .seg-pill');
    if (!pill) { pill = document.createElement('span'); pill.className = 'seg-pill'; pill.setAttribute('aria-hidden', 'true'); seg.prepend(pill); }
    seg.classList.add('has-pill');
    let prevLeft = null, stretchAnim = null;
    function update({ immediate = false } = {}) {
      const active = seg.querySelector('button.active'); if (!active) { pill.style.opacity = '0'; prevLeft = null; return; }
      const sRect = seg.getBoundingClientRect(), bRect = active.getBoundingClientRect(); if (sRect.width <= 0 || bRect.width <= 0) return;
      const x = bRect.left - sRect.left, snap = immediate || prevLeft === null || effectiveFx() === 'off';
      if (snap) pill.style.transition = 'none';
      pill.style.width = `${bRect.width}px`; pill.style.transform = `translate3d(${x}px, 0, 0)`; pill.style.opacity = '1';
      if (snap) { void pill.offsetWidth; pill.style.transition = ''; }
      else if (Math.abs(x - prevLeft) > 12 && pill.animate) {
        stretchAnim?.cancel();
        stretchAnim = pill.animate([{ transform: `translate3d(${prevLeft}px, 0, 0) scaleX(1) scaleY(1)` }, { transform: `translate3d(${(prevLeft + x) * 0.5}px, 0, 0) scaleX(1.08) scaleY(0.94)`, offset: 0.45 }, { transform: `translate3d(${x}px, 0, 0) scaleX(1) scaleY(1)` }], { duration: 170, easing: 'cubic-bezier(.22,1,.36,1)' });
      }
      prevLeft = x;
    }
    const segRo = typeof ResizeObserver === 'function' ? new ResizeObserver(() => update({ immediate: true })) : null;
    segRo?.observe(seg); requestAnimationFrame(() => update({ immediate: true }));
    return { update, destroy() { segRo?.disconnect(); stretchAnim?.cancel(); } };
  }
  function launchCruise(cx, cy) {
    if (!particlesActive() || !packDriver?.launchCruise) return false;
    if (!palette) readPalette();
    const lx = Number.isFinite(cx) ? cx : (bw * 0.5), ly = Number.isFinite(cy) ? cy : (bh * 0.5);
    Object.assign(pointer, { vx: lx, vy: ly, vInside: true, suppress: false, onChart: false, vMoveMs: performance.now() });
    syncCometClass(document.documentElement.getAttribute('data-cursor-fx') === 'comet'); warpUntilMs = performance.now() + 700;
    try { packDriver.launchCruise({ x: lx, y: ly, bw, bh, isVivid: effectiveFx() === 'vivid', palette, perfScale }); } catch (_) { return false; }
    startLoop(); return true;
  }
  function destroy() {
    destroyed = true; stopLoop(); try { packDriver?.destroy?.(); } catch (_) {} packDriver = null;
    if (pulseTimer) { clearTimeout(pulseTimer); pulseTimer = 0; }
    ro?.disconnect(); mo?.disconnect(); listeners.forEach(([t, ev, fn, opt]) => t.removeEventListener(ev, fn, opt === true));
    unbindInteract(); syncCometClass(false); clearHoverCard(); [bgCanvas, burstCanvas, pulseEl].forEach((n) => n?.remove?.());
  }

  const api = { syncTheme: readPalette, setPackDriver, setFx, pulseTopBar, burstAt, burstEl, triggerPageEnter, animateStageEntrance, attachSegPill, launchCruise, destroy };
  if (typeof window !== 'undefined') window.__PANEL_SHELL_FX = api;
  return api;
}
