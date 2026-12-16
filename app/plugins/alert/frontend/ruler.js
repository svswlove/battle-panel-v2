// 预警卡片 · 横向价格防线标尺（Price Ruler）模型与渲染（纯函数可单测，import 期零 DOM 副作用）。

import { el, finiteNum, fmtSignedPct } from './utils.js';

const PCT_ONLY_KINDS = new Set(['CHANGE_PCT', 'INDEX_PCT_BELOW']);
const PULLBACK_KINDS = new Set(['PULLBACK_MA', 'PULLBACK_KEYK', 'PRICE_TOUCH_HOLD', 'LINE_TOUCH_HOLD']);
const REV_T_KIND = 'REVERSE_T_DEVIATION';
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

export const isPlanTriggered = (p) => Boolean(p && (p.state === 'HIT' || p.state === 'PUSHED' || p.state === 'WOKEN' || p.broken));
export const isPlanMuted = (p) => Boolean(p && (p.enabled === false || p.state === 'CLOSED'));
export const isPlanMonitoring = (p) => Boolean(p && p.enabled !== false && (p.state === 'PENDING' || p.state === 'MONITORING') && !p.broken);

export function classifyPlanRole(p) {
  const kind = String((p && p.kind) || ''), op = String((p && p.op) || ''), tag = String((p && p.level_tag) || '').trim();
  if (kind === 'PRICE_ABOVE' || kind === 'MA_ABOVE') return { role: 'target', roleLabel: tag && tag !== '价位' ? '目标·' + tag : '目标线' };
  if (kind === REV_T_KIND) return { role: 'target', roleLabel: '反T偏离' };
  if (PCT_ONLY_KINDS.has(kind)) { const up = op === '>' || op === '>='; return { role: up ? 'target' : 'stop', roleLabel: tag || (up ? '涨幅触发' : '跌幅防线') }; }
  if (PULLBACK_KINDS.has(kind)) return { role: 'pullback', roleLabel: tag && tag !== '回踩价' ? '回踩·' + tag : '回踩线' };
  return { role: 'stop', roleLabel: tag && tag !== '价位' ? '防线·' + tag : '止损/触发' };
}

export function distToLevelOffsetPct(distPct) {
  const d = finiteNum(distPct);
  if (d === null) return null;
  const denom = 1 + d / 100;
  return denom <= 0.05 ? (d >= 0 ? -45 : 45) : clamp((1 / denom - 1) * 100, -45, 45);
}

function pctTriggerTarget(p) {
  const raw = finiteNum(p && p.value), op = String((p && p.op) || '');
  return raw === null ? null : ((op === '<' || op === '<=') ? (raw > 0 ? -raw : raw) : Math.abs(raw));
}

function urgencyClass(p, role) {
  if (isPlanMuted(p)) return 'is-muted';
  if (isPlanTriggered(p)) return 'is-triggered';
  if (p && p.hot) return 'is-hot';
  return (p && typeof p.prox === 'number' && p.prox > 0) ? 'is-near' : (role === 'target' ? 'is-target' : 'is-safe');
}

function makeMarker(p, distPct, offsetPct, distText, extra) {
  const { role, roleLabel } = classifyPlanRole(p);
  return {
    dpId: p.dp_id || '', role, roleLabel, badge: p.badge || roleLabel, distPct, offsetPct,
    urgency: urgencyClass(p, role), hot: Boolean(p.hot), near: typeof p.prox === 'number' && p.prox > 0,
    triggered: isPlanTriggered(p), muted: isPlanMuted(p), lit: Boolean(p.lit), held: Boolean(p.held),
    distText, triggerDesc: p.trigger_desc || '', theme: p.theme || '', window: p.window || '', ...extra,
  };
}

function finishModel(mode, rawMarkers, minScale, maxScale, centerLabel, curVal, withZones) {
  const total = maxScale - minScale || 1;
  const toPos = (val) => clamp(((val - minScale) / total) * 100, 5, 95);
  const markers = rawMarkers.map((m) => ({ ...m, trackPct: toPos(m.offsetPct) })).sort((a, b) => a.offsetPct - b.offsetPct);
  const stops = withZones ? markers.filter((m) => !m.muted && m.role !== 'target' && m.offsetPct <= 0) : [];
  const targets = withZones ? markers.filter((m) => !m.muted && m.role === 'target' && m.offsetPct >= 0) : [];
  return {
    mode, minLabel: fmtSignedPct(minScale, 1), maxLabel: fmtSignedPct(maxScale, 1), centerLabel,
    currentPosPct: toPos(curVal),
    stopZoneEndPct: stops.length ? stops[stops.length - 1].trackPct : null,
    targetZoneEndPct: targets.length ? targets[0].trackPct : null,
    markers, hasTriggered: markers.some((m) => m.triggered), hasHot: markers.some((m) => m.hot),
  };
}

