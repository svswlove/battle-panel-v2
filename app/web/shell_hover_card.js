// 面板 v2 壳 · 全站个股悬停体检浮层（v6 排雷 + v7影子对照 + 纯量价完美图稀缺印章）
// 只读消费 /api/p/score/hints_map?codes=<code6> 与 /api/p/perfect_chart/badges（各自独立 404 自禁用、5 分钟缓存）。

const CARD_ID = 'stock-hover-card';
const SHOW_DELAY_MS = 300;
const HIDE_GRACE_MS = 120;
const CACHE_TTL_MS = 300000;
const VIEWPORT_MARGIN = 8;
const ANCHOR_GAP = 10;
const LS_HOVER_KEYS = ['panel_hover_card', 'shell_hover_card'];

const WAVE_PILL = { 1: { cls: 'good', text: '1波建仓' }, 2: { cls: 'core', text: '2波鱼身' }, 3: { cls: 'warn', text: '3波鱼尾' } };
const PINCH_META = {
  core: { code: 'core', cls: 'core', text: '核心' }, red: { code: 'red', cls: 'bad', text: '排雷' },
  head: { code: 'head', cls: 'warn', text: '防A杀' }, tail: { code: 'tail', cls: 'mut', text: '杂毛' },
};
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']);
const STRAT_LABELS = [['B1', 'B1'], ['B2', 'B2'], ['BRICK', '砖形'], ['B3', 'B3'], ['NEEDLE', '单针'], ['F14_LEFT', '底背离']];
const ML_RANK = { S: 4, A: 3, B: 2, C: 1, D: 0 };
function fmtMlBadge(raw) {
  const s = String(raw || '').trim();
  if (!s) return '';
  if (s.endsWith('主线') || s.endsWith('走坏')) return s;
  const g = s.toUpperCase();
  return (g === 'S' || g === 'A' || g === 'B') ? (g + '主线') : (g === 'C' ? 'C走坏' : (g === 'D' ? '' : (s + '主线')));
}
function mlCssCls(g) {
  return g === 'S' ? 'hc-ml ml-s' : (g === 'A' ? 'hc-ml ml-a' : (g === 'C' ? 'hc-ml ml-c' : 'hc-ml'));
}

/** 仅识别 A 股个股代码（支持 600519.SH 与 6 位纯数字；排除 .TI / 880-888 板块 / ETF / 指数）。 */
export function isStockSymbol(raw) {
  const s = String(raw || '').trim();
  if (!s || /\.TI$/i.test(s)) return '';

  const mEx = /^([0-9]{6})\.(SH|SZ|BJ)$/i.exec(s);
  if (mEx) {
    const code6 = mEx[1];
    const ex = mEx[2].toUpperCase();
    if (/^88[0-8]\d{3}$/.test(code6)) return '';
    if (ex === 'SH') return /^(60\d{4}|68[89]\d{3})$/.test(code6) ? code6 : '';
    if (ex === 'SZ') return /^(00\d{4}|30\d{4})$/.test(code6) ? code6 : '';
    if (ex === 'BJ') return /^(4\d{5}|8\d{5}|92\d{4})$/.test(code6) ? code6 : '';
    return '';
  }

  if (/^[0-9]{6}$/.test(s)) {
    if (/^88[0-8]\d{3}$/.test(s)) return '';
    if (/^(51|56|58|15|16)\d{4}$/.test(s)) return '';
    if (/^399\d{3}$/.test(s)) return '';
    if (/^(60\d{4}|68[89]\d{3}|00\d{4}|30\d{4}|4\d{5}|8\d{5}|92\d{4})$/.test(s)) return s;
  }
  return '';
}

function fmtNum1(v) {
  if (v == null || v === '') return '';
  const n = Number(v);
  return isFinite(n) ? n.toFixed(1) : '';
}

