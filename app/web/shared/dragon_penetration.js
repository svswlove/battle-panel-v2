// 多指数龙队穿透率 · 共享交互式前端组件（单源共用：intraday & review）
import { esc, num, fmtNum, pct, pp, code6, errText } from './format.js';
import { subscribeTheme, readThemePalette } from './theme.js';
import { injectDragonPenetrationCss } from './dragon_penetration.css.js';
import {
  MIN_ZOOM_DAYS, fmtPctPlain, fmtYi, fmtSignedYi, signCls, gradeBadge, isGradeCIndex,
  pickSeriesVal, normalizeStyleBreakdown, buildMasterCalendar, clampWindow, computePresetWindow,
  zoomOutWindowByDrag, panWindowBy, lookupPointAt, buildAlignedChart, formatMatrixReadout,
  renderMatrixOverviewCard, pickLiveEtfForIndex,
} from './dragon_penetration_matrix.js';
import {
  SURGE_THRESH_OPTIONS, readIntraSettings, writeIntraSettings, buildIntradayTimeline,
  buildIntradayChart, formatIntradayReadout, renderIntradayAlertBanner,
  renderIntradayMatrixOverview, renderIntradayEtfTable,
} from './dragon_penetration_intraday.js';

export { injectDragonPenetrationCss };

const VIEW_MODE_KEY = 'v2.dp.viewMode';
const DEFAULT_ORDER = ['all_a', '000300.SH', '000016.SH', '000905.SH', '000852.SH', '000688.SH', '399006.SZ'];
const RANGE_SPECS = [
  { id: '3m', label: '近3月', days: 65 },
  { id: '1y', label: '近1年', days: 250 },
  { id: '3y', label: '全3年', days: 0 },
];

const readViewMode = () => {
  try { return (typeof localStorage !== 'undefined' && localStorage.getItem(VIEW_MODE_KEY) === 'single') ? 'single' : 'matrix'; }
  catch (e) { return 'matrix'; }
};
const writeViewMode = (mode) => {
  try { if (typeof localStorage !== 'undefined') localStorage.setItem(VIEW_MODE_KEY, mode === 'single' ? 'single' : 'matrix'); }
  catch (e) { /* ignore */ }
};
function getCaliberSpecs(idxId, idxObj) {
  if (idxId === '000300.SH') return [{ id: 'main', label: 'BV2自由流通' }, { id: 'alt', label: (idxObj && idxObj.alt_label) || 'Z哥成分复算' }, { id: 'sh', label: '纯沪市19只' }];
  if (idxId === 'all_a') return [{ id: 'main', label: '核心龙队宽基' }, { id: 'alt', label: (idxObj && idxObj.alt_label) || '含中证A500广义宽基' }];
  return [];
}
const emitToast = (detail) => {
  try { if (typeof document !== 'undefined' && typeof CustomEvent === 'function') document.dispatchEvent(new CustomEvent('panel:toast', { detail })); }
  catch (e) { /* ignore */ }
};
const tipRow = (k, v) => `<div class="dp-tip-row"><span class="dp-tip-k">${k}</span><span class="dp-tip-v">${esc(v)}</span></div>`;

