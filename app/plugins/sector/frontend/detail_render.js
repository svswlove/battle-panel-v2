// 板块详情卡 · 常量、打分只读映射、走势 SVG 与成分股表格渲染
import { esc, heatGrid } from './board.js';
import { roleBadgeHtml } from './mainline_view.js';

const SIG_META = {
  B1_W: { t: 'B1', c: 'b1', d: 'B1·低位整理（ENV_OK + J<16，尚未出现阳线转强确认）' },
  B1_Y: { t: 'B1', c: 'y', d: 'B1·阳线转强（J<16 + RSI6 上行 + 收阳）' },
  TOP_RES: { t: 'B1', c: 'r', d: 'B1·砖首转强（砖型图首根走强 + J 低位）' },
  B2: { t: 'B2', c: 'b2', d: 'B2 放量突破' }, B3: { t: 'B3', c: 'b3', d: 'B3' },
  A_GOLD: { t: '针', c: 'y', d: '黄金针（仅日线）' }, B_WHITE: { t: '针', c: 'w', d: '白金针' },
  MOM: { t: '动', c: 'mo', d: '动能选股' }, WEEK_B1: { t: '周', c: 'wk', d: '周线B1（每周五更新）' },
  '周': { t: '周', c: 'wk', d: '周线B1（每周五更新）' }, ZHU_P: { t: '砖', c: 'zhu-p', d: '砖形图·终极起爆（个股）' },
  LP_EMO: { t: '龙', c: 'lp', d: '龙头回调·情绪龙头缩量回踩（S/A主线 + 龙头角色 + 大盘多头）' },
  LP_TREND: { t: '强', c: 'lp', d: '龙头回调·趋势强龙缩量回踩（非走坏C + 大盘多头）' },
  DB_TECH: { t: '底', c: 'db', d: '深跌二次探底（120日回撤≥20% + 日线MACD金叉底背离 + 周线结构未破）' },
};

export const LV_TAG = { L1: '一级', L2: '二级', L3: '三级', CONCEPT: '概念', INDEX: '指数' };
export const SCALE_A = 10;
const fmtAmt = (v) => (v == null ? '—' : (v / SCALE_A).toFixed(1));
const fmtPp = (v) => (v == null ? '—' : (v / 1e6 * 100 >= 0 ? '+' : '') + (v / 1e6 * 100).toFixed(2));
export const fmtPctNum = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%');
export const clsNum = (v) => (v == null ? 'flat' : (v > 0 ? 'pos' : (v < 0 ? 'neg' : 'flat')));

