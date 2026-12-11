/**
 * intraday 卡 · 顶部 Hero Dual-Stage（左：A 股核心对照 ｜ 右：美日韩外盘联动 + 双向十字光标联动）。
 * 零裸色值、import 期零 DOM 副作用、每实例状态 + AbortController。
 */

import { esc, num, pct, pp, clsIt } from './format.js';
import { buildSeries, cumBySlot } from './indexgrid_calc.js';
import { injectHeroCss } from './hero.css.js';
import {
  ASHARE_SLOTS,
  ASIAN_SPECS,
  HERO_BASE_CODES,
  HERO_H,
  HERO_MB,
  HERO_ML,
  HERO_MR,
  HERO_MT,
  HERO_OVERLAY_CODES,
  HERO_VOL_H,
  HERO_W,
  OVERNIGHT_SPECS,
  aShareSlotToTime,
  asianPointsPath,
  asianTimeAtX,
  asianX,
  computeScissors,
  heroVolBars,
  lookupPointAtTime,
  slotAtX,
  slotLinePath,
  slotX,
  symmetricHalfSpan,
  timeToAShareSlot,
  yAtPct,
} from './hero_calc.js';

const HERO_MODE_KEY = 'it_hero_mode';
const PLOT_W = HERO_W - HERO_ML - HERO_MR;
const PRICE_H = HERO_H - HERO_MT - HERO_MB - HERO_VOL_H - 6;
const VOL_TOP = HERO_MT + PRICE_H + 6;

const readMode = () => {
  try { return localStorage.getItem(HERO_MODE_KEY) === 'overnight' ? 'overnight' : 'intraday'; } catch (e) { return 'intraday'; }
};
const writeMode = (m) => {
  try { localStorage.setItem(HERO_MODE_KEY, m); } catch (e) { /* ignore */ }
};

export function createState(host, opts) {
  const o = opts || {};
  return {
    host: host || null,
    api: o.api || null,
    alive: true,
    aSeries: Object.create(null),
    aBase: Object.create(null),
    aDate: '',
    baseDate: '',
    overlays: { '000300.SH': false, '399006.SZ': false },
    global: null,
    globalErr: '',
    mode: readMode(),
    hidden: Object.create(null),
    sync: null,
    dom: {},
    sigs: { L: '', R: '' },
    ac: new AbortController(),
  };
}

function pillBtn(code, label, tone, valStr, valCls, pressed, interactive, attrName, tagHtml) {
  const tag = tagHtml || '';
  if (!interactive) {
    return '<span class="it-hero-pill is-static" style="--pill-tone:' + tone + '">'
      + '<i class="it-dot"></i>'
      + '<span class="it-klink" data-open-kline="' + esc(code) + '" data-open-name="' + esc(label) + '">'
      + esc(label) + '</span>'
      + '<b class="' + valCls + '">' + esc(valStr) + '</b>' + tag + '</span>';
  }
  return '<button type="button" class="it-hero-pill" style="--pill-tone:' + tone + '" '
    + attrName + '="' + esc(code) + '" aria-pressed="' + (pressed ? 'true' : 'false') + '">'
    + '<i class="it-dot"></i><span>' + esc(label) + '</span>'
    + (valStr != null ? '<b class="' + valCls + '">' + esc(valStr) + '</b>' : '')
    + tag + '</button>';
}

function renderLeftHeader(st) {
  if (!st.dom.lHead) return;
  const sAll = st.aSeries['880008.SH'];
  const sGz = st.aSeries['399303.SZ'];
  const sci = computeScissors(sAll, sGz, null);
  const sciCls = sci.diffPp == null ? '' : (sci.diffPp >= 0 ? ' is-up' : ' is-down');
  const sciTxt = sci.diffPp == null ? '—' : pp(sci.diffPp, 2);

  const basePills = HERO_BASE_CODES.map((c) => {
    const s = st.aSeries[c.ts];
    const v = (s && s.ok) ? pct(s.lastPct, 2) : '—';
    const vc = (s && s.ok) ? clsIt(s.lastPct) : '';
    return pillBtn(c.ts, c.short, c.tone, v, vc, true, false);
  }).join('');

  const ovPills = HERO_OVERLAY_CODES.map((c) => {
    const on = !!st.overlays[c.ts];
    const s = st.aSeries[c.ts];
    const v = (on && s && s.ok) ? pct(s.lastPct, 2) : null;
    const vc = (on && s && s.ok) ? clsIt(s.lastPct) : '';
    return pillBtn(c.ts, c.name, c.tone, v, vc, on, true, 'data-hero-ov');
  }).join('');

  st.dom.lHead.innerHTML = '<div class="it-hero-top">'
    + '<div class="it-hero-title-grp"><span class="it-hero-title">A 股核心对照</span>'
    + '<span class="it-hero-sci' + sciCls + '" title="国证2000 涨跌幅 − 全A 涨跌幅">剪刀差 ' + esc(sciTxt) + '</span>'
    + '</div>'
    + '<div class="it-hero-pills">' + basePills + ovPills + '</div>'
    + '</div>';
}

