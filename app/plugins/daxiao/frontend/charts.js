// 大霄观测 SVG 图表绘制：温度-沪深300 双轴对照图 & 宏观指标卡片 SVG + 悬浮提示
import { esc, escAttr, num, sgn, clsNum, zoneOf, detailsBox } from './helpers.js';

const MC = { W: 520, H: 152, L: 42, R: 14, T: 10, B: 22, iw: 464, ih: 120 };

function bindSvgHover(svg, tip, hl, hdot, { W, L, iw, n, tipW, tipY }, render) {
  svg.addEventListener('mousemove', (ev) => {
    const r = svg.getBoundingClientRect();
    const i = Math.max(0, Math.min(n - 1, Math.round((((ev.clientX - r.left) / r.width * W) - L) / iw * (n - 1))));
    const { xPos, yPos, html } = render(i);
    hl.setAttribute('x1', xPos); hl.setAttribute('x2', xPos); hl.style.display = 'block';
    if (hdot && yPos != null) { hdot.setAttribute('cx', xPos); hdot.setAttribute('cy', yPos); hdot.style.display = 'block'; }
    tip.style.display = 'block'; tip.innerHTML = html;
    tip.style.left = `${Math.min(Math.max(6, ev.clientX - r.left + 12), Math.max(20, r.width - tipW))}px`;
    tip.style.top = `${Math.max(6, ev.clientY - r.top - tipY)}px`;
  });
  svg.addEventListener('mouseleave', () => { tip.style.display = hl.style.display = 'none'; if (hdot) hdot.style.display = 'none'; });
}

