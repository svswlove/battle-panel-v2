/**
 * intraday 卡 · Hero Dual-Stage（左：A股 6 指标自由对照 ｜ 右：美日韩 实时/美股 双模 + 双向十字光标）。
 * 零裸色值、import 期零 DOM 副作用、每实例状态 + AbortController。
 */

import { esc, pct, clsIt } from './format.js';
import { buildSeries, cumBySlot } from './indexgrid_calc.js';
import { injectHeroCss } from './hero.css.js';
import {
  ASHARE_SLOTS, ASIAN_SPECS, FULL_PLOT_H, HERO_ASHARE_SPECS, HERO_H, HERO_MB,
  HERO_ML, HERO_MR, HERO_MT, HERO_VOL_H, HERO_W, LEFT_PRICE_H, LEFT_VOL_TOP, US_SPECS,
  aShareSlotToTime, asianPointsPath, asianTimeAtX, asianX, heroVolBars,
  lookupPointAtTime, slotAtX, slotLinePath, slotX, tightRange, timeToAShareSlot, yAtRange,
} from './hero_calc.js';

const HERO_MODE_KEY = 'it_hero_mode_v2';
const PLOT_W = HERO_W - HERO_ML - HERO_MR;

const readMode = () => {
  try {
    const v = localStorage.getItem(HERO_MODE_KEY);
    return (v === 'us' || v === 'overnight') ? 'us' : 'intraday';
  } catch (e) { return 'intraday'; }
};
const writeMode = (m) => {
  try { localStorage.setItem(HERO_MODE_KEY, m); } catch (e) { /* ignore */ }
};

function defaultSelected() {
  const m = Object.create(null);
  HERO_ASHARE_SPECS.forEach((c) => { m[c.ts] = !!c.defaultOn; });
  return m;
}

export function createState(host, opts) {
  const o = opts || {};
  return {
    host: host || null, api: o.api || null, alive: true,
    aSeries: Object.create(null), aBase: Object.create(null), aDate: '', baseDate: '',
    selected: defaultSelected(), global: null, globalErr: '', mode: readMode(),
    hidden: Object.create(null), sync: null, dom: {}, sigs: { L: '', R: '' },
    loadSeq: 0, ctxMenu: null, ctxAc: null, ac: new AbortController(),
  };
}

function fmtAxisPct(v) {
  const n = Number(v);
  return isFinite(n) ? ((n > 0 ? '+' : '') + n.toFixed(2) + '%') : '0.00%';
}

function leftFocusSpec(st) {
  const active = HERO_ASHARE_SPECS.filter((c) => !!st.selected[c.ts]);
  if (active.length === 1) return active[0];
  return (active.length > 1 ? (active.find((c) => c.ts === '880008.SH') || active[0]) : HERO_ASHARE_SPECS[0]);
}

function syncLeftCtx(st) {
  const f = leftFocusSpec(st);
  if (!f) return;
  [st.dom.lStage, st.dom.lPane].forEach((el) => {
    if (!el) return;
    el.setAttribute('data-ctx', 'stock'); el.setAttribute('data-code', f.ts); el.setAttribute('data-name', f.name);
  });
}

function pillBtn(code, label, tone, valStr, valCls, pressed, attrName, tagHtml, extraAttr) {
  const tag = tagHtml || '';
  const ex = extraAttr ? (' ' + extraAttr) : '';
  return '<button type="button" class="it-hero-pill" style="--pill-tone:' + tone + '" '
    + attrName + '="' + esc(code) + '"' + ex + ' aria-pressed="' + (pressed ? 'true' : 'false') + '">'
    + '<i class="it-dot"></i><span>' + esc(label) + '</span>'
    + (valStr != null ? '<b class="' + valCls + '">' + esc(valStr) + '</b>' : '')
    + tag + '</button>';
}

function renderLeftHeader(st) {
  if (!st.dom.lHead) return;
  const pills = HERO_ASHARE_SPECS.map((c) => {
    const on = !!st.selected[c.ts];
    const s = st.aSeries[c.ts];
    const v = (s && s.ok) ? pct(s.lastPct, 2) : (on ? '—' : null);
    const vc = (s && s.ok) ? clsIt(s.lastPct) : '';
    const ctxAttr = 'data-ctx="stock" data-code="' + esc(c.ts) + '" data-name="' + esc(c.name) + '"';
    return pillBtn(c.ts, c.name, c.tone, v, vc, on, 'data-hero-a', '', ctxAttr);
  }).join('');
  st.dom.lHead.innerHTML = '<div class="it-hero-top"><div class="it-hero-pills">' + pills + '</div></div>';
}

