/**
 * K 线插件 · 多股并列对比 · 取数、HTML 模板与单格 canvas 渲染层。
 */

import { drawDaily, drawIntraday } from './canvas.js?v=0.9.68';
import { GEOM } from './marks.js?v=0.9.68';
import {
  CANDLE_LIMIT,
  CMP_PAD,
  GRID_MAX_COLS,
  GRID_MAX_ROWS,
  OVERLAY_KEY,
  PERIODS,
  SORTS,
  buildIntradayIndex,
  candlePct,
  comboLabel,
  comboOf,
  compatPeriod,
  esc,
  finite,
  formatDateLabel,
  tiUnsupportedReason,
  toChartBars,
} from './compare_model.js?v=0.9.68';

export async function fetchCandle(code, period, signal) {
  const tiMsg = tiUnsupportedReason(code, period);
  if (tiMsg) throw new Error(tiMsg);
  const compat = compatPeriod(period);
  if (!compat) throw new Error('不支持的周期：' + period);
  const url = '/api/kline/' + encodeURIComponent(code)
    + '?period=' + encodeURIComponent(compat) + '&limit=' + CANDLE_LIMIT;
  const reqInit = signal ? { cache: 'no-store', signal: signal } : { cache: 'no-store' };
  const r = await fetch(url, reqInit);
  if (!r.ok) {
    let detail = 'HTTP ' + r.status;
    try {
      const ej = await r.json();
      if (ej && (ej.detail || ej.unavailable_reason)) detail = String(ej.detail || ej.unavailable_reason);
    } catch (e) { /* 保留状态码 */ }
    throw new Error(detail);
  }
  const j = await r.json();
  if (j && j.period_unavailable) {
    throw new Error(j.unavailable_reason || '该周期暂不可用');
  }
  const bars = toChartBars(j && j.bars);
  if (!bars.length) {
    throw new Error((j && (j.unavailable_reason || j.notice || j.reason)) || '该周期无 K 线数据');
  }
  return {
    kind: 'daily',
    period: period,
    bars: bars,
    states: null,
    n: bars.length,
  };
}

