// 选股卡 · 主线等级与个股等级独立分段滑块/进度条（向右包含更高等级，兼容鼠标/触屏拖动与键盘左右键）
import { esc } from '/web/shared/format.js';

export const ML_RANK = { C: 1, B: 2, A: 3, S: 4 };
export const STK_RANK = { D: 1, C: 2, B: 3, A: 4, S: 5 };

export const ML_SLIDER_STEPS = [
  { idx: 0, val: '', label: '不限', inc: [], desc: '包含全部标的（不限主线等级）' },
  { idx: 1, val: 'C', label: '≥C', inc: ['C', 'B', 'A', 'S'], desc: '包含 C / B / A / S 级主线标的' },
  { idx: 2, val: 'B', label: '≥B', inc: ['B', 'A', 'S'], desc: '包含 B / A / S 级主线（自动剔除 C 走坏）' },
  { idx: 3, val: 'A', label: '≥A', inc: ['A', 'S'], desc: '包含 A / S 级核心活跃主线' },
  { idx: 4, val: 'S', label: '≥S', inc: ['S'], desc: '仅看 S 级最强主升主线' },
];

export const STK_SLIDER_STEPS = [
  { idx: 0, val: '', label: '不限', inc: [], desc: '包含全部标的（不限个股评分等级）' },
  { idx: 1, val: 'D', label: '≥D', inc: ['D', 'C', 'B', 'A', 'S'], desc: '包含 D / C / B / A / S 级已评分个股' },
  { idx: 2, val: 'C', label: '≥C', inc: ['C', 'B', 'A', 'S'], desc: '包含 C / B / A / S 级个股' },
  { idx: 3, val: 'B', label: '≥B', inc: ['B', 'A', 'S'], desc: '包含 B / A / S 级中等及以上个股' },
  { idx: 4, val: 'A', label: '≥A', inc: ['A', 'S'], desc: '包含 A / S 级高分优质个股' },
  { idx: 5, val: 'S', label: '≥S', inc: ['S'], desc: '仅看 S 级顶尖高分个股' },
];

export const stepsOfKind = (kind) => (kind === 'mlgrade' ? ML_SLIDER_STEPS : STK_SLIDER_STEPS);
export const stepByVal = (kind, val) => {
  const steps = stepsOfKind(kind), s = String(val || '').toUpperCase();
  return steps.find((x) => x.val === s) || steps[0];
};
export const stepByIdx = (kind, idx) => {
  const steps = stepsOfKind(kind), n = Math.max(0, Math.min(steps.length - 1, Number(idx) || 0));
  return steps[n] || steps[0];
};

function minGradeFromList(arr, rankMap) {
  if (!Array.isArray(arr) || !arr.length) return '';
  let best = '', minR = 99;
  for (const raw of arr) {
    const g = String(raw || '').toUpperCase(), r = rankMap[g];
    if (r && r < minR) { minR = r; best = g; }
  }
  return best;
}

export function normMlMinGrade(rawMin, rawMlGrades, rawMlNoC, legacyMainline) {
  if (typeof rawMin === 'string') {
    const up = rawMin.trim().toUpperCase();
    if (up === '' || ML_RANK[up]) return up;
  }
  const fromArr = minGradeFromList(rawMlGrades, ML_RANK);
  if (fromArr) return fromArr;
  if (rawMlNoC === true || legacyMainline === 'noc') return 'B';
  if (legacyMainline === 'sa') return 'A';
  return '';
}

export function normStkMinGrade(rawMin, rawGrades, rawGradeFilter) {
  if (typeof rawMin === 'string') {
    const up = rawMin.trim().toUpperCase();
    if (up === '' || STK_RANK[up]) return up;
  }
  const fromArr = minGradeFromList(rawGrades, STK_RANK);
  if (fromArr) return fromArr;
  if (typeof rawGradeFilter === 'string') {
    const up = rawGradeFilter.trim().toUpperCase();
    if (STK_RANK[up]) return up;
  }
  return '';
}

export const gradePillSummary = (minVal) => (minVal ? `≥${minVal}` : '不限');

export function gradeBtnSummary(mlMin, stkMin) {
  const parts = [];
  if (mlMin) parts.push(`主线≥${String(mlMin).toUpperCase()}`);
  if (stkMin) parts.push(`个股≥${String(stkMin).toUpperCase()}`);
  return parts.join(' · ');
}

