// ============================================================================
// 选股卡 · 前端入口（子模块见 ./frontend/{css,cards_css,cards,cells,prefs,toolbar,panels,etf,live}.js）
// ============================================================================
import {
  ROW_H, BUFFER, TOAST_MS, ARM_MS, SAVE_DEBOUNCE_MS, LS_MCAP, LS_VIEW, COLS_ETF, ensureStyle,
} from './frontend/css.js';
import {
  esc, isNum, errText, now, hhmmss,
  readLiveScope, readMode, readViewMode, dsTip, dsCell, readScore, readHints, attachScoreRows, stratKeyOfGroup,
  hitBadges, roleBadge, zgTags, gapWarnBadge, sectorCell, hintCell, hintTip, numCell, sparkSvg,
} from './frontend/cells.js';
import { paintCardGrid, syncKlinePools, buildKlinePool, stockCardHtml, etfCardHtml } from './frontend/cards.js';
import { createPrefsAndFilter, normMcap } from './frontend/prefs.js';
import { buildCardShell, createToolbarRenderer } from './frontend/toolbar.js';
import { createPanelRenderer, createPanelActions } from './frontend/panels.js';
import { createEtfController } from './frontend/etf.js';
import { LIVE_QUOTE_MS, isTradingNow, syncLiveMeta, createLiveController } from './frontend/live.js';
import { readPerfectChart, pcStampHtml } from './frontend/perfect_chart.js';

