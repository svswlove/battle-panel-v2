// ============================================================================
// Page 2 · 行业与交叉透视（高清行业估值走廊 + 行业分布/均PEG + 市值×增长 / 估值×质量）
// ============================================================================
import {
  buildCorridorData,
  esc,
  fmtNum,
  fmtPct,
  fmtYi,
  pegTone,
} from './helpers.js';

function drawBubbleSvg(el, valid, tipApi) {
  if (!el) return;
  const pts = valid.filter((r) => r.g_pct != null && r.mcap_yi != null && r.g_pct > 0 && r.g_pct < 300);
  if (!pts.length) {
    el.innerHTML = '<div class="val-empty">无有效市值 × 增长样本</div>';
    return;
  }
  let maxG = 60;
  let maxMc = 100;
  for (const r of pts) {
    if (r.g_pct > maxG) maxG = Math.ceil(r.g_pct / 10) * 10;
    if (r.mcap_yi > maxMc) maxMc = r.mcap_yi * 1.1;
  }
  const rawW = el.clientWidth || (el.parentElement && el.parentElement.clientWidth) || 460;
  const W = Math.max(320, Math.round(rawW));
  const H = 225;
  const padL = 52;
  const padR = 14;
  const padT = 12;
  const padB = 26;
  const iw = W - padL - padR;
  const ih = H - padT - padB;
  const px = (g) => padL + Math.log10(1 + g) / Math.log10(1 + maxG) * iw;
  const py = (mc) => padT + ih - Math.log10(Math.max(1, mc)) / Math.log10(maxMc) * ih;

  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}">`;
  for (let g = 0; g <= maxG; g += 20) {
    const x = px(g);
    s += `<line x1="${x.toFixed(1)}" y1="${padT}" x2="${x.toFixed(1)}" y2="${padT + ih}" stroke="var(--line-soft)"/>`;
    s += `<text x="${x.toFixed(1)}" y="${H - 9}" font-size="9.5" fill="var(--dim)" text-anchor="middle">${g}%</text>`;
  }
  for (const mc of [10, 100, 1000, 10000, 100000]) {
    if (mc > maxMc) break;
    const y = py(mc);
    s += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${padL + iw}" y2="${y.toFixed(1)}" stroke="var(--line-soft)"/>`;
    const lab = mc >= 10000 ? (mc / 10000).toFixed(0) + '万亿' : mc + '亿';
    s += `<text x="${padL - 6}" y="${(y + 3.5).toFixed(1)}" font-size="9.5" fill="var(--dim)" text-anchor="end">${lab}</text>`;
  }
  pts.forEach((r, idx) => {
    const rad = Math.max(3.2, Math.min(13, 2 + Math.sqrt(r.mcap_yi || 50) / 13));
    const t = pegTone(r.peg);
    const col = t === 'down' ? 'var(--down)' : (t === 'warn' ? 'var(--warn)' : 'var(--up)');
    s += `<circle cx="${px(r.g_pct).toFixed(1)}" cy="${py(r.mcap_yi).toFixed(1)}" r="${rad.toFixed(1)}" fill="${col}" opacity="0.74" ` +
      `data-bub-idx="${idx}" data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name)}" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name)}" style="cursor:pointer"></circle>`;
  });
  s += `<text x="${padL + iw / 2}" y="${H - 0.5}" font-size="9.5" fill="var(--dim)" text-anchor="middle">预期增速 G（对数）</text></svg>`;
  el.innerHTML = s;

  const svg = el.querySelector('svg');
  if (!svg) return;
  svg.addEventListener('mousemove', (ev) => {
    const c = ev.target && ev.target.closest ? ev.target.closest('[data-bub-idx]') : null;
    if (!c) { tipApi.hide(); return; }
    const r = pts[Number(c.getAttribute('data-bub-idx'))];
    if (!r) return;
    tipApi.show(ev.clientX, ev.clientY, `<b>${esc(r.name)}</b> ${esc(r.code)}<br>市值 ${fmtYi(r.mcap_yi)} · 增速 ${fmtPct(r.g_pct, 1, false)}<br>PEG <b>${fmtNum(r.peg, 2)}</b>（点击开 K 线）`);
  });
  svg.addEventListener('mouseleave', () => tipApi.hide());
}

