/**
 * K线 v2 · v6 个股体检抽屉与画布内联胶囊（消费 /api/p/score/hints_map，纯 ESM，零裸色值）。
 */
import { isStockCode } from './store.js?v=0.9.72';
import { mountDnaSection } from './dna_section.js?v=0.9.72';
import { mountPcSection } from './pc_section.js?v=0.9.72';

const SCOPE_DRAWER = 'drawer_score', SCOPE_HUD = 'hud_score';
const WAVE_META = Object.freeze({ 1: { cls: 'good', txt: '1波建仓', desc: '第1波·建仓' }, 2: { cls: 'core', txt: '2波鱼身', desc: '第2波·拉升鱼身' }, 3: { cls: 'warn', txt: '3波鱼尾', desc: '第3波·冲刺鱼尾' } });
const PINCH_META = Object.freeze({ core: { cls: 'core', txt: '核心' }, head: { cls: 'warn', txt: '冲刺防A杀' }, tail: { cls: 'mut', txt: '板块后排' }, red: { cls: 'bad', txt: '硬排雷红灯' } });
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']);
const STRAT_LABELS = Object.freeze([['B1', 'B1'], ['B2', 'B2'], ['BRICK', '砖形'], ['B3', 'B3'], ['NEEDLE', '单针'], ['F14_LEFT', '底背离']]);
const ML_RANK = Object.freeze({ S: 4, A: 3, B: 2, C: 1, D: 0 }), ML_ACTIVE = new Set(['S', 'A', 'B']);
const SR250_SRC = Object.freeze({ yellow: '黄线压制', npeak250: '250日前高', cyq_peak: '筹码密集峰' });
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };

let disabledBy404 = false;
const hudSeqMap = typeof WeakMap === 'function' ? new WeakMap() : null;

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ESC_MAP[c]);
const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const toNum = (v) => (isNum(v) ? Number(v) : null);
const fmt1 = (v) => (isNum(v) ? Number(v).toFixed(1) : '');
const normMlGrade = (raw) => { const s = String(raw || '').trim().toUpperCase(); return !s ? '' : (Object.prototype.hasOwnProperty.call(ML_RANK, s[0]) ? s[0] : s); };
const fmtMlBadge = (raw) => {
  const s = String(raw || '').trim();
  if (!s || s.endsWith('主线') || s.endsWith('走坏')) return s;
  const g = s.toUpperCase();
  return ML_ACTIVE.has(g) ? `${g}主线` : (g === 'C' ? 'C走坏' : (g === 'D' ? '' : `${s}主线`));
};
const mlToneCls = (g) => ((g === 'S' || g === 'A') ? 'core' : (g === 'B' ? 'good' : (g === 'C' ? 'warn' : 'mut')));
const addEl = (doc, parent, tag, cls, text) => { const el = doc.createElement(tag); if (cls) el.className = cls; if (text != null) el.textContent = String(text); parent.appendChild(el); return el; };

function resolveCleanCap(hit, card, rawRes) {
  const exp = rawRes?.cleanCap || rawRes?.clean_cap;
  if (Array.isArray(exp) && isNum(exp[0])) return { score: Number(exp[0]).toFixed(1), grade: String(exp[1] || '').trim().toUpperCase() };
  const v6 = card?.v6;
  if (v6 && isNum(v6.score_clean_v6) && hit && isNum(hit[5]) && Math.round(Number(v6.score_clean_v6) * 10) < Math.round(Number(hit[5]) * 10)) {
    return { score: Number(v6.score_clean_v6).toFixed(1), grade: String(v6.grade_clean_v6 || hit[6] || '').trim().toUpperCase() };
  }
  return null;
}

