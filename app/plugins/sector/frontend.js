/**
 * sector 卡片：板块轮动（照 8002 工作台重做）
 *
 * 主人 2026-10-25 定的形态：
 *   · 层级四档（二级/三级/概念/指数）
 *   · 概念不再分「题材/风格」（概念层当前只有 1 个板块）
 *   · 比较周期 1/3/5/10/20 天 + 日期双滑块 + 前后交易日步进
 *   · 视图只要 表格 / 网格 / 四象（折线、热力按主人要求去掉）
 *   · 一级行业目录、搜索、点行开详情卡
 *
 * 分层（改动面清晰，便于单测与定位）：
 *   frontend/compute.js  算（纯函数，与 8002 逐行对齐，已有守门测试）
 *   frontend/board.js    表与工具条
 *   frontend/views.js    网格与四象
 *   frontend/detail.js   详情卡
 *   本文件              状态、取数、编排
 *
 * 契约：只用 ctx.api.get()（shell 已加 /api/p/sector 前缀）；只操作自己的 DOM；
 *      卸载时移除监听与浮层，不留定时器。
 */

import { createCompute } from './frontend/compute.js';
import { el, nextSort, HM_CSS } from './frontend/board.js';
import { openDetail } from './frontend/detail.js';
import { ensurePerfectChart } from './frontend/detail_render.js';
import { injectCardCss } from './frontend/legacy.css.js';
import { ensureMlCss } from './frontend/mainline_view.js';
import {
  buildCardDom, paintControls, paintStFilter, syncSliders, renderDir,
  onSearch, renderMain, renderIdx, tipEnsure, tipShow, tipHide,
} from './frontend/board_ui.js';

// 壳层直调入口（2026-10-26）：嵌入旧页时 v2 是**单卡模式**，切卡会把用户正在看的卡换掉、
// 而父页 Tab 还停在原处，两边就会不同步。壳需要一份能脱离卡生命周期单独开弹窗的能力。
//
// **样式必须自己带**：板块卡的 CSS 是在 mount() 时注入的（legacy.css.js）；从壳层直调时
// 板块卡可能从未挂载过，不补这一步弹窗就是裸 DOM（实测：display:block、高度 8959px，
// 而卡内打开是 display:flex、980px）。injectCardCss 自己幂等，重复调无副作用。
export function openDetailStandalone(o) {
  injectCardCss(document);
  ensureMlCss(document);
  return openDetail(o);
}

// 视觉样式全部来自 legacy.css.js（从 8002 style.css 原样搬）。
// 本文件不再自带任何排版规则——两套混在一起就会出现「一半像新的、一半像旧的」。

const LEVEL_IDS = ['L2', 'L3', 'CONCEPT', 'INDEX'];
const LEVEL_SHORT = { L2: '二级', L3: '三级', CONCEPT: '概念', INDEX: '指数' };
const PERIODS = [1, 3, 5, 10, 20];
// 取数天数：与 8002 同口径 80 日（它 manifest.n_days=80 / show_start=20）。
// 原来取 250 日，L3 层返回 287KB、比 8002 的 92KB 大 3 倍，切层级时白花 0.6s。
// 80 日足够覆盖双滑块 + 20 天周期 + 在榜 30 日窗口。
const RECENT_DAYS = 80;
const FLOW_CACHE_TTL_MS = 60000;
const RR_CACHE_TTL_MS = 300000;

const VIEWS = [
  { v: 'mainline', t: '主线作战' },
  { v: 'table', t: '资金异动' },
  { v: 'grid', t: '网格' },
  { v: 'quad', t: '四象' },
];
const HIT_WIN = 30;

/**
 * 板块名归一化（仅用于「估值池行业名 → 本卡板块」的精确比对）：
 * 去空白、去尾部的罗马数字（Ⅱ/Ⅲ/IV）、全角括号转半角。
 * 不做模糊/子串匹配 —— 归一是为了让精确匹配多命中几个，不是为了猜。
 */
function normBoardName(s) {
  return String(s || '')
    .replace(/[\s\u3000]+/g, '')
    .replace(/\uff08/g, '(').replace(/\uff09/g, ')')
    .replace(/[\u2160-\u216b]+$/, '');
}

