// v2_note.js — 面板 v2 壳的**元素级**页面标注（2026-10-26）
//
// 为什么有这个文件（旧实现的结构性缺陷 · 原文已迁入本处，见下方「旧文件头留档」）：
//   标注逻辑原先只挂在父文档里时，父文档的 elementsFromPoint 只能看到 <iframe> 整块 ——
//   跨文档事件不冒泡、跨文档也查不到内层节点，于是「一点就框住整张大卡」。
//   结论是：标注必须**在目标元素所在的文档里**跑。本文件就是 v2 壳自己的那一份：
//   在 /v2/ 文档上下文里取元素、在本上下文里生成 selector、并本页直连写盘。
//
// 【旧文件头留档 · 2026-10-30】
//   原文件 `夏天-activity/工具/dashboard/web/ui_note.js`（8002 工作台内嵌标注）随 8002 下线
//   于 2026-10-30 进回收站。它的文件头记录了本节全部设计理由，现逐字留存在此，避免理由丢失：
//
//   > 职责：在 8002 **自己的文档**里点选元素写标注；数据读写经 postMessage 交给作战面板（8800）
//   >      代理，最终落 engine/state/ui_notes.json（唯一源，仍由 8800 写，本文件不直连任何 API）。
//   >
//   > 设计初心（2026-10-21 主人报「点标记只能选一大块元素」）：
//   >   标注脚本原先只挂在 8800 父页，而板块页/板块详情卡都是 8002 的 iframe ⇒ 跨文档事件不冒泡，
//   >   父页拿到的 target 永远只是 <iframe> 整块，elementsFromPoint 也只在父文档里找，必然选不到内层。
//   >   本文件把标注逻辑搬进 iframe 文档内部：命中粒度由本文档的 elementsFromPoint 决定，
//   >   并给「上一层 / 最内层」两个按钮让主人自己定粒度（默认最内层，不再一上来就框整张卡）。
//   >
//   > 数据源与口径：无自有数据。标注存 state/ui_notes.json；字段 page 以 'sector:' 前缀标记
//   >   「本文档内标注」，父页据此跳过、不在父文档按父 selector 误配（selector 只在本文档上下文有效）。
//   >   本文件不写任何 state，只发消息。
//   >
//   > 上下游：入口 = 8800 面板 postMessage 'uiNote:setMode' / 'uiNote:list'；
//   >   出口 = 本文档 'uiNote:hello'（就绪握手）/ 'uiNote:add'（提交标注）；
//   >   回执 = 8800 'uiNote:added' {ok,error}；独立打开 8002（window.parent === window）时不激活。
//
// 与旧实现（`夏天-activity/工具/dashboard/web/ui_note.js`，已销毁）的差异（只列会影响接口/口径的）：
//   1. **写盘路径**：旧实现把 payload postMessage 给父页（8800）代理写 /api/ui_notes/add；
//      本页同源同进程，直接 fetch('/api/ui_notes/add')。少一跳，也少一个会丢消息的时序。
//   2. **入口常驻**：旧实现 window.parent === window 时直接 return（独立打开零侵入）；
//      本壳本身就是要被标注的对象，独立打开也必须能标 —— 故入口（rail 按钮）常驻。
//   3. **父页握手只保留接收侧**：仅当被旧页嵌进 iframe 时才听 uiNote:setMode / uiNote:list，
//      且提交**仍走本页直连**（任务书要求：不走父页代理）。
//   4. 草稿键带页面作用域（旧实现只有 selector，多张卡同 selector 会互相覆盖）。
//   5. 选中粒度不预设「行级」启发式（旧父页 pickTarget 有 140px/92% 宽的经验规则）；
//      这里照 ui_note.js —— 默认最内层 + 两个按钮自己定粒度。
//
// 字段口径（与 app/plugins/ops/backend.py::UiNoteBody 逐字一致，缺字段=默认空串/0）：
//   selector / text / page / elem / html / style / x / y
//   · html 由 ops 截断 800、style 截断 400（HTML_MAX/STYLE_MAX），本文件先在源头收一下，
//     避免整段 outerHTML 白白过网；
//   · page 用 v2: 前缀标记「v2 文档内标注」，旧页据此与自己的 page=hash 区分；
//   · x/y 是**视口坐标**（元素 getBoundingClientRect 左上角），与旧实现同口径。
//
// 事件纪律（与壳的其他组件共存）：
//   · 标注模式开启时，click/dblclick 在 **capture 阶段**拦下并 preventDefault +
//     stopPropagation + stopImmediatePropagation，卡片自己的点击处理器不会跟着跑；
//   · 壳层 UI（rail / drawer / 搜索面板 / 右键菜单 / 本模块自己的节点）一律**放行**，
//     否则「再点一次按钮退出模式」就点不动；
//   · 壳的右键菜单（ctx-menu）走冒泡，本模块的右键退出也走 capture —— 模式开着时右键
//     等于退出（与旧页 8800 一致），模式关着时不装任何拦截，右键菜单行为零变化。
//
// 依赖：无（不 import 任何模块、不读全局壳状态）。壳侧只在 shell.js 里 init 一次。
// 样式：全部在 /static/shell.css 的「标注模式」段（颜色只走 themes.css 语义 token）；
//       本文件只建节点、只改 left/top/width/height，不写任何色值。
// 出口：window.__v2Note（供 shell.js 用，避免动态 import 的加载时序问题）+ ES 默认导出；
//       document 上派发 v2:note-mode {on} / v2:note-saved {id,open} / v2:note-error {message}。

