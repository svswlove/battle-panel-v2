// valuation 卡片 · 皮肤桥接、主题同步、工具条升级与 PEG 筛选列表 K 线透传离线单测
// 跑法：node --test app/plugins/valuation/tests/js/valuation_frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PLUGIN_DIR = dirname(dirname(HERE));

// 1. 纯 Node（无 window / document）直接 import 全部模块，验证 import 期零 DOM 依赖与副作用
assert.equal(typeof globalThis.document, 'undefined', 'import 前不应存在全局 document');

import {
  buildIndustryOpenDetail,
  collectFrameStockList,
  describeArtifactStatus,
  fmtAge,
  fmtSize,
  resolvePanelMode,
} from '../../frontend/helpers.js';
import {
  EMBED_CLASS,
  SKIN_CSS,
  SKIN_ID,
  TOKEN_MAP,
  applySkin,
  enhance,
  readPanelTokens,
} from '../../frontend/skin.js';
import valuationMod from '../../frontend.js';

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

function buildMockDashboardHtml() {
  return `<!doctype html><html lang="zh-CN" data-mode="dark"><head><title>PEG</title></head><body>
    <canvas id="starfield"></canvas>
    <div class="wrap">
      <header>
        <div>
          <h1>PEG 估值选股仪表盘<span class="h1-sep"> · </span>低估成长股雷达</h1>
          <div class="sub market-line" id="marketLine">市场背景｜上证 3400</div>
        </div>
        <div class="badges"><span class="badge">数据时间</span></div>
      </header>
      <div class="tabs">
        <button class="tab on" data-tab="scan">估值扫描</button>
        <button class="tab" data-tab="revision">预期修正</button>
      </div>
      <div id="tab-scan" class="tab-view">
        <div class="kpis" id="kpis">
          <div class="kpi"><div class="label">候选股池</div><div class="value">120</div><div class="hint">n=池</div></div>
        </div>
        <div class="kpi-drawer" id="kpiDrawer">
          <button>其余 7 项指标</button>
          <div class="more-kpis" id="kpisMore">
            <div class="kpi"><div class="label">PEG&lt;1 占比</div><div class="value">55.0%</div><div class="hint">66/120</div></div>
          </div>
        </div>
        <details class="notice-strip"><summary>读法声明</summary><div>横截面画像</div></details>
        <details class="meta-note" id="scoreNoteBox"><summary>六维打分</summary><div id="scoreNote">说明</div></details>
        <details class="meta-note" id="pmNoteBox"><summary>本期口径诊断</summary><div id="pmNote">口径</div></details>
        <div class="panel">
          <h2>PE-G 散点象限图<span>PEG = 前向PE ÷ (G×100)</span></h2>
          <div class="legend"><span id="scLegend"><span><i></i>PEG&lt;1 低估</span></span></div>
          <div id="scatterChart"><svg viewBox="0 0 600 300"><line x1="0" y1="10" x2="600" y2="10" stroke="rgba(88,166,255,.06)"/><text x="10" y="20" fill="#8fa3bf">增速</text></svg></div>
        </div>
        <div class="panel">
          <h2>低估成长股池<span>按 PEG 升序</span></h2>
          <table id="poolTable">
            <thead><tr id="thead"><th class="l fz fz0"></th><th class="l fz fz1">#</th><th class="l fz fz2">代码</th><th class="l fz fz3">名称</th><th class="l fz fz4">行业</th><th>PEG</th></tr></thead>
            <tbody id="tbody">
              <tr data-code="601138" data-name="工业富联"><td class="l fz fz0"></td><td class="l fz fz1">1</td><td class="l fz fz2">601138</td><td class="l fz fz3"><b class="nm-link">工业富联</b></td><td class="l fz fz4">消费电子</td><td>0.39</td></tr>
              <tr data-code="300750" data-name="宁德时代"><td class="l fz fz0"></td><td class="l fz fz1">2</td><td class="l fz fz2">300750</td><td class="l fz fz3"><b class="nm-link">宁德时代</b></td><td class="l fz fz4">电池</td><td>0.55</td></tr>
              <tr data-code="688825" data-name="长鑫科技"><td class="l fz fz0"></td><td class="l fz fz1">3</td><td class="l fz fz2">688825</td><td class="l fz fz3"><b class="nm-link">长鑫科技</b></td><td class="l fz fz4">半导体</td><td>0.24</td></tr>
              <tr data-code="002475" data-name="立讯精密"><td class="l fz fz0"></td><td class="l fz fz1">4</td><td class="l fz fz2">002475</td><td class="l fz fz3"><b class="nm-link">立讯精密</b></td><td class="l fz fz4">消费电子</td><td>0.47</td></tr>
              <tr data-code="000001" data-name="隐藏股" style="display:none"><td class="l fz fz0"></td><td class="l fz fz1">5</td><td class="l fz fz2">000001</td><td class="l fz fz3"><b class="nm-link">隐藏股</b></td><td class="l fz fz4">银行</td><td>0.90</td></tr>
            </tbody>
          </table>
        </div>
        <div class="charts-2"><div class="panel chart-box"><h2>低估 TOP10</h2><div id="top10Chart"></div></div><div class="panel chart-box"><h2>行业中性低估榜</h2><div id="topNeutralChart"></div></div></div>
        <div class="charts-2"><div class="panel chart-box"><h2>PEG 分布</h2><div id="pegChart"></div></div><div class="panel chart-box"><h2>PEG 分层占比</h2><div id="donutChart"></div></div></div>
        <div class="panel"><h2>行业估值走廊</h2><div id="corridorChart"></div></div>
        <div class="charts-2"><div class="panel chart-box"><h2>风险标记</h2><div id="riskTable"><table><tbody><tr data-code="600519" data-name="贵州茅台"><td>贵州茅台</td></tr><tr data-code="000858" data-name="五粮液"><td>五粮液</td></tr></tbody></table></div></div><div class="panel chart-box"><h2>预测分歧度</h2><div id="spreadChart"></div></div></div>
        <div class="panel"><h2>数据覆盖透视</h2><div id="covMcChart"></div></div>
      </div>
    </div>
  </body></html>`;
}

