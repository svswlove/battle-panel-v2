/** intraday 卡 · 宽基指数 AMV 迁移视图（只读 HTTP 懒加载 + 60s 缓存 + Master-Detail）。 */
import { esc, num, pct, pp, clsUp, errText } from './format.js';
import { subscribeTheme } from '../../../web/shared/theme.js';
import { injectIndexAmvCss } from './index_amv.css.js';
import {
  AMV_DEFAULT_WIN, AMV_PERIODS, applyLiveOverlay, buildDetailChart, buildIndexRows,
  dpIdOf, formatRegimeBadge, klineCodeOf, sortIndexRows,
} from './index_amv_calc.js';

export { AMV_PERIODS, AMV_DEFAULT_WIN, applyLiveOverlay, buildIndexRows, sortIndexRows, formatRegimeBadge, klineCodeOf, dpIdOf };

const TTL_MS = 60000;
const fmtUp = (v) => (v == null ? '' : (Number(v) > 0 ? 'iamv-up' : (Number(v) < 0 ? 'iamv-dn' : '')));
const emitToast = (detail) => { try { if (typeof document !== 'undefined' && typeof CustomEvent === 'function') document.dispatchEvent(new CustomEvent('panel:toast', { detail })); } catch (_) {} };
const safeGet = (api, url) => api.get(url).catch((e) => ({ __error: errText(e) }));

export function createState(host, opts = {}) {
  return {
    host: host || null,
    api: opts.api || null,
    regimeEl: opts.regimeEl || null,
    getSpark: typeof opts.getSpark === 'function' ? opts.getSpark : null,
    getAmvLive: typeof opts.getAmvLive === 'function' ? opts.getAmvLive : null,
    getQuotes: typeof opts.getQuotes === 'function' ? opts.getQuotes : null,
    alive: true,
    winN: AMV_PERIODS.includes(Number(opts.winN)) ? Number(opts.winN) : AMV_DEFAULT_WIN,
    sortKey: 'dw',
    sortDir: -1,
    selCode: 'ALL',
    catalog: null,
    rankRecent: null,
    rankAt: 0,
    flowCache: new Map(),
    sparkCache: Object.create(null),
    sparkAt: 0,
    detailCache: new Map(),
    klineBaseCache: new Map(),
    klinePrefetching: false,
    liveMode: false,
    liveAsof: '',
    summary: null,
    summaryAt: 0,
    chartMeta: null,
    err: '',
    reqSeq: 0,
    detailSeq: 0,
    ac: null,
    offTheme: null,
    inflight: null,
  };
}

function updateRegimeBadge(st) {
  if (!st.regimeEl) return;
  const info = formatRegimeBadge(st.summary);
  const modeTag = st.liveMode ? ` · 盘中实时${st.liveAsof.length >= 16 ? ' ' + st.liveAsof.slice(11, 16) : ''}` : (st.liveAsof ? ` · 收盘固定 ${st.liveAsof.slice(0, 10)}` : '');
  st.regimeEl.textContent = info.text + modeTag;
  st.regimeEl.className = 'ig-amv-regime' + (info.cls ? ' ' + info.cls : '');
}

function sparkSvgHtml(sp, isBull) {
  if (!sp?.amv) return '<span class="iamv-code">—</span>';
  const toneCls = isBull === true ? ' is-bull' : (isBull === false ? ' is-bear' : '');
  return `<svg class="iamv-sp" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true">`
    + (sp.ma10 ? `<path class="iamv-sp-m" d="${esc(sp.ma10)}"/>` : '')
    + `<path class="iamv-sp-a${toneCls}" d="${esc(sp.amv)}"/></svg>`;
}

