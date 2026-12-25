// 选股卡 · 多期历史选股快照切换器、入选基准价/累计涨幅渲染与时光机防剧透守卫
import { esc, num as _toNum } from '/web/shared/format.js';

const isNum = (v) => _toNum(v) !== null;
const isReplayNow = () => {
  try { return !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay()); }
  catch (e) { return false; }
};
const replayCutoffIso = (S) => {
  const metaCut = (((S && S.data && S.data.meta) || {}).price_cutoff) || '';
  if (metaCut && /^\d{4}-\d{2}-\d{2}$/.test(String(metaCut))) return String(metaCut);
  try {
    const st = typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.getState === 'function' ? window.__v2SimShell.getState() : null;
    const raw = String((st && (st.asOfDate || st.as_of_date || st.date)) || '').replace(/\D/g, '');
    if (raw.length === 8) return `${raw.slice(0, 4)}-${raw.slice(4, 6)}-${raw.slice(6, 8)}`;
  } catch (e) { /* ignore */ }
  return '';
};

export function periodsOf(S) {
  const d = (S && S.data) || {}, meta = d.meta || {}, raw = Array.isArray(meta.periods) ? meta.periods : [];
  const replay = isReplayNow(), cut = replay ? replayCutoffIso(S) : '';
  const list = raw
    .filter((p) => p && p.date && (!cut || String(p.date) <= cut))
    .map((p, i) => ({
      date: String(p.date),
      mmdd: String(p.mmdd || String(p.date).slice(5)),
      hits: Number(p.hits || 0),
      kind: String(p.kind || 'snapshot'),
      is_latest: i === 0,
    }));
  if (!list.length && d.date && (!cut || String(d.date) <= cut)) {
    list.push({ date: String(d.date), mmdd: String(d.date).slice(5), hits: Number((d.stats || {}).hits || 0), kind: 'snapshot', is_latest: true });
  }
  return list;
}

export function activePeriodDateOf(S) {
  const d = (S && S.data) || {}, meta = d.meta || {};
  return String(meta.active_date || d.date || S.periodDate || '');
}

export function isHistoricalPeriod(S) {
  if (!S || S.mode !== 'stock') return false;
  const meta = (S.data && S.data.meta) || {};
  if (typeof meta.is_latest_period === 'boolean') return !meta.is_latest_period;
  const ps = periodsOf(S), cur = activePeriodDateOf(S);
  return !!(ps.length && cur && ps[0].date && cur !== ps[0].date);
}

export function trackingOfRow(r, S) {
  const meta = ((S && S.data && S.data.meta) || {}), tkMap = meta.tracking || {};
  const tk = (r && r.code && tkMap[r.code]) || null;
  const entryDate = String((r && r.entry_date) || (tk && tk.entry_date) || activePeriodDateOf(S) || '');
  const mmdd = entryDate.length >= 10 ? entryDate.slice(5, 10) : (entryDate || '—');
  const epRaw = (r && r.entry_price !== undefined) ? r.entry_price : (tk && tk.entry_price);
  const entryPrice = (isNum(epRaw) && Number(epRaw) > 0) ? Number(epRaw) : null;
  const lq = (S && S.livePct && r && r.code) ? S.livePct[r.code] : null;
  const suspended = !!(
    (r && r.suspended === true)
    || (tk && tk.suspended === true)
    || (lq && lq.suspended === true)
  );
  if (suspended) return { entryDate, mmdd, entryPrice, currPrice: null, sincePct: null, suspended: true };
  if (lq && isNum(lq.last) && Number(lq.last) > 0) {
    const currPrice = Number(lq.last);
    const sincePct = entryPrice ? ((currPrice / entryPrice - 1) * 100) : null;
    return { entryDate, mmdd, entryPrice, currPrice, sincePct, suspended: false };
  }
  const cpRaw = (r && r.curr_price !== undefined) ? r.curr_price : (tk && tk.curr_price);
  const currPrice = (isNum(cpRaw) && Number(cpRaw) > 0) ? Number(cpRaw) : null;
  const spRaw = (r && r.since_pct !== undefined) ? r.since_pct : (tk && tk.since_pct);
  const sincePct = isNum(spRaw) ? Number(spRaw) : ((entryPrice && currPrice) ? ((currPrice / entryPrice - 1) * 100) : null);
  return { entryDate, mmdd, entryPrice, currPrice, sincePct, suspended: false };
}

export function sincePctHtml(val) {
  if (val == null || val === '' || !isFinite(Number(val))) return '<span class="mut">—</span>';
  const n = Number(val), cls = n > 0 ? 'up' : (n < 0 ? 'down' : '');
  return `<span class="${cls}">${n > 0 ? '+' : ''}${n.toFixed(2)}%</span>`;
}