export const CARD_COLS = [
  { k: 'name', t: '股票', sortable: true, dir: 1, tip: '点此排序：有买入信号的个股排前面（再按活跃市值名次）' },
  { k: 'dscore', t: '打分', sortable: true, dir: 1, tip: 'v6 板块内掐头去尾核心分（一头压连板妖股/冲刺鱼尾/P02出货冷却<=44.9，一头压后排杂毛/死鱼<=49.9，把流畅中军排最前）；降级时回落通用底座分；日频收盘口径' },
  { k: 'amt_avg', t: '活跃市值(均)', sortable: true, dir: 1, tip: '区间内每日「活跃流通股本 × 收盘」的均值，避免单日噪声误判规模', fmt: (v) => (v == null ? '—' : fmtAmt(v) + '亿') },
  { k: 'd_contrib', t: '权重变化', sortable: true, dir: 1, fmt: fmtPp, cls: clsNum },
  { k: 'amv_pct', t: '活跃涨跌', sortable: true, dir: 1, fmt: fmtPctNum, cls: clsNum },
  { k: 'real_pct', t: '真实涨跌', sortable: true, dir: 1, fmt: fmtPctNum, cls: clsNum },
  { k: 'main_flow', t: '主力净流入', sortable: true, dir: 1, cls: clsNum, fmt: (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${(v / 10000).toFixed(2)}亿`) },
];

const SCORE = { state: 'idle', map: {}, secMap: {}, secOk: false, asof: null, stale: false, reason: '', promise: null };
const PC_STATE = { state: 'idle', badges: {}, protos: {}, res: {}, asof: null, promise: null };
const CONCEPT_REF = { state: 'idle', raw: null, map: {}, byToken: {}, catalogNames: {}, hasCatalog: false, lastCat: null, promise: null };
const code6Of = (code) => String(code ?? '').split('.')[0];

export function ensureScore(api) {
  if (SCORE.promise) return SCORE.promise;
  return (SCORE.promise = Promise.all([api.get('/api/p/score/map').catch((err) => ({ __err: err })), api.get('/api/p/score/sector_map').catch(() => null)]).then(([j, sm]) => {
    SCORE.secOk = !!(sm?.available && sm.map); SCORE.secMap = SCORE.secOk ? sm.map : {};
    if (!j || j.__err || !j.available || !j.map) {
      const err = j?.__err;
      return Object.assign(SCORE, { state: 'none', map: {}, reason: err ? (err.status === 404 ? '未装载 score 插件（/api/p/score/map 404）' : `打分读取失败：${err.message || err}`) : (j?.reason || '打分数据不可用') });
    }
    return Object.assign(SCORE, { state: 'ok', map: j.map, asof: j.asof || null, stale: !!j.stale });
  }));
}

export function attachScore(rows) {
  for (const r of (rows || [])) {
    const c6 = code6Of(r.stock_code), hit = SCORE.map[c6], sm = SCORE.secOk ? SCORE.secMap[c6] : null;
    r._ds_base = hit?.[0] ?? sm?.[4] ?? null; r._ds = sm?.[0] ?? r._ds_base; r._dg = hit?.[1] || sm?.[5] || null;
    r._dpinch = sm?.[2] || ''; r._dtags = Array.isArray(sm?.[3]) ? sm[3] : [];
  }
}

const scoreCaliberTip = () => (SCORE.state !== 'ok' ? `无打分数据${SCORE.reason ? '：' + SCORE.reason : ''}` : `打分 ${SCORE.asof || '—'} 收盘口径（日频，盘中不更新）${SCORE.stale ? '，产物偏旧建议重跑' : ''}`);
export const scoreNoteHtml = () => SCORE.state === 'ok'
  ? `<span class="card-sub-score${SCORE.stale ? ' is-stale' : ''}" title="${esc(scoreCaliberTip())}">打分 ${esc(SCORE.asof || '—')} 收盘口径${SCORE.stale ? '（偏旧）' : ''}</span>`
  : (SCORE.state === 'none' ? `<span class="card-sub-score is-off" title="${esc(scoreCaliberTip())}">无打分数据</span>` : '');

export function ensurePerfectChart(api) {
  if (PC_STATE.promise) return PC_STATE.promise;
  if (!api || typeof api.get !== 'function') return Promise.resolve(PC_STATE);
  return (PC_STATE.promise = api.get('/api/p/perfect_chart/badges').then((j) => Object.assign(PC_STATE,
    (j?.available && j.badges) ? { state: 'ok', badges: j.badges, protos: j.protos || {}, res: j.res || {}, asof: j.asof || null } : { state: 'none', badges: {}, protos: {}, res: {} },
  )).catch(() => Object.assign(PC_STATE, { state: 'none', badges: {} })));
}
export const getPerfectChartState = () => PC_STATE;

export function attachPerfectChart(rows) {
  const { badges: bMap = {}, protos: pMap = {}, res: rMap = {} } = PC_STATE;
  for (const r of (rows || [])) { const c6 = code6Of(r.stock_code); r._pc = bMap[c6] || null; r._pc_protos = pMap[c6] || null; r._pc_res = rMap[c6] || null; }
}

export function pcStampHtml(r) {
  const b = r?._pc;
  if (!Array.isArray(b) || !isFinite(Number(b[1])) || Number(b[1]) < 75) return '';
  const sc = Number(b[1]), st = String(b[0] || ''), proto = String(b[3] || ''), isS = sc >= 85, resArr = Array.isArray(r._pc_res) ? r._pc_res : [];
  return `<span class="pc-stamp ${isS ? 'is-s' : 'is-a'}" title="${esc(`纯量价完美图 · ${st}${proto ? `（${proto}）` : ''} · 形态匹配度 ${sc.toFixed(1)}%${resArr.length ? ` · ${resArr.join('/')}` : ''}`)}">${esc((isS ? '✦ ' : '◇ ') + ({ BRICK: '砖', NEEDLE: '针' }[st] || st))}</span>`;
}

export function buildRoleAndPcFilterBar(rows0, state) {
  let nLead = 0, nCore = 0, nPc = 0;
  for (const r of (rows0 || [])) { if (r.role?.key === 'leader') nLead++; else if (r.role?.key === 'core') nCore++; if (Array.isArray(r._pc) && Number(r._pc[1]) >= 75) nPc++; }
  if (nLead + nCore <= 0 && nPc <= 0) return '';
  const rfCur = state.roleFilter || 'all', parts = [];
  if (nLead + nCore > 0) [['all', `全部 (${rows0.length})`], ['lc', `龙头/中军 (${nLead + nCore})`], ['leader', `仅龙头 (${nLead})`], ['core', `仅中军 (${nCore})`]].forEach(([k, t]) => parts.push(`<button type="button" class="sec-rf-btn${rfCur === k ? ' on' : ''}" data-rf="${k}">${t}</button>`));
  if (nPc > 0) parts.push(`<button type="button" class="sec-rf-btn sec-pc-btn${state.pcOnly ? ' on' : ''}" data-pc-only="1" title="仅看纯量价完美图命中成分股（形态匹配度≥75%）">✦ 仅看完美图 (${nPc})</button>`);
  return `<div class="sec-role-filter" role="group" aria-label="龙头中军与完美图筛选">${parts.join('')}</div>`;
}

const normSecCode = (code) => {
  const s = String(code || '').trim().toUpperCase();
  if (!s) return '';
  return /^(?:88\d|999)\d{3}$/.test(s) ? s + '.TI' : s;
};
const splitTopicTitle = (raw) => {
  const s = String(raw || '').trim(), idx = s.search(/[（(]/);
  return idx > 0 ? (s.slice(0, idx).trim() || s) : s;
};
const normTopicKey = (raw) => {
  const s = String(raw || '').trim().toLowerCase().replace(/[\s\u3000]+/g, '')
    .replace(/\uff08/g, '(').replace(/\uff09/g, ')').replace(/[\u2160-\u216b]+$/g, '');
  return s.length > 2 && (s.endsWith('概念') || s.endsWith('板块')) ? s.slice(0, -2) : s;
};
const normLooseKey = (raw) => String(raw || '').trim().toLowerCase().replace(/[\s\u3000·・/、]+/g, '');
const topicPartsOf = (name, slug) => {
  const base = splitTopicTitle(name || '');
  return [...new Set([slug, name, base, ...String(base || '').split(/[/、·・]/)].map(normTopicKey).filter((t) => t.length >= 2))];
};

function rebuildConceptIndex() {
  const d = CONCEPT_REF.raw, out = {}, byTok = {}, allMetas = [];
  if (!d || d.ok === false) { CONCEPT_REF.map = out; CONCEPT_REF.byToken = byTok; return; }
  const chainByLoose = Object.create(null);
  for (const ch of (d.chain || [])) {
    if (!ch?.name) continue;
    const rec = { name: ch.name, tip: `上游：${ch.up || '—'} → 中游：${ch.mid || '—'} → 下游：${ch.down || '—'}` };
    const k1 = normLooseKey(ch.name), k2 = normLooseKey(splitTopicTitle(ch.name));
    if (k1) chainByLoose[k1] = rec;
    if (k2 && !chainByLoose[k2]) chainByLoose[k2] = rec;
  }
  const addCode = (code, meta) => {
    const c = normSecCode(code);
    if (!c || !meta?.slug) return;
    const arr = out[c] || (out[c] = []);
    if (!arr.some((x) => x.slug === meta.slug)) arr.push(meta);
  };
  const regMeta = (meta) => {
    allMetas.push(meta);
    for (const tk of (meta.tokens || [])) {
      const arr = byTok[tk] || (byTok[tk] = []);
      if (!arr.some((x) => x.slug === meta.slug)) arr.push(meta);
    }
  };
  const coveredLoose = new Set();
  for (const a of (d.active || [])) {
    if (!a?.name && !a?.slug) continue;
    const k1 = normLooseKey(a.name), k2 = normLooseKey(splitTopicTitle(a.name)), ch = chainByLoose[k1] || chainByLoose[k2] || null;
    if (k1) coveredLoose.add(k1); if (k2) coveredLoose.add(k2);
    const meta = { name: a.name || a.slug, slug: a.slug || a.name, stage: a.stage_short || a.stage || '', kind: 'active', hasChain: !!ch, chainTip: ch ? ch.tip : '', tokens: topicPartsOf(a.name, a.slug) };
    regMeta(meta);
    for (const s of (a.sectors_list || [])) addCode(s?.code, meta);
    if (a.mainline?.code) addCode(a.mainline.code, meta);
  }
  for (const x of (d.archived || [])) {
    if (!x?.name && !x?.slug) continue;
    const k1 = normLooseKey(x.name), k2 = normLooseKey(splitTopicTitle(x.name)), ch = chainByLoose[k1] || chainByLoose[k2] || null;
    if (k1) coveredLoose.add(k1); if (k2) coveredLoose.add(k2);
    const meta = { name: x.name || x.slug, slug: x.slug || x.name, stage: '已归档', kind: 'archived', hasChain: !!ch, chainTip: ch ? ch.tip : '', tokens: topicPartsOf(x.name, x.slug) };
    regMeta(meta);
    for (const s of (x.sectors_list || [])) addCode(s?.code, meta);
    if (x.mainline?.code) addCode(x.mainline.code, meta);
  }
  for (const ch of (d.chain || [])) {
    const k1 = normLooseKey(ch?.name);
    if (!k1 || coveredLoose.has(k1)) continue;
    coveredLoose.add(k1);
    regMeta({ name: ch.name, slug: 'chain:' + ch.name, stage: '产业链', kind: 'chain', hasChain: true, chainTip: `上游：${ch.up || '—'} → 中游：${ch.mid || '—'} → 下游：${ch.down || '—'}`, tokens: topicPartsOf(ch.name, '') });
  }
  for (const w of (d.watch || [])) {
    const wTitle = splitTopicTitle(w?.name);
    if (!wTitle) continue;
    const ch = chainByLoose[normLooseKey(w.name)] || chainByLoose[normLooseKey(wTitle)] || null;
    const stage = w.kind === 'bull' ? '观察·偏多' : (w.kind === 'bear' ? '观察·偏空' : '观察池');
    const meta = { name: wTitle, slug: 'watch:' + wTitle, stage, kind: 'watch', hasChain: !!ch, chainTip: ch ? ch.tip : (w.question || ''), tokens: topicPartsOf(wTitle, '') };
    regMeta(meta);
    for (const c of (w.codes || [])) addCode(c, meta);
    for (const s of (w.sectors_list || [])) addCode(s?.code, meta);
    for (const m of String(w.sectors || '').matchAll(/\b((?:88\d|999)\d{3})(?:\.TI)?\b/gi)) addCode(m[1] + '.TI', meta);
  }
  for (const [rawCode, cname] of Object.entries(d.sector_map?.codes || {})) {
    const lk = normLooseKey(splitTopicTitle(cname));
    const hit = lk && allMetas.find((m) => normLooseKey(m.name) === lk || normLooseKey(splitTopicTitle(m.name)) === lk);
    if (hit) addCode(rawCode, hit);
  }
  for (const [cCode, bName] of Object.entries(CONCEPT_REF.catalogNames)) {
    for (const tk of topicPartsOf(bName, '')) for (const meta of (byTok[tk] || [])) addCode(cCode, meta);
    const arr = out[cCode], bTk = normTopicKey(bName);
    if (arr && arr.length > 1 && bTk) arr.sort((p, q) => Number(q.tokens.includes(bTk)) - Number(p.tokens.includes(bTk)));
  }
  CONCEPT_REF.map = out; CONCEPT_REF.byToken = byTok;
}

export function syncConceptCatalog(catalog) {
  if (!catalog || CONCEPT_REF.lastCat === catalog) return CONCEPT_REF;
  CONCEPT_REF.lastCat = catalog;
  for (const m of [...(catalog.l2 || []), ...(catalog.l3 || []), ...(catalog.concept || [])]) {
    const c = normSecCode(m?.code);
    if (c && m?.name) CONCEPT_REF.catalogNames[c] = String(m.name);
  }
  CONCEPT_REF.hasCatalog = Object.keys(CONCEPT_REF.catalogNames).length > 0;
  if (CONCEPT_REF.raw) rebuildConceptIndex();
  return CONCEPT_REF;
}

export function ensureConceptMap(api) {
  if (CONCEPT_REF.promise) return CONCEPT_REF.promise;
  if (!api || typeof api.get !== 'function') return Promise.resolve(CONCEPT_REF);
  const pConcept = api.get('/api/concept.json').catch(() => null);
  const pCat = CONCEPT_REF.hasCatalog ? Promise.resolve(null) : api.get('/catalog').catch(() => null);
  return (CONCEPT_REF.promise = Promise.all([pConcept, pCat]).then(([d, cat]) => {
    if (cat && !CONCEPT_REF.hasCatalog) syncConceptCatalog(cat);
    if (d && d.ok !== false) { CONCEPT_REF.raw = d; CONCEPT_REF.state = 'ok'; rebuildConceptIndex(); }
    else { CONCEPT_REF.state = 'none'; CONCEPT_REF.promise = null; }
    return CONCEPT_REF;
  }).catch(() => { CONCEPT_REF.promise = null; return CONCEPT_REF; }));
}

export function resetConceptMapForTest() {
  return Object.assign(CONCEPT_REF, { state: 'idle', raw: null, map: {}, byToken: {}, catalogNames: {}, hasCatalog: false, lastCat: null, promise: null });
}

export function conceptMatchesFor(code, name) {
  const c = normSecCode(code), nm = String(name || (c && CONCEPT_REF.catalogNames[c]) || '').trim();
  const out = (c && CONCEPT_REF.map[c]) ? CONCEPT_REF.map[c].slice() : [];
  if (nm) {
    for (const tk of topicPartsOf(nm, '')) {
      for (const meta of (CONCEPT_REF.byToken[tk] || [])) if (!out.some((x) => x.slug === meta.slug)) out.push(meta);
    }
    const bTk = normTopicKey(nm);
    if (out.length > 1 && bTk) out.sort((p, q) => Number(q.tokens.includes(bTk)) - Number(p.tokens.includes(bTk)));
  }
  return out;
}

export const conceptBadgesHtml = (code, name) => conceptMatchesFor(code, name).slice(0, 2).map((c) => {
  const chainTag = c.hasChain ? ' · 产业链' : '';
  const tip = `直达题材图谱 · 产业链追踪：${c.name}${c.stage ? `（${c.stage}）` : ''}${c.chainTip ? ` ｜ ${c.chainTip}` : ''}（一键查看上游/中游/下游映射与多股并列看盘）`;
  return `<button type="button" class="sec-cp-pill" data-sec-concept="${esc(c.slug)}" title="${esc(tip)}">题材图谱：${esc(c.name)}${c.stage ? ` · ${esc(c.stage)}` : ''}${chainTag} ›</button>`;
}).join('');

export function liveBadgeHtml(live, phase, date, asof, prefix) {
  if (!live) return '';
  const isClose = phase === 'post_close_transition';
  const tip = `当日${isClose ? '收盘定格实时涨跌' : '盘中实时涨跌'}${date ? `（${date}${asof ? ' ' + String(asof).slice(11, 16) : ''}）` : ''}；AMV 口径不受影响`;
  return `<span class="sec-live-badge${isClose ? ' is-close' : ''}" title="${esc(tip)}">${esc((prefix || '') + (isClose ? '收盘实时' : '实时'))}</span>`;
}

function mkChartEnv(n, allVals, W0) {
  const W = Math.max(120, Math.round(W0 || 320)), H = 96, padL = 6, padR = 6, padT = 12, padB = 14;
  const lo = Math.min(...allVals), hi = Math.max(...allVals), span = (hi - lo) || 1;
  const x = (i) => padL + (W - padL - padR) * (n <= 1 ? 0 : i / (n - 1));
  const y = (v) => H - padB - (H - padT - padB) * ((v - lo) / span);
  const pathOf = (arr) => {
    let p = '', on = false;
    for (let i = 0; i < arr.length; i++) {
      const v = arr[i];
      if (v == null || !isFinite(v)) { on = false; continue; }
      p += `${on ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)} `; on = true;
    }
    return p;
  };
  const bandPolys = (aArr, bArr, pred, render) => {
    const valid = (k) => aArr[k] != null && bArr[k] != null && isFinite(aArr[k]) && isFinite(bArr[k]);
    const crossP = (k0, k1) => {
      const d0 = aArr[k0] - bArr[k0], t = d0 / ((d0 - (aArr[k1] - bArr[k1])) || 1e-9);
      return [x(k0) + (x(k1) - x(k0)) * t, y(aArr[k0] + (aArr[k1] - aArr[k0]) * t)];
    };
    let out = '';
    for (let i = 0; i < n;) {
      if (!valid(i) || !pred(i)) { i++; continue; }
      const tag = pred(i); let j = i;
      while (j + 1 < n && valid(j + 1) && pred(j + 1) === tag) j++;
      const A = [], B = [];
      if (i > 0 && valid(i - 1)) { const p = crossP(i - 1, i); A.push(p); B.push(p); }
      for (let k = i; k <= j; k++) { A.push([x(k), y(aArr[k])]); B.push([x(k), y(bArr[k])]); }
      if (j + 1 < n && valid(j + 1)) { const p = crossP(j, j + 1); A.push(p); B.push(p); }
      if (A.length >= 2) out += render(`M${A.map((q) => `${q[0].toFixed(1)} ${q[1].toFixed(1)}`).join('L')}L${B.slice().reverse().map((q) => `${q[0].toFixed(1)} ${q[1].toFixed(1)}`).join('L')}Z`, tag);
      i = j + 1;
    }
    return out;
  };
  return { W, H, padL, padR, padT, lo, hi, x, y, pathOf, bandPolys };
}

export function sparkInner(vals, mas, W0) {
  const clean = vals.filter((v) => v != null);
  if (!clean.length) return null;
  const n = vals.length, { W, H, padL, padR, padT, lo, hi, x, y, pathOf, bandPolys } = mkChartEnv(n, [...clean, ...mas.filter((v) => v != null)], W0);
  const pBand = bandPolys(vals, mas, (k) => (vals[k] >= mas[k] ? 'up' : 'dn'),
    (d, tag) => `<path class="spark-band" d="${d}" fill="${tag === 'up' ? 'var(--up-solid)' : 'var(--down-solid)'}"/>`);
  const pLine = pathOf(vals), pMa = pathOf(mas), lastV = vals[n - 1], lastM = mas[n - 1];
  const bias = (lastV == null || lastM == null || !lastM) ? null : (lastV / lastM - 1) * 100;
  const biasTxt = bias == null ? '' : `${bias >= 0 ? '高于 MA10 +' : '低于 MA10 '}${bias.toFixed(1)}%`;
  return pBand + `<path d="${pLine}" fill="none" stroke="var(--fg-strong)" stroke-width="1.4" stroke-linejoin="round"/>`
    + (pMa ? `<path d="${pMa}" fill="none" stroke="var(--warn-solid)" stroke-width="1.1" stroke-dasharray="3 2"/>` : '')
    + (lastV == null ? '' : `<circle cx="${x(n - 1).toFixed(1)}" cy="${y(lastV).toFixed(1)}" r="2.6" fill="${(lastM != null && lastV < lastM) ? 'var(--down-solid)' : 'var(--up-solid)'}"/>`)
    + `<text x="${padL}" y="${padT - 3}" font-size="10" fill="var(--dim)" font-family="var(--font-mono)">${hi.toFixed(0)} 亿</text>`
    + `<text x="${padL}" y="${H - 3}" font-size="10" fill="var(--dim)" font-family="var(--font-mono)">${lo.toFixed(0)} 亿</text>`
    + (biasTxt ? `<text x="${W - padR}" y="${padT - 3}" text-anchor="end" font-size="10" font-family="var(--font-mono)" fill="${bias >= 0 ? 'var(--up-solid)' : 'var(--down-solid)'}">${biasTxt}</text>` : '');
}

export function pxZoneInner(close, yellow, white, W0) {
  const all = [].concat(close, yellow, white).filter((v) => v != null && isFinite(v));
  if (all.length < 6) return null;
  const n = close.length, { H, padL, padT, lo, hi, pathOf, bandPolys } = mkChartEnv(n, all, W0);
  const at = (arr, i) => (arr && arr[i] != null && isFinite(arr[i])) ? arr[i] : null;
  const up = [], dn = [];
  for (let i = 0; i < n; i++) { const a = at(yellow, i), b = at(white, i); up.push(a == null || b == null ? null : Math.max(a, b)); dn.push(a == null || b == null ? null : Math.min(a, b)); }
  const zPath = (d) => `<path d="${d}"/>`, line = (arr, color, w) => { const p = pathOf(arr); return p ? `<path d="${p}" fill="none" stroke="${color}" stroke-width="${w}"/>` : ''; };
  const lab = (t, ty) => `<text x="${padL}" y="${ty}" font-size="10" fill="var(--dim)" font-family="var(--font-mono)">${t}</text>`;
  return `<g class="pz-r">${bandPolys(close, up, (k) => (close[k] > up[k] ? 1 : 0), zPath)}</g>`
    + `<g class="pz-g">${bandPolys(close, dn, (k) => (close[k] < dn[k] ? 1 : 0), zPath)}</g>`
    + line(close, 'var(--fg)', 1.5) + line(yellow, 'var(--warn-solid)', 1.1) + line(white, 'var(--dim)', 1.1) + lab(hi.toFixed(2), padT - 3) + lab(lo.toFixed(2), H - 3);
}

export function secRankTip(cell) {
  const tra = (cell.getAttribute('data-trail') || '').split(',').filter(Boolean);
  if (!tra.length) return '暂无轨迹';
  const total = Number(cell.getAttribute('data-total') || 0) || 1, period = Number(cell.getAttribute('data-period') || 1);
  const cells = tra.slice().reverse().map((t) => { const [ds, rk] = t.split('#'); return { ds, txt: rk, p: Number(rk) / Math.max(total, 1) }; });
  return heatGrid(`近 ${tra.length} 交易日 · 板块内名次（${period}日权重变化）`, cells, `格子=当日板块内排名（左→右由上到下）· 红=靠前 · 共 ${total} 只`);
}

function boardTag(code) {
  const c = String(code ?? '');
  if (/^(688|689)/.test(c)) return `<span class="bd" title="科创板 ${c}（非主板）">科</span>`;
  if (/^(300|301)/.test(c)) return `<span class="bd" title="创业板 ${c}（非主板）">创</span>`;
  return /^(43|83|87|88|92)/.test(c) ? `<span class="bd" title="北交所 ${c}（非主板）">北</span>` : '';
}

const sigBadges = (sigs) => (!sigs?.length ? '' : sigs.map((s) => (SIG_META[s] ? `<span class="sg sg-${SIG_META[s].c}" title="${esc(SIG_META[s].d)}">${SIG_META[s].t}</span>` : '')).join(''));
const PINCH_BADGE = { core: ['核心', 'p-core'], head: ['防A杀', 'p-head'], tail: ['杂毛', 'p-tail'], red: ['排雷', 'p-red'] };

function cardSortRows(rows, sortKey, dir) {
  const col = CARD_COLS.find((c) => c.k === sortKey) || CARD_COLS.find((c) => c.k === 'd_contrib') || CARD_COLS[0];
  return rows.slice().sort((a, b) => {
    if (col.k === 'name') {
      const sa = a.sigs?.length ? 1 : 0, sb = b.sigs?.length ? 1 : 0;
      return sa !== sb ? dir * (sb - sa) : (a.rank || 0) - (b.rank || 0);
    }
    const va = col.k === 'dscore' ? (a._ds ?? null) : a[col.k], vb = col.k === 'dscore' ? (b._ds ?? null) : b[col.k];
    return va == null && vb == null ? 0 : (va == null ? 1 : (vb == null ? -1 : dir * (vb - va)));
  });
}

function dsCell(r) {
  if (r._ds == null) return '<td class="num ds-score" title="不在打分池（score 产物里没有这只票）">—</td>';
  const g = r._dg, pb = r._dpinch && PINCH_BADGE[r._dpinch];
  const tipParts = [`${SCORE.secOk ? 'v6板块核心分 ' : '个股打分 '}${Number(r._ds).toFixed(1)}`, (SCORE.secOk && r._ds_base != null) ? `通用底座 ${Number(r._ds_base).toFixed(1)}` : '', g ? `评级 ${g}` : '', r._dtags?.length ? r._dtags.join(' / ') : '', scoreCaliberTip()].filter(Boolean);
  return `<td class="num ds-score" title="${esc(tipParts.join(' · '))}"><b>${Number(r._ds).toFixed(1)}</b>${g ? `<i class="ds-g g-${esc(g)}">${esc(g)}</i>` : ''}${pb ? `<span class="ds-ptag ${pb[1]}">${pb[0]}</span>` : ''}</td>`;
}

export const buildThead = (state) => CARD_COLS.map((c) => {
  const lab = c.k === 'name' ? '<span class="dkslot"></span>' + c.t : c.t;
  if (!c.sortable) return `<th>${lab}</th>`;
  const on = state.sortKey === c.k;
  return `<th class="sortable${on ? ' on' : ''}" data-k="${c.k}" role="button" tabindex="0" title="${esc(c.tip || `点此按「${c.t}」排序`)}">${lab}${on ? (state.dir === 1 ? ' ▾' : ' ▴') : ''}</th>`;
}).join('');

const DK_TIP = '双线制四态：金叉(MA10>白线) 价格在两线之上=多｜夹两线中间=偏多｜跌破两线=空；死叉(白线>MA10) 价格在两线之下=空｜夹两线中间=偏空｜站上两线=多。白线=活跃市值 EMA(EMA(amv,10),10)';
const DK_MAP = { 多: ['bull', '多'], 偏多: ['bull-half', '多'], 空: ['bear', '空'], 偏空: ['bear-half', '空'] };

export function buildTbody(rows, state, winN, memErr) {
  const rf = state.roleFilter || 'all';
  let filtered = rf === 'all' ? (rows || []) : (rows || []).filter((r) => { const k = r.role?.key || ''; return rf === 'lc' ? (k === 'leader' || k === 'core') : k === rf; });
  if (state.pcOnly) filtered = filtered.filter((r) => Array.isArray(r._pc) && Number(r._pc[1]) >= 75);
  const sorted = cardSortRows(filtered, state.sortKey, state.dir);
  if (!sorted.length) {
    const msg = memErr ? `成分股加载失败：${esc(memErr)}` : ((rows?.length && (rf !== 'all' || state.pcOnly)) ? '当前筛选下无匹配成分股' : '无成分股明细');
    return `<tr><td colspan="${CARD_COLS.length}" class="rb-empty">${msg}</td></tr>`;
  }
  return sorted.map((r, ri) => `<tr data-ctx="stock" data-code="${esc(r.stock_code)}" data-name="${esc(r.stock_name || '')}">` + CARD_COLS.map((c) => {
    if (c.k === 'seq') return `<td class="seq">${ri + 1}</td>`;
    if (c.k === 'name') {
      const dm = DK_MAP[r.bull], dk = dm ? `<span class="dk ${dm[0]}" title="${DK_TIP}">${dm[1]}</span>` : '<span class="dk dk-empty"></span>';
      return `<td title="${esc(r.stock_code)}">${dk}<span class="stk-click" data-open-kline="${esc(r.stock_code)}" data-open-name="${esc(r.stock_name || '')}">${esc(r.stock_name || r.stock_code)}</span>${roleBadgeHtml(r.role)}${boardTag(r.stock_code)}${sigBadges(r.sigs)}${pcStampHtml(r)}</td>`;
    }
    if (c.k === 'dscore') return dsCell(r);
    const v = r[c.k];
    if (c.k === 'score') return `<td class="num score-cell" data-ctx="stock" data-code="${esc(r.stock_code)}" data-name="${esc(r.stock_name || '')}" title="悬停看近 30 日评分轨迹">${c.fmt(v, r)}</td>`;
    if (c.k === 'sec_rank') return `<td class="num sec-rank" data-trail="${esc((r.trail || []).map((x) => `${String(x[0]).slice(5).replace('-', '')}#${x[1]}`).join(','))}" data-total="${r.sec_total || 0}" data-period="${winN}">${c.fmt(v, r)}</td>`;
    return `<td class="num ${c.cls ? c.cls(v) : ''}">${c.fmt(v, r)}</td>`;
  }).join('') + '</tr>').join('');
}

export const detailSkeletonHtml = (title) => '<div class="sec-skel-wrap"><div class="card-body"><div class="card-left">'
  + '<div class="card-block"><h4>板块走势</h4><div class="sec-skel-spark"></div></div><div class="card-block"><h4>板块指数</h4><div class="sec-skel-spark"></div></div></div>'
  + `<div class="card-right card-block"><h4>成分股加载中</h4><div class="sec-skel-rows">${'<div class="sec-skel-row"></div>'.repeat(10)}</div></div></div>`
  + `<div class="sec-body-veil"><div class="sec-veil-pill"><i class="sec-spin" aria-hidden="true"></i><span>${esc(title || '正在加载板块详情…')}</span></div></div></div>`;
