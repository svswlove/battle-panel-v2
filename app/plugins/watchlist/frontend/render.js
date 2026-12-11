// ============================================================================
// 职责：自选池分组体检摘要条、6 列高信号列表、关键防线与 v6 体检胶囊渲染
// 设计初心：先做减法去噪（移除主力净额/5日背离/旧四态），再立主次分层，
//           与选股页同源消费 /api/p/score/hints_map 10 字段，不重算打分。
// 数据源与口径：focus_levels（经 buildLevelIndex + LV_CN 中文映射）、
//               /api/p/score/hints_map（MOD.hints.map[code6]）、/api/p/watchlist/enriched。
// 上下游调用：由 ../frontend.js 导入；依赖 ./css.js 的格式化与缓存常量。
// ============================================================================
import { esc, code6, num, pct, signCls, DOT_CLS, LV_CN, MOD } from './css.js';

const REGIME_ORD = { '多': 4, '偏多': 3, '偏空': 2, '空': 1 };

const WAVE_PILL = {
  1: { cls: 'good', txt: '1波建仓' },
  2: { cls: 'core', txt: '2波鱼身' },
  3: { cls: 'warn', txt: '3波鱼尾' },
};
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']);

export const FILTER_LABELS = {
  bad: '红灯',
  buy: '买点',
  near: '近防线',
  core: 'S/A核心',
};

export function hintOf(code) {
  const c6 = code6(code);
  if (!c6 || !MOD.hints || !MOD.hints.map) return null;
  return MOD.hints.map[c6] || null;
}

export function isRiskHit(hit) {
  if (!hit || !Array.isArray(hit[2])) return false;
  return hit[2].some((a) => a && a[0] === 'bad');
}

export function isStealthDist(it) {
  return !!(it && it.risk_badge && it.risk_badge.stealth_dist);
}

export function stealthTip(it) {
  if (!isStealthDist(it)) return '';
  const rb = it.risk_badge;
  const sp = rb.sm_q_pct != null && isFinite(Number(rb.sm_q_pct)) ? Math.round(Number(rb.sm_q_pct) * 100) + '%' : '—';
  const vp = rb.vwap_pct != null && isFinite(Number(rb.vwap_pct)) ? Math.round(Number(rb.vwap_pct) * 100) + '%' : '—';
  return '5m暗中派发（近5日Smart-Money Q分位 ' + sp + '，均价上方占比分位 ' + vp + '）';
}

export function isCoreHit(hit) {
  if (!hit) return false;
  const g = hit[6];
  const pinch = hit[9];
  return g === 'S' || g === 'A' || pinch === 'core';
}

export function isNearLevel(S, code) {
  const lv = S.levels[code] || S.levels[code6(code)];
  if (!lv || lv.distance_pct == null || !isFinite(Number(lv.distance_pct))) return false;
  return lv.effective === false || Math.abs(Number(lv.distance_pct)) <= 2;
}

export function buildHintChips(hit, maxCount) {
  if (!hit) return { hasData: false, hasBad: false, chips: [] };
  const limit = maxCount || 4;
  const alerts = Array.isArray(hit[2]) ? hit[2] : [];
  const wave = Number(hit[1] || 0);
  const highs = Array.isArray(hit[3]) ? hit[3] : [];
  const hasBad = alerts.some((a) => a && a[0] === 'bad');
  const chips = [];
  for (const a of alerts) {
    if (chips.length >= limit) break;
    if (a && a[0] === 'bad' && a[1]) chips.push({ cls: 'bad', txt: a[1] });
  }
  for (const a of alerts) {
    if (chips.length >= limit) break;
    if (a && a[0] !== 'bad' && a[1]) chips.push({ cls: 'warn', txt: a[1] });
  }
  if (wave && WAVE_PILL[wave] && chips.length < limit) {
    chips.push(WAVE_PILL[wave]);
  }
  if (!hasBad) {
    for (const hl of highs) {
      if (chips.length >= limit) break;
      if (hl) chips.push({ cls: CORE_HIGHLIGHTS.has(hl) ? 'core' : 'good', txt: hl });
    }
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
    const zero = key && count === 0 ? ' is-zero' : '';
    return '<button type="button" class="wl-sum-pill ' + cls + (on ? ' is-on' : '') + zero
      + '" data-filter="' + key + '" aria-pressed="' + String(on) + '">'
      + label + ' <b>' + count + '</b></button>';
  };
  const asof = MOD.hints && MOD.hints.asof
    ? '<span class="wl-sum-asof" title="v6 打分与体检收盘口径">v6口径 ' + esc(MOD.hints.asof) + '</span>'
    : '';
  return pill('', '', '本组', items.length)
    + '<span class="wl-sum-sep" aria-hidden="true">｜</span>'
    + pill('bad', 'is-bad', '🔴 红灯', nBad)
    + pill('buy', 'is-buy', '⚡ 买点', nBuy)
    + pill('near', 'is-near', '🛡 近防线', nNear)
    + pill('core', 'is-core', '⭐ S/A核心', nCore)
    + asof;
}

