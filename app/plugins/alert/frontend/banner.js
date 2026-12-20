// 预警页 · 主动顶部提醒横幅与按事件 ID + 时间窗口去重冷却控制器（import 期零 DOM 副作用）。

import { div, el, normalizeStockCode, t8 } from './utils.js';
import { isPlanMuted, isPlanTriggered } from './ruler.js';

export const ALERT_BANNER_ID = 'alert-live-banner';
export const SEEN_STORAGE_KEY = 'v2.alert.bannerCooldowns.v1';
export const STRONG_COOLDOWN_MS = 300000;
export const LIGHT_COOLDOWN_MS = 900000;
export const TODO_COOLDOWN_MS = 600000;
export const FRESH_BOOT_HIT_MS = 90000;
export const STRONG_HIDE_MS = 12000;
export const LIGHT_HIDE_MS = 8000;
const RESUME_MIN_MS = 2500;

export function parseLocalStampMs(str) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(String(str || '').trim());
  if (!m) return null;
  const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4] || 0), Number(m[5] || 0), Number(m[6] || 0));
  const ms = dt.getTime();
  return Number.isFinite(ms) ? ms : null;
}

export function createCooldownTracker({ storage = null, maxEntries = 400 } = {}) {
  const eventMap = new Map(), cooldownMap = new Map();
  const store = storage !== undefined ? storage : null;
  try {
    const raw = store && typeof store.getItem === 'function' ? store.getItem(SEEN_STORAGE_KEY) : null;
    const parsed = raw ? JSON.parse(raw) : null;
    if (parsed && Array.isArray(parsed.events)) parsed.events.forEach(([k, v]) => { if (k) eventMap.set(String(k), Number(v) || 0); });
    if (parsed && Array.isArray(parsed.cooldowns)) parsed.cooldowns.forEach(([k, v]) => { if (k) cooldownMap.set(String(k), Number(v) || 0); });
  } catch (e) { /* ignore storage error */ }

  function persist() {
    if (!store || typeof store.setItem !== 'function') return;
    try {
      store.setItem(SEEN_STORAGE_KEY, JSON.stringify({
        events: [...eventMap.entries()].slice(-maxEntries),
        cooldowns: [...cooldownMap.entries()].slice(-maxEntries),
      }));
    } catch (e) { /* ignore */ }
  }

  function trimMap(m) {
    while (m.size > maxEntries) {
      const first = m.keys().next();
      if (first.done) break;
      m.delete(first.value);
    }
  }

  return {
    eventMap,
    cooldownMap,
    shouldAllow(eventId, cooldownKey, cooldownMs, nowMs = Date.now()) {
      const eid = String(eventId || '').trim(), ckey = String(cooldownKey || '').trim();
      if (!eid) return false;
      if (eventMap.has(eid)) return false;
      if (ckey && cooldownMap.has(ckey)) {
        const prev = Number(cooldownMap.get(ckey)) || 0;
        const win = Number(cooldownMs) >= 0 ? Number(cooldownMs) : STRONG_COOLDOWN_MS;
        if (win > 0 && (nowMs - prev) < win) return false;
      }
      return true;
    },
    record(eventId, cooldownKey, nowMs = Date.now()) {
      const eid = String(eventId || '').trim(), ckey = String(cooldownKey || '').trim();
      if (eid) { eventMap.delete(eid); eventMap.set(eid, nowMs); trimMap(eventMap); }
      if (ckey) { cooldownMap.delete(ckey); cooldownMap.set(ckey, nowMs); trimMap(cooldownMap); }
      persist();
    },
    clear() { eventMap.clear(); cooldownMap.clear(); persist(); },
  };
}

export function createBannerDetectorState() {
  return { initialized: false, trigSet: new Set(), hotSet: new Set(), todoSet: new Set(), groupSig: '' };
}

