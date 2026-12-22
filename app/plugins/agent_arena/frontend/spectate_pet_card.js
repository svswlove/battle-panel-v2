// app/plugins/agent_arena/frontend/spectate_pet_card.js · 观战桌宠右键专属极简详情卡片（锚定 unitEl 头顶、分段仓位条复用 sim-dc-posbar 风格）
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';

export const SPECTATE_PET_CARD_ID = 'aa-sp-pet-card';
export const PET_CARD_STYLE_ID = 'aa-sp-pet-card-css';
export const PET_CARD_W = 256;
export const PET_CARD_H = 236;
const CARD_GAP = 8;
const EDGE = 8;
const MAX_OPS = 4;
const MAX_POS_ROWS = 4;

const numOrNull = (v) => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

export function computePetCardPos(anchor, vw = 1280, vh = 800, cardW = PET_CARD_W, cardH = PET_CARD_H) {
  const a = anchor && typeof anchor === 'object' ? anchor : {};
  const left = Number(a.left) || 0;
  const top = Number(a.top) || 0;
  const width = Number.isFinite(Number(a.width)) ? Number(a.width) : 112;
  const height = Number.isFinite(Number(a.height)) ? Number(a.height) : 108;
  const right = Number.isFinite(Number(a.right)) ? Number(a.right) : left + width;
  const bottom = Number.isFinite(Number(a.bottom)) ? Number(a.bottom) : top + height;
  const safeVw = Number(vw) > 0 ? Number(vw) : 1280;
  const safeVh = Number(vh) > 0 ? Number(vh) : 800;
  const maxLeft = Math.max(EDGE, safeVw - cardW - EDGE);
  const x = Math.round(Math.min(maxLeft, Math.max(EDGE, (left + right) / 2 - cardW / 2)));
  const above = top - cardH - CARD_GAP;
  const flipped = above < EDGE;
  const maxTop = Math.max(EDGE, safeVh - cardH - EDGE);
  const y = Math.round(flipped ? Math.min(maxTop, Math.max(EDGE, bottom + CARD_GAP)) : Math.min(maxTop, Math.max(EDGE, above)));
  return { x, y, placement: flipped ? 'below' : 'above' };
}

export function computePetAssetBars(sess) {
  const s = sess && typeof sess === 'object' ? sess : {};
  const positions = Array.isArray(s.positions) ? s.positions : [];
  const isT0 = Boolean(s.t_plus_zero || s.train_view === 'intraday');
  let posMv = 0;
  let sellable = 0;
  let t1Locked = 0;
  for (const p of positions) {
    const qty = Math.max(0, Number(p?.qty) || 0);
    const mv = Math.max(0, numOrNull(p?.market_value) ?? (qty * Math.max(0, Number(p?.last_price) || 0)));
    const avail = qty > 0 ? (isT0 ? qty : Math.max(0, Math.min(qty, Number(p?.available_qty ?? 0) || 0))) : 0;
    posMv += mv;
    sellable += qty > 0 ? mv * (avail / qty) : 0;
    t1Locked += qty > 0 ? mv * ((qty - avail) / qty) : 0;
  }
  const frozenCash = Math.max(0, numOrNull(s.frozen_cash ?? s.frozenCash) ?? 0);
  const cash = numOrNull(s.cash);
  const availCash = Math.max(0, numOrNull(s.available_cash ?? s.availableCash) ?? Math.max(0, (cash ?? 0) - frozenCash));
  const eqRaw = numOrNull(s.equity);
  const eq = (eqRaw !== null && eqRaw > 0) ? eqRaw : (posMv + frozenCash + availCash);
  if (!(eq > 0)) return { sellablePct: 0, frozenPct: 0, availPct: 100, sellableValue: 0, frozenValue: 0, availValue: 0, equity: 0 };
  const round1 = (v) => Math.round(v * 10) / 10;
  const clampPct = (v, max = 100) => Math.min(max, Math.max(0, round1(v)));
  const sellablePct = clampPct((sellable / eq) * 100);
  const frozenPct = clampPct(((t1Locked + frozenCash) / eq) * 100, clampPct(100 - sellablePct));
  const availPct = clampPct(100 - sellablePct - frozenPct);
  return {
    sellablePct, frozenPct, availPct,
    sellableValue: Math.round(sellable), frozenValue: Math.round(t1Locked + frozenCash), availValue: Math.round(availCash),
    equity: eq,
  };
}

