// 选股卡单元格格式化、口径判定与迷你走势 SVG（复用 /web/shared/format.js）
import { esc, num as _toNum, fmtNum, pct as _fmtPct, errText } from '/web/shared/format.js';
import { LS_LIVE, LS_MODE, LIVE_GROUPS } from './css.js';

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

export function sortVal(r, key, S) {
  if (key === 'defense_pct') return r.defense ? r.defense.distance_pct : null;
  if (key === 'dscore') return r._ds;
  if (key === 'pct' && S && S.livePct && S.livePct[r.code]) return S.livePct[r.code].pct;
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
  return '个股打分 ' + Number(hit[0]).toFixed(1) + (hit[1] ? ' · 评级 ' + hit[1] : '') + ' · ' + head;
}

export function dsCell(r) {
  if (r._ds == null) return '—';
  return '<b>' + Number(r._ds).toFixed(1) + '</b>'
    + (r._dg ? '<i class="sel-dsg g-' + esc(r._dg) + '">' + esc(r._dg) + '</i>' : '');
}

export function readScore(j) {
  if (j && !j.__error && j.available && j.map) {
    return { state: 'ok', map: j.map, asof: j.asof || null, stale: !!j.stale, reason: '' };
  }
  const err = j && j.__error;
  const reason = err
    ? (j.__status === 404 ? '未装载 score 插件（/api/p/score/map 404）' : String(err))
    : ((j && j.reason) || '打分数据不可用');
  return { state: 'none', map: {}, asof: null, stale: false, reason };
}

export function attachScoreRows(d, sc) {
  for (const g of ((d && d.groups) || [])) {
    for (const r of (g.rows || [])) {
      const code6 = r.code6 || String(r.code || '').split('.')[0];
      const hit = (sc && sc.state === 'ok') ? sc.map[code6] : null;
      r._ds = (hit && hit[0] != null) ? hit[0] : null;
      r._dg = (hit && hit[1]) || null;
    }
  }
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

export function sectorCell(sec) {
  if (!sec || !sec.name) return '<span class="mut">—</span>';
  const c = REGIME_CLS[sec.regime] || 'cool';
  return '<span title="' + esc(sec.code || '') + '">' + esc(sec.name) + '</span>'
    + (sec.regime ? ' <span class="sel-dk ' + c + '" title="板块多空（0AMV 工作台双轨口径）">'
      + esc(sec.regime) + '</span>' : '');
}

export function defenseCell(r) {
  const d = r.defense;
  if (!d) return '<span class="mut">—</span>';
  const t = d.distance_pct;
  const lb = d.label || d.kind || '—';
  const be = d.broken_event || {};
  const evTags = (be.yellow ? '<span class="sel-dk down">黄线新破</span>' : '')
    + (be.ntype ? '<span class="sel-dk down">N型破位</span>' : '')
    + (!be.yellow && be.white ? '<span class="sel-dk down">白线新破</span>' : '');
  const nb = d.ntype_broken ? '<span class="sel-dk down" title="收盘 < 最近已确认缠论笔低点（N 型结构已破，趋势大概率走坏）">N型已破</span>' : '';
  const marks = (d.rr_pass === false ? '<span class="sel-dk down" title="盈亏比低于门槛（B1 2.0 / B2 1.5，待主人确认），只作下限筛标记不剔除">rr未达</span>' : '')
    + (d.stop_invalid ? '<span class="sel-dk down" title="止损距入场过近（<1%，待主人确认），rr 无意义">止损过近</span>' : '')
    + (d.target_missing ? '<span class="mut" title="无前 N 型高点（止盈不可算）">无止盈</span>' : '');
  if (d.status === 'broken_all' || (t != null && Number(t) < 0)) {
    return '<span class="down" title="价在所有候选线下方，数字=距最近一条线的负距离">全破 '
      + pct(t) + '</span>' + nb + evTags;
  }
  const lines = (d.lines || []).map((x) => x.label + ' ' + pct(x.distance_pct)).join(' / ');
  return '<span class="sel-line">' + esc(lb) + '</span> <span class="up" title="'
    + esc(d.rule || '') + '（防线决策表 2026-11-01）'
    + (lines ? '；全部线：' + esc(lines) : '') + '">' + pct(t) + '</span>' + nb + evTags + marks;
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

export function hotTitle(d) {
  const h = (d && d.hot_concepts) || {};
  const rule = h.rule || {};
  const n = (h.boards || []).length;
  return '热门板块：二级行业（L2），近 ' + (h.window_days || 30) + ' 个交易日按「活跃市值 3 日涨幅」排名，'
    + '满足任一即算热门 —— ① 评分 ≥ ' + (rule.score_min != null ? rule.score_min : 66)
    + ' 分（每日分位得分均值，0-100）② 在榜 ≥ ' + (rule.days_min != null ? rule.days_min : 10)
    + ' 天（当日进前 ' + (rule.top_pct || 20) + '%）｜截至 ' + (h.asof || '—') + '，共 ' + n + ' 个板块';
}
