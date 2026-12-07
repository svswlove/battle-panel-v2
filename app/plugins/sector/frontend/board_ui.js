/**
 * sector 卡片 · 工具条、筛选条、双滑块、搜索下拉、主画布及悬浮提示（从 frontend.js 拆出）
 * 只操作宿主传入的卡片实例 `c`，不持模块级可变状态，零硬编码色值。
 */

import { el, seg, buildPanel, renderDirectory, esc } from './board.js';
import { LEVEL_NAME } from './compute.js';
import { vizRows, renderGrid, renderQuad } from './views.js';
import { mountDetail } from './detail.js';

export function buildCardDom(c) {
  const root = el('div', { class: 'sector-card' });
  c.root = root;

  // 工具栏：结构与类名照 8002（.controls > .ctrl-row），样式表从那边原样搬来。
  c.controls = el('div', { class: 'controls' });
  const row1 = el('div', { class: 'ctrl-row' });
  c.levelSeg = el('span');
  c.searchBox = el('div', { class: 'searchbox' });
  c.searchInput = el('input', {
    type: 'search',
    placeholder: '搜索板块 / 概念…',
    'aria-label': '搜索板块或概念',
    autocomplete: 'off',
  });
  c.searchDrop = el('div', { class: 'search-drop', hidden: '' });
  c.searchInput.addEventListener('input', () => c._onSearch());
  c.searchInput.addEventListener('focus', () => c._onSearch());
  c.searchInput.addEventListener('blur', () => {
    // 延迟关闭：让下拉项的 click 先触发
    setTimeout(() => { if (c.searchDrop) c.searchDrop.hidden = true; }, 140);
  });
  c.searchBox.append(c.searchInput, c.searchDrop);

  c.periodSeg = el('span');
  c.btnPrev = el('button', { type: 'button', class: 'step', 'aria-label': '前一交易日', title: '前一交易日' }, '◀');
  c.dateAEl = el('span', { class: 'rr-date' }, '—');
  c.dateArrow = el('span', { class: 'rr-arrow' }, '→');
  c.dateBEl = el('span', { class: 'rr-date cur' }, '—');
  c.btnNext = el('button', { type: 'button', class: 'step', 'aria-label': '后一交易日', title: '后一交易日' }, '▶');
  c.btnPrev.addEventListener('click', () => c._stepDay(-1));
  c.btnNext.addEventListener('click', () => c._stepDay(1));
  c.viewSeg = el('span');

  /* 结构标签筛选（2026-10-27 主人要）——照需求：「根据徽标筛选显示的板块」。
   * 单选取一（不做多选组合：多选后「量价齐升+结构偏弱」这种互斥组合会让人误以为有含义）。
   * 选中后只影响**显示**，不改排序、不改榜单口径、不重算任何指标。
   * 标签需 stock_state（近 31 日），超出覆盖时整排禁用并标出原因。 */
  c.stFilter = 'all';
  c.stSeg = el('span', { class: 'st-seg' });
  row1.append(c.levelSeg, c.searchBox, c.periodSeg,
    c.btnPrev, c.dateAEl, c.dateArrow, c.dateBEl, c.btnNext,
    c.viewSeg, c.stSeg);

  // 区间微调（双滑块，折叠，8002 .advbox）
  c.adv = el('details', { class: 'advbox' });
  c.adv.append(el('summary', null, '区间微调（双滑块）'));
  const advRow = el('div', { class: 'adv-body' });
  c.btnFirst = el('button', { type: 'button', class: 'step', title: '最早交易日' }, '⏮');
  c.btnLast = el('button', { type: 'button', class: 'step', title: '最新交易日' }, '⏭');
  c.btnFirst.addEventListener('click', () => c._jumpEdge(false));
  c.btnLast.addEventListener('click', () => c._jumpEdge(true));
  const dual = el('div', { class: 'dual' });
  c.dualTrack = el('div', { class: 'track' });
  c.dualFill = el('div', { class: 'fill' });
  c.dualGrab = el('div', { class: 'grab', role: 'slider', tabindex: '0' });
  c.rangeA = el('input', { type: 'range', 'aria-label': '基准日（区间起点）' });
  c.rangeB = el('input', { type: 'range', 'aria-label': '当前日（区间终点）' });
  c.rangeA.addEventListener('input', () => c._onRange('A'));
  c.rangeB.addEventListener('input', () => c._onRange('B'));
  dual.append(c.dualTrack, c.dualFill, c.dualGrab, c.rangeA, c.rangeB);
  advRow.append(c.btnFirst, dual, c.btnLast);
  c.adv.append(advRow);
  c.controls.append(row1, c.adv);

  // 分类目录（常显，不折叠，无标题/面包屑；2026-11-15 主人定：
  // 分类是主要筛选手段，chip 行本身已表达「有哪些组、当前选哪个」，标题与面包屑均为冗余）
  c.l1Box = el('div', { class: 'l1box' });
  c.l1Dir = el('div', { class: 'dir' });
  const l1Body = el('div', { class: 'l1-body' });
  l1Body.append(c.l1Dir);
  c.l1Box.append(l1Body);

  c.status = el('div', { class: 'meta' }, '加载中…');
  c.body = el('div', { class: 'sec-stage' });
  c.note = el('div', { class: 'foot' });
  c.note.innerHTML = '<b>口径</b>：板块 = 同花顺 THS 行业（二级 / 三级）+ 概念；'
    + '活跃市值涨跌幅 = 0AMV 引擎（<b>不复权</b>）环比；真实涨跌幅 = THS 板块指数环比'
    + '（<b>沪深全A 例外</b>：走通达信 <b>880008 全A等权</b>日线，与实时卡/同花顺一致）。'
    + '<b>权重</b> = 板块活跃市值 ÷ 大盘活跃市值；<b>权重变化</b> 单位 <b>pp</b>（百分点，非 %）；'
    + '<b>活跃涨跌</b> = 活跃市值区间涨跌幅（%）。'
    + '<br><b>读法</b>：<b>权重变化</b> = 板块在活跃市值总量里的<b>份额迁移</b>'
    + '（<b>相对</b>量：正 = 比大盘强，<b>不等于上涨</b>，也不等于钱流入）；'
    + '<b>活跃涨跌</b> 答「该板块自己涨跌多少」（<b>绝对</b>）。'
    + '<b>方向由同一个数决定</b>：权重变化为正 ⇔ 活跃涨跌 > 大盘活跃涨跌，'
    + '所以「权重涨 + 活跃跌」只在<b>大盘活跃市值下跌</b>时出现，不是独立结构信号。'
    + '　<b>在榜</b> = 近 30 交易日进过同侧榜（前 / 后 10%）的天数。'
    + '<br><b>驱动徽标</b>：<b>文字=驱动类型，颜色=价格方向</b>（红涨 / 绿跌）。'
    + '只比两个百分比——<b>AMV 涨幅</b>与<b>价格涨幅</b>（同窗口、同单位）：'
    + '<b>齐升</b>（AMV↑价↑）/ <b>虚涨</b>（AMV↑价↓，换手抬起来的）/ '
    + '<b>独涨</b>（AMV↓价↑，换手在退）/ <b>齐跌</b>（AMV↓价↓）。'
    + '<b>虚涨</b>用橙色强调——活跃市值在涨但价格在跌，<b>即使站上多头区间也不可信</b>。'
    + '悬停可看两个百分比和差额（差额 = 换手贡献，pp）。结构观察，不是买卖信号。';

  c.noteFold = el('details', { class: 'sec-foot-fold' });
  c.noteFold.append(el('summary', null, '口径与驱动徽标说明'), c.note);

  root.append(c.controls, c.l1Box, c.status, c.body, c.noteFold);
  c.host.append(root);

  c._paintControls();
}

