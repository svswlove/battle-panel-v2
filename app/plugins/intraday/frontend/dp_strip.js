/** intraday 卡 · 宽基 ETF 分时监控 × 龙队穿透速览（三栏一体卡交互与 DOM 挂载层）。 */
import { esc, num, pct, errText } from './format.js';
import { injectDpStripCss } from './dp_strip.css.js';
import {
  CORE_STRIP_ORDER, PEN_RANK_ORDER, TOTAL_SLOTS,
  buildFocusStageSvg, buildPulseRailSvg, buildStripSvg, fmtBpSigned, fmtRatioX, fmtShortMd, fmtYiOrWan,
  pickDefaultSelection, resolveFocusTarget, stableIndexEtfs, toneCls,
} from './dp_strip_calc.js';

export function createState(host, opts = {}) {
  return {
    host: host || null, api: opts.api || null, onOpenDrill: opts.onOpenDrill || null,
    onData: opts.onData || null, alive: true, loading: false, loadSeq: 0,
    reqDate: '', data: null, error: '', sel: null, userPicked: false,
    hoverSlot: null, stageCtx: null, target: null, ac: null,
  };
}

function renderHeaderReadout(t, slot, times) {
  if (!t) return '<span class="dps-focus-ro">暂无数据</span>';
  const k = slot != null && slot >= 0 && slot < (t.mPct?.length || 0) ? slot : null;
  const pVal = k != null ? t.mPct[k] : t.pct;
  const amtVal = k != null ? t.mAmt[k] : t.lastMinAmtYi;
  const baseVal = k != null ? t.mBase[k] : null;
  const ratVal = k != null ? (baseVal > 1e-6 ? amtVal / baseVal : null) : (t.lastMinRatio ?? t.cumRatio);
  const premVal = k != null ? t.mPrem?.[k] : t.premBp;
  const pxVal = k != null && t.prevClose > 0 && pVal != null ? (t.prevClose * (1 + Number(pVal) / 100)) : t.price;
  const pxHtml = pxVal != null ? `<span class="dps-focus-px">${esc(num(pxVal, 3))}</span>` : `<span class="dps-time">${esc(t.badge || '')}</span>`;
  return `<span class="dps-focus-ro">${pxHtml}`
    + `<b class="${toneCls(pVal)}">${esc(pct(pVal, 2))}</b>`
    + (amtVal != null ? `<span>额 <em class="dps-focus-amt">${esc(fmtYiOrWan(amtVal))}</em></span>` : '')
    + (ratVal != null ? `<span>量比 <b>${esc(fmtRatioX(ratVal))}</b></span>` : '')
    + (premVal != null ? `<span class="${toneCls(premVal)}" title="ETF相对指数溢价差(bp)">溢 ${esc(fmtBpSigned(premVal))}</span>` : '')
    + (k != null && times?.[k] ? `<span class="dps-time">@${esc(times[k])}</span>` : '')
    + '</span>';
}

