// 预警页卡片入口（原生 ES module，import 期零 DOM 副作用）。
// 契约：纯预警提醒前端；只读 `/alert/list` & `/alert/decision_points`，写入 `/alert/write` & `/alert/wake_switch`。

import { ensureCss } from './frontend/css.js';
import {
  CARD_SORT_MODES, buildAlertStockPool, computeAlertCounts, distributeIntoColumns,
  filterAndSortGroups, partitionAlertGroups, renderAlertCard, resolveGridColumnCount, tradeDateToYmd,
} from './frontend/cards.js';
import { handleReviewDraftAction, renderRecordsArea, renderReviewDraftsStrip, renderWakeBanner } from './frontend/decision.js';
import { beep, createCardInteractions, defaultFormState, formStateFromPlan, renderFormDrawerContent, submitAlertForm, unlockAudio } from './frontend/form.js';
import { createAlertBannerController, createBannerDetectorState, createCooldownTracker, evaluateAlertBannerEvents } from './frontend/banner.js';
import { btn, div, el } from './frontend/utils.js';

const REFRESH_MS = 15000, FILTER_TABS = [['all', '全部'], ['triggered', '已触发'], ['monitoring', '监控中'], ['muted', '已静默']];
const LS_SORT_KEY = 'v2.alert.cardSort', LS_TODO_GROUPS_KEY = 'v2.alert.todoGroupIds';
const VALID_SORTS = new Set(CARD_SORT_MODES.map((x) => x[0]));

function readLsSort() {
  try {
    const v = typeof localStorage !== 'undefined' && localStorage ? String(localStorage.getItem(LS_SORT_KEY) || '').trim() : '';
    return VALID_SORTS.has(v) ? v : '';
  } catch (e) { return ''; }
}
function writeLsSort(v) {
  try { if (typeof localStorage !== 'undefined' && localStorage && VALID_SORTS.has(v)) localStorage.setItem(LS_SORT_KEY, v); } catch (e) { /* ignore */ }
}
function readLsTodoGroups() {
  try {
    const raw = typeof localStorage !== 'undefined' && localStorage ? localStorage.getItem(LS_TODO_GROUPS_KEY) : null;
    const arr = raw ? JSON.parse(raw) : null;
    return Array.isArray(arr) ? arr.map((x) => String(x || '').trim()).filter(Boolean) : null;
  } catch (e) { return null; }
}
function writeLsTodoGroups(ids) {
  try { if (typeof localStorage !== 'undefined' && localStorage) localStorage.setItem(LS_TODO_GROUPS_KEY, JSON.stringify(ids || [])); } catch (e) { /* ignore */ }
}