/** 重画工具条（层级/周期/视图高亮）。任何改 state 的路径都必须紧跟一次，
 *  否则按钮高亮会停在旧值 —— 点了生效、但按钮不动，比不生效更难判断。 */
export function paintControls(c, opts) {
  const { LEVEL_IDS, LEVEL_SHORT, PERIODS, VIEWS } = opts;
  c.levelSeg.textContent = '';
  c.levelSeg.append(seg(
    LEVEL_IDS.map((id) => ({ v: id, t: LEVEL_SHORT[id] })),
    c.level,
    (v) => { c.level = v; c.drillL1 = null; c._paintControls(); c._loadAll(); },
  ));
  c.periodSeg.textContent = '';
  c.periodSeg.append(seg(
    PERIODS.map((n) => ({ v: n, t: n + '天' })),
    c.winN,
    (v) => c._setWindow(v),
  ));
  c.viewSeg.textContent = '';
  c.viewSeg.append(seg(VIEWS, c.view, (v) => {
    c.view = v;
    c._paintControls();
    c._render();
    if (c.body) {
      c.body.classList.remove('is-enter');
      void c.body.offsetWidth;
      c.body.classList.add('is-enter');
    }
  }));

  /* 结构标签筛选（单选取一）。
   * 覆盖不足（超出 stock_state 的 31 日）时整排禁用并解释原因，
   * 而不是留一排点了没反应的按钮。 */
  c._paintStFilter();

  // 一级目录显隐：行业层（申万一级）与概念层（四组）都有归属
  c.l1Box.hidden = !c._hasL1();
}

