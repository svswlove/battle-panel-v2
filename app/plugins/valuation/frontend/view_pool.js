// ============================================================================
// Page 1 · 总览与成长池（紧凑 KPI + 可折叠 PE-G 散点图 + 零横向滚动 10 列成长池）
// ============================================================================
import {
  THRESHOLDS,
  esc,
  filterAndSortPool,
  fmtNum,
  fmtPct,
  fmtYi,
  growthDiff,
  pegTone,
  spreadOf,
} from './helpers.js';

const QUICK_FILTERS = [
  { id: 'all', label: '全部' },
  { id: 'quantile', label: '本期低估名单' },
  { id: 'lt1', label: 'PEG<1' },
  { id: 'lt15', label: '1~1.5' },
  { id: 'gt15', label: '>1.5' },
  { id: 'consistent', label: '三口径一致' },
  { id: 'ind25', label: '行业低估<25%' },
  { id: 'pe25', label: 'PE低位<25%' },
  { id: 'na', label: '不可用' },
];

const SORT_OPTIONS = [
  { k: 'peg', label: 'PEG(1年G)' },
  { k: 'peg_cagr', label: 'PEG(CAGR)' },
  { k: 'peg_cons', label: 'PEG(保守)' },
  { k: 'ind_pct', label: '行业分位%' },
  { k: 'pe_fwd', label: '前向PE' },
  { k: 'pe_ttm', label: 'PE(TTM)' },
  { k: 'pe3y_pct', label: 'PE历史分位%' },
  { k: 'g_pct', label: '预期增速G' },
  { k: 'cagr_fwd2y_pct', label: '2年CAGR' },
  { k: 'roe_pct', label: 'ROE%' },
  { k: 'np_yoy_pct', label: '净利同比%' },
  { k: 'mcap_yi', label: '总市值' },
  { k: 'change_pct', label: '涨跌幅' },
  { k: 'spread_pct', label: '预测分歧%' },
  { k: 'analyst_count', label: '机构数' },
  { k: 'score_total', label: '六维总分' },
];

function toneCls(tone) {
  return 'val-tone-' + (tone || 'dim');
}

function renderMeter(text, pctVal, tone, opts = {}) {
  if (pctVal == null || !Number.isFinite(Number(pctVal))) {
    return opts.lg
      ? '<div class="val-cell-main val-tone-dim">—</div>'
      : `<span class="val-tone-dim">${esc(text)}</span>`;
  }
  const w = Math.min(100, Math.max(4, Math.round(Number(pctVal))));
  const cls = 'val-mbar' + (opts.lg ? ' is-lg' : '') + (tone ? ' ' + tone : '');
  const titleAttr = opts.title ? ` title="${esc(opts.title)}"` : '';
  return `<span class="${cls}"${titleAttr}><i class="val-mbar-fill" style="width:${w}%"></i><span class="val-mbar-txt">${esc(text)}</span></span>`;
}

function pinTextWidth(text, size) {
  let w = 0;
  const s = String(text || '');
  for (let i = 0; i < s.length; i++) w += (s.charCodeAt(i) > 255 ? size * 1.08 : size * 0.6);
  return Math.max(18, w) + 6;
}

function layoutPinLabels(list, W, H) {
  const placed = [];
  const offs = [
    [9, -4], [9, 12], [-9, -4], [-9, 12], [0, -11], [0, 15], [15, 3], [-15, 3],
    [0, -22], [0, 26], [20, -10], [-20, -10], [20, 18], [-20, 18], [0, -33], [0, 37],
  ];
  for (const it of list) {
    it.bx = null;
    for (const [dx, dy] of offs) {
      const x = dx >= 0 ? it.x + dx : it.x + dx - it.w;
      const y = it.y + dy;
      const box = { x: x - 2, y: y - 11, w: it.w + 4, h: 15 };
      if (box.x < 2 || box.x + box.w > W - 2 || box.y < 2 || box.y + box.h > H - 2) continue;
      let clash = false;
      for (const p of placed) {
        if (!(box.x + box.w < p.x || p.x + p.w < box.x || box.y + box.h < p.y || p.y + p.h < box.y)) {
          clash = true;
          break;
        }
      }
      if (!clash) {
        it.bx = box.x;
        it.by = y;
        placed.push(box);
        break;
      }
    }
    if (it.bx == null) {
      it.bx = Math.min(W - it.w - 4, Math.max(4, it.x + 8));
      it.by = Math.min(H - 6, Math.max(14, it.y - 6));
    }
  }
}

