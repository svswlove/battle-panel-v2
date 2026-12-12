// ============================================================================
// 概念追踪卡片 · 现代主从工作台（模块化重构：./frontend/{css,helpers,list,detail}.js）
// ----------------------------------------------------------------------------
// 端点（concept 插件 mount=root，路径与旧端同名，走绝对 /api/ 前缀）：
//   GET /api/concept.json            → 总表索引（活跃 / 观察池 / 链位 / 已归档）
//   GET /api/concept.json?slug=xxx   → 单概念概况 Markdown 渲染 HTML（{ok, slug, html}）
//
// 契约（docs/CONTRACT.md §5 & PANEL_V2_REDESIGN_MASTER_PLAN §⑧）：
//   1. 原生 ES module，import 期零 DOM 副作用，单文件 <= 600 行，后端 Python 零改动。
//   2. 只走 ctx.api.get，零写盘、零裸 fetch；100% themes.css / shell.css 语义变量，零裸色。
//   3. 核心卡片接入 .pv-card / .card 兼容 shell_fx.js；骨架只建一次 + 字符串比对防闪。
//   4. 个股点击通过 data-open-kline / data-open-name（并挂载 _klineList）与 panel:open-kline
//      透传当前概念全部成分股至 K 线多股并列；板块点击走 data-open-amv。
// ============================================================================

import { ensureConceptCss } from './frontend/css.js';
import {
  buildConceptStockPool,
  conceptKeyOf,
  errText,
  esc,
  filterPoolItems,
  guideHtml,
} from './frontend/helpers.js';
import { masterListHtml, tabsHtml, toolbarHtml } from './frontend/list.js';
import {
  detailPaneHtml,
  resolveSelectedSlug,
  syncConceptKlineLists,
} from './frontend/detail.js';