export default {
  cards: [{
    id: 'alert.main', title: '预警', slot: 'main', order: 40, refreshEvery: REFRESH_MS,

    async mount(root, ctx) {
      ensureCss(); root.textContent = '';
      const wrap = div('al-card'); root.append(wrap);
      const st = {
        alive: true, data: null, dp: null, dpErr: '', dpOpen: {}, folds: { dp: true, flow: true, todo: true, rvdrafts: true },
        dismissedDrafts: {}, open: {}, focusDp: {}, filter: 'all', sort: readLsSort() || 'urgency', sortSynced: false,
        todoGroupIds: null, groupJustChanged: false, gridCols: 3, flashKey: '', flashTodoCode: '',
        query: '', formOpen: false, editingDpId: '', editingPlan: null,
        lastFlowTs: null, booted: false, loading: false, loadSeq: 0, simPending: false, soundOn: false,
        msg: '', msgErr: false, formMsg: '', formErr: false, form: defaultFormState(),
      };
      const post = (body) => ctx.api.post('/alert/write', body);
      const postOk = async (body, fb = '写入失败') => { const r = await post(body); if (!r || !r.ok) throw new Error((r && r.error) || fb); return r; };
      const isReplayMode = () => Boolean((st.data && st.data.sim_replay) || (() => {
        try { return typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay(); }
        catch (e) { return false; }
      })());

      const cmdEl = div('al-cmd'), cmdTop = div('al-cmd-top'), cmdBar = div('al-cmd-bar'), segWrap = div('al-seg'), sortWrap = div('al-sort'), searchBox = div('al-search-box');
      const searchInp = el('input', 'al-search-inp', null, { type: 'search', id: 'al-search', placeholder: '搜索股名 / 代码 / 防线关键词…', 'aria-label': '搜索预警' });
      const searchClr = el('button', 'al-search-clr', '×', { type: 'button', hidden: true, 'aria-label': '清空搜索' });
      const cmdMeta = el('span', 'al-cmd-meta');
      searchBox.append(searchInp, searchClr); cmdBar.append(segWrap, sortWrap, searchBox, cmdMeta); cmdEl.append(cmdTop, cmdBar);

      const msgEl = div('al-msg', null, { hidden: true }), wakeTopEl = div('al-wake-top', null, { hidden: true });
      const rvDraftsEl = div('al-rv-drafts', null, { hidden: true }), sysSlotEl = div('al-sys-slot', null, { hidden: true });
      const secHeadEl = div('al-sec', '个股预警防线'), gridEl = div('al-grid'), recordsEl = div('al-records');
      const scrimEl = div('al-drawer-scrim', null, { 'aria-hidden': 'true', data: { act: 'form-close' } });
      const drawerEl = div('al-drawer', null, { role: 'dialog', 'aria-modal': 'true', 'aria-label': '预警条件编辑抽屉', 'aria-hidden': 'true' });
      const simBannerEl = div('al-msg', '⏳ 回放模拟预警 · 独立会话存储 · QQ 已隔离', { hidden: true, data: { simReplayBanner: '1' } });
      wrap.append(simBannerEl, cmdEl, msgEl, wakeTopEl, rvDraftsEl, sysSlotEl, secHeadEl, gridEl, recordsEl, scrimEl, drawerEl);

      function renderDrawer() {
        scrimEl.classList.toggle('is-open', st.formOpen); scrimEl.setAttribute('aria-hidden', String(!st.formOpen));
        drawerEl.classList.toggle('is-open', st.formOpen); drawerEl.setAttribute('aria-hidden', String(!st.formOpen));
        if (!st.formOpen) return;
        drawerEl.textContent = ''; drawerEl.append(renderFormDrawerContent(st.data || {}, { st, onTypeChange: renderDrawer }));
      }
      function setDrawer(open, { dpId = '', plan = null, form = null } = {}) {
        Object.assign(st, { formOpen: open, editingDpId: dpId, editingPlan: plan, formMsg: '', formErr: false });
        if (form) st.form = form;
        renderDrawer();
      }
      const openAddDrawer = (code, name, typeOverride) => setDrawer(true, {
        form: { ...defaultFormState(), ...(typeOverride ? { type: typeOverride } : {}), code: code || '', name: name || '' },
      });
      const openEditDrawer = (plan) => plan && setDrawer(true, { dpId: plan.dp_id || '', plan, form: formStateFromPlan(plan) });
      const closeDrawer = () => { if (st.formOpen) setDrawer(false); };
      async function persistSortMode(next, prev) {
        st.sort = next; writeLsSort(next); renderCommandBar(); renderGridAndMeta();
        try {
          await postOk({ action: 'set_card_sort', sort: next }, '保存排序失败');
        } catch (e) {
          st.sort = prev; writeLsSort(prev);
          st.msg = `保存排序失败：${e && e.message ? e.message : e}`; st.msgErr = true;
          renderCommandBar(); renderFeedbackAndBanner(); renderGridAndMeta();
        }
      }
      const resetSortToUrgency = () => {
        if (st.sort !== 'urgency') persistSortMode('urgency', st.sort);
      };
      const { closeCardMenu, openCardMenu, openKlineFor, startPress } = createCardInteractions({
        st, post, render: () => renderAll(false), load, div, openAddFor: openAddDrawer, onResetSort: resetSortToUrgency,
      });

      const detectorState = createBannerDetectorState();
      const cooldownTracker = createCooldownTracker({ storage: typeof sessionStorage !== 'undefined' ? sessionStorage : null });
      let flashTimer = null;
      const clearFlash = () => { if (flashTimer !== null) { clearTimeout(flashTimer); flashTimer = null; } };
      const bannerCtl = createAlertBannerController({
        onLocate: (ev) => {
          clearFlash();
          if (ev.kind === 'todo') {
            const matchCard = ((st.data && st.data.groups) || []).find((g) => g.code && g.code === ev.code);
            if (matchCard) {
              st.filter = 'all'; st.query = ''; st.flashKey = matchCard.key;
              renderCommandBar(); renderGridAndMeta();
              const node = wrap.querySelector && wrap.querySelector(`.wc[data-key="${matchCard.key}"]`);
              if (node && node.scrollIntoView) node.scrollIntoView({ behavior: 'smooth', block: 'center' });
            } else {
              st.folds.todo = true; st.flashTodoCode = ev.code || '';
              renderRecords();
              const sec = recordsEl.querySelector && (recordsEl.querySelector('.al-td.is-locate-flash') || recordsEl.querySelector('.al-todo-fold'));
              if (sec && sec.scrollIntoView) sec.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
          } else {
            const groups = (st.data && st.data.groups) || [];
            const g = groups.find((x) => x.key === ev.groupKey || (ev.code && x.code === ev.code) || (x.plans || []).some((p) => p.dp_id === ev.dpId));
            if (g) {
              st.filter = 'all'; st.query = ''; st.open[g.key] = true;
              if (ev.dpId) st.focusDp[g.key] = ev.dpId;
              st.flashKey = g.key;
              renderCommandBar(); renderGridAndMeta();
              const node = wrap.querySelector && wrap.querySelector(`.wc[data-key="${g.key}"]`);
              if (node && node.scrollIntoView) node.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
          }
          flashTimer = setTimeout(() => { st.flashKey = ''; st.flashTodoCode = ''; if (st.alive) { renderGridAndMeta(); renderRecords(); } }, 3600);
        },
        onOpenKline: (ev) => {
          if (ev && ev.code) openKlineFor(ev.code, ev.name || ev.code);
        },
      });

      function measureCols() {
        const w = (gridEl && gridEl.clientWidth > 0) ? gridEl.clientWidth : (((typeof window !== 'undefined' && Number(window.innerWidth)) || 1240) - 76);
        return resolveGridColumnCount(w);
      }

      let resizeObs = null;
      if (typeof ResizeObserver === 'function') {
        resizeObs = new ResizeObserver(() => {
          if (!st.alive) return;
          const next = measureCols();
          if (next !== st.gridCols) { st.gridCols = next; renderGridAndMeta(); }
        });
        resizeObs.observe(gridEl);
      }

      function renderCommandBar() {
        const d = st.data || {}, c = computeAlertCounts(d, st.dp), kpis = div('al-kpis');
        const right = div('al-ops-right'), chBox = div('al-ch'), ch = d.channels || {};
        cmdTop.textContent = '';
        [
          ['triggered', '已触发', c.triggered, 'is-trig', 'filter', { filter: st.filter === 'triggered' ? 'all' : 'triggered' }],
          ['monitoring', '监控中', c.monitoring, 'is-mon', 'filter', { filter: st.filter === 'monitoring' ? 'all' : 'monitoring' }],
          ['dp', '今日决策点', c.decisionPresent ? c.decisionCount : '—', 'is-dp', 'scroll-dp', {}],
          ['muted', '已静默', c.muted, 'is-mute', 'filter', { filter: st.filter === 'muted' ? 'all' : 'muted' }],
        ].forEach(([key, label, val, cls, act, extra]) => {
          const isSel = key !== 'dp' && st.filter === key;
          const b = el('button', `al-kpi ${cls}${Number(val) > 0 ? ' is-active-cnt' : ''}${isSel ? ' is-selected' : ''}`, null, { type: 'button', data: { ...extra, act } });
          b.append(el('b', '', String(val)), el('span', '', label)); kpis.append(b);
        });
        (isReplayMode() ? [['sound', '声音'], ['page', '页内'], ['auto_pause', '触发暂停']] : [['sound', '声音'], ['page', '页内'], ['qq', 'QQ']]).forEach(([code, label]) => {
          const on = Boolean(ch[code]);
          if (code === 'sound') st.soundOn = on;
          const cb = el('button', 'al-chbtn' + (on ? ' on' : ''), null, { type: 'button', 'aria-pressed': String(on), title: `${label}提醒：${on ? '已开启' : '已关闭'}`, data: { act: 'ch', ch: code } });
          cb.append(el('span', 'al-ch-dot'), document.createTextNode(label + (code === 'sound' ? (on ? ' 开' : ' 关') : (on ? ' ✓' : ''))));
          chBox.append(cb);
        });
        right.append(chBox, btn('收盘确认', '', 'review'), btn('+ 新建预警', 'pri', 'form-open'));
        cmdTop.append(kpis, div('al-spacer'), right);
        segWrap.textContent = '';
        FILTER_TABS.forEach(([code, label]) => segWrap.append(el('button', 'al-seg-btn' + (st.filter === code ? ' active' : ''), label, { type: 'button', data: { act: 'filter', filter: code } })));
        sortWrap.textContent = '';
        sortWrap.append(el('span', 'al-sort-lbl', '排序'));
        CARD_SORT_MODES.forEach(([code, label, tip]) => sortWrap.append(el('button', 'al-sort-btn' + (st.sort === code ? ' active' : ''), label, {
          type: 'button', title: tip, 'aria-pressed': String(st.sort === code), data: { act: 'sort', sort: code },
        })));
        if (searchInp.value !== st.query) searchInp.value = st.query;
        searchClr.hidden = !st.query;
      }

      function makeCardOpts(stockPool, refToday) {
        return {
          st, stockPool, refToday, onOpenMenu: openCardMenu, onStartPress: startPress,
          onFocusDp: (gKey, dpId) => { st.open[gKey] = true; st.focusDp[gKey] = dpId; renderGridAndMeta(); },
          onToggleExpand: (gKey) => { st.open[gKey] = !st.open[gKey]; renderGridAndMeta(); },
          onUpdateExpiry: (dpId, expiryPayload) => runAction('调整有效期失败', async () => {
            const r = await postOk({ action: 'update_expiry', dp_id: dpId, ...(expiryPayload || {}) });
            return r.ttl_days ? `已调整有效期为 ${r.ttl_days} 天${r.expires_at ? `（到期 ${r.expires_at}）` : ''}` : '已设为长期有效';
          }),
        };
      }

      function renderGridAndMeta() {
        const d = st.data || {}, groups = d.groups || [], refToday = tradeDateToYmd(d.trade_date);
        const visibleGroups = filterAndSortGroups(groups, { filter: st.filter, query: st.query, sort: st.sort, refToday });
        const { sysGroups: allSys, stockGroups: allStocks } = partitionAlertGroups(groups);
        const { sysGroups, stockGroups } = partitionAlertGroups(visibleGroups);
        const stockPool = buildAlertStockPool(stockGroups.length ? stockGroups : allStocks), bo = (d.stats && d.stats.by_origin) || {};
        const cardOpts = makeCardOpts(stockPool, refToday);

        cmdMeta.textContent = `个股 ${stockGroups.length} / ${allStocks.length} 只${allSys.length ? ` · 系统 ${sysGroups.length}` : ''}`;
        secHeadEl.textContent = `个股预警防线（${(d.plans || []).filter((p) => p.exit !== 'L1').length} 条 / ${allStocks.length} 只 · 会推送 ${(bo.manual || 0) + (bo.review || 0)}${bo.auto ? ' · 自选池仅落盘 ' + bo.auto : ''}）`;

        sysSlotEl.textContent = '';
        sysSlotEl.hidden = !sysGroups.length;
        sysGroups.forEach((g) => sysSlotEl.append(renderAlertCard(g, cardOpts)));

        st.gridCols = measureCols();
        gridEl.dataset.cols = String(st.gridCols);
        gridEl.textContent = '';
        if (!groups.length) { gridEl.append(div('al-empty', '还没有预警条件。点击右上「+ 新建预警」，或在 K 线图上右键设置预警。')); return; }
        if (!allStocks.length) { gridEl.append(div('al-empty', '当前暂无个股预警卡片（系统级防线已在上方独立通栏置顶）。')); return; }
        if (!stockGroups.length) { gridEl.append(div('al-empty', '当前筛选或搜索条件下没有匹配的个股预警卡片。')); return; }

        const cols = distributeIntoColumns(stockGroups, st.gridCols);
        cols.forEach((colItems, colIdx) => {
          const colEl = div('al-col', null, { data: { col: String(colIdx) } });
          colItems.forEach((g) => colEl.append(renderAlertCard(g, cardOpts)));
          gridEl.append(colEl);
        });
      }

      function renderRecords() {
        recordsEl.textContent = '';
        recordsEl.append(renderRecordsArea(st.data || {}, { st, replay: isReplayMode(), onToggleFold: (key) => { st.folds[key] = !st.folds[key]; renderRecords(); } }));
        if (isReplayMode()) recordsEl.querySelectorAll('.al-dp-on, .al-dpw, [data-act="wake-switch"]').forEach((n) => { n.hidden = true; });
      }

      function renderFeedbackAndBanner() {
        const replay = isReplayMode();
        simBannerEl.hidden = !replay;
        msgEl.hidden = !st.msg; msgEl.className = 'al-msg' + (st.msgErr ? ' err' : ''); msgEl.textContent = st.msg || '';
        const topSw = replay ? null : renderWakeBanner(st.dp);
        wakeTopEl.textContent = ''; wakeTopEl.hidden = !topSw;
        if (topSw) wakeTopEl.append(topSw);
        renderReviewDraftsStrip(rvDraftsEl, st, replay);
      }

      function renderAll(redrawDrawer = true, keepMenu = false) {
        if (!st.alive) return;
        if (!keepMenu) closeCardMenu();
        renderCommandBar(); renderFeedbackAndBanner(); renderGridAndMeta(); renderRecords();
        if (redrawDrawer) renderDrawer();
      }

      async function load(force) {
        if (st.loading && !force) return;
        const mySeq = ++st.loadSeq; st.loading = true;
        try {
          const [d, dp] = await Promise.all([ctx.api.get('/alert/list'), ctx.api.get('/alert/decision_points').catch((e) => ({ ok: false, detail: (e && e.message) || String(e) }))]);
          if (!st.alive || mySeq !== st.loadSeq) return;
          st.dp = dp || null; st.dpErr = (dp && dp.ok === false) ? (dp.detail || dp.error || '接口异常') : '';
          const replay = isReplayMode();
          if (d && !st.sortSynced) {
            if (d.card_sort_saved && d.card_sort && VALID_SORTS.has(d.card_sort)) st.sort = d.card_sort;
            else if (!readLsSort() && d.card_sort && VALID_SORTS.has(d.card_sort)) st.sort = d.card_sort;
            writeLsSort(st.sort);
            st.sortSynced = true;
          }
          if (!replay && d && d.todo && !d.todo.sim_sealed && Array.isArray(d.todo.selected_group_ids)) {
            st.todoGroupIds = d.todo.selected_group_ids.slice();
            writeLsTodoGroups(st.todoGroupIds);
          } else if (st.todoGroupIds === null) {
            st.todoGroupIds = readLsTodoGroups() || [];
          }
          const prev = st.lastFlowTs, flow = (d && d.flow) || [], newest = flow[0] || null;
          st.data = d;
          const bannerEvents = evaluateAlertBannerEvents(d, detectorState, cooldownTracker, {
            replay, groupChanged: st.groupJustChanged, maxBatch: Math.max(1, 15 - bannerCtl.getQueue().length),
          });
          st.groupJustChanged = false;
          if (d && d.channels && d.channels.page === false) bannerCtl.hide();
          else if (bannerEvents.length) bannerCtl.show(bannerEvents);

          const hasStrongSound = bannerEvents.some((e) => e.tier === 'strong')
            || (st.booted && newest && newest.ts !== prev && flow.some((r) => r.ts !== prev && (r.to === 'PUSHED' || r.to === 'WOKEN') && r.origin !== 'auto'));
          if (hasStrongSound && d && (d.channels || {}).sound) beep();
          if (newest) st.lastFlowTs = newest.ts;
          st.booted = true; renderAll(!st.formOpen, !force);
        } catch (e) {
          if (!st.alive || mySeq !== st.loadSeq) return;
          st.msg = '加载失败：' + (e && e.message ? e.message : e); st.msgErr = true; renderFeedbackAndBanner();
        } finally {
          if (mySeq === st.loadSeq) {
            st.loading = false;
            if (st.alive && st.simPending) { st.simPending = false; Promise.resolve().then(() => { if (st.alive) load(false); }); }
          }
        }
      }

      const onSimClockChange = async () => { if (!st.alive) return; if (st.loading) { st.simPending = true; return; } await load(false); };
      searchInp.addEventListener('input', () => { st.query = searchInp.value || ''; searchClr.hidden = !st.query; renderGridAndMeta(); });
      searchClr.addEventListener('click', () => { st.query = ''; searchInp.value = ''; searchClr.hidden = true; renderGridAndMeta(); searchInp.focus(); });
      const onKeyDown = (ev) => { if (ev.key === 'Escape' && st.formOpen) { ev.stopPropagation(); closeDrawer(); } };
      if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') document.addEventListener('keydown', onKeyDown);

      async function runAction(errPrefix, fn) {
        try { const okMsg = await fn(); if (okMsg !== undefined) { st.msg = okMsg; st.msgErr = false; } await load(true); }
        catch (e) { st.msg = `${errPrefix}：${e && e.message ? e.message : e}`; st.msgErr = true; renderFeedbackAndBanner(); }
      }
      const confirmIf = (msg) => typeof window === 'undefined' || typeof window.confirm !== 'function' || window.confirm(msg);

      async function saveTodoGroups(nextIds) {
        const clean = [...new Set((nextIds || []).map((x) => String(x || '').trim()).filter(Boolean))];
        st.todoGroupIds = clean; st.groupJustChanged = true; writeLsTodoGroups(clean);
        renderRecords();
        await runAction('保存自选分组过滤失败', async () => {
          await postOk({ action: 'set_todo_groups', group_ids: clean });
          return undefined;
        });
      }

      const ACTIONS = {
        'form-open': () => { st.msg = ''; st.msgErr = false; openAddDrawer('', ''); },
        'sys-add': () => { st.msg = ''; st.msgErr = false; openAddDrawer('', '', 'INDEX_PCT_BELOW'); },
        'card-add': (e) => { st.msg = ''; st.msgErr = false; openAddDrawer(e.dataset.code || '', e.dataset.name || ''); },
        edit: (e) => openEditDrawer(((st.data && st.data.plans) || []).find((p) => p.dp_id === (e.dataset.dp || ''))),
        'form-close': closeDrawer,
        filter: (e) => { st.filter = e.dataset.filter || 'all'; renderCommandBar(); renderGridAndMeta(); },
        sort: (e) => {
          const next = String(e.dataset.sort || 'urgency');
          if (!VALID_SORTS.has(next) || st.sort === next) return null;
          return persistSortMode(next, st.sort);
        },
        'todo-group': (e) => {
          const gid = String(e.dataset.gid || '').trim();
          if (!gid) return null;
          const cur = new Set(Array.isArray(st.todoGroupIds) ? st.todoGroupIds : []);
          if (cur.has(gid)) cur.delete(gid); else cur.add(gid);
          return saveTodoGroups([...cur]);
        },
        'todo-group-clear': () => saveTodoGroups([]),
        'scroll-dp': () => { st.folds.dp = true; renderRecords(); const b = recordsEl.querySelector('.al-dp'); if (b && b.scrollIntoView) b.scrollIntoView({ behavior: 'smooth', block: 'start' }); },
        badge: (e) => { const id = e.dataset.dp || '', g = ((st.data && st.data.groups) || []).find((x) => (x.plans || []).some((p) => p.dp_id === id)); if (g) { st.open[g.key] = true; st.focusDp[g.key] = id; renderGridAndMeta(); } },
        'wake-switch': async (e) => {
          const on = e.dataset.en === '1';
          if (!on && !confirmIf('关闭后 wake_eval 不再新建会话叫醒夏天（评估照常跑、命中照常落盘、面板照常显示）。确定关闭？')) return;
          await runAction('切换唤醒开关失败', async () => {
            const r = await ctx.api.post('/alert/wake_switch', { enabled: on, by: 'panel' });
            if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
            return `唤醒总开关已${on ? '开启（会叫醒夏天）' : '关闭（不会叫醒夏天）'}（${(r.switch && r.switch.updated_at) || ''}）`;
          });
        },
        review: () => runAction('确认失败', async () => { const r = await postOk({ action: 'review_close' }, '确认失败'), s = r.stats || {}; return `收盘确认（${r.trade_date || ''}）：回踩不破 ${s['回踩不破'] || 0} 条，跌破 ${s['跌破'] || 0} 条，未触及 ${s['未触及'] || 0} 条`; }),
        freeze: (e) => { const on = e.dataset.en === '1'; return runAction('静默切换失败', () => postOk({ action: 'toggle_group', code: e.dataset.code || '', exit: e.dataset.exit || '', enabled: on }).then(() => (on ? '已恢复该卡片预警' : '已静默该卡片预警'))); },
        ch: (e) => { const code = e.dataset.ch, next = !((st.data && st.data.channels && st.data.channels[code]) || false); if (code === 'sound' && next) unlockAudio(); return runAction('通道开关失败', () => postOk({ action: 'channels', channels: { [code]: next } }).then(() => undefined)); },
        toggle: (e) => { const en = e.dataset.en === '1'; return runAction('切换失败', () => postOk({ action: 'toggle', dp_id: e.dataset.dp, enabled: !en }).then(() => (!en ? '已恢复该条预警' : '已静默该条预警'))); },
        remove: (e) => confirmIf('删除这条预警？删除后不再提醒，流水保留。') && runAction('删除失败', async () => { const id = e.dataset.dp || ''; await postOk({ action: 'remove', dp_id: id }, '删除失败'); if (st.editingDpId === id) closeDrawer(); return '已删除：' + id; }),
        add: async () => {
          try { const res = await submitAlertForm({ st, post }); st.msg = res.msg; st.msgErr = false; setDrawer(false); await load(true); }
          catch (e) { st.formMsg = (st.editingDpId ? '保存失败：' : '加入失败：') + (e.message || e); st.formErr = true; renderDrawer(); }
        },
      };

      wrap.addEventListener('click', async (ev) => {
        const actEl = ev.target && ev.target.closest ? ev.target.closest('[data-act]') : null;
        if (!actEl || !wrap.contains(actEl)) return;
        if (ev.stopPropagation) ev.stopPropagation();
        const act = actEl.dataset.act;
        if (act === 'rv-draft-fold' || act === 'rv-draft-ignore' || act === 'rv-draft-add') await handleReviewDraftAction(act, actEl, { st, container: rvDraftsEl, replay: isReplayMode(), runAction, post });
        else if (ACTIONS[act]) await ACTIONS[act](actEl);
      });

      const doUnmount = () => {
        st.alive = false; clearFlash(); closeCardMenu(); bannerCtl.destroy();
        if (resizeObs) { try { resizeObs.disconnect(); } catch (e) { /* ignore */ } resizeObs = null; }
        if (typeof document !== 'undefined' && typeof document.removeEventListener === 'function') document.removeEventListener('keydown', onKeyDown);
        wrap.textContent = '';
      };
      this._al = { load, onSimClockChange, isReplayMode, unmount: doUnmount };
      await load(false);
      return { refresh: () => load(false), onSimClockChange, unmount: doUnmount };
    },

    async onSimClockChange(ev) { if (this._al && typeof this._al.onSimClockChange === 'function') await this._al.onSimClockChange(ev); },
    async unmount() { if (this._al && typeof this._al.unmount === 'function') { this._al.unmount(); this._al = null; } },
  }],
};
