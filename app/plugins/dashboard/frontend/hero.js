// 仪表盘 · 顶部风控三闸门 Hero 条、仓位进度尺与 6 张账户核心 KPI Bento 网格（纯函数，import 期零 DOM 依赖）。

export const M_WD = { OK: '正常', WARN: '告警', ERROR: '异常' };
export const M_GATE = { GREEN: '绿·开', YELLOW: '黄·警', RED: '红·关', UNKNOWN: '—·无数据' };
export const M_REGIME = {
  BULL: '多头',
  RANGE: '震荡',
  BEAR: '空头',
  '多': '多头',
  '震荡': '震荡',
  '空': '空头',
};

export const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
));

export const finiteOrNull = (v) => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

export const num = (v, d) => {
  const n = finiteOrNull(v);
  if (n === null) return '—';
  const digits = d == null ? 2 : d;
  return n.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
};

export const pct = (v) => {
  const n = finiteOrNull(v);
  if (n === null) return '—';
  return (n > 0 ? '+' : '') + n.toFixed(2) + '%';
};

// 红涨绿跌：正 up / 负 down / 其余无色
export const signCls = (v) => {
  const n = finiteOrNull(v);
  if (n === null || n === 0) return '';
  return n > 0 ? 'up' : 'down';
};

export const cnOf = (map, v) => {
  if (v === null || v === undefined || v === '') return '—';
  const key = String(v);
  return Object.prototype.hasOwnProperty.call(map, key) ? map[key] : key;
};

export const errText = (e) => (e && e.message) || String(e);

export function normalizeStockCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.indexOf('.') >= 0 || !/^\d{6}$/.test(s)) return s;
  const head = s.charAt(0);
  if (head === '6' || head === '5') return s + '.SH';
  if (head === '4' || head === '8' || /^92\d{4}$/.test(s)) return s + '.BJ';
  if (head === '9') return s + '.SH';
  return s + '.SZ';
}

const clampPct = (v) => Math.max(0, Math.min(100, v));

export function computePositionMetrics(ledger, dash, gates) {
  const okLedger = ledger && !ledger.__error && ledger.ok !== false;
  const a = (okLedger && ledger.account) ? ledger.account : {};
  const totalAsset = okLedger ? finiteOrNull(a.total_asset) : null;
  const marketValue = okLedger ? finiteOrNull(a.market_value) : null;
  const availableCash = okLedger ? finiteOrNull(a.available_cash) : null;
  const frozenCash = okLedger ? finiteOrNull(a.frozen_cash) : null;
  const cashRatio = okLedger ? finiteOrNull(a.cash_ratio) : null;

  let actualPosPct = null;
  if (totalAsset !== null && totalAsset > 0 && marketValue !== null) {
    actualPosPct = clampPct((marketValue / totalAsset) * 100);
  } else if (cashRatio !== null) {
    actualPosPct = clampPct(100 - cashRatio);
  }
  const frozenPosPct = (totalAsset !== null && totalAsset > 0 && frozenCash !== null)
    ? clampPct((frozenCash / totalAsset) * 100)
    : null;
  let availPosPct = null;
  if (totalAsset !== null && totalAsset > 0 && availableCash !== null) {
    availPosPct = clampPct((availableCash / totalAsset) * 100);
  } else if (actualPosPct !== null) {
    availPosPct = clampPct(100 - actualPosPct - (frozenPosPct || 0));
  }

  const d = dash || {};
  const g = gates || {};
  const env = d.environment || {};
  const explicitCap = finiteOrNull(
    (d.position_cap && d.position_cap.final_pct) ?? env.position_cap_pct ?? g.position_cap_pct ?? g.cap_pct
  );
  const envCoef = finiteOrNull(env.env_coefficient);
  let capPct = null;
  let capSource = null;
  if (explicitCap !== null) {
    capPct = clampPct(explicitCap);
    capSource = '风控上限';
  } else if (envCoef !== null) {
    capPct = clampPct(envCoef * 100);
    capSource = '环境系数';
  }

  let zone = 'empty';
  if (actualPosPct !== null) {
    if (capPct !== null && actualPosPct > capPct + 0.01) zone = 'over';
    else if (capPct !== null && capPct > 0 && actualPosPct >= capPct * 0.8) zone = 'near';
    else zone = 'safe';
  }
  const headroomPct = (actualPosPct !== null && capPct !== null) ? (capPct - actualPosPct) : null;

  return {
    actualPosPct, frozenPosPct, availPosPct, capPct, capSource, availableCash, frozenCash,
    marketValue, totalAsset, cashRatio, headroomPct, zone,
  };
}

