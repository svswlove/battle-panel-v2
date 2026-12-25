// 选股卡单元格格式化、口径判定、浮层锚定与迷你走势 SVG（复用 /web/shared/format.js）
import { esc, num as _toNum, fmtNum, pct as _fmtPct, errText, normalizeStockCode } from '/web/shared/format.js';
import { LS_LIVE, LS_MODE, LS_VIEW, LIVE_GROUPS } from './css.js';
import { pcScoreOf, v6TrapInfo } from './perfect_chart.js';
import { trackingOfRow } from './history.js';

export { esc, errText, normalizeStockCode };

const REGIME_CLS = { 多: 'up', 偏多: 'warn', 空: 'down', 偏空: 'cool' };
const WAVE_SHORT = { 1: '1波', 2: '2波', 3: '3波' };
const WAVE_PILL = { 1: { cls: 'good', txt: '1波建仓' }, 2: { cls: 'core', txt: '2波鱼身' }, 3: { cls: 'warn', txt: '3波鱼尾' } };
const CON_SRC_TEXT = { ml: '主线同源概念', role: '龙头/中军所属概念', hot: '近期活跃概念（已过滤泛标签）' };
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']), RIGHT_SIDE_GROUPS = new Set(['B2', 'B3', '砖形图', '单针', '动能', 'BRICK', 'NEEDLE']);

export const STRAT_GROUP_MAP = { B1: 'B1', B2: 'B2', B3: 'B3', BRICK: 'BRICK', NEEDLE: 'NEEDLE', '砖形图': 'BRICK', '单针': 'NEEDLE' };
export const isNum = (v) => _toNum(v) !== null;
export const num = (v, d = 2) => fmtNum(v, d, '—');
export const pct = (v) => _fmtPct(v, 2, '—');
export const clsOf = (v) => (Number(v) > 0 ? 'up' : (Number(v) < 0 ? 'down' : ''));
export const now = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now());
export const code6Of = (r) => (r && (r.code6 || String(r.code || '').split('.')[0])) || '';
export const hhmmss = () => new Date().toTimeString().slice(0, 8);
export const stratKeyOfGroup = (groupKey) => {
  const raw = String(groupKey || ''), k = raw.startsWith('pc:') ? raw.slice(3) : raw;
  return STRAT_GROUP_MAP[k] || '';
};
export const isST = (name) => /^\*?ST/i.test(String(name || '').replace(/\s+/g, ''));
export const readMode = () => { try { const m = localStorage.getItem(LS_MODE); return (m === 'etf' || m === 'pc') ? m : 'stock'; } catch (e) { return 'stock'; } };
export const readViewMode = () => { try { return localStorage.getItem(LS_VIEW) === 'list' ? 'list' : 'card'; } catch (e) { return 'card'; } };
export const numCell = (v, nd, colored) => (v == null || v === '' || isNaN(v) ? '<span class="mut">—</span>' : `<span class="${colored ? clsOf(v) : ''}">${colored && Number(v) > 0 ? '+' : ''}${Number(v).toFixed(nd)}</span>`);