export function buildLevelIndex(payload) {
  const out = {};
  for (const row of (payload && payload.items) || []) {
    const lvs = (row.key_levels || []).filter((k) => k && k.distance_pct != null && isFinite(Number(k.distance_pct)));
    if (!lvs.length) continue;
    const eff = lvs.filter((k) => k.effective !== false);
    const pool = eff.length ? eff : lvs;
    let near = pool[0];
    for (const k of pool) {
      if (Math.abs(Number(k.distance_pct)) <= Math.abs(Number(near.distance_pct))) near = k;
    }
    if (row.code) out[row.code] = near;
    const bare = code6(row.code);
    if (bare && !out[bare]) out[bare] = near;
  }
  return out;
}

export function levelHtml(S, code) {
  const lv = S.levels[code] || S.levels[code6(code)];
  if (!lv) return '<div class="wl-lvrow" title="最近关键防线（focus_levels，只读）">防线 <b>—</b></div>';
  const d = Number(lv.distance_pct);
  const broken = lv.effective === false;
  const near = !broken && Math.abs(d) <= 2;
  const cls = broken ? ' is-broken' : (near ? ' is-near' : '');
  const mark = broken ? '·已破' : '';
  return '<div class="wl-lvrow' + cls + '" title="最近关键防线（focus_levels，只读；已破或 ≤2% 高亮）">防线 <b>'
    + esc(LV_CN[lv.level_type] || lv.level_type || '—') + ' ' + num(lv.price, 2) + mark + '</b> '
    + (d >= 0 ? '+' : '') + d.toFixed(2) + '%</div>';
}

export function sortedGroupItems(S, items, isSec) {
  if (!S.sort || S.sort.key === 'order') return items;
  const k = S.sort.key;
  const mul = S.sort.dir === 'asc' ? 1 : -1;
  const valOf = (it) => {
    const q = it.quote || {};
    if (k === 'chg') return isSec ? it.pct : q.change_pct;
    if (k === 'regime') return REGIME_ORD[it.regime] || 0;
    if (k === 'score') {
      const hit = hintOf(it.code);
      return (hit && hit[5] != null) ? Number(hit[5]) : null;
    }
    if (k === 'hint_tier') {
      const hit = hintOf(it.code);
      if (!hit || hit[0] == null) return null;
      const sc = hit[5] != null ? Number(hit[5]) : 0;
      return Number(hit[0]) * 1000 + sc;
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
    const na = va == null || !isFinite(Number(va));
    const nb = vb == null || !isFinite(Number(vb));
    if (na && nb) return 0;
    if (na) return 1;
    if (nb) return -1;
    return (Number(va) - Number(vb)) * mul;
  });
}

