// ============================================================================
// 估值卡 · 原生四页前端（总览与成长池 / 行业与交叉透视 / 预期修正 / 事件资讯）
// ----------------------------------------------------------------------------
// 架构边界：
//   · 只读消费 `/meta` 与 `/data`（后端读 peg_latest.json / cache / HTML 兜底）；
//   · 零 iframe、零 DOM 手术、100% 语义 token，原生跟随三主题与开源主题包；
//   · 股票点击走 `panel:open-kline`（携带当前筛选列表），行业点击走 `panel:open-card`；
//   · 右键直接复用壳 `data-ctx="stock"` 全局菜单；刷新走 core `/api/shell/run-script`。
// ============================================================================

import { STYLE_ID_CSS, VALUATION_CSS } from './frontend/css.js';
import {
  TABS,
  buildIndustryOpenDetail,
  buildMarketLineText,
  collectFrameStockList,
  computeDerived,
  describeArtifactStatus,
  esc,
} from './frontend/helpers.js';
import { renderPoolPage, renderScatterSvg } from './frontend/view_pool.js';
import { drawCrossCharts, renderIndustryPage } from './frontend/view_industry.js';
import {
  buildStockListTableHtml,
  openCalcModal,
  openKpiModal,
  renderNewsPage,
  renderRevisionPage,
} from './frontend/view_rev_news.js';

const REFRESH_TIMEOUT_S = 300;
const STOCK_CODE_RE = /^\d{6}$/;

function injectStyle() {
  if (typeof document === 'undefined' || document.getElementById(STYLE_ID_CSS)) return;
  const s = document.createElement('style');
  s.id = STYLE_ID_CSS;
  s.textContent = VALUATION_CSS;
  document.head.append(s);
}

function fitToStage(root, stage) {
  if (!stage) return;
  const cs = getComputedStyle(stage);
  const pt = parseFloat(cs.paddingTop) || 0;
  const pb = parseFloat(cs.paddingBottom) || 0;
  root.style.margin = '0';
  root.style.height = Math.max(360, stage.clientHeight - pt - pb) + 'px';
}

function notify(text) {
  try {
    document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text } }));
  } catch (err) { /* ignore */ }
}

let activeCleanup = null;