export function drawMainTempChart(host, branch1, spanYears) {
  if (!host) return;
  const s = branch1?.series || {}, allDates = s.dates || [], allTemp = s.temp || [], allClose = s.close || [];
  const totalN = Math.min(allDates.length, allTemp.length, allClose.length);
  if (totalN < 2) { host.innerHTML = '<div class="dx-empty">曲线数据不足</div>'; return; }
  const start = Math.max(0, totalN - (spanYears === 1 ? 250 : spanYears === 2 ? 500 : totalN));
  const dates = allDates.slice(start), temp = allTemp.slice(start), close = allClose.slice(start);
  const n = dates.length, W = Math.max(420, Math.round(host.clientWidth || 780)), H = 264, L = 44, R = 60, T = 14, B = 28, iw = W - L - R, ih = H - T - B;
  const cMin = Math.min(...close), cMax = Math.max(...close), pad = (cMax - cMin) * 0.1 || 1, lo = cMin - pad, hi = cMax + pad;
  const x = (i) => L + iw * i / (n - 1), yT = (v) => T + ih * (1 - v / 100), yP = (v) => T + ih * (1 - (v - lo) / (hi - lo));
  const tPts = temp.map((v, i) => `${x(i).toFixed(1)},${yT(v ?? 0).toFixed(1)}`), step = Math.max(1, Math.round(n / 6)), xTicks = [];
  for (let i = 0; i < n; i += step) xTicks.push(`<text class="ax" x="${x(i)}" y="${H - 8}" text-anchor="middle">${esc(String(dates[i]).slice(0, 7))}</text>`);
  const parts = [
    `<rect class="band-low" x="${L}" y="${yT(25)}" width="${iw}" height="${yT(0) - yT(25)}"/><rect class="band-hi" x="${L}" y="${yT(100)}" width="${iw}" height="${yT(65) - yT(100)}"/>`,
    ...[0, 25, 50, 75, 100].map((v) => `<line class="grid" x1="${L}" y1="${yT(v)}" x2="${W - R}" y2="${yT(v)}"/><text class="ax" x="${L - 8}" y="${yT(v) + 3.5}" text-anchor="end">${v}</text>`),
    ...[lo, (lo + hi) / 2, hi].map((v) => `<text class="ax" x="${W - R + 8}" y="${yP(v) + 3.5}">${Math.round(v)}</text>`),
    ...[25, 65].map((v) => `<line class="ref" x1="${L}" y1="${yT(v)}" x2="${W - R}" y2="${yT(v)}"/>`),
    ...xTicks, `<polygon class="area-t" points="${L},${yT(0)} ${tPts.join(' ')} ${(L + iw).toFixed(1)},${yT(0)}"/>`,
    `<polyline class="line-p" points="${close.map((v, i) => `${x(i).toFixed(1)},${yP(v).toFixed(1)}`).join(' ')}"/><polyline class="line-t" points="${tPts.join(' ')}"/>`,
    `<line class="hover-line" data-hl="1" x1="0" y1="${T}" x2="0" y2="${T + ih}" style="display:none"/>`,
  ];
  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="市场位置温度与沪深300走势">${parts.join('')}</svg><div class="dx-tip"></div>`;
  const svg = host.querySelector('svg');
  bindSvgHover(svg, host.querySelector('.dx-tip'), svg.querySelector('[data-hl="1"]'), null, { W, L, iw, n, tipW: 150, tipY: 58 }, (i) => ({
    xPos: x(i).toFixed(1), html: `<b>${esc(dates[i])}</b><br>温度 <b>${num(temp[i], 1)}</b> 分（${esc(zoneOf(temp[i])[0])}）<br>沪深300 <b>${num(close[i], 2)}</b>`,
  }));
}

export function macroCardHtml(ind, catCls, spObj, sliceMacroSeries) {
  const pts = sliceMacroSeries(ind, spObj), isUnemp = ind.key === 'unemployment', refVal = isUnemp ? null : (ind.threshold != null ? Number(ind.threshold) : 0);
  const { latest, mom } = ind, unit = esc(ind.unit || '%');
  const valCls = (latest != null && refVal != null) ? (latest >= refVal ? 'dx-up' : 'dx-down') : 'dx-flat';
  const momCls = mom == null ? 'dx-flat' : (isUnemp ? (mom < 0 ? 'dx-down' : mom > 0 ? 'dx-up' : 'dx-flat') : clsNum(mom));
  let chartHtml = '<div class="dx-empty">序列点不足</div>', yMin = 0, yMax = 100;
  if (pts.length >= 2) {
    const vals = pts.map((p) => p[1]), n = pts.length, { W, H, L, R, T, iw, ih } = MC;
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (refVal != null && ind.threshold != null) { lo = Math.min(lo, refVal - 1.2); hi = Math.max(hi, refVal + 1.2); }
    const span = Math.max(hi - lo, 0.8); yMin = lo - span * 0.14; yMax = hi + span * 0.14;
    const x = (i) => L + iw * i / (n - 1), y = (v) => T + ih * (1 - (v - yMin) / (yMax - yMin || 1));
    const hasRef = refVal != null && refVal >= yMin && refVal <= yMax, ry = hasRef ? y(refVal) : T + ih;
    const polyPts = pts.map((p, i) => `${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`);
    const parts = [
      ...(hasRef ? [`<rect class="band-hi" x="${L}" y="${T}" width="${iw}" height="${Math.max(0, ry - T).toFixed(1)}"/><rect class="band-low" x="${L}" y="${ry.toFixed(1)}" width="${iw}" height="${Math.max(0, T + ih - ry).toFixed(1)}"/>`] : []),
      ...[0, 1, 2, 3].map((g) => { const gv = yMin + (yMax - yMin) * g / 3, gy = y(gv); return `<line class="grid" x1="${L}" y1="${gy.toFixed(1)}" x2="${W - R}" y2="${gy.toFixed(1)}"/><text class="ax" x="${L - 5}" y="${(gy + 3.5).toFixed(1)}" text-anchor="end">${gv.toFixed(1)}</text>`; }),
      ...(hasRef ? [`<line class="ref" x1="${L}" y1="${ry.toFixed(1)}" x2="${W - R}" y2="${ry.toFixed(1)}"/>`] : []),
      ...[0, Math.floor((n - 1) / 2), n - 1].map((idx, k) => `<text class="ax" x="${x(idx).toFixed(1)}" y="${H - 5}" text-anchor="${k === 0 ? 'start' : k === 2 ? 'end' : 'middle'}">${esc(pts[idx][0])}</text>`),
      `<polygon class="area" points="${L},${ry.toFixed(1)} ${polyPts.join(' ')} ${W - R},${ry.toFixed(1)}"/><polyline class="line" points="${polyPts.join(' ')}"/>`,
      `<circle class="dot" cx="${x(n - 1).toFixed(1)}" cy="${y(pts[n - 1][1]).toFixed(1)}" r="3.4"/><line class="hover-line" data-hl="1" x1="0" y1="${T}" x2="0" y2="${T + ih}" style="display:none"/><circle class="dot" data-hdot="1" cx="0" cy="0" r="4.2" style="display:none"/>`,
    ];
    chartHtml = `<svg class="${catCls}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="${escAttr(ind.name)}走势">${parts.join('')}</svg><div class="dx-tip"></div>`;
  }
  return `<article class="dx-macro-card"><div class="dx-macro-top"><div class="dx-macro-title"><span class="dx-macro-name">${esc(ind.name)}</span><span class="dx-macro-period">最新期 ${esc(ind.last || '—')}${ind.threshold != null ? ` · 基准 ${ind.threshold}` : ''}</span></div><div class="dx-macro-val-box"><span class="dx-macro-val ${valCls}">${latest == null ? '—' : num(latest, 2) + unit}</span><span class="dx-macro-mom ${momCls}">较上期 ${mom == null ? '—' : sgn(mom, 2) + unit}</span></div></div>`
    + `<div class="dx-macro-chart" data-mkey="${escAttr(ind.key)}" data-ymin="${yMin.toFixed(4)}" data-ymax="${yMax.toFixed(4)}">${chartHtml}</div>`
    + `<div class="dx-macro-foot"><span>区间：${esc(ind.first || '—')} ~ ${esc(ind.last || '—')}</span><span>全量 ${esc(ind.n || 0)} 期</span></div>`
    + detailsBox('口径与市场影响', [`<b>指标说明：</b>${esc(ind.desc || '—')}`, `<b>市场影响：</b>${esc(ind.impact || '—')}`, ind.note && `<b>口径备注：</b>${esc(ind.note)}`], 'dx-details dx-macro-det') + '</article>';
}

