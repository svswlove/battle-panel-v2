// 大霄观测纯函数、格式化与常量表（Node 单测安全：顶层不触碰 document / window / localStorage）
import { esc, num as _toNum, fmtNum } from '../../../web/shared/format.js';

export const LS_FAVS = 'panel_daxiao_favs_v1';

export const EMO = { '极度恐惧': 10, '偏冷': 30, '中性': 50, '偏热': 70, '极度贪婪': 90 };
export const CAP = { '增持': 10, '持平': 50, '减持': 90, '入场': 10, '不动': 50, '退出': 90 };
export const EMO_OPTS = ['极度恐惧', '偏冷', '中性', '偏热', '极度贪婪'];
export const CAP_OPTS = ['增持', '持平', '减持'];
export const FLOW_OPTS = ['入场', '不动', '退出'];
export const SIM_EMO_OPTS = ['极度恐惧', '偏冷', '中性', '偏热', '极度贪婪'];

export const MARKETS = ['沪市主板', '深市主板', '创业板', '科创板'];
export const ACTS = ['买入·重仓播种', '买入·分批接筹', '观望·持有不追', '卖出·摘熟苹果止盈'];
export const BABIES = ['贴合婴儿底', '已脱离底部', '已反弹'];

export const TABS = [
  { key: '1', icon: '🌡️', label: '底部区间看板' },
  { key: '2', icon: '📈', label: '指数相对位置' },
  { key: '3', icon: '🏆', label: '全市场好股票' },
  { key: '4', icon: '⭐', label: '股票评分卡' },
  { key: '5', icon: '🌐', label: '宏观经济' },
];

export const MACRO_CAT_META = [
  { key: '景气前瞻', title: '景气前瞻类 · 领先指标', icon: '🧭', cls: 'cat-lead' },
  { key: '宏观基本面', title: '宏观基本面类 · 总量验证', icon: '🏛️', cls: 'cat-base' },
  { key: '价格与通胀', title: '价格与通胀类 · 周期与政策', icon: '🌡️', cls: 'cat-price' },
  { key: '行业细分', title: '行业细分景气类 · 板块轮动', icon: '🏭', cls: 'cat-ind' },
];
export const MACRO_SPANS = [
  { key: '1y', label: '近1年', months: 12, quarters: 4 },
  { key: '3y', label: '近3年', months: 36, quarters: 12 },
  { key: '5y', label: '近5年', months: 60, quarters: 20 },
  { key: '10y', label: '近10年', months: 120, quarters: 40 },
  { key: 'all', label: '全部（最久）', months: 99999, quarters: 99999 },
];

export { esc };
export const escAttr = (s) => esc(s);
export const num = (v, d) => fmtNum(v, d == null ? 1 : d, '—');
export const sgn = (v, d) => {
  const n = _toNum(v);
  return n === null ? '—' : (n > 0 ? '+' : '') + n.toFixed(d == null ? 2 : d);
};
export const fmt2 = (v) => (_toNum(v) === null ? '' : Number(v).toFixed(2));
export const clsNum = (v) => {
  const n = _toNum(v);
  return n === null ? 'dx-flat' : (n > 0 ? 'dx-up' : (n < 0 ? 'dx-down' : 'dx-flat'));
};

export function zoneOf(t) {
  if (t == null) return ['缺失', '缺失', 'mid'];
  if (t <= 25) return ['钻石底区', '买入·重仓播种', 'buy'];
  if (t <= 45) return ['婴儿底区', '买入·分批接筹', 'buy'];
  if (t <= 65) return ['合理区', '观望·持有不追', 'watch'];
  return ['地球顶区', '卖出·摘熟苹果止盈', 'sell'];
}

export function pillClsOf(t) {
  if (t == null) return 'neutral';
  if (t <= 25) return 'diamond';
  if (t <= 45) return 'baby';
  if (t <= 65) return 'fair';
  return 'top';
}

export function gradePillCls(r) {
  if (!r || r.partial) return 'neutral';
  if (r.grade === '极品好股') return 'diamond';
  if (r.grade === '优质好股') return 'baby';
  if (r.grade === '一般好股') return 'fair';
  return 'top';
}

