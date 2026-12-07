// ============================================================================
// 自选池卡片 · 前端入口（子模块见 ./frontend/{css,spark,render,actions}.js）
// ============================================================================
import {
  EOD_TTL, MOD, PAYLOAD_CACHE_MS, LEVELS_CACHE_MS, DOT_CLS,
  esc, code6, num, pct, signCls, errText, relTime,
  readMode, writeMode, readView, writeView, ensureStyle,
} from './frontend/css.js';
import { fresh, createSparkHydrator } from './frontend/spark.js';
import {
  buildLevelIndex, levelHtml, listTableHtml, sectorCardHtml,
  isMmddGroup, groupBarHtml,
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
        sort: { key: 'order', dir: 'asc' },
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
        searchTimer: null, searchSeq: 0, liveSeq: 0, eodSeq: 0,
        alive: true, onDocDown: null, el: {},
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
      const modeBox = div('wl-mode');
      head.append(meta, div('wl-gap'), viewBox, modeBox, mmdd);

      const bar = div('wl-bar');
      const groups = div('wl-groups');
      bar.append(groups);
      const msg = div('wl-msg', '');
      const body = div('wl-body');
      const src = div('wl-src', '列表视图点击表头可排序；卡片与列表均支持拖拽改序或拖到分组标签换组；右上 ✕ 移出。'
        + '数据共用 0AMV 工作台（个股多空=AMV 双线四态；板块多空=AMV 双轨；徽标=buy_signal.db）。');
      wrap.append(head, bar, msg, body, src);
      root.append(wrap);

      {
        const ld = div('wl-loading');
        ld.appendChild(div('wl-spin'));
        ld.appendChild(div('wl-loading-txt', '正在加载自选池…'));
        body.appendChild(ld);
      }
      S.el = { wrap, head, title, meta, input, drop, mmdd, view: viewBox, bar, groups, mode: modeBox, msg, body, src };

      const groupsOf = () => (S.data && S.data.groups) || [];
      const groupItems = () => ((S.data && S.data.items) || []).filter((x) => x.group === S.group);
      const findGroup = (gid) => groupsOf().find((g) => g.id === gid) || null;
      const { hydrate } = createSparkHydrator({ S, api, groupItems });

      const stockCardHtml = (it) => {
        const q = it.quote || {};
        const l2 = (it.sector || {}).l2 || {};
        const rg = it.regime || '';
        const rcls = (rg === '多' || rg === '偏多') ? ' is-bull' : ((rg === '空' || rg === '偏空') ? ' is-bear' : '');
        const dot = DOT_CLS[rg] || 'dot-flat';
        const badges = (it.badges || []).slice(0, 2).map((b) => (
          '<span class="wl-bd" title="' + esc((b && b.desc) || '') + '">' + esc(b && b.label) + '</span>'
        )).join('');
        const dv = (it.div == null || !isFinite(Number(it.div))) ? null : Number(it.div);
        const dtag = dv == null ? '' : (
          '<span class="wl-divtag' + (dv > 0 ? '' : ' is-down') + '" title="5日背离：'
          + (dv > 0 ? '资金增配（活跃市值涨 &gt; 价格涨）' : '价格虚涨（价格涨 &gt; 活跃市值涨）')
          + '">' + (dv > 0 ? '+' : '') + dv.toFixed(1) + 'pp</span>'
        );
        const l2rg = l2.regime || '';
        const sdot = DOT_CLS[l2rg] || 'dot-flat';
        const scls = (l2rg === '多' || l2rg === '偏多') ? ' is-bull' : ((l2rg === '空' || l2rg === '偏空') ? ' is-bear' : '');
        const secchip = l2.name ? (
          '<span class="wl-chip is-link' + scls + '" data-role="sector" data-open-amv="' + esc(l2.code)
          + '" data-open-name="' + esc(l2.name) + '" data-code="' + esc(l2.code)
          + '" data-name="' + esc(l2.name) + '" title="点开板块详情：' + esc(l2.name)
          + '（板块多空 ' + esc(l2rg || '—') + '）"><span class="wl-cnm">' + esc(l2.name)
          + '</span><i class="wl-dot ' + sdot + '"></i></span>'
        ) : '';
        const fl = (it.flow == null || !isFinite(Number(it.flow))) ? null : Number(it.flow);
        const ftag = fl == null ? '' : (
          '<span class="wl-flow ' + (signCls(fl) || 'flat') + '" title="主力净流入（东财口径）">'
          + (fl > 0 ? '+' : '') + fl.toFixed(1) + '亿</span>'
        );
        const qsrc = (S.mode === 'live' && it.quote_source === 'live') ? '实时（tick_feed）' : '收盘';
        return '<div class="wl-wc" draggable="true" data-code="' + esc(it.code) + '" data-kind="stock"'
          + ' data-group="' + esc(it.group || '') + '" title="拖拽可改顺序 / 拖到其它同类型分组换组">'
          + '<div class="wl-wc-hd">'
          + '<span class="wl-cd is-link" data-role="kline" data-open-kline="' + esc(it.code)
          + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
          + '" data-name="' + esc(it.name) + '" title="点开 K 线：' + esc(it.code) + '">' + esc(code6(it.code)) + '</span>'
          + '<span class="wl-nm is-link" data-role="kline" data-open-kline="' + esc(it.code)
          + '" data-open-name="' + esc(it.name || '') + '" data-code="' + esc(it.code)
          + '" data-name="' + esc(it.name) + '" title="点名称看 K 线">' + esc(it.name || code6(it.code)) + '</span>'
          + badges
          + '<button type="button" class="wl-x" data-role="remove" data-code="' + esc(it.code) + '" title="移出自选池">✕</button>'
          + '</div>'
          + '<div class="wl-px"><span class="wl-price" title="' + qsrc + '">' + num(q.price, 2) + '</span>'
          + '<span class="wl-chg ' + signCls(q.change_pct) + '">' + pct(q.change_pct) + '</span></div>'
          + '<div class="wl-chart-box">'
          + '<svg class="wl-main" viewBox="0 0 100 52" preserveAspectRatio="none" aria-hidden="true"></svg>'
          + '<svg class="wl-sub" viewBox="0 0 100 20" preserveAspectRatio="none" aria-hidden="true"></svg>'
          + '</div>' + levelHtml(S, it.code)
          + '<div class="wl-chips"><span class="wl-chip' + rcls + '"><i class="wl-dot ' + dot + '"></i>'
          + esc(rg || '—') + '</span>' + secchip + dtag + ftag + '</div></div>';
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
          + (S.sort ? S.sort.key + ':' + S.sort.dir : '') + '#' + S.group + '#' + items.length;
        for (const it of items) {
          const q = it.quote || {};
          s += '|' + it.code + ',' + it.group + ',' + it.order + ',' + q.price + ',' + q.change_pct
            + ',' + it.regime + ',' + it.level + ',' + it.pct + ',' + it.div + ',' + it.flow
            + ',' + ((it.badges || []).map((b) => (b && b.label) || '').join('+'));
        }
        return s;
      };

      const renderBody = () => {
        const items = groupItems();
        const cur = findGroup(S.group) || { kind: 'stock' };
        S.els = new Map();
        S.el.body.textContent = '';
        if (!items.length) {
          const gname = (findGroup(S.group) || {}).name || '该分组';
          S.el.body.append(div('wl-empty-hint', '「' + gname
            + '」暂无条目。用顶部搜索框加入，或把其它分组的条目拖到上方同类型分组标签。'));
          return;
        }
        if (S.view !== 'card') {
          S.el.body.innerHTML = listTableHtml(S, items, cur.kind === 'sector');
          for (const rowEl of S.el.body.querySelectorAll('.wl-tr')) S.els.set(rowEl.dataset.code, rowEl);
          return;
        }
        const grid = document.createElement('div');
        grid.className = 'wl-grid' + (cur.kind === 'sector' ? ' is-sec' : '');
        grid.innerHTML = items.map((it) => (it.kind === 'sector' ? sectorCardHtml(it) : stockCardHtml(it))).join('');
        S.el.body.append(grid);
        for (const cardEl of grid.querySelectorAll('.wl-wc')) S.els.set(cardEl.dataset.code, cardEl);
      };

      const render = () => {
        const d = S.data || {};
        const items = d.items || [];
        const st = d.stats || {};
        const total = st.total == null ? items.length : st.total;
        S.el.meta.textContent = total + ' 只 · 股 ' + (st.stocks == null ? 0 : st.stocks)
          + ' / 板 ' + (st.sectors == null ? 0 : st.sectors) + ' · 行情 ' + relTime(d.quote_asof);
        S.el.groups.innerHTML = groupBarHtml(S, groupsOf);
        renderMmdd();
        renderViewToggle();
        renderMode();
        const sig = dataSig(d) + '#' + (MOD.levels.at || 0);
        if (S.mode === 'eod' && sig === lastSig && !eodStale()) return;
        lastSig = sig;
        renderBody();
        if (S.view === 'card') hydrate();
      };

      const applyData = (data) => {
        S.data = data || {};
        const gs = groupsOf();
        if (!gs.some((g) => g.id === S.group)) {
          const fallback = String(S.group || '').indexOf('sector') === 0 ? 'sector_default' : 'stock_default';
          S.group = gs.some((g) => g.id === fallback) ? fallback : ((gs[0] && gs[0].id) || 'stock_default');
        }
        render();
      };

      const fetchLevels = async () => {
        try { return buildLevelIndex(await api.get('/levels?effective_only=0')); }
        catch (e) { return null; }
      };

      const loadAll = async () => {
        if (!S.alive) return;
        const lc = MOD.levels;
        const levelsP = (lc.data && (Date.now() - lc.at) < LEVELS_CACHE_MS)
          ? Promise.resolve(lc.data)
          : fetchLevels().then((v) => {
            if (v) MOD.levels = { at: Date.now(), data: v };
            if (S.alive && v && S.data) { S.levels = v; lastSig = ''; render(); }
            return v;
          });
        const levelsSoftP = Promise.race([levelsP, new Promise((res) => { setTimeout(() => res(null), 180); })]);
        let d = null;
        try {
          const r = await Promise.all([
            api.get('/api/p/watchlist/enriched' + (S.mode === 'live' ? '?mode=live' : '')),
            levelsSoftP,
          ]);
          d = r[0];
          if (r[1]) S.levels = r[1];
        } catch (e) {
          body.textContent = '';
          showMsg('加载失败：' + errText(e), true);
          return;
        }
        if (!S.alive) return;
        MOD.payload = { at: Date.now(), data: d || {} };
        applyData(d);
        if (!S.el.msg.classList.contains('is-err')) showMsg('', false);
      };
      S.reload = loadAll;
      S.showMsg = showMsg;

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
        S, api, wrap, input, drop, search, groups, body,
        findGroup, loadAll, showMsg, render, renderGroupsOnly, emit,
      });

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
  }],
};
