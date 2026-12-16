// K 线弹窗标记层：右键菜单模型 + 价格轴 + 尺寸/开关持久化（纯函数，无 DOM/网络）
const MARKS_KEY = 'ko_marks';
const SIZE_KEY = 'klm_size_v1';
const HLINE_KEY = 'klm_hlines_v1';
const MARK_KEYS = ['bs', 'cost', 'order', 'cond'];
const MARK_LABELS = { bs: '买卖点', cost: '持仓成本线', order: '委托线', cond: '条件单线' };
const MARK_REASONS = { bs: '无成交记录', cost: '无持仓成本', order: '无委托', cond: '无条件单' };
const GEOM = { daily: { pad: 28 }, intraday: { padL: 56, padR: 8, padT: 10, padB: 18 } };
const MIN_W = 560, MIN_H = 260, MAX_HLINES = 20;
const THS_SECTOR_TI = /^(88[01456]\d{3})\.TI$/i;

const _store = (s) => { if (s) return s; try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; } };
const _get = (s, k) => { try { return _store(s)?.getItem(k) ?? null; } catch { return null; } };
const _set = (s, k, v) => { try { const st = _store(s); if (!st) return false; st.setItem(k, v); return true; } catch { return false; } };
const _readJson = (s, k) => {
  const raw = _get(s, k);
  if (!raw) return null;
  try { const o = JSON.parse(raw); return o && typeof o === 'object' ? o : null; } catch { return null; }
};
const _num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const _pos = (v) => { const n = _num(v); return n !== null && n > 0 ? n : null; };

function readMarks(store) {
  const out = { bs: true, cost: true, order: true, cond: true }, s = _readJson(store, MARKS_KEY);
  if (s) MARK_KEYS.forEach((k) => { if (k in s) out[k] = !!s[k]; });
  return out;
}
function saveMarks(store, m) {
  const out = { bs: true, cost: true, order: true, cond: true };
  MARK_KEYS.forEach((k) => { if (m && k in m) out[k] = !!m[k]; });
  return _set(store, MARKS_KEY, JSON.stringify(out));
}
function readSize(store) {
  const s = _readJson(store, SIZE_KEY), w = _pos(s?.w), h = _pos(s?.h);
  return w && h ? { w: Math.round(w), h: Math.round(h) } : null;
}
const saveSize = (store, size) => (size ? _set(store, SIZE_KEY, JSON.stringify({ w: Math.round(size.w), h: Math.round(size.h) })) : false);
function clampSize(size, view) {
  if (!size) return null;
  const vw = _num(view?.w) || 0, vh = _num(view?.h) || 0;
  let w = Math.max(_num(size.w) || MIN_W, MIN_W), h = Math.max(_num(size.h) || MIN_H, MIN_H);
  if (vw > 0) w = Math.min(w, Math.max(MIN_W, Math.round(vw - 40)));
  if (vh > 0) h = Math.min(h, Math.max(MIN_H, Math.round(vh * 0.62)));
  return { w: Math.round(w), h: Math.round(h) };
}
function readHlines(store, code) {
  const c = String(code || ''), arr = c ? _readJson(store, HLINE_KEY)?.[c] : null;
  return Array.isArray(arr) ? arr.map(_pos).filter((p) => p !== null) : [];
}
function saveHlines(store, code, arr) {
  const c = String(code || '');
  if (!c) return false;
  const all = _readJson(store, HLINE_KEY) || {};
  all[c] = (arr || []).slice(0, MAX_HLINES);
  return _set(store, HLINE_KEY, JSON.stringify(all));
}
function addHline(store, code, price) {
  const p = _pos(price), cur = readHlines(store, code);
  if (!p) return cur;
  const rounded = Math.round(p * 100) / 100;
  if (cur.some((x) => Math.abs(x - rounded) < 0.005)) return cur;
  const next = cur.concat([rounded]).slice(-MAX_HLINES);
  saveHlines(store, code, next);
  return next;
}
const clearHlines = (store, code) => (saveHlines(store, code, []), []);