function renderRightColumn(st) {
  const doc = st.data, meta = doc?.meta || {}, pr = doc?.pen_rank || {};
  const totTxt = doc?.available && meta.total_amt_yi != null ? `${Number(meta.total_amt_yi).toFixed(2)}亿` : '—';
  const dtSub = meta.date ? `${String(meta.date).slice(5)} ${meta.asof || ''}`.trim() : '19只汇金核心';
  const hasPrev = doc?.available && meta.prev_diff_pct != null;
  const baseRatio = (doc?.available && meta.base_cum_yi > 1e-6) ? ((meta.total_amt_yi / meta.base_cum_yi - 1) * 100) : null;
  const cmpLab = hasPrev ? '较昨同期' : '较基线同刻';
  const cmpVal = hasPrev ? meta.prev_diff_pct : baseRatio;
  const cmpTxt = cmpVal != null ? pct(cmpVal, 2) : '—';
  const surgeAmtTxt = doc?.available && meta.surge_total_amt_yi != null ? `放量 ${Number(meta.surge_total_amt_yi).toFixed(2)}亿` : '待开盘追踪';
  const sEtfTxt = doc?.available && meta.surge_etf_count != null ? `${meta.surge_etf_count} 只` : '—';
  const sSegTxt = doc?.available && meta.surge_segment_count != null ? `共 ${meta.surge_segment_count} 段` : '19只监控池';

  const kpisHtml = '<div class="dps-kpis">'
    + `<div class="dps-kpi"><span class="dps-kpi-k">累计成交额</span><b class="dps-kpi-v">${esc(totTxt)}</b><span class="dps-kpi-s">${esc(dtSub)}</span></div>`
    + `<div class="dps-kpi"><span class="dps-kpi-k">${esc(cmpLab)}</span><b class="dps-kpi-v ${toneCls(cmpVal)}">${esc(cmpTxt)}</b><span class="dps-kpi-s">${esc(surgeAmtTxt)}</span></div>`
    + `<div class="dps-kpi"><span class="dps-kpi-k">放量 ETF</span><b class="dps-kpi-v">${esc(sEtfTxt)}</b><span class="dps-kpi-s">${esc(sSegTxt)}</span></div>`
    + '</div>';

  const byId = new Map((Array.isArray(pr.items) ? pr.items : []).map((it) => [it.id, it]));
  const rowsHtml = PEN_RANK_ORDER.map((id) => {
    const it = byId.get(id);
    const nm = it?.short_name || (id === 'all_a' ? '全A宽基' : id);
    const code = it?.index_code || (id === 'all_a' ? '880008.SH' : id);
    const pen = it?.pen_pct != null ? `${Number(it.pen_pct).toFixed(3)}%` : '—';
    const q = it?.pctile_3y != null ? Number(it.pctile_3y) : null;
    const qFrac = q != null ? Math.max(0, Math.min(1, q / 100)).toFixed(4) : '0';
    const qTxt = q != null ? `${q.toFixed(1)}%` : '—';
    const act = st.sel?.idxId === id ? ' is-active' : '';
    return `<div class="dps-pen-row${act}" data-dps-pen-row="${esc(id)}" data-ctx="stock" data-code="${esc(code)}" data-name="${esc(nm)}" title="点击在左侧/中图聚焦 ${esc(nm)}">`
      + `<span class="dps-pen-nm">${esc(nm)}</span>`
      + `<span class="dps-pen-val r">${esc(pen)}</span>`
      + `<span class="dps-pbar" aria-hidden="true"><i class="dps-pbar-fill" style="--pf:${qFrac}"></i></span>`
      + `<span class="dps-pen-q r">${esc(qTxt)}</span>`
      + `<button type="button" class="dps-drill-btn" data-dps-drill="${esc(id)}" title="打开 ${esc(nm)} 3年成本筹码精研舱（投射盘中现价水位线）">精研↗</button>`
      + '</div>';
  }).join('');

  const asofTag = pr.as_of ? `官档截至 ${pr.as_of}` : '待官档回填';
  return `<div class="dps-col dps-col-right">${kpisHtml}`
    + `<div class="dps-pen-box"><div class="dps-pen-hd"><span class="dps-pen-t">龙队宽基穿透率</span><span class="dps-time">${esc(asofTag)}</span></div>`
    + '<div class="dps-pen-th"><span>指数</span><span class="r">穿透率</span><span></span><span class="r">3年分位</span><span class="r">筹码</span></div>'
    + `<div class="dps-pen-list">${rowsHtml}</div></div></div>`;
}

