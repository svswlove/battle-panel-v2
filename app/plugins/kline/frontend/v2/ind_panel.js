/** K线 v2 顶栏「指标 ▾」与「图层 ▾」双浮层面板（含三套指标模板任选禁用/恢复，纯 ESM，零裸色值）。 */
import { clampPop, esc, lsGet, lsSet, readCssToken, readPalette } from './theme.js?v=0.9.72';
import { enabledTplIndices, INTRA_SUB_KEYS, isTplEnabled, MAIN_KEYS, SUB_KEYS, TPL_COUNT, TPL_GLYPHS } from './store.js?v=0.9.72';

const POP_ID = 'klv2-popover', KBD_LS_KEY = 'v2.kline.kbdWizard';
const MA_TOKENS = ['var(--accent)', 'var(--signal-main)', 'var(--mf-orange)', 'var(--purple-300)', 'var(--down)', 'var(--cyan-300)'];
const MAIN_META = { defaultTrend: '黄白线', ma: 'MA 均线组 A', ma2: 'MA 均线组 B', boll: 'BOLL 布林带', supertrend: '超级趋势', chanlun: '缠论全层', struct: '结构划线（撑压/缺口）' };
const SUB_META = { amount: '成交额（五色）', amv: 'AMV 活跃市值', kdj: 'KDJ 指标', brick: '砖形图', macd: 'MACD 指标', rsi: 'RSI 指标', tianyan: '天眼（主力/量价）' };
const INTRA_SUB_META = { vol: '成交量', macd: 'MACD 指标', kdj: 'KDJ 指标' }, TY_MODES = [['auto', '自动'], ['l2', 'L2紫线'], ['kline', 'K线红线']];
const CHAN_FLAGS = [['showPens', '笔', true], ['showSegs', '线段', true], ['showMerge', '合并K', false], ['showFractal', '分型', false], ['boxPen', '笔中枢', true], ['boxSeg', '线段中枢', true], ['showSegBSP', '线段买卖', false], ['showPenBSP', '笔买卖', false], ['showTrend', '趋势读数', false], ['penValue', '笔价值区', false]];
const STRUCT_FLAGS = [['showLines', '斜切线(撑压/转撑)'], ['showGaps', '未补缺口带'], ['showLevels', '前高突破/守低']];
const clone = (x) => JSON.parse(JSON.stringify(x)), clampInt = (v, lo, hi, fb) => Math.max(lo, Math.min(hi, Math.round(Number(v) || fb)));
const seg = (act, items, curV) => `<div class="klv2-seg">${items.map(([v, lb]) => `<button type="button" class="klv2-seg-btn${String(v) === String(curV) ? ' is-on' : ''}" data-act="${act}" data-v="${esc(v)}">${esc(lb)}</button>`).join('')}</div>`;
const ck = (act, label, on, extra = '') => `<label class="klv2-pop-row"><span>${esc(label)}</span><input type="checkbox" data-act="${act}"${extra}${on ? ' checked' : ''}></label>`;
const popRow = (label, body) => `<div class="klv2-pop-row"><span>${label}</span>${body}</div>`;
const dragRow = (grp, i, act, k, on, label, tail = '') => `<div class="klv2-pop-row" draggable="true" data-drag-grp="${grp}" data-drag-idx="${i}"><span class="klv2-drag-handle" title="拖拽排序">⠿</span><label style="flex:1;min-width:0;display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="${act}" data-k="${k}"${on ? ' checked' : ''}><span>${esc(label)}</span></label>${tail}</div>`;
const volDiffHtml = (s, t) => `<div class="klv2-pop-row"><label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="voldiff"${s.volDiffOn ? ' checked' : ''}><span>同刻量比背景</span></label>${seg('volbase', [['prev', '较昨日'], ['ma5', '较5日均']], s.volDiffBase)}</div>${ck('tool', '分时筹码峰', !!t.intradayChips, ' data-tk="intradayChips"')}`;

