// 面板 v2 壳 · 全站个股悬停体检浮层（v6 排雷 + v7影子对照 + 纯量价完美图稀缺印章）
const CARD_ID = 'stock-hover-card', SHOW_DELAY_MS = 300, HIDE_GRACE_MS = 120, CACHE_TTL_MS = 300000;
const VIEWPORT_MARGIN = 8, ANCHOR_GAP = 10, LS_HOVER_KEYS = ['panel_hover_card', 'shell_hover_card'];
const WAVE_PILL = { 1: { cls: 'good', text: '1波建仓' }, 2: { cls: 'core', text: '2波鱼身' }, 3: { cls: 'warn', text: '3波鱼尾' } };
const PINCH_META = {
  core: { code: 'core', cls: 'core', text: '核心' }, red: { code: 'red', cls: 'bad', text: '排雷' },
  head: { code: 'head', cls: 'warn', text: '防A杀' }, tail: { code: 'tail', cls: 'mut', text: '杂毛' },
};
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']);
const STRAT_LABELS = [['B1', 'B1'], ['B2', 'B2'], ['BRICK', '砖形'], ['B3', 'B3'], ['NEEDLE', '单针'], ['F14_LEFT', '底背离']];
const ML_RANK = { S: 4, A: 3, B: 2, C: 1, D: 0 };
const EX_RE = { SH: /^(60\d{4}|68[89]\d{3})$/, SZ: /^(00\d{4}|30\d{4})$/, BJ: /^(4\d{5}|8\d{5}|92\d{4})$/ };

function fmtMlBadge(raw) {
  const s = String(raw || '').trim();
  if (!s || s.endsWith('主线') || s.endsWith('走坏')) return s;
  const g = s.toUpperCase();
  return (g === 'S' || g === 'A' || g === 'B') ? `${g}主线` : (g === 'C' ? 'C走坏' : (g === 'D' ? '' : `${s}主线`));
}
const mlCssCls = (g) => ({ S: 'hc-ml ml-s', A: 'hc-ml ml-a', C: 'hc-ml ml-c' }[g] || 'hc-ml');
const fmtNum1 = (v) => (v != null && v !== '' && isFinite(Number(v)) ? Number(v).toFixed(1) : '');

export function isStockSymbol(raw) {
  const s = String(raw || '').trim();
  if (!s || /\.TI$/i.test(s)) return '';
  const mEx = /^([0-9]{6})\.(SH|SZ|BJ)$/i.exec(s);
  if (mEx) return !/^88[0-8]\d{3}$/.test(mEx[1]) && EX_RE[mEx[2].toUpperCase()]?.test(mEx[1]) ? mEx[1] : '';
  if (/^[0-9]{6}$/.test(s) && !/^(88[0-8]|51\d|56\d|58\d|15\d|16\d|399)\d{3}$/.test(s)) {
    return /^(60\d{4}|68[89]\d{3}|00\d{4}|30\d{4}|4\d{5}|8\d{5}|92\d{4})$/.test(s) ? s : '';
  }
  return '';
}

