// v2_notes_panel.js — 标注清单 + 全生命周期追踪
'use strict';

import {
  buildDrawerDom, renderStatsView, renderChipsView, renderListView, renderFootView,
  findTarget, flash, sleep, confirmDelete, createPanelEventHandlers, createPanelVisibility,
} from './v2_notes_panel_view.js';

const API_LIST = '/api/ui_notes/list', API_STAGE = '/api/ui_notes/stage';
const API_DELETE = '/api/ui_notes/delete', API_PURGE = '/api/ui_notes/purge';
const BY = '01', PAGE_PREFIX = 'v2:', CARD_PREFIX = 'v2:card:';
const STAGES = ['open', 'doing', 'fixed', 'verified', 'rejected'];
const CLOSED = ['verified', 'rejected'];
const LABELS = { open: '待处理', doing: '处理中', fixed: '已修复', verified: '已验证', rejected: '驳回' };
const PROGRESS = ['open', 'doing', 'fixed', 'verified'];
const ACTIONS = {
  open: [{ to: 'doing', label: '开始处理', kind: 'primary' }],
  doing: [{ to: 'fixed', label: '已修复', kind: 'primary' }, { to: 'rejected', label: '驳回', kind: 'danger' }],
  fixed: [{ to: 'verified', label: '验收通过', kind: 'primary' }, { to: 'doing', label: '退回处理', kind: 'plain' }, { to: 'rejected', label: '驳回', kind: 'danger' }],
  verified: [{ to: 'open', label: '重新打开', kind: 'plain' }],
  rejected: [{ to: 'open', label: '重新打开', kind: 'plain' }],
};

const stageOf = (note) => {
  const raw = note && typeof note === 'object' ? String(note.stage || '').trim() : '';
  return STAGES.includes(raw) ? raw : (note && typeof note === 'object' && note.status === 'resolved' ? 'verified' : 'open');
};
const stageLabel = (s) => LABELS[s] || LABELS.open;
const isClosed = (s) => CLOSED.includes(s);
const noteId = (n) => String(n?.id || '');
const p2 = (n) => String(n).padStart(2, '0');
const errMsg = (e) => e?.message || String(e);
const pageCardKey = (page) => { const s = String(page || ''); return s.startsWith(CARD_PREFIX) ? (s.slice(CARD_PREFIX.length).trim() || null) : null; };
const safeTitle = (fn, key) => { if (!key || typeof fn !== 'function') return ''; try { return String(fn(key) || '').trim(); } catch { return ''; } };

function pageInfo(page, titleOf) {
  const s = String(page || ''), key = pageCardKey(s);
  if (key) return { kind: 'card', key, label: safeTitle(titleOf, key) || key, locate: true, page: s };
  if (s.startsWith(PAGE_PREFIX)) return { kind: 'shell', key: null, label: '整壳页面', locate: true, page: s };
  return { kind: 'retired', key: null, label: '旧页已退役', locate: false, page: s || '(未标页)' };
}

function tsOf(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/.exec(String(text || '').trim());
  return m ? { y: +m[1], mo: +m[2], d: +m[3], h: +m[4], mi: +m[5], s: +(m[6] || 0) } : null;
}
const sortKey = (text) => { const t = tsOf(text); return t ? `${t.y}-${p2(t.mo)}-${p2(t.d)} ${p2(t.h)}:${p2(t.mi)}:${p2(t.s)}` : ''; };
const fmtTime = (text) => { const raw = String(text || '').trim(), t = raw && tsOf(raw); return t ? `${p2(t.mo)}-${p2(t.d)} ${p2(t.h)}:${p2(t.mi)}` : raw; };

