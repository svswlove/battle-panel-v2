// 标注清单 + 生命周期面板（2026-10-27）· DOM 渲染、定位与剪贴板视图层。
// 与模型层严格分离；模块顶层不直接访问 document/window（保证 Node 纯函数单测可加载）。

const OWN_ATTR = 'data-un';
const STYLE_ID = 'v2-notes-panel-craft-css';

const PANEL_CRAFT_CSS = `
@keyframes npExpandIn{from{opacity:.6;transform:translateY(-3px)}to{opacity:1;transform:none}}
aside.np-drawer{width:440px;max-width:92vw;z-index:var(--z-drawer);background:color-mix(in srgb,var(--card) 90%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);border-left:1px solid color-mix(in srgb,var(--line) 82%,transparent);box-shadow:var(--shadow-pop),var(--card-hairline);transition:transform var(--fx-slow,200ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-hd{padding:13px 16px 11px;background:color-mix(in srgb,var(--card2) 40%,transparent);border-bottom:1px solid var(--line-soft)}
.np-t{font-weight:700;letter-spacing:.01em;font-size:0.94rem}
.np-total{padding:2px 8px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card2) 76%,transparent);border:1px solid var(--line-soft);font-size:0.7rem;font-variant-numeric:tabular-nums}
.np-x{width:26px;height:26px;display:inline-flex;align-items:center;justify-content:center;border-radius:var(--radius-sm);font-size:0.92rem;transition:background var(--fx-fast,120ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),color var(--fx-fast,120ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-x:hover{background:var(--card2);color:var(--fg-strong)}
.np-stats{gap:5px;padding:10px 16px 6px}
.np-stat{padding:3px 8px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card2) 64%,transparent);border:1px solid var(--line-soft);font-size:0.68rem}
.np-stat b{font-size:0.86rem;font-weight:700;font-variant-numeric:tabular-nums}
.np-stat.is-total{background:transparent;border-color:transparent;padding-right:2px}
.np-tools{padding:8px 16px 11px;background:color-mix(in srgb,var(--card) 58%,transparent);border-bottom:1px solid var(--line-soft)}
.np-chips{gap:5px;margin-bottom:8px}
.np-chip{padding:3px 9px;border-radius:var(--radius-pill);border:1px solid var(--line-soft);background:color-mix(in srgb,var(--card2) 56%,transparent);color:var(--dim);font-size:0.71rem;font-weight:500;transition:background var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),border-color var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),color var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),transform var(--fx-fast,120ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-chip:hover{background:var(--card2);border-color:color-mix(in srgb,var(--accent) 42%,var(--line));color:var(--fg)}
.np-chip:active{transform:scale(.97)}
.np-chip.is-on{border-color:color-mix(in srgb,var(--accent) 62%,transparent);background:var(--accent-bg);color:var(--accent-ink);font-weight:600;box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 22%,transparent)}
.np-q{height:32px;padding:0 11px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--bg) 48%,var(--card2));border:1px solid var(--line-soft);font-size:0.78rem;transition:border-color var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),box-shadow var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),background var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-q:focus{border-color:var(--accent);background:color-mix(in srgb,var(--bg) 70%,var(--card));box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 16%,transparent)}
.np-body{padding:12px 16px 18px;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
.np-body::-webkit-scrollbar{width:5px}
.np-body::-webkit-scrollbar-thumb{background:var(--line);border-radius:var(--radius-pill)}
.np-body::-webkit-scrollbar-thumb:hover{background:var(--dim)}
.np-group{margin-bottom:16px}
.np-group-hd{align-items:center;margin-bottom:7px;padding:0 2px}
.np-group-t{font-size:0.77rem;font-weight:700}
.np-group-n{padding:1px 6px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card2) 76%,transparent);font-size:0.66rem;font-variant-numeric:tabular-nums}
.np-tag{padding:1px 6px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card2) 56%,transparent);border:1px solid var(--line-soft);font-size:0.64rem;line-height:1.4}
.np-note{border:1px solid var(--line-soft);border-radius:var(--radius-md);background:color-mix(in srgb,var(--card2) 68%,transparent);box-shadow:var(--card-hairline);margin-bottom:7px;transition:border-color var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),background var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),box-shadow var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-note:hover{border-color:color-mix(in srgb,var(--accent) 36%,var(--line));background:color-mix(in srgb,var(--card2) 86%,transparent)}
.np-note.is-open{background:color-mix(in srgb,var(--card3,var(--card2)) 78%,var(--card));border-color:color-mix(in srgb,var(--accent) 58%,var(--line));box-shadow:var(--shadow-card),var(--card-hairline)}
.np-note-hd{align-items:center;padding:8px 10px;transition:background var(--fx-fast,120ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-note-hd:hover{background:color-mix(in srgb,var(--accent-bg) 52%,transparent)}
.np-badge{font-size:0.65rem;font-weight:600;line-height:1.5;padding:1px 7px;border-radius:var(--radius-pill);border:1px solid transparent}
.np-badge.is-open{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn) 36%,transparent)}
.np-badge.is-doing{background:var(--accent-bg);color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent) 38%,transparent)}
.np-badge.is-fixed{background:color-mix(in srgb,var(--cyan-300) 14%,transparent);color:var(--cyan-300);border-color:color-mix(in srgb,var(--cyan-300) 36%,transparent)}
.np-badge.is-verified{background:var(--down-bg);color:var(--down-ink);border-color:color-mix(in srgb,var(--down) 36%,transparent)}
.np-badge.is-rejected{background:var(--up-bg);color:var(--up-ink);border-color:color-mix(in srgb,var(--up) 36%,transparent)}
.np-note-body{padding:4px 10px 10px;border-top:1px solid var(--line-soft);animation:npExpandIn var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-sel{padding:3px 6px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--bg) 44%,transparent);border:1px solid var(--line-soft)}
.np-in{height:28px;padding:0 9px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--bg) 52%,var(--card2));border:1px solid var(--line-soft);transition:border-color var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),box-shadow var(--fx-base,170ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-in:focus{border-color:var(--accent);box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 16%,transparent)}
.np-act{height:25px;padding:0 10px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card) 72%,transparent);border:1px solid var(--line);transition:background var(--fx-fast,120ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),border-color var(--fx-fast,120ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),color var(--fx-fast,120ms) var(--ease-out,cubic-bezier(.16,1,.3,1)),transform var(--fx-fast,120ms) var(--ease-out,cubic-bezier(.16,1,.3,1))}
.np-act:hover:not(:disabled){background:var(--card2);border-color:color-mix(in srgb,var(--accent) 44%,var(--line))}
.np-act:active:not(:disabled){transform:scale(.97)}
.np-act.is-primary{font-weight:600}
.np-act.is-danger{background:color-mix(in srgb,var(--danger-bg) 55%,transparent);border-color:color-mix(in srgb,var(--danger) 48%,transparent)}
.np-act.is-danger:hover:not(:disabled){background:var(--danger-bg);border-color:var(--danger)}
.np-ft{padding:9px 16px;background:color-mix(in srgb,var(--card2) 40%,transparent);border-top:1px solid var(--line-soft)}
html[data-userfx="off"] aside.np-drawer,html[data-userfx="off"] .np-x,html[data-userfx="off"] .np-chip,html[data-userfx="off"] .np-q,html[data-userfx="off"] .np-note,html[data-userfx="off"] .np-note-hd,html[data-userfx="off"] .np-note-body,html[data-userfx="off"] .np-in,html[data-userfx="off"] .np-act{animation:none !important;transition:none !important}
@media (prefers-reduced-motion:reduce){aside.np-drawer,.np-x,.np-chip,.np-q,.np-note,.np-note-hd,.np-note-body,.np-in,.np-act{animation:none !important;transition:none !important}}
`;

