// app/plugins/agent_arena/frontend/ghost_pill.js · 极简静默收纳横幅（与全站悬浮陪伴小玩偶打通）
import { esc } from '../../../web/shared/format.js';

const LS_GHOST_KEY = 'v2.agent_arena.ghost';

export function readGhostPref() {
  try {
    return typeof localStorage !== 'undefined' && localStorage.getItem(LS_GHOST_KEY) === '1';
  } catch {
    return false;
  }
}

export function writeGhostPref(on) {
  try {
    if (typeof localStorage !== 'undefined') localStorage.setItem(LS_GHOST_KEY, on ? '1' : '0');
  } catch {}
}

export function renderGhostView(state) {
  const seat = state?.seat;
  const mood = state?.mood || { emoji: '🎯', label: '冷静蹲草', state: 'CALM' };
  const name = seat ? `${seat.name}` : '伙伴管理台';
  return `
    <div class="aa-ghost-banner">
      <span>${esc(mood.emoji)} <strong>${esc(name)}</strong> 已切换为全站悬浮陪伴小玩偶模式，可随意拖拽贴边栖息，绝不打扰严肃看盘。</span>
      <div class="aa-form-row">
        <button type="button" class="aa-btn mini" data-aa-act="wake-companion">🐾 召唤小玩偶</button>
        <button type="button" class="aa-btn primary mini" data-aa-act="toggle-ghost">展开管理台</button>
      </div>
    </div>
  `;
}
