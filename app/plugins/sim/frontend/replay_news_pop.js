// 模拟道场 · 全景回放随时间轴实时快讯弹窗（#sim-news-pop，import 期零 DOM 副作用，主题 8 条硬约束零豁免）
import { esc, normalizeCode } from './helpers.js';

export const SIM_NEWS_POP_ID = 'sim-news-pop', SIM_NEWS_STYLE_ID = 'sim-replay-news-css', SIM_NEWS_PREFS_KEY = 'v2.sim.newsPopupPrefs';
export const COOLDOWN_A_MS = 4000, HIDE_A_MS = 7000, HIDE_S_MS = 10000, MAX_VISIBLE_ITEMS = 3;
export const POPUP_MODES = Object.freeze([
  { id: 'mine_s_plus', label: 'S必看+我的票' }, { id: 's_only', label: '仅S必看' },
  { id: 'sa', label: 'S+A全弹' }, { id: 'off', label: '静默模式' },
]);
export const AUTO_PAUSE_MODES = Object.freeze([
  { id: 'mine_s', label: '我的票S急停' }, { id: 'all_s', label: '全市场S急停' }, { id: 'off', label: '不自动急停' },
]);
const VALID_MODES = new Set(POPUP_MODES.map((m) => m.id)), VALID_PAUSES = new Set(AUTO_PAUSE_MODES.map((m) => m.id));
const GRADE_RANK = { S: 3, A: 2, B: 1, C: 0 };

export const REPLAY_NEWS_CSS = `
.sim-news-pop{position:fixed;right:16px;top:calc(var(--sim-hud-h) + 12px);z-index:var(--z-toast);width:min(392px,calc(100vw - 32px));padding:10px 12px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 94%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);color:var(--fg);border:var(--border-w) var(--border-style) color-mix(in srgb,var(--accent) 62%,var(--border-color));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--accent-solid);font-family:var(--font-ui);font-size:0.74rem;transition:top var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard)}
.sim-news-pop.is-s{border-color:color-mix(in srgb,var(--up) 72%,var(--border-color));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--up-solid)}
.sim-news-pop.is-below-alert{top:calc(var(--sim-hud-h) + 136px)}
.sim-np-hd{display:flex;align-items:center;gap:6px;margin-bottom:7px}
.sim-np-title{font-weight:700;color:var(--fg-strong);display:inline-flex;align-items:center;gap:5px}
.sim-news-pop.is-s .sim-np-title{color:var(--up-ink)}
.sim-np-paused{padding:1px 7px;border-radius:var(--radius-pill);font-size:0.64rem;font-weight:700;background:var(--up-bg);color:var(--up-ink);border:1px solid color-mix(in srgb,var(--up) 52%,transparent)}
.sim-np-ops{margin-left:auto;display:inline-flex;align-items:center;gap:4px}
.sim-np-ibtn{border:1px solid transparent;background:transparent;color:var(--dim);cursor:pointer;padding:2px 6px;border-radius:var(--radius-sm);font-family:inherit;font-size:0.74rem;line-height:1.1;transition:color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.sim-np-ibtn:hover{color:var(--fg-strong);background:var(--card2);border-color:var(--line-soft)}
.sim-np-ibtn.is-on{color:var(--accent-ink);background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 45%,transparent)}
.sim-np-ibtn:active,.sim-np-ttl:active,.sim-np-stk:active,.sim-np-more:active,.sim-np-chip:active{transform:scale(.97)}
.sim-np-ibtn:focus-visible,.sim-np-ttl:focus-visible,.sim-np-stk:focus-visible,.sim-np-more:focus-visible,.sim-np-chip:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.sim-np-cfg{display:flex;flex-direction:column;gap:6px;padding:7px 8px;margin-bottom:7px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.sim-np-cfg-row{display:flex;align-items:center;flex-wrap:wrap;gap:4px}
.sim-np-cfg-lbl{font-size:0.66rem;color:var(--dim);min-width:52px;font-weight:600}
.sim-np-chip{padding:2px 7px;border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card);color:var(--dim);font-family:inherit;font-size:0.66rem;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.sim-np-chip:hover{color:var(--fg-strong);border-color:var(--accent)}
.sim-np-chip.is-active{background:var(--accent-bg);color:var(--accent-ink);border-color:var(--accent);font-weight:600}
.sim-np-list{display:flex;flex-direction:column;gap:6px}
.sim-np-item{display:flex;flex-direction:column;gap:4px;padding:6px 8px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.sim-np-item.is-s{border-color:color-mix(in srgb,var(--up) 44%,var(--line-soft));background:color-mix(in srgb,var(--up-bg) 35%,var(--card2))}
.sim-np-meta{display:flex;align-items:center;flex-wrap:wrap;gap:5px;font-size:0.66rem}
.sim-np-grade{padding:0 6px;border-radius:var(--radius-pill);font-weight:700;background:var(--accent-bg);color:var(--accent-ink);border:1px solid color-mix(in srgb,var(--accent) 42%,transparent)}
.sim-np-grade.is-s{background:var(--up-bg);color:var(--up-ink);border-color:color-mix(in srgb,var(--up) 48%,transparent)}
.sim-np-mine{padding:0 6px;border-radius:var(--radius-pill);font-weight:600;background:var(--warn-bg);color:var(--warn-ink);border:1px solid color-mix(in srgb,var(--warn) 45%,transparent)}
.sim-np-cat{color:var(--dim)}
.sim-np-tm{margin-left:auto;font-family:var(--font-mono);color:var(--dim);font-variant-numeric:tabular-nums}
.sim-np-ttl{border:0;background:transparent;padding:0;text-align:left;color:var(--fg-strong);font-family:inherit;font-size:0.75rem;font-weight:600;line-height:1.42;cursor:pointer;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;transition:color var(--fx-fast) var(--ease-standard)}
.sim-np-ttl:hover{color:var(--accent)}
.sim-np-stks{display:flex;align-items:center;flex-wrap:wrap;gap:4px}
.sim-np-stk{display:inline-flex;align-items:baseline;gap:3px;padding:1px 7px;border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--accent) 42%,transparent);background:var(--accent-bg);color:var(--accent-ink);font-family:inherit;font-size:0.67rem;font-weight:600;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.sim-np-stk:hover{background:var(--accent-solid);color:var(--accent-on)}
.sim-np-stk small{font-family:var(--font-mono);font-size:0.62rem;opacity:.85}
.sim-np-more{margin-top:6px;width:100%;padding:4px 8px;border-radius:var(--radius-sm);border:1px dashed color-mix(in srgb,var(--accent) 48%,var(--line));background:var(--card2);color:var(--accent-ink);font-family:inherit;font-size:0.69rem;font-weight:600;cursor:pointer;text-align:center;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.sim-np-more:hover{background:var(--accent-bg);border-color:var(--accent)}
`;

