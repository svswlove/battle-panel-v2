/**
 * K线 v2 划线桥接、1m 区间成交量、锁射线、对称线持久化、撤回重做与右键测距（纯 ESM，零裸色值）。
 * 通过 window.LightweightChartsDrawing 桥接本地补丁版 DrawingManager。
 */

import { readPalette, watchTheme } from './theme.js?v=0.9.72';
import { lcTime, toTs } from './indicators_calc.js?v=0.9.72';
import { vpReadStat } from './chanlun_calc.js?v=0.9.72';
import { DRAW_ACT_SVGS, DRAW_TOOL_SVGS, arrowLineStyle, buildFibLevels, buildRangeInfoHtml, calcVpProfile, openDrawingPopover, paintRangeVpGlass, pctLineStyle, vpStyleConfig } from './drawings_ui.js?v=0.9.72';
import { enhanceDrawingScenes } from './drawings_craft.js?v=0.9.72';
import { createSubPaneDrawings } from './drawings_sub.js?v=0.9.72';

const PREFS_KEY = 'kline.dd.prefs.v1';
const POP_ID = 'klv2-popover';
const HIST_MAX = 30;
const FILL_K = { rectangle: 1, circle: 1, ellipse: 1, 'parallel-channel': 1 };
const ALIAS = { hsegment: 'trend-line', 'pct-line': 'fib-retracement', 'trend-angle': 'ray' };
const LABELS = { 'trend-line': '趋势线段', arrow: '箭头线段', hsegment: '水平线段', 'horizontal-ray': '水平射线', ray: '向右射线', 'parallel-channel': '平行通道', rectangle: '矩形选框', 'fib-retracement': '百分比 / 黄金分割', 'pct-line': '百分比 / 黄金分割', 'trend-angle': '对称角度线', text: '文字标注', 'fixed-range-volume-profile': '区间成交量' };
const KTOOL = { 'trend-line': 'trend-line', arrow: 'arrow', 'horizontal-ray': 'horizontal-ray', 'fib-retracement': 'pct-line', ray: 'ray', 'parallel-channel': 'parallel-channel', rectangle: 'rectangle', text: 'text', 'fixed-range-volume-profile': 'fixed-range-volume-profile' };
const PREF_KEYS = ['color', 'lineWidth', 'width', 'lineStyle', 'fillBackground', 'backgroundColor', 'transparency', 'extendLeft', 'extendRight', 'showStats', 'pctPreset', 'reverse', 'fontSize', 'bold', 'drawBorder'];

export const DRAW_TOOLS = Object.freeze([
  ['trend-line', '趋势线段', 'trend-line', 2, 'line'], ['arrow', '箭头线段', 'arrow', 2, 'line'], ['hsegment', '水平线段', 'trend-line', 2, 'line'],
  ['horizontal-ray', '水平射线（一点出价位）', 'horizontal-ray', 1, 'line'], ['ray', '向右射线', 'ray', 2, 'line'],
  ['parallel-channel', '平行通道（三点）', 'parallel-channel', 3, 'zone'], ['rectangle', '矩形选框', 'rectangle', 2, 'zone'],
  ['pct-line', '百分比 / 黄金分割', 'fib-retracement', 2, 'zone'], ['trend-angle', '对称角度线', 'ray', 2, 'zone'],
  ['text', '文字标注', 'text', 1, 'note'], ['fixed-range-volume-profile', '区间成交量', 'fixed-range-volume-profile', 2, 'note'],
].map(([id, label, base, pointCount, group]) => Object.freeze({ id, label, icon: DRAW_TOOL_SVGS[id] || '', base, pointCount, group })));

let _hooked = false;
let _styleOwner = null;

const d8Of = (raw) => String(raw == null ? '' : raw).replace(/\D/g, '').slice(0, 8);
const secToD8 = (sec) => { if (sec == null) return null; const d = new Date(sec * 1000); return Number.isNaN(d.getTime()) ? null : '' + d.getUTCFullYear() + String(d.getUTCMonth() + 1).padStart(2, '0') + String(d.getUTCDate()).padStart(2, '0'); };
const fmtVol = (sh) => { const l = (sh || 0) / 100; return l >= 1e4 ? (l / 1e4).toFixed(2) + ' 万手' : Math.round(l) + ' 手'; };
const fmtAmt = (y) => (!(y > 0) ? '—' : y >= 1e8 ? (y / 1e8).toFixed(2) + ' 亿' : y >= 1e4 ? (y / 1e4).toFixed(1) + ' 万' : Math.round(y) + ' 元');
function normBar(b) {
  if (!b) return null;
  const t = b.time != null ? Number(b.time) : lcTime(b.timestamp != null ? Number(b.timestamp) : toTs(b.t || b.t8));
  if (t == null || !Number.isFinite(t)) return null;
  return { time: t, d8: d8Of(b.t8 || b.t || secToD8(t)), open: Number(b.open ?? b.o) || 0, high: Number(b.high ?? b.h) || 0, low: Number(b.low ?? b.l) || 0, close: Number(b.close ?? b.c) || 0, volume: Number(b.volume ?? b.v) || 0, amount: b.amount != null && Number.isFinite(Number(b.amount)) ? Number(b.amount) : null, turnover: b.turnover != null && Number.isFinite(Number(b.turnover)) ? Number(b.turnover) : null };
}
function barAtX(x, ts, n) {
  try {
    const lg = ts && n > 0 ? ts.coordinateToLogical(x) : null; if (lg == null) return null;
    let i = Math.max(0, Math.min(n - 1, Math.round(lg))); const ci = ts.logicalToCoordinate(i); if (ci == null) return i;
    const xp = i > 0 ? ts.logicalToCoordinate(i - 1) : null; const xn = i < n - 1 ? ts.logicalToCoordinate(i + 1) : null;
    let h = xp != null ? Math.abs(ci - xp) / 2 : 0; if (xn != null) { const h2 = Math.abs(xn - ci) / 2; if (!(h > 0) || h2 < h) h = h2; }
    if (h > 0) { if (x < ci - h && i > 0) i -= 1; else if (x > ci + h && i < n - 1) i += 1; }
    return i;
  } catch (e) { return null; }
}

