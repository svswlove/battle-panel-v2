// app/plugins/agent_arena/frontend/companion_feed_drag.js · 零侵入双通道拖拽投喂桌宠引擎（Pointer幽灵胶囊 + 原生HTML5被动接球 + <=240字微快照 + 盲测四重熔断）
import { detectActiveKlineStock, normalizeCompanionCode } from './companion_physics.js?v=0.9.2';

export const FEED_DRAG_THRESHOLD_PX = 12;
export const FEED_HIT_PAD_PX = 22;
export const FEED_MSG_BUDGET = 240;
export const FEED_GHOST_ID = 'aa-feed-ghost';

const FORBIDDEN_START_SEL = 'canvas, input, textarea, select, [contenteditable="true"], .aa-cp-layer, [data-un], #rail, #drawer, #ctx-menu, .ctx-menu, #klv2-ctxmenu, .klv2-ctxmenu, .ai-ask-drawer, .toast, .news-dw-text, .nb-m-bd';
const CARRY_CODE_SEL = '[data-open-kline], [data-aa-kline], [data-ctx], [data-code], [data-open-amv]';
const FEED_NAME_IN_DRAGGABLE_SEL = '[data-open-kline], [data-open-amv], [data-aa-kline], [data-role="kline"], [data-role="sector"], .wl-nm, .wl-cd, .wl-sec-link, .ig-name, .kcmp-name, .klv2-cmp-nm';
const SECTOR_CODE_RE = /(?:\.TI$|^BK\d+|^88\d{4}(?!\.(?:SH|SZ|BJ)$))/i;
const CSI_INDEX_RE = /^(\d{6})\.CSI$/i;

export function cleanFeedSnippet(raw, maxLen = 96) {
  const s = String(raw || '').replace(/\s+/g, ' ').trim();
  if (!s) return '';
  return s.length > maxLen ? `${s.slice(0, Math.max(1, maxLen - 1)).trimEnd()}…` : s;
}

export function isReplayOrBlindContext(win, doc, hasActiveSeatReplay = false) {
  if (hasActiveSeatReplay) return true;
  if (win?.__v2SimShell?.isReplay?.()) return true;
  const root = doc?.documentElement;
  if (root?.getAttribute?.('data-sim-mode') === 'replay' || root?.getAttribute?.('data-aa-spectate') === '1') return true;
  if (doc?.querySelector?.('[data-blind-mask="1"]')) return true;
  return false;
}

function attrOf(el, k) {
  return String(el?.getAttribute?.(k) || '').trim();
}

function extractChildStocks(root, maxItems = 5) {
  if (typeof root?.querySelectorAll !== 'function') return [];
  const out = [], seen = new Set();
  for (const n of root.querySelectorAll('[data-open-kline], [data-aa-kline], [data-ctx="stock"][data-code]')) {
    const raw = attrOf(n, 'data-open-kline') || attrOf(n, 'data-aa-kline') || attrOf(n, 'data-code');
    if (!raw || SECTOR_CODE_RE.test(raw)) continue;
    const code = normalizeCompanionCode(raw);
    if (!code || seen.has(code)) continue;
    seen.add(code);
    const name = cleanFeedSnippet(attrOf(n, 'data-open-name') || attrOf(n, 'data-aa-kname') || attrOf(n, 'data-name') || n.textContent, 14);
    out.push({ code, name: name === code ? '' : name });
    if (out.length >= maxItems) break;
  }
  return out;
}

function extractCleanCardMetrics(root, dropLabel = '', maxLen = 88) {
  const txt = cleanFeedSnippet(root?.textContent || '', maxLen + 48);
  if (!txt) return '';
  const stripped = dropLabel ? txt.replace(dropLabel, '').trim() : txt;
  return cleanFeedSnippet(stripped, maxLen);
}

