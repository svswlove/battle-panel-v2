// app/plugins/agent_arena/frontend/companion_frames.js · S4.5 沉浸式双态优雅卡片（左键轻盈对话陪伴 × 右键专注看盘陪看，零换装杂讯、零缺字方框、零闪烁原位更新）
import { esc, fmtNum } from '../../../web/shared/format.js';
import { extractAvatarRows, renderPixelAvatarSvg, themeColorClass } from './pixel_avatar.js?v=0.9.2';
import {
  CHIBI_SKIN_ORDER,
  CHIBI_SKINS,
  pickChibiVoiceLine,
  renderChibiSpriteStack,
  renderPetAvatarImg,
  resolveChibiSkinId,
} from './companion_sprites.js?v=0.9.2';

import { COMPANION_MOOD_CSS, renderClashSideBubbleHtml, renderClashStripHtml, renderMoodAccessorySvg, renderScoreSignalBubbleHtml } from './companion_clash.js?v=0.9.2';
import { COMPANION_REPLY_CARD_CSS, derivePinnedAskCard, formatReplyCardBodyHtml, renderPinnedAskCardHtml } from './companion_reply_card.js?v=0.9.2';
import { COMPANION_HINTS_CSS, renderHintToastHtml, renderShortcutCardHtml } from './companion_hints.js?v=0.9.2';
import { COMPANION_SOCIAL_CSS, renderSocialBubbleHtml } from './companion_social.js?v=0.9.2';
export { CHIBI_SKIN_ORDER, CHIBI_SKINS, pickChibiVoiceLine, resolveChibiSkinId, renderClashSideBubbleHtml, renderClashStripHtml, renderMoodAccessorySvg, renderScoreSignalBubbleHtml, derivePinnedAskCard, formatReplyCardBodyHtml, renderPinnedAskCardHtml, renderHintToastHtml, renderShortcutCardHtml, renderSocialBubbleHtml };
export const COMPANION_STYLE_ID = 'aa-companion-css';
export const COMPANION_LAYER_ID = 'aa-companion-layer';
export const COMPANION_STATES = Object.freeze([
  'SESSION_LOST', 'THINKING', 'ALERT_ACTION', 'POSITION_GUARD', 'SNIPER_WATCH', 'SLEEPING',
]);

export const POSE_META = Object.freeze({
  SESSION_LOST: { state: 'SESSION_LOST', emoji: '⚠️', label: '会话待接续', badgeCls: 'is-warn' },
  THINKING: { state: 'THINKING', emoji: '🧠', label: '思考看盘中', badgeCls: 'is-accent' },
  ALERT_ACTION: { state: 'ALERT_ACTION', emoji: '⚡', label: '异动刚出手', badgeCls: 'is-up' },
  POSITION_GUARD: { state: 'POSITION_GUARD', emoji: '🛡️', label: '持仓盯防中', badgeCls: 'is-down' },
  SNIPER_WATCH: { state: 'SNIPER_WATCH', emoji: '🔭', label: '盘中蹲草中', badgeCls: 'is-online' },
  SLEEPING: { state: 'SLEEPING', emoji: '💤', label: '酣睡小憩中', badgeCls: 'is-dim' },
});

const ICO_PAT = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13.6s-5.2-3.3-5.2-7A3.1 3.1 0 0 1 8 4.3a3.1 3.1 0 0 1 5.2 2.3c0 3.7-5.2 7-5.2 7z"/></svg>';
const ICO_HOP = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 12.5h10M5.2 9.5C6 6 8.2 4.2 11.8 4.2M9.4 2.5l2.6 1.7-2.2 2.2"/></svg>';
const ICO_MOON = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M11.8 10.6A5.2 5.2 0 0 1 5.4 4.2a5.3 5.3 0 1 0 6.4 6.4z"/></svg>';
const ICO_SUN = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="2.8"/><path d="M8 2v1.6M8 12.4V14M2 8h1.6M12.4 8H14M3.8 3.8l1.1 1.1M11.1 11.1l1.1 1.1M12.2 3.8l-1.1 1.1M4.9 11.1l-1.1 1.1"/></svg>';
const ICO_FOLD = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M12.5 3v10M4.5 5l3.5 3-3.5 3"/></svg>';
const ICO_ARENA = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M6.5 3.5H3.8A1.3 1.3 0 0 0 2.5 4.8v7.4a1.3 1.3 0 0 0 1.3 1.3h7.4a1.3 1.3 0 0 0 1.3-1.3V9.5M9.5 2.5h4v4M13.2 2.8L7.5 8.5"/></svg>';
const ICO_EYE = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M1.8 8s2.3-4.2 6.2-4.2S14.2 8 14.2 8s-2.3 4.2-6.2 4.2S1.8 8 1.8 8z"/><circle cx="8" cy="8" r="1.9"/></svg>';
const ICO_SHIELD = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.2l4.8 1.8v3.7c0 3.1-2 5.3-4.8 6.3-2.8-1-4.8-3.2-4.8-6.3V4L8 2.2z"/></svg>';
const ICO_KBD = '<svg class="aa-cp-ico" viewBox="0 0 16 16" aria-hidden="true"><rect x="1.8" y="3.5" width="12.4" height="9" rx="1.6"/><path d="M4.3 6.5h1M7.3 6.5h1.4M10.7 6.5h1M4.3 9.5h7.4"/></svg>';

export function deriveCompanionPose(snapshot, localHints = {}) {
  const seat = snapshot?.seat || null, comp = snapshot?.companion || {};
  const bsState = String(seat?.bound_session?.state || seat?.session_binding?.state || comp?.session_binding?.state || '').toUpperCase();
  if (bsState === 'LOST' || comp.pose_state === 'SESSION_LOST') return { ...POSE_META.SESSION_LOST, submode: 'lost' };
  if (localHints.awaitingAsk || comp.is_streaming === true || comp.pose_state === 'THINKING') {
    const sub = comp.is_streaming ? 'streaming' : (localHints.awaitingAsk ? 'ask_pending' : (comp.pose_submode || 'tool_scan'));
    return { ...POSE_META.THINKING, submode: sub };
  }
  if (localHints.alertActive || comp.pose_state === 'ALERT_ACTION') return { ...POSE_META.ALERT_ACTION, submode: comp.pose_submode || 'wake_hit' };
  if (localHints.forceNap) return { ...POSE_META.SLEEPING, submode: 'manual_nap' };
  const near1r = Array.isArray(comp?.guard_summary?.near_1r) ? comp.guard_summary.near_1r : [];
  const retPct = Number(comp?.guard_summary?.return_pct || 0);
  if (seat?.status !== 'PAUSED' && (comp.pose_state === 'POSITION_GUARD' || near1r.length > 0 || retPct >= 2.0)) {
    return { ...POSE_META.POSITION_GUARD, submode: near1r.length > 0 ? 'near_1r' : 'profit_proud' };
  }
  const apRem = Number(comp?.ap?.remaining ?? seat?.ap?.remaining ?? 8);
  const rulesCnt = Number(comp?.sniper_summary?.total_enabled_rules ?? comp?.sniper_summary?.active_count ?? 0);
  if (seat?.status === 'ONLINE' && apRem > 0 && (rulesCnt > 0 && !comp.off_hours)) {
    return { ...POSE_META.SNIPER_WATCH, submode: 'watching' };
  }
  if (localHints.awakeBoost && seat?.status !== 'PAUSED') {
    return { state: 'SNIPER_WATCH', emoji: '✨', label: '醒来陪看中', badgeCls: 'is-online', submode: 'awake_roam' };
  }
  const sleepSub = seat?.status === 'PAUSED' ? 'paused' : (apRem <= 0 ? 'ap_zero' : 'off_hours');
  return { ...POSE_META.SLEEPING, submode: sleepSub };
}

