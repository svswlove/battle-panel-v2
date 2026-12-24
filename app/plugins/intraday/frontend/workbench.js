// 顶部吸顶悬浮统一导航栏 + 3 分组工作台（按需懒激活）
import { esc, num, pct, fmtAmount } from './format.js';
import { WORKBENCH_CSS } from './workbench.css.js';

export const WORKBENCH_TABS = [
  { id: 'index', label: '指数全景' },
  { id: 'sector', label: '板块日内' },
  { id: 'penetration', label: '龙队穿透' },
];
const normTab = (id) => (id === 'evo' ? 'sector' : id);

export function injectWorkbenchCss(doc) {
  if (!doc?.head) return;
  let el = doc.head.querySelector('style[data-it-workbench-css]');
  if (!el) { el = doc.createElement('style'); el.setAttribute('data-it-workbench-css', '1'); doc.head.appendChild(el); }
  if (el.textContent !== WORKBENCH_CSS) el.textContent = WORKBENCH_CSS;
}

const pill = (label, val, tone) => `<span class="it-wb-pill${tone ? ' ' + tone : ''}"><span class="k">${esc(label)}</span><span class="v">${val}</span></span>`;
const PANIC_TONE = { ice: 'tone-danger', cold: 'tone-danger', hot: 'tone-warn', warm: 'tone-up' };

export function summaryStripHtml(data = {}, panicCls = {}) {
  const p = data.panic, bt = data.breadth?.today, to = data.intraday?.market_turnover || data.intraday?.turnover;
  const amt = bt?.amount != null ? bt.amount : to?.total_amount, lv = data.amv;
  const em = (v, cls) => (v != null ? `<em class="${cls}">${esc(Number(v))}</em>` : '<span class="it-v-sep">—</span>');
  const pPill = p?.ok ? pill('恐慌', esc(`${num(p.value, 1)} ${p.state || ''}`), PANIC_TONE[panicCls[p.state] || 'normal'] || 'tone-accent') : pill('恐慌', '—', '');
  const bPill = bt && (bt.up != null || bt.down != null)
    ? pill('涨跌', em(bt.up, 'it-v-up') + '<span class="it-v-sep"> / </span>' + em(bt.down, 'it-v-dn')
      + (bt.limit_up != null ? '<span class="it-v-sep"> · 停</span>' + em(bt.limit_up, 'it-v-up') + '<span class="it-v-sep">/</span>' + em(bt.limit_down, 'it-v-dn') : ''), '')
    : pill('涨跌', '—', '');
  let tPill = pill('成交', '—', '');
  if (amt != null) {
    const prevOk = to?.prev_time_source === 'qmt-1m' && to.prev_same_time_diff_pct != null;
    tPill = pill('成交', esc(fmtAmount(amt) + (prevOk ? ` (${pct(to.prev_same_time_diff_pct)})` : '')), prevOk ? (Number(to.prev_same_time_diff_pct) >= 0 ? 'tone-up' : 'tone-down') : '');
  }
  const mq = Array.isArray(data.intraday?.market_quotes) ? data.intraday.market_quotes : [];
  const allAQ = mq.find((q) => String(q?.code || '').trim().toUpperCase() === '880008.SH');
  const allAPct = data.allAPct != null ? data.allAPct : (allAQ?.change_pct ?? null);
  let aPill = pill('AMV', '—', '');
  if (lv?.all?.amv_pct != null) {
    const holdN = Array.isArray(lv.holdings) ? lv.holdings.length : 0;
    const tone = lv.stale ? 'tone-warn' : (Number(lv.all.amv_pct) >= 0 ? 'tone-up' : 'tone-down');
    aPill = allAPct != null
      ? pill('虚实', esc(`全A ${pct(allAPct)} · AMV ${pct(lv.all.amv_pct)}${holdN ? ` · 持${holdN}` : ''}`), tone)
      : pill('AMV', esc(pct(lv.all.amv_pct) + (holdN ? ` · 持${holdN}` : '')), tone);
  }
  return pPill + bPill + tPill + aPill;
}

export function createState(host, opts = {}) {
  const tabs = Array.isArray(opts.tabs) && opts.tabs.length ? opts.tabs : WORKBENCH_TABS;
  const reqDef = normTab(opts.defaultTab);
  const defaultTab = tabs.some((t) => t.id === reqDef) ? reqDef : tabs[0].id;
  const doc = host?.ownerDocument || document;
  const mk = (tag, cls, attrs) => { const el = doc.createElement(tag); if (cls) el.className = cls; if (attrs) Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v)); return el; };
  const root = mk('section', 'it-wb', { 'aria-label': '盘中分组工作台' });
  const nav = mk('div', 'it-wb-nav'), stripEl = mk('div', 'it-wb-strip'), stageEl = mk('div', 'it-wb-stage');
  const tabsEl = mk('div', 'it-wb-tabs', { role: 'tablist', 'aria-label': '盘中视图分组' });
  const buttons = new Map(), panelEls = new Map(), panelNodes = opts.panels || {};
  tabs.forEach((tab) => {
    const btn = mk('button', 'it-wb-tab', { role: 'tab', 'data-wb-tab': tab.id, 'aria-selected': tab.id === defaultTab ? 'true' : 'false' });
    btn.type = 'button'; btn.append(mk('span', 'it-wb-dot', { 'aria-hidden': 'true' }), doc.createTextNode(tab.label));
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
    host, root, nav, stripEl, tabsEl, stageEl, tabs, buttons, panelEls, activeTab: defaultTab,
    activated: new Set([defaultTab]), onActivate: typeof opts.onActivate === 'function' ? opts.onActivate : null, ac: null, _lastStripHtml: '',
  };
}

export function bind(st) {
  if (!st?.tabsEl) return;
  unbind(st);
  st.ac = typeof AbortController === 'function' ? new AbortController() : null;
  st.tabsEl.addEventListener('click', (e) => { const btn = e.target?.closest?.('[data-wb-tab]'); if (btn) activateTab(st, btn.getAttribute('data-wb-tab')); }, st.ac ? { signal: st.ac.signal } : undefined);
}

export const unbind = (st) => { if (st?.ac) { st.ac.abort(); st.ac = null; } };

export function activateTab(st, tabId, opts = {}) {
  const normId = normTab(tabId);
  if (!st?.panelEls?.has(normId)) return false;
  const firstMount = !st.activated.has(normId), changed = st.activeTab !== normId;
  st.activeTab = normId; st.activated.add(normId);
  st.buttons.forEach((btn, id) => btn.setAttribute('aria-selected', id === normId ? 'true' : 'false'));
  st.panelEls.forEach((panel, id) => { panel.hidden = id !== normId; });
  if ((changed || firstMount || opts.force) && st.onActivate) st.onActivate(normId, { firstMount, changed, force: !!opts.force });
  return true;
}

export const isTabActive = (st, tabId) => !!(st && st.activeTab === normTab(tabId));
export const hasActivated = (st, tabId) => !!(st?.activated?.has(normTab(tabId)));

export function renderSummary(st, data, panicCls = {}) {
  if (!st?.stripEl) return;
  const html = summaryStripHtml(data, panicCls);
  if (st._lastStripHtml !== html) { st._lastStripHtml = html; st.stripEl.innerHTML = html; }
}
