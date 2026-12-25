// app/plugins/agent_arena/frontend/campaign_replay_player.js · 零消耗纯本地战役回放状态机、同场多宠热切缓存与横向对比联动控制器
import {
  drawCampaignCompareEquityChart, drawCampaignEquityChart, drawCampaignKlineChart,
  formatEquityHoverText, formatKlineHoverText, hitTestSeriesX,
} from './campaign_replay_chart.js?v=0.9.2';
import { buildCompareEquityTrack, formatCompareEquityHoverText } from './campaign_compare_view.js?v=0.9.2';
import { matchCatFilter, resolveReplaySiblings } from './campaign_detail_view.js?v=0.9.2';
import { emitArenaToast } from './spectate_handshake.js?v=0.9.2';

const SPEEDS = [0.5, 1, 2, 4];
const detailKeyOf = (aid, uid) => `${String(aid || '').trim()}::${String(uid || '').trim()}`;

export function stopReplayTimer(card) {
  const rp = card._campReplay;
  if (rp?.timer) {
    clearInterval(rp.timer);
    rp.timer = null;
  }
  if (rp) rp.playing = false;
}

export function closeCampaignDetail(card) {
  stopReplayTimer(card);
  card._campReplay = null;
  if (card._activeId && card._state?.active_agent_id && card._activeId !== card._state.active_agent_id && typeof card._loadAll === 'function') {
    card._render?.();
    void card._loadAll(true);
    return;
  }
  card._render?.();
}

function mergeCohortSiblings(existing, incoming, curAid, curUid) {
  const inc = Array.isArray(incoming) ? incoming : [];
  if (Array.isArray(existing) && existing.length > 0) {
    const incByKey = new Map(inc.map((s) => [detailKeyOf(s.agent_id, s.replay_uid), s]));
    return existing.map((s, idx) => {
      const fresh = incByKey.get(detailKeyOf(s.agent_id, s.replay_uid));
      const row = fresh ? { ...s, ...fresh } : { ...s };
      row.slot_idx = Number(s.slot_idx ?? idx);
      row.is_current = row.agent_id === curAid && row.replay_uid === curUid;
      return row;
    });
  }
  const seenAid = new Set();
  const locked = [];
  for (const s of inc) {
    const aid = String(s?.agent_id || '').trim();
    if (!aid || seenAid.has(aid)) continue;
    seenAid.add(aid);
    locked.push({
      ...s,
      slot_idx: Number(s.slot_idx ?? locked.length),
      is_current: aid === curAid && s.replay_uid === curUid,
    });
  }
  return locked;
}

function pickSelectedStock(detail, preferredCode = '') {
  const stocks = Array.isArray(detail?.stocks) ? detail.stocks : [];
  const tl = Array.isArray(detail?.timeline) ? detail.timeline : [];
  const pref = String(preferredCode || '').trim().toUpperCase();
  if (pref && (stocks.some((s) => s.ts_code === pref) || tl.some((r) => r.is_trade && r.ts_code === pref))) {
    return pref;
  }
  const firstTrade = tl.find((r) => r.is_trade);
  return stocks[0]?.ts_code || firstTrade?.ts_code || '';
}

function applyLoadedDetailToState(card, detail, aid, uid, opts = {}) {
  const rp = card._campReplay;
  if (!rp) return;
  const tl = Array.isArray(detail?.timeline) ? detail.timeline : [];
  const stocks = Array.isArray(detail?.stocks) ? detail.stocks : [];
  rp.agentId = aid;
  rp.replayUid = uid;
  rp.loading = false;
  rp.error = '';
  rp.switchingKey = '';
  rp.detail = detail;
  rp.detailCache.set(detailKeyOf(aid, uid), detail);
  rp.cohortSiblings = mergeCohortSiblings(rp.cohortSiblings, detail?.siblings, aid, uid);
  rp.selectedCode = pickSelectedStock(detail, opts.preferredCode ?? rp.selectedCode);
  rp.klineHoverIdx = -1;
  rp.eqHoverIdx = -1;
  if (card._activeId !== aid) card._activeId = aid;
  if (rp.filterCode && rp.filterCode !== 'all' && !stocks.some((s) => s.ts_code === rp.filterCode)) {
    rp.filterCode = 'all';
  }
  if (Number.isInteger(opts.jumpIdx) && tl.length) {
    const clamped = Math.max(0, Math.min(tl.length - 1, opts.jumpIdx));
    rp.cursorIdx = clamped;
    rp.ledgerTab = 'timeline';
    const hitEv = tl[clamped];
    if (hitEv && !matchCatFilter(hitEv, rp.filterCat)) rp.filterCat = 'all';
    if (hitEv?.ts_code && stocks.some((s) => s.ts_code === hitEv.ts_code)) rp.selectedCode = hitEv.ts_code;
  } else {
    rp.cursorIdx = tl.length ? tl.length - 1 : -1;
  }
}