function replaceRowChars(line, fn) {
  let out = '';
  for (let i = 0; i < 16; i += 1) out += fn(line[i], i);
  return out;
}

export function transformAvatarPoseRows(avatarOrRows, poseFrame = 'idle') {
  const base = extractAvatarRows(avatarOrRows);
  if (poseFrame === 'idle') return base;
  if (poseFrame === 'blink') return base.map((line, y) => (y < 4 || y > 8 || !line.includes('W')) ? line : replaceRowChars(line, (ch) => (ch === 'W' ? 'K' : ch)));
  if (poseFrame === 'happy') return base.map((line, y) => (y === 5 && line.includes('W') ? replaceRowChars(line, (ch) => (ch === 'W' ? 'K' : ch)) : (y === 6 && line.includes('W') ? replaceRowChars(line, (ch) => (ch === 'W' ? 'L' : ch)) : line)));
  if (poseFrame === 'dizzy') return base.map((line, y) => (y === 5 && line.includes('W') ? replaceRowChars(line, (ch, x) => (ch === 'W' ? (x < 8 ? 'A' : 'W') : ch)) : (y === 6 && line.includes('W') ? replaceRowChars(line, (ch, x) => (ch === 'W' ? (x < 8 ? 'W' : 'A') : ch)) : line)));
  if (poseFrame === 'grabbed') {
    const lifted = ['................', ...base.slice(0, 14)], tail = base[14] || '................';
    lifted.push(replaceRowChars(tail, (ch, x) => ((x === 3 || x === 12) && ch === '.' ? 'K' : ch)));
    return lifted;
  }
  if (poseFrame === 'sleeping') return ['................', '................', ...transformAvatarPoseRows(base, 'blink').slice(0, 14)];
  return base;
}

export function renderAccessorySvg(poseState, submode = '') {
  if (poseState === 'SESSION_LOST') return '<svg class="aa-cp-acc is-wrench" viewBox="0 0 16 16" aria-hidden="true"><path d="M10.5 2a3.5 3.5 0 0 0-3.2 4.9L2.4 11.8a1.4 1.4 0 0 0 2 2l4.9-4.9A3.5 3.5 0 0 0 14 5.5l-2.2 2.2-1.5-1.5L12.5 4A3.4 3.4 0 0 0 10.5 2z"/></svg>';
  if (poseState === 'THINKING') return '<svg class="aa-cp-acc is-report" viewBox="0 0 16 16" aria-hidden="true"><circle class="aa-cp-ant" cx="12.5" cy="2.5" r="1.8"/><rect x="2" y="5" width="11" height="9" rx="1.5"/><path class="aa-cp-lines" d="M4.5 8h6M4.5 10.5h4.2"/></svg>';
  if (poseState === 'ALERT_ACTION') return '<svg class="aa-cp-acc is-bolt" viewBox="0 0 16 16" aria-hidden="true"><path d="M9.5 1L3 9h4.2L6.2 15 13 6.8H8.6z"/></svg>';
  if (poseState === 'POSITION_GUARD') {
    if (submode === 'near_1r') return '<svg class="aa-cp-acc is-helmet" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2a6 6 0 0 0-6 6v3h12V8a6 6 0 0 0-6-6zm-3 6h6v1.6H5z"/></svg>';
    return '<svg class="aa-cp-acc is-proud" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1.5l1.9 4 4.4.6-3.2 3.1.8 4.3L8 11.4l-3.9 2.1.8-4.3-3.2-3.1 4.4-.6z"/></svg>';
  }
  if (poseState === 'SNIPER_WATCH') return '<svg class="aa-cp-acc is-scope" viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="6" width="8.5" height="4" rx="1"/><rect x="9.5" y="5" width="5" height="6" rx="1"/><circle cx="12.5" cy="8" r="1.4" class="aa-cp-lens"/></svg>';
  return '<svg class="aa-cp-acc is-zz" viewBox="0 0 16 16" aria-hidden="true"><path d="M2 10h4l-4 4h4M8 3h6l-6 6h6"/></svg>';
}

