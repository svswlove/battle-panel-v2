// ============================================================================
// 选股卡 · 前端入口（子模块见 ./frontend/{css,cells,prefs,panels,etf,live}.js）
// ============================================================================
import {
  ROW_H, BUFFER, TOAST_MS, ARM_MS, SAVE_DEBOUNCE_MS, LS_MCAP,
  COLS, COLS_ETF, ensureStyle,
} from './frontend/css.js';
import {
  esc, isNum, pct, errText, now, hhmmss,
  readLiveScope, readMode, dsTip, dsCell, readScore, attachScoreRows,
  hitBadges, sectorCell, defenseCell, numCell, sparkSvg,
} from './frontend/cells.js';
import { createPrefsAndFilter } from './frontend/prefs.js';
import { createPanelRenderer } from './frontend/panels.js';
import { createEtfController } from './frontend/etf.js';
import { LIVE_QUOTE_MS, isTradingNow, createLiveController } from './frontend/live.js';

ensureStyle();

export default {
  cards: [{
    id: 'selection.main',
    title: '选股',
    slot: 'main',
    order: 55,

    async mount(root, ctx) {
      root.textContent = '';
      const t0 = now();
      const api = ctx.api;
      const S = {
        ctx, root, api,
        alive: true, loading: false, mode: readMode(),
        liveScope: readLiveScope(), liveMenu: null, liveOutside: null,
        etf: null, etfLoading: false, etfCat: '全部', etfMin: 0.5, etfSigOnly: '',
        saving: false, submitting: false,
        data: null, prefs: null, pool: null, opts: null, group: null,
        view: [], livePct: Object.create(null), liveAt: '',
        poolSet: new Set(), hotSet: null, sort: { key: null, dir: 1 },
        score: { state: 'idle', map: {}, asof: null, stale: false, reason: '' },
        mcap: { min: '', max: '' }, panel: '', scrollTop: 0,
        html: Object.create(null), toastTimer: null, armTimer: null, saveTimer: null, raf: 0, el: {},
      };
      this._sel = S;

      const div = (cls, text) => {
        const d = document.createElement('div');
        if (cls) d.className = cls;
        if (text != null) d.textContent = text;
        return d;
      };
      const btn = (cls, text, attrs) => {
        const b = document.createElement('button');
        b.type = 'button';
        if (cls) b.className = cls;
        b.textContent = text;
        if (attrs) Object.keys(attrs).forEach((k) => b.setAttribute(k, attrs[k]));
        return b;
      };

      const wrap = div('sel-card');
      const top = div('sel-top');
      const title = div('sel-title', '选股');
      const modeWrap = div('sel-modewrap');
      const btnModeStock = btn('sel-modebtn', '个股', { 'data-mode': 'stock' });
      const btnModeEtf = btn('sel-modebtn', 'ETF', { 'data-mode': 'etf' });
      modeWrap.append(btnModeStock, btnModeEtf);
      const badgeDate = div('sel-badge', '—');
      const badgeFresh = div('sel-badge', '快照 —');
      const badgeSrc = div('sel-badge', '—');
      const sub = div('sel-sub', '');
      const grow = div('sel-grow');
      const btnRefresh = btn('sel-btn', '刷新', { 'data-act': 'refresh' });
      const btnLive = btn('sel-btn', '盘中现算', { 'data-act': 'live' });
      btnLive.title = '按当前行情重算全市场选股（含今日实时 bar），约 2~3 分钟；产物不覆盖盘后快照，收盘后页面自动切回盘后定稿';
      const btnPool = btn('sel-chip', '★ 选股池', { 'data-chip': 'poolview' });
      const poolCount = document.createElement('b');
      poolCount.textContent = '0';
      btnPool.append(poolCount);
      top.append(title, modeWrap, badgeDate, badgeFresh, badgeSrc, grow, sub, btnPool, btnLive, btnRefresh);

      const status = div('sel-err'); status.hidden = true;
      const note = div('sel-warn'); note.hidden = true;
      const toast = div('sel-toast', ''); toast.hidden = true;
      const tabs = div('sel-tabs');
      const fbar = div('sel-fbar');
      const panels = div('sel-panels');
      const stat = div('sel-stat', '');
      const head = div('sel-grid sel-head');
      const rows = div('sel-rows');
      const vp = div('sel-vp'); vp.append(rows);
      const tableWrap = div('sel-tablewrap'); tableWrap.append(head, vp);
      const legend = div('sel-lg');
      legend.innerHTML = '<span><i class="l1"></i>收盘</span><span><i class="l2"></i>黄线</span>'
        + '<span><i class="l3"></i>白线</span>'
        + '<span style="margin-left:auto">近 30 交易日 · 三条线共用同一量纲 · 缺值留空不插值</span>';
      const src = div('sel-src',
        '数据源：GET /api/selection（8.2MB 盘后快照，只读透传；固定行高 32px 窗口化渲染）'
        + ' · GET|POST /api/selection_prefs（筛选偏好）· GET /api/selection_pool（选股池）'
        + ' · POST /api/p/watchlist/add|remove · GET /api/selection_board_options。'
        + '口径：信号=selectionsnap · 价=EOD 收盘 · 距防线=价下方最近未破线 · 多空与净额=amv_board.db · 归属=ths_board.db。');

      wrap.append(top, status, note, tabs, fbar, panels, stat, tableWrap, legend, toast, src);
      root.append(wrap);
      S.el = {
        top, title, modeWrap, btnModeStock, btnModeEtf, badgeDate, badgeFresh, badgeSrc,
        sub, btnPool, poolCount, btnLive, status, note, toast, tabs, fbar, panels, stat,
        head, rows, vp, tableWrap, legend, src,
      };
      const SRC_STOCK_TEXT = src.textContent;
      const SRC_ETF_TEXT = '数据源：GET /api/selection_etf（etf_snapshot_latest.json）· 只做筛选排序，不重算指标'
        + ' · 分类=engine/tools/etf_taxonomy.py · 量比=成交额/20日均额。';
      const setSrc = (mode) => { src.textContent = (mode === 'etf') ? SRC_ETF_TEXT : SRC_STOCK_TEXT; };

      const showToast = (text) => {
        const el = S.el.toast;
        if (!el) return;
        el.textContent = text;
        el.hidden = false;
        if (S.toastTimer) clearTimeout(S.toastTimer);
        S.toastTimer = setTimeout(() => { if (S.el.toast) S.el.toast.hidden = true; }, TOAST_MS);
      };
      const setStatus = (text, kind) => {
        const el = S.el.status;
        if (!el) return;
        if (!text) { el.hidden = true; el.textContent = ''; return; }
        el.hidden = false;
        el.className = kind === 'err' ? 'sel-err' : 'sel-okbar';
        el.textContent = text;
      };

      const { P, maOf, applyPrefs, pickPrefs, groupOf, computeView } = createPrefsAndFilter(S);
      const prefsPayload = () => ({
        pools: P.pools, ma: P.ma, pin: P.pin, boards: P.boards, boardOn: !!P.boardOn,
        sigs: P.sigs || {}, inds: P.inds, cons: P.cons, hot: P.hot,
        maBy: P.maBy || {}, ntype: P.ntype || { on: false },
        mcap: P.mcap || null,
        liveGroups: (S.liveScope || []).slice(),
      });

      let etfCtl = null;
      const isEtf = () => S.mode === 'etf';
      const pr = createPanelRenderer({ S, P, maOf, groupOf, setStatus, setSrc, isEtf, isTradingNow });

      const rowHtmlStock = (r, top) => {
        const inPool = S.poolSet.has(r.code);
        const lq = S.livePct[r.code];
        const vetoList = ((r.score || {}).veto_reason || []).filter((x) => /^(V1|V2)/.test(String(x)));
        const vetoed = vetoList.length > 0;
        const vetoTip = vetoed ? ('一票否决：' + vetoList.join('；')) : '';
        return '<div style="top:' + top + 'px" class="sel-grid sel-r' + (vetoed ? ' veto' : '')
          + '" data-code="' + esc(r.code) + '"' + (vetoTip ? ' title="' + esc(vetoTip) + '"' : '') + '>'
          + '<div class="c c-nm" title="' + esc([r.code, vetoTip].filter(Boolean).join(' · ')) + '"><span class="sel-nm is-link" data-open-kline="'
          + esc(r.code) + '" data-open-name="' + esc(r.name || r.code) + '">' + esc(r.name || r.code)
          + '</span>' + hitBadges(r) + '</div>'
          + '<div class="c c-sec">' + sectorCell(r.sector) + '</div>'
          + '<div class="c num" data-k="pct"'
          + (lq ? ' title="' + (isTradingNow() ? '实时 ' : '收盘 ') + esc(Number(lq.last).toFixed(2) + '（昨收 '
            + Number(lq.pre).toFixed(2) + '）· ' + (lq.asof || '')) + '"' : '')
          + '>' + numCell(lq ? lq.pct : r.pct, 2, true) + '</div>'
          + '<div class="c num" data-k="vr"'
          + (lq && lq.vr != null ? ' title="' + (isTradingNow() ? '盘中实时量比' : '全日量比') + '（累计 '
            + esc(Number(lq.vol || 0).toFixed(0)) + ' 手 / 前20日均量）· ' + esc(lq.asof || '') + '"' : '')
          + '>' + numCell(lq && lq.vr != null ? lq.vr : r.vol_ratio, 2, false) + '</div>'
          + '<div class="c num">' + numCell(r.mav_pct, 2, true) + '</div>'
          + '<div class="c num">' + numCell(r.j, 1, false) + '</div>'
          + '<div class="c num c-ds" title="' + esc(dsTip(S, r.code6 || String(r.code || '').split('.')[0]))
          + '">' + dsCell(r) + '</div>'
          + '<div class="c num" title="' + (r.mcap_src === 'snapshot' ? '快照口径（非 PIT）' : '')
          + '">' + numCell(r.mcap_yi, 1, false) + '</div>'
          + '<div class="c num">' + numCell(r.flow_yi, 2, true) + '</div>'
          + '<div class="c c-sp">' + sparkSvg(r) + '</div>'
          + '<div class="c c-df">' + defenseCell(r) + '</div>'
          + '<div class="c star"><button type="button" class="sel-star' + (inPool ? ' on' : '')
          + '" data-pool="' + esc(r.code) + '" title="' + (inPool ? '移出选股池' : '加入选股池')
          + '">' + (inPool ? '★' : '☆') + '</button></div></div>';
      };

      const rowHtml = (r, top) => {
        if (S.mode === 'etf') return etfCtl.rowHtmlEtf(r, top);
        return rowHtmlStock(r, top);
      };

      const paintRows = () => {
        const vpEl = S.el.vp;
        if (!vpEl) return;
        const total = S.view.length;
        const totalH = (total * ROW_H) + 'px';
        if (S.html.rowsH !== totalH) {
          S.html.rowsH = totalH;
          S.el.rows.style.height = totalH;
        }
        if (!total) { S.el.rows.innerHTML = ''; S.html.range = ''; return; }
        const viewH = vpEl.clientHeight || 320;
        const first = Math.max(0, Math.floor(vpEl.scrollTop / ROW_H) - BUFFER);
        const last = Math.min(total, Math.ceil((vpEl.scrollTop + viewH) / ROW_H) + BUFFER);
        const range = first + ':' + last + ':' + total;
        if (S.html.range === range) return;
        S.html.range = range;
        const parts = [];
        for (let i = first; i < last; i++) {
          parts.push(rowHtml(S.view[i], i * ROW_H));
        }
        S.el.rows.innerHTML = parts.join('');
      };

      const renderAll = () => {
        if (isEtf()) { etfCtl.renderAllEtf(); return; }
        pr.paintTop();
        pr.paintTabs();
        pr.paintFilterBar();
        pr.paintPanels();
        pr.paintSnapshot();
        pr.paintHead();
        computeView();
        pr.paintStat();
        paintRows();
        if (!S.view.length) {
          const html = pr.emptyHtml();
          if (S.html.empty !== html) { S.html.empty = html; S.el.rows.innerHTML = html; }
          S.html.rowsH = 'auto';
          S.el.rows.style.height = 'auto';
        }
        if (S.kickLive) S.kickLive();
      };

      const repaint = () => {
        pr.paintFilterBar();
        pr.paintTabs();
        computeView();
        pr.paintStat();
        S.html.range = null;
        paintRows();
        if (S.kickLive) S.kickLive();
        if (!S.view.length) {
          const html = pr.emptyHtml();
          if (S.html.empty !== html) { S.html.empty = html; S.el.rows.innerHTML = html; }
          S.html.rowsH = 'auto';
          S.el.rows.style.height = 'auto';
        }
      };

      const loadPool = async () => {
        const p = await api.get('/api/selection_pool').catch((e) => ({ __error: errText(e) }));
        if (p && !p.__error) {
          S.pool = p;
          S.poolSet = new Set(((p.items || []).map((x) => x.code)));
        }
        return p;
      };

      const load = async () => {
        if (!S.alive || S.loading) return;
        S.loading = true;
        try {
          const [sel, prefs, pool, opts, sc] = await Promise.all([
            api.get('/api/selection').catch((e) => ({ __error: errText(e) })),
            api.get('/api/selection_prefs').catch((e) => ({ __error: errText(e) })),
            api.get('/api/selection_pool').catch((e) => ({ __error: errText(e) })),
            api.get('/api/selection_board_options').catch((e) => ({ __error: errText(e) })),
            api.get('/api/p/score/map').catch((e) => ({ __error: errText(e), __status: e && e.status })),
          ]);
          if (!S.alive) return;
          S.score = readScore(sc);
          S.data = sel && !sel.__error ? sel : { __error: (sel || {}).__error || '空响应', groups: [] };
          attachScoreRows(S.data, S.score);
          S.prefs = prefs && !prefs.__error ? prefs : null;
          applyPrefs(S.prefs);
          S.pool = pool && !pool.__error ? pool : { items: [], count: 0 };
          S.poolSet = new Set(((S.pool.items || []).map((x) => x.code)));
          S.opts = opts && !opts.__error ? opts : { favorites: [], catalog: [] };
          S.hotSet = null;
          S.html = Object.create(null);
          const gs = (S.data.groups || []);
          if (!gs.some((g) => g.key === S.group)) S.group = (gs[0] || {}).key || 'B1';
          const f = (S.data || {}).filters || {};
          S.mcap = {
            min: f.mcap_min == null ? '' : f.mcap_min,
            max: f.mcap_max == null ? '' : f.mcap_max,
          };
          if (P.mcap && (isNum(P.mcap.min) || isNum(P.mcap.max))) {
            S.mcap = { min: isNum(P.mcap.min) ? Number(P.mcap.min) : '', max: isNum(P.mcap.max) ? Number(P.mcap.max) : '' };
          } else {
            try {
              const saved = JSON.parse(localStorage.getItem(LS_MCAP) || 'null');
              if (saved && isNum(saved.min) && isNum(saved.max)) S.mcap = { min: Number(saved.min), max: Number(saved.max) };
            } catch (e) { /* 忽略 */ }
          }
          S.el.vp.scrollTop = 0;
          if (isEtf() && !S.etf) etfCtl.loadEtf();
          renderAll();
          const dt = Math.round(now() - t0);
          S.el.sub.title = '首屏渲染 ' + dt + ' ms · 原始行 ' + ((S.data.stats || {}).hits || 0)
            + ' · 分组 ' + ((S.data.stats || {}).groups || 0);
          root.setAttribute('data-paint-ms', String(dt));
          root.setAttribute('data-rows', String((S.view || []).length));
        } finally {
          S.loading = false;
        }
      };
      S.load = load;

      etfCtl = createEtfController({
        S, api, setStatus, paintTop: pr.paintTop, paintHead: pr.paintHead,
        paintRows, isTradingNow, renderAll, load,
      });
      const liveCtl = createLiveController({
        S, api, div, showToast, setStatus, prefsPayload, load, paintStat: pr.paintStat,
      });
      S.openLiveMenu = liveCtl.openLiveMenu;
      S.liveRefresh = liveCtl.liveRefresh;
      S.liveQuotes = liveCtl.liveQuotes;
      S.kickLive = liveCtl.kickLive;

      const onScroll = () => {
        if (S.alive && S.kickLive) S.kickLive();
        if (S.raf) return;
        const raf = (typeof requestAnimationFrame === 'function')
          ? requestAnimationFrame : ((fn) => setTimeout(fn, 16));
        S.raf = raf(() => { S.raf = 0; paintRows(); });
      };
      vp.addEventListener('scroll', onScroll, { passive: true });
      if (S.el.btnLive) {
        S.el.btnLive.addEventListener('contextmenu', (ev) => {
          ev.preventDefault();
          if (!S.liveBusy) liveCtl.openLiveMenu(ev.clientX, ev.clientY);
        });
      }

      const savePrefs = () => {
        if (S.saveTimer) clearTimeout(S.saveTimer);
        S.saveTimer = setTimeout(async () => {
          if (!S.alive) return;
          const sent = prefsPayload();
          S.saving = true;
          try {
            await api.post('/api/selection_prefs', sent);
            const back = await api.get('/api/selection_prefs');
            const a = JSON.stringify(pickPrefs(sent));
            const b = JSON.stringify(pickPrefs(back));
            if (a === b) setStatus('筛选偏好已保存并回读一致（' + hhmmss() + '）', 'ok');
            else setStatus('筛选偏好已保存，但回读与提交不一致 —— 服务端：' + b, 'err');
            showToast('筛选偏好已保存');
          } catch (e) {
            setStatus('保存筛选偏好失败：' + errText(e), 'err');
            showToast('保存筛选偏好失败');
          } finally {
            S.saving = false;
          }
        }, SAVE_DEBOUNCE_MS);
      };

      const armAction = (btnEl, idle, armText, idleCls, run) => {
        if (btnEl.getAttribute('data-arm') === '1') {
          btnEl.setAttribute('data-arm', '0');
          btnEl.className = idleCls;
          btnEl.textContent = idle;
          run();
          return;
        }
        btnEl.setAttribute('data-arm', '1');
        btnEl.className = 'sel-star armed';
        btnEl.textContent = armText;
        if (S.armTimer) clearTimeout(S.armTimer);
        S.armTimer = setTimeout(() => {
          if (!btnEl.isConnected) return;
          btnEl.setAttribute('data-arm', '0');
          btnEl.className = idleCls;
          btnEl.textContent = idle;
        }, ARM_MS);
      };

      const poolToggle = async (code, btnEl) => {
        if (S.submitting) return;
        const inPool = S.poolSet.has(code);
        let row = null;
        ((S.data || {}).groups || []).forEach((gg) => {
          (gg.rows || []).forEach((r) => { if (!row && r.code === code) row = r; });
        });
        S.submitting = true;
        if (btnEl) btnEl.disabled = true;
        try {
          if (inPool) {
            await api.post('/api/p/watchlist/remove', { code: code });
          } else {
            const gid = (S.pool && S.pool.group_id) || '';
            await api.post('/api/p/watchlist/add', {
              kind: 'stock', code: code,
              name: row ? row.name : '', group: gid,
            });
          }
          await loadPool();
          S.html = Object.create(null);
          pr.paintTop();
          pr.paintPanels();
          repaint();
          setStatus((inPool ? '已移出选股池 ' : '已加入选股池 ') + code + '（当前 '
            + (S.pool.count || 0) + ' 只）', 'ok');
          showToast((inPool ? '已移出 ' : '已加入 ') + code);
        } catch (e) {
          if (inPool) setStatus('移出选股池失败：' + errText(e), 'err');
          else setStatus('加入选股池失败：' + errText(e), 'err');
          showToast(inPool ? '移出失败' : '加入失败');
        } finally {
          S.submitting = false;
          if (btnEl && btnEl.isConnected) btnEl.disabled = false;
        }
      };

      const applyMcap = () => {
        const lo = S.el.fbar.querySelector('[data-mcap="min"]');
        const hi = S.el.fbar.querySelector('[data-mcap="max"]');
        const loV = lo ? parseFloat(lo.value) : NaN;
        const hiV = hi ? parseFloat(hi.value) : NaN;
        S.mcap = { min: isFinite(loV) ? loV : '', max: isFinite(hiV) ? hiV : '' };
        try { localStorage.setItem(LS_MCAP, JSON.stringify(S.mcap)); } catch (e) { /* 忽略 */ }
        P.mcap = { min: S.mcap.min, max: S.mcap.max };
        savePrefs();
        S.el.vp.scrollTop = 0;
        pr.paintFilterBar();
        repaint();
      };
      S.applyMcap = applyMcap;

      const writeMa = (patch) => {
        const cur = Object.assign({}, maOf(S.group), patch);
        P.maBy = P.maBy || {};
        P.maBy[S.group] = cur;
        if (S.group === 'B1') P.ma = Object.assign({}, P.ma || {}, cur);
        savePrefs();
      };

      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        const md = t.closest('[data-mode]');
        if (md) { ev.stopPropagation(); etfCtl.switchMode(md.getAttribute('data-mode')); return; }
        const ec = t.closest('[data-etfcat]');
        if (ec) {
          const k = ec.getAttribute('data-etfcat');
          if (k && k !== S.etfCat) { S.etfCat = k; S.el.vp.scrollTop = 0; etfCtl.repaintEtf(); }
          return;
        }
        const sg = t.closest('[data-etfsig]');
        if (sg) {
          const k = sg.getAttribute('data-etfsig') || 'all';
          S.etfSigOnly = (S.etfSigOnly === k) ? '' : k;
          S.el.vp.scrollTop = 0;
          etfCtl.repaintEtf();
          return;
        }
        const sh = t.closest('[data-sort]');
        if (sh) {
          const key = sh.getAttribute('data-sort');
          S.sort = (S.sort.key === key) ? { key, dir: -S.sort.dir } : { key, dir: 1 };
          S.el.vp.scrollTop = 0;
          if (isEtf()) { pr.paintHead(COLS_ETF); etfCtl.repaintEtf(); }
          else { pr.paintHead(); repaint(); }
          return;
        }
        const gt = t.closest('[data-g]');
        if (gt) {
          const key = gt.getAttribute('data-g');
          if (key && key !== S.group) {
            S.group = key; S.panel = ''; S.el.vp.scrollTop = 0; S.html = Object.create(null); renderAll();
          }
          return;
        }
        const pb = t.closest('[data-pool]');
        if (pb) {
          ev.stopPropagation();
          const code = pb.getAttribute('data-pool');
          const inPool = S.poolSet.has(code);
          const idle = pb.closest('.sel-pitem') ? '×' : (inPool ? '★' : '☆');
          armAction(pb, idle, inPool ? '确认移出？' : '确认入池？', 'sel-star' + (inPool ? ' on' : ''), () => { poolToggle(code, pb); });
          return;
        }
        const chip = t.closest('[data-chip]');
        if (chip) {
          const kind = chip.getAttribute('data-chip');
          if (kind === 'hot') { P.hot = { on: !(P.hot && P.hot.on) }; savePrefs(); pr.paintFilterBar(); repaint(); return; }
          if (kind === 'ntype') { P.ntype = { on: !(P.ntype && P.ntype.on) }; savePrefs(); pr.paintFilterBar(); repaint(); return; }
          if (kind === 'kdj' || kind === 'ma') {
            writeMa({ [kind === 'kdj' ? 'kdjOn' : 'maOn']: !maOf(S.group)[kind === 'kdj' ? 'kdjOn' : 'maOn'] });
            S.el.vp.scrollTop = 0; pr.paintFilterBar(); repaint(); return;
          }
          S.panel = (S.panel === kind) ? '' : kind;
          S.html.panels = null; pr.paintPanels(); pr.paintTop(); return;
        }
        const act = t.closest('[data-act]');
        if (act) {
          const a = act.getAttribute('data-act');
          if (a === 'refresh') { load(); return; }
          if (a === 'live') { liveCtl.liveRefresh(); return; }
          if (a === 'panel-close') { S.panel = ''; pr.paintPanels(); pr.paintTop(); return; }
          if (a === 'mcap-apply') { applyMcap(); return; }
          if (a === 'board-sync') {
            const favs = ((S.opts && S.opts.favorites) || []);
            if (!favs.length) { showToast('自选池里还没有收藏板块（自选池 → 板块组）'); return; }
            const have = new Set((P.boards || []).map((x) => x.code).filter(Boolean));
            let added = 0;
            favs.forEach((f) => {
              if (f.code && !have.has(f.code)) { P.boards.push({ code: f.code, name: f.name || f.code, on: true }); have.add(f.code); added++; }
            });
            if (added) P.boardOn = true;
            savePrefs(); S.html = Object.create(null); pr.paintFilterBar(); pr.paintPanels(); repaint();
            showToast(added ? ('已同步 ' + added + ' 个板块') : '清单已是最新');
            return;
          }
          if (a === 'board-add') {
            const inp = S.el.panels.querySelector('[data-boardadd-inp]');
            const raw = ((inp && inp.value) || '').trim();
            if (!raw) return;
            const hit = pr.boardMatches(raw);
            const item = hit ? { code: hit.code, name: hit.name, on: true } : { code: '', name: raw, on: true };
            if (!(P.boards || []).some((x) => (item.code && x.code === item.code) || (!item.code && x.name === item.name))) P.boards.push(item);
            if (inp) inp.value = '';
            savePrefs(); S.html = Object.create(null); pr.paintFilterBar(); pr.paintPanels(); repaint();
            if (!hit) showToast('「' + raw + '」不在二级行业/概念目录里，已按名称加入');
            return;
          }
          if (a === 'sig-all' || a === 'sig-none') {
            if (a === 'sig-all') delete P.sigs[S.group];
            else P.sigs[S.group] = [];
            savePrefs(); S.html = Object.create(null); pr.paintFilterBar(); pr.paintTabs(); pr.paintPanels(); repaint();
            return;
          }
        }
        const slot = t.closest('[data-slot]');
        if (slot) {
          const date = slot.getAttribute('data-slot');
          api.get('/api/selection_pool?date=' + encodeURIComponent(date)).then((j) => {
            if (!S.alive || !j) return;
            S.pool = j; S.poolSet = new Set(((j.items || []).map((x) => x.code)));
            S.html = Object.create(null); pr.paintTop(); pr.paintPanels(); repaint();
          }).catch((e) => setStatus('该日快照加载失败：' + errText(e), 'err'));
        }
      });

      S.el.panels.addEventListener('change', (ev) => {
        const t = ev.target;
        if (!t || !t.getAttribute) return;
        const poolOpt = t.getAttribute('data-poolopt');
        if (poolOpt) {
          const set = new Set(P.pools || []);
          if (t.checked) set.add(poolOpt); else set.delete(poolOpt);
          P.pools = ['mainboard', 'chinext', 'star', 'bse', 'st'].filter((k) => set.has(k));
          savePrefs(); S.el.vp.scrollTop = 0; pr.paintFilterBar(); repaint(); return;
        }
        if (t.getAttribute('data-boardenable')) { P.boardOn = !!t.checked; savePrefs(); S.el.vp.scrollTop = 0; pr.paintFilterBar(); repaint(); return; }
        const bOn = t.getAttribute('data-boardon');
        if (bOn != null) { const i = Number(bOn); if (P.boards[i]) P.boards[i].on = !!t.checked; savePrefs(); pr.paintFilterBar(); repaint(); return; }
        const sigOpt = t.getAttribute('data-sigopt');
        if (sigOpt) {
          const sigs = (((S.data || {}).group_sigs || {})[S.group]) || [];
          const cur = Array.isArray(P.sigs[S.group]) ? P.sigs[S.group].slice() : sigs.map((x) => x.code);
          const idx = cur.indexOf(sigOpt);
          if (t.checked && idx < 0) cur.push(sigOpt);
          if (!t.checked && idx >= 0) cur.splice(idx, 1);
          if (cur.length === sigs.length) delete P.sigs[S.group];
          else P.sigs[S.group] = sigs.map((x) => x.code).filter((c) => cur.indexOf(c) >= 0);
          savePrefs(); S.el.vp.scrollTop = 0; pr.paintFilterBar(); pr.paintTabs(); repaint(); return;
        }
        if (t.getAttribute('data-kdj-on')) { writeMa({ kdjOn: !!t.checked }); S.el.vp.scrollTop = 0; pr.paintFilterBar(); repaint(); return; }
        if (t.getAttribute('data-ma-on')) { writeMa({ maOn: !!t.checked }); S.el.vp.scrollTop = 0; pr.paintFilterBar(); repaint(); return; }
        const kdjKey = t.getAttribute('data-kdj');
        if (kdjKey) { const v = parseFloat(t.value); if (isFinite(v)) writeMa({ [kdjKey]: v }); repaint(); return; }
        const maKey = t.getAttribute('data-ma');
        if (maKey) { const v = parseFloat(t.value); if (isFinite(v)) writeMa({ [maKey]: v }); repaint(); return; }
        if (t.getAttribute('data-pin-on')) { P.pin.on = !!t.checked; savePrefs(); S.el.vp.scrollTop = 0; pr.paintFilterBar(); repaint(); return; }
        const pinKey = t.getAttribute('data-pin');
        if (pinKey) { const v = parseFloat(t.value); P.pin[pinKey] = isFinite(v) ? v : P.pin[pinKey]; savePrefs(); repaint(); }
      });

      wrap.addEventListener('change', (ev) => {
        const inp = ev.target;
        if (inp && inp.getAttribute && inp.getAttribute('data-etfmin') != null) {
          const v = parseFloat(inp.value);
          S.etfMin = (isFinite(v) && v >= 0) ? v : 0;
          S.el.vp.scrollTop = 0;
          etfCtl.repaintEtf();
        }
      });
      wrap.addEventListener('contextmenu', (ev) => {
        const chip = ev.target && ev.target.closest ? ev.target.closest('[data-chip]') : null;
        if (!chip) return;
        const kind = chip.getAttribute('data-chip');
        if (kind !== 'kdj' && kind !== 'ma') return;
        ev.preventDefault();
        S.panel = kind; S.html.panels = null; pr.paintPanels(); pr.paintTop();
      });
      S.el.panels.addEventListener('click', (ev) => {
        const del = ev.target && ev.target.closest ? ev.target.closest('[data-boarddel]') : null;
        if (!del) return;
        armAction(del, '×', '确认删？', 'x', () => {
          const i = Number(del.getAttribute('data-boarddel'));
          if (!isNaN(i)) P.boards.splice(i, 1);
          savePrefs(); S.html = Object.create(null); pr.paintFilterBar(); pr.paintPanels(); repaint();
        });
      });
      S.el.fbar.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' && ev.target && ev.target.getAttribute && ev.target.getAttribute('data-mcap')) {
          ev.preventDefault(); applyMcap();
        }
      });
      S.el.fbar.addEventListener('change', (ev) => {
        if (ev.target && ev.target.getAttribute && ev.target.getAttribute('data-mcap')) applyMcap();
      });

      S.onResize = () => { if (S.alive) paintRows(); };
      if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('resize', S.onResize);

      await load();
      if (S.liveTimer) clearInterval(S.liveTimer);
      S.liveTimer = setInterval(() => { if (S.alive) liveCtl.liveQuotes(); }, LIVE_QUOTE_MS);
      if (S.alive) liveCtl.liveQuotes(true);
    },

    async unmount() {
      const S = this._sel;
      if (!S) return;
      S.alive = false;
      if (S.liveTimer) { clearInterval(S.liveTimer); S.liveTimer = null; }
      if (S.toastTimer) clearTimeout(S.toastTimer);
      if (S.armTimer) clearTimeout(S.armTimer);
      if (S.saveTimer) clearTimeout(S.saveTimer);
      if (S.raf) {
        const cancel = (typeof cancelAnimationFrame === 'function') ? cancelAnimationFrame : clearTimeout;
        cancel(S.raf);
        S.raf = 0;
      }
      if (S.onResize && typeof window !== 'undefined' && window.removeEventListener) {
        window.removeEventListener('resize', S.onResize);
      }
      S.html = Object.create(null);
      S.view = [];
      S.data = null;
      this._sel = null;
    },

    async refresh() {
      const S = this._sel;
      if (!S || !S.alive || S.loading || S.saving || S.submitting) return;
      await S.load();
    },
  }],
};
