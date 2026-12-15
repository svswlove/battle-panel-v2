/**
 * K线 v2 共享内存数据缓存层（纯 ESM，零 DOM，Node 可直接单测）。
 * 有界 LRU + 在途 Promise 去重 + SWR + AbortController 作用域取消 + 交易时段 TTL + 分时量比纯算子。
 */

import { isStockCode, isTiIndex } from './store.js?v=0.9.72';

export const SLOT_N = 241;

function finite(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}
function pad2(n) { return n < 10 ? '0' + n : String(n); }
function normCodeKey(code) { return String(code || '').trim().toUpperCase(); }
function enc(v) { return encodeURIComponent(String(v == null ? '' : v)); }

/** 标准 241 分钟槽位（09:30–11:30 + 13:01–15:00，跳过 13:00）。 */
export function defaultSlots() {
  const out = [];
  for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m += 1) out.push(pad2(Math.floor(m / 60)) + ':' + pad2(m % 60));
  for (let m = 13 * 60 + 1; m <= 15 * 60; m += 1) out.push(pad2(Math.floor(m / 60)) + ':' + pad2(m % 60));
  return out;
}

/** 本地时间是否处于 A 股交易时段（周一至周五 09:15–11:32 / 12:58–15:05）。 */
export function isTradingHours(now) {
  const d = now instanceof Date ? now : new Date(now == null ? Date.now() : now);
  const wd = d.getDay();
  if (wd === 0 || wd === 6) return false;
  const mins = d.getHours() * 60 + d.getMinutes();
  return (mins >= 555 && mins <= 692) || (mins >= 778 && mins <= 905);
}

/** 较基准同刻量比文案（对齐 indexgrid_calc.js::ratioText）。 */
export function ratioText(todayCum, baseCum) {
  const a = finite(todayCum);
  const b = finite(baseCum);
  return (a === null || b === null || !(b > 0)) ? '—' : ('×' + (a / b).toFixed(2));
}

/** 将单日分时 payload 对齐到 241 槽位并计算累计成交额/成交量。 */
export function buildIntradayVolSeries(payload, opts) {
  const p = (payload && typeof payload === 'object') ? payload : {};
  const optSlots = opts && Array.isArray(opts.slots) && opts.slots.length ? opts.slots : null;
  const slots = (p.session && Array.isArray(p.session.slots) && p.session.slots.length)
    ? p.session.slots.slice() : (optSlots ? optSlots.slice() : defaultSlots());
  const byT = Object.create(null);
  (Array.isArray(p.points) ? p.points : []).forEach((pt) => { if (pt && pt.t) byT[String(pt.t)] = pt; });
  const pre = finite(p.prev_close != null ? p.prev_close : p.pre_close);
  const n = slots.length;
  const close = new Array(n), high = new Array(n), low = new Array(n), pct = new Array(n), avgRaw = new Array(n);
  const amt = new Array(n), vol = new Array(n), cumAmt = new Array(n), cumVol = new Array(n);
  let runAmt = 0; let runVol = 0; let maxAmt = 0; let maxVol = 0; let filled = 0; let lastIdx = -1;
  let lastClose = null; let lastPct = null; let lastCumAmt = null; let lastCumVol = null; let cLo = null; let cHi = null;

  for (let i = 0; i < n; i += 1) {
    const pt = byT[slots[i]];
    const c = pt ? finite(pt.close) : null;
    const h0 = pt ? finite(pt.high ?? pt.h) : null; const l0 = pt ? finite(pt.low ?? pt.l) : null;
    const a = pt ? Math.max(0, finite(pt.amount) || 0) : 0; const v = pt ? Math.max(0, finite(pt.volume) || 0) : 0;
    close[i] = c; high[i] = (h0 !== null && (h0 > 0 || !(c > 0))) ? h0 : c; low[i] = (l0 !== null && (l0 > 0 || !(c > 0))) ? l0 : c; avgRaw[i] = pt ? finite(pt.avg) : null;
    pct[i] = (c !== null && pre !== null && pre > 0) ? (c / pre - 1) * 100 : null;
    amt[i] = a; vol[i] = v; runAmt += a; runVol += v; cumAmt[i] = runAmt; cumVol[i] = runVol;
    if (a > maxAmt) maxAmt = a;
    if (v > maxVol) maxVol = v;
    if (c !== null) {
      filled += 1; lastIdx = i; lastClose = c; lastPct = pct[i]; lastCumAmt = runAmt; lastCumVol = runVol;
      if (cLo === null || c < cLo) cLo = c;
      if (cHi === null || c > cHi) cHi = c;
    }
  }
  const avg = avgRaw.map((a) => (a === null || cLo === null || a < cLo * 0.8 || a > cHi * 1.2 || !(pre > 0)
    ? null : (a / pre - 1) * 100));
  const hasAmount = maxAmt > 0;
  return {
    ok: filled > 0 && pre !== null && pre > 0, date: p.date == null ? '' : String(p.date),
    pre, slots, close, high, low, pct, avg, amt, vol, cumAmt, cumVol,
    cum: hasAmount ? cumAmt : cumVol, unit: hasAmount ? 'amount' : 'volume',
    hasAmount, maxAmt, maxVol, filled, lastIdx, lastClose, lastPct,
    lastCum: hasAmount ? lastCumAmt : lastCumVol, lastCumAmt, lastCumVol,
  };
}

