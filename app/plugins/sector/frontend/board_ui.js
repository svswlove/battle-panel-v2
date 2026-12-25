// sector 卡片 · 工具条、筛选条、双滑块、搜索下拉、主画布与悬浮提示
import { el, seg, buildPanel, renderDirectory, esc } from './board.js';
import { LEVEL_NAME } from './compute.js';
import { vizRows, renderGrid, renderQuad } from './views.js';
import { renderMainlineView } from './mainline_view.js';
import { ensureConceptMap, syncConceptCatalog, conceptMatchesFor } from './detail_render.js';

const FOOT_HTML = '<b>口径</b>：板块 = 同花顺 THS 行业（二级 / 三级）+ 概念；活跃市值涨跌幅 = 0AMV 引擎（<b>不复权</b>）环比；真实涨跌幅 = THS 板块指数环比（<b>沪深全A 例外</b>：走通达信 <b>880008 全A等权</b>日线，与实时卡/同花顺一致）。<b>权重</b> = 板块活跃市值 ÷ 大盘活跃市值；<b>权重变化</b> 单位 <b>pp</b>（百分点，非 %）；<b>活跃涨跌</b> = 活跃市值区间涨跌幅（%）。<br><b>读法</b>：<b>权重变化</b> = 板块在活跃市值总量里的<b>份额迁移</b>（<b>相对</b>量：正 = 比大盘强，<b>不等于上涨</b>，也不等于钱流入）；<b>活跃涨跌</b> 答「该板块自己涨跌多少」（<b>绝对</b>）。<b>方向由同一个数决定</b>：权重变化为正 ⇔ 活跃涨跌 > 大盘活跃涨跌，所以「权重涨 + 活跃跌」只在<b>大盘活跃市值下跌</b>时出现，不是独立结构信号。　<b>在榜</b> = 近 30 交易日进过同侧榜（前 / 后 10%）的天数。<br><b>主线徽标</b>：基于 0AMV 主线状态机（<b>主升</b> / <b>回调</b> / <b>观察</b> / <b>走坏</b>；非主线不标），悬停可看分级、在池天数与入出池依据；点顶部「主线池」可看全市场主线与龙头/中军明细。<br><b>概念口径区分</b>：本页「概念」层为<b>同花顺概念板块活跃市值迁移与主力资金异动榜</b>（含 999 自建映射）；若需查看核心题材催化演进、<b>上游→中游→下游产业链映射</b>与题材多股并列看盘，请点行内/详情卡「题材图谱 / 图谱 ›」徽标或顶部子标签前往「题材图谱 · 产业链追踪」。';
const LV_TAG = { L1: '一级', L2: '二级', L3: '三级', CONCEPT: '概念' };
const GROUP_ORDER = ['题材', '风格', '政策区域', '自建'];

