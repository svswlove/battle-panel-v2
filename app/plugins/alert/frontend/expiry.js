// 预警卡片 · 创建/过期进度条与有效期滑块组件（import 期零 DOM 副作用，纯 CSS 变量）。

import { div, el, finiteNum } from './utils.js';

export const SLIDER_MIN = 1, SLIDER_MAX = 180, DEFAULT_TTL = 30;
const pad2 = (n) => (n < 10 ? '0' + n : String(n));
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const round1 = (v) => Math.round(v * 10) / 10;

export function todayYmd(nowDate) {
  const d = nowDate instanceof Date ? nowDate : new Date();
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

export function parseYmd(str) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(str || '').trim());
  if (!m) return null;
  const [y, mo, da] = [Number(m[1]), Number(m[2]), Number(m[3])], dt = new Date(Date.UTC(y, mo - 1, da));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== da) return null;
  return { y, m: mo, d: da, ms: dt.getTime(), ymd: `${m[1]}-${m[2]}-${m[3]}` };
}

export function addDaysYmd(ymdStr, days) {
  const base = parseYmd(ymdStr) || parseYmd(todayYmd()), d = finiteNum(days);
  if (!base || d === null) return '';
  const dt = new Date(base.ms + Math.round(d) * 86400000);
  return `${dt.getUTCFullYear()}-${pad2(dt.getUTCMonth() + 1)}-${pad2(dt.getUTCDate())}`;
}

export const diffDaysYmd = (aStr, bStr) => { const a = parseYmd(aStr), b = parseYmd(bStr); return a && b ? Math.round((a.ms - b.ms) / 86400000) : null; };

export function computeExpiryModel(plan, refToday) {
  const p = plan || {}, today = (parseYmd(refToday) || {}).ymd || todayYmd(), createdDate = (parseYmd(p.created_at) || {}).ymd || '';
  const rawEl = finiteNum(p.days_elapsed), daysElapsed = rawEl !== null && rawEl >= 0 ? Math.floor(rawEl) : Math.max(0, (createdDate ? diffDaysYmd(today, createdDate) : 0) || 0);
  const rawTtl = finiteNum(p.ttl_days), ttlDays = rawTtl !== null && rawTtl >= 1 ? Math.round(rawTtl) : null;
  const expiresAt = (parseYmd(p.expires_at) || {}).ymd || (ttlDays !== null ? addDaysYmd(createdDate || today, ttlDays) : '');
  const isPermanent = ttlDays === null && !expiresAt, rawRem = finiteNum(p.days_remaining);
  const daysRemaining = isPermanent ? null : (rawRem !== null ? Math.round(rawRem) : (expiresAt ? diffDaysYmd(expiresAt, today) : (ttlDays !== null ? ttlDays - daysElapsed : null)));
  const expired = !isPermanent && (Boolean(p.expired_ttl) || (daysRemaining !== null && daysRemaining < 0));
  const urgent = !isPermanent && !expired && daysRemaining !== null && daysRemaining <= 3;
  const totalDays = ttlDays ?? (!isPermanent && daysRemaining !== null ? Math.max(1, daysElapsed + daysRemaining) : null);
  const progressPct = isPermanent ? 0 : (expired ? 100 : (totalDays > 0 ? clamp((daysElapsed / totalDays) * 100, 0, 100) : 0));
  const tone = isPermanent ? 'perm' : (expired ? 'danger' : (urgent ? 'warn' : 'ok'));
  const spanMax = Math.max(SLIDER_MAX, daysElapsed + DEFAULT_TTL, (!isPermanent && totalDays && totalDays <= 365) ? totalDays : 0);
  const elapsedPct = spanMax > 0 ? round1(clamp((daysElapsed / spanMax) * 100, 0, 100)) : 0;
  const thumbVal = (isPermanent || expired) ? daysElapsed : clamp(daysElapsed + Math.max(0, daysRemaining ?? 0), daysElapsed, spanMax);
  const thumbPct = spanMax > 0 ? round1(clamp((thumbVal / spanMax) * 100, elapsedPct, 100)) : elapsedPct;
  return {
    today, createdDate, hasKnownElapsed: Boolean(createdDate || rawEl !== null), daysElapsed, ttlDays, expiresAt, isPermanent, daysRemaining, expired, urgent, totalDays,
    progressPct: round1(progressPct), spanMax, elapsedPct, thumbVal, thumbPct, remainPct: Math.max(0, round1(thumbPct - elapsedPct)),
    tone, sliderVal: clamp(ttlDays || totalDays || DEFAULT_TTL, SLIDER_MIN, SLIDER_MAX),
  };
}

