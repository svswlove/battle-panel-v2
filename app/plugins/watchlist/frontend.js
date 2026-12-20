// 自选池卡片前端入口（状态管理、v6 体检只读集成、3 层卡片视图与生命周期；透传 data-role="kline" / data-role="sector" / data-open-kline / data-open-amv）
import { EOD_TTL, MOD, PAYLOAD_CACHE_MS, LEVELS_CACHE_MS, HINTS_CACHE_MS, esc, code6, num, pct, signCls, errText, relTime, readMode, writeMode, readView, writeView, readFont, ensureStyle } from './frontend/css.js';
import { fresh, createSparkHydrator } from './frontend/spark.js';
import { FILTER_LABELS, isCoreHit, filterGroupItems, sortedGroupItems, summaryBarHtml, buildLevelIndex, listTableHtml, stockRowMeta, sectorLinksHtml, sectorCardHtml, isMmddGroup, groupBarHtml } from './frontend/render.js';
import { bindWatchlistActions } from './frontend/actions.js';
import { ensureMenuStyle } from './frontend/group_menu.js';

ensureStyle();
ensureMenuStyle();

const mkEl = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const syncToggle = (box, sel, key, val) => { if (box) box.querySelectorAll(sel).forEach((b) => { const on = b.dataset[key] === val; b.classList.toggle('is-on', on); b.setAttribute('aria-pressed', String(on)); }); };
const mkSeg = (cls, items, attr, btnCls, lead) => {
  const box = mkEl('div', cls);
  if (lead) box.append(lead);
  for (const [k, label] of items) { const b = mkEl('button', btnCls, label); b.type = 'button'; b.dataset[attr] = k; box.append(b); }
  return box;
};

const stockCardHtml = (S, it) => {
  const { q, sec, hit, rowHasBad, scVal, scGrade, tipStr, allChips, c6, ka, qsrc } = stockRowMeta(S, it, 2);
  const isCore = !rowHasBad && isCoreHit(hit), fullTip = tipStr || '暂无 v6 体检数据', firstBuy = (it.badges || [])[0];
  const scBadge = scVal ? '<span class="wl-card-sc" title="v6 通用打分"><b>' + esc(scVal) + '</b>' + (scGrade ? '<i class="wl-dsg g-' + esc(scGrade) + '">' + esc(scGrade) + '</i>' : '') + '</span>' : '';
  const cornerBadge = rowHasBad ? '<span class="wl-htag bad" title="' + esc(fullTip) + '">红灯</span>' : (firstBuy ? '<span class="wl-bd" title="' + esc(firstBuy.desc || '') + '">' + esc(firstBuy.label) + '</span>' : '');
  return '<div class="wl-wc' + (rowHasBad ? ' is-risk' : (isCore ? ' is-core' : '')) + '" draggable="true" data-ctx="stock" data-code="' + esc(it.code) + '" data-name="' + esc(it.name || c6) + '" data-kind="stock" data-group="' + esc(it.group || '') + '" title="拖拽卡片空白处/⋮⋮可改序换组 · 拖拽股名可投喂桌宠"><div class="wl-chart-box is-stock">'
    + '<div class="wl-ov-tl"><span class="wl-nm is-link" ' + ka + ' title="点名称看 K 线（' + esc(c6) + '）">' + esc(it.name || c6) + '</span><span class="wl-cd is-link" ' + ka + ' title="点代码看 K 线">' + esc(c6) + '</span></div>'
    + '<div class="wl-ov-tr" title="' + qsrc + '"><span class="wl-price">' + num(q.price, 2) + '</span><span class="wl-chg ' + signCls(q.change_pct) + '">' + pct(q.change_pct) + '</span></div>'
    + '<div class="wl-ov-act"><span class="wl-grip" aria-hidden="true" title="拖拽可改顺序 / 拖到分组换组">⋮⋮</span><button type="button" class="wl-x" data-role="remove" data-code="' + esc(it.code) + '" title="从当前分组移出">✕</button></div>'
    + '<svg class="wl-main" viewBox="0 0 100 64" preserveAspectRatio="none" aria-hidden="true"></svg><svg class="wl-sub" viewBox="0 0 100 22" preserveAspectRatio="none" aria-hidden="true"></svg></div>'
    + '<div class="wl-wc-ft"><div class="wl-wc-hints" title="' + esc(fullTip) + '">' + scBadge + cornerBadge
    + (allChips.map((c) => '<span class="wl-htag ' + c.cls + '">' + esc(c.txt) + '</span>').join('') || '<span class="wl-hint-calm">' + (hit ? '平稳观察' : '—') + '</span>')
    + sectorLinksHtml(sec.l2, sec.true_cluster) + '</div></div></div>';
};