/** 结构标签筛选栏（2026-10-27）。
 *  只在「表格」视图且非指数层可用（网格/四象不筛，避免与它们的 Top-N 截断叠成两层）。
 *  当天没算出任何标签（超出 31 日覆盖）→ 禁用 + 提示。 */
export function paintStFilter(c) {
  if (!c.stSeg) return;
  c.stSeg.textContent = '';
  const idxMode = c.level === 'INDEX' || c.view !== 'table';
  let nTagged = 0;
  for (const k of Object.keys(c.flowMap || {})) {
    const st = (c.flowMap[k] || {}).st;
    if (st) nTagged++;
  }
  const noData = nTagged === 0;
  const disabled = idxMode || noData;

  /* 四类短名：齐升 / 虚涨 / 独涨 / 齐跌。
   * 2026-10-27 主人定：只比 AMV 涨幅与价格涨幅两个百分比，不分项。
   * 因此不再依赖 stock_state（股本快照），**历史日期也能算**。 */
  const items = [{ v: 'all', t: '全部' }].concat(
    ['虚涨', '齐升', '齐跌', '独涨'].map((t) => ({ v: t, t })),
  );
  const box = seg(items, disabled ? 'all' : c.stFilter, (v) => {
    if (disabled) return;
    c.stFilter = v;
    c._paintControls();
    c._render();
  });
  if (disabled) {
    box.classList.add('is-off');
    box.title = idxMode
      ? '驱动徽标只在「表格」视图的板块层可用'
      : '该日缺 AMV 或价格数据';
  } else {
    box.title = '按 AMV 驱动筛选：虚涨（AMV涨但价格跌）/ 齐升 / 齐跌 / 独涨'
      + '。徽标颜色表示价格方向：红涨 / 绿跌。';
  }
  c.stSeg.append(box);
}

export function syncSliders(c) {
  const rr = c.rankRecent;
  if (!rr) return;
  const lo = 0, hi = rr.dates.length - 1;
  c.rangeA.min = String(lo); c.rangeA.max = String(hi);
  c.rangeB.min = String(lo); c.rangeB.max = String(hi);
  c.rangeA.value = String(c.dayA);
  c.rangeB.value = String(c.dayB);
  c.dateAEl.textContent = rr.dates[c.dayA] || '—';
  c.dateBEl.textContent = rr.dates[c.dayB] || '—';
  const pct = (v) => ((v - lo) / (hi - lo)) * 100;
  const l = pct(c.dayA), r = pct(c.dayB);
  c.dualFill.style.left = l + '%';
  c.dualFill.style.width = Math.max(0, r - l) + '%';
  if (r - l < 1.2) { c.dualGrab.style.left = 'calc(' + l + '% - 6px)'; c.dualGrab.style.width = '12px'; }
  else { c.dualGrab.style.left = l + '%'; c.dualGrab.style.width = (r - l) + '%'; }
  c.dualGrab.setAttribute('aria-valuemin', String(lo));
  c.dualGrab.setAttribute('aria-valuemax', String(hi));
  c.dualGrab.setAttribute('aria-valuenow', String(c.dayA));
  c.btnPrev.disabled = c.dayB <= lo;
  c.btnNext.disabled = c.dayB >= hi;
  c.btnFirst.disabled = c.dayB === lo && c.dayA === lo;
  c.btnLast.disabled = c.dayB === hi;
}

