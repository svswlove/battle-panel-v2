// 底段「标签化盘中工作台」：顶部轻量摘要条 + 5 个分段 Tab（按需懒激活）。

import { esc, num, pct, fmtAmount } from './format.js';
import { WORKBENCH_CSS } from './workbench.css.js';

export const WORKBENCH_TABS = [
  { id: 'sector', label: '板块轨迹' },
  { id: 'panic', label: '恐慌冰点' },
  { id: 'evo', label: '盘中进化' },
  { id: 'research', label: '个股研究' },
  { id: 'audit', label: '盘口审计' },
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

function pillHtml(label, val, tone) {
  return '<span class="it-wb-pill' + (tone ? ' ' + tone : '') + '">'
    + '<span class="k">' + esc(label) + '</span>'
    + '<span class="v">' + val + '</span></span>';
}

export function summaryStripHtml(data = {}, panicCls = {}) {
  const pills = [];
  const p = data.panic;
  if (p && p.ok) {
    const st = panicCls[p.state] || 'normal';
    const tone = (st === 'ice' || st === 'cold') ? 'tone-danger'
      : (st === 'hot' ? 'tone-warn' : (st === 'warm' ? 'tone-up' : 'tone-accent'));
    pills.push(pillHtml('恐慌', esc(num(p.value, 1) + ' ' + (p.state || '')), tone));
  } else {
    pills.push(pillHtml('恐慌', '—', ''));
  }

  const bt = data.breadth && data.breadth.today ? data.breadth.today : null;
  if (bt && (bt.up != null || bt.down != null)) {
    const up = bt.up != null ? Number(bt.up) : null;
    const dn = bt.down != null ? Number(bt.down) : null;
    const tone = (up != null && dn != null) ? (up >= dn ? 'tone-up' : 'tone-down') : '';
    const lu = bt.limit_up != null ? (' · 停' + esc(bt.limit_up) + '/' + esc(bt.limit_down ?? '—')) : '';
    pills.push(pillHtml('涨跌', esc((up ?? '—') + ' / ' + (dn ?? '—')) + lu, tone));
  } else {
    pills.push(pillHtml('涨跌', '—', ''));
  }

  const to = data.intraday && data.intraday.turnover ? data.intraday.turnover : null;
  const amt = (bt && bt.amount != null) ? bt.amount : (to ? to.total_amount : null);
  if (amt != null) {
    const prevOk = to && to.prev_time_source === 'qmt-1m' && to.prev_same_time_diff_pct != null;
    const diff = prevOk ? (' (' + pct(to.prev_same_time_diff_pct) + ')') : '';
    const tone = prevOk ? (Number(to.prev_same_time_diff_pct) >= 0 ? 'tone-up' : 'tone-down') : '';
    pills.push(pillHtml('成交', esc(fmtAmount(amt) + diff), tone));
  } else {
    pills.push(pillHtml('成交', '—', ''));
  }

  const lv = data.amv;
  if (lv && lv.all && lv.all.amv_pct != null) {
    const holdN = Array.isArray(lv.holdings) ? lv.holdings.length : 0;
    const tone = lv.stale ? 'tone-warn' : (Number(lv.all.amv_pct) >= 0 ? 'tone-up' : 'tone-down');
    pills.push(pillHtml('AMV', esc(pct(lv.all.amv_pct) + (holdN ? (' · 持' + holdN) : '')), tone));
  } else {
    pills.push(pillHtml('AMV', '—', ''));
  }

  const d = data.intraday;
  const sigN = d && Array.isArray(d.signals) ? d.signals.length : null;
  if (d) {
    pills.push(pillHtml('信号', esc((sigN != null ? sigN : 0) + ' 条'), ''));
  }
  return pills.join('');
}

export function createState(host, opts = {}) {
  const tabs = Array.isArray(opts.tabs) && opts.tabs.length ? opts.tabs : WORKBENCH_TABS;
  const defaultTab = tabs.some((t) => t.id === opts.defaultTab) ? opts.defaultTab : tabs[0].id;
  const doc = (host && host.ownerDocument) || document;

  const root = doc.createElement('section');
  root.className = 'it-wb pv-card';
  root.setAttribute('aria-label', '盘中研究工作台');

  const head = doc.createElement('div');
  head.className = 'it-wb-head';

  const stripEl = doc.createElement('div');
  stripEl.className = 'it-wb-strip';

  const tabsEl = doc.createElement('div');
  tabsEl.className = 'it-wb-tabs';
  tabsEl.setAttribute('role', 'tablist');
  tabsEl.setAttribute('aria-label', '盘中分析维度');

  const stageEl = doc.createElement('div');
  stageEl.className = 'it-wb-stage';

  const buttons = new Map();
  const panelEls = new Map();
  const panelNodes = opts.panels || {};

  tabs.forEach((tab) => {
    const btn = doc.createElement('button');
    btn.type = 'button';
    btn.className = 'it-wb-tab';
    btn.setAttribute('role', 'tab');
    btn.setAttribute('data-wb-tab', tab.id);
    btn.setAttribute('aria-selected', tab.id === defaultTab ? 'true' : 'false');
    const dot = doc.createElement('span');
    dot.className = 'it-wb-dot';
    dot.setAttribute('aria-hidden', 'true');
    btn.append(dot, doc.createTextNode(tab.label));
    tabsEl.appendChild(btn);
    buttons.set(tab.id, btn);

    const panel = doc.createElement('div');
    panel.className = 'it-wb-panel';
    panel.setAttribute('role', 'tabpanel');
    panel.setAttribute('data-wb-panel', tab.id);
    panel.hidden = tab.id !== defaultTab;
    const contentNode = panelNodes[tab.id];
    if (contentNode) {
      if (Array.isArray(contentNode)) {
        contentNode.forEach((n) => { if (n) panel.appendChild(n); });
      } else {
        panel.appendChild(contentNode);
      }
    }
    stageEl.appendChild(panel);
    panelEls.set(tab.id, panel);
  });

  head.append(stripEl, tabsEl);
  root.append(head, stageEl);
  if (host) {
    host.textContent = '';
    host.appendChild(root);
  }

  return {
    host,
    root,
    stripEl,
    tabsEl,
    stageEl,
    tabs,
    buttons,
    panelEls,
    activeTab: defaultTab,
    activated: new Set([defaultTab]),
    onActivate: typeof opts.onActivate === 'function' ? opts.onActivate : null,
    ac: null,
    _lastStripHtml: '',
  };
}

export function bind(st) {
  if (!st || !st.tabsEl) return;
  unbind(st);
  const AC = typeof AbortController === 'function' ? AbortController : null;
  st.ac = AC ? new AC() : null;
  const sig = st.ac ? { signal: st.ac.signal } : undefined;
  st.tabsEl.addEventListener('click', (e) => {
    const btn = e.target && e.target.closest ? e.target.closest('[data-wb-tab]') : null;
    if (!btn) return;
    activateTab(st, btn.getAttribute('data-wb-tab'));
  }, sig);
}

export function unbind(st) {
  if (!st) return;
  if (st.ac) {
    st.ac.abort();
    st.ac = null;
  }
}

export function activateTab(st, tabId, opts = {}) {
  if (!st || !st.panelEls || !st.panelEls.has(tabId)) return false;
  const firstMount = !st.activated.has(tabId);
  const changed = st.activeTab !== tabId;
  st.activeTab = tabId;
  st.activated.add(tabId);

  st.buttons.forEach((btn, id) => {
    btn.setAttribute('aria-selected', id === tabId ? 'true' : 'false');
  });
  st.panelEls.forEach((panel, id) => {
    panel.hidden = id !== tabId;
  });

  if ((changed || firstMount || opts.force) && st.onActivate) {
    st.onActivate(tabId, { firstMount, changed, force: !!opts.force });
  }
  return true;
}

export function isTabActive(st, tabId) {
  return !!(st && st.activeTab === tabId);
}

export function hasActivated(st, tabId) {
  return !!(st && st.activated && st.activated.has(tabId));
}

export function renderSummary(st, data, panicCls = {}) {
  if (!st || !st.stripEl) return;
  const html = summaryStripHtml(data, panicCls);
  if (st._lastStripHtml === html) return;
  st._lastStripHtml = html;
  st.stripEl.innerHTML = html;
}