export default {
  cards: [{
    id: 'watchlist.main', title: '自选池', slot: 'main', order: 50, refreshEvery: 5000,

    async mount(root, ctx) {
      root.textContent = '';
      const S = {
        ctx, root, mode: readMode(), view: readView(), font: readFont(),
        sort: { key: 'order', dir: 'asc' }, filter: '', group: '', data: null, levels: {},
        eod: MOD.eod, live: MOD.live, secEod: MOD.secEod, secLive: MOD.secLive,
        els: new Map(), drag: null, editing: false,
        searchTimer: null, searchSeq: 0, liveSeq: 0, eodSeq: 0, hintsSeq: 0,
        simBusy: false, simPending: null, bodyKey: '', alive: true, onDocDown: null, onWlUpdated: null, el: {},
      };
      this._wl = S;
      const api = ctx.api, div = (c, t) => mkEl('div', c, t);
      const showMsg = (text, isErr) => { if (S.el.msg) { S.el.msg.textContent = text || ''; S.el.msg.classList.toggle('is-err', !!isErr); } };
      const emit = (name, detail) => {
        let handled = false;
        try { const ev = new CustomEvent(name, { detail, bubbles: true, cancelable: true }); document.dispatchEvent(ev); handled = ev.defaultPrevented; } catch (e) {}
        if (!handled) console.debug('[watchlist] 无监听方：', name, detail);
      };

      const wrap = div('wl-root'), head = div('wl-head'), title = mkEl('h2', 'wl-title', '自选池'), meta = div('wl-meta', '');
      wrap.dataset.wlFont = S.font;
      const search = div('wl-search'), input = Object.assign(mkEl('input'), { type: 'text', placeholder: '搜股票 / 板块 / 代码…', autocomplete: 'off', spellcheck: false }), drop = div('wl-drop');
      drop.hidden = true; input.setAttribute('aria-label', '搜索后加入自选池'); search.append(input, drop);
      const mmddWrap = div('wl-mmdd-wrap'), mmddLbl = mkEl('span', 'wl-mmdd-lbl', '选股'), mmdd = div('wl-groups wl-mmdd');
      mmddWrap.append(mmddLbl, mmdd);
      const viewBox = mkSeg('wl-view-seg', [['list', '列表'], ['card', '卡片']], 'wlView', 'wl-view-btn');
      const fontBox = mkSeg('wl-font-seg', [['sm', '小'], ['md', '中'], ['lg', '大']], 'wlFont', 'wl-font-btn', mkEl('span', 'wl-font-lbl', '字号'));
      const dispWrap = div('wl-pop-wrap'), dispBtn = Object.assign(mkEl('button', 'wl-tool-pill', 'Aa'), { type: 'button', title: '显示设置（字号：小 / 中 / 大）' });
      const dispPop = div('wl-pop'); dispPop.hidden = true;
      const dispRow = div('wl-pop-row'); dispRow.append(mkEl('span', '', '卡片字号'), fontBox); dispPop.append(dispRow);
      dispBtn.addEventListener('click', (ev) => { ev.stopPropagation(); dispPop.hidden = !dispPop.hidden; });
      dispWrap.append(dispBtn, dispPop);
      const ledgerBtn = Object.assign(mkEl('button', 'wl-tool-pill', '📥 识股'), { type: 'button', title: '文本/截图批量识股入池 · 导入券商交割单与真实持仓（直连 K 线 B/S 点）' });
      ledgerBtn.addEventListener('click', () => emit('panel:open-real-ledger', { group: S.group }));
      const modeBox = div('wl-mode'), toolbar = div('wl-toolbar'), bar = div('wl-bar'), groups = div('wl-groups'), summary = div('wl-summary'), msg = div('wl-msg', ''), body = div('wl-body');
      toolbar.append(ledgerBtn, viewBox, modeBox, dispWrap);
      head.append(meta, div('wl-gap'), toolbar);
      bar.append(groups, mmddWrap); summary.hidden = true;
      const src = div('wl-src', '列表视图为 6 列高信号排布（点击表头排序，点 # 恢复拖拽序）；点击上方体检摘要胶囊可就地聚焦筛选；支持列表/卡片切换、拖拽改序与拖入分组标签换组。v6 打分与体检提示直连 score 插件唯一源（收盘口径），防线取自 focus_levels，买点徽标取自 buy_signal.db。');
      const ld = div('wl-loading'); ld.append(div('wl-spin'), div('wl-loading-txt', '正在加载自选池…')); body.append(ld);
      wrap.append(head, bar, summary, msg, body, src); root.append(wrap);
      S.el = { wrap, head, title, meta, input, drop, mmdd, view: viewBox, font: fontBox, bar, groups, summary, mode: modeBox, msg, body, src };

      const groupsOf = () => (S.data && S.data.groups) || [];
      const itemGroupsOf = (x) => (Array.isArray(x.groups) && x.groups.length ? x.groups : (x.group ? [x.group] : []));
      const itemsForGroup = (gid) => ((S.data && S.data.items) || []).filter((x) => {
        const igs = itemGroupsOf(x);
        return igs.includes(gid) && (gid !== 'stock_default' || x.kind === 'stock');
      });
      const groupItems = () => itemsForGroup(S.group);
      const findGroup = (gid) => groupsOf().find((g) => g.id === gid) || null;
      const { hydrate } = createSparkHydrator({ S, api, groupItems });

      const renderMmdd = () => {
        if (!S.el.mmdd) return;
        const gs = groupsOf().filter(isMmddGroup).sort((a, b) => String(b.name).localeCompare(String(a.name)));
        mmddWrap.hidden = !gs.length;
        S.el.mmdd.innerHTML = gs.length
          ? gs.map((g) => '<span class="wl-group' + (g.id === S.group ? ' is-on' : '') + '" data-gid="' + esc(g.id) + '" data-gkind="stock" data-gname="' + esc(g.name) + '" title="' + esc(String(g.name) + ' 每日选股 · ' + (Number(g.count) || 0) + ' 只 · 右键管理/同步') + '">' + esc(g.name) + '<span class="wl-gn">' + (Number(g.count) || 0) + '</span></span>').join('')
          : '';
      };
      mmdd.addEventListener('click', (ev) => { const pill = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null; if (pill && pill.dataset.gid && pill.dataset.gid !== S.group) { S.group = pill.dataset.gid; S.filter = ''; render(); } });
      const renderFontToggle = () => { if (S.el.wrap) S.el.wrap.dataset.wlFont = S.font; syncToggle(S.el.font, '.wl-font-btn', 'wlFont', S.font); };
      viewBox.addEventListener('click', (ev) => { const btn = ev.target && ev.target.closest ? ev.target.closest('[data-wl-view]') : null; const k = btn && btn.dataset.wlView; if (k && S.view !== k) { S.view = k; writeView(k); lastSig = ''; render(); } });

      const renderMode = () => {
        S.el.mode.textContent = '';
        const sw = Object.assign(mkEl('button', 'wl-sw' + (S.mode === 'live' ? ' is-live' : '')), { type: 'button', title: '盘后=收盘数据 · 实时=当日分时' });
        sw.setAttribute('aria-label', '盘后/实时切换'); sw.setAttribute('aria-pressed', String(S.mode === 'live'));
        sw.append(document.createElement('i'));
        sw.addEventListener('click', () => switchMode(S.mode === 'live' ? 'eod' : 'live'));
        S.el.mode.append(mkEl('span', 'wl-mode-t' + (S.mode === 'eod' ? ' is-on' : ''), '盘后'), sw, mkEl('span', 'wl-mode-t' + (S.mode === 'live' ? ' is-on' : ''), '实时'));
      };

      let lastSig = '';
      const eodStale = () => S.view === 'card' && groupItems().some((it) => it.kind === 'stock' && !fresh(S.eod.get(it.code), EOD_TTL));
      const dataSig = (d) => {
        const items = (d && d.items) || [];
        return [d && d.quote_asof || '', S.mode, S.view, S.sort ? S.sort.key + ':' + S.sort.dir : '', S.group, S.filter || '', items.length].join('#')
          + items.map((it) => { const q = it.quote || {}; return '|' + [it.code, itemGroupsOf(it).join('+'), it.order, q.price, q.change_pct, it.regime, it.level, it.pct, (it.badges || []).map((b) => (b && b.label) || '').join('+')].join(','); }).join('');
      };

      const tryPatchPriceCells = (visible, isSec, nextBodyKey, effectiveLive) => {
        if (!S.el.body || S.bodyKey !== nextBodyKey) return false;
        const isList = S.view !== 'card', list = isList ? sortedGroupItems(S, visible, isSec) : visible;
        const nodes = S.el.body.querySelectorAll(isList ? 'tbody tr.wl-tr' : '.wl-grid > .wl-wc');
        if (!nodes.length || nodes.length !== list.length || list.some((it, i) => nodes[i].dataset.code !== it.code || (nodes[i].dataset.kind === 'sector') !== isSec)) return false;
        list.forEach((it, i) => {
          const el = nodes[i], q = it.quote || {};
          if (isSec) {
            const cEl = isList ? (el.children[4] && el.children[4].querySelector('span')) : el.querySelector('[data-kv="0"] b'), dEl = isList && el.children[5] && el.children[5].querySelector('.wl-list-lv');
            if (cEl) { cEl.className = signCls(it.pct); cEl.textContent = pct(it.pct); }
            if (dEl) dEl.textContent = it.quote_date || '—';
          } else {
            const pEl = el.querySelector(isList ? '.wl-px-main' : '.wl-price'), cEl = el.querySelector(isList ? '.wl-px-chg' : '.wl-chg'), box = isList && el.querySelector('.wl-px-cell');
            if (pEl) pEl.textContent = num(q.price, 2);
            if (cEl) { cEl.className = (isList ? 'wl-px-chg ' : 'wl-chg ') + signCls(q.change_pct); cEl.textContent = pct(q.change_pct); }
            if (box) box.title = (effectiveLive && it.quote_source === 'live') ? '实时（tick_feed）' : '收盘';
          }
        });
        return true;
      };

      const renderBody = (opts) => {
        const items = groupItems(), isSec = (findGroup(S.group) || { kind: 'stock' }).kind === 'sector', clearBody = () => { S.bodyKey = ''; S.els = new Map(); S.el.body.textContent = ''; };
        if (!items.length) { clearBody(); S.el.body.append(div('wl-empty-hint', '「' + ((findGroup(S.group) || {}).name || '该分组') + '」暂无条目。用顶部搜索框加入，或把其它分组的条目拖到上方同类型分组标签。')); return; }
        const visible = filterGroupItems(S, items, isSec);
        if (!visible.length) { clearBody(); S.el.body.innerHTML = '<div class="wl-filter-empty"><span>当前筛选「' + esc(FILTER_LABELS[S.filter] || S.filter) + '」下暂无标的</span><button type="button" class="wl-reset-btn" data-act="reset-filter">查看全组</button></div>'; return; }
        const nextBodyKey = [S.group, S.view, isSec ? '1' : '0', S.filter || '', S.sort ? S.sort.key + ':' + S.sort.dir : '', MOD.levels.at || 0, MOD.hints.at || 0].join('#');
        if (opts && opts.patchPrices && tryPatchPriceCells(visible, isSec, nextBodyKey, (opts && opts.forceLive) || S.mode === 'live')) return;
        clearBody(); S.bodyKey = nextBodyKey;
        if (S.view !== 'card') { S.el.body.innerHTML = listTableHtml(S, visible, isSec); S.el.body.querySelectorAll('.wl-tr').forEach((r) => S.els.set(r.dataset.code, r)); return; }
        const grid = div('wl-grid' + (isSec ? ' is-sec' : ''));
        grid.innerHTML = visible.map((it) => (it.kind === 'sector' ? sectorCardHtml(it) : stockCardHtml(S, it))).join('');
        S.el.body.append(grid); grid.querySelectorAll('.wl-wc').forEach((c) => S.els.set(c.dataset.code, c));
      };

      const setHtml = (prop, el, html) => { if (S[prop] !== html) { S[prop] = html; el.innerHTML = html; } };
      const render = (opts) => {
        const d = S.data || {}, st = d.stats || {};
        S.el.meta.textContent = (st.total ?? (d.items || []).length) + ' 只 · 股 ' + (st.stocks ?? 0) + ' / 板 ' + (st.sectors ?? 0) + ' · 行情 ' + relTime(d.quote_asof);
        setHtml('_groupsHtml', S.el.groups, groupBarHtml(S, groupsOf));
        renderMmdd(); emit('panel:watchlist-rendered'); syncToggle(S.el.view, '.wl-view-btn', 'wlView', S.view); renderFontToggle();
        if (!(opts && opts.patchPrices) || S._modePainted !== S.mode) { S._modePainted = S.mode; renderMode(); }
        const sumHtml = summaryBarHtml(S, groupItems(), (findGroup(S.group) || { kind: 'stock' }).kind === 'sector');
        setHtml('_sumHtml', S.el.summary, sumHtml); S.el.summary.hidden = !sumHtml;
        const sig = dataSig(d) + '#' + (MOD.levels.at || 0) + '#' + (MOD.hints.at || 0);
        if (!(opts && opts.patchPrices) && S.mode === 'eod' && sig === lastSig && !eodStale()) return;
        lastSig = sig; renderBody(opts);
        if (S.view === 'card') hydrate();
      };

      const loadHintsForItems = async (items) => {
        const hc = MOD.hints;
        if (!S.alive || hc.disabled) return;
        if (hc.at && (Date.now() - hc.at) >= HINTS_CACHE_MS) hc.fetched.clear();
        const uniq = [...new Set((items || []).filter((it) => it && it.kind === 'stock').map((it) => code6(it.code)).filter((c6) => /^\d{6}$/.test(c6) && !hc.fetched.has(c6)))];
        if (!uniq.length) return;
        const seq = ++S.hintsSeq;
        let changed = false;
        for (let i = 0; i < uniq.length; i += 200) {
          if (!S.alive || seq !== S.hintsSeq || hc.disabled) return;
          const chunk = uniq.slice(i, i + 200);
          let res = null;
          try { res = await api.get('/api/p/score/hints_map?codes=' + encodeURIComponent(chunk.join(','))); }
          catch (e) { if (e && e.status === 404) hc.disabled = true; return; }
          if (!S.alive || seq !== S.hintsSeq || !res || res.ok === false || !res.available || !res.map) return;
          Object.assign(hc.map, res.map);
          if (res.cards && typeof res.cards === 'object') Object.assign(hc.cards, res.cards);
          if (res.clean_caps && typeof res.clean_caps === 'object') Object.assign(hc.cleanCaps, res.clean_caps);
          chunk.forEach((c) => hc.fetched.add(c));
          if (res.asof) hc.asof = res.asof;
          hc.at = Date.now(); changed = true;
        }
        if (S.alive && changed) { lastSig = ''; render(); }
      };

      const applyData = (data, opts) => {
        S.data = data || {};
        const gs = groupsOf();
        if (!gs.some((g) => g.id === S.group)) {
          const fb = String(S.group || '').startsWith('sector') ? 'sector_default' : 'stock_default';
          S.group = gs.some((g) => g.id === fb) ? fb : ((gs[0] && gs[0].id) || 'stock_default'); S.filter = '';
        }
        render(opts);
        if (!(opts && opts.skipHints)) loadHintsForItems(S.data.items);
      };

      const loadAll = async (opts) => {
        if (!S.alive) return;
        const o = opts || {}, lc = MOD.levels;
        const levelsP = (o.skipLevels || (lc.data && (Date.now() - lc.at) < LEVELS_CACHE_MS))
          ? Promise.resolve(lc.data || null)
          : api.get('/levels?effective_only=0').then(buildLevelIndex).catch(() => null).then((v) => {
            if (v) MOD.levels = { at: Date.now(), data: v };
            if (S.alive && v && S.data) { S.levels = v; lastSig = ''; render(); }
            return v;
          });
        let d = null;
        try {
          const [ed, lv] = await Promise.all([api.get('/api/p/watchlist/enriched' + (o.forceLive || S.mode === 'live' ? '?mode=live' : '')), Promise.race([levelsP, new Promise((res) => setTimeout(() => res(null), 180))])]);
          d = ed; if (lv) S.levels = lv;
        } catch (e) { if (!o.silent) { body.textContent = ''; showMsg('加载失败：' + errText(e), true); } return; }
        if (!S.alive) return;
        MOD.payload = { at: Date.now(), data: d || {} };
        applyData(d, o);
        if (!S.el.msg.classList.contains('is-err')) showMsg('', false);
      };
      S.reload = loadAll; S.showMsg = showMsg;
      S.onSimClockChange = async (ev) => {
        if (!S.alive || S.drag || S.editing) return;
        const next = { dateChanged: !!(ev && ev.dateChanged), revealChanged: !!(ev && ev.revealChanged) };
        if (S.simBusy) { S.simPending = { dateChanged: !!(S.simPending && S.simPending.dateChanged) || next.dateChanged, revealChanged: !!(S.simPending && S.simPending.revealChanged) || next.revealChanged }; return; }
        S.simBusy = true;
        try {
          for (let cur = next; cur && S.alive; cur = S.simPending, S.simPending = null) {
            MOD.payload = { at: 0, data: null }; S.live.clear(); S.secLive.clear();
            const dayChange = !!(cur.dateChanged || cur.revealChanged);
            if (dayChange) { S.eod.clear(); S.secEod.clear(); MOD.levels = { at: 0, data: null }; }
            await loadAll({ forceLive: true, patchPrices: true, silent: true, skipLevels: !dayChange, skipHints: !dayChange });
          }
        } finally { S.simBusy = false; }
      };
      const switchMode = (mode) => {
        const next = mode === 'live' ? 'live' : 'eod';
        if (next === S.mode) return;
        S.mode = next; writeMode(next);
        (next === 'live' ? [S.live, S.secLive] : [S.eod, S.secEod]).forEach((m) => m.clear());
        loadAll();
      };

      S.onDispDown = (ev) => { if (!dispPop.hidden && !dispWrap.contains(ev.target)) dispPop.hidden = true; };
      document.addEventListener('mousedown', S.onDispDown, true);
      bindWatchlistActions({ S, api, wrap, input, drop, search, groups, mmdd, summary, body, fontBox, findGroup, itemsForGroup, loadAll, showMsg, render, renderGroupsOnly: () => { S.el.groups.innerHTML = groupBarHtml(S, groupsOf); renderMmdd(); emit('panel:watchlist-rendered'); }, renderFontToggle, emit });
      S.onWlUpdated = () => { if (S.alive) { MOD.payload = { at: 0, data: null }; loadAll(); } };
      document.addEventListener('panel:watchlist-updated', S.onWlUpdated);
      S.extDetachers = [];
      (async () => {
        try {
          const h = await api.get('/api/health');
          if (!S.alive || !h || !Array.isArray(h.plugins)) return;
          if (h.plugins.includes('ths_sync')) {
            const mod = await import('/plugins/ths_sync/frontend.js');
            if (S.alive && mod && typeof mod.attachWatchlist === 'function') {
              const det = mod.attachWatchlist({ api, mountBefore: ledgerBtn, getGroup: () => findGroup(S.group), getGroupBars: () => [S.el.groups, S.el.mmdd], reload: () => { MOD.payload = { at: 0, data: null }; return loadAll(); }, emit });
              if (typeof det === 'function') S.extDetachers.push(det);
            }
          }
        } catch (e) {}
      })();

      const pc = MOD.payload;
      if (pc && pc.data && (Date.now() - pc.at) < PAYLOAD_CACHE_MS) {
        if (MOD.levels.data && (Date.now() - MOD.levels.at) < LEVELS_CACHE_MS) S.levels = MOD.levels.data;
        applyData(pc.data);
      }
      loadAll();
    },
    async unmount() {
      const S = this._wl;
      if (!S) return;
      S.alive = false; clearTimeout(S.searchTimer);
      if (S.onDocDown) document.removeEventListener('mousedown', S.onDocDown, true);
      if (S.onDispDown) document.removeEventListener('mousedown', S.onDispDown, true);
      if (S.onWlUpdated) document.removeEventListener('panel:watchlist-updated', S.onWlUpdated);
      if (S.closeGroupMenu) S.closeGroupMenu();
      (S.extDetachers || []).forEach((fn) => { try { fn(); } catch (e) {} });
      S.els.clear(); this._wl = null;
    },
    async refresh() {
      const S = this._wl, input = S && S.el.input;
      if (S && S.alive && !S.drag && !S.editing && !(input && (document.activeElement === input || String(input.value || '').trim()))) await S.reload();
    },
    async onSimClockChange(ev) { if (this._wl && this._wl.alive && this._wl.onSimClockChange) await this._wl.onSimClockChange(ev); },
  }],
};
