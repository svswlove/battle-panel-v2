// 多指数龙队穿透率 · 共享交互式前端组件（单源共用：intraday & review；常驻矩阵 + 精研悬浮舱）
import { esc, num, fmtNum, pct, pp, code6, errText } from './format.js';
import { lsGet, lsSet } from './dom.js';
import { subscribeTheme, readThemePalette } from './theme.js';
import { injectDragonPenetrationCss } from './dragon_penetration.css.js';
import {
  MIN_ZOOM_DAYS, fmtPctPlain, fmtYi, fmtSignedYi, signCls, gradeBadge, isGradeCIndex,
  pickSeriesVal, buildMasterCalendar, clampWindow, computePresetWindow,
  zoomOutWindowByDrag, panWindowBy, lookupPointAt, buildAlignedChart, formatMatrixReadout,
  renderMatrixOverviewCard, renderLiveKpiCard, renderKpis,
} from './dragon_penetration_matrix.js';
import {
  SURGE_THRESH_OPTIONS, readIntraSettings, writeIntraSettings, buildIntradayTimeline,
  buildIntradayChart, formatIntradayReadout, renderIntradayAlertBanner,
  renderIntradayMatrixOverview, renderIntradayEtfTable,
} from './dragon_penetration_intraday.js';
import { CHIP_SVG, formatSrcTag, buildChipChart, renderChipKpis, applyChipPin, clearChipHover, syncChipBinHover } from './dragon_penetration_chip.js';
export { injectDragonPenetrationCss };

const FLOW_BARS_KEY = 'v2.dp.showFlowBars', PEN_MASK_KEY = 'v2.dp.showPenMask';
const DEFAULT_ORDER = ['all_a', '000300.SH', '000016.SH', '000905.SH', '000852.SH', '000688.SH', '399006.SZ'];
const RANGE_SPECS = [{ id: '3m', label: '近3月', days: 65 }, { id: '1y', label: '近1年', days: 250 }, { id: '3y', label: '全3年', days: 0 }];
const readShowFlowBars = () => lsGet(FLOW_BARS_KEY) !== '0', writeShowFlowBars = (on) => lsSet(FLOW_BARS_KEY, on ? '1' : '0');
const readShowPenMask = () => lsGet(PEN_MASK_KEY) !== '0', writeShowPenMask = (on) => lsSet(PEN_MASK_KEY, on ? '1' : '0');
const emitToast = (detail) => { try { if (typeof document !== 'undefined' && typeof CustomEvent === 'function') document.dispatchEvent(new CustomEvent('panel:toast', { detail })); } catch (_) {} };
const tipRow = (k, v) => `<div class="dp-tip-row"><span class="dp-tip-k">${k}</span><span class="dp-tip-v">${esc(v)}</span></div>`;
const segBtn = (attr, val, act, lbl, cls = '') => `<button type="button" class="dp-btn${cls ? ' ' + cls : ''}${act ? ' is-active' : ''}" ${attr}="${esc(String(val))}" aria-pressed="${act ? 'true' : 'false'}">${lbl}</button>`;

