// 模拟交易卡片 · 表单构建、模态确认弹层与事件委托
import { esc, num, cn, toNum, COND_LABEL, COND_HINT, SIGNALS, SIGNAL_CN, QTY_QUICK, VALID_OPTS } from './sections.js';

function mkSelect(opts, val) {
  const s = document.createElement('select');
  opts.forEach(([v, txt]) => s.append(Object.assign(document.createElement('option'), { value: v, textContent: txt })));
  if (val != null) s.value = val;
  return s;
}

export function makeDomHelpers(wrap) {
  const mk = (tag, cls, text, attrs) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    if (attrs) Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    return el;
  };
  const div = (cls, text) => mk('div', cls, text);
  const btn = (cls, text, attrs) => Object.assign(mk('button', cls, text, attrs), { type: 'button' });
  const input = (type, value, cls, extra) => Object.assign(mk('input', cls), { type, value: value == null ? '' : String(value) }, extra);
  const seg = (name, opts) => {
    const box = mk('div', 'pp-seg', null, { 'data-segbox': name });
    opts.forEach(([v, l, on]) => box.append(btn(on ? 'on' : '', l, { 'data-seg': v })));
    return box;
  };
  const segVal = (name) => wrap.querySelector(`[data-segbox="${name}"] button.on`)?.getAttribute('data-seg') ?? null;
  return { div, btn, input, seg, segVal };
}