/** 将 hints_map 单票记录整理为 5 行克制视图模型（纯函数，便于单测）。 */
export function buildHoverCardModel(code6, hit, card, cleanCap, asof, fallbackName, pcBadge) {
  const c = card && typeof card === 'object' ? card : {};
  const h = Array.isArray(hit) ? hit : [];
  const code = String(code6 || '').trim();

  // Line 1: 名称 + 代码 ｜ v6 打分 + 评级 + 全A名次 + v7影子对照 + 波段阶段标
  const name = String(c.name || fallbackName || code || '—').trim();
  const score = fmtNum1(h[5]) || '—';
  const grade = h[6] ? String(h[6]).trim().toUpperCase() : '';
  const rankText = (c.rank != null && isFinite(Number(c.rank))) ? ('全A #' + Number(c.rank)) : '';
  const v7Obj = c.ortho_v7 && typeof c.ortho_v7 === 'object' ? c.ortho_v7 : null;
  const v7Sc = v7Obj ? fmtNum1(v7Obj.score) : '';
  const v7Gr = v7Obj && v7Obj.grade ? String(v7Obj.grade).trim().toUpperCase() : '';
  const v7ShadowText = v7Sc ? ('v7影子 ' + v7Sc + (v7Gr ? (' ' + v7Gr) : '')) : '';
  const waveNum = Number(h[1] || 0);
  const wavePill = (waveNum >= 1 && waveNum <= 3 && WAVE_PILL[waveNum]) ? WAVE_PILL[waveNum] : null;

  // Line 2: 所属板块 + 主线等级 + 关联更强主线 + 板块核心分与排名 + 定位标
  const sectorCode = String(c.sector_code || '').trim();
  const sectorName = String(c.sector_name || '').trim();
  const mgRaw = String(c.sector_mainline_grade !== undefined ? c.sector_mainline_grade : (c.mainline_grade || '')).trim();
  const mainlineGrade = mgRaw ? mgRaw.charAt(0).toUpperCase() : '';
  const mainlineBadge = fmtMlBadge(mgRaw);
  const bestCode = String(c.best_mainline_code || '').trim();
  const bestName = String(c.best_mainline_name || '').trim();
  const bestGrade = String(c.best_mainline_grade || '').trim().toUpperCase().charAt(0);
  const diffSec = (bestCode && sectorCode) ? (bestCode !== sectorCode) : Boolean(bestName && bestName !== sectorName);
  const hasAssoc = diffSec && bestName && (bestGrade === 'S' || bestGrade === 'A' || bestGrade === 'B') && ((ML_RANK[bestGrade] || 0) > (ML_RANK[mainlineGrade] || 0));
  const assocMainlineBadge = hasAssoc ? (bestName + '·' + fmtMlBadge(bestGrade)) : '';
  const assocMainlineGrade = hasAssoc ? bestGrade : '';
  const secScore = fmtNum1(h[7]);
  const secRank = (h[8] != null && isFinite(Number(h[8]))) ? ('#' + Number(h[8])) : '';
  const secParts = [];
  if (secScore) secParts.push('核心 ' + secScore);
  if (secRank) secParts.push(secRank);
  const sectorMeta = secParts.join(' · ');
  const pinchKey = h[9] ? String(h[9]).trim() : '';
  const pinch = Object.prototype.hasOwnProperty.call(PINCH_META, pinchKey) ? PINCH_META[pinchKey] : null;
  const hasSectorLine = Boolean(sectorName || mainlineBadge || assocMainlineBadge || sectorMeta || pinch);

  // Line 3: 大白话胶囊（红灯 > 橙警 > 绿/紫亮点，最多 4 枚；有任意红灯时不展示正向亮点）
  const alerts = Array.isArray(h[2]) ? h[2] : [], highlights = Array.isArray(h[3]) ? h[3] : [];
  const badAlerts = [], warnAlerts = [];
  for (let i = 0; i < alerts.length; i++) {
    const a = alerts[i];
    if (!Array.isArray(a) || !a[1]) continue;
    const label = String(a[1]).trim();
    if (label) (a[0] === 'bad' ? badAlerts : warnAlerts).push(label);
  }
  const hasBad = badAlerts.length > 0, pills = [];
  for (let i = 0; i < badAlerts.length && pills.length < 4; i++) pills.push({ cls: 'bad', text: badAlerts[i] });
  for (let i = 0; i < warnAlerts.length && pills.length < 4; i++) pills.push({ cls: 'warn', text: warnAlerts[i] });
  if (!hasBad) {
    for (let i = 0; i < highlights.length && pills.length < 4; i++) {
      const hl = String(highlights[i] || '').trim();
      if (hl) pills.push({ cls: CORE_HIGHLIGHTS.has(hl) ? 'core' : 'good', text: hl });
    }
  }
  if (!pills.length) pills.push({ cls: 'mut', text: '平稳观察' });
  let pcPill = null;
  if (Array.isArray(pcBadge) && isFinite(Number(pcBadge[1])) && Number(pcBadge[1]) >= 75) {
    const pcSc = Number(pcBadge[1]);
    const stRaw = String(pcBadge[0] || '').trim();
    const stShort = ({ BRICK: '砖', NEEDLE: '单针' }[stRaw] || stRaw);
    pcPill = { cls: pcSc >= 85 ? 'pc-s' : 'pc-a', text: (pcSc >= 85 ? '✦ 完美图' : '◇ 准完美') + (stShort ? ('·' + stShort) : '') };
  }

  // Line 4: 1 句大白话摘要（优先 detail，兜底 grade_reason）
  const detailTxt = h[4] ? String(h[4]).trim() : '';
  const reasonTxt = c.grade_reason ? String(c.grade_reason).trim() : '';
  const summary = detailTxt || reasonTxt || '';

  // Line 5: 精纯软封顶 + 战法专属分前 2 高项 + 收盘口径日期
  let cleanCapText = '';
  if (Array.isArray(cleanCap) && fmtNum1(cleanCap[0])) {
    const capScore = fmtNum1(cleanCap[0]);
    const capGrade = cleanCap[1] ? String(cleanCap[1]).trim().toUpperCase() : '';
    cleanCapText = '精纯软封顶 ' + capScore + (capGrade ? (' ' + capGrade) : '');
  }

  const topStrats = [];
  const ss = c.strat_scores && typeof c.strat_scores === 'object' ? c.strat_scores : null;
  if (ss) {
    const labelMap = Object.create(null);
    for (let i = 0; i < STRAT_LABELS.length; i++) labelMap[STRAT_LABELS[i][0]] = STRAT_LABELS[i][1];
    const entries = [];
    for (let i = 0; i < STRAT_LABELS.length; i++) {
      const k = STRAT_LABELS[i][0];
      if (ss[k] != null && ss[k] !== '' && isFinite(Number(ss[k]))) {
        entries.push({ key: k, label: labelMap[k], num: Number(ss[k]) });
      }
    }
    entries.sort(function (a, b) { return b.num - a.num; });
    for (let i = 0; i < entries.length && i < 2; i++) {
      topStrats.push({
        key: entries[i].key,
        label: entries[i].label,
        score: entries[i].num.toFixed(1),
        text: entries[i].label + ' ' + entries[i].num.toFixed(1),
      });
    }
  }

  const asofRaw = String(asof || '').trim();
  const asofShort = /^\d{4}-\d{2}-\d{2}$/.test(asofRaw) ? asofRaw.slice(5) : asofRaw;
  const asofText = asofShort ? (asofShort + '收盘') : '';

  return {
    code6: code,
    name,
    score, grade, rankText, v7ShadowText, wavePill,
    hasSectorLine, sectorName, mainlineBadge, mainlineGrade,
    assocMainlineBadge, assocMainlineGrade, sectorMeta, pinch,
    hasBad, pills, pcPill, summary, cleanCapText, topStrats, asofText,
  };
}

