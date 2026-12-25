// app/plugins/agent_arena/frontend/spectate_multi_bubbles.js · 多宠观战双层播报：头顶气泡栈（≤2 条，关键交易更久）× 全场/仅当前聚合与 `${agent_id}:${seq}` 复合去重
import { esc } from '../../../web/shared/format.js';

export const MAX_OVERHEAD_BUBBLES = 2;
export const PREV_OVERHEAD_MAX_CHARS = 32;
export const CUR_OVERHEAD_THOUGHT_CHARS = 56;
export const CUR_OVERHEAD_DETAIL_CHARS = 36;
export const KEY_TRADE_HOLD_FACTOR = 2.25; // 默认 8000ms → 关键交易 18000ms
export const KEY_TRADE_RE = /买|卖|成交|止盈|止损|条件单触发|越界/;
export const KEY_TRADE_EVENTS = new Set(['COND_TRIGGER', 'PLAN_BREACH']);
export const BUBBLE_SCOPE_ALL = 'all';
export const BUBBLE_SCOPE_CURRENT = 'current';
const SELF_PET_KEY = 'self';
const MAX_SEEN_KEYS = 240;

export function bubblePetId(b) {
  return String(b?.agent_id || SELF_PET_KEY);
}

function hashSummary(text) {
  let h = 5381;
  const s = String(text || '');
  for (let i = 0; i < s.length; i += 1) h = ((h * 33) ^ s.charCodeAt(i)) >>> 0;
  return h.toString(36);
}

export function bubbleKey(b) {
  const pet = bubblePetId(b);
  const seq = b?.seq;
  if (seq !== undefined && seq !== null && String(seq).trim() !== '') return `${pet}:${String(seq)}`;
  const summary = [b?.event_type, b?.trade_date, b?.sim_time, b?.ts_code, b?.kind, b?.icon, String(b?.thought || b?.detail || '').slice(0, 48)]
    .map((x) => String(x || '')).join('|');
  if (!summary.replace(/\|/g, '')) return '';
  return `${pet}:~${hashSummary(summary)}`;
}

export function isKeyTradeBubble(b) {
  if (KEY_TRADE_RE.test(String(b?.kind || ''))) return true;
  return KEY_TRADE_EVENTS.has(String(b?.event_type || '').toUpperCase());
}

export function resolveBubbleHoldMs(b, baseHoldMs = 8000) {
  const base = Number(baseHoldMs) > 0 ? Number(baseHoldMs) : 8000;
  return isKeyTradeBubble(b) ? Math.round(base * KEY_TRADE_HOLD_FACTOR) : base;
}

export function enrichBubbleItem(it, model) {
  if (!it || typeof it !== 'object' || Array.isArray(it)) return null;
  const m = model && typeof model === 'object' ? model : {};
  if (String(it.kind || '').toLowerCase() === 'system' || String(it.source || '').toLowerCase() === 'system') return { ...it };
  const isOther = Boolean(it.agent_id && m.agentId && String(it.agent_id) !== String(m.agentId));
  const peers = Array.isArray(m.peerReplays) ? m.peerReplays : [];
  const peer = it.agent_id ? peers.find((p) => p && String(p.agent_id || '') === String(it.agent_id)) : null;
  return {
    ...it,
    agent_id: it.agent_id || m.agentId || '',
    agent_name: it.agent_name || (isOther ? (peer?.name || peer?.agent_name || '') : (m.agentName || '')),
    chibi_skin: it.chibi_skin || (isOther ? (peer?.chibi_skin || '') : (m.chibiSkin || '')),
    theme_color: it.theme_color || (isOther ? (peer?.theme_color || '') : (m.themeColor || '')),
  };
}

export function filterBubblesByScope(bubbles, scope, currentAgentId) {
  const list = Array.isArray(bubbles) ? bubbles : [];
  if (scope !== BUBBLE_SCOPE_CURRENT) return list.slice();
  const cur = String(currentAgentId || '');
  return list.filter((b) => !b?.agent_id || String(b.agent_id) === cur);
}

function clipText(raw, limit) {
  const s = String(raw || '').trim();
  return s.length > limit ? `${s.slice(0, limit)}…` : s;
}