export function buildHoverCardModel(code6, hit, card, cleanCap, asof, fallbackName, pcBadge) {
  const c = card && typeof card === 'object' ? card : {}, h = Array.isArray(hit) ? hit : [], code = String(code6 || '').trim();
  const name = String(c.name || fallbackName || code || '—').trim(), score = fmtNum1(h[5]) || '—';
  const grade = h[6] ? String(h[6]).trim().toUpperCase() : '';
  const rankText = c.rank != null && isFinite(Number(c.rank)) ? `全A #${Number(c.rank)}` : '';
  const v7Obj = c.ortho_v7 && typeof c.ortho_v7 === 'object' ? c.ortho_v7 : null;
  const v7Sc = v7Obj ? fmtNum1(v7Obj.score) : '', v7Gr = v7Obj?.grade ? String(v7Obj.grade).trim().toUpperCase() : '';
  const v7ShadowText = v7Sc ? `v7影子 ${v7Sc}${v7Gr ? ` ${v7Gr}` : ''}` : '';
  const wavePill = WAVE_PILL[Number(h[1] || 0)] || null;

  const sectorCode = String(c.sector_code || '').trim(), sectorName = String(c.sector_name || '').trim();
  const mgRaw = String(c.sector_mainline_grade !== undefined ? c.sector_mainline_grade : (c.mainline_grade || '')).trim();
  const mainlineGrade = mgRaw ? mgRaw[0].toUpperCase() : '', mainlineBadge = fmtMlBadge(mgRaw);
  const bestCode = String(c.best_mainline_code || '').trim(), bestName = String(c.best_mainline_name || '').trim();
  const bestGrade = String(c.best_mainline_grade || '').trim().toUpperCase()[0] || '';
  const diffSec = (bestCode && sectorCode) ? bestCode !== sectorCode : Boolean(bestName && bestName !== sectorName);
  const hasAssoc = diffSec && bestName && (bestGrade === 'S' || bestGrade === 'A' || bestGrade === 'B') && ((ML_RANK[bestGrade] || 0) > (ML_RANK[mainlineGrade] || 0));
  const assocMainlineBadge = hasAssoc ? `${bestName}·${fmtMlBadge(bestGrade)}` : '', assocMainlineGrade = hasAssoc ? bestGrade : '';
  const secScore = fmtNum1(h[7]), secRank = h[8] != null && isFinite(Number(h[8])) ? `#${Number(h[8])}` : '';
  const sectorMeta = [secScore && `核心 ${secScore}`, secRank].filter(Boolean).join(' · ');
  const pinchKey = h[9] ? String(h[9]).trim() : '';
  const pinch = Object.prototype.hasOwnProperty.call(PINCH_META, pinchKey) ? PINCH_META[pinchKey] : null;
  const hasSectorLine = Boolean(sectorName || mainlineBadge || assocMainlineBadge || sectorMeta || pinch);

  const badAlerts = [], warnAlerts = [];
  for (const a of (Array.isArray(h[2]) ? h[2] : [])) {
    const label = Array.isArray(a) && a[1] ? String(a[1]).trim() : '';
    if (label) (a[0] === 'bad' ? badAlerts : warnAlerts).push(label);
  }
  const hasBad = badAlerts.length > 0;
  const pills = [
    ...badAlerts.map((text) => ({ cls: 'bad', text })), ...warnAlerts.map((text) => ({ cls: 'warn', text })),
    ...(hasBad ? [] : (Array.isArray(h[3]) ? h[3] : []).map((x) => String(x || '').trim()).filter(Boolean)
      .map((text) => ({ cls: CORE_HIGHLIGHTS.has(text) ? 'core' : 'good', text }))),
  ].slice(0, 4);
  if (!pills.length) pills.push({ cls: 'mut', text: '平稳观察' });

  let pcPill = null;
  if (Array.isArray(pcBadge) && isFinite(Number(pcBadge[1])) && Number(pcBadge[1]) >= 75) {
    const pcSc = Number(pcBadge[1]), stRaw = String(pcBadge[0] || '').trim(), stShort = ({ BRICK: '砖', NEEDLE: '单针' }[stRaw] || stRaw);
    pcPill = { cls: pcSc >= 85 ? 'pc-s' : 'pc-a', text: `${pcSc >= 85 ? '✦ 完美图' : '◇ 准完美'}${stShort ? `·${stShort}` : ''}` };
  }

  const summary = (h[4] ? String(h[4]).trim() : '') || (c.grade_reason ? String(c.grade_reason).trim() : '');
  const capScore = Array.isArray(cleanCap) ? fmtNum1(cleanCap[0]) : '';
  const capGrade = Array.isArray(cleanCap) && cleanCap[1] ? String(cleanCap[1]).trim().toUpperCase() : '';
  const cleanCapText = capScore ? `精纯软封顶 ${capScore}${capGrade ? ` ${capGrade}` : ''}` : '';
  const ss = c.strat_scores && typeof c.strat_scores === 'object' ? c.strat_scores : null;
  const topStrats = !ss ? [] : STRAT_LABELS
    .filter(([k]) => ss[k] != null && ss[k] !== '' && isFinite(Number(ss[k])))
    .map(([key, label]) => ({ key, label, num: Number(ss[key]) })).sort((a, b) => b.num - a.num).slice(0, 2)
    .map(({ key, label, num }) => ({ key, label, score: num.toFixed(1), text: `${label} ${num.toFixed(1)}` }));
  const asofRaw = String(asof || '').trim(), asofShort = /^\d{4}-\d{2}-\d{2}$/.test(asofRaw) ? asofRaw.slice(5) : asofRaw;

  return {
    code6: code, name, score, grade, rankText, v7ShadowText, wavePill,
    hasSectorLine, sectorName, mainlineBadge, mainlineGrade, assocMainlineBadge, assocMainlineGrade,
    sectorMeta, pinch, hasBad, pills, pcPill, summary, cleanCapText, topStrats, asofText: asofShort ? `${asofShort}收盘` : '',
  };
}

