// ============================================================================
// 事件卡 · v0.2.0（双模工作台：今日快讯 + 事件时间轴）
// ----------------------------------------------------------------------------
// Tab 1（默认）：「今日快讯」—— 只读复用 GET /api/p/news/meta 与 GET /api/p/news/list，
//               实时垂直时间轨 + 视图芯片 + 关键词检索 + 自动刷新 + 关联个股直达 K 线。
// Tab 2：「事件时间轴」—— 只读消费 GET /api/p/event/data（event_ledger），
//               状态筛选 + 安静事件(>90天)沉底折叠 + 月精度「约 N 天」标识 + 关联标的跳 K 线。
//
// 契约（docs/CONTRACT.md §5 & PANEL_V2_REDESIGN_MASTER_PLAN.md §⑥）：
//   1. 原生 ES module，import 期零 DOM 副作用，单文件 <= 600 行。
//   2. 数据只走 ctx.api.get（不裸 fetch、不重算新闻打标或台账指标）。
//   3. 100% 使用 themes.css / shell.css 语义 token，零裸 #hex / rgb / rgba。
//   4. 接入 .pv-card / .card 兼容 shell_fx.js，unmount 清理定时器与状态。
// ============================================================================

import { ensureEventCss } from './frontend/css.js';
import {
  buildNewsItemPath, buildNewsListPath, buildNewsMetaPath, esc, filterTimelineEvents,
  formatClockTime, hasAutoIngested, ingestResultText, markAutoIngested, num, readLs, writeLs,
} from './frontend/helpers.js';
import {
  AUTO_REFRESH_MS, NEWS_PAGE_SIZE, NEWS_VIEWS,
  newsChipsHtml, newsFeedHtml, newsModalHtml, newsTopBarHtml, syncNewsKlineLists,
} from './frontend/news_view.js';
import { createBannerSettingsController, newsBannerPopoverHtml, readBannerSnapshot } from './frontend/banner_view.js';
import { createScheduleController, heroHtml, schedulePopoverHtml } from './frontend/schedule_view.js';
import { syncTimelineKlineLists, timelineChipsHtml, timelineViewHtml } from './frontend/timeline_view.js';

const LS_NEWS_VIEW = 'event_news_view_v1';
const LS_AUTO_REFRESH = 'event_news_auto_v1';
const LS_HIDE_NOISE = 'event_news_hide_noise_v1';
const SS_AUTO_INGEST = 'event_news_auto_ingest_v1';
const AUTO_INGEST_LAG_MIN = 75;