function opsFromFeed(items) {
  const out = [];
  for (const f of (Array.isArray(items) ? items : [])) {
    if (!f || typeof f !== 'object') continue;
    const et = String(f.event_type || '');
    const kind = String(f.kind || '');
    const isOrderEvt = et === 'ORDER_SUBMIT' || et === 'ORDER_FILL';
    if (!isOrderEvt && !/买|卖/.test(kind)) continue;
    if (/条件单/.test(kind)) continue;
    if (!isOrderEvt && !/买入|卖出|买|卖|成交|落袋/.test(kind)) continue;
    const side = String(f.side || '').toUpperCase() === 'SELL' || /卖/.test(kind) ? 'SELL' : 'BUY';
    out.push({
      sim_time: String(f.sim_time || '').slice(0, 5),
      side,
      ts_code: String(f.ts_code || ''),
      stock_name: String(f.stock_name || f.ts_code || ''),
      reason: String(f.thought || f.detail || ''),
    });
  }
  return out.reverse().slice(0, MAX_OPS);
}

function normalizeOp(o) {
  const side = String(o?.side || '').toUpperCase() === 'SELL' ? 'SELL' : 'BUY';
  return {
    side,
    sideLabel: side === 'SELL' ? '卖' : '买',
    simTime: String(o?.sim_time || o?.simTime || o?.time || '').slice(0, 5),
    tsCode: String(o?.ts_code || o?.tsCode || ''),
    stockName: String(o?.stock_name || o?.stockName || o?.ts_code || ''),
    reason: String(o?.reason || o?.thought || o?.detail || ''),
  };
}

export function buildPetCardModel(model, agentId, replayUid) {
  const m = model && typeof model === 'object' ? model : {};
  const aid = String(agentId || m.agentId || '');
  const uid = String(replayUid || '');
  const isCur = aid === String(m.agentId || '') && (!uid || !m.replayUid || uid === String(m.replayUid || ''));
  const peers = Array.isArray(m.peerReplays) ? m.peerReplays : [];
  const peer = peers.find((p) => p && String(p.agent_id || '') === aid && (!uid || !p.replay_uid || String(p.replay_uid) === uid)) || null;
  const live = isCur && m.simSession && typeof m.simSession === 'object' ? m.simSession : null;
  const base = live || peer || {};
  const pick = (...keys) => {
    for (const k of keys) {
      if (base[k] !== undefined && base[k] !== null) return base[k];
      if (peer && peer[k] !== undefined && peer[k] !== null) return peer[k];
    }
    return undefined;
  };
  const positions = Array.isArray(base.positions) ? base.positions : (Array.isArray(peer?.positions) ? peer.positions : []);
  let rawOps = Array.isArray(peer?.recent_ops) && peer.recent_ops.length
    ? peer.recent_ops
    : (Array.isArray(base.recent_ops) ? base.recent_ops : []);
  if (!rawOps.length && isCur) rawOps = opsFromFeed(m.feedItems);
  const recentOps = rawOps.slice(0, MAX_OPS).map(normalizeOp);
  return {
    agentId: aid,
    replayUid: uid || (isCur ? String(m.replayUid || '') : String(peer?.replay_uid || '')),
    isCur,
    name: String((isCur ? (m.agentName || peer?.name) : (peer?.name || peer?.agent_name)) || aid || 'AI'),
    avatar: (isCur ? (m.avatar || peer?.avatar) : peer?.avatar) || null,
    themeColor: (isCur ? (m.themeColor || peer?.theme_color) : peer?.theme_color) || '',
    chibiSkin: (isCur ? (m.chibiSkin || peer?.chibi_skin) : peer?.chibi_skin) || '',
    blindMode: Boolean(isCur ? m.blindMode : peer?.blind_mode),
    dayIndex: Number(pick('day_index') ?? 1) || 1,
    simTime: String(pick('sim_time', 'as_of_time') || '').slice(0, 5),
    equity: numOrNull(pick('equity')),
    returnPct: numOrNull(pick('return_pct', 'pnl_pct')),
    dayPnlPct: numOrNull(pick('day_pnl_pct')),
    cash: numOrNull(pick('cash')),
    frozenCash: numOrNull(pick('frozen_cash')),
    positions,
    recentOps,
  };
}

