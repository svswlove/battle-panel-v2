// 大霄观测纯函数、格式化、跨体系 PEG 交叉映射与常量表（Node 单测安全：顶层不触碰 document / window / localStorage）
import { esc, num as _toNum, fmtNum } from '../../../web/shared/format.js';

export const LS_FAVS = 'panel_daxiao_favs_v1';
export const EMO = { '极度恐惧': 10, '偏冷': 30, '中性': 50, '偏热': 70, '极度贪婪': 90 };
export const CAP = { '增持': 10, '持平': 50, '减持': 90, '入场': 10, '不动': 50, '退出': 90 };
export const EMO_OPTS = ['极度恐惧', '偏冷', '中性', '偏热', '极度贪婪'];
export const SIM_EMO_OPTS = EMO_OPTS;
export const CAP_OPTS = ['增持', '持平', '减持'];
export const FLOW_OPTS = ['入场', '不动', '退出'];
export const MARKETS = ['沪市主板', '深市主板', '创业板', '科创板'];
export const ACTS = ['买入·重仓播种', '买入·分批接筹', '观望·持有不追', '卖出·摘熟苹果止盈'];
export const BABIES = ['贴合婴儿底', '已脱离底部', '已反弹'];

export const TABS = [
  ['1', '底部区间'],
  ['2', '指数位置'],
  ['3', '价值好股池'],
  ['4', '宏观经济'],
].map(([key, label]) => ({ key, label }));
export const MACRO_CAT_META = [['景气前瞻', '景气前瞻类 · 领先指标', '🧭', 'cat-lead'], ['宏观基本面', '宏观基本面类 · 总量验证', '🏛️', 'cat-base'], ['价格与通胀', '价格与通胀类 · 周期与政策', '🌡️', 'cat-price'], ['行业细分', '行业细分景气类 · 板块轮动', '🏭', 'cat-ind']].map(([key, title, icon, cls]) => ({ key, title, icon, cls }));
export const MACRO_SPANS = [['1y', '近1年', 12, 4], ['3y', '近3年', 36, 12], ['5y', '近5年', 60, 20], ['10y', '近10年', 120, 40], ['all', '全部（最久）', 99999, 99999]].map(([key, label, months, quarters]) => ({ key, label, months, quarters }));

export { esc };
export const escAttr = (s) => esc(s);
export const normCode6 = (c) => String(c ?? '').trim().replace(/\..*$/, '');
export const clampPct = (v) => Math.max(0, Math.min(100, v ?? 0));
export const num = (v, d = 1) => fmtNum(v, d, '—');
export const sgn = (v, d = 2) => { const n = _toNum(v); return n === null ? '—' : (n > 0 ? '+' : '') + n.toFixed(d); };
export const fmt2 = (v) => (_toNum(v) === null ? '' : Number(v).toFixed(2));
export const clsNum = (v) => { const n = _toNum(v); return n === null || n === 0 ? 'dx-flat' : (n > 0 ? 'dx-up' : 'dx-down'); };

const _BANDS = [
  [25, '钻石底区', '买入·重仓播种', 'buy', 'diamond', '便宜了就分批买好货', 'var(--down-ink,var(--down))'],
  [45, '婴儿底区', '买入·分批接筹', 'buy', 'baby', '恐慌中收集筹码', 'color-mix(in srgb,var(--down) 70%,var(--warn))'],
  [65, '合理区', '观望·持有不追', 'watch', 'fair', '持有优质资产等兑现', 'var(--warn-ink,var(--warn))'],
  [Infinity, '地球顶区', '卖出·摘熟苹果止盈', 'sell', 'top', '高估了，成熟果实该摘了', 'var(--up-ink,var(--up))'],
];
const _band = (t) => _BANDS.find((b) => t <= b[0]);
export const zoneOf = (t) => (t == null ? ['缺失', '缺失', 'mid'] : _band(t).slice(1, 4));
export const pillClsOf = (t) => (t == null ? 'neutral' : _band(t)[4]);
export const oneLiner = (t) => (t == null ? '缺失' : _band(t)[5]);
export const levelColor = (v) => (v == null ? 'var(--dim)' : _band(v)[6]);
export const tempOf = (pePct, emo, cap) => (pePct == null || emo == null || cap == null ? null : Math.round((0.5 * pePct + 0.3 * emo + 0.2 * cap) * 10) / 10);

