// v2_notes_panel.js — 标注清单 + 全生命周期追踪（2026-10-27）
//
// 解决的问题：`v2_note.js` 只能在**当前页**画 pin，写完的意见散在
// engine/state/ui_notes.json 里没人看得见全貌，更没法推进（谁接了、改到哪、验收没有）。
// 本文件是标注的**看板**：按页面分组列出全部标注，四条动作推进阶段，history 可追溯。
//
// 职责边界（重要）：
//   · 写口只有后端 `POST /api/ui_notes/stage`（ops 0.3.2）。本文件**不写盘**、不算 stats，
//     头部数字一律用响应里的 `stats`（唯一权威）；断网时退化为「按本地 notes 现算」并标注。
//   · 点选/新建标注仍在 v2_note.js，本文件不改它、不接管它的按钮与 pin。
//   · 壳层组件：节点挂 body，类名 np- 前缀，`data-np` 标记（v2_note 的 pickAt 会跳过
//     `[data-un]`，np- 不是 un- 前缀，故必须另带 data-np，见 CSS 段的 scrim/层级说明）。
//
// 分组口径：note.page。`v2:card:<卡 key>` = v2 卡页（卡名向壳要，拿不到显示 key）；
// `v2:` 其它 = 整壳页；其余 = 旧页（旧页已退役，只标记、不定位、不导航）。
//
// 阶段：open → doing → fixed → verified，另有 rejected（从 doing/fixed 直接驳回）。
// 已完成 = verified/rejected；doing/fixed 仍未完成（v2_note 的 pin 继续画）——与后端
// `CLOSED_STAGES` 逐字一致，这里重写一份是为了**不 fetch 后端也能算进度条**。
//
// 并发：每个动作都带 `expected=<展开时的 stage>`；后端 409 说明别人先动过，
// 此时提示「阶段已变化，已刷新」并整表重拉（绝不拿旧 stage 硬写，那会把别人的流转覆盖掉）。
//
// 出口：`window.__v2NotesPanel` + ES 默认导出。壳侧只做接线（见 shell.js::bindNotesPanel）：
// 传进来 selectCard（跨卡定位）、cardKey（当前卡）、cardTitle（page→卡名）。

'use strict';

import {
  buildDrawerDom,
  renderStatsView,
  renderChipsView,
  renderListView,
  renderFootView,
  findTarget,
  flash,
  sleep,
  confirmDelete,
  createPanelEventHandlers,
  createPanelVisibility,
} from './v2_notes_panel_view.js';

const API_LIST = '/api/ui_notes/list';
const API_STAGE = '/api/ui_notes/stage';
// 2026-11-06（P6）：删除。单条 delete 带 expected；批量 purge 只许 closed 阶段 + 条数校验。
const API_DELETE = '/api/ui_notes/delete';
const API_PURGE = '/api/ui_notes/purge';
const BY = '01';                       // 处理人签名：写进 history.by 与 owner
const OWN_ATTR = 'data-np';            // 自家节点标记（与 v2_note 的 data-un 并列，互不干扰）
const PAGE_PREFIX = 'v2:';
const CARD_PREFIX = 'v2:card:';
const TONE_SLOT = 600;

const STAGES = ['open', 'doing', 'fixed', 'verified', 'rejected'];
const CLOSED = ['verified', 'rejected'];
const LABELS = { open: '待处理', doing: '处理中', fixed: '已修复', verified: '已验证', rejected: '驳回' };
const PROGRESS = ['open', 'doing', 'fixed', 'verified'];

// ---------------------------------------------------------------- 纯函数（可单测，不碰 DOM）

function stageOf(note) {
  const raw = note && typeof note === 'object' ? String(note.stage || '').trim() : '';
  if (STAGES.indexOf(raw) >= 0) return raw;
  if (!note || typeof note !== 'object') return 'open';
  // 老数据（本文件上线前的 35 条）：没有 stage 字段，按 status 推导。——与后端 _stage_of 同口径
  return note.status === 'resolved' ? 'verified' : 'open';
}

function stageLabel(stage) {
  return LABELS[stage] || LABELS.open;
}

