// 星河交割单·非阻塞结算浮层（纯 DOM 构建 + token 样式，零裸色 / 零模糊阴影）
import { readChartPalette, renderEquityChart } from './shell_cruise_chart.js';

const REASON_LABEL = {
  blackhole_boom: '黑洞吞噬爆仓', leverage_wipeout: '高杠杆穿仓归零', a_kill: '妖股 A 杀核按钮',
  diban_fail: '翘板失败连吃跌停', storm_drain: '股灾退潮赖在护盘股', self_destruct: '能量耗尽自毁',
  interact: '主动收手看盘', click: '切换看盘收手', input: '切换看盘收手', blur: '切离窗口收手',
};
const STRAT_ITEMS = [{ key: 'brick', name: '砖/针' }, { key: 'b1', name: 'B1' }, { key: 'b2', name: 'B2' }, { key: 'b3', name: 'B3' }];
const RANK_TIERS = [
  [1500, '银河总龙头', '席位之王', '全市场资金为你抬轿，星河龙虎榜榜一实至名归。'],
  [1100, '机构大主力', '控盘手', '进退有度、回撤受控，游资见了都要让三分。'],
  [750, '一线游资', '主升浪', '节奏拿捏到位，打板逃顶行云流水。'],
  [450, '短线打板客', '情绪手', '敢打敢拼，再稳一手回撤就能冲击一线游资。'],
  [250, '套牢老股民', '深海潜行', '经历过股灾洗礼，至少保住了本金火种。'],
  [100, '追高散户', '山腰徘徊', '追涨杀跌初体验，下次记得离 ST 和高杠杆远点。'],
];

const mk = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };

function resolveFallbackRank(report) {
  if (report?.rank?.title) return report.rank;
  const sc = Math.max(0, Math.round(Number(report?.score) || 0)), pk = Math.max(sc, Math.round(Number(report?.peakScore) || 0));
  if (pk >= 300 && sc === 0) return { title: '天台老哥', badge: '曾经首富', comment: '盘中荣登首富，收盘净值归零，券商发来感谢信。' };
  const hit = RANK_TIERS.find(([min]) => sc >= min);
  return hit ? { title: hit[1], badge: hit[2], comment: hit[3] } : { title: '新韭菜', badge: '交学费', comment: '刚进星河就交了学费，稳住节奏再来一局！' };
}

function buildHitsLine(h) {
  if (!h || typeof h !== 'object') return '';
  const tCnt = Number(h.tGraze || h.graze) || 0;
  return [h.bull > 0 && `打板 ${h.bull}`, h.ditian > 0 && `地天板 ${h.ditian}`, h.escape > 0 && `逃顶 ${h.escape}`, tCnt > 0 && `做T ${tCnt}`, h.st > 0 && `踩ST ${h.st}`, h.aKill > 0 && `遇A杀 ${h.aKill}`].filter(Boolean).join(' · ');
}

function buildStrategyBar(stats) {
  if (!stats || typeof stats !== 'object') return null;
  if (STRAT_ITEMS.reduce((s, d) => s + Math.max(0, Math.round(Number(stats[d.key]?.count) || 0)), 0) <= 0) return null;
  const bar = mk('div', 'cr-strats');
  for (const def of STRAT_ITEMS) {
    const row = stats[def.key] || {}, cnt = Math.max(0, Math.round(Number(row.count) || 0));
    const wins = Math.max(0, Math.min(cnt, Math.round(Number(row.wins) || 0))), net = Math.round(Number(row.net) || 0);
    const cell = mk('div', 'cr-strat' + (cnt === 0 ? ' is-idle' : '')), top = mk('div', 'cr-strat-top');
    top.append(mk('span', 'cr-strat-name', def.name), mk('span', 'cr-strat-net' + (cnt === 0 || net === 0 ? '' : (net > 0 ? ' is-up' : ' is-down')), cnt === 0 ? '—' : (net > 0 ? `+${net}` : String(net))));
    cell.append(top, mk('div', 'cr-strat-sub', cnt === 0 ? '未出手' : (def.alwaysWin ? `100% · ${cnt}次` : `${Math.round((wins / cnt) * 100)}% · ${wins}/${cnt}`)));
    bar.append(cell);
  }
  return bar;
}

