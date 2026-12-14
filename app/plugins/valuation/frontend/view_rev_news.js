// ============================================================================
// Page 3 (预期修正) + Page 4 (事件资讯) + 共用明细弹窗构造器
// ============================================================================
import {
  esc,
  fmtNum,
  fmtPct,
  fmtYi,
  normalizeEvents,
  pegTone,
} from './helpers.js';

function toneCls(tone) {
  return 'val-tone-' + (tone || 'dim');
}

export function renderRevisionPage(container, ctx) {
  const { data } = ctx;
  const R = (data && data.revision) || {};
  if (!R.ok) {
    const why = R.reason || '快照序列不足（至少需要同报告期 2 天观测）';
    container.innerHTML = (
      '<div class="val-panel">' +
        '<div class="val-panel-hd"><h2>预期修正雷达<small>机构「今年 EPS」一致预期的时序变化 · 描述性统计，非交易信号</small></h2></div>' +
        `<div class="val-empty"><b>本期预期修正暂不可用</b><br>${esc(why)}<br>本模块依赖 cache/snapshots.csv 同报告期历史快照，刷新积累 ≥2 期后自动启用。</div>` +
      '</div>'
    );
    return;
  }

  const d = R.dist || {};
  const nb = R.neutral || {};
  const inds = Array.isArray(R.industries) ? R.industries : [];
  const mxInd = Math.max(...inds.map((x) => Math.abs(Number(x.median_pct) || 0)), 1);

  const indHtml = inds.length
    ? inds.map((x) => {
      const v = Number(x.median_pct) || 0;
      const half = Math.abs(v) / mxInd * 48;
      const bar = v >= 0
        ? `<div class="val-div-bar is-up" style="left:50%;width:${half.toFixed(1)}%"></div>`
        : `<div class="val-div-bar is-down" style="left:${(50 - half).toFixed(1)}%;width:${half.toFixed(1)}%"></div>`;
      const cls = v > 0 ? 'val-tone-up' : (v < 0 ? 'val-tone-down' : 'val-tone-dim');
      return (
        '<div class="val-div-row">' +
          `<button type="button" class="val-link-btn" data-open-industry="${esc(x.industry)}" title="点击跳板块卡 · Shift点击过滤">${esc(x.industry)}</button>` +
          `<div class="val-div-track"><div class="val-div-mid"></div>${bar}</div>` +
          `<span class="${cls}" style="text-align:right;font-family:var(--font-mono)">${v > 0 ? '+' : ''}${v.toFixed(2)}% · n=${x.n}</span>` +
        '</div>'
      );
    }).join('')
    : '<div class="val-empty">行业样本均 &lt;3 只，不给行业中位数</div>';

  const stockRowsHtml = (list, isUp) => {
    if (!Array.isArray(list) || !list.length) return '<div class="val-empty">本期无记录</div>';
    const mx = Math.max(...list.map((x) => Math.abs(Number(x.chg_pct) || 0)), 1);
    return list.map((x) => {
      const v = Number(x.chg_pct) || 0;
      const half = Math.abs(v) / mx * 48;
      const bar = isUp
        ? `<div class="val-div-bar is-up" style="left:50%;width:${half.toFixed(1)}%"></div>`
        : `<div class="val-div-bar is-down" style="left:${(50 - half).toFixed(1)}%;width:${half.toFixed(1)}%"></div>`;
      return (
        `<div class="val-div-row" style="grid-template-columns:minmax(0,1fr) 92px 72px" data-ctx="stock" data-code="${esc(x.code)}" data-name="${esc(x.name)}">` +
          '<div>' +
            `<button type="button" class="val-link-btn" data-open-kline="${esc(x.code)}" data-open-name="${esc(x.name)}">${esc(x.name)}</button> ` +
            `<span class="val-code-mono">${esc(x.code)}</span>` +
            `<div class="val-tone-dim" style="font-size:0.66rem">EPS ${esc(x.eps_base)} → ${esc(x.eps_now)} · ${esc(x.industry)} · PEG ${fmtNum(x.peg, 2)}</div>` +
          '</div>' +
          `<div class="val-div-track"><div class="val-div-mid"></div>${bar}</div>` +
          `<span class="${isUp ? 'val-tone-up' : 'val-tone-down'}" style="text-align:right;font-family:var(--font-mono);font-weight:700">${v > 0 ? '+' : ''}${v.toFixed(2)}%</span>` +
        '</div>'
      );
    }).join('');
  };

  const matched = nb.dist_matched;
  const fmtSigned = (z) => (Number(z) > 0 ? '+' : '') + Number(z).toFixed(2) + '%';
  const stockTagLines = (arr) => (arr || []).map((x) => (
    `· <button type="button" class="val-link-btn" style="display:inline" data-open-kline="${esc(x.code)}" data-open-name="${esc(x.name)}" data-ctx="stock" data-code="${esc(x.code)}" data-name="${esc(x.name)}">${esc(x.name)}</button>` +
    ` <span class="val-tone-dim">(${esc(x.industry)})</span>：原始 ${fmtSigned(x.raw_pct)} → 中性化 ${fmtSigned(x.neutral_pct)}`
  )).join('<br>');

  const neuHtml = (!matched || !nb.n)
    ? `<div class="val-empty">行业样本不足（需 ≥${nb.min_industry_n || 3} 只），无法做行业中性化对照</div>`
    : (
      '<div class="val-tone-dim" style="font-size:0.71rem">减去所属行业修正中位数后，分辨「全行业共同修正」与「个股独立修正」。</div>' +
      '<div class="val-rv-cmp">' +
        `<div class="val-rv-box"><div class="val-kpi-lab">原始上修比例</div><div class="v val-tone-up">${matched.up_pct}%</div></div>` +
        '<div class="val-tone-dim" style="font-size:1.1rem">→</div>' +
        `<div class="val-rv-box"><div class="val-kpi-lab">行业中性化后</div><div class="v val-tone-up">${nb.up_pct}%</div></div>` +
      '</div>' +
      `<div class="val-tone-dim" style="font-size:0.7rem">可比子样本 <b>${nb.n}</b> 只 · 原始：上修 ${matched.up} / 未动 ${matched.flat} / 下修 ${matched.down} · 中性化后：上修 ${nb.up} / 未动 ${nb.flat} / 下修 ${nb.down}</div>` +
      ((nb.camouflage_list && nb.camouflage_list.length)
        ? `<div class="val-rv-note"><b>⚠️ ${nb.camouflage_n} 只「行业共同修正」伪装：</b>扣掉行业共同变动后不再显著。<br>${stockTagLines(nb.camouflage_list)}</div>`
        : '<div class="val-rv-note is-info">本窗口无「原始显著、中性化后消失」的行业伪装。</div>') +
      ((nb.revealed_list && nb.revealed_list.length)
        ? `<div class="val-rv-note is-info"><b>🔍 ${nb.revealed_n} 只「个股修正被行业掩盖」：</b>原始未动、扣掉行业反向变动后显现独立修正。<br>${stockTagLines(nb.revealed_list)}</div>`
        : '')
    );

  const settleNote = (R.settle_gap && R.n_settle_moved)
    ? ` · 已剔除报告期切换首日(${esc(R.settle_gap)}) ${R.n_settle_moved} 只一次性重估伪影`
    : '';

  container.innerHTML = (
    '<div class="val-panel">' +
      `<div class="val-panel-hd"><h2>预期修正雷达<small>窗口 ${esc(R.base_date)} → ${esc(R.latest)} · 口径 ${esc(R.report_period)}${settleNote}</small></h2></div>` +
      `<div class="val-tone-dim" style="font-size:0.72rem">只在同一报告期内比较「今年一致预期 EPS」，修正幅度 &gt; ${d.move_thr_pct ?? 0.5}% 记为上修、&lt; −${d.move_thr_pct ?? 0.5}% 记为下修。</div>` +
      '<div class="val-rv-kpis">' +
        `<div class="val-kpi"><div class="val-kpi-lab">上修</div><div class="val-kpi-val val-tone-up">${d.up ?? 0} 只</div><div class="val-kpi-sub">${d.up_pct ?? 0}% · 预期上调</div></div>` +
        `<div class="val-kpi"><div class="val-kpi-lab">未动</div><div class="val-kpi-val val-tone-dim">${d.flat ?? 0} 只</div><div class="val-kpi-sub">${d.flat_pct ?? 0}% · ±${d.move_thr_pct ?? 0.5}% 内</div></div>` +
        `<div class="val-kpi"><div class="val-kpi-lab">下修</div><div class="val-kpi-val val-tone-down">${d.down ?? 0} 只</div><div class="val-kpi-sub">${d.down_pct ?? 0}% · 预期下调</div></div>` +
        `<div class="val-kpi"><div class="val-kpi-lab">幅度中位数</div><div class="val-kpi-val val-tone-cyan">${fmtPct(d.median_pct, 2)}</div><div class="val-kpi-sub">全可比样本</div></div>` +
        `<div class="val-kpi"><div class="val-kpi-lab">可比标的</div><div class="val-kpi-val val-tone-accent">${d.n ?? 0} 只</div><div class="val-kpi-sub">同报告期双观测</div></div>` +
      '</div>' +
    '</div>' +
    '<div class="val-grid-2">' +
      `<div class="val-panel"><div class="val-panel-hd"><h2>行业修正中位数<small>样本 ≥3 只 · 红=上修 / 绿=下修</small></h2></div>${indHtml}</div>` +
      `<div class="val-panel"><div class="val-panel-hd"><h2>行业中性化对照<small>分辨真上修 vs 行业共同变动</small></h2></div>${neuHtml}</div>` +
    '</div>' +
    '<div class="val-grid-2">' +
      `<div class="val-panel"><div class="val-panel-hd"><h2>上修榜<small>预期上调幅度最大 · 点击开 K 线</small></h2></div>${stockRowsHtml(R.up_top, true)}</div>` +
      `<div class="val-panel"><div class="val-panel-hd"><h2>下修榜<small>预期下调幅度最大 · 点击开 K 线</small></h2></div>${stockRowsHtml(R.down_top, false)}</div>` +
    '</div>'
  );
}

