// 选股卡公式插槽切换器（顶栏右上角分裂胶囊 + 下拉菜单 + ⚙ 内联插槽设置面板 + 外部 Agent 提示词复制）
import { esc, errText } from './cells.js';

export const LS_SLOT = 'sel_slot_v1';
const SLOT_POLL_MS = 3500;
const SLOT_POLL_MAX = 75;

const DEFAULT_SLOT_FALLBACK = [
  { id: 'default', name: '本机私有', kind: 'default', desc: '读取本机主力选股快照（data/panel/selection_latest.json）', builtin: true, runnable: false, editable: false },
];

export const SLOTS_CSS = [
  '.sel-slot-ctrl{display:inline-flex;align-items:stretch;height:28px;border-radius:var(--radius-sm);overflow:hidden;border:var(--border-w) var(--border-style) var(--border-color);background:var(--card);transition:border-color var(--fx-fast) var(--ease-standard),box-shadow var(--fx-fast) var(--ease-standard)}',
  '.sel-slot-ctrl.is-alt{border-color:color-mix(in srgb,var(--accent) 62%,var(--border-color))}',
  '.sel-slot-ctrl.open{border-color:var(--accent);box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 20%,transparent)}',
  '.sel-slot-btn,.sel-slot-cfg{display:inline-flex;align-items:center;gap:4px;border:0;background:transparent;color:var(--fg);font-family:inherit;font-size:0.72rem;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-standard)}',
  '.sel-slot-btn{padding:0 9px}',
  '.sel-slot-cfg{padding:0 8px;border-left:1px solid var(--line-soft);color:var(--dim)}',
  '.sel-slot-btn:hover,.sel-slot-cfg:hover{background:var(--card2);color:var(--fg-strong)}',
  '.sel-slot-ctrl.is-alt .sel-slot-btn{background:var(--accent-bg);color:var(--accent-ink,var(--accent));font-weight:600}',
  '.sel-slot-cfg.open{background:var(--accent-bg);color:var(--accent-ink,var(--accent))}',
  '.sel-slot-btn:focus-visible,.sel-slot-cfg:focus-visible,.sel-slot-item:focus-visible,.sel-slot-act:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}',
  '.sel-slot-btn:active,.sel-slot-cfg:active,.sel-slot-act:active{transform:scale(.97)}',
  '.sel-slot-pop{min-width:250px;max-width:340px}',
  '.sel-slot-item{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;border:0;background:transparent;color:var(--fg);font-family:inherit;font-size:0.73rem;text-align:left;padding:6px 8px;border-radius:var(--radius-sm);cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.sel-slot-item:hover{background:var(--card2)}',
  '.sel-slot-item.on{background:var(--accent-bg);color:var(--accent-ink,var(--accent));font-weight:600}',
  '.sel-slot-imeta{font-size:0.65rem;color:var(--dim);font-weight:400;font-variant-numeric:tabular-nums}',
  '.sel-slot-guide{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:7px 10px;margin-bottom:8px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.7rem;color:var(--dim)}',
  '.sel-slot-guide code{font-family:var(--font-mono);color:var(--fg);font-size:0.67rem;word-break:break-all}',
  '.sel-slot-list{display:flex;flex-direction:column;gap:6px}',
  '.sel-slot-row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}',
  '.sel-slot-row.on{border-color:color-mix(in srgb,var(--accent) 55%,var(--border-color));background:color-mix(in srgb,var(--accent-bg) 42%,var(--card2))}',
  '.sel-slot-info{display:flex;flex-direction:column;gap:2px;min-width:200px;flex:1 1 260px}',
  '.sel-slot-title{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:0.76rem;color:var(--fg-strong);font-weight:600}',
  '.sel-slot-tag{display:inline-flex;align-items:center;padding:0 6px;height:17px;border-radius:var(--radius-pill);font-size:0.62rem;font-weight:500;background:var(--card);color:var(--dim);border:1px solid var(--line-soft)}',
  '.sel-slot-tag.pub{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent) 35%,transparent)}',
  '.sel-slot-tag.cus{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 38%,transparent)}',
  '.sel-slot-desc{font-size:0.69rem;color:var(--dim);line-height:1.45}',
  '.sel-slot-stat{font-size:0.67rem;color:var(--dim);font-variant-numeric:tabular-nums}',
  '.sel-slot-acts{display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap}',
  '.sel-slot-act{display:inline-flex;align-items:center;justify-content:center;height:25px;padding:0 9px;border-radius:var(--radius-sm);border:var(--border-w) var(--border-style) var(--border-color);background:var(--card);color:var(--fg);font-family:inherit;font-size:0.7rem;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-standard)}',
  '.sel-slot-act:hover:not(:disabled){background:var(--card2);border-color:color-mix(in srgb,var(--accent) 50%,var(--border-color))}',
  '.sel-slot-act.primary{background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 55%,var(--border-color));color:var(--accent-ink,var(--accent));font-weight:600}',
  '.sel-slot-act.danger{color:var(--danger-ink,var(--danger));border-color:color-mix(in srgb,var(--danger-solid) 45%,var(--border-color))}',
  '.sel-slot-act.armed{background:var(--warn-bg);border-color:var(--warn-solid);color:var(--warn-ink,var(--warn));font-weight:600}',
  '.sel-slot-act:disabled{opacity:.48;cursor:not-allowed}',
  '.sel-slot-form{margin-top:9px;padding:10px 12px;border-radius:var(--radius-sm);background:var(--card);border:1px solid color-mix(in srgb,var(--accent) 36%,var(--border-color));display:flex;flex-direction:column;gap:7px}',
  '.sel-slot-fgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px}',
  '.sel-slot-field{display:flex;flex-direction:column;gap:3px}',
  '.sel-slot-field label{font-size:0.68rem;color:var(--dim)}',
  '.sel-slot-field input,.sel-slot-code,.sel-slot-prompt{width:100%;box-sizing:border-box;background:var(--card2);color:var(--fg);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-sm);padding:6px 8px;font-family:inherit;font-size:0.72rem;outline:none}',
  '.sel-slot-field input:focus,.sel-slot-code:focus,.sel-slot-prompt:focus{border-color:var(--accent)}',
  '.sel-slot-code{font-family:var(--font-mono);min-height:175px;resize:vertical;line-height:1.45;white-space:pre;tab-size:4}',
  '.sel-slot-prompt{font-family:var(--font-mono);min-height:130px;resize:vertical;line-height:1.45;margin-top:6px}',
  '.sel-slot-ferr{font-size:0.7rem;color:var(--danger-ink,var(--danger));background:var(--danger-bg);padding:5px 8px;border-radius:var(--radius-sm)}',
  'html[data-userfx="off"] .sel-slot-ctrl,html[data-userfx="off"] .sel-slot-btn,html[data-userfx="off"] .sel-slot-cfg,html[data-userfx="off"] .sel-slot-item,html[data-userfx="off"] .sel-slot-act{transition:none}',
  '@media (prefers-reduced-motion: reduce){.sel-slot-ctrl,.sel-slot-btn,.sel-slot-cfg,.sel-slot-item,.sel-slot-act{transition:none}}',
].join('\n');