export function dispatchToast(text, kind = 'info') {
  try {
    const w = typeof window !== 'undefined' ? window : null;
    if (w && typeof w.dispatchEvent === 'function' && typeof CustomEvent === 'function') w.dispatchEvent(new CustomEvent('panel:toast', { detail: { text, msg: text, kind } }));
  } catch (e) { /* ignore */ }
}
export function readLiveScope() {
  try { const raw = JSON.parse(localStorage.getItem(LS_LIVE) || 'null'); if (Array.isArray(raw)) { const keep = raw.filter((x) => LIVE_GROUPS.includes(x)); if (keep.length) return keep; } }
  catch (e) { /* ignore */ }
  return LIVE_GROUPS.slice();
}
const supportsCssAnchor = () => {
  try { return typeof CSS !== 'undefined' && typeof CSS.supports === 'function' && CSS.supports('position-area: block-end'); }
  catch (e) { return false; }
};
export function mountAnchoredMenu(m, anchorEl, y, onClose, ignoreEl) {
  document.body.append(m);
  const hasAnchorEl = !!(anchorEl && typeof anchorEl.getBoundingClientRect === 'function');
  if (hasAnchorEl && typeof anchorEl.setAttribute === 'function' && supportsCssAnchor()) {
    document.querySelectorAll('[data-sel-anchor="menu"]').forEach((n) => n.removeAttribute('data-sel-anchor'));
    anchorEl.setAttribute('data-sel-anchor', 'menu');
    m.setAttribute('data-css-anchored', '1');
  } else {
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280, vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
    const mw = m.offsetWidth || 240, mh = m.offsetHeight || 280;
    let left = Number(anchorEl) || 8, top = Number(y) || 8;
    if (hasAnchorEl) {
      const r = anchorEl.getBoundingClientRect();
      left = (r.right || 320) - mw; top = (r.bottom || 48) + 6;
      if (top + mh > vh - 8 && r.top - mh - 6 >= 8) top = r.top - mh - 6;
    }
    Object.assign(m.style, { left: `${Math.max(8, Math.min(left, vw - mw - 8))}px`, top: `${Math.max(8, Math.min(top, vh - mh - 8))}px` });
  }
  const onOut = (ev) => { if (!m.contains(ev.target) && !(ignoreEl && ignoreEl.contains(ev.target))) onClose(); };
  const onKey = (ev) => { if (ev.key === 'Escape') onClose(); };
  document.addEventListener('keydown', onKey, true);
  const timer = setTimeout(() => { if (m.isConnected) document.addEventListener('mousedown', onOut, true); }, 0);
  return () => {
    clearTimeout(timer);
    if (hasAnchorEl && typeof anchorEl.removeAttribute === 'function' && anchorEl.getAttribute('data-sel-anchor') === 'menu') anchorEl.removeAttribute('data-sel-anchor');
    if (m.isConnected) m.remove();
    document.removeEventListener('mousedown', onOut, true); document.removeEventListener('keydown', onKey, true);
  };
}
export function lastSparkVal(r, key) {
  const arr = r && r.spark && r.spark[key];
  if (!Array.isArray(arr)) return null;
  for (let i = arr.length - 1; i >= 0; i--) { const v = _toNum(arr[i]); if (v !== null) return v; }
  return null;
}
export function priceOf(r, S) {
  const lq = S && S.livePct && S.livePct[r.code];
  for (const v of [lq && lq.last, r && r.curr_price, r && r.price, r && r.close]) if (isNum(v)) return Number(v);
  return lastSparkVal(r, 'close');
}
export const turnoverOf = (r) => { for (const v of (r ? [r.turnover, r.turnover_rate, r.turn] : [])) if (isNum(v)) return Number(v); return null; };
export function valuationOf(r) {
  if (!r) return null;
  if (isNum(r.pe_ttm) || isNum(r.pe)) return { label: 'PE', text: Number(isNum(r.pe_ttm) ? r.pe_ttm : r.pe).toFixed(1) };
  return isNum(r.pb) ? { label: 'PB', text: Number(r.pb).toFixed(2) } : (isNum(r.mcap_yi) ? { label: '市值', text: `${Number(r.mcap_yi).toFixed(1)}亿` } : null);
}
export function boardOf(code6) {
  const c = String(code6 || '');
  return /^(60\d{4}|00\d{4})$/.test(c) ? 'mainboard' : /^30\d{4}$/.test(c) ? 'chinext' : /^688\d{3}$/.test(c) ? 'star' : /^92\d{4}$/.test(c) ? 'bse' : null;
}
export const stratHitOf = (S, code6) => { const sk = S && stratKeyOfGroup(S.group), bag = sk && S.stratScores && S.stratScores[sk]; return (bag && bag.available && bag.map) ? (bag.map[code6] || null) : null; };
export const cleanCapOf = (S, code6) => ((S && S.hints && S.hints.state === 'ok' && S.hints.cleanCaps) ? (S.hints.cleanCaps[code6] || null) : null);
export function effectiveDscore(r, S) {
  const code6 = code6Of(r), useBase = !(S && S.zgClean === false), sh = stratHitOf(S, code6);
  if (sh && sh[0] != null && !useBase) return Number(sh[0]);
  if (useBase) { const cc = cleanCapOf(S, code6); if (cc && cc[0] != null) return Number(cc[0]); }
  return r._ds;
}

