// 板块卡片 · 表与工具条（DOM 与类名对齐 8002 / legacy.css.js）

import { LEVEL_NAME } from './compute.js';
import { mlBadgeEl } from './mainline_view.js';

const HIT_WIN = 30;
const SCORE_TIP = '迁移强度 = 1/3/5/10/20 日权重变化的横截面排名百分位加权（0.15/0.20/0.25/0.25/0.15），数值越高＝份额迁移越强；越高≠越好，不能当买入排序，正确用法是剔末档';
const SORT_CN = { rank: '名次变化', weight: '权重', d: '权重变化', amv_pct: '活跃涨跌', real_pct: '真实涨跌', main: '主力净流入' };
const COLS = [
  ['rank', '↕', 'ch-mv', '按名次变化排序'],
  [null, '板块', 'ch-nm', null],
  ['score', '迁移强度', 'ch-sc', '迁移强度 = 1/3/5/10/20 日权重变化的横截面排名百分位加权（0.15/0.20/0.25/0.25/0.15）。数值越高＝份额迁移越强。前瞻检验（2026-10-26）：5/10/20 日 Q5−Q1 超额 −0.451/−0.773/−0.918 pp，方向越长越负 ⇒ 不能当买入排序，正确用法是剔末档。点此排序'],
  ['weight', '权重', 'ch-wt', '权重 = 板块活跃市值 ÷ 大盘活跃市值（%）—— 该板块在全市场活跃市值里的权重；点此排序'],
  ['d', '权重变化', 'ch-dl', '权重变化 = 当前日权重 − 基准日权重（单位 pp=百分点，不是 %）—— 资金在板块间的相对迁移；点此排序'],
  ['amv_pct', '活跃涨跌', 'ch-ap', '活跃涨跌 = 活跃市值区间涨跌幅（%）；点此排序'],
  ['real_pct', '真实涨跌', 'ch-rl', '点此按真实涨跌排序'],
  ['main', '主力净流入', 'ch-mn', '主力动向（eltdx L2_AMO复刻，period累加，亿元）'],
  [null, '在榜', 'th-hits', '在榜 = 近 30 个交易日里，进入「当前周期 + 当前排序键」同侧榜（前10% / 后10%）的天数；悬停看逐日排名与在榜日（描边）。换周期或换排序，整条统计会按新口径重算'],
  [null, '', '', null],
];

export function el(tag, attrs, text) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null) continue;
      if (k === 'class') node.className = v;
      else if (k === 'style') node.style.cssText = v;
      else if (k === 'html') node.innerHTML = v;
      else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    }
  }
  if (text != null) node.textContent = text;
  return node;
}

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };
export const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ESC_MAP[c]);

export function seg(items, cur, onPick) {
  const box = el('div', { class: 'seg', role: 'tablist' });
  for (const it of items) {
    const on = it.v === cur;
    box.append(el('button', { type: 'button', class: 'seg-btn' + (on ? ' active' : ''), role: 'tab', 'aria-selected': String(on), onclick: () => onPick(it.v) }, it.t));
  }
  return box;
}

export const HM_CSS = `.sector-card-tip{--hm-b1:color-mix(in srgb,var(--up-solid) 55%,transparent);--hm-b2:color-mix(in srgb,var(--warn-solid) 40%,transparent);--hm-b3:color-mix(in srgb,var(--warn-solid) 24%,transparent);--hm-b4:color-mix(in srgb,var(--fg) 14%,transparent);--hm-b5:color-mix(in srgb,var(--down-solid) 20%,transparent);--hm-b6:color-mix(in srgb,var(--down-solid) 34%,transparent);--hm-fg-strong:color-mix(in srgb,white 92%,var(--fg))}`;
const HM_TH = [0.10, 0.22, 0.35, 0.55, 0.75];
const HM_BGS = ['var(--hm-b1)', 'var(--hm-b2)', 'var(--hm-b3)', 'var(--hm-b4)', 'var(--hm-b5)', 'var(--hm-b6)'];
export const HM_BG = (p) => { if (p == null || !isFinite(p)) return 'transparent'; const i = HM_TH.findIndex((t) => p <= t); return HM_BGS[i < 0 ? 5 : i]; };
export const HM_FG = (p) => (p == null || !isFinite(p) ? 'var(--dim)' : (p <= 0.22 ? 'var(--hm-fg-strong)' : 'var(--fg)'));

