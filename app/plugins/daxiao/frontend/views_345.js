// 大霄观测视图 ③（全市场好股票）④（股票评分卡 + 九维详情弹窗）⑤（宏观经济 20 指标）
import { createSphere } from './sphere.js';
import {
  MARKETS, ACTS, BABIES, MACRO_CAT_META, MACRO_SPANS, esc, escAttr, clampPct, num, sgn,
  clsNum, zoneOf, pillClsOf, gradePillCls, tempOf, starsHtml, miniBar, detailsBox,
  scoreColor, distColor, mktTag,
} from './helpers.js';
import { macroCardHtml, bindMacroChartTooltips } from './charts.js';

const sortNullLast = (rows, getV, desc) => rows.sort((a, b) => {
  const va = getV(a), vb = getV(b);
  return va == null && vb == null ? 0 : va == null ? 1 : vb == null ? -1 : (desc ? vb - va : va - vb);
});
const favBtn = (code, isFav, title) => `<button type="button" class="dx-fav-btn${isFav ? ' on' : ''}" data-fav="${escAttr(code)}"${title ? ` title="${isFav ? '取消收藏' : title}"` : ''}>${isFav ? '★' : '☆'}</button>`;
const dimBars = (r, dims) => dims.map((d) => {
  const v = r.dims?.[d.key];
  return v == null ? `<i class="miss" title="${escAttr(`${d.label}：缺失`)}"></i>` : `<i style="height:${Math.max(15, clampPct(v)).toFixed(0)}%;background:${scoreColor(v)}" title="${escAttr(`${d.label}：${num(v, 1)}`)}"></i>`;
}).join('');

function openModal(self, titleHtml, bodyHtml, { aria = '', extraBtns = '' } = {}) {
  const scrim = self._root?.querySelector('[data-modal="score"]');
  if (!scrim) return;
  scrim.hidden = false;
  scrim.innerHTML = `<div class="dx-modal-card" role="dialog" aria-modal="true"${aria ? ` aria-label="${escAttr(aria)}"` : ''}><div class="dx-modal-hd"><div class="dx-modal-title">${titleHtml}</div><div style="display:flex;align-items:center;gap:8px">${extraBtns}<button type="button" class="dx-modal-x" data-modal-close="1" aria-label="关闭">✕</button></div></div><div class="dx-modal-bd">${bodyHtml}</div></div>`;
  scrim.querySelector('[data-modal-close="1"]').onclick = () => self._hideScoreModal();
}

function scoreCardInner(r, dims, { showFav, isFav, showBarTitle }) {
  const raw = r.raw || {}, g = r.partial ? '部分分' : (r.grade || '缺失'), pill = `<span class="dx-pill ${gradePillCls(r)}">${esc(g)}</span>`, ts = r.ts_code || r.code;
  return `<div class="dx-sc-it-top"><div><div class="dx-sc-it-name dx-stock-name" data-open-kline="${escAttr(ts)}" data-open-name="${escAttr(r.name)}" title="点击打开 K 线">${esc(r.name)}</div><div class="dx-sc-it-code">${esc(showFav ? r.code : ts)}</div></div>${showFav ? `<div style="display:flex;align-items:center;gap:4px">${pill}${favBtn(r.code, isFav, '加入收藏')}</div>` : pill}</div>`
    + `<div class="dx-sc-it-mid"><span class="dx-sc-it-score" style="color:${r.partial ? 'var(--dim)' : scoreColor(r.score)}">${num(r.score, 1)}<small style="font-size:0.72rem;color:var(--dim);font-weight:400"> /100</small></span><span>${r.partial ? `<span class="dx-muted" style="font-size:0.7rem">${showFav ? '部分分' : '部分分不评星'}</span>` : starsHtml(r.stars)}</span></div>`
    + `<div class="dx-sc-it-act">${esc(r.action || '部分维度评估')}</div>`
    + `<div class="dx-sc-kpis"><div class="dx-sc-kpi"><span>股息率</span><b>${num(raw.div, 2)}%</b></div><div class="dx-sc-kpi"><span>市净率</span><b>${num(raw.pb, 2)}</b></div><div class="dx-sc-kpi"><span>总市值</span><b>${num(raw.mcap, 0)}亿</b></div></div>`
    + `${showBarTitle ? '<div><div class="dx-muted" style="font-size:0.68rem;margin-bottom:3px">九维结构概览</div>' : ''}<div class="dx-sc-mini-bars">${dimBars(r, dims)}</div>${showBarTitle ? '</div>' : ''}`
    + `<div class="dx-sc-it-btns"><button type="button" class="dx-btn primary mini" data-score-detail="${escAttr(r.code)}">查看九维评分</button><button type="button" class="dx-btn mini" data-open-kline="${escAttr(r.ts_code || r.code)}" data-open-name="${escAttr(r.name)}">K线</button></div>`;
}

