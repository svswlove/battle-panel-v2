// ============================================================================
// 盘中卡 · v0.2.0（Hero Dual-Stage + 核心指数 3×3 矩阵 + 标签化盘中工作台）
// ----------------------------------------------------------------------------
// 架构（docs/PANEL_V2_REDESIGN_MASTER_PLAN.md §②）：
//   · 顶部 Hero Dual-Stage：左「A股核心对照(全A/国证2000+量比/剪刀差)」 ｜ 右「美日韩外盘联动(同轴/隔夜)」，双向时间轴十字联动
//   · 中段 核心指数 3×3 矩阵：全A/国证2000 提拔至左上主对照窗后，余 9 只核心指数分时网格 / 紧凑卡双视图
//   · 底段 标签化盘中工作台：轻量摘要条 + 5 个分段 Tab（板块轨迹 / 恐慌冰点 / 盘中进化 / 个股研究 / 盘口审计）按需懒激活
//
// 契约：
//   1. 原生 ES module，零裸 hex/rgba，import 期零 DOM 副作用。
//   2. A 股分时只读 /api/p/kline/intraday/*；外盘联动只读 /global-indices；不写生产文件。
//   3. refreshEvery 20s（页面不可见时 core 跳过 tick；09:30 前 / 16:10 后 / 周末停止自动轮询）。
// ============================================================================

