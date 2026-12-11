/**
 * K线 v2 · v6 个股体检抽屉与画布内联胶囊（消费 /api/p/score/hints_map）。
 * 纯 ESM，Node 可导入；零裸色值，404 静默自禁用，非 A 股个股优雅隐藏/空态。
 */

import { isStockCode } from './store.js?v=0.9.68';

const SCOPE_DRAWER = 'drawer_score';
const SCOPE_HUD = 'hud_score';
const WAVE_META = Object.freeze({
  1: Object.freeze({ cls: 'good', txt: '1波建仓', desc: '第1波·建仓' }),
  2: Object.freeze({ cls: 'core', txt: '2波鱼身', desc: '第2波·拉升鱼身' }),
  3: Object.freeze({ cls: 'warn', txt: '3波鱼尾', desc: '第3波·冲刺鱼尾' }),
});
const PINCH_META = Object.freeze({
  core: Object.freeze({ cls: 'core', txt: '核心' }),
  head: Object.freeze({ cls: 'warn', txt: '冲刺防A杀' }),
  tail: Object.freeze({ cls: 'mut', txt: '板块后排' }),
  red: Object.freeze({ cls: 'bad', txt: '硬排雷红灯' }),
});
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']);
const STRAT_LABELS = Object.freeze([['B1', 'B1'], ['B2', 'B2'], ['BRICK', '砖形'], ['B3', 'B3'], ['NEEDLE', '单针'], ['F14_LEFT', '底背离']]);

let disabledBy404 = false;
const hudSeqMap = typeof WeakMap === 'function' ? new WeakMap() : null;

const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const fmt1 = (v) => (isNum(v) ? Number(v).toFixed(1) : '');
function addEl(doc, parent, tag, cls, text) {
  const el = doc.createElement(tag);
  if (cls) el.className = cls;
  if (text != null) el.textContent = String(text);
  parent.appendChild(el);
  return el;
}

function resolveCleanCap(hit, card, rawRes) {
  const explicit = rawRes && (rawRes.cleanCap || rawRes.clean_cap);
  if (Array.isArray(explicit) && isNum(explicit[0])) {
    return { score: Number(explicit[0]).toFixed(1), grade: String(explicit[1] || '').trim().toUpperCase() };
  }
  const v6 = card && card.v6;
  if (v6 && isNum(v6.score_clean_v6) && hit && isNum(hit[5]) && Math.round(Number(v6.score_clean_v6) * 10) < Math.round(Number(hit[5]) * 10)) {
    return { score: Number(v6.score_clean_v6).toFixed(1), grade: String(v6.grade_clean_v6 || hit[6] || '').trim().toUpperCase() };
  }
  return null;
}

export function buildScoreModel(code, res) {
  const hit = res && Array.isArray(res.hit) ? res.hit : null;
  if (!hit) return null;
  const card = (res.card && typeof res.card === 'object') ? res.card : {};
  const score = fmt1(hit[5]) || '—';
  const grade = hit[6] ? String(hit[6]).trim().toUpperCase() : '';
  const rank = isNum(card.rank) ? Number(card.rank) : null;
  const sectorName = String(card.sector_name || '').trim();
  const mgRaw = String(card.mainline_grade || '').trim();
  const mainlineBadge = mgRaw ? (mgRaw.endsWith('主线') ? mgRaw : (mgRaw + '主线')) : '';
  const secScore = fmt1(hit[7]);
  const secRank = isNum(hit[8]) ? Number(hit[8]) : null;
  const pinchKey = hit[9] ? String(hit[9]).trim() : '';
  const pinch = Object.prototype.hasOwnProperty.call(PINCH_META, pinchKey) ? PINCH_META[pinchKey] : null;
  const waveNum = Number(hit[1] || 0);
  const wave = (waveNum >= 1 && waveNum <= 3) ? WAVE_META[waveNum] : null;

  const badAlerts = []; const warnAlerts = [];
  (Array.isArray(hit[2]) ? hit[2] : []).forEach((a) => {
    if (!Array.isArray(a) || !a[1]) return;
    const lbl = String(a[1]).trim();
    if (lbl) (a[0] === 'bad' ? badAlerts : warnAlerts).push(lbl);
  });
  const hasBad = badAlerts.length > 0;
  const tags = [];
  badAlerts.forEach((txt) => tags.push({ cls: 'bad', txt }));
  warnAlerts.forEach((txt) => tags.push({ cls: 'warn', txt }));
  if (wave) tags.push({ cls: wave.cls, txt: wave.txt });
  if (!hasBad) {
    (Array.isArray(hit[3]) ? hit[3] : []).forEach((h) => {
      const txt = String(h || '').trim();
      if (txt) tags.push({ cls: CORE_HIGHLIGHTS.has(txt) ? 'core' : 'good', txt });
    });
  }
  if (!tags.length) tags.push({ cls: 'mut', txt: '平稳观察' });

  const ss = (card.strat_scores && typeof card.strat_scores === 'object') ? card.strat_scores : {};
  const strats = STRAT_LABELS.map(([key, label]) => {
    const val = isNum(ss[key]) ? Number(ss[key]) : null;
    return { key, label, num: val, text: val === null ? '—' : val.toFixed(1) };
  });
  const asofRaw = String(res.asof || '').trim();
  return {
    code: String(code || '').trim().toUpperCase(),
    score, grade, rank, sectorName, mainlineBadge, secScore, secRank, pinch, wave,
    hasBad, badAlerts, tags, strats,
    cleanCap: resolveCleanCap(hit, card, res),
    coolRem: card.v6 && isNum(card.v6.p02_s1_cool_rem) ? Number(card.v6.p02_s1_cool_rem) : 0,
    detail: hit[4] ? String(hit[4]).trim() : '',
    gradeReason: card.grade_reason ? String(card.grade_reason).trim() : '',
    asofRaw, asofShort: /^\d{4}-\d{2}-\d{2}$/.test(asofRaw) ? asofRaw.slice(5) : asofRaw,
  };
}