export function createDrawingController(store, dataCache, getCandleChart, callbacks) {
  const cb = callbacks || {};
  const s = {
    lc: null, pane: null, host: null, dm: null, sub: null, tool: null, mag: false, vis: true, pin: false, rest: false, syncH: false,
    drag: null, magSaved: null, click: null, lastCode: '', sym: Object.create(null), symSeq: 0, store: Object.create(null),
    hist: [], histIdx: -1, vpCode: '', vpDays: Object.create(null), vpTried: Object.create(null), vpMerged: null, vpBusy: false, vpT: 0, vpEp: 0, vpCache: Object.create(null),
    rBox: null, rInfo: null, vpLock: null, hintEl: null, symSvg: null, vpCtx: null, vpLT: 0,
    rInfoT: 0, vpAnimRaf: 0, rSyncRaf: 0, lastRangeMeta: null, hoverInfoKey: '', rAnchor: null, rmClick: null,
    rmDown: null, rmDrag: false, rmCommit: false, rmLastDrag: false, rmLastAt: 0, rA: null, rB: null, rVp: null, offs: [], prefs: {},
  };
  try { if (typeof localStorage !== 'undefined') s.prefs = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}') || {}; } catch (e) {}
  if (!s.prefs._pctV2) {
    if (s.prefs['pct-line']) ['pctPreset', 'lineStyle', 'reverse'].forEach((k) => delete s.prefs['pct-line'][k]);
    s.prefs._pctV2 = 1;
    try { if (typeof localStorage !== 'undefined') localStorage.setItem(PREFS_KEY, JSON.stringify(s.prefs)); } catch (e) {}
  }

  const pal = () => readPalette();
  const stNow = () => (store?.get ? store.get() : { code: '', period: 'd', isTi: false });
  const baseOf = (t) => ALIAS[t] || t;
  const prefOf = (t) => (s.prefs[t] || (s.prefs[t] = {}));
  const savePrefs = () => { try { if (typeof localStorage !== 'undefined') localStorage.setItem(PREFS_KEY, JSON.stringify(s.prefs)); } catch (e) {} };
  const prefsFor = (t) => { const p = s.prefs[t]; const o = {}; if (p) PREF_KEYS.forEach((k) => { if (p[k] != null) o[k] = p[k]; }); return o; };
  const fibLevelsFor = (c, preset) => buildFibLevels(preset || prefOf('pct-line').pctPreset || 'pct', pal(), c);
  const liveH = () => { try { const h = typeof getCandleChart === 'function' ? getCandleChart()?.getLcHandle?.() : null; if (h?.chart && h?.candleSeries) return h; } catch (e) {} return s.lc; };
  const getBars = () => { const h = liveH(); return Array.isArray(h?.bars) ? h.bars.map(normBar).filter(Boolean) : []; };
  const paneH0 = () => { try { const h0 = liveH()?.chart?.panes?.()?.[0]?.getHeight?.(); return h0 > 0 ? Number(h0) : 0; } catch (e) { return 0; } };
  const redraw = () => { try { s.dm?.redraw(); } catch (e) {} s.sub?.redrawAll(); };
  const clearVpCache = () => { s.vpDays = Object.create(null); s.vpTried = Object.create(null); s.vpMerged = null; s.vpCache = Object.create(null); s.vpEp += 1; };
  const vpSync = () => { const c = stNow().code || ''; if (c !== s.vpCode) { s.vpCode = c; clearVpCache(); } };
  const notifyHist = () => cb.onHistoryChange?.({ canUndo: s.histIdx > 0, canRedo: s.histIdx >= 0 && s.histIdx < s.hist.length - 1 });

  function updateHint() {
    if (!s.hintEl) return;
    if (!s.tool) { s.hintEl.hidden = true; return; }
    const spec = DRAW_TOOLS.find((x) => x.id === s.tool);
    const lb = spec ? spec.label.split('（')[0] : (LABELS[s.tool] || s.tool);
    const tip = spec?.pointCount === 1 ? '点击主图/副图放置 · Esc 退出' : (spec?.pointCount >= 3 ? `主图/副图依次点 3 个锚点 (${(Array.isArray(s.dm?.pending) ? s.dm.pending.length : 0) + 1}/3) · Esc 退出` : (s.tool === 'fixed-range-volume-profile' ? '在主图左键拖拽框选 · Esc 退出' : '主图/副图均可拖拽绘制 · Shift 磁吸 · Esc 退出'));
    s.hintEl.textContent = lb + ' · ' + tip + (s.pin ? ' · 连续模式' : ''); s.hintEl.hidden = false;
  }

  function pushHist(snapJson) {
    const j = snapJson != null ? snapJson : (s.dm?.exportJSON ? (s.dm.exportJSON() || '[]') : '[]');
    if (s.histIdx >= 0 && s.hist[s.histIdx] === j) return;
    s.hist = s.hist.slice(0, s.histIdx + 1); s.hist.push(j);
    if (s.hist.length > HIST_MAX) s.hist.shift();
    s.histIdx = s.hist.length - 1; notifyHist();
  }
  function applyHist(nextIdx) {
    if (!s.dm || nextIdx < 0 || nextIdx >= s.hist.length) return false;
    s.histIdx = nextIdx; s.rest = true; try { s.dm.importJSON(s.hist[s.histIdx]); } catch (e) {}
    rebuildSym(); refreshVp(); s.rest = false; saveForCode(); redraw(); notifyHist(); return true;
  }
  const canUndo = () => s.histIdx > 0;
  const undo = () => applyHist(s.histIdx - 1);
  const redo = () => applyHist(s.histIdx + 1);

  function vpBars() {
    vpSync(); if (s.vpMerged) return s.vpMerged;
    const bars = getBars(); if (!bars.length) return (s.vpMerged = []);
    const st = stNow(); const useMin = st.period === 'd' && !st.isTi && !st.isIndex; const out = [];
    bars.forEach((db) => {
      const rec = useMin ? s.vpDays[db.d8] : null; let okM = false; let sumV = 0; let vf = 1;
      if (rec?.bars?.length) { rec.bars.forEach((q) => { sumV += q.v || 0; }); okM = !(db.volume > 0 && sumV < db.volume * 0.90); if (okM && db.volume > 0 && sumV > 0) vf = db.volume / sumV; }
      if (okM) {
        const mc = Number(rec.bars[rec.bars.length - 1].c) || 0; const f = (mc > 0 && db.close > 0) ? (db.close / mc) : 1;
        rec.bars.forEach((mb) => { const ts = toTs(mb.t); if (ts != null) out.push({ time: lcTime(ts), open: mb.o * f, high: mb.h * f, low: mb.l * f, close: mb.c * f, volume: mb.v * vf, m: 1 }); });
      } else out.push({ time: db.time, open: db.open, high: db.high, low: db.low, close: db.close, volume: db.volume, m: 0 });
    });
    out.sort((a, b) => a.time - b.time); return (s.vpMerged = out);
  }
  const vpInRange = (t0, t1, fast) => { const a = Number(t0); const b = Number(t1); if (!(b > a)) return []; const end = (stNow().period === 'd' || stNow().period === 'w') ? b + 86399 : b; return (fast ? getBars() : vpBars()).filter((q) => q && q.time >= a && q.time <= end); };
  const vpRange = (t0, t1, needV) => { let lo = Infinity; let hi = -Infinity; getBars().forEach((b) => { if (b.time >= t0 && b.time <= t1 && (!needV || b.volume > 0)) { if (b.low < lo) lo = b.low; if (b.high > hi) hi = b.high; } }); return hi > lo ? { lo, hi } : null; };
  const vpRows = (pts) => {
    if (!pts || pts.length < 2) return 0;
    const dr = (pts[0].time != null && pts[1].time != null) ? vpRange(Math.min(pts[0].time, pts[1].time), Math.max(pts[0].time, pts[1].time), false) : null;
    const lo = dr ? dr.lo : Math.min(Number(pts[0].price), Number(pts[1].price)); const hi = dr ? dr.hi : Math.max(Number(pts[0].price), Number(pts[1].price));
    return hi > lo ? Math.max(24, Math.min(200, Math.round((hi - lo) / Math.max(0.01, hi * 0.001)))) : 0;
  };
  const vpStyle = (kind, pts) => vpStyleConfig(kind, pts, prefOf('fixed-range-volume-profile'), pal(), vpRows, typeof window !== 'undefined' ? window.LightweightChartsDrawing : null);

  function vpFetch(miss) {
    if (s.vpBusy || !miss?.length) return;
    const queue = miss.slice().sort().slice(-250); const code = s.vpCode; const myD = s.vpDays; const myT = s.vpTried; const bars = getBars();
    let act = 0; let ch = false; let fin = false; s.vpBusy = true;
    const done = () => { if (fin) return; fin = true; s.vpBusy = false; if (ch) { s.vpMerged = null; s.vpEp += 1; s.vpCache = Object.create(null); if (stNow().code === code) redraw(); } if (s.rmCommit && s.rAnchor) { const bs = getBars(); const lo = bs.findIndex((q) => q.time >= s.rAnchor.t0); let hi = bs.length - 1; while (hi > lo && bs[hi].time > s.rAnchor.t1) hi -= 1; if (lo >= 0 && hi >= lo) { const nd = calcRangeVp(bs, lo, hi, false); if (nd) { s.rAnchor.dd = nd; s.rAnchor.lastW = -1; repositionRange(); } } } };
    const next = () => {
      if (!queue.length) { if (!act) done(); return; }
      const day = queue.shift(); act += 1;
      const req = dataCache?.getIntraday ? dataCache.getIntraday(code, { date: day }) : fetch('/api/intraday/' + encodeURIComponent(code) + '?date=' + day).then((r) => (r.ok ? r.json() : null));
      Promise.resolve(req).then((j) => {
        act -= 1; if (stNow().code !== code || s.vpDays !== myD) { queue.length = 0; return done(); }
        let prevC = bars.find((x) => x.d8 === day)?.open || 0; const arr = [];
        (Array.isArray(j?.points) ? j.points : []).forEach((pt) => {
          const hm = String(pt.t || ''); const v = Number(pt.volume) || 0; const c = Number(pt.close); if (hm.length !== 5 || !(v > 0) || !(c > 0)) return;
          let o = Number(pt.open) || (prevC > 0 ? prevC : c); let hi = Number(pt.high); let lo = Number(pt.low);
          if (!(hi > 0) || !(lo > 0) || hi < lo) { hi = c; lo = c; }
          if (hi === lo && o === c && prevC > 0) o = prevC;
          if (hi === lo && prevC > 0 && prevC !== c) { hi = Math.max(prevC, c); lo = Math.min(prevC, c); }
          arr.push({ t: day + ' ' + hm, o, h: hi, l: lo, c, v }); prevC = c;
        });
        if (arr.length >= 30) { myD[day] = { bars: arr, complete: arr.length >= 230 }; ch = true; } else myT[day] = Date.now(); next();
      }).catch(() => { act -= 1; myT[day] = Date.now(); next(); });
    };
    for (let i = 0; i < 5 && queue.length; i += 1) next(); if (!act && !queue.length) done();
  }
  function vpEnsure(days) {
    const st = stNow(); if (st.period !== 'd' || st.isTi || st.isIndex || s.vpBusy || !days.length) return;
    vpSync(); const now = Date.now(); const lastD = days[days.length - 1];
    const miss = days.filter((d) => { const r = s.vpDays[d]; return !(r?.bars?.length && !(d === lastD && !r.complete)) && !(s.vpTried[d] && now - s.vpTried[d] < 120000); });
    if (miss.length) vpFetch(miss);
  }
  function vpSchedule(ms) {
    if (s.vpT) clearTimeout(s.vpT);
    s.vpT = setTimeout(() => {
      s.vpT = 0; const bars = getBars(); if (!s.dm || !bars.length) return; let lo = null; let hi = null;
      (s.dm.drawings() || []).forEach((d) => { if (d?.kind !== 'fixed-range-volume-profile' || d.points?.length < 2) return; const a = secToD8(d.points[0].time); const b = secToD8(d.points[1].time); if (!a || !b) return; const mn = a < b ? a : b; const mx = a < b ? b : a; if (!lo || mn < lo) lo = mn; if (!hi || mx > hi) hi = mx; });
      if (lo) vpEnsure(Array.from(new Set(bars.filter((b) => b.d8 >= lo && b.d8 <= hi).map((b) => b.d8))).sort());
    }, ms ?? 600);
  }
  function vpLinesFor(d) {
    if (d?.kind !== 'fixed-range-volume-profile' || d.points?.length < 2) return null;
    const t0 = Math.min(Number(d.points[0].time), Number(d.points[1].time)); const t1 = Math.max(Number(d.points[0].time), Number(d.points[1].time)); if (!(t0 > 0) || !(t1 > 0)) return null;
    const pct = Math.max(1, Math.min(100, Number(d.style?.vp?.vaVolume ?? 70))); const key = [d.id, pct, stNow().code || '', s.vpEp].join('|');
    if (s.vpCache[key] && Date.now() - s.vpCache[key].at < 400) return s.vpCache[key].val;
    const arr = vpInRange(t0, t1, false); const dr = vpRange(t0, t1, true);
    const rd = (arr.length && dr) ? vpReadStat(arr, dr.lo, dr.hi, pct, 0.01) : null;
    const val = rd ? { poc: rd.poc, vah: rd.vah, val: rd.val } : null; s.vpCache[key] = { at: Date.now(), val }; return val;
  }

  function buildDrawing(tool, pts, dm) {
    const LWD = typeof window !== 'undefined' ? window.LightweightChartsDrawing : null;
    const tdm = dm || s.dm;
    if (!LWD?.finishPlacement || !tdm) return null;
    const base = baseOf(tool); const P = pal(); const pf = prefOf(tool);
    const p = (tool === 'hsegment' && pts.length >= 2) ? [{ time: pts[0].time, price: pts[0].price }, { time: pts[1].time, price: pts[0].price }] : pts;
    try {
      const sz = tdm.paneSize(); const obj = LWD.finishPlacement(base, p, tdm.coords, { w: sz.w, h: sz.h }); if (!obj) return null;
      if (LWD.defaultStyleFor) { try { obj.style = Object.assign({}, LWD.defaultStyleFor(base), obj.style || {}); } catch (e) {} }
      if (tool === 'pct-line') { const ps = pctLineStyle(pf, P); obj.pctPreset = ps.pctPreset; Object.assign(obj.style, ps.style); }
      else if (tool === 'arrow') Object.assign(obj.style, arrowLineStyle(pf, P));
      else if (tool === 'text') { obj.text = '文字'; Object.assign(obj.style, { fontSize: 12, color: pf.color || P.fg, fillBackground: true, drawBorder: true, backgroundColor: P.card, borderColor: P.line, transparency: 14 }, prefsFor(tool)); }
      else if (base === 'fixed-range-volume-profile') { obj.points = normalizeVpPoints(obj.points); obj.style.vp = vpStyle(base, obj.points); Object.assign(obj.style, prefsFor(tool)); }
      else if (tool === 'horizontal-ray') Object.assign(obj.style, { color: pf.color || P.warn, width: 1.6, lineWidth: 1.6, lineStyle: 'dashed', showPriceLabels: true }, prefsFor(tool));
      else if (FILL_K[base]) { const fc = pf.color || P.accent; Object.assign(obj.style, { color: fc, width: 1.6, lineWidth: 1.6, backgroundColor: fc, fillBackground: true, transparency: pf.transparency ?? (base === 'parallel-channel' ? 88 : 86) }, prefsFor(tool)); }
      else Object.assign(obj.style, { color: pf.color || P.accent, width: 1.6, lineWidth: 1.6, showPriceRange: true, showPercentPriceRange: true, showBarsRange: true }, prefsFor(tool));
      obj.__ddTool = tool; return obj;
    } catch (e) { return null; }
  }

  function mirrorPt(a, b, dm) {
    const c = (dm || s.dm)?.coords; let t = null;
    try { const ia = c.timeToBarIndex(a.time); const ib = c.timeToBarIndex(b.time); if (ia != null && ib != null) t = c.barIndexToTime(Math.round(2 * ia - ib)); } catch (e) {}
    return { time: t ?? (2 * a.time - b.time), price: b.price };
  }
  const hideSymPrev = () => { if (s.symSvg) { s.symSvg.style.display = 'none'; s.symSvg.innerHTML = ''; } };
  function paintSymPrev(aPx, bPx, yOff) {
    if (!s.symSvg || !aPx || !bPx) return;
    const dyOff = Number(yOff) || 0;
    const dx = aPx.x - bPx.x; const dy = bPx.y - aPx.y; const len = Math.hypot(dx, dy); if (!(len > 2)) { hideSymPrev(); return; }
    const scale = 1800 / len; const col = prefsFor('trend-angle').color || pal().accent;
    s.symSvg.innerHTML = `<line x1="${aPx.x.toFixed(1)}" y1="${(aPx.y + dyOff).toFixed(1)}" x2="${(aPx.x + dx * scale).toFixed(1)}" y2="${(aPx.y + dyOff + dy * scale).toFixed(1)}" stroke="${col}" stroke-width="1.5" stroke-dasharray="5 4" opacity="0.72"/>`;
    s.symSvg.style.display = 'block';
  }
  function addSym(a, b, dm) {
    const tdm = dm || s.dm; const gid = 'sym_' + Date.now().toString(36) + '_' + (++s.symSeq); const pf = prefsFor('trend-angle'); const c = pf.color || pal().accent; const w = pf.lineWidth || pf.width || 1.5; const ls = pf.lineStyle || 'solid'; const ids = [];
    [buildDrawing('ray', [a, b], tdm), buildDrawing('ray', [a, mirrorPt(a, b, tdm)], tdm)].forEach((arm) => { if (!arm) return; Object.assign(arm.style, { color: c, lineWidth: w, width: w, lineStyle: ls }); arm.__ddTool = 'trend-angle'; arm.symGroup = gid; try { ids.push(tdm.add(arm)); } catch (e) {} });
    if (tdm === s.dm && ids.length === 2) s.sym[gid] = { ids, a: { time: a.time, price: a.price }, b: { time: b.time, price: b.price } };
  }
  function rebuildSym() {
    s.sym = Object.create(null); if (!s.dm) return; const groups = Object.create(null);
    (s.dm.drawings() || []).forEach((d) => { if (d?.symGroup && d.points?.length >= 2) (groups[d.symGroup] || (groups[d.symGroup] = [])).push(d); });
    Object.keys(groups).forEach((gid) => { const a = groups[gid]; if (a.length >= 2) s.sym[gid] = { ids: [a[0].id, a[1].id], a: { time: a[0].points[0].time, price: a[0].points[0].price }, b: { time: a[0].points[1].time, price: a[0].points[1].price } }; });
  }
  const symOf = (id) => Object.keys(s.sym).find((g) => s.sym[g].ids.indexOf(id) >= 0) || null;
  function syncSym() {
    Object.keys(s.sym).forEach((gid) => {
      const g = s.sym[gid]; let o0 = null; let o1 = null; try { o0 = s.dm.get(g.ids[0]); o1 = s.dm.get(g.ids[1]); } catch (e) {}
      if (!o0) { delete s.sym[gid]; return; }
      const src = [o0, o1].find((o) => o?.points?.length >= 2 && (Math.abs(o.points[0].time - g.a.time) > 1e-6 || Math.abs(o.points[1].time - g.b.time) > 1e-6 || Math.abs(o.points[0].price - g.a.price) > 1e-9 || Math.abs(o.points[1].price - g.b.price) > 1e-9));
      if (!src) return;
      const A = src.points[0]; const B = src.points[1]; const other = src === o0 ? o1 : o0;
      if (other) { try { s.dm.update(Object.assign({}, other, { points: [{ time: A.time, price: A.price }, mirrorPt(A, B)] })); } catch (e) {} }
      g.a = { time: A.time, price: A.price }; g.b = { time: B.time, price: B.price };
    });
  }
  const removeId = (id, dm) => { const tdm = dm || s.dm; if (!tdm) return 0; const gid = tdm === s.dm ? symOf(id) : null; if (gid) { const ids = s.sym[gid].ids.slice(); delete s.sym[gid]; let n = 0; ids.forEach((x) => { try { tdm.remove(x); n += 1; } catch (e) {} }); return n; } try { tdm.remove(id); return 1; } catch (e) { return 0; } };
  const updateDrawing = (id, patch, dm) => { const tdm = dm || s.dm; if (!tdm) return; const gid = tdm === s.dm ? symOf(id) : null; (gid ? s.sym[gid].ids.slice() : [id]).forEach((x) => { let cur = null; try { cur = tdm.get(x); } catch (e) {} if (cur) { try { tdm.update(Object.assign({}, cur, patch)); } catch (e) {} } }); };
  function cloneDrawing(id, dm) {
    const tdm = dm || s.dm; if (!tdm) return; const gid = tdm === s.dm ? symOf(id) : null; const nudge = (pts) => (pts || []).map((pt) => ({ time: pt.time, price: Number((pt.price * 0.985).toFixed(4)) }));
    const dup = (x, extra) => { let c = null; try { c = tdm.get(x); } catch (e) {} if (!c) return null; const cp = Object.assign({}, c, { locked: false, points: nudge(c.points), style: Object.assign({}, c.style || {}) }, extra || {}); delete cp.id; try { return tdm.add(cp); } catch (e) { return null; } };
    if (gid && s.sym[gid]) { const ng = 'sym_' + Date.now().toString(36) + '_' + (++s.symSeq); if (s.sym[gid].ids.map((x) => dup(x, { symGroup: ng })).filter(Boolean).length === 2) rebuildSym(); return; }
    dup(id);
  }
  const refreshVp = () => { if (!s.dm) return; let ch = false; (s.dm.drawings() || []).forEach((d) => { if (d?.kind === 'fixed-range-volume-profile' && d.id) { try { s.dm.update(Object.assign({}, d, { style: Object.assign({}, d.style || {}, { vp: vpStyle(d.kind, d.points) }) })); ch = true; } catch (e) {} } }); if (ch) redraw(); };
  const closePop = () => { if (typeof document === 'undefined') return; const el = document.getElementById(POP_ID); if (el && el.dataset.owner === 'drawings') { el.hidden = true; el.innerHTML = ''; el.dataset.owner = ''; } };
  function applyStyle(id, patch, dm) {
    const tdm = dm || s.dm; if (!tdm) return; const gid = tdm === s.dm ? symOf(id) : null; const ids = gid ? s.sym[gid].ids.slice() : [id]; let tool = null; let k0 = null;
    ids.forEach((x) => {
      let cur = null; try { cur = tdm.get(x); } catch (e) {} if (!cur) return;
      k0 = k0 || cur.kind; tool = tool || cur.__ddTool || (gid ? 'trend-angle' : (KTOOL[cur.kind] || cur.kind)); const nx = Object.assign({}, patch);
      if (FILL_K[cur.kind] && patch.color != null) nx.backgroundColor = patch.color;
      if (cur.kind === 'fib-retracement' && patch.color != null && !patch.levels) nx.levels = fibLevelsFor(patch.color, cur.pctPreset);
      try { tdm.update(Object.assign({}, cur, { style: Object.assign({}, cur.style || {}, nx) })); } catch (e) {}
    });
    if (tool) { const pf = prefOf(tool); Object.keys(patch).forEach((k) => { if (k !== 'levels') pf[k] = patch[k]; }); if (patch.color != null && FILL_K[k0]) pf.backgroundColor = patch.color; savePrefs(); }
  }
  function openPop(ev, id, dm) {
    const tdm = dm || s.dm; if (typeof document === 'undefined' || !tdm) return; let cur = null; try { cur = tdm.get(id); } catch (e) {} if (!cur) return; const gid = tdm === s.dm ? symOf(id) : null;
    openDrawingPopover({ ev, cur, gid, title: (gid ? '对称角度线' : (LABELS[cur.__ddTool || cur.kind] || cur.kind)) + (tdm !== s.dm ? ' · 指标临时' : ''), pal: pal(), prefOf, savePrefs, applyStyle: (did, p) => applyStyle(did, p, tdm), updateDrawing: (did, p) => updateDrawing(did, p, tdm), cloneDrawing: (did) => cloneDrawing(did, tdm), removeId: (did) => removeId(did, tdm), refreshVpDrawing: (did) => { try { const lat = tdm.get(did); if (lat) tdm.update(Object.assign({}, lat, { style: Object.assign({}, lat.style || {}, { vp: vpStyle(lat.kind, lat.points) }) })); } catch (e) {} }, onToast: cb.onToast, closePop, reopen: () => openPop(ev, id, tdm) });
  }

  function normalizeVpPoints(pts) {
    if (!Array.isArray(pts) || pts.length < 2) return pts;
    const pL = Number(pts[0].time) <= Number(pts[1].time) ? pts[0] : pts[1]; const pR = pL === pts[0] ? pts[1] : pts[0];
    const dr = vpRange(Number(pL.time), Number(pR.time), true) || vpRange(Number(pL.time), Number(pR.time), false);
    const midP = dr ? Number(((dr.lo + dr.hi) * 0.5).toFixed(4)) : pL.price;
    return [{ time: pL.time, price: midP }, { time: pR.time, price: midP }];
  }
  const hideLock = () => { if (s.vpLT) { clearTimeout(s.vpLT); s.vpLT = 0; } s.vpLock?.classList.remove('is-open'); s.vpCtx = null; };
  const cancelVpAnim = () => { if (s.vpAnimRaf) { (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame : clearTimeout)(s.vpAnimRaf); s.vpAnimRaf = 0; } if (s.rSyncRaf) { (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame : clearTimeout)(s.rSyncRaf); s.rSyncRaf = 0; } };
  function hideRangeInfo(immediate) {
    if (s.rInfoT) { clearTimeout(s.rInfoT); s.rInfoT = 0; }
    const fn = () => { s.hoverInfoKey = ''; s.rInfo?.classList.remove('is-open'); s.rBox?.classList.remove('is-hover'); };
    if (immediate) fn(); else s.rInfoT = setTimeout(() => { s.rInfoT = 0; fn(); }, 110);
  }
  function showRangeInfo(box, html, key) {
    if (!s.rInfo || !s.pane) return;
    if (s.rInfoT) { clearTimeout(s.rInfoT); s.rInfoT = 0; }
    if (s.hoverInfoKey !== key) { s.hoverInfoKey = key; s.rInfo.innerHTML = html; }
    const pw = s.pane.clientWidth || 600; const ph = paneH0() || s.pane.clientHeight || 400;
    const iw = s.rInfo.offsetWidth || 210; const ih = s.rInfo.offsetHeight || 168;
    let il = box.right + 10; if (il + iw > pw - 72) il = Math.max(8, box.left - iw - 10);
    s.rInfo.style.left = Math.round(il) + 'px'; s.rInfo.style.top = Math.round(Math.max(8, Math.min(box.top, ph - ih - 8))) + 'px';
    s.rInfo.classList.add('is-open');
  }
  function animateRangeVp(dd, W, H) {
    cancelVpAnim();
    if (typeof requestAnimationFrame !== 'function' || typeof performance === 'undefined') { paintRangeVpGlass(s.rBox, dd, W, H, pal(), 1); return; }
    const t0 = performance.now();
    const step = (now) => { if (!s.rBox || !s.rmCommit) { s.vpAnimRaf = 0; return; } const u = Math.min(1, (now - t0) / 170); paintRangeVpGlass(s.rBox, dd, W, H, pal(), 0.25 + 0.75 * (1 - Math.pow(1 - u, 3))); s.vpAnimRaf = u < 1 ? requestAnimationFrame(step) : 0; };
    s.vpAnimRaf = requestAnimationFrame(step);
  }
  function clearRange() {
    cancelVpAnim(); hideRangeInfo(true);
    if (s.rBox) { s.rBox.style.display = 'none'; s.rBox.classList.remove('is-dragging', 'is-committed', 'is-hover'); s.rBox.querySelector('canvas')?.remove(); }
    if (s.rInfo) s.rInfo.innerHTML = '';
    s.rA = null; s.rB = null; s.rmDown = null; s.rmDrag = false; s.rmCommit = false; s.rVp = null; s.lastRangeMeta = null; s.rAnchor = null; s.rmClick = null; hideLock();
  }
  function calcRangeVp(bars, lo, hi, fast) {
    const dr = vpRange(bars[lo].time, bars[hi].time, true);
    const out = calcVpProfile(vpInRange(bars[lo].time, bars[hi].time, fast), dr, vpRows(dr ? [{ price: dr.lo }, { price: dr.hi }] : null));
    if (out && !fast) vpEnsure(Array.from(new Set(bars.slice(lo, hi + 1).map((x) => x.d8).filter(Boolean))).sort());
    return out;
  }
  function barEdgeX(ts, lo, hi, n) {
    const xL = ts.logicalToCoordinate?.(lo); const xR = ts.logicalToCoordinate?.(hi);
    if (xL == null || xR == null || !Number.isFinite(xL) || !Number.isFinite(xR)) return null;
    const xN = lo + 1 < n ? ts.logicalToCoordinate?.(lo + 1) : (lo > 0 ? ts.logicalToCoordinate?.(lo - 1) : null);
    const hb = (xN != null && Number.isFinite(xN)) ? Math.min(18, Math.max(2, Math.abs(xN - xL) * 0.48)) : 3;
    return { L: Math.min(xL, xR) - hb, R: Math.max(xL, xR) + hb };
  }
  function repositionRange() {
    if (!s.rmCommit || !s.rAnchor || !s.rBox || !s.pane) return;
    const h = liveH(); const ts = h?.chart?.timeScale?.(); const sC = h?.candleSeries; const bars = getBars();
    if (!ts || !sC || !bars.length) return;
    const { t0, t1, dd } = s.rAnchor; if (!dd || !(dd.pHi > dd.pLo)) return;
    const lo = bars.findIndex((q) => q.time >= t0); let hi = bars.length - 1; while (hi > lo && bars[hi].time > t1) hi -= 1;
    if (lo < 0 || hi < lo) { s.rBox.style.display = 'none'; s.rVp = null; return; }
    const ex = barEdgeX(ts, lo, hi, bars.length); const y1 = sC.priceToCoordinate(dd.pHi); const y2 = sC.priceToCoordinate(dd.pLo);
    const pw = s.pane.clientWidth || 0; const h0 = paneH0();
    if (!ex || y1 == null || y2 == null || ex.R < -4 || (pw > 0 && ex.L > pw + 4)) { s.rBox.style.display = 'none'; s.rVp = null; hideRangeInfo(true); return; }
    let yA = y1; let yB = y2; if (h0 > 0) { yA = Math.max(0, Math.min(h0, yA)); yB = Math.max(0, Math.min(h0, yB)); }
    const L = ex.L; const W = Math.max(2, ex.R - ex.L); const T = Math.min(yA, yB); const H = Math.abs(yA - yB);
    if (H < 2) { s.rBox.style.display = 'none'; s.rVp = null; return; }
    Object.assign(s.rBox.style, { display: 'block', left: L + 'px', top: T + 'px', width: W + 'px', height: H + 'px' });
    s.rVp = { left: L, right: L + W, top: T, bottom: T + H, t0, t1, poc: dd.poc, vah: dd.vah, val: dd.val };
    s.lastRangeMeta = { lo, hi, dd, box: { left: L, right: L + W, top: T, bottom: T + H } };
    if (Math.abs(W - s.rAnchor.lastW) >= 1 || Math.abs(H - s.rAnchor.lastH) >= 1) { s.rAnchor.lastW = W; s.rAnchor.lastH = H; paintRangeVpGlass(s.rBox, dd, W, H, pal(), 1); }
  }
  function renderRange() {
    const h = liveH(); const bars = getBars();
    if (!s.rBox || !s.rInfo || !s.pane || !h?.chart || !h?.candleSeries || !s.rA || !s.rB || !bars.length) return;
    const ts = h.chart.timeScale(); const i1 = barAtX(s.rA.x, ts, bars.length); const i2 = barAtX(s.rB.x, ts, bars.length); if (i1 == null || i2 == null) return;
    const lo = Math.min(i1, i2); const hi = Math.max(i1, i2); const dd = calcRangeVp(bars, lo, hi, !s.rmCommit);
    let yA = s.rA.y; let yB = s.rB.y;
    if (dd && dd.pHi > dd.pLo) { const y1 = h.candleSeries.priceToCoordinate(dd.pHi); const y2 = h.candleSeries.priceToCoordinate(dd.pLo); if (y1 != null && y2 != null) { yA = y1; yB = y2; } }
    const h0 = paneH0(); if (h0 > 0) { yA = Math.max(0, Math.min(h0, yA)); yB = Math.max(0, Math.min(h0, yB)); }
    const ex = s.rmCommit ? barEdgeX(ts, lo, hi, bars.length) : null;
    const L = ex ? ex.L : Math.min(s.rA.x, s.rB.x); const W = ex ? Math.max(2, ex.R - ex.L) : Math.abs(s.rA.x - s.rB.x); const T = Math.min(yA, yB); const H = Math.abs(yA - yB);
    Object.assign(s.rBox.style, { display: 'block', left: L + 'px', top: T + 'px', width: W + 'px', height: H + 'px' });
    s.rBox.classList.toggle('is-dragging', !s.rmCommit); s.rBox.classList.toggle('is-committed', !!s.rmCommit);
    if (W < 2 && H < 2) { hideRangeInfo(true); return; }
    s.rVp = (s.rmCommit && dd) ? { left: L, right: L + W, top: T, bottom: T + H, t0: bars[lo].time, t1: bars[hi].time, poc: dd.poc, vah: dd.vah, val: dd.val } : null;
    s.lastRangeMeta = { lo, hi, dd, box: { left: L, right: L + W, top: T, bottom: T + H } };
    if (s.rmCommit && dd) s.rAnchor = { t0: bars[lo].time, t1: bars[hi].time, dd, lastW: W, lastH: H };
    if (!s.rmCommit) { hideRangeInfo(true); if (dd) paintRangeVpGlass(s.rBox, dd, W, H, pal(), 1); } else if (dd) animateRangeVp(dd, W, H);
  }
  function normalizeAllVp() {
    if (s.syncH || s.rest || !s.dm) return;
    s.syncH = true;
    try {
      (s.dm.drawings() || []).forEach((d) => {
        if (d?.kind !== 'fixed-range-volume-profile' || d.points?.length < 2) return;
        const np = normalizeVpPoints(d.points);
        if (Math.abs(np[0].time - d.points[0].time) > 1e-6 || Math.abs(np[1].time - d.points[1].time) > 1e-6 || Math.abs(np[0].price - d.points[0].price) > 1e-4 || Math.abs(np[1].price - d.points[1].price) > 1e-4) s.dm.update(Object.assign({}, d, { points: np }));
      });
    } finally { s.syncH = false; }
  }
  function updateHoverRangeInfo(x, y) {
    if (!s.rInfo || !s.pane) return;
    if (s.rmCommit && s.lastRangeMeta) {
      const m = s.lastRangeMeta; const b = m.box;
      if (x >= b.left && x <= b.right && y >= b.top && y <= b.bottom) { s.rBox?.classList.add('is-hover'); showRangeInfo(b, buildRangeInfoHtml(getBars(), m.lo, m.hi, m.dd, fmtVol, fmtAmt, '悬停 POC/VA 线可锁射线 · 点击筹码框收起'), 'rm|' + m.lo + '|' + m.hi + '|' + (m.dd?.poc || 0)); return; }
      s.rBox?.classList.remove('is-hover');
    }
    const h = liveH(); const ts = h?.chart?.timeScale?.(); const sC = h?.candleSeries;
    if (s.dm && ts && sC) {
      const ds = s.dm.drawings() || [];
      for (let k = ds.length - 1; k >= 0; k -= 1) {
        const d = ds[k]; if (d?.kind !== 'fixed-range-volume-profile' || d.points?.length < 2) continue;
        const t0 = Math.min(Number(d.points[0].time), Number(d.points[1].time)); const t1 = Math.max(Number(d.points[0].time), Number(d.points[1].time));
        const xa = ts.timeToCoordinate(t0); const xb = ts.timeToCoordinate(t1); const dr = vpRange(t0, t1, true);
        if (xa == null || xb == null || !dr) continue;
        const yT = sC.priceToCoordinate(dr.hi); const yB = sC.priceToCoordinate(dr.lo); if (yT == null || yB == null) continue;
        const box = { left: Math.min(xa, xb), right: Math.max(xa, xb), top: Math.min(yT, yB), bottom: Math.max(yT, yB) };
        if (x >= box.left && x <= box.right && y >= box.top && y <= box.bottom) {
          const bars = getBars(); const lo = bars.findIndex((q) => q.time >= t0); let hi = bars.length - 1; while (hi > lo && bars[hi].time > t1) hi -= 1;
          if (lo >= 0 && hi >= lo) { const ln = vpLinesFor(d); showRangeInfo(box, buildRangeInfoHtml(bars, lo, hi, ln || calcRangeVp(bars, lo, hi, true), fmtVol, fmtAmt, '拖拽左右圆点调整区间 · 点击可配置样式'), 'vp|' + d.id + '|' + lo + '|' + hi + '|' + s.vpEp); return; }
        }
      }
    }
    hideRangeInfo(false);
  }
  function hoverVpLock(x, y) {
    const h = liveH(); const ts = h?.chart?.timeScale?.(); const sC = h?.candleSeries;
    if (!s.dm || !s.vpLock || !ts || !sC) return;
    let best = null;
    const scan = (ps, xRef, t0, t1) => ps.forEach(([kind, p]) => { const py = sC.priceToCoordinate(p); if (py != null && Math.abs(py - y) <= 7 && (!best || Math.abs(py - y) < best.dy)) best = { kind, price: p, y: py, dy: Math.abs(py - y), x: xRef, t0, t1 }; });
    (s.dm.drawings() || []).forEach((d) => {
      if (d?.kind !== 'fixed-range-volume-profile' || d.points?.length < 2) return;
      const ln = vpLinesFor(d); if (!ln) return;
      const xa = ts.timeToCoordinate(d.points[0].time); const xb = ts.timeToCoordinate(d.points[1].time);
      if (xa != null && xb != null && x >= Math.min(xa, xb) - 8 && x <= Math.max(xa, xb) + 30) scan([['POC', ln.poc], ['VAH', ln.vah], ['VAL', ln.val]], Math.max(xa, xb), Math.min(d.points[0].time, d.points[1].time), Math.max(d.points[0].time, d.points[1].time));
    });
    if (s.rVp && s.rmCommit && x >= s.rVp.left - 8 && x <= s.rVp.right + 30 && y >= s.rVp.top - 6 && y <= s.rVp.bottom + 6) scan([['POC', s.rVp.poc], ['VAH', s.rVp.vah], ['VAL', s.rVp.val]], s.rVp.right - 26, s.rVp.t0, s.rVp.t1);
    if (!best) { if (s.vpLock.classList.contains('is-open') && !s.vpLT) s.vpLT = setTimeout(hideLock, 450); return; }
    if (s.vpLT) { clearTimeout(s.vpLT); s.vpLT = 0; }
    s.vpLock.style.left = ((best.x + 30 > s.pane.clientWidth) ? Math.max(4, best.x - 26) : (best.x + 8)) + 'px';
    s.vpLock.style.top = (best.y - 11) + 'px'; s.vpLock.classList.add('is-open');
    s.vpCtx = { kind: best.kind, price: best.price, t0: best.t0, t1: best.t1 };
  }

  function saveForCode(code) {
    if (s.rest || !s.dm?.exportJSON) return;
    const key = String(code || s.lastCode || stNow().code || '').trim().toUpperCase(); if (!key) return;
    try {
      const next = s.dm.exportJSON() || '[]'; if (next === (s.store[key] || '[]')) return;
      s.store[key] = next; const map = {};
      Object.keys(s.store).forEach((k) => { try { const a = JSON.parse(s.store[k]); if (Array.isArray(a) && a.length) map[k] = a; } catch (e) {} });
      store?.syncAnnotations?.({ drawings: map });
    } catch (e) {}
  }
  function loadForCode(code) {
    const key = String(code || stNow().code || '').trim().toUpperCase(); s.lastCode = key; if (!s.dm) return;
    const snap = key ? s.store[key] : null; s.rest = true; s.sym = Object.create(null);
    try { s.dm.clear(); } catch (e) {}
    if (snap && snap !== '[]') { try { s.dm.importJSON(snap); } catch (e) {} rebuildSym(); refreshVp(); }
    s.rest = false; s.hist = []; s.histIdx = -1; pushHist(); vpSync(); vpSchedule(400);
  }

  function attach(handle, pane) {
    destroy(); s.lc = handle || liveH(); s.pane = pane || s.lc?.containerEl || null; s.host = s.lc?.containerEl || s.pane;
    if (!s.lc?.chart || !s.lc?.candleSeries || !s.host || typeof document === 'undefined') return false;
    const LWD = typeof window !== 'undefined' ? window.LightweightChartsDrawing : null;
    if (LWD?.OVERLAY_SPECS?.['fixed-range-volume-profile']) LWD.OVERLAY_SPECS['fixed-range-volume-profile'].isBbox = false;
    if (LWD?.DrawingManager) {
      s.dm = new LWD.DrawingManager(s.lc.chart, s.lc.candleSeries, { magnet: s.mag ? 'weak' : 'off', bars: () => getBars(), volumeProfileBars: () => vpBars() });
      const origShown = s.dm.shown.bind(s.dm); s.dm.shown = (t) => s.vis && origShown(t);
      if (typeof s.dm.scenes === 'function') { const origScenes = s.dm.scenes.bind(s.dm); s.dm.scenes = (w, h) => enhanceDrawingScenes(origScenes(w, h), s.dm, pal(), w, h); }
      if (s.dm.coords) s.dm.coords.xToTime = (x) => { const ts = s.lc.chart.timeScale(); const arr = getBars(); const i = barAtX(x, ts, arr.length); return (i != null && arr[i]) ? arr[i].time : ts.coordinateToTime?.(x) ?? null; };
      if (typeof window !== 'undefined') { window.__KLINE_DRAW = s.dm; window.__KLINE_VP_READ = (bs, lo, hi, pct) => vpReadStat(bs, lo, hi, pct, 0.01); window.__KLINE_VP_RANGE = (t0, t1) => vpRange(t0, t1, true); window.__KLINE_VP_BARS = (t0, t1) => vpInRange(t0, t1, false); }
      _styleOwner = (kind) => {
        const tool = s.tool || s.drag?.kind || (kind ? (KTOOL[kind] || kind) : null); if (!tool) return {};
        if (tool === 'pct-line' || kind === 'fib-retracement') return pctLineStyle(prefOf('pct-line'), pal()).style;
        if (tool === 'arrow' || kind === 'arrow') return arrowLineStyle(prefOf('arrow'), pal());
        const out = Object.assign({ width: 1.5, lineWidth: 1.5 }, prefsFor(tool));
        if (tool === 'parallel-channel') Object.assign(out, { fillBackground: true, transparency: out.transparency ?? 88 });
        return out;
      };
      if (!_hooked && LWD.setDefaultStyleOverride) { _hooked = true; LWD.setDefaultStyleOverride((k) => (_styleOwner ? _styleOwner(k) : {})); }
      s.sub = createSubPaneDrawings({ getLc: liveH, getBars, barAtX, pal, isVisible: () => s.vis, getTool: () => s.tool, isPin: () => s.pin, onExitTool: () => setActiveTool(null), onTextEdit: (d, subDm) => openPop({ clientX: 200, clientY: 160, autoFocusText: true }, d.id, subDm) });
      s.offs.push(
        s.dm.on('add', (d) => {
          if (s.rest || !d) return;
          if (s.tool && !d.__ddTool) { d.__ddTool = s.tool; if (DRAW_TOOLS.find((x) => x.id === s.tool)?.pointCount >= 3 && !s.pin) setTimeout(() => setActiveTool(null), 0); }
        }),
        s.dm.on('update', (nx, prev) => {
          if (s.syncH || s.rest || !nx || nx.__ddTool !== 'hsegment' || nx.points?.length !== 2) return;
          if (Math.abs(nx.points[0].price - nx.points[1].price) <= 1e-9) return;
          const p0Changed = prev?.points?.length === 2 && Math.abs(nx.points[0].price - prev.points[0].price) > 1e-9;
          const targetP = p0Changed ? nx.points[0].price : nx.points[1].price;
          s.syncH = true;
          try { s.dm.update(Object.assign({}, nx, { points: [{ time: nx.points[0].time, price: targetP }, { time: nx.points[1].time, price: targetP }] })); } finally { s.syncH = false; }
        }),
        s.dm.on('change', () => { if (!s.rest) { pushHist(); saveForCode(); vpSchedule(600); } }),
        s.dm.on('gestureEnd', () => normalizeAllVp()),
        s.dm.on('remove', (d) => { hideRangeInfo(true); const g = d && symOf(d.id); if (g) removeId(d.id); }),
        s.dm.on('textEdit', (d) => { if (d?.id) openPop({ clientX: 200, clientY: 160, autoFocusText: true }, d.id); }),
      );
    }
    s.rBox = Object.assign(document.createElement('div'), { className: 'klv2-range-box' }); s.rInfo = Object.assign(document.createElement('div'), { className: 'klv2-range-info' });
    s.vpLock = Object.assign(document.createElement('button'), { id: 'kVpLock', type: 'button', className: 'klv2-vp-lock', title: '锁定为向右射线', innerHTML: DRAW_ACT_SVGS.lock });
    s.hintEl = Object.assign(document.createElement('div'), { className: 'klv2-draw-hint', hidden: true });
    s.symSvg = document.createElementNS ? document.createElementNS('http://www.w3.org/2000/svg', 'svg') : document.createElement('svg');
    s.symSvg.setAttribute('class', 'klv2-sym-prev'); s.pane.append(s.rBox, s.rInfo, s.vpLock, s.hintEl, s.symSvg);
    const on = (el, ev, fn, opt) => { el.addEventListener(ev, fn, opt); s.offs.push(() => el.removeEventListener(ev, fn, opt)); };
    on(s.vpLock, 'pointerenter', () => { if (s.vpLT) { clearTimeout(s.vpLT); s.vpLT = 0; } }); on(s.vpLock, 'pointerleave', () => { if (!s.vpLT) s.vpLT = setTimeout(hideLock, 450); });
    on(s.vpLock, 'pointerdown', (e) => { e.preventDefault(); e.stopPropagation(); }, true);
    on(s.vpLock, 'click', (e) => {
      e.preventDefault(); e.stopPropagation(); const ctx = s.vpCtx; if (!ctx || !s.dm) return;
      const obj = buildDrawing('horizontal-ray', [{ time: ctx.t0, price: ctx.price }]);
      if (obj) { const P = pal(); Object.assign(obj.style, { color: ctx.kind === 'POC' ? (P.warn || P.accent) : (P.accent || P.fg), lineStyle: ctx.kind === 'POC' ? 'solid' : 'dashed', width: 1.5, lineWidth: 1.5, showPriceLabels: true }); try { s.dm.add(obj); redraw(); cb.onToast?.('已锁定 ' + (ctx.kind || 'POC') + ' 为水平射线 · ' + ctx.price.toFixed(2), 'ok'); } catch (er) {} }
      hideLock();
    });
    const hitAny = (e) => { if (s.dm) { try { const h0 = s.dm.hitTopmost(s.dm.panePoint(e)); if (h0?.drawing) return { hit: h0, dm: s.dm }; } catch (er) {} } return s.sub?.hitTopmost(e) || null; };
    const setPrev = () => { const dm = s.drag?.dm || s.dm; if (!dm || !s.drag) return; if (!dm.spec) { try { dm.setTool(baseOf(s.drag.kind)); } catch (e) {} } dm.pending = [s.drag.a]; dm.cursor = s.drag.kind === 'hsegment' ? { x: s.drag.curPx.x, y: s.drag.aPx.y } : s.drag.curPx; if (s.drag.kind === 'trend-angle' && s.drag.moved) paintSymPrev(s.drag.aPx, s.drag.curPx, s.drag.yOff); else hideSymPrev(); try { dm.redraw(); } catch (e) {} };
    const ts0 = s.lc.chart.timeScale?.();
    if (ts0?.subscribeVisibleLogicalRangeChange) {
      const onRangeSync = () => { if (!s.rmCommit || !s.rAnchor || s.rSyncRaf) return; hideRangeInfo(true); const run = () => { s.rSyncRaf = 0; repositionRange(); }; s.rSyncRaf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame(run) : (run(), 0); };
      ts0.subscribeVisibleLogicalRangeChange(onRangeSync); s.offs.push(() => { try { ts0.unsubscribeVisibleLogicalRangeChange?.(onRangeSync); } catch (e) {} });
    }
    on(s.host, 'pointerdown', (e) => {
      if (e.target?.closest?.('#kVpLock, .klv2-drag-strip, .klv2-drag-bar, .klv2-cost-handle, .klv2-tpsl-card')) return;
      if (e.button === 2) {
        if (stNow().period === 't' || stNow().period === 't5' || hitAny(e) || s.sub?.paneAtEvent(e)) return;
        const r = s.pane.getBoundingClientRect(); s.rmDown = { x: e.clientX - r.left, y: e.clientY - r.top }; s.rmDrag = false; return;
      }
      if (e.button !== 0 || !s.dm) return;
      if (!s.tool) {
        const found = hitAny(e); s.click = found ? { id: found.hit.drawing.id, dm: found.dm, x: e.clientX, y: e.clientY } : null; s.rmClick = null;
        if (!found && s.rmCommit && s.lastRangeMeta && s.rBox?.style.display !== 'none') {
          const r = s.pane.getBoundingClientRect(); const rx = e.clientX - r.left; const ry = e.clientY - r.top; const b = s.lastRangeMeta.box;
          if (rx >= b.left && rx <= b.right && ry >= b.top && ry <= b.bottom) s.rmClick = { x: e.clientX, y: e.clientY };
        }
        if (found?.dm === s.dm && found.hit.drawing.kind === 'fixed-range-volume-profile') { s.magSaved = s.mag ? 'weak' : 'off'; try { s.dm.setMagnet('off'); } catch (er) {} }
        return;
      }
      const tool = s.tool; const base = baseOf(tool); const spec = LWD?.OVERLAY_SPECS?.[base]; if (!spec || spec.variableLength || spec.freehand) return;
      const subHit = s.sub?.paneAtEvent(e); let tdm = s.dm; let yOff = 0;
      if (subHit) {
        if (tool === 'fixed-range-volume-profile') { cb.onToast?.('区间成交量仅支持主图 K 线', 'info'); return; }
        const res = s.sub.resolveAtEvent(e); if (!res?.dm) return;
        tdm = res.dm; yOff = (res.rect && s.pane) ? (res.rect.top - s.pane.getBoundingClientRect().top) : 0;
      }
      const px = tdm.panePoint(e); const sz = tdm.paneSize?.() || { w: 0, h: paneH0() };
      if (!px || px.x < 0 || (sz.w > 0 && px.x > sz.w) || px.y < 0 || (sz.h > 0 && px.y > sz.h)) { if ((spec.pointCount || 2) >= 3) { e.stopPropagation(); e.preventDefault(); } return; }
      if ((spec.pointCount || 2) >= 3) { if (tdm !== s.dm && !tdm.spec) { try { tdm.setTool(base); } catch (er) {} } setTimeout(updateHint, 0); return; }
      if (tdm === s.dm) { try { s.dm.setMagnet(tool === 'hsegment' ? 'off' : ((e.shiftKey || s.mag) ? 'weak' : 'off')); } catch (er) {} }
      let d0 = null; try { d0 = tdm.dataAt(px); } catch (er) {} if (!d0) return;
      e.stopPropagation(); e.preventDefault();
      const aPx = { x: px.x, y: px.y };
      if (tool === 'hsegment' && tdm.coords?.priceToY) { const y2 = tdm.coords.priceToY(d0.price); if (y2 != null && Number.isFinite(y2)) aPx.y = y2; }
      if ((spec.pointCount || 2) <= 1) {
        const one = buildDrawing(tool, [d0], tdm); let id = null; if (one) { try { id = tdm.add(one); } catch (er) {} }
        if (!s.pin || tool === 'text') setActiveTool(null);
        if (id && tool === 'text') openPop({ clientX: e.clientX, clientY: e.clientY, autoFocusText: true }, id, tdm);
        return;
      }
      s.drag = { dm: tdm, yOff, kind: tool, a: d0, aPx, curPx: { x: px.x, y: px.y }, moved: false }; setPrev(); try { s.host.setPointerCapture(e.pointerId); } catch (er) {}
    }, true);
    on(s.host, 'pointermove', (e) => {
      if (s.rmDown) { const r = s.pane.getBoundingClientRect(); const x = e.clientX - r.left; const y = e.clientY - r.top; if (!s.rmDrag && Math.hypot(x - s.rmDown.x, y - s.rmDown.y) > 4) { s.rmDrag = true; s.rmCommit = false; s.rAnchor = null; s.rA = Object.assign({}, s.rmDown); } if (s.rmDrag) { s.rB = { x, y }; renderRange(); } return; }
      if (s.drag) { const dm = s.drag.dm || s.dm; if (!dm) return; const px = dm.panePoint(e); if (!px) return; s.drag.curPx = { x: px.x, y: px.y }; if (!s.drag.moved && Math.hypot(px.x - s.drag.aPx.x, px.y - s.drag.aPx.y) >= 3) s.drag.moved = true; if (dm === s.dm && s.drag.kind !== 'hsegment') { try { dm.setMagnet((e.shiftKey || s.mag) ? 'weak' : 'off'); } catch (er) {} } return setPrev(); }
      if (e.target?.closest?.('#kVpLock')) { if (s.vpLT) { clearTimeout(s.vpLT); s.vpLT = 0; } return; }
      if (Object.keys(s.sym).length) syncSym();
      if (!e.buttons && stNow().period !== 't' && stNow().period !== 't5') { const r = s.pane.getBoundingClientRect(); const rx = e.clientX - r.left; const ry = e.clientY - r.top; hoverVpLock(rx, ry); if (!s.tool && !s.drag && !s.rmDown) updateHoverRangeInfo(rx, ry); }
    }, true);
    on(s.host, 'pointerleave', () => hideRangeInfo(false));
    on(s.host, 'pointerup', (e) => {
      if (e.target?.closest?.('#kVpLock')) return;
      if (s.magSaved != null && s.dm) { try { s.dm.setMagnet(s.magSaved); } catch (er) {} s.magSaved = null; }
      if (s.rmDown) { const was = s.rmDrag; const r = s.pane.getBoundingClientRect(); s.rmDown = null; s.rmDrag = false; s.rmLastDrag = was; s.rmLastAt = Date.now(); if (was) { s.rB = { x: e.clientX - r.left, y: e.clientY - r.top }; s.rmCommit = true; renderRange(); } return; }
      if (s.drag) {
        const st = s.drag; const dm = st.dm || s.dm; s.drag = null; hideSymPrev();
        if (dm) { dm.pending = []; dm.cursor = null; }
        try { if (dm === s.dm) s.dm?.setMagnet(s.mag ? 'weak' : 'off'); s.host.releasePointerCapture(e.pointerId); } catch (er) {}
        if (!st.moved || !dm) return redraw();
        let b = null; try { b = dm.dataAt(dm.panePoint(e) || st.curPx); } catch (er) {} if (!b) return redraw();
        if (st.kind === 'trend-angle') addSym(st.a, b, dm); else { const obj = buildDrawing(st.kind, [st.a, b], dm); if (obj) { try { dm.add(obj); } catch (er) {} } }
        return s.pin ? redraw() : setActiveTool(null);
      }
      if (s.click) { const cd = s.click; s.click = null; if (Math.hypot(e.clientX - cd.x, e.clientY - cd.y) <= 4) openPop(e, cd.id, cd.dm); }
      if (s.rmClick) { const rc = s.rmClick; s.rmClick = null; if (Math.hypot(e.clientX - rc.x, e.clientY - rc.y) <= 4) clearRange(); }
      if (Object.keys(s.sym).length) syncSym();
    }, true);
    on(s.host, 'pointercancel', () => { const dDm = s.drag?.dm; s.drag = null; s.rmDown = null; s.rmDrag = false; s.click = null; s.rmClick = null; hideSymPrev(); [s.dm, dDm].forEach((m) => { if (m) { m.pending = []; m.cursor = null; } }); redraw(); }, true);
    on(s.host, 'contextmenu', (e) => {
      if (e.target?.closest?.('#kVpLock')) return;
      e.preventDefault(); e.stopPropagation(); if (s.rmLastDrag && Date.now() - s.rmLastAt < 600) return;
      const found = hitAny(e); if (found?.hit?.drawing) return openPop(e, found.hit.drawing.id, found.dm);
      const r = s.pane.getBoundingClientRect(); const x = e.clientX - r.left; const y = e.clientY - r.top; const h = liveH(); const bars = getBars();
      cb.onContextMenu?.(e, { price: h?.candleSeries?.coordinateToPrice?.(y) ?? null, x, y, bar: bars[barAtX(x, h?.chart?.timeScale?.(), bars.length)] || null, period: stNow().period });
    }, true);
    on(document, 'pointerdown', (e) => { if (e.target?.closest?.('#' + POP_ID + ', #kVpLock')) return; closePop(); }, true);
    on(document, 'keydown', (e) => {
      if (e.key !== 'Escape') return;
      const pop = document.getElementById(POP_ID);
      if (pop && !pop.hidden && pop.dataset.owner === 'drawings') { e.preventDefault(); e.stopPropagation(); return closePop(); }
      if (s.drag || s.tool) { e.preventDefault(); e.stopPropagation(); s.drag = null; hideSymPrev(); return setActiveTool(null); }
      if (s.rmCommit || s.rmDrag) { e.preventDefault(); e.stopPropagation(); clearRange(); }
    }, true);
    if (store?.on) s.offs.push(
      store.on('stock:change', (info) => { if (s.lastCode && info?.code !== s.lastCode) saveForCode(s.lastCode); s.sub?.clearAll(); clearRange(); closePop(); if (info?.code) loadForCode(info.code); }),
      store.on('period:change', () => { s.sub?.clearAll(); clearRange(); }), store.on('modal:close', () => clearRange()),
      store.on('viewMode', (vm) => { if (vm === 'compare') clearRange(); }),
      store.on('annotations:loaded', (ann) => { const dm = ann?.drawings || {}; Object.keys(dm).forEach((k) => { if (!s.store[k]) { try { s.store[k] = JSON.stringify(Array.isArray(dm[k]) ? dm[k] : []); } catch (e) {} } }); if (stNow().code && s.dm && !(s.dm.drawings() || []).length) loadForCode(stNow().code); }),
    );
    const simWin = s.pane?.ownerDocument?.defaultView || (typeof window !== 'undefined' ? window : null);
    if (simWin?.addEventListener) { const onSimClock = () => { clearVpCache(); redraw(); }; simWin.addEventListener('panel:sim-clock-change', onSimClock); s.offs.push(() => simWin.removeEventListener('panel:sim-clock-change', onSimClock)); }
    s.offs.push(watchTheme(() => { refreshVp(); redraw(); if (s.rmCommit && s.rAnchor) { s.rAnchor.lastW = -1; repositionRange(); } })); if (stNow().code) loadForCode(stNow().code); return true;
  }

  const setActiveTool = (toolId) => { s.tool = toolId || null; hideSymPrev(); const base = s.tool ? baseOf(s.tool) : null; const is3 = (DRAW_TOOLS.find((x) => x.id === s.tool)?.pointCount || 0) >= 3; if (s.dm) { try { s.dm.setTool(base); } catch (e) {} if (!s.tool) { s.dm.pending = []; s.dm.cursor = null; } } s.sub?.setTool(s.tool && s.tool !== 'fixed-range-volume-profile' ? base : null, is3); if (!s.tool) redraw(); updateHint(); cb.onToolChange?.(s.tool); return s.tool; };
  const setMagnet = (on) => { s.mag = !!on; if (s.dm?.setMagnet) { try { s.dm.setMagnet(s.mag ? 'weak' : 'off'); } catch (e) {} } return s.mag; };
  const setPin = (on) => { s.pin = !!on; updateHint(); return s.pin; };
  const setVisible = (on) => { s.vis = !!on; redraw(); return s.vis; };
  const clearCode = () => { if (!s.dm) return; hideRangeInfo(true); s.sym = Object.create(null); s.sub?.clearAll(); try { s.dm.clear(); s.dm.setTool(null); } catch (e) {} setActiveTool(null); saveForCode(); };
  const deleteSelected = () => { let n = s.sub?.deleteSelected?.() || 0; if (s.dm?.selection) { (s.dm.selection() || []).slice().forEach((id) => { n += removeId(id); }); if (n) saveForCode(); } return n; };
  const hasActiveMode = () => { const pop = typeof document !== 'undefined' ? document.getElementById(POP_ID) : null; return !!(s.tool || s.drag || s.rmCommit || s.rmDrag || (pop && !pop.hidden && pop.dataset.owner === 'drawings') || (s.dm?.selection?.().length > 0) || s.sub?.hasSelection?.()); };
  function destroy() {
    clearRange(); closePop(); hideSymPrev(); if (s.vpT) { clearTimeout(s.vpT); s.vpT = 0; }
    s.offs.splice(0).forEach((fn) => { try { fn(); } catch (e) {} }); s.sub?.destroy(); s.sub = null; if (s.dm) { try { s.dm.destroy(); } catch (e) {} s.dm = null; }
    [s.rBox, s.rInfo, s.vpLock, s.hintEl, s.symSvg].forEach((el) => el?.remove());
    Object.assign(s, { rBox: null, rInfo: null, vpLock: null, hintEl: null, symSvg: null, lc: null, pane: null, host: null, tool: null, drag: null, click: null, rmClick: null });
  }
  return { attach, setActiveTool, getActiveTool: () => s.tool, setMagnet, setPin, setVisible, undo, redo, canUndo, cloneDrawing, updateDrawing, clearCode, loadForCode, saveForCode, clearRange, deleteSelected, hasActiveMode, destroy };
}
