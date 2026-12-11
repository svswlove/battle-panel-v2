// 情绪温度计 · 近 60 日趋势 SVG 图（玻璃渐变面积填充 + 冰点/过热区间带 + 悬浮十字光标与日期详情卡）

import {
  num, splitSegments, burstRate, heroZoneOf, fmt, fmtPct, md, el, svgEl,
} from './helpers.js';

let chartUidSeq = 0;

/** 纯几何与数据模型：供 drawChart 渲染与 Node 离线单测共用。 */
export function buildChartModel(opt) {
  const { hist, pdates, breakDate, flow, width: rawWidth } = opt || {};
  if (!Array.isArray(hist) || !hist.length) return null;

  const width = Math.max(380, rawWidth || 720);
  const padL = 34;
  const padR = 52;
  const padT = 12;
  const H_MAIN = 172;
  const H_GAP = 12;
  const H_BAR = 44;
  const H_AXIS = 22;
  const barTop = padT + H_MAIN + H_GAP;
  const height = barTop + H_BAR + H_AXIS;
  const plotW = width - padL - padR;
  const plotH = H_MAIN;
  const n = hist.length;

  const xAt = (i) => +(padL + (n <= 1 ? plotW / 2 : (plotW * i) / (n - 1))).toFixed(2);
  const yAt = (v) => +(padT + plotH * (1 - Math.max(0, Math.min(100, v)) / 100)).toFixed(2);
  const upMax = Math.max(1, Math.max.apply(null, hist.map((r) => num(r.up_cnt) || 0)));
  const yUp = (v) => +(barTop + H_BAR * (1 - Math.max(0, Math.min(upMax, v)) / upMax)).toFixed(2);

  // 冰点 (<25) 与过热 (>=70) 参考区间带
  const hotBand = { y: yAt(100), height: +(yAt(70) - yAt(100)).toFixed(2), label: '过热区 ≥70' };
  const iceBand = { y: yAt(25), height: +(yAt(0) - yAt(25)).toFixed(2), label: '冰点区 <25' };

  const dateIndex = new Map();
  hist.forEach((r, idx) => { dateIndex.set(String(r.date), idx); });

  const scorePts = hist.map((r, i) => ({ date: r.date, value: num(r.score), x: xAt(i) }));
  const rawScoreSegs = splitSegments(scorePts, null);
  const baseY = yAt(0);
  const scoreSegs = rawScoreSegs.map((seg) => {
    const coords = seg.map((p) => {
      const i = dateIndex.get(String(p.date));
      return { x: xAt(i), y: yAt(p.value), date: p.date, value: p.value };
    });
    const pointsAttr = coords.map((c) => c.x + ',' + c.y).join(' ');
    let areaD = '';
    if (coords.length >= 2) {
      areaD = 'M ' + coords[0].x + ' ' + baseY + ' '
        + coords.map((c) => 'L ' + c.x + ' ' + c.y).join(' ')
        + ' L ' + coords[coords.length - 1].x + ' ' + baseY + ' Z';
    }
    return { coords, pointsAttr, areaD };
  });

  const panicMap = pdates || {};
  const panicPts = hist.map((r, i) => {
    const row = panicMap[r.date];
    return { date: r.date, value: row ? num(row.value) : null, x: xAt(i) };
  });
  const panicSegs = splitSegments(panicPts, breakDate).map((seg) => {
    const coords = seg.map((p) => {
      const i = dateIndex.get(String(p.date));
      return { x: xAt(i), y: yAt(p.value), date: p.date, value: p.value };
    });
    return {
      coords,
      pointsAttr: coords.map((c) => c.x + ',' + c.y).join(' '),
      dashed: Boolean(breakDate && seg[seg.length - 1].date < breakDate),
    };
  });

  // 主力资金（880008 占成交 %）背景柱
  const flowRows = Array.isArray(flow) ? flow : [];
  const flowByDate = {};
  for (const r of flowRows) if (r && r.date) flowByDate[String(r.date)] = r;
  const flowAt = hist.map((r) => {
    const f = flowByDate[String(r.date)];
    return f ? num(f.zc_pct) : null;
  });
  const flowAbs = flowAt.filter((v) => v !== null).map(Math.abs).sort((a, b) => a - b);
  const flowP95 = flowAbs.length ? flowAbs[Math.min(flowAbs.length - 1, Math.floor(flowAbs.length * 0.95))] : null;
  const flowMax = flowP95 === null ? null : Math.min(5, Math.max(2, flowP95));
  const zeroY = yAt(50);
  const flowAmp = H_MAIN * 0.30;
  const fw = Math.max(5, Math.min(13, Math.round((plotW / Math.max(1, n - 1)) * 0.54)));
  const flowBars = flowAt.map((v, i) => {
    if (v === null || flowMax === null) return null;
    const h = Math.max(1, Math.min(flowAmp, (Math.abs(v) / flowMax) * flowAmp));
    const pos = v >= 0;
    return { idx: i, x: +(xAt(i) - fw / 2).toFixed(2), y: +(pos ? zeroY - h : zeroY).toFixed(2), w: fw, h: +h.toFixed(2), pos };
  });

  const barW = Math.max(2, Math.min(7.5, (plotW / Math.max(1, n)) * 0.44));
  const upBars = hist.map((r, i) => {
    const v = num(r.up_cnt);
    if (v === null) return null;
    const y = yUp(v);
    return { idx: i, x: +(xAt(i) - barW / 2).toFixed(2), y, w: +barW.toFixed(2), h: +Math.max(0.8, barTop + H_BAR - y).toFixed(2) };
  });

  const bi = breakDate ? hist.findIndex((r) => r.date === breakDate) : -1;
  const bx = bi >= 0 ? xAt(bi) : padL + plotW;
  const breakNearLeft = bx < padL + 104;

  function indexFromSvgX(svgX) {
    const ratio = (svgX - padL) / Math.max(1, plotW);
    return Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1))));
  }

  function dayDetailAt(i) {
    const idx = Math.max(0, Math.min(n - 1, i));
    const r = hist[idx];
    const s = num(r.score);
    const pv = panicMap[r.date] ? num(panicMap[r.date].value) : null;
    const f = flowByDate[String(r.date)];
    const fv = f ? num(f.zc_pct) : null;
    const fn = f ? num(f.net_yi) : null;
    const br = burstRate(r);
    const zone = heroZoneOf(s);
    return {
      idx,
      date: String(r.date),
      label: String(r.date).slice(0, 4) + '-' + md(r.date),
      x: xAt(idx),
      score: s,
      scoreY: s === null ? null : yAt(s),
      scoreText: fmt(s, 2),
      bandLabel: zone ? zone.label : '缺',
      bandKey: zone ? zone.key : 'mid',
      stage: r.stage || '缺',
      panic: pv,
      panicY: pv === null ? null : yAt(pv),
      panicText: pv === null ? '缺' : pv.toFixed(1),
      flowPct: fv,
      flowNetYi: fn,
      flowText: fv === null ? '缺'
        : ((fn === null ? '' : (fn >= 0 ? '+' : '') + fn.toFixed(2) + ' 亿 ') + '(' + (fv >= 0 ? '+' : '') + fv.toFixed(2) + '%)'),
      upText: num(r.up_cnt) === null ? '缺' : Math.round(num(r.up_cnt)) + ' 家',
      downText: num(r.down_cnt) === null ? '缺' : Math.round(num(r.down_cnt)) + ' 家',
      ztText: num(r.zt_total) === null ? '缺' : Math.round(num(r.zt_total)) + ' 家',
      burstText: br === null ? '缺' : fmtPct(br),
    };
  }

  return {
    width, height, padL, padR, padT, H_MAIN, H_GAP, H_BAR, H_AXIS, barTop, plotW, plotH, n,
    upMax, zeroY, flowAmp, flowMax, xAt, yAt, hotBand, iceBand,
    scorePts, scoreSegs, panicPts, panicSegs, flowBars, upBars,
    breakIndex: bi, breakX: bx, breakNearLeft,
    indexFromSvgX, dayDetailAt,
  };
}