function gridSvg(range, plotH, xLabels) {
  const yTop = HERO_MT, yBot = HERO_MT + plotH, yHalf = HERO_MT + plotH / 2, xEnd = HERO_W - HERO_MR;
  const hasZero = range.lo <= 0 && range.hi >= 0;
  const yZero = hasZero ? yAtRange(0, range, HERO_MT, plotH) : null;
  const showZeroLbl = hasZero && (yZero - yTop) >= 12 && (yBot - yZero) >= 12;
  let out = '<line class="it-hero-grid" x1="' + HERO_ML + '" y1="' + yTop.toFixed(1) + '" x2="' + xEnd + '" y2="' + yTop.toFixed(1) + '"/>'
    + '<line class="it-hero-grid" x1="' + HERO_ML + '" y1="' + yHalf.toFixed(1) + '" x2="' + xEnd + '" y2="' + yHalf.toFixed(1) + '"/>'
    + '<line class="it-hero-grid" x1="' + HERO_ML + '" y1="' + yBot.toFixed(1) + '" x2="' + xEnd + '" y2="' + yBot.toFixed(1) + '"/>';
  if (hasZero) {
    out += '<line class="it-hero-zero-glow" x1="' + HERO_ML + '" y1="' + yZero.toFixed(1) + '" x2="' + xEnd + '" y2="' + yZero.toFixed(1) + '"/>'
      + '<line class="it-hero-zero" x1="' + HERO_ML + '" y1="' + yZero.toFixed(1) + '" x2="' + xEnd + '" y2="' + yZero.toFixed(1) + '"/>';
  }
  out += '<text class="it-hero-ytx" x="' + (HERO_ML - 5) + '" y="' + (yTop + 4).toFixed(1) + '" text-anchor="end">' + fmtAxisPct(range.hi) + '</text>'
    + (showZeroLbl ? '<text class="it-hero-ytx it-hero-ytx-zero" x="' + (HERO_ML - 5) + '" y="' + (yZero + 3).toFixed(1) + '" text-anchor="end">0.00%</text>' : '')
    + '<text class="it-hero-ytx" x="' + (HERO_ML - 5) + '" y="' + (yBot + 2).toFixed(1) + '" text-anchor="end">' + fmtAxisPct(range.lo) + '</text>';
  xLabels.forEach((lbl) => {
    out += '<text class="it-hero-xtx" x="' + lbl.x.toFixed(1) + '" y="' + (HERO_H - 5) + '" text-anchor="' + lbl.anchor + '">' + esc(lbl.text) + '</text>';
  });
  return out;
}

