import assert from 'node:assert/strict';
import * as fmt from '../../web/shared/format.js';
import * as dom from '../../web/shared/dom.js';
import * as http from '../../web/shared/http.js';
import * as svg from '../../web/shared/svg.js';
import * as cel from '../../web/shared/quad_celestial.js';
import * as qg from '../../web/shared/quad_geom.js';

// format.js
assert.equal(fmt.esc('<a "b" & \'c\'>'), '&lt;a &quot;b&quot; &amp; &#39;c&#39;&gt;');
assert.equal(fmt.isNil(null), true);
assert.equal(fmt.isNil(''), true);
assert.equal(fmt.isNil(NaN), true);
assert.equal(fmt.isNil(0), false);
assert.equal(fmt.num('12.34'), 12.34);
assert.equal(fmt.num(''), null);
assert.equal(fmt.num(Infinity), null);
assert.equal(fmt.fmtNum(1.236, 2), '1.24');
assert.equal(fmt.fmtNum(null), '—');
assert.equal(fmt.pct(2.5), '+2.50%');
assert.equal(fmt.pct(-1.2), '-1.20%');
assert.equal(fmt.fmtRatioPct(0.1234, 1), '12.3%');
assert.equal(fmt.pp(1.5, 1), '+1.5pp');
assert.equal(fmt.fmtAmt(2.5e8), '2.5 亿');
assert.equal(fmt.fmtAmt(1.5e12), '1.50 万亿');
assert.equal(fmt.clsSign(1), 'up');
assert.equal(fmt.clsSign(-1), 'down');
assert.equal(fmt.clsSign(0), '');
assert.equal(fmt.code6('600519.SH'), '600519');
assert.equal(fmt.normalizeStockCode('920087'), '920087.BJ');
assert.equal(fmt.normalizeStockCode('600519'), '600519.SH');
assert.equal(fmt.normalizeStockCode('000001'), '000001.SZ');
assert.equal(fmt.normalizeStockCode('300432.SZ'), '300432.SZ');
assert.equal(fmt.isIndexCode('881101.TI'), true);
assert.equal(fmt.isIndexCode('000001.SH'), true);
assert.equal(fmt.isIndexCode('000001.SZ'), false);
assert.equal(fmt.kTsPlayable('600519'), true);
assert.equal(fmt.kTsPlayable('600519.SH'), true);
assert.equal(fmt.kTsPlayable('881101'), false);
assert.equal(fmt.errText(new Error('boom')), 'boom');
assert.equal(fmt.dShort('20261207'), '12/07');

// dom.js
const scoped = dom.scopeCss('.a, .b { color: var(--fg); }\n@media (max-width:600px){ .c{padding:0} }', '.it-card');
assert.match(scoped, /\.it-card \.a, \.it-card \.b \{ color: var\(--fg\); \}/);
assert.equal(dom.ensureCss('x', 'body{}', null), null);
assert.equal(dom.lsGet('missing', 'def'), 'def');
assert.equal(typeof dom.palette().up, 'string');

// svg.js
const ext = svg.extentOf([[1, 3], [2, null]], 0.1, 0.5);
assert.ok(ext && ext.lo < 1 && ext.hi > 3);
assert.equal(svg.sparkPath([1, null, 3], 1, 3, 20, 100), 'M0.00 20.00 L100.00 0.00');
assert.equal(svg.intradayPath([{ v: 1 }, { v: 3 }], 'v', 1, 3, 20, 100), 'M0.00 20.00 L100.00 0.00');
assert.match(svg.sparklineSvg([1, 2, 3]), /<svg /);

// http.js
const store = http.createTtlStore(5000);
let calls = 0;
const [r1, r2] = await Promise.all([
  store.fetchOnce('k', async () => { calls += 1; return { ok: 1 }; }),
  store.fetchOnce('k', async () => { calls += 1; return { ok: 1 }; }),
]);
assert.equal(calls, 1);
assert.deepEqual(r1, { ok: 1 });
assert.deepEqual(r2, { ok: 1 });