export function renderScatterSvg(el, derived, state, tipApi, onPinChange) {
  if (!el) return;
  const pts = derived.valid.filter(
    (r) => r.pe_fwd != null && r.pe_fwd > 0 && r.pe_fwd < 200 && r.g_pct != null && r.g_pct > -50,
  );
  if (!pts.length) {
    el.innerHTML = '<div class="val-empty">当前筛选条件下无有效 PE-G 散点样本</div>';
    return;
  }

  const gSorted = pts.map((r) => Number(r.g_pct)).sort((a, b) => a - b);
  const peSorted = pts.map((r) => Number(r.pe_fwd)).sort((a, b) => a - b);
  const q98 = (arr) => arr[Math.min(arr.length - 1, Math.floor(arr.length * 0.98))];
  const maxG = Math.max(60, Math.ceil(q98(gSorted) * 1.02));
  const maxPE = Math.max(30, Math.ceil(q98(peSorted) * 1.03));
  const peMin = Math.max(0.1, peSorted[0]);

  let gLo = 0;
  if (state.scLogAxis) {
    const q02 = gSorted[Math.min(gSorted.length - 1, Math.floor(gSorted.length * 0.02))];
    const base = (q02 - gSorted[0] > 20) ? q02 : gSorted[0];
    gLo = Math.max(-90, base);
    if (gLo >= maxG * 0.8) gLo = 0;
  }

  const rawW = el.clientWidth || (el.parentElement && el.parentElement.clientWidth) || 880;
  const W = Math.max(460, Math.round(rawW));
  const H = 300;
  const padL = 48;
  const padR = 18;
  const padT = 14;
  const padB = 28;
  const iw = W - padL - padR;
  const ih = H - padT - padB;

  const lgLo = Math.log10(1 + gLo / 100);
  const lgHi = Math.log10(1 + maxG / 100);
  const lgPeLo = Math.log10(peMin);
  const lgPeHi = Math.log10(maxPE);
  const px = (g) => (state.scLogAxis
    ? padL + (Math.log10(1 + g / 100) - lgLo) / Math.max(1e-9, lgHi - lgLo) * iw
    : padL + g / maxG * iw);
  const py = (pe) => (state.scLogAxis
    ? padT + ih - (Math.log10(Math.max(0.1, pe)) - lgPeLo) / Math.max(1e-9, lgPeHi - lgPeLo) * ih
    : padT + ih - pe / maxPE * ih);
  const sx = (g) => px(Math.min(g, maxG));
  const sy = (pe) => py(Math.min(pe, maxPE));

  const colorOf = (r) => {
    if (state.scColorMode === 'ind') {
      const v = derived.indPctMap[r.code];
      if (v == null) return 'var(--dim)';
      if (v < 25) return 'var(--down)';
      if (v < 50) return 'var(--accent)';
      if (v < 75) return 'var(--purple-300)';
      return 'var(--up)';
    }
    const t = pegTone(r.peg);
    return t === 'down' ? 'var(--down)' : (t === 'warn' ? 'var(--warn)' : (t === 'up' ? 'var(--up)' : 'var(--dim)'));
  };

  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}">`;
  const xTicks = state.scLogAxis
    ? [-40, -20, -10, 0, 5, 10, 20, 30, 50, 80, 100, 150, 200].filter((g) => g >= gLo && g <= maxG)
    : Array.from({ length: Math.floor(maxG / 20) + 1 }, (_, i) => i * 20);
  for (const gg of xTicks) {
    const x = px(gg);
    s += `<line x1="${x.toFixed(1)}" y1="${padT}" x2="${x.toFixed(1)}" y2="${padT + ih}" stroke="var(--line-soft)"/>`;
    s += `<text x="${x.toFixed(1)}" y="${H - 10}" font-size="10" fill="var(--dim)" text-anchor="middle">${gg}%</text>`;
  }
  const pStep = maxPE <= 40 ? 10 : 20;
  const yTicks = state.scLogAxis
    ? [2, 3, 5, 8, 10, 15, 20, 30, 40, 60].filter((p) => p >= peMin && p <= maxPE)
    : Array.from({ length: Math.floor(maxPE / pStep) + 1 }, (_, i) => i * pStep);
  for (const pp of yTicks) {
    const y = py(pp);
    s += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${padL + iw}" y2="${y.toFixed(1)}" stroke="var(--line-soft)"/>`;
    s += `<text x="${padL - 7}" y="${(y + 3.5).toFixed(1)}" font-size="10" fill="var(--dim)" text-anchor="end">${pp}</text>`;
  }

  // PEG=1 参考曲线（48 段采样，线性与对数共用）
  const gMax1 = Math.min(maxG, maxPE);
  let gStart = state.scLogAxis ? Math.max(gLo, peMin, 0) : 0;
  if (gStart >= gMax1) gStart = 0;
  const dParts = [];
  for (let i = 0; i <= 48; i++) {
    const g = gStart + (gMax1 - gStart) * i / 48;
    dParts.push((i ? 'L' : 'M') + px(g).toFixed(1) + ' ' + py(g).toFixed(1));
  }
  s += `<path d="${dParts.join(' ')}" fill="none" stroke="var(--down)" stroke-opacity="0.55" stroke-width="1.5" stroke-dasharray="5 4"/>`;
  s += `<text x="${px(gMax1).toFixed(1)}" y="${Math.max(padT + 12, py(gMax1) - 6).toFixed(1)}" font-size="10.5" fill="var(--down)" text-anchor="end">PEG=1</text>`;

  const corners = [
    { x: padL + 8, y: padT + 13, t: '低增·偏贵', c: 'var(--dim)', a: 'start' },
    { x: padL + iw - 8, y: padT + 13, t: '增长已定价', c: 'var(--warn)', a: 'end' },
    { x: padL + 8, y: padT + ih - 6, t: '双低观察', c: 'var(--dim)', a: 'start' },
    { x: padL + iw - 8, y: padT + ih - 6, t: '低估成长 ★', c: 'var(--down)', a: 'end' },
  ];
  for (const k of corners) {
    s += `<text x="${k.x}" y="${k.y}" font-size="11" font-weight="700" fill="${k.c}" text-anchor="${k.a}" pointer-events="none">${k.t}</text>`;
  }
  s += `<text x="${padL + iw / 2}" y="${H - 1}" font-size="10" fill="var(--dim)" text-anchor="middle">一致预期增速 G（%）${state.scLogAxis ? '（对数）' : ''}</text>`;
  s += `<text x="13" y="${padT + ih / 2}" font-size="10" fill="var(--dim)" transform="rotate(-90 13 ${padT + ih / 2})">前向 PE</text>`;

  pts.forEach((r, idx) => {
    const rad = Math.max(3.4, Math.min(11.5, 2 + Math.sqrt(r.mcap_yi || 50) / 15));
    const clamped = r.g_pct > maxG || r.pe_fwd > maxPE;
    const c = colorOf(r);
    const op = clamped ? 0.52 : 0.84;
    s += `<circle cx="${sx(r.g_pct).toFixed(1)}" cy="${sy(r.pe_fwd).toFixed(1)}" r="${rad.toFixed(1)}" fill="${c}" opacity="${op}" ` +
      (clamped ? `stroke="${c}" stroke-width="1.2" stroke-dasharray="2 2" ` : '') +
      `data-sc-idx="${idx}" data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name)}" style="cursor:pointer"></circle>`;
  });

  const pinItems = [];
  for (const r of pts) {
    if (!state.pinned[r.code]) continue;
    pinItems.push({ name: r.name, x: sx(r.g_pct), y: sy(r.pe_fwd), w: pinTextWidth(r.name, 10.5) });
  }
  if (pinItems.length) {
    layoutPinLabels(pinItems, W, H);
    for (const p of pinItems) {
      s += `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="7" fill="none" stroke="var(--fg-strong)" stroke-width="1.3" pointer-events="none"/>`;
      if (p.bx != null) {
        s += `<text x="${p.bx.toFixed(1)}" y="${p.by.toFixed(1)}" font-size="10.5" font-weight="600" fill="var(--fg-strong)" stroke="var(--bg)" stroke-width="2.6" paint-order="stroke" pointer-events="none">${esc(p.name)}</text>`;
      }
    }
  }
  s += '</svg>';
  el.innerHTML = s;

  const svg = el.querySelector('svg');
  if (!svg) return;
  svg.addEventListener('mousemove', (ev) => {
    const t = ev.target && ev.target.closest ? ev.target.closest('[data-sc-idx]') : null;
    if (!t) { tipApi.hide(); return; }
    const r = pts[Number(t.getAttribute('data-sc-idx'))];
    if (!r) return;
    const ip = derived.indPctMap[r.code];
    tipApi.show(
      ev.clientX,
      ev.clientY,
      `<b>${esc(r.name)}</b> <span class="val-tone-dim">${esc(r.code)}</span><br>` +
      `行业：${esc(r.industry || '—')} · 行业分位：${ip == null ? '—' : ip + '%'}<br>` +
      `前向PE：${fmtNum(r.pe_fwd, 1)}x · 增速G：${fmtPct(r.g_pct, 1, false)}<br>` +
      `PEG：<b>${fmtNum(r.peg, 2)}</b> · 市值：${fmtYi(r.mcap_yi)}<br>` +
      '<span class="val-tone-dim">单击钉住名称 · 右键开菜单</span>',
    );
  });
  svg.addEventListener('mouseleave', () => tipApi.hide());
  const rerender = typeof onPinChange === 'function'
    ? onPinChange
    : () => renderScatterSvg(el, derived, state, tipApi);
  svg.addEventListener('click', (ev) => {
    const t = ev.target && ev.target.closest ? ev.target.closest('[data-sc-idx]') : null;
    let r = t ? pts[Number(t.getAttribute('data-sc-idx'))] : null;
    if (!r && typeof svg.getBoundingClientRect === 'function') {
      const rect = svg.getBoundingClientRect();
      if (rect && rect.width > 0 && rect.height > 0) {
        const mx = (ev.clientX - rect.left) * (W / rect.width);
        const my = (ev.clientY - rect.top) * (H / rect.height);
        let bestDist = 12;
        for (const cand of pts) {
          const d = Math.hypot(sx(cand.g_pct) - mx, sy(cand.pe_fwd) - my);
          if (d <= bestDist) { bestDist = d; r = cand; }
        }
      }
    }
    if (!r) {
      if (Object.keys(state.pinned).length) {
        state.pinned = {};
        rerender();
      }
      return;
    }
    if (state.pinned[r.code]) delete state.pinned[r.code];
    else if (Object.keys(state.pinned).length < 30) state.pinned[r.code] = true;
    rerender();
  });
}