/** 分类目录（chip 行），仅概念层有。概念层的 l1 = 四组（题材/风格/政策区域/自建），按固定组序排。
 *  当前位置由 chip 的 .on 高亮表达，不渲染标题/面包屑（2026-11-15 主人定）。 */
export function renderDir(c) {
  if (!c._hasL1()) { c.l1Box.hidden = true; return; }
  c.l1Box.hidden = false;
  const isConcept = c.level === 'CONCEPT';
  const GROUP_ORDER = ['题材', '风格', '政策区域', '自建'];
  const l1s = Array.from(new Set(
    ((c.catalog && c.catalog[c._catKey()]) || [])
      .filter((m) => m && m.l1 && !m.exclude)
      .map((m) => m.l1),
  )).sort((a, b) => (isConcept
    ? (GROUP_ORDER.indexOf(a) + 1 || 99) - (GROUP_ORDER.indexOf(b) + 1 || 99)
    : a.localeCompare(b, 'zh')));
  const pick = (val) => {
    c.drillL1 = val;
    c._renderDir();
    c._setStatus();
    c._render();
  };
  renderDirectory(c.l1Dir, l1s, c.drillL1, pick);
}

/** 搜索下拉（8002 `doSearch` 的 .sd-item 结构逐字：.sd-lv 层级胶囊 + .sd-nm 名称 + .sd-extra 归属）。 */
export function onSearch(c) {
  const kw = (c.searchInput.value || '').trim();
  if (!kw) { c.searchDrop.hidden = true; c.searchDrop.innerHTML = ''; return; }
  const cat = c.catalog || {};
  const all = [].concat(cat.l2 || [], cat.l3 || [], cat.concept || [], cat.index || []);
  const LV_TAG = { L1: '一级', L2: '二级', L3: '三级', CONCEPT: '概念', INDEX: '指数' };
  const hit = all.filter((m) => m && (String(m.name || '').indexOf(kw) >= 0 || String(m.code || '').indexOf(kw) >= 0)).slice(0, 12);
  if (!hit.length) {
    c.searchDrop.innerHTML = '<div class="sd-empty">无匹配板块</div>';
  } else {
    c.searchDrop.innerHTML = hit.map((x) => (
      '<button class="sd-item" data-lv="' + esc(x.level) + '" data-code="' + esc(x.code)
      + '" data-name="' + esc(x.name) + '">'
      + '<span class="sd-lv lv-' + esc(String(x.level).toLowerCase()) + '">'
      + (LV_TAG[x.level] || x.level) + '</span>'
      + '<span class="sd-nm">' + esc(x.name) + '</span>'
      + '<span class="sd-extra">' + (x.l1 ? esc(x.l1) : '')
      + (x.n_members != null ? ' · ' + x.n_members + '只' : '') + '</span>'
      + '</button>')).join('');
    c.searchDrop.querySelectorAll('.sd-item').forEach((b) => {
      b.addEventListener('mousedown', (ev) => ev.preventDefault());
      b.addEventListener('click', () => {
        c.searchDrop.hidden = true;
        c.searchInput.value = b.dataset.name;
        c._openDetail(b.dataset.code, b.dataset.name, b.dataset.lv);
      });
    });
  }
  c.searchDrop.hidden = false;
}

