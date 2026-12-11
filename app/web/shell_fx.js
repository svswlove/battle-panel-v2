// 壳层 Google Pixel 点阵与 Antigravity 磁力粒子动效引擎（纯 token，零硬编码色值）
const FX_LEVELS = new Set(['off', 'light', 'mid', 'vivid']);
const CLICK_BURST_SEL = 'button, a, tr, [role="button"], [role="tab"], [role="radio"], .card, .pv-card, .dash-card, .kpi, .gate-lamp, .rail-btn, .seg button, .btn, .pv-btn, .pv-tab, .ctx-item, .sp-i, .np-act, .np-chip, [data-act], [data-code], [data-open-card]';
const HOVER_CARD_SEL = '.card, .pv-card, .dash-card, .kpi, .gate-lamp, [class*="-card"], [class*="_card"]';
const ENTER_BLOCK_SEL = '.card, .pv-card, [class*="-card"], section';

export function normalizeFx(raw) {
  const k = String(raw || '').trim().toLowerCase();
  return FX_LEVELS.has(k) ? k : 'mid';
}

function prefersReduced() {
  try { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (err) { return false; }
}

function readToken(cs, name, fallback) {
  const v = cs ? String(cs.getPropertyValue(name) || '').trim() : '';
  return v || fallback || 'currentColor';
}

function makeLayer(tag, id, cls) {
  const node = document.createElement(tag);
  node.id = id;
  node.className = cls;
  node.setAttribute('data-un', '1');
  node.setAttribute('aria-hidden', 'true');
  return node;
}

export function createShellFx({ el, state }) {
  const mainEl = (el && el.main) || document.getElementById('main');
  const stageEl = (el && el.stage) || document.getElementById('stage');

  let fx = normalizeFx(state && state.fx);
  let width = 0, height = 0, bw = 0, bh = 0, dpr = 1, rafId = 0, destroyed = false;
  let lastFrameMs = 0, lastSparkMs = 0, pulseTimer = 0, hoveredCard = null;
  const pointer = { inside: false, x: -9999, y: -9999, sx: -9999, sy: -9999, lastMs: 0 };
  let motes = [], sparks = [], bursts = [], waves = [], palette = null, packDriver = null;

  const bgCanvas = mainEl ? makeLayer('canvas', 'fx-bg', 'fx-canvas fx-bg') : null;
  const bgCtx = bgCanvas ? bgCanvas.getContext('2d', { alpha: true }) : null;
  const burstCanvas = mainEl ? makeLayer('canvas', 'fx-burst', 'fx-canvas fx-burst') : null;
  const burstCtx = burstCanvas ? burstCanvas.getContext('2d', { alpha: true }) : null;
  const pulseEl = mainEl ? makeLayer('div', 'main-pulse', 'main-pulse') : null;

  if (mainEl) {
    mainEl.insertBefore(bgCanvas, mainEl.firstChild);
    mainEl.append(burstCanvas, pulseEl);
  }

  function readPalette() {
    const root = document.documentElement;
    const cs = getComputedStyle(root);
    const themeAttr = String(root.getAttribute('data-theme') || 'dark').toLowerCase();
    const baseAttr = String(root.getAttribute('data-theme-base') || '').toLowerCase();
    const isLight = baseAttr ? (baseAttr === 'light') : (themeAttr !== 'dark');
    const accent = readToken(cs, '--accent', 'currentColor');
    const cyan = readToken(cs, '--cyan-300', accent);
    const warn = readToken(cs, '--warn-solid', accent);
    const down = readToken(cs, '--down-solid', accent);
    const up = readToken(cs, '--up-solid', accent);
    const dim = readToken(cs, '--dim', accent);
    palette = { isLight, accent, dim, vividColors: [accent, cyan, down, warn, up], midColors: [accent, cyan, dim] };
  }

  function effectiveFx() { return prefersReduced() ? 'off' : fx; }
  function particlesActive() { const m = effectiveFx(); return m === 'mid' || m === 'vivid'; }

  function seedMotes() {
    const count = effectiveFx() === 'vivid' ? 28 : 14;
    const w = Math.max(width, 320), h = Math.max(height, 240);
    motes = [];
    for (let i = 0; i < count; i++) {
      motes.push({
        x: Math.random() * w, y: Math.random() * h,
        vx: 4 + Math.random() * 8, vy: -(6 + Math.random() * 8),
        size: 2 + Math.random() * 1.5, phase: Math.random() * Math.PI * 2,
        speed: 0.9 + Math.random() * 1.3, cross: (i % 5 === 0), cIdx: i,
      });
    }
  }

  function resizeCanvases() {
    if (!mainEl || !bgCanvas || !burstCanvas) return;
    const r = mainEl.getBoundingClientRect();
    width = Math.max(0, Math.round(r.width));
    height = Math.max(0, Math.round(r.height));
    bw = Math.max(width, Math.round(window.innerWidth || width));
    bh = Math.max(height, Math.round(window.innerHeight || height));
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    const pw = Math.max(1, Math.round(width * dpr)), ph = Math.max(1, Math.round(height * dpr));
    const bpw = Math.max(1, Math.round(bw * dpr)), bph = Math.max(1, Math.round(bh * dpr));
    if (bgCanvas.width !== pw || bgCanvas.height !== ph) { bgCanvas.width = pw; bgCanvas.height = ph; }
    if (burstCanvas.width !== bpw || burstCanvas.height !== bph) { burstCanvas.width = bpw; burstCanvas.height = bph; }
    if (packDriver && typeof packDriver.resize === 'function') packDriver.resize(width, height, dpr);
    if (particlesActive()) seedMotes();
  }

  function clearHoverCard() {
    if (!hoveredCard) return;
    hoveredCard.classList.remove('is-hover-fx');
    hoveredCard.style.backgroundImage = '';
    hoveredCard = null;
  }

  function clearCanvases() {
    if (bgCtx && bgCanvas) bgCtx.clearRect(0, 0, bgCanvas.width, bgCanvas.height);
    if (burstCtx && burstCanvas) burstCtx.clearRect(0, 0, burstCanvas.width, burstCanvas.height);
  }

  function drawBgLattice(t, isVivid) {
    if (!bgCtx || width <= 0 || height <= 0) return;
    bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    bgCtx.clearRect(0, 0, width, height);

    const pitch = isVivid ? 22 : 26;
    const baseSize = isVivid ? 2.0 : 1.6;
    const maxSize = isVivid ? 4.5 : 3.6;
    const radius = isVivid ? 175 : 130;
    const radius2 = radius * radius;
    const inv2Sig2 = 1 / (2 * (radius * 0.42) * (radius * 0.42));
    const pushMax = isVivid ? 14 : 9;
    const baseAlpha = palette.isLight ? (isVivid ? 0.16 : 0.11) : (isVivid ? 0.19 : 0.13);
    const ptrOn = pointer.inside && pointer.sx > -500;
    const ox = Math.floor((width % pitch) * 0.5) + pitch * 0.5;
    const oy = Math.floor((height % pitch) * 0.5) + pitch * 0.5;
    const cols = Math.ceil(width / pitch), rows = Math.ceil(height / pitch);

    for (let r = 0; r < rows; r++) {
      const y0 = oy + r * pitch;
      if (y0 > height) break;
      for (let c = 0; c < cols; c++) {
        const x0 = ox + c * pitch;
        if (x0 > width) break;
        const wave = 0.5 + 0.5 * Math.sin(c * 0.24 + r * 0.16 - t * 0.85);
        let px = x0, py = y0, size = baseSize + wave * 0.55;
        let alpha = baseAlpha + wave * (isVivid ? 0.09 : 0.05);
        let color = palette.dim;

        if (ptrOn) {
          const dx = x0 - pointer.sx, dy = y0 - pointer.sy, d2 = dx * dx + dy * dy;
          if (d2 < radius2) {
            const g = Math.exp(-d2 * inv2Sig2), d = Math.sqrt(d2) || 1;
            px += (dx / d) * g * pushMax;
            py += (dy / d) * g * pushMax;
            size = baseSize + g * (maxSize - baseSize);
            alpha = Math.min(0.85, alpha + g * (isVivid ? 0.58 : 0.44));
            if (g > 0.14) {
              if (isVivid) {
                const ang = Math.atan2(dy, dx) + Math.PI;
                color = palette.vividColors[Math.floor((ang / (Math.PI * 2)) * palette.vividColors.length) % palette.vividColors.length];
              } else {
                color = palette.accent;
              }
            }
          }
        }
        for (let w = 0; w < waves.length; w++) {
          const wv = waves[w], wdx = x0 - wv.x, wdy = y0 - wv.y;
          const wd = Math.sqrt(wdx * wdx + wdy * wdy) || 1, band = Math.abs(wd - wv.r);
          if (band < 28) {
            const k = (1 - band / 28) * wv.life;
            px += (wdx / wd) * k * 8; py += (wdy / wd) * k * 8;
            size += k * 1.4; alpha = Math.min(0.9, alpha + k * 0.45);
            color = palette.accent;
          }
        }
        bgCtx.globalAlpha = alpha;
        bgCtx.fillStyle = color;
        bgCtx.fillRect(Math.round(px - size * 0.5), Math.round(py - size * 0.5), size, size);
      }
    }
    bgCtx.globalAlpha = 1;
  }

  function drawBurstLayer(dt, t, isVivid) {
    if (!burstCtx || width <= 0 || height <= 0) return;
    burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    burstCtx.clearRect(0, 0, width, height);

    const ptrOn = pointer.inside && pointer.sx > -500;
    const moteColors = isVivid ? palette.vividColors : palette.midColors;
    const lightMul = palette.isLight ? 0.85 : 1;

    for (let i = 0; i < motes.length; i++) {
      const m = motes[i];
      m.x += m.vx * dt; m.y += m.vy * dt;
      if (ptrOn) {
        const dx = m.x - pointer.sx, dy = m.y - pointer.sy, d2 = dx * dx + dy * dy;
        if (d2 < 9025 && d2 > 1) {
          const d = Math.sqrt(d2), f = (1 - d / 95) * 48 * dt;
          m.x += (dx / d) * f; m.y += (dy / d) * f;
        }
      }
      if (m.x > width + 8) m.x = -8; else if (m.x < -8) m.x = width + 8;
      if (m.y < -8) m.y = height + 8; else if (m.y > height + 8) m.y = -8;
      const pulse = 0.5 + 0.5 * Math.sin(t * m.speed + m.phase);
      burstCtx.globalAlpha = ((isVivid ? 0.20 : 0.14) + pulse * (isVivid ? 0.26 : 0.20)) * lightMul;
      burstCtx.fillStyle = moteColors[m.cIdx % moteColors.length];
      const sx = Math.round(m.x), sy = Math.round(m.y);
      if (isVivid && m.cross) { burstCtx.fillRect(sx - 2, sy, 5, 1.5); burstCtx.fillRect(sx, sy - 2, 1.5, 5); }
      else burstCtx.fillRect(sx, sy, m.size, m.size);
    }

    for (let i = sparks.length - 1; i >= 0; i--) {
      const sp = sparks[i];
      sp.age += dt;
      if (sp.age >= sp.ttl) { sparks.splice(i, 1); continue; }
      sp.x += sp.vx * dt; sp.y += sp.vy * dt;
      const life = 1 - sp.age / sp.ttl;
      burstCtx.globalAlpha = life * (isVivid ? 0.72 : 0.55) * lightMul;
      burstCtx.fillStyle = sp.color;
      const sz = sp.size * (0.5 + 0.5 * life);
      burstCtx.fillRect(Math.round(sp.x), Math.round(sp.y), sz, sz);
    }

    const drag = Math.pow(0.90, dt * 60);
    for (let i = bursts.length - 1; i >= 0; i--) {
      const b = bursts[i];
      b.age += dt;
      if (b.age >= b.ttl) { bursts.splice(i, 1); continue; }
      b.vx *= drag; b.vy = b.vy * drag + 45 * dt;
      b.x += b.vx * dt; b.y += b.vy * dt;
      const life = 1 - b.age / b.ttl;
      burstCtx.globalAlpha = life * (isVivid ? 0.92 : 0.82);
      burstCtx.fillStyle = b.color;
      const sz = Math.max(1.2, b.size * (0.45 + 0.55 * life));
      burstCtx.fillRect(Math.round(b.x - sz * 0.5), Math.round(b.y - sz * 0.5), sz, sz);
    }
    burstCtx.globalAlpha = 1;
  }

  function stepFrame(nowMs) {
    if (destroyed) return;
    if (!particlesActive() || document.visibilityState !== 'visible') { rafId = 0; return; }
    if (!lastFrameMs) lastFrameMs = nowMs;
    const dt = Math.min(0.05, Math.max(0.004, (nowMs - lastFrameMs) / 1000));
    lastFrameMs = nowMs;

    if (pointer.inside) {
      const k = 1 - Math.exp(-18 * dt);
      if (pointer.sx < -500) { pointer.sx = pointer.x; pointer.sy = pointer.y; }
      else { pointer.sx += (pointer.x - pointer.sx) * k; pointer.sy += (pointer.y - pointer.sy) * k; }
    }
    for (let i = waves.length - 1; i >= 0; i--) {
      const wv = waves[i];
      wv.age += dt;
      if (wv.age >= wv.ttl) { waves.splice(i, 1); continue; }
      const p = wv.age / wv.ttl;
      wv.r = p * 240; wv.life = 1 - p;
    }

    const isVivid = effectiveFx() === 'vivid', t = nowMs * 0.001;
    if (packDriver && typeof packDriver.render === 'function') {
      packDriver.render({ bgCtx, burstCtx, width, height, bw, bh, dpr, dt, t, isVivid, pointer, palette });
    } else {
      drawBgLattice(t, isVivid);
      drawBurstLayer(dt, t, isVivid);
    }
    rafId = requestAnimationFrame(stepFrame);
  }

  function startLoop() {
    if (destroyed || rafId || !particlesActive() || document.visibilityState !== 'visible') return;
    if (!palette) readPalette();
    if (!motes.length && width > 0) seedMotes();
    lastFrameMs = 0;
    rafId = requestAnimationFrame(stepFrame);
  }

  function stopLoop() {
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
    lastFrameMs = 0;
  }

  function burstAt(clientX, clientY) {
    if (!mainEl || !particlesActive() || document.visibilityState !== 'visible') return;
    if (!palette) readPalette();
    if (packDriver && typeof packDriver.onClick === 'function') {
      packDriver.onClick({ x: clientX, y: clientY, isVivid: effectiveFx() === 'vivid', palette });
      startLoop();
      return;
    }
    const r = mainEl.getBoundingClientRect();
    const lx = clientX - r.left, ly = clientY - r.top;
    if (lx < -32 || ly < -32 || lx > r.width + 32 || ly > r.height + 32) return;

    const isVivid = effectiveFx() === 'vivid', count = isVivid ? 12 : 7;
    const colors = isVivid ? palette.vividColors : [palette.accent, palette.midColors[1]];
    for (let i = 0; i < count; i++) {
      const ang = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.45;
      const spd = 65 + Math.random() * (isVivid ? 115 : 85);
      bursts.push({
        x: lx, y: ly, vx: Math.cos(ang) * spd, vy: Math.sin(ang) * spd - 14,
        size: isVivid ? (3 + Math.random() * 1.4) : (2.4 + Math.random() * 1.2),
        age: 0, ttl: 0.28 + Math.random() * 0.10, color: colors[i % colors.length],
      });
    }
    if (waves.length >= 4) waves.shift();
    waves.push({ x: lx, y: ly, r: 0, age: 0, ttl: 0.48, life: 1 });
    startLoop();
  }

  function burstEl(node) {
    if (!node || typeof node.getBoundingClientRect !== 'function') return;
    const r = node.getBoundingClientRect();
    burstAt(r.left + r.width * 0.5, r.top + r.height * 0.5);
  }

  function onMainPointerMove(e) {
    if (!mainEl || !particlesActive()) return;
    const r = mainEl.getBoundingClientRect();
    const nx = e.clientX - r.left, ny = e.clientY - r.top, now = performance.now();
    if (pointer.lastMs > 0) {
      const dt = Math.max(0.004, (now - pointer.lastMs) / 1000);
      const speed = Math.hypot(nx - pointer.x, ny - pointer.y) / dt;
      const interval = effectiveFx() === 'vivid' ? 28 : 48;
      if (speed > 220 && now - lastSparkMs >= interval && sparks.length < 24) {
        lastSparkMs = now;
        const colors = effectiveFx() === 'vivid' ? palette.vividColors : palette.midColors;
        sparks.push({
          x: nx + (Math.random() - 0.5) * 6, y: ny + (Math.random() - 0.5) * 6,
          vx: (Math.random() - 0.5) * 26, vy: -10 - Math.random() * 18,
          size: 2, age: 0, ttl: 0.30, color: colors[sparks.length % colors.length],
        });
      }
    }
    pointer.x = nx; pointer.y = ny; pointer.lastMs = now; pointer.inside = true;
    startLoop();
  }

  function onMainPointerLeave() { pointer.inside = false; pointer.lastMs = 0; }

  function onStagePointerMove(e) {
    if (!particlesActive()) { clearHoverCard(); return; }
    const t = e.target, card = t && t.closest ? t.closest(HOVER_CARD_SEL) : null;
    if (!card || (stageEl && !stageEl.contains(card))) { clearHoverCard(); return; }
    if (hoveredCard && hoveredCard !== card) clearHoverCard();
    hoveredCard = card;
    if (!card.classList.contains('is-error')) {
      const r = card.getBoundingClientRect();
      const mx = Math.round(e.clientX - r.left), my = Math.round(e.clientY - r.top);
      const pct = effectiveFx() === 'vivid' ? 16 : 12;
      card.style.backgroundImage = 'radial-gradient(240px circle at ' + mx + 'px ' + my + 'px, color-mix(in srgb, var(--accent) ' + pct + '%, transparent), transparent 70%)';
    }
    card.classList.add('is-hover-fx');
  }

  function onDocumentClick(e) {
    if (!particlesActive()) return;
    const t = e.target;
    if (t && t.tagName === 'CANVAS') return;
    const hit = t && t.closest ? t.closest(CLICK_BURST_SEL) : null;
    if (!hit) return;
    if (e.clientX === 0 && e.clientY === 0) burstEl(hit);
    else burstAt(e.clientX, e.clientY);
  }

  function onVisibilityChange() {
    if (document.visibilityState === 'visible') { if (particlesActive()) startLoop(); }
    else stopLoop();
  }

  const ro = (mainEl && typeof ResizeObserver === 'function') ? new ResizeObserver(() => resizeCanvases()) : null;
  if (ro && mainEl) ro.observe(mainEl);
  const mo = typeof MutationObserver === 'function' ? new MutationObserver(() => readPalette()) : null;
  if (mo) mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  if (mainEl) { mainEl.addEventListener('pointermove', onMainPointerMove); mainEl.addEventListener('pointerleave', onMainPointerLeave); }
  if (stageEl) { stageEl.addEventListener('pointermove', onStagePointerMove); stageEl.addEventListener('pointerleave', clearHoverCard); }
  document.addEventListener('click', onDocumentClick, true);
  document.addEventListener('visibilitychange', onVisibilityChange);
  window.addEventListener('resize', resizeCanvases);

  readPalette();
  resizeCanvases();
  if (particlesActive()) startLoop();

  function syncTheme() { readPalette(); }

  function setPackDriver(factory) {
    if (packDriver && typeof packDriver.destroy === 'function') {
      try { packDriver.destroy(); } catch (err) { /* ignore */ }
    }
    packDriver = null;
    readPalette();
    if (typeof factory === 'function') {
      try { packDriver = factory({ width, height, dpr, palette }); } catch (err) { packDriver = null; }
    }
    clearCanvases();
    if (particlesActive()) startLoop();
  }

  function setFx(mode) {
    fx = normalizeFx(mode);
    if (state) state.fx = fx;
    if (particlesActive()) { seedMotes(); startLoop(); }
    else { stopLoop(); clearHoverCard(); sparks = []; bursts = []; waves = []; clearCanvases(); }
  }

  function pulseTopBar(mode) {
    if (!pulseEl) return;
    if (pulseTimer) { clearTimeout(pulseTimer); pulseTimer = 0; }
    if (effectiveFx() === 'off') { pulseEl.classList.remove('is-busy', 'is-flash'); return; }
    if (mode === 'busy') { pulseEl.classList.remove('is-flash'); pulseEl.classList.add('is-busy'); }
    else if (mode === 'flash') {
      pulseEl.classList.remove('is-busy');
      pulseEl.classList.add('is-flash');
      pulseTimer = setTimeout(function () { if (pulseEl) pulseEl.classList.remove('is-flash'); pulseTimer = 0; }, 320);
    } else pulseEl.classList.remove('is-busy', 'is-flash');
  }

  function animateStageEntrance(host) {
    if (!host || !particlesActive()) return;
    const nodes = Array.from(host.querySelectorAll(ENTER_BLOCK_SEL)).filter(function (node) {
      if (!node || node.offsetParent === null) return false;
      try { return getComputedStyle(node).position !== 'fixed'; } catch (err) { return true; }
    }).slice(0, 8);
    for (let i = 0; i < nodes.length; i++) {
      if (typeof nodes[i].animate === 'function') {
        nodes[i].animate(
          [{ opacity: 0.62, transform: 'translateY(6px)' }, { opacity: 1, transform: 'translateY(0)' }],
          { duration: 175, delay: i * 24, easing: 'cubic-bezier(.16,1,.3,1)' }
        );
      }
    }
  }

  function attachSegPill(seg) {
    if (!seg) return { update: function () {}, destroy: function () {} };
    let pill = seg.querySelector(':scope > .seg-pill');
    if (!pill) {
      pill = document.createElement('span');
      pill.className = 'seg-pill';
      pill.setAttribute('aria-hidden', 'true');
      seg.prepend(pill);
    }
    seg.classList.add('has-pill');

    let prevLeft = null, stretchAnim = null;
    function update({ immediate = false } = {}) {
      const active = seg.querySelector('button.active');
      if (!active) { pill.style.opacity = '0'; prevLeft = null; return; }
      const sRect = seg.getBoundingClientRect(), bRect = active.getBoundingClientRect();
      if (sRect.width <= 0 || bRect.width <= 0) return;
      const x = bRect.left - sRect.left, w = bRect.width;

      if (immediate || prevLeft === null || effectiveFx() === 'off') {
        pill.style.transition = 'none';
        pill.style.width = w + 'px';
        pill.style.transform = 'translate3d(' + x + 'px, 0, 0)';
        pill.style.opacity = '1';
        void pill.offsetWidth;
        pill.style.transition = '';
      } else {
        const dist = Math.abs(x - prevLeft);
        pill.style.width = w + 'px';
        pill.style.transform = 'translate3d(' + x + 'px, 0, 0)';
        pill.style.opacity = '1';
        if (dist > 12 && typeof pill.animate === 'function') {
          if (stretchAnim) stretchAnim.cancel();
          const midX = (prevLeft + x) * 0.5;
          stretchAnim = pill.animate([
            { transform: 'translate3d(' + prevLeft + 'px, 0, 0) scaleX(1) scaleY(1)' },
            { transform: 'translate3d(' + midX + 'px, 0, 0) scaleX(1.08) scaleY(0.94)', offset: 0.45 },
            { transform: 'translate3d(' + x + 'px, 0, 0) scaleX(1) scaleY(1)' },
          ], { duration: 170, easing: 'cubic-bezier(.22,1,.36,1)' });
        }
      }
      prevLeft = x;
    }

    const segRo = typeof ResizeObserver === 'function' ? new ResizeObserver(function () { update({ immediate: true }); }) : null;
    if (segRo) segRo.observe(seg);
    requestAnimationFrame(function () { update({ immediate: true }); });
    return { update, destroy: function () { if (segRo) segRo.disconnect(); if (stretchAnim) stretchAnim.cancel(); } };
  }

  function destroy() {
    destroyed = true;
    stopLoop();
    if (packDriver && typeof packDriver.destroy === 'function') {
      try { packDriver.destroy(); } catch (err) { /* ignore */ }
      packDriver = null;
    }
    if (pulseTimer) { clearTimeout(pulseTimer); pulseTimer = 0; }
    if (ro) ro.disconnect();
    if (mo) mo.disconnect();
    if (mainEl) { mainEl.removeEventListener('pointermove', onMainPointerMove); mainEl.removeEventListener('pointerleave', onMainPointerLeave); }
    if (stageEl) { stageEl.removeEventListener('pointermove', onStagePointerMove); stageEl.removeEventListener('pointerleave', clearHoverCard); }
    document.removeEventListener('click', onDocumentClick, true);
    document.removeEventListener('visibilitychange', onVisibilityChange);
    window.removeEventListener('resize', resizeCanvases);
    clearHoverCard();
    if (bgCanvas && bgCanvas.parentNode) bgCanvas.remove();
    if (burstCanvas && burstCanvas.parentNode) burstCanvas.remove();
    if (pulseEl && pulseEl.parentNode) pulseEl.remove();
  }

  return { syncTheme, setPackDriver, setFx, pulseTopBar, burstAt, burstEl, animateStageEntrance, attachSegPill, destroy };
}
