/**
 * K线 v2 · 所属板块芯片条、信息密度渲染与分屏/抽屉「概览」面板（纯 ESM，零裸色值）。
 */
import { amtLimitPct, isStockCode, isTiIndex } from './store.js?v=0.9.72';
import { buildScoreModel } from './drawer_score.js?v=0.9.72';

const SCOPE = 'drawer_overview';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const fmtPx = (v) => (isNum(v) ? Number(v).toFixed(2) : '—');
const fmtPct = (v) => (isNum(v) ? `${Number(v) > 0 ? '+' : ''}${Number(v).toFixed(2)}%` : '—');
const fmtYi = (v) => (!isNum(v) || Number(v) <= 0 ? '—' : `${(Number(v) / 1e8 >= 100 ? (Number(v) / 1e8).toFixed(1) : (Number(v) / 1e8).toFixed(2))}亿`);
const fmtNet = (v) => (!isNum(v) ? '—' : `${Number(v) > 0 ? '+' : ''}${(Number(v) / 1e8).toFixed(2)}亿`);
const toneCls = (v) => (!isNum(v) ? '' : (Number(v) > 0 ? 'is-up' : (Number(v) < 0 ? 'is-down' : '')));
const kvCell = (k, v, cls) => `<div class="klv2-rkv"><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv${cls ? ` ${cls}` : ''}">${v}</span></div>`;

export function dispatchOpenSector(doc, code, name) {
  const d = doc || (typeof document !== 'undefined' ? document : null), c = String(code || '').trim();
  if (!d || !c || typeof CustomEvent !== 'function') return false;
  d.dispatchEvent(new CustomEvent('panel:open-sector', { detail: { code: c, name: String(name || c) }, cancelable: true }));
  return true;
}

const normItems = (detailArr, nameArr) => (Array.isArray(detailArr) && detailArr.length
  ? detailArr.filter((x) => x?.name).map((x) => ({ name: String(x.name), code: String(x.code || '') }))
  : (Array.isArray(nameArr) && nameArr.length ? nameArr.filter(Boolean).map((n) => ({ name: String(n), code: '' })) : []));

const extractBoards = (b) => ({
  ind2: normItems(b.industry_detail, b.industry),
  ind3: normItems(b.industry3_detail, b.industry3),
  conc: normItems(b.concept_detail, b.concepts),
});

function chipHtml(it, cls, prefix) {
  const attrs = it.code ? ` data-bcode="${esc(it.code)}" data-bname="${esc(it.name)}" data-ctx="sector" data-code="${esc(it.code)}" data-name="${esc(it.name)}" title="左键查看 ${esc(it.name)} 板块详情 · 右键更多操作"` : '';
  return `<button type="button" class="klv2-bchip${cls ? ` ${cls}` : ''}"${attrs}>${prefix ? `<span>${esc(prefix)}</span>` : ''}${esc(it.name)}</button>`;
}

function trueClusterChipHtml(b) {
  const tc = (b?.true_cluster && typeof b.true_cluster === 'object' && b.true_cluster.name) ? b.true_cluster : null;
  if (!tc) return '';
  const drv = tc.driver_name ? ` · 联动龙头 ${tc.driver_name}(${tc.driver_r ?? '—'})` : '';
  const tip = `${tc.is_implicit ? '跨行业隐性认领主线' : '市场定价真实主线簇'}：${tc.name}（20日相关 ${tc.ew20 ?? '—'} · 60日 ${tc.c60 ?? '—'} · 同向命中 ${tc.cohit ?? '—'}${drv}）· 左键看板块详情 · 右键更多操作`;
  const ctx = tc.code ? ` data-ctx="sector" data-code="${esc(tc.code)}" data-name="${esc(tc.name)}"` : '';
  return `<button type="button" class="klv2-bchip is-ind" data-bcode="${esc(tc.code || '')}" data-bname="${esc(tc.name)}"${ctx} title="${esc(tip)}"><span>${esc(tc.is_implicit ? '隐性·' : '实跟·')}</span>${esc(tc.name)}</button>`;
}

function stealthBadgeHtml(b) {
  const rb = (b?.risk_badge && typeof b.risk_badge === 'object') ? b.risk_badge : null;
  if (!rb?.stealth_dist) return '';
  const tip = `5m暗中派发预警：近5日Smart-Money Q 分位 ${isNum(rb.sm_q_pct) ? `${Math.round(Number(rb.sm_q_pct) * 100)}%` : '—'}，均价上方占比分位 ${isNum(rb.vwap_pct) ? `${Math.round(Number(rb.vwap_pct) * 100)}%` : '—'}（纯风控提示）`;
  return `<span class="klv2-tag bad" title="${esc(tip)}">5m暗中派发</span>`;
}