export function engineHtml(dash) {
  const d = dash || {};
  const wd = d.watchdog || {};
  const modeBadge = '<span class="mode-badge mode-badge-paper" title="本地模拟盘账本（paper）">模拟盘账本</span>';
  let wdBadge;
  if (wd.present) {
    const overall = wd.overall || '';
    const wdCls = overall === 'ERROR' ? 'ex-error' : (overall === 'WARN' ? 'ex-warn' : 'ex-running');
    wdBadge = '<span class="ex-badge ' + wdCls + '" title="看门狗健康：上次检查 '
      + esc(wd.last_check || '—') + ' · 今日告警 ' + esc(wd.alerts_today == null ? 0 : wd.alerts_today)
      + '">看门狗 ' + esc(cnOf(M_WD, overall)) + '</span>';
  } else {
    wdBadge = '<span class="ex-badge ex-stopped" title="watchdog 状态文件缺失（看门狗未运行）">看门狗 状态文件缺失</span>';
  }
  return modeBadge + wdBadge;
}

export function metaHtml(dash) {
  const meta = dash && dash.meta;
  if (!meta) return '';
  return '生产者: ' + esc(meta.producer || '') + ' @ ' + esc(meta.generated_at || '')
    + (meta.source ? ' ｜ 来源: ' + esc(meta.source) : '');
}

function gateLampCard(roleTitle, gateKey, gateObj, chipsHtml, fallbackReason) {
  const x = gateObj || {};
  const state = x.state || 'UNKNOWN';
  const asof = x.data_asof
    ? '<span class="src-tag">数据 ' + esc(x.data_asof) + (x.data_stale ? ' · 偏旧' : '') + '</span>'
    : '';
  const nameText = x.name ? (roleTitle + ' · ' + x.name) : roleTitle;
  const reason = x.reason || fallbackReason || '—';
  return '<div class="gate-lamp card g-' + esc(state) + '" data-gate-key="' + esc(gateKey) + '">'
    + '<div class="gl-head"><div class="gl-title"><span class="gl-orb" aria-hidden="true"></span>'
    + '<span class="gl-name">' + esc(nameText) + asof + '</span></div>'
    + '<span class="gl-state">' + esc(M_GATE[state] || state) + '</span></div>'
    + (chipsHtml ? '<div class="gl-chips">' + chipsHtml + '</div>' : '')
    + '<div class="gl-reason">' + esc(reason) + '</div></div>';
}