export function buildPetCardHtml(d) {
  const data = d && typeof d === 'object' ? d : {};
  const skinId = resolveChibiSkinId(data.chibiSkin || '', { agent_id: data.agentId || '', name: data.name || '' });
  const avatarHtml = renderPetAvatarImg(skinId, { size: 22, avatar: data.avatar || null, themeColor: data.themeColor || undefined });
  const retCls = clsSign(data.returnPct, 'aa-up', 'aa-down');
  const dayCls = clsSign(data.dayPnlPct, 'aa-up', 'aa-down');
  const bars = computePetAssetBars(data);
  const eq = bars.equity > 0 ? bars.equity : Math.max(0, numOrNull(data.equity) ?? 0);
  const hasEq = eq > 0;
  const clock = [data.dayIndex ? `D${data.dayIndex}` : '', data.simTime || ''].filter(Boolean).join(' ');
  const positions = Array.isArray(data.positions) ? data.positions.slice() : [];
  positions.sort((a, b) => (numOrNull(b?.market_value) ?? 0) - (numOrNull(a?.market_value) ?? 0));
  const posRows = positions.slice(0, MAX_POS_ROWS).map((p) => {
    const qty = Math.max(0, Number(p?.qty) || 0);
    const avail = qty > 0 ? Math.max(0, Math.min(qty, Number(p?.available_qty ?? 0) || 0)) : 0;
    const mv = Math.max(0, numOrNull(p?.market_value) ?? (qty * Math.max(0, Number(p?.last_price) || 0)));
    const wPct = hasEq ? Math.round(Math.min(100, Math.max(0, (mv / eq) * 100)) * 10) / 10 : 0;
    const wTxt = hasEq ? `${wPct}%` : '—';
    const pnlCls = clsSign(p?.pnl_pct, 'aa-up', 'aa-down');
    const lp = numOrNull(p?.last_price);
    const sl = numOrNull(p?.stop_loss_1r);
    let stTxt = '';
    if (qty > 0 && avail < qty) stTxt = 'T+1';
    else if (lp !== null && lp > 0 && sl !== null && sl > 0) stTxt = `止损${(((lp - sl) / lp) * 100).toFixed(1)}%`;
    const code = String(p?.ts_code || '');
    const nm = String(p?.name || code);
    return `<button type="button" class="aa-sp-pc-row" data-sp-kline="${esc(code)}" data-sp-kname="${esc(nm)}" title="点击切到 ${esc(nm)} K 线"><span class="aa-sp-pc-pn">${esc(nm)}</span><span class="aa-sp-pc-pw">${wTxt}</span><span class="aa-num ${pnlCls}">${pct(p?.pnl_pct)}</span>${stTxt ? `<span class="aa-sp-pc-pt">${esc(stTxt)}</span>` : ''}</button>`;
  }).join('');
  const opRows = (Array.isArray(data.recentOps) ? data.recentOps : []).slice(0, MAX_OPS).map((o) => `<div class="aa-sp-pc-op"><span class="aa-sp-pc-ot">${esc(o.simTime || '--:--')}</span><span class="aa-sp-pc-os ${o.side === 'SELL' ? 'is-sell' : 'is-buy'}">${o.side === 'SELL' ? '卖' : '买'}</span><span class="aa-sp-pc-on">${esc(o.stockName || o.tsCode || '')}</span><span class="aa-sp-pc-or">${esc(String(o.reason || '').slice(0, 20))}</span></div>`).join('');
  const switchBtn = data.isCur ? '' : '<button type="button" class="aa-sp-pc-btn" data-sp-pc="switch">🎥 切到 TA 视角</button>';
  const blindTag = data.blindMode ? '<span class="aa-badge is-sleeping">🕶️ 盲测</span>' : '';
  return `<div class="aa-sp-pc" role="dialog" aria-label="${esc(data.name || 'AI')} 详情">
    <div class="aa-sp-pc-hd">
      <span class="aa-sp-pc-av">${avatarHtml}</span>
      <span class="aa-sp-pc-id"><span class="aa-sp-pc-name">${data.isCur ? '🎥 ' : ''}${esc(data.name || 'AI')}</span><span class="aa-sp-pc-eq"><b>${data.equity !== null && data.equity !== undefined ? fmtNum(data.equity, 0) : '—'}</b><span class="aa-num ${retCls}">${pct(data.returnPct)}</span><span class="aa-num ${dayCls}">日${pct(data.dayPnlPct)}</span>${blindTag}</span></span>
      ${clock ? `<span class="aa-sp-pc-clk" title="模拟时间">${esc(clock)}</span>` : ''}
      <button type="button" class="aa-sp-pc-x" data-sp-pc="close" aria-label="关闭详情">✕</button>
    </div>
    <div class="aa-sp-pc-posbar" title="可卖仓位 ${bars.sellablePct}% / 冻结(T+1+挂单现金) ${bars.frozenPct}% / 可用现金 ${bars.availPct}%">
      <div class="aa-sp-pc-posbar-nums"><span>可卖 <b>${bars.sellablePct}%</b></span><span>冻结 <b>${bars.frozenPct}%</b></span><span>现金 <b>${bars.availPct}%</b></span></div>
      <div class="aa-sp-pc-posbar-track"><span class="aa-sp-pc-posbar-seg is-sellable" style="width:${bars.sellablePct}%"></span><span class="aa-sp-pc-posbar-seg is-frozen" style="width:${bars.frozenPct}%"></span><span class="aa-sp-pc-posbar-seg is-avail" style="width:${bars.availPct}%"></span></div>
    </div>
    <div class="aa-sp-pc-list">${posRows || '<div class="aa-sp-pc-empty">当前空仓盯盘中</div>'}</div>
    ${opRows ? `<div class="aa-sp-pc-ops">${opRows}</div>` : ''}
    ${switchBtn}
  </div>`;
}