export function buildCardDom(c) {
  const root = (c.root = el('div', { class: 'sector-card' }));
  c.controls = el('div', { class: 'controls' });
  const row1 = el('div', { class: 'ctrl-row sec-topbar' }), topL = el('div', { class: 'sec-top-l' });
  topL.append((c.viewSeg = el('span')), (c.levelSeg = el('span')));
  c.boardCtrls = el('div', { class: 'sec-board-ctrls' }); c.searchBox = el('div', { class: 'searchbox' });
  c.searchInput = el('input', {
    type: 'search', placeholder: '搜索板块 / 概念…', 'aria-label': '搜索板块或概念', autocomplete: 'off',
    oninput: () => c._onSearch(), onfocus: () => c._onSearch(), onblur: () => setTimeout(() => { if (c.searchDrop) c.searchDrop.hidden = true; }, 140),
  });
  c.searchBox.append(c.searchInput, (c.searchDrop = el('div', { class: 'search-drop', hidden: '' })));
  c.advOpen = false;
  c.boardCtrls.append(
    c.searchBox, (c.periodSeg = el('span')),
    (c.btnPrev = el('button', { type: 'button', class: 'step', 'aria-label': '前一交易日', title: '前一交易日', onclick: () => c._stepDay(-1) }, '◀')),
    (c.dateAEl = el('span', { class: 'rr-date' }, '—')), (c.dateArrow = el('span', { class: 'rr-arrow' }, '→')), (c.dateBEl = el('span', { class: 'rr-date cur' }, '—')),
    (c.btnNext = el('button', { type: 'button', class: 'step', 'aria-label': '后一交易日', title: '后一交易日', onclick: () => c._stepDay(1) }, '▶')),
    (c.btnAdv = el('button', { type: 'button', class: 'sec-qbtn', title: '展开或收起双滑块日期区间微调', onclick: () => { c.advOpen = !c.advOpen; if (c.adv) c.adv.hidden = !c.advOpen; c.btnAdv.classList.toggle('on', c.advOpen); } }, '微调')),
  );
  const topR = el('div', { class: 'sec-top-r' });
  topR.append((c.metaInline = el('span', { class: 'sec-meta-inline', hidden: '' }, '')),
    (c.topRegimeBtn = el('button', { type: 'button', class: 'sec-regime-pill', hidden: '', title: '点击进入 0AMV 主线作战台查看主升/回调与龙头中军', onclick: () => { c.view = 'mainline'; c._paintControls(); c._render(); } })));
  row1.append(topL, c.boardCtrls, topR);

  c.adv = el('div', { class: 'advbox', hidden: '' });
  const advRow = el('div', { class: 'adv-body' }), dual = el('div', { class: 'dual' });
  dual.append((c.dualTrack = el('div', { class: 'track' })), (c.dualFill = el('div', { class: 'fill' })),
    (c.dualGrab = el('div', { class: 'grab', role: 'slider', tabindex: '0' })),
    (c.rangeA = el('input', { type: 'range', 'aria-label': '基准日（区间起点）', oninput: () => c._onRange('A') })),
    (c.rangeB = el('input', { type: 'range', 'aria-label': '当前日（区间终点）', oninput: () => c._onRange('B') })));
  advRow.append((c.btnFirst = el('button', { type: 'button', class: 'step', title: '最早交易日', onclick: () => c._jumpEdge(false) }, '⏮')),
    dual, (c.btnLast = el('button', { type: 'button', class: 'step', title: '最新交易日', onclick: () => c._jumpEdge(true) }, '⏭')));
  c.adv.append(advRow); c.controls.append(row1, c.adv);

  c.mlTableFilter = 'all'; c.stSeg = el('span', { class: 'st-seg' }); c.l1Box = el('div', { class: 'l1box' });
  const l1Body = el('div', { class: 'l1-body' }); l1Body.append((c.l1Dir = el('div', { class: 'dir' }))); c.l1Box.append(l1Body);
  c.subBar = el('div', { class: 'sec-subbar', hidden: '' }); c.subBar.append(c.stSeg, c.l1Box);
  c.status = el('div', { class: 'meta' }, '加载中…'); c.body = el('div', { class: 'sec-stage' });
  c.note = el('div', { class: 'foot', html: FOOT_HTML }); c.noteFold = el('details', { class: 'sec-foot-fold' });
  c.noteFold.append(el('summary', null, '口径与主线徽标说明'), c.note);
  root.append(c.controls, c.subBar, c.status, c.body, c.noteFold); c.host.append(root); c._paintControls();
}

function syncTopAux(c) {
  const isMl = c.view === 'mainline';
  if (c.levelSeg) c.levelSeg.hidden = isMl;
  if (c.boardCtrls) c.boardCtrls.hidden = isMl;
  if (c.adv) c.adv.hidden = isMl || !c.advOpen;
  if (c.metaInline) c.metaInline.hidden = isMl || !c.metaInline.textContent;
  if (c.l1Box) c.l1Box.hidden = isMl || !c._hasL1();
  if (c.topRegimeBtn) {
    const ml = c.mainline;
    if (isMl || !ml?.available) c.topRegimeBtn.hidden = true;
    else {
      const mkt3 = ml.mkt_state3 || '', bull = mkt3 ? mkt3 === '多' : (ml.amv_regime?.state === '多'), trans = mkt3 === '转换';
      const hasThemes = ml.version === 'v3' || (Array.isArray(ml.macro_themes) && (ml.macro_themes.length > 0 || !!mkt3));
      const tail = hasThemes ? `主线${(ml.macro_themes || []).length}条` : `主升${(ml.sectors || []).filter((s) => s.badge_key === 'accel').length}`;
      c.topRegimeBtn.hidden = false;
      c.topRegimeBtn.className = 'sec-regime-pill ' + (bull ? 'bull' : (trans ? 'trans' : 'bear'));
      c.topRegimeBtn.innerHTML = `<i></i>${bull ? '大盘多头' : (trans ? '大盘转换' : '大盘空头')} · ${tail}`;
    }
  }
  if (c.subBar) c.subBar.hidden = isMl || ((c.stSeg ? c.stSeg.hidden : true) && (c.l1Box ? c.l1Box.hidden : true));
}