/** 计算浮层位置：右/下溢出时自动向左/上翻转，并钳制在视口安全边距（>= 8px）内。 */
export function computeCardPosition(anchorRect, cardSize, viewport) {
  const a = anchorRect || { left: 0, top: 0, right: 0, bottom: 0 };
  const cw = Math.max(0, Number(cardSize && cardSize.width) || 0);
  const ch = Math.max(0, Number(cardSize && cardSize.height) || 0);
  const vw = Math.max(0, Number(viewport && viewport.width) || 0);
  const vh = Math.max(0, Number(viewport && viewport.height) || 0);

  let left = Number(a.left) || 0;
  let flipX = false;
  if (left + cw > vw - VIEWPORT_MARGIN) {
    left = (Number(a.right) || left) - cw;
    flipX = true;
  }
  const maxLeft = Math.max(VIEWPORT_MARGIN, vw - cw - VIEWPORT_MARGIN);
  left = Math.min(Math.max(VIEWPORT_MARGIN, left), maxLeft);

  let top = (Number(a.bottom) || 0) + ANCHOR_GAP;
  let flipY = false;
  if (top + ch > vh - VIEWPORT_MARGIN) {
    top = (Number(a.top) || 0) - ch - ANCHOR_GAP;
    flipY = true;
  }
  const maxTop = Math.max(VIEWPORT_MARGIN, vh - ch - VIEWPORT_MARGIN);
  top = Math.min(Math.max(VIEWPORT_MARGIN, top), maxTop);

  return { left: Math.round(left), top: Math.round(top), flipX, flipY };
}