function b3Rows(self) {
  const f = self._b3, q = (f.q || '').toLowerCase(), tOf = (r) => tempOf(r.pe_pct, f.emo, f.cap);
  const out = (self._data.branch3?.rows || []).filter((r) => (!f.favOnly || self._favs.has(String(r.code)))
    && (!f.market || r.market === f.market) && (!f.baby || r.baby === f.baby)
    && (!q || String(r.code).toLowerCase().includes(q) || String(r.name).toLowerCase().includes(q)) && (!f.act || zoneOf(tOf(r))[1] === f.act));
  return sortNullLast(out, (r) => (f.sort === 'temp' ? tOf(r) : r[f.sort]), f.sort === 'div' || f.sort === 'mcap');
}

export function paintTab3Rows(self) {
  const pane = self._pane('3');
  if (!pane) return;
  const rows = b3Rows(self), sMap = self._scoreMap(), babyMap = { '贴合婴儿底': 'baby', '已脱离底部': 'fair', '已反弹': 'top' };
  let buyN = 0, watchN = 0, sellN = 0, babyN = 0;
  for (const r of rows) {
    const t = tempOf(r.pe_pct, self._b3.emo, self._b3.cap);
    if (t != null) { if (t <= 45) buyN++; else if (t <= 65) watchN++; else sellN++; }
    if (r.baby === '贴合婴儿底') babyN++;
  }
  const sumBox = pane.querySelector('[data-b3-sum="1"]');
  if (sumBox) sumBox.innerHTML = `<div class="dx-sum-top"><span class="dx-sum-total">当前命中好股票 <b data-out="count">${rows.length}</b> 只</span><span class="dx-pill baby">买入区 ${buyN} 只</span><span class="dx-pill fair">观望区 ${watchN} 只</span><span class="dx-pill top">卖出/止盈区 ${sellN} 只</span><span class="dx-pill accent">贴合婴儿底 ${babyN} 只</span></div><div class="dx-sum-text">好股票仍需好价格：优先筛选距近 1 年低点较近（绿色 ≤10%）、PE 分位较低且处于买入/贴合婴儿底区间的标的。</div>`;
  const miss = (v, fn, d) => (v == null ? '<span class="miss">缺失</span>' : fn(v, d));
  pane.querySelector('tbody').innerHTML = rows.map((r) => {
    const t = tempOf(r.pe_pct, self._b3.emo, self._b3.cap), [zone, act] = zoneOf(t), [mCh, mCls] = mktTag(r.code, r.market), ts = r.ts_code || r.code;
    return `<tr data-ctx="stock" data-code="${escAttr(ts)}" data-name="${escAttr(r.name)}"><td><div class="dx-stock-cell">${favBtn(r.code, self._favs.has(String(r.code)), '加入我的收藏')}<span class="dx-mkt-tag ${mCls}">${mCh}</span><span class="dx-stock-name" data-open-kline="${escAttr(ts)}" data-open-name="${escAttr(r.name)}" title="点击打开 K 线">${esc(r.name)}</span><span class="dx-muted dx-mono" style="font-size:0.68rem">${esc(r.code)}</span></div></td>`
      + `<td class="dx-mono">${esc(r.quote_time || '—')}</td><td class="n">${num(r.price, 2)}</td><td class="n ${clsNum(r.chg)}">${sgn(r.chg, 2)}%</td><td class="n">${num(r.pe, 2)}</td><td class="n">${num(r.pb, 2)}</td><td class="n">${miss(r.min_pb, num, 3)}</td><td class="dx-mono">${r.min_pb_date || '<span class="miss">缺失</span>'}</td><td class="n">${miss(r.min_pb_price, num, 2)}</td><td class="n">${miss(r.pb_ratio, (v) => `${num(v, 2)}x`)}</td><td class="n"><b>${num(r.div, 2)}%</b></td><td class="n" title="5Y 截至 ${escAttr(r.pe_window || '—')}，样本 ${esc(r.pe_n || 0)} 天">${miss(r.pe_pct, (v) => `${num(v, 1)}%`)}</td><td class="n" style="color:${distColor(r.dist_low)};font-weight:600">${miss(r.dist_low, (v) => `${sgn(v, 2)}%`)}</td><td class="n">${miniBar(t)}</td><td class="c"><span class="dx-pill ${pillClsOf(t)}">${esc(zone)}</span></td><td>${esc(act)}</td><td class="c">${r.baby ? `<span class="dx-pill ${babyMap[r.baby] || 'neutral'}">${esc(r.baby)}</span>` : '<span class="miss">缺失</span>'}</td><td class="c">${sMap.has(String(r.code)) ? `<span class="dx-link" data-jump-score="${escAttr(r.code)}">评分</span> · ` : ''}<span class="dx-link" data-open-kline="${escAttr(r.ts_code || r.code)}" data-open-name="${escAttr(r.name)}">K线</span></td></tr>`;
  }).join('') || '<tr><td colspan="18" class="dx-empty">当前筛选条件下无匹配好股票</td></tr>';
}

