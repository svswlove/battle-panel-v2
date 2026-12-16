// 模拟道场 · 统一极速下单票弹窗（模式一 / 模式三复用，无事前止损红线提示）
import { LOGIC_TAGS, MOOD_TAGS, OVERRIDE_REASONS, emitToast, esc, extractErrorMessage, fmtMoney, fmtNum, normalizeCode, numOrNull } from './helpers.js';

const RING_R = 24, RING_C = 2 * Math.PI * RING_R;

export function createOrderModal({ scrimEl, api, onExecuted }) {
  let state = null, timer = null, busy = false;
  const stopTimer = () => { if (timer) { clearInterval(timer); timer = null; } };
  const close = () => { stopTimer(); busy = false; state = null; if (scrimEl) { scrimEl.onclick = null; scrimEl.hidden = true; scrimEl.innerHTML = ''; } };
  const estPrice = () => { const p = numOrNull(state?.price); return (p && p > 0) ? p : (numOrNull(state?.refPrice) || 0); };

  function applyRatio(ratio) {
    if (!state) return;
    if (state.side === 'SELL') {
      const avail = Math.max(0, Math.floor(Number(state.availQty) || 0));
      if (avail <= 0) { emitToast('当前标的暂无可卖股数'); return; }
      const raw = Math.floor((avail * ratio) / 100) * 100;
      state.qty = ratio >= 0.99 ? avail : (raw > 0 ? raw : Math.min(avail, 100));
    } else {
      const px = estPrice();
      if (px <= 0) { emitToast('请先输入参考价或限价后再按比例算手数'); return; }
      state.qty = Math.max(100, Math.floor((Math.max(0, Number(state.availCash) || 0) * ratio * 0.998) / (px * 100)) * 100);
    }
    render();
  }

  function startCooldown(discipline, previewData) {
    stopTimer();
    const total = Math.max(1, Math.min(10, Number(discipline?.cooldown_sec) || 3));
    Object.assign(state, { step: 'cooldown', discipline: discipline || {}, preview: previewData || null, cooldownTotal: total, cooldownLeft: total, overrideReason: state.overrideReason || '' });
    render();
    timer = setInterval(() => {
      if (state?.step !== 'cooldown') { stopTimer(); return; }
      state.cooldownLeft = Math.max(0, state.cooldownLeft - 1);
      syncCooldownUi();
      if (state.cooldownLeft <= 0) stopTimer();
    }, 1000);
  }

  function syncCooldownUi() {
    if (!scrimEl || state?.step !== 'cooldown') return;
    const total = state.cooldownTotal || 3, left = Math.max(0, state.cooldownLeft || 0);
    scrimEl.querySelector('.sim-cool-ring circle.fg')?.setAttribute('stroke-dashoffset', (RING_C * (1 - (total > 0 ? left / total : 0))).toFixed(1));
    const secEl = scrimEl.querySelector('.sim-cool-sec'); if (secEl) secEl.textContent = left > 0 ? `${left}s` : '✓';
    const btn = scrimEl.querySelector('[data-act="force-submit"]');
    if (btn) { btn.disabled = busy || left > 0 || String(state.overrideReason || '').trim().length < 2; btn.textContent = left > 0 ? `⏳ 冷静期倒计时 ${left}s…` : '确认继续下单'; }
  }

  async function submitOrder(forceOverride) {
    if (!state || busy) return;
    const code = normalizeCode(state.tsCode), qty = Math.floor(Number(state.qty) || 0);
    if (!code) { emitToast('请输入 6 位证券代码'); return; }
    if (qty <= 0) { emitToast('请输入有效委托股数'); return; }
    if (state.orderType === 'limit' && !(numOrNull(state.price) > 0)) { emitToast('限价单必须输入正委托价'); return; }
    busy = true; render();
    try {
      const px = numOrNull(state.price), effPx = px && px > 0 ? px : (state.orderType === 'limit' ? (numOrNull(state.refPrice) || null) : null);
      const payload = Object.assign({
        ts_code: code, name: state.name || '', side: state.side, order_type: state.orderType, qty,
        price: effPx, limit_price: state.orderType === 'limit' ? effPx : null,
        logic_tag: state.logicTag, tag: state.logicTag, mood_tag: state.moodTag,
        note: String(state.note || '').trim(), in_plan: state.logicTag !== '计划外试探',
      }, forceOverride ? { force_override: true, override_reason: String(state.overrideReason || '').trim() } : null);
      const uPath = `/universe/${encodeURIComponent(state.uid)}/order`;
      if (!forceOverride) {
        const pv = await api.post(uPath + '/preview', payload);
        const qPx = pv?.quote?.last || pv?.preview?.est_price, qNm = pv?.preview?.name || pv?.quote?.name;
        if (qPx && !state.refPrice) state.refPrice = Number(qPx);
        if (qNm && !state.name) state.name = String(qNm);
        if (pv?.discipline?.requires_cooldown || pv?.requires_cooldown || pv?.needs_confirm) { busy = false; startCooldown(pv.discipline || {}, pv); return; }
      }
      const res = await api.post(uPath, payload);
      if (res?.needs_confirm && !forceOverride) { busy = false; startCooldown(res.discipline || {}, res); return; }
      if (res?.ok === false) { emitToast('⚠ ' + (res.reason || res.detail || res.match?.reason || '委托未成交')); busy = false; render(); return; }
      const status = res?.status || res?.match?.status || 'OK';
      emitToast(status === 'PENDING' ? `✓ 限价委托已挂单排队：${code} ${qty}股` : `✓ ${state.side === 'BUY' ? '买入' : '卖出'}已成交：${state.name || code} ${qty}股`);
      const cb = onExecuted; close(); await cb?.(res);
    } catch (err) { emitToast('下单失败：' + extractErrorMessage(err)); busy = false; render(); }
  }

  function renderForm() {
    const isBuy = state.side === 'BUY', px = estPrice(), estAmt = px > 0 ? px * Math.max(0, Number(state.qty) || 0) : 0;
    const fields = [
      ['证券代码', `<span class="sim-accent">${esc(state.name || '输入代码自动匹配')}</span>`, `<input class="sim-inp sim-mono" data-f="tsCode" value="${esc(state.tsCode)}" placeholder="如 300750 / 000001.SZ" />`],
      ['订单类型', `<span class="sim-mono">${px > 0 ? '参考 ' + fmtNum(px, 2) : '市价自动撮合'}</span>`, `<select class="sim-sel" data-f="orderType"><option value="market"${state.orderType === 'market' ? ' selected' : ''}>市价委托（含拟真滑点）</option><option value="limit"${state.orderType === 'limit' ? ' selected' : ''}>限价委托（穿价撮合）</option></select>`],
      ['委托价格', `<span class="sim-muted">${state.orderType === 'market' ? '可留空按现价' : '必填'}</span>`, `<input class="sim-inp sim-mono" type="number" step="0.01" data-f="price" value="${esc(state.price)}" placeholder="${px > 0 ? fmtNum(px, 2) : '现价'}" />`],
      ['委托股数', `<span class="sim-mono">${isBuy ? '可用 ' + fmtMoney(state.availCash) : `可卖 ${state.availQty || 0} 股`}</span>`, `<input class="sim-inp sim-mono" type="number" step="100" min="100" data-f="qty" value="${esc(state.qty)}" />`],
    ];
    return `<div class="sim-modal" role="dialog" aria-modal="true" aria-label="极速下单票">
      <div class="sim-modal-hd"><h3>⚡ 极速下单 · ${esc(state.universeName || state.uid)}</h3><button type="button" class="sim-btn mini" data-act="close">✕ 关闭</button></div>
      <div class="sim-side-seg"><button type="button" class="sim-btn${isBuy ? ' buy' : ''}" data-side="BUY">买入 BUY（红）</button><button type="button" class="sim-btn${!isBuy ? ' sell' : ''}" data-side="SELL">卖出 SELL（绿）</button></div>
      <div class="sim-field-grid">${fields.map(([l, r, ctl]) => `<div class="sim-field"><label><span>${l}</span>${r}</label>${ctl}</div>`).join('')}</div>
      <div class="sim-chips-wrap"><span class="sim-muted">快捷仓位：</span>${[['0.25', '1/4 仓'], ['0.5', '1/2 仓'], ['1', '全仓']].map(([r, t]) => `<button type="button" class="sim-chip" data-ratio="${r}">${t}</button>`).join('')}${estAmt > 0 ? `<span class="sim-pill accent sim-mono">预估金额 ${fmtMoney(estAmt)}</span>` : ''}</div>
      <div class="sim-field"><label><span>逻辑标签（可选记录）</span></label><div class="sim-chips-wrap">${LOGIC_TAGS.map((t) => `<button type="button" class="sim-chip${state.logicTag === t.id ? ' on' : ''}" data-logic="${esc(t.id)}" title="${esc(t.hint)}">${esc(t.label)}</button>`).join('')}</div></div>
      <div class="sim-field"><label><span>当下心理状态（可选记录）</span></label><div class="sim-chips-wrap">${MOOD_TAGS.map((m) => `<button type="button" class="sim-chip${state.moodTag === m.id ? (m.tone === 'bad' ? ' on-bad' : (m.tone === 'warn' ? ' on-warn' : ' on')) : ''}" data-mood="${esc(m.id)}">${esc(m.label)}</button>`).join('')}</div></div>
      <div class="sim-field"><label><span>一句话理由（可选）</span></label><input class="sim-inp" data-f="note" value="${esc(state.note)}" placeholder="如：主线分歧回踩五日线试仓" /></div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px"><button type="button" class="sim-btn" data-act="close">取消</button><button type="button" class="sim-btn ${isBuy ? 'buy' : 'sell'}" data-act="submit"${busy ? ' disabled' : ''}>${busy ? '委托撮合中…' : (isBuy ? '⚡ 确认买入' : '⚡ 确认卖出')}</button></div></div>`;
  }

  function renderCooldown() {
    const flags = Array.isArray(state.discipline?.flags) ? state.discipline.flags : [];
    const left = Math.max(0, state.cooldownLeft || 0), total = state.cooldownTotal || 3;
    const offset = (RING_C * (1 - (total > 0 ? left / total : 0))).toFixed(1), hasReason = String(state.overrideReason || '').trim().length >= 2;
    return `<div class="sim-modal is-cooldown" role="alertdialog" aria-modal="true" aria-label="风控复核确认">
      <div class="sim-modal-hd"><h3 class="sim-danger">⚠ 仓位风控复核</h3><button type="button" class="sim-btn mini" data-act="back-edit">↩ 返回修改</button></div>
      <div class="sim-cool-ring-wrap"><div class="sim-cool-ring"><svg viewBox="0 0 60 60"><circle class="bg" cx="30" cy="30" r="${RING_R}"/><circle class="fg" cx="30" cy="30" r="${RING_R}" stroke-dasharray="${RING_C.toFixed(1)}" stroke-dashoffset="${offset}"/></svg><span class="sim-cool-sec">${left > 0 ? left + 's' : '✓'}</span></div>
        <div style="min-width:0"><b class="sim-danger">检测到 ${flags.length} 项仓位风控提示</b><div class="sim-muted" style="font-size:0.73rem;margin-top:3px">确认是否按原委托继续提交，或返回调整委托仓位。</div></div></div>
      <ul class="sim-viol-list">${flags.map((f) => `<li class="sim-viol-item"><b>[${esc(f.label || f.code)}]</b> ${esc(f.detail || '')}</li>`).join('')}</ul>
      <div class="sim-field"><label><span>补充备注原因（至少 2 字）：</span></label>
        <div class="sim-chips-wrap">${OVERRIDE_REASONS.map((r) => `<button type="button" class="sim-chip${state.overrideReason === r ? ' on-warn' : ''}" data-oreason="${esc(r)}">${esc(r)}</button>`).join('')}</div>
        <input class="sim-inp" data-f="overrideReason" value="${esc(state.overrideReason)}" placeholder="输入备注原因以继续提交…" /></div>
      <div style="display:flex;justify-content:space-between;gap:8px;margin-top:4px"><button type="button" class="sim-btn primary" data-act="back-edit">↩ 返回调整委托</button><button type="button" class="sim-btn danger" data-act="force-submit"${busy || left > 0 || !hasReason ? ' disabled' : ''}>${left > 0 ? `⏳ 冷静期倒计时 ${left}s…` : '确认继续下单'}</button></div></div>`;
  }

  function render() {
    if (!scrimEl || !state) return;
    scrimEl.hidden = false;
    scrimEl.innerHTML = state.step === 'cooldown' ? renderCooldown() : renderForm();
    const ACTS = { close, 'back-edit': () => { stopTimer(); state.step = 'form'; render(); }, submit: () => submitOrder(false), 'force-submit': () => submitOrder(true) };
    scrimEl.onclick = (ev) => {
      if (ev.target === scrimEl) { close(); return; }
      const d = ev.target.closest('button')?.dataset;
      if (!d) return;
      if (ACTS[d.act]) ACTS[d.act]();
      else if (d.side) { state.side = d.side; render(); }
      else if (d.ratio) applyRatio(Number(d.ratio));
      else if (d.logic) { state.logicTag = state.logicTag === d.logic ? '' : d.logic; render(); }
      else if (d.mood) { state.moodTag = state.moodTag === d.mood ? '' : d.mood; render(); }
      else if (d.oreason) { state.overrideReason = d.oreason; render(); syncCooldownUi(); }
    };
    scrimEl.querySelectorAll('[data-f]').forEach((inp) => {
      const k = inp.dataset.f;
      inp.addEventListener('input', () => { state[k] = inp.value; if (k === 'overrideReason') syncCooldownUi(); });
      if (inp.tagName === 'SELECT') inp.addEventListener('change', () => { state[k] = inp.value; render(); });
    });
  }

  function open(o = {}) {
    stopTimer();
    state = {
      uid: String(o.uid || ''), universeName: String(o.universeName || o.uid || ''), side: String(o.side || 'BUY').toUpperCase() === 'SELL' ? 'SELL' : 'BUY',
      tsCode: String(o.tsCode || ''), name: String(o.name || ''), orderType: o.orderType === 'limit' ? 'limit' : 'market',
      price: o.price != null && o.price > 0 ? String(o.price) : '', refPrice: numOrNull(o.refPrice || o.price) || 0,
      qty: o.qty != null && o.qty > 0 ? Math.floor(Number(o.qty)) : 100, availCash: numOrNull(o.availCash) || 0, availQty: Math.max(0, Math.floor(Number(o.availQty) || 0)),
      logicTag: o.logicTag ? String(o.logicTag) : '', moodTag: o.moodTag ? String(o.moodTag) : '', note: String(o.note || ''),
      step: 'form', discipline: null, overrideReason: '', cooldownLeft: 3, cooldownTotal: 3,
    };
    render();
  }
  return { open, close, isOpen: () => !!state, destroy: close };
}
