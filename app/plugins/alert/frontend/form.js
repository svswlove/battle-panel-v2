// 预警卡片 · 音频提醒、滑出式玻璃表单抽屉与卡片拖拽/右键交互（import 期零 DOM 副作用）。

import { btn, div, el } from './utils.js';

let ac = null;

export function unlockAudio() {
  try {
    if (typeof window === 'undefined') return false;
    const C = !ac && (window.AudioContext || window.webkitAudioContext);
    if (!ac) { if (!C) return false; ac = new C(); }
    if (ac.state === 'suspended') ac.resume();
    return true;
  } catch (e) { return false; }
}

export function beep() {
  if (!ac || ac.state !== 'running') return;
  try {
    const o = ac.createOscillator(), g = ac.createGain();
    o.type = 'sine'; o.frequency.value = 880;
    g.gain.setValueAtTime(0.0001, ac.currentTime);
    g.gain.exponentialRampToValueAtTime(0.18, ac.currentTime + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, ac.currentTime + 0.28);
    o.connect(g); g.connect(ac.destination); o.start(); o.stop(ac.currentTime + 0.3);
  } catch (e) { /* 声音失败不影响页面 */ }
}

const FALLBACK_TYPES = [
  ['PRICE_BELOW', '跌破价'], ['PRICE_ABOVE', '突破价'], ['CHANGE_PCT', '涨跌幅'], ['REVERSE_T_DEVIATION', '反T偏离'],
  ['LINE_BELOW', '跌破黄白线'], ['MA_BELOW', '跌破均线'], ['MA_ABOVE', '站上均线'], ['PULLBACK_MA', '回踩均线不破'],
  ['PULLBACK_KEYK', '回踩关键K不破'], ['PRICE_TOUCH_HOLD', '回踩价不破'], ['LINE_TOUCH_HOLD', '回踩线不破'],
  ['INDEX_PCT_BELOW', '指数跌幅'], ['INDEX_PRICE_BELOW', '指数破位'], ['AMV_LEVEL_BELOW', 'AMV 绝对值'],
  ['AMV_MA_GAP_BELOW', 'AMV 离均线'], ['BREADTH_UP_BELOW', '市场广度'],
].map(([code, name]) => ({ code, name }));

export const TTL_PRESETS = [[7, '7天'], [15, '15天'], [30, '30天'], [60, '60天'], [90, '90天'], [null, '长期']];

const NO_VAL_TYPES = new Set(['LINE_BELOW', 'MA_BELOW', 'MA_ABOVE', 'PULLBACK_MA', 'PULLBACK_KEYK', 'LINE_TOUCH_HOLD']);
const DYN_TYPES = new Set(['LINE_BELOW', 'MA_BELOW', 'MA_ABOVE']);
const MA_SET = new Set(['ma5', 'ma10', 'ma20', 'ma60']);
const isL1Type = (t) => Boolean(t && (t.startsWith('INDEX_') || t.startsWith('AMV_') || t === 'BREADTH_UP_BELOW'));

export const defaultFormState = () => ({
  type: 'PRICE_BELOW', code: '', name: '', value: '', line: 'white', ma: 'ma5',
  dir: 'down', target: 'auto', window: '09:35-14:55', source: 'session', note: '', ttl_days: null,
});

export function formStateFromPlan(plan) {
  const p = plan || {}, t = String(p.kind || 'PRICE_BELOW'), lr = String(p.line || '');
  return {
    type: t, code: p.code || '', name: (p.name && p.name !== p.code) ? p.name : '',
    value: NO_VAL_TYPES.has(t) || p.value == null ? '' : String(p.value),
    line: lr === 'yellow' ? 'yellow' : 'white', ma: MA_SET.has(lr) ? lr : 'ma5',
    dir: (p.op === '>=' || p.op === '>') ? 'up' : 'down',
    target: (p.spec && p.spec.target) ? String(p.spec.target) : 'auto',
    window: p.window || '09:35-14:55', source: p.source || 'session', note: p.note || '',
    ttl_days: (p.ttl_days !== null && p.ttl_days !== undefined && p.ttl_days !== '') ? Number(p.ttl_days) : null,
  };
}

