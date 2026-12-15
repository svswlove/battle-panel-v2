// 模拟道场 · 仪表盘顶部纸面模式无缝融合条（可插拔注册至 window.__v2SimShell.registerDashboardSlot）
import { ensureSimCss } from './css.js';
import {
  createSimApi, emitToast, esc, extractErrorMessage, fmtDate,
  getSimShell, openPanelCard,
} from './helpers.js';

let activeState = null;

function teardownActive() {
  if (activeState) {
    const st = activeState;
    activeState = null;
    if (typeof window !== 'undefined') {
      if (st.onClock) window.removeEventListener('panel:sim-clock-change', st.onClock);
      if (st.onUniv) window.removeEventListener('panel:sim-universe-change', st.onUniv);
    }
    if (st.slotEl) {
      st.slotEl.onchange = null;
      st.slotEl.onclick = null;
      st.slotEl.hidden = true;
      st.slotEl.innerHTML = '';
    }
  }
}

export function mountDashboardStrip(detail) {
  if (!detail || typeof detail !== 'object') return;
  if (detail.action === 'unmount') { teardownActive(); return; }
  const slotEl = detail.slotEl;
  if (!slotEl || typeof document === 'undefined') return;

  teardownActive();
  ensureSimCss();

  const api = createSimApi('/api/p/sim');

  const refreshDash = () => {
    if (typeof detail.refresh === 'function') {
      try { detail.refresh(); } catch (e) {}
    }
  };

  const st = {
    slotEl,
    api,
    universes: [],
    showCreate: false,
    loading: false,
    onClock: null,
    onUniv: null,
  };
  activeState = st;

  async function loadUniverses() {
    st.loading = true;
    let needFallback = false;
    try {
      const uRes = await api.get('/universes?mode=live_paper').catch(() => null);
      if (uRes && (Array.isArray(uRes.universes) || Array.isArray(uRes.items))) {
        const raw = uRes.universes || uRes.items;
        st.universes = raw.filter((u) => u && u.uid && !u.archived);
        const shell = getSimShell();
        const activeUid = (shell && typeof shell.getActiveUniverse === 'function') ? String(shell.getActiveUniverse() || '') : '';
        if (activeUid && !st.universes.some((u) => u.uid === activeUid)) {
          if (shell && typeof shell.setActiveUniverse === 'function') shell.setActiveUniverse('');
          needFallback = true;
        }
      }
    } catch (e) { /* keep current */ }
    finally {
      st.loading = false;
      if (activeState === st) {
        render();
        if (needFallback) {
          emitToast('原实验舱已不存在，已切回默认主纸面盘');
          refreshDash();
        }
      }
    }
  }

  function render() {
    if (activeState !== st || !st.slotEl) return;
    const shell = getSimShell();
    const inReplay = Boolean(shell && typeof shell.isReplay === 'function' && shell.isReplay());
    st.slotEl.hidden = false;

    if (inReplay) {
      const sess = (shell && typeof shell.getSession === 'function' ? shell.getSession() : null) || {};
      const dayIdx = sess.day_index || 1;
      const totDays = sess.campaign_days || sess.total_days || 5;
      const campName = sess.name || ('时光战役 ' + fmtDate(sess.as_of_date));
      const clk = fmtDate(sess.as_of_date) + ' ' + String(sess.as_of_time || '09:30').slice(0, 5);
      st.slotEl.innerHTML = '<div class="sim-dash-strip is-replay">'
        + '<div class="sim-dash-grp">'
        + '  <span class="sim-pill warn">⏳ 战役账本</span>'
        + '  <b>' + esc(campName) + '</b>'
        + '  <span class="sim-pill accent sim-mono">Day ' + dayIdx + '/' + totDays + '</span>'
        + '  <span class="sim-mono sim-muted">' + esc(clk) + ' · ' + esc(sess.phase_label || '推演中') + '</span>'
        + '</div>'
        + '<div class="sim-dash-grp">'
        + '  <button type="button" class="sim-btn primary mini" data-ds-act="goto-replay">⏳ 直达时光机指挥台</button>'
        + '</div></div>';
      return;
    }

    const activeUid = (shell && typeof shell.getActiveUniverse === 'function') ? String(shell.getActiveUniverse() || '') : '';
    const optsHtml = '<option value=""' + (!activeUid ? ' selected' : '') + '>默认主纸面盘 (paper)</option>'
      + st.universes.map((u) => '<option value="' + esc(u.uid) + '"' + (u.uid === activeUid ? ' selected' : '') + '>'
        + esc((u.name || u.uid) + ' · 实验舱') + '</option>').join('');

    st.slotEl.innerHTML = '<div class="sim-dash-strip">'
      + '<div class="sim-dash-grp">'
      + '  <span class="sim-pill ' + (activeUid ? 'accent' : 'down') + '">' + (activeUid ? '🧪 实验宇宙' : '📘 主纸面盘') + '</span>'
      + '  <select class="sim-sel" data-ds="uid" aria-label="切换纸面盘与模拟实验宇宙">' + optsHtml + '</select>'
      + '  <button type="button" class="sim-btn mini" data-ds-act="toggle-create">+ 新建实验舱</button>'
      + '  <button type="button" class="sim-btn mini" data-ds-act="reset-univ"' + (!activeUid ? ' disabled title="切换到 sim 实验宇宙后可一键重置资金"' : '') + '>↺ 重置</button>'
      + '  <button type="button" class="sim-btn danger mini" data-ds-act="delete-univ"' + (!activeUid ? ' disabled title="默认主纸面盘不可删除，请先选择实验舱"' : ' title="删除当前实验舱（安全归档，不影响主纸面盘）"') + '>🗑 删除</button>'
      + '</div>'
      + '<div class="sim-dash-grp">'
      + '  <button type="button" class="sim-btn mini" data-ds-act="goto-analytics">📊 纪律归因</button>'
      + '</div>'
      + (st.showCreate
        ? ('<div class="sim-dash-create">'
          + '<span class="sim-accent">新建实验宇宙：</span>'
          + '<input class="sim-inp" data-ds="cname" placeholder="如：主线聚焦实验舱" style="min-width:160px" />'
          + '<input class="sim-inp sim-mono" data-ds="ccash" type="number" step="50000" min="10000" value="500000" style="width:110px" />'
          + '<button type="button" class="sim-btn primary mini" data-ds-act="confirm-create">确认创建并切入</button>'
          + '<button type="button" class="sim-btn mini" data-ds-act="toggle-create">取消</button>'
          + '</div>')
        : '')
      + '</div>';
  }

  st.slotEl.onchange = (ev) => {
    const sel = ev.target && ev.target.closest ? ev.target.closest('[data-ds="uid"]') : null;
    if (!sel) return;
    const shell = getSimShell();
    const uid = String(sel.value || '').trim();
    if (shell && typeof shell.setActiveUniverse === 'function') shell.setActiveUniverse(uid);
    emitToast(uid ? '🧪 已切换仪表盘至实验宇宙' : '📘 已切回默认主纸面盘 (paper)');
    render();
    refreshDash();
  };

  st.slotEl.onclick = async (ev) => {
    const btn = ev.target && ev.target.closest ? ev.target.closest('[data-ds-act]') : null;
    if (!btn || btn.disabled) return;
    const act = btn.dataset.dsAct;
    const shell = getSimShell();

    if (act === 'goto-analytics') { openPanelCard('sim', { tab: 'analytics' }); return; }
    if (act === 'goto-replay') { openPanelCard('sim', { tab: 'replay' }); return; }
    if (act === 'toggle-create') { st.showCreate = !st.showCreate; render(); return; }

    if (act === 'confirm-create') {
      const name = String(st.slotEl.querySelector('[data-ds="cname"]')?.value || '').trim() || '新建实验舱';
      const cash = Math.max(10000, Number(st.slotEl.querySelector('[data-ds="ccash"]')?.value || 500000));
      try {
        const res = await api.post('/universes', { name, mode: 'live_paper', initial_cash: cash, set_active: true });
        const uid = (res && (res.uid || (res.universe && res.universe.uid))) || '';
        st.showCreate = false;
        await loadUniverses();
        if (uid && shell && typeof shell.setActiveUniverse === 'function') shell.setActiveUniverse(uid);
        emitToast('✓ 已新建并切入实验舱：' + name);
        render();
        refreshDash();
      } catch (err) { emitToast('创建实验舱失败：' + extractErrorMessage(err)); }
      return;
    }

    if (act === 'reset-univ') {
      const uid = (shell && typeof shell.getActiveUniverse === 'function') ? shell.getActiveUniverse() : '';
      if (!uid) return;
      const val = (typeof window !== 'undefined' && typeof window.prompt === 'function')
        ? window.prompt('请输入重置后的初始资金（元，默认 500000）：', '500000')
        : '500000';
      if (val === null) return;
      try {
        await api.post('/universe/' + encodeURIComponent(uid) + '/reset', { initial_cash: Math.max(10000, Number(val) || 500000) });
        emitToast('✓ 实验宇宙资金已重置');
        refreshDash();
      } catch (err) { emitToast('重置失败：' + extractErrorMessage(err)); }
      return;
    }

    if (act === 'delete-univ') {
      const uid = (shell && typeof shell.getActiveUniverse === 'function') ? String(shell.getActiveUniverse() || '') : '';
      if (!uid) return;
      const curObj = st.universes.find((u) => u.uid === uid);
      const label = (curObj && curObj.name) ? curObj.name : uid;
      const ok = (typeof window !== 'undefined' && typeof window.confirm === 'function')
        ? window.confirm('确认删除实验舱「' + label + '」？删除后将从列表移除并切回默认主纸面盘。')
        : true;
      if (!ok) return;
      try {
        await api.post('/universe/' + encodeURIComponent(uid) + '/delete', {});
        if (shell && typeof shell.setActiveUniverse === 'function') shell.setActiveUniverse('');
        await loadUniverses();
        emitToast('✓ 已删除实验舱：' + label);
        render();
        refreshDash();
      } catch (err) { emitToast('删除实验舱失败：' + extractErrorMessage(err)); }
      return;
    }
  };

  st.onClock = () => render();
  st.onUniv = () => render();
  if (typeof window !== 'undefined') {
    window.addEventListener('panel:sim-clock-change', st.onClock);
    window.addEventListener('panel:sim-universe-change', st.onUniv);
  }

  render();
  loadUniverses();
}

const initShell = getSimShell();
if (initShell && typeof initShell.registerDashboardSlot === 'function') {
  initShell.registerDashboardSlot(mountDashboardStrip);
}
