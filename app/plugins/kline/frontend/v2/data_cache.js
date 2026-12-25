/** K线 v2 共享内存数据缓存层（有界 LRU + 在途去重 + SWR + 作用域取消 + 分时量比）。 */
import { isStockCode, isTiIndex } from './store.js?v=0.9.72';

export const SLOT_N = 241;
const finite = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const pad2 = (n) => (n < 10 ? '0' + n : String(n)), normCodeKey = (c) => String(c || '').trim().toUpperCase();
const enc = (v) => encodeURIComponent(String(v ?? '')), d8Of = (v) => (v ? String(v).replace(/\D/g, '').slice(0, 8) : '');

export function defaultSlots() {
  const out = [];
  for (let m = 570; m <= 690; m += 1) out.push(`${pad2(Math.floor(m / 60))}:${pad2(m % 60)}`);
  for (let m = 781; m <= 900; m += 1) out.push(`${pad2(Math.floor(m / 60))}:${pad2(m % 60)}`);
  return out;
}
export function isTradingHours(now) {
  const d = now instanceof Date ? now : new Date(now ?? Date.now()), wd = d.getDay();
  if (wd === 0 || wd === 6) return false;
  const mins = d.getHours() * 60 + d.getMinutes();
  return (mins >= 555 && mins <= 692) || (mins >= 778 && mins <= 905);
}
export function ratioText(todayCum, baseCum) { const a = finite(todayCum), b = finite(baseCum); return (a === null || !(b > 0)) ? '—' : `×${(a / b).toFixed(2)}`; }

export function buildIntradayVolSeries(payload, opts) {
  const p = (payload && typeof payload === 'object') ? payload : {};
  const slots = p.session?.slots?.length ? p.session.slots.slice() : (opts?.slots?.length ? opts.slots.slice() : defaultSlots());
  const byT = Object.create(null); (Array.isArray(p.points) ? p.points : []).forEach((pt) => { if (pt?.t) byT[String(pt.t)] = pt; });
  const pre = finite(p.prev_close ?? p.pre_close), n = slots.length;
  const close = new Array(n), high = new Array(n), low = new Array(n), pct = new Array(n), avgRaw = new Array(n);
  const amt = new Array(n), vol = new Array(n), cumAmt = new Array(n), cumVol = new Array(n);
  let runAmt = 0, runVol = 0, maxAmt = 0, maxVol = 0, filled = 0, lastIdx = -1, lastClose = null, lastPct = null, lastCumAmt = null, lastCumVol = null, cLo = null, cHi = null;
  for (let i = 0; i < n; i += 1) {
    const pt = byT[slots[i]], c = pt ? finite(pt.close) : null, h0 = pt ? finite(pt.high ?? pt.h) : null, l0 = pt ? finite(pt.low ?? pt.l) : null;
    const a = pt ? Math.max(0, finite(pt.amount) || 0) : 0, v = pt ? Math.max(0, finite(pt.volume) || 0) : 0;
    close[i] = c; high[i] = (h0 !== null && (h0 > 0 || !(c > 0))) ? h0 : c; low[i] = (l0 !== null && (l0 > 0 || !(c > 0))) ? l0 : c; avgRaw[i] = pt ? finite(pt.avg) : null;
    pct[i] = (c !== null && pre > 0) ? (c / pre - 1) * 100 : null;
    amt[i] = a; vol[i] = v; runAmt += a; runVol += v; cumAmt[i] = runAmt; cumVol[i] = runVol;
    if (a > maxAmt) maxAmt = a; if (v > maxVol) maxVol = v;
    if (c !== null) { filled += 1; lastIdx = i; lastClose = c; lastPct = pct[i]; lastCumAmt = runAmt; lastCumVol = runVol; if (cLo === null || c < cLo) cLo = c; if (cHi === null || c > cHi) cHi = c; }
  }
  const avg = avgRaw.map((a) => (a === null || cLo === null || a < cLo * 0.8 || a > cHi * 1.2 || !(pre > 0) ? null : (a / pre - 1) * 100)), hasAmount = maxAmt > 0;
  return { ok: filled > 0 && pre > 0, date: p.date == null ? '' : String(p.date), pre, slots, close, high, low, pct, avg, amt, vol, cumAmt, cumVol, cum: hasAmount ? cumAmt : cumVol, unit: hasAmount ? 'amount' : 'volume', hasAmount, maxAmt, maxVol, filled, lastIdx, lastClose, lastPct, lastCum: hasAmount ? lastCumAmt : lastCumVol, lastCumAmt, lastCumVol };
}

