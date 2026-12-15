// 选股卡单元格格式化、口径判定与迷你走势 SVG（复用 /web/shared/format.js）
import { esc, num as _toNum, fmtNum, pct as _fmtPct, errText } from '/web/shared/format.js';
import { LS_LIVE, LS_MODE, LS_VIEW, LIVE_GROUPS } from './css.js';
import { pcScoreOf } from './perfect_chart.js';

export { esc, errText };

const REGIME_CLS = { 多: 'up', 偏多: 'warn', 空: 'down', 偏空: 'cool' };
export const isNum = (v) => _toNum(v) !== null;
export const num = (v, d) => fmtNum(v, d == null ? 2 : d, '—');
export const pct = (v) => _fmtPct(v, 2, '—');
export const clsOf = (v) => (Number(v) > 0 ? 'up' : (Number(v) < 0 ? 'down' : ''));
export const now = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now());
export const hhmmss = () => {
  const d = new Date();
  const p = (n) => (n < 10 ? '0' + n : String(n));
  return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
};

export function readLiveScope() {
  try {
    const raw = JSON.parse(localStorage.getItem(LS_LIVE) || 'null');
    if (Array.isArray(raw)) {
      const keep = raw.filter((x) => LIVE_GROUPS.indexOf(x) >= 0);
      if (keep.length) return keep;
    }
  } catch (e) { /* 忽略 */ }
  return LIVE_GROUPS.slice();
}

export function readMode() {
  try { return localStorage.getItem(LS_MODE) === 'etf' ? 'etf' : 'stock'; }
  catch (e) { return 'stock'; }
}

export function readViewMode() {
  try { return localStorage.getItem(LS_VIEW) === 'list' ? 'list' : 'card'; }
  catch (e) { return 'card'; }
}

export function lastSparkVal(r, key) {
  const arr = r && r.spark && r.spark[key];
  if (!Array.isArray(arr)) return null;
  for (let i = arr.length - 1; i >= 0; i--) {
    const v = _toNum(arr[i]);
    if (v !== null) return v;
  }
  return null;
}

export function priceOf(r, S) {
  const lq = S && S.livePct && S.livePct[r.code];
  if (lq && isNum(lq.last)) return Number(lq.last);
  if (r && isNum(r.price)) return Number(r.price);
  if (r && isNum(r.close)) return Number(r.close);
  return lastSparkVal(r, 'close');
}

export function turnoverOf(r) {
  if (!r) return null;
  if (isNum(r.turnover)) return Number(r.turnover);
  if (isNum(r.turnover_rate)) return Number(r.turnover_rate);
  if (isNum(r.turn)) return Number(r.turn);
  return null;
}

export function valuationOf(r) {
  if (!r) return null;
  if (isNum(r.pe_ttm)) return { label: 'PE', text: Number(r.pe_ttm).toFixed(1) };
  if (isNum(r.pe)) return { label: 'PE', text: Number(r.pe).toFixed(1) };
  if (isNum(r.pb)) return { label: 'PB', text: Number(r.pb).toFixed(2) };
  if (isNum(r.mcap_yi)) return { label: '市值', text: Number(r.mcap_yi).toFixed(1) + '亿' };
  return null;
}

export function boardOf(code6) {
  const c = String(code6 || '');
  if (/^(60\d{4}|00\d{4})$/.test(c)) return 'mainboard';
  if (/^30\d{4}$/.test(c)) return 'chinext';
  if (/^688\d{3}$/.test(c)) return 'star';
  if (/^92\d{4}$/.test(c)) return 'bse';
  return null;
}

export function isST(name) {
  return /^\*?ST/i.test(String(name || '').replace(/\s+/g, ''));
}

export const STRAT_GROUP_MAP = {
  B1: 'B1',
  B2: 'B2',
  B3: 'B3',
  '砖形图': 'BRICK',
  '单针': 'NEEDLE',
};

const WAVE_SHORT = { 1: '1波', 2: '2波', 3: '3波' };

export function stratKeyOfGroup(groupKey) {
  return STRAT_GROUP_MAP[groupKey] || '';
}

export function stratHitOf(S, code6) {
  const sk = S && stratKeyOfGroup(S.group);
  if (!sk || !S.stratScores) return null;
  const bag = S.stratScores[sk];
  if (!bag || !bag.available || !bag.map) return null;
  return bag.map[code6] || null;
}

export function cleanCapOf(S, code6) {
  if (!S || !S.hints || S.hints.state !== 'ok' || !S.hints.cleanCaps) return null;
  return S.hints.cleanCaps[code6] || null;
}

