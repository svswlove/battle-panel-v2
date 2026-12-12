// ============================================================================
// 盘中卡 · v0.2.0（顶部悬浮 3 分组导航 + 冰点置顶 + Hero 非对称双大窗 + 3×3 实时/K线双模）
// ----------------------------------------------------------------------------
// 架构：
//   · 顶部吸顶悬浮玻璃胶囊栏：切换 3 大组（指数与冰点 / 进化与研究 / 板块轨迹）+ 实时 KPI 胶囊
//   · 组 1「指数与冰点」（默认）：冰点监控置顶 → A股/美日韩非对称双大窗 → 核心指数 3×3 实时/K线双模 → 持仓
//   · 组 2「进化与研究」：日内演化（KPI 胶囊+广度条+双向贡献柱状图）+ 板块与个股研究
//   · 组 3「板块轨迹」：左窄侧栏「两市成交额」单列堆叠 + 右主舞台 2+2 紧凑玻璃「板块轮动」
//
// 契约：
//   1. 原生 ES module，零裸 hex/rgba，import 期零 DOM 副作用。
//   2. A 股分时与日 K 只读 /api/p/kline/*；外盘联动只读 /global-indices；不写生产文件。
//   3. refreshEvery 20s（页面不可见时 core 跳过 tick；09:30 前 / 16:10 后 / 周末停止自动轮询）。
// ============================================================================

import { esc, errText } from './frontend/format.js';
import { injectCardCss } from './frontend/card.css.js';
import { injectEvoCss } from './frontend/evo.css.js';
import { injectResearchCss } from './frontend/research.css.js';
import { injectTurnoverCss } from './frontend/turnover.css.js';
import * as hero from './frontend/hero.js?v=0.2.0';
import * as workbench from './frontend/workbench.js?v=0.2.0';
import * as sector from './frontend/sector.js?v=0.2.0';
import * as evo from './frontend/evo.js?v=0.2.0';
import * as research from './frontend/research.js';
import { turnoverHtml, turnoverChart } from './frontend/turnover.js';
import * as indexgrid from './frontend/indexgrid.js?v=0.2.0';
import { injectQuotesCss } from './frontend/quotes.css.js';
import { mqHtml, sparkCodes, SPARK_TTL_MS } from './frontend/quotes.js';
import * as amvrefresh from './frontend/amvrefresh.js';
import { injectMainCss } from './frontend/css.js';
import { PANIC_CLS, panicHtml, bindPanicCursor } from './frontend/panic.js';
import { holdHtml, breadthHtml, buildShell, paintHeadState } from './frontend/sections.js';

export { holdHtml };
injectMainCss();

const REFRESH_MS = 20000;
const TRACK_TTL_MS = 60000;

const AUTO_FROM_MIN = 9 * 60 + 30;    // 09:30
const AUTO_TO_MIN = 16 * 60 + 10;     // 16:10

/** 现在该不该自动取数（交易日 09:30–16:10）。now 可注入，便于单测。 */
export function inAutoRefreshWindow(now) {
  const d = (now instanceof Date) ? now : new Date();
  const wd = d.getDay();
  if (wd === 0 || wd === 6) return false;
  const m = d.getHours() * 60 + d.getMinutes();
  return m >= AUTO_FROM_MIN && m < AUTO_TO_MIN;
}

/** 收盘定格（用于卡头标注）：16:10 之后且不是周末。 */
export function isCloseFrozen(now) {
  const d = (now instanceof Date) ? now : new Date();
  const wd = d.getDay();
  if (wd === 0 || wd === 6) return false;
  return (d.getHours() * 60 + d.getMinutes()) >= AUTO_TO_MIN;
}

