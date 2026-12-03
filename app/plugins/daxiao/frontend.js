// ============================================================================
// 大霄观测 · 前端（projects/panel-v2/app/plugins/daxiao）
// ----------------------------------------------------------------------------
// 对标 https://jzzglod.site/ 四大核心模块视觉与交互，并严格遵守：
//   ① 底部区间看板：市场位置温度（5因子+双轴图）+ 手动情景测算器 + 宽基指数PE卡片墙
//   ② 入场点·摘苹果：顶部4档统计与结论 + 13列可编辑实时重算判定表
//   ③ 全市场好股票：双温度滑块 + 动态汇总 + 深市主板过滤 + 本地收藏 + 18列明文表
//   ④ 股票评分卡：3D 好股票星图 + 5列精品卡片墙 + 九维拆解详情弹窗
//
// 硬约束：
//   - 不改后端 calc 口径：分支一与分支二不合并；缺数据如实标「缺失」；
//   - 零裸 #hex，全部走 themes.css 语义 token；
//   - Node 纯函数单测 direct import：顶层不触碰 document / window / localStorage。
// ============================================================================

import { DAXIAO_CSS } from './frontend/css.js';
import { createSphere } from './frontend/sphere.js';

const STYLE_ID = 'daxiao-card-css';
const LS_FAVS = 'panel_daxiao_favs_v1';

// 情绪 / 资金映射（与 calc.py::EMO_MAP / CAP_MAP 同值，原站 emoMap/capMap）
const EMO = { '极度恐惧': 10, '偏冷': 30, '中性': 50, '偏热': 70, '极度贪婪': 90 };
const CAP = { '增持': 10, '持平': 50, '减持': 90, '入场': 10, '不动': 50, '退出': 90 };
const EMO_OPTS = ['极度恐惧', '偏冷', '中性', '偏热', '极度贪婪'];
const CAP_OPTS = ['增持', '持平', '减持'];
const FLOW_OPTS = ['入场', '不动', '退出'];
const SIM_EMO_OPTS = ['极度恐惧', '偏冷', '中性', '偏热', '极度贪婪'];

const MARKETS = ['沪市主板', '深市主板', '创业板', '科创板'];
const ACTS = ['买入·重仓播种', '买入·分批接筹', '观望·持有不追', '卖出·摘熟苹果止盈'];
const BABIES = ['贴合婴儿底', '已脱离底部', '已反弹'];

const TABS = [
  { key: '1', icon: '🌡️', label: '底部区间看板' },
  { key: '2', icon: '📈', label: '指数相对位置' },
  { key: '3', icon: '🏆', label: '全市场好股票' },
  { key: '4', icon: '⭐', label: '股票评分卡' },
  { key: '5', icon: '🌐', label: '宏观经济' },
];

const MACRO_CAT_META = [
  { key: '景气前瞻', title: '景气前瞻类 · 领先指标', icon: '🧭', cls: 'cat-lead' },
  { key: '宏观基本面', title: '宏观基本面类 · 总量验证', icon: '🏛️', cls: 'cat-base' },
  { key: '价格与通胀', title: '价格与通胀类 · 周期与政策', icon: '🌡️', cls: 'cat-price' },
  { key: '行业细分', title: '行业细分景气类 · 板块轮动', icon: '🏭', cls: 'cat-ind' },
];
const MACRO_SPANS = [
  { key: '1y', label: '近1年', months: 12, quarters: 4 },
  { key: '3y', label: '近3年', months: 36, quarters: 12 },
  { key: '5y', label: '近5年', months: 60, quarters: 20 },
  { key: '10y', label: '近10年', months: 120, quarters: 40 },
  { key: 'all', label: '全部（最久）', months: 99999, quarters: 99999 },
];

// ---------------------------------------------------------------- 纯函数工具（Node 单测安全）

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const escAttr = (s) => esc(s);
const num = (v, d) => (v == null || v === '' || isNaN(Number(v))) ? '—' : Number(v).toFixed(d == null ? 1 : d);
const sgn = (v, d) => (v == null || isNaN(Number(v))) ? '—' : (Number(v) > 0 ? '+' : '') + Number(v).toFixed(d == null ? 2 : d);
const fmt2 = (v) => (v == null || v === '' || isNaN(Number(v))) ? '' : Number(v).toFixed(2);
const clsNum = (v) => (v == null || isNaN(Number(v))) ? 'dx-flat' : (Number(v) > 0 ? 'dx-up' : (Number(v) < 0 ? 'dx-down' : 'dx-flat'));

function zoneOf(t) {
  if (t == null) return ['缺失', '缺失', 'mid'];
  if (t <= 25) return ['钻石底区', '买入·重仓播种', 'buy'];
  if (t <= 45) return ['婴儿底区', '买入·分批接筹', 'buy'];
  if (t <= 65) return ['合理区', '观望·持有不追', 'watch'];
  return ['地球顶区', '卖出·摘熟苹果止盈', 'sell'];
}

function pillClsOf(t) {
  if (t == null) return 'neutral';
  if (t <= 25) return 'diamond';
  if (t <= 45) return 'baby';
  if (t <= 65) return 'fair';
  return 'top';
}

function gradePillCls(r) {
  if (!r || r.partial) return 'neutral';
  if (r.grade === '极品好股') return 'diamond';
  if (r.grade === '优质好股') return 'baby';
  if (r.grade === '一般好股') return 'fair';
  return 'top';
}

function oneLiner(t) {
  if (t == null) return '缺失';
  if (t <= 25) return '便宜了就分批买好货';
  if (t <= 45) return '恐慌中收集筹码';
  if (t <= 65) return '持有优质资产等兑现';
  return '高估了，成熟果实该摘了';
}

function tempOf(pePct, emo, cap) {
  if (pePct == null || emo == null || cap == null) return null;
  const raw = 0.5 * pePct + 0.3 * emo + 0.2 * cap;
  return Math.round(raw * 10) / 10;
}

function starsHtml(stars) {
  if (stars == null) return '<span class="dx-muted">[缺失]</span>';
  const pct = Math.max(0, Math.min(100, stars / 5 * 100));
  return '<span class="dx-stars" title="' + num(stars, 1) + ' / 5★"><span>★★★★★</span><span class="dx-stars-fg" style="width:' + pct.toFixed(1) + '%">★★★★★</span></span>';
}

function levelColor(v) {
  if (v == null) return 'var(--dim)';
  if (v <= 25) return 'var(--down-ink,var(--down))';
  if (v <= 45) return 'color-mix(in srgb,var(--down) 70%,var(--warn))';
  if (v <= 65) return 'var(--warn-ink,var(--warn))';
  return 'var(--up-ink,var(--up))';
}

function scoreColor(s) {
  if (s == null) return 'var(--dim)';
  if (s >= 80) return 'var(--down-ink,var(--down))';
  if (s >= 65) return 'color-mix(in srgb,var(--down) 75%,var(--warn))';
  if (s >= 50) return 'var(--warn-ink,var(--warn))';
  return 'var(--up-ink,var(--up))';
}

function distColor(v) {
  if (v == null) return 'var(--dim)';
  if (v <= 10) return 'var(--down-ink,var(--down))';
  if (v <= 20) return 'var(--warn-ink,var(--warn))';
  return 'var(--up-ink,var(--up))';
}

function mktTag(code, market) {
  const c = String(code || '');
  if (c.startsWith('688') || market === '科创板') return ['科', 'kc'];
  if (c.startsWith('300') || c.startsWith('301') || market === '创业板') return ['创', 'cy'];
  if (c.startsWith('6') || market === '沪市主板') return ['沪', 'sh'];
  return ['深', 'sz'];
}

function parseInputNumber(el) {
  const v = Number(String(el.value || '').replace(/[%,\s]/g, ''));
  return isFinite(v) ? v : null;
}

function readFavs() {
  try {
    const raw = JSON.parse(localStorage.getItem(LS_FAVS) || '[]');
    return new Set(Array.isArray(raw) ? raw.map(String) : []);
  } catch (err) {
    return new Set();
  }
}

function writeFavs(set) {
  try {
    localStorage.setItem(LS_FAVS, JSON.stringify(Array.from(set)));
  } catch (err) { /* 隐私模式忽略 */ }
}

function thermoBarHtml(val, label, tall) {
  const clamped = Math.max(0, Math.min(100, val == null ? 0 : Number(val)));
  const bubbleLeft = Math.max(7, Math.min(93, clamped));
  return '<div class="dx-thermo-box">'
    + '<div class="dx-thermo-bubble" style="left:' + bubbleLeft.toFixed(1) + '%">' + esc(label || (num(val, 1) + ' 分')) + '</div>'
    + '<div class="dx-thermo-track' + (tall ? ' tall' : '') + '">'
    + '<i class="dx-thermo-needle" style="left:' + clamped.toFixed(1) + '%"></i>'
    + '</div>'
    + '<div class="dx-thermo-marks">'
    + '<span>0 钻石底</span>'
    + '<span style="left:25%">25 婴儿底</span>'
    + '<span style="left:45%">45 合理</span>'
    + '<span style="left:65%">65 过热</span>'
    + '<span>100 地球顶</span>'
    + '</div>'
    + '</div>';
}

