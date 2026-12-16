// Page 2 · 行业与交叉透视（高清行业估值走廊 + 行业分布/均PEG + 市值×增长 / 估值×质量）
import { buildCorridorData, esc, fmtNum, fmtPct, fmtYi, panelHtml, pegTone } from './helpers.js';

const PEG_VAR = { down: 'var(--down)', warn: 'var(--warn)', up: 'var(--up)' };

function svgBox(el, padL) {
  const W = Math.max(320, Math.round(el.clientWidth || el.parentElement?.clientWidth || 460));
  const [H, padR, padT, padB] = [225, 14, 12, 26];
  return { W, H, padL, padT, iw: W - padL - padR, ih: H - padT - padB };
}

function bindSvgTip(el, attr, pts, tipApi, fmtTip) {
  const svg = el.querySelector('svg');
  if (!svg) return;
  svg.addEventListener('mousemove', (ev) => {
    const c = ev.target?.closest?.(`[${attr}]`);
    const r = c ? pts[Number(c.getAttribute(attr))] : null;
    if (r) tipApi.show(ev.clientX, ev.clientY, fmtTip(r));
    else tipApi.hide();
  });
  svg.addEventListener('mouseleave', () => tipApi.hide());
}

const stockCircle = (cx, cy, rad, fill, op, attr, idx, r) =>
  `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${rad.toFixed(1)}" fill="${fill}" opacity="${op}" ` +
  `${attr}="${idx}" data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name)}" ` +
  `data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name)}" style="cursor:pointer"></circle>`;

function drawBubbleSvg(el, valid, tipApi) {
  if (!el) return;
  const pts = valid.filter((r) => r.g_pct > 0 && r.g_pct < 300 && r.mcap_yi != null);
  if (!pts.length) { el.innerHTML = '<div class="val-empty">无有效市值 × 增长样本</div>'; return; }

  const maxG = Math.max(60, ...pts.map((r) => Math.ceil(r.g_pct / 10) * 10));
  const maxMc = Math.max(100, ...pts.map((r) => r.mcap_yi * 1.1));
  const { W, H, padL, padT, iw, ih } = svgBox(el, 52);
  const px = (g) => padL + Math.log10(1 + g) / Math.log10(1 + maxG) * iw;
  const py = (mc) => padT + ih - Math.log10(Math.max(1, mc)) / Math.log10(maxMc) * ih;

  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}">`;
  for (let g = 0; g <= maxG; g += 20) {
    const x = px(g).toFixed(1);
    s += `<line x1="${x}" y1="${padT}" x2="${x}" y2="${padT + ih}" stroke="var(--line-soft)"/><text x="${x}" y="${H - 9}" font-size="9.5" fill="var(--dim)" text-anchor="middle">${g}%</text>`;
  }
  for (const mc of [10, 100, 1000, 10000, 100000]) {
    if (mc > maxMc) break;
    const y = py(mc);
    s += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${padL + iw}" y2="${y.toFixed(1)}" stroke="var(--line-soft)"/>` +
      `<text x="${padL - 6}" y="${(y + 3.5).toFixed(1)}" font-size="9.5" fill="var(--dim)" text-anchor="end">${mc >= 10000 ? (mc / 10000).toFixed(0) + '万亿' : mc + '亿'}</text>`;
  }
  s += pts.map((r, i) => stockCircle(
    px(r.g_pct), py(r.mcap_yi), Math.max(3.2, Math.min(13, 2 + Math.sqrt(r.mcap_yi || 50) / 13)),
    PEG_VAR[pegTone(r.peg)] || 'var(--up)', 0.74, 'data-bub-idx', i, r,
  )).join('') + `<text x="${padL + iw / 2}" y="${H - 0.5}" font-size="9.5" fill="var(--dim)" text-anchor="middle">预期增速 G（对数）</text></svg>`;
  el.innerHTML = s;
  bindSvgTip(el, 'data-bub-idx', pts, tipApi, (r) =>
    `<b>${esc(r.name)}</b> ${esc(r.code)}<br>市值 ${fmtYi(r.mcap_yi)} · 增速 ${fmtPct(r.g_pct, 1, false)}<br>PEG <b>${fmtNum(r.peg, 2)}</b>（点击开 K 线）`
  );
}

