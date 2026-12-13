/**
 * 四象图共享天体元素层（星河巡礼 · 4+1 天体图鉴与视觉分级，唯一事实源）
 *
 * 硬约束：
 * - 纯 ESM（Browser + Node 通用），import 期零 DOM 写副作用；
 * - 100% 官方语义 token（零裸色、零未登记变量）；
 * - 纯 SVG + GPU CSS（仅 transform / opacity），零 JS rAF、零 blur、零椭圆旋转；
 * - 严守面积正比权重（真半径 r 绝不强吹）、A 股红涨绿跌、前10%实线/后10%虚线 dashAttr；
 * - 废除跨图共用象限枚举：分类器只读 ctx.mode 与纯物理量字段。
 */

import { esc } from './format.js';

export const CELESTIAL_KINDS = Object.freeze([
  'blackhole',
  'meteor',
  'nova',
  'giant',
  'remnant',
]);

function fin(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function isAllCode(item) {
  return String((item && item.code) || '').trim().toUpperCase() === 'ALL';
}

function signed(v, digits = 2) {
  const n = fin(v);
  if (n === null) return '—';
  return (n > 0 ? '+' : '') + n.toFixed(digits);
}

function normalizeScopeId(scopeId) {
  const raw = String(scopeId || 'quad').trim().replace(/[^a-zA-Z0-9_-]/g, '');
  const clean = raw || 'quad';
  return clean.startsWith('pvq-') ? clean : ('pvq-' + clean);
}

function medianPositive(items) {
  const arr = [];
  for (let i = 0; i < items.length; i += 1) {
    const w = fin(items[i] && items[i].weight);
    if (w !== null && w > 0) arr.push(w);
  }
  if (!arr.length) return 1;
  arr.sort((a, b) => a - b);
  return arr[Math.floor(arr.length / 2)] || 1;
}

function maxBy(arr, fn) {
  let mx = 0;
  for (let i = 0; i < arr.length; i += 1) {
    const v = fn(arr[i]);
    if (v > mx) mx = v;
  }
  return mx || 1;
}

/** 读取当前主题声明的四象图特效模式（绝不写死主题名）。 */
export function readQuadrantFxMode(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  const root = d && d.documentElement;
  if (!root || typeof root.getAttribute !== 'function') return 'classic';
  try {
    return String(root.getAttribute('data-quadrant-fx') || '').trim().toLowerCase() || 'classic';
  } catch (err) {
    return 'classic';
  }
}

/** 当前主题是否启用星河天体图鉴（兼容 blackhole 与未来 cosmic 别名）。 */
export function isCelestialThemeActive(doc) {
  const mode = readQuadrantFxMode(doc);
  return mode === 'blackhole' || mode === 'cosmic';
}

function pickTopWithRatio(scored, cap, secondRatio) {
  if (!scored.length || cap <= 0) return [];
  scored.sort((a, b) => b.score - a.score);
  const topScore = scored[0].score || 1;
  const out = [];
  for (let i = 0; i < scored.length && out.length < cap; i += 1) {
    const it = scored[i];
    if (i > 0 && secondRatio > 0 && it.score < topScore * secondRatio) continue;
    out.push({
      item: it.item,
      score: it.score,
      power: Math.max(0.45, Math.min(1, it.score / topScore)),
      reason: it.reason || '',
    });
  }
  return out;
}

/**
 * 统一天体分类器（4 类主动异象 + 1 类静默降噪 remnant）。
 *
 * 严格互斥顺序：remnant -> giant（先踢虚火防混入多头）-> blackhole -> meteor -> nova -> normal。
 * 全局同屏硬顶：标准视图 <= 6（两轮公平分配），紧凑/指数视图 <= 3（nova = 0）。
 *
 * @param {Array<object>} items 标准化 QuadItem 数组
 * @param {object} [ctx] QuadContext: { mode, period, isIndexLayer, poolSize, medWeight, yP95, maxActive }
 * @returns {Map<string, object>} Map<item.id, CelestialInfo>
 */
export function classifyCelestials(items, ctx = {}) {
  const result = new Map();
  if (!Array.isArray(items) || !items.length) return result;

  const mode = ctx && ctx.mode === 'intraday' ? 'intraday' : 'sector';
  const period = Math.max(1, fin(ctx && ctx.period) ?? 1);
  const poolSize = Math.max(0, fin(ctx && ctx.poolSize) ?? items.length);
  const isIndexLayer = Boolean(ctx && ctx.isIndexLayer);
  const compact = isIndexLayer || poolSize < 14;
  const medWeightRaw = fin(ctx && ctx.medWeight);
  const medWeight = (medWeightRaw !== null && medWeightRaw > 0) ? medWeightRaw : medianPositive(items);
  const dwFloor = Math.min(0.05, Math.max(0.01, medWeight * 0.04));
  const yP95 = fin(ctx && ctx.yP95);
  const globalCap = Math.max(0, fin(ctx && ctx.maxActive) ?? (compact ? 3 : 6));

  const valid = [];
  const remnantIds = new Set();

  // 1) remnant（静默降噪，零动画、不占配额）
  for (let i = 0; i < items.length; i += 1) {
    const it = items[i];
    if (!it || it.id == null) continue;
    const id = String(it.id);
    const isExit = Boolean(it.isExit);
    const amv = fin(it.amvPct);
    const px = fin(it.pricePct);
    const exY = fin(it.excessY);
    const missing = mode === 'intraday' ? (px === null || exY === null) : (amv === null);
    if (isExit || missing) {
      remnantIds.add(id);
      result.set(id, {
        kind: 'remnant',
        rank: 0,
        power: 0,
        score: 0,
        reason: isExit ? 'exit' : 'missing',
        mode,
      });
      continue;
    }
    valid.push(it);
  }

  // 2) giant（虚火红巨星：先于黑洞/新星判定，杜绝背离假红混入多头天体）
  const giantTriggeredIds = new Set();
  const giantRaw = [];
  const divFloor = period >= 10 ? 5.0 : 3.0;
  for (let i = 0; i < valid.length; i += 1) {
    const it = valid[i];
    if (isAllCode(it)) continue;
    const amv = fin(it.amvPct);
    const px = fin(it.pricePct);
    const exY = fin(it.excessY);
    const dw = fin(it.dw);
    const div = fin(it.diverge);
    if (mode === 'sector') {
      if (amv !== null && amv > 0 && px !== null && px <= -0.5 && div !== null && div >= divFloor) {
        giantTriggeredIds.add(String(it.id));
        giantRaw.push({ item: it, score: div + Math.abs(px), reason: 'sector_diverge' });
      }
    } else if (px !== null && px >= 0.8 && exY !== null && exY <= -1.5 && dw !== null && dw < 0) {
      giantTriggeredIds.add(String(it.id));
      giantRaw.push({ item: it, score: Math.abs(exY) + px, reason: 'intraday_hollow' });
    }
  }
  const giantPicked = pickTopWithRatio(giantRaw, compact ? 1 : 2, 0);

  // 3) blackhole（吸金黑洞：补齐 amvPct > 0 护栏，根治大盘大跌日绿球变黑洞 Bug）
  const bhCands = [];
  for (let i = 0; i < valid.length; i += 1) {
    const it = valid[i];
    const id = String(it.id);
    if (isAllCode(it) || giantTriggeredIds.has(id)) continue;
    const dw = fin(it.dw);
    const amv = fin(it.amvPct);
    const px = fin(it.pricePct);
    const exY = fin(it.excessY);
    if (mode === 'sector') {
      const sideOk = it.side === 'in' || it.side === 'all';
      if (sideOk && dw !== null && dw >= dwFloor && amv !== null && amv >= 1.0 && (px === null || px >= 0)) {
        bhCands.push(it);
      }
    } else if (
      px !== null && px >= 0.5
      && exY !== null && exY >= 0.5
      && amv !== null && amv > 0
      && dw !== null && dw >= 0.015
    ) {
      bhCands.push(it);
    }
  }
  const bhMaxDw = maxBy(bhCands, (it) => fin(it.dw) || 0);
  const bhMaxY = maxBy(bhCands, (it) => fin(it.excessY) || 0);
  const bhMaxX = maxBy(bhCands, (it) => fin(it.pricePct) || 0);
  const bhRaw = bhCands.map((it) => {
    const dw = fin(it.dw) || 0;
    if (mode === 'sector') {
      const fl = fin(it.flow);
      const flowBonus = fl !== null && fl > 0 ? Math.min(1.2, Math.log1p(fl) * 0.25) : 0;
      const wr = fin(it.weightRatio);
      const wBonus = wr !== null && wr >= 1 ? 0.35 : 0.15;
      const bullBonus = it.bull === true ? 0.15 : 0;
      return { item: it, score: (dw / bhMaxDw) * 1.4 + flowBonus + wBonus + bullBonus, reason: 'sector_absorb' };
    }
    const exY = fin(it.excessY) || 0;
    const px = fin(it.pricePct) || 0;
    return { item: it, score: (dw / bhMaxDw) * 1.2 + (exY / bhMaxY) * 1.0 + (px / bhMaxX) * 0.4, reason: 'intraday_absorb' };
  });
  const bhPicked = pickTopWithRatio(bhRaw, compact ? 1 : 2, 0.60);
  const bhIds = new Set(bhPicked.map((x) => String(x.item.id)));

  // 4) meteor（坠落陨石：黑洞镜像）
  const metCands = [];
  for (let i = 0; i < valid.length; i += 1) {
    const it = valid[i];
    const id = String(it.id);
    if (isAllCode(it) || giantTriggeredIds.has(id) || bhIds.has(id)) continue;
    const dw = fin(it.dw);
    const amv = fin(it.amvPct);
    const px = fin(it.pricePct);
    const exY = fin(it.excessY);
    if (mode === 'sector') {
      const sideOk = it.side === 'out' || it.side === 'all';
      if (sideOk && dw !== null && dw <= -dwFloor && amv !== null && amv <= -1.0 && (px === null || px < 0)) {
        metCands.push(it);
      }
    } else if (
      px !== null && px <= -0.5
      && exY !== null && exY <= -0.5
      && amv !== null && amv < 0
      && dw !== null && dw <= -0.015
    ) {
      metCands.push(it);
    }
  }
  const metMaxDw = maxBy(metCands, (it) => Math.abs(fin(it.dw) || 0));
  const metMaxY = maxBy(metCands, (it) => Math.abs(fin(it.excessY) || 0));
  const metMaxX = maxBy(metCands, (it) => Math.abs(fin(it.pricePct) || 0));
  const metRaw = metCands.map((it) => {
    const absDw = Math.abs(fin(it.dw) || 0);
    if (mode === 'sector') {
      const fl = fin(it.flow);
      const negFlowBonus = fl !== null && fl < 0 ? Math.min(1.2, Math.log1p(Math.abs(fl)) * 0.25) : 0;
      const wr = fin(it.weightRatio);
      const wBonus = wr !== null && wr >= 1 ? 0.35 : 0.15;
      const bearBonus = it.bull === false ? 0.15 : 0;
      return { item: it, score: (absDw / metMaxDw) * 1.4 + negFlowBonus + wBonus + bearBonus, reason: 'sector_drain' };
    }
    const absY = Math.abs(fin(it.excessY) || 0);
    const absX = Math.abs(fin(it.pricePct) || 0);
    return { item: it, score: (absDw / metMaxDw) * 1.2 + (absY / metMaxY) * 1.0 + (absX / metMaxX) * 0.4, reason: 'intraday_drain' };
  });
  const metPicked = pickTopWithRatio(metRaw, compact ? 1 : 2, 0.60);
  const metIds = new Set(metPicked.map((x) => String(x.item.id)));

  // 5) nova（突围新星：紧凑/指数池恒为 0）
  let novaPicked = [];
  if (!compact) {
    const novaCands = [];
    for (let i = 0; i < valid.length; i += 1) {
      const it = valid[i];
      const id = String(it.id);
      if (isAllCode(it) || giantTriggeredIds.has(id) || bhIds.has(id) || metIds.has(id)) continue;
      const dw = fin(it.dw);
      const amv = fin(it.amvPct);
      const px = fin(it.pricePct);
      const wr = fin(it.weightRatio);
      if (mode === 'sector') {
        if (it.side !== 'in' || dw === null || dw < dwFloor || amv === null || amv < 2.0) continue;
        if (px !== null && px <= 0) continue;
        const w = fin(it.weight) ?? 0;
        const relDw = dw / Math.max(w, 0.05);
        const rd = fin(it.rankDelta);
        const trigA = Boolean(it.isNew) || Boolean(it.isReentry) || Boolean(it.flipped)
          || (wr !== null && wr < 1 && rd !== null && rd >= 5);
        const trigB = wr !== null && wr < 1 && relDw >= 0.08 && amv >= 5.0;
        if (!trigA && !trigB) continue;
        const reason = it.isNew ? 'new'
          : (it.flipped ? 'flipped'
            : (it.isReentry ? 'reentry'
              : (trigB ? 'elastic' : 'rank_jump')));
        novaCands.push({ item: it, amv, relDw, wr, reason });
      } else {
        const exY = fin(it.excessY);
        if (wr === null || wr >= 1 || px === null || px <= 0 || exY === null || exY <= 0 || amv === null || amv <= 0) continue;
        const sDy = fin(it.surgeDy);
        const sDx = fin(it.surgeDx);
        if (sDy !== null && sDx !== null) {
          if (sDy >= 1.5 && sDx >= 0.5) {
            novaCands.push({ item: it, surgeDy: sDy, exY, px, hasSurge: true, reason: 'surge' });
          }
        } else if (px >= 0.5 && exY >= 1.5 && yP95 !== null && exY >= yP95) {
          novaCands.push({ item: it, surgeDy: null, exY, px, hasSurge: false, reason: 'top5' });
        }
      }
    }
    if (novaCands.length) {
      if (mode === 'sector') {
        const maxAmv = maxBy(novaCands, (c) => c.amv);
        const maxRel = maxBy(novaCands, (c) => c.relDw);
        const novaRaw = novaCands.map((c) => {
          const smallBonus = c.wr !== null && c.wr < 1 ? 0.35 : 0;
          const badgeBonus = (c.item.isNew || c.item.flipped) ? 0.40 : (c.item.isReentry ? 0.25 : 0);
          return {
            item: c.item,
            score: (c.amv / maxAmv) * 1.1 + (c.relDw / maxRel) * 0.9 + smallBonus + badgeBonus,
            reason: c.reason,
          };
        });
        novaPicked = pickTopWithRatio(novaRaw, 2, 0.55);
      } else {
        const maxSurge = maxBy(novaCands, (c) => c.surgeDy || 0);
        const maxY = maxBy(novaCands, (c) => c.exY || 0);
        const maxX = maxBy(novaCands, (c) => c.px || 0);
        const novaRaw = novaCands.map((c) => ({
          item: c.item,
          score: c.hasSurge
            ? ((c.surgeDy / maxSurge) * 1.1 + (c.exY / maxY) * 0.7)
            : ((c.exY / maxY) * 1.2 + (c.px / maxX) * 0.6),
          reason: c.reason,
        }));
        novaPicked = pickTopWithRatio(novaRaw, 2, 0.65);
      }
    }
  }

  // 6) 两轮公平配额截断（确保所有激活类别不被单一类别饿死，同时硬顶 <=6 / <=3）
  const buckets = {
    giant: giantPicked,
    blackhole: bhPicked,
    meteor: metPicked,
    nova: novaPicked,
  };
  const pass1Order = compact ? ['blackhole', 'meteor', 'giant'] : ['giant', 'blackhole', 'meteor', 'nova'];
  const pass2Order = compact ? [] : ['blackhole', 'meteor', 'giant', 'nova'];
  const activeAllocated = [];
  const usedIds = new Set(remnantIds);

  const tryAllocate = (kind, idx) => {
    if (activeAllocated.length >= globalCap) return;
    const entry = buckets[kind] && buckets[kind][idx];
    if (!entry) return;
    const id = String(entry.item.id);
    if (usedIds.has(id)) return;
    usedIds.add(id);
    activeAllocated.push({
      id,
      kind,
      rank: idx + 1,
      power: entry.power,
      score: entry.score,
      reason: entry.reason,
      mode,
    });
  };

  for (let i = 0; i < pass1Order.length; i += 1) tryAllocate(pass1Order[i], 0);
  for (let i = 0; i < pass2Order.length; i += 1) tryAllocate(pass2Order[i], 1);

  for (let i = 0; i < activeAllocated.length; i += 1) {
    const a = activeAllocated[i];
    result.set(a.id, {
      kind: a.kind,
      rank: a.rank,
      power: a.power,
      score: a.score,
      reason: a.reason,
      mode: a.mode,
    });
  }
  return result;
}

function collectActiveKinds(activeKinds) {
  const out = new Set();
  if (!activeKinds) return out;
  if (activeKinds instanceof Map) {
    activeKinds.forEach((v) => { if (v && v.kind) out.add(v.kind); });
    return out;
  }
  if (activeKinds instanceof Set || Array.isArray(activeKinds)) {
    activeKinds.forEach((k) => { if (typeof k === 'string') out.add(k); });
  }
  return out;
}

/**
 * 渲染当前四象图实际命中的天体 SVG <defs>（实例前缀隔离，100% 语义 token，零裸色）。
 *
 * @param {string} scopeId 实例前缀（自动规范化为 pvq-* 避免多卡冲突与 hex 正则误报）
 * @param {Map|Set|Array} activeKinds classifyCelestials 返回值或激活天体类型集合
 */
export function renderCelestialDefs(scopeId, activeKinds) {
  const kinds = collectActiveKinds(activeKinds);
  if (!kinds.size) return '';
  const sid = normalizeScopeId(scopeId);
  const parts = [];

  if (kinds.has('blackhole')) {
    parts.push(
      '<radialGradient id="' + sid + '-bh-halo" cx="50%" cy="50%" r="50%">'
      + '<stop offset="0%" style="stop-color:var(--bg);stop-opacity:0.96"/>'
      + '<stop offset="38%" style="stop-color:var(--warn);stop-opacity:0.42"/>'
      + '<stop offset="56%" style="stop-color:var(--up-solid);stop-opacity:0.34"/>'
      + '<stop offset="76%" style="stop-color:var(--purple-300);stop-opacity:0.16"/>'
      + '<stop offset="100%" style="stop-color:var(--accent);stop-opacity:0"/>'
      + '</radialGradient>'
      + '<radialGradient id="' + sid + '-bh-core" cx="50%" cy="50%" r="50%">'
      + '<stop offset="0%" style="stop-color:var(--bg);stop-opacity:1"/>'
      + '<stop offset="80%" style="stop-color:var(--bg);stop-opacity:1"/>'
      + '<stop offset="100%" style="stop-color:var(--card);stop-opacity:1"/>'
      + '</radialGradient>'
      + '<clipPath id="' + sid + '-bh-back"><rect x="-140" y="-140" width="280" height="140.3"/></clipPath>'
      + '<clipPath id="' + sid + '-bh-front"><rect x="-140" y="-0.3" width="280" height="140.3"/></clipPath>'
    );
  }
  if (kinds.has('meteor')) {
    parts.push(
      '<linearGradient id="' + sid + '-met-tail" x1="0%" y1="50%" x2="100%" y2="50%">'
      + '<stop offset="0%" style="stop-color:var(--down-solid);stop-opacity:0.56"/>'
      + '<stop offset="44%" style="stop-color:var(--cyan-300);stop-opacity:0.30"/>'
      + '<stop offset="100%" style="stop-color:var(--cyan-300);stop-opacity:0"/>'
      + '</linearGradient>'
    );
  }
  if (kinds.has('nova')) {
    parts.push(
      '<radialGradient id="' + sid + '-nova-halo" cx="50%" cy="50%" r="50%">'
      + '<stop offset="0%" style="stop-color:var(--warn);stop-opacity:0.46"/>'
      + '<stop offset="52%" style="stop-color:var(--up-solid);stop-opacity:0.22"/>'
      + '<stop offset="100%" style="stop-color:var(--up-solid);stop-opacity:0"/>'
      + '</radialGradient>'
    );
  }
  return parts.join('');
}

function wrapFxClip(inner, plotClipId) {
  if (!inner) return '';
  const clipAttr = plotClipId ? (' clip-path="url(#' + esc(plotClipId) + ')"') : '';
  return '<g class="pvq-fx-clip"' + clipAttr + '>' + inner + '</g>';
}

/**
 * 渲染单个四象气泡（统一承接 4+1 天体与常规星体，严守真半径、双层 <g> 与宿主交互契约）。
 *
 * @param {object} item QuadItem（必须含 cx, cy, r, fill, name）
 * @param {object|null} info classifyCelestials().get(item.id) 或 null（常规星体）
 * @param {object} [hostOpts] { scopeId, plotClipId, wrapperClass, wrapperAttrs, dashAttr, pinRingHtml, ariaLabel, titleAttr, exitMark }
 */
export function renderCelestialBubble(item, info, hostOpts = {}) {
  const sid = normalizeScopeId(hostOpts.scopeId);
  const plotClipId = hostOpts.plotClipId ? String(hostOpts.plotClipId) : '';
  const kind = (info && info.kind) || 'normal';
  const rank = (info && info.rank) || 1;
  const cxNum = fin(item && item.cx) ?? 0;
  const cyNum = fin(item && item.cy) ?? 0;
  const cx = cxNum.toFixed(1);
  const cy = cyNum.toFixed(1);
  const rr = Math.max(4, fin(item && item.r) ?? 8);
  const rrS = rr.toFixed(1);
  const fill = (item && item.fill) || 'var(--dim)';
  const dashAttr = hostOpts.dashAttr ? String(hostOpts.dashAttr) : '';
  const pinRingHtml = hostOpts.pinRingHtml ? String(hostOpts.pinRingHtml) : '';
  const baseCls = hostOpts.wrapperClass ? (String(hostOpts.wrapperClass).trim() + ' ') : '';
  const extraAttrs = hostOpts.wrapperAttrs ? (' ' + String(hostOpts.wrapperAttrs).trim()) : '';
  const aria = esc(hostOpts.ariaLabel || (item && item.name) || '');
  const titleMarkup = hostOpts.titleAttr ? (' title="' + esc(hostOpts.titleAttr) + '"') : '';
  const cleanName = esc((item && item.name) || '');

  if (kind === 'blackhole') {
    const haloR = Math.max(rr + 6, rr * (rank === 1 ? 2.05 : 1.80)).toFixed(1);
    const diskR = Math.max(rr + 4.5, rr * 1.65).toFixed(1);
    const diskR2 = Math.max(rr + 2.4, rr * 1.32).toFixed(1);
    const diskR3 = Math.max(rr + 3.5, rr * 1.48).toFixed(1);
    const coreR = (rr * 0.70).toFixed(1);
    const wBase = (2.2 + rr * 0.08).toFixed(2);
    const w1 = (1.4 + rr * 0.055).toFixed(2);
    const w2 = (1.05 + rr * 0.04).toFixed(2);
    const w3 = (0.75 + rr * 0.025).toFixed(2);

    const diskPlane = '<g class="pvq-bh-plane" transform="scale(1 0.42)">'
      + '<circle class="pvq-bh-disk-base" cx="0" cy="0" r="' + diskR + '" fill="none" style="stroke:var(--up-solid)" stroke-width="' + wBase + '" opacity="0.24"/>'
      + '<circle class="pvq-bh-disk-base2" cx="0" cy="0" r="' + diskR2 + '" fill="none" style="stroke:var(--warn)" stroke-width="' + w2 + '" opacity="0.28"/>'
      + '<g class="pvq-anim pvq-bh-spin">'
      + '<circle class="pvq-bh-disk" cx="0" cy="0" r="' + diskR + '" pathLength="100" fill="none" style="stroke:var(--up-solid)" stroke-width="' + w1 + '" stroke-linecap="round" stroke-dasharray="20 14 8 18 14 26" opacity="0.88"/>'
      + '<circle class="pvq-bh-disk3" cx="0" cy="0" r="' + diskR3 + '" pathLength="100" fill="none" style="stroke:var(--fg)" stroke-width="' + w3 + '" stroke-linecap="round" stroke-dasharray="6 38 4 52" opacity="0.78"/>'
      + '</g>'
      + '<g class="pvq-anim pvq-bh-spin pvq-bh-spin-in">'
      + '<circle class="pvq-bh-disk2" cx="0" cy="0" r="' + diskR2 + '" pathLength="100" fill="none" style="stroke:var(--warn)" stroke-width="' + w2 + '" stroke-linecap="round" stroke-dasharray="16 20 9 21 12 22" opacity="0.86"/>'
      + '</g>'
      + '</g>';

    // 两段式 pvq-fx-clip：后盘与光晕在黑核之前，前盘在黑核之后，兼顾 3D 前后遮挡与边界防溢出
    const backClip = wrapFxClip(
      '<g transform="translate(' + cx + ' ' + cy + ')">'
      + '<circle class="pvq-anim pvq-bh-halo" cx="0" cy="0" r="' + haloR + '" fill="url(#' + sid + '-bh-halo)"/>'
      + '</g>'
      + '<g class="pvq-bh-tilt pvq-bh-back" transform="translate(' + cx + ' ' + cy + ') rotate(-22)" opacity="0.78">'
      + '<g clip-path="url(#' + sid + '-bh-back)">' + diskPlane + '</g>'
      + '</g>',
      plotClipId
    );
    const coreGroup = '<g transform="translate(' + cx + ' ' + cy + ')">'
      + '<circle class="pvq-core-ring pvq-bh-photon" cx="0" cy="0" r="' + rrS + '" fill="none" style="stroke:' + fill + '" stroke-width="2.1"' + dashAttr + '/>'
      + '<circle class="pvq-bh-core" cx="0" cy="0" r="' + coreR + '" fill="url(#' + sid + '-bh-core)" style="stroke:var(--warn)" stroke-opacity="0.72" stroke-width="1"/>'
      + '</g>';
    const frontClip = wrapFxClip(
      '<g class="pvq-bh-tilt pvq-bh-front" transform="translate(' + cx + ' ' + cy + ') rotate(-22)">'
      + '<g clip-path="url(#' + sid + '-bh-front)">' + diskPlane + '</g>'
      + '</g>',
      plotClipId
    );

    return '<g class="' + baseCls + 'vq-bh pvq-cel pvq-cel-bh pvq-bh-r' + rank + '"' + extraAttrs
      + ' data-celestial="blackhole" data-celestial-name="' + cleanName + '" tabindex="0" role="button"'
      + ' aria-label="' + aria + '"' + titleMarkup + '>'
      + backClip + coreGroup + frontClip + pinRingHtml + '</g>';
  }

  if (kind === 'meteor') {
    const tailExt = Math.min(rr * 0.9 + 6, 15);
    const tipX = (rr + tailExt).toFixed(1);
    const halfW = (rr * 0.78).toFixed(1);
    const bowR = rr + 2.2;
    const bx = (-bowR * 0.574).toFixed(1);
    const by = (bowR * 0.819).toFixed(1);
    const fxLayer = wrapFxClip(
      '<g class="pvq-met-frame" transform="translate(' + cx + ' ' + cy + ') rotate(-58)">'
      + '<path class="pvq-met-wake" d="M 0 -' + halfW + ' L ' + tipX + ' 0 L 0 ' + halfW + ' Z" fill="url(#' + sid + '-met-tail)"/>'
      + '<g class="pvq-anim pvq-anim-pulse pvq-met-streaks">'
      + '<line x1="' + (rr * 0.55).toFixed(1) + '" y1="' + (-rr * 0.36).toFixed(1) + '" x2="' + ((rr + tailExt) * 0.84).toFixed(1) + '" y2="' + (-rr * 0.14).toFixed(1) + '" style="stroke:var(--cyan-300)" stroke-width="1.2" stroke-linecap="round"/>'
      + '<line x1="' + (rr * 0.70).toFixed(1) + '" y1="' + (rr * 0.34).toFixed(1) + '" x2="' + ((rr + tailExt) * 0.92).toFixed(1) + '" y2="' + (rr * 0.12).toFixed(1) + '" style="stroke:var(--fg)" stroke-width="0.95" stroke-linecap="round" opacity="0.82"/>'
      + '</g>'
      + '<path class="pvq-anim pvq-met-bow" d="M ' + bx + ' -' + by + ' A ' + bowR.toFixed(1) + ' ' + bowR.toFixed(1) + ' 0 0 0 ' + bx + ' ' + by + '" fill="none" style="stroke:var(--cyan-300)" stroke-width="1.5" stroke-linecap="round"/>'
      + '</g>',
      plotClipId
    );
    const glint = rr >= 6
      ? ('<circle class="pvq-met-glint" cx="' + (-rr * 0.22).toFixed(1) + '" cy="' + (rr * 0.26).toFixed(1) + '" r="' + Math.max(1.3, rr * 0.22).toFixed(1) + '" style="fill:var(--cyan-300)" opacity="0.42"/>')
      : '';
    const coreGroup = '<g transform="translate(' + cx + ' ' + cy + ')">'
      + '<circle class="pvq-core-ring pvq-met-core" cx="0" cy="0" r="' + rrS + '" style="fill:' + fill + ';stroke:var(--down-solid)" fill-opacity="0.82" stroke-width="1.6"' + dashAttr + '/>'
      + glint + '</g>';

    return '<g class="' + baseCls + 'pvq-cel pvq-cel-meteor pvq-met-r' + rank + '"' + extraAttrs
      + ' data-celestial="meteor" data-celestial-name="' + cleanName + '" tabindex="0" role="button"'
      + ' aria-label="' + aria + '"' + titleMarkup + '>'
      + fxLayer + coreGroup + pinRingHtml + '</g>';
  }

  if (kind === 'nova') {
    const arm = Math.max(rr + 4.5, Math.min(rr * 1.55, rr + 8));
    const subArm = Math.max(rr + 2.2, Math.min(rr * 1.24, rr + 4.5));
    const dArm = (subArm * 0.707).toFixed(1);
    const armS = arm.toFixed(1);
    const waist = Math.max(1.0, Math.min(2.1, rr * 0.16)).toFixed(1);
    const haloR = Math.min(rr + 9, Math.max(rr + 4.5, rr * 1.58)).toFixed(1);
    // 脉冲初始半径：r<=15 贴真半径起搏，r>15 封顶 (r+9)/1.6 保证 scale(1.6) 外扩恒 <= r+9px 且露于核外
    const pulseR = Math.min(rr, (rr + 9) / 1.6).toFixed(1);
    const fxLayer = wrapFxClip(
      '<g transform="translate(' + cx + ' ' + cy + ')">'
      + '<circle class="pvq-nova-halo" cx="0" cy="0" r="' + haloR + '" fill="url(#' + sid + '-nova-halo)"/>'
      + '<g class="pvq-anim pvq-anim-pulse pvq-nova-pulse">'
      + '<circle cx="0" cy="0" r="' + pulseR + '" fill="none" style="stroke:var(--warn)" stroke-width="1.25"/>'
      + '</g>'
      + '<g class="pvq-anim pvq-nova-rays">'
      + '<path d="M 0 -' + armS + ' L ' + waist + ' -' + waist + ' L ' + armS + ' 0 L ' + waist + ' ' + waist
      + ' L 0 ' + armS + ' L -' + waist + ' ' + waist + ' L -' + armS + ' 0 L -' + waist + ' -' + waist + ' Z" style="fill:var(--warn)" opacity="0.86"/>'
      + '<path d="M -' + dArm + ' -' + dArm + ' L ' + dArm + ' ' + dArm + ' M ' + dArm + ' -' + dArm + ' L -' + dArm + ' ' + dArm + '" style="stroke:var(--fg)" stroke-width="0.9" stroke-linecap="round" opacity="0.62"/>'
      + '</g>'
      + '</g>',
      plotClipId
    );
    const coreGroup = '<g transform="translate(' + cx + ' ' + cy + ')">'
      + '<circle class="pvq-core-ring pvq-nova-core" cx="0" cy="0" r="' + rrS + '" style="fill:' + fill + ';stroke:var(--warn)" fill-opacity="0.88" stroke-width="1.6"' + dashAttr + '/>'
      + '<circle class="pvq-nova-glint" cx="0" cy="0" r="' + Math.max(1.4, rr * 0.26).toFixed(1) + '" style="fill:var(--fg)" opacity="0.90"/>'
      + '</g>';

    return '<g class="' + baseCls + 'pvq-cel pvq-cel-nova pvq-nova-r' + rank + '"' + extraAttrs
      + ' data-celestial="nova" data-celestial-name="' + cleanName + '" tabindex="0" role="button"'
      + ' aria-label="' + aria + '"' + titleMarkup + '>'
      + fxLayer + coreGroup + pinRingHtml + '</g>';
  }

  if (kind === 'giant') {
    const shellR = (rr + 3.2).toFixed(1);
    const fxLayer = wrapFxClip(
      '<g transform="translate(' + cx + ' ' + cy + ')">'
      + '<g class="pvq-anim pvq-anim-pulse pvq-giant-shell">'
      + '<circle cx="0" cy="0" r="' + shellR + '" fill="none" style="stroke:var(--warn)" stroke-width="1.35" stroke-dasharray="3.5 3"/>'
      + '</g>'
      + '</g>',
      plotClipId
    );
    const innerRing = rr >= 9
      ? ('<circle class="pvq-giant-inner" cx="0" cy="0" r="' + (rr * 0.54).toFixed(1) + '" fill="none" style="stroke:var(--warn)" stroke-width="1.1" stroke-dasharray="2.5 2.5" opacity="0.74"/>')
      : '';
    // 低透明红壳（透出网格底显空心发虚感，零 --bg 黑核杜绝误看成迷你黑洞）
    const coreGroup = '<g transform="translate(' + cx + ' ' + cy + ')">'
      + '<circle class="pvq-core-ring pvq-giant-core" cx="0" cy="0" r="' + rrS + '" style="fill:' + fill + ';stroke:' + fill + '" fill-opacity="0.16" stroke-width="1.8"' + dashAttr + '/>'
      + innerRing + '</g>';

    return '<g class="' + baseCls + 'pvq-cel pvq-cel-giant pvq-giant-r' + rank + '"' + extraAttrs
      + ' data-celestial="giant" data-celestial-name="' + cleanName + '" tabindex="0" role="button"'
      + ' aria-label="' + aria + '"' + titleMarkup + '>'
      + fxLayer + coreGroup + pinRingHtml + '</g>';
  }

  if (kind === 'remnant') {
    const exitTxt = (hostOpts.exitMark || (item && item.isExit))
      ? '<text class="vq-x pvq-exit-x" x="0" y="3.5" text-anchor="middle">✕</text>'
      : '';
    return '<g class="' + baseCls + 'pvq-cel pvq-cel-remnant"' + extraAttrs
      + ' data-celestial="remnant" data-celestial-name="' + cleanName + '" opacity="0.45" tabindex="0" role="button"'
      + ' aria-label="' + aria + '"' + titleMarkup + '>'
      + '<g transform="translate(' + cx + ' ' + cy + ')">'
      + '<circle class="pvq-rem-ring" cx="0" cy="0" r="' + (rr + 2.0).toFixed(1) + '" fill="none" style="stroke:var(--dim)" stroke-width="1" stroke-dasharray="2 3" opacity="0.55"/>'
      + '<circle class="pvq-core-ring pvq-rem-core" cx="0" cy="0" r="' + rrS + '" style="fill:' + fill + ';stroke:' + fill + '" fill-opacity="0.55" stroke-width="1.4"' + dashAttr + '/>'
      + exitTxt + '</g>' + pinRingHtml + '</g>';
  }

  // normal（常规星体：零动画冷静底板）
  const hiDot = rr >= 7
    ? ('<circle class="pvq-norm-hi" cx="' + (-rr * 0.30).toFixed(1) + '" cy="' + (-rr * 0.30).toFixed(1) + '" r="' + Math.max(1.4, rr * 0.20).toFixed(1) + '" style="fill:var(--fg)" fill-opacity="0.24"/>')
    : '';
  return '<g class="' + baseCls + 'pvq-cel pvq-cel-normal"' + extraAttrs
    + ' data-celestial="normal" data-celestial-name="' + cleanName + '" tabindex="0" role="button"'
    + ' aria-label="' + aria + '"' + titleMarkup + '>'
    + '<g transform="translate(' + cx + ' ' + cy + ')">'
    + '<circle class="pvq-core-ring pvq-norm-core" cx="0" cy="0" r="' + rrS + '" style="fill:' + fill + ';stroke:' + fill + '" fill-opacity="0.78" stroke-width="1.5"' + dashAttr + '/>'
    + hiDot + '</g>' + pinRingHtml + '</g>';
}

/**
 * 格式化天体命中理由（供 sector tipHtml 与 intraday showTip 共用，事事有回应）。
 *
 * @param {object|null} info CelestialInfo
 * @param {object} [item] QuadItem
 * @param {object} [ctx] QuadContext
 * @returns {{ kind: string, label: string, detail: string, text: string, html: string } | null}
 */
export function formatCelestialTip(info, item = {}, ctx = {}) {
  if (!info || !info.kind || info.kind === 'normal') return null;
  const mode = (ctx && ctx.mode) || info.mode || 'sector';
  const dw = fin(item && item.dw);
  const amv = fin(item && item.amvPct);
  const px = fin(item && item.pricePct);
  const exY = fin(item && item.excessY);
  const div = fin(item && item.diverge);
  const fl = fin(item && item.flow);
  const w = fin(item && item.weight);
  const rd = fin(item && item.rankDelta);
  const sDy = fin(item && item.surgeDy);

  let label = '';
  let detail = '';
  let cls = 'pvq-tip-rem';

  if (info.kind === 'blackhole') {
    label = '吸金黑洞';
    cls = 'pvq-tip-bh';
    if (mode === 'intraday') {
      detail = '实时Δ权重 ' + signed(dw) + 'pp · 超额 ' + signed(exY) + 'pp';
    } else {
      detail = '权重 ' + signed(dw) + 'pp' + (fl !== null && fl > 0 ? (' · 主力 +' + fl.toFixed(1) + '亿') : (' · 活跃 ' + signed(amv) + '%'));
    }
  } else if (info.kind === 'meteor') {
    label = '坠落陨石';
    cls = 'pvq-tip-met';
    if (mode === 'intraday') {
      detail = '实时Δ权重 ' + signed(dw) + 'pp · 超额 ' + signed(exY) + 'pp';
    } else {
      detail = '权重 ' + signed(dw) + 'pp' + (fl !== null && fl < 0 ? (' · 主力 ' + fl.toFixed(1) + '亿') : (' · 活跃 ' + signed(amv) + '%'));
    }
  } else if (info.kind === 'nova') {
    label = '突围新星';
    cls = 'pvq-tip-nova';
    if (mode === 'intraday') {
      detail = sDy !== null
        ? ('盘中脉冲 ' + signed(sDy) + 'pp · 超额 ' + signed(exY) + 'pp')
        : ('小盘超额前5% ' + signed(exY) + 'pp');
    } else {
      const tagMap = {
        new: '新进前10%',
        flipped: '翻榜突围',
        reentry: '重入前10%',
        rank_jump: '名次跃升 +' + (rd !== null ? Math.round(rd) : 0),
        elastic: '小盘高弹性 +' + (dw !== null ? Math.round((dw / Math.max(w ?? 0, 0.05)) * 100) : 0) + '%',
      };
      detail = (tagMap[info.reason] || '中小盘突围') + ' · 活跃 ' + signed(amv) + '%';
    }
  } else if (info.kind === 'giant') {
    label = '虚火红巨星';
    cls = 'pvq-tip-giant';
    if (mode === 'intraday') {
      detail = '涨幅 ' + signed(px) + '% 但超额 ' + signed(exY) + 'pp（缩量虚拉）';
    } else {
      detail = 'AMV ' + signed(amv) + '% / 真实 ' + signed(px) + '%（背离 ' + signed(div) + 'pp）';
    }
  } else if (info.kind === 'remnant') {
    label = '熄灭矮星';
    cls = 'pvq-tip-rem';
    detail = (item && item.isExit) ? '退出榜单' : '活跃数据缺失';
  } else {
    return null;
  }

  const text = label + '：' + detail;
  const html = '<div class="pvq-tip-row"><span class="pvq-tip-badge ' + cls + '">' + esc(label)
    + '</span><span class="pvq-tip-detail">' + esc(detail) + '</span></div>';
  return { kind: info.kind, label, detail, text, html };
}

/**
 * 渲染精简天体图例条（仅在星河天体主题启用时返回 HTML，经典主题返回空串）。
 */
export function renderCelestialLegendHtml(doc) {
  if (!isCelestialThemeActive(doc)) return '';
  return '<span class="pvq-legend" aria-label="星河天体图例">'
    + '<span class="pvq-lg-i pvq-lg-bh" title="主战场资金净流入极核"><i class="pvq-lg-ic"></i>黑洞·吸金</span>'
    + '<span class="pvq-lg-i pvq-lg-met" title="主战场资金急撤重度失血"><i class="pvq-lg-ic"></i>陨石·失血</span>'
    + '<span class="pvq-lg-i pvq-lg-nova" title="中小体量高弹性突围点火"><i class="pvq-lg-ic"></i>新星·突围</span>'
    + '<span class="pvq-lg-i pvq-lg-giant" title="量价背离或缩量空心虚涨警示"><i class="pvq-lg-ic"></i>红巨星·虚火</span>'
    + '</span>';
}