export function renderBoardStrip(el, boards, scoreModel, density, opts) {
  if (!el) return;
  const dens = density || 'standard';
  if (dens === 'minimal') { el.hidden = true; el.innerHTML = ''; return; }
  const b = (boards && typeof boards === 'object') ? boards : {}, { ind2, ind3, conc } = extractBoards(b);
  const expanded = el.dataset.expanded === '1', baseMax = dens === 'rich' ? 8 : 2, maxConc = expanded ? conc.length : baseMax;
  const chips = [trueClusterChipHtml(b), stealthBadgeHtml(b), ...ind2.map((it) => chipHtml(it, 'is-ind', ''))].filter(Boolean);

  if (scoreModel && (scoreModel.mainlineBadge || scoreModel.secRank != null)) {
    const ml = [scoreModel.mainlineBadge, scoreModel.secRank != null ? `#${scoreModel.secRank}` : ''].filter(Boolean).join(' ');
    const tagCls = scoreModel.hasBad ? 'bad' : (scoreModel.mainlineBadge ? (scoreModel.mainlineTone || 'core') : 'mut');
    const tip = [
      scoreModel.sectorName ? `主属行业：${scoreModel.sectorName}${scoreModel.mainlineBadge ? ` · ${scoreModel.mainlineBadge}` : '（非主线）'}${scoreModel.sectorMainlineLabel ? `（${scoreModel.sectorMainlineLabel}）` : ''}` : '',
      scoreModel.secRank != null ? `行业内核心分排名 #${scoreModel.secRank}` : '',
      scoreModel.bestHint ? `关联最强：${scoreModel.bestHint}` : '',
    ].filter(Boolean).join(' · ');
    if (ml) chips.push(`<span class="klv2-tag ${esc(tagCls)}"${tip ? ` title="${esc(tip)}"` : ''}>${esc(ml)}</span>`);
  }
  ind3.forEach((it) => chips.push(chipHtml(it, 'is-ind3', '')));
  if (scoreModel?.assocMainline) {
    const am = scoreModel.assocMainline;
    const amTip = `关联主线：${am.name} · ${am.badge}${am.label ? `（${am.label}）` : ''} · 点击查看板块详情`;
    chips.push(am.code
      ? `<button type="button" class="klv2-bchip is-assoc" data-bcode="${esc(am.code)}" data-bname="${esc(am.name)}" data-ctx="sector" data-code="${esc(am.code)}" data-name="${esc(am.name)}" title="${esc(amTip)}">${esc(am.chipText)}</button>`
      : `<span class="klv2-tag ${esc(am.cls || 'core')}" title="${esc(amTip)}">${esc(am.chipText)}</span>`);
  }
  conc.slice(0, maxConc).forEach((it) => chips.push(chipHtml(it, '', '')));
  if (conc.length > maxConc) chips.push(`<button type="button" class="klv2-bchip" data-bmore="1" title="${esc(conc.map((x) => x.name).join(' · '))}">+${conc.length - maxConc}</button>`);
  else if (expanded && conc.length > baseMax) chips.push('<button type="button" class="klv2-bchip" data-bmore="1">收起</button>');
  if (dens === 'rich' && Array.isArray(scoreModel?.tags)) scoreModel.tags.slice(0, 3).forEach((tg) => chips.push(`<span class="klv2-tag ${esc(tg.cls || 'mut')}">${esc(tg.txt)}</span>`));
  if (dens === 'rich' && opts?.meta) chips.push(`<span class="klv2-bchip">${esc(opts.meta)}</span>`);
  el.innerHTML = chips.join('');
  el.hidden = !chips.length;
}