function isClosed(stage) {
  return CLOSED.indexOf(stage) >= 0;
}

// page → 卡 key（只有 `v2:card:<key>` 形态是卡页；整壳/旧页都不是）
function pageCardKey(page) {
  const s = String(page || '');
  if (s.indexOf(CARD_PREFIX) !== 0) return null;
  const key = s.slice(CARD_PREFIX.length).trim();
  return key || null;
}

// 页面描述：kind = card / shell / retired；label 是人话；locate 决定「定位」按钮能不能点。
// 为什么旧页直接判 locate=false 而不是试着查一下：旧页 DOM 在 /legacy/，selector 是在另一个
// 文档里生成的，在 v2 文档里查必然落空 —— 查一次再报「元素已不存在」会把「这页已经没了」
// 说成「元素改过了」，误导。也不导航过去：旧页已退役，导航等于把主人扔进死胡同。
function pageInfo(page, titleOf) {
  const key = pageCardKey(page);
  if (key) {
    let title = '';
    if (typeof titleOf === 'function') {
      try { title = String(titleOf(key) || '').trim(); } catch (err) { title = ''; }
    }
    return { kind: 'card', key: key, label: title || key, locate: true, page: String(page || '') };
  }
  const s = String(page || '');
  if (s.indexOf(PAGE_PREFIX) === 0) {
    return { kind: 'shell', key: null, label: '整壳页面', locate: true, page: s };
  }
  return { kind: 'retired', key: null, label: '旧页已退役', locate: false, page: s || '(未标页)' };
}

function tsOf(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/.exec(String(text || '').trim());
  if (!m) return null;
  return { y: +m[1], mo: +m[2], d: +m[3], h: +m[4], mi: +m[5], s: +(m[6] || 0) };
}

function sortKey(text) {
  const t = tsOf(text);
  if (!t) return '';                                  // 解析不了排最后（空串 < 任何日期串）
  return t.y + '-' + String(t.mo).padStart(2, '0') + '-' + String(t.d).padStart(2, '0')
    + ' ' + String(t.h).padStart(2, '0') + ':' + String(t.mi).padStart(2, '0')
    + ':' + String(t.s).padStart(2, '0');
}

function fmtTime(text) {
  const raw = String(text || '').trim();
  if (!raw) return '';
  const t = tsOf(raw);
  if (!t) return raw;                                 // 手写的怪格式原样显示，不猜
  const p2 = (n) => String(n).padStart(2, '0');
  return p2(t.mo) + '-' + p2(t.d) + ' ' + p2(t.h) + ':' + p2(t.mi);
}

