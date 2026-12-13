// ============================================================================
// 仪表盘卡片 · 模拟盘工作台视图（模块化重构：./frontend/{css,hero,tables}.js）
// ----------------------------------------------------------------------------
// 契约：
//   1. 只用 ctx.api.get / ctx.api.post；只读 /api/ledger?mode=paper、
//      /api/p/dashboard/dashboard、/api/p/dashboard/gates。
//   2. 零裸色硬编码（全部使用 themes.css 语义 token），import 期零 DOM 副作用。
//   3. 骨架只建一次；每次刷新经 setHtml / setText 字符串比对，内容不变不碰 DOM。
//   4. refreshEvery: 3000；上一轮未返回时不叠请求；支持个股跳 K 线与持仓股池透传。
// ============================================================================
import { ensureDashboardCss } from './frontend/css.js';
import { errText, heroHtml, kpisHtml, normalizeStockCode } from './frontend/hero.js';
import { buildPositionPool, workbenchHeadHtml, workbenchBodyHtml } from './frontend/tables.js';

const REFRESH_MS = 3000;
const TOAST_MS = 2600;

// 卡的数据源（与 backend.py::DATA_SOURCES 逐条对应，测试锁一致性）
const DATA_SOURCES = ['/api/ledger?mode=paper', '/api/p/dashboard/dashboard', '/api/p/dashboard/gates'];

