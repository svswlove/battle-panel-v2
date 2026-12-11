// concept 卡 · 占位芯片点击与主从分栏切换 harness（jsdom，无浏览器、无网络）
//
// 用途：验证现代主从分栏中——卡内点 [data-open-kline] / [data-open-amv] 芯片
//   **不得**触发主从选中切换（不误开该卡详情请求），而点击概念卡本体仍然切换详情，
//   且可点成分股芯片挂载完整同概念成分股池 `_klineList`。
//
// 跑法：
//   node app/plugins/concept/tests/harness_chip_click.mjs
//
// 输出：一行 JSON（每项断言 + 调用计数），退出码 0=全过。不参与 pytest，不被 core 加载。

import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { dirname, join, resolve } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(HERE, '..', 'frontend.js');

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* 向上查找 node_modules */ }
  let cur = HERE;
  while (true) {
    const cand = join(cur, 'node_modules', 'jsdom');
    if (existsSync(cand)) return req(cand);
    const parent = dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  throw new Error('找不到 jsdom 模块');
}

const { JSDOM } = loadJsdom();
const dom = new JSDOM('<!doctype html><html><body><div id="host"></div></body></html>', {
  url: 'http://127.0.0.1:8810/',
  pretendToBeVisual: true,
});
const { window } = dom;
globalThis.window = window;
globalThis.document = window.document;
globalThis.CustomEvent = window.CustomEvent;
globalThis.getComputedStyle = window.getComputedStyle.bind(window);
globalThis.requestAnimationFrame = window.requestAnimationFrame.bind(window);
globalThis.cancelAnimationFrame = window.cancelAnimationFrame.bind(window);

// 假数据：两张活跃卡（第一张默认自动加载，第二张带股票与板块芯片）
const CONCEPT = {
  ok: true,
  updated: '2026-12-11',
  counts: { active: 2, watch: 0, chain: 0, archived: 0, hot: 2, warm: 0, cool: 0 },
  active: [
    {
      name: '算力基建',
      slug: '算力基建',
      heat: 'hot',
      stage_short: '主升',
      logic: '资本开支加速',
      duration: '1-2年',
      updated: '2026-12-11',
      next_node: '光模块交付',
      targets: ['中际旭创', '新易盛'],
      targets_detail: [
        { name: '中际旭创', code: '300308.SZ' },
        { name: '新易盛', code: '300502.SZ' },
      ],
      sectors_list: [{ name: 'CPO概念', code: '886033.TI', src: '精确' }],
    },
    {
      name: '物理AI',
      slug: '物理AI',
      heat: 'hot',
      stage_short: '主升',
      logic: '算力+本体',
      duration: '3日',
      updated: '2026-12-11',
      next_node: '周一看承接',
      targets: ['中大力德', '索辰科技'],
      targets_detail: [
        { name: '中大力德', code: '002896.SZ' },
        { name: '索辰科技', code: '688507.SH' },
      ],
      sectors_list: [{ name: '机器人', code: '881167.TI', src: '精确' }],
    },
  ],
  watch: [],
  chain: [],
  archived: [],
};

const calls = { get: [], detailSlugs: [] };
const api = {
  async get(path) {
    calls.get.push(path);
    if (path === '/api/concept.json') return JSON.parse(JSON.stringify(CONCEPT));
    if (path.indexOf('/api/concept.json?slug=') === 0) {
      const slug = decodeURIComponent(path.split('slug=')[1] || '');
      calls.detailSlugs.push(slug);
      return { ok: true, slug, html: '<p>' + slug + ' 概况正文</p>' };
    }
    throw new Error('unexpected GET ' + path);
  },
};

const mod = await import('file://' + SRC.replace(/\\/g, '/'));
const card = mod.default.cards.find((c) => c.id === 'concept.main');
const root = window.document.getElementById('host');

const out = { ok: true, checks: {}, calls };
const check = (name, cond, extra) => {
  out.checks[name] = cond ? 'PASS' : ('FAIL' + (extra ? ' ' + extra : ''));
  if (!cond) out.ok = false;
};
const click = (el) => el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));

await card.mount(root, { api, plugin: { id: 'concept' }, card: { id: 'concept.main' }, log() {} });
await new Promise((r) => setTimeout(r, 20));

const masterCards = root.querySelectorAll('.cp-mcard[data-cpselect]');
const secondCard = masterCards[1];
const klineChip = secondCard ? secondCard.querySelector('[data-open-kline]') : null;
const amvChip = root.querySelector('.cp-detail [data-open-amv]');

check('渲染两张概念卡与右侧详情', masterCards.length === 2 && !!root.querySelector('.cp-detail .cp-md'));
check('第二张卡渲染出个股芯片', !!klineChip, String(!!klineChip));
check('详情渲染出板块芯片', !!amvChip, String(!!amvChip));
check('挂载期只加载首概念详情一次', calls.detailSlugs.length === 1 && calls.detailSlugs[0] === '算力基建', JSON.stringify(calls));
check('个股芯片透传同概念多股并列池', Array.isArray(klineChip && klineChip._klineList) && klineChip._klineList.length === 2);

// ---- 1. 点第二张卡内的个股芯片：不得切到第二张卡详情 ----
click(klineChip);
await new Promise((r) => setTimeout(r, 20));
check('点个股芯片不触发第二张卡详情请求', calls.detailSlugs.length === 1, JSON.stringify(calls.detailSlugs));
check('首张卡仍保持选中态', masterCards[0].classList.contains('is-selected'));

// ---- 2. 点详情区板块芯片：不得发新详情请求 ----
click(amvChip);
await new Promise((r) => setTimeout(r, 20));
check('点板块芯片不发详情请求', calls.detailSlugs.length === 1, JSON.stringify(calls.detailSlugs));

// ---- 3. 点第二张概念卡标题：切换选中并拉取第二张概念详情 ----
click(secondCard.querySelector('.cp-mcard-name'));
await new Promise((r) => setTimeout(r, 25));
check('点第二张概念卡切换选中并加载详情', calls.detailSlugs.length === 2 && calls.detailSlugs[1] === '物理AI', JSON.stringify(calls.detailSlugs));
check('第二张卡进入选中态', secondCard.classList.contains('is-selected'));

await card.unmount();
console.log(JSON.stringify(out));
process.exit(out.ok ? 0 : 1);
