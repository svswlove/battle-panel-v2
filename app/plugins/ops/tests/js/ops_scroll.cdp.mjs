// 后台卡「零内部滚动条 + 动态四泳道关系图 + 三主题」CDP 实测。
//
// 守两件事：
//   1. 零内部滚动条：每个 .ops-wrap / .ops-card / .ops-inspector 无自滚动、表头不 sticky、滚动归属 .stage
//   2. 动态关系图与排障面板：SVG 四泳道渲染、节点点击展开排障详情面板、支持 --theme dark|light|eyecare
//
// 用法：node app/plugins/ops/tests/js/ops_scroll.cdp.mjs [--shots <dir>] [--theme dark|light|eyecare]
// 前置：8810 在跑（tools/ensure_8810.ps1）。只读 GET，不打任何写端点。

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const shotsIdx = process.argv.indexOf('--shots');
const SHOT_DIR = shotsIdx > 0 ? process.argv[shotsIdx + 1] : path.join(HERE, '..', '..', '..', '..', '..', '_vis', 'ops_scroll');
const themeIdx = process.argv.indexOf('--theme');
const THEME = themeIdx > 0 && ['dark', 'light', 'eyecare'].includes(process.argv[themeIdx + 1])
  ? process.argv[themeIdx + 1]
  : '';
const BASE = 'http://127.0.0.1:8810';
const CHROME = ['C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe'].find((p) => fs.existsSync(p));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function getJson(url) {
  return new Promise((res, rej) => {
    http.get(url, (r) => { let b = ''; r.on('data', (c) => b += c); r.on('end', () => { try { res(JSON.parse(b)); } catch (e) { rej(e); } }); }).on('error', rej);
  });
}

class CDP {
  constructor(url) { this.url = url; this.id = 0; this.p = new Map(); }
  open() {
    return new Promise((res, rej) => {
      this.ws = new WebSocket(this.url);
      this.ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && this.p.has(m.id)) { const { r, j } = this.p.get(m.id); this.p.delete(m.id); m.error ? j(new Error(JSON.stringify(m.error))) : r(m.result); } };
      this.ws.onopen = res; this.ws.onerror = rej;
    });
  }
  send(method, params) {
    const id = ++this.id;
    return new Promise((r, j) => { this.p.set(id, { r, j }); this.ws.send(JSON.stringify({ id, method, params: params || {} })); });
  }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 400));
    return r.result ? r.result.value : undefined;
  }
  close() { try { this.ws.close(); } catch (e) {} }
}

const PROBE = `JSON.stringify((()=>{
  const host=document.querySelector('.card-host[data-card-key^="ops::"]');
  const card=host?host.querySelector('.ops-card'):document.querySelector('.ops-card');
  const wraps=Array.from(document.querySelectorAll('.ops-wrap'));
  const one=(el)=>{
    const cs=getComputedStyle(el);
    return {
      cls:el.className,
      ch:el.clientHeight, sh:el.scrollHeight,
      cw:el.clientWidth, sw:el.scrollWidth,
      oy:cs.overflowY, ox:cs.overflowX,
      mh:cs.maxHeight,
      vScroll: el.scrollHeight - el.clientHeight,
      hScroll: el.scrollWidth - el.clientWidth,
    };
  };
  const stage=document.getElementById('stage');
  const th=document.querySelector('.ops-table th');
  const svg=document.querySelector('.ops-graph-svg');
  return {
    theme: document.documentElement.getAttribute('data-theme'),
    card: !!card,
    activeKey: host?host.getAttribute('data-card-key'):null,
    rows: document.querySelectorAll('.ops-table tbody tr').length,
    tables: document.querySelectorAll('.ops-table').length,
    wraps: wraps.map(one),
    svgViewBox: svg ? svg.getAttribute('viewBox') : null,
    lanes: document.querySelectorAll('.ops-graph-svg .ops-lane').length,
    nodes: document.querySelectorAll('.ops-graph-svg .ops-node').length,
    edges: document.querySelectorAll('.ops-graph-svg .ops-edge-g').length,
    stage: stage ? { ch:stage.clientHeight, sh:stage.scrollHeight, oy:getComputedStyle(stage).overflowY,
                     canScroll: stage.scrollHeight > stage.clientHeight } : null,
    thPos: th ? getComputedStyle(th).position : null,
    tableLayout: (()=>{const t=document.querySelector('.ops-table'); return t?getComputedStyle(t).tableLayout:null;})(),
    cardScroll: card ? { ch:card.clientHeight, sh:card.scrollHeight } : null,
    innerScrollers: Array.from(document.querySelectorAll('.ops-card *')).filter(el=>{
      const cs=getComputedStyle(el);
      const scrollable=/(auto|scroll)/.test(cs.overflowY)||/(auto|scroll)/.test(cs.overflowX);
      if(!scrollable) return false;
      return el.scrollHeight>el.clientHeight+1 || el.scrollWidth>el.clientWidth+1;
    }).map(el=>({cls:el.className||el.tagName, dh:el.scrollHeight-el.clientHeight, dw:el.scrollWidth-el.clientWidth})),
  };})())`;