function readHoverPref() {
  try {
    for (let i = 0; i < LS_HOVER_KEYS.length; i++) {
      const v = localStorage.getItem(LS_HOVER_KEYS[i]);
      if (v === 'off' || v === 'on') return v;
    }
  } catch (err) { /* 忽略 */ }
  return 'on';
}

function writeHoverPref(val) {
  const norm = val === 'off' ? 'off' : 'on';
  try {
    for (let i = 0; i < LS_HOVER_KEYS.length; i++) {
      localStorage.setItem(LS_HOVER_KEYS[i], norm);
    }
  } catch (err) { /* 忽略 */ }
}

function addEl(parent, tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  parent.appendChild(n);
  return n;
}

function fallbackNameOf(anchor) {
  if (!anchor) return '';
  const dn = anchor.getAttribute ? (anchor.getAttribute('data-open-name') || '') : '';
  if (dn.trim()) return dn.trim();
  const txt = String(anchor.textContent || '').trim();
  if (txt && txt.length <= 10 && !/^\d{6}/.test(txt)) return txt;
  return '';
}

function renderCardDom(cardEl, model) {
  cardEl.textContent = '';
  cardEl.classList.toggle('has-bad', !!model.hasBad);

  // Line 1
  const l1 = addEl(cardEl, 'div', 'hc-l1');
  const titleWrap = addEl(l1, 'div', 'hc-title');
  addEl(titleWrap, 'span', 'hc-name', model.name);
  addEl(titleWrap, 'span', 'hc-code', model.code6);

  const scoreWrap = addEl(l1, 'div', 'hc-score-grp');
  addEl(scoreWrap, 'span', 'hc-score', model.score);
  if (model.grade) addEl(scoreWrap, 'span', 'hc-grade g-' + model.grade, model.grade);
  if (model.rankText) addEl(scoreWrap, 'span', 'hc-rank', model.rankText);
  if (model.v7ShadowText) addEl(scoreWrap, 'span', 'hc-v7', model.v7ShadowText);
  if (model.wavePill) addEl(scoreWrap, 'span', 'hc-pill ' + model.wavePill.cls, model.wavePill.text);

  // Line 2
  if (model.hasSectorLine) {
    const l2 = addEl(cardEl, 'div', 'hc-l2');
    if (model.sectorName) addEl(l2, 'span', 'hc-sec-name', model.sectorName);
    if (model.mainlineBadge) addEl(l2, 'span', mlCssCls(model.mainlineGrade), model.mainlineBadge);
    if (model.assocMainlineBadge) addEl(l2, 'span', mlCssCls(model.assocMainlineGrade), model.assocMainlineBadge);
    if (model.sectorMeta) addEl(l2, 'span', 'hc-sec-meta', model.sectorMeta);
    if (model.pinch) addEl(l2, 'span', 'hc-pill hc-pinch ' + model.pinch.cls, model.pinch.text);
  }

  // Line 3
  const l3 = addEl(cardEl, 'div', 'hc-l3');
  const onlyMut = model.pcPill && model.pills.length === 1 && model.pills[0].cls === 'mut';
  if (!onlyMut) {
    for (let i = 0; i < model.pills.length; i++) addEl(l3, 'span', 'hc-pill ' + model.pills[i].cls, model.pills[i].text);
  }
  if (model.pcPill) addEl(l3, 'span', 'hc-pill ' + model.pcPill.cls, model.pcPill.text);

  // Line 4 & Line 5
  if (model.summary) addEl(cardEl, 'div', 'hc-l4', model.summary);
  const l5 = addEl(cardEl, 'div', 'hc-l5'), ftLeft = addEl(l5, 'div', 'hc-ft-left');
  if (model.cleanCapText) addEl(ftLeft, 'span', 'hc-cap', model.cleanCapText);
  for (let i = 0; i < model.topStrats.length; i++) addEl(ftLeft, 'span', 'hc-strat', model.topStrats[i].text);
  if (model.asofText) addEl(l5, 'span', 'hc-asof', model.asofText);
}

