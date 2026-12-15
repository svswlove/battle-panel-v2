/**
 * 板块详情卡 · 常量、打分只读映射、走势 SVG 与成分股表格渲染
 * （从 detail.js 拆出纯渲染与打分格式化函数，契约见 detail.js）
 */

import { el, esc, heatGrid } from './board.js';
import { roleBadgeHtml } from './mainline_view.js';

/* 8002 `SIG_META`（app.js:1262）逐字；配色在 legacy.css.js 的 .sg-* 里（走 token）。 */
const SIG_META = {
  B1_W: { t: 'B1', c: 'b1', d: 'B1·低位整理（ENV_OK + J<16，尚未出现阳线转强确认）' },
  B1_Y: { t: 'B1', c: 'y', d: 'B1·阳线转强（J<16 + RSI6 上行 + 收阳）' },
  TOP_RES: { t: 'B1', c: 'r', d: 'B1·砖首转强（砖型图首根走强 + J 低位）' },
  B2: { t: 'B2', c: 'b2', d: 'B2 放量突破' },
  B3: { t: 'B3', c: 'b3', d: 'B3' },
  A_GOLD: { t: '针', c: 'y', d: '黄金针（仅日线）' },
  B_WHITE: { t: '针', c: 'w', d: '白金针' },
  MOM: { t: '动', c: 'mo', d: '动能选股' },
  WEEK_B1: { t: '周', c: 'wk', d: '周线B1（每周五更新）' },
  '周': { t: '周', c: 'wk', d: '周线B1（每周五更新）' },
  ZHU_P: { t: '砖', c: 'zhu-p', d: '砖形图·终极起爆（个股）' },
  LP_EMO: { t: '龙', c: 'lp', d: '龙头回调·情绪龙头缩量回踩（S/A主线 + 龙头角色 + 大盘多头）' },
  LP_TREND: { t: '强', c: 'lp', d: '龙头回调·趋势强龙缩量回踩（非走坏C + 大盘多头）' },
  DB_TECH: { t: '底', c: 'db', d: '深跌二次探底（120日回撤≥20% + 日线MACD金叉底背离 + 周线结构未破）' },
};

export const LV_TAG = { L1: '一级', L2: '二级', L3: '三级', CONCEPT: '概念', INDEX: '指数' };
export const SCALE_A = 10;   // 亿元：×10 整数（与后端 _amv_int 同口径）

const fmtAmt = (v) => (v == null ? '—' : (v / SCALE_A).toFixed(1));
const fmtPp = (v) => (v == null ? '—' : (v / 1e6 * 100 >= 0 ? '+' : '') + (v / 1e6 * 100).toFixed(2));
export const fmtPctNum = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%');
export const clsNum = (v) => (v == null ? 'flat' : (v > 0 ? 'pos' : (v < 0 ? 'neg' : 'flat')));

/* 8002 `CARD_COLS`（app.js:1178）逐字改：9 列 → 7 列（2026-11-01 主人：
 * 「右边不显示那么多个股信息，把序号、名次和评分去掉」）。
 * 去掉的列：序号（seq）/ 评分（score）/ 名次（sec_rank）—— 都是排序辅助，
 * 内联右栏要让位给左侧图表；个股看细的走右键进板块详情。
 * 保留：股票 / 打分（六维，来自 score 插件）/ 活跃市值(均) / 权重变化 / 活跃涨跌 / 真实涨跌 / 主力净流入。
 * 默认仍按 d_contrib 降序。 */
export const CARD_COLS = [
  { k: 'name', t: '股票', sortable: true, dir: 1, tip: '点此排序：有买入信号的个股排前面（再按活跃市值名次）' },
  // 2026-10-29：接个股打分；2026-12-09：升级 v6 板块内掐头去尾核心分（含 P02 出货冷却排雷；口径唯一源 = score 插件 /sector_map + /map）
  { k: 'dscore', t: '打分', sortable: true, dir: 1,
    tip: 'v6 板块内掐头去尾核心分（一头压连板妖股/冲刺鱼尾/P02出货冷却<=44.9，一头压后排杂毛/死鱼<=49.9，把流畅中军排最前）；降级时回落通用底座分；日频收盘口径' },
  { k: 'amt_avg', t: '活跃市值(均)', sortable: true, dir: 1,
    tip: '区间内每日「活跃流通股本 × 收盘」的均值，避免单日噪声误判规模',
    fmt: (v) => (v == null ? '—' : fmtAmt(v) + '亿') },
  { k: 'd_contrib', t: '权重变化', sortable: true, dir: 1, fmt: (v) => fmtPp(v), cls: clsNum },
  { k: 'amv_pct', t: '活跃涨跌', sortable: true, dir: 1, fmt: (v) => fmtPctNum(v), cls: clsNum },
  { k: 'real_pct', t: '真实涨跌', sortable: true, dir: 1, fmt: (v) => fmtPctNum(v), cls: clsNum },
  { k: 'main_flow', t: '主力净流入', sortable: true, dir: 1, cls: clsNum,
    fmt: (v) => (v == null ? '—' : (v > 0 ? '+' : '') + (v / 10000).toFixed(2) + '亿') },
];