export function mountOverviewPanel(containerEl, store, dataCache, callbacks) {
  if (typeof document === 'undefined' || !containerEl) {
    return { refresh: () => Promise.resolve(null), setBoards: () => {}, setLiveQuote: () => {}, unmount: () => {} };
  }
  const cbs = callbacks || {}, doc = containerEl.ownerDocument || document;
  let seq = 0, lastCode = '', unmounted = false;
  const boardsCache = Object.create(null), liveQuoteCache = Object.create(null);
  const stateMap = { boards: null, score: null, quote: null, f10: null };
  const stNow = () => store?.get?.() || {};
  const currentCode = () => String(stNow().code || '').trim().toUpperCase();
  const isActive = () => { const s = stNow(); return !!(s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'overview'); };

  function paint() {
    if (unmounted) return;
    const code = currentCode();
    if (!code) { containerEl.innerHTML = '<div class="klv2-empty">未选择标的</div>'; return; }
    const b = stateMap.boards || boardsCache[code] || {}, { ind2, ind3, conc } = extractBoards(b);
    const bChips = [trueClusterChipHtml(b), ...ind2.map((x) => chipHtml(x, 'is-ind', '')), ...ind3.map((x) => chipHtml(x, 'is-ind3', '')), ...conc.slice(0, 10).map((x) => chipHtml(x, '', ''))].filter(Boolean);
    const moreN = Math.max(0, conc.length - 10);
    const boardSec = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>所属板块与概念</span><span class="klv2-rk">${conc.length ? `${conc.length}概念` : ''}</span></div>`
      + (bChips.length ? `<div class="klv2-sc-tags">${bChips.join('')}${moreN ? `<span class="klv2-tag mut" title="${esc(conc.map((x) => x.name).join(' · '))}">+${moreN}</span>` : ''}</div>` : '<div class="klv2-rk">暂无板块归属数据</div>') + '</div>';

    const rb = (b.risk_badge && typeof b.risk_badge === 'object') ? b.risk_badge : null, riskTags = [];
    if (rb && isNum(rb.mae5_p50)) {
      const cls = rb.mae_tier === '高' ? 'bad' : (rb.mae_tier === '中' ? 'warn' : 'mut');
      const rTip = `历史K线孪生Top-30预测5日最大回撤：中位 ${Number(rb.mae5_p50).toFixed(1)}% · 较差80%分位 ${isNum(rb.mae5_p80) ? `${Number(rb.mae5_p80).toFixed(1)}%` : '—'}（仅作风控参考）`;
      riskTags.push(`<span class="klv2-tag ${cls}" title="${esc(rTip)}">5d回撤带 ${Number(rb.mae5_p50).toFixed(1)}%</span>`);
    }
    const sdOv = stealthBadgeHtml(b);
    if (sdOv) riskTags.push(sdOv);

    const m = stateMap.score;
    let scoreSec = '';
    if (m) {
      const tHtml = (m.tags || []).slice(0, 5).map((tg) => `<span class="klv2-tag ${esc(tg.cls || 'mut')}">${esc(tg.txt)}</span>`).concat(riskTags).join('');
      scoreSec = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>v6 体检</span><button type="button" class="klv2-mini-btn" data-ov-tab="score">详情 ›</button></div>`
        + `<div style="display:flex;align-items:baseline;gap:8px"><span class="klv2-sc-val" style="font-size:1.1rem">${esc(m.score)}</span>`
        + (m.grade ? `<span class="klv2-grade ${esc(`g-${m.grade}`)}">${esc(m.grade)}</span>` : '')
        + (m.rank != null ? `<span class="klv2-rk">全市场 #${m.rank}</span>` : '')
        + (m.mainlineBadge ? `<span class="klv2-tag ${esc(m.mainlineTone || 'core')}" title="${esc(`${m.sectorName || '主属行业'} · ${m.mainlineBadge}`)}">${esc(m.mainlineBadge)}</span>` : '')
        + (m.assocMainline ? `<span class="klv2-tag ${esc(m.assocMainline.cls || 'core')}" title="${esc(`关联主线：${m.assocMainline.text}`)}">${esc(m.assocMainline.chipText)}</span>` : '')
        + `</div>${tHtml ? `<div class="klv2-sc-tags">${tHtml}</div>` : ''}</div>`;
    } else if (isStockCode(code)) {
      scoreSec = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>v6 体检</span><button type="button" class="klv2-mini-btn" data-ov-tab="score">详情 ›</button></div>${riskTags.length ? `<div class="klv2-sc-tags">${riskTags.join('')}</div>` : '<div class="klv2-rk">暂无体检数据</div>'}</div>`;
    }

    const qRaw = stateMap.quote || {}, fb = liveQuoteCache[code] || {}, preOk = isNum(fb.pre_close) && Number(fb.pre_close) > 0 && isStockCode(code);
    const q = {
      last: isNum(qRaw.last) ? qRaw.last : fb.last, change_pct: isNum(qRaw.change_pct) ? qRaw.change_pct : fb.change_pct,
      limit_up: isNum(qRaw.limit_up) ? qRaw.limit_up : (preOk ? Number(fb.pre_close) * (1 + amtLimitPct(code)) : null),
      limit_down: isNum(qRaw.limit_down) ? qRaw.limit_down : (preOk ? Number(fb.pre_close) * (1 - amtLimitPct(code)) : null),
      stats: Object.assign({ turnover: fb.turnover }, qRaw.stats || {}),
    };
    const qs = q.stats || {}, f = stateMap.f10 || {}, p0 = f.perf_q?.periods?.[0] || null, vr = isNum(qs.vol_ratio) ? Number(qs.vol_ratio) : null;
    const kvHtml = '<div class="klv2-rkvs">'
      + kvCell('现价', fmtPx(q.last), toneCls(q.change_pct)) + kvCell('涨跌', fmtPct(q.change_pct), toneCls(q.change_pct))
      + kvCell('换手', isNum(qs.turnover) ? `${Number(qs.turnover).toFixed(2)}%` : '—', '')
      + kvCell('量比', vr != null ? vr.toFixed(2) : '—', vr != null && vr < 1 ? 'is-warn' : '')
      + kvCell('涨停', fmtPx(q.limit_up), 'is-up') + kvCell('跌停', fmtPx(q.limit_down), 'is-down')
      + kvCell('流通市值', fmtYi(f.float_mcap), '') + kvCell('PE-TTM', isNum(f.pe_ttm) ? Number(f.pe_ttm).toFixed(1) : '—', '')
      + kvCell('今日主力', fmtNet(f.main_net_today), toneCls(f.main_net_today))
      + kvCell('单季净利同比', p0 && isNum(p0.yoy_net) ? fmtPct(p0.yoy_net) : '—', p0 ? toneCls(p0.yoy_net) : '') + '</div>';
    containerEl.innerHTML = `${boardSec}${scoreSec}<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>核心行情与基本面</span><span style="display:inline-flex;gap:4px"><button type="button" class="klv2-mini-btn" data-ov-tab="quote">盘口</button><button type="button" class="klv2-mini-btn" data-ov-tab="f10">F10</button></span></div>${kvHtml}</div>`;
  }

  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    const code = currentCode();
    if (!code) { lastCode = ''; paint(); return Promise.resolve(null); }
    if (code !== lastCode) { lastCode = code; Object.assign(stateMap, { boards: boardsCache[code] || null, score: null, quote: null, f10: null }); paint(); }
    const my = ++seq, isStk = isStockCode(code), isTi = isTiIndex(code), jobs = [];
    const run = (p, onOk) => jobs.push(p.then((d) => { if (!unmounted && my === seq) onOk(d); }).catch(() => {}));
    if (!stateMap.boards && dataCache?.getCandle) run(dataCache.getCandle(code, 'd', { limit: 5, includeMf: false, scope: SCOPE }), (d) => { if (d?.boards) { boardsCache[code] = d.boards; stateMap.boards = d.boards; paint(); } });
    if (isStk && dataCache?.getScore) run(dataCache.getScore(code, { force: !!force, scope: SCOPE }), (res) => { stateMap.score = buildScoreModel(code, res); paint(); });
    if (!isTi && dataCache?.getQuote5) run(dataCache.getQuote5(code, { force: !!force, scope: SCOPE }), (d) => { if (d) { stateMap.quote = d; paint(); } });
    if (isStk && dataCache?.getF10) run(dataCache.getF10(code, { force: !!force, scope: SCOPE }), (d) => { if (d) { stateMap.f10 = d; paint(); } });
    return Promise.all(jobs);
  }

  const onClick = (ev) => {
    const t = ev.target?.closest ? ev.target : null; if (!t) return;
    const tb = t.closest('[data-ov-tab]');
    if (tb && typeof cbs.onSwitchTab === 'function') { ev.stopPropagation(); cbs.onSwitchTab(tb.dataset.ovTab); return; }
    const bc = t.closest('[data-bcode]');
    if (bc) { ev.stopPropagation(); (typeof cbs.onOpenSector === 'function' ? cbs.onOpenSector : (c, n) => dispatchOpenSector(doc, c, n))(bc.dataset.bcode, bc.dataset.bname || ''); }
  };
  containerEl.addEventListener('click', onClick);
  const unsub = store?.on ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], () => {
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
      const next = Object.assign({}, liveQuoteCache[c]);
      ['last', 'change_pct', 'pre_close', 'turnover'].forEach((k) => { if (isNum(snap[k])) next[k] = Number(snap[k]); });
      liveQuoteCache[c] = next;
      if (c === currentCode() && isActive() && !stateMap.quote) paint();
    },
    unmount() { if (unmounted) return; unmounted = true; seq += 1; unsub(); containerEl.removeEventListener('click', onClick); dataCache?.abortScope?.(SCOPE); },
  };
}
