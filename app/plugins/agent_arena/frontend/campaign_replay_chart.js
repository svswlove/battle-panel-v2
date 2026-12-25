// app/plugins/agent_arena/frontend/campaign_replay_chart.js · 战役历史日K+B/S买卖点、单宠净值与同场多宠赛马叠加 Canvas 图（零裸色、订阅主题）
import { fmtNum, pct } from '../../../web/shared/format.js';
import { readThemePalette } from '../../../web/shared/theme.js';
import { drawPixelAvatarOnCanvas, extractAvatarRows } from './pixel_avatar.js?v=0.9.2';

const SEAT_COLOR_VARS = ['--accent', '--up', '--down', '--purple-300', '--cyan-300', '--mf-orange', '--signal-main', '--temp-mid'];

function readCssVar(varName, fallback) {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const cs = root && typeof getComputedStyle === 'function' ? getComputedStyle(root) : null;
  const v = cs && varName ? String(cs.getPropertyValue(varName) || '').trim() : '';
  return v || fallback;
}

function prepCanvas(canvas, defW, defH) {
  if (!canvas || typeof canvas.getContext !== 'function') return null;
  const w = canvas.clientWidth || Number(canvas.getAttribute?.('width') || defW) || defW;
  const h = canvas.clientHeight || Number(canvas.getAttribute?.('height') || defH) || defH;
  const dpr = typeof window !== 'undefined' && window.devicePixelRatio ? Math.min(2, window.devicePixelRatio) : 1;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h, pal: readThemePalette() };
}