export async function openCampaignDetail(card, agentId, replayUid) {
  const aid = String(agentId || card._activeId || '').trim();
  const uid = String(replayUid || '').trim();
  if (!aid || !uid) return;
  stopReplayTimer(card);
  card._tab = 'campaign';
  if (card._activeId !== aid) card._activeId = aid;
  const reqSeq = 1;
  const rp = {
    agentId: aid,
    replayUid: uid,
    reqSeq,
    loading: true,
    error: '',
    switchingKey: '',
    detail: null,
    detailCache: new Map(),
    inflightMap: new Map(),
    cohortSiblings: [],
    viewMode: 'single',
    cmpBenchMode: 'sh',
    cmpFilterCat: 'all',
    cmpHoverIdx: -1,
    cmpModel: null,
    cmpLoadingPeers: false,
    cmpFailedCount: 0,
    cmpPrefetchPromise: null,
    cursorIdx: -1,
    playing: false,
    speed: 1,
    timer: null,
    selectedCode: '',
    filterCat: 'all',
    filterCode: 'all',
    ledgerTab: 'timeline',
    benchMode: 'sh',
    klineHoverIdx: -1,
    eqHoverIdx: -1,
    klineModel: null,
    eqModel: null,
  };
  card._campReplay = rp;
  card._render?.();
  try {
    const detail = await fetchDetailDedup(card, rp, aid, uid, true);
    if (card._unmounted || card._campReplay !== rp || rp.reqSeq !== reqSeq) return;
    applyLoadedDetailToState(card, detail, aid, uid);
    card._render?.();
  } catch (err) {
    if (card._unmounted || card._campReplay !== rp || rp.reqSeq !== reqSeq) return;
    rp.loading = false;
    rp.error = `加载战役详情失败：${err?.message || err}`;
    card._render?.();
    emitArenaToast(rp.error);
  }
}

function fetchDetailDedup(card, rp, aid, uid, includeSiblings = false) {
  const key = detailKeyOf(aid, uid);
  if (rp.detailCache?.has(key)) return Promise.resolve(rp.detailCache.get(key));
  if (!rp.inflightMap) rp.inflightMap = new Map();
  if (rp.inflightMap.has(key)) return rp.inflightMap.get(key);
  const qs = includeSiblings ? '' : '?include_siblings=0';
  const p = card._ctx.api.get(`/seats/${encodeURIComponent(aid)}/campaigns/${encodeURIComponent(uid)}/detail${qs}`)
    .then((det) => {
      if (!card._unmounted && card._campReplay === rp && det) rp.detailCache.set(key, det);
      return det;
    })
    .finally(() => { rp.inflightMap?.delete(key); });
  rp.inflightMap.set(key, p);
  return p;
}

