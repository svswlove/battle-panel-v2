/**
 * K线 v2 顶栏「指标 ▾」与「图层 ▾」双浮层面板（纯 ESM，零裸色值）。
 * 共享 #klv2-popover 传送门，单开互斥、视口钳制、Esc/点外关闭。
 */

import { readCssToken, readPalette } from './theme.js?v=0.9.72';
import { INTRA_SUB_KEYS, MAIN_KEYS, SUB_KEYS } from './store.js?v=0.9.72';

const POP_ID = 'klv2-popover';
const KBD_LS_KEY = 'v2.kline.kbdWizard';
const MA_TOKENS = ['var(--accent)', 'var(--signal-main)', 'var(--mf-orange)', 'var(--purple-300)', 'var(--down)', 'var(--cyan-300)'];

const MAIN_META = {
  defaultTrend: ['黄白线', '黄线(多空)/白线(短线)'],
  ma: ['MA 均线组 A', '5/10/20 可增删'],
  ma2: ['MA 均线组 B', '30/60/120'],
  boll: ['BOLL 布林带', '周期/倍数'],
  supertrend: ['超级趋势', 'ATR 通道翻转'],
  chanlun: ['缠论全层', '笔/线段/中枢/买卖点'],
};
const SUB_META = {
  amount: '成交额（五色）', amv: 'AMV 活跃市值',
  kdj: 'KDJ 指标', brick: '砖形图', macd: 'MACD 指标', rsi: 'RSI 指标',
  tianyan: '天眼（主力/量价）',
};
const INTRA_SUB_META = { vol: '成交量', macd: 'MACD 指标', kdj: 'KDJ 指标' };
const CHAN_FLAGS = [
  ['showPens', '笔', true], ['showSegs', '线段', true], ['showMerge', '合并K', false], ['showFractal', '分型', false],
  ['boxPen', '笔中枢', true], ['boxSeg', '线段中枢', true], ['showSegBSP', '线段买卖', false],
  ['showPenBSP', '笔买卖', false], ['showTrend', '趋势读数', false], ['penValue', '笔价值区', false],
];

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const clone = (x) => JSON.parse(JSON.stringify(x));
const lsGet = (k) => { try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; } catch (e) { return null; } };
const lsSet = (k, v) => { try { if (typeof localStorage !== 'undefined') localStorage.setItem(k, String(v)); } catch (e) {} };

function resolveHex(val, fallback) {
  const s = String(val || '').trim();
  if (s.charCodeAt(0) === 35 && s.length === 7) return s;
  const m = /^var\(\s*(--[\w-]+)\s*\)$/.exec(s);
  if (m && typeof document !== 'undefined' && typeof getComputedStyle === 'function') {
    const resolved = readCssToken(getComputedStyle(document.documentElement), m[1]);
    if (resolved && resolved.charCodeAt(0) === 35 && resolved.length === 7) return resolved;
  }
  return fallback || readPalette().accent;
}
function clampUnder(pop, anchor) {
  if (typeof window === 'undefined' || !pop) return;
  const r = anchor?.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: 160, bottom: 44 };
  pop.style.left = '0px'; pop.style.top = '0px';
  const pr = pop.getBoundingClientRect();
  pop.style.left = Math.min(Math.max(8, r.left), Math.max(8, window.innerWidth - pr.width - 8)) + 'px';
  pop.style.top = Math.min(Math.max(8, r.bottom + 6), Math.max(8, window.innerHeight - pr.height - 8)) + 'px';
}
function swapOrder(arr, idx, dir) {
  const out = arr.slice(); const to = idx + dir;
  if (to < 0 || to >= out.length) return out;
  const tmp = out[idx]; out[idx] = out[to]; out[to] = tmp; return out;
}
function moveOrder(arr, from, to) {
  const out = arr.slice();
  if (from < 0 || from >= out.length || to < 0 || to >= out.length || from === to) return out;
  const item = out.splice(from, 1)[0]; out.splice(to, 0, item); return out;
}

