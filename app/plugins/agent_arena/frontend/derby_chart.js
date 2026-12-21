// app/plugins/agent_arena/frontend/derby_chart.js · 多宠净值赛马跑道与双基准幽灵兔子 Canvas 图表（T1-T8 零豁免）
import { pct } from '../../../web/shared/format.js';
import { readThemePalette, subscribeTheme } from '../../../web/shared/theme.js';
import { cssVarOfThemeColor, drawPixelAvatarOnCanvas, extractAvatarRows, themeColorClass } from './pixel_avatar.js?v=0.9.2';

const SEAT_COLOR_VARS = ['--accent', '--up', '--down', '--purple-300', '--cyan-300', '--mf-orange', '--signal-main', '--temp-mid'];

export function seatSwatchClass(slotIdx, themeColor = '') {
  const base = `is-s${Math.abs(Number(slotIdx || 0)) % SEAT_COLOR_VARS.length}`;
  return themeColor ? `${base} ${themeColorClass(themeColor, slotIdx)}` : base;
}

export function bindDerbyChartTheme(onThemeChange) {
  return subscribeTheme((theme, palette) => {
    if (typeof onThemeChange === 'function') onThemeChange(theme, palette);
  });
}

function readCssVar(varName, fallback) {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const cs = root && typeof getComputedStyle === 'function' ? getComputedStyle(root) : null;
  const v = cs && varName ? String(cs.getPropertyValue(varName) || '').trim() : '';
  return v || fallback;
}

function readSeatColors(pal) {
  const fallback = pal.accent || pal.fgStrong || 'currentColor';
  return SEAT_COLOR_VARS.map((v) => readCssVar(v, fallback));
}

export function computeDerbyChartModel(track, benchMode = 'both', box = {}) {
  const labels = Array.isArray(track?.labels) ? track.labels : [];
  const rawSeries = Array.isArray(track?.series) ? track.series : [];
  const width = Math.max(260, Number(box.width || 680));
  const height = Math.max(170, Number(box.height || 240));
  const pad = { top: 18, right: 86, bottom: 26, left: 52, ...(box.pad || {}) };
  const plot = { x: pad.left, y: pad.top, w: Math.max(40, width - pad.left - pad.right), h: Math.max(40, height - pad.top - pad.bottom) };

  if (!labels.length || !rawSeries.length) {
    return { width, height, plot, xCoords: [], labels: [], yMin: -2, yMax: 2, yTicks: [], zeroY: plot.y + plot.h / 2, benchSeries: [], petSeries: [] };
  }

  const showSh = benchMode === 'both' || benchMode === 'sh';
  const showAlla = benchMode === 'both' || benchMode === 'alla';
  const shArr = Array.isArray(track?.sh_returns) ? track.sh_returns : [];
  const allaArr = Array.isArray(track?.alla_returns) ? track.alla_returns : [];

  const vals = [0];
  for (const s of rawSeries) for (const v of (s.returns || [])) if (v != null && Number.isFinite(Number(v))) vals.push(Number(v));
  if (showSh) for (const v of shArr) if (v != null && Number.isFinite(Number(v))) vals.push(Number(v));
  if (showAlla) for (const v of allaArr) if (v != null && Number.isFinite(Number(v))) vals.push(Number(v));

  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  const span = Math.max(1.2, hi - lo);
  lo -= span * 0.14;
  hi += span * 0.14;
  const rg = hi - lo || 1;
  const n = labels.length;
  const toX = (i) => (n <= 1 ? plot.x + plot.w / 2 : plot.x + (i / (n - 1)) * plot.w);
  const toY = (v) => plot.y + (1 - (Number(v) - lo) / rg) * plot.h;
  const xCoords = labels.map((_, i) => toX(i));

  const yTicks = [hi, hi / 2, 0, lo / 2, lo]
    .filter((v, idx, self) => idx === 0 || Math.abs(v - self[idx - 1]) > 0.15)
    .map((v) => ({ value: Number(v.toFixed(2)), y: toY(v), label: `${v > 0 ? '+' : ''}${v.toFixed(1)}%` }));

  const benchSeries = [];
  if (showAlla && allaArr.some((v) => v != null)) {
    benchSeries.push({ key: 'alla', label: '全A兔子', dashed: [3, 4], width: 1.5, pts: allaArr.map((v, i) => (v != null ? { idx: i, x: toX(i), y: toY(v), val: Number(v) } : null)).filter(Boolean) });
  }
  if (showSh && shArr.some((v) => v != null)) {
    benchSeries.push({ key: 'sh', label: '上证兔子', dashed: [6, 3], width: 1.8, pts: shArr.map((v, i) => (v != null ? { idx: i, x: toX(i), y: toY(v), val: Number(v) } : null)).filter(Boolean) });
  }

  const petSeries = rawSeries.map((s, sIdx) => {
    const pts = (s.returns || []).map((v, i) => (v != null && i < n ? { idx: i, x: toX(i), y: toY(v), val: Number(v) } : null)).filter(Boolean);
    const slotIdx = Number(s.slot_idx ?? sIdx);
    return {
      agentId: s.agent_id, name: s.name || s.agent_id, slotIdx,
      themeColor: s.theme_color || '', cssVar: s.theme_color_var || cssVarOfThemeColor(s.theme_color, slotIdx),
      avatarRows: extractAvatarRows(s.avatar),
      width: 2.5, pts, lastPt: pts.length ? pts[pts.length - 1] : null,
    };
  });

  return { width, height, plot, xCoords, labels, yMin: lo, yMax: hi, yTicks, zeroY: toY(0), benchSeries, petSeries };
}

