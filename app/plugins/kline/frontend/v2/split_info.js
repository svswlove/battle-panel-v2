/**
 * K线 v2 · 所属板块芯片条、信息密度渲染与分屏/抽屉「概览」面板（纯 ESM，零裸色值）。
 */
import { amtLimitPct, isStockCode, isTiIndex } from './store.js?v=0.9.72';
import { buildScoreModel } from './drawer_score.js?v=0.9.72';
import { esc, fmt, fmtPct, num } from './theme.js?v=0.9.72';

const SCOPE = 'drawer_overview';
const fmtYi = (v) => { const n = num(v); return !(n > 0) ? '—' : `${(n / 1e8 >= 100 ? (n / 1e8).toFixed(1) : (n / 1e8).toFixed(2))}亿`; };
const fmtNet = (v) => { const n = num(v); return n == null ? '—' : `${n > 0 ? '+' : ''}${(n / 1e8).toFixed(2)}亿`; };
const toneCls = (v) => { const n = num(v); return n == null ? '' : (n > 0 ? 'is-up' : (n < 0 ? 'is-down' : '')); };
const kvCell = (k, v, cls = '') => `<div class="klv2-rkv"><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv${cls ? ` ${cls}` : ''}">${v}</span></div>`;

export function dispatchOpenSector(doc, code, name) {
  const d = doc || (typeof document !== 'undefined' ? document : null), c = String(code || '').trim();
  if (!d || !c || typeof CustomEvent !== 'function') return false;
  d.dispatchEvent(new CustomEvent('panel:open-sector', { detail: { code: c, name: String(name || c) }, cancelable: true })); return true;
}
const normItems = (detailArr, nameArr) => (Array.isArray(detailArr) && detailArr.length
  ? detailArr.filter((x) => x?.name).map((x) => ({ name: String(x.name), code: String(x.code || '') }))
  : (Array.isArray(nameArr) ? nameArr.filter(Boolean).map((n) => ({ name: String(n), code: '' })) : []));
const extractBoards = (b) => ({ ind2: normItems(b.industry_detail, b.industry), ind3: normItems(b.industry3_detail, b.industry3), conc: normItems(b.concept_detail, b.concepts) });
const chipHtml = (it, cls, prefix) => `<button type="button" class="klv2-bchip${cls ? ` ${cls}` : ''}"${it.code ? ` data-bcode="${esc(it.code)}" data-bname="${esc(it.name)}" data-ctx="sector" data-code="${esc(it.code)}" data-name="${esc(it.name)}" title="左键查看 ${esc(it.name)} 板块详情 · 右键更多操作"` : ''}>${prefix ? `<span>${esc(prefix)}</span>` : ''}${esc(it.name)}</button>`;

function trueClusterChipHtml(b) {
  const tc = (b?.true_cluster && typeof b.true_cluster === 'object' && b.true_cluster.name) ? b.true_cluster : null; if (!tc) return '';
  const drv = tc.driver_name ? ` · 联动龙头 ${tc.driver_name}(${tc.driver_r ?? '—'})` : '';
  const tip = `${tc.is_implicit ? '跨行业隐性认领主线' : '市场定价真实主线簇'}：${tc.name}（20日相关 ${tc.ew20 ?? '—'} · 60日 ${tc.c60 ?? '—'} · 同向命中 ${tc.cohit ?? '—'}${drv}）· 左键看板块详情 · 右键更多操作`;
  return `<button type="button" class="klv2-bchip is-ind" data-bcode="${esc(tc.code || '')}" data-bname="${esc(tc.name)}"${tc.code ? ` data-ctx="sector" data-code="${esc(tc.code)}" data-name="${esc(tc.name)}"` : ''} title="${esc(tip)}"><span>${esc(tc.is_implicit ? '隐性·' : '实跟·')}</span>${esc(tc.name)}</button>`;
}