export const PET_CARD_CSS = `
#aa-sp-pet-card{position:fixed;z-index:200;width:256px;max-height:calc(100vh - 16px);overflow:auto;pointer-events:auto;font-family:var(--font-ui);color:var(--fg)}
#aa-sp-pet-card[hidden]{display:none}
.aa-sp-pc{display:flex;flex-direction:column;gap:6px;padding:8px 9px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 97%,transparent);border:1px solid color-mix(in srgb,var(--accent) 46%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline);font-size:0.72rem}
.aa-sp-pc-hd{display:flex;align-items:center;gap:6px;min-width:0}
.aa-sp-pc-av{display:inline-flex;align-items:center;justify-content:center;flex:0 0 auto;width:22px;height:22px;border-radius:50%;overflow:hidden;background:var(--card2)}
.aa-sp-pc-av .aa-pet-av-img,.aa-sp-pc-av .aa-pet-av-px{width:22px;height:22px;border-radius:50%;object-fit:cover}
.aa-sp-pc-id{display:flex;flex-direction:column;gap:1px;min-width:0;flex:1 1 auto}
.aa-sp-pc-name{font-size:0.76rem;font-weight:700;color:var(--fg-strong);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.aa-sp-pc-eq{display:inline-flex;align-items:center;gap:5px;font-family:var(--font-mono);font-size:0.63rem;color:var(--dim);white-space:nowrap;overflow:hidden}
.aa-sp-pc-eq b{color:var(--fg-strong);font-weight:700}
.aa-sp-pc-clk{flex:0 0 auto;padding:1px 5px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);font-family:var(--font-mono);font-size:0.6rem;color:var(--dim);white-space:nowrap}
.aa-sp-pc-x{flex:0 0 auto;border:0;background:transparent;color:var(--dim);cursor:pointer;font-size:0.72rem;line-height:1;padding:2px 4px;border-radius:var(--radius-sm);transition:color var(--fx-fast) var(--ease-standard)}
.aa-sp-pc-x:hover{color:var(--fg-strong)}
.aa-sp-pc-x:focus-visible,.aa-sp-pc-row:focus-visible,.aa-sp-pc-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.aa-sp-pc-posbar{display:flex;flex-direction:column;gap:3px;padding:4px 6px;border-radius:var(--radius-sm);background:var(--card2)}
.aa-sp-pc-posbar-nums{display:flex;align-items:center;justify-content:space-between;gap:4px;font-size:0.63rem;color:var(--dim);white-space:nowrap}
.aa-sp-pc-posbar-nums b{color:var(--fg-strong);font-weight:700;font-family:var(--font-mono)}
.aa-sp-pc-posbar-track{display:flex;width:100%;height:7px;border-radius:var(--radius-pill);overflow:hidden;background:var(--line-soft)}
.aa-sp-pc-posbar-seg{height:100%;min-width:0;transition:width var(--fx-fast) var(--ease-standard)}
.aa-sp-pc-posbar-seg.is-sellable{background:var(--up)}
.aa-sp-pc-posbar-seg.is-frozen{background:var(--warn-solid,var(--warn))}
.aa-sp-pc-posbar-seg.is-avail{background:color-mix(in srgb,var(--down) 36%,var(--card))}
.aa-sp-pc-list{display:flex;flex-direction:column;gap:3px}
.aa-sp-pc-row{display:flex;align-items:center;gap:5px;width:100%;padding:3px 5px;border:1px solid transparent;border-radius:var(--radius-sm);background:var(--card2);color:var(--fg);font:inherit;font-size:0.68rem;cursor:pointer;text-align:left;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.aa-sp-pc-row:hover{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 45%,var(--card2))}
.aa-sp-pc-pn{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600;color:var(--fg-strong)}
.aa-sp-pc-pw{flex:0 0 auto;font-family:var(--font-mono);font-size:0.63rem;color:var(--dim)}
.aa-sp-pc-pt{flex:0 0 auto;padding:0 4px;border-radius:var(--radius-sm);background:var(--warn-bg);border:1px solid color-mix(in srgb,var(--warn) 44%,transparent);color:var(--warn-ink);font-size:0.58rem;line-height:1.5;white-space:nowrap}
.aa-sp-pc-empty{padding:6px;text-align:center;color:var(--dim);font-size:0.66rem}
.aa-sp-pc-ops{display:flex;flex-direction:column;gap:2px;padding-top:4px;border-top:1px dashed var(--line-soft)}
.aa-sp-pc-op{display:flex;align-items:center;gap:4px;font-size:0.66rem;color:var(--dim);line-height:1.35;min-width:0}
.aa-sp-pc-ot{flex:0 0 auto;font-family:var(--font-mono);font-size:0.6rem}
.aa-sp-pc-os{flex:0 0 auto;padding:0 4px;border-radius:var(--radius-sm);font-weight:700;font-size:0.6rem}
.aa-sp-pc-os.is-buy{background:var(--up-bg);color:var(--up-ink,var(--up))}
.aa-sp-pc-os.is-sell{background:var(--down-bg);color:var(--down-ink,var(--down))}
.aa-sp-pc-on{flex:0 0 auto;max-width:74px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--fg);font-weight:600}
.aa-sp-pc-or{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.aa-sp-pc-btn{display:flex;align-items:center;justify-content:center;gap:4px;width:100%;padding:3px 8px;border-radius:var(--radius-sm);border:1px solid color-mix(in srgb,var(--accent) 42%,var(--line));background:var(--accent-bg);color:var(--accent-ink);font:inherit;font-size:0.68rem;font-weight:600;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-sp-pc-btn:hover{border-color:var(--accent)}
.aa-sp-pc-btn:active{transform:scale(.97)}
`;