export function hitTestDerbyX(model, mouseX) {
  const xs = model?.xCoords || [];
  if (!xs.length) return -1;
  let best = 0;
  let bestDist = Infinity;
  for (let i = 0; i < xs.length; i += 1) {
    const d = Math.abs(xs[i] - mouseX);
    if (d < bestDist) {
      bestDist = d;
      best = i;
    }
  }
  return best;
}

export function formatDerbyHoverSummary(track, idx) {
  const labels = Array.isArray(track?.labels) ? track.labels : [];
  const series = Array.isArray(track?.series) ? track.series : [];
  if (!labels.length || !series.length) return '悬停跑道可查看当日多宠净值名次与大盘幽灵兔子对比';
  const eff = (Number.isInteger(idx) && idx >= 0 && idx < labels.length) ? idx : labels.length - 1;
  const ranked = series
    .map((s) => ({ name: s.name || s.agent_id, val: s.returns?.[eff] }))
    .filter((r) => r.val != null)
    .sort((a, b) => Number(b.val) - Number(a.val));
  const bits = [`📅 ${labels[eff]}`];
  ranked.forEach((r, i) => {
    const medal = i === 0 ? '🥇' : (i === 1 ? '🥈' : (i === 2 ? '🥉' : `#${i + 1}`));
    bits.push(`${medal}${r.name} ${pct(r.val)}`);
  });
  if (track?.sh_returns?.[eff] != null) bits.push(`🐇上证 ${pct(track.sh_returns[eff])}`);
  if (track?.alla_returns?.[eff] != null) bits.push(`🐇全A ${pct(track.alla_returns[eff])}`);
  return bits.join(' ｜ ');
}

