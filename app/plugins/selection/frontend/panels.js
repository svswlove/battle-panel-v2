// 选股卡内联设置托盘（股票池 / 流通市值 / 主线等级滑块 / 个股等级滑块 / 形态 / KDJ / 均线 / 长短期 / 选股池）
import { POOLS, LS_MCAP } from './css.js';
import { esc } from './cells.js';
import { maDefaultJ, normMcap } from './prefs.js';
import { stepByIdx, stepSliderIndex, renderDualGradePopoverHtml, syncDualGradePopoverDom } from './grade_slider.js';

const POOL_PRESETS = [
  { key: 'main', label: '仅主板', pools: ['mainboard'] }, { key: 'main_cy', label: '主板+创', pools: ['mainboard', 'chinext'] },
  { key: 'all_nost', label: '全A去ST', pools: ['mainboard', 'chinext', 'star', 'bse'] }, { key: 'all', label: '全选', pools: ['mainboard', 'chinext', 'star', 'bse', 'st'] },
];
const MCAP_PRESETS = [
  { key: 'none', label: '不限', min: '', max: '' }, { key: 'ge40', label: '≥40亿', min: '40', max: '', ge40: true },
  { key: '40-300', label: '40–300亿', min: '40', max: '300' }, { key: '50-500', label: '50–500亿', min: '50', max: '500' },
  { key: '100-', label: '≥100亿', min: '100', max: '' },
];
const KDJ_PRESETS = [{ key: 'off', label: '不限', val: null }, { key: '0', label: 'J<0', val: 0 }, { key: '13', label: 'J<13', val: 13 }, { key: '50', label: 'J<50', val: 50 }, { key: '80', label: 'J<80', val: 80 }];
const MA_PRESETS = [{ key: 'off', label: '不限', val: null }, { key: '1.000', label: '严格 1.000', val: 1.0 }, { key: '0.995', label: '默认 0.995', val: 0.995 }, { key: '0.985', label: '宽松 0.985', val: 0.985 }];
const PIN_PRESETS = [{ key: 'off', label: '不限', lo: null, hi: null }, { key: '80,30', label: '默认 ≥80/≤30', lo: 80, hi: 30 }, { key: '85,25', label: '更严 ≥85/≤25', lo: 85, hi: 25 }];
const MCAP_MAP = { none: ['', ''], '40-300': ['40', '300'], '50-500': ['50', '500'], '100-': ['100', ''] };

export const POOL_PRESET_MAP = Object.fromEntries(POOL_PRESETS.map((p) => [p.key, p.pools]));
const presetsBar = (list, attrFn, isOnFn) => `<div class="sel-presets">${list.map((p) => `<button type="button" class="sel-preset${isOnFn(p) ? ' on' : ''}" ${attrFn(p)}>${esc(p.label)}</button>`).join('')}</div>`;