export function avgBaseCum(daysList, todayDate, opts) {
  const arr = Array.isArray(daysList) ? daysList : []; if (!arr.length) return null;
  const o = opts || {}, today = d8Of(todayDate), maxDays = Math.max(1, Math.min(10, Number(o.maxDays) || 5));
  const picked = arr.filter((d) => d?.points?.length && d8Of(d.date) && (!today || d8Of(d.date) < today)).sort((a, b) => String(a.date).localeCompare(String(b.date))).slice(-maxDays);
  if (!picked.length) return null;
  const built = picked.map((d) => buildIntradayVolSeries(d, { slots: o.slots })), n = built[0].slots.length, cumAmt = new Array(n), cumVol = new Array(n), allHaveAmt = built.every((s) => s.hasAmount);
  for (let i = 0; i < n; i += 1) {
    let sa = 0, sv = 0, cnt = 0;
    for (const s of built) if (s.cumAmt[i] != null && s.cumVol[i] != null) { sa += s.cumAmt[i]; sv += s.cumVol[i]; cnt += 1; }
    cumAmt[i] = cnt ? sa / cnt : null; cumVol[i] = cnt ? sv / cnt : null;
  }
  return { cumAmt, cumVol, cum: allHaveAmt ? cumAmt : cumVol, hasAmount: allHaveAmt, unit: allHaveAmt ? 'amount' : 'volume', count: built.length, dates: built.map((s) => s.date) };
}

export function computeVolDiff(todaySeries, baseInput) {
  const s = todaySeries?.close ? todaySeries : buildIntradayVolSeries(todaySeries), n = s.close.length;
  const empty = { valid: false, unit: s.unit, cum: s.cum, base: null, diff: new Array(n).fill(null), maxAbs: 0, lastIdx: s.lastIdx, lastToday: null, lastBase: null, lastDiff: null, ratio: null, ratioText: '—' };
  if (!baseInput || s.lastIdx < 0) return empty;
  let todayArr, baseArr, unit = s.unit;
  if (Array.isArray(baseInput)) { todayArr = s.cum; baseArr = baseInput; }
  else if (Array.isArray(baseInput.cumAmt) && Array.isArray(baseInput.cumVol)) { const useAmt = s.hasAmount && !!baseInput.hasAmount; unit = useAmt ? 'amount' : 'volume'; todayArr = useAmt ? s.cumAmt : s.cumVol; baseArr = useAmt ? baseInput.cumAmt : baseInput.cumVol; }
  else if (Array.isArray(baseInput.cum)) { todayArr = s.cum; baseArr = baseInput.cum; } else return empty;
  const diff = new Array(n).fill(null); let maxAbs = 0, validCount = 0;
  for (let i = 0, lim = Math.min(n, todayArr.length, baseArr.length); i < lim; i += 1) {
    if (finite(s.close[i]) === null) continue;
    const x = finite(todayArr[i]), y = finite(baseArr[i]); if (x === null || y === null) continue;
    const d = x - y; diff[i] = d; maxAbs = Math.max(maxAbs, Math.abs(d)); validCount += 1;
  }
  const at = s.lastIdx, lastToday = (at >= 0 && at < todayArr.length) ? finite(todayArr[at]) : null, lastBase = (at >= 0 && at < baseArr.length) ? finite(baseArr[at]) : null;
  return { valid: validCount > 0, unit, cum: todayArr, base: baseArr, diff, maxAbs, lastIdx: at, lastToday, lastBase, lastDiff: (lastToday !== null && lastBase !== null) ? (lastToday - lastBase) : null, ratio: (lastToday !== null && lastBase > 0) ? (lastToday / lastBase) : null, ratioText: ratioText(lastToday, lastBase) };
}

