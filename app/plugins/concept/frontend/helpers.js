// 题材图谱 · 产业链追踪 · 纯数据规整、过滤、阶段热度分级、入参定位与成分股 K 线池构建（import 期零 DOM 副作用）
export const CONCEPT_HERO_TITLE = '题材图谱 · 产业链追踪';
export const CONCEPT_SCOPE_TIP = '聚焦手工维护的核心题材催化演进、上游→中游→下游产业链映射与多股并列看盘；同花顺 390 概念资金异动榜请切「板块 → 概念」层';
export const VIEWS = [['active', '活跃'], ['watch', '观察池'], ['chain', '链位'], ['archived', '已归档']];
export const HEAT_FILTERS = [['all', '全部'], ['hot', '主升/催化'], ['warm', '分歧/兑现'], ['cool', '降温/蓄势']];
export const WATCH_FILTERS = [['all', '全部'], ['bull', '偏多'], ['bear', '偏空'], ['na', '待定']];
export const CHAIN_FILTERS = [['all', '全部'], ['linked', '关联概念'], ['stocked', '含可点标的']];
export const CHAIN_SPLIT = /[/、]/;

const GUIDE_LABELS = ['原因', '缺文件', '缺产物', '放这里', '怎么生成', '怎么产', '兜底'];
const POS_KEYS = ['独立主线', '主升', '量产', '点火', '上行', '回补', '进场', '改善', '站线', '扩张'];
const NEG_KEYS = ['破位', '失守', '回吐', '证伪', '未进', '未起', '转出', '续撤', '降温', '退潮', '跟跌'];
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const HEAT_CFG = { hot: { base: 88, min: 76, max: 96, label: '主升/催化' }, warm: { base: 56, min: 40, max: 72, label: '分歧/兑现' }, cool: { base: 26, min: 16, max: 36, label: '降温/蓄势' } };
const WATCH_BIAS = { bull: { kind: 'bull', cls: 'is-bull', label: '偏多', pct: 78 }, bear: { kind: 'bear', cls: 'is-bear', label: '偏空', pct: 28 }, na: { kind: 'na', cls: 'is-na', label: '观察中', pct: 50 } };

export const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
export const errText = (e) => (e && e.message) ? e.message : String(e || '未知错误');
export const conceptKeyOf = (view, item, idx = 0) => (item ? `${view || 'active'}:${String(item.slug || item.name || ('row_' + idx)).trim()}` : '');
export const watchBiasInfo = (item) => ({ ...(WATCH_BIAS[item && item.kind] || WATCH_BIAS.na) });

export function normalizeStockCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.includes('.') || !/^\d{6}$/.test(s)) return s;
  return s + (s.startsWith('920') || s[0] === '4' || s[0] === '8' ? '.BJ' : (['6', '5', '9'].includes(s[0]) ? '.SH' : '.SZ'));
}

