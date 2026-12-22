// app/plugins/agent_arena/frontend/spectate_animator.js · 双钟解耦追帧流逝播放器 + 回放只读快照缓存（零切页转圈）
import { bubbleKey } from './spectate_multi_bubbles.js?v=0.9.2';

export const PACE_FRAME_MS = { slow: 260, normal: 165, fast: 55 };

const DAY_STATIC_RE = /^\/api\/(?:p\/sector\/(?:catalog|tree|manifest|rank_recent)|f10_brief\/|kline\/[^/]+\/xdxr|p\/score\/)/;
const SKIP_CACHE_RE = /^\/api\/(?:p\/agent_arena\/|p\/sim\/|health\b)/;

function pad2(n) {
  return n < 10 ? `0${n}` : String(n);
}

export function hmsToMin(hms) {
  const s = String(hms || '08:30:00').trim();
  const parts = s.split(':');
  const h = Number(parts[0]);
  const m = Number(parts[1]);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return 510;
  return h * 60 + m;
}

export function minToHms(mins) {
  const clamped = Math.max(0, Math.min(1439, Math.round(mins)));
  return `${pad2(Math.floor(clamped / 60))}:${pad2(clamped % 60)}:00`;
}

export function buildEvolutionFrames(fromHms, toHms, pace = 'normal') {
  const m0 = hmsToMin(fromHms);
  const m1 = hmsToMin(toHms);
  const targetStr = String(toHms || '').length === 5 ? `${toHms}:00` : minToHms(m1);
  if (m1 <= m0) return [targetStr];

  const raw = [];
  for (const preM of [555, 560, 565, 570]) {
    if (preM > m0 && preM <= m1) raw.push(preM);
  }
  if (m1 > 570) {
    const amStart = Math.max(571, m0 + 1);
    const amEnd = Math.min(690, m1);
    for (let m = amStart; m <= amEnd; m += 1) raw.push(m);
  }
  if (m1 > 780) {
    const pmStart = Math.max(781, m0 + 1);
    const pmEnd = Math.min(900, m1);
    for (let m = pmStart; m <= pmEnd; m += 1) raw.push(m);
  }
  if (!raw.length || raw[raw.length - 1] !== m1) raw.push(m1);

  const total = raw.length;
  let stride = 1;
  if (pace === 'fast') stride = total > 45 ? 6 : 3;
  else if (pace === 'slow') stride = total > 60 ? 3 : (total > 32 ? 2 : 1);
  else stride = total > 55 ? 4 : (total > 24 ? 2 : 1);

  if (stride <= 1) return raw.map(minToHms);
  const milestones = new Set([565, 570, 690, m1]);
  const picked = [];
  for (let i = 0; i < raw.length; i += 1) {
    const m = raw[i];
    if (milestones.has(m) || (i + 1) % stride === 0) picked.push(minToHms(m));
  }
  if (!picked.length || picked[picked.length - 1] !== targetStr) picked.push(targetStr);
  return picked;
}