export function rowMlGradeOf(r) {
  const ml = r && r.mainline;
  if (!ml || typeof ml !== 'object') return '';
  const g = String(ml.g || ml.grade || '').toUpperCase();
  if (ML_RANK[g]) return g;
  return ml.c ? 'C' : '';
}

export function passMlGrade(r, minVal) {
  if (!minVal) return true;
  const need = ML_RANK[String(minVal).toUpperCase()];
  if (!need) return true;
  return (ML_RANK[rowMlGradeOf(r)] || 0) >= need;
}

export function passStkGrade(grade, minVal) {
  if (!minVal) return true;
  const need = STK_RANK[String(minVal).toUpperCase()];
  if (!need) return true;
  return (STK_RANK[String(grade || '').toUpperCase()] || 0) >= need;
}

export function stepSliderIndex(kind, curVal, key) {
  const steps = stepsOfKind(kind), cur = stepByVal(kind, curVal);
  let nextIdx = cur.idx;
  if (key === 'ArrowRight' || key === 'ArrowUp') nextIdx = Math.min(steps.length - 1, cur.idx + 1);
  else if (key === 'ArrowLeft' || key === 'ArrowDown') nextIdx = Math.max(0, cur.idx - 1);
  else if (key === 'Home') nextIdx = 0;
  else if (key === 'End') nextIdx = steps.length - 1;
  else return null;
  return nextIdx === cur.idx ? null : steps[nextIdx].val;
}

export function renderGradeSliderHtml(kind, curVal, hitCount, totalCount) {
  const steps = stepsOfKind(kind), step = stepByVal(kind, curVal), maxIdx = steps.length - 1;
  const pctLeft = maxIdx > 0 ? Math.round((step.idx / maxIdx) * 10000) / 100 : 0;
  const isMl = kind === 'mlgrade';
  const titleText = isMl ? '主线/板块等级' : '个股等级';
  const ariaLabel = isMl ? '主线或板块等级最低档位滑块' : '个股等级最低档位滑块';
  const stopsHtml = steps.map((st, i) => {
    const isCur = i === step.idx, isInc = step.idx === 0 || i >= step.idx;
    return `<button type="button" class="sel-gs-stop${isCur ? ' is-cur' : ''}${isInc ? ' is-inc' : ''}" data-grade-step="${kind}:${i}" title="${esc(`${st.label} · ${st.desc}`)}"><i class="sel-gs-dot"></i><span>${esc(st.label)}</span></button>`;
  }).join('');
  return `<div class="sel-gs" data-gs-box="${kind}">`
    + `<div class="sel-gs-head"><span class="sel-gs-lbl">${esc(titleText)}</span>`
    + `<span class="sel-gs-cur" data-gs-desc="${kind}"><b>${esc(step.label)}</b></span>`
    + (hitCount != null && totalCount != null
      ? `<span class="sel-gs-hit${hitCount === 0 && totalCount > 0 ? ' is-zero' : ''}" data-gs-hit="${kind}">命中 <b>${hitCount}</b> / ${totalCount} 只</span>`
      : '')
    + `</div>`
    + `<div class="sel-gs-track-wrap"><div class="sel-gs-track"><div class="sel-gs-inc" data-gs-inc="${kind}" style="transform:scaleX(${((100 - pctLeft) / 100).toFixed(4)})"></div></div>`
    + `<input type="range" class="sel-gs-inp" data-grade-slider="${kind}" min="0" max="${maxIdx}" step="1" value="${step.idx}" aria-label="${ariaLabel}" aria-valuemin="0" aria-valuemax="${maxIdx}" aria-valuenow="${step.idx}" aria-valuetext="${esc(`${step.label} · ${step.desc}`)}"></div>`
    + `<div class="sel-gs-stops">${stopsHtml}</div></div>`;
}

