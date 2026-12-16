// 概念追踪 · 纯数据规整、过滤、阶段热度分级与成分股 K 线池构建（import 期零 DOM 副作用）

export const VIEWS = [['active', '活跃'], ['watch', '观察池'], ['chain', '链位'], ['archived', '已归档']];
export const HEAT_FILTERS = [['all', '全部'], ['hot', '主升/催化'], ['warm', '分歧/兑现'], ['cool', '降温/蓄势']];
export const WATCH_FILTERS = [['all', '全部'], ['bull', '偏多'], ['bear', '偏空'], ['na', '待定']];
export const CHAIN_FILTERS = [['all', '全部'], ['linked', '关联概念'], ['stocked', '含可点标的']];
export const CHAIN_SPLIT = /[/、]/;

const GUIDE_LABELS = ['原因', '缺文件', '缺产物', '放这里', '怎么生成', '怎么产', '兜底'];
const POSITIVE_STAGE_KEYS = ['独立主线', '主升', '量产', '点火', '上行', '回补', '进场', '改善', '站线', '扩张'];
const NEGATIVE_STAGE_KEYS = ['破位', '失守', '回吐', '证伪', '未进', '未起', '转出', '续撤', '降温', '退潮', '跟跌'];
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const HEAT_CFG = {
  hot: { base: 88, min: 76, max: 96, label: '主升/催化' },
  warm: { base: 56, min: 40, max: 72, label: '分歧/兑现' },
  cool: { base: 26, min: 16, max: 36, label: '降温/蓄势' },
};
const WATCH_BIAS = {
  bull: { kind: 'bull', cls: 'is-bull', label: '偏多', pct: 78 },
  bear: { kind: 'bear', cls: 'is-bear', label: '偏空', pct: 28 },
  na: { kind: 'na', cls: 'is-na', label: '观察中', pct: 50 },
};

export const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
export const errText = (e) => (e && e.message) ? e.message : String(e || '未知错误');

export function normalizeStockCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.includes('.') || !/^\d{6}$/.test(s)) return s;
  if (s.startsWith('920') || s[0] === '4' || s[0] === '8') return s + '.BJ';
  return s + (['6', '5', '9'].includes(s[0]) ? '.SH' : '.SZ');
}

export function isIndexCode(code) {
  const c = String(code || '').trim().toUpperCase();
  return !!c && (/\.TI$/i.test(c) || /^399\d{3}\.SZ$/i.test(c) || /^(?:000|880|881|999)\d{3}\.SH$/i.test(c));
}

export function isPlayableStockCode(code) {
  const c = normalizeStockCode(code);
  return !!c && !isIndexCode(c) && /^[0236]\d{5}\.(?:SH|SZ|BJ)$/i.test(c);
}