function listStockRowHtml(S, it, idx) {
  const q = it.quote || {};
  const l2 = (it.sector || {}).l2 || {};
  const hit = hintOf(it.code);
  const { hasData, hasBad, chips } = buildHintChips(hit, 4);
  const badges = (it.badges || []).slice(0, 2).map((b) => (
    '<span class="wl-bd" title="' + esc((b && b.desc) || '') + '">' + esc(b && b.label) + '</span>'
  )).join('');

  // 列 3：v6 打分 & 板块位
  const scVal = (hit && hit[5] != null && isFinite(Number(hit[5]))) ? Number(hit[5]).toFixed(1) : '';
  const scGrade = (hit && hit[6]) ? String(hit[6]) : '';
  const scTop = scVal
    ? '<div class="wl-sc-top"><span class="wl-sc-val">' + esc(scVal) + '</span>'
      + (scGrade ? '<i class="wl-dsg g-' + esc(scGrade) + '">' + esc(scGrade) + '</i>' : '') + '</div>'
    : '<div class="wl-sc-top"><span class="wl-hint-calm">—</span></div>';
  const secRank = (hit && hit[8] != null && Number(hit[8]) > 0)
    ? '<span class="wl-sec-rk" title="板块核心排名第 ' + esc(String(hit[8])) + ' 名">' + '#' + esc(String(hit[8])) + '</span>'
    : '';
  const tc = (it.sector || {}).true_cluster || null;
  const tcLink = (tc && tc.name && tc.name !== l2.name)
    ? ' <span class="wl-sec-link" data-role="sector" data-open-amv="' + esc(tc.code || '')
      + '" data-open-name="' + esc(tc.name) + '" data-code="' + esc(tc.code || '')
      + '" data-name="' + esc(tc.name) + '" title="'
      + esc((tc.is_implicit ? '隐性认领主线' : '市场定价实跟主线') + '：' + tc.name
        + '（20日相关 ' + (tc.ew20 != null ? tc.ew20 : '—') + (tc.driver_name ? ' · 联动 ' + tc.driver_name : '') + '）')
      + '">' + esc((tc.is_implicit ? '隐性·' : '实跟·') + tc.name) + '</span>'
    : '';
  const secLink = (l2.name
    ? '<span class="wl-sec-link" data-role="sector" data-open-amv="' + esc(l2.code)
      + '" data-open-name="' + esc(l2.name) + '" data-code="' + esc(l2.code)
      + '" data-name="' + esc(l2.name) + '" title="点开板块详情：' + esc(l2.name) + '">'
      + esc(l2.name) + '</span>'
    : '<span class="wl-hint-calm">—</span>') + tcLink;
  const scoreCol = '<div class="wl-sc-cell">' + scTop + '<div class="wl-sc-sec">' + secLink + secRank + '</div></div>';

  // 列 4：体检与要点提示（宽列 C 位）
  const stealth = isStealthDist(it);
  const rowHasBad = hasBad || stealth;
  const allChips = stealth ? [{ cls: 'bad', txt: '5m暗中派发' }].concat(chips.slice(0, 3)) : chips;
  const tipStr = [stealth ? stealthTip(it) : '', hasData ? hintTip(hit) : ''].filter(Boolean).join('｜');
  let hintsCol = '<span class="wl-hint-calm">—</span>';
  if (hasData || stealth) {
    hintsCol = allChips.length
      ? '<div class="wl-hints" title="' + esc(tipStr) + '">'
        + allChips.map((c) => '<span class="wl-htag ' + c.cls + '">' + esc(c.txt) + '</span>').join('')
        + '</div>'
      : '<span class="wl-hint-calm" title="' + esc(tipStr) + '">平稳观察</span>';
  }

  // 列 5：关键防线（仅已破或 ≤2% 高对比强调）
  const lv = S.levels[it.code] || S.levels[code6(it.code)];
  let lvCell = '<span class="wl-list-lv is-calm">—</span>';
  if (lv && lv.distance_pct != null && isFinite(Number(lv.distance_pct))) {
    const d = Number(lv.distance_pct);
    const broken = lv.effective === false;
    const near = !broken && Math.abs(d) <= 2;
    const lvCls = broken ? 'is-broken' : (near ? 'is-near' : 'is-calm');
    const mark = broken ? '·已破' : '';
    const lvTip = (LV_CN[lv.level_type] || lv.level_type || '关键位') + ' ' + num(lv.price, 2) + mark;
    lvCell = '<span class="wl-list-lv ' + lvCls + '" title="' + esc(lvTip) + '">'
      + '<span>' + esc(LV_CN[lv.level_type] || lv.level_type || '—') + mark + '</span>'
      + '<span>' + (d >= 0 ? '+' : '') + d.toFixed(2) + '%</span></span>';
  }

  const qsrc = (S.mode === 'live' && it.quote_source === 'live') ? '实时（tick_feed）' : '收盘';
  return '<tr class="wl-tr' + (rowHasBad ? ' is-risk' : '') + '" draggable="true" data-code="' + esc(it.code)
    + '" data-kind="stock" data-group="' + esc(it.group || '') + '">'
    + '<td><div class="wl-stk-cell">'
    + '<div class="wl-stk-top"><span class="wl-nm is-link" data-role="kline" data-open-kline="' + esc(it.code)
    + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
    + '" data-name="' + esc(it.name) + '">' + esc(it.name || code6(it.code)) + '</span>' + badges + '</div>'
    + '<div class="wl-stk-sub"><span class="wl-cd is-link" data-role="kline" data-open-kline="' + esc(it.code)
    + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
    + '" data-name="' + esc(it.name) + '">' + esc(code6(it.code)) + '</span></div>'
    + '</div></td>'
    + '<td class="n"><div class="wl-px-cell" title="' + qsrc + '">'
    + '<span class="wl-px-main">' + num(q.price, 2) + '</span>'
    + '<span class="wl-px-chg ' + signCls(q.change_pct) + '">' + pct(q.change_pct) + '</span>'
    + '</div></td>'
    + '<td>' + scoreCol + '</td>'
    + '<td class="wl-col-hints">' + hintsCol + '</td>'
    + '<td class="n">' + lvCell + '</td>'
    + '<td class="wl-list-act"><div class="wl-act-box"><span class="wl-ord" title="拖拽可改序或拖到分组标签换组">'
    + (idx + 1) + '</span><button type="button" class="wl-x" data-role="remove" data-code="'
    + esc(it.code) + '" title="移出自选池">✕</button></div></td></tr>';
}

