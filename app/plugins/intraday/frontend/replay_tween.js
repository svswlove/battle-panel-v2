/** intraday 卡 · 回放追帧流逝动画驱动器（单次预取目标分钟序列，本地 0 请求逐帧演进 Hero 与 3×3 指数分时）。 */
import { buildSeries } from './indexgrid_calc.js';
import { HERO_ASHARE_SPECS } from './hero_calc.js';

export function registerIntradayReplayTween({ S, indexgrid, hero, syncHeroShared }) {
  const win = typeof window !== 'undefined' ? window : null;
  if (!win) return () => {};
  let cache = { key: '', date8: '', payloads: Object.create(null), inflight: '' };

  async function prepareTarget(targetSess) {
    if (!S?.alive || !targetSess?.as_of_date) return false;
    const d8 = String(targetSess.as_of_date).replace(/\D/g, '').slice(0, 8);
    const tm = String(targetSess.as_of_time || '15:00:00');
    const key = `${targetSess.session_id || ''}|${d8}|${tm}`;
    if (cache.key === key) return true;
    if (cache.inflight === key) return false;
    cache.inflight = key;

    const codeSet = new Set();
    (S.grid?.codes || []).forEach((c) => { if (c?.ts) codeSet.add(c.ts); });
    HERO_ASHARE_SPECS.forEach((c) => { if (!c.virtual && S.hero?.selected?.[c.ts]) codeSet.add(c.ts); });
    codeSet.add('880008.SH');
    const codes = [...codeSet];
    if (!codes.length) { cache.inflight = ''; return false; }

    const headers = {
      Accept: 'application/json',
      'X-Sim-Session': String(targetSess.session_id || ''),
      'X-Sim-Date': d8,
      'X-Sim-Time': tm,
      'X-Sim-Reveal': targetSess.reveal ? '1' : '0',
    };
    const fetchAll = () => Promise.all(codes.map(async (ts) => {
      try {
        const r = await win.fetch(`/api/p/kline/intraday/${encodeURIComponent(ts)}`, { headers, cache: 'no-store' });
        return [ts, r.ok ? await r.json() : null];
      } catch {
        return [ts, null];
      }
    }));

    try {
      const pairs = typeof win.__v2ShellRunSilent === 'function' ? await win.__v2ShellRunSilent(fetchAll) : await fetchAll();
      if (!S.alive) return false;
      const payloads = Object.create(null);
      for (const [ts, doc] of pairs) if (doc?.ok) payloads[ts] = doc;
      cache = { key, date8: d8, payloads, inflight: '' };
      return true;
    } finally {
      if (cache.inflight === key) cache.inflight = '';
    }
  }

  function tickFrame(date8, hhmm, targetSess) {
    if (!S?.alive) return false;
    const d8 = String(date8 || '').replace(/\D/g, '').slice(0, 8);
    if (cache.date8 !== d8 || !Object.keys(cache.payloads).length) {
      if (targetSess) void prepareTarget(targetSess);
      return false;
    }
    const hm = String(hhmm || '').slice(0, 5);
    let touched = false;
    for (const [ts, raw] of Object.entries(cache.payloads)) {
      const pts = hm < '09:30' ? [] : (Array.isArray(raw.points) ? raw.points.filter((p) => String(p?.t || '').slice(0, 5) <= hm) : []);
      const preWait = !pts.length && hm < '09:30' && Number(raw.pre_close) > 0;
      const ser = buildSeries({ ...raw, points: pts, count: pts.length, pre_open_pending: preWait });
      if (!ser?.ok) continue;
      touched = true;
      if (S.grid?.today) { S.grid.today[ts] = ser; if (ser.date) S.grid.todayDate = ser.date; }
      if (S.hero?.aSeries) { S.hero.aSeries[ts] = ser; if (ser.date) S.hero.aDate = ser.date; }
    }
    if (touched) {
      syncHeroShared?.();
      if (S.grid) indexgrid.paint(S.grid);
      if (S.hero) { S.hero.sigs.L = ''; hero.paint(S.hero); }
    }
    return touched;
  }

  const handle = { prepareTarget, tickFrame, clear: () => { cache = { key: '', date8: '', payloads: Object.create(null), inflight: '' }; } };
  win.__v2IntradayTween = handle;
  return () => { if (win.__v2IntradayTween === handle) delete win.__v2IntradayTween; };
}
