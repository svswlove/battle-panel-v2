/**
 * K线 v2 · 所属板块芯片条、信息密度渲染与分屏/抽屉「概览」四层体检面板（纯 ESM，零裸色值）。
 */
import { isStockCode, isTiIndex } from './store.js?v=0.9.72';
import { buildScoreModel } from './drawer_score.js?v=0.9.72';
import { buildOverviewModel, buildValuationCrossIndex, fmtHolders, fmtSignedYi, fmtYi } from './overview_model.js?v=0.9.72';
import { esc, fmt, fmtPct, num } from './theme.js?v=0.9.72';

const SCOPE = 'drawer_overview', BASE_CONC_MAX = 4;
const toneCls = (v) => { const n = num(v); return n == null ? '' : (n > 0 ? 'is-up' : (n < 0 ? 'is-down' : '')); };
const kvCell = (k, v, cls = '', tip = '', wide = false) => `<div class="klv2-rkv${wide ? ' is-wide' : ''}"${tip ? ` title="${esc(tip)}"` : ''}><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv${cls ? ` ${cls}` : ''}">${v}</span></div>`;
const pbarRow = (k, valTxt, pct, tip, valCls = '') => {
  const n = num(pct), p = n != null ? Math.max(0, Math.min(100, n)) : 0, alpha = n != null ? (0.12 + (p / 100) * 0.48) : 0;
  return `<div class="klv2-pbar-row" title="${esc(tip || k)}"><span class="klv2-rk" style="width:52px">${esc(k)}</span><span class="klv2-rv${valCls ? ` ${valCls}` : ''}" style="width:46px;text-align:right">${valTxt}</span><span class="klv2-pbar" title="${esc(n != null ? `历史分位 ${n.toFixed(1)}%（越低越便宜）` : '历史分位 —')}"><i style="width:${p.toFixed(1)}%;opacity:${alpha.toFixed(2)}"></i></span><span class="klv2-rk" style="width:38px;text-align:right">${n != null ? `${n.toFixed(1)}%` : '—'}</span></div>`;
};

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