export const COMPANION_CSS = `
.aa-cp-layer{--aa-cp-tilt:0deg;--aa-gaze-x:0px;--aa-gaze-y:0px;--aa-face:1;position:fixed;left:0;top:0;z-index:185;pointer-events:none;user-select:none;font-family:var(--font-ui);color:var(--fg);touch-action:none}
.aa-cp-layer[hidden],[data-aa-spectate="1"] .aa-cp-layer,[data-aa-disabled="1"] .aa-cp-layer,[data-aa-disabled="1"] .aa-ghost-pill,[data-aa-disabled="1"] #rail [data-card-key^="agent_arena::"],[data-aa-disabled="1"] .klv2-arena-btn,[data-aa-disabled="1"] .klv2-arena-tip{display:none}
.aa-cp-anchor{position:relative;pointer-events:auto;display:inline-flex;align-items:flex-end;justify-content:center}
.aa-cp-bub-slot,.aa-cp-menu-slot,.aa-cp-doll-slot,.aa-cp-pat-slot{display:contents}
@keyframes aaCpBreathe{0%,100%{transform:translateY(0) scaleY(1)}50%{transform:translateY(1.5px) scaleY(.975)}}
@keyframes aaCpWalkBob{0%,100%{transform:translateY(0) rotate(-2deg)}50%{transform:translateY(-3.5px) rotate(2deg)}}
@keyframes aaCpSitSway{0%,100%{transform:translateY(0) rotate(-1.5deg)}50%{transform:translateY(.8px) rotate(1.8deg)}}
@keyframes aaCpBlinkOv{0%,91%,100%{opacity:0}92.5%,96.5%{opacity:1}}
@keyframes aaCpCycleBase{0%,49.9%{opacity:1}50%,100%{opacity:0}}
@keyframes aaCpCycleAlt{0%,49.9%{opacity:0}50%,100%{opacity:1}}
@keyframes aaCpStruggle{0%,100%{transform:rotate(calc(var(--aa-cp-tilt,0deg) - 6deg)) scale(1.04)}50%{transform:rotate(calc(var(--aa-cp-tilt,0deg) + 6deg)) scale(1.04)}}
@keyframes aaCpDizzy{0%,100%{transform:rotate(-4deg)}50%{transform:rotate(4deg)}}
@keyframes aaCpProud{0%,100%{transform:translateY(0) rotate(-2.5deg)}50%{transform:translateY(-2.5px) rotate(3deg)}}
@keyframes aaCpZzFloat{0%{opacity:.35;transform:translate(0,2px) scale(.86)}50%{opacity:1;transform:translate(3px,-4px) scale(1.05)}100%{opacity:.2;transform:translate(5px,-8px) scale(.9)}}
@keyframes aaCpPulseDot{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.42;transform:scale(1.32)}}
@keyframes aaCpBounce{0%{transform:translateY(0) scale(1)}30%{transform:translateY(-12px) scale(1.07)}62%{transform:translateY(2px) scale(.95)}100%{transform:translateY(0) scale(1)}}
@keyframes aaCpLand{0%{transform:scale(1.15,.85) translateY(3px)}52%{transform:scale(.95,1.05) translateY(-2px)}100%{transform:scale(1) translateY(0)}}
@keyframes aaCpPopIn{from{opacity:.82;transform:translateY(4px) scale(.985)}to{opacity:1;transform:none}}
@keyframes aaFeedPillIn{from{opacity:.82;transform:translate(-50%,calc(-50% + 4px)) scale(.97)}to{opacity:1;transform:translate(-50%,-50%) scale(1)}}
@keyframes aaCpHeartPop{0%{opacity:1;transform:translate(-50%,0) scale(.85)}40%{opacity:1;transform:translate(-50%,-18px) scale(1.14)}100%{opacity:0;transform:translate(-50%,-34px) scale(.92)}}
.aa-cp-doll{position:relative;width:80px;height:80px;border:0;background:transparent;box-shadow:none;display:inline-flex;align-items:flex-end;justify-content:center;cursor:grab;padding:0;transform-origin:50% 94%;transition:transform var(--fx-base) var(--ease-out)}
.aa-cp-doll.is-edge-hug{width:80px;justify-content:flex-start}
.aa-cp-layer.is-dock-right .aa-cp-doll.is-edge-hug{justify-content:flex-end}
.aa-cp-doll:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:var(--radius-md)}
.aa-cp-doll.is-grabbed{cursor:grabbing;transition:none;animation:aaCpStruggle 320ms ease-in-out infinite}
.aa-cp-doll.is-landing{animation:aaCpLand var(--fx-base) var(--ease-out)}
.aa-cp-doll.is-alert-bounce{animation:aaCpBounce calc(var(--fx-base) * 2) var(--ease-out)}
.aa-cp-doll.is-ear{width:28px;height:46px;padding:0 3px;border-radius:var(--radius-md);border:1.5px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 62%,var(--line));background:var(--card);box-shadow:var(--shadow-pop),var(--card-hairline);align-items:center;transform:none}
.aa-cp-layer.is-dock-left .aa-cp-doll.is-ear{border-top-left-radius:0;border-bottom-left-radius:0}
.aa-cp-layer.is-dock-right .aa-cp-doll.is-ear{border-top-right-radius:0;border-bottom-right-radius:0}
.aa-cp-ear-ico{font-size:0.88rem;line-height:1}
.aa-cp-shadow{position:absolute;left:50%;bottom:1px;width:44px;height:7px;border-radius:50%;transform:translateX(-50%);background:color-mix(in srgb,var(--warn-on) 28%,transparent);pointer-events:none;transition:width var(--fx-fast) var(--ease-out),opacity var(--fx-fast) var(--ease-out)}
.aa-cp-doll.is-edge-hug .aa-cp-shadow{opacity:0}
.aa-cp-doll.is-grabbed .aa-cp-shadow,.aa-cp-doll.is-loco-air .aa-cp-shadow{width:22px;opacity:.35}
.aa-cp-stage{position:relative;width:78px;height:78px;display:inline-flex;align-items:flex-end;justify-content:center;transform-origin:50% 96%;pointer-events:none}
.aa-cp-doll.is-edge-hug .aa-cp-stage{justify-content:inherit;width:80px}
.aa-cp-doll.is-loco-stand:not(.is-edge-hug) .aa-cp-stage,.aa-cp-doll.is-pillow-sleep .aa-cp-stage{animation:aaCpBreathe 3300ms ease-in-out infinite}
.aa-cp-doll.is-loco-walk .aa-cp-stage{animation:aaCpWalkBob 340ms ease-in-out infinite}
.aa-cp-doll.is-loco-sit .aa-cp-stage{animation:aaCpSitSway 2200ms ease-in-out infinite}
.aa-cp-doll.is-pose-session_lost:not(.is-grabbed) .aa-cp-stage{animation:aaCpDizzy 1700ms ease-in-out infinite}
.aa-cp-doll.is-sub-profit_proud:not(.is-grabbed) .aa-cp-stage{animation:aaCpProud 1600ms ease-in-out infinite}
.aa-cp-flip{position:relative;width:100%;height:100%;display:inline-flex;align-items:flex-end;justify-content:center;transform:scaleX(var(--aa-face,1))}
.aa-cp-doll.is-edge-hug .aa-cp-flip{transform:none;justify-content:inherit}
.aa-chibi-stack{position:relative;display:inline-flex;align-items:flex-end;justify-content:center;width:78px;height:78px}
.aa-cp-doll.is-edge-hug .aa-chibi-stack{justify-content:inherit;width:80px}
.aa-chibi-img{display:block;max-width:100%;max-height:100%;width:auto;height:100%;object-fit:contain;pointer-events:none;filter:drop-shadow(0 3px 6px color-mix(in srgb,var(--warn-on) 24%,transparent))}
.aa-chibi-img.is-blink-ov,.aa-chibi-img.is-hover-ov,.aa-chibi-img.is-cycle-ov{position:absolute;bottom:0;opacity:0}
.aa-chibi-stack:has(.is-blink-ov) .is-base{animation:none}
.aa-chibi-img.is-blink-ov{animation:aaCpBlinkOv 4400ms steps(1,end) infinite}
.aa-cp-doll.is-cycle .aa-chibi-img.is-base{animation:aaCpCycleBase 3200ms steps(1,end) infinite}
.aa-cp-doll.is-cycle .aa-chibi-img.is-cycle-ov{animation:aaCpCycleAlt 3200ms steps(1,end) infinite}
.aa-cp-layer.is-menu-open .aa-cp-doll.is-edge-hug .aa-chibi-img.is-base,.aa-cp-anchor:hover .aa-cp-doll.is-edge-hug .aa-chibi-img.is-base{opacity:0}
.aa-cp-layer.is-menu-open .aa-cp-doll.is-edge-hug .aa-chibi-img.is-hover-ov,.aa-cp-anchor:hover .aa-cp-doll.is-edge-hug .aa-chibi-img.is-hover-ov{opacity:1}
.aa-pet-av-img{display:inline-block;vertical-align:middle;border-radius:var(--radius-pill);object-fit:cover;flex:0 0 auto;pointer-events:none}
.aa-cp-layer .aa-px-av{display:inline-block;vertical-align:middle;flex:0 0 auto;image-rendering:pixelated}
.aa-cp-layer .aa-px-av .px-P{fill:var(--aa-pet-c,var(--accent))}.aa-cp-layer .aa-px-av .px-L{fill:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 56%,var(--fg-strong))}.aa-cp-layer .aa-px-av .px-D{fill:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 62%,var(--bg))}.aa-cp-layer .aa-px-av .px-K{fill:color-mix(in srgb,var(--fg-strong) 84%,var(--bg))}.aa-cp-layer .aa-px-av .px-W{fill:var(--fg-strong)}.aa-cp-layer .aa-px-av .px-A{fill:var(--mf-orange)}
.aa-chibi-stack.is-pixel-mode{align-items:center}
.aa-chibi-px{width:64px;height:64px;object-fit:contain;filter:drop-shadow(0 3px 6px color-mix(in srgb,var(--warn-on) 24%,transparent))}
.aa-cp-ico{width:13px;height:13px;fill:none;stroke:currentColor;stroke-width:1.55;stroke-linecap:round;stroke-linejoin:round;flex:0 0 auto}
.aa-cp-acc{position:absolute;right:2px;top:2px;width:17px;height:17px;padding:1.5px;border-radius:var(--radius-pill);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-card),var(--card-hairline);pointer-events:none}
.aa-cp-acc.is-wrench{fill:var(--warn);border-color:var(--warn)}
.aa-cp-acc.is-report{fill:var(--accent);border-color:var(--accent)}
.aa-cp-acc.is-report .aa-cp-ant{fill:var(--up);animation:aaCpPulseDot 950ms ease-in-out infinite}
.aa-cp-acc.is-report .aa-cp-lines{stroke:var(--card);stroke-width:1.4;stroke-linecap:round}
.aa-cp-acc.is-bolt{fill:var(--up);border-color:var(--up)}
.aa-cp-acc.is-helmet{fill:var(--warn);border-color:var(--warn)}
.aa-cp-acc.is-proud{fill:var(--up);border-color:var(--up)}
.aa-cp-acc.is-scope{fill:var(--down);border-color:var(--down)}
.aa-cp-acc.is-scope .aa-cp-lens{fill:var(--card)}
.aa-cp-acc.is-zz{right:4px;top:-4px;width:18px;height:18px;fill:none;stroke:var(--accent);stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round;background:transparent;border:0;box-shadow:none;animation:aaCpZzFloat 2600ms ease-in-out infinite}
.aa-cp-dot{position:absolute;left:10px;bottom:4px;width:7px;height:7px;border-radius:50%;background:var(--down-solid);border:1.5px solid var(--card);pointer-events:none}
.aa-cp-dot.is-warn{background:var(--warn)}.aa-cp-dot.is-accent{background:var(--accent-solid);animation:aaCpPulseDot 1100ms ease-in-out infinite}.aa-cp-dot.is-up{background:var(--up-solid)}.aa-cp-dot.is-dim{background:var(--dim)}
.aa-cp-pat-pop{position:absolute;left:50%;top:-4px;pointer-events:none;font-size:1rem;animation:aaCpHeartPop calc(var(--fx-slow) * 3) var(--ease-out) forwards}
.aa-cp-bubble{position:absolute;bottom:calc(100% + 6px);right:0;width:max-content;max-width:264px;padding:8px 11px;border-radius:var(--radius-md);background:var(--card);border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 45%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline);font-size:0.72rem;line-height:1.45;color:var(--fg);display:flex;flex-direction:column;gap:4px;animation:aaCpPopIn var(--fx-fast) var(--ease-out)}
.aa-cp-layer.is-pop-right .aa-cp-bubble{right:auto;left:0}
.aa-cp-layer.is-pop-below .aa-cp-bubble{bottom:auto;top:calc(100% + 6px)}
.aa-cp-bub-hd{display:flex;align-items:center;gap:5px;flex-wrap:wrap;font-weight:700;color:var(--fg-strong)}
.aa-cp-bub-x{margin-left:auto;border:0;border-radius:var(--radius-sm);background:transparent;color:var(--dim);cursor:pointer;font-size:0.72rem;padding:0 3px;transition:color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-cp-bub-x:hover{color:var(--fg-strong)}
.aa-cp-bub-x:active{transform:scale(.92)}
.aa-cp-menu{position:absolute;bottom:calc(100% + 8px);right:0;width:min(328px,calc(100vw - 24px));padding:12px 13px;border-radius:var(--radius-lg,var(--radius-md));background:var(--card);border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 38%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline);display:flex;flex-direction:column;gap:9px;font-size:0.74rem}
.aa-cp-menu.is-interact{width:min(256px,calc(100vw - 24px));padding:11px 12px 9px;gap:8px}
.aa-cp-menu::after{content:'';position:absolute;left:0;right:0;top:100%;height:12px}
.aa-cp-menu.is-enter{animation:aaCpPopIn var(--fx-fast) var(--ease-out)}
.aa-cp-layer.is-pop-right .aa-cp-menu{right:auto;left:0}
.aa-cp-layer.is-pop-below .aa-cp-menu{bottom:auto;top:calc(100% + 8px)}
.aa-cp-layer.is-pop-below .aa-cp-menu::after{top:auto;bottom:100%}
.aa-cp-hd,.aa-cp-row,.aa-cp-pets{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.aa-cp-pets:empty,.aa-cp-sub[hidden]{display:none}
.aa-cp-id{display:flex;flex-direction:column;gap:1px;min-width:0}
.aa-cp-name{font-weight:700;color:var(--fg-strong);font-size:0.81rem;line-height:1.2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.aa-cp-persona{font-size:0.65rem;color:var(--dim);line-height:1.2}
.aa-cp-voice{padding:8px 10px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 8%,var(--card2));border-left:2px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 72%,var(--line));color:var(--fg-strong);font-size:0.73rem;line-height:1.5}
.aa-cp-pill{display:inline-flex;align-items:center;gap:3px;padding:1px 7px;border-radius:var(--radius-pill);font-size:0.66rem;font-weight:600;border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);white-space:nowrap}
.aa-cp-pill.is-online{border-color:color-mix(in srgb,var(--down) 45%,var(--line));background:var(--down-bg);color:var(--down-ink)}.aa-cp-pill.is-accent{border-color:color-mix(in srgb,var(--accent) 45%,var(--line));background:var(--accent-bg);color:var(--accent-ink)}.aa-cp-pill.is-warn{border-color:color-mix(in srgb,var(--warn) 48%,var(--line));background:var(--warn-bg);color:var(--warn-ink)}.aa-cp-pill.is-up{border-color:color-mix(in srgb,var(--up) 45%,var(--line));background:var(--up-bg);color:var(--up-ink)}.aa-cp-pill.is-down{border-color:color-mix(in srgb,var(--down) 45%,var(--line));background:var(--down-bg);color:var(--down-ink)}
.aa-cp-btn,.aa-cp-stk,.aa-cp-pet-chip{display:inline-flex;align-items:center;justify-content:center;gap:4px;height:27px;padding:0 9px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--fg);font-family:inherit;font-size:0.71rem;font-weight:600;cursor:pointer;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-cp-btn:hover:not(:disabled),.aa-cp-stk:hover,.aa-cp-pet-chip:hover{border-color:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 55%,var(--line));color:var(--fg-strong);background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 12%,var(--card2))}
.aa-cp-btn:active:not(:disabled),.aa-cp-stk:active,.aa-cp-pet-chip:active{transform:scale(.97)}
.aa-cp-btn:disabled{opacity:.46;cursor:not-allowed}
.aa-cp-btn.is-primary{border-color:color-mix(in srgb,var(--accent) 62%,var(--line));background:var(--accent-bg);color:var(--accent-ink)}.aa-cp-btn.is-warn{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink)}.aa-cp-btn.is-mini{height:23px;padding:0 7px;font-size:0.68rem}
.aa-cp-ghost-ico{margin-left:auto;width:24px;height:24px;padding:0;border:0;border-radius:var(--radius-sm);background:transparent;color:var(--dim);display:inline-flex;align-items:center;justify-content:center;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.aa-cp-ghost-ico:hover{background:var(--card2);color:var(--fg-strong)}
.aa-cp-stk{height:21px;padding:0 7px;border-radius:var(--radius-pill);font-family:var(--font-mono);font-size:0.67rem;border-color:color-mix(in srgb,var(--accent) 40%,var(--line));background:var(--accent-bg);color:var(--accent-ink)}
.aa-cp-pet-chip{height:24px;padding:0 7px;border-radius:var(--radius-pill);font-size:0.67rem}
.aa-cp-pet-chip.is-active{border-color:var(--aa-pet-c,var(--accent));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 16%,var(--card2));color:var(--fg-strong)}
.aa-cp-box{padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:6px}
.aa-cp-sub{font-size:0.68rem;color:var(--dim);line-height:1.42}
.aa-cp-debrief{white-space:pre-line;font-size:0.69rem;color:var(--fg);line-height:1.45}
.aa-cp-deb-hl{font-size:0.72rem;font-weight:600;color:var(--fg-strong);line-height:1.42}
.aa-cp-deb-fold{font-size:0.68rem;color:var(--dim)}
.aa-cp-deb-fold>summary{cursor:pointer;color:var(--accent-ink);font-weight:600;transition:color var(--fx-fast) var(--ease-standard)}
.aa-cp-deb-fold>summary:focus-visible{outline:2px solid var(--accent);outline-offset:1px;border-radius:var(--radius-sm)}
.aa-cp-deb-det{margin-top:4px;padding-top:4px;border-top:1px solid var(--line-soft);white-space:pre-line;color:var(--fg);line-height:1.45}
.aa-cp-actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
.aa-cp-actions .is-span2{grid-column:1 / -1}
html[data-aa-feeding="1"],html[data-aa-feeding="1"] *{cursor:none!important}
.aa-feed-ghost{position:fixed;left:0;top:0;z-index:186;pointer-events:none;user-select:none;display:inline-flex;align-items:center;max-width:168px;padding:3px 11px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 92%,var(--card2));border:1px solid color-mix(in srgb,var(--accent) 52%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline);color:var(--fg-strong);font-family:var(--font-ui);font-size:0.71rem;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;transform:translate(-50%,-50%);animation:aaFeedPillIn var(--fx-fast) var(--ease-out)}
.aa-feed-ghost.is-locked{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 82%,var(--card));color:var(--accent-ink)}
.aa-cp-layer.is-feed-target .aa-cp-doll{transform:scale(1.1);filter:drop-shadow(0 0 10px color-mix(in srgb,var(--aa-pet-c,var(--accent)) 72%,transparent))}
.aa-cp-feed-card{padding:6px 8px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--accent-bg) 42%,var(--card));border:1px solid color-mix(in srgb,var(--accent) 36%,var(--line-soft));display:flex;flex-direction:column;gap:4px}
.aa-cp-play-bar{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}
.aa-cp-play-bar .aa-cp-btn{border-radius:var(--radius-pill);height:26px;font-size:0.69rem}
.aa-cp-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-top:1px}
.aa-cp-foot-btn{border:0;background:transparent;padding:0;color:var(--dim);font-family:inherit;font-size:0.65rem;cursor:pointer;transition:color var(--fx-fast) var(--ease-standard)}
.aa-cp-foot-btn:hover{color:var(--fg-strong)}
.aa-cp-inp{flex:1 1 120px;min-width:0;height:27px;padding:0 9px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card);color:var(--fg);font-family:inherit;font-size:0.72rem;outline:none}
.aa-cp-inp:focus-visible,.aa-cp-btn:focus-visible,.aa-cp-stk:focus-visible,.aa-cp-pet-chip:focus-visible,.aa-cp-ghost-ico:focus-visible,.aa-cp-foot-btn:focus-visible,.aa-cp-bub-x:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-cp-layer .is-tc-amber{--aa-pet-c:var(--warn)}.aa-cp-layer .is-tc-cyan{--aa-pet-c:var(--cyan-300)}.aa-cp-layer .is-tc-violet{--aa-pet-c:var(--purple-300)}.aa-cp-layer .is-tc-coral{--aa-pet-c:var(--up)}.aa-cp-layer .is-tc-mint{--aa-pet-c:var(--down)}.aa-cp-layer .is-tc-sakura{--aa-pet-c:var(--signal-main)}.aa-cp-layer .is-tc-cobalt{--aa-pet-c:var(--accent)}.aa-cp-layer .is-tc-tangerine{--aa-pet-c:var(--mf-orange)}
${COMPANION_MOOD_CSS}${COMPANION_REPLY_CARD_CSS}${COMPANION_HINTS_CSS}${COMPANION_SOCIAL_CSS}`;