export function gatesHtml(gates, dash, ledger) {
  const g = gates || {};
  const d = dash || {};
  const env = d.environment || {};
  const ks = (d.engine && d.engine.kill_switch) || {};
  const locks = d.risk_locks || {};
  const metrics = computePositionMetrics(ledger, dash, gates);

  const g1 = g.gate1 || null;
  const regimeRaw = env.market_regime || (d.position_cap && d.position_cap.regime) || '';
  const regimeCn = cnOf(M_REGIME, regimeRaw);
  const g1Chips = [
    regimeRaw ? '<span class="gl-chip">区间 ' + esc(regimeCn) + '</span>' : '',
    finiteOrNull(env.env_coefficient) !== null
      ? '<span class="gl-chip">环境系数 ' + Number(env.env_coefficient).toFixed(2) + '</span>' : '',
  ].filter(Boolean).join('');

  const g2 = g.gate2 || null;
  const g2Items = (g2 && Array.isArray(g2.items)) ? g2.items : [];
  const g2Warns = g2Items.filter((i) => i && i.state && i.state !== 'GREEN' && i.state !== 'UNKNOWN');
  const g2Reason = g2
    ? (g2Warns.length
      ? g2Warns.map((i) => (i.name || i.ts_code || '—') + (i.state === 'RED' ? ' 触线' : ' 逼近')
        + '（' + num(i.price) + ' vs ' + num(i.stop_price) + '）').join('；')
      : (g2Items.length ? '已布防 ' + g2Items.length + ' 只持仓止损线，暂未触线' : '暂无触发持仓止损警告'))
    : '/api/p/dashboard/gates 暂不可用';
  const g2Chips = [
    '<span class="gl-chip">实际 ' + (metrics.actualPosPct === null ? '—' : num(metrics.actualPosPct) + '%') + '</span>',
    '<span class="gl-chip' + (metrics.zone === 'over' ? ' is-danger' : (metrics.zone === 'near' ? ' is-warn' : '')) + '">'
      + (metrics.capPct === null ? '上限 —' : (metrics.capSource || '上限') + ' ' + num(metrics.capPct, 0) + '%')
      + '</span>',
  ].join('');

  const g3 = g.gate3 || null;
  const ksActive = ks.active === true || locks.kill_switch_off === false;
  const g3Chips = [
    '<span class="gl-chip ' + (ksActive ? 'is-danger' : 'is-ok') + '">' + (ksActive ? '急停触发' : '风控放行') + '</span>',
    locks.single_order_cap_ok === false ? '<span class="gl-chip is-warn">单笔超限</span>' : '',
    (g3 && g3.pool_size != null) ? '<span class="gl-chip">选股命中 ' + esc(g3.pool_size) + ' 只</span>' : '',
  ].filter(Boolean).join('');

  return gateLampCard('市场状态', 'gate1', g1, g1Chips, '/api/p/dashboard/gates 暂不可用')
    + gateLampCard('仓位上限', 'gate2', g2, g2Chips, g2Reason)
    + gateLampCard('风控闸门', 'gate3', g3, g3Chips, '/api/p/dashboard/gates 暂不可用');
}