export async function switchReplaySibling(card, targetAgentId, targetReplayUid, opts = {}) {
  const rp = card._campReplay;
  const aid = String(targetAgentId || '').trim();
  const uid = String(targetReplayUid || '').trim();
  if (!rp || !aid || !uid) return;
  stopReplayTimer(card);
  const key = detailKeyOf(aid, uid);
  const prevCode = opts.preferredCode || rp.selectedCode || '';
  rp.viewMode = 'single';
  const nextSeq = Number(rp.reqSeq || 0) + 1;
  rp.reqSeq = nextSeq;

  const cached = rp.detailCache?.get?.(key);
  if (cached) {
    applyLoadedDetailToState(card, cached, aid, uid, { preferredCode: prevCode, jumpIdx: opts.jumpIdx });
    card._render?.();
    if (Number.isInteger(opts.jumpIdx)) {
      const rowEl = card._view?.querySelector?.(`[data-aa-tl-idx="${rp.cursorIdx}"]`);
      rowEl?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    }
    return;
  }

  rp.switchingKey = key;
  card._render?.();
  try {
    const detail = await fetchDetailDedup(card, rp, aid, uid, !rp.cohortSiblings?.length);
    if (card._unmounted || card._campReplay !== rp || rp.reqSeq !== nextSeq) return;
    applyLoadedDetailToState(card, detail, aid, uid, { preferredCode: prevCode, jumpIdx: opts.jumpIdx });
    card._render?.();
    if (Number.isInteger(opts.jumpIdx)) {
      const rowEl = card._view?.querySelector?.(`[data-aa-tl-idx="${rp.cursorIdx}"]`);
      rowEl?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    }
  } catch (err) {
    if (card._unmounted || card._campReplay !== rp || rp.reqSeq !== nextSeq) return;
    rp.switchingKey = '';
    card._render?.();
    emitArenaToast(`切换伙伴战报失败：${err?.message || err}`);
  }
}

export async function ensureCompareDetailsLoaded(card) {
  const rp = card._campReplay;
  if (!rp || !rp.detail) return;
  if (!rp.detailCache) rp.detailCache = new Map();
  if (rp.detail.agent_id && rp.detail.replay_uid) {
    rp.detailCache.set(detailKeyOf(rp.detail.agent_id, rp.detail.replay_uid), rp.detail);
  }
  const sibs = resolveReplaySiblings(rp);
  const missing = sibs.filter((s) => s.agent_id && s.replay_uid && !rp.detailCache.has(detailKeyOf(s.agent_id, s.replay_uid)));
  if (!missing.length) {
    rp.cmpLoadingPeers = false;
    rp.cmpFailedCount = 0;
    return;
  }
  rp.cmpFailedCount = 0;
  if (!rp.cmpLoadingPeers) {
    rp.cmpLoadingPeers = true;
    card._render?.();
  }
  const results = await Promise.allSettled(missing.map((s) => fetchDetailDedup(card, rp, s.agent_id, s.replay_uid, false)));
  if (card._unmounted || card._campReplay !== rp) return;
  const failed = results.filter((r) => r.status === 'rejected').length;
  rp.cmpFailedCount = failed;
  rp.cmpLoadingPeers = Boolean(rp.inflightMap?.size);
  card._render?.();
  if (failed > 0) emitArenaToast(`⚠️ 有 ${failed} 只同场伙伴逐笔明细加载失败，可点击「重试补齐」`);
}

export function drawReplayCharts(card) {
  const rp = card._campReplay;
  if (!rp || !rp.detail || card._unmounted) return;
  const cmpCanvas = card._view?.querySelector?.('[data-aa-rep-cmp-chart]');
  if (cmpCanvas) {
    const sibs = resolveReplaySiblings(rp);
    const track = buildCompareEquityTrack(sibs);
    rp.cmpModel = drawCampaignCompareEquityChart(cmpCanvas, track, {
      benchMode: rp.cmpBenchMode || 'sh',
      hoverIdx: rp.cmpHoverIdx,
      activeAgentId: rp.detail.agent_id || rp.agentId,
    });
    return;
  }
  const tl = rp.detail.timeline || [];
  const curEv = (rp.cursorIdx >= 0 && rp.cursorIdx < tl.length) ? tl[rp.cursorIdx] : null;
  const eqPts = rp.detail.equity_curve || [];
  const curEqIdx = curEv && Number(curEv.equity_idx) >= 0 ? Number(curEv.equity_idx) : (eqPts.length ? eqPts.length - 1 : -1);

  const kCanvas = card._view?.querySelector?.('[data-aa-rep-kline-chart]');
  if (kCanvas) {
    const code = rp.selectedCode || '';
    const stock = (rp.detail.stocks || []).find((s) => s.ts_code === code) || null;
    const bars = (rp.detail.kline_by_code || {})[code] || [];
    rp.klineModel = drawCampaignKlineChart(kCanvas, bars, stock?.markers || [], stock?.stop_levels || [], {
      cursorDate: curEv?.trade_date || '',
      cursorIdx: rp.cursorIdx,
      hoverIdx: rp.klineHoverIdx,
      emptyText: code ? `标的 ${code} 暂无历史日 K 数据` : '本局无交易标的日 K 记录',
    });
  }
  const eCanvas = card._view?.querySelector?.('[data-aa-rep-eq-chart]');
  if (eCanvas) {
    rp.eqModel = drawCampaignEquityChart(eCanvas, eqPts, tl, {
      cursorEqIdx: curEqIdx,
      cursorIdx: rp.cursorIdx,
      benchMode: rp.benchMode,
    });
  }
}

