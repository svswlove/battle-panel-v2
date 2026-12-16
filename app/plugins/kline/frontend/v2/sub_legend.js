/**
 * K线 v2 副图内联图例层与主图 HUD 实时数值提取器（纯 ESM，零裸色值，Node 可导入）。
 */
import { calcYellowWhite, isNeedleSignal } from './indicators_calc.js?v=0.9.72';

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const finite = (v) => (v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);
const fmtYi = (v) => { const n = finite(v); if (n == null) return '—'; const a = Math.abs(n); return a >= 1e8 ? (n / 1e8).toFixed(2) + '亿' : (a >= 1e4 ? (n / 1e4).toFixed(1) + '万' : n.toFixed(0)); };
const fmtSignedYi = (v) => { const n = finite(v); return n == null ? '—' : ((n > 0 ? '+' : '') + fmtYi(n)); };
const fmtFix = (v, d) => { const n = finite(v); return n == null ? '—' : n.toFixed(d); };
const fmtInt = (v) => { const n = finite(v); return n == null ? '—' : Math.round(n).toString(); };

export function reconcileYellowWhite(bars, stitched) {
  const arr = Array.isArray(bars) ? bars : [], calc = calcYellowWhite(arr);
  return {
    yellow: arr.map((b, i) => (calc.yellow[i] ?? b?.yellow ?? null)),
    white: arr.map((b, i) => (stitched && i >= 20 ? calc.white[i] : (b?.white ?? calc.white[i]))),
  };
}

export function reconcileAmvMa(bars) {
  const arr = Array.isArray(bars) ? bars : [], win = [];
  return arr.map((b) => {
    const v = finite(b?.amv);
    if (v != null) { win.push(v); if (win.length > 10) win.shift(); }
    const calc = (v != null && win.length === 10) ? Number((win.reduce((a, x) => a + x, 0) / 10).toFixed(2)) : null;
    return calc ?? b?.amvMa ?? null;
  });
}

export function buildCandleHudIndicators(ind, idx) {
  const o = ind || {}, len = Array.isArray(o.yellow) ? o.yellow.length : (Array.isArray(o.white) ? o.white.length : 0);
  const i = (idx == null || idx < 0 || idx >= len) ? (len - 1) : idx;
  if (i < 0) return { yellow: null, white: null, ma: [], ma2: [], boll: null, supertrend: null, chanlun: null };
  const mapMa = (a) => (Array.isArray(a) ? a.map((sp) => ({ label: sp.label || '', color: sp.color || 'var(--accent)', val: finite(sp.values?.[i]) })) : []);
  const dir = o.supertrend?.dir?.[i];
  return {
    yellow: finite(o.yellow?.[i]), white: finite(o.white?.[i]), ma: mapMa(o.ma), ma2: mapMa(o.ma2),
    boll: o.boll ? { up: finite(o.boll.up?.[i]), mid: finite(o.boll.mid?.[i]), dn: finite(o.boll.dn?.[i]) } : null,
    supertrend: Array.isArray(o.supertrend?.dir) ? { dir, val: finite(dir === 1 ? o.supertrend.lower?.[i] : o.supertrend.upper?.[i]) } : null,
    chanlun: o.chanlun ? { pens: o.chanlun.pens?.length || 0, segs: o.chanlun.segs?.length || 0 } : null,
  };
}

