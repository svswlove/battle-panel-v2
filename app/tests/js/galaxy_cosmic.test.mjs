import test from 'node:test';
import assert from 'node:assert/strict';

import {
  computeSkyMeteor,
  drawMaGalaxyRiver,
  drawStarfieldBackdrop,
  pickRiverLines,
  readKlineThemeCaps,
} from '../../plugins/kline/frontend/v2/galaxy_river.js';
import {
  isBlackholeThemeActive,
  pickBlackholeKeys,
  renderBlackholeBubble,
  renderBlackholeDefs,
  toSectorQuadItem,
  classifyCelestials,
  renderCelestialDefs,
  renderCelestialBubble,
  formatCelestialTip,
  renderCelestialLegendHtml,
} from '../../plugins/sector/frontend/cosmic_quad.js';
import { createThemeFx as createGalaxyFx } from '../../../themes/packs/galaxy/fx.js';
import { createStarshipGame, SHIP_TIERS } from '../../../themes/packs/galaxy/assets/starship.js';
import {
  BASE_REWARDS,
  LEVERAGE_TIERS,
  STOCK_DNA_POOL,
  STRATEGY_DEFS,
  detectWeatherFromAnchors,
  getLeverageTier,
  resolveRank,
  resolveDriveStance,
  resolveSoloBadge,
  resolveStrategyTrade,
  rollStockDna,
} from '../../../themes/packs/galaxy/assets/starship_config.js';
import { drawDrop } from '../../../themes/packs/galaxy/assets/starship_draw.js';
import { drawPopups } from '../../../themes/packs/galaxy/assets/starship_hud.js';
import { createRunRecorder } from '../../../themes/packs/galaxy/assets/starship_telemetry.js';
import { readChartPalette, renderEquityChart } from '../../web/shell_cruise_chart.js';
import { isBattleQuery } from '../../web/shell_battle_eva.js';

function makeMockDoc(attrs = {}) {
  return {
    documentElement: {
      getAttribute(name) {
        return Object.prototype.hasOwnProperty.call(attrs, name) ? attrs[name] : '';
      },
    },
  };
}

function makeMockCanvasCtx() {
  const ops = [];
  const strokeStyles = [];
  return {
    ops,
    strokeStyles,
    globalAlpha: 1,
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
    lineJoin: 'miter',
    lineCap: 'butt',
    font: '',
    textAlign: 'left',
    save() { ops.push('save'); },
    restore() { ops.push('restore'); },
    setTransform() {},
    clearRect() {},
    translate() { ops.push('translate'); },
    rotate() { ops.push('rotate'); },
    scale() { ops.push('scale'); },
    beginPath() { ops.push('beginPath'); },
    closePath() { ops.push('closePath'); },
    moveTo() {},
    lineTo() {},
    arc() { ops.push('arc'); },
    ellipse() { ops.push('ellipse'); },
    fill() { ops.push('fill'); },
    stroke() { ops.push('stroke'); strokeStyles.push(this.strokeStyle); },
    fillRect() { ops.push('fillRect'); },
    fillText(txt) { ops.push('fillText:' + txt); },
    strokeText(txt) { ops.push('strokeText:' + txt); },
    setLineDash() {},
    clip() { ops.push('clip'); },
    createLinearGradient() {
      return { addColorStop() {} };
    },
  };
}

const TEST_COLS = {
  fg: 'var(--fg)',
  accent: 'var(--accent)',
  cyan: 'var(--cyan)',
  warn: 'var(--warn)',
  up: 'var(--up)',
  down: 'var(--down)',
  card: 'var(--card)',
  bg: 'var(--bg)',
};

function withFixedRandom(valOrFn, fn) {
  const orig = Math.random;
  Math.random = typeof valOrFn === 'function' ? valOrFn : () => valOrFn;
  try {
    return fn();
  } finally {
    Math.random = orig;
  }
}

test('readKlineThemeCaps respects declarative attributes and light/off downgrade', () => {
  const galaxyMid = readKlineThemeCaps(makeMockDoc({
    'data-kline-cloud': 'galaxy',
    'data-kline-bg': 'starfield',
    'data-userfx': 'mid',
  }));
  assert.equal(galaxyMid.cloud, 'galaxy');
  assert.equal(galaxyMid.canvasBg, 'starfield');
  assert.equal(galaxyMid.animate, true);

  const galaxyLight = readKlineThemeCaps(makeMockDoc({
    'data-kline-cloud': 'galaxy',
    'data-userfx': 'light',
  }));
  assert.equal(galaxyLight.animate, false);

  const galaxyOff = readKlineThemeCaps(makeMockDoc({
    'data-kline-cloud': 'galaxy',
    'data-userfx': 'off',
  }));
  assert.equal(galaxyOff.animate, false);
});

test('pickRiverLines prefers yellow/white and falls back to first two MA lines', () => {
  const y = [10, 11, 12];
  const w = [9, 10, 11];
  const p1 = pickRiverLines({ showYellow: true, showWhite: true, yellow: y, white: w });
  assert.deepEqual(p1, { a: y, b: w });

  const ma5 = [10, 10.5, 11];
  const ma20 = [9.5, 9.8, 10.2];
  const p2 = pickRiverLines({
    showYellow: false,
    showWhite: false,
    maLines: [{ values: ma5 }, { values: ma20 }],
  });
  assert.deepEqual(p2, { a: ma5, b: ma20 });
});

test('drawStarfieldBackdrop and drawMaGalaxyRiver render cleanly with clip and stars', () => {
  const ctx = makeMockCanvasCtx();
  const pal = {
    isDark: true,
    fg: '#ECF2FF',
    accent: '#7C9CFF',
    cyan: '#5EEAD4',
    warn: '#F5B841',
    up: '#FF5C77',
    down: '#26D07C',
    purple: '#B794F6',
  };
  const bm = { width: 800, height: 420 };
  drawStarfieldBackdrop(ctx, bm, pal, 1, 1, 1.2);
  assert.ok(ctx.ops.includes('arc'), 'starfield backdrop should draw stars');

  const bars = [0, 1, 2, 3, 4].map((i) => ({ time: 1700000000 + i * 86400 }));
  const S = {
    bars,
    showYellow: true,
    showWhite: true,
    yellow: [10, 10.5, 11, 11.4, 12],
    white: [7.0, 7.2, 7.5, 7.9, 8.2],
    galaxyCaps: { cloud: 'galaxy', fxTier: 'vivid' },
    series: { priceToCoordinate: (v) => 300 - v * 15 },
  };
  const ts = { logicalToCoordinate: (i) => 80 + i * 60 };
  const ctx2 = makeMockCanvasCtx();
  drawMaGalaxyRiver(ctx2, S, ts, pal, 1, 1, bm, 0, 4, 0.35);
  assert.ok(ctx2.ops.includes('clip'), 'MA galaxy river must clip inside ribbon');
  assert.ok(ctx2.ops.includes('ellipse'), 'MA galaxy river should render ringed Saturn planet');
  assert.ok(ctx2.ops.includes('arc'), 'MA galaxy river should render planets and pinpoint stars');
  assert.ok(ctx2.ops.includes('stroke'), 'MA galaxy river should render planet rings');
});

test('sky meteor trajectory is strictly diagonal and 100% collinear with tapered tail', () => {
  const bm = { width: 800, height: 420 };
  let total = 0;
  let active = 0;
  const activeCycles = new Set();
  for (let ph = 0; ph <= 32; ph += 0.06) {
    total += 1;
    const m1 = computeSkyMeteor(bm, ph, 1);
    if (!m1) continue;
    active += 1;
    activeCycles.add(Math.floor(ph / 7.6));
    assert.ok(m1.tailLen <= m1.dist + 1e-6, 'tail must never extend behind ignition origin');
    const m2 = computeSkyMeteor(bm, ph + 0.01, 1);
    if (m2 && Math.floor(ph / 7.6) === Math.floor((ph + 0.01) / 7.6) && m1.tailLen > 1.5) {
      const vx = m2.hx - m1.hx;
      const vy = m2.hy - m1.hy;
      const dx = m1.hx - m1.tx;
      const dy = m1.hy - m1.ty;
      const vNorm = Math.hypot(vx, vy);
      const dNorm = Math.hypot(dx, dy);
      assert.ok(vNorm > 0 && dNorm > 0);
      const cosSim = (vx * dx + vy * dy) / (vNorm * dNorm);
      assert.ok(cosSim > 0.9999, `head velocity and tail must be collinear, got cosSim=${cosSim}`);
      assert.ok(vy > 0, 'meteor must descend downward');
      assert.ok(Math.abs(vy / vx) >= 0.45, `meteor must be diagonal (not horizontal), got |vy/vx|=${Math.abs(vy / vx)}`);
    }
  }
  assert.ok(active / total < 0.20, `meteor should stay silent most frames, got active ratio ${(active / total).toFixed(3)}`);
  assert.ok(activeCycles.size >= 3, `expected >=3 active cycles, got ${activeCycles.size}`);

  const ctx = makeMockCanvasCtx();
  const pal = {
    isDark: true, fg: 'var(--fg)', accent: 'var(--accent)', cyan: 'var(--cyan-300)', warn: 'var(--warn)',
  };
  drawStarfieldBackdrop(ctx, bm, pal, 1, 1, 0.35);
  assert.ok(ctx.ops.includes('closePath') && ctx.ops.includes('fill') && ctx.ops.includes('arc'), 'active meteor must draw tapered plasma wedge and head glow');
});

