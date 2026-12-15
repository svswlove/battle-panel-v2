/**
 * K线 v2 副图内联图例层与主图 HUD 实时数值提取器（纯 ESM，零裸色值，Node 可导入）。
 * 依 LC v5 各 pane 实测高度定位每条副图图例，随十字线/缩放/拖分隔条/双击独享同步刷新。
 */

import { calcYellowWhite, isNeedleSignal } from './indicators_calc.js?v=0.9.72';

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const finite = (v) => (v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);

function fmtYi(v) {
  const n = finite(v);
  if (n == null) return '—';
  const a = Math.abs(n);
  if (a >= 1e8) return (n / 1e8).toFixed(2) + '亿';
  if (a >= 1e4) return (n / 1e4).toFixed(1) + '万';
  return n.toFixed(0);
}
function fmtSignedYi(v) {
  const n = finite(v);
  if (n == null) return '—';
  const s = fmtYi(n);
  return n > 0 ? ('+' + s) : s;
}
const fmtFix = (v, d) => { const n = finite(v); return n == null ? '—' : n.toFixed(d); };
const fmtInt = (v) => { const n = finite(v); return n == null ? '—' : Math.round(n).toString(); };

/** 合并后端预热黄白线与全序列前端重算，消除翻页拼接边界的 null 断层与 EMA 跳变。 */
export function reconcileYellowWhite(bars, stitched) {
  const arr = Array.isArray(bars) ? bars : [];
  const calc = calcYellowWhite(arr);
  const yellow = arr.map((b, i) => (calc.yellow[i] != null ? calc.yellow[i] : (b && b.yellow != null ? b.yellow : null)));
  const white = arr.map((b, i) => (stitched && i >= 20 ? calc.white[i] : (b && b.white != null ? b.white : calc.white[i])));
  return { yellow, white };
}

/** 补齐翻页拼接后 AMV MA10 在页边界的 9 根 null 断层。 */
export function reconcileAmvMa(bars) {
  const arr = Array.isArray(bars) ? bars : [];
  const out = new Array(arr.length).fill(null);
  const win = [];
  for (let i = 0; i < arr.length; i += 1) {
    const v = arr[i] && arr[i].amv != null && Number.isFinite(Number(arr[i].amv)) ? Number(arr[i].amv) : null;
    if (v != null) { win.push(v); if (win.length > 10) win.shift(); }
    const calc = (v != null && win.length === 10) ? Number((win.reduce((a, x) => a + x, 0) / 10).toFixed(2)) : null;
    out[i] = calc != null ? calc : (arr[i] && arr[i].amvMa != null ? arr[i].amvMa : null);
  }
  return out;
}

/** 提取主图指定 K 线位置的全量指标实时读数（供左上角 candleHudLine2 展示）。 */
export function buildCandleHudIndicators(ind, idx) {
  const o = ind || {};
  const len = Array.isArray(o.yellow) ? o.yellow.length : (Array.isArray(o.white) ? o.white.length : 0);
  const i = (idx == null || idx < 0 || idx >= len) ? (len - 1) : idx;
  if (i < 0) return { yellow: null, white: null, ma: [], ma2: [], boll: null, supertrend: null, chanlun: null };
  const mapMa = (arr) => (Array.isArray(arr) ? arr.map((sp) => ({
    label: sp.label || '', color: sp.color || 'var(--accent)', val: finite(sp.values && sp.values[i]),
  })) : []);
  let boll = null;
  if (o.boll) {
    boll = { up: finite(o.boll.up && o.boll.up[i]), mid: finite(o.boll.mid && o.boll.mid[i]), dn: finite(o.boll.dn && o.boll.dn[i]) };
  }
  let supertrend = null;
  if (o.supertrend && Array.isArray(o.supertrend.dir)) {
    const dir = o.supertrend.dir[i];
    const val = dir === 1 ? finite(o.supertrend.lower && o.supertrend.lower[i]) : finite(o.supertrend.upper && o.supertrend.upper[i]);
    supertrend = { dir, val };
  }
  let chanlun = null;
  if (o.chanlun) {
    chanlun = {
      pens: Array.isArray(o.chanlun.pens) ? o.chanlun.pens.length : 0,
      segs: Array.isArray(o.chanlun.segs) ? o.chanlun.segs.length : 0,
    };
  }
  return {
    yellow: finite(o.yellow && o.yellow[i]),
    white: finite(o.white && o.white[i]),
    ma: mapMa(o.ma),
    ma2: mapMa(o.ma2),
    boll,
    supertrend,
    chanlun,
  };
}