export function renderDualGradePopoverHtml(mlVal, stkVal, combHit, combTotal) {
  const zeroCls = (combHit === 0 && combTotal > 0) ? ' is-zero' : '';
  return `<div class="sel-gp-hd"><b class="sel-gp-title">等级筛选</b>`
    + `<span class="sel-gs-hit${zeroCls}" data-gs-hit="combo">命中 <b>${combHit}</b> / ${combTotal} 只</span>`
    + `<button type="button" class="sel-mini sel-gp-x" data-act="panel-close" aria-label="关闭等级筛选" title="关闭 (Esc)">×</button></div>`
    + `<div class="sel-gp-body">`
    + renderGradeSliderHtml('mlgrade', mlVal)
    + `<div class="sel-gp-sep" aria-hidden="true"></div>`
    + renderGradeSliderHtml('stkgrade', stkVal)
    + `</div>`;
}

export function syncGradeSliderDom(rootEl, kind, curVal, hitCount, totalCount) {
  if (!rootEl || !rootEl.querySelector) return false;
  const box = rootEl.querySelector(`[data-gs-box="${kind}"]`);
  if (!box) return false;
  const steps = stepsOfKind(kind), step = stepByVal(kind, curVal), maxIdx = steps.length - 1;
  const pctLeft = maxIdx > 0 ? Math.round((step.idx / maxIdx) * 10000) / 100 : 0;
  const descEl = box.querySelector(`[data-gs-desc="${kind}"]`);
  if (descEl) descEl.innerHTML = `<b>${esc(step.label)}</b>`;
  const hitEl = box.querySelector(`[data-gs-hit="${kind}"]`);
  if (hitEl && hitCount != null && totalCount != null) {
    hitEl.className = `sel-gs-hit${hitCount === 0 && totalCount > 0 ? ' is-zero' : ''}`;
    hitEl.innerHTML = `命中 <b>${hitCount}</b> / ${totalCount} 只`;
  }
  const incEl = box.querySelector(`[data-gs-inc="${kind}"]`);
  if (incEl) incEl.style.transform = `scaleX(${((100 - pctLeft) / 100).toFixed(4)})`;
  const inp = box.querySelector(`[data-grade-slider="${kind}"]`);
  if (inp) {
    if (String(inp.value) !== String(step.idx)) inp.value = String(step.idx);
    inp.setAttribute('aria-valuenow', String(step.idx));
    inp.setAttribute('aria-valuetext', `${step.label} · ${step.desc}`);
  }
  box.querySelectorAll('[data-grade-step]').forEach((btn, idx) => {
    btn.classList.toggle('is-cur', idx === step.idx);
    btn.classList.toggle('is-inc', step.idx === 0 || idx >= step.idx);
  });
  return true;
}

export function syncDualGradePopoverDom(rootEl, mlVal, stkVal, combHit, combTotal) {
  if (!rootEl || !rootEl.querySelector) return false;
  const ok1 = syncGradeSliderDom(rootEl, 'mlgrade', mlVal);
  const ok2 = syncGradeSliderDom(rootEl, 'stkgrade', stkVal);
  const hitEl = rootEl.querySelector('[data-gs-hit="combo"]');
  if (hitEl) {
    hitEl.className = `sel-gs-hit${combHit === 0 && combTotal > 0 ? ' is-zero' : ''}`;
    hitEl.innerHTML = `命中 <b>${combHit}</b> / ${combTotal} 只`;
  }
  return ok1 || ok2;
}

const BDR = 'border:var(--border-w) var(--border-style) var(--border-color)';
const TR = 'transition:background var(--fx-fast) var(--ease-out),color var(--fx-fast) var(--ease-out),border-color var(--fx-fast) var(--ease-out)';