export function createIndPanel(store, dataCache, callbacks) {
  const cb = callbacks || {};
  let kind = null;
  let anchorEl = null;
  let openParamKey = null;
  let pureBackup = Object.create(null);
  let dragFrom = -1;
  let docBound = false;

  const stNow = () => (store?.get ? store.get() : { settings: { tpl: { active: 0, saved: [] }, main: {}, sub: {}, tools: {}, bg: { on: false, levels: {} } }, visibleBars: 60, volDiffOn: true, volDiffBase: 'prev' });
  const curTplIdx = () => (Number(stNow().activeTpl) === 1 ? 1 : 0);
  const ensurePop = () => {
    if (typeof document === 'undefined') return null;
    let el = document.getElementById(POP_ID);
    if (!el) { el = document.createElement('div'); el.id = POP_ID; el.className = 'klv2-pop notranslate'; el.setAttribute('translate', 'no'); el.hidden = true; document.body.appendChild(el); }
    return el;
  };
  const isPureMode = () => {
    const st = stNow().settings || {}; const m = st.main || {}; const su = st.sub || {};
    const anyMain = MAIN_KEYS.some((k) => m[k]?.enabled);
    const anySub = SUB_KEYS.some((k) => (k === 'rsi' ? !!su.rsi?.enabled : !!su[k]));
    return !anyMain && !anySub;
  };
  function commitTpl(mutator) {
    const st = stNow().settings; const idx = curTplIdx();
    const saved = clone(st.tpl.saved);
    mutator(saved[idx].main, saved[idx].sub);
    store?.applySettings?.({ tpl: { active: idx, saved } });
  }
  function togglePure() {
    const idx = curTplIdx();
    if (!isPureMode()) {
      const s = stNow().settings.tpl.saved[idx];
      pureBackup[idx] = clone({ main: s.main, sub: s.sub });
      commitTpl((m, su) => {
        MAIN_KEYS.forEach((k) => { if (m[k]) m[k].enabled = false; });
        SUB_KEYS.forEach((k) => { if (k === 'rsi') su.rsi.enabled = false; else su[k] = false; });
      });
    } else if (pureBackup[idx]) {
      const snap = pureBackup[idx]; delete pureBackup[idx];
      commitTpl((m, su) => { Object.assign(m, snap.main); Object.assign(su, snap.sub); });
    }
    render();
  }
  function paramHtml(k, cfg) {
    const P = readPalette();
    const cIn = (attr, val) => '<input type="color" style="width:24px;height:22px;padding:0;border:0;background:transparent" ' + attr + ' value="' + esc(resolveHex(val, P.accent)) + '">';
    const nIn = (attr, val, min, max, step) => '<input class="klv2-input" type="number" style="width:54px;flex:0 0 54px;height:22px;padding:0 4px" ' + attr + ' value="' + esc(val) + '" min="' + min + '" max="' + max + '"' + (step ? ' step="' + step + '"' : '') + '>';
    if (k === 'defaultTrend') {
      const specs = [['黄线（多空线）', 'var(--warn)'], ['白线（短线）', 'var(--fg)']];
      return specs.map(([lb, tok], i) => {
        const l = (cfg.lines && cfg.lines[i]) || {};
        return '<div class="klv2-pop-row"><label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-p="vis" data-k="' + k + '" data-i="' + i + '"' + (l.visible !== false ? ' checked' : '') + '><i class="klv2-ind-dot" style="background:' + tok + '"></i><span>' + lb + '</span></label><span style="font-size:11px;color:var(--dim)">随主题</span></div>';
      }).join('');
    }
    if (k === 'ma' || k === 'ma2') {
      const rows = (cfg.lines || []).map((l, i) => '<div class="klv2-pop-row"><span>' + esc(l.label) + '</span>'
        + nIn('data-p="per" data-k="' + k + '" data-i="' + i + '"', l.period, 1, 250)
        + nIn('data-p="wid" data-k="' + k + '" data-i="' + i + '"', l.width || 1, 1, 4)
        + cIn('data-p="col" data-k="' + k + '" data-i="' + i + '"', l.color)
        + '<button type="button" class="klv2-mini-btn" data-act="delma" data-k="' + k + '" data-i="' + i + '">×</button></div>').join('');
      return rows + '<div class="klv2-pop-row"><input class="klv2-input" style="height:22px" type="number" min="1" max="250" data-addma-in="' + k + '" placeholder="新增周期 (1-250)"><button type="button" class="klv2-mini-btn is-on" data-act="addma" data-k="' + k + '">+ 添加</button></div>';
    }
    if (k === 'boll') {
      const cols = [['upper', '上轨'], ['middle', '中轨'], ['lower', '下轨']].map(([f, lb]) => '<div class="klv2-pop-row"><span>' + lb + '</span>'
        + nIn('data-p="bwid" data-k="boll" data-f="' + f + '"', (cfg.widths && cfg.widths[f]) || 1, 1, 4)
        + cIn('data-p="bcol" data-k="boll" data-f="' + f + '"', cfg.colors && cfg.colors[f]) + '</div>').join('');
      return '<div class="klv2-pop-row"><span>周期 / 倍数</span>' + nIn('data-p="bper" data-k="boll"', cfg.period || 20, 2, 120) + nIn('data-p="bmult" data-k="boll"', cfg.multiplier || 2, 0.5, 4, 0.1) + '</div>' + cols;
    }
    if (k === 'supertrend') {
      const sel = (f, curV, opts) => '<select class="klv2-select" style="height:22px;padding:0 4px" data-p="' + f + '" data-k="supertrend">' + opts.map(([v, lb]) => '<option value="' + v + '"' + (Number(curV) === v ? ' selected' : '') + '>' + lb + '</option>').join('') + '</select>';
      return '<div class="klv2-pop-row"><span>周期 / 倍数</span>' + nIn('data-p="stper" data-k="supertrend"', cfg.period || 10, 1, 200) + nIn('data-p="stmult" data-k="supertrend"', cfg.mult ?? 3, 0.1, 20, 0.1) + '</div>'
        + '<div class="klv2-pop-row"><span>基准 / ATR</span>' + sel('stsrc', cfg.src ?? 0, [[0, 'hl2'], [1, 'close'], [2, 'ohlc4']]) + sel('statr', cfg.atrAlgo ?? 1, [[1, 'RMA'], [0, 'SMA']]) + '</div>'
        + '<div class="klv2-pop-row"><span>透明度</span><input type="range" min="0.1" max="1" step="0.05" data-p="stalpha" data-k="supertrend" value="' + esc(cfg.alpha ?? 1) + '"></div>';
    }
    if (k === 'chanlun') {
      const cks = '<div class="klv2-pop-grid">' + CHAN_FLAGS.map(([f, lb, def]) => '<label class="klv2-pop-row" style="padding:2px 4px"><span>' + lb + '</span><input type="checkbox" data-p="chck" data-k="chanlun" data-f="' + f + '"' + ((def ? cfg[f] !== false : cfg[f] === true) ? ' checked' : '') + '></label>').join('') + '</div>';
      const sel = (f, curV, opts) => '<select class="klv2-select" style="height:22px;padding:0 4px" data-p="chsel" data-k="chanlun" data-f="' + f + '">' + opts.map(([v, lb]) => '<option value="' + v + '"' + (String(curV) === String(v) ? ' selected' : '') + '>' + lb + '</option>').join('') + '</select>';
      return cks
        + '<div class="klv2-pop-row"><span>合并宽 / 价值笔</span>' + nIn('data-p="chnum" data-k="chanlun" data-f="mergeWidth"', cfg.mergeWidth || 14, 2, 40) + nIn('data-p="chnum" data-k="chanlun" data-f="penValueN"', cfg.penValueN || 3, 2, 10) + '</div>'
        + '<div class="klv2-pop-row"><span>档位 / 锚点</span>' + sel('bspRange', cfg.bspRange || 'last', [['last', '最新'], ['all', '全部']]) + sel('bspAnchor', cfg.bspAnchor || 'extreme', [['extreme', '极值日'], ['confirm', '确认日']]) + '</div>'
        + '<div class="klv2-pop-row"><span>笔 / 段 / 中枢</span>' + sel('penAlgo', cfg.penAlgo ?? 0, [[0, '严笔'], [1, '严笔+破']]) + sel('segAlgo', cfg.segAlgo ?? 2, [[0, '原著'], [1, '改良'], [2, '特征'], [3, '特征+破']]) + sel('boxAlgo', cfg.boxAlgo ?? 0, [[0, '经典'], [1, '智能']]) + '</div>';
    }
    return '';
  }
  function renderIndicators(pop) {
    const s = stNow(); const st = s.settings || {}; const m = st.main || {}; const su = st.sub || {};
    const idx = curTplIdx(); const pure = isPureMode();
    const mOrd = Array.isArray(m.mainOrder) ? m.mainOrder : MAIN_KEYS;
    const sOrd = Array.isArray(su.paneOrder) ? su.paneOrder : SUB_KEYS;
    const tplSeg = '<div class="klv2-seg">'
      + '<button type="button" class="klv2-seg-btn' + (!pure && idx === 0 ? ' is-on' : '') + '" data-act="tpl" data-v="0">模板①</button>'
      + '<button type="button" class="klv2-seg-btn' + (!pure && idx === 1 ? ' is-on' : '') + '" data-act="tpl" data-v="1">模板②</button>'
      + '<button type="button" class="klv2-seg-btn' + (pure ? ' is-on' : '') + '" data-act="pure">纯净</button></div>';
    const mainRows = mOrd.map((k, i) => {
      const cfg = m[k]; if (!cfg) return '';
      const meta = MAIN_META[k] || [k, '']; const pOpen = openParamKey === k;
      return '<div class="klv2-pop-row" draggable="true" data-drag-grp="main" data-drag-idx="' + i + '">'
        + '<span class="klv2-drag-handle" title="拖拽排序">⠿</span>'
        + '<label style="flex:1;min-width:0;display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="m_on" data-k="' + k + '"' + (cfg.enabled ? ' checked' : '') + '><span>' + esc(meta[0]) + '</span></label>'
        + '<button type="button" class="klv2-mini-btn' + (pOpen ? ' is-on' : '') + '" data-act="param" data-k="' + k + '" title="参数设置">⚙</button></div>'
        + (pOpen ? '<div style="padding:4px 6px 6px 14px;border-left:2px solid var(--line-soft);margin-bottom:4px">' + paramHtml(k, cfg) + '</div>' : '');
    }).join('');
    const subRows = sOrd.map((k, i) => {
      const on = k === 'rsi' ? !!su.rsi?.enabled : !!su[k];
      if (k === 'tianyan') {
        const tyMode = (su.tianyanP && su.tianyanP.mode) || 'auto';
        const pOpen = on || openParamKey === 'tianyan';
        const modeSeg = '<div class="klv2-seg">'
          + [['auto', '自动'], ['l2', 'L2紫线'], ['kline', 'K线红线']].map(([v, lb]) => '<button type="button" class="klv2-seg-btn' + (tyMode === v ? ' is-on' : '') + '" data-act="ty_mode" data-v="' + v + '">' + lb + '</button>').join('')
          + '</div>';
        return '<div class="klv2-pop-row" draggable="true" data-drag-grp="sub" data-drag-idx="' + i + '">'
          + '<span class="klv2-drag-handle" title="拖拽排序">⠿</span>'
          + '<label style="flex:1;min-width:0;display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="s_on" data-k="' + k + '"' + (on ? ' checked' : '') + '><span>' + esc(SUB_META[k] || k) + '</span></label>'
          + '<button type="button" class="klv2-mini-btn' + (openParamKey === 'tianyan' ? ' is-on' : '') + '" data-act="param" data-k="tianyan" title="版本切换">⚙</button></div>'
          + (pOpen ? '<div style="padding:4px 6px 6px 14px;border-left:2px solid var(--line-soft);margin-bottom:4px">'
            + '<div class="klv2-pop-row"><span>版本</span>' + modeSeg + '</div>'
            + '<div style="font-size:11px;color:var(--dim);padding:2px 2px 0">自动：日线优先L2紫线，周线/无L2切K线红线</div></div>' : '');
      }
      return '<div class="klv2-pop-row" draggable="true" data-drag-grp="sub" data-drag-idx="' + i + '">'
        + '<span class="klv2-drag-handle" title="拖拽排序">⠿</span>'
        + '<label style="flex:1;min-width:0;display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="s_on" data-k="' + k + '"' + (on ? ' checked' : '') + '><span>' + esc(SUB_META[k] || k) + '</span></label></div>';
    }).join('');
    pop.innerHTML = '<div class="klv2-pop-hd"><span>K线指标</span>' + tplSeg + '</div>'
      + '<div class="klv2-pop-sec">主图指标（拖拽排序）</div>' + mainRows
      + '<div class="klv2-pop-sec">副图指标（拖拽排序）</div>' + subRows;
    bindDragGroups(pop);
  }
  function renderIntradayIndicators(pop) {
    const s = stNow(); const t = s.settings?.tools || {};
    const iOrd = Array.isArray(t.intradaySubOrder) ? t.intradaySubOrder : INTRA_SUB_KEYS;
    const iSet = new Set(Array.isArray(t.intradaySub) ? t.intradaySub : ['vol']);
    const intraRows = iOrd.map((k, i) => '<div class="klv2-pop-row" draggable="true" data-drag-grp="intra" data-drag-idx="' + i + '">'
      + '<span class="klv2-drag-handle" title="拖拽排序">⠿</span>'
      + '<label style="flex:1;min-width:0;display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="is_on" data-k="' + k + '"' + (iSet.has(k) ? ' checked' : '') + '><span>' + esc(INTRA_SUB_META[k] || k) + '</span></label></div>').join('');
    const seg = (act, items, curV) => '<div class="klv2-seg">' + items.map(([v, lb]) => '<button type="button" class="klv2-seg-btn' + (String(v) === String(curV) ? ' is-on' : '') + '" data-act="' + act + '" data-v="' + esc(v) + '">' + esc(lb) + '</button>').join('') + '</div>';
    pop.innerHTML = '<div class="klv2-pop-hd"><span>分时指标</span><button type="button" class="klv2-mini-btn" data-act="close">✕</button></div>'
      + '<div class="klv2-pop-sec">分时副图（拖拽排序）</div>' + intraRows
      + '<div class="klv2-pop-sec">分时叠加</div>'
      + '<div class="klv2-pop-row"><label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="voldiff"' + (s.volDiffOn ? ' checked' : '') + '><span>同刻量比背景</span></label>' + seg('volbase', [['prev', '较昨日'], ['ma5', '较5日均']], s.volDiffBase) + '</div>'
      + '<label class="klv2-pop-row"><span>分时筹码峰</span><input type="checkbox" data-act="tool" data-tk="intradayChips"' + (t.intradayChips ? ' checked' : '') + '></label>';
    bindDragGroups(pop);
  }
  function bindDragGroups(pop) {
    let dragGrp = ''; dragFrom = -1;
    const clearMarks = () => pop.querySelectorAll('.is-dragging, .is-drop-above, .is-drop-below').forEach((x) => x.classList.remove('is-dragging', 'is-drop-above', 'is-drop-below'));
    pop.querySelectorAll('[data-drag-grp]').forEach((row) => {
      const grp = row.dataset.dragGrp; const idx = Number(row.dataset.dragIdx);
      row.ondragstart = (e) => {
        if (e.target?.closest?.('input, button, select')) { e.preventDefault(); return; }
        dragGrp = grp; dragFrom = idx; row.classList.add('is-dragging');
        try { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', grp + ':' + idx); } catch (er) {}
      };
      row.ondragover = (e) => {
        if (dragFrom < 0 || dragGrp !== grp || dragFrom === idx) return;
        e.preventDefault();
        const r = row.getBoundingClientRect(); const above = e.clientY < r.top + r.height * 0.5;
        row.classList.toggle('is-drop-above', above); row.classList.toggle('is-drop-below', !above);
      };
      row.ondragleave = () => row.classList.remove('is-drop-above', 'is-drop-below');
      row.ondrop = (e) => {
        if (dragFrom < 0 || dragGrp !== grp) return;
        e.preventDefault();
        const from = dragFrom; dragFrom = -1; dragGrp = ''; clearMarks();
        if (from === idx) return;
        if (grp === 'main') commitTpl((m) => { m.mainOrder = moveOrder(m.mainOrder || MAIN_KEYS, from, idx); });
        else if (grp === 'sub') commitTpl((_m, su) => { su.paneOrder = moveOrder(su.paneOrder || SUB_KEYS, from, idx); });
        else if (grp === 'intra') {
          const t = stNow().settings?.tools || {};
          const nextOrd = moveOrder(Array.isArray(t.intradaySubOrder) ? t.intradaySubOrder : INTRA_SUB_KEYS, from, idx);
          const curSet = new Set(Array.isArray(t.intradaySub) ? t.intradaySub : ['vol']);
          store?.applySettings?.({ tools: { intradaySubOrder: nextOrd, intradaySub: nextOrd.filter((x) => curSet.has(x)) } });
        }
        render();
      };
      row.ondragend = () => { dragFrom = -1; dragGrp = ''; clearMarks(); };
    });
  }
  function renderLayers(pop) {
    const s = stNow(); const st = s.settings || {}; const t = st.tools || {}; const bg = st.bg || { on: false, cloud: true, anchors: true, tug: true };
    const vb = Number(s.visibleBars) || 60;
    const tpslOp = Number(t.tpslOp || 0.35); const alertsOn = t.alerts !== false;
    const kbdOn = lsGet(KBD_LS_KEY) === '1';
    const ck = (act, label, on, extra) => '<label class="klv2-pop-row"><span>' + esc(label) + '</span><input type="checkbox" data-act="' + act + '"' + (extra || '') + (on ? ' checked' : '') + '></label>';
    const seg = (act, items, curV) => '<div class="klv2-seg">' + items.map(([v, lb]) => '<button type="button" class="klv2-seg-btn' + (String(v) === String(curV) ? ' is-on' : '') + '" data-act="' + act + '" data-v="' + esc(v) + '">' + esc(lb) + '</button>').join('') + '</div>';
    pop.innerHTML = '<div class="klv2-pop-hd"><span>图层与视图</span><button type="button" class="klv2-mini-btn" data-act="close">✕</button></div>'
      + '<div class="klv2-pop-sec">分时图层</div>'
      + '<div class="klv2-pop-row"><label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="voldiff"' + (s.volDiffOn ? ' checked' : '') + '><span>同刻量比背景</span></label>' + seg('volbase', [['prev', '较昨日'], ['ma5', '较5日均']], s.volDiffBase) + '</div>'
      + ck('tool', '分时筹码峰', !!t.intradayChips, ' data-tk="intradayChips"')
      + '<div class="klv2-pop-sec">多空博弈（锚点 + 拔河）</div>'
      + '<div class="klv2-pop-row"><label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="bg_on"' + (bg.on ? ' checked' : '') + '><span>开启多空博弈</span></label><button type="button" class="klv2-mini-btn" data-act="tug_reset">重置拔河位置</button></div>'
      + '<div class="klv2-pop-grid">'
      + ck('bg_part', '强博弈锚点', bg.anchors !== false, ' data-part="anchors"')
      + ck('bg_part', '拔河微条（可拖动）', bg.tug !== false, ' data-part="tug"') + '</div>'
      + '<div class="klv2-pop-sec">主图叠加</div><div class="klv2-pop-grid">'
      + ck('tool', '复权事件', t.adjust !== false, ' data-tk="adjust"')
      + ck('tool', '买卖点', t.bs !== false, ' data-tk="bs"')
      + ck('tool', '持仓成本线', !!t.cost, ' data-tk="cost"')
      + ck('tool', '预警线', alertsOn, ' data-tk="alerts"')
      + ck('tool', '动能K染色', !!t.dn, ' data-tk="dn"')
      + ck('tool', '恶庄案发现场', !!t.dna, ' data-tk="dna"') + '</div>'
      + (t.chips ? '<div class="klv2-pop-row"><span>筹码口径</span>' + seg('chipbasis', [['free', '自由流通'], ['total', '总流通']], t.chipBasis || 'free') + '</div>'
        + '<div class="klv2-pop-row"><span>衰减 / 分布</span>' + seg('chipdecay', [[0.8, '慢'], [1, '标'], [1.2, '快']], Number(t.chipDecay) || 1)
        + seg('chipdist', [['hybrid', '混合'], ['triangle', '三角']], t.chipDist || 'hybrid') + '</div>' : '')
      + '<div class="klv2-pop-row"><label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-act="tool" data-tk="tpsl"' + (t.tpsl ? ' checked' : '') + '><span>止盈止损/条件单线</span></label>' + seg('tpslop', [[0.2, '淡'], [0.35, '中'], [0.55, '浓']], tpslOp) + '</div>'
      + '<div class="klv2-pop-sec">视图与操作</div>'
      + '<div class="klv2-pop-row"><span>图表质感</span>' + seg('cstyle', [['glass', '琉璃丝带'], ['vol', '量能色温'], ['classic', '经典']], t.chartStyle || 'glass') + '</div>'
      + '<div class="klv2-pop-row"><span>画布背景</span>' + seg('cbg', [['horz', '极简'], ['dots', '点阵'], ['none', '纯净'], ['grid', '网格']], t.canvasBg || 'horz') + '</div>'
      + '<div class="klv2-pop-row"><span>信息密度</span>' + seg('density', [['minimal', '极简'], ['standard', '标准'], ['rich', '丰富']], t.infoDensity || 'standard') + '</div>'
      + '<div class="klv2-pop-row"><span>默认显示根数</span>' + seg('vb', [[60, '60'], [120, '120'], [240, '240']], vb)
      + '<input class="klv2-input" style="width:52px;flex:0 0 52px;height:22px;padding:0 4px" type="number" min="5" max="2000" data-act="vb_in" value="' + vb + '"></div>'
      + ck('kbd', '纯键盘精灵模式（字母直搜，功能键改用 Alt+字母）', kbdOn);
  }
  function onPopClick(e) {
    const pop = document.getElementById(POP_ID);
    if (!pop || pop.dataset.owner !== 'ind_panel') return;
    const btn = e.target?.closest?.('button[data-act]'); if (!btn) return;
    e.stopPropagation(); const act = btn.dataset.act;
    if (act === 'close') return close();
    if (act === 'tpl') { store?.switchTpl?.(Number(btn.dataset.v)); return render(); }
    if (act === 'pure') return togglePure();
    if (act === 'param') { openParamKey = openParamKey === btn.dataset.k ? null : btn.dataset.k; return render(); }
    if (act === 'ty_mode') {
      const v = (btn.dataset.v === 'l2' || btn.dataset.v === 'kline') ? btn.dataset.v : 'auto';
      commitTpl((_m, su) => { su.tianyanP = Object.assign({ window: 60, period: 26 }, su.tianyanP || {}, { mode: v }); });
      return render();
    }
    if (act === 'delma') { commitTpl((m) => { m[btn.dataset.k]?.lines?.splice(Number(btn.dataset.i), 1); }); return render(); }
    if (act === 'addma') {
      const k = btn.dataset.k; const inp = pop.querySelector('input[data-addma-in="' + k + '"]');
      const p = Math.round(Number(inp?.value));
      if (!(p >= 1 && p <= 250)) { if (inp) inp.focus(); return; }
      commitTpl((m) => {
        const lines = m[k]?.lines;
        if (lines && !lines.some((l) => Number(l.period) === p)) lines.push({ label: 'MA' + p, period: p, color: MA_TOKENS[lines.length % MA_TOKENS.length], width: 1, visible: true });
      });
      return render();
    }
    if (act === 'volbase') { store?.setVolDiff?.(undefined, btn.dataset.v); return render(); }
    if (act === 'cstyle') { store?.applySettings?.({ tools: { chartStyle: btn.dataset.v || 'glass' } }); return render(); }
    if (act === 'cbg') { store?.applySettings?.({ tools: { canvasBg: btn.dataset.v || 'horz' } }); return render(); }
    if (act === 'tug_reset') { cb.onResetTugPos?.(); return; }
    if (act === 'density') { store?.applySettings?.({ tools: { infoDensity: btn.dataset.v || 'standard' } }); return render(); }
    if (act === 'tpslop') { store?.applySettings?.({ tools: { tpslOp: Number(btn.dataset.v) || 0.35 } }); return render(); }
    if (act === 'chipbasis') { store?.applySettings?.({ tools: { chipBasis: btn.dataset.v === 'total' ? 'total' : 'free' } }); return render(); }
    if (act === 'chipdecay') { store?.applySettings?.({ tools: { chipDecay: Number(btn.dataset.v) || 1 } }); return render(); }
    if (act === 'chipdist') { store?.applySettings?.({ tools: { chipDist: btn.dataset.v === 'triangle' ? 'triangle' : 'hybrid' } }); return render(); }
    if (act === 'vb') { store?.setVisibleBars?.(Number(btn.dataset.v)); return render(); }
  }
  function onPopChange(e) {
    const pop = document.getElementById(POP_ID);
    if (!pop || pop.dataset.owner !== 'ind_panel') return;
    const t = e.target; if (!t) return;
    const act = t.dataset.act; const p = t.dataset.p;
    if (act === 'm_on') { commitTpl((m) => { if (m[t.dataset.k]) m[t.dataset.k].enabled = t.checked; }); return render(); }
    if (act === 's_on') { commitTpl((_m, su) => { if (t.dataset.k === 'rsi') su.rsi.enabled = t.checked; else su[t.dataset.k] = t.checked; }); return render(); }
    if (act === 'is_on') {
      const tools = stNow().settings?.tools || {};
      const ord = Array.isArray(tools.intradaySubOrder) ? tools.intradaySubOrder : INTRA_SUB_KEYS;
      const set = new Set(Array.isArray(tools.intradaySub) ? tools.intradaySub : ['vol']);
      if (t.checked) set.add(t.dataset.k); else set.delete(t.dataset.k);
      store?.applySettings?.({ tools: { intradaySub: ord.filter((k) => set.has(k)) } });
      return render();
    }
    if (act === 'voldiff') { store?.setVolDiff?.(t.checked); return render(); }
    if (act === 'bg_on') {
      const cur = stNow().settings?.bg || {};
      const patch = (t.checked && cur.anchors === false && cur.tug === false)
        ? { on: true, anchors: true, tug: true } : { on: t.checked };
      store?.applySettings?.({ bg: patch }); return render();
    }
    if (act === 'bg_part') {
      const k = t.dataset.part;
      const cur = Object.assign({ anchors: true, tug: true }, stNow().settings?.bg || {});
      cur[k] = t.checked;
      store?.applySettings?.({ bg: { on: !!(cur.anchors || cur.tug), [k]: t.checked } }); return render();
    }
    if (act === 'tool') {
      const tk = t.dataset.tk;
      store?.applySettings?.({ tools: { [tk]: t.checked } });
      if (tk === 'bs' || tk === 'cost' || tk === 'tpsl') store?.setMarks?.({ [tk === 'tpsl' ? 'cond' : tk]: t.checked });
      return render();
    }
    if (act === 'vb_in') { store?.setVisibleBars?.(Number(t.value) || 60); return render(); }
    if (act === 'kbd') { lsSet(KBD_LS_KEY, t.checked ? '1' : '0'); store?.set?.({ kbdWizard: t.checked }); return; }
    if (!p) return;
    const k = t.dataset.k; const i = t.dataset.i != null ? Number(t.dataset.i) : -1; const f = t.dataset.f;
    commitTpl((m) => {
      const cfg = m[k]; if (!cfg) return;
      if (p === 'vis' && cfg.lines?.[i]) cfg.lines[i].visible = t.checked;
      else if (p === 'col' && cfg.lines?.[i]) cfg.lines[i].color = t.value;
      else if (p === 'per' && cfg.lines?.[i]) { const n = Math.max(1, Math.min(250, Math.round(Number(t.value) || 5))); cfg.lines[i].period = n; cfg.lines[i].label = 'MA' + n; }
      else if (p === 'wid' && cfg.lines?.[i]) cfg.lines[i].width = Math.max(1, Math.min(4, Math.round(Number(t.value) || 1)));
      else if (p === 'bper') cfg.period = Math.max(2, Math.min(120, Math.round(Number(t.value) || 20)));
      else if (p === 'bmult') cfg.multiplier = Math.max(0.5, Math.min(4, Number(t.value) || 2));
      else if (p === 'bcol' && f) cfg.colors[f] = t.value;
      else if (p === 'bwid' && f) { if (!cfg.widths) cfg.widths = { upper: 1, middle: 1, lower: 1 }; cfg.widths[f] = Math.max(1, Math.min(4, Math.round(Number(t.value) || 1))); }
      else if (p === 'stper') cfg.period = Math.max(1, Math.min(200, Math.round(Number(t.value) || 10)));
      else if (p === 'stmult') cfg.mult = Math.max(0.1, Math.min(20, Number(t.value) || 3));
      else if (p === 'stsrc') cfg.src = Number(t.value) | 0;
      else if (p === 'statr') cfg.atrAlgo = Number(t.value) | 0;
      else if (p === 'stalpha') cfg.alpha = Math.max(0.1, Math.min(1, Number(t.value) || 1));
      else if (p === 'chck' && f) cfg[f] = t.checked;
      else if (p === 'chnum' && f) cfg[f] = Math.max(2, Math.min(f === 'mergeWidth' ? 40 : 10, Math.round(Number(t.value) || 3)));
      else if (p === 'chsel' && f) cfg[f] = (f === 'bspRange' || f === 'bspAnchor') ? t.value : (Number(t.value) | 0);
    });
    if (p === 'per') render();
  }
  function onDocDown(e) {
    if (!kind) return;
    const pop = document.getElementById(POP_ID);
    const t = e.target;
    if (pop && t && pop.contains(t)) return;
    if (anchorEl && t && anchorEl.contains(t)) return;
    close();
  }
  function onDocKey(e) {
    if (e.key === 'Escape' && isOpen()) { e.preventDefault(); e.stopPropagation(); close(); }
  }
  function ensureDocBind() {
    if (docBound || typeof document === 'undefined') return;
    docBound = true;
    document.addEventListener('pointerdown', onDocDown, true);
    document.addEventListener('keydown', onDocKey, true);
  }
  function render() {
    const pop = ensurePop(); if (!pop || !kind) return;
    pop.dataset.owner = 'ind_panel';
    if (kind === 'indicators') renderIndicators(pop);
    else if (kind === 'intraday') renderIntradayIndicators(pop);
    else if (kind === 'layers') renderLayers(pop);
    pop.hidden = false;
    pop.onclick = onPopClick;
    pop.onchange = onPopChange;
    clampUnder(pop, anchorEl);
  }
  function openKind(nextKind, anchor) {
    if (isOpen() && kind === nextKind) { close(); return false; }
    ensureDocBind();
    kind = nextKind; anchorEl = anchor || null;
    render(); return true;
  }
  function close() {
    kind = null; anchorEl = null; openParamKey = null;
    if (typeof document === 'undefined') return;
    const pop = document.getElementById(POP_ID);
    if (pop && pop.dataset.owner === 'ind_panel') { pop.hidden = true; pop.innerHTML = ''; pop.dataset.owner = ''; pop.onclick = null; pop.onchange = null; }
  }
  function isOpen() {
    if (!kind || typeof document === 'undefined') return false;
    const pop = document.getElementById(POP_ID);
    return !!(pop && !pop.hidden && pop.dataset.owner === 'ind_panel');
  }
  function hasActiveLayers() {
    const st = stNow().settings || {}; const t = st.tools || {}; const bg = st.bg || {};
    return !!(t.intradayChips || t.cost || t.tpsl || t.dn || t.dna || bg.on);
  }
  function destroy() {
    close();
    if (docBound && typeof document !== 'undefined') {
      document.removeEventListener('pointerdown', onDocDown, true);
      document.removeEventListener('keydown', onDocKey, true);
      docBound = false;
    }
  }
  return {
    openIndicators: (el) => openKind('indicators', el),
    openIntradayIndicators: (el) => openKind('intraday', el),
    openLayers: (el) => openKind('layers', el),
    close, isOpen, activeKind: () => (isOpen() ? kind : null), hasActiveLayers, destroy,
  };
}
