// 同花顺同步中心弹窗（一级极简：扫码连接 + 自动同步开关 + 分组勾选；二级折叠：节奏/方向/持仓只读/兜底登录/本地XML/流水）
import { esc, errText } from '/web/shared/format.js';
import { ensureStyle } from './css.js';

const MODE_LABEL = { two_way: '双向同步', push_only: '仅推到同花顺', pull_only: '仅拉回面板' };

export function openSyncModal({ api, curGroup, status, onStateChange, emit, reload }) {
  ensureStyle();
  const st = {
    data: status || null,
    loading: !status,
    busy: '',
    feedback: null,
    advOpen: false,
    altLoginOpen: false,
    altLoginKind: 'cookie',
    localOpen: false,
  };

  const mask = document.createElement('div');
  mask.className = 'ths-mask';
  const dlg = document.createElement('div');
  dlg.className = 'ths-dlg';
  dlg.setAttribute('role', 'dialog');
  dlg.setAttribute('aria-modal', 'true');
  dlg.setAttribute('aria-label', '同花顺同步中心');
  mask.appendChild(dlg);
  document.body.appendChild(mask);

  const close = () => { document.removeEventListener('keydown', onKey); mask.remove(); };
  const onKey = (ev) => { if (ev.key === 'Escape' && !st.busy) close(); };
  document.addEventListener('keydown', onKey);
  mask.addEventListener('mousedown', (ev) => { if (ev.target === mask && !st.busy) close(); });

  const refresh = async (probe = false) => {
    st.loading = true; render();
    try {
      st.data = await api.get('/api/p/ths_sync/status' + (probe ? '?probe=1' : ''));
      if (onStateChange) onStateChange(st.data);
    } catch (e) {
      st.feedback = { cls: 'is-err', text: '读取同步状态失败：' + errText(e) };
    }
    st.loading = false; render();
  };

  const render = () => {
    const d = st.data || {};
    const cfg = d.config || { auto_sync: false, debounce_s: 15, poll_min: 5, groups: {}, daily_selection: { enabled: false, keep_count: 3 }, holdings_pull: { enabled: false, remote_name: '持仓' } };
    const pgroups = (d.panel_groups || []).filter((g) => !g.is_holdings && !g.is_mmdd);
    const ds = cfg.daily_selection || { enabled: false, keep_count: 3 };
    const latMm = d.latest_mmdd || null;
    const pendingList = Object.values(d.pending_confirm || {});
    const loggedIn = !!d.logged_in;
    const busy = !!st.busy;
    const curIsStock = curGroup && curGroup.kind !== 'sector' && curGroup.id !== 'stock_holdings';

    // 1. 熔断确认高亮条（仅触发时出现）
    const pendingHtml = pendingList.map((item) => {
      const names = (item.removal_names || item.removals || []).slice(0, 8).join('、')
        + ((item.removals || []).length > 8 ? ' 等共 ' + item.removals.length + ' 只' : '');
      return '<div class="ths-stat is-err">'
        + '<div><b>⚠️ 防误删确认 · 「' + esc(item.group_name) + '」</b></div>'
        + '<div>' + esc(item.reason || '') + '：' + esc(names) + '</div>'
        + '<div class="ths-row" style="margin-top:6px">'
        + '<button type="button" class="ths-btn is-danger" data-act="confirm-del" data-gid="' + esc(item.gid) + '"' + (busy ? ' disabled' : '') + '>确认同步删除</button>'
        + '<button type="button" class="ths-btn" data-act="confirm-keep" data-gid="' + esc(item.gid) + '"' + (busy ? ' disabled' : '') + '>保留面板并推回同花顺</button>'
        + '</div></div>';
    }).join('');

    // 2. 顶部连接区
    let authHtml = '';
    if (st.loading) {
      authHtml = '<div class="ths-stat">正在检查同花顺连接状态…</div>';
    } else if (loggedIn) {
      const rgTip = Array.isArray(d.remote_groups) ? ' · 云端 ' + d.remote_groups.length + ' 个分组' : '';
      authHtml = '<div class="ths-stat is-ok"><div class="ths-row">'
        + '<span>🟢 已连接同花顺（<b>' + esc(d.account_mask || '已授权') + '</b>' + esc(rgTip) + '）</span>'
        + '<span class="ths-row"><button type="button" class="ths-link" data-act="browser-login"' + (busy ? ' disabled' : '') + '>重新扫码</button>'
        + '<button type="button" class="ths-link" data-act="logout"' + (busy ? ' disabled' : '') + '>退出</button></span></div>'
        + '<div class="ths-lbl">上次验证：' + esc(d.last_ok_at || '刚刚') + (d.last_sync_at ? ' ｜ 上次同步：' + esc(d.last_sync_at.slice(5, 16)) : '') + '</div></div>';
    } else {
      const expMsg = d.auth_expired ? '<div class="ths-stat is-warn">同花顺登录态已失效，点击下方重新扫码即可恢复（已保留你的分组设置）。</div>' : '';
      authHtml = expMsg + '<div class="ths-box"><div class="ths-row">'
        + '<div><div class="ths-strong">连接同花顺云端（同步手机 + 远航版）</div>'
        + '<div class="ths-lbl">弹出独立浏览器打开同花顺官方登录页（支持短信验证码/密码/其他方式，建议勾选「7天内免密登录」）；不碰日常浏览器，已登过自动复用。</div></div>'
        + '<button type="button" class="ths-btn is-pri" data-act="browser-login"' + (busy || d.browser_available === false ? ' disabled' : '') + '>'
        + (st.busy === 'browser' ? '等待浏览器完成登录…' : '🌐 浏览器登录同花顺') + '</button></div></div>';
    }

    // 3. 全局极简开关（默认纯手动）
    const autoDesc = cfg.auto_sync
      ? '已开启：面板改动停手 ' + cfg.debounce_s + 's 合并推 · 页面可见时' + (cfg.poll_min > 0 ? '每 ' + cfg.poll_min + ' 分钟对账' : '切页对账')
      : '当前为纯手动：零后台请求，点顶部 ↻ 或下方按钮时才同步';
    const globalHtml = '<div class="ths-box"><div class="ths-row">'
      + '<label class="ths-gchk"><input type="checkbox" data-cfg="auto_sync"' + (cfg.auto_sync ? ' checked' : '') + (busy ? ' disabled' : '') + ' />'
      + '<span class="ths-strong">开启自动同步</span></label>'
      + '<span class="ths-lbl">' + esc(autoDesc) + '</span></div></div>';

    // 4. 每日选股自动滚动同步卡片（与长期分组彻底分离，无需每天手动勾选）
    const mmDesc = latMm
      ? '当前最新一期：「' + esc(latMm.name) + '」（' + latMm.count + ' 只）· 每天出新选股自动切换推送'
      : '暂无日期选股分组（选股生成 MMDD 分组后自动识别最新一期）';
    const dailyHtml = '<div class="ths-box"><div class="ths-row">'
      + '<label class="ths-gchk"><input type="checkbox" data-ds="enabled"' + (ds.enabled ? ' checked' : '') + (busy ? ' disabled' : '') + ' />'
      + '<span class="ths-strong">📅 每日选股滚动同步（仅推最新一期）</span></label>'
      + '<select class="ths-sel" data-ds="keep_count"' + (busy ? ' disabled' : '') + ' title="同花顺云端只保留最近几期 MMDD 选股分组，超出自动删除（绝不删长期分组）">'
      + [[1, '云端保留 1 期'], [3, '云端保留 3 期'], [5, '云端保留 5 期'], [7, '云端保留 7 期'], [0, '不自动清理']].map(([v, t]) => '<option value="' + v + '"' + (Number(ds.keep_count) === v ? ' selected' : '') + '>' + t + '</option>').join('')
      + '</select></div><div class="ths-lbl">' + mmDesc + '</div></div>';

    // 5. 长期分组勾选清单（每行就一个勾）
    const rowsHtml = pgroups.length ? pgroups.map((g) => {
      const modeTag = g.enabled && g.mode !== 'two_way' ? ' · ' + (MODE_LABEL[g.mode] || g.mode) : '';
      return '<div class="ths-grow">'
        + '<label class="ths-gchk"><input type="checkbox" data-grp-en="' + esc(g.id) + '"' + (g.enabled ? ' checked' : '') + (busy ? ' disabled' : '') + ' />'
        + '<span>' + esc(g.name) + '</span><span class="ths-gcnt">' + g.count + '只' + esc(modeTag) + '</span></label>'
        + '<button type="button" class="ths-mini" data-act="sync-one" data-gid="' + esc(g.id) + '"' + (!loggedIn || busy ? ' disabled' : '') + '>同步</button>'
        + '</div>';
    }).join('') : '<div class="ths-lbl">暂无可同步的长期个股分组</div>';
    const groupsHtml = '<div class="ths-box"><div class="ths-row"><span class="ths-strong">长期分组同步清单</span>'
      + '<span class="ths-lbl">默认双向增删互通（右键分组标签也可快捷管理）</span></div>'
      + '<div class="ths-glist">' + rowsHtml + '</div></div>';

    // 5. 二级折叠高级设置
    const enabledGroups = pgroups.filter((g) => g.enabled);
    const dirRows = enabledGroups.length ? enabledGroups.map((g) => '<div class="ths-row">'
      + '<span class="ths-lbl">' + esc(g.name) + '</span>'
      + '<select class="ths-sel" data-grp-mode="' + esc(g.id) + '"' + (busy ? ' disabled' : '') + '>'
      + ['two_way', 'push_only', 'pull_only'].map((m) => '<option value="' + m + '"' + (g.mode === m ? ' selected' : '') + '>' + MODE_LABEL[m] + '</option>').join('')
      + '</select></div>').join('') : '<div class="ths-lbl">勾选上方分组后，可在此单独调整同步方向</div>';

    const hp = cfg.holdings_pull || { enabled: false, remote_name: '持仓' };
    const remoteNamesHint = Array.isArray(d.remote_groups) && d.remote_groups.length
      ? '云端可见分组：' + d.remote_groups.map((x) => x.name + '(' + x.count + ')').slice(0, 12).join('、')
      : '点击「检查云端分组」可查看你同花顺里实际有哪些分组';

    const hist = (d.history || []).slice().reverse().slice(0, 8);
    const histHtml = hist.length ? hist.map((h) => '<div>[' + esc(h.at) + '] ' + esc(h.group)
      + '：面板 +' + (h.p_add || 0) + '/-' + (h.p_del || 0) + ' ｜ 同花顺 +' + (h.r_add || 0) + '/-' + (h.r_del || 0) + '</div>').join('')
      : '<div class="ths-lbl">暂无同步变更记录</div>';

    const altLoginBox = st.altLoginOpen ? '<div class="ths-subsec">'
      + '<div class="ths-row"><span class="ths-lbl">备用登录（无浏览器时使用）</span>'
      + '<button type="button" class="ths-link" data-act="toggle-alt-kind">' + (st.altLoginKind === 'cookie' ? '切账号密码' : '切 Cookie') + '</button></div>'
      + (st.altLoginKind === 'cookie'
        ? '<textarea class="ths-ta" data-in="cookie" placeholder="粘贴同花顺网页 Cookie 字符串…"></textarea>'
        : '<input class="ths-in" data-in="user" type="text" placeholder="同花顺账号/手机号" /><input class="ths-in" data-in="pass" type="password" placeholder="密码（RSA 加密直连官方，不落盘）" />')
      + '<div class="ths-row"><span></span><button type="button" class="ths-mini" data-act="alt-login"' + (busy ? ' disabled' : '') + '>提交登录</button></div></div>' : '';

    const localBox = st.localOpen ? '<div class="ths-subsec">'
      + '<div class="ths-lbl">' + (d.local_ths_available
        ? '已识别本机远航版「' + esc(d.local_ths_user || '默认') + '」' + (d.happ_running ? '（⚠️ 远航版运行中，写完需重启）' : '（✅ 未运行，写入即置顶）')
        : '未在本机检测到远航版 blockstockV3.xml') + '</div>'
      + (curIsStock && d.local_ths_available ? '<div class="ths-row"><span class="ths-lbl">目标分组：' + esc(curGroup.name) + '</span>'
        + '<button type="button" class="ths-mini" data-act="local-push"' + (busy ? ' disabled' : '') + '>直写当前组到远航版</button></div>' : '')
      + '</div>' : '';

    const advHtml = '<details class="ths-adv"' + (st.advOpen ? ' open' : '') + '><summary>⚙️ 高级设置（节奏 · 方向 · 持仓只读 · 备用登录 · 同步记录）</summary>'
      + '<div class="ths-adv-body">'
      + '<div class="ths-row"><span class="ths-lbl">自动推送合并等待（停手后打包成 1 次）</span>'
      + '<select class="ths-sel" data-cfg="debounce_s"' + (busy ? ' disabled' : '') + '>'
      + [10, 15, 30, 60].map((v) => '<option value="' + v + '"' + (Number(cfg.debounce_s) === v ? ' selected' : '') + '>' + v + ' 秒</option>').join('') + '</select></div>'
      + '<div class="ths-row"><span class="ths-lbl">前台定时对账间隔（后台/最小化零请求）</span>'
      + '<select class="ths-sel" data-cfg="poll_min"' + (busy ? ' disabled' : '') + '>'
      + [[0, '关闭定时（仅切页对账）'], [3, '每 3 分钟'], [5, '每 5 分钟（推荐）'], [10, '每 10 分钟'], [15, '每 15 分钟']].map(([v, t]) => '<option value="' + v + '"' + (Number(cfg.poll_min) === v ? ' selected' : '') + '>' + t + '</option>').join('') + '</select></div>'
      + '<div class="ths-subsec"><span class="ths-lbl">单组同步方向覆盖</span>' + dirRows + '</div>'
      + '<div class="ths-subsec"><div class="ths-row">'
      + '<label class="ths-gchk"><input type="checkbox" data-hp="enabled"' + (hp.enabled ? ' checked' : '') + (busy ? ' disabled' : '') + ' />'
      + '<span>🛡️ 只读拉取同花顺持仓（单向：同花顺 → 面板）</span></label>'
      + '<button type="button" class="ths-link" data-act="probe"' + (!loggedIn || busy ? ' disabled' : '') + '>检查云端分组</button></div>'
      + '<div class="ths-row"><span class="ths-lbl">同花顺持仓分组名</span><input class="ths-in" style="width:150px" data-hp="remote_name" value="' + esc(hp.remote_name || '持仓') + '" /></div>'
      + '<div class="ths-lbl">绝不反向删改同花顺，也不覆盖交割单成本/B·S 点。' + esc(remoteNamesHint) + '</div></div>'
      + '<div class="ths-subsec"><div class="ths-row">'
      + '<button type="button" class="ths-link" data-act="toggle-alt">' + (st.altLoginOpen ? '收起备用登录' : '手动粘贴 Cookie / 账密登录') + '</button>'
      + '<button type="button" class="ths-link" data-act="toggle-local">' + (st.localOpen ? '收起本地兜底' : '💻 本地直写远航版 XML 兜底') + '</button>'
      + '</div>' + altLoginBox + localBox + '</div>'
      + '<div class="ths-subsec"><span class="ths-lbl">最近同步流水</span><div class="ths-hist">' + histHtml + '</div></div>'
      + '</div></details>';

    const fbHtml = st.feedback ? '<div class="ths-stat ' + st.feedback.cls + '">' + esc(st.feedback.text) + '</div>' : '';
    const hasEnabled = enabledGroups.length > 0 || !!ds.enabled || !!hp.enabled;

    dlg.innerHTML = '<div class="ths-hd"><h3 class="ths-title">☁️ 同花顺同步中心</h3>'
      + '<button type="button" class="ths-close" data-act="close"' + (busy ? ' disabled' : '') + '>✕</button></div>'
      + pendingHtml + authHtml + globalHtml + dailyHtml + groupsHtml + advHtml + fbHtml
      + '<div class="ths-ft">'
      + (curIsStock ? '<button type="button" class="ths-btn" data-act="push-cur"' + (!loggedIn || busy ? ' disabled' : '') + '>仅推送当前组「' + esc(curGroup.name) + '」</button>' : '<span></span>')
      + '<div class="ths-ft-r">'
      + '<button type="button" class="ths-btn" data-act="close"' + (busy ? ' disabled' : '') + '>关闭</button>'
      + '<button type="button" class="ths-btn is-pri" data-act="sync-all"' + (!loggedIn || !hasEnabled || busy ? ' disabled' : '') + '>'
      + (st.busy === 'sync' ? '同步中…' : '↻ 立即同步已勾分组') + '</button></div></div>';
  };

  const saveCfg = async (patch) => {
    try {
      const res = await api.post('/api/p/ths_sync/config', patch);
      if (st.data && res && res.config) {
        st.data.config = res.config;
        for (const g of st.data.panel_groups || []) {
          const gc = (res.config.groups || {})[g.id] || {};
          g.enabled = !!gc.enabled;
          g.mode = gc.mode || 'two_way';
        }
        if (onStateChange) onStateChange(st.data);
      }
      render();
    } catch (e) {
      st.feedback = { cls: 'is-err', text: '保存设置失败：' + errText(e) };
      render();
    }
  };

  const runSyncCall = async (payload, okPrefix) => {
    st.busy = 'sync'; st.feedback = null; render();
    try {
      const res = await api.post('/api/p/ths_sync/sync', payload);
      const pendingN = Object.keys(res.pending_confirm || {}).length;
      const summary = (res.details || []).map((x) => {
        if (x.status === 'needs_confirm') return x.name + '(待确认)';
        const p = '+' + (x.panel_add || []).length + '/-' + (x.panel_remove || []).length;
        const r = '+' + (x.remote_add || []).length + '/-' + (x.remote_remove || []).length;
        return x.name + '[面板' + p + ' 云端' + r + ']';
      }).join('；');
      const delTip = (res.deleted_mmdd && res.deleted_mmdd.length) ? '；已清理过期选股：' + res.deleted_mmdd.join('、') : '';
      st.feedback = { cls: pendingN ? 'is-warn' : 'is-ok', text: (res.tip || (okPrefix + (summary ? '：' + summary : '（两边已完全一致）') + delTip)) };
      if (res.panel_changed && reload) await reload();
      if (emit) emit('panel:toast', { message: pendingN ? '有大批量删除待确认' : (okPrefix + '完成'), tone: pendingN ? 'warn' : 'ok' });
      await refresh(false);
    } catch (e) {
      st.feedback = { cls: 'is-err', text: '同步失败：' + errText(e) };
      await refresh(false);
    } finally {
      st.busy = ''; render();
    }
  };

  dlg.addEventListener('toggle', (ev) => {
    if (ev.target && ev.target.classList && ev.target.classList.contains('ths-adv')) st.advOpen = ev.target.open;
  }, true);

  dlg.addEventListener('change', (ev) => {
    const t = ev.target;
    if (!t || !t.dataset) return;
    if (t.dataset.cfg === 'auto_sync') saveCfg({ auto_sync: !!t.checked });
    else if (t.dataset.cfg === 'debounce_s') saveCfg({ debounce_s: Number(t.value) });
    else if (t.dataset.cfg === 'poll_min') saveCfg({ poll_min: Number(t.value) });
    else if (t.dataset.grpEn) saveCfg({ groups: { [t.dataset.grpEn]: { enabled: !!t.checked } } });
    else if (t.dataset.grpMode) saveCfg({ groups: { [t.dataset.grpMode]: { mode: t.value } } });
    else if (t.dataset.ds === 'enabled') saveCfg({ daily_selection: { enabled: !!t.checked } });
    else if (t.dataset.ds === 'keep_count') saveCfg({ daily_selection: { keep_count: Number(t.value) } });
    else if (t.dataset.hp === 'enabled') saveCfg({ holdings_pull: { enabled: !!t.checked } });
    else if (t.dataset.hp === 'remote_name') saveCfg({ holdings_pull: { remote_name: t.value } });
  });

  dlg.addEventListener('click', async (ev) => {
    const btn = ev.target && ev.target.closest ? ev.target.closest('[data-act]') : null;
    if (!btn || st.busy) return;
    const act = btn.dataset.act;
    if (act === 'close') { close(); return; }
    if (act === 'toggle-alt') { st.altLoginOpen = !st.altLoginOpen; render(); return; }
    if (act === 'toggle-alt-kind') { st.altLoginKind = st.altLoginKind === 'cookie' ? 'password' : 'cookie'; render(); return; }
    if (act === 'toggle-local') { st.localOpen = !st.localOpen; render(); return; }
    if (act === 'probe') { await refresh(true); return; }

    if (act === 'browser-login') {
      st.busy = 'browser';
      st.feedback = { cls: 'is-ok', text: '已弹出独立浏览器窗口：若之前登过会自动复用；否则请在同花顺官方页完成登录（支持短信/密码，可勾选7天免密），成功后窗口会自动关闭…' };
      render();
      try {
        const res = await api.post('/api/p/ths_sync/auth/browser', { timeout_s: 180 });
        const n = (res.remote_groups || []).length;
        const hasHold = (res.remote_groups || []).some((g) => String(g.name || '').includes('持仓'));
        st.feedback = { cls: 'is-ok', text: '✅ 同花顺连接成功！读取到云端 ' + n + ' 个分组' + (hasHold ? '（检测到「持仓」分组，可在高级设置开启只读同步）' : '') + '。' };
        if (emit) emit('panel:toast', { message: '同花顺扫码登录成功', tone: 'ok' });
        await refresh(true);
      } catch (e) {
        st.feedback = { cls: 'is-err', text: errText(e) };
      } finally {
        st.busy = ''; render();
      }
      return;
    }

    if (act === 'alt-login') {
      const payload = st.altLoginKind === 'cookie'
        ? { cookie: (dlg.querySelector('[data-in="cookie"]') || {}).value || '' }
        : { username: (dlg.querySelector('[data-in="user"]') || {}).value || '', password: (dlg.querySelector('[data-in="pass"]') || {}).value || '' };
      st.busy = 'login'; st.feedback = null; render();
      try {
        await api.post('/api/p/ths_sync/auth/login', payload);
        st.altLoginOpen = false;
        st.feedback = { cls: 'is-ok', text: '✅ 同花顺登录成功！' };
        await refresh(true);
      } catch (e) {
        st.feedback = { cls: 'is-err', text: errText(e) };
      } finally {
        st.busy = ''; render();
      }
      return;
    }

    if (act === 'logout') {
      st.busy = 'logout'; st.feedback = null; render();
      try { await api.post('/api/p/ths_sync/auth/logout', {}); await refresh(false); }
      catch (e) { st.feedback = { cls: 'is-err', text: errText(e) }; }
      finally { st.busy = ''; render(); }
      return;
    }

    if (act === 'sync-all') { await runSyncCall({}, '✅ 同步完成'); return; }
    if (act === 'sync-one') { await runSyncCall({ group: btn.dataset.gid }, '✅ 分组同步完成'); return; }
    if (act === 'push-cur' && curGroup) { await runSyncCall({ group: curGroup.id, direction: 'push' }, '✅ 已推送到同花顺'); return; }

    if (act === 'confirm-del' || act === 'confirm-keep') {
      st.busy = 'sync'; st.feedback = null; render();
      try {
        const res = await api.post('/api/p/ths_sync/confirm', { group: btn.dataset.gid, action: act === 'confirm-del' ? 'accept_delete' : 'keep_panel' });
        st.feedback = { cls: 'is-ok', text: act === 'confirm-del' ? '✅ 已确认并同步移出面板对应股票' : '✅ 已保留面板股票并重新推回同花顺' };
        if (res.panel_changed && reload) await reload();
        await refresh(false);
      } catch (e) {
        st.feedback = { cls: 'is-err', text: errText(e) };
      } finally {
        st.busy = ''; render();
      }
      return;
    }

    if (act === 'local-push' && curGroup) {
      st.busy = 'local'; st.feedback = null; render();
      try {
        const res = await api.post('/api/p/ths_sync/local_push', { group: curGroup.id, target_name: curGroup.name, strategy: 'replace' });
        st.feedback = { cls: res.happ_running ? 'is-warn' : 'is-ok', text: '✅ 已本地写入 ' + (res.pushed || 0) + ' 只到「' + res.group_name + '」。' + (res.tip || '') };
      } catch (e) {
        st.feedback = { cls: 'is-err', text: errText(e) };
      } finally {
        st.busy = ''; render();
      }
    }
  });

  refresh(!!(st.data && st.data.logged_in));
}
