// 盘中卡 · v0.2.0（3 分组工作台：指数全景 / 板块日内 / 龙队穿透）
import { esc, errText } from './frontend/format.js';
import { subscribeTheme } from '../../web/shared/theme.js';
import { createDragonPenetration } from '../../web/shared/dragon_penetration.js';
import { injectCardCss } from './frontend/card.css.js';
import { injectEvoCss } from './frontend/evo.css.js';
import { injectResearchCss } from './frontend/research.css.js';
import { injectTurnoverCss } from './frontend/turnover.css.js';
import { injectQuotesCss } from './frontend/quotes.css.js';
import { injectMainCss } from './frontend/css.js';
import * as hero from './frontend/hero.js?v=0.2.0';
import * as dpStrip from './frontend/dp_strip.js';
import * as workbench from './frontend/workbench.js?v=0.2.0';
import * as sector from './frontend/sector.js?v=0.2.0';
import * as evo from './frontend/evo.js?v=0.2.0';
import * as research from './frontend/research.js';
import { turnoverHtml, turnoverChart } from './frontend/turnover.js';
import * as indexgrid from './frontend/indexgrid.js?v=0.2.0';
import { mqHtml, sparkCodes, SPARK_TTL_MS } from './frontend/quotes.js';
import * as amvrefresh from './frontend/amvrefresh.js';
import { PANIC_CLS, panicHtml, bindPanicCursor } from './frontend/panic.js';
import { holdHtml, breadthHtml, buildShell, paintHeadState } from './frontend/sections.js';
import { registerIntradayReplayTween } from './frontend/replay_tween.js';

export { holdHtml };
injectMainCss();

const REFRESH_MS = 20000;
const TRACK_TTL_MS = 60000;
const AUTO_FROM_MIN = 570, AUTO_TO_MIN = 970;
const SHARED_HERO_CODES = ['000016.SH', '000300.SH', '000905.SH', '399006.SZ', '000688.SH'];
const simShell = () => (typeof window !== 'undefined' ? window.__v2SimShell : null);
const isReplayNow = () => { try { const sh = simShell(); return !!(sh && typeof sh.isReplay === 'function' && sh.isReplay()); } catch (e) { return false; } };
const readSimState = () => {
  try {
    const sh = simShell();
    const s = sh?.isReplay?.() && typeof sh.getSession === 'function' ? sh.getSession() : null;
    if (!s) return { key: '', date: '', reveal: false };
    const date = String(s.as_of_date || ''), rev = !!s.reveal;
    return { key: `${date}|${String(s.as_of_time || '')}|${rev ? 1 : 0}`, date, reveal: rev };
  } catch (e) { return { key: '', date: '', reveal: false }; }
};
const dayMin = (now) => { const d = (now instanceof Date) ? now : new Date(); const wd = d.getDay(); return (wd === 0 || wd === 6) ? -1 : d.getHours() * 60 + d.getMinutes(); };
export const inAutoRefreshWindow = (now) => { const m = dayMin(now); return m >= AUTO_FROM_MIN && m < AUTO_TO_MIN; };
export const isCloseFrozen = (now) => dayMin(now) >= AUTO_TO_MIN;

