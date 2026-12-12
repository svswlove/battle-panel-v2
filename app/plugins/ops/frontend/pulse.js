// 后台卡片 · 盘中 5 秒真实心跳脉动与状态归一化纯函数模块（零 DOM 依赖，支持 Node 单测）。

export const SAFE_MAINTENANCE_TASKS = Object.freeze({
  OH_WsLint_Daily: '每日工作区结构守门（幂等巡检）',
  OH_LogRotate_Daily: '每日定时日志轮转（自动跳过活跃日志）',
  OH_GitSnapshot_Daily: '每日工作区 Git 本地快照（仅本地 commit）',
  'OH-TempCleanup-Weekly': '每周临时区与 %TEMP% 清理（活引用保护）',
  HanaTrack_Daily18_Resume: '睡眠唤醒自动补库（内置时段与当日幂等闸）',
});

export const SESSION_BOUND_DAEMONS = new Set([
  'tick_feed', 'wake_eval', 'alert_eval', 'alert_todo_builder',
]);

export const KNOWN_LOG_TASK_NAMES = new Set([
  'OH_PostCloseChain', 'OH_BoardWeekly', 'HanaTrack_Daily18_Resume',
  'OH_GitSnapshot_Daily', 'OH_LogRotate_Daily', 'OH_WsLint_Daily',
  'OH-TempCleanup-Weekly', 'PanelV2_DailyCheck', 'PanelV2_KeepAlive',
  'wb2api-watchdog',
]);

const REDLINE_NAME_RE = /(?:^qmt[_-]|autobuy|auto_buy|exit_executor|cond_?watch|kill_?switch|order_?exec|trade_?(?:bot|exec|auto)|manual_?buy|manual_?sell)/i;

/**
 * 判断任务是否属红线/交易禁触范围。
 */
export function isRedlineTask(taskOrName) {
  if (!taskOrName) return false;
  if (typeof taskOrName === 'object') {
    if (taskOrName.redline) return true;
    return REDLINE_NAME_RE.test(String(taskOrName.name || '').trim());
  }
  return REDLINE_NAME_RE.test(String(taskOrName).trim());
}

/**
 * 判别常驻进程是否属于休市/非交易时段正常待机（不应误报红色故障）。
 */
export function isDaemonIdleAfterHours(daemon, meta) {
  if (!daemon) return false;
  const st = String(daemon.status || '').trim();
  if (st === '窗口外' || st === '休市待机' || st === '休眠' || st === '盘外休眠' || st === 'IDLE') {
    return true;
  }
  if (st === '停' || st === '已停' || st === 'DOWN') {
    const wd = String(daemon.watchdog || '').trim().toUpperCase();
    const inSession = meta && typeof meta.in_session === 'boolean' ? meta.in_session : null;
    const isIntraday = Boolean(daemon.session_bound) || SESSION_BOUND_DAEMONS.has(String(daemon.name || '').trim());
    return wd === 'IDLE' || (inSession === false && isIntraday);
  }
  return false;
}

/**
 * 从 meta.postclose_steps 抽取失败步骤名称列表。
 */
export function getPostCloseFailedSteps(metaOrPostclose) {
  const pc = metaOrPostclose && metaOrPostclose.postclose_steps
    ? metaOrPostclose.postclose_steps
    : metaOrPostclose;
  if (!pc || !Array.isArray(pc.steps)) return [];
  return pc.steps
    .filter((s) => s && ['failed', 'fail', 'error'].includes(String(s.status || '').toLowerCase()))
    .map((s) => String(s.name || s.id || '').trim())
    .filter(Boolean);
}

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
