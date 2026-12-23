// app/plugins/agent_arena/frontend/campaign_replay_player.js · 零消耗纯本地战役回放状态机与图/表双向联动控制器
import { drawCampaignEquityChart, drawCampaignKlineChart, formatEquityHoverText, formatKlineHoverText, hitTestSeriesX } from './campaign_replay_chart.js?v=0.9.2';
import { emitArenaToast } from './spectate_handshake.js?v=0.9.2';

const SPEEDS = [0.5, 1, 2, 4];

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
  card._render?.();
}

export async function openCampaignDetail(card, agentId, replayUid) {
  const aid = String(agentId || card._activeId || '').trim();
  const uid = String(replayUid || '').trim();
  if (!aid || !uid) return;
  stopReplayTimer(card);
  card._tab = 'campaign';
  if (card._activeId !== aid) card._activeId = aid;
  card._campReplay = {
    agentId: aid,
    replayUid: uid,
    loading: true,
    error: '',
    detail: null,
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
  card._render?.();
  try {
    const detail = await card._ctx.api.get(`/seats/${encodeURIComponent(aid)}/campaigns/${encodeURIComponent(uid)}/detail`);
    if (card._unmounted || card._campReplay?.replayUid !== uid) return;
    const tl = Array.isArray(detail?.timeline) ? detail.timeline : [];
    const stocks = Array.isArray(detail?.stocks) ? detail.stocks : [];
    const firstTrade = tl.find((r) => r.is_trade);
    card._campReplay.loading = false;
    card._campReplay.detail = detail;
    card._campReplay.cursorIdx = tl.length ? tl.length - 1 : -1;
    card._campReplay.selectedCode = stocks[0]?.ts_code || firstTrade?.ts_code || '';
    card._render?.();
  } catch (err) {
    if (card._unmounted || card._campReplay?.replayUid !== uid) return;
    card._campReplay.loading = false;
    card._campReplay.error = `加载战役详情失败：${err?.message || err}`;
    card._render?.();
    emitArenaToast(card._campReplay.error);
  }
}

export function drawReplayCharts(card) {
  const rp = card._campReplay;
  if (!rp || !rp.detail || card._unmounted) return;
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
  return false;
}