function buildMetaBundleHtml(data, derived) {
  const meta = (data && data.meta) || {};
  const pm = derived.pm;
  const neu = derived.neu;
  const sc = derived.score;
  const thr = derived.quant.threshold != null ? derived.quant.threshold.toFixed(2) : '—';
  const qPct = Math.round((derived.quant.q || 0.2) * 100);
  const diag = pm.n_triple
    ? `三口径齐全 ${pm.n_triple} 只 · 秩相关 ${pm.spearman_1y_cagr} · 一致 ${pm.consistent_n} 只（${pm.consistent_pct}%）` +
      (neu.overlap ? ` · 原始与行业中性重合 ${neu.overlap.hit_n}/${neu.overlap.k}（${neu.overlap.hit_pct}%）` : '')
    : '口径诊断数据待刷新';
  const scoreTxt = sc.ok
    ? `六维打分 ${esc(sc.asof || '—')}（全A ${esc(sc.universe || '')} 只口径，匹配 ${sc.n_matched || 0}/${sc.n_pool || 0} 只），只并列展示不参与 PEG 排序。`
    : `六维打分当前不可用（${esc(sc.reason || '缺产物')}），PEG 数据不受影响。`;
  return (
    '<details class="val-meta-bundle">' +
    `<summary><span>ⓘ 说明与口径 · 读法声明 / 六维打分 / 本期诊断（低估阈值 PEG ≤ ${thr}）</span><span>展开 ▾</span></summary>` +
    '<div class="val-meta-cols">' +
      '<div class="val-meta-col"><div class="val-meta-title">读法声明</div>' +
      '本页为当期横截面画像，描述候选池在估值、增速与质量上的分布事实，<b>不构成预测或买卖建议</b>；数据缺失均标「—」不填补。</div>' +
      `<div class="val-meta-col"><div class="val-meta-title">六维打分口径</div>${scoreTxt}</div>` +
      `<div class="val-meta-col"><div class="val-meta-title">本期诊断（${esc(meta.report_period_short || '最新报告期')}）</div>` +
      `${esc(diag)}；本期低估名单取最低 ${qPct}% 分位（PEG ≤ ${thr}，共 ${derived.ok.length} 只）。</div>` +
    '</div></details>'
  );
}

