// Page 3 (预期修正) + Page 4 (事件资讯) + 共用明细弹窗构造器
import { esc, fmtNum, fmtPct, fmtYi, normalizeEvents, panelHtml as panel, pegTone, toneCls } from './helpers.js';

const divBarHtml = (v, mx, up = v >= 0) => {
  const half = Math.abs(v) / mx * 48;
  return `<div class="val-div-track"><div class="val-div-mid"></div><div class="val-div-bar ${up ? 'is-up' : 'is-down'}" style="left:${(up ? 50 : 50 - half).toFixed(1)}%;width:${half.toFixed(1)}%"></div></div>`;
};

const fmtSigned = (z) => (Number(z) > 0 ? '+' : '') + Number(z).toFixed(2) + '%';

export function renderRevisionPage(container, ctx) {
  const R = ctx.data?.revision || {};
  if (!R.ok) {
    container.innerHTML = panel(
      '预期修正雷达', '机构「今年 EPS」一致预期的时序变化 · 描述性统计，非交易信号',
      `<div class="val-empty"><b>本期预期修正暂不可用</b><br>${esc(R.reason || '快照序列不足（至少需要同报告期 2 天观测）')}<br>本模块依赖 cache/snapshots.csv 同报告期历史快照，刷新积累 ≥2 期后自动启用。</div>`,
    );
    return;
  }

  const d = R.dist || {}, nb = R.neutral || {};
  const inds = Array.isArray(R.industries) ? R.industries : [];
  const mxInd = Math.max(...inds.map((x) => Math.abs(Number(x.median_pct) || 0)), 1);

  const indHtml = inds.length ? inds.map((x) => {
    const v = Number(x.median_pct) || 0;
    const cls = v > 0 ? 'val-tone-up' : (v < 0 ? 'val-tone-down' : 'val-tone-dim');
    return `<div class="val-div-row"><button type="button" class="val-link-btn" data-open-industry="${esc(x.industry)}" title="点击跳板块卡 · Shift点击过滤">${esc(x.industry)}</button>` +
      `${divBarHtml(v, mxInd)}<span class="${cls}" style="text-align:right;font-family:var(--font-mono)">${fmtSigned(v)} · n=${x.n}</span></div>`;
  }).join('') : '<div class="val-empty">行业样本均 &lt;3 只，不给行业中位数</div>';

  const stockRowsHtml = (list, isUp) => {
    if (!Array.isArray(list) || !list.length) return '<div class="val-empty">本期无记录</div>';
    const mx = Math.max(...list.map((x) => Math.abs(Number(x.chg_pct) || 0)), 1);
    return list.map((x) => {
      const v = Number(x.chg_pct) || 0;
      return `<div class="val-div-row" style="grid-template-columns:minmax(0,1fr) 92px 72px" data-ctx="stock" data-code="${esc(x.code)}" data-name="${esc(x.name)}">` +
        `<div><button type="button" class="val-link-btn" data-open-kline="${esc(x.code)}" data-open-name="${esc(x.name)}">${esc(x.name)}</button> <span class="val-code-mono">${esc(x.code)}</span>` +
        `<div class="val-tone-dim" style="font-size:0.66rem">EPS ${esc(x.eps_base)} → ${esc(x.eps_now)} · ${esc(x.industry)} · PEG ${fmtNum(x.peg, 2)}</div></div>` +
        `${divBarHtml(v, mx, isUp)}<span class="${isUp ? 'val-tone-up' : 'val-tone-down'}" style="text-align:right;font-family:var(--font-mono);font-weight:700">${fmtSigned(v)}</span></div>`;
    }).join('');
  };

  const stockTagLines = (arr) => (arr || []).map((x) =>
    `· <button type="button" class="val-link-btn" style="display:inline" data-open-kline="${esc(x.code)}" data-open-name="${esc(x.name)}" data-ctx="stock" data-code="${esc(x.code)}" data-name="${esc(x.name)}">${esc(x.name)}</button>` +
    ` <span class="val-tone-dim">(${esc(x.industry)})</span>：原始 ${fmtSigned(x.raw_pct)} → 中性化 ${fmtSigned(x.neutral_pct)}`
  ).join('<br>');

  const matched = nb.dist_matched;
  const neuHtml = (!matched || !nb.n)
    ? `<div class="val-empty">行业样本不足（需 ≥${nb.min_industry_n || 3} 只），无法做行业中性化对照</div>`
    : '<div class="val-tone-dim" style="font-size:0.71rem">减去所属行业修正中位数后，分辨「全行业共同修正」与「个股独立修正」。</div>' +
      `<div class="val-rv-cmp"><div class="val-rv-box"><div class="val-kpi-lab">原始上修比例</div><div class="v val-tone-up">${matched.up_pct}%</div></div>` +
      '<div class="val-tone-dim" style="font-size:1.1rem">→</div>' +
      `<div class="val-rv-box"><div class="val-kpi-lab">行业中性化后</div><div class="v val-tone-up">${nb.up_pct}%</div></div></div>` +
      `<div class="val-tone-dim" style="font-size:0.7rem">可比子样本 <b>${nb.n}</b> 只 · 原始：上修 ${matched.up} / 未动 ${matched.flat} / 下修 ${matched.down} · 中性化后：上修 ${nb.up} / 未动 ${nb.flat} / 下修 ${nb.down}</div>` +
      (nb.camouflage_list?.length
        ? `<div class="val-rv-note"><b>⚠️ ${nb.camouflage_n} 只「行业共同修正」伪装：</b>扣掉行业共同变动后不再显著。<br>${stockTagLines(nb.camouflage_list)}</div>`
        : '<div class="val-rv-note is-info">本窗口无「原始显著、中性化后消失」的行业伪装。</div>') +
      (nb.revealed_list?.length
        ? `<div class="val-rv-note is-info"><b>🔍 ${nb.revealed_n} 只「个股修正被行业掩盖」：</b>原始未动、扣掉行业反向变动后显现独立修正。<br>${stockTagLines(nb.revealed_list)}</div>` : '');

  const thr = d.move_thr_pct ?? 0.5;
  const rvKpis = [
    ['上修', `${d.up ?? 0} 只`, `${d.up_pct ?? 0}% · 预期上调`, 'up'],
    ['未动', `${d.flat ?? 0} 只`, `${d.flat_pct ?? 0}% · ±${thr}% 内`, 'dim'],
    ['下修', `${d.down ?? 0} 只`, `${d.down_pct ?? 0}% · 预期下调`, 'down'],
    ['幅度中位数', fmtPct(d.median_pct, 2), '全可比样本', 'cyan'],
    ['可比标的', `${d.n ?? 0} 只`, '同报告期双观测', 'accent'],
  ];
  const settleNote = R.settle_gap && R.n_settle_moved
    ? ` · 已剔除报告期切换首日(${esc(R.settle_gap)}) ${R.n_settle_moved} 只一次性重估伪影` : '';

  container.innerHTML =
    panel('预期修正雷达', `窗口 ${esc(R.base_date)} → ${esc(R.latest)} · 口径 ${esc(R.report_period)}${settleNote}`,
      `<div class="val-tone-dim" style="font-size:0.72rem">只在同一报告期内比较「今年一致预期 EPS」，修正幅度 &gt; ${thr}% 记为上修、&lt; −${thr}% 记为下修。</div>` +
      '<div class="val-rv-kpis">' + rvKpis.map(([lab, val, sub, tone]) =>
        `<div class="val-kpi"><div class="val-kpi-lab">${lab}</div><div class="val-kpi-val ${toneCls(tone)}">${val}</div><div class="val-kpi-sub">${sub}</div></div>`
      ).join('') + '</div>') +
    `<div class="val-grid-2">${panel('行业修正中位数', '样本 ≥3 只 · 红=上修 / 绿=下修', indHtml)}${panel('行业中性化对照', '分辨真上修 vs 行业共同变动', neuHtml)}</div>` +
    `<div class="val-grid-2">${panel('上修榜', '预期上调幅度最大 · 点击开 K 线', stockRowsHtml(R.up_top, true))}${panel('下修榜', '预期下调幅度最大 · 点击开 K 线', stockRowsHtml(R.down_top, false))}</div>`;
}

