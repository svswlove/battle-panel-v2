// 选股卡顶栏、多期快照切换、策略分组标签、单层摊平筛选抽屉、大盘防御横幅与活跃条件统计条
import { POOLS, COLS, COLS_ETF } from './css.js';
import { esc } from './cells.js';
import { ZG_CLEAN_GROUPS, mcapLabel } from './prefs.js';
import { gradeBtnSummary } from './grade_slider.js';
import { buildPeriodTopControl, activePeriodDateOf, isHistoricalPeriod } from './history.js';
import { liveBadgeHtml } from './live.js';
import { buildSlotTopControl } from './slots.js';

const STOCK_SRC = '数据源：GET /api/selection（盘后/多期快照与入选涨幅追踪；窗口化渲染）· GET|POST /api/selection_prefs（筛选偏好）· GET /api/selection_pool（选股池）· POST /api/p/watchlist/add|remove。口径：信号=selectionsnap · 入选至今=(最新现价/入选基准价-1)×100%（缺价或停牌显—；回放态严格截断至回放日） · 要点提示=/api/p/score/hints_map · 右上角可切换多期历史快照或接入自定义公式插槽，仅供研究参考。';
const PC_SRC = '数据源：GET /api/p/perfect_chart/meta|rows（全市场纯量价双塔形态匹配快照）· 阶段二外置择时与排雷参考：GET /api/panic · GET /api/p/amv/regime|breadth · GET /api/p/score/map|hints_map（绝不篡改阶段一纯量价匹配度）。';
const ETF_SRC = '数据源：GET /api/selection_etf（etf_snapshot_latest.json）· 只做筛选排序，不重算指标 · 分类=engine/tools/etf_taxonomy.py · 量比=成交额/20日均额。';
const isReplayNow = () => { try { return !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay()); } catch (e) { return false; } };

export function buildCardShell(root, S, div, btn) {
  const wrap = div('sel-card'), top = div('sel-top'), title = div('sel-title', '选股'), modeWrap = div('sel-modewrap');
  modeWrap.setAttribute('data-pv-glide', 'pill');
  const btnModeStock = btn('sel-modebtn', '规则选股', { 'data-mode': 'stock', title: '按选股公式快照与精纯规则筛选' });
  const btnModePc = btn('sel-modebtn', '完美图海选', { 'data-mode': 'pc', title: '全市场纯量价形态匹配度海选（共用多维筛选与选股池）' });
  const btnModeEtf = btn('sel-modebtn', 'ETF', { 'data-mode': 'etf', title: '股票型 ETF 动量与低位信号筛选' });
  modeWrap.append(btnModeStock, btnModePc, btnModeEtf);
  const { periodCtrl, btnPeriodPrev, btnPeriodMenu, btnPeriodNext, btnPeriodLat } = buildPeriodTopControl(div, btn);
  const badgeFresh = div('sel-badge', '盘后快照 —'), sub = div('sel-sub', ''), topActs = div('sel-top-acts'), viewWrap = div('sel-viewwrap');
  viewWrap.setAttribute('role', 'group'); viewWrap.setAttribute('aria-label', '视图切换'); viewWrap.setAttribute('data-pv-glide', 'pill');
  const btnViewCard = btn('sel-modebtn', '卡片', { 'data-viewmode': 'card', title: '玻璃 Bento 卡片网格视图' });
  const btnViewList = btn('sel-modebtn', '紧凑列表', { 'data-viewmode': 'list', title: '高密度虚拟滚动紧凑列表' });
  viewWrap.append(btnViewCard, btnViewList);
  const btnPool = btn('sel-btn sel-pool-btn', '★ 选股池', { 'data-panel': 'poolview' }), poolCount = Object.assign(document.createElement('b'), { className: 'sel-cnt', textContent: '0' });
  btnPool.append(poolCount);
  const liveSplit = div('sel-split-btn');
  const btnLive = btn('sel-btn sel-split-main', '盘中现算', { 'data-act': 'live', title: '按当前行情重算全市场选股（含今日实时 bar），约 2~3 分钟；点击右侧 ▾ 可选择现算分组范围' });
  const btnLiveCfg = btn('sel-btn sel-split-drop', '▾', { 'data-act': 'live-menu', title: '设置盘中现算范围', 'aria-label': '设置盘中现算范围' });
  liveSplit.append(btnLive, btnLiveCfg);
  const { slotCtrl, btnSlot, btnSlotCfg } = buildSlotTopControl(div, btn);
  topActs.append(viewWrap, btnPool, liveSplit, slotCtrl, btn('sel-btn', '刷新', { 'data-act': 'refresh' }));
  top.append(title, modeWrap, periodCtrl, badgeFresh, sub, div('sel-grow'), topActs);

  const status = div('sel-err'), note = div('sel-warn'), pcBanner = div('sel-pc-banner'), toast = div('sel-toast', ''), tabs = div('sel-tabs'), ctrlbar = div('sel-ctrlbar');
  tabs.setAttribute('data-pv-glide', 'pill');
  status.hidden = note.hidden = pcBanner.hidden = toast.hidden = true;
  const btnFilter = Object.assign(btn('sel-pill-drop sel-fbar-tog', '', { 'data-act': 'toggle-fbar', title: '展开或收起单层筛选抽屉（所有筛选项一展即见）', 'aria-expanded': 'false' }), { innerHTML: '筛选<span class="sel-caret">▾</span>' });
  const pcCtrl = div('sel-pc-ctrl');
  pcCtrl.hidden = true;
  const btnTop30Strats = Object.assign(btn('sel-pill-drop sel-top30-btn', '', { 'data-panel': 'top30strats', title: '自由勾选参与精选Top30的策略战法', 'aria-expanded': 'false' }), { hidden: true, innerHTML: '精选策略<span class="sel-caret">▾</span>' });
  const btnRegime = Object.assign(btn('sel-pill-tog sel-regime-btn', '纪律 ⓘ', { 'data-act': 'toggle-regime', title: '查看当前分组纪律与大盘防御说明', 'aria-expanded': 'false' }), { hidden: true });
  const stat = div('sel-stat', ''), sortBar = div('sel-sortbar'), fbar = div('sel-fbar is-collapsed'), panels = div('sel-panels'), regime = div('sel-regime-bar');
  const gradePop = div('sel-grade-pop sel-fpop');
  gradePop.setAttribute('data-filter-pop', '1');
  gradePop.setAttribute('data-grade-pop', '1');
  gradePop.setAttribute('role', 'dialog');
  gradePop.setAttribute('aria-label', '筛选弹层');
  gradePop.hidden = true;
  ctrlbar.append(btnFilter, pcCtrl, btnTop30Strats, btnRegime, stat, sortBar);
  panels.hidden = regime.hidden = true;
  const head = div('sel-grid sel-head'), rows = div('sel-rows'), vp = div('sel-vp'), tableWrap = div('sel-tablewrap');
  vp.append(rows); tableWrap.append(head, vp);
  const legend = Object.assign(div('sel-lg'), { innerHTML: '<span><i class="l1"></i>收盘</span><span><i class="l2"></i>黄线</span><span><i class="l3"></i>白线</span><span style="margin-left:auto">近 30 交易日 · 三条线共用同一量纲 · 缺值留空不插值</span>' });
  const src = div('sel-src', STOCK_SRC);
  wrap.append(top, status, note, pcBanner, tabs, ctrlbar, fbar, gradePop, panels, regime, tableWrap, legend, toast, src); root.append(wrap);
  S.el = {
    wrap, top, title, modeWrap, btnModeStock, btnModePc, btnModeEtf, periodCtrl, btnPeriodPrev, btnPeriodMenu, btnPeriodNext, btnPeriodLat,
    badgeFresh, sub, viewWrap, btnViewCard, btnViewList, btnPool, poolCount, liveSplit, btnLive, btnLiveCfg, slotCtrl, btnSlot, btnSlotCfg,
    status, note, pcBanner, toast, tabs, ctrlbar, btnFilter, pcCtrl, btnTop30Strats, btnRegime, fbar, gradePop, panels, regime, stat, sortBar, head, rows, vp, tableWrap, legend, src,
  };
  return { wrap, vp, setSrc: (mode) => { src.textContent = mode === 'etf' ? ETF_SRC : (mode === 'pc' ? PC_SRC : STOCK_SRC); } };
}

