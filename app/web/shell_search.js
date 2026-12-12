// 壳层搜索面板：最近搜索、防抖 POST /api/shell/search、分区渲染与键盘关闭
import { esc } from './shared/format.js';
import { isBattleQuery } from './shell_battle_eva.js';

const LS_RECENT = 'shell_recent_v1';
const SEARCH_LIMIT = 12;
const RECENT_MAX = 8;

export function searchKindOf(item) {
  const code = String((item && item.code) || '');
  const isSector = (item && item.kind === '板块') || code.slice(0, 3) === '880' || code.slice(0, 3) === '881';
  return isSector ? 'sector' : 'stock';
}

export function bindSearchController({ el, onPickItem, closeSettings, onBattleQuery, onBattleLaunch }) {
  const searchState = { timer: null, seq: 0 };

  function recentSearches() {
    try { return JSON.parse(localStorage.getItem(LS_RECENT) || '[]') || []; } catch (err) { return []; }
  }

  function pushRecent(item) {
    const list = recentSearches().filter(function (x) { return x.code !== item.code; });
    list.unshift(item);
    try { localStorage.setItem(LS_RECENT, JSON.stringify(list.slice(0, RECENT_MAX))); } catch (err) { /* 忽略 */ }
  }

  function searchRow(item) {
    return '<div class="sp-i" data-ctx="' + searchKindOf(item) + '" data-code="' + esc(item.code) + '" data-name="' + esc(item.name)
      + '" data-kind="' + esc(item.kind || '') + '">'
      + '<span class="sp-n">' + esc(item.name) + '</span>'
      + '<span class="sp-c">' + esc(item.code) + '</span>'
      + '<span class="sp-k">' + esc(item.kind || '') + '</span></div>';
  }

  function renderSearchRecent() {
    if (!el.sBody) return;
    const list = recentSearches();
    el.sBody.innerHTML = list.length
      ? ('<div class="sp-sec">最近搜索</div>' + list.map(searchRow).join(''))
      : '<p class="sp-empty">输入代码、名称或拼音首字母</p>';
  }

  function renderSearchResult(payload) {
    if (!el.sBody) return;
    const stocks = (payload && payload.stocks) || [];
    const sectors = (payload && payload.sectors) || [];
    if (!stocks.length && !sectors.length) {
      el.sBody.innerHTML = '<p class="sp-empty">没有匹配结果</p>';
      return;
    }
    let html = '';
    if (stocks.length) html += '<div class="sp-sec">股票 / ETF</div>' + stocks.map(searchRow).join('');
    if (sectors.length) html += '<div class="sp-sec">板块</div>' + sectors.map(searchRow).join('');
    el.sBody.innerHTML = html;
  }

  async function runSearch(q) {
    const seq = ++searchState.seq;
    if (!q) { renderSearchRecent(); return; }
    const loadTimer = setTimeout(function () {
      if (seq === searchState.seq && el.sBody) {
        el.sBody.innerHTML = '<div class="sp-loading"><i></i><span>正在搜索…</span></div>';
      }
    }, 150);
    try {
      const res = await fetch('/api/shell/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ q: q, limit: SEARCH_LIMIT }),
      });
      const data = await res.json();
      clearTimeout(loadTimer);
      if (seq !== searchState.seq) return;
      renderSearchResult(data);
    } catch (err) {
      clearTimeout(loadTimer);
      if (seq !== searchState.seq) return;
      if (el.sBody) el.sBody.innerHTML = '<p class="sp-empty">搜索失败：' + esc(err.message) + '</p>';
    }
  }

  function openSearch() {
    if (!el.sPanel) return;
    el.sPanel.hidden = false;
    if (el.sInput) { el.sInput.value = ''; el.sInput.focus(); }
    renderSearchRecent();
    document.addEventListener('mousedown', onSearchOutside, true);
  }

  function closeSearch() {
    if (el.sPanel) el.sPanel.hidden = true;
    document.removeEventListener('mousedown', onSearchOutside, true);
    if (typeof onBattleQuery === 'function') onBattleQuery(false);
  }

  function onSearchOutside(event) {
    if (!el.sPanel || el.sPanel.hidden) return;
    if (el.sPanel.contains(event.target)) return;
    const target = event.target;
    if (target && typeof target.closest === 'function' && (target.closest('#rail-search') || target.closest('#eva-battle-overlay'))) return;
    closeSearch();
  }

  function toggleSearch() {
    if (el.sPanel && !el.sPanel.hidden) closeSearch(); else openSearch();
  }

  if (el.railSearch) el.railSearch.addEventListener('click', toggleSearch);
  if (el.sClose) el.sClose.addEventListener('click', closeSearch);
  if (el.sInput) {
    el.sInput.addEventListener('input', function () {
      if (searchState.timer) clearTimeout(searchState.timer);
      const q = el.sInput.value.trim();
      if (isBattleQuery(q)) {
        searchState.seq += 1;
        if (el.sBody) {
          el.sBody.innerHTML = '<div class="sp-sec">⚠ EMERGENCY PROTOCOL</div>'
            + '<div class="sp-i sp-battle" data-battle="1">'
            + '<span class="sp-n">🚀 BATTLE · 星河巡航紧急启航</span>'
            + '<span class="sp-c">EVA-01</span>'
            + '<span class="sp-k">按 Enter 出击</span></div>';
        }
        if (typeof onBattleQuery === 'function') onBattleQuery(true);
        return;
      }
      if (typeof onBattleQuery === 'function') onBattleQuery(false);
      searchState.timer = setTimeout(function () { runSearch(q); }, 180);
    });
    el.sInput.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && isBattleQuery(el.sInput.value)) {
        event.preventDefault();
        closeSearch();
        if (typeof onBattleLaunch === 'function') onBattleLaunch();
      }
    });
  }
  if (el.sBody) {
    el.sBody.addEventListener('click', function (event) {
      const row = event.target && event.target.closest ? event.target.closest('.sp-i') : null;
      if (!row) return;
      if (row.getAttribute('data-battle') === '1') {
        closeSearch();
        if (typeof onBattleLaunch === 'function') onBattleLaunch();
        return;
      }
      onPickItem({
        code: row.getAttribute('data-code'),
        name: row.getAttribute('data-name'),
        kind: row.getAttribute('data-kind'),
      }, { pushRecent, closeSearch });
    });
  }
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      if (el.sPanel && !el.sPanel.hidden) closeSearch();
      else closeSettings();
    }
  });

  return { openSearch, closeSearch, toggleSearch };
}