export function drawCampaignKlineChart(canvas, bars, markers, stopLevels, opts = {}) {
  const env = prepCanvas(canvas, 560, 250);
  if (!env) return null;
  const { ctx, w, h, pal } = env;
  const arr = Array.isArray(bars) ? bars : [];
  const mks = Array.isArray(markers) ? markers : [];
  const stops = Array.isArray(stopLevels) ? stopLevels.filter((v) => Number(v) > 0) : [];
  const pad = { top: 20, right: 54, bottom: 26, left: 12 };
  const plot = { x: pad.left, y: pad.top, w: Math.max(40, w - pad.left - pad.right), h: Math.max(40, h - pad.top - pad.bottom) };

  const cUp = pal.up || pal.fgStrong || 'currentColor';
  const cDown = pal.down || pal.fgStrong || 'currentColor';
  const cAcc = pal.accent || pal.fgStrong || 'currentColor';
  const cWarn = pal.warn || pal.fgStrong || 'currentColor';
  const cGrid = pal.lineSoft || pal.line || 'currentColor';
  const cDim = pal.dim || pal.fg || 'currentColor';
  const cCard = pal.card || pal.bg || 'transparent';
  const cFg = pal.fgStrong || pal.fg || 'currentColor';

  if (!arr.length) {
    ctx.fillStyle = cDim;
    ctx.font = '12px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(opts.emptyText || '本局暂无标的日 K 线数据（仍可通过右侧净值曲线与下方时间线回放）', w / 2, h / 2);
    ctx.restore();
    return { plot, bars: [], markers: [] };
  }

  const prices = [];
  for (const b of arr) {
    prices.push(Number(b.low), Number(b.high));
  }
  for (const m of mks) if (Number(m.price) > 0) prices.push(Number(m.price));
  for (const s of stops) prices.push(Number(s));
  let lo = Math.min(...prices);
  let hi = Math.max(...prices);
  const span = Math.max(0.05, hi - lo);
  lo -= span * 0.14;
  hi += span * 0.16;
  const rg = hi - lo || 1;
  const stepX = plot.w / Math.max(1, arr.length);
  const candleW = Math.max(3, Math.min(13, stepX * 0.62));
  const toX = (i) => plot.x + (i + 0.5) * stepX;
  const toY = (v) => plot.y + (1 - (Number(v) - lo) / rg) * plot.h;
  const dateIdx = new Map(arr.map((b, i) => [String(b.date || ''), i]));

  // Y 网格与右侧价格刻度
  ctx.font = '10px monospace';
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  for (let k = 0; k <= 4; k += 1) {
    const val = lo + (rg * k) / 4;
    const y = toY(val);
    ctx.save();
    ctx.strokeStyle = cGrid;
    ctx.setLineDash([2, 3]);
    ctx.beginPath();
    ctx.moveTo(plot.x, y);
    ctx.lineTo(plot.x + plot.w, y);
    ctx.stroke();
    ctx.restore();
    ctx.fillStyle = cDim;
    ctx.fillText(val.toFixed(2), plot.x + plot.w + 5, y);
  }

  // 回放当前日期竖向引导与未来柔和遮罩
  const curDate = String(opts.cursorDate || '');
  let curBarIdx = -1;
  if (curDate) {
    for (let i = 0; i < arr.length; i += 1) {
      if (String(arr[i].date) <= curDate) curBarIdx = i;
    }
  }
  if (curBarIdx >= 0 && curBarIdx < arr.length - 1) {
    const cutX = toX(curBarIdx) + stepX * 0.5;
    ctx.save();
    ctx.fillStyle = cCard;
    ctx.globalAlpha = 0.42;
    ctx.fillRect(cutX, plot.y, Math.max(0, plot.x + plot.w - cutX), plot.h);
    ctx.restore();
  }

  // 1R 止损虚线
  for (const sVal of stops.slice(0, 3)) {
    const sy = toY(sVal);
    if (sy < plot.y || sy > plot.y + plot.h) continue;
    ctx.save();
    ctx.strokeStyle = cWarn;
    ctx.lineWidth = 1.2;
    ctx.setLineDash([5, 3]);
    ctx.beginPath();
    ctx.moveTo(plot.x, sy);
    ctx.lineTo(plot.x + plot.w, sy);
    ctx.stroke();
    ctx.fillStyle = cWarn;
    ctx.font = '10px monospace';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'bottom';
    ctx.fillText(`1R ${Number(sVal).toFixed(2)}`, plot.x + plot.w - 3, sy - 2);
    ctx.restore();
  }

  // 日 K 蜡烛与 MA5
  const mappedBars = [];
  for (let i = 0; i < arr.length; i += 1) {
    const b = arr[i];
    const x = toX(i);
    const up = Number(b.close) >= Number(b.open);
    const col = up ? cUp : cDown;
    const yO = toY(b.open);
    const yC = toY(b.close);
    const yH = toY(b.high);
    const yL = toY(b.low);
    ctx.strokeStyle = col;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(x, yH);
    ctx.lineTo(x, yL);
    ctx.stroke();
    const top = Math.min(yO, yC);
    const bh = Math.max(1.5, Math.abs(yC - yO));
    ctx.fillStyle = col;
    ctx.fillRect(x - candleW / 2, top, candleW, bh);
    mappedBars.push({ idx: i, x, yH, yL, raw: b });
  }

  // MA5 均线
  if (arr.length >= 5) {
    ctx.save();
    ctx.strokeStyle = cAcc;
    ctx.lineWidth = 1.2;
    ctx.globalAlpha = 0.72;
    ctx.beginPath();
    for (let i = 4; i < arr.length; i += 1) {
      const avg = (arr[i].close + arr[i - 1].close + arr[i - 2].close + arr[i - 3].close + arr[i - 4].close) / 5;
      const mx = toX(i);
      const my = toY(avg);
      if (i === 4) ctx.moveTo(mx, my); else ctx.lineTo(mx, my);
    }
    ctx.stroke();
    ctx.restore();
  }

  // 回放当前日期竖线
  if (curBarIdx >= 0) {
    const cx = toX(curBarIdx);
    ctx.save();
    ctx.strokeStyle = cAcc;
    ctx.lineWidth = 1.4;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(cx, plot.y);
    ctx.lineTo(cx, plot.y + plot.h);
    ctx.stroke();
    ctx.restore();
  }

  // B / S 买卖点标记叠加
  const cursorIdx = Number(opts.cursorIdx ?? -1);
  const drawnMarkers = [];
  const stackSlot = new Map();
  for (const m of mks) {
    const bi = dateIdx.get(String(m.trade_date || ''));
    if (bi === undefined) continue;
    const b = arr[bi];
    const isBuy = String(m.side || '').toUpperCase() === 'BUY';
    const slotKey = `${bi}:${isBuy ? 'B' : 'S'}`;
    const slotN = stackSlot.get(slotKey) || 0;
    stackSlot.set(slotKey, slotN + 1);
    const x = toX(bi);
    const y = isBuy ? Math.min(plot.y + plot.h - 9, toY(b.low) + 12 + slotN * 14) : Math.max(plot.y + 9, toY(b.high) - 12 - slotN * 14);
    const isAct = cursorIdx >= 0 && Number(m.timeline_idx) === cursorIdx;
    const isFuture = cursorIdx >= 0 && Number(m.timeline_idx) > cursorIdx;

    ctx.save();
    ctx.globalAlpha = isFuture ? 0.35 : 1.0;
    ctx.beginPath();
    ctx.arc(x, y, isAct ? 9 : 7, 0, Math.PI * 2);
    ctx.fillStyle = isBuy ? cUp : cDown;
    ctx.fill();
    if (isAct) {
      ctx.lineWidth = 2;
      ctx.strokeStyle = cFg;
      ctx.stroke();
    }
    ctx.fillStyle = cCard;
    ctx.font = 'bold 9px monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(isBuy ? 'B' : 'S', x, y + 0.5);
    ctx.restore();
    drawnMarkers.push({ x, y, raw: m });
  }

  // X 轴日期标签
  const xIdxs = arr.length <= 3 ? arr.map((_, i) => i) : [0, Math.floor((arr.length - 1) / 2), arr.length - 1];
  ctx.fillStyle = cDim;
  ctx.font = '10px monospace';
  ctx.textBaseline = 'top';
  for (const i of xIdxs) {
    ctx.textAlign = i === 0 ? 'left' : (i === arr.length - 1 ? 'right' : 'center');
    ctx.fillText(String(arr[i].label || arr[i].date || ''), toX(i), plot.y + plot.h + 7);
  }

  // 悬停准星
  const hIdx = Number(opts.hoverIdx ?? -1);
  if (hIdx >= 0 && hIdx < mappedBars.length) {
    const hb = mappedBars[hIdx];
    ctx.save();
    ctx.strokeStyle = cDim;
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 2]);
    ctx.beginPath();
    ctx.moveTo(hb.x, plot.y);
    ctx.lineTo(hb.x, plot.y + plot.h);
    ctx.stroke();
    ctx.restore();
  }

  ctx.restore();
  return { plot, bars: mappedBars, markers: drawnMarkers };
}

