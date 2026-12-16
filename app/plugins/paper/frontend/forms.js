// 模拟交易卡片 · 表单构建、模态确认弹层与事件委托
import { esc, num, cn, toNum, COND_LABEL, COND_HINT, SIGNALS, SIGNAL_CN, QTY_QUICK, VALID_OPTS } from './sections.js';

function mkSelect(opts, val) {
  const s = document.createElement('select');
  opts.forEach(([v, txt]) => {
    const o = document.createElement('option');
    o.value = v; o.textContent = txt; s.append(o);
  });
  if (val != null) s.value = val;
  return s;
}

export function buildPaperForms({ secForm, secCondForm, S, helpers }) {
  const { div, btn, input, seg } = helpers;
  const row = (...nodes) => { const r = div('pp-row'); r.append(...nodes); return r; };

  const fHd = div('pp-sec-hd');
  fHd.innerHTML = '<b>下单（受控确认）</b><span class="pp-sec-n">提交前必须过确认弹层 · Enter 不触发</span>';
  const inpCode = input('text', '', 'pp-w'); inpCode.placeholder = '如 600519';
  const nameEcho = div('pp-muted', '');
  const labPrice = div('pp-lab', '价格');
  const inpPrice = input('number', '', 'pp-w'); inpPrice.step = '0.01';
  const priceUnit = div('pp-muted', '元（限价单必填）');
  const rowPrice = row(labPrice, inpPrice, priceUnit);

  const inpQty = input('number', '100', 'pp-w'); inpQty.step = '100';
  const btnLock = btn('pp-btn', '数量锁：关', { 'data-lock': '1' });
  btnLock.title = '锁住数量，解锁才能改（旧版 ko_lock 同义）';
  const chips = div('pp-chips'); chips.setAttribute('data-chips', '1');
  QTY_QUICK.forEach(([v, l]) => chips.append(btn('', l, { 'data-qquick': v })));

  const inpName = input('text', ''); inpName.placeholder = '名称备注（可选，默认自动回显）';
  const infoLine = div('pp-muted', '');
  const btnSubmit = btn('pp-btn submit', '确认下单', { 'data-submit-order': '1' });

  secForm.append(
    fHd,
    row(div('pp-lab', '代码'), inpCode, nameEcho),
    row(div('pp-lab', '方向'), seg('side', [['buy', '买入', true], ['sell', '卖出', false]])),
    row(div('pp-lab', '委托'), seg('otype', [['limit', '限价', true], ['market', '市价', false]])),
    rowPrice,
    row(div('pp-lab', '数量'), inpQty, div('pp-muted', '股'), btnLock, chips),
    row(div('pp-lab', '名称'), inpName),
    row(infoLine),
    row(btnSubmit),
  );

  const cHd = div('pp-sec-hd');
  const cTitle = div('', ''); cTitle.innerHTML = '<b>条件单（九类）</b>';
  const cCount = div('pp-sec-n', '');
  cHd.append(cTitle, cCount, btn('pp-btn', '立即评估', { 'data-eval': '1' }), btn('pp-btn', '展开', { 'data-cond-toggle': '1' }));
  const cBody = div(''); cBody.hidden = true;

  const selCType = mkSelect(Object.keys(COND_LABEL).map((k) => [k, COND_LABEL[k]]), 'stop_loss');
  const cHint = div('pp-hint', COND_HINT.stop_loss);
  const cFields = div('');
  const cQtyHint = div('pp-hint', '');
  const inpCQty = input('number', '100', 'pp-w'); inpCQty.step = '100';
  const selCValid = mkSelect(VALID_OPTS, '3');
  const labOco = document.createElement('label'); labOco.className = 'pp-muted';
  const inpOco = document.createElement('input'); inpOco.type = 'checkbox';
  labOco.append(inpOco, document.createTextNode(' OCO 二选一'));

  cBody.append(
    row(div('pp-lab', '类型'), selCType), cHint, cFields,
    row(div('pp-lab', '数量'), inpCQty, div('pp-muted', '股')), cQtyHint,
    row(div('pp-lab', '委托'), seg('cotype', [['market', '市价', true], ['limit', '限价', false]])),
    row(div('pp-lab', '有效期'), selCValid),
    row(div('pp-lab', '确认'), seg('cconf', [['1', '1 次', true], ['2', '2 次', false], ['3', '3 次', false]]), labOco),
    row(btn('pp-btn submit', '提交条件单', { 'data-submit-cond': '1' })),
  );
  secCondForm.append(cHd, cBody);

  const buildCondFields = () => {
    const t = S.condType;
    cFields.innerHTML = '';
    if (t === 'time_order') {
      const inp = input('time', '14:55'); inp.setAttribute('data-cond', 'at');
      cFields.append(row(div('pp-lab', '时间'), inp),
        row(div('pp-lab', '方向'), seg('cside', [['buy', '买入', true], ['sell', '卖出', false]])));
    } else if (t === 'trailing_sell' || t === 'rebound_buy') {
      const inp = input('number', '1.5'); inp.step = '0.1'; inp.setAttribute('data-cond', 'pct');
      cFields.append(row(div('pp-lab', '幅度'), inp, div('pp-muted', '%')),
        div('pp-hint', `自条件单生效起的${t === 'trailing_sell' ? '最高' : '最低'}价反向走这么多即触发（5s 一轮采样）`));
    } else if (t === 'signal_buy') {
      const sel = mkSelect(SIGNALS); sel.setAttribute('data-cond', 'sig');
      cFields.append(row(div('pp-lab', '信号'), sel), div('pp-hint',
        '分钟 K 闭合判定（服务端信号库同源），命中即按市价买入；手工单当日已有成交则自动引擎让开。本卡不承诺必触发（触发依赖信号库可用）。'));
    } else if (t === 'breakeven_stop' || t === 'ma5_break') {
      const hint = div('pp-hint', ''); hint.setAttribute('data-cond', 'linehint');
      cFields.append(hint);
    } else {
      const inp = input('number', ''); inp.step = '0.01'; inp.setAttribute('data-cond', 'trig');
      cFields.append(
        row(div('pp-lab', '触发价'), inp, div('pp-muted', '元')),
        div('pp-hint', t === 'stop_loss' ? '必须低于现价' : '必须高于现价'),
        row(div('pp-lab', 'ATR 缓冲'), seg('cbuf', [['0', '无', true], ['0.3', '0.3×ATR', false]])),
        div('pp-hint', t === 'stop_loss'
          ? '不勾：到价就卖。勾 0.3×ATR：盘中需跌破止损线 0.3×ATR 才卖（防毛刺），14:55 后破线即卖'
          : '不勾：到价就卖。勾 0.3×ATR：需超过触发价 0.3×ATR 才卖'),
      );
    }
  };
  buildCondFields();
  return {
    inpCode, nameEcho, inpPrice, rowPrice, labPrice, priceUnit, inpQty, btnLock, chips, inpName,
    infoLine, btnSubmit, cCount, cBody, selCType, cHint, cFields, cQtyHint, inpCQty,
    selCValid, inpOco, buildCondFields,
  };
}

