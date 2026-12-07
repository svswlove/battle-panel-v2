// 选股卡盘中现算（范围菜单 + 脚本轮询）与盘中实时涨幅/量比覆盖
import { LIVE_GROUPS, LS_LIVE, LIVE_POLL_MS, LIVE_TIMEOUT_MS } from './css.js';
import { esc, errText, now, numCell } from './cells.js';

export const LIVE_QUOTE_MS = 10000;
export const LIVE_IDLE_MS = 120000;

export const isTradingNow = () => {
  const d = new Date();
  const wd = d.getDay();
  if (wd === 0 || wd === 6) return false;
  const hm = d.getHours() * 100 + d.getMinutes();
  return (hm >= 925 && hm <= 1135) || (hm >= 1255 && hm <= 1505);
};

export const quoteWindow = () => {
  const d = new Date();
  return (d.getHours() * 100 + d.getMinutes()) >= 915;
};

export function createLiveController({ S, api, div, showToast, setStatus, prefsPayload, load, paintStat }) {
  const closeLiveMenu = () => {
    if (S.liveMenu && S.liveMenu.isConnected) S.liveMenu.remove();
    S.liveMenu = null;
    if (S.liveOutside) {
      document.removeEventListener('mousedown', S.liveOutside, true);
      S.liveOutside = null;
    }
  };

  const liveRefresh = async (skipConfirm) => {
    if (S.liveBusy) return;
    const scope = (S.liveScope && S.liveScope.length) ? S.liveScope : LIVE_GROUPS.slice();
    const scopeText = scope.length === LIVE_GROUPS.length ? ('全部 ' + scope.length + ' 组') : scope.join('/');
    if (!skipConfirm && typeof confirm === 'function'
        && !confirm('按当前行情重算选股（' + scopeText + '）？\n约 2~3 分钟（全市场取数 + 信号 + 9 列富化），期间页面可继续用。\n右键「盘中现算」可以改要刷新的部分。')) return;
    S.liveBusy = true;
    const btnEl = S.el.btnLive;
    const t0 = now();
    let pollTimer = null;
    const setBtn = () => { if (btnEl) btnEl.textContent = '现算中 ' + Math.round((now() - t0) / 1000) + 's'; };
    const disarm = () => { if (btnEl) { btnEl.disabled = false; btnEl.classList.remove('is-live'); btnEl.textContent = '盘中现算'; } };
    if (btnEl) { btnEl.disabled = true; btnEl.classList.add('is-live'); }
    setBtn();
    const spin = setInterval(setBtn, 1000);
    const before = String(((S.data || {}).meta || {}).generated_at || '');
    const fail = (msg) => {
      clearInterval(spin);
      if (pollTimer) clearInterval(pollTimer);
      S.liveBusy = false;
      disarm();
      setStatus(msg, 'err');
    };
    let trigger = null;
    try { trigger = await api.post('/api/shell/run-script', { name: 'selection_live_refresh' }); }
    catch (e) { trigger = { __error: errText(e) }; }
    if (trigger && trigger.__error) { fail('触发盘中现算失败：' + trigger.__error); return; }
    if (trigger && trigger.ok === false && trigger.reason !== 'busy') {
      fail('触发失败：' + (trigger.detail || JSON.stringify(trigger)));
      return;
    }
    setStatus('盘中现算已启动（' + (trigger && trigger.reason === 'busy' ? '接续上一次在跑的' : '后台计算中')
      + '，范围 ' + scopeText + '），预计 2~3 分钟；算完本页自动刷新。', 'ok');
    const deadline = now() + LIVE_TIMEOUT_MS;
    pollTimer = setInterval(async () => {
      if (!S.alive) { clearInterval(pollTimer); return; }
      if (now() > deadline) { fail('盘中现算超时（>10 分钟未见新产物）——查「运行」页 ops_script.log'); return; }
      let j = null;
      try { j = await api.get('/api/selection_live'); } catch (e) { j = null; }
      const gen = String(((j || {}).meta || {}).generated_at || '');
      if (!gen || gen === before) return;
      clearInterval(spin);
      clearInterval(pollTimer);
      S.liveBusy = false;
      disarm();
      setStatus('盘中结果已就绪（' + gen + '），正在重载…', 'ok');
      await load();
    }, LIVE_POLL_MS);
  };

  const openLiveMenu = (x, y) => {
    closeLiveMenu();
    const m = div('sel-menu');
    m.innerHTML = '<div class="sel-menu-h">盘中现算 · 勾选要刷新的部分</div>'
      + LIVE_GROUPS.map((g) => '<label class="sel-menu-i"><input type="checkbox" data-g="'
        + esc(g) + '"' + (S.liveScope.indexOf(g) >= 0 ? ' checked' : '') + '>' + esc(g) + '</label>').join('')
      + '<div class="sel-menu-f"><button type="button" class="sel-btn" data-mact="cancel">取消</button>'
      + '<button type="button" class="sel-btn primary" data-mact="go">开始现算</button></div>';
    m.style.left = Math.max(8, Math.min(x, window.innerWidth - 200)) + 'px';
    m.style.top = Math.max(8, Math.min(y, window.innerHeight - 320)) + 'px';
    document.body.append(m);
    S.liveMenu = m;
    m.addEventListener('change', (ev) => {
      const g = ev.target && ev.target.getAttribute ? ev.target.getAttribute('data-g') : '';
      if (!g) return;
      const i = S.liveScope.indexOf(g);
      if (ev.target.checked && i < 0) S.liveScope.push(g);
      if (!ev.target.checked && i >= 0) S.liveScope.splice(i, 1);
    });
    m.addEventListener('click', (ev) => {
      const act = ev.target && ev.target.getAttribute ? ev.target.getAttribute('data-mact') : '';
      if (act === 'cancel') { closeLiveMenu(); return; }
      if (act !== 'go') return;
      if (!S.liveScope.length) { showToast('至少勾选一个部分'); return; }
      try { localStorage.setItem(LS_LIVE, JSON.stringify(S.liveScope)); } catch (e) { /* 忽略 */ }
      api.post('/api/selection_prefs', prefsPayload()).catch(() => { /* 忽略 */ });
      closeLiveMenu();
      if (typeof confirm === 'function' && !confirm('只刷新：' + S.liveScope.join('/') + '？\n约 2~3 分钟。')) return;
      liveRefresh(true);
    });
    const outside = (ev) => {
      if (S.liveMenu && S.liveMenu.contains(ev.target)) return;
      closeLiveMenu();
    };
    S.liveOutside = outside;
    setTimeout(() => document.addEventListener('mousedown', outside, true), 0);
  };

  let quoteAt = 0;
  const liveQuotes = async (force) => {
    if (!S.alive || !S.el.rows || !quoteWindow()) return;
    const trading = isTradingNow();
    if (!trading && !force && Date.now() - quoteAt < LIVE_IDLE_MS) return;
    quoteAt = Date.now();
    const nodes = S.el.rows.querySelectorAll('.sel-r[data-code]');
    if (!nodes.length) return;
    const codes = [];
    for (let i = 0; i < nodes.length; i++) codes.push(nodes[i].getAttribute('data-code'));
    let j = null;
    try { j = await api.get('/api/selection_quotes?codes=' + encodeURIComponent(codes.join(','))); }
    catch (e) { return; }
    const q = (j && j.quotes) || {};
    const asof = (j && j.asof) || '';
    if (!trading) {
      let flat = 0, valid = 0;
      for (const k in q) {
        const row0 = q[k] || {};
        const p = Number(row0.pct), l = Number(row0.last), pc = Number(row0.pre);
        if (!isFinite(p) || !isFinite(l) || !isFinite(pc)) continue;
        valid += 1;
        if (l === pc) flat += 1;
      }
      if (valid && (flat / valid) > 0.5) return;
    }
    let hit = 0;
    for (let i = 0; i < nodes.length; i++) {
      const code = nodes[i].getAttribute('data-code');
      const row = q[code];
      if (!row) continue;
      const pct = Number(row.pct), last = Number(row.last), pre = Number(row.pre);
      if (!isFinite(pct) || !isFinite(last) || !isFinite(pre)) continue;
      const vr = (row.vr == null) ? null : Number(row.vr);
      const vol = Number(row.vol || 0);
      S.livePct[code] = { pct, last, pre, vr: isFinite(vr) ? vr : null, vol, asof };
      const cell = nodes[i].querySelector('[data-k="pct"]');
      if (cell) {
        cell.innerHTML = numCell(pct, 2, true);
        cell.title = (trading ? '实时 ' : '收盘 ') + last.toFixed(2) + '（昨收 ' + pre.toFixed(2) + '）· ' + asof;
      }
      const vc = nodes[i].querySelector('[data-k="vr"]');
      if (vc && vr != null && isFinite(vr)) {
        vc.innerHTML = numCell(vr, 2, false);
        vc.title = (trading ? '盘中实时量比' : '全日量比') + '（累计 ' + vol.toFixed(0) + ' 手 / 前20日均量）· ' + asof;
      }
      hit += 1;
    }
    if (hit) { S.liveAt = asof; S.html.stat = ''; paintStat(); }
  };

  let liveKick = 0, liveLast = 0;
  const kickLive = () => {
    if (!S.alive || !quoteWindow()) return;
    if (liveKick) clearTimeout(liveKick);
    liveKick = setTimeout(() => {
      liveKick = 0;
      const t = Date.now();
      if (t - liveLast < 2000) return;
      liveLast = t;
      liveQuotes();
    }, 220);
  };

  return { openLiveMenu, liveRefresh, liveQuotes, kickLive };
}