export function ensureReplayNewsCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d?.head || d.getElementById?.(SIM_NEWS_STYLE_ID)) return;
  const st = d.createElement?.('style');
  if (st) { st.id = SIM_NEWS_STYLE_ID; st.textContent = REPLAY_NEWS_CSS; d.head.appendChild(st); }
}

export function normalizeReplayNewsPrefs(raw) {
  const r = (raw && typeof raw === 'object') ? raw : {};
  const pm = String(r.popupMode ?? r.news_popup_mode ?? '').trim().toLowerCase();
  const ap = String(r.autoPause ?? r.news_auto_pause ?? '').trim().toLowerCase();
  return {
    popupMode: VALID_MODES.has(pm) ? pm : 'mine_s_plus',
    autoPause: VALID_PAUSES.has(ap) ? ap : 'mine_s',
  };
}

export function readReplayNewsPrefs(ls) {
  const store = ls !== undefined ? ls : (typeof localStorage !== 'undefined' ? localStorage : null);
  try { return normalizeReplayNewsPrefs(JSON.parse(store?.getItem?.(SIM_NEWS_PREFS_KEY) || 'null')); }
  catch { return normalizeReplayNewsPrefs(null); }
}

export function writeReplayNewsPrefs(ls, patch) {
  const store = ls !== undefined ? ls : (typeof localStorage !== 'undefined' ? localStorage : null);
  const next = normalizeReplayNewsPrefs({ ...readReplayNewsPrefs(store), ...(patch || {}) });
  try { store?.setItem?.(SIM_NEWS_PREFS_KEY, JSON.stringify(next)); } catch {}
  return next;
}