test('cosmic_quad proxy delegates to shared 4+1 celestial layer with green-bubble guard and scoped defs', () => {
  assert.equal(isBlackholeThemeActive(makeMockDoc({ 'data-quadrant-fx': 'blackhole' })), true);
  assert.equal(isBlackholeThemeActive(makeMockDoc({ 'data-quadrant-fx': 'classic' })), false);
  assert.ok(renderCelestialLegendHtml(makeMockDoc({ 'data-quadrant-fx': 'blackhole' })).includes('pvq-legend'));
  assert.equal(renderCelestialLegendHtml(makeMockDoc({ 'data-quadrant-fx': 'classic' })), '');

  const pts = [
    { r: { side: 'in', code: 'A', name: '半导体', isExit: false, weight: 11.78, dw: 0.33, pct: 4.16, flow: 65.45 }, rt: 5.83, cx: 300, cy: 120, rr: 22, fill: 'var(--up-solid)' },
    { r: { side: 'in', code: 'B', name: '软件开发', isExit: false, weight: 2.21, dw: 0.21, pct: 11.67, flow: 20.32 }, rt: 1.09, cx: 260, cy: 150, rr: 15, fill: 'var(--up-solid)' },
    { r: { side: 'in', code: 'C', name: '抗跌绿球', isExit: false, weight: 3.10, dw: 0.50, pct: -2.40, flow: 12.0 }, rt: 1.53, cx: 240, cy: 140, rr: 16, fill: 'var(--down-solid)' },
    { r: { side: 'in', code: 'BAT', name: '电池', isExit: false, weight: 3.44, dw: 0.15, pct: 5.93, flow: -3.93 }, rt: 1.70, cx: 275, cy: 165, rr: 17, fill: 'var(--up-solid)' },
    { r: { side: 'in', code: 'MTR', name: '电机', isExit: false, weight: 0.33, dw: 0.10, pct: 45.31, flow: 2.73, streak: 2 }, rt: 0.16, cx: 120, cy: 175, rr: 5, fill: 'var(--up-solid)' },
    { r: { side: 'in', code: 'E', name: '退出板块', isExit: true, weight: 2.78, dw: 0.40, pct: 6.50, flow: 30.0 }, rt: 1.38, cx: 310, cy: 100, rr: 16, fill: 'var(--up-solid)' },
    { r: { side: 'out', code: 'F', name: '元件', isExit: false, weight: 4.70, dw: -0.29, pct: -4.73, flow: -14.49 }, rt: 2.33, cx: 290, cy: 320, rr: 18, fill: 'var(--down-solid)' },
    { r: { side: 'out', code: 'G', name: '化学制品', isExit: false, weight: 1.84, dw: -0.14, pct: -6.15, flow: -11.83 }, rt: 0.91, cx: 190, cy: 300, rr: 13, fill: 'var(--down-solid)' },
  ];
  // 补齐 14+ 标准池规模以触发完整 4+1 分类配额
  for (let i = 0; i < 8; i += 1) {
    pts.push({
      r: { side: i < 4 ? 'in' : 'out', code: 'N' + i, name: '常规' + i, isExit: false, weight: 2.0, dw: i < 4 ? 0.02 : -0.02, pct: i < 4 ? 0.4 : -0.4, flow: 0 },
      rt: 1.0, cx: 200 + i * 10, cy: 220, rr: 11, fill: i < 4 ? 'var(--up-solid)' : 'var(--down-solid)',
    });
  }
  const flowMap = {
    A: { real_pct: 0.69, diverge: 3.47, bull: true },
    B: { real_pct: 2.14, diverge: 9.53, bull: true },
    C: { real_pct: -3.20, diverge: 0.80, bull: false },
    BAT: { real_pct: -2.75, diverge: 8.68, bull: true },
    MTR: { real_pct: 8.93, diverge: 36.38, bull: true },
    F: { real_pct: -6.19, diverge: 1.46, bull: false },
    G: { real_pct: -3.19, diverge: -2.96, bull: false },
  };

  const bhMap = pickBlackholeKeys(pts, { flowMap, period: 3, medWeight: 2.02 });
  assert.equal(bhMap.size, 2, 'standard blackhole cap must be <= 2');
  assert.equal(bhMap.get('in|A').rank, 1);
  assert.equal(bhMap.get('in|B').rank, 2);
  assert.equal(bhMap.has('in|C'), false, 'falling green sector with dw>0 must NOT become a blackhole');
  assert.equal(bhMap.has('in|BAT'), false, 'divergent fake-up giant must NOT become a blackhole');
  assert.equal(bhMap.has('in|E'), false, 'exit sectors must not become black holes');
  assert.equal(bhMap.has('out|F'), false, 'outflow sectors must not become black holes');

  const allMap = pickBlackholeKeys(pts, { flowMap, period: 3, medWeight: 2.02, allKinds: true });
  assert.equal(allMap.get('in|A').kind, 'blackhole');
  assert.equal(allMap.get('in|B').kind, 'blackhole');
  assert.equal(allMap.get('in|BAT').kind, 'giant', 'AMV up + real price down with high diverge must classify as giant');
  assert.equal(allMap.get('in|MTR').kind, 'nova', 'small-weight high-elasticity breakout (电机) must classify as nova');
  assert.equal(allMap.get('out|F').kind, 'meteor');
  assert.equal(allMap.get('out|G').kind, 'meteor');
  assert.equal(allMap.get('in|E').kind, 'remnant');

  const defsA = renderBlackholeDefs('secA', allMap);
  const defsB = renderBlackholeDefs('secB', allMap);
  assert.ok(defsA.includes('id="pvq-secA-bh-halo"') && defsA.includes('id="pvq-secA-bh-core"'));
  assert.ok(defsA.includes('id="pvq-secA-bh-back"') && defsA.includes('id="pvq-secA-bh-front"'));
  assert.ok(defsA.includes('id="pvq-secA-met-tail"') && defsA.includes('id="pvq-secA-nova-halo"'));
  assert.ok(defsB.includes('id="pvq-secB-bh-halo"') && !defsB.includes('pvq-secA-'), 'multi-instance defs must isolate scopeId');

  const svgBh = renderBlackholeBubble(pts[0], allMap.get('in|A'), '', '半导体', { scopeId: 'secA', plotClipId: 'pvq-secA-plot', flowMap });
  assert.ok(svgBh.includes('vq-bh') && svgBh.includes('pvq-cel-bh') && svgBh.includes('data-celestial="blackhole"') && svgBh.includes('data-celestial-name="半导体"'));
  assert.ok(svgBh.includes('pvq-bh-plane') && svgBh.includes('scale(1 0.42)'), 'accretion ring must squash outer orbital plane instead of rotating ellipse');
  assert.ok(svgBh.includes('pvq-bh-spin') && svgBh.includes('pvq-bh-spin-in') && svgBh.includes('vq-ring') && svgBh.includes('pvq-core-ring') && svgBh.includes('pvq-bh-core'));
  assert.ok(svgBh.includes('clip-path="url(#pvq-secA-bh-back)"') && svgBh.includes('clip-path="url(#pvq-secA-bh-front)"'));
  assert.equal(svgBh.includes('<ellipse'), false, 'black hole SVG must not rotate 2D <ellipse> elements');
  assert.ok(svgBh.indexOf('pvq-bh-front') > svgBh.indexOf('pvq-bh-core'), 'front accretion ring must render above event horizon core');

  const smallNovaItem = toSectorQuadItem(pts[4], flowMap, 2.02);
  const svgNova = renderCelestialBubble(smallNovaItem, allMap.get('in|MTR'), { scopeId: 'secA', plotClipId: 'pvq-secA-plot', wrapperClass: 'vq-b' });
  assert.ok(svgNova.includes('r="5.0"'), 'small nova bubble must preserve true weight radius without forced inflation');
  const giantTip = formatCelestialTip(allMap.get('in|BAT'), toSectorQuadItem(pts[3], flowMap, 2.02), { mode: 'sector', period: 3 });
  assert.ok(giantTip && giantTip.label === '虚火红巨星' && giantTip.html.includes('pvq-tip-giant'));

  const allMarkup = defsA + svgBh + svgNova;
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(allMarkup), false, 'celestial SVG must contain zero raw hex');
  assert.equal(/rgba?\([^)]*\)/.test(allMarkup), false, 'celestial SVG must contain zero raw rgba');
});

test('galaxy fx renders comet tail, star-needle head, interactive star-flare, warp and supernova cleanly', () => {
  const fx = createGalaxyFx({ width: 1200, height: 700 });
  const pal = { fg: 'var(--fg)', accent: 'var(--accent)', cyan: 'var(--cyan-300)', warn: 'var(--warn)', up: 'var(--up)' };
  const bgCtx = makeMockCanvasCtx();
  const burstCtx = makeMockCanvasCtx();

  fx.onEnter({ bw: 1200, bh: 700, isVivid: false, palette: pal, perfScale: 1 });
  fx.onClick({ x: 300, y: 200, isVivid: false, palette: pal, perfScale: 1 });

  // Normal navigation with moving comet cursor
  fx.render({
    bgCtx, burstCtx, width: 1200, height: 700, bw: 1200, bh: 700, dpr: 1, dt: 0.016, t: 1.0,
    isVivid: false, perfScale: 1, palette: pal,
    pointer: { inside: true, sx: 200, sy: 180, vInside: true, vx: 220, vy: 200, interactive: false, suppress: false },
  });
  fx.render({
    bgCtx, burstCtx, width: 1200, height: 700, bw: 1200, bh: 700, dpr: 1, dt: 0.016, t: 1.02,
    isVivid: false, perfScale: 1, palette: pal,
    pointer: { inside: true, sx: 220, sy: 195, vInside: true, vx: 245, vy: 215, interactive: false, suppress: false },
  });
  assert.ok(burstCtx.ops.includes('stroke'), 'comet tail + needle rim should render strokes');
  assert.ok(burstCtx.ops.includes('fillRect'), 'star-needle glint should render');

  // Hovering interactive button -> rotating star-flare
  burstCtx.ops.length = 0;
  fx.render({
    bgCtx, burstCtx, width: 1200, height: 700, bw: 1200, bh: 700, dpr: 1, dt: 0.016, t: 1.05,
    isVivid: true, perfScale: 1, palette: pal,
    pointer: { inside: true, sx: 240, sy: 210, vInside: true, vx: 265, vy: 230, interactive: true, suppress: false },
  });
  assert.ok(burstCtx.ops.includes('rotate'), 'interactive hover must render rotating 4-point star-flare');

  // Hovering K-line canvas -> cosmic star-crosshair
  burstCtx.ops.length = 0;
  fx.render({
    bgCtx, burstCtx, width: 1200, height: 700, bw: 1200, bh: 700, dpr: 1, dt: 0.016, t: 1.08,
    isVivid: false, perfScale: 1, palette: pal,
    pointer: { inside: true, sx: 250, sy: 220, vInside: true, vx: 280, vy: 240, interactive: false, onChart: true, suppress: false },
  });
  assert.ok(burstCtx.ops.includes('stroke') && burstCtx.ops.includes('arc'), 'onChart must render cosmic star-crosshair');

  // Advance past nextMeteorAt -> background diagonal tapered meteor renders cleanly
  bgCtx.ops.length = 0;
  for (let step = 0; step < 5; step += 1) {
    fx.render({
      bgCtx, burstCtx, width: 1200, height: 700, bw: 1200, bh: 700, dpr: 1, dt: 0.05, t: 12.0 + step * 0.05,
      isVivid: true, perfScale: 1, palette: pal,
      pointer: { inside: false, sx: -999, sy: -999, vInside: false, vx: -999, vy: -999, interactive: false, suppress: false },
    });
  }
  assert.ok(bgCtx.ops.includes('closePath') && bgCtx.ops.includes('fill') && bgCtx.ops.includes('arc'), 'background starfield must render tapered diagonal meteor');

  fx.destroy();
});

