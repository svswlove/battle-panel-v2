// 选股卡 · 玻璃 Bento 卡片网格渲染、窗口化分页与 K 线多股并列池透传（import 期零 DOM 副作用）
import {
  esc, isNum, num, pct, numCell, dsTip, scoreInfo, priceOf, turnoverOf, valuationOf,
  hitBadges, roleBadge, zgTags, gapWarnBadge, sectorCell, hintCell, hintTip, stratKeyOfGroup,
} from './cells.js';

export const STOCK_CARD_H = 224;
export const ETF_CARD_H = 196;
export const CARD_GAP = 12;
export const CARD_BUFFER_ROWS = 2;

export function computeGridCols(vpEl) {
  const w = (vpEl && vpEl.clientWidth) ? Number(vpEl.clientWidth) : 0;
  if (w <= 0) return 3;
  if (w >= 1180) return 4;
  if (w >= 820) return 3;
  if (w >= 520) return 2;
  return 1;
}

export function buildKlinePool(S) {
  const rows = (S && Array.isArray(S.view)) ? S.view : [];
  const out = [];
  const seen = Object.create(null);
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    if (!r || !r.code) continue;
    const code = String(r.code).trim();
    if (!code || /\.TI$/i.test(code) || seen[code]) continue;
    seen[code] = 1;
    out.push({ code, name: r.name || code });
  }
  return out;
}

export function syncKlinePools(S) {
  const container = S && S.el && S.el.rows;
  if (!container || !container.querySelectorAll) return [];
  const list = buildKlinePool(S);
  const passList = list.length >= 2 ? list : null;
  const nodes = container.querySelectorAll('[data-open-kline]');
  for (let i = 0; i < nodes.length; i++) {
    nodes[i]._klineList = passList;
  }
  return list;
}

function liveMetaOf(r, S, isTradingNow, vrRaw) {
  const lq = S.livePct[r.code];
  const pctVal = (lq && lq.pct != null) ? lq.pct : r.pct;
  const p5Val = (lq && lq.pct_5m != null) ? lq.pct_5m : r.pct_5m;
  const isLivePhase = S.livePhase === 'intraday' || (!S.livePhase && isTradingNow());
  const pctTip = (lq && lq.last != null)
    ? ((isLivePhase ? '实时 ' : '收盘 ') + Number(lq.last).toFixed(2)
      + '（昨收 ' + Number(lq.pre).toFixed(2) + '）· ' + (lq.asof || ''))
    : (S.liveApplied && S.liveAt ? ((isLivePhase ? '盘中实时 ' : '收盘实时 ') + S.liveAt) : '');
  const vrVal = (lq && lq.vr != null) ? lq.vr : vrRaw;
  const vrTip = (lq && lq.vr != null)
    ? ((isLivePhase ? '盘中实时量比' : '全日量比')
      + '（累计 ' + Number(lq.vol || 0).toFixed(0) + ' 手 / 前20日均量）· ' + (lq.asof || ''))
    : '';
  return { pctVal, p5Val, pctTip, vrVal, vrTip };
}

function cleanBuyHint(raw) {
  const s = String(raw || '').trim();
  if (!s || /不开源|仅供参考/.test(s)) return '';
  return s;
}

function triggerSummaryOf(r, S) {
  const bh = cleanBuyHint(r && r.zg_buy_hint);
  if (bh) return bh;
  const code6 = (r && r.code6) || String((r && r.code) || '').split('.')[0];
  const h = (S && S.hints && S.hints.state === 'ok') ? S.hints.map[code6] : null;
  if (h && h[4]) return String(h[4]);
  const d = r && r.defense;
  if (d && d.distance_pct != null) {
    const lb = d.label || d.kind || '防线';
    return '止损参考：' + lb + ' ' + pct(d.distance_pct);
  }
  if (r && r.badge && r.badge.desc) return String(r.badge.desc);
  return '点击卡片查看 K 线与完整多空结构';
}