function gridSvg(half, xLabels) {
  const yTop = HERO_MT;
  const yMid = yAtPct(0, half, HERO_MT, PRICE_H);
  const yBot = HERO_MT + PRICE_H;
  const xEnd = HERO_W - HERO_MR;
  const sign = half.toFixed(2);
  let out = '<line class="it-hero-grid" x1="' + HERO_ML + '" y1="' + yTop.toFixed(1) + '" x2="' + xEnd + '" y2="' + yTop.toFixed(1) + '"/>'
    + '<line class="it-hero-grid" x1="' + HERO_ML + '" y1="' + yBot.toFixed(1) + '" x2="' + xEnd + '" y2="' + yBot.toFixed(1) + '"/>'
    + '<line class="it-hero-zero-glow" x1="' + HERO_ML + '" y1="' + yMid.toFixed(1) + '" x2="' + xEnd + '" y2="' + yMid.toFixed(1) + '"/>'
    + '<line class="it-hero-zero" x1="' + HERO_ML + '" y1="' + yMid.toFixed(1) + '" x2="' + xEnd + '" y2="' + yMid.toFixed(1) + '"/>'
    + '<text class="it-hero-ytx" x="' + (HERO_ML - 5) + '" y="' + (yTop + 4).toFixed(1) + '" text-anchor="end">+' + sign + '%</text>'
    + '<text class="it-hero-ytx" x="' + (HERO_ML - 5) + '" y="' + (yMid + 3).toFixed(1) + '" text-anchor="end">0.00%</text>'
    + '<text class="it-hero-ytx" x="' + (HERO_ML - 5) + '" y="' + (yBot + 2).toFixed(1) + '" text-anchor="end">-' + sign + '%</text>';
  xLabels.forEach((lbl) => {
    out += '<text class="it-hero-xtx" x="' + lbl.x.toFixed(1) + '" y="' + (HERO_H - 5) + '" text-anchor="' + lbl.anchor + '">' + esc(lbl.text) + '</text>';
  });
  return out;
}

