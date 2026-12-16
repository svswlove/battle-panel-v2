// ths_sync 扩展插件前端入口：向自选池无侵入挂载状态胶囊、分组微标与自动同步调度（禁用插件即自动隐身）
import { errText } from '/web/shared/format.js';
import { ensureStyle } from './frontend/css.js';
import { openSyncModal } from './frontend/modal.js';

const VISIBILITY_COOLDOWN_MS = 120000;

export function attachWatchlist({ api, mountBefore, getGroup, getGroupBars, reload, emit }) {
  ensureStyle();
  const state = {
    alive: true,
    status: null,
    syncing: false,
    syncingGids: new Set(),
    justDoneGids: new Set(),
    doneTimer: null,
    dirtyGroups: new Set(),
    debounceTimer: null,
    countdownTimer: null,
    debounceLeft: 0,
    pollTimer: null,
    lastSyncMs: 0,
  };

  const bar = document.createElement('div');
  bar.className = 'ths-bar';
  const pill = document.createElement('button');
  pill.type = 'button';
  pill.className = 'ths-pill';
  pill.title = '打开同花顺同步中心（浏览器扫码登录 / 勾选自动同步分组）';
  const syncBtn = document.createElement('button');
  syncBtn.type = 'button';
  syncBtn.className = 'ths-sync-now';
  syncBtn.textContent = '↻';
  syncBtn.title = '立即与同花顺手动同步已勾选分组';
  bar.append(pill, syncBtn);
  if (mountBefore && mountBefore.parentNode) mountBefore.parentNode.insertBefore(bar, mountBefore);

  const cfgOf = () => (state.status && state.status.config) || { auto_sync: false, debounce_s: 15, poll_min: 5, groups: {}, daily_selection: { enabled: false, keep_count: 3 }, holdings_pull: { enabled: false } };
  const latestMmddId = () => (state.status && state.status.latest_mmdd && state.status.latest_mmdd.id) || '';
  const hasAnyEnabled = () => {
    const c = cfgOf();
    return Object.values(c.groups || {}).some((g) => g && g.enabled)
      || !!(c.daily_selection && c.daily_selection.enabled)
      || !!(c.holdings_pull && c.holdings_pull.enabled);
  };

  const paintGroupMarks = () => {
    const bars = (getGroupBars ? getGroupBars() : []).filter(Boolean);
    if (!bars.length) return;
    const d = state.status || {};
    const c = cfgOf();
    const gmap = c.groups || {};
    const pendMap = d.pending_confirm || {};
    const hpOn = !!(c.holdings_pull && c.holdings_pull.enabled);
    const dsOn = !!(c.daily_selection && c.daily_selection.enabled);
    const latMm = latestMmddId();
    const allCls = ['is-ths-two-way', 'is-ths-push', 'is-ths-pull', 'is-ths-pending', 'is-ths-syncing', 'is-ths-confirm', 'is-ths-done'];

    for (const gbar of bars) gbar.querySelectorAll('.wl-group[data-gid]').forEach((el) => {
      el.querySelectorAll('.ths-gdot').forEach((n) => n.remove());
      el.classList.remove(...allCls);
      const gid = el.dataset.gid;
      let modeCls = '';
      let tip = '';
      if (gid === 'stock_holdings' && hpOn) { modeCls = 'is-ths-pull'; tip = '同花顺持仓只读拉取（单向）'; }
      else if (dsOn && latMm && gid === latMm) { modeCls = 'is-ths-push'; tip = '每日选股最新一期：滚动推到同花顺'; }
      else if (gmap[gid] && gmap[gid].enabled) {
        const m = gmap[gid].mode || 'two_way';
        modeCls = m === 'push_only' ? 'is-ths-push' : (m === 'pull_only' ? 'is-ths-pull' : 'is-ths-two-way');
        tip = m === 'push_only' ? '同花顺单向推出中' : (m === 'pull_only' ? '同花顺单向拉取中' : '与同花顺双向同步中');
      }
      const isConfirm = !!pendMap[gid];
      const isSyncing = state.syncing && (state.syncingGids.size === 0 ? !!modeCls : state.syncingGids.has(gid));
      const isPending = state.debounceLeft > 0 && state.dirtyGroups.has(gid);
      const isDone = state.justDoneGids.has(gid);

      if (modeCls || isConfirm || isSyncing) {
        if (modeCls) el.classList.add(modeCls);
        if (isPending) el.classList.add('is-ths-pending');
        if (isConfirm) el.classList.add('is-ths-confirm');
        if (isSyncing) el.classList.add('is-ths-syncing');
        if (isDone) el.classList.add('is-ths-done');
        const dot = document.createElement('i');
        dot.className = 'ths-gdot';
        dot.setAttribute('aria-hidden', 'true');
        dot.title = isConfirm ? '同花顺同步待确认（防误删保护）' : (isSyncing ? '正在与同花顺同步…' : (isPending ? '有变动等待自动推送…' : tip));
        el.prepend(dot);
      }
    });
  };

  const paintPill = () => {
    const d = state.status || {};
    const c = cfgOf();
    const pendN = Object.keys(d.pending_confirm || {}).length;
    pill.className = 'ths-pill';
    let text = '同步';
    if (state.syncing) {
      pill.classList.add('is-busy', 'is-ok');
      text = '同步中';
    } else if (pendN > 0) {
      pill.classList.add('is-danger');
      text = '待确认(' + pendN + ')';
    } else if (d.auth_expired) {
      pill.classList.add('is-warn');
      text = '重登';
    } else if (state.debounceLeft > 0) {
      pill.classList.add('is-ok');
      text = '待推 ' + state.debounceLeft + 's';
    } else if (d.logged_in) {
      pill.classList.add('is-ok');
      text = c.auto_sync ? '自动同步' : '已连同花顺';
    }
    pill.innerHTML = '<i class="ths-dot" aria-hidden="true"></i><span>' + text + '</span>';
    syncBtn.disabled = state.syncing || !d.logged_in;
    paintGroupMarks();
  };

  const clearDebounce = () => {
    if (state.debounceTimer) { clearTimeout(state.debounceTimer); state.debounceTimer = null; }
    if (state.countdownTimer) { clearInterval(state.countdownTimer); state.countdownTimer = null; }
    state.debounceLeft = 0;
  };

  const clearPoll = () => { if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; } };

  const runSync = async (opts = {}) => {
    if (!state.alive || state.syncing) return;
    if (!state.status || !state.status.logged_in) {
      if (opts.manual) openModal();
      return;
    }
    if (!opts.group && !hasAnyEnabled()) {
      if (opts.manual) openModal();
      return;
    }
    clearDebounce();
    state.dirtyGroups.clear();
    state.syncing = true;
    state.syncingGids = new Set(opts.group ? [opts.group] : []);
    paintPill();
    try {
      const payload = {};
      if (opts.group) payload.group = opts.group;
      if (opts.direction) payload.direction = opts.direction;
      const res = await api.post('/api/p/ths_sync/sync', payload);
      state.lastSyncMs = Date.now();
      state.status = Object.assign({}, state.status || {}, {
        pending_confirm: res.pending_confirm || {},
        last_sync_at: res.last_sync_at || '',
        auth_expired: false,
      });
      if (state.doneTimer) clearTimeout(state.doneTimer);
      state.justDoneGids = new Set((res.details || []).filter((x) => x.status === 'ok' && x.gid).map((x) => x.gid));
      state.doneTimer = setTimeout(() => { state.justDoneGids.clear(); if (state.alive) paintGroupMarks(); }, 1200);
      if (res.panel_changed && reload) await reload();
      const changedMsg = (res.details || []).filter((x) => (x.panel_add && x.panel_add.length) || (x.panel_remove && x.panel_remove.length))
        .map((x) => '「' + x.name + '」+' + (x.panel_add || []).length + '/-' + (x.panel_remove || []).length).join(' ');
      const delMsg = (res.deleted_mmdd && res.deleted_mmdd.length) ? ' · 清理过期 ' + res.deleted_mmdd.join('/') : '';
      if ((changedMsg || delMsg) && emit) emit('panel:toast', { message: '☁️ 同步：' + (changedMsg || '完成') + delMsg, tone: 'ok' });
      else if (opts.manual && emit) emit('panel:toast', { message: '☁️ 同花顺同步完成', tone: 'ok' });
    } catch (e) {
      const msg = errText(e);
      if (msg.includes('401') || msg.includes('登录') || msg.includes('过期') || msg.includes('失效')) {
        if (state.status) { state.status.logged_in = false; state.status.auth_expired = true; }
      }
      if (opts.manual && emit) emit('panel:toast', { message: '同花顺同步失败：' + msg, tone: 'err' });
    } finally {
      state.syncing = false;
      state.syncingGids.clear();
      if (state.alive) paintPill();
    }
  };

  const resetPollTimer = () => {
    clearPoll();
    const c = cfgOf();
    const mins = Number(c.poll_min) || 0;
    if (!c.auto_sync || !state.status || !state.status.logged_in || !hasAnyEnabled() || mins <= 0) return;
    state.pollTimer = setInterval(() => {
      if (!state.alive || document.visibilityState !== 'visible' || state.syncing) return;
      runSync({ manual: false });
    }, mins * 60000);
  };

  const scheduleDebouncedPush = (gid) => {
    const c = cfgOf();
    if (!c.auto_sync || !state.status || !state.status.logged_in) return;
    const isLatestMmdd = !!(c.daily_selection && c.daily_selection.enabled && latestMmddId() === gid);
    const gcfg = (c.groups || {})[gid];
    if (!isLatestMmdd && (!gcfg || !gcfg.enabled || gcfg.mode === 'pull_only')) return;
    state.dirtyGroups.add(gid);
    clearDebounce();
    const waitS = Math.max(5, Number(c.debounce_s) || 15);
    state.debounceLeft = waitS;
    paintPill();
    state.countdownTimer = setInterval(() => {
      state.debounceLeft = Math.max(0, state.debounceLeft - 1);
      paintPill();
    }, 1000);
    state.debounceTimer = setTimeout(() => {
      clearDebounce();
      if (state.alive) runSync({ manual: false });
    }, waitS * 1000);
  };

  const openModal = () => openSyncModal({
    api,
    curGroup: getGroup ? getGroup() : null,
    status: state.status,
    emit,
    reload,
    onStateChange: (next) => {
      state.status = next;
      paintPill();
      resetPollTimer();
    },
  });

  pill.addEventListener('click', openModal);
  syncBtn.addEventListener('click', () => {
    if (state.dirtyGroups.size > 0 || hasAnyEnabled()) runSync({ manual: true });
    else openModal();
  });

  const onWlChanged = (ev) => {
    const d = (ev && ev.detail) || {};
    if (d.group) scheduleDebouncedPush(d.group);
    if (d.from_group) scheduleDebouncedPush(d.from_group);
  };
  const onWlRendered = () => paintGroupMarks();
  const onVisChange = () => {
    if (document.visibilityState !== 'visible' || !state.alive) return;
    const c = cfgOf();
    if (c.auto_sync && state.status && state.status.logged_in && hasAnyEnabled() && (Date.now() - state.lastSyncMs) >= VISIBILITY_COOLDOWN_MS) {
      runSync({ manual: false });
    }
  };

  const quickPatchConfig = async (patch, okMsg) => {
    try {
      const res = await api.post('/api/p/ths_sync/config', patch);
      if (state.status && res && res.config) {
        state.status.config = res.config;
        for (const g of state.status.panel_groups || []) {
          const gc = (res.config.groups || {})[g.id] || {};
          g.enabled = !!gc.enabled;
          g.mode = gc.mode || 'two_way';
        }
        paintPill();
        resetPollTimer();
      }
      if (okMsg && emit) emit('panel:toast', { message: okMsg, tone: 'ok' });
    } catch (e) {
      if (emit) emit('panel:toast', { message: '更新同步设置失败：' + errText(e), tone: 'err' });
    }
  };

  const quickLocalPush = async (group) => {
    try {
      const res = await api.post('/api/p/ths_sync/local_push', { group: group.id, target_name: group.name, strategy: 'replace' });
      if (emit) emit('panel:toast', { message: '💻 已直写 ' + (res.pushed || 0) + ' 只到远航版「' + res.group_name + '」', tone: res.happ_running ? 'warn' : 'ok' });
    } catch (e) {
      if (emit) emit('panel:toast', { message: '本地写入失败：' + errText(e), tone: 'err' });
    }
  };

  const onGroupMenu = (ev) => {
    const det = ev && ev.detail;
    if (!det || !det.group || typeof det.pushItem !== 'function') return;
    const g = det.group;
    if (g.kind === 'sector') return;
    const d = state.status || {};
    const c = cfgOf();
    const logged = !!d.logged_in;
    det.pushItem({ heading: '☁️ 同花顺同步' });

    if (det.isMmdd) {
      const ds = c.daily_selection || { enabled: false, keep_count: 3 };
      det.pushItem({
        label: ds.enabled ? '📅 关闭每日选股滚动同步' : '📅 开启每日选股滚动同步',
        sub: ds.enabled ? ('保留' + (ds.keep_count > 0 ? ds.keep_count + '期' : '全部')) : '仅推最新一期',
        onClick: () => quickPatchConfig({ daily_selection: { enabled: !ds.enabled } }, ds.enabled ? '已关闭每日选股滚动同步' : '已开启每日选股滚动同步（自动推最新一期）'),
      });
      det.pushItem({
        label: '↻ 立即推送本期到同花顺',
        sub: logged ? g.name : '需先登录',
        onClick: () => (logged ? runSync({ manual: true, group: g.id, direction: 'push' }) : openModal()),
      });
    } else if (g.id === 'stock_holdings') {
      const hp = c.holdings_pull || { enabled: false };
      det.pushItem({
        label: hp.enabled ? '🛡️ 关闭同花顺持仓只读拉取' : '🛡️ 开启同花顺持仓只读拉取',
        sub: '仅单向拉回',
        onClick: () => quickPatchConfig({ holdings_pull: { enabled: !hp.enabled } }, hp.enabled ? '已关闭持仓只读拉取' : '已开启持仓只读拉取（单向不改同花顺）'),
      });
      det.pushItem({
        label: '↻ 立即拉取同花顺持仓',
        sub: logged ? '只读' : '需先登录',
        onClick: () => (logged ? runSync({ manual: true, group: g.id, direction: 'pull' }) : openModal()),
      });
    } else {
      const gc = (c.groups || {})[g.id] || { enabled: false, mode: 'two_way' };
      const isOn = !!gc.enabled;
      const curMode = gc.mode || 'two_way';
      det.pushItem({
        label: isOn ? '✓ 已在同步清单（点击移出）' : '＋ 加入同花顺同步清单',
        onClick: () => quickPatchConfig({ groups: { [g.id]: { enabled: !isOn } } }, isOn ? '已将「' + g.name + '」移出同步清单' : '已将「' + g.name + '」加入同花顺同步'),
      });
      if (isOn) {
        det.pushItem({
          pills: [
            { label: '双向', active: curMode === 'two_way', onClick: () => quickPatchConfig({ groups: { [g.id]: { mode: 'two_way' } } }, '「' + g.name + '」已改为双向同步') },
            { label: '仅推出', active: curMode === 'push_only', onClick: () => quickPatchConfig({ groups: { [g.id]: { mode: 'push_only' } } }, '「' + g.name + '」已改为仅推到同花顺') },
            { label: '仅拉回', active: curMode === 'pull_only', onClick: () => quickPatchConfig({ groups: { [g.id]: { mode: 'pull_only' } } }, '「' + g.name + '」已改为仅从同花顺拉回') },
          ],
        });
      }
      det.pushItem({
        label: '↻ 立即手动同步此分组',
        sub: logged ? (curMode === 'push_only' ? '推送' : (curMode === 'pull_only' ? '拉取' : '双向')) : '需先登录',
        onClick: () => (logged ? runSync({ manual: true, group: g.id }) : openModal()),
      });
    }

    if (d.local_ths_available && g.id !== 'stock_holdings') {
      det.pushItem({ label: '💻 直写本机远航版', sub: d.local_ths_user || '', onClick: () => quickLocalPush(g) });
    }
    det.pushItem({ label: '⚙️ 打开同步中心…', onClick: openModal });
  };

  document.addEventListener('panel:watchlist-changed', onWlChanged);
  document.addEventListener('panel:watchlist-rendered', onWlRendered);
  document.addEventListener('panel:watchlist-group-menu', onGroupMenu);
  document.addEventListener('visibilitychange', onVisChange);

  (async () => {
    try {
      const d = await api.get('/api/p/ths_sync/status');
      if (!state.alive) return;
      state.status = d;
      paintPill();
      resetPollTimer();
      const c = cfgOf();
      if (c.auto_sync && d.logged_in && hasAnyEnabled() && document.visibilityState === 'visible') {
        runSync({ manual: false });
      }
    } catch (e) {
      if (state.alive) bar.remove();
    }
  })();

  return () => {
    state.alive = false;
    clearDebounce();
    clearPoll();
    if (state.doneTimer) clearTimeout(state.doneTimer);
    document.removeEventListener('panel:watchlist-changed', onWlChanged);
    document.removeEventListener('panel:watchlist-rendered', onWlRendered);
    document.removeEventListener('panel:watchlist-group-menu', onGroupMenu);
    document.removeEventListener('visibilitychange', onVisChange);
    bar.remove();
  };
}

export default { cards: [], attachWatchlist };