function renderLeftChart(st) {
  if (!st.dom.lSvg) return;
  const activeSpecs = HERO_ASHARE_SPECS.filter((c) => !!st.selected[c.ts]);
  const spanInputs = [];
  activeSpecs.forEach((c) => { const s = st.aSeries[c.ts]; if (s && s.ok) spanInputs.push(s.pct); });
  const range = tightRange(spanInputs);
  const sFallback = activeSpecs.map((c) => st.aSeries[c.ts]).find((s) => s && s.ok && s.maxAmt > 0) || null;
  const vol = heroVolBars(st.aSeries['880008.SH'], sFallback, st.aBase['880008.SH'], HERO_ML, PLOT_W, LEFT_VOL_TOP, HERO_VOL_H);
  let lines = '';
  const pathLens = [];
  // 先画非全A，最后画全A（主线置于最顶层）
  const ordered = activeSpecs.slice().sort((a, b) => (a.ts === '880008.SH' ? 1 : (b.ts === '880008.SH' ? -1 : 0)));
  ordered.forEach((c) => {
    const s = st.aSeries[c.ts];
    if (!s || !s.ok) return;
    const d = slotLinePath(s.pct, range, HERO_ML, PLOT_W, HERO_MT, LEFT_PRICE_H);
    if (!d) return;
    pathLens.push(c.ts + ':' + d.length);
    const sw = c.ts === '880008.SH' ? '2.1' : '1.6';
    lines += '<path class="it-hero-line" data-ctx="stock" data-code="' + esc(c.ts)
      + '" data-name="' + esc(c.name) + '" d="' + d + '" stroke="' + c.tone + '" stroke-width="' + sw + '"/>';
  });
  const sig = [range.lo, range.hi, pathLens.join(','), vol.up.length, vol.down.length].join('|');
  if (sig === st.sigs.L) return;
  st.sigs.L = sig;
  const xLabels = [
    { x: HERO_ML, anchor: 'start', text: '09:30' }, { x: HERO_ML + PLOT_W * 0.25, anchor: 'middle', text: '10:30' },
    { x: HERO_ML + PLOT_W * 0.5, anchor: 'middle', text: '11:30·13:00' },
    { x: HERO_ML + PLOT_W * 0.75, anchor: 'middle', text: '14:00' }, { x: HERO_ML + PLOT_W, anchor: 'end', text: '15:00' },
  ];
  st.dom.lSvg.innerHTML = gridSvg(range, LEFT_PRICE_H, xLabels)
    + '<path class="it-hero-vup" d="' + vol.up + '"/><path class="it-hero-vdown" d="' + vol.down + '"/>' + lines
    + '<g class="it-hero-cross" hidden><line class="it-hero-cross-v" x1="0" y1="' + HERO_MT + '" x2="0" y2="' + (HERO_H - HERO_MB) + '"/></g>';
  if (st.dom.lFoot) {
    const dTxt = st.aDate ? ('数据日 ' + st.aDate) : '分时待就绪';
    const rTxt = vol.ratio != null ? (' · 较昨同刻量比 ×' + vol.ratio.toFixed(2)) : '';
    st.dom.lFoot.innerHTML = '<span>' + esc(dTxt + rTxt) + '</span><span>底部柱：全A分钟成交额</span>';
  }
}

function renderRightHeader(st) {
  if (!st.dom.rHead) return;
  const g = st.global;
  const isIntra = st.mode !== 'us';
  const specs = isIntra ? ASIAN_SPECS : US_SPECS;
  const seriesMap = isIntra ? (g && g.asian_beijing && g.asian_beijing.series) : (g && g.overnight_norm && g.overnight_norm.series);

  const pills = specs.map((sp) => {
    const rec = seriesMap && seriesMap[sp.code];
    const on = !st.hidden[sp.code];
    const v = (rec && rec.last_pct != null) ? pct(rec.last_pct, 2) : '—';
    const vc = (rec && rec.last_pct != null) ? clsIt(rec.last_pct) : '';
    let tag = '';
    if (rec && rec.status === 'stale') tag = '<span class="it-tag-stale">' + (rec.snapshot_only ? '快照' : '陈旧') + '</span>';
    else if (rec && rec.status === 'error') tag = '<span class="it-tag-err">异常</span>';
    return pillBtn(sp.code, sp.name, sp.tone, v, vc, on, 'data-hero-series', tag);
  }).join('');

  st.dom.rHead.innerHTML = '<div class="it-hero-top">'
    + '<div class="it-hero-title-grp"><span class="it-hero-title">美日韩</span>'
    + '<span class="it-hero-seg">'
    + '<button type="button" data-hero-mode="intraday" aria-pressed="' + (isIntra ? 'true' : 'false') + '">实时</button>'
    + '<button type="button" data-hero-mode="us" aria-pressed="' + (!isIntra ? 'true' : 'false') + '">美股</button>'
    + '</span></div>'
    + '<div class="it-hero-pills">' + pills + '</div>'
    + '</div>';
}

