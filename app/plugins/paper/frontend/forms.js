// 模拟交易卡片 · 表单构建与确认弹层（从 frontend.js 拆出）

import { esc, num, cn, toNum, COND_LABEL, COND_HINT, SIGNALS, SIGNAL_CN, QTY_QUICK, VALID_OPTS } from './sections.js';

export function buildPaperForms({ secForm, secCondForm, S, helpers }) {
  const { div, btn, input, seg } = helpers;
  // ------------------------------------------------------------ 下单表单（骨架只建一次）
  const fHd = div('pp-sec-hd');
  fHd.innerHTML = '<b>下单（受控确认）</b><span class="pp-sec-n">提交前必须过确认弹层 · Enter 不触发</span>';

  const rowCode = div('pp-row');
  const labCode = div('pp-lab', '代码');
  const inpCode = input('text', '', 'pp-w');
  inpCode.placeholder = '如 600519';
  const nameEcho = div('pp-muted', '');
  rowCode.append(labCode, inpCode, nameEcho);

  const rowSide = div('pp-row');
  const boxSide = seg('side', [['buy', '买入', true], ['sell', '卖出', false]], 'buy');
  rowSide.append(div('pp-lab', '方向'), boxSide);

  const rowType = div('pp-row');
  const boxOType = seg('otype', [['limit', '限价', true], ['market', '市价', false]], 'limit');
  rowType.append(div('pp-lab', '委托'), boxOType);

  const rowPrice = div('pp-row');
  const labPrice = div('pp-lab', '价格');
  const inpPrice = input('number', '', 'pp-w');
  inpPrice.step = '0.01';
  const priceUnit = div('pp-muted', '元（限价单必填）');
  rowPrice.append(labPrice, inpPrice, priceUnit);

  const rowQty = div('pp-row');
  const inpQty = input('number', '100', 'pp-w');
  inpQty.step = '100';
  const btnLock = btn('pp-btn', '数量锁：关', { 'data-lock': '1' });
  btnLock.title = '锁住数量，解锁才能改（旧版 ko_lock 同义）';
  const chips = div('pp-chips');
  chips.setAttribute('data-chips', '1');
  QTY_QUICK.forEach((q) => chips.append(btn('', q[1], { 'data-qquick': q[0] })));
  rowQty.append(div('pp-lab', '数量'), inpQty, div('pp-muted', '股'), btnLock, chips);

  const rowNote = div('pp-row');
  const inpName = input('text', '');
  inpName.placeholder = '名称备注（可选，默认自动回显）';
  rowNote.append(div('pp-lab', '名称'), inpName);

  const rowInfo = div('pp-row');
  const infoLine = div('pp-muted', '');
  rowInfo.append(infoLine);

  const rowSubmit = div('pp-row');
  const btnSubmit = btn('pp-btn submit', '确认下单', { 'data-submit-order': '1' });
  rowSubmit.append(btnSubmit);

  secForm.append(fHd, rowCode, rowSide, rowType, rowPrice, rowQty, rowNote, rowInfo, rowSubmit);

  // ------------------------------------------------------------ 条件单表单（可折叠）
  const cHd = div('pp-sec-hd');
  const cTitle = div('', '');
  cTitle.innerHTML = '<b>条件单（九类）</b>';
  const cCount = div('pp-sec-n', '');
  const btnEval = btn('pp-btn', '立即评估', { 'data-eval': '1' });
  const btnCToggle = btn('pp-btn', '展开', { 'data-cond-toggle': '1' });
  cHd.append(cTitle, cCount, btnEval, btnCToggle);
  const cBody = div('');
  cBody.hidden = true;

  const rowCType = div('pp-row');
  const selCType = document.createElement('select');
  Object.keys(COND_LABEL).forEach((k) => {
    const o = document.createElement('option');
    o.value = k;
    o.textContent = COND_LABEL[k];
    selCType.append(o);
  });
  selCType.value = 'stop_loss';
  rowCType.append(div('pp-lab', '类型'), selCType);

  const cHint = div('pp-hint', COND_HINT.stop_loss);
  const cFields = div('');          // 每类专属字段（随类型重建，输入只在类型切换时丢）
  const cQtyHint = div('pp-hint', '');

  const rowCQty = div('pp-row');
  const inpCQty = input('number', '100', 'pp-w');
  inpCQty.step = '100';
  rowCQty.append(div('pp-lab', '数量'), inpCQty, div('pp-muted', '股'));

  const rowCOType = div('pp-row');
  const boxCOType = seg('cotype', [['market', '市价', true], ['limit', '限价', false]], 'market');
  rowCOType.append(div('pp-lab', '委托'), boxCOType);

  const rowCValid = div('pp-row');
  const selCValid = document.createElement('select');
  VALID_OPTS.forEach((v) => {
    const o = document.createElement('option');
    o.value = v[0];
    o.textContent = v[1];
    selCValid.append(o);
  });
  selCValid.value = '3';
  rowCValid.append(div('pp-lab', '有效期'), selCValid);

  const rowCConf = div('pp-row');
  const boxCConf = seg('cconf', [['1', '1 次', true], ['2', '2 次', false], ['3', '3 次', false]], '1');
  const labOco = document.createElement('label');
  labOco.className = 'pp-muted';
  const inpOco = document.createElement('input');
  inpOco.type = 'checkbox';
  labOco.append(inpOco, document.createTextNode(' OCO 二选一'));
  rowCConf.append(div('pp-lab', '确认'), boxCConf, labOco);

  const rowCSubmit = div('pp-row');
  const btnCSubmit = btn('pp-btn submit', '提交条件单', { 'data-submit-cond': '1' });
  rowCSubmit.append(btnCSubmit);

  cBody.append(rowCType, cHint, cFields, rowCQty, cQtyHint, rowCOType, rowCValid, rowCConf, rowCSubmit);
  secCondForm.append(cHd, cBody);

  // 每类专属字段（旧 670-698：定时/回落反弹/信号/线类/普通）
  const buildCondFields = () => {
    const t = S.condType;
    const isTime = t === 'time_order';
    const isTrail = t === 'trailing_sell' || t === 'rebound_buy';
    const isLine = t === 'breakeven_stop' || t === 'ma5_break';
    const isSignal = t === 'signal_buy';
    cFields.innerHTML = '';
    if (isTime) {
      const r = div('pp-row');
      const inp = input('time', '14:55');
      inp.setAttribute('data-cond', 'at');
      r.append(div('pp-lab', '时间'), inp);
      const r2 = div('pp-row');
      r2.append(div('pp-lab', '方向'), seg('cside', [['buy', '买入', true], ['sell', '卖出', false]], 'buy'));
      cFields.append(r, r2);
    } else if (isTrail) {
      const r = div('pp-row');
      const inp = input('number', '1.5');
      inp.step = '0.1';
      inp.setAttribute('data-cond', 'pct');
      r.append(div('pp-lab', '幅度'), inp, div('pp-muted', '%'));
      const hint = div('pp-hint', '自条件单生效起的' + (t === 'trailing_sell' ? '最高' : '最低')
        + '价反向走这么多即触发（5s 一轮采样）');
      cFields.append(r, hint);
    } else if (isSignal) {
      const r = div('pp-row');
      const sel = document.createElement('select');
      SIGNALS.forEach((p) => {
        const o = document.createElement('option');
        o.value = p[0];
        o.textContent = p[1];
        sel.append(o);
      });
      sel.setAttribute('data-cond', 'sig');
      r.append(div('pp-lab', '信号'), sel);
      cFields.append(r, div('pp-hint',
        '分钟 K 闭合判定（服务端信号库同源），命中即按市价买入；手工单当日已有成交则自动引擎让开。'
        + '本卡不承诺必触发（触发依赖信号库可用）。'));
    } else if (isLine) {
      const hint = div('pp-hint', '');
      hint.setAttribute('data-cond', 'linehint');
      cFields.append(hint);
    } else {
      const r = div('pp-row');
      const inp = input('number', '');
      inp.step = '0.01';
      inp.setAttribute('data-cond', 'trig');
      r.append(div('pp-lab', '触发价'), inp, div('pp-muted', '元'));
      const hint = div('pp-hint', (t === 'stop_loss' ? '必须低于现价' : '必须高于现价'));
      const r2 = div('pp-row');
      r2.append(div('pp-lab', 'ATR 缓冲'),
        seg('cbuf', [['0', '无', true], ['0.3', '0.3×ATR', false]], '0'));
      const hint2 = div('pp-hint', (t === 'stop_loss'
        ? '不勾：到价就卖。勾 0.3×ATR：盘中需跌破止损线 0.3×ATR 才卖（防毛刺），14:55 后破线即卖'
        : '不勾：到价就卖。勾 0.3×ATR：需超过触发价 0.3×ATR 才卖'));
      cFields.append(r, hint, r2, hint2);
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
  // ------------------------------------------------------------ 模态确认弹层
  const closeModal = () => {
    if (S.modal) {
      document.removeEventListener('keydown', onModalKey, true);
      if (S.modal.parentNode) S.modal.parentNode.removeChild(S.modal);
      S.modal = null;
    }
  };
  // Enter 不触发确认（任务书 §4.2）：弹层开着时一律吞掉 Enter，必须鼠标点「确认」
  const onModalKey = (ev) => {
    if (!ev) return;
    if (ev.key === 'Enter') {
      ev.preventDefault();
      ev.stopPropagation();
    } else if (ev.key === 'Escape') {
      ev.preventDefault();
      closeModal();
    }
  };
  S.modalKey = onModalKey;
  const openModal = (opts) => {
    closeModal();
    const mask = div('pp-mask');
    mask.setAttribute('data-mask', '1');
    const box = div('pp-modal');
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-label', opts.title);
    const hd = div('pp-modal-hd');
    hd.innerHTML = '<b>' + esc(opts.title) + '</b><span class="pp-badge paper">纸面</span>';
    const body = div('pp-modal-body');
    body.innerHTML = '<table class="pp-tbl"><tbody>' + opts.rows.map((r) => (
      '<tr><th>' + esc(r[0]) + '</th><td>' + esc(r[1]) + '</td></tr>'
    )).join('') + '</tbody></table>';
    const note = div('pp-modal-note', opts.note || '');
    const ft = div('pp-modal-ft');
    const btnCancel = btn('pp-btn', '取消', { 'data-modal-cancel': '1' });
    const btnOk = btn('pp-btn danger', opts.okText || '确认提交', { 'data-modal-ok': '1' });
    ft.append(btnCancel, btnOk);
    box.append(hd, body, note, ft);
    mask.append(box);
    root.append(mask);
    S.modal = mask;

    btnCancel.addEventListener('click', () => { closeModal(); });
    mask.addEventListener('click', (ev) => { if (ev.target === mask) closeModal(); });
    mask.addEventListener('keydown', onModalKey, true);
    document.addEventListener('keydown', onModalKey, true);
    btnOk.addEventListener('click', async () => {
      if (S.submitting) return;                    // 防双击
      S.submitting = true;
      btnOk.disabled = true;
      btnCancel.disabled = true;
      btnOk.textContent = '提交中…';
      try {
        await opts.onConfirm();
      } finally {
        S.submitting = false;
        if (btnOk.isConnected) { btnOk.disabled = false; }
        if (btnCancel.isConnected) { btnCancel.disabled = false; }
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
    opts.forEach((o) => { box.append(btn(o[2] ? 'on' : '', o[1], { 'data-seg': o[0] })); });
    return box;
  };
  const segVal = (name) => {
    const box = wrap.querySelector('[data-segbox="' + name + '"]');
    if (!box) return null;
    const on = box.querySelector('button.on');
    return on ? on.getAttribute('data-seg') : null;
  };
  return { div, btn, input, seg, segVal };
}

export function bindPaperEvents(ctxArgs) {
  const {
    wrap, S, els, fns,
  } = ctxArgs;
  const { inpCode, inpPrice, inpQty, inpCQty, cBody, cFields, cHint, selCType, selCValid } = els;
  const {
    segVal, syncPriceRow, syncLock, render, load, showToast, setStatus,
    applyQuick, resolveName, openModal, orderSubmit, condSubmit, lineCondText,
    cancelOrder, cancelCond, runEvaluate, buildCondFields, getQtyLocked, setQtyLocked,
  } = fns;
  // ------------------------------------------------------------ 事件委托（按钮随数据重绘，监听挂稳定节点）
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
        if (name === 'side') { syncLock(); }
        if (name === 'cside' || name === 'cotype') render();
      }
      return;
    }

    if (t.closest('[data-refresh]')) { load(); return; }

    if (t.closest('[data-cond-toggle]')) {
      const b = t.closest('[data-cond-toggle]');
      cBody.hidden = !cBody.hidden;
      b.textContent = cBody.hidden ? '展开' : '收起';
      if (!cBody.hidden) render();
      return;
    }

    if (t.closest('[data-lock]')) {
      if (segVal('side') !== 'buy') { showToast('数量锁只对买入生效（卖出永远可改）'); return; }
      setQtyLocked(!getQtyLocked());
      syncLock();
      showToast(getQtyLocked() ? '已锁定数量' : '已解锁，可修改');
      return;
    }

    const quick = t.closest('[data-qquick]');
    if (quick) { applyQuick(quick.getAttribute('data-qquick')); return; }

    // 下单：先过确认弹层（Enter 不触发）
    if (t.closest('[data-submit-order]')) {
      const side = segVal('side') === 'buy' ? 'buy' : 'sell';
      const otype = segVal('otype') === 'limit' ? 'limit' : 'market';
      const code = String(inpCode.value || '').trim();
      const qty = Math.floor(toNum(inpQty.value) || 0);
      const price = toNum(inpPrice.value);
      if (!code) { setStatus('请先填代码', true); return; }
      if (qty <= 0) { setStatus('数量要大于 0', true); return; }
      if (otype === 'limit' && !(price > 0)) { setStatus('限价单必须填写价格', true); return; }
      const nm = resolveName(code);
      openModal({
        title: '确认下单',
        rows: [
          ['代码', code + (nm ? '（' + nm + '）' : '')],
          ['方向', side === 'buy' ? '买入' : '卖出'],
          ['数量', num(qty, 0) + ' 股'],
          ['价格', otype === 'limit' ? (num(price, 3) + ' 元（限价）') : '市价（不填价格）'],
        ],
        note: '请核对四要素；本单只进纸面账本，无实盘通道。确认需鼠标点击，Enter 不触发。',
        okText: side === 'buy' ? '确认买入（纸面）' : '确认卖出（纸面）',
        onConfirm: orderSubmit,
      });
      return;
    }

    // 加条件单：同一模态弹层
    if (t.closest('[data-submit-cond]')) {
      const code = String(inpCode.value || '').trim();
      const qty = Math.floor(toNum(inpCQty.value) || 0);
      if (!code) { setStatus('请先填代码', true); return; }
      if (qty <= 0) { setStatus('数量要大于 0', true); return; }
      const t2 = S.condType;
      const trigEl = cFields.querySelector('[data-cond="trig"]');
      const pctEl = cFields.querySelector('[data-cond="pct"]');
      const atEl = cFields.querySelector('[data-cond="at"]');
      const sigEl = cFields.querySelector('[data-cond="sig"]');
      let trigText;
      if (t2 === 'time_order') trigText = ((atEl && atEl.value) || '14:55') + ' ' + ((segVal('cside') === 'sell') ? '卖出' : '买入');
      else if (t2 === 'trailing_sell' || t2 === 'rebound_buy') trigText = num(pctEl && pctEl.value, 1) + '%';
      else if (t2 === 'signal_buy') trigText = cn(SIGNAL_CN, (sigEl && sigEl.value) || 'BREAKOUT');
      else if (t2 === 'breakeven_stop' || t2 === 'ma5_break') trigText = lineCondText();
      else trigText = num(trigEl && trigEl.value, 3) + ' 元';
      const otype = segVal('cotype') || 'market';
      openModal({
        title: '确认提交条件单',
        rows: [
          ['代码', code + (resolveName(code) ? '（' + resolveName(code) + '）' : '')],
          ['类型', cn(COND_LABEL, t2)],
          ['触发参数', trigText],
          ['数量', num(qty, 0) + ' 股'],
          ['委托', otype === 'limit' ? '限价' : '市价'],
          ['有效期', (function () {
            const v = Number(selCValid.value || 0);
            if (!v) return '当日';
            return v + ' 天（到期自动过期）';
          })()],
        ],
        note: '条件单只在触发条件命中时才下单；本卡只做纸面。确认需鼠标点击，Enter 不触发。',
        okText: '确认提交（纸面）',
        onConfirm: condSubmit,
      });
      return;
    }

    // 撤单 / 立即评估：行内二次点击（第一次点亮「确认…」，4 秒内第二次才 POST）
    const arm = (b, label, action) => {
      if (b.getAttribute('data-arm') === '1') {
        b.setAttribute('data-arm', '0');
        b.textContent = label.idle;
        b.className = label.cls;
        action();
        return;
      }
      b.setAttribute('data-arm', '1');
      b.textContent = label.arm;
      b.className = 'pp-btn danger';
      if (S.armTimer) clearTimeout(S.armTimer);
      S.armTimer = setTimeout(() => {
        if (!b.isConnected) return;
        b.setAttribute('data-arm', '0');
        b.textContent = label.idle;
        b.className = label.cls;
      }, 4000);
    };

    const co = t.closest('[data-cancel-order]');
    if (co) {
      const oid = co.getAttribute('data-cancel-order');
      arm(co, { idle: '撤单', arm: '确认撤单？', cls: 'pp-btn' }, () => { cancelOrder(oid); });
      return;
    }
    const cc = t.closest('[data-cancel-cond]');
    if (cc) {
      const cid = cc.getAttribute('data-cancel-cond');
      arm(cc, { idle: '撤单', arm: '确认撤单？', cls: 'pp-btn' }, () => { cancelCond(cid); });
      return;
    }
    const ev2 = t.closest('[data-eval]');
    if (ev2) {
      arm(ev2, { idle: '立即评估', arm: '确认评估？', cls: 'pp-btn' }, () => { runEvaluate(); });
    }
  });

  // 条件单类型切换：重建专属字段（旧 665-698 的显隐逻辑）
  selCType.addEventListener('change', () => {
    S.condType = selCType.value || 'stop_loss';
    cHint.textContent = COND_HINT[S.condType] || '';
    buildCondFields();
    render();
  });
}