export default {
  cards: [{
    id: 'intraday.main',
    title: '盘中',
    slot: 'main',
    order: 15,
    refreshEvery: REFRESH_MS,

    async mount(root, ctx) {
      root.textContent = '';
      const api = ctx.api;
      const S = {
        ctx: ctx,
        root: root,
        api: api,
        alive: true,
        loading: false,
        amv: null,
        panic: null,
        breadth: null,
        track: null,
        trackRaw: null,
        intraday: null,       // /api/intraday.json 原样
        allA: null,           // /index-series
        spark: null,          // /api/p/sector/spark
        sparkAt: 0,
        hero: null,           // Hero Dual-Stage 实例
        grid: null,           // 核心指数 3×3 矩阵实例
        wb: null,             // 顶部悬浮 3 分组工作台实例
        trackAt: 0,
        html: Object.create(null),
        el: {},
      };
      this._it = S;
      injectCardCss(document);
      injectEvoCss(document);
      injectResearchCss(document);
      injectTurnoverCss(document);
      injectQuotesCss(document);
      workbench.injectWorkbenchCss(document);

      const {
        div, wrap, top, badgePanic, badgeAmv, sub, status, secHero, heroHost, secPanic, secSector,
        secResearch, secQuotes, quotesBody, secTurnover, turnoverBody,
        secHold, holdBody, secEvo, evoBody, sectorBody, workbenchHost, src,
      } = buildShell(REFRESH_MS, () => { load(true); });

      wrap.append(top, status, workbenchHost, src);
      root.append(wrap);
      S.el = {
        top, badgePanic, badgeAmv, sub, status, secHero, heroHost,
        secPanic, secQuotes, quotesBody,
        secTurnover, turnoverBody, secSector, secEvo, evoBody,
        secResearch, secHold, holdBody, workbenchHost,
      };

      const setHtml = (el, html, key) => {
        if (!el) return;
        if (S.html[key] === html) return;
        S.html[key] = html;
        el.innerHTML = html;
      };
      const setText = (el, text, key) => {
        if (!el) return;
        if (S.html[key] === text) return;
        S.html[key] = text;
        el.textContent = text;
      };
      const setStatus = (text) => {
        const el = S.el.status;
        if (!el) return;
        if (!text) { el.hidden = true; el.textContent = ''; return; }
        el.hidden = false;
        el.textContent = text;
      };
      const secHead = (name, note) => '<div class="it-sec-hd"><b>' + esc(name) + '</b>'
        + (note ? '<span class="it-sec-n">' + esc(note) + '</span>' : '') + '</div>';

      // ---- 组 1：指数与冰点（冰点置顶 → Hero 双大窗 → 3×3 矩阵 → 持仓）
      S.hero = hero.createState(heroHost, { api: api });
      hero.bind(S.hero);

      secQuotes.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>核心指数 3×3 矩阵</b>'
        + '<span class="it-sec-n">9 只核心指数实时分时 / 日K 55根双模（点击直达 K 线并带入 9 指数池）</span>'
        + '<span class="ig-toolhost"></span></div>');
      secQuotes.append(quotesBody);
      const gridHost = div('ig-host');
      secQuotes.append(gridHost);
      S.grid = indexgrid.createState(gridHost, {
        api: api, compactEl: quotesBody,
        toolHost: secQuotes.querySelector('.ig-toolhost'),
      });
      indexgrid.bind(S.grid);

      secHold.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>持仓实时状态</b>'
        + '<span class="it-sec-n">只读展示（/api/p/amv/live）</span></div>');
      const amvNote = div('it-src', '');
      amvNote.hidden = true;
      secHold.append(amvNote);
      secHold.append(holdBody);

      // ---- 组 2：进化与研究（盘中进化 + 板块与个股研究）
      const pickBoard = (code) => {
        if (!code) return;
        if (S.research) research.rsSet(S.research, 'sel', code);
        if (S.wb) workbench.activateTab(S.wb, 'evo');
        const sec = S.el && S.el.secResearch;
        if (sec && typeof sec.scrollIntoView === 'function') {
          sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      };

      const invalidateTrack = () => { S.trackRaw = null; S.trackAt = 0; };
      const reloadTrack = async () => { invalidateTrack(); await loadSector(true); };
      secEvo.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>日内演化 · 活跃指数与指数贡献</b>'
        + '<span class="it-sec-n">左：活跃指数 ｜ 右：双向贡献柱状图（/api/p/sector/track）</span></div>');
      secEvo.append(evoBody);
      S.evo = evo.createState(wrap, evoBody, {
        api: api,
        track: () => S.trackRaw,
        reloadTrack: reloadTrack,
        summary: () => S.track,
        pickBoard: pickBoard,
      });
      evo.bind(S.evo);
      evo.paint(S.evo);

      const paintEvo = () => {
        if (!S.evo || !S.alive) return;
        if (S.wb && !workbench.hasActivated(S.wb, 'evo')) return;
        if (S.evo.drag || S.evo.rangeDrag) return;
        const sig = [S.trackAt, (S.amv && S.amv.asof) || ''].join('|');
        if (sig === S.evoSig) return;
        S.evoSig = sig;
        evo.paint(S.evo);
      };

      const researchBody = div('rs-wrap-host');
      secResearch.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>板块与个股研究</b>'
        + '<span class="it-sec-n">左栏板块排名 / 中栏成分股（/api/p/amv/research）</span></div>');
      secResearch.append(researchBody);
      S.research = research.createState(wrap, researchBody, api);
      research.bind(S.research);

      // ---- 组 3：板块轨迹（左窄侧栏两市成交额 + 右主舞台板块轮动，工具条置顶无占位标题）
      secTurnover.insertAdjacentHTML('afterbegin', '<div class="it-sec-hd"><b>两市成交额</b></div>');
      secTurnover.append(turnoverBody);

      secSector.append(sectorBody);
      S.sector = sector.createState(wrap, sectorBody, { pickBoard: (code) => pickBoard(code) });
      sector.bind(S.sector);
      sector.paint(S.sector);
      const sectorSplit = div('it-sector-split');
      sectorSplit.append(secTurnover, secSector);

      const renderHead = () => paintHeadState(S, PANIC_CLS, isCloseFrozen, setText);

      const renderIndexPanel = () => {
        setHtml(S.el.secPanic, secHead('冰点监控 · 恐慌广度', '跌停占比 / 上涨占比 / 全A中位 三项 250 日滚动分位')
          + panicHtml(S.panic, S.allA), 'panic');
        bindPanicCursor(S.el.secPanic, S.panic, S.allA, S.breadth);
        setHtml(S.el.holdBody, '<div class="it-split-hd">持仓（/api/p/amv/live · 只读）</div>'
          + holdHtml(S.amv), 'hold');
      };

      const renderSectorPanel = () => {
        if (S.el.turnoverBody) {
          const to = (S.intraday && S.intraday.market_turnover) || {};
          setHtml(S.el.turnoverBody, turnoverHtml(to, S.breadth, {
            chart: turnoverChart(to),
            breadth: breadthHtml(S.breadth),
          }), 'turnover');
        }
        if (S.sector) sector.paint(S.sector);
      };

      const render = () => {
        setHtml(S.el.quotesBody, mqHtml(S.intraday && S.intraday.market_quotes, S.spark), 'quotes');
        renderHead();
        if (S.wb) {
          workbench.renderSummary(S.wb, {
            intraday: S.intraday, panic: S.panic, amv: S.amv, breadth: S.breadth,
          }, PANIC_CLS);
          if (workbench.hasActivated(S.wb, 'index')) renderIndexPanel();
          if (workbench.hasActivated(S.wb, 'evo')) paintEvo();
          if (workbench.hasActivated(S.wb, 'sector')) renderSectorPanel();
        }
      };

      S.wb = workbench.createState(workbenchHost, {
        defaultTab: 'index',
        panels: {
          index: [secPanic, secHero, secQuotes, secHold],
          evo: [secEvo, secResearch],
          sector: [sectorSplit],
        },
        onActivate: (tabId, info) => {
          if (!S.alive) return;
          if (tabId === 'index') {
            renderIndexPanel();
          } else if (tabId === 'evo') {
            S.evoSig = '';
            if (!S.trackRaw) loadSector(false);
            else paintEvo();
            if (S.research && !S.research.busy) {
              S.research.load(!!info.firstMount && !S.research.rs);
            }
          } else if (tabId === 'sector') {
            renderSectorPanel();
            if (!S.trackRaw) loadSector(false);
          }
        },
      });
      workbench.bind(S.wb);

      const loadSector = async (force) => {
        if (!S.alive) return;
        if (!force && S.trackRaw && (Date.now() - S.trackAt < TRACK_TTL_MS)) {
          S.sector.track = S.trackRaw;
          sector.paint(S.sector);
          paintEvo();
          return;
        }
        try {
          const d = await api.get('/api/p/sector/track');
          if (!S.alive) return;
          S.trackRaw = d;
          S.trackAt = Date.now();
          S.sector.track = d;
          sector.paint(S.sector);
          paintEvo();
        } catch (e) {
          if (!S.alive) return;
          setStatus('板块轮动读取失败：' + errText(e));
          sector.paint(S.sector);
          paintEvo();
        }
      };

      const loadSpark = async (quotes) => {
        const codes = sparkCodes(quotes);
        if (!codes.length) { S.spark = null; return; }
        if (S.spark && (Date.now() - S.sparkAt < SPARK_TTL_MS)) return;
        try {
          const d = await api.get('/api/p/sector/spark?level=INDEX&codes=' + encodeURIComponent(codes.join(',')));
          if (!S.alive) return;
          S.spark = d || null;
          S.sparkAt = Date.now();
        } catch (e) {
          if (!S.alive) return;
          S.spark = null;
        }
      };

      let bgSeq = 0;
      const load = async (force) => {
        if (!S.alive || S.loading) return;
        S.loading = true;
        if (force) S.html = Object.create(null);
        const errs = [];
        const take = (slot, data, label) => {
          if (data && data.__error) { errs.push(label + '：' + data.__error); return; }
          S[slot] = data;
        };
        try {
          const [lv, pn, br, it, ia] = await Promise.all([
            api.get('/api/p/amv/live').catch((e) => ({ __error: errText(e) })),
            api.get('/api/panic').catch((e) => ({ __error: errText(e) })),
            api.get('/api/p/thermometer/breadth_880').catch((e) => ({ __error: errText(e) })),
            api.get('/api/intraday.json').catch((e) => ({ __error: errText(e) })),
            api.get('/index-series?n=80').catch((e) => ({ __error: errText(e) })),
          ]);
          if (!S.alive) return;
          take('amv', lv, 'AMV');
          take('panic', pn, '恐慌广度');
          take('breadth', br, '广度880');
          take('intraday', it, '盘中流水');
          take('allA', ia, '全A涨跌');
          await Promise.all([
            loadSpark(S.intraday && S.intraday.market_quotes),
          ]);
          if (!S.alive) return;
          render();
          setStatus(errs.length ? ('部分数据源读取失败 —— ' + errs.join('；')) : '');

          const needSector = !S.wb || workbench.hasActivated(S.wb, 'sector') || workbench.hasActivated(S.wb, 'evo');
          const myBg = ++bgSeq;
          S.bgBusy = true;
          const pSummary = api.get('/summary').catch((e) => ({ __error: errText(e) }));
          const pGrid = indexgrid.load(S.grid, S.intraday && S.intraday.market_quotes);
          const pHero = hero.load(S.hero, { force, sharedSeries: S.grid && S.grid.today });
          const pSector = needSector ? loadSector(force) : Promise.resolve();
          Promise.all([pSummary, pGrid, pHero, pSector]).then(([tr]) => {
            if (!S.alive || myBg !== bgSeq) return;
            if (S.hero && S.grid && S.grid.today) {
              ['000016.SH', '000300.SH', '000905.SH', '399006.SZ', '000688.SH'].forEach((ts) => {
                if (!S.hero.aSeries[ts] && S.grid.today[ts] && S.grid.today[ts].ok) {
                  S.hero.aSeries[ts] = S.grid.today[ts];
                }
              });
            }
            const bgErrs = errs.slice();
            if (tr && tr.__error) bgErrs.push('板块轨迹：' + tr.__error);
            else S.track = tr;
            render();
            setStatus(bgErrs.length ? ('部分数据源读取失败 —— ' + bgErrs.join('；')) : '');
          }).catch(() => {}).finally(() => {
            if (myBg === bgSeq) S.bgBusy = false;
          });
        } finally {
          S.loading = false;
        }
      };
      S.load = load;

      const visible = () => !(typeof document !== 'undefined' && document.hidden);
      const amvRefresh = amvrefresh.createRefresher({
        api: api,
        now: () => new Date(),
        state: () => ({ alive: S.alive, loading: S.loading, visible: visible(), lv: S.amv }),
        onAmv: (doc) => {
          if (!S.alive) return;
          S.amv = doc;
          S.html = Object.create(null);
          renderHead();
          if (S.wb) {
            workbench.renderSummary(S.wb, {
              intraday: S.intraday, panic: S.panic, amv: S.amv, breadth: S.breadth,
            }, PANIC_CLS);
            if (workbench.hasActivated(S.wb, 'index')) {
              setHtml(S.el.holdBody, '<div class="it-split-hd">持仓（/api/p/amv/live · 只读）</div>'
                + holdHtml(S.amv), 'hold');
            }
          }
          paintEvo();
        },
        onNote: (text) => {
          const el = amvNote;
          if (!el) return;
          if (!text) { el.hidden = true; el.textContent = ''; return; }
          el.hidden = false;
          el.textContent = text;
        },
      });
      S.amvRefresh = amvRefresh;
      S.amvTimer = setInterval(() => { amvRefresh.tick(); }, REFRESH_MS);
      if (S.amvTimer && typeof S.amvTimer.unref === 'function') S.amvTimer.unref();

      await load(false);
      amvRefresh.tick();
    },

    async unmount() {
      const S = this._it;
      if (!S) return;
      S.alive = false;
      if (S.amvTimer) { clearInterval(S.amvTimer); S.amvTimer = null; }
      S.amvRefresh = null;
      if (S.hero) hero.unbind(S.hero);
      S.hero = null;
      if (S.wb) workbench.unbind(S.wb);
      S.wb = null;
      if (S.sector) sector.unbind(S.sector);
      S.sector = null;
      if (S.evo) evo.unbind(S.evo);
      S.evo = null;
      if (S.research) research.unbind(S.research);
      S.research = null;
      if (S.grid) indexgrid.unbind(S.grid);
      S.grid = null;
      S.html = Object.create(null);
      this._it = null;
    },

    async refresh() {
      const S = this._it;
      if (!S || !S.alive || S.loading || S.bgBusy) return;
      if (!inAutoRefreshWindow()) return;
      await S.load(false);
      if (S.research && S.wb && workbench.hasActivated(S.wb, 'evo')) {
        S.research.load(false);
      }
    },
  }],
};