export function buildScoreModel(code, res) {
  const hit = Array.isArray(res?.hit) ? res.hit : null;
  if (!hit) return null;
  const card = (res.card && typeof res.card === 'object') ? res.card : {};
  const sectorCode = String(card.sector_code || '').trim(), sectorName = String(card.sector_name || '').trim();
  const rawSecGrade = card.sector_mainline_grade !== undefined ? card.sector_mainline_grade : card.mainline_grade;
  const sectorMainlineGrade = normMlGrade(rawSecGrade), mainlineBadge = fmtMlBadge(rawSecGrade);
  const bestCode = String(card.best_mainline_code || '').trim(), bestName = String(card.best_mainline_name || '').trim();
  const bestGrade = normMlGrade(card.best_mainline_grade), bestLabel = String(card.best_mainline_label || '').trim(), bestBadge = fmtMlBadge(bestGrade);
  const isDiffSector = (bestCode && sectorCode) ? (bestCode !== sectorCode) : Boolean(bestName && bestName !== sectorName);
  const assocMainline = (isDiffSector && bestName && ML_ACTIVE.has(bestGrade) && (ML_RANK[bestGrade] ?? 0) > (ML_RANK[sectorMainlineGrade] ?? 0))
    ? { code: bestCode, name: bestName, grade: bestGrade, label: bestLabel, badge: bestBadge, text: `${bestName} · ${bestBadge}`, chipText: `${bestName}·${bestBadge}`, cls: mlToneCls(bestGrade) } : null;

  const pinchKey = hit[9] ? String(hit[9]).trim() : '', waveNum = Number(hit[1] || 0), wave = (waveNum >= 1 && waveNum <= 3) ? WAVE_META[waveNum] : null;
  const badAlerts = [], warnAlerts = [];
  (Array.isArray(hit[2]) ? hit[2] : []).forEach((a) => { const lbl = Array.isArray(a) && a[1] ? String(a[1]).trim() : ''; if (lbl) (a[0] === 'bad' ? badAlerts : warnAlerts).push(lbl); });
  const hasBad = badAlerts.length > 0 || pinchKey === 'red';
  const tags = [...badAlerts.map((txt) => ({ cls: 'bad', txt })), ...warnAlerts.map((txt) => ({ cls: 'warn', txt }))];
  if (wave) tags.push({ cls: wave.cls, txt: wave.txt });
  if (!hasBad) (Array.isArray(hit[3]) ? hit[3] : []).forEach((h) => { const txt = String(h || '').trim(); if (txt) tags.push({ cls: CORE_HIGHLIGHTS.has(txt) ? 'core' : 'good', txt }); });
  if (!tags.length) tags.push({ cls: 'mut', txt: '平稳观察' });

  const ss = (card.strat_scores && typeof card.strat_scores === 'object') ? card.strat_scores : {};
  const asofRaw = String(res.asof || '').trim(), v7Raw = (card.ortho_v7 && typeof card.ortho_v7 === 'object') ? card.ortho_v7 : null;
  return {
    code: String(code || '').trim().toUpperCase(), score: fmt1(hit[5]) || '—', grade: hit[6] ? String(hit[6]).trim().toUpperCase() : '',
    rank: toNum(card.rank), orthoV7: (v7Raw && isNum(v7Raw.score)) ? { score: Number(v7Raw.score).toFixed(1), grade: String(v7Raw.grade || '').trim().toUpperCase() } : null,
    sectorCode, sectorName, sectorMainlineGrade, sectorMainlineLabel: String(card.sector_mainline_label || '').trim(),
    mainlineBadge, mainlineTone: mlToneCls(sectorMainlineGrade), assocMainline,
    bestHint: (isDiffSector && bestName && bestBadge) ? `${bestName}·${bestBadge}` : '',
    mainlineVer: String(card.mainline_ver || '').trim(), secScore: fmt1(hit[7]), secRank: toNum(hit[8]),
    pinch: Object.prototype.hasOwnProperty.call(PINCH_META, pinchKey) ? PINCH_META[pinchKey] : null,
    wave, hasBad, badAlerts, tags,
    strats: STRAT_LABELS.map(([key, label]) => { const val = toNum(ss[key]); return { key, label, num: val, text: val === null ? '—' : val.toFixed(1) }; }),
    brokenCNames: Array.isArray(card.broken_c_names) ? card.broken_c_names.filter(Boolean).map(String) : [],
    leftSideHigh: !!card.left_side_high_score,
    sr250: { flip: !!card.support_flip_hold, flipPx: toNum(card.flipped_support), win: toNum(card.cyq_winner), poc: toNum(card.cyq_poc), dOver: toNum(card.sr250_d_overhead), overSrc: String(card.sr250_overhead_src || '').trim() },
    cleanCap: resolveCleanCap(hit, card, res), coolRem: isNum(card.v6?.p02_s1_cool_rem) ? Number(card.v6.p02_s1_cool_rem) : 0,
    detail: hit[4] ? String(hit[4]).trim() : '', gradeReason: card.grade_reason ? String(card.grade_reason).trim() : '',
    asofRaw, asofShort: /^\d{4}-\d{2}-\d{2}$/.test(asofRaw) ? asofRaw.slice(5) : asofRaw,
  };
}