export const isIndexCode = (code) => { const c = String(code || '').trim().toUpperCase(); return !!c && (/\.TI$/i.test(c) || /^399\d{3}\.SZ$/i.test(c) || /^(?:000|880|881|999)\d{3}\.SH$/i.test(c)); };
export const isPlayableStockCode = (code) => { const c = normalizeStockCode(code); return !!c && !isIndexCode(c) && /^[0236]\d{5}\.(?:SH|SZ|BJ)$/i.test(c); };
export const splitWatchTitle = (raw) => {
  const s = String(raw || '').trim(), idx = s.search(/[（(]/);
  return !s ? { title: '—', note: '' } : idx <= 0 ? { title: s, note: '' } : { title: s.slice(0, idx).trim() || s, note: s.slice(idx).replace(/^[（(]+|[）)]+$/g, '').trim() };
};

export function heatInfo(item) {
  const heat = (item && HEAT_CFG[item.heat]) ? item.heat : 'cool', cfg = HEAT_CFG[heat];
  const stage = String((item && (item.stage_short || item.stage)) || '');
  const adj = (POS_KEYS.filter((k) => stage.includes(k)).length - NEG_KEYS.filter((k) => stage.includes(k)).length) * 4;
  return { heat, cls: 'is-' + heat, label: cfg.label, pct: Math.max(cfg.min, Math.min(cfg.max, cfg.base + adj)) };
}

export function detailItems(detail, raw) {
  if (Array.isArray(detail) && detail.length) {
    return detail.map((o) => {
      const it = o || {}, code = it.code || '';
      return { name: it.name, code, kind: it.kind || (code ? 'stock' : 'label'), in_group: it.in_group === true };
    });
  }
  return String(raw == null ? '' : raw).split(CHAIN_SPLIT).map((s) => s.trim()).filter(Boolean).map((name) => ({ name, code: '', kind: 'label', in_group: false }));
}

export function chainStatusMap(data) {
  const m = new Map(), d = data || {};
  for (const w of (d.watch || [])) {
    const full = String(w.name || '').trim(), base = splitWatchTitle(w.name).title.trim();
    const info = { cls: w.kind === 'bull' ? 'bull' : (w.kind === 'bear' ? 'bear' : 'cool'), txt: '观察' + (w.kind === 'bull' ? '·偏多' : (w.kind === 'bear' ? '·偏空' : '')) };
    if (full) m.set(full, info);
    if (base && !m.has(base)) m.set(base, info);
  }
  for (const a of (d.active || [])) {
    const key = String(a.name || '').trim();
    if (key) m.set(key, { cls: a.heat || 'cool', txt: a.stage_short || a.stage || '活跃' });
  }
  return m;
}

export function normConceptToken(raw) {
  const s = String(raw || '').trim().toLowerCase().replace(/[\s\u3000]+/g, '')
    .replace(/\uff08/g, '(').replace(/\uff09/g, ')').replace(/[\u2160-\u216b]+$/g, '');
  return s.length > 2 && (s.endsWith('概念') || s.endsWith('板块')) ? s.slice(0, -2) : s;
}
export function normSectorCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s) return '';
  return /^(?:88\d|999)\d{3}$/.test(s) ? s + '.TI' : s;
}
const normLoose = (raw) => String(raw || '').trim().toLowerCase().replace(/[\s\u3000·・/、]+/g, '');
const sameName = (nm, target, base) => {
  const s = String(nm || '').trim();
  if (!s) return false;
  if (s === target || s === base) return true;
  const ns = normLoose(s);
  return !!ns && (ns === normLoose(target) || (!!base && ns === normLoose(base)));
};

export function findMatchingChain(item, data) {
  if (!item || !data || !Array.isArray(data.chain)) return null;
  const target = String(item.name || '').trim(), base = splitWatchTitle(target).title.trim();
  return data.chain.find((c) => c && sameName(c.name, target, base)) || null;
}

export function findMatchingConceptMeta(name, data) {
  const target = String(name || '').trim(), base = splitWatchTitle(target).title.trim();
  if (!target || !data) return null;
  for (const view of ['active', 'archived']) {
    const hit = (data[view] || []).find((x) => sameName(x.name, target, base));
    if (hit) return { view, item: hit };
  }
  return null;
}

function pushStock(out, seen, name, code, role) {
  const norm = normalizeStockCode(code);
  if (!isPlayableStockCode(norm) || seen[norm]) return;
  seen[norm] = 1;
  out.push({ code: norm, name: String(name || norm).trim() || norm, role: role || '成分股' });
}

const targetsOf = (item) => ((Array.isArray(item.targets_detail) && item.targets_detail.length) ? item.targets_detail : (item.targets || []).map((t) => ({ name: t, code: '' })));
const pushTargets = (out, seen, item) => { for (const t of targetsOf(item)) if (t && t.code) pushStock(out, seen, t.name, t.code, '核心'); };
const pushChainStocks = (out, seen, ch) => {
  if (!ch) return;
  for (const [role, det, raw] of [['上游', ch.up_detail, ch.up], ['中游', ch.mid_detail, ch.mid], ['下游', ch.down_detail, ch.down]]) {
    for (const it of detailItems(det, raw)) if (it && it.code) pushStock(out, seen, it.name, it.code, role);
  }
};

export function buildConceptStockPool(view, item, data) {
  if (!item) return [];
  const out = [], seen = Object.create(null);
  const m = (view === 'chain' || view === 'watch') ? findMatchingConceptMeta(item.name, data) : null;
  if (view === 'active' || view === 'archived') pushTargets(out, seen, item);
  else if (view === 'chain') pushChainStocks(out, seen, item);
  if (m && m.item) pushTargets(out, seen, m.item);
  if (view !== 'chain') pushChainStocks(out, seen, findMatchingChain(item, data));
  return out;
}

