// panel-v2 · 通用零重排滑动激活指示器（纯 GPU transform/opacity 合成层 + 双降级通道 + 首次挂载/Resize 瞬时校准）
const TRACK_SEL = '[data-pv-glide], .shell-subtabs-track';
const KEY_ATTRS = [
  'data-subtab-key', 'data-mode', 'data-viewmode', 'data-g', 'data-pc-tab',
  'data-etfcat', 'data-etfsig', 'data-pc-min-preset', 'data-rvview',
  'data-tab', 'data-val-tab', 'data-span', 'data-pv', 'data-mspan', 'data-key',
];
const MIN_SX = 0.68, MAX_SX = 1.42, EPS = 0.5, HANDOFF_TTL_MS = 1200;

const nowMs = () => (typeof performance !== 'undefined' && typeof performance.now === 'function' ? performance.now() : Date.now());
const fmtPx = (v) => `${Math.round(v * 100) / 100}px`;
const fmtNum = (v) => String(Math.round(v * 10000) / 10000);

export function isSlidingMotionReduced(doc = typeof document !== 'undefined' ? document : null, win = typeof window !== 'undefined' ? window : null) {
  if (doc?.documentElement?.getAttribute('data-userfx') === 'off') return true;
  try { return !!win?.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches; } catch { return false; }
}

function isItemHidden(el) {
  return !el || el.hidden || el.getAttribute('aria-hidden') === 'true' || el.style?.display === 'none';
}

function isItemCandidate(el) {
  return !!el && el.nodeType === 1 && (el.tagName === 'BUTTON' || el.getAttribute('role') === 'tab' || el.getAttribute('role') === 'radio');
}

function isItemActive(el) {
  const cl = el.classList;
  return !!(
    cl?.contains('is-active') || cl?.contains('active') || cl?.contains('on')
    || el.getAttribute('aria-selected') === 'true' || el.getAttribute('aria-current') === 'true'
  );
}

function itemKeyOf(btn, idx) {
  for (const attr of KEY_ATTRS) {
    if (btn.hasAttribute(attr)) return { ns: attr, key: `${attr}:${btn.getAttribute(attr) ?? ''}` };
  }
  for (const a of btn.attributes || []) {
    if (a.name.startsWith('data-') && !a.name.startsWith('data-pv-') && a.name !== 'data-un') {
      return { ns: a.name, key: `${a.name}:${a.value}` };
    }
  }
  return btn.id ? { ns: 'id', key: `id:${btn.id}` } : { ns: 'idx', key: `idx:${idx}` };
}

function findActiveEntry(track) {
  const children = track?.children || [];
  let btnIdx = 0;
  for (let i = 0; i < children.length; i++) {
    const ch = children[i];
    if (!isItemCandidate(ch)) continue;
    const curIdx = btnIdx++;
    if (!isItemHidden(ch) && isItemActive(ch)) {
      const { ns, key } = itemKeyOf(ch, curIdx);
      return { el: ch, ns, key };
    }
  }
  return null;
}

function measureBox(track, btn) {
  if (!track || !btn) return null;
  if (btn.offsetParent === track && btn.offsetWidth > 0 && btn.offsetHeight > 0) {
    return { x: btn.offsetLeft, y: btn.offsetTop, w: btn.offsetWidth, h: btn.offsetHeight };
  }
  if (typeof btn.getBoundingClientRect === 'function' && typeof track.getBoundingClientRect === 'function') {
    const tr = track.getBoundingClientRect(), br = btn.getBoundingClientRect();
    if (br.width > 0 && br.height > 0 && tr.width > 0) {
      return {
        x: br.left - tr.left - (track.clientLeft || 0),
        y: br.top - tr.top - (track.clientTop || 0),
        w: br.width,
        h: br.height,
      };
    }
  }
  return null;
}

function measureTrackSize(track) {
  if (!track) return { w: 0, h: 0 };
  if (track.offsetWidth > 0 || track.offsetHeight > 0) return { w: track.offsetWidth, h: track.offsetHeight };
  if (typeof track.getBoundingClientRect === 'function') {
    const r = track.getBoundingClientRect();
    return { w: r.width || 0, h: r.height || 0 };
  }
  return { w: 0, h: 0 };
}