export function sortVal(r, key, S) {
  if (key === 'hint_tier') { const h = (S && S.hints && S.hints.state === 'ok') ? S.hints.map[code6Of(r)] : null; return h ? Number(h[0]) * 1000 + (r._ds != null ? Number(r._ds) : 0) : null; }
  if (key === 'dscore') return effectiveDscore(r, S);
  if (key === 'pc_match') return pcScoreOf(r, S);
  if (key === 'since_pct') return trackingOfRow(r, S).sincePct;
  if (key === 'entry_price') return trackingOfRow(r, S).entryPrice;
  const lq = S && S.livePct && S.livePct[r.code];
  if (key === 'pct' && lq && lq.pct != null) return lq.pct;
  if (key === 'pct_5m') return (lq && lq.pct_5m != null) ? lq.pct_5m : r.pct_5m;
  return (key === 'vol_ratio' && lq && lq.vr != null) ? lq.vr : r[key];
}
export function sortRows(rows, S) {
  const k = S.sort && S.sort.key;
  if (!k) return rows;
  const dir = S.sort.dir, miss = (v) => v == null || v === '' || isNaN(v);
  return rows.slice().sort((a, b) => {
    const va = sortVal(a, k, S), vb = sortVal(b, k, S), na = miss(va), nb = miss(vb);
    if (na && nb) return 0;
    if (na) return 1;
    if (nb) return -1;
    return (va < vb ? 1 : (va > vb ? -1 : 0)) * dir;
  });
}
export function liveMetaOf(r, S, isTradingNow, vrRaw) {
  const lq = S.livePct[r.code], pctVal = (lq && lq.pct != null) ? lq.pct : r.pct, p5Val = (lq && lq.pct_5m != null) ? lq.pct_5m : r.pct_5m;
  const isLivePhase = S.livePhase === 'intraday' || (!S.livePhase && isTradingNow());
  const pctTip = (lq && lq.last != null) ? `${isLivePhase ? '实时 ' : '收盘 '}${Number(lq.last).toFixed(2)}（昨收 ${Number(lq.pre).toFixed(2)}）· ${lq.asof || ''}`
    : (S.liveApplied && S.liveAt ? `${isLivePhase ? '盘中实时 ' : '收盘实时 '}${S.liveAt}` : '');
  const vrVal = (lq && lq.vr != null) ? lq.vr : vrRaw;
  const vrTip = (lq && lq.vr != null) ? `${isLivePhase ? '盘中实时量比' : '全日量比'}（累计 ${Number(lq.vol || 0).toFixed(0)} 手 / 前20日均量）· ${lq.asof || ''}` : '';
  return { lq, pctVal, p5Val, pctTip, vrVal, vrTip, isLivePhase };
}
export function dsTip(S, code6) {
  const sc = S.score || {};
  if (sc.state !== 'ok') return `无打分数据${sc.reason ? `：${sc.reason}` : ''}`;
  const hit = (sc.map || {})[code6], head = `打分 ${sc.asof || '—'} 收盘口径（日频，盘中不更新）`;
  if (!hit) return `不在打分池 · ${head}`;
  const sh = stratHitOf(S, code6), sk = stratKeyOfGroup(S && S.group), cc = (S && S.zgClean !== false) ? cleanCapOf(S, code6) : null;
  const parts = [`通用底座 ${Number(hit[0]).toFixed(1)}${hit[1] ? ` (${hit[1]})` : ''}`];
  if (cc && cc[0] != null) parts.push(`精纯池P02出货软封顶 ${Number(cc[0]).toFixed(1)}（不进硬拦）`);
  if (sh && sh[0] != null) {
    parts.push(`${sk}专属分 ${Number(sh[0]).toFixed(1)}${S && S.zgClean !== false ? '（精纯池默认按底座排）' : '（当前排序分）'}`);
    if (sh[1] && WAVE_SHORT[sh[1]]) parts.push(`波段 ${WAVE_SHORT[sh[1]]}`);
    if (Array.isArray(sh[2]) && sh[2].length) parts.push(`速览：${sh[2].join(' / ')}`);
  }
  const v7 = (S && S.hints && S.hints.state === 'ok' && S.hints.v7Shadow) ? S.hints.v7Shadow[code6] : null;
  if (Array.isArray(v7) && v7[0] != null) parts.push(`v7分市值影子 ${Number(v7[0]).toFixed(1)}${v7[1] ? ` (${v7[1]})` : ''}（仅对照）`);
  return [...parts, head].join(' · ');
}
export function scoreInfo(r, S) {
  const eff = effectiveDscore(r, S);
  if (eff == null) return { score: null, grade: null };
  const cc = !(S && S.zgClean === false) ? cleanCapOf(S, code6Of(r)) : null;
  let grade = (cc && cc[1]) ? String(cc[1]) : (r._dg || null);
  if (S && S.zgClean === false && grade !== 'S' && Number(eff) >= 65 && ['B', 'C', 'D'].includes(grade)) grade = 'A';
  return { score: Number(eff), grade };
}
export const scoreBarScale = (score) => (score != null && isFinite(Number(score)) ? (Math.max(4, Math.min(100, Math.round(Number(score)))) / 100).toFixed(2) : '0');
export const dsCell = (r, S) => { const { score, grade } = scoreInfo(r, S); return score == null ? '—' : `<b>${score.toFixed(1)}</b>${grade ? `<i class="sel-dsg g-${esc(grade)}">${esc(grade)}</i>` : ''}`; };
export function readHints(j) {
  return (j && !j.__error && j.available && j.map)
    ? { state: 'ok', map: j.map, cleanCaps: (j.clean_caps && typeof j.clean_caps === 'object') ? j.clean_caps : {}, v7Shadow: (j.v7_shadow && typeof j.v7_shadow === 'object') ? j.v7_shadow : {}, mlGrades: (j.mainline_grades && typeof j.mainline_grades === 'object') ? j.mainline_grades : {}, asof: j.asof || null, stale: !!j.stale, reason: '' }
    : { state: 'none', map: {}, cleanCaps: {}, v7Shadow: {}, mlGrades: {}, asof: null, stale: false, reason: (j && (j.__error || j.reason)) || '' };
}
export const readScore = (j) => (j && !j.__error && j.available && j.map)
  ? { state: 'ok', map: j.map, tags: j.tags || {}, caliber: j.caliber || '', asof: j.asof || null, stale: !!j.stale, reason: '' }
  : { state: 'none', map: {}, tags: {}, caliber: '', asof: null, stale: false, reason: (j && j.__error) ? (j.__status === 404 ? '未装载 score 插件（/api/p/score/map 404）' : String(j.__error)) : ((j && j.reason) || '打分数据不可用') };
