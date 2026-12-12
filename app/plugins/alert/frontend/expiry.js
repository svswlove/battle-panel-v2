// 预警卡片 · 创建/过期进度条与有效期滑块组件（import 期零 DOM 副作用，纯 CSS 变量）。

import { div, el, finiteNum } from './utils.js';

export const SLIDER_MIN = 1;
export const SLIDER_MAX = 180;
export const DEFAULT_TTL = 30;

function pad2(n) {
  return n < 10 ? '0' + n : String(n);
}

export function todayYmd(nowDate) {
  const d = nowDate instanceof Date ? nowDate : new Date();
  return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
}

export function parseYmd(str) {
  const s = String(str || '').trim();
  if (s.length < 10) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (!m) return null;
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const da = Number(m[3]);
  const dt = new Date(Date.UTC(y, mo - 1, da));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== da) {
    return null;
  }
  return { y, m: mo, d: da, ms: dt.getTime(), ymd: m[1] + '-' + m[2] + '-' + m[3] };
}

export function addDaysYmd(ymdStr, days) {
  const base = parseYmd(ymdStr) || parseYmd(todayYmd());
  const d = finiteNum(days);
  if (!base || d === null) return '';
  const dt = new Date(base.ms + Math.round(d) * 86400000);
  return dt.getUTCFullYear() + '-' + pad2(dt.getUTCMonth() + 1) + '-' + pad2(dt.getUTCDate());
}