export function createToolbarRenderer({ S, P, maOf, gfOf, groupOf, top30DefaultStrats, top30SelectedStrats, isTop30Custom, resolveTop30Meta, activeFilterItems, setStatus, setSrc, isEtf }) {
  const top30Summary = () => {
    const sel = top30SelectedStrats(), def = top30DefaultStrats();
    if (!isTop30Custom()) return `默认${def.length}项`;
    if (!sel.length) return '未选';
    const missing = def.filter((k) => !sel.includes(k)), added = sel.filter((k) => !def.includes(k));
    if (missing.length === 1 && !added.length) return `不含${missing[0]}`;
    return `${sel.length}项`;
  };
  const poolSummary = () => {
    const curPools = gfOf(S.group).pools || [];
    const on = POOLS.filter((p) => curPools.includes(p.key));
    return on.length === POOLS.length ? '全' : (on.length ? on.map((p) => p.short).join('') : '无');
  };
  const setVis = (el, show) => { if (el) { el.style.display = show ? '' : 'none'; el.hidden = !show; } };

  const paintHead = (cols) => {
    if (S.viewMode === 'card') { S.el.head.hidden = true; if (S.html.head !== '') { S.html.head = ''; S.el.head.innerHTML = ''; } return; }
    S.el.head.hidden = false;
    const html = (cols || COLS).map((c) => {
      if (!c.key) return `<div class="h ${c.cls || ''}">${esc(c.label)}</div>`;
      const act = S.sort.key === c.key, arrow = act ? (S.sort.dir === 1 ? ' ▼' : ' ▲') : ' ⇅';
      return `<div class="h sortable${act ? ' sorted' : ''}${c.key !== 'hint_tier' ? ' num' : ''}${c.cls ? ` ${c.cls}` : ''}" data-sort="${c.key}" title="${esc(c.tip || '点击排序')}">${esc(c.label)}${arrow}</div>`;
    }).join('');
    const headCls = `sel-grid sel-head${S.mode === 'etf' ? ' is-etf' : ''}`;
    if (S.html.head !== html || S.html.headCls !== headCls) { S.html.head = html; S.html.headCls = headCls; S.el.head.className = headCls; S.el.head.innerHTML = html; }
  };

  const paintSortBar = (cols) => {
    const isCard = S.viewMode === 'card';
    if (S.el.tableWrap) S.el.tableWrap.classList.toggle('is-card-view', isCard);
    if (!S.el.sortBar) return;
    if (!isCard) { S.el.sortBar.hidden = true; if (S.html.sortBar !== '') { S.html.sortBar = ''; S.el.sortBar.innerHTML = ''; } return; }
    S.el.sortBar.hidden = false;
    const baseCols = (cols || (isEtf() ? COLS_ETF : COLS)).filter((c) => !!c.key);
    const sortCols = (!isEtf() && (S.mode === 'pc' || (S.pc && S.pc.state === 'ok'))) ? [...baseCols, { key: 'pc_match', label: '完美图匹配度', tip: '按纯量价完美图同战法形态匹配度降序（未命中置底）' }] : baseCols;
    const curCol = sortCols.find((c) => c.key === S.sort.key) || null, curLabel = curCol ? `${curCol.label}${S.sort.dir === 1 ? ' ▼' : ' ▲'}` : '默认';
    const chips = [`<button type="button" class="sel-sort-chip${!S.sort.key ? ' on' : ''}" data-sort="" title="按默认快照顺序展示">默认</button>`,
      ...sortCols.map((c) => `<button type="button" class="sel-sort-chip${S.sort.key === c.key ? ' on' : ''}" data-sort="${esc(c.key)}" title="${esc(c.tip || '点击排序')}">${esc(c.label)}${S.sort.key === c.key ? (S.sort.dir === 1 ? ' ▼' : ' ▲') : ''}</button>`)].join('');
    const html = `<div class="sel-sort-drop"><button type="button" class="sel-pill-drop sel-sort-trig${curCol ? ' on' : ''}${S.sortOpen ? ' open' : ''}" data-act="toggle-sort" aria-expanded="${S.sortOpen ? 'true' : 'false'}" title="切换卡片排序维度">排序 · <b>${esc(curLabel)}</b><span class="sel-caret">▾</span></button><div class="sel-sort-pop${S.sortOpen ? ' open' : ''}" role="group" aria-label="排序维度">${chips}</div></div>`;
    if (S.html.sortBar !== html) { S.html.sortBar = html; S.el.sortBar.innerHTML = html; }
  };

  const syncPoolBadge = () => {
    const d = S.data || {}, n = (S.pool && S.pool.count != null) ? S.pool.count : ((d.pool || {}).count || 0), open = S.panel === 'poolview';
    S.el.poolCount.textContent = String(n);
    S.el.btnPool.className = `sel-btn sel-pool-btn${n ? ' on' : ''}${open ? ' open' : ''}`;
    if (open) S.el.btnPool.setAttribute('data-sel-anchor', 'filter'); else S.el.btnPool.removeAttribute('data-sel-anchor');
  };

  const syncFilterToggle = (n) => {
    const fb = S.el.btnFilter;
    if (!fb) return;
    fb.classList.toggle('on', n > 0); fb.classList.toggle('open', !!S.fbarOpen); fb.setAttribute('aria-expanded', S.fbarOpen ? 'true' : 'false');
    const html = `筛选${n > 0 ? `<b class="sel-cnt">${n}</b>` : ''}<span class="sel-caret">▾</span>`;
    if (S.html.btnFilter !== html) { S.html.btnFilter = html; fb.innerHTML = html; }
  };

  const paintTop = () => {
    const isCard = S.viewMode === 'card', isPc = S.mode === 'pc';
    if (S.el.btnViewCard) { S.el.btnViewCard.className = `sel-modebtn${isCard ? ' on' : ''}`; S.el.btnViewCard.setAttribute('aria-pressed', String(isCard)); }
    if (S.el.btnViewList) { S.el.btnViewList.className = `sel-modebtn${isCard ? '' : ' on'}`; S.el.btnViewList.setAttribute('aria-pressed', String(!isCard)); }
    if (S.el.btnModeStock) S.el.btnModeStock.className = `sel-modebtn${S.mode === 'stock' ? ' on' : ''}`;
    if (S.el.btnModePc) S.el.btnModePc.className = `sel-modebtn${isPc ? ' on' : ''}`;
    if (S.el.btnModeEtf) S.el.btnModeEtf.className = `sel-modebtn${isEtf() ? ' on' : ''}`;
    if (S.el.pcBanner) S.el.pcBanner.hidden = !isPc;
    if (S.el.pcCtrl) S.el.pcCtrl.hidden = !isPc;
    if (S.syncPeriodBtn) S.syncPeriodBtn();
    if (isEtf()) {
      const e = S.etf || {}, dt = new Date(), ymd = dt.getFullYear() * 10000 + (dt.getMonth() + 1) * 100 + dt.getDate();
      const dnum = Number(String(e.date || '').replace(/-/g, '')), stale = !!(dnum && dnum < ymd), st = e.stats || {}, catsN = (e.cats || []).length || '—';
      [S.el.legend, S.el.btnPool, S.el.liveSplit, S.el.slotCtrl].forEach((el) => setVis(el, false));
      if (S.el.btnLive) S.el.btnLive.style.display = 'none';
      if (S.el.btnTop30Strats) S.el.btnTop30Strats.hidden = true;
      if (S.el.btnRegime) S.el.btnRegime.hidden = true;
      setSrc('etf');
      Object.assign(S.el.badgeFresh, { textContent: e.ok ? `ETF快照 · ${e.date || '—'}` : 'ETF不可用', className: `sel-badge${!e.ok ? ' bad' : (stale ? '' : ' ok')}`, title: `ETF 快照（etf_snapshot 每日 16:50 前后覆盖）· 生成 ${e.generated_at || '—'}` });
      S.el.sub.textContent = `全量 ${st.rows != null ? st.rows : '—'} 只 · ${catsN} 类`;
      S.el.sub.title = `股票型 ETF 全量 ${st.rows != null ? st.rows : '—'} 只 · 分类 ${catsN} 类 · 数据日 ${e.date || '—'}`;
      return;
    }
    if (isPc) {
      const m = S.pcMeta || {}, avail = !!m.available;
      [S.el.liveSplit, S.el.slotCtrl].forEach((el) => setVis(el, false));
      if (S.el.btnLive) S.el.btnLive.style.display = 'none';
      if (S.el.btnTop30Strats) S.el.btnTop30Strats.hidden = true;
      if (S.el.btnRegime) S.el.btnRegime.hidden = true;
      setVis(S.el.btnPool, true); setVis(S.el.legend, !isCard); setSrc('pc');
      Object.assign(S.el.badgeFresh, {
        textContent: avail ? `完美图 · ${m.asof || '—'}` : '完美图未生成',
        className: `sel-badge${!avail ? ' warn' : (m.stale ? '' : ' ok')}`,
        title: avail ? `纯量价完美图快照 · 交易日 ${m.asof || '—'} · 生成 ${m.generated_at || m.mtime_str || '—'} · 模型 ${m.version || '—'}` : (m.reason || '完美图产物尚未生成'),
      });
      S.el.sub.textContent = avail ? `覆盖 ${m.universe_scored || 0} 只 · 纯量价双塔` : '待生成快照';
      S.el.sub.title = avail ? `口径 ${m.volume_anchor || 'V[t]/V[t-1]'} · 共振候选 ${m.resonance_candidates || 0} 只` : '';
      syncPoolBadge();
      return;
    }
    [S.el.btnPool, S.el.liveSplit, S.el.slotCtrl].forEach((el) => setVis(el, true));
    if (S.el.btnLive) S.el.btnLive.style.display = '';
    setVis(S.el.legend, !isCard); setSrc('stock');
    const d = S.data || {}, fr = d.freshness || {}, meta = d.meta || {}, st = fr.state || 'unknown', asof = d.asof || {};
    const snapDate = activePeriodDateOf(S) || d.date || fr.snapshot_date || '—', isHist = isHistoricalPeriod(S);
    const srcInfo = `来源 ${String(meta.source || '—')} · 生成 ${meta.generated_at || '—'}${meta.producer ? ` · ${meta.producer}` : ''}`;
    const bCfg = isHist
      ? [`历史期次 · ${snapDate}`, 'sel-badge warn', `正在回看历史期次 ${snapDate} 选股快照 · 入选至今涨幅截至 ${meta.price_cutoff || '最新行情'} · ${srcInfo}`]
      : (d.mode || fr.mode) === 'intraday'
        ? [`盘中预估 · ${snapDate}`, 'sel-badge warn', `盘中刷新产物（收盘后由盘后链 selectionsnap 定稿）· ${srcInfo}`]
        : st === 'fresh' ? [`盘后快照 · ${snapDate}`, 'sel-badge ok', `最新盘后快照 · 快照日 ${snapDate} · 应产时点 ${fr.produce_by || '18:00'} · ${srcInfo}`]
        : st === 'stale' ? [`快照过期 · ${snapDate}`, 'sel-badge bad', `快照日 ${fr.snapshot_date || '—'} · 应产日 ${fr.expected_date || '—'} · 应产时点 ${fr.produce_by || '18:00'} · ${srcInfo}`]
        : [`盘后快照 · ${snapDate}`, 'sel-badge', `休市/盘前状态（${fr.today_pending ? `今日盘后待 ${fr.produce_by || '18:00'} 后生成` : '非交易时段或交易日历未判定'}）· 快照日 ${snapDate} · ${srcInfo}`];
    Object.assign(S.el.badgeFresh, { textContent: bCfg[0], className: bCfg[1], title: bCfg[2] });
    S.el.sub.textContent = `命中 ${(d.stats || {}).hits != null ? d.stats.hits : '—'} · 打分 ${(d.stats || {}).scored != null ? d.stats.scored : '—'}`;
    S.el.sub.title = `信号 ${asof.signal_date || '—'} · 行情 ${(asof.quote || [])[0] || '—'} · ${srcInfo}`;
    syncPoolBadge();
    if (S.syncLiveBtn) S.syncLiveBtn(); if (S.syncSlotBtn) S.syncSlotBtn();
  };

  const paintTabs = () => {
    const d = S.data || {}, gs = d.groups || [], t30 = resolveTop30Meta();
    const cfOf = (x) => (x && x.carried_from) ? String(x.carried_from) : '';
    const carryTip = (cf) => ` · 沿用 ${cf} 盘后定稿（未参与本次盘中现算）`;
    const carryBadge = (cf) => cf ? '<span class="n" title="沿用盘后定稿">昨</span>' : '';
    const html = gs.map((x) => {
      const cf = cfOf(x);
      if (x.key === '精选Top30') {
        const cnt = t30.rows.length, custom = t30.custom;
        const tip = (custom ? `精选Top30（自定义策略：${t30.selected.length ? t30.selected.join(' / ') : '未选'} · 当前 ${cnt} 只）` : '点击切换精选Top30；可在下方「精选策略」自由勾选参与战法') + (cf ? carryTip(cf) : '');
        return `<button type="button" class="sel-tab${x.key === S.group ? ' on' : ''}${custom ? ' part' : ''}" data-g="${esc(x.key)}" title="${esc(tip)}">${esc(x.name || x.key)}<span class="n">${cnt}</span>${custom ? `<span class="n">${t30.selected.length}策</span>` : ''}${carryBadge(cf)}</button>`;
      }
      const sigs = (d.group_sigs || {})[x.key] || [], sel = P.sigs && P.sigs[x.key], part = Array.isArray(sel) && sigs.length > 1 && sel.length < sigs.length;
      const zgOn = ZG_CLEAN_GROUPS.has(x.key) && gfOf(x.key).zgClean !== false && x.clean_count != null, rawCnt = x.count != null ? x.count : (x.rows || []).length;
      const tip = `${zgOn ? `精纯 ${x.clean_count} / 原始 ${rawCnt} · ` : ''}${sigs.length > 1 ? '点击切换分组；筛「类型」可只显示部分形态' : '点击切换分组'}${cf ? carryTip(cf) : ''}`;
      return `<button type="button" class="sel-tab${x.key === S.group ? ' on' : ''}${part ? ' part' : ''}" data-g="${esc(x.key)}" title="${esc(tip)}">${esc(x.name || x.key)}<span class="n">${zgOn ? x.clean_count : rawCnt}</span>${part ? `<span class="n">${sel.length}/${sigs.length}</span>` : ''}${carryBadge(cf)}</button>`;
    }).join('');
    if (S.html.tabs !== html) { S.html.tabs = html; S.el.tabs.innerHTML = html; }
    if (!gs.length) S.el.tabs.innerHTML = '<span class="sel-hint">快照无分组。</span>';
  };

  const dropPill = (on, panel, label, val, tip) => { const open = S.panel === panel, anch = open && S.fbarOpen ? ' data-sel-anchor="filter"' : ''; return `<button type="button" class="sel-pill-drop${on ? ' on' : ''}${open ? ' open' : ''}" data-panel="${panel}"${anch} aria-expanded="${open ? 'true' : 'false'}" title="${esc(tip)}">${label} · <b>${esc(val)}</b><span class="sel-caret">▾</span></button>`; };
  const paintFilterBar = () => {
    const d = S.data || {}, gfNow = gfOf(S.group), mNow = maOf(S.group);
    const sigs = (d.group_sigs || {})[S.group] || [], sigSel = P.sigs && P.sigs[S.group], sigPart = Array.isArray(sigSel) && sigs.length > 1 && sigSel.length < sigs.length;
    const gf = Array.isArray((d.group_filters || {})[S.group]) ? d.group_filters[S.group] : [];
    const hasPin = S.group === '单针' || gf.some((f) => f.type === 'pin_rsv');
    const maSummary = mNow.maOn ? (mNow.shortOverLong === mNow.closeOverLong ? `≥${mNow.shortOverLong}` : `${mNow.shortOverLong}/${mNow.closeOverLong}`) : '不限';
    const gSum = gradeBtnSummary(gfNow.mlMinGrade, gfNow.stkMinGrade);
    const gOpen = S.panel === 'grade', gAnch = gOpen && S.fbarOpen ? ' data-sel-anchor="filter"' : '';
    const gradeBtn = `<button type="button" class="sel-pill-drop${gSum ? ' on' : ''}${gOpen ? ' open' : ''}" data-panel="grade"${gAnch} aria-expanded="${gOpen ? 'true' : 'false'}" title="主线/板块与个股等级双滑块筛选（本组独立记忆）">${gSum ? `<b>${esc(gSum)}</b>` : '等级'}<span class="sel-caret">▾</span></button>`;
    const g1 = [
      dropPill((gfNow.pools || []).length !== POOLS.length, 'pool', '股票池', poolSummary(), '选择板块范围（本组独立记忆）'),
      dropPill(S.mcap.min !== '' || S.mcap.max !== '', 'mcap', '市值', mcapLabel(S.mcap), '按流通市值区间筛选（本组独立记忆）'),
      gradeBtn,
      `<button type="button" class="sel-pill-tog${gfNow.mlRole ? ' on' : ''}" data-toggle="mlrole" title="只看具有「龙」或「军」角色的个股（本组独立记忆）"><span class="sel-dot"></span>龙/军</button>`,
    ];
    const g2 = S.mode === 'pc'
      ? []
      : [
        S.group === '精选Top30' ? dropPill(isTop30Custom(), 'top30strats', '精选策略', top30Summary(), '自由勾选哪些策略参与精选Top30') : '',
        sigs.length > 1 ? dropPill(sigPart, 'sig', '类型', sigPart ? `${sigSel.length}/${sigs.length}` : '全', '筛选本组的子形态/类型') : '',
        ZG_CLEAN_GROUPS.has(S.group) ? `<button type="button" class="sel-pill-tog${gfNow.zgClean !== false ? ' on' : ''}" data-toggle="zgclean" title="默认开：按精纯公式过滤（本组独立记忆）"><span class="sel-dot"></span>精纯公式</button>` : '',
        `<button type="button" class="sel-pill-tog${gfNow.pcOnly ? ' on' : ''}" data-toggle="pconly" title="只看同战法纯量价完美图匹配度 ≥75%（S级≥85% / A级≥75% · 本组独立记忆）"><span class="sel-dot"></span>✦ 完美图</button>`,
        `<button type="button" class="sel-pill-tog${gfNow.ntype && gfNow.ntype.on ? ' on' : ''}" data-toggle="ntype" title="剔除 N 型结构跌破防守位的标的（本组独立记忆）"><span class="sel-dot"></span>N型剔破</button>`,
        dropPill(!!mNow.kdjOn, 'kdj', 'KDJ', mNow.kdjOn ? `J<${mNow.jMax}` : '不限', '按 KDJ J 值上限过滤（本组独立记忆）'),
        dropPill(!!mNow.maOn, 'ma', '均线', maSummary, '按白线/收盘相对黄线比例过滤（本组独立记忆）'),
        hasPin ? dropPill(!!P.pin.on, 'pin', '长短期', P.pin.on ? `≥${P.pin.longMin}/≤${P.pin.shortMax}` : '不限', '单针长短期 RSV 区间过滤') : '',
      ].filter(Boolean);
    const resetBtn = '<div class="sel-fgrp-end"><button type="button" class="sel-mini" data-act="reset-all" title="重置当前策略组全部筛选条件">重置本组</button></div>';
    const html = `<div class="sel-fgrp">${g1.join('')}</div>${g2.length ? `<span class="sel-fsep" aria-hidden="true"></span><div class="sel-fgrp">${g2.join('')}</div>` : ''}${resetBtn}`;
    if (S.html.fbar !== html) { S.html.fbar = html; S.el.fbar.innerHTML = html; }
    if (S.el.btnTop30Strats) {
      const showT30 = S.mode === 'stock' && S.group === '精选Top30';
      S.el.btnTop30Strats.hidden = !showT30;
      if (showT30) {
        const custom = isTop30Custom(), open = S.panel === 'top30strats', tHtml = `精选策略 · <b>${esc(top30Summary())}</b><span class="sel-caret">▾</span>`;
        S.el.btnTop30Strats.classList.toggle('on', custom); S.el.btnTop30Strats.classList.toggle('open', open);
        S.el.btnTop30Strats.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (open && !S.fbarOpen) S.el.btnTop30Strats.setAttribute('data-sel-anchor', 'filter'); else S.el.btnTop30Strats.removeAttribute('data-sel-anchor');
        if (S.html.btnTop30Strats !== tHtml) { S.html.btnTop30Strats = tHtml; S.el.btnTop30Strats.innerHTML = tHtml; }
      }
    }
    S.el.fbar.classList.toggle('is-collapsed', !S.fbarOpen);
    syncFilterToggle(activeFilterItems().length);
  };

  const paintRegimeBanner = () => {
    const el = S.el.regime, trig = S.el.btnRegime;
    if (!el) return;
    const clear = () => { el.hidden = true; el.className = 'sel-regime-bar'; el.textContent = ''; S.html.regime = ''; if (trig) trig.hidden = true; };
    if (S.mode !== 'stock') return clear();
    const d = S.data || {}, reg = d.amv_regime || {}, bear = reg.state === '空', asof = esc(reg.asof || d.date || '—');
    const w = d.leader_pullback_watch || {}, wCnt = w.count != null ? w.count : (w.rows || []).length;
    let cfg = null;
    if (S.group === '精选Top30') {
      const tm = resolveTop30Meta(), n1 = tm.tier1 || 0, n2 = tm.tier2 || 0;
      const stratNote = tm.custom ? ` · 已选策略：<b>${esc(tm.selected.length ? tm.selected.join(' / ') : '未选')}</b>` : '';
      cfg = ['watch', '纪律 ⓘ', `每日精选观察池（精纯 ${n1}${n2 > 0 ? ` + 补位 ${n2}` : ''}）与次日开盘纪律 · 点击展开`,
        `<span><b>每日精选观察池（≤${tm.cap || 30}只）</b>${stratNote} · 精纯 <b>${n1}</b> 只${n2 > 0 ? ` + 防空池补位 <b>${n2}</b> 只` : ''} · 已剔除慢银行/死鱼/蜈蚣图/60日翻倍/下跌废砖 · 按现网打分降序<br>次日开盘纪律：右侧(B2/B3/砖/单针)涨跌超 ±4% 一律放弃，0%~+4% 温和红开直接买勿死等回踩；B1 可开盘买或 70% 开盘 + 30% 低挂 1.5%。</span>`];
    } else if (S.group === '龙头回调' && bear) {
      cfg = [S.showLpWatch ? 'watch' : 'bear', S.showLpWatch ? `观察池 ${wCnt} ⓘ` : '空头防御 ⓘ', `全A 活跃市值空头防御中 · 观察池命中 ${wCnt} 只 · 点击展开切换`,
        (S.showLpWatch ? `<span><b>盘后复盘观察池已展开</b> · 以下 ${wCnt} 只仅作技术形态复盘（跳过全A多头门控），非实盘信号（基准日 ${asof}）</span>`
          : `<span><b>大盘空头防御中</b> · 全A 活跃市值处于空头状态（${asof}），龙头回调实盘列表默认锁定 0 只；观察池命中 ${wCnt} 只</span>`)
        + (wCnt > 0 ? `<button type="button" class="sel-mini" data-act="toggle-lp-watch">${S.showLpWatch ? '收起观察池 · 恢复实盘0只' : `展开跳过大盘观察池 (${wCnt}只)`}</button>` : '')];
    } else if (S.group === '二次探底' && bear) {
      cfg = ['warn', '左侧提示 ⓘ', '全A 活跃市值空头，深跌二次探底为左侧底背离形态 · 点击展开', `<span><b>左侧结构策略提示</b> · 当前全A 活跃市值空头（${asof}），深跌二次探底为左侧底背离形态，请分批验证、严控仓位。</span>`];
    }
    if (!cfg) return clear();
    if (trig) { trig.hidden = false; trig.textContent = cfg[1]; trig.title = cfg[2]; trig.classList.toggle('on', !!S.regimeOpen); trig.setAttribute('aria-expanded', S.regimeOpen ? 'true' : 'false'); }
    el.className = `sel-regime-bar ${cfg[0]}`; el.hidden = !S.regimeOpen;
    if (S.html.regime !== cfg[3]) { S.html.regime = cfg[3]; el.innerHTML = cfg[3]; }
  };

  const paintSnapshot = () => {
    const d = S.data || {}, fr = d.freshness || {}, el = S.el.status, meta = d.meta || {};
    if (d.__error || d.error) { el.hidden = false; el.className = 'sel-err'; el.textContent = d.__error ? `选股快照加载失败：${d.__error}` : `⚠ 选股快照未生成：${d.error}`; S.el.note.hidden = true; S.el.note.textContent = ''; return; }
    setStatus('', 'ok');
    const setNote = (txt) => { S.el.note.hidden = !txt; S.el.note.textContent = txt; };
    if (isHistoricalPeriod(S)) {
      const pDate = activePeriodDateOf(S), cut = meta.price_cutoff || '最新行情', kindNote = meta.period_kind === 'pool' ? '（历史选股池归档）' : '';
      return setNote(`📅 当前正在浏览历史选股期次「${pDate}」${kindNote}：每只标的显示当期入选基准价，并按截至 ${cut} 的价格计算「入选至今」累计涨幅；点顶栏「回最新」返回最新期。`);
    }
    if (fr.state === 'stale') return setNote(`⚠ 选股快照已过期：当前快照 ${fr.snapshot_date || '—'}，应产日 ${fr.expected_date || '—'}（${fr.produce_by || '18:00'} 前应有新版）。下表是旧交易日的选股，不是今天的。`);
    if ((d.mode || fr.mode) === 'intraday') {
      const curGrp = (typeof groupOf === 'function' ? groupOf(S.group) : null) || (d.groups || []).find((g) => g && g.key === S.group) || null;
      if (curGrp && curGrp.carried_from) return setNote(`⚠ 当前分组「${curGrp.name || curGrp.key || S.group}」未在本次盘中现算范围内，沿用 ${curGrp.carried_from} 盘后定稿（仅行内涨跌幅叠加了实时行情）；点击右上角「盘中现算 ▾」勾选该组后重算。`);
      const extra = (meta.notes || []).join('；');
      return setNote(`盘中预估（${meta.generated_at || fr.generated_at || '—'}）：信号与各列均按「历史收盘 + 今日实时 bar」重算；量能=至今累计（非全天），14:45 后最接近收盘口径。收盘后盘后链产出快照，本页自动切回盘后定稿。${extra ? ` ${extra}` : ''}`);
    }
    const w = (d.warnings || []).length ? d.warnings : (d.score_warn || []);
    setNote(w.length ? `⚠ 打分告警：${w.join('；')}` : '');
  };

  const paintStat = () => {
    const g = groupOf(S.group) || { rows: [], count: 0 }, watchOn = S.mode === 'stock' && S.group === '龙头回调' && S.showLpWatch;
    const raw = S.mode === 'pc' ? (S.pcMappedRows || []).length : (watchOn ? (((S.data || {}).leader_pullback_watch || {}).rows || []).length : (S.group === '精选Top30' ? resolveTop30Meta().rows.length : (g.rows || []).length)), shown = S.view.length, items = activeFilterItems(), sc = S.score || {}, lb = liveBadgeHtml(S);
    const statTip = `分组 ${g.name || g.key || '—'}${watchOn ? '（观察池）' : ''} · 原始 ${raw} → 显示 ${shown}${shown !== raw ? `（滤除 ${raw - shown}）` : ''}${sc.state === 'ok' ? ` · 打分 ${sc.asof || '—'} 收盘口径${sc.stale ? '（偏旧）' : ''}` : ''}`;
    const tags = (!S.fbarOpen && items.length) ? `<span class="sel-atags">${items.map((it) => `<span class="sel-atag">${esc(it.label)}<button type="button" class="sel-atag-x" data-clear-filter="${esc(it.key)}" title="清除此筛选条件" aria-label="清除 ${esc(it.label)}">×</button></span>`).join('')}</span>` : '';
    const meta = [...(sc.state === 'none' ? [`<b class="sel-off" title="${esc(sc.reason || '')}">无打分</b>`] : []), ...(lb ? [lb] : [])];
    const html = `<span class="sel-stat-cnt" title="${esc(statTip)}"><b>${shown}</b>/${raw}</span>${tags}${meta.length ? `<span class="sel-stat-meta">${meta.join(' · ')}</span>` : ''}`;
    if (S.html.stat !== html) { S.html.stat = html; S.el.stat.innerHTML = html; }
  };

  const emptyHtml = () => {
    if (S.mode === 'pc') {
      if (!S.pcMeta || !S.pcMeta.available) {
        const replay = isReplayNow(), dis = (S.pcRefreshing || replay) ? ' disabled' : '';
        const reason = (S.pcMeta && S.pcMeta.reason) || '基于本地 K 线库纯 CPU 推理，约 4–5 秒即可生成全市场完美图快照';
        return `<div class="sel-empty-box"><span>纯量价完美图产物尚未生成：${esc(reason)}</span><button type="button" class="sel-btn primary" data-act="pc-refresh"${dis}>${S.pcRefreshing ? '本地计算中，请稍候…' : '✦ 立即生成完美图'}</button></div>`;
      }
      const rawPc = (S.pcMappedRows || []).length;
      if (!rawPc) {
        const hasCustomPc = S.pcMinScore !== 70 || S.pcExcludeDirty === false;
        return `<div class="sel-empty-box"><span>当前策略尺子与海选阈值（≥${esc(String(S.pcMinScore || 70))}%${S.pcExcludeDirty !== false ? ' · 排除脏图' : ''}）下无命中标的。</span>${hasCustomPc ? '<button type="button" class="sel-mini" data-act="reset-all">重置筛选</button>' : ''}</div>`;
      }
      const pcItems = activeFilterItems();
      return `<div class="sel-empty-box"><span>当前筛选条件下无标的（本组海选共 ${rawPc} 只）。${pcItems.length ? `生效条件：${esc(pcItems.map((x) => x.label).join(' ｜ '))}。` : ''}</span><button type="button" class="sel-mini" data-act="reset-all">重置筛选</button></div>`;
    }
    const g = groupOf(S.group) || { rows: [] }, reg = (S.data || {}).amv_regime || {};
    if (S.group === '龙头回调' && reg.state === '空' && !S.showLpWatch) return `<div class="sel-empty-box"><span>大盘活跃市值空头防御中（${esc(reg.asof || (S.data || {}).date || '—')}），龙头回调实盘列表默认锁定 0 只；当前跳过大盘观察池有 ${((S.data || {}).leader_pullback_watch || {}).count || 0} 只，可在上方展开复盘。</span></div>`;
    const raw = (S.group === '龙头回调' && S.showLpWatch) ? (((S.data || {}).leader_pullback_watch || {}).rows || []).length : (S.group === '精选Top30' ? resolveTop30Meta().rows.length : (g.rows || []).length);
    if (!raw) {
      if (S.group === '精选Top30' && isTop30Custom()) {
        const msg = top30SelectedStrats().length ? '当前所选策略今日无符合精选条件的标的（需流通市值≥40亿且通过体检门）。' : '未勾选任何参与策略（请在上方「精选策略」勾选战法，或恢复默认5战法）。';
        return `<div class="sel-empty-box"><span>${esc(msg)}</span><button type="button" class="sel-mini" data-act="top30-reset">恢复默认5战法</button></div>`;
      }
      return '<div class="sel-empty-box"><span>该战法当前期次无命中（占位分组，数据源见 docs/selection_contract.md §2）。</span></div>';
    }
    const items = activeFilterItems();
    const why = `当前筛选条件下无标的（本组共 ${raw} 只）。${items.length ? `生效条件：${items.map((x) => x.label).join(' ｜ ')}。` : '没有检测到生效的筛选条件 —— 可能是这批票缺关键字段（市值/归属/信号），请上报。'}`;
    return `<div class="sel-empty-box"><span>${esc(why)}</span>${items.length ? '<button type="button" class="sel-mini" data-act="reset-all">重置筛选</button>' : ''}</div>`;
  };

  return { paintTop, paintHead, paintSortBar, paintTabs, paintFilterBar, syncFilterToggle, paintRegimeBanner, paintSnapshot, paintStat, emptyHtml };
}