let ran = 0;
let failed = 0;
function check(name, cond, detail) {
  ran++;
  if (cond) console.log('ok ' + ran + ' - ' + name);
  else { failed++; console.log('NOT OK ' + ran + ' - ' + name + (detail !== undefined ? ' :: ' + JSON.stringify(detail).slice(0, 700) : '')); }
}

const VIEWS = [{ w: 1920, h: 1080, tag: '1920' }, { w: 960, h: 900, tag: '960' }, { w: 720, h: 900, tag: '720' }];

(async () => {
  if (!CHROME) { console.log('SKIP: 没有本地 Chrome/Edge'); process.exit(0); }
  try { await getJson(BASE + '/api/health'); } catch (e) { console.log('SKIP: 8810 未在跑'); process.exit(0); }

  fs.mkdirSync(SHOT_DIR, { recursive: true });
  const profile = path.join(os.tmpdir(), 'opsscroll-' + Date.now());
  const port = 9600 + Math.floor(Math.random() * 90);
  const proc = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--hide-scrollbars', '--remote-debugging-port=' + port, '--user-data-dir=' + profile,
    '--window-size=1920,1080', 'about:blank'], { stdio: 'ignore' });

  let targets = null;
  for (let k = 0; k < 100; k++) {
    try { targets = await getJson('http://127.0.0.1:' + port + '/json/list'); break; } catch (e) { await sleep(250); }
  }
  if (!targets) { console.log('SKIP: CDP 未就绪'); proc.kill(); process.exit(0); }
  const page = targets.find((t) => t.type === 'page');
  const cdp = new CDP(page.webSocketDebuggerUrl);
  await cdp.open();
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');

  for (const v of VIEWS) {
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: v.w, height: v.h, deviceScaleFactor: 1, mobile: false });
    await cdp.send('Page.navigate', { url: BASE + '/v2/' });
    let clicked = null;
    for (let k = 0; k < 60; k++) {
      await sleep(250);
      clicked = await cdp.eval(`(()=>{const b=document.querySelector('#rail-tabs .rail-btn[data-card-key="ops::ops.main"]');
        if(!b) return null; b.click(); return b.getAttribute('data-card-key');})()`);
      if (clicked) break;
    }
    check('[' + v.tag + '] 侧栏找到并点击后台卡入口', clicked === 'ops::ops.main', clicked);

    if (THEME) {
      await cdp.eval(`(()=>{
        document.documentElement.setAttribute('data-theme', ${JSON.stringify(THEME)});
        try { localStorage.setItem('shell_theme', ${JSON.stringify(THEME)}); localStorage.setItem('panel_theme', ${JSON.stringify(THEME)}); } catch (e) {}
      })()`);
    }

    let ok = 0;
    for (let k = 0; k < 60; k++) {
      await sleep(250);
      try { ok = await cdp.eval(`document.querySelectorAll('.ops-table tbody tr').length`); } catch (e) { ok = 0; }
      if (ok > 0) break;
    }
    await sleep(450);
    const g = JSON.parse(await cdp.eval(PROBE));
    const T = '[' + v.tag + (THEME ? ':' + THEME : '') + '] ';

    check(T + '后台卡已渲染（三张现役表 + 行数 > 0）',
      g.card && g.activeKey === 'ops::ops.main' && g.tables >= 3 && g.rows > 0,
      { card: g.card, key: g.activeKey, tables: g.tables, rows: g.rows });
    check(T + '.ops-wrap 数量 = 3', g.wraps.length === 3, g.wraps.length);
    check(T + '动态关系图已渲染（SVG viewBox + 4 泳道 + 节点 > 0）',
      Boolean(g.svgViewBox) && g.lanes === 4 && g.nodes > 0,
      { viewBox: g.svgViewBox, lanes: g.lanes, nodes: g.nodes, edges: g.edges });

    // 点击第一个图节点，验证排障详情面板展开且不引入内部滚动条
    const ins = JSON.parse(await cdp.eval(`JSON.stringify((()=>{
      const n=document.querySelector('.ops-graph-svg .ops-node');
      if(!n) return {clicked:false};
      n.dispatchEvent(new MouseEvent('click',{bubbles:true}));
      const panel=document.querySelector('.ops-inspector');
      const title=panel?panel.querySelector('.ops-ins-title'):null;
      return {
        clicked:true,
        nodeId:n.getAttribute('data-node-id'),
        expanded:!!panel && !panel.classList.contains('is-empty') && !!title,
        title:title?title.textContent:null,
      };})())`));
    check(T + '点击关系图节点展开排障详情面板', ins.clicked && ins.expanded, ins);

    // 二期实测：点击任务节点打开「查看日志」加载真实日志行 + 验证展开状态下零内部滚动条
    const logProbe = JSON.parse(await cdp.eval(`(async ()=>{
      const target = document.querySelector('.ops-graph-svg .ops-node[data-node-id="task:OH_PostCloseChain"]')
        || document.querySelector('.ops-graph-svg .ops-node[data-node-id^="task:"]');
      if (!target) return { found: false };
      target.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 150));
      const logBtn = document.querySelector('.ops-inspector [data-open-log]');
      if (!logBtn) return { found: true, nodeId: target.getAttribute('data-node-id'), hasLogBtn: false };
      logBtn.click();
      for (let i = 0; i < 30; i++) {
        await new Promise((r) => setTimeout(r, 150));
        const drawer = document.querySelector('.ops-log-drawer');
        if (drawer && (drawer.querySelector('.ops-log-pre') || drawer.querySelector('.ops-log-empty:not(.is-loading)'))) break;
      }
      const drawer = document.querySelector('.ops-log-drawer');
      const lines = drawer ? drawer.querySelectorAll('.ops-log-line').length : 0;
      const scrollers = Array.from(document.querySelectorAll('.ops-card *')).filter((el) => {
        const cs = getComputedStyle(el);
        const scrollable = /(auto|scroll)/.test(cs.overflowY) || /(auto|scroll)/.test(cs.overflowX);
        if (!scrollable) return false;
        return el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1;
      }).map((el) => ({ cls: el.className || el.tagName, dh: el.scrollHeight - el.clientHeight, dw: el.scrollWidth - el.clientWidth }));
      return { found: true, nodeId: target.getAttribute('data-node-id'), hasLogBtn: true, drawerOpen: !!drawer, lines, scrollers };
    })().then(JSON.stringify)`));
    check(T + '二期：任务节点打开只读日志抽屉并加载真实日志行',
      logProbe.found && logProbe.hasLogBtn && logProbe.drawerOpen && logProbe.lines > 0, logProbe);
    check(T + '二期：只读日志抽屉展开后依然零内部滚动条',
      Array.isArray(logProbe.scrollers) && logProbe.scrollers.length === 0, logProbe.scrollers);

    // 二期实测：点击 entry:hana_jobs 展开 Hana 定时班次回执并验证零内部滚动条
    const hanaProbe = JSON.parse(await cdp.eval(`(async ()=>{
      const target = document.querySelector('.ops-graph-svg .ops-node[data-node-id="entry:hana_jobs"]');
      if (!target) return { found: false };
      target.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 200));
      const cards = document.querySelectorAll('.ops-inspector .ops-hana-card').length;
      const receiptBtn = document.querySelector('.ops-inspector .ops-hana-card [data-open-log]');
      let receiptLines = 0;
      let receiptDrawer = false;
      if (receiptBtn) {
        receiptBtn.click();
        for (let i = 0; i < 30; i++) {
          await new Promise((r) => setTimeout(r, 150));
          const drawer = document.querySelector('.ops-log-drawer');
          if (drawer && (drawer.querySelector('.ops-log-pre') || drawer.querySelector('.ops-log-empty:not(.is-loading)'))) break;
        }
        const drawer = document.querySelector('.ops-log-drawer');
        receiptDrawer = !!drawer;
        receiptLines = drawer ? drawer.querySelectorAll('.ops-log-line').length : 0;
      }
      const scrollers = Array.from(document.querySelectorAll('.ops-card *')).filter((el) => {
        const cs = getComputedStyle(el);
        const scrollable = /(auto|scroll)/.test(cs.overflowY) || /(auto|scroll)/.test(cs.overflowX);
        if (!scrollable) return false;
        return el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1;
      }).map((el) => ({ cls: el.className || el.tagName, dh: el.scrollHeight - el.clientHeight, dw: el.scrollWidth - el.clientWidth }));
      return { found: true, cards, hasReceiptBtn: !!receiptBtn, receiptDrawer, receiptLines, scrollers };
    })().then(JSON.stringify)`));
    check(T + '二期：点击 entry:hana_jobs 展开 Hana 定时班次回执列表',
      hanaProbe.found && hanaProbe.cards > 0, hanaProbe);
    check(T + '二期：Hana 班次与回执展开后依然零内部滚动条',
      Array.isArray(hanaProbe.scrollers) && hanaProbe.scrollers.length === 0, hanaProbe.scrollers);

    for (let n = 0; n < g.wraps.length; n++) {
      const w = g.wraps[n];
      check(T + ('第 ' + (n + 1) + ' 张表 .ops-wrap 无纵向溢出（clientHeight=scrollHeight）'),
        w.vScroll === 0, w);
      check(T + ('第 ' + (n + 1) + ' 张表 .ops-wrap 无横向溢出（clientWidth=scrollWidth）'),
        w.hScroll === 0, w);
      check(T + ('第 ' + (n + 1) + ' 张表 .ops-wrap overflow-y=visible'),
        w.oy === 'visible', w.oy);
      check(T + ('第 ' + (n + 1) + ' 张表 .ops-wrap overflow-x=visible'),
        w.ox === 'visible', w.ox);
      check(T + ('第 ' + (n + 1) + ' 张表 .ops-wrap 无 max-height'),
        !w.mh || w.mh === 'none', w.mh);
    }

    check(T + '卡片自身无内部滚动（.ops-card clientHeight=scrollHeight）',
      g.cardScroll && g.cardScroll.ch === g.cardScroll.sh, g.cardScroll);
    check(T + '卡片内不存在任何溢出滑块元素', g.innerScrollers.length === 0, g.innerScrollers);
    check(T + '滚动归属于 .stage（overflow-y=auto）',
      g.stage && g.stage.oy === 'auto', g.stage);
    check(T + 'stage 内容高于视口时可滚（长表交给外壳）',
      g.stage && g.stage.canScroll === true, g.stage);
    check(T + '表头不 sticky（无内部滚动后无意义）',
      g.thPos !== 'sticky', g.thPos);
    check(T + '表格固定布局（桌面宽度内不撑破）', g.tableLayout === 'fixed', g.tableLayout);

    const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
    const suffix = THEME ? '_' + THEME : '';
    const f = path.join(SHOT_DIR, 'ops_card_' + v.tag + suffix + '.png');
    fs.writeFileSync(f, Buffer.from(r.data, 'base64'));
    console.log('shot ' + f);

    const cols = JSON.parse(await cdp.eval(`JSON.stringify((()=>{
      const tds=Array.from(document.querySelectorAll('.ops-table'))[0].querySelectorAll('tbody tr:first-child td');
      return {cols:tds.length, hidden:Array.from(tds).filter(td=>getComputedStyle(td).display==='none').length};})())`));
    const expectHidden = v.w <= 760 ? 1 : 0;
    check(T + '第 4 列隐藏情况与宽度匹配（≤760px 隐、否则全显）',
      cols.cols >= 4 && cols.hidden === expectHidden, Object.assign({ expectHidden }, cols));
  }

  cdp.close();
  try { proc.kill(); } catch (e) {}
  console.log('\n' + (failed === 0 ? 'PASS' : 'FAIL') + ' ' + (ran - failed) + '/' + ran);
  process.exit(failed === 0 ? 0 : 1);
})().catch((e) => { console.log('ERROR ' + (e && e.stack ? e.stack : e)); process.exit(1); });