export function renderBoardStrip(el, boards, scoreModel, density, opts) {
  if (!el) return;
  const dens = density || 'standard';
  if (dens === 'minimal') { el.hidden = true; el.innerHTML = ''; return; }
  const b = (boards && typeof boards === 'object') ? boards : {}, { ind2, ind3, conc } = extractBoards(b);
  const expanded = el.dataset.expanded === '1', baseMax = dens === 'rich' ? 8 : 2, maxConc = expanded ? conc.length : baseMax;
  const chips = [trueClusterChipHtml(b), ...ind2.map((it) => chipHtml(it, 'is-ind', ''))].filter(Boolean);
  if (scoreModel && (scoreModel.mainlineBadge || scoreModel.secRank != null)) {
    const ml = [scoreModel.mainlineBadge, scoreModel.secRank != null ? `#${scoreModel.secRank}` : ''].filter(Boolean).join(' ');
    const tagCls = scoreModel.hasBad ? 'bad' : (scoreModel.mainlineBadge ? (scoreModel.mainlineTone || 'core') : 'mut');
    const tip = [scoreModel.sectorName ? `主属行业：${scoreModel.sectorName}${scoreModel.mainlineBadge ? ` · ${scoreModel.mainlineBadge}` : '（非主线）'}${scoreModel.sectorMainlineLabel ? `（${scoreModel.sectorMainlineLabel}）` : ''}` : '', scoreModel.secRank != null ? `行业内核心分排名 #${scoreModel.secRank}` : '', scoreModel.bestHint ? `关联最强：${scoreModel.bestHint}` : ''].filter(Boolean).join(' · ');
    if (ml) chips.push(`<span class="klv2-tag ${esc(tagCls)}"${tip ? ` title="${esc(tip)}"` : ''}>${esc(ml)}</span>`);
  }
  ind3.forEach((it) => chips.push(chipHtml(it, 'is-ind3', '')));
  if (scoreModel?.assocMainline) {
    const am = scoreModel.assocMainline, amTip = `关联主线：${am.name} · ${am.badge}${am.label ? `（${am.label}）` : ''} · 左键查看板块详情 · 右键更多操作`;
    chips.push(am.code ? `<button type="button" class="klv2-bchip is-assoc" data-bcode="${esc(am.code)}" data-bname="${esc(am.name)}" data-ctx="sector" data-code="${esc(am.code)}" data-name="${esc(am.name)}" title="${esc(amTip)}">${esc(am.chipText)}</button>` : `<span class="klv2-tag ${esc(am.cls || 'core')}" title="${esc(amTip)}">${esc(am.chipText)}</span>`);
  }
  conc.slice(0, maxConc).forEach((it) => chips.push(chipHtml(it, '', '')));
  if (conc.length > maxConc) chips.push(`<button type="button" class="klv2-bchip" data-bmore="1" title="${esc(conc.map((x) => x.name).join(' · '))}">+${conc.length - maxConc}</button>`);
  else if (expanded && conc.length > baseMax) chips.push('<button type="button" class="klv2-bchip" data-bmore="1">收起</button>');
  if (dens === 'rich' && Array.isArray(scoreModel?.tags)) scoreModel.tags.slice(0, 3).forEach((tg) => chips.push(`<span class="klv2-tag ${esc(tg.cls || 'mut')}">${esc(tg.txt)}</span>`));
  if (dens === 'rich' && opts?.meta) chips.push(`<span class="klv2-bchip">${esc(opts.meta)}</span>`);
  el.innerHTML = chips.join(''); el.hidden = !chips.length;
}