export function attachScoreRows(d, sc) {
  const ok = sc && sc.state === 'ok';
  const fill = (rows) => { for (const r of (rows || [])) { const c6 = code6Of(r), hit = ok ? sc.map[c6] : null; r._ds = (hit && hit[0] != null) ? hit[0] : null; r._dg = (hit && hit[1]) || null; r._dp = (ok && sc.tags) ? (sc.tags[c6] || '') : ''; } };
  for (const g of ((d && d.groups) || [])) fill(g.rows);
  fill(((d && d.leader_pullback_watch) || {}).rows);
}
export function hitBadges(r) {
  const seen = new Set(), list = [], push = (b) => { if (b && b.label && !seen.has(b.label)) { seen.add(b.label); list.push(b); } };
  push(r.badge); (r.badges || []).forEach(push);
  return list.length ? list.map((b) => `<span class="sel-sg ${esc(b.cls)}" title="${esc(b.desc || '')}">${esc(b.label)}</span>`).join('') : '<span class="mut">—</span>';
}
export function roleBadge(r) {
  const role = r && r.role, k = role && (role.k || role.key);
  if (k !== 'leader' && k !== 'core') return '';
  const sec = role.sn || role.sector_name || '', rs = role.rs || role.reason || role.label || role.lb || '';
  return `<span class="sel-role ${esc(k)}" title="${esc((sec ? `${sec} · ` : '') + rs)}">${k === 'leader' ? '龙' : '军'}</span>`;
}
export function zgTags(r) {
  if (!r) return '';
  return (r.zg_tier === 1 ? '<span class="sel-zg t1" title="第一档精纯池：通过 v7 精纯公式 + 3道体检门 + F6跑赢U40均值">精纯</span>'
    : (r.zg_tier === 2 ? '<span class="sel-zg t2" title="第二档防空池补位：已剔除死鱼/大银行/蜈蚣图/60日翻倍/下跌废砖（含未达精纯或跑输U40均值降级）">补位</span>' : ''))
    + (r.zg && r.zg.wb ? '<span class="sel-zg wb" title="周线多头参考标签（仅展示，不作硬门槛）">周多</span>' : '');
}
export function gapWarnBadge(r, pctVal) {
  if (!r || pctVal == null || pctVal === '' || !isFinite(Number(pctVal))) return '';
  const g = r.group || '', prim = (Array.isArray(r.zg_strats) && r.zg_strats[0]) || '';
  return ((['B2', 'B3', '砖形图', '单针', 'BRICK', 'NEEDLE'].includes(g) || (g === '精选Top30' && prim && prim !== 'B1')) && Math.abs(Number(pctVal)) > 4.0)
    ? '<span class="sel-zg gap" title="开盘/实时涨跌超±4%：历史实测平均亏-7%~-9%，按纪律放弃不追">超4%弃</span>' : '';
}
export function conceptTip(con) {
  if (!con || !con.n) return '';
  const meta = [con.g && `${con.g}级`, con.m != null && `${con.m}只`, con.d5 != null && isFinite(Number(con.d5)) && `5日${Number(con.d5) >= 0 ? '+' : ''}${Number(con.d5).toFixed(2)}pp`].filter(Boolean);
  return `${CON_SRC_TEXT[con.src] || '所属概念'}：${con.n}${meta.length ? `（${meta.join(' · ')}）` : ''}${Array.isArray(con.more) && con.more.length ? `｜其余热门：${con.more.join('、')}` : ''}`;
}

