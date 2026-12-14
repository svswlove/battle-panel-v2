// ============================================================================
// 职责：自选池写操作（/api/p/watchlist/*）、搜索下拉、分组管理、聚焦筛选、排序与拖拽
// 设计初心：写端点统一走 /api/p/watchlist/* 绝对路径；筛选或非手动序时仅允许跨组拖入标签，
//           禁止以子集 DOM 覆盖全组顺序；关键防线列首击升序使已破/临近防线置顶。
// 数据源与口径：只通过 ctx.api.post 写自选池，零全局写操作。
// 上下游调用：由 ../frontend.js 挂载调用；依赖 ./css.js。
// ============================================================================
import { esc, errText, LONGPRESS_MS, writeFont } from './css.js';

export function bindWatchlistActions({
  S, api, wrap, input, drop, search, groups, summary, body, fontBox,
  findGroup, loadAll, showMsg, render, renderGroupsOnly, renderFontToggle, emit,
}) {
  const closeDrop = () => { S.el.drop.hidden = true; S.el.drop.textContent = ''; };

  const addItem = async (kind, code, name) => {
    closeDrop();
    S.el.input.value = '';
    try {
      const cur = findGroup(S.group);
      const wantSector = kind === 'sector';
      const targetGroup = (cur && (cur.kind === 'sector') === wantSector)
        ? S.group
        : (wantSector ? 'sector_default' : 'stock_default');
      await api.post('/api/p/watchlist/add', {
        kind: wantSector ? 'sector' : 'stock', code: code, name: name || '', group: targetGroup,
      });
      if (cur && (cur.kind === 'sector') !== wantSector) {
        S.group = targetGroup;
        S.filter = '';
      }
      await loadAll();
      showMsg('已加入自选池：' + (name || code), false);
    } catch (e) { showMsg('加入失败：' + errText(e), true); }
  };

  const removeItem = async (code) => {
    const cur = findGroup(S.group);
    const gname = (cur && cur.name) || '当前分组';
    if (!confirm('从「' + gname + '」移出 ' + code + '？')) return;
    try {
      await api.post('/api/p/watchlist/remove', { code: code, group: S.group || '' });
      S.eod.delete(code);
      S.live.delete(code);
      await loadAll();
      showMsg('已从「' + gname + '」移出：' + code, false);
    } catch (e) { showMsg('移除失败：' + errText(e), true); }
  };

  const moveCard = async (code, gid) => {
    try {
      await api.post('/api/p/watchlist/move', { code: code, group: gid, from_group: S.group || '' });
      S.group = gid;
      S.filter = '';
      await loadAll();
    } catch (e) {
      showMsg('移动失败：' + errText(e), true);
      await loadAll();
    }
  };

  const reorderGroup = async (codes, gid) => {
    if (!codes.length) return;
    try { await api.post('/api/p/watchlist/reorder', { codes: codes, group: gid }); }
    catch (e) { showMsg('排序失败：' + errText(e), true); }
    await loadAll();
  };

  const addGroup = async () => {
    let raw = '';
    try { raw = window.prompt('新建个股分组名称：', '') || ''; } catch (e) { raw = ''; }
    const name = String(raw).trim();
    if (!name) return;
    try {
      const j = await api.post('/api/p/watchlist/group/add', { name: name, kind: 'stock' });
      const gid = j && j.group && j.group.id;
      if (gid) { S.group = gid; S.filter = ''; }
      await loadAll();
      showMsg('已新建分组：' + name, false);
    } catch (e) { showMsg('新建分组失败：' + errText(e), true); }
  };

  const deleteGroup = async (gid) => {
    const g = findGroup(gid);
    if (!g || gid === 'stock_default' || gid === 'sector_default' || gid === 'stock_holdings') return;
    if (!window.confirm('删除分组「' + g.name + '」？组内 ' + (Number(g.count) || 0)
      + ' 张卡片将移入同类型默认分组。')) return;
    try {
      await api.post('/api/p/watchlist/group/remove', { id: gid });
      if (S.group === gid) {
        S.group = (g.kind === 'sector' ? 'sector_default' : 'stock_default');
        S.filter = '';
      }
      await loadAll();
      showMsg('已删除分组：' + g.name, false);
    } catch (e) { showMsg('删除分组失败：' + errText(e), true); }
  };

  const renameGroup = async (gid, name) => {
    const g = findGroup(gid);
    if (!g || !name || name === g.name) return;
    try {
      await api.post('/api/p/watchlist/group/rename', { id: gid, name: name });
      await loadAll();
      showMsg('已改名为：' + name, false);
    } catch (e) { showMsg('改名失败：' + errText(e), true); }
  };

  const startRename = (pill) => {
    if (S.editing) return;
    const gid = pill.dataset.gid, oldName = pill.dataset.gname || '';
    if (gid === 'stock_default' || gid === 'sector_default' || gid === 'stock_holdings') return;
    S.editing = true;
    pill.textContent = '';
    const box = document.createElement('input');
    box.className = 'wl-ginput'; box.type = 'text'; box.value = oldName;
    box.setAttribute('aria-label', '分组新名称');
    pill.append(box);
    box.focus(); box.select();
    let done = false;
    const finish = (commit) => {
      if (done) return;
      done = true; S.editing = false;
      const next = String(box.value || '').trim();
      renderGroupsOnly();
      if (commit && next && next !== oldName) renameGroup(gid, next);
    };
    box.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); finish(true); }
      else if (ev.key === 'Escape') { ev.preventDefault(); finish(false); }
    });
    box.addEventListener('blur', () => finish(true));
    box.addEventListener('mousedown', (ev) => ev.stopPropagation());
    box.addEventListener('click', (ev) => ev.stopPropagation());
    box.addEventListener('dblclick', (ev) => ev.stopPropagation());
  };

  const renderDrop = (payload) => {
    const stocks = (payload && payload.stocks) || [];
    const sectors = (payload && payload.sectors) || [];
    const rows = [];
    for (const x of stocks) {
      const isEtf = x.type === 'etf';
      rows.push('<div class="wl-sr" data-kind="stock" data-code="' + esc(x.code) + '" data-name="'
        + esc(x.name) + '"><span class="wl-sr-nm">' + esc(x.name) + '</span><span class="wl-sr-cd">'
        + esc(x.code) + '</span><span class="wl-sr-tag' + (isEtf ? ' is-etf' : '') + '">'
        + (isEtf ? 'ETF' : '股') + '</span></div>');
    }
    for (const x of sectors) {
      rows.push('<div class="wl-sr" data-kind="sector" data-code="' + esc(x.code) + '" data-name="'
        + esc(x.name) + '"><span class="wl-sr-nm">' + esc(x.name) + '</span><span class="wl-sr-cd">'
        + esc(x.code) + '</span><span class="wl-sr-tag is-sec">板块</span></div>');
    }
    S.el.drop.innerHTML = rows.length ? rows.join('') : '<div class="wl-sr-empty">无匹配</div>';
    S.el.drop.hidden = false;
  };

  const runSearch = async (q) => {
    const seq = ++S.searchSeq;
    try {
      const d = await api.post('/api/p/watchlist/search', { q: q });
      if (!S.alive || seq !== S.searchSeq) return;
      renderDrop(d);
    } catch (e) {
      if (!S.alive || seq !== S.searchSeq) return;
      S.el.drop.innerHTML = '<div class="wl-sr-empty">搜索失败：' + esc(errText(e)) + '</div>';
      S.el.drop.hidden = false;
    }
  };

  input.addEventListener('input', () => {
    const q = String(input.value || '').trim();
    clearTimeout(S.searchTimer);
    if (!q) { closeDrop(); return; }
    S.searchTimer = setTimeout(() => { runSearch(q); }, 200);
  });
  input.addEventListener('focus', () => { const q = String(input.value || '').trim(); if (q) runSearch(q); });
  drop.addEventListener('click', (ev) => {
    const row = ev.target && ev.target.closest ? ev.target.closest('.wl-sr') : null;
    if (row) addItem(row.dataset.kind, row.dataset.code, row.dataset.name);
  });
  const onDocDown = (ev) => {
    if (!S.el.drop || S.el.drop.hidden || search.contains(ev.target)) return;
    closeDrop();
  };
  S.onDocDown = onDocDown;
  document.addEventListener('mousedown', onDocDown, true);

  let pressTimer = null;
  const cancelPress = () => { if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; } };
  groups.addEventListener('pointerdown', (ev) => {
    const pill = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null;
    if (!pill || pill.dataset.gdefault === '1' || S.editing) return;
    cancelPress();
    pressTimer = setTimeout(() => { pressTimer = null; deleteGroup(pill.dataset.gid); }, LONGPRESS_MS);
  });
  groups.addEventListener('pointerup', cancelPress);
  groups.addEventListener('pointerleave', cancelPress);
  groups.addEventListener('pointercancel', cancelPress);
  groups.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    if (t.closest('[data-act="gadd"]')) { ev.stopPropagation(); addGroup(); return; }
    const del = t.closest('[data-act="gdel"]');
    if (del) { ev.stopPropagation(); const pill = del.closest('.wl-group'); if (pill) deleteGroup(pill.dataset.gid); return; }
    const pill = t.closest('.wl-group');
    if (!pill || S.editing || pill.dataset.gid === S.group) return;
    S.group = pill.dataset.gid;
    S.filter = '';
    render();
  });
  groups.addEventListener('dblclick', (ev) => {
    const pill = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null;
    if (!pill || pill.dataset.gdefault === '1') return;
    ev.preventDefault(); cancelPress(); startRename(pill);
  });
  groups.addEventListener('contextmenu', (ev) => {
    const pill = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null;
    if (!pill || pill.dataset.gdefault === '1') return;
    ev.preventDefault(); cancelPress(); deleteGroup(pill.dataset.gid);
  });

  if (fontBox) {
    fontBox.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-wl-font]') : null;
      if (!btn) return;
      const f = btn.dataset.wlFont;
      if (!f || S.font === f) return;
      S.font = f;
      writeFont(f);
      if (wrap) wrap.dataset.wlFont = f;
      if (renderFontToggle) renderFontToggle();
    });
  }

  if (summary) {
    summary.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-filter]') : null;
      if (!btn) return;
      const f = btn.dataset.filter || '';
      S.filter = (!f || S.filter === f) ? '' : f;
      render();
    });
  }

  body.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    if (t.closest('[data-act="reset-filter"]')) {
      S.filter = '';
      render();
      return;
    }
    const th = t.closest('th[data-sort]');
    if (th) {
      const sk = th.dataset.sort;
      if (sk === 'order') {
        S.sort = { key: 'order', dir: 'asc' };
      } else if (sk === 'lv') {
        if (S.sort && S.sort.key === 'lv') {
          S.sort = (S.sort.dir === 'asc') ? { key: 'lv', dir: 'desc' } : { key: 'order', dir: 'asc' };
        } else {
          S.sort = { key: 'lv', dir: 'asc' };
        }
      } else if (S.sort && S.sort.key === sk) {
        S.sort = (S.sort.dir === 'desc') ? { key: sk, dir: 'asc' } : { key: 'order', dir: 'asc' };
      } else {
        S.sort = { key: sk, dir: 'desc' };
      }
      render();
      return;
    }
    const rm = t.closest('[data-role="remove"]');
    if (rm) { ev.stopPropagation(); removeItem(rm.dataset.code); return; }
    const kl = t.closest('[data-role="kline"]');
    if (kl) {
      ev.stopPropagation();
      const list = [], seen = Object.create(null);
      for (const el of body.querySelectorAll('[data-role="kline"][data-code]')) {
        const c = String(el.dataset.code || '').trim();
        if (!c || seen[c]) continue;
        seen[c] = 1;
        list.push({ code: c, name: el.dataset.name || '' });
      }
      emit('panel:open-kline', { code: kl.dataset.code, name: kl.dataset.name || '', list: list.length >= 2 ? list : null });
      return;
    }
    const sc = t.closest('[data-role="sector"]');
    if (sc) { ev.stopPropagation(); emit('panel:open-sector', { code: sc.dataset.code, name: sc.dataset.name || '' }); }
  });

  const clearDropMarks = () => {
    for (const pill of S.el.groups.querySelectorAll('.wl-group.is-drop')) pill.classList.remove('is-drop');
  };
  const saveGroupOrder = async () => {
    const box = S.el.groups;
    if (!box) return;
    const ids = [];
    for (const el of box.querySelectorAll('.wl-group')) {
      const gid = el.getAttribute('data-gid');
      if (gid && ids.indexOf(gid) < 0) ids.push(gid);
    }
    if (!ids.length) return;
    try { await api.post('/api/p/watchlist/group/reorder', { ids }); showMsg('分组顺序已保存'); }
    catch (e) { showMsg('分组顺序保存失败：' + errText(e), true); }
    S.data = null;
    await loadAll();
  };

  const canReorder = () => !S.filter && (!S.sort || S.sort.key === 'order');

  wrap.addEventListener('dragstart', (ev) => {
    const grpEl = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null;
    if (grpEl && grpEl.getAttribute('data-gid')) {
      S.gdrag = { id: grpEl.getAttribute('data-gid'), kind: grpEl.getAttribute('data-gkind'), el: grpEl };
      grpEl.classList.add('is-drag');
      try { ev.dataTransfer.setData('text/plain', grpEl.getAttribute('data-gid')); ev.dataTransfer.effectAllowed = 'move'; } catch (e) {}
      return;
    }
    const cardEl = ev.target && ev.target.closest ? ev.target.closest('.wl-wc,.wl-tr') : null;
    if (!cardEl) return;
    S.drag = { code: cardEl.dataset.code, kind: cardEl.dataset.kind, moved: false };
    cardEl.classList.add('is-drag');
    try { ev.dataTransfer.setData('text/plain', cardEl.dataset.code); ev.dataTransfer.effectAllowed = 'move'; } catch (e) {}
  });
  wrap.addEventListener('dragover', (ev) => {
    if (S.gdrag) {
      const pill0 = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null;
      if (!pill0 || pill0 === S.gdrag.el || pill0.getAttribute('data-gkind') !== S.gdrag.kind) return;
      ev.preventDefault();
      const r0 = pill0.getBoundingClientRect();
      pill0.parentNode.insertBefore(S.gdrag.el, (ev.clientX - r0.left) > r0.width / 2 ? pill0.nextSibling : pill0);
      return;
    }
    if (!S.drag || !ev.target || !ev.target.closest) return;
    const pill = ev.target.closest('.wl-group');
    if (pill) { if (pill.dataset.gkind === S.drag.kind) { ev.preventDefault(); pill.classList.add('is-drop'); } return; }
    const cardEl = ev.target.closest('.wl-wc,.wl-tr');
    if (!canReorder() || !cardEl || cardEl.dataset.code === S.drag.code || cardEl.dataset.group !== S.group) return;
    ev.preventDefault();
    const src = S.els.get(S.drag.code);
    if (!src || !cardEl.parentNode) return;
    const r = cardEl.getBoundingClientRect();
    const after = cardEl.tagName === 'TR' ? (ev.clientY - r.top) > r.height / 2 : (ev.clientX - r.left) > r.width / 2;
    cardEl.parentNode.insertBefore(src, after ? cardEl.nextSibling : cardEl);
    S.drag.moved = true;
  });
  wrap.addEventListener('dragleave', (ev) => {
    const pill = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null;
    if (pill) pill.classList.remove('is-drop');
  });
  wrap.addEventListener('drop', (ev) => {
    if (!S.drag) return;
    const pill = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null;
    if (pill && pill.dataset.gkind === S.drag.kind) {
      ev.preventDefault();
      const code = S.drag.code, gid = pill.dataset.gid;
      S.drag = null; clearDropMarks(); moveCard(code, gid); return;
    }
    ev.preventDefault();
  });
  wrap.addEventListener('dragend', (ev) => {
    if (S.gdrag) {
      const g = S.gdrag; S.gdrag = null;
      if (g.el) g.el.classList.remove('is-drag');
      saveGroupOrder(); return;
    }
    const cardEl = ev.target && ev.target.closest ? ev.target.closest('.wl-wc,.wl-tr') : null;
    if (cardEl) cardEl.classList.remove('is-drag');
    clearDropMarks();
    const drag = S.drag; S.drag = null;
    if (!drag || !drag.moved || !canReorder()) return;
    const codes = [];
    for (const card of S.el.body.querySelectorAll('.wl-wc,.wl-tr')) codes.push(card.dataset.code);
    reorderGroup(codes, S.group);
  });
}