export function seekReplayCursor(card, nextIdx, opts = {}) {
  const rp = card._campReplay;
  const tl = rp?.detail?.timeline || [];
  if (!rp || !tl.length) return;
  const clamped = Math.max(0, Math.min(tl.length - 1, Number(nextIdx)));
  rp.cursorIdx = clamped;
  const ev = tl[clamped];
  if (ev?.ts_code && opts.syncStock !== false) {
    const hasStock = (rp.detail.stocks || []).some((s) => s.ts_code === ev.ts_code);
    if (hasStock) rp.selectedCode = ev.ts_code;
  }
  if (opts.pause !== false && rp.playing && opts.fromTimer !== true) stopReplayTimer(card);
  card._render?.();
  if (opts.scrollRow) {
    const rowEl = card._view?.querySelector?.(`[data-aa-tl-idx="${clamped}"]`);
    rowEl?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
  }
}

export function stepTradeCursor(card, dir) {
  const rp = card._campReplay;
  const tl = rp?.detail?.timeline || [];
  if (!rp || !tl.length) return;
  const tradeIdxs = tl.filter((r) => r.is_trade).map((r) => r.idx);
  if (!tradeIdxs.length) {
    emitArenaToast('本局暂无成交买卖记录可跳转');
    return;
  }
  const cur = rp.cursorIdx;
  let target = tradeIdxs[0];
  if (dir > 0) {
    target = tradeIdxs.find((i) => i > cur) ?? tradeIdxs[tradeIdxs.length - 1];
  } else {
    const prevs = tradeIdxs.filter((i) => i < cur);
    target = prevs.length ? prevs[prevs.length - 1] : tradeIdxs[0];
  }
  seekReplayCursor(card, target, { scrollRow: true, syncStock: true });
}

export function toggleReplayPlay(card) {
  const rp = card._campReplay;
  const tl = rp?.detail?.timeline || [];
  if (!rp || !tl.length) return;
  if (rp.playing) {
    stopReplayTimer(card);
    card._render?.();
    return;
  }
  if (rp.cursorIdx >= tl.length - 1 || rp.cursorIdx < 0) rp.cursorIdx = 0;
  rp.playing = true;
  const stepMs = Math.max(180, Math.round(900 / Number(rp.speed || 1)));
  rp.timer = setInterval(() => {
    if (card._unmounted || !card._campReplay || !card._campReplay.playing) {
      stopReplayTimer(card);
      return;
    }
    const next = card._campReplay.cursorIdx + 1;
    if (next >= tl.length) {
      stopReplayTimer(card);
      card._render?.();
      emitArenaToast('🏁 本地日志回放已完成（0 Token 消耗）');
      return;
    }
    seekReplayCursor(card, next, { fromTimer: true, syncStock: true });
  }, stepMs);
  card._render?.();
}

export function setReplaySpeed(card, speed) {
  const rp = card._campReplay;
  if (!rp) return;
  const val = SPEEDS.includes(Number(speed)) ? Number(speed) : 1;
  rp.speed = val;
  if (rp.playing) {
    stopReplayTimer(card);
    toggleReplayPlay(card);
  } else {
    card._render?.();
  }
}

