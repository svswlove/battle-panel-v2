// selection 卡 · 虚拟滚动/交互 harness（jsdom，无浏览器，对接实服 :8810）
//
// 用途：在没有浏览器时验证「8.2MB 载荷 → 首屏 DOM 行数受控」这条核心纪律，
// 并对排序 / 分组切换 / 筛选 / 池二次点击做真实调用（api 打真 8810 端点；跑完通过 finally 完整复原偏好与选股池）。
//
// 跑法（自动向上解析 OH-WorkSpace/node_modules/jsdom，也可显式指定 NODE_PATH）：
//   node app/plugins/selection/tests/harness_virtualscroll.mjs
//
// 输出：一行 JSON（每项断言 + 耗时），退出码 0=全过。本文件不参与 pytest，也不被 core 加载。

import { existsSync } from 'node:fs';
import { createRequire, registerHooks } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PANEL_ROOT = resolve(HERE, '..', '..', '..', '..');
const APP_DIR = resolve(PANEL_ROOT, 'app');
const SRC = resolve(HERE, '..', 'frontend.js');
const BASE = process.env.PANEL_BASE || 'http://127.0.0.1:8810';
const ROW_H = 42;
const BUFFER = 6;

// 同步 ESM 钩子：使 cells.js 的 `/web/shared/format.js` 解析到本仓本地路径
registerHooks({
  resolve(specifier, context, nextResolve) {
    const clean = specifier.split('?', 1)[0];
    if (clean.startsWith('/web/')) {
      return { url: pathToFileURL(join(APP_DIR, clean.slice(1))).href, shortCircuit: true };
    }
    if (clean.startsWith('/static/')) {
      return { url: pathToFileURL(join(APP_DIR, 'web', clean.slice('/static/'.length))).href, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* 继续向上查找 */ }
  const extraRoots = [];
  if (process.env.NODE_PATH) {
    for (const p of process.env.NODE_PATH.split(/[;:]/)) if (p.trim()) extraRoots.push(p.trim());
  }
  let cur = HERE;
  while (true) {
    extraRoots.push(join(cur, 'node_modules'));
    const parent = dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  for (const dir of extraRoots) {
    const cand = join(dir, 'jsdom');
    if (existsSync(cand)) return req(cand);
  }
  throw new Error('找不到 jsdom 模块（请安装或设置 NODE_PATH）');
}

const { JSDOM } = loadJsdom();

const dom = new JSDOM('<!doctype html><html><body><div id="host"></div></body></html>', {
  url: BASE + '/v2/',
  pretendToBeVisual: true,
});
const { window } = dom;
for (const key of ['document', 'window', 'localStorage', 'performance', 'requestAnimationFrame',
  'cancelAnimationFrame', 'setTimeout', 'clearTimeout', 'Event', 'MouseEvent', 'KeyboardEvent',
  'CustomEvent', 'HTMLElement', 'Node']) {
  if (!(key in globalThis) || key === 'document' || key === 'window') {
    try { globalThis[key] = window[key]; } catch { /* 只读全局忽略 */ }
  }
}
globalThis.window = window;
globalThis.document = window.document;
globalThis.localStorage = window.localStorage;
globalThis.requestAnimationFrame = window.requestAnimationFrame.bind(window);
globalThis.cancelAnimationFrame = window.cancelAnimationFrame.bind(window);

const calls = { get: [], post: [] };
const api = {
  base: '/api/p/selection',
  async get(path) {
    calls.get.push(path);
    const res = await fetch(BASE + path, { headers: { Accept: 'application/json' } });
    const text = await res.text();
    if (!res.ok) throw new Error('GET ' + path + ' -> ' + res.status + ': ' + text.slice(0, 200));
    return text ? JSON.parse(text) : null;
  },
  async post(path, body) {
    calls.post.push(path);
    const res = await fetch(BASE + path, {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify(body == null ? {} : body),
    });
    const text = await res.text();
    if (!res.ok) throw new Error('POST ' + path + ' -> ' + res.status + ': ' + text.slice(0, 200));
    return text ? JSON.parse(text) : null;
  },
};

const mod = await import(pathToFileURL(SRC).href);
const card = mod.default.cards.find((c) => c.id === 'selection.main');
const root = window.document.getElementById('host');

const out = { ok: true, checks: {}, ms: {} };
const check = (name, cond, extra) => {
  out.checks[name] = cond ? 'PASS' : ('FAIL' + (extra ? ' ' + extra : ''));
  if (!cond) out.ok = false;
};

const t0 = performance.now();
// 直连辅助（不经过被监控的 api 对象，避免污染端点断言）
const raw = async (method, path, body) => {
  const res = await fetch(BASE + path, {
    method,
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  return text ? JSON.parse(text) : null;
};

// ---- 生产态快照（harness 会真实打写端点；跑完必须原样写回，不留脏数据）----
const PREF_KEYS = [
  'pools', 'ma', 'pin', 'boards', 'boardOn', 'sigs', 'inds', 'cons', 'hot',
  'maBy', 'ntype', 'mcap', 'mainline', 'zgClean', 'liveGroups',
];
const beforePrefs = await raw('GET', '/api/selection_prefs');
const beforePool = await raw('GET', '/api/selection_pool');
const restore = async () => {
  const body = {};
  PREF_KEYS.forEach((k) => { if (beforePrefs && beforePrefs[k] !== undefined) body[k] = beforePrefs[k]; });
  await raw('POST', '/api/selection_prefs', body);
  const nowPool = await raw('GET', '/api/selection_pool');
  const have = new Set((nowPool.items || []).map((x) => x.code));
  const want = new Set((beforePool.items || []).map((x) => x.code));
  const gid = (beforePool && beforePool.group_id) || '';
  for (const x of beforePool.items || []) {
    if (!have.has(x.code)) {
      await raw('POST', '/api/p/watchlist/add', { kind: 'stock', code: x.code, name: x.name || '', group: gid });
    }
  }
  for (const c of have) {
    if (!want.has(c)) await raw('POST', '/api/p/watchlist/remove', { code: c });
  }
};

try {
  await card.mount(root, { api, plugin: { id: 'selection' }, card: { id: 'selection.main' }, log() {} });
  out.ms.mount = Math.round(performance.now() - t0);

  // ---- 首屏（默认卡片网格） ----
  const paintAttr = root.getAttribute('data-paint-ms');
  out.ms.paint = paintAttr ? Number(paintAttr) : null;
  const cardEls = () => root.querySelectorAll('.sel-bcard');
  const rowEls = () => root.querySelectorAll('.sel-r');
  const statText = root.querySelector('.sel-stat')?.textContent || '';
  const groupCount = Number((statText.match(/原始\s*(\d+)\s*行/) || [])[1] || 0);
  out.rows = { cardDom: cardEls().length, groupRaw: groupCount, viewAttr: Number(root.getAttribute('data-rows')) };
  check('首屏记录了 paint 耗时', paintAttr != null, paintAttr);
  check('首屏默认卡片网格 DOM 受控（<=60）', cardEls().length > 0 && cardEls().length <= 60, String(cardEls().length));
  // 切紧凑列表继续校验 ROW_H=42 虚拟滚动
  const listBtn = root.querySelector('[data-viewmode="list"]');
  if (listBtn) listBtn.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
  out.rows.dom = rowEls().length;
  check('紧凑列表 DOM 行数受控（<=60）', rowEls().length > 0 && rowEls().length <= 60, String(rowEls().length));
  check('当前分组原始行数 >= DOM 行数', groupCount >= rowEls().length,
    'raw=' + groupCount + ' dom=' + rowEls().length);
  check('所有读端点都打到绝对 /api/ 路径', calls.get.every((p) => p.startsWith('/api/')), JSON.stringify(calls.get));
  check('筛选条不再渲染已退役的热门板块按钮', !(root.querySelector('.sel-fbar')?.textContent || '').includes('热门板块'));

  // ---- 切到最大分组（砖形图）----
  const bigTab = Array.from(root.querySelectorAll('.sel-tab'))
    .find((b) => (b.textContent || '').startsWith('砖形图'));
  if (bigTab) {
    const t1 = performance.now();
    bigTab.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    out.ms.switchGroup = Math.round(performance.now() - t1);
    const stat2 = root.querySelector('.sel-stat')?.textContent || '';
    const raw2 = Number((stat2.match(/原始\s*(\d+)\s*行/) || [])[1] || 0);
    out.rows.bigGroupRaw = raw2;
    check('最大分组仍只渲染可视行（<=60）', rowEls().length <= 60,
      'raw=' + raw2 + ' dom=' + rowEls().length);
  }

  // ---- 滚动：窗口移动但仍只渲染可视行（使用 ROW_H = 42）----
  const vp = root.querySelector('.sel-vp');
  const fengTab = Array.from(root.querySelectorAll('.sel-tab'))
    .find((b) => (b.textContent || '').startsWith('动能'));
  if (fengTab) fengTab.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
  const scrollTotal = Number((root.querySelector('.sel-stat')?.textContent || '')
    .match(/显示\s*(\d+)\s*行/)?.[1] || 0);
  out.rows.scrollGroup = scrollTotal;
  let fakeTop = 0;
  Object.defineProperty(vp, 'scrollTop', {
    configurable: true,
    get() { return fakeTop; },
    set(v) { fakeTop = Number(v) || 0; },
  });
  const targetTop = ROW_H * Math.max(1, Math.min(20, Math.max(1, scrollTotal - 8)));
  vp.scrollTop = targetTop;
  vp.dispatchEvent(new window.Event('scroll'));
  await new Promise((r) => setTimeout(r, 60));
  const tops = Array.from(rowEls()).map((el) => parseInt(el.style.top, 10));
  const wantMin = Math.max(0, Math.floor(targetTop / ROW_H) - BUFFER) * ROW_H;
  if (scrollTotal > 12) {
    check('滚动后行偏移跟随 scrollTop', tops.length > 0 && Math.min(...tops) >= wantMin,
      'minTop=' + Math.min(...tops) + ' want>=' + wantMin);
    check('滚动后首行不在顶端（窗口真的移了）', tops.length > 0 && Math.min(...tops) > 0,
      'minTop=' + Math.min(...tops));
  }
  check('滚动后 DOM 行数仍受控（<=60）', rowEls().length <= 60, String(rowEls().length));

  // ---- 排序：点「涨幅」表头，缺值沉底 ----
  const sortHead = root.querySelector('[data-sort="pct"]');
  sortHead.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
  const firstVals = Array.from(rowEls()).slice(0, 5)
    .map((el) => el.querySelectorAll('.c')[2]?.textContent || '');
  check('排序后首屏行有涨幅值', firstVals.every((v) => v.trim() !== ''), JSON.stringify(firstVals));
  check('排序箭头出现在表头', /▼|▲/.test(root.querySelector('[data-sort="pct"]').textContent));

  // ---- 筛选：点「股票池」下拉托盘（v0.3 [data-panel="pool"]）改池并验证防抖 POST + 回读一致 ----
  const poolDrop = root.querySelector('[data-panel="pool"]');
  poolDrop.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
  const cbStar = root.querySelector('[data-poolopt="star"]');
  const cbBse = root.querySelector('[data-poolopt="bse"]');
  const origStar = cbStar.checked;
  const origBse = cbBse.checked;
  cbStar.checked = !origStar;
  cbStar.dispatchEvent(new window.Event('change', { bubbles: true }));
  cbBse.checked = !origBse;
  cbBse.dispatchEvent(new window.Event('change', { bubbles: true }));
  await new Promise((r) => setTimeout(r, 600));   // 等 300ms 防抖 + POST + 回读
  const afterFilter = Number((root.querySelector('.sel-stat')?.textContent || '')
    .match(/显示\s*(\d+)\s*行/)?.[1] || -1);
  out.rows.afterPoolFilter = afterFilter;
  check('股票池切换后视图有效', afterFilter >= 0, String(afterFilter));
  check('筛选偏好走了 POST', calls.post.includes('/api/selection_prefs'), JSON.stringify(calls.post));
  check('筛选偏好回读一致提示', (root.querySelector('.sel-okbar')?.textContent || '').includes('回读一致'),
    root.querySelector('.sel-okbar')?.textContent || '(无状态条)');

  // ---- 池 ★ 二次点击：第一次只点亮，第二次才 POST /api/p/watchlist/add|remove ----
  const starBtn = root.querySelector('[data-pool]');
  if (starBtn) {
    const code = starBtn.getAttribute('data-pool');
    const wasIn = starBtn.classList.contains('on');
    starBtn.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    check('第一次点击只点亮确认文案（不发请求）',
      starBtn.getAttribute('data-arm') === '1' && /确认/.test(starBtn.textContent),
      starBtn.textContent);
    const postBefore = calls.post.length;
    starBtn.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 800));
    const wrote = calls.post.slice(postBefore);
    check('第二次点击才发写请求', wrote.length === 1, JSON.stringify(wrote));
    check('写端点按当前池态选择 watchlist add/remove',
      wrote[0] === (wasIn ? '/api/p/watchlist/remove' : '/api/p/watchlist/add'), wrote[0]);
    const starAfter = Array.from(root.querySelectorAll('[data-pool]'))
      .find((b) => b.getAttribute('data-pool') === code);
    if (starAfter) {
      starAfter.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
      starAfter.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 800));
    }
  }

  // ---- unmount ----
  await card.unmount();
  check('unmount 后状态释放', card._sel === null, String(card._sel));
  check('unmount 后 root 仍可访问（无异常）', !!root.isConnected);
} finally {
  if (card._sel) await card.unmount();
  await restore();
}

// ---- 生产态复原校验 ----
const afterPrefs = await raw('GET', '/api/selection_prefs');
const afterPool = await raw('GET', '/api/selection_pool');
check('偏好已复原（含新增全部键）',
  PREF_KEYS.every((k) => JSON.stringify(afterPrefs?.[k]) === JSON.stringify(beforePrefs?.[k])),
  JSON.stringify({ before: beforePrefs?.pools, after: afterPrefs?.pools }));
check('选股池已复原',
  JSON.stringify((afterPool.items || []).map((x) => x.code).sort())
  === JSON.stringify((beforePool.items || []).map((x) => x.code).sort()),
  String((afterPool.items || []).length));

out.gets = calls.get;
out.posts = calls.post;
console.log(JSON.stringify(out, null, 1));
dom.window.close();
process.exit(out.ok ? 0 : 1);
