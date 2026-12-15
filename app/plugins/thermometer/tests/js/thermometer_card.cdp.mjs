// 情绪温度计 · 真实浏览器核对（Chrome CDP，直连本地实例，只读 GET）
//   node app/plugins/thermometer/tests/js/thermometer_card.cdp.mjs [--base http://127.0.0.1:8810] [--shots <dir>] [--live]
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const arg = (name, dflt) => {
  const i = process.argv.indexOf(name);
  return i > 0 ? process.argv[i + 1] : dflt;
};
const BASE = arg('--base', 'http://127.0.0.1:8810');
const SHOT_DIR = arg('--shots', path.join(HERE, '_shots'));
const LIVE_ONLY = process.argv.includes('--live');
const REPLAY_FILE = LIVE_ONLY ? null : arg('--replay-panic', path.join(HERE, 'fixtures', 'panic_20261029.json'));
const CARD_URL = BASE + '/';
const CHROME_CANDIDATES = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function getJson(url) {
  return new Promise((res, rej) => {
    http.get(url, (r) => {
      let b = '';
      r.on('data', (c) => { b += c; });
      r.on('end', () => { try { res(JSON.parse(b)); } catch (e) { rej(e); } });
    }).on('error', rej);
  });
}

class CDP {
  constructor(url) { this.url = url; this.id = 0; this.p = new Map(); this.consoleErrors = []; this.onPaused = null; }
  open() {
    return new Promise((res, rej) => {
      this.ws = new WebSocket(this.url);
      this.ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.id && this.p.has(m.id)) {
          const { r, j } = this.p.get(m.id);
          this.p.delete(m.id);
          m.error ? j(new Error(JSON.stringify(m.error))) : r(m.result);
          return;
        }
        if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
          this.consoleErrors.push((m.params.args || []).map((a) => a.value || a.description).join(' '));
        }
        if (m.method === 'Runtime.exceptionThrown') {
          this.consoleErrors.push('exception: ' + JSON.stringify(m.params.exceptionDetails).slice(0, 300));
        }
        if (m.method === 'Fetch.requestPaused' && this.onPaused) this.onPaused(m.params);
      };
      this.ws.onopen = res;
      this.ws.onerror = rej;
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
  close() { try { this.ws.close(); } catch (e) { /* ignore */ } }
}

let failed = 0;
function check(name, cond, detail) {
  if (cond) { console.log('  ok   ' + name); return; }
  failed++;
  console.log('  FAIL ' + name + (detail === undefined ? '' : ' -> ' + JSON.stringify(detail)));
}

async function waitFor(cdp, expr, ms = 25000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    if (await cdp.eval(expr)) return true;
    await sleep(250);
  }
  return false;
}

