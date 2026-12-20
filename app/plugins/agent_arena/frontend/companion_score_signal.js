// app/plugins/agent_arena/frontend/companion_score_signal.js · 零 LLM K线评分/排雷信号门控（防剧透 / 1500ms防抖 / 冷却去重 / <=260字追问摘要）
export const KLINE_SCORE_SIGNAL_EVENT = 'panel:kline-score-signals';
export const SCORE_SIGNAL_DWELL_MS = 1500;
export const SCORE_SIGNAL_COOLDOWN_MS = 10 * 60 * 1000;
export const HANDOFF_MAX_CHARS = 260;
const COOLDOWN_CAP = 100;
const STRONG_SCORE_MIN = 75;
const STRONG_ML = new Set(['S', 'A']);
const RISK_PINCH = new Set(['head', 'red']);

const normCode = (raw) => String(raw || '').trim().toUpperCase();
const trimText = (raw, maxLen = 18) => {
  const s = String(raw || '').replace(/\s+/g, ' ').trim();
  return s.length > maxLen ? `${s.slice(0, maxLen - 1)}…` : s;
};
const toNum = (v) => {
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

export function capHandoffPrompt(text, maxChars = HANDOFF_MAX_CHARS) {
  const s = String(text || '').replace(/\s+/g, ' ').trim();
  const cap = Math.max(16, Number(maxChars) || HANDOFF_MAX_CHARS);
  if (s.length <= cap) return s;
  return `${s.slice(0, cap - 1).trimEnd()}…`;
}

function getHeldInfo(heldCodes, code) {
  if (!heldCodes || !code) return null;
  if (heldCodes instanceof Set) return heldCodes.has(code) ? { held: true, pnlPct: null } : null;
  if (Array.isArray(heldCodes)) {
    for (const it of heldCodes) {
      if (typeof it === 'string' && normCode(it) === code) return { held: true, pnlPct: null };
      if (it && typeof it === 'object' && normCode(it.ts_code || it.code) === code) {
        return { held: true, pnlPct: toNum(it.pnl_pct ?? it.unrealized_pct) };
      }
    }
    return null;
  }
  if (typeof heldCodes === 'object' && Object.prototype.hasOwnProperty.call(heldCodes, code)) {
    const v = heldCodes[code];
    return { held: true, pnlPct: typeof v === 'object' ? toNum(v?.pnl_pct ?? v?.unrealized_pct) : null };
  }
  return null;
}

export function evaluateScoreSignal(rawSig, opts = {}) {
  const sig = rawSig && typeof rawSig === 'object' ? rawSig : null;
  if (!sig || sig.cleared || sig.isReplay || sig.blindMode || opts.isReplay || opts.blindMode) return null;
  const code = normCode(sig.code);
  if (!code) return null;
  const curCode = normCode(opts.currentCode);
  if (curCode && curCode !== code) return null;

  const scoreNum = toNum(sig.score);
  const grade = String(sig.grade || '').trim().toUpperCase();
  const mlGrade = String(sig.mainlineGrade || '').trim().toUpperCase().slice(0, 1);
  const pinch = String(sig.pinch || '').trim().toLowerCase();
  const coolRem = Math.max(0, Math.floor(toNum(sig.coolRem) || 0));
  const hasBad = Boolean(sig.hasBad);
  const badAlerts = (Array.isArray(sig.badAlerts) ? sig.badAlerts : []).map((x) => trimText(x, 16)).filter(Boolean);
  const warnAlerts = (Array.isArray(sig.warnAlerts) ? sig.warnAlerts : []).map((x) => trimText(x, 16)).filter(Boolean);
  const highlights = (Array.isArray(sig.highlights) ? sig.highlights : []).map((x) => trimText(x, 16)).filter(Boolean);

  const hasHighScore = scoreNum !== null && scoreNum >= STRONG_SCORE_MIN;
  const hasStrongMl = STRONG_ML.has(mlGrade);
  const strongBull = hasHighScore || hasStrongMl;
  const strongRisk = hasBad || RISK_PINCH.has(pinch) || coolRem > 0;
  const heldInfo = getHeldInfo(opts.heldCodes, code);
  const holdingRisk = Boolean(heldInfo && strongRisk);
  if (!(strongBull && strongRisk) && !holdingRisk) return null;

  const bullTag = hasHighScore
    ? `v6 ${Math.round(scoreNum)}`
    : (hasStrongMl ? `主线${mlGrade}` : (highlights[0] || (scoreNum !== null ? `v6 ${Math.round(scoreNum)}` : '持仓中')));
  let riskTag = '';
  let riskKind = '';
  if (badAlerts[0]) { riskTag = badAlerts[0]; riskKind = 'bad'; }
  else if (pinch === 'red') { riskTag = '硬排雷红灯'; riskKind = 'red'; }
  else if (pinch === 'head') { riskTag = '冲刺防A杀'; riskKind = 'head'; }
  else if (coolRem > 0) { riskTag = `冷却剩${coolRem}天`; riskKind = 'cool'; }
  else if (warnAlerts[0]) { riskTag = warnAlerts[0]; riskKind = 'warn'; }
  else return null;

  const name = trimText(sig.name, 12);
  const asof = String(sig.asof || '').trim();
  const isHoldAlert = holdingRisk;
  const icon = isHoldAlert ? '🛡️' : '⚡';
  const kindLabel = isHoldAlert ? '风险提示' : '信号分歧';
  const toneCls = (hasBad || pinch === 'red') ? 'is-bad' : 'is-warn';
  const text = `${bullTag} vs ${riskTag}`;
  const conflictSignature = `${isHoldAlert ? 'hold' : 'div'}:${hasHighScore ? `s${Math.floor(scoreNum / 5) * 5}` : `m${mlGrade}`}|${riskKind}:${coolRem}`;

  const pnlTxt = (heldInfo && heldInfo.pnlPct !== null)
    ? `，持仓浮盈亏${heldInfo.pnlPct >= 0 ? '+' : ''}${heldInfo.pnlPct.toFixed(1)}%`
    : (heldInfo ? '，当前持仓中' : '');
  const scoreTxt = scoreNum !== null ? `v6 ${scoreNum.toFixed(1)}${grade ? `(${grade})` : ''}` : (grade ? `${grade}级` : '');
  const extraBull = hasHighScore && hasStrongMl ? `·主线${mlGrade}` : (highlights[0] && highlights[0] !== bullTag ? `·${highlights[0]}` : '');
  const rawPrompt = `请看 ${code}${name ? ` ${name}` : ''}${asof ? ` (${asof})` : ''}：${scoreTxt ? `${scoreTxt}，` : ''}${bullTag}${extraBull} vs ${riskTag}${pnlTxt}。请结合规则解读这个${kindLabel}和1R风控。`;
  return {
    code,
    name,
    asof,
    icon,
    kind_label: kindLabel,
    toneCls,
    text,
    bullTag,
    riskTag,
    conflictSignature,
    isHoldingAlert: isHoldAlert,
    isReplay: false,
    blindMode: false,
    handoffPrompt: capHandoffPrompt(rawPrompt, HANDOFF_MAX_CHARS),
  };
}

export function createScoreSignalGate(opts = {}) {
  const nowFn = opts.nowFn || (() => Date.now());
  const setTimer = opts.setTimer || ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = opts.clearTimer || ((id) => clearTimeout(id));
  const dwellMs = opts.dwellMs !== undefined ? Math.max(0, Number(opts.dwellMs) || 0) : SCORE_SIGNAL_DWELL_MS;
  const cooldownMs = opts.cooldownMs !== undefined ? Math.max(0, Number(opts.cooldownMs) || 0) : SCORE_SIGNAL_COOLDOWN_MS;
  const getContext = typeof opts.getContext === 'function' ? opts.getContext : () => ({});
  const onSignal = typeof opts.onSignal === 'function' ? opts.onSignal : () => {};
  const onClear = typeof opts.onClear === 'function' ? opts.onClear : () => {};

  let latestSeq = -1;
  let pendingTimer = null;
  let activeSignal = null;
  const cooldownMap = new Map();

  function cancelPending() {
    if (pendingTimer) { clearTimer(pendingTimer); pendingTimer = null; }
  }
  function clearActive(notify = true) {
    cancelPending();
    if (activeSignal) {
      activeSignal = null;
      if (notify) onClear();
    }
  }
  function recordCooldown(key, ts) {
    if (cooldownMap.has(key)) cooldownMap.delete(key);
    cooldownMap.set(key, ts);
    while (cooldownMap.size > COOLDOWN_CAP) {
      cooldownMap.delete(cooldownMap.keys().next().value);
    }
  }
  function handleEvent(evOrDetail) {
    const detail = (evOrDetail && typeof evOrDetail === 'object' && 'detail' in evOrDetail) ? evOrDetail.detail : evOrDetail;
    if (!detail || typeof detail !== 'object') return false;
    const seq = toNum(detail.seq);
    if (detail.cleared || detail.isReplay || detail.blindMode) {
      if (seq !== null && seq > latestSeq) latestSeq = seq;
      clearActive(true);
      return false;
    }
    if (seq !== null && latestSeq >= 0 && seq <= latestSeq) return false;
    if (seq !== null) latestSeq = seq;

    const ctx = getContext() || {};
    if (ctx.arenaDisabled) { clearActive(true); return false; }
    const evaluated = evaluateScoreSignal(detail, ctx);
    if (!evaluated) {
      cancelPending();
      if (activeSignal && normCode(detail.code) === activeSignal.code) clearActive(true);
      return false;
    }
    const cdKey = `${evaluated.code}|${evaluated.conflictSignature}`;
    const lastTs = cooldownMap.get(cdKey);
    if (lastTs !== undefined && nowFn() - lastTs < cooldownMs) return false;

    cancelPending();
    const commit = () => {
      pendingTimer = null;
      const liveCtx = getContext() || {};
      if (liveCtx.arenaDisabled || liveCtx.isReplay || liveCtx.blindMode) { clearActive(true); return; }
      const liveCode = normCode(liveCtx.currentCode);
      if (liveCode && liveCode !== evaluated.code) return;
      recordCooldown(cdKey, nowFn());
      activeSignal = evaluated;
      onSignal(evaluated);
    };
    if (dwellMs <= 0) commit();
    else pendingTimer = setTimer(commit, dwellMs);
    return true;
  }

  return {
    handleEvent,
    getActive: () => activeSignal,
    clear: () => clearActive(false),
    destroy: () => { cancelPending(); activeSignal = null; cooldownMap.clear(); },
  };
}
