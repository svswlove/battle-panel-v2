/**
 * K线 v2 · 体检抽屉内「纯量价完美图 & 历史金标孪生」折叠卡（纯 ESM，零裸色值，404 静默隐藏）。
 * 只读消费 GET /api/p/perfect_chart/detail?code=<code6>，与 v6 评分独立展示，形态数值称「形态匹配度」。
 */

import { isStockCode } from './store.js?v=0.9.72';

const STYLE_ID = 'klv2-pc-sec-css';
const SCOPE_PC = 'pc_drawer';
const RULER_ORDER = Object.freeze([
  ['B1', 'B1'], ['B2', 'B2'], ['B3', 'B3'], ['BRICK', '砖型图'], ['NEEDLE', '单针'],
]);

const PC_SEC_CSS = `
.klv2-pc-card{display:flex;flex-direction:column;gap:7px;padding:9px 10px;border-radius:var(--r-base-md);border:1px solid var(--line-soft);background:var(--card2)}
.klv2-pc-card.is-s{border-color:color-mix(in srgb,var(--warn-solid) 55%,var(--line));box-shadow:inset 3px 0 0 var(--warn-solid)}
.klv2-pc-card.is-a{border-color:color-mix(in srgb,var(--accent-solid) 48%,var(--line))}
.klv2-pc-hd{width:100%;display:flex;align-items:center;justify-content:space-between;gap:6px;padding:0;border:0;background:transparent;color:var(--fg-strong);font-size:0.72rem;font-weight:600;cursor:pointer;text-align:left}
.klv2-pc-hd:hover{color:var(--accent-ink)}
.klv2-pc-hd-l{display:inline-flex;align-items:center;gap:6px;min-width:0}
.klv2-pc-stamp{display:inline-flex;align-items:center;padding:1px 6px;border-radius:var(--r-base-sm);font-size:0.64rem;font-weight:700;font-family:var(--font-num);border:1px solid transparent;white-space:nowrap}
.klv2-pc-stamp.is-s{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn-solid) 58%,transparent)}
.klv2-pc-stamp.is-a{background:transparent;color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent-solid) 48%,transparent);font-weight:600}
.klv2-pc-stamp.is-n{background:var(--card);color:var(--dim);border-color:var(--line-soft);font-weight:500}
.klv2-pc-body{display:flex;flex-direction:column;gap:8px;padding-top:4px;border-top:1px solid var(--line-soft)}
.klv2-pc-body[hidden]{display:none}
.klv2-pc-sub{font-size:0.66rem;color:var(--dim);font-weight:600}
.klv2-pc-chips{display:flex;flex-wrap:wrap;gap:4px}
.klv2-pc-row{display:flex;align-items:center;gap:6px;font-size:0.68rem}
.klv2-pc-lab{flex:0 0 64px;color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.klv2-pc-row.is-act .klv2-pc-lab{color:var(--fg-strong);font-weight:600}
.klv2-pc-track{flex:1 1 auto;height:5px;border-radius:var(--r-base-pill);background:var(--card);border:1px solid var(--line-soft);overflow:hidden}
.klv2-pc-fill{display:block;height:100%;border-radius:var(--r-base-pill);background:var(--dim)}
.klv2-pc-row.is-act .klv2-pc-fill{background:var(--accent)}
.klv2-pc-row.is-hi .klv2-pc-fill{background:var(--warn-solid)}
.klv2-pc-num{flex:0 0 36px;text-align:right;font-family:var(--font-num);color:var(--fg)}
.klv2-pc-twin{width:100%;display:flex;align-items:center;justify-content:space-between;gap:6px;padding:5px 7px;border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card);color:var(--fg);font-size:0.68rem;cursor:pointer;text-align:left}
.klv2-pc-twin:hover{border-color:var(--accent);background:var(--accent-bg)}
.klv2-pc-twin-meta{font-size:0.63rem;color:var(--dim);font-family:var(--font-mono)}
`;

let disabledBy404 = false;

function injectCss(doc) {
  if (!doc || !doc.head || doc.getElementById(STYLE_ID)) return;
  const s = doc.createElement('style');
  s.id = STYLE_ID;
  s.textContent = PC_SEC_CSS;
  doc.head.appendChild(s);
}

function addEl(doc, parent, tag, cls, text) {
  const el = doc.createElement(tag);
  if (cls) el.className = cls;
  if (text != null) el.textContent = String(text);
  parent.appendChild(el);
  return el;
}