export function collectStocksFromHtml(container) {
  if (!container || !container.querySelectorAll) return [];
  const out = [], seen = Object.create(null);
  for (const el of container.querySelectorAll('[data-open-kline]')) pushStock(out, seen, el.getAttribute('data-open-name') || el.textContent || '', el.getAttribute('data-open-kline') || '', '笔记提及');
  return out;
}
export function countConceptTargets(view, item, data) {
  if (!item) return { total: 0, playable: 0, unresolved: 0 };
  const pool = buildConceptStockPool(view, item, data);
  if (view !== 'active') return { total: pool.length, playable: pool.length, unresolved: 0 };
  const det = targetsOf(item);
  return { total: Math.max(det.length, pool.length), playable: pool.length, unresolved: det.filter((t) => !t || !t.code).length };
}
function searchHaystack(view, item, data) {
  if (!item) return '';
  const fp = (arr) => (arr || []).map((x) => (x && `${x.name} ${x.code}`) || '');
  const parts = view === 'active'
    ? [item.name, item.stage, item.stage_short, item.logic, item.duration, item.next_node, ...(item.targets || []), ...fp(item.targets_detail), ...fp(item.sectors_list)]
    : view === 'watch' ? [item.name, item.sectors, item.amv, item.question, ...fp(item.sectors_list)]
      : view === 'chain' ? [item.name, item.up, item.mid, item.down] : [item.name, item.note];
  const ch = view === 'active' ? findMatchingChain(item, data) : null;
  if (ch) parts.push(ch.up, ch.mid, ch.down);
  return parts.filter(Boolean).join(' ').toLowerCase();
}
export function filterPoolItems(view, data, { q = '', filter = 'all' } = {}) {
  const d = data || {}, list = Array.isArray(d[view]) ? d[view] : [], kw = String(q || '').trim().toLowerCase(), statusMap = view === 'chain' ? chainStatusMap(d) : null;
  return list.filter((item) => {
    if (filter && filter !== 'all') {
      if (view === 'active' && (item.heat || 'cool') !== filter) return false;
      if (view === 'watch' && (item.kind || 'na') !== filter) return false;
      if (view === 'chain' && ((filter === 'linked' && !statusMap.get(String(item.name || '').trim())) || (filter === 'stocked' && !buildConceptStockPool('chain', item, d).length))) return false;
    }
    return !kw || searchHaystack(view, item, d).includes(kw);
  });
}

function itemSectorCodes(view, item) {
  if (!item) return [];
  const codes = new Set();
  for (const s of (item.sectors_list || [])) if (s && s.code) codes.add(normSectorCode(s.code));
  if (item.mainline && item.mainline.code) codes.add(normSectorCode(item.mainline.code));
  if (view === 'watch') {
    for (const c of (item.codes || [])) if (c) codes.add(normSectorCode(c));
    for (const m of String(item.sectors || '').matchAll(/\b((?:88\d|999)\d{3})(?:\.TI)?\b/gi)) codes.add(m[1].toUpperCase() + '.TI');
  }
  return [...codes].filter(Boolean);
}

const itemTokens = (item) => {
  if (!item) return [];
  const base = splitWatchTitle(item.name || '').title;
  return [item.slug, item.name, base, ...String(base || '').split(/[/、·・]/)].map(normConceptToken).filter((t) => t.length >= 2);
};