test('import 期零 DOM 副作用、单文件 <= 600 行且全目录零裸色红线达标', () => {
  assert.equal(valuationMod.cards[0].id, 'valuation.main');
  assert.deepEqual(readPanelTokens(), []);

  for (const rel of ['frontend.js', 'frontend/skin.js', 'frontend/helpers.js']) {
    const src = readFileSync(join(PLUGIN_DIR, rel), 'utf8');
    const lines = src.split(/\r?\n/).length;
    assert.ok(lines <= 600, `${rel} 超出 600 行限制: ${lines}`);
    assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(src), false, `${rel} 含裸 hex 色值`);
    assert.equal(/\b(?:rgb|hsl)a?\s*\(/i.test(src), false, `${rel} 含 rgb/hsl 色值`);
  }

  assert.ok(SKIN_CSS.includes('backdrop-filter:var(--pop-blur)'));
  assert.ok(SKIN_CSS.includes('var(--row-hover)'));
  assert.ok(SKIN_CSS.includes('::-webkit-scrollbar'));
  assert.ok(SKIN_CSS.includes('.panel svg text:not([fill^="var("])'));
});

test('纯辅助函数：新鲜度/偏旧警示、明暗模式推导与 PEG 列表过滤', () => {
  assert.equal(fmtSize(512 * 1024), '512 KB');
  assert.equal(fmtSize(2.5 * 1024 * 1024), '2.5 MB');
  assert.equal(fmtAge(1800), '30 分钟前');
  assert.equal(fmtAge(7200), '2 小时前');
  assert.equal(fmtAge(2 * 86400), '2 天前');

  const fresh = describeArtifactStatus({
    available: true, stale: false, mtime_text: '2026-12-11 15:55', size: 240000, age_seconds: 3600,
  });
  assert.equal(fresh.state, 'fresh');
  assert.equal(fresh.badge, '产物新鲜');
  assert.ok(fresh.detail.includes('2026-12-11 15:55'));

  const stale = describeArtifactStatus({
    available: true, stale: true, mtime_text: '2026-12-03 15:55', size: 240000, age_seconds: 86400 * 3,
  });
  assert.equal(stale.state, 'stale');
  assert.equal(stale.badge, '偏旧警示');
  assert.ok(stale.detail.includes('建议重跑'));

  const missing = describeArtifactStatus({ available: false, reason: '未跑脚本' });
  assert.equal(missing.state, 'missing');
  assert.equal(missing.badge, '产物缺失');

  assert.equal(resolvePanelMode('light', 'rgb(15, 18, 24)'), 'light');
  assert.equal(resolvePanelMode('dark', 'rgb(244, 247, 251)'), 'dark');
  assert.equal(resolvePanelMode('', 'rgb(242, 236, 224)'), 'light');
  assert.equal(resolvePanelMode('', 'rgb(15, 18, 24)'), 'dark');

  assert.deepEqual(buildIndustryOpenDetail({ name: '半导体' }), {
    pluginId: 'sector',
    args: { industry: '半导体' },
  });
  assert.equal(buildIndustryOpenDetail({ name: '   ' }), null);
});