const gradeOf = (r) => String(r?.grade || 'B').trim().toUpperCase();
const keyOf = (r) => String(r?.cluster_key || r?.uid || '').trim();

export function sortReplayNewsItems(items) {
  return (Array.isArray(items) ? [...items] : []).sort((a, b) => {
    const ga = gradeOf(a), gb = gradeOf(b);
    const ta = (ga === 'S' && a?.mine) ? 3 : (ga === 'S' ? 2 : (a?.mine ? 1 : 0));
    const tb = (gb === 'S' && b?.mine) ? 3 : (gb === 'S' ? 2 : (b?.mine ? 1 : 0));
    if (tb !== ta) return tb - ta;
    const tsa = Number(a?.trigger_ts || a?.source_ts || 0), tsb = Number(b?.trigger_ts || b?.source_ts || 0);
    return (tsb - tsa) || String(a?.uid || '').localeCompare(String(b?.uid || ''));
  });
}

export function filterIncomingItems(items, prefs, opts = {}) {
  const p = normalizeReplayNewsPrefs(prefs), fast = Boolean(opts?.fast);
  if (p.popupMode === 'off' || !Array.isArray(items)) return [];
  return sortReplayNewsItems(items.filter((r) => {
    if (!r || r.is_noise) return false;
    const g = gradeOf(r);
    if (g !== 'S' && g !== 'A') return false;
    if (fast && g !== 'S') return false;
    if (p.popupMode === 's_only') return g === 'S';
    if (p.popupMode === 'sa') return true;
    return g === 'S' || (Boolean(r.mine) && (g === 'S' || g === 'A'));
  }));
}

function mergeItems(existing, incoming) {
  const map = new Map();
  for (const r of [...(existing || []), ...(incoming || [])]) {
    const k = keyOf(r);
    if (!k) continue;
    const prev = map.get(k);
    if (!prev || (GRADE_RANK[gradeOf(r)] || 0) >= (GRADE_RANK[gradeOf(prev)] || 0)) {
      map.set(k, { ...prev, ...r, upgraded: Boolean(r.upgraded || (prev && (GRADE_RANK[gradeOf(r)] || 0) > (GRADE_RANK[gradeOf(prev)] || 0))) });
    }
  }
  return sortReplayNewsItems([...map.values()]);
}