export function createModalController({ root, S, helpers }) {
  const { div, btn } = helpers;
  const closeModal = () => {
    if (!S.modal) return;
    document.removeEventListener('keydown', onModalKey, true);
    if (S.modal.parentNode) S.modal.parentNode.removeChild(S.modal);
    S.modal = null;
  };
  const onModalKey = (ev) => {
    if (!ev) return;
    if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); }
    else if (ev.key === 'Escape') { ev.preventDefault(); closeModal(); }
  };
  S.modalKey = onModalKey;
  const openModal = (opts) => {
    closeModal();
    const mask = div('pp-mask'); mask.setAttribute('data-mask', '1');
    const box = div('pp-modal');
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-label', opts.title);
    const hd = div('pp-modal-hd');
    hd.innerHTML = `<b>${esc(opts.title)}</b><span class="pp-badge paper">纸面</span>`;
    const body = div('pp-modal-body');
    body.innerHTML = '<table class="pp-tbl"><tbody>'
      + opts.rows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join('')
      + '</tbody></table>';
    const ft = div('pp-modal-ft');
    const btnCancel = btn('pp-btn', '取消', { 'data-modal-cancel': '1' });
    const btnOk = btn('pp-btn danger', opts.okText || '确认提交', { 'data-modal-ok': '1' });
    ft.append(btnCancel, btnOk);
    box.append(hd, body, div('pp-modal-note', opts.note || ''), ft);
    mask.append(box);
    root.append(mask);
    S.modal = mask;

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
      try {
        await opts.onConfirm();
      } finally {
        S.submitting = false;
        if (btnOk.isConnected) btnOk.disabled = false;
        if (btnCancel.isConnected) btnCancel.disabled = false;
        closeModal();
      }
    });
  };
  return { closeModal, onModalKey, openModal };
}

