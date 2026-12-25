// 选股卡 · 前端入口（子模块见 ./frontend/{css,cards_css,cards,cells,prefs,grade_slider,history,toolbar,panels,etf,live,slots,perfect_chart}.js）
import { ROW_H, BUFFER, TOAST_MS, ARM_MS, SAVE_DEBOUNCE_MS, LS_MCAP, LS_MODE, LS_VIEW, COLS_ETF, ensureStyle } from './frontend/css.js';
import {
  esc, isNum, errText, now, hhmmss, code6Of, liveMetaOf, dispatchToast, mountAnchoredMenu,
  readLiveScope, readMode, readViewMode, dsTip, dsCell, readScore, readHints, attachScoreRows, stratKeyOfGroup,
  hitBadges, roleBadge, zgTags, gapWarnBadge, sectorCell, hintCell, hintTip, numCell, sparkSvg,
} from './frontend/cells.js';
import { paintCardGrid, syncKlinePools, stockCardHtml, etfCardHtml } from './frontend/cards.js';
import { createPrefsAndFilter, normMcap } from './frontend/prefs.js';
import { periodsOf, activePeriodDateOf, entryCellHtml, sinceCellHtml, createHistoryController } from './frontend/history.js';
import { buildCardShell, createToolbarRenderer } from './frontend/toolbar.js';
import { createPanelRenderer, createPanelActions } from './frontend/panels.js';
import { createEtfController } from './frontend/etf.js';
import { LIVE_QUOTE_MS, isTradingNow, syncLiveMeta, createLiveController } from './frontend/live.js';
import { readPerfectChart, pcStampHtml, isPcTrap, createPcController } from './frontend/perfect_chart.js';
import { readActiveSlot, createSlotsController } from './frontend/slots.js';

