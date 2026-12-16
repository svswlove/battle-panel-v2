// sector 卡片：板块轮动（状态、取数与编排）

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

export function openDetailStandalone(o) {
  injectCardCss(document);
  ensureMlCss(document);
  return openDetail(o);
}

const LEVEL_IDS = ['L2', 'L3', 'CONCEPT', 'INDEX'];
const LEVEL_SHORT = { L2: '二级', L3: '三级', CONCEPT: '概念', INDEX: '指数' };
const PERIODS = [1, 3, 5, 10, 20];
const RECENT_DAYS = 80;
const FLOW_CACHE_TTL_MS = 60000;
const RR_CACHE_TTL_MS = 300000;
const SORT_KEYS = new Set(['rank', 'score', 'weight', 'amv_pct', 'real_pct', 'main']);
const VIEWS = [{ v: 'mainline', t: '主线作战' }, { v: 'table', t: '资金异动' }, { v: 'grid', t: '网格' }, { v: 'quad', t: '四象' }];

const normBoardName = (s) => String(s || '')
  .replace(/[\s\u3000]+/g, '')
  .replace(/\uff08/g, '(').replace(/\uff09/g, ')')
  .replace(/[\u2160-\u216b]+$/, '');

const isSimReplay = () => !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay());

const card = {
  id: 'sector.board',
  title: '板块',
  slot: 'main',
  order: 10,

  async mount(host, ctx) {
    Object.assign(this, {
      host, ctx, destroyed: false, level: 'L2', sortKey: 'd', sortDir: -1, winN: 3, vizTopQ: 10,
      dayA: null, dayB: null, drillL1: null, search: '', idxSel: 'ALL',
      flowMap: {}, flowMeta: null, mainline: null, _mlAt: 0,
      mlFilter: 'active', mlScope: 'ALL', mlSort: 'score', mlQuery: '', advOpen: false,
      catalog: null, rankRecent: null, C: null, _seq: 0,
    });
    this.view = 'mainline';
    if (isSimReplay()) this.view = 'table';
    injectCardCss(document);
    ensureMlCss(document);
    if (!document.getElementById('sector-hm-css')) document.head.appendChild(el('style', { id: 'sector-hm-css' }, HM_CSS));
    this._build();
    this._onThemeChange = () => { if (!this.destroyed && this.view === 'quad') this._render(); };
    document.addEventListener('panel:theme-change', this._onThemeChange);
    await this._loadAll();
    const argInd = (ctx && ctx.card && ctx.card.args && ctx.card.args.industry) || '';
    if (argInd) await this._focusIndustry(String(argInd));
  },

  async unmount() {
    this.destroyed = true;
    if (this._onThemeChange) { document.removeEventListener('panel:theme-change', this._onThemeChange); this._onThemeChange = null; }
    this._tipHide();
    if (this._detailInst) this._detailInst.destroy();
    if (this._focusLine) this._focusLine.remove();
    if (this._tipEl && this._tipEl.parentNode) this._tipEl.remove();
    Object.assign(this, {
      _detailInst: null, _focusLine: null, _tipEl: null, host: null, ctx: null, C: null,
      catalog: null, rankRecent: null, flowMap: {}, flowMeta: null, mainline: null,
      _mlAt: 0, _rrCache: null, _flowCache: null, _simBusy: false, _simPending: null,
    });
  },

  _clearCaches(all) {
    if (this._flowCache) this._flowCache.clear();
    if (!all) return;
    this.mainline = null;
    this._mlAt = 0;
    this.flowMeta = null;
    if (this._rrCache) this._rrCache.clear();
  },

  async refresh() {
    this._clearCaches(true);
    await this._loadAll();
  },

  async onSimClockChange(ev) {
    if (this.destroyed) return;
    if ((!!(ev && ev.session && !ev.prev) || (isSimReplay() && ev && ev.dateChanged && !this.mainline)) && this.view === 'mainline') {
      this.view = 'table';
      this._paintControls();
    }
    const next = { dateChanged: !!(ev && ev.dateChanged), revealChanged: !!(ev && ev.revealChanged) };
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
          this._clearCaches(true);
          this.dayA = this.dayB = null;
          await this._loadAll({ silent: true });
        } else {
          this._clearCaches(false);
          await this._recompute({ reloadFlow: true });
        }
        cur = this._simPending;
        this._simPending = null;
      }
    } finally {
      this._simBusy = false;
    }
  },

  async _focusIndustry(name) {
    if (this.destroyed || !name) return;
    const want = normBoardName(name);
    const cat = this.catalog || {};
    const all = [].concat(cat.l2 || [], cat.l3 || [], cat.concept || [], cat.index || []);
    const hit = all.find((m) => m && normBoardName(m.name) === want) || null;
    if (!hit) { this._focusNote(`未找到同名板块「${name}」（估值池行业名与板块目录口径不同，未定位）`); return; }
    const lv = String(hit.level || '').toUpperCase();
    const needLevel = LEVEL_IDS.includes(lv) && lv !== this.level;
    const nextDrill = (hit.level === 'L2' || hit.level === 'L3') ? (hit.l1 || null) : null;
    const needView = this.view !== 'table';
    if (needView) this.view = 'table';
    if (needLevel || nextDrill !== this.drillL1 || needView) {
      if (needLevel) this.level = lv;
      this.drillL1 = nextDrill;
      this._paintControls();
      await this._loadAll();
    } else this._render();
    if (this.destroyed) return;
    const row = this.body ? this.body.querySelector(`li.row[data-code="${hit.code}"]`) : null;
    if (!row) {
      if (this.searchInput) { this.searchInput.value = hit.name; this._onSearch(); }
      this._focusNote(`板块「${hit.name}」不在前/后 10% 榜单内${needLevel ? `（已切到${LEVEL_SHORT[lv] || lv}层）` : ''}，已在搜索框里列出，点结果可打开详情`);
      return;
    }
    try { row.scrollIntoView({ block: 'center' }); } catch { /* ignore */ }
    row.style.boxShadow = 'inset 0 0 0 2px var(--accent)';
    setTimeout(() => { try { row.style.boxShadow = ''; } catch { /* unmounted */ } }, 2400);
    this._focusNote(`已定位到板块「${hit.name}」`);
  },

  _focusNote(text) {
    if (!this.root) return;
    if (!this._focusLine) {
      this._focusLine = el('div', { style: 'font-size:12px;color:var(--dim);padding:0 0 6px' });
      const anchor = this.controls && this.controls.parentNode ? this.controls : null;
      if (anchor) anchor.parentNode.insertBefore(this._focusLine, anchor.nextSibling);
      else this.root.insertBefore(this._focusLine, this.root.firstChild);
    }
    this._focusLine.textContent = text;
  },

  _build() { buildCardDom(this); },
  _paintControls() { paintControls(this, { LEVEL_IDS, LEVEL_SHORT, PERIODS, VIEWS }); },
  _catKey(level) { return { L2: 'l2', L3: 'l3', CONCEPT: 'concept' }[level || this.level] || null; },
  _hasL1() { return this.level === 'CONCEPT'; },
  _paintStFilter() { paintStFilter(this); },
  async _api(path) { return this.ctx.api.get(path); },

  async _loadAll(opts) {
    const seq = ++this._seq;
    let loadTimer = null;
    if (!(opts && opts.silent)) {
      this.status.hidden = false;
      this.status.textContent = '加载中…';
      this.status.style.color = '';
      loadTimer = setTimeout(() => { if (!this.destroyed && seq === this._seq && this.body) this.body.classList.add('is-loading'); }, 150);
    }
    try {
      const mlStale = !this.mainline || (Date.now() - (this._mlAt || 0)) >= FLOW_CACHE_TTL_MS;
      const mlP = mlStale
        ? this._api('/mainline').then((d) => { this.mainline = d; this._mlAt = Date.now(); }).catch(() => { if (!this.mainline) this.mainline = null; })
        : Promise.resolve();
      const pcP = ensurePerfectChart(this.ctx.api);
      if (!this.catalog) this.catalog = await this._api('/catalog');
      await Promise.all([mlP, pcP]);
      if (!this._rrCache) this._rrCache = new Map();
      const rrHit = this._rrCache.get(this.level);
      let rr = (rrHit && (Date.now() - rrHit.ts) < RR_CACHE_TTL_MS) ? rrHit.data : null;
      if (!rr) {
        rr = await this._api('/rank_recent?level=' + encodeURIComponent(this.level) + '&days=' + RECENT_DAYS);
        if (!rr || !Array.isArray(rr.dates) || !rr.dates.length) {
          if (!this.destroyed && seq === this._seq) { this.status.hidden = false; this.status.textContent = '该层级暂无排行数据'; this.body.textContent = ''; }
          return;
        }
        this._rrCache.set(this.level, { data: rr, ts: Date.now() });
      }
      if (this.destroyed || seq !== this._seq) return;
      this.rankRecent = rr;
      const last = rr.dates.length - 1;
      if (this.dayB == null || this.dayB > last) this.dayB = last;
      if (this.dayA == null || this.dayA > this.dayB) this.dayA = Math.max(0, this.dayB - this.winN);
      await this._loadFlow(seq);
      if (this.destroyed || seq !== this._seq) return;
      this._setStatus();
      this._syncSliders();
      this._renderDir();
      this._paintStFilter();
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
    const key = `${this.level}|${period}|${date || ''}`;
    if (!this._flowCache) this._flowCache = new Map();
    const hit = this._flowCache.get(key);
    if (hit && (Date.now() - hit.ts) < FLOW_CACHE_TTL_MS) { this.flowMap = hit.map; this.flowMeta = hit.meta; return; }
    const q = '/board_flow?period=' + period + '&level=' + encodeURIComponent(this.level) + (date ? '&date=' + encodeURIComponent(date) : '');
    let d;
    try { d = await this._api(q); } catch { d = null; }
    if (this.destroyed || (seq != null && seq !== this._seq)) return;
    const map = {};
    if (d && !d.error) {
      const fc = d.flow_calc || {}, fm = d.flow_main || {}, md = d.main_days || {};
      const rp = d.real_pct || {}, ap = d.amv_pct || {}, dv = d.diverge || {}, bl = d.bull || {}, st = d.st || {};
      for (const k of new Set([...Object.keys(fc), ...Object.keys(bl), ...Object.keys(rp), ...Object.keys(st)])) {
        map[k] = { net: fc[k], main: fm[k], main_days: md[k], real_pct: rp[k], amv_pct: ap[k], diverge: dv[k], bull: bl[k], st: st[k] };
      }
    }
    const flowMeta = (d && !d.error && d.real_pct_live)
      ? { live: true, date: d.real_pct_date || '', phase: d.live_phase || '', asof: d.real_pct_asof || '' }
      : null;
    this.flowMap = map;
    this.flowMeta = flowMeta;
    if (map && Object.keys(map).length) {
      if (this._flowCache.size > 80) this._flowCache.clear();
      this._flowCache.set(key, { map, meta: flowMeta, ts: Date.now() });
    }
  },

  _effectiveWin() { return Math.max(1, this.dayB - this.dayA); },

  _setStatus() {
    const bits = [this.rankRecent.dates[this.dayB] || '—', `周期 ${this._effectiveWin()} 天`, `${this._poolSize()}${this.level === 'INDEX' ? ' 个指数' : ' 个板块'}`];
    if (this.drillL1) bits.push('已筛 ' + this.drillL1);
    if (this.flowMeta && this.flowMeta.live) bits.push(`涨跌${this.flowMeta.phase === 'post_close_transition' ? '收盘实时' : '实时'}${this.flowMeta.date ? ' ' + this.flowMeta.date : ''}`);
    const msg = bits.join(' · ');
    this.status.textContent = msg;
    this.status.hidden = true;
    if (this.metaInline) { this.metaInline.textContent = msg; this.metaInline.hidden = this.view === 'mainline'; }
  },

  _poolSize() {
    if (!this.rankRecent || !this.rankRecent.codes) return 0;
    const key = this.level === 'CONCEPT' ? 'concept' : this.level.toLowerCase();
    const byCode = new Map(((this.catalog && this.catalog[key]) || []).map((m) => [m.code, m]));
    return this.rankRecent.codes.filter((c) => { const m = byCode.get(c); return !(m && m.exclude) && !(this.drillL1 && m && m.l1 !== this.drillL1); }).length;
  },

  _syncSliders() { syncSliders(this); },
  _renderDir() { renderDir(this); },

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
    const nb = Math.min(this.rankRecent.dates.length - 1, Math.max(0, this.dayB + delta));
    if (nb === this.dayB) return;
    this.dayB = nb;
    this.dayA = Math.max(0, nb - this.winN);
    this._syncSliders();
    this._recompute({ reloadFlow: true });
  },

  _jumpEdge(toLast) {
    if (!this.rankRecent) return;
    this.dayB = toLast ? this.rankRecent.dates.length - 1 : 0;
    this.dayA = Math.max(0, this.dayB - this.winN);
    this._syncSliders();
    this._recompute({ reloadFlow: true });
  },

  _onSearch() { onSearch(this); },
  _onSort(key) { const n = nextSort(this.sortKey, this.sortDir, key); this.sortKey = n.key; this.sortDir = n.dir; this._render(); },

  async _recompute(opts) {
    if (opts && opts.reloadFlow) {
      const seq = ++this._seq;
      await this._loadFlow(seq);
      if (this.destroyed || seq !== this._seq) return;
    }
    this._setStatus();
    this._render();
  },

  _buildCompute() {
    return (this.C = createCompute({
      catalog: this.catalog, rankRecent: this.rankRecent, level: this.level,
      sortKey: SORT_KEYS.has(this.sortKey) ? this.sortKey : 'd',
      winN: this._effectiveWin(), drillL1: this.drillL1,
      flowMap: this.flowMap, divMap: this.flowMap, dayB: this.dayB,
    }));
  },

  _render() { renderMain(this); },
  _renderIdx() { renderIdx(this); },
  _tip(fresh) { return tipEnsure(this, fresh); },
  _tipShow(p, ev, m, h) { tipShow(this, p, ev, m, h); },
  _tipHide() { tipHide(this); },

  _openDetail(code, name, level) {
    if (!code) return;
    this._tipHide();
    openDetail({
      api: this.ctx.api, code, name, level: level || this.level,
      winN: this._effectiveWin(), date: this.rankRecent ? this.rankRecent.dates[this.dayB] : null,
      onPeriod: (n) => this._setWindow(n),
      tipShow: (t, ev, m, h) => this._tipShow(t, ev, m, h), tipHide: () => this._tipHide(),
    });
  },
};

export default { cards: [card] };
