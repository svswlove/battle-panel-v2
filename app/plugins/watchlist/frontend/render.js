// 自选池分组体检摘要条、6 列高信号列表、关键防线与 v6 体检胶囊渲染
import { esc, code6, num, pct, signCls, DOT_CLS, LV_CN, MOD } from './css.js';

const REGIME_ORD = { '多': 4, '偏多': 3, '偏空': 2, '空': 1 };
const WAVE_PILL = { 1: { cls: 'good', txt: '1波建仓' }, 2: { cls: 'core', txt: '2波鱼身' }, 3: { cls: 'warn', txt: '3波鱼尾' } };
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']);

export const FILTER_LABELS = { bad: '红灯', buy: '买点', near: '近防线', core: 'S/A核心' };

export const hintOf = (code) => {
  const c6 = code6(code);
  return (c6 && MOD.hints && MOD.hints.map && MOD.hints.map[c6]) || null;
};
export const isRiskHit = (hit) => !!(hit && Array.isArray(hit[2]) && hit[2].some((a) => a && a[0] === 'bad'));
export const isStealthDist = (it) => !!(it && it.risk_badge && it.risk_badge.stealth_dist);
export const isCoreHit = (hit) => !!hit && (hit[6] === 'S' || hit[6] === 'A' || hit[9] === 'core');

export function stealthTip(it) {
  if (!isStealthDist(it)) return '';
  const rb = it.risk_badge;
  const fp = (v) => (v != null && isFinite(Number(v)) ? Math.round(Number(v) * 100) + '%' : '—');
  return '5m暗中派发（近5日Smart-Money Q分位 ' + fp(rb.sm_q_pct) + '，均价上方占比分位 ' + fp(rb.vwap_pct) + '）';
}

export function isNearLevel(S, code) {
  const lv = S.levels[code] || S.levels[code6(code)];
  return !!(lv && lv.distance_pct != null && isFinite(Number(lv.distance_pct))
    && (lv.effective === false || Math.abs(Number(lv.distance_pct)) <= 2));
}

export function buildHintChips(hit, maxCount = 4) {
  if (!hit) return { hasData: false, hasBad: false, chips: [] };
  const alerts = Array.isArray(hit[2]) ? hit[2] : [];
  const hasBad = alerts.some((a) => a && a[0] === 'bad');
  const chips = [];
  const push = (cls, txt) => { if (txt && chips.length < maxCount) chips.push({ cls, txt }); };
  for (const a of alerts) if (a && a[0] === 'bad') push('bad', a[1]);
  for (const a of alerts) if (a && a[0] !== 'bad') push('warn', a[1]);
  const wp = WAVE_PILL[Number(hit[1] || 0)];
  if (wp) push(wp.cls, wp.txt);
  if (!hasBad && Array.isArray(hit[3])) {
    for (const hl of hit[3]) push(CORE_HIGHLIGHTS.has(hl) ? 'core' : 'good', hl);
  }
  return { hasData: true, hasBad, chips };
}

export function hintTip(hit) {
  if (!hit) return '暂无 v6 体检数据';
  const parts = [];
  if (hit[4]) parts.push(hit[4]);
  if (hit[7] != null && isFinite(Number(hit[7]))) {
    parts.push('板块核心分 ' + Number(hit[7]).toFixed(1) + (hit[8] ? '（板块第' + hit[8] + '名）' : ''));
  }
  return parts.join('｜') || '平稳观察';
}

export function klineAttrs(it) {
  return 'data-role="kline" data-open-kline="' + esc(it.code) + '" data-open-name="' + esc(it.name || '')
    + '" data-code="' + esc(it.code) + '" data-name="' + esc(it.name) + '"';
}

