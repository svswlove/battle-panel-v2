// 事件工作台 · 顶部 Hero 与「快讯自动抓取设置」浮层（import 期零 DOM 副作用）

import { esc, num } from './helpers.js';

export const SCHEDULE_LIMITS = {
  minTrading: 60, maxTrading: 3600, defaultTrading: 120,
  minOffHours: 180, maxOffHours: 7200, defaultOffHours: 600, tradingWindow: '09:00-15:15',
};
export const TRADING_PRESETS = [
  { sec: 60, label: '60秒' }, { sec: 120, label: '2分 (推荐)' },
  { sec: 180, label: '3分' }, { sec: 300, label: '5分' },
];
export const OFF_HOURS_PRESETS = [
  { sec: 180, label: '3分' }, { sec: 300, label: '5分' },
  { sec: 600, label: '10分 (推荐)' }, { sec: 1800, label: '30分' }, { sec: 0, label: '关闭' },
];

export function formatIntervalShort(sec) {
  const n = Number(sec);
  if (!Number.isFinite(n) || n <= 0) return '关闭';
  if (n >= 3600 && n % 3600 === 0) return `${n / 3600}小时`;
  if (n >= 60 && n % 60 === 0) return `${n / 60}分`;
  return `${Math.round(n)}s`;
}

export function formatCountdown(sec) {
  if (sec == null || !Number.isFinite(Number(sec))) return '—';
  const n = Math.max(0, Math.round(Number(sec)));
  return n === 0 ? '即将执行' : n < 60 ? `${n} 秒后` : `约 ${Math.ceil(n / 60)} 分钟后`;
}

export function normalizeScheduleDraft(data) {
  const d = (data && typeof data === 'object') ? data : {};
  const lim = (d.limits && typeof d.limits === 'object') ? d.limits : {};
  return {
    enabled: d.enabled !== false,
    trading_interval_s: Number.isFinite(Number(d.trading_interval_s)) ? Number(d.trading_interval_s) : Number(lim.default_trading_s || SCHEDULE_LIMITS.defaultTrading),
    off_hours_interval_s: Number.isFinite(Number(d.off_hours_interval_s)) ? Number(d.off_hours_interval_s) : Number(lim.default_off_hours_s || SCHEDULE_LIMITS.defaultOffHours),
  };
}

export function clampScheduleDraft(draft, limitsObj) {
  const lim = (limitsObj && typeof limitsObj === 'object') ? limitsObj : {};
  const d = (draft && typeof draft === 'object') ? draft : {};
  const warnings = [];
  const clamp = (raw, def, min, max, label, allowZero) => {
    let v = Number.isFinite(Number(raw)) ? Math.round(Number(raw)) : def;
    if (allowZero && v <= 0) return 0;
    if (v < min) { warnings.push(`${label}低于防限流下限 ${min}s，已自动调整为 ${min}s`); return min; }
    if (v > max) { warnings.push(`${label}超过上限 ${max}s，已自动调整为 ${max}s`); return max; }
    return v;
  };
  return {
    payload: {
      enabled: d.enabled !== false,
      trading_interval_s: clamp(d.trading_interval_s, SCHEDULE_LIMITS.defaultTrading, Number(lim.min_trading_s || SCHEDULE_LIMITS.minTrading), Number(lim.max_trading_s || SCHEDULE_LIMITS.maxTrading), '盘中间隔', false),
      off_hours_interval_s: clamp(d.off_hours_interval_s, SCHEDULE_LIMITS.defaultOffHours, Number(lim.min_off_hours_s || SCHEDULE_LIMITS.minOffHours), Number(lim.max_off_hours_s || SCHEDULE_LIMITS.maxOffHours), '非盘中间隔', true),
    },
    warnings,
  };
}

