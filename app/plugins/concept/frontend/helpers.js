// 概念追踪 · 纯数据规整、过滤、阶段热度分级与成分股 K 线池构建（import 期零 DOM 副作用）

export const VIEWS = [
  ['active', '活跃'],
  ['watch', '观察池'],
  ['chain', '链位'],
  ['archived', '已归档'],
];

export const HEAT_FILTERS = [
  ['all', '全部'],
  ['hot', '主升/催化'],
  ['warm', '分歧/兑现'],
  ['cool', '降温/蓄势'],
];

export const WATCH_FILTERS = [
  ['all', '全部'],
  ['bull', '偏多'],
  ['bear', '偏空'],
  ['na', '待定'],
];

export const CHAIN_FILTERS = [
  ['all', '全部'],
  ['linked', '关联概念'],
  ['stocked', '含可点标的'],
];

export const CHAIN_SPLIT = /[/、]/;

const GUIDE_LABELS = ['原因', '缺文件', '缺产物', '放这里', '怎么生成', '怎么产', '兜底'];
const POSITIVE_STAGE_KEYS = ['独立主线', '主升', '量产', '点火', '上行', '回补', '进场', '改善', '站线', '扩张'];
const NEGATIVE_STAGE_KEYS = ['破位', '失守', '回吐', '证伪', '未进', '未起', '转出', '续撤', '降温', '退潮', '跟跌'];

export function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[c]));
}

export function errText(e) {
  return (e && e.message) ? e.message : String(e || '未知错误');
}

export function normalizeStockCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s) return '';
  if (s.includes('.')) return s;
  if (!/^\d{6}$/.test(s)) return s;
  if (s.startsWith('920') || s.startsWith('4') || s.startsWith('8')) return s + '.BJ';
  if (s.startsWith('6') || s.startsWith('5') || s.startsWith('9')) return s + '.SH';
  return s + '.SZ';
}

export function isIndexCode(code) {
  const c = String(code || '').trim().toUpperCase();
  if (!c) return false;
  return /\.TI$/i.test(c) || /^399\d{3}\.SZ$/i.test(c) || /^(?:000|880|881|999)\d{3}\.SH$/i.test(c);
}

export function isPlayableStockCode(code) {
  const c = normalizeStockCode(code);
  if (!c || isIndexCode(c)) return false;
  return /^[0236]\d{5}\.(?:SH|SZ|BJ)$/i.test(c);
}

export function splitWatchTitle(raw) {
  const s = String(raw || '').trim();
  if (!s) return { title: '—', note: '' };
  const idx = s.search(/[（(]/);
  if (idx <= 0) return { title: s, note: '' };
  const title = s.slice(0, idx).trim();
  const note = s.slice(idx).replace(/^[（(]+|[）)]+$/g, '').trim();
  return { title: title || s, note };
}

export function conceptKeyOf(view, item, idx = 0) {
  if (!item) return '';
  const base = String(item.slug || item.name || ('row_' + idx)).trim();
  return String(view || 'active') + ':' + base;
}

export function heatInfo(item) {
  const heatRaw = item && item.heat;
  const heat = (heatRaw === 'hot' || heatRaw === 'warm' || heatRaw === 'cool') ? heatRaw : 'cool';
  const stage = String((item && (item.stage_short || item.stage)) || '');
  let base = heat === 'hot' ? 88 : (heat === 'warm' ? 56 : 26);
  let adj = 0;
  for (let i = 0; i < POSITIVE_STAGE_KEYS.length; i++) {
    if (stage.includes(POSITIVE_STAGE_KEYS[i])) adj += 4;
  }
  for (let i = 0; i < NEGATIVE_STAGE_KEYS.length; i++) {
    if (stage.includes(NEGATIVE_STAGE_KEYS[i])) adj -= 4;
  }
  const minPct = heat === 'hot' ? 76 : (heat === 'warm' ? 40 : 16);
  const maxPct = heat === 'hot' ? 96 : (heat === 'warm' ? 72 : 36);
  const pct = Math.max(minPct, Math.min(maxPct, base + adj));
  const label = heat === 'hot' ? '主升/催化' : (heat === 'warm' ? '分歧/兑现' : '降温/蓄势');
  return { heat, cls: 'is-' + heat, label, pct };
}

export function watchBiasInfo(item) {
  const kind = item && item.kind === 'bull' ? 'bull' : (item && item.kind === 'bear' ? 'bear' : 'na');
  if (kind === 'bull') return { kind, cls: 'is-bull', label: '偏多', pct: 78 };
  if (kind === 'bear') return { kind, cls: 'is-bear', label: '偏空', pct: 28 };
  return { kind, cls: 'is-na', label: '观察中', pct: 50 };
}

export function detailItems(detail, raw) {
  const arr = Array.isArray(detail) ? detail : [];
  if (arr.length) {
    return arr.map((o) => {
      const it = o || {};
      const code = it.code || '';
      return {
        name: it.name,
        code,
        kind: it.kind || (code ? 'stock' : 'label'),
        in_group: it.in_group === true,
      };
    });
  }
  return String(raw == null ? '' : raw)
    .split(CHAIN_SPLIT)
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) => ({ name: s, code: '', kind: 'label', in_group: false }));
}