export default {
  cards: [{
    id: 'dashboard.main',
    title: '仪表盘',
    slot: 'main',
    order: 5,
    refreshEvery: REFRESH_MS,

    async mount(root, ctx) {
      ensureDashboardCss();
      root.textContent = '';
      const api = ctx.api;
      const S = {
        ctx,
        root,
        api,
        alive: true,
        loading: false,
        pendingLoad: false,
        ledger: null,
        dash: null,
        gates: null,
        activeTab: 'positions',
        histSub: 'all',
        pages: { positions: 0, active: 0, history: 0 },
        statusText: '账本加载中…（/api/ledger）',
        isErr: false,
        html: Object.create(null),
        text: Object.create(null),
        toastTimer: null,
        el: {},
      };
      this._db = S;

      const div = (cls, text) => {
        const el = document.createElement('div');
        if (cls) el.className = cls;
        if (text != null) el.textContent = text;
        return el;
      };

      // ---- 骨架只建一次，之后经 setHtml 比对写入（零屏闪、零布局抖动）
      const wrap = div('db-root');
      const extSlot = div('db-ext-slot');
      extSlot.setAttribute('data-slot', 'dashboard-toolbar');
      extSlot.hidden = true;
      const hero = div('db-hero card');
      const kpis = div('lg-kpis');
      const wbCard = div('dash-card db-workbench');
      const wbHead = div('db-wb-head');
      const wbBody = div('db-wb-body');
      wbCard.append(wbHead, wbBody);

      const toast = div('db-toast', '');
      toast.hidden = true;

      const src = div(
        'db-src',
        '数据源：/api/ledger?mode=paper（模拟盘账本）· /api/p/dashboard/gates（三道门风控）'
          + ' · /api/p/dashboard/dashboard（看门狗与环境状态）。点击个股可打开 K 线并透传当前持仓股池。'
      );

      wrap.append(extSlot, hero, kpis, wbCard, toast, src);
      root.append(wrap);

      S.el = { wrap, extSlot, hero, kpis, wbCard, wbHead, wbBody, toast };

      const setHtml = (el, html, key) => {
        if (!el) return false;
        if (S.html[key] === html) return false;
        S.html[key] = html;
        el.innerHTML = html;
        return true;
      };

      const setText = (el, text, key) => {
        if (!el) return false;
        if (S.text[key] === text) return false;
        S.text[key] = text;
        el.textContent = text;
        return true;
      };

      const showToast = (text) => {
        if (!S.el.toast) return;
        setText(S.el.toast, text, 'toast');
        S.el.toast.hidden = false;
        if (S.toastTimer) clearTimeout(S.toastTimer);
        S.toastTimer = setTimeout(() => {
          if (S.el.toast) S.el.toast.hidden = true;
        }, TOAST_MS);
      };

      // 持仓股池透传给全站 K 线桥（shell_overlays.js::klineListOf 读取 node._klineList）
      const syncKlinePools = (container, posPool) => {
        if (!container || !container.querySelectorAll) return;
        const nodes = container.querySelectorAll('[data-open-kline]');
        if (!nodes.length) return;
        let list = null;
        if (S.activeTab === 'positions') {
          list = posPool.length >= 2 ? posPool : null;
        } else {
          const seen = Object.create(null);
          const tabPool = [];
          for (let i = 0; i < nodes.length; i++) {
            const c = normalizeStockCode(nodes[i].getAttribute('data-open-kline') || '');
            if (!c || /\.TI$/i.test(c) || seen[c]) continue;
            seen[c] = 1;
            tabPool.push({ code: c, name: nodes[i].getAttribute('data-open-name') || c });
          }
          list = tabPool.length >= 2 ? tabPool : (posPool.length >= 2 ? posPool : null);
        }
        for (let i = 0; i < nodes.length; i++) {
          nodes[i]._klineList = list;
        }
      };

      const render = () => {
        const posPool = buildPositionPool(S.ledger);
        setHtml(
          S.el.hero,
          heroHtml({
            gates: S.gates,
            dash: S.dash,
            ledger: S.ledger,
            statusText: S.statusText,
            isErr: S.isErr,
          }),
          'hero'
        );
        setHtml(S.el.kpis, kpisHtml(S.ledger, S.dash, S.gates), 'kpis');
        setHtml(S.el.wbHead, workbenchHeadHtml(S.ledger, S), 'wbHead');
        const bodyChanged = setHtml(S.el.wbBody, workbenchBodyHtml(S.ledger, S.gates, S), 'wbBody');
        if (bodyChanged) syncKlinePools(S.el.wbBody, posPool);
      };

      const load = async () => {
        if (!S.alive || S.loading) return;
        S.loading = true;
        try {
          const [lg, dash, gatesData] = await Promise.all([
            api.get('/api/ledger?mode=paper').catch((e) => ({ __error: errText(e) })),
            api.get('/api/p/dashboard/dashboard').catch(() => null),
            api.get('/api/p/dashboard/gates').catch(() => null),
          ]);
          if (!S.alive) return;
          S.ledger = lg;
          if (dash) S.dash = dash;
          if (gatesData) S.gates = gatesData;
          if (lg && lg.__error) {
            S.statusText = '账本加载失败：' + lg.__error;
            S.isErr = true;
          } else if (lg && lg.ok === false) {
            S.statusText = '账本不可用：' + (lg.error || 'ok=false');
            S.isErr = true;
          } else {
            S.statusText = '模拟盘账本 · asof ' + ((lg && lg.asof) || '—')
              + ' · 每 ' + Math.round(REFRESH_MS / 1000) + 's 刷新';
            S.isErr = false;
          }
          render();
        } finally {
          S.loading = false;
          if (S.alive && S.pendingLoad) {
            S.pendingLoad = false;
            Promise.resolve().then(() => { if (S.alive) load(); });
          }
        }
      };
      S.load = load;
      S.render = render;
      S.emitSlot = (action) => {
        try {
          if (typeof CustomEvent === 'function' && typeof document !== 'undefined') {
            document.dispatchEvent(new CustomEvent('panel:dashboard-slot', {
              detail: { action, slotEl: extSlot, refresh: () => S.load() },
              bubbles: true,
            }));
          }
        } catch (e) { /* 无监听方时静默 */ }
      };

      wrap.addEventListener('click', async (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;

        const tabBtn = t.closest('[data-tab]');
        if (tabBtn) {
          const nextTab = tabBtn.getAttribute('data-tab');
          if (nextTab && nextTab !== S.activeTab) {
            S.activeTab = nextTab;
            render();
          }
          return;
        }

        const subBtn = t.closest('[data-hist-sub]');
        if (subBtn) {
          const nextSub = subBtn.getAttribute('data-hist-sub');
          if (nextSub && nextSub !== S.histSub) {
            S.histSub = nextSub;
            S.pages.history = 0;
            render();
          }
          return;
        }

        const pgBtn = t.closest('[data-page-tab]');
        if (pgBtn && !pgBtn.disabled) {
          const pk = pgBtn.getAttribute('data-page-tab');
          const dir = Number(pgBtn.getAttribute('data-page-dir') || 0);
          if (pk && dir) {
            S.pages[pk] = Math.max(0, (S.pages[pk] || 0) + dir);
            render();
          }
          return;
        }

        const poolBtn = t.closest('[data-act="open-pool-compare"]');
        if (poolBtn) {
          const pool = buildPositionPool(S.ledger);
          if (pool.length) {
            document.dispatchEvent(new CustomEvent('panel:open-kline', {
              detail: { code: pool[0].code, name: pool[0].name, list: pool },
              bubbles: true,
              cancelable: true,
            }));
          }
          return;
        }

        const btn = t.closest('[data-cancel],[data-ccancel]');
        if (btn) {
          if (btn.disabled) return;
          const isCond = btn.hasAttribute('data-ccancel');
          const id = btn.getAttribute(isCond ? 'data-ccancel' : 'data-cancel') || '';
          if (!id) return;
          btn.disabled = true;
          btn.textContent = '…';
          try {
            if (isCond) {
              await api.post('/api/condition/cancel', { cond_id: id });
            } else {
              await api.post('/api/order/cancel', { order_id: id });
            }
            if (!S.alive) return;
            showToast(isCond ? '条件单已撤' : '委托已撤');
            await load();
          } catch (e) {
            if (S.alive) {
              showToast('撤单失败：' + errText(e));
              btn.disabled = false;
              btn.textContent = '撤';
            }
          }
          return;
        }

        const jump = t.closest('[data-open-card]');
        if (jump) {
          const id = jump.getAttribute('data-open-card');
          let handled = false;
          try {
            const e = new CustomEvent('panel:open-card', { detail: { pluginId: id }, bubbles: true, cancelable: true });
            document.dispatchEvent(e);
            handled = e.defaultPrevented;
          } catch (err) { handled = false; }
          if (!handled) console.debug('[dashboard] 无监听方：panel:open-card', id);
        }
      });

      render();
      S.emitSlot('mount');
      await load();
    },

    async unmount() {
      const S = this._db;
      if (!S) return;
      S.alive = false;
      if (typeof S.emitSlot === 'function') S.emitSlot('unmount');
      if (S.toastTimer) clearTimeout(S.toastTimer);
      S.html = Object.create(null);
      S.text = Object.create(null);
      this._db = null;
    },

    async refresh() {
      const S = this._db;
      if (!S || !S.alive) return;
      if (S.loading) return;
      await S.load();
    },

    async onSimClockChange() {
      const S = this._db;
      if (!S || !S.alive) return;
      if (S.loading) { S.pendingLoad = true; return; }
      await S.load();
    },
  }],
};
