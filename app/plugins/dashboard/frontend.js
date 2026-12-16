// 仪表盘卡片 · 模拟盘工作台视图
import { ensureDashboardCss } from './frontend/css.js';
import { errText, heroHtml, kpisHtml, normalizeStockCode } from './frontend/hero.js';
import { buildPositionPool, workbenchHeadHtml, workbenchBodyHtml } from './frontend/tables.js';

const REFRESH_MS = 3000;
const TOAST_MS = 2600;
const DATA_SOURCES = ['/api/ledger?mode=paper', '/api/p/dashboard/dashboard', '/api/p/dashboard/gates'];

const mkDiv = (cls, text) => {
  const el = document.createElement('div');
  if (cls) el.className = cls;
  if (text != null) el.textContent = text;
  return el;
};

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
        ctx, root, api, alive: true, loading: false, pendingLoad: false,
        ledger: null, dash: null, gates: null, activeTab: 'positions', histSub: 'all',
        pages: { positions: 0, active: 0, history: 0 },
        statusText: '账本加载中…（/api/ledger）', isErr: false,
        html: Object.create(null), text: Object.create(null), toastTimer: null, el: {},
      };
      this._db = S;

      const wrap = mkDiv('db-root');
      const extSlot = mkDiv('db-ext-slot');
      extSlot.setAttribute('data-slot', 'dashboard-toolbar');
      extSlot.hidden = true;
      const hero = mkDiv('db-hero card');
      const kpis = mkDiv('lg-kpis');
      const wbCard = mkDiv('dash-card db-workbench');
      const wbHead = mkDiv('db-wb-head');
      const wbBody = mkDiv('db-wb-body');
      wbCard.append(wbHead, wbBody);
      const toast = mkDiv('db-toast', '');
      toast.hidden = true;
      const src = mkDiv('db-src', '数据源：/api/ledger?mode=paper（模拟盘账本）· /api/p/dashboard/gates（三道门风控） · /api/p/dashboard/dashboard（看门狗与环境状态）。点击个股可打开 K 线并透传当前持仓股池。');
      wrap.append(extSlot, hero, kpis, wbCard, toast, src);
      root.append(wrap);
      S.el = { wrap, extSlot, hero, kpis, wbCard, wbHead, wbBody, toast };

      const setHtml = (el, html, key) => {
        if (!el || S.html[key] === html) return false;
        S.html[key] = html;
        el.innerHTML = html;
        return true;
      };
      const showToast = (text) => {
        if (!S.el.toast) return;
        if (S.text.toast !== text) { S.text.toast = text; S.el.toast.textContent = text; }
        S.el.toast.hidden = false;
        if (S.toastTimer) clearTimeout(S.toastTimer);
        S.toastTimer = setTimeout(() => { if (S.el.toast) S.el.toast.hidden = true; }, TOAST_MS);
      };

      const syncKlinePools = (container, posPool) => {
        if (!container || !container.querySelectorAll) return;
        const nodes = container.querySelectorAll('[data-open-kline]');
        if (!nodes.length) return;
        let list = posPool.length >= 2 ? posPool : null;
        if (S.activeTab !== 'positions') {
          const seen = Object.create(null);
          const tabPool = [];
          for (const nd of nodes) {
            const c = normalizeStockCode(nd.getAttribute('data-open-kline') || '');
            if (!c || /\.TI$/i.test(c) || seen[c]) continue;
            seen[c] = 1;
            tabPool.push({ code: c, name: nd.getAttribute('data-open-name') || c });
          }
          if (tabPool.length >= 2) list = tabPool;
        }
        for (const nd of nodes) nd._klineList = list;
      };

      const render = () => {
        const posPool = buildPositionPool(S.ledger);
        setHtml(S.el.hero, heroHtml({ gates: S.gates, dash: S.dash, ledger: S.ledger, statusText: S.statusText, isErr: S.isErr }), 'hero');
        setHtml(S.el.kpis, kpisHtml(S.ledger, S.dash, S.gates), 'kpis');
        setHtml(S.el.wbHead, workbenchHeadHtml(S.ledger, S), 'wbHead');
        if (setHtml(S.el.wbBody, workbenchBodyHtml(S.ledger, S.gates, S), 'wbBody')) syncKlinePools(S.el.wbBody, posPool);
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
          if (lg && lg.__error) { S.statusText = '账本加载失败：' + lg.__error; S.isErr = true; }
          else if (lg && lg.ok === false) { S.statusText = '账本不可用：' + (lg.error || 'ok=false'); S.isErr = true; }
          else { S.statusText = `模拟盘账本 · asof ${(lg && lg.asof) || '—'} · 每 ${Math.round(REFRESH_MS / 1000)}s 刷新`; S.isErr = false; }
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
              detail: { action, slotEl: extSlot, refresh: () => S.load() }, bubbles: true,
            }));
          }
        } catch (e) { /* 静默 */ }
      };

      wrap.addEventListener('click', async (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        const tabBtn = t.closest('[data-tab]');
        if (tabBtn) {
          const next = tabBtn.getAttribute('data-tab');
          if (next && next !== S.activeTab) { S.activeTab = next; render(); }
          return;
        }
        const subBtn = t.closest('[data-hist-sub]');
        if (subBtn) {
          const next = subBtn.getAttribute('data-hist-sub');
          if (next && next !== S.histSub) { S.histSub = next; S.pages.history = 0; render(); }
          return;
        }
        const pgBtn = t.closest('[data-page-tab]');
        if (pgBtn && !pgBtn.disabled) {
          const pk = pgBtn.getAttribute('data-page-tab');
          const dir = Number(pgBtn.getAttribute('data-page-dir') || 0);
          if (pk && dir) { S.pages[pk] = Math.max(0, (S.pages[pk] || 0) + dir); render(); }
          return;
        }
        if (t.closest('[data-act="open-pool-compare"]')) {
          const pool = buildPositionPool(S.ledger);
          if (pool.length) {
            document.dispatchEvent(new CustomEvent('panel:open-kline', {
              detail: { code: pool[0].code, name: pool[0].name, list: pool }, bubbles: true, cancelable: true,
            }));
          }
          return;
        }
        const btn = t.closest('[data-cancel],[data-ccancel]');
        if (btn && !btn.disabled) {
          const isCond = btn.hasAttribute('data-ccancel');
          const id = btn.getAttribute(isCond ? 'data-ccancel' : 'data-cancel') || '';
          if (!id) return;
          btn.disabled = true;
          btn.textContent = '…';
          try {
            await api.post(isCond ? '/api/condition/cancel' : '/api/order/cancel', isCond ? { cond_id: id } : { order_id: id });
            if (!S.alive) return;
            showToast(isCond ? '条件单已撤' : '委托已撤');
            await load();
          } catch (e) {
            if (S.alive) { showToast('撤单失败：' + errText(e)); btn.disabled = false; btn.textContent = '撤'; }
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
