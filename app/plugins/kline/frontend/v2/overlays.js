/**
 * K线 v2 标签层、悬停级联右键菜单集成、自选分组浮层与复权详情卡（纯 ESM，零裸色值）。
 * 复用 ../labels.js 与 ./ctx_menu.js；直接订阅 store，零 sim 耦合。
 */

import {
  COLORS as LAB_COLORS, SHAPES as LAB_SHAPES, SHAPE_LABEL, DEFAULT_COLOR as LAB_DEF_COLOR,
  MAX_PER_CODE as LAB_MAX, TEXT_MAX as LAB_TEXT_MAX,
  readAll as readAllLabels, readCode as readLabels, readOn as readLabelsOn, writeOn as writeLabelsOn,
  addLabel, updateLabel, removeLabel, clearCode as clearCodeLabels,
} from '../labels.js?v=0.9.72';
import { createCtxMenu, readAuxFlags } from './ctx_menu.js?v=0.9.72';
import { applyAuxLock, isHelperLineLocked, readAuxLock, setAllAuxLock, toggleAuxBucketLock, toggleSingleLineLock } from './helper_line_drag.js?v=0.9.72';

const POP_ID = 'klv2-popover';
const DLG_ID = 'klv2-dialog';
const ALERT_KINDS = {
  PRICE_BELOW: 1, PRICE_ABOVE: 1, LINE_BELOW: 1, MA_BELOW: 1,
  MA_ABOVE: 1, PRICE_TOUCH_HOLD: 1, LINE_TOUCH_HOLD: 1,
  PULLBACK_MA: 1, PULLBACK_KEYK: 1,
};
const LINE_ALERT_KINDS = { LINE_BELOW: 1, MA_BELOW: 1, MA_ABOVE: 1, LINE_TOUCH_HOLD: 1, PULLBACK_MA: 1 };

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtP = (v) => (v != null && Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v).toFixed(2) : null);
const postJson = (url, body) => jsonFetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

