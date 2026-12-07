// 大霄观测 SVG 图表绘制：温度-沪深300 双轴对照图 & 宏观指标卡片 SVG + 悬浮提示
import { esc, escAttr, num, sgn, clsNum, zoneOf } from './helpers.js';

export function drawMainTempChart(host, branch1, spanYears) {
  if (!host) return;
  const s = (branch1 && branch1.series) || {};
  const allDates = s.dates || [], allTemp = s.temp || [], allClose = s.close || [];
  const totalN = Math.min(allDates.length, allTemp.length, allClose.length);
  if (totalN < 2) { host.innerHTML = '<div class="dx-empty">曲线数据不足</div>'; return; }

  const keep = spanYears === 1 ? 250 : (spanYears === 2 ? 500 : totalN);
  const start = Math.max(0, totalN - keep);
  const dates = allDates.slice(start), temp = allTemp.slice(start), close = allClose.slice(start);
  const n = dates.length;
  const W = Math.max(420, Math.round(host.clientWidth || 780));
  const H = 264, L = 44, R = 60, T = 14, B = 28;
  const iw = W - L - R, ih = H - T - B;
  const cMin = Math.min.apply(null, close), cMax = Math.max.apply(null, close);
  const pad = (cMax - cMin) * 0.1 || 1;
  const lo = cMin - pad, hi = cMax + pad;
  const x = (i) => L + iw * i / (n - 1);
  const yT = (v) => T + ih * (1 - v / 100);
  const yP = (v) => T + ih * (1 - (v - lo) / (hi - lo));

  const p = [];
  p.push('<rect class="band-low" x="' + L + '" y="' + yT(25) + '" width="' + iw + '" height="' + (yT(0) - yT(25)) + '"/>');
  p.push('<rect class="band-hi" x="' + L + '" y="' + yT(100) + '" width="' + iw + '" height="' + (yT(65) - yT(100)) + '"/>');
  [0, 25, 50, 75, 100].forEach((v) => {
    p.push('<line class="grid" x1="' + L + '" y1="' + yT(v) + '" x2="' + (W - R) + '" y2="' + yT(v) + '"/>');
    p.push('<text class="ax" x="' + (L - 8) + '" y="' + (yT(v) + 3.5) + '" text-anchor="end">' + v + '</text>');
  });
  [lo, (lo + hi) / 2, hi].forEach((v) => {
    p.push('<text class="ax" x="' + (W - R + 8) + '" y="' + (yP(v) + 3.5) + '">' + Math.round(v) + '</text>');
  });
  [25, 65].forEach((v) => {
    p.push('<line class="ref" x1="' + L + '" y1="' + yT(v) + '" x2="' + (W - R) + '" y2="' + yT(v) + '"/>');
  });
  const step = Math.max(1, Math.round(n / 6));
  for (let i = 0; i < n; i += step) {
    p.push('<text class="ax" x="' + x(i) + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(String(dates[i]).slice(0, 7)) + '</text>');
  }
  const tPts = temp.map((v, i) => x(i).toFixed(1) + ',' + yT(v == null ? 0 : v).toFixed(1));
  const areaPts = L + ',' + yT(0) + ' ' + tPts.join(' ') + ' ' + (L + iw).toFixed(1) + ',' + yT(0);
  p.push('<polygon class="area-t" points="' + areaPts + '"/>');
  p.push('<polyline class="line-p" points="' + close.map((v, i) => x(i).toFixed(1) + ',' + yP(v).toFixed(1)).join(' ') + '"/>');
  p.push('<polyline class="line-t" points="' + tPts.join(' ') + '"/>');
  p.push('<line class="hover-line" data-hl="1" x1="0" y1="' + T + '" x2="0" y2="' + (T + ih) + '" style="display:none"/>');

  host.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="市场位置温度与沪深300走势">' + p.join('') + '</svg><div class="dx-tip"></div>';
  const tip = host.querySelector('.dx-tip');
  const svg = host.querySelector('svg');
  const hl = svg.querySelector('[data-hl="1"]');
  svg.addEventListener('mousemove', (ev) => {
    const rect = svg.getBoundingClientRect();
    const px = (ev.clientX - rect.left) / rect.width * W;
    let i = Math.max(0, Math.min(n - 1, Math.round((px - L) / iw * (n - 1))));
    const hx = x(i).toFixed(1);
    hl.setAttribute('x1', hx); hl.setAttribute('x2', hx); hl.style.display = 'block';
    const [z] = zoneOf(temp[i]);
    tip.style.display = 'block';
    tip.innerHTML = '<b>' + esc(dates[i]) + '</b><br>温度 <b>' + num(temp[i], 1) + '</b> 分（' + esc(z) + '）<br>沪深300 <b>' + num(close[i], 2) + '</b>';
    tip.style.left = Math.min(Math.max(6, (ev.clientX - rect.left) + 14), rect.width - 150) + 'px';
    tip.style.top = Math.max(6, ev.clientY - rect.top - 58) + 'px';
  });
  svg.addEventListener('mouseleave', () => { tip.style.display = 'none'; hl.style.display = 'none'; });
}

