/**
 * K线 v2 · 所属板块芯片条、信息密度渲染与分屏/抽屉「概览」面板（纯 ESM，零裸色值，Node 可导入）。
 * 复用 /api/kline 返回的 boards + /api/p/score/hints_map + /api/quote5 + /api/f10_brief。
 */

import { amtLimitPct, isStockCode, isTiIndex } from './store.js?v=0.9.72';
import { buildScoreModel } from './drawer_score.js?v=0.9.72';

const SCOPE = 'drawer_overview';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const fmtPx = (v) => (isNum(v) ? Number(v).toFixed(2) : '—');
const fmtPct = (v) => (isNum(v) ? ((Number(v) > 0 ? '+' : '') + Number(v).toFixed(2) + '%') : '—');
const fmtYi = (v) => (!isNum(v) || Number(v) <= 0 ? '—' : ((Number(v) / 1e8 >= 100 ? (Number(v) / 1e8).toFixed(1) : (Number(v) / 1e8).toFixed(2)) + '亿'));
const fmtNet = (v) => (!isNum(v) ? '—' : ((Number(v) > 0 ? '+' : '') + (Number(v) / 1e8).toFixed(2) + '亿'));
const toneCls = (v) => (!isNum(v) ? '' : (Number(v) > 0 ? 'is-up' : (Number(v) < 0 ? 'is-down' : '')));

/** 派发跨卡事件打开板块详情浮层（shell_overlays.js 自动推入 __v2Overlay 栈顶）。 */
export function dispatchOpenSector(doc, code, name) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  const c = String(code || '').trim();
  if (!d || !c || typeof CustomEvent !== 'function') return false;
  d.dispatchEvent(new CustomEvent('panel:open-sector', { detail: { code: c, name: String(name || c) }, cancelable: true }));
  return true;
}

function normalizeBoardItems(detailArr, nameArr) {
  if (Array.isArray(detailArr) && detailArr.length) {
    return detailArr.filter((x) => x && x.name).map((x) => ({ name: String(x.name), code: String(x.code || '') }));
  }
  if (Array.isArray(nameArr) && nameArr.length) {
    return nameArr.filter(Boolean).map((n) => ({ name: String(n), code: '' }));
  }
  return [];
}

function chipHtml(it, cls, prefix) {
  const attrs = it.code
    ? ` data-bcode="${esc(it.code)}" data-bname="${esc(it.name)}" data-ctx="sector" data-code="${esc(it.code)}" data-name="${esc(it.name)}" title="左键查看 ${esc(it.name)} 板块详情 · 右键更多操作"`
    : '';
  return `<button type="button" class="klv2-bchip${cls ? ' ' + cls : ''}"${attrs}>${prefix ? `<span>${esc(prefix)}</span>` : ''}${esc(it.name)}</button>`;
}

function trueClusterChipHtml(b) {
  const tc = (b && b.true_cluster && typeof b.true_cluster === 'object' && b.true_cluster.name) ? b.true_cluster : null;
  if (!tc) return '';
  const lbl = tc.is_implicit ? '隐性·' : '实跟·';
  const drv = tc.driver_name ? ` · 联动龙头 ${tc.driver_name}(${tc.driver_r ?? '—'})` : '';
  const tip = `${tc.is_implicit ? '跨行业隐性认领主线' : '市场定价真实主线簇'}：${tc.name}（20日相关 ${tc.ew20 ?? '—'} · 60日 ${tc.c60 ?? '—'} · 同向命中 ${tc.cohit ?? '—'}${drv}）· 左键看板块详情 · 右键更多操作`;
  const ctxAttrs = tc.code ? ` data-ctx="sector" data-code="${esc(tc.code)}" data-name="${esc(tc.name)}"` : '';
  return `<button type="button" class="klv2-bchip is-ind" data-bcode="${esc(tc.code || '')}" data-bname="${esc(tc.name)}"${ctxAttrs} title="${esc(tip)}"><span>${esc(lbl)}</span>${esc(tc.name)}</button>`;
}

