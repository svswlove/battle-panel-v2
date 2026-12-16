// 概念追踪卡片 · 现代主从工作台（./frontend/{css,helpers,list,detail}.js）

import { ensureConceptCss } from './frontend/css.js';
import { buildConceptStockPool, conceptKeyOf, errText, esc, filterPoolItems, guideHtml } from './frontend/helpers.js';
import { masterListHtml, tabsHtml, toolbarHtml } from './frontend/list.js';
import { detailPaneHtml, resolveSelectedSlug, syncConceptKlineLists } from './frontend/detail.js';

function fitToStage(wrap, stage) {
  if (!wrap || !stage) return;
  const vw = (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1280;
  const cs = typeof getComputedStyle === 'function' ? getComputedStyle(stage) : null;
  const avail = (stage.clientHeight || 0) - (cs ? (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0) : 0);
  const fit = vw > 980 && avail >= 480;
  wrap.classList.toggle('is-fit', fit);
  wrap.style.height = fit ? avail + 'px' : '';
}

const SHELL_HTML = '<header class="cp-hero pv-card card">'
  + '<div class="cp-hero-l"><span class="cp-hero-title">概念追踪</span><div class="cp-pool-tabs" role="tablist" aria-label="概念池视图" data-k="tabs"></div></div>'
  + '<div class="cp-hero-r"><div class="cp-layout-seg" role="group" aria-label="布局模式" data-k="layoutSeg">'
  + '<button type="button" class="cp-seg-btn active" data-cplayout="split" aria-pressed="true">分栏</button>'
  + '<button type="button" class="cp-seg-btn" data-cplayout="grid" aria-pressed="false">网格</button></div>'
  + '<span class="cp-upd" data-k="upd">总表更新 <b>—</b></span>'
  + '<div class="cp-search"><input type="search" data-k="input" placeholder="检索概念 / 标的 / 板块…" aria-label="检索概念或标的" autocomplete="off" /><button type="button" class="cp-search-clr" data-cpact="clear-q" title="清空搜索" hidden>×</button></div>'
  + '<button type="button" class="cp-btn" data-cpact="reload">刷新</button></div></header>'
  + '<div class="cp-err" data-k="status" hidden></div><div class="cp-toolbar pv-card card" data-k="toolbar"></div>'
  + '<div class="cp-body" data-k="body"><div class="cp-split" data-k="split"><div class="cp-master" data-k="master" role="listbox" aria-label="概念列表"></div><section class="cp-detail pv-card card" data-k="detail" aria-live="polite"></section></div></div>'
  + '<div class="cp-src">数据源：/api/concept.json（总表索引）· /api/concept.json?slug=（概念跟踪笔记，服务端 MD 渲染）。只读访问，成分股点击直达 K 线并透传同概念多股并列；板块点击直达板块详情。</div>';

export default {
  cards: [{
    id: 'concept.main', title: '概念追踪', slot: 'main', order: 55,

    async mount(root, ctx) {
      ensureConceptCss();
      root.textContent = '';
      const api = ctx.api;
      const initArgs = (ctx && ctx.card && ctx.card.args) || {};
      const S = {
        alive: true, loading: false, view: 'active', layout: 'split', filter: 'all', q: '',
        data: null, selectedKey: '', pendingSlug: initArgs.slug ? String(initArgs.slug).trim() : '',
        detailCache: new Map(), detailSeq: 0, detailPool: [], html: Object.create(null), el: {}, ro: null,
      };
      this._cp = S;

      const wrap = document.createElement('div');
      wrap.className = 'cp-wb';
      wrap.innerHTML = SHELL_HTML;
      root.append(wrap);

      const el = { wrap, clearQ: wrap.querySelector('[data-cpact="clear-q"]'), reload: wrap.querySelector('[data-cpact="reload"]') };
      for (const k of ['tabs', 'layoutSeg', 'upd', 'input', 'status', 'toolbar', 'body', 'split', 'master', 'detail']) {
        el[k] = wrap.querySelector(`[data-k="${k}"]`);
      }
      S.el = el;

      const stage = root.parentElement;
      fitToStage(wrap, stage);
      if (stage && typeof ResizeObserver === 'function') {
        S.ro = new ResizeObserver(() => fitToStage(wrap, stage));
        S.ro.observe(stage);
      }

      const setHtml = (node, html, key) => {
        if (!node) return false;
        if (S.html[key] === html) return false;
        S.html[key] = html; node.innerHTML = html; return true;
      };
      const setStatus = (text) => { el.status.hidden = !text; el.status.textContent = text || ''; };

      const currentSelection = () => {
        const filtered = filterPoolItems(S.view, S.data, { q: S.q, filter: S.filter });
        let selectedIdx = filtered.findIndex((it, i) => conceptKeyOf(S.view, it, i) === S.selectedKey);
        if (selectedIdx < 0 && filtered.length) { selectedIdx = 0; S.selectedKey = conceptKeyOf(S.view, filtered[0], 0); }
        else if (!filtered.length) S.selectedKey = '';
        return { filtered, selected: selectedIdx >= 0 ? filtered[selectedIdx] : null, selectedIdx };
      };

      const ensureDetailLoaded = async (slug, { force = false } = {}) => {
        if (!slug) return;
        const cached = S.detailCache.get(slug);
        if (!force && cached && (cached.status === 'ok' || cached.status === 'loading')) return;
        const seq = ++S.detailSeq;
        S.detailCache.set(slug, { status: 'loading' });
        renderDetailOnly();
        try {
          const d = await api.get('/api/concept.json?slug=' + encodeURIComponent(slug));
          if (!S.alive) return;
          S.detailCache.set(slug, (!d || d.ok === false)
            ? { status: 'error', httpStatus: 0, error: (d && d.error) || '未知错误' }
            : { status: 'ok', html: d.html || '' });
        } catch (e) {
          if (!S.alive) return;
          S.detailCache.set(slug, { status: 'error', httpStatus: (e && e.status) || 0, error: errText(e) });
        }
        if (!S.alive) return;
        const cur = currentSelection();
        if (seq === S.detailSeq || (cur.selected && resolveSelectedSlug(S.view, cur.selected, S.data) === slug)) renderDetailOnly();
      };

      const syncDetail = (filtered, selected, forceLoad) => {
        const slug = selected ? resolveSelectedSlug(S.view, selected, S.data) : null;
        const entry = slug ? S.detailCache.get(slug) : null;
        if (S.layout === 'grid') {
          const info = syncConceptKlineLists(wrap, S, filtered, null);
          S.detailPool = info.detailPool || buildConceptStockPool(S.view, selected, S.data);
          return;
        }
        const changed = setHtml(el.detail, detailPaneHtml(S, selected, entry), 'detail');
        const info = syncConceptKlineLists(wrap, S, filtered, selected);
        S.detailPool = info.detailPool || buildConceptStockPool(S.view, selected, S.data);
        if ((forceLoad || changed) && slug && !entry) ensureDetailLoaded(slug);
      };

      const renderDetailOnly = () => {
        if (!S.data) return;
        const { filtered, selected } = currentSelection();
        syncDetail(filtered, selected, false);
      };

      const syncLayoutUi = () => {
        const isGrid = S.layout === 'grid';
        wrap.classList.toggle('is-grid', isGrid); el.split.classList.toggle('is-grid', isGrid); el.detail.hidden = isGrid;
        if (el.layoutSeg) {
          for (const btn of el.layoutSeg.querySelectorAll('[data-cplayout]')) {
            const on = btn.getAttribute('data-cplayout') === S.layout;
            btn.classList.toggle('active', on); btn.setAttribute('aria-pressed', String(on));
          }
        }
      };

      const syncMasterSelection = () => {
        for (const card of el.master.querySelectorAll('.cp-mcard[data-cpselect]')) {
          const on = card.getAttribute('data-cpselect') === S.selectedKey;
          card.classList.toggle('is-selected', on); card.setAttribute('aria-selected', String(on));
        }
      };

      const render = () => {
        el.clearQ.hidden = !S.q;
        syncLayoutUi();
        setHtml(el.tabs, tabsHtml(S), 'tabs');
        if (!S.data) return;
        el.toolbar.hidden = false;
        if (!el.split.parentNode) { el.body.textContent = ''; el.body.append(el.split); }
        const { filtered, selected } = currentSelection();
        setHtml(el.toolbar, toolbarHtml(S, filtered), 'toolbar:' + S.view);
        setHtml(el.master, masterListHtml(S, filtered, S.selectedKey), 'master:' + S.view);
        syncMasterSelection();
        syncDetail(filtered, selected, true);
      };

      const renderMissingMaster = (title, detailText) => {
        el.toolbar.hidden = true;
        const html = guideHtml(title, detailText, '概念页只读 夏天-activity/概念追踪/，不写文件；补好后点右上「刷新」。');
        if (S.html.err !== html) { S.html.err = html; el.body.innerHTML = html; }
      };

      const load = async ({ resetDetail = false } = {}) => {
        if (!S.alive || S.loading) return;
        S.loading = true; el.reload.disabled = true; el.reload.textContent = '刷新中…';
        if (resetDetail) S.detailCache.clear();
        try {
          const data = await api.get('/api/concept.json');
          if (!S.alive) return;
          if (!data || data.ok === false) {
            S.data = null; setStatus('概念数据不可用：' + ((data && data.error) || '未知'));
            setHtml(el.tabs, tabsHtml(S), 'tabs');
            renderMissingMaster('概念总表没找到', (data && (data.guide || data.error)) || '概念数据不可用');
            return;
          }
          S.data = data; setStatus('');
          el.upd.innerHTML = '总表更新 <b>' + esc(data.updated || '—') + '</b>';
          if (S.pendingSlug) {
            const want = S.pendingSlug; S.pendingSlug = '';
            for (const vKey of ['active', 'archived']) {
              const arr = Array.isArray(data[vKey]) ? data[vKey] : [];
              const hitIdx = arr.findIndex((x) => x && (x.slug === want || x.name === want));
              if (hitIdx >= 0) { S.view = vKey; S.filter = 'all'; S.selectedKey = conceptKeyOf(vKey, arr[hitIdx], hitIdx); break; }
            }
          }
          S.html = Object.create(null); render();
        } catch (e) {
          if (!S.alive) return;
          S.data = null; setStatus('概念数据加载失败：' + errText(e)); setHtml(el.tabs, tabsHtml(S), 'tabs');
          if (e && e.payload && e.payload.detail) renderMissingMaster('概念总表没找到', e.payload.detail);
          else { el.toolbar.hidden = true; el.body.innerHTML = `<div class="cp-state-box pv-card card"><div class="cp-empty">概念数据加载失败：${esc(errText(e))}</div></div>`; }
        } finally {
          S.loading = false;
          if (S.alive) { el.reload.disabled = false; el.reload.textContent = '刷新'; }
        }
      };
      S.load = load;

      const selectByKey = (key, cardEl) => {
        if (!key) return;
        const wasGrid = S.layout === 'grid';
        if (wasGrid) { S.layout = 'split'; syncLayoutUi(); }
        if (key !== S.selectedKey || wasGrid) { S.selectedKey = key; syncMasterSelection(); el.detail.scrollTop = 0; renderDetailOnly(); }
        if (wasGrid && cardEl && typeof cardEl.scrollIntoView === 'function') {
          try { cardEl.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch { /* ignore */ }
        }
      };

      const actions = {
        reload: () => load({ resetDetail: true }),
        'clear-q': () => { S.q = ''; el.input.value = ''; render(); el.input.focus(); },
        'clear-filter': () => { S.q = ''; S.filter = 'all'; el.input.value = ''; render(); },
        'retry-detail': (actEl) => { const slug = actEl.getAttribute('data-slug'); if (slug) ensureDetailLoaded(slug, { force: true }); },
        'open-kline-pool': () => {
          const pool = Array.isArray(S.detailPool) ? S.detailPool : [];
          if (pool.length && typeof CustomEvent === 'function' && typeof document !== 'undefined') {
            document.dispatchEvent(new CustomEvent('panel:open-kline', {
              detail: { code: pool[0].code, name: pool[0].name, list: pool.length >= 2 ? pool : null, forceMode: 'compare', forcePeriod: 'd' },
              bubbles: true, cancelable: true,
            }));
          }
        },
      };

      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        if (t.closest('[data-open-kline],[data-open-amv]')) return;
        const evBtn = t.closest('[data-open-event]');
        if (evBtn) {
          ev.stopPropagation();
          const eventId = evBtn.getAttribute('data-open-event') || '';
          if (eventId && typeof CustomEvent === 'function') {
            root.dispatchEvent(new CustomEvent('panel:open-card', { detail: { cardId: 'event.main', args: { tab: 'timeline', eventId } }, bubbles: true, cancelable: true }));
          }
          return;
        }
        const actEl = t.closest('[data-cpact]');
        if (actEl) { const fn = actions[actEl.getAttribute('data-cpact')]; if (fn) fn(actEl); return; }
        const layoutBtn = t.closest('[data-cplayout]');
        if (layoutBtn) {
          const next = layoutBtn.getAttribute('data-cplayout') === 'grid' ? 'grid' : 'split';
          if (next !== S.layout) { S.layout = next; syncLayoutUi(); if (next === 'split' && S.data) renderDetailOnly(); }
          return;
        }
        const pill = t.closest('[data-cptab]');
        if (pill) {
          const next = pill.getAttribute('data-cptab') || 'active';
          if (next !== S.view) { S.view = next; S.filter = 'all'; S.selectedKey = ''; el.master.scrollTop = el.detail.scrollTop = 0; S.html = Object.create(null); render(); }
          return;
        }
        const fchip = t.closest('[data-cpfilter]');
        if (fchip) { const next = fchip.getAttribute('data-cpfilter') || 'all'; if (next !== S.filter) { S.filter = next; el.master.scrollTop = 0; render(); } return; }
        const cardEl = t.closest('.cp-mcard[data-cpselect]');
        if (cardEl) selectByKey(cardEl.getAttribute('data-cpselect'), cardEl);
      });

      el.master.addEventListener('keydown', (ev) => {
        if ((ev.key !== 'Enter' && ev.key !== ' ') || !ev.target || !ev.target.closest || ev.target.closest('[data-open-kline],[data-open-amv]')) return;
        const cardEl = ev.target.closest('.cp-mcard[data-cpselect]');
        if (cardEl) { ev.preventDefault(); selectByKey(cardEl.getAttribute('data-cpselect'), cardEl); }
      });

      el.input.addEventListener('input', () => { S.q = String(el.input.value || ''); el.master.scrollTop = 0; render(); });
      await load();
    },

    async unmount() {
      const S = this._cp;
      if (!S) return;
      S.alive = false;
      if (S.ro) { try { S.ro.disconnect(); } catch { /* ignore */ } S.ro = null; }
      if (S.detailCache) S.detailCache.clear();
      S.html = Object.create(null);
      this._cp = null;
    },

    async refresh() {
      const S = this._cp;
      if (!S || !S.alive || S.loading) return;
      await S.load({ resetDetail: true });
    },
  }],
};