function parseMatrixBox(track, targetW, targetH, win) {
  const gcs = win?.getComputedStyle || (typeof getComputedStyle === 'function' ? getComputedStyle : null);
  if (!gcs || track?.isConnected === false) return null;
  try {
    const tf = String(gcs(track, '::before')?.transform || '').trim();
    const m2 = /^matrix\(\s*([^,]+),\s*([^,]+),\s*([^,]+),\s*([^,]+),\s*([^,]+),\s*([^)]+)\)/.exec(tf);
    if (m2) {
      const sx = parseFloat(m2[1]), tx = parseFloat(m2[5]), ty = parseFloat(m2[6]);
      if (isFinite(sx) && sx > 0 && isFinite(tx) && isFinite(ty)) return { x: tx, y: ty, w: targetW * sx, h: targetH };
    }
    const m3 = /^matrix3d\(([^)]+)\)/.exec(tf);
    if (m3) {
      const p = m3[1].split(',').map((s) => parseFloat(s.trim()));
      if (p.length === 16 && isFinite(p[0]) && p[0] > 0 && isFinite(p[12]) && isFinite(p[13])) {
        return { x: p[12], y: p[13], w: targetW * p[0], h: targetH };
      }
    }
  } catch { /* ignore */ }
  return null;
}

function readLivePseudoBox(track, state, win) {
  if (!state || track?.getAttribute('data-pv-glide-anim') !== '1') return state;
  return parseMatrixBox(track, state.w, state.h, win) || state;
}

function sharedGroupIdOf(track) {
  if (!track || !(track.classList?.contains('shell-subtabs-track') || track.getAttribute('data-shell-subtab-track') === '1')) return null;
  const keys = [];
  for (const ch of track.children || []) {
    const k = ch?.getAttribute?.('data-subtab-key');
    if (k) keys.push(k);
  }
  return keys.length >= 2 ? `shell:${keys.join('|')}` : null;
}

function isTempDockHoldTrack(track) {
  return !!track?.closest?.('.shell-subtabs.is-dock-hold');
}

function applyBoxVars(track, box, sx = 1) {
  const st = track.style;
  st.setProperty('--pv-gx', fmtPx(box.x));
  st.setProperty('--pv-gy', fmtPx(box.y));
  st.setProperty('--pv-gw', fmtPx(box.w));
  st.setProperty('--pv-gh', fmtPx(box.h));
  st.setProperty('--pv-gsx', fmtNum(sx));
}

