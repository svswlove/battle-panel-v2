// 选股卡公式插槽切换器（顶栏分裂胶囊 + 下拉菜单 + ⚙ 内联插槽设置面板）
import { esc, errText, dispatchToast, mountAnchoredMenu } from './cells.js';

export const LS_SLOT = 'sel_slot_v1';
const SLOT_POLL_MS = 3500, SLOT_POLL_MAX = 75, DEFAULT_FDIR = 'data/panel_v2/selection/formulas';
const DEFAULT_SLOT_FALLBACK = [{ id: 'default', name: '本机私有', kind: 'default', desc: '读取本机主力选股快照（data/panel/selection_latest.json）', builtin: true, runnable: false, editable: false }];
const BDR = 'border:var(--border-w) var(--border-style) var(--border-color)';

export const SLOTS_CSS = [
  `.sel-slot-ctrl{display:inline-flex;align-items:stretch;height:28px;border-radius:var(--radius-sm);overflow:hidden;${BDR};background:var(--card);transition:border-color var(--fx-fast) var(--ease-out),box-shadow var(--fx-fast) var(--ease-out)}.sel-slot-ctrl.is-alt{border-color:color-mix(in srgb,var(--accent) 62%,var(--border-color))}.sel-slot-ctrl.open{border-color:var(--accent);box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 20%,transparent)}`,
  '.sel-slot-btn,.sel-slot-cfg{display:inline-flex;align-items:center;gap:4px;border:0;background:transparent;color:var(--fg);font-family:inherit;font-size:0.72rem;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-out),color var(--fx-fast) var(--ease-out),transform var(--fx-fast) var(--ease-out)}.sel-slot-btn{padding:0 9px}.sel-slot-cfg{padding:0 8px;border-left:1px solid var(--line-soft);color:var(--dim)}.sel-slot-btn:hover,.sel-slot-cfg:hover,.sel-slot-item:hover{background:var(--card2);color:var(--fg-strong)}',
  '.sel-slot-ctrl.is-alt .sel-slot-btn,.sel-slot-cfg.open,.sel-slot-item.on{background:var(--accent-bg);color:var(--accent-ink,var(--accent));font-weight:600}.sel-slot-btn:focus-visible,.sel-slot-cfg:focus-visible,.sel-slot-item:focus-visible,.sel-slot-act:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}.sel-slot-btn:active,.sel-slot-cfg:active,.sel-slot-act:active{transform:scale(.97)}.sel-slot-pop{min-width:250px;max-width:340px}',
  '.sel-slot-item{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;border:0;background:transparent;color:var(--fg);font-family:inherit;font-size:0.73rem;text-align:left;padding:6px 8px;border-radius:var(--radius-sm);cursor:pointer;transition:background var(--fx-fast) var(--ease-out),color var(--fx-fast) var(--ease-out)}.sel-slot-imeta,.sel-slot-stat{font-size:0.66rem;color:var(--dim);font-weight:400;font-variant-numeric:tabular-nums}',
  '.sel-slot-guide,.sel-slot-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}.sel-slot-guide{margin-bottom:8px;font-size:0.7rem;color:var(--dim)}.sel-slot-guide code{font-family:var(--font-mono);color:var(--fg);font-size:0.67rem;word-break:break-all}.sel-slot-list,.sel-slot-info,.sel-slot-field,.sel-slot-form{display:flex;flex-direction:column}.sel-slot-list{gap:6px}.sel-slot-info{gap:2px;min-width:200px;flex:1 1 260px}.sel-slot-field{gap:3px}',
  '.sel-slot-row.on{border-color:color-mix(in srgb,var(--accent) 55%,var(--border-color));background:color-mix(in srgb,var(--accent-bg) 42%,var(--card2))}.sel-slot-title{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:0.76rem;color:var(--fg-strong);font-weight:600}.sel-slot-tag{display:inline-flex;align-items:center;padding:0 6px;height:17px;border-radius:var(--radius-pill);font-size:0.65rem;font-weight:500;background:var(--card);color:var(--dim);border:1px solid var(--line-soft)}.sel-slot-tag.pub{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent) 35%,transparent)}.sel-slot-tag.cus{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 38%,transparent)}',
  `.sel-slot-desc{font-size:0.69rem;color:var(--dim);line-height:1.45}.sel-slot-acts{display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap}.sel-slot-act{display:inline-flex;align-items:center;justify-content:center;height:25px;padding:0 9px;border-radius:var(--radius-sm);${BDR};background:var(--card);color:var(--fg);font-family:inherit;font-size:0.7rem;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-out),border-color var(--fx-fast) var(--ease-out),color var(--fx-fast) var(--ease-out),transform var(--fx-fast) var(--ease-out)}`,
  '.sel-slot-act:hover:not(:disabled){background:var(--card2);border-color:color-mix(in srgb,var(--accent) 50%,var(--border-color))}.sel-slot-act.primary{background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 55%,var(--border-color));color:var(--accent-ink,var(--accent));font-weight:600}.sel-slot-act.danger{color:var(--danger-ink,var(--danger));border-color:color-mix(in srgb,var(--danger-solid) 45%,var(--border-color))}.sel-slot-act.armed{background:var(--warn-bg);border-color:var(--warn-solid);color:var(--warn-ink,var(--warn));font-weight:600}.sel-slot-act:disabled{opacity:.48;cursor:not-allowed}',
  `.sel-slot-form{margin-top:9px;padding:10px 12px;border-radius:var(--radius-sm);background:var(--card);border:1px solid color-mix(in srgb,var(--accent) 36%,var(--border-color));gap:7px}.sel-slot-fgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px}.sel-slot-field label{font-size:0.68rem;color:var(--dim)}.sel-slot-field input,.sel-slot-code,.sel-slot-prompt{width:100%;box-sizing:border-box;background:var(--card2);color:var(--fg);${BDR};border-radius:var(--radius-sm);padding:6px 8px;font-family:inherit;font-size:0.72rem;outline:none}.sel-slot-field input:focus,.sel-slot-code:focus,.sel-slot-prompt:focus{border-color:var(--accent)}`,
  '.sel-slot-code,.sel-slot-prompt{font-family:var(--font-mono);resize:vertical;line-height:1.45}.sel-slot-code{min-height:175px;white-space:pre;tab-size:4}.sel-slot-prompt{min-height:130px;margin-top:6px}.sel-slot-ferr{font-size:0.7rem;color:var(--danger-ink,var(--danger));background:var(--danger-bg);padding:5px 8px;border-radius:var(--radius-sm)}',
  'html[data-userfx="off"] .sel-slot-pop{animation:none}html[data-userfx="off"] .sel-slot-ctrl,html[data-userfx="off"] .sel-slot-btn,html[data-userfx="off"] .sel-slot-cfg,html[data-userfx="off"] .sel-slot-item,html[data-userfx="off"] .sel-slot-act{transition:none}html[data-userfx="off"] .sel-slot-btn:active,html[data-userfx="off"] .sel-slot-cfg:active,html[data-userfx="off"] .sel-slot-act:active{transform:none}@media (prefers-reduced-motion: reduce){.sel-slot-pop{animation:none}.sel-slot-ctrl,.sel-slot-btn,.sel-slot-cfg,.sel-slot-item,.sel-slot-act{transition:none}.sel-slot-btn:active,.sel-slot-cfg:active,.sel-slot-act:active{transform:none}}',
].join('\n');