export function ensureCompanionCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d?.head || d.getElementById?.(COMPANION_STYLE_ID)) return;
  const st = d.createElement?.('style');
  if (st) { st.id = COMPANION_STYLE_ID; st.textContent = COMPANION_CSS; d.head.appendChild(st); }
}

export function resolveActiveMenuMode(m) {
  if (m.menuMode === 'watch') return 'watch';
  return m.menuOpen && m.menuMode !== '' ? 'watch' : '';
}

export function resolveCompanionMenuParts(m, seat, comp, pose) {
  const ap = comp?.ap || seat?.ap || { remaining: 8, daily_budget: 8 };
  const sbLabel = comp?.session_binding?.label || seat?.session_binding?.label || '⏳ 待绑定看盘会话';
  const skinId = resolveChibiSkinId(m.skinId, seat);
  const voiceLine = String(m.voiceLine || pickChibiVoiceLine(skinId, m.voiceSeq || 0));
  const near1r = Array.isArray(comp?.guard_summary?.near_1r) ? comp.guard_summary.near_1r : [];
  const watchList = Array.isArray(comp?.sniper_summary?.watch_stocks) ? comp.sniper_summary.watch_stocks : [];
  const retPct = Number(comp?.guard_summary?.return_pct || 0);
  const gwOffline = comp?.gateway_online === false;
  const gwBannerHtml = gwOffline
    ? `<div class="aa-cp-sub">⚠️ ${esc(comp?.gateway_hint || '伴侣网关(:8819)未运行，请先启动后即可直连陪看')}</div>`
    : '';
  let statusHtml = '';
  if (pose.state === 'SESSION_LOST') {
    statusHtml = `<div class="aa-cp-box">${gwBannerHtml}<div class="aa-cp-sub">⚠️ 原绑定看盘会话已被清理，复制指令到新会话执行即可无缝接续：</div><button type="button" class="aa-cp-btn is-warn" data-cp-act="copy-resume">一键复制换新会话接续指令</button></div>`;
  } else {
    const guardHtml = near1r.length
      ? `<div class="aa-cp-row"><span class="aa-cp-pill is-warn">🛡️ 临近 1R 防线</span>${near1r.slice(0, 2).map((p) => `<button type="button" class="aa-cp-stk" data-cp-act="open-kline" data-cp-code="${esc(p.ts_code)}" data-cp-name="${esc(p.name)}">${esc(p.name)} 距1R ${fmtNum(p.dist_1r_pct)}%</button>`).join('')}</div>`
      : (retPct >= 2.0 ? `<div class="aa-cp-row"><span class="aa-cp-pill is-up">✨ 模拟总收益 +${fmtNum(retPct)}%</span></div>` : '');
    const sniperHtml = watchList.length
      ? `<div class="aa-cp-row"><span class="aa-cp-sub">🔭 蹲守：</span>${watchList.slice(0, 3).map((w) => (w.ts_code ? `<button type="button" class="aa-cp-stk" data-cp-act="open-kline" data-cp-code="${esc(w.ts_code)}" data-cp-name="${esc(w.name)}">${esc(w.name)}</button>` : `<span class="aa-cp-pill">${esc(w.name)}</span>`)).join('')}</div>`
      : '';
    statusHtml = `<div class="aa-cp-box"><div class="aa-cp-sub">${esc(sbLabel)}</div>${gwBannerHtml}${guardHtml}${sniperHtml}</div>`;
  }
  const db = comp?.debrief && (comp.debrief.summary || comp.debrief.headline) ? comp.debrief : null;
  const dbFocusHtml = db && Array.isArray(db.focus_stocks) && db.focus_stocks.length
    ? `<div class="aa-cp-row">${db.focus_stocks.slice(0, 2).map((s) => `<span class="aa-cp-pill">${esc(s)}</span>`).join('')}</div>`
    : '';
  const dbVerBadge = db && db.playbook_version ? `<span class="aa-cp-pill">🧬 v${esc(db.playbook_version)}</span>` : '';
  const dbHeadline = db ? String(db.headline || db.summary || '').split('\n')[0].slice(0, 60) : '';
  const dbHasFold = Boolean(db && ((db.summary && db.summary !== dbHeadline) || db.details));
  const dbFoldHtml = dbHasFold
    ? `<details class="aa-cp-deb-fold"><summary>展开复盘细节</summary>${db.summary && db.summary !== dbHeadline ? `<div class="aa-cp-debrief">${esc(db.summary)}</div>` : ''}${db.details ? `<div class="aa-cp-deb-det">${esc(db.details)}</div>` : ''}<div class="aa-cp-sub">${esc(db.continuation_hook || '如需深聊，请在你的专属绑定会话里继续。')}</div></details>`
    : (db ? `<div class="aa-cp-sub">${esc(db.continuation_hook || '如需深聊，请在你的专属绑定会话里继续。')}</div>` : '');
  const debriefHtml = db
    ? `<div class="aa-cp-box"><div class="aa-cp-row" style="justify-content:space-between"><span class="aa-cp-row"><span class="aa-cp-pill is-accent">${db.kind === 'weekly_review' ? '🗂️' : '🌙'} ${esc(db.kind_label || '晚间简报')}</span>${dbVerBadge}</span><span class="aa-cp-sub">${esc(db.trade_date || '')}</span></div><div class="aa-cp-deb-hl">${esc(dbHeadline)}</div>${dbFocusHtml}${dbFoldHtml}</div>`
    : '';
  const clashHtml = renderClashStripHtml(comp?.clash, seat?.agent_id || '');
  const hasActiveReplay = Boolean(comp?.active_replay || seat?.active_replay_uid);
  const ft = m.feedTarget && typeof m.feedTarget === 'object' ? m.feedTarget : null;
  const isNonStockFeed = Boolean(ft && ft.kind && ft.kind !== 'stock');
  const stk = isNonStockFeed ? null : (m.currentStock?.code ? m.currentStock : null);
  const stkTitle = stk ? `${stk.code}${stk.name && stk.name !== stk.code ? ` ${stk.name}` : ''}` : '';
  const stockBadgeHtml = isNonStockFeed
    ? `<span class="aa-cp-pill is-accent">${esc(`${ft.icon || '🍬'} ${ft.name || ft.label || '已投喂'}`)}</span>`
    : (stk
      ? `<button type="button" class="aa-cp-stk" data-cp-act="open-kline" data-cp-code="${esc(stk.code)}" data-cp-name="${esc(stk.name || '')}">${esc(stkTitle)}</button>`
      : '<span class="aa-cp-pill">大盘 / 持仓</span>');
  const clearBtnHtml = (stk || isNonStockFeed)
    ? '<button type="button" class="aa-cp-btn is-mini" data-cp-act="clear-stock" title="清空当前目标改为聊大盘">✕</button>'
    : '';
  const headClearHtml = isNonStockFeed ? clearBtnHtml : '';
  const codeRowHidden = isNonStockFeed;
  const canAsk = pose.state !== 'SESSION_LOST' && seat.status !== 'PAUSED' && seat.status !== 'PENDING_CHECKIN' && !hasActiveReplay && !m.asking;
  const dis = canAsk ? '' : ' disabled';
  let feedHtml = '';
  if (hasActiveReplay) {
    feedHtml = '<div class="aa-cp-sub">🔒 当前伙伴正在全景战役考场中，实盘投喂与陪看已锁定防泄题</div>';
  } else if (isNonStockFeed) {
    const chips = Array.isArray(ft.stocks) && ft.stocks.length
      ? `<div class="aa-cp-row"><span class="aa-cp-sub">🎯 切单股：</span>${ft.stocks.slice(0, 5).map((s) => `<button type="button" class="aa-cp-stk" data-cp-act="pick-feed-stock" data-cp-code="${esc(s.code)}" data-cp-name="${esc(s.name || '')}">${esc(s.name || s.code)}</button>`).join('')}</div>`
      : '';
    const snap = ft.snippet ? `<div class="aa-cp-sub">${esc(ft.meta ? `${ft.meta} · ${ft.snippet}` : ft.snippet)}</div>` : '';
    feedHtml = (snap || chips) ? `<div class="aa-cp-feed-card">${snap}${chips}</div>` : '';
  } else if (ft?.kind === 'stock' && ft.snippet) {
    feedHtml = `<div class="aa-cp-feed-card"><div class="aa-cp-sub">📰 附快讯背景：${esc(ft.snippet)}</div></div>`;
  } else if (!stk) {
    feedHtml = '<div class="aa-cp-sub">💡 把股票、板块或快讯直接拖给我即可定向分析</div>';
  }
  let actionsHtml = '';
  if (isNonStockFeed && ft.kind === 'sector') {
    actionsHtml = `<button type="button" class="aa-cp-btn is-primary" data-cp-act="ask-feed" data-cp-feed-key="sector_stage"${dis}>🧭<span>判断板块身位</span></button><button type="button" class="aa-cp-btn" data-cp-act="ask-feed" data-cp-feed-key="sector_sentinel"${dis}>🔭<span>值得设什么哨兵</span></button>`;
  } else if (isNonStockFeed && ft.kind === 'news') {
    actionsHtml = `<button type="button" class="aa-cp-btn is-primary" data-cp-act="ask-feed" data-cp-feed-key="news_catalyst"${dis}>📡<span>实质催化还是噪音</span></button><button type="button" class="aa-cp-btn" data-cp-act="ask-feed" data-cp-feed-key="news_chain"${dis}>🧭<span>传导方向与应对</span></button>`;
  } else if (isNonStockFeed) {
    actionsHtml = `<button type="button" class="aa-cp-btn is-primary" data-cp-act="ask-feed" data-cp-feed-key="card_read"${dis}>📊<span>结合仓位解读数据</span></button><button type="button" class="aa-cp-btn" data-cp-act="ask-feed" data-cp-feed-key="card_risk"${dis}>🛡️<span>今日风控启示</span></button>`;
  } else if (stk) {
    actionsHtml = `<button type="button" class="aa-cp-btn is-primary" data-cp-act="ask-watch"${dis}>${ICO_EYE}<span>陪我看这只票</span></button><button type="button" class="aa-cp-btn" data-cp-act="ask-1r"${dis}>${ICO_SHIELD}<span>评估买点与 1R</span></button>`;
  } else {
    actionsHtml = `<button type="button" class="aa-cp-btn is-primary is-span2" data-cp-act="ask-market"${dis}>📊<span>聊当前大盘与持仓防线</span></button><button type="button" class="aa-cp-btn" data-cp-act="ask-watch" disabled title="请先打开 K 线、输入6位代码，或把股票拖拽投喂给桌宠">${ICO_EYE}<span>陪我看这只票</span></button><button type="button" class="aa-cp-btn" data-cp-act="ask-1r" disabled title="请先打开 K 线、输入6位代码，或把股票拖拽投喂给桌宠">${ICO_SHIELD}<span>评估买点与 1R</span></button>`;
  }
  const askFeedback = String(m.askFeedback || comp?.last_ask?.feedback || '');
  const shortcutsHtml = m.shortcutsOpen ? renderShortcutCardHtml(m.shortcutsRoute) : '';
  return { ap, skinId, voiceLine, statusHtml, debriefHtml, clashHtml, stk, stockBadgeHtml, clearBtnHtml, headClearHtml, codeRowHidden, feedHtml, actionsHtml, canAsk, askFeedback, shortcutsHtml };
}

