/** intraday 卡 · Hero Dual-Stage（左：A股 6 指标自由对照 ｜ 右：美日韩 实时/美股 双模 + 双向十字光标）。 */
import { esc, pct, clsIt } from './format.js';
import { buildSeries, cumBySlot } from './indexgrid_calc.js';
import { injectHeroCss } from './hero.css.js';
import {
  AMV_ALL_CODE, ASHARE_SLOTS, ASIAN_SPECS, FULL_PLOT_H, HERO_ASHARE_SPECS, HERO_H, HERO_MB, HERO_ML, HERO_MR, HERO_MT,
  HERO_VOL_H, HERO_W, LEFT_PRICE_H, LEFT_VOL_TOP, US_SPECS, aShareSlotToTime, asianPointsPath,
  asianTimeAtX, asianX, buildAmvAllSeries, heroVolBars, lookupPointAtTime, slotAreaPath, slotAtX, slotLinePath, slotX, tightRange, timeToAShareSlot, yAtRange,
} from './hero_calc.js';

const HERO_MODE_KEY = 'it_hero_mode_v2', PLOT_W = HERO_W - HERO_ML - HERO_MR;
const readMode = () => { try { const v = localStorage.getItem(HERO_MODE_KEY); return (v === 'us' || v === 'overnight') ? 'us' : 'intraday'; } catch (e) { return 'intraday'; } };
const writeMode = (m) => { try { localStorage.setItem(HERO_MODE_KEY, m); } catch (e) {} };

export function createState(host, opts) {
  const selected = Object.create(null);
  HERO_ASHARE_SPECS.forEach((c) => { selected[c.ts] = !!c.defaultOn; });
  return {
    host: host || null, api: opts?.api || null, alive: true,
    aSeries: Object.create(null), aBase: Object.create(null), aDate: '', baseDate: '',
    selected, global: null, globalErr: '', mode: readMode(),
    hidden: Object.create(null), sync: null, dom: {}, sigs: { L: '', R: '' }, loadSeq: 0, ac: new AbortController(),
  };
}

const fmtAxisPct = (v) => { const n = Number(v); return isFinite(n) ? `${n > 0 ? '+' : ''}${n.toFixed(2)}%` : '0.00%'; };
const ctxAttrs = (code, name) => `data-ctx="stock" data-code="${esc(code)}" data-name="${esc(name)}"`;
const tipRow = (tone, name, v) => `<div class="it-hero-tip-r"><span class="it-hero-tip-k"><i style="--pill-tone:${tone}"></i>${esc(name)}</span><b class="${clsIt(v)}">${pct(v, 2)}</b></div>`;
const crossSvg = (y2) => `<g class="it-hero-cross" hidden><line class="it-hero-cross-v" x1="0" y1="${HERO_MT}" x2="0" y2="${y2}"/></g>`;
const pillBtn = (code, label, tone, valStr, valCls, pressed, attrName, tagHtml, virtual) =>
  `<button type="button" class="it-hero-pill" style="--pill-tone:${tone}" ${attrName}="${esc(code)}"${virtual ? '' : ' ' + ctxAttrs(code, label)} aria-pressed="${pressed ? 'true' : 'false'}"><i class="it-dot"></i><span>${esc(label)}</span>${valStr != null ? `<b class="${valCls}">${esc(valStr)}</b>` : ''}${tagHtml || ''}</button>`;

function rightCtx(st) {
  const g = st.global, isIntra = st.mode !== 'us', srcGroup = isIntra ? g?.asian_beijing : g?.overnight_norm;
  return { g, isIntra, specs: isIntra ? ASIAN_SPECS : US_SPECS, srcGroup, seriesMap: srcGroup?.series || {} };
}
function pickFocus(specs, filterFn, preferKey, keyField) {
  const vis = specs.filter(filterFn), pool = vis.length === 1 ? vis : (vis.length > 1 ? vis : specs);
  return vis.length === 1 ? vis[0] : (pool.find((x) => x[keyField] === preferKey) || pool[0]);
}
const syncCtx = (els, code, name) => els.forEach((el) => { if (el) { el.setAttribute('data-ctx', 'stock'); el.setAttribute('data-code', code); el.setAttribute('data-name', name); } });

