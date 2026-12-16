// 大霄观测 · 前端入口（Node 纯函数单测安全：顶层不触碰 document / window / localStorage）
import { DAXIAO_CSS } from './frontend/css.js';
import { TABS, esc, tempOf, zoneOf, readFavs, writeFavs } from './frontend/helpers.js';
import { drawMainTempChart } from './frontend/charts.js';
import { renderTab1, renderTab2 } from './frontend/views_12.js';
import { renderTab3, renderTab4, renderTab5 } from './frontend/views_345.js';

const STYLE_ID = 'daxiao-card-css';
const toast = (text) => { try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text } })); } catch (err) { /* ignore */ } };

export default {
  cards: [{
    id: 'daxiao.main', title: '大霄观测', slot: 'main', order: 76,

    async mount(host, ctx) {
      Object.assign(this, {
        _host: host, _ctx: ctx, _root: null, _data: null, _meta: null, _tab: '1', _spanYears: 3,
        _favs: readFavs(), _sphere: null, _b2: [], _b2Cat: 'all', _b2Sandbox: false, _sim: null,
        _b3: { emo: 75, cap: 10, market: '', act: '', baby: '', sort: 'temp', q: '', favOnly: false },
        _b4: { q: '', filter: 'all', sort: 'score', dir: 'desc', view: 'sphere', autoSpin: true, spot: null },
        _macro: { span: '5y', cat: 'all' },
      });
      this._onKeyDown = (ev) => { if (this._host && !this._host.hidden && ev.key === 'Escape') this._hideScoreModal(); };
      this._onThemeChange = () => { if (this._root && this._data && this._tab === '1') drawMainTempChart(this._root.querySelector('[data-chart="1"]'), this._data.branch1, this._spanYears); };
      document.addEventListener('keydown', this._onKeyDown);
      document.addEventListener('panel:theme-change', this._onThemeChange);
      if (typeof document !== 'undefined' && !document.getElementById(STYLE_ID)) {
        const st = document.createElement('style');
        st.id = STYLE_ID; st.textContent = DAXIAO_CSS;
        document.head.appendChild(st);
      }
      await this._load();
    },

    async unmount() {
      document.removeEventListener('keydown', this._onKeyDown);
      document.removeEventListener('panel:theme-change', this._onThemeChange);
      this._destroySphere();
      this._root?.remove();
      this._root = this._data = this._meta = null;
    },

    onDeactivate() { this._sphere?.setActive(false); },
    onActivate() { this._sphere?.setActive(this._tab === '4' && this._b4.view === 'sphere'); },
    _destroySphere() { if (this._sphere) { try { this._sphere.destroy(); } catch (err) { /* ignore */ } this._sphere = null; } },

    async _load() {
      const host = this._host;
      let settled = false, meta = null, data = null;
      const loadTimer = setTimeout(() => {
        if (!settled && this._host === host && !this._data) host.innerHTML = '<div class="dx-loading"><i class="dx-spin" aria-hidden="true"></i><span>大霄观测加载中…</span></div>';
      }, 260);
      try {
        [meta, data] = await Promise.all([this._ctx.api.get('/meta').catch(() => null), this._ctx.api.get('/latest').catch(() => null)]);
      } finally { settled = true; clearTimeout(loadTimer); }
      this._meta = meta;
      if (!data || data.ok === false || !data.branch1) {
        const reason = (data && (data.reason || data.hint)) || (meta && meta.reason) || '接口无响应';
        host.innerHTML = `<div class="dx-empty"><b>大霄观测还没有产物</b><br>${esc(reason)}<br>生成命令：<code>python tools/daxiao/jzz_build.py</code></div>`;
        return;
      }
      this._data = data;
      this._resetB2State();
      this._resetSimState();
      if (data.branch3?.slider_default) Object.assign(this._b3, { emo: data.branch3.slider_default.emo, cap: data.branch3.slider_default.cap });
      this._renderShell();
    },

    _resetB2State() {
      this._b2 = (this._data?.branch2?.rows || []).map((r) => ({
        pe: r.pe, pct: r.pe_pct, gdp: r.gdp,
        cap: r.sig?.cap || '持平', hj: r.sig?.hj || '不动', sb: r.sig?.sb || '不动', emo: r.sig?.emo || '中性',
      }));
    },

    _resetSimState() {
      const val = this._data?.branch1?.valuation || {};
      const hs = (this._data?.branch2?.rows || []).find((r) => r.code === '000300') || {};
      const emoDef = hs.sig?.emo || '中性';
      this._sim = {
        pe: val.pe ?? hs.pe ?? 13.0, pePct: val.pct ?? hs.pe_pct ?? 50.0, gdp: hs.gdp ?? 50.0,
        cap: hs.sig?.cap || '持平', hj: hs.sig?.hj || '不动', sb: hs.sig?.sb || '不动',
        accounts: emoDef, margin: emoDef, funds: emoDef, turnover: emoDef,
      };
    },

    _scoreMap() {
      if (this._scoreMapCache && this._scoreMapSrc === this._data) return this._scoreMapCache;
      this._scoreMapCache = new Map((this._data?.branch4?.rows || []).map((r) => [String(r.code), r]));
      this._scoreMapSrc = this._data;
      return this._scoreMapCache;
    },

    _toggleFav(code) {
      const c = String(code || '');
      if (!c) return;
      const added = !this._favs.has(c);
      added ? this._favs.add(c) : this._favs.delete(c);
      writeFavs(this._favs);
      toast(added ? `★ 已收藏观测标的 ${c}` : `已取消收藏 ${c}`);
    },

    _syncFavBadges() { this._root?.querySelectorAll('[data-fav-cnt]').forEach((el) => { el.textContent = String(this._favs.size); }); },
    _hideScoreModal() { const scrim = this._root?.querySelector('[data-modal="score"]'); if (scrim && !scrim.hidden) scrim.hidden = true; },
    _pane(k) { return this._root.querySelector(`[data-pane="${k}"]`); },

    _renderShell() {
      const d = this._data, b1 = d.branch1 || {}, b2 = d.branch2 || {}, b3 = d.branch3 || {}, b4 = d.branch4 || {};
      const gen = d.generated_at || this._meta?.generated_at || '—';
      const cntMap = { '1': null, '2': (b2.rows || []).length, '3': (b3.rows || []).length, '4': (b4.rows || []).length, '5': (d.macro?.indicators || []).length || 20 };
      this._destroySphere();
      this._host.innerHTML = `<div class="dx-root">
        <header class="dx-banner pv-card"><div class="dx-banner-left"><div class="dx-banner-title-row">
          <h2 class="dx-banner-title">大霄战略观测台</h2><span class="dx-drive-pill">真实行情与财报驱动</span></div>
          <div class="dx-banner-sub">好股票 · 好价格 · 好时机 ｜ ${(b2.rows || []).length} 指数相对位置 · 九维全量评分 · 宏观 20 指标（纯观测）</div></div>
          <div class="dx-banner-right"><div class="dx-fresh-pill"><i class="dx-fresh-dot" aria-hidden="true"></i>
            <span>看板 <b>${esc(b1.as_of || '—')}</b></span><span class="dx-sep-dot">·</span>
            <span>行情 <b>${esc(String(b3.as_of || b3.quote_date || '—').replace('T', ' ').slice(0, 16))}</b></span><span class="dx-sep-dot">·</span>
            <span>宏观 <b>${esc(d.macro?.as_of || '—')}</b></span><span class="dx-sep-dot">·</span>
            <span>更新 <b>${esc(String(gen).slice(5, 16))}</b></span></div>
          <button type="button" class="dx-btn" data-act="reload">↻ 刷新</button></div></header>
        <nav class="dx-tabs-bar" aria-label="大霄模块切换">${TABS.map((t) =>
          `<button type="button" class="dx-tab${t.key === this._tab ? ' on' : ''}" data-tab="${t.key}"><span>${t.icon}</span><span>${esc(t.label)}</span>${cntMap[t.key] != null ? `<span class="dx-tab-cnt">${cntMap[t.key]}</span>` : ''}</button>`).join('')}</nav>
        ${TABS.map((t) => `<section class="dx-pane${t.key === this._tab ? ' on' : ''}" data-pane="${t.key}"></section>`).join('')}
        <div class="dx-modal-scrim" data-modal="score" hidden></div></div>`;

      const root = this._root = this._host.firstChild;
      root.querySelector('.dx-tabs-bar').addEventListener('click', (ev) => { const b = ev.target.closest('[data-tab]'); if (b) this._switchTab(b.getAttribute('data-tab')); });
      root.querySelector('[data-act="reload"]').addEventListener('click', async () => { await this._load(); toast('✓ 大霄战略观测台已刷新'); });
      const scrim = root.querySelector('[data-modal="score"]');
      scrim.addEventListener('click', (ev) => { if (ev.target === scrim) this._hideScoreModal(); });
      [renderTab1, renderTab2, renderTab3, renderTab4, renderTab5].forEach((fn) => fn(this));
    },

    _switchTab(k) {
      this._tab = k;
      this._root.querySelectorAll('.dx-tab').forEach((b) => b.classList.toggle('on', b.getAttribute('data-tab') === k));
      this._root.querySelectorAll('.dx-pane').forEach((p) => p.classList.toggle('on', p.getAttribute('data-pane') === k));
      if (k === '1') drawMainTempChart(this._root?.querySelector('[data-chart="1"]'), this._data.branch1, this._spanYears);
      this._sphere?.setActive(k === '4' && this._b4.view === 'sphere');
    },
  }],
};

export { tempOf, zoneOf };
