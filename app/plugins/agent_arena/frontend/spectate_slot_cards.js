// app/plugins/agent_arena/frontend/spectate_slot_cards.js · 右上角按宠固定一席播报卡（同单合并、关键交易防顶、折叠近期动态、增量 DOM 防闪烁）
import { esc } from '../../../web/shared/format.js';
import { renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { bubbleKey, filterBubblesByScope, isKeyTradeBubble } from './spectate_multi_bubbles.js?v=0.9.2';

export const SYSTEM_SLOT_PREFIX = '__sys__:';
export const MAX_SLOT_CARDS = 8;
const SUBMIT_KINDS = new Set(['拍板买入', '果断卖出']);
const FILL_KINDS = new Set(['买入成交', '卖出落袋']);
const FILL_PX_RE = /@\s*¥?\s*([0-9]+(?:\.[0-9]+)?)/;
const STOP_1R_RE = /1R止损\s*¥?\s*[0-9]+(?:\.[0-9]+)?/;
const QTY_RE = /([0-9]+\s*股)/;

export function isSystemBubble(b) {
  if (!b || typeof b !== 'object') return false;
  const kind = String(b.kind || '').toLowerCase();
  const src = String(b.source || '').toLowerCase();
  return kind === 'system' || src === 'system' || !String(b.agent_id || '').trim();
}

export function isOrderSubmitBubble(b) {
  if (!b || typeof b !== 'object') return false;
  const kind = String(b.kind || '').trim();
  if (/条件单/.test(kind)) return false;
  if (SUBMIT_KINDS.has(kind)) return true;
  return String(b.event_type || '').toUpperCase() === 'ORDER_SUBMIT';
}

export function isOrderFillBubble(b) {
  if (!b || typeof b !== 'object') return false;
  const kind = String(b.kind || '').trim();
  if (FILL_KINDS.has(kind)) return true;
  return String(b.event_type || '').toUpperCase() === 'ORDER_FILL';
}

export function inferOrderSide(b) {
  const raw = String(b?.side || '').toUpperCase();
  if (raw === 'SELL' || raw === 'BUY') return raw;
  const txt = `${String(b?.kind || '')} ${String(b?.detail || '')}`;
  if (/卖出|落袋/.test(txt) || b?.tone === 'down') return 'SELL';
  return 'BUY';
}

function extractOrderId(b) {
  return String(b?.order_id || b?.orderId || '').trim();
}

function extractFillPriceTag(fill) {
  const numPx = Number(fill?.avg_price ?? fill?.fill_price ?? fill?.price);
  if (Number.isFinite(numPx) && numPx > 0) return `@ ¥${numPx.toFixed(2)}`;
  const m = FILL_PX_RE.exec(`${String(fill?.detail || '')} ${String(fill?.price_pill || '')}`);
  return m ? `@ ¥${Number(m[1]).toFixed(2)}` : '';
}

function extractStop1rTag(sub) {
  const m = STOP_1R_RE.exec(`${String(sub?.price_pill || '')} ${String(sub?.detail || '')}`);
  if (m) return m[0].replace(/\s+/g, ' ').trim();
  const sl = Number(sub?.stop_loss_1r ?? sub?.stopLoss1r);
  return Number.isFinite(sl) && sl > 0 ? `1R止损 ¥${sl.toFixed(2)}` : '';
}

function extractQtyTag(fill, sub) {
  const qNum = Number(fill?.qty ?? sub?.qty);
  if (Number.isFinite(qNum) && qNum > 0) return `${Math.round(qNum)}股`;
  const m = QTY_RE.exec(`${String(fill?.detail || '')} ${String(fill?.price_pill || '')} ${String(sub?.price_pill || '')}`);
  return m ? m[1].replace(/\s+/g, '') : '';
}

function hmToMins(hm) {
  const d = String(hm || '').replace(/\D/g, '');
  if (d.length < 4) return null;
  const h = Number(d.slice(0, 2));
  const m = Number(d.slice(2, 4));
  return (Number.isFinite(h) && Number.isFinite(m)) ? (h * 60 + m) : null;
}

export function canMergeOrderPair(sub, fill) {
  if (!isOrderSubmitBubble(sub) || !isOrderFillBubble(fill)) return false;
  const aidA = String(sub.agent_id || '').trim();
  const aidB = String(fill.agent_id || '').trim();
  if (aidA && aidB && aidA !== aidB) return false;
  const oidA = extractOrderId(sub);
  const oidB = extractOrderId(fill);
  if (oidA && oidB) return oidA === oidB;
  if (inferOrderSide(sub) !== inferOrderSide(fill)) return false;
  const codeA = String(sub.ts_code || sub.stock_name || '').trim();
  const codeB = String(fill.ts_code || fill.stock_name || '').trim();
  if (!codeA || !codeB || codeA !== codeB) return false;
  const tdA = String(sub.trade_date || '').trim();
  const tdB = String(fill.trade_date || '').trim();
  if (tdA && tdB && tdA !== tdB) return false;
  const qSub = extractQtyTag(sub, null);
  const qFill = extractQtyTag(fill, null);
  if (qSub && qFill && qSub !== qFill) return false;
  const mSub = hmToMins(sub.sim_time);
  const mFill = hmToMins(fill.sim_time);
  if (mSub === null || mFill === null) return false;
  return mFill >= mSub && (mFill - mSub) <= 60;
}

export function mergeOrderPair(sub, fill) {
  const side = inferOrderSide(fill || sub);
  const fillPxTag = extractFillPriceTag(fill);
  const stop1rTag = side === 'BUY' ? extractStop1rTag(sub) : '';
  const qtyTag = extractQtyTag(fill, sub);
  const subKey = bubbleKey(sub);
  const fillKey = bubbleKey(fill);
  const mergedKeys = Array.from(new Set([...(sub._mergedKeys || [subKey]), ...(fill._mergedKeys || [fillKey])].filter(Boolean)));
  const pillParts = [qtyTag, fillPxTag ? `成交 ${fillPxTag.replace(/^@\s*/, '')}` : '', stop1rTag].filter(Boolean);
  const subThought = String(sub.thought || '').trim();
  const fillThought = String(fill.thought || '').trim();
  const subDetail = String(sub.detail || '').trim();
  const primaryThought = subThought || fillThought || subDetail;
  const extraThesis = (subDetail && subDetail !== primaryThought) ? subDetail : '';
  return {
    ...sub,
    ...fill,
    event_type: 'ORDER_FILL',
    seq: fill.seq ?? sub.seq,
    icon: fill.icon || (side === 'SELL' ? '💰' : '✅'),
    kind: fill.kind || (side === 'SELL' ? '卖出落袋' : '买入成交'),
    tone: fill.tone || sub.tone || (side === 'SELL' ? 'down' : 'up'),
    sim_time: fill.sim_time || sub.sim_time || '',
    ts_code: fill.ts_code || sub.ts_code || '',
    stock_name: fill.stock_name || sub.stock_name || '',
    thought: primaryThought,
    detail: extraThesis || (!primaryThought && !pillParts.length ? String(fill.detail || '').trim() : ''),
    price_pill: pillParts.join(' · ') || String(fill.price_pill || sub.price_pill || ''),
    fill_price_tag: fillPxTag,
    blind_translated: Boolean(sub.blind_translated || fill.blind_translated),
    _mergedKeys: mergedKeys,
    _arrivalIdx: Math.max(Number(sub._arrivalIdx) || 0, Number(fill._arrivalIdx) || 0),
  };
}

export function mergeSamePetOrderBubbles(items) {
  const out = [];
  for (const raw of (Array.isArray(items) ? items : [])) {
    if (!raw || typeof raw !== 'object') continue;
    let merged = false;
    if (isOrderFillBubble(raw)) {
      for (let i = out.length - 1; i >= 0; i -= 1) {
        if (canMergeOrderPair(out[i], raw)) {
          out[i] = mergeOrderPair(out[i], raw);
          merged = true;
          break;
        }
      }
    } else if (isOrderSubmitBubble(raw)) {
      for (let i = out.length - 1; i >= 0; i -= 1) {
        if (canMergeOrderPair(raw, out[i])) {
          out[i] = mergeOrderPair(raw, out[i]);
          merged = true;
          break;
        }
      }
    }
    if (!merged) out.push({ ...raw, _mergedKeys: raw._mergedKeys || [bubbleKey(raw)].filter(Boolean) });
  }
  return out;
}

function pickPrimaryAndExtras(mergedItems) {
  if (!mergedItems.length) return { primary: null, extraItems: [] };
  let primaryIdx = mergedItems.length - 1;
  for (let i = mergedItems.length - 1; i >= 0; i -= 1) {
    if (isKeyTradeBubble(mergedItems[i])) {
      primaryIdx = i;
      break;
    }
  }
  const primary = mergedItems[primaryIdx];
  const extraItems = [];
  for (let i = mergedItems.length - 1; i >= 0; i -= 1) {
    if (i !== primaryIdx) extraItems.push(mergedItems[i]);
  }
  return { primary, extraItems };
}

function compareSlotRecencyDesc(a, b) {
  if (a.latestDate !== b.latestDate) return b.latestDate.localeCompare(a.latestDate);
  if (a.latestHm !== b.latestHm) return b.latestHm.localeCompare(a.latestHm);
  return b.latestArrival - a.latestArrival;
}

export function buildSpectateSlotCards(bubbles, opts = {}) {
  const scope = opts.scope || 'all';
  const curAid = String(opts.currentAgentId || '');
  const expandedSlots = opts.expandedSlots instanceof Set ? opts.expandedSlots : new Set();
  const maxSlots = Number(opts.maxSlots) > 0 ? Number(opts.maxSlots) : MAX_SLOT_CARDS;
  const scoped = filterBubblesByScope(bubbles, scope, curAid);
  const groups = new Map();

  scoped.forEach((b, idx) => {
    if (!b || typeof b !== 'object') return;
    const bKey = bubbleKey(b);
    if (!bKey) return;
    const sys = isSystemBubble(b);
    const slotKey = sys ? `${SYSTEM_SLOT_PREFIX}${bKey}` : String(b.agent_id).trim();
    if (!groups.has(slotKey)) groups.set(slotKey, { slotKey, isSystem: sys, rawItems: [] });
    groups.get(slotKey).rawItems.push({ ...b, _arrivalIdx: idx });
  });

  const slots = [];
  for (const grp of groups.values()) {
    const mergedItems = grp.isSystem
      ? grp.rawItems.map((x) => ({ ...x, _mergedKeys: [bubbleKey(x)].filter(Boolean) }))
      : mergeSamePetOrderBubbles(grp.rawItems);
    const { primary, extraItems } = pickPrimaryAndExtras(mergedItems);
    if (!primary) continue;
    const allKeys = Array.from(new Set(mergedItems.flatMap((x) => x._mergedKeys || [bubbleKey(x)]).filter(Boolean)));
    const newestRaw = grp.rawItems[grp.rawItems.length - 1];
    const primaryKey = bubbleKey(primary);
    const expanded = extraItems.length > 0 && expandedSlots.has(grp.slotKey);
    const eventSig = [
      primaryKey,
      primary.kind || '',
      primary.fill_price_tag || '',
      primary.thought || '',
      primary.detail || '',
      primary.price_pill || '',
      extraItems.map((e) => bubbleKey(e)).join(','),
    ].join('|');
    slots.push({
      slotKey: grp.slotKey,
      agentId: grp.isSystem ? '' : grp.slotKey,
      isSystem: grp.isSystem,
      primary,
      primaryKey,
      extraItems,
      allKeys,
      expanded,
      eventSig,
      latestDate: String(newestRaw?.trade_date || ''),
      latestHm: String(newestRaw?.sim_time || ''),
      latestArrival: Number(newestRaw?._arrivalIdx) || 0,
    });
  }

  slots.sort(compareSlotRecencyDesc);
  return slots.slice(0, maxSlots);
}

export function buildSpectateSlotCardInnerHtml(slot) {
  const b = slot.primary || {};
  const stkBtn = b.ts_code
    ? `<button type="button" class="aa-sp-stk" data-sp-kline="${esc(b.ts_code)}" data-sp-kname="${esc(b.stock_name || b.ts_code)}">${esc(b.stock_name || b.ts_code)}</button>`
    : '';
  const blindTag = b.blind_translated ? '<span class="aa-badge is-sleeping">🕶️ 盲测还原</span>' : '';
  const fillTag = b.fill_price_tag ? `<span class="aa-sp-bub-fill">${esc(b.fill_price_tag)}</span>` : '';
  const mainTxt = b.thought ? `“${esc(b.thought)}”` : esc(b.detail || '');
  const subTxt = (b.thought && b.detail && b.detail !== b.thought) ? esc(b.detail) : '';
  const pillTxt = b.price_pill ? `<span class="aa-mono">${esc(b.price_pill)}</span>` : '';
  const hasOwner = !slot.isSystem && Boolean(b.agent_name || b.chibi_skin || b.agent_id);
  const ownerHtml = hasOwner
    ? `<span class="aa-sp-bub-pet" title="${esc(b.agent_name || b.agent_id || '')}">${renderPetAvatarImg(resolveChibiSkinId(b.chibi_skin || '', { agent_id: b.agent_id || '', name: b.agent_name || '' }), { size: 18 })}${b.agent_name ? `<span class="aa-sp-bub-pname">${esc(b.agent_name)}</span>` : ''}</span>`
    : '';
  const extras = Array.isArray(slot.extraItems) ? slot.extraItems : [];
  const moreBtn = extras.length
    ? `<button type="button" class="aa-sp-bub-more" data-sp-slot-toggle="${esc(slot.slotKey)}" aria-expanded="${slot.expanded ? 'true' : 'false'}">${slot.expanded ? '▴ 收起' : '▾'} 另有 ${extras.length} 条近期动态</button>`
    : '';
  const histHtml = (slot.expanded && extras.length)
    ? `<div class="aa-sp-bub-hist">${extras.map((item) => {
        const iStk = item.ts_code
          ? `<button type="button" class="aa-sp-stk" data-sp-kline="${esc(item.ts_code)}" data-sp-kname="${esc(item.stock_name || item.ts_code)}">${esc(item.stock_name || item.ts_code)}</button>`
          : '';
        const iTxt = esc(String(item.thought || item.detail || '').slice(0, 44));
        const iFill = item.fill_price_tag ? ` <span class="aa-mono">${esc(item.fill_price_tag)}</span>` : '';
        return `<div class="aa-sp-bub-hrow"><span class="aa-mono">${esc(item.sim_time || '--:--')}</span><span>${esc(item.icon || '🔭')}</span><b>${esc(item.kind || '动态')}${iFill}</b>${iStk}${iTxt ? `<span class="aa-sp-bub-htxt">${iTxt}</span>` : ''}</div>`;
      }).join('')}</div>`
    : '';

  return `<div class="aa-sp-bub-hd">${ownerHtml}<span>${esc(b.icon || '🤖')}</span><span class="aa-sp-bub-kind">${esc(b.kind || 'AI 动态')}</span>${fillTag}${stkBtn}${blindTag}<span class="aa-sp-bub-tm">${esc(b.sim_time || '')}</span><button type="button" class="aa-sp-bub-x" data-sp-dismiss="${esc(slot.primaryKey)}" data-sp-dismiss-slot="${esc(slot.slotKey)}" aria-label="关闭播报卡">✕</button></div>${mainTxt ? `<div class="aa-sp-bub-thought">${mainTxt}</div>` : ''}${(subTxt || pillTxt) ? `<div class="aa-sp-bub-det">${subTxt}${subTxt && pillTxt ? ' · ' : ''}${pillTxt}</div>` : ''}${moreBtn}${histHtml}`;
}

export function createSpectateSlotCardsController(opts = {}) {
  const doc = opts.doc !== undefined ? opts.doc : (typeof document !== 'undefined' ? document : null);
  const setTimer = opts.setTimer || ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = opts.clearTimer || ((id) => clearTimeout(id));
  const mounted = new Map();
  const expandedSlots = new Set();
  const mergedFillMemory = new Map();
  let currentSlots = [];

  function toneClassOf(tone) {
    return tone === 'up' ? ' is-up' : (tone === 'down' ? ' is-down' : (tone === 'warn' ? ' is-warn' : ''));
  }

  function hydrateWithFillMemory(bubbles) {
    const liveKeys = new Set();
    const list = (Array.isArray(bubbles) ? bubbles : []).map((b) => {
      const k = bubbleKey(b);
      if (k) liveKeys.add(k);
      if (k && mergedFillMemory.has(k) && isOrderFillBubble(b)) {
        const mem = mergedFillMemory.get(k);
        return {
          ...b,
          thought: b.thought || mem.thought,
          detail: mem.detail || b.detail,
          price_pill: mem.price_pill || b.price_pill,
          fill_price_tag: mem.fill_price_tag || b.fill_price_tag,
        };
      }
      return b;
    });
    for (const k of Array.from(mergedFillMemory.keys())) {
      if (!liveKeys.has(k)) mergedFillMemory.delete(k);
    }
    return list;
  }

  function rememberMergedFills(slots) {
    for (const s of slots) {
      for (const item of [s.primary, ...(s.extraItems || [])]) {
        if (item && Array.isArray(item._mergedKeys) && item._mergedKeys.length >= 2) {
          const pk = bubbleKey(item);
          if (pk) {
            mergedFillMemory.set(pk, {
              thought: item.thought,
              detail: item.detail,
              price_pill: item.price_pill,
              fill_price_tag: item.fill_price_tag,
            });
          }
        }
      }
    }
  }

  function render(containerEl, bubbles, renderOpts = {}) {
    const hydrated = hydrateWithFillMemory(bubbles);
    currentSlots = buildSpectateSlotCards(hydrated, { ...renderOpts, expandedSlots });
    rememberMergedFills(currentSlots);
    if (!containerEl || !doc?.createElement) return currentSlots;

    const keep = new Set(currentSlots.map((s) => s.slotKey));
    for (const [key, entry] of Array.from(mounted.entries())) {
      if (!keep.has(key)) {
        if (entry.pulseTid) clearTimer(entry.pulseTid);
        entry.el.remove?.();
        mounted.delete(key);
        expandedSlots.delete(key);
      }
    }

    currentSlots.forEach((slot, idx) => {
      const innerHtml = buildSpectateSlotCardInnerHtml(slot);
      const toneCls = toneClassOf(slot.primary?.tone);
      const expCls = slot.expanded ? ' is-expanded' : '';
      let entry = mounted.get(slot.slotKey);
      let isNew = false;

      if (!entry) {
        isNew = true;
        const el = doc.createElement('div');
        el.className = `aa-sp-bub is-enter${toneCls}${expCls}`;
        el.setAttribute?.('data-sp-pet-slot', slot.slotKey);
        el.setAttribute?.('data-sp-bub-seq', slot.primaryKey);
        el.innerHTML = innerHtml;
        el.addEventListener?.('animationend', () => { el.classList?.remove?.('is-enter'); });
        entry = { el, innerHtml, eventSig: slot.eventSig, pulseTid: null, allKeys: slot.allKeys };
        mounted.set(slot.slotKey, entry);
      } else {
        entry.allKeys = slot.allKeys;
        entry.el.setAttribute?.('data-sp-bub-seq', slot.primaryKey);
        const eventChanged = slot.eventSig !== entry.eventSig;
        if (innerHtml !== entry.innerHtml) {
          entry.el.innerHTML = innerHtml;
          entry.innerHtml = innerHtml;
        }
        if (eventChanged) {
          entry.eventSig = slot.eventSig;
          if (entry.pulseTid) clearTimer(entry.pulseTid);
          entry.el.classList?.remove?.('is-enter');
          entry.el.className = `aa-sp-bub is-updated${toneCls}${expCls}`;
          entry.pulseTid = setTimer(() => {
            entry.pulseTid = null;
            entry.el.classList?.remove?.('is-updated');
          }, 360);
        } else {
          const keepPulse = String(entry.el.className || '').includes('is-updated') ? ' is-updated' : '';
          entry.el.className = `aa-sp-bub${keepPulse}${toneCls}${expCls}`;
        }
      }

      const curAtIdx = containerEl.children?.[idx] || null;
      if (curAtIdx !== entry.el) {
        if (!isNew) entry.el.classList?.remove?.('is-enter');
        if (typeof containerEl.insertBefore === 'function' && curAtIdx) {
          containerEl.insertBefore(entry.el, curAtIdx);
        } else {
          containerEl.appendChild?.(entry.el);
        }
      }
    });

    return currentSlots;
  }

  function toggleExpand(slotKey) {
    const k = String(slotKey || '');
    if (!k) return false;
    if (expandedSlots.has(k)) expandedSlots.delete(k);
    else expandedSlots.add(k);
    return expandedSlots.has(k);
  }

  function getSlotKeys(slotKey) {
    const k = String(slotKey || '');
    const live = currentSlots.find((s) => s.slotKey === k);
    if (live?.allKeys?.length) return live.allKeys.slice();
    const m = mounted.get(k);
    return m?.allKeys ? m.allKeys.slice() : [];
  }

  function clear() {
    for (const entry of mounted.values()) {
      if (entry.pulseTid) clearTimer(entry.pulseTid);
      entry.el.remove?.();
    }
    mounted.clear();
    expandedSlots.clear();
    mergedFillMemory.clear();
    currentSlots = [];
  }

  return {
    render,
    toggleExpand,
    getSlotKeys,
    clear,
    destroy: clear,
    count: () => currentSlots.length,
    getSlots: () => currentSlots.slice(),
    isExpanded: (slotKey) => expandedSlots.has(String(slotKey || '')),
  };
}
