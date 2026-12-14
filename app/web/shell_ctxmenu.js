// 壳层全局右键菜单与弹窗叠加桥：DOM 解析、自选分组查询/增删、弹窗调起、剪贴板复制
import { esc } from './shared/format.js';

const CTX_GROUP_TTL = 60000;
const CTX_MAP_TTL = 60000;

function crossSign(p1, p2, p3) {
  return (p1.x - p3.x) * (p2.y - p3.y) - (p2.x - p3.x) * (p1.y - p3.y);
}

function inTriangle(p, a, b, c) {
  const d1 = crossSign(p, a, b);
  const d2 = crossSign(p, b, c);
  const d3 = crossSign(p, c, a);
  const hasNeg = (d1 < 0) || (d2 < 0) || (d3 < 0);
  const hasPos = (d1 > 0) || (d2 > 0) || (d3 > 0);
  return !(hasNeg && hasPos);
}

export function createCtxController({
  toast, makeCtx, loadModule, selectCard, klineListOf, ctxIsIndexCode,
  parentOrigin, pmKline, pmAmv, buildItemsHtml, onRunAction,
}) {
  const ctxState = {
    groups: null,
    groupsAt: 0,
    etf: null,
    etfAt: 0,
    node: null,
    list: null,
    newsMeta: null,
    lastNewsUid: '',
    seq: 0,
  };

  function ctxResolve(t) {
    if (!t || typeof t.closest !== 'function') return null;
    const tr = t.closest('[data-ctx]');
    if (tr) {
      const k = tr.getAttribute('data-ctx');
      if (k === 'news') {
        const uid = tr.getAttribute('data-uid') || tr.getAttribute('data-code') || '';
        const title = tr.getAttribute('data-name') || tr.getAttribute('title') || (tr.textContent || '').trim().slice(0, 80);
        if (uid || title) return { kind: 'news', code: uid || '__news__', uid: uid, name: title, fallbackTitle: title, fallbackText: '' };
      }
      const c = tr.getAttribute('data-code') || '';
      if (c) return { kind: k === 'sector' ? 'sector' : 'stock', code: c, name: tr.getAttribute('data-name') || '' };
    }
    const sk = t.closest('[data-open-kline]');
    if (sk) {
      const c = sk.getAttribute('data-open-kline') || '';
      if (c) return { kind: ctxIsIndexCode(c) ? 'sector' : 'stock', code: c, name: sk.getAttribute('data-open-name') || '' };
    }
    const newsRow = t.closest('.card-host[data-card-key^="news::"] .news-row[data-uid]');
    if (newsRow) {
      const uid = newsRow.getAttribute('data-uid') || '';
      const titEl = newsRow.querySelector('.news-title');
      const title = (titEl && (titEl.getAttribute('title') || titEl.textContent)) ? String(titEl.getAttribute('title') || titEl.textContent).trim() : '';
      if (uid) return { kind: 'news', code: uid, uid: uid, name: title || uid, fallbackTitle: title, fallbackText: '' };
    }
    const newsDw = t.closest('.card-host[data-card-key^="news::"] .news-drawer');
    if (newsDw) {
      const titEl = newsDw.querySelector('.news-dw-title');
      const txtEl = newsDw.querySelector('.news-dw-text');
      const title = titEl ? String(titEl.textContent || '').trim() : '';
      const text = txtEl ? String(txtEl.textContent || '').trim().slice(0, 1800) : '';
      const uid = ctxState.lastNewsUid || '';
      if (uid || title || text) {
        return { kind: 'news', code: uid || '__news_drawer__', uid: uid, name: title || '快讯详情', fallbackTitle: title, fallbackText: text };
      }
    }
    const sc = t.closest('[data-open-amv]');
    if (sc) {
      const c = sc.getAttribute('data-open-amv') || '';
      if (c) return { kind: 'sector', code: c, name: sc.getAttribute('data-open-name') || '' };
    }
    const kn = t.closest('[data-kname]');
    if (kn) {
      const c = kn.getAttribute('data-kname') || '';
      if (c) return { kind: ctxIsIndexCode(c) ? 'sector' : 'stock', code: c, name: (kn.textContent || '').trim() };
    }
    const ws1 = t.closest('[onclick*="watchSectorOpen"]');
    if (ws1) {
      const m = /watchSectorOpen\('([^']+)'\s*,\s*'([^']*)'/.exec(ws1.getAttribute('onclick') || '');
      if (m && m[1]) return { kind: 'sector', code: m[1], name: m[2] || '' };
    }
    const wc = t.closest('#panel-watchlist .wc[data-code], .wl-wc[data-code]');
    if (wc) {
      const c = wc.getAttribute('data-code') || '';
      if (c) {
        const dk = wc.getAttribute('data-kind') || '';
        const nmEl = wc.querySelector('.wl-nm, .wc-nm');
        const nm = nmEl ? String(nmEl.textContent || '').trim() : '';
        const kind = dk === 'sector' || dk === 'stock' ? dk : (ctxIsIndexCode(c) ? 'sector' : 'stock');
        return { kind: kind, code: c, name: nm };
      }
    }
    const secRow = t.closest('.card-host[data-card-key^="sector::"] [data-code]');
    if (secRow) {
      const c = secRow.getAttribute('data-code') || '';
      if (c) {
        const nmEl = secRow.querySelector('.nm-t');
        const nm = nmEl ? String(nmEl.textContent || '').trim() : '';
        return { kind: 'sector', code: c, name: nm };
      }
    }
    return null;
  }

  function ctxEnsureNode() {
    if (ctxState.node && ctxState.node.isConnected) return ctxState.node;
    const node = document.createElement('div');
    node.id = 'ctx-menu';
    node.className = 'ctx-menu';
    node.hidden = true;
    document.body.append(node);

    let openSub = null;
    let anchorPt = null;
    let closeTimer = 0;

    const clearSubTimer = function () {
      if (closeTimer) { clearTimeout(closeTimer); closeTimer = 0; }
    };
    const closeAllSub = function () {
      clearSubTimer();
      if (openSub) {
        openSub.classList.remove('is-open');
        openSub = null;
      }
      anchorPt = null;
    };
    const positionSub = function (sub) {
      const sm = sub ? sub.querySelector('.ctx-submenu') : null;
      if (!sm) return;
      if (openSub && openSub !== sub) openSub.classList.remove('is-open');
      sub.classList.remove('is-left');
      sub.classList.add('is-open');
      const r = sm.getBoundingClientRect();
      if (r.right > window.innerWidth - 8) sub.classList.add('is-left');
      const box = node.getBoundingClientRect();
      if (r.bottom > window.innerHeight - 8) {
        sm.style.top = Math.max(8 - box.top, (window.innerHeight - 8) - r.height - box.top) + 'px';
      } else {
        sm.style.top = '';
      }
      openSub = sub;
    };

    node.addEventListener('mousemove', function (event) {
      const t = event.target;
      const inSm = !!(t && t.closest && t.closest('.ctx-submenu'));
      const sub = t && t.closest ? t.closest('.ctx-sub') : null;
      const curPt = { x: event.clientX, y: event.clientY };

      if (inSm || (sub && sub === openSub)) {
        clearSubTimer();
        anchorPt = curPt;
        return;
      }

      if (openSub) {
        const sm = openSub.querySelector('.ctx-submenu');
        if (sm && anchorPt) {
          const sr = sm.getBoundingClientRect();
          const edgeX = openSub.classList.contains('is-left') ? sr.right : sr.left;
          const topCorner = { x: edgeX, y: sr.top - 12 };
          const botCorner = { x: edgeX, y: sr.bottom + 12 };
          if (inTriangle(curPt, anchorPt, topCorner, botCorner)) {
            clearSubTimer();
            closeTimer = setTimeout(function () {
              closeAllSub();
              if (sub) {
                positionSub(sub);
                anchorPt = curPt;
              }
            }, 260);
            return;
          }
        }
        closeAllSub();
      }

      if (sub) {
        positionSub(sub);
        anchorPt = curPt;
      }
    });
    node.addEventListener('mouseleave', function () {
      clearSubTimer();
      closeTimer = setTimeout(closeAllSub, 160);
    });

    ctxState.closeSub = closeAllSub;
    ctxState.node = node;
    return node;
  }

  function ctxClose() {
    const node = ctxState.node;
    ctxState.seq += 1;
    if (typeof ctxState.closeSub === 'function') ctxState.closeSub();
    if (!node) return;
    node.hidden = true;
    node.textContent = '';
    delete node.dataset.ctxKind;
    delete node.dataset.ctxCode;
    delete node.dataset.ctxName;
    ctxState.list = null;
    ctxState.newsMeta = null;
  }

  async function ctxGroups(kind) {
    if (!ctxState.groups || Date.now() - ctxState.groupsAt > CTX_GROUP_TTL) {
      try {
        const res = await fetch('/api/p/watchlist/groups', { cache: 'no-store' });
        const data = await res.json();
        ctxState.groups = (data && data.groups) || [];
        ctxState.groupsAt = Date.now();
      } catch (err) {
        ctxState.groups = ctxState.groups || [];
      }
    }
    return (ctxState.groups || []).filter(function (g) {
      if (!g || g.kind !== kind) return false;
      if (kind === 'stock' && /^\d{4}$/.test(String(g.name || '').trim())) return false;
      return true;
    });
  }

  async function ctxWatchState(kind, code) {
    try {
      const res = await fetch('/api/p/watchlist/state?kind=' + encodeURIComponent(kind)
        + '&code=' + encodeURIComponent(code), { cache: 'no-store' });
      const data = await res.json();
      if (!data || typeof data !== 'object') {
        return { watched: false, groups: [], in_holdings: false, in_watchlist: false, in_mmdd: false, mmdd_group: '', mmdd_name: '' };
      }
      return {
        watched: !!data.watched,
        groups: Array.isArray(data.groups) ? data.groups : [],
        in_holdings: !!data.in_holdings,
        in_watchlist: !!data.in_watchlist,
        in_mmdd: !!data.in_mmdd,
        mmdd_group: String(data.mmdd_group || ''),
        mmdd_name: String(data.mmdd_name || ''),
      };
    } catch (err) {
      return { watched: false, groups: [], in_holdings: false, in_watchlist: false, in_mmdd: false, mmdd_group: '', mmdd_name: '' };
    }
  }

  async function ctxEtfSectorOf(code) {
    const key = String(code || '').trim().toUpperCase();
    if (!key) return null;
    if (!ctxState.etf || Date.now() - ctxState.etfAt > CTX_MAP_TTL) {
      try {
        const res = await fetch('/api/etf_sector_map.json', { cache: 'no-store' });
        const data = await res.json();
        ctxState.etf = (data && data.map) || {};
        ctxState.etfAt = Date.now();
      } catch (err) {
        ctxState.etf = ctxState.etf || {};
      }
    }
    const hit = (ctxState.etf || {})[key];
    return hit && hit.sector_code ? hit : null;
  }

  async function ctxAddWatch(kind, code, name, group, opts) {
    const o = opts && typeof opts === 'object' ? opts : {};
    const payload = { code: code, name: name, kind: kind };
    if (o.autoMmdd) payload.autoMmdd = true;
    else payload.group = group || '';
    try {
      const res = await fetch('/api/p/watchlist/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data && data.ok !== false) {
        const gn = data.group_name || '';
        const msg = o.autoMmdd
          ? ('已加入选股' + (gn ? '「' + gn + '」' : '') + '：' + (name || code))
          : ('已加入' + (gn ? '「' + gn + '」' : '自选') + '：' + (name || code));
        toast(msg);
        try { document.dispatchEvent(new CustomEvent('panel:watchlist-updated')); } catch (_) {}
      }
      else toast('加入失败：' + ((data && data.detail) || '未知错误'));
    } catch (err) { toast('加入失败：' + err.message); }
  }

  async function ctxRemoveWatch(code, name, group, groupName) {
    const payload = { code: code };
    if (group) payload.group = group;
    try {
      const res = await fetch('/api/p/watchlist/remove', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data && data.ok !== false) {
        toast('已从' + (groupName ? '「' + groupName + '」' : '自选') + '移出：' + (name || code));
        try { document.dispatchEvent(new CustomEvent('panel:watchlist-updated')); } catch (_) {}
      } else {
        toast('移出失败');
      }
    } catch (err) { toast('移出失败：' + err.message); }
  }

  function openKlineOverlay(meta, code, name, list, opts) {
    loadModule(meta.plugin).then(function (mod) {
      const fn = mod && (mod.openKlineStandalone || mod.openKline);
      if (typeof fn !== 'function') {
        console.warn('[shell] kline 插件未导出 openKlineStandalone，退回切卡');
        selectCard(meta.key, { code: code, name: name || '' });
        return;
      }
      const api = makeCtx(meta.plugin, { id: meta.id, title: meta.title }).api;
      const o = opts && typeof opts === 'object' ? opts : null;
      const payload = { api: api, code: code, name: name || '', period: (o && o.period) || null, list: list || null };
      if (o) {
        if (o.forceMode != null) payload.forceMode = o.forceMode;
        if (o.forcePeriod != null) payload.forcePeriod = o.forcePeriod;
        if (o.viewMode != null) payload.viewMode = o.viewMode;
        if (o.intradayDate != null) payload.intradayDate = o.intradayDate;
      }
      Promise.resolve(fn(payload))
        .catch(function (err) {
          console.warn('[shell] K 线弹窗打开失败', code, err);
          toast('K 线弹窗打开失败：' + (err && err.message ? err.message : err));
        });
    }).catch(function (err) {
      console.warn('[shell] kline 插件加载失败', code, err);
      toast('K 线插件加载失败：' + (err && err.message ? err.message : err));
    });
  }

  function openSectorOverlay(meta, code, name, winN) {
    loadModule(meta.plugin).then(function (mod) {
      const fn = mod && (mod.openDetailStandalone || mod.openDetail);
      if (typeof fn !== 'function') {
        if (window.parent !== window) {
          try {
            window.parent.postMessage({ type: pmAmv, code: code, name: name || '' }, parentOrigin());
          } catch (err) { /* 忽略 */ }
        } else {
          toast('板块详情不可用：' + (name || code));
        }
        return;
      }
      const api = makeCtx(meta.plugin, { id: meta.id, title: meta.title }).api;
      const open = function (wn) {
        fn({
          api: api, code: code, name: name, winN: wn || 1, date: null,
          onPeriod: function (n) { open(n); },
        });
      };
      open(winN || 1);
    }).catch(function (err) {
      console.warn('[shell] 板块详情加载失败', code, err);
      toast('板块详情加载失败：' + (name || code));
    });
  }

  function ctxCopy(text) {
    const s = String(text || '');
    if (!s) return;
    const done = function () { toast('已复制：' + s); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(s).then(done, function () { ctxCopyFallback(s, done); });
      return;
    }
    ctxCopyFallback(s, done);
  }

  function ctxCopyFallback(text, done) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.append(ta);
      ta.select();
      const ok = document.execCommand && document.execCommand('copy');
      ta.remove();
      if (ok) done(); else toast('复制失败');
    } catch (err) { toast('复制失败：' + err.message); }
  }

  function ctxPosition(node, ev) {
    node.style.left = '0px';
    node.style.top = '0px';
    const r = node.getBoundingClientRect();
    let left = ev.clientX;
    let top = ev.clientY;
    let flipX = false;
    let flipY = false;
    if (left + r.width > window.innerWidth - 8) {
      left = Math.max(8, window.innerWidth - r.width - 8);
      flipX = true;
    }
    if (top + r.height > window.innerHeight - 8) {
      top = Math.max(8, window.innerHeight - r.height - 8);
      flipY = true;
    }
    node.style.transformOrigin = (flipY ? 'bottom' : 'top') + ' ' + (flipX ? 'right' : 'left');
    node.style.left = left + 'px';
    node.style.top = top + 'px';
  }

  async function ctxOpen(ev, tgt) {
    const node = ctxEnsureNode();
    if (!node || !tgt || !tgt.code) return;
    const seq = ++ctxState.seq;
    if (tgt.kind === 'news') {
      node.dataset.ctxKind = 'news';
      node.dataset.ctxCode = tgt.uid || tgt.code || '';
      node.dataset.ctxName = tgt.name || '';
      ctxState.list = null;
      ctxState.newsMeta = tgt;
      node.innerHTML = buildItemsHtml('news', tgt.uid || tgt.code, tgt.name, [], false, null, null);
      node.hidden = false;
      ctxPosition(node, ev);
      return;
    }
    const headText = tgt.name && tgt.name !== tgt.code ? (tgt.name + ' · ' + tgt.code) : tgt.code;
    const loadTimer = setTimeout(function () {
      if (seq !== ctxState.seq) return;
      node.innerHTML = '<div class="ctx-head">' + esc(headText) + '</div>'
        + '<div class="ctx-loading"><i></i><span>正在读取菜单…</span></div>';
      node.hidden = false;
      ctxPosition(node, ev);
    }, 120);
    const [groups, watchState, etfSec] = await Promise.all([
      ctxGroups(tgt.kind),
      ctxWatchState(tgt.kind, tgt.code),
      tgt.kind === 'stock' ? ctxEtfSectorOf(tgt.code) : Promise.resolve(null),
    ]);
    clearTimeout(loadTimer);
    if (seq !== ctxState.seq) return;
    node.dataset.ctxKind = tgt.kind;
    node.dataset.ctxCode = tgt.code;
    node.dataset.ctxName = tgt.name || '';
    const list = klineListOf(ev.target);
    ctxState.list = list;
    node.innerHTML = buildItemsHtml(tgt.kind, tgt.code, tgt.name, groups, watchState, etfSec, list);
    node.hidden = false;
    ctxPosition(node, ev);
  }

  function bindCtxMenu() {
    ctxEnsureNode();
    document.addEventListener('contextmenu', function (event) {
      const tgt = ctxResolve(event.target);
      if (!tgt || !tgt.code) return;
      event.preventDefault();
      ctxOpen(event, tgt);
    });
    document.addEventListener('click', function (event) {
      const t = event.target;
      const nr = t && t.closest ? t.closest('.card-host[data-card-key^="news::"] .news-row[data-uid]') : null;
      if (nr) ctxState.lastNewsUid = nr.getAttribute('data-uid') || '';
      const node = ctxState.node;
      if (!node || node.hidden) return;
      const item = t && t.closest ? t.closest('.ctx-item[data-act]') : null;
      if (!item) {
        if (!(t && t.closest && t.closest('#ctx-menu'))) ctxClose();
        return;
      }
      onRunAction(item);
    });
    document.addEventListener('panel:watchlist-updated', function () {
      ctxState.groupsAt = 0;
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') ctxClose();
    });
    window.addEventListener('scroll', function () { ctxClose(); }, true);
    window.addEventListener('resize', function () { ctxClose(); });
    window.addEventListener('blur', function () { ctxClose(); });
  }

  return {
    state: ctxState,
    ctxClose, ctxAddWatch, ctxRemoveWatch, openKlineOverlay, openSectorOverlay,
    ctxCopy, bindCtxMenu,
  };
}
