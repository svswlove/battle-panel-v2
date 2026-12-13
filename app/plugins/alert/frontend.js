// 预警页卡片入口（原生 ES module，import 期零 DOM 副作用）。
// 契约：纯预警提醒前端；只读 `/alert/list` & `/alert/decision_points`，
// 写入 `/alert/write` & `/alert/wake_switch`。

import { ensureCss } from './frontend/css.js';
import { buildAlertStockPool, computeAlertCounts, filterAndSortGroups, renderAlertCard } from './frontend/cards.js';
import { handleReviewDraftAction, renderRecordsArea, renderReviewDraftsStrip, renderWakeBanner } from './frontend/decision.js';
import { beep, createCardInteractions, defaultFormState, formStateFromPlan, renderFormDrawerContent, submitAlertForm, unlockAudio } from './frontend/form.js';
import { btn, div, el } from './frontend/utils.js';

const REFRESH_MS = 15000;

export default {
  cards: [{
    id: 'alert.main',
    title: '预警',
    slot: 'main',
    order: 40,
    refreshEvery: REFRESH_MS,

    async mount(root, ctx) {
      ensureCss();
      root.textContent = '';

      const wrap = div('al-card');
      root.append(wrap);

      const st = {
        alive: true,
        data: null,
        dp: null,
        dpErr: '',
        dpOpen: {},
        folds: { dp: true, flow: true, todo: false, rvdrafts: true },
        dismissedDrafts: {},
        open: {},
        focusDp: {},
        filter: 'all',
        query: '',
        formOpen: false,
        editingDpId: '',
        editingPlan: null,
        lastFlowTs: null,
        booted: false, loading: false, loadSeq: 0, simPending: false,
        soundOn: false,
        msg: '',
        msgErr: false,
        formMsg: '',
        formErr: false,
        form: defaultFormState(),
      };

      const post = (body) => ctx.api.post('/alert/write', body);
      const isReplayMode = () => {
        if (st.data && st.data.sim_replay) return true;
        try { return !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay()); }
        catch (e) { return false; }
      };

      // ---- 持久化骨架（防刷新失焦与屏闪）
      const cmdEl = div('al-cmd');
      const cmdTop = div('al-cmd-top');
      const cmdBar = div('al-cmd-bar');
      const segWrap = div('al-seg');
      const searchBox = div('al-search-box');
      const searchInp = document.createElement('input');
      searchInp.type = 'search';
      searchInp.id = 'al-search';
      searchInp.className = 'al-search-inp';
      searchInp.placeholder = '搜索股名 / 代码 / 防线关键词…';
      searchInp.setAttribute('aria-label', '搜索预警');
      const searchClr = document.createElement('button');
      searchClr.type = 'button';
      searchClr.className = 'al-search-clr';
      searchClr.textContent = '×';
      searchClr.hidden = true;
      searchClr.setAttribute('aria-label', '清空搜索');
      searchBox.append(searchInp, searchClr);
      const cmdMeta = el('span', 'al-cmd-meta');
      cmdBar.append(segWrap, searchBox, cmdMeta);
      cmdEl.append(cmdTop, cmdBar);

      const msgEl = div('al-msg'); msgEl.hidden = true;
      const wakeTopEl = div('al-wake-top'); wakeTopEl.hidden = true;
      const rvDraftsEl = div('al-rv-drafts'); rvDraftsEl.hidden = true;
      const secHeadEl = div('al-sec', '个股预警防线');
      const gridEl = div('al-grid');
      const recordsEl = div('al-records');

      const scrimEl = div('al-drawer-scrim');
      scrimEl.dataset.act = 'form-close';
      scrimEl.setAttribute('aria-hidden', 'true');
      const drawerEl = div('al-drawer');
      drawerEl.setAttribute('role', 'dialog');
      drawerEl.setAttribute('aria-modal', 'true');
      drawerEl.setAttribute('aria-label', '预警条件编辑抽屉');
      drawerEl.setAttribute('aria-hidden', 'true');

      const simBannerEl = div('al-msg', '⏳ 回放模拟预警 · 独立会话存储 · QQ 已隔离');
      simBannerEl.dataset.simReplayBanner = '1';
      simBannerEl.hidden = true;
      wrap.append(simBannerEl, cmdEl, msgEl, wakeTopEl, rvDraftsEl, secHeadEl, gridEl, recordsEl, scrimEl, drawerEl);

      function renderDrawer() {
        scrimEl.classList.toggle('is-open', st.formOpen);
        scrimEl.setAttribute('aria-hidden', st.formOpen ? 'false' : 'true');
        drawerEl.classList.toggle('is-open', st.formOpen);
        drawerEl.setAttribute('aria-hidden', st.formOpen ? 'false' : 'true');
        if (!st.formOpen) return;
        drawerEl.textContent = '';
        drawerEl.append(renderFormDrawerContent(st.data || {}, {
          st,
          onTypeChange: () => renderDrawer(),
        }));
      }

      function openAddDrawer(code, name) {
        st.editingDpId = '';
        st.editingPlan = null;
        st.form = {
          ...defaultFormState(),
          code: code || '',
          name: name || '',
        };
        st.formMsg = '';
        st.formErr = false;
        st.formOpen = true;
        renderDrawer();
      }

      function openEditDrawer(plan) {
        if (!plan) return;
        st.editingDpId = plan.dp_id || '';
        st.editingPlan = plan;
        st.form = formStateFromPlan(plan);
        st.formMsg = '';
        st.formErr = false;
        st.formOpen = true;
        renderDrawer();
      }

      function closeDrawer() {
        if (!st.formOpen) return;
        st.formOpen = false;
        st.editingDpId = '';
        st.editingPlan = null;
        st.formMsg = '';
        st.formErr = false;
        renderDrawer();
      }

      const { closeCardMenu, openCardMenu, startPress } = createCardInteractions({
        st,
        post,
        render: () => renderAll(false),
        load,
        div,
        openAddFor: (code, name) => openAddDrawer(code, name),
      });

      function renderCommandBar() {
        const d = st.data || {};
        const counts = computeAlertCounts(d, st.dp);

        cmdTop.textContent = '';
        const kpis = div('al-kpis');
        const mkKpi = (key, label, val, cls, act, extra) => {
          const b = document.createElement('button');
          b.type = 'button';
          const isSel = (key === 'triggered' || key === 'monitoring' || key === 'muted') && st.filter === key;
          b.className = 'al-kpi ' + cls + (Number(val) > 0 ? ' is-active-cnt' : '') + (isSel ? ' is-selected' : '');
          b.dataset.act = act;
          if (extra) Object.entries(extra).forEach(([k, v]) => { b.dataset[k] = String(v); });
          b.append(el('b', '', String(val)), el('span', '', label));
          return b;
        };
        kpis.append(
          mkKpi('triggered', '已触发', counts.triggered, 'is-trig', 'filter', { filter: st.filter === 'triggered' ? 'all' : 'triggered' }),
          mkKpi('monitoring', '监控中', counts.monitoring, 'is-mon', 'filter', { filter: st.filter === 'monitoring' ? 'all' : 'monitoring' }),
          mkKpi('dp', '今日决策点', counts.decisionPresent ? counts.decisionCount : '—', 'is-dp', 'scroll-dp'),
          mkKpi('muted', '已静默', counts.muted, 'is-mute', 'filter', { filter: st.filter === 'muted' ? 'all' : 'muted' })
        );
        cmdTop.append(kpis, div('al-spacer'));

        const right = div('al-ops-right');
        const chBox = div('al-ch');
        const ch = d.channels || {};
        const replay = isReplayMode();
        const chList = replay
          ? [['sound', '声音'], ['page', '页内'], ['auto_pause', '触发暂停']]
          : [['sound', '声音'], ['page', '页内'], ['qq', 'QQ']];
        chList.forEach(([code, label]) => {
          const on = Boolean(ch[code]);
          if (code === 'sound') st.soundOn = on;
          const cb = document.createElement('button');
          cb.type = 'button';
          cb.className = 'al-chbtn' + (on ? ' on' : '');
          cb.dataset.act = 'ch';
          cb.dataset.ch = code;
          cb.setAttribute('aria-pressed', on ? 'true' : 'false');
          cb.title = label + '提醒：' + (on ? '已开启' : '已关闭');
          cb.append(el('span', 'al-ch-dot'), document.createTextNode(label + (code === 'sound' ? (on ? ' 开' : ' 关') : (on ? ' ✓' : ''))));
          chBox.append(cb);
        });
        right.append(chBox, btn('收盘确认', '', 'review'), btn('+ 新建预警', 'pri', 'form-open'));
        cmdTop.append(right);

        segWrap.textContent = '';
        [
          ['all', '全部'],
          ['triggered', '已触发'],
          ['monitoring', '监控中'],
          ['muted', '已静默'],
        ].forEach(([code, label]) => {
          const sb = document.createElement('button');
          sb.type = 'button';
          sb.className = 'al-seg-btn' + (st.filter === code ? ' active' : '');
          sb.dataset.act = 'filter';
          sb.dataset.filter = code;
          sb.textContent = label;
          segWrap.append(sb);
        });

        if (searchInp.value !== st.query) searchInp.value = st.query;
        searchClr.hidden = !st.query;
      }

      function renderGridAndMeta() {
        const d = st.data || {};
        const groups = d.groups || [];
        const visibleGroups = filterAndSortGroups(groups, { filter: st.filter, query: st.query });
        const stockPool = buildAlertStockPool(visibleGroups.length ? visibleGroups : groups);
        const stats = d.stats || {};
        const bo = stats.by_origin || {};
        const pushN = (bo.manual || 0) + (bo.review || 0);

        cmdMeta.textContent = '显示 ' + visibleGroups.length + ' / ' + groups.length + ' 只';
        secHeadEl.textContent = '个股预警防线（' + (d.plans || []).length + ' 条 / ' + groups.length + ' 只'
          + ' · 会推送 ' + pushN + (bo.auto ? ' · 自选池仅落盘 ' + bo.auto : '') + '）';

        gridEl.textContent = '';
        if (!groups.length) {
          gridEl.append(div('al-empty', '还没有预警条件。点击右上「+ 新建预警」，或在 K 线图上右键设置预警。'));
          return;
        }
        if (!visibleGroups.length) {
          gridEl.append(div('al-empty', '当前筛选或搜索条件下没有匹配的预警卡片。'));
          return;
        }
        visibleGroups.forEach((g) => {
          gridEl.append(renderAlertCard(g, {
            st,
            stockPool,
            onOpenMenu: openCardMenu,
            onStartPress: startPress,
            onFocusDp: (gKey, dpId) => {
              st.open[gKey] = true;
              st.focusDp[gKey] = dpId;
              renderGridAndMeta();
            },
            onToggleExpand: (gKey) => {
              st.open[gKey] = !st.open[gKey];
              renderGridAndMeta();
            },
            onUpdateExpiry: (dpId, expiryPayload) => {
              runAction('调整有效期失败', async () => {
                const body = { action: 'update_expiry', dp_id: dpId, ...(expiryPayload || {}) };
                const r = await post(body);
                if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
                return r.ttl_days
                  ? ('已调整有效期为 ' + r.ttl_days + ' 天' + (r.expires_at ? '（到期 ' + r.expires_at + '）' : ''))
                  : '已设为长期有效';
              });
            },
          }));
        });
      }

      function renderRecords() {
        recordsEl.textContent = '';
        recordsEl.append(renderRecordsArea(st.data || {}, {
          st,
          onToggleFold: (key) => {
            st.folds[key] = !st.folds[key];
            renderRecords();
          },
        }));
        if (isReplayMode()) {
          recordsEl.querySelectorAll('.al-dp-on, .al-dpw, [data-act="wake-switch"]').forEach((n) => { n.hidden = true; });
        }
      }

      function renderFeedbackAndBanner() {
        const replay = isReplayMode();
        simBannerEl.hidden = !replay;
        if (st.msg) {
          msgEl.hidden = false;
          msgEl.className = 'al-msg' + (st.msgErr ? ' err' : '');
          msgEl.textContent = st.msg;
        } else {
          msgEl.hidden = true;
          msgEl.textContent = '';
        }
        const topSw = replay ? null : renderWakeBanner(st.dp);
        wakeTopEl.textContent = '';
        if (topSw) {
          wakeTopEl.hidden = false;
          wakeTopEl.append(topSw);
        } else {
          wakeTopEl.hidden = true;
        }
        renderReviewDraftsStrip(rvDraftsEl, st, replay);
      }

      function renderAll(redrawDrawer = true, keepMenu = false) {
        if (!st.alive) return;
        if (!keepMenu) closeCardMenu();
        renderCommandBar();
        renderFeedbackAndBanner();
        renderGridAndMeta();
        renderRecords();
        if (redrawDrawer) renderDrawer();
      }

      async function load(force) {
        if (st.loading && !force) return;
        const mySeq = ++st.loadSeq;
        st.loading = true;
        try {
          const [d, dp] = await Promise.all([
            ctx.api.get('/alert/list'),
            ctx.api.get('/alert/decision_points').catch((e) => ({ ok: false, detail: (e && e.message) || String(e) })),
          ]);
          if (!st.alive || mySeq !== st.loadSeq) return;
          st.dp = dp || null;
          st.dpErr = (dp && dp.ok === false) ? (dp.detail || dp.error || '接口异常') : '';
          const prev = st.lastFlowTs;
          st.data = d;
          const flow = (d && d.flow) || [];
          const newest = flow.length ? flow[0] : null;
          if (st.booted && newest && newest.ts !== prev) {
            const hits = flow.filter((r) => r.ts !== prev
              && (r.to === 'PUSHED' || r.to === 'WOKEN')
              && r.origin !== 'auto');
            if (hits.length && (d.channels || {}).sound) beep();
          }
          if (newest) st.lastFlowTs = newest.ts;
          st.booted = true;
          // 后台轮询期间若抽屉正打开输入中不重置抽屉，且保留已展开菜单
          renderAll(!st.formOpen, !force);
        } catch (e) {
          if (!st.alive || mySeq !== st.loadSeq) return;
          st.msg = '加载失败：' + (e && e.message ? e.message : e);
          st.msgErr = true;
          renderFeedbackAndBanner();
        } finally {
          if (mySeq === st.loadSeq) {
            st.loading = false;
            if (st.alive && st.simPending) { st.simPending = false; Promise.resolve().then(() => { if (st.alive) load(false); }); }
          }
        }
      }

      const onSimClockChange = async () => {
        if (!st.alive) return;
        if (st.loading) { st.simPending = true; return; }
        await load(false);
      };

      searchInp.addEventListener('input', () => {
        st.query = searchInp.value || '';
        searchClr.hidden = !st.query;
        renderGridAndMeta();
      });
      searchClr.addEventListener('click', () => {
        st.query = '';
        searchInp.value = '';
        searchClr.hidden = true;
        renderGridAndMeta();
        searchInp.focus();
      });

      const onKeyDown = (ev) => {
        if (ev.key === 'Escape' && st.formOpen) {
          ev.stopPropagation();
          closeDrawer();
        }
      };
      if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
        document.addEventListener('keydown', onKeyDown);
      }

      async function runAction(errPrefix, fn) {
        try {
          const okMsg = await fn();
          if (okMsg !== undefined) {
            st.msg = okMsg;
            st.msgErr = false;
          }
          await load(true);
        } catch (e) {
          st.msg = errPrefix + '：' + (e && e.message ? e.message : e);
          st.msgErr = true;
          renderFeedbackAndBanner();
        }
      }

      wrap.addEventListener('click', async (ev) => {
        const t = ev.target;
        const actEl = t && t.closest ? t.closest('[data-act]') : null;
        if (!actEl || !wrap.contains(actEl)) return;
        if (ev.stopPropagation) ev.stopPropagation();
        const act = actEl.dataset.act;

        if (act === 'form-open') {
          st.msg = '';
          st.msgErr = false;
          openAddDrawer('', '');
          return;
        }
        if (act === 'card-add') {
          st.msg = '';
          st.msgErr = false;
          openAddDrawer(actEl.dataset.code || '', actEl.dataset.name || '');
          return;
        }
        if (act === 'edit') {
          const dpId = actEl.dataset.dp || '';
          const plan = ((st.data && st.data.plans) || []).find((p) => p.dp_id === dpId);
          if (plan) openEditDrawer(plan);
          return;
        }
        if (act === 'form-close') {
          closeDrawer();
          return;
        }
        if (act === 'filter') {
          st.filter = actEl.dataset.filter || 'all';
          renderCommandBar();
          renderGridAndMeta();
          return;
        }
        if (act === 'scroll-dp') {
          st.folds.dp = true;
          renderRecords();
          const dpBox = recordsEl.querySelector('.al-dp');
          if (dpBox && typeof dpBox.scrollIntoView === 'function') {
            dpBox.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
          return;
        }
        if (act === 'badge') {
          const dpId = actEl.dataset.dp || '';
          const g = ((st.data && st.data.groups) || []).find((x) => (x.plans || []).some((p) => p.dp_id === dpId));
          if (g) {
            st.open[g.key] = true;
            st.focusDp[g.key] = dpId;
            renderGridAndMeta();
          }
          return;
        }
        if (act === 'wake-switch') {
          const on = actEl.dataset.en === '1';
          if (!on && typeof window !== 'undefined' && typeof window.confirm === 'function'
              && !window.confirm('关闭后 wake_eval 不再新建会话叫醒夏天（评估照常跑、命中照常落盘、面板照常显示）。确定关闭？')) {
            return;
          }
          await runAction('切换唤醒开关失败', async () => {
            const r = await ctx.api.post('/alert/wake_switch', { enabled: on, by: 'panel' });
            if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
            return '唤醒总开关已' + (on ? '开启（会叫醒夏天）' : '关闭（不会叫醒夏天）')
              + '（' + ((r.switch && r.switch.updated_at) || '') + '）';
          });
          return;
        }
        if (act === 'rv-draft-fold' || act === 'rv-draft-ignore' || act === 'rv-draft-add') {
          await handleReviewDraftAction(act, actEl, { st, container: rvDraftsEl, replay: isReplayMode(), runAction, post });
          return;
        }
        if (act === 'review') {
          await runAction('确认失败', async () => {
            const r = await post({ action: 'review_close' });
            if (!r || !r.ok) throw new Error((r && r.error) || '确认失败');
            const s = r.stats || {};
            return '收盘确认（' + (r.trade_date || '') + '）：回踩不破 ' + (s['回踩不破'] || 0)
              + ' 条，跌破 ' + (s['跌破'] || 0) + ' 条，未触及 ' + (s['未触及'] || 0) + ' 条';
          });
          return;
        }
        if (act === 'freeze') {
          const on = actEl.dataset.en === '1';
          await runAction('静默切换失败', async () => {
            const r = await post({
              action: 'toggle_group',
              code: actEl.dataset.code || '',
              exit: actEl.dataset.exit || '',
              enabled: on,
            });
            if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
            return on ? '已恢复该卡片预警' : '已静默该卡片预警';
          });
          return;
        }
        if (act === 'ch') {
          const code = actEl.dataset.ch;
          const cur = { ...((st.data && st.data.channels) || {}) };
          cur[code] = !cur[code];
          if (code === 'sound' && cur.sound) unlockAudio();
          await runAction('通道开关失败', async () => {
            const r = await post({ action: 'channels', channels: { [code]: cur[code] } });
            if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
          });
          return;
        }
        if (act === 'toggle') {
          const en = actEl.dataset.en === '1';
          await runAction('切换失败', async () => {
            const r = await post({ action: 'toggle', dp_id: actEl.dataset.dp, enabled: !en });
            if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
            return !en ? '已恢复该条预警' : '已静默该条预警';
          });
          return;
        }
        if (act === 'remove') {
          const dpId = actEl.dataset.dp || '';
          if (typeof window !== 'undefined' && typeof window.confirm === 'function'
              && !window.confirm('删除这条预警？删除后不再提醒，流水保留。')) {
            return;
          }
          await runAction('删除失败', async () => {
            const r = await post({ action: 'remove', dp_id: dpId });
            if (!r || !r.ok) throw new Error((r && r.error) || '删除失败');
            if (st.editingDpId === dpId) closeDrawer();
            return '已删除：' + dpId;
          });
          return;
        }
        if (act === 'add') {
          try {
            const res = await submitAlertForm({ st, post });
            st.msg = res.msg;
            st.msgErr = false;
            st.formOpen = false;
            st.editingDpId = '';
            st.editingPlan = null;
            st.formMsg = '';
            st.formErr = false;
            renderDrawer();
            await load(true);
          } catch (e) {
            st.formMsg = (st.editingDpId ? '保存失败：' : '加入失败：') + (e.message || e);
            st.formErr = true;
            renderDrawer();
          }
        }
      });

      const doUnmount = () => {
        st.alive = false;
        closeCardMenu();
        if (typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
          document.removeEventListener('keydown', onKeyDown);
        }
        wrap.textContent = '';
      };
      this._al = { load, onSimClockChange, isReplayMode, unmount: doUnmount };
      await load(false);
      return {
        refresh: () => load(false),
        onSimClockChange,
        unmount: doUnmount,
      };
    },

    async onSimClockChange(ev) {
      if (this._al && typeof this._al.onSimClockChange === 'function') {
        await this._al.onSimClockChange(ev);
      }
    },

    async unmount() {
      if (this._al && typeof this._al.unmount === 'function') {
        this._al.unmount();
        this._al = null;
      }
    },
  }],
};
