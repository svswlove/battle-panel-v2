// 壳层设置抽屉、工作台状态（/api/health + /api/shell/status + /api/health/factor）与服务重启

const STATUS_CLASS = { RUNNING: 's-running', DOWN: 's-down' };
const STATUS_LABEL = { RUNNING: '运行中', DOWN: '服务未连接' };
export const STATUS_POLL_LIVE_MS = 5000;
export const STATUS_POLL_IDLE_MS = 60000;

/** 盘后/休市判定：优先消费后端 data_clock（含节假日历），缺失时按本地钟兜底。 */
export function isOffTradingHours(state, now) {
  const d = now instanceof Date ? now : new Date();
  const dc = state && state.dataClock;
  const m = d.getHours() * 60 + d.getMinutes();
  if (dc && typeof dc === 'object') {
    if (dc.is_trading_day === false || dc.market_phase === 'non_trading') return true;
    if (dc.postclose === true) return true;
    if (dc.market_phase === 'post_close' && m >= 15 * 60 + 5) return true;
    if (dc.market_phase === 'pre_open' && m < 9 * 60 + 15) return true;
    if (dc.market_phase === 'intraday') return false;
  }
  const wd = d.getDay();
  if (wd === 0 || wd === 6) return true;
  return m < 9 * 60 + 15 || m >= 15 * 60 + 5;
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
  const schedule = () => {
    if (stopped) return;
    const ms = isOffTradingHours(state) ? STATUS_POLL_IDLE_MS : STATUS_POLL_LIVE_MS;
    state.statusTimer = setTimeout(tick, ms);
  };
  const tick = async () => {
    state.statusTimer = null;
    if (stopped) return;
    if (typeof document === 'undefined' || document.visibilityState === 'visible') {
      try { await refreshStatus(); } catch (err) { /* ignore */ }
    }
    schedule();
  };
  if (typeof document !== 'undefined') {
    const onVis = () => {
      if (document.visibilityState !== 'visible' || stopped) return;
      if (state.statusTimer) { clearTimeout(state.statusTimer); state.statusTimer = null; }
      tick();
    };
    state._statusVisFn = onVis;
    document.addEventListener('visibilitychange', onVis);
  }
  tick();
  return () => { stopped = true; stopStatusLoop(state); };
}