export function createSpectateSnapshotCache({ maxEntries = 180 } = {}) {
  const lru = new Map();
  const inflight = new Map();
  let warmedDayKey = '';
  let warmedClockKey = '';

  function resolveKey(rawUrl, init, baseOrigin, sess, explicitTime) {
    const method = String(init?.method || (typeof rawUrl === 'object' && rawUrl?.method) || 'GET').toUpperCase();
    if (method !== 'GET' || !sess?.session_id || !sess?.as_of_date) return null;
    const urlStr = typeof rawUrl === 'string' ? rawUrl : (rawUrl instanceof URL ? rawUrl.href : (typeof rawUrl?.url === 'string' ? rawUrl.url : ''));
    if (!urlStr) return null;
    try {
      const u = new URL(urlStr, baseOrigin || 'http://localhost');
      if (baseOrigin && u.origin !== baseOrigin) return null;
      const p = u.pathname || '';
      if (!p.startsWith('/api/') || SKIP_CACHE_RE.test(p)) return null;
      if (u.searchParams.get('refresh') === '1' || u.searchParams.get('force') === '1') return null;
      const pq = p + (u.search || '');
      const sid = sess.session_id, d8 = sess.as_of_date, rev = sess.reveal ? 1 : 0;
      if (DAY_STATIC_RE.test(p)) return `D|${sid}|${d8}|${rev}|${pq}`;
      const tm = String(explicitTime || sess.as_of_time || '09:30:00');
      return `M|${sid}|${d8}|${tm}|${rev}|${pq}`;
    } catch {
      return null;
    }
  }

  function makeResp(entry) {
    return new Response(entry.bodyText, {
      status: entry.status,
      headers: { 'Content-Type': entry.contentType || 'application/json' },
    });
  }

  function wrapFetch(input, init, baseOrigin, sess, explicitTime, doFetch) {
    const key = resolveKey(input, init, baseOrigin, sess, explicitTime);
    if (!key) return doFetch();
    if (lru.has(key)) {
      const hit = lru.get(key);
      lru.delete(key);
      lru.set(key, hit);
      return Promise.resolve(makeResp(hit));
    }
    if (inflight.has(key)) {
      return inflight.get(key).then((entry) => (entry ? makeResp(entry) : doFetch()));
    }
    const p = Promise.resolve(doFetch()).then(async (res) => {
      if (!res?.ok) return { passthrough: res };
      const ct = res.headers?.get?.('content-type') || 'application/json';
      if (!ct.includes('json')) return { passthrough: res };
      const bodyText = await res.text();
      const entry = { status: res.status || 200, contentType: ct, bodyText };
      lru.delete(key);
      lru.set(key, entry);
      while (lru.size > maxEntries) lru.delete(lru.keys().next().value);
      return { entry };
    }).finally(() => {
      inflight.delete(key);
    });
    inflight.set(key, p.then((r) => r?.entry || null).catch(() => null));
    return p.then((r) => (r?.entry ? makeResp(r.entry) : r.passthrough));
  }

  function warmCoreEndpoints(win, sess) {
    if (!win?.fetch || !sess?.session_id || !sess?.as_of_date) return;
    const dayKey = `${sess.session_id}|${sess.as_of_date}|${sess.reveal ? 1 : 0}`;
    const clockKey = `${dayKey}|${sess.as_of_time || ''}`;
    const urls = [];
    if (warmedDayKey !== dayKey) {
      warmedDayKey = dayKey;
      urls.push('/api/p/sector/catalog', '/api/p/sector/rank_recent?level=L2&days=80');
    }
    if (warmedClockKey !== clockKey) {
      warmedClockKey = clockKey;
      urls.push('/api/p/sector/board_flow?period=3&level=L2', '/api/p/amv/live', '/api/panic', '/api/intraday.json');
    }
    if (!urls.length) return;
    const run = () => Promise.allSettled(urls.map((u) => win.fetch(u, { headers: { Accept: 'application/json' } })));
    if (typeof win.__v2ShellRunSilent === 'function') void win.__v2ShellRunSilent(run);
    else void run();
  }

  function clear() {
    lru.clear();
    inflight.clear();
    warmedDayKey = '';
    warmedClockKey = '';
  }

  return { wrapFetch, warmCoreEndpoints, clear, size: () => lru.size };
}