export function buildWritePayload(form) {
  const f = form || {}, t = String(f.type || 'PRICE_BELOW');
  const ttlNum = (f.ttl_days === '' || f.ttl_days == null) ? null : Number(f.ttl_days);
  return {
    action: 'add', type: t, code: String(f.code || '').trim(), name: String(f.name || '').trim(),
    line: f.line || 'white', ma: f.ma || 'ma5', dir: f.dir || 'down', target: f.target || 'auto',
    window: String(f.window || '').trim() || '09:35-14:55', source: f.source || 'session', note: String(f.note || '').trim(),
    value: (f.value === '' || f.value == null) ? null : Number(f.value),
    ttl_days: Number.isFinite(ttlNum) && ttlNum > 0 ? Math.round(ttlNum) : null, dynamic: DYN_TYPES.has(t),
  };
}

const warnTail = (r) => ((r && r.warnings && r.warnings.length) ? `（${r.warnings.join('；')}）` : '');

export async function submitAlertForm({ st, post }) {
  const body = buildWritePayload(st.form), editingId = st.editingDpId || '', editingPlan = st.editingPlan || null;
  const r = await post(body);
  if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
  if (!editingId) return { ok: true, dpId: r.dp_id || '', msg: r.duplicate ? '这条已经存在，没有重复加' : `已加入：${r.dp_id || ''}${warnTail(r)}` };
  if (!r.duplicate) {
    if (editingId !== r.dp_id) await post({ action: 'remove', dp_id: editingId }).catch(() => null);
    return { ok: true, dpId: r.dp_id || '', msg: `已更新预警：${r.dp_id || ''}${warnTail(r)}` };
  }
  if (r.dp_id && r.dp_id !== editingId) throw new Error(`目标条件 ${r.dp_id} 已存在，未覆盖原预警`);
  const rem = await post({ action: 'remove', dp_id: editingId });
  if (!rem || !rem.ok) throw new Error((rem && rem.error) || '更新原预警失败');
  const r2 = await post(body);
  if (!r2 || !r2.ok) {
    if (editingPlan) await post(buildWritePayload(formStateFromPlan(editingPlan))).catch(() => null);
    throw new Error((r2 && r2.error) || '保存修改失败');
  }
  return { ok: true, dpId: r2.dp_id || editingId, msg: `已更新预警：${r2.dp_id || editingId}${warnTail(r2)}` };
}

function typeHintText(t) {
  if (isL1Type(t)) return '系统级 L1 规则 · 命中后走决策点唤醒通道；代码留空默认 880008.SH。';
  if (DYN_TYPES.has(t)) return '动态防线 · 阈值随每日均线/黄白线自动跟随，不写死静态价。';
  if (t === 'PULLBACK_MA' || t === 'PULLBACK_KEYK' || t === 'PRICE_TOUCH_HOLD' || t === 'LINE_TOUCH_HOLD') return '回踩守住判定 · 盘中触及防线容差且收盘/现价守住时触发。';
  return t === 'REVERSE_T_DEVIATION' ? '反T偏离提醒 · 监测日内涨幅显著偏离均价，命中即发出通知。' : '个股 L2 提醒 · 纯预警通知规则，命中按所选通道推送。';
}