test('starship requires foreground 30s idle with eager docked state and silently self-destructs if non-player ignores Stage 0', () => {
  const ended = [];
  const game = createStarshipGame({ onCruiseEnd: (s) => ended.push(s) });
  const ctx = makeMockCanvasCtx();
  const cols = { fg: 'var(--fg)', accent: 'var(--accent)', cyan: 'var(--cyan)', warn: 'var(--warn)', up: 'var(--up)', down: 'var(--down)', card: 'var(--card)', bg: 'var(--bg)' };
  const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

  // Background (foreground: false) for 35s must NOT dock
  for (let i = 0; i < 350; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: i * 0.1, pointer: ptr(400, 300), cols, foreground: false });
  }
  assert.equal(game.getState().mode, 'normal');

  // Foreground still for 29.5s -> still normal; at 30.2s -> docked (eager revving state)
  for (let i = 0; i < 295; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: i * 0.1, pointer: ptr(400, 300), cols, foreground: true });
  }
  assert.equal(game.getState().mode, 'normal');
  ctx.ops.length = 0;
  for (let i = 0; i < 8; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 30 + i * 0.1, pointer: ptr(400, 300), cols, foreground: true });
  }
  assert.equal(game.getState().mode, 'docked');
  assert.ok(game.getState().dockAge > 0, 'dockAge should advance while docked');
  assert.ok(ctx.ops.some((op) => op.includes('引擎预热就绪')), 'eager docked prompt must render');

  // Move >= 6px -> enters Stage 0 probing (score 0, NO HUD drawn, NO boss event)
  ctx.ops.length = 0;
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 31, pointer: ptr(420, 300), cols, foreground: true });
  assert.equal(game.getState().mode, 'cruising');
  assert.equal(game.getState().score, 0);
  assert.equal(game.getState().event, null);
  assert.equal(ctx.ops.some((op) => op.startsWith('fillText:Lv.1')), false, 'Stage 0 probing must not show HUD');

  // Ignore drops for 9.5s (push random spawns away so none collide with parked pointer) -> fuel drains to 0 -> quiet self-destruct
  for (let i = 0; i < 95; i += 1) {
    const st = game.getState();
    if (st.mode !== 'cruising') break;
    for (const d of st.drops) { d.x = 1100; d.y = 650; }
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 31.1 + i * 0.1, pointer: ptr(600, 350), cols, foreground: true });
  }
  assert.equal(game.getState().mode, 'normal');
  assert.equal(ended.length, 0, 'Stage 0 non-player self-destruct must be silent');
  game.destroy();
});

test('battle cheat code query and manual launchNow start cruising immediately with 5 strategy drops (2 stardust + b1/meteor/b3)', () => {
  assert.equal(isBattleQuery('battle'), true);
  assert.equal(isBattleQuery('  BATTLE '), true);
  assert.equal(isBattleQuery('battles'), false);
  assert.equal(isBattleQuery(''), false);

  const game = createStarshipGame();
  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  game.launchNow({ x: 600, y: 350, vw: 1200, vh: 700, cols });
  const st = game.getState();
  assert.equal(st.mode, 'cruising');
  assert.equal(st.drops.length, 5, 'manual launch should spawn 5 strategy drops');
  assert.deepEqual(st.drops.map((d) => d.kind), ['stardust', 'stardust', 'b1_star', 'meteor', 'b3_star']);
  assert.equal(st.fuel, 100);
  const origRand = Math.random;
  Math.random = () => 0.1;
  try {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: { vInside: true, vx: st.drops[0].x, vy: st.drops[0].y, suppress: false, onChart: false }, cols, foreground: true });
  } finally {
    Math.random = origRand;
  }
  assert.ok(game.getState().score >= 6, 'winning brick stardust should award >= 6 pts');
  game.destroy();
});

test('A-share hazards (limitdown, ST dual penalty to 0), bullstar, ship trail, and greedy sector black hole farming -> boom', () => {
  const ended = [];
  const anchors = {
    shields: [],
    bullNodes: [],
    bhNodes: [{ cx: 700, cy: 350, r: 28, key: 'bh_semi', name: '半导体' }],
  };
  const game = createStarshipGame({ getAnchors: () => anchors, onCruiseEnd: (s) => ended.push(s) });
  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

  game.launchNow({ x: 300, y: 300, vw: 1200, vh: 700, cols });
  const d0 = game.getState().drops[0];
  game.getState().drops.length = 0;
  game.getState().drops.push(d0);
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(320, 305), cols, foreground: true });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.05, pointer: ptr(340, 310), cols, foreground: true });
  assert.ok(game.getState().shipTrail.length >= 2, 'cruising movement must populate shipTrail');

  const origRand = Math.random;
  Math.random = () => 0.1;
  try {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.1, pointer: ptr(d0.x, d0.y), cols, foreground: true });
  } finally {
    Math.random = origRand;
  }
  assert.ok(game.getState().score >= 6, 'winning brick stardust should award >= 6 pts');

  // Inject bullstar (clear other random stardust so delta is deterministic) -> 1st board awards 36 pts and sets boardStreak = 1
  game.getState().drops.length = 0;
  game.getState().drops.push({ kind: 'bullstar', x: 400, y: 200, vx: 0, vy: 0, r: 8, age: 0, ttl: 4, phase: 0, grazed: false, trail: [{ x: 390, y: 210 }] });
  const sBeforeBull = game.getState().score;
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.2, pointer: ptr(400, 200), cols, foreground: true });
  assert.equal(game.getState().score - sBeforeBull, BASE_REWARDS.bullstar[0], '1st bullstar should award 36 pts');
  assert.equal(game.getState().boardStreak, 1);

  // Inject limitdown -> subtracts max(25, 12% score) & resets combo/boardStreak
  const sBeforeLd = game.getState().score;
  const expectedLdLoss = Math.round(Math.max(BASE_REWARDS.limitdownFloor, sBeforeLd * BASE_REWARDS.limitdownPct));
  game.getState().drops.push({ kind: 'limitdown', x: 420, y: 200, vx: 0, vy: 0, r: 8.5, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.25, pointer: ptr(420, 200), cols, foreground: true });
  assert.equal(game.getState().score, Math.max(0, sBeforeLd - expectedLdLoss));
  assert.equal(game.getState().combo, 0);
  assert.equal(game.getState().boardStreak, 0);

  // Inject ST bomb -> dual penalty: halves fuel AND deducts max(30, 18% score) with NO 10-pt floor (reaches 0!)
  const fuelBeforeSt = game.getState().fuel;
  const scoreBeforeSt = game.getState().score;
  assert.ok(scoreBeforeSt > 0 && scoreBeforeSt < BASE_REWARDS.stFloor, 'score should be below ST floor to verify zero-floor');
  game.getState().drops.push({ kind: 'st_bomb', x: 440, y: 200, vx: 0, vy: 0, r: 9.5, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.3, pointer: ptr(440, 200), cols, foreground: true });
  assert.ok(game.getState().fuel <= fuelBeforeSt * 0.55, 'hitting ST bomb must halve fuel immediately');
  assert.equal(game.getState().score, 0, 'ST bomb must have no 10-pt floor and can drop score to 0');

  // Rebuild score >= 20 so black hole farming activates
  game.getState().drops.push({ kind: 'bullstar', x: 500, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 4, phase: 0, grazed: false, trail: null });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.4, pointer: ptr(500, 300), cols, foreground: true });
  assert.ok(game.getState().score >= 36);

  // Refresh anchors then fly into 「半导体」 sector black hole outer ring (700+64, 350) -> continuously farms score
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.3, t: 1.7, pointer: ptr(764, 350), cols, foreground: true });
  const scoreBeforeFarm = game.getState().score;
  for (let i = 0; i < 6; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 1.8 + i * 0.1, pointer: ptr(764, 350), cols, foreground: true });
  }
  assert.ok(game.getState().score > scoreBeforeFarm, 'staying inside sector black hole ring must continuously add score');

  // Escape outside ring -> awards profit-taking bonus (bhExitSafe = 15 or bhExitPeak = 32)
  const scoreBeforeEscape = game.getState().score;
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 2.6, pointer: ptr(300, 350), cols, foreground: true });
  assert.ok(game.getState().score >= scoreBeforeEscape + BASE_REWARDS.bhExitSafe, 'escaping black hole after farming must award profit-taking bonus');

  // Re-enter and overstay until sucked into singularity -> BOOM!
  for (let i = 0; i < 50; i += 1) {
    if (game.getState().mode !== 'cruising') break;
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 2.8 + i * 0.1, pointer: ptr(705, 350), cols, foreground: true });
  }
  assert.equal(game.getState().mode, 'normal');
  assert.equal(ended.length, 1);
  assert.equal(ended[0].reason, 'blackhole_boom');
  assert.equal(ended[0].bhName, '半导体');
  assert.ok(Array.isArray(ended[0].points) && ended[0].points.length >= 2);
  game.destroy();
});

