// 星河交割单·非阻塞结算浮层（纯 DOM 构建 + token 样式，零裸色 / 零模糊阴影）
import { readChartPalette, renderEquityChart } from './shell_cruise_chart.js';

const REASON_LABEL = {
  blackhole_boom: '黑洞吞噬爆仓',
  leverage_wipeout: '高杠杆穿仓归零',
  a_kill: '妖股 A 杀核按钮',
  diban_fail: '翘板失败连吃跌停',
  storm_drain: '股灾退潮赖在护盘股',
  self_destruct: '能量耗尽自毁',
  interact: '主动收手看盘',
  click: '切换看盘收手',
  input: '切换看盘收手',
  blur: '切离窗口收手',
};

function mk(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function resolveFallbackRank(report) {
  const r = report && report.rank;
  if (r && typeof r === 'object' && r.title) return r;
  const sc = Math.max(0, Math.round(Number(report && report.score) || 0));
  const pk = Math.max(sc, Math.round(Number(report && report.peakScore) || 0));
  if (pk >= 300 && sc === 0) return { title: '天台老哥', badge: '曾经首富', comment: '盘中荣登首富，收盘净值归零，券商发来感谢信。' };
  if (sc >= 1500) return { title: '银河总龙头', badge: '席位之王', comment: '全市场资金为你抬轿，星河龙虎榜榜一实至名归。' };
  if (sc >= 1100) return { title: '机构大主力', badge: '控盘手', comment: '进退有度、回撤受控，游资见了都要让三分。' };
  if (sc >= 750) return { title: '一线游资', badge: '主升浪', comment: '节奏拿捏到位，打板逃顶行云流水。' };
  if (sc >= 450) return { title: '短线打板客', badge: '情绪手', comment: '敢打敢拼，再稳一手回撤就能冲击一线游资。' };
  if (sc >= 250) return { title: '套牢老股民', badge: '深海潜行', comment: '经历过股灾洗礼，至少保住了本金火种。' };
  if (sc >= 100) return { title: '追高散户', badge: '山腰徘徊', comment: '追涨杀跌初体验，下次记得离 ST 和高杠杆远点。' };
  return { title: '新韭菜', badge: '交学费', comment: '刚进星河就交了学费，稳住节奏再来一局！' };
}

function buildHitsLine(hits) {
  if (!hits || typeof hits !== 'object') return '';
  const parts = [];
  if (hits.bull > 0) parts.push('打板 ' + hits.bull);
  if (hits.ditian > 0) parts.push('地天板 ' + hits.ditian);
  if (hits.escape > 0) parts.push('逃顶 ' + hits.escape);
  const tCnt = Number(hits.tGraze || hits.graze) || 0;
  if (tCnt > 0) parts.push('做T ' + tCnt);
  if (hits.st > 0) parts.push('踩ST ' + hits.st);
  if (hits.aKill > 0) parts.push('遇A杀 ' + hits.aKill);
  return parts.join(' · ');
}

const STRAT_ITEMS = [
  { key: 'brick', name: '砖/针' },
  { key: 'b1', name: 'B1' },
  { key: 'b2', name: 'B2' },
  { key: 'b3', name: 'B3' },
];

function buildStrategyBar(stats) {
  if (!stats || typeof stats !== 'object') return null;
  let total = 0;
  for (let i = 0; i < STRAT_ITEMS.length; i += 1) {
    const it = stats[STRAT_ITEMS[i].key];
    total += Math.max(0, Math.round(Number(it && it.count) || 0));
  }
  if (total <= 0) return null;
  const bar = mk('div', 'cr-strats');
  for (let i = 0; i < STRAT_ITEMS.length; i += 1) {
    const def = STRAT_ITEMS[i];
    const row = stats[def.key] || {};
    const cnt = Math.max(0, Math.round(Number(row.count) || 0));
    const wins = Math.max(0, Math.min(cnt, Math.round(Number(row.wins) || 0)));
    const net = Math.round(Number(row.net) || 0);
    const cell = mk('div', 'cr-strat' + (cnt === 0 ? ' is-idle' : ''));
    const top = mk('div', 'cr-strat-top');
    top.append(mk('span', 'cr-strat-name', def.name));
    const netTxt = cnt === 0 ? '—' : (net > 0 ? ('+' + net) : String(net));
    const netCls = cnt === 0 || net === 0 ? '' : (net > 0 ? ' is-up' : ' is-down');
    top.append(mk('span', 'cr-strat-net' + netCls, netTxt));
    cell.append(top);
    const subTxt = cnt === 0
      ? '未出手'
      : (def.alwaysWin ? ('100% · ' + cnt + '次') : (Math.round((wins / cnt) * 100) + '% · ' + wins + '/' + cnt));
    cell.append(mk('div', 'cr-strat-sub', subTxt));
    bar.append(cell);
  }
  return bar;
}

export function createCruiseReportModal({ onLaunch } = {}) {
  let root = null;
  let canvas = null;
  let activeReport = null;
  let themeMo = null;
  let onKey = null;
  let onThemeEvt = null;
  let onResize = null;

  function redraw() {
    if (!canvas || !activeReport) return;
    renderEquityChart(canvas, activeReport, readChartPalette());
  }

  function unbindWatchers() {
    if (onKey && typeof document !== 'undefined') { document.removeEventListener('keydown', onKey); onKey = null; }
    if (onThemeEvt && typeof document !== 'undefined') { document.removeEventListener('panel:theme-change', onThemeEvt); onThemeEvt = null; }
    if (onResize && typeof window !== 'undefined') { window.removeEventListener('resize', onResize); onResize = null; }
    if (themeMo) { themeMo.disconnect(); themeMo = null; }
  }

  function close(withToast) {
    unbindWatchers();
    if (root && root.parentNode) root.remove();
    root = null;
    canvas = null;
    activeReport = null;
    if (withToast && typeof document !== 'undefined') {
      try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: '✓ 已收起交割单，继续看盘' } })); } catch (err) { /* ignore */ }
    }
  }

  function makeKpi(label, value, sub, valCls) {
    const cell = mk('div', 'cr-kpi');
    cell.append(mk('div', 'cr-kpi-lab', label));
    cell.append(mk('div', 'cr-kpi-val' + (valCls ? (' ' + valCls) : ''), value));
    if (sub) cell.append(mk('div', 'cr-kpi-sub', sub));
    return cell;
  }

  function open(report, { isBest = false } = {}) {
    if (typeof document === 'undefined' || !document.body || !report) return;
    close(false);
    activeReport = report;

    const score = Math.max(0, Math.round(Number(report.score) || 0));
    const peak = Math.max(score, Math.round(Number(report.peakScore) || 0));
    const maxCombo = Math.max(0, Math.round(Number(report.maxCombo) || 0));
    const dur = Math.max(0, Math.round(Number(report.durationSec) || 0));
    const dd = Math.max(0, Math.round(Number(report.maxDrawdown) || 0));
    const rawDdPct = Math.max(0, Number(report.maxDrawdownPct) || 0);
    const ddPct = rawDdPct > 0 && rawDdPct < 1 ? Math.round(rawDdPct * 100) : Math.round(rawDdPct);
    const maxLev = Math.max(1, Math.round(Number(report.maxLev) || 1));
    const tierName = String(report.tierName || '侦察星梭');
    const rank = resolveFallbackRank(report);
    const comment = String(report.comment || rank.comment || '');
    const weather = report.weather && (typeof report.weather === 'object' ? (report.weather.label || report.weather.name || report.weather.tag || '') : String(report.weather));
    const reasonText = report.reason === 'blackhole_boom' && report.bhName
      ? ('被「' + report.bhName + '」吞噬爆仓')
      : (REASON_LABEL[report.reason] || '巡航结算');

    const overlay = mk('div', 'cr-overlay');
    overlay.id = 'cruise-report-modal';
    overlay.setAttribute('data-un', '1');
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'false');
    overlay.setAttribute('aria-label', '星河交割单');
    overlay.addEventListener('click', function (ev) {
      if (ev.target === overlay) close(false);
    });

    const card = mk('div', 'cr-card');
    const hd = mk('div', 'cr-hd');
    const titleWrap = mk('div', 'cr-title-wrap');
    titleWrap.append(mk('div', 'cr-title', '📜 星河交割单 · 分时走势'));
    const tags = mk('div', 'cr-tags');
    if (weather) tags.append(mk('span', 'cr-tag is-weather', weather));
    tags.append(mk('span', 'cr-tag is-reason', reasonText));
    if (isBest) tags.append(mk('span', 'cr-tag is-best', '🏆 新纪录'));
    titleWrap.append(tags);
    hd.append(titleWrap);

    const closeBtn = mk('button', 'cr-close', '✕');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', '关闭交割单');
    closeBtn.addEventListener('click', function () { close(false); });
    hd.append(closeBtn);
    card.append(hd);

    const kpis = mk('div', 'cr-kpis');
    kpis.append(makeKpi('最终积分', String(score), '盘中峰值 ' + peak, score > 0 ? 'is-up' : 'is-down'));
    kpis.append(makeKpi('最高连击 / 时长', '×' + maxCombo, '存活 ' + dur + 's', ''));
    kpis.append(makeKpi('最大回撤', dd > 0 ? ('-' + ddPct + '%') : '0%', dd > 0 ? ('回撤 -' + dd + ' 分') : '稳如老狗', dd > 0 ? 'is-down' : 'is-up'));
    kpis.append(makeKpi('舰阶 / 杠杆', tierName, maxLev > 1 ? ('最高 ' + maxLev + '× 杠杆') : '纯现货 1×', maxLev >= 10 ? 'is-warn' : ''));
    card.append(kpis);

    const chartBox = mk('div', 'cr-chart-box');
    const cv = document.createElement('canvas');
    cv.className = 'cr-canvas';
    cv.width = 400;
    cv.height = 176;
    canvas = cv;
    chartBox.append(cv);
    chartBox.append(mk('div', 'cr-legend', '红线 净值拉升 · 绿线 回撤 · 黄虚线 均分 · 青虚线 能量'));
    card.append(chartBox);

    const stratBar = buildStrategyBar(report.strategyStats);
    if (stratBar) card.append(stratBar);

    const verdict = mk('div', 'cr-verdict');
    const note = mk('div', 'cr-note');
    const soloBadge = String(report.soloBadge || '').trim();
    if (soloBadge) note.append(mk('span', 'cr-solo-badge', '🎯 ' + soloBadge));
    note.append(mk('div', 'cr-comment', comment));
    const dnaSummary = String(report.dnaSummary || '').trim();
    if (dnaSummary) note.append(mk('div', 'cr-dna-line', '🧬 基因印象：' + dnaSummary));
    const hitsStr = buildHitsLine(report.hits);
    if (hitsStr) note.append(mk('div', 'cr-hits', hitsStr));
    verdict.append(note);

    const stampTone = score === 0 ? 'is-down' : (score >= 750 ? 'is-gold' : 'is-up');
    const stamp = mk('div', 'cr-stamp ' + stampTone);
    stamp.append(mk('span', 'cr-stamp-main', rank.title));
    if (rank.badge) stamp.append(mk('span', 'cr-stamp-sub', rank.badge));
    verdict.append(stamp);
    card.append(verdict);

    const foot = mk('div', 'cr-foot');
    const retryBtn = mk('button', 'cr-btn is-primary', '🚀 再来一局');
    retryBtn.type = 'button';
    retryBtn.addEventListener('click', function () {
      const r = retryBtn.getBoundingClientRect();
      close(false);
      if (typeof onLaunch === 'function') onLaunch(r.left + r.width * 0.5, r.top + r.height * 0.5);
      else if (typeof window !== 'undefined' && window.__PANEL_SHELL_FX && typeof window.__PANEL_SHELL_FX.launchCruise === 'function') {
        window.__PANEL_SHELL_FX.launchCruise(r.left + r.width * 0.5, r.top + r.height * 0.5);
      }
    });
    const okBtn = mk('button', 'cr-btn', '✓ 继续看盘 (ESC)');
    okBtn.type = 'button';
    okBtn.addEventListener('click', function () { close(true); });
    foot.append(retryBtn, okBtn);
    card.append(foot);

    overlay.append(card);
    document.body.append(overlay);
    root = overlay;

    onKey = function (ev) { if (ev.key === 'Escape') close(false); };
    onThemeEvt = function () { redraw(); };
    onResize = function () { redraw(); };
    document.addEventListener('keydown', onKey);
    document.addEventListener('panel:theme-change', onThemeEvt);
    if (typeof window !== 'undefined') window.addEventListener('resize', onResize);
    if (typeof MutationObserver === 'function') {
      themeMo = new MutationObserver(redraw);
      themeMo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-theme-base'] });
    }
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(redraw);
    else redraw();
  }

  function isOpen() { return !!(root && root.parentNode); }
  function destroy() { close(false); }
  return { open, close, isOpen, destroy };
}