function renderLeftChart(st) {
  if (!st.dom.lSvg) return;
  const sAll = st.aSeries['880008.SH'];
  const sGz = st.aSeries['399303.SZ'];
  const spanInputs = [];
  if (sAll && sAll.ok) spanInputs.push(sAll.pct);
  if (sGz && sGz.ok) spanInputs.push(sGz.pct);
  HERO_OVERLAY_CODES.forEach((c) => {
    if (st.overlays[c.ts] && st.aSeries[c.ts] && st.aSeries[c.ts].ok) {
      spanInputs.push(st.aSeries[c.ts].pct);
    }
  });
  const half = symmetricHalfSpan(spanInputs);
  const vol = heroVolBars(sAll, sGz, st.aBase['880008.SH'], HERO_ML, PLOT_W, VOL_TOP, HERO_VOL_H);

  const pAll = (sAll && sAll.ok) ? slotLinePath(sAll.pct, half, HERO_ML, PLOT_W, HERO_MT, PRICE_H) : '';
  const pGz = (sGz && sGz.ok) ? slotLinePath(sGz.pct, half, HERO_ML, PLOT_W, HERO_MT, PRICE_H) : '';
  let ovPaths = '';
  HERO_OVERLAY_CODES.forEach((c) => {
    const s = st.aSeries[c.ts];
    if (!st.overlays[c.ts] || !s || !s.ok) return;
    const d = slotLinePath(s.pct, half, HERO_ML, PLOT_W, HERO_MT, PRICE_H);
    if (d) ovPaths += '<path class="it-hero-line" d="' + d + '" stroke="' + c.tone + '" stroke-width="1.3" stroke-opacity="0.9"/>';
  });

  const sig = [half, pAll.length, pGz.length, ovPaths.length, vol.up.length, vol.down.length].join('|');
  if (sig === st.sigs.L) return;
  st.sigs.L = sig;

  const xLabels = [
    { x: HERO_ML, anchor: 'start', text: '09:30' },
    { x: HERO_ML + PLOT_W * 0.25, anchor: 'middle', text: '10:30' },
    { x: HERO_ML + PLOT_W * 0.5, anchor: 'middle', text: '11:30·13:00' },
    { x: HERO_ML + PLOT_W * 0.75, anchor: 'middle', text: '14:00' },
    { x: HERO_ML + PLOT_W, anchor: 'end', text: '15:00' },
  ];
  st.dom.lSvg.innerHTML = gridSvg(half, xLabels)
    + '<path class="it-hero-vup" d="' + vol.up + '"/>'
    + '<path class="it-hero-vdown" d="' + vol.down + '"/>'
    + ovPaths
    + (pGz ? '<path class="it-hero-line" d="' + pGz + '" stroke="var(--mf-orange)" stroke-width="1.8"/>' : '')
    + (pAll ? '<path class="it-hero-line" d="' + pAll + '" stroke="var(--accent)" stroke-width="2.1"/>' : '')
    + '<g class="it-hero-cross" hidden><line class="it-hero-cross-v" x1="0" y1="' + HERO_MT + '" x2="0" y2="' + (HERO_H - HERO_MB) + '"/></g>';

  if (st.dom.lFoot) {
    const dTxt = st.aDate ? ('数据日 ' + st.aDate) : '分时待就绪';
    const rTxt = vol.ratio != null ? (' · 较昨同刻量比 ×' + vol.ratio.toFixed(2)) : '';
    st.dom.lFoot.innerHTML = '<span>' + esc(dTxt + rTxt) + '</span><span>底部柱：分钟成交额（红放量 / 绿缩量）</span>';
  }
}

function renderRightHeader(st) {
  if (!st.dom.rHead) return;
  const g = st.global;
  const isIntra = st.mode !== 'overnight';
  const specs = isIntra ? ASIAN_SPECS : OVERNIGHT_SPECS;
  const seriesMap = isIntra ? (g && g.asian_beijing && g.asian_beijing.series) : (g && g.overnight_norm && g.overnight_norm.series);

  const pills = specs.map((sp) => {
    const rec = seriesMap && seriesMap[sp.code];
    const on = !st.hidden[sp.code];
    const v = (rec && rec.last_pct != null) ? pct(rec.last_pct, 2) : '—';
    const vc = (rec && rec.last_pct != null) ? clsIt(rec.last_pct) : '';
    let tag = '';
    if (rec && rec.status === 'stale') tag = '<span class="it-tag-stale">' + (rec.snapshot_only ? '快照' : '陈旧') + '</span>';
    else if (rec && rec.status === 'error') tag = '<span class="it-tag-err">异常</span>';
    return pillBtn(sp.code, sp.name, sp.tone, v, vc, on, true, 'data-hero-series', tag);
  }).join('');

  st.dom.rHead.innerHTML = '<div class="it-hero-top">'
    + '<div class="it-hero-title-grp"><span class="it-hero-title">美日韩外盘联动</span>'
    + '<span class="it-hero-seg">'
    + '<button type="button" data-hero-mode="intraday" aria-pressed="' + (isIntra ? 'true' : 'false') + '">盘中同轴</button>'
    + '<button type="button" data-hero-mode="overnight" aria-pressed="' + (!isIntra ? 'true' : 'false') + '">隔夜美股复盘</button>'
    + '</span></div>'
    + '<div class="it-hero-pills">' + pills + '</div>'
    + '</div>';
}