export function handleReplayCanvasHover(card, ev) {
  const rp = card._campReplay;
  if (!rp || !rp.detail) return false;
  const cmpCanvas = ev.target?.closest?.('[data-aa-rep-cmp-chart]');
  if (cmpCanvas && rp.cmpModel?.points?.length) {
    const idx = hitTestSeriesX(rp.cmpModel.points, ev.clientX - cmpCanvas.getBoundingClientRect().left);
    if (idx !== rp.cmpHoverIdx) {
      rp.cmpHoverIdx = idx;
      drawReplayCharts(card);
      const lbl = card._view?.querySelector?.('[data-aa-rep-cmp-hover]');
      if (lbl) lbl.textContent = formatCompareEquityHoverText(rp.cmpModel.track, idx, rp.cmpBenchMode || 'sh');
    }
    return true;
  }
  if (rp.viewMode === 'compare' && rp.cmpHoverIdx !== -1) {
    rp.cmpHoverIdx = -1;
    drawReplayCharts(card);
    const lbl = card._view?.querySelector?.('[data-aa-rep-cmp-hover]');
    if (lbl && rp.cmpModel?.track) lbl.textContent = formatCompareEquityHoverText(rp.cmpModel.track, -1, rp.cmpBenchMode || 'sh');
  }
  const kCanvas = ev.target?.closest?.('[data-aa-rep-kline-chart]');
  if (kCanvas && rp.klineModel?.bars?.length) {
    const idx = hitTestSeriesX(rp.klineModel.bars, ev.clientX - kCanvas.getBoundingClientRect().left);
    if (idx !== rp.klineHoverIdx) {
      rp.klineHoverIdx = idx;
      drawReplayCharts(card);
      const bar = rp.klineModel.bars[idx]?.raw;
      const stock = (rp.detail.stocks || []).find((s) => s.ts_code === rp.selectedCode);
      const lbl = card._view?.querySelector?.('[data-aa-rep-kline-hover]');
      if (lbl) lbl.textContent = formatKlineHoverText(bar, stock?.markers || []);
    }
    return true;
  }
  const eCanvas = ev.target?.closest?.('[data-aa-rep-eq-chart]');
  if (eCanvas && rp.eqModel?.points?.length) {
    const idx = hitTestSeriesX(rp.eqModel.points, ev.clientX - eCanvas.getBoundingClientRect().left);
    if (idx !== rp.eqHoverIdx) {
      rp.eqHoverIdx = idx;
      const pt = rp.eqModel.points[idx]?.raw;
      const lbl = card._view?.querySelector?.('[data-aa-rep-eq-hover]');
      if (lbl) lbl.textContent = formatEquityHoverText(pt);
    }
    return true;
  }
  return false;
}

export function handleReplayCanvasClick(card, ev) {
  const rp = card._campReplay;
  if (!rp || !rp.detail) return false;
  const cmpCanvas = ev.target?.closest?.('[data-aa-rep-cmp-chart]');
  if (cmpCanvas && rp.cmpModel?.points?.length) {
    const idx = hitTestSeriesX(rp.cmpModel.points, ev.clientX - cmpCanvas.getBoundingClientRect().left);
    rp.cmpHoverIdx = idx;
    drawReplayCharts(card);
    const lbl = card._view?.querySelector?.('[data-aa-rep-cmp-hover]');
    if (lbl) lbl.textContent = formatCompareEquityHoverText(rp.cmpModel.track, idx, rp.cmpBenchMode || 'sh');
    return true;
  }
  const kCanvas = ev.target?.closest?.('[data-aa-rep-kline-chart]');
  if (kCanvas && rp.klineModel?.markers?.length) {
    const rect = kCanvas.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const hit = rp.klineModel.markers.find((m) => Math.hypot(m.x - mx, m.y - my) <= 13);
    if (hit && hit.raw?.timeline_idx != null) {
      seekReplayCursor(card, hit.raw.timeline_idx, { scrollRow: true, syncStock: false });
      return true;
    }
  }
  const eCanvas = ev.target?.closest?.('[data-aa-rep-eq-chart]');
  if (eCanvas && rp.eqModel?.points?.length) {
    const idx = hitTestSeriesX(rp.eqModel.points, ev.clientX - eCanvas.getBoundingClientRect().left);
    const tl = rp.detail.timeline || [];
    const hitTl = tl.find((r) => Number(r.equity_idx) >= idx) || tl[tl.length - 1];
    if (hitTl) {
      seekReplayCursor(card, hitTl.idx, { scrollRow: true, syncStock: true });
      return true;
    }
  }
  return false;
}