function stealthBadgeHtml(b) {
  const rb = (b && b.risk_badge && typeof b.risk_badge === 'object') ? b.risk_badge : null;
  if (!rb || !rb.stealth_dist) return '';
  const sTip = `5m暗中派发预警：近5日Smart-Money Q 分位 ${isNum(rb.sm_q_pct) ? Math.round(Number(rb.sm_q_pct) * 100) + '%' : '—'}，均价上方占比分位 ${isNum(rb.vwap_pct) ? Math.round(Number(rb.vwap_pct) * 100) + '%' : '—'}（纯风控提示）`;
  return `<span class="klv2-tag bad" title="${esc(sTip)}">5m暗中派发</span>`;
}

/** 渲染画布左上角所属板块/概念与信息密度条（minimal=隐藏 / standard=实跟+行业+2概念 / rich=实跟+行业+8概念+体检高亮）。 */
export function renderBoardStrip(el, boards, scoreModel, density, opts) {
  if (!el) return;
  const dens = density || 'standard';
  if (dens === 'minimal') { el.hidden = true; el.innerHTML = ''; return; }
  const b = (boards && typeof boards === 'object') ? boards : {};
  const ind2 = normalizeBoardItems(b.industry_detail, b.industry);
  const ind3 = normalizeBoardItems(b.industry3_detail, b.industry3);
  const conc = normalizeBoardItems(b.concept_detail, b.concepts);
  const expanded = el.dataset.expanded === '1';
  const maxConc = expanded ? conc.length : (dens === 'rich' ? 8 : 2);
  const chips = [];
  const tcTop = trueClusterChipHtml(b);
  if (tcTop) chips.push(tcTop);
  const sdTop = stealthBadgeHtml(b);
  if (sdTop) chips.push(sdTop);
  ind2.forEach((it) => chips.push(chipHtml(it, 'is-ind', '')));
  // 2026-12-15 修复：将主属行业 L2 的主线徽章与 #secRank 紧贴在 ind2 后、ind3 前，避免视觉上误挂到 L3
  if (scoreModel && (scoreModel.mainlineBadge || scoreModel.secRank != null)) {
    const ml = [scoreModel.mainlineBadge, scoreModel.secRank != null ? ('#' + scoreModel.secRank) : ''].filter(Boolean).join(' ');
    const tagCls = scoreModel.hasBad ? 'bad' : (scoreModel.mainlineBadge ? (scoreModel.mainlineTone || 'core') : 'mut');
    const tipParts = [
      scoreModel.sectorName
        ? ('主属行业：' + scoreModel.sectorName + (scoreModel.mainlineBadge ? ' · ' + scoreModel.mainlineBadge : '（非主线）')
          + (scoreModel.sectorMainlineLabel ? '（' + scoreModel.sectorMainlineLabel + '）' : ''))
        : '',
      scoreModel.secRank != null ? ('行业内核心分排名 #' + scoreModel.secRank) : '',
      scoreModel.bestHint ? ('关联最强：' + scoreModel.bestHint) : '',
    ].filter(Boolean);
    if (ml) chips.push(`<span class="klv2-tag ${esc(tagCls)}"${tipParts.length ? ` title="${esc(tipParts.join(' · '))}"` : ''}>${esc(ml)}</span>`);
  }
  ind3.forEach((it) => chips.push(chipHtml(it, 'is-ind3', '')));
  if (scoreModel && scoreModel.assocMainline) {
    const am = scoreModel.assocMainline;
    const amTip = `关联主线：${am.name} · ${am.badge}${am.label ? '（' + am.label + '）' : ''} · 点击查看板块详情`;
    if (am.code) {
      chips.push(`<button type="button" class="klv2-bchip is-assoc" data-bcode="${esc(am.code)}" data-bname="${esc(am.name)}" data-ctx="sector" data-code="${esc(am.code)}" data-name="${esc(am.name)}" title="${esc(amTip)}">${esc(am.chipText)}</button>`);
    } else {
      chips.push(`<span class="klv2-tag ${esc(am.cls || 'core')}" title="${esc(amTip)}">${esc(am.chipText)}</span>`);
    }
  }
  conc.slice(0, maxConc).forEach((it) => chips.push(chipHtml(it, '', '')));
  if (conc.length > maxConc) {
    const allNames = conc.map((x) => x.name).join(' · ');
    chips.push(`<button type="button" class="klv2-bchip" data-bmore="1" title="${esc(allNames)}">+${conc.length - maxConc}</button>`);
  } else if (expanded && conc.length > (dens === 'rich' ? 8 : 2)) {
    chips.push('<button type="button" class="klv2-bchip" data-bmore="1">收起</button>');
  }
  if (dens === 'rich' && scoreModel && Array.isArray(scoreModel.tags)) {
    scoreModel.tags.slice(0, 3).forEach((tg) => chips.push(`<span class="klv2-tag ${esc(tg.cls || 'mut')}">${esc(tg.txt)}</span>`));
  }
  const metaTxt = dens === 'rich' && opts && opts.meta ? String(opts.meta) : '';
  if (metaTxt) chips.push(`<span class="klv2-bchip">${esc(metaTxt)}</span>`);
  if (!chips.length) { el.hidden = true; el.innerHTML = ''; return; }
  el.innerHTML = chips.join('');
  el.hidden = false;
}