function renderMasterHtml(st, rows) {
  if (!rows.length) return `<div class="iamv-empty">${esc(st.err || '宽基指数 AMV 数据加载中…')}</div>`;
  const th = (k, lbl, left = false) => {
    const on = st.sortKey === k;
    const arr = on ? (st.sortDir === 1 ? ' ↑' : ' ↓') : '';
    return `<th class="${left ? 'l' : ''}${on ? ' on' : ''}" data-iamv-sort="${k}">${lbl}${arr}</th>`;
  };
  const body = rows.map((r) => {
    const sel = r.code === st.selCode ? ' is-sel' : '';
    const dk = r.bull === true ? '<span class="iamv-dk bull">多</span>' : (r.bull === false ? '<span class="iamv-dk bear">空</span>' : '');
    const sp = st.sparkCache[r.code] || r.fallbackSpark;
    const isBull = r.bull === true ? true : (r.bull === false ? false : (r.fallbackSpark?.isBull ?? null));
    return `<tr class="iamv-row${sel}" data-iamv-row="${esc(r.code)}" data-ctx="stock" data-code="${esc(r.klineCode)}" data-name="${esc(r.name)}">`
      + `<td class="l">${dk}<span class="iamv-nm" data-open-kline="${esc(r.klineCode)}" data-open-name="${esc(r.name)}" title="${esc(r.klineCode)} · 点名称开K线">${esc(r.name)}</span><span class="iamv-code">${esc(r.code)}</span></td>`
      + `<td>${r.weightPct == null ? '—' : num(r.weightPct, 2) + '%'}</td>`
      + `<td class="${fmtUp(r.dwPp)}">${r.dwPp == null ? '—' : pp(r.dwPp, 2)}</td>`
      + `<td class="${fmtUp(r.amvPct)}">${r.amvPct == null ? '—' : pct(r.amvPct, 2)}</td>`
      + `<td class="${fmtUp(r.realPct)}">${r.realPct == null ? '—' : pct(r.realPct, 2)}</td>`
      + `<td class="${fmtUp(r.diverge)}">${r.diverge == null ? '—' : pp(r.diverge, 2)}</td>`
      + `<td>${sparkSvgHtml(sp, isBull)}</td></tr>`;
  }).join('');
  return `<div class="iamv-tbl-wrap"><table class="iamv-tbl"><thead><tr>`
    + th('name', '指数名称', true) + th('weight', '权重') + th('dw', '权重变化')
    + th('amv_pct', '活跃涨跌') + th('real_pct', '真实涨跌') + th('diverge', '虚实差')
    + `<th>近30日AMV</th></tr></thead><tbody>${body}</tbody></table></div>`;
}

function renderContribHtml(ct) {
  if (!ct || ct.__error || !ct.ok) return `<div class="iamv-empty">${esc(ct?.reason || ct?.__error || '暂无分项归因数据')}</div>`;
  const p = ct.parts || {};
  const items = [['涨跌贡献', p.px], ['活跃度贡献', p.act], ['流通股贡献', p.sh], ['新股上市', p.new]];
  if (Math.abs(p.susp || 0) >= 0.01) items.push(['停牌/缺数', p.susp]);
  items.push(['大盘基准', p.den]);
  const mx = Math.max(0.01, ...items.map((x) => Math.abs(x[1] || 0)));
  const bars = items.map(([k, raw]) => {
    const v = Number(raw || 0), w = Math.min(50, (Math.abs(v) / mx) * 50), left = v >= 0 ? 50 : 50 - w;
    return `<div class="iamv-ctb-row"><span class="iamv-ctb-k">${k}</span>`
      + `<span class="iamv-ctb-bar"><i class="${clsUp(v)}" style="left:${left.toFixed(1)}%;width:${w.toFixed(1)}%"></i></span>`
      + `<span class="iamv-ctb-v ${fmtUp(v)}">${v > 0 ? '+' : ''}${num(v, 3)}‰</span></div>`;
  }).join('');
  const s = ct.struct || {};
  const stHtml = s.n_calc == null ? '' : `<div class="iamv-struct">`
    + `<div class="iamv-st-cell">广度<b>${s.breadth == null ? '—' : num(s.breadth, 1) + '%'}</b></div>`
    + `<div class="iamv-st-cell">Top1贡献<b>${s.top1 == null ? '—' : num(s.top1, 1) + '%'}</b></div>`
    + `<div class="iamv-st-cell">有效股数<b>${s.eff_n == null ? '—' : num(s.eff_n, 1) + '只'}</b></div>`
    + `<div class="iamv-st-cell">参与计算<b>${esc(s.n_calc)}只</b></div></div>`;
  const top = Array.isArray(ct.top) ? ct.top : [];
  const topHtml = !top.length ? '' : `<div class="iamv-top-hd">Top 贡献成分股（Δpp · 区间涨幅）</div><div class="iamv-top-list">`
    + top.map((r) => `<div class="iamv-top-row" data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name || r.code)}">`
      + `<span class="iamv-top-nm" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name || r.code)}" title="${esc(r.code)}">${esc(r.name || r.code)}</span>`
      + `<span class="${fmtUp(r.delta_pp)}">${r.delta_pp == null ? '—' : (r.delta_pp > 0 ? '+' : '') + num(r.delta_pp, 3) + 'pp'}</span>`
      + `<span class="${fmtUp(r.px_pct)}">${r.px_pct == null ? '—' : pct(r.px_pct, 2)}</span></div>`).join('') + `</div>`;
  return `<div class="iamv-ctb">${bars}</div>${stHtml}${topHtml}`;
}

