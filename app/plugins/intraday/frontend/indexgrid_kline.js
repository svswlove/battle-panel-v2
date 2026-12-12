/**
 * intraday 卡 · 核心指数 3×3 矩阵 · 日 K 线模式（懒加载近 55 根日 K + 黄白均线 + 成交量柱）。
 * 零裸色值、import 期零 DOM 副作用、只读 /api/p/kline/bars/{code}?limit=180。
 */

import { esc, num, pct, fmtAmount } from './format.js';
import { CONCURRENCY, PRICE_H, VIEW_W, VOL_H, pool } from './indexgrid_calc.js';

export const KLINE_SHOW_N = 55;
export const KLINE_FETCH_LIMIT = 180;

const finite = (v) => {
  if (v == null || v === '') return null;
  const n = Number(v);
  return isFinite(n) ? n : null;
};

/** 格式化日期 YYYYMMDD → MM-DD 或 YYYY-MM-DD */
function fmtDate(d, full) {
  const s = String(d || '').replace(/[^0-9]/g, '');
  if (s.length !== 8) return String(d || '');
  return full ? (s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8)) : (s.slice(4, 6) + '-' + s.slice(6, 8));
}

/** 截取近 N 根并计算每根涨跌幅（纯函数，便于单测） */
export function prepareKlineBars(payload, showN = KLINE_SHOW_N) {
  const raw = (payload && Array.isArray(payload.bars)) ? payload.bars : [];
  if (!raw.length) return { ok: false, bars: [], lo: 0, hi: 0, maxVol: 0 };
  const start = Math.max(0, raw.length - showN);
  const prevClose0 = start > 0 ? finite(raw[start - 1] && raw[start - 1].close) : null;
  const slice = raw.slice(start);
  const bars = [];
  let lo = Infinity;
  let hi = -Infinity;
  let maxVol = 0;
  for (let i = 0; i < slice.length; i += 1) {
    const b = slice[i] || {};
    const o = finite(b.open);
    const h = finite(b.high);
    const l = finite(b.low);
    const c = finite(b.close);
    if (o == null || h == null || l == null || c == null) continue;
    const prev = bars.length ? bars[bars.length - 1].close : prevClose0;
    const chgPct = (prev != null && prev > 0) ? ((c / prev - 1) * 100) : null;
    const v = finite(b.amount) ?? finite(b.volume) ?? 0;
    const yw = finite(b.yellow);
    const wt = finite(b.white);
    if (l < lo) lo = l;
    if (h > hi) hi = h;
    if (yw != null) { if (yw < lo) lo = yw; if (yw > hi) hi = yw; }
    if (wt != null) { if (wt < lo) lo = wt; if (wt > hi) hi = wt; }
    if (v > maxVol) maxVol = v;
    bars.push({
      date: String(b.date || ''),
      open: o,
      high: h,
      low: l,
      close: c,
      pct: chgPct,
      vol: v,
      yellow: yw,
      white: wt,
      up: c >= o,
    });
  }
  if (!bars.length || !isFinite(lo) || !isFinite(hi)) {
    return { ok: false, bars: [], lo: 0, hi: 0, maxVol: 0 };
  }
  const pad = Math.max((hi - lo) * 0.08, hi * 0.002);
  return { ok: true, bars, lo: lo - pad, hi: hi + pad, maxVol };
}

/** 生成蜡烛图 + 黄白均线 + 底部成交量柱 SVG 路径（纯函数） */
export function buildKlineSvgPaths(prep, w = VIEW_W, priceH = PRICE_H, volH = VOL_H) {
  if (!prep || !prep.ok || !prep.bars.length) {
    return { wickUp: '', wickDn: '', bodyUp: '', bodyDn: '', yellow: '', white: '', volUp: '', volDn: '', cw: 4 };
  }
  const bars = prep.bars;
  const n = bars.length;
  const span = prep.hi - prep.lo || 1;
  const step = w / Math.max(n, 1);
  const bw = Math.max(2, Math.min(8, step * 0.66));
  const halfB = bw / 2;
  const Y = (val) => priceH * (1 - (val - prep.lo) / span);
  const X = (i) => (i + 0.5) * step;

  const wickUp = [];
  const wickDn = [];
  const bodyUp = [];
  const bodyDn = [];
  const volUp = [];
  const volDn = [];
  let yPath = '';
  let wPath = '';
  let yPen = false;
  let wPen = false;

  for (let i = 0; i < n; i += 1) {
    const b = bars[i];
    const cx = X(i);
    const xStr = cx.toFixed(1);
    const yH = Y(b.high);
    const yL = Y(b.low);
    const yO = Y(b.open);
    const yC = Y(b.close);
    const top = Math.min(yO, yC);
    const bh = Math.max(1.2, Math.abs(yC - yO));

    const wCmd = 'M' + xStr + ' ' + yH.toFixed(1) + 'V' + yL.toFixed(1);
    const bCmd = 'M' + (cx - halfB).toFixed(1) + ' ' + top.toFixed(1)
      + 'h' + bw.toFixed(1) + 'v' + bh.toFixed(1) + 'h-' + bw.toFixed(1) + 'Z';
    if (b.up) { wickUp.push(wCmd); bodyUp.push(bCmd); }
    else { wickDn.push(wCmd); bodyDn.push(bCmd); }

    if (b.yellow != null) {
      yPath += (yPen ? 'L' : 'M') + xStr + ' ' + Y(b.yellow).toFixed(1) + ' ';
      yPen = true;
    } else {
      yPen = false;
    }
    if (b.white != null) {
      wPath += (wPen ? 'L' : 'M') + xStr + ' ' + Y(b.white).toFixed(1) + ' ';
      wPen = true;
    } else {
      wPen = false;
    }

    if (prep.maxVol > 0 && b.vol > 0) {
      const vh = Math.max(0.8, (b.vol / prep.maxVol) * volH);
      const vCmd = 'M' + xStr + ' ' + volH + 'V' + (volH - vh).toFixed(1);
      (b.up ? volUp : volDn).push(vCmd);
    }
  }
  return {
    wickUp: wickUp.join(' '),
    wickDn: wickDn.join(' '),
    bodyUp: bodyUp.join(' '),
    bodyDn: bodyDn.join(' '),
    yellow: yPath.trim(),
    white: wPath.trim(),
    volUp: volUp.join(' '),
    volDn: volDn.join(' '),
    cw: bw,
  };
}