'use strict';

import {
  mk, isShellUi, describe, path, uniqueSel, resolveTarget, pickAt,
  ensureDom, paintHi, paintTip, paintButton, closeBox, boxErr, setBusy,
  openBox as openBoxView, clearPins, setBadge, applyFabPos, ensureButton, bindFabDrag,
} from './v2_note_dom.js';

const API_ADD = '/api/ui_notes/add';
const API_UPDATE = '/api/ui_notes/update';
const API_LIST = '/api/ui_notes/list';

const PAGE_PREFIX = 'v2:';          // 与旧页 page=location.hash 区分（旧页靠前缀跳过 v2 标注）
const DRAFT_KEY = 'v2_note_draft_v1';

const MSG_SET_MODE = 'uiNote:setMode';
const MSG_LIST = 'uiNote:list';
const MSG_HELLO = 'uiNote:hello';

const HTML_MAX = 700;               // ops 侧再截到 800；这里先收口
const STYLE_MAX = 400;              // ops 侧再截到 400（同值）

const st = {
  on: false,
  inited: false,
  btn: null,
  fab: false,         // true = 用的是浮动按钮（?card= 单卡视图下 rail 被隐藏）
  fabBtn: null,       // 浮动按钮节点（懒建、复用，避免重复叠按钮）
  hud: null,
  hi: null,
  tip: null,
  box: null,
  cur: null,          // 当前目标元素（新建时随粒度按钮变化）
  deepest: null,      // 本次点击最初命中的最内层元素
  editing: null,      // 正在二次修改的标注（null = 新建）
  notes: [],          // 本页（pageKey() 相同）的未解决标注，用于画 pin
  onMode: null,       // 模式变化回调（壳侧同步按钮态/光标）
  cardKey: null,      // 壳注入：返回当前挂载卡的 key（决定 page 字段与 pin 归属）
  boundBtn: null,     // 已挂过 click 的按钮节点（init 可重复调用，按钮会被重建）
  givenBtn: null,     // 旧字段（壳曾传 rail 按钮）；2026-10-28 起不再使用，保留避免外部调用报错
  noClickUntil: 0,    // 拖动结束后短暂吞掉 click（浏览器拖完还会派一次）
};

// 本页标注的 page 标识：v2:card:<卡 key>（有卡）/ v2:/v2/（整壳）。
function pageKey() {
  let card = '';
  if (typeof st.cardKey === 'function') {
    try { card = String(st.cardKey() || '').trim(); } catch (err) { card = ''; }
  }
  if (!card) {
    try { card = (new URLSearchParams(location.search).get('card') || '').trim(); } catch (err) { card = ''; }
  }
  return PAGE_PREFIX + (card ? 'card:' + card : (location.pathname || '/v2/'));
}

// ---------------------------------------------------------------- 草稿（防误关丢长文，旧页同款）

function draftSave(sel, txt) {
  try {
    const key = DRAFT_KEY + '|' + pageKey() + '|' + sel;
    if (!txt) localStorage.removeItem(key);
    else localStorage.setItem(key, txt);
  } catch (err) { /* 无 localStorage（隐私模式的 iframe）不阻断 */ }
}