function makeTipDom() {
  const tip = el('div', 'thm-tip');
  const tipHead = el('div', 'thm-tip-h');
  const tipDate = el('b', null, '—');
  const tipStage = el('span', null, '');
  tipHead.append(tipDate, tipStage);
  tip.append(tipHead);
  const tipVal = {};
  [
    ['score', '情绪指数', 'thm-tip-score'],
    ['panic', '恐慌广度', 'thm-tip-panic'],
    ['flow', '主力资金', ''],
    ['updown', '涨 / 跌家数', ''],
    ['zt', '涨停 / 炸板', ''],
  ].forEach((row) => {
    const line = el('div', 'thm-tip-r');
    line.append(el('i', row[2] || null, row[1]));
    const v = el('b', null, '缺');
    line.append(v);
    tip.append(line);
    tipVal[row[0]] = v;
  });
  tip.style.display = 'none';
  return { tip, tipDate, tipStage, tipVal };
}

/** 渲染近 60 日趋势 SVG 与悬浮十字交互。 */
export function drawChart(host, opt) {
  host.textContent = '';
  const { hist, pdates, breakDate, breakLabel, flow } = opt || {};
  if (!hist || !hist.length) return null;

  const uid = ++chartUidSeq;
  const areaGradId = 'thm-score-area-grad-' + uid;
  const hotGradId = 'thm-hot-band-grad-' + uid;
  const iceGradId = 'thm-ice-band-grad-' + uid;

  let curModel = null;
  let activeSvg = null;
  let lastIdx = -1;
  let crossV = null;
  let crossH = null;
  let snapScore = null;
  let snapPanic = null;
  let pillG = null;
  let pillRect = null;
  let pillText = null;
  const flowRects = [];

  const readout = el('div', 'thm-cap');
  const { tip, tipDate, tipStage, tipVal } = makeTipDom();

  function daySummaryLine(i) {
    const d = curModel.dayDetailAt(i);
    return d.label + ' · 情绪 ' + d.scoreText + '（' + d.bandLabel + '）'
      + ' · 恐慌 ' + d.panicText + ' · 上涨 ' + d.upText + ' · 涨停 ' + d.ztText + ' · stage ' + d.stage;
  }

  function showAt(i) {
    if (!curModel || !activeSvg) return;
    const d = curModel.dayDetailAt(i);
    const cx = d.x;
    crossV.setAttribute('x1', cx);
    crossV.setAttribute('x2', cx);
    crossV.style.display = '';

    if (d.scoreY !== null) {
      crossH.setAttribute('y1', d.scoreY);
      crossH.setAttribute('y2', d.scoreY);
      crossH.style.display = '';
      snapScore.setAttribute('cx', cx);
      snapScore.setAttribute('cy', d.scoreY);
      snapScore.style.display = '';
    } else {
      crossH.style.display = 'none';
      snapScore.style.display = 'none';
    }

    if (d.panicY !== null) {
      snapPanic.setAttribute('cx', cx);
      snapPanic.setAttribute('cy', d.panicY);
      snapPanic.style.display = '';
    } else {
      snapPanic.style.display = 'none';
    }

    pillG.style.display = '';
    const pw = d.label.length * 6.4 + 14;
    const px = Math.max(curModel.padL, Math.min(curModel.padL + curModel.plotW - pw, cx - pw / 2));
    pillRect.setAttribute('x', px);
    pillRect.setAttribute('width', pw);
    pillText.setAttribute('x', px + pw / 2);
    pillText.textContent = d.label;

    tipDate.textContent = d.label;
    tipStage.textContent = d.bandLabel + (d.stage !== '缺' ? ' · stage ' + d.stage : '');
    tipVal.score.textContent = d.scoreText;
    tipVal.panic.textContent = d.panicText;
    tipVal.flow.textContent = d.flowText;
    tipVal.flow.className = d.flowPct === null ? 'thm-miss' : (d.flowPct >= 0 ? 'thm-tip-in' : 'thm-tip-out');
    tipVal.updown.textContent = d.upText.replace(' 家', '') + ' / ' + d.downText;
    tipVal.zt.textContent = d.ztText + ' · ' + d.burstText;
    tip.style.display = '';

    const sRect = activeSvg.getBoundingClientRect();
    const hRect = host.getBoundingClientRect();
    const scaleX = sRect.width > 0 ? sRect.width / curModel.width : 1;
    const offX = sRect.left - hRect.left;
    const offY = sRect.top - hRect.top;
    const tipW = 214;
    const relX = offX + cx * scaleX;
    const plotRight = offX + (curModel.padL + curModel.plotW) * scaleX;
    let left = relX + 14;
    if (left + tipW > plotRight) left = Math.max(offX + 4, relX - tipW - 14);
    tip.style.left = Math.round(left) + 'px';
    tip.style.top = Math.round(offY + curModel.padT + 4) + 'px';

    for (let k = 0; k < flowRects.length; k += 1) {
      const rc = flowRects[k];
      if (rc) rc.style.fillOpacity = k === d.idx ? '0.52' : '';
    }
    readout.textContent = '悬停读数：' + daySummaryLine(d.idx);
    lastIdx = d.idx;
  }

  function hideTip() {
    if (!curModel) return;
    if (crossV) crossV.style.display = 'none';
    if (crossH) crossH.style.display = 'none';
    if (snapScore) snapScore.style.display = 'none';
    if (snapPanic) snapPanic.style.display = 'none';
    if (pillG) pillG.style.display = 'none';
    tip.style.display = 'none';
    for (let k = 0; k < flowRects.length; k += 1) if (flowRects[k]) flowRects[k].style.fillOpacity = '';
    readout.textContent = '悬停查看任意一日：' + daySummaryLine(curModel.n - 1);
    lastIdx = -1;
  }

  function onMove(ev) {
    if (!curModel || !activeSvg) return;
    const rect = activeSvg.getBoundingClientRect();
    const rectW = rect.width > 0 ? rect.width : curModel.width;
    const svgX = (ev.clientX - rect.left) * (curModel.width / Math.max(1, rectW));
    const idx = curModel.indexFromSvgX(svgX);
    if (idx === lastIdx) return;
    showAt(idx);
  }

  function mountSvg(width) {
    host.textContent = '';
    flowRects.length = 0;
    lastIdx = -1;
    curModel = buildChartModel({ hist, pdates, breakDate, flow, width });
    const m = curModel;

    const svg = svgEl('svg', {
      class: 'thm-chart',
      viewBox: '0 0 ' + m.width + ' ' + m.height,
      height: m.height,
    });

    // 渐变定义（100% 依赖 themes.css 变量）
    const defs = svgEl('defs', {});
    const areaGrad = svgEl('linearGradient', { id: areaGradId, x1: '0', y1: '0', x2: '0', y2: '1' });
    areaGrad.append(
      svgEl('stop', { offset: '0%', style: 'stop-color:var(--accent);stop-opacity:0.32' }),
      svgEl('stop', { offset: '75%', style: 'stop-color:var(--accent);stop-opacity:0.06' }),
      svgEl('stop', { offset: '100%', style: 'stop-color:var(--accent);stop-opacity:0.01' })
    );
    const hotGrad = svgEl('linearGradient', { id: hotGradId, x1: '0', y1: '0', x2: '0', y2: '1' });
    hotGrad.append(
      svgEl('stop', { offset: '0%', style: 'stop-color:var(--temp-very-hot);stop-opacity:0.16' }),
      svgEl('stop', { offset: '100%', style: 'stop-color:var(--temp-very-hot);stop-opacity:0.03' })
    );
    const iceGrad = svgEl('linearGradient', { id: iceGradId, x1: '0', y1: '0', x2: '0', y2: '1' });
    iceGrad.append(
      svgEl('stop', { offset: '0%', style: 'stop-color:var(--temp-cool);stop-opacity:0.03' }),
      svgEl('stop', { offset: '100%', style: 'stop-color:var(--temp-cool);stop-opacity:0.16' })
    );
    defs.append(areaGrad, hotGrad, iceGrad);
    svg.append(defs);

    // 过热 (>=70) / 冰点 (<25) 参考区间带
    svg.append(svgEl('rect', {
      class: 'thm-zone-hot', x: m.padL, y: m.hotBand.y, width: m.plotW, height: m.hotBand.height,
      fill: 'url(#' + hotGradId + ')', rx: 3,
    }));
    const hotLbl = svgEl('text', {
      x: m.padL + 6, y: m.hotBand.y + 12, 'font-size': 9.5, fill: 'var(--temp-very-hot)', opacity: 0.78,
    });
    hotLbl.textContent = m.hotBand.label;
    svg.append(hotLbl);

    svg.append(svgEl('rect', {
      class: 'thm-zone-ice', x: m.padL, y: m.iceBand.y, width: m.plotW, height: m.iceBand.height,
      fill: 'url(#' + iceGradId + ')', rx: 3,
    }));
    const iceLbl = svgEl('text', {
      x: m.padL + 6, y: m.iceBand.y + m.iceBand.height - 5, 'font-size': 9.5, fill: 'var(--temp-cool)', opacity: 0.82,
    });
    iceLbl.textContent = m.iceBand.label;
    svg.append(iceLbl);

    // 主图水平网格线 0/25/40/55/70/100
    [0, 25, 40, 55, 70, 100].forEach((v) => {
      svg.append(svgEl('line', {
        x1: m.padL, x2: m.padL + m.plotW, y1: m.yAt(v), y2: m.yAt(v),
        stroke: 'var(--line-soft)', 'stroke-width': v === 25 || v === 70 ? 0.9 : 0.6,
        'stroke-dasharray': v === 25 || v === 70 ? '3 3' : '',
      }));
      const t = svgEl('text', { x: m.padL - 6, y: m.yAt(v) + 3.5, 'text-anchor': 'end', 'font-size': 9.5, fill: 'var(--dim)' });
      t.textContent = String(v);
      svg.append(t);
    });

    const tR = svgEl('text', { x: m.padL + m.plotW + 6, y: m.barTop + 4, 'text-anchor': 'start', 'font-size': 9.5, fill: 'var(--dim)' });
    tR.textContent = m.upMax + ' 家';
    svg.append(tR);
    const tR2 = svgEl('text', { x: m.padL + m.plotW + 6, y: m.barTop + m.H_BAR + 2, 'text-anchor': 'start', 'font-size': 9.5, fill: 'var(--dim)' });
    tR2.textContent = '0';
    svg.append(tR2);
    svg.append(svgEl('line', {
      x1: m.padL, x2: m.padL + m.plotW, y1: m.barTop + m.H_BAR, y2: m.barTop + m.H_BAR,
      stroke: 'var(--line-soft)', 'stroke-width': 0.8,
    }));

    // 主力资金背景柱
    m.flowBars.forEach((b) => {
      if (!b) return;
      const rect = svgEl('rect', {
        x: b.x, y: b.y, width: b.w, height: b.h, rx: 1.5,
        class: 'thm-flow ' + (b.pos ? 'thm-flow-in' : 'thm-flow-out'),
      });
      svg.append(rect);
      flowRects[b.idx] = rect;
    });
    if (m.flowMax !== null) {
      [
        ['+' + m.flowMax.toFixed(1) + '%', m.zeroY - m.flowAmp],
        ['0', m.zeroY],
        ['-' + m.flowMax.toFixed(1) + '%', m.zeroY + m.flowAmp],
      ].forEach(([txt, yy]) => {
        const t = svgEl('text', { x: m.padL + m.plotW + 6, y: yy + 3.5, 'text-anchor': 'start', 'font-size': 9, fill: 'var(--dim)', opacity: 0.7 });
        t.textContent = txt;
        svg.append(t);
      });
    }

    // 副图上涨家数柱
    m.upBars.forEach((b) => {
      if (!b) return;
      svg.append(svgEl('rect', {
        x: b.x, y: b.y, width: b.w, height: b.h, rx: 1.2,
        fill: 'var(--accent)', 'fill-opacity': 0.25,
      }));
    });

    // 情绪指数：玻璃渐变面积填充 + 折线 + 端点
    for (const seg of m.scoreSegs) {
      if (seg.areaD) {
        svg.append(svgEl('path', { class: 'thm-score-area', d: seg.areaD, fill: 'url(#' + areaGradId + ')' }));
      }
      if (seg.coords.length >= 2) {
        svg.append(svgEl('polyline', {
          points: seg.pointsAttr, fill: 'none', stroke: 'var(--accent)',
          'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round',
        }));
      }
    }
    m.scorePts.forEach((p, i) => {
      if (p.value === null) return;
      const isLast = i === m.n - 1;
      svg.append(svgEl('circle', {
        cx: m.xAt(i), cy: m.yAt(p.value), r: isLast ? 3.8 : 1.7,
        fill: isLast ? 'var(--accent)' : 'var(--bg)', stroke: 'var(--accent)', 'stroke-width': isLast ? 1.5 : 1.1,
      }));
    });

    // 恐慌广度：断点分段（此前虚线 / 此后实线，不连线跨断点）
    for (const seg of m.panicSegs) {
      if (seg.coords.length < 2) continue;
      svg.append(svgEl('polyline', {
        points: seg.pointsAttr, fill: 'none', stroke: 'var(--warn)', 'stroke-width': 1.5,
        'stroke-dasharray': seg.dashed ? '4 2.5' : '', 'stroke-linejoin': 'round', 'stroke-linecap': 'round',
      }));
    }
    m.panicPts.forEach((p, i) => {
      if (p.value === null) return;
      const isBreak = p.date === breakDate;
      svg.append(svgEl('circle', {
        cx: m.xAt(i), cy: m.yAt(p.value), r: isBreak ? 3.5 : 1.7,
        fill: isBreak ? 'var(--warn)' : 'var(--bg)', stroke: 'var(--warn)', 'stroke-width': 1.1,
      }));
    });

    // 口径断点竖线与标注
    svg.append(svgEl('line', {
      x1: m.breakX, x2: m.breakX, y1: m.padT, y2: m.barTop + m.H_BAR,
      stroke: 'var(--danger)', 'stroke-width': 1, 'stroke-dasharray': '4 3', opacity: 0.85,
    }));
    const bt = svgEl('text', {
      x: m.breakNearLeft ? m.breakX + 6 : m.breakX - 6,
      y: m.padT + 12,
      'text-anchor': m.breakNearLeft ? 'start' : 'end',
      'font-size': 9.5, fill: 'var(--danger)',
    });
    bt.textContent = '口径切换 ' + md(breakDate);
    const btTip = svgEl('title', {});
    const lastPv = pdates[hist[m.n - 1].date] ? num(pdates[hist[m.n - 1].date].value) : null;
    btTip.textContent = '断点 ' + breakDate.slice(0, 4) + '-' + md(breakDate) + '（' + breakLabel + '）：今日恐慌 '
      + (lastPv === null ? '缺' : lastPv.toFixed(1)) + ' 为四项口径实心点，历史为三项虚线，两点不连线、不直接比较';
    bt.append(btTip);
    svg.append(bt);

    // X 轴日期刻度
    const xTicks = [0, Math.floor((m.n - 1) / 3), Math.floor(((m.n - 1) * 2) / 3), m.n - 1]
      .filter((v, idx, arr) => v >= 0 && v < m.n && arr.indexOf(v) === idx);
    xTicks.forEach((i, k) => {
      const t = svgEl('text', {
        x: m.xAt(i), y: m.height - 5,
        'text-anchor': k === 0 ? 'start' : (k === xTicks.length - 1 ? 'end' : 'middle'),
        'font-size': 9.5, fill: 'var(--dim)',
      });
      t.textContent = md(hist[i].date);
      svg.append(t);
    });

    // 十字光标（竖线 + 横线 + 高亮圆点 + X轴胶囊）
    crossV = svgEl('line', {
      class: 'thm-cross-v', x1: 0, x2: 0, y1: m.padT, y2: m.barTop + m.H_BAR,
      stroke: 'var(--fg)', 'stroke-width': 1, 'stroke-dasharray': '3 3', opacity: 0.42,
    });
    crossV.style.display = 'none';
    crossH = svgEl('line', {
      class: 'thm-cross-h', x1: m.padL, x2: m.padL + m.plotW, y1: 0, y2: 0,
      stroke: 'var(--accent)', 'stroke-width': 0.9, 'stroke-dasharray': '3 3', opacity: 0.36,
    });
    crossH.style.display = 'none';
    snapScore = svgEl('circle', {
      class: 'thm-snap-score', cx: 0, cy: 0, r: 5.5,
      fill: 'var(--accent)', 'fill-opacity': 0.24, stroke: 'var(--accent)', 'stroke-width': 2,
    });
    snapScore.style.display = 'none';
    snapPanic = svgEl('circle', {
      class: 'thm-snap-panic', cx: 0, cy: 0, r: 4.5,
      fill: 'var(--warn)', 'fill-opacity': 0.22, stroke: 'var(--warn)', 'stroke-width': 1.8,
    });
    snapPanic.style.display = 'none';
    pillG = svgEl('g', { class: 'thm-x-pill' });
    pillRect = svgEl('rect', { y: m.barTop + m.H_BAR + 4, height: 15, rx: 7, fill: 'var(--fg-strong)' });
    pillText = svgEl('text', { y: m.barTop + m.H_BAR + 14.5, 'font-size': 10, 'text-anchor': 'middle', fill: 'var(--bg)' });
    pillG.append(pillRect, pillText);
    pillG.style.display = 'none';

    svg.append(crossV, crossH, snapScore, snapPanic, pillG);
    svg.addEventListener('mousemove', onMove);
    svg.addEventListener('mouseleave', hideTip);
    activeSvg = svg;

    readout.textContent = '悬停查看任意一日：' + daySummaryLine(m.n - 1);
    host.append(svg, readout, tip);
  }

  mountSvg(host.clientWidth || 760);

  let ro = null;
  if (typeof ResizeObserver === 'function') {
    ro = new ResizeObserver(() => {
      const w = host.clientWidth || 0;
      if (w >= 320 && curModel && Math.abs(w - curModel.width) > 28) {
        mountSvg(w);
      }
    });
    ro.observe(host);
  }

  return function cleanupChart() {
    if (activeSvg) {
      activeSvg.removeEventListener('mousemove', onMove);
      activeSvg.removeEventListener('mouseleave', hideTip);
    }
    if (ro) ro.disconnect();
  };
}