export function createCruiseReportModal({ onLaunch } = {}) {
  let root = null, canvas = null, activeReport = null, themeMo = null, onKey = null, onThemeEvt = null, onResize = null;
  const redraw = () => { if (canvas && activeReport) renderEquityChart(canvas, activeReport, readChartPalette()); };

  function unbindWatchers() {
    if (onKey && typeof document !== 'undefined') { document.removeEventListener('keydown', onKey); onKey = null; }
    if (onThemeEvt && typeof document !== 'undefined') { document.removeEventListener('panel:theme-change', onThemeEvt); onThemeEvt = null; }
    if (onResize && typeof window !== 'undefined') { window.removeEventListener('resize', onResize); onResize = null; }
    themeMo?.disconnect(); themeMo = null;
  }

  function close(withToast) {
    unbindWatchers(); root?.remove(); root = canvas = activeReport = null;
    if (withToast && typeof document !== 'undefined') { try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: '✓ 已收起交割单，继续看盘' } })); } catch {} }
  }

  const makeKpi = (label, value, sub, valCls) => {
    const cell = mk('div', 'cr-kpi');
    cell.append(mk('div', 'cr-kpi-lab', label), mk('div', 'cr-kpi-val' + (valCls ? ' ' + valCls : ''), value));
    if (sub) cell.append(mk('div', 'cr-kpi-sub', sub));
    return cell;
  };

  function open(report, { isBest = false } = {}) {
    if (typeof document === 'undefined' || !document.body || !report) return;
    close(false); activeReport = report;
    const score = Math.max(0, Math.round(Number(report.score) || 0)), peak = Math.max(score, Math.round(Number(report.peakScore) || 0));
    const maxCombo = Math.max(0, Math.round(Number(report.maxCombo) || 0)), dur = Math.max(0, Math.round(Number(report.durationSec) || 0));
    const dd = Math.max(0, Math.round(Number(report.maxDrawdown) || 0)), rawDdPct = Math.max(0, Number(report.maxDrawdownPct) || 0);
    const ddPct = rawDdPct > 0 && rawDdPct < 1 ? Math.round(rawDdPct * 100) : Math.round(rawDdPct);
    const maxLev = Math.max(1, Math.round(Number(report.maxLev) || 1)), rank = resolveFallbackRank(report);
    const weather = report.weather && (typeof report.weather === 'object' ? (report.weather.label || report.weather.name || report.weather.tag || '') : String(report.weather));
    const reasonText = report.reason === 'blackhole_boom' && report.bhName ? `被「${report.bhName}」吞噬爆仓` : (REASON_LABEL[report.reason] || '巡航结算');

    const overlay = Object.assign(mk('div', 'cr-overlay'), { id: 'cruise-report-modal' });
    Object.entries({ 'data-un': '1', role: 'dialog', 'aria-modal': 'false', 'aria-label': '星河交割单' }).forEach(([k, v]) => overlay.setAttribute(k, v));
    overlay.addEventListener('click', (ev) => { if (ev.target === overlay) close(false); });

    const card = mk('div', 'cr-card'), hd = mk('div', 'cr-hd'), titleWrap = mk('div', 'cr-title-wrap'), tags = mk('div', 'cr-tags');
    if (weather) tags.append(mk('span', 'cr-tag is-weather', weather));
    tags.append(mk('span', 'cr-tag is-reason', reasonText));
    if (isBest) tags.append(mk('span', 'cr-tag is-best', '🏆 新纪录'));
    titleWrap.append(mk('div', 'cr-title', '📜 星河交割单 · 分时走势'), tags);
    const closeBtn = Object.assign(mk('button', 'cr-close', '✕'), { type: 'button' });
    closeBtn.setAttribute('aria-label', '关闭交割单'); closeBtn.addEventListener('click', () => close(false));
    hd.append(titleWrap, closeBtn);

    const kpis = mk('div', 'cr-kpis');
    kpis.append(
      makeKpi('最终积分', String(score), `盘中峰值 ${peak}`, score > 0 ? 'is-up' : 'is-down'),
      makeKpi('最高连击 / 时长', `×${maxCombo}`, `存活 ${dur}s`, ''),
      makeKpi('最大回撤', dd > 0 ? `-${ddPct}%` : '0%', dd > 0 ? `回撤 -${dd} 分` : '稳如老狗', dd > 0 ? 'is-down' : 'is-up'),
      makeKpi('舰阶 / 杠杆', String(report.tierName || '侦察星梭'), maxLev > 1 ? `最高 ${maxLev}× 杠杆` : '纯现货 1×', maxLev >= 10 ? 'is-warn' : ''),
    );

    const chartBox = mk('div', 'cr-chart-box');
    canvas = Object.assign(document.createElement('canvas'), { className: 'cr-canvas', width: 400, height: 176 });
    chartBox.append(canvas, mk('div', 'cr-legend', '红线 净值拉升 · 绿线 回撤 · 黄虚线 均分 · 青虚线 能量'));

    const verdict = mk('div', 'cr-verdict'), note = mk('div', 'cr-note');
    const soloBadge = String(report.soloBadge || '').trim(), dnaSummary = String(report.dnaSummary || '').trim(), hitsStr = buildHitsLine(report.hits);
    if (soloBadge) note.append(mk('span', 'cr-solo-badge', '🎯 ' + soloBadge));
    note.append(mk('div', 'cr-comment', String(report.comment || rank.comment || '')));
    if (dnaSummary) note.append(mk('div', 'cr-dna-line', '🧬 基因印象：' + dnaSummary));
    if (hitsStr) note.append(mk('div', 'cr-hits', hitsStr));
    const stamp = mk('div', 'cr-stamp ' + (score === 0 ? 'is-down' : (score >= 750 ? 'is-gold' : 'is-up')));
    stamp.append(mk('span', 'cr-stamp-main', rank.title));
    if (rank.badge) stamp.append(mk('span', 'cr-stamp-sub', rank.badge));
    verdict.append(note, stamp);

    const foot = mk('div', 'cr-foot');
    const retryBtn = Object.assign(mk('button', 'cr-btn is-primary', '🚀 再来一局'), { type: 'button' });
    retryBtn.addEventListener('click', () => { const r = retryBtn.getBoundingClientRect(); close(false); (onLaunch || window?.__PANEL_SHELL_FX?.launchCruise)?.(r.left + r.width * 0.5, r.top + r.height * 0.5); });
    const okBtn = Object.assign(mk('button', 'cr-btn', '✓ 继续看盘 (ESC)'), { type: 'button' });
    okBtn.addEventListener('click', () => close(true));
    foot.append(retryBtn, okBtn);

    card.append(hd, kpis, chartBox);
    const stratBar = buildStrategyBar(report.strategyStats);
    if (stratBar) card.append(stratBar);
    card.append(verdict, foot); overlay.append(card); document.body.append(overlay); root = overlay;

    onKey = (ev) => { if (ev.key === 'Escape') close(false); }; onThemeEvt = redraw; onResize = redraw;
    document.addEventListener('keydown', onKey); document.addEventListener('panel:theme-change', onThemeEvt);
    if (typeof window !== 'undefined') window.addEventListener('resize', onResize);
    if (typeof MutationObserver === 'function') { themeMo = new MutationObserver(redraw); themeMo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-theme-base'] }); }
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(redraw); else redraw();
  }

  return { open, close, isOpen: () => !!root?.parentNode, destroy: () => close(false) };
}
