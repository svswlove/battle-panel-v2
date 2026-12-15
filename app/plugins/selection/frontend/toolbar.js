// 选股卡顶栏、策略分组标签、统一筛选 Dock、大盘防御横幅与活跃条件统计条
import { POOLS, COLS, COLS_ETF } from './css.js';
import { esc } from './cells.js';
import { ZG_CLEAN_GROUPS, ML_FILTER_OPTS, mcapLabel } from './prefs.js';
import { liveBadgeHtml } from './live.js';

export function buildCardShell(root, S, div, btn) {
  const wrap = div('sel-card');
  const top = div('sel-top');
  const title = div('sel-title', '选股');
  const modeWrap = div('sel-modewrap');
  const btnModeStock = btn('sel-modebtn', '个股', { 'data-mode': 'stock' });
  const btnModeEtf = btn('sel-modebtn', 'ETF', { 'data-mode': 'etf' });
  modeWrap.append(btnModeStock, btnModeEtf);
  const badgeFresh = div('sel-badge', '盘后快照 —');
  const sub = div('sel-sub', '');
  const grow = div('sel-grow');
  const topActs = div('sel-top-acts');
  const viewWrap = div('sel-viewwrap');
  viewWrap.setAttribute('role', 'group');
  viewWrap.setAttribute('aria-label', '视图切换');
  const btnViewCard = btn('sel-modebtn', '卡片', { 'data-viewmode': 'card', title: '玻璃 Bento 卡片网格视图' });
  const btnViewList = btn('sel-modebtn', '紧凑列表', { 'data-viewmode': 'list', title: '高密度虚拟滚动紧凑列表' });
  viewWrap.append(btnViewCard, btnViewList);
  const btnPool = btn('sel-btn sel-pool-btn', '★ 选股池', { 'data-panel': 'poolview' });
  const poolCount = document.createElement('b');
  poolCount.className = 'sel-cnt';
  poolCount.textContent = '0';
  btnPool.append(poolCount);
  const btnAiReview = btn('sel-btn sel-ai-btn', '✨ AI 复盘', {
    'data-act': 'open-ai-review', title: '一键通过 API 直接生成今日复盘，或复制提示词与契约 Skill 给 Workbuddy 等 Agent',
  });
  const liveSplit = div('sel-split-btn');
  const btnLive = btn('sel-btn sel-split-main', '盘中现算', { 'data-act': 'live' });
  btnLive.title = '按当前行情重算全市场选股（含今日实时 bar），约 2~3 分钟；点击右侧 ▾ 可选择现算分组范围';
  const btnLiveCfg = btn('sel-btn sel-split-drop', '▾', {
    'data-act': 'live-menu', title: '设置盘中现算范围', 'aria-label': '设置盘中现算范围',
  });
  liveSplit.append(btnLive, btnLiveCfg);
  const btnRefresh = btn('sel-btn', '刷新', { 'data-act': 'refresh' });
  topActs.append(viewWrap, btnPool, btnAiReview, liveSplit, btnRefresh);
  top.append(title, modeWrap, badgeFresh, sub, grow, topActs);

  const status = div('sel-err'); status.hidden = true;
  const note = div('sel-warn'); note.hidden = true;
  const toast = div('sel-toast', ''); toast.hidden = true;
  const tabs = div('sel-tabs');

  // 第 3 行：合并控制条（搜索 + 筛选抽屉开关 + 纪律气泡 + 活跃条件/统计 + 排序下拉 + 多股并列K线）
  const ctrlbar = div('sel-ctrlbar');
  const searchWrap = document.createElement('span');
  searchWrap.className = 'sel-search-wrap';
  searchWrap.innerHTML = '<input type="text" class="sel-search-inp" data-search placeholder="搜代码/名称/板块" value="" aria-label="搜代码/名称/板块">'
    + '<button type="button" class="sel-search-clr" data-act="search-clear" title="清空搜索" aria-label="清空搜索" hidden>×</button>';
  const btnFilter = btn('sel-pill-drop sel-fbar-tog', '', {
    'data-act': 'toggle-fbar', title: '展开或收起多维筛选抽屉', 'aria-expanded': 'false',
  });
  btnFilter.innerHTML = '筛选<span class="sel-caret">▾</span>';
  const btnRegime = btn('sel-pill-tog sel-regime-btn', '纪律 ⓘ', {
    'data-act': 'toggle-regime', title: '查看当前分组纪律与大盘防御说明', 'aria-expanded': 'false',
  });
  btnRegime.hidden = true;
  const stat = div('sel-stat', '');
  const sortBar = div('sel-sortbar');
  ctrlbar.append(searchWrap, btnFilter, btnRegime, stat, sortBar);

  const fbar = div('sel-fbar is-collapsed');
  const panels = div('sel-panels'); panels.hidden = true;
  const regime = div('sel-regime-bar'); regime.hidden = true;
  const head = div('sel-grid sel-head');
  const rows = div('sel-rows');
  const vp = div('sel-vp'); vp.append(rows);
  const tableWrap = div('sel-tablewrap'); tableWrap.append(head, vp);
  const legend = div('sel-lg');
  legend.innerHTML = '<span><i class="l1"></i>收盘</span><span><i class="l2"></i>黄线</span>'
    + '<span><i class="l3"></i>白线</span>'
    + '<span style="margin-left:auto">近 30 交易日 · 三条线共用同一量纲 · 缺值留空不插值</span>';
  const src = div('sel-src',
    '数据源：GET /api/selection（盘后快照，只读透传；窗口化渲染）'
    + ' · GET|POST /api/selection_prefs（筛选偏好）· GET /api/selection_pool（选股池）'
    + ' · POST /api/p/watchlist/add|remove · GET /api/selection_board_options。'
    + '口径：信号=selectionsnap · 价=EOD 收盘 · 要点提示=排雷与波段亮点(/api/p/score/hints_map) · 多空与净额=amv_board.db · 归属=ths_board.db'
    + ' · 说明：自有核心选股公式不开源，公开版默认采用经典公开替代规则计算（B1/B2/B3/砖型图/单针），仅供参考。');

  wrap.append(top, status, note, tabs, ctrlbar, fbar, panels, regime, tableWrap, legend, toast, src);
  root.append(wrap);
  S.el = {
    top, title, modeWrap, btnModeStock, btnModeEtf, badgeFresh,
    sub, viewWrap, btnViewCard, btnViewList, btnPool, poolCount, liveSplit, btnLive, btnLiveCfg,
    status, note, toast, tabs, ctrlbar, searchWrap, btnFilter, btnRegime, fbar, panels, regime,
    stat, sortBar, head, rows, vp, tableWrap, legend, src,
  };
  const stockTxt = src.textContent;
  const etfTxt = '数据源：GET /api/selection_etf（etf_snapshot_latest.json）· 只做筛选排序，不重算指标'
    + ' · 分类=engine/tools/etf_taxonomy.py · 量比=成交额/20日均额。';
  const setSrc = (mode) => { src.textContent = (mode === 'etf') ? etfTxt : stockTxt; };
  return { wrap, vp, setSrc };
}