export function createDragonPenetration(host, opts = {}) {
  const doc = host?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const win = doc?.defaultView || (typeof window !== 'undefined' ? window : null);
  const api = opts.api, mode = opts.mode || 'intraday', modalHost = opts.modalHost || null;
  const st = {
    alive: true, loading: false, loaded: false, loadSeq: 0, mode,
    trackMode: opts.defaultTrack || (mode === 'intraday' ? 'live' : 'history'), drillOpen: false,
    showFlowBars: readShowFlowBars(), showPenMask: readShowPenMask(),
    reviewDate: opts.reviewDate || '', data: null, error: '', backfilling: false, backfillErr: '',
    intraData: null, extIntraData: null, intraLoaded: false, intraLoading: false, intraError: '', intraSeq: 0,
    intraSettings: readIntraSettings(), dismissedBannerKey: '',
    order: [], activeId: '000300.SH', rangeId: '1y',
    palette: {}, masterDates: [], indexMaps: Object.create(null),
    zoomStart: 0, zoomEnd: 0, isCustomZoom: false, zoomInited: false,
    chartRefs: [], hoverGi: null, pinnedBin: null, pan: null, brush: null, offTheme: null, ac: null, winHandlers: null, root: null, modalRoot: null,
  };
  if (doc) { injectDragonPenetrationCss(doc); st.palette = readThemePalette(doc); }
  const root = doc ? doc.createElement('div') : null;
  if (root) { root.className = 'dp-root notranslate'; root.setAttribute('translate', 'no'); root.setAttribute('data-dp-mode', mode); if (host) { host.textContent = ''; host.appendChild(root); } }
  if (modalHost && doc) { const mr = doc.createElement('div'); mr.className = 'dp-root dp-modal-portal notranslate'; mr.setAttribute('translate', 'no'); modalHost.textContent = ''; modalHost.appendChild(mr); st.modalRoot = mr; }
  st.root = root;
  const qAll = (sel) => [...(st.root ? st.root.querySelectorAll(sel) : []), ...(st.modalRoot ? st.modalRoot.querySelectorAll(sel) : [])];
  const qOne = (sel) => st.root?.querySelector(sel) || st.modalRoot?.querySelector(sel) || null;

  const syncZoomToPreset = (rangeId) => { const w = computePresetWindow(st.masterDates.length, rangeId, RANGE_SPECS); st.zoomStart = w.start; st.zoomEnd = w.end; st.isCustomZoom = false; st.zoomInited = true; };
  const checkCustomZoomFlag = () => { const p = computePresetWindow(st.masterDates.length, st.rangeId, RANGE_SPECS); st.isCustomZoom = !(st.zoomStart === p.start && st.zoomEnd === p.end); };
  const orderedIds = (order, indices) => (order.includes('all_a') && indices?.all_a ? [...order.filter((id) => id !== 'all_a'), 'all_a'] : order);
  const resolveOrder = (raw) => {
    const indices = raw?.indices || {};
    const order = (Array.isArray(raw?.order) && raw.order.length ? raw.order : DEFAULT_ORDER).filter((id) => Boolean(indices[id]));
    if (order.length) { st.order = order; if (!indices[st.activeId]) st.activeId = indices['000300.SH'] ? '000300.SH' : order[0]; }
    return { indices, order };
  };
  const renderFallback = (title, desc) => {
    if (!st.root) return;
    st.chartRefs = [];
    const dis = st.backfilling ? ' disabled' : '', errHtml = st.backfillErr ? `<div class="dp-empty-err" data-dp-backfill-err="1" role="alert">${esc(st.backfillErr)}</div>` : '';
    st.root.innerHTML = `<div class="dp-empty"><div class="dp-empty-title">${esc(title)}</div><div class="dp-empty-desc">${esc(desc)}</div><div class="dp-empty-acts"><button type="button" class="dp-btn dp-btn-primary" data-dp-action="backfill"${dis}>${st.backfilling ? '回填中...' : '一键回填'}</button><button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh"${dis}>重新加载</button></div>${errHtml}<div class="dp-empty-hint"><span>备用命令（后台执行失败时可在终端手动运行）：</span><code class="dp-cmd">python tools/dragon_penetration_build.py --backfill</code></div></div>`;
  };
  const runBackfill = async () => {
    if (!st.alive || st.backfilling) return;
    if (!api || typeof api.post !== 'function') { st.backfillErr = '缺少 api.post 客户端，请使用备用命令手动回填。'; render(); return; }
    st.backfilling = true; st.backfillErr = ''; render();
    let ok = false;
    try {
      const res = await api.post('/api/ops/tasks/dragon_penetration/run', {});
      if (!st.alive) return;
      if (res?.ok) ok = true; else st.backfillErr = res?.detail || res?.message || '回填未成功完成，请稍后重试或查看任务日志。';
    } catch (e) { if (!st.alive) return; st.backfillErr = e?.payload?.detail || e?.payload?.message || (e?.status === 409 ? '回填任务已在运行中，请勿重复触发。' : errText(e)); }
    if (!st.alive) return;
    st.backfilling = false;
    if (ok) { emitToast('✓ 龙队穿透率回填完成，正在刷新'); await loadHistory(true); } else render();
  };
  const ctxAttrsForIndex = (idxObj, fallbackId) => { const code = idxObj?.index_code || (fallbackId === 'all_a' ? '880008.SH' : fallbackId) || ''; return code ? ` data-ctx="stock" data-code="${esc(code)}" data-name="${esc(idxObj?.short_name || idxObj?.name || code)}"` : ''; };
  const renderTrackToggle = () => `<div class="dp-seg dp-seg-mode" role="group" aria-label="追踪与历史模式切换">${segBtn('data-dp-track', 'live', st.trackMode === 'live', '⚡ 盘中追踪')}${segBtn('data-dp-track', 'history', st.trackMode !== 'live', '📈 历史穿透')}</div>`;
  const renderTopStrip = (order, indices, isLive = false) => `<div class="dp-idx-strip" role="tablist" aria-label="${isLive ? '盘中龙队追踪指数切换' : '龙队穿透指数切换'}">${order.map((id) => {
    const it = indices[id]; if (!it) return '';
    const badge = isLive ? `<span class="dp-grade dp-grade-a">${esc(String(it.etf_count || 0))}只ETF</span>` : gradeBadge(it.precision_grade);
    const val = isLive ? fmtYi(it.summary?.amt_yi, 1) : fmtPctPlain(it.latest?.pen_pct, 2), chgRaw = isLive ? it.summary?.idx_pct : it.latest?.chg_1d_pp;
    return `<button type="button" class="dp-idx-pill" role="tab" data-dp-idx="${esc(id)}"${ctxAttrsForIndex(it, id)} aria-selected="${id === st.activeId ? 'true' : 'false'}"><div class="dp-idx-hd"><span class="dp-idx-name">${esc(it.short_name || it.name || id)}</span>${badge}</div><div class="dp-idx-val"><span class="dp-idx-pen">${esc(val)}</span><span class="dp-idx-chg ${signCls(chgRaw)}">${esc(isLive ? pct(chgRaw, 2) : pp(chgRaw, 2))}</span></div></button>`;
  }).join('')}</div>`;
  const renderZoomPill = () => ((st.isCustomZoom && st.masterDates.length) ? `<span class="dp-zoom-pill" data-dp-zoom-pill="1"><span>🔍 已放大：${esc(st.masterDates[st.zoomStart] || '—')} ~ ${esc(st.masterDates[st.zoomEnd] || '—')}（${esc(String(st.zoomEnd - st.zoomStart + 1))}日）</span><button type="button" class="dp-zoom-reset" data-dp-action="reset-zoom">↺ 恢复</button></span>` : '');
  const renderToolbar = (meta, idxObj) => {
    const rangeBtns = RANGE_SPECS.map((r) => segBtn('data-dp-range', r.id, !st.isCustomZoom && st.rangeId === r.id, esc(r.label))).join('');
    return `<div class="dp-toolbar"><div class="dp-tb-group">${renderTrackToggle()}<span class="dp-tb-lbl">区间</span><div class="dp-seg">${rangeBtns}</div>${segBtn('data-dp-action', 'toggle-flow', st.showFlowBars, '📊 净申赎柱', 'dp-btn-outline')}${renderZoomPill()}</div>`
      + `<div class="dp-tb-group"><span class="dp-hover-date" data-dp-hover-date="1" hidden></span><span class="dp-meta-note"><span class="dp-meta-tag">截至 ${esc(meta?.as_of || idxObj?.latest?.date || '—')}</span>${meta?.sim_replay ? '<span class="dp-meta-tag">复盘回放</span>' : ''}<span>${esc(meta?.share_release_note || '盘后22:00放数')}</span></span>`
      + `${st.isCustomZoom ? '' : '<button type="button" class="dp-btn dp-btn-outline dp-btn-xs" data-dp-action="reset-zoom" title="重置到当前预设区间">↺ 重置视角</button>'}<button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">刷新</button></div></div>`;
  };
  const renderMatrixCard = (id, idxObj, badgeHtml, readoutHtml, chartHtml, hdTitle, drillTitle) =>
    `<div class="dp-mcard${id === st.activeId ? ' is-selected' : ''}" data-dp-mcard="${esc(id)}"${ctxAttrsForIndex(idxObj, id)}><div class="dp-mcard-hd" data-dp-select-idx="${esc(id)}" title="${hdTitle}"><span class="dp-mcard-title"><span class="dp-mcard-name">${esc(idxObj.short_name || idxObj.name || id)}</span>${badgeHtml}</span><span class="dp-mcard-acts"><span class="dp-mcard-hdate" data-dp-mdate="${esc(id)}" hidden></span><button type="button" class="dp-mcard-drill" data-dp-drill="${esc(id)}" title="${drillTitle}">精研 ↗</button></span></div><div class="dp-mcard-readout" data-dp-select-idx="${esc(id)}" data-dp-mreadout="${esc(id)}">${readoutHtml}</div>${chartHtml}</div>`;
  const renderMatrixGrid = (order, indices, renderCard, overviewHtml, extraAttr = '') => `<div class="dp-matrix-grid" data-dp-matrix="1"${extraAttr}>${orderedIds(order, indices).map(renderCard).join('')}${overviewHtml}</div>`;

  const renderMatrixSection = (order, indices, sentinel) => {
    const contexts = [];
    const html = renderMatrixGrid(order, indices, (id) => {
      const idxObj = indices[id]; if (!idxObj) return '';
      const built = buildAlignedChart({ idxId: id, idxObj, idxMap: st.indexMaps[id], masterDates: st.masterDates, zoomStart: st.zoomStart, zoomEnd: st.zoomEnd, caliber: 'main', showShOverlay: false, showFlowBars: st.showFlowBars, compact: true });
      contexts.push(built.ctx);
      return renderMatrixCard(id, idxObj, gradeBadge(idxObj.precision_grade), formatMatrixReadout(idxObj, null, null, isGradeCIndex(id, idxObj), 'main'),
        `<div class="dp-svg-wrap" data-dp-svg-wrap="1" data-dp-chart-id="${esc(id)}">${built.svgHtml}<div class="dp-brush-badge" data-dp-brush-badge="1" hidden></div></div>`,
        '点击联动下方跟踪ETF明细（双击标题弹出精研悬浮舱）', '弹出单图精研悬浮舱（支持 ←/→ 秒切指数）');
    }, renderMatrixOverviewCard(indices.all_a, sentinel));
    return { html, contexts };
  };

  const resolveLiveSpot = (idxId, idxObj) => {
    const intra = (st.trackMode === 'live' && st.intraData?.available) ? st.intraData : (st.extIntraData?.available ? st.extIntraData : (st.intraData?.available ? st.intraData : null));
    const iObj = intra?.indices?.[idxId], sm = iObj?.summary, idxPct = num(sm?.idx_pct);
    if (!intra || idxPct === null) return null;
    const intraD = String(intra.meta?.date || ''), revD = st.reviewDate ? String(st.reviewDate).replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3') : '';
    if (revD && intraD && intraD !== revD) return null;
    const ser = Array.isArray(idxObj?.series) ? idxObj.series : [], lastPt = ser[ser.length - 1], lastD = String(lastPt?.d || idxObj?.latest?.date || '');
    if (intraD && lastD && intraD < lastD) return null;
    const lastClose = num(lastPt?.idx ?? idxObj?.latest?.index_close);
    let price = null;
    if (intraD && lastD && intraD === lastD) {
      const prevClose = ((intra.meta?.sim_replay || intra.meta?.is_live) && ser.length >= 2) ? num(ser[ser.length - 2]?.idx) : null;
      price = prevClose && prevClose > 0 ? prevClose * (1 + idxPct / 100) : lastClose;
    } else if (lastClose && lastClose > 0) price = lastClose * (1 + idxPct / 100);
    if (!price || price <= 0) return null;
    const asof = String(intra.meta?.asof || ''), tag = intra.meta?.sim_replay ? `回放现价 ${asof}`.trim() : (intra.meta?.is_live ? `盘中现价 ${asof}`.trim() : `当日现价 ${asof}`.trim());
    return { price, tag, asof, idxPct, amtYi: num(sm?.amt_yi), cumRatio: num(sm?.cum_ratio), premBp: num(sm?.prem_bp), leadEtf: Array.isArray(iObj?.etfs) ? iObj.etfs[0] : null };
  };

  const renderSingleChartSection = (idxId, idxObj, live) => {
    const spot = resolveLiveSpot(idxId, idxObj);
    const effLive = live?.available ? live : (spot?.leadEtf ? { available: true, asof: spot.asof, etfs: [{ code: spot.leadEtf.code, name: spot.leadEtf.name, pct: spot.leadEtf.pct, amount_yi: spot.leadEtf.amt_yi }] } : live);
    const legItems = [`<span class="dp-leg-item"><span class="dp-leg-line" style="background:var(--cyan-300)"></span>${esc(idxObj?.short_name || '指数')}收盘</span>`, '<span class="dp-leg-item"><span class="dp-leg-cost"></span>滚动成本线</span>', '<span class="dp-leg-item"><span class="dp-leg-dot-soft"></span>加仓点</span>', ...(spot ? ['<span class="dp-leg-item"><span class="dp-leg-live"></span>⚡盘中现价水位</span>'] : []), ...(st.showPenMask ? ['<span class="dp-leg-item"><span class="dp-leg-pen"></span>龙队穿透率(%)</span>'] : []), ...(st.showFlowBars ? ['<span class="dp-leg-item"><span class="dp-leg-dot" style="background:var(--up)"></span>/<span class="dp-leg-dot" style="background:var(--down)"></span>红申绿赎柱</span>'] : [])];
    if (!st.masterDates.length) {
      const waitTxt = st.loading ? '正在加载 3 年成本筹码与穿透率序列…' : '暂无时间序列数据';
      return { kpisHtml: renderKpis(idxObj, 'main', effLive), html: `<div class="dp-card dp-modal-chart"><div class="dp-card-hd"><span class="dp-card-title">${esc(idxObj?.name || idxId)} · 成本筹码与穿透率</span><div class="dp-legend">${legItems.join('')}</div></div><div class="dp-svg-wrap" data-dp-svg-wrap="1" data-dp-chart-id="${esc(idxId)}"><div class="dp-dim" style="padding:18px 0">${esc(waitTxt)}</div></div></div>`, contexts: [] };
    }
    const built = buildChipChart({ idxId, idxObj, idxMap: st.indexMaps[idxId], masterDates: st.masterDates, zoomStart: st.zoomStart, zoomEnd: st.zoomEnd, showFlowBars: st.showFlowBars, showPenMask: st.showPenMask, liveSpot: spot });
    return { kpisHtml: renderChipKpis(idxObj, renderLiveKpiCard(idxObj, effLive), built.ctx.model, built.ctx.dates, gradeBadge(idxObj?.precision_grade)), html: `<div class="dp-card dp-modal-chart" data-dp-single-lens="chip"><div class="dp-card-hd"${ctxAttrsForIndex(idxObj, idxId)}><span class="dp-card-title">${esc(idxObj?.name || idxId)} · 成本筹码 × 龙队穿透率共振<button type="button" class="dp-pin-pill" data-dp-pin-pill="1" data-dp-action="unpin-bin" title="点击取消钉住 (或按 Esc)" hidden></button></span><div class="dp-legend">${legItems.join('')}</div></div><div class="dp-svg-wrap" data-dp-svg-wrap="1" data-dp-modal-svg="1" data-dp-chart-id="${esc(idxId)}">${built.svgHtml}<div class="dp-brush-badge" data-dp-brush-badge="1" hidden></div><div class="dp-tooltip" data-dp-tip="1" hidden></div></div></div>`, contexts: [built.ctx] };
  };
  const renderDrillModal = (fallbackOrder, fallbackIndices) => {
    if (!st.drillOpen) return { html: '', contexts: [] };
    const histIndices = st.data?.indices, indices = (histIndices && Object.keys(histIndices).length) ? histIndices : (fallbackIndices || {});
    const baseOrder = (Array.isArray(st.data?.order) && st.data.order.length ? st.data.order : (fallbackOrder?.length ? fallbackOrder : DEFAULT_ORDER)).filter((id) => Boolean(indices[id]));
    const navOrder = orderedIds(baseOrder, indices), idxId = indices[st.activeId] ? st.activeId : (navOrder[0] || st.activeId), idxObj = indices[idxId];
    if (!idxObj) return { html: '', contexts: [] };
    const navBar = `<div class="dp-modal-tabs" role="tablist" aria-label="精研悬浮舱指数切换"><button type="button" class="dp-modal-nav-btn" data-dp-modal-step="-1" title="上一个指数 (←)">‹</button><div class="dp-seg">${navOrder.map((id) => segBtn('data-dp-modal-idx', id, id === idxId, esc(indices[id]?.short_name || id), 'dp-btn-xs')).join('')}</div><button type="button" class="dp-modal-nav-btn" data-dp-modal-step="1" title="下一个指数 (→)">›</button></div>`;
    const rangeBtns = RANGE_SPECS.map((r) => segBtn('data-dp-range', r.id, !st.isCustomZoom && st.rangeId === r.id, esc(r.label.replace(/^[近全]/, '')), 'dp-btn-xs')).join('');
    const actsHtml = `<div class="dp-seg">${rangeBtns}</div>${segBtn('data-dp-action', 'toggle-flow', st.showFlowBars, '📊 量柱', 'dp-btn-outline dp-btn-xs')}${segBtn('data-dp-action', 'toggle-pen-mask', st.showPenMask, '🌊 穿透率蒙版', 'dp-btn-outline dp-btn-xs')}<span class="dp-hover-date" data-dp-modal-hover-date="1" hidden></span>${renderZoomPill()}<button type="button" class="dp-modal-close" data-dp-modal-close="1" aria-label="关闭精研悬浮舱" title="关闭 (Esc)">×</button>`;
    const single = renderSingleChartSection(idxId, idxObj, st.data?.live);
    return { html: `<div class="dp-modal-backdrop" data-dp-modal-backdrop="1"><div class="dp-modal" data-dp-modal="1" role="dialog" aria-modal="true" aria-label="${esc(idxObj.name || idxId)}单图精研"><div class="dp-modal-top">${navBar}<div class="dp-modal-acts">${actsHtml}</div></div>${single.kpisHtml}${single.html}</div></div>`, contexts: single.contexts };
  };

  const renderBottom = (idxObj, meta, sentinel) => {
    const etfs = Array.isArray(idxObj?.top_etfs) ? idxObj.top_etfs : [], idxTitle = idxObj?.short_name || idxObj?.name || '';
    const etfRows = etfs.length ? etfs.map((e) => {
      const code = e.code || '', name = e.name || code;
      return `<tr data-ctx="stock" data-code="${esc(code)}" data-name="${esc(name)}"><td><span class="dp-klink" data-open-kline="${esc(code)}" data-open-name="${esc(name)}">${esc(name)}</span><span class="dp-code dp-klink" data-open-kline="${esc(code)}" data-open-name="${esc(name)}">${esc(code6(code))}</span></td><td><span class="dp-ex">${esc(e.ex || '—')}</span></td><td class="n">${esc(fmtNum(e.aum_yi, 2))}</td><td class="n">${esc(fmtNum(e.shares_yi, 2))}</td><td class="n ${signCls(e.chg_1d_yi)}">${esc(fmtSignedYi(e.chg_1d_yi, 2))}</td><td class="n">${esc(fmtNum(e.close, 3))}</td><td class="dp-note-cell">${esc(e.huijin_note || '—')}</td></tr>`;
    }).join('') : '<tr><td colspan="7" class="dp-dim">暂无核心跟踪 ETF 明细</td></tr>';
    const leftCard = `<div class="dp-card" data-dp-etf-card="1"><div class="dp-card-hd"><span class="dp-card-title">${idxTitle ? `${esc(idxTitle)} · ` : ''}核心跟踪 ETF 明细（点击直达 K 线）</span><span class="dp-card-sub">共 ${esc(String(etfs.length))} 只</span></div><div class="dp-tbl-wrap"><table class="dp-tbl"><thead><tr><th>标的 / 代码</th><th>所</th><th class="n">规模(亿)</th><th class="n">份额(亿份)</th><th class="n">日变(亿)</th><th class="n">收盘</th><th>汇金持仓备注</th></tr></thead><tbody>${etfRows}</tbody></table></div></div>`;
    const sn = sentinel || {}, watchList = Array.isArray(sn.watch_indices) ? sn.watch_indices : [], anomalies = Array.isArray(sn.anomalies) ? sn.anomalies : [], excluded = Array.isArray(sn.excluded_indices) ? sn.excluded_indices : [], govNotes = Array.isArray(sn.governance_notes) ? sn.governance_notes : [];
    const watchHtml = watchList.length ? `<div class="dp-watch-list">${watchList.map((w) => { const chgRaw = w.chg_5d_yi ?? w.chg_1d_yi, chg = chgRaw != null ? fmtSignedYi(chgRaw, 1) : ''; return `<div class="dp-watch-item"><div><b>${esc(w.name || w.id || '观察指数')}</b>${w.note ? ` <span class="dp-dim">${esc(w.note)}</span>` : ''}</div><div style="font-family:var(--font-num)"><b>${esc(w.pen_pct != null ? fmtPctPlain(w.pen_pct, 2) : '—')}</b> · ${esc(w.aum_yi != null ? fmtYi(w.aum_yi, 1) : '—')}${chg ? ` <span class="${signCls(chgRaw)}">${esc(chg)}</span>` : ''}</div></div>`; }).join('')}</div>` : '<div class="dp-dim" style="font-size:11px">暂无观察指数数据</div>';
    const anomHtml = anomalies.length ? `<div class="dp-anom-list">${anomalies.map((a) => `<div class="dp-anom-item">${esc(typeof a === 'string' ? a : `${a.name || a.index || a.code || '异动'}：${a.reason || a.detail || a.note || '放量/净申购异动'}`)}</div>`).join('')}</div>` : '<div class="dp-dim" style="font-size:11px">当前无非核心宽基放量 / 净申购异动</div>';
    const exclHtml = excluded.length ? `<div class="dp-excl-list">${excluded.map((ex) => `<div class="dp-excl-item"><b>${esc(typeof ex === 'string' ? ex : (ex.name || ex.id || '—'))}</b><span class="dp-dim">${esc(typeof ex === 'string' ? '无官方持仓' : (ex.reason || ex.note || '无持仓'))}</span></div>`).join('')}</div>` : '<div class="dp-dim" style="font-size:11px">暂无排除清单</div>';
    const govListHtml = govNotes.length ? `<ul class="dp-gov-note">${govNotes.map((g) => `<li>${esc(String(g))}</li>`).join('')}</ul>` : '';
    const vs = sn.volume_surges && typeof sn.volume_surges === 'object' ? sn.volume_surges : {}, vsItems = Array.isArray(vs.items) ? vs.items : [];
    const vsTitleSub = vs.mode === 'live' ? `盘中实时 ${vs.asof || ''}${vs.progress_pct != null ? ` · 进度 ${vs.progress_pct}%` : ''}` : (vs.mode === 'postclose' ? `收盘定格 ${vs.asof || ''}` : (vs.mode === 'historical' ? '历史回放不叠加当日放量' : '待交易时段'));
    const surgeFullHtml = vsItems.length ? `<div class="dp-surge-list">${vsItems.map((it) => { const lead = it.lead_etf || {}, isHigh = it.level === 'high', pctStr = it.idx_pct != null ? pct(it.idx_pct, 2) : ''; return `<div class="dp-surge-item dp-surge-item-full${isHigh ? ' is-high' : ''}" data-dp-surge-item="${esc(it.index_id || '')}"><div class="dp-surge-row-top"><span class="dp-surge-main"><span class="dp-surge-badge${isHigh ? ' is-high' : ''}">${esc(it.badge || '放量')}</span><b data-dp-select-idx="${esc(it.index_id || '')}" style="cursor:pointer">${esc(it.short_name || it.index_id || '—')}</b><span class="dp-dim">整体 ${esc(fmtNum(it.idx_ratio, 2))}x · ${esc(fmtYi(it.idx_amt_yi, 1))}</span></span><span class="dp-surge-meta">${pctStr ? `<span class="${signCls(it.idx_pct)}">${esc(pctStr)}</span>` : ''}<span class="dp-dim">${esc(it.direction_tag || '')}</span></span></div><div class="dp-surge-row-sub"><span>${esc(Array.isArray(it.tags) ? it.tags.join(' · ') : '')}</span>${lead.code ? `<span class="dp-surge-etf" data-open-kline="${esc(lead.ts_code || lead.code || '')}">${esc(lead.code)} ${esc(lead.name || '')} (${esc(fmtYi(lead.amt_yi, 1))})</span>` : ''}</div></div>`; }).join('')}</div>` : `<div class="dp-dim" style="font-size:11px">${vs.mode === 'historical' ? '历史复盘/回放模式不叠加当日盘中放量' : '当前核心宽基暂无集中放量异动'}</div>`;
    return `<div class="dp-bottom" data-dp-bottom="1">${leftCard}<div class="dp-side-stack">`
      + `<div class="dp-card"><div class="dp-card-hd"><span class="dp-card-title">新目标异动哨兵雷达</span><span class="dp-card-sub">${esc(sn.as_of || meta?.as_of || '—')}</span></div><div class="dp-sub-hd">核心指数集中放量监控（${esc(vsTitleSub)}）</div>${surgeFullHtml}<div class="dp-sub-hd">常态观察池（含中证A500）</div>${watchHtml}<div class="dp-sub-hd">非核心宽基异动告警</div>${anomHtml}</div>`
      + `<div class="dp-card"><div class="dp-card-hd"><span class="dp-card-title">持仓治理与换仓机制</span><span class="dp-card-sub">${esc(meta?.registry_version || 'registry')}</span></div><div class="dp-gov-meta"><div class="dp-gov-kv"><span class="dp-dim">当前基准报告期</span><b>${esc(meta?.holdings_report_anchor || '—')}</b></div><div class="dp-gov-kv"><span class="dp-dim">下次季报审计窗口</span><b>${esc(meta?.next_audit_window || '—')}</b></div></div><div class="dp-sub-hd">明确不挂的无持仓指数清单</div>${exclHtml}${govListHtml}</div></div></div>`;
  };

  const cacheChartRefs = (contexts) => {
    st.chartRefs = [];
    if (!st.root || !contexts.length) return;
    const wraps = qAll('[data-dp-svg-wrap]');
    contexts.forEach((ctx, i) => {
      const wrap = wraps[i], svg = wrap?.querySelector('.dp-svg'); if (!svg) return;
      const card = wrap.closest('[data-dp-mcard]'), inModal = Boolean(wrap.closest('[data-dp-modal]'));
      st.chartRefs.push({ id: ctx.idxId, inModal, ctx, wrap, svg, cross: svg.querySelector('.dp-cross-x'), dotL: svg.querySelector('.dp-cross-dot-l'), dotR: svg.querySelector('.dp-cross-dot-r'), brushRect: svg.querySelector('.dp-brush-rect'), brushL: svg.querySelector('.dp-brush-l'), brushR: svg.querySelector('.dp-brush-r'), brushBadge: wrap.querySelector('[data-dp-brush-badge]'), readoutEl: card ? card.querySelector('[data-dp-mreadout]') : null, dateEl: card ? card.querySelector('[data-dp-mdate]') : null, tipEl: wrap.querySelector('[data-dp-tip]'), pinPill: inModal ? qOne('[data-dp-pin-pill]') : null, bandHl: svg.querySelector('.dp-band-hl'), chipRows: [...svg.querySelectorAll('[data-dp-bin]')], chipDots: [...svg.querySelectorAll('.dp-chip-dot')], flowBars: [...svg.querySelectorAll('.dp-flow-bar')] });
    });
  };

  const renderIntradayToolbar = (meta) => {
    const set = st.intraSettings, asof = meta?.asof || '—';
    const granBtns = ['1m', '5m'].map((g) => segBtn('data-dp-intra-gran', g, set.granularity === g, g === '1m' ? '1分' : '5分', 'dp-intra-set-btn')).join('');
    const threshBtns = SURGE_THRESH_OPTIONS.map((th) => segBtn('data-dp-intra-thresh', th, Number(set.surgeThresh) === th, `${th.toFixed(1)}x`, 'dp-intra-set-btn')).join('');
    const toggleBtns = [['showPremium', '溢价差(bp)'], ['showBaseline', '5日基线'], ['showCumRatio', '累计量比'], ['showBanner', '异动横幅']].map(([k, lbl]) => segBtn('data-dp-intra-toggle', k, set[k], esc(lbl), 'dp-btn-outline dp-intra-set-btn')).join('');
    const stateTag = meta?.sim_replay ? `<span class="dp-meta-tag">回放 ${esc(asof)}</span>` : (meta?.is_live ? `<span class="dp-meta-tag"><span class="dp-intra-live-dot"></span>实盘 ${esc(asof)}</span>` : `<span class="dp-meta-tag">定格 ${esc(asof)}</span>`);
    return `<div class="dp-toolbar" data-dp-intra-toolbar="1"><div class="dp-tb-group">${renderTrackToggle()}<span class="dp-tb-lbl">粒度</span><div class="dp-seg">${granBtns}</div><span class="dp-tb-lbl">放量</span><div class="dp-seg">${threshBtns}</div><span class="dp-tb-lbl">叠图</span>${toggleBtns}</div>`
      + `<div class="dp-tb-group"><span class="dp-meta-note"><span class="dp-meta-tag">${esc(meta?.date || '—')}</span>${stateTag}<span>${esc(meta?.baseline_source === '5d_same_min' ? '5日同分基线' : '20日U型基线')}</span></span><button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">刷新</button></div></div>`;
  };

  const renderIntradayMatrixSection = (order, indices, times, quadrants, meta, timeline) => {
    const contexts = [], set = st.intraSettings;
    const html = renderMatrixGrid(order, indices, (id) => {
      const idxObj = indices[id]; if (!idxObj) return '';
      const built = buildIntradayChart({ idxId: id, idxObj, times, settings: set, compact: true });
      contexts.push(built.ctx);
      return renderMatrixCard(id, idxObj, `<span class="dp-grade dp-grade-a">${esc(String(idxObj.etf_count || 0))}只</span>`, formatIntradayReadout(idxObj, null, set), built.svgHtml, '点击切换下方汇金核心ETF成交明细（双击标题弹出3年筹码精研舱）', '弹出3年成本筹码精研舱（叠加盘中现价水位线）');
    }, renderIntradayMatrixOverview(quadrants, timeline, meta, set), ' data-dp-intra-matrix="1"');
    return { html, contexts };
  };

  const paintModalPortal = (modal) => { if (st.modalRoot) st.modalRoot.innerHTML = modal.html; };
  const syncChipPinAfter = () => {
    const chipRef = st.chartRefs.find((r) => r.ctx?.isChip);
    if (chipRef && st.pinnedBin !== null) { if (chipRef.ctx.model?.bins?.[st.pinnedBin]) applyChipPin(chipRef, st.pinnedBin); else st.pinnedBin = null; }
  };

  const renderIntradayMode = () => {
    if (!st.alive || !st.root) return;
    if (st.intraError) { st.chartRefs = []; paintModalPortal({ html: '' }); st.root.innerHTML = `${renderIntradayToolbar(null)}<div class="dp-empty"><div class="dp-empty-title">盘中追踪数据读取失败</div><div class="dp-empty-desc">${esc(st.intraError)}</div><div><button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">重新加载</button></div></div>`; return; }
    if (!st.intraData || st.intraData.available === false) {
      const modal = renderDrillModal(DEFAULT_ORDER, st.data?.indices || {});
      st.root.innerHTML = `${renderIntradayToolbar(st.intraData?.meta)}<div class="dp-empty"><div class="dp-empty-title">盘中追踪数据暂不可用</div><div class="dp-empty-desc">${esc(st.intraData?.reason || '盘中宽基 ETF 分钟线暂不可用，可点击「历史穿透」查看 3 年官方份额走势。')}</div><div><button type="button" class="dp-btn dp-btn-outline" data-dp-action="refresh">重试</button> <button type="button" class="dp-btn dp-btn-outline" data-dp-track="history">切至历史穿透</button></div></div>${st.modalRoot ? '' : modal.html}`;
      paintModalPortal(modal); cacheChartRefs(modal.contexts); return;
    }
    const { indices, order } = resolveOrder(st.intraData);
    if (!order.length) { st.chartRefs = []; paintModalPortal({ html: '' }); st.root.innerHTML = `${renderIntradayToolbar(st.intraData.meta)}<div class="dp-empty"><div class="dp-empty-title">盘中追踪数据为空</div></div>`; return; }
    const idxObj = indices[st.activeId], times = st.intraData.times || [], timeline = buildIntradayTimeline(indices, order, times, st.intraSettings);
    const mat = renderIntradayMatrixSection(order, indices, times, st.intraData.quadrants, st.intraData.meta, timeline);
    const modal = renderDrillModal(order, indices);
    st.root.innerHTML = renderTopStrip(order, indices, true) + renderIntradayToolbar(st.intraData.meta) + renderIntradayAlertBanner(timeline, st.intraData.meta, st.intraSettings, st.dismissedBannerKey) + mat.html + renderIntradayEtfTable(idxObj, st.intraData.meta) + (st.modalRoot ? '' : modal.html);
    paintModalPortal(modal); cacheChartRefs([...mat.contexts, ...modal.contexts]);
  };

  const render = () => {
    if (!st.alive || !st.root) return;
    if (st.trackMode === 'live') { renderIntradayMode(); syncChipPinAfter(); return; }
    if (st.error) { paintModalPortal({ html: '' }); return renderFallback('龙队穿透数据读取失败', `${st.error}。请确认后端已构建并重试。`); }
    if (!st.data || st.data.available === false) { paintModalPortal({ html: '' }); return renderFallback('龙队穿透数据暂不可用', st.data?.detail || st.data?.note || '尚未生成龙队多指数穿透率数据产物，请先运行离线回填脚本。'); }
    const { indices, order } = resolveOrder(st.data);
    if (!order.length) { paintModalPortal({ html: '' }); return renderFallback('龙队穿透数据为空', '返回结果中缺少有效指数序列，请重新运行构建脚本。'); }
    const idxObj = indices[st.activeId], mat = renderMatrixSection(order, indices, st.data.sentinel), modal = renderDrillModal(order, indices);
    st.root.innerHTML = renderTopStrip(order, indices, false) + renderToolbar(st.data.meta, idxObj) + mat.html + renderBottom(idxObj, st.data.meta, st.data.sentinel) + (st.modalRoot ? '' : modal.html);
    paintModalPortal(modal); cacheChartRefs([...mat.contexts, ...modal.contexts]); syncChipPinAfter();
  };

  const findChartRefByWrap = (wrap) => (wrap ? (st.chartRefs.find((r) => r.wrap === wrap) || null) : null);
  const clientXToPos = (ref, clientX) => {
    const rect = ref?.svg?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return null;
    const { ctx } = ref, svgX = ((clientX - rect.left) / rect.width) * ctx.W;
    const frac = Math.max(0, Math.min(1, (svgX - ctx.PAD_L) / Math.max(ctx.plotW, 1))), plotPxW = (ctx.plotW / ctx.W) * rect.width;
    if (ctx.isIntraday) { const n = ctx.slots?.length || 0, li = n <= 1 ? 0 : Math.min(n - 1, Math.max(0, Math.floor(frac * n))); return { frac, li, gi: li, svgX, rect, plotPxW }; }
    const n = ctx.dates.length, li = n <= 1 ? 0 : Math.round(frac * (n - 1));
    return { frac, li, gi: ctx.zoomStart + li, svgX, rect, plotPxW };
  };
  const setDot = (el, xStr, yVal, ok) => { if (!el) return; if (ok) { el.setAttribute('cx', xStr); el.setAttribute('cy', yVal.toFixed(1)); el.removeAttribute('hidden'); } else el.setAttribute('hidden', ''); };
  const placeTip = (tipEl, x, W, html) => {
    if (!tipEl) return;
    if (!html) { tipEl.hidden = true; return; }
    tipEl.innerHTML = html; tipEl.hidden = false;
    const leftPct = (x / W) * 100;
    if (leftPct > 62) { tipEl.style.left = 'auto'; tipEl.style.right = `${(100 - leftPct + 2).toFixed(1)}%`; } else { tipEl.style.right = 'auto'; tipEl.style.left = `${(leftPct + 2).toFixed(1)}%`; }
  };
  const setHoverDates = (txt) => { qAll('[data-dp-hover-date],[data-dp-modal-hover-date]').forEach((el) => { el.textContent = txt || ''; el.hidden = !txt; }); };

  const syncCrosshair = (gi, isIntraHover = st.trackMode === 'live') => {
    if (!st.chartRefs.length || gi == null) return;
    st.hoverGi = gi;
    if (isIntraHover) {
      st.chartRefs.forEach((ref) => {
        const { ctx } = ref;
        if (!ctx?.isIntraday || !ctx.slots || gi < 0 || gi >= ctx.slots.length) return;
        const x = ctx.xAt(gi), xStr = x.toFixed(1), bk = ctx.buckets ? ctx.buckets[gi] : null;
        if (ref.cross) { ref.cross.setAttribute('x1', xStr); ref.cross.setAttribute('x2', xStr); ref.cross.removeAttribute('hidden'); }
        setDot(ref.dotR, xStr, bk?.i != null ? ctx.yIdx(bk.i) : 0, Boolean(bk && bk.i !== null && Number.isFinite(bk.i)));
        setDot(ref.dotL, xStr, bk?.p != null ? ctx.yPrem(bk.p) : 0, Boolean(ctx.showPremium && bk && bk.p !== null && Number.isFinite(bk.p)));
        if (ref.readoutEl) ref.readoutEl.innerHTML = formatIntradayReadout(ctx.idxObj, bk, st.intraSettings);
        if (ref.dateEl) { ref.dateEl.textContent = bk?.t || ''; ref.dateEl.hidden = !bk?.t; }
        if (ref.tipEl) {
          if (!bk) placeTip(ref.tipEl, x, ctx.W, '');
          else {
            const rows = [tipRow('ETF成交', fmtYi(bk.a, 2)), tipRow('基线均额', fmtYi(bk.b, 2)), tipRow('时段量比', `${bk.ratio.toFixed(2)}x`), tipRow('指数涨跌', pct(bk.i, 2))];
            if (bk.p !== null) rows.push(tipRow('相对溢价', `${bk.p > 0 ? '+' : ''}${bk.p.toFixed(1)}bp`));
            placeTip(ref.tipEl, x, ctx.W, `<div class="dp-tip-dt"><span class="dp-tip-date">${esc(bk.t)}</span><span class="dp-meta-tag">${esc(bk.isSurge ? (bk.tag || '脉冲放量') : (st.intraSettings.granularity === '1m' ? '1分钟' : '5分钟'))}</span></div>${rows.join('')}`);
          }
        }
      });
      return;
    }
    const hoverDate = st.masterDates[gi] || '', li = gi - st.zoomStart;
    setHoverDates(hoverDate);
    st.chartRefs.forEach((ref) => {
      const { ctx } = ref;
      if (ctx?.isIntraday || !ctx?.dates || li < 0 || li >= ctx.dates.length) return;
      const x = ctx.xAt(li), xStr = x.toFixed(1), look = lookupPointAt(ctx.idxMap, hoverDate, ctx.isGradeC), pt = look.pt;
      const flowVal = Array.isArray(ctx.flows) ? ctx.flows[li] : null;
      if (ref.cross) { ref.cross.setAttribute('x1', xStr); ref.cross.setAttribute('x2', xStr); ref.cross.removeAttribute('hidden'); }
      if (ctx.isChip) {
        clearChipHover(ref, st.pinnedBin);
        const px = (pt && !look.isCarryAnchor) ? num(pt.idx) : null, cost = ctx.model?.costs?.[li] ?? null;
        setDot(ref.dotL, xStr, px !== null ? ctx.yPrice(px) : 0, px !== null);
        setDot(ref.dotR, xStr, cost !== null ? ctx.yPrice(cost) : 0, cost !== null);
        const bi = ctx.model?.findBin ? ctx.model.findBin(px) : -1;
        if (bi >= 0) ref.chipRows?.forEach((el) => el.classList.toggle('is-hover', Number(el.getAttribute('data-dp-bin')) === bi));
        if (ref.tipEl) {
          if (!pt) placeTip(ref.tipEl, x, ctx.W, '');
          else {
            const srcTag = formatSrcTag(pt, look.isCarryAnchor);
            const rows = [tipRow('指数收盘', fmtNum(pt.idx, 2)), tipRow('滚动成本', fmtNum(cost, 2)), tipRow('当日净申赎', fmtSignedYi(flowVal, 2)), tipRow('龙队穿透率', fmtPctPlain(pickSeriesVal(pt, ctx.caliber), 2))];
            placeTip(ref.tipEl, x, ctx.W, `<div class="dp-tip-dt"><span class="dp-tip-date">${esc(hoverDate || pt.d || '—')}</span><span class="dp-meta-tag">${esc(srcTag)}</span></div>${rows.join('')}`);
          }
        }
        return;
      }
      const valL = pt ? pickSeriesVal(pt, ctx.caliber) : null, valR = (pt && !look.isCarryAnchor) ? num(pt.idx) : null;
      setDot(ref.dotL, xStr, valL !== null ? ctx.yLeft(valL) : 0, valL !== null);
      setDot(ref.dotR, xStr, valR !== null ? ctx.yRight(valR) : 0, valR !== null);
      if (ref.readoutEl) ref.readoutEl.innerHTML = formatMatrixReadout(ctx.idxObj, look, hoverDate, ctx.isGradeC, ctx.caliber, flowVal);
      if (ref.dateEl) { ref.dateEl.textContent = hoverDate ? hoverDate.slice(5) : ''; ref.dateEl.hidden = !hoverDate; }
      if (ref.tipEl) {
        if (!pt) placeTip(ref.tipEl, x, ctx.W, '');
        else {
          const srcTag = formatSrcTag(pt, look.isCarryAnchor);
          const rows = [tipRow('穿透率', fmtPctPlain(pt.p, 2))];
          if (num(pt.p_alt) !== null) rows.push(tipRow('辅助口径', fmtPctPlain(pt.p_alt, 2)));
          if (num(pt.p_sh) !== null) rows.push(tipRow('纯沪市官档', fmtPctPlain(pt.p_sh, 2)));
          rows.push(tipRow('当日净申赎', fmtSignedYi(flowVal, 2)), tipRow('ETF规模', fmtYi(pt.aum, 1)), tipRow('指数收盘', fmtNum(pt.idx, 2)));
          placeTip(ref.tipEl, x, ctx.W, `<div class="dp-tip-dt"><span class="dp-tip-date">${esc(hoverDate || pt.d || '—')}</span><span class="dp-meta-tag">${esc(srcTag)}</span></div>${rows.join('')}`);
        }
      }
    });
  };

  const clearCrosshair = () => {
    st.hoverGi = null;
    setHoverDates('');
    st.chartRefs.forEach((ref) => {
      [ref.cross, ref.dotL, ref.dotR].forEach((el) => el?.setAttribute('hidden', ''));
      clearChipHover(ref, ref.ctx?.isChip ? st.pinnedBin : null);
      if (ref.tipEl) ref.tipEl.hidden = true;
      if (ref.dateEl) { ref.dateEl.textContent = ''; ref.dateEl.hidden = true; }
      if (ref.readoutEl) ref.readoutEl.innerHTML = ref.ctx?.isIntraday ? formatIntradayReadout(ref.ctx.idxObj, null, st.intraSettings) : formatMatrixReadout(ref.ctx.idxObj, null, null, ref.ctx.isGradeC, ref.ctx.caliber);
    });
  };
  const computeDragZoomOut = (b, lo, hi) => {
    const total = st.masterDates.length, curSpan = Math.max(1, st.zoomEnd - st.zoomStart + 1);
    const midFrac = curSpan <= 1 ? 0.5 : (((Math.max(0, lo - st.zoomStart) + Math.max(0, hi - st.zoomStart)) / 2) / Math.max(curSpan - 1, 1));
    return zoomOutWindowByDrag(st.zoomStart, st.zoomEnd, total, midFrac, Math.min(1, Math.abs(b.curX - b.startX) / Math.max(b.plotPxW || 1, 1)), MIN_ZOOM_DAYS);
  };
  const syncBrushOverlay = (b) => {
    const isZoomOut = b.curX < b.startX, lo = Math.min(b.anchorGi, b.curGi), hi = Math.max(b.anchorGi, b.curGi), total = st.masterDates.length;
    const loLi = Math.max(0, lo - st.zoomStart), hiLi = Math.max(0, hi - st.zoomStart);
    let badgeText = `🔍 放大：${st.masterDates[lo] || ''} → ${st.masterDates[hi] || ''} · ${hi - lo + 1}日`;
    if (isZoomOut) {
      if (st.zoomStart <= 0 && st.zoomEnd >= total - 1) badgeText = `已为全量视图（${total}日）`;
      else { const pv = computeDragZoomOut(b, lo, hi), pDays = pv.end - pv.start + 1; badgeText = pv.isFull ? `🔎 缩小恢复全量视图（${pDays}日）` : `🔎 缩小至：${st.masterDates[pv.start] || ''} ~ ${st.masterDates[pv.end] || ''}（${pDays}日）`; }
    }
    st.chartRefs.forEach((ref) => {
      if (ref.inModal !== b.inModal) return;
      const maxLi = Math.max(0, ref.ctx.dates.length - 1), x1 = ref.ctx.xAt(Math.min(loLi, maxLi)), x2 = ref.ctx.xAt(Math.min(hiLi, maxLi));
      if (ref.brushRect) { ref.brushRect.setAttribute('x', x1.toFixed(1)); ref.brushRect.setAttribute('width', Math.max(1, x2 - x1).toFixed(1)); ref.brushRect.classList.toggle('is-zoom-out', isZoomOut); ref.brushRect.removeAttribute('hidden'); }
      [[ref.brushL, x1], [ref.brushR, x2]].forEach(([el, x]) => { if (el) { el.setAttribute('x1', x.toFixed(1)); el.setAttribute('x2', x.toFixed(1)); el.classList.toggle('is-zoom-out', isZoomOut); el.removeAttribute('hidden'); } });
      if (ref.brushBadge) { ref.brushBadge.classList.toggle('is-zoom-out', isZoomOut); ref.brushBadge.hidden = ref.wrap !== b.wrap; if (ref.wrap === b.wrap) ref.brushBadge.textContent = badgeText; }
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
    st.zoomStart = c.start; st.zoomEnd = c.end; st.pinnedBin = null; checkCustomZoomFlag(); render();
    if (toast) emitToast(toast);
  };
  const resetZoom = (silent = false) => { if (!st.masterDates.length) return; st.pinnedBin = null; syncZoomToPreset(st.rangeId); render(); if (!silent) emitToast('↺ 已恢复默认视角'); };
  const selectIndexInPlace = (nextId, isLive) => {
    const curIndices = isLive ? st.intraData?.indices : st.data?.indices;
    if (!nextId || nextId === st.activeId || !curIndices?.[nextId]) return;
    st.activeId = nextId;
    if (st.drillOpen) { render(); return; }
    st.root.querySelectorAll('[data-dp-idx]').forEach((el) => el.setAttribute('aria-selected', el.getAttribute('data-dp-idx') === nextId ? 'true' : 'false'));
    st.root.querySelectorAll('[data-dp-mcard]').forEach((el) => el.classList.toggle('is-selected', el.getAttribute('data-dp-mcard') === nextId));
    const bottomEl = st.root.querySelector('[data-dp-bottom]');
    if (bottomEl) bottomEl.outerHTML = isLive ? renderIntradayEtfTable(curIndices[nextId], st.intraData.meta) : renderBottom(curIndices[nextId], st.data.meta, st.data.sentinel);
  };
  const stepModalIndex = (delta) => {
    const raw = st.data?.indices ? st.data : st.intraData, ord = Array.isArray(raw?.order) && raw.order.length ? raw.order : (st.order.length ? st.order : DEFAULT_ORDER);
    const nav = orderedIds(ord.filter((id) => Boolean(raw?.indices?.[id])), raw?.indices);
    if (nav.length <= 1) return;
    const pos = Math.max(0, nav.indexOf(st.activeId));
    st.activeId = nav[(pos + delta + nav.length) % nav.length]; st.pinnedBin = null; clearCrosshair(); render();
  };

  const loadChannel = async (isLive, force = false, loadOpts = {}) => {
    if (!st.alive) return;
    const [loadedKey, dataKey, loadingKey, errKey, seqKey, modeName] = isLive ? ['intraLoaded', 'intraData', 'intraLoading', 'intraError', 'intraSeq', 'live'] : ['loaded', 'data', 'loading', 'error', 'loadSeq', 'history'];
    if (!force && !loadOpts.bypassLocal && st[loadedKey] && st[dataKey]) return render();
    if (!api || typeof api.get !== 'function') { st[errKey] = '缺少 api 客户端'; return render(); }
    const seq = ++st[seqKey];
    st[loadingKey] = true; st[errKey] = '';
    if (!loadOpts.silent && !st[loadedKey] && st.root && st.trackMode === modeName) st.root.innerHTML = `<div class="dp-card dp-dim">${isLive ? '正在加载盘中宽基 ETF 放量脉冲与分时追踪…' : '正在加载龙队多指数历史穿透率…'}</div>`;
    try {
      const params = [...(st.reviewDate ? [`date=${encodeURIComponent(String(st.reviewDate).replace(/-/g, ''))}`] : []), ...(isLive && force ? ['force=1'] : [])];
      const res = await api.get(`${isLive ? '/api/p/intraday/penetration-intraday' : '/api/p/intraday/penetration'}${params.length ? '?' + params.join('&') : ''}`);
      if (!st.alive || seq !== st[seqKey]) return;
      st[dataKey] = res; st[loadedKey] = true;
      if (!isLive) {
        const indices = res?.indices || {}, order = (Array.isArray(res?.order) && res.order.length ? res.order : DEFAULT_ORDER).filter((id) => Boolean(indices[id]));
        const cal = buildMasterCalendar(indices, order);
        st.masterDates = cal.dates; st.indexMaps = cal.indexMaps;
        if (!st.zoomInited || st.zoomEnd >= st.masterDates.length) syncZoomToPreset(st.rangeId);
        else { const w = clampWindow(st.zoomStart, st.zoomEnd, st.masterDates.length, 1); st.zoomStart = w.start; st.zoomEnd = w.end; checkCustomZoomFlag(); }
      }
      if (!st.pan && !st.brush && (st.trackMode === modeName || (!isLive && st.drillOpen))) render();
      return true;
    } catch (e) { if (!st.alive || seq !== st[seqKey]) return false; const msg = errText(e); if (st[loadedKey] && st[dataKey]) { if (!loadOpts.silent) emitToast(`⚠ 刷新失败，已保留上次数据（${msg}）`); return false; } st[errKey] = msg; if (st.trackMode === modeName || (!isLive && st.drillOpen)) render(); return false; }
    finally { if (seq === st[seqKey]) st[loadingKey] = false; }
  };
  const loadHistory = (force = false, o = {}) => loadChannel(false, force, o);
  const loadIntraday = (force = false, o = {}) => loadChannel(true, force, o);
  const load = (force = false, o = {}) => (st.trackMode === 'live' ? loadIntraday(force, o) : loadHistory(force, o));
  const openChipDrill = (id, extIntra = null) => {
    if (!st.alive || !id) return Promise.resolve(false);
    st.extIntraData = extIntra || null; st.activeId = id; st.drillOpen = true; st.pinnedBin = null; clearCrosshair(); render();
    return (!st.loaded && !st.loading) ? loadHistory(false, { silent: true }) : Promise.resolve(true);
  };
  const closeDrill = () => { if (st.drillOpen) { st.drillOpen = false; st.pinnedBin = null; clearCrosshair(); render(); } };

  const bindEvents = () => {
    if (!st.root) return;
    st.ac = typeof AbortController === 'function' ? new AbortController() : null;
    const sig = st.ac ? { signal: st.ac.signal } : undefined;
    const updateIntra = (patch) => { st.intraSettings = writeIntraSettings({ ...st.intraSettings, ...patch }); try { if (win && typeof CustomEvent === 'function') win.dispatchEvent(new CustomEvent('panel:dp-settings-change', { detail: st.intraSettings })); } catch (_) {} render(); };
    const onClick = async (ev) => {
      const t = ev.target; if (!t?.closest) return;
      if (t.getAttribute?.('data-dp-modal-backdrop') === '1' || t.closest('[data-dp-modal-close]')) { if (st.drillOpen) { st.drillOpen = false; st.pinnedBin = null; clearCrosshair(); render(); } return; }
      let btn;
      if ((btn = t.closest('[data-dp-bin]'))) {
        const ref = findChartRefByWrap(btn.closest('.dp-svg-wrap'));
        if (ref?.ctx?.isChip) { const bi = Number(btn.getAttribute('data-dp-bin')); st.pinnedBin = st.pinnedBin === bi ? null : bi; applyChipPin(ref, st.pinnedBin); syncChipBinHover(ref, bi, placeTip, tipRow, st.pinnedBin); }
        return;
      }
      if ((btn = t.closest('[data-dp-modal-step]'))) { stepModalIndex(Number(btn.getAttribute('data-dp-modal-step')) < 0 ? -1 : 1); return; }
      if ((btn = t.closest('[data-dp-modal-idx]'))) { const id = btn.getAttribute('data-dp-modal-idx'); if (id && id !== st.activeId) { st.activeId = id; st.pinnedBin = null; clearCrosshair(); render(); } return; }
      if ((btn = t.closest('[data-dp-track]'))) { const next = btn.getAttribute('data-dp-track') === 'live' ? 'live' : 'history'; if (next !== st.trackMode) { st.trackMode = next; st.pinnedBin = null; clearCrosshair(); await load(false); } return; }
      if ((btn = t.closest('[data-dp-intra-gran]'))) { const g = btn.getAttribute('data-dp-intra-gran') === '1m' ? '1m' : '5m'; if (g !== st.intraSettings.granularity) updateIntra({ granularity: g }); return; }
      if ((btn = t.closest('[data-dp-intra-thresh]'))) { const th = Number(btn.getAttribute('data-dp-intra-thresh')); if (Number.isFinite(th) && th !== st.intraSettings.surgeThresh) updateIntra({ surgeThresh: th }); return; }
      if ((btn = t.closest('[data-dp-intra-toggle]'))) { const k = btn.getAttribute('data-dp-intra-toggle'); if (k && Object.prototype.hasOwnProperty.call(st.intraSettings, k)) updateIntra({ [k]: !st.intraSettings[k] }); return; }
      if ((btn = t.closest('[data-dp-banner-jump]'))) { selectIndexInPlace(btn.getAttribute('data-dp-banner-idx'), true); const s = Number(btn.getAttribute('data-dp-banner-jump')); if (Number.isFinite(s)) syncCrosshair(s, true); return; }
      if ((btn = t.closest('[data-dp-banner-dismiss]'))) { st.dismissedBannerKey = btn.getAttribute('data-dp-banner-dismiss') || ''; return render(); }
      if ((btn = t.closest('[data-dp-drill]'))) { const id = btn.getAttribute('data-dp-drill'); if (id) await openChipDrill(id); return; }
      if ((btn = t.closest('[data-dp-select-idx]'))) return selectIndexInPlace(btn.getAttribute('data-dp-select-idx'), st.trackMode === 'live');
      if ((btn = t.closest('[data-dp-idx]'))) { const id = btn.getAttribute('data-dp-idx'); if (id) await openChipDrill(id); return; }
      if ((btn = t.closest('[data-dp-range]'))) { const rg = btn.getAttribute('data-dp-range'); if (rg) { st.rangeId = rg; st.pinnedBin = null; syncZoomToPreset(rg); render(); } return; }
      if ((btn = t.closest('[data-dp-action]'))) {
        const act = btn.getAttribute('data-dp-action');
        if (act === 'unpin-bin') { st.pinnedBin = null; const ref = st.chartRefs.find((r) => r.ctx?.isChip); if (ref) applyChipPin(ref, null); }
        else if (act === 'toggle-flow') { st.showFlowBars = !st.showFlowBars; writeShowFlowBars(st.showFlowBars); render(); }
        else if (act === 'toggle-pen-mask') { st.showPenMask = !st.showPenMask; writeShowPenMask(st.showPenMask); render(); }
        else if (act === 'reset-zoom') resetZoom(false);
        else if (act === 'backfill') await runBackfill();
        else if (act === 'refresh') { st.backfillErr = ''; if (await load(true)) emitToast('✓ 龙队穿透数据已刷新'); }
      }
    };
    const onHoverMove = (ev) => {
      if (st.pan || st.brush) return;
      const ref = findChartRefByWrap(ev.target?.closest?.('.dp-svg-wrap'));
      if (!ref) { if (st.hoverGi !== null || qOne('.dp-tooltip:not([hidden]), .dp-chip-row.is-hover')) clearCrosshair(); return; }
      const binEl = ref.ctx?.isChip ? ev.target?.closest?.('[data-dp-bin]') : null;
      if (binEl) { setHoverDates(''); syncChipBinHover(ref, Number(binEl.getAttribute('data-dp-bin')), placeTip, tipRow, st.pinnedBin); return; }
      const pos = clientXToPos(ref, ev.clientX);
      if (!pos) return;
      if (ref.ctx?.isChip && pos.svgX > CHIP_SVG.LEFT_MAX_X) { clearCrosshair(); return; }
      syncCrosshair(pos.gi, Boolean(ref.ctx?.isIntraday));
    };
    const inHost = (node) => Boolean(node && (st.root?.contains(node) || st.modalRoot?.contains(node)));
    const onLeave = (ev) => { if (st.pan || st.brush) return; const rel = ev.relatedTarget; if (inHost(rel) && rel.closest?.('.dp-svg-wrap')) return; clearCrosshair(); };
    const onKey = (ev) => {
      if (ev.key !== 'Enter' && ev.key !== ' ') return;
      const binEl = ev.target?.closest?.('[data-dp-bin]'); if (!binEl) return;
      const ref = findChartRefByWrap(binEl.closest('.dp-svg-wrap')); if (!ref?.ctx?.isChip) return;
      ev.preventDefault(); const bi = Number(binEl.getAttribute('data-dp-bin'));
      st.pinnedBin = st.pinnedBin === bi ? null : bi; applyChipPin(ref, st.pinnedBin); syncChipBinHover(ref, bi, placeTip, tipRow, st.pinnedBin);
    };
    const onDbl = (ev) => {
      const hd = ev.target?.closest?.('.dp-mcard-hd');
      if (hd) { const id = hd.getAttribute('data-dp-select-idx'); if (id) openChipDrill(id); return; }
      const wrap = ev.target?.closest?.('.dp-svg-wrap'), ref = findChartRefByWrap(wrap);
      if (ref && !ref.ctx?.isIntraday && !ev.target?.closest?.('[data-dp-bin]')) {
        const pos = clientXToPos(ref, ev.clientX);
        if (!ref.ctx?.isChip || !pos || pos.svgX <= CHIP_SVG.LEFT_MAX_X) resetZoom(false);
      }
    };
    const onCtx = (ev) => { const ref = findChartRefByWrap(ev.target?.closest?.('.dp-svg-wrap')); if (ref && !ref.ctx?.isIntraday) { ev.preventDefault(); ev.stopPropagation(); } };
    const onDown = (ev) => {
      const wrap = ev.target?.closest?.('.dp-svg-wrap'), ref = findChartRefByWrap(wrap);
      if (!ref || ref.ctx?.isIntraday || st.masterDates.length <= 1) return;
      const pos = clientXToPos(ref, ev.clientX);
      if (!pos || (ref.ctx?.isChip && pos.svgX > CHIP_SVG.LEFT_MAX_X)) return;
      if (ev.button === 0) { st.pan = { id: ref.id, inModal: ref.inModal, wrap, startX: ev.clientX, startZoomStart: st.zoomStart, startZoomEnd: st.zoomEnd, plotPxW: Math.max(pos.plotPxW, 1), moved: false }; wrap.classList.add('is-panning'); clearCrosshair(); }
      else if (ev.button === 2) { ev.preventDefault(); st.brush = { id: ref.id, inModal: ref.inModal, wrap, startX: ev.clientX, curX: ev.clientX, plotPxW: Math.max(pos.plotPxW, 1), anchorGi: pos.gi, curGi: pos.gi, movedPx: 0, active: true }; wrap.classList.add('is-brushing'); clearCrosshair(); }
    };
    [st.root, st.modalRoot].filter(Boolean).forEach((el) => {
      el.addEventListener('click', onClick, sig);
      ['pointermove', 'mousemove'].forEach((e) => el.addEventListener(e, onHoverMove, sig));
      ['pointerleave', 'mouseleave'].forEach((e) => el.addEventListener(e, onLeave, sig));
      el.addEventListener('keydown', onKey, sig); el.addEventListener('dblclick', onDbl, sig);
      el.addEventListener('contextmenu', onCtx, sig); el.addEventListener('pointerdown', onDown, sig);
    });
    const onWinMove = (ev) => {
      if (!st.alive) return;
      if (st.pan) {
        const dx = ev.clientX - st.pan.startX, span = st.pan.startZoomEnd - st.pan.startZoomStart + 1;
        if (Math.abs(dx) >= 3) st.pan.moved = true;
        const next = panWindowBy(st.pan.startZoomStart, st.pan.startZoomEnd, st.masterDates.length, -Math.round((dx / st.pan.plotPxW) * Math.max(span - 1, 1)));
        if (next.start !== st.zoomStart || next.end !== st.zoomEnd) {
          st.zoomStart = next.start; st.zoomEnd = next.end; st.pinnedBin = null; checkCustomZoomFlag(); render();
          const sel = st.pan.inModal ? '[data-dp-modal] [data-dp-svg-wrap]' : `[data-dp-mcard="${st.pan.id}"] [data-dp-svg-wrap]`;
          const w = qOne(sel); if (w) { st.pan.wrap = w; w.classList.add('is-panning'); }
        }
        return;
      }
      if (st.brush?.active) {
        st.brush.curX = ev.clientX; st.brush.movedPx = Math.max(st.brush.movedPx, Math.abs(ev.clientX - st.brush.startX));
        const pos = clientXToPos(findChartRefByWrap(st.brush.wrap), ev.clientX);
        if (pos) { st.brush.curGi = pos.gi; if (st.brush.movedPx >= 3) syncBrushOverlay(st.brush); }
      }
    };
    const onWinUp = () => {
      if (st.pan) { st.pan.wrap?.classList.remove('is-panning'); st.pan = null; }
      if (st.brush?.active) {
        const b = st.brush; st.brush = null; clearBrushOverlay();
        if (b.movedPx >= 6) {
          const lo = Math.min(b.anchorGi, b.curGi), hi = Math.max(b.anchorGi, b.curGi);
          if (b.curX < b.startX) {
            const out = computeDragZoomOut(b, lo, hi);
            if (out.start !== st.zoomStart || out.end !== st.zoomEnd) { const d = out.end - out.start + 1; applyZoomWindow(out.start, out.end, { toast: out.isFull ? `🔎 已缩小恢复全量视图（${d}日）` : `🔎 已缩小至 ${st.masterDates[out.start] || ''} ~ ${st.masterDates[out.end] || ''}（${d}日）` }); }
          } else if (hi - lo + 1 >= 5) applyZoomWindow(lo, hi, { toast: `🔍 已放大至 ${st.masterDates[lo] || ''} ~ ${st.masterDates[hi] || ''}（${hi - lo + 1}日）` });
        }
      }
    };
    const onWinKey = (ev) => {
      if (!st.alive || !st.drillOpen) return;
      const tag = String(ev.target?.tagName || '').toUpperCase();
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || ev.target?.isContentEditable) return;
      if (ev.key === 'Escape') {
        ev.preventDefault();
        if (st.pinnedBin !== null) { st.pinnedBin = null; const ref = st.chartRefs.find((r) => r.ctx?.isChip); if (ref) { applyChipPin(ref, null); ref.chipRows?.forEach((el) => el.classList.remove('is-hover')); if (ref.tipEl) ref.tipEl.hidden = true; } return; }
        st.drillOpen = false; clearCrosshair(); render();
      }
      else if (ev.key === 'ArrowLeft') { ev.preventDefault(); stepModalIndex(-1); }
      else if (ev.key === 'ArrowRight') { ev.preventDefault(); stepModalIndex(1); }
    };
    if (win) { ['pointermove', 'pointerup', 'pointercancel'].forEach((e, i) => win.addEventListener(e, i ? onWinUp : onWinMove, sig)); win.addEventListener('keydown', onWinKey, sig); st.winHandlers = { onWinMove, onWinUp, onWinKey }; }
  };
  bindEvents();
  st.offTheme = subscribeTheme((_detail, pal) => { if (st.alive) { st.palette = pal || readThemePalette(doc); if (st.loaded || st.intraLoaded) render(); } });
  return {
    load, refresh: () => load(true), openChipDrill, closeDrill, getIntradayData: () => st.intraData,
    setExternalIntraday(docIntra) { st.extIntraData = docIntra || null; if (st.drillOpen && st.loaded) render(); },
    setDate(dateStr) { const next = String(dateStr || '').trim(); if (next === st.reviewDate) return Promise.resolve(); st.reviewDate = next; st.pinnedBin = null; st.loaded = false; st.intraLoaded = false; st.zoomInited = false; return load(true); },
    async focusIntraday(idxId, slotIdx) {
      if (!st.alive) return;
      st.trackMode = 'live'; st.drillOpen = false; st.pinnedBin = null; if (idxId) st.activeId = idxId;
      await loadIntraday(false);
      if (!st.alive || st.trackMode !== 'live') return;
      if (idxId && st.intraData?.indices?.[idxId]) { st.activeId = idxId; render(); }
      if (Number.isFinite(Number(slotIdx))) syncCrosshair(Number(slotIdx), true);
    },
    syncSimClock(ev = {}) {
      if (ev?.dateChanged || ev?.revealChanged) {
        st.pinnedBin = null; st.extIntraData = null;
        if (ev.dateChanged) st.zoomInited = false;
        if (st.trackMode === 'live') { st.loaded = false; return loadIntraday(false, { bypassLocal: true, silent: true }); }
        st.intraLoaded = false; return loadHistory(false, { bypassLocal: true, silent: true });
      }
      if (st.trackMode === 'live') return loadIntraday(false, { bypassLocal: true, silent: true });
      st.intraLoaded = false; return Promise.resolve();
    },
    destroy() {
      st.alive = false; st.chartRefs = []; st.pan = null; st.brush = null;
      if (st.offTheme) { try { st.offTheme(); } catch (_) {} st.offTheme = null; }
      if (win && st.winHandlers) {
        try { ['pointermove', 'pointerup', 'pointercancel'].forEach((e, i) => win.removeEventListener(e, i ? st.winHandlers.onWinUp : st.winHandlers.onWinMove)); win.removeEventListener('keydown', st.winHandlers.onWinKey); } catch (_) {}
        st.winHandlers = null;
      }
      if (st.ac) { try { st.ac.abort(); } catch (_) {} st.ac = null; }
      st.modalRoot?.parentNode?.removeChild(st.modalRoot); st.modalRoot = null;
      st.root?.parentNode?.removeChild(st.root); st.root = null;
    },
  };
}