function drawQuadSvg(el, valid, tipApi) {
  if (!el) return;
  const pts = valid.filter((r) => r.pe_fwd != null && r.pe_fwd > 0 && r.roe_pct != null);
  if (!pts.length) {
    el.innerHTML = '<div class="val-empty">无有效估值 × 质量样本</div>';
    return;
  }
  const pes = pts.map((r) => Number(r.pe_fwd)).sort((a, b) => a - b);
  const roes = pts.map((r) => Number(r.roe_pct)).sort((a, b) => a - b);
  const medPe = pes[Math.floor(pes.length / 2)];
  const medRoe = roes[Math.floor(roes.length / 2)];
  const maxPe = Math.max(10, pes[Math.min(pes.length - 1, Math.floor(pes.length * 0.98))] * 1.05);
  const maxRoe = Math.max(10, roes[Math.min(roes.length - 1, Math.floor(roes.length * 0.98))] * 1.08);

  const rawW = el.clientWidth || (el.parentElement && el.parentElement.clientWidth) || 460;
  const W = Math.max(320, Math.round(rawW));
  const H = 225;
  const padL = 42;
  const padR = 14;
  const padT = 12;
  const padB = 26;
  const iw = W - padL - padR;
  const ih = H - padT - padB;
  const px = (pe) => padL + Math.min(pe, maxPe) / maxPe * iw;
  const py = (roe) => padT + ih - Math.min(Math.max(0, roe), maxRoe) / maxRoe * ih;
  const mx = px(medPe);
  const my = py(medRoe);

  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}">`;
  s += `<line x1="${mx.toFixed(1)}" y1="${padT}" x2="${mx.toFixed(1)}" y2="${padT + ih}" stroke="var(--accent)" stroke-opacity="0.45" stroke-dasharray="4 4"/>`;
  s += `<line x1="${padL}" y1="${my.toFixed(1)}" x2="${padL + iw}" y2="${my.toFixed(1)}" stroke="var(--accent)" stroke-opacity="0.45" stroke-dasharray="4 4"/>`;
  s += `<text x="${padL + 6}" y="${Math.max(padT + 12, my - 6).toFixed(1)}" font-size="10" font-weight="700" fill="var(--down)">便宜好公司 ★</text>`;
  s += `<text x="${Math.min(padL + iw - 54, mx + 6).toFixed(1)}" y="${Math.max(padT + 12, my - 6).toFixed(1)}" font-size="10" font-weight="700" fill="var(--accent)">贵好公司</text>`;
  s += `<text x="${padL + 6}" y="${Math.min(padT + ih - 6, my + 16).toFixed(1)}" font-size="10" font-weight="700" fill="var(--warn)">便宜差公司</text>`;
  s += `<text x="${Math.min(padL + iw - 54, mx + 6).toFixed(1)}" y="${Math.min(padT + ih - 6, my + 16).toFixed(1)}" font-size="10" font-weight="700" fill="var(--up)">贵差公司</text>`;
  pts.forEach((r, idx) => {
    const rad = Math.max(3, Math.min(10, 2 + Math.sqrt(r.mcap_yi || 50) / 18));
    const col = r.pe_fwd < medPe
      ? (r.roe_pct >= medRoe ? 'var(--down)' : 'var(--warn)')
      : (r.roe_pct >= medRoe ? 'var(--accent)' : 'var(--up)');
    s += `<circle cx="${px(r.pe_fwd).toFixed(1)}" cy="${py(r.roe_pct).toFixed(1)}" r="${rad.toFixed(1)}" fill="${col}" opacity="0.8" ` +
      `data-qd-idx="${idx}" data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name)}" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name)}" style="cursor:pointer"></circle>`;
  });
  s += `<text x="${padL + iw / 2}" y="${H - 4}" font-size="9.5" fill="var(--dim)" text-anchor="middle">前向PE（中位 ${medPe.toFixed(1)}x）</text>`;
  s += `<text x="12" y="${padT + ih / 2}" font-size="9.5" fill="var(--dim)" transform="rotate(-90 12 ${padT + ih / 2})">ROE%</text></svg>`;
  el.innerHTML = s;

  const svg = el.querySelector('svg');
  if (!svg) return;
  svg.addEventListener('mousemove', (ev) => {
    const c = ev.target && ev.target.closest ? ev.target.closest('[data-qd-idx]') : null;
    if (!c) { tipApi.hide(); return; }
    const r = pts[Number(c.getAttribute('data-qd-idx'))];
    if (!r) return;
    const qName = r.pe_fwd < medPe ? (r.roe_pct >= medRoe ? '便宜好公司 ★' : '便宜差公司') : (r.roe_pct >= medRoe ? '贵好公司' : '贵差公司');
    tipApi.show(ev.clientX, ev.clientY, `<b>${esc(r.name)}</b> ${esc(r.code)}<br>前向PE ${fmtNum(r.pe_fwd, 1)}x · ROE ${fmtNum(r.roe_pct, 1)}%<br>象限：<b>${qName}</b> · PEG ${fmtNum(r.peg, 2)}`);
  });
  svg.addEventListener('mouseleave', () => tipApi.hide());
}