/* ---------------------------------------------------------------- 个股打分（只读依赖 score 插件）
 *
 * 口径唯一源 = score 插件的 `/api/p/score/map`（`{code6: [score, grade, rank]}`）。
 * 本文件只做「拉一次 + 按 6 位代码查表」，不重算、不实现第二套匹配逻辑。
 * score 插件被删掉 → 该端点 404 → 这里降级成「无打分数据」：表格照常渲染、单元格「—」，
 * 不抛错、不弹窗（拆卸演练要求）。
 */
const SCORE = { state: 'idle', map: {}, secMap: {}, secOk: false, asof: null, stale: false, reason: '', promise: null };

export function ensureScore(api) {
  if (SCORE.promise) return SCORE.promise;
  SCORE.promise = Promise.all([
    api.get('/api/p/score/map').catch((err) => ({ __err: err })),
    api.get('/api/p/score/sector_map').catch(() => null),
  ]).then(([j, sm]) => {
    if (sm && sm.available && sm.map) {
      SCORE.secOk = true;
      SCORE.secMap = sm.map;
    } else {
      SCORE.secOk = false;
      SCORE.secMap = {};
    }
    if (!j || j.__err || !j.available || !j.map) {
      const err = j && j.__err;
      SCORE.state = 'none';
      SCORE.map = {};
      SCORE.reason = err
        ? ((err && err.status === 404)
          ? '未装载 score 插件（/api/p/score/map 404）'
          : '打分读取失败：' + ((err && err.message) || err))
        : ((j && j.reason) || '打分数据不可用');
      return SCORE;
    }
    SCORE.state = 'ok';
    SCORE.map = j.map;
    SCORE.asof = j.asof || null;
    SCORE.stale = !!j.stale;
    return SCORE;
  });
  return SCORE.promise;
}

const code6Of = (code) => String(code == null ? '' : code).split('.')[0];

/** 把打分挂到成分股行上（优先 v5 板块核心分 `_ds`，附底座分 `_ds_base`、掐头去尾档位 `_dpinch` 与短标签 `_dtags`）。 */
export function attachScore(rows) {
  for (const r of (rows || [])) {
    const c6 = code6Of(r.stock_code);
    const hit = SCORE.map[c6];
    const sm = SCORE.secOk ? SCORE.secMap[c6] : null;
    const baseScore = (hit && hit[0] != null) ? hit[0] : (sm && sm[4] != null ? sm[4] : null);
    r._ds_base = baseScore;
    r._ds = (sm && sm[0] != null) ? sm[0] : baseScore;
    r._dg = (hit && hit[1]) || (sm && sm[5]) || null;
    r._dpinch = (sm && sm[2]) || '';
    r._dtags = (sm && Array.isArray(sm[3])) ? sm[3] : [];
  }
}

/** 数据时效文案（列头/单元格悬浮提示 + 表头角标共用一份，避免两处口径不一致）。 */
function scoreCaliberTip() {
  if (SCORE.state !== 'ok') return '无打分数据' + (SCORE.reason ? '：' + SCORE.reason : '');
  return '打分 ' + (SCORE.asof || '—') + ' 收盘口径（日频，盘中不更新）' + (SCORE.stale ? '，产物偏旧建议重跑' : '');
}