export function entryCellHtml(r, S) {
  const tk = trackingOfRow(r, S), pxTxt = tk.entryPrice != null ? tk.entryPrice.toFixed(2) : '—';
  const tip = tk.entryDate ? `入选期次 ${tk.entryDate} · 入选基准价 ${pxTxt}` : '入选期次或基准价暂缺';
  return `<div class="c num c-ep" title="${esc(tip)}"><span class="sel-ep-px" data-k="entry_price">${esc(pxTxt)}</span><span class="sel-ep-dt" data-k="entry_date">${esc(tk.mmdd)}</span></div>`;
}

export function sinceCellHtml(r, S) {
  const tk = trackingOfRow(r, S);
  const tip = tk.suspended ? '停牌或缺有效价格，显 — 不计 0%' : (tk.entryPrice != null && tk.currPrice != null
    ? `入选 ${tk.entryDate || '—'} 基准价 ${tk.entryPrice.toFixed(2)} → 最新价 ${tk.currPrice.toFixed(2)}`
    : '缺入选基准价或最新价');
  return `<div class="c num" data-k="since_pct" title="${esc(tip)}">${sincePctHtml(tk.sincePct)}</div>`;
}

export function cardTrackBarHtml(r, S) {
  const tk = trackingOfRow(r, S), epTxt = tk.entryPrice != null ? tk.entryPrice.toFixed(2) : '—';
  const tip = tk.suspended ? '停牌或缺有效价格，显 — 不计 0%'
    : `入选期次 ${tk.entryDate || '—'} · 入选基准价 ${epTxt}${tk.currPrice != null ? ` · 最新价 ${tk.currPrice.toFixed(2)}` : ''}`;
  return `<div class="sel-bc-track" title="${esc(tip)}"><span class="sel-bc-tk-l">入选 <b data-k="entry_date">${esc(tk.mmdd)}</b> · 基准 <b data-k="entry_price">${esc(epTxt)}</b></span><span class="sel-bc-tk-r">至今 <b data-k="since_pct">${sincePctHtml(tk.sincePct)}</b></span></div>`;
}

export function buildPeriodTopControl(div, btn) {
  const periodCtrl = div('sel-pnav');
  const btnPeriodPrev = btn('sel-btn sel-pnav-step', '‹', { 'data-act': 'period-prev', title: '切换至更早一期选股快照', 'aria-label': '上一期' });
  const btnPeriodMenu = btn('sel-btn sel-pnav-pick', '期次 — ▾', { 'data-act': 'period-menu', title: '查看并切换多期历史选股快照', 'aria-expanded': 'false' });
  const btnPeriodNext = btn('sel-btn sel-pnav-step', '›', { 'data-act': 'period-next', title: '切换至更新一期选股快照', 'aria-label': '下一期' });
  const btnPeriodLat = btn('sel-btn sel-pnav-lat', '回最新', { 'data-act': 'period-latest', title: '一键切回最新一期选股快照' });
  btnPeriodLat.hidden = true;
  periodCtrl.append(btnPeriodPrev, btnPeriodMenu, btnPeriodNext, btnPeriodLat);
  return { periodCtrl, btnPeriodPrev, btnPeriodMenu, btnPeriodNext, btnPeriodLat };
}