export function drawCrossCharts(container, derived, tipApi) {
  if (!container) return;
  drawBubbleSvg(container.querySelector('#valBubbleBox'), derived.valid, tipApi);
  drawQuadSvg(container.querySelector('#valQuadBox'), derived.valid, tipApi);
}

function buildCorridorHtml(corridor, state) {
  if (!corridor.rows.length) {
    return '<div class="val-empty">行业有效样本不足，可尝试切换为「样本 ≥3只」</div>';
  }
  const pct = (v) => Math.min(100, Math.max(0, v / corridor.axisMax * 100));
  const ticksHtml = corridor.ticks.map((t) => `<span class="val-corr-tick" style="left:${pct(t).toFixed(1)}%">${t}x</span>`).join('');
  const gridHtml = corridor.ticks.map((t) => `<i class="val-corr-gridline" style="left:${pct(t).toFixed(1)}%"></i>`).join('');

  const rowsHtml = corridor.rows.map((row, rIdx) => {
    const xLo = pct(row.min);
    const xHi = pct(row.max);
    const x25 = pct(row.p25);
    const x75 = pct(row.p75);
    const xMed = pct(row.med);

    // 确定性纵向微错位，防止相邻 PE 个股圆点完全重叠
    const lanes = [50, 28, 72, 38, 62];
    const dotsHtml = row.list.map((st, sIdx) => {
      const left = pct(st.pe_ttm);
      let laneIdx = 0;
      if (sIdx > 0 && Math.abs(pct(row.list[sIdx - 1].pe_ttm) - left) < 2.2) {
        laneIdx = sIdx % lanes.length;
      }
      const isLow = st.peg != null && st.peg < 1;
      return `<button type="button" class="val-corr-dot${isLow ? ' is-low' : ''}" style="left:${left.toFixed(1)}%;top:${lanes[laneIdx]}%" ` +
        `data-corr-r="${rIdx}" data-corr-s="${sIdx}" data-ctx="stock" data-code="${esc(st.code)}" data-name="${esc(st.name)}" ` +
        `data-open-kline="${esc(st.code)}" data-open-name="${esc(st.name)}" aria-label="${esc(st.name)} PE ${fmtNum(st.pe_ttm, 1)}"></button>`;
    }).join('');

    return (
      '<div class="val-corr-row">' +
        `<div class="val-corr-ind"><button type="button" data-open-industry="${esc(row.industry)}" title="点击跳板块卡 · Shift点击过滤本页">${esc(row.industry)}</button><span class="val-tag">${row.n}只</span></div>` +
        `<div class="val-corr-track">${gridHtml}` +
          `<span class="val-corr-whisker" style="left:${xLo.toFixed(1)}%;width:${Math.max(0.8, xHi - xLo).toFixed(1)}%"></span>` +
          `<span class="val-corr-iqr" style="left:${x25.toFixed(1)}%;width:${Math.max(1.2, x75 - x25).toFixed(1)}%"></span>` +
          `<span class="val-corr-med" style="left:${xMed.toFixed(1)}%"></span>` +
          dotsHtml +
        '</div>' +
        `<div class="val-corr-stats"><b>${row.med.toFixed(1)}x</b><span>${row.min.toFixed(0)}~${row.max.toFixed(0)}x</span><span class="val-tone-down">低${row.lowCount}</span></div>` +
      '</div>'
    );
  }).join('');

  return (
    '<div class="val-corr-wrap">' +
      `<div class="val-corr-axis"><span>行业（样本）</span><div class="val-corr-ticks">${ticksHtml}</div><div class="val-corr-stats"><span>中位PE</span><span>min~max</span><span>PEG&lt;1</span></div></div>` +
      rowsHtml +
    '</div>'
  );
}

