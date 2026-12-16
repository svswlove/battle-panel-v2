/**
 * K线 v2 标签层、悬停级联右键菜单集成、自选分组浮层与复权详情卡（纯 ESM，零裸色值）。
 */

import {
  COLORS as LAB_COLORS, SHAPES as LAB_SHAPES, SHAPE_LABEL, DEFAULT_COLOR as LAB_DEF_COLOR,
  MAX_PER_CODE as LAB_MAX, TEXT_MAX as LAB_TEXT_MAX,
  readAll as readAllLabels, readCode as readLabels, readOn as readLabelsOn, writeOn as writeLabelsOn,
  addLabel, updateLabel, removeLabel, clearCode as clearCodeLabels,
} from '../labels.js?v=0.9.72';
import { createCtxMenu, readAuxFlags } from './ctx_menu.js?v=0.9.72';
import { applyAuxLock, isHelperLineLocked, postJsonApi, readAuxLock, setAllAuxLock, toggleSingleLineLock } from './helper_line_drag.js?v=0.9.72';

const POP_ID = 'klv2-popover', DLG_ID = 'klv2-dialog';
const ALERT_KINDS = { PRICE_BELOW: 1, PRICE_ABOVE: 1, LINE_BELOW: 1, MA_BELOW: 1, MA_ABOVE: 1, PRICE_TOUCH_HOLD: 1, LINE_TOUCH_HOLD: 1, PULLBACK_MA: 1, PULLBACK_KEYK: 1 };
const LINE_ALERT_KINDS = { LINE_BELOW: 1, MA_BELOW: 1, MA_ABOVE: 1, LINE_TOUCH_HOLD: 1, PULLBACK_MA: 1 };
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtP = (v) => (v != null && Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v).toFixed(2) : null);
const jsonGet = async (url) => { const r = await fetch(url, { cache: 'no-store' }), j = await r.json().catch(() => null); if (!r.ok) throw new Error(j?.detail || j?.error || ('HTTP ' + r.status)); return j; };
const postJson = (url, body) => postJsonApi(fetch, url, body);
const fillChip = (el, text, color, shape) => {
  el.className = 'klv2-lab-chip is-' + shape; el.style.color = color; el.innerHTML = '';
  el.append(Object.assign(document.createElement('i'), { className: 'klv2-lab-dot' }), Object.assign(document.createElement('span'), { className: 'klv2-lab-txt', textContent: text }));
};