function refKind(ref) {
  const s = String(ref || '').trim();
  if (!s) return '';
  if (/^https?:\/\//i.test(s)) return 'url';
  // 仓库相对路径 / Windows 绝对路径：至少一段分隔符，且不含空白（有空白更像随口一句说明）
  if (/^[A-Za-z]:[\\/]\S+$/.test(s)) return 'path';
  if (/^[\w.\-\u4e00-\u9fa5]+([\\/][^\s]+)+$/.test(s)) return 'path';
  return '';
}

function fmtHistory(history) {
  const list = Array.isArray(history) ? history : [];
  const out = [];
  for (const h of list) {
    if (!h || typeof h !== 'object') continue;
    const from = String(h.from || '');
    const to = String(h.to || '');
    out.push({
      at: fmtTime(h.at),
      by: String(h.by || '').trim() || '（未记）',
      from: LABELS[from] || from || '—',
      to: LABELS[to] || to || '—',
      note: String(h.note || ''),
      ref: String(h.ref || ''),
      refKind: refKind(h.ref),
    });
  }
  return out;
}

function groupNotes(notes, titleOf) {
  const rows = (Array.isArray(notes) ? notes : []).filter((x) => x && typeof x === 'object');
  const bucket = new Map();
  for (const note of rows) {
    const page = String(note.page || '');
    if (!bucket.has(page)) bucket.set(page, []);
    bucket.get(page).push(note);
  }
  const groups = [];
  for (const [page, list] of bucket) {
    list.sort((a, b) => sortKey(b.created_at).localeCompare(sortKey(a.created_at)));
    const info = pageInfo(page, titleOf);
    groups.push(Object.assign(info, {
      page: page,
      notes: list,
      newest: sortKey(list.length ? list[0].created_at : ''),
    }));
  }
  // 活跃页（v2 卡 + 整壳）按最近活跃倒序；退役页整体沉底，内部同样按最新在前。
  groups.sort((a, b) => {
    const ar = a.kind === 'retired' ? 1 : 0;
    const br = b.kind === 'retired' ? 1 : 0;
    if (ar !== br) return ar - br;
    return b.newest.localeCompare(a.newest) || a.page.localeCompare(b.page);
  });
  return groups;
}

function visibleNotes(notes, filter) {
  const f = filter || {};
  const stage = f.stage && f.stage !== 'all' ? f.stage : '';
  const q = String(f.query || '').trim().toLowerCase();
  const titleOf = f.titleOf;
  return (Array.isArray(notes) ? notes : []).filter((note) => {
    if (!note || typeof note !== 'object') return false;
    if (stage && stageOf(note) !== stage) return false;
    if (!q) return true;
    const page = String(note.page || '');
    const hay = [
      note.text, note.elem, note.id, page,
      pageCardKey(page) || '',
      (typeof titleOf === 'function' ? safeTitle(titleOf, pageCardKey(page)) : ''),
    ].join('\u0001').toLowerCase();
    return hay.indexOf(q) >= 0;
  });
}

function safeTitle(titleOf, key) {
  if (!key || typeof titleOf !== 'function') return '';
  try { return String(titleOf(key) || ''); } catch (err) { return ''; }
}

function countStats(notes) {
  const by_stage = {};
  for (const s of STAGES) by_stage[s] = 0;
  let total = 0;
  for (const note of Array.isArray(notes) ? notes : []) {
    if (!note || typeof note !== 'object') continue;
    total += 1;
    by_stage[stageOf(note)] += 1;
  }
  return {
    total: total,
    open: STAGES.filter((s) => !isClosed(s)).reduce((sum, s) => sum + by_stage[s], 0),
    by_stage: by_stage,
  };
}

// 下一动作表：任务书逐条映射。kind 决定按钮样式（primary / danger / plain），
// 不靠「第几个按钮」猜——样式与语义分离，改顺序不会改危险色。
const ACTIONS = {
  open: [{ to: 'doing', label: '开始处理', kind: 'primary' }],
  doing: [
    { to: 'fixed', label: '已修复', kind: 'primary' },
    { to: 'rejected', label: '驳回', kind: 'danger' },
  ],
  fixed: [
    { to: 'verified', label: '验收通过', kind: 'primary' },
    { to: 'doing', label: '退回处理', kind: 'plain' },
    { to: 'rejected', label: '驳回', kind: 'danger' },
  ],
  verified: [{ to: 'open', label: '重新打开', kind: 'plain' }],
  rejected: [{ to: 'open', label: '重新打开', kind: 'plain' }],
};

function actionsFor(stage) {
  const list = ACTIONS[stage];
  return (list || ACTIONS.open).map((a) => Object.assign({}, a));
}

// 四段进度条：done（已过）/ current（当前）/ todo / rejected（末段红色分支）
// rejected 不是第五段而是末段的另一种结局：前三段都已走完（有人接过、改过），末段变红。
function progressOf(stage) {
  const cur = stage || 'open';
  const at = PROGRESS.indexOf(cur);
  return PROGRESS.map((key, i) => {
    let state = 'todo';
    if (cur === 'rejected') state = i === PROGRESS.length - 1 ? 'rejected' : 'done';
    else if (i < at) state = 'done';
    else if (i === at) state = 'current';
    return { key: key, label: state === 'rejected' ? LABELS.rejected : LABELS[key], state: state };
  });
}

function stageBody(note, to, extra) {
  if (STAGES.indexOf(String(to || '')) < 0) {
    throw new Error('非法目标阶段：' + String(to));
  }
  const e = extra || {};
  return {
    id: String((note && note.id) || ''),
    to: String(to),
    expected: stageOf(note),
    by: BY,
    note: String(e.note || '').trim(),
    ref: String(e.ref || '').trim(),
  };
}

// ---------------------------------------------------------------- 状态

const st = {
  inited: false,
  btn: null,
  drawer: null,
  scrim: null,
  listEl: null,
  statsEl: null,
  chipsEl: null,
  inputEl: null,
  notes: [],
  stats: null,          // 后端权威；null = 还没拿到
  filter: { stage: 'all', query: '' },
  open: true,           // 展开态（Set<id>）
  expanded: new Set(),
  drafts: {},           // id -> {note, ref}：重渲染不丢已填的说明
  pending: new Set(),   // 正在提交的 note id
  errs: {},             // id -> 错误文案
  loading: false,
  loadErr: '',
  seq: 0,               // 竞态序号：只让最后一次刷新落地
  opts: {},
};

function renderStats() {
  renderStatsView(st, { countStats, STAGES, LABELS });
}

function renderChips() {
  renderChipsView(st, { countStats, STAGES, LABELS });
}

function noteId(note) {
  return String((note && note.id) || '');
}

function renderList() {
  renderListView(st, {
    visibleNotes, titleOf, groupNotes,
    stageOf, stageLabel, fmtTime, progressOf, fmtHistory, actionsFor, pageInfo,
  });
}

function render() {
  renderStats();
  renderChips();
  renderList();
  renderFootView(st);
}

// ---------------------------------------------------------------- 数据

async function fetchList() {
  const seq = ++st.seq;
  st.loading = true;
  st.loadErr = '';
  renderList();
  try {
    const res = await fetch(API_LIST, { cache: 'no-store', headers: { Accept: 'application/json' } });
    let data = null;
    try { data = await res.json(); } catch (err) { data = null; }
    if (seq !== st.seq) return;                       // 被后来的刷新取代
    if (!res.ok) throw new Error((data && data.detail) || ('HTTP ' + res.status));
    st.notes = Array.isArray(data && data.notes) ? data.notes : [];
    st.stats = (data && data.stats) || null;
    st.loadErr = '';
  } catch (err) {
    if (seq !== st.seq) return;
    st.loadErr = (err && err.message) ? err.message : String(err);
  } finally {
    if (seq === st.seq) {
      st.loading = false;
      render();
    }
  }
}

function applyNote(note) {
  if (!note || !note.id) return;
  const idx = st.notes.findIndex((n) => noteId(n) === String(note.id));
  if (idx >= 0) st.notes[idx] = note;
  else st.notes.push(note);
}

async function submitStage(noteId_, to) {
  const note = st.notes.find((n) => noteId(n) === noteId_);
  if (!note) { toast('标注已不在列表里，已刷新'); fetchList(); return; }
  const draft = st.drafts[noteId_] || { note: '', ref: '' };
  let body;
  try {
    body = stageBody(note, to, draft);
  } catch (err) {
    st.errs[noteId_] = err.message;
    renderList();
    return;
  }
  if (st.pending.has(noteId_)) return;
  st.pending.add(noteId_);
  delete st.errs[noteId_];
  renderList();
  try {
    const res = await fetch(API_STAGE, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
    });
    let data = null;
    try { data = await res.json(); } catch (err) { data = null; }
    if (res.status === 409) {
      // 别人先动过：不重试、不硬写。提示 + 整表重拉，让主人看到真实阶段再决定。
      toast('阶段已变化，已刷新');
      st.pending.delete(noteId_);
      await fetchList();
      return;
    }
    if (!res.ok) {
      const detail = (data && data.detail) ? data.detail : ('HTTP ' + res.status);
      throw new Error(String(detail));
    }
    if (data && data.note) applyNote(data.note);
    if (data && data.stats) st.stats = data.stats;    // 头部数字只认后端
    st.drafts[noteId_] = { note: '', ref: '' };
    st.pending.delete(noteId_);
    st.expanded.add(noteId_);                         // 刚推进的这条保持展开，能看见新 history
    render();
    toast('已更新为「' + stageLabel(to) + '」');
    fetchList();                                      // 静默全量对齐（grouping/统计口径以盘上为准）
  } catch (err) {
    st.pending.delete(noteId_);
    st.errs[noteId_] = '保存失败：' + ((err && err.message) ? err.message : String(err)) + '（可重试）';
    renderList();
    toast('保存失败：' + ((err && err.message) ? err.message : String(err)));
  }
}

