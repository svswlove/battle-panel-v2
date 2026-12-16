/** intraday 卡 · 核心指数 3×3 矩阵 · 日 K 线模式（懒加载近 55 根日 K + 黄白均线 + 成交量柱）。 */

import { esc, num, pct, fmtAmount } from './format.js';
import { CONCURRENCY, PRICE_H, VIEW_W, VOL_H, finite, pool } from './indexgrid_calc.js';

export const KLINE_SHOW_N = 55, KLINE_FETCH_LIMIT = 180;

const fmtDate = (d, full) => {
  const s = String(d || '').replace(/[^0-9]/g, '');
  return s.length !== 8 ? String(d || '') : `${full ? s.slice(0, 4) + '-' : ''}${s.slice(4, 6)}-${s.slice(6, 8)}`;
};

export function prepareKlineBars(payload, showN = KLINE_SHOW_N) {
  const raw = (payload && Array.isArray(payload.bars)) ? payload.bars : [];
  if (!raw.length) return { ok: false, bars: [], lo: 0, hi: 0, maxVol: 0 };
  const start = Math.max(0, raw.length - showN);
  const prevClose0 = start > 0 ? finite(raw[start - 1] && raw[start - 1].close) : null;
  const bars = [];
  let lo = Infinity, hi = -Infinity, maxVol = 0;
  const upd = (x) => { if (x != null) { if (x < lo) lo = x; if (x > hi) hi = x; } };
  for (let i = start; i < raw.length; i += 1) {
    const b = raw[i] || {}, o = finite(b.open), h = finite(b.high), l = finite(b.low), c = finite(b.close);
    if (o == null || h == null || l == null || c == null) continue;
    const prev = bars.length ? bars[bars.length - 1].close : prevClose0;
    const v = finite(b.amount) ?? finite(b.volume) ?? 0, yw = finite(b.yellow), wt = finite(b.white);
    upd(l); upd(h); upd(yw); upd(wt);
    if (v > maxVol) maxVol = v;
    bars.push({
      date: String(b.date || ''), open: o, high: h, low: l, close: c,
      pct: (prev != null && prev > 0) ? ((c / prev - 1) * 100) : null, vol: v, yellow: yw, white: wt, up: c >= o,
    });
  }
  if (!bars.length || !isFinite(lo) || !isFinite(hi)) return { ok: false, bars: [], lo: 0, hi: 0, maxVol: 0 };
  const pad = Math.max((hi - lo) * 0.08, hi * 0.002);
  return { ok: true, bars, lo: lo - pad, hi: hi + pad, maxVol };
}

export function buildKlineSvgPaths(prep, w = VIEW_W, priceH = PRICE_H, volH = VOL_H) {
  if (!prep || !prep.ok || !prep.bars.length) {
    return { wickUp: '', wickDn: '', bodyUp: '', bodyDn: '', yellow: '', white: '', volUp: '', volDn: '', cw: 4 };
  }
  const { bars, lo, hi, maxVol } = prep, n = bars.length, span = hi - lo || 1, step = w / Math.max(n, 1);
  const bw = Math.max(2, Math.min(8, step * 0.66)), halfB = bw / 2;
  const Y = (val) => priceH * (1 - (val - lo) / span);
  const wickUp = [], wickDn = [], bodyUp = [], bodyDn = [], volUp = [], volDn = [];
  const ma = { yellow: { d: '', pen: false }, white: { d: '', pen: false } };
  const stepMa = (key, xStr, val) => {
    const s = ma[key];
    if (val == null) { s.pen = false; return; }
    s.d += `${s.pen ? 'L' : 'M'}${xStr} ${Y(val).toFixed(1)} `; s.pen = true;
  };
  for (let i = 0; i < n; i += 1) {
    const b = bars[i], cx = (i + 0.5) * step, xStr = cx.toFixed(1);
    const yO = Y(b.open), yC = Y(b.close), top = Math.min(yO, yC), bh = Math.max(1.2, Math.abs(yC - yO));
    (b.up ? wickUp : wickDn).push(`M${xStr} ${Y(b.high).toFixed(1)}V${Y(b.low).toFixed(1)}`);
    (b.up ? bodyUp : bodyDn).push(`M${(cx - halfB).toFixed(1)} ${top.toFixed(1)}h${bw.toFixed(1)}v${bh.toFixed(1)}h-${bw.toFixed(1)}Z`);
    stepMa('yellow', xStr, b.yellow); stepMa('white', xStr, b.white);
    if (maxVol > 0 && b.vol > 0) {
      (b.up ? volUp : volDn).push(`M${xStr} ${volH}V${(volH - Math.max(0.8, (b.vol / maxVol) * volH)).toFixed(1)}`);
    }
  }
  return {
    wickUp: wickUp.join(' '), wickDn: wickDn.join(' '), bodyUp: bodyUp.join(' '), bodyDn: bodyDn.join(' '),
    yellow: ma.yellow.d.trim(), white: ma.white.d.trim(), volUp: volUp.join(' '), volDn: volDn.join(' '), cw: bw,
  };
}