function renderRightChart(st) {
  if (!st.dom.rSvg) return;
  const g = st.global;
  const isIntra = st.mode !== 'us';
  const specs = isIntra ? ASIAN_SPECS : US_SPECS;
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
  const range = tightRange(spanInputs);

  let paths = '';
  specs.forEach((sp) => {
    if (st.hidden[sp.code]) return;
    const rec = seriesMap[sp.code];
    if (!rec) return;
    const d = isIntra
      ? asianPointsPath(rec.points, range, HERO_ML, PLOT_W, HERO_MT, FULL_PLOT_H)
      : slotLinePath(rec.pcts, range, HERO_ML, PLOT_W, HERO_MT, FULL_PLOT_H);
    if (d) paths += '<path class="it-hero-line" data-code="' + esc(sp.code) + '" d="' + d + '" stroke="' + sp.tone + '" stroke-width="1.8"/>';
  });

  const sig = [isIntra ? 'I' : 'U', range.lo, range.hi, paths.length, g ? g.asof : ''].join('|');
  if (sig === st.sigs.R) return;
  st.sigs.R = sig;

  let bands = '';
  let xLabels;
  if (isIntra) {
    const x0930 = asianX('09:30', HERO_ML, PLOT_W), x1130 = asianX('11:30', HERO_ML, PLOT_W), x1300 = asianX('13:00', HERO_ML, PLOT_W);
    bands = '<rect class="it-hero-lead-band" x="' + HERO_ML + '" y="' + HERO_MT + '" width="' + (x0930 - HERO_ML).toFixed(1) + '" height="' + FULL_PLOT_H + '"/>'
      + '<text class="it-hero-band-lbl" x="' + ((HERO_ML + x0930) / 2).toFixed(1) + '" y="' + (HERO_MT + 10) + '" text-anchor="middle">亚盘引导带</text>'
      + '<rect class="it-hero-lunch-band" x="' + x1130.toFixed(1) + '" y="' + HERO_MT + '" width="' + (x1300 - x1130).toFixed(1) + '" height="' + FULL_PLOT_H + '"/>';
    xLabels = [
      { x: HERO_ML, anchor: 'start', text: '08:00' }, { x: x0930, anchor: 'middle', text: '09:30' },
      { x: x1130, anchor: 'middle', text: '11:30' }, { x: x1300, anchor: 'middle', text: '13:00' },
      { x: HERO_ML + PLOT_W, anchor: 'end', text: '15:00' },
    ];
  } else {
    xLabels = [
      { x: HERO_ML, anchor: 'start', text: '0%' }, { x: HERO_ML + PLOT_W * 0.25, anchor: 'middle', text: '25%' },
      { x: HERO_ML + PLOT_W * 0.5, anchor: 'middle', text: '50%' }, { x: HERO_ML + PLOT_W * 0.75, anchor: 'middle', text: '75%' },
      { x: HERO_ML + PLOT_W, anchor: 'end', text: '100%' },
    ];
  }
  st.dom.rSvg.innerHTML = bands + gridSvg(range, FULL_PLOT_H, xLabels) + paths
    + '<g class="it-hero-cross" hidden><line class="it-hero-cross-v" x1="0" y1="' + HERO_MT + '" x2="0" y2="' + (HERO_MT + FULL_PLOT_H) + '"/></g>';
  if (st.dom.rFoot) {
    const asofT = g && g.asof ? String(g.asof).slice(11, 19) : '';
    const dStr = (srcGroup && srcGroup.date) ? srcGroup.date : '';
    const sealed = !!(g && g.sim_sealed);
    const note = sealed ? '回放态已封存外盘' : (st.globalErr ? ('外盘接口异常：' + st.globalErr)
      : (g && g.asof ? ((isIntra ? '北京时间同轴 ' + dStr : '美股常规时段 0%–100%') + ' · 更新 ' + asofT) : '外盘数据加载中…'));
    st.dom.rFoot.innerHTML = '<span>' + esc(note) + '</span><span>' + esc(sealed ? '时光机防剧透' : 'Yahoo · Sina') + '</span>';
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
    tip.style.left = onRight ? 'auto' : '52px';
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
    const phaseNote = s.phase === 'pre' ? '（亚盘早盘 · A股未开）' : (s.phase === 'lunch' ? '（A股午休）' : '');
    let rowsHtml = '';
    HERO_ASHARE_SPECS.forEach((c) => {
      if (!st.selected[c.ts]) return;
      const ser = st.aSeries[c.ts];
      const v = (ser && ser.ok) ? ser.pct[lSlot] : null;
      rowsHtml += '<div class="it-hero-tip-r"><span class="it-hero-tip-k"><i style="--pill-tone:' + c.tone + '"></i>'
        + esc(c.name) + '</span><b class="' + clsIt(v) + '">' + pct(v, 2) + '</b></div>';
    });
    st.dom.lTip.innerHTML = '<div class="it-hero-tip-t">' + esc(s.time || aShareSlotToTime(lSlot)) + esc(phaseNote) + '</div>' + rowsHtml;
    st.dom.lTip.hidden = false;
    placeTip(st.dom.lTip, st.dom.lSvg, lx);
  }

  // ---- 右大窗游标 + 浮层
  const isIntra = st.mode !== 'us';
  const g = st.global;
  const rx = isIntra ? asianX(s.time || '09:30', HERO_ML, PLOT_W) : slotX(lSlot, ASHARE_SLOTS, HERO_ML, PLOT_W);
  setCross(st.dom.rSvg, rx);
  if (st.dom.rTip) {
    const specs = isIntra ? ASIAN_SPECS : US_SPECS;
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
    const headTxt = isIntra ? ('北京时间 ' + (s.time || '09:30')) : ('美股进度 ' + ((lSlot * 100) / (ASHARE_SLOTS - 1)).toFixed(0) + '%');
    st.dom.rTip.innerHTML = '<div class="it-hero-tip-t">' + esc(headTxt) + '</div>' + rowsHtml;
    st.dom.rTip.hidden = false;
    placeTip(st.dom.rTip, st.dom.rSvg, rx || HERO_ML);
  }
}

