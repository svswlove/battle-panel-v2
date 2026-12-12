// 模拟道场 · 统一极速下单票 & 3 秒违纪冷静期确认弹窗（模式一 / 模式三复用）
import {
  LOGIC_TAGS, MOOD_TAGS, OVERRIDE_REASONS,
  emitToast, esc, extractErrorMessage, fmtMoney, fmtNum, normalizeCode, numOrNull,
} from './helpers.js';

const RING_R = 24;
const RING_C = 2 * Math.PI * RING_R;

export function createOrderModal({ scrimEl, api, onExecuted }) {
  let state = null;
  let timer = null;
  let busy = false;

  function stopTimer() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  function close() {
    stopTimer();
    busy = false;
    state = null;
    if (scrimEl) {
      scrimEl.hidden = true;
      scrimEl.innerHTML = '';
    }
  }

  function estPrice() {
    if (!state) return 0;
    const p = numOrNull(state.price);
    if (p && p > 0) return p;
    return numOrNull(state.refPrice) || 0;
  }

  function calcRisk1R() {
    const px = estPrice();
    const sl = numOrNull(state && state.stopLoss);
    const qty = Math.max(0, Math.floor(Number(state && state.qty) || 0));
    if (!px || !sl || sl <= 0 || sl >= px) return null;
    const pct = ((px - sl) / px) * 100;
    const loss = (px - sl) * qty;
    return { pct, loss };
  }

  function applyRatio(ratio) {
    if (!state) return;
    if (state.side === 'SELL') {
      const avail = Math.max(0, Math.floor(Number(state.availQty) || 0));
      if (avail <= 0) {
        emitToast('当前标的暂无 T+1 可卖股数');
        return;
      }
      if (ratio >= 0.99) {
        state.qty = avail;
      } else {
        const raw = Math.floor((avail * ratio) / 100) * 100;
        state.qty = raw > 0 ? raw : Math.min(avail, 100);
      }
    } else {
      const cash = Math.max(0, Number(state.availCash) || 0);
      const px = estPrice();
      if (px <= 0) {
        emitToast('请先输入参考价或限价后再按比例算手数');
        return;
      }
      const budget = cash * ratio * 0.998;
      const lots = Math.floor(budget / (px * 100));
      state.qty = Math.max(100, lots * 100);
    }
    render();
  }

  function buildPayload(extra) {
    const code = normalizeCode(state.tsCode);
    const px = numOrNull(state.price);
    const sl = numOrNull(state.stopLoss);
    const effPx = px && px > 0 ? px : (state.orderType === 'limit' ? (numOrNull(state.refPrice) || null) : null);
    return Object.assign({
      ts_code: code,
      name: state.name || '',
      side: state.side,
      order_type: state.orderType,
      qty: Math.max(0, Math.floor(Number(state.qty) || 0)),
      price: effPx,
      limit_price: state.orderType === 'limit' ? effPx : null,
      logic_tag: state.logicTag,
      tag: state.logicTag,
      mood_tag: state.moodTag,
      stop_loss_1r: sl && sl > 0 ? sl : null,
      note: String(state.note || '').trim(),
      in_plan: state.logicTag !== '计划外试探',
    }, extra || {});
  }

  function startCooldown(discipline, previewData) {
    stopTimer();
    const total = Math.max(1, Math.min(10, Number(discipline && discipline.cooldown_sec) || 3));
    state.step = 'cooldown';
    state.discipline = discipline || {};
    state.preview = previewData || null;
    state.cooldownTotal = total;
    state.cooldownLeft = total;
    state.overrideReason = state.overrideReason || '';
    render();
    timer = setInterval(() => {
      if (!state || state.step !== 'cooldown') { stopTimer(); return; }
      state.cooldownLeft = Math.max(0, state.cooldownLeft - 1);
      syncCooldownUi();
      if (state.cooldownLeft <= 0) stopTimer();
    }, 1000);
  }

  function syncCooldownUi() {
    if (!scrimEl || !state || state.step !== 'cooldown') return;
    const total = state.cooldownTotal || 3;
    const left = Math.max(0, state.cooldownLeft || 0);
    const pct = total > 0 ? (left / total) : 0;
    const fg = scrimEl.querySelector('.sim-cool-ring circle.fg');
    if (fg) fg.setAttribute('stroke-dashoffset', (RING_C * (1 - pct)).toFixed(1));
    const secEl = scrimEl.querySelector('.sim-cool-sec');
    if (secEl) secEl.textContent = left > 0 ? (left + 's') : '✓';
    const btn = scrimEl.querySelector('[data-act="force-submit"]');
    if (btn) {
      const hasReason = String(state.overrideReason || '').trim().length >= 2;
      btn.disabled = busy || left > 0 || !hasReason;
      btn.textContent = left > 0
        ? ('⏳ 冷静期倒计时 ' + left + 's…')
        : '🚨 明知违规，仍强制下单';
    }
  }

  async function submitOrder(forceOverride) {
    if (!state || busy) return;
    const code = normalizeCode(state.tsCode);
    const qty = Math.floor(Number(state.qty) || 0);
    if (!code) { emitToast('请输入 6 位证券代码'); return; }
    if (qty <= 0) { emitToast('请输入有效委托股数'); return; }
    if (state.orderType === 'limit' && !(numOrNull(state.price) > 0)) {
      emitToast('限价单必须输入正委托价');
      return;
    }
    busy = true;
    render();
    try {
      const payload = buildPayload(forceOverride
        ? { force_override: true, override_reason: String(state.overrideReason || '').trim() }
        : {});
      if (!forceOverride) {
        const pv = await api.post('/universe/' + encodeURIComponent(state.uid) + '/order/preview', payload);
        const qPx = pv && ((pv.quote && pv.quote.last) || (pv.preview && pv.preview.est_price));
        const qNm = pv && ((pv.preview && pv.preview.name) || (pv.quote && pv.quote.name));
        if (qPx && !state.refPrice) state.refPrice = Number(qPx);
        if (qNm && !state.name) state.name = String(qNm);
        const disc = (pv && pv.discipline) || {};
        if (disc.requires_cooldown || (pv && (pv.requires_cooldown || pv.needs_confirm))) {
          busy = false;
          startCooldown(disc, pv);
          return;
        }
      }
      const res = await api.post('/universe/' + encodeURIComponent(state.uid) + '/order', payload);
      if (res && res.needs_confirm && !forceOverride) {
        busy = false;
        startCooldown(res.discipline || {}, res);
        return;
      }
      if (res && res.ok === false) {
        const reason = res.reason || res.detail || (res.match && res.match.reason) || '委托未成交';
        emitToast('⚠ ' + reason);
        busy = false;
        render();
        return;
      }
      const status = (res && (res.status || (res.match && res.match.status))) || 'OK';
      const msg = status === 'PENDING'
        ? ('✓ 限价委托已挂单排队：' + code + ' ' + qty + '股')
        : ('✓ ' + (state.side === 'BUY' ? '买入' : '卖出') + '已成交：' + (state.name || code) + ' ' + qty + '股');
      emitToast(msg);
      const cb = onExecuted;
      close();
      if (typeof cb === 'function') await cb(res);
    } catch (err) {
      emitToast('下单失败：' + extractErrorMessage(err));
      busy = false;
      render();
    }
  }

  function renderForm() {
    const isBuy = state.side === 'BUY';
    const r1 = calcRisk1R();
    const px = estPrice();
    const estAmt = px > 0 ? px * Math.max(0, Number(state.qty) || 0) : 0;
    return '<div class="sim-modal" role="dialog" aria-modal="true" aria-label="极速下单票">'
      + '<div class="sim-modal-hd"><h3>⚡ 极速下单票 · ' + esc(state.universeName || state.uid) + '</h3>'
      + '<button type="button" class="sim-btn mini" data-act="close">✕ 关闭</button></div>'
      + '<div class="sim-side-seg">'
      + '<button type="button" class="sim-btn' + (isBuy ? ' buy' : '') + '" data-side="BUY">买入 BUY（红）</button>'
      + '<button type="button" class="sim-btn' + (!isBuy ? ' sell' : '') + '" data-side="SELL">卖出 SELL（绿）</button></div>'
      + '<div class="sim-field-grid">'
      + '<div class="sim-field"><label><span>证券代码</span><span class="sim-accent">' + esc(state.name || '输入代码自动匹配') + '</span></label>'
      + '<input class="sim-inp sim-mono" data-f="tsCode" value="' + esc(state.tsCode) + '" placeholder="如 300750 / 000001.SZ" /></div>'
      + '<div class="sim-field"><label><span>订单类型</span><span class="sim-mono">' + (px > 0 ? ('参考 ' + fmtNum(px, 2)) : '市价自动撮合') + '</span></label>'
      + '<select class="sim-sel" data-f="orderType"><option value="market"' + (state.orderType === 'market' ? ' selected' : '') + '>市价委托（含拟真滑点）</option>'
      + '<option value="limit"' + (state.orderType === 'limit' ? ' selected' : '') + '>限价委托（穿价撮合）</option></select></div>'
      + '<div class="sim-field"><label><span>委托价格</span><span class="sim-muted">' + (state.orderType === 'market' ? '可留空按现价' : '必填') + '</span></label>'
      + '<input class="sim-inp sim-mono" type="number" step="0.01" data-f="price" value="' + esc(state.price) + '" placeholder="' + (px > 0 ? fmtNum(px, 2) : '现价') + '" /></div>'
      + '<div class="sim-field"><label><span>委托股数</span><span class="sim-mono">' + (isBuy ? ('可用 ' + fmtMoney(state.availCash)) : ('可卖 ' + (state.availQty || 0) + ' 股')) + '</span></label>'
      + '<input class="sim-inp sim-mono" type="number" step="100" min="100" data-f="qty" value="' + esc(state.qty) + '" /></div></div>'
      + '<div class="sim-chips-wrap"><span class="sim-muted">快捷仓位：</span>'
      + '<button type="button" class="sim-chip" data-ratio="0.25">1/4 仓</button>'
      + '<button type="button" class="sim-chip" data-ratio="0.5">1/2 仓</button>'
      + '<button type="button" class="sim-chip" data-ratio="1">全仓</button>'
      + (estAmt > 0 ? '<span class="sim-pill accent sim-mono">预估金额 ' + fmtMoney(estAmt) + '</span>' : '') + '</div>'
      + (isBuy ? ('<div class="sim-field"><label><span>事前 1R 止损价（强烈建议设，避免裸奔违纪）</span>'
        + '<span class="sim-mono ' + (r1 ? 'sim-warn' : 'sim-muted') + '">'
        + (r1 ? ('1R 风险 -' + fmtNum(r1.pct, 2) + '% / 约 ' + fmtMoney(r1.loss)) : '未设有效止损') + '</span></label>'
        + '<div style="display:flex;gap:6px"><input class="sim-inp sim-mono" style="flex:1" type="number" step="0.01" data-f="stopLoss" value="' + esc(state.stopLoss) + '" placeholder="低于买价的止损线" />'
        + '<button type="button" class="sim-btn mini" data-sl-pct="0.95">-5%</button>'
        + '<button type="button" class="sim-btn mini" data-sl-pct="0.93">-7%</button>'
        + '<button type="button" class="sim-btn mini" data-sl-pct="0.90">-10%</button></div></div>') : '')
      + '<div class="sim-field"><label><span>1 秒逻辑标签（自动存档决策上下文）</span></label><div class="sim-chips-wrap">'
      + LOGIC_TAGS.map((t) => '<button type="button" class="sim-chip' + (state.logicTag === t.id ? ' on' : '') + '" data-logic="' + esc(t.id) + '" title="' + esc(t.hint) + '">' + esc(t.label) + '</button>').join('')
      + '</div></div>'
      + '<div class="sim-field"><label><span>当下心理状态（驱动 Tiltmeter 上头曲线）</span></label><div class="sim-chips-wrap">'
      + MOOD_TAGS.map((m) => {
        const cls = state.moodTag === m.id ? (m.tone === 'bad' ? ' on-bad' : (m.tone === 'warn' ? ' on-warn' : ' on')) : '';
        return '<button type="button" class="sim-chip' + cls + '" data-mood="' + esc(m.id) + '">' + esc(m.label) + '</button>';
      }).join('')
      + '</div></div>'
      + '<div class="sim-field"><label><span>一句话理由（可选）</span></label>'
      + '<input class="sim-inp" data-f="note" value="' + esc(state.note) + '" placeholder="如：主线分歧回踩五日线，跌破前低认赔" /></div>'
      + '<div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px">'
      + '<button type="button" class="sim-btn" data-act="close">取消</button>'
      + '<button type="button" class="sim-btn ' + (isBuy ? 'buy' : 'sell') + '" data-act="submit"' + (busy ? ' disabled' : '') + '>'
      + (busy ? '纪律审计与撮合中…' : (isBuy ? '⚡ 确认买入（纪律直检）' : '⚡ 确认卖出')) + '</button></div></div>';
  }

  function renderCooldown() {
    const disc = state.discipline || {};
    const flags = Array.isArray(disc.flags) ? disc.flags : [];
    const left = Math.max(0, state.cooldownLeft || 0);
    const total = state.cooldownTotal || 3;
    const offset = (RING_C * (1 - (total > 0 ? left / total : 0))).toFixed(1);
    const hasReason = String(state.overrideReason || '').trim().length >= 2;
    return '<div class="sim-modal is-cooldown" role="alertdialog" aria-modal="true" aria-label="违纪冷静期确认">'
      + '<div class="sim-modal-hd"><h3 class="sim-danger">🚨 纪律审计官拦截 · 3 秒违纪冷静期</h3>'
      + '<button type="button" class="sim-btn mini" data-act="back-edit">↩ 返回修改</button></div>'
      + '<div class="sim-cool-ring-wrap"><div class="sim-cool-ring">'
      + '<svg viewBox="0 0 60 60"><circle class="bg" cx="30" cy="30" r="' + RING_R + '"/>'
      + '<circle class="fg" cx="30" cy="30" r="' + RING_R + '" stroke-dasharray="' + RING_C.toFixed(1) + '" stroke-dashoffset="' + offset + '"/></svg>'
      + '<span class="sim-cool-sec">' + (left > 0 ? (left + 's') : '✓') + '</span></div>'
      + '<div style="min-width:0"><b class="sim-danger">检测到 ' + flags.length + ' 项交易纪律红线违规</b>'
      + '<div class="sim-muted" style="font-size:0.73rem;margin-top:3px">本单将在账本中被永久盖章为「违纪单」并计入 Tiltmeter 上头曲线。请深呼吸 3 秒，确认是否仍要硬干。</div></div></div>'
      + '<ul class="sim-viol-list">'
      + flags.map((f) => '<li class="sim-viol-item"><b>[' + esc(f.label || f.code) + ']</b> ' + esc(f.detail || '') + '</li>').join('')
      + '</ul>'
      + '<div class="sim-field"><label><span>必须选择或写明「明知违规，仍强行下单」的理由：</span></label>'
      + '<div class="sim-chips-wrap">'
      + OVERRIDE_REASONS.map((r) => '<button type="button" class="sim-chip' + (state.overrideReason === r ? ' on-warn' : '') + '" data-oreason="' + esc(r) + '">' + esc(r) + '</button>').join('')
      + '</div><input class="sim-inp" data-f="overrideReason" value="' + esc(state.overrideReason) + '" placeholder="输入至少 2 字的强行理由以解锁提交…" /></div>'
      + '<div style="display:flex;justify-content:space-between;gap:8px;margin-top:4px">'
      + '<button type="button" class="sim-btn primary" data-act="back-edit">🛡 返回设止损 / 降仓位</button>'
      + '<button type="button" class="sim-btn danger" data-act="force-submit"' + (busy || left > 0 || !hasReason ? ' disabled' : '') + '>'
      + (left > 0 ? ('⏳ 冷静期倒计时 ' + left + 's…') : '🚨 明知违规，仍强制下单') + '</button></div></div>';
  }

  function render() {
    if (!scrimEl || !state) return;
    scrimEl.hidden = false;
    scrimEl.innerHTML = state.step === 'cooldown' ? renderCooldown() : renderForm();
    bindDom();
  }

  function bindDom() {
    if (!scrimEl || !state) return;
    scrimEl.onclick = (ev) => {
      if (ev.target === scrimEl) { close(); return; }
      const btn = ev.target.closest('button');
      if (!btn) return;
      if (btn.dataset.act === 'close') { close(); return; }
      if (btn.dataset.act === 'back-edit') { stopTimer(); state.step = 'form'; render(); return; }
      if (btn.dataset.act === 'submit') { submitOrder(false); return; }
      if (btn.dataset.act === 'force-submit') { submitOrder(true); return; }
      if (btn.dataset.side) { state.side = btn.dataset.side; render(); return; }
      if (btn.dataset.ratio) { applyRatio(Number(btn.dataset.ratio)); return; }
      if (btn.dataset.logic) { state.logicTag = btn.dataset.logic; render(); return; }
      if (btn.dataset.mood) { state.moodTag = btn.dataset.mood; render(); return; }
      if (btn.dataset.oreason) { state.overrideReason = btn.dataset.oreason; render(); syncCooldownUi(); return; }
      if (btn.dataset.slPct) {
        const px = estPrice();
        if (px > 0) { state.stopLoss = (px * Number(btn.dataset.slPct)).toFixed(2); render(); }
        else emitToast('请先填写买入参考价');
      }
    };
    scrimEl.querySelectorAll('[data-f]').forEach((inp) => {
      const k = inp.dataset.f;
      inp.addEventListener('input', () => {
        state[k] = inp.value;
        if (k === 'overrideReason') syncCooldownUi();
        if (k === 'stopLoss' || k === 'price' || k === 'qty') {
          const r1 = calcRisk1R();
          const slLbl = scrimEl.querySelector('[data-f="stopLoss"]')?.closest('.sim-field')?.querySelector('label span:last-child');
          if (slLbl) slLbl.textContent = r1 ? ('1R 风险 -' + fmtNum(r1.pct, 2) + '% / 约 ' + fmtMoney(r1.loss)) : '未设有效止损';
        }
      });
      if (inp.tagName === 'SELECT') inp.addEventListener('change', () => { state[k] = inp.value; render(); });
    });
  }

  function open(opts) {
    stopTimer();
    const o = opts || {};
    state = {
      uid: String(o.uid || ''),
      universeName: String(o.universeName || o.uid || ''),
      side: String(o.side || 'BUY').toUpperCase() === 'SELL' ? 'SELL' : 'BUY',
      tsCode: String(o.tsCode || ''),
      name: String(o.name || ''),
      orderType: o.orderType === 'limit' ? 'limit' : 'market',
      price: o.price != null && o.price > 0 ? String(o.price) : '',
      refPrice: numOrNull(o.refPrice || o.price) || 0,
      qty: o.qty != null && o.qty > 0 ? Math.floor(Number(o.qty)) : 100,
      availCash: numOrNull(o.availCash) || 0,
      availQty: Math.max(0, Math.floor(Number(o.availQty) || 0)),
      stopLoss: o.stopLoss != null ? String(o.stopLoss) : '',
      logicTag: o.logicTag || LOGIC_TAGS[0].id,
      moodTag: o.moodTag || MOOD_TAGS[0].id,
      note: String(o.note || ''),
      step: 'form',
      discipline: null,
      overrideReason: '',
      cooldownLeft: 3,
      cooldownTotal: 3,
    };
    render();
  }

  return { open, close, isOpen: () => !!state, destroy: close };
}