function renderRightChart(st) {
  if (!st.dom.rSvg) return;
  const g = st.global;
  const isIntra = st.mode !== 'overnight';
  const specs = isIntra ? ASIAN_SPECS : OVERNIGHT_SPECS;
  const srcGroup = isIntra ? (g && g.asian_beijing) : (g && g.overnight_norm);
  const seriesMap = (srcGroup && srcGroup.series) || {};

  const spanInputs = [];
  specs.forEach((sp) => {
    if (st.hidden[sp.code]) return;
    const rec = seriesMap[sp.code];
    if (!rec) return;
    if (isIntra && Array.isArray(rec.points)) spanInputs.push(rec.points.map((p) => p.pct));
    else if (!isIntra && Array.isArray(rec.pcts)) spanInputs.push(rec.pcts);
  });
  const half = symmetricHalfSpan(spanInputs);

  let paths = '';
  specs.forEach((sp) => {
    if (st.hidden[sp.code]) return;
    const rec = seriesMap[sp.code];
    if (!rec) return;
    const d = isIntra
      ? asianPointsPath(rec.points, half, HERO_ML, PLOT_W, HERO_MT, PRICE_H)
      : slotLinePath(rec.pcts, half, HERO_ML, PLOT_W, HERO_MT, PRICE_H);
    if (d) paths += '<path class="it-hero-line" d="' + d + '" stroke="' + sp.tone + '" stroke-width="1.8"/>';
  });

  const sig = [isIntra ? 'I' : 'O', half, paths.length, g ? g.asof : ''].join('|');
  if (sig === st.sigs.R) return;
  st.sigs.R = sig;

  let bands = '';
  let xLabels;
  if (isIntra) {
    const x0930 = asianX('09:30', HERO_ML, PLOT_W);
    const x1130 = asianX('11:30', HERO_ML, PLOT_W);
    const x1300 = asianX('13:00', HERO_ML, PLOT_W);
    bands = '<rect class="it-hero-lead-band" x="' + HERO_ML + '" y="' + HERO_MT + '" width="' + (x0930 - HERO_ML).toFixed(1) + '" height="' + (HERO_H - HERO_MB - HERO_MT) + '"/>'
      + '<text class="it-hero-band-lbl" x="' + ((HERO_ML + x0930) / 2).toFixed(1) + '" y="' + (HERO_MT + 10) + '" text-anchor="middle">亚盘引导带</text>'
      + '<rect class="it-hero-lunch-band" x="' + x1130.toFixed(1) + '" y="' + HERO_MT + '" width="' + (x1300 - x1130).toFixed(1) + '" height="' + (HERO_H - HERO_MB - HERO_MT) + '"/>';
    xLabels = [
      { x: HERO_ML, anchor: 'start', text: '08:00' },
      { x: x0930, anchor: 'middle', text: '09:30' },
      { x: x1130, anchor: 'middle', text: '11:30' },
      { x: x1300, anchor: 'middle', text: '13:00' },
      { x: HERO_ML + PLOT_W, anchor: 'end', text: '15:00' },
    ];
  } else {
    xLabels = [
      { x: HERO_ML, anchor: 'start', text: '0%' },
      { x: HERO_ML + PLOT_W * 0.25, anchor: 'middle', text: '25%' },
      { x: HERO_ML + PLOT_W * 0.5, anchor: 'middle', text: '50%' },
      { x: HERO_ML + PLOT_W * 0.75, anchor: 'middle', text: '75%' },
      { x: HERO_ML + PLOT_W, anchor: 'end', text: '100%' },
    ];
  }

  st.dom.rSvg.innerHTML = bands + gridSvg(half, xLabels) + paths
    + '<g class="it-hero-cross" hidden><line class="it-hero-cross-v" x1="0" y1="' + HERO_MT + '" x2="0" y2="' + (HERO_H - HERO_MB) + '"/></g>';

  if (st.dom.rFoot) {
    const asofT = g && g.asof ? String(g.asof).slice(11, 19) : '';
    const dStr = (srcGroup && srcGroup.date) ? srcGroup.date : '';
    const note = st.globalErr
      ? ('外盘接口异常：' + st.globalErr)
      : (g && g.asof
        ? ((isIntra ? '北京时间同轴 ' + dStr : '交易日进度 0%–100% 映射') + ' · 更新 ' + asofT)
        : '外盘数据加载中…');
    st.dom.rFoot.innerHTML = '<span>' + esc(note) + '</span><span>Yahoo v8 · Sina 兜底</span>';
  }
}