export function paint(st) {
  if (!st?.alive || !st.host) return;
  const doc = st.data, meta = doc?.meta || {};
  const anchorIso = meta.anchor_date || meta.date || '', prevIso = meta.prev_date || '';
  const curD8 = String(st.reqDate || meta.date || '').replace(/\D/g, '').slice(0, 8);
  const ancD8 = String(anchorIso).replace(/\D/g, '').slice(0, 8), prvD8 = String(prevIso).replace(/\D/g, '').slice(0, 8);
  const dBtns = [];
  if (prvD8 && ancD8 && prvD8 !== ancD8) dBtns.push([prvD8, fmtShortMd(prevIso), curD8 === prvD8]);
  if (ancD8) dBtns.push([ancD8, fmtShortMd(anchorIso), !curD8 || curD8 === ancD8]);
  const dSegHtml = dBtns.length > 1
    ? `<span class="dps-dseg" role="group" aria-label="两日分时切换">${dBtns.map(([d8, lbl, on]) => `<button type="button" class="dps-dbtn" data-dps-date="${esc(d8)}" aria-pressed="${on ? 'true' : 'false'}">${esc(lbl)}</button>`).join('')}</span>`
    : (anchorIso ? `<span class="dps-time">${esc(fmtShortMd(anchorIso))}</span>` : '');
  const stateTxt = meta.sim_replay ? `回放 ${meta.asof || ''}` : (meta.is_live ? `实盘 ${meta.asof || ''}` : (meta.asof || ''));

  const leftHd = '<div class="dps-hd"><div class="dps-hd-l"><span class="dps-title">宽基 ETF 分时监控</span>'
    + '<span class="dps-leg"><i class="is-norm"></i>常规</span><span class="dps-leg"><i class="is-warn"></i>脉冲</span><span class="dps-leg"><i class="is-up"></i>护盘放量</span></div>'
    + `<div class="dps-hd-r">${stateTxt ? `<span class="dps-time">${esc(stateTxt)}</span>` : ''}${dSegHtml}</div></div>`;

  if (!doc || !doc.available) {
    const msg = st.error ? `宽基 ETF 分时读取失败：${st.error}` : (doc?.reason || (st.loading ? '正在加载 19 只汇金核心 ETF 分时脉冲与穿透速览…' : '盘中宽基 ETF 分钟线待就绪'));
    st.target = null; st.stageCtx = null;
    st.host.innerHTML = `<div class="dps-grid" data-dps-root="1"><div class="dps-col dps-col-left">${leftHd}<div class="dps-empty">${esc(msg)}</div></div>`
      + `<div class="dps-col dps-col-center"><div class="dps-hd"><span class="dps-title">分时放量检视</span></div><div class="dps-empty">${esc(msg)}</div></div>`
      + `${renderRightColumn(st)}</div>`;
    return;
  }

  if (!st.sel || !st.userPicked && !doc.indices?.[st.sel.idxId]) st.sel = pickDefaultSelection(doc);
  const target = resolveFocusTarget(doc, st.sel);
  st.target = target;
  const times = Array.isArray(doc.times) ? doc.times : [], nFilled = times.length;
  const pulseSvg = buildPulseRailSvg(doc.pulse_nodes, doc.indices);

  const groupsHtml = CORE_STRIP_ORDER.map((idxId) => {
    const idxObj = doc.indices?.[idxId]; if (!idxObj) return '';
    const etfs = stableIndexEtfs(idxObj);
    const isIdxAct = st.sel?.idxId === idxId;
    const strips = etfs.map((e) => {
      const isSel = !target?.isBasket && st.sel?.idxId === idxId && String(e.code) === String(target?.code);
      const tip = `${e.name} (${e.code}) · 累计 ${fmtYiOrWan(e.amt_yi)} · 峰值 ${fmtRatioX(e.peak_ratio)}${e.surge_count ? ` · 放量${e.surge_count}段` : ''}`;
      return `<button type="button" class="dps-strip-btn${isSel ? ' is-selected' : ''}" data-dps-etf="${esc(e.code)}" data-dps-idx="${esc(idxId)}" data-ctx="stock" data-code="${esc(e.ts_code || e.code)}" data-name="${esc(e.name || e.code)}" title="${esc(tip)}">${buildStripSvg(e, nFilled)}</button>`;
    }).join('');
    return `<div class="dps-idx-grp"><button type="button" class="dps-idx-btn${isIdxAct ? ' is-active' : ''}" data-dps-idx-pick="${esc(idxId)}" data-ctx="stock" data-code="${esc(idxObj.index_code || idxId)}" data-name="${esc(idxObj.short_name || idxObj.name)}" title="点击查看 ${esc(idxObj.short_name)} 核心ETF篮子合力">${esc(idxObj.short_name || idxObj.name)}</button><div class="dps-strips">${strips}</div></div>`;
  }).join('');

  const leftCol = `<div class="dps-col dps-col-left">${leftHd}`
    + `<div class="dps-pulse-row"><span class="dps-row-lbl">放量</span>${pulseSvg}</div>`
    + '<div class="dps-axis-row"><span class="dps-row-lbl">指数</span><div class="dps-axis-ticks"><span>09:30</span><span>10:30</span><span>午休</span><span>14:00</span><span>15:00</span></div></div>'
    + `<div class="dps-matrix">${groupsHtml}</div></div>`;

  const built = buildFocusStageSvg(target, times);
  st.stageCtx = built.geo;
  const footScope = meta.is_live ? `截至 ${meta.asof || '—'}` : (meta.sim_replay ? `回放 ${meta.asof || '—'}` : '全天');
  const segCnt = target?.segs?.length || 0;
  const centerCol = `<div class="dps-col dps-col-center" data-ctx="stock" data-code="${esc(target?.tsCode || '')}" data-name="${esc(target?.title || '')}">`
    + `<div class="dps-hd"><div class="dps-hd-l"><span class="dps-focus-name" data-open-kline="${esc(target?.tsCode || '')}" data-open-name="${esc(target?.title || '')}" title="点击打开 ${esc(target?.title || '')} K线">${esc(target?.title || '—')}</span>`
    + `<span data-dps-readout="1">${renderHeaderReadout(target, null, times)}</span></div>`
    + `<span class="dps-time">${esc(meta.asof || '')}</span></div>`
    + `<div class="dps-stage-wrap" data-dps-stage="1">${built.svg}<div class="dps-tip" data-dps-tip="1" hidden></div></div>`
    + `<div class="dps-foot"><span>${esc(footScope)}</span><span>累计成交额 <b class="is-warn">${esc(fmtYiOrWan(target?.cumAmtYi))}</b></span>`
    + `<span>量比峰值 <b>${esc(fmtRatioX(target?.peakRatio))}</b>${target?.peakT ? ` <small>(${esc(target.peakT)})</small>` : ''}</span>`
    + `<span>放量时段 <b>${segCnt} 段</b></span></div></div>`;

  st.host.innerHTML = `<div class="dps-grid" data-dps-root="1">${leftCol}${centerCol}${renderRightColumn(st)}</div>`;
  if (st.hoverSlot !== null) applyHoverSlot(st, st.hoverSlot);
}