export function resolveFeedTargetFromNode(target, doc, win) {
  if (!target || typeof target.closest !== 'function') return null;
  if (target.closest(FORBIDDEN_START_SEL)) return null;

  // L1: K线弹窗顶栏代码/名称区（优先于通用 button 拦截，因 .klv2-stock-btn 本身为 button）
  const kModalHead = target.closest('#klineModal [data-el="codeEl"], #klineModal [data-el="nameEl"], #klineModal .klv2-stock-btn, #klineModal .klv2-head, #klineModal .klv2-hd, #klineModal .klv2-top');
  if (kModalHead) {
    const kStk = detectActiveKlineStock(doc);
    if (kStk?.code) {
      const cleanNm = (kStk.name && kStk.name !== kStk.code) ? kStk.name : '';
      const lbl = `${kStk.code}${cleanNm ? ` ${cleanNm}` : ''}`;
      return { kind: 'stock', icon: '🎯', code: kStk.code, name: cleanNm, ghostText: cleanNm || kStk.code, label: lbl, snippet: '', stocks: [] };
    }
  }

  const ctrl = target.closest('button, a');
  if (ctrl && !ctrl.closest(CARRY_CODE_SEL) && typeof ctrl.querySelector === 'function' && !ctrl.querySelector(CARRY_CODE_SEL)) {
    return null;
  }

  // L2/L3: 精确板块语义节点 vs 精确单股语义节点（若存在父子嵌套，如板块卡内个股胶囊或自选卡内板块链接，内层更深节点优先）
  const rawSecNode = target.closest('[data-ctx="sector"], [data-open-amv], [data-kind="sector"][data-code], .card-host[data-card-key^="sector::"] [data-code]');
  const explicitSec = Boolean(rawSecNode && (attrOf(rawSecNode, 'data-ctx') === 'sector' || attrOf(rawSecNode, 'data-open-amv') || attrOf(rawSecNode, 'data-kind') === 'sector'));
  const rawSecCode = rawSecNode ? (attrOf(rawSecNode, 'data-open-amv') || attrOf(rawSecNode, 'data-code')) : '';
  const isStockOrCsi = Boolean(rawSecNode && (attrOf(rawSecNode, 'data-ctx') === 'stock' || CSI_INDEX_RE.test(rawSecCode) || (rawSecCode && !SECTOR_CODE_RE.test(rawSecCode) && normalizeCompanionCode(rawSecCode))));
  const secNode = (rawSecNode && (explicitSec || !isStockOrCsi)) ? rawSecNode : null;
  const stkNode = target.closest('[data-open-kline], [data-aa-kline], [data-ctx="stock"][data-code], tr[data-code], .dx-sphere-node[data-code], .wl-wc[data-code], .wl-tr[data-code], .kcmp-cell[data-code], .klv2-cmp-card[data-code], .mq-kpi, path.evo-hit[data-code]');
  const secIsInner = Boolean(secNode && (!stkNode || (stkNode !== secNode && stkNode.contains?.(secNode)) || !secNode.contains?.(stkNode)));
  if (secNode && secIsInner) {
    const rawCode = attrOf(secNode, 'data-open-amv') || attrOf(secNode, 'data-code');
    const name = cleanFeedSnippet(attrOf(secNode, 'data-name') || attrOf(secNode, 'data-open-name') || secNode.querySelector?.('.nm-t, .wl-nm, .wc-nm, .ml-nm')?.textContent || rawCode, 20);
    const disp = name || rawCode || '板块';
    const snippet = extractCleanCardMetrics(secNode, name, 76);
    return { kind: 'sector', icon: '🔥', code: rawCode, name: disp, ghostText: disp, label: `板块 · ${disp}`, snippet, stocks: [] };
  }

  if (stkNode) {
    const innerKline = stkNode.querySelector?.('[data-open-kline]');
    const rawCode = attrOf(stkNode, 'data-open-kline') || attrOf(stkNode, 'data-aa-kline') || attrOf(stkNode, 'data-code') || attrOf(innerKline, 'data-open-kline');
    if (rawCode && SECTOR_CODE_RE.test(rawCode)) {
      const sName = cleanFeedSnippet(attrOf(stkNode, 'data-open-name') || attrOf(stkNode, 'data-name') || stkNode.textContent, 20);
      const disp = sName || rawCode;
      return { kind: 'sector', icon: '🔥', code: rawCode, name: disp, ghostText: disp, label: `板块 · ${disp}`, snippet: extractCleanCardMetrics(stkNode, sName, 72), stocks: [] };
    }
    const innerNamed = stkNode.querySelector?.('[data-open-name], [data-name]');
    const rawName = attrOf(stkNode, 'data-open-name') || attrOf(stkNode, 'data-aa-kname') || attrOf(stkNode, 'data-name')
      || attrOf(innerNamed, 'data-open-name') || attrOf(innerNamed, 'data-name')
      || stkNode.querySelector?.('.dx-stock-name, .dx-sc-it-name, .dx-pe-name, .wl-nm, .wc-nm, .sel-nm, .sel-bc-name, .kcmp-name, .klv2-cmp-nm, b')?.textContent || '';
    const name = cleanFeedSnippet(rawName, 16);
    const cleanName = (name && name !== rawCode && !/^\d{6}/.test(name)) ? name : '';
    if (rawCode && CSI_INDEX_RE.test(rawCode)) {
      const idxDisp = cleanName || rawCode.toUpperCase();
      return {
        kind: 'card', icon: '📊', code: '', name: idxDisp, ghostText: idxDisp,
        label: `指数 · ${idxDisp}`, snippet: extractCleanCardMetrics(stkNode, cleanName, 88) || `${idxDisp} (${rawCode.toUpperCase()})`, stocks: [],
      };
    }
    const code = normalizeCompanionCode(rawCode);
    if (code) {
      const safeName = cleanName === code ? '' : cleanName;
      const newsHost = stkNode.closest?.('.news-row, .nb-bar, .ev-ncard');
      const newsHint = newsHost ? cleanFeedSnippet(newsHost.querySelector?.('.news-title, .nb-title, .ev-ntitle')?.textContent || '', 72) : '';
      const lbl = `${code}${safeName ? ` ${safeName}` : ''}`;
      return { kind: 'stock', icon: '🎯', code, name: safeName, ghostText: safeName || code, label: lbl, snippet: newsHint, stocks: [] };
    }
  }

  // L4: 整条快讯、事件今日快讯卡或顶部快讯横幅
  const newsNode = target.closest('.news-row[data-uid], .news-row, .nb-bar, .ev-ncard');
  if (newsNode) {
    const timeEl = newsNode.querySelector?.('.news-t, .nb-time, .ev-ntime') || newsNode.closest?.('.ev-nitem')?.querySelector?.('.ev-ntime');
    const time = cleanFeedSnippet(timeEl?.textContent || '', 12);
    const stars = cleanFeedSnippet(newsNode.querySelector?.('.news-star, .ev-imp')?.textContent || '', 10);
    const titleEl = newsNode.querySelector?.('.news-title, .nb-title, .ev-ntitle');
    const title = cleanFeedSnippet(attrOf(titleEl, 'title') || attrOf(newsNode, 'data-name') || titleEl?.textContent || newsNode.textContent || '', 105);
    const stocks = extractChildStocks(newsNode, 5);
    const shortTit = cleanFeedSnippet(title, 14) || '实时快讯';
    return {
      kind: 'news', icon: '📰', code: '', name: shortTit, ghostText: shortTit, label: `快讯 · ${shortTit}`,
      meta: [time, stars].filter(Boolean).join(' '), snippet: title, stocks,
    };
  }

  // L5: 紧凑指标卡片/温度计/宏观卡/主线赛道卡/事件台账标题区
  const cardNode = target.closest('.dx-macro-card, .ml-th-card, .ev-head, .pv-card, .dash-card, #stage .card');
  if (cardNode) {
    const inHeader = Boolean(target.closest('.card-hd, .hd, h2, h3, .sec-t, .dx-macro-top, .ml-th-hd, .ev-head-top, [data-feed-card]'));
    const r = cardNode.getBoundingClientRect?.();
    const vw = Math.max(320, Number(win?.innerWidth) || 1280), vh = Math.max(240, Number(win?.innerHeight) || 800);
    const compact = r && r.width > 0 && r.height > 0 && (r.width * r.height <= vw * vh * 0.22);
    if (inHeader || compact) {
      const title = cleanFeedSnippet(cardNode.querySelector?.('.dx-macro-name, .ml-th-nm, .ev-name, .card-hd, .hd, h2, h3, .sec-t')?.textContent || '', 18) || '面板卡片';
      const snippet = extractCleanCardMetrics(cardNode, title, 92);
      if (snippet) {
        const stocks = extractChildStocks(cardNode, 6);
        return { kind: 'card', icon: '📊', code: '', name: title, ghostText: title, label: `卡片 · ${title}`, snippet, stocks: stocks.length <= 5 ? stocks : [] };
      }
    }
  }
  return null;
}