export function paintControls(c, { LEVEL_IDS, LEVEL_SHORT, PERIODS, VIEWS }) {
  const mountSeg = (slot, items, cur, onPick) => { slot.textContent = ''; slot.append(seg(items, cur, onPick)); };
  mountSeg(c.levelSeg, LEVEL_IDS.map((id) => ({ v: id, t: LEVEL_SHORT[id] })), c.level, (v) => { c.level = v; c.drillL1 = null; c._paintControls(); c._loadAll(); });
  mountSeg(c.periodSeg, PERIODS.map((n) => ({ v: n, t: n + '天' })), c.winN, (v) => c._setWindow(v));
  mountSeg(c.viewSeg, VIEWS, c.view, (v) => { c.view = v; c._paintControls(); c._render(); if (c.body) { c.body.classList.remove('is-enter'); void c.body.offsetWidth; c.body.classList.add('is-enter'); } });
  c._paintStFilter(); syncTopAux(c);
}

export function paintStFilter(c, lists) {
  if (!c.stSeg) return;
  const mlMap = c.mainline?.by_code || {}, hidden = c.view !== 'table' || !c.mainline?.available;
  c.stSeg.hidden = hidden; c.stSeg.textContent = ''; if (hidden) return;
  let nActive = 0, nBroken = 0;
  for (const r of (lists ? [...(lists.topIn || []), ...(lists.topOut || [])] : [])) {
    const bk = mlMap[r.code]?.badge_key;
    if (bk === 'accel' || bk === 'pullback' || bk === 'watch') nActive++; else if (bk === 'broken') nBroken++;
  }
  const mkBtn = (label, cntTxt, active, onCls, tip, key) => {
    const b = el('button', { type: 'button', class: 'sec-qbtn' + (active ? ' ' + onCls : ''), 'aria-pressed': String(active), title: tip, onclick: () => { c.mlTableFilter = c.mlTableFilter === key ? 'all' : key; c._render(); } });
    b.append(document.createTextNode(label)); if (cntTxt !== '') b.append(el('span', { class: 'qn' }, cntTxt)); return b;
  };
  c.stSeg.append(
    mkBtn('仅主线', lists ? String(nActive) : '', c.mlTableFilter === 'active', 'on-ml', '只看 S/A/B 活跃主线板块（主升/回调/观察），隐藏非主线与走坏', 'active'),
    mkBtn('剔走坏', lists && nBroken ? `-${nBroken}` : '', c.mlTableFilter === 'no_broken', 'on-warn', '剔除 C 级走坏出池板块，保留活跃主线与新轮动方向', 'no_broken'),
  );
  if (c.mlTableFilter !== 'all') c.stSeg.append(el('button', { type: 'button', class: 'sec-qbtn is-reset', title: '清空当前表格筛选，恢复全榜单', onclick: () => { c.mlTableFilter = 'all'; c._render(); } }, '× 重置'));
}

export function syncSliders(c) {
  const rr = c.rankRecent; if (!rr) return;
  const lo = 0, hi = rr.dates.length - 1, pct = (v) => ((v - lo) / (hi - lo)) * 100, l = pct(c.dayA), r = pct(c.dayB);
  c.rangeA.min = c.rangeB.min = String(lo); c.rangeA.max = c.rangeB.max = String(hi);
  c.rangeA.value = String(c.dayA); c.rangeB.value = String(c.dayB);
  c.dateAEl.textContent = rr.dates[c.dayA] || '—'; c.dateBEl.textContent = rr.dates[c.dayB] || '—';
  c.dualFill.style.left = l + '%'; c.dualFill.style.width = Math.max(0, r - l) + '%';
  c.dualGrab.style.left = (r - l < 1.2) ? `calc(${l}% - 6px)` : `${l}%`; c.dualGrab.style.width = (r - l < 1.2) ? '12px' : `${r - l}%`;
  c.dualGrab.setAttribute('aria-valuemin', String(lo)); c.dualGrab.setAttribute('aria-valuemax', String(hi)); c.dualGrab.setAttribute('aria-valuenow', String(c.dayA));
  c.btnPrev.disabled = c.dayB <= lo; c.btnNext.disabled = c.dayB >= hi; c.btnFirst.disabled = c.dayB === lo && c.dayA === lo; c.btnLast.disabled = c.dayB === hi;
}

