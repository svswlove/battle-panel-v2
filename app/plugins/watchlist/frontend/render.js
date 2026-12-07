// 自选池列表/卡片 HTML 构造与分组栏渲染
import { esc, code6, num, pct, signCls, DOT_CLS, LV_CN } from './css.js';

const REGIME_ORD = { '多': 4, '偏多': 3, '偏空': 2, '空': 1 };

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
  if (!lv) return '<div class="wl-lvrow" title="最近关键位（focus_levels，只读）">关键位 <b>—</b></div>';
  const d = Number(lv.distance_pct);
  const mark = lv.effective === false ? '（已破）' : '';
  const c = Math.abs(d) <= 1 ? 'is-near' : (d > 0 ? 'up' : 'down');
  return '<div class="wl-lvrow" title="最近关键位（focus_levels，只读；已破档也显示）">关键位 <b class="'
    + c + '">' + esc(LV_CN[lv.level_type] || lv.level_type || '—') + ' ' + num(lv.price, 3) + mark + '</b> '
    + (d >= 0 ? '+' : '') + d.toFixed(2) + '%</div>';
}

export function sortedGroupItems(S, items, isSec) {
  if (!S.sort || S.sort.key === 'order') return items;
  const k = S.sort.key;
  const mul = S.sort.dir === 'asc' ? 1 : -1;
  const valOf = (it) => {
    const q = it.quote || {};
    if (k === 'price') return q.price;
    if (k === 'chg') return isSec ? it.pct : q.change_pct;
    if (k === 'regime') return REGIME_ORD[it.regime] || 0;
    if (k === 'flow') return it.flow;
    if (k === 'div') return it.div;
    if (k === 'lv') {
      const lv = S.levels[it.code] || S.levels[code6(it.code)];
      return lv && lv.distance_pct != null ? Math.abs(Number(lv.distance_pct)) : null;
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
  const rg = it.regime || '';
  const rcls = (rg === '多' || rg === '偏多') ? ' is-bull' : ((rg === '空' || rg === '偏空') ? ' is-bear' : '');
  const dot = DOT_CLS[rg] || 'dot-flat';
  const badges = (it.badges || []).slice(0, 2).map((b) => (
    '<span class="wl-bd" title="' + esc((b && b.desc) || '') + '">' + esc(b && b.label) + '</span>'
  )).join('');
  const l2rg = l2.regime || '';
  const sdot = DOT_CLS[l2rg] || 'dot-flat';
  const scls = (l2rg === '多' || l2rg === '偏多') ? ' is-bull' : ((l2rg === '空' || l2rg === '偏空') ? ' is-bear' : '');
  const secHtml = l2.name ? (
    '<span class="wl-chip is-link' + scls + '" data-role="sector" data-open-amv="' + esc(l2.code)
    + '" data-open-name="' + esc(l2.name) + '" data-code="' + esc(l2.code)
    + '" data-name="' + esc(l2.name) + '"><span class="wl-cnm">' + esc(l2.name)
    + '</span><i class="wl-dot ' + sdot + '"></i></span>'
  ) : '<span class="wl-list-lv">—</span>';
  const fl = (it.flow == null || !isFinite(Number(it.flow))) ? null : Number(it.flow);
  const dv = (it.div == null || !isFinite(Number(it.div))) ? null : Number(it.div);
  const lv = S.levels[it.code] || S.levels[code6(it.code)];
  let lvCell = '<span class="wl-list-lv">—</span>';
  if (lv) {
    const d = Number(lv.distance_pct);
    const c = Math.abs(d) <= 1 ? 'is-near' : (d > 0 ? 'up' : 'down');
    const mark = lv.effective === false ? '·破' : '';
    lvCell = '<span class="wl-list-lv"><b class="' + c + '">'
      + esc(LV_CN[lv.level_type] || lv.level_type || '—') + mark + '</b> '
      + (d >= 0 ? '+' : '') + d.toFixed(2) + '%</span>';
  }
  return '<tr class="wl-tr" draggable="true" data-code="' + esc(it.code) + '" data-kind="stock"'
    + ' data-group="' + esc(it.group || '') + '">'
    + '<td class="wl-ord">' + (idx + 1) + '</td>'
    + '<td><span class="wl-cd is-link" data-role="kline" data-open-kline="' + esc(it.code)
    + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
    + '" data-name="' + esc(it.name) + '">' + esc(code6(it.code)) + '</span></td>'
    + '<td><div class="wl-list-name"><span class="wl-nm is-link" data-role="kline" data-open-kline="'
    + esc(it.code) + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
    + '" data-name="' + esc(it.name) + '">' + esc(it.name || code6(it.code)) + '</span>' + badges + '</div></td>'
    + '<td><span class="wl-chip' + rcls + '"><i class="wl-dot ' + dot + '"></i>' + esc(rg || '—') + '</span></td>'
    + '<td class="n">' + num(q.price, 2) + '</td>'
    + '<td class="n"><span class="' + signCls(q.change_pct) + '">' + pct(q.change_pct) + '</span></td>'
    + '<td class="n"><span class="' + (fl == null ? '' : signCls(fl)) + '">'
    + (fl == null ? '—' : ((fl > 0 ? '+' : '') + fl.toFixed(1) + '亿')) + '</span></td>'
    + '<td class="n"><span class="' + (dv == null ? '' : signCls(dv)) + '">'
    + (dv == null ? '—' : ((dv > 0 ? '+' : '') + dv.toFixed(1) + 'pp')) + '</span></td>'
    + '<td>' + secHtml + '</td><td class="n">' + lvCell + '</td>'
    + '<td class="wl-list-act"><button type="button" class="wl-x" data-role="remove" data-code="'
    + esc(it.code) + '" title="移出自选池">✕</button></td></tr>';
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
  const th = (label, key, cls) => {
    const on = S.sort && S.sort.key === key;
    const arr = on ? (S.sort.dir === 'asc' ? ' ↑' : ' ↓') : '';
    return '<th class="' + (cls || '') + (key ? ' is-sort' : '') + (on ? ' is-on' : '')
      + '"' + (key ? ' data-sort="' + key + '"' : '') + '>' + label + arr + '</th>';
  };
  const ordered = sortedGroupItems(S, items, isSec);
  if (isSec) {
    return '<div class="wl-list-wrap"><table class="wl-list-tbl"><thead><tr>'
      + th('#', 'order') + th('板块') + th('层级') + th('多空', 'regime')
      + th('涨幅', 'chg', 'n') + th('日期', '', 'n') + '<th></th>'
      + '</tr></thead><tbody>' + ordered.map(listSectorRowHtml).join('') + '</tbody></table></div>';
  }
  return '<div class="wl-list-wrap"><table class="wl-list-tbl"><thead><tr>'
    + th('#', 'order') + th('代码') + th('名称 / 买点') + th('多空', 'regime')
    + th('现价', 'price', 'n') + th('涨跌%', 'chg', 'n')
    + th('主力', 'flow', 'n') + th('5日背离', 'div', 'n')
    + th('所属板块') + th('关键位', 'lv', 'n') + '<th></th>'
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
