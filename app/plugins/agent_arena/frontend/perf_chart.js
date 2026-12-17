// app/plugins/agent_arena/frontend/perf_chart.js · 主题自适应单宠净值与基准对比 Canvas 图表（T1-T8 零豁免）
import { fmtNum, pct } from '../../../web/shared/format.js';
import { readThemePalette, subscribeTheme } from '../../../web/shared/theme.js';

export function bindPerfChartTheme(onThemeChange) {
  return subscribeTheme((theme, palette) => {
    if (typeof onThemeChange === 'function') onThemeChange(theme, palette);
  });
}

export function computeChartModel(points, benchMode = 'both', box = {}) {
  const arr = Array.isArray(points) ? points.filter((p) => p && p.pet_ret_pct != null) : [];
  const width = Math.max(240, Number(box.width || 640));
  const height = Math.max(150, Number(box.height || 220));
  const pad = { top: 18, right: 16, bottom: 26, left: 52, ...(box.pad || {}) };
  const plot = {
    x: pad.left,
    y: pad.top,
    w: Math.max(40, width - pad.left - pad.right),
    h: Math.max(40, height - pad.top - pad.bottom),
  };

  if (!arr.length) {
    return { width, height, plot, points: [], yMin: -2, yMax: 2, yTicks: [-2, 0, 2], zeroY: plot.y + plot.h / 2, series: [] };
  }

  const showSh = benchMode === 'both' || benchMode === 'sh';
  const showAlla = benchMode === 'both' || benchMode === 'alla';
  const vals = [0];
  for (const p of arr) {
    vals.push(Number(p.pet_ret_pct));
    if (showSh && p.sh_ret_pct != null) vals.push(Number(p.sh_ret_pct));
    if (showAlla && p.alla_ret_pct != null) vals.push(Number(p.alla_ret_pct));
  }
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  const span = Math.max(1.0, hi - lo);
  lo -= span * 0.14;
  hi += span * 0.14;
  const rg = hi - lo || 1;

  const toX = (i) => (arr.length <= 1 ? plot.x + plot.w / 2 : plot.x + (i / (arr.length - 1)) * plot.w);
  const toY = (v) => plot.y + (1 - (Number(v) - lo) / rg) * plot.h;

  const mapped = arr.map((p, i) => ({
    idx: i,
    x: toX(i),
    yPet: toY(p.pet_ret_pct),
    ySh: p.sh_ret_pct != null ? toY(p.sh_ret_pct) : null,
    yAlla: p.alla_ret_pct != null ? toY(p.alla_ret_pct) : null,
    raw: p,
  }));

  const yTicks = [hi, (hi + 0) / 2, 0, (lo + 0) / 2, lo]
    .filter((v, idx, self) => idx === 0 || Math.abs(v - self[idx - 1]) > 0.15)
    .map((v) => ({ value: Number(v.toFixed(2)), y: toY(v), label: `${v > 0 ? '+' : ''}${v.toFixed(1)}%` }));

  const series = [
    ...(showAlla ? [{ key: 'alla', label: '全A等权', dashed: [4, 4], width: 1.5, pts: mapped.filter((m) => m.yAlla != null).map((m) => ({ x: m.x, y: m.yAlla })) }] : []),
    ...(showSh ? [{ key: 'sh', label: '上证指数', dashed: [6, 3], width: 1.8, pts: mapped.filter((m) => m.ySh != null).map((m) => ({ x: m.x, y: m.ySh })) }] : []),
    { key: 'pet', label: '宠物实盘', dashed: null, width: 2.4, pts: mapped.map((m) => ({ x: m.x, y: m.yPet })) },
  ];

  return { width, height, plot, points: mapped, yMin: lo, yMax: hi, yTicks, zeroY: toY(0), series };
}

export function hitTestChartX(model, mouseX) {
  const pts = model?.points || [];
  if (!pts.length) return -1;
  let bestIdx = 0;
  let bestDist = Infinity;
  for (let i = 0; i < pts.length; i += 1) {
    const d = Math.abs(pts[i].x - mouseX);
    if (d < bestDist) {
      bestDist = d;
      bestIdx = i;
    }
  }
  return bestIdx;
}