export const GRADE_SLIDER_CSS = [
  `.sel-grade-pop{position:absolute;top:0;left:0;z-index:var(--z-search,90);width:360px;max-width:min(380px,calc(100vw - 24px));padding:10px 12px;border-radius:var(--radius-md);background:var(--surface-glass,var(--card));backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);border:var(--border-w) var(--border-style) color-mix(in srgb,var(--accent) 32%,var(--border,var(--border-color)));box-shadow:var(--shadow-pop);display:flex;flex-direction:column;gap:8px;color:var(--fg);font-size:0.74rem;animation:selPanelIn var(--fx-fast) var(--ease-out)}`,
  '.sel-grade-pop[hidden]{display:none !important}',
  '.sel-gp-hd{display:flex;align-items:center;gap:8px;padding-bottom:6px;border-bottom:1px solid var(--line-soft)}',
  '.sel-gp-title{color:var(--fg-strong);font-size:0.78rem;font-weight:700}',
  '.sel-gp-x{margin-left:auto;min-width:22px;height:22px;padding:0;justify-content:center;font-size:0.86rem;line-height:1}',
  '.sel-gp-body{display:flex;flex-direction:column;gap:8px}.sel-gp-sep{height:1px;background:var(--line-soft)}',
  '.sel-gs{display:flex;flex-direction:column;gap:6px}.sel-gs-head{display:flex;align-items:center;gap:6px;font-size:0.72rem}',
  '.sel-gs-lbl{color:var(--fg-strong);font-weight:600;white-space:nowrap}',
  '.sel-gs-cur{color:var(--accent-ink,var(--accent));font-size:0.72rem;font-weight:700}.sel-gs-cur b{font-weight:700}',
  '.sel-gs-hit{display:inline-flex;align-items:center;gap:3px;padding:1px 8px;border-radius:var(--radius-pill);background:var(--accent-bg);border:1px solid color-mix(in srgb,var(--accent) 36%,transparent);color:var(--accent-ink,var(--accent));font-size:0.68rem;font-variant-numeric:tabular-nums;white-space:nowrap}',
  '.sel-gs-hit.is-zero{background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn-solid) 42%,transparent);color:var(--warn-ink,var(--warn))}',
  '.sel-gs-track-wrap{position:relative;height:24px;display:flex;align-items:center;padding:0 6px}.sel-gs-track{position:relative;width:100%;height:6px;border-radius:var(--radius-pill);background:var(--card3);border:1px solid var(--line-soft);overflow:hidden}',
  '.sel-gs-inc{position:absolute;left:0;top:0;bottom:0;width:100%;border-radius:var(--radius-pill);background:linear-gradient(90deg,var(--accent-solid),var(--up-solid));transform-origin:right center;transition:transform var(--fx-fast) var(--ease-out)}',
  '.sel-gs-inp{position:absolute;left:0;right:0;top:0;bottom:0;width:100%;height:100%;margin:0;cursor:pointer;accent-color:var(--accent);opacity:.95;background:transparent}',
  `.sel-gs-stops{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:4px}.sel-gs-stop{display:inline-flex;align-items:center;justify-content:center;gap:3px;height:22px;padding:0 4px;border-radius:var(--radius-pill);${BDR};background:var(--card2);color:var(--dim);font-family:inherit;font-size:0.66rem;cursor:pointer;white-space:nowrap;${TR}}`,
  '.sel-gs-stop:hover{color:var(--fg-strong);border-color:color-mix(in srgb,var(--accent) 48%,var(--border-color))}.sel-gs-stop.is-inc{background:color-mix(in srgb,var(--accent-bg) 65%,var(--card));color:var(--fg);border-color:color-mix(in srgb,var(--accent) 34%,var(--border-color))}',
  '.sel-gs-stop.is-cur{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:var(--accent);font-weight:700}.sel-gs-dot{width:5px;height:5px;border-radius:50%;background:var(--line);flex:0 0 auto}.sel-gs-stop.is-inc .sel-gs-dot{background:var(--accent-solid)}.sel-gs-stop.is-cur .sel-gs-dot{background:var(--up-solid)}',
  '@supports (position-area: block-end){[data-sel-anchor="filter"]{anchor-name:--sel-filter-anchor}.sel-grade-pop[data-css-anchored="1"]{position-anchor:--sel-filter-anchor;inset:auto;margin:0;margin-block:6px;position-area:block-end span-inline-end;position-try-fallbacks:flip-block,flip-inline,flip-block flip-inline}.sel-grade-pop[data-css-anchored="1"][data-pop-kind="poolview"]{position-area:block-end span-inline-start}}',
  'html[data-userfx="off"] .sel-grade-pop{animation:none}html[data-userfx="off"] .sel-grade-pop button,html[data-userfx="off"] .sel-gp-x,html[data-userfx="off"] .sel-gs-inp,html[data-userfx="off"] .sel-gs-inc,html[data-userfx="off"] .sel-gs-stop{transition:none}@media (prefers-reduced-motion: reduce){.sel-grade-pop{animation:none}.sel-grade-pop button,.sel-gp-x,.sel-gs-inp,.sel-gs-inc,.sel-gs-stop{transition:none}}',
].join('\n');