export function renderNewsPage(container, ctx) {
  const { data, state, onStateChange } = ctx;
  const evData = normalizeEvents(data);
  if (!evData.items.length) {
    container.innerHTML = (
      '<div class="val-panel">' +
        '<div class="val-panel-hd"><h2>事件资讯<small>低估池核心标的公告 / 机构研报 / 新闻</small></h2></div>' +
        '<div class="val-empty">当前快照暂无事件资讯记录，请点击右上角「刷新数据」通过 ELTDX F10 拉取最新公告、研报与个股新闻。</div>' +
      '</div>'
    );
    return;
  }

  const poolByCode = Object.create(null);
  for (const r of (data && data.pool) || []) {
    if (r && r.code) poolByCode[r.code] = r;
  }

  const q = String(state.evSearch || '').trim().toLowerCase();
  const list = evData.items.filter((it) => {
    if (state.evCat !== 'all' && it.kind !== state.evCat) return false;
    if (state.evCode && it.code !== state.evCode) return false;
    if (q) {
      const hay = `${it.name} ${it.code} ${it.title} ${it.source} ${it.rating}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  // 按个股合并分组（保持最新消息所在标的靠前，组内按时间降序），用明暗交替区分
  const groupOrder = [];
  const groupMap = Object.create(null);
  for (const it of list) {
    const key = it.code || it.name || 'other';
    if (!groupMap[key]) {
      groupMap[key] = {
        code: it.code,
        name: it.name,
        items: [],
        counts: { notice: 0, report: 0, news: 0 },
      };
      groupOrder.push(groupMap[key]);
    }
    groupMap[key].items.push(it);
    if (groupMap[key].counts[it.kind] != null) groupMap[key].counts[it.kind] += 1;
  }

  const cats = [
    { id: 'all', label: `全部 ${evData.counts.all}` },
    { id: 'notice', label: `公告 ${evData.counts.notice}` },
    { id: 'report', label: `研报 ${evData.counts.report}` },
    { id: 'news', label: `新闻 ${evData.counts.news}` },
  ];

  const groupsHtml = groupOrder.length
    ? '<div class="val-ev-groups">' + groupOrder.map((g, gIdx) => {
      const st = poolByCode[g.code] || null;
      const subParts = [];
      if (g.code) subParts.push(`<span class="val-code-mono">${esc(g.code)}</span>`);
      if (st && st.industry) subParts.push(`<span>${esc(st.industry)}</span>`);
      if (st && st.peg != null) subParts.push(`<span class="${toneCls(pegTone(st.peg))}">PEG ${fmtNum(st.peg, 2)}</span>`);

      const cntTags = [];
      if (g.counts.notice) cntTags.push(`<span class="val-tag is-accent">公告 ${g.counts.notice}</span>`);
      if (g.counts.report) cntTags.push(`<span class="val-tag is-up">研报 ${g.counts.report}</span>`);
      if (g.counts.news) cntTags.push(`<span class="val-tag is-ok">新闻 ${g.counts.news}</span>`);

      const rowsHtml = g.items.map((it) => {
        const kindTag = it.kind === 'notice'
          ? '<span class="val-tag is-accent">公告</span>'
          : (it.kind === 'report'
            ? `<span class="val-tag is-up">${esc(it.rating ? '研报·' + it.rating : '研报')}</span>`
            : '<span class="val-tag is-ok">新闻</span>');
        const titleNode = it.url
          ? `<a class="val-ev-title" href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.title)}</a>`
          : `<span class="val-ev-title">${esc(it.title)}</span>`;
        const metaText = [it.source, it.date].filter(Boolean).join(' · ');
        return (
          `<div class="val-ev-row" data-ctx="stock" data-code="${esc(it.code)}" data-name="${esc(it.name)}">` +
            `<div>${kindTag}</div>` +
            `<div>${titleNode}</div>` +
            `<div class="val-ev-meta" title="${esc(metaText)}">${esc(metaText)}</div>` +
          '</div>'
        );
      }).join('');

      const shadeCls = gIdx % 2 === 0 ? 'is-a' : 'is-b';
      return (
        `<section class="val-ev-group ${shadeCls}" data-ev-group="${esc(g.code)}">` +
          `<div class="val-ev-group-hd" data-ctx="stock" data-code="${esc(g.code)}" data-name="${esc(g.name)}">` +
            `<div class="val-ev-group-name"><button type="button" class="val-link-btn" data-open-kline="${esc(g.code)}" data-open-name="${esc(g.name)}">${esc(g.name)}</button><span class="val-tone-dim" style="font-size:0.68rem">${g.items.length}条</span></div>` +
            `<div class="val-ev-group-sub">${subParts.join('<span>·</span>')}</div>` +
            `<div class="val-ev-group-counts">${cntTags.join('')}</div>` +
          '</div>' +
          `<div class="val-ev-group-items">${rowsHtml}</div>` +
        '</section>'
      );
    }).join('') + '</div>'
    : '<div class="val-empty">当前筛选条件下无匹配资讯</div>';

  container.innerHTML = (
    '<div class="val-panel">' +
      '<div class="val-panel-hd">' +
        `<h2>事件资讯<small>按个股合并分组 · 明暗交替区分 · 点击标的开 K 线</small></h2>` +
        `<span class="val-tone-dim">共 ${groupOrder.length} 只标的 · ${list.length} 条</span>` +
      '</div>' +
      '<div class="val-ev-top">' +
        '<div class="val-ev-search-wrap">' +
          '<span class="val-ev-search-ic" aria-hidden="true">🔍</span>' +
          `<input id="valEvSearch" class="val-ev-search" type="text" value="${esc(state.evSearch)}" placeholder="搜索股票名称 / 代码 / 公告研报标题 / 评级…">` +
          (state.evSearch ? '<button type="button" class="val-ev-search-clear" data-ev-clear-search="1" title="清空搜索" aria-label="清空搜索">✕</button>' : '') +
        '</div>' +
        '<div class="val-tabs" role="tablist">' +
          cats.map((c) => `<button type="button" role="tab" aria-selected="${state.evCat === c.id}" class="val-tab${state.evCat === c.id ? ' on' : ''}" data-ev-cat="${c.id}">${c.label}</button>`).join('') +
        '</div>' +
      '</div>' +
      '<div class="val-ev-stockbar">' +
        '<span class="val-ev-stockbar-lab">标的筛选：</span>' +
        `<button type="button" class="val-chip${!state.evCode ? ' on' : ''}" data-ev-code="">全部标的</button>` +
        evData.stocks.slice(0, 15).map((s) => (
          `<button type="button" class="val-chip${state.evCode === s.code ? ' on' : ''}" data-ev-code="${esc(s.code)}">${esc(s.name)} (${s.n})</button>`
        )).join('') +
      '</div>' +
      groupsHtml +
    '</div>'
  );

  let timer = null;
  const input = container.querySelector('#valEvSearch');
  if (input) {
    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => { state.evSearch = input.value; onStateChange(); }, 100);
    });
  }
  container.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    if (t.closest('[data-ev-clear-search]')) { state.evSearch = ''; onStateChange(); return; }
    const catBtn = t.closest('[data-ev-cat]');
    if (catBtn) { state.evCat = catBtn.getAttribute('data-ev-cat'); onStateChange(); return; }
    const codeBtn = t.closest('[data-ev-code]');
    if (codeBtn) { state.evCode = codeBtn.getAttribute('data-ev-code'); onStateChange(); }
  });
}

export function buildStockListTableHtml(list) {
  if (!list || !list.length) return '<div class="val-empty">无匹配标的</div>';
  const trs = list.slice(0, 150).map((r, i) => (
    `<tr data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name)}">` +
      `<td class="l">${i + 1}</td>` +
      `<td class="l"><button type="button" class="val-link-btn" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name)}">${esc(r.name)}</button> <span class="val-code-mono">${esc(r.code)}</span></td>` +
      `<td class="l val-tone-dim">${esc(r.industry || '—')}</td>` +
      `<td>${fmtNum(r.price, 2)}</td>` +
      `<td>${fmtNum(r.pe_fwd, 1)}x</td>` +
      `<td>${fmtPct(r.g_pct, 1, false)}</td>` +
      `<td class="${toneCls(pegTone(r.peg))}">${fmtNum(r.peg, 2)}</td>` +
      `<td>${fmtNum(r.peg_cagr, 2)}</td>` +
      `<td>${fmtNum(r.peg_cons, 2)}</td>` +
      `<td>${fmtYi(r.mcap_yi)}</td>` +
    '</tr>'
  )).join('');
  return (
    '<table class="val-cmp-tbl"><thead><tr>' +
    '<th class="l">#</th><th class="l">标的</th><th class="l">行业</th><th>现价</th><th>前向PE</th><th>增速G</th><th>PEG(1Y)</th><th>PEG(CAGR)</th><th>PEG(保守)</th><th>市值</th>' +
    `</tr></thead><tbody>${trs}</tbody></table>`
  );
}

