// 仪表盘 · 顶部风控三闸门 Hero 条、仓位进度尺与 6 张账户核心 KPI Bento 网格（纯函数）。
export const M_WD = { OK: '正常', WARN: '告警', ERROR: '异常' };
export const M_GATE = { GREEN: '绿·开', YELLOW: '黄·警', RED: '红·关', UNKNOWN: '—·无数据' };
export const M_REGIME = { BULL: '多头', RANGE: '震荡', BEAR: '空头', '多': '多头', '震荡': '震荡', '空': '空头' };

const _ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => _ESC[c]);
export const finiteOrNull = (v) => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};
export const num = (v, d = 2) => {
  const n = finiteOrNull(v);
  return n === null ? '—' : n.toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
};
export const pct = (v) => {
  const n = finiteOrNull(v);
  return n === null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(2)}%`;
};
export const signCls = (v) => {
  const n = finiteOrNull(v);
  if (n === null || n === 0) return '';
  return n > 0 ? 'up' : 'down';
};
export const cnOf = (map, v) => {
  if (v === null || v === undefined || v === '') return '—';
  const k = String(v);
  return Object.prototype.hasOwnProperty.call(map, k) ? map[k] : k;
};
export const errText = (e) => (e && e.message) || String(e);

export function normalizeStockCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.includes('.') || !/^\d{6}$/.test(s)) return s;
  const h = s[0];
  if (h === '6' || h === '5') return `${s}.SH`;
  if (h === '4' || h === '8' || /^92\d{4}$/.test(s)) return `${s}.BJ`;
  return h === '9' ? `${s}.SH` : `${s}.SZ`;
}

const clampPct = (v) => Math.max(0, Math.min(100, v));

export function computePositionMetrics(ledger, dash, gates) {
  const ok = ledger && !ledger.__error && ledger.ok !== false;
  const a = (ok && ledger.account) ? ledger.account : {};
  const totalAsset = ok ? finiteOrNull(a.total_asset) : null;
  const marketValue = ok ? finiteOrNull(a.market_value) : null;
  const availableCash = ok ? finiteOrNull(a.available_cash) : null;
  const frozenCash = ok ? finiteOrNull(a.frozen_cash) : null;
  const cashRatio = ok ? finiteOrNull(a.cash_ratio) : null;
  const hasTot = totalAsset !== null && totalAsset > 0;

  const actualPosPct = (hasTot && marketValue !== null)
    ? clampPct((marketValue / totalAsset) * 100)
    : (cashRatio !== null ? clampPct(100 - cashRatio) : null);
  const frozenPosPct = (hasTot && frozenCash !== null) ? clampPct((frozenCash / totalAsset) * 100) : null;
  const availPosPct = (hasTot && availableCash !== null)
    ? clampPct((availableCash / totalAsset) * 100)
    : (actualPosPct !== null ? clampPct(100 - actualPosPct - (frozenPosPct || 0)) : null);

  const d = dash || {}, g = gates || {}, env = d.environment || {};
  const explicitCap = finiteOrNull((d.position_cap && d.position_cap.final_pct) ?? env.position_cap_pct ?? g.position_cap_pct ?? g.cap_pct);
  const envCoef = finiteOrNull(env.env_coefficient);
  const capPct = explicitCap !== null ? clampPct(explicitCap) : (envCoef !== null ? clampPct(envCoef * 100) : null);
  const capSource = explicitCap !== null ? '风控上限' : (envCoef !== null ? '环境系数' : null);

  let zone = 'empty';
  if (actualPosPct !== null) {
    zone = (capPct !== null && actualPosPct > capPct + 0.01) ? 'over'
      : ((capPct !== null && capPct > 0 && actualPosPct >= capPct * 0.8) ? 'near' : 'safe');
  }
  const headroomPct = (actualPosPct !== null && capPct !== null) ? (capPct - actualPosPct) : null;
  return { actualPosPct, frozenPosPct, availPosPct, capPct, capSource, availableCash, frozenCash, marketValue, totalAsset, cashRatio, headroomPct, zone };
}

export function engineHtml(dash) {
  const wd = (dash && dash.watchdog) || {};
  const modeBadge = '<span class="mode-badge mode-badge-paper" title="本地模拟盘账本（paper）">模拟盘账本</span>';
  if (!wd.present) return `${modeBadge}<span class="ex-badge ex-stopped" title="watchdog 状态文件缺失（看门狗未运行）">看门狗 状态文件缺失</span>`;
  const ov = wd.overall || '';
  const cls = ov === 'ERROR' ? 'ex-error' : (ov === 'WARN' ? 'ex-warn' : 'ex-running');
  return `${modeBadge}<span class="ex-badge ${cls}" title="看门狗健康：上次检查 ${esc(wd.last_check || '—')} · 今日告警 ${esc(wd.alerts_today ?? 0)}">看门狗 ${esc(cnOf(M_WD, ov))}</span>`;
}

export function metaHtml(dash) {
  const m = dash && dash.meta;
  return m ? `生产者: ${esc(m.producer || '')} @ ${esc(m.generated_at || '')}${m.source ? ` ｜ 来源: ${esc(m.source)}` : ''}` : '';
}

function gateLampCard(roleTitle, gateKey, gateObj, chipsHtml, fallbackReason) {
  const x = gateObj || {};
  const state = x.state || 'UNKNOWN';
  const asof = x.data_asof ? `<span class="src-tag">数据 ${esc(x.data_asof)}${x.data_stale ? ' · 偏旧' : ''}</span>` : '';
  const nameText = x.name ? `${roleTitle} · ${x.name}` : roleTitle;
  return `<div class="gate-lamp card g-${esc(state)}" data-gate-key="${esc(gateKey)}">`
    + `<div class="gl-head"><div class="gl-title"><span class="gl-orb" aria-hidden="true"></span>`
    + `<span class="gl-name">${esc(nameText)}${asof}</span></div>`
    + `<span class="gl-state">${esc(M_GATE[state] || state)}</span></div>`
    + `${chipsHtml ? `<div class="gl-chips">${chipsHtml}</div>` : ''}`
    + `<div class="gl-reason">${esc(x.reason || fallbackReason || '—')}</div></div>`;
}

export function gatesHtml(gates, dash, ledger) {
  const g = gates || {}, d = dash || {}, env = d.environment || {};
  const ks = (d.engine && d.engine.kill_switch) || {}, locks = d.risk_locks || {};
  const m = computePositionMetrics(ledger, dash, gates);
  const regimeRaw = env.market_regime || (d.position_cap && d.position_cap.regime) || '';
  const g1Chips = [
    regimeRaw ? `<span class="gl-chip">区间 ${esc(cnOf(M_REGIME, regimeRaw))}</span>` : '',
    finiteOrNull(env.env_coefficient) !== null ? `<span class="gl-chip">环境系数 ${Number(env.env_coefficient).toFixed(2)}</span>` : '',
  ].filter(Boolean).join('');

  const g2 = g.gate2 || null;
  const g2Items = (g2 && Array.isArray(g2.items)) ? g2.items : [];
  const g2Warns = g2Items.filter((i) => i && i.state && i.state !== 'GREEN' && i.state !== 'UNKNOWN');
  const g2Reason = g2
    ? (g2Warns.length
      ? g2Warns.map((i) => `${i.name || i.ts_code || '—'}${i.state === 'RED' ? ' 触线' : ' 逼近'}（${num(i.price)} vs ${num(i.stop_price)}）`).join('；')
      : (g2Items.length ? `已布防 ${g2Items.length} 只持仓止损线，暂未触线` : '暂无触发持仓止损警告'))
    : '/api/p/dashboard/gates 暂不可用';
  const g2CapCls = m.zone === 'over' ? ' is-danger' : (m.zone === 'near' ? ' is-warn' : '');
  const g2Chips = `<span class="gl-chip">实际 ${m.actualPosPct === null ? '—' : `${num(m.actualPosPct)}%`}</span>`
    + `<span class="gl-chip${g2CapCls}">${m.capPct === null ? '上限 —' : `${m.capSource || '上限'} ${num(m.capPct, 0)}%`}</span>`;

  const g3 = g.gate3 || null;
  const ksActive = ks.active === true || locks.kill_switch_off === false;
  const g3Chips = [
    `<span class="gl-chip ${ksActive ? 'is-danger' : 'is-ok'}">${ksActive ? '急停触发' : '风控放行'}</span>`,
    locks.single_order_cap_ok === false ? '<span class="gl-chip is-warn">单笔超限</span>' : '',
    (g3 && g3.pool_size != null) ? `<span class="gl-chip">选股命中 ${esc(g3.pool_size)} 只</span>` : '',
  ].filter(Boolean).join('');

  return gateLampCard('市场状态', 'gate1', g.gate1 || null, g1Chips, '/api/p/dashboard/gates 暂不可用')
    + gateLampCard('仓位上限', 'gate2', g2, g2Chips, g2Reason)
    + gateLampCard('风控闸门', 'gate3', g3, g3Chips, '/api/p/dashboard/gates 暂不可用');
}

const ZONE_LABELS = { over: '超仓位上限', near: '接近上限', safe: '仓位可控' };

export function capRulerHtml(metrics) {
  const m = metrics || {};
  const actualW = m.actualPosPct ?? 0;
  const frozenW = m.frozenPosPct == null ? 0 : Math.min(m.frozenPosPct, Math.max(0, 100 - actualW));
  const availW = m.availPosPct == null ? 0 : Math.min(m.availPosPct, Math.max(0, 100 - actualW - frozenW));
  const hasCap = m.capPct !== null && m.capPct !== undefined;
  const fmtP = (v) => (v == null ? '—' : `${v.toFixed(1)}%`);
  const headroom = m.headroomPct == null ? '' : (m.headroomPct >= 0 ? `余量 ${num(m.headroomPct)}%` : `超出 ${num(Math.abs(m.headroomPct))}%`);
  const capSummary = hasCap ? `${num(m.capPct, 0)}%（${esc(m.capSource || '上限')}）` : '—';

  return `<div class="db-cap-ruler"><div class="db-cap-head"><span class="db-cap-title">仓位分布 vs 上限</span><div class="db-cap-nums">`
    + `<span class="db-pos-it"><i class="db-pos-dot is-held" aria-hidden="true"></i>已有 <b>${fmtP(m.actualPosPct)}</b></span>`
    + `<span class="db-pos-it"><i class="db-pos-dot is-frozen" aria-hidden="true"></i>冻结 <b>${fmtP(m.frozenPosPct)}</b></span>`
    + `<span class="db-pos-it"><i class="db-pos-dot is-avail" aria-hidden="true"></i>可用 <b>${fmtP(m.availPosPct)}</b></span>`
    + `<span>上限 <b>${capSummary}</b></span>${headroom ? `<span>${esc(headroom)}</span>` : ''}`
    + `<span class="db-cap-badge is-${esc(m.zone || 'empty')}">${esc(ZONE_LABELS[m.zone] || '等待账本')}</span></div></div>`
    + `<div class="db-ruler-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${actualW.toFixed(1)}">`
    + `${hasCap ? `<div class="db-ruler-safe" style="width:${m.capPct.toFixed(1)}%"></div>` : ''}`
    + `<div class="db-ruler-segs">`
    + `<div class="db-ruler-fill is-${esc(m.zone === 'empty' ? 'safe' : m.zone)}" style="width:${actualW.toFixed(1)}%" title="已有仓位 ${fmtP(m.actualPosPct)}"></div>`
    + `<div class="db-ruler-frozen" style="width:${frozenW.toFixed(1)}%" title="冻结仓位 ${fmtP(m.frozenPosPct)}"></div>`
    + `<div class="db-ruler-avail" style="width:${availW.toFixed(1)}%" title="剩余可用 ${fmtP(m.availPosPct)}"></div></div>`
    + `${hasCap ? `<div class="db-ruler-cap" style="left:${m.capPct.toFixed(1)}%" title="仓位上限 ${num(m.capPct, 0)}%"></div>` : ''}</div>`
    + `<div class="db-ruler-ticks"><span>0%</span><span>25%</span><span>50%</span><span>75%</span><span>100%</span></div></div>`;
}

export function heroHtml({ gates, dash, ledger, statusText, isErr }) {
  const g = gates || {}, d = dash || {};
  const metrics = computePositionMetrics(ledger, dash, gates);
  const states = [g.gate1?.state, g.gate2?.state, g.gate3?.state].filter(Boolean);
  const ksActive = Boolean(d.engine?.kill_switch?.active);
  const wdOverall = d.watchdog?.overall || '';

  let pulseCls = 'is-idle', pulseText = '待同步';
  if (isErr || ksActive || states.includes('RED') || wdOverall === 'ERROR') {
    pulseCls = 'is-err'; pulseText = ksActive ? '急停锁定' : '风控预警';
  } else if (metrics.zone === 'over' || states.includes('YELLOW') || wdOverall === 'WARN') {
    pulseCls = 'is-warn'; pulseText = '临近阈值';
  } else if (ledger && !ledger.__error && ledger.ok !== false) {
    pulseCls = ''; pulseText = '实时监控中';
  }
  const asofText = (ledger && !ledger.__error && ledger.ok !== false && ledger.asof) ? `更新于 ${ledger.asof}` : '—';
  const meta = metaHtml(dash);

  return `<div class="db-hero-top"><div class="db-hero-left"><span class="db-hero-title">风控三闸门</span>`
    + `<span class="db-pulse ${pulseCls}"><span class="db-pulse-dot" aria-hidden="true"></span>${esc(pulseText)}</span>${engineHtml(dash)}</div>`
    + `<div class="db-hero-right"><span class="lg-asof">${esc(asofText)}</span>`
    + `<span class="db-status${isErr ? ' is-err' : ''}">${esc(statusText || '')}</span></div></div>`
    + `${meta ? `<div class="dash-meta">${meta}</div>` : ''}`
    + `<div class="gates-strip">${gatesHtml(gates, dash, ledger)}</div>${capRulerHtml(metrics)}`;
}

const kpiCard = ({ label, tag, val, sub, valCls = '', cardGlowCls = '' }) =>
  `<div class="kpi dash-card ${cardGlowCls}"><div class="kpi-hd"><span class="k">${esc(label)}</span>`
  + `${tag ? `<span class="kpi-tag">${esc(tag)}</span>` : ''}</div>`
  + `<div class="v ${valCls}">${val}</div><div class="s ${valCls}">${sub}</div></div>`;

export function kpisHtml(ledger, dash, gates) {
  if (ledger == null) return '<p class="muted">账本加载中…（/api/ledger）</p>';
  if (ledger.__error) return `<p class="muted">账本加载失败：${esc(ledger.__error)}</p>`;
  if (ledger.ok === false) return `<p class="muted">账本不可用（mode=${esc(ledger.mode || '—')}）：${esc(ledger.error || '未返回 ok')}</p>`;
  const a = ledger.account || {};
  const ps = Array.isArray(ledger.positions) ? ledger.positions : [];
  const m = computePositionMetrics(ledger, dash, gates);
  const ex = ledger.conds_expiring || [];
  const warn = ex.length
    ? `<div class="lg-warn">⚠ 条件单即将到期 ${ex.length} 条：${ex.map((c) => `${esc(c.name || c.code || '')} ${esc(c.label || c.type || '')}（剩 ${esc(c.days_left)} 天）`).join('；')}</div>`
    : '';
  const dayCls = signCls(a.day_pnl), cumCls = signCls(a.position_pnl);
  const glowOf = (c) => (c === 'up' ? 'is-up' : (c === 'down' ? 'is-down' : ''));
  const cards = [
    { label: '总资产', tag: 'PAPER', val: num(a.total_asset), sub: `现金 ${num(a.cash)}`, cardGlowCls: 'is-accent' },
    { label: '当日盈亏', tag: '今日', val: num(a.day_pnl), sub: pct(a.day_pnl_pct), valCls: dayCls, cardGlowCls: glowOf(dayCls) },
    { label: '累计收益', tag: '持仓浮盈', val: num(a.position_pnl), sub: pct(a.position_pnl_pct), valCls: cumCls, cardGlowCls: glowOf(cumCls) },
    { label: '可用资金', tag: '现金', val: num(a.available_cash), sub: Number(a.frozen_cash) > 0 ? `冻结 ${num(a.frozen_cash)}` : '冻结 0.00' },
    { label: '持仓市值', tag: `${ps.length} 只`, val: num(a.market_value), sub: ps.length ? `持仓 ${ps.length} 只标的` : '当前空仓' },
    {
      label: '仓位占比', tag: m.capPct === null ? '仓位' : `限 ${num(m.capPct, 0)}%`,
      val: m.actualPosPct === null ? '—' : `${num(m.actualPosPct)}%`,
      sub: `现金占比 ${a.cash_ratio == null ? '—' : `${num(a.cash_ratio)}%`}${m.capPct === null ? '' : ` · 上限 ${num(m.capPct, 0)}%`}`,
      valCls: m.zone === 'over' ? 'up' : '',
    },
  ];
  return `${warn}<div class="lg-sum">${cards.map(kpiCard).join('')}</div>`;
}