export default {
  cards: [{
    id: 'event.main',
    title: '事件',
    slot: 'main',
    order: 17,
    refreshEvery: AUTO_REFRESH_MS,
    refreshOffHours: true,

    async mount(el, ctx) {
      ensureEventCss();
      const savedView = readLs(LS_NEWS_VIEW, 'major');
      const initView = NEWS_VIEWS.some((v) => v.id === savedView) ? savedView : 'major';
      const initAuto = readLs(LS_AUTO_REFRESH, '1') !== '0';
      const initHideNoise = readLs(LS_HIDE_NOISE, '0') === '1';
      const args = (ctx && ctx.card && ctx.card.args) || {};
      const initTab = args.tab === 'timeline' ? 'timeline' : 'news';

      const S = {
        alive: true, tab: initTab, html: Object.create(null),
        news: {
          view: initView, date: '', q: '', hideNoise: initHideNoise,
          meta: null, rows: [], total: null, modalRow: null, modalMembers: null,
          autoRefresh: initAuto, lastSync: '', loading: false,
          ingesting: false, ingestMsg: '', ingestWarn: false, error: null, reqSeq: 0, qTimer: null,
        },
        tl: {
          status: '全部', q: '', data: null, selId: args.eventId ? String(args.eventId).trim() : null,
          openNodeIdx: null, quietExpanded: false, loading: false, error: null, reqSeq: 0,
        },
        sched: { data: null, open: false, saving: false, draft: null, error: '' },
        banner: Object.assign(readBannerSnapshot(), { open: Boolean(args.openBannerPop) }),
      };
      this._ev = S;

      el.textContent = '';
      const root = document.createElement('div');
      root.className = 'ev-wb';
      root.innerHTML = ''
        + '<div class="ev-hero-wrap">'
        + '  <header class="ev-hero pv-card card" data-k="hero"></header>'
        + '  <div data-k="sched-pop"></div>'
        + '</div>'
        + '<section class="ev-pane" data-pane="news"' + (initTab === 'news' ? '' : ' hidden') + '>'
        + '  <div class="ev-bar-wrap"><div class="ev-bar pv-card card">'
        + '    <div class="ev-bar-row">'
        + '      <div class="ev-bar-grow" data-k="news-top"></div>'
        + '      <div class="ev-search">'
        + '        <input type="search" data-k="news-q" placeholder="关键词 / 股票 / 代码" autocomplete="off" />'
        + '        <button type="button" class="ev-search-clr" data-news-act="clear-q" title="清空">×</button>'
        + '      </div>'
        + '    </div>'
        + '    <div class="ev-bar-row ev-chips" data-k="news-chips"></div>'
        + '  </div><div data-k="banner-pop"></div></div>'
        + '  <div data-k="news-feed"></div>'
        + '</section>'
        + '<section class="ev-pane" data-pane="timeline"' + (initTab === 'timeline' ? '' : ' hidden') + '>'
        + '  <div class="ev-bar pv-card card">'
        + '    <div class="ev-bar-row">'
        + '      <div class="ev-chips ev-bar-grow" data-k="tl-chips"></div>'
        + '      <div class="ev-search">'
        + '        <input type="search" data-k="tl-q" placeholder="事件 / 主题 / 标的 / 节点" autocomplete="off" />'
        + '        <button type="button" class="ev-search-clr" data-tl-act="clear-q" title="清空">×</button>'
        + '      </div>'
        + '    </div>'
        + '  </div>'
        + '  <div data-k="tl-body"></div>'
        + '</section>'
        + '<div data-k="news-modal"></div>';
      el.append(root);

      const q = (sel) => root.querySelector(sel);
      const $hero = q('[data-k="hero"]');
      const $schedPop = q('[data-k="sched-pop"]');
      const $newsPane = q('[data-pane="news"]');
      const $tlPane = q('[data-pane="timeline"]');
      const $newsTop = q('[data-k="news-top"]'), $bannerPop = q('[data-k="banner-pop"]');
      const $newsChips = q('[data-k="news-chips"]');
      const $newsFeed = q('[data-k="news-feed"]');
      const $newsModal = q('[data-k="news-modal"]');
      const $newsQ = q('[data-k="news-q"]');
      const $tlChips = q('[data-k="tl-chips"]');
      const $tlBody = q('[data-k="tl-body"]');
      const $tlQ = q('[data-k="tl-q"]');

      const setHtml = (node, html, key) => {
        if (!node || S.html[key] === html) return false;
        S.html[key] = html;
        node.innerHTML = html;
        return true;
      };

      const emitToast = (text) => {
        if (!text || typeof CustomEvent !== 'function' || typeof document === 'undefined') return;
        document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text } }));
      };

      const renderHero = () => { setHtml($hero, heroHtml(S), 'hero'); };
      const renderSchedPop = () => { setHtml($schedPop, schedulePopoverHtml(S.sched), 'sched-pop'); };
      const renderBannerPop = () => { setHtml($bannerPop, newsBannerPopoverHtml(S.banner), 'banner-pop'); };
      const renderNewsTop = () => { setHtml($newsTop, newsTopBarHtml(S.news, S.banner), 'news-top'); };

      const renderModal = () => {
        if (setHtml($newsModal, newsModalHtml(S.news.modalRow, S.news.modalMembers), 'news-modal')) {
          syncNewsKlineLists($newsModal);
        }
      };

      const renderNews = () => {
        renderHero();
        renderNewsTop();
        renderBannerPop();
        setHtml($newsChips, newsChipsHtml(S.news), 'news-chips');
        if (setHtml($newsFeed, newsFeedHtml(S.news), 'news-feed')) {
          syncNewsKlineLists($newsFeed);
        }
        renderModal();
      };

      const syncTimelineOpen = () => {
        const nodes = $tlBody.querySelectorAll('[data-tl-node]');
        const details = $tlBody.querySelectorAll('.ev-detail');
        for (let i = 0; i < nodes.length; i++) {
          const on = Number(nodes[i].getAttribute('data-tl-node')) === S.tl.openNodeIdx;
          nodes[i].classList.toggle('on', on);
          nodes[i].setAttribute('aria-expanded', on ? 'true' : 'false');
        }
        for (let i = 0; i < details.length; i++) {
          details[i].hidden = Number(details[i].getAttribute('data-d')) !== S.tl.openNodeIdx;
        }
      };

      const renderTimeline = () => {
        renderHero();
        setHtml($tlChips, timelineChipsHtml(S.tl), 'tl-chips');
        const events = (S.tl.data && Array.isArray(S.tl.data.events)) ? S.tl.data.events : [];
        const filtered = filterTimelineEvents(events, { status: S.tl.status, q: S.tl.q });
        const selected = filtered.find((e) => e.id === S.tl.selId) || filtered[0] || null;
        if (selected && selected.id !== S.tl.selId) S.tl.selId = selected.id;
        if (setHtml($tlBody, timelineViewHtml(S.tl), 'tl-body')) {
          syncTimelineKlineLists($tlBody, selected);
          syncTimelineOpen();
        }
      };

      const loadNews = async ({ append = false, background = false } = {}) => {
        const seq = ++S.news.reqSeq;
        if (!background) {
          S.news.loading = true;
          S.news.error = null;
          renderNews();
        }
        try {
          const hideNoise = S.news.view === 'all' && S.news.hideNoise;
          if (append) {
            const listPath = buildNewsListPath({
              view: S.news.view, date: S.news.date, q: S.news.q, hideNoise,
              limit: NEWS_PAGE_SIZE, offset: S.news.rows.length,
            });
            const res = await ctx.api.get(listPath);
            if (!S.alive || seq !== S.news.reqSeq) return;
            const nextRows = Array.isArray(res && res.rows) ? res.rows : [];
            S.news.rows = S.news.rows.concat(nextRows);
            S.news.total = res && res.total != null ? Number(res.total) : S.news.rows.length;
            S.news.error = null;
          } else {
            const metaPath = buildNewsMetaPath({ date: S.news.date, q: S.news.q });
            const listPath = buildNewsListPath({
              view: S.news.view, date: S.news.date, q: S.news.q, hideNoise,
              limit: NEWS_PAGE_SIZE, offset: 0,
            });
            const [metaRes, listRes] = await Promise.all([
              ctx.api.get(metaPath),
              ctx.api.get(listPath),
            ]);
            if (!S.alive || seq !== S.news.reqSeq) return;
            S.news.meta = metaRes || null;
            S.news.date = (metaRes && metaRes.date) || (listRes && listRes.date) || S.news.date;
            S.news.rows = Array.isArray(listRes && listRes.rows) ? listRes.rows : [];
            S.news.total = listRes && listRes.total != null ? Number(listRes.total) : S.news.rows.length;
            S.news.error = null;
            S.news.lastSync = formatClockTime(new Date());
          }
        } catch (err) {
          if (!S.alive || seq !== S.news.reqSeq) return;
          S.news.error = err;
          if (!append && !background) {
            S.news.rows = [];
            S.news.total = 0;
          }
        } finally {
          if (S.alive && seq === S.news.reqSeq) {
            S.news.loading = false;
            renderNews();
          }
        }
      };

      const loadTimeline = async ({ force = false } = {}) => {
        if (S.tl.loading || (S.tl.data && !force)) return;
        const seq = ++S.tl.reqSeq;
        S.tl.loading = true;
        S.tl.error = null;
        renderTimeline();
        try {
          const data = await ctx.api.get('/data');
          if (!S.alive || seq !== S.tl.reqSeq) return;
          S.tl.data = data || {};
          const events = Array.isArray(S.tl.data.events) ? S.tl.data.events : [];
          if (!S.tl.selId && events.length) S.tl.selId = events[0].id;
          else if (S.tl.selId && events.some((e) => e.id === S.tl.selId && e.quiet)) S.tl.quietExpanded = true;
          S.tl.error = null;
        } catch (err) {
          if (!S.alive || seq !== S.tl.reqSeq) return;
          S.tl.error = err;
        } finally {
          if (S.alive && seq === S.tl.reqSeq) {
            S.tl.loading = false;
            renderTimeline();
          }
        }
      };

      const switchTab = (tab) => {
        const next = tab === 'timeline' ? 'timeline' : 'news';
        if (S.tab === next) return;
        S.tab = next;
        $newsPane.hidden = next !== 'news';
        $tlPane.hidden = next !== 'timeline';
        renderHero();
        if (next === 'timeline' && !S.tl.data && !S.tl.loading) {
          loadTimeline();
        } else if (next === 'news' && !S.news.meta && !S.news.loading) {
          loadNews();
        }
      };

      const schedCtl = createScheduleController({ S, ctx, renderHero, renderTop: renderNewsTop, renderPop: renderSchedPop, emitToast });
      const bannerCtl = createBannerSettingsController({ S, renderTop: renderNewsTop, renderPop: renderBannerPop, closeOther: () => schedCtl.close() });

      const triggerIngest = async (trigger = 'manual') => {
        if (!S.alive || S.news.ingesting || !ctx.api || typeof ctx.api.post !== 'function') return;
        S.news.ingesting = true;
        S.news.ingestMsg = '';
        S.news.ingestWarn = false;
        renderNews();
        let shouldReload = false;
        try {
          const res = await ctx.api.post('/api/news/ingest', { trigger });
          if (!S.alive) return;
          const info = ingestResultText(res, null);
          S.news.ingestMsg = info.text;
          S.news.ingestWarn = info.warn;
          shouldReload = !!(res && res.ok);
        } catch (err) {
          if (!S.alive) return;
          const info = ingestResultText(null, err);
          S.news.ingestMsg = info.text;
          S.news.ingestWarn = info.warn;
        } finally {
          if (S.alive) {
            S.news.ingesting = false;
            renderNews();
          }
        }
        if (shouldReload && S.alive) {
          await Promise.allSettled([loadNews({ background: true }), schedCtl.load()]);
        }
      };

      const handleNewsClick = (t) => {
        if (t.closest('[data-news-modal-close="btn"]') || t.classList.contains('ev-modal-scrim')) {
          S.news.modalRow = null; S.news.modalMembers = null; renderModal(); return true;
        }
        if (t.closest('.ev-modal-card')) {
          return true;
        }
        const viewBtn = t.closest('[data-news-view]');
        if (viewBtn && !viewBtn.disabled) {
          const nextView = viewBtn.getAttribute('data-news-view') || 'major';
          if (nextView !== S.news.view) {
            S.news.view = nextView;
            S.news.modalRow = null;
            writeLs(LS_NEWS_VIEW, nextView);
            loadNews();
          }
          return true;
        }
        const navBtn = t.closest('[data-news-nav]');
        if (navBtn && !navBtn.disabled && S.news.meta) {
          const dates = Array.isArray(S.news.meta.dates) ? S.news.meta.dates : [];
          const idx = dates.indexOf(S.news.date);
          const nextIdx = navBtn.getAttribute('data-news-nav') === 'prev' ? idx + 1 : idx - 1;
          if (nextIdx >= 0 && nextIdx < dates.length) {
            S.news.date = dates[nextIdx];
            S.news.modalRow = null;
            loadNews();
          }
          return true;
        }
        const actBtn = t.closest('[data-news-act]');
        if (actBtn) {
          const act = actBtn.getAttribute('data-news-act');
          if (act === 'refresh') loadNews();
          else if (act === 'ingest') triggerIngest('manual');
          else if (act === 'more') loadNews({ append: true });
          else if (act === 'toggle-auto') {
            S.news.autoRefresh = !S.news.autoRefresh;
            writeLs(LS_AUTO_REFRESH, S.news.autoRefresh ? '1' : '0');
            renderNews();
          } else if (act === 'toggle-noise') {
            S.news.hideNoise = !S.news.hideNoise;
            writeLs(LS_HIDE_NOISE, S.news.hideNoise ? '1' : '0');
            loadNews();
          } else if (act === 'clear-q') {
            $newsQ.value = '';
            if (S.news.q) { S.news.q = ''; loadNews(); }
          } else if (act === 'reset-view') {
            S.news.view = 'all';
            writeLs(LS_NEWS_VIEW, 'all');
            loadNews();
          } else if (act === 'goto-timeline') {
            switchTab('timeline');
          }
          return true;
        }
        const card = t.closest('[data-news-uid]');
        if (card && !t.closest('[data-open-kline], a')) {
          const uid = card.getAttribute('data-news-uid') || '';
          const hit = S.news.rows.find((r) => String(r.uid || '') === uid) || null;
          S.news.modalRow = hit; S.news.modalMembers = null; renderModal();
          if (hit && Number(hit.group_n || hit.group_sources || 1) > 1 && ctx.api && typeof ctx.api.get === 'function') {
            ctx.api.get(buildNewsItemPath(uid)).then((res) => {
              if (!S.alive || !S.news.modalRow || String(S.news.modalRow.uid || '') !== uid) return;
              if (res && Array.isArray(res.members) && res.members.length > 1) {
                S.news.modalMembers = res.members; renderModal();
              }
            }).catch(() => {});
          }
          return true;
        }
        return false;
      };

      const handleTimelineClick = (t) => {
        const cpBtn = t.closest('[data-open-concept]');
        if (cpBtn) {
          const slug = cpBtn.getAttribute('data-open-concept') || '';
          if (slug && typeof CustomEvent === 'function') {
            el.dispatchEvent(new CustomEvent('panel:open-card', {
              detail: { cardId: 'concept.main', args: { slug } },
              bubbles: true, cancelable: true,
            }));
          }
          return true;
        }
        const stBtn = t.closest('[data-tl-status]');
        if (stBtn) {
          S.tl.status = stBtn.getAttribute('data-tl-status') || '全部';
          S.tl.openNodeIdx = null;
          renderTimeline();
          return true;
        }
        const idBtn = t.closest('[data-tl-id]');
        if (idBtn) {
          S.tl.selId = idBtn.getAttribute('data-tl-id');
          S.tl.openNodeIdx = null;
          renderTimeline();
          return true;
        }
        const tlAct = t.closest('[data-tl-act]');
        if (tlAct) {
          const act = tlAct.getAttribute('data-tl-act');
          if (act === 'toggle-quiet') {
            S.tl.quietExpanded = !S.tl.quietExpanded;
            renderTimeline();
          } else if (act === 'clear-q') {
            $tlQ.value = '';
            if (S.tl.q) { S.tl.q = ''; S.tl.openNodeIdx = null; renderTimeline(); }
          } else if (act === 'retry') {
            loadTimeline({ force: true });
          }
          return true;
        }
        const nodeEl = t.closest('[data-tl-node]');
        if (nodeEl) {
          const idx = Number(nodeEl.getAttribute('data-tl-node'));
          S.tl.openNodeIdx = S.tl.openNodeIdx === idx ? null : idx;
          syncTimelineOpen();
          return true;
        }
        return false;
      };

      root.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        if (schedCtl.handleClick(t)) { if (S.sched.open) bannerCtl.close(); return; }
        if (bannerCtl.handleClick(t)) return;
        if (S.sched.open && !t.closest('.ev-sched-pop') && !t.closest('[data-sched-act="toggle-pop"]')) schedCtl.close();
        if (S.banner.open && !t.closest('.ev-nb-pop') && !t.closest('[data-nb-ev="toggle-pop"]')) bannerCtl.close();
        const tabBtn = t.closest('[data-ev-tab]');
        if (tabBtn) {
          switchTab(tabBtn.getAttribute('data-ev-tab'));
          return;
        }
        if (handleNewsClick(t)) return;
        handleTimelineClick(t);
      });

      root.addEventListener('input', (ev) => {
        schedCtl.handleInput(ev.target);
      });

      root.addEventListener('keydown', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        const nodeEl = t.closest('[data-tl-node]');
        if (nodeEl && (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar')) {
          ev.preventDefault();
          const idx = Number(nodeEl.getAttribute('data-tl-node'));
          S.tl.openNodeIdx = S.tl.openNodeIdx === idx ? null : idx;
          syncTimelineOpen();
        }
      });

      $newsQ.addEventListener('input', () => {
        clearTimeout(S.news.qTimer);
        S.news.qTimer = setTimeout(() => {
          const nextQ = $newsQ.value.trim();
          if (nextQ !== S.news.q) { S.news.q = nextQ; loadNews(); }
        }, 280);
      });
      $newsQ.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') {
          clearTimeout(S.news.qTimer);
          S.news.q = $newsQ.value.trim();
          loadNews();
        } else if (ev.key === 'Escape') {
          clearTimeout(S.news.qTimer);
          $newsQ.value = '';
          if (S.news.q) { S.news.q = ''; loadNews(); }
        }
      });

      $tlQ.addEventListener('input', () => {
        S.tl.q = $tlQ.value.trim();
        S.tl.openNodeIdx = null;
        renderTimeline();
      });
      $tlQ.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape') {
          $tlQ.value = '';
          if (S.tl.q) { S.tl.q = ''; S.tl.openNodeIdx = null; renderTimeline(); }
        }
      });

      const onDocKeydown = (ev) => {
        if (el.hidden) return;
        if (ev.key === 'Escape' && S.alive) {
          if (S.banner.open) { bannerCtl.close(); return; }
          if (S.sched.open) { schedCtl.close(); return; }
          if (S.news.modalRow) { S.news.modalRow = null; renderModal(); }
        }
      };
      const onDocClick = (ev) => {
        if (!S.alive || el.hidden) return;
        const t = ev.target;
        if (S.sched.open && !(t && t.closest && (t.closest('.ev-sched-pop') || t.closest('[data-sched-act="toggle-pop"]')))) schedCtl.close();
        if (S.banner.open && !(t && t.closest && (t.closest('.ev-nb-pop') || t.closest('[data-nb-ev="toggle-pop"]')))) bannerCtl.close();
      };
      const onBannerState = (ev) => { if (S.alive) bannerCtl.sync(ev && ev.detail); };
      document.addEventListener('keydown', onDocKeydown);
      document.addEventListener('click', onDocClick);
      document.addEventListener('panel:news-banner-state', onBannerState);
      S.onDocKeydown = onDocKeydown;
      S.onDocClick = onDocClick;
      S.onBannerState = onBannerState;

      const isSimReplay = () => Boolean(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay());
      S.refreshNews = async () => {
        if (!S.alive || S.tab !== 'news' || !S.news.autoRefresh || S.news.loading) return;
        const latest = S.news.meta && S.news.meta.latest_date;
        if (S.news.date && latest && S.news.date !== latest) return;
        await Promise.allSettled(isSimReplay() ? [loadNews({ background: true })] : [loadNews({ background: true }), schedCtl.load()]);
      };
      S.onSimClock = async (detail) => {
        if (!S.alive) return;
        if (S.tab === 'news') {
          if (detail && (detail.dateChanged || detail.revealChanged)) S.news.date = '';
          if (!S.news.loading) await loadNews({ background: true });
        } else if (S.tab === 'timeline' && detail && detail.dateChanged) {
          await loadTimeline({ force: true });
        }
      };

      renderNews();
      renderTimeline();
      await Promise.allSettled(isSimReplay() ? [loadNews(), loadTimeline()] : [loadNews(), loadTimeline(), schedCtl.load()]);
      const lag = S.news.meta && S.news.meta.health && S.news.meta.health.lag_collect_min;
      if (S.alive && !isSimReplay() && typeof lag === 'number' && lag > AUTO_INGEST_LAG_MIN && !hasAutoIngested(SS_AUTO_INGEST)) {
        markAutoIngested(SS_AUTO_INGEST);
        void triggerIngest('page');
      }
    },

    async onSimClockChange(detail) {
      if (this._ev && typeof this._ev.onSimClock === 'function') {
        await this._ev.onSimClock(detail);
      }
    },

    async refresh() {
      if (this._ev && typeof this._ev.refreshNews === 'function') {
        await this._ev.refreshNews();
      }
    },

    async unmount() {
      if (!this._ev) return;
      this._ev.alive = false;
      if (this._ev.onDocKeydown && typeof document !== 'undefined') {
        document.removeEventListener('keydown', this._ev.onDocKeydown);
        this._ev.onDocKeydown = null;
      }
      if (this._ev.onDocClick && typeof document !== 'undefined') {
        document.removeEventListener('click', this._ev.onDocClick);
        this._ev.onDocClick = null;
      }
      if (this._ev.onBannerState && typeof document !== 'undefined') {
        document.removeEventListener('panel:news-banner-state', this._ev.onBannerState);
        this._ev.onBannerState = null;
      }
      if (this._ev.news && this._ev.news.qTimer) {
        clearTimeout(this._ev.news.qTimer);
        this._ev.news.qTimer = null;
      }
      this._ev = null;
    },
  }],
};
