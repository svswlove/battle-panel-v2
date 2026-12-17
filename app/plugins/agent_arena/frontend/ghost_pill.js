// app/plugins/agent_arena/frontend/ghost_pill.js · 28px 极简静默幽灵胶囊（页内切换，unmount 零残留）
import { esc } from '/web/shared/format.js';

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
  const unread = Number(state?.unread_wake_count || 0);
  const name = seat ? `${seat.name}` : '竞技场';
  const dotCls = unread > 0 ? 'is-up' : (seat?.status === 'PENDING_CHECKIN' ? 'is-warn' : '');
  return `
    <div class="aa-ghost-banner">
      <span>👻 Agent 竞技场已进入「静默隐身态」，不打扰严肃看盘。点击右下角 28px 幽灵胶囊可随时展开。</span>
      <button type="button" class="aa-btn primary mini" data-aa-act="toggle-ghost">展开观战台</button>
    </div>
    <button type="button" class="aa-ghost-pill" data-aa-act="toggle-ghost" title="点击展开 Agent 竞技场观战台" aria-label="展开 Agent 竞技场">
      <span class="aa-ghost-dot ${dotCls}" aria-hidden="true"></span>
      <span>${esc(mood.emoji)} ${esc(name)}</span>
      ${unread > 0 ? `<span class="aa-ghost-badge">${unread}</span>` : ''}
    </button>
  `;
}
