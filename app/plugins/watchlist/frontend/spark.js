// 自选池火花图绘制与批量/实时走势拉取（复用 /web/shared/svg.js）
import { sparkPath, extentOf, intradayPath } from '/web/shared/svg.js';
import { EOD_TTL, LIVE_TTL, SECTOR_TTL, signCls } from './css.js';

export const fresh = (rec, ttl) => !!rec && (Date.now() - rec.at) < ttl;
const MAIN_H = 64, SUB_H = 22;
const fmtVal = (v, u) => (v == null || !isFinite(Number(v)) ? '—' : ((Number(v) > 0 ? '+' : '') + Number(v).toFixed(2) + u));

const alignedLinePath = (arr, lo, hi, h, n) => {
  const rg = (hi - lo) || 1, step = n > 0 ? 100 / n : 100;
  let d = '', first = true;
  for (let i = 0; i < n; i += 1) {
    const v = arr && arr[i];
    if (v == null || !Number.isFinite(Number(v))) continue;
    d += (first ? 'M' : ' L') + ((i + 0.5) * step).toFixed(2) + ' ' + ((1 - (Number(v) - lo) / rg) * h).toFixed(2);
    first = false;
  }
  return d;
};

export function createSparkHydrator({ S, api, groupItems }) {
  const sectorCodesOf = (level) => groupItems().filter((x) => x.kind === 'sector' && (x.level || 'L2') === level).map((x) => x.code);
  const svgEls = (code) => { const el = S.els.get(code); return el ? { el, main: el.querySelector('.wl-main'), sub: el.querySelector('.wl-sub') } : null; };
  const emptySvg = (y, txt = '—') => '<text x="50" y="' + y + '" text-anchor="middle" class="wl-empty">' + txt + '</text>';

  const runQueue = (items, isValid, work, skipFn) => {
    let i = 0, running = 0;
    const next = () => {
      if (!isValid() || (i >= items.length && running === 0)) return;
      while (running < 8 && i < items.length) {
        const item = items[i++];
        if (skipFn && skipFn(item)) continue;
        running += 1;
        work(item).then(() => { running -= 1; next(); }).catch(() => { running -= 1; next(); });
      }
    };
    next();
  };

  const paintStockEod = (code) => {
    const n = svgEls(code), s = S.eod.get(code);
    if (!n || !s) return;
    if (n.main) n.main.innerHTML = (s.empty || !s.mainHtml) ? emptySvg(36) : s.mainHtml;
    if (n.sub) n.sub.innerHTML = (s.empty || !s.mainHtml) ? '' : (s.subHtml || '');
  };

  const paintStockLive = (code) => {
    const n = svgEls(code), rec = S.live.get(code);
    if (!n) return;
    if (!rec || !rec.ok || !rec.points || !rec.points.length) {
      if (n.main) n.main.innerHTML = emptySvg(36);
      if (n.sub) n.sub.innerHTML = '';
      return;
    }
    const pts = rec.points;
    const rawExt = extentOf([pts.map((p) => p.close).filter((v) => v != null), pts.map((p) => p.avg).filter((v) => v != null)], 0.08, 0.01);
    const ext = rawExt ? { lo: rawExt.lo, hi: rawExt.hi + (rawExt.hi - rawExt.lo) * 0.22 } : null;
    if (n.main) {
      n.main.innerHTML = ext
        ? '<path class="wl-live-px" d="' + intradayPath(pts, 'close', ext.lo, ext.hi, MAIN_H) + '"/><path class="wl-live-avg" d="' + intradayPath(pts, 'avg', ext.lo, ext.hi, MAIN_H) + '"/>'
        : emptySvg(36);
    }
    const vols = pts.map((p) => Number(p.volume) || 0), vmax = Math.max(1, ...vols), len = pts.length, bw = len > 1 ? 100 / len : 100;
    let bars = '';
    for (let i = 0; i < len; i += 1) {
      const vh = (vols[i] / vmax) * (SUB_H - 2), curC = Number(pts[i].close), prevC = i > 0 ? Number(pts[i - 1].close) : Number(rec.prev_close ?? curC);
      const dir = (Number.isFinite(curC) && Number.isFinite(prevC)) ? (curC >= prevC ? ' is-up' : ' is-dn') : '';
      bars += '<rect x="' + ((i / len) * 100).toFixed(2) + '" y="' + (SUB_H - vh).toFixed(2) + '" width="' + Math.max(0.3, bw * 0.7).toFixed(2) + '" height="' + vh.toFixed(2) + '" class="wl-live-vol' + dir + '"/>';
    }
    if (n.sub) n.sub.innerHTML = bars;
  };

  const paintSectorEod = (code) => {
    const n = svgEls(code);
    if (!n) return;
    const lvl = n.el.dataset.level || 'L2';
    const bucket = S.secEod.get('L:' + lvl + ':' + sectorCodesOf(lvl).slice().sort().join(','));
    const s = bucket && bucket.map && bucket.map[code];
    if (!s) return;
    const cl = s.close || {}, am = s.amv || {}, kvs = n.el.querySelectorAll('.wl-kv2');
    if (n.main) n.main.innerHTML = '<path class="wl-close" d="' + (cl.c || '') + '"/><path class="wl-yl" d="' + (cl.yl || '') + '"/><path class="wl-wh" d="' + (cl.wh || '') + '"/>';
    if (n.sub) n.sub.innerHTML = '<path class="wl-amv2" d="' + (am.a || '') + '"/><path class="wl-ma10" d="' + (am.ma || '') + '"/>';
    if (kvs[0]) kvs[0].innerHTML = '涨幅 <b class="' + signCls(s.real_pct) + '">' + fmtVal(s.real_pct, '%') + '</b><span class="wl-sep">·</span>主力 <b class="' + signCls(s.main_net) + '">' + fmtVal(s.main_net, '亿') + '</b>';
    if (kvs[1]) kvs[1].innerHTML = 'AMV <b class="' + signCls(s.amv_pct) + '">' + fmtVal(s.amv_pct, '%') + '</b><span class="wl-sep">·</span>权重 <b class="' + signCls(s.w_delta) + '">' + fmtVal(s.w_delta, 'pp') + '</b>';
  };

  const paintSectorLive = (code) => {
    const n = svgEls(code);
    if (!n) return;
    const kvs = n.el.querySelectorAll('.wl-kv2'), rec = S.secLive.get(code);
    if (!rec || !rec.ok || !rec.points || !rec.points.length) {
      if (n.main) n.main.innerHTML = emptySvg(24, '—（无当日轨迹）');
      if (n.sub) n.sub.innerHTML = '';
      if (kvs[0]) kvs[0].innerHTML = '涨幅 <b>—</b>';
      if (kvs[1]) kvs[1].innerHTML = 'AMV <b>—</b>';
      return;
    }
    const pts = rec.points, avg = [];
    let acc = 0, cnt = 0;
    for (const p of pts) { if (p.amv_pct != null) { acc += Number(p.amv_pct); cnt += 1; } avg.push(cnt ? acc / cnt : null); }
    const ext = extentOf([pts.map((p) => p.amv_pct).filter((v) => v != null), avg.filter((v) => v != null)], 0.08, 0.05);
    if (n.main) {
      n.main.innerHTML = ext
        ? '<path class="wl-live-px" d="' + intradayPath(pts, 'amv_pct', ext.lo, ext.hi, 40) + '"/><path class="wl-live-avg" d="' + intradayPath(avg.map((v) => ({ amv_pct: v })), 'amv_pct', ext.lo, ext.hi, 40) + '"/>'
        : emptySvg(24, '—（无当日轨迹）');
    }
    if (n.sub) n.sub.innerHTML = '';
    const last = pts[pts.length - 1] || {};
    if (kvs[0]) kvs[0].innerHTML = '涨幅 <b class="' + signCls(last.change_pct) + '">' + fmtVal(last.change_pct, '%') + '</b>';
    if (kvs[1]) kvs[1].innerHTML = 'AMV <b class="' + signCls(last.amv_pct) + '">' + fmtVal(last.amv_pct, '%') + '</b>';
  };

  const buildEodRec = (s) => {
    const rec = { at: Date.now(), empty: true };
    if (!s || !Array.isArray(s.c) || s.c.length < 2) return rec;
    const C = s.c, n = C.length;
    const O = Array.isArray(s.o) && s.o.length === n ? s.o : null, H = Array.isArray(s.h) && s.h.length === n ? s.h : null, L = Array.isArray(s.l) && s.l.length === n ? s.l : null;
    const V = Array.isArray(s.v) && s.v.length === n ? s.v : [], YL = s.y || s.yl || [], WH = s.w || s.wh || [];
    const priceGroups = O && H && L ? [O, H, L, C] : [C];
    const rawExt = extentOf(priceGroups, 0.06, 0.01);
    if (!rawExt) return rec;
    const lo = rawExt.lo, hi = rawExt.hi + (rawExt.hi - rawExt.lo) * 0.18, rg = (hi - lo) || 1;
    const yOf = (val) => (1 - (Number(val) - lo) / rg) * MAIN_H;
    const step = 100 / n, bw = Math.max(0.6, step * 0.66), dirs = new Array(n).fill(true);
    let mainHtml = '';
    if (O && H && L) {
      let candles = '';
      for (let i = 0; i < n; i += 1) {
        const c = Number(C[i]);
        if (!Number.isFinite(c)) continue;
        const o = Number.isFinite(Number(O[i])) ? Number(O[i]) : c;
        const h = Number.isFinite(Number(H[i])) ? Number(H[i]) : Math.max(o, c);
        const l = Number.isFinite(Number(L[i])) ? Number(L[i]) : Math.min(o, c);
        const prevC = i > 0 && Number.isFinite(Number(C[i - 1])) ? Number(C[i - 1]) : o;
        dirs[i] = c > o || (c === o && c >= prevC);
        const cls = dirs[i] ? 'is-up' : 'is-dn', cx = (i + 0.5) * step, yO = yOf(o), yC = yOf(c);
        candles += '<line x1="' + cx.toFixed(2) + '" y1="' + yOf(h).toFixed(2) + '" x2="' + cx.toFixed(2) + '" y2="' + yOf(l).toFixed(2) + '" class="wl-wick ' + cls + '"/>'
          + '<rect x="' + (cx - bw / 2).toFixed(2) + '" y="' + Math.min(yO, yC).toFixed(2) + '" width="' + bw.toFixed(2) + '" height="' + Math.max(0.7, Math.abs(yO - yC)).toFixed(2) + '" class="wl-body ' + cls + '"/>';
      }
      mainHtml = candles + '<path class="wl-yl" d="' + alignedLinePath(YL, lo, hi, MAIN_H, n) + '"/><path class="wl-wh" d="' + alignedLinePath(WH, lo, hi, MAIN_H, n) + '"/>';
    } else {
      for (let i = 0; i < n; i += 1) dirs[i] = !Number.isFinite(Number(C[i])) || !Number.isFinite(Number(C[i > 0 ? i - 1 : i])) || Number(C[i]) >= Number(C[i > 0 ? i - 1 : i]);
      mainHtml = '<path class="wl-close" d="' + sparkPath(C, lo, hi, MAIN_H) + '"/><path class="wl-yl" d="' + sparkPath(YL, lo, hi, MAIN_H) + '"/><path class="wl-wh" d="' + sparkPath(WH, lo, hi, MAIN_H) + '"/>';
    }
    const vmax = V.reduce((m, v) => (Number.isFinite(Number(v)) && Number(v) > m ? Number(v) : m), 0);
    let subHtml = '';
    if (vmax > 0) {
      for (let i = 0; i < n; i += 1) {
        const vv = Number(V[i]);
        if (!Number.isFinite(vv) || vv <= 0) continue;
        const vh = Math.max(0.5, (vv / vmax) * (SUB_H - 2));
        subHtml += '<rect x="' + ((i + 0.5) * step - bw / 2).toFixed(2) + '" y="' + (SUB_H - vh).toFixed(2) + '" width="' + bw.toFixed(2) + '" height="' + vh.toFixed(2) + '" class="wl-vol ' + (dirs[i] ? 'is-up' : 'is-dn') + '"/>';
      }
    }
    return { at: Date.now(), empty: false, date: s.t, mainHtml, subHtml };
  };

  const loadStockEod = async (code) => {
    let rec = { at: Date.now(), empty: true };
    try {
      const k = await api.get('/api/kline/' + encodeURIComponent(code) + '?period=d&limit=160');
      if (k && Array.isArray(k.bars) && k.bars.length >= 2) {
        const bars = k.bars.slice(-45);
        rec = buildEodRec({ t: bars[bars.length - 1].t, o: bars.map((b) => b.o), h: bars.map((b) => b.h), l: bars.map((b) => b.l), c: bars.map((b) => b.c), v: bars.map((b) => b.v), y: bars.map((b) => b.yellow), w: bars.map((b) => b.white) });
      }
    } catch (e) {}
    S.eod.set(code, rec);
    return rec;
  };
  const loadStockSparks = async (codes) => {
    const uniq = [...new Set(codes.filter(Boolean))];
    if (!uniq.length) return new Map();
    try {
      const r = await api.get('/api/p/kline/sparks?codes=' + encodeURIComponent(uniq.join(',')) + '&tail=45&limit=160&ohlcv=1');
      if (!r || !r.items) return null;
      return new Map(uniq.map((c) => [c, buildEodRec(r.items[c])]));
    } catch (e) { return null; }
  };
  const loadStockLive = async (code) => {
    let rec = { at: Date.now(), ok: false };
    try {
      const k = await api.get('/api/intraday/' + encodeURIComponent(code));
      if (k && Array.isArray(k.points) && k.points.length) rec = { at: rec.at, ok: true, points: k.points, date: k.date, prev_close: k.prev_close };
    } catch (e) {}
    S.live.set(code, rec);
    return rec;
  };
  const loadSectorEod = async (level, codes) => {
    let map = {};
    try { map = (await api.get('/api/p/sector/card?level=' + encodeURIComponent(level) + '&days=60&win=5&codes=' + encodeURIComponent(codes.join(',')))) || {}; } catch (e) {}
    S.secEod.set('L:' + level + ':' + codes.slice().sort().join(','), { at: Date.now(), map });
  };
  const loadSectorLive = async (codes) => {
    let map = {};
    try { map = ((await api.get('/api/p/sector/intraday?codes=' + encodeURIComponent(codes.join(',')))) || {}).codes || {}; } catch (e) {}
    for (const code of codes) {
      const v = map[code];
      S.secLive.set(code, (v && Array.isArray(v.points) && v.points.length) ? { at: Date.now(), ok: true, points: v.points } : { at: Date.now(), ok: false });
    }
    S.secLive.set('S:' + codes.slice().sort().join(','), { at: Date.now(), map });
  };

  const hydrateLiveStocks = (stocks) => {
    const seq = ++S.liveSeq;
    for (const it of stocks) if (fresh(S.live.get(it.code), LIVE_TTL)) paintStockLive(it.code);
    const codes = stocks.filter((x) => !fresh(S.live.get(x.code), LIVE_TTL)).map((x) => x.code);
    runQueue(codes, () => S.alive && seq === S.liveSeq, (code) => loadStockLive(code).then(() => { if (S.alive && seq === S.liveSeq) paintStockLive(code); }), (code) => fresh(S.live.get(code), LIVE_TTL));
  };
  const hydrateEodOneByOne = (todo, seq) => runQueue(todo, () => S.alive && seq === S.eodSeq, (it) => loadStockEod(it.code).then(() => { if (S.alive && seq === S.eodSeq) paintStockEod(it.code); }));

      const hydrateEodStocks = (stocks) => {
        const seq = ++S.eodSeq;
        for (const it of stocks) if (fresh(S.eod.get(it.code), EOD_TTL)) paintStockEod(it.code);
        const todo = stocks.filter((it) => !fresh(S.eod.get(it.code), EOD_TTL));
        if (!todo.length) return;
        loadStockSparks(todo.map((it) => it.code)).then((recs) => {
          if (!S.alive || seq !== S.eodSeq) return;
          if (!recs) { hydrateEodOneByOne(todo, seq); return; }
          for (const it of todo) { S.eod.set(it.code, recs.get(it.code) || { at: Date.now(), empty: true }); paintStockEod(it.code); }
        }).catch(() => { if (S.alive && seq === S.eodSeq) hydrateEodOneByOne(todo, seq); });
      };

  const hydrate = () => {
    if (!S.alive) return;
    const items = groupItems();
    for (const it of items) (it.kind === 'sector' ? (S.mode === 'live' ? paintSectorLive : paintSectorEod) : (S.mode === 'live' ? paintStockLive : paintStockEod))(it.code);
    if (!items.length) return;
    const stocks = items.filter((x) => x.kind === 'stock'), sectors = items.filter((x) => x.kind === 'sector');
    if (S.mode === 'live') {
      if (stocks.length) hydrateLiveStocks(stocks);
      if (sectors.length) {
        const codes = sectors.map((x) => x.code);
        if (fresh(S.secLive.get('S:' + codes.slice().sort().join(',')), LIVE_TTL)) codes.forEach(paintSectorLive);
        else loadSectorLive(codes).then(() => { if (S.alive) codes.forEach(paintSectorLive); }).catch(() => {});
      }
      return;
    }
    hydrateEodStocks(stocks);
    const byLevel = new Map();
    for (const it of sectors) { const l = it.level || 'L2'; if (!byLevel.has(l)) byLevel.set(l, []); byLevel.get(l).push(it.code); }
    byLevel.forEach((codes, lvl) => {
      if (fresh(S.secEod.get('L:' + lvl + ':' + codes.slice().sort().join(',')), SECTOR_TTL)) codes.forEach(paintSectorEod);
      else loadSectorEod(lvl, codes).then(() => { if (S.alive) codes.forEach(paintSectorEod); }).catch(() => {});
    });
  };

  return { hydrate };
}