export function ensurePetCardCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d?.head || d.getElementById?.(PET_CARD_STYLE_ID)) return;
  const st = d.createElement?.('style');
  if (st) { st.id = PET_CARD_STYLE_ID; st.textContent = PET_CARD_CSS; d.head.appendChild(st); }
}

function nodeInside(node, root) {
  let cur = node;
  for (let guard = 0; cur && guard < 64; guard += 1) {
    if (cur === root) return true;
    cur = cur.parentNode || null;
  }
  return false;
}

export function createSpectatePetCardController(opts = {}) {
  const win = opts.win !== undefined ? opts.win : (typeof window !== 'undefined' ? window : null);
  const doc = opts.doc !== undefined ? opts.doc : (typeof document !== 'undefined' ? document : null);
  let cardEl = null;
  let state = null;
  let lastHtml = '';
  let bound = false;

  function ensureEl() {
    if (cardEl || !doc?.createElement || !doc?.body) return cardEl;
    ensurePetCardCss(doc);
    cardEl = doc.createElement('div');
    cardEl.id = SPECTATE_PET_CARD_ID;
    cardEl.className = 'aa-sp-pc-wrap';
    cardEl.setAttribute?.('data-un', '1');
    cardEl.hidden = true;
    cardEl.addEventListener?.('click', onCardClick);
    doc.body.appendChild(cardEl);
    return cardEl;
  }

  function onCardClick(ev) {
    if (!state) return;
    const t = ev.target;
    if (!t?.closest) return;
    const xb = t.closest('[data-sp-pc="close"]');
    if (xb) { ev.preventDefault?.(); ev.stopPropagation?.(); close(); return; }
    const sw = t.closest('[data-sp-pc="switch"]');
    if (sw) {
      ev.preventDefault?.(); ev.stopPropagation?.();
      const { agentId, replayUid } = state;
      close();
      opts.onSwitchSeat?.(agentId, replayUid);
      return;
    }
    const kb = t.closest('[data-sp-kline]');
    if (kb) {
      ev.preventDefault?.(); ev.stopPropagation?.();
      const code = kb.getAttribute('data-sp-kline') || '';
      const nm = kb.getAttribute('data-sp-kname') || '';
      close();
      opts.onOpenKline?.(code, nm);
    }
  }

  function onDocClick(ev) {
    if (!state) return;
    const t = ev.target;
    if (cardEl && (t === cardEl || nodeInside(t, cardEl))) return;
    if (state.anchorEl && (t === state.anchorEl || nodeInside(t, state.anchorEl))) return;
    close();
  }

  function onDocKeydown(ev) {
    if (state && ev?.key === 'Escape') close();
  }

  function onResize() {
    if (state) reposition();
  }

  function bind(flag) {
    if (flag === bound) return;
    bound = flag;
    if (flag) {
      doc?.addEventListener?.('click', onDocClick, true);
      doc?.addEventListener?.('keydown', onDocKeydown);
      win?.addEventListener?.('resize', onResize);
    } else {
      doc?.removeEventListener?.('click', onDocClick, true);
      doc?.removeEventListener?.('keydown', onDocKeydown);
      win?.removeEventListener?.('resize', onResize);
    }
  }

  function liveAnchorRect() {
    const el = state?.anchorEl;
    if (!el || el.isConnected === false) return null;
    const rect = el.getBoundingClientRect?.();
    if (!rect) return null;
    const w = Number(rect.width) || 0;
    const h = Number(rect.height) || 0;
    if (w <= 0 && h <= 0) return null;
    return rect;
  }

  function reposition() {
    if (!state || !cardEl) return;
    const a = liveAnchorRect();
    if (!a) { close(); return; }
    const vw = Number(win?.innerWidth) > 0 ? Number(win.innerWidth) : 1280;
    const vh = Number(win?.innerHeight) > 0 ? Number(win.innerHeight) : 800;
    const cw = Number(cardEl.offsetWidth) > 0 ? Number(cardEl.offsetWidth) : PET_CARD_W;
    const ch = Number(cardEl.offsetHeight) > 0 ? Number(cardEl.offsetHeight) : PET_CARD_H;
    const pos = computePetCardPos(a, vw, vh, cw, ch);
    cardEl.style.left = `${pos.x}px`;
    cardEl.style.top = `${pos.y}px`;
    cardEl.setAttribute?.('data-placement', pos.placement);
  }

  function update(model) {
    if (!state || !cardEl) return;
    if (!liveAnchorRect()) { close(); return; }
    const data = buildPetCardModel(model, state.agentId, state.replayUid);
    state.data = data;
    const html = buildPetCardHtml(data);
    if (html !== lastHtml) {
      cardEl.innerHTML = html;
      lastHtml = html;
    }
    cardEl.hidden = false;
    reposition();
  }

  function open(agentId, replayUid, anchorEl, model) {
    if (!ensureEl()) return false;
    state = { agentId: String(agentId || ''), replayUid: String(replayUid || ''), anchorEl: anchorEl || null, data: null };
    lastHtml = '';
    bind(true);
    update(model);
    return Boolean(state);
  }

  function close() {
    if (cardEl) { cardEl.hidden = true; lastHtml = ''; }
    state = null;
    bind(false);
  }

  function destroy() {
    state = null;
    bind(false);
    cardEl?.removeEventListener?.('click', onCardClick);
    cardEl?.remove?.();
    cardEl = null;
    lastHtml = '';
  }

  return {
    open, update, close, destroy, reposition,
    isOpen: () => Boolean(state),
    getElement: () => cardEl,
    getData: () => state?.data || null,
    getAnchor: () => state?.anchorEl || null,
  };
}