export function renderMenuInnerHtml(m, seat, comp, pose, tcCls, opts = {}) {
  const p = resolveCompanionMenuParts(m, seat, comp, pose), enterCls = opts.enter ? ' is-enter' : '';
  return `
    <div class="aa-cp-menu is-watch ${tcCls}${enterCls}" role="dialog" aria-label="${esc(seat.name)} 看盘陪看面板">
      <div class="aa-cp-hd">
        ${renderPetAvatarImg(p.skinId, { size: 22, avatar: seat?.avatar, themeColor: seat?.theme_color })}
        <span class="aa-cp-name">${esc(seat.name)}</span>
        <span class="aa-cp-pill ${pose.badgeCls}" data-cp-el="pose-pill">${esc(pose.emoji)} ${esc(pose.label)}</span>
        <span class="aa-cp-pill" data-cp-el="ap-pill" title="今日剩余盘中机动行动点（陪看直连免扣 AP）">AP ${esc(p.ap.remaining)}/${esc(p.ap.daily_budget)}</span>
        <span class="aa-cp-hd-r">
          <button type="button" class="aa-cp-btn is-mini${m.shortcutsOpen ? ' is-active-tool' : ''}" data-cp-act="toggle-shortcuts" title="本页快捷键速查" aria-label="本页快捷键速查" aria-pressed="${m.shortcutsOpen ? 'true' : 'false'}">${ICO_KBD}<span>快捷键</span></button>
          <button type="button" class="aa-cp-btn is-mini" data-cp-act="open-arena" title="打开 AI 伙伴管理台">${ICO_ARENA}<span>管理台</span></button>
        </span>
      </div>
      <div data-cp-el="shortcuts-slot">${p.shortcutsHtml}</div>
      <div data-cp-el="clash-slot">${p.clashHtml}</div>
      <div data-cp-el="status-slot">${p.statusHtml}</div>
      <div data-cp-el="debrief-slot">${p.debriefHtml}</div>
      <div class="aa-cp-box">
        <div class="aa-cp-row" style="justify-content:space-between">
          <span class="aa-cp-sub">原绑定会话陪看 · 免扣 AP</span>
          <span class="aa-cp-row"><span data-cp-el="stock-slot">${p.stockBadgeHtml}</span><span data-cp-el="head-clear-slot">${p.headClearHtml}</span></span>
        </div>
        <div data-cp-el="feed-slot">${p.feedHtml}</div>
        <div class="aa-cp-row" data-cp-el="code-row"${p.codeRowHidden ? ' hidden' : ''}>
          <input class="aa-cp-inp" type="text" data-cp-code-input autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" data-lpignore="true" data-1p-ignore="true" data-form-type="other" value="${esc(p.stk?.code || '')}" placeholder="输入6位代码切换标的（留空聊大盘/持仓）" maxlength="16" />
          <span data-cp-el="clear-slot">${p.clearBtnHtml}</span>
        </div>
        <div class="aa-cp-actions" data-cp-el="actions-slot">${p.actionsHtml}</div>
        <form class="aa-cp-row" data-cp-ask-form autocomplete="off">
          <input class="aa-cp-inp" type="text" data-cp-ask-input autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" data-lpignore="true" data-1p-ignore="true" data-form-type="other" value="${esc(m.draftMsg || '')}" placeholder="一句话和她探讨盘面，回车直发" maxlength="240"${p.canAsk ? '' : ' disabled'} />
          <button type="submit" class="aa-cp-btn is-primary" data-cp-act="ask-submit"${p.canAsk ? '' : ' disabled'}>发送</button>
        </form>
        <div class="aa-cp-sub" data-cp-el="feedback"${p.askFeedback ? '' : ' hidden'}>${esc(p.askFeedback)}</div>
      </div>
    </div>`;
}