export default {
  cards: [{
    id: 'selection.main',
    title: '选股',
    slot: 'main',
    order: 55,

    async mount(root, ctx) {
      ensureStyle();
      root.textContent = '';
      const t0 = now();
      const api = ctx.api;
      const S = {
        ctx, root, api,
        alive: true, loading: false, mode: readMode(), viewMode: readViewMode(),
        liveScope: readLiveScope(), liveMenu: null, liveOutside: null,
        etf: null, etfLoading: false, etfCat: '全部', etfMin: 0.5, etfSigOnly: '', etfQuery: '',
        saving: false, submitting: false,
        data: null, prefs: null, pool: null, opts: null, group: null, query: '', gradeFilter: '',
        view: [], livePct: Object.create(null), liveAt: '',
        livePhase: '', liveFrozen: false, liveApplied: false,
        poolSet: new Set(), sort: { key: null, dir: 1 },
        score: { state: 'idle', map: {}, asof: null, stale: false, reason: '' },
        hints: { state: 'idle', map: {}, asof: null, stale: false, reason: '' },
        pc: { state: 'idle', map: {}, protos: {}, res: {}, asof: '' }, pcOnly: false,
        stratScores: Object.create(null), zgClean: true,
        mcap: { min: '', max: '' }, panel: '', fbarOpen: false, regimeOpen: false, sortOpen: false,
        scrollTop: 0, showLpWatch: false,
        html: Object.create(null), toastTimer: null, armTimer: null, armReset: null, saveTimer: null, raf: 0, el: {},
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
      const { wrap, vp, setSrc } = buildCardShell(root, S, div, btn);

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

      const { P, maOf, applyPrefs, pickPrefs, groupOf, activeFilterItems, computeView } = createPrefsAndFilter(S);
      const prefsPayload = () => ({
        pools: P.pools, ma: P.ma, pin: P.pin, boards: P.boards, boardOn: !!P.boardOn,
        sigs: P.sigs || {}, inds: P.inds, cons: P.cons, hot: { on: false },
        maBy: P.maBy || {}, ntype: P.ntype || { on: false },
        mcap: P.mcap || null,
        mainline: P.mainline || 'off',
        zgClean: P.zgClean !== false,
        liveGroups: (S.liveScope || []).slice(),
      });

      let etfCtl = null;
      const isEtf = () => S.mode === 'etf';
      const tb = createToolbarRenderer({ S, P, maOf, groupOf, activeFilterItems, setStatus, setSrc, isEtf, isTradingNow });
      const pr = createPanelRenderer({ S, P, maOf, groupOf });

      const rowHtmlStock = (r, top) => {
        const inPool = S.poolSet.has(r.code);
        const lq = S.livePct[r.code];
        const vetoList = ((r.score || {}).veto_reason || []).filter((x) => /^(V1|V2)/.test(String(x)));
        const vetoed = vetoList.length > 0;
        const vetoTip = vetoed ? ('一票否决：' + vetoList.join('；')) : '';
        const pctVal = (lq && lq.pct != null) ? lq.pct : r.pct;
        const p5Val = (lq && lq.pct_5m != null) ? lq.pct_5m : r.pct_5m;
        const isLivePhase = S.livePhase === 'intraday' || (!S.livePhase && isTradingNow());
        const pctTip = (lq && lq.last != null)
          ? ((isLivePhase ? '实时 ' : '收盘 ') + Number(lq.last).toFixed(2) + '（昨收 '
            + Number(lq.pre).toFixed(2) + '）· ' + (lq.asof || ''))
          : (S.liveApplied && S.liveAt ? ((isLivePhase ? '盘中实时 ' : '收盘实时 ') + S.liveAt) : '');
        return '<div style="top:' + top + 'px" class="sel-grid sel-r' + (vetoed ? ' veto' : '')
          + '" data-code="' + esc(r.code) + '"' + (vetoTip ? ' title="' + esc(vetoTip) + '"' : '') + '>'
          + '<div class="c c-nm" title="' + esc([r.code, r.zg_buy_hint, vetoTip].filter(Boolean).join(' · ')) + '"><span class="sel-nm is-link" data-open-kline="'
          + esc(r.code) + '" data-open-name="' + esc(r.name || r.code) + '">' + esc(r.name || r.code)
          + '</span>' + roleBadge(r) + hitBadges(r) + zgTags(r) + pcStampHtml(r, S) + '</div>'
          + '<div class="c c-sec">' + sectorCell(r.sector, r.mainline, r.concept, r.true_cluster) + '</div>'
          + '<div class="c num" data-k="pct"' + (pctTip ? ' title="' + esc(pctTip) + '"' : '')
          + '>' + numCell(pctVal, 2, true) + gapWarnBadge(r, pctVal) + '</div>'
          + '<div class="c num" data-k="pct_5m"'
          + (p5Val != null ? ' title="近5分钟涨速' + (S.liveAt ? (' · ' + esc(S.liveAt)) : '') + '"' : '')
          + '>' + numCell(p5Val, 2, true) + '</div>'
          + '<div class="c num" data-k="vr"'
          + (lq && lq.vr != null ? ' title="' + (isLivePhase ? '盘中实时量比' : '全日量比') + '（累计 '
            + esc(Number(lq.vol || 0).toFixed(0)) + ' 手 / 前20日均量）· ' + esc(lq.asof || '') + '"' : '')
          + '>' + numCell(lq && lq.vr != null ? lq.vr : r.vol_ratio, 2, false) + '</div>'
          + '<div class="c num">' + numCell(r.j, 1, false) + '</div>'
          + '<div class="c num c-ds" title="' + esc(dsTip(S, r.code6 || String(r.code || '').split('.')[0]))
          + '">' + dsCell(r, S) + '</div>'
          + '<div class="c num" title="' + (r.mcap_src === 'snapshot' ? '快照口径（非 PIT）' : '')
          + '">' + numCell(r.mcap_yi, 1, false) + '</div>'
          + '<div class="c num">' + numCell(r.flow_yi, 2, true) + '</div>'
          + '<div class="c c-sp">' + sparkSvg(r) + '</div>'
          + '<div class="c c-df" title="' + esc(hintTip(r, S)) + '">' + hintCell(r, S) + '</div>'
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
        if (S.viewMode === 'card') {
          paintCardGrid(S, vpEl, isEtf() ? etfCardHtml : stockCardHtml, isEtf(), isTradingNow);
          return;
        }
        if (S.el.rows) {
          S.el.rows.style.paddingTop = '';
          S.el.rows.style.paddingBottom = '';
        }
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
        syncKlinePools(S);
      };

      const paintEmptyIfNeeded = () => {
        if (S.view.length) return;
        const html = tb.emptyHtml();
        if (S.html.empty !== html) { S.html.empty = html; S.el.rows.innerHTML = html; }
        if (S.el.rows) { S.el.rows.style.paddingTop = ''; S.el.rows.style.paddingBottom = ''; }
        S.html.rowsH = 'auto';
        S.el.rows.style.height = 'auto';
      };

      const ensureStratScore = (groupKey) => {
        const sk = stratKeyOfGroup(groupKey);
        if (!sk || S.stratScores[sk]) return;
        S.stratScores[sk] = { loading: true, available: false, map: {} };
        api.get('/api/p/score/strategy_map?strat=' + encodeURIComponent(sk))
          .then((j) => {
            if (!S.alive) return;
            S.stratScores[sk] = (j && j.available && j.map) ? j : { available: false, map: {} };
            if (stratKeyOfGroup(S.group) === sk) { S.html.range = null; repaint(); }
          })
          .catch(() => { if (S.alive) S.stratScores[sk] = { available: false, map: {} }; });
      };

      const renderAll = () => {
        S.zgClean = P.zgClean !== false;
        if (isEtf()) { etfCtl.renderAllEtf(); return; }
        ensureStratScore(S.group);
        tb.paintTop(); tb.paintTabs(); tb.paintFilterBar(); pr.paintPanels();
        tb.paintRegimeBanner(); tb.paintSnapshot(); computeView();
        tb.paintSortBar(); tb.paintHead(); tb.paintStat(); paintRows(); paintEmptyIfNeeded();
        if (S.kickLive) S.kickLive();
      };

      const repaint = (keepPanel) => {
        S.zgClean = P.zgClean !== false;
        ensureStratScore(S.group);
        tb.paintFilterBar(); tb.paintTabs();
        if (!keepPanel) { S.html.panels = null; pr.paintPanels(); }
        tb.paintRegimeBanner(); computeView(); tb.paintSortBar(); tb.paintStat();
        S.html.range = null; paintRows(); paintEmptyIfNeeded();
        if (S.kickLive) S.kickLive();
      };

      const repaintSearchOnly = () => {
        tb.syncSearchClear(); computeView(); tb.paintSortBar(); tb.paintStat();
        S.html.range = null; paintRows(); paintEmptyIfNeeded();
        if (S.kickLive) S.kickLive();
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
          const [sel, prefs, pool, opts, sc, hm, pc] = await Promise.all([
            api.get('/api/selection').catch((e) => ({ __error: errText(e) })),
            api.get('/api/selection_prefs').catch((e) => ({ __error: errText(e) })),
            api.get('/api/selection_pool').catch((e) => ({ __error: errText(e) })),
            api.get('/api/selection_board_options').catch((e) => ({ __error: errText(e) })),
            api.get('/api/p/score/map').catch((e) => ({ __error: errText(e), __status: e && e.status })),
            api.get('/api/p/score/hints_map').catch((e) => ({ __error: errText(e), __status: e && e.status })),
            api.get('/api/p/perfect_chart/map').catch(() => null),
          ]);
          if (!S.alive) return;
          S.score = readScore(sc); S.hints = readHints(hm); S.pc = readPerfectChart(pc);
          S.data = sel && !sel.__error ? sel : { __error: (sel || {}).__error || '空响应', groups: [] };
          S.livePct = Object.create(null);
          if (!isEtf()) syncLiveMeta(S, S.data);
          attachScoreRows(S.data, S.score);
          S.prefs = prefs && !prefs.__error ? prefs : null;
          applyPrefs(S.prefs);
          S.pool = pool && !pool.__error ? pool : { items: [], count: 0 };
          S.poolSet = new Set(((S.pool.items || []).map((x) => x.code)));
          S.opts = opts && !opts.__error ? opts : { favorites: [], catalog: [] };
          S.html = Object.create(null);
          const gs = (S.data.groups || []);
          if (!gs.some((g) => g.key === S.group)) S.group = (gs[0] || {}).key || 'B1';
          const f = (S.data || {}).filters || {};
          S.mcap = normMcap({ min: f.mcap_min, max: f.mcap_max });
          if (P.mcap && typeof P.mcap === 'object') {
            S.mcap = normMcap(P.mcap);
          } else {
            try {
              const saved = JSON.parse(localStorage.getItem(LS_MCAP) || 'null');
              if (saved && (isNum(saved.min) || isNum(saved.max))) S.mcap = normMcap(saved);
            } catch (e) { /* 忽略 */ }
          }
          if (!S.simKeepScroll) S.el.vp.scrollTop = 0;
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

      const armAction = (btnEl, idle, armText, idleCls, run) => {
        if (btnEl.getAttribute('data-arm') === '1') {
          btnEl.setAttribute('data-arm', '0');
          btnEl.className = idleCls;
          btnEl.textContent = idle;
          if (S.armTimer) { clearTimeout(S.armTimer); S.armTimer = null; }
          S.armReset = null;
          run();
          return;
        }
        if (S.armReset) S.armReset();
        btnEl.setAttribute('data-arm', '1');
        btnEl.className = idleCls + ' armed';
        btnEl.textContent = armText;
        const reset = () => {
          if (btnEl.isConnected) {
            btnEl.setAttribute('data-arm', '0');
            btnEl.className = idleCls;
            btnEl.textContent = idle;
          }
          S.armReset = null;
        };
        S.armReset = reset;
        if (S.armTimer) clearTimeout(S.armTimer);
        S.armTimer = setTimeout(() => { reset(); }, ARM_MS);
      };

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

      const writeMa = (patch) => {
        const cur = Object.assign({}, maOf(S.group), patch);
        P.maBy = P.maBy || {};
        P.maBy[S.group] = cur;
        if (S.group === 'B1') P.ma = Object.assign({}, P.ma || {}, cur);
        savePrefs();
      };

      const setPanel = (kind) => {
        S.panel = (S.panel === kind) ? '' : kind;
        S.html.panels = null;
        pr.paintPanels(); tb.paintFilterBar(); tb.paintTop();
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
          tb.paintTop(); pr.paintPanels(); repaint();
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

      etfCtl = createEtfController({
        S, api, setStatus, paintTop: tb.paintTop, paintHead: tb.paintHead, paintSortBar: tb.paintSortBar,
        syncFilterToggle: tb.syncFilterToggle, paintRows, isTradingNow, renderAll, load,
      });
      const liveCtl = createLiveController({
        S, api, div, showToast, setStatus, prefsPayload, load, paintStat: tb.paintStat, armAction, renderAll,
      });
      S.openLiveMenu = liveCtl.openLiveMenu;
      S.closeLiveMenu = liveCtl.closeLiveMenu;
      S.liveRefresh = liveCtl.liveRefresh;
      S.liveQuotes = liveCtl.liveQuotes;
      S.kickLive = liveCtl.kickLive;
      S.syncLiveBtn = liveCtl.syncLiveBtn;
      S.onSimClockChange = liveCtl.onSimClockChange;

      const pa = createPanelActions({
        S, P, maOf, pr, tb, savePrefs, writeMa, armAction, showToast, repaint, repaintSearchOnly, setPanel,
      });

      const onScroll = () => {
        if (S.alive && S.kickLive) S.kickLive();
        if (S.raf) return;
        const raf = (typeof requestAnimationFrame === 'function')
          ? requestAnimationFrame : ((fn) => setTimeout(fn, 16));
        S.raf = raf(() => { S.raf = 0; paintRows(); });
      };
      vp.addEventListener('scroll', onScroll, { passive: true });

      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        if (S.sortOpen && !t.closest('.sel-sort-drop')) {
          S.sortOpen = false; tb.paintSortBar(isEtf() ? COLS_ETF : undefined);
        }
        const md = t.closest('[data-mode]');
        if (md) { ev.stopPropagation(); etfCtl.switchMode(md.getAttribute('data-mode')); return; }
        const vm = t.closest('[data-viewmode]');
        if (vm) {
          ev.stopPropagation();
          const next = vm.getAttribute('data-viewmode') === 'list' ? 'list' : 'card';
          if (next !== S.viewMode) {
            S.viewMode = next;
            try { localStorage.setItem(LS_VIEW, next); } catch (e) { /* 忽略 */ }
            S.el.vp.scrollTop = 0;
            S.html.range = null;
            S.html.rowsH = null;
            S.html.head = null;
            S.html.sortBar = null;
            S.html.stat = null;
            if (isEtf()) etfCtl.renderAllEtf();
            else renderAll();
          }
          return;
        }
        if (isEtf() && etfCtl.handleEtfClick && etfCtl.handleEtfClick(t)) return;
        const sh = t.closest('[data-sort]');
        if (sh) {
          const key = sh.getAttribute('data-sort') || '';
          if (!key) S.sort = { key: null, dir: 1 };
          else S.sort = (S.sort.key === key) ? { key, dir: -S.sort.dir } : { key, dir: 1 };
          S.sortOpen = false;
          S.el.vp.scrollTop = 0;
          if (isEtf()) { tb.paintSortBar(COLS_ETF); tb.paintHead(COLS_ETF); etfCtl.repaintEtf(); }
          else { tb.paintSortBar(); tb.paintHead(); repaint(true); }
          return;
        }
        const gt = t.closest('[data-g]');
        if (gt) {
          const key = gt.getAttribute('data-g');
          if (key && key !== S.group) {
            S.group = key; S.panel = ''; S.regimeOpen = false; S.sortOpen = false;
            S.showLpWatch = false; S.el.vp.scrollTop = 0; S.html = Object.create(null); renderAll();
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
        if (pa.handleFilterClick(t)) return;
        const act = t.closest('[data-act]');
        if (act) {
          const a = act.getAttribute('data-act');
          if (a === 'refresh') { if (isEtf()) etfCtl.loadEtf(true); else load(); return; }
          if (a === 'open-ai-review') {
            if (typeof CustomEvent === 'function') {
              document.dispatchEvent(new CustomEvent('panel:open-ai-review', {
                detail: { source: 'selection', date: (S.data && S.data.date) || '' }, bubbles: true, cancelable: true,
              }));
            }
            return;
          }
          if (a === 'live') { liveCtl.liveRefresh(); return; }
          if (a === 'live-menu') { liveCtl.openLiveMenu(act); return; }
          if (a === 'toggle-fbar') {
            S.fbarOpen = !S.fbarOpen;
            if (S.el.fbar) S.el.fbar.classList.toggle('is-collapsed', !S.fbarOpen);
            tb.syncFilterToggle(isEtf() ? (S.el.stat ? S.el.stat.querySelectorAll('.sel-atag').length : 0) : activeFilterItems().length);
            return;
          }
          if (a === 'toggle-regime') { S.regimeOpen = !S.regimeOpen; tb.paintRegimeBanner(); return; }
          if (a === 'toggle-sort') { S.sortOpen = !S.sortOpen; tb.paintSortBar(isEtf() ? COLS_ETF : undefined); return; }
          if (a === 'open-kline-pool') {
            const list = buildKlinePool(S);
            if (list.length && typeof CustomEvent === 'function') {
              document.dispatchEvent(new CustomEvent('panel:open-kline', {
                detail: { code: list[0].code, name: list[0].name, list: list.length >= 2 ? list : null },
                bubbles: true,
                cancelable: true,
              }));
            }
            return;
          }
        }
        const slot = t.closest('[data-slot]');
        if (slot) {
          const date = slot.getAttribute('data-slot');
          api.get('/api/selection_pool?date=' + encodeURIComponent(date)).then((j) => {
            if (!S.alive || !j) return;
            S.pool = j; S.poolSet = new Set(((j.items || []).map((x) => x.code)));
            S.html = Object.create(null); tb.paintTop(); pr.paintPanels(); repaint(true);
          }).catch((e) => setStatus('该日快照加载失败：' + errText(e), 'err'));
        }
      });

      wrap.addEventListener('input', (ev) => {
        const t = ev.target;
        if (!t || !t.getAttribute) return;
        if (isEtf()) { if (etfCtl.handleEtfInput) etfCtl.handleEtfInput(t); return; }
        if (t.hasAttribute('data-search')) {
          S.query = t.value;
          S.el.vp.scrollTop = 0;
          repaintSearchOnly();
          return;
        }
        if (t.hasAttribute('data-boardadd-inp')) pr.paintBoardSuggestions(t.value);
      });

      wrap.addEventListener('change', (ev) => {
        const t = ev.target;
        if (!t || !t.getAttribute) return;
        if (isEtf()) { if (etfCtl.handleEtfInput) etfCtl.handleEtfInput(t); return; }
        pa.handleFilterChange(t);
      });

      wrap.addEventListener('keydown', (ev) => {
        if (!isEtf()) pa.handleFilterKeydown(ev);
      });

      S.onResize = () => { if (S.alive) { S.html.range = null; paintRows(); } };
      S.onKeydown = (ev) => {
        if (!S.alive || ev.key !== 'Escape') return;
        if (S.liveMenu) liveCtl.closeLiveMenu();
        if (S.sortOpen) { S.sortOpen = false; tb.paintSortBar(isEtf() ? COLS_ETF : undefined); }
        if (S.regimeOpen) { S.regimeOpen = false; tb.paintRegimeBanner(); }
        if (S.panel) {
          S.panel = ''; S.html.panels = null;
          pr.paintPanels(); tb.paintFilterBar(); tb.paintTop();
        }
      };
      if (typeof window !== 'undefined' && window.addEventListener) {
        window.addEventListener('resize', S.onResize);
        window.addEventListener('keydown', S.onKeydown);
      }

      await load();
      if (S.liveTimer) clearInterval(S.liveTimer);
      S.liveTimer = setInterval(() => { if (S.alive) liveCtl.liveQuotes(); }, LIVE_QUOTE_MS);
      if (S.alive && S.livePhase !== 'post_close_solidified' && !(S.liveApplied && S.liveFrozen)) {
        liveCtl.liveQuotes(true);
      }
    },

    async unmount() {
      const S = this._sel;
      if (!S) return;
      S.alive = false;
      if (S.closeLiveMenu) S.closeLiveMenu();
      if (S.liveTimer) { clearInterval(S.liveTimer); S.liveTimer = null; }
      if (S.toastTimer) clearTimeout(S.toastTimer);
      if (S.armTimer) clearTimeout(S.armTimer);
      if (S.saveTimer) clearTimeout(S.saveTimer);
      if (S.raf) {
        const cancel = (typeof cancelAnimationFrame === 'function') ? cancelAnimationFrame : clearTimeout;
        cancel(S.raf);
        S.raf = 0;
      }
      if (typeof window !== 'undefined' && window.removeEventListener) {
        if (S.onResize) window.removeEventListener('resize', S.onResize);
        if (S.onKeydown) window.removeEventListener('keydown', S.onKeydown);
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

    async onSimClockChange(ev) {
      const S = this._sel;
      if (S && S.alive && S.onSimClockChange) await S.onSimClockChange(ev);
    },
  }],
};