function applySyncCrosshair(st) {
  const s = st.sync;
  const setCross = (svg, xVal) => {
    const g = svg && svg.querySelector('.it-hero-cross');
    if (!g) return;
    if (xVal == null) { g.setAttribute('hidden', ''); return; }
    const line = g.querySelector('line');
    if (line) { line.setAttribute('x1', xVal.toFixed(1)); line.setAttribute('x2', xVal.toFixed(1)); }
    g.removeAttribute('hidden');
  };
  const placeTip = (tip, svg, vbX) => {
    if (!tip || !svg) return;
    const onRight = vbX < HERO_W * 0.55;
    tip.style.left = onRight ? 'auto' : '50px';
    tip.style.right = onRight ? '14px' : 'auto';
  };

  if (!s) {
    setCross(st.dom.lSvg, null);
    setCross(st.dom.rSvg, null);
    if (st.dom.lTip) st.dom.lTip.hidden = true;
    if (st.dom.rTip) st.dom.rTip.hidden = true;
    return;
  }

  // ---- 左大窗游标 + 浮层
  const lSlot = s.slot != null ? s.slot : 0;
  const lx = slotX(lSlot, ASHARE_SLOTS, HERO_ML, PLOT_W);
  setCross(st.dom.lSvg, lx);
  if (st.dom.lTip) {
    const sAll = st.aSeries['880008.SH'];
    const sGz = st.aSeries['399303.SZ'];
    const sci = computeScissors(sAll, sGz, lSlot);
    const phaseNote = s.phase === 'pre' ? '（亚盘早盘 · A股未开）' : (s.phase === 'lunch' ? '（A股午休）' : '');
    let rowsHtml = '';
    HERO_BASE_CODES.forEach((c) => {
      const ser = st.aSeries[c.ts];
      const v = (ser && ser.ok) ? ser.pct[lSlot] : null;
      rowsHtml += '<div class="it-hero-tip-r"><span class="it-hero-tip-k"><i style="--pill-tone:' + c.tone + '"></i>'
        + esc(c.short) + '</span><b class="' + clsIt(v) + '">' + pct(v, 2) + '</b></div>';
    });
    HERO_OVERLAY_CODES.forEach((c) => {
      const ser = st.aSeries[c.ts];
      if (!st.overlays[c.ts] || !ser || !ser.ok) return;
      const v = ser.pct[lSlot];
      rowsHtml += '<div class="it-hero-tip-r"><span class="it-hero-tip-k"><i style="--pill-tone:' + c.tone + '"></i>'
        + esc(c.name) + '</span><b class="' + clsIt(v) + '">' + pct(v, 2) + '</b></div>';
    });
    rowsHtml += '<div class="it-hero-tip-r"><span class="it-hero-tip-k">剪刀差</span><b class="' + clsIt(sci.diffPp) + '">'
      + (sci.diffPp == null ? '—' : pp(sci.diffPp, 2)) + '</b></div>';
    st.dom.lTip.innerHTML = '<div class="it-hero-tip-t">' + esc(s.time || aShareSlotToTime(lSlot)) + esc(phaseNote) + '</div>' + rowsHtml;
    st.dom.lTip.hidden = false;
    placeTip(st.dom.lTip, st.dom.lSvg, lx);
  }

  // ---- 右大窗游标 + 浮层
  const isIntra = st.mode !== 'overnight';
  const g = st.global;
  const rx = isIntra ? asianX(s.time || '09:30', HERO_ML, PLOT_W) : slotX(lSlot, ASHARE_SLOTS, HERO_ML, PLOT_W);
  setCross(st.dom.rSvg, rx);
  if (st.dom.rTip) {
    const specs = isIntra ? ASIAN_SPECS : OVERNIGHT_SPECS;
    const sMap = isIntra ? (g && g.asian_beijing && g.asian_beijing.series) : (g && g.overnight_norm && g.overnight_norm.series);
    let rowsHtml = '';
    specs.forEach((sp) => {
      if (st.hidden[sp.code]) return;
      const rec = sMap && sMap[sp.code];
      let v = null;
      if (rec) {
        if (isIntra) {
          const hit = lookupPointAtTime(rec.points, s.time || '09:30', 4);
          v = hit ? hit.pct : null;
        } else {
          v = Array.isArray(rec.pcts) ? rec.pcts[lSlot] : null;
        }
      }
      rowsHtml += '<div class="it-hero-tip-r"><span class="it-hero-tip-k"><i style="--pill-tone:' + sp.tone + '"></i>'
        + esc(sp.name) + '</span><b class="' + clsIt(v) + '">' + pct(v, 2) + '</b></div>';
    });
    const headTxt = isIntra ? ('北京时间 ' + (s.time || '09:30')) : ('交易日进度 ' + ((lSlot * 100) / (ASHARE_SLOTS - 1)).toFixed(0) + '%');
    st.dom.rTip.innerHTML = '<div class="it-hero-tip-t">' + esc(headTxt) + '</div>' + rowsHtml;
    st.dom.rTip.hidden = false;
    placeTip(st.dom.rTip, st.dom.rSvg, rx || HERO_ML);
  }
}