function applyHoverSlot(st, slot) {
  if (!st?.host || !st.target || !st.stageCtx) return;
  const times = st.stageCtx.times || [], maxSlot = times.length - 1;
  const k = (slot != null && maxSlot >= 0) ? Math.max(0, Math.min(maxSlot, slot)) : null;
  st.hoverSlot = k;
  const roEl = st.host.querySelector('[data-dps-readout]');
  if (roEl) roEl.innerHTML = renderHeaderReadout(st.target, k, times);
  const cross = st.host.querySelector('.dps-cross-v'), dot = st.host.querySelector('.dps-cross-dot'), tip = st.host.querySelector('[data-dps-tip]');
  const stripCurs = st.host.querySelectorAll('.dps-strip-cur');
  if (k === null) {
    cross?.setAttribute('hidden', ''); dot?.setAttribute('hidden', '');
    if (tip) tip.hidden = true;
    stripCurs.forEach((el) => el.setAttribute('hidden', ''));
    return;
  }
  const x = st.stageCtx.xAt(k), xStr = x.toFixed(1), pVal = st.target.mPct?.[k];
  if (cross) { cross.setAttribute('x1', xStr); cross.setAttribute('x2', xStr); cross.removeAttribute('hidden'); }
  if (dot && pVal != null && Number.isFinite(Number(pVal))) {
    dot.setAttribute('cx', xStr); dot.setAttribute('cy', st.stageCtx.yPct(Number(pVal)).toFixed(1)); dot.removeAttribute('hidden');
  } else dot?.setAttribute('hidden', '');
  const sx = (k + 0.5).toFixed(1);
  stripCurs.forEach((el) => { el.setAttribute('x1', sx); el.setAttribute('x2', sx); el.removeAttribute('hidden'); });
  if (tip) {
    const a = st.target.mAmt?.[k], b = st.target.mBase?.[k], r = b > 1e-6 ? a / b : null, pr = st.target.mPrem?.[k];
    tip.innerHTML = `<div class="dps-tip-t"><span>${esc(times[k] || '')}</span><b class="${toneCls(pVal)}">${esc(pct(pVal, 2))}</b></div>`
      + `<div class="dps-tip-r"><span>时段成交</span><b>${esc(fmtYiOrWan(a))}</b></div>`
      + `<div class="dps-tip-r"><span>时段量比</span><b>${esc(fmtRatioX(r))}</b></div>`
      + (pr != null ? `<div class="dps-tip-r"><span>相对溢价</span><b class="${toneCls(pr)}">${esc(fmtBpSigned(pr))}</b></div>` : '');
    tip.hidden = false;
    const onRight = x < st.stageCtx.W * 0.54;
    tip.style.left = onRight ? 'auto' : '10px'; tip.style.right = onRight ? '50px' : 'auto';
  }
}

