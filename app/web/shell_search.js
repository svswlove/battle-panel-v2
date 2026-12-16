// 壳层搜索面板：最近搜索、防抖 POST /api/shell/search、分区渲染与键盘关闭
import { esc } from './shared/format.js';
import { isBattleQuery } from './shell_battle_eva.js';

const LS_RECENT = 'shell_recent_v1';
const SEARCH_LIMIT = 12;
const RECENT_MAX = 8;

export function searchKindOf(item) {
  const code = String(item?.code || '');
  return (item?.kind === '板块' || code.startsWith('880') || code.startsWith('881')) ? 'sector' : 'stock';
}

export function bindSearchController({ el, onPickItem, closeSettings, onBattleQuery, onBattleLaunch }) {
  const st = { timer: null, seq: 0, showingRecent: false, inFlight: false };
  const doc = typeof document !== 'undefined' ? document : null;
  const clearTimer = () => { if (st.timer) { clearTimeout(st.timer); st.timer = null; } };

  const recentSearches = () => { try { return JSON.parse(localStorage.getItem(LS_RECENT) || '[]') || []; } catch { return []; } };
  const pushRecent = (item) => {
    const list = [item, ...recentSearches().filter((x) => x.code !== item.code)].slice(0, RECENT_MAX);
    try { localStorage.setItem(LS_RECENT, JSON.stringify(list)); } catch {}
  };
  const searchRow = (it) =>
    `<div class="sp-i" data-ctx="${searchKindOf(it)}" data-code="${esc(it.code)}" data-name="${esc(it.name)}" data-kind="${esc(it.kind || '')}">`
    + `<span class="sp-n">${esc(it.name)}</span><span class="sp-c">${esc(it.code)}</span><span class="sp-k">${esc(it.kind || '')}</span></div>`;

  function firstNonBattleRow() {
    if (!el.sBody) return null;
    if (typeof el.sBody.querySelectorAll === 'function') {
      for (const r of el.sBody.querySelectorAll('.sp-i')) {
        if (r?.getAttribute?.('data-battle') !== '1') return r;
      }
      return null;
    }
    const r = el.sBody.querySelector?.('.sp-i:not([data-battle="1"])');
    return r?.getAttribute?.('data-battle') !== '1' ? (r || null) : null;
  }

  function selectRow(row) {
    if (!row) return false;
    if (row.getAttribute('data-battle') === '1') { closeSearch(); onBattleLaunch?.(); return true; }
    onPickItem({ code: row.getAttribute('data-code'), name: row.getAttribute('data-name'), kind: row.getAttribute('data-kind') }, { pushRecent, closeSearch });
    return true;
  }

  function renderSearchRecent() {
    if (!el.sBody) return;
    st.showingRecent = true;
    const list = recentSearches();
    el.sBody.innerHTML = list.length ? `<div class="sp-sec">最近搜索</div>${list.map(searchRow).join('')}` : '<p class="sp-empty">输入代码、名称或拼音首字母</p>';
  }

  function renderSearchResult(payload) {
    if (!el.sBody) return;
    st.showingRecent = false;
    const stocks = payload?.stocks || [], sectors = payload?.sectors || [];
    if (!stocks.length && !sectors.length) { el.sBody.innerHTML = '<p class="sp-empty">没有匹配结果</p>'; return; }
    el.sBody.innerHTML = (stocks.length ? `<div class="sp-sec">股票 / ETF / 外盘</div>${stocks.map(searchRow).join('')}` : '')
      + (sectors.length ? `<div class="sp-sec">板块</div>${sectors.map(searchRow).join('')}` : '');
  }

  async function runSearch(q) {
    const seq = ++st.seq;
    if (!q) { st.inFlight = false; renderSearchRecent(); return; }
    st.inFlight = true;
    const loadTimer = setTimeout(() => {
      if (seq === st.seq && el.sBody) { st.showingRecent = false; el.sBody.innerHTML = '<div class="sp-loading"><i></i><span>正在搜索…</span></div>'; }
    }, 150);
    try {
      const res = await fetch('/api/shell/search', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q, limit: SEARCH_LIMIT }) });
      const data = await res.json();
      clearTimeout(loadTimer);
      if (seq !== st.seq) return;
      st.inFlight = false;
      renderSearchResult(data);
    } catch (err) {
      clearTimeout(loadTimer);
      if (seq !== st.seq) return;
      st.inFlight = st.showingRecent = false;
      if (el.sBody) el.sBody.innerHTML = `<p class="sp-empty">搜索失败：${esc(err.message)}</p>`;
    }
  }

  function onSearchOutside(e) {
    if (!el.sPanel || el.sPanel.hidden || el.sPanel.contains(e.target)) return;
    if (e.target?.closest?.('#rail-search') || e.target?.closest?.('#eva-battle-overlay')) return;
    closeSearch();
  }

  function openSearch() {
    if (!el.sPanel) return;
    el.sPanel.hidden = false;
    if (el.sInput) { el.sInput.value = ''; el.sInput.focus(); }
    renderSearchRecent();
    doc?.addEventListener('mousedown', onSearchOutside, true);
  }

  function closeSearch() {
    clearTimer();
    st.inFlight = false;
    if (el.sPanel) el.sPanel.hidden = true;
    doc?.removeEventListener('mousedown', onSearchOutside, true);
    onBattleQuery?.(false);
  }

  const toggleSearch = () => (el.sPanel && !el.sPanel.hidden ? closeSearch() : openSearch());

  el.railSearch?.addEventListener('click', toggleSearch);
  el.sClose?.addEventListener('click', closeSearch);
  if (el.sInput) {
    el.sInput.addEventListener('input', () => {
      clearTimer();
      const q = el.sInput.value.trim();
      if (isBattleQuery(q)) {
        st.seq += 1; st.inFlight = st.showingRecent = false;
        if (el.sBody) {
          el.sBody.innerHTML = '<div class="sp-sec">⚠ EMERGENCY PROTOCOL</div>'
            + '<div class="sp-i sp-battle" data-battle="1"><span class="sp-n">🚀 BATTLE · 星河巡航紧急启航</span><span class="sp-c">EVA-01</span><span class="sp-k">按 Enter 出击</span></div>';
        }
        onBattleQuery?.(true);
        return;
      }
      onBattleQuery?.(false);
      st.timer = setTimeout(() => { st.timer = null; runSearch(q); }, 180);
    });
    el.sInput.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' || e.isComposing) return;
      if (isBattleQuery(el.sInput.value)) { e.preventDefault(); closeSearch(); onBattleLaunch?.(); return; }
      const q = String(el.sInput.value || '').trim();
      const firstRow = firstNonBattleRow();
      if (firstRow && !(st.showingRecent && q)) { e.preventDefault(); clearTimer(); selectRow(firstRow); return; }
      if (q && (st.showingRecent || st.timer || st.inFlight)) {
        e.preventDefault(); clearTimer();
        runSearch(q).then(() => { if (!el.sPanel?.hidden) { const hit = firstNonBattleRow(); if (hit) selectRow(hit); } });
      }
    });
  }
  el.sBody?.addEventListener('click', (e) => selectRow(e.target?.closest?.('.sp-i') || null));
  doc?.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { if (el.sPanel && !el.sPanel.hidden) closeSearch(); else closeSettings(); }
  });

  return { openSearch, closeSearch, toggleSearch };
}
