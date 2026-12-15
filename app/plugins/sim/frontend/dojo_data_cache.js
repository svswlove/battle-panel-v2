// 模拟道场 · 原生 kline v2 数据适配器（同构 createDataCache 接口，盲测态零剧透拦截）
import { fmtDate, numOrNull } from './helpers.js';

const enc = (v) => encodeURIComponent(String(v == null ? '' : v));
const normCode = (c) => String(c == null ? '' : c).trim().toUpperCase();
const isRealCode = (c) => /^\d{6}\.(SH|SZ|BJ)$/.test(normCode(c));
const isStock6 = (c) => {
  const m = /^(\d{6})\.(SH|SZ|BJ)$/.exec(normCode(c));
  if (!m) return false;
  if (m[2] === 'SH') return /^(60\d{4}|68[89]\d{3})$/.test(m[1]);
  if (m[2] === 'SZ') return /^(00\d{4}|30\d{4})$/.test(m[1]);
  return /^(4\d{5}|8\d{5}|92\d{4})$/.test(m[1]) && !/^899/.test(m[1]);
};

function defaultSlots() {
  const out = [];
  const p2 = (n) => (n < 10 ? '0' + n : String(n));
  for (let m = 570; m <= 690; m += 1) out.push(p2(Math.floor(m / 60)) + ':' + p2(m % 60));
  for (let m = 781; m <= 900; m += 1) out.push(p2(Math.floor(m / 60)) + ':' + p2(m % 60));
  return out;
}

export function mergeDojoTrades(klineTrades, intraTrades, intraDate) {
  const out = [];
  const seen = new Set();
  (Array.isArray(intraTrades) ? intraTrades : []).forEach((tr) => {
    if (!tr) return;
    const id = tr.exec_id || ('i:' + tr.t + ':' + tr.side + ':' + tr.price);
    seen.add(id);
    out.push({ date: intraDate || '', t: tr.t, side: tr.side, price: tr.price, qty: tr.qty, mode: 'paper' });
  });
  (Array.isArray(klineTrades) ? klineTrades : []).forEach((tr) => {
    if (!tr) return;
    const id = tr.exec_id || ('k:' + tr.t + ':' + tr.side + ':' + tr.price);
    if (seen.has(id)) return;
    seen.add(id);
    out.push({ date: String(tr.t || '').replace(/\D/g, '').slice(0, 8), t: tr.t, side: tr.side, price: tr.price, qty: tr.qty, mode: 'paper' });
  });
  return out;
}

export function buildDojoOverlays(session, blindActive) {
  const isIntra = Boolean(session && (session.train_view === 'intraday' || session.t_plus_zero));
  const tStr = String((session && session.sim_time) || '15:00').slice(0, 5);
  const realDate = session && (session.trade_date || (session.real_info && session.real_info.current_date));
  const badge = blindActive
    ? (isIntra
      ? ('双盲分时 · T+0 · ' + tStr)
      : (session.unlimited
        ? ('双盲 · Day ' + (session.day_index || 1))
        : ('双盲 · Day ' + (session.day_index || 1) + '/' + (session.total_days || 120))))
    : ((session.revealed ? '已揭晓 · ' : (isIntra ? '分时 T+0 · ' : '自由 · ')) + fmtDate(realDate) + (isIntra ? (' ' + tStr) : ''));
  const meta = {
    name: session.display_name || '盲测标的',
    code: blindActive ? '' : (session.display_code || ''),
    badge,
    price: session.last_price,
    pct: session.day_change_pct,
  };
  const pos = session.position || null;
  const tc = session.t_cost || null;
  const t0 = Boolean(session.t_plus_zero || isIntra);
  let costOverlay = null;
  if (tc && tc.enabled && numOrNull(tc.effective_cost) > 0) {
    const qty = (pos && pos.qty) || tc.cur_qty || 0;
    const avail = t0 ? qty : ((pos && pos.available_qty != null) ? pos.available_qty : qty);
    costOverlay = { price: Number(tc.effective_cost), qty, availableQty: avail, label: '做T成本' };
  } else if (pos && pos.qty > 0 && numOrNull(pos.avg_cost) > 0) {
    const avail = t0 ? pos.qty : (pos.available_qty != null ? pos.available_qty : pos.qty);
    costOverlay = { price: Number(pos.avg_cost), qty: pos.qty, availableQty: avail, label: '成本' };
  }
  const extraLines = [];
  if (tc && tc.enabled && numOrNull(tc.init_cost) > 0 && tc.init_cost !== tc.effective_cost) {
    extraLines.push({ id: 't_init_cost', kind: 'alert', price: Number(tc.init_cost), label: '底仓原价 ' + Number(tc.init_cost).toFixed(2) });
  }
  const activeConds = (session.cond_orders || []).filter((c) => String(c.status || 'ACTIVE').toUpperCase() === 'ACTIVE' && numOrNull(c.trigger_price) > 0);
  activeConds.forEach((c) => {
    const isTp = c.type === 'take_profit' || c.type === 'breakout_buy';
    extraLines.push({ id: 'dcond:' + c.cond_id, kind: 'tpsl', condType: c.type, side: isTp ? 'tp' : 'sl', price: Number(c.trigger_price), label: (isTp ? '止盈 ' : '止损 ') + Number(c.trigger_price).toFixed(2) });
  });
  return { meta, costOverlay, extraLines };
}