function ensurePanelStyle() {
  if (typeof document === 'undefined') return;
  const host = document.head || document.documentElement;
  if (!host || document.getElementById(STYLE_ID)) return;
  const style = document.createElement('style');
  style.id = STYLE_ID;
  style.setAttribute(OWN_ATTR, '1');
  style.textContent = PANEL_CRAFT_CSS;
  host.appendChild(style);
}

function mk(tag, cls) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.setAttribute(OWN_ATTR, '1');
  return node;
}

function esc(text) {
  return String(text == null ? '' : text).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

function noteId(note) {
  return String((note && note.id) || '');
}

function buildDrawerDom(st, handlers) {
  ensurePanelStyle();
  if (st.drawer && st.drawer.isConnected) return;
  st.scrim = document.getElementById('scrim');

  const drawer = mk('aside', 'np-drawer');
  drawer.setAttribute('aria-label', '标注清单');
  drawer.innerHTML =
    '<div class="np-hd">'
    + '<span class="np-t">标注</span>'
    + '<span class="np-total" data-np-total></span>'
    + '<button type="button" class="np-x" data-np-act="close" aria-label="关闭">✕</button>'
    + '</div>'
    + '<div class="np-stats" data-np-stats></div>'
    + '<div class="np-tools">'
    + '<div class="np-chips" data-np-chips></div>'
    + '<input type="text" class="np-q" data-np-q placeholder="搜索 文本 / 元素 / id / 页面" '
    + 'autocomplete="off" spellcheck="false" />'
    + '</div>'
    + '<div class="np-body" data-np-list></div>'
    + '<div class="np-ft"><span>阶段 POST /ui_notes/stage · 删除 POST /ui_notes/delete</span>'
    + '<button type="button" class="np-act is-danger" data-np-act="purge">清理已完成</button></div>';
  document.body.append(drawer);
  st.drawer = drawer;
  st.listEl = drawer.querySelector('[data-np-list]');
  st.statsEl = drawer.querySelector('[data-np-stats]');
  st.chipsEl = drawer.querySelector('[data-np-chips]');
  st.inputEl = drawer.querySelector('[data-np-q]');

  drawer.addEventListener('click', handlers.onPanelClick);
  if (st.inputEl) {
    st.inputEl.addEventListener('input', function () {
      st.filter.query = st.inputEl.value;
      handlers.renderList();
    });
  }
  if (st.scrim) st.scrim.addEventListener('click', function () {
    if (handlers.isOpen()) handlers.close();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    if (!handlers.isOpen()) return;
    handlers.close();
  });
}

function renderStatsView(st, deps) {
  if (!st.statsEl) return;
  const s = st.stats || deps.countStats(st.notes);
  st.statsEl.innerHTML = deps.STAGES.map((key) => (
    '<span class="np-stat is-' + key + '"><b>' + s.by_stage[key] + '</b>' + esc(deps.LABELS[key]) + '</span>'
  )).join('') + '<span class="np-stat is-total"><b>' + s.total + '</b>总数</span>';
  const total = st.drawer.querySelector('[data-np-total]');
  if (total) total.textContent = s.open ? ('未完成 ' + s.open + ' 条') : '全部完成';
}

function renderChipsView(st, deps) {
  if (!st.chipsEl) return;
  const s = st.stats || deps.countStats(st.notes);
  const items = [['all', '全部', s.total]].concat(
    deps.STAGES.map((key) => [key, deps.LABELS[key], s.by_stage[key]]),
  );
  st.chipsEl.innerHTML = items.map((it) => (
    '<button type="button" class="np-chip' + (st.filter.stage === it[0] ? ' is-on' : '')
    + '" data-np-act="chip" data-stage="' + it[0] + '">' + esc(it[1])
    + '<i>' + it[2] + '</i></button>'
  )).join('');
}

function renderNoteView(st, deps, note) {
  const id = noteId(note);
  const stage = deps.stageOf(note);
  const expanded = st.expanded.has(id);
  const busy = st.pending.has(id);
  const err = st.errs[id] || '';
  const draft = st.drafts[id] || { note: '', ref: '' };

  const head = '<div class="np-note-hd" data-np-act="toggle" data-id="' + esc(id) + '">'
    + '<span class="np-badge is-' + stage + '">' + esc(deps.stageLabel(stage)) + '</span>'
    + '<span class="np-text">' + esc(note.text || '(空)') + '</span>'
    + '<span class="np-meta">'
    + '<span class="np-elem">' + esc(note.elem || '') + '</span>'
    + '<span class="np-time">' + esc(deps.fmtTime(note.created_at)) + '</span>'
    + (note.owner ? '<span class="np-owner">' + esc(note.owner) + '</span>' : '')
    + '</span></div>';

  if (!expanded) {
    return '<div class="np-note" data-id="' + esc(id) + '">' + head + '</div>';
  }

  const seg = deps.progressOf(stage).map((p) => (
    '<span class="np-seg is-' + p.state + '"><i></i>' + esc(p.label) + '</span>'
  )).join('');

  const his = deps.fmtHistory(note.history);
  const hisHtml = his.length
    ? his.map((h) => (
      '<div class="np-his-row">'
      + '<span class="np-his-at">' + esc(h.at) + '</span>'
      + '<span class="np-his-by">' + esc(h.by) + '</span>'
      + '<span class="np-his-flow">' + esc(h.from) + '→' + esc(h.to) + '</span>'
      + (h.note ? '<span class="np-his-note">' + esc(h.note) + '</span>' : '')
      + (h.ref && h.refKind
        ? '<button type="button" class="np-ref is-' + h.refKind + '" data-np-act="ref" data-kind="'
          + h.refKind + '" data-ref="' + esc(h.ref) + '">'
          + (h.refKind === 'url' ? '打开 ' : '复制 ') + esc(h.ref) + '</button>'
        : (h.ref ? '<span class="np-his-note">' + esc(h.ref) + '</span>' : ''))
      + '</div>'
    )).join('')
    : '<div class="np-his-empty">还没有流转记录</div>';

  const acts = deps.actionsFor(stage).map((a) => (
    '<button type="button" class="np-act is-' + a.kind + '" data-np-act="stage" data-id="' + esc(id)
    + '" data-to="' + esc(a.to) + '"' + (busy ? ' disabled' : '') + '>' + esc(a.label) + '</button>'
  )).join('');

  const info = deps.pageInfo(note.page, deps.titleOf);
  const locateBtn = info.locate
    ? '<button type="button" class="np-act is-plain" data-np-act="locate" data-id="' + esc(id) + '">定位</button>'
    : '<span class="np-nolocate" title="' + esc(note.page || '') + '">旧页已退役 · 不可定位</span>';

  return '<div class="np-note is-open" data-id="' + esc(id) + '">'
    + head
    + '<div class="np-note-body">'
    + '<div class="np-kv"><span class="np-k">selector</span><code class="np-sel">'
    + esc(note.selector || '(无)') + '</code></div>'
    + '<div class="np-prog">' + seg + '</div>'
    + '<div class="np-his">' + hisHtml + '</div>'
    + '<div class="np-doc">'
    + '<input type="text" class="np-in" data-np-note="' + esc(id) + '" placeholder="说明（可空）" value="'
    + esc(draft.note) + '" />'
    + '<input type="text" class="np-in" data-np-ref="' + esc(id) + '" placeholder="文档路径 / URL（可空）" value="'
    + esc(draft.ref) + '" />'
    + '</div>'
    + '<div class="np-acts">' + acts + locateBtn
    + '<button type="button" class="np-act is-danger" data-np-act="del" data-id="' + esc(id) + '"'
    + (busy ? ' disabled' : '') + '>删除</button>'
    + '</div>'
    + (err ? '<div class="np-err">' + esc(err) + '</div>' : '')
    + '</div></div>';
}

function renderListView(st, deps) {
  if (!st.listEl) return;
  const rows = deps.visibleNotes(st.notes, { stage: st.filter.stage, query: st.filter.query, titleOf: deps.titleOf });

  if (!st.notes.length) {
    st.listEl.innerHTML = st.loadErr
      ? '<div class="np-empty is-err">读取失败：' + esc(st.loadErr) + '<br />可点右上角刷新重试。</div>'
      : (st.loading ? '<div class="np-empty">读取中…</div>' : '<div class="np-empty">还没有标注。点侧栏「标注」后点页面元素写第一条。</div>');
    return;
  }
  if (!rows.length) {
    const why = st.filter.query ? '没有匹配「' + esc(st.filter.query) + '」的标注' : '这个阶段还没有标注';
    st.listEl.innerHTML = '<div class="np-empty">' + why + '</div>';
    return;
  }

  const groups = deps.groupNotes(rows, deps.titleOf);
  st.listEl.innerHTML = groups.map((g) => {
    const retired = g.kind === 'retired';
    const tag = retired ? '<span class="np-tag">旧页已退役</span>' : '';
    return '<section class="np-group' + (retired ? ' is-retired' : '') + '">'
      + '<div class="np-group-hd"><span class="np-group-t">' + esc(g.label) + '</span>' + tag
      + '<span class="np-group-n">' + g.notes.length + '</span></div>'
      + (retired ? '<div class="np-group-sub">' + esc(g.page) + ' · 只读归档，不支持定位与跳转</div>' : '')
      + g.notes.map((n) => renderNoteView(st, deps, n)).join('')
      + '</section>';
  }).join('');
}

function renderFootView(st) {
  const btn = st.drawer && st.drawer.querySelector('[data-np-act="purge"]');
  if (!btn) return;
  const by = (st.stats && st.stats.by_stage) || {};
  const n = (by.verified || 0) + (by.rejected || 0);
  btn.textContent = n ? '清理已完成 ' + n : '清理已完成';
  btn.disabled = !n;
}

function hostSel(key) {
  return '.card-host[data-card-key="' + String(key).replace(/["\\]/g, '\\$&') + '"]';
}

function findTarget(key, selector) {
  let root = null;
  if (key) {
    try { root = document.querySelector(hostSel(key)); } catch (err) { root = null; }
    if (!root) return null;
  }
  const scope = root || document;
  if (!selector) return null;
  let hit = null;
  try { hit = scope.querySelector(selector); } catch (err) { hit = null; }
  if (!hit && scope !== document) {
    try { hit = document.querySelector(selector); } catch (err) { hit = null; }
  }
  return hit;
}

function flash(el) {
  if (!el || !el.classList) return;
  el.classList.remove('np-hit');
  void el.offsetWidth;
  el.classList.add('np-hit');
  setTimeout(function () { el.classList.remove('np-hit'); }, 1200);
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

function confirmDelete(title, detail) {
  try {
    return window.confirm('确定' + title + '？'
      + (detail ? '\n\n' + detail : '')
      + '\n\n删掉后不可撤销（只能从文件历史里找回）。');
  } catch (err) { return false; }
}

function createPanelEventHandlers(st, deps) {
  function onPanelClick(event) {
    const t = event.target;
    const btn = t && t.closest ? t.closest('[data-np-act]') : null;
    if (!btn) return;
    const act = btn.getAttribute('data-np-act');
    if (act === 'close') { event.preventDefault(); deps.close(); return; }
    if (act === 'chip') {
      event.preventDefault();
      st.filter.stage = btn.getAttribute('data-stage') || 'all';
      deps.render();
      return;
    }
    if (act === 'toggle') {
      const id = btn.getAttribute('data-id') || '';
      if (!id) return;
      if (st.expanded.has(id)) st.expanded.delete(id); else st.expanded.add(id);
      deps.renderList();
      return;
    }
    if (act === 'stage') {
      event.preventDefault();
      deps.submitStage(btn.getAttribute('data-id') || '', btn.getAttribute('data-to') || '');
      return;
    }
    if (act === 'del') {
      event.preventDefault();
      deps.submitDelete(btn.getAttribute('data-id') || '');
      return;
    }
    if (act === 'purge') {
      event.preventDefault();
      deps.submitPurge();
      return;
    }
    if (act === 'locate') {
      event.preventDefault();
      const id = btn.getAttribute('data-id') || '';
      const note = st.notes.find((n) => noteId(n) === id);
      if (!note) { deps.toast('标注已不在列表里，已刷新'); deps.fetchList(); return; }
      deps.locate(note);
      return;
    }
    if (act === 'ref') {
      event.preventDefault();
      const ref = btn.getAttribute('data-ref') || '';
      const kind = btn.getAttribute('data-kind') || '';
      if (kind === 'url') {
        try { window.open(ref, '_blank', 'noopener'); } catch (err) { deps.toast('打开失败：' + ref); }
      } else {
        copyText(ref, deps.toast);
      }
    }
  }

  function onPanelInput(event) {
    const t = event.target;
    if (!t) return;
    const idNote = t.getAttribute && t.getAttribute('data-np-note');
    const idRef = t.getAttribute && t.getAttribute('data-np-ref');
    const id = idNote || idRef;
    if (!id) return;
    const draft = st.drafts[id] || { note: '', ref: '' };
    if (idNote) draft.note = t.value; else draft.ref = t.value;
    st.drafts[id] = draft;
  }

  function onPanelKey(event) {
    if (event.key !== 'Enter') return;
    const t = event.target;
    const id = t && t.getAttribute ? (t.getAttribute('data-np-note') || t.getAttribute('data-np-ref')) : '';
    if (!id) return;
    event.preventDefault();
    const note = st.notes.find((n) => noteId(n) === id);
    if (!note) return;
    const first = deps.actionsFor(deps.stageOf(note))[0];
    if (first) deps.submitStage(id, first.to);
  }

  return { onPanelClick, onPanelInput, onPanelKey };
}

function copyFallback(text, done, toast) {
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.append(ta);
    ta.select();
    const ok = document.execCommand && document.execCommand('copy');
    ta.remove();
    if (ok) done(); else toast('复制失败：' + text);
  } catch (err) { toast('复制失败：' + text); }
}

function copyText(text, toast) {
  const done = () => toast('已复制：' + text);
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done, () => copyFallback(text, done, toast));
    return;
  }
  copyFallback(text, done, toast);
}

function createPanelVisibility(st, deps) {
  function isOpen() {
    return !!(st.drawer && st.drawer.classList.contains('on'));
  }

  function open() {
    if (typeof deps.isLocked === 'function' && deps.isLocked()) {
      if (typeof deps.onLocked === 'function') deps.onLocked();
      return;
    }
    deps.build();
    const hook = st.opts.onOpen;
    if (typeof hook === 'function') { try { hook(); } catch (err) { /* 忽略 */ } }
    st.drawer.classList.add('on');
    if (st.scrim) st.scrim.classList.add('on');
    if (st.btn) { st.btn.classList.add('is-on'); st.btn.setAttribute('aria-pressed', 'true'); }
    deps.render();
    deps.fetchList();
  }

  function close() {
    if (st.drawer) st.drawer.classList.remove('on');
    if (st.scrim) st.scrim.classList.remove('on');
    if (st.btn) { st.btn.classList.remove('is-on'); st.btn.setAttribute('aria-pressed', 'false'); }
  }

  function toggle() {
    if (isOpen()) close(); else open();
  }

  return { isOpen, open, close, toggle };
}

export {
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
  copyText,
};
