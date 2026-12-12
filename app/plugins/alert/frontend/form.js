// 预警卡片 · 音频提醒、滑出式玻璃表单抽屉与卡片拖拽/右键交互（import 期零 DOM 副作用）。

import { btn, div, el } from './utils.js';

let ac = null; // AudioContext（首次开启声音开关时解锁）

export function unlockAudio() {
  try {
    if (typeof window === 'undefined') return false;
    if (!ac) {
      const C = window.AudioContext || window.webkitAudioContext;
      if (!C) return false;
      ac = new C();
    }
    if (ac.state === 'suspended') ac.resume();
    return true;
  } catch (e) {
    return false;
  }
}

export function beep() {
  if (!ac || ac.state !== 'running') return;
  try {
    const o = ac.createOscillator();
    const g = ac.createGain();
    o.type = 'sine';
    o.frequency.value = 880;
    g.gain.setValueAtTime(0.0001, ac.currentTime);
    g.gain.exponentialRampToValueAtTime(0.18, ac.currentTime + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, ac.currentTime + 0.28);
    o.connect(g);
    g.connect(ac.destination);
    o.start();
    o.stop(ac.currentTime + 0.3);
  } catch (e) {
    /* 声音失败不影响页面 */
  }
}

const FALLBACK_TYPES = [
  { code: 'PRICE_BELOW', name: '跌破价' },
  { code: 'PRICE_ABOVE', name: '突破价' },
  { code: 'CHANGE_PCT', name: '涨跌幅' },
  { code: 'REVERSE_T_DEVIATION', name: '反T偏离' },
  { code: 'LINE_BELOW', name: '跌破黄白线' },
  { code: 'MA_BELOW', name: '跌破均线' },
  { code: 'MA_ABOVE', name: '站上均线' },
  { code: 'PULLBACK_MA', name: '回踩均线不破' },
  { code: 'PULLBACK_KEYK', name: '回踩关键K不破' },
  { code: 'PRICE_TOUCH_HOLD', name: '回踩价不破' },
  { code: 'LINE_TOUCH_HOLD', name: '回踩线不破' },
  { code: 'INDEX_PCT_BELOW', name: '指数跌幅' },
  { code: 'INDEX_PRICE_BELOW', name: '指数破位' },
  { code: 'AMV_LEVEL_BELOW', name: 'AMV 绝对值' },
  { code: 'AMV_MA_GAP_BELOW', name: 'AMV 离均线' },
  { code: 'BREADTH_UP_BELOW', name: '市场广度' },
];

export const TTL_PRESETS = [
  [7, '7天'],
  [15, '15天'],
  [30, '30天'],
  [60, '60天'],
  [90, '90天'],
  [null, '长期'],
];

export function defaultFormState() {
  return {
    type: 'PRICE_BELOW',
    code: '',
    name: '',
    value: '',
    line: 'white',
    ma: 'ma5',
    dir: 'down',
    target: 'auto',
    window: '09:35-14:55',
    source: 'session',
    note: '',
    ttl_days: null,
  };
}

export function formStateFromPlan(plan) {
  const p = plan || {};
  const t = String(p.kind || 'PRICE_BELOW');
  const isNoVal = t === 'LINE_BELOW' || t === 'MA_BELOW' || t === 'MA_ABOVE'
    || t === 'PULLBACK_MA' || t === 'PULLBACK_KEYK' || t === 'LINE_TOUCH_HOLD';
  const lineRaw = String(p.line || '');
  const ma = (lineRaw === 'ma5' || lineRaw === 'ma10' || lineRaw === 'ma20' || lineRaw === 'ma60')
    ? lineRaw : 'ma5';
  const line = lineRaw === 'yellow' ? 'yellow' : 'white';
  const dir = (p.op === '>=' || p.op === '>') ? 'up' : 'down';
  const target = (p.spec && p.spec.target) ? String(p.spec.target) : 'auto';
  return {
    type: t,
    code: p.code || '',
    name: (p.name && p.name !== p.code) ? p.name : '',
    value: isNoVal || p.value == null ? '' : String(p.value),
    line,
    ma,
    dir,
    target,
    window: p.window || '09:35-14:55',
    source: p.source || 'session',
    note: p.note || '',
    ttl_days: (p.ttl_days !== null && p.ttl_days !== undefined && p.ttl_days !== '') ? Number(p.ttl_days) : null,
  };
}