export function sectorCell(sec, ml, con, tc) {
  const secObj = (typeof sec === 'string' && sec.trim()) ? { name: sec.trim() } : sec;
  const hasSec = !!(secObj && secObj.name), hasTc = !!(tc && tc.name && tc.name !== (secObj && secObj.name)), hasCon = !!(con && con.n);
  if (!hasSec && !hasCon && !hasTc) return '<span class="mut">—</span>';
  const lb = ml && (ml.lb || ml.label || (ml.c ? '走坏' : '')), bk = ml && (ml.k || ml.badge_key || (ml.c ? 'broken' : ''));
  const mlTag = (lb && bk) ? `<span class="sel-ml ${esc(bk)}" title="${esc(`${ml.g || ml.grade ? `${ml.g || ml.grade}级主线·` : ''}${ml.sn ? `${ml.sn}·` : ''}${lb}${ml.c && Array.isArray(ml.cn) && ml.cn.length ? `（涉及走坏：${ml.cn.join('、')}）` : ''}`)}">${esc(lb)}</span>` : '';
  const mlOnCon = !hasTc && hasCon && con.src === 'ml' && !!mlTag;
  const dk = hasSec && secObj.regime ? `<span class="sel-dk ${REGIME_CLS[secObj.regime] || 'cool'}" title="板块多空（0AMV 工作台双轨口径）">${esc(secObj.regime)}</span>` : '';
  const topHtml = `<div class="sel-sec-top"><span class="sel-sec-nm" title="${esc((secObj && secObj.code) || '')}">${esc(hasSec ? secObj.name : '—')}</span>${mlOnCon ? '' : mlTag}${dk}</div>`;
  if (hasTc) {
    const drv = tc.driver_name ? ` · 联动龙头 ${tc.driver_name}(${tc.driver_r != null ? tc.driver_r : '—'})` : '';
    return `${topHtml}<div class="sel-sec-con is-ml" title="${esc(`${tc.is_implicit ? '跨行业隐性认领主线' : '市场定价真实主线簇'}：${tc.name}（20日相关 ${tc.ew20 != null ? tc.ew20 : '—'} · 60日 ${tc.c60 != null ? tc.c60 : '—'}${drv}）`)}"><span class="sel-con-nm">${esc((tc.is_implicit ? '隐性·' : '实跟·') + tc.name)}</span></div>`;
  }
  return hasCon ? `${topHtml}<div class="sel-sec-con${con.src === 'ml' || con.src === 'role' ? ' is-ml' : ''}" title="${esc(conceptTip(con))}"><span class="sel-con-nm">${esc(con.n)}</span>${mlOnCon ? mlTag : ''}</div>` : topHtml;
}
export function hintCell(r, S) {
  const h = (S && S.hints && S.hints.state === 'ok') ? S.hints.map[code6Of(r)] : null, trap = v6TrapInfo(r, S);
  const gRaw = String((S && S.group) || ''), gBase = gRaw.startsWith('pc:') ? gRaw.slice(3) : gRaw;
  const ntypeBroken = !!(r.defense && r.defense.ntype_broken && RIGHT_SIDE_GROUPS.has(gBase));
  const hasRs = !!(r && isNum(r.rs_u40_20d));
  const rsNum = hasRs ? Number(r.rs_u40_20d) : null, rsWeak = hasRs && (r.rs_u40_ok === false || rsNum < 0);
  const rsChip = hasRs ? { cls: rsWeak ? 'warn' : 'rs', txt: `${rsWeak ? '跑输 ' : '跑赢 '}${rsNum >= 0 ? '+' : ''}${rsNum.toFixed(1)}%` } : null;
  const chips = [];
  if (trap) chips.push({ cls: 'bad is-trap', txt: '⚠ 好看的陷阱' });
  const render = (fb) => (chips.length ? `<div class="sel-hints">${chips.map((c) => `<span class="sel-htag ${c.cls}">${esc(c.txt)}</span>`).join('')}</div>` : `<span class="mut">${fb}</span>`);
  if (!h) { if (ntypeBroken) chips.push({ cls: 'warn', txt: '结构已破' }); if (rsChip) chips.push(rsChip); return render('—'); }
  const alerts = Array.isArray(h[2]) ? h[2] : [], wave = Number(h[1] || 0), highs = Array.isArray(h[3]) ? h[3] : [];
  const hasBad = !!trap || alerts.some((a) => a && a[0] === 'bad'), cap = trap ? 3 : 2;
  for (const a of alerts) { if (chips.length >= cap) break; if (a && a[1]) chips.push({ cls: a[0] === 'bad' ? 'bad' : 'warn', txt: a[1] }); }
  if (ntypeBroken && chips.length < cap) chips.push({ cls: 'warn', txt: '结构已破' });
  if (rsWeak && chips.length < 3) chips.push(rsChip);
  if (wave && WAVE_PILL[wave] && chips.length < 3) chips.push(WAVE_PILL[wave]);
  if (!hasBad) for (const hl of highs) { if (chips.length >= 3) break; if (hl) chips.push({ cls: CORE_HIGHLIGHTS.has(hl) ? 'core' : 'good', txt: hl }); }
  if (rsChip && !rsWeak && !trap) chips.push(rsChip);
  return render('平稳观察');
}
export function hintTip(r, S) {
  const h = (S && S.hints && S.hints.state === 'ok') ? S.hints.map[code6Of(r)] : null, parts = [], d = r.defense, trap = v6TrapInfo(r, S);
  if (trap) parts.push(`⚠ 好看的陷阱：纯量价形态匹配度 ${trap.score.toFixed(1)}%，但触发 v6 硬排雷红灯（${trap.reasons.join('、')}），严防高位出货/恶庄陷阱`);
  if (h) { if (h[4]) parts.push(h[4]); if (h[7] != null) parts.push(`板块核心分 ${Number(h[7]).toFixed(1)}${h[8] ? `（板块第${h[8]}名）` : ''}`); }
  if (r && isNum(r.rs_u40_20d)) { const n = Number(r.rs_u40_20d), wk = r.rs_u40_ok === false || n < 0; parts.push(`20日相对U40均值 ${wk ? '' : '+'}${n.toFixed(1)}%（${wk ? '跑输均值，不入精纯Tier-1' : '跑赢均值≥0%，F6达标'}）`); }
  if (d) { const t = d.distance_pct, lb = d.label || d.kind || '防线'; if (d.status === 'broken_all' || (t != null && Number(t) < 0)) parts.push(`止损参考：全破 ${pct(t)}`); else if (t != null) parts.push(`止损参考：${lb} ${pct(t)}`); }
  return parts.join('｜') || '暂无要点提示';
}