function renderDetailHtml(st, selRow) {
  if (!selRow) return '<div class="iamv-empty">请选择左侧宽基指数查看体检卡</div>';
  const entry = st.detailCache.get(`${selRow.code}|${st.winN}`);
  const dpBtn = selRow.dpId
    ? `<button type="button" class="iamv-dp-btn" data-iamv-dp="${esc(selRow.dpId)}" title="切至龙队穿透 Tab 查看该指数穿透监控">龙队穿透 ↗</button>` : '';
  const kpi = `<div class="iamv-kpis">`
    + `<span>活跃 <b class="${fmtUp(selRow.amvPct)}">${selRow.amvPct == null ? '—' : pct(selRow.amvPct, 2)}</b></span>`
    + `<span>真实 <b class="${fmtUp(selRow.realPct)}">${selRow.realPct == null ? '—' : pct(selRow.realPct, 2)}</b></span>`
    + `<span>虚实差 <b class="${fmtUp(selRow.diverge)}">${selRow.diverge == null ? '—' : pp(selRow.diverge, 2)}</b></span>`
    + `<span>周期 <b>${st.winN}天</b></span></div>`;
  const chart = entry ? buildDetailChart(entry.series, entry.kline) : null;
  st.chartMeta = chart?.ok ? chart : null;
  const chartHtml = chart?.ok
    ? `<div class="iamv-chart-box">${chart.svgHtml}<div class="iamv-tip" hidden></div><div class="iamv-leg"><span><i class="up"></i>AMV 多头</span><span><i class="dn"></i>AMV 空头</span><span><i class="ma"></i>MA10</span><span><i class="cl"></i>收盘价</span></div></div>`
    : `<div class="iamv-empty">${entry ? '暂无近60日趋势数据' : '正在加载体检图…'}</div>`;
  const ctHtml = entry ? renderContribHtml(entry.contrib) : '';
  return `<div class="iamv-hd"><div class="iamv-hd-l"><span class="iamv-title">${esc(selRow.name)}</span><span class="iamv-code">${esc(selRow.code)}</span></div>${dpBtn}</div>${kpi}${chartHtml}${ctHtml}`;
}

function cacheKlineBars(st, klineCode, klineDoc) {
  const bars = Array.isArray(klineDoc?.bars) ? klineDoc.bars : [];
  if (!bars.length) return;
  const m = new Map();
  bars.forEach((b) => {
    const d8 = String(b?.t ?? b?.date ?? '').replace(/\D/g, '').slice(0, 8);
    const c = Number(b?.c ?? b?.close);
    if (d8 && isFinite(c) && c > 0) m.set(d8, c);
  });
  if (m.size) st.klineBaseCache.set(klineCode, m);
}

async function prefetchLiveKlines(st, rows) {
  if (!st?.alive || !st.api || st.klinePrefetching) return;
  const miss = rows.map((r) => r.klineCode).filter((kc, i, a) => kc && a.indexOf(kc) === i && !st.klineBaseCache.has(kc));
  if (!miss.length) return;
  st.klinePrefetching = true;
  const seq = st.reqSeq;
  try {
    await Promise.all(miss.slice(0, 12).map((kc) => safeGet(st.api, `/api/kline/${encodeURIComponent(kc)}?limit=25`).then((d) => { if (d && !d.__error) cacheKlineBars(st, kc, d); })));
    if (st.alive && seq === st.reqSeq) paint(st);
  } finally { st.klinePrefetching = false; }
}

export function paint(st) {
  if (!st?.alive || !st.host) return;
  const flow = st.flowCache.get(st.winN)?.data || null;
  const baseRows = buildIndexRows(st.catalog, st.rankRecent, flow, st.winN);
  const ov = applyLiveOverlay(baseRows, st.rankRecent, flow, st.winN, st.getAmvLive?.(), st.getQuotes?.(), st.klineBaseCache);
  st.liveMode = ov.liveMode; st.liveAsof = ov.asof;
  updateRegimeBadge(st);
  const rows = sortIndexRows(ov.rows, st.sortKey, st.sortDir);
  if (rows.length && !rows.some((r) => r.code === st.selCode)) st.selCode = rows[0].code;
  const selRow = rows.find((r) => r.code === st.selCode) || rows[0] || null;
  st.host.innerHTML = `<div class="iamv-split"><div class="iamv-master">${renderMasterHtml(st, rows)}</div><div class="iamv-detail">${renderDetailHtml(st, selRow)}</div></div>`;
  if (st.liveMode && st.winN > 1 && rows.length) prefetchLiveKlines(st, rows);
}