function klineCellHtml(c) {
  const ts = esc(c.ts);
  const nm = esc(c.name);
  return '<div class="ig-cell ig-kcell pv-card" data-kcode="' + ts + '" data-kname="' + nm + '" title="点击打开 K 线（含 9 指数池）">'
    + '<div class="ig-hd"><span class="ig-name" data-open-kline="' + ts + '" data-open-name="' + nm + '">' + nm + '</span>'
    + '<span class="ig-ro"><b>—</b></span></div>'
    + '<div class="ig-plot">'
    + '<div class="ig-yax"><span></span><span></span><span></span></div>'
    + '<div class="ig-main">'
    + '<svg class="ig-price ig-kprice" viewBox="0 0 ' + VIEW_W + ' ' + PRICE_H + '" preserveAspectRatio="none" aria-hidden="true">'
    + '<path class="ig-kw-up" d=""></path><path class="ig-kw-dn" d=""></path>'
    + '<path class="ig-kb-up" d=""></path><path class="ig-kb-dn" d=""></path>'
    + '<path class="ig-k-white" d=""></path><path class="ig-k-yellow" d=""></path>'
    + '</svg>'
    + '<svg class="ig-vol" viewBox="0 0 ' + VIEW_W + ' ' + VOL_H + '" preserveAspectRatio="none" aria-hidden="true">'
    + '<path class="ig-vup" d=""></path><path class="ig-vdown" d=""></path>'
    + '</svg>'
    + '<span class="ig-cur" aria-hidden="true"></span>'
    + '</div></div>'
    + '<div class="ig-time ig-ktime"><span></span><span></span><span></span></div>'
    + '</div>';
}

function barReadout(bar) {
  if (!bar) return '<b>—</b>';
  const tone = bar.pct == null ? '' : (bar.pct > 0 ? 'it-up' : (bar.pct < 0 ? 'it-down' : ''));
  return '<span class="ig-kdate">' + esc(fmtDate(bar.date, false)) + '</span>'
    + '<b>' + esc(num(bar.close, 2)) + '</b>'
    + (bar.pct != null ? '<i class="ig-pct ' + tone + '">' + esc(pct(bar.pct, 2)) + '</i>' : '')
    + (bar.vol > 0 ? '<span class="ig-amt">' + esc(fmtAmount(bar.vol)) + '</span>' : '');
}

export function ensureKlineCells(st) {
  const host = st.dom && st.dom.kgrid;
  if (!host) return;
  const same = st.kCells && st.kCells.length === st.codes.length
    && st.kCells.every((c, i) => c.ts === st.codes[i].ts);
  if (same) return;
  host.innerHTML = st.codes.map(klineCellHtml).join('');
  st.kCells = Array.from(host.querySelectorAll('.ig-kcell')).map((el, i) => ({
    ts: st.codes[i].ts,
    name: st.codes[i].name,
    el,
    ro: el.querySelector('.ig-ro'),
    yax: Array.from(el.querySelectorAll('.ig-yax span')),
    times: Array.from(el.querySelectorAll('.ig-ktime span')),
    wUp: el.querySelector('.ig-kw-up'),
    wDn: el.querySelector('.ig-kw-dn'),
    bUp: el.querySelector('.ig-kb-up'),
    bDn: el.querySelector('.ig-kb-dn'),
    lWhite: el.querySelector('.ig-k-white'),
    lYellow: el.querySelector('.ig-k-yellow'),
    vUp: el.querySelector('.ig-vup'),
    vDn: el.querySelector('.ig-vdown'),
    cur: el.querySelector('.ig-cur'),
    main: el.querySelector('.ig-main'),
    sig: '',
  }));
}