export function openCalcModal(modalApi, r, data) {
  if (!r) return;
  const meta = (data && data.meta) || {};
  const pm = meta.peg_metrics || {};
  const cell = (k, v, cls, note) => (
    `<div class="val-calc-cell"><div class="k">${k}</div><div class="v ${cls || ''}">${v}</div>` +
    (note ? `<div class="val-tone-dim" style="font-size:0.65rem;margin-top:2px">${note}</div>` : '') + '</div>'
  );
  const html = (
    '<div class="val-formula">PEG = 前向PE ÷ (增速 × 100) · 三口径共用分子，分母分别为 明年增速G / 2年CAGR / 保守取更慢者</div>' +
    '<div class="val-calc-grid">' +
      cell('现价（ELTDX）', fmtNum(r.price, 2)) +
      cell('今年一致预期 EPS', fmtNum(r.eps_cur, 3)) +
      cell('预测区间 min~max', `${fmtNum(r.eps_min, 2)} ~ ${fmtNum(r.eps_max, 2)}`) +
      cell('预测机构数', r.analyst_count == null ? '—' : `${r.analyst_count} 家`) +
      cell('前向 PE', r.pe_fwd == null ? '—' : fmtNum(r.pe_fwd, 1) + 'x') +
      cell('明年增速 G', fmtPct(r.g_pct, 1, false), 'val-tone-cyan') +
      cell('未来2年 CAGR', fmtPct(r.cagr_fwd2y_pct, 1, false)) +
      cell('PE 历史分位', r.pe3y_pct == null ? '—' : Math.round(r.pe3y_pct) + '%') +
    '</div>' +
    '<div class="val-calc-grid">' +
      cell('PEG · 1年G', fmtNum(r.peg, 2), toneCls(pegTone(r.peg))) +
      cell('PEG · 2年CAGR', fmtNum(r.peg_cagr, 2), toneCls(pegTone(r.peg_cagr))) +
      cell('PEG · 保守', fmtNum(r.peg_cons, 2), toneCls(pegTone(r.peg_cons)), '分母取更慢增速') +
      cell('六维打分', r.score_total == null ? '—' : `${fmtNum(r.score_total, 1)} (${esc(r.score_grade || '—')})`, 'val-tone-accent', '全A口径，不参与PEG排序') +
    '</div>' +
    `<div class="val-tone-dim" style="font-size:0.71rem">口径一致性：${r.peg_consistent == null ? '—' : (r.peg_consistent ? '一致' : '分歧')}` +
    `${r.rank_spread != null ? `（名次离散度 ${r.rank_spread} / 容差 ${pm.rank_tol || '—'}）` : ''} · 报告期：${esc(meta.report_period_short || '—')}</div>`
  );
  modalApi.open(`PEG 计算明细 · ${r.name}`, `${r.code} · ${r.industry || '未知行业'}`, html);
}

