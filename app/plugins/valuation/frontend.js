// 估值卡 · 原生四页前端（总览与成长池 / 行业与交叉透视 / 预期修正 / 事件资讯）
import { STYLE_ID_CSS, VALUATION_CSS } from './frontend/css.js';
import {
  TABS, buildIndustryOpenDetail, buildMarketLineText,
  collectFrameStockList, computeDerived, describeArtifactStatus, esc,
} from './frontend/helpers.js';
import { renderPoolPage, renderScatterSvg } from './frontend/view_pool.js';
import { drawCrossCharts, renderIndustryPage } from './frontend/view_industry.js';
import {
  buildStockListTableHtml, openCalcModal, openKpiModal,
  renderNewsPage, renderRevisionPage,
} from './frontend/view_rev_news.js';

const REFRESH_TIMEOUT_S = 300;
const STOCK_CODE_RE = /^\d{6}$/;
const TAB_RENDERERS = { pool: renderPoolPage, industry: renderIndustryPage, revision: renderRevisionPage, news: renderNewsPage };

const SHELL_HTML =
  '<div class="val-bar card pv-card"><div class="val-bar-left">' +
    '<span class="val-title">估值雷达</span>' +
    '<span class="val-fresh-pill" data-fresh="loading"><span class="val-dot" aria-hidden="true"></span><b>产物状态</b><span> · 读取中…</span></span>' +
    '<div class="val-tabs" role="tablist"></div></div><div class="val-bar-right">' +
    '<button type="button" class="val-btn val-refresh is-primary" title="调用 ELTDX 重新生成最新估值数据（约 30~50 秒）">刷新数据</button>' +
    '<button type="button" class="val-btn val-reload" title="重新读取最新估值快照">重新载入</button></div></div>' +
  '<div class="val-frame-box card pv-card">' +
    '<div class="val-stage"><div class="val-market-bar" hidden></div><div class="val-view-host"></div></div>' +
    '<div class="val-loading is-gone"><i class="val-spin" aria-hidden="true"></i><span>正在加载估值雷达数据…</span></div></div>' +
  '<div class="val-tip"></div>' +
  '<div class="val-modal-mask"><div class="val-modal" role="dialog" aria-modal="true">' +
    '<div class="val-modal-hd"><div><div class="val-title" data-m="title"></div><div class="val-tone-dim" style="font-size:0.7rem" data-m="sub"></div></div>' +
    '<button type="button" class="val-btn" data-m="close">关闭 ✕</button></div>' +
    '<div class="val-modal-body" data-m="body"></div><div class="val-modal-ft" data-m="foot"></div></div></div>';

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
  root.style.margin = '0';
  root.style.height = Math.max(360, stage.clientHeight - (parseFloat(cs.paddingTop) || 0) - (parseFloat(cs.paddingBottom) || 0)) + 'px';
}

