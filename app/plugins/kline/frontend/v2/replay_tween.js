/** K线 v2 回放追帧流逝动画驱动器（单次预取目标分钟序列，本地 0 请求逐帧演进分时与蜡烛柱）。 */
import { d8Of as normD8, num } from './theme.js?v=0.9.72';
import { isCandlePeriod, isGlobalIndex, isIntradayPeriod, isTiIndex, MINUTE_PERIODS } from './store.js?v=0.9.72';

const MIN_BUCKET = { m1: 1, m5: 5, m15: 15, m30: 30, m60: 60 };

function hhmmToIdx(hhmm) {
  const s = String(hhmm || '').slice(0, 5), [h, m] = s.split(':').map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return -1;
  const mins = h * 60 + m;
  if (mins < 570) return -1;
  if (mins <= 690) return mins - 570;
  if (mins <= 780) return 120;
  return Math.min(240, 120 + (mins - 780));
}

function aggregateMinuteCandles(date8, pts, bucketMin) {
  const step = MIN_BUCKET[bucketMin] || 5, out = [];
  let cur = null, curKey = -1;
  for (const pt of pts) {
    const idx = hhmmToIdx(pt.t);
    if (idx < 0) continue;
    const c = num(pt.close);
    if (!(c > 0)) continue;
    const o = num(pt.open) > 0 ? num(pt.open) : c, h = num(pt.high) > 0 ? num(pt.high) : c, l = num(pt.low) > 0 ? num(pt.low) : c;
    const v = Math.max(0, num(pt.volume) || 0), a = Math.max(0, num(pt.amount) || 0);
    const bKey = step === 1 ? idx : Math.floor(Math.max(0, idx - 1) / step);
    if (!cur || bKey !== curKey) {
      curKey = bKey;
      cur = { t: `${date8} ${pt.t}`, t8: date8, o, h, l, c, v, amount: a };
      out.push(cur);
    } else {
      if (h > cur.h) cur.h = h;
      if (l < cur.l) cur.l = l;
      cur.c = c;
      cur.v += v;
      cur.amount += a;
      cur.t = `${date8} ${pt.t}`;
    }
  }
  return out;
}

export function sliceIntradayAtTime(targetPayload, hhmm) {
  if (!targetPayload || typeof targetPayload !== 'object') return null;
  const hm = String(hhmm || '').slice(0, 5), pre = num(targetPayload.prev_close ?? targetPayload.pre_close);
  const allPts = Array.isArray(targetPayload.points) ? targetPayload.points : [];
  const allAuc = Array.isArray(targetPayload.auction) ? targetPayload.auction : [];
  if (hm < '09:15') {
    return { ...targetPayload, auction: [], points: [], count: 0, pre_open_pending: pre > 0, last: pre, pct: pre > 0 ? 0 : null };
  }
  const auc = allAuc.filter((a) => String(a?.t || '').slice(-8, -3) <= hm);
  const pts = hm < '09:30' ? [] : allPts.filter((p) => String(p?.t || '').slice(0, 5) <= hm);
  const last = pts.length ? num(pts[pts.length - 1].close) : (auc.length ? num(auc[auc.length - 1].price) : pre);
  const preWait = !pts.length && !auc.length && hm < '09:30' && pre > 0;
  return {
    ...targetPayload,
    auction: auc,
    points: pts,
    count: pts.length,
    pre_open_pending: preWait,
    last,
    pct: (last > 0 && pre > 0) ? ((last / pre - 1) * 100) : (preWait ? 0 : null),
  };
}

export function synthesizeDayBarFromPoints(date8, ptsSlice) {
  if (!Array.isArray(ptsSlice) || !ptsSlice.length) return null;
  let o = null, hi = -Infinity, lo = Infinity, c = null, vol = 0, amt = 0;
  for (const pt of ptsSlice) {
    const px = num(pt?.close);
    if (!(px > 0)) continue;
    const po = num(pt.open) > 0 ? num(pt.open) : px, ph = num(pt.high) > 0 ? num(pt.high) : px, pl = num(pt.low) > 0 ? num(pt.low) : px;
    if (o === null) o = po;
    if (ph > hi) hi = ph;
    if (pl < lo) lo = pl;
    c = px;
    vol += Math.max(0, num(pt.volume) || 0);
    amt += Math.max(0, num(pt.amount) || 0);
  }
  if (!(c > 0) || o === null) return null;
  return { t: date8, t8: date8, o, h: hi, l: lo, c, v: vol, amount: amt };
}