export function renderTab3(self) {
  const b3 = self._data.branch3 || {}, pane = self._pane('3');
  const filterSelects = [['market', '市场', MARKETS], ['act', '建议', ACTS], ['baby', '婴儿底', BABIES]]
    .map(([k, lbl, arr]) => `<span>${lbl} <select class="dx-ctl-inp" data-f="${k}"><option value="">全部</option>${arr.map((o) => `<option${o === self._b3[k] ? ' selected' : ''}>${o}</option>`).join('')}</select></span>`).join('');
  const sortOpts = [['temp', '大霄温度（低→高）'], ['div', '股息率（高→低）'], ['pe', 'PE（低→高）'], ['mcap', '市值（高→低）'], ['pb_ratio', '距历史最低PB（近→远）'], ['dist_low', '距近1年低点（近→远）']]
    .map(([v, t]) => `<option value="${v}"${v === self._b3.sort ? ' selected' : ''}>${t}</option>`).join('');
  const sliders = [['emo', '市场情绪温度（恐惧 ↔ 贪婪）', ['0 极度恐惧', '50 中性', '100 极度贪婪']], ['cap', '长线资金温度（增持/入场 ↔ 减持/退出）', ['0 积极入场', '50 观望不动', '100 减持退出']]]
    .map(([k, title, marks]) => `<div class="dx-slider-item"><div class="dx-slider-hd"><b>${title}</b><span class="dx-slider-val" data-out="${k}">${self._b3[k]}</span></div><input type="range" min="0" max="100" step="1" data-sl="${k}" value="${self._b3[k]}"><div class="dx-slider-scale">${marks.map((m) => `<span>${m}</span>`).join('')}</div></div>`).join('');

  pane.innerHTML = `<div class="dx-card"><div class="dx-card-hd"><div class="dx-card-title"><h2>全市场好股票 · 李大霄规则筛选</h2><span class="dx-card-sub">非ST/退 · 上市≥1年 · 总市值≥200亿 · 0&lt;PE≤25 · 股息率≥3%</span></div><div class="dx-card-meta">默认情绪 75 / 资金 10 ｜ 已解锁全部研判列</div></div>
    <div class="dx-sliders-box" style="margin-bottom:12px">${sliders}</div><div class="dx-summary-strip" data-b3-sum="1" style="margin-bottom:12px"></div>
    <div class="dx-filter-bar" style="margin-bottom:10px"><button type="button" class="dx-chip${!self._b3.favOnly ? ' on' : ''}" data-b3view="all">全部好股票</button><button type="button" class="dx-chip${self._b3.favOnly ? ' on' : ''}" data-b3view="fav">★ 我的收藏 <span data-fav-cnt="3">${self._favs.size}</span></button>${filterSelects}<span>排序 <select class="dx-ctl-inp" data-f="sort">${sortOpts}</select></span><input class="dx-ctl-inp" type="text" data-f="q" placeholder="代码 / 名称检索" value="${escAttr(self._b3.q)}" style="width:136px"><button type="button" class="dx-btn mini" data-act="b3-reset">↺ 默认滑块</button></div>
    <div class="dx-tbl-wrap"><table class="dx-tbl"><thead><tr><th>名称 / 代码</th><th>行情时间</th><th class="n">现价</th><th class="n">当日%</th><th class="n">PE</th><th class="n">PB</th><th class="n" title="10Y 最低PB">最低PB</th><th>最低日</th><th class="n">当时价</th><th class="n">PB÷最低</th><th class="n">股息率%</th><th class="n">估值分位%</th><th class="n">距近1年低点</th><th class="n">大霄温度</th><th class="c">区间</th><th>操作建议</th><th class="c">婴儿底信号</th><th class="c">操作</th></tr></thead><tbody></tbody></table></div>
    ${detailsBox('指标口径说明（股息率 TTM / PE 5Y / 最低PB 10Y / 收藏联动）', [
      `逐股大霄温度 = 0.5×PE分位 + 0.3×情绪温度 + 0.2×资金温度。股息率采用 eltdx TTM 派息 ÷ 现价（截至 ${esc(b3.div_as_of || '—')}）。`,
      'PE/PB 分位基于 eltdx 10Y 日频最近 5Y 子集，最低 PB 基于 10Y 全段；年内低点取前复权近 1 年最低与当日快照之较小值。',
      '本地星标收藏「★」与「⭐ 股票评分卡」互通存储；评分池内的股票可直接点击「评分」查看九维拆解。',
    ])}</div>`;

  pane.oninput = pane.onchange = (ev) => {
    const sl = ev.target.getAttribute?.('data-sl'), f = ev.target.getAttribute?.('data-f');
    if (sl) { self._b3[sl] = Number(ev.target.value); pane.querySelector(`[data-out="${sl}"]`).textContent = ev.target.value; paintTab3Rows(self); }
    else if (f) { self._b3[f] = f === 'q' ? ev.target.value.trim() : ev.target.value; paintTab3Rows(self); }
  };
  pane.onclick = (ev) => {
    const vw = ev.target.closest('[data-b3view]');
    if (vw) { self._b3.favOnly = vw.getAttribute('data-b3view') === 'fav'; pane.querySelectorAll('[data-b3view]').forEach((x) => x.classList.toggle('on', x === vw)); return paintTab3Rows(self); }
    if (ev.target.closest('[data-act="b3-reset"]')) {
      const d3 = self._data.branch3?.slider_default || { emo: 75, cap: 10 };
      ['emo', 'cap'].forEach((k) => { self._b3[k] = d3[k]; pane.querySelector(`[data-sl="${k}"]`).value = pane.querySelector(`[data-out="${k}"]`).textContent = String(d3[k]); });
      return paintTab3Rows(self);
    }
    const fav = ev.target.closest('[data-fav]'), sc = ev.target.closest('[data-jump-score]');
    if (fav) { ev.stopPropagation(); self._toggleFav(fav.getAttribute('data-fav')); paintTab3Rows(self); self._syncFavBadges(); renderTab4List(self); }
    else if (sc) { self._switchTab('4'); showScoreModal(self, sc.getAttribute('data-jump-score')); }
  };
  paintTab3Rows(self);
}