export function paint(st) {
  if (!st || !st.alive || !st.dom.lSvg) return;
  renderLeftHeader(st);
  renderLeftChart(st);
  renderRightHeader(st);
  renderRightChart(st);
  if (st.sync) applySyncCrosshair(st);
}

export function bind(st) {
  if (!st || !st.host) return;
  injectHeroCss();
  st.host.innerHTML = '<div class="it-hero">'
    + '<div class="it-hero-pane pv-card" data-hero-pane="L">'
    + '<div class="it-hero-hd" data-hero-hd="L"></div>'
    + '<div class="it-hero-stage"><svg class="it-hero-svg" data-hero-svg="L" viewBox="0 0 ' + HERO_W + ' ' + HERO_H + '" preserveAspectRatio="xMidYMid meet"></svg><div class="it-hero-tip" data-hero-tip="L" hidden></div></div>'
    + '<div class="it-hero-foot" data-hero-ft="L"></div>'
    + '</div>'
    + '<div class="it-hero-pane pv-card" data-hero-pane="R">'
    + '<div class="it-hero-hd" data-hero-hd="R"></div>'
    + '<div class="it-hero-stage"><svg class="it-hero-svg" data-hero-svg="R" viewBox="0 0 ' + HERO_W + ' ' + HERO_H + '" preserveAspectRatio="xMidYMid meet"></svg><div class="it-hero-tip" data-hero-tip="R" hidden></div></div>'
    + '<div class="it-hero-foot" data-hero-ft="R"></div>'
    + '</div></div>';

  st.dom = {
    lHead: st.host.querySelector('[data-hero-hd="L"]'),
    lSvg: st.host.querySelector('[data-hero-svg="L"]'),
    lTip: st.host.querySelector('[data-hero-tip="L"]'),
    lFoot: st.host.querySelector('[data-hero-ft="L"]'),
    rHead: st.host.querySelector('[data-hero-hd="R"]'),
    rSvg: st.host.querySelector('[data-hero-svg="R"]'),
    rTip: st.host.querySelector('[data-hero-tip="R"]'),
    rFoot: st.host.querySelector('[data-hero-ft="R"]'),
  };

  const opt = { signal: st.ac.signal };
  st.host.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const ov = t.closest('[data-hero-ov]');
    if (ov) {
      const code = ov.getAttribute('data-hero-ov');
      st.overlays[code] = !st.overlays[code];
      st.sigs.L = '';
      paint(st);
      if (st.overlays[code] && !st.aSeries[code]) loadOneAShare(st, code);
      return;
    }
    const mb = t.closest('[data-hero-mode]');
    if (mb) {
      const m = mb.getAttribute('data-hero-mode') === 'overnight' ? 'overnight' : 'intraday';
      if (m !== st.mode) {
        st.mode = m;
        writeMode(m);
        st.sigs.R = '';
        st.sync = null;
        applySyncCrosshair(st);
        paint(st);
      }
      return;
    }
    const sb = t.closest('[data-hero-series]');
    if (sb) {
      const code = sb.getAttribute('data-hero-series');
      st.hidden[code] = !st.hidden[code];
      st.sigs.R = '';
      paint(st);
    }
  }, opt);

  const onMove = (side, ev) => {
    const svg = side === 'L' ? st.dom.lSvg : st.dom.rSvg;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    if (!(rect.width > 0)) return;
    const vbX = (ev.clientX - rect.left) * (HERO_W / rect.width);
    const sAll = st.aSeries['880008.SH'];
    const slots = (sAll && sAll.slots) || null;
    if (side === 'L') {
      const slot = slotAtX(vbX, HERO_ML, PLOT_W, ASHARE_SLOTS);
      st.sync = { source: 'L', slot: slot, time: aShareSlotToTime(slot, slots), phase: 'live' };
    } else if (st.mode === 'intraday') {
      const hhmm = asianTimeAtX(vbX, HERO_ML, PLOT_W);
      const mapped = timeToAShareSlot(hhmm, slots);
      st.sync = { source: 'R', slot: mapped.slot, time: hhmm, phase: mapped.phase };
    } else {
      const slot = slotAtX(vbX, HERO_ML, PLOT_W, ASHARE_SLOTS);
      st.sync = { source: 'R', slot: slot, time: aShareSlotToTime(slot, slots), phase: 'live' };
    }
    applySyncCrosshair(st);
  };

  const onLeave = () => {
    if (!st.sync) return;
    st.sync = null;
    applySyncCrosshair(st);
  };

  st.dom.lSvg.addEventListener('pointermove', (ev) => onMove('L', ev), opt);
  st.dom.lSvg.addEventListener('pointerleave', onLeave, opt);
  st.dom.rSvg.addEventListener('pointermove', (ev) => onMove('R', ev), opt);
  st.dom.rSvg.addEventListener('pointerleave', onLeave, opt);

  paint(st);
}

