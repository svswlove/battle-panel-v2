// 选股卡 · 玻璃 Bento 卡片网格渲染、窗口化分页与 K 线多股并列池透传
import {
  esc, isNum, num, numCell, dsTip, scoreInfo, scoreBarScale, priceOf, turnoverOf, valuationOf, code6Of, liveMetaOf,
  hitBadges, roleBadge, zgTags, gapWarnBadge, sectorCell, hintCell, hintTip, stratKeyOfGroup,
} from './cells.js';
import { pcStampHtml, isPcTrap } from './perfect_chart.js';
import { cardTrackBarHtml } from './history.js';

export const STOCK_CARD_H = 236;
export const ETF_CARD_H = 196, CARD_GAP = 12, CARD_BUFFER_ROWS = 2;

export const computeGridCols = (vpEl) => {
  const w = Number((vpEl && vpEl.clientWidth) || 0);
  return w <= 0 ? 3 : (w >= 1280 ? 4 : (w > 960 ? 3 : (w > 600 ? 2 : 1)));
};

export function buildKlinePool(S) {
  const out = [], seen = Object.create(null);
  for (const r of ((S && Array.isArray(S.view)) ? S.view : [])) {
    const code = r && r.code ? String(r.code).trim() : '';
    if (!code || /\.TI$/i.test(code) || seen[code]) continue;
    seen[code] = 1; out.push({ code, name: r.name || code });
  }
  return out;
}
export function syncKlinePools(S) {
  const box = S && S.el && S.el.rows;
  if (!box || !box.querySelectorAll) return [];
  const list = buildKlinePool(S), passList = list.length >= 2 ? list : null;
  box.querySelectorAll('[data-open-kline]').forEach((n) => { n._klineList = passList; });
  return list;
}
const cleanBuyHint = (raw) => { const s = String(raw || '').trim(); return (!s || /不开源|仅供参考/.test(s)) ? '' : s; };
const kv = (lbl, valHtml, attrs = '') => `<div class="sel-bc-kv"><span>${lbl}</span><b${attrs}>${valHtml}</b></div>`;
const p5Html = (p5Val, liveAt) => `<span class="sel-bc-p5wrap"${p5Val != null ? ` title="近5分钟涨速${liveAt ? ` · ${esc(liveAt)}` : ''}"` : ''}>5m <span data-k="pct_5m">${numCell(p5Val, 2, true)}</span></span>`;
const pctBox = (pctVal, pctTip) => `<span class="sel-bc-pctbox"${pctTip ? ` title="${esc(pctTip)}"` : ''}><span class="sel-bc-pct" data-k="pct">${numCell(pctVal, 2, true)}</span><span class="sel-bc-unit">%</span></span>`;