export function renderNewsPage(container, ctx) {
  const { data, state, onStateChange } = ctx;
  const evData = normalizeEvents(data);
  if (!evData.items.length) {
    container.innerHTML = panel('事件资讯', '低估池核心标的公告 / 机构研报 / 新闻',
      '<div class="val-empty">当前快照暂无事件资讯记录，请点击右上角「刷新数据」通过 ELTDX F10 拉取最新公告、研报与个股新闻。</div>');
    return;
  }

  const poolByCode = Object.fromEntries((data?.pool || []).filter((r) => r?.code).map((r) => [r.code, r]));
  const q = String(state.evSearch || '').trim().toLowerCase();
  const list = evData.items.filter((it) =>
    (state.evCat === 'all' || it.kind === state.evCat) && (!state.evCode || it.code === state.evCode) &&
    (!q || `${it.name} ${it.code} ${it.title} ${it.source} ${it.rating}`.toLowerCase().includes(q))
  );

  const groupOrder = [], groupMap = Object.create(null);
  for (const it of list) {
    const key = it.code || it.name || 'other';
    if (!groupMap[key]) {
      groupMap[key] = { code: it.code, name: it.name, items: [], counts: { notice: 0, report: 0, news: 0 } };
      groupOrder.push(groupMap[key]);
    }
    groupMap[key].items.push(it);
    if (groupMap[key].counts[it.kind] != null) groupMap[key].counts[it.kind] += 1;
  }

  const kindMeta = { notice: ['is-accent', '公告'], report: ['is-up', '研报'], news: ['is-ok', '新闻'] };
  const cats = [['all', '全部'], ['notice', '公告'], ['report', '研报'], ['news', '新闻']];

  const groupsHtml = groupOrder.length ? '<div class="val-ev-groups">' + groupOrder.map((g, gIdx) => {
    const st = poolByCode[g.code];
    const subParts = [
      g.code && `<span class="val-code-mono">${esc(g.code)}</span>`,
      st?.industry && `<span>${esc(st.industry)}</span>`,
      st?.peg != null && `<span class="${toneCls(pegTone(st.peg))}">PEG ${fmtNum(st.peg, 2)}</span>`,
    ].filter(Boolean);
    const cntTags = Object.entries(kindMeta).filter(([k]) => g.counts[k])
      .map(([k, [cls, lab]]) => `<span class="val-tag ${cls}">${lab} ${g.counts[k]}</span>`);
    const rowsHtml = g.items.map((it) => {
      const [cls, lab] = kindMeta[it.kind] || kindMeta.news;
      const tagTxt = it.kind === 'report' && it.rating ? `研报·${it.rating}` : lab;
      const titleNode = it.url ? `<a class="val-ev-title" href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.title)}</a>` : `<span class="val-ev-title">${esc(it.title)}</span>`;
      const metaText = [it.source, it.date].filter(Boolean).join(' · ');
      return `<div class="val-ev-row" data-ctx="stock" data-code="${esc(it.code)}" data-name="${esc(it.name)}">` +
        `<div><span class="val-tag ${cls}">${esc(tagTxt)}</span></div><div>${titleNode}</div><div class="val-ev-meta" title="${esc(metaText)}">${esc(metaText)}</div></div>`;
    }).join('');
    return `<section class="val-ev-group ${gIdx % 2 === 0 ? 'is-a' : 'is-b'}" data-ev-group="${esc(g.code)}">` +
      `<div class="val-ev-group-hd" data-ctx="stock" data-code="${esc(g.code)}" data-name="${esc(g.name)}">` +
        `<div class="val-ev-group-name"><button type="button" class="val-link-btn" data-open-kline="${esc(g.code)}" data-open-name="${esc(g.name)}">${esc(g.name)}</button><span class="val-tone-dim" style="font-size:0.68rem">${g.items.length}条</span></div>` +
        `<div class="val-ev-group-sub">${subParts.join('<span>·</span>')}</div><div class="val-ev-group-counts">${cntTags.join('')}</div></div>` +
      `<div class="val-ev-group-items">${rowsHtml}</div></section>`;
  }).join('') + '</div>' : '<div class="val-empty">当前筛选条件下无匹配资讯</div>';

  container.innerHTML = panel('事件资讯', '按个股合并分组 · 明暗交替区分 · 点击标的开 K 线',
    '<div class="val-ev-top"><div class="val-ev-search-wrap"><span class="val-ev-search-ic" aria-hidden="true">🔍</span>' +
      `<input id="valEvSearch" class="val-ev-search" type="text" value="${esc(state.evSearch)}" placeholder="搜索股票名称 / 代码 / 公告研报标题 / 评级…">` +
      (state.evSearch ? '<button type="button" class="val-ev-search-clear" data-ev-clear-search="1" title="清空搜索" aria-label="清空搜索">✕</button>' : '') +
    '</div><div class="val-tabs" role="tablist">' +
      cats.map(([id, lab]) => `<button type="button" role="tab" aria-selected="${state.evCat === id}" class="val-tab${state.evCat === id ? ' on' : ''}" data-ev-cat="${id}">${lab} ${evData.counts[id]}</button>`).join('') +
    '</div></div><div class="val-ev-stockbar"><span class="val-ev-stockbar-lab">标的筛选：</span>' +
      `<button type="button" class="val-chip${!state.evCode ? ' on' : ''}" data-ev-code="">全部标的</button>` +
      evData.stocks.slice(0, 15).map((s) => `<button type="button" class="val-chip${state.evCode === s.code ? ' on' : ''}" data-ev-code="${esc(s.code)}">${esc(s.name)} (${s.n})</button>`).join('') +
    '</div>' + groupsHtml,
    `<span class="val-tone-dim">共 ${groupOrder.length} 只标的 · ${list.length} 条</span>`);

  let timer = null;
  container.querySelector('#valEvSearch')?.addEventListener('input', (ev) => {
    clearTimeout(timer);
    timer = setTimeout(() => { state.evSearch = ev.target.value; onStateChange(); }, 100);
  });
  container.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t?.closest) return;
    if (t.closest('[data-ev-clear-search]')) state.evSearch = '';
    else if (t.closest('[data-ev-cat]')) state.evCat = t.closest('[data-ev-cat]').getAttribute('data-ev-cat');
    else if (t.closest('[data-ev-code]')) state.evCode = t.closest('[data-ev-code]').getAttribute('data-ev-code');
    else return;
    onStateChange();
  });
}

