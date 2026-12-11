/**
 * 审计明细 / 会话行 / 成交额对比 · 真 DOM 运行器（jsdom；给 tests/test_audit.py 调用）
 *
 * 守三件事，静态检查看不出来的：
 *   ① **details 默认折叠**（首绘无 open 属性 = 浏览器收起态），点 summary 后能展开；
 *   ② 展开态在重绘后**保留**（卡片 20s 一刷，旧页每 3s 整页重建会把用户展开的明细弹回去）；
 *   ③ 整卡挂载（真 frontend.js + 真载荷）：新块在 DOM 里的**相对顺序**与旧页 4704-4731 一致，
 *      信号流水 49 行 × 8 列真生成、代码列带 data-open-kline 占位、unmount 后不再响应。
 *
 * 输出：最后一行 JSON（pytest 取最后一行）。
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = path.resolve(HERE, '../../../..');
const REPO = path.resolve(PANEL, '../..');
const JSDOM_API = path.join(REPO, 'node_modules', 'jsdom', 'lib', 'api.js');

const jsdomMod = await import(new URL('file:///' + JSDOM_API.replace(/\\/g, '/')));
// jsdom 的 CJS 入口在 ESM 下会落到 default 上；两种形态都兜住（research_dom.mjs 同款处理）
const JSDOM = jsdomMod.JSDOM || (jsdomMod.default && jsdomMod.default.JSDOM);

const A = await import(new URL('../frontend/audit.js', import.meta.url).href);
const FIXTURE = path.join(HERE, 'fixtures/intraday_payload.json');
const payload = JSON.parse(fs.readFileSync(FIXTURE, 'utf8'));

function mountDom() {
  const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>',
    { pretendToBeVisual: true });
  return dom;
}

export async function run() {
  const out = {};

  // ---------- ① 首绘折叠 / 展开 / 重绘保留 ----------
  {
    const dom = mountDom();
    const doc = dom.window.document;
    const card = doc.createElement('div');
    card.className = 'it-card';
    const body = doc.createElement('div');
    card.append(body);
    doc.getElementById('host').append(card);

    const st = A.createState(card, body);
    A.bind(st);                       // 首绘（无数据）
    const det0 = body.querySelector('details.fold');
    out.firstPaint = {
      hasDetails: !!det0,
      open: det0 ? det0.open : null,
      hasOpenAttr: det0 ? det0.hasAttribute('open') : null,
      summary: det0 && det0.querySelector('summary') ? det0.querySelector('summary').textContent : '',
      emptyTables: body.querySelectorAll('.it-audit-card').length,
    };

    A.paint(st, payload);             // 有数据
    const det1 = body.querySelector('details.fold');
    out.withData = {
      open: det1 ? det1.open : null,
      rows: body.querySelectorAll('.it-audit-card table tr').length,   // 1 表头 + 49 行
      tds: body.querySelectorAll('.it-audit-card td').length,          // 392
      kline: body.querySelectorAll('[data-open-kline]').length,        // 49 代码 + 49 名称
      emptyBlocks: body.querySelectorAll('p.muted').length,            // 4 张空表
      tables: body.querySelectorAll('.it-audit-card').length,
    };

    // 用户点开 summary（浏览器原生行为；jsdom 里直接改 open，等价于点了那一下）
    det1.open = true;

    // ① 内容没变的一拍（20s 定时刷新最常见的情况）：整块不碰 DOM，连节点都不换
    const same1 = body.querySelector('details.fold');
    A.paint(st, payload);
    out.sameContentRepaint = {
      open: body.querySelector('details.fold').open,
      sameNode: body.querySelector('details.fold') === same1,
    };

    // ② 内容真变了（新一轮信号进来）：必须重建，但用户展开态要还原回去
    const changed = JSON.parse(JSON.stringify(payload));
    changed.signals = changed.signals.slice(0, 3);
    A.paint(st, changed);
    const det2 = body.querySelector('details.fold');
    out.afterExpandRepaint = {
      open: det2 ? det2.open : null,
      replaced: det2 !== det1,
      rows: body.querySelectorAll('.it-audit-card table tr').length,
    };

    // ③ 再变回去：展开态仍要在（跨多次重建都不丢）
    A.paint(st, payload);
    out.afterSecondRepaint = { open: body.querySelector('details.fold').open };

    A.unbind(st);
    out.unbind = { alive: st.alive };
    dom.window.close();
  }

  // ---------- ② paint 的展开态是「读 DOM 再还原」，不需要外部同步 ----------
  {
    const dom = mountDom();
    const doc = dom.window.document;
    const card = doc.createElement('div');
    card.className = 'it-card';
    const body = doc.createElement('div');
    card.append(body);
    const st = A.createState(card, body);
    A.bind(st);
    A.paint(st, payload);
    body.querySelector('details.fold').open = true;
    A.paint(st, payload);             // 不手工改 st.open，靠 paint 自己读
    out.selfHealing = { open: body.querySelector('details.fold').open };
    A.unbind(st);
    dom.window.close();
  }

  // ---------- ③ 整卡挂载（真 frontend.js + 真载荷） ----------
  {
    const dom = mountDom();
    const doc = dom.window.document;
    globalThis.document = doc;
    globalThis.window = dom.window;
    globalThis.AbortController = dom.window.AbortController || AbortController;

    const calls = [];
    // 指数分时网格的假数据（indexgrid.js 只认 t/close/amount，其余字段对齐 kline /intraday）
    const mkIdxSlots = () => {
      const s = [];
      const push = (h, m) => s.push(String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0'));
      for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m += 1) push(Math.floor(m / 60), m % 60);
      for (let m = 13 * 60 + 1; m <= 15 * 60; m += 1) push(Math.floor(m / 60), m % 60);
      return s;
    };
    const mkIdxPoints = (pre, n, scale) => {
      const slots = mkIdxSlots();
      const k = scale == null ? 1 : scale;
      const out = [];
      for (let i = 0; i < n; i += 1) {
        const wob = (i % 7) - 3;
        out.push({ t: slots[i], close: Math.round((pre + wob) * 100) / 100,
          // 2026-12-07：均价线用「与收盘不同但不离谱」的值（原来恒等于 pre，画出来是死平线，
          // 测不出“线真的画了”）；实际源里指数均价是量加权价，也在收盘附近波动
          avg: Math.round((pre + wob * 0.6) * 100) / 100,
          volume: i ? 1e6 : 0, amount: i ? Math.round(1e8 * (1 + (i % 5)) * k) : 0, cum_volume: i ? 1e6 : 0 });
      }
      return out;
    };
    const api = {
      async get(p) {
        calls.push(p);
        if (p.indexOf('/api/intraday.json') === 0) return JSON.parse(JSON.stringify(payload));
        if (p.indexOf('/api/p/thermometer/breadth_880') === 0) return { today: { amount: 1972854849536, date: '2026-10-23' }, prev: {} };
        if (p.indexOf('/api/p/amv/live') === 0) return { all: { amv: 1, amv_pct: 1 }, indices: [], sectors: {}, holdings: [] };
        if (p.indexOf('/api/panic') === 0) return { ok: false, error: 'stub' };
        if (p === '/summary') return { ok: false, reason: 'stub' };
        if (p.indexOf('/api/p/amv/research') === 0) return { ok: false, detail: 'stub' };
        if (p.indexOf('/api/p/sector/track') === 0) return { snapshots: [] };
        if (p.indexOf('/api/p/sector/spark') === 0) {
          // 10 个指数码各给一条可辨识的 path（验「先取数再渲」：DOM 里必须有 d，不许空）
          const out = {};
          const raw = String(p.split('codes=')[1] || '');
          decodeURIComponent(raw).split(',').filter(Boolean).forEach((c, i) => {
            out[c] = { amv: 'M 0.0,' + i + ' L 100.0,' + (i + 1), ma10: 'M 0.0,' + (i + 2) };
          });
          return out;
        }
        if (p.indexOf('/api/p/sector/intraday') === 0) return { codes: {} };
        // 指数分时网格（indexgrid.js）：今日分时 + 昨日基准（给「较昨同刻」读数）
        if (p.indexOf('/api/p/kline/intraday_multi/') === 0) {
          return { ok: true, days: [
            { date: '20261022', prev_close: 3600, points: mkIdxPoints(3600, 241, 0.8), count: 241 },
            { date: '20261023', prev_close: 3610, points: mkIdxPoints(3610, 241), count: 241 },
          ] };
        }
        if (p.indexOf('/api/p/kline/intraday/') === 0) {
          return { ok: true, code: 'x', date: '20261023', pre_close: 3610,
            session: { start: '09:30', end: '15:00', slots: mkIdxSlots(), slot_count: 241 },
            points: mkIdxPoints(3610, 241), count: 241, source: 'stub:1m' };
        }
        return {};
      },
    };

    const mod = await import(new URL('../frontend.js?v=' + Date.now(), import.meta.url).href);
    const card = mod.default.cards[0];
    const root = doc.getElementById('host');
    await card.mount(root, { api, card: { id: 'intraday.main', args: null }, plugin: { id: 'intraday' } });

    const wrap = root.querySelector('.it-card');
    const kids = Array.from(wrap.children).map((n) => n.className);
    const sessEl = wrap.querySelector('.sess-line');
    const turnover = wrap.querySelector('.it-turnover-host');
    const auditHost = wrap.querySelector('.it-audit-host');
    const det = wrap.querySelector('details.fold');
    const auditBeforeTabOpen = auditHost ? auditHost.querySelectorAll('td').length : 0;
    const researchCallsBeforeOpen = calls.filter((x) => x.indexOf('/api/p/amv/research') === 0).length;
    // 切换至「盘口审计」Tab，激活惰性渲染的会话行与审计明细表
    const auditTabBtn = wrap.querySelector('[data-wb-tab="audit"]');
    if (auditTabBtn) auditTabBtn.click();

    // 块序：按「节点里有没有这个子节点」定位，不用硬编码下标（下标会随块数变化说谎）
    const flat = [];
    (function walk(n) { Array.from(n.children).forEach((c) => { flat.push(c); walk(c); }); })(wrap);
    const idxOf = (sel) => { const el = wrap.querySelector(sel); return el ? flat.indexOf(el) : -1; };
    const srcEl = Array.from(wrap.children).find((n) => n.classList && n.classList.contains('it-src'));

    const sparkCalls = calls.filter((x) => x.indexOf('/api/p/sector/spark') === 0);
    const paths = Array.from(wrap.querySelectorAll('.mq-spark path')).map((n) => n.getAttribute('d') || '');

    out.mount = {
      fetchedIntraday: calls.filter((x) => x.indexOf('/api/intraday.json') === 0).length,
      auditBeforeTabOpen,
      researchCallsBeforeOpen,
      sparkCalls: sparkCalls.length,
      sparkCodes: String((sparkCalls[0] || '').split('codes=')[1] || ''),
      quoteCards: wrap.querySelectorAll('.mq-kpi').length,
      sparkPaths: paths.length,
      sparkFilled: paths.filter((d) => d).length,
      sparkFirstAmv: paths.length ? paths[0] : '',
      childClasses: kids,
      sessText: sessEl ? sessEl.textContent : '',
      turnoverKV: turnover ? turnover.querySelectorAll('.to-kv').length : 0,
      turnoverCurAmt: turnover ? (turnover.querySelector('.to-val') || {}).textContent : '',
      auditTds: auditHost ? auditHost.querySelectorAll('td').length : 0,
      detailsOpen: det ? det.open : null,
      styles: ['intraday-card-css', 'intraday-legacy-css', 'intraday-research-css',
        'intraday-audit-css', 'intraday-quotes-css', 'intraday-indexgrid-css'].filter((id) => !!doc.getElementById(id)),
      heroCssInjected: !!doc.getElementById('intraday-hero-css'),
      workbenchCssInjected: !!doc.querySelector('style[data-it-workbench-css]'),
      heroGlobalCalled: calls.some((x) => x.indexOf('/global-indices') === 0),
      // 指数同屏对比：3×3 = 9 格（全A 与 国证2000 提拔至 Hero 左大窗，深证综指补入凑满 9 只）
      grid: (() => {
        const host = wrap.querySelector('.ig-host');
        if (!host) return { host: false };
        const cells = Array.from(host.querySelectorAll('.ig-cell'));
        const filled = (sel) => Array.from(host.querySelectorAll(sel)).filter((n) => n.getAttribute('d')).length;
        return {
          host: true,
          cells: cells.length,
          names: cells.map((c) => (c.querySelector('.ig-name') || {}).textContent),
          priceFilled: filled('.ig-line-up') + filled('.ig-line-down'),
          avgFilled: filled('.ig-avg'),
          avgSegments: Array.from(host.querySelectorAll('.ig-avg'))
            .filter((n) => /L/.test(n.getAttribute('d') || '')).length,
          volFilled: filled('.ig-vup') + filled('.ig-vdown'),
          diffFilled: filled('.ig-diff-up') + filled('.ig-diff-down'),
          areaPaths: host.querySelectorAll('.ig-area').length,
          draggable: cells.length > 0
            && cells.every((c) => c.getAttribute('draggable') === 'true'),
          toolInHeader: !!doc.querySelector('.it-sec-hd .ig-tool'),
          toolInHost: !!host.querySelector('.ig-tool'),
          yticks: ((cells[0] || { querySelectorAll: () => [] }).querySelectorAll('.ig-yax span').length),
          yFirst: cells.length
            ? [].map.call(cells[0].querySelectorAll('.ig-yax span'), (n) => n.textContent) : [],
          roFirst: cells.length ? cells[0].querySelector('.ig-ro').textContent : '',
          compactHidden: !!host.parentNode.querySelector('.it-quotes-host.ig-off'),
          klineLinks: host.querySelectorAll('[data-open-kline]').length,
          klineCalls: calls.filter((x) => x.indexOf('/api/p/kline/intraday/') === 0).length,
          baseCalls: calls.filter((x) => x.indexOf('/api/p/kline/intraday_multi/') === 0).length,
        };
      })(),
      // 三段式重构：顶部 Hero → 中段 核心指数 3×3 矩阵 → 底段 标签化工作台 → 来源
      order: {
        heroBeforeQuotes: idxOf('.it-hero-host') < idxOf('.ig-host'),
        quotesBeforeWb: idxOf('.ig-host') < idxOf('.it-wb-host'),
        quotesKpi: wrap.querySelectorAll('.it-card .mq-kpi').length,
        quotesPaths: Array.from(wrap.querySelectorAll('.mq-spark path')).filter((n) => n.getAttribute('d')).length,
        heroIdx: idxOf('.it-hero-host'),
        quotesIdx: idxOf('.ig-host'),
        wbIdx: idxOf('.it-wb-host'),
        turnoverIdx: idxOf('.it-turnover-host'),
        sectorIdx: idxOf('.st-body'),
        sessIdx: idxOf('.sess-line'),
        auditIdx: idxOf('.it-audit-host'),
        srcIdx: srcEl ? flat.indexOf(srcEl) : -1,
      },
    };

    // 刷新一拍：会话行文本不变、审计明细仍在（details 不因 refresh 消失）
    await card.refresh();
    out.refresh = {
      details: !!wrap.querySelector('details.fold'),
      sessText: (wrap.querySelector('.sess-line') || {}).textContent || '',
      tds: wrap.querySelectorAll('.it-audit-host td').length,
    };

    await card.unmount();
    // 卡片契约（同 shell.js unmountActive L406-412）：unmount 只解绑+清状态，
    // DOM 节点由壳层移除。这里模拟壳行为，并断言真响应性（unmount 后 refresh 不再写 DOM）。
    const tdsAt = wrap.querySelectorAll('.it-audit-host td').length;
    let refreshThrew = false;
    try { await card.refresh(); } catch (e) { refreshThrew = true; }
    const tdsAfterRefresh = wrap.querySelectorAll('.it-audit-host td').length;
    wrap.remove();   // 模拟 shell.js L412 的 host.remove()
    out.unmount = {
      after: root.querySelectorAll('.it-audit-host').length,
      stillResponsive: tdsAfterRefresh !== tdsAt,
      refreshThrew,
    };
    dom.window.close();
  }

  return out;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  console.log(JSON.stringify(await run()));
}