function fitToStage(wrap, stage) {
  if (!wrap || !stage) return;
  const vw = (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1280;
  const sh = stage.clientHeight || 0;
  if (vw <= 980 || sh < 480) {
    wrap.classList.remove('is-fit');
    wrap.style.height = '';
    return;
  }
  const cs = typeof getComputedStyle === 'function' ? getComputedStyle(stage) : null;
  const pt = cs ? (parseFloat(cs.paddingTop) || 0) : 0;
  const pb = cs ? (parseFloat(cs.paddingBottom) || 0) : 0;
  const avail = sh - pt - pb;
  if (avail < 480) {
    wrap.classList.remove('is-fit');
    wrap.style.height = '';
    return;
  }
  wrap.classList.add('is-fit');
  wrap.style.height = avail + 'px';
}

export default {
  cards: [{
    id: 'concept.main',
    title: '概念追踪',
    slot: 'main',
    order: 55,

    async mount(root, ctx) {
      ensureConceptCss();
      root.textContent = '';
      const api = ctx.api;
      const initArgs = (ctx && ctx.card && ctx.card.args) || {};
      const S = {
        alive: true,
        loading: false,
        view: 'active',
        layout: 'split',
        filter: 'all',
        q: '',
        data: null,
        selectedKey: '',
        pendingSlug: initArgs.slug ? String(initArgs.slug).trim() : '',
        detailCache: new Map(),
        detailSeq: 0,
        detailPool: [],
        html: Object.create(null),
        el: {},
        ro: null,
      };
      this._cp = S;

      const wrap = document.createElement('div');
      wrap.className = 'cp-wb';
      wrap.innerHTML = ''
        + '<header class="cp-hero pv-card card">'
        + '  <div class="cp-hero-l">'
        + '    <span class="cp-hero-title">概念追踪</span>'
        + '    <div class="cp-pool-tabs" role="tablist" aria-label="概念池视图" data-k="tabs"></div>'
        + '  </div>'
        + '  <div class="cp-hero-r">'
        + '    <div class="cp-layout-seg" role="group" aria-label="布局模式" data-k="layoutSeg">'
        + '      <button type="button" class="cp-seg-btn active" data-cplayout="split" aria-pressed="true">分栏</button>'
        + '      <button type="button" class="cp-seg-btn" data-cplayout="grid" aria-pressed="false">网格</button>'
        + '    </div>'
        + '    <span class="cp-upd" data-k="upd">总表更新 <b>—</b></span>'
        + '    <div class="cp-search">'
        + '      <input type="search" data-k="input" placeholder="检索概念 / 标的 / 板块…" aria-label="检索概念或标的" autocomplete="off" />'
        + '      <button type="button" class="cp-search-clr" data-cpact="clear-q" title="清空搜索" hidden>×</button>'
        + '    </div>'
        + '    <button type="button" class="cp-btn" data-cpact="reload">刷新</button>'
        + '  </div>'
        + '</header>'
        + '<div class="cp-err" data-k="status" hidden></div>'
        + '<div class="cp-toolbar pv-card card" data-k="toolbar"></div>'
        + '<div class="cp-body" data-k="body">'
        + '  <div class="cp-split" data-k="split">'
        + '    <div class="cp-master" data-k="master" role="listbox" aria-label="概念列表"></div>'
        + '    <section class="cp-detail pv-card card" data-k="detail" aria-live="polite"></section>'
        + '  </div>'
        + '</div>'
        + '<div class="cp-src">数据源：/api/concept.json（总表索引）· /api/concept.json?slug=（概念跟踪笔记，服务端 MD 渲染）。只读访问，成分股点击直达 K 线并透传同概念多股并列；板块点击直达板块详情。</div>';
      root.append(wrap);

      const q = (sel) => wrap.querySelector(sel);
      const $tabs = q('[data-k="tabs"]');
      const $layoutSeg = q('[data-k="layoutSeg"]');
      const $upd = q('[data-k="upd"]');
      const $input = q('[data-k="input"]');
      const $clearQ = q('[data-cpact="clear-q"]');
      const $reload = q('[data-cpact="reload"]');
      const $status = q('[data-k="status"]');
      const $toolbar = q('[data-k="toolbar"]');
      const $body = q('[data-k="body"]');
      const $split = q('[data-k="split"]');
      const $master = q('[data-k="master"]');
      const $detail = q('[data-k="detail"]');

      S.el = {
        wrap, tabs: $tabs, layoutSeg: $layoutSeg, upd: $upd, input: $input, clearQ: $clearQ, reload: $reload,
        status: $status, toolbar: $toolbar, body: $body, split: $split, master: $master, detail: $detail,
      };

      const stage = root.parentElement;
      fitToStage(wrap, stage);
      if (stage && typeof ResizeObserver === 'function') {
        S.ro = new ResizeObserver(() => fitToStage(wrap, stage));
        S.ro.observe(stage);
      }

      const setHtml = (el, html, key) => {
        if (!el) return false;
        if (S.html[key] === html) return false;
        S.html[key] = html;
        el.innerHTML = html;
        return true;
      };

      const setStatus = (text) => {
        if (!text) {
          $status.hidden = true;
          $status.textContent = '';
          return;
        }
        $status.hidden = false;
        $status.textContent = text;
      };

      const ensureDetailLoaded = async (slug, { force = false } = {}) => {
        if (!slug) return;
        const cached = S.detailCache.get(slug);
        if (cached && cached.status === 'ok' && !force) return;
        if (cached && cached.status === 'loading' && !force) return;

        const seq = ++S.detailSeq;
        S.detailCache.set(slug, { status: 'loading' });
        renderDetailOnly();

        try {
          const d = await api.get('/api/concept.json?slug=' + encodeURIComponent(slug));
          if (!S.alive) return;
          if (!d || d.ok === false) {
            S.detailCache.set(slug, {
              status: 'error',
              httpStatus: 0,
              error: (d && d.error) || '未知错误',
            });
          } else {
            S.detailCache.set(slug, { status: 'ok', html: d.html || '' });
          }
        } catch (e) {
          if (!S.alive) return;
          S.detailCache.set(slug, {
            status: 'error',
            httpStatus: (e && e.status) || 0,
            error: errText(e),
          });
        }
        if (S.alive && seq === S.detailSeq) {
          renderDetailOnly();
        } else if (S.alive) {
          const cur = currentSelection();
          if (cur.selected && resolveSelectedSlug(S.view, cur.selected, S.data) === slug) {
            renderDetailOnly();
          }
        }
      };

      const currentSelection = () => {
        const filtered = filterPoolItems(S.view, S.data, { q: S.q, filter: S.filter });
        let selected = null;
        let selectedIdx = -1;
        for (let i = 0; i < filtered.length; i++) {
          if (conceptKeyOf(S.view, filtered[i], i) === S.selectedKey) {
            selected = filtered[i];
            selectedIdx = i;
            break;
          }
        }
        if (!selected && filtered.length) {
          selected = filtered[0];
          selectedIdx = 0;
          S.selectedKey = conceptKeyOf(S.view, selected, 0);
        } else if (!filtered.length) {
          S.selectedKey = '';
        }
        return { filtered, selected, selectedIdx };
      };

      const renderDetailOnly = () => {
        if (!S.data) return;
        const { filtered, selected } = currentSelection();
        const slug = selected ? resolveSelectedSlug(S.view, selected, S.data) : null;
        const entry = slug ? S.detailCache.get(slug) : null;
        const changed = setHtml($detail, detailPaneHtml(S, selected, entry), 'detail');
        const info = syncConceptKlineLists(wrap, S, filtered, selected);
        S.detailPool = info.detailPool || buildConceptStockPool(S.view, selected, S.data);
        if (changed && slug && !entry) {
          ensureDetailLoaded(slug);
        }
      };

      const syncLayoutUi = () => {
        const isGrid = S.layout === 'grid';
        wrap.classList.toggle('is-grid', isGrid);
        $split.classList.toggle('is-grid', isGrid);
        $detail.hidden = isGrid;
        if ($layoutSeg) {
          const btns = $layoutSeg.querySelectorAll('[data-cplayout]');
          for (let i = 0; i < btns.length; i++) {
            const on = btns[i].getAttribute('data-cplayout') === S.layout;
            btns[i].classList.toggle('active', on);
            btns[i].setAttribute('aria-pressed', on ? 'true' : 'false');
          }
        }
      };

      const syncMasterSelectionClasses = () => {
        const cards = $master.querySelectorAll('.cp-mcard[data-cpselect]');
        for (let i = 0; i < cards.length; i++) {
          const on = cards[i].getAttribute('data-cpselect') === S.selectedKey;
          cards[i].classList.toggle('is-selected', on);
          cards[i].setAttribute('aria-selected', on ? 'true' : 'false');
        }
      };

      const render = () => {
        $clearQ.hidden = !S.q;
        syncLayoutUi();
        setHtml($tabs, tabsHtml(S), 'tabs');

        if (!S.data) return;
        $toolbar.hidden = false;
        if (!$split.parentNode) {
          $body.textContent = '';
          $body.append($split);
        }

        const { filtered, selected } = currentSelection();
        setHtml($toolbar, toolbarHtml(S, filtered), 'toolbar:' + S.view);
        setHtml($master, masterListHtml(S, filtered, S.selectedKey), 'master:' + S.view);
        syncMasterSelectionClasses();

        const slug = selected ? resolveSelectedSlug(S.view, selected, S.data) : null;
        const entry = slug ? S.detailCache.get(slug) : null;
        if (S.layout === 'grid') {
          const info = syncConceptKlineLists(wrap, S, filtered, null);
          S.detailPool = info.detailPool || buildConceptStockPool(S.view, selected, S.data);
          return;
        }
        setHtml($detail, detailPaneHtml(S, selected, entry), 'detail');
        const info = syncConceptKlineLists(wrap, S, filtered, selected);
        S.detailPool = info.detailPool || buildConceptStockPool(S.view, selected, S.data);
        if (slug && !entry) {
          ensureDetailLoaded(slug);
        }
      };

      const renderMissingMaster = (title, detailText) => {
        $toolbar.hidden = true;
        const html = guideHtml(
          title,
          detailText,
          '概念页只读 夏天-activity/概念追踪/，不写文件；补好后点右上「刷新」。'
        );
        if (S.html.err !== html) {
          S.html.err = html;
          $body.innerHTML = html;
        }
      };

      const load = async ({ resetDetail = false } = {}) => {
        if (!S.alive || S.loading) return;
        S.loading = true;
        $reload.disabled = true;
        $reload.textContent = '刷新中…';
        if (resetDetail) S.detailCache.clear();

        try {
          const data = await api.get('/api/concept.json');
          if (!S.alive) return;
          if (!data || data.ok === false) {
            S.data = null;
            setStatus('概念数据不可用：' + ((data && data.error) || '未知'));
            setHtml($tabs, tabsHtml(S), 'tabs');
            renderMissingMaster('概念总表没找到', (data && (data.guide || data.error)) || '概念数据不可用');
            return;
          }
          S.data = data;
          setStatus('');
          $upd.innerHTML = '总表更新 <b>' + esc(data.updated || '—') + '</b>';
          if (S.pendingSlug) {
            const want = S.pendingSlug;
            S.pendingSlug = '';
            for (const vKey of ['active', 'archived']) {
              const arr = Array.isArray(data[vKey]) ? data[vKey] : [];
              const hitIdx = arr.findIndex((x) => x && (x.slug === want || x.name === want));
              if (hitIdx >= 0) {
                S.view = vKey;
                S.filter = 'all';
                S.selectedKey = conceptKeyOf(vKey, arr[hitIdx], hitIdx);
                break;
              }
            }
          }
          S.html = Object.create(null);
          render();
        } catch (e) {
          if (!S.alive) return;
          S.data = null;
          const payload = (e && e.payload) || {};
          setStatus('概念数据加载失败：' + errText(e));
          setHtml($tabs, tabsHtml(S), 'tabs');
          if (payload.detail) {
            renderMissingMaster('概念总表没找到', payload.detail);
          } else {
            $toolbar.hidden = true;
            $body.innerHTML = '<div class="cp-state-box pv-card card"><div class="cp-empty">概念数据加载失败：'
              + esc(errText(e)) + '</div></div>';
          }
        } finally {
          S.loading = false;
          if (S.alive) {
            $reload.disabled = false;
            $reload.textContent = '刷新';
          }
        }
      };
      S.load = load;

      const selectByKey = (key, cardEl) => {
        if (!key) return;
        const wasGrid = S.layout === 'grid';
        if (wasGrid) {
          S.layout = 'split';
          syncLayoutUi();
        }
        if (key !== S.selectedKey) {
          S.selectedKey = key;
          syncMasterSelectionClasses();
          $detail.scrollTop = 0;
          renderDetailOnly();
        } else if (wasGrid) {
          syncMasterSelectionClasses();
          $detail.scrollTop = 0;
          renderDetailOnly();
        }
        if (wasGrid && cardEl && typeof cardEl.scrollIntoView === 'function') {
          try {
            cardEl.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
          } catch (e) { /* 兼容无 smooth 参数环境 */ }
        }
      };

      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        // 占位芯片归壳层 K 线/板块桥接（[data-open-kline] / [data-open-amv]），卡内不得抢为选中/详情触发
        if (t.closest('[data-open-kline],[data-open-amv]')) return;

        const evBtn = t.closest('[data-open-event]');
        if (evBtn) {
          ev.stopPropagation();
          const eventId = evBtn.getAttribute('data-open-event') || '';
          if (eventId && typeof CustomEvent === 'function') {
            root.dispatchEvent(new CustomEvent('panel:open-card', {
              detail: { cardId: 'event.main', args: { tab: 'timeline', eventId } },
              bubbles: true,
              cancelable: true,
            }));
          }
          return;
        }

        const actEl = t.closest('[data-cpact]');
        if (actEl) {
          const act = actEl.getAttribute('data-cpact');
          if (act === 'reload') {
            load({ resetDetail: true });
            return;
          }
          if (act === 'clear-q') {
            S.q = '';
            $input.value = '';
            render();
            $input.focus();
            return;
          }
          if (act === 'clear-filter') {
            S.q = '';
            S.filter = 'all';
            $input.value = '';
            render();
            return;
          }
          if (act === 'retry-detail') {
            const slug = actEl.getAttribute('data-slug');
            if (slug) ensureDetailLoaded(slug, { force: true });
            return;
          }
          if (act === 'open-kline-pool') {
            const pool = Array.isArray(S.detailPool) ? S.detailPool : [];
            if (pool.length && typeof CustomEvent === 'function' && typeof document !== 'undefined') {
              document.dispatchEvent(new CustomEvent('panel:open-kline', {
                detail: {
                  code: pool[0].code,
                  name: pool[0].name,
                  list: pool.length >= 2 ? pool : null,
                  forceMode: 'compare',
                  forcePeriod: 'd',
                },
                bubbles: true,
                cancelable: true,
              }));
            }
            return;
          }
        }

        const layoutBtn = t.closest('[data-cplayout]');
        if (layoutBtn) {
          const nextLayout = layoutBtn.getAttribute('data-cplayout') === 'grid' ? 'grid' : 'split';
          if (nextLayout !== S.layout) {
            S.layout = nextLayout;
            syncLayoutUi();
            if (nextLayout === 'split' && S.data) {
              renderDetailOnly();
            }
          }
          return;
        }

        const pill = t.closest('[data-cptab]');
        if (pill) {
          const nextView = pill.getAttribute('data-cptab') || 'active';
          if (nextView !== S.view) {
            S.view = nextView;
            S.filter = 'all';
            S.selectedKey = '';
            $master.scrollTop = 0;
            $detail.scrollTop = 0;
            S.html = Object.create(null);
            render();
          }
          return;
        }

        const fchip = t.closest('[data-cpfilter]');
        if (fchip) {
          const nextFilter = fchip.getAttribute('data-cpfilter') || 'all';
          if (nextFilter !== S.filter) {
            S.filter = nextFilter;
            $master.scrollTop = 0;
            render();
          }
          return;
        }

        const cardEl = t.closest('.cp-mcard[data-cpselect]');
        if (cardEl) {
          selectByKey(cardEl.getAttribute('data-cpselect'), cardEl);
        }
      });

      $master.addEventListener('keydown', (ev) => {
        if (ev.key !== 'Enter' && ev.key !== ' ') return;
        const t = ev.target;
        if (!t || !t.closest) return;
        if (t.closest('[data-open-kline],[data-open-amv]')) return;
        const cardEl = t.closest('.cp-mcard[data-cpselect]');
        if (cardEl) {
          ev.preventDefault();
          selectByKey(cardEl.getAttribute('data-cpselect'), cardEl);
        }
      });

      $input.addEventListener('input', () => {
        S.q = String($input.value || '');
        $master.scrollTop = 0;
        render();
      });

      await load();
    },

    async unmount() {
      const S = this._cp;
      if (!S) return;
      S.alive = false;
      if (S.ro) {
        try { S.ro.disconnect(); } catch (e) { /* 忽略 */ }
        S.ro = null;
      }
      if (S.detailCache) S.detailCache.clear();
      S.html = Object.create(null);
      this._cp = null;
    },

    // 总表日频，不声明 refreshEvery；保留 refresh() 契约占位供手动刷新
    async refresh() {
      const S = this._cp;
      if (!S || !S.alive || S.loading) return;
      await S.load({ resetDetail: true });
    },
  }],
};