function refKind(ref) {
  const s = String(ref || '').trim();
  if (!s) return '';
  if (/^https?:\/\//i.test(s)) return 'url';
  return (/^[A-Za-z]:[\\/]\S+$/.test(s) || /^[\w.\-\u4e00-\u9fa5]+([\\/][^\s]+)+$/.test(s)) ? 'path' : '';
}

const fmtHistory = (history) => (Array.isArray(history) ? history : [])
  .filter((h) => h && typeof h === 'object')
  .map((h) => ({
    at: fmtTime(h.at), by: String(h.by || '').trim() || '（未记）',
    from: LABELS[String(h.from || '')] || String(h.from || '') || '—',
    to: LABELS[String(h.to || '')] || String(h.to || '') || '—',
    note: String(h.note || ''), ref: String(h.ref || ''), refKind: refKind(h.ref),
  }));

function groupNotes(notes, titleOf) {
  const bucket = new Map();
  for (const n of (Array.isArray(notes) ? notes : [])) {
    if (!n || typeof n !== 'object') continue;
    const page = String(n.page || '');
    if (!bucket.has(page)) bucket.set(page, []);
    bucket.get(page).push(n);
  }
  return Array.from(bucket, ([page, list]) => {
    list.sort((a, b) => sortKey(b.created_at).localeCompare(sortKey(a.created_at)));
    return Object.assign(pageInfo(page, titleOf), { page, notes: list, newest: sortKey(list[0]?.created_at || '') });
  }).sort((a, b) => ((a.kind === 'retired') - (b.kind === 'retired')) || b.newest.localeCompare(a.newest) || a.page.localeCompare(b.page));
}

function visibleNotes(notes, filter) {
  const f = filter || {}, stage = f.stage && f.stage !== 'all' ? f.stage : '', q = String(f.query || '').trim().toLowerCase();
  return (Array.isArray(notes) ? notes : []).filter((n) => {
    if (!n || typeof n !== 'object' || (stage && stageOf(n) !== stage)) return false;
    if (!q) return true;
    const page = String(n.page || ''), key = pageCardKey(page);
    return [n.text, n.elem, n.id, page, key || '', safeTitle(f.titleOf, key)].join('\u0001').toLowerCase().includes(q);
  });
}

function countStats(notes) {
  const by_stage = Object.fromEntries(STAGES.map((s) => [s, 0]));
  let total = 0;
  for (const n of (Array.isArray(notes) ? notes : [])) { if (n && typeof n === 'object') { total += 1; by_stage[stageOf(n)] += 1; } }
  return { total, open: STAGES.filter((s) => !isClosed(s)).reduce((sum, s) => sum + by_stage[s], 0), by_stage };
}

const actionsFor = (stage) => (ACTIONS[stage] || ACTIONS.open).map((a) => ({ ...a }));

function progressOf(stage) {
  const cur = stage || 'open', at = PROGRESS.indexOf(cur);
  return PROGRESS.map((key, i) => {
    const state = cur === 'rejected' ? (i === PROGRESS.length - 1 ? 'rejected' : 'done') : (i < at ? 'done' : (i === at ? 'current' : 'todo'));
    return { key, label: state === 'rejected' ? LABELS.rejected : LABELS[key], state };
  });
}

function stageBody(note, to, extra) {
  if (!STAGES.includes(String(to || ''))) throw new Error('非法目标阶段：' + String(to));
  const e = extra || {};
  return { id: noteId(note), to: String(to), expected: stageOf(note), by: BY, note: String(e.note || '').trim(), ref: String(e.ref || '').trim() };
}

const st = {
  inited: false, btn: null, drawer: null, scrim: null, listEl: null, statsEl: null, chipsEl: null, inputEl: null,
  notes: [], stats: null, filter: { stage: 'all', query: '' }, open: true,
  expanded: new Set(), drafts: {}, pending: new Set(), errs: {}, loading: false, loadErr: '', seq: 0, opts: {},
};

const titleOf = (key) => safeTitle(st.opts.cardTitle, key);
const renderList = () => renderListView(st, { visibleNotes, titleOf, groupNotes, stageOf, stageLabel, fmtTime, progressOf, fmtHistory, actionsFor, pageInfo });
const render = () => { renderStatsView(st, { countStats, STAGES, LABELS }); renderChipsView(st, { countStats, STAGES, LABELS }); renderList(); renderFootView(st); };

async function postApi(url, payload) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(payload) });
  let data = null;
  try { data = await res.json(); } catch {}
  return { res, data };
}

async function fetchList() {
  const seq = ++st.seq;
  st.loading = true; st.loadErr = ''; renderList();
  try {
    const res = await fetch(API_LIST, { cache: 'no-store', headers: { Accept: 'application/json' } });
    let data = null;
    try { data = await res.json(); } catch {}
    if (seq !== st.seq) return;
    if (!res.ok) throw new Error(data?.detail || ('HTTP ' + res.status));
    st.notes = Array.isArray(data?.notes) ? data.notes : [];
    st.stats = data?.stats || null;
  } catch (err) {
    if (seq !== st.seq) return;
    st.loadErr = errMsg(err);
  } finally {
    if (seq === st.seq) { st.loading = false; render(); }
  }
}

async function mutateNote(id, url, payload, errPrefix, onOk) {
  if (st.pending.has(id)) return;
  st.pending.add(id); delete st.errs[id]; renderList();
  try {
    const { res, data } = await postApi(url, payload);
    if (res.status === 409) { toast('阶段已变化，已刷新'); st.pending.delete(id); await fetchList(); return; }
    if (!res.ok) throw new Error(String(data?.detail || ('HTTP ' + res.status)));
    if (data?.stats) st.stats = data.stats;
    st.pending.delete(id);
    onOk(data);
    render(); fetchList();
  } catch (err) {
    st.pending.delete(id);
    const msg = errMsg(err);
    st.errs[id] = `${errPrefix}失败：${msg}（可重试）`;
    renderList();
    toast(`${errPrefix}失败：${msg}`);
  }
}

async function submitStage(id, to) {
  const note = st.notes.find((n) => noteId(n) === id);
  if (!note) { toast('标注已不在列表里，已刷新'); fetchList(); return; }
  let body;
  try { body = stageBody(note, to, st.drafts[id] || { note: '', ref: '' }); }
  catch (err) { st.errs[id] = err.message; renderList(); return; }
  await mutateNote(id, API_STAGE, body, '保存', (data) => {
    if (data?.note?.id) {
      const idx = st.notes.findIndex((n) => noteId(n) === String(data.note.id));
      if (idx >= 0) st.notes[idx] = data.note; else st.notes.push(data.note);
    }
    st.drafts[id] = { note: '', ref: '' };
    st.expanded.add(id);
    toast(`已更新为「${stageLabel(to)}」`);
  });
}