export function scoreNoteHtml() {
  if (SCORE.state === 'ok') {
    return '<span class="card-sub-score' + (SCORE.stale ? ' is-stale' : '') + '" title="'
      + esc(scoreCaliberTip()) + '">打分 ' + esc(SCORE.asof || '—') + ' 收盘口径'
      + (SCORE.stale ? '（偏旧）' : '') + '</span>';
  }
  if (SCORE.state === 'none') {
    return '<span class="card-sub-score is-off" title="' + esc(scoreCaliberTip()) + '">无打分数据</span>';
  }
  return '';
}

/* ---------------------------------------------------------------- 纯量价完美图稀缺印章（只读消费 /api/p/perfect_chart/badges，404 静默降级） */
const PC_STATE = { state: 'idle', badges: {}, protos: {}, res: {}, asof: null, promise: null };

export function ensurePerfectChart(api) {
  if (PC_STATE.promise) return PC_STATE.promise;
  if (!api || typeof api.get !== 'function') return Promise.resolve(PC_STATE);
  PC_STATE.promise = api.get('/api/p/perfect_chart/badges').then((j) => {
    if (j && j.available && j.badges) {
      PC_STATE.state = 'ok';
      PC_STATE.badges = j.badges;
      PC_STATE.protos = j.protos || {};
      PC_STATE.res = j.res || {};
      PC_STATE.asof = j.asof || null;
    } else {
      PC_STATE.state = 'none';
      PC_STATE.badges = {};
      PC_STATE.protos = {};
      PC_STATE.res = {};
    }
    return PC_STATE;
  }).catch(() => {
    PC_STATE.state = 'none';
    PC_STATE.badges = {};
    return PC_STATE;
  });
  return PC_STATE.promise;
}

export function getPerfectChartState() {
  return PC_STATE;
}

export function attachPerfectChart(rows) {
  const bMap = PC_STATE.badges || {};
  const pMap = PC_STATE.protos || {};
  const rMap = PC_STATE.res || {};
  for (const r of (rows || [])) {
    const c6 = code6Of(r.stock_code);
    r._pc = bMap[c6] || null;
    r._pc_protos = pMap[c6] || null;
    r._pc_res = rMap[c6] || null;
  }
}

export function pcStampHtml(r) {
  const b = r && r._pc;
  if (!Array.isArray(b) || !isFinite(Number(b[1])) || Number(b[1]) < 75) return '';
  const sc = Number(b[1]);
  const st = String(b[0] || '');
  const stShort = ({ BRICK: '砖', NEEDLE: '针' }[st] || st);
  const proto = String(b[3] || '');
  const isS = sc >= 85;
  const label = (isS ? '✦ ' : '◇ ') + stShort;
  const resArr = Array.isArray(r._pc_res) ? r._pc_res : [];
  const tip = '纯量价完美图 · ' + st + (proto ? '（' + proto + '）' : '')
    + ' · 形态匹配度 ' + sc.toFixed(1) + '%'
    + (resArr.length ? (' · ' + resArr.join('/')) : '');
  return '<span class="pc-stamp ' + (isS ? 'is-s' : 'is-a') + '" title="' + esc(tip) + '">' + esc(label) + '</span>';
}

export function buildRoleAndPcFilterBar(rows0, state) {
  let nLead = 0, nCore = 0, nPc = 0;
  for (const r of (rows0 || [])) {
    const k = r.role && r.role.key;
    if (k === 'leader') nLead++;
    else if (k === 'core') nCore++;
    if (Array.isArray(r._pc) && Number(r._pc[1]) >= 75) nPc++;
  }
  if (nLead + nCore <= 0 && nPc <= 0) return '';
  const rfCur = state.roleFilter || 'all';
  const parts = [];
  if (nLead + nCore > 0) {
    [
      { k: 'all', t: '全部 (' + rows0.length + ')' },
      { k: 'lc', t: '龙头/中军 (' + (nLead + nCore) + ')' },
      { k: 'leader', t: '仅龙头 (' + nLead + ')' },
      { k: 'core', t: '仅中军 (' + nCore + ')' },
    ].forEach((f) => {
      parts.push('<button type="button" class="sec-rf-btn' + (rfCur === f.k ? ' on' : '')
        + '" data-rf="' + f.k + '">' + f.t + '</button>');
    });
  }
  if (nPc > 0) {
    parts.push('<button type="button" class="sec-rf-btn sec-pc-btn' + (state.pcOnly ? ' on' : '')
      + '" data-pc-only="1" title="仅看纯量价完美图命中成分股（形态匹配度≥75%）">✦ 仅看完美图 (' + nPc + ')</button>');
  }
  return '<div class="sec-role-filter" role="group" aria-label="龙头中军与完美图筛选">' + parts.join('') + '</div>';
}

