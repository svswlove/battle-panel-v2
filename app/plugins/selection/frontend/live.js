// 选股卡盘中现算（分离式按钮 + 锚定范围浮层 + 脚本轮询）与盘中实时涨幅/量比覆盖
import { LIVE_GROUPS, LS_LIVE, LIVE_POLL_MS, LIVE_TIMEOUT_MS } from './css.js';
import { esc, errText, now, numCell, gapWarnBadge } from './cells.js';

export const LIVE_QUOTE_MS = 10000;
export const LIVE_IDLE_MS = 120000;
const CORE_GROUPS = ['B1', 'B2', 'B3', '砖形图'];

const isReplayNow = () => {
  try {
    return !!(typeof window !== 'undefined'
      && window.__v2SimShell
      && typeof window.__v2SimShell.isReplay === 'function'
      && window.__v2SimShell.isReplay());
  } catch (e) {
    return false;
  }
};

export const isTradingNow = () => {
  const d = new Date(), wd = d.getDay();
  if (wd === 0 || wd === 6) return false;
  const hm = d.getHours() * 100 + d.getMinutes();
  return (hm >= 925 && hm <= 1135) || (hm >= 1255 && hm <= 1505);
};

export function formatHHMM(asof) {
  const s = String(asof || '').trim();
  const m = s.match(/(\d{2}:\d{2})/);
  return m ? m[1] : s;
}

export function syncLiveMeta(S, doc) {
  const meta = (doc && doc.meta) || {};
  S.livePhase = String(meta.live_phase || '');
  S.liveFrozen = !!meta.frozen_close;
  S.liveApplied = !!meta.live_pct_applied;
  S.liveAt = meta.live_asof ? String(meta.live_asof) : '';
}

export function liveBadgeHtml(S) {
  const doc = (S.mode === 'etf' ? S.etf : S.data) || {};
  const meta = doc.meta || {};
  const phase = S.livePhase || String(meta.live_phase || '');
  const applied = !!(S.liveApplied || meta.live_pct_applied);
  const asof = S.liveAt || String(meta.live_asof || '');
  const hhmm = formatHHMM(asof);
  if (phase === 'intraday') {
    if (!applied && !asof) return '';
    return '<b class="sel-live">盘中实时' + (hhmm ? (' ' + esc(hhmm)) : '') + '</b>';
  }
  if (phase === 'post_close_transition') {
    return '<b class="sel-live">收盘实时(待固化)' + (hhmm ? (' ' + esc(hhmm)) : '') + '</b>';
  }
  if (phase === 'post_close_solidified' || phase === 'non_trading' || phase === 'pre_open') {
    return '<b class="sel-live is-solid">盘后固化</b>';
  }
  if (phase === 'post_close') {
    return applied
      ? '<b class="sel-live">收盘实时(待固化)' + (hhmm ? (' ' + esc(hhmm)) : '') + '</b>'
      : '<b class="sel-live is-solid">盘后固化</b>';
  }
  if (asof) {
    return '<b class="sel-live">'
      + (isTradingNow() ? '盘中实时' : '收盘实时(待固化)')
      + (hhmm ? (' ' + esc(hhmm)) : '') + '</b>';
  }
  return '';
}