export function effectiveDscore(r, S) {
  const code6 = r.code6 || String(r.code || '').split('.')[0];
  const sh = stratHitOf(S, code6);
  const useBaseOnly = !(S && S.zgClean === false);
  if (sh && sh[0] != null && !useBaseOnly) return Number(sh[0]);
  if (useBaseOnly) {
    const cc = cleanCapOf(S, code6);
    if (cc && cc[0] != null) return Number(cc[0]);
  }
  return r._ds;
}

export function sortVal(r, key, S) {
  if (key === 'hint_tier') {
    const code6 = r.code6 || String(r.code || '').split('.')[0];
    const h = (S && S.hints && S.hints.state === 'ok') ? S.hints.map[code6] : null;
    if (!h) return null;
    const base = r._ds != null ? Number(r._ds) : 0;
    return Number(h[0]) * 1000 + base;
  }
  if (key === 'dscore') return effectiveDscore(r, S);
  if (key === 'pc_match') return pcScoreOf(r, S);
  if (key === 'pct' && S && S.livePct && S.livePct[r.code]
      && S.livePct[r.code].pct != null) return S.livePct[r.code].pct;
  if (key === 'pct_5m') {
    const lq = S && S.livePct && S.livePct[r.code];
    return (lq && lq.pct_5m != null) ? lq.pct_5m : r.pct_5m;
  }
  if (key === 'vol_ratio' && S && S.livePct && S.livePct[r.code]
      && S.livePct[r.code].vr != null) return S.livePct[r.code].vr;
  return r[key];
}

export function dsTip(S, code6) {
  const sc = S.score || {};
  if (sc.state !== 'ok') return '无打分数据' + (sc.reason ? '：' + sc.reason : '');
  const hit = (sc.map || {})[code6];
  const head = '打分 ' + (sc.asof || '—') + ' 收盘口径（日频，盘中不更新）';
  if (!hit) return '不在打分池 · ' + head;
  const sh = stratHitOf(S, code6);
  const sk = stratKeyOfGroup(S && S.group);
  const parts = ['通用底座 ' + Number(hit[0]).toFixed(1) + (hit[1] ? ' (' + hit[1] + ')' : '')];
  const cc = (S && S.zgClean !== false) ? cleanCapOf(S, code6) : null;
  if (cc && cc[0] != null) {
    parts.push('精纯池P02出货软封顶 ' + Number(cc[0]).toFixed(1) + '（不进硬拦）');
  }
  if (sh && sh[0] != null) {
    parts.push(sk + '专属分 ' + Number(sh[0]).toFixed(1) + (S && S.zgClean !== false ? '（精纯池默认按底座排）' : '（当前排序分）'));
    if (sh[1] && WAVE_SHORT[sh[1]]) parts.push('波段 ' + WAVE_SHORT[sh[1]]);
    if (Array.isArray(sh[2]) && sh[2].length) parts.push('速览：' + sh[2].join(' / '));
  }
  const v7 = (S && S.hints && S.hints.state === 'ok' && S.hints.v7Shadow) ? S.hints.v7Shadow[code6] : null;
  if (Array.isArray(v7) && v7[0] != null) {
    parts.push('v7分市值影子 ' + Number(v7[0]).toFixed(1) + (v7[1] ? ' (' + v7[1] + ')' : '') + '（仅对照）');
  }
  parts.push(head);
  return parts.join(' · ');
}

export function scoreInfo(r, S) {
  const eff = effectiveDscore(r, S);
  if (eff == null) return { score: null, grade: null };
  const code6 = r.code6 || String(r.code || '').split('.')[0];
  const cc = (!(S && S.zgClean === false)) ? cleanCapOf(S, code6) : null;
  let grade = (cc && cc[1]) ? String(cc[1]) : (r._dg || null);
  // 2026-12-15 修复：关闭精纯软封顶(zgClean===false)时，评级需与未封顶分一致，不显示陈旧封顶评级
  if (S && S.zgClean === false && eff != null) {
    const v = Number(eff);
    if (grade !== 'S' && v >= 65 && (grade === 'B' || grade === 'C' || grade === 'D')) {
      grade = 'A';
    }
  }
  return { score: Number(eff), grade };
}

export function dsCell(r, S) {
  const { score, grade } = scoreInfo(r, S);
  if (score == null) return '—';
  return '<b>' + score.toFixed(1) + '</b>'
    + (grade ? '<i class="sel-dsg g-' + esc(grade) + '">' + esc(grade) + '</i>' : '');
}