test('JSDOM：工具条升级、.card/.pv-card、三主题与 data-theme-base 联动及行跳 K 线带筛选列表', async () => {
  const { JSDOM } = loadJsdom();
  const hostDom = new JSDOM(
    '<!doctype html><html data-theme="light" data-theme-base="light" data-fs="md"><head><style>' +
    ':root{' +
      '--bg:#f4f7fb;--card:#ffffff;--card2:#eff3fa;--card3:#e4ebf5;' +
      '--line:rgba(15,23,42,.10);--line-soft:rgba(15,23,42,.055);' +
      '--fg:#243042;--fg-strong:#0f172a;--dim:#5e6c82;' +
      '--accent:#2563eb;--accent-solid:#2563eb;--accent-on:#ffffff;--accent-bg:rgba(37,99,235,.10);--accent-ink:#1d4ed8;' +
      '--up:#dc2626;--up-solid:#dc2626;--up-bg:rgba(220,38,38,.09);--up-ink:#b91c1c;' +
      '--down:#16a34a;--down-solid:#16a34a;--down-bg:rgba(22,163,74,.10);--down-ink:#15803d;' +
      '--warn:#b45309;--warn-solid:#f59e0b;--warn-bg:rgba(245,158,11,.14);--warn-ink:#92400e;' +
      '--danger:#c5221f;--danger-solid:#dc2626;--danger-bg:rgba(220,38,38,.10);--danger-ink:#b91c1c;' +
      '--purple-300:#7c3aed;--cyan-300:#0891b2;' +
      '--row-hover:linear-gradient(90deg,rgba(37,99,235,.08),transparent);' +
      '--page-glow:none;--shadow-card:0 4px 16px rgba(15,23,42,.06);--shadow-pop:0 14px 32px rgba(15,23,42,.12);' +
      '--card-hairline:inset 0 1px 0 rgba(255,255,255,.95);--pop-blur:blur(10px);--card-blur:none;' +
      '--radius-sm:7px;--radius-md:13px;--radius-lg:18px;--radius-pill:999px;' +
      '--font-ui:"Google Sans",sans-serif;--font-num:"Roboto",sans-serif;--font-mono:"Roboto Mono",monospace;' +
      '--border-w:1px;--border-style:solid;--border-color:var(--line);--fs-root:100%;' +
      '--d-gap:12px;--d-pad:12px 14px;--d-pad-sm:6px 10px;--d-rowh:1.6;--d-cellpad:6px 8px;' +
      '--fx-fast:120ms;--fx-base:170ms;--ease-out:cubic-bezier(.16,1,.3,1);--ease-standard:cubic-bezier(.4,0,.2,1);' +
    '}' +
    '</style></head><body><div id="stage" style="padding:12px 16px"><div id="host"></div></div></body></html>',
    { url: 'http://127.0.0.1:8810/' },
  );

  globalThis.window = hostDom.window;
  globalThis.document = hostDom.window.document;
  globalThis.getComputedStyle = hostDom.window.getComputedStyle.bind(hostDom.window);
  globalThis.CustomEvent = hostDom.window.CustomEvent;
  globalThis.MouseEvent = hostDom.window.MouseEvent;
  globalThis.MutationObserver = hostDom.window.MutationObserver;

  try {
    let metaIdx = 0;
    const metas = [
      {
        ok: true, available: true, file: 'peg_dashboard.html', dir: 'peg/output',
        mtime: 1797057000, mtime_text: '2026-12-11 15:55', size: 238000,
        age_seconds: 1800, stale: false, url: '/api/p/valuation/view', refresh_script: 'valuation_refresh',
      },
      {
        ok: true, available: true, file: 'peg_dashboard.html', dir: 'peg/output',
        mtime: 1797000000, mtime_text: '2026-12-03 15:55', size: 238000,
        age_seconds: 86400 * 3, stale: true, url: '/api/p/valuation/view', refresh_script: 'valuation_refresh',
      },
    ];
    const postCalls = [];
    const api = {
      get(path) {
        if (path === '/meta') return Promise.resolve(metas[Math.min(metaIdx, metas.length - 1)]);
        return Promise.reject(new Error('unexpected GET ' + path));
      },
      post(path, body) {
        postCalls.push({ path, body });
        return Promise.resolve({ ok: true });
      },
    };

    const card = valuationMod.cards[0];
    const host = document.getElementById('host');
    await card.mount(host, { api });

    // 1. 外层工具条与 .card/.pv-card 兼容 shell_fx.js
    const bar = host.querySelector('.val-bar');
    const box = host.querySelector('.val-frame-box');
    assert.ok(bar.classList.contains('card') && bar.classList.contains('pv-card'));
    assert.ok(box.classList.contains('card') && box.classList.contains('pv-card'));

    const pill = host.querySelector('.val-fresh-pill');
    assert.equal(pill.dataset.fresh, 'fresh');
    assert.ok(pill.textContent.includes('产物新鲜'));
    assert.ok(pill.textContent.includes('2026-12-11 15:55'));

    // 重新载入拿到偏旧状态 → 警示胶囊切换为 stale
    metaIdx = 1;
    host.querySelector('.val-btn:not(.val-refresh)').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(pill.dataset.fresh, 'stale');
    assert.ok(pill.textContent.includes('偏旧警示'));
    assert.ok(pill.textContent.includes('建议重跑'));

    // 2. 构造同源 iframe 文档并触发 load → applySkin + enhance 生效
    const iframe = host.querySelector('iframe.val-frame');
    assert.ok(iframe);
    assert.equal(iframe.dataset.mode, 'light');
    assert.ok(iframe.src.includes('mode=light'));

    const frameDom = new JSDOM(buildMockDashboardHtml(), { url: 'http://127.0.0.1:8810/api/p/valuation/view' });
    Object.defineProperty(iframe, 'contentDocument', { configurable: true, get: () => frameDom.window.document });
    Object.defineProperty(iframe, 'contentWindow', { configurable: true, get: () => frameDom.window });

    iframe.dispatchEvent(new hostDom.window.Event('load'));
    const fDoc = iframe.contentDocument;
    const fRoot = fDoc.documentElement;
    assert.ok(fRoot.classList.contains(EMBED_CLASS));
    assert.ok(fDoc.getElementById(SKIN_ID));
    assert.equal(fRoot.style.getPropertyValue('--bg'), '#f4f7fb');
    assert.equal(fRoot.style.getPropertyValue('--red'), '#dc2626');
    assert.equal(fRoot.style.getPropertyValue('--green'), '#16a34a');
    assert.equal(fRoot.style.getPropertyValue('--radius-lg'), '18px');
    assert.equal(fRoot.style.getPropertyValue('--font-ui'), '"Google Sans",sans-serif');
    assert.equal(fRoot.getAttribute('data-theme'), 'light');
    assert.equal(fRoot.getAttribute('data-theme-base'), 'light');

    // 版面手术幂等 + 三项合并
    assert.equal(fDoc.querySelector('#tab-scan').dataset.xPatched, '1');
    assert.ok(fDoc.querySelector('.x-kpis-more'));
    assert.equal(fDoc.querySelector('.kpi-drawer'), null);
    assert.ok(fDoc.querySelector('.x-meta-bundle'));
    assert.ok(fDoc.querySelector('.x-row-tail'));
    assert.ok(fDoc.querySelector('.x-row-dist'));

    // 3. 切至 eyecare（同为 light 基座）：不重建 iframe，实时原地注入松烟暖纸全部 token 与属性
    const styleTag = document.head.querySelector('style');
    styleTag.textContent = styleTag.textContent
      .replace('#f4f7fb', '#f2ece0')
      .replace('#ffffff', '#faf6ed')
      .replace('#2563eb', '#9a6324')
      .replace('18px', '14px');
    document.documentElement.setAttribute('data-theme', 'eyecare');
    document.documentElement.setAttribute('data-theme-base', 'light');
    document.documentElement.setAttribute('data-fs', 'lg');
    document.dispatchEvent(new CustomEvent('panel:theme-change', { detail: { id: 'eyecare', base: 'light' } }));

    assert.equal(host.querySelector('iframe.val-frame'), iframe, 'eyecare 同明暗基座应原地换肤不重挂 iframe');
    assert.equal(fRoot.style.getPropertyValue('--bg'), '#f2ece0');
    assert.equal(fRoot.style.getPropertyValue('--card'), '#faf6ed');
    assert.equal(fRoot.style.getPropertyValue('--blue'), '#9a6324');
    assert.equal(fRoot.style.getPropertyValue('--radius-lg'), '14px');
    assert.equal(fRoot.getAttribute('data-theme'), 'eyecare');
    assert.equal(fRoot.getAttribute('data-fs'), 'lg');

    // 4. 校验行点击跳 K 线且完整带入当前 PEG 筛选列表（排除隐藏行）
    const klineEvents = [];
    document.addEventListener('panel:open-kline', (ev) => klineEvents.push(ev.detail));
    const cardEvents = [];
    document.addEventListener('panel:open-card', (ev) => cardEvents.push(ev.detail));

    // 4a. 未授权源被拒绝
    window.dispatchEvent(new hostDom.window.MessageEvent('message', {
      source: hostDom.window,
      origin: 'http://127.0.0.1:8810',
      data: { type: 'peg:open-stock', payload: { code: '601138', name: '工业富联' } },
    }));
    assert.equal(klineEvents.length, 0);

    // 4b. 合法 iframe 消息 → 完整带入 #poolTable 4 只可见股，剔除 hidden 的 000001
    window.dispatchEvent(new hostDom.window.MessageEvent('message', {
      source: iframe.contentWindow,
      origin: 'http://127.0.0.1:8810',
      data: { type: 'peg:open-stock', payload: { code: '601138', name: '工业富联' } },
    }));
    assert.equal(klineEvents.length, 1);
    assert.equal(klineEvents[0].code, '601138');
    assert.deepEqual(klineEvents[0].list, [
      { code: '601138', name: '工业富联' },
      { code: '300750', name: '宁德时代' },
      { code: '688825', name: '长鑫科技' },
      { code: '002475', name: '立讯精密' },
    ]);

    // 4c. 模拟用户按 PEG 条件收窄筛选列表后再次点击 → 仅透传新筛选后的列表
    fDoc.querySelector('tr[data-code="300750"]').hidden = true;
    fDoc.querySelector('tr[data-code="002475"]').style.display = 'none';
    window.dispatchEvent(new hostDom.window.MessageEvent('message', {
      source: iframe.contentWindow,
      origin: 'http://127.0.0.1:8810',
      data: { type: 'peg:open-stock', payload: { code: '688825', name: '长鑫科技' } },
    }));
    assert.equal(klineEvents.length, 2);
    assert.deepEqual(klineEvents[1].list, [
      { code: '601138', name: '工业富联' },
      { code: '688825', name: '长鑫科技' },
    ]);

    // 4d. #riskTable 目标股回退列表 & 行业卡跳转
    const riskList = collectFrameStockList(fDoc, '600519');
    assert.deepEqual(riskList, [
      { code: '600519', name: '贵州茅台' },
      { code: '000858', name: '五粮液' },
    ]);
    window.dispatchEvent(new hostDom.window.MessageEvent('message', {
      source: iframe.contentWindow,
      origin: 'http://127.0.0.1:8810',
      data: { type: 'peg:open-sector', payload: { name: '半导体' } },
    }));
    assert.deepEqual(cardEvents, [{ pluginId: 'sector', args: { industry: '半导体' } }]);

    // 4e. 右键转发带 _klineList，且 iframe 内 Escape 触发父页 click 收起菜单
    let ctxTarget = null;
    let bodyClicks = 0;
    document.body.addEventListener('contextmenu', (ev) => { ctxTarget = ev.target; });
    document.body.addEventListener('click', () => { bodyClicks += 1; });
    window.dispatchEvent(new hostDom.window.MessageEvent('message', {
      source: iframe.contentWindow,
      origin: 'http://127.0.0.1:8810',
      data: { type: 'peg:context-menu', payload: { code: '601138', name: '工业富联', x: 50, y: 80 } },
    }));
    assert.ok(ctxTarget);
    assert.equal(ctxTarget.getAttribute('data-code'), '601138');
    assert.equal(ctxTarget._klineList.length, 2);
    fDoc.dispatchEvent(new frameDom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    assert.equal(bodyClicks, 1);

    // 5. 快捷刷新走 core run-script
    const refreshBtn = host.querySelector('.val-refresh');
    refreshBtn.click();
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(postCalls.length, 1);
    assert.equal(postCalls[0].path, '/api/shell/run-script');
    assert.deepEqual(postCalls[0].body, { name: 'valuation_refresh' });
    assert.equal(refreshBtn.dataset.state, 'running');

    // 6. 明暗基座切回 dark → 自动重挂 iframe 带 &mode=dark
    document.documentElement.setAttribute('data-theme', 'dark');
    document.documentElement.setAttribute('data-theme-base', 'dark');
    document.dispatchEvent(new CustomEvent('panel:theme-change', { detail: { id: 'dark', base: 'dark' } }));
    const nextFrame = host.querySelector('iframe.val-frame');
    assert.notEqual(nextFrame, iframe);
    assert.equal(nextFrame.dataset.mode, 'dark');
    assert.ok(nextFrame.src.includes('mode=dark'));

    // 幂等 enhance 验证
    enhance(iframe);
    assert.equal(fDoc.querySelectorAll('.x-meta-bundle').length, 1);

    await card.unmount();
  } finally {
    delete globalThis.window;
    delete globalThis.document;
    delete globalThis.getComputedStyle;
    delete globalThis.CustomEvent;
    delete globalThis.MouseEvent;
    delete globalThis.MutationObserver;
  }
});