export function buildStockListTableHtml(list) {
  if (!list?.length) return '<div class="val-empty">无匹配标的</div>';
  const trs = list.slice(0, 150).map((r, i) =>
    `<tr data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name)}"><td class="l">${i + 1}</td>` +
    `<td class="l"><button type="button" class="val-link-btn" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name)}">${esc(r.name)}</button> <span class="val-code-mono">${esc(r.code)}</span></td>` +
    `<td class="l val-tone-dim">${esc(r.industry || '—')}</td><td>${fmtNum(r.price, 2)}</td><td>${fmtNum(r.pe_fwd, 1)}x</td>` +
    `<td>${fmtPct(r.g_pct, 1, false)}</td><td class="${toneCls(pegTone(r.peg))}">${fmtNum(r.peg, 2)}</td>` +
    `<td>${fmtNum(r.peg_cagr, 2)}</td><td>${fmtNum(r.peg_cons, 2)}</td><td>${fmtYi(r.mcap_yi)}</td></tr>`
  ).join('');
  return '<table class="val-cmp-tbl"><thead><tr><th class="l">#</th><th class="l">标的</th><th class="l">行业</th><th>现价</th><th>前向PE</th><th>增速G</th><th>PEG(1Y)</th><th>PEG(CAGR)</th><th>PEG(保守)</th><th>市值</th></tr></thead>' +
    `<tbody>${trs}</tbody></table>`;
}