function fetchScoreSafe(code, dataCache, opts) {
  const c = String(code || '').trim().toUpperCase();
  if (disabledBy404 || !c || !isStockCode(c) || !dataCache || typeof dataCache.getScore !== 'function') {
    return Promise.resolve(null);
  }
  return dataCache.getScore(c, opts).catch((err) => {
    if (err && Number(err.status) === 404) disabledBy404 = true;
    return null;
  });
}

export function renderHudScoreChip(containerEl, code, dataCache, onClickOpen) {
  if (typeof document === 'undefined' || !containerEl) return Promise.resolve(null);
  const doc = containerEl.ownerDocument || document;
  const c = String(code || '').trim().toUpperCase();
  const nextSeq = hudSeqMap ? ((hudSeqMap.get(containerEl) || 0) + 1) : 1;
  if (hudSeqMap) hudSeqMap.set(containerEl, nextSeq);
  const hide = () => { containerEl.hidden = true; containerEl.textContent = ''; };
  if (disabledBy404 || !c || !isStockCode(c)) { hide(); return Promise.resolve(null); }

  return fetchScoreSafe(c, dataCache, { scope: SCOPE_HUD }).then((res) => {
    if (hudSeqMap && hudSeqMap.get(containerEl) !== nextSeq) return null;
    const m = buildScoreModel(c, res);
    if (!m) { hide(); return null; }

    const isSelf = containerEl.classList && containerEl.classList.contains('klv2-hud-score');
    containerEl.textContent = '';
    const chip = isSelf ? containerEl : addEl(doc, containerEl, 'button', 'klv2-hud-score');
    if (!isSelf) chip.type = 'button';
    chip.title = '点击展开右侧 v6 体检详情';
    chip.onclick = (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); if (typeof onClickOpen === 'function') onClickOpen(); };

    addEl(doc, chip, 'span', 'klv2-hud-k', 'v6');
    addEl(doc, chip, 'span', 'klv2-hud-v', m.score);
    if (m.grade) addEl(doc, chip, 'span', 'klv2-grade g-' + m.grade, m.grade);
    if (m.hasBad) {
      addEl(doc, chip, 'span', 'klv2-tag bad', m.badAlerts[0] || '硬排雷红灯');
    } else {
      const secTxt = m.sectorName ? (m.sectorName + (m.secRank != null ? ('#' + m.secRank) : '')) : '';
      if (secTxt) { addEl(doc, chip, 'span', 'klv2-hud-k', '·'); addEl(doc, chip, 'span', '', secTxt); }
      if (m.wave) addEl(doc, chip, 'span', 'klv2-tag ' + m.wave.cls, m.wave.txt);
      else if (m.tags[0] && m.tags[0].cls !== 'mut') addEl(doc, chip, 'span', 'klv2-tag ' + m.tags[0].cls, m.tags[0].txt);
    }
    containerEl.hidden = false;
    return m;
  });
}