export function sparkSvg(r) {
  const s = r && r.spark;
  if (!s) return '<span class="mut">—</span>';
  const w = 92, h = 24, pad = 2, cs = s.close || [], ys = s.yellow || [], ws = s.white || [];
  const ok = (v) => v != null && isFinite(v), n = Math.max(cs.length, ys.length, ws.length), all = [], cl = [];
  for (let i = 0; i < n; i++) { if (ok(cs[i])) cl.push([i, cs[i]]); for (const v of [cs[i], ys[i], ws[i]]) if (ok(v)) all.push(v); }
  if (n < 2 || all.length < 2 || cl.length < 2) return '<span class="mut">—</span>';
  const lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);
  const span = hi > lo ? hi - lo : 1e-9, X = (i) => pad + (w - 2 * pad) * (i / (n - 1)), Y = (v) => pad + (h - 2 * pad) * (1 - (v - lo) / span);
  const poly = (arr, cls) => { const pts = []; for (let i = 0; i < arr.length && i < n; i++) if (ok(arr[i])) pts.push(`${X(i).toFixed(1)},${Y(arr[i]).toFixed(1)}`); return pts.length >= 2 ? `<polyline class="${cls}" points="${pts.join(' ')}"/>` : ''; };
  const stateOf = (i) => (!ok(cs[i]) || !ok(ys[i]) || !ok(ws[i]) ? 'na' : ((ws[i] > ys[i] && cs[i] > ys[i]) ? 'up' : 'down'));
  const segs = [];
  for (let i = 0; i < n; i++) {
    if (!ok(cs[i])) continue;
    const cls = stateOf(i), cur = segs[segs.length - 1], pt = [X(i), Y(cs[i])];
    if (cur && cur.cls === cls) cur.pts.push(pt); else segs.push({ cls, pts: (i > 0 && ok(cs[i - 1])) ? [[X(i - 1), Y(cs[i - 1])], pt] : [pt] });
  }
  const segHtml = segs.map((sg) => (sg.pts.length >= 2 ? '<polyline class="spc ' + sg.cls + '" points="' + sg.pts.map((q) => `${q[0].toFixed(1)},${q[1].toFixed(1)}`).join(' ') + '"/>' : '')).join('');
  const last = cl[cl.length - 1], segPct = cl[0][1] ? ((last[1] / cl[0][1] - 1) * 100) : 0;
  const tip = `近30交易日走势：收盘 ${segPct >= 0 ? '+' : ''}${segPct.toFixed(1)}%；红=多头（白线在黄线之上 且 收盘在黄线之上），绿=空头，灰=黄/白线缺值；橙=黄线，浅灰=白线`;
  return `<svg class="sel-spk ${last[1] >= cl[0][1] ? 'up' : 'down'}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="近30交易日走势"><title>${esc(tip)}</title>` + poly(ws, 'spw') + poly(ys, 'spy') + segHtml + `<circle class="${stateOf(last[0])}" cx="${X(last[0]).toFixed(1)}" cy="${Y(last[1]).toFixed(1)}" r="1.8"/></svg>`;
}