const prevFetch = globalThis.fetch;
try {
  globalThis.fetch = async (url, init) => ({
    ok: true,
    status: 200,
    statusText: 'OK',
    text: async () => JSON.stringify({ url, method: (init && init.method) || 'GET' }),
  });
  let enters = 0;
  let leaves = 0;
  const api = http.createApiClient('/api/p/demo', {
    onEnter: () => { enters += 1; return true; },
    onLeave: () => { leaves += 1; },
  });
  assert.deepEqual(await api.get('/ping'), { url: '/api/p/demo/ping', method: 'GET' });
  assert.deepEqual(await api.post('/api/abs', { a: 1 }), { url: '/api/abs', method: 'POST' });
  assert.equal(enters, 2);
  assert.equal(leaves, 2);
} finally {
  globalThis.fetch = prevFetch;
}

// quad_celestial.js
const mockDoc = (fx) => ({
  documentElement: {
    getAttribute(name) { return name === 'data-quadrant-fx' ? fx : ''; },
  },
});
assert.equal(cel.isCelestialThemeActive(mockDoc('blackhole')), true);
assert.equal(cel.isCelestialThemeActive(mockDoc('cosmic')), true);
assert.equal(cel.isCelestialThemeActive(mockDoc('classic')), false);
assert.equal(cel.isCelestialThemeActive(mockDoc('')), false);

// 1) sector 实盘风格 20 气泡干跑（含半导体/软件开发黑洞、元件/化学制品陨石、电池红巨星、电机小盘高弹性新星、绿球防黑洞误判）
const sec20 = [
  { id: 'in|881121', code: '881121.TI', name: '半导体', side: 'in', isExit: false, weight: 11.78, weightRatio: 6.2, dw: 0.33, amvPct: 8.2, pricePct: 3.1, diverge: 5.1, flow: 65.45, bull: true, cx: 420, cy: 80, r: 26, fill: 'var(--up-solid)' },
  { id: 'in|881163', code: '881163.TI', name: '软件开发', side: 'in', isExit: false, weight: 2.21, weightRatio: 1.16, dw: 0.21, amvPct: 6.5, pricePct: 2.4, diverge: 4.1, flow: 20.32, bull: true, cx: 340, cy: 110, r: 14, fill: 'var(--up-solid)' },
  { id: 'in|881281', code: '881281.TI', name: '电池', side: 'in', isExit: false, weight: 3.10, weightRatio: 1.63, dw: 0.19, amvPct: 5.93, pricePct: -2.75, diverge: 8.68, flow: -3.93, bull: false, cx: 360, cy: 130, r: 16, fill: 'var(--up-solid)' },
  { id: 'in|881277', code: '881277.TI', name: '电机', side: 'in', isExit: false, weight: 0.33, weightRatio: 0.17, dw: 0.10, amvPct: 45.31, pricePct: 8.93, diverge: 36.38, flow: 2.1, bull: true, isNew: false, isReentry: false, flipped: false, rankDelta: 0, cx: 140, cy: 150, r: 4.4, fill: 'var(--up-solid)' },
  // 大盘大跌日相对抗跌绿球：dw > 0 但 amvPct < 0，绝不可判黑洞
  { id: 'in|881999', code: '881999.TI', name: '抗跌绿球', side: 'in', isExit: false, weight: 4.0, weightRatio: 2.1, dw: 0.55, amvPct: -1.8, pricePct: -2.1, diverge: 0.3, flow: 5.0, bull: false, cx: 380, cy: 70, r: 18, fill: 'var(--down-solid)' },
  // 轻微负真实涨幅（-0.12%）不应误判虚火红巨星
  { id: 'in|881126', code: '881126.TI', name: '汽车零部件', side: 'in', isExit: false, weight: 2.8, weightRatio: 1.47, dw: 0.08, amvPct: 3.4, pricePct: -0.12, diverge: 3.52, flow: 1.0, bull: true, cx: 350, cy: 160, r: 15, fill: 'var(--up-solid)' },
  { id: 'out|881122', code: '881122.TI', name: '元件', side: 'out', isExit: false, weight: 4.70, weightRatio: 2.47, dw: -0.29, amvPct: -6.8, pricePct: -6.19, diverge: -0.61, flow: -14.49, bull: false, cx: 390, cy: 360, r: 19, fill: 'var(--down-solid)' },
  { id: 'out|881109', code: '881109.TI', name: '化学制品', side: 'out', isExit: false, weight: 1.84, weightRatio: 0.97, dw: -0.14, amvPct: -4.2, pricePct: -3.5, diverge: -0.7, flow: -11.83, bull: false, cx: 300, cy: 330, r: 12, fill: 'var(--down-solid)' },
];
for (let i = 0; i < 12; i += 1) {
  sec20.push({
    id: (i < 6 ? 'in|N' : 'out|N') + i,
    code: '8890' + String(i).padStart(2, '0') + '.TI',
    name: '常规板块' + i,
    side: i < 6 ? 'in' : 'out',
    isExit: false,
    weight: 1.2 + i * 0.1,
    weightRatio: 0.8 + i * 0.04,
    dw: i < 6 ? 0.02 : -0.02,
    amvPct: i < 6 ? 0.6 : -0.6,
    pricePct: i < 6 ? 0.4 : -0.4,
    diverge: 0.2,
    flow: null,
    bull: null,
    cx: 200 + i * 10,
    cy: 200 + i * 5,
    r: 10,
    fill: i < 6 ? 'var(--up-solid)' : 'var(--down-solid)',
  });
}
const secMap = cel.classifyCelestials(sec20, { mode: 'sector', period: 3, isIndexLayer: false, poolSize: 20, medWeight: 1.9 });
assert.equal(secMap.get('in|881121')?.kind, 'blackhole');
assert.equal(secMap.get('in|881163')?.kind, 'blackhole');
assert.equal(secMap.get('in|881281')?.kind, 'giant');
assert.equal(secMap.get('in|881277')?.kind, 'nova');
assert.equal(secMap.get('in|881277')?.reason, 'elastic');
assert.equal(secMap.get('out|881122')?.kind, 'meteor');
assert.equal(secMap.get('out|881109')?.kind, 'meteor');
assert.equal(secMap.has('in|881999'), false, 'falling green sector with dw>0 must not become blackhole');
assert.equal(secMap.has('in|881126'), false, 'minor pricePct=-0.12% must not trigger giant');
assert.equal(secMap.size, 6);