export function macroCardHtml(ind, catCls, spObj, sliceMacroSeries) {
  const pts = sliceMacroSeries(ind, spObj);
  const isUnemp = ind.key === 'unemployment';
  const refVal = isUnemp ? null : (ind.threshold != null ? Number(ind.threshold) : 0);
  const latest = ind.latest, mom = ind.mom;
  let valCls = 'dx-flat';
  if (latest != null && refVal != null) valCls = latest >= refVal ? 'dx-up' : 'dx-down';
  let momCls = 'dx-flat';
  if (mom != null) momCls = isUnemp ? (mom < 0 ? 'dx-down' : (mom > 0 ? 'dx-up' : 'dx-flat')) : clsNum(mom);

  let chartHtml = '<div class="dx-empty">序列点不足</div>';
  let yMin = 0, yMax = 100;
  if (pts.length >= 2) {
    const vals = pts.map((p) => p[1]);
    let lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (refVal != null && ind.threshold != null) { lo = Math.min(lo, refVal - 1.2); hi = Math.max(hi, refVal + 1.2); }
    const span = Math.max(hi - lo, 0.8);
    yMin = lo - span * 0.14;
    yMax = hi + span * 0.14;

    const W = 520, H = 152, L = 42, R = 14, T = 10, B = 22;
    const iw = W - L - R, ih = H - T - B, n = pts.length;
    const x = (i) => L + iw * i / (n - 1);
    const y = (v) => T + ih * (1 - (v - yMin) / (yMax - yMin || 1));

    const parts = [];
    if (refVal != null && refVal >= yMin && refVal <= yMax) {
      const ry = y(refVal);
      parts.push('<rect class="band-hi" x="' + L + '" y="' + T + '" width="' + iw + '" height="' + Math.max(0, ry - T).toFixed(1) + '"/>');
      parts.push('<rect class="band-low" x="' + L + '" y="' + ry.toFixed(1) + '" width="' + iw + '" height="' + Math.max(0, T + ih - ry).toFixed(1) + '"/>');
    }
    for (let g = 0; g <= 3; g++) {
      const gyVal = yMin + (yMax - yMin) * g / 3, gy = y(gyVal);
      parts.push('<line class="grid" x1="' + L + '" y1="' + gy.toFixed(1) + '" x2="' + (W - R) + '" y2="' + gy.toFixed(1) + '"/>');
      parts.push('<text class="ax" x="' + (L - 5) + '" y="' + (gy + 3.5).toFixed(1) + '" text-anchor="end">' + gyVal.toFixed(1) + '</text>');
    }
    if (refVal != null && refVal >= yMin && refVal <= yMax) {
      const ry = y(refVal);
      parts.push('<line class="ref" x1="' + L + '" y1="' + ry.toFixed(1) + '" x2="' + (W - R) + '" y2="' + ry.toFixed(1) + '"/>');
    }
    [0, Math.floor((n - 1) / 2), n - 1].forEach((idx, k) => {
      const anchor = k === 0 ? 'start' : (k === 2 ? 'end' : 'middle');
      parts.push('<text class="ax" x="' + x(idx).toFixed(1) + '" y="' + (H - 5) + '" text-anchor="' + anchor + '">' + esc(pts[idx][0]) + '</text>');
    });
    const polyPts = pts.map((p, i) => x(i).toFixed(1) + ',' + y(p[1]).toFixed(1));
    const baseY = (refVal != null && refVal >= yMin && refVal <= yMax) ? y(refVal) : (T + ih);
    const areaPts = L + ',' + baseY.toFixed(1) + ' ' + polyPts.join(' ') + ' ' + (W - R) + ',' + baseY.toFixed(1);
    parts.push('<polygon class="area" points="' + areaPts + '"/>');
    parts.push('<polyline class="line" points="' + polyPts.join(' ') + '"/>');
    parts.push('<circle class="dot" cx="' + x(n - 1).toFixed(1) + '" cy="' + y(pts[n - 1][1]).toFixed(1) + '" r="3.4"/>');
    parts.push('<line class="hover-line" data-hl="1" x1="0" y1="' + T + '" x2="0" y2="' + (T + ih) + '" style="display:none"/>');
    parts.push('<circle class="dot" data-hdot="1" cx="0" cy="0" r="4.2" style="display:none"/>');
    chartHtml = '<svg class="' + catCls + '" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="' + escAttr(ind.name) + '走势">' + parts.join('') + '</svg><div class="dx-tip"></div>';
  }

  return '<article class="dx-macro-card">'
    + '  <div class="dx-macro-top"><div class="dx-macro-title"><span class="dx-macro-name">' + esc(ind.name) + '</span>'
    + '    <span class="dx-macro-period">最新期 ' + esc(ind.last || '—') + (ind.threshold != null ? ' · 基准 ' + ind.threshold : '') + '</span></div>'
    + '    <div class="dx-macro-val-box"><span class="dx-macro-val ' + valCls + '">' + (latest == null ? '—' : num(latest, 2) + esc(ind.unit || '%')) + '</span>'
    + '    <span class="dx-macro-mom ' + momCls + '">较上期 ' + (mom == null ? '—' : sgn(mom, 2) + esc(ind.unit || '%')) + '</span></div></div>'
    + '  <div class="dx-macro-chart" data-mkey="' + escAttr(ind.key) + '" data-ymin="' + yMin.toFixed(4) + '" data-ymax="' + yMax.toFixed(4) + '">' + chartHtml + '</div>'
    + '  <div class="dx-macro-foot"><span>区间：' + esc(ind.first || '—') + ' ~ ' + esc(ind.last || '—') + '</span><span>全量 ' + esc(ind.n || 0) + ' 期</span></div>'
    + '  <details class="dx-details dx-macro-det"><summary>口径与市场影响</summary><div class="dx-details-body">'
    + '    <div><b>指标说明：</b>' + esc(ind.desc || '—') + '</div>'
    + '    <div><b>市场影响：</b>' + esc(ind.impact || '—') + '</div>'
    + (ind.note ? '<div><b>口径备注：</b>' + esc(ind.note) + '</div>' : '')
    + '  </div></details></article>';
}