function fitAxis(primary, flipped, size, view) {
  const flip = primary + size > view - VIEWPORT_MARGIN, max = Math.max(VIEWPORT_MARGIN, view - size - VIEWPORT_MARGIN);
  return [Math.round(Math.min(Math.max(VIEWPORT_MARGIN, flip ? flipped : primary), max)), flip];
}
export function computeCardPosition(anchorRect, cardSize, viewport) {
  const a = anchorRect || { left: 0, top: 0, right: 0, bottom: 0 };
  const cw = Math.max(0, Number(cardSize?.width) || 0), ch = Math.max(0, Number(cardSize?.height) || 0);
  const vw = Math.max(0, Number(viewport?.width) || 0), vh = Math.max(0, Number(viewport?.height) || 0);
  const [left, flipX] = fitAxis(Number(a.left) || 0, (Number(a.right) || Number(a.left) || 0) - cw, cw, vw);
  const [top, flipY] = fitAxis((Number(a.bottom) || 0) + ANCHOR_GAP, (Number(a.top) || 0) - ch - ANCHOR_GAP, ch, vh);
  return { left, top, flipX, flipY };
}

function readHoverPref() {
  try { for (const k of LS_HOVER_KEYS) { const v = localStorage.getItem(k); if (v === 'off' || v === 'on') return v; } } catch { /* 忽略 */ }
  return 'on';
}
const writeHoverPref = (val) => { const n = val === 'off' ? 'off' : 'on'; try { for (const k of LS_HOVER_KEYS) localStorage.setItem(k, n); } catch { /* 忽略 */ } };
function addEl(parent, tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  parent.appendChild(n);
  return n;
}
const addSpan = (p, v, cls, text = v) => v && addEl(p, 'span', cls, text);
function fallbackNameOf(anchor) {
  if (!anchor) return '';
  const dn = (anchor.getAttribute?.('data-open-name') || '').trim();
  if (dn) return dn;
  const txt = String(anchor.textContent || '').trim();
  return txt && txt.length <= 10 && !/^\d{6}/.test(txt) ? txt : '';
}