export function buildSubLegendRows(snap) {
  const s = snap || {}, panes = Array.isArray(s.panes) ? s.panes : [], keys = Array.isArray(s.keys) ? s.keys : [], kd = Array.isArray(s.kd) ? s.kd : [];
  if (!panes.length || !keys.length || !kd.length) return [];
  const ind = s.ind || {}, i = (s.idx == null || s.idx < 0 || s.idx >= kd.length) ? (kd.length - 1) : s.idx;
  const b = kd[i] || {}, solo = Number(s.solo), rows = [];
  let acc = Number(panes[0]) || 0;

  keys.forEach((key, kIdx) => {
    const pi = kIdx + 1, h = Number(panes[pi]) || 0, top = Math.round(acc + 3); acc += h;
    if ((solo > 0 && pi !== solo) || (h > 0 && h < 18)) return;
    const parts = [], add = (label, val, color) => parts.push({ label, val, color });
    if (key === 'amount') {
      add('成交额', fmtYi(b.amount), 'var(--dim)'); add('MA10', fmtYi(ind.amountMA10?.[i]), 'var(--accent)'); add('MA20', fmtYi(ind.amountMA20?.[i]), 'var(--mf-orange)');
      const virt = s.virt, vp = virt ? (virt.progress ?? virt.p) : null;
      if (virt && i === virt.idx && finite(b.amount) > 0 && vp > 0.02 && vp < 0.999) add('虚拟', fmtYi(virt.estimatedAmount ?? (b.amount / vp)), 'var(--accent)');
    } else if (key === 'amv') {
      add('活跃市值', fmtInt(b.amv), 'var(--up)'); add('MA10', fmtInt(b.amvMa), 'var(--warn)'); add('白线', fmtInt(b.amvWhite), 'var(--fg)');
      const pct = finite(ind.amvPct?.smoothed?.[i]); if (pct != null) add('分位', Math.round(pct) + '%', 'var(--dim)');
    } else if (key === 'kdj') {
      const sh = finite(ind.kdj?.stochShort?.[i]), lg = finite(ind.kdj?.stochLong?.[i]);
      add('KDJ', '', 'var(--dim)');
      if (s.chartStyle === 'classic') {
        add('J', fmtFix(ind.kdj?.j?.[i], 1), 'var(--signal-main)'); add('短', fmtFix(sh, 1), 'var(--cyan-300)'); add('长', fmtFix(lg, 1), 'var(--warn)');
      } else {
        add('K', fmtFix(ind.kdj?.k?.[i], 1), 'var(--fg)'); add('D', fmtFix(ind.kdj?.d?.[i], 1), 'var(--warn)');
        add('J', fmtFix(ind.kdj?.j?.[i], 1), 'var(--signal-main)'); add('长', fmtFix(lg, 1), 'var(--warn)'); add('短', fmtFix(sh, 1), 'var(--cyan-300)');
        if (isNeedleSignal(sh, lg)) add('单针B', '', 'var(--up)');
      }
    } else if (key === 'brick') {
      const bc = ind.brick?.candles?.[i];
      add('砖形图', fmtFix(ind.brick?.values?.[i], 2), (!bc || bc.close >= bc.open) ? 'var(--up)' : 'var(--down)');
    } else if (key === 'macd') {
      const hv = finite(ind.macd?.hist?.[i]);
      add('MACD', '', 'var(--dim)'); add('DIF', fmtFix(ind.macd?.dif?.[i], 2), 'var(--accent)'); add('DEA', fmtFix(ind.macd?.dea?.[i], 2), 'var(--warn)');
      add('柱', fmtFix(hv, 2), (hv != null && hv < 0) ? 'var(--down)' : 'var(--up)');
    } else if (key === 'rsi') {
      (ind.rsiLines || []).forEach((l, rIdx) => add(l.label || ('RSI' + l.period), fmtFix(ind.rsi?.[rIdx]?.[i], 1), l.color || 'var(--accent)'));
    } else if (key === 'tianyan') {
      const ty = ind.tianyan;
      if (ty?.activeKind === 'l2') {
        const v = finite(ty.values?.[i]), r = finite(ty.dailyRatio?.[i]);
        add('天眼·L2', v == null ? '—' : ((v > 0 ? '+' : '') + v.toFixed(2)), 'var(--purple-300)');
        if (r != null) add('日比', (r >= 0 ? '+' : '') + (r * 100).toFixed(1) + '%', r >= 0 ? 'var(--up)' : 'var(--down)');
        if (ty.intradayPatched) add('盘中', '', 'var(--accent)');
        if (ty.statusTag) add(ty.statusTag, '', 'var(--dim)');
      } else if (ty?.activeKind === 'kline') {
        const dl = finite(ty.delta?.[i]);
        add('天眼·K线', fmtYi(finite(ty.values?.[i])), 'var(--up)');
        if (dl != null) add('增', dl === 0 ? '平' : fmtSignedYi(dl), dl > 0 ? 'var(--up)' : (dl < 0 ? 'var(--down)' : 'var(--dim)'));
        if (ty.fallbackReason) add(ty.fallbackReason, '', 'var(--dim)');
        if (ty.statusTag) add(ty.statusTag, '', 'var(--dim)');
      } else add('天眼·L2', ty?.fallbackReason || '不可用', 'var(--warn)');
    }
    if (parts.length) rows.push({ key, top, solo: solo === pi, parts });
  });
  return rows;
}

export function createSubLegend(containerEl) {
  if (!containerEl?.ownerDocument) return { update() {}, destroy() {} };
  const host = containerEl.ownerDocument.createElement('div');
  host.className = 'klv2-sub-legends'; host.setAttribute('aria-hidden', 'true');
  containerEl.appendChild(host);
  let lastHtml = '';
  return {
    update(snap) {
      const html = buildSubLegendRows(snap).map((r) => {
        const segs = r.parts.map((p) => `<span style="color:${esc(p.color)}">${p.val ? (esc(p.label) + ' ' + esc(p.val)) : esc(p.label)}</span>`).join('');
        return `<div class="klv2-sub-hud" data-sub-key="${esc(r.key)}" style="top:${r.top}px">${segs}${r.solo ? '<span class="klv2-sub-solo">双击还原</span>' : ''}</div>`;
      }).join('');
      if (html !== lastHtml) { lastHtml = html; host.innerHTML = html; }
    },
    destroy() { lastHtml = ''; host.parentNode?.removeChild(host); },
  };
}
