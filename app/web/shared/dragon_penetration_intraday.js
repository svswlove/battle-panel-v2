// 多指数龙队穿透率 · 盘中分时追踪纯计算与 SVG 渲染模块
import { esc, num, pct, code6 } from './format.js';
import { lsGetJson, lsSetJson } from './dom.js';
import { fmtYi, signCls, buildLinePath } from './dragon_penetration_matrix.js';

export const LEGACY_INTRA_SETTINGS_KEY = 'v2.dp.intraSettings', INTRA_SETTINGS_KEY = 'v2.dp.intraSettings.v2', INTRA_BANNER_NOTE = '仅示波动放量，非见底信号，待盘后官档确认', SURGE_THRESH_OPTIONS = [1.8, 2.0, 2.5, 3.0];
export const DEFAULT_INTRA_SETTINGS = Object.freeze({ granularity: '5m', showPremium: true, showBaseline: true, showCumRatio: true, showBanner: true, surgeThresh: 3.0 });
const MATRIX_GEO = { W: 420, H: 156, PAD_L: 40, PAD_R: 42, PAD_T: 10, PAD_B: 20 }, SINGLE_GEO = { W: 860, H: 250, PAD_L: 50, PAD_R: 54, PAD_T: 16, PAD_B: 26 };

function sanitizeSettings(raw) {
  const src = raw && typeof raw === 'object' ? raw : {}, th = Number(src.surgeThresh);
  const b = (k) => (src[k] === undefined ? true : Boolean(src[k]));
  return { granularity: src.granularity === '1m' ? '1m' : '5m', showPremium: b('showPremium'), showBaseline: b('showBaseline'), showCumRatio: b('showCumRatio'), showBanner: b('showBanner'), surgeThresh: SURGE_THRESH_OPTIONS.includes(th) ? th : DEFAULT_INTRA_SETTINGS.surgeThresh };
}
export const readIntraSettings = () => sanitizeSettings(lsGetJson(INTRA_SETTINGS_KEY, DEFAULT_INTRA_SETTINGS));
export const writeIntraSettings = (next) => { const clean = sanitizeSettings(next); lsSetJson(INTRA_SETTINGS_KEY, clean); return clean; };
const pad2 = (n) => (n < 10 ? `0${n}` : String(n));
const fmtRatio = (v) => { const n = num(v); return n === null ? '—' : `${n.toFixed(1)}x`; };
const fmtBp = (v) => { const n = num(v); return n === null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(1)}bp`; };

export function buildFullSessionSlots(granularity = '5m') {
  const mins = [];
  [[9, 31, 59], [10, 0, 59], [11, 0, 30], [13, 1, 59], [14, 0, 59], [15, 0, 0]].forEach(([h, m0, m1]) => { for (let m = m0; m <= m1; m += 1) mins.push(`${pad2(h)}:${pad2(m)}`); });
  if (granularity === '1m') return { slots: mins, middayIdx: 119, step: 1 };
  const slots5 = [];
  for (let i = 0; i < mins.length; i += 5) slots5.push(mins[Math.min(i + 4, mins.length - 1)]);
  return { slots: slots5, middayIdx: 23, step: 5 };
}
export function classifySlotTag(t, idxPct, prevIdxPct) {
  if (t >= '14:30') return '尾盘放量';
  const drop = (idxPct !== null && prevIdxPct !== null) ? (idxPct - prevIdxPct) : 0;
  return ((idxPct !== null && idxPct <= -0.3) || drop <= -0.25) ? '弱势放量' : (((idxPct !== null && idxPct >= 0.4) || drop >= 0.25) ? '强势放量' : '脉冲放量');
}
// 横幅门槛（页内横幅与全站横幅共用）：同槽 ≥3 指齐放量，且各触发指 prem_bp > 0
export function isBannerWaveOK(slotEvents) { const list = Array.isArray(slotEvents) ? slotEvents : []; return list.length >= 3 && list.every((ev) => { const p = num(ev?.prem_bp); return p !== null && p > 0; }); }
export function aggregateIntradayBars(times, rawBars, granularity = '5m', surgeThresh = 3.0, idxId = '') {
  const { slots, middayIdx, step } = buildFullSessionSlots(granularity), tArr = Array.isArray(times) ? times : [], bArr = Array.isArray(rawBars) ? rawBars : [], nRaw = Math.min(tArr.length, bArr.length);
  const minAmt = idxId === 'all_a' ? (granularity === '1m' ? 1.5 : 7.5) : (granularity === '1m' ? 0.25 : 1.5);
  const buckets = new Array(slots.length).fill(null);
  let lastValidSlot = -1, prevIdxPct = null;
  const makeBucket = (si, a, base, iVal, eVal, pVal) => {
    const ratio = base > 1e-6 ? (a / base) : 0, isSurge = a >= minAmt && ratio >= surgeThresh, tag = isSurge ? classifySlotTag(slots[si], iVal, prevIdxPct) : '';
    if (iVal !== null) prevIdxPct = iVal;
    if (si > lastValidSlot) lastValidSlot = si;
    return { slotIdx: si, t: slots[si], a, b: base, ratio, i: iVal, e: eVal, p: pVal, isSurge, isProtect: isSurge && (tag === '弱势放量' || tag === '尾盘放量'), tag };
  };
  if (step === 1) {
    const mapIdx = new Map(slots.map((s, idx) => [s, idx]));
    for (let k = 0; k < nRaw; k += 1) { const si = mapIdx.get(tArr[k]), b = bArr[k] || {}; if (si !== undefined) buckets[si] = makeBucket(si, num(b.a) ?? 0, num(b.b) ?? 0, num(b.i), num(b.e), num(b.p)); }
  } else {
    const minsMap = new Map(buildFullSessionSlots('1m').slots.map((m, idx) => [m, idx])), acc = new Map();
    for (let k = 0; k < nRaw; k += 1) {
      const mi = minsMap.get(tArr[k]); if (mi === undefined) continue;
      const si = Math.floor(mi / 5), b = bArr[k] || {};
      let g = acc.get(si); if (!g) { g = { a: 0, b: 0, i: null, e: null, p: null }; acc.set(si, g); }
      g.a += num(b.a) ?? 0; g.b += num(b.b) ?? 0;
      if (num(b.i) !== null) g.i = num(b.i);
      if (num(b.e) !== null) g.e = num(b.e);
      if (num(b.p) !== null) g.p = num(b.p);
    }
    [...acc.keys()].sort((x, y) => x - y).forEach((si) => { const g = acc.get(si); buckets[si] = makeBucket(si, Number(g.a.toFixed(3)), Number(g.b.toFixed(3)), g.i, g.e, g.p); });
  }
  return { slots, middayIdx, buckets, lastValidSlot };
}
export function buildIntradayTimeline(indices, order, times, settings) {
  const gran = settings.granularity || '5m', thresh = Number(settings.surgeThresh) || 3.0, events = [];
  (order || []).forEach((id) => {
    const idxObj = id !== 'all_a' ? indices?.[id] : null;
    if (!Array.isArray(idxObj?.bars)) return;
    const agg = aggregateIntradayBars(times, idxObj.bars, gran, thresh, id), leadCode = Array.isArray(idxObj.etfs) && idxObj.etfs[0] ? idxObj.etfs[0].code : '';
    agg.buckets.forEach((bk) => { if (bk?.isSurge) events.push({ t: bk.t, slotIdx: bk.slotIdx, index_id: id, short_name: idxObj.short_name || idxObj.name || id, amt_yi: Number(bk.a.toFixed(2)), base_yi: Number(bk.b.toFixed(2)), ratio: Number(bk.ratio.toFixed(2)), idx_pct: bk.i, prem_bp: bk.p, tag: bk.tag || '脉冲放量', isProtect: bk.isProtect, lead_code: leadCode }); });
  });
  return events.sort((a, b) => (a.t !== b.t ? b.t.localeCompare(a.t) : (a.ratio !== b.ratio ? b.ratio - a.ratio : b.amt_yi - a.amt_yi))).slice(0, 12);
}
function symmetricExtent(vals, minHalf = 0.4, pad = 1.15) {
  const clean = vals.filter((v) => v !== null && Number.isFinite(v)), maxAbs = clean.length ? Math.max(minHalf, ...clean.map(Math.abs)) * pad : minHalf;
  return { lo: -maxAbs, hi: maxAbs };
}
export function buildIntradayChart({ idxId, idxObj, times, settings, compact = true }) {
  const { W, H, PAD_L, PAD_R, PAD_T, PAD_B } = compact ? MATRIX_GEO : SINGLE_GEO, plotW = W - PAD_L - PAD_R, plotH = H - PAD_T - PAD_B, barZoneH = plotH * 0.44, barBaseY = PAD_T + plotH;
  const gran = settings.granularity || '5m', thresh = Number(settings.surgeThresh) || 3.0, { slots, middayIdx, buckets } = aggregateIntradayBars(times, idxObj?.bars, gran, thresh, idxId);
  const nSlots = slots.length, xAt = (i) => PAD_L + (nSlots <= 1 ? 0 : ((i + 0.5) / nSlots) * plotW), barW = Math.max(1.2, (plotW / Math.max(nSlots, 1)) * (gran === '1m' ? 0.72 : 0.68));
  const idxExt = symmetricExtent(buckets.map((bk) => bk?.i ?? null), 0.45, 1.15), premExt = symmetricExtent(buckets.map((bk) => bk?.p ?? null), 12.0, 1.18), amtVals = [];
  buckets.forEach((bk) => { if (!bk) return; amtVals.push(bk.a); if (settings.showBaseline && bk.b > 0) amtVals.push(bk.b); });
  const maxAmt = Math.max(0.5, ...(amtVals.length ? amtVals : [1.0])) * 1.12;
  const yIdx = (v) => PAD_T + ((idxExt.hi - v) / Math.max(idxExt.hi - idxExt.lo, 1e-6)) * plotH;
  const yPrem = (v) => PAD_T + ((premExt.hi - v) / Math.max(premExt.hi - premExt.lo, 1e-6)) * plotH;
  const yAmt = (v) => (v <= 0 ? barBaseY : barBaseY - Math.pow(Math.min(1, v / Math.max(maxAmt, 1e-6)), 0.72) * barZoneH);
  const tickFont = compact ? '9' : '10';
  let gridHtml = '', barsHtml = '';
  (compact ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1]).forEach((f) => {
    const y = (PAD_T + f * plotH).toFixed(1), yTxt = (Number(y) + 3).toFixed(1), rv = idxExt.hi - f * (idxExt.hi - idxExt.lo);
    gridHtml += `<line class="${Math.abs(f - 0.5) < 1e-6 ? 'dp-intra-zero' : 'dp-grid-line'}" x1="${PAD_L}" y1="${y}" x2="${W - PAD_R}" y2="${y}"></line><text class="dp-axis-lbl dp-axis-lbl-r" font-size="${tickFont}" x="${W - PAD_R + 4}" y="${yTxt}">${esc(`${rv > 0.005 ? '+' : ''}${rv.toFixed(compact ? 1 : 2)}%`)}</text>`;
    if (settings.showPremium) { const lv = premExt.hi - f * (premExt.hi - premExt.lo); gridHtml += `<text class="dp-axis-lbl" font-size="${tickFont}" x="${PAD_L - 4}" y="${yTxt}" text-anchor="end">${esc(`${lv > 0.05 ? '+' : ''}${Math.round(lv)}bp`)}</text>`; }
    else if (f === 1 || f === 0.5) gridHtml += `<text class="dp-axis-lbl" font-size="${tickFont}" x="${PAD_L - 4}" y="${yTxt}" text-anchor="end">${esc(`${(f === 1 ? 0 : maxAmt * 0.5).toFixed(1)}亿`)}</text>`;
  });
  const midX = ((xAt(middayIdx) + xAt(Math.min(middayIdx + 1, nSlots - 1))) / 2).toFixed(1);
  gridHtml += `<line class="dp-intra-midday" x1="${midX}" y1="${PAD_T}" x2="${midX}" y2="${barBaseY}"></line>`;
  const xAxisHtml = [['09:30', PAD_L, 'start'], ['11:30', Number(midX), 'middle'], ['15:00', W - PAD_R, 'end']].map(([lbl, x, anchor]) => `<text class="dp-axis-lbl" font-size="${tickFont}" x="${x.toFixed(1)}" y="${H - 5}" text-anchor="${anchor}">${esc(lbl)}</text>`).join('');
  for (let i = 0; i < nSlots; i += 1) {
    const bk = buckets[i]; if (!bk || bk.a <= 0) continue;
    const y = yAmt(bk.a), h = Math.max(1.2, barBaseY - y);
    barsHtml += `<rect class="dp-intra-bar${bk.isProtect ? ' is-surge is-protect' : (bk.isSurge ? ' is-surge' : '')}" x="${(xAt(i) - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="0.6"></rect>`;
  }
  const basePath = settings.showBaseline ? buildLinePath(buckets, xAt, yAmt, (bk) => (bk && bk.b > 0 ? bk.b : null)) : '';
  const idxPath = buildLinePath(buckets, xAt, yIdx, (bk) => (bk ? bk.i : null)), premPath = settings.showPremium ? buildLinePath(buckets, xAt, yPrem, (bk) => (bk ? bk.p : null)) : '';
  const crossHtml = `<line class="dp-cross-x" x1="0" y1="${PAD_T}" x2="0" y2="${barBaseY}" hidden></line><circle class="dp-cross-dot-r" cx="0" cy="0" r="${compact ? '3' : '3.6'}" hidden></circle><circle class="dp-cross-dot-l" cx="0" cy="0" r="${compact ? '2.8' : '3.4'}" hidden></circle>`;
  const svgHtml = `<div class="dp-svg-wrap dp-svg-wrap-intra" data-dp-svg-wrap="1" data-dp-chart-id="${esc(idxId)}"><svg class="dp-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(idxObj?.name || idxId)}盘中分时追踪">${gridHtml}${barsHtml}${basePath ? `<path class="dp-intra-base" d="${basePath}"></path>` : ''}${idxPath ? `<path class="dp-intra-idx" d="${idxPath}"></path>` : ''}${premPath ? `<path class="dp-intra-prem" d="${premPath}"></path>` : ''}${crossHtml}${xAxisHtml}</svg>${compact ? '' : '<div class="dp-tooltip" data-dp-tip="1" hidden></div>'}</div>`;
  return { svgHtml, ctx: { isIntraday: true, idxId, idxObj, compact, W, H, PAD_L, PAD_R, PAD_T, PAD_B, plotW, plotH, slots, buckets, xAt, yIdx, yPrem, yAmt, showPremium: Boolean(settings.showPremium) } };
}
export function formatIntradayReadout(idxObj, bucket, settings) {
  const showRatio = !settings || settings.showCumRatio !== false;
  const tag = (t) => `<span class="dp-mr-tag">${t}</span>`;
  if (bucket) {
    const surgeTag = bucket.isSurge ? `<span class="dp-intra-pill${bucket.isProtect ? ' is-protect' : ''}">${esc(bucket.tag || '脉冲')}</span>` : '';
    return `<span class="dp-mr-left"><span class="dp-mr-pen" title="该时段跟踪ETF成交额">${tag('额')}${esc(fmtYi(bucket.a, 2))}</span>${showRatio ? `<span class="dp-mr-chg ${bucket.isSurge ? 'dp-up' : 'dp-dim'}" title="相对基线放量倍数">${tag('比')}${esc(fmtRatio(bucket.ratio))}</span>` : ''}</span><span class="dp-mr-right"><span class="dp-mr-chg ${signCls(bucket.i)}" title="指数分时涨跌幅">${tag('指')}${esc(pct(bucket.i, 2))}</span>${settings?.showPremium ? `<span class="dp-mr-idx ${signCls(bucket.p)}" title="ETF相对指数溢价差(bp)">${tag('溢')}${esc(fmtBp(bucket.p))}</span>` : ''}${surgeTag}</span>`;
  }
  const sm = idxObj?.summary || {}, ratioCls = (num(sm.cum_ratio) ?? -1) >= 1.5 ? 'dp-up' : 'dp-dim';
  return `<span class="dp-mr-left"><span class="dp-mr-pen" title="盘中累计跟踪ETF成交额">${tag('额')}${esc(fmtYi(sm.amt_yi, 1))}</span>${showRatio ? `<span class="dp-mr-chg ${ratioCls}" title="盘中累计量比">${tag('比')}${esc(fmtRatio(sm.cum_ratio))}</span>` : ''}</span><span class="dp-mr-right"><span class="dp-mr-chg ${signCls(sm.idx_pct)}" title="指数分时涨跌幅">${tag('指')}${esc(pct(sm.idx_pct, 2))}</span>${settings?.showPremium ? `<span class="dp-mr-idx ${signCls(sm.prem_bp)}" title="ETF相对指数溢价差(bp)">${tag('溢')}${esc(fmtBp(sm.prem_bp))}</span>` : ''}</span>`;
}
export function renderIntradayAlertBanner(timeline, meta, settings, dismissedKey = '') {
  if (!settings || settings.showBanner === false || !Array.isArray(timeline) || !timeline.length) return '';
  const latestT = timeline[0].t, slotEvents = timeline.filter((ev) => ev.t === latestT), wave = slotEvents.slice(0, 3), waveKey = `${meta?.date || ''}|${latestT}|${wave.map((e) => e.index_id).join(',')}`;
  if (!wave.length || !isBannerWaveOK(slotEvents) || (dismissedKey && dismissedKey === waveKey)) return '';
  const isProtect = wave.some((e) => e.isProtect), lead = wave[0], badgeText = slotEvents.length >= 2 ? `${slotEvents.length}指齐放量` : (lead.tag || '脉冲放量');
  const summaryParts = wave.map((ev) => `<span class="dp-intra-banner-chip"><b>${esc(ev.short_name)}</b> ${esc(fmtRatio(ev.ratio))}(${esc(fmtYi(ev.amt_yi, 1))}) <span class="${signCls(ev.idx_pct)}">${esc(pct(ev.idx_pct, 2))}</span></span>`).join('<span class="dp-dim">·</span>');
  return `<div class="dp-intra-banner${isProtect ? ' is-protect' : ''}" data-dp-intra-banner="1" role="status" title="${esc(INTRA_BANNER_NOTE)}"><div class="dp-intra-banner-main"><span class="dp-intra-banner-icon">⚡</span><span class="dp-intra-pill${isProtect ? ' is-protect' : ''}">${esc(badgeText)}</span><span class="dp-mcard-dt">${esc(latestT)}</span><span class="dp-intra-banner-items">${summaryParts}</span></div><div class="dp-intra-banner-acts"><button type="button" class="dp-btn dp-btn-outline dp-btn-xs" data-dp-banner-jump="${esc(String(lead.slotIdx ?? 0))}" data-dp-banner-idx="${esc(lead.index_id)}">定位该时刻</button><button type="button" class="dp-btn dp-btn-outline dp-btn-xs" data-dp-banner-dismiss="${esc(waveKey)}" title="暂隐本波异动提醒（出现新异动将重新提醒）">×</button></div></div>`;
}
export function renderIntradayMatrixOverview(quadrants, timeline, meta, settings) {
  const quads = Array.isArray(quadrants) ? quadrants : [], events = Array.isArray(timeline) ? timeline : [], gran = settings?.granularity || '5m', thresh = settings?.surgeThresh || 3.0;
  const quadHtml = quads.length ? `<div class="dp-ov-quad-mini">${quads.map((q) => `<div class="dp-ov-quad-cell"><span class="dp-ov-q-left"><span>${esc(q.name)}</span> <b>${esc(q.share_pct != null ? `${q.share_pct.toFixed(0)}%` : '—')}</b></span><span class="dp-ov-q-right"><span class="dp-dim">${esc(fmtYi(q.amt_yi, 0))}·${esc(num(q.cum_ratio) !== null ? `${q.cum_ratio.toFixed(1)}x` : '—')}</span> <span class="${signCls(q.idx_pct)}">${esc(pct(q.idx_pct, 1))}</span></span></div>`).join('')}</div>` : '<div class="dp-dim">暂无四象限分时汇总</div>';
  const tlHtml = events.length ? `<div class="dp-intra-tl">${events.slice(0, 4).map((ev) => `<div class="dp-surge-item${ev.isProtect ? ' is-high' : ''}" data-dp-select-idx="${esc(ev.index_id)}" data-dp-intra-ev="1" title="点击切换底部 ETF 成交明细"><span class="dp-surge-main"><span class="dp-mcard-dt">${esc(ev.t)}</span><span class="dp-surge-badge${ev.isProtect ? ' is-high' : ''}">${esc(ev.tag)}</span><span class="dp-intra-ev-name">${esc(ev.short_name)}</span><span class="dp-surge-tag">${esc(fmtYi(ev.amt_yi, 1))} (${esc(fmtRatio(ev.ratio))})</span></span><span class="dp-surge-meta"><span class="${signCls(ev.idx_pct)}">${esc(pct(ev.idx_pct, 2))}</span><span class="dp-dim">${esc(fmtBp(ev.prem_bp))}</span></span></div>`).join('')}</div>` : `<div class="dp-dim">当前 ${esc(gran)} / ≥${esc(String(thresh))}x 暂无显著脉冲放量</div>`;
  const baseLbl = meta?.baseline_source === '5d_same_min' ? '5日同分基线' : '20日U型基线';
  return `<div class="dp-mcard-overview" data-dp-overview="1" data-dp-intra-overview="1"><div class="dp-ov-top"><div class="dp-ov-block"><div class="dp-ov-hd"><span>盘中宽基资金四象限</span><span class="dp-dim">核心19只ETF实时成交</span></div>${quadHtml}</div><div class="dp-ov-block dp-ov-sentinel"><div class="dp-ov-hd"><span>脉冲放量时间轴</span><span class="dp-dim">${esc(gran)} · ≥${esc(String(thresh))}x · ${esc(baseLbl)}</span></div>${tlHtml}</div></div><div class="dp-ov-tips"><span><span class="dp-kbd">悬停</span>7图同步分钟十字线</span><span><span class="dp-kbd">右键指数</span>打开K线/自选菜单</span><span><span class="dp-kbd">柱红/橙</span>超阈值脉冲放量</span><span><span class="dp-kbd">蓝线</span>ETF−指数溢价(bp)</span><span class="dp-dim">${esc(INTRA_BANNER_NOTE)}</span></div></div>`;
}
export function renderIntradayEtfTable(idxObj, meta) {
  const etfs = Array.isArray(idxObj?.etfs) ? idxObj.etfs : [], title = idxObj?.name || idxObj?.short_name || '全A';
  const rowsHtml = etfs.length ? etfs.slice(0, 15).map((e) => {
    const c6 = code6(e.code || e.ts_code), ts = e.ts_code || c6, nm = e.name || c6, rCls = (num(e.ratio) ?? -1) >= 1.8 ? 'dp-up' : 'dp-dim';
    return `<tr data-ctx="stock" data-code="${esc(ts)}" data-name="${esc(nm)}"><td><span class="dp-etf-code" data-open-kline="${esc(ts)}" data-open-name="${esc(nm)}" data-code="${esc(ts)}">${esc(c6)}</span></td><td>${esc(nm)}</td><td>${esc(e.index_name || title)}</td><td class="dp-num"><b>${esc(fmtYi(e.amt_yi, 2))}</b></td><td class="dp-num dp-dim">${esc(fmtYi(e.avg20_yi, 1))}</td><td class="dp-num ${rCls}">${esc(fmtRatio(e.ratio))}</td><td class="dp-num ${signCls(e.pct)}">${esc(pct(e.pct, 2))}</td><td class="dp-num ${signCls(e.prem_bp)}">${esc(fmtBp(e.prem_bp))}</td></tr>`;
  }).join('') : '<tr><td colspan="8" class="dp-dim">暂无成分 ETF 盘中分时明细</td></tr>';
  return `<div class="dp-card dp-intra-etf-card" data-dp-bottom="1" data-dp-etf-card="1"><div class="dp-card-hd"><span class="dp-card-title">${esc(title)} · 汇金核心 ETF 篮子实时成交（${esc(String(etfs.length))}只）</span><span class="dp-card-sub">${esc(meta?.date || '')} 截至 ${esc(meta?.asof || '—')} · 表格支持右键跳K线</span></div><div class="dp-tbl-wrap"><table class="dp-tbl"><thead><tr><th>代码</th><th>名称</th><th>归属指数</th><th class="dp-num">当日成交</th><th class="dp-num">20日均额</th><th class="dp-num">折算量比</th><th class="dp-num">涨跌幅</th><th class="dp-num">相对溢价</th></tr></thead><tbody>${rowsHtml}</tbody></table></div></div>`;
}