function drawYPercentTicks(ctx, plot, lo, hi, toY, cGrid, cDim, cFg) {
  ctx.font = '10px monospace';
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  for (const tv of [hi, (hi + lo) / 2, 0, lo].filter((v, i, a) => i === 0 || Math.abs(v - a[i - 1]) > 0.12)) {
    const y = toY(tv);
    const isZero = Math.abs(tv) < 0.01;
    ctx.save();
    ctx.strokeStyle = isZero ? cDim : cGrid;
    ctx.setLineDash(isZero ? [5, 3] : [2, 3]);
    ctx.beginPath();
    ctx.moveTo(plot.x, y);
    ctx.lineTo(plot.x + plot.w, y);
    ctx.stroke();
    ctx.restore();
    ctx.fillStyle = isZero ? cFg : cDim;
    ctx.fillText(`${tv > 0 ? '+' : ''}${tv.toFixed(1)}%`, plot.x - 6, y);
  }
}

function drawXAxisLabels(ctx, plot, labels, toX, cDim) {
  const n = labels.length;
  const xIdxs = n <= 2 ? labels.map((_, i) => i) : [0, Math.floor((n - 1) / 2), n - 1];
  ctx.fillStyle = cDim;
  ctx.font = '10px monospace';
  ctx.textBaseline = 'top';
  for (const i of xIdxs) {
    ctx.textAlign = i === 0 ? 'left' : (i === n - 1 ? 'right' : 'center');
    ctx.fillText(String(labels[i] || ''), toX(i), plot.y + plot.h + 7);
  }
}