export function buildOverheadStackHtml(stack, opts = {}) {
  const list = (Array.isArray(stack) ? stack : []).filter((b) => b && typeof b === 'object').slice(0, MAX_OVERHEAD_BUBBLES);
  if (!list.length) return '';
  const isPeer = Boolean(opts.isPeer);
  const renderOne = (b, prev) => {
    const toneCls = b.tone === 'up' ? ' is-up' : (b.tone === 'down' ? ' is-down' : (b.tone === 'warn' ? ' is-warn' : ''));
    const txt = prev
      ? esc(clipText(b.thought || b.detail || b.kind || '', PREV_OVERHEAD_MAX_CHARS))
      : (b.thought
          ? `“${esc(clipText(b.thought, CUR_OVERHEAD_THOUGHT_CHARS))}”`
          : esc(clipText(b.detail || b.kind || '', CUR_OVERHEAD_DETAIL_CHARS)));
    const kBtn = (!prev && b.ts_code)
      ? ` <button type="button" class="aa-sp-stk" data-sp-kline="${esc(b.ts_code)}" data-sp-kname="${esc(b.stock_name || b.ts_code)}">${esc(b.stock_name || b.ts_code)}</button>`
      : '';
    const cls = `aa-sp-overhead${isPeer ? ' is-peer' : ''}${prev ? ' is-prev' : ''}${toneCls}`;
    return `<div class="${cls}" data-sp-bub-key="${esc(bubbleKey(b))}">${esc(b.icon || '🔭')} ${txt}${kBtn}</div>`;
  };
  // 旧条在上、最新条在最下紧贴宠物头顶（尖角直接指向宠物）
  return list.slice(1).map((b) => renderOne(b, true)).join('') + renderOne(list[0], false);
}

export function createMultiBubbleStore(opts = {}) {
  const setTimer = opts.setTimer || ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = opts.clearTimer || ((id) => clearTimeout(id));
  const baseHoldMs = Number(opts.holdMs) > 0 ? Number(opts.holdMs) : 8000;
  const maxKeep = Number(opts.maxKeep) > 0 ? Number(opts.maxKeep) : 48;
  const seenLimit = Number(opts.seenLimit) > 0 ? Number(opts.seenLimit) : MAX_SEEN_KEYS;
  let list = [];
  let byPet = {};
  const timers = new Map();
  const seen = new Set();

  function touchSeen(key) {
    seen.delete(key);
    seen.add(key);
    while (seen.size > seenLimit) seen.delete(seen.values().next().value);
  }

  function removeKey(key) {
    const before = list.length;
    list = list.filter((b) => bubbleKey(b) !== key);
    let changed = list.length !== before;
    for (const aid of Object.keys(byPet)) {
      const arr = byPet[aid] || [];
      const next = arr.filter((b) => bubbleKey(b) !== key);
      if (next.length !== arr.length) {
        changed = true;
        if (next.length) byPet[aid] = next; else delete byPet[aid];
      }
    }
    return changed;
  }

  function push(items, model) {
    if (!Array.isArray(items) || !items.length) return false;
    let changed = false;
    for (const raw of items) {
      const it = enrichBubbleItem(raw, model);
      if (!it) continue;
      const key = bubbleKey(it);
      if (!key) continue;
      if (timers.has(key)) { touchSeen(key); continue; }
      if (seen.has(key)) { touchSeen(key); continue; }
      touchSeen(key);
      list.push(it);
      while (list.length > maxKeep) list.shift();
      const aid = it.agent_id ? String(it.agent_id) : '';
      if (aid) byPet[aid] = [it, ...(byPet[aid] || [])].slice(0, MAX_OVERHEAD_BUBBLES);
      const tid = setTimer(() => {
        timers.delete(key);
        const expired = removeKey(key);
        if (expired) opts.onExpire?.(key);
      }, resolveBubbleHoldMs(it, baseHoldMs));
      timers.set(key, tid);
      changed = true;
    }
    return changed;
  }

  function dismiss(key) {
    const k = String(key ?? '');
    if (timers.has(k)) { clearTimer(timers.get(k)); timers.delete(k); }
    return removeKey(k);
  }

  function clear() {
    for (const tid of timers.values()) clearTimer(tid);
    timers.clear();
    seen.clear();
    list = [];
    byPet = {};
  }

  return {
    push, dismiss, clear,
    list: () => list.slice(),
    petStacks: () => byPet,
    count: () => list.length,
  };
}