function resolveHex(val, fallback) {
  const s = String(val || '').trim(); if (s.charCodeAt(0) === 35 && s.length === 7) return s;
  const m = /^var\(\s*(--[\w-]+)\s*\)$/.exec(s);
  if (m && typeof document !== 'undefined' && typeof getComputedStyle === 'function') { const r = readCssToken(getComputedStyle(document.documentElement), m[1]); if (r?.charCodeAt(0) === 35 && r.length === 7) return r; }
  return fallback || readPalette().accent;
}
const moveOrder = (arr, from, to) => { const out = arr.slice(); if (from >= 0 && from < out.length && to >= 0 && to < out.length && from !== to) out.splice(to, 0, out.splice(from, 1)[0]); return out; };
const TOOL_BTNS = { cstyle: (v) => ({ chartStyle: v || 'glass' }), cbg: (v) => ({ canvasBg: v || 'horz' }), density: (v) => ({ infoDensity: v || 'standard' }), tpslop: (v) => ({ tpslOp: Number(v) || 0.35 }), chipbasis: (v) => ({ chipBasis: v === 'total' ? 'total' : 'free' }), chipdecay: (v) => ({ chipDecay: Number(v) || 1 }), chipdist: (v) => ({ chipDist: v === 'triangle' ? 'triangle' : 'hybrid' }) };
const PARAM_SETTERS = {
  vis: (c, t, i) => { if (c.lines?.[i]) c.lines[i].visible = t.checked; }, col: (c, t, i) => { if (c.lines?.[i]) c.lines[i].color = t.value; },
  per: (c, t, i) => { if (c.lines?.[i]) { const n = clampInt(t.value, 1, 250, 5); c.lines[i].period = n; c.lines[i].label = 'MA' + n; } },
  wid: (c, t, i) => { if (c.lines?.[i]) c.lines[i].width = clampInt(t.value, 1, 4, 1); },
  bper: (c, t) => { c.period = clampInt(t.value, 2, 120, 20); }, bmult: (c, t) => { c.multiplier = Math.max(0.5, Math.min(4, Number(t.value) || 2)); },
  bcol: (c, t, _i, f) => { if (f) c.colors[f] = t.value; }, bwid: (c, t, _i, f) => { if (f) { c.widths = c.widths || { upper: 1, middle: 1, lower: 1 }; c.widths[f] = clampInt(t.value, 1, 4, 1); } },
  stper: (c, t) => { c.period = clampInt(t.value, 1, 200, 10); }, stmult: (c, t) => { c.mult = Math.max(0.1, Math.min(20, Number(t.value) || 3)); },
  stsrc: (c, t) => { c.src = Number(t.value) | 0; }, statr: (c, t) => { c.atrAlgo = Number(t.value) | 0; }, stalpha: (c, t) => { c.alpha = Math.max(0.1, Math.min(1, Number(t.value) || 1)); },
  chck: (c, t, _i, f) => { if (f) c[f] = t.checked; }, chnum: (c, t, _i, f) => { if (f) c[f] = clampInt(t.value, 2, f === 'mergeWidth' ? 40 : 10, 3); },
  chsel: (c, t, _i, f) => { if (f) c[f] = (f === 'bspRange' || f === 'bspAnchor') ? t.value : (Number(t.value) | 0); },
  srck: (c, t, _i, f) => { if (f) c[f] = t.checked; },
  srnum: (c, t, _i, f) => { if (f === 'minTouches') c.minTouches = clampInt(t.value, 2, 5, 3); else if (f === 'minBreak') c.minBreak = clampInt(t.value, 8, 250, 20); else if (f === 'pivotSpan') c.pivotSpan = clampInt(t.value, 2, 6, 3); },
};

