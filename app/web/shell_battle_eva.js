// 搜索彩蛋「battle」EVA 风格紧急警示与中央启航弹窗（纯 DOM + token 样式，零裸色、零高危 API）

const WARN_BADGES = [
  ['▲ WARNING', 'is-b1 is-red'], ['⚠ EMERGENCY', 'is-b2 is-amber'], ['▲ 危険 · DANGER', 'is-b3 is-red'],
  ['⚠ 紧急出击', 'is-b4 is-amber'], ['▲ ALERT LV.MAX', 'is-b5 is-red'], ['⚠ 警戒発令', 'is-b6 is-amber'],
];
const CORNERS = [
  ['is-tl', 'MAGI-01 // APPROVED'], ['is-tr', 'ALERT // CONDITION RED'],
  ['is-bl', 'SYNC RATIO // 400.0%'], ['is-br', 'CODE // STARSHIP-01'],
];
const TAPE_TEXT = '▲ EMERGENCY // CONDITION RED // PATTERN BLUE DETECTED // 非常事態宣言 // BATTLE PROTOCOL ▲   ';

export const isBattleQuery = (raw) => String(raw || '').trim().toLowerCase() === 'battle';

function mk(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

export function createEvaBattleOverlay({ onLaunch, onDismiss } = {}) {
  let root = null, launchBtn = null;

  function fireLaunch(cx, cy) {
    hide();
    if (typeof onLaunch !== 'function') return;
    const x = Number.isFinite(cx) ? cx : (typeof window !== 'undefined' ? window.innerWidth * 0.5 : 640);
    const y = Number.isFinite(cy) ? cy : (typeof window !== 'undefined' ? window.innerHeight * 0.5 : 360);
    const go = () => onLaunch({ x, y });
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(go); else go();
  }

  function build() {
    const el = mk('div', 'eva-overlay');
    el.id = 'eva-battle-overlay';
    el.setAttribute('data-un', '1'); el.setAttribute('role', 'dialog'); el.setAttribute('aria-label', '星河紧急启航警戒');
    el.append(mk('div', 'eva-vignette'));
    for (const pos of ['is-top', 'is-bot']) {
      const tape = mk('div', 'eva-tape ' + pos);
      tape.append(mk('div', 'eva-tape-track', TAPE_TEXT.repeat(4)));
      el.append(tape);
    }
    for (const [cls, text] of CORNERS) el.append(mk('div', 'eva-corner ' + cls, text));

    const stage = mk('div', 'eva-stage'), ring = mk('div', 'eva-warn-ring'), core = mk('div', 'eva-core');
    for (const [text, cls] of WARN_BADGES) ring.append(mk('span', 'eva-badge ' + cls, text));
    core.append(
      mk('div', 'eva-core-hd', '⚠ EMERGENCY // BATTLE PROTOCOL'),
      mk('div', 'eva-core-title', '星河作战 · 紧急启航'),
      mk('div', 'eva-core-sub', 'PATTERN BLUE CONFIRMED · 舰桥全员就位'),
    );

    const btn = Object.assign(mk('button', 'eva-launch-btn'), { type: 'button' });
    btn.append(mk('span', 'eva-launch-main', '🚀 启航 · LAUNCH'), mk('span', 'eva-launch-hint', '点击出击或按 Enter · 启动星河巡航'));
    btn.addEventListener('click', (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      const r = btn.getBoundingClientRect();
      fireLaunch(r.left + r.width * 0.5, r.top + r.height * 0.5);
    });
    launchBtn = btn;

    const cancel = Object.assign(mk('button', 'eva-cancel-btn', '✕ 解除警戒 (ESC)'), { type: 'button' });
    cancel.addEventListener('click', (ev) => { ev.preventDefault(); ev.stopPropagation(); hide(); onDismiss?.(); });
    core.append(btn, cancel);
    stage.append(ring, core);
    el.append(stage);
    return el;
  }

  function show() {
    if (typeof document === 'undefined' || !document.body) return;
    if (!root) root = build();
    if (!root.parentNode) document.body.append(root);
    root.classList.add('is-open');
  }
  function hide() { if (root) { root.classList.remove('is-open'); root.remove(); } }
  const isOpen = () => !!root?.parentNode;

  function triggerLaunch() {
    let x = typeof window !== 'undefined' ? window.innerWidth * 0.5 : 640;
    let y = typeof window !== 'undefined' ? window.innerHeight * 0.5 : 360;
    if (launchBtn && isOpen()) {
      const r = launchBtn.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) { x = r.left + r.width * 0.5; y = r.top + r.height * 0.5; }
    }
    fireLaunch(x, y);
  }

  return { show, hide, isOpen, triggerLaunch, destroy: () => { hide(); root = launchBtn = null; } };
}