export function openCalcModal(modalApi, r, data) {
  if (!r) return;
  const meta = data?.meta || {}, pm = meta.peg_metrics || {};
  const cell = ([k, v, cls, note]) =>
    `<div class="val-calc-cell"><div class="k">${k}</div><div class="v ${cls || ''}">${v}</div>${note ? `<div class="val-tone-dim" style="font-size:0.65rem;margin-top:2px">${note}</div>` : ''}</div>`;
  const row1 = [
    ['现价（ELTDX）', fmtNum(r.price, 2)], ['今年一致预期 EPS', fmtNum(r.eps_cur, 3)],
    ['预测区间 min~max', `${fmtNum(r.eps_min, 2)} ~ ${fmtNum(r.eps_max, 2)}`],
    ['预测机构数', r.analyst_count == null ? '—' : `${r.analyst_count} 家`],
    ['前向 PE', r.pe_fwd == null ? '—' : fmtNum(r.pe_fwd, 1) + 'x'], ['明年增速 G', fmtPct(r.g_pct, 1, false), 'val-tone-cyan'],
    ['未来2年 CAGR', fmtPct(r.cagr_fwd2y_pct, 1, false)], ['PE 历史分位', r.pe3y_pct == null ? '—' : Math.round(r.pe3y_pct) + '%'],
  ];
  const row2 = [
    ['PEG · 1年G', fmtNum(r.peg, 2), toneCls(pegTone(r.peg))], ['PEG · 2年CAGR', fmtNum(r.peg_cagr, 2), toneCls(pegTone(r.peg_cagr))],
    ['PEG · 保守', fmtNum(r.peg_cons, 2), toneCls(pegTone(r.peg_cons)), '分母取更慢增速'],
    ['六维打分', r.score_total == null ? '—' : `${fmtNum(r.score_total, 1)} (${esc(r.score_grade || '—')})`, 'val-tone-accent', '全A口径，不参与PEG排序'],
  ];
  modalApi.open(`PEG 计算明细 · ${r.name}`, `${r.code} · ${r.industry || '未知行业'}`,
    '<div class="val-formula">PEG = 前向PE ÷ (增速 × 100) · 三口径共用分子，分母分别为 明年增速G / 2年CAGR / 保守取更慢者</div>' +
    `<div class="val-calc-grid">${row1.map(cell).join('')}</div><div class="val-calc-grid">${row2.map(cell).join('')}</div>` +
    `<div class="val-tone-dim" style="font-size:0.71rem">口径一致性：${r.peg_consistent == null ? '—' : (r.peg_consistent ? '一致' : '分歧')}` +
    `${r.rank_spread != null ? `（名次离散度 ${r.rank_spread} / 容差 ${pm.rank_tol || '—'}）` : ''} · 报告期：${esc(meta.report_period_short || '—')}</div>`);
}