export function buildFeedPromptMessage(feedTarget, actionKey = '', customText = '') {
  const ft = feedTarget && typeof feedTarget === 'object' ? feedTarget : null;
  const userQ = cleanFeedSnippet(customText, 120);
  if (!ft) return cleanFeedSnippet(userQ, FEED_MSG_BUDGET);

  if (ft.kind === 'stock') {
    const stkLbl = `${ft.code}${ft.name ? ` ${ft.name}` : ''}`.trim();
    if (userQ) {
      const suffix = `：${userQ}`;
      const maxPrefix = Math.max(12, FEED_MSG_BUDGET - suffix.length);
      const basePrefix = `关于 ${stkLbl}`;
      const snapRoom = maxPrefix - basePrefix.length - 9;
      const ctx = (ft.snippet && snapRoom >= 8) ? `（快讯：「${cleanFeedSnippet(ft.snippet, snapRoom)}」）` : '';
      return `${cleanFeedSnippet(`${basePrefix}${ctx}`, maxPrefix)}${suffix}`;
    }
    const bg = ft.snippet ? `（刚看到快讯：「${cleanFeedSnippet(ft.snippet, 68)}」）` : '';
    if (actionKey === 'ask-1r') {
      return cleanFeedSnippet(`帮我评估 ${stkLbl}${bg} 当前是否有舒服的买点或加减仓点，若出手 1R 止损防线设在哪里最合理？`, FEED_MSG_BUDGET);
    }
    return cleanFeedSnippet(`陪我一起看看 ${stkLbl}${bg} 当前盘面、分时承接与主线地位，说说你的真实判断。`, FEED_MSG_BUDGET);
  }

  const relTxt = Array.isArray(ft.stocks) && ft.stocks.length
    ? `(关联:${ft.stocks.slice(0, 3).map((s) => s.name || s.code).join('/')})`
    : '';

  if (userQ) {
    const tag = ft.kind === 'sector' ? `板块「${ft.name}」` : (ft.kind === 'news' ? '快讯' : `卡片「${ft.name}」`);
    const suffix = `】${userQ}`;
    const maxPrefix = Math.max(12, FEED_MSG_BUDGET - suffix.length);
    const fixedLen = 4 + tag.length + relTxt.length + 2;
    const snapRoom = maxPrefix - fixedLen;
    const snap = (ft.snippet && snapRoom >= 8) ? `「${cleanFeedSnippet(ft.snippet, snapRoom)}」` : '';
    return `${cleanFeedSnippet(`【投喂·${tag}${snap}${relTxt}`, maxPrefix)}${suffix}`;
  }

  if (ft.kind === 'sector') {
    const snap = ft.snippet ? `(面板:${cleanFeedSnippet(ft.snippet, 68)})` : '';
    if (actionKey === 'sector_sentinel') {
      return cleanFeedSnippet(`【投喂·板块】板块「${ft.name}」${snap}。请结合策略判断该板块今天是否值得盯防、应关注什么盘面锚点或哨兵信号（勿凭空编造个股价格）。`, FEED_MSG_BUDGET);
    }
    return cleanFeedSnippet(`【投喂·板块】板块「${ft.name}」${snap}。请结合当前大盘环境判断它处于启动、分歧还是退潮期，适合蹲守还是回避（勿凭空编造个股买点）。`, FEED_MSG_BUDGET);
  }

  if (ft.kind === 'news') {
    const meta = ft.meta ? `${ft.meta} ` : '';
    const snap = cleanFeedSnippet(ft.snippet, 92);
    if (actionKey === 'news_chain') {
      return cleanFeedSnippet(`【投喂·快讯】${meta}「${snap}」${relTxt}。请推演其传导受益/受损方向，并结合你当前真实持仓与哨兵看看是否需要应对（勿臆造未提及个股）。`, FEED_MSG_BUDGET);
    }
    return cleanFeedSnippet(`【投喂·快讯】${meta}「${snap}」${relTxt}。请判断这条消息是实质催化还是情绪噪音，以及持续性与兑现风险（勿编造未提及个股价格）。`, FEED_MSG_BUDGET);
  }

  const snap = cleanFeedSnippet(ft.snippet, 96);
  if (actionKey === 'card_risk') {
    return cleanFeedSnippet(`【投喂·面板数据】「${ft.name}：${snap}」。请评估这块指标对今天整体仓位上限与 1R 风控防线的具体约束（勿凭空编造个股）。`, FEED_MSG_BUDGET);
  }
  return cleanFeedSnippet(`【投喂·面板数据】「${ft.name}：${snap}」。请结合当前市场环境与真实持仓，用干脆人话解读这块指标的真实含义与应对节奏（勿臆造个股）。`, FEED_MSG_BUDGET);
}