function drawQuadSvg(el, valid, tipApi) {
  if (!el) return;
  const pts = valid.filter((r) => r.pe_fwd > 0 && r.roe_pct != null);
  if (!pts.length) { el.innerHTML = '<div class="val-empty">无有效估值 × 质量样本</div>'; return; }

  const pes = pts.map((r) => Number(r.pe_fwd)).sort((a, b) => a - b);
  const roes = pts.map((r) => Number(r.roe_pct)).sort((a, b) => a - b);
  const [medPe, medRoe] = [pes[Math.floor(pes.length / 2)], roes[Math.floor(roes.length / 2)]];
  const q98 = (a) => a[Math.min(a.length - 1, Math.floor(a.length * 0.98))];
  const [maxPe, maxRoe] = [Math.max(10, q98(pes) * 1.05), Math.max(10, q98(roes) * 1.08)];

  const { W, H, padL, padT, iw, ih } = svgBox(el, 42);
  const px = (pe) => padL + Math.min(pe, maxPe) / maxPe * iw;
  const py = (roe) => padT + ih - Math.min(Math.max(0, roe), maxRoe) / maxRoe * ih;
  const [mx, my] = [px(medPe), py(medRoe)];
  const qOf = (r) => r.pe_fwd < medPe
    ? (r.roe_pct >= medRoe ? ['var(--down)', '便宜好公司 ★'] : ['var(--warn)', '便宜差公司'])
    : (r.roe_pct >= medRoe ? ['var(--accent)', '贵好公司'] : ['var(--up)', '贵差公司']);

  const labels = [
    [padL + 6, Math.max(padT + 12, my - 6), 'var(--down)', '便宜好公司 ★'],
    [Math.min(padL + iw - 54, mx + 6), Math.max(padT + 12, my - 6), 'var(--accent)', '贵好公司'],
    [padL + 6, Math.min(padT + ih - 6, my + 16), 'var(--warn)', '便宜差公司'],
    [Math.min(padL + iw - 54, mx + 6), Math.min(padT + ih - 6, my + 16), 'var(--up)', '贵差公司'],
  ];
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}">` +
    `<line x1="${mx.toFixed(1)}" y1="${padT}" x2="${mx.toFixed(1)}" y2="${padT + ih}" stroke="var(--accent)" stroke-opacity="0.45" stroke-dasharray="4 4"/>` +
    `<line x1="${padL}" y1="${my.toFixed(1)}" x2="${padL + iw}" y2="${my.toFixed(1)}" stroke="var(--accent)" stroke-opacity="0.45" stroke-dasharray="4 4"/>` +
    labels.map(([x, y, c, t]) => `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" font-size="10" font-weight="700" fill="${c}">${t}</text>`).join('') +
    pts.map((r, i) => stockCircle(
      px(r.pe_fwd), py(r.roe_pct), Math.max(3, Math.min(10, 2 + Math.sqrt(r.mcap_yi || 50) / 18)),
      qOf(r)[0], 0.8, 'data-qd-idx', i, r,
    )).join('') +
    `<text x="${padL + iw / 2}" y="${H - 4}" font-size="9.5" fill="var(--dim)" text-anchor="middle">前向PE（中位 ${medPe.toFixed(1)}x）</text>` +
    `<text x="12" y="${padT + ih / 2}" font-size="9.5" fill="var(--dim)" transform="rotate(-90 12 ${padT + ih / 2})">ROE%</text></svg>`;
  bindSvgTip(el, 'data-qd-idx', pts, tipApi, (r) =>
    `<b>${esc(r.name)}</b> ${esc(r.code)}<br>前向PE ${fmtNum(r.pe_fwd, 1)}x · ROE ${fmtNum(r.roe_pct, 1)}%<br>象限：<b>${qOf(r)[1]}</b> · PEG ${fmtNum(r.peg, 2)}`
  );
}

export function drawCrossCharts(container, derived, tipApi) {
  if (!container) return;
  drawBubbleSvg(container.querySelector('#valBubbleBox'), derived.valid, tipApi);
  drawQuadSvg(container.querySelector('#valQuadBox'), derived.valid, tipApi);
}