export function scheduleButtonHtml(schedState) {
  const st = schedState || {};
  const d = st.data;
  const rt = (d && d.runtime) || {};
  let on = false, warn = false, label = '抓取设置', tip = '配置快讯后台分时段自动抓取频率（盘中 / 非盘中）';
  if (d && typeof d === 'object') {
    const active = Number(rt.active_interval_s || 0);
    const phase = rt.phase === 'trading' ? '盘中' : '非盘中';
    if (!d.enabled) {
      label = '自动抓已关';
      tip = '后台自动远程抓取已暂停，点击右上角设置可重新开启';
    } else if (active > 0) {
      on = true;
      label = `${phase} ${formatIntervalShort(active)}`;
      tip = `${phase}每 ${formatIntervalShort(active)} 后台自动抓取（盘中 ${formatIntervalShort(d.trading_interval_s)} / 非盘中 ${formatIntervalShort(d.off_hours_interval_s)}）`;
    } else {
      label = `${phase}暂停`;
      tip = `当前${phase}已设为关闭，盘中仍按 ${formatIntervalShort(d.trading_interval_s)} 自动抓取`;
    }
    if (Number(rt.consecutive_failures || 0) > 0) { warn = true; tip += ' · 最近抓取异常，已自动退避'; }
  }
  return `<button type="button" class="ev-sched-btn${on ? ' is-on' : ''}${warn ? ' is-warn' : ''}${st.open ? ' is-open' : ''}" data-sched-act="toggle-pop" aria-haspopup="dialog" aria-expanded="${!!st.open}" title="${esc(tip)}"><span class="ev-sched-dot" aria-hidden="true"></span><span>${esc(label)}</span><span class="ev-sched-gear" aria-hidden="true">⚙</span></button>`;
}

export function heroHtml(S) {
  const nm = (S.news && S.news.meta) || {};
  const newsTotal = nm.counts && nm.counts.all != null ? num(nm.counts.all) : (S.news && S.news.total != null ? num(S.news.total) : '—');
  const tlEvents = S.tl && S.tl.data && Array.isArray(S.tl.data.events) ? S.tl.data.events : null;
  const tlTotal = tlEvents ? num(tlEvents.length) : '—';
  const newsActive = S.tab === 'news';
  const h = nm.health || {};
  const rightPill = newsActive
    ? `<span class="ev-hero-pill${h.warn ? ' is-warn' : ''}"><span>快讯截至</span><b>${esc(h.as_of_hm || '--:--')}</b>${S.news && S.news.lastSync ? `<span>· 同步 ${esc(S.news.lastSync)}</span>` : ''}</span>`
    : `<span class="ev-hero-pill"><span>台账基准</span><b>${esc((S.tl && S.tl.data && S.tl.data.today) || '—')}</b><span>· 安静 &gt;${num((S.tl && S.tl.data && S.tl.data.quiet_days) || 90)} 天</span></span>`;
  return `<div class="ev-hero-l"><span class="ev-hero-title">事件工作台</span><div class="ev-mode-tabs" role="tablist" aria-label="事件工作台模式">`
    + `<button type="button" class="ev-mode-tab${newsActive ? ' is-active' : ''}" data-ev-tab="news" role="tab" aria-selected="${newsActive}"><span>今日快讯</span><span class="ev-tab-cnt">${esc(newsTotal)}</span></button>`
    + `<button type="button" class="ev-mode-tab${!newsActive ? ' is-active' : ''}" data-ev-tab="timeline" role="tab" aria-selected="${!newsActive}"><span>事件时间轴</span><span class="ev-tab-cnt">${esc(tlTotal)}</span></button>`
    + `</div></div><div class="ev-hero-r">${rightPill}${scheduleButtonHtml(S.sched)}</div>`;
}