export function bindSlidingTrack(track, opts = {}) {
  if (!track || track.nodeType !== 1) return { sync() {}, snapshotLive: () => null, destroy() {} };
  const doc = opts.document || track.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const win = opts.window || doc?.defaultView || (typeof window !== 'undefined' ? window : null);
  const shared = opts.sharedContext || null;
  if (!track.hasAttribute('data-pv-glide')) track.setAttribute('data-pv-glide', 'pill');

  let state = null, lastTrackW = 0, lastTrackH = 0, destroyed = false;
  const flushPseudo = () => {
    const gcs = win?.getComputedStyle || (typeof getComputedStyle === 'function' ? getComputedStyle : null);
    if (gcs) { try { void gcs(track, '::before').transform; return; } catch { /* fallback */ } }
    void track.offsetWidth;
  };

  function consumeHandoff(gid, hit, nextBox) {
    if (!gid || !shared?.handoff) return null;
    const ho = shared.handoff;
    if (ho.gid !== gid || (nowMs() - ho.at) > HANDOFF_TTL_MS) {
      if (ho.gid === gid) shared.handoff = null;
      return null;
    }
    if (ho.ns !== hit.ns || ho.fromKey === hit.key) return null;
    let fromBox = ho.fromBox;
    if (ho.holdTrack && ho.holdTrack !== track && ho.holdTarget) {
      const liveMat = parseMatrixBox(ho.holdTrack, ho.holdTarget.w, ho.holdTarget.h, win);
      if (liveMat) {
        fromBox = liveMat;
      } else if (ho.holdAt > 0 && fromBox) {
        const gcs = win?.getComputedStyle || (typeof getComputedStyle === 'function' ? getComputedStyle : null);
        const fxBase = (doc?.documentElement && gcs ? parseFloat(gcs(doc.documentElement).getPropertyValue('--fx-base')) : 0) || 200;
        const u = 1 - Math.pow(1 - Math.min(0.92, Math.max(0, (nowMs() - ho.holdAt) / fxBase)), 3);
        fromBox = {
          x: fromBox.x + (ho.holdTarget.x - fromBox.x) * u,
          y: fromBox.y + (ho.holdTarget.y - fromBox.y) * u,
          w: fromBox.w + (ho.holdTarget.w - fromBox.w) * u,
          h: ho.holdTarget.h,
        };
      }
    }
    if (isTempDockHoldTrack(track)) {
      ho.holdTrack = track;
      ho.holdTarget = nextBox;
      ho.holdAt = nowMs();
    } else {
      shared.handoff = null;
    }
    return fromBox ? { ...fromBox, ns: ho.ns, key: ho.fromKey, fromShared: true } : null;
  }

  function hasPendingHandoff(gid, hit) {
    const ho = gid && shared?.handoff;
    return !!(ho && ho.gid === gid && (nowMs() - ho.at) <= HANDOFF_TTL_MS && ho.ns === hit.ns && ho.fromKey !== hit.key);
  }

  function sync({ immediate = false } = {}) {
    if (destroyed || (track.isConnected === false)) return;
    const hit = findActiveEntry(track);
    if (!hit) {
      track.removeAttribute('data-pv-glide-anim');
      track.removeAttribute('data-pv-glide-ready');
      state = null;
      lastTrackW = lastTrackH = 0;
      return;
    }
    const nextBox = measureBox(track, hit.el);
    if (!nextBox || nextBox.w <= 0) {
      track.removeAttribute('data-pv-glide-anim');
      lastTrackW = lastTrackH = 0;
      return;
    }
    const tSize = measureTrackSize(track);
    lastTrackW = tSize.w;
    lastTrackH = tSize.h;

    const gid = shared ? sharedGroupIdOf(track) : null;
    const handoffPrev = !immediate ? consumeHandoff(gid, hit, nextBox) : null;
    const prev = handoffPrev || state;

    const keyChanged = !!prev && prev.ns === hit.ns && prev.key !== hit.key;
    const canAnimate = !immediate && keyChanged && !isSlidingMotionReduced(doc, win);
    if (!canAnimate) {
      track.removeAttribute('data-pv-glide-anim');
      applyBoxVars(track, nextBox, 1);
      track.setAttribute('data-pv-glide-ready', '1');
    } else {
      const fromBox = prev.fromShared ? prev : readLivePseudoBox(track, prev, win);
      const moved = Math.abs(nextBox.x - fromBox.x) >= EPS || Math.abs(nextBox.y - fromBox.y) >= EPS || Math.abs(nextBox.w - fromBox.w) >= EPS;
      track.removeAttribute('data-pv-glide-anim');
      if (!moved) {
        applyBoxVars(track, nextBox, 1);
        track.setAttribute('data-pv-glide-ready', '1');
      } else {
        const sx = Math.min(MAX_SX, Math.max(MIN_SX, fromBox.w / nextBox.w));
        const x0 = fromBox.x + (fromBox.w - nextBox.w * sx) * 0.5;
        applyBoxVars(track, { x: x0, y: fromBox.y, w: nextBox.w, h: nextBox.h }, sx);
        track.setAttribute('data-pv-glide-ready', '1');
        flushPseudo();
        track.setAttribute('data-pv-glide-anim', '1');
        track.style.setProperty('--pv-gx', fmtPx(nextBox.x));
        track.style.setProperty('--pv-gy', fmtPx(nextBox.y));
        track.style.setProperty('--pv-gsx', '1');
      }
    }

    state = { ...nextBox, ns: hit.ns, key: hit.key };
  }

  const onTransEnd = (ev) => {
    if (ev.target !== track) return;
    if (ev.propertyName && ev.propertyName !== 'transform') return;
    if (ev.pseudoElement && ev.pseudoElement !== '::before') return;
    track.removeAttribute('data-pv-glide-anim');
  };
  track.addEventListener('transitionend', onTransEnd);

  const ro = typeof ResizeObserver === 'function'
    ? new ResizeObserver(() => {
      const sz = measureTrackSize(track);
      if (sz.w <= 0) {
        lastTrackW = lastTrackH = 0;
        track.removeAttribute('data-pv-glide-anim');
        return;
      }
      const wokeFromHidden = !state || lastTrackW <= 0;
      if (wokeFromHidden || Math.abs(sz.w - lastTrackW) >= EPS || Math.abs(sz.h - lastTrackH) >= EPS) {
        const gid = shared ? sharedGroupIdOf(track) : null;
        const hit = gid && wokeFromHidden ? findActiveEntry(track) : null;
        sync({ immediate: !(hit && hasPendingHandoff(gid, hit)) });
      }
    })
    : null;
  ro?.observe(track);

  const mo = typeof MutationObserver === 'function'
    ? new MutationObserver((records) => {
      const relevant = records.some((r) => !(r.type === 'attributes' && r.target === track));
      if (relevant) sync({ immediate: false });
    })
    : null;
  mo?.observe(track, {
    childList: true, subtree: true, characterData: true,
    attributes: true, attributeFilter: ['class', 'aria-selected', 'aria-current', 'hidden', 'disabled'],
  });

  const ctl = {
    sync,
    getState: () => state,
    snapshotLive: () => (state ? readLivePseudoBox(track, state, win) : null),
    destroy() {
      if (destroyed) return;
      destroyed = true;
      ro?.disconnect();
      mo?.disconnect();
      track.removeEventListener('transitionend', onTransEnd);
    },
  };

  const initGid = shared ? sharedGroupIdOf(track) : null;
  const initHit = initGid ? findActiveEntry(track) : null;
  sync({ immediate: !(initHit && hasPendingHandoff(initGid, initHit)) });
  return ctl;
}