async function loadDetail(st, code, force = false) {
  if (!st?.alive || !st.api || !code) return;
  const key = `${code}|${st.winN}`, hit = st.detailCache.get(key);
  if (!force && hit && (Date.now() - hit.at) < TTL_MS) { paint(st); return; }
  const seq = ++st.detailSeq, c = encodeURIComponent(code), kc = encodeURIComponent(klineCodeOf(code));
  const [series, contrib, kline] = await Promise.all([
    safeGet(st.api, `/api/p/sector/series?code=${c}&level=INDEX&days=60&period=${st.winN}`),
    safeGet(st.api, `/api/p/sector/contrib?code=${c}&period=${st.winN}`),
    safeGet(st.api, `/api/kline/${kc}?limit=60`),
  ]);
  if (!st.alive || seq !== st.detailSeq) return;
  st.detailCache.set(key, { series, contrib, kline, at: Date.now() });
  cacheKlineBars(st, klineCodeOf(code), kline);
  paint(st);
}

async function runLoad(st, { force, winN, needBase, needFlow, needSum }) {
  const seq = ++st.reqSeq;
  st.err = '';
  const sharedSpark = st.getSpark?.();
  if (sharedSpark && typeof sharedSpark === 'object') Object.assign(st.sparkCache, sharedSpark);
  const [cat, rr, fl, sum] = await Promise.all([
    needBase ? safeGet(st.api, '/api/p/sector/catalog') : Promise.resolve(undefined),
    needBase ? safeGet(st.api, '/api/p/sector/rank_recent?level=INDEX&days=80') : Promise.resolve(undefined),
    needFlow ? safeGet(st.api, `/api/p/sector/board_flow?level=INDEX&period=${winN}`) : Promise.resolve(undefined),
    needSum ? safeGet(st.api, '/api/p/amv/summary') : Promise.resolve(undefined),
  ]);
  if (!st.alive || seq !== st.reqSeq) return;
  if (cat !== undefined) { if (cat?.__error) st.err = cat.__error; else st.catalog = cat; }
  if (rr !== undefined) { if (rr?.__error) st.err = rr.__error; else { st.rankRecent = rr; st.rankAt = Date.now(); } }
  if (fl !== undefined && !fl?.__error) st.flowCache.set(winN, { data: fl, at: Date.now() });
  if (sum !== undefined && !sum?.__error) { st.summary = sum; st.summaryAt = Date.now(); }

  const codes = (st.catalog?.index || []).filter((x) => x && !x.exclude && x.code).map((x) => x.code);
  const missSpark = codes.filter((c) => !st.sparkCache[c]);
  if (missSpark.length && (force || (Date.now() - st.sparkAt) >= TTL_MS)) {
    const sp = await safeGet(st.api, '/api/p/sector/spark?level=INDEX&codes=' + encodeURIComponent(missSpark.join(',')));
    if (st.alive && seq === st.reqSeq && sp && !sp.__error) { Object.assign(st.sparkCache, sp); st.sparkAt = Date.now(); }
  }
  const rows = sortIndexRows(buildIndexRows(st.catalog, st.rankRecent, st.flowCache.get(winN)?.data || null, winN), st.sortKey, st.sortDir);
  if (rows.length && !rows.some((r) => r.code === st.selCode)) st.selCode = rows[0].code;
  paint(st);
  if (st.selCode) await loadDetail(st, st.selCode, force);
}

export async function load(st, force = false) {
  if (!st?.alive || !st.api) return;
  const now = Date.now();
  const winN = st.winN;
  const needBase = force || !st.catalog || !st.rankRecent || (now - st.rankAt) >= TTL_MS;
  const flowHit = st.flowCache.get(winN);
  const needFlow = force || !flowHit || (now - flowHit.at) >= TTL_MS;
  const needSum = force || !st.summary || (now - st.summaryAt) >= TTL_MS;
  if (!needBase && !needFlow && !needSum) { paint(st); await loadDetail(st, st.selCode, false); return; }
  // inflight 去重：同参数（force/所需段/窗口）并发 load 复用同一 Promise，不重复请求四接口
  const key = `${force ? 1 : 0}|${needBase ? 1 : 0}|${needFlow ? 1 : 0}|${needSum ? 1 : 0}|${winN}`;
  if (st.inflight && st.inflight.key === key) return st.inflight.p;
  const p = runLoad(st, { force, winN, needBase, needFlow, needSum });
  st.inflight = { key, p };
  try { await p; } finally { if (st.inflight && st.inflight.p === p) st.inflight = null; }
}