export function oneLiner(t) {
  if (t == null) return '缺失';
  if (t <= 25) return '便宜了就分批买好货';
  if (t <= 45) return '恐慌中收集筹码';
  if (t <= 65) return '持有优质资产等兑现';
  return '高估了，成熟果实该摘了';
}

export function tempOf(pePct, emo, cap) {
  if (pePct == null || emo == null || cap == null) return null;
  return Math.round((0.5 * pePct + 0.3 * emo + 0.2 * cap) * 10) / 10;
}

export function starsHtml(stars) {
  if (stars == null) return '<span class="dx-muted">[缺失]</span>';
  const pct = Math.max(0, Math.min(100, stars / 5 * 100));
  return '<span class="dx-stars" title="' + num(stars, 1) + ' / 5★"><span>★★★★★</span><span class="dx-stars-fg" style="width:' + pct.toFixed(1) + '%">★★★★★</span></span>';
}

export function levelColor(v) {
  if (v == null) return 'var(--dim)';
  if (v <= 25) return 'var(--down-ink,var(--down))';
  if (v <= 45) return 'color-mix(in srgb,var(--down) 70%,var(--warn))';
  if (v <= 65) return 'var(--warn-ink,var(--warn))';
  return 'var(--up-ink,var(--up))';
}

export function scoreColor(s) {
  if (s == null) return 'var(--dim)';
  if (s >= 80) return 'var(--down-ink,var(--down))';
  if (s >= 65) return 'color-mix(in srgb,var(--down) 75%,var(--warn))';
  if (s >= 50) return 'var(--warn-ink,var(--warn))';
  return 'var(--up-ink,var(--up))';
}

export function distColor(v) {
  if (v == null) return 'var(--dim)';
  if (v <= 10) return 'var(--down-ink,var(--down))';
  if (v <= 20) return 'var(--warn-ink,var(--warn))';
  return 'var(--up-ink,var(--up))';
}

export function mktTag(code, market) {
  const c = String(code || '');
  if (c.startsWith('688') || market === '科创板') return ['科', 'kc'];
  if (c.startsWith('300') || c.startsWith('301') || market === '创业板') return ['创', 'cy'];
  if (c.startsWith('6') || market === '沪市主板') return ['沪', 'sh'];
  return ['深', 'sz'];
}

export function parseInputNumber(el) {
  const v = Number(String(el.value || '').replace(/[%,\s]/g, ''));
  return isFinite(v) ? v : null;
}

export function readFavs() {
  try {
    const raw = JSON.parse(localStorage.getItem(LS_FAVS) || '[]');
    return new Set(Array.isArray(raw) ? raw.map(String) : []);
  } catch (err) {
    return new Set();
  }
}

export function writeFavs(set) {
  try { localStorage.setItem(LS_FAVS, JSON.stringify(Array.from(set))); } catch (err) { /* 忽略 */ }
}

export function thermoBarHtml(val, label, tall) {
  const clamped = Math.max(0, Math.min(100, val == null ? 0 : Number(val)));
  const bubbleLeft = Math.max(7, Math.min(93, clamped));
  return '<div class="dx-thermo-box">'
    + '<div class="dx-thermo-bubble" style="left:' + bubbleLeft.toFixed(1) + '%">' + esc(label || (num(val, 1) + ' 分')) + '</div>'
    + '<div class="dx-thermo-track' + (tall ? ' tall' : '') + '">'
    + '<i class="dx-thermo-needle" style="left:' + clamped.toFixed(1) + '%"></i>'
    + '</div>'
    + '<div class="dx-thermo-marks"><span>0 钻石底</span><span style="left:25%">25 婴儿底</span>'
    + '<span style="left:45%">45 合理</span><span style="left:65%">65 过热</span><span>100 地球顶</span></div>'
    + '</div>';
}

export function sigBadgeHtml(val) {
  const s = String(val || '中性');
  let cls = 'mid';
  if (s === '增持' || s === '入场' || s === '极度恐惧' || s === '偏冷') cls = 'cool';
  else if (s === '减持' || s === '退出' || s === '偏热' || s === '极度贪婪') cls = 'hot';
  return '<span class="dx-sig-badge ' + cls + '">' + esc(s) + '</span>';
}