export function readActiveSlot() {
  try {
    const v = String(localStorage.getItem(LS_SLOT) || '').trim();
    return /^[a-z0-9][a-z0-9_-]{0,31}$/.test(v) ? v : 'default';
  } catch (e) {
    return 'default';
  }
}

export function buildSlotTopControl(div, btn) {
  const slotCtrl = div('sel-slot-ctrl');
  const btnSlot = btn('sel-slot-btn', '插槽 · 本机私有 ▾', {
    'data-act': 'slot-menu',
    title: '一键切换选股公式插槽（本机私有 / 通用选股 / 自定义公式）',
    'aria-expanded': 'false',
  });
  const btnSlotCfg = btn('sel-slot-cfg', '⚙', {
    'data-panel': 'slots',
    title: '选股公式插槽设置（复制外部 Agent 提示词 / 扫描目录 / 管理自定义公式）',
    'aria-label': '选股公式插槽设置',
  });
  slotCtrl.append(btnSlot, btnSlotCfg);
  return { slotCtrl, btnSlot, btnSlotCfg };
}

function dispatchToast(text, kind) {
  try {
    const w = typeof window !== 'undefined' ? window : null;
    if (w && typeof w.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      w.dispatchEvent(new CustomEvent('panel:toast', { detail: { text, msg: text, kind: kind || 'info' } }));
    }
  } catch (e) { /* 忽略 */ }
}