/* ---------------------------------------------------------------- 概念知识库只读联动（优雅降级） */
const CONCEPT_REF = { map: {}, promise: null };

export function ensureConceptMap(api) {
  if (CONCEPT_REF.promise) return CONCEPT_REF.promise;
  CONCEPT_REF.promise = api.get('/api/concept.json').then((d) => {
    const out = {};
    const add = (code, item) => {
      if (!code || !item || !item.slug) return;
      const arr = out[code] || (out[code] = []);
      if (!arr.some((x) => x.slug === item.slug)) arr.push(item);
    };
    if (d && d.ok !== false) {
      for (const a of (d.active || [])) {
        const meta = { name: a.name, slug: a.slug, stage: a.stage_short || a.stage || '' };
        for (const s of (a.sectors_list || [])) add(s && s.code, meta);
      }
      for (const x of (d.archived || [])) {
        const ml = x && x.mainline;
        if (ml && ml.code) add(ml.code, { name: x.name, slug: x.slug, stage: '已归档' });
      }
    }
    CONCEPT_REF.map = out;
    return CONCEPT_REF;
  }).catch(() => CONCEPT_REF);
  return CONCEPT_REF.promise;
}

export function conceptBadgesHtml(code) {
  const list = (code && CONCEPT_REF.map[code]) || [];
  if (!list.length) return '';
  return list.slice(0, 2).map((c) => (
    '<button type="button" class="sec-cp-pill" data-sec-concept="' + esc(c.slug)
    + '" title="打开概念追踪：' + esc(c.name) + (c.stage ? '（' + esc(c.stage) + '）' : '') + '">'
    + '概念：' + esc(c.name) + (c.stage ? ' · ' + esc(c.stage) : '') + '</button>'
  )).join('');
}

export function liveBadgeHtml(live, phase, date, asof, prefix) {
  if (!live) return '';
  const isClose = phase === 'post_close_transition';
  const lbl = (prefix || '') + (isClose ? '收盘实时' : '实时');
  const tip = '当日' + (isClose ? '收盘定格实时涨跌' : '盘中实时涨跌')
    + (date ? '（' + date + (asof ? ' ' + String(asof).slice(11, 16) : '') + '）' : '')
    + '；AMV 口径不受影响';
  return '<span class="sec-live-badge' + (isClose ? ' is-close' : '') + '" title="' + esc(tip) + '">'
    + esc(lbl) + '</span>';
}

/* ---------------------------------------------------------------- 走势图内层（8002 逐字） */

/** 活跃市值 + MA10，带子表示多空（8002 `sparkInner` app.js:1899 逐字）。
 *
 * 2026-11-01（主人：宽栅里图只占 320px，两边空着）：除了 H=96 固定外，宽度改为入参。
 * 它只是绘图局部坐标，不影响线条/文字比例；viewBox 跟着同步（`0 0 W 96`）。
 * 不传时仍为旧的 320（弹窗外的旧调用不受影响）。
 */