export async function handleReplayAction(card, act, actBtn) {
  if (act === 'open-campaign-detail') {
    await openCampaignDetail(card, actBtn.getAttribute('data-aa-agent') || card._activeId, actBtn.getAttribute('data-aa-replay-uid') || '');
    return true;
  }
  if (act === 'close-campaign-detail') {
    closeCampaignDetail(card);
    return true;
  }
  const rp = card._campReplay;
  if (!rp) return false;
  if (act === 'rep-toggle-play') { toggleReplayPlay(card); return true; }
  if (act === 'rep-prev-trade') { stepTradeCursor(card, -1); return true; }
  if (act === 'rep-next-trade') { stepTradeCursor(card, 1); return true; }
  if (act === 'rep-reset') { seekReplayCursor(card, 0, { scrollRow: true, syncStock: true }); return true; }
  if (act === 'rep-speed') { setReplaySpeed(card, Number(actBtn.getAttribute('data-aa-speed') || 1)); return true; }
  if (act === 'rep-jump-idx') { seekReplayCursor(card, Number(actBtn.getAttribute('data-aa-idx') || 0), { scrollRow: false, syncStock: true }); return true; }
  if (act === 'rep-pick-stock') {
    rp.selectedCode = actBtn.getAttribute('data-aa-code') || '';
    rp.klineHoverIdx = -1;
    card._render?.();
    return true;
  }
  if (act === 'rep-cat-filter') { rp.filterCat = actBtn.getAttribute('data-aa-cat') || 'all'; card._render?.(); return true; }
  if (act === 'rep-ledger-tab') { rp.ledgerTab = actBtn.getAttribute('data-aa-ltab') === 'ledger' ? 'ledger' : 'timeline'; card._render?.(); return true; }
  if (act === 'rep-toggle-bench') { rp.benchMode = rp.benchMode === 'off' ? 'sh' : 'off'; card._render?.(); return true; }
  if (act === 'rep-switch-sibling') {
    await switchReplaySibling(card, actBtn.getAttribute('data-aa-agent') || '', actBtn.getAttribute('data-aa-replay-uid') || '');
    return true;
  }
  if (act === 'rep-set-mode') {
    const nextMode = actBtn.getAttribute('data-aa-mode') === 'compare' ? 'compare' : 'single';
    if (nextMode === 'compare') stopReplayTimer(card);
    else if (rp.filterCode === '__shared__') rp.filterCode = 'all';
    rp.viewMode = nextMode;
    rp.cmpHoverIdx = -1;
    card._render?.();
    if (nextMode === 'compare') rp.cmpPrefetchPromise = ensureCompareDetailsLoaded(card);
    return true;
  }
  if (act === 'rep-cmp-retry') {
    rp.cmpPrefetchPromise = ensureCompareDetailsLoaded(card);
    await rp.cmpPrefetchPromise;
    return true;
  }
  if (act === 'rep-cmp-bench') {
    const b = actBtn.getAttribute('data-aa-bench') || 'sh';
    rp.cmpBenchMode = ['both', 'sh', 'alla', 'off'].includes(b) ? b : 'sh';
    card._render?.();
    return true;
  }
  if (act === 'rep-cmp-cat') { rp.cmpFilterCat = actBtn.getAttribute('data-aa-cat') || 'all'; card._render?.(); return true; }
  if (act === 'rep-cmp-code') { rp.filterCode = actBtn.getAttribute('data-aa-code') || 'all'; card._render?.(); return true; }
  if (act === 'rep-cmp-jump') {
    const aid = actBtn.getAttribute('data-aa-agent') || '';
    const uid = actBtn.getAttribute('data-aa-replay-uid') || '';
    const idx = Number(actBtn.getAttribute('data-aa-idx') || 0);
    const code = actBtn.getAttribute('data-aa-code') || '';
    await switchReplaySibling(card, aid, uid, { jumpIdx: idx, preferredCode: code });
    return true;
  }
  return false;
}