test('bear-market storm shield (村委会) drifts, teleports, heals during peak crash, and drains fuel during taper', () => {
  const game = createStarshipGame({ getAnchors: () => ({ shields: [{ x: 240, y: 180, w: 180, h: 110, key: 'c1' }], bullNodes: [], bhNodes: [] }) });
  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

  game.launchNow({ x: 300, y: 230, vw: 1200, vh: 700, cols });
  let t = 1.0, sawStorm = false, initShieldPos = null, drifted = false, teleported = false, healed = false, drainedInTaper = false;
  for (let step = 0; step < 620; step += 1) {
    const st = game.getState();
    if (st.mode !== 'cruising') break;
    let tx = 300, ty = 230;
    if (st.event && st.event.kind === 'storm') {
      sawStorm = true;
      const sh = st.event.shields[0];
      if (!initShieldPos) initShieldPos = { x: sh.x, y: sh.y };
      else if (Math.hypot(sh.x - initShieldPos.x, sh.y - initShieldPos.y) > 8) drifted = true;
      if (sh.flashT > 0) teleported = true;
      tx = sh.x + sh.w * 0.5; ty = sh.y + sh.h * 0.5;
      const prevFuel = st.fuel;
      game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.08, t, pointer: ptr(tx, ty), cols, foreground: true });
      const nextFuel = game.getState().fuel;
      if (st.event.age >= st.event.warnTtl && st.event.age < st.event.taperAt && nextFuel > prevFuel) healed = true;
      if (st.event.age >= st.event.taperAt && nextFuel < prevFuel - 1.0) drainedInTaper = true;
    } else {
      // Feed meteors periodically so score >= 160 & activeScoring holds at playTime >= 30s
      if (step % 15 === 0 && st.score < 200) {
        st.drops.push({ kind: 'meteor', x: 300, y: 230, vx: 0, vy: 0, r: 6, age: 0, ttl: 4, phase: 0, grazed: false, trail: null });
      }
      const good = st.drops.find((d) => d.kind === 'stardust' || d.kind === 'meteor');
      if (good) { tx = good.x; ty = good.y; }
      game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.08, t, pointer: ptr(tx, ty), cols, foreground: true });
    }
    t += 0.08;
  }
  assert.equal(sawStorm, true, 'should trigger bear-market storm at playTime >= 30s & score >= 160');
  assert.equal(drifted, true, '村委会 shield must drift');
  assert.equal(teleported, true, '村委会 shield must teleport during storm');
  assert.equal(healed, true, 'staying inside 村委会 during peak bear crash must heal fuel');
  assert.equal(drainedInTaper, true, 'staying inside 村委会 during crash taper must drain fuel');
  game.destroy();
});

test('starship scores, unlocks stages, interacts with panel anchors, self-destructs on low fuel, and exits cleanly on interact', () => {
  const ended = [];
  const anchors = {
    shields: [{ x: 200, y: 150, w: 220, h: 120, key: 'card1' }],
    bullNodes: [{ cx: 600, cy: 320, key: 'bull1' }],
    bhNodes: [{ cx: 800, cy: 360, r: 24, key: 'bh1' }],
  };
  const game = createStarshipGame({ getAnchors: () => anchors, onCruiseEnd: (s) => ended.push(s) });
  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

  // Fast-forward dock with idleSec=10 and launch
  for (let i = 0; i < 105; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: i * 0.1, pointer: ptr(400, 300), cols, foreground: true, idleSec: 10 });
  }
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 11, pointer: ptr(420, 300), cols, foreground: true, idleSec: 10 });
  assert.equal(game.getState().mode, 'cruising');

  // Actively chase drops + meteors past 30s & 160 score to upgrade tier & trigger storm
  let t = 11.1;
  let sawStorm = false;
  for (let step = 0; step < 520; step += 1) {
    const st = game.getState();
    if (st.mode !== 'cruising') break;
    let tx = 300, ty = 260;
    if (step % 10 === 0 && st.score < 220) {
      st.drops.push({ kind: 'stardust', x: 300, y: 260, vx: 0, vy: 0, r: 5, age: 0, ttl: 4, phase: 0, grazed: false, trail: null });
    }
    const targetDrop = st.drops.find((d) => d.kind === 'stardust' || d.kind === 'b1_star' || d.kind === 'meteor' || d.kind === 'b3_star' || d.kind === 'bullstar');
    if (st.event && st.event.kind === 'storm' && st.event.age < st.event.taperAt) {
      sawStorm = true;
      const sh = st.event.shields[0];
      tx = sh.x + sh.w * 0.5; ty = sh.y + sh.h * 0.5;
    } else if (targetDrop) {
      tx = targetDrop.x; ty = targetDrop.y;
    }
    if (Math.hypot(tx - 800, ty - 360) < 95) { tx = 260; ty = 260; }
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.08, t, pointer: ptr(tx, ty), cols, foreground: true, idleSec: 10 });
    t += 0.08;
  }
  const mid = game.getState();
  assert.ok(mid.score >= 160, 'active chasing should exceed 160 score, got ' + mid.score);
  assert.ok(mid.tier >= 1, 'should upgrade past Lv.1');
  assert.equal(sawStorm, true, 'active high-score play should trigger Asteroid Storm');

  // Drain fuel completely while parked far from drops -> active self-destruct with reason=self_destruct
  for (let i = 0; i < 280; i += 1) {
    const st = game.getState();
    if (st.mode !== 'cruising') break;
    for (const d of st.drops) { d.x = 1100; d.y = 650; }
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: t + i * 0.1, pointer: ptr(120, 120), cols, foreground: true, idleSec: 10 });
  }
  assert.equal(game.getState().mode, 'normal');
  assert.equal(ended.length, 1);
  assert.equal(ended[0].reason, 'self_destruct');
  assert.ok(ended[0].score >= 160);
  assert.ok(SHIP_TIERS.some((ti) => ti.name === ended[0].tierName));

  // Verify 1-frame onInteract clean exit
  for (let i = 0; i < 105; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 80 + i * 0.1, pointer: ptr(400, 300), cols, foreground: true, idleSec: 10 });
  }
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 91, pointer: ptr(420, 300), cols, foreground: true, idleSec: 10 });
  const d0 = game.getState().drops[0];
  const origRand2 = Math.random;
  Math.random = () => 0.1;
  try {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 91.1, pointer: ptr(d0.x, d0.y), cols, foreground: true, idleSec: 10 });
  } finally {
    Math.random = origRand2;
  }
  assert.ok(game.getState().score >= 6);
  game.onInteract('click');
  assert.equal(game.getState().mode, 'normal');
  assert.equal(ended.length, 2);
  assert.equal(ended[1].reason, 'click');
  game.destroy();
});

test('starship_telemetry: sampling, peak/maxDrawdown, lightning-rod wipeout preservation, resolveRank & weather detection', () => {
  const rec = createRunRecorder();
  rec.reset({ id: 'bull', name: '情绪主升', tag: '主升' });
  // Throttled sampling (<0.5s skipped unless force=true)
  rec.sample(0.2, 10, 98, 1);
  assert.equal(rec.getLive().pointCount, 1, 'non-forced sample <0.5s must not push extra point');
  rec.sample(0.6, 50, 95, 1);
  assert.equal(rec.getLive().pointCount, 2);

  // Peak at 420 under 20x leverage, then lightning-rod wipeout to 0
  rec.sample(2.0, 420, 80, 20, true);
  rec.mark(2.8, 0, 'boom', '20×强平');
  rec.incHit('lev', 1);
  const report = rec.finish({ t: 2.8, score: 0, fuel: 0, maxCombo: 6, tierName: '双翼星舰', reason: 'leverage_wipeout' });

  assert.equal(report.score, 0);
  assert.equal(report.peakScore, 420);
  assert.equal(report.peakAt, 2);
  assert.equal(report.maxDrawdown, 420);
  assert.equal(report.maxDrawdownPct, 100);
  assert.equal(report.troughAt, 2.8);
  assert.equal(report.maxLev, 20);
  assert.equal(report.rank.title, '天台老哥·曾经首富');
  assert.ok(report.points.some((p) => p.s === 420), 'lightning-rod peak must be preserved in points');
  assert.ok(report.points[report.points.length - 1].s === 0, 'final wipeout point must be 0');
  assert.ok(report.markers.some((m) => m.kind === 'boom'));

  // Long run thinning: <=180 points and peak preserved
  const rec2 = createRunRecorder();
  rec2.reset(null);
  for (let i = 1; i <= 260; i += 1) {
    const s = i === 120 ? 999 : (i % 40) * 5;
    rec2.sample(i * 0.5, s, 70, 1);
  }
  const rep2 = rec2.finish({ t: 130.5, score: 120, fuel: 50, reason: 'interact' });
  assert.ok(rep2.points.length <= 180, 'points must be thinned to <=180, got ' + rep2.points.length);
  assert.equal(rep2.peakScore, 999);
  assert.ok(rep2.points.some((p) => p.s === 999), 'peak must survive thinning');

  // resolveRank coverage
  assert.equal(resolveRank({ score: 0, peakScore: 300 }).title, '天台老哥·曾经首富');
  assert.equal(resolveRank({ score: 120, peakScore: 200, reason: 'storm_drain' }).title, '村委会钉子户');
  assert.equal(resolveRank({ score: 80, peakScore: 120, hits: { st: 2 } }).title, '踩雷退市整理期');
  assert.equal(resolveRank({ score: 150, peakScore: 280, reason: 'a_kill' }).title, '追高站岗山顶洞人');
  assert.equal(resolveRank({ score: 320, peakScore: 320, hits: { ditian: 1 } }).title, '地天板战神');
  assert.equal(resolveRank({ score: 100, peakScore: 180, reason: 'blackhole_boom', bhName: '算力' }).title, '黑洞爆仓慈善家');
  assert.equal(resolveRank({ score: 1500, peakScore: 1500 }).title, '银河总龙头');
  assert.equal(resolveRank({ score: 1100, peakScore: 1100 }).title, '机构大主力');
  assert.equal(resolveRank({ score: 750, peakScore: 750 }).title, '一线游资');
  assert.equal(resolveRank({ score: 450, peakScore: 450 }).title, '短线打板客');
  assert.equal(resolveRank({ score: 250, peakScore: 250 }).title, '套牢老股民');
  assert.equal(resolveRank({ score: 100, peakScore: 100 }).title, '追高散户');
  assert.equal(resolveRank({ score: 20, peakScore: 20 }).title, '新韭菜');

  // Weather detection from anchors
  assert.equal(detectWeatherFromAnchors({ bullNodes: [{}, {}, {}], downCount: 1 }).id, 'bull');
  assert.equal(detectWeatherFromAnchors({ bullNodes: [{}], downCount: 4 }).id, 'ebb');
  assert.equal(detectWeatherFromAnchors({ bullNodes: [{}, {}], downCount: 3 }).id, 'ice');
  assert.equal(detectWeatherFromAnchors({ bullNodes: [], downCount: 0 }).id, 'fan');
});