/** 聚合前 N 个交易日同刻累计量均值（排除 todayDate 及之后日期，保持单位对称）。 */
export function avgBaseCum(daysList, todayDate, opts) {
  const arr = Array.isArray(daysList) ? daysList : [];
  if (!arr.length) return null;
  const o = opts || {};
  const today = String(todayDate || '').replace(/\D/g, '').slice(0, 8);
  const maxDays = Math.max(1, Math.min(10, Number(o.maxDays) || 5));
  const prior = arr.filter((d) => {
    if (!d || !Array.isArray(d.points) || !d.points.length) return false;
    const d8 = String(d.date || '').replace(/\D/g, '').slice(0, 8);
    return !!d8 && (!today || d8 < today);
  }).sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const picked = prior.slice(-maxDays);
  if (!picked.length) return null;
  const built = picked.map((d) => buildIntradayVolSeries(d, { slots: o.slots }));
  const n = built[0].slots.length;
  const cumAmt = new Array(n); const cumVol = new Array(n);
  const allHaveAmt = built.every((s) => s.hasAmount);
  for (let i = 0; i < n; i += 1) {
    let sa = 0; let sv = 0; let cnt = 0;
    for (let k = 0; k < built.length; k += 1) {
      if (built[k].cumAmt[i] == null || built[k].cumVol[i] == null) continue;
      sa += built[k].cumAmt[i]; sv += built[k].cumVol[i]; cnt += 1;
    }
    cumAmt[i] = cnt ? sa / cnt : null; cumVol[i] = cnt ? sv / cnt : null;
  }
  return {
    cumAmt, cumVol, cum: allHaveAmt ? cumAmt : cumVol, hasAmount: allHaveAmt,
    unit: allHaveAmt ? 'amount' : 'volume', count: built.length, dates: built.map((s) => s.date),
  };
}