function buildCompareDockHtml(selectedCodes, rawPool) {
  if (!selectedCodes.length) return '';
  const byCode = Object.create(null);
  for (const r of rawPool) byCode[r.code] = r;
  const rows = selectedCodes.map((c) => byCode[c]).filter(Boolean);
  if (!rows.length) return '';
  const trs = rows.map((r) => (
    `<tr data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name)}">` +
    `<td class="l"><button type="button" class="val-link-btn" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name)}">${esc(r.name)}</button> <span class="val-code-mono">${esc(r.code)}</span></td>` +
    `<td class="l val-tone-dim">${esc(r.industry || '—')}</td>` +
    `<td>${fmtNum(r.price, 2)}</td>` +
    `<td class="${toneCls(pegTone(r.peg))}">${fmtNum(r.peg, 2)}</td>` +
    `<td>${fmtNum(r.pe_fwd, 1)}x</td>` +
    `<td>${fmtPct(r.g_pct, 1, false)}</td>` +
    `<td>${fmtPct(r.cagr_fwd2y_pct, 1, false)}</td>` +
    `<td>${fmtNum(r.roe_pct, 1)}%</td>` +
    `<td>${fmtYi(r.mcap_yi)}</td>` +
    `<td><button type="button" class="val-icon-btn" data-unsel="${esc(r.code)}" title="移除对比">✕</button></td></tr>`
  )).join('');
  return (
    '<div class="val-cmp-dock">' +
      `<div class="val-cmp-hd"><span>多股对比（${rows.length}/5）</span><button type="button" class="val-btn" data-clear-sel="1">清空对比</button></div>` +
      '<table class="val-cmp-tbl"><thead><tr><th class="l">标的</th><th class="l">行业</th><th>现价</th><th>PEG</th><th>前向PE</th><th>增速G</th><th>2Y CAGR</th><th>ROE</th><th>市值</th><th></th></tr></thead>' +
      `<tbody>${trs}</tbody></table></div>`
  );
}