async function submitDelete(noteId_) {
  const note = st.notes.find((n) => noteId(n) === noteId_);
  if (!note) { toast('标注已不在列表里，已刷新'); fetchList(); return; }
  const expect = stageOf(note);
  if (!confirmDelete('删除这条标注', String(note.text || '').slice(0, 80))) return;
  if (st.pending.has(noteId_)) return;
  st.pending.add(noteId_);
  delete st.errs[noteId_];
  renderList();
  try {
    const res = await fetch(API_DELETE, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ id: noteId_, expected: expect }),
    });
    let data = null;
    try { data = await res.json(); } catch (err) { data = null; }
    if (res.status === 409) {
      toast('阶段已变化，已刷新');
      st.pending.delete(noteId_);
      await fetchList();
      return;
    }
    if (!res.ok) throw new Error(String((data && data.detail) ? data.detail : ('HTTP ' + res.status)));
    if (data && data.stats) st.stats = data.stats;
    st.pending.delete(noteId_);
    st.expanded.delete(noteId_);
    delete st.drafts[noteId_];
    render();
    toast('已删除 1 条标注');
    fetchList();
  } catch (err) {
    st.pending.delete(noteId_);
    st.errs[noteId_] = '删除失败：' + ((err && err.message) ? err.message : String(err)) + '（可重试）';
    renderList();
    toast(st.errs[noteId_]);
  }
}