function clampEl(el, x, y) {
  if (typeof window === 'undefined' || !el) return;
  let minY = 8;
  try { const hv = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--sim-hud-h')); if (Number.isFinite(hv) && hv > 0) minY = hv + 8; } catch (e) {}
  el.style.left = '0px'; el.style.top = '0px';
  const r = el.getBoundingClientRect();
  el.style.left = Math.min(Math.max(8, x), Math.max(8, window.innerWidth - r.width - 8)) + 'px';
  el.style.top = Math.min(Math.max(minY, y), Math.max(minY, window.innerHeight - r.height - 8)) + 'px';
}
async function jsonFetch(url, opt) {
  const r = await fetch(url, opt || { cache: 'no-store' });
  const j = await r.json().catch(() => null);
  if (!r.ok) throw new Error((j && (j.detail || j.error)) || ('HTTP ' + r.status));
  return j;
}

export function createOverlayController(store, dataCache, callbacks) {
  const cb = callbacks || {};
  let stageEl = null; let labelsEl = null; let adjEl = null; let dlgEl = null;
  let watchGroups = null; let watchSet = new Set(); let watchGroupOf = Object.create(null); let selPoolSet = new Set();
  let alerts = []; let watchAnchor = null; let cleanups = [];
  let watchSeq = 0; let alertsSeq = 0;

  const stNow = () => (store?.get ? store.get() : { code: '', name: '', period: 'd', list: [], settings: { tools: {} }, marks: {} });
  const toast = (msg, kind) => { cb.onToast?.(msg, kind || 'ok'); };
  const isWatchHidden = () => { const p = cb.getChromePolicy?.(); return !!(p && (p.hideWatch || p.blindMask)); };
  const notifyWatch = () => {
    if (typeof window !== 'undefined') {
      window.__watchSet = watchSet; window.__watchGroups = watchGroups;
      window.__watchGroupOf = watchGroupOf; window.__selPoolSet = selPoolSet;
      try { if (typeof window.onWatchlistChanged === 'function') window.onWatchlistChanged(); } catch (e) {}
    }
    const c = stNow().code;
    cb.onWatchChange?.(!!(c && watchSet.has(c)), (c && watchGroupOf[c]) || '');
  };
  const syncLabelsRemote = () => { try { store?.syncAnnotations?.({ labels: readAllLabels(null) }); } catch (e) {} };

  async function syncWatchState(code) {
    if (isWatchHidden()) return false;
    const codeAt = String(code || stNow().code || '').trim().toUpperCase();
    const mySeq = ++watchSeq;
    try {
      const [wd, sp] = await Promise.all([
        jsonFetch('/api/watchlist.json').catch(() => null),
        jsonFetch('/api/selection_pool').catch(() => null),
      ]);
      const curCode = String(stNow().code || '').trim().toUpperCase();
      if (mySeq !== watchSeq || (codeAt && curCode !== codeAt)) return false;
      if (wd) {
        watchGroups = (wd.groups || []).filter((g) => g && g.kind === 'stock').sort((a, b) => (Number(a.order) || 0) - (Number(b.order) || 0));
        watchSet = new Set(); watchGroupOf = Object.create(null);
        (wd.items || []).forEach((x) => { if (x?.kind === 'stock' && x.code) { watchSet.add(x.code); watchGroupOf[x.code] = x.group || ''; } });
      }
      if (sp) selPoolSet = new Set((sp.items || []).map((x) => x.code).filter(Boolean));
      notifyWatch();
      if (ctxMenu.isOpen()) ctxMenu.refresh();
      const pop = typeof document !== 'undefined' ? document.getElementById(POP_ID) : null;
      if (pop && !pop.hidden && pop.dataset.owner === 'watch' && watchAnchor) renderWatchPop(pop);
    } catch (e) {}
    return !!(codeAt && watchSet.has(codeAt));
  }

  async function loadAlerts(code) {
    if (cb.skipRemoteAlerts?.()) { alerts = []; return alerts; }
    const codeAt = String(code || stNow().code || '').trim().toUpperCase();
    if (!codeAt) { alerts = []; return alerts; }
    const mySeq = ++alertsSeq;
    try {
      const j = await jsonFetch('/api/p/alert/alert/list');
      if (mySeq !== alertsSeq || String(stNow().code || '').trim().toUpperCase() !== codeAt) return alerts;
      alerts = ((j && j.plans) || []).filter((p) => p && p.code === codeAt && ALERT_KINDS[p.kind]).map((p) => {
        const isLine = !!LINE_ALERT_KINDS[p.kind];
        const maKey = p.ma || ((p.kind === 'MA_BELOW' || p.kind === 'MA_ABOVE') ? (p.line || 'ma5') : '');
        const lineKey = p.line || maKey || (isLine ? 'white' : '');
        const numVal = p.value != null && Number.isFinite(Number(p.value)) && Number(p.value) > 0 ? Number(p.value) : null;
        const distVal = p.dist_pct != null && Number.isFinite(Number(p.dist_pct)) ? Number(p.dist_pct) : null;
        return {
          dp_id: p.dp_id, kind: isLine ? 'line' : 'price', raw_kind: p.kind, kind_cn: p.kind_cn || '',
          line: lineKey, ma: maKey, tag: p.level_tag || '', op: p.op || '<',
          price: isLine ? null : numVal, value: numVal,
          trigger_desc: p.trigger_desc || p.badge || p.condition_text || p.theme || '',
          dist_pct: distVal, days_remaining: p.days_remaining != null ? p.days_remaining : null,
          enabled: p.enabled !== false, lit: p.lit !== false, state: p.state || '', theme: p.theme || '',
        };
      });
      cb.onAlertsChange?.(alerts);
      if (ctxMenu.isOpen()) ctxMenu.refresh();
    } catch (e) {
      if (mySeq === alertsSeq && String(stNow().code || '').trim().toUpperCase() === codeAt) alerts = [];
    }
    return alerts;
  }

  async function watchAdd(gid, autoMmdd) {
    const s = stNow(); if (!s.code) return;
    const body = { kind: 'stock', code: s.code, name: s.name || '' };
    if (autoMmdd) body.autoMmdd = true; else if (gid) body.group = gid;
    try {
      const j = await postJson('/api/watchlist/add', body);
      watchSet.add(s.code); watchGroupOf[s.code] = j?.group || gid || ''; notifyWatch();
      const gn = j?.group_name || (watchGroups || []).find((g) => g.id === (gid || j?.group))?.name || gid || '自选';
      toast(autoMmdd ? ('已加入今日选股组「' + gn + '」') : ('已加入「' + gn + '」'), 'ok');
      if (autoMmdd) syncWatchState(s.code);
    } catch (e) { toast('加入自选失败：' + e.message, 'err'); }
  }
  async function watchRemove() {
    const s = stNow(); if (!s.code) return;
    try { await postJson('/api/watchlist/remove', { code: s.code }); watchSet.delete(s.code); delete watchGroupOf[s.code]; notifyWatch(); toast('已移出自选', 'ok'); }
    catch (e) { toast('移出失败：' + e.message, 'err'); }
  }
  async function toggleSelPool() {
    const s = stNow(); if (!s.code) return; const on = selPoolSet.has(s.code);
    try {
      await postJson(on ? '/api/selection_pool/remove' : '/api/selection_pool/add', on ? { code: s.code } : { code: s.code, name: s.name || '', group: '', sig: '' });
      if (on) selPoolSet.delete(s.code); else selPoolSet.add(s.code);
      notifyWatch(); toast(on ? '已移出当日选股池' : '已加入当日选股池', 'ok');
    } catch (e) { toast('选股池操作失败：' + e.message, 'err'); }
  }
  async function addAlert(type, extra) {
    const s = stNow(); if (!s.code) return;
    const body = Object.assign({ action: 'add', code: s.code, name: s.name || '', type, source: 'kline', window: '09:35-14:55' }, extra || {});
    if ((type === 'PRICE_BELOW' || type === 'PRICE_ABOVE') && !(Number(body.value) > 0)) return toast('请先指向有效价格', 'warn');
    if (typeof cb.onSubmitAlert === 'function') {
      try { await cb.onSubmitAlert(body); toast('已设预警', 'ok'); } catch (e) { toast('设预警失败：' + e.message, 'err'); }
      return;
    }
    try {
      const j = await postJson('/api/p/alert/alert/write', body);
      if (!j?.ok) return toast('设预警失败：' + (j?.error || '未知'), 'err');
      toast(j.duplicate ? '该预警已存在' : ('已设预警：' + (j.entry?.theme || type)), j.duplicate ? 'warn' : 'ok');
      loadAlerts(s.code);
    } catch (e) { toast('设预警失败：' + e.message, 'err'); }
  }
  async function delAlert(dpId) {
    if (!dpId) return;
    try { const j = await postJson('/api/p/alert/alert/write', { action: 'remove', dp_id: dpId }); if (!j?.ok) return toast('删预警失败：' + (j?.error || '未知'), 'err'); toast('已删预警', 'ok'); loadAlerts(stNow().code); }
    catch (e) { toast('删预警失败：' + e.message, 'err'); }
  }
  function updateAlertLocal(dpId, patch) {
    if (!dpId || !patch) return;
    let hit = false;
    alerts = alerts.map((a) => (!a || String(a.dp_id) !== String(dpId) ? a : (hit = true, Object.assign({}, a, patch))));
    if (hit) { cb.onAlertsChange?.(alerts); if (ctxMenu.isOpen()) ctxMenu.refresh(); }
  }

  // ---------------- 本票用户标签层 & 弹窗 ----------------
  function renderLabels() {
    if (!labelsEl) return;
    const s = stNow();
    if (!s.open || !s.code || cb.getChromePolicy?.()?.blindMask) { labelsEl.hidden = true; labelsEl.innerHTML = ''; return; }
    const list = readLabels(null, s.code);
    const on = readLabelsOn(null);
    labelsEl.innerHTML = '';
    labelsEl.hidden = !on || !list.length;
    if (labelsEl.hidden) return;
    list.forEach((lb, idx) => {
      const chip = Object.assign(document.createElement('span'), { className: 'klv2-lab-chip is-' + lb.shape, title: lb.text + '（双击编辑 · 右键改样式）' });
      chip.style.color = lb.color; chip.dataset.idx = String(idx);
      chip.append(Object.assign(document.createElement('i'), { className: 'klv2-lab-dot' }), Object.assign(document.createElement('span'), { className: 'klv2-lab-txt', textContent: lb.text }));
      labelsEl.appendChild(chip);
    });
  }
  function closeDialog() { if (dlgEl) { dlgEl.hidden = true; dlgEl.innerHTML = ''; } }
  function openLabelDialog(existing) {
    if (typeof document === 'undefined') return;
    closeMenus();
    const s = stNow(); if (!s.code) return;
    const list = readLabels(null, s.code);
    const editIdx = (existing && existing.index != null) ? Number(existing.index) : (typeof existing === 'number' ? existing : null);
    const cur = (editIdx != null && list[editIdx]) ? list[editIdx] : (existing && typeof existing === 'object' && existing.text ? existing : null);
    let color = cur ? cur.color : LAB_DEF_COLOR;
    let shape = cur ? cur.shape : 'fill';
    if (!dlgEl) {
      dlgEl = document.getElementById(DLG_ID);
      if (!dlgEl) { dlgEl = document.createElement('div'); dlgEl.id = DLG_ID; dlgEl.className = 'klv2-dialog notranslate'; dlgEl.setAttribute('translate', 'no'); document.body.appendChild(dlgEl); }
    }
    dlgEl.hidden = false;
    dlgEl.innerHTML = '<div class="klv2-dialog-box" role="dialog">'
      + '<div class="klv2-dialog-hd"><span>' + (editIdx != null ? '编辑标签' : '新建标签') + '</span><span class="klv2-ctx-hint">' + esc(s.code) + '</span></div>'
      + '<input class="klv2-input" data-f="txt" maxlength="' + LAB_TEXT_MAX + '" placeholder="例如：放量突破 / 观察回踩">'
      + '<div class="klv2-pop-sec">颜色</div><div class="klv2-pop-sws" data-f="sws"></div>'
      + '<div class="klv2-pop-sec">形态</div><div class="klv2-seg" data-f="shps"></div>'
      + '<div class="klv2-pop-row"><span class="klv2-ctx-hint">预览</span><span data-f="pv" class="klv2-lab-chip"></span></div>'
      + '<div class="klv2-ctx-hint" data-f="err">Enter 保存 · Esc 取消 · 每票最多 ' + LAB_MAX + ' 条</div>'
      + '<div class="klv2-dialog-ft"><button type="button" class="klv2-dialog-btn" data-act="cancel">取消</button>'
      + '<button type="button" class="klv2-dialog-btn is-primary" data-act="ok">' + (editIdx != null ? '保存' : '添加') + '</button></div></div>';
    const inp = dlgEl.querySelector('[data-f="txt"]'); const sws = dlgEl.querySelector('[data-f="sws"]');
    const shps = dlgEl.querySelector('[data-f="shps"]'); const pv = dlgEl.querySelector('[data-f="pv"]'); const errEl = dlgEl.querySelector('[data-f="err"]');
    inp.value = cur?.text || '';
    LAB_COLORS.forEach((c) => { const b = Object.assign(document.createElement('button'), { type: 'button', className: 'klv2-pop-sw' + (c === color ? ' is-on' : '') }); b.style.background = c; b.dataset.color = c; sws.appendChild(b); });
    LAB_SHAPES.forEach((k) => { const b = Object.assign(document.createElement('button'), { type: 'button', className: 'klv2-seg-btn' + (k === shape ? ' is-on' : ''), textContent: SHAPE_LABEL[k] || k }); b.dataset.shape = k; shps.appendChild(b); });
    const paint = () => {
      pv.className = 'klv2-lab-chip is-' + shape; pv.style.color = color; pv.innerHTML = '';
      pv.append(Object.assign(document.createElement('i'), { className: 'klv2-lab-dot' }), Object.assign(document.createElement('span'), { className: 'klv2-lab-txt', textContent: inp.value.trim() || '标签预览' }));
    };
    const commit = () => {
      const res = editIdx != null ? updateLabel(null, s.code, editIdx, { text: inp.value, color, shape }) : addLabel(null, s.code, { text: inp.value, color, shape });
      if (!res.ok) { errEl.textContent = res.reason; errEl.className = 'klv2-ctx-hint is-danger'; inp.focus(); return; }
      closeDialog(); renderLabels(); syncLabelsRemote();
    };
    paint(); setTimeout(() => { inp.focus(); inp.select(); }, 20);
    inp.oninput = paint;
    inp.onkeydown = (ke) => { if (ke.key === 'Enter') { ke.preventDefault(); ke.stopPropagation(); commit(); } else if (ke.key === 'Escape') { ke.preventDefault(); ke.stopPropagation(); closeDialog(); } };
    dlgEl.onclick = (e) => {
      if (e.target === dlgEl) return closeDialog();
      const sw = e.target?.closest?.('.klv2-pop-sw');
      if (sw) { color = sw.dataset.color; sws.querySelectorAll('.klv2-pop-sw').forEach((x) => x.classList.toggle('is-on', x === sw)); return paint(); }
      const sb = e.target?.closest?.('.klv2-seg-btn');
      if (sb) { shape = sb.dataset.shape; shps.querySelectorAll('.klv2-seg-btn').forEach((x) => x.classList.toggle('is-on', x === sb)); return paint(); }
      if (e.target?.closest?.('[data-act="cancel"]')) return closeDialog();
      if (e.target?.closest?.('[data-act="ok"]')) commit();
    };
  }

  // ---------------- 悬停级联右键菜单集成 (ctx_menu.js) ----------------
  function openOrder(opts) {
    closeMenus();
    if (typeof cb.onOrder === 'function') cb.onOrder(opts);
    else if (store?.toggleRightDrawer) { store.setRightDrawerTab?.('order'); if (!stNow().rightDrawerOpen) store.toggleRightDrawer('order'); }
  }
  const ctxMenu = createCtxMenu({
    getState: stNow,
    getLastPrice: () => cb.getLastPrice?.(),
    getChipLabel: (idx) => readLabels(null, stNow().code)[idx] || null,
    onPreviewLine: (p, side, lbl) => cb.onPreviewLine?.(p, side, lbl),
    onClearPreview: () => cb.onClearPreview?.(),
    buildSnapshot: (ctx) => ({
      state: stNow(), price: ctx.price, period: ctx.period,
      lastPrice: cb.getLastPrice?.(), alerts, hitLine: ctx.hitLine || null,
      watchGroups, watchSet, watchGroupOf, selPoolSet,
      labels: readLabels(null, stNow().code), labelsOn: readLabelsOn(null),
      chromePolicy: cb.getChromePolicy?.(), headerName: cb.getHeaderName?.(),
    }),
    onAction(act, info) {
      const ds = info?.dataset || {}; const ctx = info?.ctx || {}; const s = stNow(); const p = fmtP(ctx.price);
      if (act === 'buy' || act === 'sell') { openOrder({ side: act, price: p ? Number(p) : null, tab: act }); return; }
      if (act === 'order_list') { openOrder({ tab: 'list' }); return; }
      if (act === 'cond_pick') { openOrder({ tab: 'cond', price: p ? Number(p) : null, condType: ds.ctype }); return; }
      if (act === 'alert_drag') {
        const px = Number(ds.price) > 0 ? Number(ds.price) : (p ? Number(p) : cb.getLastPrice?.());
        cb.onDragAdjust?.({ mode: 'alert', price: px, pane: ctx.pane || 'candle' });
        return 'keep_preview';
      }
      if (act === 'alert_add') {
        const tp = ds.type;
        const ex = tp === 'LINE_BELOW' ? { line: ds.line, dynamic: true } : (tp === 'MA_BELOW' ? { ma: ds.ma, dynamic: true } : { value: Number(ds.price) });
        addAlert(tp, ex); return;
      }
      if (act === 'alert_del') { delAlert(ds.dp); return ds.close === '1' ? undefined : 'keep'; }
      if (act === 'order_cancel_line') { cb.onCancelOrder?.(ds.oid); return; }
      if (act === 'cond_cancel_line') { cb.onCancelCond?.(ds.cid); return; }
      if (act === 'aux_lock_all') {
        const want = !readAuxLock(s).all;
        applyAuxLock(store, setAllAuxLock(s, want));
        toast(want ? '已锁定全部辅助线（防误触）' : '已解锁全部辅助线', 'ok');
        return;
      }
      if (act === 'aux_lock_cat') {
        applyAuxLock(store, toggleAuxBucketLock(s, ds.cat, cb.getHelperLines?.() || []));
        return 'keep';
      }
      if (act === 'aux_lock_line') {
        const line = { id: ds.lid, kind: ds.lkind };
        const next = toggleSingleLineLock(s, line, cb.getHelperLines?.() || []);
        applyAuxLock(store, next);
        const nowL = isHelperLineLocked({ settings: { tools: { auxLock: next } } }, line);
        toast(nowL ? '已锁定该辅助线（防误触）' : '已解锁该辅助线（允许拖动）', 'ok');
        return;
      }
      if (act === 'aux_toggle') {
        const cur = readAuxFlags(s); const k = ds.aux;
        if (k) {
          const next = !cur[k];
          if (typeof store?.setAuxLines === 'function') store.setAuxLines({ [k]: next });
          else if (k === 'order') store?.setMarks?.({ order: next });
        }
        return 'keep';
      }
      if (act === 'aux_set_all') {
        store?.setAuxLines?.(info.flags);
        toast(info.enteringPure ? '已开启极简纯 K 线模式（隐藏全部辅助线）' : '已恢复交易与辅助线', 'ok');
        return 'keep';
      }
      if (act === 'draw_tool') { cb.onSelectDrawTool?.(ds.tool); return; }
      if (act === 'draw_clear') { cb.onClearDrawings?.(); return; }
      if (act === 'watch_grp') {
        const gid = ds.gid; const on = watchSet.has(s.code) && watchGroupOf[s.code] === gid;
        if (on) watchRemove(); else watchAdd(gid, false);
        return;
      }
      if (act === 'watch_sel') { watchAdd('', true); return; }
      if (act === 'sel_pool') { toggleSelPool(); return; }
      if (act === 'watch_off') { watchRemove(); return; }
      if (act === 'lab_new') { openLabelDialog(null); return; }
      if (act === 'lab_show') { writeLabelsOn(null, !readLabelsOn(null)); renderLabels(); return 'keep'; }
      if (act === 'lab_clear') { clearCodeLabels(null, s.code); renderLabels(); syncLabelsRemote(); return; }
      if (act === 'chip_edit') { openLabelDialog(Number(ds.idx)); return; }
      if (act === 'chip_del') { removeLabel(null, s.code, Number(ds.idx)); renderLabels(); syncLabelsRemote(); return; }
      if (act === 'chip_col') { updateLabel(null, s.code, Number(ds.idx), { color: ds.c }); renderLabels(); syncLabelsRemote(); return 'keep'; }
      if (act === 'chip_shp') { updateLabel(null, s.code, Number(ds.idx), { shape: ds.sh }); renderLabels(); syncLabelsRemote(); return 'keep'; }
      if (act === 'copy_price' && p) {
        try { navigator.clipboard?.writeText?.(p); } catch (e) {}
        toast('已复制价位 ¥' + p, 'ok'); return;
      }
      if (act === 'reset') { cb.onResetView?.(); return; }
      if (act === 'open_settings') { cb.onOpenSettings?.(); return; }
    },
  });

  function openContextMenu(ev, ctx) {
    closeWatchPop();
    const s = stNow();
    ctxMenu.open(ev, Object.assign({ period: s.period }, ctx || {}));
    syncWatchState(s.code);
    loadAlerts(s.code);
  }

  // ---------------- 顶栏 ★ 自选分组 Popover ----------------
  function closeWatchPop() {
    if (typeof document === 'undefined') return;
    const pop = document.getElementById(POP_ID);
    if (pop && pop.dataset.owner === 'watch') { pop.hidden = true; pop.innerHTML = ''; pop.dataset.owner = ''; }
    watchAnchor = null;
  }
  function renderWatchPop(pop) {
    const s = stNow(); const inW = !!(s.code && watchSet.has(s.code)); const curG = (s.code && watchGroupOf[s.code]) || ''; const inP = !!(s.code && selPoolSet.has(s.code));
    const rows = watchGroups ? watchGroups.map((g) => {
      const on = inW && curG === g.id;
      return '<div class="klv2-pop-row' + (on ? ' is-on' : '') + '" data-wact="grp" data-gid="' + esc(g.id) + '"><span>' + esc(g.name) + '</span><span>' + (on ? '★' : '☆') + '</span></div>';
    }).join('') : '<div class="klv2-empty">加载分组中…</div>';
    pop.innerHTML = '<div class="klv2-pop-hd"><span>自选分组 · ' + esc(s.name || s.code) + '</span><button type="button" class="klv2-mini-btn" data-wact="close">✕</button></div>'
      + rows + '<div class="klv2-pop-row" data-wact="sel"><span>加入今日选股组</span><span>★</span></div>'
      + '<div class="klv2-pop-row' + (inP ? ' is-on' : '') + '" data-wact="pool"><span>' + (inP ? '移出当日选股池' : '加入当日选股池') + '</span><span>' + (inP ? '✓' : '＋') + '</span></div>'
      + (inW ? '<div class="klv2-pop-row is-danger" data-wact="off"><span>移出自选</span><span>☆</span></div>' : '');
    pop.onclick = (e) => {
      const row = e.target?.closest?.('[data-wact]'); if (!row || pop.dataset.owner !== 'watch') return;
      e.stopPropagation(); const wa = row.dataset.wact;
      if (wa === 'close') return closeWatchPop();
      if (wa === 'grp') { const gid = row.dataset.gid; const on = watchSet.has(s.code) && watchGroupOf[s.code] === gid; closeWatchPop(); return on ? watchRemove() : watchAdd(gid, false); }
      if (wa === 'sel') { closeWatchPop(); return watchAdd('', true); }
      if (wa === 'pool') { closeWatchPop(); return toggleSelPool(); }
      if (wa === 'off') { closeWatchPop(); return watchRemove(); }
    };
  }
  function openWatchPopover(anchorEl) {
    if (typeof document === 'undefined' || isWatchHidden()) return;
    closeMenus();
    let pop = document.getElementById(POP_ID);
    if (!pop) { pop = document.createElement('div'); pop.id = POP_ID; pop.className = 'klv2-pop'; document.body.appendChild(pop); }
    watchAnchor = anchorEl; pop.dataset.owner = 'watch'; pop.hidden = false;
    renderWatchPop(pop);
    const r = anchorEl?.getBoundingClientRect ? anchorEl.getBoundingClientRect() : { left: 120, bottom: 44 };
    clampEl(pop, r.left, r.bottom + 6);
    syncWatchState(stNow().code);
  }

  // ---------------- XDXR 复权详情卡 (.klv2-adj-tip) ----------------
  function showXdxrTip(ev, x, y) {
    if (!adjEl || !ev) return;
    const ds = String(ev.date || '').replace(/\D/g, '');
    const ymd = ds.length >= 8 ? (ds.slice(0, 4) + '-' + ds.slice(4, 6) + '-' + ds.slice(6, 8)) : (ev.date || '—');
    const f2 = (v) => (v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toFixed(2));
    const rows = ['<div class="klv2-ri-k">日期</div><div class="klv2-ri-v">' + esc(ymd) + '</div>',
      '<div class="klv2-ri-k">类型</div><div class="klv2-ri-v">' + esc(ev.type || '除权除息') + '</div>'];
    if (ev.fenhong) rows.push('<div class="klv2-ri-k">每10股派息</div><div class="klv2-ri-v">' + f2(ev.fenhong) + ' 元</div>');
    if (ev.songzhuangu) rows.push('<div class="klv2-ri-k">每10股送转</div><div class="klv2-ri-v">' + f2(ev.songzhuangu) + ' 股</div>');
    if (ev.peigu) rows.push('<div class="klv2-ri-k">每10股配股</div><div class="klv2-ri-v">' + f2(ev.peigu) + ' 股 @ ' + f2(ev.peigujia) + '</div>');
    adjEl.innerHTML = '<div class="klv2-ri-grid">' + rows.join('') + '</div>';
    adjEl.style.display = 'block';
    const w = stageEl ? stageEl.clientWidth : 600; const h = stageEl ? stageEl.clientHeight : 400;
    let lx = (Number(x) || 40) + 12; let ty = (Number(y) || 40) - adjEl.offsetHeight - 8;
    if (lx + adjEl.offsetWidth > w - 12) lx = Math.max(8, (Number(x) || 40) - adjEl.offsetWidth - 12);
    if (ty < 8) ty = Math.min(h - adjEl.offsetHeight - 8, (Number(y) || 40) + 12);
    adjEl.style.left = Math.max(8, lx) + 'px'; adjEl.style.top = Math.max(8, ty) + 'px';
  }
  const hideXdxrTip = () => { if (adjEl) adjEl.style.display = 'none'; };

  // ---------------- 生命周期与挂载 ----------------
  function closeMenus(opts) {
    ctxMenu.close(opts); closeWatchPop(); closeDialog(); hideXdxrTip();
  }
  function isMenuOpen() {
    const pop = typeof document !== 'undefined' ? document.getElementById(POP_ID) : null;
    return !!(ctxMenu.isOpen() || (dlgEl && !dlgEl.hidden) || (pop && !pop.hidden && pop.dataset.owner === 'watch') || (adjEl && adjEl.style.display === 'block'));
  }
  function unmountDom() {
    closeMenus();
    cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
    if (labelsEl) { labelsEl.remove(); labelsEl = null; }
    if (adjEl) { adjEl.remove(); adjEl = null; }
    stageEl = null;
  }
  function mount(el) {
    unmountDom(); stageEl = el;
    if (!stageEl || typeof document === 'undefined') return false;
    labelsEl = document.createElement('div'); labelsEl.className = 'klv2-labels'; labelsEl.hidden = true;
    adjEl = document.createElement('div'); adjEl.className = 'klv2-adj-tip';
    stageEl.append(labelsEl, adjEl);

    const on = (t, ev, fn, opt) => { t.addEventListener(ev, fn, opt); cleanups.push(() => t.removeEventListener(ev, fn, opt)); };
    on(labelsEl, 'dblclick', (e) => {
      const ch = e.target?.closest?.('.klv2-lab-chip'); if (!ch) return;
      e.preventDefault(); e.stopPropagation(); openLabelDialog(Number(ch.dataset.idx));
    });
    on(labelsEl, 'contextmenu', (e) => {
      const ch = e.target?.closest?.('.klv2-lab-chip'); if (!ch) return;
      e.preventDefault(); e.stopPropagation();
      ctxMenu.openForChip(e, Number(ch.dataset.idx));
    });
    on(document, 'pointerdown', (e) => {
      const t = e.target;
      const pop = document.getElementById(POP_ID);
      if (pop && !pop.hidden && pop.dataset.owner === 'watch' && (!t || (!pop.contains(t) && !(watchAnchor && watchAnchor.contains(t))))) closeWatchPop();
      if (adjEl && adjEl.style.display === 'block' && (!t || !adjEl.contains(t))) hideXdxrTip();
    }, true);
    on(document, 'keydown', (e) => {
      if (e.key === 'Escape' && isMenuOpen()) { e.preventDefault(); e.stopPropagation(); closeMenus(); }
    }, true);
    if (store?.on) {
      cleanups.push(store.on(['code', 'open', 'annotations:loaded'], () => { renderLabels(); hideXdxrTip(); }));
      cleanups.push(store.on('stock:change', (info) => { if (info?.code) { syncWatchState(info.code); loadAlerts(info.code); } }));
    }
    renderLabels();
    if (stNow().code) syncWatchState(stNow().code);
    return true;
  }
  function destroy() {
    watchSeq += 1; alertsSeq += 1;
    unmountDom();
    ctxMenu.destroy();
  }
  return { mount, openContextMenu, openLabelDialog, openWatchPopover, showXdxrTip, hideXdxrTip, closeMenus, isMenuOpen, syncWatchState, loadAlerts, addAlert, delAlert, updateAlertLocal, renderLabels, destroy };
}