export function openKpiModal(modalApi, kpiId, derived, data) {
  const byPeg = (arr) => arr.slice().sort((a, b) => (a.peg ?? 999) - (b.peg ?? 999));
  if (kpiId === 'pool') return modalApi.open('候选股池明细', `共 ${derived.pool.length} 只`, buildStockListTableHtml(derived.pool));
  if (kpiId === 'valid') return modalApi.open('有效 PEG 标的', `共 ${derived.valid.length} 只`, buildStockListTableHtml(byPeg(derived.valid)));
  if (kpiId === 'quantile' || kpiId === 'median') {
    const thr = derived.quant.threshold != null ? derived.quant.threshold.toFixed(2) : '—';
    return modalApi.open('本期低估名单（分位口径）', `PEG ≤ ${thr} · 共 ${derived.ok.length} 只`, buildStockListTableHtml(byPeg(derived.ok)));
  }
  if (kpiId === 'steep') return modalApi.open('增速陡峭预警', `G − 2Y CAGR > 10pct · 共 ${derived.steepList.length} 只`, buildStockListTableHtml(derived.steepList));
  if (kpiId === 'def') return modalApi.open('防御溢价标的', `G < 8% 且 PEG ≥ 3 · 共 ${derived.defList.length} 只`, buildStockListTableHtml(derived.defList));
  if (kpiId === 'pelow') return modalApi.open('PE 历史低位（<25%）', `共 ${derived.peLowList.length} 只`, buildStockListTableHtml(derived.peLowList));
  if (kpiId === 'pefwd') return modalApi.open('前向 PE 升序明细', `有效样本 ${derived.valid.length} 只`, buildStockListTableHtml(derived.valid.slice().sort((a, b) => (a.pe_fwd ?? 999) - (b.pe_fwd ?? 999))));
  if (kpiId === 'gavg') return modalApi.open('预期增速 G 降序明细', `有效样本 ${derived.valid.length} 只`, buildStockListTableHtml(derived.valid.slice().sort((a, b) => (b.g_pct ?? -999) - (a.g_pct ?? -999))));
  if (kpiId === 'cagr') return modalApi.open('未来 2 年 CAGR 降序', `有效样本`, buildStockListTableHtml(derived.valid.filter((r) => r.cagr_fwd2y_pct != null).sort((a, b) => b.cagr_fwd2y_pct - a.cagr_fwd2y_pct)));
  if (kpiId === 'small') return modalApi.open('小盘标的（<100亿）', '机构覆盖盲区参考', buildStockListTableHtml(derived.pool.filter((r) => r.mcap_yi != null && r.mcap_yi < 100)));
  const pm = derived.pm;
  const ov = derived.neu.overlap;
  const html = `<div class="val-formula">三口径齐全 ${pm.n_triple || 0} 只 · Spearman(1Y vs CAGR) = ${pm.spearman_1y_cagr ?? '—'} · 口径一致 ${pm.consistent_n || 0} 只（${pm.consistent_pct ?? '—'}%）</div>` +
    (ov ? `<p style="margin-top:8px">原始榜与行业中性榜重合 <b>${ov.hit_n}/${ov.k}（${ov.hit_pct}%）</b>。重合度低说明原始榜在押低估值行业。</p>` : '');
  modalApi.open('多口径一致性与分层摘要', `PEG<1 共 ${derived.okHard.length} 只（${derived.okRatio.toFixed(1)}%）`, html);
}