// 批量清理：只动 closed 阶段（已验证/驳回）。未完成的标注是待办，必须逐条处理。
async function submitPurge() {
  const by = (st.stats && st.stats.by_stage) || {};
  const nv = by.verified || 0;
  const nr = by.rejected || 0;
  const total = nv + nr;
  if (!total) { toast('没有已完成的标注可清理'); return; }
  if (!window.confirm('清理已完成标注？\n\n已验证 ' + nv + ' 条、驳回 ' + nr + ' 条，共 ' + total + ' 条。'
      + '\n未处理 / 处理中 / 已修复的标注不动。\n\n清理后不可撤销。')) return;
  try {
    const plan = [['verified', nv], ['rejected', nr]];
    for (const pair of plan) {
      if (!pair[1]) continue;
      const res = await fetch(API_PURGE, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ stage: pair[0], expect_count: pair[1] }),
      });
      let data = null;
      try { data = await res.json(); } catch (err) { data = null; }
      if (res.status === 409) { toast('条数已变，已刷新'); await fetchList(); return; }
      if (!res.ok) throw new Error(String((data && data.detail) ? data.detail : ('HTTP ' + res.status)));
      if (data && data.stats) st.stats = data.stats;
    }
    render();
    toast('已清理 ' + total + ' 条已完成标注');
    fetchList();
  } catch (err) {
    toast('清理失败：' + ((err && err.message) ? err.message : String(err)));
    fetchList();
  }
}

// ---------------------------------------------------------------- 定位

