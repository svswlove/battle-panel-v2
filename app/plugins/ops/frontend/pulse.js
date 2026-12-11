// 后台卡片 · 盘中 5 秒真实心跳脉动模块（纯函数 diffBeats / formatAge 零 DOM 依赖，支持 Node 单测）。

/**
 * 将心跳距今秒数格式化为可读中文时长。
 */
export function formatAge(ageSeconds) {
  if (ageSeconds === null || ageSeconds === undefined || ageSeconds === '') return '—';
  const n = Number(ageSeconds);
  if (!Number.isFinite(n) || n < 0) return '—';
  const sec = Math.floor(n);
  if (sec < 60) return `${sec}s 前`;
  if (sec < 3600) {
    const m = Math.floor(sec / 60);
    const r = sec % 60;
    return r ? `${m}m ${r}s 前` : `${m}m 前`;
  }
  if (sec < 86400) {
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    return m ? `${h}h ${m}m 前` : `${h}h 前`;
  }
  const d = Math.floor(sec / 86400);
  return `${d}d 前`;
}

/**
 * 纯函数：对比前后两帧 /api/ops/pulse 的 beats，找出本次新跳动的节点集合。
 * - 首帧（prevBeats 为空或未初始化）不触发全图误闪，仅返回 updated/freshIds/staleIds。
 * - 后续帧只要某节点 beat_ts 推进（或新出现且带 beat_ts），即列入 changedIds。
 */
export function diffBeats(prevBeats, nextBeats) {
  const prev = (prevBeats && typeof prevBeats === 'object') ? prevBeats : null;
  const next = (nextBeats && typeof nextBeats === 'object') ? nextBeats : {};
  const hasPrev = Boolean(prev && Object.keys(prev).length > 0);

  const changedIds = [];
  const freshIds = [];
  const staleIds = [];
  const updated = {};

  for (const [nodeId, cur] of Object.entries(next)) {
    if (!cur || typeof cur !== 'object') continue;
    updated[nodeId] = cur;
    if (cur.fresh === true) freshIds.push(nodeId);
    else if (cur.fresh === false) staleIds.push(nodeId);

    if (!hasPrev) continue;
    const old = prev[nodeId];
    const nextTs = cur.beat_ts;
    if (nextTs === null || nextTs === undefined || nextTs === '') continue;
    if (!old) {
      changedIds.push(nodeId);
    } else if (old.beat_ts !== nextTs) {
      changedIds.push(nodeId);
    }
  }

  return { changedIds, freshIds, staleIds, updated };
}

/**
 * 检测用户是否关闭动效（data-userfx="off" 或系统 prefers-reduced-motion: reduce）。
 */
export function isMotionReduced() {
  if (typeof document !== 'undefined') {
    const fx = document.documentElement && document.documentElement.getAttribute('data-userfx');
    if (fx === 'off') return true;
  }
  const mm = typeof window !== 'undefined' ? window.matchMedia : null;
  if (typeof mm === 'function') {
    try {
      if (mm.call(window, '(prefers-reduced-motion: reduce)').matches) return true;
    } catch (e) { /* ignore */ }
  }
  return false;
}

/**
 * 5 秒轻量脉动控制器（卡内自管定时器，unmount 时彻底 clearInterval，绝不挂卡片 refreshEvery）。
 */
export function createPulseController({
  api,
  isDead,
  onBeats,
  onOpsMtimeChanged,
  onStateChange,
  intervalMs = 5000,
}) {
  let timer = null;
  let inFlight = false;
  let userToggled = false;
  let prevBeats = null;
  let lastOpsMtime = null;

  const state = {
    pulseOn: false,
    inSession: false,
    isTradingDay: false,
    lastTs: '',
    beats: {},
    error: '',
  };

  function emitState() {
    if (onStateChange) onStateChange({ ...state });
  }

  function start() {
    if (timer) return;
    state.pulseOn = true;
    timer = setInterval(() => {
      if (isDead && isDead()) {
        stop();
        return;
      }
      pollOnce({ autoStartIfSession: false }).catch(() => {});
    }, intervalMs);
    emitState();
  }

  function stop() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    state.pulseOn = false;
    emitState();
  }

  function toggle() {
    userToggled = true;
    if (state.pulseOn) {
      stop();
    } else {
      start();
      pollOnce({ autoStartIfSession: false }).catch(() => {});
    }
  }

  async function pollOnce({ autoStartIfSession = false } = {}) {
    if (inFlight || (isDead && isDead()) || !api) return null;
    inFlight = true;
    try {
      const res = await api.get('/api/ops/pulse');
      if (isDead && isDead()) return null;
      if (!res || res.ok === false) {
        state.error = (res && (res.detail || res.error)) || '脉动暂不可用';
        emitState();
        return null;
      }

      state.error = '';
      state.inSession = Boolean(res.in_session);
      state.isTradingDay = Boolean(res.is_trading_day);
      state.lastTs = res.ts || '';

      const nextBeats = (res.beats && typeof res.beats === 'object') ? res.beats : {};
      const diff = diffBeats(prevBeats, nextBeats);
      prevBeats = nextBeats;
      state.beats = nextBeats;

      if (onBeats) onBeats(res, diff);

      const mtime = res.ops_mtime;
      if (lastOpsMtime !== null && mtime != null && mtime !== lastOpsMtime) {
        lastOpsMtime = mtime;
        if (onOpsMtimeChanged) onOpsMtimeChanged(mtime);
      } else if (mtime != null) {
        lastOpsMtime = mtime;
      }

      if (autoStartIfSession && state.inSession && !userToggled && !isMotionReduced() && !state.pulseOn) {
        start();
      } else {
        emitState();
      }
      return res;
    } catch (err) {
      if (isDead && isDead()) return null;
      state.error = String(err && err.message ? err.message : err);
      emitState();
      return null;
    } finally {
      inFlight = false;
    }
  }

  function destroy() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    state.pulseOn = false;
    prevBeats = null;
    lastOpsMtime = null;
  }

  return {
    getState: () => ({ ...state }),
    pollOnce,
    start,
    stop,
    toggle,
    destroy,
  };
}
