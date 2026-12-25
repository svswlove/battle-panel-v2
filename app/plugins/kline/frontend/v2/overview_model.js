/**
 * K线 v2 右侧「概览」四层决策模型、大霄×PEG 交叉印章索引与回放防未来隔离（纯 ESM，零 DOM 依赖，零裸色值）。
 */
import { amtLimitPct, isEtfCode, isGlobalIndex, isMarketIndex, isStockCode, isTiIndex } from './store.js?v=0.9.72';
import { fmt, fmtPct, num } from './theme.js?v=0.9.72';

const DX_SHORT = Object.freeze({ '极品好股': '极品', '优质好股': '优质', '一般好股': '一般', '谨慎观察': '观察', '回避': '回避' });
const DX_DIMS = Object.freeze([
  ['valuation', '估值'], ['roe', 'ROE'], ['profit', '盈利'], ['margin', '边际'], ['financial_health', '健康'],
  ['mine_risk', '排雷'], ['dividend', '分红'], ['stability', '稳定'], ['lowpoint', '低位'],
]);
const DONE_PLAN_RE = /完成|终止|届满|取消|停止|废止/;
const ST_NAME_RE = /(?:^|\s|\*)ST|退市|退$/i;

export const normCode6 = (c) => String(c ?? '').trim().toUpperCase().replace(/\..*$/, '');
export const fmtYi = (v) => { const n = num(v); if (!(n > 0)) return '—'; const y = n / 1e8; return y >= 10000 ? `${(y / 10000).toFixed(2)}万亿` : `${y >= 100 ? y.toFixed(1) : y.toFixed(2)}亿`; };
export const fmtSignedYi = (v) => { const n = num(v); return n == null ? '—' : `${n > 0 ? '+' : ''}${(n / 1e8).toFixed(2)}亿`; };
export const fmtHolders = (v) => { const n = num(v); if (!(n > 0)) return '—'; return n >= 10000 ? `${(n / 10000).toFixed(2)}万户` : `${Math.round(n)}户`; };
export const shortenText = (s, maxLen = 22) => { const t = String(s ?? '').trim(); return !t ? '' : (t.length <= maxLen ? t : `${t.slice(0, maxLen - 1)}…`); };
export const shortReportTag = (rq) => {
  const s = String(rq ?? '').replace(/\D/g, '');
  if (s.length < 6) return '';
  const yr = s.slice(2, 4), m = parseInt(s.slice(4, 6), 10), q = ({ 3: 1, 6: 2, 9: 3, 12: 4 })[m];
  return q ? `${yr}Q${q}` : `${yr}-${s.slice(4, 6)}`;
};

export function isF10PayloadSealed(d) {
  if (!d || typeof d !== 'object') return false;
  return Boolean(d.sim_sealed || d.sealed || (Array.isArray(d.errors) && d.errors.includes('sim_sealed')) || (typeof d.source === 'string' && d.source.includes('sim_sealed')));
}