export function stockCardHtml(r, S, isTradingNow) {
  const inPool = S.poolSet.has(r.code);
  const code6 = r.code6 || String(r.code || '').split('.')[0];
  const vetoList = ((r.score || {}).veto_reason || []).filter((x) => /^(V1|V2)/.test(String(x)));
  const vetoed = vetoList.length > 0;
  const vetoTip = vetoed ? ('一票否决：' + vetoList.join('；')) : '';
  const { pctVal, p5Val, pctTip, vrVal, vrTip } = liveMetaOf(r, S, isTradingNow, r.vol_ratio);
  const sc = scoreInfo(r, S);
  const gradeCls = sc.grade ? (' is-g' + esc(sc.grade)) : '';
  const barW = sc.score != null ? Math.max(4, Math.min(100, Math.round(sc.score))) : 0;
  const sk = stratKeyOfGroup(S && S.group);
  const scLabel = (S && S.zgClean !== false) ? '底座分' : (sk ? (sk + '分') : '评分');
  const px = priceOf(r, S);
  const turn = turnoverOf(r);
  const val = valuationOf(r);
  const why = triggerSummaryOf(r, S);
  const cardTip = [r.code, cleanBuyHint(r.zg_buy_hint), vetoTip].filter(Boolean).join(' · ');

  const gradeHtml = sc.grade
    ? '<span class="sel-grade-pill g-' + esc(sc.grade) + '" title="' + esc(dsTip(S, code6))
      + '">' + esc(sc.grade) + (sc.score != null ? ' ' + sc.score.toFixed(0) : '') + '</span>'
    : (sc.score != null
      ? '<span class="sel-grade-pill" title="' + esc(dsTip(S, code6)) + '">' + sc.score.toFixed(1) + '</span>'
      : '');

  const m2Html = turn != null
    ? '<div class="sel-bc-kv"><span>换手</span><b>' + esc(num(turn, 2)) + '%</b></div>'
    : '<div class="sel-bc-kv"><span>量比</span><b data-k="vr"' + (vrTip ? ' title="' + esc(vrTip) + '"' : '')
      + '>' + numCell(vrVal, 2, false) + '</b></div>';
  const m3Html = val
    ? '<div class="sel-bc-kv"><span>' + esc(val.label) + '</span><b>' + esc(val.text) + '</b></div>'
    : '<div class="sel-bc-kv"><span>市值</span><b>—</b></div>';
  const m4Html = turn != null
    ? '<div class="sel-bc-kv"><span>量比</span><b data-k="vr"' + (vrTip ? ' title="' + esc(vrTip) + '"' : '')
      + '>' + numCell(vrVal, 2, false) + '</b></div>'
    : '<div class="sel-bc-kv"><span>净额(亿)</span><b>' + numCell(r.flow_yi, 2, true) + '</b></div>';

  return '<article class="sel-bcard pv-card' + (vetoed ? ' veto' : '') + gradeCls
    + '" data-code="' + esc(r.code) + '" data-open-kline="' + esc(r.code)
    + '" data-open-name="' + esc(r.name || r.code) + '"'
    + (cardTip ? ' title="' + esc(cardTip) + '"' : '') + '>'
    + '<div class="sel-bc-top">'
    + '<div class="sel-bc-head">'
    + '<div class="sel-bc-id"><span class="sel-bc-name">' + esc(r.name || r.code) + '</span>'
    + '<span class="sel-bc-code">' + esc(code6) + '</span>' + roleBadge(r) + '</div>'
    + '<div class="sel-bc-right">' + gradeHtml
    + '<span class="sel-bc-pctbox"' + (pctTip ? ' title="' + esc(pctTip) + '"' : '')
    + '><span class="sel-bc-pct" data-k="pct">' + numCell(pctVal, 2, true)
    + '</span><span class="sel-bc-unit">%</span></span>'
    + '<button type="button" class="sel-star' + (inPool ? ' on' : '') + '" data-pool="'
    + esc(r.code) + '" title="' + (inPool ? '移出选股池' : '加入选股池') + '">'
    + (inPool ? '★' : '☆') + '</button></div></div>'
    + '<div class="sel-bc-subrow"><div class="sel-bc-badges">' + hitBadges(r) + zgTags(r) + '</div>'
    + '<div class="sel-bc-badges">' + gapWarnBadge(r, pctVal)
    + '<span class="sel-bc-p5wrap"'
    + (p5Val != null ? ' title="近5分钟涨速' + (S.liveAt ? (' · ' + esc(S.liveAt)) : '') + '"' : '')
    + '>5m <span data-k="pct_5m">' + numCell(p5Val, 2, true) + '</span></span></div></div></div>'
    + '<div class="sel-bc-mid">'
    + '<div class="sel-bc-sec">' + sectorCell(r.sector, r.mainline, r.concept, r.true_cluster) + '</div>'
    + '<div class="sel-bc-score" title="' + esc(dsTip(S, code6)) + '">'
    + '<span class="sel-score-lbl">' + esc(scLabel) + '</span>'
    + '<div class="sel-score-track"><div class="sel-score-fill' + (sc.grade ? ' g-' + esc(sc.grade) : '')
    + '" style="width:' + barW + '%"></div></div>'
    + '<span class="sel-score-num">' + (sc.score != null ? sc.score.toFixed(1) : '—') + '</span></div>'
    + '<div class="sel-bcard-reasons c-df" title="' + esc(hintTip(r, S)) + '">' + hintCell(r, S) + '</div>'
    + '<div class="sel-bc-why" title="' + esc(why) + '">' + esc(why) + '</div></div>'
    + '<div class="sel-bc-foot"><div class="sel-bc-metrics">'
    + '<div class="sel-bc-kv"><span>现价</span><b data-k="price">' + numCell(px, 2, false) + '</b></div>'
    + m2Html + m3Html + m4Html + '</div>'
    + '<span class="sel-bc-kline">K线 ›</span></div></article>';
}