export function createSlidingIndicatorObserver(root = typeof document !== 'undefined' ? document.body : null, opts = {}) {
  if (!root) return { bind: () => null, syncAll() {}, size: () => 0, destroy() {} };
  const doc = opts.document || root.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const win = opts.window || doc?.defaultView || (typeof window !== 'undefined' ? window : null);
  const instances = new Map();
  const sharedContext = { handoff: null };

  function bindNode(node) {
    if (!node || node.nodeType !== 1) return;
    if (node.matches?.(TRACK_SEL) && !instances.has(node)) {
      instances.set(node, bindSlidingTrack(node, { document: doc, window: win, sharedContext }));
    }
    for (const sub of node.querySelectorAll?.(TRACK_SEL) || []) {
      if (!instances.has(sub)) instances.set(sub, bindSlidingTrack(sub, { document: doc, window: win, sharedContext }));
    }
  }

  function pruneDisconnected() {
    for (const [el, ctl] of instances) {
      if (!el.isConnected) { ctl.destroy(); instances.delete(el); }
    }
  }

  const onCaptureAction = (ev) => {
    const t = ev.target;
    if (!t?.closest) return;
    if (t.closest('.rail-btn')) { sharedContext.handoff = null; return; }
    const subBtn = t.closest('.shell-subtab[data-subtab-key]');
    if (!subBtn || subBtn.classList.contains('is-sim-locked')) return;
    const subTrack = subBtn.closest('.shell-subtabs-track, [data-shell-subtab-track="1"]');
    const ctl = subTrack && instances.get(subTrack);
    if (!ctl) return;
    const gid = sharedGroupIdOf(subTrack), cur = ctl.getState(), live = ctl.snapshotLive();
    const targetKey = `data-subtab-key:${subBtn.getAttribute('data-subtab-key') || ''}`;
    if (gid && cur && live && cur.key !== targetKey) {
      sharedContext.handoff = { gid, ns: cur.ns, fromKey: cur.key, fromBox: live, at: nowMs(), holdTrack: null, holdCtl: null };
    }
  };
  doc?.addEventListener?.('pointerdown', onCaptureAction, true);
  doc?.addEventListener?.('click', onCaptureAction, true);

  const rootMo = typeof MutationObserver === 'function'
    ? new MutationObserver((records) => {
      let hasRemoved = false;
      for (const r of records) {
        for (const n of r.addedNodes || []) if (n.nodeType === 1) bindNode(n);
        if (r.removedNodes?.length) hasRemoved = true;
      }
      if (hasRemoved) pruneDisconnected();
    })
    : null;
  rootMo?.observe(root, { childList: true, subtree: true });

  const attrMo = (doc?.documentElement && typeof MutationObserver === 'function')
    ? new MutationObserver((records) => {
      if (isSlidingMotionReduced(doc, win)) {
        for (const el of instances.keys()) el.removeAttribute('data-pv-glide-anim');
      } else if (records.some((r) => r.attributeName === 'data-fs')) {
        for (const ctl of instances.values()) ctl.sync({ immediate: true });
      }
    })
    : null;
  attrMo?.observe(doc.documentElement, { attributes: true, attributeFilter: ['data-userfx', 'data-fs'] });

  bindNode(root);

  return {
    bind: (el) => { bindNode(el); return instances.get(el) || null; },
    syncAll: (o) => { for (const ctl of instances.values()) ctl.sync(o); },
    size: () => instances.size,
    destroy() {
      rootMo?.disconnect();
      attrMo?.disconnect();
      doc?.removeEventListener?.('pointerdown', onCaptureAction, true);
      doc?.removeEventListener?.('click', onCaptureAction, true);
      for (const ctl of instances.values()) ctl.destroy();
      instances.clear();
      sharedContext.handoff = null;
    },
  };
}

if (typeof document !== 'undefined' && document.body && !document.documentElement?.hasAttribute('data-pv-glide-manual')) {
  createSlidingIndicatorObserver(document.body);
}
