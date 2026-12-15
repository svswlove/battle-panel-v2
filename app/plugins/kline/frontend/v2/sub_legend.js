/**
 * K线 v2 副图内联图例层与主图 HUD 实时数值提取器（纯 ESM，零裸色值，Node 可导入）。
 * 依 LC v5 各 pane 实测高度定位每条副图图例，随十字线/缩放/拖分隔条/双击独享同步刷新。
 */

import { calcYellowWhite, isNeedleSignal } from './indicators_calc.js?v=0.9.72';
import { calcChipProfitSeries } from './chips_calc.js?v=0.9.72';

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const finite = (v) => (v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const TUG_POS_KEY = 'v2.kline.tugPos';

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

/** 计算多空博弈三件套核心指标：呼吸云推力 thrust、强博弈锚点 climaxes、四维拔河 tug（纯函数，Node 可单测）。 */
export function calcBullBearMetrics(bars, yellow, white, chipOpts) {
  const arr = Array.isArray(bars) ? bars : [];
  const n = arr.length;
  if (!n) return { thrust: [], climaxes: [], tug: [] };
  const chipSeries = calcChipProfitSeries(arr, chipOpts);
  let amtSum = 0; let amtCnt = 0;
  const clv = new Array(n);
  for (let i = 0; i < n; i += 1) {
    const b = arr[i] || {};
    const a = finite(b.amount);
    if (a != null && a > 0) { amtSum += a; amtCnt += 1; }
    const c = finite(b.close) ?? 0;
    const h = finite(b.high) ?? c;
    const l = finite(b.low) ?? c;
    clv[i] = h > l ? clamp(((c - l) - (h - c)) / (h - l), -1, 1) : 0;
  }
  const avgAmt = amtCnt > 0 ? (amtSum / amtCnt) : 1;
  const mfTugNorm = Math.max(1500, (avgAmt / 1e4) * 0.12);
  const thrust = new Array(n);
  const climaxes = new Array(n);
  const climaxReasons = new Array(n);
  const tug = new Array(n);

  for (let i = 0; i < n; i += 1) {
    const s5 = Math.max(0, i - 4);
    let thSum = 0; let thW = 0;
    let cdSum = 0; let cdW = 0;
    let mfSum = 0; let mfW = 0;
    for (let k = s5; k <= i; k += 1) {
      const bk = arr[k] || {};
      const ak = finite(bk.amount);
      const effAmt = (ak != null && ak > 0) ? ak : avgAmt;
      const volW = clamp(effAmt / avgAmt, 0.4, 2.5);
      const rw = 1 + (k - s5) * 0.35;
      const mfk = finite(bk.mfMain);
      let raw;
      if (mfk != null) {
        const mfSig = clamp(mfk / ((effAmt / 1e4) * 0.12 + 1), -1, 1);
        raw = clv[k] * 0.45 * Math.min(1.6, volW) + mfSig * 0.55;
        mfSum += clamp(mfk / mfTugNorm, -1, 1) * rw;
        mfW += rw;
      } else {
        raw = clv[k] * Math.min(1.5, volW) * 0.85;
      }
      thSum += raw * rw; thW += rw;
      cdSum += clv[k] * volW; cdW += volW;
    }
    thrust[i] = thW > 0 ? clamp(thSum / thW, -1, 1) : 0;

    const b = arr[i] || {};
    const c = finite(b.close) ?? 0;
    const o = finite(b.open) ?? c;
    const h = finite(b.high) ?? c;
    const l = finite(b.low) ?? c;
    const amt = finite(b.amount) || 0;
    const rng = h - l;
    let cx = 0; let clObj = null;
    if (avgAmt > 0 && amt / avgAmt >= 1.25 && rng > 0) {
      const loWick = (Math.min(o, c) - l) / rng;
      const hiWick = (h - Math.max(o, c)) / rng;
      const mfb = finite(b.mfMain);
      const mfPos = mfb != null ? mfb > 0 : (c >= o);
      const mfNeg = mfb != null ? mfb < 0 : (c < o);
      if ((clv[i] > 0.52 || loWick > 0.38) && mfPos && c >= o) cx = 1;
      else if ((clv[i] < -0.45 || hiWick > 0.42) && mfNeg) cx = -1;
      if (cx !== 0) {
        const closePos = Math.round(clamp((c - l) / rng, 0, 1) * 100);
        const shapeTxt = cx === 1
          ? (loWick > 0.38 ? ('下影 ' + Math.round(loWick * 100) + '%') : ('收位 ' + closePos + '%'))
          : (hiWick > 0.42 ? ('上影 ' + Math.round(hiWick * 100) + '%') : ('收位 ' + closePos + '%'));
        const label = '量 ' + (amt / avgAmt).toFixed(1) + 'x';
        const meta = [mfb != null ? ('主力 ' + fmtSignedYi(mfb * 1e4)) : '', shapeTxt].filter(Boolean).join(' · ');
        clObj = { dir: cx, label, meta };
      }
    }
    climaxes[i] = cx;
    climaxReasons[i] = clObj;

    const dCandle = Math.round(clamp(50 + (cdW > 0 ? cdSum / cdW : 0) * 48, 4, 96));
    const hasMf = mfW > 0;
    const dMf = hasMf ? Math.round(clamp(50 + (mfSum / mfW) * 48, 4, 96)) : null;

    const dChip = finite(chipSeries[i]) ?? 50;

    let y = finite(yellow && yellow[i]);
    if (y == null || !(y > 0)) {
      const s20 = Math.max(0, i - 19);
      let cSum = 0; let cCnt = 0;
      for (let k = s20; k <= i; k += 1) {
        const ck = finite(arr[k] && arr[k].close);
        if (ck != null) { cSum += ck; cCnt += 1; }
      }
      y = cCnt > 0 ? (cSum / cCnt) : c;
    }
    const wv = finite(white && white[i]);
    const wVal = (wv != null && wv > 0) ? wv : c;
    const spread = (y != null && y > 0) ? (((c - y) / y) * 100 * 0.65 + ((wVal - y) / y) * 100 * 0.35) : 0;
    const dTrend = Math.round(clamp(50 + spread * 5.2, 5, 95));

    const bull = Math.round(clamp(
      hasMf ? (dCandle * 0.26 + dMf * 0.32 + dChip * 0.22 + dTrend * 0.20) : (dCandle * 0.38 + dChip * 0.32 + dTrend * 0.30),
      6, 94
    ));
    tug[i] = { bull, bear: 100 - bull, dCandle, dMf, hasMf, dChip, dTrend, climax: clObj };
  }
  return { thrust, climaxes, climaxReasons, tug };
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

/** 挂载可拖动多空拔河微条悬浮组件（位置相对比例持久化、贴底自动上翻、事件隔离，Node 安全）。 */
export function createTugWidget(containerEl, opts) {
  if (!containerEl || !containerEl.ownerDocument) {
    return { update() {}, setTip() {}, resetPos() {}, reposition() {}, destroy() {}, el: null };
  }
  const o = opts || {};
  const doc = containerEl.ownerDocument;
  const getStore = () => {
    if (o.storage) return o.storage;
    try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch (e) { return null; }
  };
  const readPos = () => {
    try {
      const st = getStore();
      const raw = st && typeof st.getItem === 'function' ? st.getItem(TUG_POS_KEY) : null;
      if (!raw) return null;
      const p = JSON.parse(raw);
      if (p && Number.isFinite(Number(p.rx)) && Number.isFinite(Number(p.ry))) {
        return { rx: clamp(Number(p.rx), 0, 1), ry: clamp(Number(p.ry), 0, 1) };
      }
    } catch (e) { /* 忽略受限存储 */ }
    return null;
  };
  const el = doc.createElement('div');
  el.className = 'klv2-tug-widget';
  if (typeof el.setAttribute === 'function') el.setAttribute('data-el', 'tugWidget');
  if (el.dataset) el.dataset.el = 'tugWidget';
  el.hidden = true;
  containerEl.appendChild(el);
  const tipEl = doc.createElement('div');
  tipEl.className = 'klv2-climax-tip';
  if (typeof tipEl.setAttribute === 'function') tipEl.setAttribute('data-el', 'climaxTip');
  if (tipEl.dataset) tipEl.dataset.el = 'climaxTip';
  tipEl.hidden = true;
  containerEl.appendChild(tipEl);

  const setClass = (cls, on) => {
    if (el.classList && typeof el.classList.toggle === 'function') el.classList.toggle(cls, !!on);
    else if (el.classList && typeof el.classList.add === 'function') {
      if (on) el.classList.add(cls);
      else if (typeof el.classList.remove === 'function') el.classList.remove(cls);
    }
  };

  let pos = readPos();
  let placed = false;
  let lastSig = '';
  let lastTipSig = '';
  let drag = null;

  function place() {
    const cw = Number(containerEl.clientWidth) || 0;
    const ch = Number(containerEl.clientHeight) || 0;
    if (!(cw > 0 && ch > 0)) return;
    const pw = Number(el.offsetWidth) || 152;
    const ph = Number(el.offsetHeight) || 34;
    const rawL = pos ? (pos.rx * cw) : Math.max(8, cw - pw - 78);
    const rawT = pos ? (pos.ry * ch) : 44;
    const left = Math.round(clamp(rawL, 8, Math.max(8, cw - pw - 8)));
    const top = Math.round(clamp(rawT, 8, Math.max(8, ch - ph - 8)));
    if (el.style) { el.style.left = left + 'px'; el.style.top = top + 'px'; }
    setClass('is-flip-up', top > ch * 0.62);
    placed = true;
  }

  function resetPos() {
    pos = null;
    try {
      const st = getStore();
      if (st && typeof st.removeItem === 'function') st.removeItem(TUG_POS_KEY);
    } catch (e) { /* 忽略 */ }
    place();
  }

  const stopOnly = (e) => { if (e && typeof e.stopPropagation === 'function') e.stopPropagation(); };
  const onDown = (e) => {
    if (!e || (e.button != null && e.button !== 0)) return;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (!placed) place();
    const sl = el.style ? parseFloat(el.style.left) : NaN;
    const st = el.style ? parseFloat(el.style.top) : NaN;
    const ox = Number.isFinite(sl) ? sl : (Number(el.offsetLeft) || 0);
    const oy = Number.isFinite(st) ? st : (Number(el.offsetTop) || 0);
    drag = { pid: e.pointerId, sx: Number(e.clientX) || 0, sy: Number(e.clientY) || 0, ox, oy, left: ox, top: oy, moved: false };
    setClass('is-drag', true);
    try { if (e.pointerId != null && typeof el.setPointerCapture === 'function') el.setPointerCapture(e.pointerId); } catch (err) { /* 忽略 */ }
  };
  const onMove = (e) => {
    if (!drag || !e) return;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    const dx = (Number(e.clientX) || 0) - drag.sx;
    const dy = (Number(e.clientY) || 0) - drag.sy;
    if (Math.hypot(dx, dy) >= 3) drag.moved = true;
    const cw = Number(containerEl.clientWidth) || 0;
    const ch = Number(containerEl.clientHeight) || 0;
    const pw = Number(el.offsetWidth) || 152;
    const ph = Number(el.offsetHeight) || 34;
    const left = Math.round(cw > 0 ? clamp(drag.ox + dx, 8, Math.max(8, cw - pw - 8)) : Math.max(8, drag.ox + dx));
    const top = Math.round(ch > 0 ? clamp(drag.oy + dy, 8, Math.max(8, ch - ph - 8)) : Math.max(8, drag.oy + dy));
    drag.left = left; drag.top = top;
    if (el.style) { el.style.left = left + 'px'; el.style.top = top + 'px'; }
    setClass('is-flip-up', ch > 0 && top > ch * 0.62);
  };
  const onUp = (e) => {
    if (!drag) return;
    if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
    const d = drag; drag = null;
    setClass('is-drag', false);
    try { if (d.pid != null && typeof el.releasePointerCapture === 'function') el.releasePointerCapture(d.pid); } catch (err) { /* 忽略 */ }
    if (d.moved) {
      const cw = Math.max(1, Number(containerEl.clientWidth) || 1);
      const ch = Math.max(1, Number(containerEl.clientHeight) || 1);
      pos = { rx: Number(clamp(d.left / cw, 0, 1).toFixed(4)), ry: Number(clamp(d.top / ch, 0, 1).toFixed(4)) };
      try {
        const st = getStore();
        if (st && typeof st.setItem === 'function') st.setItem(TUG_POS_KEY, JSON.stringify(pos));
      } catch (err) { /* 忽略 */ }
    }
  };
  const onDbl = (e) => {
    if (e && typeof e.preventDefault === 'function') e.preventDefault();
    if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
    resetPos();
  };

  const elEvs = [
    ['pointerdown', onDown], ['pointermove', onMove], ['pointerup', onUp], ['pointercancel', onUp],
    ['dblclick', onDbl], ['click', stopOnly], ['mousedown', stopOnly], ['contextmenu', stopOnly],
  ];
  const docEvs = [['pointermove', onMove], ['pointerup', onUp], ['pointercancel', onUp]];
  if (typeof el.addEventListener === 'function') elEvs.forEach(([ev, fn]) => el.addEventListener(ev, fn));
  if (typeof doc.addEventListener === 'function') docEvs.forEach(([ev, fn]) => doc.addEventListener(ev, fn));

  function setTip(tip) {
    if (!tip || !tip.label) { tipEl.hidden = true; lastTipSig = ''; return; }
    const dir = Number(tip.dir) > 0 ? 1 : -1;
    const sig = `${dir}|${tip.label}|${tip.meta || ''}`;
    if (sig !== lastTipSig) {
      lastTipSig = sig;
      tipEl.innerHTML = `<i class="klv2-ct-dot"></i><span class="klv2-ct-lbl">${esc(tip.label)}</span>${tip.meta ? `<span class="klv2-ct-meta">${esc(tip.meta)}</span>` : ''}`;
      if (tipEl.classList && typeof tipEl.classList.toggle === 'function') {
        tipEl.classList.toggle('is-up', dir > 0); tipEl.classList.toggle('is-down', dir < 0);
      }
    }
    tipEl.hidden = false;
    const cw = Number(containerEl.clientWidth) || 0;
    const ch = Number(containerEl.clientHeight) || 0;
    const tw = Number(tipEl.offsetWidth) || 172;
    const th = Number(tipEl.offsetHeight) || 24;
    const rawL = (Number(tip.x) || 0) - tw * 0.5;
    const rawT = dir > 0 ? ((Number(tip.y) || 0) + 10) : ((Number(tip.y) || 0) - th - 10);
    const left = Math.round(cw > 0 ? clamp(rawL, 8, Math.max(8, cw - tw - 72)) : Math.max(8, rawL));
    const top = Math.round(ch > 0 ? clamp(rawT, 8, Math.max(8, ch - th - 8)) : Math.max(8, rawT));
    if (tipEl.style) { tipEl.style.left = left + 'px'; tipEl.style.top = top + 'px'; }
  }

  const dimCls = (v) => (v == null ? '' : (v >= 55 ? ' class="is-up"' : (v <= 45 ? ' class="is-down"' : '')));
  function update(snap, visible) {
    if (!visible || !snap) { el.hidden = true; return; }
    const bull = clamp(Math.round(Number(snap.bull) || 50), 0, 100);
    const bear = clamp(Math.round(snap.bear != null ? Number(snap.bear) : (100 - bull)), 0, 100);
    const dC = finite(snap.dCandle); const dM = snap.hasMf ? finite(snap.dMf) : null;
    const dCh = finite(snap.dChip); const dT = finite(snap.dTrend);
    const cl = snap.climax && snap.climax.label ? snap.climax : null;
    const sig = `${bull}|${bear}|${dC ?? ''}|${dM ?? ''}|${dCh ?? ''}|${dT ?? ''}|${cl ? (cl.dir + ':' + cl.label + '|' + (cl.meta || '')) : ''}`;
    if (sig !== lastSig) {
      lastSig = sig;
      const clRow = cl ? `<span class="klv2-tug-climax ${cl.dir > 0 ? 'is-up' : 'is-down'}">● ${esc(cl.label)}${cl.meta ? ' · ' + esc(cl.meta) : ''}</span>` : '';
      el.innerHTML = `<div class="klv2-tug-top"><span class="klv2-tug-grip" title="拖动调整位置 · 双击重置">⋮⋮</span><span class="klv2-tug-lbl is-up">多 <b>${bull}</b></span><span class="klv2-tug-lbl is-down"><b>${bear}</b> 空</span></div>`
        + `<div class="klv2-tug-bar"><i class="klv2-tug-bull" style="width:${bull}%"></i><i class="klv2-tug-mid"></i><i class="klv2-tug-bear" style="width:${bear}%"></i></div>`
        + `<div class="klv2-tug-detail"><span>承接 <b${dimCls(dC)}>${dC != null ? Math.round(dC) : '—'}</b></span><span>主力 <b${dimCls(dM)}>${dM != null ? Math.round(dM) : '—'}</b></span><span>筹码 <b${dimCls(dCh)}>${dCh != null ? Math.round(dCh) + '%' : '—'}</b></span><span>趋势 <b${dimCls(dT)}>${dT != null ? Math.round(dT) : '—'}</b></span>${clRow}</div>`;
    }
    if (el.hidden) el.hidden = false;
    if (!placed) place();
  }

  return {
    update, setTip, resetPos, reposition: place, el,
    destroy() {
      drag = null; lastSig = ''; lastTipSig = '';
      if (typeof el.removeEventListener === 'function') elEvs.forEach(([ev, fn]) => el.removeEventListener(ev, fn));
      if (typeof doc.removeEventListener === 'function') docEvs.forEach(([ev, fn]) => doc.removeEventListener(ev, fn));
      if (el.parentNode) el.parentNode.removeChild(el);
      if (tipEl.parentNode) tipEl.parentNode.removeChild(tipEl);
    },
  };
}
