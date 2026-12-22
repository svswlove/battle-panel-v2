// app/plugins/agent_arena/frontend/companion_clash.js · 战绩驱动微饰品 SVG（皇冠/创可贴/哈欠/闪光）与多宠分歧互呛短句条（零裸色值）
import { esc } from '../../../web/shared/format.js';
import { themeColorClass } from './pixel_avatar.js?v=0.9.2';

export const MOOD_KEYS = Object.freeze(['sparkle', 'crown', 'bandage', 'yawn', 'neutral']);

export function renderMoodAccessorySvg(moodObj) {
  const m = String(moodObj?.mood || moodObj || 'neutral').toLowerCase();
  if (m === 'crown') {
    return '<svg class="aa-cp-mood is-crown" viewBox="0 0 18 14" aria-hidden="true"><path d="M2 11.5L1 3.5l4.2 3.2L9 1.5l3.8 5.2L17 3.5l-1 8H2z"/></svg>';
  }
  if (m === 'bandage') {
    return '<svg class="aa-cp-mood is-bandage" viewBox="0 0 18 10" aria-hidden="true"><rect x="1" y="2" width="16" height="6" rx="2.5"/><path class="aa-cp-band-mid" d="M6.5 2h5v6h-5z"/><circle class="aa-cp-band-dot" cx="8.2" cy="4.2" r=".7"/><circle class="aa-cp-band-dot" cx="9.8" cy="5.8" r=".7"/></svg>';
  }
  if (m === 'yawn') {
    return '<svg class="aa-cp-mood is-yawn" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 10.5c1.5-2.6 4.1-3.5 6.8-3.5 1.1 0 2.1.2 3 .6"/><circle cx="11.5" cy="4.2" r="1.4"/></svg>';
  }
  if (m === 'sparkle') {
    return '<svg class="aa-cp-mood is-sparkle" viewBox="0 0 18 18" aria-hidden="true"><path d="M9 1l1.8 5.2L16 8l-5.2 1.8L9 15l-1.8-5.2L2 8l5.2-1.8z"/></svg>';
  }
  return '';
}

function renderClashSideItemHtml(s, activeAgentId = '', isSolo = false) {
  const st = String(s.stance || '').toLowerCase();
  const isBull = st === 'bullish';
  const isCautious = st === 'cautious';
  const isAct = Boolean(activeAgentId && s.agent_id === activeAgentId);
  const toneCls = isBull ? 'is-up' : (isCautious ? 'is-warn' : 'is-dim');
  const icon = isBull ? '▲' : (isCautious ? '◎' : '•');
  const soloCls = isSolo ? ' is-solo' : '';
  return `<div class="aa-cp-clash-btn ${themeColorClass(s.theme_color)} ${toneCls}${isAct ? ' is-active' : ''}${soloCls}" data-cp-clash-agent="${esc(s.agent_id)}" title="${esc(s.name)}：${esc(s.bubble || s.stance_label)}"><span class="aa-cp-clash-nm">${esc(s.name)}</span><span class="aa-cp-clash-txt">${icon} ${esc(s.bubble || s.stance_label)}</span></div>`;
}

export function renderClashStripHtml(clash, activeAgentId = '') {
  if (!clash?.has_clash || !Array.isArray(clash.sides) || clash.sides.length < 2) return '';
  const items = clash.sides.slice(0, 2).map((s) => renderClashSideItemHtml(s, activeAgentId, false))
    .join('<span class="aa-cp-clash-vs" aria-hidden="true">VS</span>');
  return `<div class="aa-cp-clash" role="group" aria-label="${esc(clash.headline || '多宠观点分歧')}">${items}</div>`;
}

export function renderClashSideBubbleHtml(clash, activeAgentId = '', isPrimary = false) {
  if (!clash?.has_clash || !Array.isArray(clash.sides) || clash.sides.length < 2) return '';
  const pool = Array.isArray(clash.all_sides) && clash.all_sides.length ? clash.all_sides : clash.sides;
  const mine = activeAgentId ? pool.find((s) => s && s.agent_id === activeAgentId) : null;
  if (mine) {
    return `<div class="aa-cp-clash is-solo" role="status" aria-label="${esc(mine.name)}：${esc(mine.bubble || mine.stance_label)}">${renderClashSideItemHtml(mine, activeAgentId, true)}</div>`;
  }
  return '';
}

export function renderScoreSignalBubbleHtml(sig, tcCls = '') {
  if (!sig || sig.isReplay || sig.blindMode || !sig.code || !sig.text) return '';
  const tone = sig.toneCls === 'is-bad' ? 'is-bad' : 'is-warn';
  const asofShort = /^\d{4}-\d{2}-\d{2}$/.test(String(sig.asof || '')) ? String(sig.asof).slice(5) : String(sig.asof || '');
  return `<div class="aa-cp-bubble aa-cp-sig-bub ${tone} ${tcCls}" role="status"><div class="aa-cp-bub-hd"><span>${esc(sig.icon || '⚡')}</span><span>${esc(sig.kind_label || '信号分歧')}</span><span class="aa-cp-sig-code">${esc(sig.name || sig.code)}</span>${asofShort ? `<span class="aa-cp-sig-asof">${esc(asofShort)}</span>` : ''}<button type="button" class="aa-cp-bub-x" data-cp-act="dismiss-score-signal" aria-label="关闭信号提示">✕</button></div><div class="aa-cp-sig-txt">${esc(sig.text)}</div><div class="aa-cp-sig-ft"><button type="button" class="aa-cp-btn is-mini" data-cp-act="ask-score-signal" title="携带评分与排雷标签发给当前绑定的看盘会话">问她解读</button></div></div>`;
}