function gridSvg(range, plotH, xLabels) {
  const yTop = HERO_MT, yBot = HERO_MT + plotH, xEnd = HERO_W - HERO_MR, hasZero = range.lo <= 0 && range.hi >= 0;
  const yZero = hasZero ? yAtRange(0, range, HERO_MT, plotH) : null;
  const showZeroLbl = hasZero && (yZero - yTop) >= 12 && (yBot - yZero) >= 12;
  const hLine = (cls, y) => `<line class="${cls}" x1="${HERO_ML}" y1="${y.toFixed(1)}" x2="${xEnd}" y2="${y.toFixed(1)}"/>`;
  return [yTop, HERO_MT + plotH / 2, yBot].map((y) => hLine('it-hero-grid', y)).join('')
    + (hasZero ? hLine('it-hero-zero-glow', yZero) + hLine('it-hero-zero', yZero) : '')
    + `<text class="it-hero-ytx" x="${HERO_ML - 5}" y="${(yTop + 4).toFixed(1)}" text-anchor="end">${fmtAxisPct(range.hi)}</text>`
    + (showZeroLbl ? `<text class="it-hero-ytx it-hero-ytx-zero" x="${HERO_ML - 5}" y="${(yZero + 3).toFixed(1)}" text-anchor="end">0.00%</text>` : '')
    + `<text class="it-hero-ytx" x="${HERO_ML - 5}" y="${(yBot + 2).toFixed(1)}" text-anchor="end">${fmtAxisPct(range.lo)}</text>`
    + xLabels.map((l) => `<text class="it-hero-xtx" x="${l.x.toFixed(1)}" y="${HERO_H - 5}" text-anchor="${l.anchor}">${esc(l.text)}</text>`).join('');
}

function renderLeftHeader(st) {
  if (!st.dom.lHead) return;
  const pills = HERO_ASHARE_SPECS.map((c) => {
    const s = st.aSeries[c.ts], ok = !!s?.ok;
    const valStr = ok ? pct(s.lastPct, 2) : '—', valCls = ok ? clsIt(s.lastPct) : '';
    return `<span class="it-hero-pill is-static" style="--pill-tone:${c.tone}"${c.virtual ? '' : ' ' + ctxAttrs(c.ts, c.name)}><i class="it-dot"></i><span>${esc(c.name)}</span><b class="${valCls}">${esc(valStr)}</b></span>`;
  }).join('');
  st.dom.lHead.innerHTML = `<div class="it-hero-top"><div class="it-hero-pills">${pills}</div></div>`;
}