function draftGet(sel) {
  try { return localStorage.getItem(DRAFT_KEY + '|' + pageKey() + '|' + sel) || ''; } catch (err) { return ''; }
}

function draftClear(sel) {
  try { localStorage.removeItem(DRAFT_KEY + '|' + pageKey() + '|' + sel); } catch (err) { /* 同上 */ }
}

// ---------------------------------------------------------------- 输入框与提交

function openBox(x, y, el, editing) {
  openBoxView(st, x, y, el, editing, { draftGet, draftSave, submit });
}

// ---------------------------------------------------------------- 提交（本页直连，不经父页代理）

// 与 ops 插件 UiNoteBody 的 8 个字段一一对应；顺序照模型声明，便于人工比对。
function buildBody(el, text) {
  const r = el.getBoundingClientRect();
  let cs = null;
  try { cs = getComputedStyle(el); } catch (err) { cs = null; }
  const style = cs ? [
    'font-size:' + cs.fontSize,
    'color:' + cs.color,
    'background:' + cs.backgroundColor,
    'display:' + cs.display,
    'width:' + Math.round(r.width) + 'px',
    'height:' + Math.round(r.height) + 'px',
    'padding:' + cs.padding,
    'margin:' + cs.margin,
    'gap:' + (cs.gap || '-'),
    'font-weight:' + cs.fontWeight,
  ].join(';') : '';
  return {
    selector: uniqueSel(el),
    text: text,
    page: pageKey(),
    elem: (el.tagName + ' ' + String(el.textContent || '').trim().slice(0, 30)).trim(),
    html: String(el.outerHTML || '').slice(0, HTML_MAX),
    style: style.slice(0, STYLE_MAX),
    x: Math.round(r.left),
    y: Math.round(r.top),
  };
}

async function postJson(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(body),
  });
  let data = null;
  try { data = await res.json(); } catch (err) { data = null; }
  if (!res.ok) {
    const detail = (data && data.detail) ? data.detail : ('HTTP ' + res.status);
    throw new Error(String(detail));
  }
  return data || {};
}

function emit(type, detail) {
  try { document.dispatchEvent(new CustomEvent(type, { detail: detail || {} })); } catch (err) { /* 老浏览器无 CustomEvent 构造器 */ }
}

async function submit() {
  if (!st.box || !st.cur) return;
  const ta = st.box.querySelector('textarea');
  const text = String(ta ? ta.value : '').trim();
  if (!text) { boxErr(st, '先写点什么再保存'); if (ta) ta.focus(); return; }
  boxErr(st, '');
  setBusy(st, true);
  const editing = st.editing;
  try {
    let out;
    if (editing && editing.id) {
      out = await postJson(API_UPDATE, { id: editing.id, text: text });
      emit('v2:note-saved', { id: editing.id, edit: true, open: out.open });
    } else {
      const body = buildBody(st.cur, text);
      out = await postJson(API_ADD, body);
      draftClear(body.selector);
      emit('v2:note-saved', { id: (out.note && out.note.id) || '', open: out.open });
    }
    closeBox(st);
    refreshNotes();
  } catch (err) {
    const message = (err && err.message) ? err.message : String(err);
    boxErr(st, '保存失败：' + message + '（可再点保存重试）');
    setBusy(st, false);
    emit('v2:note-error', { message: message });
  }
}

// ---------------------------------------------------------------- pin（本页已有标注）

const NOTE_LOCK_MSG = '🔒 全景模拟模式下已锁定标注功能';
function isSimReplay() {
  return !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay());
}
function notifyLocked() {
  try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: NOTE_LOCK_MSG } })); } catch (err) { /* 忽略 */ }
}

function renderPins() {
  clearPins();
  if (isSimReplay()) { setBadge(st, 0); return; }
  ensureDom(st);
  let seq = 0;
  let lost = 0;
  st.notes.forEach(function (note) {
    if (!note) return;
    const target = resolveTarget(note);
    if (!target) { lost += 1; return; }        // 锚点彻底失效：计入角标，本页不画鬼影
    const r = target.getBoundingClientRect();
    if (!r.width && !r.height) return;         // 隐藏元素（页签未激活等）
    // 2026-11-06（P4）：整块移出视口不画。
    if (r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) return;
    seq += 1;
    const pin = mk('div', 'un-pin');
    pin.textContent = String(seq);
    pin.title = String(note.id || '') + (note.text ? ' · ' + note.text : '');
    pin.style.left = Math.max(2, r.left - 9) + 'px';
    pin.style.top = Math.max(2, r.top - 9) + 'px';
    pin.addEventListener('click', function (event) {
      event.preventDefault();
      event.stopPropagation();
      openBox(r.left, r.top, target, note);
    });
    document.body.append(pin);
  });
  setBadge(st, lost);
}