export function buildPaperForms({ secForm, secCondForm, S, helpers }) {
  const { div, btn, input, seg } = helpers;
  const row = (...nodes) => { const r = div('pp-row'); r.append(...nodes); return r; };
  const fRow = (label, ...nodes) => row(div('pp-lab', label), ...nodes);

  const fHd = Object.assign(div('pp-sec-hd'), { innerHTML: '<b>下单（受控确认）</b><span class="pp-sec-n">提交前必须过确认弹层 · Enter 不触发</span>' });
  const inpCode = input('text', '', 'pp-w', { placeholder: '如 600519' }), nameEcho = div('pp-muted', '');
  const labPrice = div('pp-lab', '价格'), inpPrice = input('number', '', 'pp-w', { step: '0.01' }), priceUnit = div('pp-muted', '元（限价单必填）');
  const rowPrice = row(labPrice, inpPrice, priceUnit);
  const inpQty = input('number', '100', 'pp-w', { step: '100' });
  const btnLock = Object.assign(btn('pp-btn', '数量锁：关', { 'data-lock': '1' }), { title: '锁住数量，解锁才能改（旧版 ko_lock 同义）' });
  const chips = div('pp-chips'); chips.setAttribute('data-chips', '1');
  QTY_QUICK.forEach(([v, l]) => chips.append(btn('', l, { 'data-qquick': v })));
  const inpName = input('text', '', '', { placeholder: '名称备注（可选，默认自动回显）' });
  const infoLine = div('pp-muted', ''), btnSubmit = btn('pp-btn submit', '确认下单', { 'data-submit-order': '1' });

  secForm.append(
    fHd, fRow('代码', inpCode, nameEcho),
    fRow('方向', seg('side', [['buy', '买入', true], ['sell', '卖出', false]])),
    fRow('委托', seg('otype', [['limit', '限价', true], ['market', '市价', false]])),
    rowPrice, fRow('数量', inpQty, div('pp-muted', '股'), btnLock, chips),
    fRow('名称', inpName), row(infoLine), row(btnSubmit),
  );

  const cHd = div('pp-sec-hd'), cTitle = Object.assign(div('', ''), { innerHTML: '<b>条件单（九类）</b>' }), cCount = div('pp-sec-n', '');
  cHd.append(cTitle, cCount, btn('pp-btn', '立即评估', { 'data-eval': '1' }), btn('pp-btn', '展开', { 'data-cond-toggle': '1' }));
  const cBody = Object.assign(div(''), { hidden: true }), selCType = mkSelect(Object.entries(COND_LABEL), 'stop_loss');
  const cHint = div('pp-hint', COND_HINT.stop_loss), cFields = div(''), cQtyHint = div('pp-hint', '');
  const inpCQty = input('number', '100', 'pp-w', { step: '100' }), selCValid = mkSelect(VALID_OPTS, '3');
  const labOco = Object.assign(document.createElement('label'), { className: 'pp-muted' });
  const inpOco = Object.assign(document.createElement('input'), { type: 'checkbox' });
  labOco.append(inpOco, document.createTextNode(' OCO 二选一'));

  cBody.append(
    fRow('类型', selCType), cHint, cFields, fRow('数量', inpCQty, div('pp-muted', '股')), cQtyHint,
    fRow('委托', seg('cotype', [['market', '市价', true], ['limit', '限价', false]])), fRow('有效期', selCValid),
    fRow('确认', seg('cconf', [['1', '1 次', true], ['2', '2 次', false], ['3', '3 次', false]]), labOco),
    row(btn('pp-btn submit', '提交条件单', { 'data-submit-cond': '1' })),
  );
  secCondForm.append(cHd, cBody);

  const buildCondFields = () => {
    const t = S.condType; cFields.innerHTML = '';
    if (t === 'time_order') {
      const inp = input('time', '14:55'); inp.setAttribute('data-cond', 'at');
      cFields.append(fRow('时间', inp), fRow('方向', seg('cside', [['buy', '买入', true], ['sell', '卖出', false]])));
    } else if (t === 'trailing_sell' || t === 'rebound_buy') {
      const inp = input('number', '1.5', '', { step: '0.1' }); inp.setAttribute('data-cond', 'pct');
      cFields.append(fRow('幅度', inp, div('pp-muted', '%')),
        div('pp-hint', `自条件单生效起的${t === 'trailing_sell' ? '最高' : '最低'}价反向走这么多即触发（5s 一轮采样）`));
    } else if (t === 'signal_buy') {
      const sel = mkSelect(SIGNALS); sel.setAttribute('data-cond', 'sig');
      cFields.append(fRow('信号', sel), div('pp-hint', '分钟 K 闭合判定（服务端信号库同源），命中即按市价买入；手工单当日已有成交则自动引擎让开。本卡不承诺必触发（触发依赖信号库可用）。'));
    } else if (t === 'breakeven_stop' || t === 'ma5_break') {
      const hint = div('pp-hint', ''); hint.setAttribute('data-cond', 'linehint'); cFields.append(hint);
    } else {
      const inp = input('number', '', '', { step: '0.01' }); inp.setAttribute('data-cond', 'trig');
      cFields.append(
        fRow('触发价', inp, div('pp-muted', '元')), div('pp-hint', t === 'stop_loss' ? '必须低于现价' : '必须高于现价'),
        fRow('ATR 缓冲', seg('cbuf', [['0', '无', true], ['0.3', '0.3×ATR', false]])),
        div('pp-hint', t === 'stop_loss'
          ? '不勾：到价就卖。勾 0.3×ATR：盘中需跌破止损线 0.3×ATR 才卖（防毛刺），14:55 后破线即卖'
          : '不勾：到价就卖。勾 0.3×ATR：需超过触发价 0.3×ATR 才卖'),
      );
    }
  };
  buildCondFields();
  return {
    inpCode, nameEcho, inpPrice, rowPrice, labPrice, priceUnit, inpQty, btnLock, chips, inpName,
    infoLine, btnSubmit, cCount, cBody, selCType, cHint, cFields, cQtyHint, inpCQty, selCValid, inpOco, buildCondFields,
  };
}