export function createPanelRenderer({ S, P, maOf, gfOf, groupOf, countGradeSliderHit, top30StrategyOptions, top30DefaultStrats, top30SelectedStrats, isTop30Custom }) {
  const samePools = (arr) => (gfOf(S.group).pools || []).slice().sort().join(',') === arr.slice().sort().join(',');
  const poolPresetsHtml = () => presetsBar(POOL_PRESETS, (p) => `data-pool-preset="${p.key}"`, (p) => samePools(p.pools));
  const poolChecksHtml = () => { const onSet = new Set(gfOf(S.group).pools || []); return `<div class="sel-opts">${POOLS.map((p) => `<label class="sel-opt" title="${esc(p.hint)}"><input type="checkbox" data-poolopt="${p.key}"${onSet.has(p.key) ? ' checked' : ''}><span>${esc(p.label)}</span></label>`).join('')}</div>`; };
  const mcapControlsHtml = () => {
    const curMin = S.mcap.min === '' ? '' : String(S.mcap.min), curMax = S.mcap.max === '' ? '' : String(S.mcap.max);
    return presetsBar(MCAP_PRESETS, (p) => (p.ge40 ? 'data-act="mcap-ge40"' : `data-mcap-preset="${p.key}"`), (p) => curMin === p.min && curMax === p.max)
      + `<div class="sel-frow"><span class="sel-fpair"><label>流通市值</label><input type="number" step="10" min="0" data-mcap="min" placeholder="下限" value="${esc(curMin)}" aria-label="流通市值下限"><span>–</span><input type="number" step="10" min="0" data-mcap="max" placeholder="上限" value="${esc(curMax)}" aria-label="流通市值上限"><span>亿</span></span><button type="button" class="sel-mini" data-act="mcap-apply">应用</button></div>`;
  };
  const kdjPresetsHtml = (m) => presetsBar(KDJ_PRESETS, (p) => `data-kdj-preset="${p.key}"`, (p) => p.val === null ? !m.kdjOn : (m.kdjOn && Math.abs(Number(m.jMax) - p.val) < 1e-6));
  const maPresetsHtml = (m) => presetsBar(MA_PRESETS, (p) => `data-ma-preset="${p.key}"`, (p) => p.val === null ? !m.maOn : (m.maOn && Math.abs(Number(m.shortOverLong) - p.val) < 1e-6 && Math.abs(Number(m.closeOverLong) - p.val) < 1e-6));
  const pinPresetsHtml = () => presetsBar(PIN_PRESETS, (p) => `data-pin-preset="${p.key}"`, (p) => p.lo === null ? !P.pin.on : (P.pin.on && Number(P.pin.longMin) === p.lo && Number(P.pin.shortMax) === p.hi));
  const sigChecksHtml = (sigs) => {
    const cur = P.sigs && P.sigs[S.group], on = (c) => !Array.isArray(cur) || cur.includes(c);
    return `<div class="sel-opts">${sigs.map((x) => `<label class="sel-opt" title="${esc(x.desc || x.code)}"><input type="checkbox" data-sigopt="${esc(x.code)}"${on(x.code) ? ' checked' : ''}><span>${esc(x.label)} · ${esc(x.desc || x.code)}</span></label>`).join('')}</div>`
      + '<div class="sel-frow"><button type="button" class="sel-mini" data-act="sig-all">全选</button><button type="button" class="sel-mini" data-act="sig-none">清空</button></div>';
  };
  const top30StratsHtml = () => {
    const opts = top30StrategyOptions(), sel = top30SelectedStrats(), def = top30DefaultStrats(), selSet = new Set(sel);
    const sameList = (a, b) => a.length === b.length && a.every((x) => b.includes(x));
    const noNeedle = def.filter((k) => k !== '单针'), allKeys = opts.map((o) => o.key);
    const presets = [
      { key: 'default', label: `默认${def.length}战法`, on: !isTop30Custom() },
      ...(def.includes('单针') ? [{ key: 'no-needle', label: '不含单针', on: sameList(sel, noNeedle) }] : []),
      ...(allKeys.length > def.length ? [{ key: 'all', label: '全选策略', on: sameList(sel, allKeys) }] : []),
      { key: 'none', label: '清空', on: !sel.length },
    ];
    const core = opts.filter((o) => o.isCore || o.inTop30 > 0), extra = opts.filter((o) => !(o.isCore || o.inTop30 > 0));
    const renderList = (list) => `<div class="sel-opts">${list.map((o) => {
      const cntTxt = o.inTop30 > 0 ? `原${o.inTop30} / 今日${o.count}` : `今日${o.count}`;
      return `<label class="sel-opt" title="${esc(`${o.name} · ${cntTxt}`)}"><input type="checkbox" data-top30-strat="${esc(o.key)}"${selSet.has(o.key) ? ' checked' : ''}><span>${esc(o.name)} <b class="mut">(${esc(cntTxt)})</b></span></label>`;
    }).join('')}</div>`;
    return presetsBar(presets, (p) => `data-top30-preset="${p.key}"`, (p) => p.on)
      + (core.length ? `<div class="sel-frow"><label>核心战法</label></div>${renderList(core)}` : '')
      + (extra.length ? `<div class="sel-frow"><label>扩展战法（勾选即纳入精选池）</label></div>${renderList(extra)}` : '');
  };

  const panelHtml = () => {
    const kind = S.panel;
    if (!kind) return '';
    if (kind === 'slots' && S.slotsCtl) return S.slotsCtl.panelHtml();
    const d = S.data || {}, m = maOf(S.group), sigs = (d.group_sigs || {})[S.group] || [], gfNow = gfOf(S.group);
    const grpTitle = ((groupOf(S.group) || {}).name) || S.group || '';
    const wrap = (title, note, body, extra = '') => `<div class="sel-panel"><div class="sel-panel-hd"><b>${esc(title)}</b>${note ? `<span class="n">${esc(note)}</span>` : ''}<span class="sel-panel-acts">${extra}<button type="button" class="sel-mini" data-act="panel-close">关闭</button></span></div>${body}</div>`;
    if (kind === 'pool') return wrap('股票池', '不选任一板块＝不显示任何票', `${poolPresetsHtml()}${poolChecksHtml()}<div class="sel-hint">含 ST 必须同时选板块；未勾「含ST」时剔除 ST/*ST。板块归属按代码前缀判定：主板 60/00、创业板 30、科创板 688、北交所 92。</div>`);
    if (kind === 'mcap') return wrap('流通市值筛选', '按流通市值剔除过小庄股或超大盘', `${mcapControlsHtml()}<div class="sel-hint">设了上下限时，缺流通市值字段的标的一律滤除（不猜值）。点击「≥40亿」可一键切换防小盘噪音。</div>`);
    if (kind === 'top30strats') {
      return wrap('精选Top30 参与策略', '自由勾选哪些战法进入精选观察池，取消后自动按打分重排补位',
        `${top30StratsHtml()}<div class="sel-hint">默认采用精纯 5 战法（B1/B2/B3/砖形图/单针）。取消不熟悉的战法（如单针）后，其余已选战法仍按同等体检门（市值≥40亿、非ST/北交所/走坏C/高位OX）与打分自动补位；也可勾选扩展战法一并纳入。不勾＝如实为空。</div>`);
    }
    if (kind === 'sig') return wrap(`显示形态 · ${grpTitle}`, '不勾＝一种都不显示（如实空，不回退全开）', sigChecksHtml(sigs));
    if (kind === 'kdj') {
      return wrap(`KDJ 过滤 · ${S.group || ''}`, `单层直选 · 选预设或填阈值即启用，点「不限」关闭（默认 J<${maDefaultJ(S.group)}）`, `${kdjPresetsHtml(m)}<div class="sel-frow"><label>J 上限</label><input type="number" step="0.5" data-kdj="jMax" value="${esc(m.jMax)}"></div><div class="sel-hint">缺 J 值即判不通过，不插值、不补 0。${S.group === '周B1' ? '周线组默认 <b>0</b>。' : ''}</div>`);
    }
    if (kind === 'ma') {
      return wrap(`均线过滤 · ${S.group || ''}`, '单层直选 · 选预设或填系数即启用，点「不限」关闭（默认 0.995）', `${maPresetsHtml(m)}<div class="sel-frow"><span class="sel-fpair"><label>白线 ≥ 黄线 ×</label><input type="number" step="0.001" data-ma="shortOverLong" value="${esc(m.shortOverLong)}"></span><span class="sel-fpair"><label>收盘 ≥ 黄线 ×</label><input type="number" step="0.001" data-ma="closeOverLong" value="${esc(m.closeOverLong)}"></span></div><div class="sel-hint">白线＝短期均线 · 黄线＝长期均线；缺值判不通过。</div>`);
    }
    if (kind === 'pin') {
      return wrap(`单针长短期过滤（${P.pin.on ? `≥${P.pin.longMin}/≤${P.pin.shortMax}` : '不限'}）`, '单层直选 · 选预设或填阈值即启用，点「不限」关闭',
        `${pinPresetsHtml()}<div class="sel-frow"><span class="sel-fpair"><label>长 RSV ≥</label><input type="number" step="1" data-pin="longMin" value="${esc(P.pin.longMin)}"></span><span class="sel-fpair"><label>短 RSV ≤</label><input type="number" step="1" data-pin="shortMax" value="${esc(P.pin.shortMax)}"></span></div><div class="sel-hint">提示：黄金针内置长≥79/短≤30，设过严会滤掉大部分白金针。</div>`);
    }
    if (kind === 'poolview') {
      const pool = S.pool || {}, items = (pool.items || []).slice().sort((a, b) => (a.order || 0) - (b.order || 0)), slots = pool.slots || [];
      const cur = pool.is_current !== false;
      const bar = slots.length ? `<span class="sel-hint" style="margin:0">近 ${slots.length} 个收盘日：</span>${slots.map((s) => `<button type="button" class="sel-slot${s.date === pool.date ? ' on' : ''}" data-slot="${esc(s.date)}" title="${esc(s.date)} · ${s.count} 只">${esc(String(s.date || '').slice(5))}<i>${s.count}</i></button>`).join('')}` : '<span class="sel-hint" style="margin:0">还没有快照（每天收盘后自动固化当日名单）。</span>';
      const list = items.length ? items.map((x) => `<div class="sel-pitem"><span class="nm">${esc(x.name || x.code)}</span><span class="mut">${esc(String(x.code || '').split('.')[0])}</span><span class="mut">${esc(x.group || '—')}</span><span class="mut">${esc(String(x.added_at || '').slice(5, 16))}</span>` + (cur ? '<button type="button" class="sel-star on" data-pool="' + esc(x.code) + '" title="从选股池移出（需二次点击）">×</button>' : '<span class="mut">—</span>') + '</div>').join('') : '<span class="sel-hint">该收盘日没有名单。</span>';
      return wrap(`选股池 · ${pool.date || d.date || '—'}（${items.length} 只）`, `最多保留 ${pool.keep || 5} 个收盘日快照`, `<div class="sel-slots">${bar}</div><div class="sel-hint">${esc(pool.is_current === false ? `这是「${pool.date || '—'}」的历史名单（非今日，只读不可移出）；当日名单保留不清零。` : '这是当日精筛名单；结果表行尾 ☆ 可随时加票。')}</div><div class="sel-plist">${list}</div>`);
    }
    return '';
  };

  const countComboGradeHit = () => {
    const gfNow = gfOf(S.group), curMl = gfNow.mlMinGrade || '', curStk = gfNow.stkMinGrade || '';
    const hitRes = countGradeSliderHit('mlgrade', curMl);
    if (!curStk) return { hit: hitRes.hit, total: hitRes.total };
    const g = S.group, hadGroup = !!(P.byGroup && Object.prototype.hasOwnProperty.call(P.byGroup, g));
    const prev = hadGroup ? { ...P.byGroup[g] } : null, prevGf = S.gradeFilter;
    if (hadGroup) P.byGroup[g].stkMinGrade = '';
    const totalRes = countGradeSliderHit('mlgrade', '');
    if (hadGroup) P.byGroup[g] = prev;
    S.gradeFilter = prevGf;
    return { hit: hitRes.hit, total: totalRes.total };
  };
  const placeGradePop = () => {
    const pop = S.el.gradePop;
    if (!pop || S.panel !== 'grade' || !S.fbarOpen) return;
    const anchor = S.el.fbar && S.el.fbar.querySelector('[data-panel="grade"]');
    if (!anchor || !S.el.wrap) return;
    const ar = anchor.getBoundingClientRect(), wr = S.el.wrap.getBoundingClientRect();
    if (ar.width && wr.width) {
      const left = Math.max(0, Math.min(ar.left - wr.left, Math.max(0, wr.width - 372)));
      pop.style.left = `${Math.round(left)}px`;
      pop.style.top = `${Math.round(ar.bottom - wr.top + 6)}px`;
    } else {
      pop.style.left = '10px';
      pop.style.top = '0px';
    }
  };
  const paintPanels = () => {
    if (S.panel === 'grade' && S.fbarOpen && S.el.gradePop) {
      S.el.panels.hidden = true;
      if (S.html.panels !== '') { S.html.panels = ''; S.el.panels.innerHTML = ''; }
      const gfNow = gfOf(S.group), { hit, total } = countComboGradeHit();
      const gHtml = renderDualGradePopoverHtml(gfNow.mlMinGrade, gfNow.stkMinGrade, hit, total);
      if (S.html.gradePop !== gHtml) { S.html.gradePop = gHtml; S.el.gradePop.innerHTML = gHtml; }
      S.el.gradePop.hidden = false;
      placeGradePop();
      return;
    }
    if (S.el.gradePop) S.el.gradePop.hidden = true;
    const html = panelHtml();
    if (S.html.panels !== html) { S.html.panels = html; S.el.panels.innerHTML = html; }
    S.el.panels.hidden = !html;
  };
  const syncActiveSliderPanel = () => {
    if (S.panel !== 'grade' || !S.el.gradePop) return false;
    const gfNow = gfOf(S.group), { hit, total } = countComboGradeHit();
    return syncDualGradePopoverDom(S.el.gradePop, gfNow.mlMinGrade, gfNow.stkMinGrade, hit, total);
  };
  return { paintPanels, syncActiveSliderPanel, placeGradePop };
}