function listSectorRowHtml(it, idx) {
  const rg = it.regime || '';
  const rcls = (rg === '多') ? ' is-bull' : (rg === '空' ? ' is-bear' : '');
  const dot = DOT_CLS[rg] || 'dot-flat';
  return '<tr class="wl-tr is-sec" draggable="true" data-code="' + esc(it.code) + '" data-kind="sector"'
    + ' data-level="' + esc(it.level || 'L2') + '" data-group="' + esc(it.group || '') + '">'
    + '<td class="wl-ord">' + (idx + 1) + '</td>'
    + '<td><span class="wl-nm is-link" data-role="sector" data-open-amv="' + esc(it.code)
    + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
    + '" data-name="' + esc(it.name) + '">' + esc(it.name || it.code) + '</span></td>'
    + '<td>' + (it.level ? '<span class="wl-chip">' + esc(it.level) + '</span>' : '—') + '</td>'
    + '<td><span class="wl-chip' + rcls + '"><i class="wl-dot ' + dot + '"></i>' + esc(rg || '—') + '</span></td>'
    + '<td class="n"><span class="' + signCls(it.pct) + '">' + pct(it.pct) + '</span></td>'
    + '<td class="n"><span class="wl-list-lv">' + esc(it.quote_date || '—') + '</span></td>'
    + '<td class="wl-list-act"><button type="button" class="wl-x" data-role="remove" data-code="'
    + esc(it.code) + '" title="移出自选池">✕</button></td></tr>';
}

export function listTableHtml(S, items, isSec) {
  const th = (label, key, cls, tip) => {
    const on = S.sort && S.sort.key === key;
    const arr = on ? (S.sort.dir === 'asc' ? ' ↑' : ' ↓') : '';
    return '<th class="' + (cls || '') + (key ? ' is-sort' : '') + (on ? ' is-on' : '')
      + '"' + (key ? ' data-sort="' + key + '"' : '')
      + (tip ? ' title="' + esc(tip) + '"' : '') + '>' + label + arr + '</th>';
  };
  const ordered = sortedGroupItems(S, items, isSec);
  if (isSec) {
    return '<div class="wl-list-wrap"><table class="wl-list-tbl"><thead><tr>'
      + th('#', 'order') + th('板块') + th('层级') + th('多空', 'regime')
      + th('涨幅', 'chg', 'n') + th('日期', '', 'n') + '<th></th>'
      + '</tr></thead><tbody>' + ordered.map(listSectorRowHtml).join('') + '</tbody></table></div>';
  }
  return '<div class="wl-list-wrap"><table class="wl-list-tbl"><thead><tr>'
    + th('标的', '', '', '名称为主 + 今日买点短标 + 6位代码')
    + th('现价 / 涨跌%', 'chg', 'n', '点击按涨跌幅排序')
    + th('v6打分 & 板块位', 'score', '', '点击按 v6 通用打分排序；次行点击板块名开板块详情')
    + th('体检与要点提示', 'hint_tier', 'wl-col-hints', '点击按清爽度/风险等级排序（与选股页同源）')
    + th('关键防线', 'lv', 'n', '首次点击升序：已破与 ≤2% 临近防线置顶')
    + th('#', 'order', 'n', '点击恢复手动拖拽序')
    + '</tr></thead><tbody>' + ordered.map((it, idx) => listStockRowHtml(S, it, idx)).join('') + '</tbody></table></div>';
}