export function renderMain(c) {
  if (c.destroyed || !c.rankRecent) return;
  const C = c._buildCompute();
  c.body.textContent = '';
  const name = LEVEL_NAME[c.level] || c.level;
  const idxMode = c.level === 'INDEX';
  const lists = C.computeBoardLists(c.dayB);

  if (c.view === 'table') {
    // 指数层（照 8002 setIdxPanels/renderIdxDetail）：左栏全列指数 + 右栏内联走势与数据
    if (idxMode) {
      c._renderIdx();
      return;
    }
    const wrap = el('div', { class: 'panels' });
    const st = { dayB: c.dayB, winN: c._effectiveWin(), drillL1: c.drillL1, sortKey: c.sortKey, sortDir: c.sortDir };
    const common = {
      C, state: st, flowMap: c.flowMap, idxMode,
      onSort: (k) => c._onSort(k),
      onOpen: (code, nm) => c._openDetail(code, nm, c.level),
      tipShow: (t, ev, moveOnly, hit) => c._tipShow(t, ev, moveOnly, hit),
      tipHide: () => c._tipHide(),
      stFilter: c.stFilter,
    };
    wrap.append(
      buildPanel(Object.assign({}, common, { side: 'in', title: name + ' · 活跃市值变化 前10%' })),
      buildPanel(Object.assign({}, common, { side: 'out', title: name + ' · 活跃市值变化 后10%' })),
    );
    c.body.append(wrap);
    return;
  }

  if (lists.warmup) {
    c.body.append(el('div', { class: 'rb-empty' }, '该日历史不足 ' + c._effectiveWin() + ' 天（窗口未填满），请往后选日期'));
    return;
  }
  // 指数层：工作台本来就是「全列指数」（不切 10%）⇒ 单栅全列（网格/四象同样全量）
  const idxRows = idxMode ? C.computeAllRows(c.dayB).rows.map((r) => Object.assign({}, r, { side: 'in' })) : null;
  // 四象按 Top N 档位截断（8002 sliceTop：N 是每侧条数，退出行不显示）
  let scope = lists;
  if (!idxMode && c.view === 'quad') {
    const k = (c.vizTopQ === 'all') ? Infinity : Math.max(1, Number(c.vizTopQ) || 10);
    scope = { topIn: lists.topIn.slice(0, k), exitsIn: [],
      topOut: lists.topOut.slice(0, k), exitsOut: [], warmup: lists.warmup };
  }
  const rows = vizRows(idxMode ? null : scope, c.flowMap, null, idxRows);
  const hostBox = el('div');
  c.body.append(hostBox);
  const common = {
    rows, C, levelName: name, idxMode, flowMap: c.flowMap,
    vizTopQ: c.vizTopQ,
    dayA: c.dayA,
    onTopQ: (n) => { c.vizTopQ = n; c._render(); },
    onRerender: () => c._render(),
    width: Math.max(560, c.body.clientWidth || c.host.clientWidth || 720),
    onOpen: (code, nm) => c._openDetail(code, nm, c.level),
    tipShow: (t, ev, moveOnly) => c._tipShow(t, ev, moveOnly),
    tipHide: () => c._tipHide(),
  };
  // 图视图（8002 结构：.vizbox > .viz-cap 说明行 + #vizStage 绘图区）。
  // 必须先挂容器再画：四象要按容器实宽算 viewBox，未挂载时 clientWidth=0，
  // 退回 fallback 后 SVG 被等比放大（实测字大 2.3 倍、气泡溢出）。
  const vizbox = el('div', { class: 'vizbox' });
  const scopeTxt = idxMode
    ? '全部指数（' + rows.length + ' 个，工作台本就是全列）'
    : (c.view === 'grid'
      ? '前10% / 后10%（含退出）'
      : (c.vizTopQ === 'all' ? '全部榜单' : '前' + c.vizTopQ + ' / 后' + c.vizTopQ) + '（不含退出）')
      + '（' + rows.filter((r) => r.side === 'in').length + ' + ' + rows.filter((r) => r.side === 'out').length + ' 个）';
  vizbox.append(el('div', { class: 'viz-cap' }, name + ' · 区间 ' + c._effectiveWin() + ' 交易日 · ' + scopeTxt
    + ' · 红涨绿跌 · ' + (c.view === 'grid' ? '点格子开详情卡' : '点气泡钉住对比（可多钉）· 点右侧板块名开详情')));
  const stage = el('div', { id: 'vizStage' });
  vizbox.append(stage);
  hostBox.append(vizbox);
  stage.append(c.view === 'grid' ? renderGrid(common) : renderQuad(common));
}

/**
 * 指数层：左栏全量指数（12 个）+ 右栏选中指数的走势与数据（内联）。
 *
 * 数据来源：compute.computeAllRows（不切 10%）→ buildPanel(rowsAll)。
 * 右栏复用 detail.js 的 mountDetail（同一个 paintCard/bindCard，禁第二套渲染）。
 * 交互（2026-11-05 主人标注 81 修正 11-03 的误解）：
 *   · 点行 = 换右栏（快速预览，右栏右上角 ↻ 重算本卡）；
 *   · 点名称 / 右键菜单 = 弹详情卡（与板块同一套 openDetail）。
 */