export function renderPoolPage(container, ctx) {
  const { data, derived, state, tipApi, onStateChange, onOpenKpi, onOpenCalc } = ctx;
  const meta = (data && data.meta) || {};
  const rpShort = meta.report_period_short || '';
  const thr = derived.quant.threshold != null ? derived.quant.threshold.toFixed(2) : '—';
  const pm = derived.pm;

  const kpis = [
    { id: 'pool', lab: '候选股池', val: String(derived.pool.length), sub: '剔金融地产 · 行业配额', tone: 'accent' },
    { id: 'valid', lab: '有效 PEG', val: String(derived.valid.length), sub: 'ELTDX 一致预期覆盖', tone: 'cyan' },
    { id: 'quantile', lab: '低估名单', val: String(derived.ok.length), sub: `PEG≤${thr} · 最低20%分位`, tone: 'down' },
    { id: 'median', lab: '名单中位 PEG', val: fmtNum(derived.okMed, 2), sub: '典型低估水平', tone: 'down' },
    { id: 'consist', lab: '三口径一致', val: pm.n_triple ? `${pm.consistent_n}/${pm.n_triple}` : '—', sub: `秩相关 ${pm.spearman_1y_cagr ?? '—'}`, tone: 'cyan' },
    { id: 'steep', lab: '增速陡峭预警', val: String(derived.steepList.length), sub: 'G − 2Y CAGR > 10pct', tone: 'up' },
  ];

  const subStats = [
    { id: 'ratio', lab: 'PEG<1占比', val: fmtNum(derived.okRatio, 1) + '%' },
    { id: 'pefwd', lab: '平均前向PE', val: derived.peFwdAvg == null ? '—' : derived.peFwdAvg.toFixed(1) + 'x' },
    { id: 'gavg', lab: '平均增速G', val: derived.gAvg == null ? '—' : derived.gAvg.toFixed(1) + '%' },
    { id: 'cagr', lab: '2Y CAGR均', val: derived.cagrAvg == null ? '—' : derived.cagrAvg.toFixed(1) + '%' },
    { id: 'def', lab: '防御溢价', val: derived.defList.length ? `${fmtNum(derived.defPegAvg, 1)}x(${derived.defList.length})` : '0' },
    { id: 'pelow', lab: 'PE历史低位', val: `${derived.peLowList.length}只` },
    { id: 'small', lab: '小盘占比', val: fmtNum(derived.smallPct, 0) + '%' },
  ];

  const tierTotal = derived.okHard.length + derived.mid.length + derived.hi.length || 1;
  const pLow = (derived.okHard.length / tierTotal * 100).toFixed(1);
  const pMid = (derived.mid.length / tierTotal * 100).toFixed(1);
  const pHi = (derived.hi.length / tierTotal * 100).toFixed(1);

  const filtered = filterAndSortPool(derived, state);
  const selSet = new Set(state.selectedCodes);
  const arrow = (k) => (state.sortKey === k ? (state.sortAsc ? ' ▲' : ' ▼') : '');

  const rowsHtml = filtered.length
    ? filtered.map((r, idx) => {
      const isTop = derived.quant.threshold != null ? (r.peg != null && r.peg <= derived.quant.threshold) : (r.peg != null && r.peg < 1);
      const isSel = selSet.has(r.code);
      const chgTone = r.change_pct == null ? 'dim' : (r.change_pct > 0 ? 'up' : (r.change_pct < 0 ? 'down' : 'dim'));
      const pegT = pegTone(r.peg);
      const sp = spreadOf(r);
      const gd = growthDiff(r);
      const ip = derived.indPctMap[r.code];
      const consTag = r.peg_consistent == null
        ? ''
        : (r.peg_consistent ? '<span class="val-tag is-ok">一致</span>' : '<span class="val-tag is-warn">分歧</span>');
      const warnIcon = (r.analyst_count != null && r.analyst_count <= 2) ? ' ⚠️' : '';
      const isSteep = gd != null && gd > THRESHOLDS.steep;
      const isDef = r.g_pct != null && r.g_pct < THRESHOLDS.defG && r.peg != null && r.peg >= THRESHOLDS.defPeg;
      const riskTags = (
        (isSteep ? `<span class="val-tag is-warn" title="增速陡峭：明年G ${fmtNum(r.g_pct, 1)}% 比 2Y CAGR ${fmtNum(r.cagr_fwd2y_pct, 1)}% 高 +${gd.toFixed(0)}pct">陡峭</span>` : '') +
        (isDef ? `<span class="val-tag is-accent" title="防御溢价：增速G ${fmtNum(r.g_pct, 1)}% &lt; 8% 且 PEG ${fmtNum(r.peg, 1)}x ≥ 3">防御溢价</span>` : '')
      );
      const pePctTone = r.pe3y_pct != null && r.pe3y_pct < 25 ? 'is-low' : (r.pe3y_pct != null && r.pe3y_pct > 75 ? 'is-hi' : '');
      const indTone = ip != null && ip < 25 ? 'is-low' : (ip != null && ip > 75 ? 'is-hi' : '');
      const spTone = sp != null && sp > 40 ? 'is-hi' : (sp != null && sp > 20 ? 'is-warn' : 'is-low');
      const peMeter = renderMeter(
        r.pe3y_pct == null ? '分位—' : `分位${Math.round(r.pe3y_pct)}%`,
        r.pe3y_pct,
        pePctTone,
        { title: 'PE 历史分位（越低越便宜）' },
      );
      const indMeter = renderMeter(
        ip == null ? '—' : `${ip}%`,
        ip,
        indTone,
        { lg: true, title: '行业内 PEG 分位（越低越便宜）' },
      );
      const spMeter = renderMeter(
        sp == null ? '歧—' : `歧${Math.round(sp)}%`,
        sp,
        spTone,
        { title: '机构 EPS 预测分歧度 (max−min)/mean' },
      );
      const gradeTag = r.score_grade
        ? `<span class="val-tag ${r.score_grade === 'S' || r.score_grade === 'A' ? 'is-accent' : ''}">${esc(r.score_grade)}</span>`
        : '';
      return (
        `<tr data-code="${esc(r.code)}" data-name="${esc(r.name)}" data-ctx="stock"${isSel ? ' class="is-sel"' : ''}>` +
        `<td class="l"><div class="val-sel-cell"><input type="checkbox" data-sel-code="${esc(r.code)}"${isSel ? ' checked' : ''} aria-label="对比 ${esc(r.name)}"><span class="val-rank${isTop ? ' is-top' : ''}">${idx + 1}</span></div></td>` +
        `<td class="l"><div class="val-cell-main"><button type="button" class="val-link-btn" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name)}" title="左键开 K 线 · 右键菜单">${esc(r.name)}</button>${riskTags}</div>` +
          `<div class="val-cell-sub"><span class="val-code-mono">${esc(r.code)}</span><span>·</span><button type="button" class="val-ind-btn" data-open-industry="${esc(r.industry || '')}" title="点击跳板块卡 · Shift点击过滤本页">${esc(r.industry || '—')}</button></div></td>` +
        `<td><div class="val-cell-main ${toneCls(chgTone)}">${fmtNum(r.price, 2)}</div><div class="val-cell-sub ${toneCls(chgTone)}">${fmtPct(r.change_pct, 2)}</div></td>` +
        `<td><div class="val-cell-main ${toneCls(pegT)}">${fmtNum(r.peg, 2)} ${consTag}</div><div class="val-cell-sub">C ${fmtNum(r.peg_cagr, 2)} · 保 ${fmtNum(r.peg_cons, 2)}</div></td>` +
        `<td><div class="val-cell-main">${r.pe_fwd == null ? '—' : fmtNum(r.pe_fwd, 1) + 'x'}</div><div class="val-cell-sub"><span>TTM ${fmtNum(r.pe_ttm, 1)}</span>${peMeter}</div></td>` +
        `<td><div class="val-cell-main">${fmtPct(r.g_pct, 1, false)}</div><div class="val-cell-sub">2Y ${fmtPct(r.cagr_fwd2y_pct, 1, false)}</div></td>` +
        `<td>${indMeter}</td>` +
        `<td><div class="val-cell-main">${r.roe_pct == null ? '—' : fmtNum(r.roe_pct, 1) + '%'}</div><div class="val-cell-sub">净利 ${fmtPct(r.np_yoy_pct, 0)}</div></td>` +
        `<td><div class="val-cell-main">${fmtYi(r.mcap_yi)}</div><div class="val-cell-sub"><span>${r.analyst_count == null ? '—' : r.analyst_count + '家'}${warnIcon}</span>${spMeter}</div></td>` +
        `<td><div class="val-cell-main">${gradeTag} <span>${r.score_total == null ? '—' : fmtNum(r.score_total, 1)}</span> <button type="button" class="val-icon-btn" data-calc-code="${esc(r.code)}" title="查看 PEG 计算明细">🔍</button></div></td>` +
        '</tr>'
      );
    }).join('')
    : '<tr><td colspan="10"><div class="val-empty">当前筛选条件下无匹配股票</div></td></tr>';

  container.innerHTML = (
    '<div class="val-kpis">' +
      kpis.map((k) => (
        `<button type="button" class="val-kpi" data-kpi-id="${k.id}">` +
        `<div class="val-kpi-lab">${k.lab}</div>` +
        `<div class="val-kpi-val ${toneCls(k.tone)}">${esc(k.val)}</div>` +
        `<div class="val-kpi-sub">${esc(k.sub)}</div></button>`
      )).join('') +
    '</div>' +
    '<div class="val-substrip">' +
      '<div class="val-subpills">' +
        subStats.map((s) => `<button type="button" class="val-pill-stat" data-kpi-id="${s.id}">${s.lab} <b>${esc(s.val)}</b></button>`).join('') +
      '</div>' +
      '<div class="val-tier-wrap" title="点击色段按 PEG 分档筛选成长池">' +
        '<div class="val-tier-bar">' +
          `<button type="button" class="val-tier-seg is-low" style="width:${pLow}%" data-tier-filter="lt1" aria-label="PEG小于1"></button>` +
          `<button type="button" class="val-tier-seg is-mid" style="width:${pMid}%" data-tier-filter="lt15" aria-label="PEG1到1.5"></button>` +
          `<button type="button" class="val-tier-seg is-hi" style="width:${pHi}%" data-tier-filter="gt15" aria-label="PEG大于1.5"></button>` +
        '</div>' +
        `<span class="val-tier-leg">低${derived.okHard.length} · 合${derived.mid.length} · 贵${derived.hi.length}</span>` +
      '</div>' +
    '</div>' +
    buildMetaBundleHtml(data, derived) +
    '<div class="val-panel">' +
      '<div class="val-panel-hd">' +
        '<h2>PE-G 散点象限图<small>PEG = 前向PE ÷ (G×100) · 单击散点钉住名称 · 右键开菜单</small></h2>' +
        '<div class="val-panel-tools">' +
          `<button type="button" class="val-chip${state.scColorMode === 'ind' ? ' on' : ''}" data-sc-toggle="color">${state.scColorMode === 'ind' ? '按行业分位' : '按PEG区间'}</button>` +
          `<button type="button" class="val-chip${state.scLogAxis ? ' on' : ''}" data-sc-toggle="axis">${state.scLogAxis ? '对数刻度' : '线性刻度'}</button>` +
          `<button type="button" class="val-chip" data-sc-toggle="collapse">${state.scCollapsed ? '展开散点图 ▾' : '收起散点图 ▴'}</button>` +
        '</div>' +
      '</div>' +
      `<div id="valScatterBox" class="val-svg-box"${state.scCollapsed ? ' hidden' : ''}></div>` +
    '</div>' +
    '<div class="val-panel">' +
      '<div class="val-panel-hd">' +
        `<h2>估值成长池<small>零横向滚动紧凑 10 列 · 全指标同屏直读 · 报告期 ${esc(rpShort || '最新')}</small></h2>` +
        `<div class="val-panel-tools"><span class="val-tone-dim">${filtered.length} / ${derived.pool.length} 只</span></div>` +
      '</div>' +
      '<div class="val-toolbar">' +
        `<input id="valSearchInput" class="val-input" type="text" value="${esc(state.search)}" placeholder="搜索代码 / 名称 / 行业">` +
        QUICK_FILTERS.map((f) => `<button type="button" class="val-chip${state.quickFilter === f.id ? ' on' : ''}" data-qf="${f.id}">${f.label}</button>`).join('') +
        `<select id="valSortSelect" class="val-select" aria-label="排序字段">${SORT_OPTIONS.map((o) => `<option value="${o.k}"${state.sortKey === o.k ? ' selected' : ''}>排序: ${o.label}</option>`).join('')}</select>` +
        `<button type="button" class="val-chip" data-sort-dir="1">${state.sortAsc ? '升序 ▲' : '降序 ▼'}</button>` +
      '</div>' +
      '<div class="val-pool-wrap">' +
        '<table id="poolTable" class="val-pool-tbl">' +
          '<colgroup><col class="c-sel"><col class="c-stk"><col class="c-px"><col class="c-peg"><col class="c-pe"><col class="c-g"><col class="c-indp"><col class="c-qual"><col class="c-cap"><col class="c-sc"></colgroup>' +
          '<thead><tr>' +
            '<th class="l">选/#</th>' +
            '<th class="l" data-sort="name">标的 / 行业' + arrow('name') + '</th>' +
            '<th data-sort="change_pct">现价/涨跌' + arrow('change_pct') + '</th>' +
            '<th data-sort="peg">PEG(三口径)' + arrow('peg') + '</th>' +
            '<th data-sort="pe_fwd">前向PE/分位' + arrow('pe_fwd') + '</th>' +
            '<th data-sort="g_pct">增速G/2Y' + arrow('g_pct') + '</th>' +
            '<th data-sort="ind_pct">行业分位' + arrow('ind_pct') + '</th>' +
            `<th data-sort="roe_pct">ROE/净利${rpShort ? '·' + esc(rpShort.slice(-3)) : ''}` + arrow('roe_pct') + '</th>' +
            '<th data-sort="mcap_yi">市值/机构' + arrow('mcap_yi') + '</th>' +
            '<th data-sort="score_total">六维/明细' + arrow('score_total') + '</th>' +
          '</tr></thead>' +
          `<tbody id="tbody">${rowsHtml}</tbody>` +
        '</table>' +
      '</div>' +
      buildCompareDockHtml(state.selectedCodes, derived.rawPool) +
    '</div>'
  );

  if (!state.scCollapsed) {
    renderScatterSvg(container.querySelector('#valScatterBox'), derived, state, tipApi);
  }

  let searchTimer = null;
  const searchEl = container.querySelector('#valSearchInput');
  if (searchEl) {
    searchEl.addEventListener('input', () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.search = searchEl.value;
        onStateChange();
      }, 100);
    });
  }
  const sortSel = container.querySelector('#valSortSelect');
  if (sortSel) {
    sortSel.addEventListener('change', () => {
      state.sortKey = sortSel.value;
      onStateChange();
    });
  }
  container.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const kpiBtn = t.closest('[data-kpi-id]');
    if (kpiBtn) { onOpenKpi(kpiBtn.getAttribute('data-kpi-id')); return; }
    const tierBtn = t.closest('[data-tier-filter]');
    if (tierBtn) {
      const nf = tierBtn.getAttribute('data-tier-filter');
      state.quickFilter = state.quickFilter === nf ? 'all' : nf;
      onStateChange();
      return;
    }
    const scBtn = t.closest('[data-sc-toggle]');
    if (scBtn) {
      const mode = scBtn.getAttribute('data-sc-toggle');
      if (mode === 'color') state.scColorMode = state.scColorMode === 'peg' ? 'ind' : 'peg';
      else if (mode === 'axis') state.scLogAxis = !state.scLogAxis;
      else if (mode === 'collapse') state.scCollapsed = !state.scCollapsed;
      onStateChange();
      return;
    }
    const qfBtn = t.closest('[data-qf]');
    if (qfBtn) { state.quickFilter = qfBtn.getAttribute('data-qf'); onStateChange(); return; }
    if (t.closest('[data-sort-dir]')) { state.sortAsc = !state.sortAsc; onStateChange(); return; }
    const thSort = t.closest('th[data-sort]');
    if (thSort) {
      const k = thSort.getAttribute('data-sort');
      if (state.sortKey === k) state.sortAsc = !state.sortAsc;
      else { state.sortKey = k; state.sortAsc = k === 'peg' || k === 'pe_fwd' || k === 'ind_pct'; }
      onStateChange();
      return;
    }
    const calcBtn = t.closest('[data-calc-code]');
    if (calcBtn) { onOpenCalc(calcBtn.getAttribute('data-calc-code')); return; }
    const unselBtn = t.closest('[data-unsel]');
    if (unselBtn) {
      const c = unselBtn.getAttribute('data-unsel');
      state.selectedCodes = state.selectedCodes.filter((x) => x !== c);
      onStateChange();
      return;
    }
    if (t.closest('[data-clear-sel]')) { state.selectedCodes = []; onStateChange(); }
  });
  container.addEventListener('change', (ev) => {
    const chk = ev.target && ev.target.closest ? ev.target.closest('input[data-sel-code]') : null;
    if (!chk) return;
    const code = chk.getAttribute('data-sel-code');
    if (chk.checked) {
      if (state.selectedCodes.length >= 5) {
        chk.checked = false;
        return;
      }
      if (!state.selectedCodes.includes(code)) state.selectedCodes = state.selectedCodes.concat([code]);
    } else {
      state.selectedCodes = state.selectedCodes.filter((x) => x !== code);
    }
    onStateChange();
  });
}