export function schedulePopoverHtml(schedState) {
  const st = schedState || {};
  if (!st.open) return '';
  const data = st.data || {};
  const rt = data.runtime || {};
  const lim = data.limits || {};
  const draft = st.draft || normalizeScheduleDraft(data);
  const minT = Number(lim.min_trading_s || SCHEDULE_LIMITS.minTrading);
  const maxT = Number(lim.max_trading_s || SCHEDULE_LIMITS.maxTrading);
  const minO = Number(lim.min_off_hours_s || SCHEDULE_LIMITS.minOffHours);
  const maxO = Number(lim.max_off_hours_s || SCHEDULE_LIMITS.maxOffHours);
  const enabled = draft.enabled !== false;

  const chips = (list, cur, attr) => list.map((p) =>
    `<button type="button" class="ev-sched-chip${Number(cur) === p.sec ? ' is-active' : ''}" ${attr}="${p.sec}">${esc(p.label)}</button>`
  ).join('');
  const statusParts = [];
  if (rt.running) statusParts.push('后台抓取中…');
  else if (rt.last_ok_at) statusParts.push('上次成功 ' + rt.last_ok_at.slice(11, 16));
  if (rt.active_interval_s > 0 && rt.next_run_in_s != null && !rt.running) statusParts.push('下次 ' + formatCountdown(rt.next_run_in_s));
  else if (data.ok && !data.enabled) statusParts.push('后台自动抓取已暂停');
  else if (data.ok && Number(rt.active_interval_s || 0) === 0) statusParts.push('当前时段暂停抓取');
  const errHtml = st.error ? `<div class="ev-sched-err">${esc(st.error)}</div>`
    : (rt.last_error && Number(rt.consecutive_failures || 0) > 0 ? `<div class="ev-sched-err">最近抓取异常（已自动退避）：${esc(rt.last_error)}</div>` : '');

  return `<div class="ev-sched-pop" role="dialog" aria-label="快讯自动抓取设置">`
    + `<div class="ev-sched-hd"><div class="ev-sched-title">快讯自动抓取设置</div><span class="ev-sched-phase">${esc(rt.phase_label || '当前时段待同步')}</span><button type="button" class="ev-sched-x" data-sched-act="close" aria-label="关闭设置">×</button></div>`
    + `<div class="ev-sched-row"><div class="ev-sched-lbl"><b>后台自动抓取</b><small>随面板服务运行，切到 K 线 / 盘中也持续更新，关面板即停</small></div><button type="button" class="ev-btn${enabled ? ' is-on' : ''}" data-sched-act="toggle-enabled" aria-pressed="${enabled}">${enabled ? '已开启' : '已暂停'}</button></div>`
    + `<div class="ev-sched-sec${enabled ? '' : ' is-dim'}"><div class="ev-sched-sec-hd"><span>盘中频率</span><small>交易日 09:00–15:15</small></div><div class="ev-sched-presets">${chips(TRADING_PRESETS, draft.trading_interval_s, 'data-sched-preset-trading')}</div><div class="ev-sched-inp-row"><input type="number" class="ev-sched-inp" data-sched-input="trading" min="${minT}" max="${maxT}" step="10" value="${esc(draft.trading_interval_s)}" aria-label="盘中自动抓取秒数" /><span class="ev-sched-unit">秒 · 防限流下限 ≥ ${minT}s</span></div></div>`
    + `<div class="ev-sched-sec${enabled ? '' : ' is-dim'}"><div class="ev-sched-sec-hd"><span>非盘中频率</span><small>其余时段及休市日</small></div><div class="ev-sched-presets">${chips(OFF_HOURS_PRESETS, draft.off_hours_interval_s, 'data-sched-preset-off')}</div><div class="ev-sched-inp-row"><input type="number" class="ev-sched-inp" data-sched-input="off" min="0" max="${maxO}" step="30" value="${esc(draft.off_hours_interval_s)}" aria-label="非盘中自动抓取秒数" /><span class="ev-sched-unit">秒（0=关闭，开启下限 ≥ ${minO}s）</span></div></div>`
    + errHtml + `<div class="ev-sched-status">${esc(statusParts.length ? statusParts.join(' · ') : '随面板服务运行，切页也持续更新')}</div>`
    + `<div class="ev-sched-foot"><button type="button" class="ev-btn" data-sched-act="reset"${st.saving ? ' disabled' : ''}>恢复默认</button><button type="button" class="ev-btn is-primary" data-sched-act="save"${st.saving ? ' disabled' : ''}>${st.saving ? '保存中…' : '保存生效'}</button></div></div>`;
}