export function buildPcViewModel(code, res) {
  if (!res || !res.available || !res.row || typeof res.row !== 'object') return null;
  const r = res.row;
  const rulersRaw = (r.rulers && typeof r.rulers === 'object') ? r.rulers : {};
  const bestStrat = String(r.best_strategy || '').trim();
  const bestScore = Number(r.best_score || 0);
  const tier = bestScore >= 85 ? 's' : (bestScore >= 75 ? 'a' : 'n');
  const rulers = RULER_ORDER.map(([key, label]) => {
    const ru = rulersRaw[key] || {};
    const sc = Number(ru.score || 0);
    return {
      key,
      label,
      active: !!ru.active,
      score: Number.isFinite(sc) ? sc : 0,
      proto: String(ru.sub_prototype || ''),
      twins: Array.isArray(ru.twins_top3) ? ru.twins_top3 : [],
    };
  });
  const bestRu = rulers.find((x) => x.key === bestStrat) || rulers[0];
  const dimsObj = (r.dims_5d && typeof r.dims_5d === 'object') ? r.dims_5d : {};
  const dims = Object.keys(dimsObj).map((k) => ({ label: k, val: Math.max(0, Math.min(100, Number(dimsObj[k] || 0))) }));
  return {
    code: String(code || r.code6 || '').trim().toUpperCase(),
    asof: String(res.asof || r.asof || ''),
    bestStrat,
    bestScore: Number.isFinite(bestScore) ? bestScore : 0,
    tier,
    proto: bestRu ? bestRu.proto : '',
    rulers,
    dims,
    twins: bestRu ? bestRu.twins.slice(0, 3) : [],
    rVol1d: r.r_vol_1d != null && Number.isFinite(Number(r.r_vol_1d)) ? Number(r.r_vol_1d) : null,
    resTags: Array.isArray(r.resonance_tags) ? r.resonance_tags : [],
    dirtyFlags: Array.isArray(r.dirty_flags) ? r.dirty_flags : [],
    b1Date: String(r.confirmed_b1_date || ''),
    b2Date: String(r.anchor_b2_date || ''),
  };
}