function emitToast(text) {
  if (!text || typeof document === 'undefined' || typeof CustomEvent !== 'function') return;
  document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: String(text) } }));
}

function copyText(text) {
  const s = String(text || '').trim();
  if (!s) return;
  const done = () => emitToast('已复制：' + s);
  const fb = () => {
    try {
      const ta = document.createElement('textarea');
      ta.value = s; ta.setAttribute('readonly', '');
      ta.style.position = 'fixed'; ta.style.left = '-9999px';
      document.body.appendChild(ta); ta.select();
      const ok = document.execCommand && document.execCommand('copy');
      ta.remove();
      if (ok) done(); else emitToast('复制失败');
    } catch (e) { emitToast('复制失败'); }
  };
  if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(s).then(done, fb);
    return;
  }
  fb();
}

function closeRightCtx(st) {
  if (!st) return;
  if (st.ctxAc) { try { st.ctxAc.abort(); } catch (e) { /* ignore */ } st.ctxAc = null; }
  if (st.ctxMenu) { try { st.ctxMenu.remove(); } catch (e) { /* ignore */ } st.ctxMenu = null; }
}

function openRightCtx(st, ev) {
  if (!st || !st.alive || typeof document === 'undefined') return;
  ev.preventDefault(); ev.stopPropagation();
  closeRightCtx(st);
  const isIntra = st.mode !== 'us';
  const specs = isIntra ? ASIAN_SPECS : US_SPECS;
  const t = ev.target;
  const pill = t && t.closest ? t.closest('[data-hero-series]') : null;
  const ln = !pill && t && t.closest ? t.closest('.it-hero-line[data-code]') : null;
  const hitCode = (pill && pill.getAttribute('data-hero-series')) || (ln && ln.getAttribute('data-code')) || '';
  const target = specs.find((sp) => sp.code === hitCode) || specs.find((sp) => !st.hidden[sp.code]) || specs[0];
  const g = st.global;
  const sMap = isIntra ? (g && g.asian_beijing && g.asian_beijing.series) : (g && g.overnight_norm && g.overnight_norm.series);
  const rec = (sMap && target && sMap[target.code]) || null;
  const pctStr = (rec && rec.last_pct != null) ? pct(rec.last_pct, 2) : '—';
  const pxNum = (rec && rec.last_price != null && isFinite(Number(rec.last_price))) ? Number(rec.last_price).toFixed(2) : '';
  const valSummary = (g && g.sim_sealed) ? '回放态已封存' : ((pxNum ? pxNum + ' ' : '') + pctStr);
  const node = document.createElement('div');
  node.className = 'ctx-menu it-hero-ctx';
  node.setAttribute('role', 'menu');
  node.setAttribute('data-hero-ctx-code', target.code);
  node.innerHTML = '<div class="ctx-head it-hero-ctx-head">' + esc(target.name + ' (' + target.code + ') · ' + valSummary) + '</div>'
    + '<button type="button" class="ctx-item it-hero-ctx-item" data-hero-ctx="only">🎯 仅看此线</button>'
    + '<button type="button" class="ctx-item it-hero-ctx-item" data-hero-ctx="toggle">' + (st.hidden[target.code] ? '👁 显示此线' : '👁 隐藏此线') + '</button>'
    + '<button type="button" class="ctx-item it-hero-ctx-item" data-hero-ctx="showall">✨ 显示全部外盘</button>'
    + '<div class="ctx-sep it-hero-ctx-sep"></div>'
    + '<button type="button" class="ctx-item it-hero-ctx-item" data-hero-ctx="mode">' + (isIntra ? '⇄ 切换至美股隔夜' : '⇄ 切换至实时亚盘') + '</button>'
    + '<button type="button" class="ctx-item it-hero-ctx-item" data-hero-ctx="refresh">↻ 强制刷新外盘</button>'
    + '<button type="button" class="ctx-item it-hero-ctx-item" data-hero-ctx="copy">📋 复制代码与行情</button>';
  document.body.appendChild(node);
  const r = node.getBoundingClientRect ? node.getBoundingClientRect() : { width: 204, height: 224 };
  const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
  const vh = (typeof window !== 'undefined' && window.innerHeight) || 720;
  node.style.left = Math.max(8, Math.min(ev.clientX || 0, vw - (r.width || 204) - 8)) + 'px';
  node.style.top = Math.max(8, Math.min(ev.clientY || 0, vh - (r.height || 224) - 8)) + 'px';
  const ctxAc = new AbortController(), cOpt = { signal: ctxAc.signal };
  st.ctxMenu = node; st.ctxAc = ctxAc;
  node.addEventListener('click', (cev) => {
    const btn = cev.target && cev.target.closest ? cev.target.closest('[data-hero-ctx]') : null;
    if (!btn) return;
    const act = btn.getAttribute('data-hero-ctx');
    closeRightCtx(st);
    if (act === 'only') { specs.forEach((sp) => { st.hidden[sp.code] = sp.code !== target.code; }); st.sigs.R = ''; paint(st); }
    else if (act === 'toggle') { st.hidden[target.code] = !st.hidden[target.code]; st.sigs.R = ''; paint(st); }
    else if (act === 'showall') { st.hidden = Object.create(null); st.sigs.R = ''; paint(st); }
    else if (act === 'mode') { st.mode = isIntra ? 'us' : 'intraday'; writeMode(st.mode); st.sigs.R = ''; st.sync = null; applySyncCrosshair(st); paint(st); }
    else if (act === 'refresh') { load(st, { force: true }); emitToast('已强制刷新外盘行情'); }
    else if (act === 'copy') { copyText(target.name + ' (' + target.code + ') ' + valSummary); }
  }, cOpt);
  document.addEventListener('click', (dev) => { if (!node.contains(dev.target)) closeRightCtx(st); }, cOpt);
  document.addEventListener('contextmenu', (dev) => { if (!node.contains(dev.target)) closeRightCtx(st); }, cOpt);
  document.addEventListener('keydown', (kev) => { if (kev.key === 'Escape') closeRightCtx(st); }, cOpt);
  if (typeof window !== 'undefined') {
    window.addEventListener('scroll', () => closeRightCtx(st), { signal: ctxAc.signal, capture: true });
    window.addEventListener('resize', () => closeRightCtx(st), cOpt);
    window.addEventListener('blur', () => closeRightCtx(st), cOpt);
  }
}