test('shell_cruise_chart: renderEquityChart draws red/green segments, drawdown band, markers with zero throw', () => {
  const fallbackPal = readChartPalette();
  assert.ok(fallbackPal.up && fallbackPal.down && fallbackPal.cyan);

  const ctx = makeMockCanvasCtx();
  const canvas = {
    width: 400,
    height: 176,
    getBoundingClientRect: () => ({ width: 400, height: 176 }),
    getContext: () => ctx,
  };
  const pal = {
    bg: 'var(--bg)', card: 'var(--card)', card2: 'var(--card2)',
    fg: 'var(--fg)', fgStrong: 'var(--fg-strong)', dim: 'var(--dim)',
    line: 'var(--line)', accent: 'var(--accent)', up: 'var(--up)',
    down: 'var(--down)', warn: 'var(--warn)', danger: 'var(--danger)', cyan: 'var(--cyan-300)',
  };
  const report = {
    score: 0,
    peakScore: 420,
    peakAt: 10,
    maxDrawdown: 420,
    maxDrawdownPct: 100,
    troughAt: 14,
    durationSec: 14,
    points: [
      { t: 0, s: 0, f: 100 },
      { t: 5, s: 180, f: 82 },
      { t: 10, s: 420, f: 65 },
      { t: 14, s: 0, f: 0 },
    ],
    markers: [
      { t: 0, s: 0, kind: 'B', label: '建仓' },
      { t: 5, s: 180, kind: 'bull', label: '1板' },
      { t: 9, s: 360, kind: 'lev', label: '20×' },
      { t: 14, s: 0, kind: 'boom', label: '爆仓' },
    ],
  };

  renderEquityChart(canvas, report, pal);
  assert.ok(ctx.strokeStyles.includes(pal.up), 'rising segment must use red (pal.up)');
  assert.ok(ctx.strokeStyles.includes(pal.down), 'falling segment must use green (pal.down)');
  assert.ok(ctx.strokeStyles.includes(pal.warn), 'average line must use pal.warn');
  assert.ok(ctx.strokeStyles.includes(pal.cyan), 'fuel line must use pal.cyan');
  assert.ok(ctx.ops.includes('fillRect'), 'max drawdown band must render fillRect');
  assert.ok(ctx.ops.includes('fillText:↓-100%'), 'drawdown pct must render ↓-100% (not ↓-10000%)');
  assert.ok(ctx.ops.includes('arc'), 'event markers must draw dots');

  // Edge cases: empty report & single-point report must not throw
  assert.doesNotThrow(() => renderEquityChart(canvas, { score: 0, durationSec: 0, points: [], markers: [] }, pal));
  assert.doesNotThrow(() => renderEquityChart(canvas, { score: 40, durationSec: 2, points: [{ t: 1, s: 40, f: 80 }] }, pal));
});

test('multi-tier leverage: 3x/4x slippage score burn, 10x one-shot zero-out with surviveFuel, 20x wipeout & foshan save', () => {
  assert.equal(LEVERAGE_TIERS.length, 4);
  assert.equal(getLeverageTier(3).mult, 3);
  assert.equal(getLeverageTier(10).duration, 5.0);
  assert.equal(getLeverageTier(20).oneShot, false);

  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

  // 1) 3x leverage: multiplies gain by 3x and burns score via slippage (rng=0.5 guarantees B2 meteor win with no DNA)
  withFixedRandom(0.5, () => {
    const game = createStarshipGame();
    game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
    game.getState().drops.length = 0;
    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(400, 300), cols, foreground: true });
    assert.equal(game.getState().score, 36);

    game.getState().drops.push({ kind: 'leverage', mult: 3, x: 400, y: 300, vx: 0, vy: 0, r: 9, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.1, pointer: ptr(400, 300), cols, foreground: true });
    assert.equal(game.getState().leverage.mult, 3);

    // Eating meteor (B2 win=9 at rng=0.5) under 3x awards 9 * 3 = 27
    const sBeforeMeteor = game.getState().score;
    game.getState().drops.push({ kind: 'meteor', x: 400, y: 300, vx: 0, vy: 0, r: 6, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.2, pointer: ptr(400, 300), cols, foreground: true });
    assert.ok(game.getState().score >= sBeforeMeteor + 21, '3x leverage should triple B2 meteor win score');

    // Slippage burns score over 2s
    const sBeforeBurn = game.getState().score;
    for (let i = 0; i < 20; i += 1) {
      game.getState().drops.length = 0;
      game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 1.3 + i * 0.1, pointer: ptr(400, 300), cols, foreground: true });
    }
    assert.ok(game.getState().score < sBeforeBurn - 10, '3x leverage must continuously burn score via slippage');
    game.destroy();
  });

  // 2) 4x leverage: instant 40% spike-cut when Math.random() < 0.10
  withFixedRandom(0.05, () => {
    const game = createStarshipGame();
    game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
    game.getState().drops.length = 0;
    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(400, 300), cols, foreground: true });
    const before4x = game.getState().score;
    game.getState().drops.push({ kind: 'leverage', mult: 4, x: 400, y: 300, vx: 0, vy: 0, r: 9, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.1, pointer: ptr(400, 300), cols, foreground: true });
    assert.ok(game.getState().score <= Math.round(before4x * 0.62), '4x spike-cut should slash ~40% score');
    game.destroy();
  });

  // 3a) 10x instant entry wipeout (rng=0.1 < 0.50) -> score=0, surviveFuel=18, spawns diban_star when peakScore >= 60
  withFixedRandom(0.1, () => {
    const game = createStarshipGame();
    game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
    game.getState().drops.length = 0;
    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 0.9, pointer: ptr(400, 300), cols, foreground: true });
    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 0.95, pointer: ptr(400, 300), cols, foreground: true });
    game.getState().drops.length = 0;
    game.getState().drops.push({ kind: 'leverage', mult: 10, x: 400, y: 300, vx: 0, vy: 0, r: 9, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(400, 300), cols, foreground: true });
    assert.equal(game.getState().mode, 'cruising', '10x instant wipeout leaves surviveFuel window');
    assert.equal(game.getState().score, 0);
    assert.equal(game.getState().leverage, null);
    assert.ok(game.getState().fuel <= 18 && game.getState().fuel > 0);
    // Next tick spawns diban_star because peakScore >= 60 even though score === 0
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.05, pointer: ptr(400, 300), cols, foreground: true });
    assert.ok(game.getState().drops.some((d) => d.kind === 'diban_star'), '10x instant wipeout with peakScore >= 60 must allow diban_star spawn');
    game.destroy();
  });

  // 3b) 10x survive entry (rng=0.9 >= 0.50) -> 5.0s duration -> closes cleanly keeping profits!
  withFixedRandom(0.9, () => {
    const game = createStarshipGame();
    game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
    game.getState().drops.length = 0;
    game.getState().drops.push({ kind: 'leverage', mult: 10, x: 400, y: 300, vx: 0, vy: 0, r: 9, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(400, 300), cols, foreground: true });
    assert.equal(game.getState().leverage.mult, 10);

    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.1, pointer: ptr(400, 300), cols, foreground: true });
    assert.ok(game.getState().score >= 350, '10x bullstar should spike score >= 350');

    for (let i = 0; i < 51; i += 1) {
      game.getState().drops.length = 0;
      game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 1.2 + i * 0.1, pointer: ptr(400, 300), cols, foreground: true });
    }
    assert.equal(game.getState().mode, 'cruising', 'surviving 10x 5.0s window must keep cruising');
    assert.equal(game.getState().leverage, null, '10x leverage should close cleanly after 5.0s');
    assert.ok(game.getState().score > 100, 'surviving 10x must lock in profits (>100), got ' + game.getState().score);
    game.destroy();
  });

  // 4a) 20x instant wipeout (rng=0.1 < 0.65) after peak >= 300 -> leverage_wipeout & 天台老哥·曾经首富
  withFixedRandom(0.9, () => {
    const ended = [];
    const game = createStarshipGame({ onCruiseEnd: (r) => ended.push(r) });
    game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
    game.getState().drops.length = 0;
    // Build peak >= 320 via 10x + bullstar first, then expire 10x
    game.getState().drops.push({ kind: 'leverage', mult: 10, x: 400, y: 300, vx: 0, vy: 0, r: 9, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(400, 300), cols, foreground: true });
    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.1, pointer: ptr(400, 300), cols, foreground: true });
    assert.ok(game.getState().score >= 350);
    // Now force 20x instant wipeout with rng=0.1
    withFixedRandom(0.1, () => {
      game.getState().drops.length = 0;
      game.getState().drops.push({ kind: 'leverage', mult: 20, x: 400, y: 300, vx: 0, vy: 0, r: 9, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
      game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.2, pointer: ptr(400, 300), cols, foreground: true });
    });
    assert.equal(game.getState().mode, 'normal');
    assert.equal(ended.length, 1);
    assert.equal(ended[0].reason, 'leverage_wipeout');
    assert.equal(ended[0].score, 0);
    assert.ok(ended[0].peakScore >= 300);
    assert.equal(ended[0].maxDrawdownPct, 100);
    assert.equal(ended[0].rank.title, '天台老哥·曾经首富');
    game.destroy();
  });

  // 4b) 20x survive entry (rng=0.9 >= 0.65) -> 3.5s duration -> closes cleanly keeping profits!
  withFixedRandom(0.9, () => {
    const game = createStarshipGame();
    game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
    game.getState().drops.length = 0;
    game.getState().drops.push({ kind: 'leverage', mult: 20, x: 400, y: 300, vx: 0, vy: 0, r: 9, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(400, 300), cols, foreground: true });
    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.1, pointer: ptr(400, 300), cols, foreground: true });
    assert.ok(game.getState().score >= 700, '20x bullstar should spike score >= 700');

    for (let i = 0; i < 36; i += 1) {
      game.getState().drops.length = 0;
      game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 1.2 + i * 0.1, pointer: ptr(400, 300), cols, foreground: true });
    }
    assert.equal(game.getState().mode, 'cruising', 'surviving 20x 3.5s window must keep cruising');
    assert.equal(game.getState().leverage, null);
    assert.ok(game.getState().score > 200, 'surviving 20x must lock in profits (>200), got ' + game.getState().score);
    game.destroy();
  });
});