// 跨卡定位：先切卡，再**轮询卡片 host + selector**（最多 3s）。
// 为什么必须轮询而不是切完直接查：selectCard 是异步挂载（import 插件 + mount），
// 卡片 DOM 在几十到几百毫秒后才出现；查早了只会得到「元素已不存在」这个假结论。
async function locate(note) {
  const info = pageInfo(note.page, titleOf);
  if (!info.locate) {
    toast('旧页标注不可定位（' + (info.page || '未知页') + '）：旧页已退役，只留归档');
    return;
  }
  const cur = typeof st.opts.cardKey === 'function' ? String(st.opts.cardKey() || '') : '';
  const crossCard = info.kind === 'card' && info.key !== cur;
  if (crossCard) {
    const to = st.opts.selectCard;
    if (typeof to === 'function') {
      toast('切换到「' + info.label + '」后定位…');
      try { await to(info.key); } catch (err) { toast('切卡失败：' + ((err && err.message) || err)); return; }
    } else {
      const btn = document.querySelector('.rail-btn[data-card-key="' + info.key.replace(/["\\]/g, '\\$&') + '"]');
      if (btn) btn.click(); else { toast('找不到「' + info.label + '」入口'); return; }
    }
  }
  const deadline = Date.now() + 3000;
  let hit = null;
  while (Date.now() < deadline) {
    hit = findTarget(info.kind === 'card' ? info.key : null, note.selector);
    if (hit) break;
    await sleep(120);
  }
  if (!hit) { toast('元素已不存在：' + (note.selector || '(无 selector)')); return; }
  try { hit.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' }); } catch (err) { hit.scrollIntoView(); }
  flash(hit);
  if (isOpen()) close();                              // 抽屉盖住右侧 440px，定位后收起才不会挡住目标
}

function toast(text) {
  const fn = st.opts.toast;
  if (typeof fn === 'function') { try { fn(text); return; } catch (err) { /* 落到 console */ } }
  console.log('[notes-panel] ' + text);
}

function titleOf(key) {
  const fn = st.opts.cardTitle;
  if (typeof fn !== 'function') return '';
  try { return String(fn(key) || ''); } catch (err) { return ''; }
}

function build() {
  buildDrawerDom(st, { onPanelClick, renderList, isOpen, close });
}

// ---------------------------------------------------------------- 开关

const NOTE_LOCK_MSG = '🔒 全景模拟模式下已锁定标注功能';
function isSimReplay() {
  return !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay());
}
const { isOpen, open: _open, close, toggle: _toggle } = createPanelVisibility(st, { build, render, fetchList });
function open() {
  if (isSimReplay()) { toast(NOTE_LOCK_MSG); return; }
  return _open();
}
function toggle() {
  if (!isOpen() && isSimReplay()) { toast(NOTE_LOCK_MSG); return; }
  return _toggle();
}
const { onPanelClick, onPanelInput, onPanelKey } = createPanelEventHandlers(st, {
  close, render, renderList, submitStage, submitDelete, submitPurge, locate, fetchList, toast, actionsFor, stageOf,
});

function init(options) {
  const opts = options || {};
  st.opts = Object.assign({}, st.opts, opts);
  build();
  if (opts.button) st.btn = opts.button;
  else st.btn = document.getElementById('rail-notes');
  if (st.btn && !st.btn.dataset.npBound) {
    st.btn.dataset.npBound = '1';
    st.btn.addEventListener('click', function (event) {
      event.preventDefault();
      event.stopPropagation();
      toggle();
    });
  }
  if (!st.inited) {
    st.inited = true;
    st.drawer.addEventListener('input', onPanelInput);
    st.drawer.addEventListener('keydown', onPanelKey);
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('panel:sim-clock-change', function () {
        if (isSimReplay() && isOpen()) close();
      });
    }
  }
  return api;
}

const api = {
  init: init,
  open: open,
  close: close,
  toggle: toggle,
  isOpen: isOpen,
  refresh: fetchList,
  // 纯函数（单测 + 壳侧复用）
  STAGES: STAGES,
  BY: BY,
  API_LIST: API_LIST,
  API_STAGE: API_STAGE,
  stageOf: stageOf,
  stageLabel: stageLabel,
  isClosed: isClosed,
  pageCardKey: pageCardKey,
  pageInfo: pageInfo,
  groupNotes: groupNotes,
  visibleNotes: visibleNotes,
  countStats: countStats,
  actionsFor: actionsFor,
  progressOf: progressOf,
  fmtTime: fmtTime,
  fmtHistory: fmtHistory,
  refKind: refKind,
  stageBody: stageBody,
};

// 双出口：动态 import 拿 default；模块先执行完的时序走 window 兜底。
// 判 window 是否存在：本文件被 node 单测直接 import（无 DOM），不能因顶层赋值就炸。
if (typeof window !== 'undefined') window.__v2NotesPanel = api;
export default api;