let repaintTimer = 0;
function repaint() {
  if (repaintTimer) return;
  repaintTimer = setTimeout(function () {
    repaintTimer = 0;
    if (st.on) {
      if (st.box) { if (st.cur) paintHi(st, st.cur); return; }   // 输入框中：高亮锁定目标，不跟鼠标
      if (st.hi) st.hi.hidden = true;
    }
    renderPins();
  }, 100);
}

let _lastPage = '';

async function refreshNotes() {
  const mine = pageKey();
  // 2026-11-06（P1）：页面标识变了（切卡）先清掉旧圆的点 —— 等 fetch 回来再清的话，
  //   上一张卡的圆点会在新卡的屏幕上停一拍，看起来就像「串卡」。
  if (mine !== _lastPage) {
    _lastPage = mine;
    st.notes = [];
    renderPins();
  }
  try {
    const res = await fetch(API_LIST + '?status=open', { cache: 'no-store', headers: { Accept: 'application/json' } });
    if (!res.ok) return;
    const data = await res.json();
    const rows = (data && Array.isArray(data.notes)) ? data.notes : [];
    // 只收本页（page 完全相同）的 v2 标注：selector 只在本文档上下文有效，
    // 别的卡/旧页的 selector 在这里查必然落空，画出来只会是鬼影。
    st.notes = rows.filter(function (n) {
      return n && String(n.page || '') === mine;
    });
    renderPins();
    // 切卡/首次进页时卡片 DOM 往往还没挂完：120ms 后补画一次（锚点一出现就能看见）。
    setTimeout(renderPins, 120);
  } catch (err) { /* 列表拉不到不影响标注：写盘路径与列表路径互不依赖 */ }
}

// ---------------------------------------------------------------- 模式

function setMode(next) {
  const on = !!next;
  if (on && isSimReplay()) { notifyLocked(); return; }
  if (st.on === on) { paintButton(st); return; }
  st.on = on;
  ensureDom(st);
  document.documentElement.style.cursor = on ? 'crosshair' : '';
  st.hud.hidden = !on;
  paintButton(st);
  if (!on) {
    st.hi.hidden = true;
    st.tip.hidden = true;
    closeBox(st);
    renderPins();            // pin 常驻：退出模式后仍然看得到标过哪里
  } else {
    refreshNotes();
  }
  if (typeof st.onMode === 'function') {
    try { st.onMode(on); } catch (err) { /* 回调出错不影响模式本身 */ }
  }
  emit('v2:note-mode', { on: on });
}

function toggle() {
  setMode(!st.on);
}

// ---------------------------------------------------------------- 事件（全部 capture：抢在卡片自身处理器之前）

