// 自选池火花图绘制与批量/实时走势拉取（复用 /web/shared/svg.js）
import { sparkPath, extentOf, intradayPath } from '/web/shared/svg.js';
import { EOD_TTL, LIVE_TTL, SECTOR_TTL, signCls } from './css.js';

export const fresh = (rec, ttl) => !!rec && (Date.now() - rec.at) < ttl;

const MAIN_H = 64;
const SUB_H = 22;

const alignedLinePath = (arr, lo, hi, h, n) => {
  const rg = (hi - lo) || 1;
  const step = n > 0 ? 100 / n : 100;
  let d = '';
  let first = true;
  for (let i = 0; i < n; i += 1) {
    const v = arr && arr[i];
    if (v == null || !Number.isFinite(Number(v))) continue;
    const x = (i + 0.5) * step;
    const y = (1 - (Number(v) - lo) / rg) * h;
    d += (first ? 'M' : ' L') + x.toFixed(2) + ' ' + y.toFixed(2);
    first = false;
  }
  return d;
};

export function createSparkHydrator({ S, api, groupItems }) {
  const sectorCodesOf = (level) => groupItems()
    .filter((x) => x.kind === 'sector' && (x.level || 'L2') === level)
    .map((x) => x.code);

  const paintStockEod = (code) => {
    const el = S.els.get(code);
    const s = S.eod.get(code);
    if (!el || !s) return;
    const main = el.querySelector('.wl-main');
    const sub = el.querySelector('.wl-sub');
    if (s.empty || !s.mainHtml) {
      if (main) main.innerHTML = '<text x="50" y="36" text-anchor="middle" class="wl-empty">—</text>';
      if (sub) sub.innerHTML = '';
      return;
    }
    if (main) main.innerHTML = s.mainHtml;
    if (sub) sub.innerHTML = s.subHtml || '';
  };

  const paintStockLive = (code) => {
    const el = S.els.get(code);
    if (!el) return;
    const main = el.querySelector('.wl-main');
    const sub = el.querySelector('.wl-sub');
    const rec = S.live.get(code);
    if (!rec || !rec.ok || !rec.points || !rec.points.length) {
      if (main) main.innerHTML = '<text x="50" y="36" text-anchor="middle" class="wl-empty">—</text>';
      if (sub) sub.innerHTML = '';
      return;
    }
    const pts = rec.points;
    const cl = pts.map((p) => p.close).filter((v) => v != null);
    const av = pts.map((p) => p.avg).filter((v) => v != null);
    const rawExt = extentOf([cl, av], 0.08, 0.01);
    const ext = rawExt ? { lo: rawExt.lo, hi: rawExt.hi + (rawExt.hi - rawExt.lo) * 0.22 } : null;
    if (main) {
      main.innerHTML = ext
        ? '<path class="wl-live-px" d="' + intradayPath(pts, 'close', ext.lo, ext.hi, MAIN_H) + '"/>'
          + '<path class="wl-live-avg" d="' + intradayPath(pts, 'avg', ext.lo, ext.hi, MAIN_H) + '"/>'
        : '<text x="50" y="36" text-anchor="middle" class="wl-empty">—</text>';
    }
    const vols = pts.map((p) => Number(p.volume) || 0);
    let vmax = 1;
    for (const v of vols) if (v > vmax) vmax = v;
    const n = pts.length;
    const bw = n > 1 ? 100 / n : 100;
    let bars = '';
    for (let i = 0; i < n; i += 1) {
      const vh = (vols[i] / vmax) * (SUB_H - 2);
      const curC = Number(pts[i].close);
      const prevC = i > 0 ? Number(pts[i - 1].close) : Number(rec.prev_close != null ? rec.prev_close : curC);
      const dir = (Number.isFinite(curC) && Number.isFinite(prevC)) ? (curC >= prevC ? ' is-up' : ' is-dn') : '';
      bars += '<rect x="' + ((i / n) * 100).toFixed(2) + '" y="' + (SUB_H - vh).toFixed(2)
        + '" width="' + Math.max(0.3, bw * 0.7).toFixed(2) + '" height="' + vh.toFixed(2)
        + '" class="wl-live-vol' + dir + '"/>';
    }
    if (sub) sub.innerHTML = bars;
  };

  const paintSectorEod = (code) => {
    const el = S.els.get(code);
    if (!el) return;
    const lvl = el.dataset.level || 'L2';
    const bucket = S.secEod.get('L:' + lvl + ':' + sectorCodesOf(lvl).slice().sort().join(','));
    const s = bucket && bucket.map && bucket.map[code];
    if (!s) return;
    const main = el.querySelector('.wl-main');
    const sub = el.querySelector('.wl-sub');
    const cl = s.close || {};
    const am = s.amv || {};
    if (main) {
      main.innerHTML = '<path class="wl-close" d="' + (cl.c || '') + '"/><path class="wl-yl" d="'
        + (cl.yl || '') + '"/><path class="wl-wh" d="' + (cl.wh || '') + '"/>';
    }
    if (sub) sub.innerHTML = '<path class="wl-amv2" d="' + (am.a || '') + '"/><path class="wl-ma10" d="'
      + (am.ma || '') + '"/>';
    const kvs = el.querySelectorAll('.wl-kv2');
    const f = (v, u) => (v == null || !isFinite(Number(v)) ? '—' : ((Number(v) > 0 ? '+' : '') + Number(v).toFixed(2) + u));
    if (kvs[0]) {
      kvs[0].innerHTML = '涨幅 <b class="' + signCls(s.real_pct) + '">' + f(s.real_pct, '%') + '</b>'
        + '<span class="wl-sep">·</span>主力 <b class="' + signCls(s.main_net) + '">' + f(s.main_net, '亿') + '</b>';
    }
    if (kvs[1]) {
      kvs[1].innerHTML = 'AMV <b class="' + signCls(s.amv_pct) + '">' + f(s.amv_pct, '%') + '</b>'
        + '<span class="wl-sep">·</span>权重 <b class="' + signCls(s.w_delta) + '">' + f(s.w_delta, 'pp') + '</b>';
    }
  };

  const paintSectorLive = (code) => {
    const el = S.els.get(code);
    if (!el) return;
    const main = el.querySelector('.wl-main');
    const sub = el.querySelector('.wl-sub');
    const kvs = el.querySelectorAll('.wl-kv2');
    const rec = S.secLive.get(code);
    const f = (v, u) => (v == null || !isFinite(Number(v)) ? '—' : ((Number(v) > 0 ? '+' : '') + Number(v).toFixed(2) + u));
    if (!rec || !rec.ok || !rec.points || !rec.points.length) {
      if (main) main.innerHTML = '<text x="50" y="24" text-anchor="middle" class="wl-empty">—（无当日轨迹）</text>';
      if (sub) sub.innerHTML = '';
      if (kvs[0]) kvs[0].innerHTML = '涨幅 <b>—</b>';
      if (kvs[1]) kvs[1].innerHTML = 'AMV <b>—</b>';
      return;
    }
    const pts = rec.points;
    const ap = pts.map((p) => p.amv_pct).filter((v) => v != null);
    let acc = 0, cnt = 0;
    const avg = [];
    for (const p of pts) {
      if (p.amv_pct != null) { acc += Number(p.amv_pct); cnt += 1; }
      avg.push(cnt ? acc / cnt : null);
    }
    const ext = extentOf([ap, avg.filter((v) => v != null)], 0.08, 0.05);
    if (main) {
      main.innerHTML = ext
        ? '<path class="wl-live-px" d="' + intradayPath(pts, 'amv_pct', ext.lo, ext.hi, 40) + '"/>'
          + '<path class="wl-live-avg" d="'
          + intradayPath(avg.map((v) => ({ amv_pct: v })), 'amv_pct', ext.lo, ext.hi, 40) + '"/>'
        : '<text x="50" y="24" text-anchor="middle" class="wl-empty">—（无当日轨迹）</text>';
    }
    if (sub) sub.innerHTML = '';
    const last = pts[pts.length - 1] || {};
    if (kvs[0]) kvs[0].innerHTML = '涨幅 <b class="' + signCls(last.change_pct) + '">' + f(last.change_pct, '%') + '</b>';
    if (kvs[1]) kvs[1].innerHTML = 'AMV <b class="' + signCls(last.amv_pct) + '">' + f(last.amv_pct, '%') + '</b>';
  };

  const paintCached = () => {
    for (const it of groupItems()) {
      if (it.kind === 'sector') {
        if (S.mode === 'live') paintSectorLive(it.code);
        else paintSectorEod(it.code);
      } else if (S.mode === 'live') paintStockLive(it.code);
      else paintStockEod(it.code);
    }
  };

  const buildEodRec = (s) => {
    const rec = { at: Date.now(), empty: true };
    if (!s || !Array.isArray(s.c) || s.c.length < 2) return rec;
    const C = s.c;
    const n = C.length;
    const O = Array.isArray(s.o) && s.o.length === n ? s.o : null;
    const H = Array.isArray(s.h) && s.h.length === n ? s.h : null;
    const L = Array.isArray(s.l) && s.l.length === n ? s.l : null;
    const V = Array.isArray(s.v) && s.v.length === n ? s.v : [];
    const YL = s.y || s.yl || [];
    const WH = s.w || s.wh || [];
    const priceGroups = O && H && L ? [O, H, L, C] : [C];
    const rawExt = extentOf(priceGroups, 0.06, 0.01);
    if (!rawExt) return rec;
    // 顶部预留 18% 空间给压在 K 线图上方的名称/价格毛玻璃角标；超出主图区的均线由 .wl-main overflow:hidden 裁切
    const lo = rawExt.lo;
    const hi = rawExt.hi + (rawExt.hi - rawExt.lo) * 0.18;
    const rg = (hi - lo) || 1;
    const yOf = (val) => (1 - (Number(val) - lo) / rg) * MAIN_H;

    const step = 100 / n;
    const bw = Math.max(0.6, step * 0.66);
    let mainHtml = '';
    const dirs = new Array(n).fill(true);

    if (O && H && L) {
      let candles = '';
      for (let i = 0; i < n; i += 1) {
        const c = Number(C[i]);
        if (!Number.isFinite(c)) continue;
        const o = Number.isFinite(Number(O[i])) ? Number(O[i]) : c;
        const h = Number.isFinite(Number(H[i])) ? Number(H[i]) : Math.max(o, c);
        const l = Number.isFinite(Number(L[i])) ? Number(L[i]) : Math.min(o, c);
        const prevC = i > 0 && Number.isFinite(Number(C[i - 1])) ? Number(C[i - 1]) : o;
        const isUp = c > o || (c === o && c >= prevC);
        dirs[i] = isUp;
        const cls = isUp ? 'is-up' : 'is-dn';
        const cx = (i + 0.5) * step;
        const bx = cx - bw / 2;
        const yH = yOf(h);
        const yL = yOf(l);
        const yO = yOf(o);
        const yC = yOf(c);
        const yTop = Math.min(yO, yC);
        const bh = Math.max(0.7, Math.abs(yO - yC));
        candles += '<line x1="' + cx.toFixed(2) + '" y1="' + yH.toFixed(2)
          + '" x2="' + cx.toFixed(2) + '" y2="' + yL.toFixed(2) + '" class="wl-wick ' + cls + '"/>'
          + '<rect x="' + bx.toFixed(2) + '" y="' + yTop.toFixed(2)
          + '" width="' + bw.toFixed(2) + '" height="' + bh.toFixed(2) + '" class="wl-body ' + cls + '"/>';
      }
      mainHtml = candles
        + '<path class="wl-yl" d="' + alignedLinePath(YL, lo, hi, MAIN_H, n) + '"/>'
        + '<path class="wl-wh" d="' + alignedLinePath(WH, lo, hi, MAIN_H, n) + '"/>';
    } else {
      for (let i = 0; i < n; i += 1) {
        const c = Number(C[i]);
        const prevC = i > 0 ? Number(C[i - 1]) : c;
        dirs[i] = !Number.isFinite(c) || !Number.isFinite(prevC) || c >= prevC;
      }
      mainHtml = '<path class="wl-close" d="' + sparkPath(C, lo, hi, MAIN_H) + '"/>'
        + '<path class="wl-yl" d="' + sparkPath(YL, lo, hi, MAIN_H) + '"/>'
        + '<path class="wl-wh" d="' + sparkPath(WH, lo, hi, MAIN_H) + '"/>';
    }

    let vmax = 0;
    for (let i = 0; i < n; i += 1) {
      const vv = Number(V[i]);
      if (Number.isFinite(vv) && vv > vmax) vmax = vv;
    }
    let subHtml = '';
    if (vmax > 0) {
      for (let i = 0; i < n; i += 1) {
        const vv = Number(V[i]);
        if (!Number.isFinite(vv) || vv <= 0) continue;
        const vh = Math.max(0.5, (vv / vmax) * (SUB_H - 2));
        const bx = (i + 0.5) * step - bw / 2;
        subHtml += '<rect x="' + bx.toFixed(2) + '" y="' + (SUB_H - vh).toFixed(2)
          + '" width="' + bw.toFixed(2) + '" height="' + vh.toFixed(2)
          + '" class="wl-vol ' + (dirs[i] ? 'is-up' : 'is-dn') + '"/>';
      }
    }

    rec.at = Date.now();
    rec.empty = false;
    rec.date = s.t;
    rec.mainHtml = mainHtml;
    rec.subHtml = subHtml;
    return rec;
  };

  const loadStockEod = async (code) => {
    let rec = { at: Date.now(), empty: true };
    try {
      const k = await api.get('/api/kline/' + encodeURIComponent(code) + '?period=d&limit=160');
      if (k && Array.isArray(k.bars) && k.bars.length >= 2) {
        const bars = k.bars.slice(-45);
        rec = buildEodRec({
          t: bars[bars.length - 1].t,
          o: bars.map((b) => b.o), h: bars.map((b) => b.h), l: bars.map((b) => b.l),
          c: bars.map((b) => b.c), v: bars.map((b) => b.v),
          y: bars.map((b) => b.yellow), w: bars.map((b) => b.white),
        });
      }
    } catch (e) { rec.empty = true; }
    S.eod.set(code, rec);
    return rec;
  };

  const loadStockSparks = async (codes) => {
    const uniq = [...new Set(codes.filter(Boolean))];
    if (!uniq.length) return new Map();
    try {
      const r = await api.get('/api/p/kline/sparks?codes=' + encodeURIComponent(uniq.join(',')) + '&tail=45&limit=160&ohlcv=1');
      const items = (r && r.items) || null;
      if (!items) return null;
      const out = new Map();
      for (const code of uniq) out.set(code, buildEodRec(items[code]));
      return out;
    } catch (e) { return null; }
  };

  const loadStockLive = async (code) => {
    let rec = { at: Date.now(), ok: false };
    try {
      const k = await api.get('/api/intraday/' + encodeURIComponent(code));
      if (k && Array.isArray(k.points) && k.points.length) {
        rec = { at: rec.at, ok: true, points: k.points, date: k.date, prev_close: k.prev_close };
      }
    } catch (e) { rec = { at: rec.at, ok: false }; }
    S.live.set(code, rec);
    return rec;
  };

  const loadSectorEod = async (level, codes) => {
    const key = 'L:' + level + ':' + codes.slice().sort().join(',');
    let map = {};
    try {
      map = (await api.get('/api/p/sector/card?level=' + encodeURIComponent(level)
        + '&days=60&win=5&codes=' + encodeURIComponent(codes.join(',')))) || {};
    } catch (e) { map = {}; }
    S.secEod.set(key, { at: Date.now(), map });
    return map;
  };

  const loadSectorLive = async (codes) => {
    const key = 'S:' + codes.slice().sort().join(',');
    let map = {};
    try {
      const d = await api.get('/api/p/sector/intraday?codes=' + encodeURIComponent(codes.join(',')));
      map = (d && d.codes) || {};
    } catch (e) { map = {}; }
    for (const code of codes) {
      const v = map[code];
      S.secLive.set(code, (v && Array.isArray(v.points) && v.points.length)
        ? { at: Date.now(), ok: true, points: v.points } : { at: Date.now(), ok: false });
    }
    S.secLive.set(key, { at: Date.now(), map });
    return map;
  };

  const hydrateLiveStocks = (stocks) => {
    const seq = ++S.liveSeq;
    for (const it of stocks) {
      if (fresh(S.live.get(it.code), LIVE_TTL)) paintStockLive(it.code);
    }
    const codes = stocks.filter((x) => !fresh(S.live.get(x.code), LIVE_TTL)).map((x) => x.code);
    if (!codes.length) return;
    let i = 0, running = 0;
    const next = () => {
      if (!S.alive || seq !== S.liveSeq || (i >= codes.length && running === 0)) return;
      while (running < 8 && i < codes.length) {
        const code = codes[i++];
        if (fresh(S.live.get(code), LIVE_TTL)) continue;
        running += 1;
        loadStockLive(code).then(() => {
          running -= 1;
          if (S.alive && seq === S.liveSeq) paintStockLive(code);
          next();
        }).catch(() => { running -= 1; next(); });
      }
    };
    next();
  };

  const hydrateEodOneByOne = (todo, seq) => {
    let i = 0, running = 0;
    const next = () => {
      if (!S.alive || seq !== S.eodSeq || (i >= todo.length && running === 0)) return;
      while (running < 8 && i < todo.length) {
        const code = todo[i++].code;
        running += 1;
        loadStockEod(code).then(() => {
          running -= 1;
          if (S.alive && seq === S.eodSeq) paintStockEod(code);
          next();
        }).catch(() => { running -= 1; next(); });
      }
    };
    next();
  };

      const hydrateEodStocks = (stocks) => {
        const seq = ++S.eodSeq;
        for (const it of stocks) {
          if (fresh(S.eod.get(it.code), EOD_TTL)) paintStockEod(it.code);
        }
        const todo = stocks.filter((it) => !fresh(S.eod.get(it.code), EOD_TTL));
        if (!todo.length) return;
        loadStockSparks(todo.map((it) => it.code)).then((recs) => {
          if (!S.alive || seq !== S.eodSeq) return;
          if (!recs) { hydrateEodOneByOne(todo, seq); return; }
          for (const it of todo) {
            const rec = recs.get(it.code) || { at: Date.now(), empty: true };
            S.eod.set(it.code, rec);
            paintStockEod(it.code);
          }
        }).catch(() => {
          if (S.alive && seq === S.eodSeq) hydrateEodOneByOne(todo, seq);
        });
      };

  const hydrate = () => {
    if (!S.alive) return;
    paintCached();
    const items = groupItems();
    if (!items.length) return;
    const stocks = items.filter((x) => x.kind === 'stock');
    const sectors = items.filter((x) => x.kind === 'sector');
    if (S.mode === 'live') {
      if (stocks.length) hydrateLiveStocks(stocks);
      if (sectors.length) {
        const codes = sectors.map((x) => x.code);
        const key = 'S:' + codes.slice().sort().join(',');
        if (fresh(S.secLive.get(key), LIVE_TTL)) {
          for (const code of codes) paintSectorLive(code);
        } else {
          loadSectorLive(codes).then(() => {
            if (!S.alive) return;
            for (const code of codes) paintSectorLive(code);
          }).catch(() => {});
        }
      }
      return;
    }
    hydrateEodStocks(stocks);
    if (!sectors.length) return;
    const byLevel = new Map();
    for (const it of sectors) {
      const lvl = it.level || 'L2';
      if (!byLevel.has(lvl)) byLevel.set(lvl, []);
      byLevel.get(lvl).push(it.code);
    }
    byLevel.forEach((codes, lvl) => {
      const cached = S.secEod.get('L:' + lvl + ':' + codes.slice().sort().join(','));
      if (fresh(cached, SECTOR_TTL)) { for (const c of codes) paintSectorEod(c); return; }
      loadSectorEod(lvl, codes).then(() => {
        if (!S.alive) return;
        for (const c of codes) paintSectorEod(c);
      }).catch(() => {});
    });
  };

  return { hydrate };
}
