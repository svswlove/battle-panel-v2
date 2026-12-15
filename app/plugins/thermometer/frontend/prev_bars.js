// 情绪温度计 · 前一日淡色对比条 DOM 构建器（零裸色值，import 期零 DOM 副作用）

import { num, heroZoneOf, fmt, el } from './helpers.js';

export function prevToneMix(colorVar) {
  return 'color-mix(in srgb, var(' + (colorVar || '--accent') + ') 26%, var(--dim))';
}

/** Hero 主卡「今日 vs 前日」双条对比条（前日缺值时不渲染前日条）。 */
export function buildHeroCompareBar(score, prevCmp) {
  const s = num(score);
  const prevScore = prevCmp ? num(prevCmp.score) : null;
  if (s === null && prevScore === null) return null;

  const wrap = el('div', 'thm-hero-cmp');
  const head = el('div', 'thm-hero-cmp-head');
  head.append(el('span', 'thm-hero-cmp-title', '今日 vs 前日'));

  const legend = el('div', 'thm-hero-cmp-legend');
  const legToday = el('span', 'thm-cmp-leg');
  const swToday = el('i', 'thm-cmp-sw is-today');
  const todayZone = heroZoneOf(s);
  swToday.style.background = todayZone ? 'var(' + todayZone.colorVar + ')' : 'var(--accent)';
  legToday.append(swToday, document.createTextNode('今日 ' + fmt(s, 2)));
  legend.append(legToday);

  if (prevScore !== null) {
    const legPrev = el('span', 'thm-cmp-leg is-prev');
    const swPrev = el('i', 'thm-cmp-sw is-prev');
    swPrev.style.background = prevToneMix(prevCmp.scoreZone && prevCmp.scoreZone.colorVar);
    legPrev.append(swPrev, document.createTextNode('前日 ' + fmt(prevScore, 2)));
    legend.append(legPrev);
  }
  head.append(legend);
  wrap.append(head);

  const bars = el('div', 'thm-track-stack');
  const todayTrack = el('div', 'thm-cmp-track');
  const todayFill = el('div', 'thm-cmp-fill is-today');
  todayFill.style.width = s === null ? '0%' : Math.max(0, Math.min(100, s)).toFixed(1) + '%';
  todayFill.style.background = todayZone ? 'var(' + todayZone.colorVar + ')' : 'transparent';
  todayTrack.title = '今日情绪温度 ' + fmt(s, 2) + ' / 100';
  todayTrack.append(todayFill);
  bars.append(todayTrack);

  if (prevScore !== null) {
    const prevTrack = el('div', 'thm-cmp-track is-prev');
    const prevFill = el('div', 'thm-cmp-fill is-prev');
    prevFill.style.width = Math.max(0, Math.min(100, prevScore)).toFixed(1) + '%';
    prevFill.style.background = prevToneMix(prevCmp.scoreZone && prevCmp.scoreZone.colorVar);
    prevTrack.title = '前日情绪温度 ' + fmt(prevScore, 2) + ' / 100';
    prevTrack.append(prevFill);
    bars.append(prevTrack);
  }

  wrap.append(bars);
  return wrap;
}

/** KPI 卡前日淡色单条（恐慌广度 / 两市成交额共用；缺值返 null）。 */
export function buildPrevMiniTrack(pct, colorVar, tip) {
  const p = num(pct);
  if (p === null) return null;
  const track = el('div', 'thm-mini-track is-prev');
  const fill = el('div', 'thm-mini-fill is-prev');
  fill.style.width = Math.max(0, Math.min(100, p)).toFixed(1) + '%';
  fill.style.background = prevToneMix(colorVar);
  if (tip) track.title = tip;
  track.append(fill);
  return track;
}

/** KPI 卡前日淡色涨跌占比条（上涨/下跌家数；缺值返 null）。 */
export function buildPrevBreadthSplit(prevBreadth) {
  if (!prevBreadth) return null;
  const split = el('div', 'thm-breadth-split is-prev');
  const upBar = el('div', 'thm-breadth-up is-prev');
  upBar.style.width = prevBreadth.upPct.toFixed(1) + '%';
  const dnBar = el('div', 'thm-breadth-down is-prev');
  dnBar.style.width = prevBreadth.downPct.toFixed(1) + '%';
  split.title = '前日上涨 ' + prevBreadth.up + ' / 下跌 ' + prevBreadth.down
    + '（上涨占比 ' + prevBreadth.upPct.toFixed(1) + '%）';
  split.append(upBar, dnBar);
  return split;
}

/** 维度标尺项前日淡色对比条（缺值返 null）。 */
export function buildPrevRulerTrack(it) {
  const pct = (it && it.prevBarPct !== undefined && it.prevBarPct !== null)
    ? it.prevBarPct : (it ? it.prevHeatPct : null);
  if (!it || pct === null || pct === undefined) return null;
  const track = el('div', 'thm-ruler-prev-track');
  const fill = el('div', 'thm-ruler-prev-fill');
  fill.style.width = Math.max(0, Math.min(100, pct)).toFixed(1) + '%';
  fill.style.background = prevToneMix(it.prevBarColorVar || it.prevColorVar || it.colorVar);
  const showInv = it.invertBar !== undefined ? Boolean(it.invertBar) : Boolean(it.isLowHot);
  track.title = '前日 ' + (it.prevRawText || '缺')
    + (it.prevPctText ? ' · 分位 ' + it.prevPctText : '')
    + (showInv && it.prevHeatPct !== null && it.prevHeatPct !== undefined
      ? '（反向热度 ' + it.prevHeatPct.toFixed(1) + '%）' : '');
  track.append(fill);
  return track;
}
