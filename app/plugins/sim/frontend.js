// 模拟道场 · 主卡片 sim.main 入口（4 大独立工作区：K线训练 · 分时训练 · 整面板时光机 · 归因&错题本）
import { ensureSimCss } from './frontend/css.js?v=1.0.1';
import './frontend/dashboard_slot.js?v=1.0.1';
import './frontend/replay_news_pop.js?v=1.0.1';
import { WORKSPACE_TABS, emitToast, esc, fmtDate, getSimShell, isTypingTarget } from './frontend/helpers.js?v=1.0.1';
import { createOrderModal } from './frontend/order_modal.js?v=1.0.1';
import { createDojoView } from './frontend/dojo_view.js?v=1.0.1';
import { createReplayView } from './frontend/replay_view.js?v=1.0.1';
import { createAnalyticsView } from './frontend/analytics_view.js?v=1.0.1';

const ALT_TAB = { '1': 'dojo_kline', '2': 'dojo_intraday', '3': 'replay', '4': 'analytics' };
const normalizeTab = (raw) => (raw === 'dojo' ? 'dojo_kline' : (WORKSPACE_TABS.some((t) => t.id === raw) ? raw : ''));

export default {
  cards: [{
    id: 'sim.main', title: '模拟道场', slot: 'main', order: 42,

    async mount(host, ctx) {
      ensureSimCss();
      this._host = host; this._ctx = ctx; this._unmounted = false;
      this._badges = { dojo_kline: '', dojo_intraday: '', replay: '', analytics: '' };
      this._loaded = { dojo_kline: false, dojo_intraday: false, replay: false, analytics: false };
      const shell = getSimShell(), inReplay = Boolean(shell?.isReplay?.()), args = ctx?.card?.args || {};
      this._tab = normalizeTab(args.tab) || (inReplay ? 'replay' : 'dojo_kline');
      const tabsHtml = WORKSPACE_TABS.map((t) => `<button type="button" class="sim-tab${t.id === this._tab ? ' on' : ''}" data-sim-tab="${t.id}"><span>${t.icon}</span><span>${esc(t.label)}</span><span class="sim-tab-badge" data-tab-badge="${t.id}" hidden></span></button>`).join('');
      const panesHtml = WORKSPACE_TABS.map((t) => `<section class="sim-pane${t.id === this._tab ? ' on' : ''}" data-sim-pane="${t.id}"></section>`).join('');
      host.innerHTML = `<div class="sim-root"><header class="sim-topbar"><div class="sim-topbar-l"><h2 class="sim-topbar-title">🥋 模拟道场</h2><nav class="sim-tabs" aria-label="模拟道场工作区切换">${tabsHtml}</nav></div><div class="sim-topbar-r"><span class="sim-pill" data-sim-status>⚡ 实盘训练态</span><button type="button" class="sim-btn mini" data-top-act="refresh">↻ 刷新</button></div></header><div class="sim-replay-banner" data-replay-banner hidden><div class="sim-replay-banner-l"><i class="sim-replay-pulse" aria-hidden="true"></i><b data-replay-text>⏳ 当前正处于全盘时光机战役中</b></div><div style="display:flex;gap:6px;flex-wrap:wrap"><button type="button" class="sim-btn primary mini" data-top-act="goto-replay">⏳ 聚焦时光机指挥台</button><button type="button" class="sim-btn buy mini" data-top-act="replay-quick-order">⚡ 战役极速下单</button></div></div>${panesHtml}<div class="sim-modal-scrim" data-sim-modal hidden></div></div>`;
      const root = (this._root = host.firstChild), paneOf = (id) => root.querySelector(`[data-sim-pane="${id}"]`);

      this._onKeyDown = (ev) => {
        if (this._unmounted || host.hidden) return;
        if (ev.key === 'Escape' && this._orderModal?.isOpen()) {
          ev.preventDefault(); ev.stopImmediatePropagation(); this._orderModal.close(); return;
        }
        if (ev.altKey && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey && !isTypingTarget(ev) && ALT_TAB[ev.key]) {
          ev.preventDefault(); ev.stopImmediatePropagation(); this._switchTab(ALT_TAB[ev.key]);
        }
      };
      document.addEventListener('keydown', this._onKeyDown, true);

      this._orderModal = createOrderModal({
        scrimEl: root.querySelector('[data-sim-modal]'), api: ctx.api,
        onExecuted: async () => { if (this._tab === 'replay' && this._views.replay) await this._views.replay.load(); this._loaded.analytics = false; },
      });

      const mkDojo = (fixedMode) => createDojoView({
        container: paneOf('dojo_' + fixedMode), api: ctx.api, fixedMode,
        storageKey: 'v2.sim.lastDojoUid.' + fixedMode, onMistakeSaved: () => { this._loaded.analytics = false; },
      });
      this._views = {
        dojo_kline: mkDojo('kline'), dojo_intraday: mkDojo('intraday'),
        replay: createReplayView({ container: paneOf('replay'), api: ctx.api, orderModal: this._orderModal, onReplayChange: (s) => this._syncReplayBanner(s) }),
        analytics: createAnalyticsView({
          container: paneOf('analytics'), api: ctx.api,
          onCountChange: (info) => { if (info?.mistakeCount != null) this._setBadge('analytics', info.mistakeCount > 0 ? String(info.mistakeCount) : ''); },
          onRetestMistake: async (id) => { await this._switchTab('dojo_kline'); if (!this._unmounted && this._views.dojo_kline) await this._views.dojo_kline.startMistakeRetest(id); },
        }),
      };

      root.addEventListener('click', (ev) => {
        const tabBtn = ev.target.closest('[data-sim-tab]');
        if (tabBtn) { this._switchTab(tabBtn.getAttribute('data-sim-tab')); return; }
        const act = ev.target.closest('[data-top-act]')?.getAttribute('data-top-act');
        if (act === 'refresh') { this._reloadCurrentTab(); emitToast('✓ 模拟道场已刷新'); }
        else if (act === 'goto-replay') this._switchTab('replay');
        else if (act === 'replay-quick-order') {
          const sess = this._views.replay?.getActiveSession() || getSimShell()?.getSession?.();
          const uid = sess?.uid || sess?.session_id;
          if (uid) this._orderModal.open({ uid, universeName: sess.name || '时光机战役', side: 'BUY', availCash: Number(sess.cash ?? sess.ledger_equity ?? 500000) });
          else emitToast('未找到活跃时光战役');
        }
      });

      this._syncReplayBanner(inReplay ? shell.getSession() : null);
      if (args.mistake_id) {
        await this._switchTab('dojo_kline');
        if (!this._unmounted && this._views.dojo_kline) await this._views.dojo_kline.startMistakeRetest(args.mistake_id);
      } else await this._switchTab(this._tab, { force: true });
    },

    async unmount() {
      this._unmounted = true;
      if (this._onKeyDown) { document.removeEventListener('keydown', this._onKeyDown, true); this._onKeyDown = null; }
      this._orderModal?.destroy(); this._orderModal = null;
      Object.values(this._views || {}).forEach((v) => v?.destroy?.());
      this._views = null; this._root?.parentNode?.removeChild(this._root); this._root = null; this._host = null;
    },
    onSimClockChange(detail) {
      if (this._unmounted) return;
      const sess = (detail && typeof detail === 'object' && detail.session !== undefined) ? detail.session : detail;
      this._syncReplayBanner(sess); this._views?.replay?.syncFromShell(sess, detail);
    },
    _setBadge(tabId, text) {
      this._badges[tabId] = text || '';
      const el = this._root?.querySelector(`[data-tab-badge="${tabId}"]`);
      if (el) { el.textContent = text || ''; el.hidden = !text; }
    },

    _syncReplayBanner(sess) {
      if (!this._root) return;
      const shell = getSimShell();
      const cur = sess !== undefined ? sess : (shell?.isReplay?.() ? shell.getSession() : null);
      const active = Boolean(cur && (cur.session_id || cur.as_of_date));
      const banner = this._root.querySelector('[data-replay-banner]');
      if (banner) {
        banner.hidden = !active;
        const txt = active && this._root.querySelector('[data-replay-text]');
        if (txt) txt.textContent = `⏳ 全盘时光机战役中 · ${fmtDate(cur.as_of_date)} ${String(cur.as_of_time || '09:30').slice(0, 5)} · ${cur.phase_label || '推演中'}`;
      }
      const pill = this._root.querySelector('[data-sim-status]');
      if (pill) { pill.className = 'sim-pill ' + (active ? 'warn' : 'down'); pill.textContent = active ? '⏳ 时光机回放态' : '⚡ 实盘训练态'; }
      this._setBadge('replay', active ? 'LIVE' : '');
    },

    async _switchTab(tabId, opts = {}) {
      const target = normalizeTab(tabId);
      if (this._unmounted || !this._root || !target) return;
      this._tab = target;
      this._root.querySelectorAll('[data-sim-tab]').forEach((b) => b.classList.toggle('on', b.getAttribute('data-sim-tab') === target));
      this._root.querySelectorAll('[data-sim-pane]').forEach((p) => p.classList.toggle('on', p.getAttribute('data-sim-pane') === target));
      this._views.dojo_kline?.setActive(target === 'dojo_kline');
      this._views.dojo_intraday?.setActive(target === 'dojo_intraday');
      if (opts.force || !this._loaded[target]) { this._loaded[target] = true; await this._reloadCurrentTab(); }
    },

    async _reloadCurrentTab() {
      if (!this._unmounted) await this._views?.[this._tab]?.load();
    },
  }],
};