export function createDragonPenetration(host, opts = {}) {
  const doc = (host && host.ownerDocument) || (typeof document !== 'undefined' ? document : null);
  const win = (doc && doc.defaultView) || (typeof window !== 'undefined' ? window : null);
  const api = opts.api, mode = opts.mode || 'intraday';

  const st = {
    alive: true, loading: false, loaded: false, loadSeq: 0, mode,
    trackMode: mode === 'intraday' ? 'live' : 'history', viewMode: readViewMode(),
    reviewDate: opts.reviewDate || '', data: null, error: '',
    intraData: null, intraLoaded: false, intraLoading: false, intraError: '', intraSeq: 0,
    intraSettings: readIntraSettings(), dismissedBannerKey: '',
    order: [], activeId: '000300.SH', rangeId: '1y', caliberByIdx: Object.create(null),
    showShOverlay: false, palette: {}, masterDates: [], indexMaps: Object.create(null),
    zoomStart: 0, zoomEnd: 0, isCustomZoom: false, zoomInited: false,
    chartRefs: [], hoverGi: null, pan: null, brush: null,
    offTheme: null, ac: null, winHandlers: null, root: null,
  };

  if (doc) { injectDragonPenetrationCss(doc); st.palette = readThemePalette(doc); }
  const root = doc ? doc.createElement('div') : null;
  if (root) {
    root.className = 'dp-root';
    root.setAttribute('data-dp-mode', mode);
    if (host) { host.textContent = ''; host.appendChild(root); }
  }
  st.root = root;

  const getActiveCaliber = (idxId, idxObj) => {
    const specs = getCaliberSpecs(idxId, idxObj);
    if (!specs.length) return 'main';
    const cur = st.caliberByIdx[idxId];
    return specs.some((s) => s.id === cur) ? cur : specs[0].id;
  };
  const syncZoomToPreset = (rangeId) => {
    const w = computePresetWindow(st.masterDates.length, rangeId, RANGE_SPECS);
    st.zoomStart = w.start; st.zoomEnd = w.end; st.isCustomZoom = false; st.zoomInited = true;
  };
  const checkCustomZoomFlag = () => {
    const p = computePresetWindow(st.masterDates.length, st.rangeId, RANGE_SPECS);
    st.isCustomZoom = !(st.zoomStart === p.start && st.zoomEnd === p.end);
  };
  const renderFallback = (title, desc) => {
    if (!st.root) return;
    st.chartRefs = [];
    st.root.innerHTML = `<div class="dp-empty"><div class="dp-empty-title">${esc(title)}</div><div class="dp-empty-desc">${esc(desc)}</div>`
      + `<div><code class="dp-cmd">python tools/dragon_penetration_build.py --backfill</code></div>`
      + `<div><button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">重新加载</button></div></div>`;
  };
  const ctxAttrsForIndex = (idxObj, fallbackId) => {
    const code = (idxObj && idxObj.index_code) || (fallbackId === 'all_a' ? '880008.SH' : fallbackId) || '';
    const name = (idxObj && (idxObj.short_name || idxObj.name)) || code;
    return code ? ` data-ctx="stock" data-code="${esc(code)}" data-name="${esc(name)}"` : '';
  };

  const renderTrackToggle = () => {
    const isLive = st.trackMode === 'live';
    return `<div class="dp-seg dp-seg-mode" role="group" aria-label="追踪与历史模式切换">`
      + `<button type="button" class="dp-btn${isLive ? ' is-active' : ''}" data-dp-track="live" aria-pressed="${isLive ? 'true' : 'false'}">⚡ 盘中追踪</button>`
      + `<button type="button" class="dp-btn${!isLive ? ' is-active' : ''}" data-dp-track="history" aria-pressed="${!isLive ? 'true' : 'false'}">📈 历史穿透</button></div>`;
  };
  const renderViewToggle = () => {
    const isMat = st.viewMode === 'matrix';
    return `<div class="dp-seg dp-seg-view" role="group" aria-label="视图模式切换">`
      + `<button type="button" class="dp-btn${isMat ? ' is-active' : ''}" data-dp-view="matrix" aria-pressed="${isMat ? 'true' : 'false'}">⊞ 多指数矩阵</button>`
      + `<button type="button" class="dp-btn${!isMat ? ' is-active' : ''}" data-dp-view="single" aria-pressed="${!isMat ? 'true' : 'false'}">◰ 单图精研</button></div>`;
  };

  const renderTopStrip = (order, indices, isLive = false) => (
    `<div class="dp-idx-strip" role="tablist" aria-label="${isLive ? '盘中龙队追踪指数切换' : '龙队穿透指数切换'}">`
    + order.map((id) => {
      const it = indices[id];
      if (!it) return '';
      const sel = id === st.activeId ? 'true' : 'false';
      const badge = isLive ? `<span class="dp-grade dp-grade-a">${esc(String(it.etf_count || 0))}只ETF</span>` : gradeBadge(it.precision_grade);
      const val = isLive ? fmtYi((it.summary || {}).amt_yi, 1) : fmtPctPlain((it.latest || {}).pen_pct, 2);
      const chgRaw = isLive ? (it.summary || {}).idx_pct : (it.latest || {}).chg_1d_pp;
      const chgStr = isLive ? pct(chgRaw, 2) : pp(chgRaw, 2);
      return `<button type="button" class="dp-idx-pill" role="tab" data-dp-idx="${esc(id)}"${ctxAttrsForIndex(it, id)} aria-selected="${sel}">`
        + `<div class="dp-idx-hd"><span class="dp-idx-name">${esc(it.short_name || it.name || id)}</span>${badge}</div>`
        + `<div class="dp-idx-val"><span class="dp-idx-pen">${esc(val)}</span><span class="dp-idx-chg ${signCls(chgRaw)}">${esc(chgStr)}</span></div></button>`;
    }).join('') + '</div>'
  );

  const renderToolbar = (meta, idxId, idxObj, caliber) => {
    const isMatrix = st.viewMode === 'matrix';
    const rangeBtns = RANGE_SPECS.map((r) => {
      const act = !st.isCustomZoom && st.rangeId === r.id;
      return `<button type="button" class="dp-btn${act ? ' is-active' : ''}" data-dp-range="${esc(r.id)}" aria-pressed="${act ? 'true' : 'false'}">${esc(r.label)}</button>`;
    }).join('');
    let zoomPillHtml = '';
    if (st.isCustomZoom && st.masterDates.length) {
      zoomPillHtml = `<span class="dp-zoom-pill" data-dp-zoom-pill="1"><span>🔍 已放大：${esc(st.masterDates[st.zoomStart] || '—')} ~ ${esc(st.masterDates[st.zoomEnd] || '—')}（${esc(String(st.zoomEnd - st.zoomStart + 1))}日）</span>`
        + `<button type="button" class="dp-zoom-reset" data-dp-action="reset-zoom">↺ 恢复</button></span>`;
    }
    let calHtml = '', shToggleHtml = '';
    if (!isMatrix) {
      const calSpecs = getCaliberSpecs(idxId, idxObj);
      if (calSpecs.length) {
        calHtml = `<div class="dp-tb-group"><span class="dp-tb-lbl">口径</span><div class="dp-seg">${calSpecs.map((c) => (
          `<button type="button" class="dp-btn${caliber === c.id ? ' is-active' : ''}" data-dp-caliber="${esc(c.id)}" aria-pressed="${caliber === c.id ? 'true' : 'false'}">${esc(c.label)}</button>`
        )).join('')}</div></div>`;
      }
      const grade = String((idxObj && idxObj.precision_grade) || 'A').toUpperCase();
      if ((grade === 'A' || grade === 'B') && caliber !== 'sh' && idxObj && Array.isArray(idxObj.series) && idxObj.series.some((pt) => num(pt.p_sh) !== null)) {
        shToggleHtml = `<button type="button" class="dp-btn dp-btn-outline${st.showShOverlay ? ' is-active' : ''}" data-dp-action="toggle-sh" aria-pressed="${st.showShOverlay ? 'true' : 'false'}">叠加纯沪市官档虚线</button>`;
      }
    }
    const releaseNote = (meta && meta.share_release_note) || '盘后22:00放数';
    const asOf = (meta && meta.as_of) || ((idxObj && idxObj.latest && idxObj.latest.date) || '—');
    return `<div class="dp-toolbar"><div class="dp-tb-group">${renderTrackToggle()}${renderViewToggle()}<span class="dp-tb-lbl">区间</span><div class="dp-seg">${rangeBtns}</div>${zoomPillHtml}${calHtml}${shToggleHtml}</div>`
      + `<div class="dp-tb-group"><span class="dp-meta-note"><span class="dp-meta-tag">截至 ${esc(asOf)}</span>${(meta && meta.sim_replay) ? '<span class="dp-meta-tag">复盘回放</span>' : ''}<span>${esc(releaseNote)}</span></span>`
      + (st.isCustomZoom ? '' : '<button type="button" class="dp-btn dp-btn-outline dp-btn-xs" data-dp-action="reset-zoom" title="重置到当前预设区间">↺ 重置视角</button>')
      + `<button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">刷新</button></div></div>`;
  };

  const renderKpis = (idxObj, caliber, live) => {
    const lt = (idxObj && idxObj.latest) || {};
    const curPen = caliber === 'alt' ? (lt.pen_alt_pct ?? lt.pen_pct) : (caliber === 'sh' ? (lt.pen_sh_pct ?? lt.pen_pct) : lt.pen_pct);
    const shPct = num(idxObj && idxObj.sh_share_pct);
    const splitText = `沪 ${fmtYi(lt.sh_aum_yi, 1)} / 深 ${fmtYi(lt.sz_aum_yi, 1)}${shPct !== null ? (' · 沪占比 ' + shPct.toFixed(1) + '%') : ''}`;
    const max3 = lt.max_3y || {}, min3 = lt.min_3y || {}, pctile = num(lt.pctile_3y);
    let liveVal = '收盘定格', liveSub = (live && live.note) || '盘后官档定格，盘中时段显示龙头ETF脉冲';
    if (live && live.available) {
      const picked = pickLiveEtfForIndex(idxObj, live);
      if (picked && picked.etf) {
        const topLive = picked.etf;
        const chg = num(topLive.pct_chg ?? topLive.chg_pct ?? topLive.pct);
        liveVal = `${topLive.name || code6(topLive.code)} ${pct(chg, 2)}`;
        const amt = topLive.amount_yi != null ? fmtYi(topLive.amount_yi, 1) : '';
        liveSub = (live.asof ? ('实时 ' + live.asof) : '盘中实时') + (amt ? (' · 成交 ' + amt) : '')
          + (picked.matchedIndex ? ' · 本指数龙头' : '') + (picked.totalCount > 1 ? (' · 共监控' + picked.totalCount + '只') : '');
      } else { liveVal = '实时在线'; liveSub = live.asof ? ('截至 ' + live.asof) : '盘中脉冲已接入'; }
    }
    return `<div class="dp-kpis">`
      + `<div class="dp-kpi"><div class="dp-kpi-k"><span>当前穿透率</span>${gradeBadge(idxObj && idxObj.precision_grade)}</div><div class="dp-kpi-v">${esc(fmtPctPlain(curPen, 2))}</div><div class="dp-kpi-sub">日变 <span class="${signCls(lt.chg_1d_pp)}">${esc(pp(lt.chg_1d_pp, 2))}</span> · ${esc(lt.date || '—')}</div></div>`
      + `<div class="dp-kpi"><div class="dp-kpi-k"><span>近5日 · 20日变动</span></div><div class="dp-kpi-v ${signCls(lt.chg_5d_pp)}">${esc(pp(lt.chg_5d_pp, 2))}</div><div class="dp-kpi-sub">近20日 <span class="${signCls(lt.chg_20d_pp)}">${esc(pp(lt.chg_20d_pp, 2))}</span></div></div>`
      + `<div class="dp-kpi"><div class="dp-kpi-k"><span>跟踪ETF总规模</span><span>${esc(String((idxObj && idxObj.etf_count) || 0))}只</span></div><div class="dp-kpi-v">${esc(fmtYi(lt.aum_yi, 1))}</div><div class="dp-kpi-sub">${esc(splitText)}</div></div>`
      + `<div class="dp-kpi"><div class="dp-kpi-k"><span>3年历史分位</span></div><div class="dp-kpi-v">${esc(pctile !== null ? (pctile.toFixed(1) + '%') : '—')}</div><div class="dp-kpi-sub">高 ${esc(fmtPctPlain(max3.val, 2))}(${esc(String(max3.date || '—').slice(2))}) · 低 ${esc(fmtPctPlain(min3.val, 2))}(${esc(String(min3.date || '—').slice(2))})</div></div>`
      + `<div class="dp-kpi"><div class="dp-kpi-k"><span>对应指数点位</span><span>${esc((idxObj && idxObj.index_code) || '—')}</span></div><div class="dp-kpi-v">${esc(fmtNum(lt.index_close, 2))}</div><div class="dp-kpi-sub">自由流通分母 ${esc(fmtYi(lt.denom_yi, 0))}</div></div>`
      + `<div class="dp-kpi" data-dp-kpi-live="1"><div class="dp-kpi-k"><span>盘中实时脉冲</span></div><div class="dp-kpi-v dp-kpi-v-sm">${esc(liveVal)}</div><div class="dp-kpi-sub">${esc(liveSub)}</div></div></div>`;
  };

  const renderMatrixGrid = (order, indices, renderCard, overviewHtml, extraAttr = '') => {
    const hasAllA = order.includes('all_a') && Boolean(indices.all_a);
    const ordered = hasAllA ? [...order.filter((id) => id !== 'all_a'), 'all_a'] : order;
    return `<div class="dp-matrix-grid" data-dp-matrix="1"${extraAttr}>${ordered.map(renderCard).join('')}${overviewHtml}</div>`;
  };

  const renderMatrixSection = (order, indices, sentinel) => {
    const contexts = [];
    const renderCard = (id) => {
      const idxObj = indices[id];
      if (!idxObj) return '';
      const built = buildAlignedChart({ idxId: id, idxObj, idxMap: st.indexMaps[id], masterDates: st.masterDates, zoomStart: st.zoomStart, zoomEnd: st.zoomEnd, caliber: 'main', showShOverlay: false, compact: true });
      contexts.push(built.ctx);
      return `<div class="dp-mcard${id === st.activeId ? ' is-selected' : ''}" data-dp-mcard="${esc(id)}"${ctxAttrsForIndex(idxObj, id)}>`
        + `<div class="dp-mcard-hd" data-dp-select-idx="${esc(id)}" title="点击联动下方跟踪ETF明细"><span class="dp-mcard-title"><span class="dp-mcard-name">${esc(idxObj.short_name || idxObj.name || id)}</span>${gradeBadge(idxObj.precision_grade)}</span>`
        + `<button type="button" class="dp-mcard-drill" data-dp-drill="${esc(id)}" title="进入单图精研（保持当前缩放窗口）">精研 ↗</button></div>`
        + `<div class="dp-mcard-readout" data-dp-select-idx="${esc(id)}" data-dp-mreadout="${esc(id)}">${formatMatrixReadout(idxObj, null, null, isGradeCIndex(id, idxObj), 'main')}</div>`
        + `<div class="dp-svg-wrap" data-dp-svg-wrap="1" data-dp-chart-id="${esc(id)}">${built.svgHtml}<div class="dp-brush-badge" data-dp-brush-badge="1" hidden></div></div></div>`;
    };
    return { html: renderMatrixGrid(order, indices, renderCard, renderMatrixOverviewCard(indices.all_a, sentinel)), contexts };
  };

  const renderSingleChartSection = (idxId, idxObj, caliber) => {
    const isGradeC = isGradeCIndex(idxId, idxObj);
    if (!st.masterDates.length) {
      return { html: `<div class="dp-card"><div class="dp-card-hd"><span class="dp-card-title">${esc((idxObj && idxObj.name) || idxId)} · 穿透率走势</span></div><div class="dp-dim" style="padding:18px 0">暂无时间序列数据</div></div>`, contexts: [] };
    }
    const built = buildAlignedChart({ idxId, idxObj, idxMap: st.indexMaps[idxId], masterDates: st.masterDates, zoomStart: st.zoomStart, zoomEnd: st.zoomEnd, caliber, showShOverlay: st.showShOverlay, compact: false });
    const showSh = !isGradeC && caliber !== 'sh' && st.showShOverlay && built.ctx.pts.some((pt) => pt && num(pt.p_sh) !== null);
    const legItems = isGradeC
      ? ['<span class="dp-leg-item"><span class="dp-leg-dot" style="background:var(--warn)"></span>季报锚点(阶梯虚线)</span>', '<span class="dp-leg-item"><span class="dp-leg-line" style="background:var(--accent)"></span>2026-12-10起官档日频</span>']
      : [
        `<span class="dp-leg-item"><span class="dp-leg-line" style="background:${caliber === 'alt' ? 'var(--dp-alt-accent, var(--purple-300))' : (caliber === 'sh' ? 'var(--dp-sh-accent, var(--cyan-300))' : 'var(--accent)')}"></span>${esc(caliber === 'alt' ? ((idxObj && idxObj.alt_label) || '辅助口径') : (caliber === 'sh' ? '纯沪市官档(%)' : '主口径穿透率(%)'))}</span>`,
        ...(showSh ? ['<span class="dp-leg-item"><span class="dp-leg-dashed"></span>纯沪市官档(%)</span>'] : []),
      ];
    legItems.push(`<span class="dp-leg-item"><span class="dp-leg-line" style="background:var(--dp-idx-accent, var(--mf-orange))"></span>${esc((idxObj && idxObj.short_name) || '指数')}收盘(右轴)</span>`);
    const cBanner = isGradeC ? '<div class="dp-c-banner">纯深市不伪造历史日频份额：历史段仅以离散季报锚点+阶梯虚线呈现，自 2026-12-10 起以实线连接深交所官档日频点。</div>' : '';
    return {
      html: `<div class="dp-card"><div class="dp-card-hd"${ctxAttrsForIndex(idxObj, idxId)}><span class="dp-card-title">${esc((idxObj && idxObj.name) || idxId)} · 穿透率与指数走势</span><div class="dp-legend">${legItems.join('')}</div></div>`
        + `<div class="dp-svg-wrap" data-dp-svg-wrap="1" data-dp-chart-id="${esc(idxId)}">${built.svgHtml}<div class="dp-brush-badge" data-dp-brush-badge="1" hidden></div><div class="dp-tooltip" data-dp-tip="1" hidden></div></div>${cBanner}</div>`,
      contexts: [built.ctx],
    };
  };

  const renderStyleQuad = (idxId, idxObj) => {
    if (idxId !== 'all_a') return '';
    const quads = normalizeStyleBreakdown(idxObj && idxObj.style_breakdown);
    if (!quads.length) return '';
    const totalShare = quads.reduce((acc, q) => acc + (q.share || 0), 0) || 100;
    const barSegs = quads.map((q, i) => `<div class="dp-quad-seg dp-quad-seg-${i % 4}" style="width:${(((q.share || 0) / totalShare) * 100).toFixed(2)}%" title="${esc(q.name + ' ' + fmtPctPlain(q.share, 1))}"></div>`).join('');
    const items = quads.map((q, i) => `<div class="dp-quad-item"><div class="dp-quad-hd"><span><span class="dp-quad-dot dp-quad-seg-${i % 4}"></span>${esc(q.name)}</span><span>${esc(fmtPctPlain(q.share, 1))}</span></div><div class="dp-quad-meta"><span>规模 ${esc(fmtYi(q.aum, 1))}</span><span class="${signCls(q.chg5d)}">近5日 ${esc(fmtSignedYi(q.chg5d, 1))}</span></div></div>`).join('');
    return `<div class="dp-card"><div class="dp-card-hd"><span class="dp-card-title">全A 龙队宽基风格四象限分布</span><span class="dp-card-sub">大盘蓝筹 / 中盘500 / 小盘1000 / 双创规模占比与近5日资金流向</span></div><div class="dp-quad-bar">${barSegs}</div><div class="dp-quad-grid">${items}</div></div>`;
  };

  const renderBottom = (idxObj, meta, sentinel) => {
    const etfs = Array.isArray(idxObj && idxObj.top_etfs) ? idxObj.top_etfs : [];
    const idxTitle = (idxObj && (idxObj.short_name || idxObj.name)) || '';
    const etfRows = etfs.length ? etfs.map((e) => {
      const code = e.code || '', name = e.name || code;
      return `<tr data-ctx="stock" data-code="${esc(code)}" data-name="${esc(name)}">`
        + `<td><span class="dp-klink" data-open-kline="${esc(code)}" data-open-name="${esc(name)}">${esc(name)}</span><span class="dp-code dp-klink" data-open-kline="${esc(code)}" data-open-name="${esc(name)}">${esc(code6(code))}</span></td>`
        + `<td><span class="dp-ex">${esc(e.ex || '—')}</span></td><td class="n">${esc(fmtNum(e.aum_yi, 2))}</td><td class="n">${esc(fmtNum(e.shares_yi, 2))}</td>`
        + `<td class="n ${signCls(e.chg_1d_yi)}">${esc(fmtSignedYi(e.chg_1d_yi, 2))}</td><td class="n">${esc(fmtNum(e.close, 3))}</td><td class="dp-note-cell">${esc(e.huijin_note || '—')}</td></tr>`;
    }).join('') : '<tr><td colspan="7" class="dp-dim">暂无核心跟踪 ETF 明细</td></tr>';

    const leftCard = `<div class="dp-card" data-dp-etf-card="1"><div class="dp-card-hd"><span class="dp-card-title">${idxTitle ? esc(idxTitle) + ' · ' : ''}核心跟踪 ETF 明细（点击直达 K 线）</span><span class="dp-card-sub">共 ${esc(String(etfs.length))} 只</span></div>`
      + `<div class="dp-tbl-wrap"><table class="dp-tbl"><thead><tr><th>标的 / 代码</th><th>所</th><th class="n">规模(亿)</th><th class="n">份额(亿份)</th><th class="n">日变(亿)</th><th class="n">收盘</th><th>汇金持仓备注</th></tr></thead><tbody>${etfRows}</tbody></table></div></div>`;

    const sn = sentinel || {}, watchList = Array.isArray(sn.watch_indices) ? sn.watch_indices : [];
    const anomalies = Array.isArray(sn.anomalies) ? sn.anomalies : [], excluded = Array.isArray(sn.excluded_indices) ? sn.excluded_indices : [];
    const govNotes = Array.isArray(sn.governance_notes) ? sn.governance_notes : [];
    const watchHtml = watchList.length ? `<div class="dp-watch-list">${watchList.map((w) => {
      const chgRaw = w.chg_5d_yi ?? w.chg_1d_yi, chg = chgRaw != null ? fmtSignedYi(chgRaw, 1) : '';
      return `<div class="dp-watch-item"><div><b>${esc(w.name || w.id || '观察指数')}</b>${w.note ? ` <span class="dp-dim">${esc(w.note)}</span>` : ''}</div>`
        + `<div style="font-family:var(--font-num)"><b>${esc(w.pen_pct != null ? fmtPctPlain(w.pen_pct, 2) : '—')}</b> · ${esc(w.aum_yi != null ? fmtYi(w.aum_yi, 1) : '—')}${chg ? ` <span class="${signCls(chgRaw)}">${esc(chg)}</span>` : ''}</div></div>`;
    }).join('')}</div>` : '<div class="dp-dim" style="font-size:11px">暂无观察指数数据</div>';

    const anomHtml = anomalies.length ? `<div class="dp-anom-list">${anomalies.map((a) => `<div class="dp-anom-item">${esc(typeof a === 'string' ? a : `${a.name || a.index || a.code || '异动'}：${a.reason || a.detail || a.note || '放量/净申购异动'}`)}</div>`).join('')}</div>` : '<div class="dp-dim" style="font-size:11px">当前无非核心宽基放量 / 净申购异动</div>';
    const exclHtml = excluded.length ? `<div class="dp-excl-list">${excluded.map((ex) => `<div class="dp-excl-item"><b>${esc(typeof ex === 'string' ? ex : (ex.name || ex.id || '—'))}</b><span class="dp-dim">${esc(typeof ex === 'string' ? '无官方持仓' : (ex.reason || ex.note || '无持仓'))}</span></div>`).join('')}</div>` : '<div class="dp-dim" style="font-size:11px">暂无排除清单</div>';
    const govListHtml = govNotes.length ? `<ul class="dp-gov-note">${govNotes.map((g) => `<li>${esc(String(g))}</li>`).join('')}</ul>` : '';

    const vs = sn.volume_surges && typeof sn.volume_surges === 'object' ? sn.volume_surges : {};
    const vsItems = Array.isArray(vs.items) ? vs.items : [];
    const vsTitleSub = vs.mode === 'live' ? `盘中实时 ${vs.asof || ''}${vs.progress_pct != null ? (' · 进度 ' + vs.progress_pct + '%') : ''}` : (vs.mode === 'postclose' ? `收盘定格 ${vs.asof || ''}` : (vs.mode === 'historical' ? '历史回放不叠加当日放量' : '待交易时段'));
    const surgeFullHtml = vsItems.length ? `<div class="dp-surge-list">${vsItems.map((it) => {
      const lead = it.lead_etf || {}, isHigh = it.level === 'high', pctStr = it.idx_pct != null ? pct(it.idx_pct, 2) : '';
      return `<div class="dp-surge-item dp-surge-item-full${isHigh ? ' is-high' : ''}" data-dp-surge-item="${esc(it.index_id || '')}">`
        + `<div class="dp-surge-row-top"><span class="dp-surge-main"><span class="dp-surge-badge${isHigh ? ' is-high' : ''}">${esc(it.badge || '放量')}</span><b data-dp-select-idx="${esc(it.index_id || '')}" style="cursor:pointer">${esc(it.short_name || it.index_id || '—')}</b><span class="dp-dim">整体 ${esc(fmtNum(it.idx_ratio, 2))}x · ${esc(fmtYi(it.idx_amt_yi, 1))}</span></span>`
        + `<span class="dp-surge-meta">${pctStr ? `<span class="${signCls(it.idx_pct)}">${esc(pctStr)}</span>` : ''}<span class="dp-dim">${esc(it.direction_tag || '')}</span></span></div>`
        + `<div class="dp-surge-row-sub"><span>${esc(Array.isArray(it.tags) ? it.tags.join(' · ') : '')}</span>${lead.code ? `<span class="dp-surge-etf" data-open-kline="${esc(lead.ts_code || lead.code || '')}">${esc(lead.code)} ${esc(lead.name || '')} (${esc(fmtYi(lead.amt_yi, 1))})</span>` : ''}</div></div>`;
    }).join('')}</div>` : `<div class="dp-dim" style="font-size:11px">${vs.mode === 'historical' ? '历史复盘/回放模式不叠加当日盘中放量' : '当前核心宽基暂无集中放量异动'}</div>`;

    const rightStack = `<div class="dp-side-stack">`
      + `<div class="dp-card"><div class="dp-card-hd"><span class="dp-card-title">新目标异动哨兵雷达</span><span class="dp-card-sub">${esc(sn.as_of || (meta && meta.as_of) || '—')}</span></div>`
      + `<div class="dp-sub-hd">核心指数集中放量监控（${esc(vsTitleSub)}）</div>${surgeFullHtml}<div class="dp-sub-hd">常态观察池（含中证A500）</div>${watchHtml}<div class="dp-sub-hd">非核心宽基异动告警</div>${anomHtml}</div>`
      + `<div class="dp-card"><div class="dp-card-hd"><span class="dp-card-title">持仓治理与换仓机制</span><span class="dp-card-sub">${esc((meta && meta.registry_version) || 'registry')}</span></div>`
      + `<div class="dp-gov-meta"><div class="dp-gov-kv"><span class="dp-dim">当前基准报告期</span><b>${esc((meta && meta.holdings_report_anchor) || '—')}</b></div><div class="dp-gov-kv"><span class="dp-dim">下次季报审计窗口</span><b>${esc((meta && meta.next_audit_window) || '—')}</b></div></div>`
      + `<div class="dp-sub-hd">明确不挂的无持仓指数清单</div>${exclHtml}${govListHtml}</div></div>`;
    return `<div class="dp-bottom" data-dp-bottom="1">${leftCard}${rightStack}</div>`;
  };

  const cacheChartRefs = (contexts) => {
    st.chartRefs = [];
    if (!st.root || !contexts.length) return;
    const wraps = Array.from(st.root.querySelectorAll('[data-dp-svg-wrap]'));
    contexts.forEach((ctx, i) => {
      const wrap = wraps[i], svg = wrap && wrap.querySelector('.dp-svg');
      if (!svg) return;
      const card = wrap.closest('[data-dp-mcard]');
      st.chartRefs.push({
        id: ctx.idxId, ctx, wrap, svg,
        cross: svg.querySelector('.dp-cross-x'), dotL: svg.querySelector('.dp-cross-dot-l'), dotR: svg.querySelector('.dp-cross-dot-r'),
        brushRect: svg.querySelector('.dp-brush-rect'), brushL: svg.querySelector('.dp-brush-l'), brushR: svg.querySelector('.dp-brush-r'),
        brushBadge: wrap.querySelector('[data-dp-brush-badge]'), readoutEl: card ? card.querySelector('[data-dp-mreadout]') : null, tipEl: wrap.querySelector('[data-dp-tip]'),
      });
    });
  };

  const renderIntradayToolbar = (meta) => {
    const set = st.intraSettings;
    const granBtns = ['1m', '5m'].map((g) => `<button type="button" class="dp-btn dp-intra-set-btn${set.granularity === g ? ' is-active' : ''}" data-dp-intra-gran="${g}" aria-pressed="${set.granularity === g ? 'true' : 'false'}">${g === '1m' ? '1分' : '5分'}</button>`).join('');
    const threshBtns = SURGE_THRESH_OPTIONS.map((th) => `<button type="button" class="dp-btn dp-intra-set-btn${Number(set.surgeThresh) === th ? ' is-active' : ''}" data-dp-intra-thresh="${String(th)}" aria-pressed="${Number(set.surgeThresh) === th ? 'true' : 'false'}">${th.toFixed(1)}x</button>`).join('');
    const toggleBtns = [['showPremium', '溢价差(bp)'], ['showBaseline', '5日基线'], ['showCumRatio', '累计量比'], ['showBanner', '异动横幅']].map(([k, lbl]) => (
      `<button type="button" class="dp-btn dp-btn-outline dp-intra-set-btn${set[k] ? ' is-active' : ''}" data-dp-intra-toggle="${k}" aria-pressed="${set[k] ? 'true' : 'false'}">${esc(lbl)}</button>`
    )).join('');
    const asof = (meta && meta.asof) || '—';
    const stateTag = (meta && meta.sim_replay) ? `<span class="dp-meta-tag">回放 ${esc(asof)}</span>` : ((meta && meta.is_live) ? `<span class="dp-meta-tag"><span class="dp-intra-live-dot"></span>实盘 ${esc(asof)}</span>` : `<span class="dp-meta-tag">定格 ${esc(asof)}</span>`);
    const baseTag = (meta && meta.baseline_source === '5d_same_min') ? '5日同分基线' : '20日U型基线';
    return `<div class="dp-toolbar" data-dp-intra-toolbar="1"><div class="dp-tb-group">${renderTrackToggle()}${renderViewToggle()}`
      + `<span class="dp-tb-lbl">粒度</span><div class="dp-seg">${granBtns}</div><span class="dp-tb-lbl">放量</span><div class="dp-seg">${threshBtns}</div><span class="dp-tb-lbl">叠图</span>${toggleBtns}</div>`
      + `<div class="dp-tb-group"><span class="dp-meta-note"><span class="dp-meta-tag">${esc((meta && meta.date) || '—')}</span>${stateTag}<span>${esc(baseTag)}</span></span>`
      + `<button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">刷新</button></div></div>`;
  };

  const renderIntradayMatrixSection = (order, indices, times, quadrants, meta, timeline) => {
    const contexts = [], set = st.intraSettings;
    const renderCard = (id) => {
      const idxObj = indices[id];
      if (!idxObj) return '';
      const built = buildIntradayChart({ idxId: id, idxObj, times, settings: set, compact: true });
      contexts.push(built.ctx);
      return `<div class="dp-mcard${id === st.activeId ? ' is-selected' : ''}" data-dp-mcard="${esc(id)}"${ctxAttrsForIndex(idxObj, id)}>`
        + `<div class="dp-mcard-hd" data-dp-select-idx="${esc(id)}" title="点击切换下方汇金核心ETF成交明细"><span class="dp-mcard-title"><span class="dp-mcard-name">${esc(idxObj.short_name || idxObj.name || id)}</span><span class="dp-grade dp-grade-a">${esc(String(idxObj.etf_count || 0))}只</span></span>`
        + `<button type="button" class="dp-mcard-drill" data-dp-drill="${esc(id)}" title="进入盘中单图精研">精研 ↗</button></div>`
        + `<div class="dp-mcard-readout" data-dp-select-idx="${esc(id)}" data-dp-mreadout="${esc(id)}">${formatIntradayReadout(idxObj, null, set)}</div>${built.svgHtml}</div>`;
    };
    return { html: renderMatrixGrid(order, indices, renderCard, renderIntradayMatrixOverview(quadrants, timeline, meta, set), ' data-dp-intra-matrix="1"'), contexts };
  };

  const renderIntradaySingleSection = (idxId, idxObj, times) => {
    const set = st.intraSettings, built = buildIntradayChart({ idxId, idxObj, times, settings: set, compact: false });
    const legItems = [
      '<span class="dp-leg-item"><span class="dp-leg-dot" style="background:var(--up)"></span>突击护盘/放量柱</span>',
      `<span class="dp-leg-item"><span class="dp-leg-line" style="background:var(--warn)"></span>${esc((idxObj && idxObj.short_name) || '指数')}分时涨跌(右轴)</span>`,
      ...(set.showPremium ? ['<span class="dp-leg-item"><span class="dp-leg-line" style="background:var(--accent)"></span>ETF−指数溢价差(bp,左轴)</span>'] : []),
      ...(set.showBaseline ? ['<span class="dp-leg-item"><span class="dp-leg-dashed"></span>5日同分均额基线</span>'] : []),
    ];
    return {
      html: `<div class="dp-card"><div class="dp-card-hd"${ctxAttrsForIndex(idxObj, idxId)}><span class="dp-card-title">${esc((idxObj && idxObj.name) || idxId)} · 盘中宽基 ETF 放量脉冲与溢价追踪</span><div class="dp-legend">${legItems.join('')}</div></div>${built.svgHtml}</div>`,
      contexts: [built.ctx],
    };
  };

  const renderIntradayMode = () => {
    if (!st.alive || !st.root) return;
    if (st.intraError) {
      st.chartRefs = [];
      st.root.innerHTML = renderIntradayToolbar(null) + `<div class="dp-empty"><div class="dp-empty-title">盘中追踪数据读取失败</div><div class="dp-empty-desc">${esc(st.intraError)}</div><div><button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">重新加载</button></div></div>`;
      return;
    }
    if (!st.intraData || st.intraData.available === false) {
      st.chartRefs = [];
      const msg = (st.intraData && st.intraData.reason) || '盘中宽基 ETF 分钟线暂不可用，可点击「历史穿透」查看 3 年官方份额走势。';
      st.root.innerHTML = renderIntradayToolbar(st.intraData && st.intraData.meta) + `<div class="dp-empty"><div class="dp-empty-title">盘中追踪数据暂不可用</div><div class="dp-empty-desc">${esc(msg)}</div><div><button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">重试</button> <button type="button" class="dp-btn dp-btn-outline" data-dp-track="history">切至历史穿透</button></div></div>`;
      return;
    }
    const indices = st.intraData.indices || {};
    const order = (Array.isArray(st.intraData.order) && st.intraData.order.length ? st.intraData.order : DEFAULT_ORDER).filter((id) => Boolean(indices[id]));
    if (!order.length) {
      st.chartRefs = [];
      st.root.innerHTML = renderIntradayToolbar(st.intraData.meta) + '<div class="dp-empty"><div class="dp-empty-title">盘中追踪数据为空</div></div>';
      return;
    }
    st.order = order;
    if (!indices[st.activeId]) st.activeId = indices['000300.SH'] ? '000300.SH' : order[0];
    const idxObj = indices[st.activeId], times = st.intraData.times || [];
    const timeline = buildIntradayTimeline(indices, order, times, st.intraSettings);
    const bannerHtml = renderIntradayAlertBanner(timeline, st.intraData.meta, st.intraSettings, st.dismissedBannerKey);
    const body = st.viewMode === 'matrix'
      ? renderIntradayMatrixSection(order, indices, times, st.intraData.quadrants, st.intraData.meta, timeline)
      : renderIntradaySingleSection(st.activeId, idxObj, times);
    st.root.innerHTML = renderTopStrip(order, indices, true) + renderIntradayToolbar(st.intraData.meta) + bannerHtml + body.html + renderIntradayEtfTable(idxObj, st.intraData.meta);
    cacheChartRefs(body.contexts);
  };

  const render = () => {
    if (!st.alive || !st.root) return;
    if (st.trackMode === 'live') return renderIntradayMode();
    if (st.error) return renderFallback('龙队穿透数据读取失败', st.error + '。请确认后端已构建并重试。');
    if (!st.data || st.data.available === false) return renderFallback('龙队穿透数据暂不可用', (st.data && (st.data.detail || st.data.note)) || '尚未生成龙队多指数穿透率数据产物，请先运行离线回填脚本。');
    const indices = st.data.indices || {};
    const order = (Array.isArray(st.data.order) && st.data.order.length ? st.data.order : DEFAULT_ORDER).filter((id) => Boolean(indices[id]));
    if (!order.length) return renderFallback('龙队穿透数据为空', '返回结果中缺少有效指数序列，请重新运行构建脚本。');
    st.order = order;
    if (!indices[st.activeId]) st.activeId = indices['000300.SH'] ? '000300.SH' : order[0];
    const idxObj = indices[st.activeId], caliber = getActiveCaliber(st.activeId, idxObj);
    const isMat = st.viewMode === 'matrix';
    const body = isMat ? renderMatrixSection(order, indices, st.data.sentinel) : renderSingleChartSection(st.activeId, idxObj, caliber);
    st.root.innerHTML = renderTopStrip(order, indices, false) + renderToolbar(st.data.meta, st.activeId, idxObj, caliber)
      + (isMat ? '' : renderKpis(idxObj, caliber, st.data.live)) + body.html
      + (isMat ? '' : renderStyleQuad(st.activeId, idxObj)) + renderBottom(idxObj, st.data.meta, st.data.sentinel);
    cacheChartRefs(body.contexts);
  };

  // 四大同步交互引擎
  const findChartRefByWrap = (wrap) => (wrap ? (st.chartRefs.find((r) => r.wrap === wrap) || null) : null);
  const clientXToPos = (ref, clientX) => {
    if (!ref || !ref.svg) return null;
    const rect = ref.svg.getBoundingClientRect();
    if (!rect || rect.width <= 0) return null;
    const { ctx } = ref;
    const frac = Math.max(0, Math.min(1, ((((clientX - rect.left) / rect.width) * ctx.W) - ctx.PAD_L) / Math.max(ctx.plotW, 1)));
    const plotPxW = (ctx.plotW / ctx.W) * rect.width;
    if (ctx.isIntraday) {
      const n = (ctx.slots && ctx.slots.length) || 0, li = n <= 1 ? 0 : Math.min(n - 1, Math.max(0, Math.floor(frac * n)));
      return { frac, li, gi: li, rect, plotPxW };
    }
    const n = ctx.dates.length, li = n <= 1 ? 0 : Math.round(frac * (n - 1));
    return { frac, li, gi: ctx.zoomStart + li, rect, plotPxW };
  };
  const setDot = (el, xStr, yVal, ok) => {
    if (!el) return;
    if (ok) { el.setAttribute('cx', xStr); el.setAttribute('cy', yVal.toFixed(1)); el.removeAttribute('hidden'); }
    else el.setAttribute('hidden', '');
  };
  const placeTip = (tipEl, x, W, html) => {
    if (!tipEl) return;
    if (!html) { tipEl.hidden = true; return; }
    tipEl.innerHTML = html;
    tipEl.hidden = false;
    const leftPct = (x / W) * 100;
    if (leftPct > 62) { tipEl.style.left = 'auto'; tipEl.style.right = (100 - leftPct + 2).toFixed(1) + '%'; }
    else { tipEl.style.right = 'auto'; tipEl.style.left = (leftPct + 2).toFixed(1) + '%'; }
  };

  const syncCrosshair = (gi) => {
    if (!st.chartRefs.length || gi == null) return;
    st.hoverGi = gi;
    if (st.trackMode === 'live') {
      st.chartRefs.forEach((ref) => {
        const { ctx } = ref;
        if (!ctx || !ctx.isIntraday || !ctx.slots || gi < 0 || gi >= ctx.slots.length) return;
        const x = ctx.xAt(gi), xStr = x.toFixed(1), bk = ctx.buckets ? ctx.buckets[gi] : null;
        if (ref.cross) { ref.cross.setAttribute('x1', xStr); ref.cross.setAttribute('x2', xStr); ref.cross.removeAttribute('hidden'); }
        setDot(ref.dotR, xStr, bk && bk.i !== null ? ctx.yIdx(bk.i) : 0, Boolean(bk && bk.i !== null && Number.isFinite(bk.i)));
        setDot(ref.dotL, xStr, bk && bk.p !== null ? ctx.yPrem(bk.p) : 0, Boolean(ctx.showPremium && bk && bk.p !== null && Number.isFinite(bk.p)));
        if (ref.readoutEl) ref.readoutEl.innerHTML = formatIntradayReadout(ctx.idxObj, bk, st.intraSettings);
        if (ref.tipEl) {
          if (!bk) placeTip(ref.tipEl, x, ctx.W, '');
          else {
            const rows = [tipRow('ETF成交', fmtYi(bk.a, 2)), tipRow('基线均额', fmtYi(bk.b, 2)), tipRow('时段量比', bk.ratio.toFixed(2) + 'x'), tipRow('指数涨跌', pct(bk.i, 2))];
            if (bk.p !== null) rows.push(tipRow('相对溢价', (bk.p > 0 ? '+' : '') + bk.p.toFixed(1) + 'bp'));
            const tag = bk.isSurge ? (bk.tag || '突击放量') : (st.intraSettings.granularity === '1m' ? '1分钟' : '5分钟');
            placeTip(ref.tipEl, x, ctx.W, `<div class="dp-tip-dt"><span class="dp-tip-date">${esc(bk.t)}</span><span class="dp-meta-tag">${esc(tag)}</span></div>${rows.join('')}`);
          }
        }
      });
      return;
    }
    const hoverDate = st.masterDates[gi] || '', li = gi - st.zoomStart;
    st.chartRefs.forEach((ref) => {
      const { ctx } = ref;
      if (li < 0 || li >= ctx.dates.length) return;
      const x = ctx.xAt(li), xStr = x.toFixed(1);
      if (ref.cross) { ref.cross.setAttribute('x1', xStr); ref.cross.setAttribute('x2', xStr); ref.cross.removeAttribute('hidden'); }
      const look = lookupPointAt(ctx.idxMap, hoverDate, ctx.isGradeC), pt = look.pt;
      const valL = pt ? pickSeriesVal(pt, ctx.caliber) : null, valR = (pt && !look.isCarryAnchor) ? num(pt.idx) : null;
      setDot(ref.dotL, xStr, valL !== null ? ctx.yLeft(valL) : 0, valL !== null);
      setDot(ref.dotR, xStr, valR !== null ? ctx.yRight(valR) : 0, valR !== null);
      if (ref.readoutEl) ref.readoutEl.innerHTML = formatMatrixReadout(ctx.idxObj, look, hoverDate, ctx.isGradeC, ctx.caliber);
      if (ref.tipEl) {
        if (!pt) placeTip(ref.tipEl, x, ctx.W, '');
        else {
          const srcTag = look.isCarryAnchor ? ('季报锚 ' + String(pt.d || '').slice(2)) : (pt.anchor ? '季报锚点' : (pt.src || '官档'));
          const rows = [tipRow('穿透率', fmtPctPlain(pt.p, 2))];
          if (num(pt.p_alt) !== null) rows.push(tipRow('辅助口径', fmtPctPlain(pt.p_alt, 2)));
          if (num(pt.p_sh) !== null) rows.push(tipRow('纯沪市官档', fmtPctPlain(pt.p_sh, 2)));
          rows.push(tipRow('ETF规模', fmtYi(pt.aum, 1)), tipRow('指数收盘', fmtNum(pt.idx, 2)));
          placeTip(ref.tipEl, x, ctx.W, `<div class="dp-tip-dt"><span class="dp-tip-date">${esc(hoverDate || pt.d || '—')}</span><span class="dp-meta-tag">${esc(srcTag)}</span></div>${rows.join('')}`);
        }
      }
    });
  };

  const clearCrosshair = () => {
    st.hoverGi = null;
    st.chartRefs.forEach((ref) => {
      if (ref.cross) ref.cross.setAttribute('hidden', '');
      if (ref.dotL) ref.dotL.setAttribute('hidden', '');
      if (ref.dotR) ref.dotR.setAttribute('hidden', '');
      if (ref.tipEl) ref.tipEl.hidden = true;
      if (ref.readoutEl) {
        ref.readoutEl.innerHTML = (ref.ctx && ref.ctx.isIntraday)
          ? formatIntradayReadout(ref.ctx.idxObj, null, st.intraSettings)
          : formatMatrixReadout(ref.ctx.idxObj, null, null, ref.ctx.isGradeC, ref.ctx.caliber);
      }
    });
  };

  const computeDragZoomOut = (b, lo, hi) => {
    const total = st.masterDates.length, curSpan = Math.max(1, st.zoomEnd - st.zoomStart + 1);
    const loLi = Math.max(0, lo - st.zoomStart), hiLi = Math.max(0, hi - st.zoomStart);
    const midFrac = curSpan <= 1 ? 0.5 : (((loLi + hiLi) / 2) / Math.max(curSpan - 1, 1));
    const dragFrac = Math.min(1, Math.abs(b.curX - b.startX) / Math.max(b.plotPxW || 1, 1));
    return zoomOutWindowByDrag(st.zoomStart, st.zoomEnd, total, midFrac, dragFrac, MIN_ZOOM_DAYS);
  };

  const syncBrushOverlay = (b) => {
    const isZoomOut = b.curX < b.startX, lo = Math.min(b.anchorGi, b.curGi), hi = Math.max(b.anchorGi, b.curGi);
    const loLi = Math.max(0, lo - st.zoomStart), hiLi = Math.max(0, hi - st.zoomStart);
    let badgeText = `🔍 放大：${st.masterDates[lo] || ''} → ${st.masterDates[hi] || ''} · ${hi - lo + 1}日`;
    if (isZoomOut) {
      const total = st.masterDates.length;
      if (st.zoomStart <= 0 && st.zoomEnd >= total - 1) badgeText = `已为全量视图（${total}日）`;
      else {
        const pv = computeDragZoomOut(b, lo, hi), pDays = pv.end - pv.start + 1;
        badgeText = pv.isFull ? `🔎 缩小恢复全量视图（${pDays}日）` : `🔎 缩小至：${st.masterDates[pv.start] || ''} ~ ${st.masterDates[pv.end] || ''}（${pDays}日）`;
      }
    }
    st.chartRefs.forEach((ref) => {
      const maxLi = Math.max(0, ref.ctx.dates.length - 1);
      const x1 = ref.ctx.xAt(Math.min(loLi, maxLi)), x2 = ref.ctx.xAt(Math.min(hiLi, maxLi));
      if (ref.brushRect) { ref.brushRect.setAttribute('x', x1.toFixed(1)); ref.brushRect.setAttribute('width', Math.max(1, x2 - x1).toFixed(1)); ref.brushRect.classList.toggle('is-zoom-out', isZoomOut); ref.brushRect.removeAttribute('hidden'); }
      if (ref.brushL) { ref.brushL.setAttribute('x1', x1.toFixed(1)); ref.brushL.setAttribute('x2', x1.toFixed(1)); ref.brushL.classList.toggle('is-zoom-out', isZoomOut); ref.brushL.removeAttribute('hidden'); }
      if (ref.brushR) { ref.brushR.setAttribute('x1', x2.toFixed(1)); ref.brushR.setAttribute('x2', x2.toFixed(1)); ref.brushR.classList.toggle('is-zoom-out', isZoomOut); ref.brushR.removeAttribute('hidden'); }
      if (ref.brushBadge) {
        ref.brushBadge.classList.toggle('is-zoom-out', isZoomOut);
        ref.brushBadge.hidden = ref.wrap !== b.wrap;
        if (ref.wrap === b.wrap) ref.brushBadge.textContent = badgeText;
      }
    });
  };

  const clearBrushOverlay = () => {
    st.chartRefs.forEach((ref) => {
      ref.wrap.classList.remove('is-brushing');
      [ref.brushRect, ref.brushL, ref.brushR].forEach((el) => { if (el) { el.classList.remove('is-zoom-out'); el.setAttribute('hidden', ''); } });
      if (ref.brushBadge) { ref.brushBadge.classList.remove('is-zoom-out'); ref.brushBadge.hidden = true; }
    });
  };

  const applyZoomWindow = (start, end, { toast = '' } = {}) => {
    if (!st.masterDates.length) return;
    const c = clampWindow(start, end, st.masterDates.length, 1);
    if (c.start === st.zoomStart && c.end === st.zoomEnd) return;
    st.zoomStart = c.start; st.zoomEnd = c.end;
    checkCustomZoomFlag(); render();
    if (toast) emitToast(toast);
  };
  const resetZoom = (silent = false) => {
    if (!st.masterDates.length) return;
    syncZoomToPreset(st.rangeId); render();
    if (!silent) emitToast('↺ 已恢复默认视角');
  };

  const selectIndexInPlace = (nextId, isLive) => {
    const curIndices = isLive ? (st.intraData && st.intraData.indices) : (st.data && st.data.indices);
    if (!nextId || nextId === st.activeId || !curIndices || !curIndices[nextId]) return;
    st.activeId = nextId;
    st.root.querySelectorAll('[data-dp-idx]').forEach((el) => el.setAttribute('aria-selected', el.getAttribute('data-dp-idx') === nextId ? 'true' : 'false'));
    st.root.querySelectorAll('[data-dp-mcard]').forEach((el) => el.classList.toggle('is-selected', el.getAttribute('data-dp-mcard') === nextId));
    const bottomEl = st.root.querySelector('[data-dp-bottom]');
    if (bottomEl) bottomEl.outerHTML = isLive ? renderIntradayEtfTable(curIndices[nextId], st.intraData.meta) : renderBottom(curIndices[nextId], st.data.meta, st.data.sentinel);
  };

  const loadHistory = async (force = false, opts = {}) => {
    if (!st.alive) return;
    const bypassLocal = Boolean(force || opts.bypassLocal), silent = Boolean(opts.silent);
    if (!bypassLocal && st.loaded && st.data) return render();
    if (!api || typeof api.get !== 'function') { st.error = '缺少 api 客户端'; return render(); }
    const seq = ++st.loadSeq;
    st.loading = true; st.error = '';
    if (!silent && !st.loaded && st.root && st.trackMode === 'history') st.root.innerHTML = '<div class="dp-card dp-dim">正在加载龙队多指数历史穿透率…</div>';
    try {
      const q = st.reviewDate ? ('?date=' + encodeURIComponent(String(st.reviewDate).replace(/-/g, ''))) : '';
      const res = await api.get('/api/p/intraday/penetration' + q);
      if (!st.alive || seq !== st.loadSeq) return;
      st.data = res; st.loaded = true;
      const indices = (res && res.indices) || {};
      const order = (Array.isArray(res && res.order) && res.order.length ? res.order : DEFAULT_ORDER).filter((id) => Boolean(indices[id]));
      const cal = buildMasterCalendar(indices, order);
      st.masterDates = cal.dates; st.indexMaps = cal.indexMaps;
      if (!st.zoomInited || st.zoomEnd >= st.masterDates.length) syncZoomToPreset(st.rangeId);
      else { const w = clampWindow(st.zoomStart, st.zoomEnd, st.masterDates.length, 1); st.zoomStart = w.start; st.zoomEnd = w.end; checkCustomZoomFlag(); }
      if (!st.pan && !st.brush && st.trackMode === 'history') render();
    } catch (e) {
      if (!st.alive || seq !== st.loadSeq) return;
      st.error = errText(e);
      if (st.trackMode === 'history') render();
    } finally { if (seq === st.loadSeq) st.loading = false; }
  };

  const loadIntraday = async (force = false, opts = {}) => {
    if (!st.alive) return;
    const bypassLocal = Boolean(force || opts.bypassLocal), silent = Boolean(opts.silent);
    if (!bypassLocal && st.intraLoaded && st.intraData) return render();
    if (!api || typeof api.get !== 'function') { st.intraError = '缺少 api 客户端'; return render(); }
    const seq = ++st.intraSeq;
    st.intraLoading = true; st.intraError = '';
    if (!silent && !st.intraLoaded && st.root && st.trackMode === 'live') st.root.innerHTML = '<div class="dp-card dp-dim">正在加载盘中宽基 ETF 放量脉冲与分时追踪…</div>';
    try {
      const params = [];
      if (st.reviewDate) params.push('date=' + encodeURIComponent(String(st.reviewDate).replace(/-/g, '')));
      if (force) params.push('force=1');
      const res = await api.get('/api/p/intraday/penetration-intraday' + (params.length ? ('?' + params.join('&')) : ''));
      if (!st.alive || seq !== st.intraSeq) return;
      st.intraData = res; st.intraLoaded = true;
      if (!st.pan && !st.brush && st.trackMode === 'live') render();
    } catch (e) {
      if (!st.alive || seq !== st.intraSeq) return;
      st.intraError = errText(e);
      if (st.trackMode === 'live') render();
    } finally { if (seq === st.intraSeq) st.intraLoading = false; }
  };

  const load = async (force = false) => (st.trackMode === 'live' ? loadIntraday(force) : loadHistory(force));

  const bindEvents = () => {
    if (!st.root) return;
    st.ac = typeof AbortController === 'function' ? new AbortController() : null;
    const sig = st.ac ? { signal: st.ac.signal } : undefined;
    const emitIntraSettings = () => {
      try { if (win && typeof CustomEvent === 'function') win.dispatchEvent(new CustomEvent('panel:dp-settings-change', { detail: st.intraSettings })); }
      catch (e) { /* ignore */ }
    };

    st.root.addEventListener('click', async (ev) => {
      const t = ev.target;
      if (!t || !t.closest) return;
      let btn;
      if ((btn = t.closest('[data-dp-track]'))) {
        const next = btn.getAttribute('data-dp-track') === 'live' ? 'live' : 'history';
        if (next !== st.trackMode) { st.trackMode = next; clearCrosshair(); await load(false); }
        return;
      }
      if ((btn = t.closest('[data-dp-intra-gran]'))) {
        const g = btn.getAttribute('data-dp-intra-gran') === '1m' ? '1m' : '5m';
        if (g !== st.intraSettings.granularity) { st.intraSettings = writeIntraSettings({ ...st.intraSettings, granularity: g }); emitIntraSettings(); render(); }
        return;
      }
      if ((btn = t.closest('[data-dp-intra-thresh]'))) {
        const th = Number(btn.getAttribute('data-dp-intra-thresh'));
        if (Number.isFinite(th) && th !== st.intraSettings.surgeThresh) { st.intraSettings = writeIntraSettings({ ...st.intraSettings, surgeThresh: th }); emitIntraSettings(); render(); }
        return;
      }
      if ((btn = t.closest('[data-dp-intra-toggle]'))) {
        const k = btn.getAttribute('data-dp-intra-toggle');
        if (k && Object.prototype.hasOwnProperty.call(st.intraSettings, k)) { st.intraSettings = writeIntraSettings({ ...st.intraSettings, [k]: !st.intraSettings[k] }); emitIntraSettings(); render(); }
        return;
      }
      if ((btn = t.closest('[data-dp-banner-jump]'))) {
        selectIndexInPlace(btn.getAttribute('data-dp-banner-idx'), true);
        const slotIdx = Number(btn.getAttribute('data-dp-banner-jump'));
        if (Number.isFinite(slotIdx)) syncCrosshair(slotIdx);
        return;
      }
      if ((btn = t.closest('[data-dp-banner-dismiss]'))) { st.dismissedBannerKey = btn.getAttribute('data-dp-banner-dismiss') || ''; return render(); }
      if ((btn = t.closest('[data-dp-drill]'))) {
        const id = btn.getAttribute('data-dp-drill');
        if (id) { st.activeId = id; st.viewMode = 'single'; writeViewMode('single'); render(); }
        return;
      }
      if ((btn = t.closest('[data-dp-select-idx]'))) { selectIndexInPlace(btn.getAttribute('data-dp-select-idx'), st.trackMode === 'live'); return; }
      if ((btn = t.closest('[data-dp-view]'))) {
        const nv = btn.getAttribute('data-dp-view') === 'single' ? 'single' : 'matrix';
        if (nv !== st.viewMode) { st.viewMode = nv; writeViewMode(nv); render(); }
        return;
      }
      if ((btn = t.closest('[data-dp-idx]'))) {
        const id = btn.getAttribute('data-dp-idx');
        if (id && id !== st.activeId) { st.activeId = id; render(); }
        return;
      }
      if ((btn = t.closest('[data-dp-range]'))) {
        const rg = btn.getAttribute('data-dp-range');
        if (rg) { st.rangeId = rg; syncZoomToPreset(rg); render(); }
        return;
      }
      if ((btn = t.closest('[data-dp-caliber]'))) {
        const cal = btn.getAttribute('data-dp-caliber');
        if (cal) { st.caliberByIdx[st.activeId] = cal; render(); }
        return;
      }
      if ((btn = t.closest('[data-dp-action]'))) {
        const act = btn.getAttribute('data-dp-action');
        if (act === 'toggle-sh') { st.showShOverlay = !st.showShOverlay; render(); }
        else if (act === 'reset-zoom') resetZoom(false);
        else if (act === 'refresh') { await load(true); emitToast('✓ 龙队穿透数据已刷新'); }
      }
    }, sig);

    const onHoverMove = (ev) => {
      if (st.pan || st.brush) return;
      const wrap = ev.target && ev.target.closest ? ev.target.closest('.dp-svg-wrap') : null;
      const ref = findChartRefByWrap(wrap), pos = clientXToPos(ref, ev.clientX);
      if (pos) syncCrosshair(pos.gi);
    };
    const onLeave = (ev) => {
      if (st.pan || st.brush) return;
      const rel = ev.relatedTarget;
      if (rel && st.root && st.root.contains(rel) && rel.closest && rel.closest('.dp-svg-wrap')) return;
      clearCrosshair();
    };
    st.root.addEventListener('pointermove', onHoverMove, sig);
    st.root.addEventListener('mousemove', onHoverMove, sig);
    st.root.addEventListener('pointerleave', onLeave, sig);
    st.root.addEventListener('mouseleave', onLeave, sig);

    st.root.addEventListener('dblclick', (ev) => {
      if (st.trackMode !== 'live' && ev.target && ev.target.closest && ev.target.closest('.dp-svg-wrap')) resetZoom(false);
    }, sig);
    st.root.addEventListener('contextmenu', (ev) => {
      if (st.trackMode === 'history' && ev.target && ev.target.closest && ev.target.closest('.dp-svg-wrap')) { ev.preventDefault(); ev.stopPropagation(); }
    }, sig);

    st.root.addEventListener('pointerdown', (ev) => {
      if (st.trackMode === 'live' || st.masterDates.length <= 1) return;
      const wrap = ev.target && ev.target.closest ? ev.target.closest('.dp-svg-wrap') : null;
      const ref = findChartRefByWrap(wrap), pos = clientXToPos(ref, ev.clientX);
      if (!pos) return;
      if (ev.button === 0) {
        st.pan = { id: ref.id, wrap, startX: ev.clientX, startZoomStart: st.zoomStart, startZoomEnd: st.zoomEnd, plotPxW: Math.max(pos.plotPxW, 1), moved: false };
        wrap.classList.add('is-panning'); clearCrosshair();
      } else if (ev.button === 2) {
        ev.preventDefault();
        st.brush = { id: ref.id, wrap, startX: ev.clientX, curX: ev.clientX, plotPxW: Math.max(pos.plotPxW, 1), anchorGi: pos.gi, curGi: pos.gi, movedPx: 0, active: true };
        wrap.classList.add('is-brushing'); clearCrosshair();
      }
    }, sig);

    const onWinMove = (ev) => {
      if (!st.alive) return;
      if (st.pan) {
        const dx = ev.clientX - st.pan.startX;
        if (Math.abs(dx) >= 3) st.pan.moved = true;
        const span = st.pan.startZoomEnd - st.pan.startZoomStart + 1;
        const next = panWindowBy(st.pan.startZoomStart, st.pan.startZoomEnd, st.masterDates.length, -Math.round((dx / st.pan.plotPxW) * Math.max(span - 1, 1)));
        if (next.start !== st.zoomStart || next.end !== st.zoomEnd) {
          st.zoomStart = next.start; st.zoomEnd = next.end; checkCustomZoomFlag(); render();
          const activeWrap = st.root && st.root.querySelector('[data-dp-chart-id="' + st.pan.id + '"]');
          if (activeWrap) { st.pan.wrap = activeWrap; activeWrap.classList.add('is-panning'); }
        }
        return;
      }
      if (st.brush && st.brush.active) {
        st.brush.curX = ev.clientX;
        st.brush.movedPx = Math.max(st.brush.movedPx, Math.abs(ev.clientX - st.brush.startX));
        const pos = clientXToPos(findChartRefByWrap(st.brush.wrap), ev.clientX);
        if (!pos) return;
        st.brush.curGi = pos.gi;
        if (st.brush.movedPx >= 3) syncBrushOverlay(st.brush);
      }
    };

    const onWinUp = () => {
      if (st.pan) { if (st.pan.wrap) st.pan.wrap.classList.remove('is-panning'); st.pan = null; }
      if (st.brush && st.brush.active) {
        const b = st.brush; st.brush = null; clearBrushOverlay();
        if (b.movedPx >= 6) {
          const lo = Math.min(b.anchorGi, b.curGi), hi = Math.max(b.anchorGi, b.curGi);
          if (b.curX < b.startX) {
            const out = computeDragZoomOut(b, lo, hi);
            if (out.start !== st.zoomStart || out.end !== st.zoomEnd) {
              const outDays = out.end - out.start + 1;
              applyZoomWindow(out.start, out.end, { toast: out.isFull ? `🔎 已缩小恢复全量视图（${outDays}日）` : `🔎 已缩小至 ${st.masterDates[out.start] || ''} ~ ${st.masterDates[out.end] || ''}（${outDays}日）` });
            }
          } else if (hi - lo + 1 >= 5) {
            applyZoomWindow(lo, hi, { toast: `🔍 已放大至 ${st.masterDates[lo] || ''} ~ ${st.masterDates[hi] || ''}（${hi - lo + 1}日）` });
          }
        }
      }
    };

    if (win) {
      win.addEventListener('pointermove', onWinMove, sig);
      win.addEventListener('pointerup', onWinUp, sig);
      win.addEventListener('pointercancel', onWinUp, sig);
      st.winHandlers = { onWinMove, onWinUp };
    }
  };

  bindEvents();
  st.offTheme = subscribeTheme((_detail, pal) => {
    if (!st.alive) return;
    st.palette = pal || readThemePalette(doc);
    if (st.loaded || st.intraLoaded) render();
  });

  return {
    load,
    setDate(dateStr) {
      const next = String(dateStr || '').trim();
      if (next === st.reviewDate) return Promise.resolve();
      st.reviewDate = next; st.loaded = false; st.intraLoaded = false; st.zoomInited = false;
      return load(true);
    },
    refresh() { return load(true); },
    async focusIntraday(idxId, slotIdx) {
      if (!st.alive) return;
      st.trackMode = 'live';
      if (idxId) st.activeId = idxId;
      await loadIntraday(false);
      if (!st.alive || st.trackMode !== 'live') return;
      if (idxId && st.intraData && st.intraData.indices && st.intraData.indices[idxId]) { st.activeId = idxId; render(); }
      if (Number.isFinite(Number(slotIdx))) syncCrosshair(Number(slotIdx));
    },
    syncSimClock(ev = {}) {
      if ((ev && ev.dateChanged) || (ev && ev.revealChanged)) {
        if (ev.dateChanged) st.zoomInited = false;
        if (st.trackMode === 'live') { st.loaded = false; return loadIntraday(false, { bypassLocal: true, silent: true }); }
        st.intraLoaded = false; return loadHistory(false, { bypassLocal: true, silent: true });
      }
      if (st.trackMode === 'live') return loadIntraday(false, { bypassLocal: true, silent: true });
      st.intraLoaded = false; return Promise.resolve();
    },
    destroy() {
      st.alive = false; st.chartRefs = []; st.pan = null; st.brush = null;
      if (st.offTheme) { try { st.offTheme(); } catch (e) { /* ignore */ } st.offTheme = null; }
      if (win && st.winHandlers) {
        try {
          win.removeEventListener('pointermove', st.winHandlers.onWinMove);
          win.removeEventListener('pointerup', st.winHandlers.onWinUp);
          win.removeEventListener('pointercancel', st.winHandlers.onWinUp);
        } catch (e) { /* ignore */ }
        st.winHandlers = null;
      }
      if (st.ac) { try { st.ac.abort(); } catch (e) { /* ignore */ } st.ac = null; }
      if (st.root && st.root.parentNode) st.root.parentNode.removeChild(st.root);
      st.root = null;
    },
  };
}