export function createCompanionFeedDragController(cfg) {
  const {
    win, doc, nowFn = () => Date.now(), isEnabled, isBlocked, getPets,
    onBlockedAttempt, onDragActiveChange, onFeedHover, onFeedDrop,
  } = cfg;
  let ptrState = null, html5State = null, ghostEl = null, suspendedDragEl = null, suppressClickUntil = 0, lastBlockedToastAt = 0, destroyed = false;

  function suspendDraggable(el) {
    if (!el) return;
    suspendedDragEl = el;
    el.setAttribute?.('draggable', 'false');
    try { el.draggable = false; } catch {}
  }

  function restoreDraggable() {
    if (!suspendedDragEl) return;
    const el = suspendedDragEl;
    suspendedDragEl = null;
    el.setAttribute?.('draggable', 'true');
    try { el.draggable = true; } catch {}
  }

  function setFeedingCursorHidden(on) {
    const root = doc?.documentElement;
    if (!root) return;
    if (on) root.setAttribute?.('data-aa-feeding', '1');
    else root.removeAttribute?.('data-aa-feeding');
  }

  function findHoveredPet(cx, cy) {
    if (!Number.isFinite(cx) || !Number.isFinite(cy)) return null;
    const pets = typeof getPets === 'function' ? getPets() : [];
    for (let i = pets.length - 1; i >= 0; i -= 1) {
      const pet = pets[i];
      const box = pet?.getCatchRect?.(FEED_HIT_PAD_PX);
      if (box && cx >= box.left && cx <= box.right && cy >= box.top && cy <= box.bottom) return pet;
    }
    return null;
  }

  function ensureGhost(payload, cx, cy, isHovered = false) {
    if (!doc?.body || !doc?.createElement) return;
    if (!ghostEl) {
      ghostEl = Object.assign(doc.createElement('div'), { id: FEED_GHOST_ID, className: 'aa-feed-ghost' });
      ghostEl.setAttribute?.('data-un', '1');
      doc.body.appendChild(ghostEl);
    }
    ghostEl.textContent = payload.ghostText || payload.name || payload.code || payload.label || '';
    ghostEl.className = isHovered ? 'aa-feed-ghost is-locked' : 'aa-feed-ghost';
    ghostEl.style.left = `${Math.round(cx)}px`;
    ghostEl.style.top = `${Math.round(cy)}px`;
  }

  function clearGhost() {
    if (ghostEl) { ghostEl.remove?.(); ghostEl = null; }
  }

  function resetAll(wasActive) {
    ptrState = null; html5State = null;
    clearGhost();
    restoreDraggable();
    setFeedingCursorHidden(false);
    if (wasActive) {
      onFeedHover?.('', 0, 0);
      onDragActiveChange?.(false);
    }
  }

  function checkBlockedToast() {
    if (!isBlocked?.()) return false;
    const now = nowFn();
    if (now - lastBlockedToastAt > 2200) {
      lastBlockedToastAt = now;
      onBlockedAttempt?.();
    }
    return true;
  }

  function onPointerDown(ev) {
    if (html5State) return;
    if (ptrState?.active) {
      const samePtr = ev?.pointerId === undefined || ptrState.pointerId === undefined || ev.pointerId === ptrState.pointerId;
      const stale = (nowFn() - Number(ptrState.lastEventMs || 0)) > 4000;
      if (!samePtr && !stale) return;
      resetAll(true);
    } else if (ptrState) {
      resetAll(false);
    }
    if (destroyed || !isEnabled?.() || (ev?.button !== undefined && ev.button !== 0)) return;
    if (ev?.shiftKey || ev?.altKey || ev?.ctrlKey || ev?.metaKey) return;
    const dragHost = ev?.target?.closest?.('[draggable="true"]');
    if (dragHost) {
      const nameHandle = ev?.target?.closest?.(FEED_NAME_IN_DRAGGABLE_SEL);
      const insideDragHost = Boolean(nameHandle && (typeof dragHost.contains !== 'function' || dragHost.contains(nameHandle)));
      const isGroupTab = Boolean(dragHost.classList?.contains?.('wl-group') || attrOf(dragHost, 'data-gid'));
      if (!insideDragHost || isGroupTab) return;
    }
    const payload = resolveFeedTargetFromNode(ev?.target, doc, win);
    if (!payload) return;
    if (dragHost) suspendDraggable(dragHost);
    ptrState = { pointerId: ev.pointerId, startX: Number(ev.clientX) || 0, startY: Number(ev.clientY) || 0, targetEl: ev?.target || null, payload, active: false, hoveredId: '', lastEventMs: nowFn() };
  }

  function onPointerMove(ev) {
    if (!ptrState) return;
    if (ev?.pointerId !== undefined && ptrState.pointerId !== undefined && ev.pointerId !== ptrState.pointerId) return;
    ptrState.lastEventMs = nowFn();
    if (ev?.buttons !== undefined && (Number(ev.buttons) & 1) === 0) {
      resetAll(ptrState.active);
      return;
    }
    const cx = Number(ev?.clientX) || 0, cy = Number(ev?.clientY) || 0;
    if (!ptrState.active) {
      if (Math.hypot(cx - ptrState.startX, cy - ptrState.startY) < FEED_DRAG_THRESHOLD_PX) return;
      if (checkBlockedToast()) { resetAll(false); return; }
      ptrState.active = true;
      setFeedingCursorHidden(true);
      try { if (ptrState.pointerId !== undefined) ptrState.targetEl?.setPointerCapture?.(ptrState.pointerId); } catch {}
      try { win?.getSelection?.()?.removeAllRanges?.(); } catch {}
      onDragActiveChange?.(true);
    }
    ev?.preventDefault?.();
    const hitPet = findHoveredPet(cx, cy);
    const hitId = hitPet?.agentId || '';
    ptrState.hoveredId = hitId;
    ensureGhost(ptrState.payload, cx, cy, Boolean(hitId));
    onFeedHover?.(hitId, cx, cy);
  }

  function onPointerUp(ev) {
    if (!ptrState) return;
    if (ev?.pointerId !== undefined && ptrState.pointerId !== undefined && ev.pointerId !== ptrState.pointerId) return;
    const { active, payload } = ptrState;
    if (!active) { resetAll(false); return; }
    const cx = Number.isFinite(Number(ev?.clientX)) ? Number(ev.clientX) : ptrState.startX;
    const cy = Number.isFinite(Number(ev?.clientY)) ? Number(ev.clientY) : ptrState.startY;
    const hitPet = findHoveredPet(cx, cy);
    suppressClickUntil = Math.max(suppressClickUntil, nowFn() + 250);
    resetAll(true);
    if (hitPet && !isBlocked?.()) onFeedDrop?.(hitPet.agentId, payload);
  }

  function onCaptureClick(ev) {
    if (nowFn() < suppressClickUntil) {
      suppressClickUntil = 0;
      ev?.preventDefault?.(); ev?.stopPropagation?.(); ev?.stopImmediatePropagation?.();
    }
  }

  function onHtml5DragStart(ev) {
    if (destroyed || !isEnabled?.()) return;
    const payload = resolveFeedTargetFromNode(ev?.target, doc, win);
    if (!payload || isBlocked?.()) return;
    html5State = { payload, hoveredId: '' };
    onDragActiveChange?.(true);
  }

  function onHtml5DragOver(ev) {
    if (!html5State) return;
    const cx = Number(ev?.clientX) || 0, cy = Number(ev?.clientY) || 0;
    const hitPet = findHoveredPet(cx, cy);
    const hitId = hitPet?.agentId || '';
    html5State.hoveredId = hitId;
    onFeedHover?.(hitId, cx, cy);
    if (hitPet) {
      ev?.preventDefault?.();
      if (ev?.dataTransfer) ev.dataTransfer.dropEffect = 'copy';
    }
  }

  function onHtml5Drop(ev) {
    if (!html5State) return;
    const cx = Number(ev?.clientX) || 0, cy = Number(ev?.clientY) || 0;
    const hitPet = findHoveredPet(cx, cy);
    const { payload } = html5State;
    resetAll(true);
    if (hitPet && !isBlocked?.()) {
      ev?.preventDefault?.(); ev?.stopPropagation?.();
      onFeedDrop?.(hitPet.agentId, payload);
    }
  }

  function onCancel() {
    const wasActive = Boolean(ptrState?.active || html5State);
    if (wasActive) suppressClickUntil = Math.max(suppressClickUntil, nowFn() + 250);
    resetAll(wasActive);
  }

  function onKeyDown(ev) {
    if (ev?.key === 'Escape' && (ptrState?.active || html5State)) {
      ev.preventDefault?.();
      onCancel();
    }
  }

  const docCaptures = [
    ['pointerdown', onPointerDown], ['pointermove', onPointerMove], ['pointerup', onPointerUp],
    ['pointercancel', onCancel], ['lostpointercapture', onCancel], ['click', onCaptureClick], ['dragstart', onHtml5DragStart],
    ['dragover', onHtml5DragOver], ['drop', onHtml5Drop], ['dragend', onCancel], ['keydown', onKeyDown],
  ];
  docCaptures.forEach(([t, fn]) => doc?.addEventListener?.(t, fn, true));
  win?.addEventListener?.('blur', onCancel);

  return {
    cancel: onCancel,
    isActive: () => Boolean(ptrState?.active || html5State),
    destroy() {
      destroyed = true;
      onCancel();
      docCaptures.forEach(([t, fn]) => doc?.removeEventListener?.(t, fn, true));
      win?.removeEventListener?.('blur', onCancel);
    },
  };
}
