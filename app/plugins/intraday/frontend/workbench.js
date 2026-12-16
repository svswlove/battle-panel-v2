// 顶部吸顶悬浮统一导航栏 + 4 分组工作台（按需懒激活）
import { esc, num, pct, fmtAmount } from './format.js';
import { WORKBENCH_CSS } from './workbench.css.js';

export const WORKBENCH_TABS = [
  { id: 'index', label: '指数与冰点' }, { id: 'sector', label: '板块轨迹' },
  { id: 'evo', label: '进化与研究' }, { id: 'penetration', label: '龙队穿透' },
];

export function injectWorkbenchCss(doc) {
  if (!doc || !doc.head) return;
  let el = doc.head.querySelector('style[data-it-workbench-css]');
  if (!el) {
    el = doc.createElement('style');
    el.setAttribute('data-it-workbench-css', '1');
    doc.head.appendChild(el);
  }
  if (el.textContent !== WORKBENCH_CSS) el.textContent = WORKBENCH_CSS;
}

const pill = (label, val, tone) =>
  '<span class="it-wb-pill' + (tone ? ' ' + tone : '') + '"><span class="k">' + esc(label)
  + '</span><span class="v">' + val + '</span></span>';
const PANIC_TONE = { ice: 'tone-danger', cold: 'tone-danger', hot: 'tone-warn', warm: 'tone-up' };

export function summaryStripHtml(data = {}, panicCls = {}) {
  const p = data.panic, bt = data.breadth && data.breadth.today;
  const to = data.intraday && (data.intraday.market_turnover || data.intraday.turnover);
  const amt = (bt && bt.amount != null) ? bt.amount : (to ? to.total_amount : null);
  const lv = data.amv;
  const em = (v, cls) => (v != null ? '<em class="' + cls + '">' + esc(Number(v)) + '</em>' : '<span class="it-v-sep">—</span>');

  const pPill = p && p.ok
    ? pill('恐慌', esc(num(p.value, 1) + ' ' + (p.state || '')), PANIC_TONE[panicCls[p.state] || 'normal'] || 'tone-accent')
    : pill('恐慌', '—', '');

  const bPill = bt && (bt.up != null || bt.down != null)
    ? pill('涨跌', em(bt.up, 'it-v-up') + '<span class="it-v-sep"> / </span>' + em(bt.down, 'it-v-dn')
      + (bt.limit_up != null ? '<span class="it-v-sep"> · 停</span>' + em(bt.limit_up, 'it-v-up')
        + '<span class="it-v-sep">/</span>' + em(bt.limit_down, 'it-v-dn') : ''), '')
    : pill('涨跌', '—', '');

  let tPill = pill('成交', '—', '');
  if (amt != null) {
    const prevOk = to && to.prev_time_source === 'qmt-1m' && to.prev_same_time_diff_pct != null;
    const diff = prevOk ? (' (' + pct(to.prev_same_time_diff_pct) + ')') : '';
    const tone = prevOk ? (Number(to.prev_same_time_diff_pct) >= 0 ? 'tone-up' : 'tone-down') : '';
    tPill = pill('成交', esc(fmtAmount(amt) + diff), tone);
  }

  let aPill = pill('AMV', '—', '');
  if (lv && lv.all && lv.all.amv_pct != null) {
    const holdN = Array.isArray(lv.holdings) ? lv.holdings.length : 0;
    const tone = lv.stale ? 'tone-warn' : (Number(lv.all.amv_pct) >= 0 ? 'tone-up' : 'tone-down');
    aPill = pill('AMV', esc(pct(lv.all.amv_pct) + (holdN ? (' · 持' + holdN) : '')), tone);
  }
  return pPill + bPill + tPill + aPill;
}

export function createState(host, opts = {}) {
  const tabs = Array.isArray(opts.tabs) && opts.tabs.length ? opts.tabs : WORKBENCH_TABS;
  const defaultTab = tabs.some((t) => t.id === opts.defaultTab) ? opts.defaultTab : tabs[0].id;
  const doc = (host && host.ownerDocument) || document;
  const mk = (tag, cls, attrs) => {
    const el = doc.createElement(tag);
    if (cls) el.className = cls;
    if (attrs) Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    return el;
  };
  const root = mk('section', 'it-wb', { 'aria-label': '盘中分组工作台' });
  const nav = mk('div', 'it-wb-nav'), stripEl = mk('div', 'it-wb-strip'), stageEl = mk('div', 'it-wb-stage');
  const tabsEl = mk('div', 'it-wb-tabs', { role: 'tablist', 'aria-label': '盘中视图分组' });
  const buttons = new Map(), panelEls = new Map(), panelNodes = opts.panels || {};

  tabs.forEach((tab) => {
    const btn = mk('button', 'it-wb-tab', {
      role: 'tab', 'data-wb-tab': tab.id, 'aria-selected': tab.id === defaultTab ? 'true' : 'false',
    });
    btn.type = 'button';
    btn.append(mk('span', 'it-wb-dot', { 'aria-hidden': 'true' }), doc.createTextNode(tab.label));
    tabsEl.appendChild(btn); buttons.set(tab.id, btn);

    const panel = mk('div', 'it-wb-panel', { role: 'tabpanel', 'data-wb-panel': tab.id });
    panel.hidden = tab.id !== defaultTab;
    const node = panelNodes[tab.id];
    if (node) (Array.isArray(node) ? node : [node]).forEach((n) => { if (n) panel.appendChild(n); });
    stageEl.appendChild(panel); panelEls.set(tab.id, panel);
  });

  nav.append(tabsEl, stripEl); root.append(nav, stageEl);
  if (host) { host.textContent = ''; host.appendChild(root); }

  return {
    host, root, nav, stripEl, tabsEl, stageEl, tabs, buttons, panelEls,
    activeTab: defaultTab, activated: new Set([defaultTab]),
    onActivate: typeof opts.onActivate === 'function' ? opts.onActivate : null,
    ac: null, _lastStripHtml: '',
  };
}

export function bind(st) {
  if (!st || !st.tabsEl) return;
  unbind(st);
  st.ac = typeof AbortController === 'function' ? new AbortController() : null;
  st.tabsEl.addEventListener('click', (e) => {
    const btn = e.target && e.target.closest ? e.target.closest('[data-wb-tab]') : null;
    if (btn) activateTab(st, btn.getAttribute('data-wb-tab'));
  }, st.ac ? { signal: st.ac.signal } : undefined);
}

export const unbind = (st) => { if (st && st.ac) { st.ac.abort(); st.ac = null; } };

export function activateTab(st, tabId, opts = {}) {
  if (!st || !st.panelEls || !st.panelEls.has(tabId)) return false;
  const firstMount = !st.activated.has(tabId), changed = st.activeTab !== tabId;
  st.activeTab = tabId; st.activated.add(tabId);
  st.buttons.forEach((btn, id) => btn.setAttribute('aria-selected', id === tabId ? 'true' : 'false'));
  st.panelEls.forEach((panel, id) => { panel.hidden = id !== tabId; });
  if ((changed || firstMount || opts.force) && st.onActivate) {
    st.onActivate(tabId, { firstMount, changed, force: !!opts.force });
  }
  return true;
}

export const isTabActive = (st, tabId) => !!(st && st.activeTab === tabId);
export const hasActivated = (st, tabId) => !!(st && st.activated && st.activated.has(tabId));

export function renderSummary(st, data, panicCls = {}) {
  if (!st || !st.stripEl) return;
  const html = summaryStripHtml(data, panicCls);
  if (st._lastStripHtml === html) return;
  st._lastStripHtml = html;
  st.stripEl.innerHTML = html;
}