/** 初始化全站个股悬停体检浮层并接入设置抽屉开关。 */
export function initStockHoverCard(opts) {
  const cfg = opts || {};
  const noteModeOn = typeof cfg.noteModeOn === 'function' ? cfg.noteModeOn : function () { return false; };
  const fetchImpl = typeof cfg.fetchImpl === 'function' ? cfg.fetchImpl : fetch;
  const showDelayMs = Number(cfg.showDelayMs) >= 0 ? Number(cfg.showDelayMs) : SHOW_DELAY_MS;
  const hideGraceMs = Number(cfg.hideGraceMs) >= 0 ? Number(cfg.hideGraceMs) : HIDE_GRACE_MS;

  let enabled = readHoverPref() !== 'off', disabledBy404 = false, pcDisabledBy404 = false, reqSeq = 0;
  let activeController = null, showTimer = null, hideTimer = null;
  let currentAnchor = null, pointerInCard = false, destroyed = false;
  const cache = Object.create(null), suppressedTitles = [];
  const pcCache = { at: 0, badges: null, inflight: null };

  function ensureCard() {
    let el = document.getElementById(CARD_ID);
    if (!el) {
      el = document.createElement('div');
      el.id = CARD_ID;
      el.className = 'hc-card';
      el.setAttribute('data-un', '1');
      el.setAttribute('role', 'tooltip');
      el.hidden = true;
      document.body.appendChild(el);
    }
    return el;
  }
  const cardEl = ensureCard();

  function clearTimers() {
    if (showTimer != null) { clearTimeout(showTimer); showTimer = null; }
    if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; }
  }
  function abortInFlight() {
    if (!activeController) return;
    try { activeController.abort(); } catch (err) { /* 忽略 */ }
    activeController = null;
  }
  function restoreTitles() {
    while (suppressedTitles.length) {
      const item = suppressedTitles.pop();
      if (item && item.el && typeof item.el.setAttribute === 'function') item.el.setAttribute('title', item.title);
    }
  }
  function suppressNodeTitle(node) {
    if (!node || typeof node.hasAttribute !== 'function' || !node.hasAttribute('title')) return;
    for (let i = 0; i < suppressedTitles.length; i++) if (suppressedTitles[i].el === node) return;
    const orig = node.getAttribute('title');
    suppressedTitles.push({ el: node, title: orig == null ? '' : orig });
    node.removeAttribute('title');
  }
  function suppressTitles(anchor, rawTarget) {
    // 原生 title 会沿祖先链冒泡（如 <tr>/<td>/.c-nm/.wl-wc/.ig-cell），须向上一并抑制并在隐藏时恢复。
    for (const start of [rawTarget, anchor]) {
      let cur = start, steps = 0;
      while (cur && steps < 40) {
        suppressNodeTitle(cur);
        if (cur === document.body || cur === document.documentElement) break;
        cur = cur.parentElement;
        steps += 1;
      }
    }
  }
  function hide() {
    clearTimers();
    abortInFlight();
    reqSeq += 1;
    pointerInCard = false;
    currentAnchor = null;
    cardEl.hidden = true;
    restoreTitles();
  }
  function positionCard(anchor) {
    const rect = anchor && typeof anchor.getBoundingClientRect === 'function'
      ? anchor.getBoundingClientRect() : { left: 0, top: 0, right: 0, bottom: 0 };
    cardEl.hidden = false;
    const cRect = typeof cardEl.getBoundingClientRect === 'function'
      ? cardEl.getBoundingClientRect() : { width: 340, height: 150 };
    const vp = {
      width: (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1280,
      height: (typeof window !== 'undefined' && window.innerHeight) ? window.innerHeight : 800,
    };
    const pos = computeCardPosition(rect, { width: cRect.width || 340, height: cRect.height || 150 }, vp);
    cardEl.style.left = pos.left + 'px';
    cardEl.style.top = pos.top + 'px';
    cardEl.dataset.flipY = pos.flipY ? '1' : '0';
  }
  function ensurePcBadges(anchor, code6, entry) {
    if (destroyed || pcDisabledBy404) return;
    if (pcCache.badges && (Date.now() - pcCache.at) < CACHE_TTL_MS) return;
    if (pcCache.inflight) return;
    pcCache.inflight = Promise.resolve()
      .then(function () { return fetchImpl('/api/p/perfect_chart/badges', { cache: 'no-store' }); })
      .then(function (res) {
        if (!res) return null;
        if (res.status === 404) { pcDisabledBy404 = true; return null; }
        return res.ok ? res.json() : null;
      })
      .then(function (d) {
        if (d && d.available && d.badges) {
          pcCache.at = Date.now();
          pcCache.badges = d.badges;
          if (!destroyed && anchor === currentAnchor && !cardEl.hidden && d.badges[code6]) {
            showWithData(anchor, code6, entry);
          }
        }
      })
      .catch(function () { /* 完美图徽章静默降级 */ })
      .finally(function () { pcCache.inflight = null; });
  }
  function showWithData(anchor, code6, entry) {
    if (destroyed || !enabled || disabledBy404 || noteModeOn() || anchor !== currentAnchor) return;
    if (!entry || !entry.hit) { hide(); return; }
    const pcBadge = (pcCache.badges && (Date.now() - pcCache.at) < CACHE_TTL_MS) ? (pcCache.badges[code6] || null) : null;
    renderCardDom(cardEl, buildHoverCardModel(
      code6, entry.hit, entry.card, entry.cleanCap, entry.asof, fallbackNameOf(anchor), pcBadge,
    ));
    positionCard(anchor);
    if (!pcBadge) ensurePcBadges(anchor, code6, entry);
  }

  function triggerShow(anchor, code6) {
    showTimer = null;
    if (destroyed || !enabled || disabledBy404 || noteModeOn() || anchor !== currentAnchor) return;
    if (anchor && anchor.isConnected === false) { hide(); return; }

    const cached = cache[code6];
    if (cached && (Date.now() - cached.at) < CACHE_TTL_MS) {
      showWithData(anchor, code6, cached);
      return;
    }

    abortInFlight();
    const seq = ++reqSeq;
    let signal;
    if (typeof AbortController === 'function') {
      activeController = new AbortController();
      signal = activeController.signal;
    }
    const url = '/api/p/score/hints_map?codes=' + encodeURIComponent(code6);
    Promise.resolve()
      .then(function () { return fetchImpl(url, { cache: 'no-store', signal }); })
      .then(function (res) {
        if (!res) return null;
        if (res.status === 404) {
          disabledBy404 = true;
          hide();
          return null;
        }
        if (!res.ok) {
          if (seq === reqSeq) hide();
          return null;
        }
        return res.json();
      })
      .then(function (data) {
        if (seq !== reqSeq || destroyed || anchor !== currentAnchor) return;
        if (!data || !data.available) {
          hide();
          return;
        }
        const entry = {
          at: Date.now(),
          hit: (data.map && data.map[code6]) || null,
          card: (data.cards && data.cards[code6]) || null,
          cleanCap: (data.clean_caps && data.clean_caps[code6]) || null,
          asof: data.asof || '',
        };
        cache[code6] = entry;
        showWithData(anchor, code6, entry);
      })
      .catch(function () {
        if (seq === reqSeq) hide();
      });
  }

  function onMouseOver(event) {
    if (destroyed || !enabled || disabledBy404) return;
    if (noteModeOn()) {
      if (currentAnchor || !cardEl.hidden) hide();
      return;
    }
    const target = event && event.target;
    if (!target) return;
    if (cardEl === target || (cardEl.contains && cardEl.contains(target))) {
      pointerInCard = true;
      if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; }
      return;
    }
    const anchor = typeof target.closest === 'function' ? target.closest('[data-open-kline]') : null;
    if (!anchor || (anchor.hasAttribute && anchor.hasAttribute('data-no-hover-card')) || (anchor.closest && anchor.closest('[data-no-hover-card],.sel-bcard'))) { if (currentAnchor || !cardEl.hidden) hide(); return; }
    const code6 = isStockSymbol(anchor.getAttribute ? anchor.getAttribute('data-open-kline') : '');
    if (!code6) return;

    if (anchor === currentAnchor) {
      if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; }
      suppressTitles(anchor, target);
      return;
    }

    clearTimers();
    abortInFlight();
    restoreTitles();
    suppressTitles(anchor, target);
    currentAnchor = anchor;
    showTimer = setTimeout(function () { triggerShow(anchor, code6); }, showDelayMs);
  }

  function scheduleGraceHide() {
    if (hideTimer != null) clearTimeout(hideTimer);
    hideTimer = setTimeout(function () { hideTimer = null; if (!pointerInCard) hide(); }, hideGraceMs);
  }
  function onMouseOut(event) {
    if (destroyed || !currentAnchor) return;
    const target = event && event.target, rel = event && event.relatedTarget;
    if (target && currentAnchor.contains && !currentAnchor.contains(target)) return;
    if (rel && ((currentAnchor.contains && currentAnchor.contains(rel)) || (cardEl.contains && cardEl.contains(rel)))) return;
    if (cardEl.hidden) { hide(); return; }
    scheduleGraceHide();
  }
  function onCardEnter() {
    pointerInCard = true;
    if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; }
  }
  function onCardLeave(event) {
    pointerInCard = false;
    const rel = event && event.relatedTarget;
    if (rel && currentAnchor && currentAnchor.contains && currentAnchor.contains(rel)) return;
    scheduleGraceHide();
  }
  function onKeyDown(event) { if (event && event.key === 'Escape') hide(); }
  function onVisibilityChange() { if (document.visibilityState !== 'visible') hide(); }

  const docEvs = [
    ['mouseover', onMouseOver, true], ['mouseout', onMouseOut, true],
    ['click', hide, true], ['contextmenu', hide, true],
    ['scroll', hide, true], ['dragstart', hide, true],
    ['keydown', onKeyDown, true], ['visibilitychange', onVisibilityChange, false],
  ];
  for (let i = 0; i < docEvs.length; i++) document.addEventListener(docEvs[i][0], docEvs[i][1], docEvs[i][2]);
  if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('blur', hide);
  cardEl.addEventListener('mouseenter', onCardEnter);
  cardEl.addEventListener('mouseleave', onCardLeave);

  // 设置抽屉开关（#hover-seg）接线
  let hoverPill = null;
  const seg = document.getElementById('hover-seg');
  if (seg && seg.querySelectorAll) {
    const btns = Array.from(seg.querySelectorAll('button[data-hover]'));
    const syncSeg = function () {
      const cur = enabled ? 'on' : 'off';
      for (let i = 0; i < btns.length; i++) {
        const on = btns[i].dataset.hover === cur;
        btns[i].classList.toggle('active', on);
        btns[i].setAttribute('aria-pressed', on ? 'true' : 'false');
      }
      if (hoverPill && typeof hoverPill.update === 'function') hoverPill.update();
    };
    for (let i = 0; i < btns.length; i++) {
      btns[i].onclick = function () {
        const next = btns[i].dataset.hover === 'off' ? 'off' : 'on';
        enabled = next !== 'off';
        writeHoverPref(next);
        if (!enabled) hide();
        syncSeg();
      };
    }
    syncSeg();
    if (typeof cfg.attachSegPill === 'function') {
      hoverPill = cfg.attachSegPill(seg);
      if (Array.isArray(cfg.segPills) && hoverPill) cfg.segPills.push(hoverPill);
    }
  }

  function destroy() {
    if (destroyed) return;
    destroyed = true;
    hide();
    for (let i = 0; i < docEvs.length; i++) document.removeEventListener(docEvs[i][0], docEvs[i][1], docEvs[i][2]);
    if (typeof window !== 'undefined' && window.removeEventListener) window.removeEventListener('blur', hide);
    cardEl.removeEventListener('mouseenter', onCardEnter);
    cardEl.removeEventListener('mouseleave', onCardLeave);
  }

  return {
    hide,
    destroy,
    isEnabled: function () { return enabled && !disabledBy404; },
    setEnabled: function (on) {
      enabled = !!on;
      writeHoverPref(enabled ? 'on' : 'off');
      if (!enabled) hide();
    },
    getCardEl: function () { return cardEl; },
  };
}