export function resolveIncomingConceptArgs(args, data) {
  if (!args || typeof args !== 'object' || !data) return null;
  const rawSlug = String(args.slug || args.concept || args.name || '').trim();
  const rawSecName = String(args.sectorName || '').trim(), rawQ = String(args.q || '').trim();
  const rawView = String(args.view || '').trim(), validView = VIEWS.some(([k]) => k === rawView) ? rawView : '';
  let prefView = '', want = rawSlug;
  const pm = rawSlug.match(/^(active|watch|chain|archived):(.+)$/);
  if (pm) { prefView = pm[1]; want = pm[2].trim(); }
  let secCode = normSectorCode(args.sectorCode || args.code || '');
  if (!secCode && /^(?:88\d|999)\d{3}(?:\.TI)?$/i.test(want)) secCode = normSectorCode(want);
  if (want === '__all__' || (!want && !secCode && !rawSecName && !rawQ && validView)) {
    const v = validView || 'active', arr = Array.isArray(data[v]) ? data[v] : [];
    return { matched: true, view: v, selectedKey: arr.length ? conceptKeyOf(v, arr[0], 0) : '', item: arr[0] || null, matchedBy: 'view', fromSector: rawSecName };
  }
  if (!want && !secCode && !rawSecName && !rawQ) return null;
  const order = prefView ? [prefView, ...['active', 'archived', 'chain', 'watch'].filter((v) => v !== prefView)]
    : (validView ? [validView, ...['active', 'archived', 'chain', 'watch'].filter((v) => v !== validView)] : ['active', 'archived', 'chain', 'watch']);
  const pick = (vKey, idx) => { const item = data[vKey][idx]; return { matched: true, view: vKey, selectedKey: conceptKeyOf(vKey, item, idx), item, fromSector: rawSecName || want }; };
  if (want) {
    const wantBase = splitWatchTitle(want).title;
    for (const vKey of order) {
      const arr = Array.isArray(data[vKey]) ? data[vKey] : [];
      const idx = arr.findIndex((x) => x && (x.slug === want || sameName(x.name, want, wantBase) || sameName(splitWatchTitle(x.name).title, want, wantBase)));
      if (idx >= 0) return { ...pick(vKey, idx), matchedBy: 'exact' };
    }
  }
  const tks = [...new Set([want, rawSecName].map((s) => normConceptToken(splitWatchTitle(s).title)).filter((t) => t.length >= 2))];
  if (secCode) {
    const codeHits = [];
    for (const vKey of ['active', 'archived', 'watch']) {
      const arr = Array.isArray(data[vKey]) ? data[vKey] : [];
      arr.forEach((x, idx) => { if (x && itemSectorCodes(vKey, x).includes(secCode)) codeHits.push({ vKey, idx, x }); });
    }
    if (!codeHits.length && data.sector_map?.codes?.[secCode]) {
      const mapped = String(data.sector_map.codes[secCode]).trim(), mb = splitWatchTitle(mapped).title;
      for (const vKey of ['active', 'watch', 'archived']) {
        const arr = Array.isArray(data[vKey]) ? data[vKey] : [];
        const idx = arr.findIndex((x) => x && (sameName(x.name, mapped, mb) || sameName(splitWatchTitle(x.name).title, mapped, mb)));
        if (idx >= 0) codeHits.push({ vKey, idx, x: arr[idx] });
      }
    }
    if (codeHits.length) {
      const best = (tks.length && codeHits.find((h) => itemTokens(h.x).some((t) => tks.includes(t)))) || codeHits[0];
      return { ...pick(best.vKey, best.idx), matchedBy: 'sectorCode' };
    }
  }
  if (tks.length) {
    for (const vKey of order) {
      const arr = Array.isArray(data[vKey]) ? data[vKey] : [];
      const idx = arr.findIndex((x) => x && itemTokens(x).some((t) => tks.includes(t)));
      if (idx >= 0) return { ...pick(vKey, idx), matchedBy: 'token' };
    }
  }
  for (const cand of [want, rawSecName, rawQ]) {
    const kw = normConceptToken(splitWatchTitle(cand).title) || String(cand || '').trim().toLowerCase();
    if (kw.length < 2) continue;
    for (const vKey of ['active', 'chain', 'archived', 'watch']) {
      const arr = Array.isArray(data[vKey]) ? data[vKey] : [];
      const idx = arr.findIndex((x) => x && searchHaystack(vKey, x, data).includes(kw));
      if (idx >= 0) return { ...pick(vKey, idx), matchedBy: 'haystack' };
    }
  }
  const fb = rawQ || want || rawSecName;
  return { matched: false, view: validView || 'active', selectedKey: '', item: null, queryFallback: fb, fromSector: rawSecName || fb };
}
export function guideHtml(title, detail, foot) {
  const rows = String(detail == null ? '' : detail).split(/\r?\n/).map((x) => x.trim()).filter(Boolean).map((txt) => {
    const lb = GUIDE_LABELS.find((x) => txt.startsWith(x + '：'));
    return lb ? `<div class="cp-guide-row"><span class="cp-guide-lb">${esc(lb)}</span><span class="cp-guide-v">${esc(txt.slice(lb.length + 1))}</span></div>` : `<p class="cp-guide-intro">${esc(txt)}</p>`;
  }).join('');
  return `<div class="cp-guide pv-card card"><h2 class="cp-guide-h">${esc(title)}</h2>${rows}${foot ? `<div class="cp-guide-foot">${esc(foot)}</div>` : ''}</div>`;
}