function klineCellHtml(c) {
  const ts = esc(c.ts), nm = esc(c.name);
  return `<div class="ig-cell ig-kcell pv-card" data-kcode="${ts}" data-kname="${nm}" title="点击打开 K 线（含 9 指数池）">`
    + `<div class="ig-hd"><span class="ig-name" data-open-kline="${ts}" data-open-name="${nm}">${nm}</span><span class="ig-ro"><b>—</b></span></div>`
    + `<div class="ig-plot"><div class="ig-yax"><span></span><span></span><span></span></div><div class="ig-main">`
    + `<svg class="ig-price ig-kprice" viewBox="0 0 ${VIEW_W} ${PRICE_H}" preserveAspectRatio="none" aria-hidden="true">`
    + `<path class="ig-kw-up" d=""></path><path class="ig-kw-dn" d=""></path><path class="ig-kb-up" d=""></path>`
    + `<path class="ig-kb-dn" d=""></path><path class="ig-k-white" d=""></path><path class="ig-k-yellow" d=""></path></svg>`
    + `<svg class="ig-vol" viewBox="0 0 ${VIEW_W} ${VOL_H}" preserveAspectRatio="none" aria-hidden="true">`
    + `<path class="ig-vup" d=""></path><path class="ig-vdown" d=""></path></svg><span class="ig-cur" aria-hidden="true"></span></div></div>`
    + `<div class="ig-time ig-ktime"><span></span><span></span><span></span></div></div>`;
}

function barReadout(bar) {
  if (!bar) return '<b>—</b>';
  const tone = bar.pct == null ? '' : (bar.pct > 0 ? 'it-up' : (bar.pct < 0 ? 'it-down' : ''));
  return `<span class="ig-kdate">${esc(fmtDate(bar.date, false))}</span><b>${esc(num(bar.close, 2))}</b>`
    + (bar.pct != null ? `<i class="ig-pct ${tone}">${esc(pct(bar.pct, 2))}</i>` : '')
    + (bar.vol > 0 ? `<span class="ig-amt">${esc(fmtAmount(bar.vol))}</span>` : '');
}

const PATH_MAP = [['wUp', 'wickUp'], ['wDn', 'wickDn'], ['bUp', 'bodyUp'], ['bDn', 'bodyDn'],
  ['lWhite', 'white'], ['lYellow', 'yellow'], ['vUp', 'volUp'], ['vDn', 'volDn']];

export function ensureKlineCells(st) {
  const host = st.dom && st.dom.kgrid;
  if (!host || (st.kCells && st.kCells.length === st.codes.length && st.kCells.every((c, i) => c.ts === st.codes[i].ts))) return;
  host.innerHTML = st.codes.map(klineCellHtml).join('');
  st.kCells = Array.from(host.querySelectorAll('.ig-kcell')).map((el, i) => {
    const q = (s) => el.querySelector(s);
    return {
      ts: st.codes[i].ts, name: st.codes[i].name, el, ro: q('.ig-ro'), cur: q('.ig-cur'), main: q('.ig-main'),
      yax: Array.from(el.querySelectorAll('.ig-yax span')), times: Array.from(el.querySelectorAll('.ig-ktime span')),
      wUp: q('.ig-kw-up'), wDn: q('.ig-kw-dn'), bUp: q('.ig-kb-up'), bDn: q('.ig-kb-dn'),
      lWhite: q('.ig-k-white'), lYellow: q('.ig-k-yellow'), vUp: q('.ig-vup'), vDn: q('.ig-vdown'), sig: '',
    };
  });
}