export function buildExpirySummary(model) {
  const m = model || {}, tail = m.expiresAt ? `（到期 ${m.expiresAt}）` : '';
  const agePart = m.createdDate ? `创建于 ${m.createdDate}（${m.daysElapsed} 天前） · 已过 ${m.daysElapsed || 0} 天`
    : (m.hasKnownElapsed ? `已过 ${m.daysElapsed || 0} 天` : '设定时间未知');
  const parts = [agePart,
    m.isPermanent ? '长期有效' : m.expired ? `已过期 ${m.daysRemaining !== null ? Math.abs(m.daysRemaining) : 0} 天${tail}`
      : m.daysRemaining === 0 ? `今日到期${tail}` : `剩余 ${m.daysRemaining ?? 0} 天${tail}`].filter(Boolean);
  return parts.join(' · ');
}

export function buildExpiryBadgeText(model) {
  const m = model || {};
  if (m.isPermanent) return '长期';
  if (m.expired) { const over = m.daysRemaining !== null ? Math.abs(m.daysRemaining) : 0; return over > 0 ? `已过期 ${over} 天` : '已过期'; }
  return m.daysRemaining === 0 ? '今日到期' : `剩 ${m.daysRemaining ?? 0} 天`;
}

export const buildExpiryTooltip = (model) => buildExpirySummary(model) + '｜向右拖动调整剩余有效期';

export function renderExpiryBar(plan, { onCommit, today } = {}) {
  const p = plan || {}, m = computeExpiryModel(p, today);
  const toneCls = (t) => 'al-exp al-exp-single' + ({ danger: ' is-danger', warn: ' is-warn', perm: ' is-perm' }[t] || '');
  const wrap = div(toneCls(m.tone), null, { title: buildExpiryTooltip(m), data: { dp: p.dp_id || '' } });
  const track = div('al-exp-track'), rail = div('al-exp-rail'), elapsedEl = div('al-exp-elapsed'), remainEl = div('al-exp-remain'), nowTick = div('al-exp-now');
  elapsedEl.style.width = m.elapsedPct + '%'; nowTick.style.left = m.elapsedPct + '%';
  Object.assign(remainEl.style, { left: m.elapsedPct + '%', width: m.remainPct + '%' });
  rail.append(elapsedEl, remainEl);

  const range = el('input', 'al-exp-range', null, { type: 'range', min: '0', max: String(m.spanMax), value: String(m.thumbVal), 'aria-label': '向右拖动调整剩余有效期', data: { dp: p.dp_id || '' } });
  track.append(rail, nowTick, range);
  const statusEl = el('span', 'al-exp-status', buildExpiryBadgeText(m));
  const permBtn = el('button', 'al-exp-perm', '长期', { type: 'button', title: '重置为长期有效', hidden: m.isPermanent, data: { dp: p.dp_id || '' } });
  const stopBubble = (ev) => { if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation(); };
  range.addEventListener('pointerdown', stopBubble); range.addEventListener('click', stopBubble);

  const clampForward = () => {
    const n = Math.round(Number(range.value)), val = clamp(Math.max(m.daysElapsed, Number.isFinite(n) ? n : m.daysElapsed), m.daysElapsed, m.spanMax);
    if (String(val) !== String(range.value)) range.value = String(val);
    return val;
  };
  range.addEventListener('input', () => {
    const val = clampForward(), rem = val - m.daysElapsed;
    const pm = computeExpiryModel({ ...p, ttl_days: clamp(val, 1, 365), expires_at: addDaysYmd(m.today, rem), days_elapsed: m.daysElapsed, days_remaining: rem, expired_ttl: false }, m.today);
    wrap.className = toneCls(pm.tone); wrap.title = buildExpiryTooltip(pm);
    Object.assign(remainEl.style, { left: pm.elapsedPct + '%', width: pm.remainPct + '%' });
    statusEl.textContent = buildExpiryBadgeText(pm); permBtn.hidden = false;
  });
  range.addEventListener('change', () => { if (typeof onCommit === 'function' && p.dp_id) onCommit(p.dp_id, { ttl_days: clamp(clampForward(), 1, 365) }); });
  permBtn.addEventListener('click', (ev) => { stopBubble(ev); if (typeof onCommit === 'function' && p.dp_id) onCommit(p.dp_id, { ttl_days: null, expires_at: null }); });

  wrap.append(track, statusEl, permBtn);
  return wrap;
}