export function renderFormDrawerContent(S, { st, onTypeChange }) {
  const types = (S && S.enums && Array.isArray(S.enums.types) && S.enums.types.length) ? S.enums.types : FALLBACK_TYPES;
  const t = st.form.type, isLine = t === 'LINE_BELOW' || t === 'LINE_TOUCH_HOLD', isMa = t === 'MA_BELOW' || t === 'MA_ABOVE';
  const isPull = t === 'PULLBACK_MA' || t === 'PULLBACK_KEYK', isPct = t === 'CHANGE_PCT', isRevT = t === 'REVERSE_T_DEVIATION';
  const isL1 = isL1Type(t), isEdit = Boolean(st.editingDpId), frag = document.createDocumentFragment();

  const hd = div('al-drawer-hd'), titleBox = div('al-drawer-titles');
  titleBox.append(div('al-drawer-ttl', isEdit ? '编辑预警条件' : '新建预警条件'),
    div('al-drawer-sub', isEdit ? ('修改 ' + st.editingDpId) : '纯预警提醒规则 · 命中即时通知'));
  hd.append(titleBox, el('button', 'al-drawer-x', '×', { type: 'button', 'aria-label': '关闭抽屉', data: { act: 'form-close' } }));

  const body = div('al-drawer-body'), formBox = div('al-form');
  const mkSel = (label, key, opts, full, onChg) => {
    const box = div('al-f' + (full ? ' al-f-full' : '')), s = el('select', '', null, { name: key });
    opts.forEach(([v, n]) => s.append(el('option', '', n, { value: v, selected: String(st.form[key]) === String(v) })));
    s.onchange = onChg || (() => { st.form[key] = s.value; });
    box.append(el('span', 'al-fl', label), s);
    return box;
  };
  const mkInp = (label, key, attrs, full) => {
    const box = div('al-f' + (full ? ' al-f-full' : '')), inp = el('input', '', null, { name: key, ...attrs, value: st.form[key] == null ? '' : st.form[key] });
    inp.oninput = () => { st.form[key] = inp.value; };
    box.append(el('span', 'al-fl', label), inp);
    return box;
  };

  formBox.append(
    mkSel('条件类型', 'type', types.map((x) => [x.code, `${x.name}（${x.code}）`]), true, function onSel() {
      st.form.type = this.value;
      if (this.value === 'REVERSE_T_DEVIATION') {
        if (!st.form.value) st.form.value = '5';
        if (!st.form.window || st.form.window === '09:35-14:55') st.form.window = '09:40-14:40';
      }
      if (typeof onTypeChange === 'function') onTypeChange();
    }),
    div('al-form-hint al-f-full', typeHintText(t)),
    mkInp('标的代码', 'code', { placeholder: isL1 ? '留空=880008.SH' : '600000.SH' }),
    mkInp('标的名称', 'name', { placeholder: '可留空自动补全' }),
  );
  if (!isPull && !isLine && !isMa) {
    formBox.append(mkInp(isRevT ? '偏离%（默认 5）' : (isPct ? '涨跌幅%（正数）' : '防线/触发阈值'), 'value',
      { placeholder: (isPct || isRevT) ? '5' : '例如 12.50', type: 'number', step: '0.001' }));
  }
  if (isLine) formBox.append(mkSel('参考线', 'line', [['white', '白线'], ['yellow', '黄线']]));
  if (isMa) formBox.append(mkSel('均线周期', 'ma', [['ma5', '5日线'], ['ma10', '10日线'], ['ma20', '20日线'], ['ma60', '60日线']]));
  if (isPct) formBox.append(mkSel('涨跌方向', 'dir', [['down', '跌'], ['up', '涨']]));
  if (isPull) {
    formBox.append(mkSel('回踩档位', 'target', t === 'PULLBACK_MA'
      ? [['auto', '自动（白/黄）'], ['white', '白线'], ['yellow', '黄线']]
      : [['auto', '自动（上/下沿）'], ['upper', '动能K上沿'], ['lower', '动能K下沿']]));
  }
  formBox.append(mkInp('监控时间窗', 'window', { placeholder: '09:35-14:55' }));

  const ttlField = div('al-f al-f-full'), ttlChips = div('al-ttl-chips');
  const curTtl = (st.form.ttl_days === '' || st.form.ttl_days == null) ? null : Number(st.form.ttl_days);
  TTL_PRESETS.forEach(([days, label]) => {
    const isAct = (days === null && curTtl === null) || (days !== null && curTtl === days);
    const chip = el('button', 'al-ttl-chip' + (isAct ? ' is-active' : ''), label, {
      type: 'button', 'aria-pressed': String(isAct), data: { ttl: days === null ? '' : String(days) },
    });
    chip.onclick = (ev) => {
      if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
      st.form.ttl_days = days;
      [...ttlChips.children].forEach((c) => {
        const match = (days === null && c.dataset.ttl === '') || (days !== null && c.dataset.ttl === String(days));
        c.classList.toggle('is-active', match);
        c.setAttribute('aria-pressed', String(match));
      });
    };
    ttlChips.append(chip);
  });
  ttlField.append(el('span', 'al-fl', '有效期（快捷选择）'), ttlChips);
  formBox.append(ttlField, mkInp('备注（可选）', 'note', { placeholder: '例如：跌破前低观察位' }, true));
  body.append(formBox);

  const msgTxt = st.formMsg || (st.msgErr ? st.msg : '');
  if (msgTxt) body.append(div('al-msg' + ((st.formErr || st.msgErr) ? ' err' : ''), msgTxt));

  const ft = div('al-drawer-ft'), ftLeft = div('al-drawer-ft-ops');
  ftLeft.append(btn(isEdit ? '保存修改' : '加入预警', 'pri', 'add'), btn('取消', '', 'form-close'));
  ft.append(ftLeft);
  if (isEdit) ft.append(btn('删除此条', 'danger', 'remove', { dp: st.editingDpId }));
  frag.append(hd, body, ft);
  return frag;
}