export function capRulerHtml(metrics) {
  const m = metrics || {};
  const actualW = m.actualPosPct === null ? 0 : m.actualPosPct;
  const frozenW = m.frozenPosPct === null ? 0 : Math.min(m.frozenPosPct, Math.max(0, 100 - actualW));
  const availW = m.availPosPct === null ? 0 : Math.min(m.availPosPct, Math.max(0, 100 - actualW - frozenW));
  const hasCap = m.capPct !== null;
  const zoneLabel = m.zone === 'over'
    ? '超仓位上限'
    : (m.zone === 'near' ? '接近上限' : (m.zone === 'safe' ? '仓位可控' : '等待账本'));
  const capSummary = hasCap ? (num(m.capPct, 0) + '%（' + esc(m.capSource || '上限') + '）') : '—';
  const headroomText = m.headroomPct === null
    ? ''
    : (m.headroomPct >= 0 ? '余量 ' + num(m.headroomPct) + '%' : '超出 ' + num(Math.abs(m.headroomPct)) + '%');
  const fmtP = (v) => (v === null || v === undefined ? '—' : v.toFixed(1) + '%');

  return '<div class="db-cap-ruler">'
    + '<div class="db-cap-head"><span class="db-cap-title">仓位分布 vs 上限</span>'
    + '<div class="db-cap-nums">'
    + '<span class="db-pos-it"><i class="db-pos-dot is-held" aria-hidden="true"></i>已有 <b>' + fmtP(m.actualPosPct) + '</b></span>'
    + '<span class="db-pos-it"><i class="db-pos-dot is-frozen" aria-hidden="true"></i>冻结 <b>' + fmtP(m.frozenPosPct) + '</b></span>'
    + '<span class="db-pos-it"><i class="db-pos-dot is-avail" aria-hidden="true"></i>可用 <b>' + fmtP(m.availPosPct) + '</b></span>'
    + '<span>上限 <b>' + capSummary + '</b></span>'
    + (headroomText ? '<span>' + esc(headroomText) + '</span>' : '')
    + '<span class="db-cap-badge is-' + esc(m.zone || 'empty') + '">' + esc(zoneLabel) + '</span>'
    + '</div></div>'
    + '<div class="db-ruler-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'
    + actualW.toFixed(1) + '">'
    + (hasCap ? '<div class="db-ruler-safe" style="width:' + m.capPct.toFixed(1) + '%"></div>' : '')
    + '<div class="db-ruler-segs">'
    + '<div class="db-ruler-fill is-' + esc(m.zone === 'empty' ? 'safe' : m.zone) + '" style="width:'
    + actualW.toFixed(1) + '%" title="已有仓位 ' + fmtP(m.actualPosPct) + '"></div>'
    + '<div class="db-ruler-frozen" style="width:' + frozenW.toFixed(1) + '%" title="冻结仓位 '
    + fmtP(m.frozenPosPct) + '"></div>'
    + '<div class="db-ruler-avail" style="width:' + availW.toFixed(1) + '%" title="剩余可用 '
    + fmtP(m.availPosPct) + '"></div>'
    + '</div>'
    + (hasCap ? '<div class="db-ruler-cap" style="left:' + m.capPct.toFixed(1) + '%" title="仓位上限 '
      + num(m.capPct, 0) + '%"></div>' : '')
    + '</div>'
    + '<div class="db-ruler-ticks"><span>0%</span><span>25%</span><span>50%</span><span>75%</span><span>100%</span></div>'
    + '</div>';
}

export function heroHtml({ gates, dash, ledger, statusText, isErr }) {
  const g = gates || {};
  const d = dash || {};
  const metrics = computePositionMetrics(ledger, dash, gates);
  const states = [g.gate1 && g.gate1.state, g.gate2 && g.gate2.state, g.gate3 && g.gate3.state].filter(Boolean);
  const ksActive = Boolean(d.engine && d.engine.kill_switch && d.engine.kill_switch.active);
  const wdOverall = (d.watchdog && d.watchdog.overall) || '';

  let pulseCls = 'is-idle';
  let pulseText = '待同步';
  if (isErr || ksActive || states.includes('RED') || wdOverall === 'ERROR') {
    pulseCls = 'is-err';
    pulseText = ksActive ? '急停锁定' : '风控预警';
  } else if (metrics.zone === 'over' || states.includes('YELLOW') || wdOverall === 'WARN') {
    pulseCls = 'is-warn';
    pulseText = '临近阈值';
  } else if (ledger && !ledger.__error && ledger.ok !== false) {
    pulseCls = '';
    pulseText = '实时监控中';
  }

  const lg = ledger;
  const asofText = (lg && !lg.__error && lg.ok !== false && lg.asof) ? ('更新于 ' + lg.asof) : '—';
  const meta = metaHtml(dash);

  return '<div class="db-hero-top">'
    + '<div class="db-hero-left">'
    + '<span class="db-hero-title">风控三闸门</span>'
    + '<span class="db-pulse ' + pulseCls + '"><span class="db-pulse-dot" aria-hidden="true"></span>'
    + esc(pulseText) + '</span>'
    + engineHtml(dash)
    + '</div>'
    + '<div class="db-hero-right">'
    + '<span class="lg-asof">' + esc(asofText) + '</span>'
    + '<span class="db-status' + (isErr ? ' is-err' : '') + '">' + esc(statusText || '') + '</span>'
    + '</div></div>'
    + (meta ? '<div class="dash-meta">' + meta + '</div>' : '')
    + '<div class="gates-strip">' + gatesHtml(gates, dash, ledger) + '</div>'
    + capRulerHtml(metrics);
}