export function etfCardHtml(r, S, isTradingNow) {
  const code6 = r.code6 || String(r.code || '').split('.')[0];
  const { pctVal, p5Val, pctTip, vrVal, vrTip } = liveMetaOf(r, S, isTradingNow, r.ratio);
  const px = priceOf(r, S);
  const pxDec = (px != null && px < 10) ? 3 : 2;
  const split = r.split_suspect
    ? '<span class="sel-dk warn" title="疑是份额折算（窗口内单日跳空>50%），价格序列不可比">折算</span>' : '';
  const bd = (r.badges || []).map((b) => '<span class="sel-sg ' + esc(b.cls || '')
    + '" title="' + esc(b.desc || '') + '">' + esc(b.label || '') + '</span>').join('');
  const t30 = (r.tail30 == null) ? '<span class="mut">—</span>'
    : '<span class="' + (Number(r.tail30) >= 25 ? 'up' : '') + '">' + Number(r.tail30).toFixed(1) + '%</span>';

  return '<article class="sel-bcard pv-card is-etf" data-code="' + esc(r.code)
    + '" data-open-kline="' + esc(r.code) + '" data-open-name="' + esc(r.name || r.code)
    + '" title="' + esc(r.code) + '">'
    + '<div class="sel-bc-top">'
    + '<div class="sel-bc-head">'
    + '<div class="sel-bc-id"><span class="sel-bc-name">' + esc(r.name || r.code) + '</span>'
    + '<span class="sel-bc-code">' + esc(code6) + '</span></div>'
    + '<div class="sel-bc-right"><span class="sel-etf-cat" title="' + esc(r.sub || '') + '">'
    + esc(r.cat || '—') + '</span>'
    + '<span class="sel-bc-pctbox"' + (pctTip ? ' title="' + esc(pctTip) + '"' : '')
    + '><span class="sel-bc-pct" data-k="pct">' + numCell(pctVal, 2, true)
    + '</span><span class="sel-bc-unit">%</span></span></div></div>'
    + '<div class="sel-bc-subrow"><div class="sel-bc-badges">'
    + (bd || '<span class="mut">平稳跟踪</span>') + split + '</div>'
    + '<div class="sel-bc-badges"><span class="sel-bc-p5wrap"'
    + (p5Val != null ? ' title="近5分钟涨速' + (S.liveAt ? (' · ' + esc(S.liveAt)) : '') + '"' : '')
    + '>5m <span data-k="pct_5m">' + numCell(p5Val, 2, true) + '</span></span></div></div></div>'
    + '<div class="sel-bc-mid">'
    + '<div class="sel-etf-moms">'
    + '<div class="sel-etf-mom"><span>5日涨幅</span><b>' + numCell(r.pct5, 2, true) + '</b></div>'
    + '<div class="sel-etf-mom"><span>20日涨幅</span><b>' + numCell(r.pct20, 2, true) + '</b></div>'
    + '<div class="sel-etf-mom"><span>距MA20</span><b>' + numCell(r.above_ma20, 2, true) + '</b></div>'
    + '</div></div>'
    + '<div class="sel-bc-foot"><div class="sel-bc-metrics">'
    + '<div class="sel-bc-kv"><span>现价</span><b data-k="price">' + numCell(px, pxDec, false) + '</b></div>'
    + '<div class="sel-bc-kv"><span>成交额</span><b>' + (isNum(r.amount_yi) ? esc(num(r.amount_yi, 2)) + '亿' : '—') + '</b></div>'
    + '<div class="sel-bc-kv"><span>量比</span><b data-k="vr"' + (vrTip ? ' title="' + esc(vrTip) + '"' : '')
    + '>' + numCell(vrVal, 2, false) + '</b></div>'
    + '<div class="sel-bc-kv"><span>尾盘占比</span><b>' + t30 + '</b></div></div>'
    + '<span class="sel-bc-kline">K线 ›</span></div></article>';
}

