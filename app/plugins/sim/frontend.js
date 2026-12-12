// 模拟道场 · 主卡片 sim.main 入口（盘中模拟盘 / K线训练道场 / 整面板时光机 / 归因&错题本）
import { SIM_CSS } from './frontend/css.js';
import {
  WORKSPACE_TABS, emitToast, esc, fmtDate, isTypingTarget,
} from './frontend/helpers.js';
import { createOrderModal } from './frontend/order_modal.js';
import { createLiveView } from './frontend/live_view.js';
import { createDojoView } from './frontend/dojo_view.js';
import { createReplayView } from './frontend/replay_view.js';
import { createAnalyticsView } from './frontend/analytics_view.js';

const STYLE_ID = 'sim-dojo-css';

function ensureCss() {
  if (typeof document === 'undefined' || document.getElementById(STYLE_ID)) return;
  const st = document.createElement('style');
  st.id = STYLE_ID;
  st.textContent = SIM_CSS;
  document.head.appendChild(st);
}

function getSimShell() {
  return (typeof window !== 'undefined' && window.__v2SimShell) ? window.__v2SimShell : null;
}

export default {
  cards: [{
    id: 'sim.main',
    title: '模拟道场',
    slot: 'main',
    order: 42,

    async mount(host, ctx) {
      ensureCss();
      this._host = host;
      this._ctx = ctx;
      this._tab = 'live';
      this._badges = { live: '', dojo: '', replay: '', analytics: '' };
      this._loaded = { live: false, dojo: false, replay: false, analytics: false };

      const shell = getSimShell();
      const inReplay = Boolean(shell && typeof shell.isReplay === 'function' && shell.isReplay());
      const reqTab = ctx && ctx.card && ctx.card.args && ctx.card.args.tab;
      if (reqTab && WORKSPACE_TABS.some((t) => t.id === reqTab)) this._tab = reqTab;
      else if (inReplay) this._tab = 'replay';

      host.innerHTML = '<div class="sim-root">'
        + '<header class="sim-hero">'
        + '  <div class="sim-hero-l">'
        + '    <div class="sim-hero-row">'
        + '      <h2 class="sim-hero-title">模拟道场 · War Room Dojo</h2>'
        + '      <span class="sim-pill accent">A股写实撮合 · 纪律审计 · 防剧透时光机</span>'
        + '    </div>'
        + '    <div class="sim-hero-sub">盘中实时模拟盘 · 2年分钟库双盲 K 线道场 · 全站联动时光机战役 · MAE/MFE 归因与错题闭环</div>'
        + '  </div>'
        + '  <div class="sim-hero-r">'
        + '    <span class="sim-pill" data-sim-status>实盘待命</span>'
        + '    <button type="button" class="sim-btn mini" data-top-act="refresh">↻ 刷新当前页</button>'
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
        + '<nav class="sim-tabs" aria-label="模拟道场工作区切换">'
        + WORKSPACE_TABS.map((t) => '<button type="button" class="sim-tab' + (t.id === this._tab ? ' on' : '') + '" data-sim-tab="' + t.id + '">'
          + '<span>' + t.icon + '</span><span>' + esc(t.label) + '</span>'
          + '<span class="sim-tab-badge" data-tab-badge="' + t.id + '" hidden></span>'
          + '<span class="sim-tab-kbd">' + esc(t.keyHint) + '</span></button>').join('')
        + '</nav>'
        + WORKSPACE_TABS.map((t) => '<section class="sim-pane' + (t.id === this._tab ? ' on' : '') + '" data-sim-pane="' + t.id + '"></section>').join('')
        + '<div class="sim-modal-scrim" data-sim-modal hidden></div>'
        + '</div>';

      this._root = host.firstChild;
      const root = this._root;
      const paneOf = (id) => root.querySelector('[data-sim-pane="' + id + '"]');

      this._orderModal = createOrderModal({
        scrimEl: root.querySelector('[data-sim-modal]'),
        api: ctx.api,
        onExecuted: async () => {
          if (this._tab === 'live' && this._live) await this._live.refresh();
          else if (this._tab === 'replay' && this._replay) await this._replay.load();
          this._loaded.analytics = false;
        },
      });

      this._live = createLiveView({
        container: paneOf('live'),
        api: ctx.api,
        orderModal: this._orderModal,
        onStateChange: (info) => {
          if (info && info.livePositions != null) this._setBadge('live', info.livePositions > 0 ? String(info.livePositions) : '');
        },
      });

      this._dojo = createDojoView({
        container: paneOf('dojo'),
        api: ctx.api,
        onMistakeSaved: () => { this._loaded.analytics = false; },
      });

      this._replay = createReplayView({
        container: paneOf('replay'),
        api: ctx.api,
        orderModal: this._orderModal,
        onReplayChange: (sess) => {
          this._syncReplayBanner(sess);
        },
      });

      this._analytics = createAnalyticsView({
        container: paneOf('analytics'),
        api: ctx.api,
        onCountChange: (info) => {
          if (info && info.mistakeCount != null) this._setBadge('analytics', info.mistakeCount > 0 ? String(info.mistakeCount) : '');
        },
        onRetestMistake: async (mistakeId) => {
          await this._switchTab('dojo');
          await this._dojo.startMistakeRetest(mistakeId);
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
          if (uid) this._orderModal.open({ uid, universeName: '时光机战役', side: 'BUY', availCash: Number(sess.ledger_equity || 500000) });
          else emitToast('未找到活跃时光战役');
        }
      });

      this._onKeyDown = (ev) => {
        if (ev.key === 'Escape' && this._orderModal && this._orderModal.isOpen()) {
          this._orderModal.close();
          return;
        }
        if (ev.altKey && !ev.ctrlKey && !ev.metaKey && !isTypingTarget(ev)) {
          const map = { '1': 'live', '2': 'dojo', '3': 'replay', '4': 'analytics' };
          if (map[ev.key]) {
            ev.preventDefault();
            this._switchTab(map[ev.key]);
          }
        }
      };
      document.addEventListener('keydown', this._onKeyDown);

      this._syncReplayBanner(inReplay ? shell.getSession() : null);
      await this._switchTab(this._tab, { force: true });
    },

    async unmount() {
      if (this._onKeyDown) {
        document.removeEventListener('keydown', this._onKeyDown);
        this._onKeyDown = null;
      }
      if (this._orderModal) { this._orderModal.destroy(); this._orderModal = null; }
      if (this._dojo) { this._dojo.destroy(); this._dojo = null; }
      if (this._live) { this._live.destroy(); this._live = null; }
      if (this._replay) { this._replay.destroy(); this._replay = null; }
      if (this._analytics) { this._analytics.destroy(); this._analytics = null; }
      if (this._root && this._root.parentNode) this._root.parentNode.removeChild(this._root);
      this._root = null;
      this._host = null;
    },

    onSimClockChange(sess) {
      this._syncReplayBanner(sess);
      if (this._replay) this._replay.syncFromShell(sess);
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
      const cur = sess || (shell && shell.isReplay && shell.isReplay() ? shell.getSession() : null);
      const banner = this._root.querySelector('[data-replay-banner]');
      const statusPill = this._root.querySelector('[data-sim-status]');
      const active = Boolean(cur && (cur.session_id || cur.as_of_date));
      if (banner) {
        banner.hidden = !active;
        if (active) {
          const txt = this._root.querySelector('[data-replay-text]');
          if (txt) {
            txt.textContent = '⏳ 当前正处于全盘时光机战役中 · ' + fmtDate(cur.as_of_date) + ' '
              + String(cur.as_of_time || '09:30').slice(0, 5) + ' · ' + (cur.phase_label || '推演中');
          }
        }
      }
      if (statusPill) {
        statusPill.className = 'sim-pill ' + (active ? 'warn' : 'down');
        statusPill.textContent = active ? '⏳ 时光机回放态' : '⚡ 实盘模拟态';
      }
      this._setBadge('replay', active ? 'LIVE' : '');
    },

    async _switchTab(tabId, opts = {}) {
      if (!this._root) return;
      this._tab = tabId;
      this._root.querySelectorAll('[data-sim-tab]').forEach((b) => b.classList.toggle('on', b.getAttribute('data-sim-tab') === tabId));
      this._root.querySelectorAll('[data-sim-pane]').forEach((p) => p.classList.toggle('on', p.getAttribute('data-sim-pane') === tabId));
      if (this._dojo) this._dojo.setActive(tabId === 'dojo');
      if (opts.force || !this._loaded[tabId]) {
        this._loaded[tabId] = true;
        await this._reloadCurrentTab();
      }
    },

    async _reloadCurrentTab() {
      if (this._tab === 'live' && this._live) await this._live.load();
      else if (this._tab === 'dojo' && this._dojo && !this._dojo.hasActiveSession()) await this._dojo.load();
      else if (this._tab === 'replay' && this._replay) await this._replay.load();
      else if (this._tab === 'analytics' && this._analytics) await this._analytics.load();
    },
  }],
};