export function createStatusController({ el, state, setMsg, onOpenSettings }) {
  function openSettings() {
    if (el.drawer) el.drawer.classList.add('on');
    if (el.scrim) el.scrim.classList.add('on');
    if (typeof onOpenSettings === 'function') onOpenSettings();
    refreshStatus();
  }

  function closeSettings() {
    if (el.drawer) el.drawer.classList.remove('on');
    if (el.scrim) el.scrim.classList.remove('on');
  }

  function toggleSettings() {
    const on = el.drawer && el.drawer.classList.contains('on');
    if (on) closeSettings(); else openSettings();
  }

  async function refreshStatus() {
    let health = null;
    let statusData = null;
    let factor = null;
    try {
      const [rHealth, rStatus, rFactor] = await Promise.all([
        fetch('/api/health', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }),
        fetch('/api/shell/status', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }),
        fetch('/api/health/factor', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }),
      ]);
      health = rHealth;
      statusData = rStatus;
      factor = rFactor;
    } catch (err) { /* 不可达 -> DOWN */ }

    const up = !!(health && health.ok === true);
    const code = up ? 'RUNNING' : 'DOWN';
    state.engineCode = code;
    const cls = STATUS_CLASS[code] || 's-down';
    if (el.railGear) el.railGear.className = 'rail-btn ' + cls;
    if (el.stat) el.stat.className = 'stat ' + cls;
    if (el.statLab) el.statLab.textContent = STATUS_LABEL[code] || code;
    if (el.statTs) {
      const nPlugins = (health && Array.isArray(health.plugins)) ? health.plugins.length : 0;
      el.statTs.textContent = up ? (nPlugins ? nPlugins + ' 个插件就绪' : '服务在线') : '';
    }

    const dc = (statusData && statusData.data_clock) || {};
    if (statusData && statusData.data_clock) state.dataClock = dc;
    if (el.statData) {
      const d8 = String(dc.expected_data_date || '');
      if (/^\d{8}$/.test(d8)) {
        el.statData.textContent = '数据日 ' + d8.slice(4, 6) + '-' + d8.slice(6, 8);
        const degraded = dc.degraded && dc.degraded.active ? (' · 日历降级：' + (dc.degraded.reason || '')) : '';
        el.statData.title = (dc.is_trading_day ? '交易日' : '非交易日')
          + ' · ' + (dc.postclose ? '盘后数据已固定' : '盘中 / 数据未固定')
          + ' · 期望数据日 ' + d8 + degraded;
      } else {
        el.statData.textContent = '';
        el.statData.title = '';
      }
    }

    if (el.statFactor) {
      const f = factor || {};
      const lamp = String(f.lamp || 'unknown');
      const mode = String(f.mode || '');
      const nBad = Number(f.unexplained_count || 0);
      let text = '';
      if (lamp === 'green') text = '因子 ' + mode + ' ✓' + (Number(f.healed || 0) > 0 ? (' · 自愈 ' + f.healed) : '');
      else if (lamp === 'yellow') text = nBad > 0 ? ('因子 ' + nBad + ' 只待查') : ('因子 已自愈 ' + Number(f.healed || 0));
      else if (lamp === 'red') text = '因子 ' + nBad + ' 只不一致';
      el.statFactor.className = 'dd f-' + lamp;
      el.statFactor.textContent = text;
      const parts = [];
      if (mode) parts.push('日线取数：' + (mode === 'LOCAL' ? '本地库优先' : 'eltdx（本地优先已关）'));
      if (f.checked_at) parts.push('最近对账 ' + String(f.checked_at).slice(0, 4) + '-' + String(f.checked_at).slice(4, 6) + '-' + String(f.checked_at).slice(6, 8));
      if (Number(f.total || 0) > 0) parts.push('覆盖 ' + f.total + ' 只');
      if (Number(f.healed || 0) > 0) parts.push('当日自愈 ' + f.healed);
      const list = Array.isArray(f.unexplained) ? f.unexplained : [];
      if (list.length) {
        parts.push('未解释差异：' + list.map(function (u) {
          return u.ts_code + '（' + (Number(u.diff || 0)).toFixed(3) + ' 元）';
        }).join('、'));
      }
      el.statFactor.title = parts.length ? parts.join('\n') : '因子对账未跑过';
    }

    if (el.statHint && up) {
      const clockText = typeof dc.postclose === 'boolean'
        ? (dc.postclose ? '盘后数据已固定' : '盘中 / 数据更新中')
        : '';
      el.statHint.textContent = '本地行情分析与模拟盘模式' + (clockText ? ' · ' + clockText : '');
    }
  }

  async function doRestart() {
    if (!confirm('确认重启作战面板（8810）？约 3–6 秒页面不可用，就绪后本页会自动刷新。')) return;
    const btn = el.btnRestart;
    if (btn) btn.disabled = true;
    setMsg(el.svcMsg, '正在启动重启流程…', true);
    let helperPid = null;
    try {
      const res = await fetch('/api/shell/restart', { method: 'POST' });
      const data = await res.json();
      if (!data.ok) {
        setMsg(el.svcMsg, '重启失败：' + (data.detail || data.error || ''), false);
        if (btn) btn.disabled = false;
        return;
      }
      helperPid = data.helper_pid;
      setMsg(el.svcMsg, '重启中（helper ' + (helperPid == null ? '—' : helperPid) + '），请稍候…', true);
    } catch (err) {
      setMsg(el.svcMsg, '重启中，等待服务恢复…', true);
    }
    const t0 = Date.now();
    let sawDown = false;
    const tick = async function () {
      const waited = Date.now() - t0;
      if (waited > 90000) {
        setMsg(el.svcMsg, '90 秒未恢复，请看 data/panel_v2/logs/_restart.log', false);
        if (btn) btn.disabled = false;
        return;
      }
      try {
        const r = await fetch('/api/health', { cache: 'no-store' });
        if (!r.ok) {
          sawDown = true;
        } else {
          const b = await r.json();
          if (b && b.ok === true && sawDown) { location.reload(); return; }
          if (!b || b.ok !== true) sawDown = true;
        }
      } catch (err) {
        sawDown = true;
      }
      setTimeout(tick, 700);
    };
    setTimeout(tick, 1500);
  }

  return { openSettings, closeSettings, toggleSettings, refreshStatus, doRestart };
}