function paintSpotCard(self, code) {
  const box = self._pane('4')?.querySelector('[data-spot="1"]');
  if (!box) return;
  const r = self._scoreMap().get(String(code)) || (self._data.branch4?.rows || [])[0];
  if (r) {
    box.setAttribute('data-ctx', 'stock');
    box.setAttribute('data-code', String(r.ts_code || r.code || ''));
    box.setAttribute('data-name', String(r.name || ''));
  } else {
    box.removeAttribute('data-ctx'); box.removeAttribute('data-code'); box.removeAttribute('data-name');
  }
  box.innerHTML = r ? scoreCardInner(r, self._data.branch4?.dims || [], { showFav: false, showBarTitle: true }) : '<div class="dx-empty">暂无评分对象</div>';
}

export function renderTab4List(self) {
  const host = self._pane('4')?.querySelector('[data-b4-list="1"]');
  if (!host) return;
  const f = self._b4, q = (f.q || '').toLowerCase(), dims = self._data.branch4?.dims || [], gradeMap = { best: '极品好股', good: '优质好股', mid: '一般好股' };
  const rows = sortNullLast((self._data.branch4?.rows || []).filter((r) => !(gradeMap[f.filter] && (r.partial || r.grade !== gradeMap[f.filter]))
    && !(f.filter === 'other' && !r.partial && r.grade !== '谨慎观察' && r.grade !== '回避') && !(f.filter === 'fav' && !self._favs.has(String(r.code)))
    && (!q || String(r.code).toLowerCase().includes(q) || String(r.name).toLowerCase().includes(q))), (r) => (f.sort === 'score' ? r.score : (r.raw || {})[f.sort]), f.dir === 'desc');

  if (!rows.length) { host.innerHTML = '<div class="dx-empty">当前筛选或搜索无匹配标的</div>'; return; }
  if (self._b4.view === 'table') {
    host.innerHTML = `<div class="dx-tbl-wrap" style="max-height:min(62vh,680px)"><table class="dx-tbl"><thead><tr><th>名称 / 代码</th><th class="n">综合评分</th><th>五星</th><th class="c">评级</th><th>动作</th><th class="n">PE</th><th class="n">PB</th><th class="n">股息率%</th><th class="n">ROE%</th><th class="n">市值(亿)</th><th class="c">操作</th></tr></thead><tbody>${rows.map((r) => {
      const raw = r.raw || {}, g = r.partial ? '部分分' : (r.grade || '缺失'), ts = r.ts_code || r.code;
      return `<tr data-ctx="stock" data-code="${escAttr(ts)}" data-name="${escAttr(r.name)}"><td><div class="dx-stock-cell">${favBtn(r.code, self._favs.has(String(r.code)))}<b>${esc(r.name)}</b> <span class="dx-muted dx-mono">${esc(r.code)}</span></div></td><td class="n"><b>${num(r.score, 1)}</b>${r.partial ? ' <span class="dx-muted" style="font-size:0.64rem">部分</span>' : ''}</td><td>${r.partial ? '<span class="dx-muted">—</span>' : starsHtml(r.stars)}</td><td class="c"><span class="dx-pill ${gradePillCls(r)}">${esc(g)}</span></td><td>${esc(r.action || '—')}</td><td class="n">${num(raw.pe, 2)}</td><td class="n">${num(raw.pb, 2)}</td><td class="n">${num(raw.div, 2)}%</td><td class="n">${num(raw.roe, 1)}%</td><td class="n">${num(raw.mcap, 0)}</td><td class="c"><span class="dx-link" data-score-detail="${escAttr(r.code)}">九维详情</span> · <span class="dx-link" data-open-kline="${escAttr(ts)}" data-open-name="${escAttr(r.name)}">K线</span></td></tr>`;
    }).join('')}</tbody></table></div>`;
    return;
  }
  host.innerHTML = `<div class="dx-score-grid">${rows.map((r) => `<div class="dx-sc-item" data-ctx="stock" data-code="${escAttr(r.ts_code || r.code)}" data-name="${escAttr(r.name)}">${scoreCardInner(r, dims, { showFav: true, isFav: self._favs.has(String(r.code)) })}</div>`).join('')}</div>`;
}