export function createModalController({ root, S, helpers }) {
  const { div, btn } = helpers;
  const closeModal = () => {
    if (!S.modal) return;
    document.removeEventListener('keydown', onModalKey, true);
    S.modal.remove(); S.modal = null;
  };
  const onModalKey = (ev) => {
    if (!ev) return;
    if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); }
    else if (ev.key === 'Escape') { ev.preventDefault(); closeModal(); }
  };
  S.modalKey = onModalKey;
  const openModal = (opts) => {
    closeModal();
    const mask = div('pp-mask'), box = div('pp-modal');
    mask.setAttribute('data-mask', '1');
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-label', opts.title);
    const hd = Object.assign(div('pp-modal-hd'), { innerHTML: `<b>${esc(opts.title)}</b><span class="pp-badge paper">纸面</span>` });
    const body = Object.assign(div('pp-modal-body'), {
      innerHTML: `<table class="pp-tbl"><tbody>${opts.rows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join('')}</tbody></table>`,
    });
    const ft = div('pp-modal-ft'), btnCancel = btn('pp-btn', '取消', { 'data-modal-cancel': '1' });
    const btnOk = btn('pp-btn danger', opts.okText || '确认提交', { 'data-modal-ok': '1' });
    ft.append(btnCancel, btnOk); box.append(hd, body, div('pp-modal-note', opts.note || ''), ft);
    mask.append(box); root.append(mask); S.modal = mask;
    btnCancel.addEventListener('click', closeModal);
    mask.addEventListener('click', (ev) => { if (ev.target === mask) closeModal(); });
    mask.addEventListener('keydown', onModalKey, true);
    document.addEventListener('keydown', onModalKey, true);
    btnOk.addEventListener('click', async () => {
      if (S.submitting) return;
      S.submitting = true;
      btnOk.disabled = true;
      btnCancel.disabled = true;
      btnOk.textContent = '提交中…';
      try { await opts.onConfirm(); } finally {
        S.submitting = false;
        if (btnOk.isConnected) btnOk.disabled = false;
        if (btnCancel.isConnected) btnCancel.disabled = false;
        closeModal();
      }
    });
  };
  return { closeModal, onModalKey, openModal };
}