export function sparkInner(vals, mas, W0) {
  const clean = vals.filter((v) => v != null);
  if (!clean.length) return null;
  const W = Math.max(120, Math.round(W0 || 320)), H = 96, padL = 6, padR = 6, padT = 12, padB = 14;
  const lo = Math.min(...clean, ...mas.filter((v) => v != null));
  const hi = Math.max(...clean, ...mas.filter((v) => v != null));
  const span = hi - lo || 1;
  const n = vals.length;
  const x = (i) => padL + (W - padL - padR) * (n <= 1 ? 0 : i / (n - 1));
  const y = (v) => H - padB - (H - padT - padB) * ((v - lo) / span);
  const pathOf = (arr) => {
    let p = '', on = false;
    arr.forEach((v, i) => {
      if (v == null) { on = false; return; }
      p += (on ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1) + ' ';
      on = true;
    });
    return p;
  };
  const pMa = pathOf(mas);
  // 「V3 单色线 + 多空带」：只填现线与 MA10 之间那块，交叉处线性插值收腰（无硬接缝）
  const nodes = [];
  for (let i = 0; i < n; i++) {
    const v = vals[i], m = mas[i];
    nodes.push((v == null || m == null) ? null : [x(i), y(v), y(m), v >= m]);
  }
  const blocks = [];
  let cur = [];
  nodes.forEach((nd) => {
    if (nd == null) { if (cur.length) blocks.push(cur); cur = []; } else { cur.push(nd); }
  });
  if (cur.length) blocks.push(cur);
  const crossPt = (a, b) => {
    const d0 = a[1] - a[2], d1 = b[1] - b[2];
    const t = d0 / ((d0 - d1) || 1e-9);
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
  };
  let pBand = '';
  blocks.forEach((blk) => {
    let i = 0;
    while (i < blk.length) {
      const s = blk[i][3];
      let j = i;
      while (j + 1 < blk.length && blk[j + 1][3] === s) j += 1;
      const poly = [];
      if (i > 0) poly.push(crossPt(blk[i - 1], blk[i]));
      for (let k = i; k <= j; k++) poly.push(blk[k]);
      if (j + 1 < blk.length) poly.push(crossPt(blk[j], blk[j + 1]));
      if (poly.length >= 2) {
        const up = poly.map((p) => p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join('L');
        const dn = poly.slice().reverse().map((p) => p[0].toFixed(1) + ' ' + p[2].toFixed(1)).join('L');
        pBand += '<path class="spark-band" d="M' + up + 'L' + dn + 'Z" fill="' + (s ? 'var(--up-solid)' : 'var(--down-solid)') + '"/>';
      }
      i = j + 1;
    }
  });
  const pLine = pathOf(vals);
  const lastV = vals[n - 1];
  const lastM = mas[n - 1];
  const lastUp = (lastV != null && lastM != null) ? (lastV >= lastM) : null;
  const bias = (lastV == null || lastM == null || !lastM) ? null : (lastV / lastM - 1) * 100;
  // 2026-11-19（主人：徽标显「空」但图上写「多头」）：
  //   这两个说法本来就不是一回事——**徽标**是双轨确认态（`amv_regime.compute_regime`，
  //   要共振或二次确认才翻），**这行字**以前写的却是单点比较（末值站上 MA10 就叫多头）。
  //   刚上穿那天必然矛盾（图为多、徽标为空）。这里改成**描述幅度**而不是下状态结论：
  //   「高于/低于 MA10 ±x%」，状态由徽标统一说，不再在图上另下一个“多头/空头”。
  const biasTxt = bias == null ? ''
    : (bias >= 0 ? '高于 MA10 +' : '低于 MA10 ') + bias.toFixed(1) + '%';
  return pBand
    + '<path d="' + pLine + '" fill="none" stroke="var(--fg-strong)" stroke-width="1.4" stroke-linejoin="round"/>'
    + (pMa ? '<path d="' + pMa + '" fill="none" stroke="var(--warn-solid)" stroke-width="1.1" stroke-dasharray="3 2"/>' : '')
    + (lastV == null ? '' : '<circle cx="' + x(n - 1).toFixed(1) + '" cy="' + y(lastV).toFixed(1)
      + '" r="2.6" fill="' + (lastUp === false ? 'var(--down-solid)' : 'var(--up-solid)') + '"/>')
    + '<text x="' + padL + '" y="' + (padT - 3) + '" font-size="10" fill="var(--dim)" font-family="var(--font-mono)">' + hi.toFixed(0) + ' 亿</text>'
    + '<text x="' + padL + '" y="' + (H - 3) + '" font-size="10" fill="var(--dim)" font-family="var(--font-mono)">' + lo.toFixed(0) + ' 亿</text>'
    + (biasTxt ? '<text x="' + (W - padR) + '" y="' + (padT - 3) + '" text-anchor="end" font-size="10" font-family="var(--font-mono)" fill="' + (bias >= 0 ? 'var(--up-solid)' : 'var(--down-solid)') + '">' + biasTxt + '</text>' : '');
}

/** 板块指数收盘 + 黄白线，红/绿带表示站上/跌下两线（8002 `pxZoneInner` app.js:1829 逐字）。
 * 宽度口径同 `sparkInner`（2026-11-01：宽度改为入参，viewBox 跟着走）。 */
export function pxZoneInner(close, yellow, white, W0) {
  const W = Math.max(120, Math.round(W0 || 320)), H = 96, padL = 6, padR = 6, padT = 12, padB = 14;
  const all = [].concat(close, yellow, white).filter((v) => v != null && isFinite(v));
  if (all.length < 6) return null;
  const lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);
  const span = (hi - lo) || 1;
  const n = close.length;
  const x = (i) => padL + (W - padL - padR) * (n <= 1 ? 0 : i / (n - 1));
  const y = (v) => H - padB - (H - padT - padB) * ((v - lo) / span);
  const at = (arr, i) => (arr && arr[i] != null && isFinite(arr[i])) ? arr[i] : null;
  const up = [], dn = [];
  for (let i = 0; i < n; i++) {
    const a = at(yellow, i), b = at(white, i);
    if (a == null || b == null) { up.push(null); dn.push(null); continue; }
    up.push(Math.max(a, b));
    dn.push(Math.min(a, b));
  }
  function zone(ref, mode) {
    let out = '';
    const ok = (k) => at(close, k) != null && ref[k] != null
      && (mode > 0 ? close[k] > ref[k] : close[k] < ref[k]);
    const crossP = (k0, k1) => {
      const d0 = close[k0] - ref[k0], d1 = close[k1] - ref[k1];
      const t = d0 / ((d0 - d1) || 1e-9);
      return [x(k0) + (x(k1) - x(k0)) * t, y(close[k0] + (close[k1] - close[k0]) * t)];
    };
    for (let i = 0; i < n;) {
      if (!ok(i)) { i++; continue; }
      let j = i;
      while (j + 1 < n && ok(j + 1)) j++;
      const A = [], B = [];
      if (i > 0 && at(close, i - 1) != null && ref[i - 1] != null) {
        const p = crossP(i - 1, i); A.push(p); B.push(p);
      }
      for (let k = i; k <= j; k++) { A.push([x(k), y(close[k])]); B.push([x(k), y(ref[k])]); }
      if (j + 1 < n && at(close, j + 1) != null && ref[j + 1] != null) {
        const p = crossP(j, j + 1); A.push(p); B.push(p);
      }
      if (A.length >= 2) {
        const pa = A.map((q) => q[0].toFixed(1) + ' ' + q[1].toFixed(1)).join('L');
        const pb = B.slice().reverse().map((q) => q[0].toFixed(1) + ' ' + q[1].toFixed(1)).join('L');
        out += '<path d="M' + pa + 'L' + pb + 'Z"/>';
      }
      i = j + 1;
    }
    return out;
  }
  const line = (arr, color, w) => {
    let p = '', on = false;
    for (let i = 0; i < n; i++) {
      const v = arr[i];
      if (v == null || !isFinite(v)) { on = false; continue; }
      p += (on ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1) + ' ';
      on = true;
    }
    return p ? '<path d="' + p + '" fill="none" stroke="' + color + '" stroke-width="' + w + '"/>' : '';
  };
  const lab = (t, ty) => '<text x="' + padL + '" y="' + ty + '" font-size="10" fill="var(--dim)"'
    + ' font-family="var(--font-mono)">' + t + '</text>';
  return '<g class="pz-r">' + zone(up, 1) + '</g><g class="pz-g">' + zone(dn, -1) + '</g>'
    + line(close, 'var(--fg)', 1.5) + line(yellow, 'var(--warn-solid)', 1.1) + line(white, 'var(--dim)', 1.1)
    + lab(hi.toFixed(2), padT - 3) + lab(lo.toFixed(2), H - 3);
}