async function submitDelete(id) {
  const note = st.notes.find((n) => noteId(n) === id);
  if (!note) { toast('标注已不在列表里，已刷新'); fetchList(); return; }
  if (!confirmDelete('删除这条标注', String(note.text || '').slice(0, 80))) return;
  await mutateNote(id, API_DELETE, { id, expected: stageOf(note) }, '删除', () => {
    st.expanded.delete(id); delete st.drafts[id];
    toast('已删除 1 条标注');
  });
}

async function submitPurge() {
  const by = st.stats?.by_stage || {}, nv = by.verified || 0, nr = by.rejected || 0, total = nv + nr;
  if (!total) { toast('没有已完成的标注可清理'); return; }
  if (!window.confirm(`清理已完成标注？\n\n已验证 ${nv} 条、驳回 ${nr} 条，共 ${total} 条。\n未处理 / 处理中 / 已修复的标注不动。\n\n清理后不可撤销。`)) return;
  try {
    for (const [stage, count] of [['verified', nv], ['rejected', nr]]) {
      if (!count) continue;
      const { res, data } = await postApi(API_PURGE, { stage, expect_count: count });
      if (res.status === 409) { toast('条数已变，已刷新'); await fetchList(); return; }
      if (!res.ok) throw new Error(String(data?.detail || ('HTTP ' + res.status)));
      if (data?.stats) st.stats = data.stats;
    }
    render(); toast(`已清理 ${total} 条已完成标注`); fetchList();
  } catch (err) { toast('清理失败：' + errMsg(err)); fetchList(); }
}

async function locate(note) {
  const info = pageInfo(note.page, titleOf);
  if (!info.locate) { toast(`旧页标注不可定位（${info.page || '未知页'}）：旧页已退役，只留归档`); return; }
  const cur = typeof st.opts.cardKey === 'function' ? String(st.opts.cardKey() || '') : '';
  if (info.kind === 'card' && info.key !== cur) {
    if (typeof st.opts.selectCard === 'function') {
      toast(`切换到「${info.label}」后定位…`);
      try { await st.opts.selectCard(info.key); } catch (err) { toast('切卡失败：' + errMsg(err)); return; }
    } else {
      const btn = document.querySelector(`.rail-btn[data-card-key="${info.key.replace(/["\\]/g, '\\$&')}"]`);
      if (btn) btn.click(); else { toast(`找不到「${info.label}」入口`); return; }
    }
  }
  let hit = null;
  for (const end = Date.now() + 3000; Date.now() < end && !(hit = findTarget(info.kind === 'card' ? info.key : null, note.selector));) await sleep(120);
  if (!hit) { toast('元素已不存在：' + (note.selector || '(无 selector)')); return; }
  try { hit.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' }); } catch { hit.scrollIntoView(); }
  flash(hit);
  if (isOpen()) close();
}

function toast(text) {
  if (typeof st.opts.toast === 'function') { try { st.opts.toast(text); return; } catch {} }
  console.log('[notes-panel] ' + text);
}
const build = () => buildDrawerDom(st, { onPanelClick, renderList, isOpen, close });
const isSimReplay = () => !!(typeof window !== 'undefined' && window.__v2SimShell?.isReplay?.());
const { isOpen, open, close, toggle } = createPanelVisibility(st, {
  build, render, fetchList, isLocked: isSimReplay, onLocked: () => toast('🔒 全景模拟模式下已锁定标注功能'),
});
const { onPanelClick, onPanelInput, onPanelKey } = createPanelEventHandlers(st, {
  close, render, renderList, submitStage, submitDelete, submitPurge, locate, fetchList, toast, actionsFor, stageOf,
});

function init(options) {
  const opts = options || {};
  st.opts = Object.assign({}, st.opts, opts);
  build();
  st.btn = opts.button || document.getElementById('rail-notes');
  if (st.btn && !st.btn.dataset.npBound) {
    st.btn.dataset.npBound = '1';
    st.btn.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); toggle(); });
  }
  if (!st.inited) {
    st.inited = true;
    st.drawer.addEventListener('input', onPanelInput);
    st.drawer.addEventListener('keydown', onPanelKey);
    window?.addEventListener?.('panel:sim-clock-change', () => { if (isSimReplay() && isOpen()) close(); });
  }
  return api;
}

const api = {
  init, open, close, toggle, isOpen, refresh: fetchList, STAGES, BY, API_LIST, API_STAGE,
  stageOf, stageLabel, isClosed, pageCardKey, pageInfo, groupNotes, visibleNotes, countStats, actionsFor, progressOf, fmtTime, fmtHistory, refKind, stageBody,
};
if (typeof window !== 'undefined') window.__v2NotesPanel = api;
export default api;