function dimSubText(key, r, b4) {
  const raw = r.raw || {};
  if (r.dims?.[key] == null) return b4.missing_reasons?.[key] ? `缺失原因：${b4.missing_reasons[key]}` : '当前财报或序列缺失，未纳入分子分母';
  const md = raw.margin_detail || {}, rd = md.period || raw.report_date || '—';
  switch (key) {
    case 'valuation': return `PE ${num(raw.pe, 2)}（5年分位 ${num(raw.pe_pct, 1)}%） · PB ${num(raw.pb, 2)}（分位 ${num(raw.pb_pct, 1)}%）`;
    case 'roe': return `扣非 ROE TTM ${num(raw.roe, 1)}% · 5年均值 ${num(raw.roe_avg5, 1)}% · 标准差 ${num(raw.roe_std5, 2)}`;
    case 'profit': return `扣非净利率 ${num(raw.net_margin, 1)}% · 现金含量 ${num(raw.cash, 2)} · 单季波动 ${num(raw.q_cv, 2)}`;
    case 'margin': return md.broker ? `券商单季：扣非同比 ${sgn(md.kf_yoy, 1)}% · 归母同比 ${sgn(md.gmu_yoy, 1)}% · 营收同比 ${sgn(md.rev_yoy, 1)}% · ROE同比 ${sgn(md.roe_chg, 1)}%（${rd}）`
      : md.base_neg ? `${md.turn_pos ? '基期为负·本期扭亏' : md.narrowing ? '基期为负·亏损收窄' : '基期为负·亏损扩大'} · 营收同比 ${sgn(md.rev_yoy, 1)}% · 现金流同比 ${sgn(md.ocf_yoy, 1)}%（已做0.7置信折算，${rd}）`
      : `扣非累计同比 ${sgn(md.kf_yoy, 1)}% · 营收同比 ${sgn(md.rev_yoy, 1)}% · 现金流同比 ${sgn(md.ocf_yoy, 1)}% · ROE变动 ${sgn(md.roe_chg, 2)}pct（${rd}）`;
    case 'financial_health': return raw.fh?.bank ? `银行专项：核心一级 ${num(raw.fh.bank.core_tier1, 2)}% · 资本充足 ${num(raw.fh.bank.capital, 2)}% · 不良 ${num(raw.fh.bank.npl, 2)}% · 拨备 ${num(raw.fh.bank.coverage, 1)}%`
      : raw.fh?.debt != null ? `资产负债率 ${num(raw.fh.debt, 1)}% · 有息负债率 ${num(raw.fh.ib, 1)}% · 利息保障 ${num(raw.fh.coverage, 1)}` : '';
    case 'mine_risk': return raw.mine ? `商誉/净资产 ${num(raw.mine.goodwill, 2)}% · 减值/归母 ${num(raw.mine.impairment, 2)}%` : '';
    case 'dividend': return `TTM 股息率 ${num(raw.div, 2)}% · 连续分红 ${raw.years ?? '—'} 年 · 分红率 ${num(raw.payout, 1)}%`;
    case 'stability': return `营收 CAGR ${num(raw.cagr, 1)}% · 增速波动 CV ${num(raw.cv, 2)}`;
    case 'lowpoint': return `年内低点 ${num(raw.year_low, 2)} → 现价 ${num(raw.price, 2)}（距低点 +${num(r.pct_from_low, 1)}%）`;
    default: return '';
  }
}

