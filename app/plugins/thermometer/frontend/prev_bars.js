// 情绪温度计 · 前一日淡色对比条 DOM 构建器（零裸色值，import 期零 DOM 副作用）

import { num, heroZoneOf, fmt, el } from './helpers.js';

const clampPct = (v) => Math.max(0, Math.min(100, v)).toFixed(1) + '%';

export const prevToneMix = (colorVar) => `color-mix(in srgb, var(${colorVar || '--accent'}) 26%, var(--dim))`;

function makeBar(trackCls, fillCls, pct, bg, tip) {
  const track = el('div', trackCls);
  const fill = el('div', fillCls);
  fill.style.width = pct === null ? '0%' : clampPct(pct);
  fill.style.background = bg;
  if (tip) track.title = tip;
  track.append(fill);
  return track;
}

export function buildHeroCompareBar(score, prevCmp) {
  const s = num(score); const prevScore = prevCmp ? num(prevCmp.score) : null;
  if (s === null && prevScore === null) return null;
  const wrap = el('div', 'thm-hero-cmp');
  const head = el('div', 'thm-hero-cmp-head');
  const legend = el('div', 'thm-hero-cmp-legend');
  const todayZone = heroZoneOf(s);
  const todayBg = todayZone ? `var(${todayZone.colorVar})` : 'var(--accent)';
  const prevBg = prevToneMix(prevCmp && prevCmp.scoreZone && prevCmp.scoreZone.colorVar);
  const addLeg = (cls, swCls, bg, text) => {
    const leg = el('span', cls); const sw = el('i', swCls); sw.style.background = bg;
    leg.append(sw, document.createTextNode(text)); legend.append(leg);
  };
  addLeg('thm-cmp-leg', 'thm-cmp-sw is-today', todayBg, '今日 ' + fmt(s, 2));
  if (prevScore !== null) addLeg('thm-cmp-leg is-prev', 'thm-cmp-sw is-prev', prevBg, '前日 ' + fmt(prevScore, 2));
  head.append(el('span', 'thm-hero-cmp-title', '今日 vs 前日'), legend);
  const bars = el('div', 'thm-track-stack');
  bars.append(makeBar('thm-cmp-track', 'thm-cmp-fill is-today', s, todayZone ? todayBg : 'transparent', `今日情绪温度 ${fmt(s, 2)} / 100`));
  if (prevScore !== null) bars.append(makeBar('thm-cmp-track is-prev', 'thm-cmp-fill is-prev', prevScore, prevBg, `前日情绪温度 ${fmt(prevScore, 2)} / 100`));
  wrap.append(head, bars);
  return wrap;
}

export function buildPrevMiniTrack(pct, colorVar, tip) {
  const p = num(pct);
  return p === null ? null : makeBar('thm-mini-track is-prev', 'thm-mini-fill is-prev', p, prevToneMix(colorVar), tip);
}

export function buildPrevBreadthSplit(prevBreadth) {
  if (!prevBreadth) return null;
  const split = el('div', 'thm-breadth-split is-prev');
  const upBar = el('div', 'thm-breadth-up is-prev'); const dnBar = el('div', 'thm-breadth-down is-prev');
  upBar.style.width = prevBreadth.upPct.toFixed(1) + '%';
  dnBar.style.width = prevBreadth.downPct.toFixed(1) + '%';
  split.title = `前日上涨 ${prevBreadth.up} / 下跌 ${prevBreadth.down}（上涨占比 ${prevBreadth.upPct.toFixed(1)}%）`;
  split.append(upBar, dnBar);
  return split;
}

export function buildPrevRulerTrack(it) {
  const pct = it && (it.prevBarPct ?? it.prevHeatPct);
  if (!it || pct == null) return null;
  const showInv = it.invertBar !== undefined ? Boolean(it.invertBar) : Boolean(it.isLowHot);
  const tip = `前日 ${it.prevRawText || '缺'}${it.prevPctText ? ' · 分位 ' + it.prevPctText : ''}${showInv && it.prevHeatPct != null ? `（反向热度 ${it.prevHeatPct.toFixed(1)}%）` : ''}`;
  return makeBar('thm-ruler-prev-track', 'thm-ruler-prev-fill', pct, prevToneMix(it.prevBarColorVar || it.prevColorVar || it.colorVar), tip);
}
