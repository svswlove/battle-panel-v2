// 事件卡 · v0.2.0（双模工作台：今日快讯 + 事件时间轴）
import { ensureEventCss } from './frontend/css.js';
import {
  buildNewsItemPath, buildNewsListPath, buildNewsMetaPath, filterTimelineEvents,
  formatClockTime, hasAutoIngested, ingestResultText, markAutoIngested, readLs, writeLs,
} from './frontend/helpers.js';
import {
  AUTO_REFRESH_MS, NEWS_PAGE_SIZE, NEWS_VIEWS,
  newsChipsHtml, newsFeedHtml, newsModalHtml, newsTopBarHtml, syncNewsKlineLists,
} from './frontend/news_view.js';
import { createBannerSettingsController, newsBannerPopoverHtml, readBannerSnapshot } from './frontend/banner_view.js';
import { createScheduleController, heroHtml, schedulePopoverHtml } from './frontend/schedule_view.js';
import { syncTimelineKlineLists, timelineChipsHtml, timelineViewHtml } from './frontend/timeline_view.js';

const LS_NEWS_VIEW = 'event_news_view_v1', LS_AUTO_REFRESH = 'event_news_auto_v1', LS_HIDE_NOISE = 'event_news_hide_noise_v1', SS_AUTO_INGEST = 'event_news_auto_ingest_v1';
const AUTO_INGEST_LAG_MIN = 75;
const shellHtml = (tab) => `<div class="ev-hero-wrap"><header class="ev-hero pv-card card" data-k="hero"></header><div data-k="sched-pop"></div></div>`
  + `<section class="ev-pane" data-pane="news"${tab === 'news' ? '' : ' hidden'}><div class="ev-bar-wrap"><div class="ev-bar pv-card card">`
  + '<div class="ev-bar-row"><div class="ev-bar-grow" data-k="news-top"></div><div class="ev-search"><input type="search" data-k="news-q" placeholder="关键词 / 股票 / 代码" autocomplete="off" /><button type="button" class="ev-search-clr" data-news-act="clear-q" title="清空">×</button></div></div>'
  + '<div class="ev-bar-row ev-chips" data-k="news-chips"></div></div><div data-k="banner-pop"></div></div><div data-k="news-feed"></div></section>'
  + `<section class="ev-pane" data-pane="timeline"${tab === 'timeline' ? '' : ' hidden'}><div class="ev-bar pv-card card"><div class="ev-bar-row"><div class="ev-chips ev-bar-grow" data-k="tl-chips"></div><div class="ev-search"><input type="search" data-k="tl-q" placeholder="事件 / 主题 / 标的 / 节点" autocomplete="off" /><button type="button" class="ev-search-clr" data-tl-act="clear-q" title="清空">×</button></div></div></div><div data-k="tl-body"></div></section><div data-k="news-modal"></div>`;