export function openConceptJump(args) {
  if (typeof document === 'undefined' || typeof CustomEvent !== 'function') return false;
  return document.dispatchEvent(new CustomEvent('panel:open-card', {
    detail: { cardId: 'concept.main', args: args || {} },
    bubbles: true, cancelable: true,
  }));
}

function primeConceptLinks(c) {
  if (c?.catalog) syncConceptCatalog(c.catalog);
  if (!c?.ctx?.api || typeof c.ctx.api.get !== 'function' || c._cpPrimed) return;
  c._cpPrimed = true;
  ensureConceptMap(c.ctx.api).then(() => {
    if (c.destroyed) return;
    if (c.catalog) syncConceptCatalog(c.catalog);
    if (c.level === 'CONCEPT') c._renderDir?.();
    c._render?.();
  }).catch(() => {});
}

function decorateConceptJumps(c) {
  const host = c?.body;
  if (!host?.querySelectorAll) return;
  const makeJumpArgs = (hit, code, name) => ({ slug: hit.slug, name: hit.name, sectorCode: code, sectorName: name, focusChain: true });
  const makeTip = (hit) => `直达题材图谱 · 产业链追踪：${hit.name}${hit.stage ? `（${hit.stage}）` : ''}${hit.chainTip ? ` ｜ ${hit.chainTip}` : ' ｜ 查看上游/中游/下游映射与多股并列看盘'}`;
  for (const li of host.querySelectorAll('li.row[data-code]')) {
    if (li.querySelector('[data-sec-concept]')) continue;
    const code = li.dataset.code || '', name = li.dataset.name || '', hit = conceptMatchesFor(code, name)[0];
    const nm = hit && li.querySelector('.nm');
    if (!nm) continue;
    const trigger = (ev) => { ev.preventDefault(); ev.stopPropagation(); c._tipHide?.(); openConceptJump(makeJumpArgs(hit, code, name)); };
    nm.append(el('span', {
      class: 'sec-cp-pill', role: 'button', tabindex: '0', 'data-sec-concept': hit.slug,
      style: 'padding:0 5px;font-size:0.6875rem;line-height:1.4', title: makeTip(hit),
      onclick: trigger, onkeydown: (ev) => { if (ev.key === 'Enter' || ev.key === ' ') trigger(ev); },
    }, '图谱 ›'));
  }
  for (const card of host.querySelectorAll('.ml-item[data-code]')) {
    if (card.querySelector('[data-sec-concept]')) continue;
    const code = card.dataset.code || '', name = card.dataset.name || '', hit = conceptMatchesFor(code, name)[0];
    const hd = hit && card.querySelector('.ml-hd');
    if (!hd) continue;
    const btn = el('button', {
      type: 'button', class: 'sec-cp-pill', 'data-sec-concept': hit.slug,
      style: 'padding:0 6px;font-size:0.6875rem;line-height:1.45', title: makeTip(hit),
      onclick: (ev) => { ev.stopPropagation(); c._tipHide?.(); openConceptJump(makeJumpArgs(hit, code, name)); },
    }, '图谱·产业链 ›');
    const scWrap = hd.querySelector('.ml-sc-wrap');
    if (scWrap) hd.insertBefore(btn, scWrap); else hd.append(btn);
  }
}