export function showScoreModal(self, code) {
  const b4 = self._data.branch4 || {}, r = self._scoreMap().get(String(code));
  if (!r) return;
  const dims = b4.dims || [], raw = r.raw || {}, g = r.partial ? '部分分' : (r.grade || '缺失');
  const availDims = dims.filter((d) => r.dims?.[d.key] != null), availW = availDims.reduce((s, d) => s + d.weight, 0);
  const dimRowsHtml = dims.map((d) => {
    const v = r.dims?.[d.key], missing = v == null;
    return `<div class="dx-dim-row"><div class="dx-dim-top"><span class="dx-dim-name">${esc(d.label)}<span class="dx-dim-w">权重 ${Math.round(d.weight * 100)}%</span></span><span class="dx-dim-val" style="color:${missing ? 'var(--dim)' : scoreColor(v)}">${missing ? '缺失' : `${num(v, 1)} 分`}</span></div><div class="dx-dim-bar"><i style="width:${missing ? 0 : clampPct(v).toFixed(1)}%;background:${missing ? 'var(--line)' : scoreColor(v)}"></i></div><div class="dx-dim-sub">${esc(dimSubText(d.key, r, b4))}</div></div>`;
  }).join('');
  const rd = String(raw.report_date || ''), rdText = rd ? (rd.includes('-') ? rd : `${rd.slice(0, 4)}-${rd.slice(4, 6)}-${rd.slice(6, 8)}`) : '—';
  const conclText = r.partial
    ? `仅命中「${availDims.map((d) => d.label).join(' / ')}」${availDims.length} 个有效维度（有效权重 ${num(availW, 2)}），其余维度缺失，当前总分为有效权重归一化部分分，不可直接对等原站 9 维全分。`
    : `九维命中 ${availDims.length}/9 维（有效权重 ${num(availW, 2)}），综合评定为「${g}」，建议「${r.action || '—'}」。财报期 ${rdText}，总市值 ${num(raw.mcap, 0)} 亿。`;
  openModal(
    self, `<span data-ctx="stock" data-code="${escAttr(r.ts_code || r.code)}" data-name="${escAttr(r.name)}" style="display:inline-flex;align-items:center;gap:8px"><b>${esc(r.name)}</b><span class="dx-modal-code">${esc(r.ts_code || r.code)}</span><span class="dx-pill ${gradePillCls(r)}">${esc(g)}</span></span>`,
    `<div class="dx-total-row"><div class="dx-total-num"><b style="color:${r.partial ? 'var(--dim)' : scoreColor(r.score)}">${num(r.score, 1)}</b><span class="dx-muted">/ 100</span>${r.partial ? '' : starsHtml(r.stars)}</div><div class="dx-total-meta"><b>${esc(r.action || '部分维度评估')}</b><span>有效维度 ${availDims.length} / 9（权重 ${num(availW, 2)}） · 财报期 ${esc(rdText)}</span></div></div><div class="dx-dim-list">${dimRowsHtml}</div><div class="dx-concl-box${r.partial ? ' warn' : ''}"><b>综合研判：</b>${esc(conclText)}</div>`,
    { aria: `${r.name} 九维评分详情`, extraBtns: `<button type="button" class="dx-btn mini" data-open-kline="${escAttr(r.ts_code || r.code)}" data-open-name="${escAttr(r.name)}">📈 打开 K 线</button>` },
  );
}