export function buildValuationCrossIndex(dxDoc, valDoc) {
  const daxiaoBy6 = Object.create(null), pegBy6 = Object.create(null);
  if (dxDoc && typeof dxDoc === 'object' && dxDoc.ok !== false) {
    const b3Rows = Array.isArray(dxDoc.branch3?.rows) ? dxDoc.branch3.rows : [];
    const b4Rows = Array.isArray(dxDoc.branch4?.rows) ? dxDoc.branch4.rows : [];
    const b3Map = Object.create(null);
    b3Rows.forEach((r) => { const c = normCode6(r?.code); if (/^\d{6}$/.test(c)) b3Map[c] = r; });
    b4Rows.forEach((r) => {
      const c = normCode6(r?.code), sc = num(r?.score);
      if (!/^\d{6}$/.test(c) || sc == null) return;
      const gFull = r.partial ? '部分分' : String(r.grade || '观察'), gShort = r.partial ? '部分' : (DX_SHORT[r.grade] || gFull.slice(0, 2));
      const cls = !r.partial && (r.grade === '极品好股' || r.grade === '优质好股') ? 'good' : (!r.partial && r.grade === '一般好股' ? 'core' : 'warn');
      const raw = r.raw || {}, b3 = b3Map[c] || {}, div = num(raw.div ?? b3.div), pe = num(raw.pe ?? b3.pe), pb = num(raw.pb ?? b3.pb), roe = num(raw.roe);
      const dimsTxt = DX_DIMS.map(([k, lb]) => `${lb}${num(r.dims?.[k]) != null ? Number(r.dims[k]).toFixed(0) : '—'}`).join(' · ');
      daxiaoBy6[c] = {
        code: c, kind: 'b4', score: sc, div, cls,
        badge: `大霄 ${Math.round(sc)}分 · ${gShort}`,
        tip: [`大霄九维 ${sc.toFixed(1)}分 · ${gFull}${r.action ? `（${r.action}）` : ''}`, `股息 ${div != null ? `${div.toFixed(2)}%` : '—'} · PE ${pe != null ? pe.toFixed(1) : '—'} · PB ${pb != null ? pb.toFixed(2) : '—'}${roe != null ? ` · ROE ${roe.toFixed(1)}%` : ''}`, dimsTxt].join(' ｜ '),
      };
    });
    Object.keys(b3Map).forEach((c) => {
      if (daxiaoBy6[c]) return;
      const b3 = b3Map[c], div = num(b3.div), divTxt = div != null ? `息${div.toFixed(1)}%` : String(b3.baby || '防守池');
      daxiaoBy6[c] = {
        code: c, kind: 'b3', score: null, div, cls: 'core',
        badge: `大霄好股 · ${divTxt}`,
        tip: `大霄规则好股池 ｜ 股息率 ${div != null ? `${div.toFixed(2)}%` : '—'} · PE ${num(b3.pe) != null ? Number(b3.pe).toFixed(1) : '—'} · PB ${num(b3.pb) != null ? Number(b3.pb).toFixed(2) : '—'}`,
      };
    });
  }

  if (valDoc && typeof valDoc === 'object' && !valDoc.error) {
    const pool = Array.isArray(valDoc.pool) ? valDoc.pool : [], rev = valDoc.revision && typeof valDoc.revision === 'object' ? valDoc.revision : null;
    const thr = num(rev?.threshold) ?? 1.0, revMap = Object.create(null);
    const addRev = (arr, fbDir) => {
      (Array.isArray(arr) ? arr : []).forEach((it) => {
        const c = normCode6(it?.code); if (!/^\d{6}$/.test(c) || revMap[c]) return;
        const pct = num(it.chg_pct ?? it.raw_pct ?? it.neutral_pct);
        const dir = it.cls === 'up' || (pct != null && pct > thr) ? 'up' : (it.cls === 'down' || (pct != null && pct < -thr) ? 'down' : (fbDir || 'flat'));
        revMap[c] = { dir, label: dir === 'up' ? '预期上修' : (dir === 'down' ? '预期下修' : '预期持平'), pct };
      });
    };
    if (rev) { addRev(rev.items || rev.rows, null); addRev(rev.up_top, 'up'); addRev(rev.down_top, 'down'); addRev(rev.neutral?.revealed_list, null); addRev(rev.neutral?.camouflage_list, null); }
    const poolMap = Object.create(null);
    pool.forEach((r) => { const c = normCode6(r?.code); if (/^\d{6}$/.test(c)) poolMap[c] = r; });
    const codes = new Set([...Object.keys(poolMap), ...Object.keys(revMap)]);
    codes.forEach((c) => {
      const r = poolMap[c] || {}, rv = revMap[c] || null;
      const peg = num(r.peg), pegCagr = num(r.peg_cagr), peFwd = num(r.pe_fwd), gPct = num(r.g_pct), cagr = num(r.cagr_fwd2y_pct);
      if (peg == null && !rv && gPct == null && peFwd == null) return;
      const isNegG = gPct != null && gPct < 0, revDir = rv ? rv.dir : 'flat', isTrap = revDir === 'down';
      const revLabel = rv ? rv.label : (isNegG ? '预期负增' : (gPct != null ? `G${gPct > 0 ? '+' : ''}${gPct.toFixed(0)}%` : '待观测'));
      const pegTxt = peg != null ? `PEG ${peg.toFixed(2)}` : (peFwd != null ? `前PE ${peFwd.toFixed(1)}` : 'PEG —');
      const cls = isTrap ? 'bad' : (peg != null && peg <= 1 && revDir === 'up' ? 'good' : ((peg != null && peg <= 1.2) || revDir === 'up' ? 'core' : 'mut'));
      pegBy6[c] = {
        code: c, peg, peFwd, gPct, revDir, isTrap, cls,
        badge: `${isTrap ? '⚠ ' : ''}${pegTxt} · ${revLabel}`,
        tip: [
          `前向 ${pegTxt}${pegCagr != null ? `（2Y ${pegCagr.toFixed(2)}）` : ''}`,
          peFwd != null ? `前向PE ${peFwd.toFixed(1)}x` : '',
          gPct != null ? `预期G ${gPct > 0 ? '+' : ''}${gPct.toFixed(1)}%` : '',
          cagr != null ? `2Y复合 ${cagr > 0 ? '+' : ''}${cagr.toFixed(1)}%` : '',
          rv ? `${rv.label}${rv.pct != null ? ` ${rv.pct > 0 ? '+' : ''}${rv.pct.toFixed(2)}%` : ''}` : revLabel,
          num(r.analyst_count) != null ? `${Math.round(Number(r.analyst_count))}家机构` : '',
          isTrap ? '警惕盈利预期下修的价值陷阱' : '',
        ].filter(Boolean).join(' ｜ '),
      };
    });
  }
  return { daxiaoBy6, pegBy6 };
}