export function createHistoryController({ S, div, mountAnchoredMenu, load }) {
  let unmountMenu = null;
  const closeMenu = () => {
    if (unmountMenu) { unmountMenu(); unmountMenu = null; }
    S.periodMenu = null;
    if (S.el && S.el.btnPeriodMenu) {
      S.el.btnPeriodMenu.classList.remove('open');
      S.el.btnPeriodMenu.setAttribute('aria-expanded', 'false');
    }
  };
  const syncPeriodBtn = () => {
    const { periodCtrl, btnPeriodPrev, btnPeriodMenu, btnPeriodNext, btnPeriodLat } = S.el || {};
    if (!periodCtrl) return;
    const show = S.mode === 'stock';
    periodCtrl.style.display = show ? '' : 'none';
    periodCtrl.hidden = !show;
    if (!show) return;
    const ps = periodsOf(S), cur = activePeriodDateOf(S), isHist = isHistoricalPeriod(S);
    const idx = ps.findIndex((p) => p.date === cur);
    if (btnPeriodMenu) {
      const lbl = cur ? (isHist ? `历史 · ${cur} ▾` : `${cur} (最新) ▾`) : '期次 — ▾';
      btnPeriodMenu.textContent = lbl;
      btnPeriodMenu.classList.toggle('is-hist', isHist);
      btnPeriodMenu.classList.toggle('open', !!S.periodMenu);
      btnPeriodMenu.setAttribute('aria-expanded', S.periodMenu ? 'true' : 'false');
    }
    if (btnPeriodPrev) btnPeriodPrev.disabled = !(ps.length > 1 && idx >= 0 && idx < ps.length - 1);
    if (btnPeriodNext) btnPeriodNext.disabled = !(ps.length > 1 && idx > 0);
    if (btnPeriodLat) btnPeriodLat.hidden = !isHist;
  };
  const selectPeriod = async (nextDate) => {
    closeMenu();
    const ps = periodsOf(S), topDate = (ps[0] && ps[0].date) || '';
    const norm = (!nextDate || nextDate === topDate) ? '' : String(nextDate);
    if (norm === (S.periodDate || '') && (!norm || norm === activePeriodDateOf(S))) return;
    S.periodDate = norm;
    await load();
  };
  const openMenu = (anchorEl) => {
    if (S.periodMenu) { closeMenu(); return; }
    if (typeof S.closeAllPops === 'function') S.closeAllPops('period');
    const ps = periodsOf(S), cur = activePeriodDateOf(S), m = div('sel-menu sel-period-menu');
    m.setAttribute('role', 'group');
    m.setAttribute('aria-label', '历史选股期次');
    const replayTag = isReplayNow() ? '（已按回放水线防剧透截断）' : '';
    m.innerHTML = `<div class="sel-menu-h">多期选股快照<span class="sel-menu-sub">共 ${ps.length} 期可用${esc(replayTag)}</span></div>`
      + (ps.length ? ps.map((p) => {
        const on = p.date === cur, tag = p.is_latest ? '最新' : (p.kind === 'pool' ? '历史池' : '快照');
        return `<button type="button" class="sel-period-item${on ? ' on' : ''}" data-period-pick="${esc(p.date)}"><span><b>${esc(p.date)}</b><i class="sel-period-tag">${esc(tag)}</i></span><span class="mut">${p.hits ? `${p.hits} 只` : ''}</span></button>`;
      }).join('') : '<div class="sel-hint">暂无可用期次</div>');
    unmountMenu = mountAnchoredMenu(m, anchorEl, 0, closeMenu, S.el && S.el.btnPeriodMenu);
    S.periodMenu = m;
    syncPeriodBtn();
    m.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-period-pick]') : null;
      if (btn) selectPeriod(btn.getAttribute('data-period-pick') || '');
    });
  };
  const handlePeriodClick = (t) => {
    const act = t && t.closest ? t.closest('[data-act]') : null;
    if (!act) return false;
    const a = act.getAttribute('data-act'), ps = periodsOf(S), cur = activePeriodDateOf(S), idx = ps.findIndex((p) => p.date === cur);
    if (a === 'period-menu') { openMenu(act); return true; }
    if (a === 'period-latest') { selectPeriod(''); return true; }
    if (a === 'period-prev') { if (idx >= 0 && idx < ps.length - 1) selectPeriod(ps[idx + 1].date); return true; }
    if (a === 'period-next') { if (idx > 0) selectPeriod(ps[idx - 1].date); return true; }
    return false;
  };
  return { closeMenu, syncPeriodBtn, selectPeriod, openMenu, handlePeriodClick, destroy: closeMenu };
}

const TR = 'transition:background var(--fx-fast) var(--ease-out),color var(--fx-fast) var(--ease-out),border-color var(--fx-fast) var(--ease-out)';
export const HISTORY_CSS = [
  '.sel-pnav{display:inline-flex;align-items:center;gap:3px}.sel-pnav-step{padding:0 7px;min-width:24px;font-weight:700}.sel-pnav-pick{font-variant-numeric:tabular-nums}',
  '.sel-pnav-pick.is-hist{background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn-solid) 48%,var(--border-color));color:var(--warn-ink,var(--warn));font-weight:600}',
  '.sel-pnav-lat{background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 52%,var(--border-color));color:var(--accent-ink,var(--accent));font-weight:600;padding:0 8px}',
  `.sel-period-menu{min-width:230px;max-width:min(300px,calc(100vw - 16px));max-height:320px;overflow-y:auto}.sel-period-item{display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%;border:1px solid transparent;background:transparent;color:var(--fg);padding:6px 8px;border-radius:var(--radius-sm);font-family:inherit;font-size:0.73rem;cursor:pointer;font-variant-numeric:tabular-nums;${TR}}`,
  '.sel-period-item:hover{background:var(--card2)}.sel-period-item.on{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent) 42%,transparent)}',
  '.sel-period-tag{display:inline-block;margin-left:6px;padding:0 5px;border-radius:var(--radius-pill);background:var(--card2);color:var(--dim);font-style:normal;font-size:0.65rem;border:1px solid var(--line-soft)}.sel-period-item.on .sel-period-tag{background:var(--card);color:inherit}',
  '.sel-r .c.c-ep{display:flex;flex-direction:column;align-items:flex-end;justify-content:center;line-height:1.18}.sel-ep-px{font-weight:600;color:var(--fg-strong)}.sel-ep-dt{font-size:0.65rem;color:var(--dim)}',
  'html[data-userfx="off"] .sel-period-menu{animation:none}html[data-userfx="off"] .sel-period-item,html[data-userfx="off"] .sel-pnav-step,html[data-userfx="off"] .sel-pnav-pick,html[data-userfx="off"] .sel-pnav-lat{transition:none}@media (prefers-reduced-motion: reduce){.sel-period-menu{animation:none}.sel-period-item,.sel-pnav-step,.sel-pnav-pick,.sel-pnav-lat{transition:none}}',
].join('\n');