export function heatGrid(head, cells, foot) {
  const body = cells.map((c) => `<i class="hm-c${c.on ? ' on' : ''}" style="background:${HM_BG(c.p)};color:${HM_FG(c.p)}"><s>${c.ds}</s><b>${c.txt}</b></i>`).join('');
  return `<div class="hm-hd">${head}</div><div class="hm-grid">${body}</div><div class="hm-ft">${foot}</div>`;
}

export function hitMapHtml(h, sortKey, winN) {
  const n = h.nRank || 1;
  return heatGrid(
    `近 ${h.total} 交易日 · 在榜 <b>${h.hits}</b> 天 · ${winN}日${SORT_CN[sortKey] || sortKey}榜（周期改动后整条轨迹同步重算）`,
    h.cells.map((c) => ({ ds: c.ds, txt: c.rank ? String(c.rank) : '—', p: c.rank ? c.rank / n : null, on: c.on })),
    '格子=当日排名（左→右、上→下由早到晚）· 红=靠前 · 描边=在该侧榜内',
  );
}

export function scoreTip(rows) {
  if (!rows || !rows.length) return '暂无轨迹';
  const vs = rows.map((t) => Number(t[1]));
  return heatGrid(
    `近 ${rows.length} 交易日 · 迁移强度（0-100）`,
    rows.map((t, i) => ({ ds: String(t[0]).slice(5).replace('-', ''), txt: vs[i].toFixed(0), p: 1 - vs[i] / 100 })),
    `格子=当日迁移强度（左→右由上到下）· 红=高迁移 · 高迁移档前瞻更差 · 最低 ${Math.min(...vs).toFixed(1)} / 最高 ${Math.max(...vs).toFixed(1)}`,
  );
}

export function boardScoreTip(C, j, dayB, drillL1) {
  const rows = [];
  for (let k = 29; k >= 0; k--) {
    const di = dayB - k;
    if (di >= 0) { const m = C.scoreMapOf(di, drillL1); if (m && m.has(j)) rows.push([C.dates[di], m.get(j)]); }
  }
  return scoreTip(rows);
}

export function mvHtml(cur, prev) {
  if (cur == null) return '';
  if (prev == null) return '<span class="rank-mv up">NEW</span>';
  return prev > cur ? `<span class="rank-mv up">⬆${prev - cur}</span>` : (prev < cur ? `<span class="rank-mv dn">⬇${cur - prev}</span>` : '<span class="rank-mv flat">—</span>');
}

export function hitOf(hitDays, nRank, j, dates) {
  let hits = 0;
  const cells = hitDays.map((hd) => {
    const on = hd.set.has(j);
    if (on) hits++;
    return { ds: dates[hd.d] ? dates[hd.d].slice(5).replace('-', '') : String(hd.d), rank: hd.rk[j], on };
  }).reverse();
  return { hits, total: hitDays.length, cells, nRank };
}

export function collectHitDays(C, side, dayB, winN, drillL1) {
  const hitDays = [];
  for (let hd = dayB; hd >= Math.max(0, dayB - HIT_WIN + 1); hd--) {
    const hs = C.boardSets(hd, winN, drillL1);
    if (hs) hitDays.push({ d: hd, set: side === 'in' ? hs.inSet : hs.outSet, rk: C.rankMapBy(hd, winN, drillL1) });
  }
  return { hitDays, nRank: hitDays.length ? Object.values(hitDays[0].rk || {}).filter((v) => v != null).length : 0 };
}

function bindHoverTip(node, getHtml, tipShow, tipHide) {
  if (!tipShow) return;
  node.addEventListener('mouseenter', (ev) => { const h = getHtml(); if (h) tipShow(h, ev, false, true); });
  node.addEventListener('mousemove', (ev) => tipShow(null, ev, true));
  node.addEventListener('mouseleave', () => tipHide?.());
}