export function buildWritePayload(form) {
  const f = form || {};
  const t = String(f.type || 'PRICE_BELOW');
  const rawTtl = f.ttl_days;
  const ttlNum = (rawTtl === '' || rawTtl === null || rawTtl === undefined) ? null : Number(rawTtl);
  return {
    action: 'add',
    type: t,
    code: String(f.code || '').trim(),
    name: String(f.name || '').trim(),
    line: f.line || 'white',
    ma: f.ma || 'ma5',
    dir: f.dir || 'down',
    target: f.target || 'auto',
    window: String(f.window || '').trim() || '09:35-14:55',
    source: f.source || 'session',
    note: String(f.note || '').trim(),
    value: (f.value === '' || f.value === null || f.value === undefined) ? null : Number(f.value),
    ttl_days: Number.isFinite(ttlNum) && ttlNum > 0 ? Math.round(ttlNum) : null,
    dynamic: t === 'LINE_BELOW' || t === 'MA_BELOW' || t === 'MA_ABOVE',
  };
}

export async function submitAlertForm({ st, post }) {
  const body = buildWritePayload(st.form);
  const editingId = st.editingDpId || '';
  const editingPlan = st.editingPlan || null;

  const r = await post(body);
  if (!r || !r.ok) {
    throw new Error((r && r.error) || '写入失败');
  }

  if (!editingId) {
    const warnTxt = (r.warnings || []).length ? '（' + r.warnings.join('；') + '）' : '';
    return {
      ok: true,
      dpId: r.dp_id || '',
      msg: r.duplicate ? '这条已经存在，没有重复加' : ('已加入：' + (r.dp_id || '') + warnTxt),
    };
  }

  if (!r.duplicate) {
    if (editingId !== r.dp_id) {
      await post({ action: 'remove', dp_id: editingId }).catch(() => null);
    }
    const warnTxt = (r.warnings || []).length ? '（' + r.warnings.join('；') + '）' : '';
    return { ok: true, dpId: r.dp_id || '', msg: '已更新预警：' + (r.dp_id || '') + warnTxt };
  }

  if (r.dp_id && r.dp_id !== editingId) {
    throw new Error('目标条件 ' + r.dp_id + ' 已存在，未覆盖原预警');
  }

  const rem = await post({ action: 'remove', dp_id: editingId });
  if (!rem || !rem.ok) {
    throw new Error((rem && rem.error) || '更新原预警失败');
  }
  const r2 = await post(body);
  if (!r2 || !r2.ok) {
    if (editingPlan) {
      await post(buildWritePayload(formStateFromPlan(editingPlan))).catch(() => null);
    }
    throw new Error((r2 && r2.error) || '保存修改失败');
  }
  const warnTxt = (r2.warnings || []).length ? '（' + r2.warnings.join('；') + '）' : '';
  return { ok: true, dpId: r2.dp_id || editingId, msg: '已更新预警：' + (r2.dp_id || editingId) + warnTxt };
}

function typeHintText(t) {
  if (t && (t.indexOf('INDEX_') === 0 || t.indexOf('AMV_') === 0 || t === 'BREADTH_UP_BELOW')) {
    return '系统级 L1 规则 · 命中后走决策点唤醒通道；代码留空默认 880008.SH。';
  }
  if (t === 'LINE_BELOW' || t === 'MA_BELOW' || t === 'MA_ABOVE') {
    return '动态防线 · 阈值随每日均线/黄白线自动跟随，不写死静态价。';
  }
  if (t === 'PULLBACK_MA' || t === 'PULLBACK_KEYK' || t === 'PRICE_TOUCH_HOLD' || t === 'LINE_TOUCH_HOLD') {
    return '回踩守住判定 · 盘中触及防线容差且收盘/现价守住时触发。';
  }
  if (t === 'REVERSE_T_DEVIATION') {
    return '反T偏离提醒 · 监测日内涨幅显著偏离均价，命中即发出通知。';
  }
  return '个股 L2 提醒 · 纯预警通知规则，命中按所选通道推送。';
}