const abortAc = (st) => { if (st?.ac) { try { st.ac.abort(); } catch (_) {} st.ac = null; } };

export function bind(st) {
  if (!st?.host) return;
  const doc = st.host.ownerDocument, win = doc?.defaultView;
  injectDpStripCss(doc);
  st.alive = true;
  abortAc(st);
  const AC = win?.AbortController || (typeof AbortController === 'function' ? AbortController : null);
  st.ac = AC ? new AC() : null;
  const sig = st.ac ? { signal: st.ac.signal } : undefined;
  st.host.addEventListener('click', (ev) => {
    const t = ev.target; if (!t?.closest) return;
    let btn;
    if ((btn = t.closest('[data-dps-drill]'))) {
      ev.stopPropagation();
      const id = btn.getAttribute('data-dps-drill');
      if (id && typeof st.onOpenDrill === 'function') st.onOpenDrill(id, st.data);
      return;
    }
    if ((btn = t.closest('[data-dps-date]'))) {
      const d8 = btn.getAttribute('data-dps-date') || '';
      const ancD8 = String(st.data?.meta?.anchor_date || '').replace(/\D/g, '').slice(0, 8);
      const nextReq = (d8 && d8 !== ancD8) ? d8 : '';
      if (nextReq !== st.reqDate) { st.reqDate = nextReq; st.userPicked = false; st.hoverSlot = null; load(st, true); }
      return;
    }
    if ((btn = t.closest('[data-dps-pulse-slot]'))) {
      const idxId = btn.getAttribute('data-dps-pulse-idx'), etfCode = btn.getAttribute('data-dps-pulse-etf'), sl = Number(btn.getAttribute('data-dps-pulse-slot'));
      st.hoverSlot = Number.isFinite(sl) ? sl : null;
      if (idxId) { st.sel = etfCode ? { kind: 'etf', idxId, etfCode } : { kind: 'basket', idxId, etfCode: '' }; st.userPicked = true; paint(st); }
      else if (st.hoverSlot !== null) applyHoverSlot(st, st.hoverSlot);
      return;
    }
    if ((btn = t.closest('[data-dps-etf]'))) {
      st.sel = { kind: 'etf', idxId: btn.getAttribute('data-dps-idx') || '000300.SH', etfCode: btn.getAttribute('data-dps-etf') || '' };
      st.userPicked = true; paint(st); return;
    }
    if ((btn = t.closest('[data-dps-idx-pick]'))) {
      const idxId = btn.getAttribute('data-dps-idx-pick');
      if (!idxId) return;
      if (st.sel?.idxId === idxId && st.sel?.kind === 'basket') {
        const first = stableIndexEtfs(st.data?.indices?.[idxId])[0];
        st.sel = first ? { kind: 'etf', idxId, etfCode: String(first.code) } : { kind: 'basket', idxId, etfCode: '' };
      } else st.sel = { kind: 'basket', idxId, etfCode: '' };
      st.userPicked = true; paint(st); return;
    }
    if ((btn = t.closest('[data-dps-pen-row]'))) {
      const idxId = btn.getAttribute('data-dps-pen-row');
      if (!idxId) return;
      if (idxId === 'all_a') st.sel = { kind: 'basket', idxId: 'all_a', etfCode: '' };
      else {
        const first = stableIndexEtfs(st.data?.indices?.[idxId])[0];
        st.sel = first ? { kind: 'etf', idxId, etfCode: String(first.code) } : { kind: 'basket', idxId, etfCode: '' };
      }
      st.userPicked = true; paint(st);
    }
  }, sig);

  const onMove = (ev) => {
    if (!st.stageCtx || !st.data?.available) return;
    const stageEl = ev.target?.closest?.('[data-dps-stage]');
    if (stageEl) {
      const svg = stageEl.querySelector('.dps-stage-svg'), r = svg?.getBoundingClientRect?.();
      if (!r || r.width <= 0) return;
      const svgX = ((ev.clientX - r.left) / r.width) * st.stageCtx.W;
      const frac = Math.max(0, Math.min(0.9999, (svgX - st.stageCtx.ML) / Math.max(1, st.stageCtx.plotW)));
      applyHoverSlot(st, Math.floor(frac * TOTAL_SLOTS)); return;
    }
    const stripEl = ev.target?.closest?.('.dps-strip-btn');
    if (stripEl) {
      const r = stripEl.getBoundingClientRect?.();
      if (!r || r.width <= 0) return;
      const frac = Math.max(0, Math.min(0.9999, (ev.clientX - r.left) / r.width));
      applyHoverSlot(st, Math.floor(frac * TOTAL_SLOTS)); return;
    }
    if (st.hoverSlot !== null) applyHoverSlot(st, null);
  };
  st.host.addEventListener('pointermove', onMove, sig);
  st.host.addEventListener('mousemove', onMove, sig);
  st.host.addEventListener('mouseleave', () => { if (st.hoverSlot !== null) applyHoverSlot(st, null); }, sig);
}

