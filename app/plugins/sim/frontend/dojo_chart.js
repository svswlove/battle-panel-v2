// 模拟道场 · 模式二专用 LightweightCharts v5 零闪烁回放图表 + 同步分时小图引擎
import { readThemePalette, subscribeTheme } from '/web/shared/theme.js';

const LWC_SRC = '/plugins/kline/frontend/vendor/lightweight-charts.standalone.production.js';
let lwcPromise = null;

export function ensureLwcLoaded() {
  if (typeof window === 'undefined' || typeof document === 'undefined') return Promise.resolve(null);
  if (window.LightweightCharts && typeof window.LightweightCharts.createChart === 'function') {
    return Promise.resolve(window.LightweightCharts);
  }
  if (lwcPromise) return lwcPromise;
  lwcPromise = new Promise((resolve, reject) => {
    const exist = document.querySelector('script[data-kline-v2-vendor="lc"], script[data-sim-lwc="1"]');
    if (exist) {
      if (window.LightweightCharts) { resolve(window.LightweightCharts); return; }
      exist.addEventListener('load', () => resolve(window.LightweightCharts || null), { once: true });
      exist.addEventListener('error', () => reject(new Error('LightweightCharts 加载失败')), { once: true });
      return;
    }
    const s = document.createElement('script');
    s.setAttribute('data-sim-lwc', '1');
    s.async = false;
    s.src = LWC_SRC;
    s.onload = () => resolve(window.LightweightCharts || null);
    s.onerror = () => reject(new Error('LightweightCharts 加载失败'));
    document.head.appendChild(s);
  }).catch((err) => {
    lwcPromise = null;
    throw err;
  });
  return lwcPromise;
}

function readChartPalette() {
  const base = readThemePalette();
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const cs = root && typeof getComputedStyle === 'function' ? getComputedStyle(root) : null;
  const tok = (name, fb) => {
    const v = cs ? String(cs.getPropertyValue(name) || '').trim() : '';
    return v || fb || '';
  };
  return {
    bg: base.card || tok('--card', 'transparent'),
    card2: base.card2 || tok('--card2', 'transparent'),
    fg: base.fg || tok('--fg', 'currentColor'),
    fgStrong: base.fgStrong || tok('--fg-strong', 'currentColor'),
    dim: base.dim || tok('--dim', 'currentColor'),
    line: base.line || tok('--line', 'currentColor'),
    lineSoft: base.lineSoft || tok('--line-soft', 'currentColor'),
    accent: base.accent || tok('--accent', 'currentColor'),
    up: base.up || tok('--up', 'currentColor'),
    down: base.down || tok('--down', 'currentColor'),
    upBg: tok('--up-bg', base.up),
    downBg: tok('--down-bg', base.down),
    warn: base.warn || tok('--warn', 'currentColor'),
    danger: base.danger || tok('--danger', 'currentColor'),
    yellow: tok('--mf-yellow', base.warn),
    orange: tok('--mf-orange', base.warn),
    purple: tok('--purple-300', base.accent),
    cyan: tok('--cyan-300', base.accent),
  };
}

function barTimeKey(bar, idx, blind) {
  if (!blind) {
    const raw = String(bar.trade_date || bar.date || '').replace(/\D/g, '');
    if (raw.length === 8) return raw.slice(0, 4) + '-' + raw.slice(4, 6) + '-' + raw.slice(6, 8);
  }
  const baseMs = Date.UTC(2020, 0, 1) + idx * 86400 * 1000;
  const d = new Date(baseMs);
  const p = (n) => (n < 10 ? '0' + n : String(n));
  return d.getUTCFullYear() + '-' + p(d.getUTCMonth() + 1) + '-' + p(d.getUTCDate());
}

function calcSma(bars, period) {
  const out = [];
  let sum = 0;
  for (let i = 0; i < bars.length; i += 1) {
    sum += Number(bars[i].close || 0);
    if (i >= period) sum -= Number(bars[i - period].close || 0);
    if (i >= period - 1) out.push({ time: bars[i]._t, value: Number((sum / period).toFixed(3)) });
  }
  return out;
}