/** 今日累计量 − 基准同刻累计量（内置 maskByClose + amount/volume 对称守卫 + ratioText）。 */
export function computeVolDiff(todaySeries, baseInput) {
  const s = (todaySeries && Array.isArray(todaySeries.close)) ? todaySeries : buildIntradayVolSeries(todaySeries);
  const n = s.close.length;
  const empty = {
    valid: false, unit: s.unit, cum: s.cum, base: null, diff: new Array(n).fill(null), maxAbs: 0,
    lastIdx: s.lastIdx, lastToday: null, lastBase: null, lastDiff: null, ratio: null, ratioText: '—',
  };
  if (!baseInput || s.lastIdx < 0) return empty;
  let todayArr; let baseArr; let unit = s.unit;
  if (Array.isArray(baseInput)) { todayArr = s.cum; baseArr = baseInput; }
  else if (Array.isArray(baseInput.cumAmt) && Array.isArray(baseInput.cumVol)) {
    const useAmt = s.hasAmount && !!baseInput.hasAmount;
    unit = useAmt ? 'amount' : 'volume';
    todayArr = useAmt ? s.cumAmt : s.cumVol;
    baseArr = useAmt ? baseInput.cumAmt : baseInput.cumVol;
  } else if (Array.isArray(baseInput.cum)) { todayArr = s.cum; baseArr = baseInput.cum; }
  else return empty;

  const diff = new Array(n).fill(null);
  let maxAbs = 0; let validCount = 0;
  const lim = Math.min(n, todayArr.length, baseArr.length);
  for (let i = 0; i < lim; i += 1) {
    if (finite(s.close[i]) === null) continue;
    const x = finite(todayArr[i]); const y = finite(baseArr[i]);
    if (x === null || y === null) continue;
    const d = x - y; diff[i] = d;
    if (Math.abs(d) > maxAbs) maxAbs = Math.abs(d);
    validCount += 1;
  }
  const at = s.lastIdx;
  const lastToday = (at >= 0 && at < todayArr.length) ? finite(todayArr[at]) : null;
  const lastBase = (at >= 0 && at < baseArr.length) ? finite(baseArr[at]) : null;
  const lastDiff = (lastToday !== null && lastBase !== null) ? (lastToday - lastBase) : null;
  const ratio = (lastToday !== null && lastBase !== null && lastBase > 0) ? (lastToday / lastBase) : null;
  return {
    valid: validCount > 0, unit, cum: todayArr, base: baseArr, diff, maxAbs,
    lastIdx: at, lastToday, lastBase, lastDiff, ratio, ratioText: ratioText(lastToday, lastBase),
  };
}

function ttlSpec(kind, trading, immutable) {
  if (immutable) return { ttl: 3600000, stale: 7200000 };
  if (kind === 'vol_baseline') return { ttl: 43200000, stale: 86400000 };
  if (kind === 'f10' || kind === 'xdxr') return { ttl: 3600000, stale: 7200000 };
  if (kind === 'score' || kind === 'batch_scores') return { ttl: 300000, stale: 900000 };
  if (kind === 'bg' || kind === 'dna') return { ttl: 600000, stale: 1800000 };
  if (kind === 'tianyan') return trading ? { ttl: 30000, stale: 120000 } : { ttl: 1800000, stale: 3600000 };
  if (kind === 'quote5') return trading ? { ttl: 2000, stale: 8000 } : { ttl: 300000, stale: 900000 };
  if (kind === 'intraday') return trading ? { ttl: 3000, stale: 15000 } : { ttl: 600000, stale: 1800000 };
  if (kind === 'batch_quotes') return trading ? { ttl: 5000, stale: 20000 } : { ttl: 120000, stale: 600000 };
  if (kind === 'vp' || kind === 'ticks') return trading ? { ttl: 10000, stale: 30000 } : { ttl: 600000, stale: 1800000 };
  if (kind === 'trades') return trading ? { ttl: 30000, stale: 120000 } : { ttl: 300000, stale: 900000 };
  if (kind === 'intraday_multi') return trading ? { ttl: 60000, stale: 300000 } : { ttl: 1800000, stale: 3600000 };
  return trading ? { ttl: 15000, stale: 120000 } : { ttl: 300000, stale: 1800000 };
}

function abortErr() { const e = new Error('Aborted'); e.name = 'AbortError'; return e; }

