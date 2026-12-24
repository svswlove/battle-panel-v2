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
  const ariaLabel = kind === 'mlgrade' ? '主线等级最低档位滑块' : '个股等级最低档位滑块';
  const zeroCls = (hitCount === 0 && totalCount > 0) ? ' is-zero' : '';
  const stopsHtml = steps.map((st, i) => {
    const isCur = i === step.idx, isInc = step.idx === 0 || i >= step.idx;
    return `<button type="button" class="sel-gs-stop${isCur ? ' is-cur' : ''}${isInc ? ' is-inc' : ''}" data-grade-step="${kind}:${i}" title="${esc(`${st.label} · ${st.desc}`)}"><i class="sel-gs-dot"></i><span>${esc(st.label)}</span></button>`;
  }).join('');
  return `<div class="sel-gs" data-gs-box="${kind}">`
    + `<div class="sel-gs-head"><span class="sel-gs-cur" data-gs-desc="${kind}">当前档位：<b>${esc(step.label)}</b> · ${esc(step.desc)}</span>`
    + `<span class="sel-gs-hit${zeroCls}" data-gs-hit="${kind}">命中 <b>${hitCount}</b> / ${totalCount} 只</span></div>`
    + `<div class="sel-gs-track-wrap"><div class="sel-gs-track"><div class="sel-gs-inc" data-gs-inc="${kind}" style="left:${pctLeft}%;width:${100 - pctLeft}%"></div></div>`
    + `<input type="range" class="sel-gs-inp" data-grade-slider="${kind}" min="0" max="${maxIdx}" step="1" value="${step.idx}" aria-label="${ariaLabel}" aria-valuemin="0" aria-valuemax="${maxIdx}" aria-valuenow="${step.idx}" aria-valuetext="${esc(`${step.label} · ${step.desc}`)}"></div>`
    + `<div class="sel-gs-stops">${stopsHtml}</div></div>`;
}

export function syncGradeSliderDom(rootEl, kind, curVal, hitCount, totalCount) {
  if (!rootEl || !rootEl.querySelector) return false;
  const box = rootEl.querySelector(`[data-gs-box="${kind}"]`);
  if (!box) return false;
  const steps = stepsOfKind(kind), step = stepByVal(kind, curVal), maxIdx = steps.length - 1;
  const pctLeft = maxIdx > 0 ? Math.round((step.idx / maxIdx) * 10000) / 100 : 0;
  const descEl = box.querySelector(`[data-gs-desc="${kind}"]`);
  if (descEl) descEl.innerHTML = `当前档位：<b>${esc(step.label)}</b> · ${esc(step.desc)}`;
  const hitEl = box.querySelector(`[data-gs-hit="${kind}"]`);
  if (hitEl) {
    hitEl.className = `sel-gs-hit${hitCount === 0 && totalCount > 0 ? ' is-zero' : ''}`;
    hitEl.innerHTML = `命中 <b>${hitCount}</b> / ${totalCount} 只`;
  }
  const incEl = box.querySelector(`[data-gs-inc="${kind}"]`);
  if (incEl) { incEl.style.left = `${pctLeft}%`; incEl.style.width = `${100 - pctLeft}%`; }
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

const BDR = 'border:var(--border-w) var(--border-style) var(--border-color)';
const TR = 'transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard)';

export const GRADE_SLIDER_CSS = [
  '.sel-gs{display:flex;flex-direction:column;gap:10px;padding:4px 2px 2px}.sel-gs-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:0.74rem}',
  '.sel-gs-cur{color:var(--fg)}.sel-gs-cur b{color:var(--accent-ink,var(--accent));font-size:0.82rem;font-weight:700}.sel-gs-hit{display:inline-flex;align-items:center;gap:4px;padding:2px 10px;border-radius:var(--radius-pill);background:var(--accent-bg);border:1px solid color-mix(in srgb,var(--accent) 36%,transparent);color:var(--accent-ink,var(--accent));font-size:0.7rem;font-variant-numeric:tabular-nums}',
  '.sel-gs-hit.is-zero{background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn-solid) 42%,transparent);color:var(--warn-ink,var(--warn))}',
  '.sel-gs-track-wrap{position:relative;height:28px;display:flex;align-items:center;padding:0 10px}.sel-gs-track{position:relative;width:100%;height:8px;border-radius:var(--radius-pill);background:var(--card3);border:1px solid var(--line-soft);overflow:hidden}',
  '.sel-gs-inc{position:absolute;top:0;bottom:0;border-radius:var(--radius-pill);background:linear-gradient(90deg,var(--accent-solid),var(--up-solid));transition:left var(--fx-fast) var(--ease-standard),width var(--fx-fast) var(--ease-standard)}',
  '.sel-gs-inp{position:absolute;left:0;right:0;top:0;bottom:0;width:100%;height:100%;margin:0;cursor:pointer;accent-color:var(--accent);opacity:.92;background:transparent}',
  `.sel-gs-stops{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:6px}.sel-gs-stop{display:inline-flex;align-items:center;justify-content:center;gap:5px;height:26px;padding:0 8px;border-radius:var(--radius-pill);${BDR};background:var(--card2);color:var(--dim);font-family:inherit;font-size:0.7rem;cursor:pointer;${TR}}`,
  '.sel-gs-stop:hover{color:var(--fg-strong);border-color:color-mix(in srgb,var(--accent) 48%,var(--border-color))}.sel-gs-stop.is-inc{background:color-mix(in srgb,var(--accent-bg) 65%,var(--card));color:var(--fg);border-color:color-mix(in srgb,var(--accent) 34%,var(--border-color))}',
  '.sel-gs-stop.is-cur{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:var(--accent);font-weight:700}.sel-gs-dot{width:6px;height:6px;border-radius:50%;background:var(--line);flex:0 0 auto}.sel-gs-stop.is-inc .sel-gs-dot{background:var(--accent-solid)}.sel-gs-stop.is-cur .sel-gs-dot{background:var(--up-solid)}',
  'html[data-userfx="off"] .sel-gs-inc,html[data-userfx="off"] .sel-gs-stop{transition:none}@media (prefers-reduced-motion: reduce){.sel-gs-inc,.sel-gs-stop{transition:none}}',
].join('\n');