export function buildPanel(o) {
  const { side, title, C, state, flowMap, idxMode, onSort, onOpen, tipShow, tipHide } = o;
  const flowMeta = o.flowMeta || null, mainlineMap = o.mainlineMap || {};
  const rowsAll = Array.isArray(o.rowsAll) ? o.rowsAll : null, selCode = o.selCode || null, mlTableFilter = o.mlTableFilter || 'all';
  const inSide = side === 'in';
  const panel = el('div', { class: `panel ${inSide ? 'panel-in' : 'panel-out'} side-${idxMode ? 'idx' : side}` });

  const hd = el('div', { class: 'panel-hd' });
  hd.append(el('span', { class: `sw ${inSide ? 'sw-in' : 'sw-out'}` }), el('span', null, title));
  if (flowMeta && flowMeta.live) {
    const isClose = flowMeta.phase === 'post_close_transition';
    const tip = `真实涨跌已叠加当日${isClose ? '收盘定格行情' : '盘中实时行情'}${flowMeta.date ? `（${flowMeta.date}${flowMeta.asof ? ' ' + String(flowMeta.asof).slice(11, 16) : ''}）` : ''}；活跃涨跌仍为 AMV 口径`;
    hd.append(el('span', { class: 'sec-live-badge' + (isClose ? ' is-close' : ''), title: tip }, isClose ? '涨跌收盘实时' : '涨跌实时'));
  }

  const colHd = el('div', { class: 'col-hd' });
  for (const [k, t, cls, tip] of COLS) {
    if (!k) { colHd.append(el('span', { class: 'th ' + cls, title: tip }, t)); continue; }
    const on = state.sortKey === k;
    const colTip = (k === 'real_pct' && flowMeta?.live) ? `${tip}（当前展示当日${flowMeta.phase === 'post_close_transition' ? '收盘实时' : '实时'}涨跌）` : tip;
    const b = el('button', { type: 'button', class: `th ${cls}${on ? ' on' : ''}`, 'data-k': k, title: colTip, onclick: () => onSort(k) });
    b.append(document.createTextNode(t));
    if (on) b.append(el('i', { class: 'arr' }));
    colHd.append(b);
  }
  panel.append(hd, colHd);

  const list = el('ol', { class: 'list', 'data-side': side }), lists = C.computeBoardLists(state.dayB);
  let rows = rowsAll || (inSide ? lists.topIn : lists.topOut);
  let exits = rowsAll ? [] : (inSide ? lists.exitsIn : lists.exitsOut);
  const nBefore = rows.length;
  if (!idxMode && mlTableFilter !== 'all') {
    const pass = (r) => {
      const bk = mainlineMap[r.code]?.badge_key;
      if (mlTableFilter === 'active') return bk === 'accel' || bk === 'pullback' || bk === 'watch';
      if (mlTableFilter === 'no_broken') return bk !== 'broken';
      return true;
    };
    rows = rows.filter(pass); exits = exits.filter(pass);
  }
  if (!rows.length && !exits.length) {
    const label = mlTableFilter === 'active' ? '仅主线' : (mlTableFilter === 'no_broken' ? '剔走坏' : '');
    list.append(el('li', { class: 'rb-empty' }, label ? `当前筛选（${label}）下无板块（筛选前 ${nBefore} 个）` : (lists.warmup ? `该日历史不足 ${state.winN}天（窗口未填满）` : '该窗口无有效板块')));
    panel.append(list);
    return panel;
  }

  const { hitDays, nRank } = idxMode ? { hitDays: [], nRank: 0 } : collectHitDays(C, inSide ? 'in' : 'out', state.dayB, state.winN, state.drillL1);
  const addRow = (r, i, isExit) => {
    const li = el('li', { class: 'row' + (isExit ? ' is-exit' : '') + (selCode && r.code === selCode ? ' sel' : '') });
    li.dataset.code = r.code; li.dataset.j = String(r.j);
    const row = el('button', { type: 'button', class: 'row-hd', 'aria-expanded': 'false', onclick: () => (idxMode && o.onSelect ? o.onSelect(r.code, r.name) : onOpen(r.code, r.name)) });
    const fm = flowMap[r.code] || {}, nm = el('span', { class: 'nm' });
    if (fm.bull != null) nm.append(el('span', { class: 'dk ' + (fm.bull ? 'bull' : 'bear'), title: fm.bull ? '双轨确认多头（AMV 站上 MA10 / 共振或二次确认）' : '双轨确认空头（AMV 跌破 MA10 / 共振或二次确认）' }, fm.bull ? '多' : '空'));
    const nmT = el('span', { class: 'nm-t', title: idxMode ? `${r.code} · 点击开详情卡` : r.code }, r.name || r.code);
    if (idxMode) { nmT.style.cursor = 'pointer'; nmT.addEventListener('click', (ev) => { ev.stopPropagation(); onOpen(r.code, r.name); }); }
    nm.append(nmT);
    if (!idxMode) { const mlEl = mlBadgeEl(mainlineMap[r.code]); if (mlEl) nm.append(mlEl); }

    const st = el('span', { class: 'streak' }), bd = el('span', { class: 'badge' });
    if (!isExit && !r.noBadge) {
      if (r.streak >= 2) { st.textContent = '连' + r.streak; st.classList.add('on'); if (r.streak >= 3) st.classList.add('hot'); }
      else if (r.isReentry) { bd.textContent = '重入'; bd.classList.add('is-re'); }
      else if (r.isNew) { bd.textContent = 'NEW'; bd.classList.add('is-new'); }
    }
    nm.append(st, bd);

    const scEl = el('span', { class: 'score' + (r.score == null ? ' fl' : (r.score >= 70 ? ' hot' : (r.score <= 30 ? ' cold' : ''))), title: SCORE_TIP }, r.score == null ? '—' : String(r.score));
    if (!idxMode) bindHoverTip(scEl, () => boardScoreTip(C, r.j, state.dayB, state.drillL1), tipShow, tipHide);
    const ap = fm.amv_pct ?? null, rp = fm.real_pct ?? null, mn = fm.main;
    const h = hitOf(hitDays, nRank, r.j, C.dates);
    const htEl = el('span', { class: 'hits' + (h.hits >= 15 ? ' hot' : (h.hits >= 8 ? ' warm' : '')) }, h.total ? `${h.hits}/${h.total}` : '—');
    bindHoverTip(htEl, () => hitMapHtml(h, state.sortKey, state.winN), tipShow, tipHide);

    row.append(
      el('span', { class: 'mv', html: isExit ? '' : mvHtml(r.rank, r.rankPrev) }),
      el('span', { class: 'rk' }, isExit ? '退出' : String(i + 1)),
      nm, scEl,
      el('span', { class: 'weight' }, fmtPct(r.weight)),
      el('span', { class: 'delta ' + (isExit ? 'flat' : clsNum(r.d)) }, fmtPp(r.d)),
      el('span', { class: 'amvp ' + clsNum(ap) }, fmtPctNum(ap)),
      el('span', { class: 'realp ' + clsNum(rp) }, fmtPctNum(rp)),
      el('span', { class: 'mainp ' + (mn == null ? 'flat' : (mn > 0 ? 'flow-pos' : (mn < 0 ? 'flow-neg' : 'flat'))), title: `主力动向（L2_AMO复刻，${state.winN}日累加，${fm.main_days || 0}日有效，亿元）` }, mn == null ? '—' : `${mn > 0 ? '+' : ''}${(mn / 10000).toFixed(2)}亿`),
      htEl, el('span', { class: 'chev' }, '›'),
    );
    li.append(row, el('div', { class: 'row-body' }));
    return li;
  };
  rows.forEach((r, i) => list.append(addRow(r, i, false)));
  exits.forEach((r) => list.append(addRow(r, 0, true)));
  panel.append(list);
  return panel;
}

export const fmtPct = (v) => (v == null ? '—' : (v / 1e6 * 100).toFixed(2) + '%');
export const fmtPp = (v) => (v == null ? '—' : (v / 1e6 * 100 >= 0 ? '+' : '') + (v / 1e6 * 100).toFixed(2));
export const fmtAmt = (v) => (v == null ? '—' : (v / 10).toFixed(1));
export const fmtPctNum = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%');
export const clsNum = (v) => (v == null ? 'flat' : (v > 0 ? 'pos' : (v < 0 ? 'neg' : 'flat')));

export function renderDirectory(host, l1s, drillL1, onPick) {
  host.innerHTML = l1s.map((n) => `<button class="chip${drillL1 === n ? ' on' : ''}" data-l1="${esc(n)}">${esc(n)}</button>`).join('') + `<button class="chip${drillL1 ? '' : ' on'}" data-l1="">全部</button>`;
  host.querySelectorAll('.chip').forEach((b) => b.addEventListener('click', () => onPick(b.dataset.l1 || null)));
}

export const nextSort = (cur, dir, key) => ({ key, dir: cur === key ? -dir : -1 });
export { LEVEL_NAME };
