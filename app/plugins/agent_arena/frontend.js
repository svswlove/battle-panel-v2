// app/plugins/agent_arena/frontend.js · AI 伙伴管理台主入口（单宠陪伴养成 + 多宠同台观赛，支持一键纯看盘静默）
import { ensureArenaCss } from './frontend/css.js?v=0.9.2';
import { readGhostPref, writeGhostPref, renderGhostView } from './frontend/ghost_pill.js?v=0.9.2';
import { renderTopbar, renderPetSoulCard, renderModal } from './frontend/pet_view.js?v=0.9.2';
import { renderSniperCard } from './frontend/funnel.js?v=0.9.2';
import { renderHomeworkCard, patchHomeworkTailDom } from './frontend/homework.js?v=0.9.2';
import { renderCampaignTabs, renderActiveCampaignBanner, renderCampaignWorkspace } from './frontend/campaign_view.js?v=0.9.2';
import { spawnFloatPop, commitStampBatch, enqueueStampClick } from './frontend/stamps.js?v=0.9.2';
import { bindPerfChartTheme, drawPerfChart, formatHoverSummary, hitTestChartX } from './frontend/perf_chart.js?v=0.9.2';
import { renderPerformanceWorkspace } from './frontend/performance_view.js?v=0.9.2';
import { drawDerbyChart, formatDerbyHoverSummary, hitTestDerbyX } from './frontend/derby_chart.js?v=0.9.2';
import { renderDerbyWorkspace } from './frontend/derby_view.js?v=0.9.2';
import { emitArenaToast as emitToast, openArenaKline as openKline, copyArenaText as copyText, openCampaignLaunchModal, submitCampaignLaunchForm, archiveAgentCampaign, stopHandshakePoller } from './frontend/spectate_handshake.js?v=0.9.2';
import { getSpectateOverlay } from './frontend/spectate_overlay.js?v=0.9.2';
import { handleModalSkinPickClick } from './frontend/pixel_avatar.js?v=0.9.2';
import { bootCompanionOverlay } from './frontend/companion_overlay.js?v=0.9.2';
import { renderPendingInvitesBar, stopInvitePoller, handleInviteAction, submitRecruitInviteForm, startRotateTokenHandshake } from './frontend/invite_handshake.js?v=0.9.2';
import { drawReplayCharts, stopReplayTimer, seekReplayCursor, handleReplayCanvasHover, handleReplayCanvasClick, handleReplayAction } from './frontend/campaign_replay_player.js?v=0.9.2';

const VALID_TABS = new Set(['live', 'campaign', 'perf', 'derby']);