export function createPanelActions({ S, P, maOf, gfOf, setGf, pr, top30StrategyOptions, top30DefaultStrats, top30SelectedStrats, savePrefs, writeMa, showToast, repaint, setPanel }) {
  const commit = (keepPanel) => { savePrefs(); S.el.vp.scrollTop = 0; repaint(keepPanel); if (keepPanel && pr.syncActiveSliderPanel) pr.syncActiveSliderPanel(); };
  const applyGradeSlider = (kind, nextVal) => {
    const gfNow = gfOf(S.group), curVal = kind === 'mlgrade' ? gfNow.mlMinGrade : gfNow.stkMinGrade;
    if (curVal === nextVal) { if (pr.syncActiveSliderPanel) pr.syncActiveSliderPanel(); return; }
    setGf(S.group, kind === 'mlgrade' ? { mlMinGrade: nextVal } : { stkMinGrade: nextVal });
    savePrefs(); S.el.vp.scrollTop = 0; repaint(true);
    if (pr.syncActiveSliderPanel) pr.syncActiveSliderPanel();
  };
  const applyTop30Strats = (nextArr, keepPanel) => {
    const opts = top30StrategyOptions(), order = opts.map((o) => o.key), def = top30DefaultStrats();
    const set = new Set(Array.isArray(nextArr) ? nextArr : []);
    const ordered = order.length ? order.filter((k) => set.has(k)) : Array.from(set);
    const sameDef = ordered.length === def.length && ordered.every((k) => def.includes(k));
    P.top30Strats = sameDef ? null : ordered;
    commit(!!keepPanel);
  };
  const applyMcap = (explicitMin, explicitMax, keepPanel) => {
    const parseVal = (v) => (v === '' || v == null ? NaN : parseFloat(v));
    let loV, hiV;
    if (explicitMin !== undefined || explicitMax !== undefined) { loV = parseVal(explicitMin); hiV = parseVal(explicitMax); }
    else { const lo = S.el.panels.querySelector('[data-mcap="min"]'), hi = S.el.panels.querySelector('[data-mcap="max"]'); loV = lo ? parseFloat(lo.value) : NaN; hiV = hi ? parseFloat(hi.value) : NaN; }
    S.mcap = normMcap({ min: isFinite(loV) ? loV : '', max: isFinite(hiV) ? hiV : '' });
    try { localStorage.setItem(LS_MCAP, JSON.stringify(S.mcap)); } catch (e) { /* ignore */ }
    setGf(S.group, { mcap: { ...S.mcap } }); commit(!!keepPanel);
  };
  S.applyMcap = applyMcap;

  const clearFilter = (key) => {
    if (S.clearPcFilter && S.clearPcFilter(key)) return;
    if (key === 'mcap') return applyMcap('', '');
    if (key === 'kdj' || key === 'ma') { writeMa({ [key === 'kdj' ? 'kdjOn' : 'maOn']: false }); S.el.vp.scrollTop = 0; repaint(); return; }
    const mut = {
      pool: () => setGf(S.group, { pools: POOLS.map((p) => p.key) }),
      mlgrade: () => setGf(S.group, { mlMinGrade: '' }),
      stkgrade: () => setGf(S.group, { stkMinGrade: '' }),
      mlrole: () => setGf(S.group, { mlRole: false }),
      sig: () => { delete P.sigs[S.group]; },
      ntype: () => setGf(S.group, { ntype: { on: false } }),
      zgclean: () => setGf(S.group, { zgClean: false }),
      pconly: () => setGf(S.group, { pcOnly: false }),
      pin: () => { P.pin.on = false; },
      top30strats: () => { P.top30Strats = null; },
    }[key];
    if (mut) mut();
    commit();
  };
  const resetAllFilters = () => {
    S.mcap = { min: '', max: '' };
    try { localStorage.setItem(LS_MCAP, JSON.stringify(S.mcap)); } catch (e) { /* ignore */ }
    setGf(S.group, { pools: POOLS.map((p) => p.key), mcap: { min: '', max: '' }, mlMinGrade: '', stkMinGrade: '', mlRole: false, ntype: { on: false }, zgClean: true, pcOnly: false });
    if (S.mode === 'pc' && typeof S.resetPcControls === 'function') S.resetPcControls();
    if (S.group === '单针') P.pin.on = false;
    delete P.sigs[S.group];
    if (S.group === '精选Top30') P.top30Strats = null;
    if (S.mode !== 'pc') {
      const mCur = { ...maOf(S.group), kdjOn: false, maOn: false }; P.maBy = P.maBy || {}; P.maBy[S.group] = mCur;
      if (S.group === 'B1') P.ma = { ...(P.ma || {}), ...mCur };
    }
    commit(); showToast(`已重置「${S.group || '当前'}」筛选条件`);
  };

  const ACTS = {
    'panel-close': () => setPanel(''),
    'mcap-apply': () => applyMcap(),
    'reset-all': resetAllFilters,
    'mcap-ge40': () => applyMcap((String(S.mcap.min) === '40' && S.mcap.max === '') ? '' : '40', ''),
    'sig-all': () => { delete P.sigs[S.group]; commit(); },
    'sig-none': () => { P.sigs[S.group] = []; commit(); },
    'top30-reset': () => { P.top30Strats = null; commit(); },
    'toggle-lp-watch': () => { S.showLpWatch = !S.showLpWatch; S.el.vp.scrollTop = 0; S.html.regime = null; S.html.empty = null; repaint(true); },
  };

  const handleFilterClick = (t) => {
    const gsBtn = t.closest('[data-grade-step]');
    if (gsBtn) {
      const [kind, idxStr] = String(gsBtn.getAttribute('data-grade-step') || '').split(':');
      if (kind === 'mlgrade' || kind === 'stkgrade') { applyGradeSlider(kind, stepByIdx(kind, Number(idxStr)).val); return true; }
    }
    const tog = t.closest('[data-toggle]');
    if (tog) {
      const k = tog.getAttribute('data-toggle'), gfNow = gfOf(S.group);
      const togMap = {
        mlrole: () => { setGf(S.group, { mlRole: !gfNow.mlRole }); commit(S.panel === 'grade'); },
        zgclean: () => { setGf(S.group, { zgClean: !(gfNow.zgClean !== false) }); commit(S.panel === 'grade'); },
        pconly: () => { setGf(S.group, { pcOnly: !gfNow.pcOnly }); commit(S.panel === 'grade'); },
        ntype: () => { setGf(S.group, { ntype: { on: !(gfNow.ntype && gfNow.ntype.on) } }); commit(S.panel === 'grade'); },
      };
      if (togMap[k]) { togMap[k](); return true; }
    }
    const pan = t.closest('[data-panel]'); if (pan) { setPanel(pan.getAttribute('data-panel')); return true; }
    const clrF = t.closest('[data-clear-filter]'); if (clrF) { clearFilter(clrF.getAttribute('data-clear-filter')); return true; }
    const pp = t.closest('[data-pool-preset]'); if (pp) { const arr = POOL_PRESET_MAP[pp.getAttribute('data-pool-preset')]; if (arr) { setGf(S.group, { pools: arr.slice() }); commit(true); } return true; }
    const tp = t.closest('[data-top30-preset]');
    if (tp) {
      const k = tp.getAttribute('data-top30-preset'), def = top30DefaultStrats(), all = top30StrategyOptions().map((o) => o.key);
      if (k === 'default') applyTop30Strats(def, true);
      else if (k === 'no-needle') applyTop30Strats(def.filter((x) => x !== '单针'), true);
      else if (k === 'all') applyTop30Strats(all, true);
      else if (k === 'none') applyTop30Strats([], true);
      return true;
    }
    const mp = t.closest('[data-mcap-preset]'); if (mp) { const mv = MCAP_MAP[mp.getAttribute('data-mcap-preset')]; if (mv) applyMcap(mv[0], mv[1], true); return true; }
    const kp = t.closest('[data-kdj-preset]'); if (kp) { const k = kp.getAttribute('data-kdj-preset'); if (k === 'off') writeMa({ kdjOn: false }); else { const v = parseFloat(k); if (isFinite(v)) writeMa({ jMax: v, kdjOn: true }); } S.el.vp.scrollTop = 0; repaint(false); return true; }
    const map = t.closest('[data-ma-preset]'); if (map) { const k = map.getAttribute('data-ma-preset'); if (k === 'off') writeMa({ maOn: false }); else { const v = parseFloat(k); if (isFinite(v)) writeMa({ shortOverLong: v, closeOverLong: v, maOn: true }); } S.el.vp.scrollTop = 0; repaint(false); return true; }
    const pinp = t.closest('[data-pin-preset]'); if (pinp) { const k = pinp.getAttribute('data-pin-preset'); if (k === 'off') { P.pin.on = false; commit(false); } else { const [lo, hi] = String(k || '').split(',').map(parseFloat); if (isFinite(lo) && isFinite(hi)) { Object.assign(P.pin, { longMin: lo, shortMax: hi, on: true }); commit(false); } } return true; }
    const act = t.closest('[data-act]');
    if (!act) return false;
    const a = act.getAttribute('data-act');
    if (a === 'mcap-ge40') { applyMcap((String(S.mcap.min) === '40' && S.mcap.max === '') ? '' : '40', '', true); return true; }
    if (!ACTS[a]) return false;
    ACTS[a](); return true;
  };
  const handleFilterInput = (t) => {
    const kind = t && t.getAttribute ? t.getAttribute('data-grade-slider') : '';
    if (kind === 'mlgrade' || kind === 'stkgrade') {
      applyGradeSlider(kind, stepByIdx(kind, Number(t.value)).val);
      return true;
    }
    return false;
  };
  const handleFilterChange = (t) => {
    if (handleFilterInput(t)) return;
    const g = (a) => t.getAttribute(a);
    if (g('data-poolopt')) { const set = new Set(gfOf(S.group).pools || []); set[t.checked ? 'add' : 'delete'](g('data-poolopt')); setGf(S.group, { pools: POOLS.map((p) => p.key).filter((k) => set.has(k)) }); return commit(true); }
    if (g('data-top30-strat')) {
      const key = g('data-top30-strat'), cur = new Set(top30SelectedStrats());
      cur[t.checked ? 'add' : 'delete'](key);
      return applyTop30Strats(Array.from(cur), true);
    }
    if (g('data-sigopt')) {
      const sigs = ((S.data || {}).group_sigs || {})[S.group] || [], cur = new Set(Array.isArray(P.sigs[S.group]) ? P.sigs[S.group] : sigs.map((x) => x.code));
      cur[t.checked ? 'add' : 'delete'](g('data-sigopt'));
      if (cur.size === sigs.length) delete P.sigs[S.group]; else P.sigs[S.group] = sigs.map((x) => x.code).filter((c) => cur.has(c));
      return commit(true);
    }
    if (g('data-kdj')) { const v = parseFloat(t.value); if (isFinite(v)) writeMa({ jMax: v, kdjOn: true }); return repaint(true); }
    if (g('data-ma')) { const v = parseFloat(t.value); if (isFinite(v)) writeMa({ [g('data-ma')]: v, maOn: true }); return repaint(true); }
    if (g('data-pin')) { const v = parseFloat(t.value); if (isFinite(v)) { P.pin[g('data-pin')] = v; P.pin.on = true; } savePrefs(); return repaint(true); }
    if (g('data-mcap')) applyMcap(undefined, undefined, true);
  };
  const handleFilterKeydown = (ev) => {
    const t = ev && ev.target;
    if (!t || !t.getAttribute) return;
    const sliderKind = t.getAttribute('data-grade-slider') || (t.getAttribute('data-grade-step') || '').split(':')[0];
    if (sliderKind === 'mlgrade' || sliderKind === 'stkgrade') {
      const gfNow = gfOf(S.group), curVal = sliderKind === 'mlgrade' ? gfNow.mlMinGrade : gfNow.stkMinGrade;
      const nextVal = stepSliderIndex(sliderKind, curVal, ev.key);
      if (nextVal !== null) { ev.preventDefault(); applyGradeSlider(sliderKind, nextVal); return; }
    }
    if (ev.key === 'Enter' && t.getAttribute('data-mcap')) { ev.preventDefault(); applyMcap(); }
  };
  return { applyMcap, applyGradeSlider, handleFilterClick, handleFilterInput, handleFilterChange, handleFilterKeydown };
}
