// 盘中卡 · v0.2.0（4 分组导航：指数与冰点 / 板块轨迹 / 进化与研究 / 龙队穿透）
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

export { holdHtml };
injectMainCss();

const REFRESH_MS = 20000;
const TRACK_TTL_MS = 60000;
const AUTO_FROM_MIN = 570, AUTO_TO_MIN = 970;
const SHARED_HERO_CODES = ['000016.SH', '000300.SH', '000905.SH', '399006.SZ', '000688.SH'];

const simShell = () => (typeof window !== 'undefined' ? window.__v2SimShell : null);
const isReplayNow = () => {
  try { const sh = simShell(); return !!(sh && typeof sh.isReplay === 'function' && sh.isReplay()); }
  catch (e) { return false; }
};
const readSimState = () => {
  try {
    const sh = simShell();
    const s = sh && typeof sh.isReplay === 'function' && sh.isReplay() && typeof sh.getSession === 'function' ? sh.getSession() : null;
    if (!s) return { key: '', date: '', reveal: false };
    const date = String(s.as_of_date || ''), rev = !!s.reveal;
    return { key: date + '|' + String(s.as_of_time || '') + '|' + (rev ? 1 : 0), date, reveal: rev };
  } catch (e) { return { key: '', date: '', reveal: false }; }
};

const dayMin = (now) => {
  const d = (now instanceof Date) ? now : new Date();
  const wd = d.getDay();
  return (wd === 0 || wd === 6) ? -1 : d.getHours() * 60 + d.getMinutes();
};
export const inAutoRefreshWindow = (now) => { const m = dayMin(now); return m >= AUTO_FROM_MIN && m < AUTO_TO_MIN; };
export const isCloseFrozen = (now) => dayMin(now) >= AUTO_TO_MIN;

