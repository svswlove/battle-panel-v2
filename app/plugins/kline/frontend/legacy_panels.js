// K 线弹窗 · 左侧列表卡 / F10 卡与相邻票预取（2026-10-28）。

const LIST_KEY = 'v2.kline.listOpen';
const F10_KEY = 'v2.kline.f10Open';
const NARROW_BP = 980;
const PREFETCH_TTL = 45000;
const KLP_TTL = 60000;

let curList = null;
let _mountAttr = 'data-kline-legacy-mount';
let _showChartShield = () => {};
const _prefetched = {};
let _pfTimer = 0;
let klpPct = null;
let klpPctAt = 0;

function initPanelsConfig(cfg) {
  if (cfg && cfg.mountAttr) _mountAttr = cfg.mountAttr;
  if (cfg && typeof cfg.showChartShield === 'function') _showChartShield = cfg.showChartShield;
}

function setPanelList(list) {
  curList = list;
}

function lsBool(key, dflt) {
  try {
    const v = localStorage.getItem(key);
    return v == null ? dflt : v === '1';
  } catch (e) { return dflt; }
}

function lsSet(key, on) {
  try { localStorage.setItem(key, on ? '1' : '0'); } catch (e) { /* 隐私模式不致命 */ }
}

function isNarrowViewport() {
  return typeof window !== 'undefined' && window.innerWidth <= NARROW_BP;
}
function listWanted() {
  if (isNarrowViewport()) {
    try { if (localStorage.getItem(LIST_KEY) == null) return false; } catch (e) { return false; }
  }
  return lsBool(LIST_KEY, true);
}
function f10Wanted() {
  if (isNarrowViewport()) {
    try { if (localStorage.getItem(F10_KEY) == null) return false; } catch (e) { return false; }
  }
  return lsBool(F10_KEY, true);
}

function applyListState() {
  const m = document.getElementById('klineModal');
  const p = document.getElementById('kListPanel');
  const btn = document.getElementById('btnListToggle');
  if (!m || !p || !btn) return;
  const has = !!(curList && curList.length > 1);
  const open = has && listWanted() && !(isNarrowViewport() && f10Wanted());
  p.classList.toggle('open', open);
  m.classList.toggle('with-list', open);
  p.setAttribute('aria-hidden', open ? 'false' : 'true');
  btn.classList.toggle('on', open);
  btn.disabled = !has;
  btn.title = has ? '列表卡片：开/关（共 ' + curList.length + ' 只，可上下键切票）' : '当前没有列表上下文';
}

function applyF10State() {
  const m = document.getElementById('klineModal');
  const p = document.getElementById('kF10Panel');
  const btn = document.getElementById('btnF10Toggle');
  if (!m || !p || !btn) return;
  const open = f10Wanted();
  p.classList.toggle('kfp-collapsed', !open);
  m.classList.toggle('no-f10', !open);
  btn.classList.toggle('on', open);
}

function curCodeFromTitle() {
  const t = document.getElementById('klineTitle');
  const m = t && /([0-9]{6}\.(?:SH|SZ|BJ|TI))/i.exec(t.textContent || '');
  return m ? m[1].toUpperCase() : '';
}

function syncKListActive(scroll) {
  const body = document.querySelector('#kListPanel .klp-body');
  if (!body) return;
  const code = curCodeFromTitle();
  const items = body.querySelectorAll('.klp-item');
  let idx = -1;
  for (let i = 0; i < items.length; i++) {
    const on = items[i].getAttribute('data-code') === code;
    items[i].classList.toggle('on', on);
    if (on) idx = i;
    if (on && scroll) { try { items[i].scrollIntoView({ block: 'nearest' }); } catch (e) { /* 忽略 */ } }
  }
  const cnt = document.querySelector('#kListPanel .klp-count');
  if (cnt) cnt.textContent = items.length ? (idx >= 0 ? (idx + 1) : '-') + '/' + items.length : '';
  schedulePrefetch();
}

function prefetchAround() {
  if (!curList || curList.length < 3) return;
  const cur = curCodeFromTitle();
  let idx = -1;
  for (let i = 0; i < curList.length; i++) {
    if (curList[i] && curList[i].code === cur) { idx = i; break; }
  }
  if (idx < 0) return;
  const next = curList[idx + 1];
  const picks = (next && next.code) ? [next.code] : [];
  picks.forEach(function (code, k) {
    if (Date.now() - (_prefetched[code] || 0) < PREFETCH_TTL) return;
    _prefetched[code] = Date.now();
    setTimeout(function () {
      const m = document.getElementById('klineModal');
      if (!m || m.style.display !== 'flex') return;
      try {
        fetch('/api/kline/' + encodeURIComponent(code) + '?period=d&limit=240&mf_lookback=20', { cache: 'no-store' })
          .catch(function () { /* 忽略 */ });
        fetch('/api/kline/' + encodeURIComponent(code) + '/xdxr', { cache: 'no-store' })
          .catch(function () { /* 同上 */ });
      } catch (e) { /* 同上 */ }
    }, 300 + k * 150);
  });
}

