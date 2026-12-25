// panel-v2 · 滑动激活指示器离线行为单测（首次挂载零动画、A→B→C 中断重定向、ResizeObserver 瞬移校准、双通道降级、跨 Host Keep-Alive 接力）
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

assert.equal(typeof globalThis.document, 'undefined', '纯 Node import 前不得污染全局 document');
import {
  bindSlidingTrack,
  createSlidingIndicatorObserver,
  isSlidingMotionReduced,
} from '../../web/v2_sliding_indicator.js';

const HERE = dirname(fileURLToPath(import.meta.url));

function loadJsdom() {
  const req = createRequire(import.meta.url);
  try { return req('jsdom'); } catch { /* walk up */ }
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

function makeEnv({ reducedMotion = false, userfx = 'mid' } = {}) {
  const { JSDOM } = loadJsdom();
  const dom = new JSDOM(
    `<!doctype html><html data-userfx="${userfx}"><head></head><body><aside id="rail"><button class="rail-btn" id="r1"></button></aside><div id="root"></div></body></html>`,
    { url: 'http://127.0.0.1:8810/v2/', pretendToBeVisual: true },
  );
  const { window } = dom;
  let reduced = reducedMotion;
  window.matchMedia = (q) => ({
    matches: q.includes('prefers-reduced-motion') ? reduced : false,
    media: q,
    addEventListener() {},
    removeEventListener() {},
  });

  const roMap = new Map();
  class MockResizeObserver {
    constructor(cb) { this._cb = cb; this._els = new Set(); }
    observe(el) {
      this._els.add(el);
      if (!roMap.has(el)) roMap.set(el, new Set());
      roMap.get(el).add(this);
    }
    disconnect() {
      for (const el of this._els) roMap.get(el)?.delete(this);
      this._els.clear();
    }
  }

  let pseudoMatrix = null;
  const origGetCS = window.getComputedStyle.bind(window);
  const getCS = (el, pseudo) => {
    if (pseudo === '::before' && pseudoMatrix && el === pseudoMatrix.el) {
      return { transform: pseudoMatrix.value };
    }
    return origGetCS(el, pseudo);
  };
  window.getComputedStyle = getCS;

  const prevGlobals = {
    ResizeObserver: globalThis.ResizeObserver,
    MutationObserver: globalThis.MutationObserver,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    cancelAnimationFrame: globalThis.cancelAnimationFrame,
  };
  let rafCalls = 0;
  Object.assign(globalThis, {
    ResizeObserver: MockResizeObserver,
    MutationObserver: window.MutationObserver,
    requestAnimationFrame: (fn) => { rafCalls += 1; return setTimeout(() => fn(Date.now()), 0); },
    cancelAnimationFrame: (id) => clearTimeout(id),
  });

  return {
    dom,
    window,
    document: window.document,
    getRafCalls: () => rafCalls,
    setReduced(v) { reduced = !!v; },
    setPseudoMatrix(el, value) { pseudoMatrix = el ? { el, value } : null; },
    triggerResize(el) {
      for (const obs of roMap.get(el) || []) obs._cb([{ target: el }]);
    },
    roCount: (el) => (roMap.get(el)?.size || 0),
    cleanup() {
      Object.assign(globalThis, prevGlobals);
      dom.window.close();
    },
  };
}

function mockLayout(track, trackBox, btnBoxes) {
  track.getBoundingClientRect = () => ({
    left: trackBox.left ?? 0,
    top: trackBox.top ?? 0,
    width: trackBox.w,
    height: trackBox.h,
    right: (trackBox.left ?? 0) + trackBox.w,
    bottom: (trackBox.top ?? 0) + trackBox.h,
  });
  const btns = [...track.querySelectorAll('button')];
  btns.forEach((btn, i) => {
    const b = btnBoxes[i] || { x: 0, y: 0, w: 0, h: 0 };
    btn.getBoundingClientRect = () => ({
      left: (trackBox.left ?? 0) + b.x,
      top: (trackBox.top ?? 0) + b.y,
      width: b.w,
      height: b.h,
      right: (trackBox.left ?? 0) + b.x + b.w,
      bottom: (trackBox.top ?? 0) + b.y + b.h,
    });
  });
}

const flushMicrotasks = () => new Promise((r) => setTimeout(r, 5));

test('1. firstPaint 首次挂载不播放动画，点击切换才启用 FLIP transform 过渡并在 transitionend 后归位', async () => {
  const env = makeEnv();
  try {
    const { document, window } = env;
    const track = document.createElement('div');
    track.setAttribute('data-pv-glide', 'pill');
    track.innerHTML = [
      '<button type="button" class="sel-modebtn on" data-mode="stock">规则选股</button>',
      '<button type="button" class="sel-modebtn" data-mode="pc">完美图海选</button>',
      '<button type="button" class="sel-modebtn" data-mode="etf">ETF</button>',
    ].join('');
    document.getElementById('root').append(track);
    mockLayout(track, { w: 220, h: 28 }, [
      { x: 2, y: 2, w: 72, h: 24 },
      { x: 76, y: 2, w: 86, h: 24 },
      { x: 164, y: 2, w: 48, h: 24 },
    ]);

    const ctl = bindSlidingTrack(track, { document, window });
    assert.equal(track.getAttribute('data-pv-glide-ready'), '1');
    assert.equal(track.getAttribute('data-pv-glide-anim'), null, '首次挂载严禁带 data-pv-glide-anim');
    assert.equal(track.style.getPropertyValue('--pv-gx'), '2px');
    assert.equal(track.style.getPropertyValue('--pv-gw'), '72px');
    assert.equal(track.style.getPropertyValue('--pv-gsx'), '1');

    // 首次 ResizeObserver 回调但尺寸未变时，不得干扰后续切换动画
    const [b0, b1] = track.querySelectorAll('button');
    b0.classList.remove('on');
    b1.classList.add('on');
    await flushMicrotasks();

    assert.equal(track.getAttribute('data-pv-glide-anim'), '1', '用户切换 Tab 应开启 transform 过渡');
    assert.equal(track.style.getPropertyValue('--pv-gx'), '76px');
    assert.equal(track.style.getPropertyValue('--pv-gw'), '86px');
    assert.equal(track.style.getPropertyValue('--pv-gsx'), '1');

    // 浏览器初始同尺寸 ResizeObserver 回调不得掐断进行中的动画
    env.triggerResize(track);
    assert.equal(track.getAttribute('data-pv-glide-anim'), '1', '同尺寸 ResizeObserver 不得误杀过渡');

    // transitionend 后自动卸除 data-pv-glide-anim 回到静态休眠态
    track.dispatchEvent(new window.Event('transitionend'));
    assert.equal(track.getAttribute('data-pv-glide-anim'), null);
    ctl.destroy();
  } finally {
    env.cleanup();
  }
});

test('2. 快速连点 A → B → C 半途重定向，且窗口/400px AI 抽屉缩放与隐藏按钮自动瞬时校准零漂移', async () => {
  const env = makeEnv();
  try {
    const { document, window } = env;
    const track = document.createElement('div');
    track.setAttribute('data-pv-glide', 'pill');
    track.innerHTML = [
      '<button type="button" class="val-tab on" data-val-tab="pool">成长低估池</button>',
      '<button type="button" class="val-tab" data-val-tab="industry">行业估值走廊</button>',
      '<button type="button" class="val-tab" data-val-tab="revision">预期修正雷达</button>',
    ].join('');
    document.getElementById('root').append(track);
    mockLayout(track, { w: 280, h: 28 }, [
      { x: 2, y: 2, w: 80, h: 24 },
      { x: 85, y: 2, w: 94, h: 24 },
      { x: 182, y: 2, w: 94, h: 24 },
    ]);

    const ctl = bindSlidingTrack(track, { document, window });
    const [bA, bB, bC] = track.querySelectorAll('button');

    // A -> B
    bA.classList.remove('on');
    bB.classList.add('on');
    await flushMicrotasks();
    assert.equal(track.getAttribute('data-pv-glide-anim'), '1');

    // 模拟滑块正飞在 A->B 半途 (x=46, scaleX=0.92) 时连点 C
    env.setPseudoMatrix(track, 'matrix(0.92, 0, 0, 1, 46, 2)');
    const liveMid = ctl.snapshotLive();
    assert.equal(Math.round(liveMid.x), 46);
    assert.ok(Math.abs(liveMid.w - 94 * 0.92) < 0.01);

    bB.classList.remove('on');
    bC.classList.add('on');
    await flushMicrotasks();
    env.setPseudoMatrix(null, null);

    assert.equal(track.getAttribute('data-pv-glide-anim'), '1', 'A->B->C 半途中断后必须平滑重定向至 C');
    // 浏览器对旧过渡 T1 异步补发的陈旧 transitioncancel 不得误杀新过渡 T2
    track.dispatchEvent(new window.Event('transitioncancel'));
    assert.equal(track.getAttribute('data-pv-glide-anim'), '1', '陈旧 transitioncancel 不得掐断新过渡');
    assert.equal(track.style.getPropertyValue('--pv-gx'), '182px');
    assert.equal(track.style.getPropertyValue('--pv-gw'), '94px');

    // 打开 400px AI 抽屉导致轨道宽度压缩重排：ResizeObserver 必须立即清除过渡并瞬移校准
    mockLayout(track, { w: 236, h: 28 }, [
      { x: 2, y: 2, w: 68, h: 24 },
      { x: 72, y: 2, w: 80, h: 24 },
      { x: 154, y: 2, w: 80, h: 24 },
    ]);
    env.triggerResize(track);
    assert.equal(track.getAttribute('data-pv-glide-anim'), null, 'ResizeObserver 重测严禁播放漂移动画');
    assert.equal(track.style.getPropertyValue('--pv-gx'), '154px');
    assert.equal(track.style.getPropertyValue('--pv-gw'), '80px');

    // 隐藏左侧某个兄弟按钮导致当前激活按钮左移（激活项未变）：自动瞬移校准不误播动画
    bB.hidden = true;
    mockLayout(track, { w: 154, h: 28 }, [
      { x: 2, y: 2, w: 68, h: 24 },
      { x: 0, y: 0, w: 0, h: 0 },
      { x: 72, y: 2, w: 80, h: 24 },
    ]);
    await flushMicrotasks();
    assert.equal(track.getAttribute('data-pv-glide-anim'), null, '同激活按钮因兄弟显隐发生位移应瞬时校准');
    assert.equal(track.style.getPropertyValue('--pv-gx'), '72px');

    ctl.destroy();
    assert.equal(env.roCount(track), 0, 'destroy() 必须彻底断开 ResizeObserver');
  } finally {
    env.cleanup();
  }
});

test('3. 双降级通道（data-userfx="off" 与 prefers-reduced-motion: reduce）零动画瞬移', async () => {
  const env = makeEnv({ userfx: 'off' });
  try {
    const { document, window } = env;
    assert.equal(isSlidingMotionReduced(document, window), true);
    const track = document.createElement('div');
    track.setAttribute('data-pv-glide', 'pill');
    track.innerHTML = [
      '<button type="button" class="rv-vpill active" data-rvview="paper">复盘正文</button>',
      '<button type="button" class="rv-vpill" data-rvview="six">板块六格</button>',
    ].join('');
    document.getElementById('root').append(track);
    mockLayout(track, { w: 176, h: 30 }, [
      { x: 3, y: 3, w: 82, h: 24 },
      { x: 89, y: 3, w: 82, h: 24 },
    ]);

    const ctl = bindSlidingTrack(track, { document, window });
    const [b0, b1] = track.querySelectorAll('button');
    b0.classList.remove('active');
    b1.classList.add('active');
    await flushMicrotasks();
    assert.equal(track.getAttribute('data-pv-glide-anim'), null, 'userfx="off" 下严禁开启过渡');
    assert.equal(track.style.getPropertyValue('--pv-gx'), '89px');

    // 恢复 userfx="mid" 但开启系统 prefers-reduced-motion: reduce
    document.documentElement.setAttribute('data-userfx', 'mid');
    env.setReduced(true);
    assert.equal(isSlidingMotionReduced(document, window), true);
    b1.classList.remove('active');
    b0.classList.add('active');
    await flushMicrotasks();
    assert.equal(track.getAttribute('data-pv-glide-anim'), null, 'prefers-reduced-motion: reduce 下严禁开启过渡');
    assert.equal(track.style.getPropertyValue('--pv-gx'), '3px');

    ctl.destroy();
  } finally {
    env.cleanup();
  }
});

test('4. 壳层 .shell-subtabs-track 跨 Keep-Alive Host 接力丝滑过渡，切侧栏 .rail-btn 重置为首次零动画，卸载自动清理', async () => {
  const env = makeEnv();
  try {
    const { document, window } = env;
    const root = document.getElementById('root');
    const obs = createSlidingIndicatorObserver(document.body, { document, window });

    const mkSubTrack = (activeKey) => {
      const host = document.createElement('div');
      host.className = 'card-host';
      const tr = document.createElement('div');
      tr.className = 'shell-subtabs-track has-ink is-docked';
      tr.setAttribute('data-shell-subtab-track', '1');
      tr.innerHTML = [
        `<button type="button" class="shell-subtab${activeKey === 'daxiao::daxiao.main' ? ' is-active' : ''}" data-subtab-key="daxiao::daxiao.main">大霄观测台</button>`,
        `<button type="button" class="shell-subtab${activeKey === 'valuation::valuation.main' ? ' is-active' : ''}" data-subtab-key="valuation::valuation.main">PEG成长</button>`,
      ].join('');
      host.append(tr);
      mockLayout(tr, { w: 172, h: 30 }, [
        { x: 2, y: 2, w: 88, h: 24 },
        { x: 92, y: 2, w: 76, h: 24 },
      ]);
      return { host, tr };
    };

    // 首次进入大霄观测台：零动画到位
    const a = mkSubTrack('daxiao::daxiao.main');
    root.append(a.host);
    await flushMicrotasks();
    assert.equal(a.tr.getAttribute('data-pv-glide-ready'), '1');
    assert.equal(a.tr.getAttribute('data-pv-glide-anim'), null, '首次挂载壳层二级胶囊不得动画');
    assert.equal(a.tr.style.getPropertyValue('--pv-gx'), '2px');

    // 点击切到同组「PEG成长」（先经临时 is-dock-hold 占位，再停靠正式 card-host）：正式轨道仍须接力滑移
    a.tr.querySelectorAll('button')[1].dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    a.host.hidden = true;
    mockLayout(a.tr, { w: 0, h: 0 }, [{ x: 0, y: 0, w: 0, h: 0 }, { x: 0, y: 0, w: 0, h: 0 }]);
    env.triggerResize(a.tr);

    const holdBar = document.createElement('nav');
    holdBar.className = 'shell-subtabs is-dock-hold';
    const hold = mkSubTrack('valuation::valuation.main');
    holdBar.append(hold.tr);
    root.append(holdBar);
    await flushMicrotasks();
    assert.equal(hold.tr.getAttribute('data-pv-glide-anim'), '1', '临时 hold 轨道应立即起滑');

    // 正式页面渲染完成，卸载 hold 轨道并挂载正式停靠轨道
    holdBar.textContent = '';
    const b = mkSubTrack('valuation::valuation.main');
    root.append(b.host);
    await flushMicrotasks();
    assert.equal(b.tr.getAttribute('data-pv-glide-anim'), '1', '正式停靠轨道必须从 hold 轨道平滑接棒继续滑移');
    assert.equal(b.tr.style.getPropertyValue('--pv-gx'), '92px');
    assert.equal(b.tr.style.getPropertyValue('--pv-gw'), '76px');
    b.tr.dispatchEvent(new window.Event('transitionend'));

    // Keep-Alive 恢复已缓存的旧轨道 a.tr（零 DOM 重建，仅 unhide + ResizeObserver 唤醒）：同样必须接力滑移
    b.tr.querySelectorAll('button')[0].dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    b.host.hidden = true;
    a.host.hidden = false;
    mockLayout(a.tr, { w: 172, h: 30 }, [
      { x: 2, y: 2, w: 88, h: 24 },
      { x: 92, y: 2, w: 76, h: 24 },
    ]);
    env.triggerResize(a.tr);
    assert.equal(a.tr.getAttribute('data-pv-glide-anim'), '1', 'Keep-Alive 复用旧轨道由 ResizeObserver 唤醒时必须接力滑移');
    assert.equal(a.tr.style.getPropertyValue('--pv-gx'), '2px');

    // 隐藏零宽轨道（如 daxiao 非激活 pane display:none）绝不触发 60Hz rAF 自旋
    const hiddenPaneTrack = document.createElement('div');
    hiddenPaneTrack.setAttribute('data-pv-glide', 'pill');
    hiddenPaneTrack.innerHTML = '<button type="button" class="on" data-pv="list">列表</button><button type="button" data-pv="cards">卡片</button>';
    mockLayout(hiddenPaneTrack, { w: 0, h: 0 }, [{ x: 0, y: 0, w: 0, h: 0 }, { x: 0, y: 0, w: 0, h: 0 }]);
    const rafBefore = env.getRafCalls();
    root.append(hiddenPaneTrack);
    await new Promise((r) => setTimeout(r, 35));
    assert.equal(env.getRafCalls(), rafBefore, '隐藏零宽轨道严禁排入 rAF 死循环');
    hiddenPaneTrack.remove();
    holdBar.remove();

    // 点击左侧栏 .rail-btn 切组后再进入新的复合组：重置为 firstPaint 零动画，且旧节点移除后自动释放实例
    document.getElementById('r1').dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    a.host.remove();
    b.host.remove();
    await flushMicrotasks();
    assert.equal(obs.size(), 0, '移除节点后观察器实例数应自动归零防泄漏');

    const c = mkSubTrack('daxiao::daxiao.main');
    root.append(c.host);
    await flushMicrotasks();
    assert.equal(c.tr.getAttribute('data-pv-glide-anim'), null, '从侧栏重新切入复合组时首次渲染不得动画');

    obs.destroy();
  } finally {
    env.cleanup();
  }
});