export function sectorCardHtml(it) {
  const rg = it.regime || '';
  const rcls = (rg === '多') ? ' is-bull' : (rg === '空' ? ' is-bear' : '');
  const dot = DOT_CLS[rg] || 'dot-flat';
  return '<div class="wl-wc is-sec" draggable="true" data-code="' + esc(it.code) + '" data-kind="sector"'
    + ' data-level="' + esc(it.level || 'L2') + '" data-group="' + esc(it.group || '')
    + '" title="拖拽可改顺序 / 拖到其它同类型分组换组 · 点名称开板块详情">'
    + '<div class="wl-wc-hd">'
    + '<span class="wl-nm is-link" data-role="sector" data-open-amv="' + esc(it.code)
    + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
    + '" data-name="' + esc(it.name) + '" title="点开板块详情">' + esc(it.name || it.code) + '</span>'
    + '<span class="wl-chip' + rcls + '" title="板块多空（AMV 双轨）"><i class="wl-dot ' + dot + '"></i>'
    + esc(rg || '—') + '</span>'
    + (it.level ? '<span class="wl-chip">' + esc(it.level) + '</span>' : '')
    + '<button type="button" class="wl-x" data-role="remove" data-code="' + esc(it.code) + '" title="移出自选池">✕</button>'
    + '</div><div class="wl-chart-box">'
    + '<svg class="wl-main" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true"></svg>'
    + '<div class="wl-kv2" data-kv="0">涨幅 <b class="' + signCls(it.pct) + '">' + pct(it.pct) + '</b></div>'
    + '<svg class="wl-sub" viewBox="0 0 100 20" preserveAspectRatio="none" aria-hidden="true"></svg>'
    + '<div class="wl-kv2" data-kv="1">AMV <b>—</b></div>'
    + '</div></div>';
}

export const isMmddGroup = (g) => !!g && g.kind === 'stock' && /^\d{4}$/.test(String(g.name || '').trim());

export function groupBarHtml(S, groupsOf) {
  const mk = (g) => {
    const isDefault = (g.id === 'stock_default' || g.id === 'sector_default');
    const tip = isDefault
      ? '默认分组（不可改名/删除）· 拖卡片到此处换组'
      : '双击改名 · 右键或长按删除 · 拖卡片到此处换组 · 拖动标签可调顺序';
    return '<span class="wl-group' + (g.id === S.group ? ' is-on' : '') + '" data-gid="' + esc(g.id)
      + '" draggable="true" data-gkind="' + esc(g.kind) + '" data-gname="' + esc(g.name) + '"'
      + ' data-gdefault="' + (isDefault ? '1' : '0') + '" title="' + esc(tip) + '">'
      + esc(g.name) + '<span class="wl-gn">' + (Number(g.count) || 0) + '</span>'
      + (isDefault ? '' : '<span class="wl-gx" data-act="gdel" title="删除分组">✕</span>') + '</span>';
  };
  const stockGs = groupsOf().filter((g) => g.kind === 'stock' && !isMmddGroup(g));
  const sectorGs = groupsOf().filter((g) => g.kind === 'sector');
  return stockGs.map(mk).join('')
    + '<button type="button" class="wl-gadd" data-act="gadd" title="新建个股分组">＋</button>'
    + '<span class="wl-gsep"></span>' + sectorGs.map(mk).join('');
}