export function computePriceRulerModel(group) {
  const g = group || {}, plans = Array.isArray(g.plans) ? g.plans : [];
  const priceWithDist = plans.filter((p) => p && !PCT_ONLY_KINDS.has(p.kind) && p.kind !== REV_T_KIND && finiteNum(p.dist_pct) !== null);
  if (priceWithDist.length) {
    const rawMarkers = priceWithDist.map((p) => { const d = finiteNum(p.dist_pct); return makeMarker(p, d, distToLevelOffsetPct(d), fmtSignedPct(d, 1)); });
    const offsets = rawMarkers.map((m) => m.offsetPct).concat([0]);
    const rawMin = Math.min(...offsets), rawMax = Math.max(...offsets), pad = Math.max(1.8, Math.max(4, rawMax - rawMin) * 0.24);
    return finishModel('price', rawMarkers, Math.min(rawMin - pad, -2.5), Math.max(rawMax + pad, 2.5), '现价 0%', 0, true);
  }
  const pctWithVal = plans.filter((p) => p && (PCT_ONLY_KINDS.has(p.kind) || p.kind === REV_T_KIND) && finiteNum(p.dist_pct) !== null);
  if (pctWithVal.length) {
    const curVal = finiteNum(pctWithVal[0].dist_pct), isRev = pctWithVal[0].kind === REV_T_KIND;
    const rawMarkers = pctWithVal.map((p) => {
      const trig = isRev ? (finiteNum(p.value) ?? 5) : pctTriggerTarget(p);
      return makeMarker(p, curVal, trig ?? curVal, trig !== null ? '触发 ' + fmtSignedPct(trig, 1) : fmtSignedPct(curVal, 1),
        { gapText: trig !== null ? fmtSignedPct(curVal - trig, 1) : '—' });
    });
    const pts = [0, curVal, ...rawMarkers.map((m) => m.offsetPct)];
    const rawMin = isRev ? 0 : Math.min(...pts), rawMax = Math.max(...pts), pad = Math.max(1.2, Math.max(4, rawMax - rawMin) * 0.2);
    return finishModel('pct', rawMarkers, isRev ? 0 : rawMin - pad, rawMax + pad, (isRev ? '偏离 ' : '现涨跌 ') + fmtSignedPct(curVal, 1), curVal, false);
  }
  const anyQuote = plans.some((p) => p && p.quote_covered);
  return {
    mode: 'empty', markers: [], currentPosPct: 50, hasTriggered: plans.some(isPlanTriggered), hasHot: false,
    emptyReason: g.frozen ? '整卡已静默 · 恢复后激活防线标尺'
      : (anyQuote ? '待行情或防线估值同步后生成标尺' : '暂无行情覆盖 · 接入报价后展示防线距离'),
  };
}

export function renderPriceRulerEl(group, onSelectDp) {
  const model = computePriceRulerModel(group);
  const wrap = el('div', 'al-ruler' + (model.hasTriggered ? ' is-triggered' : (model.hasHot ? ' is-hot' : '')));
  const hd = el('div', 'al-ruler-hd'), pills = el('div', 'al-ruler-pills');
  hd.append(el('span', 'al-ruler-title', model.mode === 'pct' ? '幅度防线标尺' : '价格防线标尺'), pills);
  if (model.mode === 'empty') {
    pills.append(el('span', 'al-ruler-pill is-muted', model.emptyReason));
    const emptyBar = el('div', 'al-ruler-track is-empty');
    emptyBar.append(el('div', 'al-ruler-empty-bar'));
    wrap.append(hd, emptyBar);
    return wrap;
  }
  model.markers.slice(0, 3).forEach((m) => {
    const chip = el('span', 'al-ruler-pill ' + m.urgency, null, { title: (m.triggerDesc || m.theme || m.badge) + (m.window ? ' · ' + m.window : '') });
    chip.append(el('span', 'al-rp-name', m.roleLabel), el('span', 'al-rp-val', m.distText));
    pills.append(chip);
  });
  if (model.markers.length > 3) pills.append(el('span', 'al-ruler-pill is-muted', '+' + (model.markers.length - 3)));

  const track = el('div', 'al-ruler-track', null, { role: 'group', 'aria-label': '价格防线标尺' });
  const addZone = (cls, left, width) => {
    const z = el('div', 'al-ruler-zone ' + cls);
    Object.assign(z.style, { left: left.toFixed(2) + '%', width: width.toFixed(2) + '%' });
    track.append(z);
  };
  if (model.stopZoneEndPct !== null) {
    addZone('is-stop', 0, model.stopZoneEndPct);
    if (model.currentPosPct > model.stopZoneEndPct) addZone('is-safe', model.stopZoneEndPct, model.currentPosPct - model.stopZoneEndPct);
  }
  if (model.targetZoneEndPct !== null && model.targetZoneEndPct > model.currentPosPct) {
    addZone('is-target', model.currentPosPct, model.targetZoneEndPct - model.currentPosPct);
  }

  model.markers.forEach((m) => {
    const pin = el('button', 'al-pin ' + m.urgency, null, {
      type: 'button', 'aria-label': `${m.roleLabel} ${m.distText}`, data: { dp: m.dpId },
      title: `${m.roleLabel}（${m.distText}）${(m.triggerDesc || m.theme) ? ' · ' + (m.triggerDesc || m.theme) : ''}`,
    });
    pin.style.left = m.trackPct.toFixed(2) + '%';
    pin.append(el('span', 'al-pin-stem'), el('span', 'al-pin-dot'));
    if (typeof onSelectDp === 'function') pin.addEventListener('click', (ev) => { ev.stopPropagation(); onSelectDp(m.dpId); });
    track.append(pin);
  });

  const nowPin = el('div', 'al-now-pin', null, { title: model.centerLabel });
  nowPin.style.left = model.currentPosPct.toFixed(2) + '%';
  nowPin.append(el('span', 'al-now-core'), el('span', 'al-now-tag', '现'));
  track.append(nowPin);

  const scale = el('div', 'al-ruler-scale');
  scale.append(el('span', '', model.minLabel), el('span', 'al-ruler-center', model.centerLabel), el('span', '', model.maxLabel));
  wrap.append(hd, track, scale);
  return wrap;
}