export function mountOverviewPanel(containerEl, store, dataCache, callbacks) {
  if (typeof document === 'undefined' || !containerEl) return { refresh: () => Promise.resolve(null), setBoards: () => {}, setLiveQuote: () => {}, unmount: () => {} };
  const cbs = callbacks || {}, doc = containerEl.ownerDocument || document, CACHE_MAX = 64, boardsCache = new Map(), liveQuoteCache = new Map();
  const stateMap = { boards: null, score: null, quote: null, f10: null };
  let seq = 0, lastCode = '', lastScope = '', unmounted = false;
  const cacheGet = (m, k) => { if (!m.has(k)) return undefined; const v = m.get(k); m.delete(k); m.set(k, v); return v; };
  const cacheSet = (m, k, v) => { if (m.has(k)) m.delete(k); m.set(k, v); while (m.size > CACHE_MAX) m.delete(m.keys().next().value); };
  const curScope = () => { const sh = doc?.defaultView?.__v2SimShell; if (!sh?.isReplay?.()) return 'live'; const s = sh.getSession?.(); return `r:${s?.session_id || ''}:${s?.as_of_date || ''}:${s?.reveal ? 1 : 0}`; };
  const syncScope = () => { const sc = curScope(); if (sc !== lastScope) { lastScope = sc; boardsCache.clear(); liveQuoteCache.clear(); stateMap.boards = null; stateMap.quote = null; stateMap.f10 = null; } };
  const stNow = () => store?.get?.() || {}, currentCode = () => String(stNow().code || '').trim().toUpperCase();
  const isActive = () => { const s = stNow(); return !!(s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'overview'); };

  function paint() {
    if (unmounted) return;
    syncScope();
    const code = currentCode(); if (!code) { containerEl.innerHTML = '<div class="klv2-empty">未选择标的</div>'; return; }
    const b = stateMap.boards || cacheGet(boardsCache, code) || {}, { ind2, ind3, conc } = extractBoards(b);
    const bChips = [trueClusterChipHtml(b), ...ind2.map((x) => chipHtml(x, 'is-ind', '')), ...ind3.map((x) => chipHtml(x, 'is-ind3', '')), ...conc.slice(0, 10).map((x) => chipHtml(x, '', ''))].filter(Boolean);
    const moreN = Math.max(0, conc.length - 10);
    const boardSec = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>所属板块与概念</span><span class="klv2-rk">${conc.length ? `${conc.length}概念` : ''}</span></div>${bChips.length ? `<div class="klv2-sc-tags">${bChips.join('')}${moreN ? `<span class="klv2-tag mut" title="${esc(conc.map((x) => x.name).join(' · '))}">+${moreN}</span>` : ''}</div>` : '<div class="klv2-rk">暂无板块归属数据</div>'}</div>`;
    const rb = (b.risk_badge && typeof b.risk_badge === 'object') ? b.risk_badge : null, mae50 = num(rb?.mae5_p50), mae80 = num(rb?.mae5_p80);
    const riskTags = [mae50 != null && `<span class="klv2-tag ${rb.mae_tier === '高' ? 'bad' : (rb.mae_tier === '中' ? 'warn' : 'mut')}" title="${esc(`历史K线孪生Top-30预测5日最大回撤：中位 ${mae50.toFixed(1)}% · 较差80%分位 ${mae80 != null ? `${mae80.toFixed(1)}%` : '—'}（仅作风控参考）`)}">5d回撤带 ${mae50.toFixed(1)}%</span>`].filter(Boolean);
    const m = stateMap.score;
    const scoreSec = m
      ? `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>v6 体检</span><button type="button" class="klv2-mini-btn" data-ov-tab="score">详情 ›</button></div><div style="display:flex;align-items:baseline;gap:8px"><span class="klv2-sc-val" style="font-size:1.1rem">${esc(m.score)}</span>${m.grade ? `<span class="klv2-grade ${esc(`g-${m.grade}`)}">${esc(m.grade)}</span>` : ''}${m.rank != null ? `<span class="klv2-rk">全市场 #${m.rank}</span>` : ''}${m.mainlineBadge ? `<span class="klv2-tag ${esc(m.mainlineTone || 'core')}" title="${esc(`${m.sectorName || '主属行业'} · ${m.mainlineBadge}`)}">${esc(m.mainlineBadge)}</span>` : ''}${m.assocMainline ? `<span class="klv2-tag ${esc(m.assocMainline.cls || 'core')}" title="${esc(`关联主线：${m.assocMainline.text}`)}">${esc(m.assocMainline.chipText)}</span>` : ''}</div>${(m.tags?.length || riskTags.length) ? `<div class="klv2-sc-tags">${(m.tags || []).slice(0, 5).map((tg) => `<span class="klv2-tag ${esc(tg.cls || 'mut')}">${esc(tg.txt)}</span>`).concat(riskTags).join('')}</div>` : ''}</div>`
      : (isStockCode(code) ? `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>v6 体检</span><button type="button" class="klv2-mini-btn" data-ov-tab="score">详情 ›</button></div>${riskTags.length ? `<div class="klv2-sc-tags">${riskTags.join('')}</div>` : '<div class="klv2-rk">暂无体检数据</div>'}</div>` : '');
    const qRaw = stateMap.quote || {}, fb = cacheGet(liveQuoteCache, code) || {}, pre = num(fb.pre_close), preOk = pre > 0 && isStockCode(code);
    const q = { last: num(qRaw.last) ?? fb.last, change_pct: num(qRaw.change_pct) ?? fb.change_pct, limit_up: num(qRaw.limit_up) ?? (preOk ? pre * (1 + amtLimitPct(code)) : null), limit_down: num(qRaw.limit_down) ?? (preOk ? pre * (1 - amtLimitPct(code)) : null), stats: { turnover: fb.turnover, ...(qRaw.stats || {}) } };
    const qs = q.stats || {}, f = stateMap.f10 || {}, p0 = f.perf_q?.periods?.[0] || null, vr = num(qs.vol_ratio), turn = num(qs.turnover), pe = num(f.pe_ttm);
    const kvs = [['现价', fmt(q.last), toneCls(q.change_pct)], ['涨跌', fmtPct(q.change_pct), toneCls(q.change_pct)], ['换手', turn != null ? `${turn.toFixed(2)}%` : '—'], ['量比', vr != null ? vr.toFixed(2) : '—', vr != null && vr < 1 ? 'is-warn' : ''], ['涨停', fmt(q.limit_up), 'is-up'], ['跌停', fmt(q.limit_down), 'is-down'], ['流通市值', fmtYi(f.float_mcap)], ['PE-TTM', pe != null ? pe.toFixed(1) : '—'], ['今日主力', fmtNet(f.main_net_today), toneCls(f.main_net_today)], ['单季净利同比', p0 && num(p0.yoy_net) != null ? fmtPct(p0.yoy_net) : '—', p0 ? toneCls(p0.yoy_net) : '']];
    containerEl.innerHTML = `${boardSec}${scoreSec}<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>核心行情与基本面</span><span style="display:inline-flex;gap:4px"><button type="button" class="klv2-mini-btn" data-ov-tab="quote">盘口</button><button type="button" class="klv2-mini-btn" data-ov-tab="f10">F10</button></span></div><div class="klv2-rkvs">${kvs.map(([k, v, c]) => kvCell(k, v, c)).join('')}</div></div>`;
  }
  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    syncScope();
    const code = currentCode(); if (!code) { lastCode = ''; paint(); return Promise.resolve(null); }
    if (code !== lastCode) { lastCode = code; Object.assign(stateMap, { boards: cacheGet(boardsCache, code) || null, score: null, quote: null, f10: null }); paint(); }
    const my = ++seq, isStk = isStockCode(code), isTi = isTiIndex(code), jobs = [], run = (p, ok) => jobs.push(p.then((d) => { if (!unmounted && my === seq) ok(d); }).catch(() => {}));
    if (!stateMap.boards && dataCache?.getCandle) {
      const st = store?.get?.(), chipsOn = !!st?.settings?.tools?.chips && !st?.isTi && !st?.isMarketIndex;
      run(dataCache.getCandle(code, 'd', { limit: chipsOn ? 480 : 240, includeMf: false, includeChipsMeta: chipsOn, scope: SCOPE }), (d) => { if (d?.boards) { cacheSet(boardsCache, code, d.boards); stateMap.boards = d.boards; paint(); } });
    }
    if (isStk && dataCache?.getScore) run(dataCache.getScore(code, { force: !!force, scope: SCOPE }), (res) => { stateMap.score = buildScoreModel(code, res); paint(); });
    if (!isTi && dataCache?.getQuote5) run(dataCache.getQuote5(code, { force: !!force, scope: SCOPE }), (d) => { if (d) { stateMap.quote = d; paint(); } });
    if (isStk && dataCache?.getF10) run(dataCache.getF10(code, { force: !!force, scope: SCOPE }), (d) => { if (d) { stateMap.f10 = d; paint(); } });
    return Promise.all(jobs);
  }
  const onClick = (ev) => {
    const t = ev.target?.closest ? ev.target : null; if (!t) return;
    const tb = t.closest('[data-ov-tab]'); if (tb && typeof cbs.onSwitchTab === 'function') { ev.stopPropagation(); cbs.onSwitchTab(tb.dataset.ovTab); return; }
    const bc = t.closest('[data-bcode]'); if (bc) { ev.stopPropagation(); (typeof cbs.onOpenSector === 'function' ? cbs.onOpenSector : (c, n) => dispatchOpenSector(doc, c, n))(bc.dataset.bcode, bc.dataset.bname || ''); }
  };
  containerEl.addEventListener('click', onClick);
  const unsub = store?.on ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], () => { if (!isActive()) dataCache?.abortScope?.(SCOPE); else load(false); }) : () => {};
  load(false);
  return {
    refresh: (force) => load(!!force),
    setBoards(code, boards) { if (unmounted) return; syncScope(); const c = String(code || '').trim().toUpperCase(); if (!c || !boards) return; cacheSet(boardsCache, c, boards); if (c === currentCode()) { stateMap.boards = boards; if (isActive()) paint(); } },
    setLiveQuote(code, snap) { if (unmounted) return; syncScope(); const c = String(code || '').trim().toUpperCase(); if (!c || !snap || typeof snap !== 'object') return; const next = { ...(cacheGet(liveQuoteCache, c) || {}) }; ['last', 'change_pct', 'pre_close', 'turnover'].forEach((k) => { const v = num(snap[k]); if (v != null) next[k] = v; }); cacheSet(liveQuoteCache, c, next); if (c === currentCode() && isActive() && !stateMap.quote) paint(); },
    unmount() { if (unmounted) return; unmounted = true; seq += 1; unsub(); containerEl.removeEventListener('click', onClick); dataCache?.abortScope?.(SCOPE); },
  };
}