function buildHbarHtml(items, opts) {
  if (!items.length) return '<div class="val-empty">暂无有效样本</div>';
  const maxVal = Math.max(...items.map((x) => x.val), 1e-6);
  return '<div class="val-hbar-list">' + items.map((it) => {
    const w = Math.max(4, it.val / maxVal * 100);
    const labelBtn = it.industry != null
      ? `<button type="button" class="val-link-btn" data-open-industry="${esc(it.industry)}" title="点击跳板块卡 · Shift点击过滤本页">${esc(it.label)}</button>`
      : (it.code
        ? `<button type="button" class="val-link-btn" data-open-kline="${esc(it.code)}" data-open-name="${esc(it.label)}" data-ctx="stock" data-code="${esc(it.code)}" data-name="${esc(it.label)}">${esc(it.label)}</button>`
        : `<span>${esc(it.label)}</span>`);
    const barAttr = it.bucketKind ? ` data-cov-kind="${it.bucketKind}" data-cov-key="${esc(it.label)}"` : '';
    return (
      '<div class="val-hbar-row">' +
        `<div class="val-hbar-lab">${labelBtn}</div>` +
        `<div class="val-hbar-track"${barAttr} title="${esc(it.tip || '')}"><div class="val-hbar-fill ${it.fillCls || ''}" style="width:${w.toFixed(1)}%"></div></div>` +
        `<div class="val-hbar-val ${it.valCls || ''}">${esc(it.text)}</div>` +
      '</div>'
    );
  }).join('') + '</div>';
}