// 2) 长周期 period=20 时 diverge=3.8 不触发 giant（须 >= 5.0）
const longPeriodMap = cel.classifyCelestials([
  { id: 'in|LP', code: '881001.TI', name: '长窗伪背离', side: 'in', isExit: false, weight: 2.0, weightRatio: 1.0, dw: 0.08, amvPct: 3.1, pricePct: -0.7, diverge: 3.8, cx: 200, cy: 150, r: 12, fill: 'var(--up-solid)' },
], { mode: 'sector', period: 20, isIndexLayer: false, poolSize: 20, medWeight: 2.0 });
assert.equal(longPeriodMap.has('in|LP'), false);

// 3) L3 小中位权重自适应 dwFloor（medWeight=0.25 -> dwFloor=0.01，dw=0.03 可正常命中黑洞）
const l3Map = cel.classifyCelestials([
  { id: 'in|L3A', code: '884001.TI', name: 'L3领涨', side: 'in', isExit: false, weight: 0.4, weightRatio: 1.6, dw: 0.03, amvPct: 4.2, pricePct: 2.1, diverge: 2.1, cx: 260, cy: 120, r: 10, fill: 'var(--up-solid)' },
], { mode: 'sector', period: 1, isIndexLayer: false, poolSize: 20, medWeight: 0.25 });
assert.equal(l3Map.get('in|L3A')?.kind, 'blackhole');

// 4) INDEX / 紧凑池上限 <=3 且 nova=0，防御排除 code==='ALL'
const idxMap = cel.classifyCelestials([
  { id: 'all|ALL', code: 'ALL', name: '全A', side: 'all', isExit: false, weight: 100, weightRatio: 50, dw: 0.9, amvPct: 5.0, pricePct: 3.0, cx: 400, cy: 80, r: 26, fill: 'var(--up-solid)' },
  { id: 'all|A', code: '000300.SH', name: '沪深300', side: 'all', isExit: false, weight: 30, weightRatio: 2, dw: 0.25, amvPct: 3.2, pricePct: 2.0, cx: 350, cy: 100, r: 20, fill: 'var(--up-solid)' },
  { id: 'all|B', code: '399006.SZ', name: '创业板指', side: 'all', isExit: false, weight: 15, weightRatio: 1.2, dw: 0.22, amvPct: 3.0, pricePct: 1.9, cx: 320, cy: 120, r: 16, fill: 'var(--up-solid)' },
  { id: 'all|C', code: '000852.SH', name: '中证1000', side: 'all', isExit: false, weight: 10, weightRatio: 0.8, dw: -0.20, amvPct: -3.0, pricePct: -2.2, cx: 200, cy: 320, r: 14, fill: 'var(--down-solid)' },
  { id: 'all|D', code: '000016.SH', name: '上证50', side: 'all', isExit: false, weight: 12, weightRatio: 0.9, dw: 0.12, amvPct: 4.5, pricePct: -1.2, diverge: 5.7, cx: 260, cy: 160, r: 15, fill: 'var(--up-solid)' },
], { mode: 'sector', period: 3, isIndexLayer: true, poolSize: 12, medWeight: 12 });
assert.equal(idxMap.has('all|ALL'), false);
assert.equal(idxMap.size, 3);
assert.equal(idxMap.get('all|A')?.kind, 'blackhole');
assert.equal(idxMap.has('all|B'), false, 'compact pool caps blackhole at 1');
assert.equal(idxMap.get('all|C')?.kind, 'meteor');
assert.equal(idxMap.get('all|D')?.kind, 'giant');