function buildCorridorHtml(corridor) {
  if (!corridor.rows.length) return '<div class="val-empty">行业有效样本不足，可尝试切换为「样本 ≥3只」</div>';
  const pct = (v) => Math.min(100, Math.max(0, v / corridor.axisMax * 100));
  const ticksHtml = corridor.ticks.map((t) => `<span class="val-corr-tick" style="left:${pct(t).toFixed(1)}%">${t}x</span>`).join('');
  const gridHtml = corridor.ticks.map((t) => `<i class="val-corr-gridline" style="left:${pct(t).toFixed(1)}%"></i>`).join('');
  const lanes = [50, 28, 72, 38, 62];

  const rowsHtml = corridor.rows.map((row, rIdx) => {
    const [xLo, xHi, x25, x75, xMed] = [row.min, row.max, row.p25, row.p75, row.med].map(pct);
    const dotsHtml = row.list.map((st, sIdx) => {
      const left = pct(st.pe_ttm);
      const lane = sIdx > 0 && Math.abs(pct(row.list[sIdx - 1].pe_ttm) - left) < 2.2 ? lanes[sIdx % lanes.length] : 50;
      return `<button type="button" class="val-corr-dot${st.peg != null && st.peg < 1 ? ' is-low' : ''}" style="left:${left.toFixed(1)}%;top:${lane}%" ` +
        `data-corr-r="${rIdx}" data-corr-s="${sIdx}" data-ctx="stock" data-code="${esc(st.code)}" data-name="${esc(st.name)}" ` +
        `data-open-kline="${esc(st.code)}" data-open-name="${esc(st.name)}" aria-label="${esc(st.name)} PE ${fmtNum(st.pe_ttm, 1)}"></button>`;
    }).join('');
    return '<div class="val-corr-row">' +
      `<div class="val-corr-ind"><button type="button" data-open-industry="${esc(row.industry)}" title="点击跳板块卡 · Shift点击过滤本页">${esc(row.industry)}</button><span class="val-tag">${row.n}只</span></div>` +
      `<div class="val-corr-track">${gridHtml}<span class="val-corr-whisker" style="left:${xLo.toFixed(1)}%;width:${Math.max(0.8, xHi - xLo).toFixed(1)}%"></span>` +
        `<span class="val-corr-iqr" style="left:${x25.toFixed(1)}%;width:${Math.max(1.2, x75 - x25).toFixed(1)}%"></span>` +
        `<span class="val-corr-med" style="left:${xMed.toFixed(1)}%"></span>${dotsHtml}</div>` +
      `<div class="val-corr-stats"><b>${row.med.toFixed(1)}x</b><span>${row.min.toFixed(0)}~${row.max.toFixed(0)}x</span><span class="val-tone-down">低${row.lowCount}</span></div></div>`;
  }).join('');

  return `<div class="val-corr-wrap"><div class="val-corr-axis"><span>行业（样本）</span><div class="val-corr-ticks">${ticksHtml}</div><div class="val-corr-stats"><span>中位PE</span><span>min~max</span><span>PEG&lt;1</span></div></div>${rowsHtml}</div>`;
}

function buildHbarHtml(items) {
  if (!items.length) return '<div class="val-empty">暂无有效样本</div>';
  const maxVal = Math.max(...items.map((x) => x.val), 1e-6);
  return '<div class="val-hbar-list">' + items.map((it) =>
    `<div class="val-hbar-row"><div class="val-hbar-lab"><button type="button" class="val-link-btn" data-open-industry="${esc(it.industry)}" title="点击跳板块卡 · Shift点击过滤本页">${esc(it.label)}</button></div>` +
    `<div class="val-hbar-track" title="${esc(it.tip)}"><div class="val-hbar-fill ${it.fillCls}" style="width:${Math.max(4, it.val / maxVal * 100).toFixed(1)}%"></div></div>` +
    `<div class="val-hbar-val ${it.valCls || ''}">${esc(it.text)}</div></div>`
  ).join('') + '</div>';
}