function renderScoreBody(doc, containerEl, m) {
  containerEl.textContent = '';
  const hero = addEl(doc, containerEl, 'div', 'klv2-sc-hero' + (m.hasBad ? ' is-bad' : ''));
  const top = addEl(doc, hero, 'div', 'klv2-rsec-hd');
  const left = addEl(doc, top, 'span', 'klv2-hgrp');
  addEl(doc, left, 'span', 'klv2-sc-val', m.score);
  if (m.grade) addEl(doc, left, 'span', 'klv2-grade g-' + m.grade, m.grade + '级');
  if (m.rank != null) addEl(doc, left, 'span', 'klv2-rk', '全A #' + m.rank);
  if (m.asofShort) addEl(doc, top, 'span', 'klv2-rk', m.asofShort + '收盘');
  if (m.cleanCap) {
    const capWrap = addEl(doc, hero, 'div', 'klv2-sc-tags');
    addEl(doc, capWrap, 'span', 'klv2-tag warn', '精纯软封顶 ' + m.cleanCap.score + (m.cleanCap.grade ? (' ' + m.cleanCap.grade) : ''));
  }

  if (m.sectorName || m.secScore || m.secRank != null || m.pinch) {
    const sec = addEl(doc, containerEl, 'div', 'klv2-rsec');
    const hd = addEl(doc, sec, 'div', 'klv2-rsec-hd');
    addEl(doc, hd, 'span', '', '板块定位');
    if (m.pinch) addEl(doc, hd, 'span', 'klv2-tag ' + m.pinch.cls, m.pinch.txt);
    const kvs = addEl(doc, sec, 'div', 'klv2-rkvs');
    [
      ['板块', m.sectorName ? (m.sectorName + (m.mainlineBadge ? ' · ' + m.mainlineBadge : '')) : '—'],
      ['排名', m.secRank != null ? ('#' + m.secRank) : '—'],
      ['核心分', m.secScore || '—'],
      ['波段', m.wave ? m.wave.desc : '—'],
    ].forEach(([k, v]) => {
      const row = addEl(doc, kvs, 'div', 'klv2-rkv');
      addEl(doc, row, 'span', 'klv2-rk', k); addEl(doc, row, 'span', 'klv2-rv', v);
    });
  }

  const tagSec = addEl(doc, containerEl, 'div', 'klv2-rsec');
  addEl(doc, tagSec, 'div', 'klv2-rsec-hd', '排雷与亮点');
  const tagBox = addEl(doc, tagSec, 'div', 'klv2-sc-tags');
  m.tags.forEach((t) => addEl(doc, tagBox, 'span', 'klv2-tag ' + t.cls, t.txt));
  if (m.coolRem > 0) addEl(doc, tagBox, 'span', 'klv2-tag warn', '冷却期剩 ' + m.coolRem + ' 天');

  const stSec = addEl(doc, containerEl, 'div', 'klv2-rsec');
  addEl(doc, stSec, 'div', 'klv2-rsec-hd', '6 战法专属分');
  const grid = addEl(doc, stSec, 'div', 'klv2-sc-strats');
  m.strats.forEach((s) => {
    const cell = addEl(doc, grid, 'div', 'klv2-sc-strat');
    addEl(doc, cell, 'span', 'klv2-rk', s.label);
    addEl(doc, cell, 'span', s.num != null && s.num >= 80 ? 'klv2-rv is-up' : 'klv2-rv', s.text);
  });

  const sumSec = addEl(doc, containerEl, 'div', 'klv2-rsec');
  addEl(doc, sumSec, 'div', 'klv2-rsec-hd', '大白话摘要');
  if (m.detail) addEl(doc, sumSec, 'div', 'klv2-sc-reason', m.detail);
  if (m.gradeReason && (!m.detail || m.detail.indexOf(m.gradeReason) < 0)) {
    addEl(doc, sumSec, 'div', 'klv2-sc-reason', '评级依据：' + m.gradeReason);
  }
  if (!m.detail && !m.gradeReason) addEl(doc, sumSec, 'div', 'klv2-empty', '暂无文字说明');
  addEl(doc, sumSec, 'div', 'klv2-rk', '口径：' + (m.asofRaw || '—') + ' 收盘日频（盘中不更新）');
}

export function mountScoreDrawer(containerEl, store, dataCache) {
  if (typeof document === 'undefined' || !containerEl) {
    return { refresh: () => Promise.resolve(null), unmount: () => {} };
  }
  const doc = containerEl.ownerDocument || document;
  let seq = 0; let lastKey = ''; let unmounted = false;
  const isActive = () => { const s = store && store.get ? store.get() : null; return !!(s && s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'score'); };
  const currentCode = () => { const s = store && store.get ? store.get() : null; return s && s.code ? String(s.code).trim().toUpperCase() : ''; };
  const showMsg = (txt) => { containerEl.textContent = ''; addEl(doc, containerEl, 'div', 'klv2-empty', txt); };

  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    const code = currentCode();
    if (!code) { lastKey = ''; showMsg('未选择标的'); return Promise.resolve(null); }
    if (!isStockCode(code)) { lastKey = code; showMsg('非 A 股个股（ETF / 指数 / 板块）暂无 v6 体检'); return Promise.resolve(null); }
    if (disabledBy404) { showMsg('v6 体检服务未启用'); return Promise.resolve(null); }
    if (!force && lastKey === code && containerEl.querySelector('.klv2-sc-hero')) return Promise.resolve(null);
    if (lastKey !== code) showMsg('加载 v6 体检…');
    const my = ++seq;
    return fetchScoreSafe(code, dataCache, { force: !!force, scope: SCOPE_DRAWER }).then((res) => {
      if (unmounted || my !== seq || !isActive() || currentCode() !== code) return null;
      if (disabledBy404) { showMsg('v6 体检服务未启用'); return null; }
      const m = buildScoreModel(code, res);
      if (!m) { lastKey = ''; showMsg('暂无该票 v6 体检数据'); return null; }
      lastKey = code;
      renderScoreBody(doc, containerEl, m);
      return m;
    });
  }

  const unsub = (store && store.on) ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], () => {
    if (!isActive()) { if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE_DRAWER); return; }
    load(false);
  }) : () => {};
  load(false);

  return {
    refresh: (force) => load(!!force),
    unmount() {
      if (unmounted) return;
      unmounted = true; seq += 1; unsub();
      if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE_DRAWER);
    },
  };
}