// 5) 全局硬顶 <=6 与两轮公平分配（4 类各 2 个 = 8 候选 -> 严格裁到 6 且 4 类全代表）
const crowded = [
  { id: 'g1', code: 'G1', name: 'G1', side: 'in', isExit: false, weight: 2, weightRatio: 1.2, dw: 0.1, amvPct: 5, pricePct: -2, diverge: 7, cx: 200, cy: 120, r: 12, fill: 'var(--up-solid)' },
  { id: 'g2', code: 'G2', name: 'G2', side: 'in', isExit: false, weight: 2, weightRatio: 1.2, dw: 0.1, amvPct: 4.5, pricePct: -1.5, diverge: 6, cx: 210, cy: 120, r: 12, fill: 'var(--up-solid)' },
  { id: 'b1', code: 'B1', name: 'B1', side: 'in', isExit: false, weight: 6, weightRatio: 3, dw: 0.4, amvPct: 6, pricePct: 3, diverge: 3, cx: 360, cy: 90, r: 22, fill: 'var(--up-solid)' },
  { id: 'b2', code: 'B2', name: 'B2', side: 'in', isExit: false, weight: 5, weightRatio: 2.5, dw: 0.35, amvPct: 5, pricePct: 2.5, diverge: 2.5, cx: 340, cy: 100, r: 20, fill: 'var(--up-solid)' },
  { id: 'm1', code: 'M1', name: 'M1', side: 'out', isExit: false, weight: 5, weightRatio: 2.5, dw: -0.4, amvPct: -6, pricePct: -4, diverge: -2, cx: 350, cy: 360, r: 20, fill: 'var(--down-solid)' },
  { id: 'm2', code: 'M2', name: 'M2', side: 'out', isExit: false, weight: 4, weightRatio: 2, dw: -0.35, amvPct: -5, pricePct: -3.5, diverge: -1.5, cx: 330, cy: 350, r: 18, fill: 'var(--down-solid)' },
  { id: 'n1', code: 'N1', name: 'N1', side: 'in', isExit: false, weight: 0.4, weightRatio: 0.2, dw: 0.12, amvPct: 20, pricePct: 6, diverge: 14, isNew: true, cx: 120, cy: 140, r: 6, fill: 'var(--up-solid)' },
  { id: 'n2', code: 'N2', name: 'N2', side: 'in', isExit: false, weight: 0.5, weightRatio: 0.25, dw: 0.11, amvPct: 18, pricePct: 5, diverge: 13, isNew: true, cx: 130, cy: 150, r: 6.5, fill: 'var(--up-solid)' },
];
const crowdedMap = cel.classifyCelestials(crowded, { mode: 'sector', period: 3, isIndexLayer: false, poolSize: 20, medWeight: 2 });
assert.equal(crowdedMap.size, 6);
const kindsSeen = new Set(Array.from(crowdedMap.values()).map((v) => v.kind));
assert.deepEqual(Array.from(kindsSeen).sort(), ['blackhole', 'giant', 'meteor', 'nova']);