test('consecutive limit-up A-杀: 2+ boards trigger fake seal -> 4 drawdown ticks + nukes -> 25% refund on zero nuke hits', () => {
  withFixedRandom(0.1, () => {
    const game = createStarshipGame();
    const ctx = makeMockCanvasCtx();
    const cols = TEST_COLS;
    const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

    game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
    game.getState().drops.length = 0;

    // Catch 2 bullstars in sequence -> triggers a_kill (prob 0.25, Math.random() = 0.1)
    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(400, 300), cols, foreground: true });
    game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.1, pointer: ptr(400, 300), cols, foreground: true });

    const ev = game.getState().event;
    assert.ok(ev && ev.kind === 'a_kill', '2 consecutive bullstars should trigger a_kill');
    const scoreAtTrigger = game.getState().score;

    let sawFreeze = false, sawNuke = false, minScoreDuringAKill = scoreAtTrigger;
    for (let i = 0; i < 60; i += 1) {
      const st = game.getState();
      if (!st.event) break;
      if (st.event.freezeGains) sawFreeze = true;
      if (st.drops.some((d) => d.kind === 'limitdown_nuke')) sawNuke = true;
      // Dodge all nukes by moving drops away
      for (const d of st.drops) { if (d.kind === 'limitdown_nuke') { d.x = 1100; d.y = 650; } }
      game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 1.2 + i * 0.1, pointer: ptr(200, 300), cols, foreground: true });
      if (game.getState().event) minScoreDuringAKill = Math.min(minScoreDuringAKill, game.getState().score);
    }
    assert.equal(sawFreeze, true, 'A-杀 must freeze gains after fake seal');
    assert.equal(sawNuke, true, 'A-杀 must spawn limitdown_nuke drops');
    assert.ok(minScoreDuringAKill < scoreAtTrigger, 'A-杀 must deduct score across ticks');
    assert.ok(game.getState().score > minScoreDuringAKill, 'dodging all nukes must refund 25% of deducted score');
    game.destroy();
  });
});

test('fake_bull (炸板钓鱼星), diban_star (地天板反杀), tGraze shockwave (擦弹做T), slash (急甩割肉), squeeze_pill (暴力轧空) & seatGates (游资光门)', () => {
  const game = createStarshipGame();
  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

  game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
  game.getState().drops.length = 0;

  // Give initial score >= 100
  game.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.0, pointer: ptr(400, 300), cols, foreground: true });
  game.getState().drops.push({ kind: 'meteor', x: 400, y: 300, vx: 0, vy: 0, r: 6, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.05, pointer: ptr(400, 300), cols, foreground: true });
  game.getState().drops.push({ kind: 'meteor', x: 400, y: 300, vx: 0, vy: 0, r: 6, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.1, pointer: ptr(400, 300), cols, foreground: true });

  // 1) fake_bull: within 75px reveals & lunges, colliding deducts score
  const fake = { kind: 'fake_bull', x: 455, y: 300, vx: 0, vy: 0, r: 7.8, age: 0, ttl: 5, phase: 0, grazed: false, revealed: false, trail: [] };
  game.getState().drops.push(fake);
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.15, pointer: ptr(400, 300), cols, foreground: true });
  assert.equal(fake.revealed, true, 'fake_bull within 75px must reveal as trap');
  const sBeforeFakeHit = game.getState().score;
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.2, pointer: ptr(fake.x, fake.y), cols, foreground: true });
  assert.ok(game.getState().score < sBeforeFakeHit, 'colliding with revealed fake_bull must deduct score');

  // 2) 擦弹做T 5次 -> 清仓冲击波 converts nearby hostiles to stardust
  game.getState().drops.length = 0;
  for (let i = 0; i < 5; i += 1) {
    game.getState().drops.push({ kind: 'limitdown', x: 400 + 34, y: 300, vx: 0, vy: 0, r: 8.5, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  }
  const bystander = { kind: 'limitdown', x: 400 + 95, y: 300, vx: 0, vy: 0, r: 8.5, age: 0, ttl: 5, phase: 0, grazed: false, trail: null };
  game.getState().drops.push(bystander);
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.3, pointer: ptr(400, 300), cols, foreground: true });
  assert.equal(game.getState().tCount, 5, 'grazing 5 hostiles should increment tCount to 5');
  assert.equal(bystander.kind, 'stardust', '5th T-graze shockwave must convert nearby hostile into stardust');
  assert.ok(game.getState().destructFx.some((fx) => fx.wave), 'shockwave destructFx must be emitted');

  // 3) 急甩割肉斩仓 (speed > 1350 px/s) cuts hostile drops within 58px
  game.getState().drops.length = 0;
  game.getState().drops.push({ kind: 'limitdown', x: 600, y: 300, vx: 0, vy: 0, r: 8.5, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  const fuelBeforeSlash = game.getState().fuel;
  // Move 200px in 0.05s = 4000 px/s > 1350
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.4, pointer: ptr(600, 300), cols, foreground: true });
  assert.equal(game.getState().drops.filter((d) => d.kind === 'limitdown').length, 0, 'rapid slash must destroy nearby hostile');
  assert.ok(game.getState().fuel < fuelBeforeSlash - 6, 'slash must consume fuel');

  // 4) 神秘资金暴力轧空 (squeeze_pill): scared limitdowns are eaten for escalating points
  game.getState().drops.length = 0;
  game.getState().drops.push({ kind: 'squeeze_pill', x: 600, y: 300, vx: 0, vy: 0, r: 9, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.5, pointer: ptr(600, 300), cols, foreground: true });
  assert.ok(game.getState().squeezeT >= 4.4, 'squeeze_pill must grant 4.5s squeezeT');

  const sBeforeSqueeze = game.getState().score;
  game.getState().drops.push({ kind: 'limitdown', x: 605, y: 300, vx: 0, vy: 0, r: 8.5, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.55, pointer: ptr(605, 300), cols, foreground: true });
  assert.ok(game.getState().score >= sBeforeSqueeze + BASE_REWARDS.squeezeBase, 'eating scared limitdown under squeeze must award points');

  // 5) 游资席位光门 (seatGates): upgrading to Lv.2 (xp >= 160) spawns 2 gates; flying into one equips perk
  for (let i = 0; i < 12 && !game.getState().seatGates; i += 1) {
    game.getState().drops.push({ kind: 'meteor', x: 605, y: 300, vx: 0, vy: 0, r: 6, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 1.6 + i * 0.05, pointer: ptr(605, 300), cols, foreground: true });
  }
  assert.ok(game.getState().seatGates && game.getState().seatGates.items.length === 2, 'upgrading tier should open 2-choice seatGates');
  const gate0 = game.getState().seatGates.items[0];
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 2.5, pointer: ptr(gate0.x + 10, gate0.y + 10), cols, foreground: true });
  assert.equal(game.getState().seatGates, null, 'flying into gate should close seatGates');
  assert.ok(game.getState().seatPerks.includes(gate0.id), 'seatPerks should record chosen gate id');

  // 6) 地天板濒死反杀 (diban_star): catch restores fuel >= 65, clears nearby hostiles, increments hits.ditian
  game.getState().drops.length = 0;
  // Drain fuel down to <= 18 while keeping score >= 60, preserving diban_star once it spawns
  for (let i = 0; i < 240 && !game.getState().drops.some((d) => d.kind === 'diban_star'); i += 1) {
    const st = game.getState();
    for (let j = st.drops.length - 1; j >= 0; j -= 1) {
      if (st.drops[j].kind !== 'diban_star') st.drops.splice(j, 1);
    }
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 3.0 + i * 0.1, pointer: ptr(300, 300), cols, foreground: true });
  }
  assert.ok(game.getState().fuel <= 18 && game.getState().score >= 60);
  const diban = game.getState().drops.find((d) => d.kind === 'diban_star');
  assert.ok(diban, 'diban_star should spawn automatically when fuel <= 18 & score >= 60');
  const nearHostile = { kind: 'limitdown', x: diban.x + 40, y: diban.y, vx: 0, vy: 0, r: 8.5, age: 0, ttl: 5, phase: 0, grazed: false, trail: null };
  game.getState().drops.push(nearHostile);
  withFixedRandom(0.1, () => {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 18.05, pointer: ptr(diban.x, diban.y), cols, foreground: true });
  });
  assert.ok(game.getState().fuel >= 65, 'catching diban_star (55% win) must restore fuel to >= 65');
  assert.equal(game.getState().drops.includes(nearHostile), false, 'catching diban_star (win) must clear nearby hostiles');
  assert.equal(game.getState().recorder.getLive().hits.ditian, 1);

  game.destroy();

  // 7) 翘板失败 -> 连续跌停闷杀 (45% fail branch: rng=0.9 >= 0.55)
  const failEnded = [];
  const gFail = createStarshipGame({ onCruiseEnd: (r) => failEnded.push(r) });
  gFail.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
  gFail.getState().drops.length = 0;
  for (let k = 0; k < 4; k += 1) {
    gFail.getState().drops.push({ kind: 'bullstar', x: 400, y: 300, vx: 0, vy: 0, r: 8, age: 0, ttl: 5, phase: 0, grazed: false, trail: null });
    withFixedRandom(0.95, () => {
      gFail.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 0.2 + k * 0.05, pointer: ptr(400, 300), cols, foreground: true });
    });
  }
  const scoreBeforeFail = gFail.getState().score;
  assert.ok(scoreBeforeFail >= 120);
  // Drain fuel down to ~15 so diban_star spawns
  for (let i = 0; i < 240 && !gFail.getState().drops.some((d) => d.kind === 'diban_star'); i += 1) {
    const st = gFail.getState();
    for (let j = st.drops.length - 1; j >= 0; j -= 1) if (st.drops[j].kind !== 'diban_star') st.drops.splice(j, 1);
    gFail.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 1.0 + i * 0.1, pointer: ptr(400, 300), cols, foreground: true });
  }
  const failDiban = gFail.getState().drops.find((d) => d.kind === 'diban_star');
  assert.ok(failDiban, 'diban_star must spawn for fail-branch check');
  withFixedRandom(0.9, () => {
    gFail.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 30.0, pointer: ptr(failDiban.x, failDiban.y), cols, foreground: true });
  });
  const stAfterFail = gFail.getState();
  if (stAfterFail.mode === 'cruising') {
    assert.ok(stAfterFail.fuel < 20, 'failed diban must NOT restore fuel');
    assert.ok(stAfterFail.score < scoreBeforeFail, 'failed diban must deduct score');
    assert.ok(stAfterFail.event && stAfterFail.event.chainFail === true, 'failed diban must trigger continuous limit-down chain event');
    assert.ok(stAfterFail.drops.some((d) => d.kind === 'limitdown_nuke'), 'failed diban must spawn limitdown_nuke drops');
  } else {
    assert.equal(failEnded[0].reason, 'diban_fail');
  }
  gFail.destroy();
});

