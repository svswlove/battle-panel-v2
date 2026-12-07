// 情绪温度计 · 趋势三线与成交主副图 SVG（从 frontend.js 拆出）

import { num, splitSegments, fmt, md, el, svgEl } from './helpers.js';

// 图：情绪线（实线）+ 恐慌线（断点为界：历史虚线 / 今日实心点）+ 上涨家数柱（右轴）
export function drawChart(host, opt) {
  host.textContent = '';
  const { hist, pdates, breakDate, breakLabel, flow } = opt;
  if (!hist || !hist.length) return null;

  const width = Math.max(360, host.clientWidth || 640);
  // 上下两层共用 X 轴：主图（情绪/恐慌，同量纲 0–100）+ 副图（上涨家数柱，右轴）
  // 原来三条不同量纲的序列挤在 50px 高的画布上，图被压成一条带子
  const padL = 30;
  const padR = 46;
  const padT = 8;
  // 主图 140 + 间隔 10 + 柱 40 + 轴 20 + 顶 8 = 218（加背景柱后总高不变，左卡仍与右列齐平）
  const H_MAIN = 140;
  const H_GAP = 10;
  const H_BAR = 40;
  const H_AXIS = 20;
  const barTop = padT + H_MAIN + H_GAP;
  const height = barTop + H_BAR + H_AXIS;
  const plotW = width - padL - padR;
  const plotH = H_MAIN;
  const n = hist.length;
  const xAt = (i) => padL + (n <= 1 ? plotW / 2 : (plotW * i) / (n - 1));
  const yAt = (v) => padT + plotH * (1 - Math.max(0, Math.min(100, v)) / 100);
  const upMax = Math.max(1, Math.max.apply(null, hist.map((r) => num(r.up_cnt) || 0)));
  const yUp = (v) => barTop + H_BAR * (1 - Math.max(0, Math.min(upMax, v)) / upMax);

  const svg = svgEl('svg', { class: 'thm-chart', viewBox: '0 0 ' + width + ' ' + height, height: height, preserveAspectRatio: 'none' });

  // 网格 0/25/40/55/70/100（只刷主图区）
  [0, 25, 40, 55, 70, 100].forEach((v) => {
    svg.append(svgEl('line', {
      x1: padL, x2: padL + plotW, y1: yAt(v), y2: yAt(v),
      stroke: 'var(--line-soft)', 'stroke-width': v === 50 ? 1 : 0.6,
    }));
    const t = svgEl('text', { x: padL - 6, y: yAt(v) + 3.5, 'text-anchor': 'end', 'font-size': 10, fill: 'var(--dim)' });
    t.textContent = String(v);
    svg.append(t);
  });
  const tR = svgEl('text', { x: padL + plotW + 6, y: barTop + 4, 'text-anchor': 'start', 'font-size': 10, fill: 'var(--dim)' });
  tR.textContent = upMax + ' 家';
  svg.append(tR);
  const tR2 = svgEl('text', { x: padL + plotW + 6, y: barTop + H_BAR + 2, 'text-anchor': 'start', 'font-size': 10, fill: 'var(--dim)' });
  tR2.textContent = '0';
  svg.append(tR2);
  // 副图基线
  svg.append(svgEl('line', {
    x1: padL, x2: padL + plotW, y1: barTop + H_BAR, y2: barTop + H_BAR,
    stroke: 'var(--line-soft)', 'stroke-width': 0.8,
  }));

  // ---- 主力资金背景（880008 占成交 %）：零轴锁在主图中线（左轴 50 位置），
  //      正 = 净流入（红）向上、负 = 净流出（绿）向下；振幅上限按 60 日 P95 封顶 ±5%，
  //      不拿窗口原始极值：单日尖峰会把其余五十多天压成细丝。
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
  const flowAmp = H_MAIN * 0.32;
  const flowRects = [];
  if (flowMax !== null) {
    // 不单独画零轴线：柱从零位向上/向下生长，方向已说明正负；
    // 再加一条横线会与 55 档网格线混在一起（两者只差几像素）。
    const fw = Math.max(5, Math.min(14, Math.round((plotW / Math.max(1, n - 1)) * 0.56)));
    flowAt.forEach((v, i) => {
      if (v === null) return;
      const h = Math.max(0.8, Math.min(flowAmp, (Math.abs(v) / flowMax) * flowAmp));
      const pos = v >= 0;
      const rect = svgEl('rect', {
        x: xAt(i) - fw / 2, y: pos ? zeroY - h : zeroY, width: fw, height: h, rx: 1.5,
        class: 'thm-flow ' + (pos ? 'thm-flow-in' : 'thm-flow-out'),
      });
      svg.append(rect);
      flowRects[i] = rect;
    });
    // 右侧只给三个弱提示字（±上限与零轴），不画完整右轴
    [
      ['+' + flowMax.toFixed(1) + '%', zeroY - flowAmp],
      ['0', zeroY],
      ['-' + flowMax.toFixed(1) + '%', zeroY + flowAmp],
    ].forEach(([txt, yy]) => {
      const t = svgEl('text', {
        x: padL + plotW + 6, y: yy + 3.5, 'text-anchor': 'start', 'font-size': 9.5,
        fill: 'var(--dim)', opacity: 0.65,
      });
      t.textContent = txt;
      svg.append(t);
    });
  }

  // 上涨家数柱（右轴刻度在外侧）
  const barW = Math.max(1.6, Math.min(7, plotW / Math.max(1, n) * 0.42));
  hist.forEach((r, i) => {
    const v = num(r.up_cnt);
    if (v === null) return;
    const y = yUp(v);
    svg.append(svgEl('rect', {
      x: xAt(i) - barW / 2, y: y, width: barW, height: Math.max(0.6, barTop + H_BAR - y),
      fill: 'var(--dim)', 'fill-opacity': 0.28,
    }));
  });

  // 情绪线
  const scorePts = hist.map((r, i) => ({ date: r.date, value: num(r.score), x: xAt(i) }));
  const scoreSegs = splitSegments(scorePts, null);
  for (const seg of scoreSegs) {
    if (seg.length === 1) continue;
    const poly = svgEl('polyline', {
      points: seg.map((p) => {
        const i = scorePts.findIndex((q) => q.date === p.date);
        return xAt(i) + ',' + yAt(p.value);
      }).join(' '),
      fill: 'none', stroke: 'var(--accent)', 'stroke-width': 1.6, 'stroke-linejoin': 'round',
    });
    svg.append(poly);
  }
  scorePts.forEach((p, i) => {
    if (p.value === null) return;
    svg.append(svgEl('circle', {
      cx: xAt(i), cy: yAt(p.value), r: i === n - 1 ? 3.2 : 1.5,
      fill: i === n - 1 ? 'var(--accent)' : 'var(--bg)', stroke: 'var(--accent)', 'stroke-width': 1,
    }));
  });

  // 恐慌线：按断点切段（历史段虚线，断点日之后实线）；缺失日断开，不跨断点连线
  const panicPts = hist.map((r, i) => {
    const row = pdates[r.date];
    return { date: r.date, value: row ? num(row.value) : null, x: xAt(i) };
  });
  const panicSegs = splitSegments(panicPts, breakDate);
  for (const seg of panicSegs) {
    if (seg.length < 2) continue;
    const dashed = seg[seg.length - 1].date < breakDate;
    svg.append(svgEl('polyline', {
      points: seg.map((p) => {
        const i = panicPts.findIndex((q) => q.date === p.date);
        return xAt(i) + ',' + yAt(p.value);
      }).join(' '),
      fill: 'none', stroke: 'var(--warn)', 'stroke-width': 1.4,
      'stroke-dasharray': dashed ? '3 2.5' : '',
      'stroke-linejoin': 'round',
    }));
  }
  panicPts.forEach((p, i) => {
    if (p.value === null) return;
    const isBreak = p.date === breakDate;
    svg.append(svgEl('circle', {
      cx: xAt(i), cy: yAt(p.value), r: isBreak ? 3.4 : 1.6,
      fill: isBreak ? 'var(--warn)' : 'var(--bg)', stroke: 'var(--warn)', 'stroke-width': 1,
    }));
  });

  // 断点竖线 + 文字标注
  const bi = hist.findIndex((r) => r.date === breakDate);
  const bx = bi >= 0 ? xAt(bi) : padL + plotW;
  svg.append(svgEl('line', {
    x1: bx, x2: bx, y1: padT, y2: barTop + H_BAR,
    stroke: 'var(--danger)', 'stroke-width': 1, 'stroke-dasharray': '4 3',
  }));
  const bt = svgEl('text', {
    x: bx - 5, y: padT + 10, 'text-anchor': 'end', 'font-size': 10, fill: 'var(--danger)',
  });
  bt.textContent = '口径切换 ' + md(breakDate);
  // 断点长注不铺在页面上，挂成悬停提示
  const btTip = svgEl('title', {});
  const lastPv = pdates[hist[n - 1].date] ? num(pdates[hist[n - 1].date].value) : null;
  btTip.textContent = '断点 ' + breakDate.slice(0, 4) + '-' + md(breakDate) + '（' + breakLabel + '）：今日恐慌 '
    + (lastPv === null ? '缺' : lastPv.toFixed(1))
    + ' 为四项口径实心点，历史为三项虚线，两点不连线、不直接比较';
  bt.append(btTip);
  svg.append(bt);

  // x 轴
  [0, Math.floor((n - 1) / 2), n - 1].forEach((i, k) => {
    if (i < 0 || !hist[i]) return;
    const t = svgEl('text', {
      x: xAt(i), y: height - 6, 'text-anchor': k === 0 ? 'start' : (k === 2 ? 'end' : 'middle'),
      'font-size': 10, fill: 'var(--dim)',
    });
    t.textContent = md(hist[i].date);
    svg.append(t);
  });

  host.append(svg);

  // 悬停：竖线 + X 轴日期胶囊 + 跟随浮层（原来只有图下方一行字，视线根本看不到）
  const readout = el('div', 'thm-cap');
  const dayText = (i) => {
    const r = hist[i];
    const pv = pdates[r.date] ? num(pdates[r.date].value) : null;
    return r.date.slice(0, 4) + '-' + md(r.date) + ' · 情绪 ' + fmt(r.score, 2) +
      ' · 恐慌 ' + (pv === null ? '缺' : pv.toFixed(1)) +
      ' · 上涨 ' + (num(r.up_cnt) === null ? '缺' : Math.round(num(r.up_cnt))) + ' 家' +
      ' · 涨停 ' + (num(r.zt_total) === null ? '缺' : Math.round(num(r.zt_total))) +
      ' · stage ' + (r.stage || '缺');
  };
  readout.textContent = '悬停查看任意一日：' + dayText(n - 1);
  host.append(readout);

  // 竖线：纵贯主图与副图，停在 X 轴顶边
  const cross = svgEl('line', {
    x1: 0, x2: 0, y1: padT, y2: barTop + H_BAR,
    stroke: 'var(--fg)', 'stroke-width': 1, 'stroke-dasharray': '3 3', opacity: 0.32,
  });
  cross.style.display = 'none';
  svg.append(cross);

  // X 轴日期胶囊
  const pillG = svgEl('g', {});
  const pillRect = svgEl('rect', { y: barTop + H_BAR + 4, height: 15, rx: 7, fill: 'var(--fg-strong)' });
  const pillText = svgEl('text', { y: barTop + H_BAR + 14.5, 'font-size': 10.5, 'text-anchor': 'middle', fill: 'var(--bg)' });
  pillG.append(pillRect, pillText);
  pillG.style.display = 'none';
  svg.append(pillG);

  // 浮层卡：结构预建，移动时只改文字
  const tip = el('div', 'thm-tip');
  const tipHead = el('div', 'thm-tip-h');
  const tipDate = el('b', null, '—');
  const tipStage = el('span', null, '');
  tipHead.append(tipDate, tipStage);
  tip.append(tipHead);
  const tipVal = {};
  [['score', '情绪指数', 'thm-tip-score'], ['panic', '恐慌广度', 'thm-tip-panic'],
    ['flow', '主力资金', ''], ['up', '上涨家数', ''], ['zt', '涨停', '']].forEach((row) => {
    const line = el('div', 'thm-tip-r');
    line.append(el('i', row[2] || null, row[1]));
    const v = el('b', null, '缺');
    line.append(v);
    tip.append(line);
    tipVal[row[0]] = v;
  });
  tip.style.display = 'none';
  host.append(tip);

  let lastIdx = -1;
  function showAt(i) {
    const r = hist[i];
    const cx = xAt(i);
    cross.setAttribute('x1', cx);
    cross.setAttribute('x2', cx);
    cross.style.display = '';
    pillG.style.display = '';
    const label = r.date.slice(0, 4) + '-' + md(r.date);
    const pw = label.length * 6.6 + 14;
    const px = Math.max(padL, Math.min(padL + plotW - pw, cx - pw / 2));
    pillRect.setAttribute('x', px);
    pillRect.setAttribute('width', pw);
    pillText.setAttribute('x', px + pw / 2);
    pillText.textContent = label;

    tipDate.textContent = label;
    tipStage.textContent = r.stage ? 'stage ' + r.stage : '';
    const pv = pdates[r.date] ? num(pdates[r.date].value) : null;
    tipVal.score.textContent = fmt(r.score, 2);
    tipVal.panic.textContent = pv === null ? '缺' : pv.toFixed(1);
    const f = flowByDate[String(r.date)];
    const fv = f ? num(f.zc_pct) : null;
    const fn = f ? num(f.net_yi) : null;
    if (fv === null) {
      tipVal.flow.textContent = '缺';
      tipVal.flow.className = 'thm-miss';
    } else {
      tipVal.flow.textContent = (fn === null ? '' : (fn >= 0 ? '+' : '') + fn.toFixed(2) + ' 亿') +
        ' (' + (fv >= 0 ? '+' : '') + fv.toFixed(2) + '%)';
      tipVal.flow.className = fv >= 0 ? 'thm-tip-in' : 'thm-tip-out';
    }
    tipVal.up.textContent = num(r.up_cnt) === null ? '缺' : Math.round(num(r.up_cnt)) + ' 家';
    tipVal.zt.textContent = num(r.zt_total) === null ? '缺' : Math.round(num(r.zt_total)) + ' 家';
    tip.style.display = '';
    // tip 相对 host 定位；svg 在 host 内有 padding，用 rect 差值算偏移（SVG 没有可靠 offsetLeft）
    const sRect = svg.getBoundingClientRect();
    const hRect = host.getBoundingClientRect();
    const offX = sRect.left - hRect.left;
    const offY = sRect.top - hRect.top;
    const W = 196;
    const plotRight = offX + padL + plotW;
    let left = offX + cx + 16;
    if (left + W > plotRight) left = Math.max(offX + 2, offX + cx - W - 16);
    tip.style.left = Math.round(left) + 'px';
    tip.style.top = Math.round(offY + padT) + 'px';

    // 当日柱体提亮（其余保持主题默认透明度）
    for (let k = 0; k < flowRects.length; k += 1) {
      const rc = flowRects[k];
      if (rc) rc.style.fillOpacity = k === i ? '0.5' : '';
    }
    readout.textContent = '悬停查看任意一日：' + dayText(i);
    lastIdx = i;
  }

  function hideTip() {
    cross.style.display = 'none';
    pillG.style.display = 'none';
    tip.style.display = 'none';
    for (let k = 0; k < flowRects.length; k += 1) if (flowRects[k]) flowRects[k].style.fillOpacity = '';
    readout.textContent = '悬停查看任意一日：' + dayText(n - 1);
    lastIdx = -1;
  }

  function onMove(ev) {
    const rect = svg.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const ratio = (x - padL) / Math.max(1, plotW);
    const i = Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1))));
    if (i === lastIdx) return;
    showAt(i);
  }
  function onLeave() { hideTip(); }
  svg.addEventListener('mousemove', onMove);
  svg.addEventListener('mouseleave', onLeave);
  return function () {
    svg.removeEventListener('mousemove', onMove);
    svg.removeEventListener('mouseleave', onLeave);
  };
}
