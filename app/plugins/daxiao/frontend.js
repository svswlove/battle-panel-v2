// 大霄观测 · 前端入口（单行同壳紧凑顶栏 + 4 Tab 收敛 + PEG 预期交叉印章；Node 纯函数单测安全）
import { DAXIAO_CSS } from './frontend/css.js';
import { TABS, esc, escAttr, normCode6, tempOf, zoneOf, indexCodeMeta, describeDxFreshness, buildValuationCrossMap, readFavs, writeFavs } from './frontend/helpers.js';
import { drawMainTempChart } from './frontend/charts.js';
import { renderTab1, renderTab2 } from './frontend/views_12.js';
import { renderTab3, renderTab4 } from './frontend/views_345.js';

const STYLE_ID = 'daxiao-card-css';
const toast = (text) => { try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text } })); } catch (e) { /* ignore */ } };
const silentGet = (api, url) => {
  const run = () => api.get(url, { timeoutMs: 1800 }).catch(() => null);
  return (typeof window !== 'undefined' && typeof window.__v2ShellRunSilent === 'function') ? window.__v2ShellRunSilent(run) : run();
};

export default {
  cards: [{
    id: 'daxiao.main', title: '大霄观测', slot: 'main', order: 76,
    async mount(host, ctx) {
      Object.assign(this, {
        _host: host, _ctx: ctx, _root: null, _data: null, _meta: null, _valCrossMap: new Map(),
        _tab: '1', _poolView: 'list', _spanYears: 3,
        _favs: readFavs(), _sphere: null, _b2: [], _b2Cat: 'all', _b2Sandbox: false, _sim: null,
        _b3: { emo: 75, cap: 10, market: '', act: '', baby: '', sort: 'temp', q: '', scope: 'all' },
        _b4: { q: '', filter: 'all', sort: 'score', dir: 'desc', autoSpin: true, spot: null },
        _macro: { span: '5y', cat: 'all' },
      });
      this._onKeyDown = (ev) => { if (this._host && !this._host.hidden && ev.key === 'Escape') this._hideScoreModal(); };
      this._onThemeChange = () => { if (this._root && this._data && this._tab === '1') drawMainTempChart(this._root.querySelector('[data-chart="1"]'), this._data.branch1, this._spanYears); };
      document.addEventListener('keydown', this._onKeyDown);
      document.addEventListener('panel:theme-change', this._onThemeChange);
      if (typeof document !== 'undefined' && !document.getElementById(STYLE_ID)) document.head.appendChild(Object.assign(document.createElement('style'), { id: STYLE_ID, textContent: DAXIAO_CSS }));
      await this._load();
    },
    async unmount() {
      document.removeEventListener('keydown', this._onKeyDown);
      document.removeEventListener('panel:theme-change', this._onThemeChange);
      this._destroySphere(); this._root?.remove(); this._root = this._data = this._meta = null;
    },
    onDeactivate() { this._sphere?.setActive(false); },
    onActivate() { this._sphere?.setActive(this._tab === '3' && this._poolView === 'sphere'); },
    _destroySphere() { if (this._sphere) { try { this._sphere.destroy(); } catch (e) { /* ignore */ } this._sphere = null; } },
    async _load() {
      const host = this._host;
      let settled = false, meta = null, data = null, valResp = null;
      const loadTimer = setTimeout(() => { if (!settled && this._host === host && !this._data) host.innerHTML = '<div class="dx-loading"><i class="dx-spin" aria-hidden="true"></i><span>大霄观测加载中…</span></div>'; }, 260);
      try {
        [meta, data, valResp] = await Promise.all([
          this._ctx.api.get('/meta').catch(() => null),
          this._ctx.api.get('/latest').catch(() => null),
          silentGet(this._ctx.api, '/api/p/valuation/data'),
        ]);
      } finally { settled = true; clearTimeout(loadTimer); }
      this._meta = meta;
      this._valCrossMap = buildValuationCrossMap(valResp);
      if (!data || data.ok === false || !data.branch1) {
        const reason = data?.reason || data?.hint || meta?.reason || '接口无响应';
        host.innerHTML = `<div class="dx-empty"><b>大霄观测还没有产物</b><br>${esc(reason)}<br>生成命令：<code>python tools/daxiao/jzz_build.py</code></div>`;
        return;
      }
      this._data = data; this._scoreMapCache = null; this._resetB2State(); this._resetSimState();
      if (data.branch3?.slider_default) Object.assign(this._b3, { emo: data.branch3.slider_default.emo, cap: data.branch3.slider_default.cap });
      this._renderShell();
    },
    _resetB2State() {
      this._b2 = (this._data?.branch2?.rows || []).map((r) => ({ pe: r.pe, pct: r.pe_pct, gdp: r.gdp, cap: r.sig?.cap || '持平', hj: r.sig?.hj || '不动', sb: r.sig?.sb || '不动', emo: r.sig?.emo || '中性' }));
    },
    _resetSimState() {
      const val = this._data?.branch1?.valuation || {}, hs = (this._data?.branch2?.rows || []).find((r) => r.code === '000300') || {}, emo = hs.sig?.emo || '中性';
      this._sim = { pe: val.pe ?? hs.pe ?? 13.0, pePct: val.pct ?? hs.pe_pct ?? 50.0, gdp: hs.gdp ?? 50.0, cap: hs.sig?.cap || '持平', hj: hs.sig?.hj || '不动', sb: hs.sig?.sb || '不动', accounts: emo, margin: emo, funds: emo, turnover: emo };
    },
    _scoreMap() {
      if (this._scoreMapCache && this._scoreMapSrc === this._data) return this._scoreMapCache;
      this._scoreMapSrc = this._data;
      const m = new Map();
      for (const r of (this._data?.branch4?.rows || [])) {
        m.set(String(r.code), r);
        m.set(normCode6(r.code), r);
        if (r.ts_code) m.set(String(r.ts_code), r);
      }
      return (this._scoreMapCache = m);
    },
    _toggleFav(code) {
      const c = normCode6(code);
      if (!c) return;
      const added = !this._favs.has(c);
      added ? this._favs.add(c) : this._favs.delete(c);
      writeFavs(this._favs); toast(added ? `★ 已收藏观测标的 ${c}` : `已取消收藏 ${c}`);
    },
    _syncFavBadges() { this._root?.querySelectorAll('[data-fav-cnt]').forEach((el) => { el.textContent = String(this._favs.size); }); },
    _hideScoreModal() { const s = this._root?.querySelector('[data-modal="score"]'); if (s && !s.hidden) s.hidden = true; },
    _pane(k) { return this._root?.querySelector(`[data-pane="${k}"]`) || null; },
    _renderShell() {
      const d = this._data, b2 = d.branch2 || {}, b3 = d.branch3 || {}, b4 = d.branch4 || {};
      const fresh = describeDxFreshness(this._meta, d);
      const poolCnt = (b3.rows || []).length || (b4.rows || []).length;
      const cntMap = { '1': null, '2': (b2.rows || []).length, '3': poolCnt, '4': (d.macro?.indicators || []).length || 20 };
      if (!TABS.some((t) => t.key === this._tab)) this._tab = '1';
      this._destroySphere();
      this._host.innerHTML = `<div class="dx-root">
        <header class="dx-banner card pv-card"><div class="dx-banner-title-row"><h2 class="dx-banner-title">大霄观测台</h2><span class="dx-fresh-pill" data-fresh="${fresh.state}" title="${escAttr(fresh.tip)}"><i class="dx-fresh-dot" aria-hidden="true"></i><b>${esc(fresh.badge)}</b><span> · ${esc(fresh.detail)}</span></span><nav class="dx-tabs-bar" data-pv-glide="pill" role="tablist" aria-label="大霄模块切换">${TABS.map((t) => `<button type="button" role="tab" aria-selected="${t.key === this._tab}" class="dx-tab${t.key === this._tab ? ' on' : ''}" data-tab="${t.key}"><span>${esc(t.label)}</span>${cntMap[t.key] != null ? `<span class="dx-tab-cnt">${cntMap[t.key]}</span>` : ''}</button>`).join('')}</nav></div>
          <div class="dx-banner-right"><button type="button" class="dx-btn" data-act="reload" title="重新读取最新大霄战略观测快照">重新载入</button></div></header>
        ${TABS.map((t) => `<section class="dx-pane${t.key === this._tab ? ' on' : ''}" data-pane="${t.key}"></section>`).join('')}<div class="dx-modal-scrim" data-modal="score" hidden></div></div>`;
      const root = this._root = this._host.firstChild, scrim = root.querySelector('[data-modal="score"]'), reloadBtn = root.querySelector('[data-act="reload"]');
      root.querySelector('.dx-tabs-bar').onclick = (ev) => { const b = ev.target.closest('[data-tab]'); if (b) this._switchTab(b.getAttribute('data-tab')); };
      reloadBtn.onclick = async () => {
        reloadBtn.disabled = true; reloadBtn.textContent = '载入中…';
        try { await this._load(); toast('✓ 大霄观测台已重新载入'); } finally { reloadBtn.disabled = false; reloadBtn.textContent = '重新载入'; }
      };
      scrim.onclick = (ev) => { if (ev.target === scrim) this._hideScoreModal(); };
      [renderTab1, renderTab2, renderTab3, renderTab4].forEach((fn) => fn(this));
    },
    _switchTab(rawKey) {
      const k = rawKey === '5' ? '4' : rawKey;
      if (!TABS.some((t) => t.key === k) || k === this._tab) return;
      this._tab = k;
      this._root.querySelectorAll('.dx-tab').forEach((b) => { const on = b.getAttribute('data-tab') === k; b.classList.toggle('on', on); b.setAttribute('aria-selected', String(on)); });
      this._root.querySelectorAll('.dx-pane').forEach((p) => p.classList.toggle('on', p.getAttribute('data-pane') === k));
      const outer = this._host?.closest?.('#stage') || this._host?.parentElement;
      if (outer) outer.scrollTop = 0;
      if (k === '1') drawMainTempChart(this._root?.querySelector('[data-chart="1"]'), this._data.branch1, this._spanYears);
      this._sphere?.setActive(k === '3' && this._poolView === 'sphere');
    },
  }],
};

export { tempOf, zoneOf, indexCodeMeta, buildValuationCrossMap };