export function readHints(j) {
  if (j && !j.__error && j.available && j.map) {
    const cleanCaps = (j.clean_caps && typeof j.clean_caps === 'object') ? j.clean_caps : {};
    const v7Shadow = (j.v7_shadow && typeof j.v7_shadow === 'object') ? j.v7_shadow : {};
    return { state: 'ok', map: j.map, cleanCaps, v7Shadow, asof: j.asof || null, stale: !!j.stale, reason: '' };
  }
  return { state: 'none', map: {}, cleanCaps: {}, v7Shadow: {}, asof: null, stale: false, reason: (j && (j.__error || j.reason)) || '' };
}

export function readScore(j) {
  if (j && !j.__error && j.available && j.map) {
    return {
      state: 'ok',
      map: j.map,
      tags: j.tags || {},
      caliber: j.caliber || '',
      asof: j.asof || null,
      stale: !!j.stale,
      reason: '',
    };
  }
  const err = j && j.__error;
  const reason = err
    ? (j.__status === 404 ? '未装载 score 插件（/api/p/score/map 404）' : String(err))
    : ((j && j.reason) || '打分数据不可用');
  return { state: 'none', map: {}, tags: {}, caliber: '', asof: null, stale: false, reason };
}

export function attachScoreRows(d, sc) {
  const fill = (rows) => {
    for (const r of (rows || [])) {
      const code6 = r.code6 || String(r.code || '').split('.')[0];
      const hit = (sc && sc.state === 'ok') ? sc.map[code6] : null;
      r._ds = (hit && hit[0] != null) ? hit[0] : null;
      r._dg = (hit && hit[1]) || null;
      r._dp = (sc && sc.state === 'ok' && sc.tags) ? (sc.tags[code6] || '') : '';
    }
  };
  for (const g of ((d && d.groups) || [])) fill(g.rows);
  fill(((d && d.leader_pullback_watch) || {}).rows);
}

export function hitBadges(r) {
  const seen = [];
  const list = [];
  const push = (b) => {
    if (b && b.label && seen.indexOf(b.label) < 0) { seen.push(b.label); list.push(b); }
  };
  push(r.badge);
  (r.badges || []).forEach(push);
  if (!list.length) return '<span class="mut">—</span>';
  return list.map((b) => '<span class="sel-sg ' + esc(b.cls) + '" title="' + esc(b.desc || '')
    + '">' + esc(b.label) + '</span>').join('');
}

export function roleBadge(r) {
  const role = r && r.role;
  if (!role) return '';
  const k = role.k || role.key;
  if (k !== 'leader' && k !== 'core') return '';
  const txt = k === 'leader' ? '龙' : '军';
  const sec = role.sn || role.sector_name || '';
  const rs = role.rs || role.reason || role.label || role.lb || '';
  const tip = (sec ? sec + ' · ' : '') + rs;
  return '<span class="sel-role ' + esc(k) + '" title="' + esc(tip) + '">' + txt + '</span>';
}

export function zgTags(r) {
  if (!r) return '';
  let out = '';
  if (r.zg_tier === 1) {
    out += '<span class="sel-zg t1" title="第一档精纯池：通过 v7 精纯公式 + 3道体检门 + F6跑赢U40均值">精纯</span>';
  } else if (r.zg_tier === 2) {
    out += '<span class="sel-zg t2" title="第二档防空池补位：已剔除死鱼/大银行/蜈蚣图/60日翻倍/下跌废砖（含未达精纯或跑输U40均值降级）">补位</span>';
  }
  if (r.zg && r.zg.wb) {
    out += '<span class="sel-zg wb" title="周线多头参考标签（仅展示，不作硬门槛）">周多</span>';
  }
  return out;
}

export function gapWarnBadge(r, pctVal) {
  if (!r || pctVal == null || pctVal === '' || !isFinite(Number(pctVal))) return '';
  const g = r.group || '';
  const prim = Array.isArray(r.zg_strats) && r.zg_strats.length ? r.zg_strats[0] : '';
  const isRightSide = (g === 'B2' || g === 'B3' || g === '砖形图' || g === '单针')
    || (g === '精选Top30' && prim && prim !== 'B1');
  if (!isRightSide) return '';
  if (Math.abs(Number(pctVal)) > 4.0) {
    return '<span class="sel-zg gap" title="开盘/实时涨跌超±4%：历史实测平均亏-7%~-9%，按纪律放弃不追">超4%弃</span>';
  }
  return '';
}