export function createCardInteractions({ st, post, render, load, div: mkDiv, openAddFor }) {
  let menuEl = null, menuOff = null, press = null;

  function closeCardMenu() {
    if (menuEl) { try { menuEl.remove(); } catch (e) { /* ignore */ } menuEl = null; }
    if (menuOff) { document.removeEventListener('click', menuOff, true); menuOff = null; }
  }

  function openKlineFor(code, name) {
    const probe = el('span', '', null, { data: { openKline: code, openName: name || '' } });
    probe.style.display = 'none';
    document.body.appendChild(probe);
    try { probe.click(); } finally { probe.remove(); }
  }

  async function runMenuPost(errPrefix, body) {
    try {
      const r = await post(body);
      if (!r.ok) throw new Error(r.error || '写入失败');
      await load(true);
    } catch (e) { st.msg = `${errPrefix}：${e.message || e}`; st.msgErr = true; render(); }
  }

  function openCardMenu(x, y, g) {
    closeCardMenu();
    const m = mkDiv('al-menu');
    Object.assign(m.style, { left: Math.max(4, Math.min(x, (window.innerWidth || 1200) - 180)) + 'px', top: Math.max(4, Math.min(y, (window.innerHeight || 800) - 200)) + 'px' });
    const item = (label, fn, danger) => {
      const b = el('button', 'al-mi' + (danger ? ' danger' : ''), label, { type: 'button' });
      b.onclick = (ev) => { ev.stopPropagation(); closeCardMenu(); fn(); };
      m.append(b);
    };
    if (g.code) item('打开 K 线', () => openKlineFor(g.code, g.name));
    if ((g.plans || []).length > 3) item(st.open[g.key] ? '收起多余明细' : '展开全部明细', () => { st.open[g.key] = !st.open[g.key]; render(); });
    if (g.code && typeof openAddFor === 'function') item('给这只票加预警', () => openAddFor(g.code, g.name || ''));
    item(g.frozen ? '恢复这张卡' : '静默这张卡', () => runMenuPost('静默切换失败', { action: 'toggle_group', code: g.code || '', exit: g.exit || '', enabled: g.frozen }));
    item('恢复默认排序', () => runMenuPost('重置排序失败', { action: 'reorder_cards', order: [] }));
    document.body.appendChild(m);
    menuEl = m;
    menuOff = (ev) => { if (!m.contains(ev.target)) closeCardMenu(); };
    setTimeout(() => { if (menuEl === m) document.addEventListener('click', menuOff, true); }, 0);
  }

  function startPress(ev, key, cardNode) {
    if ((ev.button !== undefined && ev.button !== 0) || press) return;
    if (ev.target && ev.target.closest && ev.target.closest('button, a, input, select, textarea, label, [data-open-kline]')) return;
    const p = { key, el: cardNode, x: ev.clientX, y: ev.clientY, active: false, ghost: null, target: null, lastEl: null, timer: null };
    press = p;
    p.timer = setTimeout(() => {
      if (press !== p) return;
      p.active = true; p.el.classList.add('pressing');
      const r = p.el.getBoundingClientRect(), ghost = p.el.cloneNode(true);
      ghost.className = 'wc card wc-ghost';
      Object.assign(ghost.style, { width: r.width + 'px', left: r.left + 'px', top: r.top + 'px' });
      document.body.appendChild(ghost);
      p.ghost = ghost; p.offx = p.x - r.left; p.offy = p.y - r.top;
      document.body.style.userSelect = 'none';
    }, 280);

    const onMove = (e) => {
      if (press !== p) return;
      if (!p.active) {
        if (Math.abs(e.clientX - p.x) > 8 || Math.abs(e.clientY - p.y) > 8) { clearTimeout(p.timer); p.off(); p.el.classList.remove('pressing'); press = null; }
        return;
      }
      if (!p.ghost) return;
      Object.assign(p.ghost.style, { left: (e.clientX - p.offx) + 'px', top: (e.clientY - p.offy) + 'px' });
      const under = document.elementFromPoint ? document.elementFromPoint(e.clientX, e.clientY) : null;
      const cardEl = under && under.closest ? under.closest('.wc[data-key]') : null;
      const k = cardEl ? cardEl.getAttribute('data-key') : null;
      if (p.target !== k) {
        if (p.lastEl) p.lastEl.classList.remove('drop');
        p.target = k; p.lastEl = cardEl;
        if (cardEl) cardEl.classList.add('drop');
      }
    };
    const onUp = () => {
      if (press !== p) return;
      clearTimeout(p.timer); p.off();
      if (p.ghost) { try { p.ghost.remove(); } catch (e) { /* ignore */ } document.body.style.userSelect = ''; }
      if (p.lastEl) p.lastEl.classList.remove('drop');
      p.el.classList.remove('pressing');
      const { active, target, key: fromKey } = p;
      press = null;
      if (!active) return;
      document.addEventListener('click', (e) => { e.stopPropagation(); e.preventDefault(); }, { capture: true, once: true });
      if (target && target !== fromKey) reorderCards(fromKey, target);
    };
    p.off = () => ['pointermove', 'pointerup', 'pointercancel'].forEach((n, i) => document.removeEventListener(n, i ? onUp : onMove, true));
    ['pointermove', 'pointerup', 'pointercancel'].forEach((n, i) => document.addEventListener(n, i ? onUp : onMove, true));
  }

  function reorderCards(dragKey, targetKey) {
    const groups = (st.data.groups || []).slice(), from = groups.findIndex((x) => x.key === dragKey);
    if (from < 0 || groups.findIndex((x) => x.key === targetKey) < 0) return;
    const [moved] = groups.splice(from, 1);
    groups.splice(Math.max(0, groups.findIndex((x) => x.key === targetKey)), 0, moved);
    st.data.groups = groups; render();
    post({ action: 'reorder_cards', order: groups.map((x) => x.key) })
      .then((r) => { if (!r || !r.ok) throw new Error((r && r.error) || '保存排序失败'); })
      .catch((e) => { st.msg = '排序没存上：' + (e.message || e); st.msgErr = true; load(true); });
  }

  return { closeCardMenu, openCardMenu, startPress };
}