export function sectorLinksHtml(l2, tc, emptyHtml = '') {
  const mk = (code, name, tip, text) => '<span class="wl-sec-link" data-role="sector" data-open-amv="' + esc(code || '')
    + '" data-open-name="' + esc(name) + '" data-code="' + esc(code || '') + '" data-name="' + esc(name)
    + '" title="' + esc(tip) + '">' + esc(text) + '</span>';
  const base = l2 && l2.name ? mk(l2.code, l2.name, '点开板块详情：' + l2.name, l2.name) : emptyHtml;
  if (!tc || !tc.name || tc.name === (l2 && l2.name)) return base;
  const tip = (tc.is_implicit ? '隐性认领主线' : '市场定价实跟主线') + '：' + tc.name
    + '（20日相关 ' + (tc.ew20 != null ? tc.ew20 : '—') + (tc.driver_name ? ' · 联动 ' + tc.driver_name : '') + '）';
  return base + ' ' + mk(tc.code, tc.name, tip, (tc.is_implicit ? '隐性·' : '实跟·') + tc.name);
}

export function filterGroupItems(S, items, isSec) {
  if (isSec || !S.filter) return items;
  const f = S.filter;
  return items.filter((it) => {
    const hit = hintOf(it.code);
    if (f === 'bad') return isRiskHit(hit) || isStealthDist(it);
    if (f === 'buy') return (it.badges || []).length > 0;
    if (f === 'near') return isNearLevel(S, it.code);
    if (f === 'core') return isCoreHit(hit);
    return true;
  });
}

export function summaryBarHtml(S, items, isSec) {
  if (isSec || !items.length) return '';
  let nBad = 0, nBuy = 0, nNear = 0, nCore = 0;
  for (const it of items) {
    const hit = hintOf(it.code);
    if (isRiskHit(hit) || isStealthDist(it)) nBad += 1;
    if ((it.badges || []).length > 0) nBuy += 1;
    if (isNearLevel(S, it.code)) nNear += 1;
    if (isCoreHit(hit)) nCore += 1;
  }
  const pill = (key, cls, label, count) => {
    const on = key ? (S.filter === key) : !S.filter;
    return '<button type="button" class="wl-sum-pill ' + cls + (on ? ' is-on' : '') + (key && !count ? ' is-zero' : '')
      + '" data-filter="' + key + '" aria-pressed="' + String(on) + '">' + label + ' <b>' + count + '</b></button>';
  };
  const asof = MOD.hints && MOD.hints.asof
    ? '<span class="wl-sum-asof" title="v6 打分与体检收盘口径">v6口径 ' + esc(MOD.hints.asof) + '</span>' : '';
  return pill('', '', '本组', items.length) + '<span class="wl-sum-sep" aria-hidden="true">｜</span>'
    + pill('bad', 'is-bad', '🔴 红灯', nBad) + pill('buy', 'is-buy', '⚡ 买点', nBuy)
    + pill('near', 'is-near', '🛡 近防线', nNear) + pill('core', 'is-core', '⭐ S/A核心', nCore) + asof;
}

export function buildLevelIndex(payload) {
  const out = {};
  for (const row of (payload && payload.items) || []) {
    const lvs = (row.key_levels || []).filter((k) => k && k.distance_pct != null && isFinite(Number(k.distance_pct)));
    if (!lvs.length) continue;
    const eff = lvs.filter((k) => k.effective !== false);
    const near = (eff.length ? eff : lvs).reduce((a, b) => (Math.abs(Number(b.distance_pct)) <= Math.abs(Number(a.distance_pct)) ? b : a));
    if (row.code) out[row.code] = near;
    const bare = code6(row.code);
    if (bare && !out[bare]) out[bare] = near;
  }
  return out;
}

