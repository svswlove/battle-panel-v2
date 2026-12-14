// ============================================================================
// 职责：自选池卡片前端入口（状态管理、v6 体检只读集成、3 层卡片视图与生命周期）
// 设计初心：列表默认 6 列高信号 + 分组体检摘要一键聚焦 + 3 层清透卡片双视图，
//           只读消费 /api/p/score/hints_map（404 静默降级、失败不缓存），
//           严格保留既有跨卡事件、占位属性、MOD 跨 Tab 缓存与 5 秒刷新纪律。
// 数据源与口径：/api/p/watchlist/enriched、/levels?effective_only=0、
//               /api/p/score/hints_map?codes=、/api/p/kline/sparks（spark.js）。
// 上下游调用：由 shell.js 挂载；子模块 ./frontend/{css,spark,render,actions}.js。
// ============================================================================
import {
  EOD_TTL, MOD, PAYLOAD_CACHE_MS, LEVELS_CACHE_MS, HINTS_CACHE_MS,
  esc, code6, num, pct, signCls, errText, relTime,
  readMode, writeMode, readView, writeView, readFont, ensureStyle,
} from './frontend/css.js';
import { fresh, createSparkHydrator } from './frontend/spark.js';
import {
  FILTER_LABELS, hintOf, isCoreHit, isStealthDist, stealthTip, buildHintChips, hintTip,
  filterGroupItems, sortedGroupItems, summaryBarHtml, buildLevelIndex,
  listTableHtml, sectorCardHtml, isMmddGroup, groupBarHtml,
} from './frontend/render.js';
import { bindWatchlistActions } from './frontend/actions.js';

ensureStyle();