export function paintKline(st) {
  if (!st || !st.alive || !st.dom || !st.dom.kgrid) return;
  ensureKlineCells(st);
  (st.kCells || []).forEach((cell) => {
    const prep = st.kBars && st.kBars[cell.ts];
    if (!prep || !prep.ok) { cell.ro.innerHTML = '<b>加载中…</b>'; return; }
    const last = prep.bars[prep.bars.length - 1];
    const sig = [prep.bars.length, last.date, last.close, prep.lo.toFixed(2), prep.hi.toFixed(2)].join('|');
    if (sig !== cell.sig) {
      cell.sig = sig;
      const p = buildKlineSvgPaths(prep, VIEW_W, PRICE_H, VOL_H);
      PATH_MAP.forEach(([k, pk]) => cell[k].setAttribute('d', p[pk]));
      [prep.hi, (prep.hi + prep.lo) / 2, prep.lo].forEach((v, i) => { cell.yax[i].textContent = num(v, 0); });
      const mid = prep.bars[Math.floor(prep.bars.length / 2)];
      [prep.bars[0].date, mid ? mid.date : '', last.date].forEach((d, i) => { cell.times[i].textContent = fmtDate(d, false); });
    }
    if (st.kCursor == null) cell.ro.innerHTML = barReadout(last);
  });
}

function applyKlineCursor(st, frac) {
  (st.kCells || []).forEach((cell) => {
    const prep = st.kBars && st.kBars[cell.ts], on = frac != null && prep && prep.ok && prep.bars.length > 0;
    cell.el.classList.toggle('ig-on', !!on);
    if (on) {
      const idx = Math.max(0, Math.min(prep.bars.length - 1, Math.round(frac * (prep.bars.length - 1))));
      cell.cur.style.left = (((idx + 0.5) / prep.bars.length) * 100).toFixed(2) + '%';
      cell.ro.innerHTML = barReadout(prep.bars[idx]);
    } else if (prep && prep.ok) cell.ro.innerHTML = barReadout(prep.bars[prep.bars.length - 1]);
  });
}

export function bindKlineEvents(st, sig) {
  const kgrid = st.dom && st.dom.kgrid;
  if (!kgrid) return;
  kgrid.addEventListener('pointermove', (ev) => {
    const el = ev.target && ev.target.closest ? ev.target.closest('.ig-kcell') : null;
    const rect = el && el.querySelector('.ig-main')?.getBoundingClientRect();
    if (!rect || !(rect.width > 0)) return;
    st.kCursor = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    applyKlineCursor(st, st.kCursor);
  }, sig);
  kgrid.addEventListener('pointerleave', () => { if (st.kCursor != null) { st.kCursor = null; applyKlineCursor(st, null); } }, sig);
  kgrid.addEventListener('click', (ev) => {
    const cellEl = ev.target && ev.target.closest ? ev.target.closest('.ig-kcell') : null;
    const code = cellEl && cellEl.getAttribute('data-kcode');
    if (!code || typeof CustomEvent !== 'function') return;
    cellEl.dispatchEvent(new CustomEvent('panel:open-kline', {
      bubbles: true, cancelable: true,
      detail: { code, name: cellEl.getAttribute('data-kname') || code, list: (st.codes || []).map((c) => ({ code: c.ts, name: c.name })) },
    }));
  }, sig);
}

export async function loadKline(st) {
  if (!st || !st.alive || !st.api || !st.codes.length) return;
  if (!st.kBars) st.kBars = Object.create(null);
  const missing = st.codes.filter((c) => !st.kBars[c.ts]);
  ensureKlineCells(st);
  if (!missing.length) { paintKline(st); return; }
  if (st.kLoading) return;
  st.kLoading = true;
  try {
    const rows = await pool(missing, CONCURRENCY, (c) => st.api.get(
      '/api/p/kline/bars/' + encodeURIComponent(c.ts) + '?limit=' + KLINE_FETCH_LIMIT).catch(() => null));
    if (!st.alive) return;
    rows.forEach((r, i) => { const p = prepareKlineBars(r, KLINE_SHOW_N); if (p.ok) st.kBars[missing[i].ts] = p; });
    paintKline(st);
  } finally { st.kLoading = false; }
}