export function patchCompanionMenuDom(menuSlot, prevCache, m, seat, comp, pose, tcCls, activeEl = null) {
  const mode = 'watch';
  const p = resolveCompanionMenuParts(m, seat, comp, pose);
  const agentKey = `${mode}|${seat.agent_id}|${seat.name}|${tcCls}|${p.skinId}`;
  const poseKey = `${pose.badgeCls}|${pose.emoji}|${pose.label}`;
  const apKey = `AP ${p.ap.remaining}/${p.ap.daily_budget}`, stkCode = p.stk?.code || '';
  if (!prevCache || prevCache.agentKey !== agentKey) {
    const firstOpen = !prevCache;
    menuSlot.innerHTML = renderMenuInnerHtml(m, seat, comp, pose, tcCls, { mode, enter: firstOpen });
    return {
      mountedFresh: firstOpen,
      cache: { mode, agentKey, poseKey, apKey, clashHtml: p.clashHtml, statusHtml: p.statusHtml, debriefHtml: p.debriefHtml, stockBadgeHtml: p.stockBadgeHtml, clearBtnHtml: p.clearBtnHtml, headClearHtml: p.headClearHtml, codeRowHidden: p.codeRowHidden, feedHtml: p.feedHtml, actionsHtml: p.actionsHtml, stkCode, canAsk: p.canAsk, askFeedback: p.askFeedback, shortcutsHtml: p.shortcutsHtml },
    };
  }
  const cache = prevCache, q = (sel) => menuSlot.querySelector?.(sel) || null;
  if (cache.poseKey !== poseKey) {
    const el = q('[data-cp-el="pose-pill"]');
    if (el) {
      el.className = `aa-cp-pill ${pose.badgeCls}`;
      el.textContent = `${pose.emoji} ${pose.label}`;
    }
    cache.poseKey = poseKey;
  }
  if (cache.apKey !== apKey) { const el = q('[data-cp-el="ap-pill"]'); if (el) el.textContent = apKey; cache.apKey = apKey; }
  if (cache.clashHtml !== p.clashHtml) { const el = q('[data-cp-el="clash-slot"]'); if (el) el.innerHTML = p.clashHtml; cache.clashHtml = p.clashHtml; }
  if (cache.statusHtml !== p.statusHtml) { const el = q('[data-cp-el="status-slot"]'); if (el) el.innerHTML = p.statusHtml; cache.statusHtml = p.statusHtml; }
  if (cache.debriefHtml !== p.debriefHtml) { const el = q('[data-cp-el="debrief-slot"]'); if (el) el.innerHTML = p.debriefHtml; cache.debriefHtml = p.debriefHtml; }
  if (cache.stockBadgeHtml !== p.stockBadgeHtml) { const el = q('[data-cp-el="stock-slot"]'); if (el) el.innerHTML = p.stockBadgeHtml; cache.stockBadgeHtml = p.stockBadgeHtml; }
  if (cache.headClearHtml !== p.headClearHtml) { const el = q('[data-cp-el="head-clear-slot"]'); if (el) el.innerHTML = p.headClearHtml; cache.headClearHtml = p.headClearHtml; }
  if (cache.codeRowHidden !== p.codeRowHidden) { const el = q('[data-cp-el="code-row"]'); if (el) el.hidden = p.codeRowHidden; cache.codeRowHidden = p.codeRowHidden; }
  if (cache.feedHtml !== p.feedHtml) { const el = q('[data-cp-el="feed-slot"]'); if (el) el.innerHTML = p.feedHtml; cache.feedHtml = p.feedHtml; }
  if (cache.actionsHtml !== p.actionsHtml) { const el = q('[data-cp-el="actions-slot"]'); if (el) el.innerHTML = p.actionsHtml; cache.actionsHtml = p.actionsHtml; }
  if (cache.clearBtnHtml !== p.clearBtnHtml) { const el = q('[data-cp-el="clear-slot"]'); if (el) el.innerHTML = p.clearBtnHtml; cache.clearBtnHtml = p.clearBtnHtml; }
  if (cache.stkCode !== stkCode) { const inp = q('[data-cp-code-input]'); if (inp && activeEl !== inp && !m.codeDraftDirty) inp.value = stkCode; cache.stkCode = stkCode; }
  if (cache.canAsk !== p.canAsk) {
    for (const sel of ['[data-cp-act="ask-submit"]', '[data-cp-ask-input]']) { const el = q(sel); if (el) el.disabled = !p.canAsk; }
    cache.canAsk = p.canAsk;
  }
  if (cache.askFeedback !== p.askFeedback) { const el = q('[data-cp-el="feedback"]'); if (el) { el.textContent = p.askFeedback; el.hidden = !p.askFeedback; } cache.askFeedback = p.askFeedback; }
  if (cache.shortcutsHtml !== p.shortcutsHtml) {
    const el = q('[data-cp-el="shortcuts-slot"]'); if (el) el.innerHTML = p.shortcutsHtml;
    const btn = q('[data-cp-act="toggle-shortcuts"]');
    if (btn) { btn.className = `aa-cp-btn is-mini${m.shortcutsOpen ? ' is-active-tool' : ''}`; btn.setAttribute?.('aria-pressed', m.shortcutsOpen ? 'true' : 'false'); }
    cache.shortcutsHtml = p.shortcutsHtml;
  }
  return { mountedFresh: false, cache };
}