export function unbind(st) {
  if (!st) return;
  st.alive = false;
  abortAc(st);
}

export function resetForClockChange(st, dateChanged = false) {
  if (!st) return;
  if (dateChanged) { st.reqDate = ''; st.userPicked = false; st.sel = null; }
  st.hoverSlot = null;
}

export function focusIndex(st, idxId, slotIdx) {
  if (!st?.alive || !idxId) return;
  if (idxId === 'all_a') st.sel = { kind: 'basket', idxId: 'all_a', etfCode: '' };
  else {
    const first = stableIndexEtfs(st.data?.indices?.[idxId])[0];
    st.sel = first ? { kind: 'etf', idxId, etfCode: String(first.code) } : { kind: 'basket', idxId, etfCode: '' };
  }
  st.userPicked = true; paint(st);
  if (Number.isFinite(Number(slotIdx))) applyHoverSlot(st, Number(slotIdx));
}

export async function load(st, force = false) {
  if (!st?.alive || !st.api) return null;
  const seq = ++st.loadSeq;
  st.loading = true; st.error = '';
  if (!st.data) paint(st);
  const qs = [...(st.reqDate ? [`date=${encodeURIComponent(st.reqDate)}`] : []), ...(force ? ['force=1'] : [])];
  let doc = null;
  try {
    doc = await st.api.get(`/api/p/intraday/penetration-intraday${qs.length ? '?' + qs.join('&') : ''}`);
  } catch (e) {
    if (!st.alive || seq !== st.loadSeq) return null;
    st.loading = false;
    if (!st.data) { st.error = errText(e); paint(st); }
    return null;
  }
  if (!st.alive || seq !== st.loadSeq) return null;
  st.data = doc; st.loading = false;
  if (!st.userPicked && doc?.available) st.sel = pickDefaultSelection(doc);
  if (typeof st.onData === 'function') st.onData(doc);
  paint(st);
  return doc;
}