export function renderOverviewHtml(vm, boards, scoreModel, opts) {
  const b = (boards && typeof boards === 'object') ? boards : {}, { ind2, ind3, conc } = extractBoards(b);
  const expConc = !!opts?.conceptsExpanded, visConc = expConc ? conc : conc.slice(0, BASE_CONC_MAX), moreN = Math.max(0, conc.length - visConc.length);
  const id = vm.identity, mk = vm.market, vl = vm.valuation, fd = vm.fundamentals, ch = vm.chips, rk = vm.risk;
  const pitBanner = vm.isReplay ? '<div class="klv2-ov-pit" title="回放态已封存实时F10、大霄与PEG最新快照，仅展示回放时点前已披露口径">回放防未来 · 已封存实时F10与估值印章</div>' : '';

  // 1. 身份画像 · 板块与真流通盘
  const bChips = [
    ...(!vm.isReplay ? [trueClusterChipHtml(b)] : []),
    ...ind2.map((x) => chipHtml(x, 'is-ind', '')),
    ...ind3.map((x) => chipHtml(x, 'is-ind3', '')),
    ...id.broadIndices.map((bi) => `<span class="klv2-tag mut" title="所属宽基指数">${esc(bi)}</span>`),
    ...visConc.map((x) => chipHtml(x, '', '')),
  ].filter(Boolean);
  const moreBtn = moreN > 0
    ? `<button type="button" class="klv2-ov-more" data-ov-more="1" title="${esc(conc.map((x) => x.name).join(' · '))}">+${moreN}概念</button>`
    : (expConc && conc.length > BASE_CONC_MAX ? '<button type="button" class="klv2-ov-more" data-ov-more="1">收起</button>' : '');
  const pTone = toneCls(mk.changePct);
  const quoteBar = `<div class="klv2-ov-quote"><span class="klv2-quote"><span class="klv2-ov-px ${pTone}">${fmt(mk.last)}</span><span class="klv2-chg ${pTone}">${fmtPct(mk.changePct)}</span></span>${(mk.limitUp != null || mk.limitDown != null) ? `<span class="klv2-ov-lim"><span>涨停 <b class="is-up">${fmt(mk.limitUp)}</b></span><span>跌停 <b class="is-down">${fmt(mk.limitDown)}</b></span></span>` : ''}</div>`;

  const hasFree = mk.freeFloatMcap != null && mk.freeFloatMcap > 0;
  const fCapLabel = hasFree ? '自由流通' : '流通市值';
  const fCapVal = hasFree ? fmtYi(mk.freeFloatMcap) : fmtYi(mk.floatMcap);
  const fCapTip = hasFree
    ? `自由流通市值 ${fmtYi(mk.freeFloatMcap)}${mk.freeRatioPct != null ? `（占流通盘 ${mk.freeRatioPct.toFixed(0)}%）` : ''} ｜ 名义流通市值 ${fmtYi(mk.floatMcap)}`
    : '流通市值（亿元）';
  const hasRealTurn = mk.realTurnover != null;
  const turnLabel = hasRealTurn ? '真实换手' : '换手率';
  const turnVal = hasRealTurn ? `${mk.realTurnover.toFixed(2)}%` : (mk.turnover != null ? `${mk.turnover.toFixed(2)}%` : '—');
  const turnTip = hasRealTurn ? `自由流通真实换手 ${mk.realTurnover.toFixed(2)}%${mk.turnover != null ? ` ｜ 名义流通换手 ${mk.turnover.toFixed(2)}%` : ''}` : '当日换手率';

  const mktKvs = [];
  if (vm.isStk) mktKvs.push([`总市值`, fmtYi(mk.totalMcap), '', '总市值（亿元）'], [fCapLabel, fCapVal, '', fCapTip]);
  mktKvs.push([turnLabel, turnVal, '', turnTip], ['量比', mk.volRatio != null ? mk.volRatio.toFixed(2) : '—', mk.volRatio != null && mk.volRatio < 1 ? 'is-warn' : '', '分时量比']);
  if (vm.isStk && !vm.isReplay) {
    mktKvs.push(['今日主力', fmtSignedYi(mk.mainNetToday), toneCls(mk.mainNetToday), `当日主力净额${mk.mainRatioToday != null ? `（净占比 ${fmtPct(mk.mainRatioToday)}）` : ''}${mk.mainNet5d != null ? ` ｜ 5日主力 ${fmtSignedYi(mk.mainNet5d)}` : ''}`]);
    if (mk.rzBalance != null && mk.rzBalance > 0) {
      const arrow = mk.rzDiff > 0 ? '<b class="is-up"> ↑</b>' : (mk.rzDiff < 0 ? '<b class="is-down"> ↓</b>' : '');
      mktKvs.push(['融资余额', fmtYi(mk.rzBalance) + arrow, '', `最新融资余额 ${fmtYi(mk.rzBalance)}${mk.rzNetBuy != null ? ` · 融资净买入 ${fmtSignedYi(mk.rzNetBuy)}` : ''}`]);
    } else {
      mktKvs.push(['5日主力', fmtSignedYi(mk.mainNet5d), toneCls(mk.mainNet5d), '近5日主力净额合计']);
    }
  }
  const sec1 = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span class="klv2-ov-meta"><span>身份与盘子</span>${id.region ? `<span class="klv2-tag mut">${esc(id.region)}</span>` : ''}</span><span class="klv2-ov-meta">${!vm.isTi ? '<button type="button" class="klv2-mini-btn" data-ov-tab="quote">盘口 ›</button>' : ''}${vm.isStk ? '<button type="button" class="klv2-mini-btn" data-ov-tab="f10">F10 ›</button>' : ''}</span></div>${id.positioning ? `<div class="klv2-ov-pos" title="${esc(id.posTip || id.positioning)}">${esc(id.positioning)}</div>` : ''}${(bChips.length || moreBtn) ? `<div class="klv2-sc-tags">${bChips.join('')}${moreBtn}</div>` : ''}${quoteBar}<div class="klv2-rkvs">${mktKvs.map(([k, v, c, t]) => kvCell(k, v, c, t)).join('')}</div></div>`;

  // 2. 估值水位 · 大霄 × PEG 双体系印章（个股专属）
  let sec2 = '';
  if (vm.isStk) {
    const stamps = [
      vl.daxiaoBadge && `<span class="klv2-tag ${esc(vl.daxiaoBadge.cls)}" title="${esc(vl.daxiaoBadge.tip)}">${esc(vl.daxiaoBadge.badge)}</span>`,
      vl.pegBadge && `<span class="klv2-tag ${esc(vl.pegBadge.cls)}" title="${esc(vl.pegBadge.tip)}">${esc(vl.pegBadge.badge)}</span>`,
    ].filter(Boolean);
    const peTxt = vl.isLoss ? '亏损' : (vl.peVal != null ? vl.peVal.toFixed(1) : '—');
    const pbTxt = vl.pbVal != null ? vl.pbVal.toFixed(2) : '—';
    const divTxt = vl.divYield != null ? `${vl.divYield.toFixed(2)}%` : '—';
    const divCls = vl.divYield != null && vl.divYield >= 3 ? 'is-up' : '';
    const valKvs = [['股息率TTM', esc(divTxt), divCls, vl.divPlan ? `TTM股息率 ｜ 最新分红：${vl.divPlan}` : '滚动12个月现金股息率']];
    if (!vm.isReplay) valKvs.push(['一致预期', esc(vl.forecastTxt), '', '机构预测年度每股收益（EPS）与覆盖机构家数']);
    sec2 = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>估值水位与双印章</span>${vm.histDate && !vm.isReplay ? '<span class="klv2-rk">最新截面</span>' : ''}</div>${stamps.length ? `<div class="klv2-ov-stamps">${stamps.join('')}</div>` : ''}${pbarRow('PE(TTM)', esc(peTxt), vl.pePct, '滚动市盈率 PE(TTM) 与历史分位', vl.isLoss ? 'is-warn' : '')}${!vm.isReplay || vl.pbVal != null ? pbarRow('PB(MRQ)', esc(pbTxt), vl.pbPct, '市净率 PB(MRQ) 与历史分位') : ''}<div class="klv2-rkvs">${valKvs.map(([k, v, c, t]) => kvCell(k, v, c, t)).join('')}</div></div>`;
  }

  // 3. 业绩成色与机构筹码（个股专属）
  let sec3 = '';
  if (vm.isStk) {
    const roeCls = fd.roe == null ? '' : (fd.roe >= 15 ? 'is-up' : (fd.roe < 0 ? 'is-down' : ''));
    const finKvs = [
      [fd.revLabel, esc(fmtPct(fd.revYoy)), toneCls(fd.revYoy), `${fd.repDate || '最新期'} ${fd.revLabel}`],
      [fd.deductLabel, esc(fmtPct(fd.deductYoy)), toneCls(fd.deductYoy), `${fd.repDate || '最新期'} ${fd.deductLabel}`],
      ['ROE', fd.roe != null ? `${fd.roe.toFixed(1)}%` : '—', roeCls, '净资产收益率 ROE'],
      ['销售毛利', fd.grossMargin != null ? `${fd.grossMargin.toFixed(1)}%` : '—', '', '销售毛利率'],
    ];
    if (!vm.isReplay) {
      const hChgCls = ch.holdersChg == null ? '' : (ch.holdersChg <= -5 ? 'is-up' : (ch.holdersChg >= 10 ? 'is-down' : ''));
      const hVal = esc(fmtHolders(ch.holdersCnt)) + (ch.holdersChg != null ? ` <span class="${hChgCls}">${esc(fmtPct(ch.holdersChg))}</span>` : '');
      const hTip = `股东户数 (${ch.holderDate || '最新期'})${ch.holdersChg != null ? ` · 较上期 ${fmtPct(ch.holdersChg)}（户数减少代表筹码集中）` : ''}${ch.avgHold != null ? ` · 户均 ${Math.round(ch.avgHold)}股` : ''}`;
      const ins = ch.inst;
      const insTxt = ins ? ([ins.count != null ? `${ins.count}家` : '', ins.float_pct != null ? `${ins.float_pct.toFixed(1)}%` : ''].filter(Boolean).join(' · ') || '—') : '—';
      const insTip = ins ? `${ins.date || '最新报告期'} 机构持仓 ${ins.count ?? '—'} 家（较上期 ${ins.count_chg != null ? (ins.count_chg > 0 ? `+${ins.count_chg}` : ins.count_chg) : '—'} 家），占流通盘 ${ins.float_pct != null ? `${ins.float_pct.toFixed(2)}%` : '—'}` : '最新报告期机构持仓家数与占流通比例';
      finKvs.push(['股东户数', hVal, '', hTip], ['机构持仓', esc(insTxt), '', insTip]);
    }
    const chipPills = [
      ch.holdersBadge && `<span class="klv2-tag ${ch.holdersBadge === '集中' ? 'good' : 'warn'}" title="最新一期股东户数变化幅度">筹码${esc(ch.holdersBadge)}</span>`,
      ...ch.smartTags.map((t) => `<span class="klv2-tag ${esc(t.cls || 'mut')}"${t.tip ? ` title="${esc(t.tip)}"` : ''}>${esc(t.txt)}</span>`),
      ...ch.positives.map((p) => `<span class="klv2-tag good" title="${esc(p.tip)}">${esc(p.txt)}</span>`),
    ].filter(Boolean);
    const repRight = fd.repTag ? `${vm.isReplay ? '已披露 ' : ''}${fd.repTag}` : '';
    sec3 = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>业绩成色与机构筹码</span><span class="klv2-rk">${esc(repRight)}</span></div><div class="klv2-rkvs">${finKvs.map(([k, v, c, t]) => kvCell(k, v, c, t)).join('')}</div>${chipPills.length ? `<div class="klv2-sc-tags">${chipPills.join('')}</div>` : ''}</div>`;
  }

  // 4. 1R 排雷红黄灯 + v6 技术体检联动
  let sec4 = '';
  const m = (!vm.isReplay && scoreModel) ? scoreModel : null;
  if (vm.isStk || m) {
    const riskPills = rk.risks.map((r) => `<span class="klv2-tag ${esc(r.cls)}" title="${esc(r.tip || r.txt)}">${esc(r.txt)}</span>`);
    if (rk.maeBadge) riskPills.push(`<span class="klv2-tag ${esc(rk.maeBadge.cls)}" title="${esc(rk.maeBadge.tip)}">${esc(rk.maeBadge.txt)}</span>`);
    const riskBlock = vm.isReplay
      ? ''
      : (rk.risks.length
        ? `<div class="klv2-sc-tags">${riskPills.join('')}</div>`
        : (vm.f10Loaded
          ? `<div class="klv2-ov-ok" title="${esc(rk.nextUnlockHint ? `近90天无限售解禁；远期解禁：${rk.nextUnlockHint}` : '近90天无限售解禁、无在途减持计划、无高负债负现金流硬伤')}">✓ 近期无解禁 / 在途减持 / 现金流硬伤</div>${rk.maeBadge ? `<div class="klv2-sc-tags"><span class="klv2-tag ${esc(rk.maeBadge.cls)}" title="${esc(rk.maeBadge.tip)}">${esc(rk.maeBadge.txt)}</span></div>` : ''}`
          : (rk.maeBadge ? `<div class="klv2-sc-tags">${riskPills.join('')}</div>` : '')));
    const scBlock = m
      ? `<div style="display:flex;align-items:baseline;gap:7px;flex-wrap:wrap"><span class="klv2-rk">v6</span><span class="klv2-sc-val" style="font-size:1.05rem">${esc(m.score)}</span>${m.grade ? `<span class="klv2-grade ${esc(`g-${m.grade}`)}">${esc(m.grade)}</span>` : ''}${m.rank != null ? `<span class="klv2-rk">全A #${m.rank}</span>` : ''}${m.mainlineBadge ? `<span class="klv2-tag ${esc(m.mainlineTone || 'core')}" title="${esc(`${m.sectorName || '主属行业'} · ${m.mainlineBadge}`)}">${esc(m.mainlineBadge)}</span>` : ''}${m.assocMainline ? `<span class="klv2-tag ${esc(m.assocMainline.cls || 'core')}" title="${esc(`关联主线：${m.assocMainline.text}`)}">${esc(m.assocMainline.chipText)}</span>` : ''}</div>${m.tags?.length ? `<div class="klv2-sc-tags">${m.tags.slice(0, 4).map((tg) => `<span class="klv2-tag ${esc(tg.cls || 'mut')}">${esc(tg.txt)}</span>`).join('')}</div>` : ''}`
      : (!vm.isReplay && vm.isStk ? '<div class="klv2-rk">v6 日频体检待加载或未覆盖</div>' : '');
    if (riskBlock || scBlock) {
      sec4 = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>1R 排雷与 v6 体检</span>${!vm.isReplay && vm.isStk ? '<button type="button" class="klv2-mini-btn" data-ov-tab="score">体检 ›</button>' : ''}</div>${riskBlock}${scBlock}</div>`;
    }
  }
  return `${pitBanner}${sec1}${sec2}${sec3}${sec4}`;
}