export function openKpiModal(modalApi, kpiId, derived) {
  const byPeg = (arr) => arr.slice().sort((a, b) => (a.peg ?? 999) - (b.peg ?? 999));
  const thr = derived.quant.threshold != null ? derived.quant.threshold.toFixed(2) : '—';
  const lowSpec = ['本期低估名单（分位口径）', `PEG ≤ ${thr} · 共 ${derived.ok.length} 只`, byPeg(derived.ok)];
  const specs = {
    pool: ['候选股池明细', `共 ${derived.pool.length} 只`, derived.pool],
    valid: ['有效 PEG 标的', `共 ${derived.valid.length} 只`, byPeg(derived.valid)],
    quantile: lowSpec, median: lowSpec,
    steep: ['增速陡峭预警', `G − 2Y CAGR > 10pct · 共 ${derived.steepList.length} 只`, derived.steepList],
    def: ['防御溢价标的', `G < 8% 且 PEG ≥ 3 · 共 ${derived.defList.length} 只`, derived.defList],
    pelow: ['PE 历史低位（<25%）', `共 ${derived.peLowList.length} 只`, derived.peLowList],
    pefwd: ['前向 PE 升序明细', `有效样本 ${derived.valid.length} 只`, derived.valid.slice().sort((a, b) => (a.pe_fwd ?? 999) - (b.pe_fwd ?? 999))],
    gavg: ['预期增速 G 降序明细', `有效样本 ${derived.valid.length} 只`, derived.valid.slice().sort((a, b) => (b.g_pct ?? -999) - (a.g_pct ?? -999))],
    cagr: ['未来 2 年 CAGR 降序', '有效样本', derived.valid.filter((r) => r.cagr_fwd2y_pct != null).sort((a, b) => b.cagr_fwd2y_pct - a.cagr_fwd2y_pct)],
    small: ['小盘标的（<100亿）', '机构覆盖盲区参考', derived.pool.filter((r) => r.mcap_yi != null && r.mcap_yi < 100)],
  };
  if (specs[kpiId]) {
    const [t, sub, list] = specs[kpiId];
    return modalApi.open(t, sub, buildStockListTableHtml(list));
  }
  const { pm, neu } = derived;
  const html = `<div class="val-formula">三口径齐全 ${pm.n_triple || 0} 只 · Spearman(1Y vs CAGR) = ${pm.spearman_1y_cagr ?? '—'} · 口径一致 ${pm.consistent_n || 0} 只（${pm.consistent_pct ?? '—'}%）</div>` +
    (neu.overlap ? `<p style="margin-top:8px">原始榜与行业中性榜重合 <b>${neu.overlap.hit_n}/${neu.overlap.k}（${neu.overlap.hit_pct}%）</b>。重合度低说明原始榜在押低估值行业。</p>` : '');
  modalApi.open('多口径一致性与分层摘要', `PEG<1 共 ${derived.okHard.length} 只（${derived.okRatio.toFixed(1)}%）`, html);
}