function renderCardDom(cardEl, m) {
  cardEl.textContent = '';
  cardEl.classList.toggle('has-bad', !!m.hasBad);
  const l1 = addEl(cardEl, 'div', 'hc-l1'), titleWrap = addEl(l1, 'div', 'hc-title');
  addEl(titleWrap, 'span', 'hc-name', m.name); addEl(titleWrap, 'span', 'hc-code', m.code6);
  const scoreWrap = addEl(l1, 'div', 'hc-score-grp');
  addEl(scoreWrap, 'span', 'hc-score', m.score);
  addSpan(scoreWrap, m.grade, `hc-grade g-${m.grade}`);
  addSpan(scoreWrap, m.rankText, 'hc-rank');
  addSpan(scoreWrap, m.v7ShadowText, 'hc-v7');
  addSpan(scoreWrap, m.wavePill, `hc-pill ${m.wavePill?.cls}`, m.wavePill?.text);
  if (m.hasSectorLine) {
    const l2 = addEl(cardEl, 'div', 'hc-l2');
    addSpan(l2, m.sectorName, 'hc-sec-name');
    addSpan(l2, m.mainlineBadge, mlCssCls(m.mainlineGrade));
    addSpan(l2, m.assocMainlineBadge, mlCssCls(m.assocMainlineGrade));
    addSpan(l2, m.sectorMeta, 'hc-sec-meta');
    addSpan(l2, m.pinch, `hc-pill hc-pinch ${m.pinch?.cls}`, m.pinch?.text);
  }
  const l3 = addEl(cardEl, 'div', 'hc-l3');
  if (!(m.pcPill && m.pills.length === 1 && m.pills[0].cls === 'mut')) {
    for (const p of m.pills) addEl(l3, 'span', `hc-pill ${p.cls}`, p.text);
  }
  addSpan(l3, m.pcPill, `hc-pill ${m.pcPill?.cls}`, m.pcPill?.text);
  if (m.summary) addEl(cardEl, 'div', 'hc-l4', m.summary);
  const l5 = addEl(cardEl, 'div', 'hc-l5'), ftLeft = addEl(l5, 'div', 'hc-ft-left');
  addSpan(ftLeft, m.cleanCapText, 'hc-cap');
  for (const s of m.topStrats) addEl(ftLeft, 'span', 'hc-strat', s.text);
  addSpan(l5, m.asofText, 'hc-asof');
}