export default {
  cards: [{
    id: 'valuation.main',
    title: '估值',
    slot: 'main',
    order: 75,

    async mount(el, ctx) {
      injectStyle();

      const root = document.createElement('div');
      root.className = 'val-root';

      // 顶部工具条（标题 + 新鲜度胶囊 + 四页切换 + 刷新/重载）
      const bar = document.createElement('div');
      bar.className = 'val-bar card pv-card';

      const barLeft = document.createElement('div');
      barLeft.className = 'val-bar-left';

      const title = document.createElement('span');
      title.className = 'val-title';
      title.textContent = '估值雷达';

      const stamp = document.createElement('span');
      stamp.className = 'val-fresh-pill';
      stamp.dataset.fresh = 'loading';
      const stampDot = document.createElement('span');
      stampDot.className = 'val-dot';
      stampDot.setAttribute('aria-hidden', 'true');
      const stampBadge = document.createElement('b');
      stampBadge.textContent = '产物状态';
      const stampText = document.createElement('span');
      stampText.textContent = ' · 读取中…';
      stamp.append(stampDot, stampBadge, stampText);

      const tabsNav = document.createElement('div');
      tabsNav.className = 'val-tabs';
      tabsNav.setAttribute('role', 'tablist');

      barLeft.append(title, stamp, tabsNav);

      const barRight = document.createElement('div');
      barRight.className = 'val-bar-right';

      const refreshBtn = document.createElement('button');
      refreshBtn.type = 'button';
      refreshBtn.className = 'val-btn val-refresh is-primary';
      refreshBtn.textContent = '刷新数据';
      refreshBtn.title = '调用 ELTDX 重新生成最新估值数据（约 30~50 秒）';

      const reloadBtn = document.createElement('button');
      reloadBtn.type = 'button';
      reloadBtn.className = 'val-btn';
      reloadBtn.textContent = '重新载入';
      reloadBtn.title = '重新读取最新估值快照';

      barRight.append(refreshBtn, reloadBtn);
      bar.append(barLeft, barRight);

      // 主舞台容器（保持 .val-frame-box 与 .val-loading 兼容延迟遮蔽契约）
      const box = document.createElement('div');
      box.className = 'val-frame-box card pv-card';

      const stageBody = document.createElement('div');
      stageBody.className = 'val-stage';

      const marketBar = document.createElement('div');
      marketBar.className = 'val-market-bar';
      marketBar.hidden = true;

      const viewHost = document.createElement('div');
      viewHost.className = 'val-view-host';
      viewHost.style.display = 'flex';
      viewHost.style.flexDirection = 'column';
      viewHost.style.gap = '10px';

      stageBody.append(marketBar, viewHost);

      const veil = document.createElement('div');
      veil.className = 'val-loading is-gone';
      const spin = document.createElement('i');
      spin.className = 'val-spin';
      spin.setAttribute('aria-hidden', 'true');
      const veilLabel = document.createElement('span');
      veilLabel.textContent = '正在加载估值雷达数据…';
      veil.append(spin, veilLabel);

      box.append(stageBody, veil);

      // 共用悬浮提示与明细弹窗
      const tipEl = document.createElement('div');
      tipEl.className = 'val-tip';
      const modalMask = document.createElement('div');
      modalMask.className = 'val-modal-mask';
      modalMask.innerHTML = (
        '<div class="val-modal" role="dialog" aria-modal="true">' +
          '<div class="val-modal-hd"><div><div class="val-title" data-m="title"></div><div class="val-tone-dim" style="font-size:0.7rem" data-m="sub"></div></div>' +
          '<button type="button" class="val-btn" data-m="close">关闭 ✕</button></div>' +
          '<div class="val-modal-body" data-m="body"></div>' +
          '<div class="val-modal-ft" data-m="foot"></div>' +
        '</div>'
      );

      root.append(bar, box, tipEl, modalMask);
      el.append(root);

      const state = {
        tab: 'pool',
        search: '',
        quickFilter: 'all',
        indFilter: null,
        sortKey: 'peg',
        sortAsc: true,
        selectedCodes: [],
        scColorMode: 'peg',
        scLogAxis: false,
        scCollapsed: false,
        pinned: {},
        corrMinN: 3,
        corrSort: 'med',
        evCat: 'all',
        evCode: '',
        evSearch: '',
      };

      let currentMeta = null;
      let currentData = null;
      let currentDerived = null;

      const tipApi = {
        show(x, y, html) {
          tipEl.innerHTML = html;
          tipEl.style.display = 'block';
          const rect = tipEl.getBoundingClientRect();
          let px = x + 14;
          let py = y + 14;
          if (px + rect.width > window.innerWidth - 8) px = x - rect.width - 12;
          if (py + rect.height > window.innerHeight - 8) py = y - rect.height - 12;
          tipEl.style.transform = `translate3d(${Math.max(6, Math.round(px))}px,${Math.max(6, Math.round(py))}px,0)`;
        },
        hide() { tipEl.style.display = 'none'; },
      };

      const modalApi = {
        open(mTitle, mSub, html, foot) {
          modalMask.querySelector('[data-m="title"]').textContent = mTitle || '';
          modalMask.querySelector('[data-m="sub"]').textContent = mSub || '';
          modalMask.querySelector('[data-m="body"]').innerHTML = html || '';
          modalMask.querySelector('[data-m="foot"]').textContent = foot || 'ELTDX 与本地权威源只读统计 · 仅作估值研究，不构成投资建议';
          modalMask.classList.add('show');
        },
        close() { modalMask.classList.remove('show'); },
      };

      modalMask.addEventListener('click', (ev) => {
        if (ev.target === modalMask || (ev.target && ev.target.closest && ev.target.closest('[data-m="close"]'))) {
          modalApi.close();
        }
      });

      function setFreshPill(st, badge, detail, tipText) {
        stamp.dataset.fresh = st;
        stamp.title = tipText || '';
        stampBadge.textContent = badge;
        stampText.textContent = detail ? ' · ' + detail : '';
      }

      function renderTabs() {
        tabsNav.innerHTML = TABS.map((t) => (
          `<button type="button" role="tab" aria-selected="${state.tab === t.id}" class="val-tab${state.tab === t.id ? ' on' : ''}" data-val-tab="${t.id}">${t.label}</button>`
        )).join('');
      }

      function renderMarketBar() {
        if (!currentData) { marketBar.hidden = true; return; }
        marketBar.hidden = false;
        const mText = buildMarketLineText(currentData.market);
        const indChip = state.indFilter
          ? `<button type="button" class="val-ind-pill" data-clear-ind="1">行业过滤：${esc(state.indFilter)} ✕</button>`
          : '';
        marketBar.innerHTML = `<span><b>市场背景</b> · ${esc(mText)}</span>${indChip}`;
      }

      function renderActiveView() {
        tipApi.hide();
        renderTabs();
        renderMarketBar();
        if (!currentData) return;
        currentDerived = computeDerived(currentData, state.indFilter);

        const viewCtx = {
          data: currentData,
          derived: currentDerived,
          state,
          tipApi,
          onStateChange: () => renderActiveView(),
          onOpenKpi: (id) => openKpiModal(modalApi, id, currentDerived, currentData),
          onOpenCalc: (code) => {
            const hit = (currentData.pool || []).find((x) => x.code === code);
            if (hit) openCalcModal(modalApi, hit, currentData);
          },
          onOpenStockList: (t, sub, list, foot) => {
            modalApi.open(t, sub, buildStockListTableHtml(list), foot);
          },
        };

        // 重建容器前保留搜索框焦点与光标位置，避免输入时失焦
        const actEl = document.activeElement;
        let savedFocus = null;
        if (actEl && viewHostRef.contains(actEl) && (actEl.id === 'valSearchInput' || actEl.id === 'valEvSearch')) {
          savedFocus = {
            id: actEl.id,
            start: typeof actEl.selectionStart === 'number' ? actEl.selectionStart : null,
            end: typeof actEl.selectionEnd === 'number' ? actEl.selectionEnd : null,
          };
        }

        // 重建容器以清除旧视图的事件监听，防止重复绑定
        const nextHost = document.createElement('div');
        nextHost.className = 'val-view-host';
        nextHost.dataset.activeTab = state.tab;
        nextHost.style.display = 'flex';
        nextHost.style.flexDirection = 'column';
        nextHost.style.gap = '10px';
        viewHostRef.replaceWith(nextHost);
        viewHostRef = nextHost;

        if (state.tab === 'pool') renderPoolPage(nextHost, viewCtx);
        else if (state.tab === 'industry') renderIndustryPage(nextHost, viewCtx);
        else if (state.tab === 'revision') renderRevisionPage(nextHost, viewCtx);
        else if (state.tab === 'news') renderNewsPage(nextHost, viewCtx);

        if (savedFocus) {
          const nextInput = nextHost.querySelector('#' + savedFocus.id);
          if (nextInput && typeof nextInput.focus === 'function') {
            nextInput.focus({ preventScroll: true });
            if (savedFocus.start != null && typeof nextInput.setSelectionRange === 'function') {
              try { nextInput.setSelectionRange(savedFocus.start, savedFocus.end ?? savedFocus.start); } catch (err) { /* ignore */ }
            }
          }
        }
      }

      let viewHostRef = viewHost;
      renderTabs();

      tabsNav.addEventListener('click', (ev) => {
        const btn = ev.target && ev.target.closest ? ev.target.closest('[data-val-tab]') : null;
        if (!btn) return;
        const nextTab = btn.getAttribute('data-val-tab');
        if (nextTab && nextTab !== state.tab) {
          state.tab = nextTab;
          stageBody.scrollTop = 0;
          renderActiveView();
        }
      });

      marketBar.addEventListener('click', (ev) => {
        if (ev.target && ev.target.closest && ev.target.closest('[data-clear-ind]')) {
          state.indFilter = null;
          renderActiveView();
        }
      });

      // 全局委托：点击股票开 K 线（附带当前筛选列表）& 点击行业跳板块卡（Shift 过滤本页）
      root.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        const kBtn = t.closest('[data-open-kline]');
        if (kBtn) {
          const code = String(kBtn.getAttribute('data-open-kline') || '').trim();
          if (!STOCK_CODE_RE.test(code)) return;
          const name = String(kBtn.getAttribute('data-open-name') || '').trim().slice(0, 24);
          const list = collectFrameStockList(root, code);
          ev.stopPropagation();
          document.dispatchEvent(new CustomEvent('panel:open-kline', {
            detail: list ? { code, name, list } : { code, name },
            bubbles: true,
            cancelable: true,
          }));
          return;
        }
        const iBtn = t.closest('[data-open-industry]');
        if (iBtn) {
          const ind = String(iBtn.getAttribute('data-open-industry') || '').trim();
          if (!ind) return;
          if (ev.shiftKey || ev.ctrlKey || ev.metaKey) {
            state.indFilter = state.indFilter === ind ? null : ind;
            renderActiveView();
            notify(state.indFilter ? `已按行业过滤：${state.indFilter}` : '已清除行业过滤');
            return;
          }
          const detail = buildIndustryOpenDetail({ name: ind });
          if (detail) {
            document.dispatchEvent(new CustomEvent('panel:open-card', {
              detail, bubbles: true, cancelable: true,
            }));
          }
        }
      });

      // 右键捕获：为原生 shell_ctxmenu.js 挂载当前可见筛选列表
      root.addEventListener('contextmenu', (ev) => {
        const node = ev.target && ev.target.closest ? ev.target.closest('[data-ctx="stock"][data-code]') : null;
        if (!node) return;
        const code = String(node.getAttribute('data-code') || '').trim();
        const list = collectFrameStockList(root, code);
        if (list) node._klineList = list;
      }, true);

      function showMissingMessage(text) {
        currentData = null;
        marketBar.hidden = true;
        viewHostRef.innerHTML = `<div class="val-msg">${esc(text)}</div>`;
      }

      async function loadData() {
        const veilTimer = setTimeout(() => { veil.classList.remove('is-gone'); }, 260);
        try {
          const [meta, resp] = await Promise.all([
            ctx.api.get('/meta').catch((err) => ({ _err: err })),
            ctx.api.get('/data').catch((err) => ({ _err: err })),
          ]);
          if (meta && meta._err) {
            setFreshPill('error', '读取失败', meta._err.message || String(meta._err), '');
            showMissingMessage('读取产物元信息失败：' + (meta._err.message || meta._err));
            return;
          }
          currentMeta = meta;
          const st = describeArtifactStatus(meta);
          setFreshPill(st.state, st.badge, st.detail, st.title);

          if (!meta || !meta.available || !resp || resp._err || !resp.data) {
            const hint = (meta && meta.reason) || '请点击右上角「刷新数据」生成估值快照';
            showMissingMessage(`尚未生成估值雷达快照。\n${hint}`);
            return;
          }
          currentData = resp.data;
          renderActiveView();
        } finally {
          clearTimeout(veilTimer);
          veil.classList.add('is-gone');
        }
      }

      reloadBtn.addEventListener('click', async () => {
        reloadBtn.disabled = true;
        reloadBtn.textContent = '载入中…';
        try {
          await loadData();
          notify('✓ 估值雷达已重新载入');
        } finally {
          reloadBtn.disabled = false;
          reloadBtn.textContent = '重新载入';
        }
      });

      let pollTimer = null;
      let baseMtime = 0;
      let startedAt = 0;
      function stopPoll() {
        if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      }
      function setRefreshState(st, txt) {
        refreshBtn.dataset.state = st;
        refreshBtn.textContent = txt;
        refreshBtn.disabled = st === 'running';
      }
      async function pollRefresh() {
        const elapsed = Math.round((Date.now() - startedAt) / 1000);
        let meta = null;
        try { meta = await ctx.api.get('/meta'); } catch (err) { return; }
        if (meta && meta.available && meta.mtime && meta.mtime !== baseMtime) {
          stopPoll();
          setRefreshState('idle', '刷新数据');
          await loadData();
          notify('✓ 最新 ELTDX 估值数据已就绪');
          return;
        }
        if (elapsed > REFRESH_TIMEOUT_S) {
          stopPoll();
          setRefreshState('failed', '刷新超时');
          setFreshPill('error', '刷新超时', `超过 ${REFRESH_TIMEOUT_S}s 未出新产物`, '');
          return;
        }
        setRefreshState('running', `生成中 ${elapsed}s`);
      }

      refreshBtn.addEventListener('click', async () => {
        if (refreshBtn.disabled) return;
        const scriptKey = (currentMeta && currentMeta.refresh_script) || 'valuation_refresh';
        baseMtime = (currentMeta && currentMeta.mtime) || 0;
        startedAt = Date.now();
        setRefreshState('running', '生成中…');
        let r = null;
        try {
          r = await ctx.api.post('/api/shell/run-script', { name: scriptKey });
        } catch (err) {
          setRefreshState('failed', '刷新失败');
          setFreshPill('error', '刷新失败', err && err.message ? err.message : String(err), '');
          return;
        }
        if (!r || !r.ok) {
          if (r && r.reason === 'busy') {
            stopPoll();
            pollTimer = setInterval(pollRefresh, 3000);
            return;
          }
          setRefreshState('failed', '刷新失败');
          setFreshPill('error', '刷新未启动', (r && r.detail) || '请求失败', '');
          return;
        }
        stopPoll();
        pollTimer = setInterval(pollRefresh, 3000);
      });

      const onKeyDown = (ev) => {
        if (el.hidden) return;
        if (ev.key === 'Escape') modalApi.close();
      };
      document.addEventListener('keydown', onKeyDown);

      const redrawCharts = () => {
        if (!currentDerived) return;
        if (state.tab === 'pool' && !state.scCollapsed) {
          renderScatterSvg(viewHostRef.querySelector('#valScatterBox'), currentDerived, state, tipApi);
        } else if (state.tab === 'industry') {
          drawCrossCharts(viewHostRef, currentDerived, tipApi);
        }
      };

      const stage = el.parentElement;
      fitToStage(root, stage);
      let resizeTimer = null;
      let ro = null;
      if (stage && typeof ResizeObserver === 'function') {
        ro = new ResizeObserver(() => {
          fitToStage(root, stage);
          clearTimeout(resizeTimer);
          resizeTimer = setTimeout(redrawCharts, 160);
        });
        ro.observe(stage);
      }

      const onThemeChange = () => redrawCharts();
      document.addEventListener('panel:theme-change', onThemeChange);

      await loadData();

      activeCleanup = () => {
        stopPoll();
        clearTimeout(resizeTimer);
        document.removeEventListener('keydown', onKeyDown);
        document.removeEventListener('panel:theme-change', onThemeChange);
        if (ro) { ro.disconnect(); ro = null; }
        tipApi.hide();
        modalApi.close();
      };
    },

    async unmount() {
      const fn = activeCleanup;
      activeCleanup = null;
      if (typeof fn === 'function') fn();
    },
  }],
};