export function drawCampaignEquityChart(canvas, eqPoints, timeline, opts = {}) {
  const env = prepCanvas(canvas, 560, 250);
  if (!env) return null;
  const { ctx, w, h, pal } = env;
  const pts = Array.isArray(eqPoints) ? eqPoints : [];
  const pad = { top: 20, right: 16, bottom: 26, left: 50 };
  const plot = { x: pad.left, y: pad.top, w: Math.max(40, w - pad.left - pad.right), h: Math.max(40, h - pad.top - pad.bottom) };

  const cAcc = pal.accent || pal.fgStrong || 'currentColor';
  const cUp = pal.up || pal.fgStrong || 'currentColor';
  const cDown = pal.down || pal.fgStrong || 'currentColor';
  const cWarn = pal.warn || pal.fgStrong || 'currentColor';
  const cGrid = pal.lineSoft || pal.line || 'currentColor';
  const cDim = pal.dim || pal.fg || 'currentColor';
  const cFg = pal.fgStrong || pal.fg || 'currentColor';

  if (!pts.length) {
    ctx.fillStyle = cDim;
    ctx.font = '12px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('早期记录缺少盘中净值采样点', w / 2, h / 2);
    ctx.restore();
    return { plot, points: [] };
  }

  const showBench = opts.benchMode !== 'off';
  const vals = [0];
  for (const p of pts) {
    vals.push(Number(p.return_pct || 0));
    if (showBench && p.sh_ret_pct != null) vals.push(Number(p.sh_ret_pct));
  }
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  const span = Math.max(0.8, hi - lo);
  lo -= span * 0.16;
  hi += span * 0.16;
  const rg = hi - lo || 1;
  const toX = (i) => (pts.length <= 1 ? plot.x + plot.w / 2 : plot.x + (i / (pts.length - 1)) * plot.w);
  const toY = (v) => plot.y + (1 - (Number(v) - lo) / rg) * plot.h;

  drawYPercentTicks(ctx, plot, lo, hi, toY, cGrid, cDim, cFg);

  const mapped = pts.map((p, i) => ({
    idx: i, x: toX(i), y: toY(p.return_pct || 0),
    ySh: p.sh_ret_pct != null ? toY(p.sh_ret_pct) : null, raw: p,
  }));
  const curEqIdx = Number.isInteger(opts.cursorEqIdx) && opts.cursorEqIdx >= 0 ? Math.min(pts.length - 1, opts.cursorEqIdx) : pts.length - 1;

  // 上证基准虚线
  if (showBench) {
    const shPts = mapped.filter((m) => m.ySh != null);
    if (shPts.length >= 2) {
      ctx.save();
      ctx.strokeStyle = cWarn;
      ctx.lineWidth = 1.4;
      ctx.setLineDash([5, 3]);
      ctx.beginPath();
      shPts.forEach((m, i) => { if (i === 0) ctx.moveTo(m.x, m.ySh); else ctx.lineTo(m.x, m.ySh); });
      ctx.stroke();
      ctx.restore();
    }
  }

  // 未来段半透明虚线
  if (curEqIdx < mapped.length - 1) {
    ctx.save();
    ctx.strokeStyle = cDim;
    ctx.globalAlpha = 0.45;
    ctx.lineWidth = 1.6;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    for (let i = curEqIdx; i < mapped.length; i += 1) {
      if (i === curEqIdx) ctx.moveTo(mapped[i].x, mapped[i].y); else ctx.lineTo(mapped[i].x, mapped[i].y);
    }
    ctx.stroke();
    ctx.restore();
  }

  // 已回放段高亮曲线与面积填充
  if (curEqIdx >= 0) {
    const walked = mapped.slice(0, curEqIdx + 1);
    if (walked.length >= 2) {
      ctx.save();
      ctx.fillStyle = cAcc;
      ctx.globalAlpha = 0.12;
      ctx.beginPath();
      ctx.moveTo(walked[0].x, toY(0));
      walked.forEach((m) => ctx.lineTo(m.x, m.y));
      ctx.lineTo(walked[walked.length - 1].x, toY(0));
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }
    ctx.save();
    ctx.strokeStyle = cAcc;
    ctx.lineWidth = 2.2;
    ctx.lineJoin = 'round';
    ctx.beginPath();
    walked.forEach((m, i) => { if (i === 0) ctx.moveTo(m.x, m.y); else ctx.lineTo(m.x, m.y); });
    ctx.stroke();
    ctx.restore();
  }

  // 叠加 B / S 买卖圆点到净值曲线
  const curTlIdx = Number(opts.cursorIdx ?? -1);
  for (const ev of (Array.isArray(timeline) ? timeline : [])) {
    if (!ev?.is_trade) continue;
    const ei = Number(ev.equity_idx);
    if (ei < 0 || ei >= mapped.length) continue;
    const mp = mapped[ei];
    const isBuy = ev.side === 'BUY';
    const isAct = curTlIdx >= 0 && ev.idx === curTlIdx;
    ctx.save();
    ctx.globalAlpha = (curTlIdx >= 0 && ev.idx > curTlIdx) ? 0.35 : 1.0;
    ctx.beginPath();
    ctx.arc(mp.x, mp.y, isAct ? 6 : 4, 0, Math.PI * 2);
    ctx.fillStyle = isBuy ? cUp : cDown;
    ctx.fill();
    if (isAct) { ctx.strokeStyle = cFg; ctx.lineWidth = 2; ctx.stroke(); }
    ctx.restore();
  }

  // 回放游标竖线与圆点
  if (curEqIdx >= 0 && curEqIdx < mapped.length) {
    const cp = mapped[curEqIdx];
    ctx.save();
    ctx.strokeStyle = cAcc;
    ctx.lineWidth = 1.2;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(cp.x, plot.y);
    ctx.lineTo(cp.x, plot.y + plot.h);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cp.x, cp.y, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = cAcc;
    ctx.fill();
    ctx.restore();
  }

  drawXAxisLabels(ctx, plot, pts.map((p) => p.label || ''), toX, cDim);
  ctx.restore();
  return { plot, points: mapped };
}