export function evaluateAlertBannerEvents(data, detectorState, tracker, opts = {}) {
  const d = data || {}, det = detectorState || createBannerDetectorState();
  const nowMs = Number.isFinite(opts.nowMs) ? Number(opts.nowMs) : Date.now();
  const replay = Boolean(opts.replay || d.sim_replay);
  const groupChanged = Boolean(opts.groupChanged);
  const strongCd = Number.isFinite(opts.strongCooldownMs) ? Number(opts.strongCooldownMs) : STRONG_COOLDOWN_MS;
  const lightCd = Number.isFinite(opts.lightCooldownMs) ? Number(opts.lightCooldownMs) : LIGHT_COOLDOWN_MS;
  const todoCd = Number.isFinite(opts.todoCooldownMs) ? Number(opts.todoCooldownMs) : TODO_COOLDOWN_MS;
  const freshBootMs = Number.isFinite(opts.freshBootHitMs) ? Number(opts.freshBootHitMs) : FRESH_BOOT_HIT_MS;

  const nextTrig = new Set(), nextHot = new Set(), nextTodo = new Set(), candidates = [];
  const plans = Array.isArray(d.plans) ? d.plans : [];

  plans.forEach((p) => {
    if (!p || p.exit === 'L1' || isPlanMuted(p)) return;
    const dpId = String(p.dp_id || '').trim(), code = normalizeStockCode(p.code || '');
    if (!dpId) return;
    if (isPlanTriggered(p)) {
      const stamp = String((p.last_hit && p.last_hit.ts) || p.broken_since || p.state_since || p.state || '').trim();
      const trigTok = `${dpId}|${stamp}`;
      nextTrig.add(trigTok);
      const hitMs = parseLocalStampMs(p.last_hit && p.last_hit.ts);
      const freshOnBoot = !det.initialized && hitMs !== null && nowMs >= hitMs && (nowMs - hitMs) <= freshBootMs;
      if ((det.initialized && !det.trigSet.has(trigTok)) || freshOnBoot) {
        candidates.push({
          eventId: `trig:${trigTok}`, cooldownKey: `cd:trig:${dpId}`, cooldownMs: strongCd,
          tier: 'strong', kind: 'triggered', badge: '防线触发', dpId, groupKey: p.code || dpId, code,
          name: p.name || code || '个股',
          title: `${p.name || code || '个股'} · ${p.trigger_desc || p.badge || p.theme || '防线已触发'}`,
          time: t8((p.last_hit && p.last_hit.ts) || d.updated_at || ''),
        });
      }
    } else if (p.lit && p.hot) {
      nextHot.add(dpId);
      if (det.initialized && !det.hotSet.has(dpId)) {
        const distStr = typeof p.dist_pct === 'number' ? `${p.dist_pct > 0 ? '+' : ''}${p.dist_pct.toFixed(1)}%` : '≤1%';
        const bucket = lightCd > 0 ? Math.floor(nowMs / lightCd) : 0;
        candidates.push({
          eventId: `hot:${dpId}:${d.trade_date || ''}:${bucket}`, cooldownKey: `cd:hot:${dpId}`, cooldownMs: lightCd,
          tier: 'light', kind: 'approaching', badge: '逼近防线', dpId, groupKey: p.code || dpId, code,
          name: p.name || code || '个股',
          title: `${p.name || code || '个股'} · 逼近 ${p.trigger_desc || p.badge || '防线'}（距 ${distStr}）`,
          time: t8(d.updated_at || ''),
        });
      }
    }
  });

  const todo = d.todo || {};
  const rawSel = Array.isArray(todo.selected_group_ids) ? todo.selected_group_ids : (Array.isArray(d.todo_group_ids) ? d.todo_group_ids : []);
  const selIds = rawSel.map((x) => String(x || '').trim()).filter(Boolean);
  const nextGroupSig = [...selIds].sort().join(',');

  if (!replay && !todo.sim_sealed && selIds.length > 0) {
    const merged = [
      ...(Array.isArray(todo.alerts) ? todo.alerts : []).map((a) => ({ item: a, text: a && a.message, pfx: 'al' })),
      ...(Array.isArray(todo.todos) ? todo.todos : []).map((t) => ({ item: t, text: t && t.text, pfx: 'td' })),
    ];
    merged.forEach(({ item, text, pfx }) => {
      if (!item || !text) return;
      const code = normalizeStockCode(item.code || item.ts_code || '');
      const cleanTxt = String(text).trim();
      const evId = String(item.event_id || item.id || `todo-${pfx}:${code}:${item.source || ''}:${item.ts || ''}:${cleanTxt.slice(0, 24)}`);
      nextTodo.add(evId);
      if (det.initialized && !groupChanged && det.groupSig === nextGroupSig && !det.todoSet.has(evId)) {
        const grpTag = Array.isArray(item.matched_groups) && item.matched_groups[0] ? `异动·${item.matched_groups[0]}` : '分组异动';
        candidates.push({
          eventId: evId, cooldownKey: `cd:todo:${code || evId}`, cooldownMs: todoCd,
          tier: 'light', kind: 'todo', badge: grpTag, dpId: '', groupKey: code, code,
          name: item.name || code || '分组异动', title: cleanTxt, time: t8(item.ts || todo.updated_at || ''),
        });
      }
    });
  }

  det.initialized = true;
  det.trigSet = nextTrig;
  det.hotSet = nextHot;
  det.todoSet = nextTodo;
  det.groupSig = nextGroupSig;

  if (d.channels && d.channels.page === false) return [];

  const maxBatch = Number.isFinite(opts.maxBatch) && opts.maxBatch > 0 ? Math.floor(opts.maxBatch) : 15;
  candidates.sort((a, b) => (a.tier === 'strong' ? 0 : 1) - (b.tier === 'strong' ? 0 : 1));
  const accepted = [];
  if (tracker) {
    for (const ev of candidates) {
      if (accepted.length >= maxBatch) break;
      if (tracker.shouldAllow(ev.eventId, ev.cooldownKey, ev.cooldownMs, nowMs)) {
        tracker.record(ev.eventId, ev.cooldownKey, nowMs);
        accepted.push(ev);
      }
    }
    return accepted;
  }
  return candidates.slice(0, maxBatch);
}