export function bindMacroChartTooltips(host, inds, spObj, sliceMacroSeries) {
  const indMap = new Map(inds.map((ind) => [ind.key, ind]));
  host.querySelectorAll('.dx-macro-chart[data-mkey]').forEach((box) => {
    const ind = indMap.get(box.getAttribute('data-mkey')), pts = ind ? sliceMacroSeries(ind, spObj) : [];
    const svg = box.querySelector('svg'), tip = box.querySelector('.dx-tip'), hl = svg?.querySelector('[data-hl="1"]');
    if (pts.length < 2 || !svg || !tip || !hl) return;
    const { W, L, iw, T, ih } = MC, n = pts.length, unit = esc(ind.unit || '%');
    const yMin = Number(box.getAttribute('data-ymin')), yMax = Number(box.getAttribute('data-ymax'));
    bindSvgHover(svg, tip, hl, svg.querySelector('[data-hdot="1"]'), { W, L, iw, n, tipW: 140, tipY: 52 }, (i) => {
      const diff = i > 0 ? pts[i][1] - pts[i - 1][1] : null;
      return {
        xPos: (L + iw * i / (n - 1)).toFixed(1), yPos: (T + ih * (1 - (pts[i][1] - yMin) / (yMax - yMin || 1))).toFixed(1),
        html: `<b>${esc(pts[i][0])}</b><br>当期：<b>${num(pts[i][1], 2)}${unit}</b>${diff == null ? '' : `<br>较上期：<b>${sgn(diff, 2)}${unit}</b>`}`,
      };
    });
  });
}