export function renderDir(c) {
  if (!c._hasL1()) { c.l1Box.hidden = true; return; }
  c.l1Box.hidden = false;
  primeConceptLinks(c);
  const isConcept = c.level === 'CONCEPT';
  const l1s = [...new Set((c.catalog?.[c._catKey()] || []).filter((m) => m?.l1 && !m.exclude).map((m) => m.l1))]
    .sort((a, b) => (isConcept ? (GROUP_ORDER.indexOf(a) + 1 || 99) - (GROUP_ORDER.indexOf(b) + 1 || 99) : a.localeCompare(b, 'zh')));
  renderDirectory(c.l1Dir, l1s, c.drillL1, (val) => { c.drillL1 = val; c._renderDir(); c._setStatus(); c._render(); });
  if (isConcept) {
    c.l1Dir.append(
      el('span', { class: 'sec-meta-inline', style: 'margin-left:auto' }, '同花顺概念资金异动榜'),
      el('button', {
        type: 'button', class: 'sec-cp-pill', 'data-sec-concept': '__all__',
        title: '切换到「题材图谱 · 产业链追踪」，查看手工维护的核心题材催化阶段、上游→中游→下游产业链映射与多股并列看盘',
        onclick: (ev) => { ev.stopPropagation(); c._tipHide?.(); openConceptJump({ view: 'active', from: 'sector.concept' }); },
      }, '题材图谱 · 产业链追踪 ›'),
    );
  }
}

export function onSearch(c) {
  const kw = (c.searchInput.value || '').trim();
  if (!kw) { c.searchDrop.hidden = true; c.searchDrop.innerHTML = ''; return; }
  primeConceptLinks(c);
  const cat = c.catalog || {};
  const hit = [].concat(cat.l2 || [], cat.l3 || [], cat.concept || [])
    .filter((m) => m && (String(m.name || '').includes(kw) || String(m.code || '').includes(kw))).slice(0, 12);
  c.searchDrop.innerHTML = hit.length ? hit.map((x) => {
    const cp = conceptMatchesFor(x.code, x.name)[0];
    const cpTag = cp ? `<span class="sec-cp-pill" role="button" tabindex="0" data-sec-concept="${esc(cp.slug)}" style="padding:0 5px;font-size:0.6875rem" title="${esc(`直达题材图谱 · 产业链追踪：${cp.name}${cp.stage ? `（${cp.stage}）` : ''}`)}">图谱 ›</span>` : '';
    return `<button class="sd-item" data-lv="${esc(x.level)}" data-code="${esc(x.code)}" data-name="${esc(x.name)}"><span class="sd-lv lv-${esc(String(x.level).toLowerCase())}">${LV_TAG[x.level] || x.level}</span><span class="sd-nm">${esc(x.name)}</span>${cpTag}<span class="sd-extra">${x.l1 ? esc(x.l1) : ''}${x.n_members != null ? ` · ${x.n_members}只` : ''}</span></button>`;
  }).join('') : '<div class="sd-empty">无匹配板块</div>';
  c.searchDrop.querySelectorAll('.sd-item').forEach((b) => {
    b.addEventListener('mousedown', (ev) => ev.preventDefault());
    b.querySelector('[data-sec-concept]')?.addEventListener('click', (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      c.searchDrop.hidden = true;
      openConceptJump({ slug: ev.currentTarget.dataset.secConcept, sectorCode: b.dataset.code, sectorName: b.dataset.name, focusChain: true });
    });
    b.addEventListener('click', () => { c.searchDrop.hidden = true; c.searchInput.value = b.dataset.name; c._openDetail(b.dataset.code, b.dataset.name, b.dataset.lv); });
  });
  c.searchDrop.hidden = false;
}

const panelBase = (c, C, extra) => ({
  C, state: { dayB: c.dayB, winN: c._effectiveWin(), drillL1: c.drillL1, sortKey: c.sortKey, sortDir: c.sortDir },
  flowMap: c.flowMap, flowMeta: c.flowMeta, onSort: (k) => c._onSort(k),
  tipShow: (t, ev, m, h) => c._tipShow(t, ev, m, h), tipHide: () => c._tipHide(), ...extra,
});