function isSimReplay() {
  return !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay());
}

const card = {
  id: 'sector.board',
  title: '板块',
  slot: 'main',
  order: 10,
  // 板块数据是 T-1 收盘口径，盘中不会变；不声明 refreshEvery（避免无意义重算）。

  async mount(host, ctx) {
    this.host = host;
    this.ctx = ctx;
    this.destroyed = false;
    this.level = 'L2';
    this.view = 'mainline';
    if (isSimReplay()) this.view = 'table';
    this.sortKey = 'd';
    this.sortDir = -1;
    this.winN = 3;
    this.vizTopQ = 10;     // 四象档位：10 / 20 / 'all'（8002 state.vizTopQ，每侧条数）
    this.dayA = null;      // 基准日索引（null = 跟随 dayB - winN）
    this.dayB = null;
    this.drillL1 = null;
    this.search = '';
    this.idxSel = 'ALL';    // 指数层右栏选中项（默认全A，照 8002 state.idxSel）
    this.flowMap = {};
    this.flowMeta = null;
    this.mainline = null;
    this._mlAt = 0;
    this.mlFilter = 'active';
    this.mlScope = 'ALL';
    this.mlSort = 'score';
    this.mlQuery = '';
    this.advOpen = false;
    this.catalog = null;
    this.rankRecent = null;
    this.C = null;
    this._seq = 0;
    injectCardCss(document);
    ensureMlCss(document);
    // 色格图的 6 档色阶是 board.js 声明的局部 token（HM_CSS），必须随卡注入，
    // 否则浮层里的 --hm-b1..b6 全部失效（空格子）。
    if (!document.getElementById('sector-hm-css')) {
      const hs = document.createElement('style');
      hs.id = 'sector-hm-css';
      hs.textContent = HM_CSS;
      document.head.appendChild(hs);
    }
    this._build();
    this._onThemeChange = () => { if (!this.destroyed && this.view === 'quad') this._render(); };
    document.addEventListener('panel:theme-change', this._onThemeChange);
    await this._loadAll();
    // 入参（2026-10-31）：估值页点行业 → 壳的 panel:open-card{args:{industry}} → 本卡。
    // 只做「切层级 + 滚动到该行 + 短暂描边」；找不到同名板块就只开卡不定位。
    const argInd = (ctx && ctx.card && ctx.card.args && ctx.card.args.industry) || '';
    if (argInd) await this._focusIndustry(String(argInd));
  },

  async unmount() {
    this.destroyed = true;
    if (this._onThemeChange) { document.removeEventListener('panel:theme-change', this._onThemeChange); this._onThemeChange = null; }
    this._tipHide();
    if (this._detailInst) { this._detailInst.destroy(); this._detailInst = null; }
    if (this._focusLine) { this._focusLine.remove(); this._focusLine = null; }
    if (this._tipEl && this._tipEl.parentNode) this._tipEl.remove();
    this._tipEl = null;
    this.host = null;
    this.ctx = null;
    this.C = null;
    this.catalog = null;
    this.rankRecent = null;
    this.flowMap = {};
    this.flowMeta = null;
    this.mainline = null;
    this._mlAt = 0;
    this._rrCache = null;
    this._flowCache = null;
    this._simBusy = false;
    this._simPending = null;
  },

  async refresh() {
    this.mainline = null;
    this._mlAt = 0;
    this.flowMeta = null;
    if (this._flowCache) this._flowCache.clear();
    if (this._rrCache) this._rrCache.clear();
    await this._loadAll();
  },

  async onSimClockChange(ev) {
    if (this.destroyed) return;
    const enteringReplay = !!(ev && ev.session && !ev.prev) || (isSimReplay() && ev && ev.dateChanged && !this.mainline);
    if (enteringReplay && this.view === 'mainline') {
      this.view = 'table';
      this._paintControls();
    }
    const next = {
      dateChanged: !!(ev && ev.dateChanged),
      revealChanged: !!(ev && ev.revealChanged),
    };
    if (this._simBusy) {
      this._simPending = {
        dateChanged: !!(this._simPending && this._simPending.dateChanged) || next.dateChanged,
        revealChanged: !!(this._simPending && this._simPending.revealChanged) || next.revealChanged,
      };
      return;
    }
    this._simBusy = true;
    let cur = next;
    try {
      while (cur && !this.destroyed) {
        if (cur.dateChanged || cur.revealChanged || !this.rankRecent) {
          this.mainline = null;
          this._mlAt = 0;
          this.flowMeta = null;
          if (this._flowCache) this._flowCache.clear();
          if (this._rrCache) this._rrCache.clear();
          this.dayA = null;
          this.dayB = null;
          await this._loadAll({ silent: true });
        } else {
          if (this._flowCache) this._flowCache.clear();
          await this._recompute({ reloadFlow: true });
        }
        cur = this._simPending;
        this._simPending = null;
      }
    } finally {
      this._simBusy = false;
    }
  },

  /**
   * 入参定位（2026-10-31）：把「估值池的行业名」落到本卡的一个板块上。
   *
   * 口径差异是固定的：估值池行业来自东财/申万类分类（如「航海装备Ⅱ」「炼化及贸易」），
   * 本卡目录是 AMV 板块名（如「航海装备」「油品石化贸易」）。所以先归一化再**精确**比对：
   * 去空白、去罗马数字尾缀、全角括号转半角。不做模糊匹配 —— 「航运港口」猜成「航运」或「港口」
   * 只会把用户带到错的板块，宁可不定位。
   *
   * 命中后：切到该板块所属层级 → 重取该层 → 滚动到行并短暂描边。不弹窗、不改榜单口径。
   */
  async _focusIndustry(name) {
    if (this.destroyed || !name) return;
    const want = normBoardName(name);
    const cat = this.catalog || {};
    const all = [].concat(cat.l2 || [], cat.l3 || [], cat.concept || [], cat.index || []);
    const hit = all.find((m) => m && normBoardName(m.name) === want) || null;
    if (!hit) {
      this._focusNote('未找到同名板块「' + name + '」（估值池行业名与板块目录口径不同，未定位）');
      return;
    }
    const lv = String(hit.level || '').toUpperCase();
    const needLevel = LEVEL_IDS.indexOf(lv) >= 0 && lv !== this.level;
    // L2/L3 板块带一级行业归属：把它也作为筛选条件，定位命中率明显高于只看榜单
    const nextDrill = (hit.level === 'L2' || hit.level === 'L3') ? (hit.l1 || null) : null;
    const needDrill = nextDrill !== this.drillL1;
    const needView = this.view !== 'table';
    if (needView) this.view = 'table';
    if (needLevel || needDrill || needView) {
      if (needLevel) this.level = lv;
      this.drillL1 = nextDrill;
      this._paintControls();
      await this._loadAll();          // 内部会 _render()
    } else {
      this._render();
    }
    if (this.destroyed) return;
    const row = this.body ? this.body.querySelector('li.row[data-code="' + hit.code + '"]') : null;
    if (!row) {
      // 不在前/后 10% 榜单里：把目标摆到搜索框（该卡自带能力），点结果即可开详情。
      // 不新建弹窗、不伪造榜单条目。
      if (this.searchInput) {
        this.searchInput.value = hit.name;
        this._onSearch();
      }
      const lvTxt = needLevel ? ('（已切到' + (LEVEL_SHORT[lv] || lv) + '层）') : '';
      this._focusNote('板块「' + hit.name + '」不在前/后 10% 榜单内' + lvTxt + '，已在搜索框里列出，点结果可打开详情');
      return;
    }
    try { row.scrollIntoView({ block: 'center' }); } catch (err) { /* 不影响定位本身 */ }
    row.style.boxShadow = 'inset 0 0 0 2px var(--accent)';
    setTimeout(function () { try { row.style.boxShadow = ''; } catch (err) { /* 节点已卸载 */ } }, 2400);
    this._focusNote('已定位到板块「' + hit.name + '」');
  },

  /** 入参定位的结果说明：工具条下一行小字，不用 toast、不弹窗。 */
  _focusNote(text) {
    if (!this.root) return;
    if (!this._focusLine) {
      this._focusLine = el('div');
      this._focusLine.style.cssText = 'font-size:12px;color:var(--dim);padding:0 0 6px';
      const anchor = this.controls && this.controls.parentNode ? this.controls : null;
      if (anchor) anchor.parentNode.insertBefore(this._focusLine, anchor.nextSibling);
      else this.root.insertBefore(this._focusLine, this.root.firstChild);
    }
    this._focusLine.textContent = text;
  },

  // ------------------------------------------------------------ 骨架

  _build() {
    buildCardDom(this);
  },

  /** 重画工具条（层级/周期/视图高亮）。 */
  _paintControls() {
    paintControls(this, { LEVEL_IDS, LEVEL_SHORT, PERIODS, VIEWS });
  },

  /** 当前层的目录键：L2→l2 / L3→l3 / CONCEPT→concept；INDEX 无一级归属。 */
  _catKey(level) {
    const lv = level || this.level;
    return lv === 'L2' ? 'l2' : lv === 'L3' ? 'l3' : lv === 'CONCEPT' ? 'concept' : null;
  },

  _hasL1() {
    // 2026-11-15 主人定：只有概念层有四组分组（题材/风格/政策区域/自建）；
    // 行业层（L2/L3）只看全量榜单，不再挂一级行业筛选条。
    return this.level === 'CONCEPT';
  },

  _paintStFilter() {
    paintStFilter(this);
  },

  // ------------------------------------------------------------ 取数

  async _api(path) {
    return this.ctx.api.get(path);
  },

  async _loadAll(opts) {
    const silent = !!(opts && opts.silent);
    const seq = ++this._seq;
    let loadTimer = null;
    if (!silent) {
      this.status.hidden = false;
      this.status.textContent = '加载中…';
      this.status.style.color = '';
      loadTimer = setTimeout(() => {
        if (!this.destroyed && seq === this._seq && this.body) this.body.classList.add('is-loading');
      }, 150);
    }
    try {
      const mlStale = !this.mainline || (Date.now() - (this._mlAt || 0)) >= FLOW_CACHE_TTL_MS;
      const mlPromise = mlStale
        ? this._api('/mainline').then((d) => { this.mainline = d; this._mlAt = Date.now(); }).catch(() => { if (!this.mainline) this.mainline = null; })
        : Promise.resolve();
      const pcPromise = ensurePerfectChart(this.ctx.api);
      if (!this.catalog) this.catalog = await this._api('/catalog');
      await Promise.all([mlPromise, pcPromise]);
      // 层级数据缓存在卡内：来回切层级时不重复拉（8002 就是这样才快），并带 TTL 避免跨日/盘中永不更新。
      // 后端也有一层缓存（键带最新交易日），两层各管一段：
      //   卡内缓存管「本次会话内来回切」；后端缓存管「别的卡/刷新也命中」。
      if (!this._rrCache) this._rrCache = new Map();
      const rrHit = this._rrCache.get(this.level);
      let rr = (rrHit && (Date.now() - rrHit.ts) < RR_CACHE_TTL_MS) ? rrHit.data : null;
      if (!rr) {
        rr = await this._api('/rank_recent?level=' + encodeURIComponent(this.level) + '&days=' + RECENT_DAYS);
        if (!rr || !Array.isArray(rr.dates) || !rr.dates.length) {
          if (!this.destroyed && seq === this._seq) {
            this.status.hidden = false;
            this.status.textContent = '该层级暂无排行数据';
            this.body.textContent = '';
          }
          return;
        }
        this._rrCache.set(this.level, { data: rr, ts: Date.now() });
      }
      if (this.destroyed || seq !== this._seq) return;
      this.rankRecent = rr;
      const last = rr.dates.length - 1;
      // 换层级后日期索引可能越界（L3 与 L2 交易日相同，但防御一下）：越界就回最新日
      if (this.dayB == null || this.dayB > last) this.dayB = last;
      if (this.dayA == null || this.dayA > this.dayB) this.dayA = Math.max(0, this.dayB - this.winN);
      await this._loadFlow(seq);
      if (this.destroyed || seq !== this._seq) return;
      this._setStatus();
      this._syncSliders();
      this._renderDir();
      this._paintStFilter();   // flowMap 到位后重画：筛选栏依赖标签数据判断可用性
      this._render();
    } catch (err) {
      if (this.destroyed) return;
      this.status.hidden = false;
      this.status.textContent = '加载失败：' + (err && err.message ? err.message : err);
      this.status.style.color = 'var(--danger-ink)';
    } finally {
      if (loadTimer) clearTimeout(loadTimer);
      if (!this.destroyed && this.body) this.body.classList.remove('is-loading');
    }
  },

  async _loadFlow(seq) {
    const date = this.rankRecent.dates[this.dayB];
    const period = this._effectiveWin();
    const key = this.level + '|' + period + '|' + (date || '');
    if (!this._flowCache) this._flowCache = new Map();
    const hit = this._flowCache.get(key);
    if (hit && (Date.now() - hit.ts) < FLOW_CACHE_TTL_MS) {
      this.flowMap = hit.map;
      this.flowMeta = hit.meta;
      return;
    }
    const q = '/board_flow?period=' + period + '&level=' + encodeURIComponent(this.level)
      + (date ? '&date=' + encodeURIComponent(date) : '');
    let d;
    try { d = await this._api(q); } catch (err) { d = null; }
    if (this.destroyed || (seq != null && seq !== this._seq)) return;
    const map = {};
    if (d && !d.error) {
      const fc = d.flow_calc || {}, fm = d.flow_main || {}, md = d.main_days || {};
      const keys = new Set([].concat(Object.keys(fc), Object.keys(d.bull || {}), Object.keys(d.real_pct || {}),
        Object.keys(d.st || {})));
      for (const k of keys) {
        map[k] = {
          net: fc[k], main: fm[k], main_days: md[k],
          real_pct: (d.real_pct || {})[k],
          amv_pct: (d.amv_pct || {})[k],
          diverge: (d.diverge || {})[k],
          bull: (d.bull || {})[k],
          st: (d.st || {})[k],
        };
      }
    }
    const flowMeta = (d && !d.error && d.real_pct_live)
      ? { live: true, date: d.real_pct_date || '', phase: d.live_phase || '', asof: d.real_pct_asof || '' }
      : null;
    this.flowMap = map;
    this.flowMeta = flowMeta;
    if (map && Object.keys(map).length) {
      // 空结果不入缓存（后端刚重启或当日无数据时，不要把空结果固定下来）
      if (this._flowCache.size > 80) this._flowCache.clear();
      this._flowCache.set(key, { map, meta: flowMeta, ts: Date.now() });
    }
  },

  _effectiveWin() {
    const n = this.dayB - this.dayA;
    return n > 0 ? n : 1;
  },

  _setStatus() {
    const n = this._effectiveWin();
    // 板块数按「候选池」口径：排掉 exclude，钻取时只数该一级行业内。
    // 不拿 catalog 猜全层数 —— 层级刚切或钻取时，猜出来的数与榜单对不上（实测：钻取电子后仍报 91）。
    const nCodes = this._poolSize();
    const unit = this.level === 'INDEX' ? ' 个指数' : ' 个板块';
    const bits = [
      (this.rankRecent.dates[this.dayB] || '—'),
      '周期 ' + n + ' 天',
      nCodes + unit,
    ];
    if (this.drillL1) bits.push('已筛 ' + this.drillL1);
    if (this.flowMeta && this.flowMeta.live) {
      const tag = this.flowMeta.phase === 'post_close_transition' ? '收盘实时' : '实时';
      bits.push('涨跌' + tag + (this.flowMeta.date ? ' ' + this.flowMeta.date : ''));
    }
    const msg = bits.join(' · ');
    this.status.textContent = msg;
    this.status.hidden = true;
    if (this.metaInline) {
      this.metaInline.textContent = msg;
      this.metaInline.hidden = this.view === 'mainline';
    }
  },

  /** 当前候选池的板块数（与 compute 的候选池同口径）。 */
  _poolSize() {
    if (!this.rankRecent || !this.rankRecent.codes) return 0;
    const key = this.level === 'CONCEPT' ? 'concept' : this.level.toLowerCase();
    const meta = (this.catalog && this.catalog[key]) || [];
    const byCode = new Map(meta.map((m) => [m.code, m]));
    let n = 0;
    for (const c of this.rankRecent.codes) {
      const m = byCode.get(c);
      if (m && m.exclude) continue;
      if (this.drillL1 && m && m.l1 !== this.drillL1) continue;
      n++;
    }
    return n;
  },

  _syncSliders() {
    syncSliders(this);
  },

  _renderDir() {
    renderDir(this);
  },

  // ------------------------------------------------------------ 交互

  _setWindow(n) {
    this.winN = n;
    this.dayA = Math.max(0, this.dayB - n);
    this._paintControls();
    this._syncSliders();
    this._recompute({ reloadFlow: true });
  },

  _onRange(which) {
    if (which === 'A') this.dayA = Math.min(Number(this.rangeA.value), this.dayB);
    else this.dayB = Math.max(Number(this.rangeB.value), this.dayA);
    this.winN = this._effectiveWin();
    this._paintControls();
    this._syncSliders();
    this._recompute({ reloadFlow: true });
  },

  _stepDay(delta) {
    if (!this.rankRecent) return;
    const hi = this.rankRecent.dates.length - 1;
    const nb = Math.min(hi, Math.max(0, this.dayB + delta));
    if (nb === this.dayB) return;
    this.dayB = nb;
    this.dayA = Math.max(0, nb - this.winN);
    this._syncSliders();
    this._recompute({ reloadFlow: true });
  },

  _jumpEdge(toLast) {
    if (!this.rankRecent) return;
    const hi = this.rankRecent.dates.length - 1;
    this.dayB = toLast ? hi : 0;
    this.dayA = Math.max(0, this.dayB - this.winN);
    this._syncSliders();
    this._recompute({ reloadFlow: true });
  },

  _onSearch() {
    onSearch(this);
  },

  /** 表头排序：点同键翻转，换键回默认降序。 */
  _onSort(key) {
    const n = nextSort(this.sortKey, this.sortDir, key);
    this.sortKey = n.key;
    this.sortDir = n.dir;
    this._render();
  },

  /** 重算：flowMap 变了要重取，其余只重渲染。 */
  async _recompute(opts) {
    const needFlow = !!(opts && opts.reloadFlow);
    if (needFlow) {
      const seq = ++this._seq;
      await this._loadFlow(seq);
      if (this.destroyed || seq !== this._seq) return;
    }
    this._setStatus();
    this._render();
  },

  // ------------------------------------------------------------ 渲染

  _buildCompute() {
    this.C = createCompute({
      catalog: this.catalog,
      rankRecent: this.rankRecent,
      level: this.level,
      sortKey: this.sortKey === 'rank' || this.sortKey === 'score' || this.sortKey === 'weight'
        || this.sortKey === 'amv_pct' || this.sortKey === 'real_pct' || this.sortKey === 'main'
        ? this.sortKey : 'd',
      winN: this._effectiveWin(),
      drillL1: this.drillL1,
      flowMap: this.flowMap,
      divMap: this.flowMap,
      dayB: this.dayB,
    });
    return this.C;
  },

  _render() {
    renderMain(this);
  },

  _renderIdx() {
    renderIdx(this);
  },

  // ------------------------------------------------------------ 浮层与详情

  _tip(fresh) {
    return tipEnsure(this, fresh);
  },

  _tipShow(payload, ev, moveOnly, hitTip) {
    tipShow(this, payload, ev, moveOnly, hitTip);
  },

  _tipHide() {
    tipHide(this);
  },

  _openDetail(code, name, level) {
    if (!code) return;
    const self = this;
    this._tipHide();
    openDetail({
      api: this.ctx.api,
      code: code,
      name: name,
      level: level || this.level,
      winN: this._effectiveWin(),
      date: this.rankRecent ? this.rankRecent.dates[this.dayB] : null,
      onPeriod: (n) => { self._setWindow(n); },
      tipShow: (t, ev, moveOnly, hit) => self._tipShow(t, ev, moveOnly, hit),
      tipHide: () => self._tipHide(),
    });
  },
};

export default { cards: [card] };