export function formatHoverSummary(pt) {
  if (!pt) return '将鼠标移到曲线上可查看每日收益与大盘超额对比';
  const bits = [
    `📅 ${pt.label || pt.date || '—'}`,
    `净值 ${fmtNum(pt.equity, 0)}`,
    `宠物 ${pct(pt.pet_ret_pct)}`,
  ];
  if (pt.sh_ret_pct != null) {
    const ex = Number(pt.pet_ret_pct) - Number(pt.sh_ret_pct);
    bits.push(`上证 ${pct(pt.sh_ret_pct)}（超额 ${pct(ex)}）`);
  }
  if (pt.alla_ret_pct != null) {
    const exA = Number(pt.pet_ret_pct) - Number(pt.alla_ret_pct);
    bits.push(`全A ${pct(pt.alla_ret_pct)}（超额 ${pct(exA)}）`);
  }
  return bits.join(' ｜ ');
}

export function drawPerfChart(canvas, curveData, opts = {}) {
  if (!canvas || typeof canvas.getContext !== 'function') return null;
  const pal = readThemePalette();
  const rectW = canvas.clientWidth || Number(canvas.getAttribute?.('width') || 640) || 640;
  const rectH = canvas.clientHeight || Number(canvas.getAttribute?.('height') || 220) || 220;
  const dpr = typeof window !== 'undefined' && window.devicePixelRatio ? Math.min(2, window.devicePixelRatio) : 1;
  canvas.width = Math.round(rectW * dpr);
  canvas.height = Math.round(rectH * dpr);

  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, rectW, rectH);

  const model = computeChartModel(curveData?.points || [], opts.benchMode || 'both', { width: rectW, height: rectH });
  const cGrid = pal.lineSoft || pal.line || 'currentColor';
  const cDim = pal.dim || pal.fg || 'currentColor';
  const cAccent = pal.accent || pal.fgStrong || 'currentColor';
  const cWarn = pal.warn || pal.fgStrong || 'currentColor';
  const cFg = pal.fgStrong || pal.fg || 'currentColor';

  if (!model.points.length) {
    ctx.fillStyle = cDim;
    ctx.font = '12px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('尚无实盘净值采样，宠物完成报到或首笔交易后自动绘制净值对比曲线', rectW / 2, rectH / 2);
    ctx.restore();
    return model;
  }

  // 网格与 Y 轴刻度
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

  // X 轴首/中/末日期标签
  const pts = model.points;
  const xLabelsIdx = pts.length <= 2 ? pts.map((_, i) => i) : [0, Math.floor((pts.length - 1) / 2), pts.length - 1];
  ctx.fillStyle = cDim;
  ctx.font = '11px monospace';
  ctx.textBaseline = 'top';
  for (const i of xLabelsIdx) {
    const m = pts[i];
    ctx.textAlign = i === 0 ? 'left' : (i === pts.length - 1 ? 'right' : 'center');
    ctx.fillText(String(m.raw.label || m.raw.date || ''), m.x, model.plot.y + model.plot.h + 7);
  }

  // 逐条折线绘制
  const colorByKey = { pet: cAccent, sh: cWarn, alla: cDim };
  for (const s of model.series) {
    if (!s.pts.length) continue;
    ctx.save();
    ctx.strokeStyle = colorByKey[s.key] || cAccent;
    ctx.lineWidth = s.width;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    if (s.dashed) ctx.setLineDash(s.dashed);
    ctx.beginPath();
    s.pts.forEach((p, idx) => {
      if (idx === 0) ctx.moveTo(p.x, p.y);
      else ctx.lineTo(p.x, p.y);
    });
    ctx.stroke();
    ctx.restore();
  }

  // 宠物净值节点圆点
  for (const m of pts) {
    ctx.beginPath();
    ctx.arc(m.x, m.yPet, pts.length <= 12 ? 3.2 : 2.2, 0, Math.PI * 2);
    ctx.fillStyle = cAccent;
    ctx.fill();
  }

  // 悬停十字准星
  const hIdx = Number(opts.hoverIdx);
  if (Number.isInteger(hIdx) && hIdx >= 0 && hIdx < pts.length) {
    const hp = pts[hIdx];
    ctx.save();
    ctx.strokeStyle = cDim;
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(hp.x, model.plot.y);
    ctx.lineTo(hp.x, model.plot.y + model.plot.h);
    ctx.stroke();
    ctx.restore();

    ctx.beginPath();
    ctx.arc(hp.x, hp.yPet, 5, 0, Math.PI * 2);
    ctx.fillStyle = cAccent;
    ctx.fill();
    if (hp.ySh != null && (opts.benchMode === 'both' || opts.benchMode === 'sh')) {
      ctx.beginPath();
      ctx.arc(hp.x, hp.ySh, 4, 0, Math.PI * 2);
      ctx.fillStyle = cWarn;
      ctx.fill();
    }
  }

  ctx.restore();
  return model;
}