export function createAlertBannerController({ onLocate, onOpenKline } = {}) {
  let bannerEl = null, queue = [], idx = 0, hideTimer = null, hideDeadline = 0, remainMs = 0, destroyed = false;

  const clearTimer = () => { if (hideTimer !== null) { clearTimeout(hideTimer); hideTimer = null; } };

  function syncOffset() {
    if (!bannerEl || typeof document === 'undefined' || typeof document.getElementById !== 'function') return;
    let offset = 0;
    ['news-live-banner', 'dragon-live-banner'].forEach((id) => {
      const n = document.getElementById(id);
      if (n && !n.hidden) offset += Math.ceil(n.offsetHeight || (n.getBoundingClientRect && n.getBoundingClientRect().height) || 52) + 8;
    });
    bannerEl.style.marginTop = offset > 0 ? `${offset}px` : '';
  }

  function hide() {
    clearTimer();
    queue = []; idx = 0;
    if (bannerEl) { bannerEl.hidden = true; bannerEl.textContent = ''; bannerEl.classList.remove('is-paused'); }
  }

  function advanceOrHide() {
    clearTimer();
    if (queue.length <= 1) return hide();
    queue.splice(idx, 1);
    if (idx >= queue.length) idx = 0;
    renderCurrent(true);
  }

  function armHide(ms, resetProg) {
    clearTimer();
    const dur = Math.max(RESUME_MIN_MS, Number(ms) || LIGHT_HIDE_MS);
    remainMs = dur; hideDeadline = Date.now() + dur;
    if (bannerEl) {
      bannerEl.classList.remove('is-paused');
      if (resetProg && bannerEl.style && typeof bannerEl.style.setProperty === 'function') {
        bannerEl.style.setProperty('--al-bn-dur', `${dur}ms`);
      }
    }
    hideTimer = setTimeout(advanceOrHide, dur);
  }

  function ensureBannerEl() {
    if (bannerEl || destroyed || typeof document === 'undefined' || !document.body) return bannerEl;
    const existing = typeof document.getElementById === 'function' ? document.getElementById(ALERT_BANNER_ID) : null;
    if (existing && existing.parentNode) existing.remove();
    bannerEl = el('div', 'al-bn-wrap', null, { id: ALERT_BANNER_ID, hidden: true, role: 'status', 'aria-live': 'polite' });
    bannerEl.setAttribute('data-un', '1');
    bannerEl.addEventListener('mouseenter', () => {
      if (!bannerEl || bannerEl.hidden) return;
      if (hideTimer !== null) { clearTimer(); remainMs = Math.max(RESUME_MIN_MS, hideDeadline - Date.now()); }
      bannerEl.classList.add('is-paused');
    });
    bannerEl.addEventListener('mouseleave', () => {
      if (!bannerEl || bannerEl.hidden || hideTimer !== null) return;
      armHide(remainMs || LIGHT_HIDE_MS, false);
    });
    bannerEl.addEventListener('click', (ev) => {
      const btnNode = ev.target && ev.target.closest ? ev.target.closest('[data-al-bn]') : null;
      if (!btnNode) return;
      const act = btnNode.dataset.alBn, cur = queue[idx] || queue[0];
      if (act === 'close') { ev.stopPropagation(); hide(); return; }
      if (act === 'next' && queue.length > 1) { ev.stopPropagation(); idx = (idx + 1) % queue.length; renderCurrent(false); return; }
      if (act === 'locate' && cur) {
        ev.stopPropagation();
        if (typeof onLocate === 'function') onLocate(cur);
        advanceOrHide();
        return;
      }
      if (act === 'kline' && cur && cur.code) {
        if (typeof onOpenKline === 'function') onOpenKline(cur);
        advanceOrHide();
      }
    });
    document.body.appendChild(bannerEl);
    return bannerEl;
  }

  function renderCurrent(resetTimer = true) {
    const host = ensureBannerEl();
    const cur = queue[idx] || null;
    if (!host || !cur) return hide();
    syncOffset();
    host.textContent = '';
    const isStrong = cur.tier === 'strong';
    const bar = div(`al-bn-bar ${isStrong ? 'is-strong' : 'is-light'}`);
    const meta = div('al-bn-meta');
    meta.append(
      el('span', `al-bn-badge ${isStrong ? 'is-strong' : 'is-light'}`, `${isStrong ? '🚨 ' : '⚡ '}${cur.badge}`),
      el('span', 'al-bn-time', cur.time || '--:--'),
    );
    const titleBtn = el('button', 'al-bn-title', cur.title || '', {
      type: 'button', title: '点击定位对应预警卡片或异动条目', data: { alBn: 'locate' },
    });
    const ops = div('al-bn-ops');
    if (queue.length > 1) {
      ops.append(el('button', 'al-bn-btn', `${idx + 1}/${queue.length} ▸`, { type: 'button', title: '切换本批下一条提醒', data: { alBn: 'next' } }));
    }
    ops.append(el('button', 'al-bn-btn is-pri', cur.kind === 'todo' ? '定位异动' : '定位卡片', { type: 'button', data: { alBn: 'locate' } }));
    if (cur.code) {
      ops.append(el('button', 'al-bn-btn', '看K线', {
        type: 'button', title: `打开 ${cur.name || cur.code} K线`,
        data: { alBn: 'kline', openKline: cur.code, openName: cur.name || cur.code },
      }));
    }
    ops.append(el('button', 'al-bn-x', '×', { type: 'button', title: '关闭横幅', 'aria-label': '关闭提醒横幅', data: { alBn: 'close' } }));
    const prog = div('al-bn-prog', null, { 'aria-hidden': 'true' });
    prog.append(el('span', 'al-bn-prog-bar'));
    bar.append(meta, titleBtn, ops, prog);
    host.append(bar);
    host.hidden = false;
    if (resetTimer) armHide(isStrong ? STRONG_HIDE_MS : LIGHT_HIDE_MS, true);
  }

  function show(events) {
    if (destroyed || !Array.isArray(events) || !events.length) return false;
    const seenIds = new Set(queue.map((x) => x.eventId));
    const incoming = events.filter((x) => x && x.eventId && !seenIds.has(x.eventId));
    if (!incoming.length && queue.length) return true;
    const merged = [...queue, ...incoming];
    merged.sort((a, b) => (a.tier === 'strong' ? 0 : 1) - (b.tier === 'strong' ? 0 : 1));
    queue = merged.slice(0, 15);
    idx = 0;
    renderCurrent(true);
    return true;
  }

  function destroy() {
    destroyed = true;
    clearTimer();
    if (bannerEl) { try { bannerEl.remove(); } catch (e) { /* ignore */ } bannerEl = null; }
  }

  return { show, hide, advanceOrHide, destroy, getActive: () => queue[idx] || null, getQueue: () => queue.slice() };
}