export function renderIdx(c) {
  const C = c.C || c._buildCompute();
  const all = C.computeAllRows(c.dayB);
  // 每次重画都要先清 body：点行换选中是直调本函数（不经 _render），不清就会叠出第二份 12 行
  c.body.textContent = '';
  if (c._detailInst) { c._detailInst.destroy(); c._detailInst = null; }
  if (all.warmup) {
    c.body.append(el('div', { class: 'rb-empty' }, '该日历史不足 ' + c._effectiveWin() + ' 天（窗口未填满），请往后选日期'));
    return;
  }
  const rows = all.rows;
  if (rows.length && !rows.some((r) => r.code === c.idxSel)) c.idxSel = rows[0].code;

  const wrap = el('div', { class: 'panels idx' });
  wrap.append(buildPanel({
    side: 'in', title: '各大指数 · 全部（' + rows.length + '）', C,
    state: { dayB: c.dayB, winN: c._effectiveWin(), drillL1: c.drillL1, sortKey: c.sortKey, sortDir: c.sortDir },
    flowMap: c.flowMap, idxMode: true,
    rowsAll: rows, selCode: c.idxSel,
    onSort: (k) => c._onSort(k),
    onSelect: (code) => { c.idxSel = code; c._renderIdx(); },
    onOpen: (code, nm) => c._openDetail(code, nm, 'INDEX'),
    tipShow: (t, ev, moveOnly, hit) => c._tipShow(t, ev, moveOnly, hit),
    tipHide: () => c._tipHide(),
  }));
  c.body.append(wrap);

  // 右栏：详情卡挂在左栏之外的独立容器（8002 是 .panel-out 的 #listOut）
  const panelOut = el('div', { class: 'panel panel-out idx-right' });
  const hd = el('div', { class: 'panel-hd' });
  hd.append(el('span', { class: 'sw sw-in' }), el('span', null, '走势与数据'));
  panelOut.append(hd);
  const list = el('ol', { class: 'list', 'data-side': 'out' });
  const li = el('li', { class: 'idx-detail' });
  list.append(li);
  panelOut.append(list);
  wrap.append(panelOut);

  const sel = rows.find((r) => r.code === c.idxSel) || rows[0];
  if (!sel) return;
  c._detailInst = mountDetail(li, {
    api: c.ctx.api,
    code: sel.code,
    name: sel.name,
    level: 'INDEX',
    winN: c._effectiveWin(),
    date: c.rankRecent ? c.rankRecent.dates[c.dayB] : null,
    onPeriod: (n) => { c._setWindow(n); },
    onRemount: () => c._renderIdx(),
    tipShow: (t, ev, moveOnly, hit) => c._tipShow(t, ev, moveOnly, hit),
    tipHide: () => c._tipHide(),
  });
}

export function tipEnsure(c, _fresh) {
  if (!c._tipEl) {
    c._tipEl = el('div', { class: 'sector-card-tip', hidden: '' });
    document.body.append(c._tipEl);
  }
  return c._tipEl;
}

export function tipShow(c, payload, ev, moveOnly, hitTip) {
  const t = c._tip();
  if (!moveOnly && payload) {
    t.classList.toggle('hit-tip', !!hitTip);   // 色格图浮层要放宽 max-width（8002 #vizTip.hit-tip）
    t.textContent = '';
    if (payload instanceof Node) t.append(payload);
    else t.innerHTML = String(payload);
    t.hidden = false;
  }
  if (t.hidden) return;
  const pad = 12;
  const r = t.getBoundingClientRect();
  let x = ev.clientX + pad;
  let y = ev.clientY + pad;
  if (x + r.width > window.innerWidth - 8) x = ev.clientX - r.width - pad;
  if (y + r.height > window.innerHeight - 8) y = ev.clientY - r.height - pad;
  t.style.left = x + 'px';
  t.style.top = y + 'px';
}

export function tipHide(c) {
  if (c._tipEl) c._tipEl.hidden = true;
}