export default {
  cards: [{
    id: 'intraday.main', title: '盘中', slot: 'main', order: 15, refreshEvery: REFRESH_MS,

    async mount(root, ctx) {
      root.textContent = '';
      const api = ctx.api;
      const S = {
        ctx, root, api, alive: true, loading: false,
        amv: null, panic: null, breadth: null, track: null, trackRaw: null,
        intraday: null, allA: null, spark: null, sparkAt: 0, trackAt: 0,
        hero: null, grid: null, wb: null, penetration: null, offTheme: null,
        simBusy: false, simPending: null, penDirty: false, penDirtyDate: false, penDirtyReveal: false,
        lastSimKey: '', lastSimDate: '', lastSimReveal: false, html: Object.create(null), el: {},
      };
      this._it = S;
      injectCardCss(document); injectEvoCss(document); injectResearchCss(document);
      injectTurnoverCss(document); injectQuotesCss(document); workbench.injectWorkbenchCss(document);

      const sh = buildShell(REFRESH_MS, () => {
        load(true);
        if (S.penetration && tabOn('penetration')) S.penetration.refresh();
      });
      const { div, wrap, top, status, workbenchHost, src, secHero, heroHost, secPanic, secSector,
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
      const secHead = (name, note, extra = '') => '<div class="it-sec-hd"><b>' + esc(name) + '</b>'
        + (note ? '<span class="it-sec-n">' + esc(note) + '</span>' : '') + extra + '</div>';
      const mountSec = (sec, name, note, extra, ...kids) => {
        sec.insertAdjacentHTML('afterbegin', secHead(name, note, extra));
        sec.append(...kids);
      };

      // 组 1：指数与冰点
      S.hero = hero.createState(heroHost, { api });
      hero.bind(S.hero);
      const gridHost = div('ig-host');
      mountSec(secQuotes, '核心指数 3×3 矩阵',
        '9 只核心指数实时分时 / 日K 55根双模（点击直达 K 线并带入 9 指数池）',
        '<span class="ig-toolhost"></span>', quotesBody, gridHost);
      S.grid = indexgrid.createState(gridHost, {
        api, compactEl: quotesBody, toolHost: secQuotes.querySelector('.ig-toolhost'),
      });
      indexgrid.bind(S.grid);
      const amvNote = div('it-src', ''); amvNote.hidden = true;
      mountSec(secHold, '持仓实时状态', '只读展示（/api/p/amv/live）', '', amvNote, holdBody);

      // 组 2：进化与研究
      const pickBoard = (code) => {
        if (!code) return;
        if (S.research) research.rsSet(S.research, 'sel', code);
        if (S.wb) workbench.activateTab(S.wb, 'evo');
        const sec = S.el && S.el.secResearch;
        if (sec && typeof sec.scrollIntoView === 'function') sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
      };
      const invalidateTrack = () => { S.trackRaw = null; S.trackAt = 0; };
      const reloadTrack = async () => { invalidateTrack(); await loadSector(true); };
      mountSec(secEvo, '日内演化 · 活跃指数与指数贡献', '左：活跃指数 ｜ 右：双向贡献柱状图（/api/p/sector/track）', '', evoBody);
      S.evo = evo.createState(wrap, evoBody, { api, track: () => S.trackRaw, reloadTrack, summary: () => S.track, pickBoard: pickBoard });
      evo.bind(S.evo); evo.paint(S.evo);

      const paintEvo = () => {
        if (!S.evo || !S.alive || (S.wb && !tabOn('evo')) || S.evo.drag || S.evo.rangeDrag) return;
        const sig = S.trackAt + '|' + ((S.amv && S.amv.asof) || '');
        if (sig === S.evoSig) return;
        S.evoSig = sig;
        evo.paint(S.evo);
      };

      const researchBody = div('rs-wrap-host');
      mountSec(secResearch, '板块与个股研究', '左栏板块排名 / 中栏成分股（/api/p/amv/research）', '', researchBody);
      S.research = research.createState(wrap, researchBody, api);
      research.bind(S.research);

      // 组 3：板块轨迹 + 组 4：龙队穿透
      mountSec(secTurnover, '两市成交额', '', '', turnoverBody);
      secSector.append(sectorBody);
      S.sector = sector.createState(wrap, sectorBody, { pickBoard });
      sector.bind(S.sector); sector.paint(S.sector);
      const sectorSplit = div('it-sector-split'); sectorSplit.append(secTurnover, secSector);
      S.penetration = createDragonPenetration(penetrationHost, { api, mode: 'intraday' });

      const renderHead = () => paintHeadState(S, PANIC_CLS, isCloseFrozen, setText);
      const renderSummary = () => S.wb && workbench.renderSummary(S.wb, {
        intraday: S.intraday, panic: S.panic, amv: S.amv, breadth: S.breadth,
      }, PANIC_CLS);
      const renderHold = () => setHtml(holdBody, '<div class="it-split-hd">持仓（/api/p/amv/live · 只读）</div>' + holdHtml(S.amv), 'hold');
      const renderIndexPanel = () => {
        setHtml(secPanic, secHead('冰点监控 · 恐慌广度', '跌停占比 / 上涨占比 / 全A中位 三项 250 日滚动分位') + panicHtml(S.panic, S.allA), 'panic');
        bindPanicCursor(secPanic, S.panic, S.allA, S.breadth);
        renderHold();
      };
      const renderSectorPanel = () => {
        const to = (S.intraday && S.intraday.market_turnover) || {};
        setHtml(turnoverBody, turnoverHtml(to, S.breadth, { chart: turnoverChart(to), breadth: breadthHtml(S.breadth) }), 'turnover');
        if (S.sector) sector.paint(S.sector);
      };
      const render = () => {
        setHtml(quotesBody, mqHtml(S.intraday && S.intraday.market_quotes, S.spark), 'quotes');
        renderHead();
        if (!S.wb) return;
        renderSummary();
        if (tabOn('index')) renderIndexPanel();
        if (tabOn('evo')) paintEvo();
        if (tabOn('sector')) renderSectorPanel();
      };

      const penJump = (ctx && ctx.args && ctx.args.tab === 'penetration') ? ctx.args : null;
      S.wb = workbench.createState(workbenchHost, {
        defaultTab: penJump ? 'penetration' : 'index',
        panels: { index: [secPanic, secHero, secQuotes, secHold], evo: [secEvo, secResearch], sector: [sectorSplit], penetration: [secPenetration] },
        onActivate: (tabId, info) => {
          if (!S.alive) return;
          if (tabId === 'index') renderIndexPanel();
          else if (tabId === 'evo') {
            S.evoSig = '';
            if (!S.trackRaw) loadSector(false); else paintEvo();
            if (S.research && !S.research.busy) S.research.load(!!info.firstMount && !S.research.rs);
          } else if (tabId === 'sector') {
            renderSectorPanel();
            if (!S.trackRaw) loadSector(false);
          } else if (tabId === 'penetration' && S.penetration) {
            if (penJump && !S.penJumpDone && typeof S.penetration.focusIntraday === 'function') {
              S.penJumpDone = true;
              S.penetration.focusIntraday(penJump.jumpIdx || '', penJump.jumpSlot);
            } else if (S.penDirty || S.penDirtyDate || S.penDirtyReveal) {
              const ev = { dateChanged: !!S.penDirtyDate, revealChanged: !!S.penDirtyReveal };
              S.penDirty = S.penDirtyDate = S.penDirtyReveal = false;
              S.penetration.syncSimClock(ev);
            } else S.penetration.load(false);
          }
        },
      });
      workbench.bind(S.wb);
      S.onDpFocus = (ev) => {
        if (!S.alive || !S.wb) return;
        const d = (ev && ev.detail) || {};
        workbench.activateTab(S.wb, 'penetration');
        if (S.penetration && typeof S.penetration.focusIntraday === 'function') S.penetration.focusIntraday(d.idxId || '', d.slotIdx);
      };
      if (typeof window !== 'undefined') window.addEventListener('panel:dp-focus', S.onDpFocus);

      S.offTheme = subscribeTheme(() => {
        if (!S.alive || !S.sector || S.sector.view !== 'quad' || (S.wb && !tabOn('sector'))) return;
        sector.paint(S.sector); sector.applyHl(S.sector);
      });

      const loadSector = async (force) => {
        if (!S.alive) return;
        if (!force && S.trackRaw && (Date.now() - S.trackAt < TRACK_TTL_MS)) {
          S.sector.track = S.trackRaw;
        } else {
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
          if (!S.alive) return;
          S.spark = d || null; S.sparkAt = Date.now();
        } catch (e) { if (S.alive) S.spark = null; }
      };

      const syncHeroShared = () => {
        if (!S.hero || !S.grid || !S.grid.today) return;
        SHARED_HERO_CODES.forEach((ts) => {
          const ser = S.grid.today[ts];
          if (ser && ser.ok) { S.hero.aSeries[ts] = ser; if (ser.date) S.hero.aDate = ser.date; }
        });
      };

      const safeGet = (url) => api.get(url).catch((e) => ({ __error: errText(e) }));
      let bgSeq = 0;
      const load = async (force, opts = {}) => {
        if (!S.alive || S.loading) return;
        const simTick = !!opts.simTick, sameDayTick = simTick && !opts.dateChanged && !opts.revealChanged;
        if (opts.dateChanged || opts.revealChanged) {
          S.sparkAt = S.trackAt = 0; S.trackRaw = null;
          if (S.grid) indexgrid.resetForClockChange(S.grid, true);
          if (S.hero) {
            S.hero.loadSeq = (S.hero.loadSeq || 0) + 1;
            S.hero.aSeries = Object.create(null); S.hero.aBase = Object.create(null);
            S.hero.aDate = S.hero.baseDate = S.hero.sigs.L = '';
          }
        }
        S.loading = true;
        if (force) S.html = Object.create(null);
        const errs = [];
        try {
          const res = await Promise.all([
            safeGet('/api/p/amv/live'), safeGet('/api/panic'), safeGet('/api/p/thermometer/breadth_880'),
            safeGet('/api/intraday.json'), sameDayTick ? Promise.resolve(undefined) : safeGet('/index-series?n=80'),
          ]);
          if (!S.alive) return;
          [['amv', 'AMV'], ['panic', '恐慌广度'], ['breadth', '广度880'], ['intraday', '盘中流水'], ['allA', '全A涨跌']].forEach(([k, l], i) => {
            if (res[i] === undefined) return;
            if (res[i] && res[i].__error) errs.push(l + '：' + res[i].__error); else S[k] = res[i];
          });
          if (!sameDayTick) await loadSpark(S.intraday && S.intraday.market_quotes);
          if (!S.alive) return;
          render();
          setNotice(status, errs.length ? '部分数据源读取失败 —— ' + errs.join('；') : '');

          const needSector = !S.wb || tabOn('sector') || tabOn('evo');
          const myBg = ++bgSeq; S.bgBusy = true;
          const bgRun = (async () => {
            try {
              const inReplay = isReplayNow();
              const pSummary = (sameDayTick && !inReplay) ? Promise.resolve(undefined) : safeGet('/summary');
              const pSector = needSector ? loadSector(force || (simTick && inReplay) || !!opts.dateChanged) : Promise.resolve();
              await indexgrid.load(S.grid, S.intraday && S.intraday.market_quotes);
              if (!S.alive || myBg !== bgSeq) return;
              syncHeroShared();
              const pHero = hero.load(S.hero, { force, sharedSeries: S.grid && S.grid.today, skipGlobal: sameDayTick && !inReplay });
              const [tr] = await Promise.all([pSummary, pHero, pSector]);
              if (!S.alive || myBg !== bgSeq) return;
              syncHeroShared();
              if (S.hero) { S.hero.sigs.L = ''; hero.paint(S.hero); }
              const bgErrs = errs.slice();
              if (tr !== undefined) { if (tr && tr.__error) bgErrs.push('板块轨迹：' + tr.__error); else S.track = tr; }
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
        const next = { dateChanged: !!(ev && ev.dateChanged), revealChanged: !!(ev && ev.revealChanged) };
        if (S.simBusy || S.loading) {
          S.simPending = {
            dateChanged: !!(S.simPending && S.simPending.dateChanged) || next.dateChanged,
            revealChanged: !!(S.simPending && S.simPending.revealChanged) || next.revealChanged,
          };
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
              S.penDirty = true;
              if (cur.dateChanged) S.penDirtyDate = true;
              if (cur.revealChanged) S.penDirtyReveal = true;
            }
            await Promise.all([S.load(false, { simTick: true, ...cur }), pPen]);
            if (cur.dateChanged && S.research && tabOn('evo')) S.research.load(false);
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
          S.amv = doc; S.html = Object.create(null);
          renderHead(); renderSummary();
          if (tabOn('index')) renderHold();
          paintEvo();
        },
        onNote: (text) => setNotice(amvNote, text),
      });
      S.amvRefresh = amvRefresh;
      S.amvTimer = setInterval(() => { amvRefresh.tick(); }, REFRESH_MS);
      if (S.amvTimer && typeof S.amvTimer.unref === 'function') S.amvTimer.unref();

      await load(false);
      const ss0 = readSimState();
      S.lastSimKey = ss0.key; S.lastSimDate = ss0.date; S.lastSimReveal = ss0.reveal;
      amvRefresh.tick();
    },

    async unmount() {
      const S = this._it;
      if (!S) return;
      S.alive = false;
      if (S.offTheme) { try { S.offTheme(); } catch (e) { /* noop */ } S.offTheme = null; }
      if (S.onDpFocus && typeof window !== 'undefined') { window.removeEventListener('panel:dp-focus', S.onDpFocus); S.onDpFocus = null; }
      if (S.amvTimer) { clearInterval(S.amvTimer); S.amvTimer = null; }
      S.amvRefresh = null;
      if (S.hero) { hero.unbind(S.hero); S.hero = null; }
      if (S.wb) { workbench.unbind(S.wb); S.wb = null; }
      if (S.sector) { sector.unbind(S.sector); S.sector = null; }
      if (S.evo) { evo.unbind(S.evo); S.evo = null; }
      if (S.research) { research.unbind(S.research); S.research = null; }
      if (S.grid) { indexgrid.unbind(S.grid); S.grid = null; }
      if (S.penetration) { S.penetration.destroy(); S.penetration = null; }
      S.html = Object.create(null);
      this._it = null;
    },

    async refresh() {
      const S = this._it;
      if (!S || !S.alive || S.loading || S.bgBusy || isReplayNow() || !inAutoRefreshWindow()) return;
      await S.load(false);
      if (S.research && S.wb && workbench.hasActivated(S.wb, 'evo')) S.research.load(false);
      if (S.penetration && S.wb && workbench.hasActivated(S.wb, 'penetration')) {
        const nowMs = Date.now();
        if (!S.penAt || (nowMs - S.penAt) >= 30000) { S.penAt = nowMs; S.penetration.refresh(); }
      }
    },

    async onSimClockChange(ev) {
      const S = this._it;
      if (S && S.alive && S.onSimClockChange) await S.onSimClockChange(ev);
    },

    onActivate() {
      const S = this._it;
      if (!S || !S.alive || !isReplayNow() || !S.onSimClockChange) return;
      const ss = readSimState();
      if (!ss.key || ss.key === S.lastSimKey) return;
      S.onSimClockChange({
        dateChanged: !!(S.lastSimDate && ss.date && ss.date !== S.lastSimDate),
        revealChanged: ss.reveal !== S.lastSimReveal,
      });
    },
  }],
};