export function createIndPanel(store) {
  let kind = null, anchorEl = null, openParamKey = null, dragFrom = -1, renderedTpl = -1, docBound = false;
  const getPop = () => (typeof document !== 'undefined' ? document.getElementById(POP_ID) : null);
  const stNow = () => (store?.get?.() || { settings: { tpl: { active: 0, saved: [] }, main: {}, sub: {}, tools: {} }, visibleBars: 60, volDiffOn: true, volDiffBase: 'prev' });
  const curTplIdx = () => { const n = Number(stNow().activeTpl); return Number.isInteger(n) && n >= 0 && n < TPL_COUNT ? n : 0; };
  const commitTpl = (mutator) => { const st = stNow().settings, idx = curTplIdx(), saved = clone(st.tpl.saved); mutator(saved[idx].main, saved[idx].sub); store?.applySettings?.({ tpl: { active: idx, saved } }); };

  function paramHtml(k, cfg) {
    const P = readPalette();
    const cIn = (attr, val) => `<input type="color" style="width:24px;height:22px;padding:0;border:0;background:transparent" ${attr} value="${esc(resolveHex(val, P.accent))}">`;
    const nIn = (attr, val, min, max, step) => `<input class="klv2-input" type="number" style="width:54px;flex:0 0 54px;height:22px;padding:0 4px" ${attr} value="${esc(val)}" min="${min}" max="${max}"${step ? ` step="${step}"` : ''}>`;
    const sel = (attr, curV, opts) => `<select class="klv2-select" style="height:22px;padding:0 4px" ${attr}>${opts.map(([v, lb]) => `<option value="${v}"${String(curV) === String(v) ? ' selected' : ''}>${lb}</option>`).join('')}</select>`;
    if (k === 'defaultTrend') return [['黄线（多空线）', 'var(--warn)'], ['白线（短线）', 'var(--fg)']].map(([lb, tok], i) => `<div class="klv2-pop-row"><label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-p="vis" data-k="${k}" data-i="${i}"${cfg.lines?.[i]?.visible !== false ? ' checked' : ''}><i class="klv2-ind-dot" style="background:${tok}"></i><span>${lb}</span></label><span style="font-size:11px;color:var(--dim)">随主题</span></div>`).join('');
    if (k === 'ma' || k === 'ma2') return (cfg.lines || []).map((l, i) => popRow(esc(l.label), `${nIn(`data-p="per" data-k="${k}" data-i="${i}"`, l.period, 1, 250)}${nIn(`data-p="wid" data-k="${k}" data-i="${i}"`, l.width || 1, 1, 4)}${cIn(`data-p="col" data-k="${k}" data-i="${i}"`, l.color)}<button type="button" class="klv2-mini-btn" data-act="delma" data-k="${k}" data-i="${i}">×</button>`)).join('') + `<div class="klv2-pop-row"><input class="klv2-input" style="height:22px" type="number" min="1" max="250" data-addma-in="${k}" placeholder="新增周期 (1-250)"><button type="button" class="klv2-mini-btn is-on" data-act="addma" data-k="${k}">+ 添加</button></div>`;
    if (k === 'boll') return popRow('周期 / 倍数', `${nIn('data-p="bper" data-k="boll"', cfg.period || 20, 2, 120)}${nIn('data-p="bmult" data-k="boll"', cfg.multiplier || 2, 0.5, 4, 0.1)}`) + [['upper', '上轨'], ['middle', '中轨'], ['lower', '下轨']].map(([f, lb]) => popRow(lb, `${nIn(`data-p="bwid" data-k="boll" data-f="${f}"`, cfg.widths?.[f] || 1, 1, 4)}${cIn(`data-p="bcol" data-k="boll" data-f="${f}"`, cfg.colors?.[f])}`)).join('');
    if (k === 'supertrend') return popRow('周期 / 倍数', `${nIn('data-p="stper" data-k="supertrend"', cfg.period || 10, 1, 200)}${nIn('data-p="stmult" data-k="supertrend"', cfg.mult ?? 3, 0.1, 20, 0.1)}`) + popRow('基准 / ATR', `${sel('data-p="stsrc" data-k="supertrend"', cfg.src ?? 0, [[0, 'hl2'], [1, 'close'], [2, 'ohlc4']])}${sel('data-p="statr" data-k="supertrend"', cfg.atrAlgo ?? 1, [[1, 'RMA'], [0, 'SMA']])}`) + popRow('透明度', `<input type="range" min="0.1" max="1" step="0.05" data-p="stalpha" data-k="supertrend" value="${esc(cfg.alpha ?? 1)}">`);
    if (k === 'chanlun') {
      const cSel = (f, curV, opts) => sel(`data-p="chsel" data-k="chanlun" data-f="${f}"`, curV, opts);
      return `<div class="klv2-pop-grid">${CHAN_FLAGS.map(([f, lb, def]) => `<label class="klv2-pop-row" style="padding:2px 4px"><span>${lb}</span><input type="checkbox" data-p="chck" data-k="chanlun" data-f="${f}"${(def ? cfg[f] !== false : cfg[f] === true) ? ' checked' : ''}></label>`).join('')}</div>`
        + popRow('合并宽 / 价值笔', `${nIn('data-p="chnum" data-k="chanlun" data-f="mergeWidth"', cfg.mergeWidth || 14, 2, 40)}${nIn('data-p="chnum" data-k="chanlun" data-f="penValueN"', cfg.penValueN || 3, 2, 10)}`)
        + popRow('档位 / 锚点', `${cSel('bspRange', cfg.bspRange || 'last', [['last', '最新'], ['all', '全部']])}${cSel('bspAnchor', cfg.bspAnchor || 'extreme', [['extreme', '极值日'], ['confirm', '确认日']])}`)
        + popRow('笔 / 段 / 中枢', `${cSel('penAlgo', cfg.penAlgo ?? 0, [[0, '严笔'], [1, '严笔+破']])}${cSel('segAlgo', cfg.segAlgo ?? 2, [[0, '原著'], [1, '改良'], [2, '特征'], [3, '特征+破']])}${cSel('boxAlgo', cfg.boxAlgo ?? 0, [[0, '经典'], [1, '智能']])}`);
    }
    if (k === 'struct') {
      return `<div class="klv2-pop-grid">${STRUCT_FLAGS.map(([f, lb]) => `<label class="klv2-pop-row" style="padding:2px 4px"><span>${lb}</span><input type="checkbox" data-p="srck" data-k="struct" data-f="${f}"${cfg[f] !== false ? ' checked' : ''}></label>`).join('')}</div>`
        + popRow('最少触点 / 分形确认', `${nIn('data-p="srnum" data-k="struct" data-f="minTouches"', cfg.minTouches || 3, 2, 5)}${nIn('data-p="srnum" data-k="struct" data-f="pivotSpan"', cfg.pivotSpan || 3, 2, 6)}`)
        + popRow('前高跨度门槛（日）', nIn('data-p="srnum" data-k="struct" data-f="minBreak"', cfg.minBreak || 20, 8, 250));
    }
    return '';
  }
  function bindDragGroups(pop) {
    let dragGrp = ''; dragFrom = -1;
    const clearMarks = () => pop.querySelectorAll('.is-dragging, .is-drop-above, .is-drop-below').forEach((x) => x.classList.remove('is-dragging', 'is-drop-above', 'is-drop-below'));
    pop.querySelectorAll('[data-drag-grp]').forEach((row) => {
      const grp = row.dataset.dragGrp, idx = Number(row.dataset.dragIdx);
      row.ondragstart = (e) => { if (e.target?.closest?.('input, button, select')) return e.preventDefault(); dragGrp = grp; dragFrom = idx; row.classList.add('is-dragging'); try { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', grp + ':' + idx); } catch {} };
      row.ondragover = (e) => { if (dragFrom < 0 || dragGrp !== grp || dragFrom === idx) return; e.preventDefault(); const r = row.getBoundingClientRect(), above = e.clientY < r.top + r.height * 0.5; row.classList.toggle('is-drop-above', above); row.classList.toggle('is-drop-below', !above); };
      row.ondragleave = () => row.classList.remove('is-drop-above', 'is-drop-below');
      row.ondrop = (e) => {
        if (dragFrom < 0 || dragGrp !== grp) return; e.preventDefault(); const from = dragFrom; dragFrom = -1; dragGrp = ''; clearMarks(); if (from === idx) return;
        if (grp === 'main') commitTpl((m) => { m.mainOrder = moveOrder(m.mainOrder || MAIN_KEYS, from, idx); });
        else if (grp === 'sub') commitTpl((_m, su) => { su.paneOrder = moveOrder(su.paneOrder || SUB_KEYS, from, idx); });
        else if (grp === 'intra') { const t = stNow().settings?.tools || {}, nextOrd = moveOrder(Array.isArray(t.intradaySubOrder) ? t.intradaySubOrder : INTRA_SUB_KEYS, from, idx), curSet = new Set(Array.isArray(t.intradaySub) ? t.intradaySub : ['vol']); store?.applySettings?.({ tools: { intradaySubOrder: nextOrd, intradaySub: nextOrd.filter((x) => curSet.has(x)) } }); }
        render();
      };
      row.ondragend = () => { dragFrom = -1; dragGrp = ''; clearMarks(); };
    });
  }
  const RENDERERS = {
    indicators(pop) {
      const st = stNow().settings || {}, m = st.main || {}, su = st.sub || {}, idx = curTplIdx();
      const saved = Array.isArray(st.tpl?.saved) ? st.tpl.saved : [], onlyOne = enabledTplIndices(saved).length <= 1;
      const mOrd = Array.isArray(m.mainOrder) ? m.mainOrder : MAIN_KEYS, sOrd = Array.isArray(su.paneOrder) ? su.paneOrder : SUB_KEYS;
      const tplSeg = `<div class="klv2-seg">${TPL_GLYPHS.map((g, i) => {
        const on = isTplEnabled(saved[i], i), act = on && idx === i;
        const tip = !on ? `模板${g} 已关闭（右键点亮加入切换名单）` : (onlyOne && act ? `当前仅模板${g}开启（至少保留1套）` : `左键切至模板${g} · 右键关闭移出切换名单`);
        return `<button type="button" class="klv2-seg-btn${act ? ' is-on' : ''}${on ? '' : ' is-tpl-off'}" data-act="tpl" data-v="${i}" data-tpl-enabled="${on ? '1' : '0'}" aria-pressed="${act}" title="${tip}">模板${g}</button>`;
      }).join('')}</div>`;
      const subBox = (body) => `<div style="padding:4px 6px 6px 14px;border-left:2px solid var(--line-soft);margin-bottom:4px">${body}</div>`;
      const mainRows = mOrd.map((k, i) => { const cfg = m[k]; if (!cfg) return ''; const pOpen = openParamKey === k; return dragRow('main', i, 'm_on', k, !!cfg.enabled, MAIN_META[k] || k, `<button type="button" class="klv2-mini-btn${pOpen ? ' is-on' : ''}" data-act="param" data-k="${k}" title="参数设置">⚙</button>`) + (pOpen ? subBox(paramHtml(k, cfg)) : ''); }).join('');
      const subRows = sOrd.map((k, i) => {
        const on = k === 'rsi' ? !!su.rsi?.enabled : !!su[k];
        if (k !== 'tianyan') return dragRow('sub', i, 's_on', k, on, SUB_META[k] || k);
        return dragRow('sub', i, 's_on', k, on, SUB_META[k], `<button type="button" class="klv2-mini-btn${openParamKey === 'tianyan' ? ' is-on' : ''}" data-act="param" data-k="tianyan" title="版本切换">⚙</button>`) + ((on || openParamKey === 'tianyan') ? subBox(`${popRow('版本', seg('ty_mode', TY_MODES, su.tianyanP?.mode || 'auto'))}<div style="font-size:11px;color:var(--dim);padding:2px 2px 0">自动：日线优先L2紫线，周线/无L2切K线红线 · 图层面板可开主图底图</div>`) : '');
      }).join('');
      renderedTpl = idx;
      pop.innerHTML = `<div class="klv2-pop-hd"><span>K线指标</span>${tplSeg}</div><div class="klv2-pop-sec">主图指标（拖拽排序）</div>${mainRows}<div class="klv2-pop-sec">副图指标（拖拽排序）</div>${subRows}`;
      bindDragGroups(pop);
    },
    intraday(pop) {
      const s = stNow(), t = s.settings?.tools || {}, iOrd = Array.isArray(t.intradaySubOrder) ? t.intradaySubOrder : INTRA_SUB_KEYS, iSet = new Set(Array.isArray(t.intradaySub) ? t.intradaySub : ['vol']);
      pop.innerHTML = `<div class="klv2-pop-hd"><span>分时指标</span><button type="button" class="klv2-mini-btn" data-act="close">✕</button></div><div class="klv2-pop-sec">分时副图（拖拽排序）</div>${iOrd.map((k, i) => dragRow('intra', i, 'is_on', k, iSet.has(k), INTRA_SUB_META[k] || k)).join('')}<div class="klv2-pop-sec">分时叠加</div>${volDiffHtml(s, t)}`;
      bindDragGroups(pop);
    },
    layers(pop) {
      const s = stNow(), st = s.settings || {}, t = st.tools || {}, vb = Number(s.visibleBars) || 60;
      const toolCks = [['adjust', '复权事件', t.adjust !== false], ['bs', '买卖点', t.bs !== false], ['cost', '持仓成本线', !!t.cost], ['alerts', '预警线', t.alerts !== false], ['dn', '动能K染色', !!t.dn], ['dna', '恶庄案发现场', !!t.dna], ['tianyanFloor', '天眼底图（主图底部）', !!t.tianyanFloor]].map(([tk, lb, on]) => ck('tool', lb, on, ` data-tk="${tk}"`)).join('');
      const viewRows = [['图表质感', 'cstyle', [['glass', '琉璃丝带'], ['vol', '量能色温'], ['classic', '经典']], t.chartStyle || 'glass'], ['画布背景', 'cbg', [['horz', '极简'], ['dots', '点阵'], ['none', '纯净'], ['grid', '网格']], t.canvasBg || 'horz'], ['信息密度', 'density', [['minimal', '极简'], ['standard', '标准'], ['rich', '丰富']], t.infoDensity || 'standard']].map(([lb, a, items, cur]) => popRow(lb, seg(a, items, cur))).join('');
      pop.innerHTML = `<div class="klv2-pop-hd"><span>图层与视图</span><button type="button" class="klv2-mini-btn" data-act="close">✕</button></div><div class="klv2-pop-sec">分时图层</div>${volDiffHtml(s, t)}<div class="klv2-pop-sec">主图叠加</div><div class="klv2-pop-grid">${toolCks}</div>`
        + (t.tianyanFloor ? popRow('天眼底图版本', seg('ty_mode', TY_MODES, st.sub?.tianyanP?.mode || 'auto')) : '')
        + (t.chips ? popRow('筹码口径', seg('chipbasis', [['free', '自由流通'], ['total', '总流通']], t.chipBasis || 'free')) + popRow('衰减 / 分布', seg('chipdecay', [[0.8, '慢'], [1, '标'], [1.2, '快']], Number(t.chipDecay) || 1) + seg('chipdist', [['hybrid', '混合'], ['triangle', '三角']], t.chipDist || 'hybrid')) : '')
        + `<div class="klv2-pop-row"><label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="tool" data-tk="tpsl"${t.tpsl ? ' checked' : ''}><span>止盈止损/条件单线</span></label>${seg('tpslop', [[0.2, '淡'], [0.35, '中'], [0.55, '浓']], Number(t.tpslOp || 0.35))}</div><div class="klv2-pop-sec">视图与操作</div>${viewRows}`
        + popRow('默认显示根数', `${seg('vb', [[60, '60'], [120, '120'], [240, '240']], vb)}<input class="klv2-input" style="width:52px;flex:0 0 52px;height:22px;padding:0 4px" type="number" min="5" max="2000" data-act="vb_in" value="${vb}">`)
        + ck('kbd', '纯键盘精灵模式（字母直搜，功能键改用 Alt+字母）', lsGet(KBD_LS_KEY) === '1');
    },
  };
  function onPopClick(e) {
    const pop = getPop(), btn = (pop?.dataset.owner === 'ind_panel') ? e.target?.closest?.('button[data-act]') : null; if (!btn || btn.disabled) return;
    e.stopPropagation(); const act = btn.dataset.act, v = btn.dataset.v;
    if (act === 'close') return close();
    if (act === 'tpl') {
      const ti = Number(v), saved = stNow().settings?.tpl?.saved || [];
      if (!isTplEnabled(saved[ti], ti)) return;
      store?.switchTpl?.(ti);
    } else if (act === 'param') openParamKey = openParamKey === btn.dataset.k ? null : btn.dataset.k;
    else if (act === 'ty_mode') commitTpl((_m, su) => { su.tianyanP = Object.assign({ window: 60, period: 26 }, su.tianyanP || {}, { mode: (v === 'l2' || v === 'kline') ? v : 'auto' }); });
    else if (act === 'delma') commitTpl((m) => { m[btn.dataset.k]?.lines?.splice(Number(btn.dataset.i), 1); });
    else if (act === 'addma') { const k = btn.dataset.k, inp = pop.querySelector(`input[data-addma-in="${k}"]`), p = Math.round(Number(inp?.value)); if (!(p >= 1 && p <= 250)) { inp?.focus(); return; } commitTpl((m) => { const ls = m[k]?.lines; if (ls && !ls.some((l) => Number(l.period) === p)) ls.push({ label: 'MA' + p, period: p, color: MA_TOKENS[ls.length % MA_TOKENS.length], width: 1, visible: true }); }); }
    else if (act === 'volbase') store?.setVolDiff?.(undefined, v);
    else if (act === 'vb') store?.setVisibleBars?.(Number(v));
    else if (TOOL_BTNS[act]) store?.applySettings?.({ tools: TOOL_BTNS[act](v) });
    else return;
    render();
  }
  function onPopChange(e) {
    const pop = getPop(), t = e.target; if (pop?.dataset.owner !== 'ind_panel' || !t) return;
    const act = t.dataset.act, p = t.dataset.p;
    if (act === 'm_on') commitTpl((m) => { if (m[t.dataset.k]) m[t.dataset.k].enabled = t.checked; });
    else if (act === 's_on') commitTpl((_m, su) => { if (t.dataset.k === 'rsi') su.rsi.enabled = t.checked; else su[t.dataset.k] = t.checked; });
    else if (act === 'is_on') { const tools = stNow().settings?.tools || {}, ord = Array.isArray(tools.intradaySubOrder) ? tools.intradaySubOrder : INTRA_SUB_KEYS, set = new Set(Array.isArray(tools.intradaySub) ? tools.intradaySub : ['vol']); if (t.checked) set.add(t.dataset.k); else set.delete(t.dataset.k); store?.applySettings?.({ tools: { intradaySub: ord.filter((k) => set.has(k)) } }); }
    else if (act === 'voldiff') store?.setVolDiff?.(t.checked);
    else if (act === 'tool') { const tk = t.dataset.tk; store?.applySettings?.({ tools: { [tk]: t.checked } }); if (tk === 'bs' || tk === 'cost' || tk === 'tpsl') store?.setMarks?.({ [tk === 'tpsl' ? 'cond' : tk]: t.checked }); }
    else if (act === 'vb_in') store?.setVisibleBars?.(Number(t.value) || 60);
    else if (act === 'kbd') { lsSet(KBD_LS_KEY, t.checked ? '1' : '0'); store?.set?.({ kbdWizard: t.checked }); return; }
    else if (p && PARAM_SETTERS[p]) { commitTpl((m) => { const cfg = m[t.dataset.k]; if (cfg) PARAM_SETTERS[p](cfg, t, t.dataset.i != null ? Number(t.dataset.i) : -1, t.dataset.f); }); if (p === 'per') render(); return; }
    else return;
    render();
  }
  function onPopContextMenu(e) {
    const pop = getPop(), btn = (pop?.dataset.owner === 'ind_panel') ? e.target?.closest?.('button[data-act="tpl"]') : null; if (!btn) return;
    e.preventDefault?.(); e.stopPropagation?.();
    if (store?.toggleTplEnabled?.(Number(btn.dataset.v))) render();
  }
  const onDocDown = (e) => { if (kind && !(getPop()?.contains(e.target) || anchorEl?.contains(e.target))) close(); };
  const onDocKey = (e) => { if (e.key === 'Escape' && isOpen()) { e.preventDefault(); e.stopPropagation(); close(); } };
  function render() {
    if (typeof document === 'undefined' || !kind) return;
    let pop = getPop(); if (!pop) { pop = Object.assign(document.createElement('div'), { id: POP_ID, className: 'klv2-pop notranslate', hidden: true }); pop.setAttribute('translate', 'no'); document.body.appendChild(pop); }
    pop.dataset.owner = 'ind_panel'; RENDERERS[kind]?.(pop); pop.hidden = false; pop.onclick = onPopClick; pop.onchange = onPopChange; pop.oncontextmenu = onPopContextMenu; clampPop(pop, anchorEl);
  }
  function openKind(nextKind, anchor) {
    if (isOpen() && kind === nextKind) { close(); return false; }
    if (!docBound && typeof document !== 'undefined') { docBound = true; document.addEventListener('pointerdown', onDocDown, true); document.addEventListener('keydown', onDocKey, true); }
    kind = nextKind; anchorEl = anchor || null; render(); return true;
  }
  function close() { kind = null; anchorEl = null; openParamKey = null; renderedTpl = -1; const pop = getPop(); if (pop?.dataset.owner === 'ind_panel') { pop.hidden = true; pop.innerHTML = ''; pop.dataset.owner = ''; pop.onclick = null; pop.onchange = null; pop.oncontextmenu = null; } }
  const isOpen = () => !!(kind && getPop() && !getPop().hidden && getPop().dataset.owner === 'ind_panel');
  const unsubTpl = store?.on?.('activeTpl', () => { if (isOpen() && kind === 'indicators' && renderedTpl !== curTplIdx()) render(); }) || (() => {});
  const hasActiveLayers = () => { const t = stNow().settings?.tools || {}; return !!(t.intradayChips || t.cost || t.tpsl || t.dn || t.dna || t.tianyanFloor); };
  function destroy() { unsubTpl(); close(); if (docBound && typeof document !== 'undefined') { document.removeEventListener('pointerdown', onDocDown, true); document.removeEventListener('keydown', onDocKey, true); docBound = false; } }
  return { openIndicators: (el) => openKind('indicators', el), openIntradayIndicators: (el) => openKind('intraday', el), openLayers: (el) => openKind('layers', el), close, isOpen, activeKind: () => (isOpen() ? kind : null), hasActiveLayers, destroy };
}