function renderLeftChart(st) {
  if (!st.dom.lSvg) return;
  const active = HERO_ASHARE_SPECS;
  const range = tightRange(active.map((c) => st.aSeries[c.ts]).filter((s) => s?.ok).map((s) => s.pct));
  const sFallback = active.map((c) => st.aSeries[c.ts]).find((s) => s?.ok && s.maxAmt > 0) || null;
  const vol = heroVolBars(st.aSeries['880008.SH'], sFallback, st.aBase['880008.SH'], HERO_ML, PLOT_W, LEFT_VOL_TOP, HERO_VOL_H);
  const amvSer = st.aSeries[AMV_ALL_CODE];
  const amvArea = amvSer?.ok ? slotAreaPath(amvSer.pct, range, HERO_ML, PLOT_W, HERO_MT, LEFT_PRICE_H, HERO_MT + LEFT_PRICE_H) : '';
  const amvFill = amvArea
    ? `<defs><linearGradient id="it-hero-amv-grad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--mf-yellow)" stop-opacity="0.22"/><stop offset="100%" stop-color="var(--mf-yellow)" stop-opacity="0.02"/></linearGradient></defs><path class="it-hero-amv-area" d="${amvArea}" fill="url(#it-hero-amv-grad)"/>`
    : '';
  const rankTop = (ts) => (ts === '880008.SH' ? 2 : (ts === AMV_ALL_CODE ? 1 : 0));
  const pathLens = [], ordered = active.slice().sort((a, b) => rankTop(a.ts) - rankTop(b.ts));
  const lines = ordered.map((c) => {
    const s = st.aSeries[c.ts], d = s?.ok ? slotLinePath(s.pct, range, HERO_ML, PLOT_W, HERO_MT, LEFT_PRICE_H) : '';
    if (!d) return '';
    pathLens.push(`${c.ts}:${d.length}`);
    const dash = c.ts === AMV_ALL_CODE ? ' stroke-dasharray="5 3"' : '';
    const sw = c.ts === '880008.SH' ? '2.1' : (c.ts === AMV_ALL_CODE ? '1.9' : '1.6');
    return `<path class="it-hero-line"${c.virtual ? ' data-virtual="1"' : ' ' + ctxAttrs(c.ts, c.name)} d="${d}" stroke="${c.tone}" stroke-width="${sw}"${dash}/>`;
  }).join('');
  const sig = [range.lo, range.hi, pathLens.join(','), amvArea.length, vol.up.length, vol.down.length].join('|');
  if (sig === st.sigs.L) return;
  st.sigs.L = sig;
  const xLabels = [[0, 'start', '09:30'], [0.25, 'middle', '10:30'], [0.5, 'middle', '11:30·13:00'], [0.75, 'middle', '14:00'], [1, 'end', '15:00']]
    .map(([f, anchor, text]) => ({ x: HERO_ML + PLOT_W * f, anchor, text }));
  st.dom.lSvg.innerHTML = gridSvg(range, LEFT_PRICE_H, xLabels) + amvFill + `<path class="it-hero-vup" d="${vol.up}"/><path class="it-hero-vdown" d="${vol.down}"/>${lines}${crossSvg(HERO_H - HERO_MB)}`;
  if (st.dom.lFoot) {
    const txt = (st.aDate ? `数据日 ${st.aDate}` : '分时待就绪') + (vol.ratio != null ? ` · 较昨同刻量比 ×${vol.ratio.toFixed(2)}` : '');
    st.dom.lFoot.innerHTML = `<span>${esc(txt)}</span><span>底部柱：全A分钟成交额</span>`;
  }
}

function renderRightHeader(st) {
  if (!st.dom.rHead) return;
  const { isIntra, specs, seriesMap } = rightCtx(st);
  const pills = specs.map((sp) => {
    const rec = seriesMap[sp.code], hasPct = rec?.last_pct != null;
    const tag = rec?.status === 'stale' ? `<span class="it-tag-stale">${rec.snapshot_only ? '快照' : '陈旧'}</span>` : (rec?.status === 'error' ? '<span class="it-tag-err">异常</span>' : '');
    return pillBtn(sp.code, sp.name, sp.tone, hasPct ? pct(rec.last_pct, 2) : '—', hasPct ? clsIt(rec.last_pct) : '', !st.hidden[sp.code], 'data-hero-series', tag);
  }).join('');
  st.dom.rHead.innerHTML = `<div class="it-hero-top"><div class="it-hero-title-grp"><span class="it-hero-title">美日韩</span>`
    + `<span class="it-hero-seg"><button type="button" data-hero-mode="intraday" aria-pressed="${isIntra ? 'true' : 'false'}">实时</button>`
    + `<button type="button" data-hero-mode="us" aria-pressed="${!isIntra ? 'true' : 'false'}">美股</button></span></div><div class="it-hero-pills">${pills}</div></div>`;
}

