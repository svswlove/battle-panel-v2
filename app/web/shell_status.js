// 壳层设置抽屉、工作台状态（/api/health + /api/shell/status + /api/health/factor）与服务重启

const STATUS_CLASS = { RUNNING: 's-running', DOWN: 's-down' };
const STATUS_LABEL = { RUNNING: '运行中', DOWN: '服务未连接' };
export const STATUS_POLL_LIVE_MS = 5000;
export const STATUS_POLL_IDLE_MS = 60000;

export function isOffTradingHours(state, now) {
  const d = now instanceof Date ? now : new Date();
  const dc = state?.dataClock, m = d.getHours() * 60 + d.getMinutes();
  if (dc && typeof dc === 'object') {
    if (dc.is_trading_day === false || dc.market_phase === 'non_trading' || dc.postclose === true) return true;
    if (dc.market_phase === 'post_close' && m >= 905) return true;
    if (dc.market_phase === 'pre_open' && m < 555) return true;
    if (dc.market_phase === 'intraday') return false;
  }
  const wd = d.getDay();
  return wd === 0 || wd === 6 || m < 555 || m >= 905;
}

export function stopStatusLoop(state) {
  if (!state) return;
  if (state.statusTimer) { clearTimeout(state.statusTimer); state.statusTimer = null; }
  if (state._statusVisFn && typeof document !== 'undefined') {
    document.removeEventListener('visibilitychange', state._statusVisFn);
    state._statusVisFn = null;
  }
}

export function startStatusLoop({ state, refreshStatus }) {
  stopStatusLoop(state);
  let stopped = false;
  const schedule = () => { if (!stopped) state.statusTimer = setTimeout(tick, isOffTradingHours(state) ? STATUS_POLL_IDLE_MS : STATUS_POLL_LIVE_MS); };
  const tick = async () => {
    state.statusTimer = null;
    if (stopped) return;
    if (typeof document === 'undefined' || document.visibilityState === 'visible') {
      try { await refreshStatus(); } catch {}
    }
    schedule();
  };
  if (typeof document !== 'undefined') {
    state._statusVisFn = () => {
      if (document.visibilityState !== 'visible' || stopped) return;
      if (state.statusTimer) { clearTimeout(state.statusTimer); state.statusTimer = null; }
      tick();
    };
    document.addEventListener('visibilitychange', state._statusVisFn);
  }
  tick();
  return () => { stopped = true; stopStatusLoop(state); };
}