export default {
  cards: [{
    id: 'watchlist.main',
    title: '自选池',
    slot: 'main',
    order: 50,
    refreshEvery: 5000,

    async mount(root, ctx) {
      root.textContent = '';

      const S = {
        ctx, root,
        mode: readMode(),
        view: readView(),
        font: readFont(),
        sort: { key: 'order', dir: 'asc' },
        filter: '',
        group: '',
        data: null,
        levels: {},
        eod: MOD.eod,
        live: MOD.live,
        secEod: MOD.secEod,
        secLive: MOD.secLive,
        els: new Map(),
        drag: null,
        editing: false,
        searchTimer: null, searchSeq: 0, liveSeq: 0, eodSeq: 0, hintsSeq: 0,
        simBusy: false, simPending: null, bodyKey: '',
        alive: true, onDocDown: null, onWlUpdated: null, el: {},
      };
      this._wl = S;
      const api = ctx.api;

      const div = (cls, text) => {
        const d = document.createElement('div');
        if (cls) d.className = cls;
        if (text != null) d.textContent = text;
        return d;
      };
      const showMsg = (text, isErr) => {
        if (!S.el.msg) return;
        S.el.msg.textContent = text || '';
        S.el.msg.classList.toggle('is-err', !!isErr);
      };
      const emit = (name, detail) => {
        let handled = false;
        try {
          const ev = new CustomEvent(name, { detail, bubbles: true, cancelable: true });
          document.dispatchEvent(ev);
          handled = ev.defaultPrevented;
        } catch (e) { handled = false; }
        if (!handled) console.debug('[watchlist] 无监听方：', name, detail);
      };

      const wrap = div('wl-root');
      wrap.dataset.wlFont = S.font;
      const head = div('wl-head');
      const title = document.createElement('h2');
      title.className = 'wl-title';
      title.textContent = '自选池';
      const meta = div('wl-meta', '');
      const search = div('wl-search');
      const input = document.createElement('input');
      input.type = 'text'; input.placeholder = '搜股票 / 板块 / 代码…';
      input.autocomplete = 'off'; input.spellcheck = false;
      input.setAttribute('aria-label', '搜索后加入自选池');
      const drop = div('wl-drop'); drop.hidden = true;
      search.append(input, drop);
      const mmdd = div('wl-groups wl-mmdd');
      const viewBox = div('wl-view-seg');
      for (const [k, label] of [['list', '列表'], ['card', '卡片']]) {
        const vb = document.createElement('button');
        vb.type = 'button'; vb.className = 'wl-view-btn'; vb.dataset.wlView = k; vb.textContent = label;
        viewBox.append(vb);
      }
      const fontBox = div('wl-font-seg');
      const fontLbl = document.createElement('span');
      fontLbl.className = 'wl-font-lbl';
      fontLbl.textContent = '字号';
      fontBox.append(fontLbl);
      for (const [k, label] of [['sm', '小'], ['md', '中'], ['lg', '大']]) {
        const fb = document.createElement('button');
        fb.type = 'button'; fb.className = 'wl-font-btn'; fb.dataset.wlFont = k; fb.textContent = label;
        fontBox.append(fb);
      }
      const ledgerBtn = document.createElement('button');
      ledgerBtn.type = 'button';
      ledgerBtn.className = 'wl-view-btn';
      ledgerBtn.textContent = '📥 识股 / 交割单';
      ledgerBtn.title = '文本/截图批量识股入池 · 导入券商交割单与真实持仓（直连 K 线 B/S 点）';
      ledgerBtn.addEventListener('click', () => { emit('panel:open-real-ledger', { group: S.group }); });
      const modeBox = div('wl-mode');
      head.append(meta, div('wl-gap'), ledgerBtn, viewBox, fontBox, modeBox, mmdd);

      const bar = div('wl-bar');
      const groups = div('wl-groups');
      bar.append(groups);
      const summary = div('wl-summary');
      summary.hidden = true;
      const msg = div('wl-msg', '');
      const body = div('wl-body');
      const src = div('wl-src', '列表视图为 6 列高信号排布（点击表头排序，点 # 恢复拖拽序）；点击上方体检摘要胶囊可就地聚焦筛选；'
        + '支持列表/卡片切换、拖拽改序与拖入分组标签换组。v6 打分与体检提示直连 score 插件唯一源（收盘口径），防线取自 focus_levels，买点徽标取自 buy_signal.db。');
      wrap.append(head, bar, summary, msg, body, src);
      root.append(wrap);

      {
        const ld = div('wl-loading');
        ld.appendChild(div('wl-spin'));
        ld.appendChild(div('wl-loading-txt', '正在加载自选池…'));
        body.appendChild(ld);
      }
      S.el = { wrap, head, title, meta, input, drop, mmdd, view: viewBox, font: fontBox, bar, groups, summary, mode: modeBox, msg, body, src };

      const groupsOf = () => (S.data && S.data.groups) || [];
      const itemGroupsOf = (x) => (Array.isArray(x.groups) && x.groups.length ? x.groups : (x.group ? [x.group] : []));
      const groupItems = () => {
        const gs = groupsOf();
        const customIds = new Set(
          gs.filter((g) => g && g.kind === 'stock' && g.id !== 'stock_holdings' && g.id !== 'stock_default' && !isMmddGroup(g))
            .map((g) => g.id)
        );
        return ((S.data && S.data.items) || []).filter((x) => {
          const igs = itemGroupsOf(x);
          if (S.group === 'stock_default') {
            return x.kind === 'stock' && igs.some((gid) => gid === 'stock_default' || customIds.has(gid));
          }
          return igs.includes(S.group);
        });
      };
      const findGroup = (gid) => groupsOf().find((g) => g.id === gid) || null;
      const { hydrate } = createSparkHydrator({ S, api, groupItems });

      // 个股卡片视图（K线+成交量双图，名称/代码与价格/涨幅毛玻璃角标压图，去掉防线行）
      const stockCardHtml = (it) => {
        const q = it.quote || {};
        const l2 = (it.sector || {}).l2 || {};
        const hit = hintOf(it.code);
        const { hasBad, chips } = buildHintChips(hit, 2);
        const stealth = isStealthDist(it);
        const rowHasBad = hasBad || stealth;
        const isCore = !rowHasBad && isCoreHit(hit);
        const cardCls = 'wl-wc' + (rowHasBad ? ' is-risk' : (isCore ? ' is-core' : ''));
        const fullTip = [stealth ? stealthTip(it) : '', hit ? hintTip(hit) : ''].filter(Boolean).join('｜') || '暂无 v6 体检数据';
        const cardChips = stealth ? [{ cls: 'bad', txt: '5m暗中派发' }].concat(chips.slice(0, 1)) : chips;

        const scVal = (hit && hit[5] != null && isFinite(Number(hit[5]))) ? Number(hit[5]).toFixed(1) : '';
        const scGrade = (hit && hit[6]) ? String(hit[6]) : '';
        const scBadge = scVal
          ? '<span class="wl-card-sc" title="v6 通用打分"><b>' + esc(scVal) + '</b>'
            + (scGrade ? '<i class="wl-dsg g-' + esc(scGrade) + '">' + esc(scGrade) + '</i>' : '') + '</span>'
          : '';

        const firstBuy = (it.badges || [])[0];
        const cornerBadge = rowHasBad
          ? '<span class="wl-htag bad" title="' + esc(fullTip) + '">红灯</span>'
          : (firstBuy ? '<span class="wl-bd" title="' + esc(firstBuy.desc || '') + '">' + esc(firstBuy.label) + '</span>' : '');

        const hintPills = cardChips.map((c) => '<span class="wl-htag ' + c.cls + '">' + esc(c.txt) + '</span>').join('');
        const tc = (it.sector || {}).true_cluster || null;
        const tcLink = (tc && tc.name && tc.name !== l2.name) ? (
          ' <span class="wl-sec-link" data-role="sector" data-open-amv="' + esc(tc.code || '')
          + '" data-open-name="' + esc(tc.name) + '" data-code="' + esc(tc.code || '')
          + '" data-name="' + esc(tc.name) + '" title="'
          + esc((tc.is_implicit ? '隐性认领主线' : '市场定价实跟主线') + '：' + tc.name
            + '（20日相关 ' + (tc.ew20 != null ? tc.ew20 : '—') + (tc.driver_name ? ' · 联动 ' + tc.driver_name : '') + '）')
          + '">' + esc((tc.is_implicit ? '隐性·' : '实跟·') + tc.name) + '</span>'
        ) : '';
        const secLink = (l2.name ? (
          '<span class="wl-sec-link" data-role="sector" data-open-amv="' + esc(l2.code)
          + '" data-open-name="' + esc(l2.name) + '" data-code="' + esc(l2.code)
          + '" data-name="' + esc(l2.name) + '" title="点开板块详情：' + esc(l2.name) + '">'
          + esc(l2.name) + '</span>'
        ) : '') + tcLink;

        const c6 = code6(it.code);
        const klineAttrs = 'data-role="kline" data-open-kline="' + esc(it.code)
          + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
          + '" data-name="' + esc(it.name) + '"';
        const qsrc = (S.mode === 'live' && it.quote_source === 'live') ? '实时（tick_feed）' : '收盘';
        return '<div class="' + cardCls + '" draggable="true" data-code="' + esc(it.code) + '" data-kind="stock"'
          + ' data-group="' + esc(it.group || '') + '" title="拖拽可改顺序 / 拖到其它同类型分组换组">'
          + '<div class="wl-chart-box is-stock">'
          + '<div class="wl-ov-tl">'
          + '<span class="wl-nm is-link" ' + klineAttrs + ' title="点名称看 K 线（' + esc(c6) + '）">'
          + esc(it.name || c6) + '</span>'
          + '<span class="wl-cd is-link" ' + klineAttrs + ' title="点代码看 K 线">' + esc(c6) + '</span>'
          + '</div>'
          + '<div class="wl-ov-tr" title="' + qsrc + '">'
          + '<span class="wl-price">' + num(q.price, 2) + '</span>'
          + '<span class="wl-chg ' + signCls(q.change_pct) + '">' + pct(q.change_pct) + '</span>'
          + '</div>'
          + '<div class="wl-ov-act">'
          + '<span class="wl-grip" aria-hidden="true" title="拖拽可改顺序 / 拖到分组换组">⋮⋮</span>'
          + '<button type="button" class="wl-x" data-role="remove" data-code="' + esc(it.code) + '" title="从当前分组移出">✕</button>'
          + '</div>'
          + '<svg class="wl-main" viewBox="0 0 100 64" preserveAspectRatio="none" aria-hidden="true"></svg>'
          + '<svg class="wl-sub" viewBox="0 0 100 22" preserveAspectRatio="none" aria-hidden="true"></svg>'
          + '</div>'
          + '<div class="wl-wc-ft">'
          + '<div class="wl-wc-hints" title="' + esc(fullTip) + '">'
          + scBadge + cornerBadge
          + (hintPills || '<span class="wl-hint-calm">' + (hit ? '平稳观察' : '—') + '</span>')
          + secLink + '</div>'
          + '</div></div>';
      };

      const renderMmdd = () => {
        if (!S.el.mmdd) return;
        const gs = groupsOf().filter(isMmddGroup).sort((a, b) => String(b.name).localeCompare(String(a.name)));
        S.el.mmdd.innerHTML = gs.length
          ? gs.map((g) => '<span class="wl-group' + (g.id === S.group ? ' is-on' : '')
              + '" data-gid="' + esc(g.id) + '" data-gkind="stock" data-gname="' + esc(g.name) + '"'
              + ' title="' + esc(String(g.name) + ' 当日选股 · ' + (Number(g.count) || 0) + ' 只') + '">'
              + esc(g.name) + '<span class="wl-gn">' + (Number(g.count) || 0) + '</span></span>').join('')
          : '<span class="wl-mmdd-empty">还没有日期分组</span>';
      };
      mmdd.addEventListener('click', (ev) => {
        const pill = ev.target && ev.target.closest ? ev.target.closest('.wl-group') : null;
        if (!pill || !pill.dataset.gid || pill.dataset.gid === S.group) return;
        S.group = pill.dataset.gid;
        S.filter = '';
        render();
      });

      const renderViewToggle = () => {
        const box = S.el.view;
        if (!box) return;
        for (const btn of box.querySelectorAll('.wl-view-btn')) {
          const on = btn.dataset.wlView === S.view;
          btn.classList.toggle('is-on', on);
          btn.setAttribute('aria-pressed', String(on));
        }
      };
      const renderFontToggle = () => {
        if (S.el.wrap) S.el.wrap.dataset.wlFont = S.font;
        const box = S.el.font;
        if (!box) return;
        for (const btn of box.querySelectorAll('.wl-font-btn')) {
          const on = btn.dataset.wlFont === S.font;
          btn.classList.toggle('is-on', on);
          btn.setAttribute('aria-pressed', String(on));
        }
      };
      viewBox.addEventListener('click', (ev) => {
        const btn = ev.target && ev.target.closest ? ev.target.closest('[data-wl-view]') : null;
        if (!btn) return;
        const k = btn.dataset.wlView;
        if (!k || S.view === k) return;
        S.view = k; writeView(k); lastSig = ''; render();
      });

      const renderMode = () => {
        const box = S.el.mode;
        box.textContent = '';
        const left = document.createElement('span');
        left.className = 'wl-mode-t' + (S.mode === 'eod' ? ' is-on' : '');
        left.textContent = '盘后';
        const sw = document.createElement('button');
        sw.type = 'button';
        sw.className = 'wl-sw' + (S.mode === 'live' ? ' is-live' : '');
        sw.title = '盘后=收盘数据 · 实时=当日分时';
        sw.setAttribute('aria-label', '盘后/实时切换');
        sw.setAttribute('aria-pressed', String(S.mode === 'live'));
        sw.append(document.createElement('i'));
        sw.addEventListener('click', () => { switchMode(S.mode === 'live' ? 'eod' : 'live'); });
        const right = document.createElement('span');
        right.className = 'wl-mode-t' + (S.mode === 'live' ? ' is-on' : '');
        right.textContent = '实时';
        box.append(left, sw, right);
      };

      let lastSig = '';
      const eodStale = () => {
        if (S.view !== 'card') return false;
        for (const it of groupItems()) {
          if (it.kind === 'stock' && !fresh(S.eod.get(it.code), EOD_TTL)) return true;
        }
        return false;
      };
      const dataSig = (d) => {
        const items = (d && d.items) || [];
        let s = String((d && d.quote_asof) || '') + '#' + S.mode + '#' + S.view + '#'
          + (S.sort ? S.sort.key + ':' + S.sort.dir : '') + '#' + S.group + '#'
          + (S.filter || '') + '#' + items.length;
        for (const it of items) {
          const q = it.quote || {};
          s += '|' + it.code + ',' + itemGroupsOf(it).join('+') + ',' + it.order + ',' + q.price + ',' + q.change_pct
            + ',' + it.regime + ',' + it.level + ',' + it.pct
            + ',' + ((it.badges || []).map((b) => (b && b.label) || '').join('+'))
            + ',' + (isStealthDist(it) ? '1' : '0');
        }
        return s;
      };

      const tryPatchPriceCells = (visible, isSec, nextBodyKey, effectiveLive) => {
        if (!S.el.body || S.bodyKey !== nextBodyKey) return false;
        const isList = S.view !== 'card';
        const list = isList ? sortedGroupItems(S, visible, isSec) : visible;
        const nodes = S.el.body.querySelectorAll(isList ? 'tbody tr.wl-tr' : '.wl-grid > .wl-wc');
        if (!nodes.length || nodes.length !== list.length) return false;
        for (let i = 0; i < list.length; i++) {
          if (nodes[i].dataset.code !== list[i].code || (nodes[i].dataset.kind === 'sector') !== isSec) return false;
        }
        for (let i = 0; i < list.length; i++) {
          const el = nodes[i], it = list[i], q = it.quote || {};
          if (isSec) {
            const cEl = isList ? (el.children[4] && el.children[4].querySelector('span')) : el.querySelector('[data-kv="0"] b');
            if (cEl) { cEl.className = signCls(it.pct); cEl.textContent = pct(it.pct); }
            const dEl = isList && el.children[5] && el.children[5].querySelector('.wl-list-lv');
            if (dEl) dEl.textContent = it.quote_date || '—';
          } else {
            const pEl = el.querySelector(isList ? '.wl-px-main' : '.wl-price');
            const cEl = el.querySelector(isList ? '.wl-px-chg' : '.wl-chg');
            if (pEl) pEl.textContent = num(q.price, 2);
            if (cEl) { cEl.className = (isList ? 'wl-px-chg ' : 'wl-chg ') + signCls(q.change_pct); cEl.textContent = pct(q.change_pct); }
            const box = isList && el.querySelector('.wl-px-cell');
            if (box) box.title = (effectiveLive && it.quote_source === 'live') ? '实时（tick_feed）' : '收盘';
          }
        }
        return true;
      };

      const renderBody = (opts) => {
        const items = groupItems(), cur = findGroup(S.group) || { kind: 'stock' }, isSec = cur.kind === 'sector';
        const effectiveLive = (opts && opts.forceLive) || S.mode === 'live';
        if (!items.length) {
          S.bodyKey = ''; S.els = new Map(); S.el.body.textContent = '';
          const gname = (findGroup(S.group) || {}).name || '该分组';
          S.el.body.append(div('wl-empty-hint', '「' + gname + '」暂无条目。用顶部搜索框加入，或把其它分组的条目拖到上方同类型分组标签。'));
          return;
        }
        const visible = filterGroupItems(S, items, isSec);
        if (!visible.length) {
          S.bodyKey = ''; S.els = new Map(); S.el.body.textContent = '';
          const flabel = FILTER_LABELS[S.filter] || S.filter;
          S.el.body.innerHTML = '<div class="wl-filter-empty"><span>当前筛选「' + esc(flabel)
            + '」下暂无标的</span><button type="button" class="wl-reset-btn" data-act="reset-filter">查看全组</button></div>';
          return;
        }
        const nextBodyKey = [S.group, S.view, isSec ? '1' : '0', S.filter || '',
          S.sort ? (S.sort.key + ':' + S.sort.dir) : '', MOD.levels.at || 0, MOD.hints.at || 0].join('#');
        if (opts && opts.patchPrices && tryPatchPriceCells(visible, isSec, nextBodyKey, effectiveLive)) return;
        S.bodyKey = nextBodyKey; S.els = new Map(); S.el.body.textContent = '';
        if (S.view !== 'card') {
          S.el.body.innerHTML = listTableHtml(S, visible, isSec);
          for (const rowEl of S.el.body.querySelectorAll('.wl-tr')) S.els.set(rowEl.dataset.code, rowEl);
          return;
        }
        const grid = document.createElement('div');
        grid.className = 'wl-grid' + (isSec ? ' is-sec' : '');
        grid.innerHTML = visible.map((it) => (it.kind === 'sector' ? sectorCardHtml(it) : stockCardHtml(it))).join('');
        S.el.body.append(grid);
        for (const cardEl of grid.querySelectorAll('.wl-wc')) S.els.set(cardEl.dataset.code, cardEl);
      };

      const render = (opts) => {
        const d = S.data || {};
        const items = d.items || [];
        const st = d.stats || {};
        const total = st.total == null ? items.length : st.total;
        S.el.meta.textContent = total + ' 只 · 股 ' + (st.stocks == null ? 0 : st.stocks)
          + ' / 板 ' + (st.sectors == null ? 0 : st.sectors) + ' · 行情 ' + relTime(d.quote_asof);
        const gHtml = groupBarHtml(S, groupsOf);
        if (S._groupsHtml !== gHtml) { S._groupsHtml = gHtml; S.el.groups.innerHTML = gHtml; }
        renderMmdd();
        renderViewToggle();
        renderFontToggle();
        if (!(opts && opts.patchPrices) || S._modePainted !== S.mode) {
          S._modePainted = S.mode;
          renderMode();
        }
        const cur = findGroup(S.group) || { kind: 'stock' };
        const sumHtml = summaryBarHtml(S, groupItems(), cur.kind === 'sector');
        if (S._sumHtml !== sumHtml) { S._sumHtml = sumHtml; S.el.summary.innerHTML = sumHtml; }
        S.el.summary.hidden = !sumHtml;
        const sig = dataSig(d) + '#' + (MOD.levels.at || 0) + '#' + (MOD.hints.at || 0);
        if (!(opts && opts.patchPrices) && S.mode === 'eod' && sig === lastSig && !eodStale()) return;
        lastSig = sig;
        renderBody(opts);
        if (S.view === 'card') hydrate();
      };

      // 只读消费 score 插件 /api/p/score/hints_map（5 分钟 TTL，404 静默禁用，失败绝不入缓存）
      const loadHintsForItems = async (items) => {
        if (!S.alive || MOD.hints.disabled) return;
        const hc = MOD.hints;
        if (hc.at && (Date.now() - hc.at) >= HINTS_CACHE_MS) {
          hc.fetched.clear();
        }
        const uniq = [];
        const seen = new Set();
        for (const it of (items || [])) {
          if (!it || it.kind !== 'stock') continue;
          const c6 = code6(it.code);
          if (!/^\d{6}$/.test(c6) || seen.has(c6) || hc.fetched.has(c6)) continue;
          seen.add(c6);
          uniq.push(c6);
        }
        if (!uniq.length) return;
        const seq = ++S.hintsSeq;
        let changed = false;
        for (let i = 0; i < uniq.length; i += 200) {
          if (!S.alive || seq !== S.hintsSeq || hc.disabled) return;
          const chunk = uniq.slice(i, i + 200);
          let res = null;
          try {
            res = await api.get('/api/p/score/hints_map?codes=' + encodeURIComponent(chunk.join(',')));
          } catch (e) {
            if (e && e.status === 404) hc.disabled = true;
            return;
          }
          if (!S.alive || seq !== S.hintsSeq) return;
          if (!res || res.ok === false || !res.available || !res.map) return;
          Object.assign(hc.map, res.map);
          if (res.cards && typeof res.cards === 'object') Object.assign(hc.cards, res.cards);
          if (res.clean_caps && typeof res.clean_caps === 'object') Object.assign(hc.cleanCaps, res.clean_caps);
          for (const c of chunk) hc.fetched.add(c);
          if (res.asof) hc.asof = res.asof;
          hc.at = Date.now();
          changed = true;
        }
        if (S.alive && changed) {
          lastSig = '';
          render();
        }
      };

      const applyData = (data, opts) => {
        S.data = data || {};
        const gs = groupsOf();
        if (!gs.some((g) => g.id === S.group)) {
          const fallback = String(S.group || '').indexOf('sector') === 0 ? 'sector_default' : 'stock_default';
          S.group = gs.some((g) => g.id === fallback) ? fallback : ((gs[0] && gs[0].id) || 'stock_default');
          S.filter = '';
        }
        render(opts);
        if (!(opts && opts.skipHints)) loadHintsForItems(S.data.items);
      };

      const fetchLevels = async () => {
        try { return buildLevelIndex(await api.get('/levels?effective_only=0')); }
        catch (e) { return null; }
      };

      const loadAll = async (opts) => {
        if (!S.alive) return;
        const o = opts || {};
        const lc = MOD.levels;
        const levelsP = (o.skipLevels || (lc.data && (Date.now() - lc.at) < LEVELS_CACHE_MS))
          ? Promise.resolve(lc.data || null)
          : fetchLevels().then((v) => {
            if (v) MOD.levels = { at: Date.now(), data: v };
            if (S.alive && v && S.data) { S.levels = v; lastSig = ''; render(); }
            return v;
          });
        const levelsSoftP = Promise.race([levelsP, new Promise((res) => { setTimeout(() => res(null), 180); })]);
        const useLiveMode = o.forceLive || S.mode === 'live';
        let d = null;
        try {
          const r = await Promise.all([
            api.get('/api/p/watchlist/enriched' + (useLiveMode ? '?mode=live' : '')),
            levelsSoftP,
          ]);
          d = r[0];
          if (r[1]) S.levels = r[1];
        } catch (e) {
          if (!o.silent) {
            body.textContent = '';
            showMsg('加载失败：' + errText(e), true);
          }
          return;
        }
        if (!S.alive) return;
        MOD.payload = { at: Date.now(), data: d || {} };
        applyData(d, o);
        if (!S.el.msg.classList.contains('is-err')) showMsg('', false);
      };
      S.reload = loadAll;
      S.showMsg = showMsg;
      S.onSimClockChange = async (ev) => {
        if (!S.alive || S.drag || S.editing) return;
        const next = { dateChanged: !!(ev && ev.dateChanged), revealChanged: !!(ev && ev.revealChanged) };
        if (S.simBusy) {
          S.simPending = {
            dateChanged: !!(S.simPending && S.simPending.dateChanged) || next.dateChanged,
            revealChanged: !!(S.simPending && S.simPending.revealChanged) || next.revealChanged,
          };
          return;
        }
        S.simBusy = true;
        let cur = next;
        try {
          while (cur && S.alive) {
            MOD.payload = { at: 0, data: null }; S.live.clear(); S.secLive.clear();
            const dayChange = !!(cur.dateChanged || cur.revealChanged);
            if (dayChange) { S.eod.clear(); S.secEod.clear(); MOD.levels = { at: 0, data: null }; }
            await loadAll({ forceLive: true, patchPrices: true, silent: true, skipLevels: !dayChange, skipHints: !dayChange });
            cur = S.simPending; S.simPending = null;
          }
        } finally { S.simBusy = false; }
      };

      const switchMode = (mode) => {
        const next = mode === 'live' ? 'live' : 'eod';
        if (next === S.mode) return;
        S.mode = next;
        writeMode(next);
        if (next === 'live') { S.live.clear(); S.secLive.clear(); }
        else { S.eod.clear(); S.secEod.clear(); }
        loadAll();
      };

      const renderGroupsOnly = () => { S.el.groups.innerHTML = groupBarHtml(S, groupsOf); renderMmdd(); };
      bindWatchlistActions({
        S, api, wrap, input, drop, search, groups, summary, body, fontBox,
        findGroup, loadAll, showMsg, render, renderGroupsOnly, renderFontToggle, emit,
      });
      const onWlUpdated = () => {
        if (!S.alive) return;
        MOD.payload = { at: 0, data: null };
        loadAll();
      };
      S.onWlUpdated = onWlUpdated;
      document.addEventListener('panel:watchlist-updated', onWlUpdated);

      const pc = MOD.payload;
      if (pc.data && (Date.now() - pc.at) < PAYLOAD_CACHE_MS) {
        const lc = MOD.levels;
        if (lc.data && (Date.now() - lc.at) < LEVELS_CACHE_MS) S.levels = lc.data;
        applyData(pc.data);
      }
      loadAll();
    },

    async unmount() {
      const S = this._wl;
      if (!S) return;
      S.alive = false;
      clearTimeout(S.searchTimer);
      if (S.onDocDown) document.removeEventListener('mousedown', S.onDocDown, true);
      if (S.onWlUpdated) document.removeEventListener('panel:watchlist-updated', S.onWlUpdated);
      S.els.clear();
      this._wl = null;
    },

    async refresh() {
      const S = this._wl;
      if (!S || !S.alive) return;
      if (S.drag) return;
      if (S.editing) return;
      const input = S.el.input;
      if (input && (document.activeElement === input || String(input.value || '').trim())) return;
      await S.reload();
    },

    async onSimClockChange(ev) {
      const S = this._wl;
      if (!S || !S.alive || !S.onSimClockChange) return;
      await S.onSimClockChange(ev);
    },
  }],
};