export function buildDojoMistakePayload(uid, rv) {
  const topRank = (rv && Array.isArray(rv.ranking) && rv.ranking[0]) || null;
  const code = (rv && rv.ts_code) || (topRank && topRank.ts_code) || '';
  if (!code) return null;
  const bench = (rv && rv.benchmarks) || {};
  const sum = (rv && rv.summary) || {};
  return {
    source_uid: uid || '',
    source_mode: 'dojo_run',
    ts_code: code,
    name: (rv && rv.name) || (topRank && topRank.name) || '',
    entry_date: (rv && rv.start_date) || '',
    exit_date: (rv && (rv.current_date || rv.end_date)) || '',
    pnl_pct: numOrNull(bench.user_return_pct ?? (rv && rv.return_pct)) || 0,
    r_multiple: numOrNull(sum.avg_r),
    mistake_tags: [rv && rv.quadrant ? rv.quadrant : '道场复盘', rv && rv.grade ? ('评级' + rv.grade) : '复盘'],
    note: (rv && rv.diagnosis) || '来自 K 线训练道场',
  };
}

export function createDojoDataCache(getState, ctxApi) {
  const cache = new Map();
  const inflight = new Map();
  const scopes = new Map();
  let hits = 0;
  let misses = 0;
  const stateOf = () => (typeof getState === 'function' ? (getState() || {}) : {});
  const realCodeOf = (code) => { const rc = normCode(stateOf().realCode || code); return isRealCode(rc) ? rc : ''; };

  function abortScope(scope) {
    const set = scopes.get(scope);
    if (!set) return;
    scopes.delete(scope);
    set.forEach((ctrl) => { try { ctrl.abort(); } catch (e) {} });
  }

  async function fetchJson(url, signal) {
    if (typeof fetch !== 'function' && ctxApi && typeof ctxApi.get === 'function') {
      return ctxApi.get(url, signal ? { signal } : undefined);
    }
    const res = await fetch(url, signal ? { cache: 'no-store', signal } : { cache: 'no-store' });
    if (!res.ok) {
      let detail = 'HTTP ' + res.status;
      try { const ej = await res.json(); if (ej && (ej.detail || ej.error || ej.unavailable_reason)) detail = String(ej.detail || ej.error || ej.unavailable_reason); } catch (e) {}
      const err = new Error(detail); err.status = res.status; throw err;
    }
    return res.json();
  }

  function runCached(key, loader, opts) {
    const o = opts || {};
    if (!o.force && !o.softLive && cache.has(key)) { hits += 1; return Promise.resolve(cache.get(key)); }
    if (!o.force && !o.softLive && inflight.has(key)) return inflight.get(key);
    misses += 1;
    const ctrl = (typeof AbortController === 'function') ? new AbortController() : null;
    if (o.scope && ctrl) { if (!scopes.has(o.scope)) scopes.set(o.scope, new Set()); scopes.get(o.scope).add(ctrl); }
    const p = Promise.resolve().then(() => loader(ctrl ? ctrl.signal : undefined))
      .then((val) => { if (val !== undefined) cache.set(key, val); return val; })
      .finally(() => {
        if (o.scope && ctrl && scopes.has(o.scope)) { scopes.get(o.scope).delete(ctrl); if (!scopes.get(o.scope).size) scopes.delete(o.scope); }
        if (inflight.get(key) === p) inflight.delete(key);
      });
    inflight.set(key, p);
    return p;
  }

  function getCandle(code, period, opts) {
    const o = opts || {}, p = String(period || 'd').toLowerCase(), st = stateOf();
    if (o.before || !st.uid) return Promise.resolve({ ok: true, version: 'kline-2', code: normCode(code), period: p, bars: [], count: 0, boards: [] });
    const lim = Math.max(300, Math.min(500, Number(o.limit) || 300));
    const incPost = (st.revealed && st.includePostReveal !== false) ? 1 : 0;
    const key = ['candle', st.uid, p, lim, incPost].join('|');
    const url = '/api/p/sim/dojo/' + enc(st.uid) + '/kline?period=' + enc(p) + '&limit=' + lim + '&include_post_reveal=' + incPost;
    return runCached(key, async (sig) => {
      const data = await fetchJson(url, sig);
      if (data && typeof data === 'object' && st.blindActive) data.boards = [];
      if (typeof st.onData === 'function') st.onData('kline', data);
      return data;
    }, o);
  }

  function getIntraday(code, opts) {
    const st = stateOf();
    if (!st.uid) return Promise.resolve({ ok: false, points: [], auction: [], session: { slots: defaultSlots() }, pre_close: null, prev_close: null });
    return runCached('intraday|' + st.uid, async (sig) => {
      const data = await fetchJson('/api/p/sim/dojo/' + enc(st.uid) + '/intraday', sig);
      if (data && typeof data === 'object') {
        const pre = data.pre_close ?? data.prev_close;
        if (pre != null) { data.pre_close = pre; data.prev_close = pre; }
        // 原样无损透传后端 09:15-09:25 集合竞价数据给 kline v2 chart_intraday.js
        if (!Array.isArray(data.auction)) data.auction = [];
      }
      if (typeof st.onData === 'function') st.onData('intraday', data);
      return data;
    }, opts);
  }

  const blindGate = (fallback, fn) => (...args) => (stateOf().blindActive ? Promise.resolve(fallback) : fn(...args));
  const invalidate = () => { cache.clear(); };
  const invalidateLive = () => { Array.from(cache.keys()).forEach((k) => { if (k.startsWith('candle|') || k.startsWith('intraday|')) cache.delete(k); }); };

  return {
    getCandle,
    hasCandle: (c, p, o) => { const st = stateOf(); return !!(st.uid && cache.has(['candle', st.uid, String(p || 'd').toLowerCase(), Math.max(300, Math.min(500, Number((o && o.limit) || 300))), (st.revealed && st.includePostReveal !== false) ? 1 : 0].join('|'))); },
    getCandleMore: (c, p, before, o) => getCandle(c, p, Object.assign({}, o, { before })),
    getIntraday,
    getIntradayMulti: () => Promise.resolve({ ok: false, days: [], notice: '道场模式仅提供当日同步分时' }),
    getVolBaseline: () => Promise.resolve(null),
    getQuote5: () => Promise.resolve(null),
    getVolumeProfile: () => Promise.resolve(null),
    getVolumeTicks: () => Promise.resolve(null),
    getF10: blindGate(null, (c, o) => { const rc = realCodeOf(c); return rc ? runCached('f10|' + rc, (sig) => fetchJson('/api/f10_brief/' + enc(rc), sig), o) : Promise.resolve(null); }),
    getScore: blindGate(null, (c, o) => {
      const rc = realCodeOf(c); if (!isStock6(rc)) return Promise.resolve(null);
      const c6 = rc.slice(0, 6);
      return runCached('score|' + c6, async (sig) => { const d = await fetchJson('/api/p/score/hints_map?codes=' + enc(c6), sig); return (d && d.available && d.map && d.map[c6]) ? { available: true, hit: d.map[c6], card: (d.cards && d.cards[c6]) || null, asof: d.asof || '' } : null; }, o);
    }),
    getDna: blindGate(null, (c, o) => { const rc = realCodeOf(c); const i5 = (o && (o.include5m || o.include_5m)) ? 1 : 0; return isStock6(rc) ? runCached('dna|' + rc + '|' + i5, (sig) => fetchJson('/api/p/kline/dna/' + enc(rc) + '?include_5m=' + i5, sig), o) : Promise.resolve(null); }),
    getXdxr: blindGate([], (c, o) => { const rc = realCodeOf(c); return rc ? runCached('xdxr|' + rc, (sig) => fetchJson('/api/kline/' + enc(rc) + '/xdxr', sig), o) : Promise.resolve([]); }),
    getBg: blindGate(null, (c, lv, o) => { const rc = realCodeOf(c); return rc ? runCached('bg|' + rc + '|' + (lv || 'l2'), (sig) => fetchJson('/api/kline_bg/' + enc(rc) + '?mode=' + enc(lv || 'l2'), sig), o) : Promise.resolve(null); }),
    getBatchScores: () => Promise.resolve({ available: false, map: {}, cards: {}, asof: '' }),
    getBatchQuotes: () => Promise.resolve({}),
    getTrades: () => Promise.resolve({ points: [], cost: { paper: null, live: null } }),
    prefetchNeighbors: () => {},
    prefetchAround: () => {},
    invalidate,
    invalidateLive,
    clearCode: invalidate,
    abortScope,
    stats: () => ({ size: cache.size, maxEntries: 64, inflight: inflight.size, hits, misses }),
  };
}