export function createOverlayController(store, dataCache, callbacks) {
  const cb = callbacks || {};
  let stageEl = null, labelsEl = null, adjEl = null, dlgEl = null, watchGroups = null;
  let watchSet = new Set(), watchGroupOf = Object.create(null), watchGroupsOf = Object.create(null);
  let mmddGroup = '', mmddName = '', alerts = [], watchAnchor = null, cleanups = [], watchSeq = 0, alertsSeq = 0;

  const stNow = () => (store?.get ? store.get() : { code: '', name: '', period: 'd', list: [], settings: { tools: {} }, marks: {} });
  const toast = (msg, kind) => cb.onToast?.(msg, kind || 'ok');
  const isWatchHidden = () => { const p = cb.getChromePolicy?.(); return !!(p && (p.hideWatch || p.blindMask)); };
  const notifyWatch = () => {
    if (typeof window !== 'undefined') { Object.assign(window, { __watchSet: watchSet, __watchGroups: watchGroups, __watchGroupOf: watchGroupOf, __watchGroupsOf: watchGroupsOf }); try { window.onWatchlistChanged?.(); } catch {} }
    const c = stNow().code; cb.onWatchChange?.(!!(c && watchSet.has(c)), (c && watchGroupOf[c]) || '');
  };
  const refreshLabels = () => { renderLabels(); try { store?.syncAnnotations?.({ labels: readAllLabels(null) }); } catch {} };
  const emitWlUpdated = () => { try { document.dispatchEvent(new CustomEvent('panel:watchlist-updated')); } catch {} };

  async function syncWatchState(code) {
    if (isWatchHidden()) return false;
    const codeAt = String(code || stNow().code || '').trim().toUpperCase(), mySeq = ++watchSeq;
    try {
      const [wd, st] = await Promise.all([jsonGet('/api/watchlist.json').catch(() => null), codeAt ? jsonGet('/api/p/watchlist/state?kind=stock&code=' + encodeURIComponent(codeAt)).catch(() => null) : null]);
      if (mySeq !== watchSeq || (codeAt && String(stNow().code || '').trim().toUpperCase() !== codeAt)) return false;
      if (wd) {
        watchGroups = (wd.groups || []).filter((g) => g?.kind === 'stock').sort((a, b) => (Number(a.order) || 0) - (Number(b.order) || 0));
        watchSet = new Set(); watchGroupOf = Object.create(null); watchGroupsOf = Object.create(null);
        (wd.items || []).forEach((x) => { if (x?.kind === 'stock' && x.code) { const gs = Array.isArray(x.groups) && x.groups.length ? x.groups : (x.group ? [x.group] : []); watchSet.add(x.code); watchGroupOf[x.code] = x.group || gs[0] || ''; watchGroupsOf[x.code] = new Set(gs); } });
      }
      if (st && typeof st === 'object') {
        mmddGroup = String(st.mmdd_group || ''); mmddName = String(st.mmdd_name || '');
        if (codeAt && Array.isArray(st.groups)) {
          if (st.groups.length) { watchSet.add(codeAt); watchGroupsOf[codeAt] = new Set(st.groups); watchGroupOf[codeAt] = st.groups[0] || ''; }
          else { watchSet.delete(codeAt); delete watchGroupsOf[codeAt]; delete watchGroupOf[codeAt]; }
        }
      }
      notifyWatch(); if (ctxMenu.isOpen()) ctxMenu.refresh();
      const pop = typeof document !== 'undefined' ? document.getElementById(POP_ID) : null;
      if (pop && !pop.hidden && pop.dataset.owner === 'watch' && watchAnchor) renderWatchPop(pop);
    } catch {}
    return !!(codeAt && watchSet.has(codeAt));
  }

  async function loadAlerts(code) {
    if (cb.skipRemoteAlerts?.()) return (alerts = []);
    const codeAt = String(code || stNow().code || '').trim().toUpperCase(); if (!codeAt) return (alerts = []);
    const mySeq = ++alertsSeq;
    try {
      const j = await jsonGet('/api/p/alert/alert/list');
      if (mySeq !== alertsSeq || String(stNow().code || '').trim().toUpperCase() !== codeAt) return alerts;
      alerts = (j?.plans || []).filter((p) => p && p.code === codeAt && ALERT_KINDS[p.kind]).map((p) => {
        const isLine = !!LINE_ALERT_KINDS[p.kind], maKey = p.ma || ((p.kind === 'MA_BELOW' || p.kind === 'MA_ABOVE') ? (p.line || 'ma5') : '');
        const numVal = p.value != null && Number.isFinite(Number(p.value)) && Number(p.value) > 0 ? Number(p.value) : null;
        return {
          dp_id: p.dp_id, kind: isLine ? 'line' : 'price', raw_kind: p.kind, kind_cn: p.kind_cn || '', line: p.line || maKey || (isLine ? 'white' : ''), ma: maKey, tag: p.level_tag || '', op: p.op || '<',
          price: isLine ? null : numVal, value: numVal, trigger_desc: p.trigger_desc || p.badge || p.condition_text || p.theme || '',
          dist_pct: p.dist_pct != null && Number.isFinite(Number(p.dist_pct)) ? Number(p.dist_pct) : null, days_remaining: p.days_remaining ?? null, enabled: p.enabled !== false, lit: p.lit !== false, state: p.state || '', theme: p.theme || '',
        };
      });
      cb.onAlertsChange?.(alerts); if (ctxMenu.isOpen()) ctxMenu.refresh();
    } catch { if (mySeq === alertsSeq && String(stNow().code || '').trim().toUpperCase() === codeAt) alerts = []; }
    return alerts;
  }

  async function watchAdd(gid, autoMmdd) {
    const s = stNow(); if (!s.code) return;
    try {
      const j = await postJson('/api/watchlist/add', { kind: 'stock', code: s.code, name: s.name || '', ...(autoMmdd ? { autoMmdd: true } : (gid ? { group: gid } : {})) });
      const gn = j?.group_name || (watchGroups || []).find((g) => g.id === (gid || j?.group))?.name || gid || '自选';
      toast(autoMmdd ? `已加入选股「${gn}」` : `已加入「${gn}」`, 'ok'); await syncWatchState(s.code); emitWlUpdated();
    } catch (e) { toast('加入自选失败：' + e.message, 'err'); }
  }
  async function watchRemoveFromGroup(gid, label) {
    const s = stNow(); if (!s.code) return;
    try { await postJson('/api/watchlist/remove', gid ? { code: s.code, group: gid } : { code: s.code }); toast(`已从${label ? `「${label}」` : '自选'}移出`, 'ok'); await syncWatchState(s.code); emitWlUpdated(); }
    catch (e) { toast('移出失败：' + e.message, 'err'); }
  }
  async function watchNewGroup() {
    const s = stNow(), nm = String((s.code && typeof window !== 'undefined' && window.prompt ? window.prompt('新建个股分组名称：') : '') || '').trim();
    if (!nm) return;
    try { const j = await postJson('/api/p/watchlist/group/add', { name: nm, kind: 'stock' }); if (j?.group?.id) await watchAdd(j.group.id, false); else toast('建组失败', 'err'); }
    catch (e) { toast('建组失败：' + e.message, 'err'); }
  }
  async function addAlert(type, extra) {
    const s = stNow(); if (!s.code) return;
    const body = { action: 'add', code: s.code, name: s.name || '', type, source: 'kline', window: '09:35-14:55', ...(extra || {}) };
    if ((type === 'PRICE_BELOW' || type === 'PRICE_ABOVE') && !(Number(body.value) > 0)) return toast('请先指向有效价格', 'warn');
    if (typeof cb.onSubmitAlert === 'function') { try { await cb.onSubmitAlert(body); toast('已设预警', 'ok'); } catch (e) { toast('设预警失败：' + e.message, 'err'); } return; }
    try {
      const j = await postJson('/api/p/alert/alert/write', body); if (!j?.ok) return toast('设预警失败：' + (j?.error || '未知'), 'err');
      toast(j.duplicate ? '该预警已存在' : ('已设预警：' + (j.entry?.theme || type)), j.duplicate ? 'warn' : 'ok'); loadAlerts(s.code);
    } catch (e) { toast('设预警失败：' + e.message, 'err'); }
  }
  async function delAlert(dpId) {
    if (!dpId) return;
    try { const j = await postJson('/api/p/alert/alert/write', { action: 'remove', dp_id: dpId }); if (!j?.ok) return toast('删预警失败：' + (j?.error || '未知'), 'err'); toast('已删预警', 'ok'); loadAlerts(stNow().code); }
    catch (e) { toast('删预警失败：' + e.message, 'err'); }
  }
  function updateAlertLocal(dpId, patch) {
    if (!dpId || !patch) return;
    let hit = false; alerts = alerts.map((a) => (!a || String(a.dp_id) !== String(dpId) ? a : (hit = true, { ...a, ...patch })));
    if (hit) { cb.onAlertsChange?.(alerts); if (ctxMenu.isOpen()) ctxMenu.refresh(); }
  }

  function renderLabels() {
    if (!labelsEl) return;
    const s = stNow();
    if (!s.open || !s.code || cb.getChromePolicy?.()?.blindMask) { labelsEl.hidden = true; labelsEl.innerHTML = ''; return; }
    const list = readLabels(null, s.code), on = readLabelsOn(null);
    labelsEl.innerHTML = ''; labelsEl.hidden = !on || !list.length;
    if (!labelsEl.hidden) list.forEach((lb, idx) => { const chip = Object.assign(document.createElement('span'), { title: lb.text + '（双击编辑 · 右键改样式）' }); chip.dataset.idx = String(idx); fillChip(chip, lb.text, lb.color, lb.shape); labelsEl.appendChild(chip); });
  }
  const closeDialog = () => { if (dlgEl) { dlgEl.hidden = true; dlgEl.innerHTML = ''; } };
  function openLabelDialog(existing) {
    if (typeof document === 'undefined') return;
    closeMenus(); const s = stNow(); if (!s.code) return;
    const list = readLabels(null, s.code), editIdx = existing?.index != null ? Number(existing.index) : (typeof existing === 'number' ? existing : null);
    const cur = (editIdx != null && list[editIdx]) ? list[editIdx] : (existing?.text ? existing : null);
    let color = cur ? cur.color : LAB_DEF_COLOR, shape = cur ? cur.shape : 'fill';
    if (!dlgEl) { dlgEl = document.getElementById(DLG_ID) || Object.assign(document.createElement('div'), { id: DLG_ID, className: 'klv2-dialog notranslate' }); dlgEl.setAttribute('translate', 'no'); if (!dlgEl.parentNode) document.body.appendChild(dlgEl); }
    dlgEl.hidden = false;
    dlgEl.innerHTML = `<div class="klv2-dialog-box" role="dialog"><div class="klv2-dialog-hd"><span>${editIdx != null ? '编辑标签' : '新建标签'}</span><span class="klv2-ctx-hint">${esc(s.code)}</span></div>`
      + `<input class="klv2-input" data-f="txt" maxlength="${LAB_TEXT_MAX}" placeholder="例如：放量突破 / 观察回踩"><div class="klv2-pop-sec">颜色</div><div class="klv2-pop-sws" data-f="sws"></div><div class="klv2-pop-sec">形态</div><div class="klv2-seg" data-f="shps"></div>`
      + `<div class="klv2-pop-row"><span class="klv2-ctx-hint">预览</span><span data-f="pv" class="klv2-lab-chip"></span></div><div class="klv2-ctx-hint" data-f="err">Enter 保存 · Esc 取消 · 每票最多 ${LAB_MAX} 条</div>`
      + `<div class="klv2-dialog-ft"><button type="button" class="klv2-dialog-btn" data-act="cancel">取消</button><button type="button" class="klv2-dialog-btn is-primary" data-act="ok">${editIdx != null ? '保存' : '添加'}</button></div></div>`;
    const q = (f) => dlgEl.querySelector(`[data-f="${f}"]`), inp = q('txt'), sws = q('sws'), shps = q('shps'), pv = q('pv'), errEl = q('err');
    inp.value = cur?.text || '';
    LAB_COLORS.forEach((c) => { const b = Object.assign(document.createElement('button'), { type: 'button', className: 'klv2-pop-sw' + (c === color ? ' is-on' : '') }); b.style.background = c; b.dataset.color = c; sws.appendChild(b); });
    LAB_SHAPES.forEach((k) => { const b = Object.assign(document.createElement('button'), { type: 'button', className: 'klv2-seg-btn' + (k === shape ? ' is-on' : ''), textContent: SHAPE_LABEL[k] || k }); b.dataset.shape = k; shps.appendChild(b); });
    const paint = () => fillChip(pv, inp.value.trim() || '标签预览', color, shape);
    const commit = () => { const res = editIdx != null ? updateLabel(null, s.code, editIdx, { text: inp.value, color, shape }) : addLabel(null, s.code, { text: inp.value, color, shape }); if (!res.ok) { errEl.textContent = res.reason; errEl.className = 'klv2-ctx-hint is-danger'; inp.focus(); return; } closeDialog(); refreshLabels(); };
    paint(); setTimeout(() => { inp.focus(); inp.select(); }, 20);
    inp.oninput = paint; inp.onkeydown = (ke) => { if (ke.key === 'Enter') { ke.preventDefault(); ke.stopPropagation(); commit(); } else if (ke.key === 'Escape') { ke.preventDefault(); ke.stopPropagation(); closeDialog(); } };
    dlgEl.onclick = (e) => {
      if (e.target === dlgEl || e.target?.closest?.('[data-act="cancel"]')) return closeDialog();
      if (e.target?.closest?.('[data-act="ok"]')) return commit();
      const sw = e.target?.closest?.('.klv2-pop-sw'); if (sw) { color = sw.dataset.color; sws.querySelectorAll('.klv2-pop-sw').forEach((x) => x.classList.toggle('is-on', x === sw)); return paint(); }
      const sb = e.target?.closest?.('.klv2-seg-btn'); if (sb) { shape = sb.dataset.shape; shps.querySelectorAll('.klv2-seg-btn').forEach((x) => x.classList.toggle('is-on', x === sb)); paint(); }
    };
  }

  function openOrder(opts) {
    closeMenus();
    if (typeof cb.onOrder === 'function') cb.onOrder(opts);
    else if (store?.toggleRightDrawer) { store.setRightDrawerTab?.('order'); if (!stNow().rightDrawerOpen) store.toggleRightDrawer('order'); }
  }
  const ctxMenu = createCtxMenu({
    getState: stNow, getLastPrice: () => cb.getLastPrice?.(), getChipLabel: (idx) => readLabels(null, stNow().code)[idx] || null,
    onPreviewLine: (p, side, lbl) => cb.onPreviewLine?.(p, side, lbl), onClearPreview: () => cb.onClearPreview?.(),
    buildSnapshot: (ctx) => ({ state: stNow(), price: ctx.price, period: ctx.period, lastPrice: cb.getLastPrice?.(), alerts, hitLine: ctx.hitLine || null, watchGroups, watchSet, watchGroupOf, watchGroupsOf, mmddGroup, mmddName, labels: readLabels(null, stNow().code), labelsOn: readLabelsOn(null), chromePolicy: cb.getChromePolicy?.(), headerName: cb.getHeaderName?.() }),
    onAction(act, info) {
      const ds = info?.dataset || {}, ctx = info?.ctx || {}, s = stNow(), p = fmtP(ctx.price);
      if (act === 'buy' || act === 'sell') return openOrder({ side: act, price: p ? Number(p) : null, tab: act });
      if (act === 'order_list') return openOrder({ tab: 'list' });
      if (act === 'cond_pick') return openOrder({ tab: 'cond', price: p ? Number(p) : null, condType: ds.ctype });
      if (act === 'alert_add') return addAlert(ds.type, ds.type === 'LINE_BELOW' ? { line: ds.line, dynamic: true } : (ds.type === 'MA_BELOW' ? { ma: ds.ma, dynamic: true } : { value: Number(ds.price) }));
      if (act === 'alert_del') { delAlert(ds.dp); return ds.close === '1' ? undefined : 'keep'; }
      if (act === 'order_cancel_line') return cb.onCancelOrder?.(ds.oid);
      if (act === 'cond_cancel_line') return cb.onCancelCond?.(ds.cid);
      if (act === 'aux_lock_all') { const want = !readAuxLock(s).all; applyAuxLock(store, setAllAuxLock(s, want)); return toast(want ? '已锁定全部辅助线（防误触）' : '已解锁全部辅助线', 'ok'); }
      if (act === 'aux_lock_line') { const line = { id: ds.lid, kind: ds.lkind }, next = toggleSingleLineLock(s, line, cb.getHelperLines?.() || []); applyAuxLock(store, next); return toast(isHelperLineLocked({ settings: { tools: { auxLock: next } } }, line) ? '已锁定该辅助线（防误触）' : '已解锁该辅助线（允许拖动）', 'ok'); }
      if (act === 'aux_toggle') { const k = ds.aux; if (k) { const next = !readAuxFlags(s)[k]; if (typeof store?.setAuxLines === 'function') store.setAuxLines({ [k]: next }); else if (k === 'order') store?.setMarks?.({ order: next }); } return 'keep'; }
      if (act === 'aux_set_all') { store?.setAuxLines?.(info.flags); toast(info.enteringPure ? '已开启极简纯 K 线模式（隐藏全部辅助线）' : '已恢复交易与辅助线', 'ok'); return 'keep'; }
      if (act === 'watch_grp') return ds.on === '1' ? watchRemoveFromGroup(ds.gid, ds.gname || '') : watchAdd(ds.gid, false);
      if (act === 'watch_sel') { const gid = ds.gid || mmddGroup; return (ds.on === '1' && gid) ? watchRemoveFromGroup(gid, '选股 ' + (ds.gname || mmddName)) : watchAdd('', true); }
      if (act === 'watch_newgrp') return watchNewGroup();
      if (act === 'lab_new') return openLabelDialog(null);
      if (act === 'lab_show') { writeLabelsOn(null, !readLabelsOn(null)); renderLabels(); return 'keep'; }
      if (act === 'lab_clear') { clearCodeLabels(null, s.code); return refreshLabels(); }
      if (act === 'chip_edit') return openLabelDialog(Number(ds.idx));
      if (act === 'chip_del') { removeLabel(null, s.code, Number(ds.idx)); return refreshLabels(); }
      if (act === 'chip_col') { updateLabel(null, s.code, Number(ds.idx), { color: ds.c }); refreshLabels(); return 'keep'; }
      if (act === 'chip_shp') { updateLabel(null, s.code, Number(ds.idx), { shape: ds.sh }); refreshLabels(); return 'keep'; }
    },
  });
  const openContextMenu = (ev, ctx) => { closeWatchPop(); const s = stNow(); ctxMenu.open(ev, { period: s.period, ...(ctx || {}) }); syncWatchState(s.code); loadAlerts(s.code); };

  function closeWatchPop() { if (typeof document === 'undefined') return; const pop = document.getElementById(POP_ID); if (pop?.dataset.owner === 'watch') { pop.hidden = true; pop.innerHTML = ''; pop.dataset.owner = ''; } watchAnchor = null; }
  function renderWatchPop(pop) {
    const s = stNow(), curSet = (s.code && watchGroupsOf[s.code]) || new Set();
    const menuGs = (watchGroups || []).filter((g) => g && !/^\d{4}$/.test(String(g.name || '').trim()));
    const customIds = new Set(menuGs.filter((g) => g.id !== 'stock_holdings' && g.id !== 'stock_default').map((g) => g.id));
    const inWl = curSet.has('stock_default') || [...curSet].some((gid) => customIds.has(gid)), inMmdd = !!(mmddGroup && curSet.has(mmddGroup));
    const rows = watchGroups ? menuGs.map((g) => { const on = g.id === 'stock_default' ? inWl : curSet.has(g.id); return `<div class="klv2-pop-row${on ? ' is-on' : ''}" data-wact="grp" data-gid="${esc(g.id)}" data-gname="${esc(g.name)}" data-on="${on ? '1' : '0'}"><span>${esc(g.name)}</span><span>${on ? '★' : '☆'}</span></div>`; }).join('') : '<div class="klv2-empty">加载分组中…</div>';
    pop.innerHTML = `<div class="klv2-pop-hd"><span>自选分组 · ${esc(s.name || s.code)}</span><button type="button" class="klv2-mini-btn" data-wact="close">✕</button></div>${rows}<div class="klv2-pop-row${inMmdd ? ' is-on' : ''}" data-wact="sel" data-on="${inMmdd ? '1' : '0'}"><span>${inMmdd ? '已入选股' : '加入选股'}${mmddName ? ` (${esc(mmddName)})` : ''}</span><span>${inMmdd ? '★' : '☆'}</span></div><div class="klv2-pop-row" data-wact="newgrp"><span>新建分组…</span><span>＋</span></div>`;
    pop.onclick = (e) => {
      const row = e.target?.closest?.('[data-wact]'); if (!row || pop.dataset.owner !== 'watch') return;
      e.stopPropagation(); const wa = row.dataset.wact; closeWatchPop();
      if (wa === 'grp') return row.dataset.on === '1' ? watchRemoveFromGroup(row.dataset.gid, row.dataset.gname || '') : watchAdd(row.dataset.gid, false);
      if (wa === 'sel') return (row.dataset.on === '1' && mmddGroup) ? watchRemoveFromGroup(mmddGroup, '选股 ' + mmddName) : watchAdd('', true);
      if (wa === 'newgrp') watchNewGroup();
    };
  }
  function openWatchPopover(anchorEl) {
    if (typeof document === 'undefined' || isWatchHidden()) return;
    closeMenus();
    let pop = document.getElementById(POP_ID);
    if (!pop) { pop = Object.assign(document.createElement('div'), { id: POP_ID, className: 'klv2-pop' }); document.body.appendChild(pop); }
    watchAnchor = anchorEl; pop.dataset.owner = 'watch'; pop.hidden = false; renderWatchPop(pop);
    const r = anchorEl?.getBoundingClientRect?.() || { left: 120, bottom: 44 };
    let minY = 8; try { const hv = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--sim-hud-h')); if (Number.isFinite(hv) && hv > 0) minY = hv + 8; } catch {}
    if (typeof window !== 'undefined') { pop.style.left = '0px'; pop.style.top = '0px'; const pr = pop.getBoundingClientRect(); pop.style.left = Math.min(Math.max(8, r.left), Math.max(8, window.innerWidth - pr.width - 8)) + 'px'; pop.style.top = Math.min(Math.max(minY, r.bottom + 6), Math.max(minY, window.innerHeight - pr.height - 8)) + 'px'; }
    syncWatchState(stNow().code);
  }
  function showXdxrTip(ev, x, y) {
    if (!adjEl || !ev) return;
    const ds = String(ev.date || '').replace(/\D/g, ''), ymd = ds.length >= 8 ? `${ds.slice(0, 4)}-${ds.slice(4, 6)}-${ds.slice(6, 8)}` : (ev.date || '—');
    const f2 = (v) => (v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toFixed(2)), kv = (k, v) => `<div class="klv2-ri-k">${k}</div><div class="klv2-ri-v">${v}</div>`;
    const rows = [kv('日期', esc(ymd)), kv('类型', esc(ev.type || '除权除息')), ...(ev.fenhong ? [kv('每10股派息', f2(ev.fenhong) + ' 元')] : []), ...(ev.songzhuangu ? [kv('每10股送转', f2(ev.songzhuangu) + ' 股')] : []), ...(ev.peigu ? [kv('每10股配股', `${f2(ev.peigu)} 股 @ ${f2(ev.peigujia)}`)] : [])];
    adjEl.innerHTML = `<div class="klv2-ri-grid">${rows.join('')}</div>`; adjEl.style.display = 'block';
    const w = stageEl?.clientWidth || 600, h = stageEl?.clientHeight || 400;
    let lx = (Number(x) || 40) + 12, ty = (Number(y) || 40) - adjEl.offsetHeight - 8;
    if (lx + adjEl.offsetWidth > w - 12) lx = Math.max(8, (Number(x) || 40) - adjEl.offsetWidth - 12);
    if (ty < 8) ty = Math.min(h - adjEl.offsetHeight - 8, (Number(y) || 40) + 12);
    adjEl.style.left = Math.max(8, lx) + 'px'; adjEl.style.top = Math.max(8, ty) + 'px';
  }
  const hideXdxrTip = () => { if (adjEl) adjEl.style.display = 'none'; };
  const closeMenus = (opts) => { ctxMenu.close(opts); closeWatchPop(); closeDialog(); hideXdxrTip(); };
  const isMenuOpen = () => { const pop = typeof document !== 'undefined' ? document.getElementById(POP_ID) : null; return !!(ctxMenu.isOpen() || (dlgEl && !dlgEl.hidden) || (pop && !pop.hidden && pop.dataset.owner === 'watch') || adjEl?.style.display === 'block'); };
  const unmountDom = () => { closeMenus(); cleanups.splice(0).forEach((fn) => { try { fn(); } catch {} }); labelsEl?.remove(); labelsEl = null; adjEl?.remove(); adjEl = null; stageEl = null; };
  function mount(el) {
    unmountDom(); stageEl = el; if (!stageEl || typeof document === 'undefined') return false;
    labelsEl = Object.assign(document.createElement('div'), { className: 'klv2-labels', hidden: true });
    adjEl = Object.assign(document.createElement('div'), { className: 'klv2-adj-tip' });
    stageEl.append(labelsEl, adjEl);
    const on = (t, ev, fn, opt) => { t.addEventListener(ev, fn, opt); cleanups.push(() => t.removeEventListener(ev, fn, opt)); };
    on(labelsEl, 'dblclick', (e) => { const ch = e.target?.closest?.('.klv2-lab-chip'); if (ch) { e.preventDefault(); e.stopPropagation(); openLabelDialog(Number(ch.dataset.idx)); } });
    on(labelsEl, 'contextmenu', (e) => { const ch = e.target?.closest?.('.klv2-lab-chip'); if (ch) { e.preventDefault(); e.stopPropagation(); ctxMenu.openForChip(e, Number(ch.dataset.idx)); } });
    on(document, 'pointerdown', (e) => {
      const t = e.target, pop = document.getElementById(POP_ID);
      if (pop && !pop.hidden && pop.dataset.owner === 'watch' && (!t || (!pop.contains(t) && !watchAnchor?.contains?.(t)))) closeWatchPop();
      if (adjEl?.style.display === 'block' && (!t || !adjEl.contains(t))) hideXdxrTip();
    }, true);
    on(document, 'keydown', (e) => { if (e.key === 'Escape' && isMenuOpen()) { e.preventDefault(); e.stopPropagation(); closeMenus(); } }, true);
    on(document, 'panel:watchlist-updated', () => { const c = stNow().code; if (c) syncWatchState(c); });
    if (store?.on) cleanups.push(store.on(['code', 'open', 'annotations:loaded'], () => { renderLabels(); hideXdxrTip(); }), store.on('stock:change', (info) => { if (info?.code) { syncWatchState(info.code); loadAlerts(info.code); } }));
    renderLabels(); if (stNow().code) syncWatchState(stNow().code); return true;
  }
  const destroy = () => { watchSeq += 1; alertsSeq += 1; unmountDom(); ctxMenu.destroy(); };
  return { mount, openContextMenu, openLabelDialog, openWatchPopover, showXdxrTip, hideXdxrTip, closeMenus, isMenuOpen, syncWatchState, loadAlerts, addAlert, delAlert, updateAlertLocal, renderLabels, destroy };
}