export function renderFormDrawerContent(S, { st, onTypeChange }) {
  const types = (S && S.enums && Array.isArray(S.enums.types) && S.enums.types.length)
    ? S.enums.types : FALLBACK_TYPES;
  const t = st.form.type;
  const isLine = t === 'LINE_BELOW' || t === 'LINE_TOUCH_HOLD';
  const isMa = t === 'MA_BELOW' || t === 'MA_ABOVE';
  const isPull = t === 'PULLBACK_MA' || t === 'PULLBACK_KEYK';
  const isPct = t === 'CHANGE_PCT';
  const isRevT = t === 'REVERSE_T_DEVIATION';
  const isL1 = (t || '').indexOf('INDEX_') === 0 || (t || '').indexOf('AMV_') === 0 || t === 'BREADTH_UP_BELOW';
  const needValue = !isPull && !isLine && !isMa;
  const isEdit = Boolean(st.editingDpId);

  const frag = document.createDocumentFragment();

  const hd = div('al-drawer-hd');
  const titleBox = div('al-drawer-titles');
  titleBox.append(el('div', 'al-drawer-ttl', isEdit ? '编辑预警条件' : '新建预警条件'));
  titleBox.append(el('div', 'al-drawer-sub', isEdit ? ('修改 ' + st.editingDpId) : '纯预警提醒规则 · 命中即时通知'));
  const xBtn = document.createElement('button');
  xBtn.type = 'button';
  xBtn.className = 'al-drawer-x';
  xBtn.textContent = '×';
  xBtn.dataset.act = 'form-close';
  xBtn.setAttribute('aria-label', '关闭抽屉');
  hd.append(titleBox, xBtn);
  frag.append(hd);

  const body = div('al-drawer-body');
  const formBox = div('al-form');

  const sel = document.createElement('select');
  sel.name = 'type';
  types.forEach((x) => {
    const o = document.createElement('option');
    o.value = x.code;
    o.textContent = x.name + '（' + x.code + '）';
    if (x.code === t) o.selected = true;
    sel.append(o);
  });
  sel.onchange = () => {
    st.form.type = sel.value;
    if (sel.value === 'REVERSE_T_DEVIATION') {
      if (!st.form.value) st.form.value = '5';
      if (!st.form.window || st.form.window === '09:35-14:55') st.form.window = '09:40-14:40';
    }
    if (typeof onTypeChange === 'function') onTypeChange();
  };
  const fType = div('al-f al-f-full');
  fType.append(el('span', 'al-fl', '条件类型'), sel);
  formBox.append(fType);

  formBox.append(div('al-form-hint al-f-full', typeHintText(t)));

  const mk = (label, key, attrs, full) => {
    const box = div('al-f' + (full ? ' al-f-full' : ''));
    const inp = document.createElement('input');
    inp.name = key;
    Object.entries(attrs || {}).forEach(([k, v]) => { inp[k] = v; });
    inp.value = st.form[key] == null ? '' : st.form[key];
    inp.oninput = () => { st.form[key] = inp.value; };
    box.append(el('span', 'al-fl', label), inp);
    return box;
  };
  const mkSel = (label, key, opts) => {
    const box = div('al-f');
    const s = document.createElement('select');
    s.name = key;
    opts.forEach(([v, n]) => {
      const o = document.createElement('option');
      o.value = v;
      o.textContent = n;
      if (String(st.form[key]) === String(v)) o.selected = true;
      s.append(o);
    });
    s.onchange = () => { st.form[key] = s.value; };
    box.append(el('span', 'al-fl', label), s);
    return box;
  };

  formBox.append(mk('标的代码', 'code', { placeholder: isL1 ? '留空=880008.SH' : '600000.SH' }));
  formBox.append(mk('标的名称', 'name', { placeholder: '可留空自动补全' }));
  if (needValue) {
    const valLbl = isRevT ? '偏离%（默认 5）' : (isPct ? '涨跌幅%（正数）' : '防线/触发阈值');
    formBox.append(mk(valLbl, 'value', {
      placeholder: (isPct || isRevT) ? '5' : '例如 12.50',
      type: 'number',
      step: '0.001',
    }));
  }
  if (isLine) formBox.append(mkSel('参考线', 'line', [['white', '白线'], ['yellow', '黄线']]));
  if (isMa) formBox.append(mkSel('均线周期', 'ma', [['ma5', '5日线'], ['ma10', '10日线'], ['ma20', '20日线'], ['ma60', '60日线']]));
  if (isPct) formBox.append(mkSel('涨跌方向', 'dir', [['down', '跌'], ['up', '涨']]));
  if (isPull) {
    formBox.append(mkSel('回踩档位', 'target', t === 'PULLBACK_MA'
      ? [['auto', '自动（白/黄）'], ['white', '白线'], ['yellow', '黄线']]
      : [['auto', '自动（上/下沿）'], ['upper', '动能K上沿'], ['lower', '动能K下沿']]));
  }
  formBox.append(mk('监控时间窗', 'window', { placeholder: '09:35-14:55' }));

  const ttlField = div('al-f al-f-full');
  ttlField.append(el('span', 'al-fl', '有效期（快捷选择）'));
  const ttlChips = div('al-ttl-chips');
  const curTtl = (st.form.ttl_days === '' || st.form.ttl_days === undefined) ? null : (st.form.ttl_days === null ? null : Number(st.form.ttl_days));
  TTL_PRESETS.forEach(([days, label]) => {
    const chip = document.createElement('button');
    chip.type = 'button';
    const isAct = (days === null && curTtl === null) || (days !== null && curTtl === days);
    chip.className = 'al-ttl-chip' + (isAct ? ' is-active' : '');
    chip.textContent = label;
    chip.dataset.ttl = days === null ? '' : String(days);
    chip.setAttribute('aria-pressed', isAct ? 'true' : 'false');
    chip.onclick = (ev) => {
      if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
      st.form.ttl_days = days;
      [...ttlChips.children].forEach((c) => {
        const match = (days === null && c.dataset.ttl === '') || (days !== null && c.dataset.ttl === String(days));
        c.classList.toggle('is-active', match);
        c.setAttribute('aria-pressed', match ? 'true' : 'false');
      });
    };
    ttlChips.append(chip);
  });
  ttlField.append(ttlChips);
  formBox.append(ttlField);

  formBox.append(mk('备注（可选）', 'note', { placeholder: '例如：跌破前低观察位' }, true));

  body.append(formBox);
  const msgTxt = st.formMsg || (st.msgErr ? st.msg : '');
  if (msgTxt) {
    body.append(div('al-msg' + ((st.formErr || st.msgErr) ? ' err' : ''), msgTxt));
  }
  frag.append(body);

  const ft = div('al-drawer-ft');
  const ftLeft = div('al-drawer-ft-ops');
  ftLeft.append(btn(isEdit ? '保存修改' : '加入预警', 'pri', 'add'));
  ftLeft.append(btn('取消', '', 'form-close'));
  ft.append(ftLeft);
  if (isEdit) {
    ft.append(btn('删除此条', 'danger', 'remove', { dp: st.editingDpId }));
  }
  frag.append(ft);
  return frag;
}