export const readActiveSlot = () => { try { const v = String(localStorage.getItem(LS_SLOT) || '').trim(); return /^[a-z0-9][a-z0-9_-]{0,31}$/.test(v) ? v : 'default'; } catch (e) { return 'default'; } };
export function buildSlotTopControl(div, btn) {
  const slotCtrl = div('sel-slot-ctrl');
  const btnSlot = btn('sel-slot-btn', '插槽 · 本机私有 ▾', { 'data-act': 'slot-menu', title: '一键切换选股公式插槽（本机私有 / 通用选股 / 自定义公式）', 'aria-expanded': 'false' });
  const btnSlotCfg = btn('sel-slot-cfg', '⚙', { 'data-panel': 'slots', title: '选股公式插槽设置（复制外部 Agent 提示词 / 扫描目录 / 管理自定义公式）', 'aria-label': '选股公式插槽设置' });
  slotCtrl.append(btnSlot, btnSlotCfg);
  return { slotCtrl, btnSlot, btnSlotCfg };
}
export function createSlotsController({ S, api, div, showToast, setStatus, load, armAction, pr, tb }) {
  let unmountMenu = null, pollTimer = null;
  Object.assign(S, { slots: DEFAULT_SLOT_FALLBACK.slice(), slotsMeta: { formulas_dir: DEFAULT_FDIR, template: '', agent_prompt: '' }, slotsApiErr: '', slotForm: null, slotPromptOpen: false, slotRunning: '' });
  const findSlot = (id) => (S.slots || []).find((x) => x.id === id) || null, repaintPanel = () => { S.html.panels = null; pr.paintPanels(); };
  const persistSlot = (id) => { S.slot = id; try { localStorage.setItem(LS_SLOT, id); } catch (e) { /* ignore */ } }, stopPoll = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };
  const syncSlotBtn = () => {
    const cur = findSlot(S.slot) || { id: S.slot || 'default', name: S.slot === 'public_classic' ? '通用选股' : '本机私有' };
    if (S.el.slotCtrl) { S.el.slotCtrl.classList.toggle('is-alt', cur.id !== 'default'); S.el.slotCtrl.classList.toggle('open', !!unmountMenu || S.panel === 'slots'); }
    if (S.el.btnSlot) { S.el.btnSlot.textContent = `插槽 · ${cur.name} ▾`; S.el.btnSlot.setAttribute('aria-expanded', unmountMenu ? 'true' : 'false'); }
    if (S.el.btnSlotCfg) S.el.btnSlotCfg.classList.toggle('open', S.panel === 'slots');
  };

  const applySlotsPayload = (res) => {
    if (!res || res.__error) { if (res && res.__error) S.slotsApiErr = String(res.__error); return; }
    if (!Array.isArray(res.slots) || !res.slots.length) return;
    S.slotsApiErr = ''; S.slots = res.slots;
    S.slotsMeta = { formulas_dir: String(res.formulas_dir || DEFAULT_FDIR), template: String(res.template || ''), agent_prompt: String(res.agent_prompt || '') };
    if (!findSlot(S.slot)) persistSlot('default');
    syncSlotBtn();
  };
  const loadSlots = async () => { const res = await api.get('/api/selection_slots').catch((e) => ({ __error: errText(e) })); if (S.alive) applySlotsPayload(res); return res; };
  const closeMenu = () => { if (unmountMenu) { unmountMenu(); unmountMenu = null; } if (S.alive) syncSlotBtn(); };
  const toastBoth = (t, kind = 'info', dText = t) => { showToast(t); dispatchToast(dText, kind); };

  const switchSlot = async (slotId) => {
    const next = String(slotId || 'default').trim() || 'default';
    closeMenu(); persistSlot(next); syncSlotBtn();
    const label = ((findSlot(next) || {}).name) || next;
    toastBoth(`已切换插槽：${label}`, 'info', `已切换选股插槽：${label}`);
    await load();
    if (S.panel === 'slots') repaintPanel();
  };

  const openMenu = (anchor) => {
    if (unmountMenu) return closeMenu();
    const m = div('sel-menu sel-slot-pop');
    const items = (S.slots || DEFAULT_SLOT_FALLBACK).map((it) => {
      const on = it.id === S.slot, metaTxt = it.has_snapshot ? `${it.snapshot_date || '—'} · ${it.hits != null ? it.hits : 0}只` : '未计算';
      return `<button type="button" class="sel-slot-item${on ? ' on' : ''}" data-slot-pick="${esc(it.id)}"><span>${on ? '✓ ' : ''}${esc(it.name || it.id)}</span><span class="sel-slot-imeta">${esc(metaTxt)}</span></button>`;
    }).join('');
    m.innerHTML = `<div class="sel-menu-h">切换选股公式插槽<span class="sel-menu-sub">一键对照本机私有与通用选股 / 自定义公式</span></div>${S.slotsApiErr ? '<div class="sel-slot-ferr" style="margin-bottom:6px">未连接到插槽后端接口（请先重启对应端口的面板服务后再刷新页面）</div>' : ''}${items}`
      + '<div class="sel-menu-f"><button type="button" class="sel-btn primary" data-slot-open-cfg="1">⚙ 管理插槽 / 复制 Agent 提示词</button></div>';
    m.addEventListener('click', (ev) => {
      const pick = ev.target && ev.target.closest && ev.target.closest('[data-slot-pick]');
      if (pick) { ev.stopPropagation(); switchSlot(pick.getAttribute('data-slot-pick')); return; }
      if (ev.target && ev.target.closest && ev.target.closest('[data-slot-open-cfg]')) { ev.stopPropagation(); closeMenu(); S.panel = 'slots'; repaintPanel(); tb.paintTop(); }
    });
    unmountMenu = mountAnchoredMenu(m, anchor, 48, closeMenu, anchor); syncSlotBtn();
  };

  const triggerRun = async (slotId) => {
    if (S.slotRunning) return showToast(`正在重算 ${S.slotRunning}，请稍候`);
    const before = ((findSlot(slotId) || {}).generated_at) || '';
    S.slotRunning = slotId; repaintPanel();
    const res = await api.post('/api/shell/run-script', { name: `selection_slot:${slotId}` }).catch((e) => ({ __error: errText(e) }));
    if (!S.alive) return;
    if ((res && res.__error) || (res && res.ok === false && res.reason !== 'busy')) {
      S.slotRunning = ''; setStatus(`触发插槽重算失败：${res.__error || res.detail || JSON.stringify(res)}`, 'err'); return repaintPanel();
    }
    const nm = ((findSlot(slotId) || {}).name) || slotId;
    setStatus(`插槽「${nm}」后台重算已启动，完成后自动刷新（约 20~45 秒）。`, 'ok');
    toastBoth(`正在后台重算：${nm}`, 'info', `正在后台重算插槽：${nm}`);
    stopPoll();
    let ticks = 0;
    pollTimer = setInterval(async () => {
      if (!S.alive || ++ticks > SLOT_POLL_MAX) { stopPoll(); S.slotRunning = ''; if (S.alive && S.panel === 'slots') repaintPanel(); return; }
      await loadSlots();
      const cur = findSlot(slotId), after = (cur && cur.generated_at) || '';
      if (after && after !== before) {
        stopPoll(); S.slotRunning = '';
        setStatus(`插槽「${nm}」重算完成（${after}，命中 ${cur.hits || 0} 只）。`, 'ok');
        toastBoth(`重算完成：${nm}`, 'success', `插槽重算完成：${nm}`);
        if (S.slot === slotId) await load();
        if (S.panel === 'slots') repaintPanel();
      }
    }, SLOT_POLL_MS);
  };

  const copyAgentPrompt = async () => {
    const prompt = (S.slotsMeta && S.slotsMeta.agent_prompt) || '';
    if (!prompt) return showToast('提示词尚未就绪，请先点「扫描目录」');
    let copied = false;
    try { if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(prompt); copied = true; } } catch (e) { copied = false; }
    if (copied) {
      toastBoth('已复制外部 Agent 提示词，直接粘贴给 AI 即可', 'success', '已复制外部 Agent 提示词');
      setStatus('已复制外部 Agent 提示词：贴给 Claude/Antigravity/WorkBuddy/ChatGPT 并附上你的通达信公式即可。', 'ok');
    } else { S.slotPromptOpen = true; repaintPanel(); showToast('已展开提示词文本框，请全选复制'); }
  };

  const openForm = (existing) => {
    S.slotForm = existing ? { mode: 'edit', id: existing.id, name: existing.name || existing.id, desc: existing.desc || '', code: existing.code || '', err: '' }
      : { mode: 'new', id: '', name: '', desc: '', code: (S.slotsMeta && S.slotsMeta.template) || '', err: '' };
    repaintPanel();
  };
  const readFormFromDom = () => {
    const box = S.el.panels;
    if (!box || !S.slotForm) return S.slotForm;
    const g = (k) => (box.querySelector(`[data-slot-f="${k}"]`) || {}).value || '';
    if (S.slotForm.mode === 'new') S.slotForm.id = g('id').trim();
    return Object.assign(S.slotForm, { name: g('name').trim(), desc: g('desc').trim(), code: g('code') });
  };
  const submitForm = async (andRun) => {
    const f = readFormFromDom();
    if (!f) return;
    f.err = '';
    try {
      const res = await api.post('/api/selection_slots', { id: f.id, name: f.name, desc: f.desc, code: f.code });
      if (!S.alive) return;
      if (res && Array.isArray(res.slots)) applySlotsPayload({ slots: res.slots, ...S.slotsMeta });
      const savedId = (res && res.slot && res.slot.id) || f.id;
      S.slotForm = null;
      toastBoth(`已保存自定义插槽：${savedId}`, 'success', `已保存自定义选股插槽：${savedId}`);
      setStatus(`自定义选股插槽「${savedId}」已保存（AST 语法校验通过）。`, 'ok'); repaintPanel();
      if (andRun && savedId) { persistSlot(savedId); syncSlotBtn(); await triggerRun(savedId); }
    } catch (e) { f.err = errText(e); setStatus(`保存自定义插槽失败：${f.err}`, 'err'); repaintPanel(); }
  };
  const deleteCustomSlot = async (slotId) => {
    try {
      const res = await api.post('/api/selection_slots/delete', { id: slotId });
      if (!S.alive) return;
      if (res && Array.isArray(res.slots)) applySlotsPayload({ slots: res.slots, ...S.slotsMeta });
      const wasActive = S.slot === slotId;
      if (wasActive) { persistSlot('default'); syncSlotBtn(); }
      toastBoth(`已删除插槽：${slotId}`, 'info', `已删除选股插槽：${slotId}`);
      setStatus(`已删除自定义插槽「${slotId}」。`, 'ok');
      if (wasActive) await load();
      repaintPanel();
    } catch (e) { setStatus(`删除插槽失败：${errText(e)}`, 'err'); }
  };

  const panelHtml = () => {
    const fdir = (S.slotsMeta && S.slotsMeta.formulas_dir) || DEFAULT_FDIR, f = S.slotForm;
    const rows = (S.slots || DEFAULT_SLOT_FALLBACK).map((it) => {
      const active = it.id === S.slot, tagCls = it.kind === 'builtin_public' ? 'pub' : (it.kind === 'custom_python' ? 'cus' : '');
      const tagTxt = it.kind === 'default' ? '本机私有' : (it.kind === 'builtin_public' ? '通用选股' : '自定义 Python');
      const stat = it.has_snapshot ? `快照 ${esc(it.snapshot_date || '—')} · 命中 ${it.hits != null ? it.hits : 0} 只 · 更新 ${esc(it.generated_at || '—')}` : '尚未生成快照（点右侧「重算」生成）';
      const acts = [
        `<button type="button" class="sel-slot-act${active ? ' primary' : ''}" data-slot-use="${esc(it.id)}"${active ? ' disabled' : ''}>${active ? '当前使用' : '切换'}</button>`,
        ...(it.runnable ? [`<button type="button" class="sel-slot-act" data-slot-run="${esc(it.id)}"${S.slotRunning ? ' disabled' : ''}>${S.slotRunning === it.id ? '重算中…' : '重算'}</button>`] : []),
        ...(it.editable ? [`<button type="button" class="sel-slot-act" data-slot-edit="${esc(it.id)}">编辑</button>`, `<button type="button" class="sel-slot-act danger" data-slot-del="${esc(it.id)}">删除</button>`] : []),
      ].join('');
      return `<div class="sel-slot-row${active ? ' on' : ''}"><div class="sel-slot-info"><div class="sel-slot-title"><span>${esc(it.name || it.id)}</span><span class="sel-slot-tag ${tagCls}">${tagTxt}</span><span class="sel-slot-tag">${esc(it.id)}</span></div><div class="sel-slot-desc">${esc(it.desc || '')}</div><div class="sel-slot-stat">${stat}</div></div><div class="sel-slot-acts">${acts}</div></div>`;
    }).join('');
    const formHtml = f ? `<div class="sel-slot-form"><div class="sel-all-title"><span>${f.mode === 'edit' ? `编辑自定义公式 · ${esc(f.id)}` : '新建 / 粘贴自定义 Python 公式'}</span><button type="button" class="sel-mini" data-act="slot-load-tpl">载入官方模板</button></div>${f.err ? `<div class="sel-slot-ferr">${esc(f.err)}</div>` : ''}<div class="sel-slot-fgrid"><div class="sel-slot-field"><label>插槽 ID（小写字母/数字/_/-）</label><input type="text" data-slot-f="id" placeholder="如 my_low_buy" value="${esc(f.id)}"${f.mode === 'edit' ? ' disabled' : ''}></div><div class="sel-slot-field"><label>显示名称</label><input type="text" data-slot-f="name" placeholder="如 我的低吸策略" value="${esc(f.name)}"></div><div class="sel-slot-field"><label>简短说明（可选）</label><input type="text" data-slot-f="desc" placeholder="一句话描述选股条件" value="${esc(f.desc)}"></div></div><div class="sel-slot-field"><label>Python 公式代码（须定义 def evaluate(bars, ctx):，仅标准库）</label><textarea class="sel-slot-code" data-slot-f="code" spellcheck="false">${esc(f.code)}</textarea></div><div class="sel-slot-acts"><button type="button" class="sel-slot-act primary" data-act="slot-save-run">保存并立即重算</button><button type="button" class="sel-slot-act" data-act="slot-save">仅保存</button><button type="button" class="sel-slot-act" data-act="slot-cancel">取消</button></div></div>` : '';
    return `<div class="sel-panel"><div class="sel-panel-hd"><b>选股公式插槽设置</b><span class="n">零面板 AI 负担 · 推荐交给外部 Agent 生成标准公式脚本</span><span class="sel-panel-acts"><button type="button" class="sel-mini on" data-act="slot-copy-prompt" title="复制结构化提示词给 Antigravity/WorkBuddy/Claude/ChatGPT">📋 复制外部 Agent 提示词</button><button type="button" class="sel-mini" data-act="slot-rescan" title="重新扫描公式目录（外部 Agent 写入 .py 后点此刷新）">↻ 扫描目录</button><button type="button" class="sel-mini" data-act="slot-new">+ 粘贴/新建公式</button><button type="button" class="sel-mini" data-act="panel-close">关闭</button></span></div>${S.slotsApiErr ? `<div class="sel-slot-ferr" style="margin-bottom:8px">未连接到后端 /api/selection_slots（${esc(S.slotsApiErr)}）—— 请重启当前端口的面板服务后刷新页面，即可加载「本机私有」与「通用选股」双插槽。</div>` : ''}<div class="sel-slot-guide"><span>推荐流程：点「复制外部 Agent 提示词」交给你的外部 AI，把通达信公式或思路直接写入公式目录，或将代码粘贴到下方保存。</span><code>${esc(fdir)}</code></div>${S.slotPromptOpen ? `<textarea class="sel-slot-prompt" readonly>${esc((S.slotsMeta && S.slotsMeta.agent_prompt) || '')}</textarea>` : ''}<div class="sel-slot-list">${rows}</div>${formHtml}</div>`;
  };

  const handleSlotClick = (t) => {
    const useBtn = t.closest('[data-slot-use]'); if (useBtn) { switchSlot(useBtn.getAttribute('data-slot-use')); return true; }
    const runBtn = t.closest('[data-slot-run]'); if (runBtn) { triggerRun(runBtn.getAttribute('data-slot-run')); return true; }
    const editBtn = t.closest('[data-slot-edit]'); if (editBtn) { openForm(findSlot(editBtn.getAttribute('data-slot-edit'))); return true; }
    const delBtn = t.closest('[data-slot-del]'); if (delBtn) { const sid = delBtn.getAttribute('data-slot-del'); armAction(delBtn, '删除', '确认删除？', 'sel-slot-act danger', () => deleteCustomSlot(sid)); return true; }
    const act = t.closest('[data-act]'), fn = act && {
      'slot-menu': () => openMenu(act), 'slot-copy-prompt': copyAgentPrompt, 'slot-new': () => openForm(null),
      'slot-rescan': () => loadSlots().then(() => { if (S.alive) { showToast(`已重新扫描公式目录（共 ${(S.slots || []).length} 个插槽）`); repaintPanel(); } }),
      'slot-load-tpl': () => { if (S.slotForm) { readFormFromDom(); S.slotForm.code = (S.slotsMeta && S.slotsMeta.template) || ''; repaintPanel(); } },
      'slot-save': () => submitForm(false), 'slot-save-run': () => submitForm(true), 'slot-cancel': () => { S.slotForm = null; repaintPanel(); },
    }[act.getAttribute('data-act')];
    return fn ? (fn(), true) : false;
  };
  return { loadSlots, applySlotsPayload, syncSlotBtn, panelHtml, handleSlotClick, closeMenu, destroy: () => { closeMenu(); stopPoll(); } };
}