export function stockCardHtml(r, S, isTradingNow) {
  const inPool = S.poolSet.has(r.code), code6 = code6Of(r), vetoList = ((r.score || {}).veto_reason || []).filter((x) => /^(V1|V2)/.test(String(x)));
  const trap = isPcTrap(r, S);
  const vetoTip = vetoList.length ? `一票否决：${vetoList.join('；')}` : '', { pctVal, p5Val, pctTip, vrVal, vrTip } = liveMetaOf(r, S, isTradingNow, r.vol_ratio);
  const sc = scoreInfo(r, S), barW = sc.score != null ? Math.max(4, Math.min(100, Math.round(sc.score))) : 0, barScale = scoreBarScale(sc.score);
  const sk = stratKeyOfGroup(S && S.group), scLabel = (S && S.zgClean !== false) ? '底座分' : (sk ? `${sk}分` : '评分');
  const px = priceOf(r, S), turn = turnoverOf(r), val = valuationOf(r), hintsHtml = hintCell(r, S);
  const cardTip = [r.code, cleanBuyHint(r.zg_buy_hint), vetoTip].filter(Boolean).join(' · '), tipDs = esc(dsTip(S, code6));
  const gradeHtml = sc.grade ? `<span class="sel-grade-pill g-${esc(sc.grade)}" title="${tipDs}">${esc(sc.grade)}${sc.score != null ? ` ${sc.score.toFixed(0)}` : ''}</span>`
    : (sc.score != null ? `<span class="sel-grade-pill" title="${tipDs}">${sc.score.toFixed(1)}</span>` : '');
  const vrAttr = ` data-k="vr"${vrTip ? ` title="${esc(vrTip)}"` : ''}`;
  const m2 = turn != null ? kv('换手', `${esc(num(turn, 2))}%`) : kv('量比', numCell(vrVal, 2, false), vrAttr);
  const m3 = val ? kv(esc(val.label), esc(val.text)) : kv('市值', '—');
  const m4 = turn != null ? kv('量比', numCell(vrVal, 2, false), vrAttr) : kv('净额(亿)', numCell(r.flow_yi, 2, true));
  return `<article class="sel-bcard pv-card${vetoList.length ? ' veto' : ''}${trap ? ' is-trap' : ''}${sc.grade ? ` is-g${esc(sc.grade)}` : ''}" data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name || r.code)}" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name || r.code)}" data-no-hover-card="1"${cardTip ? ` title="${esc(cardTip)}"` : ''}>`
    + `<div class="sel-bc-top"><div class="sel-bc-head"><div class="sel-bc-id"><span class="sel-bc-name">${esc(r.name || r.code)}</span><span class="sel-bc-code">${esc(code6)}</span>${roleBadge(r)}</div>`
    + `<div class="sel-bc-right">${gradeHtml}${pctBox(pctVal, pctTip)}<button type="button" class="sel-star${inPool ? ' on' : ''}" data-pool="${esc(r.code)}" title="${inPool ? '移出选股池' : '加入选股池'}">${inPool ? '★' : '☆'}</button></div></div>`
    + `<div class="sel-bc-subrow"><div class="sel-bc-badges">${hitBadges(r)}${zgTags(r)}${pcStampHtml(r, S)}</div><div class="sel-bc-badges">${gapWarnBadge(r, pctVal)}${p5Html(p5Val, S.liveAt)}</div></div>`
    + `${cardTrackBarHtml(r, S)}</div>`
    + `<div class="sel-bc-mid"><div class="sel-bc-sec">${sectorCell(r.sector, r.mainline, r.concept, r.true_cluster)}</div>`
    + `<div class="sel-bc-score" title="${tipDs}"><span class="sel-score-lbl">${esc(scLabel)}</span><div class="sel-score-track"><div class="sel-score-fill${sc.grade ? ` g-${esc(sc.grade)}` : ''}" data-score-pct="${barW}" style="transform:scaleX(${barScale})"></div></div><span class="sel-score-num">${sc.score != null ? sc.score.toFixed(1) : '—'}</span></div>`
    + (hintsHtml ? `<div class="sel-bcard-reasons c-df" title="${esc(hintTip(r, S))}">${hintsHtml}</div>` : '') + '</div>'
    + `<div class="sel-bc-foot"><div class="sel-bc-metrics">${kv('现价', numCell(px, 2, false), ' data-k="price"')}${m2}${m3}${m4}</div><span class="sel-bc-kline">K线 ›</span></div></article>`;
}
export function etfCardHtml(r, S, isTradingNow) {
  const code6 = code6Of(r), { pctVal, p5Val, pctTip, vrVal, vrTip } = liveMetaOf(r, S, isTradingNow, r.ratio), px = priceOf(r, S);
  const split = r.split_suspect ? '<span class="sel-dk warn" title="疑是份额折算（窗口内单日跳空>50%），价格序列不可比">折算</span>' : '';
  const bd = (r.badges || []).map((b) => `<span class="sel-sg ${esc(b.cls || '')}" title="${esc(b.desc || '')}">${esc(b.label || '')}</span>`).join('');
  const t30 = r.tail30 == null ? '<span class="mut">—</span>' : `<span class="${Number(r.tail30) >= 25 ? 'up' : ''}">${Number(r.tail30).toFixed(1)}%</span>`;
  return `<article class="sel-bcard pv-card is-etf" data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name || r.code)}" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name || r.code)}" data-no-hover-card="1" title="${esc(r.code)}">`
    + `<div class="sel-bc-top"><div class="sel-bc-head"><div class="sel-bc-id"><span class="sel-bc-name">${esc(r.name || r.code)}</span><span class="sel-bc-code">${esc(code6)}</span></div>`
    + `<div class="sel-bc-right"><span class="sel-etf-cat" title="${esc(r.sub || '')}">${esc(r.cat || '—')}</span>${pctBox(pctVal, pctTip)}</div></div>`
    + `<div class="sel-bc-subrow"><div class="sel-bc-badges">${bd || '<span class="mut">平稳跟踪</span>'}${split}</div><div class="sel-bc-badges">${p5Html(p5Val, S.liveAt)}</div></div></div>`
    + `<div class="sel-bc-mid"><div class="sel-etf-moms">${[['5日涨幅', r.pct5], ['20日涨幅', r.pct20], ['距MA20', r.above_ma20]].map(([l, v]) => `<div class="sel-etf-mom"><span>${l}</span><b>${numCell(v, 2, true)}</b></div>`).join('')}</div></div>`
    + `<div class="sel-bc-foot"><div class="sel-bc-metrics">${kv('现价', numCell(px, (px != null && px < 10) ? 3 : 2, false), ' data-k="price"')}${kv('成交额', isNum(r.amount_yi) ? `${esc(num(r.amount_yi, 2))}亿` : '—')}`
    + `${kv('量比', numCell(vrVal, 2, false), ` data-k="vr"${vrTip ? ` title="${esc(vrTip)}"` : ''}`)}${kv('尾盘占比', t30)}</div><span class="sel-bc-kline">K线 ›</span></div></article>`;
}
export function paintCardGrid(S, vpEl, cardFn, isEtfMode, isTradingNow) {
  const rowsEl = S.el && S.el.rows;
  if (!vpEl || !rowsEl) return;
  if (!vpEl._selCardRo && typeof ResizeObserver === 'function') {
    const ro = new ResizeObserver(() => {
      if (!S.alive || !vpEl.isConnected) { ro.disconnect(); vpEl._selCardRo = null; return; }
      if (S.viewMode !== 'card') return;
      const nextCols = computeGridCols(vpEl);
      if (nextCols !== S._lastCardCols && typeof S._repaintCards === 'function') { S.html.range = null; S._repaintCards(); }
    });
    ro.observe(vpEl); vpEl._selCardRo = ro;
  }
  S._repaintCards = () => paintCardGrid(S, vpEl, S.mode === 'etf' ? etfCardHtml : stockCardHtml, S.mode === 'etf', isTradingNow);
  const total = S.view.length;
  if (!total) { Object.assign(rowsEl.style, { paddingTop: '', paddingBottom: '', height: 'auto' }); S.html.rowsH = 'auto'; S.html.range = ''; rowsEl.innerHTML = ''; S.html.empty = ''; return; }
  const cols = computeGridCols(vpEl), slotH = (isEtfMode ? ETF_CARD_H : STOCK_CARD_H) + CARD_GAP, totalRows = Math.ceil(total / cols), viewH = vpEl.clientHeight || 540;
  S._lastCardCols = cols;
  const firstRow = Math.max(0, Math.floor(vpEl.scrollTop / slotH) - CARD_BUFFER_ROWS), lastRow = Math.min(totalRows, Math.ceil((vpEl.scrollTop + viewH) / slotH) + CARD_BUFFER_ROWS);
  const firstIdx = firstRow * cols, lastIdx = Math.min(total, lastRow * cols), range = `card:${cols}:${firstIdx}:${lastIdx}:${total}:${isEtfMode ? 'e' : 's'}`;
  if (S.html.range === range) return;
  S.html.range = range; S.html.rowsH = 'auto';
  Object.assign(rowsEl.style, { height: 'auto', paddingTop: `${firstRow * slotH}px`, paddingBottom: `${Math.max(0, totalRows - lastRow) * slotH}px` });
  const parts = [];
  for (let i = firstIdx; i < lastIdx; i++) parts.push(cardFn(S.view[i], S, isTradingNow));
  rowsEl.innerHTML = `<div class="sel-cgrid" style="--sel-cols:${cols}">${parts.join('')}</div>`;
  syncKlinePools(S);
}
