// app/plugins/agent_arena/frontend.js · Agent Arena 单宠观战面板主入口（可一键拆卸）
import { ensureArenaCss } from './frontend/css.js?v=0.3.1';
import { readGhostPref, writeGhostPref, renderGhostView } from './frontend/ghost_pill.js?v=0.3.1';
import { renderTopbar, renderPetSoulCard, renderModal } from './frontend/pet_view.js?v=0.3.1';
import { renderSniperCard } from './frontend/funnel.js?v=0.3.1';
import {
  renderHomeworkCard,
  renderGemsChips,
  renderMistakesChips,
  renderCoachLogSection,
} from './frontend/homework.js?v=0.3.1';
import {
  renderCampaignTabs,
  renderActiveCampaignBanner,
  renderCampaignWorkspace,
} from './frontend/campaign_view.js?v=0.3.1';
import { spawnFloatPop, commitStampBatch } from './frontend/stamps.js?v=0.3.1';
import {
  bindPerfChartTheme,
  drawPerfChart,
  formatHoverSummary,
  hitTestChartX,
} from './frontend/perf_chart.js?v=0.3.1';
import { renderPerformanceWorkspace } from './frontend/performance_view.js?v=0.3.1';

function emitToast(text) {
  try {
    document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: String(text || '') } }));
  } catch {}
}

function openKline(code, name) {
  if (!code) return;
  try {
    document.dispatchEvent(new CustomEvent('panel:open-kline', { detail: { code, name: name || '' } }));
  } catch {}
}