export function diffDaysYmd(aStr, bStr) {
  const a = parseYmd(aStr);
  const b = parseYmd(bStr);
  if (!a || !b) return null;
  return Math.round((a.ms - b.ms) / 86400000);
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

export function computeExpiryModel(plan, refToday) {
  const p = plan || {};
  const today = parseYmd(refToday) ? parseYmd(refToday).ymd : todayYmd();
  const created = parseYmd(p.created_at);
  const createdDate = created ? created.ymd : '';

  let daysElapsed = finiteNum(p.days_elapsed);
  if (daysElapsed === null || daysElapsed < 0) {
    const diff = createdDate ? diffDaysYmd(today, createdDate) : 0;
    daysElapsed = diff !== null && diff > 0 ? diff : 0;
  } else {
    daysElapsed = Math.floor(daysElapsed);
  }

  const rawTtl = finiteNum(p.ttl_days);
  const ttlDays = rawTtl !== null && rawTtl >= 1 ? Math.round(rawTtl) : null;
  const parsedExp = parseYmd(p.expires_at);
  let expiresAt = parsedExp ? parsedExp.ymd : '';
  if (!expiresAt && ttlDays !== null) {
    expiresAt = addDaysYmd(createdDate || today, ttlDays);
  }

  const isPermanent = ttlDays === null && !expiresAt;
  let daysRemaining = finiteNum(p.days_remaining);
  if (isPermanent) {
    daysRemaining = null;
  } else if (daysRemaining === null) {
    if (expiresAt) {
      daysRemaining = diffDaysYmd(expiresAt, today);
    } else if (ttlDays !== null) {
      daysRemaining = ttlDays - daysElapsed;
    }
  } else {
    daysRemaining = Math.round(daysRemaining);
  }

  const expired = !isPermanent && (Boolean(p.expired_ttl) || (daysRemaining !== null && daysRemaining < 0));
  const urgent = !isPermanent && !expired && daysRemaining !== null && daysRemaining <= 3;

  let totalDays = ttlDays;
  if (totalDays === null && !isPermanent && daysRemaining !== null) {
    totalDays = Math.max(1, daysElapsed + daysRemaining);
  }

  let progressPct = 0;
  if (!isPermanent) {
    if (expired) {
      progressPct = 100;
    } else if (totalDays && totalDays > 0) {
      progressPct = clamp((daysElapsed / totalDays) * 100, 0, 100);
    }
  }

  const tone = isPermanent ? 'perm' : (expired ? 'danger' : (urgent ? 'warn' : 'ok'));
  const spanMax = Math.max(
    SLIDER_MAX,
    daysElapsed + DEFAULT_TTL,
    (!isPermanent && totalDays && totalDays <= 365) ? totalDays : 0,
  );
  const elapsedPct = spanMax > 0 ? Math.round(clamp((daysElapsed / spanMax) * 100, 0, 100) * 10) / 10 : 0;
  const thumbVal = (isPermanent || expired)
    ? daysElapsed
    : clamp(daysElapsed + Math.max(0, daysRemaining !== null ? daysRemaining : 0), daysElapsed, spanMax);
  const thumbPct = spanMax > 0 ? Math.round(clamp((thumbVal / spanMax) * 100, elapsedPct, 100) * 10) / 10 : elapsedPct;
  const remainPct = Math.max(0, Math.round((thumbPct - elapsedPct) * 10) / 10);
  const sliderVal = clamp(ttlDays || totalDays || DEFAULT_TTL, SLIDER_MIN, SLIDER_MAX);

  return {
    today,
    createdDate,
    daysElapsed,
    ttlDays,
    expiresAt,
    isPermanent,
    daysRemaining,
    expired,
    urgent,
    totalDays,
    progressPct: Math.round(progressPct * 10) / 10,
    spanMax,
    elapsedPct,
    thumbVal,
    thumbPct,
    remainPct,
    tone,
    sliderVal,
  };
}

export function buildExpirySummary(model) {
  const m = model || {};
  const parts = [];
  if (m.createdDate) {
    parts.push('创建于 ' + m.createdDate + '（' + m.daysElapsed + ' 天前）');
  }
  parts.push('已过 ' + (m.daysElapsed || 0) + ' 天');
  if (m.isPermanent) {
    parts.push('长期有效');
  } else if (m.expired) {
    const over = m.daysRemaining !== null ? Math.abs(m.daysRemaining) : 0;
    parts.push('已过期 ' + over + ' 天' + (m.expiresAt ? '（到期 ' + m.expiresAt + '）' : ''));
  } else if (m.daysRemaining === 0) {
    parts.push('今日到期' + (m.expiresAt ? '（到期 ' + m.expiresAt + '）' : ''));
  } else {
    const rem = m.daysRemaining !== null ? m.daysRemaining : 0;
    parts.push('剩余 ' + rem + ' 天' + (m.expiresAt ? '（到期 ' + m.expiresAt + '）' : ''));
  }
  return parts.join(' · ');
}

export function buildExpiryBadgeText(model) {
  const m = model || {};
  if (m.isPermanent) return '长期';
  if (m.expired) {
    const over = m.daysRemaining !== null ? Math.abs(m.daysRemaining) : 0;
    return over > 0 ? ('已过期 ' + over + ' 天') : '已过期';
  }
  if (m.daysRemaining === 0) return '今日到期';
  const rem = m.daysRemaining !== null ? m.daysRemaining : 0;
  return '剩 ' + rem + ' 天';
}

export function buildExpiryTooltip(model) {
  return buildExpirySummary(model) + '｜向右拖动调整剩余有效期';
}

export function renderExpiryBar(plan, { onCommit, today } = {}) {
  const p = plan || {};
  const m = computeExpiryModel(p, today);
  const toneCls = (t) => 'al-exp al-exp-single'
    + (t === 'danger' ? ' is-danger' : (t === 'warn' ? ' is-warn' : (t === 'perm' ? ' is-perm' : '')));

  const wrap = div(toneCls(m.tone));
  wrap.dataset.dp = p.dp_id || '';
  wrap.title = buildExpiryTooltip(m);

  const track = div('al-exp-track');
  const rail = div('al-exp-rail');
  const elapsedEl = div('al-exp-elapsed');
  elapsedEl.style.width = m.elapsedPct + '%';
  const remainEl = div('al-exp-remain');
  remainEl.style.left = m.elapsedPct + '%';
  remainEl.style.width = m.remainPct + '%';
  rail.append(elapsedEl, remainEl);

  const nowTick = div('al-exp-now');
  nowTick.style.left = m.elapsedPct + '%';

  const range = document.createElement('input');
  range.type = 'range';
  range.className = 'al-exp-range';
  range.min = '0';
  range.max = String(m.spanMax);
  range.value = String(m.thumbVal);
  range.dataset.dp = p.dp_id || '';
  range.setAttribute('aria-label', '向右拖动调整剩余有效期');

  track.append(rail, nowTick, range);

  const statusEl = el('span', 'al-exp-status', buildExpiryBadgeText(m));

  const permBtn = document.createElement('button');
  permBtn.type = 'button';
  permBtn.className = 'al-exp-perm';
  permBtn.textContent = '长期';
  permBtn.dataset.dp = p.dp_id || '';
  permBtn.title = '重置为长期有效';
  permBtn.hidden = m.isPermanent;

  const stopBubble = (ev) => {
    if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
  };
  range.addEventListener('pointerdown', stopBubble);
  range.addEventListener('click', stopBubble);

  const clampForward = (raw) => {
    const n = Math.round(Number(raw));
    const v = Number.isFinite(n) ? n : m.daysElapsed;
    return clamp(Math.max(m.daysElapsed, v), m.daysElapsed, m.spanMax);
  };

  range.addEventListener('input', () => {
    const val = clampForward(range.value);
    if (String(val) !== String(range.value)) {
      range.value = String(val);
    }
    const rem = val - m.daysElapsed;
    const ttl = Math.max(1, Math.min(365, val));
    const previewExp = addDaysYmd(m.today, rem);
    const previewModel = computeExpiryModel({
      ...p,
      ttl_days: ttl,
      expires_at: previewExp,
      days_elapsed: m.daysElapsed,
      days_remaining: rem,
      expired_ttl: false,
    }, m.today);
    wrap.className = toneCls(previewModel.tone);
    wrap.title = buildExpiryTooltip(previewModel);
    remainEl.style.left = previewModel.elapsedPct + '%';
    remainEl.style.width = previewModel.remainPct + '%';
    statusEl.textContent = buildExpiryBadgeText(previewModel);
    permBtn.hidden = false;
  });

  range.addEventListener('change', () => {
    const val = clampForward(range.value);
    if (String(val) !== String(range.value)) {
      range.value = String(val);
    }
    const ttl = Math.max(1, Math.min(365, val));
    if (typeof onCommit === 'function' && p.dp_id) {
      onCommit(p.dp_id, { ttl_days: ttl });
    }
  });

  permBtn.addEventListener('click', (ev) => {
    stopBubble(ev);
    if (typeof onCommit !== 'function' || !p.dp_id) return;
    onCommit(p.dp_id, { ttl_days: null, expires_at: null });
  });

  wrap.append(track, statusEl, permBtn);
  return wrap;
}