export default {
  cards: [{
    id: 'event.main', title: '事件', slot: 'main', order: 17,
    refreshEvery: AUTO_REFRESH_MS, refreshOffHours: true,

    async mount(el, ctx) {
      ensureEventCss();
      const readSimInfo = () => {
        const sh = typeof window !== 'undefined' ? window.__v2SimShell : null;
        if (!sh?.isReplay?.()) return { replay: false, revealed: true, timeHm: '', date8: '' };
        const s = sh.getSession?.() || {};
        return { replay: true, revealed: Boolean(s.reveal || s.revealed), timeHm: String(s.as_of_time || '').slice(0, 5), date8: String(s.as_of_date || '') };
      };
      const savedView = readLs(LS_NEWS_VIEW, 'major'), args = ctx?.card?.args || {}, initTab = args.tab === 'timeline' ? 'timeline' : 'news';
      const S = {
        alive: true, tab: initTab, html: Object.create(null), sim: readSimInfo(),
        news: {
          view: NEWS_VIEWS.some((v) => v.id === savedView) ? savedView : 'major', date: '', q: '', hideNoise: readLs(LS_HIDE_NOISE, '0') === '1',
          meta: null, rows: [], total: null, modalRow: null, modalMembers: null, autoRefresh: readLs(LS_AUTO_REFRESH, '1') !== '0',
          lastSync: '', loading: false, ingesting: false, ingestMsg: '', ingestWarn: false, error: null, reqSeq: 0, qTimer: null,
        },
        tl: { status: '全部', q: '', data: null, selId: args.eventId ? String(args.eventId).trim() : null, openNodeIdx: null, quietExpanded: false, loading: false, error: null, reqSeq: 0 },
        sched: { data: null, open: false, saving: false, draft: null, error: '' },
        banner: Object.assign(readBannerSnapshot(), { open: Boolean(args.openBannerPop) }),
      };
      this._ev = S;
      el.textContent = '';
      const root = Object.assign(document.createElement('div'), { className: 'ev-wb', innerHTML: shellHtml(initTab) });
      el.append(root);

      const q = (sel) => root.querySelector(sel);
      const $hero = q('[data-k="hero"]'), $schedPop = q('[data-k="sched-pop"]'), $bannerPop = q('[data-k="banner-pop"]');
      const $newsPane = q('[data-pane="news"]'), $tlPane = q('[data-pane="timeline"]'), $newsTop = q('[data-k="news-top"]');
      const $newsChips = q('[data-k="news-chips"]'), $newsFeed = q('[data-k="news-feed"]'), $newsModal = q('[data-k="news-modal"]');
      const $newsQ = q('[data-k="news-q"]'), $tlChips = q('[data-k="tl-chips"]'), $tlBody = q('[data-k="tl-body"]'), $tlQ = q('[data-k="tl-q"]');

      const setHtml = (node, html, key) => { if (!node || S.html[key] === html) return false; S.html[key] = html; node.innerHTML = html; return true; };
      const emitToast = (text) => { if (text && typeof CustomEvent === 'function' && typeof document !== 'undefined') document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text } })); };
      const renderHero = () => setHtml($hero, heroHtml(S), 'hero');
      const renderSchedPop = () => setHtml($schedPop, schedulePopoverHtml(S.sched), 'sched-pop');
      const renderBannerPop = () => setHtml($bannerPop, newsBannerPopoverHtml(S.banner), 'banner-pop');
      const renderNewsTop = () => setHtml($newsTop, newsTopBarHtml(S.news, S.banner, S.sim), 'news-top');
      const renderModal = () => { if (setHtml($newsModal, newsModalHtml(S.news.modalRow, S.news.modalMembers), 'news-modal')) syncNewsKlineLists($newsModal); };
      const renderNews = () => {
        renderHero(); renderNewsTop(); renderBannerPop(); setHtml($newsChips, newsChipsHtml(S.news), 'news-chips');
        if (setHtml($newsFeed, newsFeedHtml(S.news), 'news-feed')) syncNewsKlineLists($newsFeed);
        renderModal();
      };
      const syncTimelineOpen = () => {
        for (const n of $tlBody.querySelectorAll('[data-tl-node]')) { const on = Number(n.getAttribute('data-tl-node')) === S.tl.openNodeIdx; n.classList.toggle('on', on); n.setAttribute('aria-expanded', String(on)); }
        for (const d of $tlBody.querySelectorAll('.ev-detail')) d.hidden = Number(d.getAttribute('data-d')) !== S.tl.openNodeIdx;
      };
      const renderTimeline = () => {
        renderHero(); setHtml($tlChips, timelineChipsHtml(S.tl), 'tl-chips');
        const filtered = filterTimelineEvents(Array.isArray(S.tl.data?.events) ? S.tl.data.events : [], { status: S.tl.status, q: S.tl.q });
        const selected = filtered.find((e) => e.id === S.tl.selId) || filtered[0] || null;
        if (selected && selected.id !== S.tl.selId) S.tl.selId = selected.id;
        if (setHtml($tlBody, timelineViewHtml(S.tl), 'tl-body')) { syncTimelineKlineLists($tlBody, selected); syncTimelineOpen(); }
      };

      const loadNews = async ({ append = false, background = false } = {}) => {
        const seq = ++S.news.reqSeq;
        if (!background) { S.news.loading = true; S.news.error = null; renderNews(); }
        try {
          const listPath = buildNewsListPath({ view: S.news.view, date: S.news.date, q: S.news.q, hideNoise: S.news.view === 'all' && S.news.hideNoise, limit: NEWS_PAGE_SIZE, offset: append ? S.news.rows.length : 0 });
          const [metaRes, listRes] = append ? [null, await ctx.api.get(listPath)] : await Promise.all([ctx.api.get(buildNewsMetaPath({ date: S.news.date, q: S.news.q })), ctx.api.get(listPath)]);
          if (!S.alive || seq !== S.news.reqSeq) return;
          const nextRows = Array.isArray(listRes?.rows) ? listRes.rows : [];
          if (!append) { S.news.meta = metaRes || null; S.news.date = metaRes?.date || listRes?.date || S.news.date; S.news.lastSync = formatClockTime(new Date()); }
          S.news.rows = append ? S.news.rows.concat(nextRows) : nextRows;
          S.news.total = listRes?.total != null ? Number(listRes.total) : S.news.rows.length;
          S.news.error = null;
        } catch (err) {
          if (!S.alive || seq !== S.news.reqSeq) return;
          S.news.error = err;
          if (!append && !background) { S.news.rows = []; S.news.total = 0; }
        } finally {
          if (S.alive && seq === S.news.reqSeq) { S.news.loading = false; renderNews(); }
        }
      };

      const loadTimeline = async ({ force = false } = {}) => {
        if (S.tl.loading || (S.tl.data && !force)) return;
        const seq = ++S.tl.reqSeq;
        S.tl.loading = true; S.tl.error = null; renderTimeline();
        try {
          const data = await ctx.api.get('/data');
          if (!S.alive || seq !== S.tl.reqSeq) return;
          S.tl.data = data || {};
          const events = Array.isArray(S.tl.data.events) ? S.tl.data.events : [];
          if (!S.tl.selId && events.length) S.tl.selId = events[0].id;
          else if (S.tl.selId && events.some((e) => e.id === S.tl.selId && e.quiet)) S.tl.quietExpanded = true;
          S.tl.error = null;
        } catch (err) {
          if (S.alive && seq === S.tl.reqSeq) S.tl.error = err;
        } finally {
          if (S.alive && seq === S.tl.reqSeq) { S.tl.loading = false; renderTimeline(); }
        }
      };

      const switchTab = (tab) => {
        const next = tab === 'timeline' ? 'timeline' : 'news';
        if (S.tab === next) return;
        S.tab = next; $newsPane.hidden = next !== 'news'; $tlPane.hidden = next !== 'timeline'; renderHero();
        if (next === 'timeline' && !S.tl.data && !S.tl.loading) loadTimeline();
        else if (next === 'news' && !S.news.meta && !S.news.loading) loadNews();
      };

      const schedCtl = createScheduleController({ S, ctx, renderHero, renderTop: renderNewsTop, renderPop: renderSchedPop, emitToast });
      const bannerCtl = createBannerSettingsController({ S, renderTop: renderNewsTop, renderPop: renderBannerPop, closeOther: () => schedCtl.close() });

      const triggerIngest = async (trigger = 'manual') => {
        if (!S.alive || S.sim.replay || S.news.meta?.health?.replay || S.news.ingesting || typeof ctx.api?.post !== 'function') return;
        S.news.ingesting = true; S.news.ingestMsg = ''; S.news.ingestWarn = false; renderNews();
        let ok = false;
        try {
          const res = await ctx.api.post('/api/news/ingest', { trigger });
          if (!S.alive) return;
          const info = ingestResultText(res, null);
          S.news.ingestMsg = info.text; S.news.ingestWarn = info.warn; ok = !!res?.ok;
        } catch (err) {
          if (!S.alive) return;
          const info = ingestResultText(null, err);
          S.news.ingestMsg = info.text; S.news.ingestWarn = info.warn;
        } finally { if (S.alive) { S.news.ingesting = false; renderNews(); } }
        if (ok && S.alive) await Promise.allSettled([loadNews({ background: true }), schedCtl.load()]);
      };

      const clearNewsQ = () => { clearTimeout(S.news.qTimer); $newsQ.value = ''; if (S.news.q) { S.news.q = ''; loadNews(); } };
      const clearTlQ = () => { $tlQ.value = ''; if (S.tl.q) { S.tl.q = ''; S.tl.openNodeIdx = null; renderTimeline(); } };
      const toggleNode = (nodeEl) => { const idx = Number(nodeEl.getAttribute('data-tl-node')); S.tl.openNodeIdx = S.tl.openNodeIdx === idx ? null : idx; syncTimelineOpen(); };
      const newsActs = {
        refresh: () => loadNews(), ingest: () => triggerIngest('manual'), more: () => loadNews({ append: true }),
        'toggle-auto': () => { S.news.autoRefresh = !S.news.autoRefresh; writeLs(LS_AUTO_REFRESH, S.news.autoRefresh ? '1' : '0'); renderNews(); },
        'toggle-noise': () => { S.news.hideNoise = !S.news.hideNoise; writeLs(LS_HIDE_NOISE, S.news.hideNoise ? '1' : '0'); loadNews(); },
        'clear-q': clearNewsQ, 'reset-view': () => { S.news.view = 'all'; writeLs(LS_NEWS_VIEW, 'all'); loadNews(); }, 'goto-timeline': () => switchTab('timeline'),
      };

      const handleNewsClick = (t) => {
        if (t.closest('[data-news-modal-close="btn"]') || t.classList.contains('ev-modal-scrim')) { S.news.modalRow = S.news.modalMembers = null; renderModal(); return true; }
        if (t.closest('.ev-modal-card')) return true;
        const viewBtn = t.closest('[data-news-view]'), navBtn = t.closest('[data-news-nav]'), actBtn = t.closest('[data-news-act]'), card = t.closest('[data-news-uid]');
        if (viewBtn && !viewBtn.disabled) {
          const next = viewBtn.getAttribute('data-news-view') || 'major';
          if (next !== S.news.view) { S.news.view = next; S.news.modalRow = null; writeLs(LS_NEWS_VIEW, next); loadNews(); }
          return true;
        }
        if (navBtn && !navBtn.disabled && S.news.meta) {
          const dates = Array.isArray(S.news.meta.dates) ? S.news.meta.dates : [], nextIdx = dates.indexOf(S.news.date) + (navBtn.getAttribute('data-news-nav') === 'prev' ? 1 : -1);
          if (nextIdx >= 0 && nextIdx < dates.length) { S.news.date = dates[nextIdx]; S.news.modalRow = null; loadNews(); }
          return true;
        }
        if (actBtn) { newsActs[actBtn.getAttribute('data-news-act')]?.(); return true; }
        if (card && !t.closest('[data-open-kline], a')) {
          const uid = card.getAttribute('data-news-uid') || '', hit = S.news.rows.find((r) => String(r.uid || '') === uid) || null;
          S.news.modalRow = hit; S.news.modalMembers = null; renderModal();
          if (hit && Number(hit.group_n || hit.group_sources || 1) > 1 && typeof ctx.api?.get === 'function') {
            ctx.api.get(buildNewsItemPath(uid)).then((res) => {
              if (S.alive && S.news.modalRow && String(S.news.modalRow.uid || '') === uid && Array.isArray(res?.members) && res.members.length > 1) { S.news.modalMembers = res.members; renderModal(); }
            }).catch(() => {});
          }
          return true;
        }
        return false;
      };

      const handleTimelineClick = (t) => {
        const cpBtn = t.closest('[data-open-concept]'), stBtn = t.closest('[data-tl-status]'), idBtn = t.closest('[data-tl-id]'), tlAct = t.closest('[data-tl-act]'), nodeEl = t.closest('[data-tl-node]');
        if (cpBtn) {
          const slug = cpBtn.getAttribute('data-open-concept') || '';
          if (slug && typeof CustomEvent === 'function') el.dispatchEvent(new CustomEvent('panel:open-card', { detail: { cardId: 'concept.main', args: { slug } }, bubbles: true, cancelable: true }));
          return true;
        }
        if (stBtn) { S.tl.status = stBtn.getAttribute('data-tl-status') || '全部'; S.tl.openNodeIdx = null; renderTimeline(); return true; }
        if (idBtn) { S.tl.selId = idBtn.getAttribute('data-tl-id'); S.tl.openNodeIdx = null; renderTimeline(); return true; }
        if (tlAct) {
          const act = tlAct.getAttribute('data-tl-act');
          if (act === 'toggle-quiet') { S.tl.quietExpanded = !S.tl.quietExpanded; renderTimeline(); } else if (act === 'clear-q') clearTlQ(); else if (act === 'retry') loadTimeline({ force: true });
          return true;
        }
        if (nodeEl) { toggleNode(nodeEl); return true; }
        return false;
      };

      const closePopupsOutside = (t) => {
        if (S.sched.open && !t?.closest?.('.ev-sched-pop,[data-sched-act="toggle-pop"]')) schedCtl.close();
        if (S.banner.open && !t?.closest?.('.ev-nb-pop,[data-nb-ev="toggle-pop"]')) bannerCtl.close();
      };

      root.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t?.closest) return;
        if (schedCtl.handleClick(t)) { if (S.sched.open) bannerCtl.close(); return; }
        if (bannerCtl.handleClick(t)) return;
        closePopupsOutside(t);
        const tabBtn = t.closest('[data-ev-tab]');
        if (tabBtn) switchTab(tabBtn.getAttribute('data-ev-tab'));
        else if (!handleNewsClick(t)) handleTimelineClick(t);
      });
      root.addEventListener('input', (ev) => schedCtl.handleInput(ev.target));
      root.addEventListener('keydown', (ev) => {
        const nodeEl = ev.target?.closest?.('[data-tl-node]');
        if (nodeEl && (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar')) { ev.preventDefault(); toggleNode(nodeEl); }
      });
      $newsQ.addEventListener('input', () => { clearTimeout(S.news.qTimer); S.news.qTimer = setTimeout(() => { const v = $newsQ.value.trim(); if (v !== S.news.q) { S.news.q = v; loadNews(); } }, 280); });
      $newsQ.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { clearTimeout(S.news.qTimer); S.news.q = $newsQ.value.trim(); loadNews(); } else if (ev.key === 'Escape') clearNewsQ(); });
      $tlQ.addEventListener('input', () => { S.tl.q = $tlQ.value.trim(); S.tl.openNodeIdx = null; renderTimeline(); });
      $tlQ.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') clearTlQ(); });

      S.docListeners = [
        ['keydown', (ev) => { if (!S.alive || el.hidden || ev.key !== 'Escape') return; if (S.banner.open) bannerCtl.close(); else if (S.sched.open) schedCtl.close(); else if (S.news.modalRow) { S.news.modalRow = null; renderModal(); } }],
        ['click', (ev) => { if (S.alive && !el.hidden) closePopupsOutside(ev.target); }],
        ['panel:news-banner-state', (ev) => { if (S.alive) bannerCtl.sync(ev?.detail); }],
      ];
      for (const [evName, fn] of S.docListeners) document.addEventListener(evName, fn);

      const openNewsModalByUid = async (uid) => {
        const target = String(uid || '').trim();
        if (!target || !S.alive) return;
        let hit = S.news.rows.find((r) => String(r.uid || '') === target) || null;
        if (hit) { S.news.modalRow = hit; S.news.modalMembers = null; renderModal(); }
        if (typeof ctx.api?.get === 'function' && (!hit || Number(hit.group_n || hit.group_sources || 1) > 1)) {
          try {
            const res = await ctx.api.get(buildNewsItemPath(target));
            if (!S.alive) return;
            if (!hit && res?.item) { hit = res.item; S.news.modalRow = hit; }
            if (S.news.modalRow && String(S.news.modalRow.uid || '') === target && Array.isArray(res?.members) && res.members.length > 1) S.news.modalMembers = res.members;
            renderModal();
          } catch { /* ignore */ }
        }
      };

      const isSimReplay = () => { S.sim = readSimInfo(); return Boolean(S.sim.replay || S.news.meta?.health?.replay); };
      S.refreshNews = async () => {
        if (!S.alive || S.tab !== 'news' || !S.news.autoRefresh || S.news.loading) return;
        const latest = S.news.meta?.latest_date;
        if (S.news.date && latest && S.news.date !== latest) return;
        await Promise.allSettled(isSimReplay() ? [loadNews({ background: true })] : [loadNews({ background: true }), schedCtl.load()]);
      };
      S.onSimClock = async (detail) => {
        if (!S.alive) return;
        const wasReplay = S.sim.replay;
        S.sim = readSimInfo();
        if (S.sim.replay && S.sched.open) schedCtl.close();
        const modeFlipped = wasReplay !== S.sim.replay, needTl = Boolean(detail?.dateChanged || detail?.revealChanged || modeFlipped);
        const tasks = [];
        if (S.tab === 'news' || modeFlipped || detail?.dateChanged || detail?.revealChanged) {
          if (modeFlipped || detail?.dateChanged || detail?.revealChanged) S.news.date = '';
          if (!S.news.loading) tasks.push(loadNews({ background: true }));
        }
        if (needTl && (S.tab === 'timeline' || S.tl.data)) tasks.push(loadTimeline({ force: true }));
        if (!S.sim.replay && modeFlipped) tasks.push(schedCtl.load());
        renderHero(); renderNewsTop();
        if (tasks.length) await Promise.allSettled(tasks);
      };

      renderNews(); renderTimeline();
      await Promise.allSettled(isSimReplay() ? [loadNews(), loadTimeline()] : [loadNews(), loadTimeline(), schedCtl.load()]);
      if (args.openNewsUid) void openNewsModalByUid(args.openNewsUid);
      const lag = S.news.meta?.health?.lag_collect_min;
      if (S.alive && !isSimReplay() && typeof lag === 'number' && lag > AUTO_INGEST_LAG_MIN && !hasAutoIngested(SS_AUTO_INGEST)) { markAutoIngested(SS_AUTO_INGEST); void triggerIngest('page'); }
    },

    async onSimClockChange(detail) { if (this._ev?.onSimClock) await this._ev.onSimClock(detail); },
    async refresh() { if (this._ev?.refreshNews) await this._ev.refreshNews(); },
    async unmount() {
      const S = this._ev;
      if (!S) return;
      S.alive = false;
      if (typeof document !== 'undefined' && S.docListeners) for (const [evName, fn] of S.docListeners) document.removeEventListener(evName, fn);
      if (S.news?.qTimer) clearTimeout(S.news.qTimer);
      this._ev = null;
    },
  }],
};
