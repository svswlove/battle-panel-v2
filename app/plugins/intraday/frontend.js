// ============================================================================
// 盘中卡 · v0.1.0（docs/task_R1_intraday.md）
// ----------------------------------------------------------------------------
// 行为基准 = 旧端 engine/web/index.html 的「盘中」Tab：
//   · 冰点监控（4634 _panicCardHtml / 4601 _panicChart / 4567 loadPanic）
//   · AMV 实时摘要（5286 _amvLine / 5300 _amvStamp / 5318 _amvHoldHtml / 5328 loadAmvLive）
//   · 广度 880（5162 _br880CardHtml / 5159 loadBreadth880）
//   · 板块轨迹摘要（433 _stSnaps 时段过滤 / 4906 _stVal 的 rel 口径 / 5080 四象外的榜）
//   · 盘中脉冲（6009 watchPaintLiveSector：当日 amv_pct 轨迹 + 末值）
//
// 契约（docs/CONTRACT.md §5 / docs/intraday_contract.md）：
//   1. 原生 ES module，零 import、零构建；只操作自己的 root。
//   2. 数据只走 ctx.api.get：四个既有 root 端点用绝对 `/api/...` 路径，
//      本插件自己的摘要端点用相对 `/summary`（shell 拼 /api/p/intraday）。
//   3. 颜色一律 themes.css 语义 token，本文件零裸 hex；零写盘、零子进程。
//   4. refreshEvery 20s：盘中块都是分钟级数据，页面不可见时 core 跳过 tick。
//   5. 板块轨迹**只消费服务端摘要**（/summary），不拉 2.7MB 全量
//      —— 全量渲染是旧端盘中 Tab 最重的一笔负载，本卡刻意不继承。
// ============================================================================

import { esc, num, pct, pp, clsIt as cls, code6, errText, fmtAmount, dShort } from './frontend/format.js';
import { injectCardCss } from './frontend/card.css.js';
import { injectResearchCss } from './frontend/research.css.js';
import { injectAuditCss } from './frontend/audit.css.js';
import * as sector from './frontend/sector.js?v=0.1.7';
import * as evo from './frontend/evo.js?v=0.1.7';
import * as research from './frontend/research.js';
import * as audit from './frontend/audit.js?v=0.1.7';
import { sessionText, turnoverHtml, turnoverChart } from './frontend/audit.js?v=0.1.7';
// 指数同屏对比（2026-12-05，v0.1.8）：第 7 节由「只有点位」升级为「分时网格 / 紧凑卡」双视图。
// 模块自管自己的 DOM 与取数（分时只读 kline 的口径），frontend.js 只负责建宿主、给 api、给码表。
import * as indexgrid from './frontend/indexgrid.js?v=0.1.9';
import { injectQuotesCss } from './frontend/quotes.css.js';
import { mqHtml, sparkCodes, SPARK_TTL_MS } from './frontend/quotes.js';
// AMV 预测实时源（2026-10-27）：旧设计就是按需刷新 —— `POST /api/amv_refresh` →
// core ops_run → `amv_live.run_once(publish=True)`，不新增常驻。本卡只负责「何时该 POST 一次」。
import * as amvrefresh from './frontend/amvrefresh.js';
import { injectMainCss } from './frontend/css.js';
import { PANIC_CLS, panicHtml, bindPanicCursor } from './frontend/panic.js';
import { holdHtml, breadthHtml, buildShell, paintHeadState } from './frontend/sections.js';
export { holdHtml };
injectMainCss();

const REFRESH_MS = 20000;
// 板块轨迹（/api/sector_track.json，当日 235 快照 × 90 板块 ≈ 2.7MB）单独给 60s 缓存：
// 采样本身就是 60s，按卡片 20s 节奏重拉纯浪费带宽与解析。旧页 loadSectorTrack 用的是 20s，
// 但那是整页 3s 重渲逼出来的；卡片没有这个约束，故按采样周期取整。
const TRACK_TTL_MS = 60000;

const PULSE_TOP = 3;          // 盘中脉冲默认取领先 3 + 落后 3
const PULSE_MAX = 8;          // 钉住上限（防一次拉太多码）