/** 板块内名次悬停（8002 `secRankTip` app.js:1517 逐字，色格图共用 heatGrid）。 */
export function secRankTip(cell) {
  const tra = (cell.getAttribute('data-trail') || '').split(',').filter(Boolean);
  const total = Number(cell.getAttribute('data-total') || 0) || 1;
  const period = Number(cell.getAttribute('data-period') || 1);
  if (!tra.length) return '暂无轨迹';
  const cells = tra.slice().reverse().map((t) => {
    const [ds, rk] = t.split('#');
    return { ds: ds, txt: rk, p: Number(rk) / Math.max(total, 1) };
  });
  return heatGrid('近 ' + tra.length + ' 交易日 · 板块内名次（' + period + '日权重变化）', cells,
    '格子=当日板块内排名（左→右由上到下）· 红=靠前 · 共 ' + total + ' 只');
}

/* ---------------------------------------------------------------- 小部件（8002 逐字） */

function boardTag(code) {
  const c = String(code == null ? '' : code);
  if (/^(688|689)/.test(c)) return '<span class="bd" title="科创板 ' + c + '（非主板）">科</span>';
  if (/^(300|301)/.test(c)) return '<span class="bd" title="创业板 ' + c + '（非主板）">创</span>';
  if (/^(43|83|87|88|92)/.test(c)) return '<span class="bd" title="北交所 ' + c + '（非主板）">北</span>';
  return '';
}