export function paintKline(st) {
  if (!st || !st.alive || !st.dom || !st.dom.kgrid) return;
  ensureKlineCells(st);
  (st.kCells || []).forEach((cell) => {
    const prep = st.kBars && st.kBars[cell.ts];
    if (!prep || !prep.ok) {
      cell.ro.innerHTML = '<b>加载中…</b>';
      return;
    }
    const last = prep.bars[prep.bars.length - 1];
    const sig = [prep.bars.length, last.date, last.close, prep.lo.toFixed(2), prep.hi.toFixed(2)].join('|');
    if (sig !== cell.sig) {
      cell.sig = sig;
      const p = buildKlineSvgPaths(prep, VIEW_W, PRICE_H, VOL_H);
      cell.wUp.setAttribute('d', p.wickUp);
      cell.wDn.setAttribute('d', p.wickDn);
      cell.bUp.setAttribute('d', p.bodyUp);
      cell.bDn.setAttribute('d', p.bodyDn);
      cell.lWhite.setAttribute('d', p.white);
      cell.lYellow.setAttribute('d', p.yellow);
      cell.vUp.setAttribute('d', p.volUp);
      cell.vDn.setAttribute('d', p.volDn);
      cell.yax[0].textContent = num(prep.hi, 0);
      cell.yax[1].textContent = num((prep.hi + prep.lo) / 2, 0);
      cell.yax[2].textContent = num(prep.lo, 0);
      const mid = prep.bars[Math.floor(prep.bars.length / 2)];
      cell.times[0].textContent = fmtDate(prep.bars[0].date, false);
      cell.times[1].textContent = fmtDate(mid ? mid.date : '', false);
      cell.times[2].textContent = fmtDate(last.date, false);
    }
    if (st.kCursor == null) cell.ro.innerHTML = barReadout(last);
  });
}

function applyKlineCursor(st, frac) {
  (st.kCells || []).forEach((cell) => {
    const prep = st.kBars && st.kBars[cell.ts];
    const on = frac != null && prep && prep.ok && prep.bars.length > 0;
    cell.el.classList.toggle('ig-on', !!on);
    if (on) {
      const idx = Math.max(0, Math.min(prep.bars.length - 1, Math.round(frac * (prep.bars.length - 1))));
      const pctX = ((idx + 0.5) / prep.bars.length) * 100;
      cell.cur.style.left = pctX.toFixed(2) + '%';
      cell.ro.innerHTML = barReadout(prep.bars[idx]);
    } else if (prep && prep.ok) {
      cell.ro.innerHTML = barReadout(prep.bars[prep.bars.length - 1]);
    }
  });
}

export function bindKlineEvents(st, sig) {
  const kgrid = st.dom && st.dom.kgrid;
  if (!kgrid) return;
  kgrid.addEventListener('pointermove', (ev) => {
    const el = ev.target && ev.target.closest ? ev.target.closest('.ig-kcell') : null;
    if (!el) return;
    const main = el.querySelector('.ig-main');
    if (!main) return;
    const rect = main.getBoundingClientRect();
    if (!(rect.width > 0)) return;
    const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    st.kCursor = frac;
    applyKlineCursor(st, frac);
  }, sig);
  kgrid.addEventListener('pointerleave', () => {
    if (st.kCursor == null) return;
    st.kCursor = null;
    applyKlineCursor(st, null);
  }, sig);
  kgrid.addEventListener('click', (ev) => {
    const cellEl = ev.target && ev.target.closest ? ev.target.closest('.ig-kcell') : null;
    if (!cellEl) return;
    const code = cellEl.getAttribute('data-kcode');
    const name = cellEl.getAttribute('data-kname') || code;
    if (!code) return;
    const list = (st.codes || []).map((c) => ({ code: c.ts, name: c.name }));
    const CE = (typeof CustomEvent === 'function') ? CustomEvent : null;
    if (CE) {
      cellEl.dispatchEvent(new CE('panel:open-kline', {
        bubbles: true,
        cancelable: true,
        detail: { code, name, list },
      }));
    }
  }, sig);
}

/** 懒加载 9 只矩阵指数日 K（已缓存的不重复拉） */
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
      '/api/p/kline/bars/' + encodeURIComponent(c.ts) + '?limit=' + KLINE_FETCH_LIMIT,
    ).catch(() => null));
    if (!st.alive) return;
    rows.forEach((r, i) => {
      const prep = prepareKlineBars(r, KLINE_SHOW_N);
      if (prep.ok) st.kBars[missing[i].ts] = prep;
    });
    paintKline(st);
  } finally {
    st.kLoading = false;
  }
}