export function renderBubbleInnerHtml(m, pose, tcCls, nowMs = Date.now()) {
  const mode = resolveActiveMenuMode(m);
  if (mode || m.sleepingEar) return '';
  const pinned = derivePinnedAskCard(m, nowMs);
  if (pinned && m.snapshot?.seat) {
    const skinId = resolveChibiSkinId(m.skinId, m.snapshot.seat);
    return renderPinnedAskCardHtml(pinned, m.snapshot.seat, skinId, tcCls);
  }
  const bub = m.activeBubble;
  if (bub) {
    return `<div class="aa-cp-bubble ${tcCls}" role="status"><div class="aa-cp-bub-hd"><span>${esc(bub.icon || pose.emoji)}</span><span>${esc(bub.kind_label || pose.label)}</span>${bub.ts_code ? `<button type="button" class="aa-cp-stk" data-cp-act="open-kline" data-cp-code="${esc(bub.ts_code)}" data-cp-name="${esc(bub.stock_name || '')}">${esc(bub.stock_name || bub.ts_code)}</button>` : ''}${bub.action === 'copy-resume' ? '<button type="button" class="aa-cp-btn is-mini is-warn" data-cp-act="copy-resume">复制接续</button>' : ''}<button type="button" class="aa-cp-bub-x" data-cp-act="dismiss-bubble" aria-label="关闭气泡">✕</button></div><div>${esc(bub.text || '')}</div></div>`;
  }
  const sigHtml = m.scoreSignal ? renderScoreSignalBubbleHtml(m.scoreSignal, tcCls) : '';
  if (sigHtml) return sigHtml;
  const clashHtml = renderClashSideBubbleHtml(m.snapshot?.companion?.clash, m.snapshot?.seat?.agent_id || '');
  if (clashHtml) {
    const isSolo = clashHtml.includes('is-solo');
    return `<div class="aa-cp-clash-strip${isSolo ? ' is-solo' : ''}">${clashHtml}</div>`;
  }
  if (m.socialBubble) return renderSocialBubbleHtml(m.socialBubble, tcCls);
  return m.hintToast ? renderHintToastHtml(m.hintToast, tcCls) : '';
}