const _GRADE_CLS = { '极品好股': 'diamond', '优质好股': 'baby', '一般好股': 'fair' };
const _GRADE_SHORT = { '极品好股': '极品', '优质好股': '优质', '一般好股': '一般', '谨慎观察': '观察', '回避': '回避' };
export const gradePillCls = (r) => (!r || r.partial ? 'neutral' : (_GRADE_CLS[r.grade] || 'top'));
export const gradeShortOf = (r) => (!r ? '缺失' : (r.partial ? '部分' : (_GRADE_SHORT[r.grade] || r.grade || '观察')));
export const scoreColor = (s) => (s == null ? 'var(--dim)' : s >= 80 ? 'var(--down-ink,var(--down))' : s >= 65 ? 'color-mix(in srgb,var(--down) 75%,var(--warn))' : s >= 50 ? 'var(--warn-ink,var(--warn))' : 'var(--up-ink,var(--up))');
export const distColor = (v) => (v == null ? 'var(--dim)' : v <= 10 ? 'var(--down-ink,var(--down))' : v <= 20 ? 'var(--warn-ink,var(--warn))' : 'var(--up-ink,var(--up))');
export const miniBar = (v, suffix = '') => v == null ? '<span class="miss">缺失</span>'
  : `<span class="dx-mini-temp"><b style="color:${levelColor(v)}">${num(v, 1)}${suffix}</b><span class="dx-mini-bar"><i style="width:${clampPct(v).toFixed(0)}%;background:${levelColor(v)}"></i></span></span>`;
export const starsHtml = (stars) => stars == null ? '<span class="dx-muted">[缺失]</span>'
  : `<span class="dx-stars" title="${num(stars, 1)} / 5★"><span>★★★★★</span><span class="dx-stars-fg" style="width:${clampPct(stars * 20).toFixed(1)}%">★★★★★</span></span>`;
export const detailsBox = (summary, lines, cls = 'dx-details', style = '') =>
  `<details class="${cls}"${style ? ` style="${style}"` : ''}><summary>${summary}</summary><div class="dx-details-body">${lines.filter(Boolean).map((l) => (l.startsWith('<div') ? l : `<div>${l}</div>`)).join('')}</div></details>`;

export function describeDxFreshness(meta, data) {
  const b1 = data?.branch1 || {}, b3 = data?.branch3 || {}, macro = data?.macro || {};
  const gen = String(data?.generated_at || meta?.generated_at || '').trim();
  const qTime = String(b3.as_of || b3.quote_date || '—').replace('T', ' ').slice(0, 16);
  const br = meta?.branches || {};
  const isStale = Boolean(br.branch1?.stale || br.branch3?.stale);
  const detail = `${b1.as_of || '—'}${gen ? ' · ' + gen.slice(5, 16) : ''}`;
  const tip = `看板 ${b1.as_of || '—'} · 行情 ${qTime} · 宏观 ${macro.as_of || '—'}${gen ? ' · 生成 ' + gen : ''}`;
  return isStale ? { state: 'stale', badge: '偏旧警示', detail, tip } : { state: 'fresh', badge: '产物新鲜', detail, tip };
}

export function buildValuationCrossMap(valResp) {
  const map = new Map();
  if (!valResp || typeof valResp !== 'object' || valResp.ok === false) return map;
  const payload = valResp.data && typeof valResp.data === 'object' ? valResp.data : valResp;
  const pool = Array.isArray(payload.pool) ? payload.pool : [];
  const rev = payload.revision && typeof payload.revision === 'object' ? payload.revision : null;
  if (!pool.length && !rev) return map;

  const thr = Number(rev?.dist?.move_thr_pct) > 0 ? Number(rev.dist.move_thr_pct) : 0.5;
  const revMap = new Map();
  const collectRev = (arr, fallbackDir) => {
    for (const it of Array.isArray(arr) ? arr : []) {
      const c = normCode6(it?.code);
      if (!/^\d{6}$/.test(c) || revMap.has(c)) continue;
      const pct = _toNum(it.chg_pct ?? it.raw_pct ?? it.neutral_pct);
      const dir = it.cls === 'up' || (pct !== null && pct > thr) ? 'up'
        : (it.cls === 'down' || (pct !== null && pct < -thr) ? 'down' : (fallbackDir || 'flat'));
      const label = dir === 'up' ? '预期上修' : (dir === 'down' ? '预期下修' : '预期持平');
      revMap.set(c, { dir, label, pct });
    }
  };
  if (rev) {
    collectRev(rev.items || rev.rows, null);
    collectRev(rev.up_top, 'up');
    collectRev(rev.down_top, 'down');
    collectRev(rev.neutral?.revealed_list, null);
    collectRev(rev.neutral?.camouflage_list, null);
  }

  const poolMap = new Map();
  for (const r of pool) { const c = normCode6(r?.code); if (/^\d{6}$/.test(c)) poolMap.set(c, r); }
  const allCodes = new Set([...poolMap.keys(), ...revMap.keys()]);

  for (const c of allCodes) {
    const r = poolMap.get(c) || {}, rv = revMap.get(c) || null;
    const peg = _toNum(r.peg), pegCagr = _toNum(r.peg_cagr), peFwd = _toNum(r.pe_fwd), gPct = _toNum(r.g_pct), cagr = _toNum(r.cagr_fwd2y_pct);
    if (peg === null && !rv && gPct === null && peFwd === null) continue;
    const isNegG = gPct !== null && gPct < 0;
    const revDir = rv ? rv.dir : 'flat';
    const revLabel = rv ? rv.label : (isNegG ? '预期负增' : (rev?.ok ? '未上榜' : (gPct !== null ? `G${sgn(gPct, 0)}%` : '待观测')));
    const isTrap = revDir === 'down';
    const pegTxt = peg !== null ? `PEG ${peg.toFixed(2)}` : (peFwd !== null ? `前PE ${peFwd.toFixed(1)}` : 'PEG —');
    const badge = `${isTrap ? '⚠ ' : ''}${pegTxt} · ${revLabel}`;
    const cls = isTrap ? 'trap' : (peg !== null && peg <= 1 && revDir === 'up' ? 'prime' : ((peg !== null && peg <= 1.2) || revDir === 'up' ? 'good' : 'neutral'));
    const tipParts = [
      `前向 ${pegTxt}${pegCagr !== null ? `（2Y口径 ${pegCagr.toFixed(2)}）` : ''}`,
      peFwd !== null ? `前向PE ${peFwd.toFixed(1)}x` : '',
      gPct !== null ? `明年预期G ${sgn(gPct, 1)}%` : '',
      cagr !== null ? `2Y CAGR ${sgn(cagr, 1)}%` : '',
      rv ? `${rv.label}${rv.pct !== null ? ` ${sgn(rv.pct, 2)}%` : ''}` : revLabel,
      r.analyst_count != null ? `机构 ${r.analyst_count} 家` : '',
      isTrap ? '警惕低PE高股息但盈利预期下修的价值陷阱' : (isNegG ? '一致预期负增长但未命中预期下修雷达榜，请待核实' : ''),
    ].filter(Boolean);
    map.set(c, { code: c, peg, pegCagr, peFwd, gPct, revDir, revLabel, revPct: rv?.pct ?? null, isTrap, cls, badge, tip: tipParts.join(' ｜ ') });
  }
  return map;
}