function _axis(vals, rect, xAt) {
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const span = (hi - lo) || (Math.abs(hi) * 0.01 || 1), plotH = Math.max(1, rect.b - rect.t);
  return {
    lo, hi, rect, plotH, xAt,
    yOf: (p) => { const v = _num(p); return v === null ? null : rect.b - plotH * ((v - lo) / span); },
    priceAtY: (y) => { const yy = _num(y); return yy === null ? null : lo + span * ((rect.b - yy) / plotH); },
    inView: (p) => { const v = _num(p); return v !== null && v >= lo - span && v <= hi + span; },
  };
}
function dailyAxis(bars, w, h, padOverride) {
  const arr = bars || [], W = _num(w), H = _num(h);
  if (!arr.length || !(W > 0) || !(H > 0)) return null;
  const padOv = _num(padOverride), pad = (padOverride != null && padOv !== null && padOv >= 0) ? padOv : GEOM.daily.pad;
  const vals = [];
  for (const b of arr) for (const k of ['open', 'high', 'low', 'close', 'yellow', 'white']) {
    const v = _num(b?.[k]); if (v !== null) vals.push(v);
  }
  if (!vals.length) return null;
  const n0 = arr.length;
  const ax = _axis(vals, { l: pad, r: W - pad, t: pad, b: H - pad }, (i, n) => {
    const N = n || n0; return pad + (W - pad * 2) * (N === 1 ? 0.5 : i / (N - 1));
  });
  ax.pad = pad;
  return ax;
}
function scaleFor(kind, payload, w, h, extra) {
  const W = _num(w), H = _num(h);
  if (!payload || !(W > 0) || !(H > 0)) return null;
  return kind === 'daily' ? dailyAxis(payload.bars, W, H)
    : (kind === 'intraday' ? intradayAxis(payload.d || payload, W, H, extra) : null);
}
function intradayAxis(d, w, h, extra) {
  const W = _num(w), H = _num(h), pts = d?.points || [], pre = _pos(d?.pre_close);
  if (!pts.length || !(W > 0) || !(H > 0) || !pre) return null;
  const closes = pts.map((p) => _num(p?.close)).filter((v) => v !== null);
  if (!closes.length) return null;
  const cLo = Math.min(...closes), cHi = Math.max(...closes), vals = closes.slice();
  for (const p of pts) { const a = _num(p?.avg); if (a !== null && a >= cLo * 0.8 && a <= cHi * 1.2) vals.push(a); }
  let span = Math.max(Math.abs(Math.max(...vals) - pre), Math.abs(pre - Math.min(...vals)), pre * 0.002) * 1.06;
  if (extra) {
    const ext = Math.max(Math.abs(_num(extra.lo) || 0), Math.abs(_num(extra.hi) || 0));
    if (ext > 0) span = Math.max(span, pre * ext / 100);
  }
  const G = GEOM.intraday, plotW = W - G.padL - G.padR, own = d?.session?.slots || [], n0 = own.length || pts.length;
  const ax = _axis([pre - span, pre + span], { l: G.padL, r: W - G.padR, t: G.padT, b: H - G.padB },
    (i, n) => { const N = n || n0; return G.padL + plotW * (N <= 1 ? 0.5 : i / (N - 1)); });
  return Object.assign(ax, {
    pre, spanPct: (span / pre) * 100, slots: own, n: n0,
    yOfPct: (p) => { const v = _num(p); return v === null ? null : ax.yOf(pre * (1 + v / 100)); },
    pctAtY: (y) => { const v = ax.priceAtY(y); return v === null ? null : (v / pre - 1) * 100; },
  });
}
function mapOverlayCode(code) {
  const raw = String(code ?? '').trim().toUpperCase();
  if (!raw) return null;
  const m = THS_SECTOR_TI.exec(raw);
  return m ? { input: raw, req: m[1] + '.SH', mapped: true, ths: true }
    : { input: raw, req: raw, mapped: false, ths: /\.TI$/.test(raw) };
}
function pctFromIntraday(j) {
  const pre = _pos(j?.pre_close), pts = j?.points || [];
  if (!pre || !pts.length) return null;
  const out = pts.map((p) => { const c = _pos(p?.close); return c ? (c / pre - 1) * 100 : null; });
  return out.some((v) => v !== null) ? out : null;
}
function alignPctToSlots(j, slotsMain) {
  const pct = pctFromIntraday(j);
  if (!pct) return null;
  const own = j?.session?.slots || [], main = slotsMain?.length ? slotsMain : own.slice();
  if (!main.length) return null;
  const pts = j.points || [], perPoint = own.length === pts.length, out = new Array(main.length).fill(null);
  let hit = 0;
  for (let k = 0; k < pts.length; k++) {
    const p = pts[k] || {}, pi = _num(p.i);
    let idx = null;
    if (pi !== null && pi >= 0) {
      const byOwn = own[pi] != null ? main.indexOf(String(own[pi])) : -1;
      idx = byOwn >= 0 ? byOwn : (own.length === main.length ? Math.round(pi) : null);
    }
    if (idx === null && p.t != null) { const byT = main.indexOf(String(p.t)); if (byT >= 0) idx = byT; }
    if (idx === null && perPoint && own[k] != null) { const byK = main.indexOf(String(own[k])); if (byK >= 0) idx = byK; }
    if (idx !== null && idx >= 0 && idx < main.length) { out[idx] = pct[k]; hit++; }
  }
  return hit ? out : null;
}
function overlayExtent(series) {
  let lo = null, hi = null;
  for (const s of (series || [])) for (const p of (s?.pct || [])) {
    const v = _num(p);
    if (v === null) continue;
    if (lo === null || v < lo) lo = v;
    if (hi === null || v > hi) hi = v;
  }
  return lo === null ? null : { lo, hi };
}