// 自动取数窗口（2026-10-28 N20261027-234539-35）：
//   09:30 前（盘前）/ 16:10 后（收盘自动取数已完成）/ 周末，一律不自动取数——
//   数据已定格，20s 一拍只会反复拉 2.88MB 全量轨迹 + 重读 10MB 轨迹文件，
//   也就是主人感受到的「每次打开都要等一会儿」。首挂载仍取一次；要最新数据点右上角「刷新」。
const AUTO_FROM_MIN = 9 * 60 + 30;    // 09:30
const AUTO_TO_MIN = 16 * 60 + 10;     // 16:10（收盘取数之后）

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

// ---------------------------------------------------------------- 卡片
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
        pulse: null,          // { codes: [], map: {} }
        intraday: null,       // /api/intraday.json 原样（会话行 + 成交额对比 + 审计明细 + 实时行情数据源）
        allA: null,           // /index-series：全A 880008 日涨跌（冰点卡背景层，标注 58）
        spark: null,          // /api/sector_spark.json 原样（行情卡背景线；先取数再渲，见 quotes.js 文件头）
        sparkAt: 0,           // 上次取 spark 的时间（SPARK_TTL_MS 轻缓存）
        grid: null,           // 指数分时网格（frontend/indexgrid.js 的 state；自管 DOM 与取数）
        pins: [],             // 用户钉住的板块码（点轨迹表一行）
        trackAt: 0,           // 板块轨迹上次拉取时间（60s 缓存，见 TRACK_TTL_MS）
        html: Object.create(null),
        el: {},
      };
      this._it = S;
      injectCardCss(document);
      injectResearchCss(document);
      injectAuditCss(document);
      injectQuotesCss(document);

       const {
        div, wrap, top, badgePanic, badgeAmv, sub, status, secPanic, secSector,
        secResearch, secQuotes, quotesBody, secTurnover, turnoverBody,
        secAudit, secHold, holdBody, secEvo, evoBody, split, sectorBody, sessLine, src,
      } = buildShell(REFRESH_MS, () => { load(true); });

      // 块序：冰点 → 会话行 → 实时行情 → [成交额 ｜ 板块轮动] → 日内演化 → 研究 → 持仓 → 审计 → 来源
      split.append(secTurnover, secSector);
      wrap.append(top, status, secPanic, sessLine, secQuotes, split,
        secEvo, secResearch, secHold, secAudit, src);
      root.append(wrap);
      S.el = { top, badgePanic, badgeAmv, sub, status, secPanic, sessLine, secQuotes, quotesBody,
        split, secTurnover, turnoverBody, secSector, secEvo, evoBody,
        secResearch, secHold, holdBody, secAudit };

      // 防闪写入：内容没变就不碰 DOM（与 dashboard / battle_plan 卡同一策略）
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

      // 板块轮动区头（旧页 4762 `card("板块轮动 · 当天", ...)`）：
      // 旧页它跟在「实时行情」下面、在「日内演化」上面；卡片保留这个相对顺序。
      secSector.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>板块轮动 · 当天</b>'
        + '<span class="it-sec-n">四象 / 网格 ｜ 旧页 4758-5106 同口径（超额 = 板块 amv_pct − 沪深全A）</span></div>');
      secSector.append(sectorBody);

      // 板块轮动本体：建实例 → 绑定（绑在 .it-card 上，只本实例一份） → 首绘
      // 2026-10-26 主人「统一」：四象的标签与网格格原来带 data-open-amv（弹板块详情卡），
      // 改成与日内演化右榜同一行为 —— 跳下方研究卡 + 选中该板块行。pickBoard 定义在下面，
      // 两个模块共用同一份（sector 先建实例，但回调是调用时才取值，不影响）。
      S.sector = sector.createState(wrap, sectorBody, { pickBoard: (code) => pickBoard(code) });
      sector.bind(S.sector);
      sector.paint(S.sector);   // 无数据时输出「加载中…」，不留空白块

      // 日内演化（旧页 3689-4313 / frontend/evo.js）。
      // 数据源与「板块轮动·当天」**同一份全量轨迹**（S.trackRaw），不新建源。
      // 回填按钮要把轨迹缓存打掉重拉——缓存实际在**本文件的 S.trackRaw / S.trackAt**（不在 sector.js，
      // docs/HANDOFF_20261025_intraday_port.md §八 那条说法已核错），所以出口开在这里：
      //   invalidateTrack() 只清缓存（纯函数、不发请求）；reloadTrack() 清完再重取。
      // sector.js 一行未动。
      const invalidateTrack = () => { S.trackRaw = null; S.trackAt = 0; };
      const reloadTrack = async () => { invalidateTrack(); await loadSector(true); };
      secEvo.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>日内演化 · 活跃指数与指数贡献</b>'
        + '<span class="it-sec-n">左：活跃指数 / 六指数叠加 ｜ 右：指数贡献演变 + 板块榜 · '
        + '旧页 3689-4313 同口径（/api/sector_track.json）</span></div>');
      secEvo.append(evoBody);
      // 2026-10-26 主人：「点击板块时，不再默认打开板块详情，而是跳到下方显示，
      // 同时板块排名内对应板块出现选中效果」/「统一：四象也这么走」——
      // 日内演化右榜、板块轮动标签 + 网格格都走这一个出口：
      //   ① research.rsSet(sel) → 左栏排名该行高亮（tr.pk.sel）+ 中栏切到该板块成分股；
      //   ② 整卡滚到「板块与个股研究」区头。
      const pickBoard = (code) => {
        if (!code) return;
        if (S.research) research.rsSet(S.research, 'sel', code);
        const sec = S.el && S.el.secResearch;
        if (sec && typeof sec.scrollIntoView === 'function') {
          sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      };
      S.evo = evo.createState(wrap, evoBody, {
        api: api,
        track: () => S.trackRaw,          // 旧页读模块级 _sectorTrack；这里读本文件状态
        reloadTrack: reloadTrack,
        // 左图信息行要的全A 摘要（起点/末值/日内变化/跑赢跑输/峰值谷值）用轨迹卡原来的取数，
        // 不新造口径 —— 就是 /api/p/intraday/summary 那一份（S.track）。
        summary: () => S.track,
        pickBoard: pickBoard,
      });
      evo.bind(S.evo);
      evo.paint(S.evo);   // 无数据时输出「盘中 60s 采样后出现」，不留空白块

      // 日内演化重绘入口（旧页由 _evoPaint 在每次整页重建时调）：
      //   · 轨迹变了（loadSector 拉到新的一份）→ 必须重绘；
      //   · 只变了 AMV/预测（amv_live 单独 20s 一拍）→ 也要重绘，否则预测浮层滞后一拍；
      //   · **拖拽/框选中不抢重绘** —— 旧页 3s 整页重建会把拖拽打断，卡片不给这个坑。
      // 用签名去重，避免同一份数据渲两次（轨迹 + 预测同时更新时很常见）。
      const paintEvo = () => {
        if (!S.evo || !S.alive) return;
        if (S.evo.drag || S.evo.rangeDrag) return;
        const sig = [S.trackAt, (S.amv && S.amv.asof) || ''].join('|');
        if (sig === S.evoSig) return;
        S.evoSig = sig;
        evo.paint(S.evo);
      };

      // 板块与个股研究（旧页 4306-4531 / frontend/research.js）。
      // 旧页把这一块挂在 #rsBodyIntraday 上、靠 _rsTarget() 双槽位选可见 body；
      // 卡片只有一个宿主，直接给它一个容器节点（约束②）。
      const researchBody = div('rs-wrap-host');
      secResearch.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>板块与个股研究</b>'
        + '<span class="it-sec-n">左栏板块排名 / 中栏成分股 · 旧页 4306-4531 同口径'
        + '（/api/amv_research.json）</span></div>');
      secResearch.append(researchBody);
      S.research = research.createState(wrap, researchBody, api);
      research.bind(S.research);
      S.research.load(true);   // 首绘「加载中…」已由 bind 的 paint 完成，这里发起首次取数

      // 成交额对比 + 审计明细（旧页 4694-4699 / 4718-4731 / frontend/audit.js）。
      // 两者的宿主容器不参与 render() 的签名缓存：审计明细重绘会重置 details 展开态与滚动，
      // 由 audit.paint() 自己管（记住展开态、内容没变则整体替换一次）。
      secQuotes.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>实时行情</b>'
        + '<span class="it-sec-n">指数分时网格（昨收=0% 零轴对称 + 分钟成交额 + 成交对比背景）｜ 紧凑卡保留旧页 4677-4685 KPI'
        + '（分时 /api/p/kline/intraday · KPI /api/intraday.json）</span>'
        // 2026-12-05 主人标注：工具条要放到标题栏（不在图格下面占一整行）
        + '<span class="ig-toolhost"></span></div>');
      secQuotes.append(quotesBody);
      // 分时网格宿主（2026-12-05）：紧凑卡仍在 quotesBody 里照原样渲染（不参与显隐切换时重建），
      // 两个视图共用一份码表（market_quotes），切换只改显隐，不重取数。
      const gridHost = div('ig-host');
      secQuotes.append(gridHost);
      S.grid = indexgrid.createState(gridHost, {
        api: api, compactEl: quotesBody,
        toolHost: secQuotes.querySelector('.ig-toolhost'),
      });
      indexgrid.bind(S.grid);
      secTurnover.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>两市成交额</b></div>');
      secTurnover.append(turnoverBody);
      // 持仓实时状态（旧页 #7 位置）。2026-10-26 主人：上段 AMV 摘要与他处重复 → 删，只留持仓表。
      secHold.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>持仓实时状态</b>'
        + '<span class="it-sec-n">旧页 5303-5318 同口径（/api/amv_live.json；只读展示）</span></div>');
      // AMV 实时刷新状态行：只在失败时出现（「刷新失败 HH:MM（原因）」）。
      // 不把它写进 AMV 徽标/时间戳——值仍是上一份，标成实时就是谎报。
      const amvNote = div('it-src', '');
      amvNote.hidden = true;
      secHold.append(amvNote);
      secHold.append(holdBody);
      secAudit.insertAdjacentHTML('afterbegin',
        '<div class="it-sec-hd"><b>审计明细</b>'
        + '<span class="it-sec-n">旧页 4718-4731 同口径 · 明细默认折叠（点标题展开）；会话行在上方冰点卡后</span></div>');
      // audit.paint 只写自己的 body（区头在它上面，不参与重绘）——约束②「容器内查询」同款。
      const auditBody = div('it-audit-host');
      secAudit.append(auditBody);
      S.audit = audit.createState(wrap, auditBody);
      audit.bind(S.audit);   // 首绘 5 张表的「（空）」占位，不留空白块

      // ---- 卡头徽标（旧端 4650 hero 与 5300 stamp 的摘要口径）
      const renderHead = () => paintHeadState(S, PANIC_CLS, isCloseFrozen, setText);

      const render = () => {
        paintEvo();   // 日内演化：轨迹/预测变了才重绘（签名去重，见 paintEvo）
        setHtml(S.el.secPanic, secHead('冰点监控 · 恐慌广度', '跌停占比 / 上涨占比 / 全A中位 三项 250 日滚动分位')
          + panicHtml(S.panic, S.allA), 'panic');
        bindPanicCursor(S.el.secPanic, S.panic, S.allA, S.breadth);   // 光标读数（内容变了重新绑，未变则跳过）
        // 持仓实时状态 = 只剩持仓表（AMV 摘要已删：与徽标/日内演化前重复）
        setHtml(S.el.holdBody, '<div class="it-split-hd">持仓（/api/amv_live.json · 只读）</div>'
          + holdHtml(S.amv), 'hold');
        // 【板块轨迹明细】整卡已摘除（2026-10-26 主人批「重复的」）：与日内演化右榜、板块轮动网格重复。
        // trackHtml / pulseHtml / S.pulse 代码保留，暂不再渲染（恢复只需把这段和 secTrace 加回去）。
        // secResearch 不在这里重绘：研究卡自带 _rsPaint 同款签名缓存（frontend/research.js），
        // 每 20s 的 render() 只清 S.html 缓存，不碰它（旧页靠 30s/120s TTL 自己管刷新）。
        // 会话行 / 成交额对比 / 审计明细同理由各自模块写自己的容器：
        //   · 会话行是纯文本，走 setText 签名缓存（旧页 4707 每次整页重建，卡片不必）；
        //   · 成交额对比随 intraday.json 走 setHtml（金额变动才重写）；
        //   · 审计明细由 audit.paint 管（details 展开态、表格大，签名缓存会是二次实现）。
        // 会话行：数据没到 → 如实说「加载中」，不用 0 冒充（旧页此时整块还没渲染，卡片先占位）
        setText(S.el.sessLine, S.intraday ? sessionText(S.intraday) : SESS_LOADING, 'sess');
        // 实时行情：spark 与行情同一拍渲染（先取数再渲），不需要旧页那套「渲空 path 再回填」
        setHtml(S.el.quotesBody, mqHtml(S.intraday && S.intraday.market_quotes, S.spark), 'quotes');
        // secTurnover 的区头在 mount 时已插在容器首位（insertAdjacentHTML），这里只重写内容节，
        // 不整段覆盖——否则每次 render 都要把同一段区头 HTML 重新解析一遍。
        if (S.el.turnoverBody) {
          // 旧页 v12 效果图：左栏 3 张小卡竖排（分时图 / 成交额对比 / 涨跌家数），卡高由 top-split 拉伸。
          // 子块先渲好再交给 audit.turnoverHtml 拼：分时图与涨跌家数不在 audit.js 里，
          // 不为了拼一个字符串把 frontend.js 的渲染函数反向 import 进子模块。
          const to = (S.intraday && S.intraday.market_turnover) || {};
          setHtml(S.el.turnoverBody, turnoverHtml(to, S.breadth, {
            chart: turnoverChart(to),
            breadth: breadthHtml(S.breadth),
          }), 'turnover');
        }
        if (S.audit) audit.paint(S.audit, S.intraday);
        renderHead();
      };

      // ---- 盘中脉冲码表：默认领先/落后各 3，叠加用户钉住的码
      const pulseCodes = () => {
        const s = S.track;
        const out = [];
        const push = (c) => { if (c && out.indexOf(c) < 0) out.push(c); };
        if (s && s.ok) {
          (s.leaders || []).slice(0, PULSE_TOP).forEach((r) => push(r.code));
          (s.laggards || []).slice(0, PULSE_TOP).forEach((r) => push(r.code));
        }
        (S.pins || []).forEach((c) => { if (out.length < PULSE_TOP * 2 + PULSE_MAX) push(c); });
        return out;
      };

      const loadPulse = async () => {
        const codes = pulseCodes();
        if (!codes.length) { S.pulse = { codes: [], map: {} }; return; }
        try {
          const d = await api.get('/api/sector_intraday.json?codes=' + encodeURIComponent(codes.join(',')));
          if (!S.alive) return;
          S.pulse = { codes: codes, map: (d && d.codes) || {} };
        } catch (e) {
          if (!S.alive) return;
          S.pulse = { codes: codes, map: {} };
          setStatus('板块脉冲读取失败：' + errText(e));
        }
      };

      // ---- 板块轮动·当天：本轮任务新增，照旧页搬（旧页 loadSectorTrack 4905 + _stPaint 4766）
      // 独立于主 load：全量轨迹 2.7MB，失败不影响其它块；60s 缓存见 TRACK_TTL_MS。
      const loadSector = async (force) => {
        if (!S.alive) return;
        if (!force && S.trackRaw && (Date.now() - S.trackAt < TRACK_TTL_MS)) {
          S.sector.track = S.trackRaw;
          sector.paint(S.sector);
          paintEvo();   // 同一份轨迹，两处共吃
          return;
        }
        try {
          const d = await api.get('/api/sector_track.json');
          if (!S.alive) return;
          S.trackRaw = d;
          S.trackAt = Date.now();
          S.sector.track = d;
          sector.paint(S.sector);
          paintEvo();
        } catch (e) {
          if (!S.alive) return;
          // 不拿旧值冒充新值：保留上次成功的 track（旧页 4905 也是 catch 里置 null 后才重绘，
          // 但卡片已经有数据时不把屏幕抹白，只在上报栏里如实标注失败）
          setStatus('板块轮动读取失败：' + errText(e));
          sector.paint(S.sector);
          paintEvo();
        }
      };

      // ---- 实时行情背景线（旧页 5129-5146 loadIndexSpark）
      // 与主 load 并行取，20s 轻缓存（背景线慢变）；失败只留空 d，行情主体照常渲染。
      const loadSpark = async (quotes) => {
        const codes = sparkCodes(quotes);
        if (!codes.length) { S.spark = null; return; }
        if (S.spark && (Date.now() - S.sparkAt < SPARK_TTL_MS)) return;   // 轻缓存
        try {
          const d = await api.get('/api/sector_spark.json?level=INDEX&codes=' + encodeURIComponent(codes.join(',')));
          if (!S.alive) return;
          S.spark = d || null;
          S.sparkAt = Date.now();
        } catch (e) {
          // 背景线是装饰层：取不到就留空，不报错到状态栏（旧页 catch 里也是 data=null 后 return）
          if (!S.alive) return;
          S.spark = null;
        }
      };

      // ---- 取数：快块先画、慢块后补（2026-10-27 N20261027-234539-35）
      //
      // 主人问「每次打开都有一定时间的延迟，是因为它要重新计算吗？」——实测不是重算，是**卡着等慢块**：
      //   /api/sector_track.json 2.88MB（浏览器下载+解析）、/summary 读 10MB 轨迹文件。
      // 旧写法把五路 + 慢块全部 await 完才调一次 render()，于是冰点卡明明 27ms 就能拿到，也要等到 700-1300ms。
      // 现在拆两段：① 四个快端点（amv/panic/breadth/intraday）→ 立即首绘；② 轨迹摘要 + 全量轨迹 + 背景线 → 到了再绘。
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
            api.get('/api/amv_live.json').catch((e) => ({ __error: errText(e) })),
            api.get('/api/panic').catch((e) => ({ __error: errText(e) })),
            api.get('/api/breadth_880.json').catch((e) => ({ __error: errText(e) })),
            // 2026-10-25 C2b：会话行 / 成交额对比 / 审计明细的数据源（旧页 loadTab('intraday') 同一份）
            api.get('/api/intraday.json').catch((e) => ({ __error: errText(e) })),
            // 2026-10-30 标注 58：全A 880008 日涨跌（冰点卡背景层）——本插件自取，缓存 120s
            api.get('/index-series?n=80').catch((e) => ({ __error: errText(e) })),
          ]);
          if (!S.alive) return;
          take('amv', lv, 'AMV');
          take('panic', pn, '恐慌广度');
          take('breadth', br, '广度880');
          take('intraday', it, '盘中流水');
          take('allA', ia, '全A涨跌');
          render();                                    // ← 首屏：冰点/行情/成交额/审计先上屏
          setStatus(errs.length ? ('部分数据源读取失败 —— ' + errs.join('；')) : '');

          // 第二段：慢块。失败只影响自己那一块，不把已经画好的首屏抹白。
          const [tr] = await Promise.all([
            api.get('/summary').catch((e) => ({ __error: errText(e) })),
            loadSpark(S.intraday && S.intraday.market_quotes),
            // 分时网格：10 路限并发 4，模块内部自管失败与中断（单只失败只标自己那格）
            indexgrid.load(S.grid, S.intraday && S.intraday.market_quotes),
            /* 2026-10-26：【板块轨迹明细】卡已摘除（主人批「重复的」），逐码脉冲没宿主了 →
               /api/sector_intraday.json 不再按刷新节奏拉（函数与端点留着，恢复只需把 loadPulse() 加回来）。*/
            loadSector(force),
          ]);
          if (!S.alive) return;
          take('track', tr, '板块轨迹');
          render();                                    // ← 轨迹到位：日内演化 + 板块轮动成形
          setStatus(errs.length ? ('部分数据源读取失败 —— ' + errs.join('；')) : '');
        } finally {
          S.loading = false;
        }
      };
      S.load = load;

      // ---- AMV 预测实时源（2026-10-27）：按需刷新，不新增常驻。
      //
      // 链路：本卡 → `POST /api/amv_refresh`（core ops_run 固定动作，锁 + 20s join）
      //      → `amv_live.run_once(publish=True)` → 写入 amv_live.json → 本卡重新 GET。
      // 闸门全在 frontend/amvrefresh.js（纯函数 + 可注入 api/now，单测跑 tests/amv_refresh.mjs）：
      //   · 只在**连续竞价且工昨日**刷（午休/收盘后/周末零请求）；
      //   · 同一页最多 60s 一次（不是跟 20s 节拍盲 POST）；
      //   · S.loading / S.alive / document.hidden → 不刷（防「刷新→整卡取数→再刷新」递归）；
      //   · 首轮文件非今日也触发一次（mount 后立即，不等下一个 20s）。
      // 失败只落「刷新失败 HH:MM（原因）」，**不动 S.amv**，也不把旧值标成实时。
      const visible = () => !(typeof document !== 'undefined' && document.hidden);
      const amvRefresh = amvrefresh.createRefresher({
        api: api,
        now: () => new Date(),
        state: () => ({ alive: S.alive, loading: S.loading, visible: visible(), lv: S.amv }),
        onAmv: (doc) => {
          if (!S.alive) return;
          S.amv = doc;
          S.html = Object.create(null);   // 文件换了 → 持仓表/卡头徽标/预测浮层都要重绘
          renderHead();
          setHtml(S.el.holdBody, '<div class="it-split-hd">持仓（/api/amv_live.json · 只读）</div>'
            + holdHtml(S.amv), 'hold');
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
      // 后台 timer 只在 mount 生命周期：unmount 必须清（不然旧实例继续 POST）。
      // 刻意用独立 20s timer、不侵入 core 的 refresh()：core 的 refresh 是「取数」语义，
      // 把写操作（POST）挂进去会跟着页面不可见/整卡 loading 一起变样。
      S.amvRefresh = amvRefresh;
      S.amvTimer = setInterval(() => { amvRefresh.tick(); }, REFRESH_MS);
      // node/jsdom 跑器（tests/*.mjs）里不要因为这个 timer 挂住进程；浏览器无 unref，不影响。
      if (S.amvTimer && typeof S.amvTimer.unref === 'function') S.amvTimer.unref();

      // 事件委托：点轨迹表的板块行 → 钉住/取消（钉住后在盘中脉冲看该板块当日轨迹）
      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        const row = t.closest('tr.it-row');
        if (!row) return;
        const code = row.getAttribute('data-code');
        if (!code) return;
        const i = S.pins.indexOf(code);
        if (i >= 0) S.pins.splice(i, 1);
        else {
          if (S.pins.length >= PULSE_MAX) S.pins.shift();
          S.pins.push(code);
        }
        S.html = Object.create(null);
        loadPulse().then(() => { if (S.alive) render(); });
      });

      await load(false);
      // 首轮：文件停在上一交易日（如 10-23）也要刷一次，不等下一个 20s 拍。
      amvRefresh.tick();
    },

    async unmount() {
      const S = this._it;
      if (!S) return;
      S.alive = false;
      if (S.amvTimer) { clearInterval(S.amvTimer); S.amvTimer = null; }
      S.amvRefresh = null;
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
      // 2026-10-28（N20261027-234539-35）：收盘后 / 盘前 / 周末不自动取数。
      // 主人原话：「收盘期间就没必要刷新了，如果打开时间是 16:10（收盘自动取数之后）
      // 就直接取收盘后的数值进行一次最后的计算」——首挂载照旧取一次（16:10 后取到的就是收盘定格值），
      // 之后的 20s 节拍不再发请求。
      if (!inAutoRefreshWindow()) return;
      await S.load(false);
      // 研究卡自带 TTL（盘中 30s / 盘外 120s，旧页 4337），由它自己判缓存；
      // 这里只给入口，不代替它决定要不要重拉。
      if (S.research) S.research.load(false);
    },
  }],
};