function sigBadges(sigs) {
  if (!sigs || !sigs.length) return '';
  return sigs.map((s) => {
    const m = SIG_META[s];
    if (!m) return '';
    return '<span class="sg sg-' + m.c + '" title="' + esc(m.d) + '">' + m.t + '</span>';
  }).join('');
}

/** 排序取值：打分挂在 `_ds` 上（attachScore），列 key 叫 'dscore'。
 * 2026-10-30（主人标注 55「打分排序是乱的」）：原实现直接 a[col.k]，dscore 取到 undefined
 * → 两侧都是缺值 → 比较恒 0，点表头等于没排。 */
function sortValue(row, k) {
  if (k === 'dscore') return row._ds == null ? null : row._ds;
  return row[k];
}

/** 个股行排序（8002 `cardSortRows` app.js:1287 逐字）。 */
function cardSortRows(rows, sortKey, dir) {
  const col = CARD_COLS.find((c) => c.k === sortKey) || CARD_COLS.find((c) => c.k === 'd_contrib') || CARD_COLS[0];
  return rows.slice().sort((a, b) => {
    if (col.k === 'name') {
      const sa = (a.sigs && a.sigs.length) ? 1 : 0;
      const sb = (b.sigs && b.sigs.length) ? 1 : 0;
      if (sa !== sb) return dir * (sb - sa);
      return (a.rank || 0) - (b.rank || 0);
    }
    const va = sortValue(a, col.k), vb = sortValue(b, col.k);
    if (va == null && vb == null) return 0;
    if (va == null) return 1;          // 缺值恒排最后（不参与方向）
    if (vb == null) return -1;
    return dir * (vb - va);            // dir=1 → 值大在前
  });
}

const PINCH_BADGE = {
  core: { txt: '核心', cls: 'p-core' },
  head: { txt: '防A杀', cls: 'p-head' },
  tail: { txt: '杂毛', cls: 'p-tail' },
  red: { txt: '排雷', cls: 'p-red' },
};

/** 打分单元格：v5 板块核心分 1 位小数 + 评级色字 + 掐头去尾短标；不在打分池 → 「—」。 */
function dsCell(r) {
  if (r._ds == null) {
    return '<td class="num ds-score" title="不在打分池（score 产物里没有这只票）">—</td>';
  }
  const g = r._dg;
  const pb = r._dpinch && PINCH_BADGE[r._dpinch];
  const tagText = (r._dtags && r._dtags.length) ? r._dtags.join(' / ') : '';
  const tipParts = [
    (SCORE.secOk ? 'v6板块核心分 ' : '个股打分 ') + Number(r._ds).toFixed(1),
    (SCORE.secOk && r._ds_base != null) ? ('通用底座 ' + Number(r._ds_base).toFixed(1)) : '',
    g ? ('评级 ' + g) : '',
    tagText,
    scoreCaliberTip(),
  ].filter(Boolean);
  return '<td class="num ds-score" title="' + esc(tipParts.join(' · ')) + '"><b>' + Number(r._ds).toFixed(1) + '</b>'
    + (g ? '<i class="ds-g g-' + esc(g) + '">' + esc(g) + '</i>' : '')
    + (pb ? '<span class="ds-ptag ' + pb.cls + '">' + pb.txt + '</span>' : '') + '</td>';
}

/* ---------------------------------------------------------------- 表格渲染（cardHtml 右侧那一半） */

export function buildThead(state) {
  return CARD_COLS.map((c) => {
    const lab = (c.k === 'name') ? '<span class="dkslot"></span>' + c.t : c.t;
    if (!c.sortable) return '<th>' + lab + '</th>';
    const on = state.sortKey === c.k;
    return '<th class="sortable' + (on ? ' on' : '') + '" data-k="' + c.k
      + '" role="button" tabindex="0" title="' + esc(c.tip || ('点此按「' + c.t + '」排序')) + '">' + lab
      + (on ? (state.dir === 1 ? ' ▾' : ' ▴') : '') + '</th>';
  }).join('');
}

