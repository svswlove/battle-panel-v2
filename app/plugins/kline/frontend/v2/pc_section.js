/**
 * K线 v2 · 体检抽屉内「纯量价完美图 & 历史金标孪生」折叠卡（纯 ESM，零裸色值，404 静默隐藏）。
 */
import { isStockCode } from './store.js?v=0.9.72';

const STYLE_ID = 'klv2-pc-sec-css', SCOPE_PC = 'pc_drawer';
const RULER_ORDER = Object.freeze([['B1', 'B1'], ['B2', 'B2'], ['B3', 'B3'], ['BRICK', '砖型图'], ['NEEDLE', '单针']]);
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ESC_MAP[c]);

const PC_SEC_CSS = `
.klv2-pc-card{display:flex;flex-direction:column;gap:7px;padding:9px 10px;border-radius:var(--r-base-md);border:1px solid var(--line-soft);background:var(--card2)}
.klv2-pc-card.is-s{border-color:color-mix(in srgb,var(--warn-solid) 55%,var(--line));box-shadow:inset 3px 0 0 var(--warn-solid)} .klv2-pc-card.is-a{border-color:color-mix(in srgb,var(--accent-solid) 48%,var(--line))}
.klv2-pc-hd{width:100%;display:flex;align-items:center;justify-content:space-between;gap:6px;padding:0;border:0;background:transparent;color:var(--fg-strong);font-size:0.72rem;font-weight:600;cursor:pointer;text-align:left}
.klv2-pc-hd:hover{color:var(--accent-ink)} .klv2-pc-hd-l{display:inline-flex;align-items:center;gap:6px;min-width:0}
.klv2-pc-stamp{display:inline-flex;align-items:center;padding:1px 6px;border-radius:var(--r-base-sm);font-size:0.64rem;font-weight:700;font-family:var(--font-num);border:1px solid transparent;white-space:nowrap}
.klv2-pc-stamp.is-s{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn-solid) 58%,transparent)}
.klv2-pc-stamp.is-a{background:transparent;color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent-solid) 48%,transparent);font-weight:600}
.klv2-pc-stamp.is-n{background:var(--card);color:var(--dim);border-color:var(--line-soft);font-weight:500}
.klv2-pc-body{display:flex;flex-direction:column;gap:8px;padding-top:4px;border-top:1px solid var(--line-soft)} .klv2-pc-body[hidden]{display:none}
.klv2-pc-sub{font-size:0.66rem;color:var(--dim);font-weight:600} .klv2-pc-chips{display:flex;flex-wrap:wrap;gap:4px}
.klv2-pc-row{display:flex;align-items:center;gap:6px;font-size:0.68rem} .klv2-pc-lab{flex:0 0 64px;color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.klv2-pc-row.is-act .klv2-pc-lab{color:var(--fg-strong);font-weight:600}
.klv2-pc-track{flex:1 1 auto;height:5px;border-radius:var(--r-base-pill);background:var(--card);border:1px solid var(--line-soft);overflow:hidden}
.klv2-pc-fill{display:block;height:100%;border-radius:var(--r-base-pill);background:var(--dim)}
.klv2-pc-row.is-act .klv2-pc-fill{background:var(--accent)} .klv2-pc-row.is-hi .klv2-pc-fill{background:var(--warn-solid)}
.klv2-pc-num{flex:0 0 36px;text-align:right;font-family:var(--font-num);color:var(--fg)}
.klv2-pc-twin{width:100%;display:flex;align-items:center;justify-content:space-between;gap:6px;padding:5px 7px;border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card);color:var(--fg);font-size:0.68rem;cursor:pointer;text-align:left}
.klv2-pc-twin:hover{border-color:var(--accent);background:var(--accent-bg)} .klv2-pc-twin-meta{font-size:0.63rem;color:var(--dim);font-family:var(--font-mono)}
`;

let disabledBy404 = false;

