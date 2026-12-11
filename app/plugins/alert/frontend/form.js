// 预警卡片 · 音频、表单与卡片拖拽/菜单交互（从 frontend.js 拆出）

let ac = null;                      // AudioContext（首次点声音开关时解锁）
export function unlockAudio() {
  try {
    if (!ac) {
      const C = window.AudioContext || window.webkitAudioContext;
      if (!C) return false;
      ac = new C();
    }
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
    o.connect(g); g.connect(ac.destination);
    o.start(); o.stop(ac.currentTime + 0.3);
  } catch (e) { /* 声音失败不影响页面 */ }
}

export function renderForm(S, { st, div, btn, render }) {
  const types = (S.enums && S.enums.types) || [];
  const t = st.form.type;
  const isLine = t === 'LINE_BELOW';
  const isMa = t === 'MA_BELOW' || t === 'MA_ABOVE';
  const isPull = t === 'PULLBACK_MA' || t === 'PULLBACK_KEYK';
  const isPct = t === 'CHANGE_PCT';
  const isRevT = t === 'REVERSE_T_DEVIATION';
  const isL1 = (t || '').indexOf('INDEX_') === 0 || (t || '').indexOf('AMV_') === 0 || t === 'BREADTH_UP_BELOW';
  const needValue = !isPull && !isLine && !isMa;
  const f = div('al-form');
  if (!st.formOpen) f.hidden = true;

  const sel = document.createElement('select');
  types.forEach(x => {
    const o = document.createElement('option');
    o.value = x.code; o.textContent = x.name + '（' + x.code + '）';
    if (x.code === t) o.selected = true;
    sel.append(o);
  });
  sel.onchange = () => {
    st.form.type = sel.value;
    if (sel.value === 'REVERSE_T_DEVIATION') {
      if (!st.form.value) st.form.value = '5';
      if (!st.form.window || st.form.window === '09:35-14:55') st.form.window = '09:40-14:40';
    }
    render();
  };
  const fType = div('al-f'); fType.append(document.createTextNode('类型'), sel);
  f.append(fType);

  const mk = (label, key, attrs) => {
    const box = div('al-f');
    const inp = document.createElement('input');
    Object.entries(attrs || {}).forEach(([k, v]) => { inp[k] = v; });
    inp.value = st.form[key] == null ? '' : st.form[key];
    inp.oninput = () => { st.form[key] = inp.value; };
    box.append(document.createTextNode(label), inp);
    return box;
  };
  const mkSel = (label, key, opts) => {
    const box = div('al-f');
    const s = document.createElement('select');
    opts.forEach(([v, n]) => {
      const o = document.createElement('option');
      o.value = v; o.textContent = n;
      if (String(st.form[key]) === String(v)) o.selected = true;
      s.append(o);
    });
    s.onchange = () => { st.form[key] = s.value; };
    box.append(document.createTextNode(label), s);
    return box;
  };

  f.append(mk('代码', 'code', { placeholder: isL1 ? '留空=880008.SH' : '600000.SH' }));
  f.append(mk('名称', 'name', { placeholder: '可留空' }));
  if (needValue) f.append(mk(isRevT ? '偏离%（非牛市反T，默认5）' : (isPct ? '跌幅%（正数）' : '阈值'), 'value', { placeholder: (isPct || isRevT) ? '5' : '', type: 'number', step: '0.001' }));
  if (isLine) f.append(mkSel('线', 'line', [['white', '白线'], ['yellow', '黄线']]));
  if (isMa) f.append(mkSel('均线', 'ma', [['ma5', '5日线'], ['ma10', '10日线'], ['ma20', '20日线'], ['ma60', '60日线']]));
  if (isPct) f.append(mkSel('方向', 'dir', [['down', '跌'], ['up', '涨']]));
  if (isPull) f.append(mkSel('档位', 'target', t === 'PULLBACK_MA'
    ? [['auto', '自动（白/黄）'], ['white', '白线'], ['yellow', '黄线']]
    : [['auto', '自动（上/下沿）'], ['upper', '动能K上沿'], ['lower', '动能K下沿']]));
  f.append(mk('窗口', 'window', { placeholder: '09:35-14:55' }));
  // 触发来源不给人选（2026-11-11）：面板里加的一律 manual（会推送）；
  // source 只作留痕（后端缺省 session），来源分发看后端下发的 origin。

  const foot = div('al-foot');
  foot.append(btn('加入预警', 'pri', 'add'), btn('收起', '', 'form-close'),
    div('al-msg' + (st.msgErr ? ' err' : ''), st.msg || ''));
  f.append(foot);
  return f;
}