function renderRightChart(st) {
  if (!st.dom.rSvg) return;
  const { g, isIntra, specs, srcGroup, seriesMap } = rightCtx(st);
  const visSpecs = specs.filter((sp) => !st.hidden[sp.code] && seriesMap[sp.code]);
  const range = tightRange(visSpecs.map((sp) => {
    const rec = seriesMap[sp.code];
    return isIntra ? (Array.isArray(rec.points) ? rec.points.map((p) => p.pct) : []) : (Array.isArray(rec.pcts) ? rec.pcts : []);
  }));
  const paths = visSpecs.map((sp) => {
    const rec = seriesMap[sp.code], d = isIntra ? asianPointsPath(rec.points, range, HERO_ML, PLOT_W, HERO_MT, FULL_PLOT_H) : slotLinePath(rec.pcts, range, HERO_ML, PLOT_W, HERO_MT, FULL_PLOT_H);
    return d ? `<path class="it-hero-line" ${ctxAttrs(sp.code, sp.name)} d="${d}" stroke="${sp.tone}" stroke-width="1.8"/>` : '';
  }).join('');
  const sig = [isIntra ? 'I' : 'U', range.lo, range.hi, paths.length, g ? g.asof : ''].join('|');
  if (sig === st.sigs.R) return;
  st.sigs.R = sig;
  let bands = '', xLabels;
  if (isIntra) {
    const x0930 = asianX('09:30', HERO_ML, PLOT_W), x1130 = asianX('11:30', HERO_ML, PLOT_W), x1300 = asianX('13:00', HERO_ML, PLOT_W);
    bands = `<rect class="it-hero-lead-band" x="${HERO_ML}" y="${HERO_MT}" width="${(x0930 - HERO_ML).toFixed(1)}" height="${FULL_PLOT_H}"/>`
      + `<text class="it-hero-band-lbl" x="${((HERO_ML + x0930) / 2).toFixed(1)}" y="${HERO_MT + 10}" text-anchor="middle">亚盘引导带</text>`
      + `<rect class="it-hero-lunch-band" x="${x1130.toFixed(1)}" y="${HERO_MT}" width="${(x1300 - x1130).toFixed(1)}" height="${FULL_PLOT_H}"/>`;
    xLabels = [{ x: HERO_ML, anchor: 'start', text: '08:00' }, { x: x0930, anchor: 'middle', text: '09:30' }, { x: x1130, anchor: 'middle', text: '11:30' }, { x: x1300, anchor: 'middle', text: '13:00' }, { x: HERO_ML + PLOT_W, anchor: 'end', text: '15:00' }];
  } else {
    xLabels = [0, 0.25, 0.5, 0.75, 1].map((f) => ({ x: HERO_ML + PLOT_W * f, anchor: f === 0 ? 'start' : (f === 1 ? 'end' : 'middle'), text: `${f * 100}%` }));
  }
  st.dom.rSvg.innerHTML = bands + gridSvg(range, FULL_PLOT_H, xLabels) + paths + crossSvg(HERO_MT + FULL_PLOT_H);
  if (st.dom.rFoot) {
    const asofT = g?.asof ? String(g.asof).slice(11, 19) : '', dStr = srcGroup?.date || '', sealed = !!g?.sim_sealed;
    const note = sealed ? '回放态已封存外盘' : (st.globalErr ? `外盘接口异常：${st.globalErr}` : (g?.asof ? `${isIntra ? `北京时间同轴 ${dStr}` : '美股常规时段 0%–100%'} · 更新 ${asofT}` : '外盘数据加载中…'));
    st.dom.rFoot.innerHTML = `<span>${esc(note)}</span><span>${esc(sealed ? '时光机防剧透' : 'Yahoo · Sina')}</span>`;
  }
}

function applySyncCrosshair(st) {
  const s = st.sync;
  const setCross = (svg, xVal) => {
    const g = svg?.querySelector('.it-hero-cross');
    if (!g) return;
    if (xVal == null) { g.setAttribute('hidden', ''); return; }
    const line = g.querySelector('line');
    if (line) { const x = xVal.toFixed(1); line.setAttribute('x1', x); line.setAttribute('x2', x); }
    g.removeAttribute('hidden');
  };
  const showTip = (tip, vbX, title, rows) => {
    if (!tip) return;
    const onRight = vbX < HERO_W * 0.55;
    tip.innerHTML = `<div class="it-hero-tip-t">${esc(title)}</div>${rows}`;
    tip.hidden = false; tip.style.left = onRight ? 'auto' : '52px'; tip.style.right = onRight ? '14px' : 'auto';
  };
  if (!s) {
    setCross(st.dom.lSvg, null); setCross(st.dom.rSvg, null);
    if (st.dom.lTip) st.dom.lTip.hidden = true; if (st.dom.rTip) st.dom.rTip.hidden = true; return;
  }
  const lSlot = s.slot != null ? s.slot : 0, lx = slotX(lSlot, ASHARE_SLOTS, HERO_ML, PLOT_W);
  setCross(st.dom.lSvg, lx);
  const phaseNote = s.phase === 'pre' ? '（亚盘早盘 · A股未开）' : (s.phase === 'lunch' ? '（A股午休）' : '');
  const lRows = HERO_ASHARE_SPECS.filter((c) => st.selected[c.ts]).map((c) => tipRow(c.tone, c.name, st.aSeries[c.ts]?.ok ? st.aSeries[c.ts].pct[lSlot] : null)).join('');
  showTip(st.dom.lTip, lx, (s.time || aShareSlotToTime(lSlot)) + phaseNote, lRows);

  const { isIntra, specs, seriesMap } = rightCtx(st), rx = isIntra ? asianX(s.time || '09:30', HERO_ML, PLOT_W) : lx;
  setCross(st.dom.rSvg, rx);
  const rRows = specs.filter((sp) => !st.hidden[sp.code]).map((sp) => {
    const rec = seriesMap[sp.code], v = !rec ? null : (isIntra ? (lookupPointAtTime(rec.points, s.time || '09:30', 4)?.pct ?? null) : (Array.isArray(rec.pcts) ? rec.pcts[lSlot] : null));
    return tipRow(sp.tone, sp.name, v);
  }).join('');
  showTip(st.dom.rTip, rx || HERO_ML, isIntra ? `北京时间 ${s.time || '09:30'}` : `美股进度 ${((lSlot * 100) / (ASHARE_SLOTS - 1)).toFixed(0)}%`, rRows);
}

