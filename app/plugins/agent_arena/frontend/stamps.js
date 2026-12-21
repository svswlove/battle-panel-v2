// app/plugins/agent_arena/frontend/stamps.js · 小鱼干/木鱼飘字动画与防抖批量提交辅助
import { WOODFISH_ICON_SVG } from './homework.js?v=0.9.2';

export function spawnFloatPop(layer, ev, btn, action, popTimers, isUnmountedFn) {
  if (!layer || isUnmountedFn()) return;
  const rect = btn.getBoundingClientRect();
  const jitterX = Math.round((Math.random() - 0.5) * 36);
  const x = (ev && ev.clientX ? ev.clientX : rect.left + rect.width / 2) + jitterX;
  const y = (ev && ev.clientY ? ev.clientY : rect.top) - 10;
  const el = document.createElement('span');
  el.className = `aa-float-pop ${action === 'gem' ? 'is-gem' : 'is-mistake'}`;
  el.innerHTML = action === 'gem' ? '<span>🐟</span><span>+1</span>' : `${WOODFISH_ICON_SVG}<span>+1</span>`;
  el.style.left = `${x}px`;
  el.style.top = `${y}px`;
  layer.appendChild(el);
  let done = false;
  const cleanup = () => {
    if (done) return;
    done = true;
    el.remove();
  };
  let usedWaapi = false;
  try {
    const fxSlow = getComputedStyle(document.documentElement).getPropertyValue('--fx-slow').trim();
    const reduced = !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if ((fxSlow === '0ms' || fxSlow === '0s' || fxSlow === '0') && !reduced && typeof el.animate === 'function') {
      const anim = el.animate(
        [
          { opacity: 1, transform: 'translate(-50%, 0) scale(.92)' },
          { opacity: 1, transform: 'translate(-50%, -14px) scale(1.08)', offset: 0.25 },
          { opacity: 0, transform: 'translate(-50%, -44px) scale(.96)' },
        ],
        { duration: 720, easing: 'ease-out', fill: 'forwards' },
      );
      anim.onfinish = cleanup;
      usedWaapi = true;
    }
  } catch {}
  if (!usedWaapi) el.addEventListener('animationend', cleanup, { once: true });
  const tid = setTimeout(() => {
    popTimers.delete(tid);
    cleanup();
  }, 1000);
  popTimers.add(tid);
}

export async function commitStampBatch(hostObj, entry, emitToast, fireAndForget = false) {
  if (!entry || !entry.agentId || !entry.count) return;
  try {
    const res = await hostObj._runSilent(() => hostObj._ctx.api.post(`/seats/${encodeURIComponent(entry.agentId)}/coach`, {
      action: entry.action,
      text: entry.text,
      ts_code: entry.ts_code,
      ref_event_ts: entry.ref_event_ts,
      count: entry.count,
    }));
    if (fireAndForget || hostObj._unmounted) return;
    if (entry.action === 'gem') {
      hostObj._fishDelta = Math.max(0, hostObj._fishDelta - entry.count);
    } else {
      hostObj._woodfishDelta = Math.max(0, hostObj._woodfishDelta - entry.count);
    }
    if (entry.agentId === hostObj._activeId) {
      const cap = res?.soul_capsule;
      if (cap && typeof cap === 'object') {
        if (hostObj._state) hostObj._state.soul_capsule = cap;
        if (!hostObj._homework) hostObj._homework = { items: [], summary: {}, coaching: [] };
        hostObj._homework.top_gems = Array.isArray(cap.top_gems) ? cap.top_gems : (hostObj._homework.top_gems || []);
        hostObj._homework.top_mistakes = Array.isArray(cap.top_mistakes) ? cap.top_mistakes : (hostObj._homework.top_mistakes || []);
        hostObj._homework.fish_count = Number(cap.fish_count ?? hostObj._homework.fish_count ?? 0);
        hostObj._homework.woodfish_count = Number(cap.woodfish_count ?? hostObj._homework.woodfish_count ?? 0);
      }
      if (res?.item && typeof res.item === 'object') {
        if (!hostObj._homework) hostObj._homework = { items: [], summary: {}, coaching: [] };
        const prev = Array.isArray(hostObj._homework.coaching) ? hostObj._homework.coaching : [];
        const filtered = prev.filter((c) => !c || String(c.id || '') !== String(res.item.id || ''));
        hostObj._homework.coaching = [res.item, ...filtered].slice(0, 30);
      }
      hostObj._patchHomeworkTail();
    }
    emitToast(
      entry.action === 'gem'
        ? (entry.count > 1 ? `🐟 连赏 ${entry.count} 条小鱼干，已记入绝学胶囊！` : '🐟 已赏小鱼干并写入绝学胶囊！')
        : (entry.count > 1 ? `🔔 功德+${entry.count}！连敲 ${entry.count} 下木鱼，已记入错题胶囊！` : '🔔 功德+1！已敲木鱼并记入错题胶囊！'),
    );
  } catch (err) {
    if (entry.action === 'gem') {
      hostObj._fishDelta = Math.max(0, hostObj._fishDelta - entry.count);
    } else {
      hostObj._woodfishDelta = Math.max(0, hostObj._woodfishDelta - entry.count);
    }
    if (!fireAndForget && !hostObj._unmounted) {
      hostObj._patchHomeworkTail();
      emitToast(`批改提交失败：${err?.message || err}`);
    }
  }
}

export function enqueueStampClick(card, ev, stampBtn, emitToast) {
  const action = stampBtn.getAttribute('data-aa-stamp');
  const text = stampBtn.getAttribute('data-aa-text') || '';
  const ts_code = stampBtn.getAttribute('data-aa-code') || '';
  const ref_event_ts = stampBtn.getAttribute('data-aa-ref') || '';
  card._spawnFloatPop(ev, stampBtn, action);
  card._bumpCounterDom(action);
  const key = `${card._activeId}|${action}|${ts_code}|${ref_event_ts}|${text}`;
  const prev = card._stampBatches.get(key) || { agentId: card._activeId, action, text, ts_code, ref_event_ts, count: 0, timer: null };
  prev.count += 1;
  if (prev.timer) clearTimeout(prev.timer);
  prev.timer = setTimeout(() => {
    card._stampBatches.delete(key);
    commitStampBatch(card, prev, emitToast, false);
  }, 450);
  card._stampBatches.set(key, prev);
}