async function loadOneAShare(st, tsCode) {
  if (!st || !st.alive || !st.api) return;
  try {
    const raw = await st.api.get('/api/p/kline/intraday/' + encodeURIComponent(tsCode));
    if (!st.alive) return;
    const s = raw ? buildSeries(raw) : null;
    if (s && s.ok) {
      st.aSeries[tsCode] = s;
      if (s.date) st.aDate = s.date;
      st.sigs.L = '';
      paint(st);
    }
  } catch (e) { /* 单只失败保留旧态 */ }
}

async function loadBaseVol(st) {
  if (!st || !st.alive || !st.api || !st.aDate || st.baseDate === st.aDate) return;
  try {
    const r = await st.api.get('/api/p/kline/intraday_multi/' + encodeURIComponent('880008.SH') + '?days=2');
    if (!st.alive) return;
    const days = r && Array.isArray(r.days) ? r.days : [];
    const prev = days.filter((d) => d && d.date && String(d.date) !== st.aDate).pop();
    if (prev && Array.isArray(prev.points) && prev.points.length) {
      st.aBase['880008.SH'] = cumBySlot(prev);
      st.baseDate = st.aDate;
      st.sigs.L = '';
      paint(st);
    }
  } catch (e) { /* 昨日量比基线缺省时降级为价方向柱 */ }
}

export async function load(st, opts) {
  if (!st || !st.alive || !st.api) return;
  const o = opts || {};
  const shared = o.sharedSeries || null;
  if (shared) {
    HERO_OVERLAY_CODES.forEach((c) => {
      if (shared[c.ts] && shared[c.ts].ok) st.aSeries[c.ts] = shared[c.ts];
    });
  }
  const codes = ['880008.SH', '399303.SZ'];
  HERO_OVERLAY_CODES.forEach((c) => {
    if (st.overlays[c.ts] && (!shared || !shared[c.ts])) codes.push(c.ts);
  });

  const leftPromise = Promise.all(
    codes.map((ts) => st.api.get('/api/p/kline/intraday/' + encodeURIComponent(ts)).catch(() => null)),
  ).then((rows) => {
    if (!st.alive) return;
    rows.forEach((r, i) => {
      const s = r ? buildSeries(r) : null;
      if (s && s.ok) {
        st.aSeries[codes[i]] = s;
        if (s.date) st.aDate = s.date;
      }
    });
    st.sigs.L = '';
    paint(st);
    loadBaseVol(st);
  });

  const rightPromise = st.api.get('/global-indices' + (o.force ? '?force=1' : ''))
    .then((doc) => {
      if (!st.alive) return;
      st.global = doc || null;
      st.globalErr = (doc && doc.ok === false) ? '全部外盘数据源不可用' : '';
      st.sigs.R = '';
      paint(st);
    })
    .catch((e) => {
      if (!st.alive) return;
      st.globalErr = (e && e.message) ? e.message : String(e);
      st.sigs.R = '';
      paint(st);
    });

  await Promise.all([leftPromise, rightPromise]);
}

export function unbind(st) {
  if (!st) return;
  st.alive = false;
  try { st.ac.abort(); } catch (e) { /* ignore */ }
  st.dom = {};
  st.sync = null;
}