const TTL_STATIC = { vol_baseline: [43200000, 86400000], f10: [3600000, 7200000], f10_ov: [3600000, 7200000], val_cross: [600000, 1800000], xdxr: [3600000, 7200000], score: [300000, 900000], batch_scores: [300000, 900000], dna: [600000, 1800000] };
const TTL_DYN = { tianyan: [[30000, 120000], [1800000, 3600000]], quote5: [[2000, 8000], [300000, 900000]], intraday: [[3000, 15000], [600000, 1800000]], batch_quotes: [[5000, 20000], [120000, 600000]], vp: [[10000, 30000], [600000, 1800000]], ticks: [[10000, 30000], [600000, 1800000]], trades: [[30000, 120000], [300000, 900000]], intraday_multi: [[60000, 300000], [1800000, 3600000]] };
const ttlSpec = (kind, trading, immutable) => { const p = immutable ? [3600000, 7200000] : (TTL_STATIC[kind] || (TTL_DYN[kind] ? TTL_DYN[kind][trading ? 0 : 1] : (trading ? [15000, 120000] : [300000, 1800000]))); return { ttl: p[0], stale: p[1] }; };
const abortErr = () => Object.assign(new Error('Aborted'), { name: 'AbortError' });
const LIVE_PREFIXES = ['intraday|', 'quote5|', 'batch_quotes|', 'vp|', 'ticks|', 'trades|', 'tianyan|'];