function isRecentDate(dateStr, maxDays = 180) {
  const s = String(dateStr ?? '').replace(/\D/g, '').slice(0, 8);
  if (s.length !== 8) return true;
  const t = new Date(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8)).getTime();
  return Number.isFinite(t) ? (Date.now() - t) <= maxDays * 86400000 : true;
}

export function buildOverviewModel(input) {
  const o = input || {}, code = String(o.code || '').trim().toUpperCase(), c6 = normCode6(code), name = String(o.name || '').trim();
  const isStk = isStockCode(code), isTi = isTiIndex(code), isIdx = isMarketIndex(code), isGlb = isGlobalIndex(code), isEtf = isEtfCode(code);
  const isReplay = Boolean(o.isReplay || o.ovExt?.sim_replay), histDate = String(o.histDate || '').trim();
  const f10Raw = (!isReplay && !isF10PayloadSealed(o.f10)) ? (o.f10 || {}) : {};
  const ov = (o.ovExt && typeof o.ovExt === 'object' && (!isReplay || o.ovExt.sim_replay)) ? o.ovExt : {};
  const qRaw = o.quote || {}, fb = o.fallbackQuote || {}, pre = num(qRaw.pre_close) ?? num(fb.pre_close), preOk = pre > 0 && isStk;
  const last = num(qRaw.last) ?? num(fb.last), changePct = num(qRaw.change_pct) ?? num(fb.change_pct);
  const limitUp = num(qRaw.limit_up) ?? (preOk ? pre * (1 + amtLimitPct(code)) : null);
  const limitDown = num(qRaw.limit_down) ?? (preOk ? pre * (1 - amtLimitPct(code)) : null);
  const qs = qRaw.stats || {}, volRatio = num(qs.vol_ratio), turnNom = num(qs.turnover) ?? num(fb.turnover), totalVolHands = num(qs.total_vol);

  // 1. 身份与真实流通盘子
  const region = !isReplay ? (ov.region || f10Raw.sector_region || null) : null;
  const rawPos = !isReplay ? (ov.positioning || ov.top_product || ov.main_biz || '') : '';
  const positioning = shortenText(rawPos, 24);
  const posTip = !isReplay ? [ov.positioning, ov.top_product && `核心产品：${ov.top_product}`, ov.main_biz && `主营：${ov.main_biz}`, ov.controller && `实控/控股：${ov.controller}`].filter(Boolean).join(' ｜ ') : '';
  const broadIndices = (!isReplay && Array.isArray(ov.broad_indices)) ? ov.broad_indices.slice(0, 3) : [];

  const fShares = num(ov.float_shares), freeShares = num(ov.free_float), tShares = !isReplay ? num(ov.total_shares) : null;
  const totalMcap = num(f10Raw.total_mcap) > 0 ? num(f10Raw.total_mcap) : (last > 0 && tShares > 0 ? last * tShares : null);
  const floatMcap = num(f10Raw.float_mcap) > 0 ? num(f10Raw.float_mcap) : ((last > 0 && fShares > 0) ? last * fShares : num(ov.float_mcap_pit));
  const freeFloatMcap = (last > 0 && freeShares > 0) ? last * freeShares : null;
  const freeRatioPct = (freeShares > 0 && fShares > 0) ? Math.min(100, (freeShares / fShares) * 100) : null;
  const realTurnRaw = (totalVolHands > 0 && freeShares > 0) ? ((totalVolHands * 10000) / freeShares) : (turnNom != null && fShares > 0 && freeShares > 0 ? (turnNom * (fShares / freeShares)) : null);
  const realTurnover = realTurnRaw != null ? Math.min(100, Math.max(0, realTurnRaw)) : null;

  // 2. 估值水位与双体系交叉印章
  const dxHit = (!isReplay && isStk && o.cross?.daxiaoBy6?.[c6]) ? o.cross.daxiaoBy6[c6] : null;
  const pegHit = (!isReplay && isStk && o.cross?.pegBy6?.[c6]) ? o.cross.pegBy6[c6] : null;
  const peRaw = num(f10Raw.pe_ttm) ?? num(ov.pe_ttm_fb), pbVal = num(f10Raw.pb_mrq) ?? (!isReplay ? num(ov.pb_fb) : null);
  const pList = Array.isArray(f10Raw.perf_q?.periods) ? f10Raw.perf_q.periods : [];
  const ttmNetSum = pList.length >= 4 ? pList.slice(0, 4).reduce((acc, it) => (acc == null || num(it?.net) == null ? null : acc + Number(it.net)), 0) : null;
  const isLoss = (peRaw != null && peRaw < 0) || (peRaw == null && ttmNetSum != null && ttmNetSum < 0);
  const peVal = (peRaw != null && peRaw > 0) ? peRaw : null, pePct = !isReplay ? num(f10Raw.pe_pct) : null, pbPct = !isReplay ? num(f10Raw.pb_pct) : null;
  const divPs = !isReplay ? num(ov.div_ps_ttm) : null;
  const divYield = isReplay ? num(ov.div_yield_pit) : ((divPs != null && divPs > 0 && last > 0) ? ((divPs / last) * 100) : (num(dxHit?.div) != null ? num(dxHit.div) : null));
  const fc = !isReplay ? f10Raw.eps_forecast : null;
  const forecastTxt = (fc && (num(fc.eps) != null || num(fc.org_count) != null))
    ? `${fc.year ? `${String(fc.year).slice(-2)}E ` : ''}${num(fc.eps) != null ? fmt(fc.eps) : '—'}${num(fc.org_count) != null ? ` (${Math.round(Number(fc.org_count))}家)` : ''}` : '—';

  // 3. 业绩成色与机构筹码
  const p0 = pList[0] || null, repDate = p0?.rq || ov.report_date || '', repTag = shortReportTag(repDate);
  const hasQRev = num(p0?.rev_yoy) != null, revYoy = hasQRev ? num(p0.rev_yoy) : num(ov.rev_yoy);
  const hasDeduct = num(ov.deduct_yoy) != null, deductYoy = hasDeduct ? num(ov.deduct_yoy) : (num(p0?.yoy_net) ?? num(ov.net_yoy));
  const roe = num(ov.roe), grossMargin = num(p0?.gross) ?? num(ov.gross_margin);

  const g0 = !isReplay && Array.isArray(f10Raw.gdhs?.periods) ? f10Raw.gdhs.periods[0] : null;
  const holdersCnt = !isReplay ? (num(g0?.holders) ?? num(f10Raw.holders)) : null, holdersChg = num(g0?.chg_pct), avgHold = num(g0?.avg_hold);
  const holdersBadge = holdersChg == null ? '' : (holdersChg <= -5 ? '集中' : (holdersChg >= 10 ? '发散' : ''));
  const inst = (!isReplay && ov.inst && typeof ov.inst === 'object') ? ov.inst : null;
  const north = (!isReplay && f10Raw.north && num(f10Raw.north.ratio) > 0) ? f10Raw.north : null;
  const smartTags = [];
  if (!isReplay && Array.isArray(ov.smart_tags)) ov.smart_tags.forEach((t) => { if (t) smartTags.push({ cls: (t === '国家队' || t === '社保养老') ? 'core' : 'mut', txt: String(t) }); });
  if (north) smartTags.push({ cls: num(north.chg_pct) > 0 ? 'good' : 'mut', txt: `北向 ${Number(north.ratio).toFixed(1)}%`, tip: `北向持股 (${north.date || '最新'}) ${fmtPct(north.ratio)}${num(north.chg_pct) != null ? ` · 较上期 ${fmtPct(north.chg_pct)}` : ''}` });

  const rz0 = (!isReplay && Array.isArray(f10Raw.rzrq) && f10Raw.rzrq.length) ? f10Raw.rzrq[0] : null;
  const rz1 = (!isReplay && Array.isArray(f10Raw.rzrq) && f10Raw.rzrq.length > 1) ? f10Raw.rzrq[1] : null;
  const rzDiff = (rz0 && rz1 && num(rz0.rz_balance) != null && num(rz1.rz_balance) != null) ? (Number(rz0.rz_balance) - Number(rz1.rz_balance)) : 0;

  // 4. 1R 风控排雷红黄灯
  const risks = [], positives = [], b = (o.boards && typeof o.boards === 'object') ? o.boards : {};
  if (isStk && ST_NAME_RE.test(name)) risks.push({ cls: 'bad', txt: 'ST / 退市警示', tip: '标的名称含风险警示标识，留意涨跌幅限制与退市规则' });
  const unl = (!isReplay && ov.next_unlock && typeof ov.next_unlock === 'object') ? ov.next_unlock : null;
  if (unl && num(unl.days) != null && unl.days >= -3 && unl.days <= 90) {
    const d = Math.round(Number(unl.days)), fp = num(unl.float_pct), heavy = d <= 30 || (fp != null && fp >= 5);
    const dTxt = d < 0 ? `刚解禁${Math.abs(d)}天` : (d === 0 ? '今日解禁' : `${d}天后解禁`);
    const pLbl = unl.pct_basis === 'total' ? '占总股本' : '占流通';
    risks.push({ cls: heavy ? 'bad' : 'warn', txt: `${dTxt}${fp != null ? ` · ${pLbl}${fp.toFixed(1)}%` : ''}`, tip: `${unl.date || ''} ${unl.kind || '限售解禁'}${num(unl.shares_wan) != null ? ` · ${Number(unl.shares_wan).toFixed(1)}万股` : ''}` });
  }
  const plans = (!isReplay && Array.isArray(f10Raw.gd_plans)) ? f10Raw.gd_plans : [];
  plans.forEach((p) => {
    if (!p || DONE_PLAN_RE.test(String(p.status || '')) || !isRecentDate(p.date, 180)) return;
    const dir = String(p.dir || ''), who = String(p.role || p.who || '重要股东').slice(0, 8), tip = `${p.date || ''} ${dir}（${p.status || '进行中'}）· ${p.who || ''}`;
    if (dir.includes('减持') && !risks.some((r) => r.txt.startsWith('在途减持'))) risks.push({ cls: /控股|实控|第一大/.test(String(p.role || '')) ? 'bad' : 'warn', txt: `在途减持 · ${who}`, tip });
    else if (dir.includes('增持') && !positives.length) positives.push({ cls: 'good', txt: `在途增持 · ${who}`, tip });
  });
  const debt = num(ov.debt_ratio), ocfNeg = (num(ov.ocf_ps) != null && num(ov.ocf_ps) < 0) || (num(ov.ocf_total) != null && num(ov.ocf_total) < 0);
  if (debt != null && debt >= 70 && ocfNeg) risks.push({ cls: 'bad', txt: `高负债${debt.toFixed(0)}%+现金流负`, tip: '资产负债率 ≥70% 且经营活动现金流为负，警惕财务与信用风险' });
  else if (ocfNeg) risks.push({ cls: 'warn', txt: '经营现金流为负', tip: '最新报告期经营现金流净额为负，留意利润现金含金量' });
  else if (debt != null && debt >= 80) risks.push({ cls: 'warn', txt: `负债率偏高 ${debt.toFixed(0)}%`, tip: '最新报告期资产负债率 ≥80%（高杠杆行业除外需留意）' });
  if (isLoss) risks.push({ cls: 'warn', txt: 'TTM 业绩亏损', tip: '滚动四季度或动态市盈率为亏损' });
  if (pegHit?.isTrap) risks.push({ cls: 'bad', txt: '盈利一致预期下修', tip: pegHit.tip });
  if (!isReplay && f10Raw.is_new) risks.push({ cls: 'warn', txt: '次新未满1年', tip: `上市日期 ${f10Raw.ipo_date || '—'}，筹码未充分沉淀` });
  const rb = (!isReplay && b.risk_badge && typeof b.risk_badge === 'object') ? b.risk_badge : null, mae50 = num(rb?.mae5_p50), mae80 = num(rb?.mae5_p80);
  const maeBadge = mae50 != null ? {
    cls: rb.mae_tier === '高' ? 'bad' : (rb.mae_tier === '中' ? 'warn' : 'mut'),
    txt: `5d回撤带 ${mae50.toFixed(1)}%`,
    tip: `历史K线孪生Top-30预测5日最大回撤：中位 ${mae50.toFixed(1)}% · 80%分位 ${mae80 != null ? `${mae80.toFixed(1)}%` : '—'}`,
  } : null;
  const f10Loaded = Boolean(!isReplay && (num(f10Raw.total_mcap) != null || num(f10Raw.pe_ttm) != null || ov.report_date || ov.region));

  return {
    code, c6, name, isStk, isTi, isIdx, isGlb, isEtf, isReplay, histDate, f10Loaded,
    identity: { region, positioning, posTip, broadIndices, ipoDate: !isReplay ? (f10Raw.ipo_date || null) : null },
    market: {
      last, changePct, pre, limitUp, limitDown, volRatio, turnover: turnNom, realTurnover,
      totalMcap, floatMcap, freeFloatMcap, freeRatioPct,
      mainNetToday: !isReplay ? num(f10Raw.main_net_today) : null, mainRatioToday: !isReplay ? num(f10Raw.main_ratio_today) : null, mainNet5d: !isReplay ? num(f10Raw.main_net_5d) : null,
      rzBalance: num(rz0?.rz_balance), rzNetBuy: num(rz0?.rz_net_buy), rzDiff,
    },
    valuation: { peVal, isLoss, pePct, pbVal, pbPct, divYield, divPlan: !isReplay ? (ov.div_plan || null) : null, forecastTxt, daxiaoBadge: dxHit, pegBadge: pegHit },
    fundamentals: {
      repTag, repDate, announceDate: ov.announce_date || null,
      revYoy, revLabel: hasQRev ? '单季营收同比' : '营收同比',
      deductYoy, deductLabel: hasDeduct ? '扣非净利同比' : (num(p0?.yoy_net) != null ? '单季净利同比' : '净利同比'),
      roe, grossMargin, debtRatio: debt, ocfPs: num(ov.ocf_ps),
    },
    chips: { holdersCnt, holdersChg, holdersBadge, avgHold, holderDate: g0?.rq || f10Raw.holder_report || '', inst, smartTags, positives },
    risk: { risks, maeBadge, nextUnlockHint: (unl && unl.days > 90) ? `${unl.date} 解禁${num(unl.float_pct) != null ? `(${Number(unl.float_pct).toFixed(1)}%)` : ''}` : '' },
  };
}