export function buildReplayNewsPopupHtml(items, { paused = false, settingsOpen = false, prefs } = {}) {
  const list = Array.isArray(items) ? items : [];
  if (!list.length) return '';
  const p = normalizeReplayNewsPrefs(prefs), vis = list.slice(0, MAX_VISIBLE_ITEMS), extra = Math.max(0, list.length - vis.length);
  const cfgHtml = settingsOpen ? `<div class="sim-np-cfg" role="group" aria-label="回放快讯弹窗设置">`
    + `<div class="sim-np-cfg-row"><span class="sim-np-cfg-lbl">弹窗范围</span>${POPUP_MODES.map((m) => `<button type="button" class="sim-np-chip${p.popupMode === m.id ? ' is-active' : ''}" data-sim-news-mode="${esc(m.id)}" aria-pressed="${p.popupMode === m.id}">${esc(m.label)}</button>`).join('')}</div>`
    + `<div class="sim-np-cfg-row"><span class="sim-np-cfg-lbl">S级急停</span>${AUTO_PAUSE_MODES.map((m) => `<button type="button" class="sim-np-chip${p.autoPause === m.id ? ' is-active' : ''}" data-sim-news-pause="${esc(m.id)}" aria-pressed="${p.autoPause === m.id}">${esc(m.label)}</button>`).join('')}</div></div>` : '';
  const rowsHtml = vis.map((r) => {
    const g = gradeOf(r), isS = g === 'S', uid = String(r.uid || ''), codes = Array.isArray(r.codes) ? r.codes : [], names = Array.isArray(r.names) ? r.names : [];
    const gTxt = isS ? (r.upgraded ? '升级 S 必看' : 'S 必看') : 'A 重点';
    const stks = codes.slice(0, 3).map((raw, i) => {
      const c6 = String(raw || '').trim(), ts = normalizeCode(c6), nm = String(names[i] || '').trim();
      return ts ? `<button type="button" class="sim-np-stk" data-sim-news-code="${esc(ts)}" data-sim-news-name="${esc(nm || ts)}" title="点击查看 ${esc(ts)} 回放 K 线">${esc(nm || c6)}${nm ? `<small>${esc(c6)}</small>` : ''}</button>` : '';
    }).filter(Boolean).join('');
    return `<div class="sim-np-item${isS ? ' is-s' : ''}"><div class="sim-np-meta"><span class="sim-np-grade${isS ? ' is-s' : ''}">${esc(gTxt)}</span>${r.mine ? '<span class="sim-np-mine">我的票</span>' : ''}${r.category ? `<span class="sim-np-cat">${esc(r.category)}</span>` : ''}<span class="sim-np-tm">${esc(String(r.time || '--:--').slice(0, 5))}</span></div>`
      + `<button type="button" class="sim-np-ttl" data-sim-news-uid="${esc(uid)}" title="点击前往事件页查看全文与合并来源">${esc(r.title_show || r.title || '快讯更新')}</button>${stks ? `<div class="sim-np-stks">${stks}</div>` : ''}</div>`;
  }).join('');
  const moreHtml = extra > 0 ? `<button type="button" class="sim-np-more" data-sim-news-more="1">+${extra} 条新快讯 · 打开事件页查看全部</button>` : '';
  return `<div class="sim-np-hd"><span class="sim-np-title">📰 盘中快讯 (${list.length})</span>${paused ? '<span class="sim-np-paused">已自动暂停</span>' : ''}`
    + `<span class="sim-np-ops"><button type="button" class="sim-np-ibtn${settingsOpen ? ' is-on' : ''}" data-sim-news-gear="1" title="快讯弹窗与自动暂停设置" aria-label="弹窗设置" aria-expanded="${settingsOpen}">⚙</button>`
    + `<button type="button" class="sim-np-ibtn" data-sim-news-mute="1" title="切换为静默模式" aria-label="静音">🔇</button>`
    + `<button type="button" class="sim-np-ibtn" data-sim-news-close="1" title="关闭" aria-label="关闭">✕</button></span></div>${cfgHtml}<div class="sim-np-list">${rowsHtml}</div>${moreHtml}`;
}