export default {
  cards: [{
    id: 'intraday.main', title: '盘中', slot: 'main', order: 15, refreshEvery: REFRESH_MS,

    async mount(root, ctx) {
      root.textContent = '';
      const api = ctx.api;
      const S = {
        ctx, root, api, alive: true, loading: false, amv: null, panic: null, breadth: null, breadthDist: null, track: null, trackRaw: null,
        intraday: null, allA: null, spark: null, sparkAt: 0, trackAt: 0, hero: null, dpStrip: null, grid: null, wb: null, penetration: null,
        offTheme: null, simBusy: false, simPending: null, penDirty: false, penDirtyDate: false, penDirtyReveal: false,
        lastSimKey: '', lastSimDate: '', lastSimReveal: false, html: Object.create(null), el: {},
      };
      this._it = S;
      injectCardCss(document); injectEvoCss(document); injectResearchCss(document); injectTurnoverCss(document); injectQuotesCss(document); workbench.injectWorkbenchCss(document);

      const sh = buildShell(REFRESH_MS, () => {
        load(true);
        if (S.dpStrip && (!S.wb || tabOn('index'))) dpStrip.load(S.dpStrip, true);
        if (S.penetration && tabOn('penetration')) S.penetration.refresh();
      });
      const { div, wrap, top, status, workbenchHost, src, secHero, heroHost, secDpStrip, dpStripHost, secPanic, secSector,
        secResearch, secQuotes, quotesBody, secTurnover, turnoverBody, secHold, holdBody,
        secEvo, evoBody, sectorBody, secPenetration, penetrationHost } = sh;
      wrap.append(top, status, workbenchHost, src);
      root.append(wrap);
      S.el = sh;

      const tabOn = (id) => !!(S.wb && workbench.hasActivated(S.wb, id));
      const setDom = (el, val, key, prop) => { if (el && S.html[key] !== val) { S.html[key] = val; el[prop] = val; } };
      const setHtml = (el, html, key) => setDom(el, html, key, 'innerHTML');
      const setText = (el, text, key) => setDom(el, text, key, 'textContent');
      const setNotice = (el, text) => { if (el) { el.hidden = !text; el.textContent = text || ''; } };
      const secHead = (name, note, extra = '') => `<div class="it-sec-hd"><b>${esc(name)}</b>${note ? `<span class="it-sec-n">${esc(note)}</span>` : ''}${extra}</div>`;
      const mountSec = (sec, name, note, extra, ...kids) => { sec.insertAdjacentHTML('afterbegin', secHead(name, note, extra)); sec.append(...kids); };

      S.hero = hero.createState(heroHost, { api }); hero.bind(S.hero);
      const gridHost = div('ig-host');
      mountSec(secQuotes, '各大指数 · 分时 / 日K / AMV 矩阵', '核心指数实时分时 / 日K 55根 / 12大宽基 AMV 迁移三模', '<span class="ig-toolhost"></span>', quotesBody, gridHost);
      S.grid = indexgrid.createState(gridHost, { api, compactEl: quotesBody, toolHost: secQuotes.querySelector('.ig-toolhost'), getSpark: () => S.spark, getAmvLive: () => S.amv, getQuotes: () => S.intraday && S.intraday.market_quotes });
      indexgrid.bind(S.grid);
      const amvNote = div('it-src', ''); amvNote.hidden = true;
      mountSec(secHold, '持仓实时状态', '只读展示（/api/p/amv/live）', '', amvNote, holdBody);

      const pickBoard = (code, opts) => {
        if (!code) return;
        if (S.wb && !workbench.isTabActive(S.wb, 'sector')) workbench.activateTab(S.wb, 'sector');
        if (S.research) research.rsSet(S.research, 'sel', code);
        const sec = S.el && S.el.secResearch;
        if (sec) {
          sec.classList.remove('it-sec-flash'); void sec.offsetWidth; sec.classList.add('it-sec-flash');
          setTimeout(() => { try { sec.classList.remove('it-sec-flash'); } catch (e) { /* noop */ } }, 650);
          if (!opts?.noScroll && typeof sec.scrollIntoView === 'function') sec.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      };
      const invalidateTrack = () => { S.trackRaw = null; S.trackAt = 0; };
      const reloadTrack = async () => { invalidateTrack(); await loadSector(true); };
      mountSec(secEvo, '板块双向贡献演化', '日内贡献演变折线 + 双向排行 + 拖拽框选（/api/p/sector/track）', '', evoBody);
      S.evo = evo.createState(wrap, evoBody, {
        api, track: () => S.trackRaw, reloadTrack, summary: () => S.track, pickBoard: pickBoard,
        boardOnly: true,
        onHoverBoard: (code) => S.sector && sector.setExternalHover(S.sector, code),
        onRangeChange: (info) => S.sector && sector.setRangeLink(S.sector, info),
      });
      evo.bind(S.evo); evo.paint(S.evo);

      const paintEvo = () => {
        if (!S.evo || !S.alive || (S.wb && !tabOn('sector')) || S.evo.drag || S.evo.rangeDrag) return;
        const sig = `${S.trackAt}|${S.amv?.asof || ''}`;
        if (sig !== S.evoSig) { S.evoSig = sig; evo.paint(S.evo); }
      };

      const researchBody = div('rs-wrap-host');
      mountSec(secResearch, '板块与个股研究', '左栏板块排名 / 中栏成分股（/api/p/amv/research）', '', researchBody);
      S.research = research.createState(wrap, researchBody, api); research.bind(S.research);

      mountSec(secTurnover, '两市量能 · 市场广度', '', '', turnoverBody);
      secSector.append(sectorBody);
      S.sector = sector.createState(wrap, sectorBody, { pickBoard, onHoverBoard: (code) => S.evo && evo.setExternalHover(S.evo, code) }); sector.bind(S.sector); sector.paint(S.sector);
      const macroTop = div('it-macro-top'); macroTop.append(secPanic, secTurnover);
      const sectorTopSplit = div('it-sector-top-split'); sectorTopSplit.append(secSector, secEvo);
      const dpModalHost = div('it-dp-modal-host');
      S.penetration = createDragonPenetration(penetrationHost, { api, mode: 'intraday', defaultTrack: 'history', modalHost: dpModalHost });
      S.dpStrip = dpStrip.createState(dpStripHost, {
        api,
        onData: (doc) => { if (!S.dpStrip?.reqDate) S.penetration?.setExternalIntraday?.(doc); },
        onOpenDrill: (idxId, doc) => S.penetration?.openChipDrill?.(idxId, doc),
      });
      dpStrip.bind(S.dpStrip); dpStrip.paint(S.dpStrip);

      const renderHead = () => paintHeadState(S, PANIC_CLS, isCloseFrozen, setText);
      const renderSummary = () => S.wb && workbench.renderSummary(S.wb, { intraday: S.intraday, panic: S.panic, amv: S.amv, breadth: S.breadth }, PANIC_CLS);
      const renderHold = () => setHtml(holdBody, '<div class="it-split-hd">持仓（/api/p/amv/live · 只读）</div>' + holdHtml(S.amv), 'hold');
      const renderTurnover = () => {
        const to = (S.intraday && S.intraday.market_turnover) || {};
        const dist = (isReplayNow() && (!S.breadthDist || !S.breadthDist.sim_replay))
          ? { ok: true, available: false, sim_replay: true }
          : S.breadthDist;
        setHtml(turnoverBody, turnoverHtml(to, S.breadth, { chart: turnoverChart(to), breadth: breadthHtml(S.breadth), dist }), 'turnover');
      };
      const renderIndexPanel = () => {
        setHtml(secPanic, panicHtml(S.panic, S.allA), 'panic');
        bindPanicCursor(secPanic, S.panic, S.allA, S.breadth); renderTurnover(); renderHold();
      };
      const renderSectorPanel = () => { if (S.sector) sector.paint(S.sector); paintEvo(); };
      const render = () => {
        setHtml(quotesBody, mqHtml(S.intraday && S.intraday.market_quotes, S.spark), 'quotes');
        renderHead();
        if (!S.wb) return;
        renderSummary();
        if (tabOn('index')) renderIndexPanel();
        if (tabOn('sector')) renderSectorPanel();
      };

      const args = ctx?.card?.args || ctx?.args || {};
      const penJump = (args.tab === 'penetration') ? args : null;
      S.wb = workbench.createState(workbenchHost, {
        defaultTab: penJump ? 'penetration' : 'index',
        panels: { index: [macroTop, secHero, secDpStrip, secQuotes, secHold], sector: [sectorTopSplit, secResearch], penetration: [secPenetration] },
        onActivate: (tabId, info) => {
          if (!S.alive) return;
          S.penetration?.closeDrill?.();
          if (tabId === 'index') {
            renderIndexPanel();
            if (S.grid?.mode === 'amv') indexgrid.syncMode(S.grid);
            if (S.dpStrip && !S.dpStrip.data && !S.dpStrip.loading) {
              const sharedIntra = S.penetration?.getIntradayData?.();
              if (sharedIntra?.available) { S.dpStrip.data = sharedIntra; dpStrip.paint(S.dpStrip); }
              else dpStrip.load(S.dpStrip, false);
            }
          } else if (tabId === 'sector') {
            S.evoSig = '';
            renderSectorPanel();
            if (!S.trackRaw) loadSector(false); else paintEvo();
            if (S.research && !S.research.busy) S.research.load(!!info.firstMount && !S.research.rs);
          } else if (tabId === 'penetration' && S.penetration) {
            if (penJump && !S.penJumpDone && typeof S.penetration.focusIntraday === 'function') {
              S.penJumpDone = true; S.penetration.focusIntraday(penJump.jumpIdx || '', penJump.jumpSlot);
            } else if (S.penDirty || S.penDirtyDate || S.penDirtyReveal) {
              const ev = { dateChanged: !!S.penDirtyDate, revealChanged: !!S.penDirtyReveal };
              S.penDirty = S.penDirtyDate = S.penDirtyReveal = false; S.penetration.syncSimClock(ev);
            } else S.penetration.load(false);
          }
        },
      });
      S.wb.stageEl?.appendChild(dpModalHost);
      workbench.bind(S.wb);
      // 深链 defaultTab=penetration：createState 已把该 tab 记入 activated，首次切换不会触发 onActivate；
      // mount 后强制激活一次，保证 penJump 的 focusIntraday 一定执行（S.penJumpDone 防重复）。
      if (penJump) workbench.activateTab(S.wb, 'penetration', { force: true });
      S.onDpFocus = (ev) => {
        if (!S.alive || !S.wb) return;
        const d = ev?.detail || {};
        if (!workbench.isTabActive(S.wb, 'index')) workbench.activateTab(S.wb, 'index');
        if (S.dpStrip) {
          dpStrip.focusIndex(S.dpStrip, d.idxId || '', d.slotIdx);
          secDpStrip.classList.remove('it-sec-flash'); void secDpStrip.offsetWidth; secDpStrip.classList.add('it-sec-flash');
          setTimeout(() => { try { secDpStrip.classList.remove('it-sec-flash'); } catch (e) { /* noop */ } }, 650);
          if (typeof secDpStrip.scrollIntoView === 'function') secDpStrip.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      };
      if (typeof window !== 'undefined') window.addEventListener('panel:dp-focus', S.onDpFocus);
      S.offTheme = subscribeTheme(() => {
        if (S.alive && S.sector?.view === 'quad' && (!S.wb || tabOn('sector'))) { sector.paint(S.sector); sector.applyHl(S.sector); }
      });

      const loadSector = async (force) => {
        if (!S.alive) return;
        if (!force && S.trackRaw && (Date.now() - S.trackAt < TRACK_TTL_MS)) S.sector.track = S.trackRaw;
        else {
          try {
            const d = await api.get('/api/p/sector/track');
            if (!S.alive) return;
            S.trackRaw = S.sector.track = d; S.trackAt = Date.now();
          } catch (e) { if (!S.alive) return; setNotice(status, '板块轮动读取失败：' + errText(e)); }
        }
        sector.paint(S.sector); paintEvo();
      };

      const loadSpark = async (quotes) => {
        const codes = sparkCodes(quotes);
        if (!codes.length) { S.spark = null; return; }
        if (S.spark && (Date.now() - S.sparkAt < SPARK_TTL_MS)) return;
        try {
          const d = await api.get('/api/p/sector/spark?level=INDEX&codes=' + encodeURIComponent(codes.join(',')));
          if (S.alive) { S.spark = d || null; S.sparkAt = Date.now(); }
        } catch (e) { if (S.alive) S.spark = null; }
      };

      const syncHeroShared = () => {
        if (!S.hero || !S.grid?.today) return;
        SHARED_HERO_CODES.forEach((ts) => {
          const ser = S.grid.today[ts];
          if (ser?.ok) { S.hero.aSeries[ts] = ser; if (ser.date) S.hero.aDate = ser.date; }
        });
      };

      const safeGet = (url) => api.get(url).catch((e) => ({ __error: errText(e) }));
      let bgSeq = 0;
      const load = async (force, opts = {}) => {
        if (!S.alive || S.loading) return;
        const simTick = !!opts.simTick, sameDayTick = simTick && !opts.dateChanged && !opts.revealChanged;
        if (opts.dateChanged || opts.revealChanged) {
          S.sparkAt = S.trackAt = 0; S.trackRaw = null; S.track = null; S.breadthDist = null;
          if (S.grid) indexgrid.resetForClockChange(S.grid, true);
          if (S.dpStrip) dpStrip.resetForClockChange(S.dpStrip, !!opts.dateChanged);
          if (S.hero) { S.hero.loadSeq = (S.hero.loadSeq || 0) + 1; S.hero.aSeries = Object.create(null); S.hero.aBase = Object.create(null); S.hero.aDate = S.hero.baseDate = S.hero.sigs.L = ''; hero.setAmvSummary(S.hero, null); }
        }
        if (isReplayNow() && S.breadthDist && !S.breadthDist.sim_replay) S.breadthDist = null;
        S.loading = true;
        if (force) S.html = Object.create(null);
        const errs = [];
        try {
          const res = await Promise.all([
            safeGet('/api/p/amv/live'), safeGet('/api/panic'), safeGet('/api/p/thermometer/breadth_880'),
            safeGet('/api/intraday.json'), sameDayTick ? Promise.resolve(undefined) : safeGet('/index-series?n=80'),
            safeGet('/api/p/intraday/breadth-dist'),
          ]);
          if (!S.alive) return;
          [['amv', 'AMV'], ['panic', '恐慌广度'], ['breadth', '广度880'], ['intraday', '盘中流水'], ['allA', '全A涨跌'], ['breadthDist', '涨跌分布']].forEach(([k, l], i) => {
            if (res[i] === undefined) return;
            if (res[i]?.__error) { errs.push(`${l}：${res[i].__error}`); if (k === 'breadthDist') S.breadthDist = null; } else S[k] = res[i];
          });
          if (!sameDayTick) await loadSpark(S.intraday?.market_quotes);
          if (!S.alive) return;
          render();
          setNotice(status, errs.length ? '部分数据源读取失败 —— ' + errs.join('；') : '');

          const needSector = !S.wb || tabOn('sector'), myBg = ++bgSeq;
          S.bgBusy = true;
          const bgRun = (async () => {
            try {
              const inReplay = isReplayNow();
              const pSummary = (sameDayTick && !inReplay) ? Promise.resolve(undefined) : safeGet('/summary');
              const pSector = needSector ? loadSector(force || (simTick && inReplay) || !!opts.dateChanged) : Promise.resolve();
              const needDpStrip = (!S.wb || workbench.isTabActive(S.wb, 'index')) && S.dpStrip;
              const pDpStrip = needDpStrip ? dpStrip.load(S.dpStrip, force) : Promise.resolve(null);
              await indexgrid.load(S.grid, S.intraday && S.intraday.market_quotes, force);
              if (!S.alive || myBg !== bgSeq) return;
              syncHeroShared();
              const pHero = hero.load(S.hero, { force, sharedSeries: S.grid?.today, skipGlobal: sameDayTick && !inReplay });
              const [tr] = await Promise.all([pSummary, pHero, pSector, pDpStrip]);
              if (!S.alive || myBg !== bgSeq) return;
              syncHeroShared();
              const bgErrs = errs.slice();
              if (tr !== undefined) { if (tr?.__error) bgErrs.push('板块轨迹：' + tr.__error); else { S.track = tr; if (S.hero) hero.setAmvSummary(S.hero, S.track); if (S.grid) { indexgrid.setAmvSummary(S.grid, S.track); indexgrid.paint(S.grid); } } }
              if (S.hero) { S.hero.sigs.L = ''; hero.paint(S.hero); }
              render();
              setNotice(status, bgErrs.length ? '部分数据源读取失败 —— ' + bgErrs.join('；') : '');
            } catch (e) { /* noop */ } finally { if (myBg === bgSeq) S.bgBusy = false; }
          })();
          if (simTick) await bgRun;
        } finally {
          S.loading = false;
          if (S.alive && !S.simBusy && S.simPending && S.onSimClockChange) {
            const p = S.simPending; S.simPending = null;
            Promise.resolve().then(() => { if (S.alive && S.onSimClockChange) S.onSimClockChange(p); });
          }
        }
      };
      S.load = load;

      S.onSimClockChange = async (ev) => {
        if (!S.alive) return;
        const next = { dateChanged: !!ev?.dateChanged, revealChanged: !!ev?.revealChanged };
        if (S.simBusy || S.loading) {
          S.simPending = { dateChanged: !!S.simPending?.dateChanged || next.dateChanged, revealChanged: !!S.simPending?.revealChanged || next.revealChanged };
          return;
        }
        S.simBusy = true;
        let cur = next;
        try {
          while (cur && S.alive) {
            const ss = readSimState();
            if (ss.key) { S.lastSimKey = ss.key; S.lastSimDate = ss.date; S.lastSimReveal = ss.reveal; }
            let pPen = Promise.resolve();
            if (S.penetration && S.wb && workbench.isTabActive(S.wb, 'penetration')) {
              S.penDirty = S.penDirtyDate = S.penDirtyReveal = false;
              pPen = Promise.resolve(S.penetration.syncSimClock(cur)).catch(() => {});
            } else if (S.penetration && tabOn('penetration')) {
              S.penDirty = true; if (cur.dateChanged) S.penDirtyDate = true; if (cur.revealChanged) S.penDirtyReveal = true;
            }
            await Promise.all([S.load(false, { simTick: true, ...cur }), pPen]);
            if (cur.dateChanged && S.research && tabOn('sector')) S.research.load(false);
            cur = S.simPending; S.simPending = null;
          }
        } finally { S.simBusy = false; }
      };

      const visible = () => !(typeof document !== 'undefined' && document.hidden) && !root.hidden;
      const amvRefresh = amvrefresh.createRefresher({
        api, now: () => new Date(),
        state: () => ({ alive: S.alive, loading: S.loading, visible: visible(), lv: S.amv, replay: isReplayNow() }),
        onAmv: (doc) => {
          if (!S.alive) return;
          S.amv = doc; S.html = Object.create(null); renderHead(); renderSummary();
          if (tabOn('index')) { renderHold(); if (S.grid) indexgrid.paint(S.grid); } paintEvo();
        },
        onNote: (text) => setNotice(amvNote, text),
      });
      S.amvRefresh = amvRefresh;
      S.amvTimer = setInterval(() => { amvRefresh.tick(); }, REFRESH_MS);
      S.amvTimer?.unref?.();

      await load(false);
      const ss0 = readSimState();
      S.lastSimKey = ss0.key; S.lastSimDate = ss0.date; S.lastSimReveal = ss0.reveal;
      S.offTween = registerIntradayReplayTween({ S, indexgrid, hero, syncHeroShared });
      amvRefresh.tick();
      if (typeof window !== 'undefined' && window.location) {
        import('/plugins/agent_arena/frontend/companion_overlay.js?v=0.9.2').then((m) => m?.bootCompanionOverlay?.()).catch(() => {});
      }
    },

    async unmount() {
      const S = this._it;
      if (!S) return;
      S.alive = false;
      if (S.offTween) { try { S.offTween(); } catch (e) { /* noop */ } S.offTween = null; }
      if (S.offTheme) { try { S.offTheme(); } catch (e) { /* noop */ } S.offTheme = null; }
      if (S.onDpFocus && typeof window !== 'undefined') { window.removeEventListener('panel:dp-focus', S.onDpFocus); S.onDpFocus = null; }
      if (S.amvTimer) { clearInterval(S.amvTimer); S.amvTimer = null; }
      S.amvRefresh = null;
      if (S.hero) { hero.unbind(S.hero); S.hero = null; } if (S.dpStrip) { dpStrip.unbind(S.dpStrip); S.dpStrip = null; } if (S.wb) { workbench.unbind(S.wb); S.wb = null; }
      if (S.sector) { sector.unbind(S.sector); S.sector = null; } if (S.evo) { evo.unbind(S.evo); S.evo = null; }
      if (S.research) { research.unbind(S.research); S.research = null; } if (S.grid) { indexgrid.unbind(S.grid); S.grid = null; }
      if (S.penetration) { S.penetration.destroy(); S.penetration = null; }
      S.html = Object.create(null); this._it = null;
    },

    async refresh() {
      const S = this._it;
      if (!S || !S.alive || S.loading || S.bgBusy || isReplayNow() || !inAutoRefreshWindow()) return;
      await S.load(false);
      if (S.research && S.wb && workbench.hasActivated(S.wb, 'sector')) S.research.load(false);
      if (S.penetration && S.wb && workbench.hasActivated(S.wb, 'penetration')) {
        const nowMs = Date.now();
        if (!S.penAt || (nowMs - S.penAt) >= 30000) { S.penAt = nowMs; S.penetration.load(false, { bypassLocal: true, silent: true }); }
      }
    },

    async onSimClockChange(ev) { const S = this._it; if (S?.alive && S.onSimClockChange) await S.onSimClockChange(ev); },

    onActivate() {
      const S = this._it;
      if (!S?.alive || !isReplayNow() || !S.onSimClockChange) return;
      const ss = readSimState();
      if (!ss.key || ss.key === S.lastSimKey) return;
      S.onSimClockChange({ dateChanged: !!(S.lastSimDate && ss.date && ss.date !== S.lastSimDate), revealChanged: ss.reveal !== S.lastSimReveal });
    },
  }],
};