// 6) intraday 物理量口径（含底噪护栏、连续脉冲与 yP95 降级、虚火空心、缺值 remnant）
const intraItems = [
  { id: 'BH', code: '881121.TI', name: '半导体', weight: 8, weightRatio: 4, dw: 0.08, amvPct: 4.5, pricePct: 2.2, excessY: 3.1, surgeDy: 0.6, surgeDx: 0.4, cx: 480, cy: 90, r: 22, fill: 'var(--up)' },
  { id: 'NOISE', code: '881002.TI', name: '早盘噪音', weight: 4, weightRatio: 2, dw: 0.005, amvPct: 0.6, pricePct: 0.3, excessY: 0.2, surgeDy: null, surgeDx: null, cx: 360, cy: 200, r: 14, fill: 'var(--up)' },
  { id: 'MET', code: '881122.TI', name: '元件', weight: 5, weightRatio: 2.5, dw: -0.07, amvPct: -3.5, pricePct: -2.0, excessY: -2.4, surgeDy: -0.9, surgeDx: -0.5, cx: 140, cy: 360, r: 18, fill: 'var(--down)' },
  { id: 'NV1', code: '881277.TI', name: '电机', weight: 0.4, weightRatio: 0.2, dw: 0.01, amvPct: 3.8, pricePct: 1.9, excessY: 2.3, surgeDy: 1.9, surgeDx: 0.8, cx: 450, cy: 130, r: 6, fill: 'var(--up)' },
  { id: 'NV2', code: '881278.TI', name: '单点新星', weight: 0.5, weightRatio: 0.25, dw: 0.01, amvPct: 3.5, pricePct: 1.2, excessY: 2.8, surgeDy: null, surgeDx: null, cx: 420, cy: 110, r: 7, fill: 'var(--up)' },
  { id: 'GI', code: '881300.TI', name: '虚拉板块', weight: 3, weightRatio: 1.5, dw: -0.04, amvPct: -0.9, pricePct: 1.6, excessY: -2.1, surgeDy: null, surgeDx: null, cx: 440, cy: 340, r: 15, fill: 'var(--up)' },
  { id: 'REM', code: '881301.TI', name: '缺值板块', weight: 1, weightRatio: 0.5, dw: null, amvPct: null, pricePct: null, excessY: null, cx: 300, cy: 200, r: 8, fill: 'var(--dim)' },
];
const intraMap = cel.classifyCelestials(intraItems, { mode: 'intraday', period: 1, isIndexLayer: false, poolSize: 20, medWeight: 2, yP95: 2.5 });
assert.equal(intraMap.get('BH')?.kind, 'blackhole');
assert.equal(intraMap.has('NOISE'), false, 'intraday noise below threshold must be filtered');
assert.equal(intraMap.get('MET')?.kind, 'meteor');
assert.equal(intraMap.get('NV1')?.kind, 'nova');
assert.equal(intraMap.get('NV1')?.reason, 'surge');
assert.equal(intraMap.get('NV2')?.kind, 'nova');
assert.equal(intraMap.get('NV2')?.reason, 'top5');
assert.equal(intraMap.get('GI')?.kind, 'giant');
assert.equal(intraMap.get('REM')?.kind, 'remnant');

// 7) 多实例 <defs> ID 隔离、双层 <g>、三项备忘（黑洞两段 clip / giant 浅红壳 / nova 大半径脉冲封顶）与零裸色
const defsA = cel.renderCelestialDefs('sec1', secMap);
const defsB = cel.renderCelestialDefs('it2', intraMap);
assert.ok(defsA.includes('id="pvq-sec1-bh-halo"') && defsA.includes('id="pvq-sec1-met-tail"') && defsA.includes('id="pvq-sec1-nova-halo"'));
assert.ok(defsB.includes('id="pvq-it2-bh-halo"') && !defsB.includes('pvq-sec1-'));
assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(defsA + defsB), false);
assert.equal(/rgba?\([^)]*\)/.test(defsA + defsB), false);

const bhSvg = cel.renderCelestialBubble(
  { ...sec20[0], r: 6 },
  secMap.get('in|881121'),
  { scopeId: 'sec1', plotClipId: 'pvq-sec1-plot', wrapperClass: 'vq-b', wrapperAttrs: 'data-vkey="in|881121" data-nocard', dashAttr: '', ariaLabel: '半导体' },
);
assert.ok(bhSvg.includes('r="6.0"'), 'blackhole must preserve true radius without inflating to 8');
assert.ok(bhSvg.includes('vq-bh') && bhSvg.includes('data-celestial="blackhole"') && bhSvg.includes('data-celestial-name="半导体"'));
assert.equal((bhSvg.match(/class="pvq-fx-clip"/g) || []).length, 2, 'blackhole must use two-segment pvq-fx-clip for front/back occlusion');
assert.ok(bhSvg.indexOf('pvq-bh-front') > bhSvg.indexOf('pvq-bh-core'), 'bh-front must render above bh-core');
assert.equal(bhSvg.includes('<ellipse'), false);

