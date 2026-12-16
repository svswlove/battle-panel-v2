// 四象图共享天体元素层（星河巡礼 · 4+1 天体图鉴与视觉分级，纯 ESM、零裸色、零 DOM 写副作用）
import { esc, num } from './format.js';

export const CELESTIAL_KINDS = Object.freeze(['blackhole', 'meteor', 'nova', 'giant', 'remnant']);
const isAllCode = (item) => String(item?.code || '').trim().toUpperCase() === 'ALL';
const signed = (v, d = 2) => { const n = num(v); return n === null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(d)}`; };
const normalizeScopeId = (id) => { const c = String(id || 'quad').trim().replace(/[^a-zA-Z0-9_-]/g, '') || 'quad'; return c.startsWith('pvq-') ? c : `pvq-${c}`; };
const maxBy = (arr, fn) => arr.reduce((mx, x) => Math.max(mx, fn(x)), 0) || 1;
const medianPositive = (items) => { const arr = items.map((x) => num(x?.weight)).filter((w) => w !== null && w > 0).sort((a, b) => a - b); return arr.length ? (arr[Math.floor(arr.length / 2)] || 1) : 1; };
const stop = (off, tok, op) => `<stop offset="${off}%" style="stop-color:var(--${tok});stop-opacity:${op}"/>`;
const wrapFxClip = (inner, plotClipId) => (!inner ? '' : `<g class="pvq-fx-clip"${plotClipId ? ` clip-path="url(#${esc(plotClipId)})"` : ''}>${inner}</g>`);

export function readQuadrantFxMode(doc) {
  const root = (doc || (typeof document !== 'undefined' ? document : null))?.documentElement;
  if (!root || typeof root.getAttribute !== 'function') return 'classic';
  try { return String(root.getAttribute('data-quadrant-fx') || '').trim().toLowerCase() || 'classic'; } catch (_) { return 'classic'; }
}
export const isCelestialThemeActive = (doc) => { const m = readQuadrantFxMode(doc); return m === 'blackhole' || m === 'cosmic'; };

function pickTopWithRatio(scored, cap, secondRatio) {
  if (!scored.length || cap <= 0) return [];
  scored.sort((a, b) => b.score - a.score);
  const topScore = scored[0].score || 1, out = [];
  for (let i = 0; i < scored.length && out.length < cap; i += 1) {
    const it = scored[i];
    if (i > 0 && secondRatio > 0 && it.score < topScore * secondRatio) continue;
    out.push({ item: it.item, score: it.score, power: Math.max(0.45, Math.min(1, it.score / topScore)), reason: it.reason || '' });
  }
  return out;
}
function pickPolar(valid, excluded, mode, dwFloor, compact, dir) {
  const wantSide = dir > 0 ? 'in' : 'out', cands = [];
  for (const it of valid) {
    if (isAllCode(it) || excluded.has(String(it.id))) continue;
    const dw = num(it.dw), amv = num(it.amvPct), px = num(it.pricePct), exY = num(it.excessY);
    if (mode === 'sector') { if ((it.side === wantSide || it.side === 'all') && dw !== null && dw * dir >= dwFloor && amv !== null && amv * dir >= 1.0 && (px === null || (dir > 0 ? px >= 0 : px < 0))) cands.push(it); }
    else if (px !== null && px * dir >= 0.5 && exY !== null && exY * dir >= 0.5 && amv !== null && amv * dir > 0 && dw !== null && dw * dir >= 0.015) cands.push(it);
  }
  const maxDw = maxBy(cands, (it) => Math.abs(num(it.dw) || 0)), maxY = maxBy(cands, (it) => Math.abs(num(it.excessY) || 0)), maxX = maxBy(cands, (it) => Math.abs(num(it.pricePct) || 0));
  const reason = `${mode === 'sector' ? 'sector' : 'intraday'}_${dir > 0 ? 'absorb' : 'drain'}`;
  return pickTopWithRatio(cands.map((it) => {
    const absDw = Math.abs(num(it.dw) || 0);
    if (mode === 'sector') {
      const fl = num(it.flow), wr = num(it.weightRatio);
      return { item: it, reason, score: (absDw / maxDw) * 1.4 + (fl !== null && fl * dir > 0 ? Math.min(1.2, Math.log1p(Math.abs(fl)) * 0.25) : 0) + (wr !== null && wr >= 1 ? 0.35 : 0.15) + (it.bull === (dir > 0) ? 0.15 : 0) };
    }
    return { item: it, reason, score: (absDw / maxDw) * 1.2 + (Math.abs(num(it.excessY) || 0) / maxY) * 1.0 + (Math.abs(num(it.pricePct) || 0) / maxX) * 0.4 };
  }), compact ? 1 : 2, 0.60);
}
export function classifyCelestials(items, ctx = {}) {
  const result = new Map();
  if (!Array.isArray(items) || !items.length) return result;
  const mode = ctx?.mode === 'intraday' ? 'intraday' : 'sector', period = Math.max(1, num(ctx?.period) ?? 1);
  const poolSize = Math.max(0, num(ctx?.poolSize) ?? items.length), compact = Boolean(ctx?.isIndexLayer) || poolSize < 14;
  const medW = num(ctx?.medWeight), medWeight = medW !== null && medW > 0 ? medW : medianPositive(items);
  const dwFloor = Math.min(0.05, Math.max(0.01, medWeight * 0.04)), yP95 = num(ctx?.yP95), globalCap = Math.max(0, num(ctx?.maxActive) ?? (compact ? 3 : 6));
  const valid = [], remnantIds = new Set();
  for (const it of items) {
    if (!it || it.id == null) continue;
    const id = String(it.id), isExit = Boolean(it.isExit), missing = mode === 'intraday' ? (num(it.pricePct) === null || num(it.excessY) === null) : (num(it.amvPct) === null);
    if (isExit || missing) { remnantIds.add(id); result.set(id, { kind: 'remnant', rank: 0, power: 0, score: 0, reason: isExit ? 'exit' : 'missing', mode }); }
    else valid.push(it);
  }
  const excluded = new Set(), giantRaw = [], divFloor = period >= 10 ? 5.0 : 3.0;
  for (const it of valid) {
    if (isAllCode(it)) continue;
    const amv = num(it.amvPct), px = num(it.pricePct), exY = num(it.excessY), dw = num(it.dw), div = num(it.diverge);
    if (mode === 'sector' && amv !== null && amv > 0 && px !== null && px <= -0.5 && div !== null && div >= divFloor) { excluded.add(String(it.id)); giantRaw.push({ item: it, score: div + Math.abs(px), reason: 'sector_diverge' }); }
    else if (mode !== 'sector' && px !== null && px >= 0.8 && exY !== null && exY <= -1.5 && dw !== null && dw < 0) { excluded.add(String(it.id)); giantRaw.push({ item: it, score: Math.abs(exY) + px, reason: 'intraday_hollow' }); }
  }
  const giantPicked = pickTopWithRatio(giantRaw, compact ? 1 : 2, 0), bhPicked = pickPolar(valid, excluded, mode, dwFloor, compact, 1);
  bhPicked.forEach((x) => excluded.add(String(x.item.id)));
  const metPicked = pickPolar(valid, excluded, mode, dwFloor, compact, -1);
  metPicked.forEach((x) => excluded.add(String(x.item.id)));
  let novaPicked = [];
  if (!compact) {
    const novaCands = [];
    for (const it of valid) {
      if (isAllCode(it) || excluded.has(String(it.id))) continue;
      const dw = num(it.dw), amv = num(it.amvPct), px = num(it.pricePct), wr = num(it.weightRatio);
      if (mode === 'sector') {
        if (it.side !== 'in' || dw === null || dw < dwFloor || amv === null || amv < 2.0 || (px !== null && px <= 0)) continue;
        const relDw = dw / Math.max(num(it.weight) ?? 0, 0.05), rd = num(it.rankDelta);
        const trigA = Boolean(it.isNew || it.isReentry || it.flipped) || (wr !== null && wr < 1 && rd !== null && rd >= 5), trigB = wr !== null && wr < 1 && relDw >= 0.08 && amv >= 5.0;
        if (trigA || trigB) novaCands.push({ item: it, amv, relDw, wr, reason: it.isNew ? 'new' : (it.flipped ? 'flipped' : (it.isReentry ? 'reentry' : (trigB ? 'elastic' : 'rank_jump'))) });
      } else {
        const exY = num(it.excessY), sDy = num(it.surgeDy), sDx = num(it.surgeDx);
        if (wr === null || wr >= 1 || px === null || px <= 0 || exY === null || exY <= 0 || amv === null || amv <= 0) continue;
        if (sDy !== null && sDx !== null) { if (sDy >= 1.5 && sDx >= 0.5) novaCands.push({ item: it, surgeDy: sDy, exY, px, hasSurge: true, reason: 'surge' }); }
        else if (px >= 0.5 && exY >= 1.5 && yP95 !== null && exY >= yP95) novaCands.push({ item: it, surgeDy: null, exY, px, hasSurge: false, reason: 'top5' });
      }
    }
    if (novaCands.length) {
      if (mode === 'sector') {
        const maxAmv = maxBy(novaCands, (c) => c.amv), maxRel = maxBy(novaCands, (c) => c.relDw);
        novaPicked = pickTopWithRatio(novaCands.map((c) => ({ item: c.item, reason: c.reason, score: (c.amv / maxAmv) * 1.1 + (c.relDw / maxRel) * 0.9 + (c.wr !== null && c.wr < 1 ? 0.35 : 0) + (c.item.isNew || c.item.flipped ? 0.40 : (c.item.isReentry ? 0.25 : 0)) })), 2, 0.55);
      } else {
        const maxSurge = maxBy(novaCands, (c) => c.surgeDy || 0), maxY = maxBy(novaCands, (c) => c.exY || 0), maxX = maxBy(novaCands, (c) => c.px || 0);
        novaPicked = pickTopWithRatio(novaCands.map((c) => ({ item: c.item, reason: c.reason, score: c.hasSurge ? ((c.surgeDy / maxSurge) * 1.1 + (c.exY / maxY) * 0.7) : ((c.exY / maxY) * 1.2 + (c.px / maxX) * 0.6) })), 2, 0.65);
      }
    }
  }
  const buckets = { giant: giantPicked, blackhole: bhPicked, meteor: metPicked, nova: novaPicked }, usedIds = new Set(remnantIds);
  let activeCount = 0;
  const tryAllocate = (kind, idx) => {
    const entry = activeCount < globalCap ? buckets[kind]?.[idx] : null;
    if (!entry) return;
    const id = String(entry.item.id); if (usedIds.has(id)) return;
    usedIds.add(id); activeCount += 1;
    result.set(id, { kind, rank: idx + 1, power: entry.power, score: entry.score, reason: entry.reason, mode });
  };
  (compact ? ['blackhole', 'meteor', 'giant'] : ['giant', 'blackhole', 'meteor', 'nova']).forEach((k) => tryAllocate(k, 0));
  if (!compact) ['blackhole', 'meteor', 'giant', 'nova'].forEach((k) => tryAllocate(k, 1));
  return result;
}
export function renderCelestialDefs(scopeId, activeKinds) {
  const kinds = new Set();
  if (activeKinds instanceof Map) activeKinds.forEach((v) => { if (v?.kind) kinds.add(v.kind); });
  else if (activeKinds instanceof Set || Array.isArray(activeKinds)) activeKinds.forEach((k) => { if (typeof k === 'string') kinds.add(k); });
  if (!kinds.size) return '';
  const sid = normalizeScopeId(scopeId), parts = [];
  if (kinds.has('blackhole')) parts.push(`<radialGradient id="${sid}-bh-halo" cx="50%" cy="50%" r="50%">${stop(0, 'bg', 0.96)}${stop(38, 'warn', 0.42)}${stop(56, 'up-solid', 0.34)}${stop(76, 'purple-300', 0.16)}${stop(100, 'accent', 0)}</radialGradient><radialGradient id="${sid}-bh-core" cx="50%" cy="50%" r="50%">${stop(0, 'bg', 1)}${stop(80, 'bg', 1)}${stop(100, 'card', 1)}</radialGradient><clipPath id="${sid}-bh-back"><rect x="-140" y="-140" width="280" height="140.3"/></clipPath><clipPath id="${sid}-bh-front"><rect x="-140" y="-0.3" width="280" height="140.3"/></clipPath>`);
  if (kinds.has('meteor')) parts.push(`<linearGradient id="${sid}-met-tail" x1="0%" y1="50%" x2="100%" y2="50%">${stop(0, 'down-solid', 0.56)}${stop(44, 'cyan-300', 0.30)}${stop(100, 'cyan-300', 0)}</linearGradient>`);
  if (kinds.has('nova')) parts.push(`<radialGradient id="${sid}-nova-halo" cx="50%" cy="50%" r="50%">${stop(0, 'warn', 0.46)}${stop(52, 'up-solid', 0.22)}${stop(100, 'up-solid', 0)}</radialGradient>`);
  return parts.join('');
}
export function renderCelestialBubble(item, info, hostOpts = {}) {
  const sid = normalizeScopeId(hostOpts.scopeId), plotClipId = hostOpts.plotClipId ? String(hostOpts.plotClipId) : '', kind = info?.kind || 'normal', rank = info?.rank || 1;
  const cx = (num(item?.cx) ?? 0).toFixed(1), cy = (num(item?.cy) ?? 0).toFixed(1), rr = Math.max(4, num(item?.r) ?? 8), rrS = rr.toFixed(1);
  const fill = item?.fill || 'var(--dim)', dashAttr = hostOpts.dashAttr ? String(hostOpts.dashAttr) : '', pinRingHtml = hostOpts.pinRingHtml ? String(hostOpts.pinRingHtml) : '';
  const baseCls = hostOpts.wrapperClass ? `${String(hostOpts.wrapperClass).trim()} ` : '', extraAttrs = hostOpts.wrapperAttrs ? ` ${String(hostOpts.wrapperAttrs).trim()}` : '';
  const aria = esc(hostOpts.ariaLabel || item?.name || ''), titleMarkup = hostOpts.titleAttr ? ` title="${esc(hostOpts.titleAttr)}"` : '', cleanName = esc(item?.name || ''), tr = `translate(${cx} ${cy})`;
  const wrap = (cls, k, extra, body) => `<g class="${baseCls}${cls}"${extraAttrs} data-celestial="${k}" data-celestial-name="${cleanName}"${extra} tabindex="0" role="button" aria-label="${aria}"${titleMarkup}>${body}${pinRingHtml}</g>`;
  if (kind === 'blackhole') {
    const haloR = Math.max(rr + 6, rr * (rank === 1 ? 2.05 : 1.80)).toFixed(1), diskR = Math.max(rr + 4.5, rr * 1.65).toFixed(1), diskR2 = Math.max(rr + 2.4, rr * 1.32).toFixed(1), diskR3 = Math.max(rr + 3.5, rr * 1.48).toFixed(1);
    const diskPlane = `<g class="pvq-bh-plane" transform="scale(1 0.42)"><circle class="pvq-bh-disk-base" cx="0" cy="0" r="${diskR}" fill="none" style="stroke:var(--up-solid)" stroke-width="${(2.2 + rr * 0.08).toFixed(2)}" opacity="0.24"/><circle class="pvq-bh-disk-base2" cx="0" cy="0" r="${diskR2}" fill="none" style="stroke:var(--warn)" stroke-width="${(1.05 + rr * 0.04).toFixed(2)}" opacity="0.28"/><g class="pvq-anim pvq-bh-spin"><circle class="pvq-bh-disk" cx="0" cy="0" r="${diskR}" pathLength="100" fill="none" style="stroke:var(--up-solid)" stroke-width="${(1.4 + rr * 0.055).toFixed(2)}" stroke-linecap="round" stroke-dasharray="20 14 8 18 14 26" opacity="0.88"/><circle class="pvq-bh-disk3" cx="0" cy="0" r="${diskR3}" pathLength="100" fill="none" style="stroke:var(--fg)" stroke-width="${(0.75 + rr * 0.025).toFixed(2)}" stroke-linecap="round" stroke-dasharray="6 38 4 52" opacity="0.78"/></g><g class="pvq-anim pvq-bh-spin pvq-bh-spin-in"><circle class="pvq-bh-disk2" cx="0" cy="0" r="${diskR2}" pathLength="100" fill="none" style="stroke:var(--warn)" stroke-width="${(1.05 + rr * 0.04).toFixed(2)}" stroke-linecap="round" stroke-dasharray="16 20 9 21 12 22" opacity="0.86"/></g></g>`;
    return wrap(`vq-bh pvq-cel pvq-cel-bh pvq-bh-r${rank}`, 'blackhole', '', wrapFxClip(`<g transform="${tr}"><circle class="pvq-anim pvq-bh-halo" cx="0" cy="0" r="${haloR}" fill="url(#${sid}-bh-halo)"/></g><g class="pvq-bh-tilt pvq-bh-back" transform="${tr} rotate(-22)" opacity="0.78"><g clip-path="url(#${sid}-bh-back)">${diskPlane}</g></g>`, plotClipId) + `<g transform="${tr}"><circle class="pvq-core-ring pvq-bh-photon" cx="0" cy="0" r="${rrS}" fill="none" style="stroke:${fill}" stroke-width="2.1"${dashAttr}/><circle class="pvq-bh-core" cx="0" cy="0" r="${(rr * 0.70).toFixed(1)}" fill="url(#${sid}-bh-core)" style="stroke:var(--warn)" stroke-opacity="0.72" stroke-width="1"/></g>` + wrapFxClip(`<g class="pvq-bh-tilt pvq-bh-front" transform="${tr} rotate(-22)"><g clip-path="url(#${sid}-bh-front)">${diskPlane}</g></g>`, plotClipId));
  }
  if (kind === 'meteor') {
    const tailExt = Math.min(rr * 0.9 + 6, 15), tipX = (rr + tailExt).toFixed(1), halfW = (rr * 0.78).toFixed(1), bowR = rr + 2.2, bx = (-bowR * 0.574).toFixed(1), by = (bowR * 0.819).toFixed(1);
    const fx = wrapFxClip(`<g class="pvq-met-frame" transform="${tr} rotate(-58)"><path class="pvq-met-wake" d="M 0 -${halfW} L ${tipX} 0 L 0 ${halfW} Z" fill="url(#${sid}-met-tail)"/><g class="pvq-anim pvq-anim-pulse pvq-met-streaks"><line x1="${(rr * 0.55).toFixed(1)}" y1="${(-rr * 0.36).toFixed(1)}" x2="${((rr + tailExt) * 0.84).toFixed(1)}" y2="${(-rr * 0.14).toFixed(1)}" style="stroke:var(--cyan-300)" stroke-width="1.2" stroke-linecap="round"/><line x1="${(rr * 0.70).toFixed(1)}" y1="${(rr * 0.34).toFixed(1)}" x2="${((rr + tailExt) * 0.92).toFixed(1)}" y2="${(rr * 0.12).toFixed(1)}" style="stroke:var(--fg)" stroke-width="0.95" stroke-linecap="round" opacity="0.82"/></g><path class="pvq-anim pvq-met-bow" d="M ${bx} -${by} A ${bowR.toFixed(1)} ${bowR.toFixed(1)} 0 0 0 ${bx} ${by}" fill="none" style="stroke:var(--cyan-300)" stroke-width="1.5" stroke-linecap="round"/></g>`, plotClipId);
    const glint = rr >= 6 ? `<circle class="pvq-met-glint" cx="${(-rr * 0.22).toFixed(1)}" cy="${(rr * 0.26).toFixed(1)}" r="${Math.max(1.3, rr * 0.22).toFixed(1)}" style="fill:var(--cyan-300)" opacity="0.42"/>` : '';
    return wrap(`pvq-cel pvq-cel-meteor pvq-met-r${rank}`, 'meteor', '', `${fx}<g transform="${tr}"><circle class="pvq-core-ring pvq-met-core" cx="0" cy="0" r="${rrS}" style="fill:${fill};stroke:var(--down-solid)" fill-opacity="0.82" stroke-width="1.6"${dashAttr}/>${glint}</g>`);
  }
  if (kind === 'nova') {
    const armS = Math.max(rr + 4.5, Math.min(rr * 1.55, rr + 8)).toFixed(1), dArm = (Math.max(rr + 2.2, Math.min(rr * 1.24, rr + 4.5)) * 0.707).toFixed(1), w = Math.max(1.0, Math.min(2.1, rr * 0.16)).toFixed(1);
    const fx = wrapFxClip(`<g transform="${tr}"><circle class="pvq-nova-halo" cx="0" cy="0" r="${Math.min(rr + 9, Math.max(rr + 4.5, rr * 1.58)).toFixed(1)}" fill="url(#${sid}-nova-halo)"/><g class="pvq-anim pvq-anim-pulse pvq-nova-pulse"><circle cx="0" cy="0" r="${Math.min(rr, (rr + 9) / 1.6).toFixed(1)}" fill="none" style="stroke:var(--warn)" stroke-width="1.25"/></g><g class="pvq-anim pvq-nova-rays"><path d="M 0 -${armS} L ${w} -${w} L ${armS} 0 L ${w} ${w} L 0 ${armS} L -${w} ${w} L -${armS} 0 L -${w} -${w} Z" style="fill:var(--warn)" opacity="0.86"/><path d="M -${dArm} -${dArm} L ${dArm} ${dArm} M ${dArm} -${dArm} L -${dArm} ${dArm}" style="stroke:var(--fg)" stroke-width="0.9" stroke-linecap="round" opacity="0.62"/></g></g>`, plotClipId);
    return wrap(`pvq-cel pvq-cel-nova pvq-nova-r${rank}`, 'nova', '', `${fx}<g transform="${tr}"><circle class="pvq-core-ring pvq-nova-core" cx="0" cy="0" r="${rrS}" style="fill:${fill};stroke:var(--warn)" fill-opacity="0.88" stroke-width="1.6"${dashAttr}/><circle class="pvq-nova-glint" cx="0" cy="0" r="${Math.max(1.4, rr * 0.26).toFixed(1)}" style="fill:var(--fg)" opacity="0.90"/></g>`);
  }
  if (kind === 'giant') {
    const fx = wrapFxClip(`<g transform="${tr}"><g class="pvq-anim pvq-anim-pulse pvq-giant-shell"><circle cx="0" cy="0" r="${(rr + 3.2).toFixed(1)}" fill="none" style="stroke:var(--warn)" stroke-width="1.35" stroke-dasharray="3.5 3"/></g></g>`, plotClipId);
    const innerRing = rr >= 9 ? `<circle class="pvq-giant-inner" cx="0" cy="0" r="${(rr * 0.54).toFixed(1)}" fill="none" style="stroke:var(--warn)" stroke-width="1.1" stroke-dasharray="2.5 2.5" opacity="0.74"/>` : '';
    return wrap(`pvq-cel pvq-cel-giant pvq-giant-r${rank}`, 'giant', '', `${fx}<g transform="${tr}"><circle class="pvq-core-ring pvq-giant-core" cx="0" cy="0" r="${rrS}" style="fill:${fill};stroke:${fill}" fill-opacity="0.16" stroke-width="1.8"${dashAttr}/>${innerRing}</g>`);
  }
  if (kind === 'remnant') {
    const exitTxt = hostOpts.exitMark || item?.isExit ? '<text class="vq-x pvq-exit-x" x="0" y="3.5" text-anchor="middle">✕</text>' : '';
    return wrap('pvq-cel pvq-cel-remnant', 'remnant', ' opacity="0.45"', `<g transform="${tr}"><circle class="pvq-rem-ring" cx="0" cy="0" r="${(rr + 2.0).toFixed(1)}" fill="none" style="stroke:var(--dim)" stroke-width="1" stroke-dasharray="2 3" opacity="0.55"/><circle class="pvq-core-ring pvq-rem-core" cx="0" cy="0" r="${rrS}" style="fill:${fill};stroke:${fill}" fill-opacity="0.55" stroke-width="1.4"${dashAttr}/>${exitTxt}</g>`);
  }
  const hiDot = rr >= 7 ? `<circle class="pvq-norm-hi" cx="${(-rr * 0.30).toFixed(1)}" cy="${(-rr * 0.30).toFixed(1)}" r="${Math.max(1.4, rr * 0.20).toFixed(1)}" style="fill:var(--fg)" fill-opacity="0.24"/>` : '';
  return wrap('pvq-cel pvq-cel-normal', 'normal', '', `<g transform="${tr}"><circle class="pvq-core-ring pvq-norm-core" cx="0" cy="0" r="${rrS}" style="fill:${fill};stroke:${fill}" fill-opacity="0.78" stroke-width="1.5"${dashAttr}/>${hiDot}</g>`);
}
export function formatCelestialTip(info, item = {}, ctx = {}) {
  if (!info?.kind || info.kind === 'normal') return null;
  const mode = ctx?.mode || info.mode || 'sector', dw = num(item?.dw), amv = num(item?.amvPct), px = num(item?.pricePct), exY = num(item?.excessY), div = num(item?.diverge), fl = num(item?.flow), w = num(item?.weight), rd = num(item?.rankDelta), sDy = num(item?.surgeDy);
  const meta = {
    blackhole: ['吸金黑洞', 'pvq-tip-bh', () => (mode === 'intraday' ? `实时Δ权重 ${signed(dw)}pp · 超额 ${signed(exY)}pp` : `权重 ${signed(dw)}pp${fl !== null && fl > 0 ? ` · 主力 +${fl.toFixed(1)}亿` : ` · 活跃 ${signed(amv)}%`}`)],
    meteor: ['坠落陨石', 'pvq-tip-met', () => (mode === 'intraday' ? `实时Δ权重 ${signed(dw)}pp · 超额 ${signed(exY)}pp` : `权重 ${signed(dw)}pp${fl !== null && fl < 0 ? ` · 主力 ${fl.toFixed(1)}亿` : ` · 活跃 ${signed(amv)}%`}`)],
    nova: ['突围新星', 'pvq-tip-nova', () => {
      if (mode === 'intraday') return sDy !== null ? `盘中脉冲 ${signed(sDy)}pp · 超额 ${signed(exY)}pp` : `小盘超额前5% ${signed(exY)}pp`;
      const tagMap = { new: '新进前10%', flipped: '翻榜突围', reentry: '重入前10%', rank_jump: `名次跃升 +${rd !== null ? Math.round(rd) : 0}`, elastic: `小盘高弹性 +${dw !== null ? Math.round((dw / Math.max(w ?? 0, 0.05)) * 100) : 0}%` };
      return `${tagMap[info.reason] || '中小盘突围'} · 活跃 ${signed(amv)}%`;
    }],
    giant: ['虚火红巨星', 'pvq-tip-giant', () => (mode === 'intraday' ? `涨幅 ${signed(px)}% 但超额 ${signed(exY)}pp（缩量虚拉）` : `AMV ${signed(amv)}% / 真实 ${signed(px)}%（背离 ${signed(div)}pp）`)],
    remnant: ['熄灭矮星', 'pvq-tip-rem', () => (item?.isExit ? '退出榜单' : '活跃数据缺失')],
  }[info.kind];
  if (!meta) return null;
  const [label, cls, buildDetail] = meta, detail = buildDetail();
  return { kind: info.kind, label, detail, text: `${label}：${detail}`, html: `<div class="pvq-tip-row"><span class="pvq-tip-badge ${cls}">${esc(label)}</span><span class="pvq-tip-detail">${esc(detail)}</span></div>` };
}
export function renderCelestialLegendHtml(doc) {
  return !isCelestialThemeActive(doc) ? '' : '<span class="pvq-legend" aria-label="星河天体图例"><span class="pvq-lg-i pvq-lg-bh" title="主战场资金净流入极核"><i class="pvq-lg-ic"></i>黑洞·吸金</span><span class="pvq-lg-i pvq-lg-met" title="主战场资金急撤重度失血"><i class="pvq-lg-ic"></i>陨石·失血</span><span class="pvq-lg-i pvq-lg-nova" title="中小体量高弹性突围点火"><i class="pvq-lg-ic"></i>新星·突围</span><span class="pvq-lg-i pvq-lg-giant" title="量价背离或缩量空心虚涨警示"><i class="pvq-lg-ic"></i>红巨星·虚火</span></span>';
}