export function renderMain(c) {
  if (c.destroyed || !c.rankRecent) return;
  primeConceptLinks(c);
  c.body.textContent = '';
  if (c.view === 'mainline') {
    paintStFilter(c, null); syncTopAux(c);
    if (typeof window !== 'undefined' && window.__v2SimShell?.isReplay?.() && (!c.mainline?.available || !c.mainline.sectors?.length)) {
      const box = el('div', { class: 'rb-empty' });
      box.append(el('div', null, '全景模拟回放态下当日主线作战快照暂缺，建议在「资金异动」查看当日实时活跃市值排行与资金流向。'),
        el('button', { type: 'button', class: 'sec-qbtn on', style: 'margin-top:8px', onclick: () => { c.view = 'table'; c._paintControls(); c._render(); } }, '前往「资金异动」'));
      c.body.append(box); return;
    }
    c.body.append(renderMainlineView(c)); decorateConceptJumps(c); return;
  }
  const C = c._buildCompute(), name = LEVEL_NAME[c.level] || c.level, lists = C.computeBoardLists(c.dayB);
  if (c.view === 'table') {
    paintStFilter(c, lists); syncTopAux(c);
    const wrap = el('div', { class: 'panels' });
    const common = panelBase(c, C, { idxMode: false, mainlineMap: c.mainline?.by_code || {}, onOpen: (code, nm) => c._openDetail(code, nm, c.level), mlTableFilter: c.mlTableFilter });
    wrap.append(buildPanel({ ...common, side: 'in', title: name + ' · 活跃市值变化 前10%' }), buildPanel({ ...common, side: 'out', title: name + ' · 活跃市值变化 后10%' }));
    c.body.append(wrap); decorateConceptJumps(c); return;
  }
  if (lists.warmup) { c.body.append(el('div', { class: 'rb-empty' }, `该日历史不足 ${c._effectiveWin()} 天（窗口未填满），请往后选日期`)); return; }
  let scope = lists;
  if (c.view === 'quad') {
    const k = c.vizTopQ === 'all' ? Infinity : Math.max(1, Number(c.vizTopQ) || 10);
    scope = { topIn: lists.topIn.slice(0, k), exitsIn: [], topOut: lists.topOut.slice(0, k), exitsOut: [], warmup: lists.warmup };
  }
  paintStFilter(c, null); syncTopAux(c);
  const rows = vizRows(scope, c.flowMap, null, null);
  const hostBox = el('div'), vizbox = el('div', { class: 'vizbox' }), stage = el('div', { id: 'vizStage' });
  c.body.append(hostBox);
  const scopeTxt = `${c.view === 'grid' ? '前10% / 后10%（含退出）' : `${c.vizTopQ === 'all' ? '全部榜单' : `前${c.vizTopQ} / 后${c.vizTopQ}`}（不含退出）`}（${rows.filter((r) => r.side === 'in').length} + ${rows.filter((r) => r.side === 'out').length} 个）`;
  vizbox.append(el('div', { class: 'viz-cap' }, `${name} · 区间 ${c._effectiveWin()} 交易日 · ${scopeTxt} · 红涨绿跌 · ${c.view === 'grid' ? '点格子开详情卡' : '点气泡钉住对比（可多钉）· 点右侧板块名开详情'}`), stage);
  hostBox.append(vizbox);
  const common = {
    rows, C, levelName: name, idxMode: false, flowMap: c.flowMap, mainlineMap: c.mainline?.by_code || {}, vizTopQ: c.vizTopQ, dayA: c.dayA,
    onTopQ: (n) => { c.vizTopQ = n; c._render(); }, onRerender: () => c._render(),
    width: Math.max(560, c.body.clientWidth || c.host.clientWidth || 720),
    onOpen: (code, nm) => c._openDetail(code, nm, c.level), tipShow: (t, ev, m) => c._tipShow(t, ev, m), tipHide: () => c._tipHide(),
  };
  stage.append(c.view === 'grid' ? renderGrid(common) : renderQuad(common));
}

export function tipEnsure(c) {
  if (!c._tipEl) { c._tipEl = el('div', { class: 'sector-card-tip', hidden: '' }); document.body.append(c._tipEl); }
  return c._tipEl;
}

export function tipShow(c, payload, ev, moveOnly, hitTip) {
  const t = c._tip();
  if (!moveOnly && payload) {
    t.classList.toggle('hit-tip', !!hitTip); t.textContent = '';
    if (payload instanceof Node) t.append(payload); else t.innerHTML = String(payload);
    t.hidden = false;
  }
  if (t.hidden) return;
  const pad = 12, r = t.getBoundingClientRect();
  let x = ev.clientX + pad, y = ev.clientY + pad;
  if (x + r.width > window.innerWidth - 8) x = ev.clientX - r.width - pad;
  if (y + r.height > window.innerHeight - 8) y = ev.clientY - r.height - pad;
  t.style.left = x + 'px'; t.style.top = y + 'px';
}

export const tipHide = (c) => { if (c._tipEl) c._tipEl.hidden = true; };