export function createReplayNewsPopupController(opts = {}) {
  const doc = opts.doc !== undefined ? opts.doc : (typeof document !== 'undefined' ? document : null);
  const win = opts.win !== undefined ? opts.win : (typeof window !== 'undefined' ? window : null);
  const ls = opts.ls !== undefined ? opts.ls : (win?.localStorage || (typeof localStorage !== 'undefined' ? localStorage : null));
  const nowFn = typeof opts.nowFn === 'function' ? opts.nowFn : () => Date.now();
  const setTimer = typeof opts.setTimer === 'function' ? opts.setTimer : (fn, ms) => setTimeout(fn, ms);
  const clearTimer = typeof opts.clearTimer === 'function' ? opts.clearTimer : (id) => clearTimeout(id);
  const cooldownMs = Number(opts.cooldownAMs) >= 0 ? Number(opts.cooldownAMs) : COOLDOWN_A_MS;
  const hideAMs = Number(opts.hideAMs) > 0 ? Number(opts.hideAMs) : HIDE_A_MS;
  const hideSMs = Number(opts.hideSMs) > 0 ? Number(opts.hideSMs) : HIDE_S_MS;

  let popEl = null, activeItems = [], pinned = false, settingsOpen = false, hovered = false, destroyed = false;
  let lastNonSPopAt = 0, hideTimer = null, hideDeadline = 0, hideRemainingMs = 0;

  const stopHideTimer = () => { if (hideTimer != null) { clearTimer(hideTimer); hideTimer = null; } };
  const emitDoc = (type, detail) => {
    if (typeof CustomEvent !== 'function' || !doc?.dispatchEvent) return;
    try { doc.dispatchEvent(new CustomEvent(type, { detail, bubbles: true, cancelable: true })); } catch {}
  };
  const syncAlertOffset = () => {
    if (!popEl) return;
    const alertNode = doc?.getElementById?.('sim-alert-toast');
    popEl.classList?.toggle?.('is-below-alert', Boolean(alertNode && !alertNode.hidden));
  };
  function hide() {
    stopHideTimer(); activeItems = []; pinned = false; settingsOpen = false; hovered = false; hideRemainingMs = 0;
    if (popEl) { popEl.hidden = true; popEl.innerHTML = ''; popEl.classList?.remove?.('is-s', 'is-below-alert'); }
  }
  function armHide(ms) {
    stopHideTimer();
    if (pinned || settingsOpen || hovered || !activeItems.length) return;
    const dur = Math.max(500, Number(ms) || hideAMs);
    hideRemainingMs = dur; hideDeadline = nowFn() + dur;
    hideTimer = setTimer(() => { hideTimer = null; hide(); }, dur);
  }
  function pauseHide() {
    hovered = true;
    if (hideTimer != null) { hideRemainingMs = Math.max(1200, hideDeadline - nowFn()); stopHideTimer(); }
  }
  function resumeHide() {
    hovered = false;
    if (!pinned && !settingsOpen && activeItems.length && hideTimer == null) {
      const hasS = activeItems.some((r) => gradeOf(r) === 'S');
      armHide(hideRemainingMs || (hasS ? hideSMs : hideAMs));
    }
  }
  function ensureDom() {
    if (popEl || !doc?.body || !doc?.createElement) return popEl;
    ensureReplayNewsCss(doc);
    let box = doc.getElementById?.(SIM_NEWS_POP_ID) || null;
    if (!box) {
      box = doc.createElement('div');
      if (!box) return null;
      box.id = SIM_NEWS_POP_ID; box.className = 'sim-news-pop'; box.hidden = true;
      box.setAttribute('data-un', '1'); box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite');
      doc.body.appendChild(box);
    }
    box.addEventListener?.('mouseenter', pauseHide);
    box.addEventListener?.('mouseleave', resumeHide);
    box.addEventListener?.('focusin', pauseHide);
    box.addEventListener?.('focusout', resumeHide);
    box.addEventListener?.('click', onBoxClick);
    popEl = box;
    return popEl;
  }
  function render() {
    const box = ensureDom();
    if (!box) return;
    if (!activeItems.length) { hide(); return; }
    const hasS = activeItems.some((r) => gradeOf(r) === 'S');
    syncAlertOffset();
    box.classList?.toggle?.('is-s', hasS);
    box.innerHTML = buildReplayNewsPopupHtml(activeItems, { paused: pinned, settingsOpen, prefs: readReplayNewsPrefs(ls) });
    box.hidden = false;
  }
  function updatePrefs(patch, toastMsg) {
    const next = writeReplayNewsPrefs(ls, patch);
    emitDoc('panel:sim-news-prefs', next);
    if (toastMsg) emitDoc('panel:toast', { text: toastMsg });
    if (next.popupMode === 'off') hide();
    else if (activeItems.length) render();
    return next;
  }
  function onBoxClick(ev) {
    const t = ev?.target;
    if (!t?.closest) return;
    if (t.closest('[data-sim-news-close]')) { hide(); return; }
    if (t.closest('[data-sim-news-gear]')) { settingsOpen = !settingsOpen; if (settingsOpen) stopHideTimer(); render(); if (!settingsOpen) resumeHide(); return; }
    if (t.closest('[data-sim-news-mute]')) { updatePrefs({ popupMode: 'off' }, '🔇 已切换回放快讯为静默模式（可在事件页重新开启）'); return; }
    const mBtn = t.closest('[data-sim-news-mode]');
    if (mBtn) { const id = mBtn.getAttribute('data-sim-news-mode'); const lbl = POPUP_MODES.find((x) => x.id === id)?.label || id; updatePrefs({ popupMode: id }, `✓ 回放快讯弹窗：${lbl}`); return; }
    const pBtn = t.closest('[data-sim-news-pause]');
    if (pBtn) { const id = pBtn.getAttribute('data-sim-news-pause'); const lbl = AUTO_PAUSE_MODES.find((x) => x.id === id)?.label || id; updatePrefs({ autoPause: id }, `✓ 回放 S 级自动暂停：${lbl}`); return; }
    const stkBtn = t.closest('[data-sim-news-code]');
    if (stkBtn) {
      const code = stkBtn.getAttribute('data-sim-news-code') || '', name = stkBtn.getAttribute('data-sim-news-name') || '';
      if (code) { opts.onOpenKline?.({ code, name }); emitDoc('panel:open-kline', { code, name }); }
      return;
    }
    const ttlBtn = t.closest('[data-sim-news-uid]');
    if (ttlBtn) {
      const uid = ttlBtn.getAttribute('data-sim-news-uid') || '';
      opts.onSelectNews?.({ uid });
      emitDoc('panel:open-card', { cardId: 'event.main', args: { tab: 'news', openNewsUid: uid } });
      return;
    }
    if (t.closest('[data-sim-news-more]')) {
      opts.onSelectNews?.({ uid: '' });
      emitDoc('panel:open-card', { cardId: 'event.main', args: { tab: 'news' } });
    }
  }

  function show(rawItems, showOpts = {}) {
    if (destroyed) return { shown: false, count: 0 };
    const prefs = readReplayNewsPrefs(ls), paused = Boolean(showOpts?.paused), fast = Boolean(showOpts?.fast);
    const inc = filterIncomingItems(rawItems, prefs, { fast });
    if (!inc.length) return { shown: false, count: 0 };
    const hasS = inc.some((r) => gradeOf(r) === 'S'), now = nowFn();
    const isVisible = Boolean(activeItems.length && (!popEl || !popEl.hidden));
    if (!hasS && !paused && lastNonSPopAt > 0 && (now - lastNonSPopAt) < cooldownMs) {
      if (!isVisible) return { shown: false, suppressedByCooldown: true, count: 0 };
      activeItems = mergeItems(activeItems, inc);
      render();
      return { shown: true, cooldownMerged: true, count: activeItems.length };
    }
    if (!hasS) lastNonSPopAt = now;
    activeItems = (isVisible && (pinned || paused)) ? mergeItems(activeItems, inc) : inc;
    pinned = Boolean(paused);
    render();
    if (pinned) stopHideTimer();
    else armHide(activeItems.some((r) => gradeOf(r) === 'S') ? hideSMs : hideAMs);
    return { shown: true, cooldownMerged: false, pinned, count: activeItems.length };
  }

  function handleEvent(payload) {
    if (!payload || typeof payload !== 'object') return null;
    if (payload.action === 'clear') { hide(); lastNonSPopAt = 0; return null; }
    if (payload.action === 'destroy') { destroy(); return null; }
    if (payload.action === 'show') return show(payload.items, payload);
    return null;
  }

  function destroy() {
    if (destroyed) return;
    destroyed = true; hide(); lastNonSPopAt = 0;
    if (popEl) {
      popEl.removeEventListener?.('mouseenter', pauseHide);
      popEl.removeEventListener?.('mouseleave', resumeHide);
      popEl.removeEventListener?.('focusin', pauseHide);
      popEl.removeEventListener?.('focusout', resumeHide);
      popEl.removeEventListener?.('click', onBoxClick);
      popEl.remove?.();
      popEl = null;
    }
  }

  return {
    show, hide, clear: () => { hide(); lastNonSPopAt = 0; }, destroy, handleEvent,
    getPrefs: () => readReplayNewsPrefs(ls), setPrefs: (p) => updatePrefs(p),
    getState: () => ({ visible: Boolean(activeItems.length && (!popEl || !popEl.hidden)), items: activeItems.slice(), pinned, settingsOpen }),
    getElement: () => popEl,
  };
}

let defaultBridgeUnreg = null, defaultCtl = null;
export function attachToSimShell(shell) {
  const target = shell || (typeof window !== 'undefined' ? window.__v2SimShell : null);
  if (!target?.registerNewsPopup) return null;
  if (!defaultCtl) defaultCtl = createReplayNewsPopupController();
  defaultBridgeUnreg?.();
  defaultBridgeUnreg = target.registerNewsPopup((payload) => {
    if (payload?.action === 'destroy') {
      defaultCtl?.destroy(); defaultCtl = null; defaultBridgeUnreg = null;
      return;
    }
    defaultCtl?.handleEvent(payload);
  });
  return defaultCtl;
}

if (typeof window !== 'undefined' && window.__v2SimShell?.registerNewsPopup) {
  attachToSimShell(window.__v2SimShell);
}
