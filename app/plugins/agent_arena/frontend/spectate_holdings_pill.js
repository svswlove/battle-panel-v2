// app/plugins/agent_arena/frontend/spectate_holdings_pill.js · 桌宠脚底无代码渐进式持仓微胶囊与多宠统一时钟纯函数
import { esc, pct, clsSign } from '../../../web/shared/format.js';

export const CLOCK_DESYNC_MINUTES = 30;
const PAREN_CODE_RE = /[（(]\s*\d{6}(?:\.[A-Za-z]{2,4})?\s*[)）]/g;
const FULL_TS_CODE_RE = /\b\d{6}\.(?:SH|SZ|BJ|TI|CSI|BK)\b/gi;
const EXCH_SUFFIX_RE = /\.(?:SH|SZ|BJ|TI|CSI|BK)\b/gi;

const numOrNull = (v) => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

export function stripStockCodeFromName(rawName) {
  let s = String(rawName || '').trim();
  if (!s) return '持仓标的';
  s = s
    .replace(PAREN_CODE_RE, '')
    .replace(FULL_TS_CODE_RE, '')
    .replace(EXCH_SUFFIX_RE, '')
    .replace(/\d{6}/g, '')
    .replace(/^[\s·\-_/|:：()（）]+|[\s·\-_/|:：()（）]+$/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim();
  return s || '持仓标的';
}

export function normalizeFighterHoldings(peer, isCur, model) {
  const m = model && typeof model === 'object' ? model : {};
  const live = isCur && m.simSession && typeof m.simSession === 'object' ? m.simSession : null;
  const src = live || peer || {};
  const rawPos = Array.isArray(src.positions)
    ? src.positions
    : (Array.isArray(peer?.positions) ? peer.positions : []);
  if (!rawPos.length) return null;

  const valid = [];
  let sumMv = 0;
  for (const p of rawPos) {
    if (!p || typeof p !== 'object') continue;
    const hasQty = p.qty !== undefined && p.qty !== null && p.qty !== '';
    const qty = hasQty ? Number(p.qty) : null;
    if (hasQty && (!Number.isFinite(qty) || qty <= 0)) continue;
    const lp = numOrNull(p.last_price ?? p.price);
    const mv = numOrNull(p.market_value) ?? ((qty !== null && qty > 0 && lp !== null && lp > 0) ? qty * lp : null);
    if (mv !== null && mv > 0) sumMv += mv;
    valid.push({ raw: p, mv });
  }
  if (!valid.length) return null;

  valid.sort((a, b) => {
    const ma = a.mv ?? -1;
    const mb = b.mv ?? -1;
    return mb - ma;
  });

  const cash = numOrNull(src.cash ?? peer?.cash);
  const eqRaw = numOrNull(src.equity ?? peer?.equity);
  const eq = (eqRaw !== null && eqRaw > 0)
    ? eqRaw
    : ((cash !== null && cash >= 0 && sumMv > 0) ? (cash + sumMv) : null);

  const items = valid.map(({ raw, mv }) => {
    const tsCode = String(raw.ts_code || raw.code || '').trim();
    const cleanName = stripStockCodeFromName(raw.name || raw.stock_name || '');
    const pnlVal = numOrNull(raw.pnl_pct ?? raw.return_pct) ?? 0;
    const pnlTxt = pct(pnlVal, 1);
    const pnlCls = clsSign(pnlVal, 'aa-up', 'aa-down');
    const directW = numOrNull(raw.weight_pct ?? raw.pos_pct);
    let weightTxt = '—';
    if (directW !== null && directW >= 0) {
      weightTxt = `${Math.round(Math.min(100, directW) * 10) / 10}%`;
    } else if (eq !== null && eq > 0 && mv !== null && mv >= 0) {
      const w = Math.round(Math.min(100, Math.max(0, (mv / eq) * 100)) * 10) / 10;
      weightTxt = `${w}%`;
    }
    return {
      tsCode,
      cleanName,
      pnlVal,
      pnlTxt,
      pnlCls,
      weightTxt,
      marketValue: mv,
    };
  });

  return {
    count: items.length,
    top: items[0],
    items,
  };
}

export function buildFighterHoldingsPillHtml(agentId, holdings, opts = {}) {
  if (!holdings || !Array.isArray(holdings.items) || !holdings.items.length) return '';
  const aid = String(agentId || '');
  const expanded = Boolean(opts.expanded);
  const openUpward = opts.openUpward !== undefined ? Boolean(opts.openUpward) : true;
  const { top, count, items } = holdings;
  const multiSuffix = count >= 2
    ? `<span class="aa-sp-hold-cnt">· 等${count}只 ${expanded ? '▴' : '▾'}</span>`
    : (expanded ? '<span class="aa-sp-hold-cnt">▴</span>' : '');
  const pillHtml = `<button type="button" class="aa-sp-hold-pill${expanded ? ' is-open' : ''}" data-sp-hold-toggle="${esc(aid)}" aria-expanded="${expanded ? 'true' : 'false'}" title="点击展开/收起持仓明细（点击单行联动切换回放 K 线）"><span class="aa-sp-hold-nm">${esc(top.cleanName)}</span><span class="aa-sp-hold-pnl ${top.pnlCls}">${esc(top.pnlTxt)}</span>${multiSuffix}</button>`;
  if (!expanded) return pillHtml;

  const rowsHtml = items.map((it) => {
    const kAttrs = it.tsCode ? ` data-sp-kline="${esc(it.tsCode)}" data-sp-kname="${esc(it.cleanName)}"` : '';
    return `<button type="button" class="aa-sp-hold-row"${kAttrs} title="点击查看 ${esc(it.cleanName)} 回放 K 线"><span class="aa-sp-hold-rn">${esc(it.cleanName)}</span><span class="aa-sp-hold-rw">${esc(it.weightTxt)}</span><span class="aa-sp-hold-rp ${it.pnlCls}">${esc(it.pnlTxt)}</span></button>`;
  }).join('');
  return `${pillHtml}<div class="aa-sp-hold-pop${openUpward ? ' is-upward' : ''}" role="listbox" aria-label="参战持仓明细">${rowsHtml}</div>`;
}

export function hmToMinutes(hm) {
  const digits = String(hm || '').replace(/\D/g, '');
  if (digits.length < 4) return null;
  const h = Number(digits.slice(0, 2));
  const m = Number(digits.slice(2, 4));
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  return h * 60 + m;
}

export function isClockDesynced(pDay, pHm, mainDay, mainHm, thresholdMin = CLOCK_DESYNC_MINUTES) {
  const d1 = Number(pDay) || 1;
  const d0 = Number(mainDay) || 1;
  if (d1 !== d0) return true;
  const m1 = hmToMinutes(pHm);
  const m0 = hmToMinutes(mainHm);
  if (m1 === null || m0 === null) return false;
  return Math.abs(m1 - m0) >= thresholdMin;
}

export function formatSpectateFighterClock(pDay, pHm, mainDay, mainHm, opts = {}) {
  const hm = String(pHm || '').slice(0, 5);
  if (!hm) return '';
  const day = Number(pDay) || 1;
  const showDay = Boolean(opts.forceDayPrefix) || isClockDesynced(day, hm, mainDay, mainHm);
  return showDay ? `D${day} ${hm}` : hm;
}