export function createLiveController({
  S, api, div, showToast, setStatus, prefsPayload, load, paintStat, armAction, renderAll,
}) {
  let spinTimer = null, pollTimer = null, outsideTimer = null, liveKick = 0, liveLast = 0, quoteAt = 0, quoteSeq = 0;
  let simBusy = false, simPending = null;

  const clearRunTimers = () => {
    if (spinTimer) { clearInterval(spinTimer); spinTimer = null; }
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  };
  const getScope = () => ((S.liveScope && S.liveScope.length) ? S.liveScope.slice() : LIVE_GROUPS.slice());
  const scopeTextOf = (sc) => (sc.length === LIVE_GROUPS.length ? ('全部 ' + sc.length + ' 组') : sc.join('/'));
  const idleBtnLabel = (sc) => (sc.length === LIVE_GROUPS.length
    ? '盘中现算' : ('盘中现算 (' + sc.length + '/' + LIVE_GROUPS.length + ')'));

  const syncLiveBtn = () => {
    const btnEl = S.el.btnLive, cfgEl = S.el.btnLiveCfg, sc = getScope(), replay = isReplayNow();
    if (btnEl) {
      if (!S.liveBusy && btnEl.getAttribute('data-arm') !== '1') btnEl.textContent = idleBtnLabel(sc);
      btnEl.disabled = !!S.liveBusy || replay;
      btnEl.title = replay
        ? '回放态禁跑实盘现算（仅实盘可用）'
        : ('按当前行情重算全市场选股（当前范围：' + scopeTextOf(sc)
          + '，约 2~3 分钟；点击右侧 ▾ 调整范围，产物不覆盖盘后快照）');
    }
    if (cfgEl) {
      cfgEl.disabled = !!S.liveBusy || replay;
      cfgEl.classList.toggle('open', !!S.liveMenu);
      cfgEl.setAttribute('aria-expanded', S.liveMenu ? 'true' : 'false');
    }
  };

  const notifyReplayBlocked = () => {
    const msg = '回放态禁跑实盘现算';
    showToast(msg);
    try {
      const w = typeof window !== 'undefined' ? window : null;
      if (w && typeof w.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
        w.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: msg, msg, kind: 'warn' } }));
      }
    } catch (e) { /* 忽略 */ }
    syncLiveBtn();
  };

  const resetArmOnLiveBtn = () => {
    const btnEl = S.el.btnLive;
    if (!btnEl || btnEl.getAttribute('data-arm') !== '1') return;
    if (S.armTimer) { clearTimeout(S.armTimer); S.armTimer = null; }
    if (typeof S.armReset === 'function') { S.armReset(); return; }
    btnEl.setAttribute('data-arm', '0');
    const baseCls = btnEl.getAttribute('data-idle-cls');
    if (baseCls) btnEl.className = baseCls; else btnEl.classList.remove('armed');
  };

  const closeLiveMenu = () => {
    if (outsideTimer) { clearTimeout(outsideTimer); outsideTimer = null; }
    if (S.liveMenu && S.liveMenu.isConnected) S.liveMenu.remove();
    S.liveMenu = null;
    if (S.liveOutside) { document.removeEventListener('mousedown', S.liveOutside, true); S.liveOutside = null; }
    if (S.liveKeydown) { document.removeEventListener('keydown', S.liveKeydown, true); S.liveKeydown = null; }
    if (!S.alive) {
      clearRunTimers();
      if (liveKick) { clearTimeout(liveKick); liveKick = 0; }
      S.liveBusy = false;
      return;
    }
    syncLiveBtn();
  };

  const startLiveRefresh = async () => {
    if (S.liveBusy || !S.alive) return;
    if (isReplayNow()) { notifyReplayBlocked(); return; }
    const scopeText = scopeTextOf(getScope());
    S.liveBusy = true;
    const btnEl = S.el.btnLive, cfgEl = S.el.btnLiveCfg, t0 = now();
    const setBtn = () => {
      if (!S.alive) { clearRunTimers(); return; }
      if (btnEl) btnEl.textContent = '现算中 ' + Math.round((now() - t0) / 1000) + 's';
    };
    const disarm = () => {
      if (btnEl) { btnEl.disabled = false; btnEl.classList.remove('is-live', 'armed'); btnEl.setAttribute('data-arm', '0'); }
      if (cfgEl) cfgEl.disabled = false;
      syncLiveBtn();
    };
    if (btnEl) {
      btnEl.disabled = true; btnEl.classList.remove('armed'); btnEl.classList.add('is-live'); btnEl.setAttribute('data-arm', '0');
    }
    if (cfgEl) cfgEl.disabled = true;
    setBtn();
    spinTimer = setInterval(setBtn, 1000);
    const before = String(((S.data || {}).meta || {}).generated_at || '');
    const fail = (msg) => { clearRunTimers(); S.liveBusy = false; disarm(); if (S.alive) setStatus(msg, 'err'); };
    let trigger = null;
    try { trigger = await api.post('/api/shell/run-script', { name: 'selection_live_refresh' }); }
    catch (e) { trigger = { __error: errText(e) }; }
    if (!S.alive) { clearRunTimers(); S.liveBusy = false; return; }
    if (trigger && trigger.__error) { fail('触发盘中现算失败：' + trigger.__error); return; }
    if (trigger && trigger.ok === false && trigger.reason !== 'busy') {
      fail('触发失败：' + (trigger.detail || JSON.stringify(trigger))); return;
    }
    setStatus('盘中现算已启动（' + (trigger && trigger.reason === 'busy' ? '接续上一次在跑的' : '后台计算中')
      + '，范围 ' + scopeText + '），预计 2~3 分钟；算完本页自动刷新。', 'ok');
    const deadline = now() + LIVE_TIMEOUT_MS;
    pollTimer = setInterval(async () => {
      if (!S.alive) { clearRunTimers(); return; }
      if (now() > deadline) { fail('盘中现算超时（>10 分钟未见新产物）——查「运行」页 ops_script.log'); return; }
      let j = null;
      try { j = await api.get('/api/selection_live'); } catch (e) { j = null; }
      if (!S.alive) { clearRunTimers(); return; }
      const gen = String(((j || {}).meta || {}).generated_at || '');
      if (!gen || gen === before) return;
      clearRunTimers(); S.liveBusy = false; disarm();
      setStatus('盘中结果已就绪（' + gen + '），正在重载…', 'ok');
      await load();
    }, LIVE_POLL_MS);
  };

  const liveRefresh = async (skipConfirm) => {
    if (S.liveBusy) return;
    if (isReplayNow()) { closeLiveMenu(); notifyReplayBlocked(); return; }
    closeLiveMenu();
    const sc = getScope();
    const shortScope = sc.length === LIVE_GROUPS.length ? ('全部' + sc.length + '组') : (sc.length + '组');
    if (!skipConfirm && typeof armAction === 'function' && S.el.btnLive) {
      const btnEl = S.el.btnLive;
      const baseCls = btnEl.getAttribute('data-idle-cls')
        || btnEl.className.replace(/\s*\barmed\b/g, '').trim() || 'sel-btn sel-split-main';
      btnEl.setAttribute('data-idle-cls', baseCls);
      let started = null;
      armAction(btnEl, idleBtnLabel(sc), '确认现算(' + shortScope + ')？', baseCls, () => { started = startLiveRefresh(); });
      if (started) await started;
      return;
    }
    await startLiveRefresh();
  };

  const commitScope = (draft) => {
    const next = LIVE_GROUPS.filter((g) => draft.has(g));
    if (!next.length) { showToast('至少勾选一个分组'); return null; }
    S.liveScope = next;
    try { localStorage.setItem(LS_LIVE, JSON.stringify(next)); } catch (e) { /* 忽略 */ }
    api.post('/api/selection_prefs', prefsPayload()).catch(() => { /* 忽略 */ });
    resetArmOnLiveBtn();
    return next;
  };

  const openLiveMenu = (anchorEl, y) => {
    if (S.liveBusy) return;
    if (isReplayNow()) { notifyReplayBlocked(); return; }
    if (S.liveMenu) { closeLiveMenu(); return; }
    const draft = new Set(getScope()), m = div('sel-menu');
    m.setAttribute('role', 'dialog');
    m.setAttribute('aria-label', '盘中现算范围');
    m.innerHTML = '<div class="sel-menu-h">盘中现算范围<span class="sel-menu-sub" data-live-cnt></span></div>'
      + '<div class="sel-menu-quick">'
      + '<button type="button" class="sel-preset" data-mquick="all">全选</button>'
      + '<button type="button" class="sel-preset" data-mquick="core">核心(B1/B2/B3/砖)</button></div>'
      + LIVE_GROUPS.map((g) => '<label class="sel-menu-i"><input type="checkbox" data-live-g="'
        + esc(g) + '"' + (draft.has(g) ? ' checked' : '') + '><span>' + esc(g) + '</span></label>').join('')
      + '<div class="sel-menu-f"><button type="button" class="sel-btn" data-mact="save">仅保存范围</button>'
      + '<button type="button" class="sel-btn primary" data-mact="go">开始现算</button></div>';

    const syncMenu = () => {
      const cntEl = m.querySelector('[data-live-cnt]');
      if (cntEl) cntEl.textContent = '已选 ' + draft.size + ' / ' + LIVE_GROUPS.length + ' 组 · 约 2~3 分钟';
      const bAll = m.querySelector('[data-mquick="all"]'), bCore = m.querySelector('[data-mquick="core"]');
      if (bAll) bAll.classList.toggle('on', draft.size === LIVE_GROUPS.length);
      if (bCore) bCore.classList.toggle('on', draft.size === CORE_GROUPS.length && CORE_GROUPS.every((g) => draft.has(g)));
    };
    document.body.append(m);
    syncMenu();
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
    const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
    const mw = m.offsetWidth || 228, mh = m.offsetHeight || 310;
    let left = Number(anchorEl) || 8, top = Number(y) || 8;
    if (anchorEl && typeof anchorEl.getBoundingClientRect === 'function') {
      const rect = anchorEl.getBoundingClientRect();
      left = rect.right - mw; top = rect.bottom + 6;
      if (top + mh > vh - 8 && rect.top - mh - 6 >= 8) top = rect.top - mh - 6;
    }
    m.style.left = Math.max(8, Math.min(left, vw - mw - 8)) + 'px';
    m.style.top = Math.max(8, Math.min(top, vh - mh - 8)) + 'px';
    S.liveMenu = m;
    syncLiveBtn();

    m.addEventListener('change', (ev) => {
      const g = ev.target && ev.target.getAttribute ? ev.target.getAttribute('data-live-g') : '';
      if (!g) return;
      if (ev.target.checked) draft.add(g); else draft.delete(g);
      syncMenu();
    });
    m.addEventListener('click', (ev) => {
      const t = ev.target && ev.target.closest ? ev.target : null;
      if (!t) return;
      const qBtn = t.closest('[data-mquick]');
      if (qBtn) {
        draft.clear();
        (qBtn.getAttribute('data-mquick') === 'core' ? CORE_GROUPS : LIVE_GROUPS).forEach((g) => draft.add(g));
        m.querySelectorAll('input[data-live-g]').forEach((cb) => { cb.checked = draft.has(cb.getAttribute('data-live-g')); });
        syncMenu(); return;
      }
      const actBtn = t.closest('[data-mact]');
      if (!actBtn) return;
      const act = actBtn.getAttribute('data-mact');
      const saved = (act === 'save' || act === 'go') ? commitScope(draft) : null;
      if (!saved) return;
      closeLiveMenu();
      if (act === 'save') showToast('已保存现算范围：' + scopeTextOf(saved));
      else liveRefresh(true);
    });
    const outside = (ev) => {
      if ((S.liveMenu && S.liveMenu.contains(ev.target))
          || (S.el.btnLiveCfg && S.el.btnLiveCfg.contains(ev.target))) return;
      closeLiveMenu();
    };
    const onKey = (ev) => { if (ev.key === 'Escape') closeLiveMenu(); };
    S.liveOutside = outside; S.liveKeydown = onKey;
    document.addEventListener('keydown', onKey, true);
    outsideTimer = setTimeout(() => {
      outsideTimer = null;
      if (S.alive && S.liveMenu === m) document.addEventListener('mousedown', outside, true);
    }, 0);
  };

  const isSolidOffHours = () => {
    const phase = S.livePhase || '';
    return !!(S.liveFrozen || phase === 'post_close_solidified'
      || phase === 'non_trading' || phase === 'pre_open');
  };

  const isSlowPoll = () => {
    const phase = S.livePhase || '';
    if (isSolidOffHours()) return true;
    if (phase === 'intraday' || phase === 'post_close_transition') return false;
    return !isTradingNow();
  };

  const liveQuotes = async (force) => {
    if (!S.alive || !S.el.rows) return;
    const replay = isReplayNow();
    if (!force && replay) return;
    if (!force && quoteAt > 0 && isSolidOffHours()) return;
    const slow = isSlowPoll();
    if (slow && !force && Date.now() - quoteAt < LIVE_IDLE_MS) return;
    quoteAt = Date.now();
    const nodes = S.el.rows.querySelectorAll('[data-code]');
    if (!nodes.length) return;
    const mySeq = ++quoteSeq;
    const codes = [];
    for (let i = 0; i < nodes.length; i++) codes.push(nodes[i].getAttribute('data-code'));
    let j = null;
    try { j = await api.get('/api/selection_quotes?codes=' + encodeURIComponent(codes.join(','))); }
    catch (e) { return; }
    if (!S.alive || !j || mySeq !== quoteSeq) return;
    const q = j.quotes || {}, asof = j.asof || '';
    const prevPhase = S.livePhase, prevFrozen = S.liveFrozen;
    if (j.frozen_close !== undefined) S.liveFrozen = !!j.frozen_close;
    const respPhase = String(j.phase || '');
    if (respPhase && (replay || S.livePhase !== 'post_close_solidified')) {
      if (respPhase === 'post_close') S.livePhase = 'post_close_transition';
      else if (respPhase === 'intraday' || respPhase === 'non_trading' || respPhase === 'pre_open') {
        S.livePhase = respPhase;
      }
    }
    const solidified = !replay && S.livePhase === 'post_close_solidified';
    const trading = S.livePhase === 'intraday' || (!S.livePhase && isTradingNow());
    let hit = 0;
    for (let i = 0; i < nodes.length; i++) {
      const node = nodes[i];
      const code = node.getAttribute('data-code'), row = q[code];
      if (!row) continue;
      const domAlive = node.isConnected !== false;
      const pct = Number(row.pct), last = Number(row.last), pre = Number(row.pre);
      if (!isFinite(pct) || !isFinite(last) || !isFinite(pre)) continue;
      const p5Raw = (row.pct_5m == null || row.pct_5m === '') ? null : Number(row.pct_5m);
      const pct5m = (p5Raw != null && isFinite(p5Raw)) ? p5Raw : null;
      const vrRaw = (row.vr == null || row.vr === '') ? null : Number(row.vr);
      const vr = (vrRaw != null && isFinite(vrRaw)) ? vrRaw : null;
      const vol = Number(row.vol || 0);
      const amt = Number(row.amount || 0);
      const rowObj = (S.view || []).find((x) => x && x.code === code) || null;
      if (!solidified) {
        S.livePct[code] = { pct, pct_5m: pct5m, last, pre, vr, vol, asof };
        if (rowObj) {
          rowObj.pct = pct;
          rowObj.pct_5m = pct5m;
          if (isFinite(last) && last > 0) {
            if ('price' in rowObj) rowObj.price = last;
            if ('close' in rowObj) rowObj.close = last;
          }
          if (vr != null) {
            if (S.mode === 'etf') rowObj.ratio = vr;
            else rowObj.vol_ratio = vr;
          }
          if (S.mode === 'etf' && isFinite(amt) && amt > 0) {
            rowObj.amount_yi = Math.round((amt / 1e8) * 100) / 100;
          }
        }
        if (domAlive) {
          const cell = node.querySelector('[data-k="pct"]');
          if (cell) {
            cell.innerHTML = numCell(pct, 2, true) + (S.viewMode === 'card' ? '' : gapWarnBadge(rowObj, pct));
            cell.title = (trading ? '实时 ' : '收盘 ') + last.toFixed(2)
              + '（昨收 ' + pre.toFixed(2) + '）· ' + asof;
          }
          const pxEl = node.querySelector('[data-k="price"]');
          if (pxEl && isFinite(last) && last > 0) {
            pxEl.innerHTML = numCell(last, S.mode === 'etf' && last < 10 ? 3 : 2, false);
          }
          const vc = node.querySelector('[data-k="vr"]');
          if (vc && vr != null) {
            vc.innerHTML = numCell(vr, 2, false);
            vc.title = (trading ? '盘中实时量比' : '全日量比')
              + '（累计 ' + vol.toFixed(0) + ' 手 / 前20日均量）· ' + asof;
          }
          if (S.mode === 'etf') {
            const amtEl = node.querySelector('.c-amt');
            if (amtEl && isFinite(amt) && amt > 0) {
              amtEl.innerHTML = numCell(amt / 1e8, 2, false);
            }
            if (!vc && amtEl && amtEl.nextElementSibling && vr != null) {
              amtEl.nextElementSibling.innerHTML = numCell(vr, 2, false);
            }
          }
        }
      } else if (pct5m != null) {
        const prev = S.livePct[code];
        S.livePct[code] = Object.assign({}, prev || {}, { pct_5m: pct5m, asof });
      }
      if (domAlive) {
        const p5c = node.querySelector('[data-k="pct_5m"]');
        if (p5c) {
          const disp5 = pct5m != null ? pct5m : (rowObj ? rowObj.pct_5m : null);
          p5c.innerHTML = numCell(disp5, 2, true);
          p5c.title = disp5 != null ? ('近5分钟涨速 · ' + asof) : '';
        }
      }
      hit += 1;
    }
    if (hit || prevPhase !== S.livePhase || prevFrozen !== S.liveFrozen) {
      if (hit && !solidified) S.liveApplied = true;
      if (hit && asof) S.liveAt = asof;
      S.html.stat = '';
      if (S.mode === 'etf' && typeof S.paintEtfStat === 'function') S.paintEtfStat();
      else paintStat();
    }
  };

  const silentReloadEtf = async () => {
    if (!S.alive || S.etfLoading) return;
    quoteSeq += 1;
    const savedScroll = S.el.vp ? S.el.vp.scrollTop : 0;
    S.etfLoading = true;
    try {
      const d = await api.get('/api/selection_etf').catch((e) => ({ __error: errText(e) }));
      if (!S.alive) return;
      S.etf = (d && !d.__error) ? d : { ok: false, rows: [], cats: [], error: (d || {}).__error || '空响应' };
      S.livePct = Object.create(null);
      S.html = Object.create(null);
      if (S.mode === 'etf') {
        syncLiveMeta(S, S.etf);
        if (typeof renderAll === 'function') renderAll();
        if (S.el.vp) S.el.vp.scrollTop = savedScroll;
      }
    } finally {
      S.etfLoading = false;
    }
  };

  const onSimClockChange = async (ev) => {
    if (!S.alive) return;
    syncLiveBtn();
    const next = {
      dateChanged: !!(ev && ev.dateChanged),
      revealChanged: !!(ev && ev.revealChanged),
    };
    if (simBusy) {
      simPending = {
        dateChanged: !!(simPending && simPending.dateChanged) || next.dateChanged,
        revealChanged: !!(simPending && simPending.revealChanged) || next.revealChanged,
      };
      return;
    }
    simBusy = true;
    let cur = next;
    try {
      while (cur && S.alive) {
        if (cur.dateChanged || cur.revealChanged) {
          quoteSeq += 1;
          if (S.mode === 'etf') {
            S.data = null;
            await silentReloadEtf();
          } else {
            S.etf = null;
            S.simKeepScroll = true;
            try { await load(); } finally { S.simKeepScroll = false; }
          }
        } else {
          await liveQuotes(true);
        }
        cur = simPending;
        simPending = null;
      }
    } finally {
      simBusy = false;
    }
  };

  const kickLive = () => {
    if (!S.alive || isReplayNow() || isSlowPoll()) return;
    if (liveKick) clearTimeout(liveKick);
    liveKick = setTimeout(() => {
      liveKick = 0;
      const t = Date.now();
      if (t - liveLast < 2000) return;
      liveLast = t; liveQuotes();
    }, 220);
  };

  S.closeLiveMenu = closeLiveMenu;
  S.syncLiveBtn = syncLiveBtn;
  return { openLiveMenu, closeLiveMenu, liveRefresh, liveQuotes, kickLive, syncLiveBtn, onSimClockChange };
}