export function createStatusController({ el, state, setMsg, onOpenSettings }) {
  const fetchJson = (url) => fetch(url, { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const openSettings = () => { el.drawer?.classList.add('on'); el.scrim?.classList.add('on'); onOpenSettings?.(); refreshStatus(); };
  const closeSettings = () => { el.drawer?.classList.remove('on'); el.scrim?.classList.remove('on'); };
  const toggleSettings = () => (el.drawer?.classList.contains('on') ? closeSettings() : openSettings());

  async function refreshStatus() {
    let health = null, statusData = null, factor = null;
    try { [health, statusData, factor] = await Promise.all([fetchJson('/api/health'), fetchJson('/api/shell/status'), fetchJson('/api/health/factor')]); } catch {}

    const up = health?.ok === true, code = up ? 'RUNNING' : 'DOWN', cls = STATUS_CLASS[code] || 's-down';
    state.engineCode = code;
    if (el.railGear) el.railGear.className = 'rail-btn ' + cls;
    if (el.stat) el.stat.className = 'stat ' + cls;
    if (el.statLab) el.statLab.textContent = STATUS_LABEL[code] || code;
    if (el.statTs) {
      const n = Array.isArray(health?.plugins) ? health.plugins.length : 0;
      el.statTs.textContent = up ? (n ? `${n} 个插件就绪` : '服务在线') : '';
    }

    const dc = statusData?.data_clock || {};
    if (statusData?.data_clock) state.dataClock = dc;
    if (el.statData) {
      const d8 = String(dc.expected_data_date || '');
      if (/^\d{8}$/.test(d8)) {
        el.statData.textContent = `数据日 ${d8.slice(4, 6)}-${d8.slice(6, 8)}`;
        const degraded = dc.degraded?.active ? ` · 日历降级：${dc.degraded.reason || ''}` : '';
        el.statData.title = `${dc.is_trading_day ? '交易日' : '非交易日'} · ${dc.postclose ? '盘后数据已固定' : '盘中 / 数据未固定'} · 期望数据日 ${d8}${degraded}`;
      } else { el.statData.textContent = ''; el.statData.title = ''; }
    }

    if (el.statFactor) {
      const f = factor || {}, lamp = String(f.lamp || 'unknown'), mode = String(f.mode || ''), nBad = Number(f.unexplained_count || 0), healed = Number(f.healed || 0);
      el.statFactor.className = 'dd f-' + lamp;
      el.statFactor.textContent = lamp === 'green'
        ? `因子 ${mode} ✓${healed > 0 ? ` · 自愈 ${healed}` : ''}`
        : (lamp === 'yellow' ? (nBad > 0 ? `因子 ${nBad} 只待查` : `因子 已自愈 ${healed}`) : (lamp === 'red' ? `因子 ${nBad} 只不一致` : ''));
      const ca = String(f.checked_at || '');
      const parts = [
        mode && `日线取数：${mode === 'LOCAL' ? '本地库优先' : 'eltdx（本地优先已关）'}`,
        ca && `最近对账 ${ca.slice(0, 4)}-${ca.slice(4, 6)}-${ca.slice(6, 8)}`,
        Number(f.total || 0) > 0 && `覆盖 ${f.total} 只`,
        healed > 0 && `当日自愈 ${healed}`,
        Array.isArray(f.unexplained) && f.unexplained.length && ('未解释差异：' + f.unexplained.map((u) => `${u.ts_code}（${Number(u.diff || 0).toFixed(3)} 元）`).join('、')),
      ].filter(Boolean);
      el.statFactor.title = parts.length ? parts.join('\n') : '因子对账未跑过';
    }

    if (el.statHint && up) {
      const clockText = typeof dc.postclose === 'boolean' ? (dc.postclose ? '盘后数据已固定' : '盘中 / 数据更新中') : '';
      el.statHint.textContent = '本地行情分析与模拟盘模式' + (clockText ? ' · ' + clockText : '');
    }
  }

  async function doRestart() {
    if (!confirm('确认重启作战面板？约 3–6 秒页面不可用，就绪后本页会自动刷新。')) return;
    const btn = el.btnRestart;
    if (btn) btn.disabled = true;
    setMsg(el.svcMsg, '正在启动重启流程…', true);
    try {
      const data = await (await fetch('/api/shell/restart', { method: 'POST' })).json();
      if (!data.ok) { setMsg(el.svcMsg, '重启失败：' + (data.detail || data.error || ''), false); if (btn) btn.disabled = false; return; }
      setMsg(el.svcMsg, `重启中（helper ${data.helper_pid == null ? '—' : data.helper_pid}），请稍候…`, true);
    } catch { setMsg(el.svcMsg, '重启中，等待服务恢复…', true); }

    const t0 = Date.now();
    let sawDown = false;
    const tick = async () => {
      if (Date.now() - t0 > 90000) { setMsg(el.svcMsg, '90 秒未恢复，请看 data/panel_v2/logs/_restart.log', false); if (btn) btn.disabled = false; return; }
      try {
        const r = await fetch('/api/health', { cache: 'no-store' });
        const b = r.ok ? await r.json() : null;
        if (b?.ok === true && sawDown) { location.reload(); return; }
        if (!b || b.ok !== true) sawDown = true;
      } catch { sawDown = true; }
      setTimeout(tick, 700);
    };
    setTimeout(tick, 1500);
  }

  return { openSettings, closeSettings, toggleSettings, refreshStatus, doRestart };
}