export function buildTbody(rows, state, winN, memErr) {
  const rf = state.roleFilter || 'all';
  let filtered = rf === 'all' ? (rows || []) : (rows || []).filter((r) => {
    const k = (r.role && r.role.key) || '';
    if (rf === 'lc') return k === 'leader' || k === 'core';
    return k === rf;
  });
  if (state.pcOnly) {
    filtered = filtered.filter((r) => Array.isArray(r._pc) && Number(r._pc[1]) >= 75);
  }
  const sorted = cardSortRows(filtered, state.sortKey, state.dir);
  if (!sorted.length) {
    const msg = memErr ? ('成分股加载失败：' + esc(memErr))
      : ((rows && rows.length && (rf !== 'all' || state.pcOnly)) ? '当前筛选下无匹配成分股' : '无成分股明细');
    return '<tr><td colspan="' + CARD_COLS.length + '" class="rb-empty">' + msg + '</td></tr>';
  }
  return sorted.map((r, ri) => '<tr>' + CARD_COLS.map((c) => {
    if (c.k === 'seq') return '<td class="seq">' + (ri + 1) + '</td>';
    if (c.k === 'name') {
      const dkT = '双线制四态：金叉(MA10>白线) 价格在两线之上=多｜夹两线中间=偏多｜跌破两线=空；'
        + '死叉(白线>MA10) 价格在两线之下=空｜夹两线中间=偏空｜站上两线=多。白线=活跃市值 EMA(EMA(amv,10),10)';
      const dk = r.bull === '多' ? '<span class="dk bull" title="' + dkT + '">多</span>'
        : r.bull === '偏多' ? '<span class="dk bull-half" title="' + dkT + '">多</span>'
          : r.bull === '空' ? '<span class="dk bear" title="' + dkT + '">空</span>'
            : r.bull === '偏空' ? '<span class="dk bear-half" title="' + dkT + '">空</span>'
              : '<span class="dk dk-empty"></span>';   /* 空槽也占位 ⇒ 各行列名对齐 */
      const nm = '<span class="stk-click" data-open-kline="' + esc(r.stock_code)
        + '" data-open-name="' + esc(r.stock_name || '') + '">' + esc(r.stock_name || r.stock_code) + '</span>';
      return '<td title="' + esc(r.stock_code) + '">' + dk + nm + roleBadgeHtml(r.role) + boardTag(r.stock_code) + sigBadges(r.sigs) + pcStampHtml(r) + '</td>';
    }
    const v = r[c.k];
    if (c.k === 'dscore') return dsCell(r);
    if (c.k === 'score') {
      return '<td class="num score-cell" data-code="' + esc(r.stock_code) + '"'
        + ' title="悬停看近 30 日评分轨迹">' + c.fmt(v, r) + '</td>';
    }
    if (c.k === 'sec_rank') {
      const tra = (r.trail || []).map((x) => String(x[0]).slice(5).replace('-', '') + '#' + x[1]).join(',');
      return '<td class="num sec-rank" data-trail="' + esc(tra) + '" data-total="' + (r.sec_total || 0)
        + '" data-period="' + winN + '">' + c.fmt(v, r) + '</td>';
    }
    return '<td class="num ' + (c.cls ? c.cls(v) : '') + '">' + c.fmt(v, r) + '</td>';
  }).join('') + '</tr>').join('');
}

export function detailSkeletonHtml(title) {
  let rows = '';
  for (let i = 0; i < 10; i++) rows += '<div class="sec-skel-row"></div>';
  return '<div class="sec-skel-wrap">'
    + '<div class="card-body">'
    + '<div class="card-left">'
    + '<div class="card-block"><h4>板块走势</h4><div class="sec-skel-spark"></div></div>'
    + '<div class="card-block"><h4>板块指数</h4><div class="sec-skel-spark"></div></div>'
    + '</div>'
    + '<div class="card-right card-block"><h4>成分股加载中</h4><div class="sec-skel-rows">' + rows + '</div></div>'
    + '</div>'
    + '<div class="sec-body-veil"><div class="sec-veil-pill"><i class="sec-spin" aria-hidden="true"></i><span>'
    + esc(title || '正在加载板块详情…') + '</span></div></div>'
    + '</div>';
}