export function paintCardGrid(S, vpEl, cardFn, isEtfMode, isTradingNow) {
  const rowsEl = S.el && S.el.rows;
  if (!vpEl || !rowsEl) return;
  const total = S.view.length;
  if (!total) {
    rowsEl.style.paddingTop = '';
    rowsEl.style.paddingBottom = '';
    rowsEl.style.height = 'auto';
    S.html.rowsH = 'auto';
    S.html.range = '';
    rowsEl.innerHTML = '';
    return;
  }
  const cols = computeGridCols(vpEl);
  const slotH = (isEtfMode ? ETF_CARD_H : STOCK_CARD_H) + CARD_GAP;
  const totalRows = Math.ceil(total / cols);
  const viewH = vpEl.clientHeight || 540;
  const firstRow = Math.max(0, Math.floor(vpEl.scrollTop / slotH) - CARD_BUFFER_ROWS);
  const lastRow = Math.min(totalRows, Math.ceil((vpEl.scrollTop + viewH) / slotH) + CARD_BUFFER_ROWS);
  const firstIdx = firstRow * cols;
  const lastIdx = Math.min(total, lastRow * cols);
  const range = 'card:' + cols + ':' + firstIdx + ':' + lastIdx + ':' + total + ':' + (isEtfMode ? 'e' : 's');
  if (S.html.range === range) return;
  S.html.range = range;
  S.html.rowsH = 'auto';
  rowsEl.style.height = 'auto';
  rowsEl.style.paddingTop = (firstRow * slotH) + 'px';
  rowsEl.style.paddingBottom = (Math.max(0, totalRows - lastRow) * slotH) + 'px';
  const parts = [];
  for (let i = firstIdx; i < lastIdx; i++) {
    parts.push(cardFn(S.view[i], S, isTradingNow));
  }
  rowsEl.innerHTML = '<div class="sel-cgrid" style="--sel-cols:' + cols + '">' + parts.join('') + '</div>';
  syncKlinePools(S);
}