export function hitTestSeriesX(items, mouseX) {
  const arr = Array.isArray(items) ? items : [];
  if (!arr.length) return -1;
  let best = 0;
  let dist = Infinity;
  for (let i = 0; i < arr.length; i += 1) {
    const d = Math.abs(arr[i].x - mouseX);
    if (d < dist) { dist = d; best = i; }
  }
  return best;
}

export function formatKlineHoverText(bar, markers = []) {
  if (!bar) return '移动鼠标查看日线 OHLC，点击买卖点标记可跳转至该笔成交时刻';
  const dayMks = (Array.isArray(markers) ? markers : []).filter((m) => m.trade_date === bar.date);
  const mkTxt = dayMks.length ? ` ｜ 成交: ${dayMks.map((m) => `${m.side === 'BUY' ? '买' : '卖'}@${fmtNum(m.price, 2)}×${m.qty}`).join(' / ')}` : '';
  return `📅 ${bar.date} ｜ 开 ${fmtNum(bar.open, 2)} 高 ${fmtNum(bar.high, 2)} 低 ${fmtNum(bar.low, 2)} 收 ${fmtNum(bar.close, 2)}${mkTxt}`;
}

export function formatEquityHoverText(pt) {
  if (!pt) return '点击净值曲线任意点可直接跳转本地回放游标（零 Token 消耗）';
  const shTxt = pt.sh_ret_pct != null ? ` ｜ 上证 ${pct(pt.sh_ret_pct)}` : '';
  return `⏱ ${pt.label} ｜ 权益 ${fmtNum(pt.equity, 0)} ｜ 收益 ${pct(pt.return_pct)} ｜ 回撤 -${fmtNum(pt.drawdown_pct, 2)}%${shTxt}`;
}