function kpiCard({ label, tag, val, sub, valCls, cardGlowCls }) {
  return '<div class="kpi dash-card ' + (cardGlowCls || '') + '">'
    + '<div class="kpi-hd"><span class="k">' + esc(label) + '</span>'
    + (tag ? '<span class="kpi-tag">' + esc(tag) + '</span>' : '') + '</div>'
    + '<div class="v ' + (valCls || '') + '">' + val + '</div>'
    + '<div class="s ' + (valCls || '') + '">' + sub + '</div></div>';
}

export function kpisHtml(ledger, dash, gates) {
  if (ledger === null || ledger === undefined) return '<p class="muted">账本加载中…（/api/ledger）</p>';
  if (ledger.__error) return '<p class="muted">账本加载失败：' + esc(ledger.__error) + '</p>';
  if (ledger.ok === false) {
    return '<p class="muted">账本不可用（mode=' + esc(ledger.mode || '—') + '）：'
      + esc(ledger.error || '未返回 ok') + '</p>';
  }
  const a = ledger.account || {};
  const ps = Array.isArray(ledger.positions) ? ledger.positions : [];
  const m = computePositionMetrics(ledger, dash, gates);
  const ex = ledger.conds_expiring || [];
  const warn = ex.length
    ? '<div class="lg-warn">⚠ 条件单即将到期 ' + ex.length + ' 条：' + ex.map((c) => (
      esc(c.name || c.code || '') + ' ' + esc(c.label || c.type || '') + '（剩 ' + esc(c.days_left) + ' 天）'
    )).join('；') + '</div>'
    : '';

  const dayCls = signCls(a.day_pnl);
  const cumCls = signCls(a.position_pnl);
  const glowOf = (c) => (c === 'up' ? 'is-up' : (c === 'down' ? 'is-down' : ''));
  const posRatioText = m.actualPosPct === null ? '—' : (num(m.actualPosPct) + '%');
  const posSub = '现金占比 ' + (a.cash_ratio == null ? '—' : num(a.cash_ratio) + '%')
    + (m.capPct === null ? '' : ' · 上限 ' + num(m.capPct, 0) + '%');

  return warn + '<div class="lg-sum">'
    + kpiCard({
      label: '总资产', tag: 'PAPER', val: num(a.total_asset),
      sub: '现金 ' + num(a.cash), cardGlowCls: 'is-accent',
    })
    + kpiCard({
      label: '当日盈亏', tag: '今日', val: num(a.day_pnl),
      sub: pct(a.day_pnl_pct), valCls: dayCls, cardGlowCls: glowOf(dayCls),
    })
    + kpiCard({
      label: '累计收益', tag: '持仓浮盈', val: num(a.position_pnl),
      sub: pct(a.position_pnl_pct), valCls: cumCls, cardGlowCls: glowOf(cumCls),
    })
    + kpiCard({
      label: '可用资金', tag: '现金', val: num(a.available_cash),
      sub: Number(a.frozen_cash) > 0 ? ('冻结 ' + num(a.frozen_cash)) : '冻结 0.00',
    })
    + kpiCard({
      label: '持仓市值', tag: ps.length + ' 只', val: num(a.market_value),
      sub: ps.length ? ('持仓 ' + ps.length + ' 只标的') : '当前空仓',
    })
    + kpiCard({
      label: '仓位占比', tag: m.capPct === null ? '仓位' : '限 ' + num(m.capPct, 0) + '%',
      val: posRatioText, sub: posSub,
      valCls: m.zone === 'over' ? 'up' : '',
    })
    + '</div>';
}
