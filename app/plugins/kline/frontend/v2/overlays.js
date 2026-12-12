/**
 * K线 v2 标签层、点击下钻右键菜单、自选分组浮层与复权详情卡（纯 ESM，零裸色值）。
 * 复用 ../labels.js 纯函数；直接订阅 store，无 MutationObserver 黑魔法。
 */

import {
  COLORS as LAB_COLORS, SHAPES as LAB_SHAPES, SHAPE_LABEL, DEFAULT_COLOR as LAB_DEF_COLOR,
  MAX_PER_CODE as LAB_MAX, TEXT_MAX as LAB_TEXT_MAX,
  readAll as readAllLabels, readCode as readLabels, readOn as readLabelsOn, writeOn as writeLabelsOn,
  addLabel, updateLabel, removeLabel, clearCode as clearCodeLabels,
} from '../labels.js?v=0.9.72';
import { isIntradayPeriod } from './store.js?v=0.9.72';

const CTX_ID = 'klv2-ctxmenu';
const POP_ID = 'klv2-popover';
const DLG_ID = 'klv2-dialog';
const ALERT_KINDS = {
  PRICE_BELOW: 1, PRICE_ABOVE: 1, LINE_BELOW: 1, MA_BELOW: 1,
  MA_ABOVE: 1, PRICE_TOUCH_HOLD: 1, LINE_TOUCH_HOLD: 1,
  PULLBACK_MA: 1, PULLBACK_KEYK: 1,
};
const LINE_ALERT_KINDS = { LINE_BELOW: 1, MA_BELOW: 1, MA_ABOVE: 1, LINE_TOUCH_HOLD: 1, PULLBACK_MA: 1 };
const COND_TYPES = [
  ['stop_loss', '止损卖出', '跌到触发价卖'], ['take_profit', '止盈卖出', '涨到触发价卖'], ['trailing_sell', '回落卖出', '高点回落卖'],
  ['rebound_buy', '反弹买入', '低点反弹买'], ['breakout_buy', '突破买入', '涨到触发价买'], ['time_order', '定时委托', '到点委托'],
  ['breakeven_stop', '保本止损', '浮盈回撤保本'], ['ma5_break', '破五日线卖出', '破MA5卖'], ['signal_buy', '信号买入', '分钟信号买'],
];
const MAIN_TOGGLES = [['chips', '日线筹码'], ['adjust', '复权事件'], ['bs', '买卖点'], ['cost', '持仓成本线'], ['tpsl', '止盈止损线'], ['dn', '动能K染色'], ['dna', '恶庄案发现场']];
const MARK_TOGGLES = [['bs', '买卖点'], ['cost', '持仓成本线'], ['order', '委托线'], ['cond', '条件单线']];

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtP = (v) => (v != null && Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v).toFixed(2) : null);
const postJson = (url, body) => jsonFetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

function clampEl(el, x, y) {
  if (typeof window === 'undefined' || !el) return;
  el.style.left = '0px'; el.style.top = '0px';
  const r = el.getBoundingClientRect();
  el.style.left = Math.min(Math.max(8, x), Math.max(8, window.innerWidth - r.width - 8)) + 'px';
  el.style.top = Math.min(Math.max(8, y), Math.max(8, window.innerHeight - r.height - 8)) + 'px';
}
async function jsonFetch(url, opt) {
  const r = await fetch(url, opt || { cache: 'no-store' });
  const j = await r.json().catch(() => null);
  if (!r.ok) throw new Error((j && (j.detail || j.error)) || ('HTTP ' + r.status));
  return j;
}