const CON_SRC_TEXT = {
  ml: '主线同源概念',
  role: '龙头/中军所属概念',
  hot: '近期活跃概念（已过滤泛标签）',
};

export function conceptTip(con) {
  if (!con || !con.n) return '';
  const srcLabel = CON_SRC_TEXT[con.src] || '所属概念';
  const meta = [];
  if (con.g) meta.push(con.g + '级');
  if (con.m != null) meta.push(con.m + '只');
  if (con.d5 != null && isFinite(Number(con.d5))) {
    const d5 = Number(con.d5);
    meta.push('5日' + (d5 >= 0 ? '+' : '') + d5.toFixed(2) + 'pp');
  }
  let tip = srcLabel + '：' + con.n + (meta.length ? '（' + meta.join(' · ') + '）' : '');
  if (Array.isArray(con.more) && con.more.length) tip += '｜其余热门：' + con.more.join('、');
  return tip;
}

export function sectorCell(sec, ml, con, tc) {
  const secObj = (typeof sec === 'string' && sec.trim()) ? { name: sec.trim() } : sec;
  const hasSec = !!(secObj && secObj.name);
  const hasTc = !!(tc && tc.name && tc.name !== (secObj && secObj.name));
  const hasCon = !!(con && con.n);
  if (!hasSec && !hasCon && !hasTc) return '<span class="mut">—</span>';
  const c = hasSec ? (REGIME_CLS[secObj.regime] || 'cool') : 'cool';
  let mlTag = '';
  if (ml) {
    const lb = ml.lb || ml.label || (ml.c ? '走坏' : '');
    const bk = ml.k || ml.badge_key || (ml.c ? 'broken' : '');
    const gr = ml.g || ml.grade || '';
    const sn = ml.sn || '';
    if (lb && bk) {
      const tip = (gr ? gr + '级主线·' : '') + (sn ? sn + '·' : '') + lb
        + (ml.c && Array.isArray(ml.cn) && ml.cn.length ? '（涉及走坏：' + ml.cn.join('、') + '）' : '');
      mlTag = '<span class="sel-ml ' + esc(bk) + '" title="' + esc(tip) + '">' + esc(lb) + '</span>';
    }
  }
  const mlOnCon = !hasTc && hasCon && con.src === 'ml' && !!mlTag;
  const topHtml = '<div class="sel-sec-top">'
    + '<span class="sel-sec-nm" title="' + esc((secObj && secObj.code) || '') + '">'
    + esc(hasSec ? secObj.name : '—') + '</span>'
    + (mlOnCon ? '' : mlTag)
    + (hasSec && secObj.regime ? '<span class="sel-dk ' + c + '" title="板块多空（0AMV 工作台双轨口径）">'
      + esc(secObj.regime) + '</span>' : '')
    + '</div>';
  if (hasTc) {
    const pre = tc.is_implicit ? '隐性·' : '实跟·';
    const drv = tc.driver_name ? (' · 联动龙头 ' + tc.driver_name + '(' + (tc.driver_r != null ? tc.driver_r : '—') + ')') : '';
    const tcTip = (tc.is_implicit ? '跨行业隐性认领主线' : '市场定价真实主线簇') + '：' + tc.name
      + '（20日相关 ' + (tc.ew20 != null ? tc.ew20 : '—') + ' · 60日 ' + (tc.c60 != null ? tc.c60 : '—') + drv + '）';
    return topHtml + '<div class="sel-sec-con is-ml" title="' + esc(tcTip) + '">'
      + '<span class="sel-con-nm">' + esc(pre + tc.name) + '</span></div>';
  }
  if (!hasCon) return topHtml;
  const conCls = 'sel-sec-con' + ((con.src === 'ml' || con.src === 'role') ? ' is-ml' : '');
  const conHtml = '<div class="' + conCls + '" title="' + esc(conceptTip(con)) + '">'
    + '<span class="sel-con-nm">' + esc(con.n) + '</span>'
    + (mlOnCon ? mlTag : '')
    + '</div>';
  return topHtml + conHtml;
}

const WAVE_PILL = {
  1: { cls: 'good', txt: '1波建仓' },
  2: { cls: 'core', txt: '2波鱼身' },
  3: { cls: 'warn', txt: '3波鱼尾' },
};
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']);
const RIGHT_SIDE_GROUPS = new Set(['B2', 'B3', '砖形图', '单针', '动能']);