function calcEma(values, span) {
  const k = 2 / (span + 1);
  const out = [];
  let prev = null;
  for (let i = 0; i < values.length; i += 1) {
    const v = Number(values[i]);
    if (!Number.isFinite(v)) { out.push(null); continue; }
    prev = prev == null ? v : (v * k + prev * (1 - k));
    out.push(Number(prev.toFixed(3)));
  }
  return out;
}

function computeYellowWhite(bars) {
  const hasNative = bars.some((b) => b.white != null && b.yellow != null);
  if (hasNative) {
    return {
      white: bars.filter((b) => b.white != null).map((b) => ({ time: b._t, value: Number(b.white) })),
      yellow: bars.filter((b) => b.yellow != null).map((b) => ({ time: b._t, value: Number(b.yellow) })),
    };
  }
  const closes = bars.map((b) => Number(b.close || 0));
  const e1 = calcEma(closes, 10);
  const wArr = calcEma(e1, 10);
  const m1 = calcSmaVals(closes, 14);
  const m2 = calcSmaVals(closes, 28);
  const m3 = calcSmaVals(closes, 57);
  const m4 = calcSmaVals(closes, 114);
  const white = [];
  const yellow = [];
  for (let i = 0; i < bars.length; i += 1) {
    if (wArr[i] != null) white.push({ time: bars[i]._t, value: wArr[i] });
    const parts = [m1[i], m2[i], m3[i], m4[i]].filter((x) => x != null);
    if (parts.length) {
      const avg = parts.reduce((a, b) => a + b, 0) / parts.length;
      yellow.push({ time: bars[i]._t, value: Number(avg.toFixed(3)) });
    }
  }
  return { white, yellow };
}

function calcSmaVals(vals, p) {
  const out = [];
  let sum = 0;
  for (let i = 0; i < vals.length; i += 1) {
    sum += vals[i];
    if (i >= p) sum -= vals[i - p];
    out.push(i >= p - 1 ? sum / p : null);
  }
  return out;
}