export function mktTag(code, market) {
  const c = String(code || '');
  if (c.startsWith('688') || market === '科创板') return ['科', 'kc'];
  if (c.startsWith('300') || c.startsWith('301') || market === '创业板') return ['创', 'cy'];
  return (c.startsWith('6') || market === '沪市主板') ? ['沪', 'sh'] : ['深', 'sz'];
}
export const parseInputNumber = (el) => { const v = Number(String(el.value || '').replace(/[%,\s]/g, '')); return isFinite(v) ? v : null; };
export const readFavs = () => { try { const raw = JSON.parse(localStorage.getItem(LS_FAVS) || '[]'); return new Set(Array.isArray(raw) ? raw.map(String) : []); } catch (e) { return new Set(); } };
export const writeFavs = (set) => { try { localStorage.setItem(LS_FAVS, JSON.stringify([...set])); } catch (e) { /* ignore */ } };

export function thermoBarHtml(val, label, tall) {
  const c = clampPct(val == null ? 0 : Number(val)), bl = Math.max(7, Math.min(93, c));
  return `<div class="dx-thermo-box"><div class="dx-thermo-bubble" style="left:${bl.toFixed(1)}%">${esc(label || `${num(val, 1)} 分`)}</div>`
    + `<div class="dx-thermo-track${tall ? ' tall' : ''}"><i class="dx-thermo-needle" style="left:${c.toFixed(1)}%"></i></div>`
    + '<div class="dx-thermo-marks"><span>0 钻石底</span><span style="left:25%">25 婴儿底</span><span style="left:45%">45 合理</span><span style="left:65%">65 过热</span><span>100 地球顶</span></div></div>';
}

const _SIG_COOL = new Set(['增持', '入场', '极度恐惧', '偏冷']);
const _SIG_HOT = new Set(['减持', '退出', '偏热', '极度贪婪']);
export const sigBadgeHtml = (val) => {
  const s = String(val || '中性');
  return `<span class="dx-sig-badge ${_SIG_COOL.has(s) ? 'cool' : (_SIG_HOT.has(s) ? 'hot' : 'mid')}">${esc(s)}</span>`;
};

const _DX_IDX_MAP = {
  '000001': ['000001.SH', true], '000016': ['000016.SH', true], '000300': ['000300.SH', true],
  '000688': ['000688.SH', true], '000905': ['000905.SH', true], '000852': ['000852.SH', true],
  '399001': ['399001.SZ', true], '399006': ['399006.SZ', true], '399330': ['399330.SZ', true],
  '899050': ['899050.BJ', true],
  '931643': ['931643.CSI', false], '932000': ['932000.CSI', false],
  '000985': ['000985.CSI', false], '000922': ['000922.CSI', false],
};
export function indexCodeMeta(code) {
  const c = String(code || '').trim().toUpperCase();
  if (_DX_IDX_MAP[c]) return { tsCode: _DX_IDX_MAP[c][0], kline: _DX_IDX_MAP[c][1] };
  if (/^\d{6}\.(SH|SZ|BJ)$/.test(c)) return { tsCode: c, kline: true };
  return { tsCode: c ? `${c}.CSI` : '', kline: false };
}