/** 排序用的批量行情。 */
export async function fetchSortQuotes(api, codes, signal) {
  const want = (Array.isArray(codes) ? codes : []).filter(Boolean);
  if (!want.length) return {};
  const path = '/api/selection_quotes?codes=' + encodeURIComponent(want.join(','));
  let j = null;
  if (api && typeof api.get === 'function') {
    j = await api.get(path, signal ? { signal: signal } : undefined);
  } else {
    const r = await fetch(path, signal ? { cache: 'no-store', signal: signal } : { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    j = await r.json();
  }
  return (j && j.quotes) || {};
}

export async function fetchIntraday(api, code, signal) {
  const tiMsg = tiUnsupportedReason(code, 'intraday');
  if (tiMsg) throw new Error(tiMsg);
  let d = null;
  if (api && typeof api.get === 'function') {
    d = await api.get('/intraday/' + encodeURIComponent(code), signal ? { signal: signal } : undefined);
  } else if (typeof fetch === 'function') {
    const reqInit = signal ? { cache: 'no-store', signal: signal } : { cache: 'no-store' };
    const r = await fetch('/api/p/kline/intraday/' + encodeURIComponent(code), reqInit);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    d = await r.json();
  } else {
    throw new Error('缺少 api 通道，无法读取分时数据');
  }
  if (!d || typeof d !== 'object') throw new Error('分时返回为空');
  if (d.ok === false) throw new Error(d.reason || '分时数据不可用');
  const pts = Array.isArray(d.points) ? d.points : [];
  if (!pts.length) throw new Error(d.reason || '暂无分时数据');
  const idx = buildIntradayIndex(d);
  return {
    kind: 'intraday',
    period: 'intraday',
    d: d,
    idx: idx,
    n: idx.n,
  };
}

function fmtNum(v, digits) {
  const n = finite(v);
  return n === null ? '—' : n.toFixed(digits == null ? 2 : digits);
}

function fmtPct(v) {
  const n = finite(v);
  if (n === null) return '—';
  return (n > 0 ? '+' : '') + n.toFixed(2) + '%';
}

function toneClass(v) {
  const n = finite(v);
  if (n === null || n === 0) return '';
  return n > 0 ? 'kcmp-up' : 'kcmp-down';
}

function avgForDisplay(c, avg) {
  const a = finite(avg);
  if (a === null || !(a > 0)) return null;
  if (!(c > 0) || a < c * 0.5 || a > c * 2) return null;
  return a;
}

export function renderQuoteAndReadout(cell, idx) {
  const d = cell.data;
  if (!cell.ready || !d) {
    const qSig = 'EMPTY';
    if (cell.qSig !== qSig) {
      cell.qSig = qSig;
      cell.quoteEl.innerHTML = '<span class="kcmp-px">—</span>';
      cell.roEl.innerHTML = '';
    }
    return;
  }

  let pxHtml = '<span class="kcmp-px">—</span>';
  let roHtml = '';

  if (d.kind === 'daily') {
    const bars = (cell.viewBars && cell.viewBars.length) ? cell.viewBars : d.bars;
    const isCursor = idx !== null;
    if (isCursor && (idx < 0 || idx >= bars.length)) {
      pxHtml = '<span class="kcmp-px">—</span><span class="kcmp-pct">超出区间</span>';
      roHtml = '<span>该位置无 K 线数据</span>';
    } else {
      const at = isCursor ? idx : bars.length - 1;
      const b = bars[at];
      const pct = candlePct(bars, at);
      const tone = toneClass(pct);
      pxHtml = '<span class="kcmp-px ' + tone + '">' + esc(fmtNum(b.close, 2)) + '</span>'
        + '<span class="kcmp-pct ' + tone + '">' + esc(fmtPct(pct)) + '</span>';
      roHtml = '<b>' + esc(formatDateLabel(b.date)) + '</b>'
        + '<span>开 ' + esc(fmtNum(b.open, 2)) + '</span>'
        + '<span>高 ' + esc(fmtNum(b.high, 2)) + '</span>'
        + '<span>低 ' + esc(fmtNum(b.low, 2)) + '</span>';
    }
  } else {
    const info = d.idx;
    const pre = info.pre;
    const isCursor = idx !== null;
    if (isCursor) {
      const pt = (idx >= 0 && idx < info.bySlot.length) ? info.bySlot[idx] : null;
      const label = (info.slots[idx] || (pt && pt.t) || '');
      if (!pt || finite(pt.close) === null) {
        pxHtml = '<span class="kcmp-px">—</span>';
        roHtml = '<b>' + esc(label || '—') + '</b><span>无成交点</span>';
      } else {
        const c = Number(pt.close);
        const pct = (pre && pre > 0) ? (c / pre - 1) * 100 : null;
        const tone = toneClass(pct);
        pxHtml = '<span class="kcmp-px ' + tone + '">' + esc(fmtNum(c, 2)) + '</span>'
          + '<span class="kcmp-pct ' + tone + '">' + esc(fmtPct(pct)) + '</span>';
        const avg = avgForDisplay(c, pt.avg);
        roHtml = '<b>' + esc(label) + '</b>'
          + (avg !== null && avg > 0 ? '<span>均 ' + esc(fmtNum(avg, 2)) + '</span>' : '');
      }
    } else {
      const pt = info.lastPoint;
      if (!pt || finite(pt.close) === null) {
        pxHtml = '<span class="kcmp-px">—</span>';
        roHtml = '<span>—</span>';
      } else {
        const c = Number(pt.close);
        const pct = (pre && pre > 0) ? (c / pre - 1) * 100 : finite(d.d && d.d.pct);
        const tone = toneClass(pct);
        const avg = avgForDisplay(c, pt.avg);
        pxHtml = '<span class="kcmp-px ' + tone + '">' + esc(fmtNum(c, 2)) + '</span>'
          + '<span class="kcmp-pct ' + tone + '">' + esc(fmtPct(pct)) + '</span>';
        roHtml = '<b>' + esc(pt.t || '最新') + '</b>'
          + (avg !== null && avg > 0 ? '<span>均 ' + esc(fmtNum(avg, 2)) + '</span>' : '');
      }
    }
  }

  const sig = (idx === null ? 'L' : ('C' + idx)) + '|' + pxHtml + '|' + roHtml;
  if (cell.qSig === sig) return;
  cell.qSig = sig;
  cell.quoteEl.innerHTML = pxHtml;
  cell.roEl.innerHTML = roHtml;
}

export function setCellMsg(cell, text, kind) {
  if (!cell.msgEl) return;
  if (!text) {
    cell.msgEl.hidden = true;
    cell.msgEl.textContent = '';
    cell.msgEl.className = 'kcmp-msg';
    return;
  }
  cell.msgEl.hidden = false;
  cell.msgEl.textContent = text;
  cell.msgEl.className = 'kcmp-msg' + (kind === 'err' ? ' is-err' : (kind === 'warn' ? ' is-warn' : ''));
}

export function clearCanvas(canvas) {
  if (!canvas) return;
  const c = canvas.getContext ? canvas.getContext('2d') : null;
  if (c) {
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, canvas.width, canvas.height);
  }
}

export function visibleSlice(cell) {
  const v = cell.view || { span: 0, offset: 0 };
  const bars = (cell.data && cell.data.bars) || [];
  const n = bars.length;
  const span = v.span ? Math.max(1, Math.min(v.span, n)) : n;
  const maxOff = Math.max(0, n - span);
  const off = Math.max(0, Math.min(v.offset, maxOff));
  const end = Math.max(1, n - off);
  const start = Math.max(0, end - span);
  return { bars: bars.slice(start, end), start: start, end: end };
}

export function paintCellCanvas(cell) {
  if (!cell.ready || !cell.data) {
    clearCanvas(cell.canvas);
    cell.viewBars = null;
    return;
  }
  const w = cell.canvas.clientWidth;
  const h = cell.canvas.clientHeight;
  if (!(w > 0 && h > 0)) return;
  cell.plotW = w;
  if (cell.data.kind === 'intraday') {
    cell.padL = GEOM.intraday.padL;
    cell.padR = GEOM.intraday.padR;
    cell.viewBars = null;
    cell.n = cell.data.idx ? cell.data.idx.n : 0;
    drawIntraday(cell.canvas, cell.data.d, null, { volume: true, lastLabel: false });
  } else {
    const vs = visibleSlice(cell);
    cell.viewBars = vs.bars;
    cell.n = vs.bars.length;
    cell.padL = CMP_PAD;
    cell.padR = CMP_PAD;
    drawDaily(cell.canvas, vs.bars, null, { legend: false, labels: false, pad: CMP_PAD });
  }
}

export function cellHtml(item) {
  const code = esc(item.code);
  const name = esc(item.name || item.code);
  const showCode = item.name && item.name.toUpperCase() !== item.code;
  return '<div class="kcmp-cell" data-code="' + code + '" data-ctx="stock" data-name="' + name + '">'
    + '<div class="kcmp-hd">'
    +   '<div class="kcmp-hd-top">'
    +     '<span class="kcmp-id">'
    +       '<span class="kcmp-name" title="' + name + ' ' + code + '">' + name + '</span>'
    +       (showCode ? '<span class="kcmp-code">' + code + '</span>' : '')
    +       '<span class="kcmp-open" data-kcmp-open=""></span>'
    +     '</span>'
    +     '<span class="kcmp-quote"><span class="kcmp-px">—</span></span>'
    +   '</div>'
    + '</div>'
    + '<div class="kcmp-plot">'
    +   '<canvas class="kcmp-cv"></canvas>'
    +   '<span class="kcmp-cur" aria-hidden="true"></span>'
    +   '<div class="kcmp-ro kcmp-ro-float"></div>'
    +   '<div class="kcmp-msg">载入中…</div>'
    + '</div>'
    + '</div>';
}

function comboHtml(cols, cap, totalUnique) {
  const k = comboOf(cols, cap);
  let cells = '';
  for (let r = 1; r <= GRID_MAX_ROWS; r += 1) {
    for (let c = 1; c <= GRID_MAX_COLS; c += 1) {
      cells += '<span class="kcmp-mcell" data-r="' + r + '" data-c="' + c + '"></span>';
    }
  }
  const short = totalUnique > 0 && totalUnique < k.n;
  return '<div class="kcmp-combo" data-kcmp-combo-wrap="">'
    + '<button type="button" class="kcmp-btn kcmp-combo-btn" data-kcmp-combo="1"'
    + ' aria-haspopup="true" aria-expanded="false"'
    + ' title="同屏 ' + comboLabel(k.rows, k.cols) + ' · 点开拖格子改行列">'
    + '组合 <b data-kcmp-combo-label="">' + esc(comboLabel(k.rows, k.cols)) + '</b></button>'
    + '<div class="kcmp-pop" data-kcmp-pop="" hidden>'
    +   '<div class="kcmp-mat" data-kcmp-mat="" tabindex="0" aria-label="拖动选择行数与列数">'
    +     cells
    +   '</div>'
    +   '<div class="kcmp-pop-ro" data-kcmp-pop-ro="" aria-live="polite"></div>'
    +   '<div class="kcmp-pop-hint">'
    +     '拖动格子选行列 · 方向键微调 · 回车确定'
    +     (short ? '<br>这一批只有 ' + totalUnique + ' 只' : '')
    +   '</div>'
    + '</div>'
    + '</div>';
}

export function toolbarHtml(period, cols, showCount, totalUnique, cap, sort) {
  const perBtns = PERIODS.map((p) => (
    '<button type="button" class="kcmp-btn" data-kcmp-period="' + esc(p.key)
    + '" aria-pressed="' + (p.key === period ? 'true' : 'false') + '">' + esc(p.label) + '</button>'
  )).join('');
  const combo = comboHtml(cols, cap, totalUnique);
  const sortOpts = SORTS.map((s) => (
    '<option value="' + esc(s.key) + '"' + (s.key === sort ? ' selected' : '') + '>' + esc(s.label) + '</option>'
  )).join('');
  return '<div class="kcmp-top">'
    + '<span class="kcmp-title">多股并列对比</span>'
    + '<span class="kcmp-count">' + showCount + ' / ' + totalUnique + ' 只</span>'
    + '<span class="kcmp-sep"></span>'
    + combo
    + '<label class="kcmp-sort" title="这一批太大时，按这个顺序取前 N 只">排序<select data-kcmp-sort="1">'
      + sortOpts + '</select></label>'
    + '<span class="kcmp-sep"></span>'
    + '<div class="kcmp-grp" role="group" aria-label="周期">' + perBtns + '</div>'
    + '<span class="kcmp-status"></span>'
    + '<button type="button" class="kcmp-btn" data-kcmp-refresh="1">刷新</button>'
    + '<button type="button" class="kcmp-x" aria-label="关闭">✕</button>'
    + '</div>';
}

export function overlayPush() {
  const ov = (typeof window !== 'undefined' && window.__v2Overlay) || null;
  if (ov && typeof ov.push === 'function') ov.push(OVERLAY_KEY);
}

export function overlayPop() {
  const ov = (typeof window !== 'undefined' && window.__v2Overlay) || null;
  if (ov && typeof ov.pop === 'function') ov.pop(OVERLAY_KEY);
}