export function createDataCache(fetchFn, cfg) {
  const c = cfg || {};
  const maxEntries = Math.max(16, Number(c.maxEntries) || 180);
  const nowFn = typeof c.now === 'function' ? c.now : () => Date.now();
  const tradingFn = typeof c.isTrading === 'function' ? c.isTrading : (t) => isTradingHours(t);
  const getFetch = () => fetchFn || (typeof fetch === 'function' ? fetch : null);
  const lru = new Map();
  const inflight = new Map();
  const scopes = new Map();
  let hits = 0; let misses = 0;

  function lruGet(key) {
    if (!lru.has(key)) return null;
    const entry = lru.get(key); lru.delete(key); lru.set(key, entry);
    return entry;
  }
  function lruPut(key, entry) {
    if (lru.has(key)) lru.delete(key);
    lru.set(key, entry);
    while (lru.size > maxEntries) lru.delete(lru.keys().next().value);
  }
  function trackScope(scope, ctrl) {
    if (!scope || !ctrl) return () => {};
    if (!scopes.has(scope)) scopes.set(scope, new Set());
    const set = scopes.get(scope); set.add(ctrl);
    return () => { set.delete(ctrl); if (!set.size) scopes.delete(scope); };
  }
  function abortScope(scope) {
    const set = scopes.get(scope);
    if (!set) return;
    scopes.delete(scope);
    set.forEach((ctrl) => { try { ctrl.abort(); } catch (e) { /* 忽略 */ } });
  }
  async function fetchJson(url, signal) {
    const f = getFetch();
    if (!f) throw new Error('fetch unavailable');
    const r = await f(url, signal ? { cache: 'no-store', signal } : { cache: 'no-store' });
    if (!r.ok) {
      let detail = 'HTTP ' + r.status;
      try { const ej = await r.json(); if (ej && (ej.detail || ej.unavailable_reason)) detail = String(ej.detail || ej.unavailable_reason); } catch (e) { /* 保留 */ }
      const err = new Error(detail); err.status = r.status; throw err;
    }
    return r.json();
  }
  function attachSignal(promise, signal, onCancel) {
    if (!signal) return promise;
    if (signal.aborted) { if (onCancel) onCancel(); return Promise.reject(abortErr()); }
    return new Promise((resolve, reject) => {
      const onAbort = () => { if (onCancel) onCancel(); reject(abortErr()); };
      signal.addEventListener('abort', onAbort, { once: true });
      promise.then(
        (v) => { signal.removeEventListener('abort', onAbort); resolve(v); },
        (e) => { signal.removeEventListener('abort', onAbort); reject(e); },
      );
    });
  }
  function startFetch(key, codeTag, ttl, staleTtl, loader, opts) {
    const o = opts || {};
    let rec = (!o.force && !o.softLive) ? inflight.get(key) : null;
    if (!rec) {
      const ctrl = (typeof AbortController === 'function') ? new AbortController() : null;
      const untrack = trackScope(o.scope, ctrl);
      const entry = { ctrl, waiters: 0, promise: null };
      let rawP;
      try { rawP = Promise.resolve(loader(ctrl ? ctrl.signal : undefined)); } catch (e) { rawP = Promise.reject(e); }
      entry.promise = rawP
        .then((val) => { if (val !== undefined) lruPut(key, { value: val, at: nowFn(), ttl, stale: staleTtl, code: codeTag }); return val; })
        .finally(() => { untrack(); if (inflight.get(key) === entry) inflight.delete(key); });
      inflight.set(key, entry);
      rec = entry;
    }
    rec.waiters += 1;
    let settled = false;
    const dec = (abortUnderlying) => {
      if (settled) return;
      settled = true; rec.waiters -= 1;
      if (abortUnderlying && rec.waiters <= 0 && rec.ctrl) { try { rec.ctrl.abort(); } catch (e) { /* 忽略 */ } }
    };
    const wrapped = rec.promise.then((v) => { dec(false); return v; }, (e) => { dec(false); throw e; });
    return attachSignal(wrapped, o.signal, () => dec(true));
  }
  function runCached(key, codeTag, kind, loader, opts) {
    const o = opts || {};
    const now = nowFn();
    const spec = ttlSpec(kind, tradingFn(now), !!o.immutable);
    const ttl = o.ttlMs != null ? o.ttlMs : spec.ttl;
    const staleTtl = o.staleTtlMs != null ? o.staleTtlMs : spec.stale;
    if (!o.force && !o.softLive) {
      const hit = lruGet(key);
      if (hit) {
        const age = now - hit.at;
        if (age <= hit.ttl) { hits += 1; return Promise.resolve(hit.value); }
        if (age <= hit.stale) {
          hits += 1;
          if (!inflight.has(key)) {
            startFetch(key, codeTag, ttl, staleTtl, loader, { scope: o.scope })
              .then((fresh) => { if (typeof o.onRevalidate === 'function') o.onRevalidate(fresh); })
              .catch(() => {});
          }
          return Promise.resolve(hit.value);
        }
      }
    }
    misses += 1;
    return startFetch(key, codeTag, ttl, staleTtl, loader, o);
  }

  function candleSpec(code, period, opts) {
    const c = normCodeKey(code), p = String(period || 'd').toLowerCase(), o = opts || {};
    const limit = Math.max(1, Number(o.limit) || 240), incMf = o.includeMf !== false, incCm = !!o.includeChipsMeta;
    const before = o.before ? String(o.before).replace(/\D/g, '').slice(0, 8) : '';
    const mfLb = incMf && o.mfLookback != null && Number.isFinite(Number(o.mfLookback)) ? Number(o.mfLookback) : null;
    return { c, p, o, limit, incMf, incCm, before, mfLb, key: ['candle', c, p, limit, before, incMf ? 1 : 0, incCm ? 1 : 0, mfLb || ''].join('|') };
  }
  function hasCandle(code, period, opts) { const hit = lru.get(candleSpec(code, period, opts).key); return !!(hit && (nowFn() - hit.at) <= hit.stale); }
  function getCandle(code, period, opts) {
    const { c, p, o, limit, incMf, incCm, before, mfLb, key } = candleSpec(code, period, opts);
    const qs = ['period=' + enc(p), 'limit=' + limit];
    if (before) qs.push('before=' + enc(before)); if (!incMf) qs.push('include_mf=0');
    if (incCm) qs.push('include_chips_meta=1'); if (mfLb != null) qs.push('mf_lookback=' + mfLb);
    if (o.force && !o.softLive) qs.push('refresh=1');
    return runCached(key, c, 'candle', (sig) => fetchJson('/api/kline/' + enc(c) + '?' + qs.join('&'), sig), Object.assign({}, o, { immutable: !!before }));
  }
  function getCandleMore(code, period, before, opts) { return getCandle(code, period, Object.assign({}, opts, { before })); }
  function getIntraday(code, opts) {
    const c = normCodeKey(code); const o = opts || {};
    const date = o.date ? String(o.date).replace(/\D/g, '').slice(0, 8) : '';
    const qs = (date ? ['date=' + enc(date)] : []).concat((o.force && !o.softLive) ? ['refresh=1'] : []);
    const url = '/api/intraday/' + enc(c) + (qs.length ? '?' + qs.join('&') : '');
    return runCached('intraday|' + c + '|' + date, c, 'intraday', (sig) => fetchJson(url, sig).then((d) => { if (d && typeof d === 'object') { const pre = d.pre_close != null ? d.pre_close : d.prev_close; if (pre != null) { d.pre_close = pre; d.prev_close = pre; } } return d; }), Object.assign({}, o, { immutable: !!date }));
  }
  function getIntradayMulti(code, days, opts) {
    const c = normCodeKey(code); const o = opts || {};
    const n = Math.max(1, Math.min(10, Number(days) || 5));
    const qs = ['days=' + n];
    if (o.end) qs.push('end=' + enc(o.end));
    if (o.before) qs.push('before=' + enc(o.before));
    if (o.after) qs.push('after=' + enc(o.after));
    const url = '/api/intraday_multi/' + enc(c) + '?' + qs.join('&');
    const key = ['intraday_multi', c, n, o.end || '', o.before || '', o.after || ''].join('|');
    return runCached(key, c, 'intraday_multi', (sig) => fetchJson(url, sig), o);
  }
  function getVolBaseline(code, todayDate, mode, opts) {
    const c = normCodeKey(code);
    if (!c || isTiIndex(c)) return Promise.resolve(null);
    const o = opts || {};
    const normMode = (mode === 'ma5' || mode === '5d') ? 'ma5' : 'prev';
    const d8 = String(todayDate || '').replace(/\D/g, '').slice(0, 8);
    const days = normMode === 'ma5' ? 6 : 2;
    const maxDays = normMode === 'ma5' ? 5 : 1;
    const key = ['vol_baseline', c, d8, normMode].join('|');
    return runCached(key, c, 'vol_baseline', async (sig) => {
      const mOpts = { signal: sig, scope: o.scope, force: o.force };
      if (o.historical && d8) mOpts.end = d8;
      const multi = await getIntradayMulti(c, days, mOpts);
      const base = avgBaseCum(multi && multi.days, d8, { slots: multi && multi.session && multi.session.slots, maxDays });
      return base ? Object.assign({ mode: normMode, todayDate: d8 }, base) : null;
    }, o);
  }
  function getQuote5(code, opts) { const c = normCodeKey(code); return runCached('quote5|' + c, c, 'quote5', (sig) => fetchJson('/api/quote5/' + enc(c), sig), opts); }
  function getVolumeProfile(code, opts) {
    const c = normCodeKey(code); const o = opts || {}; const u = o.until ? String(o.until) : '';
    return runCached('vp|' + c + '|' + u, c, 'vp', (sig) => fetchJson('/api/volume_profile/' + enc(c) + (u ? '?until=' + enc(u) : ''), sig), o);
  }
  function getVolumeTicks(code, opts) { const c = normCodeKey(code); return runCached('ticks|' + c, c, 'ticks', (sig) => fetchJson('/api/volume_ticks/' + enc(c), sig), opts); }
  function getF10(code, opts) {
    const c = normCodeKey(code); const o = opts || {};
    return runCached('f10|' + c, c, 'f10', (sig) => fetchJson('/api/f10_brief/' + enc(c) + (o.force ? '?force=1' : ''), sig), o);
  }
  function getBatchScores(codes, opts) {
    const uniq6 = Array.from(new Set((Array.isArray(codes) ? codes : []).map(normCodeKey).filter(isStockCode).map((x) => x.slice(0, 6)))).sort();
    if (!uniq6.length) return Promise.resolve({ available: false, map: {}, cards: {}, asof: '' });
    const url = '/api/p/score/hints_map?codes=' + enc(uniq6.join(','));
    return runCached('batch_scores|' + uniq6.join(','), '', 'batch_scores', async (sig) => {
      const data = await fetchJson(url, sig);
      if (data && data.map) {
        const now = nowFn(); const spec = ttlSpec('score', tradingFn(now), false);
        uniq6.forEach((c6) => lruPut('score|' + c6, {
          value: { available: !!data.available, hit: data.map[c6] || null, card: (data.cards && data.cards[c6]) || null, asof: data.asof || '' },
          at: now, ttl: spec.ttl, stale: spec.stale, code: c6,
        }));
      }
      return data;
    }, opts);
  }
  function getScore(code, opts) {
    const c = normCodeKey(code);
    if (!isStockCode(c)) return Promise.resolve(null);
    const c6 = c.slice(0, 6);
    return runCached('score|' + c6, c, 'score', async (sig) => {
      const data = await fetchJson('/api/p/score/hints_map?codes=' + enc(c6), sig);
      if (!data || !data.available || !data.map || !data.map[c6]) return null;
      return { available: true, hit: data.map[c6], card: (data.cards && data.cards[c6]) || null, asof: data.asof || '' };
    }, opts);
  }
  function getDna(code, opts) {
    const c = normCodeKey(code), o = opts || {}, inc5m = (o.include5m || o.include_5m) ? 1 : 0;
    return isStockCode(c) ? runCached('dna|' + c + '|' + inc5m, c, 'dna', (sig) => fetchJson('/api/p/kline/dna/' + enc(c) + '?include_5m=' + inc5m, sig), o) : Promise.resolve(null);
  }
  function getTianyan(code, opts) {
    const c = normCodeKey(code), o = opts || {};
    const rec = Math.max(700, Math.min(1400, Number(o.records) || 700));
    const qs = ['records=' + rec];
    if (o.force && !o.softLive) qs.push('refresh=1');
    return runCached('tianyan|' + c + '|' + rec, c, 'tianyan', (sig) => fetchJson('/api/p/kline/tianyan/' + enc(c) + '?' + qs.join('&'), sig), o);
  }
  function getPerfectChart(code, opts) {
    const c = normCodeKey(code);
    if (!isStockCode(c)) return Promise.resolve(null);
    const c6 = c.slice(0, 6);
    return runCached('pc|' + c6, c, 'score', (sig) => fetchJson('/api/p/perfect_chart/detail?code=' + enc(c6), sig), opts);
  }
  function getBatchQuotes(codes, opts) {
    const uniq = Array.from(new Set((Array.isArray(codes) ? codes : []).map(normCodeKey).filter(Boolean))).sort();
    if (!uniq.length) return Promise.resolve({});
    return runCached('batch_quotes|' + uniq.join(','), '', 'batch_quotes', async (sig) => {
      const j = await fetchJson('/api/selection_quotes?codes=' + enc(uniq.join(',')), sig);
      return (j && j.quotes) || {};
    }, opts);
  }
  function getBg(code, level, opts) {
    const c = normCodeKey(code); const lv = String(level || 'l2');
    return runCached('bg|' + c + '|' + lv, c, 'bg', (sig) => fetchJson('/api/kline_bg/' + enc(c) + '?mode=' + enc(lv), sig), opts);
  }
  function getXdxr(code, opts) { const c = normCodeKey(code); return runCached('xdxr|' + c, c, 'xdxr', (sig) => fetchJson('/api/kline/' + enc(c) + '/xdxr', sig), opts); }
  function getTrades(code, opts) {
    const c = normCodeKey(code);
    if (!c || isTiIndex(c)) return Promise.resolve({ points: [], cost: { paper: null, live: null } });
    const days = Math.max(1, Number((opts && opts.days) || 60));
    return runCached('trades|' + c + '|' + days, c, 'trades', (sig) => fetchJson('/api/trades/' + enc(c) + '?days=' + days, sig), opts);
  }
  function prefetchNeighbors(list, idx, period, opts) {
    if (!Array.isArray(list) || idx < 0) return;
    const p = String(period || 'd').toLowerCase();
    const o = Object.assign({ scope: 'prefetch' }, opts || {});
    [idx + 1, idx - 1].forEach((i) => {
      if (i < 0 || i >= list.length) return;
      const it = list[i]; const c = normCodeKey(typeof it === 'string' ? it : (it && it.code));
      if (!c) return;
      const task = (p === 't' || p === 't5') ? (isTiIndex(c) ? null : getIntraday(c, o)) : getCandle(c, p, o);
      if (task) task.catch(() => {});
    });
  }
  const LIVE_PREFIXES = ['intraday|', 'quote5|', 'batch_quotes|', 'vp|', 'ticks|', 'trades|', 'tianyan|'];
  function isLiveKey(k) {
    for (let i = 0; i < LIVE_PREFIXES.length; i += 1) {
      if (k.startsWith(LIVE_PREFIXES[i])) return true;
    }
    if (k.startsWith('candle|')) {
      const parts = k.split('|');
      return !parts[4]; // 非分页实时/当日 K 线（before 为空）；保留历史翻页缓存
    }
    return false;
  }
  function invalidate(code) {
    if (!code) { lru.clear(); return; }
    const tag = normCodeKey(code); const tag6 = tag.slice(0, 6);
    Array.from(lru.keys()).forEach((k) => {
      const e = lru.get(k);
      if ((e && (e.code === tag || e.code === tag6)) || k.indexOf('|' + tag) >= 0) lru.delete(k);
    });
  }
  function invalidateLive(code) {
    const tag = code ? normCodeKey(code) : '';
    const tag6 = tag ? tag.slice(0, 6) : '';
    Array.from(lru.keys()).forEach((k) => {
      if (!isLiveKey(k)) return;
      if (!tag) { lru.delete(k); return; }
      const e = lru.get(k);
      if (k.startsWith('batch_quotes|') || (e && (e.code === tag || e.code === tag6)) || k.indexOf('|' + tag) >= 0) lru.delete(k);
    });
  }
  function stats() { return { size: lru.size, maxEntries, inflight: inflight.size, hits, misses }; }
  return { getCandle, hasCandle, getCandleMore, getIntraday, getIntradayMulti, getVolBaseline, getQuote5, getVolumeProfile, getVolumeTicks, getF10, getScore, getDna, getTianyan, getPerfectChart, getBatchScores, getBatchQuotes, getBg, getXdxr, getTrades, prefetchNeighbors, prefetchAround: prefetchNeighbors, invalidate, invalidateLive, clearCode: invalidate, abortScope, stats };
}

export const sharedCache = createDataCache();
export const dataCache = sharedCache;

if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('panel:sim-clock-change', (ev) => {
    const dt = ev && ev.detail;
    if (dt && dt.dateChanged === false && !dt.revealChanged) sharedCache.invalidateLive();
    else sharedCache.invalidate();
  });
}