export function createDojoChart({ chartEl, intradayCanvas }) {
  let chart = null;
  let candleSeries = null;
  let volSeries = null;
  let ma5Series = null;
  let ma10Series = null;
  let ma20Series = null;
  let whiteSeries = null;
  let yellowSeries = null;
  let markerApi = null;
  let costLine = null;
  let slLine = null;
  let ro = null;
  let destroyed = false;
  let lastPayload = null;
  let showYW = true;
  let showMA = true;
  let dayLabelByTime = Object.create(null);
  let fittedOnce = false;
  let wasRevealed = false;
  let pal = readChartPalette();

  function buildChartOptions() {
    const LC = typeof window !== 'undefined' ? window.LightweightCharts : null;
    const dotStyle = LC && LC.LineStyle ? (LC.LineStyle.Dotted ?? 1) : 1;
    return {
      width: (chartEl && chartEl.clientWidth) || 640,
      height: (chartEl && chartEl.clientHeight) || 410,
      layout: {
        background: { type: 'solid', color: 'transparent' },
        textColor: pal.dim,
        attributionLogo: false,
      },
      grid: {
        vertLines: { visible: false },
        horzLines: { visible: true, color: pal.lineSoft, style: dotStyle },
      },
      rightPriceScale: { borderColor: pal.line, scaleMargins: { top: 0.08, bottom: 0.25 } },
      timeScale: {
        borderColor: pal.line,
        rightOffset: 5,
        barSpacing: 9,
        minBarSpacing: 1.5,
        timeVisible: false,
        secondsVisible: false,
        shiftVisibleRangeOnNewBar: false,
        allowShiftVisibleRangeOnWhitespaceReplacement: false,
        tickMarkFormatter: (time) => {
          const key = typeof time === 'string' ? time : (time && time.year ? (time.year + '-' + String(time.month).padStart(2, '0') + '-' + String(time.day).padStart(2, '0')) : String(time || ''));
          return dayLabelByTime[key] || key;
        },
      },
      crosshair: {
        mode: LC && LC.CrosshairMode ? LC.CrosshairMode.Normal : 0,
        vertLine: { color: pal.dim, labelBackgroundColor: pal.card2 },
        horzLine: { color: pal.dim, labelBackgroundColor: pal.card2 },
      },
      localization: {
        locale: 'zh-CN',
        timeFormatter: (time) => {
          const key = typeof time === 'string' ? time : (time && time.year ? (time.year + '-' + String(time.month).padStart(2, '0') + '-' + String(time.day).padStart(2, '0')) : String(time || ''));
          return dayLabelByTime[key] || key;
        },
      },
    };
  }

  async function init() {
    if (destroyed || chart || !chartEl) return;
    const LC = await ensureLwcLoaded();
    if (destroyed || !LC || !chartEl) return;
    pal = readChartPalette();
    chart = LC.createChart(chartEl, buildChartOptions());
    candleSeries = chart.addSeries(LC.CandlestickSeries, {
      upColor: pal.up, downColor: pal.down,
      borderVisible: true, borderUpColor: pal.up, borderDownColor: pal.down,
      wickUpColor: pal.up, wickDownColor: pal.down,
    });
    volSeries = chart.addSeries(LC.HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: '',
    });
    volSeries.priceScale().applyOptions({ scaleMargins: { top: 0.80, bottom: 0 } });
    const lOpt = (color, width) => ({ color, lineWidth: width || 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    ma5Series = chart.addSeries(LC.LineSeries, lOpt(pal.warn, 1));
    ma10Series = chart.addSeries(LC.LineSeries, lOpt(pal.accent, 1));
    ma20Series = chart.addSeries(LC.LineSeries, lOpt(pal.purple, 1));
    whiteSeries = chart.addSeries(LC.LineSeries, lOpt(pal.fgStrong, 2));
    yellowSeries = chart.addSeries(LC.LineSeries, lOpt(pal.yellow, 2));
    if (typeof LC.createSeriesMarkers === 'function') {
      markerApi = LC.createSeriesMarkers(candleSeries, []);
    }
    if (typeof ResizeObserver === 'function') {
      ro = new ResizeObserver(() => {
        if (!destroyed && chart && chartEl) {
          const w = chartEl.clientWidth || 640;
          const h = chartEl.clientHeight || 410;
          chart.applyOptions({ width: w, height: h });
        }
        if (!destroyed && lastPayload) drawIntraday(lastPayload.intradayBars, lastPayload.prevClose);
      });
      ro.observe(chartEl);
    }
  }

  function applyThemeColors() {
    pal = readChartPalette();
    if (chart) {
      chart.applyOptions(buildChartOptions());
      candleSeries.applyOptions({
        upColor: pal.up, downColor: pal.down,
        borderUpColor: pal.up, borderDownColor: pal.down,
        wickUpColor: pal.up, wickDownColor: pal.down,
      });
      ma5Series.applyOptions({ color: pal.warn });
      ma10Series.applyOptions({ color: pal.accent });
      ma20Series.applyOptions({ color: pal.purple });
      whiteSeries.applyOptions({ color: pal.fgStrong });
      yellowSeries.applyOptions({ color: pal.yellow });
    }
    if (lastPayload) {
      renderData(lastPayload, { preserveRange: true });
    }
  }

  function syncPriceLines(costPrice, stopLossPrice) {
    if (!candleSeries) return;
    if (costLine) { try { candleSeries.removePriceLine(costLine); } catch (e) { /* ignore */ } costLine = null; }
    if (slLine) { try { candleSeries.removePriceLine(slLine); } catch (e) { /* ignore */ } slLine = null; }
    const LC = typeof window !== 'undefined' ? window.LightweightCharts : null;
    const dashed = LC && LC.LineStyle ? (LC.LineStyle.Dashed ?? 2) : 2;
    if (costPrice && Number(costPrice) > 0) {
      costLine = candleSeries.createPriceLine({
        price: Number(costPrice), color: pal.accent, lineWidth: 1, lineStyle: dashed,
        axisLabelVisible: true, title: '持仓成本',
      });
    }
    if (stopLossPrice && Number(stopLossPrice) > 0) {
      slLine = candleSeries.createPriceLine({
        price: Number(stopLossPrice), color: pal.danger, lineWidth: 1, lineStyle: dashed,
        axisLabelVisible: true, title: '1R 止损',
      });
    }
  }

  function drawIntraday(intradayBars, prevClose) {
    if (!intradayCanvas) return;
    const bars = Array.isArray(intradayBars) ? intradayBars : [];
    const ctx = intradayCanvas.getContext('2d');
    if (!ctx) return;
    const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
    const w = intradayCanvas.clientWidth || 560;
    const h = intradayCanvas.clientHeight || 88;
    intradayCanvas.width = Math.max(1, Math.round(w * dpr));
    intradayCanvas.height = Math.max(1, Math.round(h * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!bars.length) return;

    const padX = 10;
    const padY = 12;
    const closes = bars.map((b) => Number(b.close || 0)).filter((v) => v > 0);
    if (!closes.length) return;
    const ref = Number(prevClose) > 0 ? Number(prevClose) : closes[0];
    let minV = Math.min.apply(null, closes.concat([ref]));
    let maxV = Math.max.apply(null, closes.concat([ref]));
    if (maxV - minV < 1e-6) { maxV += 0.05; minV -= 0.05; }
    const xOf = (i) => padX + (bars.length > 1 ? (i / (bars.length - 1)) : 0.5) * (w - padX * 2);
    const yOf = (v) => h - padY - ((v - minV) / (maxV - minV)) * (h - padY * 2);

    ctx.save();
    ctx.strokeStyle = pal.dim;
    ctx.globalAlpha = 0.45;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(padX, yOf(ref));
    ctx.lineTo(w - padX, yOf(ref));
    ctx.stroke();
    ctx.restore();

    const lastC = closes[closes.length - 1];
    const strokeCol = lastC >= ref ? pal.up : pal.down;
    ctx.save();
    ctx.beginPath();
    bars.forEach((b, i) => {
      const x = xOf(i);
      const y = yOf(Number(b.close || ref));
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = strokeCol;
    ctx.lineWidth = 1.8;
    ctx.stroke();

    ctx.lineTo(xOf(bars.length - 1), h - padY);
    ctx.lineTo(xOf(0), h - padY);
    ctx.closePath();
    ctx.fillStyle = strokeCol;
    ctx.globalAlpha = 0.14;
    ctx.fill();
    ctx.restore();

    const lx = xOf(bars.length - 1);
    const ly = yOf(lastC);
    ctx.fillStyle = strokeCol;
    ctx.beginPath();
    ctx.arc(lx, ly, 3.2, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = pal.dim;
    ctx.font = '10px sans-serif';
    const firstT = bars[0].time || '09:30';
    const lastT = bars[bars.length - 1].time || '';
    ctx.fillText(firstT, padX, h - 2);
    ctx.textAlign = 'right';
    ctx.fillText(lastT + '  ' + lastC.toFixed(2), w - padX, h - 2);
    ctx.textAlign = 'left';
  }

  function renderData(payload, opts = {}) {
    lastPayload = payload;
    if (!chart || !candleSeries) return;
    const rawBars = Array.isArray(payload.bars) ? payload.bars : [];
    const blind = Boolean(payload.blind && !payload.revealed);
    const revealIdx = Number(payload.revealSplitIdx ?? -1);
    dayLabelByTime = Object.create(null);

    const norm = rawBars.map((b, i) => {
      const t = barTimeKey(b, i, blind);
      const dayNum = b.day_index != null ? Number(b.day_index) : (i + 1);
      dayLabelByTime[t] = blind ? ('Day ' + dayNum) : (b.trade_date ? (String(b.trade_date).slice(0, 4) + '-' + String(b.trade_date).slice(4, 6) + '-' + String(b.trade_date).slice(6, 8)) : t);
      return Object.assign({}, b, { _t: t });
    });

    const candles = norm.map((b, i) => {
      const o = Number(b.open || 0);
      const c = Number(b.close || 0);
      const isFuture = payload.revealed && revealIdx >= 0 && i > revealIdx;
      return {
        time: b._t, open: o, high: Number(b.high || o), low: Number(b.low || o), close: c,
        color: isFuture ? pal.accent : (c >= o ? pal.up : pal.down),
        wickColor: isFuture ? pal.accent : (c >= o ? pal.up : pal.down),
        borderColor: isFuture ? pal.accent : (c >= o ? pal.up : pal.down),
      };
    });
    const vols = norm.map((b) => ({
      time: b._t,
      value: Number(b.volume || b.vol || 0),
      color: Number(b.close || 0) >= Number(b.open || 0) ? pal.upBg : pal.downBg,
    }));

    candleSeries.setData(candles);
    volSeries.setData(vols);
    ma5Series.applyOptions({ visible: showMA });
    ma10Series.applyOptions({ visible: showMA });
    ma20Series.applyOptions({ visible: showMA });
    ma5Series.setData(calcSma(norm, 5));
    ma10Series.setData(calcSma(norm, 10));
    ma20Series.setData(calcSma(norm, 20));

    const yw = computeYellowWhite(norm);
    whiteSeries.applyOptions({ visible: showYW });
    yellowSeries.applyOptions({ visible: showYW });
    whiteSeries.setData(yw.white);
    yellowSeries.setData(yw.yellow);

    if (markerApi && typeof markerApi.setMarkers === 'function') {
      const tradeMap = new Map();
      norm.forEach((b) => {
        if (b.trade_date) tradeMap.set(String(b.trade_date).replace(/\D/g, ''), b._t);
        if (b.time) tradeMap.set(String(b.time), b._t);
        if (b.day_index != null) tradeMap.set('D' + b.day_index, b._t);
      });
      const mk = (Array.isArray(payload.markers) ? payload.markers : [])
        .map((m) => {
          const dKey = String(m.trade_date || '').replace(/\D/g, '');
          const t = (m.time && tradeMap.get(String(m.time)))
            || tradeMap.get(dKey)
            || (m.day_index != null ? tradeMap.get('D' + m.day_index) : null)
            || (norm[m.bar_index] && norm[m.bar_index]._t);
          if (!t) return null;
          const isBuy = String(m.side || '').toUpperCase() === 'BUY';
          return {
            time: t,
            position: isBuy ? 'belowBar' : 'aboveBar',
            color: isBuy ? pal.up : pal.down,
            shape: isBuy ? 'arrowUp' : 'arrowDown',
            text: m.text || ((isBuy ? 'B ' : 'S ') + (m.label || (m.price != null ? Number(m.price).toFixed(2) : ''))),
          };
        })
        .filter(Boolean)
        .sort((a, b) => (a.time < b.time ? -1 : (a.time > b.time ? 1 : 0)));
      markerApi.setMarkers(mk);
    }

    syncPriceLines(payload.costPrice, payload.stopLossPrice);
    drawIntraday(payload.intradayBars, payload.prevClose);
    const isRevealed = Boolean(payload.revealed);
    const justRevealed = isRevealed && !wasRevealed;
    wasRevealed = isRevealed;
    if (norm.length && (justRevealed || (!fittedOnce && !opts.preserveRange))) {
      fittedOnce = true;
      focusViewport(norm.length, isRevealed);
      if (justRevealed && typeof requestAnimationFrame === 'function') {
        requestAnimationFrame(() => { if (!destroyed) focusViewport(norm.length, true); });
      }
    }
  }

  function focusViewport(n, revealed) {
    if (!chart || !n) return;
    const ts = chart.timeScale();
    ts.applyOptions({ rightOffset: 6 });
    if (revealed) {
      if (n <= 80) {
        ts.fitContent();
        ts.setVisibleLogicalRange({ from: -1, to: n + 5 });
      } else {
        ts.setVisibleLogicalRange({ from: Math.max(0, n - 75), to: n + 5 });
      }
    } else {
      const from = Math.max(0, n - 55);
      ts.setVisibleLogicalRange({ from, to: n + 4 });
    }
  }

  async function setData(payload, opts) {
    await init();
    if (destroyed) return;
    renderData(payload, opts);
  }

  function setOptions(opts) {
    if (opts && opts.showYW != null) showYW = Boolean(opts.showYW);
    if (opts && opts.showMA != null) showMA = Boolean(opts.showMA);
    if (lastPayload) renderData(lastPayload, { preserveRange: true });
  }

  function resetFit() {
    fittedOnce = false;
    if (chart && lastPayload && lastPayload.bars && lastPayload.bars.length) {
      focusViewport(lastPayload.bars.length, Boolean(lastPayload.revealed));
      fittedOnce = true;
    }
  }

  const unsubTheme = subscribeTheme(() => {
    if (!destroyed) applyThemeColors();
  });

  function destroy() {
    destroyed = true;
    unsubTheme();
    if (ro) { try { ro.disconnect(); } catch (e) { /* ignore */ } ro = null; }
    if (chart) { try { chart.remove(); } catch (e) { /* ignore */ } chart = null; }
    candleSeries = null;
    volSeries = null;
    markerApi = null;
  }

  return { setData, setOptions, resetFit, destroy };
}