export function renderIndustryPage(container, ctx) {
  const { derived, state, tipApi, onStateChange } = ctx;
  const corridor = buildCorridorData(derived.valid, state.corrMinN, state.corrSort);

  // 行业低估分布（本期低估名单内按行业计数）
  const indCnt = Object.create(null);
  for (const r of derived.ok) {
    const k = r.industry || '未知';
    indCnt[k] = (indCnt[k] || 0) + 1;
  }
  const indLowBars = Object.keys(indCnt)
    .map((k) => ({ label: k, industry: k, val: indCnt[k], text: `${indCnt[k]} 只`, fillCls: 'is-down', tip: `${k}：本期低估名单 ${indCnt[k]} 只` }))
    .sort((a, b) => b.val - a.val)
    .slice(0, 10);

  // 行业平均 PEG（样本 >= 2）
  const indAgg = Object.create(null);
  for (const r of derived.valid) {
    const k = r.industry || '未知';
    if (!indAgg[k]) indAgg[k] = { sum: 0, n: 0 };
    indAgg[k].sum += Number(r.peg);
    indAgg[k].n += 1;
  }
  const indPegBars = Object.keys(indAgg)
    .filter((k) => indAgg[k].n >= 2)
    .map((k) => {
      const avg = indAgg[k].sum / indAgg[k].n;
      const t = pegTone(avg);
      return {
        label: k, industry: k, val: avg,
        text: `${avg.toFixed(2)} (${indAgg[k].n})`,
        fillCls: t === 'down' ? 'is-down' : (t === 'warn' ? 'is-warn' : 'is-up'),
        valCls: 'val-tone-' + t,
        tip: `${k}：平均 PEG ${avg.toFixed(2)} · 样本 ${indAgg[k].n} 只`,
      };
    })
    .sort((a, b) => a.val - b.val)
    .slice(0, 10);

  container.innerHTML = (
    '<div class="val-panel">' +
      '<div class="val-panel-hd">' +
        '<h2>行业估值走廊<small>原生高清 PE(TTM) 区间带：细线 min~max · 箱体 P25~P75 · 竖线中位PE · 绿点 PEG&lt;1 · 点击个股开 K 线</small></h2>' +
        '<div class="val-panel-tools">' +
          `<button type="button" class="val-chip${state.corrMinN === 3 ? ' on' : ''}" data-corr-min="3">样本 ≥3只</button>` +
          `<button type="button" class="val-chip${state.corrMinN === 5 ? ' on' : ''}" data-corr-min="5">样本 ≥5只</button>` +
          `<button type="button" class="val-chip${state.corrSort === 'med' ? ' on' : ''}" data-corr-sort="med">按中位PE</button>` +
          `<button type="button" class="val-chip${state.corrSort === 'count' ? ' on' : ''}" data-corr-sort="count">按样本数</button>` +
          `<button type="button" class="val-chip${state.corrSort === 'low' ? ' on' : ''}" data-corr-sort="low">按低估数</button>` +
        '</div>' +
      '</div>' +
      buildCorridorHtml(corridor, state) +
    '</div>' +
    '<div class="val-grid-2">' +
      `<div class="val-panel"><div class="val-panel-hd"><h2>行业低估分布<small>本期低估名单内个股数 · 点击跳板块卡</small></h2></div>${buildHbarHtml(indLowBars)}</div>` +
      `<div class="val-panel"><div class="val-panel-hd"><h2>行业平均 PEG<small>有效样本 ≥2 行业按均值升序</small></h2></div>${buildHbarHtml(indPegBars)}</div>` +
    '</div>' +
    '<div class="val-grid-2">' +
      '<div class="val-panel"><div class="val-panel-hd"><h2>市值 × 增长气泡<small>X=对数增速 · Y=对数市值 · 点击开 K 线</small></h2></div><div id="valBubbleBox" class="val-svg-box"></div></div>' +
      '<div class="val-panel"><div class="val-panel-hd"><h2>估值 × 质量四宫格<small>X=前向PE · Y=ROE · 中位数分割</small></h2></div><div id="valQuadBox" class="val-svg-box"></div></div>' +
    '</div>' +
    '<details class="val-meta-bundle">' +
      '<summary><span>方法论与局限性 · 三口径 PEG / 分位选池 / 行业中性化 / ELTDX 同源口径</span><span>展开 ▾</span></summary>' +
      '<div style="padding:10px 12px;background:var(--card);border-top:1px solid var(--line-soft);font-size:0.72rem;line-height:1.65">' +
        '<div class="val-formula">PEG_1y = 前向PE ÷ (明年增速G×100) | PEG_cagr = 前向PE ÷ (2年CAGR×100) | PEG_保守 = 前向PE ÷ (min(G, CAGR)×100)</div>' +
        '<p style="margin:8px 0 0;color:var(--dim)">数据源全部复用 ELTDX（财务摘要、实时行情、880005/880006 宽度、F10 机构一致预期与估值分位、公告/研报/新闻）与本地 ths_board.db 二级行业及 score 六维打分，不新造口径源。强周期、金融/地产与小样本行业参考意义有限，所有图表均为当期横截面统计。</p>' +
      '</div>' +
    '</details>'
  );

  drawCrossCharts(container, derived, tipApi);

  // 走廊圆点 tooltip 委托
  container.addEventListener('mousemove', (ev) => {
    const dot = ev.target && ev.target.closest ? ev.target.closest('[data-corr-r]') : null;
    if (!dot) return;
    const row = corridor.rows[Number(dot.getAttribute('data-corr-r'))];
    const st = row && row.list[Number(dot.getAttribute('data-corr-s'))];
    if (!st) return;
    tipApi.show(
      ev.clientX,
      ev.clientY,
      `<b>${esc(st.name)}</b> <span class="val-tone-dim">${esc(st.code)}</span><br>` +
      `行业：${esc(row.industry)}（中位 PE ${row.med.toFixed(1)}x）<br>` +
      `PE(TTM)：<b>${fmtNum(st.pe_ttm, 1)}x</b> · PEG：<b>${fmtNum(st.peg, 2)}</b><br>` +
      `PE历史分位：${st.pe3y_pct == null ? '—' : Math.round(st.pe3y_pct) + '%'}（点击开 K 线）`,
    );
  });
  container.addEventListener('mouseout', (ev) => {
    if (ev.target && ev.target.closest && ev.target.closest('[data-corr-r]')) tipApi.hide();
  });

  container.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const minBtn = t.closest('[data-corr-min]');
    if (minBtn) { state.corrMinN = Number(minBtn.getAttribute('data-corr-min')) || 3; onStateChange(); return; }
    const sortBtn = t.closest('[data-corr-sort]');
    if (sortBtn) { state.corrSort = sortBtn.getAttribute('data-corr-sort'); onStateChange(); }
  });
}