export default {
  cards: [{
    id: 'agent_arena.main',
    title: 'AI 伙伴管理台',
    slot: 'main',
    order: 88,
    refreshEvery: 15000,

    async mount(host, ctx) {
      ensureArenaCss();
      this._host = host;
      this._ctx = ctx;
      this._unmounted = false;
      this._activeId = '';
      this._state = null;
      this._homework = null;
      this._campaigns = null;
      this._perf = null;
      this._evolution = null;
      this._derby = null;
      const reqTab = String(ctx?.card?.args?.tab || '');
      this._tab = VALID_TABS.has(reqTab) ? reqTab : 'live';
      this._derbyScope = 'campaign'; this._derbyWindow = ''; this._cfFilter = 'all';
      this._benchMode = 'both'; this._discFilter = 'all'; this._hoverIdx = -1;
      this._chartModel = null; this._derbyChartModel = null; this._modal = null;
      this._ghost = readGhostPref(); this._showCoachLog = false; this._folds = new Set();
      this._fishDelta = 0; this._woodfishDelta = 0;
      this._stampBatches = new Map(); this._popTimers = new Set();
      this._checkinTimer = null; this._polling = false;
      this._hsTimer = null; this._hsEnterTimer = null; this._hsBusy = false;
      this._invTimer = null; this._invBusy = false; this._campReplay = null;
      this._onSpectateSync = () => { if (!this._unmounted && !this._modal) this._render(); };
      this._spectate = getSpectateOverlay(this._onSpectateSync);
      this._companion = bootCompanionOverlay();
      this._onExpandArena = () => { if (!this._unmounted && this._ghost) { this._ghost = false; writeGhostPref(false); this._render(); } };
      document.addEventListener('aa:expand-arena', this._onExpandArena);

      host.innerHTML = '<div class="aa-root"><div class="aa-view"></div><div class="aa-pop-layer" aria-hidden="true"></div></div>';
      this._root = host.firstChild;
      this._view = this._root.querySelector('.aa-view');
      this._popLayer = this._root.querySelector('.aa-pop-layer');

      this._onClick = (ev) => this._handleClick(ev);
      this._onChange = (ev) => this._handleChange(ev);
      this._onInput = (ev) => this._handleInput(ev);
      this._onSubmit = (ev) => this._handleSubmit(ev);
      this._onMouseMove = (ev) => this._handleMouseMove(ev);
      this._onMouseLeave = (ev) => this._handleMouseLeave(ev);
      this._onKeyDown = (ev) => {
        if (ev.key === 'Escape' && this._modal) {
          stopHandshakePoller(this);
          stopInvitePoller(this);
          this._modal = null;
          this._render();
        }
      };
      this._root.addEventListener('click', this._onClick);
      this._root.addEventListener('change', this._onChange);
      this._root.addEventListener('input', this._onInput);
      this._root.addEventListener('submit', this._onSubmit);
      this._root.addEventListener('mousemove', this._onMouseMove);
      this._root.addEventListener('mouseleave', this._onMouseLeave, true);
      document.addEventListener('keydown', this._onKeyDown);
      this._unsubTheme = bindPerfChartTheme(() => {
        if (this._unmounted || this._ghost) return;
        if (this._tab === 'perf') this._drawPerfChart();
        if (this._tab === 'derby') this._drawDerbyChart();
        if (this._tab === 'campaign' && this._campReplay) drawReplayCharts(this);
      });

      await this._loadAll();
    },

    async unmount() {
      this._unmounted = true;
      this._stopCheckinPoll();
      stopHandshakePoller(this);
      stopInvitePoller(this);
      stopReplayTimer(this);
      if (this._spectate?._subs && this._onSpectateSync) this._spectate._subs.delete(this._onSpectateSync);
      this._flushStampBatches(true);
      if (this._unsubTheme) { this._unsubTheme(); this._unsubTheme = null; }
      for (const tid of this._popTimers) clearTimeout(tid);
      this._popTimers.clear();
      if (this._root) {
        this._root.removeEventListener('click', this._onClick);
        this._root.removeEventListener('change', this._onChange);
        this._root.removeEventListener('input', this._onInput);
        this._root.removeEventListener('submit', this._onSubmit);
        this._root.removeEventListener('mousemove', this._onMouseMove);
        this._root.removeEventListener('mouseleave', this._onMouseLeave, true);
        this._root.remove();
      }
      if (this._onKeyDown) document.removeEventListener('keydown', this._onKeyDown);
      if (this._onExpandArena) document.removeEventListener('aa:expand-arena', this._onExpandArena);
      this._root = this._view = this._popLayer = this._chartModel = this._derbyChartModel = this._campReplay = this._host = null;
    },

    async refresh() {
      if (!this._unmounted && !this._modal && this._stampBatches.size === 0 && document.documentElement?.getAttribute?.('data-aa-disabled') !== '1') await this._loadAll(true);
    },

    async _runSilent(fn) {
      if (typeof window !== 'undefined' && typeof window.__v2ShellRunSilent === 'function') {
        return await window.__v2ShellRunSilent(fn);
      }
      return await fn();
    },

    _stopCheckinPoll() {
      if (this._checkinTimer) {
        clearInterval(this._checkinTimer);
        this._checkinTimer = null;
      }
    },

    _syncCheckinPoll() {
      const pending = this._state?.seat?.status === 'PENDING_CHECKIN';
      if (!pending) {
        this._stopCheckinPoll();
        return;
      }
      if (this._checkinTimer) return;
      this._checkinTimer = setInterval(async () => {
        if (this._unmounted || this._polling || document.visibilityState !== 'visible') return;
        this._polling = true;
        try {
          const prevStatus = this._state?.seat?.status;
          await this._loadAll(true);
          if (prevStatus === 'PENDING_CHECKIN' && this._state?.seat?.status === 'ONLINE') {
            emitToast(`🟢 ${this._state.seat.name} 已报到上线就位！`);
            this._stopCheckinPoll();
          }
        } finally {
          this._polling = false;
        }
      }, 3000);
    },

    async _loadDerby(silent = false) {
      const qs = `scope=${encodeURIComponent(this._derbyScope)}&window_key=${encodeURIComponent(this._derbyWindow)}`;
      const fn = () => this._ctx.api.get(`/derby?${qs}`).catch(() => null);
      this._derby = silent ? await this._runSilent(fn) : await fn();
      if (this._derby?.selected_window !== undefined) this._derbyWindow = this._derby.selected_window || '';
    },

    async _loadAll(silent = false) {
      if (this._unmounted) return;
      try {
        const fetchBoth = async () => {
          const q = this._activeId ? `?agent_id=${encodeURIComponent(this._activeId)}` : '';
          const st = await this._ctx.api.get(`/state${q}`);
          if (this._unmounted) return null;
          const aid = st?.active_agent_id || '';
          const dQs = `scope=${encodeURIComponent(this._derbyScope)}&window_key=${encodeURIComponent(this._derbyWindow)}`;
          const [hw, camps, perf, evo, derby] = await Promise.all([
            aid ? this._ctx.api.get(`/seats/${encodeURIComponent(aid)}/homework`) : null,
            aid ? this._ctx.api.get(`/seats/${encodeURIComponent(aid)}/campaigns`).catch(() => null) : null,
            aid ? this._ctx.api.get(`/seats/${encodeURIComponent(aid)}/performance`).catch(() => null) : null,
            aid ? this._ctx.api.get(`/seats/${encodeURIComponent(aid)}/evolution`).catch(() => null) : null,
            this._tab === 'derby' ? this._ctx.api.get(`/derby?${dQs}`).catch(() => null) : Promise.resolve(this._derby),
          ]);
          return { st, aid, hw, camps, perf, evo, derby };
        };
        const res = silent ? await this._runSilent(fetchBoth) : await fetchBoth();
        if (!res || this._unmounted) return;
        this._state = res.st; this._activeId = res.aid; this._homework = res.hw; this._campaigns = res.camps; this._perf = res.perf; this._evolution = res.evo;
        if (res.derby) { this._derby = res.derby; if (res.derby.selected_window !== undefined) this._derbyWindow = res.derby.selected_window || ''; }
        this._companion?.syncArenaPageState?.(this._state);
        this._syncCheckinPoll();
        this._render();
      } catch (err) {
        if (!silent) emitToast(`加载伙伴管理台失败：${err?.message || err}`);
      }
    },

    _render() {
      if (!this._view || this._unmounted) return;
      const stage = this._root?.closest?.('#stage');
      const prevTop = stage ? stage.scrollTop : 0;
      if (this._ghost) {
        this._view.innerHTML = renderGhostView(this._state);
        if (stage) stage.scrollTop = prevTop;
        return;
      }
      const modalHtml = `<div class="aa-modal-scrim"${this._modal ? '' : ' hidden'}>${renderModal(this._modal, this._state)}</div>`;
      const spUid = this._spectate?.getState?.()?.replayUid || '';
      let bodyHtml = '';
      if (this._tab === 'campaign') {
        bodyHtml = renderCampaignWorkspace(this._state, this._campaigns, spUid, this._campReplay);
      } else if (this._tab === 'perf') {
        bodyHtml = renderPerformanceWorkspace(this._state, this._perf, { benchMode: this._benchMode, discFilter: this._discFilter, hoverIdx: this._hoverIdx, evolution: this._evolution });
      } else if (this._tab === 'derby') {
        bodyHtml = renderDerbyWorkspace(this._state, this._derby, { derbyScope: this._derbyScope, benchMode: this._benchMode, cfFilter: this._cfFilter, hoverIdx: this._hoverIdx, spectateUid: spUid });
      } else {
        bodyHtml = `
          ${renderActiveCampaignBanner(this._state, spUid)}
          <div class="aa-grid">
            <div class="aa-col">
              ${renderPetSoulCard(this._state)}
              ${renderSniperCard(this._state)}
            </div>
            <div class="aa-col">
              ${renderHomeworkCard(this._state, this._homework, {
                showCoachLog: this._showCoachLog, folds: this._folds,
                fishDelta: this._fishDelta,
                woodfishDelta: this._woodfishDelta,
              })}
            </div>
          </div>
        `;
      }
      this._view.innerHTML = `
        ${renderTopbar(this._state)}
        ${renderPendingInvitesBar(this._state)}
        ${renderCampaignTabs(this._state, this._tab)}
        ${bodyHtml}
        ${modalHtml}
      `;
      if (this._tab === 'perf') this._drawPerfChart();
      if (this._tab === 'derby') this._drawDerbyChart();
      if (this._tab === 'campaign' && this._campReplay) drawReplayCharts(this);
      if (stage) stage.scrollTop = prevTop;
    },

    _patchHandshakeDom() {
      if (!this._view || this._unmounted || this._modal?.kind !== 'spectate-handshake') return;
      const scrim = this._view.querySelector('.aa-modal-scrim');
      if (scrim) scrim.innerHTML = renderModal(this._modal, this._state);
    },

    _patchInviteDom() {
      if (!this._view || this._unmounted || this._modal?.kind !== 'invite-handshake') return;
      const scrim = this._view.querySelector('.aa-modal-scrim');
      if (scrim) scrim.innerHTML = renderModal(this._modal, this._state);
    },

    async _launchSpectateFromPoll(poll, autoJumpCard = 'intraday.main') {
      if (!poll?.sim_session || !this._spectate) return;
      await this._spectate.start({
        agentId: poll.agent_id || this._activeId,
        agentName: poll.agent_name || this._state?.seat?.name || this._activeId,
        themeColor: poll.theme_color || this._state?.seat?.theme_color || '',
        avatar: poll.avatar || this._state?.seat?.avatar || null,
        replayUid: poll.watched_replay_uid || poll.sim_session.session_id,
        simSession: poll.sim_session,
        cursorSeq: typeof poll.cursor_seq === 'number' ? poll.cursor_seq : 0,
        blindMode: Boolean(poll.blind_mode),
        control: poll.control,
        lifeline: poll.lifeline,
        agentStatus: poll.agent_status,
        feedItems: poll.feed_items,
        bubbleItems: poll.bubble_items,
        peerReplays: poll.peer_active_replays,
        autoJumpCard,
      });
    },

    _drawPerfChart() {
      const canvas = this._view?.querySelector?.('[data-aa-perf-chart]');
      if (canvas) this._chartModel = drawPerfChart(canvas, this._perf?.curve, { benchMode: this._benchMode, hoverIdx: this._hoverIdx });
    },

    _drawDerbyChart() {
      const canvas = this._view?.querySelector?.('[data-aa-derby-chart]');
      if (canvas) this._derbyChartModel = drawDerbyChart(canvas, this._derby?.track, { benchMode: this._benchMode, hoverIdx: this._hoverIdx });
    },

    _updateHoverBar() {
      if (this._tab === 'derby') {
        const el = this._view?.querySelector?.('[data-aa-derby-hover]');
        if (el) el.textContent = formatDerbyHoverSummary(this._derby?.track, this._hoverIdx);
        return;
      }
      const el = this._view?.querySelector?.('[data-aa-chart-hover]');
      if (!el) return;
      const pts = this._perf?.curve?.points || [];
      const pt = (this._hoverIdx >= 0 && this._hoverIdx < pts.length) ? pts[this._hoverIdx] : pts[pts.length - 1];
      el.textContent = formatHoverSummary(pt);
    },

    _handleInput(ev) {
      const sl = ev.target?.closest?.('[data-aa-rep-slider]');
      if (sl && this._campReplay) seekReplayCursor(this, Number(sl.value || 0), { scrollRow: false, syncStock: true });
    },

    _handleMouseMove(ev) {
      if (this._tab === 'campaign' && handleReplayCanvasHover(this, ev)) return;
      const dCanvas = ev.target?.closest?.('[data-aa-derby-chart]');
      if (dCanvas && this._derbyChartModel) {
        const idx = hitTestDerbyX(this._derbyChartModel, ev.clientX - dCanvas.getBoundingClientRect().left);
        if (idx !== this._hoverIdx) { this._hoverIdx = idx; this._drawDerbyChart(); this._updateHoverBar(); }
        return;
      }
      const canvas = ev.target?.closest?.('[data-aa-perf-chart]');
      if (!canvas || !this._chartModel) return;
      const idx = hitTestChartX(this._chartModel, ev.clientX - canvas.getBoundingClientRect().left);
      if (idx !== this._hoverIdx) { this._hoverIdx = idx; this._drawPerfChart(); this._updateHoverBar(); }
    },

    _handleMouseLeave(ev) {
      const isPerf = ev.target?.matches?.('[data-aa-perf-chart]');
      const isDerby = ev.target?.matches?.('[data-aa-derby-chart]');
      if ((!isPerf && !isDerby) || this._hoverIdx === -1) return;
      this._hoverIdx = -1;
      if (isDerby) this._drawDerbyChart(); else this._drawPerfChart();
      this._updateHoverBar();
    },

    _patchHomeworkTail() { patchHomeworkTailDom(this._view, this._homework, this._state, this._showCoachLog, this._fishDelta, this._woodfishDelta); },
    _spawnFloatPop(ev, btn, action) { spawnFloatPop(this._popLayer || this._root, ev, btn, action, this._popTimers, () => this._unmounted); },
    _bumpCounterDom(action) {
      if (action === 'gem') this._fishDelta += 1; else this._woodfishDelta += 1;
      const el = this._view?.querySelector?.(action === 'gem' ? '[data-aa-fish-total]' : '[data-aa-woodfish-total]');
      if (el) el.textContent = String(Number(el.textContent || 0) + 1);
    },

    _flushStampBatches(fireAndForget = false) {
      for (const [key, entry] of Array.from(this._stampBatches.entries())) {
        if (entry.timer) clearTimeout(entry.timer);
        this._stampBatches.delete(key);
        this._commitStampBatch(entry, fireAndForget);
      }
    },

    async _commitStampBatch(entry, fireAndForget = false) {
      await commitStampBatch(this, entry, emitToast, fireAndForget);
    },

    async _handleChange(ev) {
      const deskCb = ev.target?.closest?.('[data-aa-desk-toggle]');
      try {
        if (deskCb) {
          const aid = deskCb.getAttribute('data-aa-desk-toggle') || '', on = Boolean(deskCb.checked);
          const sName = (this._state?.seats || []).find((s) => s.agent_id === aid)?.name || aid;
          await this._ctx.api.post(`/seats/${encodeURIComponent(aid)}/desktop`, { enabled: on });
          await this._loadAll(true);
          emitToast(on ? `🐾 已在桌面常驻显示「${sName}」` : `🔇 已取消「${sName}」桌面常驻`);
          return;
        }
        const repCodeSel = ev.target?.closest?.('[data-aa-rep-code-filter]');
        if (repCodeSel && this._campReplay) { this._campReplay.filterCode = String(repCodeSel.value || 'all'); this._render(); return; }
        const winSel = ev.target?.closest?.('[data-aa-derby-win]');
        if (winSel) { this._derbyWindow = String(winSel.value || ''); await this._loadDerby(); this._render(); return; }
        const tcRadio = ev.target?.closest?.('[data-aa-profile-form] input[name="theme_color"]');
        if (tcRadio && this._modal?.kind === 'profile') {
          const form = tcRadio.closest('form');
          const rowsTxt = String(form?.querySelector('[name="avatar_rows"]')?.value || '').trim();
          this._modal.draftColor = tcRadio.value;
          if (rowsTxt) this._modal.draftRows = rowsTxt.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
          this._render();
        }
      } catch (err) {
        if (deskCb) deskCb.checked = !deskCb.checked;
        emitToast(`操作失败：${err?.message || err}`);
      }
    },

    async _handleClick(ev) {
      this._root?.querySelectorAll?.('details.aa-more[open]').forEach((d) => { if (!d.contains(ev.target) || ev.target?.closest?.('[data-aa-act]')) d.removeAttribute('open'); });
      const kBtn = ev.target?.closest?.('[data-aa-kline]');
      if (kBtn) { ev.preventDefault(); openKline(kBtn.getAttribute('data-aa-kline'), kBtn.getAttribute('data-aa-kname') || ''); return; }
      const copyBatch = ev.target?.closest?.('[data-aa-copy-batch]');
      if (copyBatch) {
        const hit = this._modal?.results?.[Number(copyBatch.getAttribute('data-aa-copy-batch') || 0)];
        const ok = await copyText(hit?.exam_prompt || '');
        emitToast(ok ? `📋 已复制「${hit?.name || ''}」的同题开考指令` : '复制失败，请手动全选文本框');
        return;
      }
      const stampBtn = ev.target?.closest?.('[data-aa-stamp]');
      if (stampBtn && this._activeId) { enqueueStampClick(this, ev, stampBtn, emitToast); return; }
      if (await handleModalSkinPickClick(this, ev, emitToast)) return;
      const pickAv = ev.target?.closest?.('[data-aa-pick-avatar]');
      if (pickAv && this._modal?.kind === 'profile') {
        const pid = pickAv.getAttribute('data-aa-pick-avatar') || '';
        const hit = (this._state?.avatar_presets || []).find((p) => p.id === pid);
        if (hit) { this._modal.draftPreset = hit.id; this._modal.draftRows = hit.rows.slice(); this._render(); }
        return;
      }
      const checkPetsBtn = ev.target?.closest?.('[data-aa-check-pets]');
      if (checkPetsBtn) {
        const mode = checkPetsBtn.getAttribute('data-aa-check-pets'), form = checkPetsBtn.closest('form');
        const seatsById = new Map((this._state?.seats || []).map((s) => [s.agent_id, s]));
        form?.querySelectorAll?.('input[name="agent_ids"]').forEach((cb) => {
          cb.checked = mode === 'online' ? (seatsById.get(cb.value)?.status !== 'PAUSED') : (cb.value === this._activeId);
        });
        return;
      }
      const pickPreset = ev.target?.closest?.('[data-aa-pick-preset]');
      if (pickPreset) {
        const form = pickPreset.closest('form');
        if (form) {
          const setVal = (n, v) => { const el = form.querySelector(`[name="${n}"]`); if (el) el.value = v; };
          setVal('preset_id', pickPreset.getAttribute('data-aa-pick-preset') || '');
          setVal('start_date', pickPreset.getAttribute('data-aa-pdate') || '');
          setVal('campaign_days', pickPreset.getAttribute('data-aa-pdays') || '5');
          setVal('title', pickPreset.getAttribute('data-aa-ptitle') || '');
          emitToast(`✓ 已选中预设：${pickPreset.getAttribute('data-aa-ptitle') || ''}`);
        }
        return;
      }
      if (this._tab === 'campaign' && handleReplayCanvasClick(this, ev)) return;
      const actBtn = ev.target?.closest?.('[data-aa-act]');
      if (!actBtn) return;
      const act = actBtn.getAttribute('data-aa-act');
      if (await handleInviteAction(this, act, actBtn)) return;
      if (await handleReplayAction(this, act, actBtn)) return;
      if (act === 'switch-tab') {
        const nextTab = String(actBtn.getAttribute('data-aa-tab') || 'live');
        if (nextTab !== 'campaign' && this._campReplay) stopReplayTimer(this);
        this._tab = VALID_TABS.has(nextTab) ? nextTab : 'live';
        this._hoverIdx = -1;
        if (this._tab === 'derby' && !this._derby) await this._loadDerby();
        this._render();
        return;
      }
      if (act === 'set-cf-filter') { this._cfFilter = actBtn.getAttribute('data-aa-cf') || 'all'; this._render(); return; }
      if (act === 'select-seat') {
        const aid = actBtn.getAttribute('data-aa-agent') || '', keepTab = actBtn.getAttribute('data-aa-keep-tab') === '1';
        if (aid && (!keepTab || aid !== this._activeId)) { this._activeId = aid; if (!keepTab) this._tab = 'live'; await this._loadAll(); }
        return;
      }
      if (act === 'spectate-seat') {
        const aid = actBtn.getAttribute('data-aa-agent') || this._activeId, ruid = actBtn.getAttribute('data-aa-replay-uid') || '';
        if (!aid || !ruid) return;
        stopHandshakePoller(this);
        this._modal = null;
        this._render();
        const poll = await this._ctx.api.get(`/seats/${encodeURIComponent(aid)}/spectate/poll?since_seq=-1&replay_uid=${encodeURIComponent(ruid)}&heartbeat=1`);
        await this._launchSpectateFromPoll(poll, 'intraday.main');
        return;
      }
      if (act === 'finish-multi-to-derby') {
        stopHandshakePoller(this);
        this._modal = null;
        this._tab = 'derby';
        this._derbyScope = 'campaign';
        await this._loadDerby(true);
        this._render();
        return;
      }
      if (act === 'set-bench') { const b = actBtn.getAttribute('data-aa-bench') || 'both'; this._benchMode = b === 'sh' || b === 'alla' ? b : 'both'; this._render(); return; }
      if (act === 'set-disc-filter') { this._discFilter = actBtn.getAttribute('data-aa-filter') || 'all'; this._render(); return; }
      if (act === 'open-campaign-launch') { await openCampaignLaunchModal(this, { checkAll: actBtn.getAttribute('data-aa-check-all') === '1' }); return; }
      if (act === 'enter-spectate' && this._activeId) {
        const ruid = actBtn.getAttribute('data-aa-replay-uid') || this._state?.active_replay?.replay_uid || '';
        if (!ruid) return;
        const poll = await this._ctx.api.get(`/seats/${encodeURIComponent(this._activeId)}/spectate/poll?since_seq=-1&replay_uid=${encodeURIComponent(ruid)}&heartbeat=1`);
        await this._launchSpectateFromPoll(poll, 'intraday.main');
        return;
      }
      if (act === 'enter-handshake-now') {
        const poll = this._modal?.connectedPoll;
        stopHandshakePoller(this);
        this._modal = null;
        this._render();
        if (poll) await this._launchSpectateFromPoll(poll, 'intraday.main');
        return;
      }
      if (act === 'cancel-handshake') {
        const mItems = Array.isArray(this._modal?.items) ? this._modal.items : [];
        stopHandshakePoller(this);
        const idsToClear = mItems.length ? mItems.map((x) => x.agent_id) : (this._activeId ? [this._activeId] : []);
        for (const id of idsToClear) {
          void this._ctx.api.post(`/seats/${encodeURIComponent(id)}/spectate/control`, { spectate_active: false, paused: false, clear_ticket: true }).catch(() => null);
        }
        this._modal = null;
        this._render();
        return;
      }
      if (act === 'archive-campaign' && this._activeId) {
        try {
          await archiveAgentCampaign(this, actBtn.getAttribute('data-aa-replay-uid') || '', this._spectate);
        } catch (err) {
          emitToast(`归档战役失败：${err?.message || err}`);
        }
        return;
      }
      if (act === 'toggle-fold') { const k = actBtn.getAttribute('data-aa-fold') || '', on = !this._folds.has(k); if (on) this._folds.add(k); else this._folds.delete(k); actBtn.closest('[data-aa-fold-box]')?.classList.toggle('is-open', on); actBtn.setAttribute('aria-expanded', String(on)); return; }
      if (act === 'toggle-coach-log') {
        this._showCoachLog = !this._showCoachLog;
        this._patchHomeworkTail();
        return;
      }
      if (act === 'refresh') { await this._loadAll(); emitToast('✓ 伙伴管理台状态已刷新'); }
      else if (act === 'disable-arena') {
        if (this._companion?.setArenaEnabled) await this._companion.setArenaEnabled(false);
        else document.dispatchEvent(new CustomEvent('aa:set-enabled', { detail: { enabled: false } }));
      }
      else if (act === 'toggle-ghost') { this._ghost = !this._ghost; writeGhostPref(this._ghost); if (this._ghost) this._companion?.setSleepingEar?.(false); this._render(); emitToast(this._ghost ? '🐾 已收起管理台，小玩偶全站悬浮陪伴中' : '🐾 已展开 AI 伙伴管理台'); }
      else if (act === 'wake-companion') { this._companion?.setSleepingEar?.(false); emitToast('🐾 悬浮陪伴小玩偶已唤醒展开'); }
      else if (act === 'open-recruit') { this._modal = { kind: 'recruit', draftSkin: '' }; this._render(); }
      else if (act === 'open-profile' && this._state?.seat) { this._modal = { kind: 'profile', draftColor: this._state.seat.theme_color, draftSkin: this._state.seat.chibi_skin || '', draftPreset: this._state.seat.avatar?.preset || '', draftRows: (this._state.seat.avatar?.rows || []).slice() }; this._render(); }
      else if (act === 'close-modal') { stopHandshakePoller(this); stopInvitePoller(this); this._modal = null; this._render(); }
      else if (act === 'copy-modal-text') {
        const ok = await copyText(this._modal?.text || '');
        if (ok && this._modal?.kind === 'invite-handshake') { this._modal.copied = true; this._patchInviteDom(); }
        emitToast(ok ? '📋 已复制到剪贴板，快去粘贴给你的外部 Agent！' : '复制失败，请手动全选文本框');
      } else if (act === 'copy-resume' && this._activeId) {
        const res = await this._ctx.api.get(`/seats/${encodeURIComponent(this._activeId)}/resume_prompt`);
        const prompt = res?.resume_prompt || '';
        const ok = await copyText(prompt);
        this._modal = { kind: 'prompt', title: '🔄 换新会话接续（自动切换后台看盘会话）', text: prompt, hint: '当原看盘会话快满时，既可在原会话内直接压缩，也可新开一个干净会话粘贴下方指令——执行后后台哨兵会自动换绑到这个新会话继续陪你看盘，绝不乱建新会话。' };
        this._render();
        if (ok) emitToast('🔄 会话接续指令已复制到剪贴板');
      } else if (act === 'rotate-token' && this._activeId) {
        await startRotateTokenHandshake(this);
      } else if (act === 'toggle-pause-seat') {
        const aid = actBtn.getAttribute('data-aa-agent') || this._activeId;
        if (!aid) return;
        const wantPause = actBtn.getAttribute('data-aa-paused') !== '0';
        const res = await this._ctx.api.post(`/seats/${encodeURIComponent(aid)}/pause`, { paused: wantPause });
        if (this._modal?.kind === 'delete-seat') this._modal = null;
        if (res?.rotated && res?.invite_prompt) {
          this._modal = { kind: 'prompt', title: '🔑 已恢复席位并签发新 Skill 装机凭证', text: res.invite_prompt, hint: '该席位此前曾彻底作废过密钥，已自动为你签发新凭证，让 Agent 执行第一步装机命令即可恢复。' };
        }
        if (this._tab === 'derby') await this._loadDerby(true);
        await this._loadAll(true);
        emitToast(wantPause ? `⏸ 已暂停「${res?.seat?.name || aid}」休战（零 Token 消耗，原凭证与持仓完整保留）` : `🟢 已恢复「${res?.seat?.name || aid}」参战！`);
      } else if (act === 'open-delete-seat') {
        const aid = actBtn.getAttribute('data-aa-agent') || this._activeId;
        const hit = (this._state?.seats || []).find((s) => s.agent_id === aid) || this._state?.seat;
        if (!hit) return;
        this._modal = { kind: 'delete-seat', agentId: hit.agent_id, seatName: hit.name };
        this._render();
      } else if (act === 'revoke-token' && this._activeId) {
        await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/token`, { rotate: false });
        emitToast('⏸ 已作废该席位接入密钥');
        await this._loadAll(true);
      }
    },

    async _handleSubmit(ev) {
      const form = ev.target;
      if (!form || form.tagName !== 'FORM') return;
      ev.preventDefault();
      const fd = new FormData(form);
      try {
        if (form.matches('[data-aa-recruit-form]')) {
          await submitRecruitInviteForm(this, fd);
        } else if (form.matches('[data-aa-delete-seat-form]')) {
          const aid = String(fd.get('agent_id') || this._activeId).trim();
          if (!aid) return;
          const archive_ledger = fd.get('archive_ledger') !== null;
          if (this._spectate?.getState?.()?.active && this._spectate?.getState?.()?.agentId === aid) {
            await this._spectate.stop({ notifyBackend: false }).catch(() => null);
          }
          const res = await this._ctx.api.post(`/seats/${encodeURIComponent(aid)}/delete`, { archive_ledger });
          this._modal = null;
          if (this._activeId === aid) this._activeId = res?.next_active_agent_id || '';
          this._derby = null;
          await this._loadAll(true);
          emitToast(`🗑️ 已删除席位「${res?.deleted_name || aid}」`);
        } else if (form.matches('[data-aa-profile-form]') && this._activeId) {
          const name = String(fd.get('name') || '').trim();
          const theme_color = String(fd.get('theme_color') || '').trim();
          const chibi_skin = String(fd.get('chibi_skin') || '').trim();
          const rows = String(fd.get('avatar_rows') || '').split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
          await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/profile`, { name, theme_color, chibi_skin, avatar: { rows } });
          if (chibi_skin) this._companion?.setCharacterSkin?.(chibi_skin);
          this._modal = null;
          await this._loadAll(true);
          emitToast('🎨 战袍主题色与 16×16 像素头像已更新（K 线同图买卖点同步生效）');
        } else if (form.matches('[data-aa-feed-form]') && this._activeId) {
          const text = String(fd.get('text') || '').trim();
          if (!text) return;
          await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/coach`, { action: 'note', text });
          emitToast('📮 已投喂给宠物，下次唤醒自动吸收');
          await this._loadAll(true);
        } else if (form.matches('[data-aa-campaign-form]')) {
          await submitCampaignLaunchForm(this, fd, (poll) => this._launchSpectateFromPoll(poll, 'intraday.main'));
        }
      } catch (err) {
        emitToast(`操作失败：${err?.message || err}`);
      }
    },
  }],
};