export function mountOverviewPanel(containerEl, store, dataCache, callbacks) {
  const doc = containerEl?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  if (!doc || !containerEl) return { refresh: () => Promise.resolve(null), setBoards: () => {}, setLiveQuote: () => {}, unmount: () => {} };
  const cbs = callbacks || {}, CACHE_MAX = 64, boardsCache = new Map(), liveQuoteCache = new Map();
  const stateMap = { boards: null, score: null, quote: null, f10: null, ovExt: null, cross: null };
  let seq = 0, lastCode = '', lastScope = '', conceptsExpanded = false, unmounted = false;
  const cacheGet = (m, k) => { if (!m.has(k)) return undefined; const v = m.get(k); m.delete(k); m.set(k, v); return v; };
  const cacheSet = (m, k, v) => { if (m.has(k)) m.delete(k); m.set(k, v); while (m.size > CACHE_MAX) m.delete(m.keys().next().value); };
  const isReplayNow = () => !!doc?.defaultView?.__v2SimShell?.isReplay?.();
  const curScope = () => { const sh = doc?.defaultView?.__v2SimShell; if (!sh?.isReplay?.()) return 'live'; const s = sh.getSession?.(); return `r:${s?.session_id || ''}:${s?.as_of_date || ''}:${s?.reveal ? 1 : 0}`; };
  const syncScope = () => { const sc = curScope(); if (sc !== lastScope) { lastScope = sc; boardsCache.clear(); liveQuoteCache.clear(); Object.assign(stateMap, { boards: null, score: null, quote: null, f10: null, ovExt: null }); if (sc !== 'live') stateMap.cross = null; } };
  const stNow = () => store?.get?.() || {}, currentCode = () => String(stNow().code || '').trim().toUpperCase();
  const isActive = () => { const s = stNow(); return !!(s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'overview'); };

  function paint() {
    if (unmounted) return;
    syncScope();
    const st = stNow(), code = currentCode();
    if (!code) { containerEl.innerHTML = '<div class="klv2-empty">未选择标的</div>'; return; }
    const replay = isReplayNow(), b = stateMap.boards || cacheGet(boardsCache, code) || {};
    const vm = buildOverviewModel({
      code, name: st.name || code, boards: b, score: stateMap.score, quote: stateMap.quote,
      fallbackQuote: cacheGet(liveQuoteCache, code) || null, f10: stateMap.f10, ovExt: stateMap.ovExt,
      cross: replay ? null : stateMap.cross, isReplay: replay, histDate: st.intradayDate || '',
    });
    containerEl.innerHTML = renderOverviewHtml(vm, b, stateMap.score, { conceptsExpanded });
  }

  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    syncScope();
    const code = currentCode(); if (!code) { lastCode = ''; paint(); return Promise.resolve(null); }
    if (code !== lastCode) { lastCode = code; conceptsExpanded = false; Object.assign(stateMap, { boards: cacheGet(boardsCache, code) || null, score: null, quote: null, f10: null, ovExt: null }); paint(); }
    const my = ++seq, isStk = isStockCode(code), isTi = isTiIndex(code), replay = isReplayNow(), jobs = [];
    const run = (p, ok) => jobs.push(p.then((d) => { if (!unmounted && my === seq && currentCode() === code) ok(d); }).catch(() => {}));
    if (!stateMap.boards && dataCache?.getCandle) {
      const st = stNow(), chipsOn = !!st?.settings?.tools?.chips && !st?.isTi && !st?.isMarketIndex;
      run(dataCache.getCandle(code, 'd', { limit: chipsOn ? 480 : 240, includeMf: false, includeChipsMeta: chipsOn }), (d) => { if (d?.boards) { cacheSet(boardsCache, code, d.boards); stateMap.boards = d.boards; paint(); } });
    }
    if (isStk && !replay && dataCache?.getScore) run(dataCache.getScore(code, { force: !!force, scope: SCOPE }), (res) => { stateMap.score = buildScoreModel(code, res); paint(); });
    if (!isTi && dataCache?.getQuote5) run(dataCache.getQuote5(code, { force: !!force, scope: SCOPE }), (d) => { if (d) { stateMap.quote = d; paint(); } });
    if (isStk && !replay && dataCache?.getF10) run(dataCache.getF10(code, { force: !!force, scope: SCOPE }), (d) => { if (d) { stateMap.f10 = d; paint(); } });
    if (isStk && dataCache?.getOverview) run(dataCache.getOverview(code, { force: !!force, scope: SCOPE, simScope: lastScope || curScope() }), (d) => { if (d) { stateMap.ovExt = d; paint(); } });
    if (isStk && !replay && (!stateMap.cross || force) && dataCache?.getValuationCross) {
      jobs.push(dataCache.getValuationCross({ force: !!force, scope: SCOPE }).then((raw) => {
        if (!unmounted && raw && !isReplayNow()) { stateMap.cross = buildValuationCrossIndex(raw.daxiao, raw.valuation); if (my === seq && currentCode() === code) paint(); }
      }).catch(() => {}));
    }
    return Promise.all(jobs);
  }

  const onClick = (ev) => {
    const t = ev.target?.closest ? ev.target : null; if (!t) return;
    if (t.closest('[data-ov-more]')) { ev.stopPropagation(); conceptsExpanded = !conceptsExpanded; paint(); return; }
    const tb = t.closest('[data-ov-tab]'); if (tb && typeof cbs.onSwitchTab === 'function') { ev.stopPropagation(); cbs.onSwitchTab(tb.dataset.ovTab); return; }
    const bc = t.closest('[data-bcode]'); if (bc) { ev.stopPropagation(); (typeof cbs.onOpenSector === 'function' ? cbs.onOpenSector : (c, n) => dispatchOpenSector(doc, c, n))(bc.dataset.bcode, bc.dataset.bname || ''); }
  };
  containerEl.addEventListener('click', onClick);
  const unsub = store?.on ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab', 'intradayDate'], () => { if (!isActive()) dataCache?.abortScope?.(SCOPE); else load(false); }) : () => {};
  load(false);
  return {
    refresh: (force) => load(!!force),
    setBoards(code, boards) { if (unmounted) return; syncScope(); const c = String(code || '').trim().toUpperCase(); if (!c || !boards) return; cacheSet(boardsCache, c, boards); if (c === currentCode()) { stateMap.boards = boards; if (isActive()) paint(); } },
    setLiveQuote(code, snap) { if (unmounted) return; syncScope(); const c = String(code || '').trim().toUpperCase(); if (!c || !snap || typeof snap !== 'object') return; const next = { ...(cacheGet(liveQuoteCache, c) || {}) }; ['last', 'change_pct', 'pre_close', 'turnover'].forEach((k) => { const v = num(snap[k]); if (v != null) next[k] = v; }); cacheSet(liveQuoteCache, c, next); if (c === currentCode() && isActive()) paint(); },
    unmount() { if (unmounted) return; unmounted = true; seq += 1; unsub(); containerEl.removeEventListener('click', onClick); dataCache?.abortScope?.(SCOPE); },
  };
}