function renderPcCard(doc, containerEl, m) {
  containerEl.textContent = '';
  const card = addEl(doc, containerEl, 'div', 'klv2-pc-card is-' + m.tier);
  const hd = addEl(doc, card, 'button', 'klv2-pc-hd');
  hd.type = 'button';
  const hdL = addEl(doc, hd, 'span', 'klv2-pc-hd-l');
  addEl(doc, hdL, 'span', '', '纯量价完美图');
  const stampTxt = m.tier === 's'
    ? ('✦ 完美图 ' + m.bestScore.toFixed(1) + '%')
    : (m.tier === 'a' ? ('◇ 准完美 ' + m.bestScore.toFixed(1) + '%') : ('匹配度 ' + m.bestScore.toFixed(1) + '%'));
  addEl(doc, hdL, 'span', 'klv2-pc-stamp is-' + m.tier, stampTxt);
  const arrow = addEl(doc, hd, 'span', 'klv2-rk', '');

  const body = addEl(doc, card, 'div', 'klv2-pc-body');
  let open = m.bestScore >= 75;
  const sync = () => {
    body.hidden = !open;
    hd.setAttribute('aria-expanded', open ? 'true' : 'false');
    arrow.textContent = open ? '收起 ▾' : '展开 ▸';
  };
  sync();
  hd.onclick = (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); open = !open; sync(); };

  const chips = addEl(doc, body, 'div', 'klv2-pc-chips');
  if (m.bestStrat) addEl(doc, chips, 'span', 'klv2-tag good', m.bestStrat + (m.proto ? ' · ' + m.proto : ''));
  if (m.rVol1d != null) addEl(doc, chips, 'span', 'klv2-tag mut', '较昨量 ' + m.rVol1d.toFixed(2) + 'x');
  m.resTags.forEach((t) => addEl(doc, chips, 'span', 'klv2-tag warn', t));
  m.dirtyFlags.forEach((d) => addEl(doc, chips, 'span', 'klv2-tag bad', d));
  if (m.b1Date) addEl(doc, chips, 'span', 'klv2-tag mut', '确认B1 ' + m.b1Date);
  if (m.b2Date) addEl(doc, chips, 'span', 'klv2-tag mut', '锚点B2 ' + m.b2Date);

  addEl(doc, body, 'div', 'klv2-pc-sub', '5 策略尺子形态匹配度（独立尺子）');
  m.rulers.forEach((ru) => {
    const cls = 'klv2-pc-row' + (ru.active ? ' is-act' : '') + (ru.active && ru.score >= 85 ? ' is-hi' : '');
    const row = addEl(doc, body, 'div', cls);
    if (ru.proto) row.title = ru.label + ' · ' + ru.proto;
    addEl(doc, row, 'span', 'klv2-pc-lab', ru.label + (ru.active ? ' ●' : ''));
    const tr = addEl(doc, row, 'div', 'klv2-pc-track');
    const fi = addEl(doc, tr, 'i', 'klv2-pc-fill');
    fi.style.width = Math.max(0, Math.min(100, ru.score)).toFixed(0) + '%';
    addEl(doc, row, 'span', 'klv2-pc-num', ru.score.toFixed(1) + '%');
  });

  if (m.dims.length) {
    addEl(doc, body, 'div', 'klv2-pc-sub', '五维纯量价美学');
    m.dims.forEach((d) => {
      const row = addEl(doc, body, 'div', 'klv2-pc-row is-act');
      addEl(doc, row, 'span', 'klv2-pc-lab', d.label);
      const tr = addEl(doc, row, 'div', 'klv2-pc-track');
      const fi = addEl(doc, tr, 'i', 'klv2-pc-fill');
      fi.style.width = d.val.toFixed(0) + '%';
      addEl(doc, row, 'span', 'klv2-pc-num', d.val.toFixed(0));
    });
  }

  if (m.twins.length) {
    addEl(doc, body, 'div', 'klv2-pc-sub', 'Top-3 历史金标孪生（点击看 K 线）');
    m.twins.forEach((tw) => {
      const btn = addEl(doc, body, 'button', 'klv2-pc-twin');
      btn.type = 'button';
      const left = addEl(doc, btn, 'span', '');
      addEl(doc, left, 'div', '', (tw.name || tw.code6) + ' ' + (tw.code6 || ''));
      addEl(doc, left, 'div', 'klv2-pc-twin-meta', (tw.anchor_date || '') + (tw.sub_prototype ? ' · ' + tw.sub_prototype : ''));
      addEl(doc, btn, 'span', 'klv2-tag good', 'sim ' + (Number(tw.sim || 0) * 100).toFixed(0) + '%');
      btn.onclick = (ev) => {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        if (tw.code6 && typeof CustomEvent === 'function') {
          doc.dispatchEvent(new CustomEvent('panel:open-kline', {
            detail: { code: String(tw.code6), name: String(tw.name || tw.code6) },
            bubbles: true, cancelable: true,
          }));
        }
      };
    });
  }
}

export function mountPcSection(containerEl, store, dataCache) {
  const doc = (containerEl && containerEl.ownerDocument) || (typeof document !== 'undefined' ? document : null);
  if (!doc || !containerEl) return { load: () => Promise.resolve(null), clear: () => {}, unmount: () => {} };
  injectCss(doc);
  let seq = 0; let lastCode = ''; let unmounted = false;
  const clear = () => { lastCode = ''; containerEl.hidden = true; containerEl.textContent = ''; };

  function load(code, opts) {
    const c = String(code || '').trim().toUpperCase();
    const force = !!(opts && opts.force);
    if (unmounted || disabledBy404 || !c || !isStockCode(c) || !dataCache || typeof dataCache.getPerfectChart !== 'function') {
      clear();
      return Promise.resolve(null);
    }
    if (!force && lastCode === c && containerEl.querySelector('.klv2-pc-card')) return Promise.resolve(null);
    const my = ++seq;
    return dataCache.getPerfectChart(c, { force, scope: SCOPE_PC })
      .then((res) => {
        if (unmounted || my !== seq) return null;
        const m = buildPcViewModel(c, res);
        if (!m) { clear(); return null; }
        lastCode = c;
        containerEl.hidden = false;
        renderPcCard(doc, containerEl, m);
        return m;
      })
      .catch((err) => {
        if (err && Number(err.status) === 404) disabledBy404 = true;
        if (!unmounted && my === seq) clear();
        return null;
      });
  }

  return {
    load,
    clear,
    unmount() {
      unmounted = true; seq += 1; clear();
      if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE_PC);
    },
  };
}