test('edge-grace keeps cruise alive for 2.5s when sliding off screen, ignores onChart during flight, and renders focus veil', () => {
  const game = createStarshipGame();
  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  game.launchNow({ x: 500, y: 350, vw: 1200, vh: 700, cols });

  // Focus veil ramps up past 0.5 during active cruise
  for (let i = 0; i < 10; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: i * 0.05, pointer: { vInside: true, vx: 510, vy: 350, suppress: false, onChart: false }, cols, foreground: true });
  }
  assert.ok(game.getState().veilAlpha > 0.5, 'active cruise must render deep-space focus veil');

  // Grazing over K-line canvas (onChart: true) during flight must NOT exit cruise
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 0.6, pointer: { vInside: true, vx: 520, vy: 350, suppress: false, onChart: true }, cols, foreground: true });
  assert.equal(game.getState().mode, 'cruising');

  // Sliding mouse outside viewport (vInside: false) for 1.8s keeps cruise alive & increments outEdgeT
  for (let i = 0; i < 18; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 0.7 + i * 0.1, pointer: { vInside: false, vx: 520, vy: 705, suppress: false, onChart: false }, cols, foreground: true });
  }
  assert.equal(game.getState().mode, 'cruising', 'brushing screen edge/taskbar must NOT instantly exit');
  assert.ok(game.getState().outEdgeT >= 1.7);

  // Moving back inside resets outEdgeT to 0 seamlessly
  game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 2.6, pointer: { vInside: true, vx: 520, vy: 600, suppress: false, onChart: false }, cols, foreground: true });
  assert.equal(game.getState().mode, 'cruising');
  assert.equal(game.getState().outEdgeT, 0);

  // Staying outside for >= 2.5s exits cleanly and clears veilAlpha
  for (let i = 0; i < 26; i += 1) {
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 2.7 + i * 0.1, pointer: { vInside: false, vx: 520, vy: 705, suppress: false, onChart: false }, cols, foreground: true });
  }
  assert.equal(game.getState().mode, 'normal');
  assert.equal(game.getState().veilAlpha, 0);
  game.destroy();
});

test('starship_config: faster SHIP_TIERS XP (0/95/230/440), STRATEGY_DEFS, STOCK_DNA_POOL, rollStockDna, resolveStrategyTrade & resolveSoloBadge', () => {
  assert.deepEqual(SHIP_TIERS.map((t) => t.xp), [0, 95, 230, 440]);
  assert.deepEqual(Object.keys(STRATEGY_DEFS), ['brick', 'b1', 'b2', 'b3']);
  assert.equal(STRATEGY_DEFS.brick.dropKind, 'stardust');
  assert.equal(STRATEGY_DEFS.b1.dropKind, 'b1_star');
  assert.equal(STRATEGY_DEFS.b2.dropKind, 'meteor');
  assert.equal(STRATEGY_DEFS.b3.dropKind, 'b3_star');

  // STOCK_DNA_POOL includes 大盘逆子 (+5) and 吃人屠夫 (-5)
  const posTags = STOCK_DNA_POOL.positive.map((d) => d.tag);
  const negTags = STOCK_DNA_POOL.negative.map((d) => d.tag);
  assert.ok(posTags.includes('大盘逆子'));
  assert.equal(STOCK_DNA_POOL.positive.find((d) => d.tag === '大盘逆子').delta, 5);
  assert.ok(negTags.includes('吃人屠夫'));
  assert.equal(STOCK_DNA_POOL.negative.find((d) => d.tag === '吃人屠夫').delta, -5);

  // rollStockDna: >= triggerProb returns null; < triggerProb picks positive or negative
  assert.equal(rollStockDna(() => 0.99), null);
  let seqIdx = 0;
  const posSeq = [0.1, 0.1, 0.01];
  const posDna = rollStockDna(() => posSeq[seqIdx++]);
  assert.equal(posDna.tag, '大盘逆子');
  assert.equal(posDna.delta, 5);
  assert.equal(posDna.sign, 1);

  seqIdx = 0;
  const negSeq = [0.1, 0.9, 0.01];
  const negDna = rollStockDna(() => negSeq[seqIdx++]);
  assert.equal(negDna.tag, '吃人屠夫');
  assert.equal(negDna.delta, -5);
  assert.equal(negDna.sign, -1);

  // resolveStrategyTrade: brick now has realistic ~40% win rate, hard-pity at 4, and supports DNA
  const brickLoss = resolveStrategyTrade('brick', 0, () => 0.99);
  assert.equal(brickLoss.won, false);
  assert.ok(brickLoss.delta <= -1);
  assert.equal(brickLoss.nextLossStreak, 1);

  // Hard-pity guarantee: at lossStreak === hardPity, even rng=0.9999 MUST win and reset nextLossStreak=0
  for (const key of ['brick', 'b1', 'b2', 'b3']) {
    const def = STRATEGY_DEFS[key];
    const pityRes = resolveStrategyTrade(key, def.hardPity, () => 0.9999);
    assert.equal(pityRes.won, true, `${key} must guarantee win at hardPity=${def.hardPity}`);
    assert.equal(pityRes.nextLossStreak, 0);
    assert.ok(pityRes.delta >= 1, `${key} win delta must be clamped >= 1`);
  }

  // Win/loss clamping: winning trade with -5 DNA stays >= 1; losing trade with +5 DNA stays <= -1
  let cIdx = 0;
  const b3LossWithPos5 = [0.5, 0.99, 0.0, 0.1, 0.1, 0.01]; // b3 baseP=0.5, won=false, loss=4, dna=+5 -> clamped to -1
  const lossClamped = resolveStrategyTrade('b3', 0, () => b3LossWithPos5[cIdx++]);
  assert.equal(lossClamped.won, false);
  assert.equal(lossClamped.basePts, -4);
  assert.equal(lossClamped.dna.delta, 5);
  assert.equal(lossClamped.delta, -1, 'losing trade with +5 DNA must clamp to <= -1');

  cIdx = 0;
  const b2WinWithNeg5 = [0.01, 0.0, 0.1, 0.9, 0.01]; // b2 won=true, win=7, dna=-5 -> +2 >= 1
  const winClamped = resolveStrategyTrade('b2', 0, () => b2WinWithNeg5[cIdx++]);
  assert.equal(winClamped.won, true);
  assert.ok(winClamped.delta >= 1);

  // Positive mean EV across 400 sampled trades per strategy (using deterministic LCG PRNG)
  let seed = 20261212;
  const lcg = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  for (const key of ['brick', 'b1', 'b2', 'b3']) {
    let streak = 0;
    let sumDelta = 0;
    let wins = 0;
    for (let i = 0; i < 400; i += 1) {
      const r = resolveStrategyTrade(key, streak, lcg);
      streak = r.nextLossStreak;
      sumDelta += r.delta;
      if (r.won) wins += 1;
    }
    const meanEv = sumDelta / 400;
    assert.ok(meanEv > 0, `${key} mean EV over 400 trades must be positive, got ${meanEv.toFixed(2)}`);
    if (key === 'brick') {
      const wr = wins / 400;
      assert.ok(wr >= 0.34 && wr <= 0.52, `brick win rate should be around ~40%, got ${(wr * 100).toFixed(1)}%`);
    }
  }

  // resolveSoloBadge: >= 80% share and >= 6 total trades
  assert.equal(resolveSoloBadge({ brick: { count: 5 }, b1: { count: 0 }, b2: { count: 0 }, b3: { count: 0 } }), '');
  assert.equal(resolveSoloBadge({ brick: { count: 3 }, b1: { count: 3 }, b2: { count: 0 }, b3: { count: 0 } }), '');
  assert.equal(resolveSoloBadge({ brick: { count: 6 }, b1: { count: 1 }, b2: { count: 0 }, b3: { count: 0 } }), '砖针捡钱王');
  assert.equal(resolveSoloBadge({ brick: { count: 1 }, b1: { count: 5 }, b2: { count: 0 }, b3: { count: 0 } }), 'B1潜伏猎手');
  assert.equal(resolveSoloBadge({ brick: { count: 0 }, b1: { count: 0 }, b2: { count: 8 }, b3: { count: 2 } }), 'B2确认狂魔');
  assert.equal(resolveSoloBadge({ brick: { count: 0 }, b1: { count: 1 }, b2: { count: 0 }, b3: { count: 5 } }), 'B3博弈赌圣');
});

test('starship_telemetry: recordStrategy populates strategyStats, soloBadge & dnaSummary in finish()', () => {
  const rec = createRunRecorder();
  rec.reset({ id: 'bull', name: '情绪主升', tag: '主升' });
  rec.recordStrategy('b1', true, 28, { tag: '大盘逆子', delta: 5, sign: 1 });
  rec.recordStrategy('b1', true, 26, { tag: '大盘逆子', delta: 5, sign: 1 });
  rec.recordStrategy('b1', false, -7, { tag: '吃人屠夫', delta: -5, sign: -1 });
  rec.recordStrategy('b1', true, 24, null);
  rec.recordStrategy('b1', true, 30, { tag: '硬核抗揍', delta: 4, sign: 1 });
  rec.recordStrategy('brick', true, 4, null);

  const live = rec.getLive();
  assert.equal(live.strategyStats.b1.count, 5);
  assert.equal(live.strategyStats.b1.wins, 4);
  assert.equal(live.strategyStats.b1.net, 101);
  assert.equal(live.strategyStats.brick.count, 1);

  const report = rec.finish({ t: 25, score: 105, fuel: 80, tierName: '双翼星舰', reason: 'interact' });
  assert.equal(report.strategyStats.b1.count, 5);
  assert.equal(report.strategyStats.b1.wins, 4);
  assert.equal(report.strategyStats.b1.net, 101);
  assert.equal(report.soloBadge, 'B1潜伏猎手');
  assert.equal(report.dnaSummary, '大盘逆子 ×2 · 避雷吃人屠夫');
});