export default {
  cards: [{
    id: 'selection.main', title: '选股', slot: 'main', order: 55,

    async mount(root, ctx) {
      ensureStyle(); root.textContent = '';
      const t0 = now(), api = ctx.api, initMode = readMode();
      const S = {
        ctx, root, api, alive: true, loading: false, mode: initMode, viewMode: readViewMode(), slot: readActiveSlot(), liveScope: readLiveScope(),
        periodDate: '', periodMenu: null, liveMenu: null, liveOutside: null,
        etf: null, etfLoading: false, etfCat: '全部', etfMin: 0.5, etfSigOnly: '',
        pcTab: 'B1', pcMinScore: 70, pcExcludeDirty: true, pcMeta: null, pcRows: null, pcMappedRows: [], pcLoading: false, pcRefreshing: false,
        pcTraffic: { panic: null, regime: null, breadth: null }, stockGroup: null,
        saving: false, submitting: false, data: null, prefs: null, pool: null, group: initMode === 'pc' ? 'pc:B1' : null,
        view: [], livePct: Object.create(null), liveAt: '', livePhase: '', liveFrozen: false, liveApplied: false, poolSet: new Set(), sort: { key: null, dir: 1 },
        score: { state: 'idle', map: {}, asof: null, stale: false, reason: '' }, hints: { state: 'idle', map: {}, asof: null, stale: false, reason: '' },
        pc: { state: 'idle', map: {}, protos: {}, res: {}, asof: '' }, pcOnly: false, stratScores: Object.create(null), zgClean: true, mcap: { min: '', max: '' },
        panel: '', fbarOpen: false, regimeOpen: false, sortOpen: false, scrollTop: 0, showLpWatch: false,
        html: Object.create(null), toastTimer: null, armTimer: null, armReset: null, saveTimer: null, raf: 0, el: {},
      };
      this._sel = S;
      const div = (cls, text) => Object.assign(document.createElement('div'), { ...(cls ? { className: cls } : {}), ...(text != null ? { textContent: text } : {}) });
      const btn = (cls, text, attrs) => { const b = Object.assign(document.createElement('button'), { type: 'button', ...(cls ? { className: cls } : {}), textContent: text }); if (attrs) Object.entries(attrs).forEach(([k, v]) => b.setAttribute(k, v)); return b; };
      const { wrap, vp, setSrc } = buildCardShell(root, S, div, btn);
      const showToast = (text) => { if (!S.el.toast) return; S.el.toast.textContent = text; S.el.toast.hidden = false; if (S.toastTimer) clearTimeout(S.toastTimer); S.toastTimer = setTimeout(() => { if (S.el.toast) S.el.toast.hidden = true; }, TOAST_MS); };
      const setStatus = (text, kind) => { const el = S.el.status; if (!el) return; el.hidden = !text; el.textContent = text || ''; if (text) el.className = kind === 'err' ? 'sel-err' : 'sel-okbar'; };
      const {
        P, maOf, gfOf, setGf, syncActiveGroup, applyPrefs, pickPrefs, groupOf,
        top30StrategyOptions, top30DefaultStrats, top30SelectedStrats, isTop30Custom, resolveTop30Meta,
        countGradeSliderHit, activeFilterItems, computeView,
      } = createPrefsAndFilter(S);
      const prefsPayload = () => ({ pools: P.pools, ma: P.ma, pin: P.pin, boards: P.boards, boardOn: false, sigs: P.sigs || {}, inds: P.inds, cons: P.cons, hot: { on: false }, maBy: P.maBy || {}, ntype: P.ntype || { on: false }, mcap: P.mcap || null, mainline: P.mainline || 'off', zgClean: P.zgClean !== false, top30Strats: Array.isArray(P.top30Strats) ? P.top30Strats.slice() : null, byGroup: P.byGroup || {}, liveGroups: (S.liveScope || []).slice() });
      let etfCtl = null, pcCtl = null;
      const top30Api = { top30StrategyOptions, top30DefaultStrats, top30SelectedStrats, isTop30Custom, resolveTop30Meta };
      const isEtf = () => S.mode === 'etf', isPc = () => S.mode === 'pc';
      const tb = createToolbarRenderer({ S, P, maOf, gfOf, groupOf, ...top30Api, activeFilterItems, setStatus, setSrc, isEtf, isTradingNow });
      const pr = createPanelRenderer({ S, P, maOf, gfOf, groupOf, countGradeSliderHit, ...top30Api });

      const rowHtmlStock = (r, top) => {
        const inPool = S.poolSet.has(r.code), vetoList = ((r.score || {}).veto_reason || []).filter((x) => /^(V1|V2)/.test(String(x))), trap = isPcTrap(r, S);
        const vetoTip = vetoList.length ? `一票否决：${vetoList.join('；')}` : '';
        const { pctVal, p5Val, pctTip, vrVal, vrTip } = liveMetaOf(r, S, isTradingNow, r.vol_ratio);
        return `<div style="top:${top}px" class="sel-grid sel-r${vetoList.length ? ' veto' : ''}${trap ? ' is-trap' : ''}" data-ctx="stock" data-code="${esc(r.code)}" data-name="${esc(r.name || r.code)}"${vetoTip ? ` title="${esc(vetoTip)}"` : ''}>`
          + `<div class="c c-nm" title="${esc([r.code, r.zg_buy_hint, vetoTip].filter(Boolean).join(' · '))}"><span class="sel-nm is-link" data-open-kline="${esc(r.code)}" data-open-name="${esc(r.name || r.code)}">${esc(r.name || r.code)}</span>${roleBadge(r)}${hitBadges(r)}${zgTags(r)}${pcStampHtml(r, S)}</div>`
          + `<div class="c c-sec">${sectorCell(r.sector, r.mainline, r.concept, r.true_cluster)}</div>`
          + `<div class="c num" data-k="pct"${pctTip ? ` title="${esc(pctTip)}"` : ''}>${numCell(pctVal, 2, true)}${gapWarnBadge(r, pctVal)}</div>`
          + `<div class="c num" data-k="pct_5m"${p5Val != null ? ` title="近5分钟涨速${S.liveAt ? ` · ${esc(S.liveAt)}` : ''}"` : ''}>${numCell(p5Val, 2, true)}</div>`
          + `${entryCellHtml(r, S)}${sinceCellHtml(r, S)}`
          + `<div class="c num" data-k="vr"${vrTip ? ` title="${esc(vrTip)}"` : ''}>${numCell(vrVal, 2, false)}</div><div class="c num">${numCell(r.j, 1, false)}</div>`
          + `<div class="c num c-ds" title="${esc(dsTip(S, code6Of(r)))}">${dsCell(r, S)}</div><div class="c num" title="${r.mcap_src === 'snapshot' ? '快照口径（非 PIT）' : ''}">${numCell(r.mcap_yi, 1, false)}</div>`
          + `<div class="c num">${numCell(r.flow_yi, 2, true)}</div><div class="c c-sp">${sparkSvg(r)}</div><div class="c c-df" title="${esc(hintTip(r, S))}">${hintCell(r, S)}</div>`
          + `<div class="c star"><button type="button" class="sel-star${inPool ? ' on' : ''}" data-pool="${esc(r.code)}" title="${inPool ? '移出选股池' : '加入选股池'}">${inPool ? '★' : '☆'}</button></div></div>`;
      };

      const rowHtml = (r, top) => {
        return S.mode === 'etf' ? etfCtl.rowHtmlEtf(r, top) : rowHtmlStock(r, top);
      };

      const paintRows = () => {
        const vpEl = S.el.vp;
        if (!vpEl) return;
        if (S.viewMode === 'card') { paintCardGrid(S, vpEl, isEtf() ? etfCardHtml : stockCardHtml, isEtf(), isTradingNow); return; }
        if (S.el.rows) Object.assign(S.el.rows.style, { paddingTop: '', paddingBottom: '' });
        const total = S.view.length, totalH = `${total * ROW_H}px`;
        if (S.html.rowsH !== totalH) { S.html.rowsH = totalH; S.el.rows.style.height = totalH; }
        if (!total) { S.el.rows.innerHTML = ''; S.html.range = ''; S.html.empty = ''; return; }
        const viewH = vpEl.clientHeight || 320, first = Math.max(0, Math.floor(vpEl.scrollTop / ROW_H) - BUFFER);
        const last = Math.min(total, Math.ceil((vpEl.scrollTop + viewH) / ROW_H) + BUFFER), range = `${first}:${last}:${total}`;
        if (S.html.range === range) return;
        S.html.range = range;
        const parts = [];
        for (let i = first; i < last; i++) parts.push(rowHtml(S.view[i], i * ROW_H));
        S.el.rows.innerHTML = parts.join('');
        syncKlinePools(S);
      };

      const paintRowsAndEmpty = () => {
        paintRows();
        if (!S.view.length) {
          const html = tb.emptyHtml();
          if (S.html.empty !== html) { S.html.empty = html; S.el.rows.innerHTML = html; }
          Object.assign(S.el.rows.style, { paddingTop: '', paddingBottom: '', height: 'auto' }); S.html.rowsH = 'auto';
        }
        if (S.kickLive) S.kickLive();
      };

      const ensureStratScore = (groupKey) => {
        const sk = stratKeyOfGroup(groupKey);
        if (!sk || S.stratScores[sk]) return;
        S.stratScores[sk] = { loading: true, available: false, map: {} };
        api.get('/api/p/score/strategy_map?strat=' + encodeURIComponent(sk)).then((j) => {
          if (!S.alive) return;
          S.stratScores[sk] = (j && j.available && j.map) ? j : { available: false, map: {} };
          if (stratKeyOfGroup(S.group) === sk) { S.html.range = null; repaint(); }
        }).catch(() => { if (S.alive) S.stratScores[sk] = { available: false, map: {} }; });
      };

      const renderAll = () => {
        syncActiveGroup();
        if (isEtf()) return etfCtl.renderAllEtf();
        if (isPc()) return pcCtl.renderAllPc();
        ensureStratScore(S.group); tb.paintTop(); tb.paintTabs(); tb.paintFilterBar(); pr.paintPanels();
        tb.paintRegimeBanner(); tb.paintSnapshot(); computeView(); tb.paintSortBar(); tb.paintHead(); tb.paintStat(); paintRowsAndEmpty();
      };
      const repaint = (keepPanel) => {
        if (isPc()) return pcCtl.repaintPc(keepPanel);
        syncActiveGroup(); ensureStratScore(S.group); tb.paintFilterBar(); tb.paintTabs();
        if (!keepPanel) { S.html.panels = null; pr.paintPanels(); }
        else if (pr.syncActiveSliderPanel) pr.syncActiveSliderPanel();
        tb.paintRegimeBanner(); computeView(); tb.paintSortBar(); tb.paintStat(); S.html.range = null; paintRowsAndEmpty();
      };
      const loadPool = async () => {
        const p = await api.get('/api/selection_pool').catch((e) => ({ __error: errText(e) }));
        if (p && !p.__error) { S.pool = p; S.poolSet = new Set((p.items || []).map((x) => x.code)); }
        return p;
      };

      const load = async () => {
        if (!S.alive || S.loading) return;
        S.loading = true;
        try {
          if (S.slot && S.slot !== 'default') S.periodDate = '';
          const selReq = (S.slot && S.slot !== 'default')
            ? api.get('/api/selection?slot=' + encodeURIComponent(S.slot))
            : (S.periodDate
              ? api.get('/api/selection?date=' + encodeURIComponent(S.periodDate))
              : api.get('/api/selection'));
          const [sel, prefs, pool, sc, hm, pc, sl] = await Promise.all([
            selReq.catch((e) => ({ __error: errText(e) })),
            api.get('/api/selection_prefs').catch((e) => ({ __error: errText(e) })),
            api.get('/api/selection_pool').catch((e) => ({ __error: errText(e) })),
            api.get('/api/p/score/map').catch((e) => ({ __error: errText(e), __status: e && e.status })),
            api.get('/api/p/score/hints_map').catch((e) => ({ __error: errText(e), __status: e && e.status })),
            api.get('/api/p/perfect_chart/map').catch(() => null),
            api.get('/api/selection_slots').catch((e) => ({ __error: errText(e) })),
          ]);
          if (!S.alive) return;
          if (S.slotsCtl && sl) S.slotsCtl.applySlotsPayload(sl);
          S.score = readScore(sc); S.hints = readHints(hm); S.pc = readPerfectChart(pc);
          S.data = sel && !sel.__error ? sel : { __error: (sel || {}).__error || '空响应', groups: [] };
          const actDate = activePeriodDateOf(S), pList = periodsOf(S);
          if (S.periodDate && actDate && actDate !== S.periodDate) {
            S.periodDate = (pList[0] && actDate === pList[0].date) ? '' : actDate;
          }
          S.livePct = Object.create(null); S.html = Object.create(null);
          if (!isEtf()) syncLiveMeta(S, S.data);
          attachScoreRows(S.data, S.score);
          S.prefs = prefs && !prefs.__error ? prefs : null; applyPrefs(S.prefs);
          S.pool = pool && !pool.__error ? pool : { items: [], count: 0 }; S.poolSet = new Set((S.pool.items || []).map((x) => x.code));
          const gs = S.data.groups || [], f = (S.data || {}).filters || {};
          if (!S.stockGroup || !gs.some((g) => g.key === S.stockGroup)) S.stockGroup = (gs[0] || {}).key || 'B1';
          if (isPc()) S.group = `pc:${S.pcTab || 'B1'}`;
          else if (!gs.some((g) => g.key === S.group)) S.group = S.stockGroup;
          S.mcap = (P.mcap && typeof P.mcap === 'object') ? normMcap(P.mcap) : normMcap({ min: f.mcap_min, max: f.mcap_max });
          if (!(P.mcap && typeof P.mcap === 'object')) {
            try { const saved = JSON.parse(localStorage.getItem(LS_MCAP) || 'null'); if (saved && (isNum(saved.min) || isNum(saved.max))) S.mcap = normMcap(saved); } catch (e) { /* ignore */ }
          }
          if (!S.simKeepScroll) S.el.vp.scrollTop = 0;
          if (isEtf() && !S.etf) etfCtl.loadEtf();
          if (isPc()) { if (!S.pcMeta) await pcCtl.loadPc(false, !!S.simKeepScroll); else pcCtl.remountPcRows(); }
          renderAll();
          const dt = Math.round(now() - t0);
          S.el.sub.title = `首屏渲染 ${dt} ms · 原始行 ${(S.data.stats || {}).hits || 0} · 分组 ${(S.data.stats || {}).groups || 0}`;
          root.setAttribute('data-paint-ms', String(dt)); root.setAttribute('data-rows', String((S.view || []).length));
        } finally { S.loading = false; }
      };
      S.load = load;
      const armAction = (btnEl, idle, armText, idleCls, run) => {
        const disarm = () => { if (btnEl.isConnected) { btnEl.setAttribute('data-arm', '0'); btnEl.className = idleCls; btnEl.textContent = idle; } S.armReset = null; };
        if (btnEl.getAttribute('data-arm') === '1') { if (S.armTimer) { clearTimeout(S.armTimer); S.armTimer = null; } disarm(); run(); return; }
        if (S.armReset) S.armReset();
        btnEl.setAttribute('data-arm', '1'); btnEl.className = `${idleCls} armed`; btnEl.textContent = armText; S.armReset = disarm;
        if (S.armTimer) clearTimeout(S.armTimer);
        S.armTimer = setTimeout(() => { disarm(); }, ARM_MS);
      };
      const savePrefs = () => {
        if (S.saveTimer) clearTimeout(S.saveTimer);
        S.saveTimer = setTimeout(async () => {
          if (!S.alive) return;
          const sent = prefsPayload(); S.saving = true;
          try {
            await api.post('/api/selection_prefs', sent);
            const back = await api.get('/api/selection_prefs'), a = JSON.stringify(pickPrefs(sent)), b = JSON.stringify(pickPrefs(back));
            setStatus(a === b ? `筛选偏好已保存并回读一致（${hhmmss()}）` : `筛选偏好已保存，但回读与提交不一致 —— 服务端：${b}`, a === b ? 'ok' : 'err');
            showToast('筛选偏好已保存');
          } catch (e) { setStatus('保存筛选偏好失败：' + errText(e), 'err'); showToast('保存筛选偏好失败'); }
          finally { S.saving = false; }
        }, SAVE_DEBOUNCE_MS);
      };
      const writeMa = (patch) => {
        const cur = { ...maOf(S.group), ...patch };
        P.maBy = P.maBy || {}; P.maBy[S.group] = cur;
        if (S.group === 'B1') P.ma = { ...(P.ma || {}), ...cur };
        savePrefs();
      };
      const FBAR_POP_PANELS = new Set(['grade', 'pool', 'mcap', 'kdj', 'ma', 'pin', 'sig']);
      const closeAllPops = (except) => {
        if (except !== 'live' && S.liveMenu && typeof S.closeLiveMenu === 'function') S.closeLiveMenu();
        if (except !== 'period' && S.periodMenu && S.histCtl) S.histCtl.closeMenu();
        if (except !== 'slot' && S.slotsCtl) S.slotsCtl.closeMenu();
        if (except !== 'sort' && S.sortOpen) { S.sortOpen = false; tb.paintSortBar(isEtf() ? COLS_ETF : undefined); }
        if (except !== 'panel' && S.panel) { S.panel = ''; S.html.panels = null; S.html.gradePop = null; pr.paintPanels(); tb.paintFilterBar(); tb.paintTop(); }
      };
      S.closeAllPops = closeAllPops;
      const setPanel = (kind) => {
        const next = (S.panel === kind) ? '' : kind;
        if (next) closeAllPops('panel');
        S.panel = next;
        S.html.panels = null;
        if (S.panel !== 'grade') S.html.gradePop = null;
        pr.paintPanels(); tb.paintFilterBar(); tb.paintTop();
      };
      const poolToggle = async (code, btnEl) => {
        if (S.submitting) return;
        const inPool = S.poolSet.has(code);
        const row = ((S.data || {}).groups || []).flatMap((gg) => gg.rows || []).find((r) => r.code === code) || (S.view || []).find((r) => r.code === code) || null;
        S.submitting = true; if (btnEl) btnEl.disabled = true;
        try {
          if (inPool) await api.post('/api/p/watchlist/remove', { code });
          else await api.post('/api/p/watchlist/add', { kind: 'stock', code, name: row ? row.name : '', group: (S.pool && S.pool.group_id) || '' });
          await loadPool(); S.html = Object.create(null); tb.paintTop(); pr.paintPanels(); repaint();
          setStatus(`${inPool ? '已移出选股池 ' : '已加入选股池 '}${code}（当前 ${S.pool.count || 0} 只）`, 'ok'); showToast(`${inPool ? '已移出 ' : '已加入 '}${code}`);
        } catch (e) {
          if (inPool) setStatus('移出选股池失败：' + errText(e), 'err');
          else setStatus('加入选股池失败：' + errText(e), 'err');
          showToast(inPool ? '移出失败' : '加入失败');
        } finally { S.submitting = false; if (btnEl && btnEl.isConnected) btnEl.disabled = false; }
      };

      etfCtl = createEtfController({ S, api, setStatus, paintTop: tb.paintTop, paintHead: tb.paintHead, paintSortBar: tb.paintSortBar, syncFilterToggle: tb.syncFilterToggle, paintRows, isTradingNow, renderAll, load });
      pcCtl = createPcController({ S, api, setStatus, showToast, dispatchToast, tb, pr, syncActiveGroup, ensureStratScore, computeView, paintRowsAndEmpty });
      const histCtl = createHistoryController({ S, div, mountAnchoredMenu, load });
      S.histCtl = histCtl; S.syncPeriodBtn = histCtl.syncPeriodBtn;
      const liveCtl = createLiveController({ S, api, div, showToast, setStatus, prefsPayload, load, paintStat: tb.paintStat, armAction, loadEtf: etfCtl.loadEtf, loadPc: pcCtl.loadPc });
      Object.assign(S, { openLiveMenu: liveCtl.openLiveMenu, closeLiveMenu: liveCtl.closeLiveMenu, liveRefresh: liveCtl.liveRefresh, liveQuotes: liveCtl.liveQuotes, kickLive: liveCtl.kickLive, syncLiveBtn: liveCtl.syncLiveBtn, onSimClockChange: liveCtl.onSimClockChange });
      const slotsCtl = createSlotsController({ S, api, div, showToast, setStatus, load, armAction, pr, tb });
      S.slotsCtl = slotsCtl; S.syncSlotBtn = slotsCtl.syncSlotBtn;
      const pa = createPanelActions({ S, P, maOf, gfOf, setGf, pr, ...top30Api, savePrefs, writeMa, showToast, repaint, setPanel });

      const switchMode = (rawMode) => {
        const next = (rawMode === 'etf' || rawMode === 'pc') ? rawMode : 'stock';
        if (next === S.mode) return;
        if (S.mode === 'stock' && S.group && !String(S.group).startsWith('pc:')) S.stockGroup = S.group;
        S.mode = next; try { localStorage.setItem(LS_MODE, next); } catch (e) { /* ignore */ }
        if (typeof S.closeLiveMenu === 'function') S.closeLiveMenu();
        if (S.histCtl) S.histCtl.closeMenu();
        if (S.slotsCtl) S.slotsCtl.closeMenu();
        S.html = Object.create(null); S.sort = { key: null, dir: 1 }; S.panel = ''; S.view = [];
        S.el.fbar.textContent = ''; S.el.panels.textContent = ''; S.el.panels.hidden = true;
        if (S.el.gradePop) { S.el.gradePop.textContent = ''; S.el.gradePop.hidden = true; }
        S.el.vp.scrollTop = 0; S.el.note.hidden = true; setStatus('', 'ok');
        if (next === 'etf') { if (!S.etf) etfCtl.loadEtf(); else { syncLiveMeta(S, S.etf); etfCtl.renderAllEtf(); } return; }
        if (next === 'pc') {
          S.group = `pc:${S.pcTab || 'B1'}`; syncActiveGroup();
          if (!S.pcMeta) pcCtl.loadPc(); else { pcCtl.remountPcRows(); pcCtl.renderAllPc(); }
          return;
        }
        const gs = (S.data && S.data.groups) || [];
        S.group = (S.stockGroup && gs.some((g) => g.key === S.stockGroup)) ? S.stockGroup : ((gs[0] || {}).key || 'B1');
        syncActiveGroup();
        if (S.data) { syncLiveMeta(S, S.data); renderAll(); } else load();
      };

      const onScroll = () => {
        if (S.alive && S.kickLive) S.kickLive();
        if (S.raf) return;
        S.raf = (typeof requestAnimationFrame === 'function' ? requestAnimationFrame : ((fn) => setTimeout(fn, 16)))(() => { S.raf = 0; paintRows(); });
      };
      vp.addEventListener('scroll', onScroll, { passive: true });

      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        if (S.sortOpen && !t.closest('.sel-sort-drop')) { S.sortOpen = false; tb.paintSortBar(isEtf() ? COLS_ETF : undefined); }
        const md = t.closest('[data-mode]'); if (md) { ev.stopPropagation(); switchMode(md.getAttribute('data-mode')); return; }
        const vm = t.closest('[data-viewmode]');
        if (vm) {
          ev.stopPropagation();
          const next = vm.getAttribute('data-viewmode') === 'list' ? 'list' : 'card';
          if (next !== S.viewMode) {
            S.viewMode = next; try { localStorage.setItem(LS_VIEW, next); } catch (e) { /* ignore */ }
            S.el.vp.scrollTop = 0; S.html.range = S.html.rowsH = S.html.head = S.html.sortBar = S.html.stat = null;
            renderAll();
          }
          return;
        }
        if (isEtf() && etfCtl.handleEtfClick && etfCtl.handleEtfClick(t)) return;
        if (pcCtl.handlePcClick(t)) return;
        const sh = t.closest('[data-sort]');
        if (sh) {
          const key = sh.getAttribute('data-sort') || '';
          S.sort = !key ? { key: null, dir: 1 } : (S.sort.key === key ? { key, dir: -S.sort.dir } : { key, dir: 1 });
          S.sortOpen = false; S.el.vp.scrollTop = 0;
          if (isEtf()) { tb.paintSortBar(COLS_ETF); tb.paintHead(COLS_ETF); etfCtl.repaintEtf(); }
          else { tb.paintSortBar(); tb.paintHead(); repaint(true); }
          return;
        }
        const gt = t.closest('[data-g]');
        if (gt) {
          const key = gt.getAttribute('data-g');
          if (key && key !== S.group) { Object.assign(S, { group: key, stockGroup: key, panel: '', regimeOpen: false, sortOpen: false, showLpWatch: false, html: Object.create(null) }); syncActiveGroup(); S.el.vp.scrollTop = 0; renderAll(); }
          return;
        }
        const pb = t.closest('[data-pool]');
        if (pb) {
          ev.stopPropagation();
          const code = pb.getAttribute('data-pool'), inPool = S.poolSet.has(code);
          armAction(pb, pb.closest('.sel-pitem') ? '×' : (inPool ? '★' : '☆'), inPool ? '确认移出？' : '确认入池？', `sel-star${inPool ? ' on' : ''}`, () => poolToggle(code, pb));
          return;
        }
        if (histCtl.handlePeriodClick(t) || slotsCtl.handleSlotClick(t) || pa.handleFilterClick(t)) return;
        const act = t.closest('[data-act]');
        if (act) {
          const a = act.getAttribute('data-act');
          if (a === 'refresh') return isEtf() ? etfCtl.loadEtf(true) : (isPc() ? pcCtl.loadPc(true) : load());
          if (a === 'live') return liveCtl.liveRefresh();
          if (a === 'live-menu') { closeAllPops('live'); return liveCtl.openLiveMenu(act); }
          if (a === 'toggle-fbar') {
            S.fbarOpen = !S.fbarOpen;
            if (S.el.fbar) S.el.fbar.classList.toggle('is-collapsed', !S.fbarOpen);
            if (!S.fbarOpen && FBAR_POP_PANELS.has(S.panel)) setPanel('');
            tb.syncFilterToggle(isEtf() ? (S.el.stat ? S.el.stat.querySelectorAll('.sel-atag').length : 0) : activeFilterItems().length);
            if (!isEtf()) tb.paintStat();
            return;
          }
          if (a === 'toggle-regime') { S.regimeOpen = !S.regimeOpen; tb.paintRegimeBanner(); return; }
          if (a === 'toggle-sort') { const nextSort = !S.sortOpen; if (nextSort) closeAllPops('sort'); S.sortOpen = nextSort; tb.paintSortBar(isEtf() ? COLS_ETF : undefined); return; }
        }
        const slot = t.closest('[data-slot]');
        if (slot) {
          api.get('/api/selection_pool?date=' + encodeURIComponent(slot.getAttribute('data-slot'))).then((j) => {
            if (!S.alive || !j) return;
            S.pool = j; S.poolSet = new Set((j.items || []).map((x) => x.code)); S.html = Object.create(null); tb.paintTop(); pr.paintPanels(); repaint(true);
          }).catch((e) => setStatus(`该日快照加载失败：${errText(e)}`, 'err'));
        }
      });

      wrap.addEventListener('input', (ev) => {
        const t = ev.target;
        if (!t || !t.getAttribute) return;
        if (isEtf()) { if (etfCtl.handleEtfInput) etfCtl.handleEtfInput(t); return; }
        if (pcCtl.handlePcInput(t, false)) return;
        pa.handleFilterInput(t);
      });
      wrap.addEventListener('change', (ev) => {
        const t = ev.target;
        if (!t || !t.getAttribute) return;
        if (isEtf()) { if (etfCtl.handleEtfInput) etfCtl.handleEtfInput(t); }
        else if (!pcCtl.handlePcInput(t, true)) pa.handleFilterChange(t);
      });
      wrap.addEventListener('keydown', (ev) => { if (!isEtf()) pa.handleFilterKeydown(ev); });

      S.onResize = () => { if (S.alive) { S.html.range = null; paintRows(); if (S.panel && S.panel !== 'slots' && pr.placeGradePop) pr.placeGradePop(); } };
      S.onDocClick = (ev) => {
        if (!S.alive || root.hidden || !S.panel || S.panel === 'slots') return;
        const t = ev && ev.target;
        if (t && t.closest && (t.closest('[data-filter-pop]') || t.closest('[data-panel]'))) return;
        setPanel('');
      };
      S.onKeydown = (ev) => {
        if (!S.alive || root.hidden || ev.key !== 'Escape') return;
        if (S.liveMenu) liveCtl.closeLiveMenu();
        if (S.periodMenu) histCtl.closeMenu();
        if (S.slotsCtl) S.slotsCtl.closeMenu();
        if (S.sortOpen) { S.sortOpen = false; tb.paintSortBar(isEtf() ? COLS_ETF : undefined); }
        if (S.regimeOpen) { S.regimeOpen = false; tb.paintRegimeBanner(); }
        if (S.panel) setPanel('');
      };
      if (typeof window !== 'undefined' && window.addEventListener) { window.addEventListener('resize', S.onResize); window.addEventListener('keydown', S.onKeydown); }
      if (typeof document !== 'undefined' && document.addEventListener) document.addEventListener('click', S.onDocClick);
      await load();
      if (S.liveTimer) clearInterval(S.liveTimer);
      S.liveTimer = setInterval(() => { if (S.alive && !root.hidden) liveCtl.liveQuotes(); }, LIVE_QUOTE_MS);
      if (S.alive && S.livePhase !== 'post_close_solidified' && !(S.liveApplied && S.liveFrozen)) liveCtl.liveQuotes(true);
    },

    async unmount() {
      const S = this._sel;
      if (!S) return;
      S.alive = false;
      if (S.closeLiveMenu) S.closeLiveMenu();
      if (S.histCtl) S.histCtl.destroy();
      if (S.slotsCtl) S.slotsCtl.destroy();
      if (S.pcDestroy) S.pcDestroy();
      if (S.liveTimer) { clearInterval(S.liveTimer); S.liveTimer = null; }
      if (S.toastTimer) clearTimeout(S.toastTimer);
      if (S.armTimer) clearTimeout(S.armTimer);
      if (S.saveTimer) clearTimeout(S.saveTimer);
      if (S.raf) { (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame : clearTimeout)(S.raf); S.raf = 0; }
      if (typeof window !== 'undefined' && window.removeEventListener) { if (S.onResize) window.removeEventListener('resize', S.onResize); if (S.onKeydown) window.removeEventListener('keydown', S.onKeydown); }
      if (typeof document !== 'undefined' && document.removeEventListener && S.onDocClick) document.removeEventListener('click', S.onDocClick);
      S.html = Object.create(null); S.view = []; S.data = null; this._sel = null;
    },

    async refresh() {
      const S = this._sel;
      if (S && S.alive && !S.loading && !S.saving && !S.submitting) await S.load();
    },

    async onSimClockChange(ev) {
      const S = this._sel;
      if (S && S.alive && S.onSimClockChange) await S.onSimClockChange(ev);
    },
  }],
};