export function bindPaperEvents({ wrap, S, els, fns }) {
  const resetArm = (b, idle) => { b.setAttribute('data-arm', '0'); b.textContent = idle; b.className = 'pp-btn'; };
  const arm = (b, idle, armTxt, action) => {
    if (b.getAttribute('data-arm') === '1') { resetArm(b, idle); action(); return; }
    b.setAttribute('data-arm', '1'); b.textContent = armTxt; b.className = 'pp-btn danger';
    if (S.armTimer) clearTimeout(S.armTimer);
    S.armTimer = setTimeout(() => { if (b.isConnected) resetArm(b, idle); }, 4000);
  };
  wrap.addEventListener('click', (ev) => {
    const t = ev.target; if (!t?.closest) return;
    const segBtn = t.closest('[data-seg]');
    if (segBtn) {
      const box = segBtn.closest('[data-segbox]') || segBtn.closest('.pp-seg');
      if (box) {
        box.querySelectorAll('button').forEach((b) => b.classList.remove('on'));
        segBtn.classList.add('on');
        const name = box.getAttribute('data-segbox');
        if (name === 'otype') fns.syncPriceRow();
        else if (name === 'side') fns.syncLock();
        else if (name === 'cside' || name === 'cotype') fns.render();
      }
      return;
    }
    if (t.closest('[data-refresh]')) return fns.load();
    const ct = t.closest('[data-cond-toggle]');
    if (ct) { els.cBody.hidden = !els.cBody.hidden; ct.textContent = els.cBody.hidden ? '展开' : '收起'; if (!els.cBody.hidden) fns.render(); return; }
    if (t.closest('[data-lock]')) {
      if (fns.segVal('side') !== 'buy') return fns.showToast('数量锁只对买入生效（卖出永远可改）');
      fns.setQtyLocked(!fns.getQtyLocked()); fns.syncLock();
      return fns.showToast(fns.getQtyLocked() ? '已锁定数量' : '已解锁，可修改');
    }
    const quick = t.closest('[data-qquick]');
    if (quick) return fns.applyQuick(quick.getAttribute('data-qquick'));
    if (t.closest('[data-submit-order]')) {
      const side = fns.segVal('side') === 'buy' ? 'buy' : 'sell', otype = fns.segVal('otype') === 'limit' ? 'limit' : 'market';
      const code = String(els.inpCode.value || '').trim(), qty = Math.floor(toNum(els.inpQty.value) || 0), price = toNum(els.inpPrice.value);
      if (!code) return fns.setStatus('请先填代码', true);
      if (qty <= 0) return fns.setStatus('数量要大于 0', true);
      if (otype === 'limit' && !(price > 0)) return fns.setStatus('限价单必须填写价格', true);
      const nm = fns.resolveName(code);
      return fns.openModal({
        title: '确认下单', okText: side === 'buy' ? '确认买入（纸面）' : '确认卖出（纸面）', onConfirm: fns.orderSubmit,
        rows: [['代码', code + (nm ? `（${nm}）` : '')], ['方向', side === 'buy' ? '买入' : '卖出'],
          ['数量', num(qty, 0) + ' 股'], ['价格', otype === 'limit' ? `${num(price, 3)} 元（限价）` : '市价（不填价格）']],
        note: '请核对四要素；本单只进纸面账本，无实盘通道。确认需鼠标点击，Enter 不触发。',
      });
    }
    if (t.closest('[data-submit-cond]')) {
      const code = String(els.inpCode.value || '').trim(), qty = Math.floor(toNum(els.inpCQty.value) || 0);
      if (!code) return fns.setStatus('请先填代码', true);
      if (qty <= 0) return fns.setStatus('数量要大于 0', true);
      const t2 = S.condType, qv = (k) => els.cFields.querySelector(`[data-cond="${k}"]`);
      const trigText = t2 === 'time_order' ? `${qv('at')?.value || '14:55'} ${fns.segVal('cside') === 'sell' ? '卖出' : '买入'}`
        : (t2 === 'trailing_sell' || t2 === 'rebound_buy') ? `${num(qv('pct')?.value, 1)}%`
        : t2 === 'signal_buy' ? cn(SIGNAL_CN, qv('sig')?.value || 'BREAKOUT')
        : (t2 === 'breakeven_stop' || t2 === 'ma5_break') ? fns.lineCondText() : `${num(qv('trig')?.value, 3)} 元`;
      const v = Number(els.selCValid.value || 0), nm = fns.resolveName(code);
      return fns.openModal({
        title: '确认提交条件单', okText: '确认提交（纸面）', onConfirm: fns.condSubmit,
        rows: [['代码', code + (nm ? `（${nm}）` : '')], ['类型', cn(COND_LABEL, t2)], ['触发参数', trigText],
          ['数量', num(qty, 0) + ' 股'], ['委托', (fns.segVal('cotype') || 'market') === 'limit' ? '限价' : '市价'],
          ['有效期', v ? `${v} 天（到期自动过期）` : '当日']],
        note: '条件单只在触发条件命中时才下单；本卡只做纸面。确认需鼠标点击，Enter 不触发。',
      });
    }
    const co = t.closest('[data-cancel-order]'), cc = t.closest('[data-cancel-cond]'), ev2 = t.closest('[data-eval]');
    if (co) return arm(co, '撤单', '确认撤单？', () => fns.cancelOrder(co.getAttribute('data-cancel-order')));
    if (cc) return arm(cc, '撤单', '确认撤单？', () => fns.cancelCond(cc.getAttribute('data-cancel-cond')));
    if (ev2) arm(ev2, '立即评估', '确认评估？', fns.runEvaluate);
  });
  els.selCType.addEventListener('change', () => {
    S.condType = els.selCType.value || 'stop_loss';
    els.cHint.textContent = COND_HINT[S.condType] || '';
    fns.buildCondFields(); fns.render();
  });
}