async function main() {
  const probe = await fetch(BASE + '/').then((r) => r.status).catch(() => 0);
  if (probe !== 200) { console.log('SKIP 实例未启动 ' + BASE); return 0; }
  const chrome = CHROME_CANDIDATES.find((p) => fs.existsSync(p));
  if (!chrome) { console.log('SKIP 无 Chrome/Edge'); return 0; }
  fs.mkdirSync(SHOT_DIR, { recursive: true });
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'thm-card-'));
  const port = 9483;
  const proc = spawn(chrome, [
    '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
    '--remote-debugging-port=' + port, '--user-data-dir=' + profile,
    '--window-size=1600,1000', 'about:blank',
  ], { stdio: 'ignore' });

  let cdp = null;
  try {
    let ver = null;
    for (let i = 0; i < 60 && !ver; i++) {
      try { ver = await getJson('http://127.0.0.1:' + port + '/json/version'); } catch (e) { await sleep(250); }
    }
    if (!ver) { console.log('SKIP CDP 起不来'); return 0; }
    const list = await getJson('http://127.0.0.1:' + port + '/json/list');
    const target = list.find((t) => t.type === 'page');
    cdp = new CDP(target.webSocketDebuggerUrl);
    await cdp.open();
    await cdp.send('Runtime.enable');
    await cdp.send('Page.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

    if (REPLAY_FILE && fs.existsSync(REPLAY_FILE)) {
      const body = fs.readFileSync(REPLAY_FILE, 'utf8');
      cdp.onPaused = async (p) => {
        const url = p.request && p.request.url ? p.request.url : '';
        if (url.indexOf('/api/panic') >= 0) {
          await cdp.send('Fetch.fulfillRequest', {
            requestId: p.requestId,
            responseCode: 200,
            responseHeaders: [
              { name: 'Content-Type', value: 'application/json; charset=utf-8' },
              { name: 'Cache-Control', value: 'no-store' },
            ],
            body: Buffer.from(body, 'utf8').toString('base64'),
          });
          return;
        }
        await cdp.send('Fetch.continueRequest', { requestId: p.requestId });
      };
      await cdp.send('Fetch.enable', { patterns: [{ urlPattern: '*api/panic*', requestStage: 'Request' }] });
      console.log('  回放模式：/api/panic ← ' + path.basename(REPLAY_FILE));
    } else {
      console.log('  实时模式：不拦截任何请求');
    }

    await cdp.send('Page.navigate', { url: CARD_URL });
    const booted = await waitFor(cdp, "document.querySelectorAll('.rail-tab,.rail-btn').length > 4", 30000);
    check('壳启动', booted);
    if (!booted) return 1;
    const navClicked = await cdp.eval(`(() => {
      const b = Array.from(document.querySelectorAll('button')).find((x) => x.dataset.cardKey === 'thermometer::thermometer.main' || ['温度计', '情绪温度计'].includes(x.textContent.trim()));
      if (!b) return false;
      b.click();
      return true;
    })()`);
    check('点侧栏「情绪温度计」', navClicked);
    const rendered = await waitFor(cdp, "!!document.querySelector('.thm-root .thm-hero')", 30000);
    check('页面渲染', rendered);
    if (!rendered) {
      check('无错误信息', false, await cdp.eval("(document.querySelector('.thm-msg')||{}).textContent || ''"));
      return 1;
    }
    await sleep(700);

    const shape = await cdp.eval(`(() => {
      const root = document.querySelector('.thm-root');
      const txt = (sel) => { const n = root.querySelector(sel); return n ? n.textContent.trim() : null; };
      const all = (sel) => Array.from(root.querySelectorAll(sel));
      const svg = root.querySelector('svg.thm-chart');
      const gauge = root.querySelector('svg.thm-gauge-svg');
      const sigRows = Array.from(root.querySelectorAll('.thm-sig tbody tr')).map((tr) =>
        Array.from(tr.children).map((td) => ({ text: td.textContent.trim(), title: tr.title || '' })));
      return {
        hasHeroCardClass: root.querySelector('.thm-hero')?.classList.contains('pv-card'),
        gaugeStops: gauge ? gauge.querySelectorAll('linearGradient stop').length : 0,
        gaugeVal: txt('.thm-gauge-val'),
        band: txt('.thm-band'),
        zones: all('.thm-zone-chip b').map((n) => n.textContent.trim()),
        say: txt('.thm-say'),
        decide: txt('.thm-do-v'),
        decideWhy: txt('.thm-do-why'),
        kpiTitles: all('.thm-k .thm-k-t span:first-child').map((n) => n.textContent.trim()),
        dimCards: all('.thm-dim-card').length,
        dimTitles: all('.thm-dim-card .thm-dim-title b').map((n) => n.textContent.trim()),
        rulerCount: all('.thm-ruler-row').length,
        chartAreas: svg ? svg.querySelectorAll('path.thm-score-area').length : 0,
        chartIceBand: svg ? !!svg.querySelector('rect.thm-zone-ice') : false,
        chartHotBand: svg ? !!svg.querySelector('rect.thm-zone-hot') : false,
        polylineCount: svg ? svg.querySelectorAll('polyline').length : 0,
        alerts: all('.thm-a').length,
        sigRows,
        foot: txt('.thm-foot'),
        bar: txt('.thm-bar'),
        overflowX: root.scrollWidth > root.clientWidth + 2,
        chartRect: svg ? svg.getBoundingClientRect().toJSON() : null,
      };
    })()`);

    check('Hero 接入 pv-card', shape.hasHeroCardClass);
    check('Hero 弧形温度计 5 色渐变', shape.gaugeStops >= 5, shape.gaugeStops);
    check('Hero 状态胶囊属于五档之一', ['冰点', '偏冷', '中性', '偏热', '过热'].includes(shape.band), shape.band);
    check('Hero 展示全部五档条', JSON.stringify(shape.zones) === JSON.stringify(['冰点', '偏冷', '中性', '偏热', '过热']), shape.zones);
    check('操作姿态三态之一', ['等信号', '不加仓', '做结构', '早盘观察'].includes(shape.decide), shape.decide);
    check('伴随 KPI 3 格', shape.kpiTitles.length === 3, shape.kpiTitles);
    check('维度拆解 4 张 Bento 卡片', shape.dimCards === 4, shape.dimCards);
    check('维度拆解水平 250 日分位标尺 ≥ 12 行', shape.rulerCount >= 12, shape.rulerCount);
    check('60 日趋势含玻璃渐变面积填充', shape.chartAreas >= 1, shape.chartAreas);
    check('60 日趋势含冰点与过热参考区间带', shape.chartIceBand && shape.chartHotBand);
    check('预警区 ≥ 2 条', shape.alerts >= 2, shape.alerts);
    check('信号表 5 行 3 列且标注样本不足', shape.sigRows.length === 5 && shape.sigRows.every((r) => r.length === 3 && /样本不足/.test(r[0].title)));
    check('无横向溢出', !shape.overflowX);

    // 真实鼠标悬停触发 60 日趋势十字光标与日期详情卡（先滚入视口）
    await cdp.eval(`(() => {
      const svg = document.querySelector('svg.thm-chart');
      if (svg) svg.scrollIntoView({ block: 'center' });
    })()`);
    await sleep(200);
    const chartRect = await cdp.eval(`(() => {
      const svg = document.querySelector('svg.thm-chart');
      return svg ? svg.getBoundingClientRect().toJSON() : null;
    })()`);
    if (chartRect && chartRect.width > 40) {
      const mx = Math.round(chartRect.left + chartRect.width * 0.55);
      const my = Math.round(chartRect.top + chartRect.height * 0.45);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: mx, y: my });
      await sleep(180);
      const tipState = await cdp.eval(`(() => {
        const tip = document.querySelector('.thm-tip');
        const cross = document.querySelector('svg.thm-chart .thm-cross-v');
        return {
          tipVisible: tip ? tip.style.display !== 'none' : false,
          crossVisible: cross ? cross.style.display !== 'none' : false,
          tipDate: tip ? (tip.querySelector('.thm-tip-h b')?.textContent || '') : '',
        };
      })()`);
      check('趋势图悬停显示十字光标与日期详情卡', tipState.tipVisible && tipState.crossVisible && /^\d{4}-\d{2}-\d{2}$/.test(tipState.tipDate), tipState);
    }

    // 三主题切换实测与截图（截取视口下半部分含 60 日趋势图+悬停详情+预警+信号表，以及顶部）
    for (const theme of ['dark', 'light', 'eyecare']) {
      await cdp.eval(`document.documentElement.setAttribute('data-theme', '${theme}')`);
      await sleep(250);
      if (theme === 'dark') {
        const fullLow = await cdp.send('Page.captureScreenshot', { format: 'png' });
        fs.writeFileSync(path.join(SHOT_DIR, 'thermometer_lower_dark.png'), Buffer.from(fullLow.data, 'base64'));
      }
      await cdp.eval(`(() => { const st = document.querySelector('.stage'); if (st) st.scrollTop = 0; })()`);
      await sleep(160);
      const full = await cdp.send('Page.captureScreenshot', { format: 'png' });
      const shot = path.join(SHOT_DIR, `thermometer_${theme}.png`);
      fs.writeFileSync(shot, Buffer.from(full.data, 'base64'));
      console.log(`  截图 (${theme}): ${shot}`);
      if (theme !== 'eyecare') {
        await cdp.eval(`(() => { const svg = document.querySelector('svg.thm-chart'); if (svg) svg.scrollIntoView({ block: 'center' }); })()`);
        await sleep(120);
      }
    }

    check('无 console 异常', cdp.consoleErrors.length === 0, cdp.consoleErrors.slice(0, 3));
    return failed ? 1 : 0;
  } finally {
    if (cdp) cdp.close();
    try { proc.kill(); } catch (e) { /* ignore */ }
  }
}

main().then((code) => { console.log(failed ? 'FAILED ' + failed : 'ALL OK'); process.exit(code); }).catch((e) => {
  console.log('ERROR ' + (e && e.stack ? e.stack : e));
  process.exit(2);
});
