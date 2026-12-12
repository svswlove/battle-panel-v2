// 搜索彩蛋「battle」EVA 风格紧急警示与中央启航弹窗（纯 DOM + token 样式，零裸色、零高危 API）

const WARN_BADGES = [
  { text: '▲ WARNING', cls: 'is-b1 is-red' },
  { text: '⚠ EMERGENCY', cls: 'is-b2 is-amber' },
  { text: '▲ 危険 · DANGER', cls: 'is-b3 is-red' },
  { text: '⚠ 紧急出击', cls: 'is-b4 is-amber' },
  { text: '▲ ALERT LV.MAX', cls: 'is-b5 is-red' },
  { text: '⚠ 警戒発令', cls: 'is-b6 is-amber' },
];

const CORNERS = [
  { cls: 'is-tl', text: 'MAGI-01 // APPROVED' },
  { cls: 'is-tr', text: 'ALERT // CONDITION RED' },
  { cls: 'is-bl', text: 'SYNC RATIO // 400.0%' },
  { cls: 'is-br', text: 'CODE // STARSHIP-01' },
];

const TAPE_TEXT = '▲ EMERGENCY // CONDITION RED // PATTERN BLUE DETECTED // 非常事態宣言 // BATTLE PROTOCOL ▲   ';

export function isBattleQuery(raw) {
  return String(raw || '').trim().toLowerCase() === 'battle';
}

function mk(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

export function createEvaBattleOverlay({ onLaunch, onDismiss } = {}) {
  let root = null;
  let launchBtn = null;

  function build() {
    const el = mk('div', 'eva-overlay');
    el.id = 'eva-battle-overlay';
    el.setAttribute('data-un', '1');
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-label', '星河紧急启航警戒');

    el.append(mk('div', 'eva-vignette'));

    for (const pos of ['is-top', 'is-bot']) {
      const tape = mk('div', 'eva-tape ' + pos);
      const track = mk('div', 'eva-tape-track', TAPE_TEXT.repeat(4));
      tape.append(track);
      el.append(tape);
    }

    for (const c of CORNERS) {
      el.append(mk('div', 'eva-corner ' + c.cls, c.text));
    }

    const stage = mk('div', 'eva-stage');
    const ring = mk('div', 'eva-warn-ring');
    for (const b of WARN_BADGES) {
      ring.append(mk('span', 'eva-badge ' + b.cls, b.text));
    }
    stage.append(ring);

    const core = mk('div', 'eva-core');
    core.append(mk('div', 'eva-core-hd', '⚠ EMERGENCY // BATTLE PROTOCOL'));
    core.append(mk('div', 'eva-core-title', '星河作战 · 紧急启航'));
    core.append(mk('div', 'eva-core-sub', 'PATTERN BLUE CONFIRMED · 舰桥全员就位'));

    const btn = mk('button', 'eva-launch-btn');
    btn.type = 'button';
    btn.append(mk('span', 'eva-launch-main', '🚀 启航 · LAUNCH'));
    btn.append(mk('span', 'eva-launch-hint', '点击出击或按 Enter · 启动星河巡航'));
    btn.addEventListener('click', function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      const r = btn.getBoundingClientRect();
      fireLaunch(r.left + r.width * 0.5, r.top + r.height * 0.5);
    });
    launchBtn = btn;
    core.append(btn);

    const cancel = mk('button', 'eva-cancel-btn', '✕ 解除警戒 (ESC)');
    cancel.type = 'button';
    cancel.addEventListener('click', function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      hide();
      if (typeof onDismiss === 'function') onDismiss();
    });
    core.append(cancel);

    stage.append(core);
    el.append(stage);
    return el;
  }

  function fireLaunch(cx, cy) {
    hide();
    if (typeof onLaunch !== 'function') return;
    const x = Number.isFinite(cx) ? cx : (typeof window !== 'undefined' ? window.innerWidth * 0.5 : 640);
    const y = Number.isFinite(cy) ? cy : (typeof window !== 'undefined' ? window.innerHeight * 0.5 : 360);
    const go = function () { onLaunch({ x, y }); };
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(go);
    else go();
  }

  function show() {
    if (typeof document === 'undefined' || !document.body) return;
    if (!root) root = build();
    if (!root.parentNode) document.body.append(root);
    root.classList.add('is-open');
  }

  function hide() {
    if (!root) return;
    root.classList.remove('is-open');
    if (root.parentNode) root.remove();
  }

  function isOpen() {
    return !!(root && root.parentNode);
  }

  function triggerLaunch() {
    let x = typeof window !== 'undefined' ? window.innerWidth * 0.5 : 640;
    let y = typeof window !== 'undefined' ? window.innerHeight * 0.5 : 360;
    if (launchBtn && isOpen()) {
      const r = launchBtn.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) { x = r.left + r.width * 0.5; y = r.top + r.height * 0.5; }
    }
    fireLaunch(x, y);
  }

  function destroy() {
    hide();
    root = null;
    launchBtn = null;
  }

  return { show, hide, isOpen, triggerLaunch, destroy };
}