export function sortedGroupItems(S, items, isSec) {
  if (!S.sort || S.sort.key === 'order') return items;
  const k = S.sort.key, mul = S.sort.dir === 'asc' ? 1 : -1;
  const valOf = (it) => {
    if (k === 'chg') return isSec ? it.pct : (it.quote || {}).change_pct;
    if (k === 'regime') return REGIME_ORD[it.regime] || 0;
    if (k === 'score' || k === 'hint_tier') {
      const hit = hintOf(it.code);
      if (k === 'score') return (hit && hit[5] != null) ? Number(hit[5]) : null;
      return (hit && hit[0] != null) ? Number(hit[0]) * 1000 + (hit[5] != null ? Number(hit[5]) : 0) : null;
    }
    if (k === 'lv') {
      const lv = S.levels[it.code] || S.levels[code6(it.code)];
      if (!lv || lv.distance_pct == null) return null;
      const absD = Math.abs(Number(lv.distance_pct));
      return lv.effective === false ? (-1000 + absD) : absD;
    }
    return it.order;
  };
  return items.slice().sort((a, b) => {
    const va = valOf(a), vb = valOf(b);
    const na = va == null || !isFinite(Number(va)), nb = vb == null || !isFinite(Number(vb));
    return na && nb ? 0 : na ? 1 : nb ? -1 : (Number(va) - Number(vb)) * mul;
  });
}

function listStockRowHtml(S, it, idx) {
  const q = it.quote || {}, sec = it.sector || {}, hit = hintOf(it.code);
  const { hasData, hasBad, chips } = buildHintChips(hit, 4);
  const badges = (it.badges || []).slice(0, 2).map((b) => '<span class="wl-bd" title="' + esc((b && b.desc) || '') + '">' + esc(b && b.label) + '</span>').join('');
  const scVal = (hit && hit[5] != null && isFinite(Number(hit[5]))) ? Number(hit[5]).toFixed(1) : '';
  const scGrade = (hit && hit[6]) ? String(hit[6]) : '';
  const scTop = scVal
    ? '<div class="wl-sc-top"><span class="wl-sc-val">' + esc(scVal) + '</span>' + (scGrade ? '<i class="wl-dsg g-' + esc(scGrade) + '">' + esc(scGrade) + '</i>' : '') + '</div>'
    : '<div class="wl-sc-top"><span class="wl-hint-calm">—</span></div>';
  const secRank = (hit && hit[8] != null && Number(hit[8]) > 0)
    ? '<span class="wl-sec-rk" title="板块核心排名第 ' + esc(String(hit[8])) + ' 名">#' + esc(String(hit[8])) + '</span>' : '';
  const scoreCol = '<div class="wl-sc-cell">' + scTop + '<div class="wl-sc-sec">'
    + sectorLinksHtml(sec.l2, sec.true_cluster, '<span class="wl-hint-calm">—</span>') + secRank + '</div></div>';

  const stealth = isStealthDist(it), rowHasBad = hasBad || stealth;
  const allChips = stealth ? [{ cls: 'bad', txt: '5m暗中派发' }].concat(chips.slice(0, 3)) : chips;
  const tipStr = [stealth ? stealthTip(it) : '', hasData ? hintTip(hit) : ''].filter(Boolean).join('｜');
  const hintsCol = (hasData || stealth)
    ? (allChips.length ? '<div class="wl-hints" title="' + esc(tipStr) + '">' + allChips.map((c) => '<span class="wl-htag ' + c.cls + '">' + esc(c.txt) + '</span>').join('') + '</div>'
      : '<span class="wl-hint-calm" title="' + esc(tipStr) + '">平稳观察</span>')
    : '<span class="wl-hint-calm">—</span>';

  const lv = S.levels[it.code] || S.levels[code6(it.code)];
  let lvCell = '<span class="wl-list-lv is-calm">—</span>';
  if (lv && lv.distance_pct != null && isFinite(Number(lv.distance_pct))) {
    const d = Number(lv.distance_pct), broken = lv.effective === false;
    const lvCls = broken ? 'is-broken' : (Math.abs(d) <= 2 ? 'is-near' : 'is-calm');
    const mark = broken ? '·已破' : '';
    const lvTip = (LV_CN[lv.level_type] || lv.level_type || '关键位') + ' ' + num(lv.price, 2) + mark;
    lvCell = '<span class="wl-list-lv ' + lvCls + '" title="' + esc(lvTip) + '"><span>' + esc(LV_CN[lv.level_type] || lv.level_type || '—') + mark + '</span><span>' + (d >= 0 ? '+' : '') + d.toFixed(2) + '%</span></span>';
  }
  const ka = klineAttrs(it), qsrc = (S.mode === 'live' && it.quote_source === 'live') ? '实时（tick_feed）' : '收盘';
  return '<tr class="wl-tr' + (rowHasBad ? ' is-risk' : '') + '" draggable="true" data-code="' + esc(it.code) + '" data-kind="stock" data-group="' + esc(it.group || '') + '">'
    + '<td><div class="wl-stk-cell"><div class="wl-stk-top"><span class="wl-nm is-link" ' + ka + '>' + esc(it.name || code6(it.code)) + '</span>' + badges + '</div>'
    + '<div class="wl-stk-sub"><span class="wl-cd is-link" ' + ka + '>' + esc(code6(it.code)) + '</span></div></div></td>'
    + '<td class="n"><div class="wl-px-cell" title="' + qsrc + '"><span class="wl-px-main">' + num(q.price, 2) + '</span><span class="wl-px-chg ' + signCls(q.change_pct) + '">' + pct(q.change_pct) + '</span></div></td>'
    + '<td>' + scoreCol + '</td><td class="wl-col-hints">' + hintsCol + '</td><td class="n">' + lvCell + '</td>'
    + '<td class="wl-list-act"><div class="wl-act-box"><span class="wl-ord" title="拖拽可改序或拖到分组标签换组">' + (idx + 1)
    + '</span><button type="button" class="wl-x" data-role="remove" data-code="' + esc(it.code) + '" title="从当前分组移出">✕</button></div></td></tr>';
}