function schedulePrefetch() {
  if (_pfTimer) clearTimeout(_pfTimer);
  _pfTimer = setTimeout(function () { _pfTimer = 0; prefetchAround(); }, 250);
}

function ensureKlpPct() {
  if (klpPct && (Date.now() - klpPctAt) < KLP_TTL) return Promise.resolve(klpPct);
  klpPct = {};
  klpPctAt = Date.now();
  return fetch('/api/p/watchlist/enriched', { cache: 'no-store' })
    .then(function (r) { return r.json(); })
    .then(function (d) {
      (d && d.items || []).forEach(function (it) {
        const q = (it && it.quote) || {};
        if (it && it.code && q.change_pct != null && isFinite(Number(q.change_pct))) {
          klpPct[it.code] = Number(q.change_pct);
        }
      });
      return klpPct;
    })
    .catch(function () { return klpPct; });
}

function renderKList() {
  const body = document.querySelector('#kListPanel .klp-body');
  const cnt = document.querySelector('#kListPanel .klp-count');
  if (!body) return;
  body.textContent = '';
  if (cnt) cnt.textContent = (curList && curList.length > 1) ? curList.length + ' 只' : '';
  if (curList && curList.length > 1) {
    const frag = document.createDocumentFragment();
    for (let i = 0; i < curList.length; i++) {
      const it = curList[i] || {};
      const b = document.createElement('button');
      b.className = 'klp-item';
      b.setAttribute('data-code', it.code);
      b.title = (it.name || '') + ' ' + (it.code || '');
      const nm = document.createElement('span');
      nm.className = 'klp-nm';
      nm.textContent = it.name || it.code || '';
      const cd = document.createElement('span');
      const v = (klpPct && it.code in klpPct) ? klpPct[it.code] : null;
      cd.textContent = (v == null) ? '' : ((v > 0 ? '+' : '') + v.toFixed(2) + '%');
      cd.className = 'klp-cd' + (v == null ? '' : (v > 0 ? ' up' : (v < 0 ? ' down' : ' flat')));
      b.appendChild(nm);
      b.appendChild(cd);
      b.addEventListener('click', function () {
        const app = window.KLineApp;
        if (!app || typeof app.open !== 'function') return;
        _showChartShield((it.name ? it.name + ' ' : '') + (it.code || ''), 0);
        app.open(it.code, it.name || '', curList);
      });
      frag.appendChild(b);
    }
    body.appendChild(frag);
  }
  syncKListActive(true);
  applyListState();
}

function bindPanels() {
  const m = document.getElementById('klineModal');
  if (!m || m.getAttribute(_mountAttr) !== '1') return;
  if (m.dataset.panels === '1') return;
  m.dataset.panels = '1';
  const lb = document.getElementById('btnListToggle');
  const fb = document.getElementById('btnF10Toggle');
  if (lb) lb.addEventListener('click', function () {
    if (!curList || curList.length < 2) return;
    const nextOpen = !listWanted();
    lsSet(LIST_KEY, nextOpen);
    if (nextOpen && isNarrowViewport() && f10Wanted()) {
      lsSet(F10_KEY, false);
      applyF10State();
    }
    applyListState();
  });
  if (fb) fb.addEventListener('click', function () {
    const nextOpen = !f10Wanted();
    lsSet(F10_KEY, nextOpen);
    if (nextOpen && isNarrowViewport() && listWanted()) {
      lsSet(LIST_KEY, false);
      applyListState();
    }
    applyF10State();
  });
  const title = document.getElementById('klineTitle');
  if (title) {
    new MutationObserver(function () { syncKListActive(true); }).observe(title, {
      childList: true, characterData: true, subtree: true,
    });
  }
  applyListState();
  applyF10State();
  if (typeof window !== 'undefined' && !window.__klineNarrowResizeBound) {
    window.__klineNarrowResizeBound = true;
    window.addEventListener('resize', function () {
      const modal = document.getElementById('klineModal');
      if (modal && modal.style.display === 'flex') {
        applyListState();
        applyF10State();
      }
    });
  }
}

export { initPanelsConfig, setPanelList, ensureKlpPct, renderKList, bindPanels };