export function bindMacroChartTooltips(host, inds, spObj, sliceMacroSeries) {
  const indMap = new Map();
  inds.forEach((ind) => indMap.set(ind.key, ind));
  host.querySelectorAll('.dx-macro-chart[data-mkey]').forEach((box) => {
    const ind = indMap.get(box.getAttribute('data-mkey'));
    if (!ind) return;
    const pts = sliceMacroSeries(ind, spObj);
    if (pts.length < 2) return;
    const svg = box.querySelector('svg'), tip = box.querySelector('.dx-tip');
    const hl = svg && svg.querySelector('[data-hl="1"]'), hdot = svg && svg.querySelector('[data-hdot="1"]');
    if (!svg || !tip || !hl) return;
    const W = 520, L = 42, R = 14, iw = W - L - R, T = 10, B = 22, ih = 152 - T - B;
    const yMin = Number(box.getAttribute('data-ymin')), yMax = Number(box.getAttribute('data-ymax'));
    const n = pts.length;
    svg.addEventListener('mousemove', (ev) => {
      const rect = svg.getBoundingClientRect();
      const px = (ev.clientX - rect.left) / rect.width * W;
      let i = Math.max(0, Math.min(n - 1, Math.round((px - L) / iw * (n - 1))));
      const xPos = L + iw * i / (n - 1), yPos = T + ih * (1 - (pts[i][1] - yMin) / (yMax - yMin || 1));
      hl.setAttribute('x1', xPos.toFixed(1)); hl.setAttribute('x2', xPos.toFixed(1)); hl.style.display = 'block';
      if (hdot) { hdot.setAttribute('cx', xPos.toFixed(1)); hdot.setAttribute('cy', yPos.toFixed(1)); hdot.style.display = 'block'; }
      const prev = i > 0 ? pts[i - 1][1] : null, diff = prev == null ? null : (pts[i][1] - prev);
      tip.style.display = 'block';
      tip.innerHTML = '<b>' + esc(pts[i][0]) + '</b><br>当期：<b>' + num(pts[i][1], 2) + esc(ind.unit || '%') + '</b>'
        + (diff == null ? '' : '<br>较上期：<b>' + sgn(diff, 2) + esc(ind.unit || '%') + '</b>');
      tip.style.left = Math.min(Math.max(6, (ev.clientX - rect.left) + 12), Math.max(20, rect.width - 140)) + 'px';
      tip.style.top = Math.max(6, ev.clientY - rect.top - 52) + 'px';
    });
    svg.addEventListener('mouseleave', () => {
      tip.style.display = 'none'; hl.style.display = 'none'; if (hdot) hdot.style.display = 'none';
    });
  });
}