function bindEvents() {
  document.addEventListener('mousemove', function (event) {
    if (!st.on) return;
    if (st.box) return;                        // 输入框中：高亮锁定在当前目标，不跟鼠标跑
    const target = event.target;
    if (isShellUi(target)) { st.hi.hidden = true; st.tip.hidden = true; return; }
    const el = pickAt(event.clientX, event.clientY, false);
    if (!el) { st.hi.hidden = true; st.tip.hidden = true; return; }
    paintHi(st, el);
    paintTip(st, event.clientX, event.clientY, describe(el));
  }, true);

  document.addEventListener('click', function (event) {
    if (!st.on) return;
    const target = event.target;
    if (isShellUi(target)) return;             // 壳自己的按钮/抽屉：放行（否则退不出模式）
    // 拦截：卡片自身的 click 处理器不得跟着跑（旧页做法：capture + preventDefault）
    event.preventDefault();
    event.stopPropagation();
    if (event.stopImmediatePropagation) event.stopImmediatePropagation();
    const el = pickAt(event.clientX, event.clientY, true);   // 点击：强制重算绘制层，不吃缓存
    if (!el) return;
    openBox(event.clientX, event.clientY, el, null);
  }, true);

  // 标注模式下吞掉 dblclick：卡片里「双击展开/收起」会误触发（旧页同款）
  document.addEventListener('dblclick', function (event) {
    if (!st.on) return;
    if (isShellUi(event.target)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.stopImmediatePropagation) event.stopImmediatePropagation();
  }, true);

  // 右键退出（与旧页一致）：输入框内放行（保留原生复制/粘贴），框内右键不动模式。
  document.addEventListener('contextmenu', function (event) {
    if (!st.on) return;
    const target = event.target;
    if (target && target.tagName === 'TEXTAREA') return;
    if (st.box && st.box.contains && st.box.contains(target)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.stopImmediatePropagation) event.stopImmediatePropagation();
    setMode(false);
  }, true);

  // ESC：先收输入框，再退模式（任务书：ESC 退出模式）。
  // 必须 stopImmediatePropagation：壳自己在 document 上也有 ESC（关搜索/关抽屉），
  // 同一节点上的监听靠 stopPropagation 拦不住，会一按 ESC 连抽屉一起关。
  document.addEventListener('keydown', function (event) {
    if (!st.on) return;
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    if (event.stopImmediatePropagation) event.stopImmediatePropagation();
    if (st.box) { closeBox(st); return; }
    setMode(false);
  }, true);

  window.addEventListener('scroll', repaint, true);
  window.addEventListener('resize', function () {
    applyFabPos(st.fabBtn);      // 窗口变小后按钮不能跑出视口
    repaint();
  });
  window.addEventListener('panel:sim-clock-change', function () {
    if (isSimReplay()) {
      if (st.on) setMode(false);
      clearPins();
      setBadge(st, 0);
    } else {
      renderPins();
    }
  });
}

// ---------------------------------------------------------------- 父页握手（仅嵌入旧页时；提交仍走本页直连）

function inFrame() {
  return window.parent !== window;
}

// 父页 origin：iframe 内只能从 document.referrer 拿，解析失败用 '*'（不写死端口：
// 8800/8801 都可能嵌 /v2/，硬编码会静默失效 —— 与 shell.js::parentOrigin 同口径）
function parentOrigin() {
  try {
    if (document.referrer) {
      const u = new URL(document.referrer);
      if (u.origin && u.origin !== 'null') return u.origin;
    }
  } catch (err) { /* 解析失败 → '*' */ }
  return '*';
}

function hello() {
  if (!inFrame()) return;
  try { window.parent.postMessage({ type: MSG_HELLO, page: pageKey() }, parentOrigin()); } catch (err) { /* 忽略 */ }
}

function bindParentMessages() {
  if (!inFrame()) return;
  window.addEventListener('message', function (event) {
    if (event.source !== window.parent) return;   // 只认父页（同页脚本/别的 iframe 一律不接）
    const d = event.data || {};
    if (d.type === MSG_SET_MODE) { setMode(d.on); return; }
    if (d.type === MSG_LIST) {
      const mine = pageKey();
      st.notes = (Array.isArray(d.notes) ? d.notes : []).filter(function (n) {
        return n && String(n.page || '') === mine;
      });
      renderPins();
      return;
    }
  });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hello);
  else hello();
}

// ---------------------------------------------------------------- 对外

function syncEntry() {
  const next = ensureButton(st);
  if (next !== st.btn) st.btn = next;
  bindFabDrag(st, st.btn, toggle);
  paintButton(st);
  return st.btn;
}

function init(options) {
  const opts = options || {};
  if (typeof opts.onMode === 'function') st.onMode = opts.onMode;
  if (typeof opts.cardKey === 'function') st.cardKey = opts.cardKey;
  syncEntry();
  if (st.inited) { paintButton(st); return api; }
  st.inited = true;
  bindEvents();
  bindParentMessages();
  paintButton(st);
  // pin 常驻：进页就把本页已有标注画出来（原先只在开标注模式时才拉列表）
  refreshNotes();
  return api;
}

function isOn() {
  return st.on;
}

const api = {
  init: init,
  setMode: setMode,
  toggle: toggle,
  isOn: isOn,
  pageKey: pageKey,
  refresh: refreshNotes,
  syncEntry: syncEntry,
  describe: describe,
  path: path,
};

if (typeof window !== 'undefined') window.__v2Note = api;
export default api;