export function setAmvSummary(st, summary) {
  if (!st) return;
  const ser = buildAmvAllSeries(summary, st.aSeries['880008.SH']?.slots || null);
  if (ser?.ok) st.aSeries[AMV_ALL_CODE] = ser; else delete st.aSeries[AMV_ALL_CODE];
  st.sigs.L = ''; paint(st);
}

export function paint(st) {
  if (!st?.alive || !st.dom.lSvg) return;
  const realSpecs = HERO_ASHARE_SPECS.filter((c) => !c.virtual);
  const lf = pickFocus(realSpecs, (c) => !!st.selected[c.ts], '880008.SH', 'ts');
  if (lf) syncCtx([st.dom.lStage, st.dom.lPane], lf.ts, lf.name);
  const isIntra = st.mode !== 'us', rf = pickFocus(isIntra ? ASIAN_SPECS : US_SPECS, (sp) => !st.hidden[sp.code], isIntra ? '^N225' : '^IXIC', 'code');
  if (rf) syncCtx([st.dom.rStage, st.dom.rPane], rf.code, rf.name);
  renderLeftHeader(st); renderLeftChart(st); renderRightHeader(st); renderRightChart(st);
  if (st.sync) applySyncCrosshair(st);
}

export function bind(st) {
  if (!st?.host) return;
  injectHeroCss();
  st.host.innerHTML = '<div class="it-hero">' + ['L', 'R'].map((k) =>
    `<div class="it-hero-pane pv-card" data-hero-pane="${k}"><div class="it-hero-hd" data-hero-hd="${k}"></div>`
    + `<div class="it-hero-stage"><svg class="it-hero-svg" data-hero-svg="${k}" viewBox="0 0 ${HERO_W} ${HERO_H}" preserveAspectRatio="xMidYMid meet"></svg>`
    + `<div class="it-hero-tip" data-hero-tip="${k}" hidden></div></div><div class="it-hero-foot" data-hero-ft="${k}"></div></div>`
  ).join('') + '</div>';
  const q = (s) => st.host.querySelector(s), dom = {};
  [['l', 'L'], ['r', 'R']].forEach(([p, K]) => {
    dom[p + 'Pane'] = q(`[data-hero-pane="${K}"]`); dom[p + 'Stage'] = q(`[data-hero-pane="${K}"] .it-hero-stage`);
    dom[p + 'Head'] = q(`[data-hero-hd="${K}"]`); dom[p + 'Svg'] = q(`[data-hero-svg="${K}"]`);
    dom[p + 'Tip'] = q(`[data-hero-tip="${K}"]`); dom[p + 'Foot'] = q(`[data-hero-ft="${K}"]`);
  });
  st.dom = dom;
  const opt = { signal: st.ac.signal };
  st.host.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t?.closest) return;
    const mb = t.closest('[data-hero-mode]'), sb = t.closest('[data-hero-series]');
    if (mb) {
      const m = mb.getAttribute('data-hero-mode') === 'us' ? 'us' : 'intraday';
      if (m !== st.mode) { st.mode = m; writeMode(m); st.sigs.R = ''; st.sync = null; applySyncCrosshair(st); paint(st); }
    } else if (sb) {
      const c = sb.getAttribute('data-hero-series'); st.hidden[c] = !st.hidden[c]; st.sigs.R = ''; paint(st);
    }
  }, opt);

  const onMove = (side, ev) => {
    const rect = (side === 'L' ? st.dom.lSvg : st.dom.rSvg)?.getBoundingClientRect();
    if (!rect || !(rect.width > 0)) return;
    const vbX = (ev.clientX - rect.left) * (HERO_W / rect.width), slots = st.aSeries['880008.SH']?.slots || null;
    if (side === 'R' && st.mode === 'intraday') {
      const hhmm = asianTimeAtX(vbX, HERO_ML, PLOT_W), mapped = timeToAShareSlot(hhmm, slots);
      st.sync = { source: 'R', slot: mapped.slot, time: hhmm, phase: mapped.phase };
    } else {
      const slot = slotAtX(vbX, HERO_ML, PLOT_W, ASHARE_SLOTS);
      st.sync = { source: side, slot, time: aShareSlotToTime(slot, slots), phase: 'live' };
    }
    applySyncCrosshair(st);
  };
  const onLeave = () => { if (st.sync) { st.sync = null; applySyncCrosshair(st); } };
  [['L', st.dom.lSvg], ['R', st.dom.rSvg]].forEach(([side, svg]) => { svg.addEventListener('pointermove', (ev) => onMove(side, ev), opt); svg.addEventListener('pointerleave', onLeave, opt); });
  paint(st);
}