export function buildPcViewModel(code, res) {
  if (!res?.available || !res.row || typeof res.row !== 'object') return null;
  const r = res.row, rulersRaw = (r.rulers && typeof r.rulers === 'object') ? r.rulers : {};
  const bestStrat = String(r.best_strategy || '').trim(), rawBest = Number(r.best_score || 0);
  const bestScore = Number.isFinite(rawBest) ? rawBest : 0, tier = bestScore >= 85 ? 's' : (bestScore >= 75 ? 'a' : 'n');
  const rulers = RULER_ORDER.map(([key, label]) => {
    const ru = rulersRaw[key] || {}, sc = Number(ru.score || 0);
    return { key, label, active: !!ru.active, score: Number.isFinite(sc) ? sc : 0, proto: String(ru.sub_prototype || ''), twins: Array.isArray(ru.twins_top3) ? ru.twins_top3 : [] };
  });
  const bestRu = rulers.find((x) => x.key === bestStrat) || rulers[0];
  const dimsObj = (r.dims_5d && typeof r.dims_5d === 'object') ? r.dims_5d : {};
  return {
    code: String(code || r.code6 || '').trim().toUpperCase(), asof: String(res.asof || r.asof || ''),
    bestStrat, bestScore, tier, proto: bestRu ? bestRu.proto : '', rulers,
    dims: Object.keys(dimsObj).map((k) => ({ label: k, val: Math.max(0, Math.min(100, Number(dimsObj[k] || 0))) })),
    twins: bestRu ? bestRu.twins.slice(0, 3) : [],
    rVol1d: r.r_vol_1d != null && Number.isFinite(Number(r.r_vol_1d)) ? Number(r.r_vol_1d) : null,
    resTags: Array.isArray(r.resonance_tags) ? r.resonance_tags : [],
    dirtyFlags: Array.isArray(r.dirty_flags) ? r.dirty_flags : [],
    b1Date: String(r.confirmed_b1_date || ''), b2Date: String(r.anchor_b2_date || ''),
  };
}

