// 壳层全局右键菜单与弹窗叠加桥：DOM 解析、自选分组查询/增删、弹窗调起、剪贴板复制
import { esc } from './shared/format.js';

const CTX_TTL = 60000;
const EMPTY_WATCH = { watched: false, groups: [], in_holdings: false, in_watchlist: false, in_mmdd: false, mmdd_group: '', mmdd_name: '' };
const crossSign = (p1, p2, p3) => (p1.x - p3.x) * (p2.y - p3.y) - (p2.x - p3.x) * (p1.y - p3.y);
function inTriangle(p, a, b, c) {
  const d1 = crossSign(p, a, b), d2 = crossSign(p, b, c), d3 = crossSign(p, c, a);
  return !((d1 < 0 || d2 < 0 || d3 < 0) && (d1 > 0 || d2 > 0 || d3 > 0));
}

export function createCtxController({ toast, makeCtx, loadModule, selectCard, klineListOf, ctxIsIndexCode, parentOrigin, pmKline, pmAmv, buildItemsHtml, onRunAction }) {
  const ctxState = { groups: null, groupsAt: 0, etf: null, etfAt: 0, node: null, list: null, newsMeta: null, lastNewsUid: '', seq: 0 };
  const attr = (el, k) => el.getAttribute(k) || '', txt = (el) => String(el?.textContent || '').trim();
  const kindOf = (c) => (ctxIsIndexCode(c) ? 'sector' : 'stock');
  const newsRes = (code, uid, name, fallbackTitle, fallbackText = '') => ({ kind: 'news', code, uid, name, fallbackTitle, fallbackText });

  function ctxResolve(t) {
    if (!t?.closest) return null;
    const tr = t.closest('[data-ctx]');
    if (tr) {
      const k = attr(tr, 'data-ctx');
      if (k === 'news') {
        const uid = attr(tr, 'data-uid') || attr(tr, 'data-code');
        const title = attr(tr, 'data-name') || attr(tr, 'title') || txt(tr).slice(0, 80);
        if (uid || title) return newsRes(uid || '__news__', uid, title, title);
      }
      const c = attr(tr, 'data-code');
      if (c) return { kind: k === 'sector' ? 'sector' : 'stock', code: c, name: attr(tr, 'data-name') };
    }
    const sk = t.closest('[data-open-kline]');
    if (sk && attr(sk, 'data-open-kline')) return { kind: kindOf(attr(sk, 'data-open-kline')), code: attr(sk, 'data-open-kline'), name: attr(sk, 'data-open-name') };
    const newsRow = t.closest('.card-host[data-card-key^="news::"] .news-row[data-uid]');
    if (newsRow && attr(newsRow, 'data-uid')) {
      const uid = attr(newsRow, 'data-uid'), titEl = newsRow.querySelector('.news-title');
      const title = titEl ? String(titEl.getAttribute('title') || titEl.textContent || '').trim() : '';
      return newsRes(uid, uid, title || uid, title);
    }
    const newsDw = t.closest('.card-host[data-card-key^="news::"] .news-drawer');
    if (newsDw) {
      const title = txt(newsDw.querySelector('.news-dw-title')), text = txt(newsDw.querySelector('.news-dw-text')).slice(0, 1800), uid = ctxState.lastNewsUid || '';
      if (uid || title || text) return newsRes(uid || '__news_drawer__', uid, title || '快讯详情', title, text);
    }
    const sc = t.closest('[data-open-amv]');
    if (sc && attr(sc, 'data-open-amv')) return { kind: 'sector', code: attr(sc, 'data-open-amv'), name: attr(sc, 'data-open-name') };
    const kn = t.closest('[data-kname]');
    if (kn && attr(kn, 'data-kname')) return { kind: kindOf(attr(kn, 'data-kname')), code: attr(kn, 'data-kname'), name: txt(kn) };
    const ws1 = t.closest('[onclick*="watchSectorOpen"]'), mWs = ws1 && /watchSectorOpen\('([^']+)'\s*,\s*'([^']*)'/.exec(attr(ws1, 'onclick'));
    if (mWs?.[1]) return { kind: 'sector', code: mWs[1], name: mWs[2] || '' };
    const wc = t.closest('#panel-watchlist .wc[data-code], .wl-wc[data-code]');
    if (wc && attr(wc, 'data-code')) {
      const c = attr(wc, 'data-code'), dk = attr(wc, 'data-kind');
      return { kind: dk === 'sector' || dk === 'stock' ? dk : kindOf(c), code: c, name: txt(wc.querySelector('.wl-nm, .wc-nm')) };
    }
    const secRow = t.closest('.card-host[data-card-key^="sector::"] [data-code]');
    return secRow && attr(secRow, 'data-code') ? { kind: 'sector', code: attr(secRow, 'data-code'), name: txt(secRow.querySelector('.nm-t')) } : null;
  }

  function ctxEnsureNode() {
    if (ctxState.node?.isConnected) return ctxState.node;
    const node = document.createElement('div');
    node.id = 'ctx-menu'; node.className = 'ctx-menu'; node.hidden = true;
    document.body.append(node);
    let openSub = null, anchorPt = null, closeTimer = 0;
    const clearSubTimer = () => { if (closeTimer) { clearTimeout(closeTimer); closeTimer = 0; } };
    const closeAllSub = () => { clearSubTimer(); openSub?.classList.remove('is-open'); openSub = null; anchorPt = null; };
    const positionSub = (sub) => {
      const sm = sub?.querySelector('.ctx-submenu');
      if (!sm) return;
      if (openSub && openSub !== sub) openSub.classList.remove('is-open');
      sub.classList.remove('is-left'); sub.classList.add('is-open');
      const r = sm.getBoundingClientRect(), box = node.getBoundingClientRect();
      if (r.right > window.innerWidth - 8) sub.classList.add('is-left');
      sm.style.top = r.bottom > window.innerHeight - 8 ? `${Math.max(8 - box.top, (window.innerHeight - 8) - r.height - box.top)}px` : '';
      openSub = sub;
    };
    node.addEventListener('mousemove', (ev) => {
      const t = ev.target, inSm = !!t?.closest?.('.ctx-submenu'), sub = t?.closest?.('.ctx-sub') || null, curPt = { x: ev.clientX, y: ev.clientY };
      if (inSm || (sub && sub === openSub)) { clearSubTimer(); anchorPt = curPt; return; }
      if (openSub) {
        const sm = openSub.querySelector('.ctx-submenu');
        if (sm && anchorPt) {
          const sr = sm.getBoundingClientRect(), edgeX = openSub.classList.contains('is-left') ? sr.right : sr.left;
          if (inTriangle(curPt, anchorPt, { x: edgeX, y: sr.top - 12 }, { x: edgeX, y: sr.bottom + 12 })) {
            clearSubTimer();
            closeTimer = setTimeout(() => { closeAllSub(); if (sub) { positionSub(sub); anchorPt = curPt; } }, 260);
            return;
          }
        }
        closeAllSub();
      }
      if (sub) { positionSub(sub); anchorPt = curPt; }
    });
    node.addEventListener('mouseleave', () => { clearSubTimer(); closeTimer = setTimeout(closeAllSub, 160); });
    ctxState.closeSub = closeAllSub;
    return (ctxState.node = node);
  }

  function ctxClose() {
    const node = ctxState.node;
    ctxState.seq += 1; ctxState.closeSub?.();
    if (!node) return;
    node.hidden = true; node.textContent = '';
    delete node.dataset.ctxKind; delete node.dataset.ctxCode; delete node.dataset.ctxName;
    ctxState.list = null; ctxState.newsMeta = null;
  }
  async function cachedGet(field, atField, url, pick, fallback) {
    if (!ctxState[field] || Date.now() - ctxState[atField] > CTX_TTL) {
      try {
        const data = await (await fetch(url, { cache: 'no-store' })).json();
        ctxState[field] = pick(data) || fallback; ctxState[atField] = Date.now();
      } catch { ctxState[field] = ctxState[field] || fallback; }
    }
    return ctxState[field] || fallback;
  }
  async function ctxGroups(kind) {
    const list = await cachedGet('groups', 'groupsAt', '/api/p/watchlist/groups', (d) => d?.groups, []);
    return list.filter((g) => g && g.kind === kind && !(kind === 'stock' && /^\d{4}$/.test(String(g.name || '').trim())));
  }
  async function ctxWatchState(kind, code) {
    try {
      const d = await (await fetch(`/api/p/watchlist/state?kind=${encodeURIComponent(kind)}&code=${encodeURIComponent(code)}`, { cache: 'no-store' })).json();
      if (!d || typeof d !== 'object') return { ...EMPTY_WATCH };
      return {
        watched: !!d.watched, groups: Array.isArray(d.groups) ? d.groups : [], in_holdings: !!d.in_holdings,
        in_watchlist: !!d.in_watchlist, in_mmdd: !!d.in_mmdd, mmdd_group: String(d.mmdd_group || ''), mmdd_name: String(d.mmdd_name || ''),
      };
    } catch { return { ...EMPTY_WATCH }; }
  }
  async function ctxEtfSectorOf(code) {
    const key = String(code || '').trim().toUpperCase();
    if (!key) return null;
    const hit = (await cachedGet('etf', 'etfAt', '/api/etf_sector_map.json', (d) => d?.map, {}))[key];
    return hit?.sector_code ? hit : null;
  }
  async function postWatch(url, payload, okMsg, failPrefix) {
    try {
      const data = await (await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })).json();
      if (data && data.ok !== false) {
        toast(okMsg(data));
        try { document.dispatchEvent(new CustomEvent('panel:watchlist-updated')); } catch { /* 忽略 */ }
      } else toast(failPrefix === '移出失败' ? '移出失败' : `${failPrefix}：${data?.detail || '未知错误'}`);
    } catch (err) { toast(`${failPrefix}：${err.message}`); }
  }
  function ctxAddWatch(kind, code, name, group, opts) {
    const o = opts && typeof opts === 'object' ? opts : {};
    const payload = o.autoMmdd ? { code, name, kind, autoMmdd: true } : { code, name, kind, group: group || '' };
    return postWatch('/api/p/watchlist/add', payload, (d) => (o.autoMmdd
      ? `已加入选股${d.group_name ? `「${d.group_name}」` : ''}：${name || code}`
      : `已加入${d.group_name ? `「${d.group_name}」` : '自选'}：${name || code}`), '加入失败');
  }
  const ctxRemoveWatch = (code, name, group, groupName) => postWatch(
    '/api/p/watchlist/remove', group ? { code, group } : { code },
    () => `已从${groupName ? `「${groupName}」` : '自选'}移出：${name || code}`, '移出失败',
  );
  function openKlineOverlay(meta, code, name, list, opts) {
    loadModule(meta.plugin).then((mod) => {
      const fn = mod && (mod.openKlineStandalone || mod.openKline);
      if (typeof fn !== 'function') { console.warn('[shell] kline 插件未导出 openKlineStandalone，退回切卡'); selectCard(meta.key, { code, name: name || '' }); return; }
      const api = makeCtx(meta.plugin, { id: meta.id, title: meta.title }).api, o = opts && typeof opts === 'object' ? opts : null;
      const payload = { api, code, name: name || '', period: o?.period || null, list: list || null };
      if (o) for (const k of ['forceMode', 'forcePeriod', 'viewMode', 'intradayDate']) if (o[k] != null) payload[k] = o[k];
      Promise.resolve(fn(payload)).catch((err) => { console.warn('[shell] K 线弹窗打开失败', code, err); toast(`K 线弹窗打开失败：${err?.message || err}`); });
    }).catch((err) => { console.warn('[shell] kline 插件加载失败', code, err); toast(`K 线插件加载失败：${err?.message || err}`); });
  }
  function openSectorOverlay(meta, code, name, winN) {
    loadModule(meta.plugin).then((mod) => {
      const fn = mod && (mod.openDetailStandalone || mod.openDetail);
      if (typeof fn !== 'function') {
        if (window.parent !== window) { try { window.parent.postMessage({ type: pmAmv, code, name: name || '' }, parentOrigin()); } catch { /* 忽略 */ } }
        else toast(`板块详情不可用：${name || code}`);
        return;
      }
      const api = makeCtx(meta.plugin, { id: meta.id, title: meta.title }).api;
      const open = (wn) => fn({ api, code, name, winN: wn || 1, date: null, onPeriod: open });
      open(winN || 1);
    }).catch((err) => { console.warn('[shell] 板块详情加载失败', code, err); toast(`板块详情加载失败：${name || code}`); });
  }

  function ctxCopy(text) {
    const s = String(text || '');
    if (!s) return;
    const done = () => toast(`已复制：${s}`);
    const fallback = () => {
      try {
        const ta = document.createElement('textarea');
        ta.value = s; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.left = '-9999px';
        document.body.append(ta); ta.select();
        const ok = document.execCommand?.('copy'); ta.remove();
        ok ? done() : toast('复制失败');
      } catch (err) { toast(`复制失败：${err.message}`); }
    };
    navigator.clipboard?.writeText ? navigator.clipboard.writeText(s).then(done, fallback) : fallback();
  }
  function showMenu(node, ev, html) {
    node.innerHTML = html; node.hidden = false;
    node.style.left = '0px'; node.style.top = '0px';
    const r = node.getBoundingClientRect();
    let left = ev.clientX, top = ev.clientY, flipX = false, flipY = false;
    if (left + r.width > window.innerWidth - 8) { left = Math.max(8, window.innerWidth - r.width - 8); flipX = true; }
    if (top + r.height > window.innerHeight - 8) { top = Math.max(8, window.innerHeight - r.height - 8); flipY = true; }
    node.style.transformOrigin = `${flipY ? 'bottom' : 'top'} ${flipX ? 'right' : 'left'}`;
    node.style.left = `${left}px`; node.style.top = `${top}px`;
  }

  async function ctxOpen(ev, tgt) {
    const node = ctxEnsureNode();
    if (!node || !tgt?.code) return;
    const seq = ++ctxState.seq;
    if (tgt.kind === 'news') {
      Object.assign(node.dataset, { ctxKind: 'news', ctxCode: tgt.uid || tgt.code || '', ctxName: tgt.name || '' });
      ctxState.list = null; ctxState.newsMeta = tgt;
      showMenu(node, ev, buildItemsHtml('news', tgt.uid || tgt.code, tgt.name, [], false, null, null));
      return;
    }
    const headText = tgt.name && tgt.name !== tgt.code ? `${tgt.name} · ${tgt.code}` : tgt.code;
    const loadTimer = setTimeout(() => {
      if (seq === ctxState.seq) showMenu(node, ev, `<div class="ctx-head">${esc(headText)}</div><div class="ctx-loading"><i></i><span>正在读取菜单…</span></div>`);
    }, 120);
    const [groups, watchState, etfSec] = await Promise.all([
      ctxGroups(tgt.kind), ctxWatchState(tgt.kind, tgt.code), tgt.kind === 'stock' ? ctxEtfSectorOf(tgt.code) : Promise.resolve(null),
    ]);
    clearTimeout(loadTimer);
    if (seq !== ctxState.seq) return;
    Object.assign(node.dataset, { ctxKind: tgt.kind, ctxCode: tgt.code, ctxName: tgt.name || '' });
    ctxState.list = klineListOf(ev.target);
    showMenu(node, ev, buildItemsHtml(tgt.kind, tgt.code, tgt.name, groups, watchState, etfSec, ctxState.list));
  }
  function bindCtxMenu() {
    ctxEnsureNode();
    document.addEventListener('contextmenu', (ev) => { const tgt = ctxResolve(ev.target); if (tgt?.code) { ev.preventDefault(); ctxOpen(ev, tgt); } });
    document.addEventListener('click', (ev) => {
      const t = ev.target, nr = t?.closest?.('.card-host[data-card-key^="news::"] .news-row[data-uid]');
      if (nr) ctxState.lastNewsUid = attr(nr, 'data-uid');
      const node = ctxState.node;
      if (!node || node.hidden) return;
      const item = t?.closest?.('.ctx-item[data-act]');
      if (!item) { if (!t?.closest?.('#ctx-menu')) ctxClose(); return; }
      onRunAction(item);
    });
    document.addEventListener('panel:watchlist-updated', () => { ctxState.groupsAt = 0; });
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') ctxClose(); });
    for (const [evt, cap] of [['scroll', true], ['resize', false], ['blur', false]]) window.addEventListener(evt, ctxClose, cap);
  }
  return { state: ctxState, ctxClose, ctxAddWatch, ctxRemoveWatch, openKlineOverlay, openSectorOverlay, ctxCopy, bindCtxMenu };
}