export async function setWindow(st, winN) {
  const n = Number(winN);
  if (!st || !AMV_PERIODS.includes(n) || n === st.winN) return;
  st.winN = n;
  await load(st, false);
}

export async function selectCode(st, code) {
  if (!st || !code || code === st.selCode) return;
  st.selCode = code;
  paint(st);
  await loadDetail(st, code, false);
}

export function resetCache(st) {
  if (!st) return;
  st.reqSeq += 1; st.detailSeq += 1; st.inflight = null;
  st.rankRecent = null; st.rankAt = 0;
  st.flowCache.clear(); st.detailCache.clear(); st.klineBaseCache.clear(); st.klinePrefetching = false;
  st.sparkCache = Object.create(null); st.sparkAt = 0;
  st.summary = null; st.summaryAt = 0;
}

export function bind(st) {
  if (!st?.host) return;
  const doc = st.host.ownerDocument || (typeof document !== 'undefined' ? document : null);
  if (doc) injectIndexAmvCss(doc);
  unbind(st);
  st.alive = true;
  st.ac = typeof AbortController === 'function' ? new AbortController() : null;
  const opt = st.ac ? { signal: st.ac.signal } : undefined;
  st.host.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t?.closest) return;
    const dpBtn = t.closest('[data-iamv-dp]');
    if (dpBtn) {
      const idxId = dpBtn.getAttribute('data-iamv-dp');
      if (typeof window !== 'undefined' && typeof CustomEvent === 'function') {
        window.dispatchEvent(new CustomEvent('panel:dp-focus', { detail: { idxId } }));
      }
      emitToast({ text: '已跳转至龙队穿透视图', level: 'ok' });
      return;
    }
    const sortTh = t.closest('[data-iamv-sort]');
    if (sortTh) {
      const k = sortTh.getAttribute('data-iamv-sort');
      if (st.sortKey === k) st.sortDir = st.sortDir === -1 ? 1 : -1;
      else { st.sortKey = k; st.sortDir = k === 'name' ? 1 : -1; }
      paint(st);
      return;
    }
    if (t.closest('[data-open-kline]')) return;
    const row = t.closest('[data-iamv-row]');
    if (row) selectCode(st, row.getAttribute('data-iamv-row'));
  }, opt);

  st.host.addEventListener('pointermove', (ev) => {
    const svg = ev.target?.closest?.('.iamv-svg'), meta = st.chartMeta;
    if (!svg || !meta?.ok) return;
    const rect = svg.getBoundingClientRect();
    if (!(rect.width > 0)) return;
    const vx = (ev.clientX - rect.left) * (meta.viewW / rect.width);
    const ratio = Math.max(0, Math.min(1, (vx - meta.plotL) / (meta.plotW || 1)));
    const idx = Math.round(ratio * (meta.n - 1));
    const cross = svg.querySelector('.iamv-cross'), line = cross?.querySelector('line');
    if (cross && line) {
      const x = (meta.plotL + (meta.n > 1 ? (idx / (meta.n - 1)) * meta.plotW : 0)).toFixed(1);
      line.setAttribute('x1', x); line.setAttribute('x2', x); cross.removeAttribute('hidden');
    }
    const tip = svg.parentElement?.querySelector?.('.iamv-tip');
    if (tip) {
      const cl = meta.close[idx], av = meta.amv[idx], mv = meta.ma[idx];
      tip.textContent = `${meta.dates[idx] || ''} ｜ AMV ${av == null ? '—' : num(av, 1) + '亿'} ｜ MA10 ${mv == null ? '—' : num(mv, 1) + '亿'}${cl == null ? '' : ' ｜ 收盘 ' + num(cl, 2)}`;
      tip.hidden = false;
    }
  }, opt);
  st.host.addEventListener('pointerleave', () => {
    st.host.querySelectorAll('.iamv-cross').forEach((g) => g.setAttribute('hidden', ''));
    st.host.querySelectorAll('.iamv-tip').forEach((t) => { t.hidden = true; });
  }, opt);
  st.offTheme = subscribeTheme(() => { if (st.alive && st.rankRecent) paint(st); });
  paint(st);
}

export function unbind(st) {
  if (!st) return;
  if (st.ac) { try { st.ac.abort(); } catch (e) {} st.ac = null; }
  if (st.offTheme) { try { st.offTheme(); } catch (e) {} st.offTheme = null; }
  st.chartMeta = null;
}