export function createSpectateAnimator(opts = {}) {
  const {
    win,
    setTimer = (fn, ms) => setTimeout(fn, ms),
    clearTimer = (id) => clearTimeout(id),
    frameMsOverride = null,
    onFrame,
    onSettle,
    onReleaseItems,
  } = opts;

  let displaySess = null;
  let targetSess = null;
  let frames = [];
  let timerId = null;
  let paused = false;
  let pace = 'normal';
  const queuedBubbles = [];
  const queuedFeeds = [];
  const queuedNews = [];

  function stopTimer() {
    if (timerId !== null) {
      clearTimer(timerId);
      timerId = null;
    }
  }

  function hmOf(raw) {
    const s = String(raw || '').trim();
    return s.length >= 5 ? s.slice(0, 5) : '';
  }

  function releaseDueItems(curDate8, curHms, flushAll = false) {
    const curHm = hmOf(curHms) || '15:00';
    const popDue = (arr, timeGetter) => {
      if (!arr.length) return [];
      if (flushAll) return arr.splice(0, arr.length);
      const due = [], keep = [];
      for (const it of arr) {
        const itDate = String(it?.trade_date || '').replace(/\D/g, '').slice(0, 8);
        const itHm = hmOf(timeGetter(it));
        if (!itHm || (itDate && curDate8 && itDate < curDate8) || ((!itDate || itDate === curDate8) && itHm <= curHm)) {
          due.push(it);
        } else {
          keep.push(it);
        }
      }
      arr.length = 0;
      arr.push(...keep);
      return due;
    };

    const b = popDue(queuedBubbles, (x) => x?.sim_time);
    const f = popDue(queuedFeeds, (x) => x?.sim_time);
    const n = popDue(queuedNews, (x) => x?.time);
    if (b.length || f.length || n.length) {
      onReleaseItems?.({ bubbles: b, feeds: f, news: n });
    }
  }

  function frameDelayMs() {
    if (typeof frameMsOverride === 'number' && frameMsOverride >= 0) return frameMsOverride;
    const base = PACE_FRAME_MS[pace] || PACE_FRAME_MS.normal;
    return frames.length > 22 ? Math.max(45, Math.round(base * 0.72)) : base;
  }

  function stepFrame() {
    timerId = null;
    if (paused || !targetSess) return;
    if (!frames.length) {
      displaySess = { ...targetSess };
      releaseDueItems(displaySess.as_of_date, displaySess.as_of_time, true);
      onSettle?.(displaySess);
      return;
    }
    const nextHms = frames.shift();
    const isLast = frames.length === 0;
    const nextDisp = isLast
      ? { ...targetSess }
      : {
          ...(displaySess || targetSess),
          ...targetSess,
          as_of_time: nextHms,
          sim_time: nextHms,
          reveal: false,
          revealed: false,
        };
    displaySess = nextDisp;
    const hm = hmOf(nextHms);
    if (!isLast) {
      onFrame?.(nextDisp, targetSess);
      try { win?.__v2KlineTween?.tickFrame?.(nextDisp.as_of_date, hm, targetSess); } catch {}
      try { win?.__v2IntradayTween?.tickFrame?.(nextDisp.as_of_date, hm, targetSess); } catch {}
      releaseDueItems(nextDisp.as_of_date, nextHms, false);
      armNext();
    } else {
      releaseDueItems(nextDisp.as_of_date, nextHms, true);
      onSettle?.(nextDisp);
    }
  }

  function armNext() {
    if (timerId !== null || paused || !frames.length) return;
    const ms = frameDelayMs();
    if (ms === 0) {
      while (!paused && frames.length) stepFrame();
      return;
    }
    timerId = setTimer(stepFrame, ms);
  }

  function enqueuePayload({ bubbles, feeds, news }) {
    if (Array.isArray(feeds)) {
      for (const f of feeds) if (f && !queuedFeeds.some((x) => x.seq === f.seq)) queuedFeeds.push(f);
    }
    if (Array.isArray(bubbles)) {
      for (const b of bubbles) { if (!b) continue; const k = bubbleKey(b); if (!k || !queuedBubbles.some((x) => bubbleKey(x) === k)) queuedBubbles.push(b); }
    }
    if (Array.isArray(news)) {
      for (const nw of news) if (nw) queuedNews.push(nw);
    }
  }

  function ingest(nextSess, items = {}) {
    enqueuePayload(items);
    if (!nextSess || typeof nextSess !== 'object') {
      if (displaySess) releaseDueItems(displaySess.as_of_date, displaySess.as_of_time, false);
      return;
    }
    if (!displaySess) {
      displaySess = { ...nextSess };
      targetSess = { ...nextSess };
      releaseDueItems(displaySess.as_of_date, displaySess.as_of_time, true);
      onSettle?.(displaySess, { initial: true });
      return;
    }

    const crossDay = nextSess.as_of_date !== displaySess.as_of_date || nextSess.session_id !== displaySess.session_id;
    const revealChanged = Boolean(nextSess.reveal) !== Boolean(displaySess.reveal) && Boolean(nextSess.reveal);
    if (crossDay || frameMsOverride === 0) {
      stopTimer();
      frames = [];
      releaseDueItems(displaySess.as_of_date, '15:00:00', true);
      displaySess = { ...nextSess };
      targetSess = { ...nextSess };
      try { win?.__v2KlineTween?.clear?.(); } catch {}
      try { win?.__v2IntradayTween?.clear?.(); } catch {}
      onSettle?.(displaySess, { crossDay });
      return;
    }

    const curHms = displaySess.as_of_time || '08:30:00';
    const tgtHms = nextSess.as_of_time || curHms;
    targetSess = { ...nextSess };

    if (hmsToMin(tgtHms) <= hmsToMin(curHms)) {
      stopTimer();
      frames = [];
      const changed = revealChanged
        || displaySess.equity !== nextSess.equity
        || displaySess.position_count !== nextSess.position_count
        || displaySess.as_of_time !== nextSess.as_of_time;
      displaySess = { ...nextSess };
      releaseDueItems(displaySess.as_of_date, displaySess.as_of_time, true);
      if (changed) onSettle?.(displaySess);
      return;
    }

    try { void win?.__v2KlineTween?.prepareTarget?.(targetSess); } catch {}
    try { void win?.__v2IntradayTween?.prepareTarget?.(targetSess); } catch {}
    releaseDueItems(displaySess.as_of_date, curHms, false);
    frames = buildEvolutionFrames(curHms, tgtHms, pace);
    armNext();
  }

  function setControl(ctrl) {
    if (!ctrl) return;
    if (ctrl.pace) pace = ctrl.pace;
    const wantPause = Boolean(ctrl.paused);
    if (wantPause !== paused) {
      paused = wantPause;
      if (paused) stopTimer();
      else if (frames.length) armNext();
    }
  }

  function reset(initSess = null) {
    stopTimer();
    frames = [];
    queuedBubbles.length = 0;
    queuedFeeds.length = 0;
    queuedNews.length = 0;
    displaySess = initSess ? { ...initSess } : null;
    targetSess = initSess ? { ...initSess } : null;
    try { win?.__v2KlineTween?.clear?.(); } catch {}
    try { win?.__v2IntradayTween?.clear?.(); } catch {}
  }

  return {
    ingest,
    setControl,
    reset,
    isAnimating: () => frames.length > 0 && !paused,
    getDisplaySession: () => (displaySess ? { ...displaySess } : null),
    getTargetSession: () => (targetSess ? { ...targetSess } : null),
  };
}