function fetchScoreSafe(code, dataCache, opts) {
  const c = String(code || '').trim().toUpperCase();
  if (disabledBy404 || !c || !isStockCode(c) || typeof dataCache?.getScore !== 'function') return Promise.resolve(null);
  return dataCache.getScore(c, opts).catch((err) => { if (err && Number(err.status) === 404) disabledBy404 = true; return null; });
}

export function renderHudScoreChip(containerEl, code, dataCache, onClickOpen) {
  if (typeof document === 'undefined' || !containerEl) return Promise.resolve(null);
  const doc = containerEl.ownerDocument || document, c = String(code || '').trim().toUpperCase();
  const nextSeq = hudSeqMap ? ((hudSeqMap.get(containerEl) || 0) + 1) : 1;
  if (hudSeqMap) hudSeqMap.set(containerEl, nextSeq);
  const hide = () => { containerEl.hidden = true; containerEl.textContent = ''; };
  if (disabledBy404 || !c || !isStockCode(c)) { hide(); return Promise.resolve(null); }

  return fetchScoreSafe(c, dataCache, { scope: SCOPE_HUD }).then((res) => {
    if (hudSeqMap && hudSeqMap.get(containerEl) !== nextSeq) return null;
    const m = buildScoreModel(c, res);
    if (!m) { hide(); return null; }
    const isSelf = containerEl.classList?.contains('klv2-hud-score');
    containerEl.textContent = '';
    const chip = isSelf ? containerEl : addEl(doc, containerEl, 'button', 'klv2-hud-score');
    if (!isSelf) chip.type = 'button';
    chip.title = '点击展开右侧 v6 体检详情';
    chip.onclick = (ev) => { ev?.stopPropagation?.(); onClickOpen?.(); };
    const pill = m.hasBad ? ['bad', m.badAlerts[0] || '硬排雷红灯'] : m.wave ? [m.wave.cls, m.wave.txt] : (m.tags[0]?.cls !== 'mut' && m.tags[0] ? [m.tags[0].cls, m.tags[0].txt] : null);
    chip.innerHTML = `<span class="klv2-hud-k">v6</span><span class="klv2-hud-v">${esc(m.score)}</span>${m.grade ? `<span class="klv2-grade g-${esc(m.grade)}">${esc(m.grade)}</span>` : ''}${pill ? `<span class="klv2-tag ${esc(pill[0])}">${esc(pill[1])}</span>` : ''}`;
    containerEl.hidden = false;
    return m;
  });
}