function listSectorRowHtml(it, idx) {
  const rg = it.regime || '', rcls = rg === '多' ? ' is-bull' : (rg === '空' ? ' is-bear' : ''), dot = DOT_CLS[rg] || 'dot-flat';
  return '<tr class="wl-tr is-sec" draggable="true" data-code="' + esc(it.code) + '" data-kind="sector" data-level="' + esc(it.level || 'L2') + '" data-group="' + esc(it.group || '') + '">'
    + '<td class="wl-ord">' + (idx + 1) + '</td>'
    + '<td><span class="wl-nm is-link" data-role="sector" data-open-amv="' + esc(it.code) + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code) + '" data-name="' + esc(it.name) + '">' + esc(it.name || it.code) + '</span></td>'
    + '<td>' + (it.level ? '<span class="wl-chip">' + esc(it.level) + '</span>' : '—') + '</td>'
    + '<td><span class="wl-chip' + rcls + '"><i class="wl-dot ' + dot + '"></i>' + esc(rg || '—') + '</span></td>'
    + '<td class="n"><span class="' + signCls(it.pct) + '">' + pct(it.pct) + '</span></td>'
    + '<td class="n"><span class="wl-list-lv">' + esc(it.quote_date || '—') + '</span></td>'
    + '<td class="wl-list-act"><button type="button" class="wl-x" data-role="remove" data-code="' + esc(it.code) + '" title="从当前分组移出">✕</button></td></tr>';
}

export function listTableHtml(S, items, isSec) {
  const th = (label, key, cls, tip) => {
    const on = S.sort && S.sort.key === key, arr = on ? (S.sort.dir === 'asc' ? ' ↑' : ' ↓') : '';
    return '<th class="' + (cls || '') + (key ? ' is-sort' : '') + (on ? ' is-on' : '') + '"'
      + (key ? ' data-sort="' + key + '"' : '') + (tip ? ' title="' + esc(tip) + '"' : '') + '>' + label + arr + '</th>';
  };
  const ordered = sortedGroupItems(S, items, isSec);
  const head = isSec
    ? th('#', 'order') + th('板块') + th('层级') + th('多空', 'regime') + th('涨幅', 'chg', 'n') + th('日期', '', 'n') + '<th></th>'
    : th('标的', '', '', '名称为主 + 今日买点短标 + 6位代码')
      + th('现价 / 涨跌%', 'chg', 'n', '点击按涨跌幅排序')
      + th('v6打分 & 板块位', 'score', '', '点击按 v6 通用打分排序；次行点击板块名开板块详情')
      + th('体检与要点提示', 'hint_tier', 'wl-col-hints', '点击按清爽度/风险等级排序（与选股页同源）')
      + th('关键防线', 'lv', 'n', '首次点击升序：已破与 ≤2% 临近防线置顶')
      + th('#', 'order', 'n', '点击恢复手动拖拽序');
  const rows = ordered.map((it, idx) => (isSec ? listSectorRowHtml(it, idx) : listStockRowHtml(S, it, idx))).join('');
  return '<div class="wl-list-wrap"><table class="wl-list-tbl"><thead><tr>' + head + '</tr></thead><tbody>' + rows + '</tbody></table></div>';
}