export function createCardInteractions({ st, post, render, load, div, wrap }) {
  // ---- 卡片右键菜单（2026-11-07 主人提：卡片要能联动 K 线）
  let menuEl = null, menuOff = null;
  function closeCardMenu() {
    if (menuEl) { try { menuEl.remove(); } catch (e) { /* ignore */ } menuEl = null; }
    if (menuOff) { document.removeEventListener('click', menuOff, true); menuOff = null; }
  }

  function openKlineFor(code, name) {
    // 不直接调壳的内部函数（插件与壳无 import 关系），而是造一个同样带 data-open-kline 的
    // 节点真点一下 —— 壳的 K 线桥是 document 捕获监听，认得这个属性，弹窗/嵌父页两条路都走原逻辑。
    const probe = document.createElement('span');
    probe.setAttribute('data-open-kline', code);
    probe.setAttribute('data-open-name', name || '');
    probe.style.display = 'none';
    document.body.appendChild(probe);
    try { probe.click(); } finally { probe.remove(); }
  }

  function openCardMenu(x, y, g) {
    closeCardMenu();
    const m = div('al-menu');
    const W = window.innerWidth || 1200;
    const H = window.innerHeight || 800;
    m.style.left = Math.max(4, Math.min(x, W - 170)) + 'px';
    m.style.top = Math.max(4, Math.min(y, H - 190)) + 'px';
    const item = (label, fn, danger) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'al-mi' + (danger ? ' danger' : '');
      b.textContent = label;
      b.onclick = (ev) => { ev.stopPropagation(); closeCardMenu(); fn(); };
      m.append(b);
    };
    if (g.code) item('打开 K 线', () => openKlineFor(g.code, g.name));
    item(st.open[g.key] ? '收起明细' : '展开明细', () => { st.open[g.key] = !st.open[g.key]; render(); });
    if (g.code) {
      item('给这只票加预警', () => {
        st.form.code = g.code;
        st.form.name = g.name || '';
        st.formOpen = true;
        st.msg = '';
        render();
        const f = wrap && wrap.querySelector('.al-form');
        if (f && f.scrollIntoView) f.scrollIntoView({ block: 'center' });
      });
    }
    item(g.frozen ? '恢复这张卡' : '冻结这张卡', async () => {
      try {
        const r = await post({ action: 'toggle_group', code: g.code || '',
          exit: g.exit || '', enabled: g.frozen });
        if (!r.ok) throw new Error(r.error || '写入失败');
        await load(true);
      } catch (e) { st.msg = '冻结失败：' + (e.message || e); st.msgErr = true; render(); }
    });
    item('恢复默认排序', async () => {
      try {
        const r = await post({ action: 'reorder_cards', order: [] });
        if (!r.ok) throw new Error(r.error || '写入失败');
        await load(true);
      } catch (e) { st.msg = '重置排序失败：' + (e.message || e); st.msgErr = true; render(); }
    });
    document.body.appendChild(m);
    menuEl = m;
    // 下一次点击（任意地方）先关菜单；capture 阶段，保证点菜单外能收
    menuOff = (ev) => { if (!m.contains(ev.target)) closeCardMenu(); };
    setTimeout(() => { if (menuEl === m) document.addEventListener('click', menuOff, true); }, 0);
  }

  // ---- 长按拖动（2026-11-07 主人：不要抓手，鼠标按住卡片 0.3 秒就能拖）
  // 为什么要自己写：原生 HTML5 拖拽是「按下即拖」，挡不住误触；长按才能区分「点一下」与「拖」。
  // 按下到 280ms 前移动超 8px 就当普通点击/选字处理，不劫持。
  const DRAG_HOLD_MS = 280;
  let press = null;

  function startPress(ev, key, el) {
    if (ev.button !== undefined && ev.button !== 0) return;      // 只认左键
    const t = ev.target;
    if (t && t.closest && t.closest('button, a, input, select, textarea, label')) return;
    if (press) return;
    const p = { key, el, x: ev.clientX, y: ev.clientY, active: false,
                ghost: null, target: null, lastEl: null, timer: null };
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
    ghost.className = 'wc wc-ghost';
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
    if (p.ghost) { try { p.ghost.remove(); } catch (e) { /* ignore */ } document.body.style.userSelect = ''; }
    if (p.lastEl) p.lastEl.className = String(p.lastEl.className).replace(' drop', '');
    p.el.className = String(p.el.className).replace(' pressing', '');
    const active = p.active;
    const target = p.target;
    const fromKey = p.key;
    press = null;
    if (!active) return;
    // 拖完这一次点击不要再生效（否则松手处若正好在股票名上会顺手弹 K 线）
    document.addEventListener('click', (ev) => {
      ev.stopPropagation();
      ev.preventDefault();
    }, { capture: true, once: true });
    if (target && target !== fromKey) reorderCards(fromKey, target);
  }

  function reorderCards(dragKey, targetKey) {
    const groups = (st.data.groups || []).slice();
    const from = groups.findIndex(x => x.key === dragKey);
    if (from < 0 || groups.findIndex(x => x.key === targetKey) < 0) return;
    const moved = groups.splice(from, 1)[0];
    const to = groups.findIndex(x => x.key === targetKey);
    groups.splice(Math.max(0, to), 0, moved);
    st.data.groups = groups;
    render();
    post({ action: 'reorder_cards', order: groups.map(x => x.key) })
      .then(r => { if (!r || !r.ok) throw new Error((r && r.error) || '保存排序失败'); })
      .catch((e) => { st.msg = '排序没存上：' + (e.message || e); st.msgErr = true; load(true); });
  }
  return { closeCardMenu, openCardMenu, startPress };
}