// ---------------------------------------------------------------- 卡片导出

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
        if (ev.key === 'Escape') this._hideScoreModal();
      };
      document.addEventListener('keydown', this._onKeyDown);
      ensureCss();
      await this._load();
    },

    async unmount() {
      document.removeEventListener('keydown', this._onKeyDown);
      this._destroySphere();
      if (this._root && this._root.parentNode) this._root.parentNode.removeChild(this._root);
      this._root = null;
      this._data = null;
      this._meta = null;
    },

    _destroySphere() {
      if (this._sphere) {
        try { this._sphere.destroy(); } catch (err) { /* ignore */ }
        this._sphere = null;
      }
    },

    async _load() {
      const host = this._host;
      host.innerHTML = '<div class="dx-loading"><i class="dx-spin" aria-hidden="true"></i><span>大霄观测加载中…</span></div>';
      const [meta, data] = await Promise.all([
        this._ctx.api.get('/meta').catch(() => null),
        this._ctx.api.get('/latest').catch(() => null),
      ]);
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
        accounts: emoDef,
        margin: emoDef,
        funds: emoDef,
        turnover: emoDef,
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
      if (this._favs.has(c)) this._favs.delete(c);
      else this._favs.add(c);
      writeFavs(this._favs);
    },

    _renderShell() {
      const host = this._host;
      const d = this._data;
      const m = this._meta || {};
      const b1 = d.branch1 || {};
      const b2 = d.branch2 || {};
      const b3 = d.branch3 || {};
      const b4 = d.branch4 || {};
      const gen = d.generated_at || m.generated_at || '—';
      const macroInds = (d.macro && d.macro.indicators) || [];
      const cntMap = {
        '1': null,
        '2': (b2.rows || []).length,
        '3': (b3.rows || []).length,
        '4': (b4.rows || []).length,
        '5': macroInds.length || 20,
      };
      this._destroySphere();
      host.innerHTML = '<div class="dx-root">'
        + '<header class="dx-banner">'
        + '  <div class="dx-banner-left">'
        + '    <div class="dx-banner-title-row">'
        + '      <h2 class="dx-banner-title">大霄战略观测台</h2>'
        + '      <span class="dx-drive-pill">真实行情与财报驱动</span>'
        + '    </div>'
        + '    <div class="dx-banner-sub">好股票 · 好价格 · 好时机 ｜ ' + ((b2.rows || []).length) + ' 指数相对位置 · 九维全量评分 · 宏观 20 指标（纯观测）</div>'
        + '  </div>'
        + '  <div class="dx-banner-right">'
        + '    <div class="dx-fresh-pill">'
        + '      <i class="dx-fresh-dot" aria-hidden="true"></i>'
        + '      <span>看板 <b>' + esc(b1.as_of || '—') + '</b></span>'
        + '      <span class="dx-sep-dot">·</span>'
        + '      <span>行情 <b>' + esc(String(b3.as_of || b3.quote_date || '—').replace('T', ' ').slice(0, 16)) + '</b></span>'
        + '      <span class="dx-sep-dot">·</span>'
        + '      <span>宏观 <b>' + esc((d.macro && d.macro.as_of) || '—') + '</b></span>'
        + '      <span class="dx-sep-dot">·</span>'
        + '      <span>更新 <b>' + esc(String(gen).slice(5, 16)) + '</b></span>'
        + '    </div>'
        + '    <button type="button" class="dx-btn" data-act="reload">↻ 刷新</button>'
        + '  </div>'
        + '</header>'
        + '<nav class="dx-tabs-bar" aria-label="大霄模块切换">'
        + TABS.map((t) => '<button type="button" class="dx-tab' + (t.key === this._tab ? ' on' : '') + '" data-tab="' + t.key + '">'
          + '<span>' + t.icon + '</span><span>' + esc(t.label) + '</span>'
          + (cntMap[t.key] != null ? '<span class="dx-tab-cnt">' + cntMap[t.key] + '</span>' : '')
          + '</button>').join('')
        + '</nav>'
        + TABS.map((t) => '<section class="dx-pane' + (t.key === this._tab ? ' on' : '') + '" data-pane="' + t.key + '"></section>').join('')
        + '<div class="dx-modal-scrim" data-modal="score" hidden></div>'
        + '</div>';

      this._root = host.firstChild;
      const root = this._root;
      root.querySelector('.dx-tabs-bar').addEventListener('click', (ev) => {
        const b = ev.target.closest('[data-tab]');
        if (!b) return;
        this._switchTab(b.getAttribute('data-tab'));
      });
      root.querySelector('[data-act="reload"]').addEventListener('click', () => { this._load(); });

      const scrim = root.querySelector('[data-modal="score"]');
      scrim.addEventListener('click', (ev) => {
        if (ev.target === scrim) this._hideScoreModal();
      });

      this._renderTab1();
      this._renderTab2();
      this._renderTab3();
      this._renderTab4();
      this._renderTab5();
    },

    _pane(k) {
      return this._root.querySelector('[data-pane="' + k + '"]');
    },

    _switchTab(k) {
      this._tab = k;
      this._root.querySelectorAll('.dx-tab').forEach((b) => b.classList.toggle('on', b.getAttribute('data-tab') === k));
      this._root.querySelectorAll('.dx-pane').forEach((p) => p.classList.toggle('on', p.getAttribute('data-pane') === k));
      if (k === '1') this._drawChart();
      if (this._sphere) this._sphere.setActive(k === '4' && this._b4.view === 'sphere');
    },

    // ------------------------------------------------------------ ① 底部区间看板

    _renderTab1() {
      const b = this._data.branch1;
      const [zone, act] = zoneOf(b.temp);
      const pCls = pillClsOf(b.temp);
      const dv = b.temp != null && b.temp_prev != null ? b.temp - b.temp_prev : null;
      const d20 = b.temp != null && b.temp_20d_ago != null ? b.temp - b.temp_20d_ago : null;
      const arrow = (v) => v == null ? '—' : (v > 0 ? '↑' : (v < 0 ? '↓' : '→'));
      const val = b.valuation || {};

      const factorsHtml = (b.factors || []).map((f) => {
        const c = levelColor(f.value);
        const stale = f.key === 'val' && b.pe_stale;
        const staleTxt = stale ? '（PE 截至 ' + esc(b.pe_as_of || '—') + '）' : '';
        return '<div class="dx-fac" title="' + escAttr(f.hint + staleTxt) + '">'
          + '<div class="dx-fac-top"><span class="dx-fac-name">' + esc(f.name) + (stale ? ' <span class="dx-warn">滞后</span>' : '') + '</span><span class="dx-fac-w">权重 ' + esc(f.weight) + '%</span></div>'
          + '<div class="dx-fac-val-row"><span class="dx-fac-v" style="color:' + c + '">' + num(f.value, 1) + '</span><span class="dx-fac-contrib">贡献 ' + num(f.contrib, 1) + '</span></div>'
          + '<div class="dx-fac-track"><i class="dx-fac-fill" style="width:' + Math.max(0, Math.min(100, f.value || 0)) + '%;background:' + c + '"></i></div>'
          + '<div class="dx-fac-desc">' + esc(f.desc) + staleTxt + '</div>'
          + '</div>';
      }).join('');

      const b2Rows = (this._data.branch2 && this._data.branch2.rows) || [];
      const peCards = b2Rows.map((r) => {
        const [rz] = zoneOf(r.pe_pct);
        const rCls = pillClsOf(r.pe_pct);
        const c = levelColor(r.pe_pct);
        const pct = Math.max(0, Math.min(100, r.pe_pct == null ? 0 : r.pe_pct));
        const pPct = r.price_pct == null ? null : Math.max(0, Math.min(100, r.price_pct));
        return '<div class="dx-pe-card">'
          + '<div class="dx-pe-top"><span class="dx-pe-name">' + esc(r.name) + ' <small class="dx-muted">' + esc(r.code) + '</small></span><span class="dx-pe-win">' + esc(r.type || '宽基') + ' · ' + esc(r.pe_window_type || '2012起') + '</span></div>'
          + '<div class="dx-pe-val-row"><span class="dx-pe-val">' + (r.pe == null ? '—' : 'PE ' + num(r.pe, 2)) + '</span><span class="dx-pill ' + rCls + '">PE分位 ' + num(r.pe_pct, 1) + '%</span></div>'
          + '<div class="dx-pe-bar"><div class="dx-pe-fill" style="width:' + pct.toFixed(1) + '%;background:' + c + '"></div></div>'
          + '<div class="dx-pe-foot"><span>点位 <b>' + (r.close == null ? '—' : num(r.close, 2)) + '</b>' + (pPct == null ? '' : '（3年位置 ' + num(pPct, 0) + '%）') + '</span><span>' + esc(rz) + '</span></div>'
          + '</div>';
      }).join('');

      const simS = this._sim || {};
      const simCap = (CAP[simS.cap] + CAP[simS.hj] + CAP[simS.sb]) / 3;
      const simEmo = (EMO[simS.accounts] + EMO[simS.margin] + EMO[simS.funds] + EMO[simS.turnover]) / 4;
      const simT = tempOf(simS.pePct, simEmo, simCap);
      const [simZone] = zoneOf(simT);

      this._pane('1').innerHTML = ''
        // 段一：真实行情驱动温度主卡
        + '<div class="dx-card">'
        + '  <div class="dx-card-hd">'
        + '    <div class="dx-card-title"><h2>市场位置温度</h2><span class="dx-pill accent">真实行情驱动</span><span class="dx-card-sub">' + esc(b.index_name || '沪深300') + ' 日线 + 5 个可复现因子加权</span></div>'
        + '    <div class="dx-card-meta">点位 <b>' + num(b.index_close, 2) + '</b> ｜ 数据日 <b>' + esc(b.as_of) + '</b>' + (b.pe_stale ? ' · PE 滞后至 ' + esc(b.pe_as_of) : '') + '</div>'
        + '  </div>'
        + '  <div class="dx-mp-main">'
        + '    <div class="dx-mp-score">'
        + '      <div class="dx-mp-big"><b style="color:' + levelColor(b.temp) + '">' + num(b.temp, 1) + '</b><span>分 / 100</span></div>'
        + '      <div class="dx-mp-zone-row"><span class="dx-pill ' + pCls + '">' + esc(zone) + '</span><span class="dx-mp-act">' + esc(act) + '</span></div>'
        + '      <div class="dx-delta-list">'
        + '        <div class="dx-delta-item"><span>较前一日</span><b class="' + clsNum(dv) + '">' + arrow(dv) + ' ' + num(Math.abs(dv || 0), 1) + '</b></div>'
        + '        <div class="dx-delta-item"><span>近 20 交易日</span><b class="' + clsNum(d20) + '">' + arrow(d20) + ' ' + num(Math.abs(d20 || 0), 1) + '</b></div>'
        + '        <div class="dx-delta-item"><span>指数近 20 日</span><b class="' + clsNum(b.index_chg_20d) + '">' + sgn(b.index_chg_20d, 2) + '%</b></div>'
        + '      </div>'
        + '    </div>'
        + '    <div class="dx-mp-right">'
        +        thermoBarHtml(b.temp, '当前位置 ' + num(b.temp, 1) + ' 分', false)
        + '      <div class="dx-callout"><span><b>策略结论：</b>' + esc(act) + ' —— ' + esc(oneLiner(b.temp)) + '。</span><span class="dx-muted">越冷越低估 · 越热越谨慎</span></div>'
        + '    </div>'
        + '  </div>'
        + '  <div class="dx-facs">' + factorsHtml + '</div>'
        + '  <div class="dx-chart-hd">'
        + '    <div class="dx-card-title"><b>市场位置温度 与 沪深300 走势对照</b>'
        + '      <div class="dx-chart-legend">'
        + '        <span class="dx-lg-item"><i class="dx-lg-swatch" style="background:var(--accent)"></i>温度（左轴 0–100）</span>'
        + '        <span class="dx-lg-item"><i class="dx-lg-swatch" style="background:var(--dim)"></i>沪深300（右轴）</span>'
        + '      </div>'
        + '    </div>'
        + '    <div class="dx-span-seg" data-spans="1">'
        + '      <button type="button" data-span="1"' + (this._spanYears === 1 ? ' class="on"' : '') + '>近1年</button>'
        + '      <button type="button" data-span="2"' + (this._spanYears === 2 ? ' class="on"' : '') + '>近2年</button>'
        + '      <button type="button" data-span="3"' + (this._spanYears === 3 ? ' class="on"' : '') + '>近3年</button>'
        + '    </div>'
        + '  </div>'
        + '  <div class="dx-chart" data-chart="1"></div>'
        + '  <details class="dx-details"><summary>算法口径与数据来源说明（点击展开）</summary>'
        + '    <div class="dx-details-body">'
        + '      <div><b>PE 分位窗口差异：</b>中证口径 2012 起，原站为乐咕 2005 起，窗口不同分位不可直接对比。</div>'
        + '      <div>估值项：中证 index-perf 的 PE ' + num(val.pe, 2) + '，分位 ' + num(val.pct, 2) + '%（样本 ' + esc(val.n || 0) + ' 个交易日，自 ' + esc(val.first || '—') + '）。</div>'
        + (b.pe_stale ? '<div class="dx-warn">PE 实际数据日 ' + esc(b.pe_as_of || '—') + '，点位日 ' + esc(b.as_of || '—') + '（中证当日 PE 尚未发布）。</div>' : '')
        + '      <div>' + esc(b.method || '') + '。价格位置/均线/动量/成交额均来自东财沪深300 日线，不使用未来数据。</div>'
        + '    </div>'
        + '  </details>'
        + '</div>'
        // 段二：可折叠情景测算沙盘（默认已用当日沪深300自动实盘值预填，避免误解为需手动输入）
        + '<div class="dx-card">'
        + '  <details class="dx-sim-fold">'
        + '    <summary class="dx-sim-fold-sum">'
        + '      <div class="dx-sim-fold-left">'
        + '        <h2 style="margin:0;font-size:0.95rem">🧪 底部温度 · 极端情景沙盘推演</h2>'
        + '        <span class="dx-pill accent">已按今日实盘自动预填</span>'
        + '        <span class="dx-pill ' + pillClsOf(simT) + '" data-sim-head="1">当前沪深300 推演 ' + num(simT, 1) + ' 分 · ' + esc(simZone) + '</span>'
        + '      </div>'
        + '      <div class="dx-sim-fold-right">'
        + '        <span>仅作假定压力测试，日常无需手填 · 点击展开调整参数 ▾</span>'
        + '      </div>'
        + '    </summary>'
        + '    <div style="display:flex;justify-content:flex-end;margin-bottom:10px">'
        + '      <button type="button" class="dx-btn mini" data-act="sim-reset">↺ 恢复今日自动实盘值</button>'
        + '    </div>'
        + '    <div class="dx-sim-grid" data-sim-box="1"></div>'
        + '  </details>'
        + '</div>'
        // 段三：指数相对位置速览卡片墙
        + '<div class="dx-card">'
        + '  <div class="dx-card-hd">'
        + '    <div class="dx-card-title"><h2>📈 指数相对位置速览</h2><span class="dx-card-sub">宽基 · 双创 · 风格 ' + b2Rows.length + ' 大指数实时估值与近3年点位位置</span></div>'
        + '    <div style="display:flex;align-items:center;gap:8px">'
        + '      <span class="dx-card-meta">数据日 <b>' + esc((this._data.branch2 && this._data.branch2.as_of) || '—') + '</b></span>'
        + '      <button type="button" class="dx-btn mini" data-go-tab="2">详情与温度判定 →</button>'
        + '    </div>'
        + '  </div>'
        + '  <div class="dx-pe-grid">' + peCards + '</div>'
        + '</div>';

      const pane1 = this._pane('1');
      const goT2 = pane1.querySelector('[data-go-tab="2"]');
      if (goT2) goT2.addEventListener('click', () => this._switchTab('2'));
      pane1.querySelector('[data-spans="1"]').addEventListener('click', (ev) => {
        const btn = ev.target.closest('[data-span]');
        if (!btn) return;
        this._spanYears = Number(btn.getAttribute('data-span')) || 3;
        pane1.querySelectorAll('[data-span]').forEach((x) => x.classList.toggle('on', Number(x.getAttribute('data-span')) === this._spanYears));
        this._drawChart();
      });
      pane1.querySelector('[data-act="sim-reset"]').addEventListener('click', () => {
        this._resetSimState();
        this._renderSim();
      });
      this._renderSim();
      this._drawChart();
    },

    _renderSim() {
      const box = this._pane('1') && this._pane('1').querySelector('[data-sim-box="1"]');
      if (!box || !this._sim) return;
      const s = this._sim;
      const selHtml = (field, opts, cur) => '<select class="dx-kv-inp" data-sim="' + field + '">'
        + opts.map((o) => '<option' + (o === cur ? ' selected' : '') + '>' + esc(o) + '</option>').join('') + '</select>';

      box.innerHTML = ''
        + '<div class="dx-kv-list">'
        + '  <div class="dx-kv"><label>沪深300 PE <small>参考</small></label><input class="dx-kv-inp" type="text" inputmode="decimal" data-sim="pe" value="' + fmt2(s.pe) + '"></div>'
        + '  <div class="dx-kv"><label>PE 历史分位 % <small>权重 50%</small></label><input class="dx-kv-inp" type="text" inputmode="decimal" data-sim="pePct" value="' + fmt2(s.pePct) + '"></div>'
        + '  <div class="dx-kv"><label>估值占 GDP % <small>巴菲特指标参考</small></label><input class="dx-kv-inp" type="text" inputmode="decimal" data-sim="gdp" value="' + fmt2(s.gdp) + '"></div>'
        + '  <div class="dx-kv"><label>产业资本动向 <small>资金 1/3</small></label>' + selHtml('cap', CAP_OPTS, s.cap) + '</div>'
        + '  <div class="dx-kv"><label>汇金动向 <small>资金 1/3</small></label>' + selHtml('hj', FLOW_OPTS, s.hj) + '</div>'
        + '  <div class="dx-kv"><label>社保动向 <small>资金 1/3</small></label>' + selHtml('sb', FLOW_OPTS, s.sb) + '</div>'
        + '  <div class="dx-kv"><label>新开户数热度 <small>情绪 1/4</small></label>' + selHtml('accounts', SIM_EMO_OPTS, s.accounts) + '</div>'
        + '  <div class="dx-kv"><label>融资余额热度 <small>情绪 1/4</small></label>' + selHtml('margin', SIM_EMO_OPTS, s.margin) + '</div>'
        + '  <div class="dx-kv"><label>基金发行热度 <small>情绪 1/4</small></label>' + selHtml('funds', SIM_EMO_OPTS, s.funds) + '</div>'
        + '  <div class="dx-kv"><label>市场成交热度 <small>情绪 1/4</small></label>' + selHtml('turnover', SIM_EMO_OPTS, s.turnover) + '</div>'
        + '</div>'
        + '<div class="dx-sim-out" data-sim-out="1"></div>';

      box.addEventListener('input', (ev) => {
        const el = ev.target;
        const k = el && el.getAttribute && el.getAttribute('data-sim');
        if (!k) return;
        if (el.tagName === 'SELECT') this._sim[k] = el.value;
        else this._sim[k] = parseInputNumber(el);
        this._paintSimOutput();
      });
      this._paintSimOutput();
    },

    _paintSimOutput() {
      const out = this._pane('1') && this._pane('1').querySelector('[data-sim-out="1"]');
      if (!out || !this._sim) return;
      const s = this._sim;
      const capTemp = Math.round(((CAP[s.cap] + CAP[s.hj] + CAP[s.sb]) / 3) * 10) / 10;
      const emoTemp = Math.round(((EMO[s.accounts] + EMO[s.margin] + EMO[s.funds] + EMO[s.turnover]) / 4) * 10) / 10;
      const valPct = s.pePct == null ? null : Math.max(0, Math.min(100, s.pePct));
      const total = tempOf(valPct, emoTemp, capTemp);
      const [zone, act] = zoneOf(total);
      const pCls = pillClsOf(total);

      out.innerHTML = ''
        + '<div class="dx-sim-hero">'
        + '  <b style="color:' + levelColor(total) + '">' + (total == null ? '缺失' : num(total, 1)) + '</b>'
        + '  <div class="lbl">情景测算 · 大霄温度（0 冷 ~ 100 热）</div>'
        + '</div>'
        + thermoBarHtml(total, '测算温度 ' + (total == null ? '—' : num(total, 1)), true)
        + '<div class="dx-sim-sub3">'
        + '  <div class="dx-sim-box"><span>估值分位(50%)</span><b>' + (valPct == null ? '—' : num(valPct, 1)) + '</b></div>'
        + '  <div class="dx-sim-box"><span>情绪温度(30%)</span><b>' + num(emoTemp, 1) + '</b></div>'
        + '  <div class="dx-sim-box"><span>资金温度(20%)</span><b>' + num(capTemp, 1) + '</b></div>'
        + '</div>'
        + '<div class="dx-callout">'
        + '  <span><span class="dx-pill ' + pCls + '">' + esc(zone) + '</span> <b>' + esc(act) + '</b></span>'
        + '  <span class="dx-muted">' + esc(oneLiner(total)) + '</span>'
        + '</div>';
      const head = this._pane('1').querySelector('[data-sim-head="1"]');
      if (head) {
        head.className = 'dx-pill ' + pCls;
        head.textContent = '当前推演 ' + (total == null ? '缺失' : num(total, 1) + ' 分') + ' · ' + zone;
      }
    },

    _drawChart() {
      const host = this._root && this._root.querySelector('[data-chart="1"]');
      if (!host) return;
      const s = (this._data.branch1 && this._data.branch1.series) || {};
      const allDates = s.dates || [], allTemp = s.temp || [], allClose = s.close || [];
      const totalN = Math.min(allDates.length, allTemp.length, allClose.length);
      if (totalN < 2) { host.innerHTML = '<div class="dx-empty">曲线数据不足</div>'; return; }

      const keep = this._spanYears === 1 ? 250 : (this._spanYears === 2 ? 500 : totalN);
      const start = Math.max(0, totalN - keep);
      const dates = allDates.slice(start), temp = allTemp.slice(start), close = allClose.slice(start);
      const n = dates.length;

      const W = Math.max(420, Math.round(host.clientWidth || 780));
      const H = 264;
      const L = 44, R = 60, T = 14, B = 28;
      const iw = W - L - R, ih = H - T - B;
      const cMin = Math.min.apply(null, close), cMax = Math.max.apply(null, close);
      const pad = (cMax - cMin) * 0.1 || 1;
      const lo = cMin - pad, hi = cMax + pad;
      const x = (i) => L + iw * i / (n - 1);
      const yT = (v) => T + ih * (1 - v / 100);
      const yP = (v) => T + ih * (1 - (v - lo) / (hi - lo));

      const p = [];
      // 底部绿区(0-25)与顶部红区(65-100)软色带
      p.push('<rect class="band-low" x="' + L + '" y="' + yT(25) + '" width="' + iw + '" height="' + (yT(0) - yT(25)) + '"/>');
      p.push('<rect class="band-hi" x="' + L + '" y="' + yT(100) + '" width="' + iw + '" height="' + (yT(65) - yT(100)) + '"/>');

      [0, 25, 50, 75, 100].forEach((v) => {
        p.push('<line class="grid" x1="' + L + '" y1="' + yT(v) + '" x2="' + (W - R) + '" y2="' + yT(v) + '"/>');
        p.push('<text class="ax" x="' + (L - 8) + '" y="' + (yT(v) + 3.5) + '" text-anchor="end">' + v + '</text>');
      });
      [lo, (lo + hi) / 2, hi].forEach((v) => {
        p.push('<text class="ax" x="' + (W - R + 8) + '" y="' + (yP(v) + 3.5) + '">' + Math.round(v) + '</text>');
      });
      [25, 65].forEach((v) => {
        p.push('<line class="ref" x1="' + L + '" y1="' + yT(v) + '" x2="' + (W - R) + '" y2="' + yT(v) + '"/>');
      });
      const step = Math.max(1, Math.round(n / 6));
      for (let i = 0; i < n; i += step) {
        p.push('<text class="ax" x="' + x(i) + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(String(dates[i]).slice(0, 7)) + '</text>');
      }
      const tPts = temp.map((v, i) => x(i).toFixed(1) + ',' + yT(v == null ? 0 : v).toFixed(1));
      const areaPts = L + ',' + yT(0) + ' ' + tPts.join(' ') + ' ' + (L + iw).toFixed(1) + ',' + yT(0);
      p.push('<polygon class="area-t" points="' + areaPts + '"/>');
      p.push('<polyline class="line-p" points="' + close.map((v, i) => x(i).toFixed(1) + ',' + yP(v).toFixed(1)).join(' ') + '"/>');
      p.push('<polyline class="line-t" points="' + tPts.join(' ') + '"/>');
      p.push('<line class="hover-line" data-hl="1" x1="0" y1="' + T + '" x2="0" y2="' + (T + ih) + '" style="display:none"/>');

      host.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="市场位置温度与沪深300走势">' + p.join('') + '</svg><div class="dx-tip"></div>';
      const tip = host.querySelector('.dx-tip');
      const svg = host.querySelector('svg');
      const hl = svg.querySelector('[data-hl="1"]');
      svg.addEventListener('mousemove', (ev) => {
        const rect = svg.getBoundingClientRect();
        const px = (ev.clientX - rect.left) / rect.width * W;
        let i = Math.round((px - L) / iw * (n - 1));
        i = Math.max(0, Math.min(n - 1, i));
        const hx = x(i).toFixed(1);
        hl.setAttribute('x1', hx);
        hl.setAttribute('x2', hx);
        hl.style.display = 'block';
        const [z] = zoneOf(temp[i]);
        tip.style.display = 'block';
        tip.innerHTML = '<b>' + esc(dates[i]) + '</b><br>温度 <b>' + num(temp[i], 1) + '</b> 分（' + esc(z) + '）<br>沪深300 <b>' + num(close[i], 2) + '</b>';
        const cx = ev.clientX - rect.left;
        tip.style.left = Math.min(Math.max(6, cx + 14), rect.width - 150) + 'px';
        tip.style.top = Math.max(6, ev.clientY - rect.top - 58) + 'px';
      });
      svg.addEventListener('mouseleave', () => {
        tip.style.display = 'none';
        hl.style.display = 'none';
      });
    },

    // ------------------------------------------------------------ ② 指数相对位置

    _sigBadgeHtml(val) {
      const s = String(val || '中性');
      let cls = 'mid';
      if (s === '增持' || s === '入场' || s === '极度恐惧' || s === '偏冷') cls = 'cool';
      else if (s === '减持' || s === '退出' || s === '偏热' || s === '极度贪婪') cls = 'hot';
      return '<span class="dx-sig-badge ' + cls + '">' + esc(s) + '</span>';
    },

    _renderTab2() {
      const b2 = this._data.branch2 || {};
      const rows = b2.rows || [];
      const cats = ['宽基', '双创', '风格'];
      const catCounts = { all: rows.length };
      cats.forEach((c) => { catCounts[c] = rows.filter((r) => (r.type || '宽基') === c).length; });
      const activeCat = this._b2Cat || 'all';
      const sandbox = !!this._b2Sandbox;

      const body = rows.map((r, i) => {
        const cat = r.type || '宽基';
        if (activeCat !== 'all' && cat !== activeCat) return '';
        const st = this._b2[i];
        const catCls = cat === '双创' ? 'sc' : (cat === '风格' ? 'st' : '');
        const pPct = r.price_pct;
        const pBar = pPct == null ? 0 : Math.max(0, Math.min(100, pPct));
        const pePct = st.pct;
        const peBar = pePct == null ? 0 : Math.max(0, Math.min(100, pePct));
        const peTitle = '分位窗口：' + (r.pe_window_type || '2012起') + '（' + (r.pe_window || '') + ' 起，' + (r.pe_n || 0) + ' 个样本，来源：' + (r.pe_source || '中证指数') + '）';

        return '<tr data-i="' + i + '">'
          + '<td><b>' + esc(r.name) + '</b> <span class="dx-muted dx-mono">' + esc(r.code) + '</span></td>'
          + '<td class="c"><span class="dx-cat-pill ' + catCls + '">' + esc(cat) + '</span></td>'
          + '<td class="n">' + (r.close == null ? '<span class="miss">缺失</span>' : ('<b>' + num(r.close, 2) + '</b>' + (r.chg_20d != null ? ' <small class="' + clsNum(r.chg_20d) + '">' + sgn(r.chg_20d, 1) + '%</small>' : ''))) + '</td>'
          + '<td class="n">' + (pPct == null ? '<span class="miss">缺失</span>' : '<span class="dx-mini-temp"><b style="color:' + levelColor(pPct) + '">' + num(pPct, 1) + '%</b><span class="dx-mini-bar"><i style="width:' + pBar.toFixed(0) + '%;background:' + levelColor(pPct) + '"></i></span></span>') + '</td>'
          + (sandbox
            ? '<td class="n"><input class="dx-cell-inp" type="text" inputmode="decimal" data-f="pe" value="' + fmt2(st.pe) + '"></td>'
            : '<td class="n"><b>' + (st.pe == null ? '—' : num(st.pe, 2)) + '</b></td>')
          + (sandbox
            ? '<td class="n"><input class="dx-cell-inp" type="text" inputmode="decimal" data-f="pct" title="' + escAttr(peTitle) + '" value="' + fmt2(st.pct) + '"></td>'
            : '<td class="n" title="' + escAttr(peTitle) + '">' + (pePct == null ? '<span class="miss">缺失</span>' : '<span class="dx-mini-temp"><b style="color:' + levelColor(pePct) + '">' + num(pePct, 1) + '%</b><span class="dx-mini-bar"><i style="width:' + peBar.toFixed(0) + '%;background:' + levelColor(pePct) + '"></i></span></span> <small class="dx-muted">' + esc(r.pe_window_type || '') + '</small>') + '</td>')
          + (sandbox
            ? '<td class="n"><input class="dx-cell-inp" type="text" inputmode="decimal" data-f="gdp" value="' + fmt2(st.gdp) + '"></td>'
            : '<td class="n">' + (st.gdp == null ? '<span class="dx-muted">—</span>' : num(st.gdp, 1) + '%') + '</td>')
          + (sandbox
            ? ('<td class="c"><select class="dx-cell-sel" data-f="cap">' + CAP_OPTS.map((o) => '<option' + (o === st.cap ? ' selected' : '') + '>' + o + '</option>').join('') + '</select></td>'
              + '<td class="c"><select class="dx-cell-sel" data-f="hj">' + FLOW_OPTS.map((o) => '<option' + (o === st.hj ? ' selected' : '') + '>' + o + '</option>').join('') + '</select></td>'
              + '<td class="c"><select class="dx-cell-sel" data-f="sb">' + FLOW_OPTS.map((o) => '<option' + (o === st.sb ? ' selected' : '') + '>' + o + '</option>').join('') + '</select></td>'
              + '<td class="c"><select class="dx-cell-sel" data-f="emo">' + EMO_OPTS.map((o) => '<option' + (o === st.emo ? ' selected' : '') + '>' + o + '</option>').join('') + '</select></td>')
            : ('<td class="c">' + this._sigBadgeHtml(st.cap) + '</td>'
              + '<td class="c">' + this._sigBadgeHtml(st.hj) + '</td>'
              + '<td class="c">' + this._sigBadgeHtml(st.sb) + '</td>'
              + '<td class="c">' + this._sigBadgeHtml(st.emo) + '</td>'))
          + '<td class="n" data-out="temp"></td>'
          + '<td class="c" data-out="zone"></td>'
          + '<td data-out="act"></td>'
          + '<td data-out="one"></td>'
          + '</tr>';
      }).join('');

      this._pane('2').innerHTML = ''
        + '<div class="dx-card">'
        + '  <div class="dx-card-hd">'
        + '    <div class="dx-card-title"><h2>📈 指数相对位置</h2><span class="dx-pill accent">每日自动计算实盘数据</span><span class="dx-card-sub">覆盖宽基 · 双创 · 风格 ' + rows.length + ' 只核心指数点位/估值相对位置与温度判定</span></div>'
        + '    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">'
        + (sandbox ? '<button type="button" class="dx-btn mini" data-act="b2-reset">↺ 恢复自动实盘值</button>' : '')
        + '      <button type="button" class="dx-btn mini' + (sandbox ? ' primary' : '') + '" data-act="b2-sandbox">' + (sandbox ? '🔒 退出沙盘试算' : '🧪 开启沙盘试算') + '</button>'
        + '    </div>'
        + '  </div>'
        + (sandbox ? '<div class="dx-sandbox-banner"><span>🧪 当前处于<b>沙盘试算模式</b>：可直接修改 PE / 分位 / 资金情绪信号观察温度变化，退出或点击恢复即还原真实自动计算结果。</span></div>' : '')
        + '  <div class="dx-sc-chips" style="margin-bottom:10px">'
        + '    <button type="button" class="dx-chip' + (activeCat === 'all' ? ' on' : '') + '" data-b2cat="all">全部指数 ' + catCounts.all + '</button>'
        + cats.map((c) => '<button type="button" class="dx-chip' + (activeCat === c ? ' on' : '') + '" data-b2cat="' + escAttr(c) + '">' + esc(c) + ' ' + catCounts[c] + '</button>').join('')
        + '  </div>'
        + '  <div class="dx-summary-strip" data-b2-sum="1" style="margin-bottom:12px"></div>'
        + '  <div class="dx-tbl-wrap" style="max-height:none"><table class="dx-tbl"><thead><tr>'
        + '    <th>指数</th><th class="c">分类</th><th class="n">最新点位 / 20日</th><th class="n">近3年点位位置</th>'
        + '    <th class="n">当前PE</th><th class="n">PE分位%</th><th class="n">估值占GDP%</th>'
        + '    <th class="c">产业资本</th><th class="c">汇金</th><th class="c">社保</th><th class="c">情绪信号</th>'
        + '    <th class="n">大霄温度</th><th class="c">区间定位</th><th>操作判定</th><th>一句话</th>'
        + '  </tr></thead><tbody>' + body + '</tbody></table></div>'
        + '  <details class="dx-details"><summary>公式、相对位置窗口与自动派生说明</summary>'
        + '    <div class="dx-details-body">'
        + '      <div>大霄温度 = 0.5×PE分位 + 0.3×情绪温度 + 0.2×资金温度（0 冷 ~ 100 热；资金取产业资本/汇金/社保均值）。</div>'
        + '      <div>' + esc(b2.window_note || '') + '</div>'
        + '      <div>' + esc(b2.signal_note || '') + '</div>'
        + (b2.source_note ? '<div class="dx-warn">' + esc(b2.source_note) + '</div>' : '')
        + '    </div>'
        + '  </details>'
        + '</div>';

      const pane = this._pane('2');
      pane.querySelectorAll('[data-b2cat]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._b2Cat = btn.getAttribute('data-b2cat');
          this._renderTab2();
        });
      });
      pane.querySelector('[data-act="b2-sandbox"]').addEventListener('click', () => {
        this._b2Sandbox = !this._b2Sandbox;
        this._renderTab2();
      });
      const resetBtn = pane.querySelector('[data-act="b2-reset"]');
      if (resetBtn) {
        resetBtn.addEventListener('click', () => {
          this._resetB2State();
          this._renderTab2();
        });
      }
      if (sandbox) {
        pane.querySelector('tbody').addEventListener('input', (ev) => {
          const tr = ev.target.closest('tr');
          if (!tr) return;
          const i = Number(tr.getAttribute('data-i'));
          const f = ev.target.getAttribute('data-f');
          if (!f) return;
          if (f === 'cap' || f === 'hj' || f === 'sb' || f === 'emo') this._b2[i][f] = ev.target.value;
          else this._b2[i][f] = parseInputNumber(ev.target);
          this._calcB2Row(tr, this._b2[i]);
          this._paintB2Summary();
        });
      }
      pane.querySelectorAll('tbody tr').forEach((tr) => this._calcB2Row(tr, this._b2[Number(tr.getAttribute('data-i'))]));
      this._paintB2Summary();
    },

    _calcB2Row(tr, st) {
      const cap = (CAP[st.cap] + CAP[st.hj] + CAP[st.sb]) / 3;
      const t = tempOf(st.pct, EMO[st.emo], cap);
      const [zone, act] = zoneOf(t);
      const pCls = pillClsOf(t);
      const barPct = t == null ? 0 : Math.max(0, Math.min(100, t));
      tr.querySelector('[data-out="temp"]').innerHTML = t == null
        ? '<span class="miss">缺失</span>'
        : '<span class="dx-mini-temp"><b style="color:' + levelColor(t) + '">' + num(t, 1) + '</b><span class="dx-mini-bar"><i style="width:' + barPct.toFixed(0) + '%;background:' + levelColor(t) + '"></i></span></span>';
      tr.querySelector('[data-out="zone"]').innerHTML = '<span class="dx-pill ' + pCls + '">' + esc(zone) + '</span>';
      tr.querySelector('[data-out="act"]').textContent = act;
      tr.querySelector('[data-out="one"]').textContent = oneLiner(t);
    },

    _paintB2Summary() {
      const box = this._pane('2') && this._pane('2').querySelector('[data-b2-sum="1"]');
      if (!box) return;
      const rows = (this._data.branch2 && this._data.branch2.rows) || [];
      let cDia = 0, cBaby = 0, cFair = 0, cTop = 0;
      const buyNames = [], sellNames = [], temps = [];
      for (let i = 0; i < rows.length; i++) {
        const st = this._b2[i];
        const cap = (CAP[st.cap] + CAP[st.hj] + CAP[st.sb]) / 3;
        const t = tempOf(st.pct, EMO[st.emo], cap);
        if (t == null) continue;
        temps.push(t);
        if (t <= 25) { cDia++; buyNames.push(rows[i].name); }
        else if (t <= 45) { cBaby++; buyNames.push(rows[i].name); }
        else if (t <= 65) { cFair++; }
        else { cTop++; sellNames.push(rows[i].name); }
      }
      const lo = temps.length ? Math.min.apply(null, temps) : null;
      const hi = temps.length ? Math.max.apply(null, temps) : null;
      let summary = '';
      if (buyNames.length && sellNames.length) {
        summary = '多空并存：' + buyNames.length + ' 个偏低估可分批入场（' + buyNames.join('、') + '），'
          + sellNames.length + ' 个偏高可择机摘苹果（' + sellNames.join('、') + '）。';
      } else if (buyNames.length) {
        summary = '整体偏冷：' + buyNames.length + ' 个处于底部区间（' + buyNames.join('、') + '），按温度梯度分批收集。';
      } else if (sellNames.length) {
        summary = '整体偏热：' + sellNames.length + ' 个进入地球顶区（' + sellNames.join('、') + '），注意止盈控制回撤。';
      } else {
        summary = '当前多数宽基落在合理区间，持有优质核心资产耐心等待催化。';
      }
      if (lo != null && hi != null) summary += ' 温度分布 ' + num(lo, 1) + ' ~ ' + num(hi, 1) + '。';

      box.innerHTML = ''
        + '<div class="dx-sum-top">'
        + '  <span class="dx-sum-total">指数相对位置总览（' + rows.length + ' 个指数）</span>'
        + '  <span class="dx-pill diamond">钻石底区 ' + cDia + '</span>'
        + '  <span class="dx-pill baby">婴儿底区 ' + cBaby + '</span>'
        + '  <span class="dx-pill fair">合理区 ' + cFair + '</span>'
        + '  <span class="dx-pill top">地球顶区 ' + cTop + '</span>'
        + '</div>'
        + '<div class="dx-sum-text">' + esc(summary) + '</div>';
    },

    // ------------------------------------------------------------ ③ 全市场好股票

    _renderTab3() {
      const b3 = this._data.branch3 || {};
      const opt = (arr, cur, all) => ['<option value="">' + all + '</option>']
        .concat(arr.map((o) => '<option' + (o === cur ? ' selected' : '') + '>' + o + '</option>')).join('');
      const sortOpts = [
        ['temp', '大霄温度（低→高）'], ['div', '股息率（高→低）'], ['pe', 'PE（低→高）'],
        ['mcap', '市值（高→低）'], ['pb_ratio', '距历史最低PB（近→远）'], ['dist_low', '距近1年低点（近→远）'],
      ].map(([v, t]) => '<option value="' + v + '"' + (v === this._b3.sort ? ' selected' : '') + '>' + t + '</option>').join('');

      this._pane('3').innerHTML = ''
        + '<div class="dx-card">'
        + '  <div class="dx-card-hd">'
        + '    <div class="dx-card-title"><h2>全市场好股票 · 李大霄规则筛选</h2><span class="dx-card-sub">非ST/退 · 上市≥1年 · 总市值≥200亿 · 0&lt;PE≤25 · 股息率≥3%</span></div>'
        + '    <div class="dx-card-meta">默认情绪 75 / 资金 10 ｜ 已解锁全部研判列</div>'
        + '  </div>'
        + '  <div class="dx-sliders-box" style="margin-bottom:12px">'
        + '    <div class="dx-slider-item">'
        + '      <div class="dx-slider-hd"><b>市场情绪温度（恐惧 ↔ 贪婪）</b><span class="dx-slider-val" data-out="emo">' + this._b3.emo + '</span></div>'
        + '      <input type="range" min="0" max="100" step="1" data-sl="emo" value="' + this._b3.emo + '">'
        + '      <div class="dx-slider-scale"><span>0 极度恐惧</span><span>50 中性</span><span>100 极度贪婪</span></div>'
        + '    </div>'
        + '    <div class="dx-slider-item">'
        + '      <div class="dx-slider-hd"><b>长线资金温度（增持/入场 ↔ 减持/退出）</b><span class="dx-slider-val" data-out="cap">' + this._b3.cap + '</span></div>'
        + '      <input type="range" min="0" max="100" step="1" data-sl="cap" value="' + this._b3.cap + '">'
        + '      <div class="dx-slider-scale"><span>0 积极入场</span><span>50 观望不动</span><span>100 减持退出</span></div>'
        + '    </div>'
        + '  </div>'
        + '  <div class="dx-summary-strip" data-b3-sum="1" style="margin-bottom:12px"></div>'
        + '  <div class="dx-filter-bar" style="margin-bottom:10px">'
        + '    <button type="button" class="dx-chip' + (!this._b3.favOnly ? ' on' : '') + '" data-b3view="all">全部好股票</button>'
        + '    <button type="button" class="dx-chip' + (this._b3.favOnly ? ' on' : '') + '" data-b3view="fav">★ 我的收藏 <span data-fav-cnt="3">' + this._favs.size + '</span></button>'
        + '    <span>市场 <select class="dx-ctl-inp" data-f="market">' + opt(MARKETS, this._b3.market, '全部') + '</select></span>'
        + '    <span>建议 <select class="dx-ctl-inp" data-f="act">' + opt(ACTS, this._b3.act, '全部') + '</select></span>'
        + '    <span>婴儿底 <select class="dx-ctl-inp" data-f="baby">' + opt(BABIES, this._b3.baby, '全部') + '</select></span>'
        + '    <span>排序 <select class="dx-ctl-inp" data-f="sort">' + sortOpts + '</select></span>'
        + '    <input class="dx-ctl-inp" type="text" data-f="q" placeholder="代码 / 名称检索" value="' + escAttr(this._b3.q) + '" style="width:136px">'
        + '    <button type="button" class="dx-btn mini" data-act="b3-reset">↺ 默认滑块</button>'
        + '  </div>'
        + '  <div class="dx-tbl-wrap"><table class="dx-tbl"><thead><tr>'
        + '    <th>名称 / 代码</th><th>行情时间</th><th class="n">现价</th><th class="n">当日%</th><th class="n">PE</th><th class="n">PB</th>'
        + '    <th class="n" title="10Y 最低PB">最低PB</th><th>最低日</th><th class="n">当时价</th><th class="n">PB÷最低</th><th class="n">股息率%</th>'
        + '    <th class="n">估值分位%</th><th class="n">距近1年低点</th><th class="n">大霄温度</th><th class="c">区间</th><th>操作建议</th><th class="c">婴儿底信号</th><th class="c">操作</th>'
        + '  </tr></thead><tbody></tbody></table></div>'
        + '  <details class="dx-details"><summary>指标口径说明（股息率 TTM / PE 5Y / 最低PB 10Y / 收藏联动）</summary>'
        + '    <div class="dx-details-body">'
        + '      <div>逐股大霄温度 = 0.5×PE分位 + 0.3×情绪温度 + 0.2×资金温度。股息率采用 eltdx TTM 派息 ÷ 现价（截至 ' + esc(b3.div_as_of || '—') + '）。</div>'
        + '      <div>PE/PB 分位基于 eltdx 10Y 日频最近 5Y 子集，最低 PB 基于 10Y 全段；年内低点取前复权近 1 年最低与当日快照之较小值。</div>'
        + '      <div>本地星标收藏「★」与「⭐ 股票评分卡」互通存储；评分池内的股票可直接点击「评分」查看九维拆解。</div>'
        + '    </div>'
        + '  </details>'
        + '</div>';

      const pane = this._pane('3');
      pane.querySelectorAll('[data-sl]').forEach((el) => {
        el.addEventListener('input', () => {
          const k = el.getAttribute('data-sl');
          this._b3[k] = Number(el.value);
          pane.querySelector('[data-out="' + k + '"]').textContent = el.value;
          this._paintTab3Rows();
        });
      });
      pane.querySelectorAll('[data-f]').forEach((el) => {
        const f = el.getAttribute('data-f');
        if (f === 'q') {
          el.addEventListener('input', () => { this._b3.q = el.value.trim(); this._paintTab3Rows(); });
        } else {
          el.addEventListener('change', () => { this._b3[f] = el.value; this._paintTab3Rows(); });
        }
      });
      pane.querySelectorAll('[data-b3view]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._b3.favOnly = btn.getAttribute('data-b3view') === 'fav';
          pane.querySelectorAll('[data-b3view]').forEach((b) => b.classList.toggle('on', b === btn));
          this._paintTab3Rows();
        });
      });
      pane.querySelector('[data-act="b3-reset"]').addEventListener('click', () => {
        const d3 = (this._data.branch3 && this._data.branch3.slider_default) || { emo: 75, cap: 10 };
        this._b3.emo = d3.emo;
        this._b3.cap = d3.cap;
        pane.querySelector('[data-sl="emo"]').value = String(d3.emo);
        pane.querySelector('[data-sl="cap"]').value = String(d3.cap);
        pane.querySelector('[data-out="emo"]').textContent = String(d3.emo);
        pane.querySelector('[data-out="cap"]').textContent = String(d3.cap);
        this._paintTab3Rows();
      });
      pane.querySelector('tbody').addEventListener('click', (ev) => {
        const favBtn = ev.target.closest('[data-fav]');
        if (favBtn) {
          ev.stopPropagation();
          this._toggleFav(favBtn.getAttribute('data-fav'));
          this._paintTab3Rows();
          this._syncFavBadges();
          this._renderTab4List();
          return;
        }
        const scBtn = ev.target.closest('[data-jump-score]');
        if (scBtn) {
          const code = scBtn.getAttribute('data-jump-score');
          this._switchTab('4');
          this._showScoreModal(code);
        }
      });
      this._paintTab3Rows();
    },

    _syncFavBadges() {
      if (!this._root) return;
      this._root.querySelectorAll('[data-fav-cnt]').forEach((el) => {
        el.textContent = String(this._favs.size);
      });
    },

    _b3Rows() {
      const rows = (this._data.branch3 && this._data.branch3.rows) || [];
      const f = this._b3;
      let out = rows.filter((r) => {
        if (f.favOnly && !this._favs.has(String(r.code))) return false;
        if (f.market && r.market !== f.market) return false;
        if (f.q) {
          const q = f.q.toLowerCase();
          if (!(String(r.code).toLowerCase().indexOf(q) >= 0 || String(r.name).toLowerCase().indexOf(q) >= 0)) return false;
        }
        return true;
      });
      const tempOfRow = (r) => tempOf(r.pe_pct, f.emo, f.cap);
      if (f.act) out = out.filter((r) => zoneOf(tempOfRow(r))[1] === f.act);
      if (f.baby) out = out.filter((r) => r.baby === f.baby);
      const key = f.sort;
      const val = (r) => key === 'temp' ? tempOfRow(r) : r[key];
      out.sort((a, b) => {
        const va = val(a), vb = val(b);
        if (va == null && vb == null) return 0;
        if (va == null) return 1;
        if (vb == null) return -1;
        if (key === 'div' || key === 'mcap') return vb - va;
        return va - vb;
      });
      return out;
    },

    _paintTab3Rows() {
      const pane = this._pane('3');
      if (!pane) return;
      const tbody = pane.querySelector('tbody');
      const sumBox = pane.querySelector('[data-b3-sum="1"]');
      const rows = this._b3Rows();
      const sMap = this._scoreMap();

      let buyN = 0, watchN = 0, sellN = 0, babyN = 0;
      for (const r of rows) {
        const t = tempOf(r.pe_pct, this._b3.emo, this._b3.cap);
        if (t != null) {
          if (t <= 45) buyN++;
          else if (t <= 65) watchN++;
          else sellN++;
        }
        if (r.baby === '贴合婴儿底') babyN++;
      }
      if (sumBox) {
        sumBox.innerHTML = ''
          + '<div class="dx-sum-top">'
          + '  <span class="dx-sum-total">当前命中好股票 <b data-out="count">' + rows.length + '</b> 只</span>'
          + '  <span class="dx-pill baby">买入区 ' + buyN + ' 只</span>'
          + '  <span class="dx-pill fair">观望区 ' + watchN + ' 只</span>'
          + '  <span class="dx-pill top">卖出/止盈区 ' + sellN + ' 只</span>'
          + '  <span class="dx-pill accent">贴合婴儿底 ' + babyN + ' 只</span>'
          + '</div>'
          + '<div class="dx-sum-text">好股票仍需好价格：优先筛选距近 1 年低点较近（绿色 ≤10%）、PE 分位较低且处于买入/贴合婴儿底区间的标的。</div>';
      }

      const miss = (v, fmtFn, d) => v == null ? '<span class="miss">缺失</span>' : fmtFn(v, d);
      tbody.innerHTML = rows.map((r) => {
        const t = tempOf(r.pe_pct, this._b3.emo, this._b3.cap);
        const [zone, act] = zoneOf(t);
        const pCls = pillClsOf(t);
        const [mCh, mCls] = mktTag(r.code, r.market);
        const isFav = this._favs.has(String(r.code));
        const babyCls = r.baby === '贴合婴儿底' ? 'baby' : (r.baby === '已脱离底部' ? 'fair' : (r.baby === '已反弹' ? 'top' : 'neutral'));
        const hasScore = sMap.has(String(r.code));
        const barPct = t == null ? 0 : Math.max(0, Math.min(100, t));

        return '<tr>'
          + '<td><div class="dx-stock-cell">'
          + '  <button type="button" class="dx-fav-btn' + (isFav ? ' on' : '') + '" data-fav="' + escAttr(r.code) + '" title="' + (isFav ? '取消收藏' : '加入我的收藏') + '">' + (isFav ? '★' : '☆') + '</button>'
          + '  <span class="dx-mkt-tag ' + mCls + '">' + mCh + '</span>'
          + '  <span class="dx-stock-name" data-open-kline="' + escAttr(r.ts_code || r.code) + '" data-open-name="' + escAttr(r.name) + '" title="点击打开 K 线">' + esc(r.name) + '</span>'
          + '  <span class="dx-muted dx-mono" style="font-size:0.68rem">' + esc(r.code) + '</span>'
          + '</div></td>'
          + '<td class="dx-mono">' + esc(r.quote_time || '—') + '</td>'
          + '<td class="n">' + num(r.price, 2) + '</td>'
          + '<td class="n ' + clsNum(r.chg) + '">' + sgn(r.chg, 2) + '%</td>'
          + '<td class="n">' + num(r.pe, 2) + '</td>'
          + '<td class="n">' + num(r.pb, 2) + '</td>'
          + '<td class="n">' + miss(r.min_pb, num, 3) + '</td>'
          + '<td class="dx-mono">' + (r.min_pb_date || '<span class="miss">缺失</span>') + '</td>'
          + '<td class="n">' + miss(r.min_pb_price, num, 2) + '</td>'
          + '<td class="n">' + (r.pb_ratio == null ? '<span class="miss">缺失</span>' : num(r.pb_ratio, 2) + 'x') + '</td>'
          + '<td class="n"><b>' + num(r.div, 2) + '%</b></td>'
          + '<td class="n" title="5Y 截至 ' + escAttr(r.pe_window || '—') + '，样本 ' + esc(r.pe_n || 0) + ' 天">' + (r.pe_pct == null ? '<span class="miss">缺失</span>' : num(r.pe_pct, 1) + '%') + '</td>'
          + '<td class="n" style="color:' + distColor(r.dist_low) + ';font-weight:600">' + miss(r.dist_low, (v) => sgn(v, 2) + '%') + '</td>'
          + '<td class="n">' + (t == null ? '<span class="miss">缺失</span>' : '<span class="dx-mini-temp"><b style="color:' + levelColor(t) + '">' + num(t, 1) + '</b><span class="dx-mini-bar"><i style="width:' + barPct.toFixed(0) + '%;background:' + levelColor(t) + '"></i></span></span>') + '</td>'
          + '<td class="c"><span class="dx-pill ' + pCls + '">' + esc(zone) + '</span></td>'
          + '<td>' + esc(act) + '</td>'
          + '<td class="c">' + (r.baby ? '<span class="dx-pill ' + babyCls + '">' + esc(r.baby) + '</span>' : '<span class="miss">缺失</span>') + '</td>'
          + '<td class="c">'
          + (hasScore ? '<span class="dx-link" data-jump-score="' + escAttr(r.code) + '">评分</span> · ' : '')
          + '<span class="dx-link" data-open-kline="' + escAttr(r.ts_code || r.code) + '" data-open-name="' + escAttr(r.name) + '">K线</span>'
          + '</td>'
          + '</tr>';
      }).join('') || '<tr><td colspan="18" class="dx-empty">当前筛选条件下无匹配好股票</td></tr>';
    },

    // ------------------------------------------------------------ ④ 股票评分卡

    _renderTab4() {
      const b4 = this._data.branch4 || {};
      const rows = b4.rows || [];
      const wsum = b4.weights_sum != null ? b4.weights_sum : 1.05;

      const cAll = rows.length;
      const cBest = rows.filter((r) => !r.partial && r.grade === '极品好股').length;
      const cGood = rows.filter((r) => !r.partial && r.grade === '优质好股').length;
      const cMid = rows.filter((r) => !r.partial && r.grade === '一般好股').length;
      const cOther = rows.filter((r) => r.partial || r.grade === '谨慎观察' || r.grade === '回避').length;

      this._pane('4').innerHTML = ''
        + '<div class="dx-card">'
        + '  <div class="dx-card-hd">'
        + '    <div class="dx-card-title"><h2>股票评分卡 · 九维加权（v2.0）</h2><span class="dx-card-sub">评分池 ' + rows.length + ' 只 ｜ 财报期截至 ' + esc(b4.report_max || b4.as_of || '—') + ' ｜ 权重总计 ' + num(wsum * 100, 0) + '%</span></div>'
        + '    <div class="dx-span-seg" data-b4view="1">'
        + '      <button type="button" data-v="sphere"' + (this._b4.view === 'sphere' ? ' class="on"' : '') + '>🪐 星图+卡片</button>'
        + '      <button type="button" data-v="cards"' + (this._b4.view === 'cards' ? ' class="on"' : '') + '>🃏 仅卡片墙</button>'
        + '      <button type="button" data-v="table"' + (this._b4.view === 'table' ? ' class="on"' : '') + '>📋 列表</button>'
        + '    </div>'
        + '  </div>'
        + '  <div class="dx-sc-toolbar" style="margin-bottom:10px">'
        + '    <input class="dx-ctl-inp" type="text" data-f="scq" placeholder="输入池内代码或名称，回车看九维评分" value="' + escAttr(this._b4.q) + '" style="width:240px">'
        + '    <button type="button" class="dx-btn primary mini" data-act="score">🔍 查看评分</button>'
        + '    <span>排序 <select class="dx-ctl-inp" data-f="b4sort">'
        + '      <option value="score">综合评分</option><option value="div">股息率</option><option value="roe">ROE</option>'
        + '      <option value="pe">PE</option><option value="pb">PB</option><option value="mcap">总市值</option>'
        + '    </select></span>'
        + '    <button type="button" class="dx-btn mini" data-act="b4dir">' + (this._b4.dir === 'desc' ? '↓ 从高到低' : '↑ 从低到高') + '</button>'
        + '  </div>'
        + '  <div class="dx-sc-chips" style="margin-bottom:12px">'
        + '    <button type="button" class="dx-chip' + (this._b4.filter === 'all' ? ' on' : '') + '" data-b4f="all">全部 ' + cAll + '</button>'
        + '    <button type="button" class="dx-chip' + (this._b4.filter === 'best' ? ' on' : '') + '" data-b4f="best">极品好股 ' + cBest + '</button>'
        + '    <button type="button" class="dx-chip' + (this._b4.filter === 'good' ? ' on' : '') + '" data-b4f="good">优质好股 ' + cGood + '</button>'
        + '    <button type="button" class="dx-chip' + (this._b4.filter === 'mid' ? ' on' : '') + '" data-b4f="mid">一般好股 ' + cMid + '</button>'
        + '    <button type="button" class="dx-chip' + (this._b4.filter === 'other' ? ' on' : '') + '" data-b4f="other">观察与部分分 ' + cOther + '</button>'
        + '    <button type="button" class="dx-chip' + (this._b4.filter === 'fav' ? ' on' : '') + '" data-b4f="fav">★ 我的收藏 <span data-fav-cnt="4">' + this._favs.size + '</span></button>'
        + '  </div>'
        + '  <div class="dx-sphere-wrap" data-sphere-wrap="1"' + (this._b4.view === 'sphere' ? '' : ' hidden') + '>'
        + '    <div class="dx-sphere-stage">'
        + '      <div class="dx-sphere-hud">'
        + '        <span class="dx-sphere-hud-tag">🪐 好股票 3D 星图（拖动旋转 · 点击节点看九维拆解）</span>'
        + '        <button type="button" class="dx-btn mini" data-act="spin-toggle">' + (this._b4.autoSpin ? '⏸ 暂停自转' : '▶ 开启自转') + '</button>'
        + '      </div>'
        + '      <div data-sphere-host="1"></div>'
        + '      <div class="dx-sphere-foot"><span>绿：极品/优质 · 黄：一般 · 红：观察 · 灰：部分分</span><span>展示前 42 强样本</span></div>'
        + '    </div>'
        + '    <div class="dx-spot-card" data-spot="1"></div>'
        + '  </div>'
        + '  <div data-b4-list="1" style="margin-top:12px"></div>'
        + '  <details class="dx-details"><summary>评分模型 v2.0 权重、有效维度与源差说明</summary>'
        + '    <div class="dx-details-body">'
        + (b4.missing_note ? '<div class="dx-warn">' + esc(b4.missing_note) + '</div>' : '')
        + '      <div>' + esc(b4.weights_note || '') + '</div>'
        + '      <div>' + esc(b4.mapping_note || '') + '</div>'
        + '      <div>' + esc(b4.version_note || '') + ' ｜ ' + esc(b4.pool_note || '') + '</div>'
        + '    </div>'
        + '  </details>'
        + '</div>';

      const pane = this._pane('4');
      const runPick = () => {
        const q = (pane.querySelector('[data-f="scq"]').value || '').trim();
        this._b4.q = q;
        this._pickScore(q);
      };
      pane.querySelector('[data-act="score"]').addEventListener('click', runPick);
      pane.querySelector('[data-f="scq"]').addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') runPick();
      });
      pane.querySelector('[data-f="scq"]').addEventListener('input', (ev) => {
        this._b4.q = ev.target.value.trim();
        this._renderTab4List();
      });
      pane.querySelector('[data-f="b4sort"]').value = this._b4.sort;
      pane.querySelector('[data-f="b4sort"]').addEventListener('change', (ev) => {
        this._b4.sort = ev.target.value;
        this._renderTab4List();
      });
      pane.querySelector('[data-act="b4dir"]').addEventListener('click', (ev) => {
        this._b4.dir = this._b4.dir === 'desc' ? 'asc' : 'desc';
        ev.currentTarget.textContent = this._b4.dir === 'desc' ? '↓ 从高到低' : '↑ 从低到高';
        this._renderTab4List();
      });
      pane.querySelectorAll('[data-b4f]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._b4.filter = btn.getAttribute('data-b4f');
          pane.querySelectorAll('[data-b4f]').forEach((x) => x.classList.toggle('on', x === btn));
          this._renderTab4List();
        });
      });
      pane.querySelector('[data-b4view="1"]').addEventListener('click', (ev) => {
        const btn = ev.target.closest('[data-v]');
        if (!btn) return;
        this._b4.view = btn.getAttribute('data-v');
        pane.querySelectorAll('[data-v]').forEach((x) => x.classList.toggle('on', x === btn));
        const wrap = pane.querySelector('[data-sphere-wrap="1"]');
        wrap.hidden = this._b4.view !== 'sphere';
        if (this._sphere) this._sphere.setActive(this._tab === '4' && this._b4.view === 'sphere');
        this._renderTab4List();
      });
      pane.querySelector('[data-act="spin-toggle"]').addEventListener('click', (ev) => {
        this._b4.autoSpin = !this._b4.autoSpin;
        ev.currentTarget.textContent = this._b4.autoSpin ? '⏸ 暂停自转' : '▶ 开启自转';
        if (this._sphere) this._sphere.setAutoSpin(this._b4.autoSpin);
      });

      const listHost = pane.querySelector('[data-b4-list="1"]');
      listHost.addEventListener('click', (ev) => {
        const favBtn = ev.target.closest('[data-fav]');
        if (favBtn) {
          ev.stopPropagation();
          this._toggleFav(favBtn.getAttribute('data-fav'));
          this._syncFavBadges();
          this._renderTab4List();
          this._paintTab3Rows();
          return;
        }
        const detailBtn = ev.target.closest('[data-score-detail]');
        if (detailBtn) {
          this._showScoreModal(detailBtn.getAttribute('data-score-detail'));
          return;
        }
        const tr = ev.target.closest('tr[data-code]');
        if (tr && !ev.target.closest('[data-open-kline]')) {
          this._showScoreModal(tr.getAttribute('data-code'));
        }
      });

      const spotHost = pane.querySelector('[data-spot="1"]');
      spotHost.addEventListener('click', (ev) => {
        const detailBtn = ev.target.closest('[data-score-detail]');
        if (detailBtn) this._showScoreModal(detailBtn.getAttribute('data-score-detail'));
      });

      this._mountSphere();
      this._renderTab4List();
    },

    _mountSphere() {
      const pane = this._pane('4');
      const host = pane && pane.querySelector('[data-sphere-host="1"]');
      if (!host) return;
      this._destroySphere();
      const rows = (this._data.branch4 && this._data.branch4.rows) || [];
      const candidates = rows.filter((r) => !r.partial).concat(rows.filter((r) => r.partial)).slice(0, 42);
      if (!this._b4.spot && candidates.length) this._b4.spot = candidates[0].code;
      this._paintSpotCard(this._b4.spot);
      this._sphere = createSphere(host, candidates, {
        onHover: (code) => {
          this._b4.spot = code;
          this._paintSpotCard(code);
        },
        onPick: (code) => {
          this._b4.spot = code;
          this._paintSpotCard(code);
          this._showScoreModal(code);
        },
      });
      this._sphere.setAutoSpin(this._b4.autoSpin);
      this._sphere.setActive(this._tab === '4' && this._b4.view === 'sphere');
    },

    _paintSpotCard(code) {
      const box = this._pane('4') && this._pane('4').querySelector('[data-spot="1"]');
      if (!box) return;
      const r = this._scoreMap().get(String(code)) || ((this._data.branch4 && this._data.branch4.rows) || [])[0];
      if (!r) { box.innerHTML = '<div class="dx-empty">暂无评分对象</div>'; return; }
      const raw = r.raw || {};
      const dims = (this._data.branch4 && this._data.branch4.dims) || [];
      const g = r.partial ? '部分分' : (r.grade || '缺失');
      const gCls = gradePillCls(r);
      const bars = dims.map((d) => {
        const v = r.dims ? r.dims[d.key] : null;
        if (v == null) return '<i class="miss" title="' + escAttr(d.label + '：缺失') + '"></i>';
        return '<i style="height:' + Math.max(15, Math.min(100, v)).toFixed(0) + '%;background:' + scoreColor(v) + '" title="' + escAttr(d.label + '：' + num(v, 1)) + '"></i>';
      }).join('');

      box.innerHTML = ''
        + '<div class="dx-sc-it-top">'
        + '  <div><div class="dx-sc-it-name">' + esc(r.name) + '</div><div class="dx-sc-it-code">' + esc(r.ts_code || r.code) + '</div></div>'
        + '  <span class="dx-pill ' + gCls + '">' + esc(g) + '</span>'
        + '</div>'
        + '<div class="dx-sc-it-mid">'
        + '  <span class="dx-sc-it-score" style="color:' + (r.partial ? 'var(--dim)' : scoreColor(r.score)) + '">' + num(r.score, 1) + '<small style="font-size:0.75rem;color:var(--dim);font-weight:400"> /100</small></span>'
        + '  <span>' + (r.partial ? '<span class="dx-muted">部分分不评星</span>' : starsHtml(r.stars)) + '</span>'
        + '</div>'
        + '<div class="dx-sc-it-act">' + esc(r.action || '部分维度评估') + '</div>'
        + '<div class="dx-sc-kpis">'
        + '  <div class="dx-sc-kpi"><span>股息率</span><b>' + num(raw.div, 2) + '%</b></div>'
        + '  <div class="dx-sc-kpi"><span>市净率</span><b>' + num(raw.pb, 2) + '</b></div>'
        + '  <div class="dx-sc-kpi"><span>总市值</span><b>' + num(raw.mcap, 0) + '亿</b></div>'
        + '</div>'
        + '<div><div class="dx-muted" style="font-size:0.68rem;margin-bottom:3px">九维结构概览</div><div class="dx-sc-mini-bars">' + bars + '</div></div>'
        + '<div class="dx-sc-it-btns">'
        + '  <button type="button" class="dx-btn primary mini" data-score-detail="' + escAttr(r.code) + '">查看九维评分</button>'
        + '  <button type="button" class="dx-btn mini" data-open-kline="' + escAttr(r.ts_code || r.code) + '" data-open-name="' + escAttr(r.name) + '">K 线</button>'
        + '</div>';
    },

    _b4FilteredRows() {
      const rows = (this._data.branch4 && this._data.branch4.rows) || [];
      const f = this._b4;
      let out = rows.filter((r) => {
        if (f.filter === 'best' && (r.partial || r.grade !== '极品好股')) return false;
        if (f.filter === 'good' && (r.partial || r.grade !== '优质好股')) return false;
        if (f.filter === 'mid' && (r.partial || r.grade !== '一般好股')) return false;
        if (f.filter === 'other' && (!r.partial && r.grade !== '谨慎观察' && r.grade !== '回避')) return false;
        if (f.filter === 'fav' && !this._favs.has(String(r.code))) return false;
        if (f.q) {
          const q = f.q.toLowerCase();
          if (!(String(r.code).toLowerCase().indexOf(q) >= 0 || String(r.name).toLowerCase().indexOf(q) >= 0)) return false;
        }
        return true;
      });
      const getV = (r) => {
        const raw = r.raw || {};
        if (f.sort === 'score') return r.score;
        return raw[f.sort];
      };
      const desc = f.dir === 'desc';
      out.sort((a, b) => {
        const va = getV(a), vb = getV(b);
        if (va == null && vb == null) return 0;
        if (va == null) return 1;
        if (vb == null) return -1;
        return desc ? vb - va : va - vb;
      });
      return out;
    },

    _renderTab4List() {
      const pane = this._pane('4');
      const host = pane && pane.querySelector('[data-b4-list="1"]');
      if (!host) return;
      const rows = this._b4FilteredRows();
      const dims = (this._data.branch4 && this._data.branch4.dims) || [];
      if (!rows.length) {
        host.innerHTML = '<div class="dx-empty">当前筛选或搜索无匹配标的</div>';
        return;
      }

      if (this._b4.view === 'table') {
        host.innerHTML = '<div class="dx-tbl-wrap" style="max-height:min(62vh,680px)"><table class="dx-tbl"><thead><tr>'
          + '<th>名称 / 代码</th><th class="n">综合评分</th><th>五星</th><th class="c">评级</th><th>动作</th>'
          + '<th class="n">PE</th><th class="n">PB</th><th class="n">股息率%</th><th class="n">ROE%</th><th class="n">市值(亿)</th><th class="c">操作</th>'
          + '</tr></thead><tbody>'
          + rows.map((r) => {
            const raw = r.raw || {};
            const g = r.partial ? '部分分' : (r.grade || '缺失');
            const gCls = gradePillCls(r);
            const isFav = this._favs.has(String(r.code));
            return '<tr data-code="' + escAttr(r.code) + '">'
              + '<td><div class="dx-stock-cell">'
              + '  <button type="button" class="dx-fav-btn' + (isFav ? ' on' : '') + '" data-fav="' + escAttr(r.code) + '">' + (isFav ? '★' : '☆') + '</button>'
              + '  <b>' + esc(r.name) + '</b> <span class="dx-muted dx-mono">' + esc(r.code) + '</span>'
              + '</div></td>'
              + '<td class="n"><b>' + num(r.score, 1) + '</b>' + (r.partial ? ' <span class="dx-muted" style="font-size:0.64rem">部分</span>' : '') + '</td>'
              + '<td>' + (r.partial ? '<span class="dx-muted">—</span>' : starsHtml(r.stars)) + '</td>'
              + '<td class="c"><span class="dx-pill ' + gCls + '">' + esc(g) + '</span></td>'
              + '<td>' + esc(r.action || '—') + '</td>'
              + '<td class="n">' + num(raw.pe, 2) + '</td><td class="n">' + num(raw.pb, 2) + '</td>'
              + '<td class="n">' + num(raw.div, 2) + '%</td><td class="n">' + num(raw.roe, 1) + '%</td><td class="n">' + num(raw.mcap, 0) + '</td>'
              + '<td class="c"><span class="dx-link" data-score-detail="' + escAttr(r.code) + '">九维详情</span> · <span class="dx-link" data-open-kline="' + escAttr(r.ts_code || r.code) + '" data-open-name="' + escAttr(r.name) + '">K线</span></td>'
              + '</tr>';
          }).join('')
          + '</tbody></table></div>';
        return;
      }

      host.innerHTML = '<div class="dx-score-grid">' + rows.map((r) => {
        const raw = r.raw || {};
        const g = r.partial ? '部分分' : (r.grade || '缺失');
        const gCls = gradePillCls(r);
        const isFav = this._favs.has(String(r.code));
        const bars = dims.map((d) => {
          const v = r.dims ? r.dims[d.key] : null;
          if (v == null) return '<i class="miss" title="' + escAttr(d.label + '：缺失') + '"></i>';
          return '<i style="height:' + Math.max(15, Math.min(100, v)).toFixed(0) + '%;background:' + scoreColor(v) + '" title="' + escAttr(d.label + '：' + num(v, 1)) + '"></i>';
        }).join('');
        return '<div class="dx-sc-item">'
          + '<div class="dx-sc-it-top">'
          + '  <div><div class="dx-sc-it-name">' + esc(r.name) + '</div><div class="dx-sc-it-code">' + esc(r.code) + '</div></div>'
          + '  <div style="display:flex;align-items:center;gap:4px">'
          + '    <span class="dx-pill ' + gCls + '">' + esc(g) + '</span>'
          + '    <button type="button" class="dx-fav-btn' + (isFav ? ' on' : '') + '" data-fav="' + escAttr(r.code) + '" title="' + (isFav ? '取消收藏' : '加入收藏') + '">' + (isFav ? '★' : '☆') + '</button>'
          + '  </div>'
          + '</div>'
          + '<div class="dx-sc-it-mid">'
          + '  <span class="dx-sc-it-score" style="color:' + (r.partial ? 'var(--dim)' : scoreColor(r.score)) + '">' + num(r.score, 1) + '<small style="font-size:0.7rem;color:var(--dim);font-weight:400"> /100</small></span>'
          + '  <span>' + (r.partial ? '<span class="dx-muted" style="font-size:0.7rem">部分分</span>' : starsHtml(r.stars)) + '</span>'
          + '</div>'
          + '<div class="dx-sc-it-act">' + esc(r.action || '部分维度评估') + '</div>'
          + '<div class="dx-sc-kpis">'
          + '  <div class="dx-sc-kpi"><span>股息率</span><b>' + num(raw.div, 2) + '%</b></div>'
          + '  <div class="dx-sc-kpi"><span>市净率</span><b>' + num(raw.pb, 2) + '</b></div>'
          + '  <div class="dx-sc-kpi"><span>总市值</span><b>' + num(raw.mcap, 0) + '亿</b></div>'
          + '</div>'
          + '<div class="dx-sc-mini-bars">' + bars + '</div>'
          + '<div class="dx-sc-it-btns">'
          + '  <button type="button" class="dx-btn primary mini" data-score-detail="' + escAttr(r.code) + '">查看九维评分</button>'
          + '  <button type="button" class="dx-btn mini" data-open-kline="' + escAttr(r.ts_code || r.code) + '" data-open-name="' + escAttr(r.name) + '">K线</button>'
          + '</div>'
          + '</div>';
      }).join('') + '</div>';
    },

    _pickScore(q) {
      const rows = (this._data.branch4 && this._data.branch4.rows) || [];
      if (!q) return;
      let hit = rows.find((r) => String(r.code) === q);
      if (!hit) hit = rows.find((r) => String(r.name) === q);
      if (!hit) hit = rows.find((r) => String(r.code).indexOf(q) === 0 || String(r.name).indexOf(q) >= 0);
      if (!hit) {
        const scrim = this._root && this._root.querySelector('[data-modal="score"]');
        const note = (this._data.branch4 && this._data.branch4.pool_note) || '';
        if (scrim) {
          scrim.hidden = false;
          scrim.innerHTML = '<div class="dx-modal-card">'
            + '<div class="dx-modal-hd"><div class="dx-modal-title"><b>未命中评分池</b></div><button type="button" class="dx-modal-x" data-modal-close="1">✕</button></div>'
            + '<div class="dx-modal-bd"><div class="dx-empty">评分池内没有找到「' + esc(q) + '」。<br>' + esc(note) + '</div></div></div>';
          scrim.querySelector('[data-modal-close="1"]').addEventListener('click', () => this._hideScoreModal());
        }
        return;
      }
      this._showScoreModal(hit.code);
    },

    _dimSubText(key, r, b4) {
      const raw = r.raw || {};
      const missing = !r.dims || r.dims[key] == null;
      if (missing) {
        return (b4.missing_reasons && b4.missing_reasons[key]) ? ('缺失原因：' + b4.missing_reasons[key]) : '当前财报或序列缺失，未纳入分子分母';
      }
      if (key === 'valuation') return 'PE ' + num(raw.pe, 2) + '（5年分位 ' + num(raw.pe_pct, 1) + '%） · PB ' + num(raw.pb, 2) + '（分位 ' + num(raw.pb_pct, 1) + '%）';
      if (key === 'roe') return '扣非 ROE TTM ' + num(raw.roe, 1) + '% · 5年均值 ' + num(raw.roe_avg5, 1) + '% · 标准差 ' + num(raw.roe_std5, 2);
      if (key === 'profit') return '扣非净利率 ' + num(raw.net_margin, 1) + '% · 现金含量 ' + num(raw.cash, 2) + ' · 单季波动 ' + num(raw.q_cv, 2);
      if (key === 'margin') {
        const md = raw.margin_detail || {};
        const rd = md.period || raw.report_date || '—';
        if (md.broker) {
          return '券商单季：扣非同比 ' + sgn(md.kf_yoy, 1) + '% · 归母同比 ' + sgn(md.gmu_yoy, 1) + '% · 营收同比 ' + sgn(md.rev_yoy, 1) + '% · ROE同比 ' + sgn(md.roe_chg, 1) + '%（' + rd + '）';
        }
        if (md.base_neg) {
          const stTxt = md.turn_pos ? '基期为负·本期扭亏' : (md.narrowing ? '基期为负·亏损收窄' : '基期为负·亏损扩大');
          return stTxt + ' · 营收同比 ' + sgn(md.rev_yoy, 1) + '% · 现金流同比 ' + sgn(md.ocf_yoy, 1) + '%（已做0.7置信折算，' + rd + '）';
        }
        return '扣非累计同比 ' + sgn(md.kf_yoy, 1) + '% · 营收同比 ' + sgn(md.rev_yoy, 1) + '% · 现金流同比 ' + sgn(md.ocf_yoy, 1) + '% · ROE变动 ' + sgn(md.roe_chg, 2) + 'pct（' + rd + '）';
      }
      if (key === 'financial_health') {
        if (raw.fh && raw.fh.bank) return '银行专项：核心一级 ' + num(raw.fh.bank.core_tier1, 2) + '% · 资本充足 ' + num(raw.fh.bank.capital, 2) + '% · 不良 ' + num(raw.fh.bank.npl, 2) + '% · 拨备 ' + num(raw.fh.bank.coverage, 1) + '%';
        if (raw.fh && raw.fh.debt != null) return '资产负债率 ' + num(raw.fh.debt, 1) + '% · 有息负债率 ' + num(raw.fh.ib, 1) + '% · 利息保障 ' + num(raw.fh.coverage, 1);
      }
      if (key === 'mine_risk' && raw.mine) return '商誉/净资产 ' + num(raw.mine.goodwill, 2) + '% · 减值/归母 ' + num(raw.mine.impairment, 2) + '%';
      if (key === 'dividend') return 'TTM 股息率 ' + num(raw.div, 2) + '% · 连续分红 ' + (raw.years == null ? '—' : raw.years) + ' 年 · 分红率 ' + num(raw.payout, 1) + '%';
      if (key === 'stability') return '营收 CAGR ' + num(raw.cagr, 1) + '% · 增速波动 CV ' + num(raw.cv, 2);
      if (key === 'lowpoint') return '年内低点 ' + num(raw.year_low, 2) + ' → 现价 ' + num(raw.price, 2) + '（距低点 +' + num(r.pct_from_low, 1) + '%）';
      return '';
    },

    _showScoreModal(code) {
      const scrim = this._root && this._root.querySelector('[data-modal="score"]');
      const b4 = this._data.branch4 || {};
      const r = this._scoreMap().get(String(code));
      if (!scrim || !r) return;

      const dims = b4.dims || [];
      const raw = r.raw || {};
      const g = r.partial ? '部分分' : (r.grade || '缺失');
      const gCls = gradePillCls(r);
      const availDims = dims.filter((d) => r.dims && r.dims[d.key] != null);
      const availWeight = availDims.reduce((sum, d) => sum + d.weight, 0);

      const dimRowsHtml = dims.map((d) => {
        const v = r.dims ? r.dims[d.key] : null;
        const missing = v == null;
        const barW = missing ? 0 : Math.max(0, Math.min(100, v));
        return '<div class="dx-dim-row">'
          + '  <div class="dx-dim-top">'
          + '    <span class="dx-dim-name">' + esc(d.label) + '<span class="dx-dim-w">权重 ' + Math.round(d.weight * 100) + '%</span></span>'
          + '    <span class="dx-dim-val" style="color:' + (missing ? 'var(--dim)' : scoreColor(v)) + '">' + (missing ? '缺失' : num(v, 1) + ' 分') + '</span>'
          + '  </div>'
          + '  <div class="dx-dim-bar"><i style="width:' + barW.toFixed(1) + '%;background:' + (missing ? 'var(--line)' : scoreColor(v)) + '"></i></div>'
          + '  <div class="dx-dim-sub">' + esc(this._dimSubText(d.key, r, b4)) + '</div>'
          + '</div>';
      }).join('');

      const rd = String(raw.report_date || '');
      const rdText = rd ? (rd.indexOf('-') >= 0 ? rd : (rd.slice(0, 4) + '-' + rd.slice(4, 6) + '-' + rd.slice(6, 8))) : '—';
      const conclText = r.partial
        ? ('仅命中「' + availDims.map((d) => d.label).join(' / ') + '」' + availDims.length + ' 个有效维度（有效权重 ' + num(availWeight, 2) + '），其余维度缺失，当前总分为有效权重归一化部分分，不可直接对等原站 9 维全分。')
        : ('九维命中 ' + availDims.length + '/9 维（有效权重 ' + num(availWeight, 2) + '），综合评定为「' + g + '」，建议「' + (r.action || '—') + '」。财报期 ' + rdText + '，总市值 ' + num(raw.mcap, 0) + ' 亿。');

      scrim.hidden = false;
      scrim.innerHTML = ''
        + '<div class="dx-modal-card" role="dialog" aria-modal="true" aria-label="' + escAttr(r.name + ' 九维评分详情') + '">'
        + '  <div class="dx-modal-hd">'
        + '    <div class="dx-modal-title">'
        + '      <b>' + esc(r.name) + '</b>'
        + '      <span class="dx-modal-code">' + esc(r.ts_code || r.code) + '</span>'
        + '      <span class="dx-pill ' + gCls + '">' + esc(g) + '</span>'
        + '    </div>'
        + '    <div style="display:flex;align-items:center;gap:8px">'
        + '      <button type="button" class="dx-btn mini" data-open-kline="' + escAttr(r.ts_code || r.code) + '" data-open-name="' + escAttr(r.name) + '">📈 打开 K 线</button>'
        + '      <button type="button" class="dx-modal-x" data-modal-close="1" aria-label="关闭">✕</button>'
        + '    </div>'
        + '  </div>'
        + '  <div class="dx-modal-bd">'
        + '    <div class="dx-total-row">'
        + '      <div class="dx-total-num"><b style="color:' + (r.partial ? 'var(--dim)' : scoreColor(r.score)) + '">' + num(r.score, 1) + '</b><span class="dx-muted">/ 100</span>' + (r.partial ? '' : starsHtml(r.stars)) + '</div>'
        + '      <div class="dx-total-meta"><b>' + esc(r.action || '部分维度评估') + '</b><span>有效维度 ' + availDims.length + ' / 9（权重 ' + num(availWeight, 2) + '） · 财报期 ' + esc(rdText) + '</span></div>'
        + '    </div>'
        + '    <div class="dx-dim-list">' + dimRowsHtml + '</div>'
        + '    <div class="dx-concl-box' + (r.partial ? ' warn' : '') + '"><b>综合研判：</b>' + esc(conclText) + '</div>'
        + '  </div>'
        + '</div>';

      scrim.querySelector('[data-modal-close="1"]').addEventListener('click', () => this._hideScoreModal());
    },

    _hideScoreModal() {
      const scrim = this._root && this._root.querySelector('[data-modal="score"]');
      if (scrim && !scrim.hidden) scrim.hidden = true;
    },

    // ------------------------------------------------------------ ⑤ 宏观经济（20项统计局指标）

    _renderTab5() {
      const pane = this._pane('5');
      if (!pane) return;
      const macro = this._data.macro || {};
      const inds = macro.indicators || [];
      if (!inds.length) {
        pane.innerHTML = '<div class="dx-card"><div class="dx-empty"><b>宏观经济指标暂未拉取</b><br>请运行 <code>python tools/daxiao/jzz_build.py --index-only</code> 更新宏观序列</div></div>';
        return;
      }

      const catCounts = { all: inds.length };
      MACRO_CAT_META.forEach((c) => { catCounts[c.key] = inds.filter((x) => x.cat === c.key).length; });

      pane.innerHTML = ''
        + '<div class="dx-card">'
        + '  <div class="dx-card-hd">'
        + '    <div class="dx-card-title"><h2>🌐 宏观经济 · 国家统计局 20 项核心指标</h2><span class="dx-pill accent">' + esc(macro.source || '国家统计局') + '</span></div>'
        + '    <div class="dx-card-meta">更新至 <b>' + esc(macro.as_of || '—') + '</b> · ' + inds.length + ' 项指标' + (macro.stale_cache ? ' <span class="dx-warn">（缓存回退）</span>' : '') + '</div>'
        + '  </div>'
        + '  <details class="dx-details" style="margin-top:0;border-top:0;padding-top:0">'
        + '    <summary>数据说明与口径（发布节奏 · 基准线 · 红绿底色含义）</summary>'
        + '    <div class="dx-details-body">'
        + '      <div><b>发布节奏：</b>PMI 指标每月最后一日公布；CPI / PPI 每月 9–10 日前后公布；工业增加值、固投、社零及行业细分每月 15 日前后公布；每年 1–2 月统计数据合并在 3 月中旬披露；GDP 每季度结束后 15 日左右发布。</div>'
        + '      <div><b>视觉与基准：</b>PMI 类以 <b>50 荣枯线</b>作虚线参考，高于 50 代表景气扩张（红涨语义），低于 50 代表收缩（绿跌语义）；同比类以 <b>0% 线</b>作基准线；全国城镇调查失业率无扩张属性，仅展示自身区间波动，环比下降为良性改善。</div>'
        + '    </div>'
        + '  </details>'
        + '  <div class="dx-macro-bar">'
        + '    <div class="dx-sc-chips" data-macro-cats="1">'
        + '      <button type="button" class="dx-chip' + (this._macro.cat === 'all' ? ' on' : '') + '" data-mcat="all">全部 ' + catCounts.all + '</button>'
        + MACRO_CAT_META.map((c) => '<button type="button" class="dx-chip' + (this._macro.cat === c.key ? ' on' : '') + '" data-mcat="' + escAttr(c.key) + '">' + c.icon + ' ' + esc(c.key) + ' ' + catCounts[c.key] + '</button>').join('')
        + '    </div>'
        + '    <div class="dx-span-seg" data-macro-spans="1">'
        + MACRO_SPANS.map((sp) => '<button type="button" data-mspan="' + sp.key + '"' + (this._macro.span === sp.key ? ' class="on"' : '') + '>' + esc(sp.label) + '</button>').join('')
        + '    </div>'
        + '  </div>'
        + '</div>'
        + '<div data-macro-body="1" style="display:flex;flex-direction:column;gap:14px"></div>';

      pane.querySelector('[data-macro-cats="1"]').addEventListener('click', (ev) => {
        const btn = ev.target.closest('[data-mcat]');
        if (!btn) return;
        this._macro.cat = btn.getAttribute('data-mcat');
        pane.querySelectorAll('[data-mcat]').forEach((b) => b.classList.toggle('on', b === btn));
        this._paintMacroBody();
      });
      pane.querySelector('[data-macro-spans="1"]').addEventListener('click', (ev) => {
        const btn = ev.target.closest('[data-mspan]');
        if (!btn) return;
        this._macro.span = btn.getAttribute('data-mspan');
        pane.querySelectorAll('[data-mspan]').forEach((b) => b.classList.toggle('on', b === btn));
        this._paintMacroBody();
      });

      this._paintMacroBody();
    },

    _paintMacroBody() {
      const pane = this._pane('5');
      const host = pane && pane.querySelector('[data-macro-body="1"]');
      if (!host) return;
      const macro = this._data.macro || {};
      const inds = macro.indicators || [];
      const spObj = MACRO_SPANS.find((s) => s.key === this._macro.span) || MACRO_SPANS[2];
      const catsToShow = this._macro.cat === 'all' ? MACRO_CAT_META : MACRO_CAT_META.filter((c) => c.key === this._macro.cat);

      host.innerHTML = catsToShow.map((cat) => {
        const items = inds.filter((x) => x.cat === cat.key);
        if (!items.length) return '';
        return '<section class="dx-macro-cat">'
          + '  <div class="dx-macro-cat-hd">'
          + '    <h3><span>' + cat.icon + '</span><span>' + esc(cat.title) + '</span></h3>'
          + '    <span class="dx-muted">' + items.length + ' 项指标</span>'
          + '  </div>'
          + '  <div class="dx-macro-grid">'
          + items.map((ind) => this._macroCardHtml(ind, cat.cls, spObj)).join('')
          + '  </div>'
          + '</section>';
      }).join('');

      // 绑定原生 SVG 悬浮浮层
      const indMap = new Map();
      inds.forEach((ind) => indMap.set(ind.key, ind));
      host.querySelectorAll('.dx-macro-chart[data-mkey]').forEach((box) => {
        const ind = indMap.get(box.getAttribute('data-mkey'));
        if (!ind) return;
        const pts = this._sliceMacroSeries(ind, spObj);
        if (pts.length < 2) return;
        const svg = box.querySelector('svg');
        const tip = box.querySelector('.dx-tip');
        const hl = svg && svg.querySelector('[data-hl="1"]');
        const hdot = svg && svg.querySelector('[data-hdot="1"]');
        if (!svg || !tip || !hl) return;
        const W = 520, L = 42, R = 14, iw = W - L - R;
        const T = 10, B = 22, ih = 152 - T - B;
        const yMin = Number(box.getAttribute('data-ymin'));
        const yMax = Number(box.getAttribute('data-ymax'));
        const n = pts.length;
        svg.addEventListener('mousemove', (ev) => {
          const rect = svg.getBoundingClientRect();
          const px = (ev.clientX - rect.left) / rect.width * W;
          let i = Math.round((px - L) / iw * (n - 1));
          i = Math.max(0, Math.min(n - 1, i));
          const xPos = L + iw * i / (n - 1);
          const yPos = T + ih * (1 - (pts[i][1] - yMin) / (yMax - yMin || 1));
          hl.setAttribute('x1', xPos.toFixed(1));
          hl.setAttribute('x2', xPos.toFixed(1));
          hl.style.display = 'block';
          if (hdot) {
            hdot.setAttribute('cx', xPos.toFixed(1));
            hdot.setAttribute('cy', yPos.toFixed(1));
            hdot.style.display = 'block';
          }
          const prev = i > 0 ? pts[i - 1][1] : null;
          const diff = prev == null ? null : (pts[i][1] - prev);
          tip.style.display = 'block';
          tip.innerHTML = '<b>' + esc(pts[i][0]) + '</b><br>当期：<b>' + num(pts[i][1], 2) + esc(ind.unit || '%') + '</b>'
            + (diff == null ? '' : '<br>较上期：<b>' + sgn(diff, 2) + esc(ind.unit || '%') + '</b>');
          const cx = ev.clientX - rect.left;
          tip.style.left = Math.min(Math.max(6, cx + 12), Math.max(20, rect.width - 140)) + 'px';
          tip.style.top = Math.max(6, ev.clientY - rect.top - 52) + 'px';
        });
        svg.addEventListener('mouseleave', () => {
          tip.style.display = 'none';
          hl.style.display = 'none';
          if (hdot) hdot.style.display = 'none';
        });
      });
    },

    _sliceMacroSeries(ind, spObj) {
      const entries = Object.entries(ind.series || {});
      if (!entries.length) return [];
      const isQ = String(entries[0][0]).indexOf('Q') >= 0;
      const keep = isQ ? spObj.quarters : spObj.months;
      return entries.slice(Math.max(0, entries.length - keep));
    },

    _macroCardHtml(ind, catCls, spObj) {
      const pts = this._sliceMacroSeries(ind, spObj);
      const isUnemp = ind.key === 'unemployment';
      const refVal = isUnemp ? null : (ind.threshold != null ? Number(ind.threshold) : 0);
      const latest = ind.latest;
      const mom = ind.mom;
      let valCls = 'dx-flat';
      if (latest != null && refVal != null) valCls = latest >= refVal ? 'dx-up' : 'dx-down';
      let momCls = 'dx-flat';
      if (mom != null) momCls = isUnemp ? (mom < 0 ? 'dx-down' : (mom > 0 ? 'dx-up' : 'dx-flat')) : clsNum(mom);

      let chartHtml = '<div class="dx-empty">序列点不足</div>';
      let yMin = 0, yMax = 100;
      if (pts.length >= 2) {
        const vals = pts.map((p) => p[1]);
        let lo = Math.min.apply(null, vals);
        let hi = Math.max.apply(null, vals);
        if (refVal != null && ind.threshold != null) {
          lo = Math.min(lo, refVal - 1.2);
          hi = Math.max(hi, refVal + 1.2);
        }
        const span = Math.max(hi - lo, 0.8);
        lo -= span * 0.14;
        hi += span * 0.14;
        yMin = lo;
        yMax = hi;

        const W = 520, H = 152, L = 42, R = 14, T = 10, B = 22;
        const iw = W - L - R, ih = H - T - B;
        const n = pts.length;
        const x = (i) => L + iw * i / (n - 1);
        const y = (v) => T + ih * (1 - (v - yMin) / (yMax - yMin || 1));

        const parts = [];
        if (refVal != null && refVal >= yMin && refVal <= yMax) {
          const ry = y(refVal);
          parts.push('<rect class="band-hi" x="' + L + '" y="' + T + '" width="' + iw + '" height="' + Math.max(0, ry - T).toFixed(1) + '"/>');
          parts.push('<rect class="band-low" x="' + L + '" y="' + ry.toFixed(1) + '" width="' + iw + '" height="' + Math.max(0, T + ih - ry).toFixed(1) + '"/>');
        }
        for (let g = 0; g <= 3; g++) {
          const gyVal = yMin + (yMax - yMin) * g / 3;
          const gy = y(gyVal);
          parts.push('<line class="grid" x1="' + L + '" y1="' + gy.toFixed(1) + '" x2="' + (W - R) + '" y2="' + gy.toFixed(1) + '"/>');
          parts.push('<text class="ax" x="' + (L - 5) + '" y="' + (gy + 3.5).toFixed(1) + '" text-anchor="end">' + gyVal.toFixed(1) + '</text>');
        }
        if (refVal != null && refVal >= yMin && refVal <= yMax) {
          const ry = y(refVal);
          parts.push('<line class="ref" x1="' + L + '" y1="' + ry.toFixed(1) + '" x2="' + (W - R) + '" y2="' + ry.toFixed(1) + '"/>');
        }
        const xIdxs = [0, Math.floor((n - 1) / 2), n - 1];
        xIdxs.forEach((idx, k) => {
          const anchor = k === 0 ? 'start' : (k === 2 ? 'end' : 'middle');
          parts.push('<text class="ax" x="' + x(idx).toFixed(1) + '" y="' + (H - 5) + '" text-anchor="' + anchor + '">' + esc(pts[idx][0]) + '</text>');
        });
        const polyPts = pts.map((p, i) => x(i).toFixed(1) + ',' + y(p[1]).toFixed(1));
        const baseY = (refVal != null && refVal >= yMin && refVal <= yMax) ? y(refVal) : (T + ih);
        const areaPts = L + ',' + baseY.toFixed(1) + ' ' + polyPts.join(' ') + ' ' + (W - R) + ',' + baseY.toFixed(1);
        parts.push('<polygon class="area" points="' + areaPts + '"/>');
        parts.push('<polyline class="line" points="' + polyPts.join(' ') + '"/>');
        parts.push('<circle class="dot" cx="' + x(n - 1).toFixed(1) + '" cy="' + y(pts[n - 1][1]).toFixed(1) + '" r="3.4"/>');
        parts.push('<line class="hover-line" data-hl="1" x1="0" y1="' + T + '" x2="0" y2="' + (T + ih) + '" style="display:none"/>');
        parts.push('<circle class="dot" data-hdot="1" cx="0" cy="0" r="4.2" style="display:none"/>');
        chartHtml = '<svg class="' + catCls + '" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="' + escAttr(ind.name) + '走势">' + parts.join('') + '</svg><div class="dx-tip"></div>';
      }

      return '<article class="dx-macro-card">'
        + '  <div class="dx-macro-top">'
        + '    <div class="dx-macro-title">'
        + '      <span class="dx-macro-name">' + esc(ind.name) + '</span>'
        + '      <span class="dx-macro-period">最新期 ' + esc(ind.last || '—') + (ind.threshold != null ? ' · 基准 ' + ind.threshold : '') + '</span>'
        + '    </div>'
        + '    <div class="dx-macro-val-box">'
        + '      <span class="dx-macro-val ' + valCls + '">' + (latest == null ? '—' : num(latest, 2) + esc(ind.unit || '%')) + '</span>'
        + '      <span class="dx-macro-mom ' + momCls + '">较上期 ' + (mom == null ? '—' : sgn(mom, 2) + esc(ind.unit || '%')) + '</span>'
        + '    </div>'
        + '  </div>'
        + '  <div class="dx-macro-chart" data-mkey="' + escAttr(ind.key) + '" data-ymin="' + yMin.toFixed(4) + '" data-ymax="' + yMax.toFixed(4) + '">' + chartHtml + '</div>'
        + '  <div class="dx-macro-foot"><span>区间：' + esc(ind.first || '—') + ' ~ ' + esc(ind.last || '—') + '</span><span>全量 ' + esc(ind.n || 0) + ' 期</span></div>'
        + '  <details class="dx-details dx-macro-det">'
        + '    <summary>口径与市场影响</summary>'
        + '    <div class="dx-details-body">'
        + '      <div><b>指标说明：</b>' + esc(ind.desc || '—') + '</div>'
        + '      <div><b>市场影响：</b>' + esc(ind.impact || '—') + '</div>'
        + (ind.note ? '<div><b>口径备注：</b>' + esc(ind.note) + '</div>' : '')
        + '    </div>'
        + '  </details>'
        + '</article>';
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

// 单测入口（node，无浏览器）：镜像 calc.py 的取整与分档，对表在 tests/js/daxiao_units.mjs
export { tempOf, zoneOf };
