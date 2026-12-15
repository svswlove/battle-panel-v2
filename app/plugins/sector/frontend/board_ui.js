/**
 * sector 卡片 · 工具条、筛选条、双滑块、搜索下拉、主画布及悬浮提示（从 frontend.js 拆出）
 * 只操作宿主传入的卡片实例 `c`，不持模块级可变状态，零硬编码色值。
 */

import { el, seg, buildPanel, renderDirectory, esc } from './board.js';
import { LEVEL_NAME } from './compute.js';
import { vizRows, renderGrid, renderQuad } from './views.js';
import { mountDetail } from './detail.js';
import { renderMainlineView } from './mainline_view.js';

export function buildCardDom(c) {
  const root = el('div', { class: 'sector-card' });
  c.root = root;

  // 工具栏：主行按当前视图自适应（主线作战极简顶栏；资金异动/网格/四象展露周期/搜索/微调）
  c.controls = el('div', { class: 'controls' });
  const row1 = el('div', { class: 'ctrl-row sec-topbar' });
  const topL = el('div', { class: 'sec-top-l' });
  c.viewSeg = el('span');
  c.levelSeg = el('span');
  topL.append(c.viewSeg, c.levelSeg);

  c.boardCtrls = el('div', { class: 'sec-board-ctrls' });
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
  c.advOpen = false;
  c.btnAdv = el('button', {
    type: 'button',
    class: 'sec-qbtn',
    title: '展开或收起双滑块日期区间微调',
  }, '微调');
  c.btnAdv.addEventListener('click', () => {
    c.advOpen = !c.advOpen;
    if (c.adv) c.adv.hidden = !c.advOpen;
    c.btnAdv.classList.toggle('on', c.advOpen);
  });
  c.boardCtrls.append(c.searchBox, c.periodSeg, c.btnPrev, c.dateAEl, c.dateArrow, c.dateBEl, c.btnNext, c.btnAdv);

  const topR = el('div', { class: 'sec-top-r' });
  c.metaInline = el('span', { class: 'sec-meta-inline', hidden: '' }, '');
  c.topRegimeBtn = el('button', {
    type: 'button',
    class: 'sec-regime-pill',
    hidden: '',
    title: '点击进入 0AMV 主线作战台查看主升/回调与龙头中军',
  });
  c.topRegimeBtn.addEventListener('click', () => {
    c.view = 'mainline';
    c._paintControls();
    c._render();
  });
  topR.append(c.metaInline, c.topRegimeBtn);
  row1.append(topL, c.boardCtrls, topR);

  // 区间微调（双滑块，仅点「微调」时展开，平时零占位）
  c.adv = el('div', { class: 'advbox', hidden: '' });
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

  // 表格次级筛选条（仅主线/剔走坏 + 概念组目录，无内容时自动整条隐藏）
  c.mlTableFilter = 'all';
  c.stSeg = el('span', { class: 'st-seg' });
  c.l1Box = el('div', { class: 'l1box' });
  c.l1Dir = el('div', { class: 'dir' });
  const l1Body = el('div', { class: 'l1-body' });
  l1Body.append(c.l1Dir);
  c.l1Box.append(l1Body);
  c.subBar = el('div', { class: 'sec-subbar', hidden: '' });
  c.subBar.append(c.stSeg, c.l1Box);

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
    + '<br><b>主线徽标</b>：基于 0AMV 主线状态机（<b>主升</b> / <b>回调</b> / <b>观察</b> / <b>走坏</b>；非主线不标），'
    + '悬停可看分级、在池天数与入出池依据；点顶部「主线池」可看全市场主线与龙头/中军明细。';

  c.noteFold = el('details', { class: 'sec-foot-fold' });
  c.noteFold.append(el('summary', null, '口径与主线徽标说明'), c.note);

  root.append(c.controls, c.subBar, c.status, c.body, c.noteFold);
  c.host.append(root);

  c._paintControls();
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
    if (isMl || !ml || !ml.available) {
      c.topRegimeBtn.hidden = true;
    } else {
      const reg = ml.amv_regime || {};
      const mkt3 = ml.mkt_state3 || '';
      const bull = mkt3 ? (mkt3 === '多') : (reg.state === '多');
      const trans = mkt3 === '转换';
      const hasThemes = ml.version === 'v3' || (Array.isArray(ml.macro_themes) && (ml.macro_themes.length > 0 || !!mkt3));
      const nAcc = (ml.sectors || []).filter((s) => s.badge_key === 'accel').length;
      const tail = hasThemes ? ('主线' + (ml.macro_themes || []).length + '条') : ('主升' + nAcc);
      c.topRegimeBtn.hidden = false;
      c.topRegimeBtn.className = 'sec-regime-pill ' + (bull ? 'bull' : (trans ? 'trans' : 'bear'));
      c.topRegimeBtn.innerHTML = '<i></i>' + (bull ? '大盘多头' : (trans ? '大盘转换' : '大盘空头')) + ' · ' + tail;
    }
  }
  if (c.subBar) {
    c.subBar.hidden = isMl || ((c.stSeg ? c.stSeg.hidden : true) && (c.l1Box ? c.l1Box.hidden : true));
  }
}

/** 重画工具条（层级/周期/视图高亮）。任何改 state 的路径都必须紧跟一次，
 *  否则按钮高亮会停在旧值 —— 点了生效、但按钮不动，比不生效更难判断。 */