export function createCardInteractions({ st, post, render, load, div: mkDiv, openAddFor }) {
  let menuEl = null;
  let menuOff = null;

  function closeCardMenu() {
    if (menuEl) {
      try { menuEl.remove(); } catch (e) { /* ignore */ }
      menuEl = null;
    }
    if (menuOff) {
      document.removeEventListener('click', menuOff, true);
      menuOff = null;
    }
  }

  function openKlineFor(code, name) {
    const probe = document.createElement('span');
    probe.setAttribute('data-open-kline', code);
    probe.setAttribute('data-open-name', name || '');
    probe.style.display = 'none';
    document.body.appendChild(probe);
    try { probe.click(); } finally { probe.remove(); }
  }

  function openCardMenu(x, y, g) {
    closeCardMenu();
    const m = mkDiv('al-menu');
    const W = window.innerWidth || 1200;
    const H = window.innerHeight || 800;
    m.style.left = Math.max(4, Math.min(x, W - 180)) + 'px';
    m.style.top = Math.max(4, Math.min(y, H - 200)) + 'px';
    const item = (label, fn, danger) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'al-mi' + (danger ? ' danger' : '');
      b.textContent = label;
      b.onclick = (ev) => {
        ev.stopPropagation();
        closeCardMenu();
        fn();
      };
      m.append(b);
    };
    if (g.code) item('打开 K 线', () => openKlineFor(g.code, g.name));
    if ((g.plans || []).length > 3) {
      item(st.open[g.key] ? '收起多余明细' : '展开全部明细', () => {
        st.open[g.key] = !st.open[g.key];
        render();
      });
    }
    if (g.code && typeof openAddFor === 'function') {
      item('给这只票加预警', () => openAddFor(g.code, g.name || ''));
    }
    item(g.frozen ? '恢复这张卡' : '静默这张卡', async () => {
      try {
        const r = await post({
          action: 'toggle_group',
          code: g.code || '',
          exit: g.exit || '',
          enabled: g.frozen,
        });
        if (!r.ok) throw new Error(r.error || '写入失败');
        await load(true);
      } catch (e) {
        st.msg = '静默切换失败：' + (e.message || e);
        st.msgErr = true;
        render();
      }
    });
    item('恢复默认排序', async () => {
      try {
        const r = await post({ action: 'reorder_cards', order: [] });
        if (!r.ok) throw new Error(r.error || '写入失败');
        await load(true);
      } catch (e) {
        st.msg = '重置排序失败：' + (e.message || e);
        st.msgErr = true;
        render();
      }
    });
    document.body.appendChild(m);
    menuEl = m;
    menuOff = (ev) => { if (!m.contains(ev.target)) closeCardMenu(); };
    setTimeout(() => { if (menuEl === m) document.addEventListener('click', menuOff, true); }, 0);
  }

  const DRAG_HOLD_MS = 280;
  let press = null;

  function startPress(ev, key, cardNode) {
    if (ev.button !== undefined && ev.button !== 0) return;
    const t = ev.target;
    if (t && t.closest && t.closest('button, a, input, select, textarea, label, [data-open-kline]')) return;
    if (press) return;
    const p = {
      key,
      el: cardNode,
      x: ev.clientX,
      y: ev.clientY,
      active: false,
      ghost: null,
      target: null,
      lastEl: null,
      timer: null,
    };
    press = p;
    p.timer = setTimeout(() => beginDrag(p), DRAG_HOLD_MS);
    const onMove = (e) => {
      if (press !== p) return;
      if (!p.active && (Math.abs(e.clientX - p.x) > 8 || Math.abs(e.clientY - p.y) > 8)) {
        cancelPress(p);
        return;
      }
      if (p.active) moveGhost(p, e);
    };
    const onUp = () => endPress(p);
    p.off = () => {
      document.removeEventListener('pointermove', onMove, true);
      document.removeEventListener('pointerup', onUp, true);
      document.removeEventListener('pointercancel', onUp, true);
    };
    document.addEventListener('pointermove', onMove, true);
    document.addEventListener('pointerup', onUp, true);
    document.addEventListener('pointercancel', onUp, true);
  }

  function cancelPress(p) {
    clearTimeout(p.timer);
    if (p.off) p.off();
    p.el.className = String(p.el.className).replace(' pressing', '');
    if (press === p) press = null;
  }

  function beginDrag(p) {
    if (press !== p) return;
    p.active = true;
    p.el.className = String(p.el.className) + ' pressing';
    const r = p.el.getBoundingClientRect();
    const ghost = p.el.cloneNode(true);
    ghost.className = 'wc card wc-ghost';
    ghost.style.width = r.width + 'px';
    ghost.style.left = r.left + 'px';
    ghost.style.top = r.top + 'px';
    document.body.appendChild(ghost);
    p.ghost = ghost;
    p.offx = p.x - r.left;
    p.offy = p.y - r.top;
    document.body.style.userSelect = 'none';
  }

  function moveGhost(p, e) {
    if (!p.ghost) return;
    p.ghost.style.left = (e.clientX - p.offx) + 'px';
    p.ghost.style.top = (e.clientY - p.offy) + 'px';
    const under = document.elementFromPoint ? document.elementFromPoint(e.clientX, e.clientY) : null;
    const cardEl = under && under.closest ? under.closest('.wc[data-key]') : null;
    const key = cardEl ? cardEl.getAttribute('data-key') : null;
    if (p.target !== key) {
      if (p.lastEl) p.lastEl.className = String(p.lastEl.className).replace(' drop', '');
      p.target = key;
      p.lastEl = cardEl;
      if (cardEl) cardEl.className = String(cardEl.className) + ' drop';
    }
  }

  function endPress(p) {
    if (press !== p) return;
    clearTimeout(p.timer);
    if (p.off) p.off();
    if (p.ghost) {
      try { p.ghost.remove(); } catch (e) { /* ignore */ }
      document.body.style.userSelect = '';
    }
    if (p.lastEl) p.lastEl.className = String(p.lastEl.className).replace(' drop', '');
    p.el.className = String(p.el.className).replace(' pressing', '');
    const active = p.active;
    const target = p.target;
    const fromKey = p.key;
    press = null;
    if (!active) return;
    document.addEventListener('click', (ev) => {
      ev.stopPropagation();
      ev.preventDefault();
    }, { capture: true, once: true });
    if (target && target !== fromKey) reorderCards(fromKey, target);
  }

  function reorderCards(dragKey, targetKey) {
    const groups = (st.data.groups || []).slice();
    const from = groups.findIndex((x) => x.key === dragKey);
    if (from < 0 || groups.findIndex((x) => x.key === targetKey) < 0) return;
    const moved = groups.splice(from, 1)[0];
    const to = groups.findIndex((x) => x.key === targetKey);
    groups.splice(Math.max(0, to), 0, moved);
    st.data.groups = groups;
    render();
    post({ action: 'reorder_cards', order: groups.map((x) => x.key) })
      .then((r) => {
        if (!r || !r.ok) throw new Error((r && r.error) || '保存排序失败');
      })
      .catch((e) => {
        st.msg = '排序没存上：' + (e.message || e);
        st.msgErr = true;
        load(true);
      });
  }

  return { closeCardMenu, openCardMenu, startPress };
}