export const COMPANION_MOOD_CSS = `
@keyframes aaCpCrownSway{0%,100%{transform:translateX(-50%) rotate(-5deg)}50%{transform:translateX(-50%) rotate(5deg) translateY(-1px)}}
@keyframes aaCpSparklePop{0%,100%{opacity:.75;transform:scale(.88) rotate(0deg)}50%{opacity:1;transform:scale(1.18) rotate(18deg)}}
@keyframes aaCpYawnFloat{0%,100%{opacity:.55;transform:translateY(0)}50%{opacity:.95;transform:translateY(-2.5px)}}
.aa-cp-mood{position:absolute;pointer-events:none;z-index:2}
.aa-cp-mood.is-crown{left:50%;top:-7px;width:19px;height:14px;fill:var(--warn);stroke:var(--warn-on);stroke-width:1;transform:translateX(-50%);animation:aaCpCrownSway 2600ms var(--ease-standard) infinite}
.aa-cp-mood.is-bandage{left:8px;top:16px;width:16px;height:9px;fill:var(--card2);stroke:var(--up);stroke-width:1;transform:rotate(-16deg)}
.aa-cp-mood.is-bandage .aa-cp-band-mid{fill:var(--up-bg);stroke:none}
.aa-cp-mood.is-bandage .aa-cp-band-dot{fill:var(--up);stroke:none}
.aa-cp-mood.is-yawn{left:6px;top:0;width:15px;height:15px;fill:none;stroke:var(--dim);stroke-width:1.4;stroke-linecap:round;animation:aaCpYawnFloat 3200ms var(--ease-standard) infinite}
.aa-cp-mood.is-sparkle{left:2px;top:-3px;width:17px;height:17px;fill:var(--up);stroke:var(--warn);stroke-width:.8;animation:aaCpSparklePop 1400ms var(--ease-out) infinite}
.aa-cp-clash{display:flex;align-items:center;gap:5px;flex-wrap:nowrap;max-width:100%}
.aa-cp-clash-vs{font-size:0.62rem;font-weight:700;color:var(--dim);flex:0 0 auto}
.aa-cp-clash-btn{flex:1 1 0;min-width:0;display:flex;flex-direction:column;align-items:flex-start;gap:1px;padding:4px 7px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--fg);font-family:inherit;cursor:default}
.aa-cp-clash-btn.is-up{border-color:color-mix(in srgb,var(--up) 45%,var(--line));background:var(--up-bg);color:var(--up-ink)}
.aa-cp-clash-btn.is-warn{border-color:color-mix(in srgb,var(--warn) 45%,var(--line));background:var(--warn-bg);color:var(--warn-ink)}
.aa-cp-clash-btn.is-dim{border-color:var(--line-soft);background:var(--card2);color:var(--dim)}
.aa-cp-clash-btn.is-active{box-shadow:var(--focus-ring)}
.aa-cp-clash-nm{font-size:0.62rem;font-weight:700;line-height:1.1;opacity:.88;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.aa-cp-clash-txt{font-size:0.66rem;font-weight:600;line-height:1.2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.aa-cp-clash-strip{position:absolute;bottom:calc(100% + 10px);right:0;width:max-content;max-width:276px;padding:5px 6px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop),var(--card-hairline);z-index:186}
.aa-cp-clash-strip.is-solo{max-width:196px}
.aa-cp-clash.is-solo{display:flex}
.aa-cp-clash-btn.is-solo{flex:0 1 auto;max-width:184px}
.aa-cp-layer.is-pop-right .aa-cp-clash-strip{right:auto;left:0}
.aa-cp-layer.is-pop-below .aa-cp-clash-strip{bottom:auto;top:calc(100% + 10px)}
.aa-cp-sig-bub.is-warn{border-color:color-mix(in srgb,var(--warn) 58%,var(--line))}
.aa-cp-sig-bub.is-bad{border-color:color-mix(in srgb,var(--up) 58%,var(--line))}
.aa-cp-sig-code{font-family:var(--font-mono);font-size:0.65rem;font-weight:700;color:var(--fg-strong)}
.aa-cp-sig-asof{font-size:0.62rem;color:var(--dim)}
.aa-cp-sig-txt{font-size:0.71rem;font-weight:600;color:var(--fg-strong);line-height:1.35}
.aa-cp-sig-ft{display:flex;justify-content:flex-end;margin-top:1px}
html[data-userfx="off"] .aa-cp-mood,html[data-userfx="off"] .aa-cp-doll,html[data-userfx="off"] .aa-cp-stage,html[data-userfx="off"] .aa-cp-acc,html[data-userfx="off"] .aa-cp-dot,html[data-userfx="off"] .aa-feed-ghost{animation:none!important;transition:none!important}
@media (prefers-reduced-motion: reduce){.aa-cp-mood,.aa-cp-doll,.aa-cp-stage,.aa-cp-acc,.aa-cp-dot,.aa-feed-ghost{animation:none!important;transition:none!important}}
`;
