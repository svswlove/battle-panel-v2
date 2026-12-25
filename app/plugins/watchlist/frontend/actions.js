// 自选池写操作（/api/p/watchlist/*）、搜索下拉、分组管理、聚焦筛选、排序与拖拽
import { esc, errText, LONGPRESS_MS, writeFont } from './css.js';
import { openGroupContextMenu, closeGroupMenu } from './group_menu.js';
import { isMmddGroup } from './render.js';

const LOCKED = new Set(['stock_default', 'sector_default', 'stock_holdings']);

export function bindWatchlistActions({ S, api, wrap, input, drop, search, groups, mmdd, summary, body, fontBox, findGroup, itemsForGroup, loadAll, showMsg, render, renderGroupsOnly, renderFontToggle, emit }) {
  const closeDrop = () => { S.el.drop.hidden = true; S.el.drop.textContent = ''; };
  const closest = (ev, sel) => (ev.target && ev.target.closest ? ev.target.closest(sel) : null);

  const postAct = async (path, payload, errPrefix, onOk, { reloadOnErr = false, clearData = false } = {}) => {
    let okMsg = '';
    try { okMsg = (onOk && onOk(await api.post(path, payload))) || ''; }
    catch (e) { showMsg(errPrefix + '：' + errText(e), true); if (!reloadOnErr) return; }
    if (clearData) S.data = null;
    await loadAll();
    if (okMsg) showMsg(okMsg, false);
  };
  const addItem = async (kind, code, name) => {
    closeDrop(); S.el.input.value = '';
    const cur = findGroup(S.group), wantSec = kind === 'sector', targetGroup = (cur && (cur.kind === 'sector') === wantSec) ? S.group : (wantSec ? 'sector_default' : 'stock_default');
    await postAct('/api/p/watchlist/add', { kind: wantSec ? 'sector' : 'stock', code, name: name || '', group: targetGroup }, '加入失败', () => {
      if (cur && (cur.kind === 'sector') !== wantSec) { S.group = targetGroup; S.filter = ''; }
      if (!wantSec) emit('panel:watchlist-changed', { action: 'add', group: targetGroup, code });
      return '已加入自选池：' + (name || code);
    });
  };
  const removeItem = async (code) => {
    const gname = (findGroup(S.group) || {}).name || '当前分组';
    if (confirm('从「' + gname + '」移出 ' + code + '？')) await postAct('/api/p/watchlist/remove', { code, group: S.group || '' }, '移除失败', () => { S.eod.delete(code); S.live.delete(code); emit('panel:watchlist-changed', { action: 'remove', group: S.group || '', code }); return '已从「' + gname + '」移出：' + code; });
  };
  const moveCard = (code, gid) => { const fromGid = S.group || ''; return postAct('/api/p/watchlist/move', { code, group: gid, from_group: fromGid }, '移动失败', () => { S.group = gid; S.filter = ''; emit('panel:watchlist-changed', { action: 'move', group: gid, from_group: fromGid, code }); }, { reloadOnErr: true }); };
  const reorderGroup = (codes, gid) => (codes.length ? postAct('/api/p/watchlist/reorder', { codes, group: gid }, '排序失败', null, { reloadOnErr: true }) : Promise.resolve());
  const addGroup = async () => {
    let raw = '';
    try { raw = window.prompt('新建个股分组名称：', '') || ''; } catch (e) {}
    const name = String(raw).trim();
    if (name) await postAct('/api/p/watchlist/group/add', { name, kind: 'stock' }, '新建分组失败', (j) => { if (j && j.group && j.group.id) { S.group = j.group.id; S.filter = ''; } return '已新建分组：' + name; });
  };
  const deleteGroup = async (gid) => {
    const g = findGroup(gid);
    if (!g || LOCKED.has(gid) || !window.confirm('删除分组「' + g.name + '」？组内 ' + (Number(g.count) || 0) + ' 张卡片将移入同类型默认分组。')) return;
    await postAct('/api/p/watchlist/group/remove', { id: gid }, '删除分组失败', () => { if (S.group === gid) { S.group = (g.kind === 'sector' ? 'sector_default' : 'stock_default'); S.filter = ''; } return '已删除分组：' + g.name; });
  };
  const renameGroup = async (gid, name) => { const g = findGroup(gid); if (g && name && name !== g.name) await postAct('/api/p/watchlist/group/rename', { id: gid, name }, '改名失败', () => '已改名为：' + name); };

  const startRename = (pill) => {
    if (S.editing || LOCKED.has(pill.dataset.gid)) return;
    const gid = pill.dataset.gid, oldName = pill.dataset.gname || '';
    S.editing = true; pill.textContent = '';
    const box = Object.assign(document.createElement('input'), { className: 'wl-ginput', type: 'text', value: oldName });
    box.setAttribute('aria-label', '分组新名称');
    pill.append(box); box.focus(); box.select();
    let done = false;
    const finish = (commit) => {
      if (done) return;
      done = true; S.editing = false;
      const next = String(box.value || '').trim();
      renderGroupsOnly();
      if (commit && next && next !== oldName) renameGroup(gid, next);
    };
    box.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === 'Escape') { ev.preventDefault(); finish(ev.key === 'Enter'); } });
    box.addEventListener('blur', () => finish(true));
    for (const e of ['mousedown', 'click', 'dblclick']) box.addEventListener(e, (ev) => ev.stopPropagation());
  };

  const renderDrop = (payload) => {
    const sr = (kind, x, cls, tag) => '<div class="wl-sr" data-kind="' + kind + '" data-code="' + esc(x.code) + '" data-name="' + esc(x.name) + '"><span class="wl-sr-nm">' + esc(x.name) + '</span><span class="wl-sr-cd">' + esc(x.code) + '</span><span class="wl-sr-tag' + cls + '">' + tag + '</span></div>';
    const rows = [...((payload && payload.stocks) || []).map((x) => sr('stock', x, x.type === 'etf' ? ' is-etf' : '', x.type === 'etf' ? 'ETF' : '股')), ...((payload && payload.sectors) || []).map((x) => sr('sector', x, ' is-sec', '板块'))];
    S.el.drop.innerHTML = rows.length ? rows.join('') : '<div class="wl-sr-empty">无匹配</div>';
    S.el.drop.hidden = false;
  };
  const runSearch = async (q) => {
    const seq = ++S.searchSeq;
    try { const d = await api.post('/api/p/watchlist/search', { q }); if (S.alive && seq === S.searchSeq) renderDrop(d); }
    catch (e) { if (S.alive && seq === S.searchSeq) { S.el.drop.innerHTML = '<div class="wl-sr-empty">搜索失败：' + esc(errText(e)) + '</div>'; S.el.drop.hidden = false; } }
  };
  input.addEventListener('input', () => { const q = String(input.value || '').trim(); clearTimeout(S.searchTimer); if (!q) { closeDrop(); return; } S.searchTimer = setTimeout(() => runSearch(q), 200); });
  input.addEventListener('focus', () => { const q = String(input.value || '').trim(); if (q) runSearch(q); });
  drop.addEventListener('click', (ev) => { const r = closest(ev, '.wl-sr'); if (r) addItem(r.dataset.kind, r.dataset.code, r.dataset.name); });
  S.onDocDown = (ev) => { if (S.el.drop && !S.el.drop.hidden && !search.contains(ev.target)) closeDrop(); };
  document.addEventListener('mousedown', S.onDocDown, true);

  let pressTimer = null;
  const cancelPress = () => { if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; } };
  groups.addEventListener('pointerdown', (ev) => {
    const pill = closest(ev, '.wl-group');
    if (pill && pill.dataset.gdefault !== '1' && !S.editing) { cancelPress(); pressTimer = setTimeout(() => { pressTimer = null; deleteGroup(pill.dataset.gid); }, LONGPRESS_MS); }
  });
  for (const e of ['pointerup', 'pointerleave', 'pointercancel']) groups.addEventListener(e, cancelPress);
  groups.addEventListener('click', (ev) => {
    if (closest(ev, '[data-act="gadd"]')) { ev.stopPropagation(); addGroup(); return; }
    const pill = closest(ev, '.wl-group');
    if (pill && !S.editing && pill.dataset.gid !== S.group) { S.group = pill.dataset.gid; S.filter = ''; render(); }
  });
  const moveGroupFirst = (gid) => {
    if (!S.el.groups || LOCKED.has(gid)) return;
    const ids = [...new Set([...S.el.groups.querySelectorAll('.wl-group')].map((el) => el.getAttribute('data-gid')).filter(Boolean))];
    if (!ids.includes(gid)) return;
    const rest = ids.filter((x) => x !== gid);
    const insertAt = rest.findIndex((x) => !LOCKED.has(x));
    if (insertAt < 0) return;
    rest.splice(insertAt, 0, gid);
    postAct('/api/p/watchlist/group/reorder', { ids: rest }, '分组排序失败', () => '已移到自定义分组最前', { reloadOnErr: true, clearData: true });
  };
  const onGroupContext = (ev) => {
    const p = closest(ev, '.wl-group');
    if (!p || !p.dataset.gid) return;
    ev.preventDefault();
    ev.stopPropagation();
    cancelPress();
    const g = findGroup(p.dataset.gid);
    if (!g) return;
    openGroupContextMenu({
      ev, pill: p, group: g, locked: LOCKED.has(g.id), isMmdd: isMmddGroup(g),
      itemsOfGroup: itemsForGroup, startRename, deleteGroup, moveGroupFirst, emit, showMsg,
    });
  };
  groups.addEventListener('dblclick', (ev) => { const p = closest(ev, '.wl-group'); if (p && p.dataset.gdefault !== '1') { ev.preventDefault(); cancelPress(); startRename(p); } });
  groups.addEventListener('contextmenu', onGroupContext);
  if (mmdd) mmdd.addEventListener('contextmenu', onGroupContext);
  S.closeGroupMenu = closeGroupMenu;
  if (fontBox) fontBox.addEventListener('click', (ev) => {
    const btn = closest(ev, '[data-wl-font]'), f = btn && btn.dataset.wlFont;
    if (f && S.font !== f) { S.font = f; writeFont(f); if (wrap) wrap.dataset.wlFont = f; if (renderFontToggle) renderFontToggle(); }
  });
  if (summary) summary.addEventListener('click', (ev) => { const btn = closest(ev, '[data-filter]'); if (btn) { const f = btn.dataset.filter || ''; S.filter = (!f || S.filter === f) ? '' : f; render(); } });

  body.addEventListener('click', (ev) => {
    if (closest(ev, '[data-act="reset-filter"]')) { S.filter = ''; render(); return; }
    const th = closest(ev, 'th[data-sort]');
    if (th) {
      const sk = th.dataset.sort, firstDir = sk === 'lv' ? 'asc' : 'desc', secondDir = sk === 'lv' ? 'desc' : 'asc';
      S.sort = sk === 'order' ? { key: 'order', dir: 'asc' } : (S.sort && S.sort.key === sk ? (S.sort.dir === firstDir ? { key: sk, dir: secondDir } : { key: 'order', dir: 'asc' }) : { key: sk, dir: firstDir });
      render(); return;
    }
    const rm = closest(ev, '[data-role="remove"]');
    if (rm) { ev.stopPropagation(); removeItem(rm.dataset.code); return; }
    const kl = closest(ev, '[data-role="kline"]');
    if (kl) {
      ev.stopPropagation();
      const list = [], seen = Object.create(null);
      for (const el of body.querySelectorAll('[data-role="kline"][data-code]')) {
        const c = String(el.dataset.code || '').trim();
        if (c && !seen[c]) { seen[c] = 1; list.push({ code: c, name: el.dataset.name || '' }); }
      }
      emit('panel:open-kline', { code: kl.dataset.code, name: kl.dataset.name || '', list: list.length >= 2 ? list : null });
      return;
    }
    const sc = closest(ev, '[data-role="sector"]');
    if (sc) { ev.stopPropagation(); emit('panel:open-sector', { code: sc.dataset.code, name: sc.dataset.name || '' }); }
  });

  const clearDropMarks = () => S.el.groups.querySelectorAll('.wl-group.is-drop').forEach((p) => p.classList.remove('is-drop'));
  const saveGroupOrder = () => {
    if (!S.el.groups) return;
    const ids = [...new Set([...S.el.groups.querySelectorAll('.wl-group')].map((el) => el.getAttribute('data-gid')).filter(Boolean))];
    if (ids.length) postAct('/api/p/watchlist/group/reorder', { ids }, '分组顺序保存失败', () => '分组顺序已保存', { reloadOnErr: true, clearData: true });
  };
  const canReorder = () => !S.filter && (!S.sort || S.sort.key === 'order');

  let unlockedCard = null, suppressClickUntil = 0;
  const markDragClickGuard = () => { suppressClickUntil = Math.max(suppressClickUntil, Date.now() + 250); };
  wrap.addEventListener('click', (ev) => {
    if (Date.now() < suppressClickUntil) { suppressClickUntil = 0; ev.preventDefault(); ev.stopPropagation(); ev.stopImmediatePropagation?.(); }
  }, true);
  const restoreCardDrag = () => { if (unlockedCard) { unlockedCard.setAttribute('draggable', 'true'); unlockedCard = null; } };
  wrap.addEventListener('pointerdown', (ev) => {
    restoreCardDrag();
    if (closest(ev, '[data-role="kline"],[data-role="sector"]')) {
      const c = closest(ev, '.wl-wc,.wl-tr');
      if (c) { unlockedCard = c; c.setAttribute('draggable', 'false'); }
    }
  });
  wrap.addEventListener('pointerup', restoreCardDrag);
  wrap.addEventListener('pointercancel', restoreCardDrag);

  const setDrag = (ev, el, text) => { el.classList.add('is-drag'); try { ev.dataTransfer.setData('text/plain', text); ev.dataTransfer.effectAllowed = 'move'; } catch (e) {} };
  wrap.addEventListener('dragstart', (ev) => {
    if (closest(ev, '[data-role="kline"],[data-role="sector"]')) { ev.preventDefault(); restoreCardDrag(); return; }
    const grpEl = closest(ev, '.wl-group'), cardEl = !grpEl && closest(ev, '.wl-wc,.wl-tr');
    if (grpEl && grpEl.getAttribute('data-gid')) { S.gdrag = { id: grpEl.getAttribute('data-gid'), kind: grpEl.getAttribute('data-gkind'), el: grpEl }; setDrag(ev, grpEl, S.gdrag.id); }
    else if (cardEl && cardEl.getAttribute('draggable') !== 'false') { S.drag = { code: cardEl.dataset.code, kind: cardEl.dataset.kind, moved: false }; setDrag(ev, cardEl, S.drag.code); }
  });
  wrap.addEventListener('dragover', (ev) => {
    if (S.gdrag) {
      const p0 = closest(ev, '.wl-group');
      if (!p0 || p0 === S.gdrag.el || p0.getAttribute('data-gkind') !== S.gdrag.kind) return;
      ev.preventDefault(); const r0 = p0.getBoundingClientRect();
      p0.parentNode.insertBefore(S.gdrag.el, (ev.clientX - r0.left) > r0.width / 2 ? p0.nextSibling : p0); return;
    }
    if (!S.drag) return;
    const pill = closest(ev, '.wl-group');
    if (pill) { if (pill.dataset.gkind === S.drag.kind) { ev.preventDefault(); pill.classList.add('is-drop'); } return; }
    const cardEl = closest(ev, '.wl-wc,.wl-tr'), src = S.els.get(S.drag.code);
    if (!canReorder() || !cardEl || !src || !cardEl.parentNode || cardEl.dataset.code === S.drag.code || cardEl.dataset.group !== S.group) return;
    ev.preventDefault(); const r = cardEl.getBoundingClientRect();
    cardEl.parentNode.insertBefore(src, (cardEl.tagName === 'TR' ? (ev.clientY - r.top) > r.height / 2 : (ev.clientX - r.left) > r.width / 2) ? cardEl.nextSibling : cardEl);
    S.drag.moved = true;
  });
  wrap.addEventListener('dragleave', (ev) => { const p = closest(ev, '.wl-group'); if (p) p.classList.remove('is-drop'); });
  wrap.addEventListener('drop', (ev) => {
    if (!S.drag) return;
    const pill = closest(ev, '.wl-group'); ev.preventDefault();
    markDragClickGuard();
    if (pill && pill.dataset.gkind === S.drag.kind) { const code = S.drag.code, gid = pill.dataset.gid; S.drag = null; clearDropMarks(); moveCard(code, gid); }
  });
  wrap.addEventListener('dragend', (ev) => {
    const hadDrag = Boolean(S.gdrag || S.drag);
    if (hadDrag) markDragClickGuard();
    if (S.gdrag) { const g = S.gdrag; S.gdrag = null; if (g.el) g.el.classList.remove('is-drag'); saveGroupOrder(); return; }
    const cardEl = closest(ev, '.wl-wc,.wl-tr'); if (cardEl) cardEl.classList.remove('is-drag');
    clearDropMarks(); const drag = S.drag; S.drag = null;
    if (drag && drag.moved && canReorder()) reorderGroup([...S.el.body.querySelectorAll('.wl-wc,.wl-tr')].map((c) => c.dataset.code), S.group);
  });
}