export function createDataCache(fetchFn, cfg) {
  const c = cfg || {}, maxEntries = Math.max(16, Number(c.maxEntries) || 180), nowFn = typeof c.now === 'function' ? c.now : () => Date.now();
  const tradingFn = typeof c.isTrading === 'function' ? c.isTrading : isTradingHours, getFetch = () => fetchFn || (typeof fetch === 'function' ? fetch : null);
  const lru = new Map(), inflight = new Map(), scopes = new Map(); let hits = 0, misses = 0;

  const lruGet = (k) => { if (!lru.has(k)) return null; const e = lru.get(k); lru.delete(k); lru.set(k, e); return e; };
  const lruPut = (k, e) => { lru.delete(k); lru.set(k, e); while (lru.size > maxEntries) lru.delete(lru.keys().next().value); };
  const trackScope = (scope, entry) => { if (!entry) return () => {}; if (!scope) { entry.unscoped = (entry.unscoped || 0) + 1; return () => { entry.unscoped = Math.max(0, (entry.unscoped || 1) - 1); }; } entry.scopes.add(scope); if (!scopes.has(scope)) scopes.set(scope, new Set()); const s = scopes.get(scope); s.add(entry); return () => { entry.scopes.delete(scope); s.delete(entry); if (!s.size) scopes.delete(scope); }; };
  const abortScope = (scope) => { const s = scopes.get(scope); if (!s) return; scopes.delete(scope); s.forEach((entry) => { entry.scopes.delete(scope); if (entry.scopes.size === 0 && !(entry.unscoped > 0) && entry.ctrl) { try { entry.ctrl.abort(); } catch (e) {} } }); };
  async function fetchJson(url, signal) {
    const f = getFetch(); if (!f) throw new Error('fetch unavailable');
    const r = await f(url, signal ? { cache: 'no-store', signal } : { cache: 'no-store' });
    if (!r.ok) { let detail = `HTTP ${r.status}`; try { const ej = await r.json(); if (ej?.detail || ej?.unavailable_reason) detail = String(ej.detail || ej.unavailable_reason); } catch (e) {} throw Object.assign(new Error(detail), { status: r.status }); }
    return r.json();
  }
  function attachSignal(promise, signal, onCancel) {
    if (!signal) return promise;
    if (signal.aborted) { onCancel?.(); return Promise.reject(abortErr()); }
    return new Promise((res, rej) => {
      const onAbort = () => { onCancel?.(); rej(abortErr()); }; signal.addEventListener('abort', onAbort, { once: true });
      promise.then((v) => { signal.removeEventListener('abort', onAbort); res(v); }, (e) => { signal.removeEventListener('abort', onAbort); rej(e); });
    });
  }
  function startFetch(key, codeTag, ttl, staleTtl, loader, opts) {
    const o = opts || {}; let rec = (!o.force && !o.softLive) ? inflight.get(key) : null;
    if (rec?.ctrl?.signal?.aborted) rec = null;
    if (!rec) {
      const ctrl = typeof AbortController === 'function' ? new AbortController() : null, entry = { ctrl, waiters: 0, promise: null, scopes: new Set(), unscoped: 0 }, untrack = trackScope(o.scope, entry);
      let rawP; try { rawP = Promise.resolve(loader(ctrl?.signal)); } catch (e) { rawP = Promise.reject(e); }
      entry.promise = rawP.then((val) => { if (val !== undefined) lruPut(key, { value: val, at: nowFn(), ttl, stale: staleTtl, code: codeTag }); return val; }).finally(() => { untrack(); if (inflight.get(key) === entry) inflight.delete(key); });
      inflight.set(key, entry); rec = entry;
    }
    const untrackWaiter = trackScope(o.scope, rec);
    rec.waiters += 1; let settled = false;
    const dec = (abortUnderlying) => { if (settled) return; settled = true; untrackWaiter(); rec.waiters -= 1; if (abortUnderlying && rec.waiters <= 0 && rec.ctrl) { try { rec.ctrl.abort(); } catch (e) {} } };
    return attachSignal(rec.promise.then((v) => { dec(false); return v; }, (e) => { dec(false); throw e; }), o.signal, () => dec(true));
  }
  function runCached(key, codeTag, kind, loader, opts) {
    const o = opts || {}, now = nowFn(), spec = ttlSpec(kind, tradingFn(now), !!o.immutable), ttl = o.ttlMs ?? spec.ttl, staleTtl = o.staleTtlMs ?? spec.stale;
    if (!o.force && !o.softLive) {
      const hit = lruGet(key);
      if (hit) {
        const age = now - hit.at;
        if (age <= hit.ttl) { hits += 1; return Promise.resolve(hit.value); }
        if (age <= hit.stale) { hits += 1; if (!inflight.has(key)) startFetch(key, codeTag, ttl, staleTtl, loader, { scope: o.scope }).then((fresh) => o.onRevalidate?.(fresh)).catch(() => {}); return Promise.resolve(hit.value); }
      }
    }
    misses += 1; return startFetch(key, codeTag, ttl, staleTtl, loader, o);
  }
  const simpleGet = (kind, urlFn, keyFn) => (code, opts) => { const c = normCodeKey(code); return runCached(keyFn ? keyFn(c, opts) : `${kind}|${c}`, c, kind, (sig) => fetchJson(urlFn(c, opts), sig), opts); };
  function candleSpec(code, period, opts) {
    const c = normCodeKey(code), p = String(period || 'd').toLowerCase(), o = opts || {}, limit = Math.max(1, Number(o.limit) || 240);
    const incMf = o.includeMf !== false, incCm = !!o.includeChipsMeta, before = d8Of(o.before);
    const mfLb = incMf && o.mfLookback != null && Number.isFinite(Number(o.mfLookback)) ? Number(o.mfLookback) : null;
    return { c, p, o, limit, incMf, incCm, before, mfLb, key: ['candle', c, p, limit, before, incMf ? 1 : 0, incCm ? 1 : 0, mfLb || ''].join('|') };
  }
  function getCandle(code, period, opts) {
    const { c, p, o, limit, incMf, incCm, before, mfLb, key } = candleSpec(code, period, opts);
    const qs = [`period=${enc(p)}`, `limit=${limit}`, ...(before ? [`before=${enc(before)}`] : []), ...(!incMf ? ['include_mf=0'] : []), ...(incCm ? ['include_chips_meta=1'] : []), ...(mfLb != null ? [`mf_lookback=${mfLb}`] : []), ...(o.force && !o.softLive ? ['refresh=1'] : [])];
    return runCached(key, c, 'candle', (sig) => fetchJson(`/api/kline/${enc(c)}?${qs.join('&')}`, sig), { ...o, immutable: !!before });
  }
  function getIntraday(code, opts) {
    const c = normCodeKey(code), o = opts || {}, date = d8Of(o.date), qs = [...(date ? [`date=${enc(date)}`] : []), ...((o.force && !o.softLive) ? ['refresh=1'] : [])];
    return runCached(`intraday|${c}|${date}`, c, 'intraday', (sig) => fetchJson(`/api/intraday/${enc(c)}${qs.length ? `?${qs.join('&')}` : ''}`, sig).then((d) => { if (d && typeof d === 'object') { const pre = d.pre_close ?? d.prev_close; if (pre != null) { d.pre_close = pre; d.prev_close = pre; } } return d; }), { ...o, immutable: !!date });
  }
  function getIntradayMulti(code, days, opts) {
    const c = normCodeKey(code), o = opts || {}, n = Math.max(1, Math.min(10, Number(days) || 5));
    const qs = [`days=${n}`, ...(['end', 'before', 'after'].filter((k) => o[k]).map((k) => `${k}=${enc(o[k])}`))];
    return runCached(['intraday_multi', c, n, o.end || '', o.before || '', o.after || ''].join('|'), c, 'intraday_multi', (sig) => fetchJson(`/api/intraday_multi/${enc(c)}?${qs.join('&')}`, sig), o);
  }
  function getVolBaseline(code, todayDate, mode, opts) {
    const c = normCodeKey(code); if (!c || isTiIndex(c)) return Promise.resolve(null);
    const o = opts || {}, normMode = (mode === 'ma5' || mode === '5d') ? 'ma5' : 'prev', d8 = d8Of(todayDate);
    return runCached(['vol_baseline', c, d8, normMode].join('|'), c, 'vol_baseline', async (sig) => {
      const multi = await getIntradayMulti(c, normMode === 'ma5' ? 6 : 2, { signal: sig, scope: o.scope, force: o.force, ...(o.historical && d8 ? { end: d8 } : {}) });
      const base = avgBaseCum(multi?.days, d8, { slots: multi?.session?.slots, maxDays: normMode === 'ma5' ? 5 : 1 });
      return base ? { mode: normMode, todayDate: d8, ...base } : null;
    }, o);
  }
  function getBatchScores(codes, opts) {
    const uniq6 = [...new Set((Array.isArray(codes) ? codes : []).map(normCodeKey).filter(isStockCode).map((x) => x.slice(0, 6)))].sort();
    if (!uniq6.length) return Promise.resolve({ available: false, map: {}, cards: {}, asof: '' });
    return runCached(`batch_scores|${uniq6.join(',')}`, '', 'batch_scores', async (sig) => {
      const data = await fetchJson(`/api/p/score/hints_map?codes=${enc(uniq6.join(','))}`, sig);
      if (data?.map) { const now = nowFn(), spec = ttlSpec('score', tradingFn(now), false); uniq6.forEach((c6) => lruPut(`score|${c6}`, { value: { available: !!data.available, hit: data.map[c6] || null, card: data.cards?.[c6] || null, asof: data.asof || '' }, at: now, ttl: spec.ttl, stale: spec.stale, code: c6 })); }
      return data;
    }, opts);
  }
  function getScore(code, opts) {
    const c = normCodeKey(code); if (!isStockCode(c)) return Promise.resolve(null);
    const c6 = c.slice(0, 6);
    return runCached(`score|${c6}`, c, 'score', async (sig) => { const d = await fetchJson(`/api/p/score/hints_map?codes=${enc(c6)}`, sig); return d?.available && d.map?.[c6] ? { available: true, hit: d.map[c6], card: d.cards?.[c6] || null, asof: d.asof || '' } : null; }, opts);
  }
  function getBatchQuotes(codes, opts) {
    const uniq = [...new Set((Array.isArray(codes) ? codes : []).map(normCodeKey).filter(Boolean))].sort();
    return !uniq.length ? Promise.resolve({}) : runCached(`batch_quotes|${uniq.join(',')}`, '', 'batch_quotes', async (sig) => (await fetchJson(`/api/selection_quotes?codes=${enc(uniq.join(','))}`, sig))?.quotes || {}, opts);
  }
  function prefetchNeighbors(list, idx, period, opts) {
    if (!Array.isArray(list) || idx < 0) return;
    const p = String(period || 'd').toLowerCase(), o = { scope: 'prefetch', ...(opts || {}) };
    [idx + 1, idx - 1].forEach((i) => {
      if (i < 0 || i >= list.length) return;
      const c = normCodeKey(typeof list[i] === 'string' ? list[i] : list[i]?.code); if (!c) return;
      ((p === 't' || p === 't5') ? (isTiIndex(c) ? null : getIntraday(c, o)) : getCandle(c, p, o))?.catch(() => {});
    });
  }
  const isLiveKey = (k) => LIVE_PREFIXES.some((p) => k.startsWith(p)) || (k.startsWith('candle|') && !k.split('|')[4]);
  const matchesCode = (k, e, tag, tag6) => (e && (e.code === tag || e.code === tag6)) || k.includes(`|${tag}`);
  const invalidate = (code) => { if (!code) { lru.clear(); return; } const tag = normCodeKey(code), tag6 = tag.slice(0, 6); for (const k of [...lru.keys()]) if (matchesCode(k, lru.get(k), tag, tag6)) lru.delete(k); };
  const invalidateLive = (code) => { const tag = code ? normCodeKey(code) : '', tag6 = tag.slice(0, 6); for (const k of [...lru.keys()]) if (isLiveKey(k) && (!tag || k.startsWith('batch_quotes|') || matchesCode(k, lru.get(k), tag, tag6))) lru.delete(k); };
  return {
    getCandle, hasCandle: (code, period, opts) => { const h = lru.get(candleSpec(code, period, opts).key); return !!(h && (nowFn() - h.at) <= h.stale); },
    getCandleMore: (code, period, before, opts) => getCandle(code, period, { ...opts, before }), getIntraday, getIntradayMulti, getVolBaseline,
    getQuote5: simpleGet('quote5', (c) => `/api/quote5/${enc(c)}`),
    getVolumeProfile: simpleGet('vp', (c, o) => `/api/volume_profile/${enc(c)}${o?.until ? `?until=${enc(o.until)}` : ''}`, (c, o) => `vp|${c}|${o?.until || ''}`),
    getVolumeTicks: simpleGet('ticks', (c) => `/api/volume_ticks/${enc(c)}`),
    getF10: simpleGet('f10', (c, o) => `/api/f10_brief/${enc(c)}${o?.force ? '?force=1' : ''}`),
    getOverview: (code, o) => { const c = normCodeKey(code), sc = o?.simScope ? String(o.simScope) : 'live'; return isStockCode(c) ? runCached(`f10_ov|${c}|${sc}`, c, 'f10_ov', (sig) => fetchJson(`/api/p/kline/overview/${enc(c)}${o?.force ? '?force=1' : ''}`, sig), o) : Promise.resolve(null); },
    getValuationCross: (o) => runCached('val_cross|all', '', 'val_cross', async (sig) => { const [dx, val] = await Promise.all([fetchJson('/api/p/daxiao/latest', sig).catch(() => null), fetchJson('/api/p/valuation/data', sig).catch(() => null)]); return { daxiao: dx, valuation: val }; }, o),
    getXdxr: simpleGet('xdxr', (c) => `/api/kline/${enc(c)}/xdxr`),
    getDna: (code, o) => { const c = normCodeKey(code), inc5m = (o?.include5m || o?.include_5m) ? 1 : 0; return isStockCode(c) ? runCached(`dna|${c}|${inc5m}`, c, 'dna', (sig) => fetchJson(`/api/p/kline/dna/${enc(c)}?include_5m=${inc5m}`, sig), o) : Promise.resolve(null); },
    getTianyan: (code, o) => { const c = normCodeKey(code), rec = Math.max(700, Math.min(1400, Number(o?.records) || 700)); return runCached(`tianyan|${c}|${rec}`, c, 'tianyan', (sig) => fetchJson(`/api/p/kline/tianyan/${enc(c)}?records=${rec}${(o?.force && !o?.softLive) ? '&refresh=1' : ''}`, sig), o); },
    getPerfectChart: (code, o) => { const c = normCodeKey(code); return isStockCode(c) ? runCached(`pc|${c.slice(0, 6)}`, c, 'score', (sig) => fetchJson(`/api/p/perfect_chart/detail?code=${enc(c.slice(0, 6))}`, sig), o) : Promise.resolve(null); },
    getTrades: (code, o) => { const c = normCodeKey(code); if (!c || isTiIndex(c)) return Promise.resolve({ points: [], cost: { paper: null, live: null } }); const days = Math.max(1, Number(o?.days || 60)); return runCached(`trades|${c}|${days}`, c, 'trades', (sig) => fetchJson(`/api/trades/${enc(c)}?days=${days}`, sig), o); },
    getScore, getBatchScores, getBatchQuotes, prefetchNeighbors, prefetchAround: prefetchNeighbors, invalidate, invalidateLive, clearCode: invalidate, abortScope,
    stats: () => ({ size: lru.size, maxEntries, inflight: inflight.size, hits, misses }),
  };
}

export const sharedCache = createDataCache();
export const dataCache = sharedCache;
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('panel:sim-clock-change', (ev) => { const dt = ev?.detail; if (dt && dt.dateChanged === false && !dt.revealChanged) sharedCache.invalidateLive(); else sharedCache.invalidate(); });
}