function renderPcCard(doc, containerEl, m) {
  let open = m.bestScore >= 75;
  const stampPrefix = m.tier === 's' ? '✦ 完美图 ' : (m.tier === 'a' ? '◇ 准完美 ' : '匹配度 ');
  const tag = (cls, txt) => `<span class="klv2-tag ${cls}">${esc(txt)}</span>`;
  const barRow = (cls, lab, pct, numTxt, title = '') => `<div class="${cls}"${title ? ` title="${esc(title)}"` : ''}><span class="klv2-pc-lab">${esc(lab)}</span><div class="klv2-pc-track"><i class="klv2-pc-fill" style="width:${Math.max(0, Math.min(100, pct)).toFixed(0)}%"></i></div><span class="klv2-pc-num">${esc(numTxt)}</span></div>`;

  const chips = [
    m.bestStrat ? tag('good', m.bestStrat + (m.proto ? ` · ${m.proto}` : '')) : '',
    m.rVol1d != null ? tag('mut', `较昨量 ${m.rVol1d.toFixed(2)}x`) : '',
    ...m.resTags.map((t) => tag('warn', t)), ...m.dirtyFlags.map((d) => tag('bad', d)),
    m.b1Date ? tag('mut', `确认B1 ${m.b1Date}`) : '', m.b2Date ? tag('mut', `锚点B2 ${m.b2Date}`) : '',
  ].filter(Boolean).join('');
  const rulersHtml = m.rulers.map((ru) => barRow(`klv2-pc-row${ru.active ? ' is-act' : ''}${ru.active && ru.score >= 85 ? ' is-hi' : ''}`, ru.label + (ru.active ? ' ●' : ''), ru.score, `${ru.score.toFixed(1)}%`, ru.proto ? `${ru.label} · ${ru.proto}` : '')).join('');
  const dimsHtml = m.dims.length ? `<div class="klv2-pc-sub">五维纯量价美学</div>${m.dims.map((d) => barRow('klv2-pc-row is-act', d.label, d.val, d.val.toFixed(0))).join('')}` : '';
  const twinsHtml = m.twins.length ? `<div class="klv2-pc-sub">Top-3 历史金标孪生（点击看 K 线）</div>${m.twins.map((tw) => `<button type="button" class="klv2-pc-twin" data-pc-code="${esc(tw.code6 || '')}" data-pc-name="${esc(tw.name || tw.code6 || '')}"><span><div>${esc(`${tw.name || tw.code6} ${tw.code6 || ''}`)}</div><div class="klv2-pc-twin-meta">${esc((tw.anchor_date || '') + (tw.sub_prototype ? ` · ${tw.sub_prototype}` : ''))}</div></span>${tag('good', `sim ${(Number(tw.sim || 0) * 100).toFixed(0)}%`)}</button>`).join('')}` : '';

  containerEl.innerHTML = `<div class="klv2-pc-card is-${m.tier}">`
    + `<button type="button" class="klv2-pc-hd" aria-expanded="${open ? 'true' : 'false'}"><span class="klv2-pc-hd-l"><span>纯量价完美图</span><span class="klv2-pc-stamp is-${m.tier}">${esc(stampPrefix + m.bestScore.toFixed(1) + '%')}</span></span><span class="klv2-rk" data-pc-arr="1">${open ? '收起 ▾' : '展开 ▸'}</span></button>`
    + `<div class="klv2-pc-body"${open ? '' : ' hidden'}><div class="klv2-pc-chips">${chips}</div><div class="klv2-pc-sub">5 策略尺子形态匹配度（独立尺子）</div>${rulersHtml}${dimsHtml}${twinsHtml}</div></div>`;

  const hd = containerEl.querySelector('.klv2-pc-hd'), body = containerEl.querySelector('.klv2-pc-body'), arr = containerEl.querySelector('[data-pc-arr]');
  if (hd && body) hd.onclick = (ev) => { ev?.stopPropagation?.(); open = !open; body.hidden = !open; hd.setAttribute('aria-expanded', open ? 'true' : 'false'); if (arr) arr.textContent = open ? '收起 ▾' : '展开 ▸'; };
  containerEl.querySelectorAll('.klv2-pc-twin').forEach((btn) => {
    btn.onclick = (ev) => {
      ev?.stopPropagation?.();
      const c6 = btn.dataset.pcCode;
      if (c6 && typeof CustomEvent === 'function') doc.dispatchEvent(new CustomEvent('panel:open-kline', { detail: { code: c6, name: btn.dataset.pcName || c6 }, bubbles: true, cancelable: true }));
    };
  });
}

export function mountPcSection(containerEl, store, dataCache) {
  const doc = containerEl?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  if (!doc || !containerEl) return { load: () => Promise.resolve(null), clear: () => {}, unmount: () => {} };
  if (doc.head && !doc.getElementById(STYLE_ID)) { const s = doc.createElement('style'); s.id = STYLE_ID; s.textContent = PC_SEC_CSS; doc.head.appendChild(s); }
  let seq = 0, lastCode = '', unmounted = false;
  const clear = () => { lastCode = ''; containerEl.hidden = true; containerEl.textContent = ''; };

  function load(code, opts) {
    const c = String(code || '').trim().toUpperCase(), force = !!(opts && opts.force);
    if (unmounted || disabledBy404 || !c || !isStockCode(c) || typeof dataCache?.getPerfectChart !== 'function') { clear(); return Promise.resolve(null); }
    if (!force && lastCode === c && containerEl.querySelector('.klv2-pc-card')) return Promise.resolve(null);
    const my = ++seq;
    return dataCache.getPerfectChart(c, { force, scope: SCOPE_PC })
      .then((res) => {
        if (unmounted || my !== seq) return null;
        const m = buildPcViewModel(c, res);
        if (!m) { clear(); return null; }
        lastCode = c; containerEl.hidden = false; renderPcCard(doc, containerEl, m); return m;
      })
      .catch((err) => { if (err && Number(err.status) === 404) disabledBy404 = true; if (!unmounted && my === seq) clear(); return null; });
  }

  return { load, clear, unmount() { unmounted = true; seq += 1; clear(); dataCache?.abortScope?.(SCOPE_PC); } };
}