export function drawCampaignCompareEquityChart(canvas, track, opts = {}) {
  const env = prepCanvas(canvas, 680, 250);
  if (!env) return null;
  const { ctx, w, h, pal } = env;
  const tr = track && Array.isArray(track.labels) ? track : { labels: [], sh_returns: [], alla_returns: [], series: [] };
  const pad = { top: 20, right: 116, bottom: 26, left: 52 };
  const plot = { x: pad.left, y: pad.top, w: Math.max(40, w - pad.left - pad.right), h: Math.max(40, h - pad.top - pad.bottom) };
  const cGrid = pal.lineSoft || pal.line || 'currentColor';
  const cDim = pal.dim || pal.fg || 'currentColor';
  const cWarn = pal.warn || pal.fgStrong || 'currentColor';
  const cFg = pal.fgStrong || pal.fg || 'currentColor';
  const cFallback = pal.accent || cFg;

  const n = tr.labels.length;
  if (!n || !tr.series.length) {
    ctx.fillStyle = cDim;
    ctx.font = '12px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('同场伙伴暂无可用净值采样点', w / 2, h / 2);
    ctx.restore();
    return { plot, points: [], track: tr };
  }

  const benchMode = opts.benchMode || 'sh';
  const showSh = benchMode === 'both' || benchMode === 'sh';
  const showAlla = benchMode === 'both' || benchMode === 'alla';
  const vals = [0];
  for (const s of tr.series) for (const v of s.returns) if (v != null && Number.isFinite(v)) vals.push(v);
  if (showSh) for (const v of tr.sh_returns) if (v != null && Number.isFinite(v)) vals.push(v);
  if (showAlla) for (const v of tr.alla_returns) if (v != null && Number.isFinite(v)) vals.push(v);

  const span = Math.max(0.9, Math.max(...vals) - Math.min(...vals));
  const lo = Math.min(...vals) - span * 0.15;
  const hi = Math.max(...vals) + span * 0.15;
  const rg = hi - lo || 1;
  const toX = (i) => (n <= 1 ? plot.x + plot.w / 2 : plot.x + (i / (n - 1)) * plot.w);
  const toY = (v) => plot.y + (1 - (Number(v) - lo) / rg) * plot.h;
  const points = tr.labels.map((lbl, i) => ({ idx: i, x: toX(i), label: lbl }));
  drawYPercentTicks(ctx, plot, lo, hi, toY, cGrid, cDim, cFg);

  const drawBench = (arr, col, dash) => {
    const bPts = arr.map((v, i) => (v != null ? { x: toX(i), y: toY(v) } : null)).filter(Boolean);
    if (bPts.length < 2) return;
    ctx.save();
    ctx.strokeStyle = col;
    ctx.lineWidth = 1.5;
    ctx.setLineDash(dash);
    ctx.beginPath();
    bPts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
    ctx.stroke();
    ctx.restore();
  };
  if (showAlla) drawBench(tr.alla_returns, cDim, [3, 4]);
  if (showSh) drawBench(tr.sh_returns, cWarn, [6, 3]);

  const seatPool = SEAT_COLOR_VARS.map((v) => readCssVar(v, cFallback));
  const endLabels = [];
  const drawnSeries = tr.series.map((s) => {
    const col = readCssVar(s.theme_color_var, seatPool[s.slot_idx % seatPool.length] || cFallback);
    const pts = s.returns.map((v, i) => (v != null ? { idx: i, x: toX(i), y: toY(v), val: v } : null)).filter(Boolean);
    if (pts.length) {
      const isCur = opts.activeAgentId ? s.agent_id === opts.activeAgentId : s.is_current;
      ctx.save();
      ctx.strokeStyle = col;
      ctx.lineWidth = isCur ? 2.6 : 2.0;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.beginPath();
      pts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
      ctx.stroke();
      ctx.restore();
      if (n <= 28) {
        for (const p of pts) {
          ctx.beginPath();
          ctx.arc(p.x, p.y, isCur ? 2.8 : 2.1, 0, Math.PI * 2);
          ctx.fillStyle = col;
          ctx.fill();
        }
      }
      const last = pts[pts.length - 1];
      endLabels.push({ s, col, x: last.x, y: last.y, val: last.val });
    }
    return { s, col, pts };
  });

  const minLY = plot.y + 7;
  const maxLY = plot.y + plot.h - 7;
  endLabels.sort((a, b) => a.y - b.y);
  for (let i = 0; i < endLabels.length; i += 1) {
    endLabels[i].y = Math.max(minLY, Math.min(maxLY, endLabels[i].y));
    if (i > 0 && endLabels[i].y - endLabels[i - 1].y < 14) endLabels[i].y = endLabels[i - 1].y + 14;
  }
  if (endLabels.length && endLabels[endLabels.length - 1].y > maxLY) {
    endLabels[endLabels.length - 1].y = maxLY;
    for (let i = endLabels.length - 2; i >= 0; i -= 1) {
      if (endLabels[i + 1].y - endLabels[i].y < 14) endLabels[i].y = Math.max(minLY, endLabels[i + 1].y - 14);
    }
  }
  for (const lb of endLabels) {
    drawPixelAvatarOnCanvas(ctx, extractAvatarRows(lb.s.avatar), lb.x + 5, lb.y - 7, 13, {
      primary: lb.col, light: cFg, dark: lb.col, ink: cFg, white: cFg, accent: cWarn,
    });
    ctx.fillStyle = lb.col;
    ctx.font = '10.5px sans-serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(`${String(lb.s.agent_name).slice(0, 4)} ${lb.val >= 0 ? '+' : ''}${lb.val.toFixed(1)}%`, lb.x + 20, lb.y);
  }

  const hIdx = Number(opts.hoverIdx ?? -1);
  if (Number.isInteger(hIdx) && hIdx >= 0 && hIdx < n) {
    const hx = toX(hIdx);
    ctx.save();
    ctx.strokeStyle = cDim;
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(hx, plot.y);
    ctx.lineTo(hx, plot.y + plot.h);
    ctx.stroke();
    ctx.restore();
    for (const ds of drawnSeries) {
      const hit = ds.pts.find((p) => p.idx === hIdx);
      if (hit) {
        ctx.beginPath();
        ctx.arc(hit.x, hit.y, 4.5, 0, Math.PI * 2);
        ctx.fillStyle = ds.col;
        ctx.fill();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = cFg;
        ctx.stroke();
      }
    }
  }

  drawXAxisLabels(ctx, plot, tr.labels, toX, cDim);
  ctx.restore();
  return { plot, points, track: tr };
}