export function renderDollButtonHtml(m, seat, pose, tcCls, includePatInline = false) {
  if (m.sleepingEar) return `<button type="button" class="aa-cp-doll is-ear ${tcCls}" data-cp-doll="1" data-cp-act="wake-ear" title="左键唤醒 ${esc(seat.name)} · 右键开启看盘陪看" aria-label="唤醒陪伴小玩偶"><span class="aa-cp-ear-ico">${esc(pose.emoji)}</span></button>`;
  const skinId = resolveChibiSkinId(m.skinId, seat);
  const loco = m.grabbed ? 'grab' : (m.airborne ? 'air' : (m.locomotion || 'stand'));
  const isSleep = !m.grabbed && !m.airborne && pose.state === 'SLEEPING';
  const isEdgeHug = !isSleep && !m.grabbed && !m.airborne && (m.dockSide === 'left' || m.dockSide === 'right');

  let basePose = 'idle', altPose = '', altMode = 'cycle', blink = false, cycle = false;
  if (m.grabbed) { basePose = 'grab'; }
  else if (loco === 'air' || loco === 'walk') { basePose = 'run'; }
  else if (m.patEmoji) { basePose = 'pat'; }
  else if (isEdgeHug) {
    basePose = m.dockSide === 'left' ? 'edge_l' : 'edge_r';
    altPose = m.dockSide === 'left' ? 'peek_l' : 'peek_r';
    altMode = 'hover';
  } else if (isSleep) { basePose = 'sleep'; }
  else if (pose.state === 'SESSION_LOST') { basePose = 'dizzy'; }
  else if (pose.state === 'THINKING') { basePose = 'think'; altPose = 'read'; cycle = true; }
  else if (pose.state === 'ALERT_ACTION') { basePose = 'happy'; }
  else if (pose.state === 'POSITION_GUARD') { basePose = pose.submode === 'near_1r' ? 'search' : 'proud'; }
  else if (loco === 'sit') { basePose = 'sit'; blink = true; }
  else if (pose.state === 'SNIPER_WATCH' && pose.submode === 'watching') { basePose = 'idle'; altPose = 'search'; cycle = true; }
  else { basePose = 'idle'; blink = true; }

  const dotCls = pose.state === 'SESSION_LOST' ? 'is-warn' : (pose.state === 'THINKING' ? 'is-accent' : (pose.state === 'ALERT_ACTION' ? 'is-up' : (pose.state === 'SLEEPING' ? 'is-dim' : '')));
  const moodObj = m.snapshot?.companion?.mood || null;
  const moodKey = String(moodObj?.mood || 'neutral').toLowerCase();
  const moodSvg = (!isSleep && !m.grabbed) ? renderMoodAccessorySvg(moodObj) : '';
  const cls = [
    'aa-cp-doll', tcCls, `is-pose-${pose.state.toLowerCase()}`, `is-sub-${pose.submode || 'idle'}`, `is-loco-${loco}`,
    moodKey !== 'neutral' ? `is-mood-${moodKey}` : '',
    isSleep ? 'is-pillow-sleep' : '', isEdgeHug ? 'is-edge-hug' : '', cycle ? 'is-cycle' : '',
    m.grabbed ? 'is-grabbed' : '', m.landing ? 'is-landing' : '', m.alertBounce ? 'is-alert-bounce' : '',
  ].filter(Boolean).join(' ');
  const patHtml = includePatInline && m.patEmoji ? `<span class="aa-cp-pat-pop" aria-hidden="true">${esc(m.patEmoji)}</span>` : '';
  const spriteHtml = renderChibiSpriteStack(skinId, basePose, { size: 78, blink, altPose, altMode, avatar: seat?.avatar, themeColor: seat?.theme_color });
  return `<button type="button" class="${cls}" data-cp-doll="1" title="${esc(seat.name)} · ${esc(pose.label)}${moodObj?.reason ? ` · ${esc(moodObj.label)}` : ''}（左键摸头/点脚跳窗台 · 右键看盘陪看 · 可把股票/板块/快讯拖给我）" aria-label="${esc(seat.name)} 陪伴桌宠"><span class="aa-cp-shadow" aria-hidden="true"></span><span class="aa-cp-stage"><span class="aa-cp-flip">${spriteHtml}</span></span>${moodSvg}${renderAccessorySvg(pose.state, pose.submode)}<span class="aa-cp-dot ${dotCls}" aria-hidden="true"></span><span class="aa-cp-pat-slot" data-cp-el="pat-slot">${patHtml}</span></button>`;
}

export function renderCompanionDollHtml(m) {
  const seat = m.snapshot?.seat;
  if (!seat) return '';
  const mode = resolveActiveMenuMode(m);
  const comp = m.snapshot?.companion || {}, pose = m.pose || deriveCompanionPose(m.snapshot, m.localHints), tcCls = themeColorClass(seat.theme_color);
  if (m.sleepingEar) return `<div class="aa-cp-anchor ${tcCls}">${renderDollButtonHtml(m, seat, pose, tcCls, true)}</div>`;
  return `<div class="aa-cp-anchor ${tcCls}">${renderBubbleInnerHtml(m, pose, tcCls)}${mode ? renderMenuInnerHtml(m, seat, comp, pose, tcCls, { mode }) : ''}${renderDollButtonHtml(m, seat, pose, tcCls, true)}</div>`;
}

export { renderPixelAvatarSvg };