export function renderScoreBody(doc, containerEl, m) {
  const sp = [];
  if (m.sr250?.flip) sp.push(`顶底互换回踩支撑${m.sr250.flipPx != null ? ` ${m.sr250.flipPx.toFixed(2)}` : ''}`);
  if (m.sr250?.overSrc && m.sr250.dOver != null && m.sr250.dOver < 0.30) sp.push(`上方${SR250_SRC[m.sr250.overSrc] || m.sr250.overSrc} +${(m.sr250.dOver * 100).toFixed(1)}%`);
  if (m.sr250?.win != null) sp.push(`获利盘${Math.round(m.sr250.win * 100)}%`);

  const heroHtml = `<div class="klv2-sc-hero${m.hasBad ? ' is-bad' : ''}"><div class="klv2-rsec-hd"><span class="klv2-hgrp"><span class="klv2-sc-val">${esc(m.score)}</span>${m.grade ? `<span class="klv2-grade g-${esc(m.grade)}">${esc(m.grade)}级</span>` : ''}${m.rank != null ? `<span class="klv2-rk">全A #${m.rank}</span>` : ''}</span>${m.asofShort ? `<span class="klv2-rk">${esc(m.asofShort)}收盘</span>` : ''}</div>`
    + (m.cleanCap ? `<div class="klv2-sc-tags"><span class="klv2-tag warn">精纯软封顶 ${esc(m.cleanCap.score + (m.cleanCap.grade ? ` ${m.cleanCap.grade}` : ''))}</span></div>` : '')
    + (m.leftSideHigh ? '<div class="klv2-sc-tags"><span class="klv2-tag warn">左侧超跌限B（趋势全空，保留连续分排序）</span></div>' : '')
    + (sp.length ? `<div class="klv2-rk">250日结构: ${esc(sp.join(' · '))}</div>` : '')
    + (m.orthoV7 ? `<div class="klv2-rk">v7分市值影子: ${esc(m.orthoV7.score + (m.orthoV7.grade ? ` (${m.orthoV7.grade})` : ''))} · 多头/分市值AMV/冷静（仅对照）</div>` : '') + '</div>';

  const secRow = (lb, val, code, name, tip, wide = false) => `<div class="klv2-rkv${wide ? ' is-wide' : ''}"><span class="klv2-rk">${lb}</span>${code && val !== '—' ? `<button type="button" class="klv2-rv-btn" data-sc-sec="${esc(code)}" data-sc-name="${esc(name || code)}"${tip ? ` title="${esc(tip)}"` : ''}>${esc(val)}</button>` : `<span class="klv2-rv"${tip ? ` title="${esc(tip)}"` : ''}>${esc(val)}</span>`}</div>`;
  let sectorHtml = '';
  if (m.sectorName || m.assocMainline || m.secScore || m.secRank != null || m.pinch) {
    const secVal = m.sectorName ? (m.sectorName + (m.mainlineBadge ? ` · ${m.mainlineBadge}` : '')) : '—';
    const secTip = [m.sectorName ? `${m.sectorName}${m.mainlineBadge ? ` · ${m.mainlineBadge}` : '（非主线）'}${m.sectorMainlineLabel ? `（${m.sectorMainlineLabel}）` : ''}` : '', m.mainlineVer ? `${m.mainlineVer}主线口径` : '', m.sectorCode ? '点击查看板块详情' : ''].filter(Boolean).join(' · ');
    const am = m.assocMainline, aTip = am ? [`最强关联主线：${am.text}${am.label ? `（${am.label}）` : ''}`, m.mainlineVer ? `${m.mainlineVer}主线口径` : '', am.code ? '点击查看板块详情' : ''].filter(Boolean).join(' · ') : '';
    sectorHtml = `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>板块定位</span>${m.pinch ? `<span class="klv2-tag ${m.pinch.cls}">${esc(m.pinch.txt)}</span>` : ''}</div><div class="klv2-rkvs">`
      + secRow('板块', secVal, m.sectorName ? m.sectorCode : '', m.sectorName, secTip)
      + secRow('排名', m.secRank != null ? `#${m.secRank}` : '—', '', '', '') + secRow('核心分', m.secScore || '—', '', '', '') + secRow('波段', m.wave ? m.wave.desc : '—', '', '', '')
      + (am ? secRow('关联主线', am.text, am.code, am.name, aTip, true) : '') + '</div></div>';
  }

  const tagsHtml = `<div class="klv2-rsec"><div class="klv2-rsec-hd">排雷与亮点</div><div class="klv2-sc-tags">${m.tags.map((t) => `<span class="klv2-tag ${esc(t.cls)}">${esc(t.txt)}</span>`).join('')}${m.coolRem > 0 ? `<span class="klv2-tag warn">冷却期剩 ${m.coolRem} 天</span>` : ''}</div></div>`;
  const stratsHtml = `<div class="klv2-rsec klv2-sc-fold" data-sc-fold="strats"><button type="button" class="klv2-sc-fold-btn" data-sc-fold-btn="strats" aria-expanded="false" title="点击展开或收起 6 战法专属分"><span>6 战法专属分</span><span class="klv2-sc-fold-meta"><span class="klv2-sc-fold-hint">展开</span><span class="klv2-sc-fold-arrow" aria-hidden="true">▸</span></span></button><div class="klv2-sc-strats" hidden>${m.strats.map((s) => `<div class="klv2-sc-strat"><span class="klv2-rk">${esc(s.label)}</span><span class="${s.num != null && s.num >= 80 ? 'klv2-rv is-up' : 'klv2-rv'}">${esc(s.text)}</span></div>`).join('')}</div></div>`;
  const sumHtml = `<div class="klv2-rsec"><div class="klv2-rsec-hd">大白话摘要</div>${m.detail ? `<div class="klv2-sc-reason">${esc(m.detail)}</div>` : ''}${m.gradeReason && (!m.detail || !m.detail.includes(m.gradeReason)) ? `<div class="klv2-sc-reason">评级依据：${esc(m.gradeReason)}</div>` : ''}${!m.detail && !m.gradeReason ? '<div class="klv2-empty">暂无文字说明</div>' : ''}<div class="klv2-rk">口径：${esc(m.asofRaw || '—')} 收盘日频（盘中不更新）</div></div>`;

  containerEl.innerHTML = heroHtml + sectorHtml + tagsHtml + stratsHtml + sumHtml;
  const foldSec = containerEl.querySelector('[data-sc-fold="strats"]'), foldBtn = containerEl.querySelector('[data-sc-fold-btn="strats"]');
  const grid = foldSec?.querySelector('.klv2-sc-strats'), hint = foldBtn?.querySelector('.klv2-sc-fold-hint');
  if (foldBtn && grid) {
    let open = false;
    foldBtn.onclick = (ev) => { ev?.stopPropagation?.(); open = !open; foldBtn.setAttribute('aria-expanded', open ? 'true' : 'false'); foldSec.classList?.toggle('is-open', open); grid.hidden = !open; if (hint) hint.textContent = open ? '收起' : '展开'; };
  }
  containerEl.querySelectorAll('[data-sc-sec]').forEach((btn) => {
    btn.onclick = (ev) => {
      ev?.stopPropagation?.();
      const c = String(btn.dataset.scSec || '').trim();
      if (doc && c && typeof CustomEvent === 'function') doc.dispatchEvent(new CustomEvent('panel:open-sector', { detail: { code: c, name: btn.dataset.scName || c }, cancelable: true }));
    };
  });
}