export function paintControls(c, opts) {
  const { LEVEL_IDS, LEVEL_SHORT, PERIODS, VIEWS } = opts;
  c.levelSeg.textContent = '';
  c.levelSeg.append(seg(
    LEVEL_IDS.map((id) => ({ v: id, t: LEVEL_SHORT[id] })),
    c.level,
    (v) => {
      c.level = v;
      c.drillL1 = null;
      if (v === 'INDEX' && c.view === 'mainline') c.view = 'table';
      c._paintControls();
      c._loadAll();
    },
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

  c._paintStFilter();
  syncTopAux(c);
}

/** 结构标签筛选栏（2026-10-27）。
 *  只在「表格」视图且非指数层可用（网格/四象不筛，避免与它们的 Top-N 截断叠成两层）。
 *  当天没算出任何标签（超出 31 日覆盖）→ 禁用 + 提示。 */
export function paintStFilter(c, lists) {
  if (!c.stSeg) return;
  const mlMap = (c.mainline && c.mainline.by_code) || {};
  const hasMl = !!(c.mainline && c.mainline.available);
  const hidden = c.level === 'INDEX' || c.view !== 'table' || !hasMl;
  c.stSeg.hidden = hidden;
  c.stSeg.textContent = '';
  if (hidden) return;

  const pool = lists ? [].concat(lists.topIn || [], lists.topOut || []) : [];
  let nActive = 0, nBroken = 0;
  for (const r of pool) {
    const ml = mlMap[r.code];
    const bk = ml && ml.badge_key;
    if (bk === 'accel' || bk === 'pullback' || bk === 'watch') nActive++;
    else if (bk === 'broken') nBroken++;
  }

  const mkBtn = (label, cntTxt, active, onCls, tip, onClick) => {
    const b = el('button', {
      type: 'button',
      class: 'sec-qbtn' + (active ? (' ' + onCls) : ''),
      'aria-pressed': active ? 'true' : 'false',
      title: tip,
    });
    b.append(document.createTextNode(label));
    if (cntTxt !== '') b.append(el('span', { class: 'qn' }, cntTxt));
    b.addEventListener('click', onClick);
    return b;
  };

  c.stSeg.append(mkBtn(
    '仅主线',
    lists ? String(nActive) : '',
    c.mlTableFilter === 'active',
    'on-ml',
    '只看 S/A/B 活跃主线板块（主升/回调/观察），隐藏非主线与走坏',
    () => { c.mlTableFilter = (c.mlTableFilter === 'active') ? 'all' : 'active'; c._render(); },
  ));
  c.stSeg.append(mkBtn(
    '剔走坏',
    lists && nBroken ? ('-' + nBroken) : '',
    c.mlTableFilter === 'no_broken',
    'on-warn',
    '剔除 C 级走坏出池板块，保留活跃主线与新轮动方向',
    () => { c.mlTableFilter = (c.mlTableFilter === 'no_broken') ? 'all' : 'no_broken'; c._render(); },
  ));
  if (c.mlTableFilter !== 'all') {
    const rb = el('button', {
      type: 'button',
      class: 'sec-qbtn is-reset',
      title: '清空当前表格筛选，恢复全榜单',
    }, '× 重置');
    rb.addEventListener('click', () => { c.mlTableFilter = 'all'; c._render(); });
    c.stSeg.append(rb);
  }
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
  c.body.textContent = '';
  if (c.view === 'mainline') {
    paintStFilter(c, null);
    syncTopAux(c);
    const inReplay = !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay());
    const mlEmpty = !c.mainline || !c.mainline.available || !Array.isArray(c.mainline.sectors) || !c.mainline.sectors.length;
    if (inReplay && mlEmpty) {
      const box = el('div', { class: 'rb-empty' });
      box.append(el('div', null, '全景模拟回放态下当日主线作战快照暂缺，建议在「资金异动」查看当日实时活跃市值排行与资金流向。'));
      const btn = el('button', { type: 'button', class: 'sec-qbtn on', style: 'margin-top:8px' }, '前往「资金异动」');
      btn.addEventListener('click', () => { c.view = 'table'; c._paintControls(); c._render(); });
      box.append(btn);
      c.body.append(box);
      return;
    }
    c.body.append(renderMainlineView(c));
    return;
  }
  const C = c._buildCompute();
  const name = LEVEL_NAME[c.level] || c.level;
  const idxMode = c.level === 'INDEX';
  const lists = C.computeBoardLists(c.dayB);

  if (c.view === 'table') {
    // 指数层（照 8002 setIdxPanels/renderIdxDetail）：左栏全列指数 + 右栏内联走势与数据
    if (idxMode) {
      paintStFilter(c, null);
      syncTopAux(c);
      c._renderIdx();
      return;
    }
    paintStFilter(c, lists);
    syncTopAux(c);
    const wrap = el('div', { class: 'panels' });
    const st = { dayB: c.dayB, winN: c._effectiveWin(), drillL1: c.drillL1, sortKey: c.sortKey, sortDir: c.sortDir };
    const common = {
      C, state: st, flowMap: c.flowMap, flowMeta: c.flowMeta, idxMode,
      mainlineMap: (c.mainline && c.mainline.by_code) || {},
      onSort: (k) => c._onSort(k),
      onOpen: (code, nm) => c._openDetail(code, nm, c.level),
      tipShow: (t, ev, moveOnly, hit) => c._tipShow(t, ev, moveOnly, hit),
      tipHide: () => c._tipHide(),
      mlTableFilter: c.mlTableFilter,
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
  paintStFilter(c, null);
  syncTopAux(c);
  const rows = vizRows(idxMode ? null : scope, c.flowMap, null, idxRows);
  const hostBox = el('div');
  c.body.append(hostBox);
  const common = {
    rows, C, levelName: name, idxMode, flowMap: c.flowMap,
    mainlineMap: (c.mainline && c.mainline.by_code) || {},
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
    flowMap: c.flowMap, flowMeta: c.flowMeta, idxMode: true,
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
