// 预警卡片 · 横向价格防线标尺（Price Ruler）模型与渲染（纯函数可单测，import 期零 DOM 副作用）。

import { el, finiteNum, fmtSignedPct } from './utils.js';

const PCT_ONLY_KINDS = new Set(['CHANGE_PCT', 'INDEX_PCT_BELOW']);
const REV_T_KIND = 'REVERSE_T_DEVIATION';

export function isPlanTriggered(p) {
  if (!p) return false;
  return p.state === 'HIT' || p.state === 'PUSHED' || p.state === 'WOKEN' || Boolean(p.broken);
}

export function isPlanMuted(p) {
  if (!p) return false;
  return p.enabled === false || p.state === 'CLOSED';
}

export function isPlanMonitoring(p) {
  if (!p) return false;
  return p.enabled !== false && (p.state === 'PENDING' || p.state === 'MONITORING') && !p.broken;
}

export function classifyPlanRole(p) {
  const kind = String((p && p.kind) || '');
  const op = String((p && p.op) || '');
  const tag = String((p && p.level_tag) || '').trim();

  if (kind === 'PRICE_ABOVE' || kind === 'MA_ABOVE') {
    return { role: 'target', roleLabel: tag && tag !== '价位' ? '目标·' + tag : '目标线' };
  }
  if (kind === REV_T_KIND) {
    return { role: 'target', roleLabel: '反T偏离' };
  }
  if (PCT_ONLY_KINDS.has(kind)) {
    const isUp = op === '>' || op === '>=';
    return { role: isUp ? 'target' : 'stop', roleLabel: tag || (isUp ? '涨幅触发' : '跌幅防线') };
  }
  if (kind === 'PULLBACK_MA' || kind === 'PULLBACK_KEYK' || kind === 'PRICE_TOUCH_HOLD' || kind === 'LINE_TOUCH_HOLD') {
    return { role: 'pullback', roleLabel: tag && tag !== '回踩价' ? '回踩·' + tag : '回踩线' };
  }
  return { role: 'stop', roleLabel: tag && tag !== '价位' ? '防线·' + tag : '止损/触发' };
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

// dist_pct = (现价 - 防线价) / 防线价 * 100
// 防线相对现价偏移 = (防线价 - 现价) / 现价 * 100 = 100 / (1 + dist_pct / 100) - 100
export function distToLevelOffsetPct(distPct) {
  const d = finiteNum(distPct);
  if (d === null) return null;
  const denom = 1 + d / 100;
  if (denom <= 0.05) return d >= 0 ? -45 : 45;
  return clamp((1 / denom - 1) * 100, -45, 45);
}

function pctTriggerTarget(p) {
  const raw = finiteNum(p && p.value);
  if (raw === null) return null;
  const op = String((p && p.op) || '');
  if (op === '<' || op === '<=') return raw > 0 ? -raw : raw;
  return Math.abs(raw);
}

function urgencyClass(p, role) {
  if (isPlanMuted(p)) return 'is-muted';
  if (isPlanTriggered(p)) return 'is-triggered';
  if (p && p.hot) return 'is-hot';
  if (p && typeof p.prox === 'number' && p.prox > 0) return 'is-near';
  return role === 'target' ? 'is-target' : 'is-safe';
}

export function computePriceRulerModel(group) {
  const g = group || {};
  const plans = Array.isArray(g.plans) ? g.plans : [];
  const pricePlans = plans.filter((p) => p && !PCT_ONLY_KINDS.has(p.kind) && p.kind !== REV_T_KIND);
  const priceWithDist = pricePlans.filter((p) => finiteNum(p.dist_pct) !== null);

  if (priceWithDist.length > 0) {
    const rawMarkers = priceWithDist.map((p) => {
      const dist = finiteNum(p.dist_pct);
      const offset = distToLevelOffsetPct(dist);
      const { role, roleLabel } = classifyPlanRole(p);
      return {
        dpId: p.dp_id || '',
        role,
        roleLabel,
        badge: p.badge || roleLabel,
        distPct: dist,
        offsetPct: offset,
        urgency: urgencyClass(p, role),
        hot: Boolean(p.hot),
        near: typeof p.prox === 'number' && p.prox > 0,
        triggered: isPlanTriggered(p),
        muted: isPlanMuted(p),
        lit: Boolean(p.lit),
        held: Boolean(p.held),
        distText: fmtSignedPct(dist, 1),
        triggerDesc: p.trigger_desc || '',
        theme: p.theme || '',
        window: p.window || '',
      };
    });

    const offsets = rawMarkers.map((m) => m.offsetPct).concat([0]);
    const rawMin = Math.min(...offsets);
    const rawMax = Math.max(...offsets);
    const span = Math.max(4, rawMax - rawMin);
    const pad = Math.max(1.8, span * 0.24);
    const minScale = Math.min(rawMin - pad, -2.5);
    const maxScale = Math.max(rawMax + pad, 2.5);
    const total = maxScale - minScale || 1;
    const toPos = (val) => clamp(((val - minScale) / total) * 100, 5, 95);

    const markers = rawMarkers.map((m) => ({ ...m, trackPct: toPos(m.offsetPct) }));
    markers.sort((a, b) => a.offsetPct - b.offsetPct);
    const currentPosPct = toPos(0);

    const activeStops = markers.filter((m) => !m.muted && m.role !== 'target' && m.offsetPct <= 0);
    const nearestStop = activeStops.length ? activeStops[activeStops.length - 1] : null;
    const activeTargets = markers.filter((m) => !m.muted && m.role === 'target' && m.offsetPct >= 0);
    const nearestTarget = activeTargets.length ? activeTargets[0] : null;

    return {
      mode: 'price',
      minLabel: fmtSignedPct(minScale, 1),
      maxLabel: fmtSignedPct(maxScale, 1),
      centerLabel: '现价 0%',
      currentPosPct,
      stopZoneEndPct: nearestStop ? nearestStop.trackPct : null,
      targetZoneEndPct: nearestTarget ? nearestTarget.trackPct : null,
      markers,
      hasTriggered: markers.some((m) => m.triggered),
      hasHot: markers.some((m) => m.hot),
    };
  }

  const pctPlans = plans.filter((p) => p && (PCT_ONLY_KINDS.has(p.kind) || p.kind === REV_T_KIND));
  const pctWithVal = pctPlans.filter((p) => finiteNum(p.dist_pct) !== null);
  if (pctWithVal.length > 0) {
    const curVal = finiteNum(pctWithVal[0].dist_pct);
    const isRev = pctWithVal[0].kind === REV_T_KIND;
    const rawMarkers = pctWithVal.map((p) => {
      const trig = isRev ? (finiteNum(p.value) ?? 5) : pctTriggerTarget(p);
      const { role, roleLabel } = classifyPlanRole(p);
      const valPct = trig !== null ? trig : curVal;
      const gap = trig !== null ? curVal - trig : null;
      return {
        dpId: p.dp_id || '',
        role,
        roleLabel,
        badge: p.badge || roleLabel,
        distPct: curVal,
        offsetPct: valPct,
        urgency: urgencyClass(p, role),
        hot: Boolean(p.hot),
        near: typeof p.prox === 'number' && p.prox > 0,
        triggered: isPlanTriggered(p),
        muted: isPlanMuted(p),
        lit: Boolean(p.lit),
        held: Boolean(p.held),
        distText: trig !== null ? ('触发 ' + fmtSignedPct(trig, 1)) : fmtSignedPct(curVal, 1),
        gapText: gap !== null ? fmtSignedPct(gap, 1) : '—',
        triggerDesc: p.trigger_desc || '',
        theme: p.theme || '',
        window: p.window || '',
      };
    });

    const pts = [0, curVal, ...rawMarkers.map((m) => m.offsetPct)];
    const rawMin = isRev ? 0 : Math.min(...pts);
    const rawMax = Math.max(...pts);
    const span = Math.max(4, rawMax - rawMin);
    const pad = Math.max(1.2, span * 0.2);
    const minScale = isRev ? 0 : rawMin - pad;
    const maxScale = rawMax + pad;
    const total = maxScale - minScale || 1;
    const toPos = (val) => clamp(((val - minScale) / total) * 100, 5, 95);

    const markers = rawMarkers.map((m) => ({ ...m, trackPct: toPos(m.offsetPct) }));
    markers.sort((a, b) => a.offsetPct - b.offsetPct);

    return {
      mode: 'pct',
      minLabel: fmtSignedPct(minScale, 1),
      maxLabel: fmtSignedPct(maxScale, 1),
      centerLabel: (isRev ? '偏离 ' : '现涨跌 ') + fmtSignedPct(curVal, 1),
      currentPosPct: toPos(curVal),
      stopZoneEndPct: null,
      targetZoneEndPct: null,
      markers,
      hasTriggered: markers.some((m) => m.triggered),
      hasHot: markers.some((m) => m.hot),
    };
  }

  const anyQuote = plans.some((p) => p && p.quote_covered);
  const emptyReason = g.frozen
    ? '整卡已静默 · 恢复后激活防线标尺'
    : (anyQuote ? '待行情或防线估值同步后生成标尺' : '暂无行情覆盖 · 接入报价后展示防线距离');

  return {
    mode: 'empty',
    emptyReason,
    markers: [],
    currentPosPct: 50,
    hasTriggered: plans.some(isPlanTriggered),
    hasHot: false,
  };
}

export function renderPriceRulerEl(group, onSelectDp) {
  const model = computePriceRulerModel(group);
  const wrap = el('div', 'al-ruler' + (model.hasTriggered ? ' is-triggered' : (model.hasHot ? ' is-hot' : '')));

  const hd = el('div', 'al-ruler-hd');
  hd.append(el('span', 'al-ruler-title', model.mode === 'pct' ? '幅度防线标尺' : '价格防线标尺'));

  const pills = el('div', 'al-ruler-pills');
  if (model.mode === 'empty') {
    pills.append(el('span', 'al-ruler-pill is-muted', model.emptyReason));
  } else {
    model.markers.slice(0, 3).forEach((m) => {
      const chip = el('span', 'al-ruler-pill ' + m.urgency);
      chip.append(el('span', 'al-rp-name', m.roleLabel));
      chip.append(el('span', 'al-rp-val', m.distText));
      chip.title = (m.triggerDesc || m.theme || m.badge) + (m.window ? ' · ' + m.window : '');
      pills.append(chip);
    });
    if (model.markers.length > 3) {
      pills.append(el('span', 'al-ruler-pill is-muted', '+' + (model.markers.length - 3)));
    }
  }
  hd.append(pills);
  wrap.append(hd);

  if (model.mode === 'empty') {
    const emptyBar = el('div', 'al-ruler-track is-empty');
    emptyBar.append(el('div', 'al-ruler-empty-bar'));
    wrap.append(emptyBar);
    return wrap;
  }

  const track = el('div', 'al-ruler-track');
  track.setAttribute('role', 'group');
  track.setAttribute('aria-label', '价格防线标尺');

  if (model.stopZoneEndPct !== null) {
    const dangerZone = el('div', 'al-ruler-zone is-stop');
    dangerZone.style.left = '0%';
    dangerZone.style.width = model.stopZoneEndPct.toFixed(2) + '%';
    track.append(dangerZone);

    if (model.currentPosPct > model.stopZoneEndPct) {
      const safeZone = el('div', 'al-ruler-zone is-safe');
      safeZone.style.left = model.stopZoneEndPct.toFixed(2) + '%';
      safeZone.style.width = (model.currentPosPct - model.stopZoneEndPct).toFixed(2) + '%';
      track.append(safeZone);
    }
  }

  if (model.targetZoneEndPct !== null && model.targetZoneEndPct > model.currentPosPct) {
    const targetZone = el('div', 'al-ruler-zone is-target');
    targetZone.style.left = model.currentPosPct.toFixed(2) + '%';
    targetZone.style.width = (model.targetZoneEndPct - model.currentPosPct).toFixed(2) + '%';
    track.append(targetZone);
  }

  model.markers.forEach((m) => {
    const pin = document.createElement('button');
    pin.type = 'button';
    pin.className = 'al-pin ' + m.urgency;
    pin.style.left = m.trackPct.toFixed(2) + '%';
    pin.dataset.dp = m.dpId;
    pin.title = m.roleLabel + '（' + m.distText + '）' + ((m.triggerDesc || m.theme) ? ' · ' + (m.triggerDesc || m.theme) : '');
    pin.setAttribute('aria-label', m.roleLabel + ' ' + m.distText);
    const stem = el('span', 'al-pin-stem');
    const dot = el('span', 'al-pin-dot');
    pin.append(stem, dot);
    if (typeof onSelectDp === 'function') {
      pin.addEventListener('click', (ev) => {
        ev.stopPropagation();
        onSelectDp(m.dpId);
      });
    }
    track.append(pin);
  });

  const nowPin = el('div', 'al-now-pin');
  nowPin.style.left = model.currentPosPct.toFixed(2) + '%';
  nowPin.title = model.centerLabel;
  nowPin.append(el('span', 'al-now-core'), el('span', 'al-now-tag', '现'));
  track.append(nowPin);
  wrap.append(track);

  const scale = el('div', 'al-ruler-scale');
  scale.append(
    el('span', '', model.minLabel),
    el('span', 'al-ruler-center', model.centerLabel),
    el('span', '', model.maxLabel)
  );
  wrap.append(scale);

  return wrap;
}