export function hintCell(r, S) {
  const code6 = r.code6 || String(r.code || '').split('.')[0];
  const h = (S && S.hints && S.hints.state === 'ok') ? S.hints.map[code6] : null;
  const ntypeBroken = !!(r.defense && r.defense.ntype_broken && RIGHT_SIDE_GROUPS.has(S && S.group));
  const stealth = !!(r && r.risk_badge && r.risk_badge.stealth_dist);
  const hasRs = !!(r && isNum(r.rs_u40_20d));
  const rsNum = hasRs ? Number(r.rs_u40_20d) : null;
  const rsWeak = hasRs && (r.rs_u40_ok === false || rsNum < 0);
  const rsChip = hasRs
    ? { cls: rsWeak ? 'warn' : 'rs', txt: (rsWeak ? '跑输 ' : '跑赢 ') + (rsNum >= 0 ? '+' : '') + rsNum.toFixed(1) + '%' }
    : null;
  if (!h) {
    const mini = [];
    if (stealth) mini.push({ cls: 'bad', txt: '5m暗中派发' });
    if (ntypeBroken) mini.push({ cls: 'warn', txt: '结构已破' });
    if (rsChip) mini.push(rsChip);
    if (mini.length) {
      return '<div class="sel-hints">'
        + mini.map((c) => '<span class="sel-htag ' + c.cls + '">' + esc(c.txt) + '</span>').join('')
        + '</div>';
    }
    return '<span class="mut">—</span>';
  }
  const alerts = Array.isArray(h[2]) ? h[2] : [];
  const wave = Number(h[1] || 0);
  const highs = Array.isArray(h[3]) ? h[3] : [];
  const hasBad = stealth || alerts.some((a) => a && a[0] === 'bad');
  const chips = [];
  if (stealth) chips.push({ cls: 'bad', txt: '5m暗中派发' });
  for (let i = 0; i < alerts.length && chips.length < 2; i++) {
    const a = alerts[i];
    if (a && a[1]) chips.push({ cls: a[0] === 'bad' ? 'bad' : 'warn', txt: a[1] });
  }
  if (ntypeBroken && chips.length < 2) {
    chips.push({ cls: 'warn', txt: '结构已破' });
  }
  if (rsWeak && chips.length < 3) {
    chips.push(rsChip);
  }
  if (wave && WAVE_PILL[wave] && chips.length < 3) {
    chips.push(WAVE_PILL[wave]);
  }
  if (!hasBad) {
    for (let i = 0; i < highs.length && chips.length < 3; i++) {
      const hl = highs[i];
      if (hl) chips.push({ cls: CORE_HIGHLIGHTS.has(hl) ? 'core' : 'good', txt: hl });
    }
  }
  if (rsChip && !rsWeak) {
    chips.push(rsChip);
  }
  if (!chips.length) return '<span class="mut">平稳观察</span>';
  return '<div class="sel-hints">'
    + chips.map((c) => '<span class="sel-htag ' + c.cls + '">' + esc(c.txt) + '</span>').join('')
    + '</div>';
}

export function hintTip(r, S) {
  const code6 = r.code6 || String(r.code || '').split('.')[0];
  const h = (S && S.hints && S.hints.state === 'ok') ? S.hints.map[code6] : null;
  const parts = [];
  const rb = r && r.risk_badge;
  if (rb && rb.stealth_dist) {
    const sp = rb.sm_q_pct != null ? Math.round(Number(rb.sm_q_pct) * 100) + '%' : '—';
    const vp = rb.vwap_pct != null ? Math.round(Number(rb.vwap_pct) * 100) + '%' : '—';
    parts.push('5m暗中派发（近5日Smart-Money Q分位 ' + sp + '，均价上方占比分位 ' + vp + '）');
  }
  if (h) {
    if (h[4]) parts.push(h[4]);
    if (h[7] != null) {
      parts.push('板块核心分 ' + Number(h[7]).toFixed(1) + (h[8] ? '（板块第' + h[8] + '名）' : ''));
    }
  }
  if (r && isNum(r.rs_u40_20d)) {
    const rsNum = Number(r.rs_u40_20d);
    const rsWeak = r.rs_u40_ok === false || rsNum < 0;
    if (rsWeak) {
      parts.push('20日相对U40均值 ' + rsNum.toFixed(1) + '%（跑输均值，不入精纯Tier-1）');
    } else {
      parts.push('20日相对U40均值 +' + rsNum.toFixed(1) + '%（跑赢均值≥0%，F6达标）');
    }
  }
  const d = r.defense;
  if (d) {
    const t = d.distance_pct;
    const lb = d.label || d.kind || '防线';
    if (d.status === 'broken_all' || (t != null && Number(t) < 0)) {
      parts.push('止损参考：全破 ' + pct(t));
    } else if (t != null) {
      parts.push('止损参考：' + lb + ' ' + pct(t));
    }
  }
  return parts.join('｜') || '暂无要点提示';
}