export function drawDerbyChart(canvas, track, opts = {}) {
  if (!canvas || typeof canvas.getContext !== 'function') return null;
  const pal = readThemePalette();
  const seatColors = readSeatColors(pal);
  const rectW = canvas.clientWidth || Number(canvas.getAttribute?.('width') || 680) || 680;
  const rectH = canvas.clientHeight || Number(canvas.getAttribute?.('height') || 240) || 240;
  const dpr = typeof window !== 'undefined' && window.devicePixelRatio ? Math.min(2, window.devicePixelRatio) : 1;
  canvas.width = Math.round(rectW * dpr);
  canvas.height = Math.round(rectH * dpr);

  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, rectW, rectH);

  const model = computeDerbyChartModel(track, opts.benchMode || 'both', { width: rectW, height: rectH });
  const cGrid = pal.lineSoft || pal.line || 'currentColor';
  const cDim = pal.dim || pal.fg || 'currentColor';
  const cWarn = pal.warn || pal.fgStrong || 'currentColor';
  const cFg = pal.fgStrong || pal.fg || 'currentColor';

  if (!model.xCoords.length || !model.petSeries.length) {
    ctx.fillStyle = cDim;
    ctx.font = '12px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('当前窗口尚无净值轨迹，发起同题战役或宠物报到交易后将在此同屏赛马', rectW / 2, rectH / 2);
    ctx.restore();
    return model;
  }

  ctx.lineWidth = 1;
  ctx.font = '11px monospace';
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  for (const tk of model.yTicks) {
    const isZero = Math.abs(tk.value) < 0.01;
    ctx.save();
    ctx.strokeStyle = isZero ? cDim : cGrid;
    ctx.setLineDash(isZero ? [5, 3] : [2, 3]);
    ctx.beginPath();
    ctx.moveTo(model.plot.x, tk.y);
    ctx.lineTo(model.plot.x + model.plot.w, tk.y);
    ctx.stroke();
    ctx.restore();
    ctx.fillStyle = isZero ? cFg : cDim;
    ctx.fillText(tk.label, model.plot.x - 6, tk.y);
  }

  const n = model.labels.length;
  const xIdx = n <= 2 ? model.labels.map((_, i) => i) : [0, Math.floor((n - 1) / 2), n - 1];
  ctx.fillStyle = cDim;
  ctx.font = '11px monospace';
  ctx.textBaseline = 'top';
  for (const i of xIdx) {
    ctx.textAlign = i === 0 ? 'left' : (i === n - 1 ? 'right' : 'center');
    ctx.fillText(String(model.labels[i] || ''), model.xCoords[i], model.plot.y + model.plot.h + 7);
  }

  for (const b of model.benchSeries) {
    if (!b.pts.length) continue;
    ctx.save();
    ctx.strokeStyle = b.key === 'sh' ? cWarn : cDim;
    ctx.lineWidth = b.width;
    ctx.setLineDash(b.dashed);
    ctx.beginPath();
    b.pts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
    ctx.stroke();
    ctx.restore();
  }

  for (const ps of model.petSeries) {
    if (!ps.pts.length) continue;
    const color = ps.themeColor ? readCssVar(ps.cssVar, seatColors[ps.slotIdx % seatColors.length]) : seatColors[ps.slotIdx % seatColors.length];
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = ps.width;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.beginPath();
    ps.pts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
    ctx.stroke();
    ctx.restore();

    for (const p of ps.pts) {
      ctx.beginPath();
      ctx.arc(p.x, p.y, n <= 12 ? 3.0 : 2.0, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
    }
    if (ps.lastPt) {
      drawPixelAvatarOnCanvas(ctx, ps.avatarRows, ps.lastPt.x + 5, ps.lastPt.y - 7, 14, {
        primary: color, light: cFg, dark: color, ink: cFg, white: cFg, accent: cWarn,
      });
      ctx.fillStyle = color;
      ctx.font = '11px sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(`${String(ps.name).slice(0, 4)} ${ps.lastPt.val >= 0 ? '+' : ''}${ps.lastPt.val.toFixed(1)}%`, ps.lastPt.x + 21, ps.lastPt.y);
    }
  }

  const hIdx = Number(opts.hoverIdx);
  if (Number.isInteger(hIdx) && hIdx >= 0 && hIdx < n) {
    const hx = model.xCoords[hIdx];
    ctx.save();
    ctx.strokeStyle = cDim;
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(hx, model.plot.y);
    ctx.lineTo(hx, model.plot.y + model.plot.h);
    ctx.stroke();
    ctx.restore();
    for (const ps of model.petSeries) {
      const hit = ps.pts.find((p) => p.idx === hIdx);
      if (hit) {
        ctx.beginPath();
        ctx.arc(hit.x, hit.y, 4.8, 0, Math.PI * 2);
        ctx.fillStyle = seatColors[ps.slotIdx % seatColors.length];
        ctx.fill();
      }
    }
  }

  ctx.restore();
  return model;
}