const dispatch = (name, detail, extra = {}) => {
  try { document.dispatchEvent(new CustomEvent(name, { detail, ...extra })); } catch {}
};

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
      root.innerHTML = SHELL_HTML;
      el.append(root);

      const $ = (s) => root.querySelector(s);
      const stamp = $('.val-fresh-pill');
      const [stampBadge, stampText] = [stamp.querySelector('b'), stamp.querySelector('b + span')];
      const [tabsNav, refreshBtn, reloadBtn, stageBody, marketBar, veil, tipEl, modalMask] = [
        '.val-tabs', '.val-refresh', '.val-reload', '.val-frame-box .val-stage',
        '.val-market-bar', '.val-loading', '.val-tip', '.val-modal-mask',
      ].map($);
      let viewHostRef = $('.val-view-host');
      let currentMeta = null, currentData = null, currentDerived = null;
      const state = {
        tab: 'pool', search: '', quickFilter: 'all', indFilter: null,
        sortKey: 'peg', sortAsc: true, selectedCodes: [],
        scColorMode: 'peg', scLogAxis: false, scCollapsed: false, pinned: {},
        corrMinN: 3, corrSort: 'med', evCat: 'all', evCode: '', evSearch: '',
      };

      const tipApi = {
        show(x, y, html) {
          tipEl.innerHTML = html;
          tipEl.style.display = 'block';
          const r = tipEl.getBoundingClientRect();
          const px = x + 14 + r.width > window.innerWidth - 8 ? x - r.width - 12 : x + 14;
          const py = y + 14 + r.height > window.innerHeight - 8 ? y - r.height - 12 : y + 14;
          tipEl.style.transform = `translate3d(${Math.max(6, Math.round(px))}px,${Math.max(6, Math.round(py))}px,0)`;
        },
        hide() { tipEl.style.display = 'none'; },
      };

      const modalApi = {
        open(t, sub, html, foot) {
          const set = (k, v, isH) => { modalMask.querySelector(`[data-m="${k}"]`)[isH ? 'innerHTML' : 'textContent'] = v; };
          set('title', t || ''); set('sub', sub || ''); set('body', html || '', 1);
          set('foot', foot || 'ELTDX 与本地权威源只读统计 · 仅作估值研究，不构成投资建议');
          modalMask.classList.add('show');
        },
        close() { modalMask.classList.remove('show'); },
      };
      modalMask.addEventListener('click', (ev) => {
        if (ev.target === modalMask || ev.target?.closest?.('[data-m="close"]')) modalApi.close();
      });

      const setFreshPill = (st, badge, detail, tipText) => {
        stamp.dataset.fresh = st; stamp.title = tipText || '';
        stampBadge.textContent = badge; stampText.textContent = detail ? ' · ' + detail : '';
      };

      const renderTabs = () => {
        tabsNav.innerHTML = TABS.map((t) =>
          `<button type="button" role="tab" aria-selected="${state.tab === t.id}" class="val-tab${state.tab === t.id ? ' on' : ''}" data-val-tab="${t.id}">${t.label}</button>`
        ).join('');
      };

      function renderActiveView() {
        tipApi.hide(); renderTabs();
        marketBar.hidden = !currentData;
        if (!currentData) return;
        const indChip = state.indFilter ? `<button type="button" class="val-ind-pill" data-clear-ind="1">行业过滤：${esc(state.indFilter)} ✕</button>` : '';
        marketBar.innerHTML = `<span><b>市场背景</b> · ${esc(buildMarketLineText(currentData.market))}</span>${indChip}`;
        currentDerived = computeDerived(currentData, state.indFilter);

        const act = document.activeElement;
        const focus = act && viewHostRef.contains(act) && (act.id === 'valSearchInput' || act.id === 'valEvSearch')
          ? [act.id, act.selectionStart, act.selectionEnd] : null;

        const nextHost = document.createElement('div');
        nextHost.className = 'val-view-host';
        nextHost.dataset.activeTab = state.tab;
        viewHostRef.replaceWith(nextHost);
        viewHostRef = nextHost;

        TAB_RENDERERS[state.tab]?.(nextHost, {
          data: currentData, derived: currentDerived, state, tipApi, onStateChange: renderActiveView,
          onOpenKpi: (id) => openKpiModal(modalApi, id, currentDerived, currentData),
          onOpenCalc: (code) => openCalcModal(modalApi, (currentData.pool || []).find((x) => x.code === code), currentData),
          onOpenStockList: (t, sub, list, foot) => modalApi.open(t, sub, buildStockListTableHtml(list), foot),
        });

        if (focus) {
          const inp = nextHost.querySelector('#' + focus[0]);
          inp?.focus?.({ preventScroll: true });
          if (typeof focus[1] === 'number') try { inp?.setSelectionRange?.(focus[1], focus[2] ?? focus[1]); } catch {}
        }
      }

      renderTabs();
      tabsNav.addEventListener('click', (ev) => {
        const nextTab = ev.target?.closest?.('[data-val-tab]')?.getAttribute('data-val-tab');
        if (nextTab && nextTab !== state.tab) { state.tab = nextTab; stageBody.scrollTop = 0; renderActiveView(); }
      });
      marketBar.addEventListener('click', (ev) => {
        if (ev.target?.closest?.('[data-clear-ind]')) { state.indFilter = null; renderActiveView(); }
      });
      root.addEventListener('click', (ev) => {
        const kBtn = ev.target?.closest?.('[data-open-kline]');
        if (kBtn) {
          const code = String(kBtn.getAttribute('data-open-kline') || '').trim();
          if (!STOCK_CODE_RE.test(code)) return;
          const name = String(kBtn.getAttribute('data-open-name') || '').trim().slice(0, 24);
          const list = collectFrameStockList(root, code);
          ev.stopPropagation();
          return dispatch('panel:open-kline', list ? { code, name, list } : { code, name }, { bubbles: true, cancelable: true });
        }
        const ind = String(ev.target?.closest?.('[data-open-industry]')?.getAttribute('data-open-industry') || '').trim();
        if (!ind) return;
        if (ev.shiftKey || ev.ctrlKey || ev.metaKey) {
          state.indFilter = state.indFilter === ind ? null : ind;
          renderActiveView();
          return dispatch('panel:toast', { text: state.indFilter ? `已按行业过滤：${state.indFilter}` : '已清除行业过滤' });
        }
        const detail = buildIndustryOpenDetail({ name: ind });
        if (detail) dispatch('panel:open-card', detail, { bubbles: true, cancelable: true });
      });
      root.addEventListener('contextmenu', (ev) => {
        const node = ev.target?.closest?.('[data-ctx="stock"][data-code]');
        const list = node && collectFrameStockList(root, String(node.getAttribute('data-code') || '').trim());
        if (list) node._klineList = list;
      }, true);

      const showMissing = (text) => {
        currentData = null;
        marketBar.hidden = true;
        viewHostRef.innerHTML = `<div class="val-msg">${esc(text)}</div>`;
      };

      async function loadData() {
        const veilTimer = setTimeout(() => veil.classList.remove('is-gone'), 260);
        try {
          const [meta, resp] = await Promise.all([
            ctx.api.get('/meta').catch((err) => ({ _err: err })),
            ctx.api.get('/data').catch((err) => ({ _err: err })),
          ]);
          if (meta?._err) {
            setFreshPill('error', '读取失败', meta._err.message || String(meta._err), '');
            return showMissing('读取产物元信息失败：' + (meta._err.message || meta._err));
          }
          currentMeta = meta;
          const st = describeArtifactStatus(meta);
          setFreshPill(st.state, st.badge, st.detail, st.title);
          if (!meta?.available || !resp || resp._err || !resp.data) {
            return showMissing(`尚未生成估值雷达快照。\n${meta?.reason || '请点击右上角「刷新数据」生成估值快照'}`);
          }
          currentData = resp.data;
          renderActiveView();
        } finally {
          clearTimeout(veilTimer);
          veil.classList.add('is-gone');
        }
      }

      reloadBtn.addEventListener('click', async () => {
        reloadBtn.disabled = true; reloadBtn.textContent = '载入中…';
        try { await loadData(); dispatch('panel:toast', { text: '✓ 估值雷达已重新载入' }); }
        finally { reloadBtn.disabled = false; reloadBtn.textContent = '重新载入'; }
      });

      let pollTimer = null, baseMtime = 0, startedAt = 0;
      const stopPoll = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };
      const setRefresh = (st, txt) => { refreshBtn.dataset.state = st; refreshBtn.textContent = txt; refreshBtn.disabled = st === 'running'; };
      const failRefresh = (btnTxt, badge, detail) => { stopPoll(); setRefresh('failed', btnTxt); setFreshPill('error', badge, detail, ''); };

      async function pollRefresh() {
        const elapsed = Math.round((Date.now() - startedAt) / 1000);
        let meta = null;
        try { meta = await ctx.api.get('/meta'); } catch { return; }
        if (meta?.available && meta.mtime && meta.mtime !== baseMtime) {
          stopPoll(); setRefresh('idle', '刷新数据');
          await loadData();
          return dispatch('panel:toast', { text: '✓ 最新 ELTDX 估值数据已就绪' });
        }
        if (elapsed > REFRESH_TIMEOUT_S) return failRefresh('刷新超时', '刷新超时', `超过 ${REFRESH_TIMEOUT_S}s 未出新产物`);
        setRefresh('running', `生成中 ${elapsed}s`);
      }

      refreshBtn.addEventListener('click', async () => {
        if (refreshBtn.disabled) return;
        baseMtime = currentMeta?.mtime || 0;
        startedAt = Date.now();
        setRefresh('running', '生成中…');
        let r = null;
        try { r = await ctx.api.post('/api/shell/run-script', { name: currentMeta?.refresh_script || 'valuation_refresh' }); }
        catch (err) { return failRefresh('刷新失败', '刷新失败', err?.message || String(err)); }
        if (!r?.ok && r?.reason !== 'busy') return failRefresh('刷新失败', '刷新未启动', r?.detail || '请求失败');
        stopPoll();
        pollTimer = setInterval(pollRefresh, 3000);
      });

      const onKeyDown = (ev) => { if (!el.hidden && ev.key === 'Escape') modalApi.close(); };
      const redrawCharts = () => {
        if (!currentDerived) return;
        if (state.tab === 'pool' && !state.scCollapsed) renderScatterSvg(viewHostRef.querySelector('#valScatterBox'), currentDerived, state, tipApi);
        else if (state.tab === 'industry') drawCrossCharts(viewHostRef, currentDerived, tipApi);
      };

      const stage = el.parentElement;
      fitToStage(root, stage);
      let resizeTimer = null;
      const ro = stage && typeof ResizeObserver === 'function'
        ? new ResizeObserver(() => { fitToStage(root, stage); clearTimeout(resizeTimer); resizeTimer = setTimeout(redrawCharts, 160); })
        : null;
      ro?.observe(stage);

      document.addEventListener('keydown', onKeyDown);
      document.addEventListener('panel:theme-change', redrawCharts);
      await loadData();

      activeCleanup = () => {
        stopPoll(); clearTimeout(resizeTimer);
        document.removeEventListener('keydown', onKeyDown);
        document.removeEventListener('panel:theme-change', redrawCharts);
        ro?.disconnect(); tipApi.hide(); modalApi.close();
      };
    },

    async unmount() {
      const fn = activeCleanup;
      activeCleanup = null;
      fn?.();
    },
  }],
};