export function splitWatchTitle(raw) {
  const s = String(raw || '').trim();
  if (!s) return { title: '—', note: '' };
  const idx = s.search(/[（(]/);
  if (idx <= 0) return { title: s, note: '' };
  return { title: s.slice(0, idx).trim() || s, note: s.slice(idx).replace(/^[（(]+|[）)]+$/g, '').trim() };
}

export function conceptKeyOf(view, item, idx = 0) {
  return item ? `${view || 'active'}:${String(item.slug || item.name || ('row_' + idx)).trim()}` : '';
}

export function heatInfo(item) {
  const heat = (item && HEAT_CFG[item.heat]) ? item.heat : 'cool';
  const cfg = HEAT_CFG[heat];
  const stage = String((item && (item.stage_short || item.stage)) || '');
  const adj = POSITIVE_STAGE_KEYS.filter((k) => stage.includes(k)).length * 4
    - NEGATIVE_STAGE_KEYS.filter((k) => stage.includes(k)).length * 4;
  return { heat, cls: 'is-' + heat, label: cfg.label, pct: Math.max(cfg.min, Math.min(cfg.max, cfg.base + adj)) };
}

export function watchBiasInfo(item) {
  return { ...(WATCH_BIAS[item && item.kind] || WATCH_BIAS.na) };
}

export function detailItems(detail, raw) {
  if (Array.isArray(detail) && detail.length) {
    return detail.map((o) => {
      const it = o || {};
      const code = it.code || '';
      return { name: it.name, code, kind: it.kind || (code ? 'stock' : 'label'), in_group: it.in_group === true };
    });
  }
  return String(raw == null ? '' : raw).split(CHAIN_SPLIT).map((s) => s.trim()).filter(Boolean)
    .map((name) => ({ name, code: '', kind: 'label', in_group: false }));
}

export function chainStatusMap(data) {
  const m = new Map();
  const d = data || {};
  for (const w of (d.watch || [])) {
    const full = String(w.name || '').trim();
    const base = splitWatchTitle(w.name).title.trim();
    const info = {
      cls: w.kind === 'bull' ? 'bull' : (w.kind === 'bear' ? 'bear' : 'cool'),
      txt: '观察' + (w.kind === 'bull' ? '·偏多' : (w.kind === 'bear' ? '·偏空' : '')),
    };
    if (full) m.set(full, info);
    if (base && !m.has(base)) m.set(base, info);
  }
  for (const a of (d.active || [])) {
    const key = String(a.name || '').trim();
    if (key) m.set(key, { cls: a.heat || 'cool', txt: a.stage_short || a.stage || '活跃' });
  }
  return m;
}

export function findMatchingChain(item, data) {
  if (!item || !data || !Array.isArray(data.chain)) return null;
  const target = String(item.name || '').trim();
  const base = splitWatchTitle(target).title.trim();
  return data.chain.find((c) => {
    const nm = String((c && c.name) || '').trim();
    return nm && (nm === target || nm === base);
  }) || null;
}

export function findMatchingConceptMeta(name, data) {
  const target = String(name || '').trim();
  const base = splitWatchTitle(target).title.trim();
  if (!target || !data) return null;
  for (const view of ['active', 'archived']) {
    const hit = (data[view] || []).find((x) => {
      const nm = String(x.name || '').trim();
      return nm === target || nm === base;
    });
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

function pushTargets(out, seen, item) {
  const det = (Array.isArray(item.targets_detail) && item.targets_detail.length)
    ? item.targets_detail
    : (item.targets || []).map((t) => ({ name: t, code: '' }));
  for (const t of det) if (t && t.code) pushStock(out, seen, t.name, t.code, '核心');
}

function pushChainStocks(out, seen, chainItem) {
  if (!chainItem) return;
  for (const [role, det, raw] of [
    ['上游', chainItem.up_detail, chainItem.up],
    ['本环节', chainItem.mid_detail, chainItem.mid],
    ['下游', chainItem.down_detail, chainItem.down],
  ]) {
    for (const it of detailItems(det, raw)) if (it && it.code) pushStock(out, seen, it.name, it.code, role);
  }
}

export function buildConceptStockPool(view, item, data) {
  if (!item) return [];
  const out = [];
  const seen = Object.create(null);
  if (view === 'active') {
    pushTargets(out, seen, item);
    pushChainStocks(out, seen, findMatchingChain(item, data));
  } else if (view === 'chain') {
    pushChainStocks(out, seen, item);
    const m = findMatchingConceptMeta(item.name, data);
    if (m && m.view === 'active' && m.item) pushTargets(out, seen, m.item);
  } else if (view === 'archived') {
    pushChainStocks(out, seen, findMatchingChain(item, data));
  } else if (view === 'watch') {
    const m = findMatchingConceptMeta(item.name, data);
    if (m && m.view === 'active' && m.item) pushTargets(out, seen, m.item);
    pushChainStocks(out, seen, findMatchingChain(item, data));
  }
  return out;
}

export function collectStocksFromHtml(container) {
  if (!container || !container.querySelectorAll) return [];
  const out = [];
  const seen = Object.create(null);
  for (const el of container.querySelectorAll('[data-open-kline]')) {
    pushStock(out, seen, el.getAttribute('data-open-name') || el.textContent || '', el.getAttribute('data-open-kline') || '', '笔记提及');
  }
  return out;
}

export function countConceptTargets(view, item, data) {
  if (!item) return { total: 0, playable: 0, unresolved: 0 };
  const pool = buildConceptStockPool(view, item, data);
  if (view !== 'active') return { total: pool.length, playable: pool.length, unresolved: 0 };
  const det = (Array.isArray(item.targets_detail) && item.targets_detail.length)
    ? item.targets_detail : (item.targets || []).map((t) => ({ name: t, code: '' }));
  return { total: Math.max(det.length, pool.length), playable: pool.length, unresolved: det.filter((t) => !t || !t.code).length };
}

function searchHaystack(view, item, data) {
  if (!item) return '';
  const fmtPair = (arr) => (arr || []).map((x) => (x && `${x.name} ${x.code}`) || '');
  const parts = view === 'active'
    ? [item.name, item.stage, item.stage_short, item.logic, item.duration, item.next_node,
      ...(item.targets || []), ...fmtPair(item.targets_detail), ...fmtPair(item.sectors_list)]
    : view === 'watch' ? [item.name, item.sectors, item.amv, item.question, ...fmtPair(item.sectors_list)]
      : view === 'chain' ? [item.name, item.up, item.mid, item.down] : [item.name, item.note];
  if (view === 'active') {
    const ch = findMatchingChain(item, data);
    if (ch) parts.push(ch.up, ch.mid, ch.down);
  }
  return parts.filter(Boolean).join(' ').toLowerCase();
}

export function filterPoolItems(view, data, { q = '', filter = 'all' } = {}) {
  const d = data || {};
  const list = Array.isArray(d[view]) ? d[view] : [];
  const kw = String(q || '').trim().toLowerCase();
  const statusMap = view === 'chain' ? chainStatusMap(d) : null;
  return list.filter((item) => {
    if (filter && filter !== 'all') {
      if (view === 'active' && (item.heat || 'cool') !== filter) return false;
      if (view === 'watch' && (item.kind || 'na') !== filter) return false;
      if (view === 'chain') {
        if (filter === 'linked' && !statusMap.get(String(item.name || '').trim())) return false;
        if (filter === 'stocked' && buildConceptStockPool('chain', item, d).length === 0) return false;
      }
    }
    return !kw || searchHaystack(view, item, d).includes(kw);
  });
}

export function guideHtml(title, detail, foot) {
  const rows = String(detail == null ? '' : detail).split(/\r?\n/).map((x) => x.trim()).filter(Boolean).map((txt) => {
    const lb = GUIDE_LABELS.find((x) => txt.startsWith(x + '：'));
    return lb
      ? `<div class="cp-guide-row"><span class="cp-guide-lb">${esc(lb)}</span><span class="cp-guide-v">${esc(txt.slice(lb.length + 1))}</span></div>`
      : `<p class="cp-guide-intro">${esc(txt)}</p>`;
  }).join('');
  return `<div class="cp-guide pv-card card"><h2 class="cp-guide-h">${esc(title)}</h2>${rows}${foot ? `<div class="cp-guide-foot">${esc(foot)}</div>` : ''}</div>`;
}