export function sectorCardHtml(it) {
  const rg = it.regime || '', rcls = rg === '多' ? ' is-bull' : (rg === '空' ? ' is-bear' : ''), dot = DOT_CLS[rg] || 'dot-flat';
  return '<div class="wl-wc is-sec" draggable="true" data-code="' + esc(it.code) + '" data-kind="sector" data-level="' + esc(it.level || 'L2')
    + '" data-group="' + esc(it.group || '') + '" title="拖拽可改顺序 / 拖到其它同类型分组换组 · 点名称开板块详情">'
    + '<div class="wl-wc-hd"><span class="wl-nm is-link" data-role="sector" data-open-amv="' + esc(it.code)
    + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code) + '" data-name="' + esc(it.name)
    + '" title="点开板块详情">' + esc(it.name || it.code) + '</span>'
    + '<span class="wl-chip' + rcls + '" title="板块多空（AMV 双轨）"><i class="wl-dot ' + dot + '"></i>' + esc(rg || '—') + '</span>'
    + (it.level ? '<span class="wl-chip">' + esc(it.level) + '</span>' : '')
    + '<button type="button" class="wl-x" data-role="remove" data-code="' + esc(it.code) + '" title="从当前分组移出">✕</button></div>'
    + '<div class="wl-chart-box"><svg class="wl-main" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true"></svg>'
    + '<div class="wl-kv2" data-kv="0">涨幅 <b class="' + signCls(it.pct) + '">' + pct(it.pct) + '</b></div>'
    + '<svg class="wl-sub" viewBox="0 0 100 20" preserveAspectRatio="none" aria-hidden="true"></svg>'
    + '<div class="wl-kv2" data-kv="1">AMV <b>—</b></div></div></div>';
}

export const isMmddGroup = (g) => !!g && g.kind === 'stock' && /^\d{4}$/.test(String(g.name || '').trim());

export function groupBarHtml(S, groupsOf) {
  const mk = (g) => {
    const isDefault = g.id === 'stock_default' || g.id === 'sector_default', isHoldings = g.id === 'stock_holdings', isLocked = isDefault || isHoldings;
    const tip = isHoldings ? '内置持仓池（不可改名/删除）· 直连真实账本、K 线 B/S 点与每日复盘'
      : (isDefault ? '默认自选（包含所有自建分组及未分组自选，不可改名/删除）· 拖卡片到此处移出当前自建组'
        : '双击改名 · 右键或长按删除 · 拖卡片到此处换组 · 拖动标签可调顺序');
    return '<span class="wl-group' + (g.id === S.group ? ' is-on' : '') + '" data-gid="' + esc(g.id)
      + '" draggable="true" data-gkind="' + esc(g.kind) + '" data-gname="' + esc(g.name)
      + '" data-gdefault="' + (isLocked ? '1' : '0') + '" title="' + esc(tip) + '">'
      + esc(g.name) + '<span class="wl-gn">' + (Number(g.count) || 0) + '</span>'
      + (isLocked ? '' : '<span class="wl-gx" data-act="gdel" title="删除分组">✕</span>') + '</span>';
  };
  const gs = groupsOf();
  return gs.filter((g) => g.kind === 'stock' && !isMmddGroup(g)).map(mk).join('')
    + '<button type="button" class="wl-gadd" data-act="gadd" title="新建个股分组">＋</button><span class="wl-gsep"></span>'
    + gs.filter((g) => g.kind === 'sector').map(mk).join('');
}