function applyAShare(st, ts, raw) {
  const s = raw ? buildSeries(raw) : null;
  if (!s?.ok) return false;
  st.aSeries[ts] = s; if (s.date) st.aDate = s.date; return true;
}

async function loadBaseVol(st, seq) {
  if (!st?.alive || !st.api || !st.aDate || st.baseDate === st.aDate) return;
  try {
    const r = await st.api.get('/api/p/kline/intraday_multi/' + encodeURIComponent('880008.SH') + '?days=2');
    if (!st.alive || (seq != null && seq !== st.loadSeq)) return;
    const prev = (Array.isArray(r?.days) ? r.days : []).filter((d) => d?.date && String(d.date) !== st.aDate).pop();
    if (prev?.points?.length) { st.aBase['880008.SH'] = cumBySlot(prev); st.baseDate = st.aDate; st.sigs.L = ''; paint(st); }
  } catch (e) {}
}

export async function load(st, opts) {
  if (!st?.alive || !st.api) return;
  const seq = ++st.loadSeq, o = opts || {}, shared = o.sharedSeries || null;
  if (shared) HERO_ASHARE_SPECS.forEach((c) => { if (!c.virtual && shared[c.ts]?.ok) { st.aSeries[c.ts] = shared[c.ts]; if (shared[c.ts].date) st.aDate = shared[c.ts].date; } });
  const codes = HERO_ASHARE_SPECS.filter((c) => !c.virtual && st.selected[c.ts] && (o.force || !shared?.[c.ts]?.ok)).map((c) => c.ts);
  const leftPromise = Promise.all(codes.map((ts) => st.api.get('/api/p/kline/intraday/' + encodeURIComponent(ts)).catch(() => null))).then((rows) => {
    if (!st.alive || seq !== st.loadSeq) return;
    rows.forEach((r, i) => applyAShare(st, codes[i], r)); st.sigs.L = ''; paint(st); loadBaseVol(st, seq);
  });
  const rightPromise = (o.skipGlobal && st.global) ? Promise.resolve()
    : st.api.get('/global-indices' + (o.force ? '?force=1' : '')).then((doc) => {
      if (!st.alive || seq !== st.loadSeq) return;
      st.global = doc || null; st.globalErr = (doc?.ok === false && !doc.sim_sealed) ? '全部外盘数据源不可用' : ''; st.sigs.R = ''; paint(st);
    }).catch((e) => { if (st.alive && seq === st.loadSeq) { st.globalErr = e?.message || String(e); st.sigs.R = ''; paint(st); } });
  await Promise.all([leftPromise, rightPromise]);
}

export function unbind(st) { if (!st) return; st.alive = false; try { st.ac.abort(); } catch (e) {} st.dom = {}; st.sync = null; }