const kvCell = (k, v, cls) => `<div class="klv2-rkv"><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv${cls ? ' ' + cls : ''}">${v}</span></div>`;

/** 挂载「概览」Tab（分屏右上默认首 Tab + 单图右抽屉通用）：板块 + 体检 + 盘口/F10 核心速览。 */
export function mountOverviewPanel(containerEl, store, dataCache, callbacks) {
  if (typeof document === 'undefined' || !containerEl) {
    return { refresh: () => Promise.resolve(null), setBoards: () => {}, setLiveQuote: () => {}, unmount: () => {} };
  }
  const cbs = callbacks || {};
  const doc = containerEl.ownerDocument || document;
  let seq = 0; let lastCode = ''; let unmounted = false;
  const boardsCache = Object.create(null);
  const liveQuoteCache = Object.create(null);
  const stateMap = { boards: null, score: null, quote: null, f10: null };

  const stNow = () => (store && store.get ? store.get() : {}) || {};
  const currentCode = () => String(stNow().code || '').trim().toUpperCase();
  const isActive = () => {
    const s = stNow();
    return !!(s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'overview');
  };

  function paint() {
    if (unmounted) return;
    const code = currentCode();
    if (!code) { containerEl.innerHTML = '<div class="klv2-empty">未选择标的</div>'; return; }
    const b = stateMap.boards || boardsCache[code] || {};
    const ind2 = normalizeBoardItems(b.industry_detail, b.industry);
    const ind3 = normalizeBoardItems(b.industry3_detail, b.industry3);
    const conc = normalizeBoardItems(b.concept_detail, b.concepts);
    const tcHtml = trueClusterChipHtml(b);
    const bChips = (tcHtml ? [tcHtml] : []).concat(
      ind2.map((x) => chipHtml(x, 'is-ind', '')),
      ind3.map((x) => chipHtml(x, 'is-ind3', '')),
      conc.slice(0, 10).map((x) => chipHtml(x, '', '')),
    );
    const moreN = Math.max(0, conc.length - 10);
    const boardSec = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>所属板块与概念</span><span class="klv2-rk">${conc.length ? conc.length + '概念' : ''}</span></div>`
      + (bChips.length
        ? `<div class="klv2-sc-tags">${bChips.join('')}${moreN ? `<span class="klv2-tag mut" title="${esc(conc.map((x) => x.name).join(' · '))}">+${moreN}</span>` : ''}</div>`
        : '<div class="klv2-rk">暂无板块归属数据</div>')
      + '</div>';

    const rb = (b.risk_badge && typeof b.risk_badge === 'object') ? b.risk_badge : null;
    const riskTags = [];
    if (rb && isNum(rb.mae5_p50)) {
      const cls = rb.mae_tier === '高' ? 'bad' : (rb.mae_tier === '中' ? 'warn' : 'mut');
      const rTip = `历史K线孪生Top-30预测5日最大回撤：中位 ${Number(rb.mae5_p50).toFixed(1)}% · 较差80%分位 ${isNum(rb.mae5_p80) ? Number(rb.mae5_p80).toFixed(1) + '%' : '—'}（仅作风控参考）`;
      riskTags.push(`<span class="klv2-tag ${cls}" title="${esc(rTip)}">5d回撤带 ${Number(rb.mae5_p50).toFixed(1)}%</span>`);
    }
    const sdOv = stealthBadgeHtml(b);
    if (sdOv) riskTags.push(sdOv);
    const m = stateMap.score;
    let scoreSec = '';
    if (m) {
      const gCls = m.grade ? ('g-' + m.grade) : '';
      const tHtml = (m.tags || []).slice(0, 5).map((tg) => `<span class="klv2-tag ${esc(tg.cls || 'mut')}">${esc(tg.txt)}</span>`).concat(riskTags).join('');
      scoreSec = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>v6 体检</span><button type="button" class="klv2-mini-btn" data-ov-tab="score">详情 ›</button></div>`
        + `<div style="display:flex;align-items:baseline;gap:8px"><span class="klv2-sc-val" style="font-size:1.1rem">${esc(m.score)}</span>`
        + (m.grade ? `<span class="klv2-grade ${esc(gCls)}">${esc(m.grade)}</span>` : '')
        + (m.rank != null ? `<span class="klv2-rk">全市场 #${m.rank}</span>` : '')
        + (m.mainlineBadge ? `<span class="klv2-tag ${esc(m.mainlineTone || 'core')}" title="${esc((m.sectorName || '主属行业') + ' · ' + m.mainlineBadge)}">${esc(m.mainlineBadge)}</span>` : '')
        + (m.assocMainline ? `<span class="klv2-tag ${esc(m.assocMainline.cls || 'core')}" title="${esc('关联主线：' + m.assocMainline.text)}">${esc(m.assocMainline.chipText)}</span>` : '') + '</div>'
        + (tHtml ? `<div class="klv2-sc-tags">${tHtml}</div>` : '') + '</div>';
    } else if (isStockCode(code)) {
      scoreSec = '<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>v6 体检</span><button type="button" class="klv2-mini-btn" data-ov-tab="score">详情 ›</button></div>'
        + (riskTags.length ? `<div class="klv2-sc-tags">${riskTags.join('')}</div>` : '<div class="klv2-rk">暂无体检数据</div>')
        + '</div>';
    }

    const qRaw = stateMap.quote || {}; const fb = liveQuoteCache[code] || {};
    const q = {
      last: isNum(qRaw.last) ? qRaw.last : fb.last,
      change_pct: isNum(qRaw.change_pct) ? qRaw.change_pct : fb.change_pct,
      limit_up: isNum(qRaw.limit_up) ? qRaw.limit_up : (isNum(fb.pre_close) && Number(fb.pre_close) > 0 && isStockCode(code) ? Number(fb.pre_close) * (1 + amtLimitPct(code)) : null),
      limit_down: isNum(qRaw.limit_down) ? qRaw.limit_down : (isNum(fb.pre_close) && Number(fb.pre_close) > 0 && isStockCode(code) ? Number(fb.pre_close) * (1 - amtLimitPct(code)) : null),
      stats: Object.assign({ turnover: fb.turnover }, qRaw.stats || {}),
    };
    const qs = q.stats || {};
    const f = stateMap.f10 || {};
    const p0 = (f.perf_q && Array.isArray(f.perf_q.periods) && f.perf_q.periods[0]) ? f.perf_q.periods[0] : null;
    const vr = isNum(qs.vol_ratio) ? Number(qs.vol_ratio) : null;
    const kvHtml = '<div class="klv2-rkvs">'
      + kvCell('现价', fmtPx(q.last), toneCls(q.change_pct))
      + kvCell('涨跌', fmtPct(q.change_pct), toneCls(q.change_pct))
      + kvCell('换手', isNum(qs.turnover) ? Number(qs.turnover).toFixed(2) + '%' : '—', '')
      + kvCell('量比', vr != null ? vr.toFixed(2) : '—', vr != null && vr < 1 ? 'is-warn' : '')
      + kvCell('涨停', fmtPx(q.limit_up), 'is-up')
      + kvCell('跌停', fmtPx(q.limit_down), 'is-down')
      + kvCell('流通市值', fmtYi(f.float_mcap), '')
      + kvCell('PE-TTM', isNum(f.pe_ttm) ? Number(f.pe_ttm).toFixed(1) : '—', '')
      + kvCell('今日主力', fmtNet(f.main_net_today), toneCls(f.main_net_today))
      + kvCell('单季净利同比', p0 && isNum(p0.yoy_net) ? fmtPct(p0.yoy_net) : '—', p0 ? toneCls(p0.yoy_net) : '')
      + '</div>';
    const metaSec = '<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>核心行情与基本面</span>'
      + '<span style="display:inline-flex;gap:4px"><button type="button" class="klv2-mini-btn" data-ov-tab="quote">盘口</button>'
      + '<button type="button" class="klv2-mini-btn" data-ov-tab="f10">F10</button></span></div>' + kvHtml + '</div>';

    containerEl.innerHTML = boardSec + scoreSec + metaSec;
  }

  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    const code = currentCode();
    if (!code) { lastCode = ''; paint(); return Promise.resolve(null); }
    if (code !== lastCode) {
      lastCode = code;
      stateMap.boards = boardsCache[code] || null; stateMap.score = null; stateMap.quote = null; stateMap.f10 = null;
      paint();
    }
    const my = ++seq;
    const isStk = isStockCode(code), isTi = isTiIndex(code);
    const jobs = [];
    if (!stateMap.boards && dataCache?.getCandle) {
      jobs.push(dataCache.getCandle(code, 'd', { limit: 5, includeMf: false, scope: SCOPE }).then((d) => {
        if (!unmounted && my === seq && d && d.boards) { boardsCache[code] = d.boards; stateMap.boards = d.boards; paint(); }
      }).catch(() => {}));
    }
    if (isStk && dataCache?.getScore) {
      jobs.push(dataCache.getScore(code, { force: !!force, scope: SCOPE }).then((res) => {
        if (!unmounted && my === seq) { stateMap.score = buildScoreModel(code, res); paint(); }
      }).catch(() => {}));
    }
    if (!isTi && dataCache?.getQuote5) {
      jobs.push(dataCache.getQuote5(code, { force: !!force, scope: SCOPE }).then((d) => {
        if (!unmounted && my === seq && d) { stateMap.quote = d; paint(); }
      }).catch(() => {}));
    }
    if (isStk && dataCache?.getF10) {
      jobs.push(dataCache.getF10(code, { force: !!force, scope: SCOPE }).then((d) => {
        if (!unmounted && my === seq && d) { stateMap.f10 = d; paint(); }
      }).catch(() => {}));
    }
    return Promise.all(jobs);
  }

  const onClick = (ev) => {
    const t = ev.target && ev.target.closest ? ev.target : null; if (!t) return;
    const tb = t.closest('[data-ov-tab]');
    if (tb && typeof cbs.onSwitchTab === 'function') { ev.stopPropagation(); cbs.onSwitchTab(tb.dataset.ovTab); return; }
    const bc = t.closest('[data-bcode]');
    if (bc) {
      ev.stopPropagation();
      if (typeof cbs.onOpenSector === 'function') cbs.onOpenSector(bc.dataset.bcode, bc.dataset.bname || '');
      else dispatchOpenSector(doc, bc.dataset.bcode, bc.dataset.bname || '');
    }
  };
  containerEl.addEventListener('click', onClick);
  const unsub = (store && store.on) ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], () => {
    if (!isActive()) { dataCache?.abortScope?.(SCOPE); return; }
    load(false);
  }) : () => {};
  load(false);

  return {
    refresh: (force) => load(!!force),
    setBoards(code, boards) {
      const c = String(code || '').trim().toUpperCase();
      if (!c || !boards) return;
      boardsCache[c] = boards;
      if (c === currentCode()) { stateMap.boards = boards; if (isActive()) paint(); }
    },
    setLiveQuote(code, snap) {
      const c = String(code || '').trim().toUpperCase();
      if (!c || !snap || typeof snap !== 'object') return;
      const cur = liveQuoteCache[c] || {};
      const next = Object.assign({}, cur);
      ['last', 'change_pct', 'pre_close', 'turnover'].forEach((k) => { if (isNum(snap[k])) next[k] = Number(snap[k]); });
      liveQuoteCache[c] = next;
      if (c === currentCode() && isActive() && !stateMap.quote) paint();
    },
    unmount() {
      if (unmounted) return;
      unmounted = true; seq += 1; unsub();
      containerEl.removeEventListener('click', onClick);
      dataCache?.abortScope?.(SCOPE);
    },
  };
}