export function paint(st) {
  if (!st || !st.alive || !st.dom.lSvg) return;
  syncLeftCtx(st);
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

  const q = (s) => st.host.querySelector(s);
  st.dom = {
    lPane: q('[data-hero-pane="L"]'), lStage: q('[data-hero-pane="L"] .it-hero-stage'),
    lHead: q('[data-hero-hd="L"]'), lSvg: q('[data-hero-svg="L"]'), lTip: q('[data-hero-tip="L"]'), lFoot: q('[data-hero-ft="L"]'),
    rPane: q('[data-hero-pane="R"]'), rHead: q('[data-hero-hd="R"]'), rSvg: q('[data-hero-svg="R"]'),
    rTip: q('[data-hero-tip="R"]'), rFoot: q('[data-hero-ft="R"]'),
  };
  const opt = { signal: st.ac.signal };
  st.host.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const ab = t.closest('[data-hero-a]');
    if (ab) {
      const code = ab.getAttribute('data-hero-a');
      st.selected[code] = !st.selected[code]; st.sigs.L = ''; paint(st);
      if (st.selected[code] && !st.aSeries[code]) loadOneAShare(st, code);
      return;
    }
    const mb = t.closest('[data-hero-mode]');
    if (mb) {
      const m = mb.getAttribute('data-hero-mode') === 'us' ? 'us' : 'intraday';
      if (m !== st.mode) { st.mode = m; writeMode(m); st.sigs.R = ''; st.sync = null; applySyncCrosshair(st); paint(st); }
      return;
    }
    const sb = t.closest('[data-hero-series]');
    if (sb) { st.hidden[sb.getAttribute('data-hero-series')] = !st.hidden[sb.getAttribute('data-hero-series')]; st.sigs.R = ''; paint(st); }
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
  if (st.dom.rPane) st.dom.rPane.addEventListener('contextmenu', (ev) => openRightCtx(st, ev), opt);

  paint(st);
}