function availability(data, reasons) {
  const d = data || {}, ov = reasons || {};
  const why = (k) => (typeof ov[k] === 'string' && ov[k]) ? ov[k] : MARK_REASONS[k];
  const cnt = (v) => (Array.isArray(v) ? v.filter((x) => _pos(x?.price)).length : 0);
  const mk = (k, n) => (n ? { ok: true, count: n, reason: '' } : { ok: false, count: 0, reason: why(k) });
  return { bs: mk('bs', cnt(d.bs)), cost: mk('cost', _pos(d.cost) ? 1 : 0), order: mk('order', cnt(d.order)), cond: mk('cond', cnt(d.cond)) };
}
function lineModels(marks, data) {
  const m = marks || readMarks(null), d = data || {}, lines = [], points = [], missing = [];
  const collect = (key, arr, fn) => {
    let hit = 0;
    for (const o of (Array.isArray(arr) ? arr : [])) { const p = _pos(o?.price); if (p) { hit++; fn(o, p); } }
    if (!hit) missing.push(key);
  };
  if (m.cost) { const p = _pos(d.cost); if (p) lines.push({ key: 'cost', price: p, label: '成本 ' + p.toFixed(2) }); else missing.push('cost'); }
  if (m.order) collect('order', d.order, (o, p) => {
    const side = o.side === 'BUY' ? '买' : (o.side === 'SELL' ? '卖' : '');
    lines.push({ key: 'order', price: p, label: `${side ? side + ' ' : ''}${p.toFixed(2)}${o.qty ? '×' + o.qty : ''}` });
  });
  if (m.cond) collect('cond', d.cond, (o, p) => lines.push({ key: 'cond', price: p, label: `${o.label || '条件'} ${p.toFixed(2)}` }));
  if (m.bs) collect('bs', d.bs, (p, price) => points.push({ price, side: p.side || '', at: p.t || p.date || null }));
  return { lines, points, missing };
}