export function bindKlineReplayTween(deps) {
  const { win, stNow, isDestroyed, candleChart, intradayChart, chrome, drawers, addons, paintIntradayFrame } = deps;
  if (!win) return () => {};
  let cache = { key: '', code: '', date8: '', targetTime: '', intra: null, baseMinuteBars: null, inflight: null };

  async function fetchSimJson(url, sess) {
    const headers = {
      Accept: 'application/json',
      'X-Sim-Session': String(sess.session_id || ''),
      'X-Sim-Date': String(sess.as_of_date || ''),
      'X-Sim-Time': String(sess.as_of_time || '15:00:00'),
      'X-Sim-Reveal': sess.reveal ? '1' : '0',
    };
    const run = async () => {
      const r = await win.fetch(url, { headers, cache: 'no-store' });
      return r.ok ? r.json() : null;
    };
    return typeof win.__v2ShellRunSilent === 'function' ? win.__v2ShellRunSilent(run) : run();
  }

  async function prepareTarget(targetSess) {
    const st = stNow();
    if (isDestroyed() || !st?.open || !st.code || st.viewMode === 'compare' || isTiIndex(st.code) || isGlobalIndex(st.code)) return false;
    const code = st.code, d8 = normD8(targetSess?.as_of_date), tm = String(targetSess?.as_of_time || '');
    if (!d8 || !tm) return false;
    const key = `${targetSess.session_id || ''}|${code}|${d8}|${tm}`;
    if (cache.key === key && cache.intra) return true;
    if (cache.inflight === key) return false;
    cache.inflight = key;
    try {
      const cPer = isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd');
      const needMinBase = (st.viewMode === 'split' || isCandlePeriod(st.period)) && MINUTE_PERIODS.includes(cPer);
      const [intra, minCandle] = await Promise.all([
        fetchSimJson(`/api/intraday/${encodeURIComponent(code)}`, targetSess).catch(() => null),
        needMinBase ? fetchSimJson(`/api/kline/${encodeURIComponent(code)}?period=${encodeURIComponent(cPer)}&limit=240&include_mf=0`, targetSess).catch(() => null) : Promise.resolve(null),
      ]);
      if (isDestroyed() || stNow()?.code !== code || !intra) return false;
      const priorMinBars = Array.isArray(minCandle?.bars) ? minCandle.bars.filter((b) => normD8(b?.t8 || b?.t) < d8) : null;
      cache = { key, code, date8: d8, targetTime: tm, intra, baseMinuteBars: priorMinBars, inflight: null };
      return true;
    } finally {
      if (cache.inflight === key) cache.inflight = null;
    }
  }

  function tickFrame(date8, hhmm, targetSess) {
    const st = stNow();
    if (isDestroyed() || !st?.open || !st.code || st.viewMode === 'compare') return false;
    const d8 = normD8(date8);
    if (cache.code !== st.code || cache.date8 !== d8 || !cache.intra) {
      if (targetSess) void prepareTarget(targetSess);
      return false;
    }
    const hm = String(hhmm || '').slice(0, 5);
    const sliced = sliceIntradayAtTime(cache.intra, hm);
    if (!sliced) return false;

    const showIntra = (st.viewMode === 'split' || isIntradayPeriod(st.period)) && !st.intradayDate;
    const showCandle = st.viewMode === 'split' || isCandlePeriod(st.period);
    if (showIntra) paintIntradayFrame(st.code, sliced);

    if (showCandle && sliced.points?.length) {
      const cPer = isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd');
      if (cPer === 'd') {
        const dayBar = synthesizeDayBarFromPoints(d8, sliced.points);
        const res = dayBar ? candleChart.patchLiveBar?.(dayBar) : null;
        if (res?.bar) {
          const pct = res.prev?.close > 0 ? ((res.bar.close / res.prev.close - 1) * 100) : null;
          if (st.viewMode === 'single') chrome.updateQuote(res.bar.close, pct);
          drawers?.overview?.setLiveQuote?.(st.code, { last: res.bar.close, change_pct: pct, pre_close: res.prev?.close ?? null });
          addons?.onCandleData?.(candleChart.getLcHandle()?.bars || [], res.ind);
          chrome.renderCandleHud(res.bar, res.prev, res.ind, st.settings);
        }
      } else if (MINUTE_PERIODS.includes(cPer) && Array.isArray(cache.baseMinuteBars)) {
        const synthMin = aggregateMinuteCandles(d8, sliced.points, cPer);
        candleChart.setData({ bars: cache.baseMinuteBars.concat(synthMin) }, { code: st.code, period: cPer, soft: true, preserveRange: true });
      }
    }
    return true;
  }

  const handle = { prepareTarget, tickFrame, clear: () => { cache = { key: '', code: '', date8: '', targetTime: '', intra: null, baseMinuteBars: null, inflight: null }; } };
  win.__v2KlineTween = handle;
  return () => { if (win.__v2KlineTween === handle) delete win.__v2KlineTween; };
}