export function makeDomHelpers(wrap) {
  const div = (cls, text) => {
    const d = document.createElement('div');
    if (cls) d.className = cls;
    if (text != null) d.textContent = text;
    return d;
  };
  const btn = (cls, text, attrs) => {
    const b = document.createElement('button');
    b.type = 'button';
    if (cls) b.className = cls;
    b.textContent = text;
    if (attrs) Object.keys(attrs).forEach((k) => b.setAttribute(k, attrs[k]));
    return b;
  };
  const input = (type, value, cls) => {
    const i = document.createElement('input');
    i.type = type;
    if (cls) i.className = cls;
    i.value = value == null ? '' : String(value);
    return i;
  };
  const seg = (name, opts) => {
    const box = div('pp-seg');
    box.setAttribute('data-segbox', name);
    opts.forEach(([v, l, on]) => box.append(btn(on ? 'on' : '', l, { 'data-seg': v })));
    return box;
  };
  const segVal = (name) => {
    const box = wrap.querySelector(`[data-segbox="${name}"]`);
    const on = box && box.querySelector('button.on');
    return on ? on.getAttribute('data-seg') : null;
  };
  return { div, btn, input, seg, segVal };
}

export function bindPaperEvents({ wrap, S, els, fns }) {
  const { inpCode, inpPrice, inpQty, inpCQty, cBody, cFields, cHint, selCType, selCValid } = els;
  const {
    segVal, syncPriceRow, syncLock, render, load, showToast, setStatus,
    applyQuick, resolveName, openModal, orderSubmit, condSubmit, lineCondText,
    cancelOrder, cancelCond, runEvaluate, buildCondFields, getQtyLocked, setQtyLocked,
  } = fns;

  const arm = (b, idle, armTxt, action) => {
    if (b.getAttribute('data-arm') === '1') {
      b.setAttribute('data-arm', '0'); b.textContent = idle; b.className = 'pp-btn';
      action(); return;
    }
    b.setAttribute('data-arm', '1'); b.textContent = armTxt; b.className = 'pp-btn danger';
    if (S.armTimer) clearTimeout(S.armTimer);
    S.armTimer = setTimeout(() => {
      if (!b.isConnected) return;
      b.setAttribute('data-arm', '0'); b.textContent = idle; b.className = 'pp-btn';
    }, 4000);
  };

  wrap.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;

    const segBtn = t.closest('[data-seg]');
    if (segBtn) {
      const box = segBtn.closest('[data-segbox]') || segBtn.closest('.pp-seg');
      if (box) {
        Array.prototype.forEach.call(box.querySelectorAll('button'), (b) => b.classList.remove('on'));
        segBtn.classList.add('on');
        const name = box.getAttribute('data-segbox');
        if (name === 'otype') syncPriceRow();
        if (name === 'side') syncLock();
        if (name === 'cside' || name === 'cotype') render();
      }
      return;
    }
    if (t.closest('[data-refresh]')) { load(); return; }
    const ct = t.closest('[data-cond-toggle]');
    if (ct) {
      cBody.hidden = !cBody.hidden;
      ct.textContent = cBody.hidden ? '展开' : '收起';
      if (!cBody.hidden) render();
      return;
    }
    if (t.closest('[data-lock]')) {
      if (segVal('side') !== 'buy') { showToast('数量锁只对买入生效（卖出永远可改）'); return; }
      setQtyLocked(!getQtyLocked()); syncLock();
      showToast(getQtyLocked() ? '已锁定数量' : '已解锁，可修改');
      return;
    }
    const quick = t.closest('[data-qquick]');
    if (quick) { applyQuick(quick.getAttribute('data-qquick')); return; }

    if (t.closest('[data-submit-order]')) {
      const side = segVal('side') === 'buy' ? 'buy' : 'sell';
      const otype = segVal('otype') === 'limit' ? 'limit' : 'market';
      const code = String(inpCode.value || '').trim();
      const qty = Math.floor(toNum(inpQty.value) || 0), price = toNum(inpPrice.value);
      if (!code) { setStatus('请先填代码', true); return; }
      if (qty <= 0) { setStatus('数量要大于 0', true); return; }
      if (otype === 'limit' && !(price > 0)) { setStatus('限价单必须填写价格', true); return; }
      const nm = resolveName(code);
      openModal({
        title: '确认下单',
        rows: [
          ['代码', code + (nm ? `（${nm}）` : '')], ['方向', side === 'buy' ? '买入' : '卖出'],
          ['数量', num(qty, 0) + ' 股'],
          ['价格', otype === 'limit' ? `${num(price, 3)} 元（限价）` : '市价（不填价格）'],
        ],
        note: '请核对四要素；本单只进纸面账本，无实盘通道。确认需鼠标点击，Enter 不触发。',
        okText: side === 'buy' ? '确认买入（纸面）' : '确认卖出（纸面）',
        onConfirm: orderSubmit,
      });
      return;
    }

    if (t.closest('[data-submit-cond]')) {
      const code = String(inpCode.value || '').trim(), qty = Math.floor(toNum(inpCQty.value) || 0);
      if (!code) { setStatus('请先填代码', true); return; }
      if (qty <= 0) { setStatus('数量要大于 0', true); return; }
      const t2 = S.condType, qv = (k) => cFields.querySelector(`[data-cond="${k}"]`);
      let trigText;
      if (t2 === 'time_order') trigText = `${(qv('at') && qv('at').value) || '14:55'} ${segVal('cside') === 'sell' ? '卖出' : '买入'}`;
      else if (t2 === 'trailing_sell' || t2 === 'rebound_buy') trigText = num(qv('pct') && qv('pct').value, 1) + '%';
      else if (t2 === 'signal_buy') trigText = cn(SIGNAL_CN, (qv('sig') && qv('sig').value) || 'BREAKOUT');
      else if (t2 === 'breakeven_stop' || t2 === 'ma5_break') trigText = lineCondText();
      else trigText = num(qv('trig') && qv('trig').value, 3) + ' 元';
      const v = Number(selCValid.value || 0), nm = resolveName(code);
      openModal({
        title: '确认提交条件单',
        rows: [
          ['代码', code + (nm ? `（${nm}）` : '')], ['类型', cn(COND_LABEL, t2)],
          ['触发参数', trigText], ['数量', num(qty, 0) + ' 股'],
          ['委托', (segVal('cotype') || 'market') === 'limit' ? '限价' : '市价'],
          ['有效期', v ? `${v} 天（到期自动过期）` : '当日'],
        ],
        note: '条件单只在触发条件命中时才下单；本卡只做纸面。确认需鼠标点击，Enter 不触发。',
        okText: '确认提交（纸面）',
        onConfirm: condSubmit,
      });
      return;
    }

    const co = t.closest('[data-cancel-order]');
    if (co) { arm(co, '撤单', '确认撤单？', () => cancelOrder(co.getAttribute('data-cancel-order'))); return; }
    const cc = t.closest('[data-cancel-cond]');
    if (cc) { arm(cc, '撤单', '确认撤单？', () => cancelCond(cc.getAttribute('data-cancel-cond'))); return; }
    const ev2 = t.closest('[data-eval]');
    if (ev2) arm(ev2, '立即评估', '确认评估？', runEvaluate);
  });

  selCType.addEventListener('change', () => {
    S.condType = selCType.value || 'stop_loss';
    cHint.textContent = COND_HINT[S.condType] || '';
    buildCondFields();
    render();
  });
}