function _markItems(marks, av) {
  const rows = MARK_KEYS.map((k) => ({
    id: 'mk_' + k, label: MARK_LABELS[k], checked: !!marks[k],
    tag: av[k].ok ? av[k].count + ' 条' : '无数据', reason: av[k].ok ? '' : av[k].reason,
  }));
  const anyOn = MARK_KEYS.some((k) => !!marks[k]);
  rows.push({ kind: 'sep' }, { id: 'mk_off', label: '全部关闭', disabled: !anyOn, reason: anyOn ? '' : '四项已全关' });
  return rows;
}
function _drawItems(hlines) {
  const n = (hlines || []).length;
  return [
    { id: 'hl_place', label: '画水平线（点图落线）', tag: n ? '已有 ' + n : '' },
    { kind: 'sep' },
    { id: 'hl_clear', label: '清除本图水平线', tag: n ? n + ' 条' : '', disabled: !n, reason: n ? '' : '本图没有手工线' },
  ];
}
function _overlayItems(c) {
  const live = c.period === 'intraday', without = live ? '' : '仅分时支持叠加（日线无昨收基准）', active = c.overlay || null;
  return [
    { id: 'ov_sector', label: '叠加行业走势', tag: c.sectorCode || '', disabled: !live || !c.sectorCode, reason: without || (c.sectorCode ? '' : 'watchlist 无该票行业映射（不猜行业）') },
    { id: 'ov_index', label: '叠加大盘走势', tag: '000001.SH', disabled: !live, reason: without },
    { id: 'ov_custom', label: '叠加自定义品种…', disabled: !live, reason: without },
    { kind: 'sep' },
    { id: 'ov_clear', label: '清除叠加', tag: active ? (active.name || active.code || '') : '', disabled: !active, reason: active ? '' : '当前没有叠加' },
  ];
}
function _mainItems(c) {
  const t = c.tools || {}, vb = _num(c.visibleBars) || 60;
  return [
    { kind: 'head', label: '默认显示根数' },
    ...[60, 120, 240].map((n) => ({ id: 'vb_' + n, label: n + ' 根', checked: vb === n })),
    { kind: 'sep' },
    { id: 'tools_chips', label: '筹码分布', checked: !!t.chips },
    { id: 'tools_adjust', label: '复权事件', checked: t.adjust !== false },
    { id: 'tools_cost', label: '成本线', checked: !!t.cost },
    { id: 'tools_bs', label: '买卖点', checked: t.bs !== false },
    { id: 'tools_tpsl', label: '止盈止损线', checked: !!t.tpsl },
    { kind: 'sep' },
    { id: 'dn', label: '动能K染色', checked: !!c.dongneng },
  ];
}
function buildMenuModel(ctx) {
  const c = ctx || {}, live = c.period === 'intraday', marks = c.marks || readMarks(null);
  const av = availability(c.data, c.reasons), price = _num(c.price), active = c.overlay || null;
  const title = [c.name, c.code].filter(Boolean).join(' ').trim();
  const head = [
    { kind: 'head', label: `${title} · ${price === null ? '—' : price.toFixed(2)}` },
    { id: 'refresh', label: '刷新行情', tag: '↻' },
    { kind: 'sep' },
  ];
  const common = [
    { id: 'draw', label: '手工画线', sub: _drawItems(c.hlines) },
    { id: 'overlay', label: '叠加对比', tag: active ? (active.name || active.code || '') : '', sub: _overlayItems(c) },
  ];
  if (live) {
    return head.concat([{ id: 'marks', label: '分时标记', sub: _markItems(marks, av) }], common, [
      { kind: 'sep' },
      { kind: 'head', label: '下单 · 本阶段未接入' },
      { id: 'buy', label: '买入（需下单面板）', disabled: true, reason: 'P1c 接入下单面板后开放' },
      { id: 'sell', label: '卖出（需下单面板）', disabled: true, reason: 'P1c 接入下单面板后开放' },
      { id: 'cond', label: '条件单（需写入通道）', disabled: true, reason: 'P1c 接入条件单写入后开放' },
    ]);
  }
  return head.concat([
    { id: 'watch', label: c.watched ? '已在自选' : '加入自选', tag: c.watched ? '★' : '☆', disabled: !!c.watched, reason: c.watched ? '已在自选池' : '' },
    { id: 'alert', label: '设置预警…' },
    { id: 'main', label: '主图设置', sub: _mainItems(c) },
    { kind: 'sep' },
  ], common);
}

function paperMarkData(code, trades, orders) {
  const c = String(code || ''), out = { bs: [], cost: null, order: [], cond: [], failed: { trades: !trades, orders: !orders } };
  if (trades) {
    for (const p of (Array.isArray(trades.points) ? trades.points : [])) {
      const price = _pos(p?.price);
      if (price) out.bs.push({ date: p.date || null, t: p.t || null, price, side: p.side || '', mode: p.mode || '' });
    }
    out.cost = _pos(trades.cost?.paper);
  }
  if (orders) {
    for (const o of (Array.isArray(orders.orders) ? orders.orders : [])) {
      if (!o || String(o.ts_code || '') !== c || (o.status !== 'REPORTED' && o.status !== 'PARTIAL')) continue;
      const price = _pos(o.limit_price);
      if (price) out.order.push({ price, side: o.side || '', qty: o.qty == null ? null : Number(o.qty) });
    }
    for (const o of (Array.isArray(orders.conditions) ? orders.conditions : [])) {
      if (!o || String(o.code || '') !== c || o.status !== 'ACTIVE') continue;
      const price = _pos(o.trigger?.price);
      if (price) out.cond.push({ price, label: o.label || '条件' });
    }
  }
  return out;
}

export {
  MARKS_KEY, SIZE_KEY, HLINE_KEY, MARK_KEYS, MARK_LABELS, MARK_REASONS, GEOM, MIN_W, MIN_H, MAX_HLINES,
  readMarks, saveMarks, readSize, saveSize, clampSize, readHlines, saveHlines, addHline, clearHlines,
  scaleFor, availability, lineModels, buildMenuModel, dailyAxis, intradayAxis, pctFromIntraday,
  alignPctToSlots, overlayExtent, paperMarkData, mapOverlayCode,
};
export default {
  readMarks, saveMarks, readSize, saveSize, clampSize, readHlines, saveHlines, addHline, clearHlines,
  scaleFor, availability, lineModels, buildMenuModel, dailyAxis, intradayAxis, pctFromIntraday,
  alignPctToSlots, overlayExtent, paperMarkData, mapOverlayCode,
};