export function chainStatusMap(data) {
  const m = new Map();
  const d = data || {};
  for (const w of (d.watch || [])) {
    const key = splitWatchTitle(w.name).title.trim();
    const fullKey = String(w.name || '').trim();
    const info = {
      cls: w.kind === 'bull' ? 'bull' : (w.kind === 'bear' ? 'bear' : 'cool'),
      txt: '观察' + (w.kind === 'bull' ? '·偏多' : (w.kind === 'bear' ? '·偏空' : '')),
    };
    if (fullKey) m.set(fullKey, info);
    if (key && !m.has(key)) m.set(key, info);
  }
  for (const a of (d.active || [])) {
    const key = String(a.name || '').trim();
    if (key) {
      m.set(key, {
        cls: a.heat || 'cool',
        txt: a.stage_short || a.stage || '活跃',
      });
    }
  }
  return m;
}

export function findMatchingChain(item, data) {
  if (!item || !data || !Array.isArray(data.chain)) return null;
  const target = String(item.name || '').trim();
  const baseTarget = splitWatchTitle(target).title.trim();
  return data.chain.find((c) => {
    const cname = String((c && c.name) || '').trim();
    return cname && (cname === target || cname === baseTarget);
  }) || null;
}

export function findMatchingConceptMeta(name, data) {
  const target = String(name || '').trim();
  const base = splitWatchTitle(target).title.trim();
  if (!target || !data) return null;
  for (const a of (data.active || [])) {
    const nm = String(a.name || '').trim();
    if (nm === target || nm === base) return { view: 'active', item: a };
  }
  for (const ar of (data.archived || [])) {
    const nm = String(ar.name || '').trim();
    if (nm === target || nm === base) return { view: 'archived', item: ar };
  }
  return null;
}

function pushStockToPool(out, seen, name, code, role) {
  const norm = normalizeStockCode(code);
  if (!isPlayableStockCode(norm) || seen[norm]) return;
  seen[norm] = 1;
  out.push({
    code: norm,
    name: String(name || norm).trim() || norm,
    role: role || '成分股',
  });
}

function pushChainStocks(out, seen, chainItem) {
  if (!chainItem) return;
  const segs = [
    ['上游', detailItems(chainItem.up_detail, chainItem.up)],
    ['本环节', detailItems(chainItem.mid_detail, chainItem.mid)],
    ['下游', detailItems(chainItem.down_detail, chainItem.down)],
  ];
  for (let i = 0; i < segs.length; i++) {
    const role = segs[i][0];
    const items = segs[i][1];
    for (let j = 0; j < items.length; j++) {
      const it = items[j];
      if (it && it.code) pushStockToPool(out, seen, it.name, it.code, role);
    }
  }
}