export function numCell(v, nd, colored) {
  if (v == null || v === '' || isNaN(v)) return '<span class="mut">—</span>';
  const s = (colored && Number(v) > 0 ? '+' : '') + Number(v).toFixed(nd);
  return '<span class="' + (colored ? clsOf(v) : '') + '">' + s + '</span>';
}

export function sparkSvg(r) {
  const s = r && r.spark;
  if (!s) return '<span class="mut">—</span>';
  const w = 92, h = 24, pad = 2;
  const cs = s.close || [], ys = s.yellow || [], ws = s.white || [];
  const ok = (v) => v != null && isFinite(v);
  const n = Math.max(cs.length, ys.length, ws.length);
  const all = [];
  for (let i = 0; i < n; i++) [cs[i], ys[i], ws[i]].forEach((v) => { if (ok(v)) all.push(v); });
  if (n < 2 || all.length < 2) return '<span class="mut">—</span>';
  const lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);
  const span = hi > lo ? hi - lo : 1e-9;
  const X = (i) => pad + (w - 2 * pad) * (i / (n - 1));
  const Y = (v) => pad + (h - 2 * pad) * (1 - (v - lo) / span);
  const poly = (arr, klass) => {
    const pts = [];
    for (let i = 0; i < arr.length && i < n; i++) {
      if (ok(arr[i])) pts.push(X(i).toFixed(1) + ',' + Y(arr[i]).toFixed(1));
    }
    return pts.length >= 2 ? '<polyline class="' + klass + '" points="' + pts.join(' ') + '"/>' : '';
  };
  const cl = [];
  for (let i = 0; i < cs.length && i < n; i++) if (ok(cs[i])) cl.push([i, cs[i]]);
  if (cl.length < 2) return '<span class="mut">—</span>';
  const trend = cl[cl.length - 1][1] >= cl[0][1] ? 'up' : 'down';
  const last = cl[cl.length - 1];
  const stateOf = (i) => {
    if (!ok(cs[i]) || !ok(ys[i]) || !ok(ws[i])) return 'na';
    return (ws[i] > ys[i] && cs[i] > ys[i]) ? 'up' : 'down';
  };
  const segs = [];
  for (let i = 0; i < n; i++) {
    if (!ok(cs[i])) continue;
    const cls = stateOf(i);
    const cur = segs[segs.length - 1];
    const pt = [X(i), Y(cs[i])];
    if (cur && cur.cls === cls) cur.pts.push(pt);
    else {
      const prev = (i > 0 && ok(cs[i - 1])) ? [X(i - 1), Y(cs[i - 1])] : null;
      segs.push({ cls, pts: prev ? [prev, pt] : [pt] });
    }
  }
  const segHtml = segs.map((sg) => (sg.pts.length >= 2
    ? '<polyline class="spc ' + sg.cls + '" points="' + sg.pts.map((q) => q[0].toFixed(1) + ',' + q[1].toFixed(1)).join(' ') + '"/>'
    : '')).join('');
  const segPct = cl[0][1] ? ((cl[cl.length - 1][1] / cl[0][1] - 1) * 100) : 0;
  const lastCls = stateOf(cl[cl.length - 1][0]);
  const spkTitle = '近30交易日走势：收盘 ' + (segPct >= 0 ? '+' : '') + segPct.toFixed(1) + '%'
    + '；红=多头（白线在黄线之上 且 收盘在黄线之上），绿=空头，灰=黄/白线缺值；橙=黄线，浅灰=白线';
  return '<svg class="sel-spk ' + trend + '" viewBox="0 0 ' + w + ' ' + h
    + '" preserveAspectRatio="none" role="img" aria-label="近30交易日走势">'
    + '<title>' + esc(spkTitle) + '</title>'
    + poly(ws, 'spw') + poly(ys, 'spy') + segHtml
    + '<circle class="' + lastCls + '" cx="' + X(last[0]).toFixed(1) + '" cy="' + Y(last[1]).toFixed(1) + '" r="1.8"/></svg>';
}