async function copyText(text) {
  const raw = String(text || '');
  if (!raw) return false;
  try {
    if (navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(raw);
      return true;
    }
  } catch {}
  try {
    const ta = document.createElement('textarea');
    ta.value = raw;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

export default {
  cards: [{
    id: 'agent_arena.main',
    title: 'Agent 竞技场',
    slot: 'main',
    order: 85,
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
      this._tab = 'live';
      this._benchMode = 'both';
      this._discFilter = 'all';
      this._hoverIdx = -1;
      this._chartModel = null;
      this._modal = null;
      this._ghost = readGhostPref();
      this._showCoachLog = false;
      this._fishDelta = 0;
      this._woodfishDelta = 0;
      this._stampBatches = new Map();
      this._popTimers = new Set();
      this._checkinTimer = null;
      this._polling = false;

      host.innerHTML = '<div class="aa-root"><div class="aa-view"></div><div class="aa-pop-layer" aria-hidden="true"></div></div>';
      this._root = host.firstChild;
      this._view = this._root.querySelector('.aa-view');
      this._popLayer = this._root.querySelector('.aa-pop-layer');

      this._onClick = (ev) => this._handleClick(ev);
      this._onChange = (ev) => this._handleChange(ev);
      this._onSubmit = (ev) => this._handleSubmit(ev);
      this._onMouseMove = (ev) => this._handleMouseMove(ev);
      this._onMouseLeave = (ev) => this._handleMouseLeave(ev);
      this._onKeyDown = (ev) => {
        if (ev.key === 'Escape' && this._modal) {
          this._modal = null;
          this._render();
        }
      };
      this._root.addEventListener('click', this._onClick);
      this._root.addEventListener('change', this._onChange);
      this._root.addEventListener('submit', this._onSubmit);
      this._root.addEventListener('mousemove', this._onMouseMove);
      this._root.addEventListener('mouseleave', this._onMouseLeave, true);
      document.addEventListener('keydown', this._onKeyDown);
      this._unsubTheme = bindPerfChartTheme(() => {
        if (!this._unmounted && this._tab === 'perf' && !this._ghost) this._drawPerfChart();
      });

      await this._loadAll();
    },

    async unmount() {
      this._unmounted = true;
      this._stopCheckinPoll();
      this._flushStampBatches(true);
      if (this._unsubTheme) {
        this._unsubTheme();
        this._unsubTheme = null;
      }
      for (const tid of this._popTimers) clearTimeout(tid);
      this._popTimers.clear();
      if (this._root) {
        this._root.removeEventListener('click', this._onClick);
        this._root.removeEventListener('change', this._onChange);
        this._root.removeEventListener('submit', this._onSubmit);
        this._root.removeEventListener('mousemove', this._onMouseMove);
        this._root.removeEventListener('mouseleave', this._onMouseLeave, true);
        this._root.remove();
      }
      if (this._onKeyDown) document.removeEventListener('keydown', this._onKeyDown);
      this._root = null;
      this._view = null;
      this._popLayer = null;
      this._chartModel = null;
      this._host = null;
    },

    async refresh() {
      if (!this._unmounted && !this._modal && this._stampBatches.size === 0) await this._loadAll(true);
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

    async _loadAll(silent = false) {
      if (this._unmounted) return;
      try {
        const fetchBoth = async () => {
          const q = this._activeId ? `?agent_id=${encodeURIComponent(this._activeId)}` : '';
          const st = await this._ctx.api.get(`/state${q}`);
          if (this._unmounted) return null;
          const aid = st?.active_agent_id || '';
          const [hw, camps, perf] = aid
            ? await Promise.all([
                this._ctx.api.get(`/seats/${encodeURIComponent(aid)}/homework`),
                this._ctx.api.get(`/seats/${encodeURIComponent(aid)}/campaigns`).catch(() => null),
                this._ctx.api.get(`/seats/${encodeURIComponent(aid)}/performance`).catch(() => null),
              ])
            : [null, null, null];
          return { st, aid, hw, camps, perf };
        };
        const res = silent ? await this._runSilent(fetchBoth) : await fetchBoth();
        if (!res || this._unmounted) return;
        this._state = res.st;
        this._activeId = res.aid;
        this._homework = res.hw;
        this._campaigns = res.camps;
        this._perf = res.perf;
        this._syncCheckinPoll();
        this._render();
      } catch (err) {
        if (!silent) emitToast(`加载竞技场失败：${err?.message || err}`);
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
      const modalHtml = `<div class="aa-modal-scrim"${this._modal ? '' : ' hidden'}>${renderModal(this._modal)}</div>`;
      let bodyHtml = '';
      if (this._tab === 'campaign') {
        bodyHtml = renderCampaignWorkspace(this._state, this._campaigns);
      } else if (this._tab === 'perf') {
        bodyHtml = renderPerformanceWorkspace(this._state, this._perf, {
          benchMode: this._benchMode,
          discFilter: this._discFilter,
          hoverIdx: this._hoverIdx,
        });
      } else {
        bodyHtml = `
          ${renderActiveCampaignBanner(this._state)}
          <div class="aa-grid">
            <div class="aa-col">
              ${renderPetSoulCard(this._state)}
              ${renderSniperCard(this._state)}
            </div>
            <div class="aa-col">
              ${renderHomeworkCard(this._state, this._homework, {
                showCoachLog: this._showCoachLog,
                fishDelta: this._fishDelta,
                woodfishDelta: this._woodfishDelta,
              })}
            </div>
          </div>
        `;
      }
      this._view.innerHTML = `
        ${renderTopbar(this._state)}
        ${renderCampaignTabs(this._state, this._tab)}
        ${bodyHtml}
        ${modalHtml}
      `;
      if (this._tab === 'perf') this._drawPerfChart();
      if (stage) stage.scrollTop = prevTop;
    },

    _drawPerfChart() {
      const canvas = this._view?.querySelector?.('[data-aa-perf-chart]');
      if (!canvas) return;
      this._chartModel = drawPerfChart(canvas, this._perf?.curve, {
        benchMode: this._benchMode,
        hoverIdx: this._hoverIdx,
      });
    },

    _updateHoverBar() {
      const el = this._view?.querySelector?.('[data-aa-chart-hover]');
      if (!el) return;
      const pts = this._perf?.curve?.points || [];
      const pt = (this._hoverIdx >= 0 && this._hoverIdx < pts.length) ? pts[this._hoverIdx] : pts[pts.length - 1];
      el.textContent = formatHoverSummary(pt);
    },

    _handleMouseMove(ev) {
      const canvas = ev.target?.closest?.('[data-aa-perf-chart]');
      if (!canvas || !this._chartModel) return;
      const rect = canvas.getBoundingClientRect();
      const idx = hitTestChartX(this._chartModel, ev.clientX - rect.left);
      if (idx !== this._hoverIdx) {
        this._hoverIdx = idx;
        this._drawPerfChart();
        this._updateHoverBar();
      }
    },

    _handleMouseLeave(ev) {
      if (!ev.target?.matches?.('[data-aa-perf-chart]')) return;
      if (this._hoverIdx !== -1) {
        this._hoverIdx = -1;
        this._drawPerfChart();
        this._updateHoverBar();
      }
    },

    _patchHomeworkTail() {
      if (!this._view || this._unmounted) return;
      const hw = this._homework || {};
      const cap = this._state?.soul_capsule || {};
      const fishTotal = Number(hw.fish_count ?? cap.fish_count ?? 0) + Number(this._fishDelta || 0);
      const woodfishTotal = Number(hw.woodfish_count ?? cap.woodfish_count ?? 0) + Number(this._woodfishDelta || 0);
      const fEl = this._view.querySelector('[data-aa-fish-total]');
      if (fEl) fEl.textContent = String(fishTotal);
      const wEl = this._view.querySelector('[data-aa-woodfish-total]');
      if (wEl) wEl.textContent = String(woodfishTotal);
      const gEl = this._view.querySelector('[data-aa-gems]');
      if (gEl) gEl.innerHTML = renderGemsChips(Array.isArray(hw.top_gems) ? hw.top_gems : (cap.top_gems || []));
      const mEl = this._view.querySelector('[data-aa-mistakes]');
      if (mEl) mEl.innerHTML = renderMistakesChips(Array.isArray(hw.top_mistakes) ? hw.top_mistakes : (cap.top_mistakes || []));
      const cEl = this._view.querySelector('[data-aa-coach-log]');
      if (cEl) cEl.innerHTML = renderCoachLogSection(Array.isArray(hw.coaching) ? hw.coaching : [], this._showCoachLog);
    },

    _spawnFloatPop(ev, btn, action) {
      spawnFloatPop(this._popLayer || this._root, ev, btn, action, this._popTimers, () => this._unmounted);
    },

    _bumpCounterDom(action) {
      if (action === 'gem') {
        this._fishDelta += 1;
        const el = this._view?.querySelector?.('[data-aa-fish-total]');
        if (el) el.textContent = String(Number(el.textContent || 0) + 1);
      } else {
        this._woodfishDelta += 1;
        const el = this._view?.querySelector?.('[data-aa-woodfish-total]');
        if (el) el.textContent = String(Number(el.textContent || 0) + 1);
      }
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

    _handleChange(ev) {
      const sel = ev.target?.closest?.('[data-aa-seat-sel]');
      if (sel) {
        this._activeId = String(sel.value || '');
        this._loadAll();
      }
    },

    async _handleClick(ev) {
      const kBtn = ev.target?.closest?.('[data-aa-kline]');
      if (kBtn) {
        ev.preventDefault();
        openKline(kBtn.getAttribute('data-aa-kline'), kBtn.getAttribute('data-aa-kname') || '');
        return;
      }
      const copyWake = ev.target?.closest?.('[data-aa-copy-wake]');
      if (copyWake) {
        const wid = copyWake.getAttribute('data-aa-copy-wake');
        const hit = (this._state?.wake_inbox || []).find((w) => String(w.id) === String(wid));
        const ok = await copyText(hit?.wake_prompt || hit?.summary || '');
        emitToast(ok ? '⚡ 战情唤醒包已复制到剪贴板' : '复制失败，请手动查看');
        return;
      }
      const ackWake = ev.target?.closest?.('[data-aa-ack-wake]');
      if (ackWake && this._activeId) {
        const wid = ackWake.getAttribute('data-aa-ack-wake');
        await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/wake_inbox/${encodeURIComponent(wid)}/ack`, {});
        emitToast('✓ 已标记唤醒包已读');
        await this._loadAll(true);
        return;
      }
      const stampBtn = ev.target?.closest?.('[data-aa-stamp]');
      if (stampBtn && this._activeId) {
        const action = stampBtn.getAttribute('data-aa-stamp');
        const text = stampBtn.getAttribute('data-aa-text') || '';
        const ts_code = stampBtn.getAttribute('data-aa-code') || '';
        const ref_event_ts = stampBtn.getAttribute('data-aa-ref') || '';
        this._spawnFloatPop(ev, stampBtn, action);
        this._bumpCounterDom(action);
        const key = `${this._activeId}|${action}|${ts_code}|${ref_event_ts}|${text}`;
        const prev = this._stampBatches.get(key) || {
          agentId: this._activeId,
          action,
          text,
          ts_code,
          ref_event_ts,
          count: 0,
          timer: null,
        };
        prev.count += 1;
        if (prev.timer) clearTimeout(prev.timer);
        prev.timer = setTimeout(() => {
          this._stampBatches.delete(key);
          this._commitStampBatch(prev, false);
        }, 450);
        this._stampBatches.set(key, prev);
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
      const actBtn = ev.target?.closest?.('[data-aa-act]');
      if (!actBtn) return;
      const act = actBtn.getAttribute('data-aa-act');
      if (act === 'switch-tab') {
        const nextTab = actBtn.getAttribute('data-aa-tab');
        this._tab = nextTab === 'campaign' ? 'campaign' : (nextTab === 'perf' ? 'perf' : 'live');
        this._hoverIdx = -1;
        this._render();
        return;
      }
      if (act === 'set-bench') {
        const b = actBtn.getAttribute('data-aa-bench') || 'both';
        this._benchMode = b === 'sh' || b === 'alla' ? b : 'both';
        this._render();
        return;
      }
      if (act === 'set-disc-filter') {
        this._discFilter = actBtn.getAttribute('data-aa-filter') || 'all';
        this._render();
        return;
      }
      if (act === 'open-campaign-launch' && this._activeId) {
        let presets = [];
        let defaultStartDate = '';
        try {
          const resp = await fetch('/api/p/sim/replay/windows');
          if (resp.ok) {
            const doc = await resp.json();
            presets = Array.isArray(doc?.presets) ? doc.presets : [];
            defaultStartDate = presets[0]?.start_date || doc?.windows?.full_fidelity?.start || '';
          }
        } catch {}
        this._modal = { kind: 'campaign-launch', presets, defaultStartDate };
        this._render();
        return;
      }
      if (act === 'archive-campaign' && this._activeId) {
        const ruid = actBtn.getAttribute('data-aa-replay-uid') || '';
        if (!ruid) return;
        try {
          await fetch('/api/p/sim/replay/stop', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: ruid, set_active: false }),
          }).catch(() => null);
          await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/campaigns/${encodeURIComponent(ruid)}/archive`, {});
          emitToast('✓ 已安全结束并归档该场全景战役');
          await this._loadAll(true);
        } catch (err) {
          emitToast(`归档战役失败：${err?.message || err}`);
        }
        return;
      }
      if (act === 'toggle-coach-log') {
        this._showCoachLog = !this._showCoachLog;
        this._patchHomeworkTail();
        return;
      }
      if (act === 'refresh') {
        await this._loadAll();
        emitToast('✓ 竞技场状态已刷新');
      } else if (act === 'toggle-ghost') {
        this._ghost = !this._ghost;
        writeGhostPref(this._ghost);
        this._render();
        emitToast(this._ghost ? '👻 已收起为 28px 极简幽灵胶囊' : '🐾 已展开 Agent 竞技场');
      } else if (act === 'open-recruit') {
        this._modal = { kind: 'recruit' };
        this._render();
      } else if (act === 'close-modal') {
        this._modal = null;
        this._render();
      } else if (act === 'copy-modal-text') {
        const ok = await copyText(this._modal?.text || '');
        emitToast(ok ? '📋 已复制到剪贴板，快去粘贴给你的外部 Agent！' : '复制失败，请手动全选文本框');
      } else if (act === 'copy-resume' && this._activeId) {
        const res = await this._ctx.api.get(`/seats/${encodeURIComponent(this._activeId)}/resume_prompt`);
        const prompt = res?.resume_prompt || '';
        const ok = await copyText(prompt);
        this._modal = { kind: 'prompt', title: '🔄 跨会话续命提示词', text: prompt, hint: '新开干净会话或上下文压缩后，粘贴给你的 AI 助手，宠物接管后 3 秒内即可恢复记忆继续看盘。' };
        this._render();
        if (ok) emitToast('🔄 续命提示词已复制到剪贴板');
      } else if (act === 'rotate-token' && this._activeId) {
        const res = await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/token`, { rotate: true });
        this._modal = { kind: 'prompt', title: '🔑 已作废旧密钥并重发邀请函', text: res?.invite_prompt || '', hint: '旧接入密钥已立即失效，请将下方新邀请函粘贴给正确的 AI 助手窗口。' };
        await this._loadAll(true);
        emitToast('🔑 接入密钥已重发，等待宠物报到亮灯');
      } else if (act === 'revoke-token' && this._activeId) {
        await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/token`, { rotate: false });
        emitToast('⏸ 已作废该席位接入密钥并暂停访问');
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
          const payload = {
            agent_id: String(fd.get('agent_id') || '').trim().toLowerCase(),
            name: String(fd.get('name') || '').trim(),
            style_profile: String(fd.get('style_profile') || 'balanced'),
            ap_daily_budget: Number(fd.get('ap_daily_budget') || 8),
          };
          const res = await this._ctx.api.post('/seats', payload);
          this._activeId = res?.seat?.agent_id || payload.agent_id;
          this._modal = { kind: 'prompt', title: '🎉 席位招募成功 · 一键招宠邀请函', text: res?.invite_prompt || '', hint: '复制下方提示词粘贴给你的 AI 助手，宠物完成报到后本页 3 秒内自动亮绿灯！' };
          await this._loadAll(true);
          emitToast(`🎉 席位 ${payload.name} 创建成功`);
        } else if (form.matches('[data-aa-feed-form]') && this._activeId) {
          const text = String(fd.get('text') || '').trim();
          if (!text) return;
          await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/coach`, { action: 'note', text });
          emitToast('📮 已投喂给宠物，下次唤醒自动吸收');
          await this._loadAll(true);
        } else if (form.matches('[data-aa-campaign-form]') && this._activeId) {
          const payload = {
            preset_id: String(fd.get('preset_id') || '').trim(),
            start_date: String(fd.get('start_date') || '').trim(),
            campaign_days: Number(fd.get('campaign_days') || 5),
            initial_cash: Number(fd.get('initial_cash') || 100000),
            blind_mode: fd.get('blind_mode') === '1',
            title: String(fd.get('title') || '').trim(),
            notify_inbox: fd.get('notify_inbox') === '1',
          };
          const res = await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/campaign_prompt`, payload);
          this._modal = {
            kind: 'prompt',
            title: '🕰️ 全景模拟战役开考提示词',
            text: res?.exam_prompt || '',
            hint: res?.notified_inbox
              ? '已同步投递到宠物收件箱；也可点击「一键复制」直接粘贴给外部 AI 助手立刻开考。'
              : '点击「一键复制」粘贴给外部 AI 助手，即可在独立时空沙箱开考。',
          };
          await this._loadAll(true);
          emitToast('🕰️ 全景模拟战役开考提示词已生成');
        } else if (form.matches('[data-aa-lifeline-form]') && this._activeId) {
          const lifeline_type = String(fd.get('lifeline_type') || 'block_hint');
          const ts_code = String(fd.get('ts_code') || '').trim();
          const message = String(fd.get('message') || '').trim();
          if (!message) return;
          await this._ctx.api.post(`/seats/${encodeURIComponent(this._activeId)}/lifeline`, { lifeline_type, ts_code, message });
          emitToast('🧧 今日师父锦囊已送达宠物收件箱！');
          await this._loadAll(true);
        }
      } catch (err) {
        emitToast(`操作失败：${err?.message || err}`);
      }
    },
  }],
};
