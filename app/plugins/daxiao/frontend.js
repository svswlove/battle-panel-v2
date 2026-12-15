// ============================================================================
// 大霄观测 · 前端入口（子模块见 ./frontend/{css,sphere,helpers,charts,views_12,views_345}.js）
// 硬约束：Node 纯函数单测 direct import：顶层不触碰 document / window / localStorage。
// ============================================================================
import { DAXIAO_CSS } from './frontend/css.js';
import { TABS, esc, tempOf, zoneOf, readFavs, writeFavs } from './frontend/helpers.js';
import { drawMainTempChart } from './frontend/charts.js';
import { renderTab1, renderTab2 } from './frontend/views_12.js';
import { renderTab3, renderTab4, renderTab5 } from './frontend/views_345.js';

const STYLE_ID = 'daxiao-card-css';

export default {
  cards: [{
    id: 'daxiao.main',
    title: '大霄观测',
    slot: 'main',
    order: 76,

    async mount(host, ctx) {
      this._host = host;
      this._ctx = ctx;
      this._root = null;
      this._data = null;
      this._meta = null;
      this._tab = '1';
      this._spanYears = 3;
      this._favs = readFavs();
      this._sphere = null;
      this._b2 = [];
      this._b2Cat = 'all';
      this._b2Sandbox = false;
      this._sim = null;
      this._b3 = { emo: 75, cap: 10, market: '', act: '', baby: '', sort: 'temp', q: '', favOnly: false };
      this._b4 = { q: '', filter: 'all', sort: 'score', dir: 'desc', view: 'sphere', autoSpin: true, spot: null };
      this._macro = { span: '5y', cat: 'all' };
      this._onKeyDown = (ev) => {
        if (!this._host || this._host.hidden) return;
        if (ev.key === 'Escape') this._hideScoreModal();
      };
      this._onThemeChange = () => {
        if (this._root && this._data && this._tab === '1') {
          drawMainTempChart(this._root.querySelector('[data-chart="1"]'), this._data.branch1, this._spanYears);
        }
      };
      document.addEventListener('keydown', this._onKeyDown);
      document.addEventListener('panel:theme-change', this._onThemeChange);
      ensureCss();
      await this._load();
    },

    async unmount() {
      document.removeEventListener('keydown', this._onKeyDown);
      document.removeEventListener('panel:theme-change', this._onThemeChange);
      this._destroySphere();
      if (this._root && this._root.parentNode) this._root.parentNode.removeChild(this._root);
      this._root = null;
      this._data = null;
      this._meta = null;
    },

    onDeactivate() {
      if (this._sphere) this._sphere.setActive(false);
    },

    onActivate() {
      if (this._sphere) this._sphere.setActive(this._tab === '4' && this._b4.view === 'sphere');
    },

    _destroySphere() {
      if (this._sphere) {
        try { this._sphere.destroy(); } catch (err) { /* ignore */ }
        this._sphere = null;
      }
    },

    async _load() {
      const host = this._host;
      let settled = false;
      const loadTimer = setTimeout(() => {
        if (!settled && this._host === host && !this._data) {
          host.innerHTML = '<div class="dx-loading"><i class="dx-spin" aria-hidden="true"></i><span>大霄观测加载中…</span></div>';
        }
      }, 260);
      let meta = null, data = null;
      try {
        [meta, data] = await Promise.all([
          this._ctx.api.get('/meta').catch(() => null),
          this._ctx.api.get('/latest').catch(() => null),
        ]);
      } finally {
        settled = true;
        clearTimeout(loadTimer);
      }
      this._meta = meta;
      if (!data || data.ok === false || !data.branch1) {
        const reason = (data && (data.reason || data.hint)) || (meta && meta.reason) || '接口无响应';
        host.innerHTML = '<div class="dx-empty"><b>大霄观测还没有产物</b><br>' + esc(reason)
          + '<br>生成命令：<code>python tools/daxiao/jzz_build.py</code></div>';
        return;
      }
      this._data = data;
      this._resetB2State();
      this._resetSimState();
      const d3 = data.branch3 && data.branch3.slider_default;
      if (d3) { this._b3.emo = d3.emo; this._b3.cap = d3.cap; }
      this._renderShell();
    },

    _resetB2State() {
      const rows = (this._data && this._data.branch2 && this._data.branch2.rows) || [];
      this._b2 = rows.map((r) => ({
        pe: r.pe, pct: r.pe_pct, gdp: r.gdp,
        cap: r.sig ? r.sig.cap : '持平',
        hj: r.sig ? r.sig.hj : '不动',
        sb: r.sig ? r.sig.sb : '不动',
        emo: r.sig ? r.sig.emo : '中性',
      }));
    },

    _resetSimState() {
      const b1 = (this._data && this._data.branch1) || {};
      const val = b1.valuation || {};
      const b2Rows = (this._data && this._data.branch2 && this._data.branch2.rows) || [];
      const hs = b2Rows.find((r) => r.code === '000300') || {};
      const emoDef = hs.sig ? hs.sig.emo : '中性';
      this._sim = {
        pe: val.pe != null ? val.pe : (hs.pe != null ? hs.pe : 13.0),
        pePct: val.pct != null ? val.pct : (hs.pe_pct != null ? hs.pe_pct : 50.0),
        gdp: hs.gdp != null ? hs.gdp : 50.0,
        cap: hs.sig ? hs.sig.cap : '持平',
        hj: hs.sig ? hs.sig.hj : '不动',
        sb: hs.sig ? hs.sig.sb : '不动',
        accounts: emoDef, margin: emoDef, funds: emoDef, turnover: emoDef,
      };
    },

    _scoreMap() {
      if (this._scoreMapCache && this._scoreMapSrc === this._data) return this._scoreMapCache;
      const m = new Map();
      const rows = (this._data && this._data.branch4 && this._data.branch4.rows) || [];
      for (const r of rows) m.set(String(r.code), r);
      this._scoreMapCache = m;
      this._scoreMapSrc = this._data;
      return m;
    },

    _toggleFav(code) {
      const c = String(code || '');
      if (!c) return;
      const added = !this._favs.has(c);
      if (added) this._favs.add(c);
      else this._favs.delete(c);
      writeFavs(this._favs);
      try {
        document.dispatchEvent(new CustomEvent('panel:toast', {
          detail: { text: added ? ('★ 已收藏观测标的 ' + c) : ('已取消收藏 ' + c) },
        }));
      } catch (err) { /* ignore */ }
    },

    _syncFavBadges() {
      if (!this._root) return;
      this._root.querySelectorAll('[data-fav-cnt]').forEach((el) => {
        el.textContent = String(this._favs.size);
      });
    },

    _hideScoreModal() {
      const scrim = this._root && this._root.querySelector('[data-modal="score"]');
      if (scrim && !scrim.hidden) scrim.hidden = true;
    },

    _renderShell() {
      const host = this._host, d = this._data, m = this._meta || {};
      const b1 = d.branch1 || {}, b2 = d.branch2 || {}, b3 = d.branch3 || {}, b4 = d.branch4 || {};
      const gen = d.generated_at || m.generated_at || '—';
      const macroInds = (d.macro && d.macro.indicators) || [];
      const cntMap = { '1': null, '2': (b2.rows || []).length, '3': (b3.rows || []).length, '4': (b4.rows || []).length, '5': macroInds.length || 20 };
      this._destroySphere();
      host.innerHTML = '<div class="dx-root">'
        + '<header class="dx-banner pv-card"><div class="dx-banner-left"><div class="dx-banner-title-row">'
        + '  <h2 class="dx-banner-title">大霄战略观测台</h2><span class="dx-drive-pill">真实行情与财报驱动</span></div>'
        + '  <div class="dx-banner-sub">好股票 · 好价格 · 好时机 ｜ ' + ((b2.rows || []).length) + ' 指数相对位置 · 九维全量评分 · 宏观 20 指标（纯观测）</div></div>'
        + '  <div class="dx-banner-right"><div class="dx-fresh-pill"><i class="dx-fresh-dot" aria-hidden="true"></i>'
        + '    <span>看板 <b>' + esc(b1.as_of || '—') + '</b></span><span class="dx-sep-dot">·</span>'
        + '    <span>行情 <b>' + esc(String(b3.as_of || b3.quote_date || '—').replace('T', ' ').slice(0, 16)) + '</b></span><span class="dx-sep-dot">·</span>'
        + '    <span>宏观 <b>' + esc((d.macro && d.macro.as_of) || '—') + '</b></span><span class="dx-sep-dot">·</span>'
        + '    <span>更新 <b>' + esc(String(gen).slice(5, 16)) + '</b></span></div>'
        + '  <button type="button" class="dx-btn" data-act="reload">↻ 刷新</button></div></header>'
        + '<nav class="dx-tabs-bar" aria-label="大霄模块切换">'
        + TABS.map((t) => '<button type="button" class="dx-tab' + (t.key === this._tab ? ' on' : '') + '" data-tab="' + t.key + '">'
          + '<span>' + t.icon + '</span><span>' + esc(t.label) + '</span>'
          + (cntMap[t.key] != null ? '<span class="dx-tab-cnt">' + cntMap[t.key] + '</span>' : '') + '</button>').join('') + '</nav>'
        + TABS.map((t) => '<section class="dx-pane' + (t.key === this._tab ? ' on' : '') + '" data-pane="' + t.key + '"></section>').join('')
        + '<div class="dx-modal-scrim" data-modal="score" hidden></div></div>';

      this._root = host.firstChild;
      const root = this._root;
      root.querySelector('.dx-tabs-bar').addEventListener('click', (ev) => {
        const b = ev.target.closest('[data-tab]');
        if (b) this._switchTab(b.getAttribute('data-tab'));
      });
      root.querySelector('[data-act="reload"]').addEventListener('click', async () => {
        await this._load();
        try {
          document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: '✓ 大霄战略观测台已刷新' } }));
        } catch (err) { /* ignore */ }
      });
      const scrim = root.querySelector('[data-modal="score"]');
      scrim.addEventListener('click', (ev) => { if (ev.target === scrim) this._hideScoreModal(); });

      renderTab1(this);
      renderTab2(this);
      renderTab3(this);
      renderTab4(this);
      renderTab5(this);
    },

    _pane(k) {
      return this._root.querySelector('[data-pane="' + k + '"]');
    },

    _switchTab(k) {
      this._tab = k;
      this._root.querySelectorAll('.dx-tab').forEach((b) => b.classList.toggle('on', b.getAttribute('data-tab') === k));
      this._root.querySelectorAll('.dx-pane').forEach((p) => p.classList.toggle('on', p.getAttribute('data-pane') === k));
      if (k === '1') drawMainTempChart(this._root && this._root.querySelector('[data-chart="1"]'), this._data.branch1, this._spanYears);
      if (this._sphere) this._sphere.setActive(k === '4' && this._b4.view === 'sphere');
    },
  }],
};

function ensureCss() {
  if (typeof document === 'undefined' || document.getElementById(STYLE_ID)) return;
  const st = document.createElement('style');
  st.id = STYLE_ID;
  st.textContent = DAXIAO_CSS;
  document.head.appendChild(st);
}

export { tempOf, zoneOf };