const giantSvg = cel.renderCelestialBubble(
  intraItems[5],
  intraMap.get('GI'),
  { scopeId: 'it2', plotClipId: 'stqClip-2', wrapperClass: 'st-bub', wrapperAttrs: 'data-code="881300.TI"', ariaLabel: '虚拉板块' },
);
assert.ok(giantSvg.includes('style="fill:var(--up);stroke:var(--up)" fill-opacity="0.16"'), 'giant must use item.fill at 0.16 opacity');
assert.equal(giantSvg.includes('var(--bg)'), false, 'giant must never use dark --bg core');

const bigNovaSvg = cel.renderCelestialBubble(
  { ...sec20[3], r: 24 },
  secMap.get('in|881277'),
  { scopeId: 'sec1', plotClipId: 'pvq-sec1-plot', wrapperClass: 'vq-b', wrapperAttrs: 'data-vkey="in|881277"' },
);
assert.ok(bigNovaSvg.includes('r="20.6"'), 'large nova pulseR must clamp to (r+9)/1.6 so 1.6x expansion <= r+9px');

const metSvg = cel.renderCelestialBubble(
  sec20[6],
  secMap.get('out|881122'),
  { scopeId: 'sec1', plotClipId: 'pvq-sec1-plot', wrapperClass: 'vq-b', wrapperAttrs: 'data-vkey="out|881122"', dashAttr: ' stroke-dasharray="4 3"' },
);
assert.ok(metSvg.includes('rotate(-58)') && metSvg.includes('stroke-dasharray="4 3"'));

const allRendered = bhSvg + giantSvg + bigNovaSvg + metSvg;
assert.equal(/<[^>]*transform="translate\([^>]*pvq-anim|<[^>]*pvq-anim[^>]*transform="translate\(/.test(allRendered), false, 'animated node must never share SVG translate attribute');
assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(allRendered), false);
assert.equal(/rgba?\([^)]*\)/.test(allRendered), false);

// 8) formatCelestialTip & renderCelestialLegendHtml
const bhTip = cel.formatCelestialTip(secMap.get('in|881121'), sec20[0], { mode: 'sector' });
assert.ok(bhTip && bhTip.label === '吸金黑洞' && bhTip.text.includes('+0.33pp') && bhTip.html.includes('pvq-tip-bh'));
const giTip = cel.formatCelestialTip(intraMap.get('GI'), intraItems[5], { mode: 'intraday' });
assert.ok(giTip && giTip.label === '虚火红巨星' && giTip.text.includes('缩量虚拉'));
assert.equal(cel.formatCelestialTip(null, sec20[0]), null);
assert.ok(cel.renderCelestialLegendHtml(mockDoc('blackhole')).includes('pvq-legend'));
assert.equal(cel.renderCelestialLegendHtml(mockDoc('classic')), '');

// quad_geom.js
const sm = qg.emaSmooth([{ x: 0, y: 0 }, { x: 10, y: 20 }, { x: 20, y: 40 }], 0.5);
assert.equal(sm.length, 3);
assert.equal(sm[1].x, 5);
assert.ok(qg.catmullRomD(sm).startsWith('M0.0 0.0 C'));
assert.ok(qg.taperedRibbonPath(sm, 2, 8, 12).endsWith(' Z'));
assert.ok(qg.taperedRibbonPath(sm, 2, 8, 12, { smooth: true }).endsWith(' Z'));
const cl = qg.clampToPlot(10, 5, 12, { ml: 50, mt: 24, plotW: 500, plotH: 400 });
assert.deepEqual(cl, { cx: 62, cy: 36, clipped: true });
const placed = qg.placePinnedLabels(
  [{ cx: 120, cy: 120, r: 14, text: '半导体', weight: 10 }, { cx: 126, cy: 122, r: 10, text: '算力', weight: 5 }],
  [{ cx: 120, cy: 120, r: 14 }, { cx: 126, cy: 122, r: 10 }],
  { ml: 50, mt: 24, plotW: 500, plotH: 400 },
);
assert.equal(placed.length, 2);
assert.ok(placed[0].rect.w > 0 && placed[1].rect.h > 0);

console.log('shared_utils.test.mjs OK');