/** 按 LC 各副图 pane 高度与激活清单构建纯数据图例行（供 DOM 渲染与 Node 单测）。 */
export function buildSubLegendRows(snap) {
  const s = snap || {};
  const panes = Array.isArray(s.panes) ? s.panes : [];
  const keys = Array.isArray(s.keys) ? s.keys : [];
  const kd = Array.isArray(s.kd) ? s.kd : [];
  const ind = s.ind || {};
  if (!panes.length || !keys.length || !kd.length) return [];
  const i = (s.idx == null || s.idx < 0 || s.idx >= kd.length) ? (kd.length - 1) : s.idx;
  const b = kd[i] || {};
  const solo = Number(s.solo);
  const rows = [];
  let acc = Number(panes[0]) || 0;

  for (let kIdx = 0; kIdx < keys.length; kIdx += 1) {
    const pi = kIdx + 1;
    const h = Number(panes[pi]) || 0;
    const top = Math.round(acc + 3);
    acc += h;
    if (solo > 0 && pi !== solo) continue;
    if (h > 0 && h < 18) continue;
    const key = keys[kIdx];
    const parts = [];
    if (key === 'amount') {
      parts.push({ label: '成交额', val: fmtYi(b.amount), color: 'var(--dim)' });
      parts.push({ label: 'MA10', val: fmtYi(ind.amountMA10 && ind.amountMA10[i]), color: 'var(--accent)' });
      parts.push({ label: 'MA20', val: fmtYi(ind.amountMA20 && ind.amountMA20[i]), color: 'var(--mf-orange)' });
      const virt = s.virt;
      const vp = virt ? (virt.progress != null ? virt.progress : virt.p) : null;
      if (virt && i === virt.idx && finite(b.amount) > 0 && vp > 0.02 && vp < 0.999) {
        const est = virt.estimatedAmount != null ? virt.estimatedAmount : (b.amount / vp);
        parts.push({ label: '虚拟', val: fmtYi(est), color: 'var(--accent)' });
      }
    } else if (key === 'amv') {
      parts.push({ label: '活跃市值', val: fmtInt(b.amv), color: 'var(--up)' });
      parts.push({ label: 'MA10', val: fmtInt(b.amvMa), color: 'var(--warn)' });
      parts.push({ label: '白线', val: fmtInt(b.amvWhite), color: 'var(--fg)' });
      const pct = finite(ind.amvPct && ind.amvPct.smoothed && ind.amvPct.smoothed[i]);
      if (pct != null) parts.push({ label: '分位', val: Math.round(pct) + '%', color: 'var(--dim)' });
    } else if (key === 'kdj') {
      const classic = s.chartStyle === 'classic';
      const sh = finite(ind.kdj && ind.kdj.stochShort && ind.kdj.stochShort[i]);
      const lg = finite(ind.kdj && ind.kdj.stochLong && ind.kdj.stochLong[i]);
      parts.push({ label: 'KDJ', val: '', color: 'var(--dim)' });
      if (classic) {
        parts.push({ label: 'J', val: fmtFix(ind.kdj && ind.kdj.j && ind.kdj.j[i], 1), color: 'var(--signal-main)' });
        parts.push({ label: '短', val: fmtFix(sh, 1), color: 'var(--cyan-300)' });
        parts.push({ label: '长', val: fmtFix(lg, 1), color: 'var(--warn)' });
      } else {
        parts.push({ label: 'K', val: fmtFix(ind.kdj && ind.kdj.k && ind.kdj.k[i], 1), color: 'var(--fg)' });
        parts.push({ label: 'D', val: fmtFix(ind.kdj && ind.kdj.d && ind.kdj.d[i], 1), color: 'var(--warn)' });
        parts.push({ label: 'J', val: fmtFix(ind.kdj && ind.kdj.j && ind.kdj.j[i], 1), color: 'var(--signal-main)' });
        parts.push({ label: '长', val: fmtFix(lg, 1), color: 'var(--warn)' });
        parts.push({ label: '短', val: fmtFix(sh, 1), color: 'var(--cyan-300)' });
        if (isNeedleSignal(sh, lg)) parts.push({ label: '单针B', val: '', color: 'var(--up)' });
      }
    } else if (key === 'brick') {
      const bc = ind.brick && ind.brick.candles && ind.brick.candles[i];
      const up = !bc || bc.close >= bc.open;
      parts.push({ label: '砖形图', val: fmtFix(ind.brick && ind.brick.values && ind.brick.values[i], 2), color: up ? 'var(--up)' : 'var(--down)' });
    } else if (key === 'macd') {
      const hv = finite(ind.macd && ind.macd.hist && ind.macd.hist[i]);
      parts.push({ label: 'MACD', val: '', color: 'var(--dim)' });
      parts.push({ label: 'DIF', val: fmtFix(ind.macd && ind.macd.dif && ind.macd.dif[i], 2), color: 'var(--accent)' });
      parts.push({ label: 'DEA', val: fmtFix(ind.macd && ind.macd.dea && ind.macd.dea[i], 2), color: 'var(--warn)' });
      parts.push({ label: '柱', val: fmtFix(hv, 2), color: (hv != null && hv < 0) ? 'var(--down)' : 'var(--up)' });
    } else if (key === 'rsi') {
      (ind.rsiLines || []).forEach((l, rIdx) => {
        const val = ind.rsi && ind.rsi[rIdx] ? ind.rsi[rIdx][i] : null;
        parts.push({ label: l.label || ('RSI' + l.period), val: fmtFix(val, 1), color: l.color || 'var(--accent)' });
      });
    } else if (key === 'tianyan') {
      const ty = ind.tianyan;
      if (ty && ty.activeKind === 'l2') {
        const v = finite(ty.values && ty.values[i]);
        const r = finite(ty.dailyRatio && ty.dailyRatio[i]);
        parts.push({ label: '天眼·L2', val: v == null ? '—' : (v > 0 ? '+' + v.toFixed(2) : v.toFixed(2)), color: 'var(--purple-300)' });
        if (r != null) parts.push({ label: '日比', val: (r >= 0 ? '+' : '') + (r * 100).toFixed(1) + '%', color: r >= 0 ? 'var(--up)' : 'var(--down)' });
        if (ty.intradayPatched) parts.push({ label: '盘中', val: '', color: 'var(--accent)' });
        if (ty.statusTag) parts.push({ label: ty.statusTag, val: '', color: 'var(--dim)' });
      } else if (ty && ty.activeKind === 'kline') {
        const v = finite(ty.values && ty.values[i]);
        const dl = finite(ty.delta && ty.delta[i]);
        parts.push({ label: '天眼·K线', val: fmtYi(v), color: 'var(--up)' });
        if (dl != null) parts.push({ label: '增', val: dl === 0 ? '平' : fmtSignedYi(dl), color: dl > 0 ? 'var(--up)' : (dl < 0 ? 'var(--down)' : 'var(--dim)') });
        if (ty.fallbackReason) parts.push({ label: ty.fallbackReason, val: '', color: 'var(--dim)' });
        if (ty.statusTag) parts.push({ label: ty.statusTag, val: '', color: 'var(--dim)' });
      } else {
        parts.push({ label: '天眼·L2', val: (ty && ty.fallbackReason) || '不可用', color: 'var(--warn)' });
      }
    }
    if (parts.length) rows.push({ key, top, solo: solo === pi, parts });
  }
  return rows;
}

/** 挂载 K 线副图图例容器，按签名去重避免无意义重排。 */
export function createSubLegend(containerEl) {
  if (!containerEl || !containerEl.ownerDocument) return { update() {}, destroy() {} };
  const doc = containerEl.ownerDocument;
  const host = doc.createElement('div');
  host.className = 'klv2-sub-legends';
  host.setAttribute('aria-hidden', 'true');
  containerEl.appendChild(host);
  let lastHtml = '';
  return {
    update(snap) {
      const rows = buildSubLegendRows(snap);
      const html = rows.map((r) => {
        const segs = r.parts.map((p) => {
          const txt = p.val ? (esc(p.label) + ' ' + esc(p.val)) : esc(p.label);
          return `<span style="color:${esc(p.color)}">${txt}</span>`;
        }).join('');
        return `<div class="klv2-sub-hud" data-sub-key="${esc(r.key)}" style="top:${r.top}px">${segs}${r.solo ? '<span class="klv2-sub-solo">双击还原</span>' : ''}</div>`;
      }).join('');
      if (html === lastHtml) return;
      lastHtml = html;
      host.innerHTML = html;
    },
    destroy() {
      lastHtml = '';
      if (host.parentNode) host.parentNode.removeChild(host);
    },
  };
}