export function mountScoreDrawer(containerEl, store, dataCache) {
  const doc = containerEl?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  if (!doc || !containerEl) return { refresh: () => Promise.resolve(null), unmount: () => {} };
  containerEl.textContent = '';
  const scoreSlot = addEl(doc, containerEl, 'div', 'klv2-sc-slot');
  const pcSlot = addEl(doc, containerEl, 'div', 'klv2-pc-slot'); pcSlot.hidden = true;
  const pcSec = mountPcSection(pcSlot, store, dataCache);
  const dnaSlot = addEl(doc, containerEl, 'div', 'klv2-dna-slot');
  const dnaSec = mountDnaSection(dnaSlot, store, dataCache);

  let seq = 0, lastKey = '', unmounted = false;
  const sGet = () => store?.get?.() || null;
  const isActive = () => { const s = sGet(); return !!(s?.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'score'); };
  const currentCode = () => String(sGet()?.code || '').trim().toUpperCase();
  const showMsg = (txt) => { scoreSlot.textContent = ''; scoreSlot.children && (scoreSlot.children.length = 0); addEl(doc, scoreSlot, 'div', 'klv2-empty', txt); };

  function load(force) {
    if (unmounted || !isActive()) return Promise.resolve(null);
    const code = currentCode();
    if (!code || !isStockCode(code)) { lastKey = code; pcSec.clear(); dnaSec.clear(); dnaSlot.hidden = true; showMsg(code ? '非 A 股个股（ETF / 指数 / 板块）暂无 v6 体检' : '未选择标的'); return Promise.resolve(null); }
    pcSec.load(code, { force: !!force }); dnaSlot.hidden = false; dnaSec.load(code, { force: !!force });
    if (disabledBy404) { showMsg('v6 体检服务未启用'); return Promise.resolve(null); }
    if (!force && lastKey === code && scoreSlot.querySelector('.klv2-sc-hero')) return Promise.resolve(null);
    if (lastKey !== code) showMsg('加载 v6 体检…');
    const my = ++seq;
    return fetchScoreSafe(code, dataCache, { force: !!force, scope: SCOPE_DRAWER }).then((res) => {
      if (unmounted || my !== seq || !isActive() || currentCode() !== code) return null;
      if (disabledBy404) { showMsg('v6 体检服务未启用'); return null; }
      const m = buildScoreModel(code, res);
      if (!m) { lastKey = ''; showMsg('暂无该票 v6 体检数据'); return null; }
      lastKey = code; renderScoreBody(doc, scoreSlot, m); return m;
    });
  }

  const unsub = store?.on ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], () => { if (!isActive()) dataCache?.abortScope?.(SCOPE_DRAWER); else load(false); }) : () => {};
  load(false);
  return {
    refresh: (force) => load(!!force),
    unmount() { if (unmounted) return; unmounted = true; seq += 1; unsub(); pcSec.unmount(); dnaSec.unmount(); dataCache?.abortScope?.(SCOPE_DRAWER); },
  };
}
