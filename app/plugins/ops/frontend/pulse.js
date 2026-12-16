// 后台卡片 · 盘中 5 秒真实心跳脉动与状态归一化纯函数模块（零 DOM 依赖，支持 Node 单测）。
export const SAFE_MAINTENANCE_TASKS = Object.freeze({
  OH_WsLint_Daily: '每日工作区结构守门（幂等巡检）',
  OH_LogRotate_Daily: '每日定时日志轮转（自动跳过活跃日志）',
  OH_GitSnapshot_Daily: '每日工作区 Git 本地快照（仅本地 commit）',
  'OH-TempCleanup-Weekly': '每周临时区与 %TEMP% 清理（活引用保护）',
  HanaTrack_Daily18_Resume: '睡眠唤醒自动补库（内置时段与当日幂等闸）',
});

export const SESSION_BOUND_DAEMONS = new Set(['tick_feed', 'wake_eval', 'alert_eval', 'alert_todo_builder']);

export const KNOWN_LOG_TASK_NAMES = new Set([
  'OH_PostCloseChain', 'OH_BoardWeekly', 'HanaTrack_Daily18_Resume', 'OH_GitSnapshot_Daily',
  'OH_LogRotate_Daily', 'OH_WsLint_Daily', 'OH-TempCleanup-Weekly', 'PanelV2_DailyCheck',
  'PanelV2_KeepAlive', 'wb2api-watchdog',
]);

const REDLINE_NAME_RE = /(?:^qmt[_-]|autobuy|auto_buy|exit_executor|cond_?watch|kill_?switch|order_?exec|trade_?(?:bot|exec|auto)|manual_?buy|manual_?sell)/i;
const IDLE_STATUSES = new Set(['窗口外', '休市待机', '休眠', '盘外休眠', 'IDLE']);
const DOWN_STATUSES = new Set(['停', '已停', 'DOWN']);

export function isRedlineTask(taskOrName) {
  if (!taskOrName) return false;
  if (typeof taskOrName === 'object') {
    return Boolean(taskOrName.redline) || REDLINE_NAME_RE.test(String(taskOrName.name || '').trim());
  }
  return REDLINE_NAME_RE.test(String(taskOrName).trim());
}

export function isDaemonIdleAfterHours(daemon, meta) {
  if (!daemon) return false;
  const st = String(daemon.status || '').trim();
  if (IDLE_STATUSES.has(st)) return true;
  if (DOWN_STATUSES.has(st)) {
    const wd = String(daemon.watchdog || '').trim().toUpperCase();
    const inSession = typeof meta?.in_session === 'boolean' ? meta.in_session : null;
    const isIntraday = Boolean(daemon.session_bound) || SESSION_BOUND_DAEMONS.has(String(daemon.name || '').trim());
    return wd === 'IDLE' || (inSession === false && isIntraday);
  }
  return false;
}

export function getPostCloseFailedSteps(metaOrPostclose) {
  const pc = metaOrPostclose?.postclose_steps || metaOrPostclose;
  if (!pc || !Array.isArray(pc.steps)) return [];
  return pc.steps
    .filter((s) => s && ['failed', 'fail', 'error'].includes(String(s.status || '').toLowerCase()))
    .map((s) => String(s.name || s.id || '').trim()).filter(Boolean);
}

export function formatAge(ageSeconds) {
  if (ageSeconds === null || ageSeconds === undefined || ageSeconds === '') return '—';
  const n = Number(ageSeconds);
  if (!Number.isFinite(n) || n < 0) return '—';
  const sec = Math.floor(n);
  if (sec < 60) return `${sec}s 前`;
  if (sec < 3600) {
    const m = Math.floor(sec / 60), r = sec % 60;
    return r ? `${m}m ${r}s 前` : `${m}m 前`;
  }
  if (sec < 86400) {
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60);
    return m ? `${h}h ${m}m 前` : `${h}h 前`;
  }
  return `${Math.floor(sec / 86400)}d 前`;
}

export function diffBeats(prevBeats, nextBeats) {
  const prev = (prevBeats && typeof prevBeats === 'object') ? prevBeats : null;
  const next = (nextBeats && typeof nextBeats === 'object') ? nextBeats : {};
  const hasPrev = Boolean(prev && Object.keys(prev).length > 0);
  const changedIds = [], freshIds = [], staleIds = [], updated = {};

  for (const [nodeId, cur] of Object.entries(next)) {
    if (!cur || typeof cur !== 'object') continue;
    updated[nodeId] = cur;
    if (cur.fresh === true) freshIds.push(nodeId);
    else if (cur.fresh === false) staleIds.push(nodeId);
    if (!hasPrev) continue;
    const ts = cur.beat_ts;
    if (ts !== null && ts !== undefined && ts !== '' && (!prev[nodeId] || prev[nodeId].beat_ts !== ts)) {
      changedIds.push(nodeId);
    }
  }
  return { changedIds, freshIds, staleIds, updated };
}

export function isMotionReduced() {
  if (typeof document !== 'undefined' && document.documentElement?.getAttribute('data-userfx') === 'off') return true;
  const mm = typeof window !== 'undefined' ? window.matchMedia : null;
  if (typeof mm === 'function') {
    try {
      if (mm.call(window, '(prefers-reduced-motion: reduce)').matches) return true;
    } catch (e) { /* ignore */ }
  }
  return false;
}

export function createPulseController({ api, isDead, onBeats, onOpsMtimeChanged, onStateChange, intervalMs = 5000 }) {
  let timer = null, inFlight = false, userToggled = false, prevBeats = null, lastOpsMtime = null;
  const state = { pulseOn: false, inSession: false, isTradingDay: false, lastTs: '', beats: {}, error: '' };
  const emitState = () => { if (onStateChange) onStateChange({ ...state }); };

  function start() {
    if (timer) return;
    state.pulseOn = true;
    timer = setInterval(() => {
      if (isDead && isDead()) { stop(); return; }
      pollOnce({ autoStartIfSession: false }).catch(() => {});
    }, intervalMs);
    emitState();
  }

  function stop() {
    if (timer) { clearInterval(timer); timer = null; }
    state.pulseOn = false;
    emitState();
  }

  function toggle() {
    userToggled = true;
    if (state.pulseOn) stop();
    else { start(); pollOnce({ autoStartIfSession: false }).catch(() => {}); }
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
      const nextBeats = (res.beats && typeof res.beats === 'object') ? res.beats : {};
      const diff = diffBeats(prevBeats, nextBeats);
      prevBeats = nextBeats;
      Object.assign(state, {
        error: '', inSession: Boolean(res.in_session), isTradingDay: Boolean(res.is_trading_day),
        lastTs: res.ts || '', beats: nextBeats,
      });
      if (onBeats) onBeats(res, diff);

      const mtime = res.ops_mtime;
      if (lastOpsMtime !== null && mtime != null && mtime !== lastOpsMtime) {
        lastOpsMtime = mtime;
        if (onOpsMtimeChanged) onOpsMtimeChanged(mtime);
      } else if (mtime != null) lastOpsMtime = mtime;

      if (autoStartIfSession && state.inSession && !userToggled && !isMotionReduced() && !state.pulseOn) start();
      else emitState();
      return res;
    } catch (err) {
      if (isDead && isDead()) return null;
      state.error = String(err?.message || err);
      emitState();
      return null;
    } finally {
      inFlight = false;
    }
  }

  function destroy() {
    if (timer) { clearInterval(timer); timer = null; }
    state.pulseOn = false;
    prevBeats = null;
    lastOpsMtime = null;
  }

  return { getState: () => ({ ...state }), pollOnce, start, stop, toggle, destroy };
}