async function loadOneAShare(st, tsCode) {
  if (!st || !st.alive || !st.api) return;
  const seq = st.loadSeq;
  try {
    const raw = await st.api.get('/api/p/kline/intraday/' + encodeURIComponent(tsCode));
    if (!st.alive || seq !== st.loadSeq) return;
    const s = raw ? buildSeries(raw) : null;
    if (s && s.ok) {
      st.aSeries[tsCode] = s;
      if (s.date) st.aDate = s.date;
      st.sigs.L = '';
      paint(st);
    }
  } catch (e) { /* 单只失败保留旧态 */ }
}

async function loadBaseVol(st, seq) {
  if (!st || !st.alive || !st.api || !st.aDate || st.baseDate === st.aDate) return;
  try {
    const r = await st.api.get('/api/p/kline/intraday_multi/' + encodeURIComponent('880008.SH') + '?days=2');
    if (!st.alive || (seq != null && seq !== st.loadSeq)) return;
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
  const seq = ++st.loadSeq;
  const o = opts || {};
  const shared = o.sharedSeries || null;
  if (shared) {
    HERO_ASHARE_SPECS.forEach((c) => {
      if (shared[c.ts] && shared[c.ts].ok) {
        st.aSeries[c.ts] = shared[c.ts];
        if (shared[c.ts].date) st.aDate = shared[c.ts].date;
      }
    });
  }
  const codes = HERO_ASHARE_SPECS
    .filter((c) => st.selected[c.ts] && (o.force || !shared || !shared[c.ts] || !shared[c.ts].ok))
    .map((c) => c.ts);

  const leftPromise = Promise.all(
    codes.map((ts) => st.api.get('/api/p/kline/intraday/' + encodeURIComponent(ts)).catch(() => null)),
  ).then((rows) => {
    if (!st.alive || seq !== st.loadSeq) return;
    rows.forEach((r, i) => {
      const s = r ? buildSeries(r) : null;
      if (s && s.ok) {
        st.aSeries[codes[i]] = s;
        if (s.date) st.aDate = s.date;
      }
    });
    st.sigs.L = '';
    paint(st);
    loadBaseVol(st, seq);
  });

  const skipGlobal = !!(o.skipGlobal && st.global);
  const rightPromise = skipGlobal
    ? Promise.resolve()
    : st.api.get('/global-indices' + (o.force ? '?force=1' : ''))
      .then((doc) => {
        if (!st.alive || seq !== st.loadSeq) return;
        st.global = doc || null;
        st.globalErr = (doc && doc.ok === false && !doc.sim_sealed) ? '全部外盘数据源不可用' : '';
        st.sigs.R = '';
        paint(st);
      })
      .catch((e) => {
        if (!st.alive || seq !== st.loadSeq) return;
        st.globalErr = (e && e.message) ? e.message : String(e);
        st.sigs.R = '';
        paint(st);
      });

  await Promise.all([leftPromise, rightPromise]);
}

export function unbind(st) {
  if (!st) return;
  st.alive = false;
  closeRightCtx(st);
  try { st.ac.abort(); } catch (e) { /* ignore */ }
  st.dom = {};
  st.sync = null;
}