export function renderIndustryPage(container, ctx) {
  const { derived, state, tipApi, onStateChange } = ctx;
  const corridor = buildCorridorData(derived.valid, state.corrMinN, state.corrSort);

  const indCnt = Object.create(null);
  for (const r of derived.ok) indCnt[r.industry || '未知'] = (indCnt[r.industry || '未知'] || 0) + 1;
  const indLowBars = Object.entries(indCnt)
    .map(([k, n]) => ({ label: k, industry: k, val: n, text: `${n} 只`, fillCls: 'is-down', tip: `${k}：本期低估名单 ${n} 只` }))
    .sort((a, b) => b.val - a.val).slice(0, 10);

  const indAgg = Object.create(null);
  for (const r of derived.valid) {
    const a = (indAgg[r.industry || '未知'] ||= { sum: 0, n: 0 });
    a.sum += Number(r.peg); a.n += 1;
  }
  const indPegBars = Object.entries(indAgg).filter(([, a]) => a.n >= 2).map(([k, a]) => {
    const avg = a.sum / a.n, t = pegTone(avg);
    return {
      label: k, industry: k, val: avg, text: `${avg.toFixed(2)} (${a.n})`,
      fillCls: t === 'down' ? 'is-down' : (t === 'warn' ? 'is-warn' : 'is-up'),
      valCls: 'val-tone-' + t, tip: `${k}：平均 PEG ${avg.toFixed(2)} · 样本 ${a.n} 只`,
    };
  }).sort((a, b) => a.val - b.val).slice(0, 10);

  const chip = (attr, val, cur, lab) => `<button type="button" class="val-chip${cur === val ? ' on' : ''}" ${attr}="${val}">${lab}</button>`;

  const corrTools = '<div class="val-panel-tools">' +
    chip('data-corr-min', 3, state.corrMinN, '样本 ≥3只') + chip('data-corr-min', 5, state.corrMinN, '样本 ≥5只') +
    chip('data-corr-sort', 'med', state.corrSort, '按中位PE') + chip('data-corr-sort', 'count', state.corrSort, '按样本数') +
    chip('data-corr-sort', 'low', state.corrSort, '按低估数') + '</div>';

  container.innerHTML =
    panelHtml('行业估值走廊', '原生高清 PE(TTM) 区间带：细线 min~max · 箱体 P25~P75 · 竖线中位PE · 绿点 PEG&lt;1 · 点击个股开 K 线', buildCorridorHtml(corridor), corrTools) +
    `<div class="val-grid-2">${panelHtml('行业低估分布', '本期低估名单内个股数 · 点击跳板块卡', buildHbarHtml(indLowBars))}${panelHtml('行业平均 PEG', '有效样本 ≥2 行业按均值升序', buildHbarHtml(indPegBars))}</div>` +
    `<div class="val-grid-2">${panelHtml('市值 × 增长气泡', 'X=对数增速 · Y=对数市值 · 点击开 K 线', '<div id="valBubbleBox" class="val-svg-box"></div>')}${panelHtml('估值 × 质量四宫格', 'X=前向PE · Y=ROE · 中位数分割', '<div id="valQuadBox" class="val-svg-box"></div>')}</div>` +
    '<details class="val-meta-bundle"><summary><span>方法论与局限性 · 三口径 PEG / 分位选池 / 行业中性化 / ELTDX 同源口径</span><span>展开 ▾</span></summary>' +
      '<div style="padding:10px 12px;background:var(--card);border-top:1px solid var(--line-soft);font-size:0.72rem;line-height:1.65">' +
        '<div class="val-formula">PEG_1y = 前向PE ÷ (明年增速G×100) | PEG_cagr = 前向PE ÷ (2年CAGR×100) | PEG_保守 = 前向PE ÷ (min(G, CAGR)×100)</div>' +
        '<p style="margin:8px 0 0;color:var(--dim)">数据源全部复用 ELTDX（财务摘要、实时行情、880005/880006 宽度、F10 机构一致预期与估值分位、公告/研报/新闻）与本地 ths_board.db 二级行业及 score 六维打分，不新造口径源。强周期、金融/地产与小样本行业参考意义有限，所有图表均为当期横截面统计。</p>' +
      '</div></details>';

  drawCrossCharts(container, derived, tipApi);

  container.addEventListener('mousemove', (ev) => {
    const dot = ev.target?.closest?.('[data-corr-r]');
    const row = dot && corridor.rows[Number(dot.getAttribute('data-corr-r'))];
    const st = row?.list[Number(dot.getAttribute('data-corr-s'))];
    if (!st) return;
    tipApi.show(ev.clientX, ev.clientY,
      `<b>${esc(st.name)}</b> <span class="val-tone-dim">${esc(st.code)}</span><br>行业：${esc(row.industry)}（中位 PE ${row.med.toFixed(1)}x）<br>` +
      `PE(TTM)：<b>${fmtNum(st.pe_ttm, 1)}x</b> · PEG：<b>${fmtNum(st.peg, 2)}</b><br>PE历史分位：${st.pe3y_pct == null ? '—' : Math.round(st.pe3y_pct) + '%'}（点击开 K 线）`,
    );
  });
  container.addEventListener('mouseout', (ev) => { if (ev.target?.closest?.('[data-corr-r]')) tipApi.hide(); });
  container.addEventListener('click', (ev) => {
    const minBtn = ev.target?.closest?.('[data-corr-min]');
    if (minBtn) { state.corrMinN = Number(minBtn.getAttribute('data-corr-min')) || 3; return onStateChange(); }
    const sortBtn = ev.target?.closest?.('[data-corr-sort]');
    if (sortBtn) { state.corrSort = sortBtn.getAttribute('data-corr-sort'); onStateChange(); }
  });
}
