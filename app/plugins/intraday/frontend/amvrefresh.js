// 盘中 · AMV 按需刷新判定与编排（零 IO / 零 DOM / 零外部 import）
export const GAP_MS = 60000;
export const TICK_MS = 20000;
export const AUCTION_WINDOWS = [[570, 690], [780, 900]];

const pad2 = (n) => (n < 10 ? '0' : '') + n;
export const dayStr = (d) => d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
export const hhmmStr = (d) => pad2(d.getHours()) + ':' + pad2(d.getMinutes());

export function inContinuousAuction(now) {
  const d = (now instanceof Date) ? now : new Date();
  const wd = d.getDay();
  if (wd === 0 || wd === 6) return false;
  const m = d.getHours() * 60 + d.getMinutes();
  return AUCTION_WINDOWS.some(([a, b]) => m >= a && m < b);
}

export function fileDay(lv) {
  const meta = (lv && lv.meta) || {};
  const raw = String((lv && (lv.trade_date || lv.tick_date)) || meta.trade_date || '').trim();
  return (raw || String((lv && lv.asof) || meta.generated_at || '')).slice(0, 10);
}

function isSimReplayNow() {
  try {
    const sh = typeof globalThis !== 'undefined' ? globalThis.__v2SimShell : null;
    return !!(sh && typeof sh.isReplay === 'function' && sh.isReplay());
  } catch (e) { return false; }
}

export function planRefresh(opt) {
  const o = opt || {};
  const now = (o.now instanceof Date) ? o.now : new Date();
  if (o.replay === true || (o.replay !== false && isSimReplayNow())) return { act: false, why: 'sim-replay' };
  if (o.alive === false) return { act: false, why: 'unmounted' };
  if (o.loading) return { act: false, why: 'loading' };
  if (o.visible === false) return { act: false, why: 'hidden' };
  if (!inContinuousAuction(now)) return { act: false, why: 'off-session' };
  const last = Number(o.lastPostAt) || 0;
  if (last && (now.getTime() - last) < GAP_MS) return { act: false, why: 'throttled' };
  const fd = fileDay(o.lv);
  return { act: true, why: fd && fd === dayStr(now) ? 'tick' : 'stale-file' };
}

export function refreshNote(res, now) {
  if (res && res.ok) return '';
  const t = hhmmStr((now instanceof Date) ? now : new Date());
  const why = (res && (res.detail || res.reason || res.status)) || '无响应';
  return '刷新失败 ' + t + '（' + String(why) + '）';
}

export function createRefresher(o) {
  const opt = o || {}, api = opt.api || {};
  const nowOf = typeof opt.now === 'function' ? opt.now : () => new Date();
  const stateOf = typeof opt.state === 'function' ? opt.state : () => ({});
  let lastPostAt = 0, busy = false, note = '';

  async function tick() {
    const s = stateOf() || {};
    const plan = planRefresh({
      now: nowOf(), alive: s.alive, loading: s.loading || busy,
      visible: s.visible, replay: s.replay, lastPostAt, lv: s.lv,
    });
    if (!plan.act) return { act: false, why: plan.why };
    if (typeof api.post !== 'function') return { act: false, why: 'no-post-api' };
    lastPostAt = nowOf().getTime();
    busy = true;
    let res = null;
    try { res = await api.post('/api/amv_refresh'); }
    catch (e) { res = { ok: false, detail: String((e && e.message) || e) }; }
    try {
      if (res && res.ok) {
        let doc = null;
        try { doc = await api.get('/api/p/amv/live'); } catch (e) { doc = null; }
        if (doc && typeof doc === 'object') {
          note = '';
          if (typeof opt.onAmv === 'function') opt.onAmv(doc);
        } else {
          note = refreshNote({ ok: false, detail: 'amv_live.json 读取失败' }, nowOf());
        }
      } else {
        note = refreshNote(res, nowOf());
      }
    } finally { busy = false; }
    if (typeof opt.onNote === 'function') opt.onNote(note);
    return { act: true, why: plan.why, ok: !!(res && res.ok), note };
  }

  return { tick, note: () => note, lastPostAt: () => lastPostAt };
}