export function renderTab4(self) {
  const b4 = self._data.branch4 || {}, rows = b4.rows || [], pane = self._pane('4'), cntBy = (fn) => rows.filter(fn).length;
  const chips = [['all', '全部', rows.length], ['best', '极品好股', cntBy((r) => !r.partial && r.grade === '极品好股')], ['good', '优质好股', cntBy((r) => !r.partial && r.grade === '优质好股')], ['mid', '一般好股', cntBy((r) => !r.partial && r.grade === '一般好股')], ['other', '观察与部分分', cntBy((r) => r.partial || r.grade === '谨慎观察' || r.grade === '回避')]];
  pane.innerHTML = `<div class="dx-card"><div class="dx-card-hd"><div class="dx-card-title"><h2>股票评分卡 · 九维加权（v2.0）</h2><span class="dx-card-sub">评分池 ${rows.length} 只 ｜ 财报期截至 ${esc(b4.report_max || b4.as_of || '—')} ｜ 权重总计 ${num((b4.weights_sum ?? 1.05) * 100, 0)}%</span></div><div class="dx-span-seg" data-b4view="1">${[['sphere', '🪐 星图+卡片'], ['cards', '🃏 仅卡片墙'], ['table', '📋 列表']].map(([v, l]) => `<button type="button" data-v="${v}"${self._b4.view === v ? ' class="on"' : ''}>${l}</button>`).join('')}</div></div>
    <div class="dx-sc-toolbar" style="margin-bottom:10px"><input class="dx-ctl-inp" type="text" data-f="scq" placeholder="输入池内代码或名称，回车看九维评分" value="${escAttr(self._b4.q)}" style="width:240px"><button type="button" class="dx-btn primary mini" data-act="score">🔍 查看评分</button><span>排序 <select class="dx-ctl-inp" data-f="b4sort">${[['score', '综合评分'], ['div', '股息率'], ['roe', 'ROE'], ['pe', 'PE'], ['pb', 'PB'], ['mcap', '总市值']].map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select></span><button type="button" class="dx-btn mini" data-act="b4dir">${self._b4.dir === 'desc' ? '↓ 从高到低' : '↑ 从低到高'}</button></div>
    <div class="dx-sc-chips" style="margin-bottom:12px">${chips.map(([k, l, c]) => `<button type="button" class="dx-chip${self._b4.filter === k ? ' on' : ''}" data-b4f="${k}">${l} ${c}</button>`).join('')}<button type="button" class="dx-chip${self._b4.filter === 'fav' ? ' on' : ''}" data-b4f="fav">★ 我的收藏 <span data-fav-cnt="4">${self._favs.size}</span></button></div>
    <div class="dx-sphere-wrap" data-sphere-wrap="1"${self._b4.view === 'sphere' ? '' : ' hidden'}><div class="dx-sphere-stage"><div class="dx-sphere-hud"><span class="dx-sphere-hud-tag">🪐 好股票 3D 星图（拖动旋转 · 点击节点看九维拆解）</span><button type="button" class="dx-btn mini" data-act="spin-toggle">${self._b4.autoSpin ? '⏸ 暂停自转' : '▶ 开启自转'}</button></div><div data-sphere-host="1"></div><div class="dx-sphere-foot"><span>绿：极品/优质 · 黄：一般 · 红：观察 · 灰：部分分</span><span>展示前 42 强样本</span></div></div><div class="dx-spot-card" data-spot="1"></div></div>
    <div data-b4-list="1" style="margin-top:12px"></div>
    ${detailsBox('评分模型 v2.0 权重、有效维度与源差说明', [b4.missing_note && `<div class="dx-warn">${esc(b4.missing_note)}</div>`, esc(b4.weights_note || ''), esc(b4.mapping_note || ''), `${esc(b4.version_note || '')} ｜ ${esc(b4.pool_note || '')}`])}</div>`;

  const runPick = () => {
    const q = (self._b4.q = (pane.querySelector('[data-f="scq"]').value || '').trim());
    if (!q) return;
    const hit = rows.find((r) => String(r.code) === q) || rows.find((r) => String(r.name) === q) || rows.find((r) => String(r.code).startsWith(q) || String(r.name).includes(q));
    if (hit) showScoreModal(self, hit.code);
    else openModal(self, '<b>未命中评分池</b>', `<div class="dx-empty">评分池内没有找到「${esc(q)}」。<br>${esc(b4.pool_note || '')}</div>`);
  };
  const scq = pane.querySelector('[data-f="scq"]'), sortSel = pane.querySelector('[data-f="b4sort"]');
  sortSel.value = self._b4.sort;
  scq.onkeydown = (ev) => { if (ev.key === 'Enter') runPick(); };
  scq.oninput = (ev) => { self._b4.q = ev.target.value.trim(); renderTab4List(self); };
  sortSel.onchange = (ev) => { self._b4.sort = ev.target.value; renderTab4List(self); };
  pane.onclick = (ev) => {
    const t = ev.target, toggleOn = (attr, el) => pane.querySelectorAll(`[${attr}]`).forEach((x) => x.classList.toggle('on', x === el));
    if (t.closest('[data-act="score"]')) return runPick();
    const dir = t.closest('[data-act="b4dir"]'), sp = t.closest('[data-act="spin-toggle"]');
    if (dir) { self._b4.dir = self._b4.dir === 'desc' ? 'asc' : 'desc'; dir.textContent = self._b4.dir === 'desc' ? '↓ 从高到低' : '↑ 从低到高'; return renderTab4List(self); }
    if (sp) { self._b4.autoSpin = !self._b4.autoSpin; sp.textContent = self._b4.autoSpin ? '⏸ 暂停自转' : '▶ 开启自转'; return self._sphere?.setAutoSpin(self._b4.autoSpin); }
    const b4f = t.closest('[data-b4f]'), vw = t.closest('[data-v]'), fav = t.closest('[data-fav]'), det = t.closest('[data-score-detail]'), tr = t.closest('tr[data-code]');
    if (b4f) { toggleOn('data-b4f', b4f); self._b4.filter = b4f.getAttribute('data-b4f'); return renderTab4List(self); }
    if (vw) { toggleOn('data-v', vw); self._b4.view = vw.getAttribute('data-v'); pane.querySelector('[data-sphere-wrap="1"]').hidden = self._b4.view !== 'sphere'; self._sphere?.setActive(self._tab === '4' && self._b4.view === 'sphere'); return renderTab4List(self); }
    if (fav) { ev.stopPropagation(); self._toggleFav(fav.getAttribute('data-fav')); self._syncFavBadges(); renderTab4List(self); return paintTab3Rows(self); }
    if (det) return showScoreModal(self, det.getAttribute('data-score-detail'));
    if (tr && !t.closest('[data-open-kline]')) showScoreModal(self, tr.getAttribute('data-code'));
  };

  const host = pane.querySelector('[data-sphere-host="1"]');
  if (host) {
    self._destroySphere();
    const cands = rows.filter((r) => !r.partial).concat(rows.filter((r) => r.partial)).slice(0, 42);
    if (!self._b4.spot && cands.length) self._b4.spot = cands[0].code;
    paintSpotCard(self, self._b4.spot);
    self._sphere = createSphere(host, cands, {
      onHover: (code) => { self._b4.spot = code; paintSpotCard(self, code); },
      onPick: (code) => { self._b4.spot = code; paintSpotCard(self, code); showScoreModal(self, code); },
    });
    self._sphere.setAutoSpin(self._b4.autoSpin);
    self._sphere.setActive(self._tab === '4' && self._b4.view === 'sphere');
  }
  renderTab4List(self);
}