import { esc, errText } from './frontend/format.js';
import { injectCardCss } from './frontend/card.css.js';
import { injectResearchCss } from './frontend/research.css.js';
import { injectAuditCss } from './frontend/audit.css.js';
import * as hero from './frontend/hero.js?v=0.2.0';
import * as workbench from './frontend/workbench.js?v=0.2.0';
import * as sector from './frontend/sector.js?v=0.2.0';
import * as evo from './frontend/evo.js?v=0.2.0';
import * as research from './frontend/research.js';
import * as audit from './frontend/audit.js?v=0.2.0';
import { sessionText, turnoverHtml, turnoverChart } from './frontend/audit.js?v=0.2.0';
import * as indexgrid from './frontend/indexgrid.js?v=0.2.0';
import { injectQuotesCss } from './frontend/quotes.css.js';
import { mqHtml, sparkCodes, SPARK_TTL_MS } from './frontend/quotes.js';
import * as amvrefresh from './frontend/amvrefresh.js';
import { injectMainCss } from './frontend/css.js';
import { PANIC_CLS, panicHtml, bindPanicCursor } from './frontend/panic.js';
import { SESS_LOADING, holdHtml, breadthHtml, buildShell, paintHeadState } from './frontend/sections.js';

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
        wb: null,             // 标签化盘中工作台实例
        trackAt: 0,
        html: Object.create(null),
        el: {},
      };
      this._it = S;
      injectCardCss(document);
      injectResearchCss(document);
      injectAuditCss(document);
      injectQuotesCss(document);
      workbench.injectWorkbenchCss(document);

      const {
        div, wrap, top, badgePanic, badgeAmv, sub, status, secHero, heroHost, secPanic, secSector,
        secResearch, secQuotes, quotesBody, secTurnover, turnoverBody,
        secAudit, secHold, holdBody, secEvo, evoBody, split, sectorBody, sessLine, workbenchHost, src,
      } = buildShell(REFRESH_MS, () => { load(true); });

      // 3 段式骨架：顶部 Hero Dual-Stage → 中段 核心指数 3×3 矩阵 → 底段 标签化盘中工作台 → 来源
      split.append(secTurnover, secSector);
      wrap.append(top, status, secHero, secQuotes, workbenchHost, src);
      root.append(wrap);
      S.el = {
        top, badgePanic, badgeAmv, sub, status, secHero, heroHost,
        secPanic, sessLine, secQuotes, quotesBody,
        split, secTurnover, turnoverBody, secSector, secEvo, evoBody,
        secResearch, secHold, holdBody, secAudit, workbenchHost,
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

      // ---- 1. 顶部 Hero Dual-Stage
      S.hero = hero.createState(heroHost, { api: api });
      hero.bind(S.hero);

      // ---- 2. 中段 核心指数 3×3 矩阵
      secQuotes.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>核心指数 3×3 矩阵</b>'
        + '<span class="it-sec-n">全A(880008) 与 国证2000 已提拔至左上对照窗 · 余 9 只核心指数分时/紧凑双视图'
        + '（分时 /api/p/kline/intraday · KPI /api/intraday.json）</span>'
        + '<span class="ig-toolhost"></span></div>');
      secQuotes.append(quotesBody);
      const gridHost = div('ig-host');
      secQuotes.append(gridHost);
      S.grid = indexgrid.createState(gridHost, {
        api: api, compactEl: quotesBody,
        toolHost: secQuotes.querySelector('.ig-toolhost'),
      });
      indexgrid.bind(S.grid);

      // ---- 3. 底段工作台各子模块初始化（挂载进工作台面板，惰性激活）
      secTurnover.insertAdjacentHTML('afterbegin', '<div class="it-sec-hd"><b>两市成交额</b></div>');
      secTurnover.append(turnoverBody);

      secSector.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>板块轮动 · 当天</b>'
        + '<span class="it-sec-n">四象 / 网格 ｜ 旧页 4758-5106 同口径（超额 = 板块 amv_pct − 沪深全A）</span></div>');
      secSector.append(sectorBody);

      const pickBoard = (code) => {
        if (!code) return;
        if (S.research) research.rsSet(S.research, 'sel', code);
        if (S.wb) workbench.activateTab(S.wb, 'research');
        const sec = S.el && S.el.secResearch;
        if (sec && typeof sec.scrollIntoView === 'function') {
          sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      };

      S.sector = sector.createState(wrap, sectorBody, { pickBoard: (code) => pickBoard(code) });
      sector.bind(S.sector);
      sector.paint(S.sector);

      const invalidateTrack = () => { S.trackRaw = null; S.trackAt = 0; };
      const reloadTrack = async () => { invalidateTrack(); await loadSector(true); };
      secEvo.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>日内演化 · 活跃指数与指数贡献</b>'
        + '<span class="it-sec-n">左：活跃指数 / 六指数叠加 ｜ 右：指数贡献演变 + 板块榜 · '
        + '旧页 3689-4313 同口径（/api/p/sector/track）</span></div>');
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
        + '<span class="it-sec-n">左栏板块排名 / 中栏成分股 · 旧页 4306-4531 同口径'
        + '（/api/p/amv/research）</span></div>');
      secResearch.append(researchBody);
      S.research = research.createState(wrap, researchBody, api);
      research.bind(S.research);

      secHold.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>持仓实时状态</b>'
        + '<span class="it-sec-n">旧页 5303-5318 同口径（/api/p/amv/live；只读展示）</span></div>');
      const amvNote = div('it-src', '');
      amvNote.hidden = true;
      secHold.append(amvNote);
      secHold.append(holdBody);

      secAudit.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>审计明细</b>'
        + '<span class="it-sec-n">旧页 4718-4731 同口径 · 明细默认折叠（点标题展开）</span></div>');
      const auditBody = div('it-audit-host');
      secAudit.append(auditBody);
      S.audit = audit.createState(wrap, auditBody);
      audit.bind(S.audit);

      const renderHead = () => paintHeadState(S, PANIC_CLS, isCloseFrozen, setText);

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

      const renderPanicPanel = () => {
        setHtml(S.el.secPanic, secHead('冰点监控 · 恐慌广度', '跌停占比 / 上涨占比 / 全A中位 三项 250 日滚动分位')
          + panicHtml(S.panic, S.allA), 'panic');
        bindPanicCursor(S.el.secPanic, S.panic, S.allA, S.breadth);
        setHtml(S.el.holdBody, '<div class="it-split-hd">持仓（/api/p/amv/live · 只读）</div>'
          + holdHtml(S.amv), 'hold');
      };

      const renderAuditPanel = () => {
        setText(S.el.sessLine, S.intraday ? sessionText(S.intraday) : SESS_LOADING, 'sess');
        if (S.audit) audit.paint(S.audit, S.intraday);
      };

      const render = () => {
        setHtml(S.el.quotesBody, mqHtml(S.intraday && S.intraday.market_quotes, S.spark), 'quotes');
        renderHead();
        if (S.wb) {
          workbench.renderSummary(S.wb, {
            intraday: S.intraday, panic: S.panic, amv: S.amv, breadth: S.breadth,
          }, PANIC_CLS);
          if (workbench.hasActivated(S.wb, 'sector')) renderSectorPanel();
          if (workbench.hasActivated(S.wb, 'panic')) renderPanicPanel();
          if (workbench.hasActivated(S.wb, 'evo')) paintEvo();
          if (workbench.hasActivated(S.wb, 'audit')) renderAuditPanel();
        }
      };

      S.wb = workbench.createState(workbenchHost, {
        defaultTab: 'sector',
        panels: {
          sector: split,
          panic: [secPanic, secHold],
          evo: secEvo,
          research: secResearch,
          audit: [sessLine, secAudit],
        },
        onActivate: (tabId, info) => {
          if (!S.alive) return;
          if (tabId === 'sector') {
            renderSectorPanel();
            if (!S.trackRaw) loadSector(false);
          } else if (tabId === 'panic') {
            renderPanicPanel();
          } else if (tabId === 'evo') {
            S.evoSig = '';
            if (!S.trackRaw) loadSector(false);
            else paintEvo();
          } else if (tabId === 'research') {
            if (S.research && !S.research.busy) {
              S.research.load(!!info.firstMount && !S.research.rs);
            }
          } else if (tabId === 'audit') {
            renderAuditPanel();
          }
        },
      });
      workbench.bind(S.wb);

      // ---- 板块轮动全量轨迹（默认 tab 或 evo 激活后才拉，60s 缓存）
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
          render();
          setStatus(errs.length ? ('部分数据源读取失败 —— ' + errs.join('；')) : '');

          const needSector = !S.wb || workbench.hasActivated(S.wb, 'sector') || workbench.hasActivated(S.wb, 'evo');
          const [tr] = await Promise.all([
            api.get('/summary').catch((e) => ({ __error: errText(e) })),
            loadSpark(S.intraday && S.intraday.market_quotes),
            indexgrid.load(S.grid, S.intraday && S.intraday.market_quotes),
            hero.load(S.hero, { force, sharedSeries: S.grid && S.grid.today }),
            needSector ? loadSector(force) : Promise.resolve(),
          ]);
          if (!S.alive) return;
          if (S.hero && S.grid && S.grid.today) {
            ['000300.SH', '399006.SZ'].forEach((ts) => {
              if (!S.hero.aSeries[ts] && S.grid.today[ts] && S.grid.today[ts].ok) {
                S.hero.aSeries[ts] = S.grid.today[ts];
              }
            });
          }
          take('track', tr, '板块轨迹');
          render();
          setStatus(errs.length ? ('部分数据源读取失败 —— ' + errs.join('；')) : '');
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
            if (workbench.hasActivated(S.wb, 'panic')) {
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
      if (S.audit) audit.unbind(S.audit);
      S.audit = null;
      if (S.grid) indexgrid.unbind(S.grid);
      S.grid = null;
      S.html = Object.create(null);
      this._it = null;
    },

    async refresh() {
      const S = this._it;
      if (!S || !S.alive || S.loading) return;
      if (!inAutoRefreshWindow()) return;
      await S.load(false);
      if (S.research && S.wb && workbench.hasActivated(S.wb, 'research')) {
        S.research.load(false);
      }
    },
  }],
};