test('starship: catching all 4 strategies updates totalTrades, refills fuel on B1 stop-loss, upgrades tier smoothly & populates strategyStats', () => {
  const ended = [];
  const game = createStarshipGame({ onCruiseEnd: (r) => ended.push(r) });
  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

  game.launchNow({ x: 400, y: 300, vw: 1200, vh: 700, cols });
  game.getState().drops.length = 0;

  // Drain fuel down below 70 first so we can verify fuel refill on B1 stop-loss
  for (let i = 0; i < 130; i += 1) {
    game.getState().drops.length = 0;
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: 1.0 + i * 0.1, pointer: ptr(400, 300), cols, foreground: true });
  }
  const fuelBeforeB1Loss = game.getState().fuel;
  assert.ok(fuelBeforeB1Loss < 70, 'fuel should drain below 70 before B1 stop-loss test');

  // Force B1 stop-loss (rng=0.95 > baseWinRate 0.28) -> must STILL increment totalTrades, refill fuel, and grant loss XP
  withFixedRandom(0.95, () => {
    game.getState().drops.length = 0;
    game.getState().drops.push({ kind: 'b1_star', x: 400, y: 300, vx: 0, vy: 0, r: 10.5, age: 0, ttl: 7, phase: 0, grazed: false, trail: null });
    game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 12.0, pointer: ptr(400, 300), cols, foreground: true });
  });
  const afterB1Loss = game.getState();
  assert.equal(afterB1Loss.totalTrades, 1);
  assert.ok(afterB1Loss.fuel > fuelBeforeB1Loss + 10, 'B1 stop-loss must refill fuel (+13)');
  assert.equal(afterB1Loss.xp, STRATEGY_DEFS.b1.xpLoss);
  assert.equal(afterB1Loss.strategyLossStreaks.b1, 1);

  // Catch all 4 strategies with winning rng=0.1 -> updates totalTrades, strategyStats, and upgrades tier smoothly past Lv.2 (xp >= 95)
  withFixedRandom(0.1, () => {
    const seq = ['stardust', 'b1_star', 'meteor', 'b3_star', 'b1_star', 'b3_star'];
    for (let i = 0; i < seq.length; i += 1) {
      game.getState().drops.length = 0;
      game.getState().drops.push({ kind: seq[i], x: 400, y: 300, vx: 0, vy: 0, r: 10.5, age: 0, ttl: 7, phase: 0, grazed: false, trail: null });
      game.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.05, t: 8.2 + i * 0.1, pointer: ptr(400, 300), cols, foreground: true });
    }
  });
  const mid = game.getState();
  assert.equal(mid.totalTrades, 7);
  assert.ok(mid.xp >= SHIP_TIERS[1].xp, 'XP should exceed Lv.2 threshold (95)');
  assert.ok(mid.tier >= 1, 'ship should smoothly upgrade to Lv.2+');

  game.onInteract('click');
  assert.equal(ended.length, 1);
  const ss = ended[0].strategyStats;
  assert.equal(ss.brick.count, 1);
  assert.equal(ss.b1.count, 3);
  assert.equal(ss.b2.count, 1);
  assert.equal(ss.b3.count, 2);
  game.destroy();
});

test('starship_draw & starship_hud: renders 4 strategy drops cleanly and lightweight drawPopups skips strokeText for !major while rendering p.sub', () => {
  const ctx = makeMockCanvasCtx();
  // 1) stardust (brick/needle): zero text
  drawDrop(ctx, { kind: 'stardust', x: 100, y: 100, r: 5, phase: 0 }, 1.0, TEST_COLS);
  assert.ok(ctx.ops.includes('fillRect'), 'stardust brick/needle should draw fillRect');
  assert.equal(ctx.ops.some((op) => op.startsWith('fillText:')), false, 'stardust must render zero text');

  // 2) b1_star
  ctx.ops.length = 0;
  drawDrop(ctx, { kind: 'b1_star', x: 150, y: 120, r: 10.5, phase: 0.5 }, 1.2, TEST_COLS);
  assert.ok(ctx.ops.includes('fillText:B1'), 'b1_star must render B1 label');

  // 3) meteor (B2 arrowhead)
  ctx.ops.length = 0;
  drawDrop(ctx, { kind: 'meteor', x: 200, y: 140, vx: 180, vy: 120, r: 6, phase: 0, trail: [{ x: 180, y: 120 }, { x: 200, y: 140 }] }, 1.3, TEST_COLS);
  assert.ok(ctx.ops.includes('fillText:B2'), 'meteor must render B2 label');

  // 4) b3_star (blind box crystal)
  ctx.ops.length = 0;
  drawDrop(ctx, { kind: 'b3_star', x: 250, y: 160, r: 10.5, phase: 1.0 }, 1.4, TEST_COLS);
  assert.ok(ctx.ops.includes('fillText:B3'), 'b3_star must render B3 label');

  // 5) drawPopups: !major skips strokeText and renders p.sub; major uses strokeText
  ctx.ops.length = 0;
  drawPopups(ctx, [
    { x: 100, y: 100, text: 'B2 +9', col: TEST_COLS.cyan, age: 0.1, ttl: 0.9, major: false, sub: '大盘逆子 +5', subCol: TEST_COLS.warn },
  ], TEST_COLS);
  assert.ok(ctx.ops.includes('fillText:B2 +9'));
  assert.ok(ctx.ops.includes('fillText:大盘逆子 +5'), 'drawPopups must render p.sub DNA sub-line');
  assert.equal(ctx.ops.some((op) => op.startsWith('strokeText:')), false, 'non-major popup must skip strokeText');

  ctx.ops.length = 0;
  drawPopups(ctx, [
    { x: 100, y: 100, text: 'B1 +30', col: TEST_COLS.up, age: 0.1, ttl: 1.15, major: true, sub: '硬核抗揍 +4', subCol: TEST_COLS.warn },
  ], TEST_COLS);
  assert.ok(ctx.ops.includes('strokeText:B1 +30'), 'major popup must render strokeText');
  assert.ok(ctx.ops.includes('fillText:B1 +30'));
  assert.ok(ctx.ops.includes('fillText:硬核抗揍 +4'));
  assert.equal(ctx.ops.includes('strokeText:硬核抗揍 +4'), false, 'DNA sub-line must not use strokeText');
});

test('shell_cruise_chart: renders b1_win, b3_win, and dna markers cleanly', () => {
  const ctx = makeMockCanvasCtx();
  const canvas = {
    width: 400,
    height: 176,
    getBoundingClientRect: () => ({ width: 400, height: 176 }),
    getContext: () => ctx,
  };
  const pal = {
    bg: 'var(--bg)', card: 'var(--card)', card2: 'var(--card2)',
    fg: 'var(--fg)', fgStrong: 'var(--fg-strong)', dim: 'var(--dim)',
    line: 'var(--line)', accent: 'var(--accent)', up: 'var(--up)',
    down: 'var(--down)', warn: 'var(--warn)', danger: 'var(--danger)', cyan: 'var(--cyan-300)',
  };
  const report = {
    score: 180,
    peakScore: 180,
    peakAt: 20,
    maxDrawdown: 0,
    maxDrawdownPct: 0,
    durationSec: 20,
    points: [
      { t: 0, s: 0, f: 100 },
      { t: 6, s: 60, f: 90 },
      { t: 13, s: 120, f: 85 },
      { t: 20, s: 180, f: 80 },
    ],
    markers: [
      { t: 6, s: 60, kind: 'b1_win', label: '' },
      { t: 13, s: 120, kind: 'b3_win', label: '' },
      { t: 19, s: 175, kind: 'dna', label: '' },
    ],
  };
  renderEquityChart(canvas, report, pal);
  assert.ok(ctx.ops.includes('fillText:B1大肉'), 'b1_win marker should fall back to B1大肉 tag');
  assert.ok(ctx.ops.includes('fillText:B3盲盒'), 'b3_win marker should fall back to B3盲盒 tag');
  assert.ok(ctx.ops.includes('fillText:基因'), 'dna marker should fall back to 基因 tag');
});

test('velocity-driven fuel engine: 🐊潜伏 drains slowly (~4.5/s) while 🔥猛冲 drains >3x faster', () => {
  assert.equal(resolveDriveStance(0).mode, 'lurk');
  assert.equal(resolveDriveStance(0).rate, 4.5);
  assert.equal(resolveDriveStance(200).mode, 'cruise');
  assert.equal(resolveDriveStance(600).mode, 'rush');
  assert.ok(resolveDriveStance(800).rate >= 20);

  const ctx = makeMockCanvasCtx();
  const cols = TEST_COLS;
  const ptr = (vx, vy) => ({ vInside: true, vx, vy, suppress: false, onChart: false });

  // Scenario A: Crocodile lurk (standing still for 3s after grace)
  const gLurk = createStarshipGame();
  gLurk.launchNow({ x: 500, y: 350, vw: 1200, vh: 700, cols });
  for (let i = 0; i < 42; i += 1) {
    gLurk.getState().drops.length = 0;
    gLurk.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: i * 0.1, pointer: ptr(500, 350), cols, foreground: true });
  }
  const lurkFuel = gLurk.getState().fuel;
  assert.equal(gLurk.getState().driveStance.mode, 'lurk');
  gLurk.destroy();

  // Scenario B: Active rush (fast zig-zag movement ~750 px/s for 3s after grace)
  const gRush = createStarshipGame();
  gRush.launchNow({ x: 500, y: 350, vw: 1200, vh: 700, cols });
  for (let i = 0; i < 42; i += 1) {
    gRush.getState().drops.length = 0;
    const x = 500 + (i % 2 === 0 ? 75 : -75);
    gRush.updateAndRender({ ctx, vw: 1200, vh: 700, dt: 0.1, t: i * 0.1, pointer: ptr(x, 350), cols, foreground: true });
  }
  const rushFuel = gRush.getState().fuel;
  assert.equal(gRush.getState().driveStance.mode, 'rush');
  assert.ok((100 - rushFuel) > (100 - lurkFuel) * 3, `rush drain (${(100 - rushFuel).toFixed(1)}) must be >3x lurk drain (${(100 - lurkFuel).toFixed(1)})`);
  gRush.destroy();
});