export function buildConceptStockPool(view, item, data) {
  if (!item) return [];
  const out = [];
  const seen = Object.create(null);

  if (view === 'active') {
    const det = (Array.isArray(item.targets_detail) && item.targets_detail.length)
      ? item.targets_detail
      : (item.targets || []).map((t) => ({ name: t, code: '' }));
    for (let i = 0; i < det.length; i++) {
      const t = det[i];
      if (t && t.code) pushStockToPool(out, seen, t.name, t.code, '核心');
    }
    pushChainStocks(out, seen, findMatchingChain(item, data));
    return out;
  }

  if (view === 'chain') {
    pushChainStocks(out, seen, item);
    const matched = findMatchingConceptMeta(item.name, data);
    if (matched && matched.view === 'active' && matched.item) {
      const det = matched.item.targets_detail || [];
      for (let i = 0; i < det.length; i++) {
        const t = det[i];
        if (t && t.code) pushStockToPool(out, seen, t.name, t.code, '核心');
      }
    }
    return out;
  }

  if (view === 'archived') {
    pushChainStocks(out, seen, findMatchingChain(item, data));
    return out;
  }

  if (view === 'watch') {
    const matched = findMatchingConceptMeta(item.name, data);
    if (matched && matched.view === 'active' && matched.item) {
      for (const t of (matched.item.targets_detail || [])) {
        if (t && t.code) pushStockToPool(out, seen, t.name, t.code, '核心');
      }
    }
    pushChainStocks(out, seen, findMatchingChain(item, data));
  }
  return out;
}

export function collectStocksFromHtml(container) {
  if (!container || !container.querySelectorAll) return [];
  const out = [];
  const seen = Object.create(null);
  const nodes = container.querySelectorAll('[data-open-kline]');
  for (let i = 0; i < nodes.length; i++) {
    const el = nodes[i];
    const code = el.getAttribute('data-open-kline') || '';
    const name = el.getAttribute('data-open-name') || el.textContent || '';
    pushStockToPool(out, seen, name, code, '笔记提及');
  }
  return out;
}

export function countConceptTargets(view, item, data) {
  if (!item) return { total: 0, playable: 0, unresolved: 0 };
  if (view === 'active') {
    const det = (Array.isArray(item.targets_detail) && item.targets_detail.length)
      ? item.targets_detail
      : (item.targets || []).map((t) => ({ name: t, code: '' }));
    const pool = buildConceptStockPool(view, item, data);
    const unresolved = det.filter((t) => !t || !t.code).length;
    return { total: Math.max(det.length, pool.length), playable: pool.length, unresolved };
  }
  const pool = buildConceptStockPool(view, item, data);
  return { total: pool.length, playable: pool.length, unresolved: 0 };
}

function searchHaystack(view, item, data) {
  if (!item) return '';
  if (view === 'active') {
    const parts = [
      item.name, item.stage, item.stage_short, item.logic, item.duration, item.next_node,
      ...(item.targets || []),
      ...((item.targets_detail || []).map((t) => (t && (t.name + ' ' + t.code)) || '')),
      ...((item.sectors_list || []).map((s) => (s && (s.name + ' ' + s.code)) || '')),
    ];
    const chain = findMatchingChain(item, data);
    if (chain) parts.push(chain.up, chain.mid, chain.down);
    return parts.filter(Boolean).join(' ').toLowerCase();
  }
  if (view === 'watch') {
    return [
      item.name, item.sectors, item.amv, item.question,
      ...((item.sectors_list || []).map((s) => (s && (s.name + ' ' + s.code)) || '')),
    ].filter(Boolean).join(' ').toLowerCase();
  }
  if (view === 'chain') {
    return [item.name, item.up, item.mid, item.down].filter(Boolean).join(' ').toLowerCase();
  }
  return [item.name, item.note].filter(Boolean).join(' ').toLowerCase();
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
    if (kw && !searchHaystack(view, item, d).includes(kw)) return false;
    return true;
  });
}

export function guideHtml(title, detail, foot) {
  const lines = String(detail == null ? '' : detail)
    .split(/\r?\n/)
    .map((x) => x.trim())
    .filter(Boolean);
  const rows = lines.map((txt) => {
    const lb = GUIDE_LABELS.find((x) => txt.indexOf(x + '：') === 0);
    if (!lb) return '<p class="cp-guide-intro">' + esc(txt) + '</p>';
    return '<div class="cp-guide-row"><span class="cp-guide-lb">' + esc(lb) + '</span>'
      + '<span class="cp-guide-v">' + esc(txt.slice(lb.length + 1)) + '</span></div>';
  }).join('');
  return '<div class="cp-guide pv-card card"><h2 class="cp-guide-h">' + esc(title) + '</h2>' + rows
    + (foot ? '<div class="cp-guide-foot">' + esc(foot) + '</div>' : '') + '</div>';
}