const sliceMacroSeries = (ind, spObj) => {
  const e = Object.entries(ind.series || {});
  return e.length ? e.slice(Math.max(0, e.length - (String(e[0][0]).includes('Q') ? spObj.quarters : spObj.months))) : [];
};

function paintMacroBody(self) {
  const host = self._pane('5')?.querySelector('[data-macro-body="1"]');
  if (!host) return;
  const inds = self._data.macro?.indicators || [], spObj = MACRO_SPANS.find((s) => s.key === self._macro.span) || MACRO_SPANS[2];
  const cats = self._macro.cat === 'all' ? MACRO_CAT_META : MACRO_CAT_META.filter((c) => c.key === self._macro.cat);
  host.innerHTML = cats.map((cat) => {
    const items = inds.filter((x) => x.cat === cat.key);
    return items.length ? `<section class="dx-macro-cat"><div class="dx-macro-cat-hd"><h3><span>${cat.icon}</span><span>${esc(cat.title)}</span></h3><span class="dx-muted">${items.length} 项指标</span></div><div class="dx-macro-grid">${items.map((ind) => macroCardHtml(ind, cat.cls, spObj, sliceMacroSeries)).join('')}</div></section>` : '';
  }).join('');
  bindMacroChartTooltips(host, inds, spObj, sliceMacroSeries);
}

export function renderTab5(self) {
  const pane = self._pane('5'), macro = self._data.macro || {}, inds = macro.indicators || [];
  if (!pane) return;
  if (!inds.length) { pane.innerHTML = '<div class="dx-card"><div class="dx-empty"><b>宏观经济指标暂未拉取</b><br>请运行 <code>python tools/daxiao/jzz_build.py --index-only</code> 更新宏观序列</div></div>'; return; }
  const catCounts = { all: inds.length, ...Object.fromEntries(MACRO_CAT_META.map((c) => [c.key, inds.filter((x) => x.cat === c.key).length])) };
  pane.innerHTML = `<div class="dx-card"><div class="dx-card-hd"><div class="dx-card-title"><h2>🌐 宏观经济 · 国家统计局 20 项核心指标</h2><span class="dx-pill accent">${esc(macro.source || '国家统计局')}</span></div><div class="dx-card-meta">更新至 <b>${esc(macro.as_of || '—')}</b> · ${inds.length} 项指标${macro.stale_cache ? ' <span class="dx-warn">（缓存回退）</span>' : ''}</div></div>
    ${detailsBox('数据说明与口径（发布节奏 · 基准线 · 红绿底色含义）', [
      '<b>发布节奏：</b>PMI 指标每月最后一日公布；CPI / PPI 每月 9–10 日前后公布；工业增加值、固投、社零及行业细分每月 15 日前后公布；每年 1–2 月统计数据合并在 3 月中旬披露；GDP 每季度结束后 15 日左右发布。',
      '<b>视觉与基准：</b>PMI 类以 <b>50 荣枯线</b>作虚线参考，高于 50 代表景气扩张（红涨语义），低于 50 代表收缩（绿跌语义）；同比类以 <b>0% 线</b>作基准线；全国城镇调查失业率无扩张属性，仅展示自身区间波动，环比下降为良性改善。',
    ], 'dx-details', 'margin-top:0;border-top:0;padding-top:0')}
    <div class="dx-macro-bar"><div class="dx-sc-chips" data-macro-cats="1"><button type="button" class="dx-chip${self._macro.cat === 'all' ? ' on' : ''}" data-mcat="all">全部 ${catCounts.all}</button>${MACRO_CAT_META.map((c) => `<button type="button" class="dx-chip${self._macro.cat === c.key ? ' on' : ''}" data-mcat="${escAttr(c.key)}">${c.icon} ${esc(c.key)} ${catCounts[c.key]}</button>`).join('')}</div><div class="dx-span-seg" data-macro-spans="1">${MACRO_SPANS.map((sp) => `<button type="button" data-mspan="${sp.key}"${self._macro.span === sp.key ? ' class="on"' : ''}>${esc(sp.label)}</button>`).join('')}</div></div></div>
    <div data-macro-body="1" style="display:flex;flex-direction:column;gap:14px"></div>`;
  pane.onclick = (ev) => {
    const mc = ev.target.closest('[data-mcat]'), ms = ev.target.closest('[data-mspan]');
    if (mc) { self._macro.cat = mc.getAttribute('data-mcat'); pane.querySelectorAll('[data-mcat]').forEach((x) => x.classList.toggle('on', x === mc)); paintMacroBody(self); }
    else if (ms) { self._macro.span = ms.getAttribute('data-mspan'); pane.querySelectorAll('[data-mspan]').forEach((x) => x.classList.toggle('on', x === ms)); paintMacroBody(self); }
  };
  paintMacroBody(self);
}