export function createOverlayController(store, dataCache, callbacks) {
  const cb = callbacks || {};
  let stageEl = null; let labelsEl = null; let adjEl = null; let ctxEl = null; let dlgEl = null;
  let watchGroups = null; let watchSet = new Set(); let watchGroupOf = Object.create(null); let selPoolSet = new Set();
  let alerts = []; let ctxState = null; let viewStack = []; let watchAnchor = null; let cleanups = [];

  const stNow = () => (store?.get ? store.get() : { code: '', name: '', period: 'd', list: [], settings: { tools: {} }, marks: {} });
  const toast = (msg, kind) => { cb.onToast?.(msg, kind || 'ok'); };
  const notifyWatch = () => {
    if (typeof window !== 'undefined') {
      window.__watchSet = watchSet; window.__watchGroups = watchGroups;
      window.__watchGroupOf = watchGroupOf; window.__selPoolSet = selPoolSet;
      try { if (typeof window.onWatchlistChanged === 'function') window.onWatchlistChanged(); } catch (e) {}
    }
    const c = stNow().code;
    cb.onWatchChange?.(!!(c && watchSet.has(c)), (c && watchGroupOf[c]) || '');
  };
  const syncLabelsRemote = () => {
    try { store?.syncAnnotations?.({ labels: readAllLabels(null) }); } catch (e) {}
  };

  // ---------------- 自选分组 & 选股池 & 预警同步 ----------------
  async function syncWatchState(code) {
    const target = String(code || stNow().code || '').trim().toUpperCase();
    try {
      const [wd, sp] = await Promise.all([
        jsonFetch('/api/watchlist.json').catch(() => null),
        jsonFetch('/api/selection_pool').catch(() => null),
      ]);
      if (wd) {
        watchGroups = (wd.groups || []).filter((g) => g && g.kind === 'stock').sort((a, b) => (Number(a.order) || 0) - (Number(b.order) || 0));
        watchSet = new Set(); watchGroupOf = Object.create(null);
        (wd.items || []).forEach((x) => { if (x?.kind === 'stock' && x.code) { watchSet.add(x.code); watchGroupOf[x.code] = x.group || ''; } });
      }
      if (sp) selPoolSet = new Set((sp.items || []).map((x) => x.code).filter(Boolean));
      notifyWatch();
      if (ctxEl && !ctxEl.hidden && viewStack.length && viewStack[viewStack.length - 1].kind === 'watch') renderMenu();
      const pop = typeof document !== 'undefined' ? document.getElementById(POP_ID) : null;
      if (pop && !pop.hidden && pop.dataset.owner === 'watch' && watchAnchor) renderWatchPop(pop);
    } catch (e) {}
    return !!(target && watchSet.has(target));
  }
  async function loadAlerts(code) {
    const c = String(code || stNow().code || '').trim().toUpperCase();
    if (!c) { alerts = []; return alerts; }
    try {
      const j = await jsonFetch('/api/p/alert/alert/list');
      alerts = ((j && j.plans) || []).filter((p) => p && p.code === c && ALERT_KINDS[p.kind]).map((p) => {
        const isLine = !!LINE_ALERT_KINDS[p.kind];
        const maKey = p.ma || ((p.kind === 'MA_BELOW' || p.kind === 'MA_ABOVE') ? (p.line || 'ma5') : '');
        const lineKey = p.line || maKey || (isLine ? 'white' : '');
        const numVal = p.value != null && Number.isFinite(Number(p.value)) && Number(p.value) > 0 ? Number(p.value) : null;
        const distVal = p.dist_pct != null && Number.isFinite(Number(p.dist_pct)) ? Number(p.dist_pct) : null;
        return {
          dp_id: p.dp_id,
          kind: isLine ? 'line' : 'price',
          raw_kind: p.kind,
          kind_cn: p.kind_cn || '',
          line: lineKey,
          ma: maKey,
          tag: p.level_tag || '',
          op: p.op || '<',
          price: isLine ? null : numVal,
          value: numVal,
          trigger_desc: p.trigger_desc || p.badge || p.condition_text || p.theme || '',
          dist_pct: distVal,
          days_remaining: p.days_remaining != null ? p.days_remaining : null,
          enabled: p.enabled !== false,
          lit: p.lit !== false,
          state: p.state || '',
          theme: p.theme || '',
        };
      });
      cb.onAlertsChange?.(alerts);
      if (ctxEl && !ctxEl.hidden && viewStack.length && /^alert/.test(viewStack[viewStack.length - 1].kind)) renderMenu();
    } catch (e) { alerts = []; }
    return alerts;
  }
  async function watchAdd(gid, autoMmdd) {
    const s = stNow(); if (!s.code) return;
    const body = { kind: 'stock', code: s.code, name: s.name || '' };
    if (autoMmdd) body.autoMmdd = true; else if (gid) body.group = gid;
    try {
      const j = await postJson('/api/watchlist/add', body);
      watchSet.add(s.code); watchGroupOf[s.code] = j?.group || gid || ''; notifyWatch();
      const gn = j?.group_name || (watchGroups || []).find((g) => g.id === (gid || j?.group))?.name || gid || '自选';
      toast(autoMmdd ? ('已加入今日选股组「' + gn + '」') : ('已加入「' + gn + '」'), 'ok');
      if (autoMmdd) syncWatchState(s.code);
    } catch (e) { toast('加入自选失败：' + e.message, 'err'); }
  }
  async function watchRemove() {
    const s = stNow(); if (!s.code) return;
    try { await postJson('/api/watchlist/remove', { code: s.code }); watchSet.delete(s.code); delete watchGroupOf[s.code]; notifyWatch(); toast('已移出自选', 'ok'); }
    catch (e) { toast('移出失败：' + e.message, 'err'); }
  }
  async function toggleSelPool() {
    const s = stNow(); if (!s.code) return; const on = selPoolSet.has(s.code);
    try {
      await postJson(on ? '/api/selection_pool/remove' : '/api/selection_pool/add', on ? { code: s.code } : { code: s.code, name: s.name || '', group: '', sig: '' });
      if (on) selPoolSet.delete(s.code); else selPoolSet.add(s.code);
      notifyWatch(); toast(on ? '已移出当日选股池' : '已加入当日选股池', 'ok');
    } catch (e) { toast('选股池操作失败：' + e.message, 'err'); }
  }
  async function addAlert(type, extra) {
    const s = stNow(); if (!s.code) return;
    const body = Object.assign({ action: 'add', code: s.code, name: s.name || '', type, source: 'kline', window: '09:35-14:55' }, extra || {});
    if ((type === 'PRICE_BELOW' || type === 'PRICE_ABOVE') && !(Number(body.value) > 0)) return toast('请先指向有效价格', 'warn');
    try {
      const j = await postJson('/api/p/alert/alert/write', body);
      if (!j?.ok) return toast('设预警失败：' + (j?.error || '未知'), 'err');
      toast(j.duplicate ? '该预警已存在' : ('已设预警：' + (j.entry?.theme || type)), j.duplicate ? 'warn' : 'ok');
      loadAlerts(s.code);
    } catch (e) { toast('设预警失败：' + e.message, 'err'); }
  }
  async function delAlert(dpId) {
    if (!dpId) return;
    try { const j = await postJson('/api/p/alert/alert/write', { action: 'remove', dp_id: dpId }); if (!j?.ok) return toast('删预警失败：' + (j?.error || '未知'), 'err'); toast('已删预警', 'ok'); loadAlerts(stNow().code); }
    catch (e) { toast('删预警失败：' + e.message, 'err'); }
  }

  // ---------------- 本票用户标签层 & 弹窗 ----------------
  function renderLabels() {
    if (!labelsEl) return;
    const s = stNow();
    if (!s.open || !s.code) { labelsEl.hidden = true; labelsEl.innerHTML = ''; return; }
    const list = readLabels(null, s.code);
    const on = readLabelsOn(null);
    labelsEl.innerHTML = '';
    labelsEl.hidden = !on || !list.length;
    if (labelsEl.hidden) return;
    list.forEach((lb, idx) => {
      const chip = Object.assign(document.createElement('span'), { className: 'klv2-lab-chip is-' + lb.shape, title: lb.text + '（双击编辑 · 右键改样式）' });
      chip.style.color = lb.color; chip.dataset.idx = String(idx);
      chip.append(Object.assign(document.createElement('i'), { className: 'klv2-lab-dot' }), Object.assign(document.createElement('span'), { className: 'klv2-lab-txt', textContent: lb.text }));
      labelsEl.appendChild(chip);
    });
  }
  function closeDialog() {
    if (dlgEl) { dlgEl.hidden = true; dlgEl.innerHTML = ''; }
  }
  function openLabelDialog(existing) {
    if (typeof document === 'undefined') return;
    closeMenus();
    const s = stNow(); if (!s.code) return;
    const list = readLabels(null, s.code);
    const editIdx = (existing && existing.index != null) ? Number(existing.index) : (typeof existing === 'number' ? existing : null);
    const cur = (editIdx != null && list[editIdx]) ? list[editIdx] : (existing && typeof existing === 'object' && existing.text ? existing : null);
    let color = cur ? cur.color : LAB_DEF_COLOR;
    let shape = cur ? cur.shape : 'fill';
    if (!dlgEl) {
      dlgEl = document.getElementById(DLG_ID);
      if (!dlgEl) { dlgEl = document.createElement('div'); dlgEl.id = DLG_ID; dlgEl.className = 'klv2-dialog notranslate'; dlgEl.setAttribute('translate', 'no'); document.body.appendChild(dlgEl); }
    }
    dlgEl.hidden = false;
    dlgEl.innerHTML = '<div class="klv2-dialog-box" role="dialog">'
      + '<div class="klv2-dialog-hd"><span>' + (editIdx != null ? '编辑标签' : '新建标签') + '</span><span class="klv2-ctx-hint">' + esc(s.code) + '</span></div>'
      + '<input class="klv2-input" data-f="txt" maxlength="' + LAB_TEXT_MAX + '" placeholder="例如：放量突破 / 观察回踩">'
      + '<div class="klv2-pop-sec">颜色</div><div class="klv2-pop-sws" data-f="sws"></div>'
      + '<div class="klv2-pop-sec">形态</div><div class="klv2-seg" data-f="shps"></div>'
      + '<div class="klv2-pop-row"><span class="klv2-ctx-hint">预览</span><span data-f="pv" class="klv2-lab-chip"></span></div>'
      + '<div class="klv2-ctx-hint" data-f="err">Enter 保存 · Esc 取消 · 每票最多 ' + LAB_MAX + ' 条</div>'
      + '<div class="klv2-dialog-ft"><button type="button" class="klv2-dialog-btn" data-act="cancel">取消</button>'
      + '<button type="button" class="klv2-dialog-btn is-primary" data-act="ok">' + (editIdx != null ? '保存' : '添加') + '</button></div></div>';
    const inp = dlgEl.querySelector('[data-f="txt"]'); const sws = dlgEl.querySelector('[data-f="sws"]');
    const shps = dlgEl.querySelector('[data-f="shps"]'); const pv = dlgEl.querySelector('[data-f="pv"]'); const errEl = dlgEl.querySelector('[data-f="err"]');
    inp.value = cur?.text || '';
    LAB_COLORS.forEach((c) => { const b = Object.assign(document.createElement('button'), { type: 'button', className: 'klv2-pop-sw' + (c === color ? ' is-on' : '') }); b.style.background = c; b.dataset.color = c; sws.appendChild(b); });
    LAB_SHAPES.forEach((k) => { const b = Object.assign(document.createElement('button'), { type: 'button', className: 'klv2-seg-btn' + (k === shape ? ' is-on' : ''), textContent: SHAPE_LABEL[k] || k }); b.dataset.shape = k; shps.appendChild(b); });
    const paint = () => {
      pv.className = 'klv2-lab-chip is-' + shape; pv.style.color = color; pv.innerHTML = '';
      const dot = Object.assign(document.createElement('i'), { className: 'klv2-lab-dot' });
      const txt = Object.assign(document.createElement('span'), { className: 'klv2-lab-txt', textContent: inp.value.trim() || '标签预览' });
      pv.append(dot, txt);
    };
    const commit = () => {
      const res = editIdx != null ? updateLabel(null, s.code, editIdx, { text: inp.value, color, shape }) : addLabel(null, s.code, { text: inp.value, color, shape });
      if (!res.ok) { errEl.textContent = res.reason; errEl.className = 'klv2-ctx-hint is-danger'; inp.focus(); return; }
      closeDialog(); renderLabels(); syncLabelsRemote();
    };
    paint(); setTimeout(() => { inp.focus(); inp.select(); }, 20);
    inp.oninput = paint;
    inp.onkeydown = (ke) => { if (ke.key === 'Enter') { ke.preventDefault(); ke.stopPropagation(); commit(); } else if (ke.key === 'Escape') { ke.preventDefault(); ke.stopPropagation(); closeDialog(); } };
    dlgEl.onclick = (e) => {
      if (e.target === dlgEl) return closeDialog();
      const sw = e.target?.closest?.('.klv2-pop-sw');
      if (sw) { color = sw.dataset.color; sws.querySelectorAll('.klv2-pop-sw').forEach((x) => x.classList.toggle('is-on', x === sw)); return paint(); }
      const sb = e.target?.closest?.('.klv2-seg-btn');
      if (sb) { shape = sb.dataset.shape; shps.querySelectorAll('.klv2-seg-btn').forEach((x) => x.classList.toggle('is-on', x === sb)); return paint(); }
      if (e.target?.closest?.('[data-act="cancel"]')) return closeDialog();
      if (e.target?.closest?.('[data-act="ok"]')) commit();
    };
  }

  // ---------------- 点击下钻右键菜单 (#klv2-ctxmenu) ----------------
  function ensureCtx() {
    if (typeof document === 'undefined') return null;
    if (!ctxEl || !document.body.contains(ctxEl)) {
      ctxEl = document.getElementById(CTX_ID);
      if (!ctxEl) { ctxEl = document.createElement('div'); ctxEl.id = CTX_ID; ctxEl.className = 'klv2-ctxmenu notranslate'; ctxEl.setAttribute('translate', 'no'); ctxEl.hidden = true; document.body.appendChild(ctxEl); }
      ctxEl.onclick = onCtxClick;
    }
    return ctxEl;
  }
  const mi = (act, label, hint, extra) => {
    const e = extra || {};
    const cls = 'klv2-ctx-item' + (e.cls ? ' ' + e.cls : '') + (e.disabled ? ' is-disabled' : '');
    const attrs = Object.keys(e.data || {}).map((k) => ' data-' + k + '="' + esc(e.data[k]) + '"').join('');
    return '<div class="' + cls + '" data-act="' + esc(act) + '"' + attrs + '><span>' + esc(label) + '</span>'
      + (hint ? '<span class="klv2-ctx-hint">' + hint + '</span>' : '') + '</div>';
  };
  const sep = () => '<div class="klv2-ctx-sep"></div>';
  const backRow = (title) => '<div class="klv2-ctx-back" data-act="back">← 返回 · ' + esc(title) + '</div>';

  function buildViewHtml(view) {
    const s = stNow(); const c = ctxState || {}; const pv = fmtP(c.price);
    const pText = pv ? ('¥' + pv) : '—'; const intra = isIntradayPeriod(c.period || s.period);
    if (view.kind === 'root') {
      const hd = '<div class="klv2-ctx-hd"><b>' + esc(s.name || s.code || '—') + '</b> · ' + pText + '</div>';
      const inW = !!(s.code && watchSet.has(s.code)); const labN = readLabels(null, s.code).length;
      if (intra) {
        return hd + mi('buy', '以此价买入', pText, { cls: 'is-up' }) + mi('sell', '以此价卖出', pText, { cls: 'is-down' }) + sep()
          + mi('sub:alert', '设价格预警', (alerts.length ? alerts.length + '条 ' : '') + '▸')
          + mi('sub:cond', '设条件单', '▸') + sep()
          + mi('sub:intra', '分时显示', '▸')
          + mi('sub:watch', inW ? '自选分组 ★' : '自选分组', '▸')
          + mi('sub:label', '本票标签', (labN ? labN + '条 ' : '') + '▸') + sep()
          + mi('refresh', '强制刷新', 'R');
      }
      return hd + mi('sub:alert', '设价格预警', (alerts.length ? alerts.length + '条 ' : '') + '▸')
        + mi('sub:cond', '设条件单', '▸') + mi('sub:trade', '以此价买卖', pText + ' ▸') + sep()
        + mi('sub:watch', inW ? '自选分组 ★' : '自选分组', '▸')
        + mi('sub:label', '本票标签', (labN ? labN + '条 ' : '') + '▸')
        + mi('sub:main', '主图显示', '▸')
        + ((s.list && s.list.length >= 2) ? mi('compare', '多股并列', s.list.length + '只') : '') + sep()
        + mi('reset', '重置视图', 'Home') + mi('refresh', '强制刷新', 'R');
    }
    if (view.kind === 'trade') return backRow('以此价买卖') + mi('buy', '以此价买入', pText, { cls: 'is-up' }) + mi('sell', '以此价卖出', pText, { cls: 'is-down' }) + sep() + mi('order_list', '委托与记录', '');
    if (view.kind === 'alert') {
      return backRow('设价格预警 · ' + pText)
        + mi('alert_add', '突破 ' + pText, '涨到提醒', { data: { type: 'PRICE_ABOVE', price: pv || '' }, disabled: !pv })
        + mi('alert_add', '跌破 ' + pText, '跌到提醒', { data: { type: 'PRICE_BELOW', price: pv || '' }, disabled: !pv })
        + (!intra ? (sep() + mi('sub:alert_line', '白黄线预警', '▸') + mi('sub:alert_ma', '移动均线预警', '▸')) : '')
        + sep() + mi('sub:alert_list', '本票预警', alerts.length + ' 条 ▸');
    }
    if (view.kind === 'alert_line') return backRow('白黄线预警') + mi('alert_add', '跌破白线', '动态', { data: { type: 'LINE_BELOW', line: 'white' } }) + mi('alert_add', '跌破黄线', '动态', { data: { type: 'LINE_BELOW', line: 'yellow' } });
    if (view.kind === 'alert_ma') return backRow('移动均线预警') + [['ma5', 'MA5'], ['ma10', 'MA10'], ['ma20', 'MA20'], ['ma60', 'MA60']].map(([k, lb]) => mi('alert_add', '跌破 ' + lb, '动态', { data: { type: 'MA_BELOW', ma: k } })).join('');
    if (view.kind === 'alert_list') {
      if (!alerts.length) return backRow('本票预警') + mi('noop', '暂无预警', '', { disabled: true });
      return backRow('本票预警') + alerts.map((a) => mi('alert_del', a.kind === 'line' ? ('跌破' + (a.tag || a.line) + '（动态）') : ((a.op === '>' ? '突破 ' : '跌破 ') + (fmtP(a.price) || '—')), a.enabled ? '删除' : '已停', { cls: 'is-danger', data: { dp: a.dp_id } })).join('');
    }
    if (view.kind === 'cond') return backRow('设条件单 · ' + pText) + COND_TYPES.map(([k, lb, ht]) => mi('cond_pick', lb, ht, { data: { ctype: k } })).join('');
    if (view.kind === 'intra') {
      const m = s.marks || {}; const t = s.settings?.tools || {};
      return backRow('分时显示')
        + mi('vol_diff', '成交量对比背景', s.volDiffOn ? '✓' : '')
        + mi('vol_base', '对比基准', s.volDiffBase === 'ma5' ? '5日均 ⇄' : '1日(昨) ⇄')
        + mi('tool_toggle', '分时筹码', t.intradayChips ? '✓' : '', { data: { tk: 'intradayChips' } }) + sep()
        + MARK_TOGGLES.map(([k, lb]) => mi('mark_toggle', lb, m[k] ? '✓' : '', { data: { mk: k } })).join('') + sep()
        + mi('mark_off', '关闭全部分时标记', '');
    }
    if (view.kind === 'main') {
      const t = s.settings?.tools || {};
      return backRow('主图显示') + MAIN_TOGGLES.map(([k, lb]) => mi('tool_toggle', lb, (k === 'adjust' || k === 'bs' ? t[k] !== false : !!t[k]) ? '✓' : '', { data: { tk: k } })).join('');
    }
    if (view.kind === 'watch') {
      const inW = !!(s.code && watchSet.has(s.code)); const curG = (s.code && watchGroupOf[s.code]) || ''; const inP = !!(s.code && selPoolSet.has(s.code));
      const gsHtml = watchGroups ? (watchGroups.length ? watchGroups.map((g) => {
        const on = inW && curG === g.id;
        return '<div class="klv2-ctx-item" data-act="watch_grp" data-gid="' + esc(g.id) + '"><span>' + esc(g.name) + '</span><span class="klv2-ctx-star' + (on ? ' is-on' : '') + '">' + (on ? '★' : '☆') + '</span></div>';
      }).join('') : mi('noop', '无自选分组', '', { disabled: true })) : mi('noop', '分组加载中…', '', { disabled: true });
      return backRow('自选分组') + gsHtml + sep()
        + mi('watch_sel', '加入今日选股组', '★')
        + mi('sel_pool', inP ? '移出当日选股池' : '加入当日选股池', inP ? '✓' : '＋')
        + (inW ? (sep() + mi('watch_off', '移出自选', '☆', { cls: 'is-danger' })) : '');
    }
    if (view.kind === 'label') {
      const n = readLabels(null, s.code).length; const on = readLabelsOn(null);
      return backRow('本票标签') + mi('lab_new', '新建标签…', '＋') + mi('lab_show', '显示标签', on ? '✓' : '') + sep()
        + mi('lab_clear', '清空本票标签', n ? (n + '条') : '', { disabled: !n, cls: 'is-danger' });
    }
    if (view.kind === 'chip') {
      const lb = readLabels(null, s.code)[view.idx]; if (!lb) return '';
      return '<div class="klv2-ctx-hd">标签 · <b>' + esc(lb.text) + '</b></div>'
        + mi('chip_edit', '修改文字…', '双击', { data: { idx: view.idx } })
        + mi('sub:chip_style', '更改颜色 / 形态', '▸', { data: { idx: view.idx } }) + sep()
        + mi('chip_del', '删除标签', '', { cls: 'is-danger', data: { idx: view.idx } });
    }
    if (view.kind === 'chip_style') {
      const lb = readLabels(null, s.code)[view.idx]; if (!lb) return '';
      const sws = '<div class="klv2-pop-sws" style="padding:4px 6px">' + LAB_COLORS.map((col) => '<button type="button" class="klv2-pop-sw' + (col === lb.color ? ' is-on' : '') + '" data-act="chip_col" data-idx="' + view.idx + '" data-c="' + esc(col) + '" style="background:' + esc(col) + '"></button>').join('') + '</div>';
      const shs = LAB_SHAPES.map((sh) => mi('chip_shp', SHAPE_LABEL[sh] || sh, sh === lb.shape ? '✓' : '', { data: { idx: view.idx, sh } })).join('');
      return backRow('标签样式') + sws + sep() + shs;
    }
    return '';
  }
  function renderMenu() {
    if (!ctxEl || !viewStack.length) return;
    ctxEl.innerHTML = buildViewHtml(viewStack[viewStack.length - 1]);
    ctxEl.hidden = false;
    clampEl(ctxEl, ctxState?.x ?? 120, ctxState?.y ?? 120);
  }
  function openContextMenu(ev, ctx) {
    const m = ensureCtx(); if (!m) return;
    closeWatchPop();
    const s = stNow();
    ctxState = Object.assign({ x: ev?.clientX ?? 120, y: ev?.clientY ?? 120, price: null, period: s.period }, ctx || {});
    if (ev?.clientX != null) { ctxState.x = ev.clientX; ctxState.y = ev.clientY; }
    viewStack = [{ kind: 'root' }];
    renderMenu();
    syncWatchState(s.code);
    loadAlerts(s.code);
  }
  function openOrder(opts) {
    closeMenus();
    if (typeof cb.onOrder === 'function') cb.onOrder(opts);
    else if (store?.toggleRightDrawer) { store.setRightDrawerTab?.('order'); if (!stNow().rightDrawerOpen) store.toggleRightDrawer('order'); }
  }
  function onCtxClick(e) {
    const it = e.target?.closest?.('[data-act]'); if (!it) return;
    e.preventDefault(); e.stopPropagation();
    const act = it.dataset.act; const s = stNow(); const p = fmtP(ctxState?.price);
    if (act === 'back') { if (viewStack.length > 1) { viewStack.pop(); renderMenu(); } return; }
    if (act.startsWith('sub:')) {
      const k = act.slice(4); viewStack.push({ kind: k, idx: it.dataset.idx != null ? Number(it.dataset.idx) : undefined });
      if (k === 'watch') syncWatchState(s.code);
      if (k === 'alert' || k === 'alert_list') loadAlerts(s.code);
      return renderMenu();
    }
    if (act === 'buy' || act === 'sell') return openOrder({ side: act, price: p ? Number(p) : null, tab: act });
    if (act === 'order_list') return openOrder({ tab: 'list' });
    if (act === 'cond_pick') return openOrder({ tab: 'cond', price: p ? Number(p) : null, condType: it.dataset.ctype });
    if (act === 'alert_add') {
      const tp = it.dataset.type; const ex = tp === 'LINE_BELOW' ? { line: it.dataset.line, dynamic: true } : (tp === 'MA_BELOW' ? { ma: it.dataset.ma, dynamic: true } : { value: Number(it.dataset.price) });
      closeMenus(); return addAlert(tp, ex);
    }
    if (act === 'alert_del') return delAlert(it.dataset.dp);
    if (act === 'vol_diff') { store?.setVolDiff?.(!s.volDiffOn); return renderMenu(); }
    if (act === 'vol_base') { store?.setVolDiff?.(undefined, s.volDiffBase === 'ma5' ? 'prev' : 'ma5'); return renderMenu(); }
    if (act === 'mark_toggle') { const mk = it.dataset.mk; const cur = s.marks || {}; store?.setMarks?.({ [mk]: !cur[mk] }); return renderMenu(); }
    if (act === 'mark_off') { store?.setMarks?.({ bs: false, cost: false, order: false, cond: false }); return renderMenu(); }
    if (act === 'tool_toggle') {
      const tk = it.dataset.tk; const t = s.settings?.tools || {};
      const curV = (tk === 'adjust' || tk === 'bs') ? t[tk] !== false : !!t[tk];
      store?.applySettings?.({ tools: { [tk]: !curV } }); return renderMenu();
    }
    if (act === 'watch_grp') {
      const gid = it.dataset.gid; const on = watchSet.has(s.code) && watchGroupOf[s.code] === gid;
      closeMenus(); return on ? watchRemove() : watchAdd(gid, false);
    }
    if (act === 'watch_sel') { closeMenus(); return watchAdd('', true); }
    if (act === 'sel_pool') { closeMenus(); return toggleSelPool(); }
    if (act === 'watch_off') { closeMenus(); return watchRemove(); }
    if (act === 'lab_new') return openLabelDialog(null);
    if (act === 'lab_show') { writeLabelsOn(null, !readLabelsOn(null)); renderLabels(); return renderMenu(); }
    if (act === 'lab_clear') { clearCodeLabels(null, s.code); renderLabels(); syncLabelsRemote(); return closeMenus(); }
    if (act === 'chip_edit') return openLabelDialog(Number(it.dataset.idx));
    if (act === 'chip_del') { removeLabel(null, s.code, Number(it.dataset.idx)); renderLabels(); syncLabelsRemote(); return closeMenus(); }
    if (act === 'chip_col') { updateLabel(null, s.code, Number(it.dataset.idx), { color: it.dataset.c }); renderLabels(); syncLabelsRemote(); return renderMenu(); }
    if (act === 'chip_shp') { updateLabel(null, s.code, Number(it.dataset.idx), { shape: it.dataset.sh }); renderLabels(); syncLabelsRemote(); return renderMenu(); }
    if (act === 'compare') { closeMenus(); if (typeof cb.onCompare === 'function') cb.onCompare(); else store?.setViewMode?.('compare'); return; }
    if (act === 'reset') { closeMenus(); cb.onResetView?.(); return; }
    if (act === 'refresh') { closeMenus(); dataCache?.invalidate?.(s.code); cb.onRefresh?.(true); }
  }

  // ---------------- 顶栏 ★ 自选分组 Popover ----------------
  function closeWatchPop() {
    if (typeof document === 'undefined') return;
    const pop = document.getElementById(POP_ID);
    if (pop && pop.dataset.owner === 'watch') { pop.hidden = true; pop.innerHTML = ''; pop.dataset.owner = ''; }
    watchAnchor = null;
  }
  function renderWatchPop(pop) {
    const s = stNow(); const inW = !!(s.code && watchSet.has(s.code)); const curG = (s.code && watchGroupOf[s.code]) || ''; const inP = !!(s.code && selPoolSet.has(s.code));
    const rows = watchGroups ? watchGroups.map((g) => {
      const on = inW && curG === g.id;
      return '<div class="klv2-pop-row' + (on ? ' is-on' : '') + '" data-wact="grp" data-gid="' + esc(g.id) + '"><span>' + esc(g.name) + '</span><span>' + (on ? '★' : '☆') + '</span></div>';
    }).join('') : '<div class="klv2-empty">加载分组中…</div>';
    pop.innerHTML = '<div class="klv2-pop-hd"><span>自选分组 · ' + esc(s.name || s.code) + '</span><button type="button" class="klv2-mini-btn" data-wact="close">✕</button></div>'
      + rows + '<div class="klv2-pop-row" data-wact="sel"><span>加入今日选股组</span><span>★</span></div>'
      + '<div class="klv2-pop-row' + (inP ? ' is-on' : '') + '" data-wact="pool"><span>' + (inP ? '移出当日选股池' : '加入当日选股池') + '</span><span>' + (inP ? '✓' : '＋') + '</span></div>'
      + (inW ? '<div class="klv2-pop-row is-danger" data-wact="off"><span>移出自选</span><span>☆</span></div>' : '');
    pop.onclick = (e) => {
      const row = e.target?.closest?.('[data-wact]'); if (!row || pop.dataset.owner !== 'watch') return;
      e.stopPropagation(); const wa = row.dataset.wact;
      if (wa === 'close') return closeWatchPop();
      if (wa === 'grp') { const gid = row.dataset.gid; const on = watchSet.has(s.code) && watchGroupOf[s.code] === gid; closeWatchPop(); return on ? watchRemove() : watchAdd(gid, false); }
      if (wa === 'sel') { closeWatchPop(); return watchAdd('', true); }
      if (wa === 'pool') { closeWatchPop(); return toggleSelPool(); }
      if (wa === 'off') { closeWatchPop(); return watchRemove(); }
    };
  }
  function openWatchPopover(anchorEl) {
    if (typeof document === 'undefined') return;
    closeMenus();
    let pop = document.getElementById(POP_ID);
    if (!pop) { pop = document.createElement('div'); pop.id = POP_ID; pop.className = 'klv2-pop'; document.body.appendChild(pop); }
    watchAnchor = anchorEl; pop.dataset.owner = 'watch'; pop.hidden = false;
    renderWatchPop(pop);
    const r = anchorEl?.getBoundingClientRect ? anchorEl.getBoundingClientRect() : { left: 120, bottom: 44 };
    clampEl(pop, r.left, r.bottom + 6);
    syncWatchState(stNow().code);
  }

  // ---------------- XDXR 复权详情卡 (.klv2-adj-tip) ----------------
  function showXdxrTip(ev, x, y) {
    if (!adjEl || !ev) return;
    const ds = String(ev.date || '').replace(/\D/g, '');
    const ymd = ds.length >= 8 ? (ds.slice(0, 4) + '-' + ds.slice(4, 6) + '-' + ds.slice(6, 8)) : (ev.date || '—');
    const f2 = (v) => (v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toFixed(2));
    const rows = ['<div class="klv2-ri-k">日期</div><div class="klv2-ri-v">' + esc(ymd) + '</div>',
      '<div class="klv2-ri-k">类型</div><div class="klv2-ri-v">' + esc(ev.type || '除权除息') + '</div>'];
    if (ev.fenhong) rows.push('<div class="klv2-ri-k">每10股派息</div><div class="klv2-ri-v">' + f2(ev.fenhong) + ' 元</div>');
    if (ev.songzhuangu) rows.push('<div class="klv2-ri-k">每10股送转</div><div class="klv2-ri-v">' + f2(ev.songzhuangu) + ' 股</div>');
    if (ev.peigu) rows.push('<div class="klv2-ri-k">每10股配股</div><div class="klv2-ri-v">' + f2(ev.peigu) + ' 股 @ ' + f2(ev.peigujia) + '</div>');
    adjEl.innerHTML = '<div class="klv2-ri-grid">' + rows.join('') + '</div>';
    adjEl.style.display = 'block';
    const w = stageEl ? stageEl.clientWidth : 600; const h = stageEl ? stageEl.clientHeight : 400;
    let lx = (Number(x) || 40) + 12; let ty = (Number(y) || 40) - adjEl.offsetHeight - 8;
    if (lx + adjEl.offsetWidth > w - 12) lx = Math.max(8, (Number(x) || 40) - adjEl.offsetWidth - 12);
    if (ty < 8) ty = Math.min(h - adjEl.offsetHeight - 8, (Number(y) || 40) + 12);
    adjEl.style.left = Math.max(8, lx) + 'px'; adjEl.style.top = Math.max(8, ty) + 'px';
  }
  const hideXdxrTip = () => { if (adjEl) adjEl.style.display = 'none'; };

  // ---------------- 生命周期与挂载 ----------------
  function closeMenus() {
    if (ctxEl) { ctxEl.hidden = true; ctxEl.innerHTML = ''; }
    viewStack = []; closeWatchPop(); closeDialog(); hideXdxrTip();
  }
  function isMenuOpen() {
    const pop = typeof document !== 'undefined' ? document.getElementById(POP_ID) : null;
    return !!((ctxEl && !ctxEl.hidden) || (dlgEl && !dlgEl.hidden) || (pop && !pop.hidden && pop.dataset.owner === 'watch') || (adjEl && adjEl.style.display === 'block'));
  }
  function mount(el) {
    destroy(); stageEl = el;
    if (!stageEl || typeof document === 'undefined') return false;
    labelsEl = document.createElement('div'); labelsEl.className = 'klv2-labels'; labelsEl.hidden = true;
    adjEl = document.createElement('div'); adjEl.className = 'klv2-adj-tip';
    stageEl.append(labelsEl, adjEl);

    const on = (t, ev, fn, opt) => { t.addEventListener(ev, fn, opt); cleanups.push(() => t.removeEventListener(ev, fn, opt)); };
    on(labelsEl, 'dblclick', (e) => {
      const ch = e.target?.closest?.('.klv2-lab-chip'); if (!ch) return;
      e.preventDefault(); e.stopPropagation(); openLabelDialog(Number(ch.dataset.idx));
    });
    on(labelsEl, 'contextmenu', (e) => {
      const ch = e.target?.closest?.('.klv2-lab-chip'); if (!ch) return;
      e.preventDefault(); e.stopPropagation();
      const m = ensureCtx(); if (!m) return;
      ctxState = { x: e.clientX, y: e.clientY, price: null, period: stNow().period };
      viewStack = [{ kind: 'chip', idx: Number(ch.dataset.idx) }];
      renderMenu();
    });
    on(document, 'pointerdown', (e) => {
      const t = e.target;
      if (ctxEl && !ctxEl.hidden && (!t || !ctxEl.contains(t))) { ctxEl.hidden = true; viewStack = []; }
      const pop = document.getElementById(POP_ID);
      if (pop && !pop.hidden && pop.dataset.owner === 'watch' && (!t || (!pop.contains(t) && !(watchAnchor && watchAnchor.contains(t))))) closeWatchPop();
      if (adjEl && adjEl.style.display === 'block' && (!t || !adjEl.contains(t))) hideXdxrTip();
    }, true);
    on(document, 'keydown', (e) => {
      if (e.key === 'Escape' && isMenuOpen()) { e.preventDefault(); e.stopPropagation(); closeMenus(); }
    }, true);
    if (store?.on) {
      cleanups.push(store.on(['code', 'open', 'annotations:loaded'], () => { renderLabels(); hideXdxrTip(); }));
      cleanups.push(store.on('stock:change', (info) => { if (info?.code) { syncWatchState(info.code); loadAlerts(info.code); } }));
    }
    renderLabels();
    if (stNow().code) syncWatchState(stNow().code);
    return true;
  }
  function destroy() {
    closeMenus();
    cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
    if (labelsEl) { labelsEl.remove(); labelsEl = null; }
    if (adjEl) { adjEl.remove(); adjEl = null; }
    stageEl = null;
  }
  return { mount, openContextMenu, openLabelDialog, openWatchPopover, showXdxrTip, hideXdxrTip, closeMenus, isMenuOpen, syncWatchState, delAlert, destroy };
}
