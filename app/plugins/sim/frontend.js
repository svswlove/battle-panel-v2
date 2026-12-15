// 模拟道场 · 主卡片 sim.main 入口（4 大独立工作区：K线训练 · 分时训练 · 整面板时光机 · 归因&错题本）
import { ensureSimCss } from './frontend/css.js';
import './frontend/dashboard_slot.js';
import { WORKSPACE_TABS, emitToast, esc, fmtDate, getSimShell, isTypingTarget } from './frontend/helpers.js';
import { createOrderModal } from './frontend/order_modal.js';
import { createDojoView } from './frontend/dojo_view.js';
import { createReplayView } from './frontend/replay_view.js';
import { createAnalyticsView } from './frontend/analytics_view.js';

function normalizeTab(raw) {
  if (raw === 'dojo') return 'dojo_kline';
  return WORKSPACE_TABS.some((t) => t.id === raw) ? raw : '';
}

export default {
  cards: [{
    id: 'sim.main',
    title: '模拟道场',
    slot: 'main',
    order: 42,

    async mount(host, ctx) {
      ensureSimCss();
      this._host = host;
      this._ctx = ctx;
      this._unmounted = false;
      this._tab = 'dojo_kline';
      this._badges = { dojo_kline: '', dojo_intraday: '', replay: '', analytics: '' };
      this._loaded = { dojo_kline: false, dojo_intraday: false, replay: false, analytics: false };

      const shell = getSimShell();
      const inReplay = Boolean(shell && typeof shell.isReplay === 'function' && shell.isReplay());
      const args = (ctx && ctx.card && ctx.card.args) || {};
      const reqTab = normalizeTab(args.tab);
      if (reqTab) this._tab = reqTab;
      else if (inReplay) this._tab = 'replay';

      host.innerHTML = '<div class="sim-root">'
        + '<header class="sim-topbar">'
        + '  <div class="sim-topbar-l">'
        + '    <h2 class="sim-topbar-title">🥋 模拟道场</h2>'
        + '    <nav class="sim-tabs" aria-label="模拟道场工作区切换">'
        + WORKSPACE_TABS.map((t) => '<button type="button" class="sim-tab' + (t.id === this._tab ? ' on' : '') + '" data-sim-tab="' + t.id + '">'
          + '<span>' + t.icon + '</span><span>' + esc(t.label) + '</span>'
          + '<span class="sim-tab-badge" data-tab-badge="' + t.id + '" hidden></span></button>').join('')
        + '    </nav>'
        + '  </div>'
        + '  <div class="sim-topbar-r">'
        + '    <span class="sim-pill" data-sim-status>⚡ 实盘训练态</span>'
        + '    <button type="button" class="sim-btn mini" data-top-act="refresh">↻ 刷新</button>'
        + '  </div>'
        + '</header>'
        + '<div class="sim-replay-banner" data-replay-banner hidden>'
        + '  <div class="sim-replay-banner-l">'
        + '    <i class="sim-replay-pulse" aria-hidden="true"></i>'
        + '    <b data-replay-text>⏳ 当前正处于全盘时光机战役中</b>'
        + '  </div>'
        + '  <div style="display:flex;gap:6px;flex-wrap:wrap">'
        + '    <button type="button" class="sim-btn primary mini" data-top-act="goto-replay">⏳ 聚焦时光机指挥台</button>'
        + '    <button type="button" class="sim-btn buy mini" data-top-act="replay-quick-order">⚡ 战役极速下单</button>'
        + '  </div>'
        + '</div>'
        + WORKSPACE_TABS.map((t) => '<section class="sim-pane' + (t.id === this._tab ? ' on' : '') + '" data-sim-pane="' + t.id + '"></section>').join('')
        + '<div class="sim-modal-scrim" data-sim-modal hidden></div>'
        + '</div>';

      this._root = host.firstChild;
      const root = this._root;
      const paneOf = (id) => root.querySelector('[data-sim-pane="' + id + '"]');

      // 捕获阶段优先于嵌入式 kline v2 接管 Alt+1/2/3/4 与下单弹窗 Esc
      this._onKeyDown = (ev) => {
        if (this._unmounted || host.hidden) return;
        if (ev.key === 'Escape' && this._orderModal && this._orderModal.isOpen()) {
          ev.preventDefault();
          ev.stopImmediatePropagation();
          this._orderModal.close();
          return;
        }
        if (ev.altKey && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey && !isTypingTarget(ev)) {
          const map = { '1': 'dojo_kline', '2': 'dojo_intraday', '3': 'replay', '4': 'analytics' };
          if (map[ev.key]) {
            ev.preventDefault();
            ev.stopImmediatePropagation();
            this._switchTab(map[ev.key]);
          }
        }
      };
      document.addEventListener('keydown', this._onKeyDown, true);

      this._orderModal = createOrderModal({
        scrimEl: root.querySelector('[data-sim-modal]'),
        api: ctx.api,
        onExecuted: async () => {
          if (this._tab === 'replay' && this._replay) await this._replay.load();
          this._loaded.analytics = false;
        },
      });

      this._dojoKline = createDojoView({
        container: paneOf('dojo_kline'),
        api: ctx.api,
        fixedMode: 'kline',
        storageKey: 'v2.sim.lastDojoUid.kline',
        onMistakeSaved: () => { this._loaded.analytics = false; },
      });

      this._dojoIntraday = createDojoView({
        container: paneOf('dojo_intraday'),
        api: ctx.api,
        fixedMode: 'intraday',
        storageKey: 'v2.sim.lastDojoUid.intraday',
        onMistakeSaved: () => { this._loaded.analytics = false; },
      });

      this._replay = createReplayView({
        container: paneOf('replay'),
        api: ctx.api,
        orderModal: this._orderModal,
        onReplayChange: (sess) => this._syncReplayBanner(sess),
      });

      this._analytics = createAnalyticsView({
        container: paneOf('analytics'),
        api: ctx.api,
        onCountChange: (info) => {
          if (info && info.mistakeCount != null) this._setBadge('analytics', info.mistakeCount > 0 ? String(info.mistakeCount) : '');
        },
        onRetestMistake: async (mistakeId) => {
          await this._switchTab('dojo_kline');
          if (!this._unmounted && this._dojoKline) await this._dojoKline.startMistakeRetest(mistakeId);
        },
      });

      root.querySelector('.sim-tabs').addEventListener('click', (ev) => {
        const btn = ev.target.closest('[data-sim-tab]');
        if (btn) this._switchTab(btn.getAttribute('data-sim-tab'));
      });

      root.addEventListener('click', (ev) => {
        const btn = ev.target.closest('[data-top-act]');
        if (!btn) return;
        const act = btn.getAttribute('data-top-act');
        if (act === 'refresh') {
          this._reloadCurrentTab();
          emitToast('✓ 模拟道场已刷新');
        } else if (act === 'goto-replay') {
          this._switchTab('replay');
        } else if (act === 'replay-quick-order') {
          const sess = (this._replay && this._replay.getActiveSession()) || (getSimShell() && getSimShell().getSession());
          const uid = sess && (sess.uid || sess.session_id);
          if (uid) this._orderModal.open({ uid, universeName: (sess && sess.name) || '时光机战役', side: 'BUY', availCash: Number((sess && (sess.cash ?? sess.ledger_equity)) || 500000) });
          else emitToast('未找到活跃时光战役');
        }
      });

      this._syncReplayBanner(inReplay ? shell.getSession() : null);
      if (args.mistake_id) {
        await this._switchTab('dojo_kline');
        if (!this._unmounted && this._dojoKline) await this._dojoKline.startMistakeRetest(args.mistake_id);
      } else {
        await this._switchTab(this._tab, { force: true });
      }
    },

    async unmount() {
      this._unmounted = true;
      if (this._onKeyDown) {
        document.removeEventListener('keydown', this._onKeyDown, true);
        this._onKeyDown = null;
      }
      if (this._orderModal) { this._orderModal.destroy(); this._orderModal = null; }
      if (this._dojoKline) { this._dojoKline.destroy(); this._dojoKline = null; }
      if (this._dojoIntraday) { this._dojoIntraday.destroy(); this._dojoIntraday = null; }
      if (this._replay) { this._replay.destroy(); this._replay = null; }
      if (this._analytics) { this._analytics.destroy(); this._analytics = null; }
      if (this._root && this._root.parentNode) this._root.parentNode.removeChild(this._root);
      this._root = null;
      this._host = null;
    },

    onSimClockChange(detail) {
      if (this._unmounted) return;
      const sess = (detail && typeof detail === 'object' && detail.session !== undefined) ? detail.session : detail;
      this._syncReplayBanner(sess);
      if (this._replay) this._replay.syncFromShell(sess, detail);
    },

    _setBadge(tabId, text) {
      this._badges[tabId] = text || '';
      const el = this._root && this._root.querySelector('[data-tab-badge="' + tabId + '"]');
      if (!el) return;
      el.textContent = text || '';
      el.hidden = !text;
    },

    _syncReplayBanner(sess) {
      if (!this._root) return;
      const shell = getSimShell();
      const cur = sess !== undefined ? sess : (shell && shell.isReplay && shell.isReplay() ? shell.getSession() : null);
      const banner = this._root.querySelector('[data-replay-banner]');
      const statusPill = this._root.querySelector('[data-sim-status]');
      const active = Boolean(cur && (cur.session_id || cur.as_of_date));
      if (banner) {
        banner.hidden = !active;
        if (active) {
          const txt = this._root.querySelector('[data-replay-text]');
          if (txt) {
            txt.textContent = '⏳ 全盘时光机战役中 · ' + fmtDate(cur.as_of_date) + ' '
              + String(cur.as_of_time || '09:30').slice(0, 5) + ' · ' + (cur.phase_label || '推演中');
          }
        }
      }
      if (statusPill) {
        statusPill.className = 'sim-pill ' + (active ? 'warn' : 'down');
        statusPill.textContent = active ? '⏳ 时光机回放态' : '⚡ 实盘训练态';
      }
      this._setBadge('replay', active ? 'LIVE' : '');
    },

    async _switchTab(tabId, opts = {}) {
      const target = normalizeTab(tabId);
      if (this._unmounted || !this._root || !target) return;
      this._tab = target;
      this._root.querySelectorAll('[data-sim-tab]').forEach((b) => b.classList.toggle('on', b.getAttribute('data-sim-tab') === target));
      this._root.querySelectorAll('[data-sim-pane]').forEach((p) => p.classList.toggle('on', p.getAttribute('data-sim-pane') === target));
      if (this._dojoKline) this._dojoKline.setActive(target === 'dojo_kline');
      if (this._dojoIntraday) this._dojoIntraday.setActive(target === 'dojo_intraday');
      if (opts.force || !this._loaded[target]) {
        this._loaded[target] = true;
        await this._reloadCurrentTab();
      }
    },

    async _reloadCurrentTab() {
      if (this._unmounted) return;
      if (this._tab === 'dojo_kline' && this._dojoKline) await this._dojoKline.load();
      else if (this._tab === 'dojo_intraday' && this._dojoIntraday) await this._dojoIntraday.load();
      else if (this._tab === 'replay' && this._replay) await this._replay.load();
      else if (this._tab === 'analytics' && this._analytics) await this._analytics.load();
    },
  }],
};