export function initStockHoverCard(opts) {
  const cfg = opts || {};
  const noteModeOn = typeof cfg.noteModeOn === 'function' ? cfg.noteModeOn : () => false;
  const fetchImpl = typeof cfg.fetchImpl === 'function' ? cfg.fetchImpl : fetch;
  const showDelayMs = Number(cfg.showDelayMs) >= 0 ? Number(cfg.showDelayMs) : SHOW_DELAY_MS;
  const hideGraceMs = Number(cfg.hideGraceMs) >= 0 ? Number(cfg.hideGraceMs) : HIDE_GRACE_MS;

  let enabled = readHoverPref() !== 'off', disabledBy404 = false, pcDisabledBy404 = false, reqSeq = 0;
  let activeController = null, showTimer = null, hideTimer = null, currentAnchor = null, pointerInCard = false, destroyed = false;
  const cache = Object.create(null), suppressedTitles = [], pcCache = { at: 0, badges: null, inflight: null };

  let cardEl = document.getElementById(CARD_ID);
  if (!cardEl) {
    cardEl = document.createElement('div');
    cardEl.id = CARD_ID; cardEl.className = 'hc-card'; cardEl.setAttribute('data-un', '1');
    cardEl.setAttribute('role', 'tooltip'); cardEl.hidden = true;
    document.body.appendChild(cardEl);
  }

  const clearTimers = () => { if (showTimer != null) { clearTimeout(showTimer); showTimer = null; } if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; } };
  const abortInFlight = () => { if (!activeController) return; try { activeController.abort(); } catch { /* 忽略 */ } activeController = null; };
  const restoreTitles = () => { while (suppressedTitles.length) { const it = suppressedTitles.pop(); it?.el?.setAttribute?.('title', it.title); } };
  function suppressTitles(anchor, rawTarget) {
    for (const start of [rawTarget, anchor]) {
      for (let cur = start, steps = 0; cur && steps < 40; cur = cur.parentElement, steps++) {
        if (cur.hasAttribute?.('title') && !suppressedTitles.some((x) => x.el === cur)) {
          suppressedTitles.push({ el: cur, title: cur.getAttribute('title') ?? '' });
          cur.removeAttribute('title');
        }
        if (cur === document.body || cur === document.documentElement) break;
      }
    }
  }
  function hide() { clearTimers(); abortInFlight(); reqSeq += 1; pointerInCard = false; currentAnchor = null; cardEl.hidden = true; restoreTitles(); }
  function positionCard(anchor) {
    const rect = anchor?.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: 0, top: 0, right: 0, bottom: 0 };
    cardEl.hidden = false;
    const cRect = cardEl.getBoundingClientRect ? cardEl.getBoundingClientRect() : { width: 340, height: 150 };
    const vp = { width: (typeof window !== 'undefined' && window.innerWidth) || 1280, height: (typeof window !== 'undefined' && window.innerHeight) || 800 };
    const pos = computeCardPosition(rect, { width: cRect.width || 340, height: cRect.height || 150 }, vp);
    cardEl.style.left = `${pos.left}px`; cardEl.style.top = `${pos.top}px`; cardEl.dataset.flipY = pos.flipY ? '1' : '0';
  }
  function ensurePcBadges(anchor, code6, entry) {
    if (destroyed || pcDisabledBy404 || pcCache.inflight || (pcCache.badges && (Date.now() - pcCache.at) < CACHE_TTL_MS)) return;
    pcCache.inflight = Promise.resolve()
      .then(() => fetchImpl('/api/p/perfect_chart/badges', { cache: 'no-store' }))
      .then((res) => (!res ? null : res.status === 404 ? (pcDisabledBy404 = true, null) : (res.ok ? res.json() : null)))
      .then((d) => {
        if (d?.available && d.badges) {
          pcCache.at = Date.now(); pcCache.badges = d.badges;
          if (!destroyed && anchor === currentAnchor && !cardEl.hidden && d.badges[code6]) showWithData(anchor, code6, entry);
        }
      }).catch(() => {}).finally(() => { pcCache.inflight = null; });
  }
  function showWithData(anchor, code6, entry) {
    if (destroyed || !enabled || disabledBy404 || noteModeOn() || anchor !== currentAnchor) return;
    if (!entry?.hit) { hide(); return; }
    const pcBadge = (pcCache.badges && (Date.now() - pcCache.at) < CACHE_TTL_MS) ? (pcCache.badges[code6] || null) : null;
    renderCardDom(cardEl, buildHoverCardModel(code6, entry.hit, entry.card, entry.cleanCap, entry.asof, fallbackNameOf(anchor), pcBadge));
    positionCard(anchor);
    if (!pcBadge) ensurePcBadges(anchor, code6, entry);
  }
  function triggerShow(anchor, code6) {
    showTimer = null;
    if (destroyed || !enabled || disabledBy404 || noteModeOn() || anchor !== currentAnchor) return;
    if (anchor?.isConnected === false) { hide(); return; }
    const cached = cache[code6];
    if (cached && (Date.now() - cached.at) < CACHE_TTL_MS) { showWithData(anchor, code6, cached); return; }
    abortInFlight();
    const seq = ++reqSeq, signal = typeof AbortController === 'function' ? (activeController = new AbortController()).signal : undefined;
    Promise.resolve()
      .then(() => fetchImpl(`/api/p/score/hints_map?codes=${encodeURIComponent(code6)}`, { cache: 'no-store', signal }))
      .then((res) => (!res ? null : res.status === 404 ? (disabledBy404 = true, hide(), null) : (!res.ok ? (seq === reqSeq && hide(), null) : res.json())))
      .then((data) => {
        if (seq !== reqSeq || destroyed || anchor !== currentAnchor) return;
        if (!data?.available) { hide(); return; }
        const entry = { at: Date.now(), hit: data.map?.[code6] || null, card: data.cards?.[code6] || null, cleanCap: data.clean_caps?.[code6] || null, asof: data.asof || '' };
        cache[code6] = entry; showWithData(anchor, code6, entry);
      }).catch(() => { if (seq === reqSeq) hide(); });
  }

  const scheduleGraceHide = () => { if (hideTimer != null) clearTimeout(hideTimer); hideTimer = setTimeout(() => { hideTimer = null; if (!pointerInCard) hide(); }, hideGraceMs); };
  function onMouseOver(event) {
    if (destroyed || !enabled || disabledBy404) return;
    if (noteModeOn()) { if (currentAnchor || !cardEl.hidden) hide(); return; }
    const target = event?.target;
    if (!target) return;
    if (cardEl === target || cardEl.contains?.(target)) { pointerInCard = true; if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; } return; }
    const anchor = target.closest?.('[data-open-kline]') || null;
    if (!anchor || anchor.hasAttribute?.('data-no-hover-card') || anchor.closest?.('[data-no-hover-card],.sel-bcard')) { if (currentAnchor || !cardEl.hidden) hide(); return; }
    const code6 = isStockSymbol(anchor.getAttribute?.('data-open-kline') || '');
    if (!code6) return;
    if (anchor === currentAnchor) { if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; } suppressTitles(anchor, target); return; }
    clearTimers(); abortInFlight(); restoreTitles(); suppressTitles(anchor, target);
    currentAnchor = anchor; showTimer = setTimeout(() => triggerShow(anchor, code6), showDelayMs);
  }
  function onMouseOut(event) {
    if (destroyed || !currentAnchor) return;
    const target = event?.target, rel = event?.relatedTarget;
    if (target && currentAnchor.contains && !currentAnchor.contains(target)) return;
    if (rel && (currentAnchor.contains?.(rel) || cardEl.contains?.(rel))) return;
    cardEl.hidden ? hide() : scheduleGraceHide();
  }
  const onCardEnter = () => { pointerInCard = true; if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; } };
  const onCardLeave = (ev) => { pointerInCard = false; if (!(ev?.relatedTarget && currentAnchor?.contains?.(ev.relatedTarget))) scheduleGraceHide(); };
  const onKeyDown = (ev) => { if (ev?.key === 'Escape') hide(); };
  const onVisibilityChange = () => { if (document.visibilityState !== 'visible') hide(); };

  const bindings = [
    [document, 'mouseover', onMouseOver, true], [document, 'mouseout', onMouseOut, true], [document, 'click', hide, true],
    [document, 'contextmenu', hide, true], [document, 'scroll', hide, true], [document, 'dragstart', hide, true],
    [document, 'keydown', onKeyDown, true], [document, 'visibilitychange', onVisibilityChange, false],
    [cardEl, 'mouseenter', onCardEnter, false], [cardEl, 'mouseleave', onCardLeave, false],
  ];
  if (typeof window !== 'undefined' && window.addEventListener) bindings.push([window, 'blur', hide, false]);
  for (const [el, evt, fn, cap] of bindings) el.addEventListener(evt, fn, cap);

  let hoverPill = null;
  const seg = document.getElementById('hover-seg');
  if (seg?.querySelectorAll) {
    const btns = [...seg.querySelectorAll('button[data-hover]')];
    const syncSeg = () => {
      const cur = enabled ? 'on' : 'off';
      for (const b of btns) { const on = b.dataset.hover === cur; b.classList.toggle('active', on); b.setAttribute('aria-pressed', on ? 'true' : 'false'); }
      hoverPill?.update?.();
    };
    for (const b of btns) b.onclick = () => { const next = b.dataset.hover === 'off' ? 'off' : 'on'; enabled = next !== 'off'; writeHoverPref(next); if (!enabled) hide(); syncSeg(); };
    syncSeg();
    if (typeof cfg.attachSegPill === 'function') { hoverPill = cfg.attachSegPill(seg); if (Array.isArray(cfg.segPills) && hoverPill) cfg.segPills.push(hoverPill); }
  }

  function destroy() { if (destroyed) return; destroyed = true; hide(); for (const [el, evt, fn, cap] of bindings) el.removeEventListener(evt, fn, cap); }
  return {
    hide, destroy, isEnabled: () => enabled && !disabledBy404, getCardEl: () => cardEl,
    setEnabled: (on) => { enabled = !!on; writeHoverPref(enabled ? 'on' : 'off'); if (!enabled) hide(); },
  };
}