export function createSlotsController({ S, api, div, showToast, setStatus, load, armAction, pr, tb }) {
  let menuEl = null, outHandler = null, keyHandler = null, outTimer = null;
  let pollTimer = null;

  S.slots = DEFAULT_SLOT_FALLBACK.slice();
  S.slotsMeta = { formulas_dir: 'data/panel_v2/selection/formulas', template: '', agent_prompt: '' };
  S.slotsApiErr = '';
  S.slotForm = null;
  S.slotPromptOpen = false;
  S.slotRunning = '';

  const findSlot = (id) => (S.slots || []).find((x) => x.id === id) || null;

  const syncSlotBtn = () => {
    const cur = findSlot(S.slot) || { id: S.slot || 'default', name: S.slot === 'public_classic' ? '通用选股' : '本机私有' };
    const isAlt = cur.id !== 'default';
    if (S.el.slotCtrl) {
      S.el.slotCtrl.classList.toggle('is-alt', isAlt);
      S.el.slotCtrl.classList.toggle('open', !!menuEl || S.panel === 'slots');
    }
    if (S.el.btnSlot) {
      S.el.btnSlot.textContent = '插槽 · ' + cur.name + ' ▾';
      S.el.btnSlot.setAttribute('aria-expanded', menuEl ? 'true' : 'false');
    }
    if (S.el.btnSlotCfg) {
      S.el.btnSlotCfg.classList.toggle('open', S.panel === 'slots');
    }
  };

  const applySlotsPayload = (res) => {
    if (!res || res.__error) {
      if (res && res.__error) S.slotsApiErr = String(res.__error);
      return;
    }
    if (!Array.isArray(res.slots) || !res.slots.length) return;
    S.slotsApiErr = '';
    S.slots = res.slots;
    S.slotsMeta = {
      formulas_dir: String(res.formulas_dir || 'data/panel_v2/selection/formulas'),
      template: String(res.template || ''),
      agent_prompt: String(res.agent_prompt || ''),
    };
    if (!findSlot(S.slot)) {
      S.slot = 'default';
      try { localStorage.setItem(LS_SLOT, 'default'); } catch (e) { /* 忽略 */ }
    }
    syncSlotBtn();
  };

  const loadSlots = async () => {
    const res = await api.get('/api/selection_slots').catch((e) => ({ __error: errText(e) }));
    if (!S.alive) return res;
    applySlotsPayload(res);
    return res;
  };

  const closeMenu = () => {
    if (outTimer) { clearTimeout(outTimer); outTimer = null; }
    if (menuEl && menuEl.isConnected) menuEl.remove();
    menuEl = null;
    if (outHandler) { document.removeEventListener('mousedown', outHandler, true); outHandler = null; }
    if (keyHandler) { document.removeEventListener('keydown', keyHandler, true); keyHandler = null; }
    if (S.alive) syncSlotBtn();
  };

  const switchSlot = async (slotId) => {
    const next = String(slotId || 'default').trim() || 'default';
    closeMenu();
    S.slot = next;
    try { localStorage.setItem(LS_SLOT, next); } catch (e) { /* 忽略 */ }
    syncSlotBtn();
    const info = findSlot(next);
    const label = (info && info.name) || next;
    showToast('已切换插槽：' + label);
    dispatchToast('已切换选股插槽：' + label, 'info');
    await load();
    if (S.panel === 'slots') { S.html.panels = null; pr.paintPanels(); }
  };

  const openMenu = (anchor) => {
    if (menuEl) { closeMenu(); return; }
    const m = div('sel-menu sel-slot-pop');
    const items = (S.slots || DEFAULT_SLOT_FALLBACK).map((it) => {
      const on = it.id === S.slot;
      const metaTxt = it.has_snapshot
        ? ((it.snapshot_date || '—') + ' · ' + (it.hits != null ? it.hits : 0) + '只')
        : '未计算';
      return '<button type="button" class="sel-slot-item' + (on ? ' on' : '')
        + '" data-slot-pick="' + esc(it.id) + '">'
        + '<span>' + (on ? '✓ ' : '') + esc(it.name || it.id) + '</span>'
        + '<span class="sel-slot-imeta">' + esc(metaTxt) + '</span></button>';
    }).join('');
    const errBanner = S.slotsApiErr
      ? '<div class="sel-slot-ferr" style="margin-bottom:6px">未连接到插槽后端接口（请先重启对应端口的面板服务后再刷新页面）</div>'
      : '';
    m.innerHTML = '<div class="sel-menu-h">切换选股公式插槽<span class="sel-menu-sub">一键对照本机私有与通用选股 / 自定义公式</span></div>'
      + errBanner + items
      + '<div class="sel-menu-f"><button type="button" class="sel-btn primary" data-slot-open-cfg="1">⚙ 管理插槽 / 复制 Agent 提示词</button></div>';
    document.body.append(m);
    const r = anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { right: 320, bottom: 48 };
    const w = m.offsetWidth || 260;
    const left = Math.max(8, Math.min((r.right || 320) - w, (window.innerWidth || 1200) - w - 8));
    m.style.left = left + 'px';
    m.style.top = ((r.bottom || 48) + 6) + 'px';
    m.addEventListener('click', (ev) => {
      const pick = ev.target && ev.target.closest && ev.target.closest('[data-slot-pick]');
      if (pick) { ev.stopPropagation(); switchSlot(pick.getAttribute('data-slot-pick')); return; }
      const cfg = ev.target && ev.target.closest && ev.target.closest('[data-slot-open-cfg]');
      if (cfg) {
        ev.stopPropagation();
        closeMenu();
        S.panel = 'slots';
        S.html.panels = null;
        pr.paintPanels();
        tb.paintTop();
      }
    });
    menuEl = m;
    syncSlotBtn();
    outHandler = (ev) => {
      if (menuEl && !menuEl.contains(ev.target) && !anchor.contains(ev.target)) closeMenu();
    };
    keyHandler = (ev) => { if (ev.key === 'Escape') closeMenu(); };
    outTimer = setTimeout(() => {
      outTimer = null;
      if (menuEl && outHandler) document.addEventListener('mousedown', outHandler, true);
      if (menuEl && keyHandler) document.addEventListener('keydown', keyHandler, true);
    }, 0);
  };

  const stopPoll = () => {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  };

  const triggerRun = async (slotId) => {
    if (S.slotRunning) { showToast('正在重算 ' + S.slotRunning + '，请稍候'); return; }
    const before = ((findSlot(slotId) || {}).generated_at) || '';
    S.slotRunning = slotId;
    S.html.panels = null; pr.paintPanels();
    let res = null;
    try {
      res = await api.post('/api/shell/run-script', { name: 'selection_slot:' + slotId });
    } catch (e) {
      res = { __error: errText(e) };
    }
    if (!S.alive) return;
    if (res && res.__error) {
      S.slotRunning = '';
      setStatus('触发插槽重算失败：' + res.__error, 'err');
      S.html.panels = null; pr.paintPanels();
      return;
    }
    if (res && res.ok === false && res.reason !== 'busy') {
      S.slotRunning = '';
      setStatus('触发插槽重算失败：' + (res.detail || JSON.stringify(res)), 'err');
      S.html.panels = null; pr.paintPanels();
      return;
    }
    const nm = ((findSlot(slotId) || {}).name) || slotId;
    setStatus('插槽「' + nm + '」后台重算已启动，完成后自动刷新（约 20~45 秒）。', 'ok');
    showToast('正在后台重算：' + nm);
    dispatchToast('正在后台重算插槽：' + nm, 'info');
    stopPoll();
    let ticks = 0;
    pollTimer = setInterval(async () => {
      ticks += 1;
      if (!S.alive || ticks > SLOT_POLL_MAX) {
        stopPoll();
        S.slotRunning = '';
        if (S.alive && S.panel === 'slots') { S.html.panels = null; pr.paintPanels(); }
        return;
      }
      await loadSlots();
      const cur = findSlot(slotId);
      const after = (cur && cur.generated_at) || '';
      if (after && after !== before) {
        stopPoll();
        S.slotRunning = '';
        setStatus('插槽「' + nm + '」重算完成（' + after + '，命中 ' + (cur.hits || 0) + ' 只）。', 'ok');
        showToast('重算完成：' + nm);
        dispatchToast('插槽重算完成：' + nm, 'success');
        if (S.slot === slotId) await load();
        if (S.panel === 'slots') { S.html.panels = null; pr.paintPanels(); }
      }
    }, SLOT_POLL_MS);
  };

  const copyAgentPrompt = async () => {
    const prompt = (S.slotsMeta && S.slotsMeta.agent_prompt) || '';
    if (!prompt) { showToast('提示词尚未就绪，请先点「扫描目录」'); return; }
    let copied = false;
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        await navigator.clipboard.writeText(prompt);
        copied = true;
      }
    } catch (e) { copied = false; }
    if (copied) {
      showToast('已复制外部 Agent 提示词，直接粘贴给 AI 即可');
      dispatchToast('已复制外部 Agent 提示词', 'success');
      setStatus('已复制外部 Agent 提示词：贴给 Claude/Antigravity/WorkBuddy/ChatGPT 并附上你的通达信公式即可。', 'ok');
    } else {
      S.slotPromptOpen = true;
      S.html.panels = null; pr.paintPanels();
      showToast('已展开提示词文本框，请全选复制');
    }
  };

  const openForm = (existing) => {
    if (existing) {
      S.slotForm = {
        mode: 'edit', id: existing.id, name: existing.name || existing.id,
        desc: existing.desc || '', code: existing.code || '', err: '',
      };
    } else {
      S.slotForm = {
        mode: 'new', id: '', name: '', desc: '',
        code: (S.slotsMeta && S.slotsMeta.template) || '', err: '',
      };
    }
    S.html.panels = null; pr.paintPanels();
  };

  const readFormFromDom = () => {
    const box = S.el.panels;
    if (!box || !S.slotForm) return S.slotForm;
    const g = (sel) => { const el = box.querySelector(sel); return el ? el.value : ''; };
    if (S.slotForm.mode === 'new') S.slotForm.id = g('[data-slot-f="id"]').trim();
    S.slotForm.name = g('[data-slot-f="name"]').trim();
    S.slotForm.desc = g('[data-slot-f="desc"]').trim();
    S.slotForm.code = g('[data-slot-f="code"]');
    return S.slotForm;
  };

  const submitForm = async (andRun) => {
    const f = readFormFromDom();
    if (!f) return;
    f.err = '';
    try {
      const res = await api.post('/api/selection_slots', {
        id: f.id, name: f.name, desc: f.desc, code: f.code,
      });
      if (!S.alive) return;
      if (res && Array.isArray(res.slots)) applySlotsPayload({ slots: res.slots, ...S.slotsMeta });
      const savedId = (res && res.slot && res.slot.id) || f.id;
      S.slotForm = null;
      showToast('已保存自定义插槽：' + savedId);
      dispatchToast('已保存自定义选股插槽：' + savedId, 'success');
      setStatus('自定义选股插槽「' + savedId + '」已保存（AST 语法校验通过）。', 'ok');
      S.html.panels = null; pr.paintPanels();
      if (andRun && savedId) {
        S.slot = savedId;
        try { localStorage.setItem(LS_SLOT, savedId); } catch (e) { /* 忽略 */ }
        syncSlotBtn();
        await triggerRun(savedId);
      }
    } catch (e) {
      f.err = errText(e);
      setStatus('保存自定义插槽失败：' + f.err, 'err');
      S.html.panels = null; pr.paintPanels();
    }
  };

  const deleteCustomSlot = async (slotId) => {
    try {
      const res = await api.post('/api/selection_slots/delete', { id: slotId });
      if (!S.alive) return;
      if (res && Array.isArray(res.slots)) applySlotsPayload({ slots: res.slots, ...S.slotsMeta });
      const wasActive = S.slot === slotId;
      if (wasActive) {
        S.slot = 'default';
        try { localStorage.setItem(LS_SLOT, 'default'); } catch (e) { /* 忽略 */ }
        syncSlotBtn();
      }
      showToast('已删除插槽：' + slotId);
      dispatchToast('已删除选股插槽：' + slotId, 'info');
      setStatus('已删除自定义插槽「' + slotId + '」。', 'ok');
      if (wasActive) await load();
      S.html.panels = null; pr.paintPanels();
    } catch (e) {
      setStatus('删除插槽失败：' + errText(e), 'err');
    }
  };

  const panelHtml = () => {
    const fdir = (S.slotsMeta && S.slotsMeta.formulas_dir) || 'data/panel_v2/selection/formulas';
    const rows = (S.slots || DEFAULT_SLOT_FALLBACK).map((it) => {
      const active = it.id === S.slot;
      const running = S.slotRunning === it.id;
      const tagCls = it.kind === 'builtin_public' ? 'pub' : (it.kind === 'custom_python' ? 'cus' : '');
      const tagTxt = it.kind === 'default' ? '本机私有' : (it.kind === 'builtin_public' ? '通用选股' : '自定义 Python');
      const stat = it.has_snapshot
        ? ('快照 ' + esc(it.snapshot_date || '—') + ' · 命中 ' + (it.hits != null ? it.hits : 0) + ' 只 · 更新 ' + esc(it.generated_at || '—'))
        : '尚未生成快照（点右侧「重算」生成）';
      const acts = [];
      acts.push('<button type="button" class="sel-slot-act' + (active ? ' primary' : '') + '" data-slot-use="' + esc(it.id) + '"'
        + (active ? ' disabled' : '') + '>' + (active ? '当前使用' : '切换') + '</button>');
      if (it.runnable) {
        acts.push('<button type="button" class="sel-slot-act" data-slot-run="' + esc(it.id) + '"'
          + (S.slotRunning ? ' disabled' : '') + '>' + (running ? '重算中…' : '重算') + '</button>');
      }
      if (it.editable) {
        acts.push('<button type="button" class="sel-slot-act" data-slot-edit="' + esc(it.id) + '">编辑</button>');
        acts.push('<button type="button" class="sel-slot-act danger" data-slot-del="' + esc(it.id) + '">删除</button>');
      }
      return '<div class="sel-slot-row' + (active ? ' on' : '') + '">'
        + '<div class="sel-slot-info"><div class="sel-slot-title"><span>' + esc(it.name || it.id) + '</span>'
        + '<span class="sel-slot-tag ' + tagCls + '">' + tagTxt + '</span>'
        + '<span class="sel-slot-tag">' + esc(it.id) + '</span></div>'
        + '<div class="sel-slot-desc">' + esc(it.desc || '') + '</div>'
        + '<div class="sel-slot-stat">' + stat + '</div></div>'
        + '<div class="sel-slot-acts">' + acts.join('') + '</div></div>';
    }).join('');

    let formHtml = '';
    if (S.slotForm) {
      const f = S.slotForm;
      formHtml = '<div class="sel-slot-form">'
        + '<div class="sel-all-title"><span>' + (f.mode === 'edit' ? ('编辑自定义公式 · ' + esc(f.id)) : '新建 / 粘贴自定义 Python 公式') + '</span>'
        + '<button type="button" class="sel-mini" data-act="slot-load-tpl">载入官方模板</button></div>'
        + (f.err ? ('<div class="sel-slot-ferr">' + esc(f.err) + '</div>') : '')
        + '<div class="sel-slot-fgrid">'
        + '<div class="sel-slot-field"><label>插槽 ID（小写字母/数字/_/-）</label>'
        + '<input type="text" data-slot-f="id" placeholder="如 my_low_buy" value="' + esc(f.id) + '"' + (f.mode === 'edit' ? ' disabled' : '') + '></div>'
        + '<div class="sel-slot-field"><label>显示名称</label>'
        + '<input type="text" data-slot-f="name" placeholder="如 我的低吸策略" value="' + esc(f.name) + '"></div>'
        + '<div class="sel-slot-field"><label>简短说明（可选）</label>'
        + '<input type="text" data-slot-f="desc" placeholder="一句话描述选股条件" value="' + esc(f.desc) + '"></div></div>'
        + '<div class="sel-slot-field"><label>Python 公式代码（须定义 def evaluate(bars, ctx):，仅标准库）</label>'
        + '<textarea class="sel-slot-code" data-slot-f="code" spellcheck="false">' + esc(f.code) + '</textarea></div>'
        + '<div class="sel-slot-acts">'
        + '<button type="button" class="sel-slot-act primary" data-act="slot-save-run">保存并立即重算</button>'
        + '<button type="button" class="sel-slot-act" data-act="slot-save">仅保存</button>'
        + '<button type="button" class="sel-slot-act" data-act="slot-cancel">取消</button></div></div>';
    }

    const promptBox = S.slotPromptOpen
      ? ('<textarea class="sel-slot-prompt" readonly>' + esc((S.slotsMeta && S.slotsMeta.agent_prompt) || '') + '</textarea>')
      : '';

    const apiWarn = S.slotsApiErr
      ? '<div class="sel-slot-ferr" style="margin-bottom:8px">未连接到后端 /api/selection_slots（' + esc(S.slotsApiErr) + '）—— 请重启当前端口的面板服务后刷新页面，即可加载「本机私有」与「通用选股」双插槽。</div>'
      : '';

    return '<div class="sel-panel">'
      + '<div class="sel-panel-hd"><b>选股公式插槽设置</b><span class="n">零面板 AI 负担 · 推荐交给外部 Agent 生成标准公式脚本</span>'
      + '<span class="sel-panel-acts">'
      + '<button type="button" class="sel-mini on" data-act="slot-copy-prompt" title="复制结构化提示词给 Antigravity/WorkBuddy/Claude/ChatGPT">📋 复制外部 Agent 提示词</button>'
      + '<button type="button" class="sel-mini" data-act="slot-rescan" title="重新扫描公式目录（外部 Agent 写入 .py 后点此刷新）">↻ 扫描目录</button>'
      + '<button type="button" class="sel-mini" data-act="slot-new">+ 粘贴/新建公式</button>'
      + '<button type="button" class="sel-mini" data-act="panel-close">关闭</button></span></div>'
      + apiWarn
      + '<div class="sel-slot-guide"><span>推荐流程：点「复制外部 Agent 提示词」交给你的外部 AI，把通达信公式或思路直接写入公式目录，或将代码粘贴到下方保存。</span>'
      + '<code>' + esc(fdir) + '</code></div>'
      + promptBox
      + '<div class="sel-slot-list">' + rows + '</div>'
      + formHtml + '</div>';
  };

  const handleSlotClick = (t) => {
    const useBtn = t.closest('[data-slot-use]');
    if (useBtn) { switchSlot(useBtn.getAttribute('data-slot-use')); return true; }
    const runBtn = t.closest('[data-slot-run]');
    if (runBtn) { triggerRun(runBtn.getAttribute('data-slot-run')); return true; }
    const editBtn = t.closest('[data-slot-edit]');
    if (editBtn) { openForm(findSlot(editBtn.getAttribute('data-slot-edit'))); return true; }
    const delBtn = t.closest('[data-slot-del]');
    if (delBtn) {
      const sid = delBtn.getAttribute('data-slot-del');
      armAction(delBtn, '删除', '确认删除？', 'sel-slot-act danger', () => { deleteCustomSlot(sid); });
      return true;
    }
    const act = t.closest('[data-act]');
    if (!act) return false;
    const a = act.getAttribute('data-act');
    if (a === 'slot-menu') { openMenu(act); return true; }
    if (a === 'slot-copy-prompt') { copyAgentPrompt(); return true; }
    if (a === 'slot-rescan') {
      loadSlots().then(() => {
        if (!S.alive) return;
        showToast('已重新扫描公式目录（共 ' + (S.slots || []).length + ' 个插槽）');
        S.html.panels = null; pr.paintPanels();
      });
      return true;
    }
    if (a === 'slot-new') { openForm(null); return true; }
    if (a === 'slot-load-tpl' && S.slotForm) {
      readFormFromDom();
      S.slotForm.code = (S.slotsMeta && S.slotsMeta.template) || '';
      S.html.panels = null; pr.paintPanels();
      return true;
    }
    if (a === 'slot-save') { submitForm(false); return true; }
    if (a === 'slot-save-run') { submitForm(true); return true; }
    if (a === 'slot-cancel') { S.slotForm = null; S.html.panels = null; pr.paintPanels(); return true; }
    return false;
  };

  const destroy = () => {
    closeMenu();
    stopPoll();
  };

  return { loadSlots, applySlotsPayload, syncSlotBtn, panelHtml, handleSlotClick, closeMenu, destroy };
}