export function createScheduleController({ S, ctx, renderHero, renderTop, renderPop, emitToast }) {
  const syncViews = () => { renderHero(); renderTop(); };
  const load = async () => {
    if (!ctx.api || typeof ctx.api.get !== 'function') return;
    try {
      const res = await ctx.api.get('/api/news/schedule');
      if (S.alive && res && typeof res === 'object') { S.sched.data = res; syncViews(); }
    } catch { /* ignore */ }
  };
  const close = () => {
    if (!S.sched.open) return;
    S.sched.open = false; S.sched.error = ''; renderHero(); renderPop();
  };
  const save = async () => {
    if (!S.alive || S.sched.saving || !ctx.api || typeof ctx.api.post !== 'function') return;
    const { payload, warnings } = clampScheduleDraft(S.sched.draft, S.sched.data && S.sched.data.limits);
    S.sched.draft = { ...payload }; S.sched.saving = true; S.sched.error = ''; renderPop();
    try {
      const res = await ctx.api.post('/api/news/schedule', payload);
      if (!S.alive) return;
      S.sched.data = res; S.sched.open = false;
      const allWarn = (Array.isArray(res && res.warnings) && res.warnings.length) ? res.warnings : warnings;
      const summary = res && res.enabled === false ? '已暂停后台自动抓取'
        : `已保存：盘中 ${formatIntervalShort(res.trading_interval_s)} / 非盘中 ${formatIntervalShort(res.off_hours_interval_s)}`;
      emitToast(allWarn.length ? `${summary}（${allWarn[0]}）` : summary);
    } catch (err) {
      if (!S.alive) return;
      S.sched.error = '保存失败：' + String((err && err.payload && err.payload.detail) || (err && err.message) || err);
    } finally {
      if (S.alive) { S.sched.saving = false; syncViews(); renderPop(); }
    }
  };
  const handleClick = (t) => {
    for (const [attr, field] of [['data-sched-preset-trading', 'trading_interval_s'], ['data-sched-preset-off', 'off_hours_interval_s']]) {
      const p = t.closest(`[${attr}]`);
      if (p && S.sched.draft) { S.sched.draft[field] = Number(p.getAttribute(attr)); S.sched.error = ''; renderPop(); return true; }
    }
    const actEl = t.closest('[data-sched-act]');
    if (!actEl) return false;
    const act = actEl.getAttribute('data-sched-act');
    if (act === 'toggle-pop') {
      if (S.sched.open) { close(); return true; }
      S.sched.open = true; S.sched.error = ''; S.sched.draft = normalizeScheduleDraft(S.sched.data); renderHero(); renderPop();
    } else if (act === 'close') close();
    else if (act === 'toggle-enabled' && S.sched.draft) { S.sched.draft.enabled = !S.sched.draft.enabled; S.sched.error = ''; renderPop(); }
    else if (act === 'reset') { S.sched.draft = { enabled: true, trading_interval_s: SCHEDULE_LIMITS.defaultTrading, off_hours_interval_s: SCHEDULE_LIMITS.defaultOffHours }; S.sched.error = ''; renderPop(); }
    else if (act === 'save') void save();
    return true;
  };
  const handleInput = (t) => {
    if (!t || !t.getAttribute || !S.sched.draft) return;
    const kind = t.getAttribute('data-sched-input');
    if (kind === 'trading') S.sched.draft.trading_interval_s = t.value;
    else if (kind === 'off') S.sched.draft.off_hours_interval_s = t.value;
  };
  return { load, close, save, handleClick, handleInput };
}