export function createToolbarRenderer({
  S, P, maOf, groupOf, activeFilterItems, setStatus, setSrc, isEtf, isTradingNow,
}) {
  const poolSummary = () => {
    const on = POOLS.filter((p) => (P.pools || []).indexOf(p.key) >= 0);
    if (on.length === POOLS.length) return '全';
    if (!on.length) return '无';
    return on.map((p) => p.short).join('');
  };

  const paintHead = (cols) => {
    if (S.viewMode === 'card') {
      S.el.head.hidden = true;
      if (S.html.head !== '') {
        S.html.head = '';
        S.el.head.innerHTML = '';
      }
      return;
    }
    S.el.head.hidden = false;
    const html = (cols || COLS).map((c) => {
      if (!c.key) return '<div class="h ' + (c.cls || '') + '">' + esc(c.label) + '</div>';
      const act = S.sort.key === c.key;
      const arrow = act ? (S.sort.dir === 1 ? ' ▼' : ' ▲') : ' ⇅';
      const isNumCol = c.key !== 'hint_tier';
      return '<div class="h sortable' + (act ? ' sorted' : '') + (isNumCol ? ' num' : '')
        + (c.cls ? ' ' + c.cls : '') + '" data-sort="' + c.key + '" title="'
        + esc(c.tip || '点击排序') + '">' + esc(c.label) + arrow + '</div>';
    }).join('');
    const headCls = 'sel-grid sel-head' + (S.mode === 'etf' ? ' is-etf' : '');
    if (S.html.head !== html || S.html.headCls !== headCls) {
      S.html.head = html;
      S.html.headCls = headCls;
      S.el.head.className = headCls;
      S.el.head.innerHTML = html;
    }
  };

  const paintSortBar = (cols) => {
    const isCard = S.viewMode === 'card';
    if (S.el.tableWrap) S.el.tableWrap.classList.toggle('is-card-view', isCard);
    if (!S.el.sortBar) return;
    S.el.sortBar.hidden = false;
    const cnt = (S.view || []).length;
    const poolBtn = '<button type="button" class="sel-kline-pool" data-act="open-kline-pool"'
      + (cnt ? '' : ' disabled')
      + ' title="直达 K 线工作台并透传当前筛选后的全部标的（支持连续切换与多股并列）">'
      + (cnt >= 2 ? ('多股并列 K线 (' + cnt + ')') : ('打开 K线 (' + cnt + ')')) + '</button>';
    if (!isCard) {
      const html = cnt >= 2 ? poolBtn : '';
      if (S.html.sortBar !== html) {
        S.html.sortBar = html;
        S.el.sortBar.innerHTML = html;
      }
      return;
    }
    const baseCols = (cols || (isEtf() ? COLS_ETF : COLS)).filter((c) => !!c.key);
    const sortCols = (!isEtf() && S.pc && S.pc.state === 'ok')
      ? baseCols.concat([{ key: 'pc_match', label: '完美图匹配度', tip: '按纯量价完美图同战法形态匹配度降序（未命中置底）' }])
      : baseCols;
    const curCol = sortCols.find((c) => c.key === S.sort.key) || null;
    const curLabel = curCol ? (curCol.label + (S.sort.dir === 1 ? ' ▼' : ' ▲')) : '默认';
    const chips = ['<button type="button" class="sel-sort-chip' + (!S.sort.key ? ' on' : '')
      + '" data-sort="" title="按默认快照顺序展示">默认</button>'];
    for (let i = 0; i < sortCols.length; i++) {
      const c = sortCols[i];
      const act = S.sort.key === c.key;
      const arrow = act ? (S.sort.dir === 1 ? ' ▼' : ' ▲') : '';
      chips.push('<button type="button" class="sel-sort-chip' + (act ? ' on' : '')
        + '" data-sort="' + esc(c.key) + '" title="' + esc(c.tip || '点击排序') + '">'
        + esc(c.label) + arrow + '</button>');
    }
    const html = '<div class="sel-sort-drop">'
      + '<button type="button" class="sel-pill-drop sel-sort-trig' + (curCol ? ' on' : '')
      + (S.sortOpen ? ' open' : '') + '" data-act="toggle-sort" aria-expanded="'
      + (S.sortOpen ? 'true' : 'false') + '" title="切换卡片排序维度">排序 · <b>'
      + esc(curLabel) + '</b><span class="sel-caret">▾</span></button>'
      + '<div class="sel-sort-pop' + (S.sortOpen ? ' open' : '') + '" role="menu">'
      + chips.join('') + '</div></div>' + poolBtn;
    if (S.html.sortBar !== html) {
      S.html.sortBar = html;
      S.el.sortBar.innerHTML = html;
    }
  };

  const paintTop = () => {
    const isCard = S.viewMode === 'card';
    if (S.el.btnViewCard) {
      S.el.btnViewCard.className = 'sel-modebtn' + (isCard ? ' on' : '');
      S.el.btnViewCard.setAttribute('aria-pressed', isCard ? 'true' : 'false');
    }
    if (S.el.btnViewList) {
      S.el.btnViewList.className = 'sel-modebtn' + (isCard ? '' : ' on');
      S.el.btnViewList.setAttribute('aria-pressed', isCard ? 'false' : 'true');
    }
    if (S.el.btnModeStock) S.el.btnModeStock.className = 'sel-modebtn' + (isEtf() ? '' : ' on');
    if (S.el.btnModeEtf) S.el.btnModeEtf.className = 'sel-modebtn' + (isEtf() ? ' on' : '');
    if (S.el.searchWrap) S.el.searchWrap.hidden = isEtf();
    if (isEtf()) {
      const e = S.etf || {};
      const dt = new Date();
      const ymd = dt.getFullYear() * 10000 + (dt.getMonth() + 1) * 100 + dt.getDate();
      const dnum = Number(String(e.date || '').replace(/-/g, ''));
      const stale = !!(dnum && dnum < ymd);
      S.el.legend.style.display = 'none';
      S.el.btnPool.style.display = 'none';
      S.el.btnPool.hidden = true;
      if (S.el.liveSplit) { S.el.liveSplit.style.display = 'none'; S.el.liveSplit.hidden = true; }
      if (S.el.btnLive) S.el.btnLive.style.display = 'none';
      if (S.el.btnRegime) S.el.btnRegime.hidden = true;
      setSrc('etf');
      S.el.badgeFresh.textContent = e.ok ? ('ETF快照 · ' + (e.date || '—')) : 'ETF不可用';
      S.el.badgeFresh.className = 'sel-badge' + (!e.ok ? ' bad' : (stale ? '' : ' ok'));
      S.el.badgeFresh.title = 'ETF 快照（etf_snapshot 每日 16:50 前后覆盖）· 生成 ' + (e.generated_at || '—');
      const st = e.stats || {};
      S.el.sub.textContent = '全量 ' + (st.rows != null ? st.rows : '—')
        + ' 只 · ' + ((e.cats || []).length || '—') + ' 类';
      S.el.sub.title = '股票型 ETF 全量 ' + (st.rows != null ? st.rows : '—')
        + ' 只 · 分类 ' + ((e.cats || []).length || '—') + ' 类 · 数据日 ' + (e.date || '—');
      return;
    }
    S.el.btnPool.hidden = false;
    S.el.btnPool.style.display = '';
    if (S.el.liveSplit) { S.el.liveSplit.style.display = ''; S.el.liveSplit.hidden = false; }
    if (S.el.btnLive) S.el.btnLive.style.display = '';
    S.el.legend.style.display = isCard ? 'none' : '';
    S.el.legend.hidden = isCard;
    setSrc('stock');
    const d = S.data || {};
    const fr = d.freshness || {};
    const meta = d.meta || {};
    const isLive = (d.mode || fr.mode) === 'intraday';
    const st = fr.state || 'unknown';
    const snapDate = d.date || fr.snapshot_date || '—';
    const srcInfo = '来源 ' + String(meta.source || '—') + ' · 生成 ' + (meta.generated_at || '—')
      + (meta.producer ? (' · ' + meta.producer) : '');
    if (isLive) {
      S.el.badgeFresh.textContent = '盘中预估 · ' + snapDate;
      S.el.badgeFresh.className = 'sel-badge warn';
      S.el.badgeFresh.title = '盘中刷新产物（收盘后由盘后链 selectionsnap 定稿）· ' + srcInfo;
    } else if (st === 'fresh') {
      S.el.badgeFresh.textContent = '盘后快照 · ' + snapDate;
      S.el.badgeFresh.className = 'sel-badge ok';
      S.el.badgeFresh.title = '最新盘后快照 · 快照日 ' + snapDate + ' · 应产时点 ' + (fr.produce_by || '18:00') + ' · ' + srcInfo;
    } else if (st === 'stale') {
      S.el.badgeFresh.textContent = '快照过期 · ' + snapDate;
      S.el.badgeFresh.className = 'sel-badge bad';
      S.el.badgeFresh.title = '快照日 ' + (fr.snapshot_date || '—') + ' · 应产日 ' + (fr.expected_date || '—')
        + ' · 应产时点 ' + (fr.produce_by || '18:00') + ' · ' + srcInfo;
    } else {
      // 周末 / 休市 / 18:00 前盘前：冷静中性胶囊，不报假警报
      S.el.badgeFresh.textContent = '盘后快照 · ' + snapDate;
      S.el.badgeFresh.className = 'sel-badge';
      S.el.badgeFresh.title = '休市/盘前状态（'
        + (fr.today_pending ? ('今日盘后待 ' + (fr.produce_by || '18:00') + ' 后生成') : '非交易时段或交易日历未判定')
        + '）· 快照日 ' + snapDate + ' · ' + srcInfo;
    }
    const asof = d.asof || {};
    S.el.sub.textContent = '命中 ' + (((d.stats || {}).hits) != null ? d.stats.hits : '—')
      + ' · 打分 ' + (((d.stats || {}).scored) != null ? d.stats.scored : '—');
    S.el.sub.title = '信号 ' + (asof.signal_date || '—')
      + ' · 行情 ' + (((asof.quote || [])[0]) || '—') + ' · ' + srcInfo;
    const n = ((S.pool && S.pool.count) != null) ? S.pool.count : ((d.pool || {}).count || 0);
    S.el.poolCount.textContent = String(n);
    S.el.btnPool.className = 'sel-btn sel-pool-btn' + (n ? ' on' : '') + (S.panel === 'poolview' ? ' open' : '');
    if (S.syncLiveBtn) S.syncLiveBtn();
  };

  const paintTabs = () => {
    const d = S.data || {};
    const gs = d.groups || [];
    const html = gs.map((x) => {
      const sigs = ((d.group_sigs || {})[x.key]) || [];
      const sel = P.sigs && P.sigs[x.key];
      const part = Array.isArray(sel) && sigs.length > 1 && sel.length < sigs.length;
      const zgOn = ZG_CLEAN_GROUPS.has(x.key) && P.zgClean !== false && x.clean_count != null;
      const dispCnt = zgOn ? x.clean_count : (x.count != null ? x.count : (x.rows || []).length);
      const rawCnt = x.count != null ? x.count : (x.rows || []).length;
      const tip = (zgOn ? ('精纯 ' + x.clean_count + ' / 原始 ' + rawCnt + ' · ') : '')
        + (sigs.length > 1 ? '点击切换分组；筛「类型」可只显示部分形态' : '点击切换分组');
      return '<button type="button" class="sel-tab' + (x.key === S.group ? ' on' : '')
        + (part ? ' part' : '') + '" data-g="' + esc(x.key) + '" title="' + esc(tip) + '">'
        + esc(x.name || x.key) + '<span class="n">' + dispCnt
        + '</span>' + (part ? '<span class="n">' + sel.length + '/' + sigs.length + '</span>' : '')
        + '</button>';
    }).join('');
    if (S.html.tabs !== html) { S.html.tabs = html; S.el.tabs.innerHTML = html; }
    if (!gs.length) S.el.tabs.innerHTML = '<span class="sel-hint">快照无分组。</span>';
  };

  const paintFilterBar = () => {
    const d = S.data || {};
    const allPools = (P.pools || []).length === POOLS.length;
    const mcapOn = S.mcap.min !== '' || S.mcap.max !== '';
    const boardsAll = (P.boards || []).length;
    const boardsOn = (P.boards || []).filter((x) => x.on !== false).length;
    const boardActive = !!(P.boardOn && boardsOn > 0);
    const sigs = ((d.group_sigs || {})[S.group]) || [];
    const sigSel = P.sigs && P.sigs[S.group];
    const sigPart = Array.isArray(sigSel) && sigs.length > 1 && sigSel.length < sigs.length;
    const rawGf = (d.group_filters || {})[S.group];
    const gf = Array.isArray(rawGf) ? rawGf : [];
    const mlKey = P.mainline || 'off';
    const gfVal = S.gradeFilter || '';
    const mNow = maOf(S.group);
    const actCnt = activeFilterItems().length;

    const g1 = [];
    g1.push('<button type="button" class="sel-pill-drop' + (allPools ? '' : ' on')
      + (S.panel === 'pool' ? ' open' : '')
      + '" data-panel="pool" title="选择板块范围（主板/创业板/科创板/北交所/含ST）">股票池 · <b>'
      + esc(poolSummary()) + '</b><span class="sel-caret">▾</span></button>');
    g1.push('<button type="button" class="sel-pill-drop' + (mcapOn ? ' on' : '')
      + (S.panel === 'mcap' ? ' open' : '')
      + '" data-panel="mcap" title="按流通市值区间筛选（缺值自动滤除）">市值 · <b>'
      + esc(mcapLabel(S.mcap)) + '</b><span class="sel-caret">▾</span></button>');
    g1.push('<div class="sel-seg" role="group" aria-label="0AMV 主线筛选"><span class="sel-seg-lbl">主线</span>'
      + ML_FILTER_OPTS.map((o) => '<button type="button" class="sel-seg-btn'
        + (mlKey === o.key ? ' on' : '') + '" data-mlopt="' + o.key + '" title="'
        + esc(o.tip) + '">' + esc(o.label) + '</button>').join('') + '</div>');
    g1.push('<div class="sel-seg" role="group" aria-label="评分等级筛选"><span class="sel-seg-lbl">等级</span>'
      + ['', 'S', 'A', 'B'].map((gk) => '<button type="button" class="sel-seg-btn'
        + (gfVal === gk ? ' on' : '') + '" data-grade="' + gk + '" title="'
        + (gk ? ('只看 ' + gk + ' 级打分标的') : '显示全部等级') + '">'
        + (gk || '全') + '</button>').join('') + '</div>');
    const bCnt = boardsAll ? (boardsOn !== boardsAll ? (boardsOn + '/' + boardsAll) : String(boardsOn)) : '';
    g1.push('<div class="sel-split' + (boardActive ? ' on' : '') + (S.panel === 'board' ? ' open' : '') + '">'
      + '<button type="button" class="sel-split-l" data-toggle="board" title="'
      + (boardsAll ? '一键开关自选板块筛选（二级/三级/概念取并集）' : '清单为空，点击打开自选板块设置')
      + '">自选板块' + (bCnt ? ' <b>' + esc(bCnt) + '</b>' : '') + '</button>'
      + '<button type="button" class="sel-split-r" data-panel="board" title="配置自选板块与目录搜索" aria-label="配置自选板块">⚙</button></div>');

    const g2 = [];
    if (ZG_CLEAN_GROUPS.has(S.group)) {
      const zc = P.zgClean !== false;
      g2.push('<button type="button" class="sel-pill-tog' + (zc ? ' on' : '')
        + '" data-toggle="zgclean" title="默认开：按 Z 哥精纯公式过滤，剔除死鱼/大银行/蜈蚣图/60日翻倍/下跌废砖；点击切回全量对照">'
        + '<span class="sel-dot"></span>精纯公式</button>');
    }
    if (S.pc && S.pc.state === 'ok') {
      g2.push('<button type="button" class="sel-pill-tog' + (S.pcOnly ? ' on' : '')
        + '" data-toggle="pconly" title="仅显示纯量价完美图命中标的（同战法形态匹配度≥75%）">'
        + '<span class="sel-dot"></span>✦ 仅看完美图</button>');
    }
    if (sigs.length > 1) {
      g2.push('<button type="button" class="sel-pill-drop' + (sigPart ? ' on' : '')
        + (S.panel === 'sig' ? ' open' : '')
        + '" data-panel="sig" title="筛选本组的子形态/类型">类型 · <b>'
        + (sigPart ? (sigSel.length + '/' + sigs.length) : '全')
        + '</b><span class="sel-caret">▾</span></button>');
    }
    const ntypeOn = !!(P.ntype && P.ntype.on);
    g2.push('<button type="button" class="sel-pill-tog' + (ntypeOn ? ' on' : '')
      + '" data-toggle="ntype" title="开 = 剔除「收盘 < 最近已确认缠论笔低点」的标的；关 = 仅展示标记不过滤">'
      + '<span class="sel-dot"></span>N型剔破</button>');
    g2.push('<div class="sel-split' + (mNow.kdjOn ? ' on' : '') + (S.panel === 'kdj' ? ' open' : '') + '">'
      + '<button type="button" class="sel-split-l" data-toggle="kdj" title="一键开关 KDJ 过滤（本组独立记忆）">'
      + 'KDJ <b>J&lt;' + esc(mNow.jMax) + '</b></button>'
      + '<button type="button" class="sel-split-r" data-panel="kdj" title="设置 KDJ J 上限" aria-label="设置 KDJ 阈值">⚙</button></div>');
    const maDef = Math.abs(mNow.shortOverLong - 0.995) < 1e-6 && Math.abs(mNow.closeOverLong - 0.995) < 1e-6;
    const maTxt = maDef ? '' : (' <b>' + esc(mNow.shortOverLong === mNow.closeOverLong
      ? ('≥' + mNow.shortOverLong) : (mNow.shortOverLong + '/' + mNow.closeOverLong)) + '</b>');
    g2.push('<div class="sel-split' + (mNow.maOn ? ' on' : '') + (S.panel === 'ma' ? ' open' : '') + '">'
      + '<button type="button" class="sel-split-l" data-toggle="ma" title="一键开关均线过滤（白线≥黄线×系数 且 收盘≥黄线×系数，本组独立记忆）">'
      + '均线' + maTxt + '</button>'
      + '<button type="button" class="sel-split-r" data-panel="ma" title="设置均线系数" aria-label="设置均线阈值">⚙</button></div>');
    if (S.group === '单针' || gf.some((f) => f.type === 'pin_rsv')) {
      g2.push('<div class="sel-split' + (P.pin.on ? ' on' : '') + (S.panel === 'pin' ? ' open' : '') + '">'
        + '<button type="button" class="sel-split-l" data-toggle="pin" title="一键开关单针长短期 RSV 过滤">'
        + '长短期 <b>≥' + esc(P.pin.longMin) + '/≤' + esc(P.pin.shortMax) + '</b></button>'
        + '<button type="button" class="sel-split-r" data-panel="pin" title="设置单针长短期 RSV 阈值" aria-label="设置长短期阈值">⚙</button></div>');
    }

    const g3 = '<button type="button" class="sel-pill-drop sel-all-btn'
      + (S.panel === 'all' ? ' open' : '') + (actCnt ? ' on' : '')
      + '" data-panel="all" title="展开全部筛选面板，统一查看与编辑所有条件">全部筛选'
      + (actCnt ? '<b class="sel-cnt">' + actCnt + '</b>' : '')
      + '<span class="sel-caret">▾</span></button>';

    const html = '<div class="sel-fgrp">' + g1.join('') + '</div>'
      + '<span class="sel-fsep" aria-hidden="true"></span>'
      + '<div class="sel-fgrp">' + g2.join('') + '</div>'
      + '<div class="sel-fgrp-end">' + g3 + '</div>';
    if (S.html.fbar !== html) {
      S.html.fbar = html;
      S.el.fbar.innerHTML = html;
    }
    S.el.fbar.classList.toggle('is-collapsed', !S.fbarOpen);
    syncSearchClear();
  };

  const syncFilterToggle = (n) => {
    const fb = S.el.btnFilter;
    if (!fb) return;
    fb.classList.toggle('on', n > 0);
    fb.classList.toggle('open', !!S.fbarOpen);
    fb.setAttribute('aria-expanded', S.fbarOpen ? 'true' : 'false');
    const html = '筛选' + (n > 0 ? ('<b class="sel-cnt">' + n + '</b>') : '') + '<span class="sel-caret">▾</span>';
    if (S.html.btnFilter !== html) { S.html.btnFilter = html; fb.innerHTML = html; }
  };

  const syncSearchClear = () => {
    if (S.el.searchWrap) {
      const clr = S.el.searchWrap.querySelector('[data-act="search-clear"]');
      if (clr) clr.hidden = !String(S.query || '');
      const inp = S.el.searchWrap.querySelector('[data-search]');
      if (inp && inp.value !== String(S.query || '')) inp.value = String(S.query || '');
    }
    const n = activeFilterItems().length;
    syncFilterToggle(n);
    const allBtn = S.el.fbar && S.el.fbar.querySelector('.sel-all-btn');
    if (allBtn) {
      allBtn.classList.toggle('on', n > 0);
      let cnt = allBtn.querySelector('.sel-cnt');
      if (n > 0) {
        if (!cnt) {
          cnt = document.createElement('b');
          cnt.className = 'sel-cnt';
          const caret = allBtn.querySelector('.sel-caret');
          allBtn.insertBefore(cnt, caret || null);
        }
        cnt.textContent = String(n);
      } else if (cnt) {
        cnt.remove();
      }
    }
  };

  const paintRegimeBanner = () => {
    const el = S.el.regime;
    const trig = S.el.btnRegime;
    if (!el) return;
    if (isEtf()) {
      el.hidden = true; el.className = 'sel-regime-bar'; el.textContent = ''; S.html.regime = '';
      if (trig) trig.hidden = true;
      return;
    }
    const d = S.data || {};
    const reg = d.amv_regime || {};
    const bear = reg.state === '空';
    const w = d.leader_pullback_watch || {};
    const wCnt = w.count != null ? w.count : (w.rows || []).length;
    let cls = '', html = '', trigLabel = '', trigTip = '';
    if (S.group === '精选Top30') {
      const g30 = groupOf('精选Top30') || {};
      const tm = g30.top30_meta || {};
      const n1 = tm.tier1 != null ? tm.tier1 : 0;
      const n2 = tm.tier2 != null ? tm.tier2 : 0;
      cls = 'watch';
      trigLabel = '纪律 ⓘ';
      trigTip = '每日精选观察池（精纯 ' + n1 + (n2 > 0 ? (' + 补位 ' + n2) : '') + '）与次日开盘纪律 · 点击展开';
      html = '<span><b>每日精选观察池（≤30只）</b> · 精纯 <b>' + n1 + '</b> 只'
        + (n2 > 0 ? (' + 防空池补位 <b>' + n2 + '</b> 只') : '')
        + ' · 已剔除慢银行/死鱼/蜈蚣图/60日翻倍/下跌废砖 · 按现网打分降序'
        + '<br>次日开盘纪律：右侧(B2/B3/砖/单针)涨跌超 ±4% 一律放弃，0%~+4% 温和红开直接买勿死等回踩；B1 可开盘买或 70% 开盘 + 30% 低挂 1.5%。</span>';
    } else if (S.group === '龙头回调' && bear) {
      cls = S.showLpWatch ? 'watch' : 'bear';
      trigLabel = S.showLpWatch ? ('观察池 ' + wCnt + ' ⓘ') : '空头防御 ⓘ';
      trigTip = '全A 活跃市值空头防御中 · 观察池命中 ' + wCnt + ' 只 · 点击展开切换';
      const txt = S.showLpWatch
        ? '<span><b>盘后复盘观察池已展开</b> · 以下 ' + wCnt + ' 只仅作技术形态复盘（跳过全A多头门控），非实盘信号（基准日 '
          + esc(reg.asof || d.date || '—') + '）</span>'
        : '<span><b>大盘空头防御中</b> · 全A 活跃市值处于空头状态（' + esc(reg.asof || d.date || '—')
          + '），龙头回调实盘列表默认锁定 0 只；观察池命中 ' + wCnt + ' 只</span>';
      const btnHtml = wCnt > 0
        ? '<button type="button" class="sel-mini" data-act="toggle-lp-watch">'
          + (S.showLpWatch ? '收起观察池 · 恢复实盘0只' : ('展开跳过大盘观察池 (' + wCnt + '只)')) + '</button>'
        : '';
      html = txt + btnHtml;
    } else if (S.group === '二次探底' && bear) {
      cls = 'warn';
      trigLabel = '左侧提示 ⓘ';
      trigTip = '全A 活跃市值空头，深跌二次探底为左侧底背离形态 · 点击展开';
      html = '<span><b>左侧结构策略提示</b> · 当前全A 活跃市值空头（' + esc(reg.asof || d.date || '—')
        + '），深跌二次探底为左侧底背离形态，请分批验证、严控仓位。</span>';
    }
    if (!html) {
      el.hidden = true; el.className = 'sel-regime-bar'; S.html.regime = ''; el.textContent = '';
      if (trig) trig.hidden = true;
      return;
    }
    if (trig) {
      trig.hidden = false;
      trig.textContent = trigLabel;
      trig.title = trigTip;
      trig.classList.toggle('on', !!S.regimeOpen);
      trig.setAttribute('aria-expanded', S.regimeOpen ? 'true' : 'false');
    }
    el.className = 'sel-regime-bar ' + cls;
    el.hidden = !S.regimeOpen;
    if (S.html.regime !== html) { S.html.regime = html; el.innerHTML = html; }
  };

  const paintSnapshot = () => {
    const d = S.data || {};
    const fr = d.freshness || {};
    const el = S.el.status;
    if (d.__error) {
      el.hidden = false; el.className = 'sel-err'; el.textContent = '选股快照加载失败：' + d.__error;
      S.el.note.hidden = true; S.el.note.textContent = '';
      return;
    }
    if (d.error) {
      el.hidden = false; el.className = 'sel-err'; el.textContent = '⚠ 选股快照未生成：' + d.error;
      S.el.note.hidden = true; S.el.note.textContent = '';
      return;
    }
    setStatus('', 'ok');
    if (fr.state === 'stale') {
      S.el.note.hidden = false;
      S.el.note.textContent = '⚠ 选股快照已过期：当前快照 ' + (fr.snapshot_date || '—')
        + '，应产日 ' + (fr.expected_date || '—') + '（' + (fr.produce_by || '18:00')
        + ' 前应有新版）。下表是旧交易日的选股，不是今天的。';
      return;
    }
    if ((d.mode || fr.mode) === 'intraday') {
      const meta = d.meta || {};
      const extra = (meta.notes || []).join('；');
      S.el.note.hidden = false;
      S.el.note.textContent = '盘中预估（' + (meta.generated_at || fr.generated_at || '—')
        + '）：信号与 9 列均按「历史收盘 + 今日实时 bar」重算；量能=至今累计（非全天），'
        + '14:45 后最接近收盘口径。收盘后盘后链产出快照，本页自动切回盘后定稿。'
        + (extra ? (' ' + extra) : '');
      return;
    }
    // 周末/盘前 freshness.state === 'unknown' 时保持 .sel-warn 隐藏，不再弹出假警报黄条
    const warns = [];
    if ((d.warnings || []).length) warns.push('⚠ 打分告警：' + (d.warnings || []).join('；'));
    if ((d.score_warn || []).length && !(d.warnings || []).length) warns.push('⚠ 打分告警：' + (d.score_warn || []).join('；'));
    if (warns.length) { S.el.note.hidden = false; S.el.note.textContent = warns.join(' '); }
    else { S.el.note.hidden = true; S.el.note.textContent = ''; }
  };

  const paintStat = () => {
    const g = groupOf(S.group) || { rows: [], count: 0 };
    const watchOn = S.group === '龙头回调' && S.showLpWatch;
    const raw = watchOn ? ((((S.data || {}).leader_pullback_watch || {}).rows || []).length) : (g.rows || []).length;
    const shown = S.view.length;
    const items = activeFilterItems();
    const sc = S.score || {};
    const statTip = '分组 ' + (g.name || g.key || '—') + (watchOn ? '（观察池）' : '')
      + ' · 原始 ' + raw + ' → 显示 ' + shown + (shown !== raw ? ('（滤除 ' + (raw - shown) + '）') : '')
      + (sc.state === 'ok' ? (' · 打分 ' + (sc.asof || '—') + ' 收盘口径' + (sc.stale ? '（偏旧）' : '')) : '');
    const head = '<span class="sel-stat-cnt" title="' + esc(statTip) + '"><b>' + shown + '</b>/' + raw + '</span>';
    const tags = items.length
      ? '<span class="sel-atags">' + items.map((it) => '<span class="sel-atag">' + esc(it.label)
        + '<button type="button" class="sel-atag-x" data-clear-filter="' + esc(it.key)
        + '" title="清除此筛选条件" aria-label="清除 ' + esc(it.label) + '">×</button></span>').join('') + '</span>'
      : '';
    const meta = [];
    if (sc.state === 'none') meta.push('<b class="sel-off" title="' + esc(sc.reason || '') + '">无打分</b>');
    const lb = liveBadgeHtml(S);
    if (lb) meta.push(lb);
    const html = head + tags + (meta.length ? '<span class="sel-stat-meta">' + meta.join(' · ') + '</span>' : '');
    if (S.html.stat !== html) { S.html.stat = html; S.el.stat.innerHTML = html; }
  };

  const emptyHtml = () => {
    const g = groupOf(S.group) || { rows: [], count: 0 };
    const reg = ((S.data || {}).amv_regime) || {};
    if (S.group === '龙头回调' && reg.state === '空' && !S.showLpWatch) {
      const wCnt = (((S.data || {}).leader_pullback_watch || {}).count) || 0;
      return '<div class="sel-empty-box"><span>大盘活跃市值空头防御中（' + esc(reg.asof || (S.data || {}).date || '—')
        + '），龙头回调实盘列表默认锁定 0 只；当前跳过大盘观察池有 ' + wCnt + ' 只，可在上方展开复盘。</span></div>';
    }
    const raw = (S.group === '龙头回调' && S.showLpWatch)
      ? ((((S.data || {}).leader_pullback_watch || {}).rows || []).length)
      : (g.rows || []).length;
    if (!raw) return '<div class="sel-empty-box"><span>该战法今日无命中（占位分组，数据源见 docs/selection_contract.md §2）。</span></div>';
    const items = activeFilterItems();
    const head = '当前筛选条件下无标的（本组共 ' + raw + ' 只）。';
    const why = items.length
      ? head + '生效条件：' + items.map((x) => x.label).join(' ｜ ') + '。'
      : head + '没有检测到生效的筛选条件 —— 可能是这批票缺关键字段（市值/归属/信号），请上报。';
    const resetBtn = items.length
      ? '<button type="button" class="sel-mini" data-act="reset-all">重置筛选</button>'
      : '';
    return '<div class="sel-empty-box"><span>' + esc(why) + '</span>' + resetBtn + '</div>';
  };

  return {
    paintTop, paintHead, paintSortBar, paintTabs, paintFilterBar, syncSearchClear, syncFilterToggle,
    paintRegimeBanner, paintSnapshot, paintStat, emptyHtml,
  };
}
